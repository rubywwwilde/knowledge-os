"""T-328 (SPEC-081 amendment 10, AC-72): ordinary PDFs and office files are not held, and the resource guards stay.

The real local Docling worker runs on invented files that the tests build (`fixtures/harness_a10/make_files.py`); the
page job is stubbed, so no model is called and nothing leaves the machine. The worker is the pinned Docling interpreter
named by `MEMORY_OS_T325_PYTHON` and `MEMORY_OS_T325_TOKENIZER` (paths from the environment only); without them, or
without the macOS sandbox, these tests skip. Part 9's measurement is the script `tests/measure/docling_pdf_memory.py`,
run by hand: its figures are in the task's evidence."""

import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import zipfile

import pytest

from memory_os import not_run, visual_input
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.model_roles import ModelRoles, Role

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("a10_make_files", HERE / "fixtures" / "harness_a10" / "make_files.py")
files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(files)

PYTHON, TOKENIZER = os.environ.get("MEMORY_OS_T325_PYTHON", ""), os.environ.get("MEMORY_OS_T325_TOKENIZER", "")
needs_worker = pytest.mark.skipif(
    not (PYTHON and TOKENIZER and Path(PYTHON).is_file() and Path(TOKENIZER).is_file() and Path(cmp.SANDBOX).is_file()),
    reason="the pinned Docling interpreter is not configured")
pytestmark = needs_worker
UNIT = "unit-a10"
EPOCH = "e1"
PAGE = ModelRoles(page_role=Role("picture", "http://127.0.0.1:9/v1", "", provider="local"))


class Events:
    def __init__(self):
        self.lines = []

    def __call__(self, importance, block, **facts):
        self.lines.append((block, facts))

    def of(self, block):
        return [facts for name, facts in self.lines if name == block]


@pytest.fixture(autouse=True)
def stub_page_job(monkeypatch):
    """Every picture the module sends is answered with one plain line: the page job's answer, no model."""
    calls = []

    def read_visual(unit, ordinal, picture, native_text, session, trace, **options):
        calls.append(ordinal)
        return visual_input.VisualReading(text=f"Reading of picture {len(calls)}.", claims=[], credits=[])

    monkeypatch.setattr(visual_input, "read_visual", read_visual)
    monkeypatch.setattr(visual_input.VisualSession, "admit", lambda self, *a, **k: None, raising=False)
    return calls


def convert(tmp_path, kind, data, *, profile=True, monkeypatch=None, roles=PAGE, default=True):
    directory = tmp_path / "receipts"
    directory.mkdir(parents=True, exist_ok=True)
    source = tmp_path / f"source.{kind}"
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    trial = cmp.Trial(directory, Path(PYTHON), Path(TOKENIZER), office.MODE, default=default)
    events = Events()
    if monkeypatch is not None:
        (monkeypatch.setenv if profile else monkeypatch.delenv)(*(("MEMORY_OS_DSH_PROFILE", "synthetic") if profile
                                                                 else ("MEMORY_OS_DSH_PROFILE",)), **({} if profile else {"raising": False}))
    markdown, identity, provenance = cmp.prepare_office(trial, source, kind, digest, EPOCH, UNIT, roles, events,
                                                        deadline=None)
    receipt = cmp.read_office_receipt(directory, digest, EPOCH, UNIT, markdown, provenance)
    return markdown, receipt, events


def held(tmp_path, kind, data, monkeypatch, profile=True):
    with pytest.raises(cmp.ComparisonError) as caught:
        convert(tmp_path, kind, data, monkeypatch=monkeypatch, profile=profile)
    return caught.value.reason


