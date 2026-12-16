"""Standalone-image trial bounds, original-unit provenance and outgoing request contract."""

import base64
import copy
import io
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from PIL import Image

from memory_os import visual_input
from memory_os.door import UNIT_IDENTIFIERS
from memory_os.converters import docling_comparison as common, docling_image_trial as trial
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note


class AllowSynthetic:
    layer = "synthetic"

    def decide(self, provider, material, model, digest):
        return SimpleNamespace(allowed=True, pages=None, allows_ordinal=lambda n: True)


def recorded_roles():
    return ModelRoles(page_role=Role("deepseek/deepseek-v4.1-flash", "http://127.0.0.1:1", "", provider="test"),
                      policy=AllowSynthetic())


def source_image(count=1, *, size=(80, 40), distinct=True):
    frames = [Image.new("RGB", size, ((10 + i if distinct else 10), 40, 60)) for i in range(count)]
    out = io.BytesIO()
    if count == 1:
        frames[0].save(out, format="PNG")
    else:
        frames[0].save(out, format="TIFF", save_all=True, append_images=frames[1:])
    return out.getvalue()


def worker_reply(png, text="Independent local OCR"):
    with Image.open(io.BytesIO(png)) as im:
        w, h = im.size
    item = {"id": "#/texts/0", "kind": "paragraph", "text": text,
            "location": {"page": 1, "bbox": {"l": 1.2, "r": 5.8, "t": h - 1.2, "b": h - 5.8,
                                              "coord_origin": "BOTTOMLEFT"}}}
    # SPEC-118: the worker echoes the OCR scale it used, in thousandths (3000 for a frame it set nothing for).
    milli = trial.ocr_scale_milli(w, h)
    return {"items": [item], "chunks": [[item["id"]]], "versions": dict(trial.PINS),
            "metrics": {"dimensions": [w, h], "ocr_cells": 1, "transport_sha256": trial.sha(png),
                        "ocr_scale_milli": milli}}


def run(tmp_path, data, roles=None, *, confirm=lambda: None, trace=lambda *a, **k: None):
    source = tmp_path / "blob"
    source.write_bytes(data)
    digest = trial.sha(data)
    cfg = common.Trial(tmp_path, tmp_path / "python", tmp_path / "tokenizer", trial.MODE)
    note, _, proof = trial.prepare(cfg, str(source), digest, 2, "unitA", roles or ModelRoles(), trace,
                                   confirm_attempt=confirm)
    receipt = trial.read_receipt(tmp_path, digest, 2, "unitA", note, proof)
    return note, receipt, proof


def test_pixel_boxes_have_independent_scales_and_explicit_origins():
    bbox = {"l": 10.1, "t": 58.8, "r": 50.1, "b": 19.2, "coord_origin": "BOTTOMLEFT"}
    assert trial.pixel_box(bbox, (100, 80), (300, 400)) == {
        "normalized_box": [10, 21, 51, 61], "displayed_box": [30, 106, 151, 304]}
    for bad in (dict(l=-1), dict(r=101), dict(t=10), dict(coord_origin="INVALID"), dict(r=float("nan"))):
        with pytest.raises(ValueError, match="geometry_invalid"):
            trial.pixel_box(bbox | bad, (100, 80), (300, 400))


