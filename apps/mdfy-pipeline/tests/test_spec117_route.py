"""SPEC-117 through the route (AC-1, AC-3 with the worker, AC-4, AC-5, AC-6): an oversized page is read at a reduced
size, its locations are the original's, a scan whose text cannot be read says so, and a hold names why.

The real local Docling worker (the pinned interpreter of `MEMORY_OS_T325_PYTHON` and `MEMORY_OS_T325_TOKENIZER`, in its
sandbox) reads invented scans the tests draw; the page job is never configured, so no model is called and nothing
leaves the machine. Without the worker these tests skip, as those of `test_docling_holds_a10.py` do."""

import hashlib
import re
from pathlib import Path

import pytest

from memory_os import not_run
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.converters import granite_route as granite
from memory_os.fragment_metadata import _address
from memory_os.harness_structured import publication_map
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note

import test_docling_holds_a10 as a10
import test_docling_one_reading as one
from test_spec117_copy import A3, A4, DOUBLE_LETTER, LINES, annotated, needs_font, raw_pdf, scan_pdf

pytestmark = [a10.needs_worker, needs_font]
NONE = ModelRoles()


@pytest.fixture(autouse=True)
def granite_off():
    granite.reset()
    yield
    granite.reset()


def words(text):
    return set(re.findall(r"[a-z]+", text.lower()))


PRINTED = words(" ".join(LINES))


def convert(tmp_path, data, monkeypatch, roles=NONE, profile=True):
    """`a10.convert` for a PDF, with the ledger of the units the page job did not read and the log, even on a hold."""
    directory = tmp_path / "receipts"
    directory.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "source.pdf"
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    trial = cmp.Trial(directory, Path(a10.PYTHON), Path(a10.TOKENIZER), office.MODE, default=True)
    events = a10.Events()
    if profile:
        monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    else:
        monkeypatch.delenv("MEMORY_OS_DSH_PROFILE", raising=False)
    with not_run.collecting() as ledger:
        try:
            markdown, identity, provenance = cmp.prepare_office(trial, source, "pdf", digest, a10.EPOCH, a10.UNIT, roles,
                                                                events, deadline=None)
        except cmp.ComparisonError as error:
            import json
            receipt = json.loads((directory / f"{digest}.{a10.EPOCH}.json").read_text())
            return None, receipt, events, dict(ledger), error
    receipt = cmp.read_office_receipt(directory, digest, a10.EPOCH, a10.UNIT, markdown, provenance)
    return markdown, receipt, events, dict(ledger), None


# ---- AC-1 and AC-4: an oversized scan is read, and its places are the original's ----

@pytest.mark.parametrize("size,factor,largest", [(A3, "0.764", 1191), (DOUBLE_LETTER, "0.552", 1584)])
def test_an_a3_scan_and_a_double_letter_scan_each_get_a_note_with_their_lines(tmp_path, monkeypatch, size, factor, largest):
    data = scan_pdf(size)
    markdown, receipt, events, ledger, error = convert(tmp_path, data, monkeypatch)
    assert error is None and receipt["status"] == "ready"
    assert len(PRINTED & words(markdown)) >= 0.85 * len(PRINTED)
    assert not events.of("DOCLING_OFFICE_HELD")
    [preflight] = events.of("DOCLING_OFFICE_PREFLIGHT")
    assert preflight["outcome"] == "admitted"
    [scaled] = events.of("PDF_PAGES_SCALED")
    assert scaled == {"pages": 1, "smallest_factor": factor, "largest_side_pt": largest}
    assert [name for name, _ in events.lines].index("PDF_PAGES_SCALED") == \
        [name for name, _ in events.lines].index("DOCLING_OFFICE_PREFLIGHT") + 1


def test_the_receipts_places_and_sizes_are_the_originals_and_search_keeps_them(tmp_path, monkeypatch):
    markdown, receipt, events, ledger, error = convert(tmp_path, scan_pdf(A3), monkeypatch)
    preflight = receipt["office"]["preflight"]
    [entry] = preflight["scaled"]
    assert set(entry) == {"page", "factor", "width", "height", "copy_width", "copy_height"}
    assert entry["page"] == 1 and entry["factor"] == 0.764 and abs(entry["width"] - 842) < 1 and abs(entry["height"] - 1191) < 2
    assert preflight["pages"][0]["width"] == entry["copy_width"] < 700          # the worker is bound to the copy
    width, height = entry["width"], entry["height"]
    for item in receipt["items"]:
        location = item["location"]
        assert location["page"] == 1
        assert (location["page_width"], location["page_height"]) == (width, height)
        bbox = location["bbox"]
        assert 0 <= bbox["l"] < bbox["r"] <= width and 0 <= min(bbox["t"], bbox["b"]) < max(bbox["t"], bbox["b"]) <= height
    scan = next(item for item in receipt["items"] if item["id"] == "full-page-scan:1")
    assert scan["location"]["bbox"]["r"] == pytest.approx(width, abs=0.01)
    [slot] = receipt["office"]["slots"]
    assert slot["bbox"] == scan["location"]["bbox"]
    text_items = [item for item in receipt["items"] if item["kind"] != "picture"]
    assert text_items and max(item["location"]["bbox"]["r"] for item in text_items) > 0.4 * width
    for region in receipt["metrics"]["ocr_regions"]:
        assert 0 <= region["bbox"]["r"] <= width and 0 <= max(region["bbox"]["t"], region["bbox"]["b"]) <= height
    for item in publication_map({"kind": "pdf", "items": receipt["items"]})["items"]:
        address = _address(item["location"], None)
        assert address["bbox"]["page_width"] == width and address["bbox"]["page_height"] == height