def test_a_docx_with_a_table_is_unchecked_under_the_profile_and_held_without_it(tmp_path, monkeypatch):
    data = files.docx(["Opening line."], table=[["Item", "Count"], ["Apples", "3"], ["Pears", "5"]])
    markdown, receipt, events = convert(tmp_path, "docx", data, monkeypatch=monkeypatch)
    assert "<table>" in markdown and "Apples" in markdown and "Pears" in markdown
    assert receipt["office"]["ownership"] == "unchecked"
    assert receipt["office"]["ownership_reasons"] == ["comparison_office_word_table_ownership"]
    [line] = events.of("DOCLING_OWNERSHIP_UNCHECKED")
    assert line == {"kind": "docx", "reason": "-", "docling_reason": "comparison_office_word_table_ownership"}
    assert len("DOCLING_OWNERSHIP_UNCHECKED") <= 32
    assert held(tmp_path / "plain", "docx", data, monkeypatch, profile=False) == \
        "comparison_office_word_table_ownership"


def test_the_comparison_trial_still_holds_a_docx_with_a_table(tmp_path, monkeypatch):
    data = files.docx(["Opening line."], table=[["Item", "Count"], ["Apples", "3"]])
    (tmp_path / "t").mkdir()
    with pytest.raises(cmp.ComparisonError) as caught:
        convert(tmp_path / "t", "docx", data, monkeypatch=monkeypatch, default=False)
    assert caught.value.reason == "comparison_office_word_table_ownership"


def test_a_pptx_with_a_group_shape_and_a_connector_is_converted_unchecked(tmp_path, monkeypatch):
    data = files.pptx(group=True, connector=True)
    markdown, receipt, events = convert(tmp_path, "pptx", data, monkeypatch=monkeypatch)
    assert "Lanterns are lit at dusk." in markdown
    assert receipt["office"]["ownership"] == "unchecked"
    assert receipt["office"]["ownership_reasons"][0].startswith("comparison_office_slide_")
    assert events.of("DOCLING_OWNERSHIP_UNCHECKED")
    (tmp_path / "plain").mkdir()
    assert held(tmp_path / "plain", "pptx", data, monkeypatch, profile=False).startswith("comparison_office_slide_")


def test_an_xlsx_with_a_chart_and_a_chart_sheet_is_converted_unchecked_and_its_table_is_eligible_whole(tmp_path, monkeypatch):
    data = files.xlsx(chart=True, chart_sheet=True)
    markdown, receipt, events = convert(tmp_path, "xlsx", data, monkeypatch=monkeypatch)
    assert "Apples" in markdown and "Pears" in markdown
    assert receipt["office"]["ownership"] == "unchecked"
    assert events.of("DOCLING_OWNERSHIP_UNCHECKED")
    tables = [item for item in receipt["items"] if item["kind"] == "table"]
    assert tables and all("cells" not in item["location"] for item in tables)
    (tmp_path / "plain").mkdir()
    assert held(tmp_path / "plain", "xlsx", data, monkeypatch, profile=False) in {
        "comparison_office_sheet_drawing_ownership", "comparison_office_sheet_kind"}


def deck_of(count, in_template=0):
    """A slide for each picture, with a title above it and a speaker note. `in_template` more pictures stand on their common layout."""
    from pptx import Presentation
    from pptx.util import Inches

    deck = Presentation()
    for number in range(1, count + 1):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = f"Plate {number}"
        slide.shapes.add_picture(io.BytesIO(files.png(number)), Inches(1), Inches(2), Inches(3), Inches(2))
        slide.notes_slide.notes_text_frame.text = f"Said beside plate {number}."
    layout = deck.slide_layouts[5]
    for number in range(in_template):
        shape = copy.deepcopy(deck.slides[0].shapes[-1]._element)
        shape.blipFill.blip.rEmbed = layout.part.get_or_add_image_part(io.BytesIO(files.png(100 + number)))[1]
        layout.shapes._spTree.append(shape)
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def document_of(count):
    """A paragraph before each picture."""
    data = files.docx([f"Plate {n} follows." for n in range(1, count + 1)], pictures=[files.png(n) for n in range(1, count + 1)])
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        parts = {name: source.read(name) for name in source.namelist()}
    body = parts["word/document.xml"].decode()
    paragraphs = re.findall(r"<w:p>.*?</w:p>", body)
    paired = "".join(text + picture for text, picture in zip(paragraphs[:count], paragraphs[count:], strict=True))
    parts["word/document.xml"] = body.replace("".join(paragraphs), paired).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for name, value in parts.items():
            target.writestr(name, value)
    return out.getvalue()


