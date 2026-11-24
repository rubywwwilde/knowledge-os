"""Write invented DOCX fixtures, with the standard library only, and their hand-written expectations.

Usage: docx_fixtures.py NEW_DIR [--listener URL] [--sentinel PATH]

Every document is fictional. Beside each fixture the generator writes what SPEC-015 says its
conversion gives, written by hand here and never produced by the converter:
`structure.expected.md` (the body), `structure.expected.json` (census and properties), and
`expectations.json` (the refusal and hostile fixtures with their reasons).
"""

import argparse
import json
import random
import struct
import sys
import zipfile
import zlib
from pathlib import Path

import language_fixtures

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "v": "urn:schemas-microsoft-com:vml",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "asvg": "http://schemas.microsoft.com/office/drawing/2016/SVG/main",
}
NSDECL = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT_PREFIX = "application/vnd.openxmlformats-officedocument.wordprocessingml."
MAIN_CT = CT_PREFIX + "document.main+xml"
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
DEFAULT_LISTENER = "http://127.0.0.1:9"


# -- pictures, all invented ------------------------------------------------------------------------

def png(width, height, rows):
    """A greyscale PNG from `rows`, a list of bytes objects of `width` pixels."""
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


CHART_NUMBER = "4172"


def _font(size):
    from PIL import ImageFont
    return ImageFont.load_default(size=size)


def _encode(image, fmt):
    import io
    buffer = io.BytesIO()
    image.save(buffer, fmt)
    return buffer.getvalue()


def bar_chart_png(number=CHART_NUMBER):
    """A bar chart whose bar is labelled with `number`, which exists only in its pixels."""
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (640, 400), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((90, 120, 250, 350), fill=(40, 90, 200))
    draw.rectangle((330, 220, 490, 350), fill=(200, 120, 40))
    draw.line((60, 350, 580, 350), fill=(0, 0, 0), width=4)
    draw.text((60, 20), f"Harvest {number} kg", font=_font(64), fill=(0, 0, 0))
    return _encode(image, "PNG")


def photo_jpeg():
    """An invented scene with two painted lines that would open an HTML comment and a heading, as a JPEG."""
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (800, 520), (150, 200, 245))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 400, 800, 520), fill=(70, 150, 60))
    draw.rectangle((280, 250, 520, 410), fill=(235, 220, 190))
    draw.polygon([(250, 250), (400, 140), (550, 250)], fill=(190, 30, 30))
    draw.text((40, 10), "<!-- x", font=_font(64), fill=(20, 20, 20))
    draw.text((40, 80), "# h", font=_font(64), fill=(20, 20, 20))
    return _encode(image, "JPEG")


def diagram_png():
    """The PNG fallback Word stores beside an SVG."""
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (640, 240), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((30, 80, 230, 170), outline=(0, 0, 0), width=5)
    draw.rectangle((410, 80, 610, 170), outline=(0, 0, 0), width=5)
    draw.text((60, 100), "Intake", font=_font(44), fill=(0, 0, 0))
    draw.text((430, 100), "Archive", font=_font(44), fill=(0, 0, 0))
    draw.line((240, 125, 400, 125), fill=(0, 0, 0), width=6)
    return _encode(image, "PNG")


def flat_png(size, shade=0x80):
    return png(size, size, [bytes([shade]) * size for _ in range(size)])


EMF_STUB = b"\x01\x00\x00\x00" + b"\x00" * 84
SVG_WITH_DTD = (b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]>'
                b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><text>&a;</text></svg>')


# -- package building ------------------------------------------------------------------------------

def zip_bytes(entries, compression=zipfile.ZIP_DEFLATED):
    """A deterministic ZIP: entries is a list of (name, bytes[, compression])."""
    import io
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for entry in entries:
            name, data = entry[0], entry[1]
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = entry[2] if len(entry) > 2 else compression
            archive.writestr(info, data)
    return out.getvalue()


def rels_xml(items):
    from xml.sax.saxutils import escape
    body = "".join(
        f'<Relationship Id="{i}" Type="{t}" Target="{escape(target, {chr(34): "&quot;"})}"' + (' TargetMode="External"' if ext else "") + "/>"
        for i, t, target, ext in items)
    return f'{XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{body}</Relationships>'


def content_types(defaults, overrides):
    body = "".join(f'<Default Extension="{e}" ContentType="{c}"/>' for e, c in defaults)
    body += "".join(f'<Override PartName="{p}" ContentType="{c}"/>' for p, c in overrides)
    return f'{XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{body}</Types>'


BASE_DEFAULTS = [("rels", "application/vnd.openxmlformats-package.relationships+xml"), ("xml", "application/xml"),
                 ("png", "image/png"), ("jpeg", "image/jpeg"), ("emf", "image/x-emf"), ("svg", "image/svg+xml"),
                 ("html", "text/html")]


def document_xml(body, extra_ns=""):
    return f'{XML}<w:document {NSDECL} {extra_ns}><w:body>{body}</w:body></w:document>'


def package(body, *, parts=None, doc_rels=None, overrides=None, defaults=None, root_rels=None,
            main="word/document.xml", main_ct=MAIN_CT, compression=zipfile.ZIP_DEFLATED, extra_ns="",
            main_xml=None, stored=()):
    """A minimal DOCX with the given body, extra parts, document relationships and overrides. The parts named in
    `stored` are written without compression."""
    entries = []
    ov = [(f"/{main}", main_ct)] + list(overrides or [])
    entries.append(("[Content_Types].xml", content_types(defaults or BASE_DEFAULTS, ov).encode()))
    directory, _, base = main.rpartition("/")
    entries.append(("_rels/.rels", (root_rels or rels_xml([("rId1", REL + "officeDocument", main, False)])).encode()))
    entries.append((main, (main_xml if main_xml is not None else document_xml(body, extra_ns)).encode()))
    if doc_rels is not None:
        entries.append((f"{directory}/_rels/{base}.rels" if directory else f"_rels/{base}.rels", rels_xml(doc_rels).encode()))
    for name, data in (parts or {}).items():
        entry = (name, data if isinstance(data, bytes) else data.encode())
        entries.append(entry + (zipfile.ZIP_STORED,) if name in stored else entry)
    return zip_bytes(entries, compression)


def p(text, style=None, num=None, escape_xml=True):
    ppr = ""
    if style or num:
        ppr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "")
        ppr += f'<w:numPr><w:ilvl w:val="{num[1]}"/><w:numId w:val="{num[0]}"/></w:numPr>' if num else ""
        ppr += "</w:pPr>"
    text = text.replace("&", "&amp;").replace("<", "&lt;") if escape_xml else text
    return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def run(text, bold=False, italic=False, hidden=False):
    props = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "") + ("<w:vanish/>" if hidden else "")
    text = text.replace("&", "&amp;").replace("<", "&lt;")
    return f'<w:r>{"<w:rPr>" + props + "</w:rPr>" if props else ""}<w:t xml:space="preserve">{text}</w:t></w:r>'


def drawing(rid, alt, ident):
    return f"<w:p>{drawing_run(rid, alt, ident)}</w:p>"