def test_a_scan_of_a4_is_not_scaled_and_has_no_scaled_list_or_line(tmp_path, monkeypatch):
    markdown, receipt, events, ledger, error = convert(tmp_path, scan_pdf(A4), monkeypatch)
    assert "scaled" not in receipt["office"]["preflight"] and not events.of("PDF_PAGES_SCALED")
    assert len(PRINTED & words(markdown)) >= 0.85 * len(PRINTED)
    # the scan's text was read: today's label and today's count
    assert "![Full-page scan · page 1]" in markdown and ledger == {"model_not_configured": 1}


# ---- AC-3 with the worker ----

def test_the_text_layer_of_an_a3_page_reads_as_the_text_of_an_a4_page(tmp_path, monkeypatch):
    a4 = convert(tmp_path / "a4", raw_pdf(A4), monkeypatch)
    a3 = convert(tmp_path / "a3", raw_pdf(A3), monkeypatch)
    assert a3[1]["status"] == "ready" and a3[2].of("PDF_PAGES_SCALED")
    assert words(split_note(a3[0])[1]) == words(split_note(a4[0])[1]) and "ledger" in words(a3[0])


@pytest.mark.parametrize("name,extra", [
    ("offset_crop", dict(page_extra=b"/CropBox [50 60 842 1191]")),
    ("inherited_media", dict(media=False, pages_extra=b"/MediaBox [0 0 842 1191]")),
    ("inherited_crop", dict(pages_extra=b"/CropBox [50 60 842 1191]")),
])
def test_pages_with_a_rotation_an_offset_or_inherited_boxes_are_read_and_pass_the_workers_geometry_check(
        tmp_path, monkeypatch, name, extra):
    markdown, receipt, events, ledger, error = convert(tmp_path, raw_pdf(A3, **extra), monkeypatch)
    assert error is None and receipt["status"] == "ready" and {"ledger", "cobalt"} <= words(markdown)
    [entry] = receipt["office"]["preflight"]["scaled"]
    assert entry["factor"] < 1 and entry["copy_width"] < entry["width"]
    for item in receipt["items"]:
        assert item["location"]["page_width"] == entry["width"]


def rotated_scan(size):
    """A scan whose page says /Rotate 90: the picture is stored turned a quarter back, so the page shows it upright."""
    import io

    import pypdfium2
    from PIL import Image

    upright = scan_pdf((size[1], size[0]))
    page = pypdfium2.PdfDocument(upright)[0].render(scale=150 / 72).to_pil().convert("L")
    turned = io.BytesIO()
    page.rotate(90, expand=True).save(turned, "PDF", resolution=150)
    document = pypdfium2.PdfDocument(turned.getvalue())
    document[0].set_rotation(90)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def test_a_scan_of_a_page_that_says_rotate_90_is_read_and_passes_the_workers_geometry_check(tmp_path, monkeypatch):
    data = rotated_scan(A3)
    assert pypdfium2_size(data) == (A3[1], A3[0])
    markdown, receipt, events, ledger, error = convert(tmp_path, data, monkeypatch)
    assert error is None and receipt["status"] == "ready"
    assert len(PRINTED & words(markdown)) >= 0.85 * len(PRINTED)
    [entry] = receipt["office"]["preflight"]["scaled"]
    assert entry["width"] > entry["height"] and entry["factor"] == 0.764
    for item in receipt["items"]:
        assert (item["location"]["page_width"], item["location"]["page_height"]) == (entry["width"], entry["height"])


def pypdfium2_size(data):
    import pypdfium2

    width, height = pypdfium2.PdfDocument(data)[0].get_size()
    return round(width), round(height)


@pytest.mark.parametrize("kind", ["highlight", "appearance"])
def test_an_a3_page_with_an_annotation_keeps_its_text_and_the_receipt_is_ready_or_has_only_no_chunk(tmp_path, monkeypatch, kind):
    markdown, receipt, events, ledger, error = convert(tmp_path, annotated(kind), monkeypatch)
    # a page with a heading and a picture and no paragraph has no chunk to hand over, and nothing needs one (SPEC-121)
    assert error is None and (receipt["status"], receipt["reason"]) == ("ready", None)
    assert {"harbour", "ledger", "entry", "cobalt", "lane"} <= words(split_note(markdown)[1])
    if kind == "appearance":      # the square's black fill is a picture of the page
        assert any(item["kind"] == "picture" for item in receipt["items"])
    assert events.of("PDF_PAGES_SCALED") and not events.of("DOCLING_OFFICE_HELD")