def not_read(number):
    return f"*Picture {number} not read: at most 16 pictures of a file are read.*"


@pytest.mark.parametrize("kind, make", [("pptx", deck_of), ("docx", document_of),
                                        ("xlsx", lambda count: files.xlsx(pictures=[files.png(n) for n in range(1, count + 1)]))])
def test_of_twenty_pictures_sixteen_are_read_and_each_of_the_others_says_in_its_place_that_it_was_not(
        tmp_path, monkeypatch, stub_page_job, kind, make):
    with not_run.collecting() as counted:
        markdown, receipt, events = convert(tmp_path, kind, make(20), monkeypatch=monkeypatch)
    assert counted == {"picture_count_limit": 4} and receipt["office"]["pruned"] == {"picture_count_limit": 4}
    assert receipt["office"]["readings"] == len(stub_page_job) == 16 and markdown.count("![") == 16
    assert re.findall(r"^\*Picture .*$", markdown, re.M) == [not_read(n) for n in range(17, 21)]
    assert receipt["status"] == "ready" and not receipt["office"]["preflight"].keys() & {"beyond"}
    if kind == "xlsx":
        assert markdown.index("Reading of picture 16.") < markdown.index(not_read(17))
        place = [row["location"] for row in receipt["items"] if row["kind"] == "picture"][16]
        assert (place["sheet"], place["sheet_name"]) == (1, "Stock")
        return
    for number in range(17, 21):
        before = markdown.index(f"Plate {number}" + (" follows." if kind == "docx" else "\n"))
        after = markdown.index(f"Said beside plate {number}." if kind == "pptx" else f"Plate {number + 1} follows.") if (
            kind == "pptx" or number < 20) else len(markdown)
        assert before < markdown.index(not_read(number)) < after, number
    # A picture past the limit is no picture that the reader refused, so an earlier reading of the same file still compares with this one:
    # a Word file's receipt always named them, those of the other kinds never did.
    assert set(receipt["office"]["unread"].values()) == ({"picture_count_limit"} if kind == "docx" else set())
    assert len(receipt["office"]["slots"]) == 16


@pytest.mark.parametrize("on_slides, lost", [(3, 0), (15, 0), (20, 4)])
def test_the_pictures_of_a_template_take_no_place_of_those_on_the_slides(tmp_path, monkeypatch, stub_page_job, on_slides, lost):
    with not_run.collecting() as counted:
        markdown, receipt, events = convert(tmp_path, "pptx", deck_of(on_slides, in_template=2), monkeypatch=monkeypatch)
    assert +counted == ({"picture_count_limit": lost} if lost else {}) and receipt["office"]["ownership"] == "checked"
    assert markdown.count("![") == len(stub_page_job) == on_slides - lost and markdown.count("not read") == lost


def test_sixteen_pictures_are_all_read_and_nothing_is_said(tmp_path, monkeypatch, stub_page_job):
    with not_run.collecting() as counted:
        markdown, receipt, events = convert(tmp_path, "pptx", deck_of(16), monkeypatch=monkeypatch)
    assert counted == {} and "not read" not in markdown and len(stub_page_job) == 16 and receipt["office"]["ownership"] == "checked"


def test_an_emf_picture_in_a_docx_is_noted_picture_unsupported(tmp_path, monkeypatch, stub_page_job):
    data = files.docx(["Before."], pictures=[files.png(1)], emf=[files.png(2)])
    markdown, receipt, events = convert(tmp_path, "docx", data, monkeypatch=monkeypatch)
    assert receipt["office"]["pruned"] == {"picture_unsupported": 1}
    assert markdown.count("![") == 1 and receipt["office"]["readings"] == len(stub_page_job) == 1


