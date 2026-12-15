"""Original fictional Office/PDF cases and independently authored SPEC-086 answers."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import re

from PIL import ImageDraw

import docx_fixtures as word
from sheet_fixtures import declared_size_workbook, ratio_workbook
from docling_web_fixtures import FIRST
from t325_corpus import (
    _Page, _digital_control, _font, _office_stable, _pdf, _raster_figure, _raster_scan,
    _scan_control, _slides, _stress_pdf, _word, _workbook,
)

FROZEN = {
    "native-950.pdf": "8bf85c27c27225708458ead9139fccc128779898929b403544aba4d10efc7d6b",
    "legacy-workbook.xls": "a2281f38b6c81e19e4afb77d98127e0eed1fd9dcb00ee98ecc2a7a9b4fe949fc",
    "prior-diagrams.pdf": "5c03e56fe6a190d4a2c9987eac7ecc62a36aeac57827dc37fdc9c5d1a2872638",
}
ALIAS_KIND = {
    "pdf": "pdf", "docx": "docx", "pptx": "pptx",
    "xlsx": "xlsx", "xlsm": "xlsx", "xltx": "xlsx", "xltm": "xlsx", "xls": "xlsx",
    "doc": None, "ppt": None, "docm": None, "pptm": None,
}
MAIN_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    "xlsm": "application/vnd.ms-excel.sheet.macroEnabled.main+xml",
    "xltx": "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml",
    "xltm": "application/vnd.ms-excel.template.macroEnabled.main+xml",
}
MIXED_PIXEL = "PIXEL NOTE: RAVEN 784"
VISUAL_ANSWER = "A purple rectangle, a teal angled path and an orange outlined circle."
FIXED = datetime(2026, 1, 1, tzinfo=UTC)
VBA_MARKER = b"SPEC-086 inert macro payload, package ownership only"


@dataclass(frozen=True)
class Fixture:
    name: str
    raw: bytes
    present: tuple = ()
    absent: tuple = ()
    probes: tuple = ()
    coordinates: tuple = ()
    sections: tuple = ()
    candidate_reason: str | None = None
    reference_reason: str | None = None
    visual: str | None = None

    @property
    def key(self):
        return self.name.rsplit(".", 1)[0]

    @property
    def alias(self):
        return self.name.rsplit(".", 1)[1].lower()

    @property
    def kind(self):
        return ALIAS_KIND[self.alias]

    @property
    def sha(self):
        return sha256(self.raw).hexdigest()


def rewrite(raw, edit, extras=None):
    """Repack only the fictional fixture parts that the author explicitly changes."""
    buffer = BytesIO()
    with ZipFile(BytesIO(raw)) as original, ZipFile(buffer, "w") as updated:
        for old in original.namelist():
            name, data = edit(old, original.read(old))
            if name is not None:
                updated.writestr(ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, compress_type=ZIP_DEFLATED)
        for name, data in (extras or {}).items():
            updated.writestr(ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, compress_type=ZIP_DEFLATED)
    return buffer.getvalue()


def native_950(width=950, height=950, extra_page_keys=b""):
    # Default arguments preserve the exact 616-byte source from the geometry-only review.
    content = b"BT /F1 12 Tf 40 480 Td (Synthetic table station: cobalt lane 143.) Tj ET\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}]".encode()
         + extra_page_keys + b" /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
    ]
    raw = bytearray(b"%PDF-1.4\n")
    offsets = []
    for ordinal, obj in enumerate(objects, 1):
        offsets.append(len(raw))
        raw.extend(f"{ordinal} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(raw)
    raw.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        raw.extend(f"{offset:010} 00000 n \n".encode())
    raw.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(raw)


def pdf_cases(broad):
    for name, make in (("pdf-digital", _digital_control), ("pdf-scan", _scan_control), ("pdf-stress", _stress_pdf)):
        original, probes = make()
        yield Fixture(name + ".pdf", original, probes=tuple(probes),
                      reference_reason="visual_unread" if name == "pdf-scan" else None)
    # SPEC-117: a page of 950 pt is over the raster limit and is read as a copy at the largest factor that fits.
    yield Fixture("native-950.pdf", native_950(), ("Synthetic table station: cobalt lane 143.",))
    yield Fixture("pdf-escaped-userunit.pdf", native_950(612, 792, b" /User#55nit 2"),
                  ("Synthetic table station: cobalt lane 143.",),
                  candidate_reason="comparison_office_pdf_geometry_unsupported")
    pages = [_Page() for _ in range(12)]
    for ordinal, page in enumerate(pages, 1):
        page.text(40, 72, f"Native aggregate control page {ordinal}: slate pipeline observation.")
    yield Fixture("pdf-total.pdf", _pdf(*pages), ("Native aggregate control page 1", "Native aggregate control page 12"),
                  candidate_reason="comparison_office_pdf_book_limit")
    page = _Page()
    page.text(40, 64, "Field map caption before the northwest switch.", size=16, bold=True)
    page.text(40, 138, "Selectable route heading 71429 on the left.")
    page.text(40, 175, "A custodian checks each unlabeled port.")
    drawing = _raster_figure()
    ImageDraw.Draw(drawing).text((105, drawing.height - 93), MIXED_PIXEL, font=_font(33), fill=0)
    page.image(drawing, 287, 205, 287, 209)
    page.text(282, 440, "Caption of the southeast image: stock dimension only.", size=11)
    page.text(45, 710, "Terminal native marker 710.")
    yield Fixture("pdf-mixed.pdf", _pdf(page),
                  ("Field map caption before the northwest switch.", "Selectable route heading 71429", "Terminal native marker 710."),
                  probes=({"id": "mixed-region", "kind": "ocr", "text": MIXED_PIXEL, "pixel_only": True,
                           "source": {"page": 1, "bbox": [287, 205, 574, 414]}},),
                  coordinates=({"page": 1, "bbox": [287, 205, 574, 414], "origin": "TOPLEFT", "tolerance_pt": 18},),
                  visual=MIXED_PIXEL)
    image_page = _raster_scan("Disrupted counters", [
        ["Station", "Reading", "Reading"], ["East", "67415", "67514"], ["West", "78134", "78431"],
    ])
    yield Fixture("pdf-disrupted-scan.pdf", _pdf(image_page), reference_reason="visual_unread", coordinates=(
        {"page": 1, "bbox": [45, 195, 560, 385], "origin": "TOPLEFT", "tolerance_pt": 25, "kind": "table"},
        {"page": 1, "bbox": [0, 0, 612, 792], "origin": "TOPLEFT", "tolerance_pt": 1, "kind": "picture"},
    ), probes=({"id": "repeated-column-associated", "kind": "table",
                "rows": [["Station", "Reading", "Reading"], ["East", "67415", "67514"], ["West", "78134", "78431"]],
                "source": {"page": 1, "bbox": [45, 195, 560, 385]}, "answers": [
                    {"question": "What is the second Reading of East?", "answer": "67514", "row": 1,
                     "column": 2, "row_header": "East", "column_header": "Reading"},
                    {"question": "What is the first Reading of West?", "answer": "78134", "row": 2,
                     "column": 1, "row_header": "West", "column_header": "Reading"},
                ]},))
    vector = _Page()
    vector.text(55, 84, "Before the return schematic.", bold=True)
    vector.commands += [
        "q 0.2 0.2 0.2 RG 4 w 314 515 167 84 re S 346 551 m 437 551 l S",
        "420 535 m 437 551 l 420 567 l S Q",
    ]
    vector.text(309, 317, "Kiln grate diagram: operator notes.")
    vector.text(55, 685, "After the return schematic.")
    yield Fixture("pdf-vector.pdf", _pdf(vector), ("Before the return schematic.", "After the return schematic."),
                  coordinates=({"page": 1, "bbox": [314, 193, 481, 277], "origin": "TOPLEFT", "tolerance_pt": 24},))
    yield Fixture("prior-diagrams.pdf", (broad / "control/pdf-diagrams.pdf").read_bytes())


def inline_word(*, external=True):
    picture1 = word.drawing_run(word.blip(embed="rIdFigure"), "First rotor crop", 21)
    picture2 = word.drawing_run(word.blip(embed="rIdFigure"), "Second rotor crop", 22)
    refused = word.drawing_run(word.blip(link="rIdRemote"), "Remote crop", 23)
    body = (
        word.p("Mast inspection", "Heading1")
        + "<w:p>" + word.run("Left larch in the same paragraph. ") + picture1
        + word.run(" Right birch completes that paragraph.") + word.run("No hidden current value.", hidden=True)
        + "<w:del w:id='4'><w:r><w:delText>Deleted figure discussion.</w:delText></w:r></w:del></w:p>"
        + "<w:p>" + word.run("The spare housing is shown second. ") + picture2
        + word.run(" Terminal pressure marks belong here.") + "</w:p>"
        + ("<w:p>" + word.run("Unreachable source follows ") + refused
           + word.run(" and reading continues.") + "</w:p>" if external else "")
    )
    header = f'<w:hdr xmlns:w="{word.NS["w"]}"><w:p><w:r><w:t>Omitted document header.</w:t></w:r></w:p></w:hdr>'
    # Add the section reference to ensure the unwanted relationship is genuinely attached.
    extra = '<w:sectPr><w:headerReference w:type="default" r:id="rIdHeader"/></w:sectPr>'
    parts = {"word/styles.xml": word.STYLES, "word/media/returns.png": FIRST, "word/header1.xml": header}
    refs = [
        ("rIdStyles", word.REL + "styles", "styles.xml", False),
        ("rIdFigure", word.REL + "image", "media/returns.png", False),
        ("rIdRemote", word.REL + "image", "https://spec086-fixture.invalid/never-image.png", True),
        ("rIdHeader", word.REL + "header", "header1.xml", False),
    ]
    raw = word.package(body + extra, parts=parts, doc_rels=refs, overrides=[
        ("/word/styles.xml", word.CT_PREFIX + "styles+xml"), ("/word/header1.xml", word.CT_PREFIX + "header+xml"),
    ])
    return Fixture("word-inline.DOCX" if external else "word-inline-local.DOCX", raw,
                   ("Mast inspection", "Left larch in the same paragraph.", "Right birch completes that paragraph.",
                    "No hidden current value", "The spare housing is shown second.", "Terminal pressure marks belong here.")
                   + (("and reading continues.",) if external else ()),
                   ("Deleted figure discussion", "Omitted document header", "never-image.png"),
                   coordinates=({"part": "word/document.xml", "paragraph": 2, "drawing": 1},
                                {"part": "word/document.xml", "paragraph": 3, "drawing": 1}),
                   visual=VISUAL_ANSWER)


def ordered_deck():
    from pptx import Presentation
    from pptx.util import Inches

    deck = Presentation()
    deck.core_properties.created = deck.core_properties.modified = FIXED
    authored = [
        ("Twin title", "First light timing belongs here.", "Speaker memo ALDER 108."),
        ("Twin title", "Second light timing belongs here.", "Speaker memo LARCH 189."),
        ("", "", "Third note without other shapes."),
        ("", "", ""),
    ]
    for index, (title, body, note) in enumerate(authored, 1):
        slide = deck.slides.add_slide(deck.slide_layouts[1 if title else 6])
        if title:
            slide.shapes.title.text = title
            slide.placeholders[1].text = body
            slide.shapes.add_picture(BytesIO(FIRST), Inches(1.1 + index), Inches(2.5), Inches(2.2), Inches(1.5))
        if note:
            slide.notes_slide.notes_text_frame.text = note
        if index == 4:
            slide._element.set("show", "0")
    out = BytesIO()
    deck.save(out)
    stable = _office_stable(out.getvalue())

    def rename(name, data):
        for before, after in ((1, 32), (2, 7), (3, 45), (4, 18)):
            if name.endswith((f"slide{before}.xml", f"slide{before}.xml.rels")):
                name = name.replace(f"slide{before}.xml", f"slide{after}.xml")
            if name.endswith((".xml", ".rels")):
                data = data.replace(f"slides/slide{before}.xml".encode(), f"slides/slide{after}.xml".encode())
        return name, data

    return Fixture("deck-ordered.PPTX", rewrite(stable, rename),
                   ("Twin title", "First light timing belongs here.", "Speaker memo ALDER 108.",
                    "Second light timing belongs here.", "Speaker memo LARCH 189.", "Third note without other shapes."),
                   ("Click to edit Master text",),
                   sections=tuple({"slide": n, "part": f"ppt/slides/slide{part}.xml", "hidden": n == 4,
                                   "note": authored[n - 1][2]} for n, part in enumerate((32, 7, 45, 18), 1)),
                   visual=VISUAL_ANSWER)


def workbook_template(book):
    book.properties.created = book.properties.modified = FIXED
    buffer = BytesIO()
    book.save(buffer)
    return _office_stable(buffer.getvalue())


def sparse_workbook(*, detailed=True):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as SheetImage
    from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor

    book = Workbook()
    first = book.active
    first.title = "Sparse stock"
    first["C7"] = "Pair"
    first.merge_cells("C7:D7")
    first["C9"], first["D9"] = "Retained scale", "=123*2"
    first["D9"].number_format = "0.00"
    first["C10"], first["D10"] = "Cache absent", "=2+7"
    first["D10"].number_format = "0.00"
    if detailed:
        first["C11"] = "Hidden row marker"
        first.row_dimensions[11].hidden = True
        first["F9"] = "Hidden column marker"
        first.column_dimensions["F"].hidden = True
        first["C12"] = "After anchors."
        first.add_image(SheetImage(BytesIO(FIRST)), "B5")
        image = SheetImage(BytesIO(FIRST))
        image.anchor = TwoCellAnchor(_from=AnchorMarker(col=1, row=4), to=AnchorMarker(col=3, row=9))
        first.add_image(image)
    second = book.create_sheet("Light records")
    second["D9"] = "Pair"
    if detailed:
        hidden = book.create_sheet("Dark check")
        hidden["B2"] = "Hidden worksheet marker"
        hidden.sheet_state = "hidden"
        book.create_sheet("Empty register")
    raw = workbook_template(book)

    def cache(name, data):
        if name == "xl/worksheets/sheet1.xml":
            assert b"<f>123*2</f><v></v>" in data
            data = data.replace(b"<f>123*2</f><v></v>", b"<f>123*2</f><v>246</v>")
        return name, data

    return rewrite(raw, cache)


def variant(raw, subtype, *, macro=False):
    def tag(name, data):
        if name == "[Content_Types].xml":
            data = data.replace(MAIN_TYPES["xlsx"].encode(), MAIN_TYPES[subtype].encode())
            if macro:
                data = data.replace(
                    b"</Types>", b'<Override PartName="/xl/vbaProject.bin" ContentType="application/vnd.ms-office.vbaProject"/></Types>',
                )
        if macro and name == "xl/_rels/workbook.xml.rels":
            data = data.replace(b"</Relationships>", b'<Relationship Id="rIdVba" '
                                b'Type="http://schemas.microsoft.com/office/2006/relationships/vbaProject" '
                                b'Target="vbaProject.bin"/></Relationships>')
        return name, data

    return rewrite(raw, tag, {"xl/vbaProject.bin": VBA_MARKER} if macro else None)


def sparse_limit(sheets, last, merge=None):
    """Author only two occupied nodes in each worksheet, with an independently known padded rectangle."""
    from openpyxl import Workbook

    book = Workbook()
    for index in range(1, sheets + 1):
        sheet = book.active if index == 1 else book.create_sheet()
        sheet.title = f"Row limits {index}"
        sheet["A1"] = f"First fixture station {index}"
        if merge is None:
            sheet[f"A{last}"] = f"Last fixture station {index}"
    raw = workbook_template(book)
    if merge:
        def rewrite_merge(name, data):
            if name == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</sheetData>", b'</sheetData><mergeCells count="1"><mergeCell ref="'
                                    + merge.encode() + b'"/></mergeCells>')
            return name, data

        raw = rewrite(raw, rewrite_merge)
    return raw


def cases(frozen, broad):
    stored = {
        "pdf-digital": "survey-control.pdf",
        "pdf-scan": "scan-control.pdf",
        "pdf-stress": "winter-survey.pdf",
        "word-frozen": "maintenance.docx",
        "deck-frozen": "lantern-deck.pptx",
        "sheet-frozen": "intake-dispatch.xlsx",
    }

    def check_frozen(fixture):
        if fixture.key in stored:
            original = (frozen / stored[fixture.key]).read_bytes()
            if original != fixture.raw:
                raise ValueError(f"frozen_t325_source_drift:{fixture.key}")
        expected = FROZEN.get(fixture.name)
        if expected is not None and expected != fixture.sha:
            raise ValueError(f"historical_frozen_source_drift:{fixture.name}")
        return fixture

    for fixture in pdf_cases(broad):
        yield check_frozen(fixture)
    for name, make in (("word-frozen.docx", _word), ("deck-frozen.pptx", _slides), ("sheet-frozen.xlsx", _workbook)):
        raw, probes = make()
        yield check_frozen(Fixture(name, raw, probes=tuple(probes),
                                   visual="Three dark bars have different heights above a dark horizontal line."
                                   if name == "sheet-frozen.xlsx" else None))
    yield inline_word()
    yield inline_word(external=False)
    yield ordered_deck()

    sparse = sparse_workbook()
    names = {"xlsx": "book-native.XLSX", "xlsm": "book-macro.XLSM", "xltx": "book-template.XLTX",
             "xltm": "book-macro-template.XLTM", "xls": "book-ooxml.XLS"}
    for alias, name in names.items():
        subtype = alias if alias != "xls" else "xlsx"
        raw = variant(sparse, subtype, macro=subtype in {"xlsm", "xltm"})
        yield Fixture(name, raw, ("Sparse stock", "Retained scale", "246.00", "Cache absent", "Light records",
                            "Hidden row marker", "Hidden column marker", "Hidden worksheet marker"),
                      (VBA_MARKER.decode(),),
                      sections=tuple({"sheet": idx, "name": label, "hidden": idx == 3}
                                     for idx, label in enumerate(("Sparse stock", "Light records", "Dark check",
                                                                   "Empty register"), 1)),
                      coordinates=(
                          {"sheet": 1, "address": "C7", "display": "Pair", "merge": "C7:D7"},
                          {"sheet": 1, "address": "D7", "owner": "C7", "display": ""},
                          {"sheet": 1, "address": "D9", "display": "246.00"},
                          {"sheet": 1, "address": "D10", "display": ""},
                          {"sheet": 2, "address": "D9", "display": "Pair"},
                          {"sheet": 1, "address": "C11", "display": "Hidden row marker", "hidden_row": True},
                          {"sheet": 1, "address": "F9", "display": "Hidden column marker", "hidden_column": True},
                          {"sheet": 3, "address": "B2", "display": "Hidden worksheet marker"},
                          {"sheet": 1, "anchor": "B5", "end_anchor": "D10", "occurrence": 1},
                          {"sheet": 1, "anchor": "B5", "end_anchor": None, "occurrence": 2},
                      ), visual=VISUAL_ANSWER if alias == "xlsx" else None)
    lean = sparse_workbook(detailed=False)
    for alias, subtype in (("xlsx", "xlsx"), ("xlsm", "xlsm"), ("xltx", "xltx"), ("xltm", "xltm"), ("xls", "xlsx")):
        raw = variant(lean, subtype, macro=subtype in {"xlsm", "xltm"})
        yield Fixture(f"book-subtype-{alias}.{alias.upper()}", raw, ("Sparse stock", "246.00", "Light records"),
                      coordinates=(
                          {"sheet": 1, "address": "C7", "display": "Pair", "merge": "C7:D7"},
                          {"sheet": 1, "address": "D7", "owner": "C7", "display": ""},
                          {"sheet": 1, "address": "D9", "display": "246.00"},
                          {"sheet": 1, "address": "D10", "display": ""},
                          {"sheet": 2, "address": "D9", "display": "Pair"},
                      ))
    yield check_frozen(Fixture("legacy-workbook.xls", (broad / "a/legacy-xls-a.xls").read_bytes(),
                               candidate_reason="xlsx_legacy_binary", reference_reason="xlsx_legacy_binary"))
    yield Fixture("spread-padded.xlsx", sparse_limit(1, 100_001), ("First fixture station 1",),
                  coordinates=({"padded": 100_001, "merged": 0},), candidate_reason="comparison_office_sheet_grid_limit")
    yield Fixture("spread-merged.xlsx", sparse_limit(1, 0, "A1:A100001"), ("First fixture station 1",),
                  coordinates=({"padded": 100_001, "merged": 100_001},), candidate_reason="comparison_office_sheet_grid_limit")
    yield Fixture("spread-aggregate.xlsx", sparse_limit(6, 90_001), ("First fixture station 1", "First fixture station 6"),
                  coordinates=({"padded": 540_006, "merged": 0},), candidate_reason="comparison_office_sheet_grid_limit")
    yield Fixture("spread-adjacent.xlsx", sparse_limit(1, 100_000), ("First fixture station 1",),
                  coordinates=({"padded": 100_000, "merged": 0},
                               {"sheet": 1, "address": "A1", "display": "First fixture station 1"},
                               {"sheet": 1, "address": "A100000", "display": "Last fixture station 1"}))

    def malformed_sheet(change):
        return rewrite(sparse, lambda name, data: (name, change(data) if name == "xl/worksheets/sheet1.xml" else data))

    overlap = malformed_sheet(lambda data: data.replace(
        b'<mergeCells count="1"><mergeCell ref="C7:D7"/></mergeCells>',
        b'<mergeCells count="2"><mergeCell ref="C7:D7"/><mergeCell ref="C7:C8"/></mergeCells>'))
    yield Fixture("overlap-merge.xlsx", overlap, candidate_reason="xlsx_malformed", reference_reason="xlsx_malformed")
    out_of_bounds = malformed_sheet(lambda data: data.replace(b'r="D9"', b'r="XFE9"'))
    yield Fixture("outside-cell.xlsx", out_of_bounds, candidate_reason="xlsx_malformed", reference_reason="xlsx_malformed")
    yield Fixture("package-declared.xlsx", declared_size_workbook(), candidate_reason="xlsx_limit", reference_reason="xlsx_limit")
    yield Fixture("package-ratio.xlsx", ratio_workbook(), candidate_reason="xlsx_limit", reference_reason="xlsx_limit")
    malformed_pdf = b"%PDF-1.4\n%dangling catalog\n"
    yield Fixture("malformed-pdf.pdf", malformed_pdf, candidate_reason="malformed_pdf", reference_reason="malformed_pdf")
    yield Fixture("malformed-word.docx", b"PK\x03\x04corrupt document package", candidate_reason="docx_malformed",
                  reference_reason="docx_malformed")
    yield Fixture("malformed-deck.pptx", b"PK\x03\x04broken presentation package", candidate_reason="pptx_malformed",
                  reference_reason="pptx_malformed")
    for name, original in (("binary-word.doc", "a/legacy-doc-a.doc"), ("binary-slide.ppt", "a/legacy-ppt-a.ppt")):
        yield Fixture(name, (broad / original).read_bytes(), candidate_reason="unsupported_source",
                      reference_reason="unsupported_source")
    blocked_word = rewrite(_word()[0], lambda name, data: (name, data.replace(word.MAIN_CT.encode(),
        b"application/vnd.ms-word.document.macroEnabled.main+xml") if name == "[Content_Types].xml" else data))
    yield Fixture("blocked-word.docm", blocked_word, candidate_reason="unsupported_source", reference_reason="unsupported_source")
    blocked_deck = rewrite(_slides()[0], lambda name, data: (name, data.replace(
        b"application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
        b"application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml") if name == "[Content_Types].xml" else data))
    yield Fixture("blocked-deck.pptm", blocked_deck, candidate_reason="unsupported_source", reference_reason="unsupported_source")
    marker = word.package(word.p("Read literal mdfy-v3-0- inside ordinary prose after lunch."))
    yield Fixture("office-marker.docx", marker, ("mdfy-v3-0-",))
