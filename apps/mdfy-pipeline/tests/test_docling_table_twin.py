"""A place of a PDF page that the layout model gives as a table and as a picture: the table's text is in the note once,
and a picture that is only that table is left out. The worker's reply is invented, on small PDFs built here; one test
runs the real local worker on `fixtures/twin.pdf` and skips without it. No model is called."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import test_docling_holds_a10 as a10
from memory_os import door_steps
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.converters import docling_route, pdf_geometry
from memory_os.model_roles import ModelError, ModelRoles, Role

PAGE = (600, 900)
TABLE = (20, 100, 280, 200)  # left, bottom, right, top, in points
ROWS = [["Gr 1", "Gr 2", "Gr 3"], ["pump 3", "4", "7"], ["valve", "8", "9"], ["relay", "", "11"]]
IMAGE = "q 10 0 0 10 200 105 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q"


def cell(row, column, table=TABLE, width=80, height=20):
    """The box of a cell; the last 20 points of TABLE's box, under its rows, are free."""
    left, top = table[0] + column * width, table[3] - row * height
    return left, top - height, left + width, top


def place(box):
    return {"page": 1, "bbox": {"l": box[0], "b": box[1], "r": box[2], "t": box[3], "coord_origin": "BOTTOMLEFT"}}


def shade(box):
    return f"0.8 g {box[0]} {box[1]} {box[2] - box[0]} {box[3] - box[1]} re f"


def page_pdf(texts, paint, annotations, code_page=None):
    """With a `code_page` the words are written in its bytes, and the font has a table (ToUnicode) that names each byte by it."""
    written = [(text.encode(code_page or "latin-1"), box) for text, box in texts]
    drawn = [f"BT 0 g /F1 8 Tf {box[0] + 4} {box[1] + 6} Td ({text.decode('latin-1')}) Tj ET" for text, box in written]
    content = "\n".join([*paint, *drawn]).encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents 4 0 R /Annots [" % PAGE
               + b" ".join(b"<< /Type /Annot /Subtype /%s /F %d /Rect [200 105 240 118] >>" % each for each in annotations) + b"]"
               b" /Resources << /Font << /F1 5 0 R /F2 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica"
               b" /Encoding << /Type /Encoding /Differences [65 /g1 /g2 /g3] >> >> >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica%s >>" % (b" /ToUnicode 6 0 R" if code_page else b"")]
    if code_page:
        used = sorted(set(b"".join(text for text, _ in written)))
        names = "".join(f"<{byte:02X}> <{ord(bytes([byte]).decode(code_page)):04X}>\n" for byte in used)
        table = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapType 2 def\n1 begincodespacerange <00> <FF> endcodespacerange\n"
                 f"{len(used)} beginbfchar\n{names}endbfchar\nendcmap end end").encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(table) + table + b"\nendstream")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return bytes(out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))