def test_an_emf_picture_in_a_pptx_is_pruned_and_the_other_pictures_are_still_read(tmp_path, monkeypatch, stub_page_job):
    deck = files.pptx(pictures=[files.png(3), files.png(4), files.png(5)])
    names = [n for n in zipfile_names(deck) if n.startswith("ppt/media/")]
    deck = files.retype_media(deck, [sorted(names)[1]], "emf", "image/x-emf")
    markdown, receipt, events = convert(tmp_path, "pptx", deck, monkeypatch=monkeypatch)
    assert receipt["office"]["pruned"] == {"picture_unsupported": 1}
    assert markdown.count("![") == 2 and receipt["office"]["readings"] == len(stub_page_job) == 2


def zipfile_names(data):
    return zipfile.ZipFile(io.BytesIO(data)).namelist()


def test_a_docx_a_pptx_and_an_xlsx_that_meet_no_hold_are_checked_as_before(tmp_path, monkeypatch):
    cases = {"docx": files.docx(["Plain paragraph one.", "Plain paragraph two."]),
             "pptx": files.pptx(), "xlsx": files.xlsx()}
    for kind, data in cases.items():
        folder = tmp_path / kind
        markdown, receipt, events = convert(folder, kind, data, monkeypatch=monkeypatch)
        assert receipt["office"]["ownership"] == "checked", kind
        assert receipt["office"]["ownership_reasons"] == [] and receipt["office"]["pruned"] == {}, kind
        assert not events.of("DOCLING_OWNERSHIP_UNCHECKED"), kind


def test_the_kept_holds_still_hold_under_the_profile(tmp_path, monkeypatch):
    wide = files.xlsx(rows=[(n,) * 3 for n in range(1)])
    cases = {
        "picture_decode": ("docx", files.docx(["x"], pictures=[b"\x89PNG\r\n\x1a\nnot a picture"]),
                           "comparison_office_picture_decode"),
    }
    for name, (kind, data, reason) in cases.items():
        folder = tmp_path / name
        assert held(folder, kind, data, monkeypatch) == reason, name
    # A sheet over 100,000 cells, declared by one far cell: the grid limit is a resource hold, never unchecked.
    book = files.xlsx(rows=[("a",)])
    import zipfile

    source = zipfile.ZipFile(io.BytesIO(book))
    members = {n: source.read(n) for n in source.namelist()}
    sheet = members["xl/worksheets/sheet1.xml"].decode()
    sheet = sheet.replace("</sheetData>", '<row r="1000"><c r="ZZ1000" t="inlineStr"><is><t>far</t></is></c></row></sheetData>')
    members["xl/worksheets/sheet1.xml"] = sheet.encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for n, raw in members.items():
            archive.writestr(n, raw)
    assert held(tmp_path / "grid", "xlsx", out.getvalue(), monkeypatch) == "comparison_office_sheet_grid_limit"


def test_a_reply_with_a_repeated_item_id_is_still_held_item_ownership_under_the_profile(tmp_path, monkeypatch):
    original = cmp.read_worker

    def doubled(*args, **kwargs):
        reply = original(*args, **kwargs)
        reply["items"].append(copy.deepcopy(reply["items"][0]))
        return reply

    monkeypatch.setattr(cmp, "read_worker", doubled)
    assert held(tmp_path, "docx", files.docx(["One line."]), monkeypatch) == "comparison_office_item_ownership"


# --- PDFs (part 9): converted on the default route, windowed ------------------------------------------------------------

measure_spec = importlib.util.spec_from_file_location("a10_pdf_memory", HERE / "measure" / "docling_pdf_memory.py")
measure = importlib.util.module_from_spec(measure_spec)
measure_spec.loader.exec_module(measure)