def test_repeated_content_keeps_each_unit_and_empty_neighbor(tmp_path, monkeypatch):
    index = 0
    def worker(cfg, kind, png, **kwargs):
        nonlocal index
        index += 1
        reply = worker_reply(png)
        if index == 2:
            reply.update(items=[], chunks=[])
        return reply
    monkeypatch.setattr(common, "read_worker", worker)
    data = source_image(3, distinct=False)
    note, report, proof = run(tmp_path, data)
    assert report["reason"] is None
    header, body = split_note(note)
    assert [u["picture"] for u in header["pictures"]] == [1, 2, 3]
    assert body.count("Independent local OCR") == 2 and "No text could be read from picture 2." in body
    chunks = report["chunks"]
    assert [c["headings"] for c in chunks] == [["Picture 1"], ["Picture 2"], ["Picture 3"]]
    b = body.encode()
    assert b"".join(b[c["start_byte"]:c["end_byte"]] for c in chunks) == b
    for n, chunk in enumerate(chunks, 1):
        assert b[chunk["start_byte"]:].startswith(f"## Picture {n}".encode())
    ocr = [r for r in report["items"] if r["location"]["origin"] == "ocr"]
    assert [r["location"]["picture"] for r in ocr] == [1, 3]
    assert [r["location"]["docling_ref"] for r in ocr] == ["#/texts/0", "#/texts/0"]
    assert all(b[r["start_byte"]:r["end_byte"]].decode() == "Independent local OCR" for r in ocr)
    assert not any(e.get("requests") for e in report["image"]["visual"])
    for epoch, unit in ((1, "unitA"), (2, "unitB")):
        with pytest.raises(common.ComparisonError, match="receipt_invalid"):
            trial.read_receipt(tmp_path, trial.sha(data), epoch, unit, note, proof)
    target = tmp_path / f"{trial.sha(data)}.2.json"
    original = target.read_bytes()
    for field in ("range", "ordinal", "pixels"):
        changed = copy.deepcopy(report)
        if field == "range":
            changed["items"][0]["end_byte"] += 1
        elif field == "ordinal":
            changed["items"][0]["location"]["picture"] = 3
        else:
            changed["image"]["pixels"]["1"]["sha256"] = "0" * 64
        target.write_text(json.dumps(changed))
        with pytest.raises(common.ComparisonError, match="receipt_invalid"):
            trial.read_receipt(tmp_path, trial.sha(data), 2, "unitA", note, proof)
    target.write_bytes(original)


def test_scale_edge_and_per_frame_preflight_before_any_worker(tmp_path, monkeypatch):
    calls = []
    def worker(cfg, kind, png, **kwargs):
        calls.append(1)
        return worker_reply(png)
    monkeypatch.setattr(common, "read_worker", worker)
    run(tmp_path, source_image(size=(1733, 15)))
    assert calls == [1]
    # SPEC-118: a strip over the old limit is read, at the largest scale whose boxes stay inside it (2.966).
    (tmp_path / "strip").mkdir()
    note, report, _ = run(tmp_path / "strip", source_image(size=(1734, 15)))
    assert calls == [1, 1] and report["image"]["pixels"]["1"]["ocr_scale"] == 2.966 and report["status"] == "ready"
    # Each frame fits and each is read by its own worker one after another: their sum is no longer a bound (part 6).
    (tmp_path / "two").mkdir()
    note, report, _ = run(tmp_path / "two", source_image(2, size=(1300, 1100)))
    assert calls == [1, 1, 1, 1] and "limits" not in report["image"]
    assert [header["picture"] for header in split_note(note)[0]["pictures"]] == [1, 2]
    # A frame that does not fit at scale 2 is refused whatever its file (none that `normalize_picture` makes).
    with pytest.raises(ValueError, match="raster_limit"):
        trial.raster_bytes(2600, 2600)


def test_visual_uses_the_exact_frame_and_only_its_prior_accepted_scan(tmp_path, monkeypatch):
    replies = []
    monkeypatch.setattr(common, "read_worker", lambda c,k,p,**kw: worker_reply(p, "PRIVATE-OCR-SENTINEL"))
    def ask(self, system, user, schema, timeout, **kwargs):
        replies.append(user)
        if len(replies) <= 2:
            return {"text": f"Accepted scan number {len(replies)}", "claims": [], "credits": []}
        return {"kind": "scene", "summary": "", "prose": "Two blue rectangles.", "nodes": [], "edges": [],
                "callouts": [], "chart": {"unit": "", "categories": [], "series": []}}
    monkeypatch.setattr(Role, "ask", ask)
    data = source_image(2)
    note, report, _ = run(tmp_path, data, recorded_roles())
    assert [e["outcome"] for e in report["image"]["visual"]] == ["accepted"] * 4
    assert "PRIVATE-OCR-SENTINEL" in note
    for i, request in enumerate(replies):
        n = i % 2 + 1
        assert "PRIVATE-OCR-SENTINEL" not in json.dumps(request)
        sent = base64.b64decode(request[1]["image_url"]["url"].split(",")[1], validate=True)
        expected = visual_input.normalize_picture(data, unit=n)
        assert sent == expected.data
        assert [x["text"] for x in request[2:]] == ([f"Accepted scan number {n}"] if i >= 2 else [])
        assert len(request) == (3 if i >= 2 else 2)
    assert all(e.get("requests") == 1 for e in report["image"]["visual"])