def convert(tmp_path, monkeypatch, *, seen=ROWS, rows=None, table=TABLE, size=(80, 20), paint=(), annotations=(), loose=(),
            pictures=None, scan=False, backwards=False, placed={}, roles=ModelRoles(), epoch="e1", metrics={}, code_page=None):
    """The office route over an invented reply: a line for each cell of `seen`, the table as `rows`, the pictures.
    `placed` adds to the location of the lines it names."""
    pictures = (table,) if pictures is None else pictures
    lines = [(text, cell(r, c, table, *size)) for r, row in enumerate(seen) for c, text in enumerate(row) if text] + list(loose)
    intro, caption = ("Stock of the yard", (20, 870, 200, 882)), ("Table 1", (20, 850, 100, 862))
    head_row = [shade(cell(0, c, table, *size)) for c in range(len(seen[0]))]
    names = {"code_page": code_page} if code_page else {}      # the pages of test_docling_turned_pages.py have no such choice
    data = page_pdf([intro, caption, *lines], [*head_row, *paint], annotations, **names)
    items = [{"id": f"#/texts/{n}", "kind": "paragraph", "text": text, "location": place(box)}
             for n, (text, box) in enumerate([intro, caption, *lines])]
    if pictures:
        items[1]["location"]["caption_for"] = "#/pictures/0"
        for item in items[2:]:
            item["location"] |= {"picture": "#/pictures/0"} | placed.get(item["text"], {})
    head, body = items[:2], items[2:]
    found = [{"id": f"#/pictures/{n}", "kind": "picture", "location": place(box)} for n, box in enumerate(pictures)]
    if scan:
        found.append({"id": "full-page-scan:1", "kind": "picture", "supplement": True, "location": place((0, 0, *PAGE))})
    items = [*head, *found, *(reversed(body) if backwards else body),
             {"id": "#/tables/0", "kind": "table", "location": place(table),
              "rows": [[{"text": text} for text in row] for row in rows or seen]}]

    def worker(trial, kind, wire, **options):
        return {"items": items, "chunks": [[item["id"] for item in items]],
                "versions": {"docling": "2.99.0", "docling-core": "2.82.0",
                             "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08"},
                "metrics": {"transport_sha256": office.sha(wire), "losses": [], **metrics}}

    monkeypatch.setattr(cmp, "read_worker", worker)
    source = tmp_path / "source.pdf"
    source.write_bytes(data)
    digest, events = hashlib.sha256(data).hexdigest(), a10.Events()
    trial = cmp.Trial(tmp_path, source, source, office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, str(source), "pdf", digest, epoch, "unit-twin", roles, events)
    receipt = cmp.read_office_receipt(tmp_path, digest, epoch, "unit-twin", markdown, provenance)
    assert receipt["status"] == "ready"
    texts = {item["id"]: item.get("text") for item in items}
    left = [texts[item["id"]] for item in receipt["items"] if item["kind"] == "paragraph"][2:]
    return receipt, left, events.of("PDF_TABLE_READ_ONCE")


CELLS = sum(bool(text) for row in ROWS for text in row)


def test_a_table_given_twice_is_in_the_note_once_and_its_picture_is_left_out(tmp_path, monkeypatch):
    receipt, _, events = convert(tmp_path, monkeypatch)
    assert receipt["office"]["in_tables"] == [place(TABLE)]
    assert [item["id"] for item in receipt["items"]] == ["#/texts/0", "#/texts/1", "#/tables/0"]
    assert receipt["items"][1]["location"]["caption_for"] == "#/tables/0"
    assert receipt["items"][2]["location"]["caption_ids"] == ["#/texts/1"]
    assert receipt["office"]["slots"] == [] and receipt["chunks"]
    assert events == [{"pages": 1, "lines": CELLS, "pictures": 1, "kept": 0}]


@pytest.mark.parametrize(("extra", "stay"), [
    ({"paint": [IMAGE]}, []),
    ({"paint": [shade((110, 164, 150, 172))]}, []),  # a bar in a cell, beside its number
    ({"paint": [shade(cell(3, 1))]}, []),  # a coloured cell without text, alone in its row
    ({"annotations": [(b"Stamp", 4)]}, []),
    ({"pictures": [(20, 100, 280, 235)], "loose": [("Sales", (120, 220, 180, 232))]}, ["Sales"]),
], ids=["image", "bar", "coloured-cell", "stamp", "text-outside"])
def test_a_picture_that_is_more_than_the_table_stays_and_the_text_is_still_written_once(tmp_path, monkeypatch, extra, stay):
    receipt, left, events = convert(tmp_path, monkeypatch, **extra)
    assert left == stay
    [slot] = receipt["office"]["slots"]
    assert (slot["page"], slot["picture"]) == (1, 1) and "in_tables" not in receipt["office"]
    assert events == [{"pages": 1, "lines": CELLS, "pictures": 0, "kept": 1}]


def path(*points, matrix="1 0 0 1 0 0", paint="S"):
    """One path through these points; it stands over the words of the table, so words of the table are inside its box."""
    first, *rest = (f"{x} {y}" for x, y in points)
    return f"q {matrix} cm 1 w {first} m {' '.join(f'{point} l' for point in rest)} {paint} Q"


SIGNATURE = "q 1.5 w 100 130 m 120 190 130 110 150 170 c 160 120 175 195 240 135 c S Q"
STAMP = "q 2 w 230 150 m 230 172 212 190 190 190 c 168 190 150 172 150 150 c 150 128 168 110 190 110 c 212 110 230 128 230 150 c h S Q"