def pdf_with_object_streams(pages=3):
    """An invented PDF whose catalog, page tree and font live in an object stream, with a cross-reference stream."""
    import zlib

    width, height = measure.A4
    contents, page_objects = [], []
    objects = {}
    next_id = 7
    kids = []
    for number in range(1, pages + 1):
        text = "BT /F1 12 Tf 60 780 Td (Ledger of the harbour, page %d) Tj ET" % number
        objects[next_id] = f"<< /Length {len(text)} >>\nstream\n{text}\nendstream".encode()
        objects[next_id + 1] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Resources << /Font "
                                f"<< /F1 3 0 R >> >> /Contents {next_id} 0 R >>").encode()
        kids.append(f"{next_id + 1} 0 R")
        next_id += 2
    packed = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
              2: f"<< /Type /Pages /Count {pages} /Kids [{' '.join(kids)}] >>".encode(),
              3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    index = b""
    body = b""
    for number, raw in packed.items():
        index += f"{number} {len(body)} ".encode()
        body += raw + b"\n"
    stream = zlib.compress(index + body)
    out = bytearray(b"%PDF-1.5\n")
    offsets = {}
    for number, raw in objects.items():
        offsets[number] = len(out)
        out.extend(f"{number} 0 obj\n".encode() + raw + b"\nendobj\n")
    offsets[4] = len(out)
    out.extend(f"4 0 obj\n<< /Type /ObjStm /N 3 /First {len(index)} /Filter /FlateDecode /Length {len(stream)} >>\n"
               .encode() + b"stream\n" + stream + b"\nendstream\nendobj\n")
    xref_id, size = 5, next_id
    offsets[xref_id] = len(out)
    rows = bytearray()
    for number in range(size):
        if number == 0:
            rows += bytes([0, 0, 0, 0, 0, 0])
        elif number in (1, 2, 3):
            rows += bytes([2, 0, 0, 0, 4, number - 1])
        elif number in offsets:
            rows += bytes([1]) + offsets[number].to_bytes(4, "big") + b"\x00"
        else:
            rows += bytes([0, 0, 0, 0, 0, 0])
    packed_rows = zlib.compress(bytes(rows))
    out.extend(f"{xref_id} 0 obj\n<< /Type /XRef /Size {size} /W [1 4 1] /Root 1 0 R /Filter /FlateDecode /Length "
               f"{len(packed_rows)} >>\nstream\n".encode() + packed_rows + b"\nendstream\nendobj\n")
    out.extend(f"startxref\n{offsets[xref_id]}\n%%EOF\n".encode())
    return bytes(out)


def convert_pdf(tmp_path, data, monkeypatch, **options):
    return convert(tmp_path, "pdf", data, monkeypatch=monkeypatch, **options)


def windows_of(receipt):
    """`W` and the windows it gives, as page ranges: the receipt records `window_pages` and the count `windows`."""
    facts = receipt["office"]["preflight"]
    pages, window = len(facts["pages"]), facts["window_pages"]
    ranges = [[first, min(first + window - 1, pages)] for first in range(1, pages + 1, window)]
    assert facts["windows"] == len(ranges)
    return window, ranges


def no_chunk_crosses_a_window(receipt):
    """Each chunk's items lie on the pages of one window."""
    window, windows = windows_of(receipt)
    by_id = {item["id"]: item for item in receipt["items"]}
    for proposal in receipt["metrics"]["projected_proposals"]:
        pages = {by_id[ref]["location"]["page"] for ref in proposal if "page" in by_id[ref]["location"]}
        assert any(all(first <= p <= last for p in pages) for first, last in windows), (proposal, windows)