def test_inline_marker_and_zero_proposals_preserve_distinct_base(tmp_path, monkeypatch):
    roles = recorded_roles()
    monkeypatch.setattr(Role, "ask", lambda *a, **k: pytest.fail("reserved marker dispatched"))
    monkeypatch.setattr(common, "read_worker", lambda c,k,p,**kw: worker_reply(p, "literal mdfy-v3-0-marker"))
    note, report, _ = run(tmp_path, source_image(), roles)
    assert "mdfy-v3-0-marker" in note and report["reason"] == "comparison_reserved_marker"
    assert report["image"]["visual"] == []
    monkeypatch.setattr(common, "read_worker", lambda c,k,p,**kw: worker_reply(p) | {"chunks": []})
    note, report, _ = run(tmp_path, source_image())
    assert "Independent local OCR" in note and report["reason"] == "comparison_chunks_missing"


def test_changed_source_or_epoch_at_role_dispatch_is_not_sent(tmp_path, monkeypatch):
    from memory_os.reader import SourceError
    monkeypatch.setattr(common, "read_worker", lambda c,k,p,**kw: worker_reply(p))
    monkeypatch.setattr(Role, "ask", lambda *a, **k: pytest.fail("sent after identity changed"))
    obsolete = False
    def confirm():
        if obsolete:
            raise RuntimeError("superseded")
    def supersede(importance, event, **facts):
        nonlocal obsolete
        if event == "PAGE_MODEL_STARTED":
            obsolete = True
    with pytest.raises(common.ComparisonError, match="obsolete_unit"):
        run(tmp_path, source_image(), recorded_roles(), confirm=confirm, trace=supersede)
    def replace_source(importance, event, **facts):
        if event == "PAGE_MODEL_STARTED":
            (tmp_path / "blob").write_bytes(b"new source")
    with pytest.raises(SourceError, match="source_changed"):
        run(tmp_path, source_image(), recorded_roles(), trace=replace_source)
    assert not list(tmp_path.glob("*.json"))


def test_ordinal_binding_and_restricted_gate_precede_candidate(tmp_path, monkeypatch):
    data = source_image()
    key = trial.sha(data), 3, "conversion"
    png = visual_input.normalize_picture(data)
    frame = trial.Frame(*key, 1, trial.sha(png.data), png)
    for wrong in (replace(frame, picture=2), replace(frame, epoch=2), replace(frame, source="x"),
                  replace(frame, normalized=replace(png, data=png.data + b"changed"))):
        with pytest.raises(ValueError, match="binding_invalid"):
            trial.verified_frame(wrong, key, 1)
    restricted = ModelRoles(allowed_digest=key[0], allowed_pages=frozenset({1}))
    assert not trial.trial_allowed(restricted, key[0])
    monkeypatch.setattr(visual_input, "inspect_picture", lambda *a, **k: pytest.fail("restricted source opened"))
    with pytest.raises(common.ComparisonError, match="policy_invalid"):
        run(tmp_path, data, restricted)


def test_corrupt_headers_and_pixels_keep_distinct_outcomes(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "read_worker", lambda *a, **k: pytest.fail("corrupt image reached worker"))
    with pytest.raises(common.ComparisonError, match="picture_unsupported"):
        run(tmp_path, b"unrecognized bytes")
    with pytest.raises(common.ComparisonError, match="empty_source"):
        run(tmp_path, b"")
    image = Image.new("RGB", (800, 600), (15, 25, 30))
    encoded = io.BytesIO()
    image.save(encoded, format="JPEG")
    # SPEC-118 part 7.4: under the profile a file of which the normalizer refused every unit is refused as a whole.
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    with pytest.raises(common.ComparisonError, match="picture_malformed"):
        run(tmp_path, encoded.getvalue()[:2500])
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
    (tmp_path / "plain").mkdir()
    note, report, _ = run(tmp_path / "plain", encoded.getvalue()[:2500])
    assert r"picture\_malformed" in note and report["image"]["unread"] == {"1": "picture_malformed"}
    assert report["metrics"]["worker_starts"] == 0


