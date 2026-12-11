"""Generate the fictional SPEC-080 originals and author-side evidence, without a converter.

Run `python -B scenarios/t325_corpus.py DIRECTORY` in the locked development environment.
PDF regions use [left, top, right, bottom] in points, with the origin at the top left.
Page, slide, sheet and paragraph numbers start at one. Table cell coordinates start at zero.
Source byte intervals are half-open and separate from the eventual converted Markdown offsets.
"""

import argparse
import base64
import json
import re
import zlib
from datetime import UTC, datetime
from hashlib import sha256
from html import escape
from io import BytesIO
from pathlib import Path
from urllib.parse import quote_from_bytes
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont

import docx_fixtures as docx


PAGE_WIDTH, PAGE_HEIGHT = 612, 792
FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _probe(identifier, kind, **evidence):
    return {"id": identifier, "kind": kind, **evidence}


def _region(page, *bbox):
    return {"page": page, "bbox": list(bbox)}


def _answer(question, answer, row, column, row_header, column_header, **other):
    return {"question": question, "answer": answer, "row": row, "column": column,
            "row_header": row_header, "column_header": column_header, **other}


def _span(row, column, rowspan=1, colspan=1):
    return {"row": row, "column": column, "rowspan": rowspan, "colspan": colspan}


def _source_interval(raw, text):
    encoded = text.encode("utf-8")
    start = raw.index(encoded)
    return [start, start + len(encoded)]


def _stream(header, contents):
    return b"<< " + header + b" /Length %d >>\nstream\n" % len(contents) + contents + b"\nendstream"


class _Page:
    """Draw the fixture on PDF points measured down from the top for easy comparison with regions."""

    def __init__(self):
        self.commands = []
        self.images = []

    def text(self, x, y, lines, size=12, *, bold=False, leading=15):
        # Only the native PDF fixtures use WinAnsi. Multibyte text is in several other formats.
        font = "Bold" if bold else "Body"
        for index, line in enumerate(lines.splitlines()):
            value = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            baseline = PAGE_HEIGHT - y - index * leading
            self.commands.append(f"BT /{font} {size} Tf 1 0 0 1 {x} {baseline} Tm ({value}) Tj ET")

    def line(self, x1, y1, x2, y2, *, width=1):
        self.commands.append(f"q {width} w {x1} {PAGE_HEIGHT - y1} m {x2} {PAGE_HEIGHT - y2} l S Q")

    def image(self, image, x, y, width, height):
        self.images.append(image)
        self.commands.append(f"q {width} 0 0 {height} {x} {PAGE_HEIGHT - y - height} cm /Im{len(self.images)} Do Q")


