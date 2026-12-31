"""A large PDF becomes a note: the limits, the time of the worker, the pictures left out and how they are counted.

No worker and no model: the limits are read from the code, the worker's time from the call, the pictures from stubs of
the pieces around them. The conversions of large files are measured by hand."""

import base64
import json
import os
import runpy
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from memory_os import not_run
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.converters import docling_route, pdf_text
from memory_os.reader import MAX_SOURCE_BYTES

from test_spec117_copy import A4, blank_pdf

CHILD = Path(office.__file__).with_name("docling_structured_child.py")
child = runpy.run_path(str(CHILD))
MIB = 1024 * 1024
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 8).decode()


def test_the_limits_of_the_host_and_of_the_worker_are_the_same_numbers():
    # The worker imports nothing of the host, so the numbers are kept equal by this test.
    assert office.PDF_PAGE_LIMIT == child["PAGE_LIMIT"] == 600
    assert office.WORKER_INPUT_LIMIT == child["INPUT_LIMIT"] == MAX_SOURCE_BYTES == 50 * MIB
    assert cmp.PDF_ITEM_LIMIT == child["PDF_ITEM_LIMIT"] == 16384
    # Other kinds keep theirs.
    assert child["ITEM_LIMIT"] == 8192 and child["OTHER_PAGE_LIMIT"] == 128 and cmp.SOURCE_LIMIT == 16 * MIB
    assert child["IMAGE_LIMIT"] == 24 * MIB


def test_a_pdf_of_600_pages_is_admitted_and_one_of_601_is_held_before_any_worker():
    assert len(office.pdf_geometry(blank_pdf(*([A4] * 600)))["pages"]) == 600
    for check in (office.pdf_geometry, office.pdf_oversized):
        with pytest.raises(office.Held) as error:
            check(blank_pdf(*([A4] * 601)))
        assert error.value.args[0] == "comparison_office_pdf_page_limit"


@pytest.mark.parametrize("pages,setting,seconds", [
    (None, None, 240), (1, None, 240), (24, None, 240), (25, None, 250), (60, None, 600), (90, None, 900),
    (320, None, 900), (600, None, 900),
    (25, "300", 300), (320, "1200", 1200), (600, "100", 900), (24, "30", 240),
])
def test_the_workers_time_is_the_larger_of_the_setting_and_ten_seconds_a_page_at_most_900(monkeypatch, pages, setting, seconds):
    monkeypatch.delenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", raising=False)
    if setting is not None:
        monkeypatch.setenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", setting)
    assert docling_route.worker_seconds(pages) == seconds


def spy_timeout(tmp_path, monkeypatch, pages, deadline=None):
    python, sandbox = tmp_path / "python", tmp_path / "sandbox-exec"
    for path in (python, sandbox):
        path.write_bytes(b"x")
    python.chmod(0o755)
    monkeypatch.setattr(cmp, "SANDBOX", str(sandbox))
    given = []

    def run(command, **kwargs):
        given.append(kwargs["timeout"])
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(cmp.subprocess, "run", run)
    trial = cmp.Trial(tmp_path, python, tmp_path / "tokenizer.json", office.MODE, default=True)
    with pytest.raises(cmp.ComparisonError) as error:
        cmp.read_worker(trial, "pdf", b"%PDF", deadline=deadline, pages=pages)
    assert error.value.reason == "comparison_worker_timeout"
    return given[0]


@pytest.mark.parametrize("pages,seconds", [(None, 240), (24, 240), (25, 250), (320, 900), (600, 900)])
def test_the_worker_is_given_the_time_of_its_pages(tmp_path, monkeypatch, pages, seconds):
    monkeypatch.delenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", raising=False)
    assert spy_timeout(tmp_path, monkeypatch, pages) == seconds


def test_a_near_deadline_still_cuts_the_time_of_a_large_file(tmp_path, monkeypatch):
    monkeypatch.delenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", raising=False)
    given = spy_timeout(tmp_path, monkeypatch, 600, deadline=cmp.monotonic() + 100)
    assert 95 <= given <= 100


# ---- the pictures a PDF leaves out ----

def stub_page(area, scan):
    """A page of the worker's result with no text and one bitmap that covers `scan` of its area."""
    box = SimpleNamespace(area=lambda: area * scan)
    return SimpleNamespace(
        page_no=0, size=SimpleNamespace(width=100, height=100), cells=[],
        parsed_page=SimpleNamespace(bitmap_resources=[SimpleNamespace(rect=SimpleNamespace(to_bounding_box=lambda: box))]))


