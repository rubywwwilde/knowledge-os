"""A place of a PDF page that the layout model gives as a table and as a picture: the table's text is in the note once,
and a picture that is only that table is left out. The worker's reply is invented, on small PDFs built here; one test
runs the real local worker on `fixtures/twin.pdf` and skips without it. No model is called."""

import hashlib
from pathlib import Path

import pytest

import test_docling_holds_a10 as a10
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.model_roles import ModelRoles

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


def page_pdf(texts, paint, annotations):
    drawn = [f"BT 0 g /F1 8 Tf {box[0] + 4} {box[1] + 6} Td ({text}) Tj ET" for text, box in texts]
    content = "\n".join([*paint, *drawn]).encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents 4 0 R /Annots [" % PAGE
               + b" ".join(b"<< /Type /Annot /Subtype /%s /F %d /Rect [200 105 240 118] >>" % each for each in annotations) + b"]"
               b" /Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return bytes(out + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref)


def convert(tmp_path, monkeypatch, *, seen=ROWS, rows=None, table=TABLE, size=(80, 20), paint=(), annotations=(), loose=(),
            pictures=None, scan=False, backwards=False, placed={}):
    """The office route over an invented reply: a line for each cell of `seen`, the table as `rows`, the pictures.
    `placed` adds to the location of the lines it names."""
    pictures = (table,) if pictures is None else pictures
    lines = [(text, cell(r, c, table, *size)) for r, row in enumerate(seen) for c, text in enumerate(row) if text] + list(loose)
    intro, caption = ("Stock of the yard", (20, 870, 200, 882)), ("Table 1", (20, 850, 100, 862))
    head_row = [shade(cell(0, c, table, *size)) for c in range(len(seen[0]))]
    data = page_pdf([intro, caption, *lines], [*head_row, *paint], annotations)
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
                "metrics": {"transport_sha256": office.sha(wire), "losses": []}}

    monkeypatch.setattr(cmp, "read_worker", worker)
    source = tmp_path / "source.pdf"
    source.write_bytes(data)
    digest, events = hashlib.sha256(data).hexdigest(), a10.Events()
    trial = cmp.Trial(tmp_path, source, source, office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, str(source), "pdf", digest, "e1", "unit-twin", ModelRoles(), events)
    receipt = cmp.read_office_receipt(tmp_path, digest, "e1", "unit-twin", markdown, provenance)
    assert receipt["status"] == "ready"
    texts = {item["id"]: item.get("text") for item in items}
    left = [texts[item["id"]] for item in receipt["items"] if item["kind"] == "paragraph"][2:]
    return receipt, left, events.of("PDF_TABLE_READ_ONCE")


CELLS = sum(bool(text) for row in ROWS for text in row)


def test_a_table_given_twice_is_in_the_note_once_and_its_picture_is_left_out(tmp_path, monkeypatch):
    receipt, _, events = convert(tmp_path, monkeypatch)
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
    assert (slot["page"], slot["picture"]) == (1, 1)
    assert events == [{"pages": 1, "lines": CELLS, "pictures": 0, "kept": 1}]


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
