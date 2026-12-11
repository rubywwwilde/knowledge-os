"""Invented office files for SPEC-081 amendment 10 (part 10): built by the tests, never stored.

Nothing here names a person, a path or a real document. Every picture is a plain coloured raster.
"""

import io
import zipfile

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
IMAGE_REL = R_NS + "/image"


def png(seed, size=(360, 240)):
    """A plain raster whose pixels differ by `seed`, so that every picture has its own digest."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, ((seed * 37) % 256, (seed * 91) % 256, (seed * 53) % 256))
    ImageDraw.Draw(image).rectangle([40, 40, 140 + seed % 40, 120 + seed % 30], fill=(255 - seed % 200, 30, 200))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _inline(number, rid):
    return (
        f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="952500" cy="635000"/>'
        f'<wp:docPr id="{number}" name="Picture {number}"/><a:graphic xmlns:a="{A_NS}">'
        f'<a:graphicData uri="{PIC_NS}"><pic:pic xmlns:pic="{PIC_NS}"><pic:nvPicPr><pic:cNvPr id="{number}" '
        f'name="p{number}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{rid}"/><a:stretch>'
        f'<a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="952500" '
        f'cy="635000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        f"</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
    )


def docx(paragraphs, *, table=None, pictures=(), emf=()):
    """A Word file: paragraphs, then an optional table (rows of cell texts), then pictures one to a paragraph.

    `pictures` are PNG bytes; `emf` are byte strings stored as `.emf` parts."""
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    if table:
        rows = "".join(
            "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{cell}</w:t></w:r></w:p></w:tc>" for cell in row) + "</w:tr>"
            for row in table
        )
        body += f"<w:tbl><w:tblPr/><w:tblGrid>{''.join('<w:gridCol w:w=\"2400\"/>' for _ in table[0])}</w:tblGrid>{rows}</w:tbl>"
        body += "<w:p><w:r><w:t>After the table.</w:t></w:r></w:p>"
    rels, media = [], {}
    for number, data in enumerate(pictures, 1):
        name = f"image{number}.png"
        media["word/media/" + name] = data
        rels.append(f'<Relationship Id="rId{number}" Type="{IMAGE_REL}" Target="media/{name}"/>')
        body += f"<w:p>{_inline(number, f'rId{number}')}</w:p>"
    for offset, data in enumerate(emf, len(pictures) + 1):
        name = f"image{offset}.emf"
        media["word/media/" + name] = data
        rels.append(f'<Relationship Id="rId{offset}" Type="{IMAGE_REL}" Target="media/{name}"/>')
        body += f"<w:p>{_inline(offset, f'rId{offset}')}</w:p>"
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}" '
        f'xmlns:wp="{WP_NS}"><w:body>{body}<w:sectPr/></w:body></w:document>'
    )
    types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/'
        'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="png" '
        'ContentType="image/png"/><Default Extension="emf" ContentType="image/x-emf"/><Override '
        'PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.'
        'document.main+xml"/></Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.'
        f'org/package/2006/relationships"><Relationship Id="rId1" Type="{R_NS}/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    document_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.'
        f'org/package/2006/relationships">{"".join(rels)}</Relationships>'
    )
    return _zip(
        {"[Content_Types].xml": types, "_rels/.rels": root_rels, "word/document.xml": document}
        | ({"word/_rels/document.xml.rels": document_rels} if rels else {})
        | media
    )


def _zip(members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return out.getvalue()


def retype_media(data, names, new, content_type):
    """Rename the media parts `names` to the extension `new` and declare its type: an invented unsupported picture."""
    source = zipfile.ZipFile(io.BytesIO(data))
    renamed = {n: n.rsplit(".", 1)[0] + "." + new for n in names}
    members = {}
    for info in source.infolist():
        raw = source.read(info.filename)
        name = renamed.get(info.filename, info.filename)
        if name.endswith(".rels"):
            text = raw.decode()
            for old, fresh in renamed.items():
                text = text.replace(old.rsplit("/", 1)[1], fresh.rsplit("/", 1)[1])
            raw = text.encode()
        elif name == "[Content_Types].xml":
            text = raw.decode()
            if f'Extension="{new}"' not in text:
                text = text.replace("</Types>", f'<Default Extension="{new}" ContentType="{content_type}"/></Types>')
            raw = text.encode()
        members[name] = raw
    return _zip(members)


def pptx(*, group=False, connector=False, pictures=(), text="Quarterly harbour plan"):
    """A deck built by python-pptx: a title slide with text, optional group shape, connector and pictures."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.util import Inches

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = text
    box = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(1))
    box.text_frame.text = "Lanterns are lit at dusk."
    if group:
        grouped = slide.shapes.add_group_shape()
        part = grouped.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1), Inches(3), Inches(2), Inches(1))
        part.text_frame.text = "Grouped note"
    if connector:
        slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(1), Inches(5), Inches(4), Inches(5))
    for number, data in enumerate(pictures):
        slide.shapes.add_picture(io.BytesIO(data), Inches(0.3 + number * 3.1), Inches(4), Inches(3), Inches(2))
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def xlsx(*, chart=False, chart_sheet=False, rows=((("Item", "Count"), ("Apples", 3), ("Pears", 5))), pictures=()):
    """A workbook built by openpyxl: one sheet of values, optional worksheet chart, chart sheet and pictures."""
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.drawing.image import Image

    book = Workbook()
    sheet = book.active
    sheet.title = "Stock"
    for row in rows:
        sheet.append(list(row))
    if chart:
        bar = BarChart()
        bar.add_data(Reference(sheet, min_col=2, min_row=1, max_row=len(rows)), titles_from_data=True)
        sheet.add_chart(bar, "E2")
    if chart_sheet:
        page = book.create_chartsheet("Chart page")
        bar = BarChart()
        bar.add_data(Reference(sheet, min_col=2, min_row=1, max_row=len(rows)), titles_from_data=True)
        page.add_chart(bar)
    for number, data in enumerate(pictures):
        image = Image(io.BytesIO(data))
        sheet.add_image(image, f"A{10 + number * 4}")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
