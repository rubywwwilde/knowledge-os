"""SPEC-118 parts 3, 4 and 6 with stubs (AC-5 host cases, AC-6, AC-7, AC-8 host cases): a picture with no text says so, a
file past a limit is read up to it and its note names the rest. No worker runs and no model is called: the worker, the
page job's session and Granite are stubbed, the clock is the test's, and nothing here is a long run."""

import io
import json
import time
from dataclasses import replace

import pytest
from PIL import Image

import spec118_pictures as pictures
import test_docling_image_trial as base
from memory_os import not_run, visual_input
from memory_os.converters import docling_comparison as common
from memory_os.converters import docling_image_trial as trial
from memory_os.converters import granite_route as granite
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note

EN_DASH = "–"


@pytest.fixture(autouse=True)
def current_visual_input():
    """Patch the module the route imports now: the PPTX and sheet tests drop `memory_os.visual_input` from
    `sys.modules`, so the one this file imported at collection may no longer be the one the route reads."""
    global visual_input
    from memory_os import visual_input as current
    visual_input = current


@pytest.fixture(autouse=True)
def granite_off():
    granite.reset()
    yield
    granite.reset()


class Clock:
    """The test's clock: the real one plus an offset the stubbed worker can push past the reading end."""

    def __init__(self, monkeypatch):
        self.offset = 0.0
        monkeypatch.setattr(trial, "monotonic", self)
        monkeypatch.setattr(granite, "monotonic", self)

    def __call__(self):
        return time.monotonic() + self.offset


def stub_workers(monkeypatch, *, behaviour=None, region_only=False, cells=1):
    """One invented OCR line per frame, in the order the frames are read. `behaviour[n]` replaces the n-th reply."""
    calls = []

    def worker(cfg, kind, png, *, deadline=None, **kwargs):
        calls.append(deadline)
        n = len(calls)
        if behaviour and n in behaviour:
            return behaviour[n](n, png)
        reply = base.worker_reply(png, f"Invented line of page {n}")
        reply["metrics"]["ocr_cells"] = cells
        if region_only:
            reply.update(items=[{"id": "#/pictures/0", "kind": "region", "label": "picture", "location": {
                "page": 1, "bbox": {"l": 2, "r": 20, "t": 5, "b": 15, "coord_origin": "TOPLEFT"}}}], chunks=[["#/pictures/0"]])
        return reply

    monkeypatch.setattr(common, "read_worker", worker)
    return calls


