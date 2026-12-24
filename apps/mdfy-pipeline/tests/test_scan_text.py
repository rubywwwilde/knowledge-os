"""T-418 (SPEC-336): a scanned page keeps its own text, a page that stands turned is said to be so, and a PDF's list
keeps its numbers.

The tests of part 1 run the real local Docling worker (the pinned interpreter of `MEMORY_OS_T325_PYTHON`, as
`test_spec117_route.py` does; they skip without it) on invented scans of two pages that the tests draw; the page job is
never configured and Granite is a stand-in, so no model is called. The tests of the notes of lists and of the labels
are pure."""

import io
import json
import re
import subprocess
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.converters import granite_route as granite

import test_docling_holds_a10 as a10
import test_docling_one_reading as one
import test_spec117_route as route
from test_spec117_copy import FONT, needs_font

A4 = (595, 842)
DPI = 150


# ---- invented files: pages that are a scan, a text layer, or both ----

def ink(lines, *, points=14, rotate=0, head=None, foot=None, bullets=False):
    """A scanned page of A4: `lines` in a paragraph, a running head and a foot if given, turned `rotate` degrees."""
    width, height = round(A4[0] * DPI / 72), round(A4[1] * DPI / 72)
    page = Image.new("L", (width, height), 250)
    draw = ImageDraw.Draw(page)
    size = round(points * DPI / 72)
    font = ImageFont.truetype(str(FONT), size)
    if head:
        draw.text((round(width * 0.08), round(height * 0.04)), head, font=font, fill=25)
    for number, line in enumerate(lines):
        y = round(height * 0.12) + round(size * (3.4 if bullets else 1.6)) * number
        if bullets:
            draw.text((round(width * 0.12), y), "\u2022", font=font, fill=25)
        draw.text((round(width * (0.17 if bullets else 0.08)), y), line, font=font, fill=25)
    if foot:
        draw.text((round(width * 0.45), round(height * 0.95)), foot, font=font, fill=25)
    return page.rotate(rotate, expand=True).resize((width, height)) if rotate else page


def pdf(pages):
    """A PDF of A4 pages written by hand. A page is `(picture, lines)`: a picture over the whole page (or none) and the
    lines of a text layer (or none), each `(x, y, text)` in points, in Helvetica 11."""
    objects, kids = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"], []

    def add(body):
        objects.append(body)
        return len(objects)

    for picture, lines in pages:
        content, resources = [], b"/Font << /F1 3 0 R >>"
        if picture is not None:
            data = zlib.compress(picture.convert("L").tobytes())
            number = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray "
                         b"/BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n" % (*picture.size, len(data))
                         + data + b"\nendstream")
            content.append("q %d 0 0 %d 0 0 cm /S Do Q" % A4)
            resources += b" /XObject << /S %d 0 R >>" % number
        for x, y, text in lines:
            escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            content.append(f"BT /F1 11 Tf {x} {y} Td ({escaped}) Tj ET")
        stream = "\n".join(content).encode("latin-1")
        stream_number = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << " + resources
                        + b" >> /Contents %d 0 R >>" % stream_number))
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % k for k in kids))
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    return bytes(out)


def scans(*pages, **options):
    return pdf([(ink(lines, **options), ()) for lines in pages])


# A sentence that runs on over the page's end: page 1 ends in a small Latin letter, page 2 starts with one (the case
# that Docling joins). The words that stand nowhere else mark each page.
LETTER_1 = ["Dear colleague,", "the harbour ledger was counted twice on Friday and the", "copper quarry list was signed before the kestrel",
            "lantern stock arrived at the orchard gate, so the cobalt", "lane stays closed for the timber carts until the ember"]
LETTER_2 = ["section pillow was moved to the marmalade shed and the", "saddle valve was checked by the north station engine", "before the gravel bridge report was sent on",
            "to the supply office of the willow harbour"]
FIRST, SECOND = "kestrel", "marmalade"


def converted(tmp_path, data, monkeypatch, **options):
    markdown, receipt, events, ledger, error = route.convert(tmp_path, data, monkeypatch, **options)
    assert error is None, error
    return markdown, receipt, events, ledger