def scan_pass(monkeypatch, sizes, limit):
    pass_ = child["scan_pass"]
    monkeypatch.setitem(pass_.__globals__, "IMAGE_LIMIT", limit)
    monkeypatch.setitem(pass_.__globals__, "scan_png", lambda scans, ordinal: b"x" * sizes[ordinal])
    pages = []
    for ordinal in sizes:
        page = stub_page(10_000, 1.0)
        page.page_no = ordinal
        pages.append(page)
    metrics = {"ocr_pages": [], "ocr_regions": [], "losses": []}
    assets, total = pass_(SimpleNamespace(pages=pages), 0, metrics, blank_pdf((100, 100)))
    return assets, total, metrics


def test_a_scan_past_the_total_keeps_its_place_with_no_image_and_is_recorded(monkeypatch):
    assets, total, metrics = scan_pass(monkeypatch, {1: 40, 2: 40, 3: 40}, limit=100)
    assert sorted(assets) == [1, 2, 3] and total == 80
    assert "image" in assets[1] and "image" in assets[2] and "image" not in assets[3]
    assert assets[3]["id"] == "full-page-scan:3" and assets[3]["text"] == "Full-page scan · page 3"
    assert assets[3]["location"]["page"] == 3 and assets[3]["supplement"] is True
    assert {"page": 3, "reason": "image-byte-limit"} in metrics["losses"]
    assert [loss["page"] for loss in metrics["losses"] if loss["reason"] == "image-byte-limit"] == [3]


def test_scans_under_the_total_are_all_kept_and_leave_no_loss(monkeypatch):
    assets, total, metrics = scan_pass(monkeypatch, {1: 40, 2: 40}, limit=100)
    assert all("image" in asset for asset in assets.values()) and total == 80
    assert [loss["reason"] for loss in metrics["losses"]] == ["scan-text-unavailable"] * 2


# ---- the words of a place, and what counts as a loss ----

def pdf_admission(pages=3, routes=None):
    native = SimpleNamespace(native_pages=[SimpleNamespace(route=(routes or {}).get(n, "scan")) for n in range(1, pages + 1)])
    facts = {"pages": [{"width": 600, "height": 800}] * pages}
    return office.Admission(facts=facts, native=native)


def reply_of(items, losses):
    return {"items": items, "metrics": {"losses": losses}}


def box(page=1):
    return {"l": 10, "t": 10, "r": 200, "b": 200, "coord_origin": "TOPLEFT"}


def test_a_picture_and_a_scan_whose_image_was_left_out_say_so_in_their_place():
    items = [
        {"id": "#/pictures/0", "kind": "picture", "location": {"page": 1, "bbox": box()}, "image": PNG},
        {"id": "#/pictures/1", "kind": "picture", "location": {"page": 2, "bbox": box()}},
        {"id": "full-page-scan:3", "kind": "picture", "text": "Full-page scan · page 3",
         "location": {"page": 3, "bbox": box()}, "supplement": True},
    ]
    losses = [{"item": "#/pictures/1", "reason": "image-byte-limit", "page": 2}, {"page": 3, "reason": "image-byte-limit"}]
    admission = pdf_admission()
    kept, _ = office.reconcile(admission, "pdf", b"", reply_of(items, losses))
    assert "left_out" not in kept[0] and "text" not in kept[0]
    assert kept[1]["text"] == "Picture 2 (image not kept in this note; see page 2 of the original)"
    assert kept[2]["text"] == "Full-page scan · page 3 (image not kept in this note; see page 3 of the original)"
    assert kept[1]["left_out"] is True and kept[2]["left_out"] is True
    body, _, assets = office.render_office(kept, "pdf", admission, {}, "n.assets")
    assert "*Picture 2 (image not kept in this note; see page 2 of the original)*" in body
    assert "*Full-page scan · page 3 (image not kept in this note; see page 3 of the original)*" in body
    assert body.count("![") == 1 and len(assets) == 1


def test_a_losing_scan_without_text_names_the_missing_image_after_its_label():
    items = [{"id": "full-page-scan:1", "kind": "picture", "text": "Full-page scan · page 1",
              "location": {"page": 1, "bbox": box()}, "supplement": True}]
    admission = pdf_admission(1)
    kept, _ = office.reconcile(admission, "pdf", b"", reply_of(items, [{"page": 1, "reason": "image-byte-limit"}]))
    admission.pictures[0]["outcome"] = "model_not_configured"
    kept, replaced, _ = office.keep_one_reading(kept, "pdf", admission)
    assert kept[0]["text"] == ("No text could be read from the scan on page 1. "
                               "(image not kept in this note; see page 1 of the original)")