def drawing_run(rid, alt, ident):
    alt = alt.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    return (f'<w:r><w:drawing><wp:inline><wp:extent cx="914400" cy="914400"/>'
            f'<wp:docPr id="{ident}" name="picture {ident}" descr="{alt}"/>'
            f'<a:graphic><a:graphicData uri="{NS["pic"]}"><pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="p"/><pic:cNvPicPr/>'
            f'</pic:nvPicPr><pic:blipFill>{rid}</pic:blipFill><pic:spPr/></pic:pic></a:graphicData></a:graphic>'
            f'</wp:inline></w:drawing></w:r>')


def blip(embed=None, link=None, svg=None):
    attrs = (f' r:embed="{embed}"' if embed else "") + (f' r:link="{link}"' if link else "")
    inner = f'<a:extLst><a:ext uri="svg"><asvg:svgBlip r:embed="{svg}"/></a:ext></a:extLst>' if svg else ""
    return f"<a:blip{attrs}>{inner}</a:blip>"


STYLES = (
    f'{XML}<w:styles xmlns:w="{NS["w"]}">'
    '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="TermsHead"><w:name w:val="heading 3"/><w:basedOn w:val="Heading2"/>'
    '<w:pPr><w:numPr><w:numId w:val="4"/></w:numPr></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="SectionTitle"><w:name w:val="Section Title"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="SubSection"><w:name w:val="Sub Section"/><w:basedOn w:val="SectionTitle"/></w:style>'
    '</w:styles>')

NUMBERING = (
    f'{XML}<w:numbering xmlns:w="{NS["w"]}">'
    '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/><w:lvlText w:val="-"/></w:lvl>'
    '<w:lvl w:ilvl="1"><w:numFmt w:val="bullet"/><w:lvlText w:val="o"/></w:lvl></w:abstractNum>'
    '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>'
    '<w:lvl w:ilvl="1"><w:numFmt w:val="decimal"/><w:lvlText w:val="%1.%2"/></w:lvl></w:abstractNum>'
    '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
    '<w:num w:numId="4"><w:abstractNumId w:val="1"/></w:num><w:num w:numId="5"><w:abstractNumId w:val="1"/></w:num>'
    '</w:numbering>')


def notes_part(kind, text):
    tag = "footnote" if kind == "footnotes" else "endnote"
    sep = (f'<w:{tag} w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:{tag}>'
           f'<w:{tag} w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:{tag}>')
    return (f'{XML}<w:{kind} xmlns:w="{NS["w"]}">{sep}<w:{tag} w:id="1"><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:{tag}></w:{kind}>')


def core_xml(title, created, modified, creator="Invented Author", editor="Invented Editor"):
    return (f'{XML}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{title}</dc:title><dc:creator>{creator}</dc:creator><cp:lastModifiedBy>{editor}</cp:lastModifiedBy>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{modified}</dcterms:modified></cp:coreProperties>')


# -- the structure fixture -------------------------------------------------------------------------

TITLE_KK = "Бақ шаруашылығының жылдық есебі"
SENTINELS = ["Invented Author", "Invented Editor", "Invented Reviewer", "Confidential invented header",
             "Check the count with the warden", "bylaws.example", "Spanning 812 kg"]