def run(tmp_path, data, monkeypatch, *, roles=None, deadline=None, profile=True, events=None):
    """The default route's `prepare`, with the ledger of what the page job did not read. Returns the note, the receipt
    and the ledger; a `ComparisonError` propagates."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    (monkeypatch.setenv if profile else monkeypatch.delenv)(*(("MEMORY_OS_DSH_PROFILE", "synthetic") if profile
                                                              else ("MEMORY_OS_DSH_PROFILE",)), **({} if profile else {"raising": False}))
    source = tmp_path / "blob"
    source.write_bytes(data)
    digest = trial.sha(data)
    cfg = common.Trial(tmp_path, tmp_path / "python", tmp_path / "tokenizer", trial.MODE, default=True)
    lines = events if events is not None else []
    with not_run.collecting() as ledger:
        note, _, proof = trial.prepare(cfg, str(source), digest, 2, "unitA", roles or ModelRoles(), base.unit_trace(lines),
                                       confirm_attempt=lambda: None, deadline=deadline)
    receipt = trial.read_receipt(tmp_path, digest, 2, "unitA", note, proof)
    return note, receipt, dict(ledger)


def body(note):
    return split_note(note)[1]


def pages_read(text):
    return sorted(int(n) for n in __import__("re").findall(r"Invented line of page (\d+)", text))


# ---- AC-6 (a): the frame limit ----

def test_a_tiff_of_20_pages_reads_16_and_the_note_names_the_rest(tmp_path, monkeypatch):
    calls = stub_workers(monkeypatch)
    events = []
    note, receipt, ledger = run(tmp_path, pictures.small_pages(20), monkeypatch, events=events)
    assert len(calls) == 16 and pages_read(body(note)) == list(range(1, 17))
    assert body(note).rstrip().endswith(f"Pictures 17{EN_DASH}20 not read: frame limit 16.")
    assert ledger == {"model_not_configured": 16, "frame_limit": 4}
    assert receipt["image"]["limits"] == [{"first": 17, "last": 20, "reason": "frame_limit"}]
    assert receipt["status"] == "ready" and receipt["metrics"]["worker_starts"] == 16
    assert base.lines_of(events, "PICTURE_FRAMES_NOT_READ") == [{"first_picture": 17, "pictures": 4, "reason": "frame_limit"}]
    [preflight] = base.lines_of(events, "DOCLING_IMAGE_PREFLIGHT")
    assert preflight["units"] == 16
    assert base.lines_of(events, "DOCLING_COMPARISON_EXTRACTED")[0]["items"] == 16
    # the header still lists every picture of the file
    assert [u["picture"] for u in split_note(note)[0]["pictures"]] == list(range(1, 21))
    assert "## Picture 17" not in note


def test_one_frame_over_the_limit_is_named_in_the_singular(tmp_path, monkeypatch):
    stub_workers(monkeypatch)
    note, receipt, ledger = run(tmp_path, pictures.small_pages(17), monkeypatch)
    assert body(note).rstrip().endswith("Picture 17 not read: frame limit 16.")
    assert ledger["frame_limit"] == 1


# ---- AC-6 (b): the size limit ----

def test_staged_frames_over_16_mib_stop_the_reading_in_order(tmp_path, monkeypatch):
    data = pictures.small_pages(6)
    sizes = [len(visual_input.normalize_picture(data, unit=n).data) for n in (1, 2, 3)]
    monkeypatch.setattr(trial, "STAGING_LIMIT", sizes[0] + sizes[1] + 1)
    calls = stub_workers(monkeypatch)
    events = []
    note, receipt, ledger = run(tmp_path, data, monkeypatch, events=events)
    assert len(calls) == 2 and pages_read(body(note)) == [1, 2]
    assert body(note).rstrip().endswith(
        f"Pictures 3{EN_DASH}6 not read: the file's pages are too large to read together (16 MiB).")
    assert ledger == {"model_not_configured": 2, "frame_bytes_limit": 4}
    assert receipt["image"]["limits"] == [{"first": 3, "last": 6, "reason": "frame_bytes_limit"}]
    assert base.lines_of(events, "PICTURE_FRAMES_NOT_READ") == [
        {"first_picture": 3, "pictures": 4, "reason": "frame_bytes_limit"}]


# ---- AC-6 (c): the time limit, with a page model and Granite ----

def test_a_worker_killed_at_the_reading_end_keeps_the_frames_read_and_the_models_send_nothing(tmp_path, monkeypatch):
    clock = Clock(monkeypatch)

    def killed(n, png):
        clock.offset += 1000          # the test's clock passes the reading end while this worker runs
        raise common.ComparisonError("worker", "comparison_worker_timeout")

    calls = stub_workers(monkeypatch, behaviour={3: killed})
    sent = []
    monkeypatch.setattr(Role, "ask", lambda *a, **k: sent.append(1) or pytest.fail("a page request after the reading end"))
    granite_calls = base.granite_on(monkeypatch)
    events = []
    note, receipt, ledger = run(tmp_path, pictures.small_pages(5), monkeypatch, roles=base.recorded_roles(),
                                deadline=clock() + 100, events=events)
    assert len(calls) == 3 and sent == [] and granite_calls == []
    assert pages_read(body(note)) == [1, 2]
    assert body(note).rstrip().endswith(f"Pictures 3{EN_DASH}5 not read: time limit.")
    assert ledger["frame_time_limit"] == 3 and ledger["model_budget"] == 2 and "no_ocr" not in ledger
    assert receipt["image"]["limits"] == [{"first": 3, "last": 5, "reason": "frame_time_limit"}]
    assert {(e["picture"], e["mode"]) for e in receipt["image"]["visual"] if e["outcome"] == "model_budget"} == {
        (1, "scan"), (1, "describe"), (2, "scan"), (2, "describe")}
    [finished] = base.lines_of(events, "GRANITE_READ_FINISHED")
    assert finished["granite_reason"] == "granite_no_time" and finished["count"] == 0
    assert base.lines_of(events, "PICTURE_FRAMES_NOT_READ") == [
        {"first_picture": 3, "pictures": 3, "reason": "frame_time_limit"}]
    assert receipt["status"] == "ready"


def test_every_worker_gets_the_time_left_to_the_reading_end_and_no_worker_starts_after_it(tmp_path, monkeypatch):
    clock = Clock(monkeypatch)
    calls = stub_workers(monkeypatch)
    deadline = clock() + 100
    run(tmp_path, pictures.small_pages(2), monkeypatch, deadline=deadline)
    assert calls and all(abs(given - (deadline - 20)) < 1 for given in calls)


# ---- AC-6 (d): a deadline that has passed ----

@pytest.mark.parametrize("pages,expected", [(1, []), (5, [f"Pictures 2{EN_DASH}5 not read: time limit."])])
def test_with_the_deadline_already_passed_the_profile_gets_a_note_that_says_why_and_no_worker_starts(
        tmp_path, monkeypatch, pages, expected):
    calls = stub_workers(monkeypatch)
    data = pictures.small_pages(pages) if pages > 1 else base.source_image()
    events = []
    note, receipt, ledger = run(tmp_path, data, monkeypatch, deadline=time.monotonic() - 5, events=events)
    assert calls == []
    text = body(note)
    assert "## Picture 1" in text and "No text could be read from picture 1: time limit." in text
    for line in expected:
        assert text.rstrip().endswith(line)
    # the note is published; having no text it has no chunk, and nothing in it needs one: its receipt is `ready` with no
    # chunk (SPEC-121 part 3). The unread picture is not hidden by that: it stays in the ledger and in the limits below.
    assert ledger == {"frame_time_limit": pages}
    assert (receipt["status"], receipt["reason"], receipt["chunks"]) == ("ready", None, [])
    assert receipt["image"]["limits"] == [{"first": 1, "last": pages, "reason": "frame_time_limit"}]
    assert base.lines_of(events, "PICTURE_FRAMES_NOT_READ") == [
        {"first_picture": 1, "pictures": pages, "reason": "frame_time_limit"}]
    assert "## Picture 2" not in text


def test_a_deadline_10_seconds_ahead_gives_the_same_note_since_no_worker_starts_with_under_20_seconds_left(
        tmp_path, monkeypatch):
    calls = stub_workers(monkeypatch)
    note, receipt, ledger = run(tmp_path, base.source_image(), monkeypatch, deadline=time.monotonic() + 10)
    assert calls == [] and "No text could be read from picture 1: time limit." in body(note)
    assert ledger == {"frame_time_limit": 1}


def test_the_first_worker_killed_at_the_reading_end_gives_the_same_note_under_the_profile(tmp_path, monkeypatch):
    def killed(n, png):
        raise common.ComparisonError("worker", "comparison_worker_timeout")

    stub_workers(monkeypatch, behaviour={1: killed})
    note, receipt, ledger = run(tmp_path, pictures.small_pages(3), monkeypatch)
    text = body(note)
    assert "No text could be read from picture 1: time limit." in text
    assert text.rstrip().endswith(f"Pictures 2{EN_DASH}3 not read: time limit.")
    assert ledger == {"frame_time_limit": 3} and receipt["image"]["limits"] == [
        {"first": 1, "last": 3, "reason": "frame_time_limit"}]


# ---- AC-8: without the profile, a file of which nothing was read falls back; one of which a frame was read does not ----

def test_without_the_profile_nothing_read_under_the_deadline_ends_the_attempt_as_today(tmp_path, monkeypatch):
    calls = stub_workers(monkeypatch)
    with pytest.raises(common.ComparisonError) as caught:
        run(tmp_path, base.source_image(), monkeypatch, deadline=time.monotonic() - 5, profile=False)
    assert (caught.value.stage, caught.value.reason) == ("scope", "comparison_image_timeout") and calls == []


def test_without_the_profile_the_first_worker_killed_ends_the_attempt_as_today(tmp_path, monkeypatch):
    def killed(n, png):
        raise common.ComparisonError("worker", "comparison_worker_timeout")

    stub_workers(monkeypatch, behaviour={1: killed})
    with pytest.raises(common.ComparisonError) as caught:
        run(tmp_path, pictures.small_pages(2), monkeypatch, profile=False)
    assert caught.value.reason == "comparison_worker_timeout"


def test_without_the_profile_a_file_with_frames_read_before_the_reading_end_gets_the_note_and_no_fallback(
        tmp_path, monkeypatch):
    clock = Clock(monkeypatch)

    def killed(n, png):
        clock.offset += 1000
        raise common.ComparisonError("worker", "comparison_worker_timeout")

    stub_workers(monkeypatch, behaviour={3: killed})
    note, receipt, ledger = run(tmp_path, pictures.small_pages(5), monkeypatch, deadline=clock() + 100, profile=False)
    assert pages_read(body(note)) == [1, 2] and body(note).rstrip().endswith(f"Pictures 3{EN_DASH}5 not read: time limit.")
    assert ledger["frame_time_limit"] == 3


# ---- AC-6 (e): the per-frame raster charge ----

def test_a_frame_that_does_not_fit_its_charge_is_shown_unread_and_the_others_are_read(tmp_path, monkeypatch):
    calls = stub_workers(monkeypatch)
    real, seen = trial.raster_bytes, []

    def refuse_second(width, height):
        seen.append((width, height))
        if len(seen) == 2:
            raise ValueError("comparison_image_raster_limit")
        return real(width, height)

    monkeypatch.setattr(trial, "raster_bytes", refuse_second)
    note, receipt, ledger = run(tmp_path, pictures.small_pages(3), monkeypatch)
    text = body(note)
    assert len(calls) == 2 and "Picture 2 not read: picture\\_limit." in text
    assert pages_read(text) == [1, 2] and "Invented line of page 1" in text
    assert receipt["image"]["unread"] == {"2": "picture_limit"} and "limits" not in receipt["image"]
    assert ledger == {"model_not_configured": 2}   # a picture over a size limit is not counted


def test_a_frame_whose_charge_does_not_fit_and_the_only_one_of_a_file_falls_back_without_the_profile(tmp_path, monkeypatch):
    stub_workers(monkeypatch, behaviour=None)
    monkeypatch.setattr(trial, "raster_bytes", lambda w, h: (_ for _ in ()).throw(ValueError("comparison_image_raster_limit")))
    with pytest.raises(common.ComparisonError, match="comparison_image_raster_limit"):
        run(tmp_path, base.source_image(), monkeypatch, profile=False)
    note, receipt, ledger = run(tmp_path / "profile", base.source_image(), monkeypatch, profile=True)
    assert "Picture 1 not read: picture\\_limit." in body(note) and ledger == {}


def test_each_frames_charge_is_bounded_alone_and_the_sum_of_a_file_is_not(tmp_path, monkeypatch):
    calls = stub_workers(monkeypatch)
    page, _ = pictures.scan(seed=3)
    image = Image.open(io.BytesIO(page))
    out = io.BytesIO()
    image.save(out, "TIFF", save_all=True, append_images=[image] * 4, compression="tiff_deflate")
    events = []
    note, receipt, ledger = run(tmp_path, out.getvalue(), monkeypatch, events=events)
    [preflight] = base.lines_of(events, "DOCLING_IMAGE_PREFLIGHT")
    one = trial.raster_bytes(1224, 1584)
    assert len(calls) == 5 and preflight["units"] == 5 and preflight["raster_bytes"] == 5 * one > trial.RASTER_BYTES
    assert "limits" not in receipt["image"] and receipt["metrics"]["worker_starts"] == 5


# ---- AC-5: a picture with no text says so ----

def counted(data, monkeypatch, tmp_path, *, roles=None, **options):
    note, receipt, ledger = run(tmp_path, data, monkeypatch, roles=roles, **options)
    return body(note), receipt, ledger


def no_items(n, png):
    reply = base.worker_reply(png)
    reply["metrics"]["ocr_cells"] = 0
    return reply | {"items": [], "chunks": []}


def test_a_frame_with_no_text_says_so_and_is_counted_once(tmp_path, monkeypatch):
    stub_workers(monkeypatch, behaviour={1: no_items})
    text, receipt, ledger = counted(base.source_image(), monkeypatch, tmp_path)
    assert "No text could be read from picture 1." in text and "not read: model" not in text
    assert ledger == {"model_not_configured": 1}      # no model has looked at it (SPEC-339)


def test_a_frame_whose_only_item_is_a_layout_region_has_no_text_either(tmp_path, monkeypatch):
    stub_workers(monkeypatch, region_only=True)
    text, receipt, ledger = counted(base.source_image(), monkeypatch, tmp_path)
    assert "Figure in picture 1" in text and "No text could be read from picture 1." in text
    assert ledger == {"model_not_configured": 1}      # no model has looked at it (SPEC-339)


def test_a_frame_with_text_keeps_its_line_count_and_reason(tmp_path, monkeypatch):
    stub_workers(monkeypatch)
    text, receipt, ledger = counted(base.source_image(), monkeypatch, tmp_path)
    assert "Invented line of page 1" in text and "No text could be read" not in text and "not read:" not in text
    assert ledger == {"model_not_configured": 1}


def refused_reading(reason):
    def read_visual(unit, ordinal, picture, native, session, trace, **options):
        return visual_input.VisualRefusal(reason, "VisualRefusal")

    return read_visual


def test_a_frame_with_no_text_is_counted_no_ocr_when_the_page_job_abstained_and_by_its_reason_when_a_rule_refused_it(tmp_path, monkeypatch):
    for reason in ("model_abstained", "egress_not_allowed"):
        stub_workers(monkeypatch, behaviour={1: no_items})
        monkeypatch.setattr(visual_input, "read_visual", refused_reading(reason))
        text, receipt, ledger = counted(base.source_image(), monkeypatch, tmp_path / reason, roles=base.recorded_roles())
        assert ledger == {"no_ocr" if reason == "model_abstained" else reason: 1}, reason
        assert "No text could be read from picture 1." in text
        # the page job's refusal stays in the receipt's ledger of readings
        assert {e["outcome"] for e in receipt["image"]["visual"]} == {reason}


def test_a_page_job_that_abstained_on_a_frame_with_text_keeps_today_which_is_no_count(tmp_path, monkeypatch):
    stub_workers(monkeypatch)
    monkeypatch.setattr(visual_input, "read_visual", refused_reading("model_abstained"))
    text, receipt, ledger = counted(base.source_image(), monkeypatch, tmp_path, roles=base.recorded_roles())
    assert ledger == {} and "No text could be read" not in text


def test_a_unit_the_normalizer_refuses_keeps_its_line_and_reason(tmp_path, monkeypatch):
    stub_workers(monkeypatch)
    real = visual_input.normalize_picture
    monkeypatch.setattr(visual_input, "normalize_picture", lambda source, unit, session: (
        visual_input.PictureRefusal("picture_malformed") if unit == 2 else real(source, unit=unit, session=session)))
    text, receipt, ledger = counted(pictures.small_pages(3), monkeypatch, tmp_path)
    assert "Picture 2 not read: picture\\_malformed." in text and "No text could be read" not in text
    assert ledger == {"model_not_configured": 2}   # frames 1 and 3 had text and no page model read them


def test_a_file_of_which_every_unit_the_normalizer_refused_is_refused_as_a_whole(tmp_path, monkeypatch):
    stub_workers(monkeypatch)
    jpeg = io.BytesIO()
    Image.new("RGB", (800, 600), (15, 25, 30)).save(jpeg, format="JPEG")
    with pytest.raises(common.ComparisonError, match="picture_malformed"):
        counted(jpeg.getvalue()[:2500], monkeypatch, tmp_path / "profile")
    # without the profile nothing changes: the note is published with the frame's line
    text, receipt, ledger = counted(jpeg.getvalue()[:2500], monkeypatch, tmp_path / "plain", profile=False)
    assert "Picture 1 not read: picture\\_malformed." in text


def test_a_limits_range_never_names_a_frame_with_its_own_section(tmp_path, monkeypatch):
    """Frame 1 read, frame 2's worker killed at the reading end, frame 3 refused by the normalizer, frame 4 staged."""
    clock = Clock(monkeypatch)
    real = visual_input.normalize_picture
    monkeypatch.setattr(visual_input, "normalize_picture", lambda source, unit, session: (
        visual_input.PictureRefusal("picture_malformed") if unit == 3 else real(source, unit=unit, session=session)))
    def killed(n, png):
        clock.offset += 1000
        raise common.ComparisonError("worker", "comparison_worker_timeout")

    stub_workers(monkeypatch, behaviour={2: killed})
    text, receipt, ledger = counted(pictures.small_pages(4), monkeypatch, tmp_path)
    assert "Picture 3 not read: picture\\_malformed." in text
    assert "Picture 2 not read: time limit." in text and "Picture 4 not read: time limit." in text
    assert "Pictures 2" not in text
    assert ledger == {"frame_time_limit": 2, "model_not_configured": 1}
    assert receipt["image"]["limits"] == [{"first": 2, "last": 2, "reason": "frame_time_limit"},
                                          {"first": 4, "last": 4, "reason": "frame_time_limit"}]