def _pdf(*pages):
    """Write the small PDF subset this corpus needs, with stable objects and no timestamps."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]

    def add(obj):
        objects.append(obj)
        return len(objects)

    page_refs = []
    for page in pages:
        resources = b"/Font << /Body 3 0 R /Bold 4 0 R >>"
        images = []
        for index, image in enumerate(page.images, 1):
            image = image.convert("L")
            header = (b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray "
                      b"/BitsPerComponent 8 /Filter /FlateDecode" % image.size)
            images.append(b"/Im%d %d 0 R" % (index, add(_stream(header, zlib.compress(image.tobytes())))))
        if images:
            resources += b" /XObject << " + b" ".join(images) + b" >>"
        stream = add(_stream(b"", "\n".join(page.commands).encode("cp1252")))
        page_ref = add(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R "
                       b"/Resources << %s >> >>" % (PAGE_WIDTH, PAGE_HEIGHT, stream, resources))
        page_refs.append(b"%d 0 R" % page_ref)
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(pages), b" ".join(page_refs))
    result = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(b"%d 0 obj\n%s\nendobj\n" % (index, obj))
    xref = len(result)
    result.extend(b"xref\n0 %d\n0000000000 65535 f \n" % len(offsets))
    for offset in offsets[1:]:
        result.extend(b"%010d 00000 n \n" % offset)
    result.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets), xref))
    return bytes(result)


def _png(image):
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def _font(size):
    # Pillow's bundled typeface keeps raster sources independent of the host's installed fonts.
    return ImageFont.load_default(size=size)


def _raster_figure():
    image = Image.new("L", (630, 270), 240)
    pen = ImageDraw.Draw(image)
    pen.line(((40, 221), (585, 221)), fill=35, width=5)
    for x, top in ((100, 95), (265, 62), (430, 136)):
        pen.rectangle((x, top, x + 86, 217), fill=80)
    return image


def _raster_notice(value):
    image = Image.new("L", (1560, 600), 249)
    pen = ImageDraw.Draw(image)
    pen.rectangle((25, 25, 1535, 575), outline=30, width=6)
    pen.text((115, 90), "MOUNTED CALIBRATION SLIP", font=_font(64), fill=20)
    pen.text((115, 260), f"Calibration value: {value} volts", font=_font(75), fill=20)
    pen.text((115, 435), "Read before resetting the switch.", font=_font(58), fill=20)
    return image


def _raster_scan(title, rows):
    """Author a scan as pixels from the outset, so it has no underlying native glyph objects."""
    image = Image.new("L", (PAGE_WIDTH * 3, PAGE_HEIGHT * 3), 252)
    pen = ImageDraw.Draw(image)
    pen.text((135, 155), title, font=_font(88), fill=0)
    pen.text((135, 325), "Recorded after the final lantern check.", font=_font(62), fill=0)
    x = (135, 675, 1155, 1680)
    top, row_height = 585, 190
    bottom = top + row_height * len(rows)
    for line in range(len(rows) + 1):
        y = top + row_height * line
        pen.line((x[0], y, x[-1], y), fill=30, width=5)
    for point in x:
        pen.line((point, top, point, bottom), fill=30, width=5)
    for index, row in enumerate(rows):
        for column, value in enumerate(row):
            pen.text((x[column] + 45, top + row_height * index + 58), value, font=_font(61), fill=0)
    pen.text((135, bottom + 220), "End of the signed lantern sheet.", font=_font(62), fill=0)
    page = _Page()
    page.image(image, 0, 0, PAGE_WIDTH, PAGE_HEIGHT)
    return page


def _stress_pdf():
    page = _Page()
    title = "Larkfin Observatory: winter instrument survey"
    left1 = "West gallery holds the spare lamps."
    left2 = "West gallery closes at dusk."
    right1 = "East gallery holds the trial lenses."
    right2 = "East gallery stays open until dark."
    raster_caption = "Figure 1. West gallery lamp inventory."
    vector_caption = "Figure 2. Central channel flow."
    three_heading = "Three-channel inspection"
    table_caption = "Table 1. Paired gauge readings across the galleries."
    table = [["Gallery", "Morning", None, "Evening", None],
             [None, "Intake", "Return", "Intake", "Return"],
             ["West", "3148", "3184", "4138", "4183"],
             ["East", "3418", "3841", "4318", "4831"]]

    page.text(45, 68, title, 25, bold=True)
    page.text(45, 100, "Field observations from the fictional Larkfin Observatory.", 13)
    # Interleave paint order across columns. Geometric reading order is down each column.
    page.text(45, 140, "West gallery", 16, bold=True)
    page.text(327, 140, "East gallery", 16, bold=True)
    page.text(45, 163, left1 + "\nThe lamps were counted after sunrise.")
    page.text(327, 163, right1 + "\nThe lenses are arranged by diameter.")
    page.image(_raster_figure(), 48, 194, 210, 90)
    page.text(50, 300, raster_caption, 10)
    page.text(327, 226, right2 + "\nThe evening check takes place here.")
    page.text(45, 326, left2)
    page.text(45, 361, table_caption, 14, bold=True)
    x = (45, 155, 260, 365, 470, 567)
    y = (375, 404, 433, 462, 491)
    for line in y:
        page.line(x[1] if line == y[1] else x[0], line, x[-1], line)
    for index, line in enumerate(x):
        page.line(line, y[1] if index in {2, 4} else y[0], line, y[-1])
    for index, row in enumerate(table):
        for column, value in enumerate(row):
            if value is not None:
                page.text(x[column] + 12, y[index] + 19, value, bold=index < 2)

    page.text(45, 539, three_heading, 20, bold=True)
    channel_headings = ["Left channel", "Central channel", "Right channel"]
    channel_starts = ["The left channel is shaded.", "The central gate is open.", "The right channel is gravel."]
    channel_ends = ["Left marker stays blue.", "Central marker is bronze.", "Right marker stays amber."]
    for x0, heading, start in zip((45, 222, 399), channel_headings, channel_starts):
        page.text(x0, 572, heading, 14, bold=True)
        page.text(x0, 595, start)
    page.line(228, 653, 368, 653, width=2)
    page.line(245, 666, 340, 621, width=3)
    page.line(340, 621, 326, 622, width=3)
    page.line(340, 621, 333, 634, width=3)
    page.text(223, 685, vector_caption, 10)
    for x0, y0, end in zip((45, 222, 399), (625, 710, 625), channel_ends):
        page.text(x0, y0, end)

    mixed = _Page()
    mixed_heading = "Calibration annex"
    mixed_before = "The paper slip below records the calibration before reset."
    mixed_after = "Use the following borderless schedule for the next visit."
    calibration = "67249"
    mixed.text(45, 62, mixed_heading, 23, bold=True)
    mixed.text(45, 96, mixed_before, 13)
    raster_region = _region(2, 46, 117, 566, 317)
    mixed.image(_raster_notice(calibration), 46, 117, 520, 200)
    mixed.text(45, 347, mixed_after, 13)
    borderless = [["Bay", "Morning", "Evening"], ["Copper", "107", "170"],
                  ["Cobalt", "175", "157"], ["Silver", "701", "710"]]
    borderless_caption = "Table 2. Battery schedule by bay."
    mixed.text(45, 393, borderless_caption, 14, bold=True)
    for index, row in enumerate(borderless):
        for x0, value in zip((67, 239, 421), row):
            mixed.text(x0, 429 + index * 28, value, 13, bold=index == 0)
    mixed.text(45, 570, "Return the batteries to the marked cabinet.", 13)

    scan_title = "Signed lantern sheet"
    scanned = [["Station", "Intake", "Return"], ["West", "82461", "82641"],
               ["East", "84216", "84612"], ["South", "86241", "86421"]]
    scan = _raster_scan(scan_title, scanned)
    scan_region = _region(3, 45, 195, 560, 449)
    probes = [
        _probe("two-columns", "ordered", texts=[title, "West gallery", left1, raster_caption, left2,
               "East gallery", right1, right2, table_caption], source=_region(1, 45, 39, 602, 364)),
        _probe("three-columns", "ordered", texts=[three_heading, channel_headings[0], channel_starts[0], channel_ends[0],
               channel_headings[1], channel_starts[1], vector_caption, channel_ends[1],
               channel_headings[2], channel_starts[2], channel_ends[2]], source=_region(1, 45, 515, 567, 715)),
        _probe("stress-title", "section", headings=[title], starts_with=title, source=_region(1, 45, 39, 602, 75)),
        _probe("raster-figure", "asset", after=left1, before=left2, caption=raster_caption,
               asset_type="raster", source=_region(1, 48, 194, 258, 284)),
        _probe("vector-figure", "asset", after=channel_starts[1], before=channel_ends[1], caption=vector_caption,
               asset_type="vector", source=_region(1, 228, 620, 368, 666)),
        _probe("merged-gauges", "table", rows=table, caption=table_caption, protected=True,
               source=_region(1, 45, 375, 567, 491),
               spans=[_span(0, 0, rowspan=2), _span(0, 1, colspan=2), _span(0, 3, colspan=2)], answers=[
                   _answer("What is East's Evening Return reading?", "4831", 3, 4, "East", "Return", header_path=["Evening", "Return"]),
                   _answer("What is West's Morning Return reading?", "3184", 2, 2, "West", "Return", header_path=["Morning", "Return"]),
               ]),
        _probe("mixed-annex", "ordered", texts=[mixed_heading, mixed_before, mixed_after, borderless_caption, scan_title],
               source={"pages": [2, 3]}),
        _probe("mixed-pixels", "ocr", text=calibration, pixel_only=True, source=raster_region),
        _probe("mixed-voltage-question", "question", question="What calibration value is on the mounted slip?",
               answer=calibration, source=raster_region),
        _probe("borderless-batteries", "table", rows=borderless, caption=borderless_caption,
               spans=[], protected=True, source=_region(2, 65, 411, 470, 519), answers=[
                   _answer("What is Cobalt's Evening value?", "157", 2, 2, "Cobalt", "Evening"),
               ]),
        _probe("full-scan", "asset", after="Return the batteries to the marked cabinet.", before="End of the signed lantern sheet.",
               asset_type="scan", source=_region(3, 0, 0, PAGE_WIDTH, PAGE_HEIGHT)),
        _probe("scan-west-intake-ocr", "ocr", text="82461", pixel_only=True, source=_region(3, 225, 258, 385, 322)),
        _probe("scan-east-return-ocr", "ocr", text="84612", pixel_only=True, source=_region(3, 385, 322, 560, 385)),
        _probe("scan-lanterns", "table", rows=scanned, spans=[], protected=True, source=scan_region, answers=[
            _answer("What is West's scanned Intake value?", "82461", 1, 1, "West", "Intake"),
            _answer("What is East's scanned Return value?", "84612", 2, 2, "East", "Return"),
        ]),
    ]
    return _pdf(page, mixed, scan), probes


def _digital_control():
    page = _Page()
    title = "Single-column survey control"
    text = "The trial lens is stored in cabinet 2695."
    page.text(56, 83, title, 25, bold=True)
    page.text(56, 132, text + "\nThe inspector reads this single column from top to bottom.", 13)
    page.text(56, 188, "End of the written control.", 13)
    return _pdf(page), [
        _probe("control-title", "section", headings=[title], starts_with=title, source=_region(1, 56, 57, 550, 90)),
        _probe("control-reading-order", "ordered", texts=[title, text, "End of the written control."],
               source=_region(1, 56, 57, 550, 191)),
        _probe("cabinet-question", "question", question="Which cabinet stores the trial lens?", answer="2695",
               source=_region(1, 56, 116, 550, 141)),
    ]


def _scan_control():
    title = "Separate scanned control"
    rows = [["Station", "Intake", "Return"], ["North", "59642", "59462"], ["South", "52964", "52694"]]
    return _pdf(_raster_scan(title, rows)), [
        _probe("control-scan-asset", "asset", asset_type="scan", source=_region(1, 0, 0, PAGE_WIDTH, PAGE_HEIGHT)),
        _probe("control-scan-title", "ocr", text=title, pixel_only=True, source=_region(1, 45, 50, 550, 91)),
        _probe("control-scan-value", "ocr", text="59642", pixel_only=True, source=_region(1, 225, 258, 385, 322)),
        _probe("control-scan-table", "table", rows=rows, spans=[], protected=True,
               source=_region(1, 45, 195, 560, 385), answers=[
                   _answer("What is the scanned control Intake value for North?", "59642", 1, 1, "North", "Intake"),
                   _answer("What is the scanned control Return value for South?", "52694", 2, 2, "South", "Return"),
               ]),
    ]


def _office_stable(raw):
    """Fix the ZIP timestamps and the modified time replaced by the Office writers on save."""
    with ZipFile(BytesIO(raw)) as archive:
        parts = []
        for name in archive.namelist():
            payload = archive.read(name)
            if name == "docProps/core.xml":
                payload = re.sub(rb"(<dcterms:modified\b[^>]*>)[^<]*", rb"\g<1>2026-01-01T00:00:00Z", payload)
            parts.append((name, payload))
    return docx.zip_bytes(parts)


def _word():
    title = "Маяк — maintenance briefing"
    before = "The spare rotor is shown in the drawing below."
    after = "Store the spare rotor in locker WREN after inspection."
    drawing = Image.new("L", (480, 480), 248)
    pen = ImageDraw.Draw(drawing)
    pen.ellipse((48, 48, 432, 432), fill=170, outline=28, width=9)
    for box in ((105, 105, 174, 174), (306, 105, 375, 174), (105, 306, 174, 375), (306, 306, 375, 375)):
        pen.ellipse(box, fill=248, outline=28, width=6)
    pen.ellipse((175, 175, 305, 305), fill=248, outline=28, width=9)
    image = _png(drawing)
    part = "word/media/rotor.png"
    body = (docx.p(title, "Heading1") + docx.p(before)
            + docx.drawing(docx.blip(embed="rIdRotor"), "Spare rotor diagram", 1)
            + docx.p(after))
    raw = docx.package(body, parts={"word/styles.xml": docx.STYLES, part: image}, doc_rels=[
        ("rIdStyles", docx.REL + "styles", "styles.xml", False),
        ("rIdRotor", docx.REL + "image", "media/rotor.png", False),
    ], overrides=[("/word/styles.xml", docx.CT_PREFIX + "styles+xml")])
    return raw, [
        _probe("maintenance-heading", "section", headings=[title], starts_with=title,
               source={"part": "word/document.xml", "paragraph": 1}),
        _probe("rotor-order", "ordered", texts=[title, before, after], source={"part": "word/document.xml"}),
        _probe("inline-rotor", "asset", asset_type="inline", after=before, before=after, image_sha256=sha256(image).hexdigest(),
               source={"part": "word/document.xml", "paragraph": 3, "image_part": part}),
        _probe("rotor-locker", "question", question="Which locker stores the spare rotor?", answer="WREN",
               source={"part": "word/document.xml", "paragraph": 4}),
    ]


def _slides():
    from pptx import Presentation

    slides = [
        ("Lantern assembly", "Keep the brass cover with the first kit.", "Set the unseen latch to notch LARK-27."),
        ("Lantern test", "Test the second kit on the sheltered bench.", "Record the second trial under code FINCH-82."),
    ]
    deck = Presentation()
    deck.core_properties.created = deck.core_properties.modified = FIXED_TIME
    for title, body, note in slides:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
        slide.notes_slide.notes_text_frame.text = note
    output = BytesIO()
    deck.save(output)
    first, second = slides
    return _office_stable(output.getvalue()), [
        _probe("slide-note-order", "ordered", texts=[*first, *second], source={"slides": [1, 2]}),
        _probe("first-note-once", "literal", text=first[2], occurrences=1, after=first[1], before=second[0],
               source={"slide": 1, "part": "ppt/notesSlides/notesSlide1.xml"}),
        _probe("second-note-once", "literal", text=second[2], occurrences=1, after=second[1],
               source={"slide": 2, "part": "ppt/notesSlides/notesSlide2.xml"}),
        _probe("second-notes-question", "question", question="What code does the second slide's speaker note require?",
               answer="FINCH-82", source={"slide": 2, "part": "ppt/notesSlides/notesSlide2.xml"}),
    ]


def _workbook():
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as WorksheetImage
    from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor

    rows = [["Material", "North", "South"], ["Quartz", "621", "612"], ["Flint", "716", "761"]]
    other_rows = [["Code", "Location"], ["Inventory hold", "Amber cabinet"]]
    first_name, second_name = "Партия — Intake", "Dispatch log"
    book = Workbook()
    book.properties.created = book.properties.modified = FIXED_TIME
    first = book.active
    first.title = first_name
    for row in rows:
        first.append(row)
    second = book.create_sheet(second_name)
    for row in other_rows:
        second.append(row)
    image = _png(_raster_figure())
    figure = WorksheetImage(BytesIO(image))
    figure.anchor = TwoCellAnchor(_from=AnchorMarker(col=1, row=4), to=AnchorMarker(col=3, row=9))
    first.add_image(figure)
    output = BytesIO()
    book.save(output)
    return _office_stable(output.getvalue()), [
        _probe("sheet-order", "ordered", texts=[first_name, "Quartz", second_name, "Amber cabinet"],
               source={"sheets": [1, 2]}),
        _probe("intake-table", "table", rows=rows, spans=[], protected=True,
               source={"sheet": 1, "sheet_name": first_name, "range": "A1:C3"}, answers=[
                   _answer("What is Flint's South value on the Intake sheet?", "761", 2, 2, "Flint", "South", cell="C3"),
               ]),
        _probe("anchored-image", "asset", asset_type="two-cell-anchor", after="761", before=second_name,
               image_sha256=sha256(image).hexdigest(), source={"sheet": 1, "sheet_name": first_name,
               "from_cell": "B5", "to_cell": "D10", "part": "xl/drawings/drawing1.xml",
               "image_part": "xl/media/image1.png"}),
        _probe("dispatch-table", "table", rows=other_rows, spans=[], protected=True,
               source={"sheet": 2, "sheet_name": second_name, "range": "A1:B2"}, answers=[
                   _answer("Where is the Inventory hold on the Dispatch sheet?", "Amber cabinet", 1, 1,
                           "Inventory hold", "Location", cell="B2"),
               ]),
    ]


def _html():
    title = "Регламент — Lantern archive"
    inventory = "Inventory ledger"
    caption = "Table 1. Lantern archive routing register."
    special = "Valve <OPEN> & tag > limit\nSecond line: café № 7"
    # Raw inner text as authored inside <pre>. The empty line is part of the protected code block.
    code = 'if sample < 4:\n    label = "``` & café"\n\n    print("````")\n    return label'
    code_html = f'<pre id="rule-code"><code>{escape(code)}</code></pre>'
    figure = _png(_raster_figure())
    figure_src = base64.b64encode(figure).decode("ascii")
    figure_caption = "Figure A. Painted test lanes at the lantern archive."
    before_figure = "The archive guide starts with the painted test lanes."
    after_figure = "The archive custodian reads the routing register after the illustration."
    before_table = "Start with the routing register and keep the handling directions in their own cells."
    after_table = "The register ends before the validation checkpoints."
    last_heading = "Checkpoint"
    heading_collision = "Checkpoint (2)"
    first_checkpoint = "The original latch stays closed at dusk."
    collision_checkpoint = "The numbered label belongs to the separate access test."
    second_checkpoint = "The replacement latch opens only at dawn."
    hidden = "HIDDEN-LANTERN-FIXTURE"
    rows = [["Lantern", "Routing", None], ["Sample 000", special, None]]
    colors = ("blue", "amber", "green", "violet", "silver", "copper", "white", "black")
    places = ("map cabinet", "east bench", "glass shelf", "return desk", "tag rack", "west gallery")
    for index in range(1, 79):
        color, place = colors[index % len(colors)], places[index % len(places)]
        instruction = (f"Keep the {color} lantern in its cloth sleeve. Record the routing number {40000 + index * 17} "
                       f"in the night ledger before setting the inspected lantern on the {place}.")
        rows.append([f"Sample {index:03}", instruction, f"{place.capitalize()} position {index + 10}"])
    table_rows = []
    for index, row in enumerate(rows[1:]):
        cells = []
        for column, value in enumerate(row):
            if value is not None:
                merged = ' colspan="2"' if index == 0 and column == 1 else ""
                cell_text = "<br>".join(escape(line) for line in value.split("\n"))
                cells.append(f"<td{merged}>{cell_text}</td>")
        table_rows.append("<tr>" + "".join(cells) + "</tr>")
    table_html = (f'<table id="routing"><caption>{caption}</caption><thead><tr><th>Lantern</th>'
                  '<th colspan="2">Routing</th></tr></thead><tbody>\n' + "\n".join(table_rows) + "\n</tbody></table>")
    raw = (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>Lantern archive</title></head><body>\n'
        f'<h1 id="archive">{title}</h1>\n<p>{before_figure}</p>\n'
        f'<figure id="lanes"><img alt="Painted test lanes" src="data:image/png;base64,{figure_src}">'
        f'<figcaption>{figure_caption}</figcaption></figure>\n<p>{after_figure}</p>\n'
        f'<h2 id="inventory">{inventory}</h2>\n<p>{before_table}</p>\n{table_html}\n<p>{after_table}</p>\n'
        f'<h2 id="first-check">{last_heading}</h2>\n<p>{first_checkpoint}</p>\n'
        f'<h2 id="numbered-check">{heading_collision}</h2>\n<p>{collision_checkpoint}</p>\n'
        f'<h2 id="second-check">{last_heading}</h2>\n<p>{second_checkpoint}</p>\n'
        '<ul><li>Sort the brass parts<ul><li>Keep short pins with short springs.</li>'
        '<li>Keep long pins with long springs.</li></ul></li><li>Lock the shelf.</li></ul>\n'
        f'{code_html}\n<p hidden>{hidden}</p>\n</body></html>\n'
    ).encode("utf-8")
    table_source = {"element": "#routing", "bytes": _source_interval(raw, table_html)}
    special_answer = _answer("What handling text is in the merged cell for Sample 000?", special,
                             1, 1, "Sample 000", "Routing")
    return raw, [
        _probe("archive-title", "section", headings=[title], starts_with=title, source={"element": "#archive"}),
        _probe("archive-lanes", "asset", asset_type="embedded", after=before_figure, before=after_figure,
               caption=figure_caption, image_sha256=sha256(figure).hexdigest(), source={"element": "#lanes"}),
        _probe("routing-title", "section", headings=[title, inventory], starts_with=inventory, source={"element": "#inventory"}),
        _probe("routing-register", "table", rows=rows, spans=[_span(0, 1, colspan=2), _span(1, 1, colspan=2)],
               caption=caption, protected=True,
               after=before_table, before=after_table, source=table_source, answers=[
                   special_answer,
                   _answer("What destination is recorded for Sample 078?", rows[-1][2], len(rows) - 1, 2,
                           "Sample 078", "Routing"),
               ]),
        _probe("routing-window-edge", "window_edge", protected=True, table_probe="routing-register", source=table_source,
               after=before_table, before=after_table, minimum_visible_characters=sum(len(value or "") for row in rows for value in row),
               runner_window_max_characters=10000, window_edges=["start", "end"]),
        _probe("checkpoint-order", "ordered", texts=[first_checkpoint, heading_collision, collision_checkpoint, second_checkpoint],
               source={"elements": ["#first-check", "#numbered-check", "#second-check"]}),
        _probe("first-checkpoint", "section", headings=[title, last_heading], starts_with=last_heading, occurrence=1,
               source={"element": "#first-check"}),
        _probe("numbered-checkpoint", "section", headings=[title, heading_collision], starts_with=heading_collision,
               source={"element": "#numbered-check"}),
        _probe("second-checkpoint", "section", headings=[title, last_heading], starts_with=last_heading, occurrence=2,
               source={"element": "#second-check"}),
        _probe("nested-list", "list", protected=True, source={"element": "ul"}, items=[
            {"text": "Sort the brass parts", "depth": 0}, {"text": "Keep short pins with short springs.", "depth": 1},
            {"text": "Keep long pins with long springs.", "depth": 1}, {"text": "Lock the shelf.", "depth": 0},
        ]),
        _probe("code-fence-payload", "code", text=code, protected=True,
               source={"element": "#rule-code", "bytes": _source_interval(raw, code_html)}),
        _probe("hidden-html", "absent", text=hidden, source={"element": "p[hidden]"}),
    ]


def _html_resources():
    title = "Сигнальные фонари"
    first = "The blue frame hangs above the west cabinet."
    second = "The green frame hangs above the east cabinet."
    end = "The cabinet holds the final checklist."
    west = "Figure 1. Follow the west lane."
    east = "Figure 2. Follow the east lane."
    alt = "West frame thumbnail"
    hidden = "HIDDEN-FIGURE-CAPTION"
    image = _png(_raster_figure())
    src = quote_from_bytes(image, safe="")
    raw = (
        f'<!doctype html><html><head><meta charset="utf-8"></head><body><h1>{title}</h1>'
        f'<p>{first}</p><figure id="west"><img src="data:image/png,{src}" alt="{alt}">'
        f'<figcaption><span class="checkbox-label">{west}</span></figcaption></figure>'
        f'<p>{second}</p><figure id="east"><img src="data:image/png,{src}">'
        f'<figcaption>{east}</figcaption></figure><p>{end}</p>'
        f'<figure aria-hidden="true"><img src="data:image/png,{src}"><figcaption>{hidden}</figcaption></figure>'
        '<img src="https://example.invalid/never-fetch.png"><img src="never-open.png">'
        '</body></html>'
    ).encode()
    return raw, [
        _probe("west-frame", "asset", asset_type="embedded", after=first, before=second,
               caption=west, image_sha256=sha256(image).hexdigest(), source={"element": "#west"}),
        _probe("east-frame", "asset", asset_type="embedded", after=second, before=end,
               caption=east, image_sha256=sha256(image).hexdigest(), source={"element": "#east"}),
        _probe("reading-order", "ordered", texts=[title, first, west, second, east, end], source={}),
        _probe("hidden-caption", "absent", text=hidden, source={}),
        _probe("caption-uses-visible-text", "absent", text=alt, source={}),
        _probe("remote-reference", "absent", text="never-fetch.png", source={}),
        _probe("relative-reference", "absent", text="never-open.png", source={}),
    ]


def _transcript():
    first = "[00:00:12] Äsa: The east rack holds 48 spare shutters."
    second = "[00:00:21] Noor: I will count the west rack at 07:15 on Tuesday."
    third = "[00:00:35] Äsa: Leave the brass shutters in their sleeves."
    raw = f"Larkfin maintenance call — transcript\n\n{first}\n\n{second}\n\n{third}\n".encode("utf-8")
    return raw, [
        _probe("transcript-turns", "ordered", texts=[first, second, third], source={"lines": [3, 5, 7]}),
        _probe("transcript-count", "question", question="How many spare shutters are on the east rack?", answer="48",
               source={"line": 3, "bytes": _source_interval(raw, first)}),
        _probe("transcript-time", "question", question="At what time did Noor say they would count the west rack?", answer="07:15",
               source={"line": 5, "bytes": _source_interval(raw, second)}),
    ]


def _correspondence():
    front = '---\nthread: "Inspection — échange"\nauthor_note: "Élodie’s handwritten subject"\n---\n'
    request = "Élodie asks to move the lens review from 09:45 to 10:20."
    reply = "I confirm 10:20 in the Blue Room. The 09:45 slot is released."
    raw = (f"{front}\n# Inspection thread\n\nFrom: Élodie <elodie@example.invalid>\n"
           f"Date: 5 March 2026\n\n{request}\n\nFrom: Noor <noor@example.invalid>\n"
           f"Date: 6 March 2026\n\n{reply}\n").encode("utf-8")
    return raw, [
        _probe("thread-front-matter", "front_matter", text=front, protected=True, source={"bytes": _source_interval(raw, front)}),
        _probe("request-and-reply", "ordered", texts=[request, reply], source={"lines": [11, 16]}),
        _probe("thread-confirmed-time", "question", question="What time did Noor confirm for the review?", answer="10:20",
               source={"line": 16, "bytes": _source_interval(raw, reply)}),
    ]


def make_corpus(destination: Path) -> dict:
    """Write the source files and manifest to the given directory, and return that manifest."""
    destination.mkdir(parents=True, exist_ok=True)
    recipes = [
        ("pdf-stress", "winter-survey.pdf", "pdf", _stress_pdf),
        ("pdf-digital", "survey-control.pdf", "pdf", _digital_control),
        ("pdf-scan", "scan-control.pdf", "pdf", _scan_control),
        ("docx-image", "maintenance.docx", "docx", _word),
        ("pptx-notes", "lantern-deck.pptx", "pptx", _slides),
        ("xlsx-image", "intake-dispatch.xlsx", "xlsx", _workbook),
        ("saved-html", "lantern-archive.html", "html", _html),
        ("html-resources", "lantern-frames.html", "html", _html_resources),
        ("speech-transcript", "maintenance-transcript.txt", "transcript", _transcript),
        ("correspondence", "inspection-thread.md", "correspondence", _correspondence),
    ]
    fixtures = []
    for identifier, filename, kind, recipe in recipes:
        raw, probes = recipe()
        (destination / filename).write_bytes(raw)
        fixtures.append({"id": identifier, "filename": filename, "kind": kind,
                         "sha256": sha256(raw).hexdigest(), "probes": probes})
    manifest = {"schema_version": 1, "fixtures": fixtures}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="output directory for the fictional files and manifest")
    args = parser.parse_args()
    make_corpus(args.destination)


if __name__ == "__main__":
    main()
