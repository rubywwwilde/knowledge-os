"""Hand-written invented PPTX decks and hostile packages, built with the standard library only.

Every deck is fictional. A picture's expected value exists only in its pixels, drawn from a
built-in bitmap digit font. ZIP timestamps are fixed, so the same call gives the same bytes.

Usage as a script: `pptx_fixtures.py OUTPUT_DIRECTORY` writes the decks used by the acceptance
checks and prints one `name sha256` line for each.
"""

import hashlib
import re
import struct
import sys
import warnings
import zipfile
import zlib
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
NS_A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
NS_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
NS_CX = "http://schemas.microsoft.com/office/drawing/2014/chartex"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
STRICT = "http://purl.oclc.org/ooxml/"
MAIN_CT = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
MACRO_CT = "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml"
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
ROOT_NS = (f'xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}" xmlns:mc="{NS_MC}" '
           f'xmlns:a14="{NS_A14}" xmlns:p14="{NS_P14}"')
CFB = bytes.fromhex("d0cf11e0a1b11ae1")

KAZAKH = "әғқңөұүһі"


# -- ZIP -----------------------------------------------------------------------------------


def zip_bytes(parts, *, store=(), flags=None):
    """Write `(name, bytes)` pairs in order, with fixed timestamps; duplicate names are allowed."""
    buffer = BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, content in parts:
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_STORED if name in store else zipfile.ZIP_DEFLATED
                info.external_attr = 0o600 << 16
                archive.writestr(info, content)
    data = buffer.getvalue()
    for name, bits in (flags or {}).items():
        data = _patch_header(data, name, {"flag": bits})
    return data


def _patch_header(data, name, change):
    """Set general-purpose flag bits on a member's local and central headers."""
    raw = bytearray(data)
    key = name.encode()
    for signature, header, length_at, flag_at in ((b"PK\x03\x04", 30, 26, 6), (b"PK\x01\x02", 46, 28, 8)):
        position = 0
        while (position := raw.find(signature, position)) >= 0:
            name_length = int.from_bytes(raw[position + length_at:position + length_at + 2], "little")
            if bytes(raw[position + header:position + header + name_length]) == key:
                raw[position + flag_at] |= change["flag"]
            position += 4
    return bytes(raw)


def declare_size(data, name, declared):
    """Overwrite a member's uncompressed size in its local and central headers (a lying archive)."""
    raw = bytearray(data)
    key = name.encode()
    patched = 0
    for signature, header, length_at, size_at in ((b"PK\x03\x04", 30, 26, 22), (b"PK\x01\x02", 46, 28, 24)):
        position = 0
        while (position := raw.find(signature, position)) >= 0:
            name_length = int.from_bytes(raw[position + length_at:position + length_at + 2], "little")
            if bytes(raw[position + header:position + header + name_length]) == key:
                raw[position + size_at:position + size_at + 4] = struct.pack("<I", declared)
                patched += 1
            position += 4
    assert patched == 2
    return bytes(raw)


# -- XML pieces ----------------------------------------------------------------------------


def xml_text(text):
    """Escape text for an element, writing a carriage return as a character reference so a parser keeps it."""
    return escape(text).replace("\r", "&#13;")


def run(text, bold=False):
    properties = '<a:rPr b="1"/>' if bold else ""
    return f"<a:r>{properties}<a:t>{xml_text(text)}</a:t></a:r>"


def paragraph(text="", level=None, bullet=None, bold=False):
    """A paragraph; `bullet` is the XML of a bullet element (`<a:buNone/>`, `<a:buChar char="-"/>`, ...)."""
    attributes = f' lvl="{level}"' if level is not None else ""
    props = f"<a:pPr{attributes}>{bullet}</a:pPr>" if bullet else (f"<a:pPr{attributes}/>" if attributes else "")
    pieces = text.split("\n")
    body = "<a:br/>".join(run(piece, bold) if piece else "" for piece in pieces)
    return f"<a:p>{props}{body}</a:p>"


BU_CHAR = '<a:buChar char="•"/>'
BU_NONE = "<a:buNone/>"


def bu_number(start):
    return f'<a:buAutoNum type="arabicPeriod" startAt="{start}"/>'


def text_body(paragraphs, list_style=""):
    return f"<p:txBody><a:bodyPr/><a:lstStyle>{list_style}</a:lstStyle>" + "".join(paragraphs) + "</p:txBody>"


def shape(identifier, name, paragraphs=None, *, ph=None, box=False, size=None, fill=None, extra="", list_style=""):
    holder = f"<p:ph {ph}/>" if ph else ""
    transform = f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{size[0]}" cy="{size[1]}"/></a:xfrm>' if size else ""
    body = text_body(paragraphs, list_style) if paragraphs is not None else ""
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{identifier}" name={quoteattr(name)}/>'
            f'<p:cNvSpPr{" txBox=\"1\"" if box else ""}/><p:nvPr>{holder}</p:nvPr></p:nvSpPr>'
            f'<p:spPr>{transform}{fill or ""}</p:spPr>{body}{extra}</p:sp>')


def title(identifier, text, kind="title"):
    return shape(identifier, "Title", [paragraph(text)], ph=f'type="{kind}"')


def graphic(identifier, uri, inner, name="Frame"):
    return (f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{identifier}" name={quoteattr(name)}/>'
            f'<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="0" y="0"/>'
            f'<a:ext cx="100" cy="100"/></p:xfrm><a:graphic><a:graphicData uri="{uri}">{inner}</a:graphicData>'
            f'</a:graphic></p:graphicFrame>')


def cell(text="", attributes="", properties=""):
    return f"<a:tc{attributes}>{text_body_a([paragraph(text)] if text else [])}{properties}</a:tc>"


def text_body_a(paragraphs):
    return "<a:txBody><a:bodyPr/><a:lstStyle/>" + "".join(paragraphs or ["<a:p/>"]) + "</a:txBody>"


def table(rows, identifier=20):
    body = "".join("<a:tr h=\"100\">" + "".join(cells) + "</a:tr>" for cells in rows)
    return graphic(identifier, "http://schemas.openxmlformats.org/drawingml/2006/table", f"<a:tbl><a:tblPr/><a:tblGrid/>{body}</a:tbl>", "Table")


def connector(identifier, start, end, tail=False, head=False):
    arrows = (f'<a:headEnd type="triangle"/>' if head else "") + (f'<a:tailEnd type="triangle"/>' if tail else "")
    return (f'<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="{identifier}" name="Connector"/><p:cNvCxnSpPr>'
            f'<a:stCxn id="{start}" idx="0"/><a:endCxn id="{end}" idx="0"/></p:cNvCxnSpPr><p:nvPr/></p:nvCxnSpPr>'
            f'<p:spPr><a:ln>{arrows}</a:ln></p:spPr></p:cxnSp>')


def picture(identifier, rid, *, alt=None, size=(3_000_000, 2_000_000), ph=None, embed=True, media=""):
    description = f" descr={quoteattr(alt)}" if alt else ""
    holder = f"<p:ph {ph}/>" if ph else ""
    transform = (f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{size[0]}" cy="{size[1]}"/></a:xfrm>' if size else "")
    link = f'r:embed="{rid}"' if embed else f'r:link="{rid}"'
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="{identifier}" name="Picture"{description}/><p:cNvPicPr/>'
            f'<p:nvPr>{holder}{media}</p:nvPr></p:nvPicPr><p:blipFill><a:blip {link}/></p:blipFill>'
            f'<p:spPr>{transform}</p:spPr></p:pic>')


def group(identifier, children, ext, child_ext):
    return (f'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="{identifier}" name="Group"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{ext[0]}" cy="{ext[1]}"/><a:chOff x="0" y="0"/>'
            f'<a:chExt cx="{child_ext[0]}" cy="{child_ext[1]}"/></a:xfrm></p:grpSpPr>{children}</p:grpSp>')