def granite_frame_without_ocr_item(monkeypatch):
    def reply(n, png):
        return base.worker_reply(png) | {"items": [], "chunks": []}

    stub_workers(monkeypatch, behaviour={1: reply})
    return base.granite_on(monkeypatch)


def test_a_frame_granite_read_has_text_though_the_ocr_found_no_item(tmp_path, monkeypatch):
    granite_frame_without_ocr_item(monkeypatch)
    text, receipt, ledger = counted(base.source_image(), monkeypatch, tmp_path)
    assert "Granite reading" in text and "No text could be read" not in text
    assert ledger == {"model_not_configured": 1}


def test_a_frame_whose_granite_reply_was_refused_at_rendering_is_judged_on_what_is_left_and_counted_once(tmp_path, monkeypatch):
    granite_frame_without_ocr_item(monkeypatch)
    real = common.render

    def render(items, name, **kwargs):
        if any(item["id"].startswith("picture-1/granite/") for item in items):
            raise common.ComparisonError("render", "comparison_item_invalid")
        return real(items, name, **kwargs)

    monkeypatch.setattr(common, "render", render)
    spy = []
    original = trial.note_unread_pictures
    monkeypatch.setattr(trial, "note_unread_pictures", lambda *a, **k: spy.append(1) or original(*a, **k))
    text, receipt, ledger = counted(base.source_image(), monkeypatch, tmp_path)
    assert "Granite reading" not in text and "No text could be read from picture 1." in text
    assert ledger == {"model_not_configured": 1} and spy == [1]       # the count is made once, after the last compose