def test_denied_source_and_ordinal_exhaustion_and_abstention_have_no_context(monkeypatch):
    from time import monotonic

    data = source_image(2)
    key = (trial.sha(data), 1, "stable")
    roles = recorded_roles()
    session = visual_input.open_visual_session(roles, key[0])
    info, frames, _, _ = trial.stage_frames(data, key, session, lambda *a, **k: None, monotonic()+30)
    assert len(info.units) == 2
    sent = []

    def ask(self, system, user, schema, timeout):
        sent.append(user)
        if len(sent) == 1:
            # Blank scan refuses in the ordinary visual validation layer.
            return {"text": "", "claims": [], "credits": []}
        return {"kind": "scene", "summary": "", "prose": "A dark rectangle.", "nodes": [], "edges": [],
                "callouts": [], "chart": {"unit": "", "categories": [], "series": []}}

    monkeypatch.setattr(Role, "ask", ask)
    restricted = ModelRoles(page_role=roles.page_role, allowed_digest=key[0], allowed_pages=frozenset({1}))
    def inspect(scope, start=0):
        session = visual_input.open_visual_session(scope, key[0])
        session.requests = start
        return trial.read_units(frames, key, scope, session, lambda: None, lambda *a, **kw: None)[1]

    outcomes = inspect(restricted)
    assert [e["outcome"] for e in outcomes if e["picture"] == 2] == ["visual_unit_not_authorized"] * 2
    assert len(sent) == 2 and len(sent[-1]) == 2 and outcomes[2]["context_sha256"] is None
    assert all(e["outcome"] == "source_not_authorized" for e in inspect(replace(restricted, allowed_digest="0"*64)))
    assert all(e["outcome"] == "model_budget" for e in inspect(roles, 16))
    assert len(sent) == 2


def test_remote_visual_role_requires_the_approved_flash_and_exact_fallbacks():
    route = ["wafer", "deepinfra"]
    options = {"order": route, "only": route, "allow_fallbacks": False}
    valid = Role("deepseek/deepseek-v4.1-flash", "https://openrouter.ai/api/v1", "",
                 {"provider": options})
    trial.check_recipient(valid)
    for invalid in (replace(valid, endpoint="https://example.invalid"),
                    replace(valid, name="another-model"),
                    replace(valid, request={"provider": options | {"allow_fallbacks": True}}),
                    replace(valid, request={"provider": options | {"only": ["wafer", "other"]}})):
        with pytest.raises(common.ComparisonError, match="recipient_invalid"):
            trial.check_recipient(invalid)


# ---- SPEC-115: a local model reads a picture in which the OCR found text ----

import stat
import time

from memory_os.converters import granite_child, granite_route as granite


@pytest.fixture(autouse=True)
def granite_off():
    granite.reset()
    yield
    granite.reset()


def unit_trace(lines):
    """The door's unit trace in shape: `door.UNIT_IDENTIFIERS` go with every line, so a fact of the same name is a
    duplicate keyword (TypeError). The lines are kept without them."""
    def record(importance, block, **facts):
        lines.append((block, {k: v for k, v in facts.items() if k not in UNIT_IDENTIFIERS}))

    def trace(importance, block, /, **facts):
        record(importance, block, **dict.fromkeys(UNIT_IDENTIFIERS, "x"), **facts)

    return trace