@pytest.mark.parametrize("mark", [
    SIGNATURE, STAMP,
    path((30, 150), (40, 190), (52, 150), (60, 180), (75, 140), (90, 185)),              # handwriting that a program saved as straight strokes
    path((40, 110), (90, 110), (90, 120), (52, 120), (52, 190), (40, 190), paint="f"),   # the outline of a letter, "L"
    path((0, 0), (90, 0), (90, 30), (0, 30), matrix=".97 .26 -.26 .97 60 130", paint="s"),   # a frame that was turned, as stamps are
    path((0, 0), (90, 40), matrix="1 0 0 1 60 130", paint="b"),
    "q 40 110 m 90 190 l 140 110 l h W n " + shade((30, 105, 150, 195)) + " Q",          # a ground seen only through an outline
    "BT /F2 40 Tf 60 130 Td (ABC) Tj ET",                                                # letters whose names the file does not give
], ids=["signature", "stamp", "handwriting", "letter", "turned-frame", "stroke", "through-an-outline", "unnamed-letters"])
def test_a_mark_drawn_over_a_table_keeps_the_picture_that_has_its_words(tmp_path, monkeypatch, mark):
    """The table has the words under a signature, a stamp or handwriting, and not those that the mark itself says."""
    receipt, left, events = convert(tmp_path, monkeypatch, paint=[mark])
    assert left == [] and len(receipt["office"]["slots"]) == 1 and "in_tables" not in receipt["office"]
    assert events == [{"pages": 1, "lines": CELLS, "pictures": 0, "kept": 1}]


@pytest.mark.parametrize("ground", [
    path((20, 100), (280, 100), (280, 200), (20, 200), paint="s"),                       # the border of the whole table, one path
    path((0, 0), (100, 0), (100, 260), (0, 260), matrix="0 1 -1 0 280 100", paint="s"),  # the same of a page that a program turned by 90 degrees
    " ".join(path((20, y), (280, y)) for y in range(100, 201, 20)),
    "q 20 100 260 100 re W n " + shade(cell(1, 0)) + " Q",
    "q 20 180 80 20 re 100 180 80 20 re 0.8 g f Q",                                      # the grounds of two cells in one path
], ids=["border", "turned", "lines", "clipped", "two-grounds"])
def test_the_grounds_and_the_borders_of_cells_are_no_marks(tmp_path, monkeypatch, ground):
    receipt, left, events = convert(tmp_path, monkeypatch, paint=[ground])
    assert left == [] and receipt["office"]["slots"] == [] and events[0]["pictures"] == 1


def test_a_page_with_more_lines_than_are_looked_at_keeps_its_picture(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_geometry, "MAX_PATH_SEGMENTS", 18)      # the grounds of the three cells of the first row have five each
    assert convert(tmp_path, monkeypatch)[0]["office"]["slots"] == []
    receipt, left, _ = convert(tmp_path, monkeypatch, paint=[path((20, 100), (280, 100), (280, 200), (20, 200), paint="s")])
    assert left == [] and len(receipt["office"]["slots"]) == 1


@pytest.mark.parametrize("words, slots", [({"lines": 1}, 0), ({"dropped": 2}, 1)])
def test_a_table_that_lost_words_keeps_its_picture(tmp_path, monkeypatch, words, slots):
    """The worker says that words of a table are in no item of its reply: only the picture shows them."""
    receipt, _, _ = convert(tmp_path, monkeypatch, metrics={"table_text": [{"page": 1, "table": "#/tables/0", **words}]})
    assert len(receipt["office"]["slots"]) == slots


DENSE = [[str(10000 + 10 * r + c) for c in range(10)] for r in range(45)]
DENSE_TABLE = (20, 20, 520, 830)


@pytest.mark.parametrize("extra", [
    {"paint": [shade(cell(3, c)) for c in range(3)]},                    # an empty shaded cell in a shaded row
    {"paint": [shade((20, 104, 280, 107))]},                             # a rule 3 points thick
    {"annotations": [(b"Link", 4), (b"Popup", 4), (b"Stamp", 2), (b"Stamp", 32)]},  # the last two: Hidden, NoView
    {"seen": DENSE, "table": DENSE_TABLE, "size": (50, 18),
     "paint": [shade(cell(r, c, DENSE_TABLE, 50, 18)) for r in range(1, 45) for c in range(10)]},
], ids=["shaded-row", "rule", "not-seen", "dense"])
def test_what_belongs_to_the_table_does_not_keep_its_picture(tmp_path, monkeypatch, extra):
    receipt, left, events = convert(tmp_path, monkeypatch, **extra)
    assert left == [] and receipt["office"]["slots"] == [] and events[0]["pictures"] == 1