def under(markdown, page):
    """The part of the note under a scanned page's picture, up to the next picture."""
    parts = re.split(r"!\[[^\]]*·? ?page (\d+)[^\]]*\]\([^)]*\)|!\[[^\]]*page (\d+)[^\]]*\]\([^)]*\)", markdown)
    marked, rest = {}, parts[1:]
    for index in range(0, len(rest) - 2, 3):
        marked[int(rest[index] or rest[index + 1])] = rest[index + 2]
    return marked.get(page, "")


def pages_with_text(receipt):
    return {item["location"]["page"] for item in receipt["items"] if item["kind"] != "picture"}


# ---- part 1: a scanned page keeps its own text ----

@a10.needs_worker
@needs_font
@pytest.mark.parametrize("stamp", [False, True])
def test_two_scanned_pages_that_run_on_each_keep_their_own_text(tmp_path, monkeypatch, stamp):
    # `stamp`: one line of a text layer on each page does not change what the page is (more than half is the OCR's)
    layer = [(300, 30, "No. 7")] if stamp else []
    data = pdf([(ink(LETTER_1), layer), (ink(LETTER_2), layer)])
    markdown, receipt, events, ledger = converted(tmp_path, data, monkeypatch)
    assert receipt["status"] == "ready" and pages_with_text(receipt) == {1, 2}
    if not stamp:     # a page with a line of a text layer has no picture and no place of its own (a named limit)
        assert FIRST in under(markdown, 1) and SECOND not in under(markdown, 1)
        assert SECOND in under(markdown, 2) and FIRST not in under(markdown, 2)
    assert "No text could be read" not in markdown and "stands turned" not in markdown
    assert set(ledger) <= {"model_not_configured"}
    assert markdown.count(SECOND) == 1 and markdown.count(FIRST) == 1


@a10.needs_worker
@needs_font
@pytest.mark.parametrize("first_is_scan", [True, False])
def test_a_text_layer_and_a_scan_in_either_order_keep_each_their_own_page(tmp_path, monkeypatch, first_is_scan):
    native = (None, [(60, 780 - 16 * n, line) for n, line in enumerate(LETTER_1 if first_is_scan else LETTER_2)])
    scan = (ink(LETTER_2 if first_is_scan else LETTER_1), ())
    data = pdf([scan, native] if first_is_scan else [native, scan])
    markdown, receipt, events, ledger = converted(tmp_path, data, monkeypatch)
    assert pages_with_text(receipt) == {1, 2} and "No text could be read" not in markdown
    assert set(ledger) <= {"model_not_configured"}


LIST_SCRIPT = r"""
import importlib.util, json, sys
from docling_core.types.doc import DoclingDocument, ProvenanceItem, BoundingBox, DocItemLabel, Size
from docling_core.types.doc.document import PageItem
spec = importlib.util.spec_from_file_location("child", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
doc = DoclingDocument(name="x")
for n in (1, 2):
    doc.pages[n] = PageItem(size=Size(width=595, height=842), page_no=n)
group = doc.add_group(name="list", label="list")
for n, page in ((1, 1), (2, 1), (3, 2), (4, 2)):
    prov = ProvenanceItem(page_no=page, bbox=BoundingBox(l=10, t=10 + n, r=100, b=20 + n), charspan=(0, 5))
    doc.add_list_item(text=f"item {n}", enumerated=True, marker=f"{n}.", parent=group, prov=prov)
metrics = {"losses": [], "table_cell_items": 0}
for scanned in (frozenset(), frozenset({1, 2})):
    items, aliases, _ = m.render_items(doc, "pdf", {}, {}, dict(metrics, losses=[]), 0, None, scanned)
    lists = [i for i in items if i["kind"] == "list"]
    print(json.dumps([[i["location"]["page"], i["text"]] for i in lists]))
"""


@a10.needs_worker
def test_a_list_that_goes_on_over_a_scanned_pages_end_is_one_block_on_each_page_and_other_pages_are_not_touched():
    child = Path(cmp.__file__).with_name("docling_structured_child.py")
    reply = subprocess.run([a10.PYTHON, "-I", "-c", LIST_SCRIPT, str(child)], capture_output=True, text=True, timeout=120)
    assert reply.returncode == 0, reply.stderr[-400:]
    plain, scanned = [json.loads(line) for line in reply.stdout.strip().splitlines()[-2:]]
    assert plain == [[1, "item 1\nitem 2\nitem 3\nitem 4"]]
    assert scanned == [[1, "item 1\nitem 2"], [2, "item 3\nitem 4"]]