def counted(unread, *, no_text=(), left_out=(), scans=(), local=()):
    with not_run.collecting() as ledger:
        cmp.note_unread_crops(SimpleNamespace(default=True), "pdf", unread, set(no_text), set(local), set(left_out), set(scans))
    return dict(ledger)


@pytest.mark.parametrize("reason", ["model_not_configured", "egress_not_allowed", "source_not_authorized",
                                    "page_not_authorized", "visual_unit_not_authorized", "no_ocr"])
def test_a_picture_with_no_image_and_no_reading_is_counted_image_not_kept_in_place_of_a_reason_that_is_no_loss(reason):
    assert counted({1: reason}, left_out={1}) == {"image_not_kept": 1}
    assert counted({1: reason}) == {reason: 1}                      # with its image kept nothing changes


@pytest.mark.parametrize("reason", ["page_call_limit", "model_unreachable", "model_unavailable", "picture_beside",
                                    "frame_limit", "model_refused", "region_geometry_unsupported", "model_timeout"])
def test_a_reason_that_is_a_loss_already_keeps_its_own_words(reason):
    assert counted({1: reason}, left_out={1}) == {reason: 1}


def test_a_picture_the_model_found_nothing_new_in_is_no_loss():
    assert counted({1: "model_abstained"}, left_out={1}) == {}
    assert counted({1: "native_text_repeated"}, left_out={1}) == {"native_text_repeated": 1}


def test_a_scan_with_text_in_the_note_is_no_loss_whether_or_not_its_image_is_kept():
    assert counted({1: "model_not_configured"}, left_out={1}, scans={1}) == {"model_not_configured": 1}
    assert counted({1: "no_ocr"}, left_out={1}, scans={1}) == {"no_ocr": 1}          # a model's `no_ocr` with text is not in `no_text`


def test_a_scan_with_no_text_and_no_image_is_counted_once_image_not_kept():
    assert counted({1: "model_not_configured"}, no_text={1}, left_out={1}, scans={1}) == {"image_not_kept": 1}
    assert counted({}, no_text={1}, left_out={1}, scans={1}) == {"image_not_kept": 1}
    assert counted({}, no_text={1}, scans={1}) == {"no_ocr": 1}


def test_a_scan_with_no_text_and_an_outage_keeps_the_outage():
    assert counted({1: "model_unreachable"}, no_text={1}, left_out={1}, scans={1}) == {"model_unreachable": 1}


def test_image_not_kept_is_a_loss_that_another_conversion_does_not_change():
    from memory_os import later_reading

    assert "image_not_kept" not in later_reading.NOT_LOST and "image_not_kept" in later_reading.SAME_AGAIN
    assert later_reading.unread_units([{"job": "read_pages", "reason": "image_not_kept", "units": 3}]) == 3


def test_the_two_limit_codes_are_permanent_in_the_table_of_failure_classes():
    from memory_os import failure_classes

    for code in ("page_limit", "character_limit", "source_limit"):
        assert failure_classes.class_of(code) == "permanent" and code in failure_classes.PERMANENT
    assert failure_classes.class_of("unexpected") == "reversible"


def test_a_pdf_of_the_native_reader_is_still_limited_to_its_own_characters():
    # The reader that runs before the worker says `character_limit` for a PDF with over 2,000,000 characters.
    assert pdf_text.MAX_CHARACTERS == 2_000_000


# ---- the worker's own rendering of pictures past the total (needs the pinned Docling interpreter) ----

PYTHON, TOKENIZER = os.environ.get("MEMORY_OS_T325_PYTHON", ""), os.environ.get("MEMORY_OS_T325_TOKENIZER", "")
needs_runtime = pytest.mark.skipif(not (PYTHON and Path(PYTHON).is_file()), reason="the pinned Docling interpreter is not configured")
RENDER = """
import json, runpy, sys
from PIL import Image
from docling_core.types.doc import BoundingBox, DoclingDocument, ImageRef, ProvenanceItem, Size
child = runpy.run_path(sys.argv[1])
child["render_items"].__globals__["IMAGE_LIMIT"] = int(sys.argv[3])
doc = DoclingDocument(name="invented")
doc.add_page(page_no=1, size=Size(width=600, height=800))
for n in range(3):
    image = Image.effect_noise((60, 60), 80).convert("RGB")
    doc.add_picture(image=ImageRef.from_pil(image, dpi=72), prov=ProvenanceItem(
        page_no=1, bbox=BoundingBox(l=10, t=10 + n * 100, r=100, b=100 + n * 100), charspan=(0, 0)))
metrics = {"ocr_pages": [], "ocr_regions": [], "losses": []}
try:
    items = child["render_items"](doc, sys.argv[2], {}, {}, metrics)[0]
    print(json.dumps({"images": ["image" in item for item in items], "losses": metrics["losses"]}))
except Exception as error:
    print(json.dumps({"error": str(error)}))
"""


