"""Hand-written invented PPTX decks and hostile packages, built with the standard library only.

Every deck is fictional. A picture's expected value exists only in its pixels, drawn from a
built-in bitmap digit font. ZIP timestamps are fixed, so the same call gives the same bytes.

Usage as a script: `pptx_fixtures.py OUTPUT_DIRECTORY` writes the decks used by the acceptance
checks and prints one `name sha256` line for each.
"""

import hashlib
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


def run(text, bold=False):
    properties = '<a:rPr b="1"/>' if bold else ""
    return f"<a:r>{properties}<a:t>{escape(text)}</a:t></a:r>"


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
    points = "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in values.items())
    return f'<c:{kind}Cache><c:ptCount val="{count}"/>{points}</c:{kind}Cache>' if kind != "num" else (
        f'<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="{count}"/>{points}</c:numCache>')


def _ref(kind, values, count):
    return f"<c:{kind}Ref><c:f>Sheet1!A1</c:f>{_cache(kind, values, count)}</c:{kind}Ref>"


def _title(text):
    return f"<c:title><c:tx><c:rich><a:bodyPr/><a:p><a:r><a:t>{escape(text)}</a:t></a:r></a:p></c:rich></c:tx></c:title>"


def column_chart_xml():
    months = {0: "Наурыз", 1: "Сәуір", 2: "Мамыр", 3: "Маусым"}
    years = {0: "2025", 2: "2026"}  # an outer label is stored only at the first point of its group
    levels = "".join(
        "<c:lvl>" + "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in level.items()) + "</c:lvl>"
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
    series = (f'<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:v>{escape(value)}</c:v></c:tx>'
              f'<c:cat>{_ref("str", {0: value}, 1)}</c:cat><c:val>{_ref("num", {0: "1"}, 1)}</c:val></c:ser>')
    chart = (XML_HEAD + f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart>{_title(value)}<c:plotArea>'
             f'<c:barChart><c:barDir val="col"/>{series}</c:barChart><c:catAx>{_title(value)}</c:catAx></c:plotArea>'
             "</c:chart></c:chartSpace>").encode()
    node = (f'<dgm:pt modelId="n"><dgm:t><a:bodyPr/><a:p><a:r><a:t>{escape(value)}</a:t></a:r></a:p></dgm:t></dgm:pt>')
    data = (XML_HEAD + f'<dgm:dataModel xmlns:dgm="{NS_DGM}" xmlns:a="{NS_A}"><dgm:ptLst><dgm:pt modelId="doc" type="doc"/>'
            f'{node}</dgm:ptLst><dgm:cxnLst><dgm:cxn modelId="1" srcId="doc" destId="n" srcOrd="0"/></dgm:cxnLst>'
            "</dgm:dataModel>").encode()
    deck.part("ppt/charts/chart1.xml", chart, "application/vnd.openxmlformats-officedocument.drawingml.chart+xml")
    deck.part("ppt/diagrams/data1.xml", data, "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml")
    deck.part("ppt/media/image1.png", digits_png("12"))
    shapes = (
        title(2, value)
        + shape(3, "Plain", [paragraph("first\n" + value, bullet=BU_NONE)], box=True)
        + shape(4, "List", [paragraph("lead", bullet=BU_CHAR), paragraph(value, bullet=BU_CHAR)], box=True)
        + table([[cell(value)]], 5)
        + graphic(6, "http://schemas.openxmlformats.org/drawingml/2006/chart", f'<c:chart xmlns:c="{NS_C}" r:id="rIdChart"/>')
        + shape(10, "From", [paragraph(value)]) + shape(11, "To", [paragraph(value)]) + connector(12, 10, 11, tail=True)
        + graphic(7, "http://schemas.openxmlformats.org/drawingml/2006/diagram",
                  f'<dgm:relIds xmlns:dgm="{NS_DGM}" r:dm="rIdData"/>')
        + picture(8, "rIdImg", alt=value))
    deck.slide(shapes, notes=[paragraph(value)], relationships=[
        ("rIdChart", f"{REL}/chart", "../charts/chart1.xml", False),
        ("rIdData", f"{REL}/diagramData", "../diagrams/data1.xml", False),
        ("rIdImg", f"{REL}/image", "../media/image1.png", False)])
    deck.slide(title(2, "After the hostile slide") + shape(3, "Closing", [paragraph("closing words")], box=True))
    return deck.build()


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


HOSTILE = {
    "declared_size": declared_size_deck, "ratio": ratio_deck, "members": members_deck,
    "xml_bytes": xml_bytes_deck, "slides": slides_deck, "depth": depth_deck, "table_cells": table_cells_deck,
}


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


if __name__ == "__main__":
    write_all(sys.argv[1])