@pytest.mark.parametrize("backwards", [False, True])
@pytest.mark.parametrize(("cell_text", "given", "stay"), [
    ("11", "", {"11"}),
    ("Gr 3", "", {"Gr 1", "Gr 2", "Gr 3", "pump 3"}),  # both words stand in other cells too
    ("", "9", {"9"}),  # the table has one "9" more than the lines
])
def test_a_word_the_table_has_not_as_often_stays_in_any_order(tmp_path, monkeypatch, cell_text, given, stay, backwards):
    rows = [[given if text == cell_text else text for text in row] for row in ROWS]
    receipt, left, events = convert(tmp_path, monkeypatch, rows=rows, backwards=backwards)
    assert set(left) == stay and events == [{"pages": 1, "lines": CELLS - len(stay), "pictures": 1, "kept": 0}]
    assert not any("picture" in item["location"] for item in receipt["items"])


def test_a_picture_on_part_of_a_table_changes_nothing(tmp_path, monkeypatch):
    """The table lost the "8" of its lower half, and another "8" stands above."""
    seen = [["Gr 1", "Gr 2", "Gr 3"], ["pump", "8", "7"], ["valve", "8", "9"]]
    rows = [*seen[:2], ["valve", "", "9"]]
    receipt, left, events = convert(tmp_path, monkeypatch, seen=seen, rows=rows, pictures=[(20, 100, 280, 165)])
    assert len(left) == 9 and len(receipt["office"]["slots"]) == 1 and events == []


@pytest.mark.parametrize(("location", "pictures"), [
    ({"caption_for": "#/tables/0"}, 1),
    ({"table_text_for": "#/tables/0"}, 1),
    ({"members": [place(cell(2, 0)), place((20, 300, 100, 312))]}, 0),  # its second member stands outside the table
], ids=["caption", "recovered", "member-outside"])
def test_a_caption_a_recovered_line_and_an_item_partly_outside_stay(tmp_path, monkeypatch, location, pictures):
    receipt, left, events = convert(tmp_path, monkeypatch, placed={"valve": location})
    assert left == ["valve"]
    assert events == [{"pages": 1, "lines": CELLS - 1, "pictures": pictures, "kept": 1 - pictures}]


FIGURE = (320, 400, 560, 600)
GROUND = [shade(cell(r, 0, TABLE)) for r in range(1, 4)]      # with this much of it the page counts as one with visual material


def reads(tmp_path, monkeypatch, name, *, once=True, figure=True, answers=lambda number: "Visible words.", **page):
    """The page of a table, given twice, and a drawn figure, read with a page model: the note's provenance and what became of its pictures.
    Without `once` as the version before this rule, which had the page model read the table's picture too."""
    asked = []

    def ask(role, *args, **options):
        asked.append(1)
        if (answer := answers(len(asked))) in ("model_abstained", "model_unavailable"):
            raise ModelError(answer)
        return {"text": answer, "claims": [], "credits": [], "lines": []}

    monkeypatch.setattr(Role, "ask", ask)
    with monkeypatch.context() as patch:
        if not once:
            patch.setattr(office, "_read_tables_once", lambda items, *_: (items, {}))
        receipt, _, _ = convert(tmp_path, patch, paint=[*GROUND, *([shade(FIGURE)] if figure else [])], pictures=(TABLE, FIGURE)[:1 + figure],
                                roles=ModelRoles(page_role=Role("m", "http://127.0.0.1:9/v1", "", provider="local")), epoch=name, **page)
    return receipt


RUSSIAN = [["Насос", "Расход", "Напор"], ["подпор", "4", "7"], ["клапан", "8", "9"], ["реле", "", "11"]]
WRONG = [[text.encode("cp1251").decode("cp1252") for text in row] for row in RUSSIAN]      # the same bytes, each named as another letter: "Íàñîñ"
FRENCH = [["Pièce", "Débit", "Été"], ["réglée", "4", "7"], ["élevé", "8", "9"], ["répétée", "", "11"]]
PORTUGUESE = [["Peça", "Vazão", "Pressão"], ["não há", "4", "7"], ["válvula", "8", "9"], ["ação", "", "11"]]