WORKER_SCRIPT = r"""
import importlib.util, json, sys
from types import SimpleNamespace
from docling_core.types.doc import DoclingDocument, ProvenanceItem, BoundingBox, ContentLayer, Size
from docling_core.types.doc.document import PageItem
spec = importlib.util.spec_from_file_location("child", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def box(n): return BoundingBox(l=10, t=10 + n, r=100, b=20 + n)
doc = DoclingDocument(name="x")
for n in (1, 2):
    doc.pages[n] = PageItem(size=Size(width=595, height=842), page_no=n)
# page 1: a running head and a text; page 2: a running head alone
doc.add_text(label="page_header", text="head one", prov=ProvenanceItem(page_no=1, bbox=box(1), charspan=(0, 8)), content_layer=ContentLayer.FURNITURE)
doc.add_text(label="text", text="body one", prov=ProvenanceItem(page_no=1, bbox=box(30), charspan=(0, 8)))
doc.add_text(label="page_header", text="head two", prov=ProvenanceItem(page_no=2, bbox=box(1), charspan=(0, 8)), content_layer=ContentLayer.FURNITURE)
m.keep_only_text(doc, frozenset({1, 2}))
print(json.dumps({t.text: t.content_layer.value for t in doc.texts}))
# the window loop passes the scanned pages to render_items
cells = [SimpleNamespace(text="x", from_ocr=True)]
result = SimpleNamespace(document=doc, pages=[SimpleNamespace(page_no=n, cells=cells) for n in (1, 2)])
seen = []
class Stop(Exception): pass
def spy(*args, **kwargs):
    seen.append(sorted(args[7] if len(args) > 7 else kwargs.get("scanned", ())))
    raise Stop
m.convert_document = lambda *a, **k: result
m.recover_table_text = lambda d, p: {"lines": {}, "tables": []}
m.render_items = spy
try:
    m.convert_pdf_windows(None, sys.argv[2], {"ocr_pages": [], "ocr_regions": [], "losses": []}, None)
except Stop:
    pass
print(json.dumps(seen))
"""


def worker_facts(tmp_path):
    source = tmp_path / "one.pdf"
    source.write_bytes(pdf([(None, [(60, 780, "a")])]))
    child = Path(cmp.__file__).with_name("docling_structured_child.py")
    reply = subprocess.run([a10.PYTHON, "-I", "-c", WORKER_SCRIPT, str(child), str(source)], capture_output=True, text=True,
                           timeout=120)
    assert reply.returncode == 0, reply.stderr[-400:]
    layers, passed = [json.loads(line) for line in reply.stdout.strip().splitlines()[-2:]]
    return layers, passed


@a10.needs_worker
def test_a_head_is_text_only_on_a_scanned_page_that_holds_nothing_else(tmp_path):
    layers, _ = worker_facts(tmp_path)
    assert layers == {"head one": "furniture", "body one": "body", "head two": "body"}


@a10.needs_worker
def test_the_worker_hands_the_scanned_pages_to_the_list_blocks(tmp_path):
    _, passed = worker_facts(tmp_path)
    assert passed == [[1, 2]]


@a10.needs_worker
@needs_font
def test_a_page_with_only_a_running_head_keeps_it(tmp_path, monkeypatch):
    data = pdf([(ink(LETTER_1, head="Harbour office quarterly survey"), ()), (ink([], head="Orchard gate annual review"), ())])
    markdown, receipt, events, ledger = converted(tmp_path, data, monkeypatch)
    assert "annual review" in under(markdown, 2) and "No text could be read" not in markdown
    assert set(ledger) <= {"model_not_configured"}