# ---- AC-7: the host relays the new lines ----

def test_the_two_new_lines_pass_the_hosts_vocabulary_and_values_of_another_form_do_not(tmp_path, monkeypatch):
    import trace_support

    stub_workers(monkeypatch)
    events = []
    run(tmp_path, pictures.small_pages(17), monkeypatch, events=events)
    [line] = base.lines_of(events, "PICTURE_FRAMES_NOT_READ")
    text = " ".join(f"{k}={v}" for k, v in line.items())
    trace_support.check_vocabulary(f"[IMP:9][convert][PICTURE_FRAMES_NOT_READ] {text}")
    trace_support.check_vocabulary("[IMP:8][convert][PICTURE_OCR_SCALED] pictures=1 smallest_scale=2.254 largest_side_px=2048")
    for bad in ("3.000", "0.900", "2.25", "wide"):
        with pytest.raises(AssertionError):
            trace_support.check_vocabulary(f"[IMP:8][convert][PICTURE_OCR_SCALED] pictures=1 smallest_scale={bad} largest_side_px=2048")


def test_the_three_reasons_are_listed_and_counted_not_one_the_page_job_was_never_due():
    from memory_os import not_run as module

    vocabulary = json.loads((__import__("pathlib").Path(__file__).parent / "fixtures" / "host_vocabulary.json").read_text())
    for reason in ("frame_limit", "frame_bytes_limit", "frame_time_limit"):
        assert reason in vocabulary["trace_only_reasons"] and reason not in module.NOT_DUE
    assert vocabulary["keys"]["smallest_scale"] == "ocr_scale" and vocabulary["keys"]["largest_side_px"] == "counter"
    assert vocabulary["forms"]["ocr_scale"]["sample"] == "2.254"


def test_without_the_profile_a_file_of_which_nothing_was_read_falls_back_though_its_first_unit_was_refused(
        tmp_path, monkeypatch):
    """Unit 1 refused by the normalizer, then the time passes before unit 2 is staged: no frame was read."""
    clock = Clock(monkeypatch)
    real = visual_input.normalize_picture

    def normalize(source, unit, session):
        if unit == 1:
            clock.offset += 1000
            return visual_input.PictureRefusal("picture_malformed")
        return real(source, unit=unit, session=session)

    monkeypatch.setattr(visual_input, "normalize_picture", normalize)
    calls = stub_workers(monkeypatch)
    with pytest.raises(common.ComparisonError) as caught:
        run(tmp_path, pictures.small_pages(3), monkeypatch, profile=False)
    assert (caught.value.stage, caught.value.reason) == ("scope", "comparison_image_timeout") and calls == []