def render_in_worker_interpreter(kind, limit):
    done = subprocess.run([PYTHON, "-I", "-B", "-c", RENDER, str(CHILD), kind, str(limit)], capture_output=True, text=True,
                          timeout=120, check=True)
    return json.loads(done.stdout.strip().splitlines()[-1])


@needs_runtime
def test_a_pdfs_pictures_past_the_total_are_read_on_without_their_image_and_recorded():
    kept = render_in_worker_interpreter("pdf", 10**8)
    assert kept == {"images": [True, True, True], "losses": []}
    left = render_in_worker_interpreter("pdf", 10_000)
    assert left["images"] == [False, False, False]
    assert [loss["reason"] for loss in left["losses"]] == ["image-byte-limit"] * 3
    assert [loss["item"] for loss in left["losses"]] == [f"#/pictures/{n}" for n in range(3)]


@needs_runtime
def test_an_office_file_past_the_total_is_still_held():
    assert render_in_worker_interpreter("docx", 10_000) == {"error": "image-byte-limit"}


# ---- prepare_office with a stubbed worker ----

def prepared(tmp_path, monkeypatch, data, kind, reply_for=None, roles=None):
    import hashlib

    from memory_os.model_roles import ModelRoles

    python, tokenizer = tmp_path / "python", tmp_path / "tokenizer.json"
    python.write_bytes(b"x")
    tokenizer.write_bytes(b"x")
    source = tmp_path / f"source.{kind}"
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    seen = []
    called = []

    def worker(trial, kind_, wire, **kwargs):
        called.append(kwargs)
        return reply_for(wire)

    monkeypatch.setattr(cmp, "read_worker", worker)
    monkeypatch.delenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", raising=False)
    trial = cmp.Trial(tmp_path, python, tokenizer, office.MODE, default=True)
    lines = []
    with not_run.collecting() as ledger:
        try:
            result = cmp.prepare_office(trial, source, kind, digest, "e1", "unit-1", ModelRoles(),
                                        lambda importance, block, /, **facts: lines.append((block, facts)))
        except cmp.ComparisonError as error:
            result = error
    return result, lines, dict(ledger), called


def stub_reply(wire):
    from memory_os.converters import docling_office_trial as o

    page_box = {"l": 10, "t": 10, "r": 200, "b": 200, "coord_origin": "TOPLEFT"}
    items = [{"id": "#/pictures/0", "kind": "picture", "location": {"page": 1, "bbox": page_box}},
             {"id": "full-page-scan:2", "kind": "picture", "text": "Full-page scan · page 2", "supplement": True,
              "location": {"page": 2, "bbox": dict(page_box, l=0, t=0, r=595, b=842)}},
             {"id": "#/texts/0", "kind": "paragraph", "text": "A line of text.", "location": {"page": 3, "bbox": page_box}}]
    losses = [{"item": "#/pictures/0", "reason": "image-byte-limit", "page": 1}, {"page": 2, "reason": "image-byte-limit"}]
    return {"items": items, "chunks": [["#/texts/0"]], "versions": {
        "docling": "2.99.0", "docling-core": "2.82.0",
        "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08"},
        "metrics": {"losses": losses, "transport_sha256": o.sha(wire), "ocr_pages": [], "ocr_regions": []}}


def test_a_pdf_with_pictures_left_out_logs_them_and_counts_those_nobody_read(tmp_path, monkeypatch):
    result, lines, ledger, called = prepared(tmp_path, monkeypatch, blank_pdf(A4, A4, A4), "pdf", stub_reply)
    assert not isinstance(result, Exception), result
    start = [facts for block, facts in lines if block == "DOCLING_OFFICE_WORKER_START"]
    assert start == [{"kind": "pdf", "pages": 3, "limit": 240}] and called[0]["pages"] == 3
    assert [facts for block, facts in lines if block == "DOCLING_PICTURES_LEFT_OUT"] == [{"kind": "pdf", "count": 2}]
    # No page model: the photo has no reading (a loss); the scan's page has no text either (a loss). Nothing else is counted.
    assert ledger == {"image_not_kept": 2}
    markdown = result[0]
    assert "(image not kept in this note; see page 1 of the original)" in markdown