def granite_reads(monkeypatch, outcomes):
    """Granite on, with a stand-in that answers page `pN` with `outcomes[N]`: a list of lines read, or `"truncated"`."""
    granite.install(granite.State("/granite/python", "/granite/weights", "available", "-"))

    def call_worker(state, pages, budget):
        rows = []
        for key, digest, _ in pages:
            reply = outcomes[int(key[1:])]
            lines = reply if isinstance(reply, list) else []
            rows.append({"key": key, "sha256": digest, "outcome": "read" if lines else reply, "tokens": 5, "scaled": 0,
                         "duration_ms": 5, "words": [], "aligned": 0, "unaligned": 0,
                         "items": [text if isinstance(text, dict) else
                                   {"n": n, "kind": "paragraph", "text": text, "box": [10, 10 + 10 * n, 200, 18 + 10 * n]}
                                   for n, text in enumerate(lines, 1)]})
        return {"manifest_sha256": one.granite_child.MANIFEST_SHA256, "versions": {}, "peak_mib": 1, "pages": rows}

    monkeypatch.setattr(granite, "call_worker", call_worker)


@a10.needs_worker
@needs_font
@pytest.mark.parametrize("second", ["truncated", ["Second page read by the local model."]])
def test_granites_reading_of_page_one_takes_nothing_from_page_two(tmp_path, monkeypatch, second):
    granite_reads(monkeypatch, {1: ["Granite read the first page, kestrel."], 2: second})
    markdown, receipt, events, ledger = converted(tmp_path, scans(LETTER_1, LETTER_2), monkeypatch)
    assert "Granite read the first page" in markdown and markdown.count("Granite read the first page") == 1
    if second == "truncated":
        assert SECOND in under(markdown, 2) and "No text could be read" not in markdown
    else:
        assert "Second page read by the local model" in markdown and SECOND not in markdown
    assert markdown.count("kestrel") == 1
    [dropped] = events.of("DOCLING_SCAN_OCR_DROPPED")
    assert dropped["local"] == (1 if second == "truncated" else 2)


@a10.needs_worker
@needs_font
def test_a_list_that_granite_read_keeps_the_markers_it_handed_over(tmp_path, monkeypatch):
    listed = {"n": 1, "kind": "list", "text": "Subject of the work\nThe buyer pays", "box": [10, 10, 200, 60],
              "members": [{"id": "1:1", "marker": "1.1.", "ordered": True, "box": [10, 10, 200, 30]},
                          {"id": "1:2", "marker": "b)", "ordered": True, "box": [10, 40, 200, 60]}]}
    granite_reads(monkeypatch, {1: [listed], 2: "truncated"})
    markdown, receipt, events, ledger = converted(tmp_path, scans(LETTER_1, LETTER_2), monkeypatch)
    assert "- 1.1. Subject of the work\n- b) The buyer pays" in markdown
    assert markdown.count("Subject of the work") == 1


@a10.needs_worker
@needs_font
@pytest.mark.parametrize("rotate", [180])
def test_a_turned_page_makes_the_file_partly_read_and_the_note_says_which_page(tmp_path, monkeypatch, rotate):
    markdown, receipt, events, ledger = converted(
        tmp_path, pdf([(ink(LETTER_1), ()), (ink(LETTER_2 * 6, rotate=rotate), ())]), monkeypatch)
    assert ledger.get("text_incomplete") == 1 and "no_ocr" not in ledger
    assert receipt["metrics"]["turned_pages"] == [2]
    assert "Most of the text on the scan on page 2 stands turned, and was not read." in markdown
    assert "page 1 stands turned" not in markdown and FIRST in under(markdown, 1)


@a10.needs_worker
@needs_font
def test_a_turned_page_of_few_lines_is_known_although_stray_signs_were_read_on_it(tmp_path, monkeypatch):
    russian = ["Журнал гавани был пересчитан дважды в пятницу вечером", "и список медного карьера подписан до того как запас",
               "фонарей пришёл к воротам сада поэтому дорога закрыта", "для повозок с лесом до самого утра понедельника"]
    markdown, receipt, events, ledger = converted(tmp_path, pdf([
        (ink(LETTER_1), ()), (ink(LETTER_2, rotate=180), ()), (ink(russian[:2], rotate=180), ()), (ink(russian, rotate=90), ()),
        (ink(russian), ())]), monkeypatch)
    assert receipt["metrics"]["turned_pages"] == [2, 3, 4] and ledger.get("text_incomplete") == 3