def structure_parts(listener=DEFAULT_LISTENER):
    """The body, extra parts, document relationships and overrides of the structure fixture."""
    table = (
        '<w:tbl><w:tblGrid><w:gridCol/><w:gridCol/><w:gridCol/></w:tblGrid>'
        '<w:tr><w:tc><w:p><w:r><w:t>Row</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>2025</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>2026</w:t></w:r></w:p></w:tc></w:tr>'
        '<w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p><w:r><w:t>North</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:r><w:t>Spanning 812 kg</w:t></w:r></w:p></w:tc></w:tr>'
        '<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc><w:tc><w:p><w:r><w:t>640 kg</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>702 kg</w:t></w:r></w:p></w:tc></w:tr>'
        '<w:tr><w:tc><w:p><w:r><w:t>Notes</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Alpha</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Beta</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>x|y</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
    textbox = (
        '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wp:anchor><wp:docPr id="7" name="box"/>'
        f'<a:graphic><a:graphicData uri="{NS["wps"]}"><wps:wsp><wps:txbx><w:txbxContent>'
        + p("Frost warning on the north slope") +
        '</w:txbxContent></wps:txbx></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice>'
        '<mc:Fallback><w:pict><v:shape><v:textbox><w:txbxContent>' + p("Frost warning on the north slope") +
        '</w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r></w:p>')
    body = "".join([
        p("Orchard Cooperative Annual Review", "Title"),
        p("Harvest planning", "Heading1"),
        p("Orchard layout", "SubSection"),
        '<w:p><w:r><w:t xml:space="preserve">The cooperative of Lake Verin planted </w:t></w:r>'
        '<w:ins w:id="1" w:author="Invented Editor" w:date="2026-01-01T00:00:00Z"><w:r><w:t xml:space="preserve">forty </w:t></w:r></w:ins>'
        '<w:del w:id="2" w:author="Invented Editor" w:date="2026-01-01T00:00:00Z"><w:r><w:delText xml:space="preserve">thirty </w:delText></w:r></w:del>'
        '<w:r><w:t>new pear trees</w:t></w:r><w:r><w:footnoteReference w:id="1"/></w:r>'
        '<w:commentRangeStart w:id="0"/><w:r><w:t xml:space="preserve"> this spring</w:t></w:r><w:commentRangeEnd w:id="0"/>'
        '<w:r><w:commentReference w:id="0"/></w:r><w:r><w:t>.</w:t></w:r><w:r><w:endnoteReference w:id="1"/></w:r></w:p>',
        p("Prune the old rows", None, (1, 0)),
        p("Graft the quince stock", None, (1, 1)),
        p("Order ladders", None, (1, 0)),
        p("First numbered step", None, (2, 0)),
        p("Second numbered step", None, (2, 0)),
        p("Terms", "TermsHead"),
        p("First clause", None, (5, 1)),
        p("An interrupting paragraph"),
        p("Second clause", None, (5, 1)),
        '<w:p><w:hyperlink r:id="rIdLink"><w:r><w:t>Cooperative bylaws</w:t></w:r></w:hyperlink>'
        '<w:r><w:t xml:space="preserve"> and </w:t></w:r><w:hyperlink r:id="rIdFile"><w:r><w:t>the local ledger</w:t></w:r></w:hyperlink></w:p>',
        p("Yields", "Heading2"),
        table,
        textbox,
        '<w:p><w:r><w:t xml:space="preserve">As shown in </w:t></w:r><w:fldSimple w:instr=" SEQ Figure \\* ARABIC ">'
        '<w:r><w:t>Figure 7</w:t></w:r></w:fldSimple><w:r><w:t xml:space="preserve"> the rows are even.</w:t></w:r></w:p>',
        p("Stars * and <b>bold</b> &copy; $x$ ==x== %%x%% tag #tag end."),
        p("# not a heading"),
        p("+ plus start"),
        p("3. numeric start"),
        '<w:p>' + run("A") + run(" bold", bold=True) + run(" end") + '</w:p>',
        '<w:p>' + run("Note:", bold=True) + run("text") + run(" see ") + run("this", italic=True) + run(" now") + '</w:p>',
        '<w:p>' + run("Visible and ") + run("hidden words", hidden=True) + '</w:p>',
        p("Қазақстан Республикасының ауыл шаруашылығы"),
        p("שלום עולם"),
        f'<w:p><m:oMath><m:r><m:t>x+1</m:t></m:r></m:oMath></w:p>',
        f'<w:p><w:r><w:drawing><wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="8" name="chart"/>'
        f'<a:graphic><a:graphicData uri="{NS["c"]}"><c:chart r:id="rIdChart"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>',
        '<w:altChunk r:id="rIdChunk"/>',
        '<w:sectPr><w:headerReference w:type="default" r:id="rIdHdr"/></w:sectPr>',
    ])
    doc_rels = [
        ("rIdStyles", REL + "styles", "styles.xml", False), ("rIdNum", REL + "numbering", "numbering.xml", False),
        ("rIdFoot", REL + "footnotes", "footnotes.xml", False), ("rIdEnd", REL + "endnotes", "endnotes.xml", False),
        ("rIdCom", REL + "comments", "comments.xml", False), ("rIdHdr", REL + "header", "header1.xml", False),
        ("rIdSet", REL + "settings", "settings.xml", False),
        ("rIdLink", REL + "hyperlink", "https://bylaws.example/coop", True),
        ("rIdFile", REL + "hyperlink", "file:///invented/ledger.txt", True),
        ("rIdChart", REL + "chart", "charts/chart1.xml", False), ("rIdChunk", REL + "aFChunk", "chunk1.html", False),
    ]
    parts = {
        "word/styles.xml": STYLES, "word/numbering.xml": NUMBERING,
        "word/footnotes.xml": notes_part("footnotes", "Counted by the invented orchard warden."),
        "word/endnotes.xml": notes_part("endnotes", "Archived in the cooperative ledger."),
        "word/comments.xml": (f'{XML}<w:comments xmlns:w="{NS["w"]}"><w:comment w:id="0" w:author="Invented Reviewer">'
                              '<w:p><w:r><w:t>Check the count with the warden.</w:t></w:r></w:p></w:comment></w:comments>'),
        "word/header1.xml": f'{XML}<w:hdr {NSDECL}>' + p("Confidential invented header") + '</w:hdr>',
        "word/settings.xml": (f'{XML}<w:settings xmlns:w="{NS["w"]}" xmlns:r="{NS["r"]}"><w:attachedTemplate r:id="rIdTpl"/></w:settings>'),
        "word/_rels/settings.xml.rels": rels_xml([("rIdTpl", REL + "attachedTemplate", f"{listener}/template.dotx", True)]),
        "word/charts/chart1.xml": f'{XML}<c:chartSpace xmlns:c="{NS["c"]}"/>',
        "word/chunk1.html": "<html><body>Invented chunk</body></html>",
        "docProps/core.xml": core_xml(TITLE_KK, "2026-03-01T10:00:00Z", "2026-03-02T12:30:00+02:00"),
    }
    overrides = [(f"/word/{n}.xml", CT_PREFIX + f"{n}+xml") for n in ("styles", "numbering", "footnotes", "endnotes",
                                                                       "comments", "header1", "settings")]
    overrides = [(f, c.replace("header1", "header")) for f, c in overrides]
    overrides.append(("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"))
    return body, parts, doc_rels, overrides


def structure(path, listener=DEFAULT_LISTENER):
    body, parts, doc_rels, overrides = structure_parts(listener)
    Path(path).write_bytes(package(body, parts=parts, doc_rels=doc_rels, overrides=overrides))


STRUCTURE_BODY = """\
# Orchard Cooperative Annual Review

# Harvest planning

## Orchard layout

The cooperative of Lake Verin planted forty new pear trees[^1] this spring.[^e1]

- Prune the old rows
  - Graft the quince stock
- Order ladders

1. First numbered step
2. Second numbered step

### Terms

1. First clause

An interrupting paragraph

1. Second clause

[Cooperative bylaws](https://bylaws.example/coop) and the local ledger

## Yields

| Row | 2025 | 2026 |
| --- | --- | --- |
| North | Spanning 812 kg |  |
|  | 640 kg | 702 kg |
| Notes | Alpha<br>Beta | x\\|y |

Frost warning on the north slope

As shown in Figure 7 the rows are even.

Stars \\* and \\<b>bold\\</b> \\&copy; \\$x\\$ \\=\\=x\\=\\= \\%\\%x\\%\\% tag \\#tag end.

\\# not a heading

\\+ plus start

3\\. numeric start

A **bold** end

Note:text see *this* now

Visible and hidden words

Қазақстан Республикасының ауыл шаруашылығы

שלום עולם

[^1]: Counted by the invented orchard warden.

[^e1]: Archived in the cooperative ledger.
"""

STRUCTURE_EXPECTED = {
    "docx_properties": {"title": TITLE_KK, "created": "2026-03-01T10:00:00Z", "modified": "2026-03-02T10:30:00Z"},
    "docx_census": {
        "pictures": 0, "pictures_read": 0, "pictures_unread": 0, "pictures_remote": 0, "pictures_missing": 0,
        "comments_omitted": 1, "tracked_insertions": 1, "tracked_deletions": 1, "header_footer_parts_omitted": 1,
        "hidden_runs": 1, "embedded_objects_omitted": 0, "alt_chunks_omitted": 1, "charts_omitted": 1,
        "diagrams_omitted": 0, "equations_omitted": 1, "numbered_paragraphs": 5, "external_relationships": 3,
        "converter_warnings": 2,  # one message each for the equation and the alt chunk, the two elements mammoth does not know
    },
}


# -- the pictures fixtures -------------------------------------------------------------------------

def pictures(path, listener=DEFAULT_LISTENER, only=False):
    media = {
        "word/media/chart.png": bar_chart_png(), "word/media/photo.jpeg": photo_jpeg(),
        "word/media/vector.svg": SVG_WITH_DTD, "word/media/vector-fallback.png": diagram_png(),
        "word/media/icon.png": flat_png(32), "word/media/logo.emf": EMF_STUB,
    }
    doc_rels = [
        ("rIdChart", REL + "image", "media/chart.png", False), ("rIdPhoto", REL + "image", "media/photo.jpeg", False),
        ("rIdSvg", REL + "image", "media/vector.svg", False), ("rIdSvgPng", REL + "image", "media/vector-fallback.png", False),
        ("rIdIcon", REL + "image", "media/icon.png", False), ("rIdEmf", REL + "image", "media/logo.emf", False),
        ("rIdRemote", REL + "image", f"{listener}/remote.png", True), ("rIdVml", REL + "image", f"{listener}/vml.png", True),
        ("rIdGone", REL + "image", "media/gone.png", False),
    ]
    items = [
        drawing(blip("rIdChart"), "Invented chart of orchard yields", 1),
        drawing(blip("rIdPhoto"), "Invented orchard photograph", 2),
        drawing(blip("rIdSvgPng", svg="rIdSvg"), "Invented vector diagram", 3),
        drawing(blip("rIdIcon"), "Invented icon", 4),
        drawing(blip("rIdEmf"), "Invented logo", 5),
        drawing(blip(link="rIdRemote"), "Invented remote picture", 6),
        '<w:p><w:r><w:pict><v:shape><v:imagedata r:id="rIdVml"/></v:shape></w:pict></w:r></w:p>',
        drawing(blip("rIdGone"), "Invented missing picture", 7),
    ]
    items.insert(1, drawing(blip("rIdChart"), "Invented chart of orchard yields", 8))  # the chart placed twice
    body = "".join(([] if only else [p("Orchard pictures")]) + items[:1] + ([] if only else [p("Between pictures")]) + items[1:])
    Path(path).write_bytes(package(body, parts=media, doc_rels=doc_rels))


def no_content(path):
    Path(path).write_bytes(package('<w:p/><w:p><w:r><w:t xml:space="preserve">   </w:t></w:r></w:p>'))


# -- the escaping fixture and its twin (SPEC-015 AC-12) ---------------------------------------------

HOSTILE_STRINGS = [
    "<!-- x", "<div>", "```", "~~~", "> q", "# h", "---", "===", "1. x", "2) x", "- x", "+ x",
    "[l](http://example.invalid)", "[[w]]", "![i](http://example.invalid/i.png)", "$x$", "*e*", "a | b", "&amp;",
    "\\", "%%c%%", "==m==", "a #tag", "#tag", "^id", "a ^b-1", "50%", "x]",
]
# The plain text beside a generated item: (text, where it sits).
BEFORE_ITEM = ["x!", "x ^"]
AFTER_ITEM = ["(http://example.invalid)", ": http://example.invalid"]


def letters(text):
    """The twin of a text: every character other than a space becomes a letter."""
    return "".join(c if c == " " else "q" for c in text)


def _tbox(text):
    return ('<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wp:anchor><wp:docPr id="7" name="box"/>'
            f'<a:graphic><a:graphicData uri="{NS["wps"]}"><wps:wsp><wps:txbx><w:txbxContent>' + p(text) +
            '</w:txbxContent></wps:txbx></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice>'
            '<mc:Fallback><w:pict><v:shape><v:textbox><w:txbxContent>' + p(text) +
            '</w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r>')


def _cell(*paragraphs):
    return "<w:tc>" + "".join(paragraphs) + "</w:tc>"


def _notes(kind, texts):
    tag = "footnote" if kind == "footnotes" else "endnote"
    sep = (f'<w:{tag} w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:{tag}>'
           f'<w:{tag} w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:{tag}>')
    body = "".join(f'<w:{tag} w:id="{n}">{p(text)}</w:{tag}>' for n, text in texts.items())
    return f'{XML}<w:{kind} xmlns:w="{NS["w"]}">{sep}{body}</w:{kind}>'


def escaping_parts(twin=False):
    """The body, parts and relationships of the escaping fixture: each hostile string in 17 places, plus the
    paragraphs of 'one run beside a generated item'. `twin` replaces every character but spaces by a letter."""
    t = letters if twin else (lambda text: text)
    alt_png = flat_png(64)
    br = "<w:r><w:br/></w:r>"
    body, footnotes, endnotes = [], {}, {}
    for number, raw in enumerate(HOSTILE_STRINGS, 1):
        text = t(raw)
        body += [
            p(text),                                                                    # 1 paragraph
            "<w:p>" + run("first") + br + run(text) + "</w:p>",                         # 2 line after a hard break
            p(text, "Heading2"),                                                        # 3 heading
            p(text, None, (1, 0)), p(text, None, (1, 1)),                               # 4, 6 bullet, nested item
            "<w:p><w:pPr><w:numPr><w:ilvl w:val=\"0\"/><w:numId w:val=\"2\"/></w:numPr></w:pPr>"
            + run("item") + br + run(text) + "</w:p>",                                  # 5 numbered item, 2nd line
            "<w:tbl><w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>"
            + "".join("<w:tr>" + cells + _cell(p("ok")) + "</w:tr>" for cells in (
                _cell(p(text)),                                                         # 7 header-row cell
                _cell(p(text)),                                                         # 8 body-row cell
                _cell(p("a"), p(text)),                                                 # 9 second paragraph
                _cell(p(text, None, (1, 0)))))                                          # 10 cell list item
            + "</w:tbl>",
            "<w:p>" + run("see") + f'<w:r><w:footnoteReference w:id="{number}"/></w:r>'
            f'<w:r><w:endnoteReference w:id="{number}"/></w:r></w:p>',                  # 11, 12 notes
            "<w:p>" + _tbox(text) + "</w:p>",                                           # 13 text box
            f'<w:p><w:fldSimple w:instr=" X ">{run(text)}</w:fldSimple></w:p>',        # 14 field result
            f'<w:p><w:hyperlink r:id="rIdLink">{run(text)}</w:hyperlink></w:p>',        # 15 link text
            "<w:p>" + run(text, bold=True) + "</w:p>",                                  # 16 bold run alone
            drawing(blip("rIdPng"), text, number),                                      # 17 picture alt text
        ]
        footnotes[number] = text
        endnotes[number] = text
    body += ["<w:p>" + run("1") + run(".", bold=True) + run(" x") + "</w:p>", p("Plan #", "Heading2")]
    ident, extra = 100, 28
    for lead in ("", "a "):
        for before in BEFORE_ITEM:
            body.append("<w:p>" + run(lead + t(before)) + '<w:hyperlink r:id="rIdLink">' + run("l") + "</w:hyperlink></w:p>")
        for before in BEFORE_ITEM:
            ident += 1
            body.append("<w:p>" + run(lead + t(before)) + drawing_run(blip("rIdPng"), "", ident) + "</w:p>")
        for after in AFTER_ITEM:
            ident += 1
            body.append("<w:p>" + (run(lead) if lead else "") + drawing_run(blip("rIdPng"), "", ident) + run(t(after)) + "</w:p>")
        for after in AFTER_ITEM:
            extra += 1
            footnotes[extra] = "note"
            body.append("<w:p>" + (run(lead) if lead else "") + f'<w:r><w:footnoteReference w:id="{extra}"/></w:r>'
                        + run(t(after)) + "</w:p>")
    styles = STYLES
    doc_rels = [("rIdStyles", REL + "styles", "styles.xml", False), ("rIdNum", REL + "numbering", "numbering.xml", False),
                ("rIdFoot", REL + "footnotes", "footnotes.xml", False), ("rIdEnd", REL + "endnotes", "endnotes.xml", False),
                ("rIdPng", REL + "image", "media/picture.png", False),
                ("rIdLink", REL + "hyperlink", "https://bylaws.example/coop", True)]
    parts = {"word/styles.xml": styles, "word/numbering.xml": NUMBERING,
             "word/footnotes.xml": _notes("footnotes", footnotes), "word/endnotes.xml": _notes("endnotes", endnotes),
             "word/media/picture.png": alt_png}
    overrides = [(f"/word/{n}.xml", CT_PREFIX + f"{n}+xml") for n in ("styles", "numbering", "footnotes", "endnotes")]
    return "".join(body), parts, doc_rels, overrides


def escaping(path, twin=False):
    body, parts, doc_rels, overrides = escaping_parts(twin)
    Path(path).write_bytes(package(body, parts=parts, doc_rels=doc_rels, overrides=overrides))


# -- the refusal fixtures --------------------------------------------------------------------------

def _cfb(name):
    return bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 512 + name.encode("utf-16-le") + b"\0" * 64


def refusals(directory, listener):
    good = package(p("Invented text."))
    spreadsheet = package(p("x"), main="xl/workbook.xml",
                          main_ct="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
                          root_rels=rels_xml([("rId1", REL + "officeDocument", "xl/workbook.xml", False)]))
    macro = package(p("x"), main_ct="application/vnd.ms-word.document.macroEnabled.main+xml")
    template = package(p("x"), main_ct=CT_PREFIX + "template.main+xml")
    strict = zip_bytes(_strict_entries(good))
    cases = [
        ("empty", b"", "empty_source", None),
        ("random", random.Random(5).randbytes(2048), "not_docx", None),
        ("plain-zip", zip_bytes([("note.txt", b"Invented note")]), "not_docx", None),
        ("spreadsheet", spreadsheet, "not_docx", None),
        ("macro-enabled", macro, "docx_variant_unsupported", None),
        ("template", template, "docx_variant_unsupported", None),
        ("strict", strict, "docx_variant_unsupported", None),
        ("encrypted-name", _cfb("EncryptedPackage"), "docx_encrypted", None),
        ("legacy-binary", _cfb("WordDocument"), "docx_legacy_binary", None),
        ("truncated", good[: len(good) - 40], "docx_malformed", "zip"),
        ("no-main-part", package(p("x"), root_rels=rels_xml([("rId1", REL + "officeDocument", "word/missing.xml", False)])),
         "not_docx", None),
        ("ill-formed", package("<w:p><w:r><w:t>unclosed</w:r></w:p>"), "docx_malformed", "xml"),
        ("lzma", package(p("Invented text."), compression=zipfile.ZIP_LZMA), "docx_malformed", "compression"),
        ("missing-link-relationship",
         package('<w:p><w:hyperlink r:id="rIdNone"><w:r><w:t>Dangling</w:t></w:r></w:hyperlink></w:p>'),
         "docx_malformed", "reader"),
    ]
    expectations = []
    for number, (name, data, reason, check) in enumerate(cases, 1):
        file = f"refuse-{number:02d}-{name}.docx"
        (directory / file).write_bytes(data)
        outcome = "unsupported" if reason in {"empty_source", "not_docx", "docx_variant_unsupported",
                                              "docx_encrypted", "docx_legacy_binary"} else "failed"
        expectations.append({"file": file, "reason": reason, "check": check, "outcome": outcome})
    return expectations


def _strict_entries(package_bytes):
    import io
    archive = zipfile.ZipFile(io.BytesIO(package_bytes))
    entries = []
    for name in archive.namelist():
        data = archive.read(name)
        if name == "word/document.xml":
            data = data.replace(NS["w"].encode(), b"http://purl.oclc.org/ooxml/wordprocessingml/main")
        entries.append((name, data))
    return entries


# -- the hostile fixtures --------------------------------------------------------------------------

MIB = 1024 * 1024


def _padding(size, seed):
    """Incompressible-looking XML comment of exactly `size` bytes."""
    body = size - len("<!---->")
    return "<!--" + random.Random(seed).randbytes((body + 1) // 2).hex()[:body] + "-->"


def _text_paragraphs(size, seed):
    """Paragraphs of random text, `size` bytes in all."""
    rng = random.Random(seed)
    unit = len(p("0" * 60))
    count = (size - 7) // unit
    pieces = [p(rng.randbytes(30).hex()) for _ in range(count)]
    return "".join(pieces) + _padding(size - sum(map(len, pieces)), seed)


def _footnotes(size, seed):
    head = f'{XML}<w:footnotes xmlns:w="{NS["w"]}"><w:footnote w:id="1"><w:p><w:r><w:t>Counted by the invented orchard warden.</w:t></w:r></w:p></w:footnote>'
    tail = "</w:footnotes>"
    return head + _padding(size - len(head) - len(tail), seed) + tail


def _guard_total(data):
    import io
    archive = zipfile.ZipFile(io.BytesIO(data))
    return sum(i.file_size for i in archive.infolist() if i.filename.endswith((".xml", ".rels")))


def _fit_total(target, document_size, listener):
    """A structure package whose guarded parts total exactly `target`, with a document of `document_size`."""
    body, parts, doc_rels, overrides = structure_parts(listener)
    marker = "<w:sectPr"
    fixed = len(document_xml(body).encode()) - len(body.encode())

    def build(foot):
        padded = body.replace(marker, _text_paragraphs(document_size - fixed - len(body.encode()), 5) + marker, 1)
        parts["word/footnotes.xml"] = _footnotes(foot, 6)
        return package(padded, parts=parts, doc_rels=doc_rels, overrides=overrides)

    data = build(8 * MIB)
    delta = target - _guard_total(data)
    return build(8 * MIB + delta)


def _nested_tables(count, wrap=0):
    inner = '<w:p><w:r><w:t>deep</w:t></w:r></w:p>'
    for _ in range(count):
        inner = f"<w:tbl><w:tr><w:tc>{inner}</w:tc></w:tr></w:tbl><w:p/>"
    for _ in range(wrap):
        inner = f"<w:sdt><w:sdtContent>{inner}</w:sdtContent></w:sdt>"
    return inner


def _dtd_document(doctype):
    return f'<?xml version="1.0"?>{doctype}<w:document xmlns:w="{NS["w"]}"><w:body><w:p><w:r><w:t>&i;</w:t></w:r></w:p></w:body></w:document>'


LAUGHS = ('<!DOCTYPE w:document [<!ENTITY a "aaaaaaaaaa">'
          + "".join(f'<!ENTITY {chr(98 + i)} "' + ("&" + chr(97 + i) + ";") * 10 + '">' for i in range(8)) + "]>")


def hostile(directory, listener, sentinel):
    import io
    out = []

    def add(number, name, data, reason, check=None, outcome=None, note=""):
        file = f"hostile-{number:02d}-{name}.docx"
        (directory / file).write_bytes(data)
        out.append({"file": file, "reason": reason, "check": check, "note": note,
                    "outcome": outcome or ("failed" if reason else "done")})

    # 1. one entry declaring 1 GiB uncompressed, written by streaming zeros
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types(BASE_DEFAULTS, [("/word/document.xml", MAIN_CT)]))
        archive.writestr("_rels/.rels", rels_xml([("rId1", REL + "officeDocument", "word/document.xml", False)]))
        archive.writestr("word/document.xml", document_xml(p("x")))
        with archive.open("word/media/zeros.bin", "w", force_zip64=True) as stream:
            block = b"\0" * MIB
            for _ in range(1024):
                stream.write(block)
    add(1, "gibibyte-entry", buffer.getvalue(), "docx_archive_limit", note="1 GiB declared")
    # 2. 2,001 entries
    entries = [("[Content_Types].xml", content_types(BASE_DEFAULTS, [("/word/document.xml", MAIN_CT)]).encode()),
               ("_rels/.rels", rels_xml([("rId1", REL + "officeDocument", "word/document.xml", False)]).encode()),
               ("word/document.xml", document_xml(p("x")).encode())]
    entries += [(f"extra/{i:04d}.bin", b"x") for i in range(1998)]
    add(2, "entries-2001", zip_bytes(entries), "docx_archive_limit", note=f"{len(entries)} entries")
    # 3. a document.xml of 16 MiB plus one byte
    wrapper = len(document_xml(""))
    add(3, "part-over-16mib", package(_padding(16 * MIB + 1 - wrapper, 3)), "docx_xml_limit", "size")
    # 4. guarded parts of 24 MiB plus one byte in all, no part over 16 MiB
    add(4, "total-over-24mib", _fit_total(24 * MIB + 1, 12 * MIB, listener), "docx_xml_limit", "size")
    # 5. the worst admitted case: every guarded part, a 16 MiB document, 24 MiB in all
    add(5, "worst-case-24mib", _fit_total(24 * MIB, 16 * MIB, listener), None, note="24 MiB guarded in all")
    # 6. depth 101, and nested tables whose deepest element is at depth 100
    add(6, "depth-101", package("<w:x>" * 99 + "</w:x>" * 99), "docx_xml_limit", "depth")
    add(7, "tables-depth-100", package(_nested_tables(31, wrap=1)), None, note="31 tables in one sdt: depth 100")
    # 8. billion laughs, in the main part and in a part named word/main.bin
    add(8, "billion-laughs", package("", main_xml=_dtd_document(LAUGHS)), "docx_malformed", "dtd")
    add(9, "billion-laughs-main-bin", package("", main="word/main.bin", main_xml=_dtd_document(LAUGHS)),
        "docx_malformed", "dtd")
    # 10. an external entity naming a sentinel file
    xxe = f'<!DOCTYPE w:document [<!ENTITY i SYSTEM "file://{sentinel}">]>'
    add(10, "external-entity", package("", main_xml=_dtd_document(xxe)), "docx_malformed", "dtd")
    # 11. external template, hyperlink and picture relationships pointing at a loopback listener
    body = ('<w:p><w:hyperlink r:id="rIdLink"><w:r><w:t>Remote link</w:t></w:r></w:hyperlink></w:p>'
            + drawing(blip(link="rIdPic"), "Invented remote picture", 1))
    add(11, "external-references", package(
        body, doc_rels=[("rIdLink", REL + "hyperlink", f"{listener}/link", True),
                        ("rIdPic", REL + "image", f"{listener}/picture.png", True),
                        ("rIdSet", REL + "settings", "settings.xml", False)],
        parts={"word/settings.xml": f'{XML}<w:settings xmlns:w="{NS["w"]}" xmlns:r="{NS["r"]}"><w:attachedTemplate r:id="rIdTpl"/></w:settings>',
               "word/_rels/settings.xml.rels": rels_xml([("rIdTpl", REL + "attachedTemplate", f"{listener}/template.dotx", True)])},
        overrides=[("/word/settings.xml", CT_PREFIX + "settings+xml")]), None)
    return out


# -- the bounded fixtures (SPEC-015 AC-13) -----------------------------------------------------------

def _tc(text="", span=None, vmerge=None):
    props = (f'<w:gridSpan w:val="{span}"/>' if span else "") + (
        '<w:vMerge w:val="restart"/>' if vmerge == "restart" else "<w:vMerge/>" if vmerge else "")
    body = f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>' if text else "<w:p/>"
    return f"<w:tc>{'<w:tcPr>' + props + '</w:tcPr>' if props else ''}{body}</w:tc>"


def _tbl(rows):
    return "<w:tbl>" + "".join("<w:tr>" + "".join(cells) + "</w:tr>" for cells in rows) + "</w:tbl>"


def _wide_rows(count):
    return _tbl([[_tc("x", span=1000)] for _ in range(count)])


BIG_PART = 20 * MIB


def _big_png():
    """An invented picture part of 20 MiB: a small PNG followed by incompressible bytes."""
    return png(64, 64, [bytes(64)] * 64) + random.Random(13).randbytes(BIG_PART)


def _big_picture_package(count, per_paragraph=50):
    runs = [drawing_run(blip("rIdBig"), "", number) for number in range(1, count + 1)]
    body = p("Invented pictures") + "".join(
        "<w:p>" + "".join(runs[i:i + per_paragraph]) + "</w:p>" for i in range(0, count, per_paragraph))
    return package(body, parts={"word/media/big.png": _big_png()},
                   doc_rels=[("rIdBig", REL + "image", "media/big.png", False)], stored={"word/media/big.png"})


def break_crc(data, name):
    """The same archive with the CRC-32 of one entry changed in its local header and in the central directory."""
    out = bytearray(data)
    end = data.rindex(b"PK\x05\x06")
    count, _, offset = struct.unpack("<HII", data[end + 10:end + 20])
    flip = lambda position: out.__setitem__(slice(position, position + 4), struct.pack(
        "<I", struct.unpack("<I", data[position:position + 4])[0] ^ 0xFFFFFFFF))
    for _ in range(count):
        name_length, extra_length, comment_length = struct.unpack("<HHH", data[offset + 28:offset + 34])
        if data[offset + 46:offset + 46 + name_length].decode() == name:
            local = struct.unpack("<I", data[offset + 42:offset + 46])[0]
            flip(offset + 16)
            flip(local + 14)
        offset += 46 + name_length + extra_length + comment_length
    return bytes(out)


def _escapable_body(size, seed):
    """Paragraphs of characters the escaping doubles, in random order, `size` characters in all."""
    rng = random.Random(seed)
    alphabet = "*_[]`\\$~|"
    return "".join(p("".join(rng.choice(alphabet) for _ in range(2000))) for _ in range(size // 2000))


def bounded(directory):
    """AC-13's fixtures and what each must give."""
    cases = []

    def add(name, data, outcome, reason=None, check=None, stage=None, note=""):
        (directory / name).write_bytes(data)
        cases.append({"file": name, "outcome": outcome, "reason": reason, "check": check, "stage": stage, "note": note})

    heading = p("Invented table")
    add("ac13-1-span-over-limit.docx", package(heading + _wide_rows(5000)), "failed", "docx_xml_limit", "table",
        "render", "5,000 rows of one cell spanning 1,000 columns")
    add("ac13-2-span-at-limit.docx", package(heading + _wide_rows(1000)), "done", note="exactly 1,000,000 slots")
    add("ac13-3-padding-over-limit.docx",
        package(heading + _tbl([[_tc() for _ in range(1000)]] + [[_tc("v")] for _ in range(1000)])), "failed",
        "docx_xml_limit", "table", "render", "1,001,000 slots")
    add("ac13-4-three-tables-over-limit.docx", package(heading + (_wide_rows(500) + p("Between")) * 3), "failed",
        "docx_xml_limit", "table", "render", "three tables of 500,000 slots")
    add("ac13-5-wide-merge-covers-rows.docx", package(heading + _tbl(
        [[_tc("a", span=1000, vmerge="restart")]] + [[_tc(vmerge=True), _tc("b")] for _ in range(998)])), "done",
        note="1,001 columns and 999 rows")
    add("ac13-6-one-part-many-placements.docx", _big_picture_package(10000), "done",
        note="one 20 MiB part placed 10,000 times")
    add("ac13-7-one-reference-too-many.docx", _big_picture_package(10001), "failed", "docx_xml_limit", "pictures",
        "inspect", "10,001 picture references")
    add("ac13-8-body-over-limit.docx", package(_escapable_body(14 * MIB + MIB // 2, 8)), "failed", "markdown_limit",
        None, "render", "about 14.5 MiB of escapable characters, escaped body over 16 MiB")
    add("ac13-9-broken-part-many-placements.docx", break_crc(_big_picture_package(10000), "word/media/big.png"),
        "done", note="the part's CRC-32 is wrong; no placement, no picture")
    return cases


# -- the trace-vocabulary fixtures (SPEC-015 AC-14) ----------------------------------------------------

def vocabulary_fixtures(directory):
    """An SVG part named directly; 65 distinct small pictures; picture parts with odd content types."""
    paragraphs = p("Invented pictures")
    package_bytes = package(
        paragraphs + drawing(blip("rIdSvg"), "Invented vector", 1), parts={"word/media/vector.svg": SVG_WITH_DTD},
        doc_rels=[("rIdSvg", REL + "image", "media/vector.svg", False)])
    (directory / "ac14-1-svg-direct.docx").write_bytes(package_bytes)
    parts = {f"word/media/small{n:02d}.png": flat_png(10, n + 1) for n in range(65)}
    rels = [(f"rId{n}", REL + "image", f"media/small{n:02d}.png", False) for n in range(65)]
    body = paragraphs + "".join(drawing(blip(f"rId{n}"), "", n + 1) for n in range(65))
    (directory / "ac14-2-65-pictures.docx").write_bytes(package(body, parts=parts, doc_rels=rels))
    kinds = ["IMAGE/PNG", "image/png; x=1", "image/" + "a" * 70]
    parts = {f"word/media/odd{n}.bin": flat_png(10, 20 + n) for n in range(3)}
    rels = [(f"rId{n}", REL + "image", f"media/odd{n}.bin", False) for n in range(3)]
    overrides = [(f"/word/media/odd{n}.bin", kind) for n, kind in enumerate(kinds)]
    body = paragraphs + "".join(drawing(blip(f"rId{n}"), "", n + 1) for n in range(3))
    (directory / "ac14-3-content-types.docx").write_bytes(package(body, parts=parts, doc_rels=rels, overrides=overrides))


# -- the link-target fixture and its twin (SPEC-015 AC-12) ---------------------------------------------

HOSTILE_TARGETS = [
    "https://example.invalid/a|b", "https://example.invalid/a\\", "https://example.invalid/%%c%%",
    "https://example.invalid/?t==m==", "https://example.invalid/a`b", "https://example.invalid/?a=1&amp;b=2",
    "https://example.invalid/a b(c)<d>", "https://example.invalid/[[w]]",
    "https://example.invalid/^id*e*_u_~~s~~$x$\"q\"'r'", "https://example.invalid/<!-- x",
    "https://example.invalid/a\x7fb", "https://example.invalid/?a=1&#X41;b",
]
VALID_TARGETS = [
    "https://example.invalid/p?q=a%20b&lang=en#sec-2", "mailto:a@example.invalid?subject=x%2Fy", "http://[::1]/p",
    "https://example.invalid/?a=1&b=2;c=3", "https://example.invalid/?t=abc=", "https://example.invalid/~user/a_b",
]
# Written by hand from "Link targets": what each target above must be written as.
EXPECTED_TARGETS = [
    "https://example.invalid/a%7Cb", "https://example.invalid/a%5C", "https://example.invalid/%25%25c%25%25",
    "https://example.invalid/?t%3D%3Dm%3D%3D", "https://example.invalid/a%60b", "https://example.invalid/?a=1%26amp;b=2",
    "https://example.invalid/a%20b%28c%29%3Cd%3E", "https://example.invalid/%5B%5Bw%5D%5D",
    "https://example.invalid/%5Eid%2Ae%2A%5Fu%5F%7E%7Es%7E%7E%24x%24%22q%22%27r%27",
    "https://example.invalid/%3C!--%20x", "https://example.invalid/a%7Fb", "https://example.invalid/?a=1%26#X41;b",
    "https://example.invalid/p?q=a%20b&lang=en#sec-2", "mailto:a@example.invalid?subject=x%2Fy", "http://[::1]/p",
    "https://example.invalid/?a=1&b=2;c=3", "https://example.invalid/?t=abc=", "https://example.invalid/%7Euser/a%5Fb",
]
TWIN_TARGET = "https://example.invalid/x"


def link_targets(path, twin=False):
    """Each target twice: an `https` link `l` alone in a paragraph, and in the first cell of a body row whose
    second cell is `z`. The twin gives every link the plain target."""
    targets = HOSTILE_TARGETS + VALID_TARGETS
    body, rels = [], []
    for number, target in enumerate(targets):
        rid = f"rIdT{number}"
        rels.append((rid, REL + "hyperlink", TWIN_TARGET if twin else target, True))
        link = f'<w:hyperlink r:id="{rid}">{run("l")}</w:hyperlink>'
        body.append(f"<w:p>{link}</w:p>")
        body.append(_tbl([[_tc("h"), _tc("i")], ["<w:tc><w:p>" + link + "</w:p></w:tc>", _tc("z")]]))
    Path(path).write_bytes(package("".join(body), doc_rels=rels))


# -- the field and footnote fixtures (SPEC-015 AC-15) ----------------------------------------------------

def field_fixtures(directory):
    last = '<w:p><w:r><w:t>Before</w:t></w:r><w:fldSimple w:instr=" PAGE "/></w:p>' + p("After")
    middle = ('<w:p><w:r><w:t>Before</w:t></w:r><w:fldSimple w:instr=" PAGE "/><w:r><w:t xml:space="preserve"> tail</w:t>'
              '</w:r></w:p>' + p("After"))
    (directory / "ac15-field-last.docx").write_bytes(package(last))
    (directory / "ac15-field-middle.docx").write_bytes(package(middle))


# Mammoth emits only the notes the body references, so footnote 3, named by footnote 1's definition, is not defined.
FOOTNOTE_NESTED_BODY = "a[^1]\n\n[^1]: n1[^2]\n"


def footnote_collision(path):
    """The body references footnote 1 only; footnote 1 references footnote 3; footnote 2 nothing references.
    Mammoth drops the notes nothing in the body references."""
    def note(number, text, reference=None):
        extra = f'<w:r><w:footnoteReference w:id="{reference}"/></w:r>' if reference else ""
        return f'<w:footnote w:id="{number}"><w:p><w:r><w:t>{text}</w:t></w:r>{extra}</w:p></w:footnote>'

    separators = ('<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
                  '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p>'
                  '</w:footnote>')
    notes = (f'{XML}<w:footnotes xmlns:w="{NS["w"]}">{separators}' + note(1, "n1", 3) + note(2, "unref")
             + note(3, "n3") + "</w:footnotes>")
    body = '<w:p><w:r><w:t>a</w:t></w:r><w:r><w:footnoteReference w:id="1"/></w:r></w:p>'
    Path(path).write_bytes(package(body, parts={"word/footnotes.xml": notes},
                                   doc_rels=[("rIdFoot", REL + "footnotes", "footnotes.xml", False)],
                                   overrides=[("/word/footnotes.xml", CT_PREFIX + "footnotes+xml")]))


# -- the language fixtures (SPEC-015 AC-16) ------------------------------------------------------------

LANGUAGE_FIGURE = "Invented figure"


def _language_package(body, figures=1, extra_rels=(), parts=None, overrides=None):
    media = {"word/media/picture.png": language_fixtures.wordless_png()}
    rels = [("rIdPng", REL + "image", "media/picture.png", False)]
    if figures > 1:
        media["word/media/second.png"] = language_fixtures.second_wordless_png()
        rels.append(("rIdPng2", REL + "image", "media/second.png", False))
    media.update(parts or {})
    return package(body, parts=media, doc_rels=rels + list(extra_rels), overrides=overrides)


def _figure(number=1):
    return drawing(blip("rIdPng" if number == 1 else "rIdPng2"), LANGUAGE_FIGURE, number)


def _as_written(data):
    """The eligible text as the native layer writes it: its blocks joined by a blank line."""
    from memory_os.converters import docx as converter
    _, layer = converter._admit_and_render(data, lambda *a, **k: None)
    return "\n\n".join(block.native for block in layer.rendered.blocks)


def language_docs(directory):
    """AC-16's seven invented DOCX files; every stated hint is asserted before a file is written."""
    ru, en = language_fixtures.paragraphs(language_fixtures.RU), language_fixtures.paragraphs(language_fixtures.EN)
    texts = "".join(p(text) for text in ru)
    ru_all = "\n\n".join(ru)
    language_fixtures.assert_hint("1", ru_all, "ru")
    language_fixtures.assert_hint("2", "\n\n".join(en), "en")
    language_fixtures.assert_hint("3", language_fixtures.SHORT, None)
    (directory / "lang-1-russian.docx").write_bytes(_language_package(texts + _figure()))
    (directory / "lang-2-english.docx").write_bytes(_language_package("".join(p(t) for t in en) + _figure()))
    (directory / "lang-3-short.docx").write_bytes(_language_package(p(language_fixtures.SHORT) + _figure()))

    links = "<w:p>" + "".join(f'<w:hyperlink r:id="rL{i}">{run(str(i))}</w:hyperlink>' + run(" ")
                              for i in range(1, 11)) + "</w:p>"
    refs = "<w:p>" + run("Смотри") + "".join(f'<w:r><w:endnoteReference w:id="{n}"/></w:r>' for n in (1, 2, 3)) + "</w:p>"
    rels = [("rIdEnd", REL + "endnotes", "endnotes.xml", False)]
    rels += [(f"rL{i}", REL + "hyperlink", f"https://example.invalid/docs/report-{i}", True) for i in range(1, 11)]
    data = _language_package(texts + links + refs + _figure(), extra_rels=rels,
                             parts={"word/endnotes.xml": _notes("endnotes", {1: "1", 2: "2", 3: "3"})},
                             overrides=[("/word/endnotes.xml", CT_PREFIX + "endnotes+xml")])
    read_as = "\n\n".join(ru + ["Смотри"]) + "\n\n" + "\n\n".join(["1", "2", "3"])
    language_fixtures.assert_hint("4 as read", read_as, "ru")
    written = _as_written(data)
    assert language_fixtures.letters(read_as) == (373, 0), language_fixtures.letters(read_as)
    assert language_fixtures.letters(written) == (373, 296), language_fixtures.letters(written)
    language_fixtures.assert_hint("4 as written", written, None)
    (directory / "lang-4-links-and-labels.docx").write_bytes(data)

    rows = "".join("<w:tr>" + _cell(p(f"Пункт {i}"), p(f"{i}.1")) + "</w:tr>" for i in range(1, 31))
    table = "<w:tbl><w:tblGrid><w:gridCol/></w:tblGrid>" + rows + "</w:tbl>"
    data = _language_package(texts + table + _figure())
    read_as = ru_all + "\n\n" + "\n\n".join(f"Пункт {i} {i}.1" for i in range(1, 31))
    language_fixtures.assert_hint("5 as read", read_as, "ru")
    written = _as_written(data)
    assert language_fixtures.letters(read_as) == (517, 0), language_fixtures.letters(read_as)
    assert language_fixtures.letters(written) == (517, 60), language_fixtures.letters(written)
    language_fixtures.assert_hint("5 as written", written, None)
    (directory / "lang-5-table-cells.docx").write_bytes(data)

    (directory / "lang-6-two-pictures.docx").write_bytes(
        _language_package(texts + _figure(1) + p("Second figure") + _figure(2), figures=2))
    (directory / "lang-7-no-picture.docx").write_bytes(package(texts))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory")
    parser.add_argument("--listener", default=DEFAULT_LISTENER)
    parser.add_argument("--sentinel", default="/nonexistent/sentinel.txt")
    arguments = parser.parse_args()
    directory = Path(arguments.directory)
    directory.mkdir(parents=True, exist_ok=False)
    structure(directory / "structure.docx", arguments.listener)
    (directory / "structure.expected.md").write_text(STRUCTURE_BODY, encoding="utf-8")
    (directory / "structure.expected.json").write_text(
        json.dumps(STRUCTURE_EXPECTED, ensure_ascii=False, indent=2), encoding="utf-8")
    pictures(directory / "pictures.docx", arguments.listener)
    pictures(directory / "pictures-only.docx", arguments.listener, only=True)
    escaping(directory / "escaping.docx")
    escaping(directory / "escaping-twin.docx", twin=True)
    no_content(directory / "no-content.docx")
    link_targets(directory / "link-targets.docx")
    link_targets(directory / "link-targets-twin.docx", twin=True)
    vocabulary_fixtures(directory)
    field_fixtures(directory)
    footnote_collision(directory / "ac15-footnotes.docx")
    language_docs(directory)
    expectations = {"refusals": refusals(directory, arguments.listener),
                    "hostile": hostile(directory, arguments.listener, arguments.sentinel),
                    "bounded": bounded(directory)}
    (directory / "expectations.json").write_text(json.dumps(expectations, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