def run_default(tmp_path, data, roles=None, *, deadline=None, events=None):
    """The default route (SPEC-090): the trial-only guards do not apply."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "blob"
    source.write_bytes(data)
    digest = trial.sha(data)
    cfg = common.Trial(tmp_path, tmp_path / "python", tmp_path / "tokenizer", trial.MODE, default=True)
    lines = events if events is not None else []
    note, _, proof = trial.prepare(cfg, str(source), digest, 2, "unitA", roles or ModelRoles(),
                                   unit_trace(lines),
                                   confirm_attempt=lambda: None, deadline=deadline)
    return note, trial.read_receipt(tmp_path, digest, 2, "unitA", note, proof), proof


def lines_of(events, block):
    return [facts for name, facts in events if name == block]


def ocr_worker(monkeypatch, *, cells=1, region=False):
    def worker(cfg, kind, png, **kwargs):
        reply = worker_reply(png, "Independent local OCR")
        reply["metrics"]["ocr_cells"] = cells
        if cells == 0:
            reply.update(items=[], chunks=[])
        if region:
            reply["items"].append({"id": "#/pictures/0", "kind": "region", "label": "picture",
                                   "location": {"page": 1, "bbox": {"l": 20, "r": 40, "t": 5, "b": 15,
                                                                    "coord_origin": "TOPLEFT"}}})
        return reply
    monkeypatch.setattr(common, "read_worker", worker)


def granite_on(monkeypatch, texts=("Granite reading", "second line"), failure=None):
    granite.install(granite.State("/granite/python", "/granite/weights", "available", "-"))
    calls = []

    def call_worker(state, pages, budget):
        calls.append(budget)
        if failure is not None:
            raise failure
        return {"manifest_sha256": granite_child.MANIFEST_SHA256, "versions": {}, "peak_mib": 1,
                "pages": [{"key": key, "sha256": digest, "outcome": "read", "tokens": 7, "scaled": 1, "duration_ms": 3,
                           "items": [{"n": n, "kind": "paragraph", "text": text, "box": [16, 16 + 20 * n, 256, 30 + 20 * n]}
                                     for n, text in enumerate(texts, 1)], "words": [], "aligned": 0, "unaligned": 0}
                          for key, digest, _ in pages]}

    monkeypatch.setattr(granite, "call_worker", call_worker)
    return calls


def test_granite_reads_a_picture_and_its_items_take_the_place_of_the_ocrs(tmp_path, monkeypatch):
    ocr_worker(monkeypatch, region=True)
    granite_on(monkeypatch)
    events = []
    data = source_image(size=(80, 40))
    note, report, _ = run_default(tmp_path, data, events=events)
    header, body = split_note(note)
    assert "Granite reading" in body and "second line" in body and "Independent local OCR" not in body
    assert "Figure in picture 1" in body and "local model" in body and body.index("local model") < body.index("Granite reading")
    ids = [item["id"] for item in report["items"]]
    assert ids[0] == "picture-1/heading" and "picture-1/#/pictures/0" in ids
    assert "picture-1/#/texts/0" not in ids and "picture-1/granite/1" in ids and "picture-1/granite/label" in ids
    mine = [item for item in report["items"] if item["id"] in ("picture-1/granite/1", "picture-1/granite/2")]
    assert [item["location"]["origin"] for item in mine] == ["granite", "granite"]
    place = mine[0]["location"]
    assert place["picture"] == 1 and place["page"] == 1 and len(place["pixel_sha256"]) == 64
    assert place["normalized_box"][0] >= 0 and place["displayed_box"] and place["bbox"]["coord_origin"] == "TOPLEFT"
    assert place["bbox"]["r"] <= 80 and place["bbox"]["b"] <= 40
    assert report["reason"] is None and report["status"] == "ready" and report["chunks"]
    assert report["image"]["granite"]["pictures"]["1"]["outcome"] == "read"
    assert report["metrics"]["docling_proposals"] == [["picture-1/#/texts/0"]]
    assert lines_of(events, "GRANITE_READ_STARTED") == [{"kind": "image", "pages": 1, "kept_ocr": 0,
                                                         "budget_ms": lines_of(events, "GRANITE_READ_STARTED")[0]["budget_ms"]}]
    [line] = lines_of(events, "GRANITE_PAGE_READ")
    assert line["picture"] == 1 and line["outcome"] == "read" and line["scaled"] == 1 and line["items"] == 2
    assert lines_of(events, "GRANITE_READ_FINISHED")[0]["outcome"] == "done"
    assert "Granite reading" not in repr(events)


def test_a_picture_the_ocr_found_nothing_in_is_not_sent_and_writes_no_granite_line(tmp_path, monkeypatch):
    ocr_worker(monkeypatch, cells=0)
    calls = granite_on(monkeypatch)
    events = []
    note, report, _ = run_default(tmp_path, source_image(), events=events)
    assert calls == [] and not any(name.startswith("GRANITE") for name, _ in events)
    assert "No text could be read from picture 1." in note and "granite" not in report["image"]


def test_the_page_models_readings_stay_beside_granites(tmp_path, monkeypatch):
    ocr_worker(monkeypatch)
    granite_on(monkeypatch)
    replies = []

    def ask(self, system, user, schema, timeout, **kwargs):
        replies.append(user)
        if len(replies) == 1:
            return {"text": "Page model scan text", "claims": [], "credits": []}
        return {"kind": "scene", "summary": "", "prose": "Two blue rectangles.", "nodes": [], "edges": [],
                "callouts": [], "chart": {"unit": "", "categories": [], "series": []}}

    monkeypatch.setattr(Role, "ask", ask)
    note, report, _ = run_default(tmp_path, source_image(), recorded_roles())
    assert "Page model scan text" in note and "Granite reading" in note and "Independent local OCR" not in note
    assert "Granite reading" not in json.dumps(replies)


@pytest.mark.parametrize("failure", [granite.GraniteFailure("granite_worker_timeout"),
                                     granite.GraniteFailure("granite_metal_unavailable")])
def test_a_granite_failure_leaves_the_pictures_note_as_it_is_without_granite(tmp_path, monkeypatch, failure):
    ocr_worker(monkeypatch)
    reference, _, _ = run_default(tmp_path / "reference", source_image())
    granite_on(monkeypatch, failure=failure)
    events = []
    note, report, _ = run_default(tmp_path / "failed", source_image(), events=events)
    assert note == reference and report["status"] == "ready"
    [finished] = lines_of(events, "GRANITE_READ_FINISHED")
    assert finished["granite_reason"] == failure.reason and finished["count"] == 0
    assert report["image"]["granite"]["reason"] == failure.reason


def test_a_picture_with_an_attempt_deadline_34_seconds_away_starts_no_worker(tmp_path, monkeypatch):
    ocr_worker(monkeypatch)
    calls = granite_on(monkeypatch)
    events = []
    note, report, _ = run_default(tmp_path, source_image(), deadline=time.monotonic() + 34, events=events)
    assert calls == [] and "Independent local OCR" in note and report["status"] == "ready"
    [finished] = lines_of(events, "GRANITE_READ_FINISHED")
    assert finished == {"outcome": "timeout", "count": 0, "granite_reason": "granite_no_time",
                        "class": "-", "duration_ms": finished["duration_ms"], "peak_mib": 0}
    assert granite.active() is not None


def test_a_worker_that_never_returns_is_killed_before_the_attempt_deadline_and_the_attempt_still_ends_done(
        tmp_path, monkeypatch):
    ocr_worker(monkeypatch)
    sleeper = tmp_path / "sleeper"
    sleeper.write_text("#!/bin/sh\nsleep 60\n")
    sleeper.chmod(sleeper.stat().st_mode | stat.S_IXUSR)
    granite.install(granite.State(str(sleeper), str(tmp_path), "available", "-"))
    monkeypatch.setattr(granite, "GRANITE_DEADLINE_MARGIN", 3)
    monkeypatch.setattr(granite, "GRANITE_PAGE_MIN", 1)
    monkeypatch.setattr(granite, "GRANITE_KILL_GRACE", 1)
    events = []
    started = time.monotonic()
    note, report, _ = run_default(tmp_path / "run", source_image(), deadline=started + 8, events=events)
    elapsed = time.monotonic() - started
    assert 4 < elapsed < 8 and "Independent local OCR" in note and report["status"] == "ready"
    assert lines_of(events, "GRANITE_READ_FINISHED")[0]["granite_reason"] == "granite_worker_timeout"
    assert granite.active() is not None   # a timeout turns nothing off


def test_a_render_that_raises_with_granite_items_is_redone_without_them(tmp_path, monkeypatch):
    ocr_worker(monkeypatch)
    reference, _, _ = run_default(tmp_path / "reference", source_image())
    granite_on(monkeypatch)
    real = common.render

    def render(items, name, **kwargs):
        if any(item["id"].startswith("picture-1/granite/") for item in items):
            raise common.ComparisonError("render", "comparison_item_invalid")
        return real(items, name, **kwargs)

    monkeypatch.setattr(common, "render", render)
    events = []
    note, report, _ = run_default(tmp_path / "redone", source_image(), events=events)
    assert note == reference
    [finished] = lines_of(events, "GRANITE_READ_FINISHED")
    assert finished["outcome"] == "failed" and finished["granite_reason"] == "granite_reply_invalid" and finished["count"] == 0


def test_a_render_that_fails_for_good_still_writes_the_granite_finish_line(tmp_path, monkeypatch):
    ocr_worker(monkeypatch)
    calls = granite_on(monkeypatch)
    real = common.render

    def render(items, name, **kwargs):
        if calls:   # after the Granite read, whatever the items are
            raise common.ComparisonError("render", "comparison_item_invalid")
        return real(items, name, **kwargs)

    monkeypatch.setattr(common, "render", render)
    events = []
    try:
        run_default(tmp_path, source_image(), events=events)
    except common.ComparisonError:
        pass
    [finished] = lines_of(events, "GRANITE_READ_FINISHED")
    assert finished["granite_reason"] == "granite_reply_invalid"