def test_a_pdf_with_an_owner_password_only_is_copied_and_read_by_the_worker(tmp_path, monkeypatch):
    from test_spec117_copy import owner_password_only_pdf

    markdown, receipt, events, ledger, error = convert(tmp_path, owner_password_only_pdf(), monkeypatch)
    assert error is None and {"harbour", "ledger", "cobalt"} <= words(split_note(markdown)[1])
    assert events.of("PDF_PAGES_SCALED") and not events.of("DOCLING_OFFICE_HELD")


def test_the_largest_side_is_rounded_half_up(tmp_path, monkeypatch):
    # a page of 842 x 1190.5 pt: `round` would say 1190
    data = scan_pdf((842, 1190.5), blank=True, dpi=144)
    assert pypdfium2_size(data)[1] in (1190, 1191)
    markdown, receipt, events, ledger, error = convert(tmp_path, data, monkeypatch)
    [scaled] = events.of("PDF_PAGES_SCALED")
    assert scaled["largest_side_pt"] == 1191


# ---- AC-5: a scan that reads no text says so ----

@pytest.mark.parametrize("size,label", [
    (A4, "No text could be read from the scan on page 1."),
    (A3, "No text could be read from the scan on page 1. The page was read at 76 % of its size."),
])
def test_a_blank_scan_keeps_its_picture_says_no_text_was_read_and_is_counted_once(tmp_path, monkeypatch, size, label):
    markdown, receipt, events, ledger, error = convert(tmp_path, scan_pdf(size, blank=True), monkeypatch)
    # a page with a picture and no text has no chunk to hand over, and nothing needs one: `ready` with no chunk (SPEC-121)
    assert error is None and (receipt["status"], receipt["reason"], receipt["chunks"]) == ("ready", None, [])
    assert f"![{label}](" in markdown
    assert ledger == {"model_not_configured": 1}        # SPEC-339: no page model was set up, so nobody has looked at the scan
    scan = next(item for item in receipt["items"] if item["id"] == "full-page-scan:1")
    assert scan["location"]["supplement"] == "full-page-scan" and not any(
        item["kind"] != "picture" for item in receipt["items"])


@pytest.mark.parametrize("size", [A4, A3])
def test_a_second_call_after_a_granite_failure_leaves_the_label_and_the_count_as_they_were(tmp_path, monkeypatch, size):
    one.on_granite(monkeypatch, one.READ)
    real = office.render_office
    seen = []

    def render_office(items, kind, admission, readings, directory):
        seen.append(any(item["id"].startswith("granite:") for item in items))
        if seen[-1]:
            raise cmp.ComparisonError("render", "comparison_item_invalid")
        return real(items, kind, admission, readings, directory)

    monkeypatch.setattr(office, "render_office", render_office)
    markdown, receipt, events, ledger, error = convert(tmp_path, scan_pdf(size, blank=True), monkeypatch)
    assert error is None and seen[-2:] == [True, False]
    assert "![No text could be read from the scan on page 1." in markdown
    assert ledger == {"model_not_configured": 1}        # SPEC-339: no page model was set up, so nobody has looked at the scan
    [finished] = events.of("GRANITE_READ_FINISHED")
    assert finished["outcome"] == "failed" and finished["count"] == 0


# ---- AC-6 through the route ----

@pytest.mark.parametrize("reason", ["unbuilt", "over_limit", "over_input"])
def test_a_hold_for_a_copy_that_cannot_be_admitted_carries_why_in_the_log_and_in_the_receipt(tmp_path, monkeypatch, reason):
    builders = {
        "unbuilt": lambda source, oversized: (_ for _ in ()).throw(OSError("no")),
        "over_limit": lambda source, oversized: source,
        "over_input": lambda source, oversized: source + b"\0" * (office.WORKER_INPUT_LIMIT + 1),
    }
    monkeypatch.setattr(office, "reading_copy", builders[reason])
    markdown, receipt, events, ledger, error = convert(tmp_path, scan_pdf(A3), monkeypatch)
    assert error.reason == "comparison_office_pdf_raster_limit"
    [held] = events.of("DOCLING_OFFICE_HELD")
    assert held["docling_reason"] == "comparison_office_pdf_raster_limit" and held["copy"] == reason
    assert held.get("error_class") == ("OSError" if reason == "unbuilt" else None)
    assert receipt["office"]["preflight"].get("error_class") == held.get("error_class")
    assert receipt["status"] == "held" and receipt["office"]["preflight"]["copy"] == reason
    assert receipt["office"]["preflight"]["page"] == 1 and receipt["office"]["worker_starts"] == 0
    assert not events.of("PDF_PAGES_SCALED") and ledger == {}


def test_a_hold_of_today_has_no_copy_fact(tmp_path, monkeypatch):
    from test_spec117_copy import blank_pdf

    markdown, receipt, events, ledger, error = convert(tmp_path, blank_pdf(*([A4] * 601)), monkeypatch)
    assert error.reason == "comparison_office_pdf_page_limit"
    [held] = events.of("DOCLING_OFFICE_HELD")
    assert "copy" not in held