@pytest.mark.parametrize("pages", [8, 32])
def test_a4_text_pdfs_convert_in_windows_without_a_hold(tmp_path, monkeypatch, pages):
    markdown, receipt, events = convert_pdf(tmp_path, measure.build_pdf(pages), monkeypatch)
    window, windows = windows_of(receipt)
    assert window == 3 and windows[0] == [1, 3] and windows[-1][1] == pages
    facts = receipt["office"]["preflight"]
    assert facts["pixels"] <= office.PIXELS and facts["raster_bytes"] <= office.RASTER_BYTES
    no_chunk_crosses_a_window(receipt)
    assert not events.of("DOCLING_OWNERSHIP_UNCHECKED")


def test_the_nine_page_pdf_keeps_its_pictures_and_scans_across_a_window_edge(tmp_path, monkeypatch, stub_page_job):
    data = measure.build_pdf(9, scanned=(6, 7), pictures=(3, 4))
    markdown, receipt, events = convert_pdf(tmp_path, data, monkeypatch)
    window, windows = windows_of(receipt)
    assert window == 3 and windows == [[1, 3], [4, 6], [7, 9]]
    pictures = [item for item in receipt["items"] if item["kind"] == "picture"]
    pages = sorted(item["location"]["page"] for item in pictures)
    assert [p for p in pages if p in (3, 4)] == [3, 4]
    assert {6, 7} <= set(pages)                      # both scans are assets, each on its own page
    assert receipt["metrics"]["asset_count"] >= 2
    no_chunk_crosses_a_window(receipt)


def test_a_pdf_written_with_object_streams_and_a_us_letter_pdf_are_converted(tmp_path, monkeypatch):
    markdown, receipt, _ = convert_pdf(tmp_path / "objstm", pdf_with_object_streams(), monkeypatch)
    assert receipt["status"] == "ready" and "Ledger of the harbour" in markdown
    monkeypatch.setattr(measure, "A4", (612, 792))
    markdown, receipt, _ = convert_pdf(tmp_path / "letter", measure.build_pdf(20), monkeypatch)
    window, windows = windows_of(receipt)
    assert windows[-1][1] == 20 and receipt["office"]["preflight"]["pages"][0]["width"] == 612


def one_pass_body(tmp_path, data, window):
    """The body Docling's reply gives in a single window, rendered by the module."""
    admission = office.admit(data, "pdf", lambda *a, **k: None)
    facts = dict(admission.facts, window_pages=window)
    trial = cmp.Trial(tmp_path, Path(PYTHON), Path(TOKENIZER), office.MODE, default=True)
    reply = cmp.read_worker(trial, "pdf", data, raster_guard=facts)
    items, _ = office.reconcile(admission, "pdf", data, reply)
    body, _, _ = office.render_office(items, "pdf", admission, {}, "assets")
    return body, reply


def test_windowed_text_gives_the_body_of_one_pass(tmp_path, monkeypatch):
    data = measure.build_pdf(32)
    (tmp_path / "one").mkdir()
    one, _ = one_pass_body(tmp_path / "one", data, 128)
    (tmp_path / "win").mkdir()
    windowed, _ = one_pass_body(tmp_path / "win", data, 3)
    assert windowed == one


def test_a_pdf_of_601_pages_is_still_held_and_an_a3_pdf_is_read_at_a_reduced_size(tmp_path, monkeypatch):
    assert held(tmp_path / "long", "pdf", measure.build_pdf(601), monkeypatch) == "comparison_office_pdf_page_limit"
    # SPEC-117 (AC-1): the page over the raster limit is no longer a hold; the worker reads a copy scaled to fit.
    monkeypatch.setattr(measure, "A4", (842, 1191))
    markdown, receipt, events = convert_pdf(tmp_path / "a3", measure.build_pdf(2), monkeypatch)
    assert receipt["status"] == "ready" and any(item["kind"] != "picture" for item in receipt["items"])
    assert [entry["page"] for entry in receipt["office"]["preflight"]["scaled"]] == [1, 2]
    assert events.of("PDF_PAGES_SCALED") == [{"pages": 2, "smallest_factor": "0.764", "largest_side_pt": 1191}]
    assert not events.of("DOCLING_OFFICE_HELD")