def slide_xml(shapes, show=None, background=""):
    attribute = f' show="{show}"' if show is not None else ""
    return (XML_HEAD + f"<p:sld {ROOT_NS}{attribute}><p:cSld>{background}<p:spTree><p:nvGrpSpPr>"
            '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            f"{shapes}</p:spTree></p:cSld></p:sld>").encode()


def notes_xml(paragraphs):
    body = shape(2, "Notes", paragraphs, ph='type="body" idx="1"')
    image = shape(3, "Slide image", None, ph='type="sldImg"')
    return (XML_HEAD + f"<p:notes {ROOT_NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id=\"1\" name=\"\"/>"
            f"<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{image}{body}</p:spTree></p:cSld></p:notes>").encode()


def rels_xml(relationships):
    rows = "".join(
        f'<Relationship Id="{rid}" Type="{kind}" Target={quoteattr(target)}'
        f'{" TargetMode=\"External\"" if external else ""}/>' for rid, kind, target, external in relationships)
    return (XML_HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{rows}</Relationships>").encode()


def content_types(overrides, defaults=None):
    defaults = defaults or {"rels": "application/vnd.openxmlformats-package.relationships+xml",
                            "xml": "application/xml", "png": "image/png", "emf": "image/x-emf"}
    rows = "".join(f'<Default Extension="{e}" ContentType="{c}"/>' for e, c in defaults.items())
    rows += "".join(f'<Override PartName="{p}" ContentType="{c}"/>' for p, c in overrides.items())
    return (XML_HEAD + f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{rows}</Types>').encode()


# -- charts and SmartArt -------------------------------------------------------------------


def _cache(kind, values, count):
    points = "".join(f'<c:pt idx="{i}"><c:v>{xml_text(v)}</c:v></c:pt>' for i, v in values.items())
    return f'<c:{kind}Cache><c:ptCount val="{count}"/>{points}</c:{kind}Cache>' if kind != "num" else (
        f'<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="{count}"/>{points}</c:numCache>')


def _ref(kind, values, count):
    return f"<c:{kind}Ref><c:f>Sheet1!A1</c:f>{_cache(kind, values, count)}</c:{kind}Ref>"


def _title(text):
    return f"<c:title><c:tx><c:rich><a:bodyPr/><a:p><a:r><a:t>{xml_text(text)}</a:t></a:r></a:p></c:rich></c:tx></c:title>"


def column_chart_xml(descending=False):
    months = {0: "Наурыз", 1: "Сәуір", 2: "Мамыр", 3: "Маусым"}
    years = {0: "2025", 2: "2026"}  # an outer label is stored only at the first point of its group
    order = (lambda level: list(reversed(level.items()))) if descending else (lambda level: list(level.items()))
    levels = "".join(
        "<c:lvl>" + "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in order(level)) + "</c:lvl>"
        for level in (months, years))
    categories = ('<c:multiLvlStrRef><c:f>Sheet1!A2:B5</c:f><c:multiLvlStrCache><c:ptCount val="4"/>'
                  f"{levels}</c:multiLvlStrCache></c:multiLvlStrRef>")
    series = [("North pier", {0: "14", 1: "22", 3: "31"}), ("South pier", {0: "9", 1: "11", 2: "12", 3: "15"})]
    rows = ""
    for index, (name, values) in enumerate(series):
        rows += (f'<c:ser><c:idx val="{index}"/><c:order val="{index}"/><c:tx>{_ref("str", {0: name}, 1)}</c:tx>'
                 f'<c:cat>{categories}</c:cat><c:val>{_ref("num", values, 4)}</c:val></c:ser>')
    return (XML_HEAD + f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart>{_title("Visits by pier")}'
            f'<c:plotArea><c:barChart><c:barDir val="col"/>{rows}</c:barChart>'
            f'<c:catAx>{_title("Month")}</c:catAx><c:valAx>{_title("Visits")}</c:valAx></c:plotArea></c:chart>'
            "</c:chartSpace>").encode()


def scatter_chart_xml():
    series = ('<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:v>Run A</c:v></c:tx>'
              f'<c:xVal>{_ref("num", {0: "1", 1: "2", 2: "3"}, 3)}</c:xVal>'
              f'<c:yVal>{_ref("num", {0: "2.5", 1: "3.1", 2: "4.0"}, 3)}</c:yVal></c:ser>')
    return (XML_HEAD + f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart><c:plotArea>'
            f"<c:scatterChart>{series}</c:scatterChart></c:plotArea></c:chart></c:chartSpace>").encode()


def smartart_data_xml():
    def node(identifier, text):
        return f'<dgm:pt modelId="{identifier}"><dgm:t><a:bodyPr/><a:p><a:r><a:t>{text}</a:t></a:r></a:p></dgm:t></dgm:pt>'

    def link(identifier, source, target, order):
        return f'<dgm:cxn modelId="{identifier}" srcId="{source}" destId="{target}" srcOrd="{order}" destOrd="0"/>'

    points = ('<dgm:pt modelId="doc" type="doc"/>' + node("a", "Build") + node("b", "Plan") + node("c", "Test")
              + node("d", "Design") + '<dgm:pt modelId="x" type="pres"/>')
    links = link("1", "doc", "b", 0) + link("2", "doc", "a", 1) + link("3", "doc", "c", 2) + link("4", "b", "d", 0)
    return (XML_HEAD + f'<dgm:dataModel xmlns:dgm="{NS_DGM}" xmlns:a="{NS_A}"><dgm:ptLst>{points}</dgm:ptLst>'
            f"<dgm:cxnLst>{links}</dgm:cxnLst></dgm:dataModel>").encode()


def hostile_deck(value):
    """One slide holding `value` in every native place, then a closing slide that must survive it.

    Places: the title, a plain paragraph (on a second line), a list item, notes, a table cell, a chart title,
    an axis title, a chart category, a series name, both ends of a relation, a SmartArt node and alt text.
    """
    deck = DeckBuilder()
    deck.standard_layouts()
    series = (f'<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:v>{xml_text(value)}</c:v></c:tx>'
              f'<c:cat>{_ref("str", {0: value}, 1)}</c:cat><c:val>{_ref("num", {0: value}, 1)}</c:val></c:ser>')
    scatter = (f'<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:v>R</c:v></c:tx>'
               f'<c:xVal>{_ref("num", {0: value}, 1)}</c:xVal><c:yVal>{_ref("num", {0: value}, 1)}</c:yVal></c:ser>')
    chart = (XML_HEAD + f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart>{_title(value)}<c:plotArea>'
             f'<c:barChart><c:barDir val="col"/>{series}</c:barChart><c:catAx>{_title(value)}</c:catAx></c:plotArea>'
             "</c:chart></c:chartSpace>").encode()
    node = (f'<dgm:pt modelId="n"><dgm:t><a:bodyPr/><a:p><a:r><a:t>{xml_text(value)}</a:t></a:r></a:p></dgm:t></dgm:pt>')
    data = (XML_HEAD + f'<dgm:dataModel xmlns:dgm="{NS_DGM}" xmlns:a="{NS_A}"><dgm:ptLst><dgm:pt modelId="doc" type="doc"/>'
            f'{node}</dgm:ptLst><dgm:cxnLst><dgm:cxn modelId="1" srcId="doc" destId="n" srcOrd="0"/></dgm:cxnLst>'
            "</dgm:dataModel>").encode()
    deck.part("ppt/charts/chart1.xml", chart, "application/vnd.openxmlformats-officedocument.drawingml.chart+xml")
    deck.part("ppt/charts/chart2.xml", chart_space(f"<c:scatterChart>{scatter}</c:scatterChart>"),
              "application/vnd.openxmlformats-officedocument.drawingml.chart+xml")
    deck.part("ppt/diagrams/data1.xml", data, "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml")
    deck.part("ppt/media/image1.png", digits_png("12"))
    shapes = (
        title(2, value)
        + shape(3, "Plain", [paragraph("first\n" + value, bullet=BU_NONE)], box=True)
        + shape(4, "List", [paragraph("lead", bullet=BU_CHAR), paragraph(value, bullet=BU_CHAR)], box=True)
        + table([[cell(value)]], 5)
        + graphic(6, "http://schemas.openxmlformats.org/drawingml/2006/chart", f'<c:chart xmlns:c="{NS_C}" r:id="rIdChart"/>')
        + graphic(9, "http://schemas.openxmlformats.org/drawingml/2006/chart", f'<c:chart xmlns:c="{NS_C}" r:id="rIdScatter"/>')
        + shape(10, "From", [paragraph(value)]) + shape(11, "To", [paragraph(value)]) + connector(12, 10, 11, tail=True)
        + graphic(7, "http://schemas.openxmlformats.org/drawingml/2006/diagram",
                  f'<dgm:relIds xmlns:dgm="{NS_DGM}" r:dm="rIdData"/>')
        + picture(8, "rIdImg", alt=value))
    deck.slide(shapes, notes=[paragraph(value)], relationships=[
        ("rIdChart", f"{REL}/chart", "../charts/chart1.xml", False),
        ("rIdScatter", f"{REL}/chart", "../charts/chart2.xml", False),
        ("rIdData", f"{REL}/diagramData", "../diagrams/data1.xml", False),
        ("rIdImg", f"{REL}/image", "../media/image1.png", False)])
    deck.slide(title(2, "After the hostile slide") + shape(3, "Closing", [paragraph("closing words")], box=True))
    return deck.build()


def chart_space(plot):
    return (XML_HEAD + f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart><c:plotArea>{plot}'
            "</c:plotArea></c:chart></c:chartSpace>").encode()


# Strings that break a line, for the single-line places (the parser keeps a carriage return only as a reference).
LINE_BREAK_STRINGS = ["7\n# head\n- item", "7\r\n> quote", "7\r1. item", "7\tb"]

HOSTILE_STRINGS = ["<!-- open", "<div>", "```", "~~~", "> quote", "# head", "---", "===", "1. item", "2) item",
                   "- item", "+ item", "    text", "\ttext", "[link](http://example.invalid)", "[[wiki]]",
                   "![x](http://example.invalid/x.png)", "^blockid", "$x$", "*em*", "a | b", "&amp;", "\\"]


# -- pictures ------------------------------------------------------------------------------

_FONT = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
}


def digits_png(text, scale=14):
    """Draw `text` (digits) in black on white as an 8-bit grayscale PNG."""
    grid = []
    for line in range(7):
        bits = [0]
        for character in text:
            bits.extend(int(bit) for bit in _FONT[character][line])
            bits.append(0)
        grid.append(bits)
    columns = len(grid[0])
    width, height = columns * scale, 9 * scale
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        row = grid[y // scale - 1] if 1 <= y // scale <= 7 else None
        for x in range(width):
            raw.append(0 if row is not None and row[x // scale] else 255)

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


# -- the deck builder ----------------------------------------------------------------------


class DeckBuilder:
    def __init__(self, *, strict=False, main_type=MAIN_CT, slide_size=(9_144_000, 6_858_000)):
        self.strict = strict
        self.main_type = main_type
        self.slide_size = slide_size
        self.slides = []
        self.parts = {}
        self.overrides = {}
        self.defaults = None
        self.default_text_style = ""

    def part(self, name, content, content_type=None):
        self.parts[name] = content if isinstance(content, bytes) else content.encode()
        if content_type:
            self.overrides["/" + name] = content_type

    def slide(self, shapes, *, relationships=(), show=None, notes=None, background="", raw=None, layout=True):
        number = len(self.slides) + 1
        rels = list(relationships)
        if layout:
            rels.append(("rIdLayout", f"{REL}/slideLayout", "../slideLayouts/slideLayout1.xml", False))
        if notes is not None:
            self.part(f"ppt/notesSlides/notesSlide{number}.xml", notes_xml(notes),
                      "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml")
            rels.append(("rIdNotes", f"{REL}/notesSlide", f"../notesSlides/notesSlide{number}.xml", False))
        self.part(f"ppt/slides/slide{number}.xml", raw if raw is not None else slide_xml(shapes, show, background),
                  "application/vnd.openxmlformats-officedocument.presentationml.slide+xml")
        self.part(f"ppt/slides/_rels/slide{number}.xml.rels", rels_xml(rels))
        self.slides.append(number)
        return number

    def build_parts(self):
        ns = NS_P.replace("http://schemas.openxmlformats.org/", STRICT) if self.strict else NS_P
        office = REL.replace("http://schemas.openxmlformats.org/", STRICT) if self.strict else REL
        parts = dict(self.parts)
        entries = "".join(f'<p:sldId id="{256 + n}" r:id="rId{n}"/>' for n in self.slides)
        listed = f"<p:sldIdLst>{entries}</p:sldIdLst>" if self.slides else ""
        size = f'<p:sldSz cx="{self.slide_size[0]}" cy="{self.slide_size[1]}"/>'
        parts["ppt/presentation.xml"] = (XML_HEAD + f'<p:presentation xmlns:p="{ns}" xmlns:r="{NS_R}" xmlns:a="{NS_A}">'
                                         f"{listed}{size}{self.default_text_style}</p:presentation>").encode()
        slide_rels = [(f"rId{n}", f"{office}/slide", f"slides/slide{n}.xml", False) for n in self.slides]
        parts["ppt/_rels/presentation.xml.rels"] = rels_xml(slide_rels)
        parts["_rels/.rels"] = rels_xml([("rId1", f"{office}/officeDocument", "ppt/presentation.xml", False)])
        overrides = {"/ppt/presentation.xml": self.main_type, **self.overrides}
        parts["[Content_Types].xml"] = content_types(overrides, self.defaults)
        return parts

    def build(self, **zip_options):
        parts = self.build_parts()
        order = ["[Content_Types].xml", "_rels/.rels", *sorted(n for n in parts if n not in ("[Content_Types].xml", "_rels/.rels"))]
        return zip_bytes([(name, parts[name]) for name in order], **zip_options)

    def standard_layouts(self):
        """A layout and master with prompt text and a picture placeholder size, as real decks carry."""
        prompt = shape(2, "Title", [paragraph("Click to add title")], ph='type="title"', size=(8_000_000, 900_000))
        picture_slot = shape(3, "Picture", [paragraph("Click icon to add picture")], ph='type="pic" idx="13"',
                             size=(4_000_000, 3_000_000))
        layout = (XML_HEAD + f'<p:sldLayout {ROOT_NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
                  f"<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{prompt}{picture_slot}</p:spTree></p:cSld>"
                  "</p:sldLayout>")
        levels = "".join(f"<a:lvl{n}pPr>{BU_CHAR}</a:lvl{n}pPr>" for n in (1, 2, 3))
        styles = (f"<p:txStyles><p:titleStyle><a:lvl1pPr>{BU_NONE}</a:lvl1pPr></p:titleStyle>"
                  f"<p:bodyStyle>{levels}</p:bodyStyle><p:otherStyle><a:lvl1pPr/></p:otherStyle></p:txStyles>")
        master = (XML_HEAD + f'<p:sldMaster {ROOT_NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
                  f"<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{prompt}</p:spTree></p:cSld>{styles}</p:sldMaster>")
        self.part("ppt/slideLayouts/slideLayout1.xml", layout,
                  "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml")
        self.part("ppt/slideLayouts/_rels/slideLayout1.xml.rels",
                  rels_xml([("rId1", f"{REL}/slideMaster", "../slideMasters/slideMaster1.xml", False)]))
        self.part("ppt/slideMasters/slideMaster1.xml", master,
                  "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml")


# -- the decks -----------------------------------------------------------------------------


def alternate(choice, fallback, requires="a14"):
    return (f'<mc:AlternateContent><mc:Choice Requires="{requires}">{choice}</mc:Choice>'
            f"<mc:Fallback>{fallback}</mc:Fallback></mc:AlternateContent>")


def main_deck():
    """Ten slides: titles, nested bullets, a table, two charts, relations, SmartArt, an equation, a
    waterfall chart, a hidden slide, speaker notes, layout prompt text and a footer placeholder."""
    deck = DeckBuilder()
    deck.standard_layouts()
    chart_type = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
    deck.part("ppt/charts/chart1.xml", column_chart_xml(), chart_type)
    deck.part("ppt/charts/chart2.xml", scatter_chart_xml(), chart_type)
    deck.part("ppt/diagrams/data1.xml", smartart_data_xml(),
              "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml")
    # 1: title and subtitle, the title on two lines
    deck.slide(title(2, "Harbor Visits\nAnnual Review", "ctrTitle")
               + shape(3, "Subtitle", [paragraph("Prepared for the fictional Quay Board")], ph='type="subTitle" idx="1"'))
    # 2: nested bullets, a text box after the body, a footer placeholder
    deck.slide(title(2, f"Порты және {KAZAKH}")
               + shape(3, "Body", [paragraph("Piers", 0), paragraph("North pier", 1), paragraph("South pier", 1),
                                    paragraph("Boats", 0)], ph='idx="1"')
               + shape(4, "Note box", [paragraph("Closing remark")], box=True)
               + shape(5, "Footer", [paragraph("Fictional Quay Board")], ph='type="ftr" idx="11"')
               + shape(6, "Status box", [paragraph("Status: green", bullet=BU_NONE, bold=True),
                                          paragraph("Next review in May", bullet=BU_NONE)], box=True)
               + shape(7, "Steps box", [paragraph("First step", bullet=bu_number(3)),
                                         paragraph("Second step", bullet=bu_number(3)),
                                         paragraph("a detail", 1, bullet=BU_CHAR),
                                         paragraph("Third step", bullet=bu_number(3))], box=True))
    # 3: a table with a merged cell, a pipe and a line break in cells
    deck.slide(title(2, "Fleet table") + table([
        [cell("Boat"), cell("Crew"), cell("Қала")],
        [cell("Gull", ' gridSpan="2"'), cell("", ' hMerge="1"'), cell("a|b")],
        [cell("Heron\nsecond"), cell("4"), cell("back\\slash")],
    ]))
    # 4: a column chart with a title and a sparse cache, with speaker notes
    deck.slide(title(2, "Visits per month") + graphic(3, "http://schemas.openxmlformats.org/drawingml/2006/chart", f'<c:chart xmlns:c="{NS_C}" r:id="rIdChart"/>', "Chart"),
               relationships=[("rIdChart", f"{REL}/chart", "../charts/chart1.xml", False)],
               notes=[paragraph("Mention the south pier."), paragraph(f"Әріптер: {KAZAKH}")])
    # 5: a scatter chart
    deck.slide(title(2, "Runs") + graphic(3, "http://schemas.openxmlformats.org/drawingml/2006/chart", f'<c:chart xmlns:c="{NS_C}" r:id="rIdChart"/>', "Chart"),
               relationships=[("rIdChart", f"{REL}/chart", "../charts/chart2.xml", False)])
    # 6: three boxes joined by two connectors, and one box drawn without text
    deck.slide(title(2, "Flow")
               + shape(10, "A", [paragraph("Report")]) + shape(11, "B", [paragraph("Inspect")])
               + shape(12, "C", [paragraph("Fix")]) + shape(13, "Empty box", [], size=(100, 100))
               + connector(14, 10, 11, tail=True) + connector(15, 11, 12))
    # 7: SmartArt whose srcOrd differs from the point order
    deck.slide(title(2, "Plan") + graphic(
        3, "http://schemas.openxmlformats.org/drawingml/2006/diagram", f'<dgm:relIds xmlns:dgm="{NS_DGM}" r:dm="rIdData"/>', "Diagram"),
        relationships=[("rIdData", f"{REL}/diagramData", "../diagrams/data1.xml", False)])
    # 8: an inline equation and a waterfall chart, each with a fallback that must not be read
    equation = alternate(
        shape(2, "Equation box", [f'<a:p>{run("Energy relation")}<a14:m/></a:p>']),
        shape(2, "Equation picture", [paragraph("Equation image fallback text")]))
    waterfall = alternate(
        graphic(3, NS_CX, f'<cx:chart xmlns:cx="{NS_CX}" r:id="rIdNone"/>', "Waterfall"),
        shape(3, "Fallback", [paragraph("This chart isn't available in your version of PowerPoint.")]), "cx1")
    deck.slide(title(4, "Formulas") + equation + waterfall)
    # 9: a hidden slide
    deck.slide(title(2, "Hidden planning") + shape(3, "Body", [paragraph("Do not show this slide")], ph='idx="1"'),
               show="false")
    # 10: closing slide with notes
    deck.slide(title(2, "Thank you") + shape(3, "Body", [paragraph("Questions welcome")], ph='idx="1"'),
               notes=[paragraph("Thank the crew.")])
    return deck.build()


MAIN_EXPECTED = {
    "slides": 10, "hidden": 1, "notes": 2, "tables": 1, "charts": 2, "charts_unread": 1, "relations": 2,
    "connectors_unattached": 0, "smartart": 1, "equations": 1, "ink": 0, "pictures": 0, "model_read": 0,
    "visual_unread": 0, "decorative": 0, "duplicate": 0, "linked": 0, "media": 0, "objects": 0, "fills": 0,
    "drawn_unread": 1, "other_unread": 0, "boilerplate": 1, "comments": 0,
}


def altered_main_deck():
    """The main deck with one slide text changed (same length)."""
    return main_deck_with("Questions welcome", "Questions welcomf")


def main_deck_with(old, new):
    data = main_deck()
    parts = []
    with zipfile.ZipFile(BytesIO(data)) as archive:
        for info in archive.infolist():
            content = archive.read(info)
            parts.append((info.filename, content.replace(old.encode(), new.encode())))
    return zip_bytes(parts)


PICTURE_DIGITS = ("4271", "9035")
ICON_DIGITS = "1"


def picture_deck(*, port=9, many=0):
    """Pictures for the page model: two readable ones, repeats, decorative ones, an EMF, a linked
    picture, a video with a poster frame and a picture fill. `many` instead builds that many slides
    with one distinct qualifying picture each."""
    deck = DeckBuilder()
    deck.standard_layouts()
    if many:
        for index in range(many):
            digits = f"{1000 + index * 37:04d}"
            deck.part(f"ppt/media/image{index + 1}.png", digits_png(digits))
            deck.slide(title(2, f"Slide {index + 1}") + picture(3, "rIdImg", alt=None),
                       relationships=[("rIdImg", f"{REL}/image", f"../media/image{index + 1}.png", False)])
        return deck.build()
    deck.part("ppt/media/image1.png", digits_png(PICTURE_DIGITS[0]))
    deck.part("ppt/media/image2.png", digits_png(PICTURE_DIGITS[1]))
    deck.part("ppt/media/image3.png", digits_png(ICON_DIGITS))
    deck.part("ppt/media/image4.emf", b"\x01\x00\x00\x00fictional-emf-bytes")
    deck.part("ppt/media/poster.png", digits_png("5555"))
    deck.part("ppt/media/clip.mp4", b"fictional video bytes", "video/mp4")
    image = f"{REL}/image"
    first = title(2, "Pictures") + picture(3, "rId1", alt="Tide gauge at the north pier")
    first += picture(5, "rId3", size=(254_000, 254_000))
    first += group(6, picture(7, "rId3", size=(2_000_000, 2_000_000)), (200_000, 200_000), (2_000_000, 2_000_000))
    deck.slide(first, relationships=[("rId1", image, "../media/image1.png", False),
                                     ("rId3", image, "../media/image3.png", False)])
    video = '<a:videoFile r:link="rIdVideo"/>'
    second = title(2, "More pictures") + picture(3, "rId2", ph='type="pic" idx="13"', size=None)
    second += picture(4, "rId1")
    second += picture(5, "rId4")
    second += picture(6, "rIdLinked", embed=False)
    second += picture(7, "rId5", media=video)
    second += shape(8, "Filled", [paragraph("Filled box")], fill='<a:blipFill><a:blip r:embed="rId1"/></a:blipFill>')
    deck.slide(second, relationships=[("rId1", image, "../media/image1.png", False),
                                      ("rId2", image, "../media/image2.png", False),
                                      ("rId4", image, "../media/image4.emf", False),
                                      ("rIdLinked", image, f"http://127.0.0.1:{port}/linked.png", True),
                                      ("rId5", image, "../media/poster.png", False),
                                      ("rIdVideo", f"{REL}/video", "../media/clip.mp4", False)])
    deck.slide(title(2, "Closing") + shape(3, "Body", [paragraph("No pictures here")], ph='idx="1"'))
    return deck.build()


# Pictures: 1 (read), 2-3 (decorative), 4 (read), 5 (repeat), 6 (EMF), 7 (linked); the video is not numbered.
PICTURE_EXPECTED = {"pictures": 7, "model_read": 2, "decorative": 2, "duplicate": 1, "linked": 1, "media": 1,
                    "fills": 1, "visual_unread": 1}


# -- inputs that are not readable decks (AC-6) -------------------------------------------


def docx_bytes():
    parts = [("[Content_Types].xml", content_types({"/word/document.xml":
              "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"})),
             ("_rels/.rels", rels_xml([("rId1", f"{REL}/officeDocument", "word/document.xml", False)])),
             ("word/document.xml", XML_HEAD + "<w:document xmlns:w=\"urn:w\"/>")]
    return zip_bytes([(n, c if isinstance(c, bytes) else c.encode()) for n, c in parts])


def plain_zip():
    return zip_bytes([("notes.txt", b"just a file")])


def cfb(encrypted):
    names = ["EncryptionInfo", "EncryptedPackage"] if encrypted else ["WordDocument", "1Table"]
    return CFB + b"\0" * 504 + b"".join(n.encode("utf-16-le").ljust(64, b"\0") + b"\0" * 64 for n in names)


def pk_without_directory():
    return b"PK\x03\x04" + b"\0" * 60


def duplicate_names():
    deck = DeckBuilder()
    deck.standard_layouts()
    deck.slide(title(2, "One"))
    parts = deck.build_parts()
    members = [(n, c) for n, c in parts.items()] + [("PPT/slides/slide1.xml", parts["ppt/slides/slide1.xml"])]
    return zip_bytes(members)


def strict_deck():
    deck = DeckBuilder(strict=True)
    deck.slide(title(2, "Strict"), layout=False)
    return deck.build()


def no_slides_deck():
    return DeckBuilder().build()


def cut_slide_deck():
    deck = DeckBuilder()
    deck.slide("", raw=slide_xml(title(2, "Cut off"))[:-40], layout=False)
    return deck.build()


def outside_target_deck():
    deck = DeckBuilder()
    deck.slide(title(2, "Outside"), relationships=[("rIdX", f"{REL}/image", "../../../../etc/outside.png", False)],
               layout=False)
    return deck.build()


# -- hostile decks (AC-7) ----------------------------------------------------------------


def _with_slide(raw, **options):
    deck = DeckBuilder(**options)
    deck.slide("", raw=raw, layout=False)
    return deck


def declared_size_deck():
    """Deck 1: a slide part declaring 512 MiB in under 1 MiB."""
    deck = _with_slide(slide_xml(title(2, "Big")))
    return declare_size(deck.build(), "ppt/slides/slide1.xml", 512 * 1024 * 1024)


def ratio_deck():
    """Deck 2: a 2 MiB slide part compressed more than 200:1."""
    pad = b"<!--" + b"a" * (2 * 1024 * 1024) + b"-->"
    return _with_slide(slide_xml(title(2, "Ratio")).replace(b"<p:cSld>", b"<p:cSld>" + pad)).build()


def members_deck():
    """Deck 3: 10,001 members."""
    deck = _with_slide(slide_xml(title(2, "Many")))
    parts = deck.build_parts()
    members = list(parts.items()) + [(f"ppt/extra/part{i}.bin", b"x") for i in range(10_001 - len(parts))]
    return zip_bytes(members)


def xml_bytes_deck(parts_count=17):
    """Deck 4: 17 slide parts of just under 8 MiB each, each passing the ratio, 136 MiB in all."""
    deck = DeckBuilder()
    for index in range(parts_count):
        junk = hashlib.sha256(str(index).encode()).digest() * 2000
        deck.slide("", raw=XML_HEAD.encode() + junk, layout=False)
    data = zip_bytes(list(deck.build_parts().items()), store=tuple(f"ppt/slides/slide{i + 1}.xml" for i in range(parts_count)))
    for index in range(parts_count):
        data = declare_size(data, f"ppt/slides/slide{index + 1}.xml", 8 * 1024 * 1024 - 1)
    return data


def slides_deck():
    """Deck 5: 2,001 slides (no slide parts are needed, the list is refused first)."""
    deck = DeckBuilder()
    tiny = slide_xml("")
    for _ in range(2001):
        deck.slide("", raw=tiny, layout=False)
    return deck.build()


def depth_deck():
    """Deck 6: 17 nested groups."""
    inner = shape(100, "Leaf", [paragraph("deep")])
    for level in range(17):
        inner = group(10 + level, inner, (100, 100), (100, 100))
    return _with_slide(slide_xml(inner)).build()


def table_cells_deck():
    """Deck 7: 100,001 table cells."""
    rows = [["<a:tc/>" for _ in range(1000)] for _ in range(100)] + [["<a:tc/>"]]
    return _with_slide(slide_xml(table(rows))).build()


def doctype_deck():
    """Deck 8: a UTF-8 part with a document type declaration and an entity."""
    raw = (XML_HEAD + '<!DOCTYPE p [<!ENTITY e "boom">]>' + slide_xml(title(2, "&e;")).decode().split("\n", 1)[1]).encode()
    return _with_slide(raw).build()


def utf16_deck():
    """Deck 9: a UTF-16 part with a document type declaration."""
    text = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE p [<!ENTITY e "boom">]><p:sld xmlns:p="x"/>'
    return _with_slide(b"\xff\xfe" + text.encode("utf-16-le")).build()


def dense_deck():
    """Deck 10: a dense slide part just under 8 MiB with random attribute values."""
    seed, chunks, size = b"dense", [], 0
    element = '<a:ext x="{}" y="{}"/>'
    counter = 0
    limit = 8 * 1024 * 1024 - 4096
    while size < limit:
        digest = hashlib.sha256(seed + str(counter).encode()).hexdigest()
        text = element.format(digest, digest[::-1])
        chunks.append(text)
        size += len(text)
        counter += 1
    filler = f'<p:sp><p:nvSpPr><p:cNvPr id="9" name="Dense"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr>{"".join(chunks)}</p:spPr></p:sp>'
    return _with_slide(slide_xml(title(2, "Dense") + filler)).build()


def big_text_deck(unit, characters):
    """One text box holding `characters` characters made of `unit`, in a slide part that passes the ratio check."""
    junk = "<!--" + "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(2500)) + "-->"
    text = (unit * (characters // len(unit) + 1))[:characters]
    raw = slide_xml(title(2, "Big") + shape(3, "Big", [paragraph(text, bullet=BU_NONE)], box=True))
    return _with_slide(raw.replace(b"<p:cSld>", b"<p:cSld>" + junk.encode())).build()


def media_ratio_deck():
    """Deck 11: a qualifying picture whose media part compresses at 1,024:1."""
    deck = DeckBuilder()
    deck.part("ppt/media/image1.png", b"\0" * (2 * 1024 * 1024))
    deck.slide(title(2, "Big picture") + picture(3, "rId1"),
               relationships=[("rId1", f"{REL}/image", "../media/image1.png", False)], layout=False)
    return deck.build()


def external_links_deck(port=9):
    """Deck 12: external picture and video links."""
    deck = DeckBuilder()
    shapes = (title(2, "Links") + picture(3, "rIdL", embed=False)
              + picture(4, "rIdP", media='<a:videoFile r:link="rIdV"/>'))
    deck.part("ppt/media/poster.png", digits_png("11"))
    deck.slide(shapes, relationships=[("rIdL", f"{REL}/image", f"http://127.0.0.1:{port}/a.png", True),
                                      ("rIdP", f"{REL}/image", "../media/poster.png", False),
                                      ("rIdV", f"{REL}/video", f"http://127.0.0.1:{port}/b.mp4", True)], layout=False)
    return deck.build()


def macro_deck():
    """Deck 13: a macro-enabled main type with a macro part that must never be inflated."""
    deck = DeckBuilder(main_type=MACRO_CT)
    deck.slide(title(2, "Macro deck") + shape(3, "Body", [paragraph("Plain text")], ph='idx="1"'), layout=False)
    deck.part("ppt/vbaProject.bin", b"\xd0\xcf\x11\xe0" + b"\0" * 5000,
              "application/vnd.ms-office.vbaProject")
    return deck.build()



# -- bounded charts, SmartArt, wrapped shapes and the anchor prefix (AC-12, AC-13, AC-15) ----

CHART_TYPE = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
DATA_TYPE = "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml"
URI_CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
URI_DIAGRAM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"


def chart_deck(chart, *, frames=1, slides=1):
    """One chart part placed in `frames` frames on each of `slides` slides, with a closing slide."""
    deck = DeckBuilder()
    deck.standard_layouts()
    deck.part("ppt/charts/chart1.xml", chart, CHART_TYPE)
    for index in range(slides):
        frames_xml = "".join(graphic(10 + i, URI_CHART, f'<c:chart xmlns:c="{NS_C}" r:id="rIdChart"/>')
                             for i in range(frames))
        deck.slide(title(2, f"Chart slide {index + 1}") + frames_xml,
                   relationships=[("rIdChart", f"{REL}/chart", "../charts/chart1.xml", False)])
    deck.slide(title(2, "After the charts"))
    return deck.build()


def column_series(count, *, points=1, point_count=None, empty=0):
    """`count` series of `points` cached values each (declared `point_count`), then `empty` bare `c:ser`."""
    rows = "".join(
        f'<c:ser><c:idx val="{i}"/><c:order val="{i}"/><c:tx><c:v>S{i}</c:v></c:tx>'
        f'<c:val>{_ref("num", {k: str(k + 1) for k in range(points)}, point_count if point_count is not None else points)}'
        "</c:val></c:ser>" for i in range(count))
    return rows + "<c:ser/>" * empty


def column_chart(series, categories=None, *, with_levels=None):
    """A column chart whose first series carries `categories` (a dict, or a ready `c:cat` body)."""
    cat = ""
    if isinstance(categories, dict):
        cat = f"<c:cat>{_ref('str', categories, len(categories))}</c:cat>"
    elif categories:
        cat = f"<c:cat>{categories}</c:cat>"
    if cat:
        series = series.replace("<c:val>", cat + "<c:val>", 1)
    return chart_space(f'<c:barChart><c:barDir val="col"/>{series}</c:barChart>')


def multilevel(levels, count):
    """A `c:multiLvlStrRef` of `levels` (each a dict idx -> text, inner level first) over `count` categories."""
    body = "".join("<c:lvl>" + "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in level.items())
                   + "</c:lvl>" for level in levels)
    return (f'<c:multiLvlStrRef><c:f>Sheet1!A2:B3</c:f><c:multiLvlStrCache><c:ptCount val="{count}"/>{body}'
            "</c:multiLvlStrCache></c:multiLvlStrRef>")


def empty_series_chart_deck(series=30_000, categories=2000):
    """AC-12 deck 1: one series with one point (declared count 0), then `series` bare `c:ser`, over `categories`
    categories. The declared counts add up to 2,000, so the earlier cost rule let it through."""
    first = (f'<c:ser><c:idx val="0"/><c:order val="0"/><c:cat><c:strRef><c:f>A</c:f><c:strCache>'
             f'<c:ptCount val="{categories}"/><c:pt idx="0"><c:v>a</c:v></c:pt></c:strCache></c:strRef></c:cat>'
             f'<c:val>{_ref("num", {0: "1"}, 0)}</c:val></c:ser>')  # a point, declared count 0: costs nothing before
    return chart_deck(column_chart(first + "<c:ser/>" * series))


def many_series_chart_deck(count):
    """AC-12 deck 2: a chart of `count` series with one point each over 7 categories."""
    return chart_deck(column_chart(column_series(count), {i: f"c{i}" for i in range(7)}))


def gap_series_chart_deck():
    """AC-12 deck 3: three series, the second with a `c:val` cache that has no `c:pt`."""
    series = (column_series(1) + '<c:ser><c:idx val="1"/><c:order val="1"/><c:tx><c:v>Hollow</c:v></c:tx>'
              f'<c:val>{_ref("num", {}, 1)}</c:val></c:ser>' + column_series(1).replace("S0", "S2"))
    return chart_deck(column_chart(series, {0: "Only"}))


def wide_chart_deck():
    """AC-12 deck 4: 60 series of one point (`ptCount` 1) over 100 categories: cost 160, 6,000 value cells."""
    return chart_deck(column_chart(column_series(60), {i: f"c{i}" for i in range(100)}))


def huge_levels_chart_deck(*, frames=20, per_level=80_000, count=1_999):
    """AC-12 deck 5: two category levels of `per_level` points each, `ptCount` `count`, in `frames` frames."""
    levels = [{i: f"L{k}-{i}" for i in range(per_level)} for k in range(2)]
    return chart_deck(column_chart(column_series(1, point_count=1), multilevel(levels, count)), frames=frames)


def level_count_chart_deck(levels):
    """AC-12 deck 6: a multi-level category cache of `levels` levels over 3 categories."""
    body = [{0: f"L{k}", 2: f"M{k}"} for k in range(levels)]
    return chart_deck(column_chart(column_series(1, point_count=3), multilevel(body, 3)))


def descending_levels_deck():
    """AC-12 deck 7: AC-1's column chart with the `c:pt` of its levels in descending `idx` order."""
    return chart_deck(column_chart_xml(descending=True))


def shared_chart_part_deck():
    """AC-12 deck 8: AC-1's column chart part in three frames on two slides."""
    deck = DeckBuilder()
    deck.standard_layouts()
    deck.part("ppt/charts/chart1.xml", column_chart_xml(), CHART_TYPE)
    frame = lambda i: graphic(10 + i, URI_CHART, f'<c:chart xmlns:c="{NS_C}" r:id="rIdChart"/>')
    rel = [("rIdChart", f"{REL}/chart", "../charts/chart1.xml", False)]
    deck.slide(title(2, "First") + frame(0) + frame(1), relationships=rel)
    deck.slide(title(2, "Second") + frame(0), relationships=rel)
    return deck.build()


def smartart_deck(nodes, parent_of=None, *, text="x", texts=None):
    """A SmartArt data part of `nodes` nodes; by default one chain of `parOf` connections (`parent_of(i)`
    names a node's parent). `texts` gives each node's text, else `text`. Returns (deck, data part size)."""
    parent_of = parent_of or (lambda i: i - 1)
    texts = texts or [text] * nodes
    points = '<dgm:pt modelId="doc" type="doc"/>' + "".join(
        f'<dgm:pt modelId="n{i}"><dgm:t><a:bodyPr/><a:p><a:r><a:t>{escape(texts[i])}</a:t></a:r></a:p></dgm:t></dgm:pt>'
        for i in range(nodes))
    links = "".join(
        f'<dgm:cxn modelId="c{i}" srcId="{"doc" if parent_of(i) < 0 else f"n{parent_of(i)}"}" destId="n{i}" srcOrd="0"/>'
        for i in range(nodes))
    data = (XML_HEAD + f'<dgm:dataModel xmlns:dgm="{NS_DGM}" xmlns:a="{NS_A}"><dgm:ptLst>{points}</dgm:ptLst>'
            f"<dgm:cxnLst>{links}</dgm:cxnLst></dgm:dataModel>").encode()
    deck = DeckBuilder()
    deck.standard_layouts()
    deck.part("ppt/diagrams/data1.xml", data, DATA_TYPE)
    deck.slide(title(2, "Smart") + graphic(7, URI_DIAGRAM, f'<dgm:relIds xmlns:dgm="{NS_DGM}" r:dm="rIdData"/>'),
               relationships=[("rIdData", f"{REL}/diagramData", "../diagrams/data1.xml", False)])
    return deck.build(), len(data)


def smartart_chain_deck(nodes):
    """AC-12 decks 9 and 10: a chain of `nodes` nodes, each the child of the one before."""
    return smartart_deck(nodes)[0]


def smartart_text_deck(total=2_000_001, nodes=4):
    """AC-12 deck 11: node texts that total `total` characters in a data part under 8 MiB. The text is a
    stream of hex digests, so the part passes the ratio check."""
    stream = "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(total // 64 + 1))[:total]
    each, extra = divmod(total, nodes)
    cuts = [0]
    for i in range(nodes):
        cuts.append(cuts[-1] + each + (1 if i < extra else 0))
    return smartart_deck(nodes, lambda i: -1, texts=[stream[cuts[i]:cuts[i + 1]] for i in range(nodes)])[0]


def long_label_chart_deck(label=50_000, categories=1_999):
    """AC-12 deck 12: two category levels of one point each at idx 0 (a long outer label, the inner `q`)."""
    levels = [{0: "q"}, {0: "A" * label}]
    return chart_deck(column_chart(column_series(1, point_count=1), multilevel(levels, categories)))


def wrapped_text_deck(wrappers):
    """AC-12 deck 13: a text box wrapped in `wrappers` nested `mc:AlternateContent`, each Choice holding a
    text box and the next wrapper."""
    inner = shape(100, "Box 0", [paragraph("box 0")], box=True)
    for level in range(1, wrappers + 1):
        inner = (f'<mc:AlternateContent><mc:Choice Requires="p14">{shape(100 + level, f"Box {level}", [paragraph(f"box {level}")], box=True)}'
                 f"{inner}</mc:Choice></mc:AlternateContent>")
    deck = DeckBuilder()
    deck.standard_layouts()
    deck.slide(title(2, "Wrapped") + inner)
    return deck.build()


def prefix_token_deck(characters=1_840_000):
    """AC-13 deck 1: one text box of whole tokens `mdfy-pptx-0- mdfy-pptx-1- ...`. Returns (deck, last number)."""
    words, total, number = [], 0, 0
    while total < characters:
        word = f"mdfy-pptx-{number}- "
        words.append(word)
        total += len(word)
        number += 1
    chunks = ["".join(words[i:i + 1000]) for i in range(0, len(words), 1000)]
    deck = DeckBuilder()
    deck.standard_layouts()
    deck.slide(title(2, "Prefix") + shape(3, "Box", [paragraph(c, bullet=BU_NONE) for c in chunks], box=True))
    return deck.build(), number - 1


def near_prefix_deck():
    """AC-13 deck 2: text holding `xmdfy-pptx-0-`, `mdfy-pptx-01-` and `mdfy-pptx-2-`."""
    deck = DeckBuilder()
    deck.slide(title(2, "Near") + shape(3, "Box", [paragraph("xmdfy-pptx-0- mdfy-pptx-01- mdfy-pptx-2-", bullet=BU_NONE)],
                                         box=True), layout=False)
    return deck.build()


def inherited_deck():
    """AC-15 deck: numbered runs, a plain paragraph before a deep item, an empty table, a wrapped Choice, a
    SmartArt frame with no `r:dm`, an inherited placeholder, a nested numbered list that starts at 3, and
    out-of-range `startAt` values."""
    deck = DeckBuilder()
    # a layout whose untyped placeholder idx 1 has no size and no list style, over a master whose `body`
    # placeholder is 20 x 20 pt and bulleted at level 1, while the master's body style says no bullet
    layout_slot = shape(2, "Content", [paragraph("Click to edit")], ph='idx="1"')
    layout = (XML_HEAD + f'<p:sldLayout {ROOT_NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
              f"<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{layout_slot}</p:spTree></p:cSld></p:sldLayout>")
    master_body = shape(2, "Body", [paragraph("Edit")], ph='type="body"', size=(20 * 12700, 20 * 12700),
                        list_style=f"<a:lvl1pPr>{BU_CHAR}</a:lvl1pPr>")
    styles = (f"<p:txStyles><p:titleStyle><a:lvl1pPr>{BU_NONE}</a:lvl1pPr></p:titleStyle>"
              f"<p:bodyStyle><a:lvl1pPr>{BU_NONE}</a:lvl1pPr></p:bodyStyle></p:txStyles>")
    master = (XML_HEAD + f'<p:sldMaster {ROOT_NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
              f"<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{master_body}</p:spTree></p:cSld>{styles}</p:sldMaster>")
    deck.part("ppt/slideLayouts/slideLayout1.xml", layout,
              "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml")
    deck.part("ppt/slideLayouts/_rels/slideLayout1.xml.rels",
              rels_xml([("rId1", f"{REL}/slideMaster", "../slideMasters/slideMaster1.xml", False)]))
    deck.part("ppt/slideMasters/slideMaster1.xml", master,
              "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml")
    deck.part("ppt/media/image1.png", digits_png("12"))
    nested = shape(3, "Nested", [paragraph("Nine", 0, bu_number(9)), paragraph("child one", 1, BU_CHAR),
                                 paragraph("Ten", 0, bu_number(9)), paragraph("child two", 1, BU_CHAR),
                                 paragraph("Eleven", 0, bu_number(9))], box=True)
    deep = shape(4, "Deep", [paragraph("A plain paragraph", bullet=BU_NONE), paragraph("Deep item", 2, BU_CHAR)], box=True)
    empty_table = graphic(5, "http://schemas.openxmlformats.org/drawingml/2006/table",
                          '<a:tbl><a:tblPr/><a:tblGrid/><a:tr h="100"/><a:tr h="100"/></a:tbl>', "Table")
    wrapped = alternate(
        shape(6, "Choice words", [paragraph("Choice words")], box=True)
        + shape(7, "More words", [paragraph("More words")], box=True)
        + '<x1:odd xmlns:x1="urn:example:one"/><x2:odd xmlns:x2="urn:example:two"/>',
        shape(8, "Fallback", [paragraph("Fallback words")], box=True), "p14")
    smart = graphic(9, URI_DIAGRAM, f'<dgm:relIds xmlns:dgm="{NS_DGM}"/>', "Diagram")
    lead = shape(10, "Lead", [paragraph("Lead", 0, BU_CHAR), paragraph("Third", 1, bu_number(3)),
                              paragraph("Fourth", 1, bu_number(3))], box=True)
    zero = shape(11, "Zero", [paragraph("Zero start", 0, bu_number(0))], box=True)
    huge = shape(12, "Huge", [paragraph("Huge start", 0, bu_number(1_000_000_000_000))], box=True)
    deck.slide(title(2, "Lists") + nested + deep + empty_table + wrapped + smart + lead + zero + huge)
    # a picture that fills the inherited placeholder (decorative by the master's 20 x 20 pt size), and a paragraph
    deck.slide(title(2, "Inherited picture") + picture(3, "rId1", ph='idx="1"', size=None),
               relationships=[("rId1", f"{REL}/image", "../media/image1.png", False)])
    deck.slide(title(2, "Inherited text") + shape(3, "Body", [paragraph("Inherited item")], ph='idx="1"'))
    return deck.build()

HOSTILE = {
    "declared_size": declared_size_deck, "ratio": ratio_deck, "members": members_deck,
    "xml_bytes": xml_bytes_deck, "slides": slides_deck, "depth": depth_deck, "table_cells": table_cells_deck,
}


# -- the language decks (SPEC-016 AC-16) ---------------------------------------------------------------------

LANGUAGE_FIGURE_ALT = "A picture containing diagram"
LANGUAGE_TITLES = ["Склад и поставки за осень", "Новые стеллажи помогли нам", "Схема движения всех грузов",
                   "Освещение в дальней части", "Таблички с номерами рядов", "Встреча в пятницу утром",
                   "Цифры за ноябрь готовы", "Приёмка идёт без задержек", "Хранение стало удобнее",
                   "Отгрузка вышла быстрее", "Сотрудники довольны работой", "Следующий шаг обсудим"]
LANGUAGE_NOTE = "Заметка докладчика."


def _text_deck(sentences, *, figure=0):
    """Three slides: a title and a text frame from the sentences (the last slide has a title only); `figure` puts
    wordless figures on slide 1 (1), and a second one with a copy of the first on slide 3 (2)."""
    import language_fixtures
    deck = DeckBuilder()
    deck.standard_layouts()
    image = f"{REL}/image"
    if figure:
        first = language_fixtures.wordless_png()
        deck.part("ppt/media/image1.png", first)
    slides = [(sentences[0], sentences[1]), (sentences[2], sentences[3]), (sentences[4], None)]
    for number, (heading, body) in enumerate(slides, 1):
        shapes = title(2, heading) + (shape(3, "Body", [paragraph(body)], ph='idx="1"') if body else "")
        rels = []
        if figure and number == 1:
            shapes += picture(4, "rIdImg", alt=LANGUAGE_FIGURE_ALT)
            rels.append(("rIdImg", image, "../media/image1.png", False))
        if figure == 2 and number == 3:
            deck.part("ppt/media/image2.png", language_fixtures.second_wordless_png())
            deck.part("ppt/media/image3.png", first)   # the first drawing's bytes, stored again in another part
            shapes += picture(4, "rIdSecond", alt=LANGUAGE_FIGURE_ALT) + picture(5, "rIdCopy")
            rels += [("rIdSecond", image, "../media/image2.png", False), ("rIdCopy", image, "../media/image3.png", False)]
        deck.slide(shapes, relationships=rels)
    return deck.build()


def language_decks():
    """AC-16's six invented decks by name; every stated hint is asserted before a deck is written."""
    import language_fixtures as L
    from memory_os.converters import pptx as converter
    ru = re.split(r"(?<=\.) ", L.RU)
    en = re.split(r"(?<=\.) ", L.EN)
    L.assert_hint("1", "\n\n".join(ru), "ru")
    L.assert_hint("2", "\n\n".join(en), "en")
    L.assert_hint("3", L.SHORT, None)
    decks = {"lang-1-russian.pptx": _text_deck(ru, figure=1), "lang-2-english.pptx": _text_deck(en, figure=1),
             "lang-5-two-pictures.pptx": _text_deck(ru, figure=2), "lang-6-no-picture.pptx": _text_deck(ru)}

    short = DeckBuilder()
    short.standard_layouts()
    short.part("ppt/media/image1.png", L.wordless_png())
    short.slide(shape(3, "Body", [paragraph(L.SHORT)], ph='idx="1"') + picture(4, "rIdImg", alt=LANGUAGE_FIGURE_ALT),
                relationships=[("rIdImg", f"{REL}/image", "../media/image1.png", False)])
    decks["lang-3-short.pptx"] = short.build()

    left = DeckBuilder()
    left.standard_layouts()
    left.part("ppt/media/image1.png", L.wordless_png())
    left.part("ppt/charts/chart1.xml", column_chart_xml(), CHART_TYPE)
    for index, heading in enumerate(LANGUAGE_TITLES):
        shapes, rels = title(2, heading), []
        if index == 0:
            shapes += picture(3, "rIdImg", alt=LANGUAGE_FIGURE_ALT)
            rels.append(("rIdImg", f"{REL}/image", "../media/image1.png", False))
        if index == 1:
            shapes += graphic(10, URI_CHART, f'<c:chart xmlns:c="{NS_C}" r:id="rIdChart"/>')
            rels.append(("rIdChart", f"{REL}/chart", "../charts/chart1.xml", False))
        left.slide(shapes, relationships=rels, notes=[paragraph(LANGUAGE_NOTE)])
    data = left.build()
    read_as = "\n\n".join(part for heading in LANGUAGE_TITLES for part in (heading, LANGUAGE_NOTE))
    L.assert_hint("4 as read", read_as, "ru")
    assert L.letters(read_as) == (460, 0), L.letters(read_as)
    native, _ = converter.read_native(data)
    written = "\n\n".join(native.slide_text(slide) for slide in native.slides)
    assert L.letters(written) == (482, 202), L.letters(written)
    L.assert_hint("4 as written", written, None)
    labels = "\n\n".join(heading + "\n**Speaker notes**\n" + LANGUAGE_NOTE for heading in LANGUAGE_TITLES)
    L.assert_hint("4 labels", labels, None)
    chart = next(payload for slide in native.slides for kind, payload in slide.items if kind == "text"
                 and payload.startswith("**Chart"))
    L.assert_hint("4 chart", read_as + "\n\n" + chart, None)
    decks["lang-4-left-out.pptx"] = data
    return decks


def write_all(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    decks = {
        "main": main_deck, "main_altered": altered_main_deck, "pictures": picture_deck,
        "docx": docx_bytes, "plain_zip": plain_zip, "cfb_encrypted": lambda: cfb(True),
        "cfb_plain": lambda: cfb(False), "pk_only": pk_without_directory, "duplicate_names": duplicate_names,
        "strict": strict_deck, "no_slides": no_slides_deck, "cut_slide": cut_slide_deck,
        "outside_target": outside_target_deck, "empty": lambda: b"",
        "hostile_declared_size": declared_size_deck, "hostile_ratio": ratio_deck, "hostile_members": members_deck,
        "hostile_xml_bytes": xml_bytes_deck, "hostile_slides": slides_deck, "hostile_depth": depth_deck,
        "hostile_table_cells": table_cells_deck, "hostile_doctype": doctype_deck, "hostile_utf16": utf16_deck,
        "dense": dense_deck, "media_ratio": media_ratio_deck, "external_links": external_links_deck,
        "macro": macro_deck, "pictures_18": lambda: picture_deck(many=18),
    }
    for name, build in decks.items():
        data = build()
        (directory / f"{name}.pptx").write_bytes(data)
        print(name, hashlib.sha256(data).hexdigest(), len(data))
    for name, data in language_decks().items():
        (directory / name).write_bytes(data)
        print(name, hashlib.sha256(data).hexdigest(), len(data))


if __name__ == "__main__":
    write_all(sys.argv[1])