@pytest.mark.parametrize(("rows", "code_page", "slots"), [
    (WRONG, "cp1252", 1), (RUSSIAN, "cp1251", 0), (FRENCH, "cp1252", 0), (PORTUGUESE, "cp1252", 0)], ids=["wrong", "russian", "french", "portuguese"])
def test_a_table_whose_letters_have_wrong_names_keeps_the_picture_that_shows_the_right_ones(tmp_path, monkeypatch, rows, code_page, slots):
    """Old files name Cyrillic letters by the Latin ones of the same bytes: the page is seen right, and the table has none of its words."""
    receipt, left, events = convert(tmp_path, monkeypatch, seen=rows, code_page=code_page)
    assert left == [] and len(receipt["office"]["slots"]) == slots and len(receipt["office"].get("in_tables", ())) == 1 - slots
    assert events == [{"pages": 1, "lines": CELLS, "pictures": 1 - slots, "kept": slots}]
    if slots:
        assert reads(tmp_path, monkeypatch, "e2", figure=False, seen=rows, code_page=code_page)["office"]["readings"] == 1


@pytest.mark.parametrize("figure", [True, False])
def test_a_note_of_the_version_that_read_the_tables_picture_gives_way_to_one_that_leaves_it_out(tmp_path, monkeypatch, figure):
    before = reads(tmp_path, monkeypatch, "e1", once=False, figure=figure)
    assert [slot["outcome"] for slot in before["office"]["slots"]] == ["read"] * (1 + figure)

    def lost(after):
        saved = [{"epoch": report["epoch"], "unit": report["unit"], "note_sha256": report["note_sha256"], "readings": report["office"]["readings"],
                  "comparison_receipt_sha256": hashlib.sha256((tmp_path / f"{report['source_sha256']}.{report['epoch']}.json").read_bytes()).hexdigest()}
                 for report in (before, after)]
        monkeypatch.setattr(docling_route, "directory", lambda: tmp_path)
        return door_steps.page_text_lost(
            {"kind": "pdf", "sha256": before["source_sha256"]},
            {"provenance": json.dumps(saved[0]), "convert_model": "m", "convert_jobs_not_run": None, "convert_pages": None}, ModelRoles(),
            door_steps.StepResult("done", note={"sha256": after["note_sha256"]}, model="m", provenance=saved[1]), lambda *_, **__: None, renewal=True)

    after = reads(tmp_path, monkeypatch, "e2", figure=figure)
    assert after["office"]["readings"] == figure and after["office"]["in_tables"] == [place(TABLE)] and lost(after) is None
    if figure:
        assert lost(reads(tmp_path, monkeypatch, "e3", answers=lambda number: "model_abstained")) == "model_abstained"


def test_the_place_of_a_picture_left_out_is_told_in_the_originals_points():
    box = place((10, 20, 30, 40))["bbox"]
    admission = SimpleNamespace(pictures=[], in_tables=[{"page": 1, "bbox": box}],
                                scaled=[{"page": 1, "width": 1200, "height": 2700, "copy_width": 600, "copy_height": 900}])
    office.to_original_points(admission, [], {})
    assert [box[side] for side in "lbrt"] == [20, 60, 60, 120]


@pytest.mark.parametrize("scan", [False, True])
def test_a_table_given_once_is_not_touched(tmp_path, monkeypatch, scan):
    """A full-page scan is not the table's picture; "Gr 11" is no cell, though both its words stand in cells."""
    receipt, left, events = convert(tmp_path, monkeypatch, pictures=(), scan=scan, loose=[("Gr 11", cell(4, 0))])
    assert len(left) == CELLS + 1 and len(receipt["office"]["slots"]) == scan and events == []


@a10.needs_worker
def test_the_real_worker_gives_the_table_twice_and_the_note_has_it_once(tmp_path, monkeypatch):
    data = (Path(__file__).parent / "fixtures/twin.pdf").read_bytes()
    markdown, receipt, events = a10.convert(tmp_path, "pdf", data, monkeypatch=monkeypatch)
    assert [item["kind"] for item in receipt["items"]] == ["heading", "paragraph", "table", "paragraph"]
    assert receipt["status"] == "ready" and receipt["office"]["slots"] == [] and receipt["office"]["unread"] == {}
    assert markdown.count("фильтр") == 1
    assert events.of("PDF_TABLE_READ_ONCE") == [{"pages": 1, "lines": 126, "pictures": 1, "kept": 0}]