def chart(degrees):
    """An upright page with one short horizontal line and eighteen words that stand turned by `degrees`, like a chart's
    labels: measured with the worker's own count, 30 letters stand and 86 are read only the other way up (nearly three to
    one)."""
    page = ink(["Harbour chart"])
    font = ImageFont.truetype(str(FONT), round(14 * DPI / 72))
    words = "copper cobalt timber lantern orchard saddle valve gravel ember willow pillow quarry harbour anchor meadow thistle velvet bridge"
    for number, word in enumerate(words.split()):
        label = Image.new("L", (230, 50), 250)
        ImageDraw.Draw(label).text((4, 6), word, font=font, fill=25)
        page.paste(label.rotate(degrees, expand=True), (120 + number % 6 * 150, 300 + number // 6 * 330))
    return page


@a10.needs_worker
@needs_font
def test_an_upright_page_with_more_standing_words_than_lines_does_not_say_it_is_all_turned(tmp_path, monkeypatch):
    markdown, receipt, events, ledger = converted(tmp_path, pdf([(chart(90), ())]), monkeypatch)
    assert ledger.get("text_incomplete") == 1 and receipt["metrics"]["turned_pages"] == [1]
    assert "Most of the text on the scan on page 1 stands turned, and was not read." in markdown
    assert "The scan on page 1 stands turned" not in markdown and "its text was not read" not in markdown
    assert "Harbour chart" in markdown


@a10.needs_worker
@needs_font
def test_a_photograph_without_text_a_signature_and_a_blank_page_are_no_loss(tmp_path, monkeypatch):
    import random
    rnd = random.Random(7)
    photo = Image.effect_noise((620, 877), 40).filter(__import__("PIL.ImageFilter", fromlist=["x"]).GaussianBlur(9))
    signature = Image.new("L", (620, 877), 250)
    ImageDraw.Draw(signature).line([(100, 600), (180, 540), (230, 640), (330, 520), (420, 600)], fill=30, width=4)
    blank = Image.new("L", (620, 877), 250)
    markdown, receipt, events, ledger = converted(tmp_path, pdf([(photo, ()), (signature, ()), (blank, ())]), monkeypatch)
    assert receipt["status"] == "ready" and "turned_pages" not in receipt["metrics"]
    assert ledger == {"model_not_configured": 4} and "stands turned" not in markdown    # the three scans and the photograph's crop: no model looked (SPEC-339)
    assert markdown.count("No text could be read from the scan on page") == 3


# ---- the labels and the count, without the worker ----

def scan_items(*pages, text_on=()):
    box = {"l": 0, "t": 0, "r": 10, "b": 10, "coord_origin": "TOPLEFT"}
    items = [{"id": f"full-page-scan:{page}", "kind": "picture", "location": {"page": page, "picture": page, "bbox": box}}
             for page in pages]
    items += [{"id": f"#/texts/{page}", "kind": "paragraph", "text": "!", "location": {"page": page, "bbox": box}}
              for page in text_on]
    return items


def slots(*pages):
    return [{"picture": page, "page": page, "outcome": None} for page in pages]


def test_the_label_names_a_turned_page_a_page_that_lost_its_text_and_a_page_without_text():
    admission = SimpleNamespace(pictures=slots(1, 2, 3), scaled=[], recognised=frozenset({2}), turned=frozenset({1}))
    assert office.unread_scan_label(1, admission) == "Most of the text on the scan on page 1 stands turned, and was not read."
    assert office.unread_scan_label(2, admission) == "Text was recognised on the scan on page 2, but it could not be placed in this note."
    assert office.unread_scan_label(3, admission) == "No text could be read from the scan on page 3."


def test_a_turned_scan_with_a_stray_sign_is_labelled_turned_and_one_the_page_model_or_granite_read_is_not():
    items = scan_items(1, 2, 3, text_on=(1, 2, 3))
    admission = SimpleNamespace(pictures=slots(1, 2, 3), scaled=[], recognised=frozenset(), turned=frozenset({1, 2, 3}))
    admission.pictures[1]["outcome"] = "read"
    kept, _, _ = office.keep_one_reading(items, "pdf", admission, {3: SimpleNamespace(ids=["g"], items=[{"id": "g", "kind": "paragraph", "text": "read", "location": {"page": 3}}])})
    labels = {item["location"]["page"]: item.get("text") for item in kept if item["id"].startswith("full-page-scan:")}
    assert labels[1] == "Most of the text on the scan on page 1 stands turned, and was not read."
    assert labels[2] is None and labels[3] is None


def test_a_turned_scan_whose_image_is_left_out_says_so_after_the_label():
    items = scan_items(1)
    items[0]["left_out"] = True
    admission = SimpleNamespace(pictures=slots(1), scaled=[], recognised=frozenset(), turned=frozenset({1}))
    kept, _, _ = office.keep_one_reading(items, "pdf", admission, None)
    assert kept[0]["text"].startswith("Most of the text on the scan on page 1 stands turned, and was not read. (")


def test_a_scan_with_recognised_text_and_no_item_and_a_turned_one_each_count_once_as_text_incomplete():
    from memory_os import not_run
    with not_run.collecting() as ledger:
        cmp.note_unread_crops(SimpleNamespace(default=True), "pdf", {1: "model_not_configured", 2: "no_ocr"}, no_text={1, 2, 3, 4},
                              scans={1, 2, 3, 4}, missing={1, 3})
    assert dict(ledger) == {"text_incomplete": 2, "no_ocr": 2}


def test_an_outage_keeps_its_reason_on_a_scan_whose_text_is_missing():
    from memory_os import not_run
    with not_run.collecting() as ledger:
        cmp.note_unread_crops(SimpleNamespace(default=True), "pdf", {1: "model_unreachable"}, no_text={1}, scans={1}, missing={1})
    assert "text_incomplete" not in dict(ledger) and sum(dict(ledger).values()) == 1


# ---- part 2: a PDF's list keeps its numbers ----

def written(texts, markers, ordered, *, page=1):
    lines = [text for text in texts]
    members = [{"marker": m, "ordered": o} for m, o in zip(markers, ordered)]
    location = {"members": members, **({"page": page} if page else {})}
    return cmp._block({"kind": "list", "location": location}, "\n".join(lines), {}, "assets")


def test_the_printed_number_stands_before_each_line_of_a_pdfs_list_at_every_level():
    note = written(["Subject", "  The buyer pays", "  The seller ships", "Payment", "  one", "  two"],
                   ["1.", "1.1.", "1.2.", "2.", "a)", "b)"], [True] * 6)
    assert note.splitlines() == ["- 1. Subject", "  - 1.1. The buyer pays", "  - 1.2. The seller ships", "- 2. Payment",
                                 "  - a) one", "  - b) two"]


def test_a_gap_in_the_numbers_is_kept_as_printed_and_a_line_without_a_marker_gets_none():
    note = written(["three", "four", "seven", "plain"], ["3.", "4.", "7.", ""], [True, True, True, True])
    assert note.splitlines() == ["- 3. three", "- 4. four", "- 7. seven", "- plain"]


def test_a_bullet_stays_a_dash_and_a_check_mark_or_a_cross_is_written():
    note = written(["a", "b", "c", "d", "e"], ["-", "•", "✔", "✘", "✓"], [False] * 5)
    assert note.splitlines() == ["- a", "- b", "- ✔ c", "- ✘ d", "- ✓ e"]


def test_a_number_that_docling_took_off_a_line_that_only_looked_numbered_is_put_back():
    note = written(["million was paid", "mm bolts", "Section opened", "Smith signed"], ["1.5", "3.5", "2024.", "A."], [True] * 4)
    assert note.splitlines() == ["- 1.5 million was paid", "- 3.5 mm bolts", "- 2024. Section opened", "- A. Smith signed"]


def test_the_number_is_escaped_as_the_line_is_and_a_list_without_a_page_stays_without_numbers():
    assert written(["x"], ["[5]"], [True]).splitlines() == ["- \\[5\\] x"]
    word = written(["Subject", "Payment"], ["1.", "2."], [True, True], page=None)
    assert word.splitlines() == ["- Subject", "- Payment"]


def test_a_list_whose_members_do_not_match_its_lines_is_written_without_numbers():
    block = {"kind": "list", "location": {"page": 1, "members": [{"marker": "1.", "ordered": True}]}}
    assert cmp._block(block, "one\ntwo", {}, "assets").splitlines() == ["- one", "- two"]