def test_a_pdf_between_16_and_50_mib_is_admitted(tmp_path, monkeypatch):
    data = blank_pdf(A4, A4, A4) + b"\0" * (17 * MIB)
    result, lines, ledger, _ = prepared(tmp_path, monkeypatch, data, "pdf", stub_reply)
    assert not isinstance(result, Exception), result


def test_an_office_file_over_16_mib_is_held_as_source_limit_and_no_worker_starts(tmp_path, monkeypatch):
    def refuse(_wire):
        raise AssertionError("worker started")

    result, lines, _, _ = prepared(tmp_path, monkeypatch, b"PK" + b"\0" * (17 * MIB), "docx", refuse)
    assert isinstance(result, cmp.ComparisonError) and result.reason == "comparison_office_source_limit"
    assert not [block for block, _ in lines if block == "DOCLING_OFFICE_WORKER_START"]


# ---- the readers of the note: a picture whose image is not kept ----

def test_a_picture_with_no_link_masks_only_its_label_line_and_the_reading_under_it_stays_eligible():
    from memory_os import harness_structured

    label = "*Picture 2 (image not kept in this note; see page 2 of the original)*"
    reading = "The page model read this line."
    for source_text, linked in ((f"![Picture 2](n.assets/a.png)\n\n{reading}", True), (f"{label}\n\n{reading}", False)):
        source = source_text.encode()
        report = {"kind": "pdf", "items": [{"id": "p", "kind": "picture", "start_byte": 0, "end_byte": len(source),
                                            "location": {"page": 2, "picture": 2}}]}
        spans = harness_structured.source_spans(source, report)
        eligible = b"".join(source[s["start_byte"]:s["end_byte"]] for s in spans if s["eligible"]).strip()
        assert eligible == reading.encode(), (linked, spans)
    # A picture with no reading under it is masked whole, as before.
    source = label.encode()
    spans = harness_structured.source_spans(source, {"kind": "pdf", "items": [
        {"id": "p", "kind": "picture", "start_byte": 0, "end_byte": len(source), "location": {"page": 2, "picture": 2}}]})
    assert not any(s["eligible"] for s in spans)


def test_the_label_of_a_picture_not_kept_is_no_content_for_a_citation_and_the_words_are_the_writers():
    from memory_os import picture_labels

    citation = runpy.run_path(str(Path(office.__file__).parents[1] / "citation.py"))
    for page in (7, 512):
        for label in (f"*Picture 74 ({picture_labels.not_kept_words(page)})*",
                      f"*Full-page scan · page 31 ({picture_labels.not_kept_words(page)})*",
                      f"*No text could be read from the scan on page 3. ({picture_labels.not_kept_words(page)})*"):
            assert citation["is_structure"](label), label
    for number in (17, None):
        assert citation["is_structure"](f"*{picture_labels.past_limit_words(number, 16)}*")
    assert not citation["is_structure"]("*Picture 74 is a figure of a harbour*")
    assert citation["is_structure"]("![x](a/b.png)")
    lines = citation["content_lines"]("*Picture 74 (image not kept in this note; see page 7 of the original)*\n\nThe harbour opens at dawn.")
    assert [line[2] for line in lines] == ["The harbour opens at dawn."]
    assert office.not_kept_words(5) == picture_labels.not_kept_words(5)


def test_a_character_limit_of_the_native_reader_ends_the_file_character_limit_through_the_door(monkeypatch, tmp_path):
    from memory_os.converters import docling_input

    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    source = tmp_path / "source.pdf"
    source.write_bytes(blank_pdf(A4))

    def admit(*args, **kwargs):
        raise pdf_text.PdfReadError("character_limit", 3)

    monkeypatch.setattr(office, "admit", admit)
    result, lines, _, _ = prepared(tmp_path, monkeypatch, blank_pdf(A4), "pdf", lambda wire: pytest.fail("worker started"))
    assert isinstance(result, cmp.ComparisonError) and result.reason == "character_limit"
    from memory_os import door_steps
    assert door_steps._LIMIT_ENDS[result.reason] == "character_limit"


def test_image_not_kept_makes_no_group_in_operations():
    from memory_os import later_reading

    entries = [{"job": "read_pages", "reason": "image_not_kept", "units": 1}]
    lost = {entry["reason"] for entry in entries} - later_reading.NOT_LOST
    assert lost == {"image_not_kept"} and not bool(lost - later_reading.SAME_AGAIN)
