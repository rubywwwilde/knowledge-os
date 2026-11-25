"""Hand-written invented XLSX workbooks and CSV files, built with the standard library only.

Every workbook and file is fictional. A picture's expected value exists only in its pixels, drawn from a
built-in bitmap digit font. ZIP timestamps are fixed, so the same call gives the same bytes. The expected cell
values of each fixture are written here by hand from the specification and never produced by the converter.

Usage as a script: `sheet_fixtures.py OUTPUT_DIRECTORY` writes the fixtures used by the acceptance checks and
prints one `name sha256 size` line for each.
"""

import hashlib
import sys
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import language_fixtures
from pptx_fixtures import REL, XML_HEAD, cfb, digits_png, docx_bytes, zip_bytes

NS_M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
NS_CX = "http://schemas.microsoft.com/office/drawing/2014/chartex"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
MAIN_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
KAZAKH = "әғқңөұүһі"

CONTENT_TYPES = {
    "worksheet": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
    "chartsheet": "application/vnd.openxmlformats-officedocument.spreadsheetml.chartsheet+xml",
    "macrosheet": "application/vnd.ms-excel.macrosheet+xml",
    "dialogsheet": "application/vnd.openxmlformats-officedocument.spreadsheetml.dialogsheet+xml",
}
FOLDERS = {"worksheet": "worksheets/sheet", "chartsheet": "chartsheets/sheet", "macrosheet": "macrosheets/sheet",
           "dialogsheet": "dialogsheets/sheet"}


def rels_xml(relationships):
    rows = "".join(f'<Relationship Id="{i}" Type="{t}" Target={quoteattr(target)}'
                   f'{" TargetMode=\"External\"" if external else ""}/>'
                   for i, t, target, external in relationships)
    return f'{XML_HEAD}<Relationships xmlns="{PKG_REL}">{rows}</Relationships>'


def content_types_xml(overrides, defaults=None):
    defaults = defaults or {"rels": "application/vnd.openxmlformats-package.relationships+xml",
                            "xml": "application/xml"}
    rows = "".join(f'<Default Extension="{e}" ContentType="{c}"/>' for e, c in defaults.items())
    rows += "".join(f'<Override PartName="{p}" ContentType="{c}"/>' for p, c in overrides.items())
    return f'{XML_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{rows}</Types>'


# -- cells ---------------------------------------------------------------------------------


def c(ref=None, v=None, t=None, s=None, f=None, inline=None, extra=""):
    """One cell element; `inline` is the text of an inline string."""
    attrs = (f' r="{ref}"' if ref else "") + (f' t="{t}"' if t and inline is None else "")
    attrs += f' s="{s}"' if s is not None else ""
    attrs += extra
    inner = ""
    if f is not None:
        inner += f"<f>{escape(f)}</f>"
    if inline is not None:
        return f'<c{attrs} t="inlineStr"><is><t xml:space="preserve">{escape(inline)}</t></is></c>'
    if v is not None:
        inner += f"<v>{escape(str(v))}</v>"
    return f"<c{attrs}>{inner}</c>" if inner else f"<c{attrs}/>"


def row(number, *cells, attrs=""):
    number_attr = f' r="{number}"' if number is not None else ""
    return f"<row{number_attr}{attrs}>{''.join(cells)}</row>"


def sheet_xml(rows, *, before="", after=""):
    return (f'{XML_HEAD}<worksheet xmlns="{NS_M}" xmlns:r="{NS_R}">{before}<sheetData>{"".join(rows)}</sheetData>'
            f"{after}</worksheet>")


class Book:
    """Collect parts, sheets and relationships of one workbook; `build()` returns the ZIP bytes."""

    def __init__(self, *, date1904=False, main_type=MAIN_CT, main_name="xl/workbook.xml"):
        self.parts: list[tuple[str, bytes]] = []
        self.overrides: dict[str, str] = {}
        self.defaults = {"rels": "application/vnd.openxmlformats-package.relationships+xml", "xml": "application/xml"}
        self.sheets: list[tuple[str, str, str]] = []  # name, state, rid
        self.wb_rels: list[tuple] = []
        self.date1904 = date1904
        self.main_type = main_type
        self.main_name = main_name
        self.counts = dict.fromkeys(FOLDERS, 0)
        self.package_rels = [("rId1", f"{REL}/officeDocument", main_name, False)]

    def part(self, name, content, content_type=None):
        self.parts.append((name, content if isinstance(content, bytes) else content.encode()))
        if content_type:
            self.overrides["/" + name] = content_type

    def sheet(self, name, xml, *, state="visible", kind="worksheet", rels=None):
        self.counts[kind] += 1
        part = f"xl/{FOLDERS[kind]}{self.counts[kind]}.xml"
        self.part(part, xml, CONTENT_TYPES[kind])
        rid = f"rIdS{len(self.sheets) + 1}"
        self.wb_rels.append((rid, f"{REL}/{kind}", part[3:], False))
        self.sheets.append((name, state, rid))
        if rels:
            folder, base = part.rsplit("/", 1)
            self.part(f"{folder}/_rels/{base}.rels", rels_xml(rels))
        return part

    def styles(self, xml):
        self.part("xl/styles.xml", xml, "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml")
        self.wb_rels.append(("rIdStyles", f"{REL}/styles", "styles.xml", False))

    def strings(self, items, count=None):
        """`items` are shared-string items: plain text, or raw `<si>` XML starting with `<si>`."""
        body = "".join(item if item.startswith("<si>") else f'<si><t xml:space="preserve">{escape(item)}</t></si>'
                       for item in items)
        self.part("xl/sharedStrings.xml", f'{XML_HEAD}<sst xmlns="{NS_M}" count="{count or len(items)}" '
                  f'uniqueCount="{len(items)}">{body}</sst>',
                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml")
        self.wb_rels.append(("rIdStrings", f"{REL}/sharedStrings", "sharedStrings.xml", False))

    def core(self, title=None, created=None, modified=None, creator="Ivan Invented"):
        body = ""
        if title is not None:
            body += f"<dc:title>{escape(title)}</dc:title>"
        body += f"<dc:creator>{escape(creator)}</dc:creator><cp:lastModifiedBy>Last Editor</cp:lastModifiedBy>"
        if created:
            body += f'<dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created>'
        if modified:
            body += f'<dcterms:modified xsi:type="dcterms:W3CDTF">{modified}</dcterms:modified>'
        self.part("docProps/core.xml", f'{XML_HEAD}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/'
                  'package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
                  'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                  f"{body}</cp:coreProperties>", "application/vnd.openxmlformats-package.core-properties+xml")
        self.package_rels.append(("rId2", "http://schemas.openxmlformats.org/package/2006/relationships/metadata/"
                                  "core-properties", "docProps/core.xml", False))

    def build(self, *, store=(), flags=None):
        sheets = "".join(f'<sheet name={quoteattr(name)} sheetId="{i}"'
                         f'{"" if state == "visible" else f" state={quoteattr(state)}"} r:id="{rid}"/>'
                         for i, (name, state, rid) in enumerate(self.sheets, 1))
        workbook = (f'{XML_HEAD}<workbook xmlns="{NS_M}" xmlns:r="{NS_R}"><workbookPr'
                    f'{" date1904=\"1\"" if self.date1904 else ""}/><sheets>{sheets}</sheets></workbook>')
        parts = [("[Content_Types].xml", content_types_xml({**self.overrides, "/" + self.main_name: self.main_type},
                                                          self.defaults)),
                 ("_rels/.rels", rels_xml(self.package_rels)),
                 (self.main_name, workbook),
                 ("xl/_rels/workbook.xml.rels", rels_xml(self.wb_rels))]
        parts += self.parts
        return zip_bytes([(n, x if isinstance(x, bytes) else x.encode()) for n, x in parts], store=store, flags=flags)


# -- drawings and charts ---------------------------------------------------------------------


def _cache(kind, values, count=None):
    points = "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in enumerate(values))
    return f'<c:{kind}Cache><c:ptCount val="{count if count is not None else len(values)}"/>{points}</c:{kind}Cache>'


def chart_xml(title=None, categories=None, series=(), multi=None, kind="bar"):
    """A column chart. `series` is (name, values) pairs with cached values; `multi` is (outer, inner) pairs of
    ({index: label}, [labels]) for a two-level category axis."""
    heading = ""
    if title is not None:
        heading = (f"<c:title><c:tx><c:rich><a:bodyPr/><a:p><a:r><a:t>{escape(title)}</a:t></a:r></a:p></c:rich>"
                   f"</c:tx></c:title>")
    sers = ""
    for index, (name, values) in enumerate(series):
        cat = ""
        if multi is not None and index == 0:
            outer, inner = multi
            inner_pts = "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in enumerate(inner))
            outer_pts = "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in outer.items())
            cat = (f'<c:cat><c:multiLvlStrRef><c:f>Data!$A$2:$B$5</c:f><c:multiLvlStrCache><c:ptCount val="'
                   f'{len(inner)}"/><c:lvl>{inner_pts}</c:lvl><c:lvl>{outer_pts}</c:lvl></c:multiLvlStrCache>'
                   f"</c:multiLvlStrRef></c:cat>")
        elif categories is not None:
            cat = f"<c:cat><c:strRef><c:f>Data!$A$2:$A$9</c:f>{_cache('str', categories)}</c:strRef></c:cat>"
        vals = f"<c:val><c:numRef><c:f>Data!$B$2:$B$9</c:f>{_cache('num', [str(v) for v in values])}</c:numRef></c:val>"
        sers += (f'<c:ser><c:idx val="{index}"/><c:order val="{index}"/><c:tx><c:strRef><c:f>Data!$B$1</c:f>'
                 f"{_cache('str', [name])}</c:strRef></c:tx>{cat}{vals}</c:ser>")
    return (f'{XML_HEAD}<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}" xmlns:r="{NS_R}"><c:chart>{heading}'
            f'<c:plotArea><c:{kind}Chart><c:barDir val="col"/>{sers}<c:axId val="1"/></c:{kind}Chart>'
            f"</c:plotArea></c:chart></c:chartSpace>")


def uncached_chart_xml(categories_ref, values_ref, name_ref=None):
    """A chart whose series are references with no cache, as openpyxl writes them."""
    name = f"<c:tx><c:strRef><c:f>{escape(name_ref)}</c:f></c:strRef></c:tx>" if name_ref else ""
    return (f'{XML_HEAD}<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}"><c:chart><c:plotArea><c:barChart>'
            f'<c:ser><c:idx val="0"/><c:order val="0"/>{name}<c:cat><c:strRef><c:f>{escape(categories_ref)}</c:f>'
            f"</c:strRef></c:cat><c:val><c:numRef><c:f>{escape(values_ref)}</c:f></c:numRef></c:val></c:ser>"
            f"</c:barChart></c:plotArea></c:chart></c:chartSpace>")


def anchor(inner, start=(0, 0), end=(5, 10), kind="two"):
    cells = (f"<xdr:from><xdr:col>{start[0]}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{start[1]}</xdr:row>"
             f"<xdr:rowOff>0</xdr:rowOff></xdr:from>")
    if kind == "two":
        cells += (f"<xdr:to><xdr:col>{end[0]}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{end[1]}</xdr:row>"
                  f"<xdr:rowOff>0</xdr:rowOff></xdr:to>")
        return f"<xdr:twoCellAnchor>{cells}{inner}<xdr:clientData/></xdr:twoCellAnchor>"
    if kind == "one":
        return (f'<xdr:oneCellAnchor>{cells}<xdr:ext cx="{end[0]}" cy="{end[1]}"/>{inner}<xdr:clientData/>'
                f"</xdr:oneCellAnchor>")
    return (f'<xdr:absoluteAnchor><xdr:pos x="0" y="0"/><xdr:ext cx="4000000" cy="3000000"/>{inner}'
            f"<xdr:clientData/></xdr:absoluteAnchor>")


def chart_frame(identifier, rid, name="Chart"):
    return (f'<xdr:graphicFrame macro=""><xdr:nvGraphicFramePr><xdr:cNvPr id="{identifier}" name="{name}"/>'
            f'<xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            f'</xdr:xfrm><a:graphic><a:graphicData uri="{NS_C}"><c:chart xmlns:c="{NS_C}" r:id="{rid}"/>'
            f"</a:graphicData></a:graphic></xdr:graphicFrame>")


def text_box(identifier, paragraphs, name="Text"):
    body = "".join(f"<a:p><a:r><a:t>{escape(text)}</a:t></a:r></a:p>" for text in paragraphs)
    return (f'<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="{identifier}" name="{name}"/><xdr:cNvSpPr '
            f'txBox="1"/></xdr:nvSpPr><xdr:spPr/><xdr:txBody><a:bodyPr/>{body}</xdr:txBody></xdr:sp>')


def connector(identifier):
    return (f'<xdr:cxnSp macro=""><xdr:nvCxnSpPr><xdr:cNvPr id="{identifier}" name="Line"/><xdr:cNvCxnSpPr/>'
            f"</xdr:nvCxnSpPr><xdr:spPr/></xdr:cxnSp>")


def pic(identifier, rid, *, alt=None, size=(3_000_000, 2_000_000), embed=True, name="Picture"):
    descr = f" descr={quoteattr(alt)}" if alt else ""
    blip = f'<a:blip r:embed="{rid}"/>' if embed else f'<a:blip r:link="{rid}"/>'
    xfrm = f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{size[0]}" cy="{size[1]}"/></a:xfrm>' if size else ""
    return (f'<xdr:pic><xdr:nvPicPr><xdr:cNvPr id="{identifier}" name="{name}"{descr}/><xdr:cNvPicPr/></xdr:nvPicPr>'
            f"<xdr:blipFill>{blip}</xdr:blipFill><xdr:spPr>{xfrm}</xdr:spPr></xdr:pic>")


def drawing_xml(anchors):
    return (f'{XML_HEAD}<xdr:wsDr xmlns:xdr="{NS_XDR}" xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:mc="{NS_MC}">'
            f'{"".join(anchors)}</xdr:wsDr>')


DRAWING_CT = "application/vnd.openxmlformats-officedocument.drawing+xml"
CHART_CT = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
COMMENTS_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml"


# -- the main workbook (AC-1) --------------------------------------------------------------

# Number formats of the main workbook: custom codes get ids from 164, built-in ids stay as they are.
CODES = ["0.0%", '#,##0.00 "₸"', "[$€-407] #,##0.00", '"$"#,##0.00', '"Yes";"Yes";"No"', "dd.mm.yyyy hh:mm", "h:mm",
         "mm:ss", "mmm yyyy", "[h]:mm:ss", "0.00", "0", '0;(0);"zero"', "#,##0,", '0.0,,"M"', "#,##0,.00", "0,.0",
         "0.00E+00", "##0.0E+0", "#.##", '0.0?? "kg"', "[Blue]General", 'General" kg"', "General;-General",
         '"Code: "@', "000-0000", "# ?/?", "[>100]0;0", ";;;", "hh:mm:ss.00", "h:mm AM/PM"]
BUILTIN_STYLES = [14, 22, 3, 7, 5, 41, 48]
STYLE = {code: 1 + index for index, code in enumerate(BUILTIN_STYLES)}  # style index of a built-in id
STYLE.update({code: 1 + len(BUILTIN_STYLES) + index for index, code in enumerate(CODES)})


def _numfmt(code):
    return escape(code, {'"': "&quot;"})


STYLES = (f'{XML_HEAD}<styleSheet xmlns="{NS_M}"><numFmts count="{len(CODES)}">'
          + "".join(f'<numFmt numFmtId="{164 + i}" formatCode="{_numfmt(code)}"/>' for i, code in enumerate(CODES))
          + f'</numFmts><cellXfs count="{1 + len(BUILTIN_STYLES) + len(CODES)}"><xf numFmtId="0"/>'
          + "".join(f'<xf numFmtId="{n}"/>' for n in BUILTIN_STYLES)
          + "".join(f'<xf numFmtId="{164 + i}"/>' for i in range(len(CODES))) + "</cellXfs></styleSheet>")

LONG_TEXT = ("Long cell begins here. " + "word " * 40 + "\n---\n- item\n1. second\n" + "tail " * 60).strip()
SHARED = [
    "Қазақстан " + KAZAKH,                                                          # 0
    '<si><r><t xml:space="preserve">Rich </t></r><r><rPr><b/></rPr><t>text</t></r>'
    '<rPh sb="0" eb="2"><t>PHONETICREADING</t></rPh><phoneticPr fontId="1"/></si>',   # 1
    "a_x0001_b",                                                                    # 2
    "_x005F_x0041_",                                                                # 3
    "a | b",                                                                        # 4
    "#tag <b> x",                                                                   # 5
    "end ",                                                                    # 6
    "line1\nline2",                                                                 # 7
    "link text",                                                                    # 8
    "internal link",                                                                # 9
    "Merged top",                                                                   # 10
    "covered",                                                                      # 11
    "Hidden row value",                                                             # 12
    LONG_TEXT,                                                                      # 13
    "Month",                                                                        # 14
    "plain text",                                                                   # 15
]
SHEET_NAME = "Мониторинг " + KAZAKH

# Every number cell of sheet 1: (address, style code or built-in id, `v`, expected display). The expectations are
# written by hand from SPEC-019 ("Amended after the owner's choice Q-027"); U+202F is the thousands separator.
G = "\u202f"
NUMBER_CELLS = [
    ("C8", None, "0.1", "0.1"), ("D8", None, "123456789012345678", "1.23457E+17"), ("E8", None, "1E-12", "1E-12"),
    ("F8", None, "0.00001234", "1.234E-05"), ("G8", None, "999999999999999.9", "1E+15"),
    ("C9", None, "1_000", "1_000"), ("D9", None, "-12345678901", "-12345678901"),
    ("E9", None, "99999999999.5", "1E+11"),
    ("C10", "0.0%", "0.125", "12.5%"), ("D10", "0.0%", "0.688188223748111", "68.8%"),
    ("E10", '#,##0.00 "₸"', "1234.5", f"1{G}234.50 ₸"), ("F10", "[$€-407] #,##0.00", "1234.5", f"€ 1{G}234.50"),
    ("G10", '"$"#,##0.00', "-1234.5", f"-$1{G}234.50"),
    ("C11", "0.00", "2.675", "2.68"), ("D11", "0.00", "-0.001", "-0.00"), ("E11", "0", "-0.4", "-0"),
    ("F11", '0;(0);"zero"', "-5", "(5)"), ("G11", '0;(0);"zero"', "0", "zero"),
    ("C12", "#,##0,", "1234567", f"1{G}235"), ("D12", '0.0,,"M"', "1234567", "1.2M"),
    ("E12", "#,##0,.00", "1234567", f"1{G}234.57"), ("F12", "0,.0", "12345", "12.3"),
    ("G12", "0.00E+00", "9.999", "1.00E+01"),
    ("C13", "##0.0E+0", "999999", "1.0E+6"), ("D13", "#.##", "5", "5."), ("E13", '0.0?? "kg"', "1.5", "1.5   kg"),
    ("F13", "[Blue]General", "5", "5"), ("G13", 'General" kg"', "5", "5 kg"),
    ("C14", "General;-General", "-5", "-5"), ("E14", "000-0000", "5551234", "555-1234"),
    ("F14", '"Yes";"Yes";"No"', "3", "Yes"), ("G14", '"Yes";"Yes";"No"', "0", "No"),
    ("C15", "# ?/?", "1.5", "1.5"), ("D15", "[>100]0;0", "150", "150"), ("E15", ";;;", "5", None),
    ("F15", 3, "1234", f"1{G}234"), ("G15", 7, "1234.5", f"1{G}234.50"),
    ("C16", 5, "-1234", f"(1{G}234)"), ("D16", 41, "0", "-"), ("E16", 48, "12345", "12.3E+3"),
    ("F16", "0.00E+00", "12345", "1.23E+04"),
    ("C17", 14, "45659", "2025-01-02"), ("D17", 22, "45659.572916666664", "2025-01-02 13:45"),
    ("E17", "dd.mm.yyyy hh:mm", "45659.572916666664", "2025-01-02 13:45"),
    ("F17", "h:mm", "0.5735995370370370", "13:45"), ("G17", "mm:ss", "0.0014467592592592592", "02:05"),
    ("C18", "hh:mm:ss.00", "0.5735995370370370", "13:45:59.00"), ("D18", "h:mm AM/PM", "0.5735995370370370", "13:45"),
    ("E18", "mmm yyyy", "45717", "2025-03-01"), ("F18", "[h]:mm:ss", "1.5", "36:00:00"),
    ("G18", 14, "60", "1900-02-29"),
    ("C19", 14, "-1", "-1"),
]
SHEET1_EXPECTED = {
    "C5": "Қазақстан " + KAZAKH, "D5": "Rich text", "E5": "Inline ұ", "I5": "7",
    "C6": "ab", "D6": "_x0041_", "E6": "a | b",
    "C7": "#tag <b> x", "D7": "end\u00a0", "E7": "line1\nline2",
    **{address: shown for address, _, _, shown in NUMBER_CELLS if shown is not None},
    "D14": "Code: plain text",
    "C20": "TRUE", "D20": "#DIV/0!", "E20": "42", "G20": "2025-05-06T07:08:09",
    "C22": "after gap",
    "C23": "Merged top",
    "C24": "Hidden row value",
    "C25": "link text", "D25": "internal link",
    "C26": LONG_TEXT,
}
SHEET1_SHOWN_ROWS = [5, 6, 7, *range(8, 21), 22, 23, 24, 25, 26]
SHEET1_COLUMNS = ["C", "D", "E", "F", "G", "I"]
LINK_TARGET = "https://example.test/a b?x=1&y=(2)"
LINK_SHOWN = "https://example.test/a%20b?x=1&y=%282%29"
MAIN_COUNTS = {
    "sheets": 5, "chart_sheets": 1, "hidden_sheets": 1, "very_hidden_sheets": 1, "macro_sheets": 1,
    "dialog_sheets": 0, "formulas": 2, "formulas_without_value": 1, "values_invalid": 1, "dates_out_of_range": 1,
    "values_hidden": 2, "formats_unsupported": 2,
    "controls_removed": 1, "merged_ranges": 1, "merged_hidden_values": 1, "hidden_rows": 1, "hidden_columns": 1,
    "hyperlinks": 2, "links_dropped": 1, "long_cells": 1, "comments": 2, "data_validations": 1,
    "conditional_formats": 1, "header_footer": 1, "charts": 3, "charts_unread": 1, "text_boxes": 1,
    "drawn_unread": 1, "pictures": 0, "macros": 0, "formats_ambiguous": 0,
}


def _sheet1():
    cells = {}
    for address, code, value, _ in NUMBER_CELLS:
        style = None if code is None else STYLE[code]
        cells.setdefault(int(address[1:]), []).append(c(address, value, s=style))
    cells[14].insert(1, c("D14", 15, "s", s=STYLE['"Code: "@']))
    rows = [
        row(5, c("C5", 0, "s"), c("D5", 1, "s"), c("E5", inline="Inline ұ"), c("I5", 7)),
        row(6, c("C6", 2, "s"), c("D6", 3, "s"), c("E6", 4, "s")),
        row(7, c("C7", 5, "s"), c("D7", 6, "s"), c("E7", 7, "s")),
        *[row(number, *cells[number]) for number in range(8, 20)],
        row(None, c("C20", 1, "b"), c(None, "#DIV/0!", "e"), c(None, 42, f="SUM(C8:E8)"), c(None, f="1+1"),
            c(None, "2025-05-06T07:08:09", "d")),
        row(22, c("C22", inline="after gap")),
        row(23, c("C23", 10, "s"), c("D23", 11, "s")),
        row(24, c("C24", 12, "s"), attrs=' hidden="1"'),
        row(25, c("C25", 8, "s"), c("D25", 9, "s")),
        row(26, c("C26", 13, "s")),
    ]
    after = ('<mergeCells count="1"><mergeCell ref="C23:D23"/></mergeCells>'
             '<conditionalFormatting sqref="C8"><cfRule type="cellIs" operator="greaterThan" priority="1">'
             "<formula>1</formula></cfRule></conditionalFormatting>"
             '<dataValidations count="1"><dataValidation type="list" sqref="C5"><formula1>"a,b"</formula1>'
             "</dataValidation></dataValidations>"
             '<hyperlinks><hyperlink ref="C25" r:id="rIdLink"/><hyperlink ref="D25" location="Hidden!A1"/>'
             "</hyperlinks><headerFooter><oddHeader>&amp;CSECRETHEADER</oddHeader></headerFooter>"
             '<drawing r:id="rIdDrawing"/><legacyDrawing r:id="rIdVml"/>')
    return sheet_xml(rows, before='<cols><col min="9" max="9" width="9" hidden="1"/></cols>', after=after)


def main_workbook() -> bytes:
    book = Book()
    book.core(title="  Monitoring   " + KAZAKH + "  ", created="2025-01-02T03:04:05Z",
              modified="2025-02-03T04:05:06+05:00")
    book.styles(STYLES)
    book.strings(SHARED)
    chart1 = chart_xml(categories=None, multi=({0: "Q1", 2: "Q2"}, ["Jan", "Feb", "Mar", "Apr"]),
                       series=[("North", [14, 22, 9, 11])])
    chart2 = chart_xml(title="<!--", categories=["a", "b"], series=[("S", [1, 2])])
    chart3 = chart_xml(title="Sheet chart", categories=["x", "y"], series=[("T", [3, 4])])
    book.part("xl/charts/chart1.xml", chart1, CHART_CT)
    book.part("xl/charts/chart2.xml", chart2, CHART_CT)
    book.part("xl/charts/chart3.xml", chart3, CHART_CT)
    cx = ('<mc:AlternateContent><mc:Choice Requires="cx1"><xdr:graphicFrame macro=""><xdr:nvGraphicFramePr>'
          '<xdr:cNvPr id="9" name="CX"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/>'
          f'<a:ext cx="0" cy="0"/></xdr:xfrm><a:graphic><a:graphicData uri="{NS_CX}"><cx:chart xmlns:cx="{NS_CX}" '
          'r:id="rIdCx"/></a:graphicData></a:graphic></xdr:graphicFrame></mc:Choice><mc:Fallback><xdr:sp macro="" '
          'textlink=""><xdr:nvSpPr><xdr:cNvPr id="10" name="Fallback"/><xdr:cNvSpPr/></xdr:nvSpPr><xdr:spPr/>'
          '<xdr:txBody><a:bodyPr/><a:p><a:r><a:t>FALLBACKTEXT</a:t></a:r></a:p></xdr:txBody></xdr:sp></mc:Fallback>'
          "</mc:AlternateContent>")
    drawing1 = drawing_xml([
        anchor(chart_frame(2, "rIdC1")), anchor(chart_frame(3, "rIdC2"), (6, 0), (11, 10)),
        anchor(cx, (0, 12), (5, 22)),
        anchor(text_box(4, ["Counts from the north gauge only.", "# x"]), (6, 12), (11, 22)),
        anchor(connector(5), (0, 24), (5, 25)),
    ])
    book.part("xl/drawings/drawing1.xml", drawing1, DRAWING_CT)
    book.part("xl/drawings/_rels/drawing1.xml.rels", rels_xml([
        ("rIdC1", f"{REL}/chart", "../charts/chart1.xml", False), ("rIdC2", f"{REL}/chart", "../charts/chart2.xml", False),
        ("rIdCx", "http://schemas.microsoft.com/office/2014/relationships/chartEx", "../charts/chartex1.xml", False)]))
    book.part("xl/charts/chartex1.xml", f'{XML_HEAD}<cx:chartSpace xmlns:cx="{NS_CX}"/>',
              "application/vnd.ms-office.chartex+xml")
    drawing2 = drawing_xml([anchor(chart_frame(2, "rIdC3"), kind="absolute")])
    book.part("xl/drawings/drawing2.xml", drawing2, DRAWING_CT)
    book.part("xl/drawings/_rels/drawing2.xml.rels", rels_xml([("rIdC3", f"{REL}/chart", "../charts/chart3.xml",
                                                                False)]))
    book.part("xl/comments1.xml", f'{XML_HEAD}<comments xmlns="{NS_M}"><authors><author>Hidden Person</author>'
              '</authors><commentList><comment ref="C5" authorId="0"><text><t>SECRETCOMMENT one</t></text></comment>'
              '<comment ref="D5" authorId="0"><text><t>SECRETCOMMENT two</t></text></comment></commentList></comments>',
              COMMENTS_CT)
    book.part("xl/drawings/vmlDrawing1.vml", b"<xml/>")
    book.defaults["vml"] = "application/vnd.openxmlformats-officedocument.vmlDrawing"
    book.sheet(SHEET_NAME, _sheet1(), rels=[
        ("rIdDrawing", f"{REL}/drawing", "../drawings/drawing1.xml", False),
        ("rIdLink", f"{REL}/hyperlink", LINK_TARGET, True),
        ("rIdComments", f"{REL}/comments", "../comments1.xml", False),
        ("rIdVml", f"{REL}/vmlDrawing", "../drawings/vmlDrawing1.vml", False)])
    book.sheet("Hidden", sheet_xml([row(1, c("A1", inline="Hidden sheet value HIDDENSENTINEL"))]), state="hidden")
    book.sheet("Secret", sheet_xml([row(2, c("B2", inline="Very hidden VERYSENTINEL"), c("C2", "3"))]),
               state="veryHidden")
    book.sheet("Chart", f'{XML_HEAD}<chartsheet xmlns="{NS_M}" xmlns:r="{NS_R}"><drawing r:id="rId1"/></chartsheet>',
               kind="chartsheet", rels=[("rId1", f"{REL}/drawing", "../drawings/drawing2.xml", False)])
    book.sheet("Macro", b"<not-xml <<< never parsed", kind="macrosheet")
    return book.build()


def small_workbook(rows, *, sheet_name="Sheet1", strings=None, styles=None, **options) -> bytes:
    """One worksheet from rows of cell XML."""
    book = Book(**options)
    if styles:
        book.styles(styles)
    if strings is not None:
        book.strings(strings)
    book.sheet(sheet_name, sheet_xml(rows))
    return book.build()


# -- pictures (AC-5, AC-6) -------------------------------------------------------------------

PICTURE_DIGITS = ("4821", "7305")
ICON_DIGITS = "11"
ALT = "Tide gauge at the north pier"


def picture_workbook(*, port=9, many=0) -> bytes:
    """Sheet 1: a qualifying picture with alt text, a decorative icon, an EMF. Sheet 2: a second qualifying
    picture, the first one again and a linked picture. `many` builds one sheet of that many distinct pictures."""
    book = Book()
    emf = b"\x01\x00\x00\x00fictional-emf-bytes"
    book.defaults.update({"png": "image/png", "emf": "image/x-emf"})
    if many:
        anchors, rels = [], []
        for index in range(many):
            book.part(f"xl/media/image{index + 1}.png", digits_png(f"{1000 + index * 37:04d}"))
            rels.append((f"rId{index + 1}", f"{REL}/image", f"../media/image{index + 1}.png", False))
            anchors.append(anchor(pic(index + 2, f"rId{index + 1}", name=f"P{index}"), (0, index * 12),
                                  (4, index * 12 + 10)))
        book.part("xl/drawings/drawing1.xml", drawing_xml(anchors), DRAWING_CT)
        book.part("xl/drawings/_rels/drawing1.xml.rels", rels_xml(rels))
        book.sheet("Pictures", sheet_xml([row(1, c("A1", inline="Pictures below"))], after='<drawing r:id="rIdD"/>'),
                   rels=[("rIdD", f"{REL}/drawing", "../drawings/drawing1.xml", False)])
        return book.build()
    book.part("xl/media/image1.png", digits_png(PICTURE_DIGITS[0]))
    book.part("xl/media/image2.png", digits_png(PICTURE_DIGITS[1]))
    book.part("xl/media/image3.png", digits_png(ICON_DIGITS))
    book.part("xl/media/image4.emf", emf)
    image = f"{REL}/image"
    d1 = drawing_xml([
        anchor(pic(2, "rId1", alt=ALT), (0, 2), (4, 12)),
        anchor(pic(3, "rId3", size=(304_800, 304_800)), (5, 2), (6, 3)),
        anchor(pic(4, "rId4"), (0, 14), (4, 24)),
    ])
    d2 = drawing_xml([
        anchor(pic(2, "rId2"), (0, 2), (4, 12)),
        anchor(pic(3, "rId1"), (0, 14), (4, 24)),
        anchor(pic(4, "rIdL", embed=False), (0, 26), (4, 36)),
    ])
    book.part("xl/drawings/drawing1.xml", d1, DRAWING_CT)
    book.part("xl/drawings/_rels/drawing1.xml.rels", rels_xml([
        ("rId1", image, "../media/image1.png", False), ("rId3", image, "../media/image3.png", False),
        ("rId4", image, "../media/image4.emf", False)]))
    book.part("xl/drawings/drawing2.xml", d2, DRAWING_CT)
    book.part("xl/drawings/_rels/drawing2.xml.rels", rels_xml([
        ("rId1", image, "../media/image1.png", False), ("rId2", image, "../media/image2.png", False),
        ("rIdL", image, f"http://127.0.0.1:{port}/linked.png", True)]))
    book.sheet("First", sheet_xml([row(1, c("A1", inline="Gauge log")), row(2, c("A2", inline="Reading below"))],
                                  after='<drawing r:id="rIdD"/>'),
               rels=[("rIdD", f"{REL}/drawing", "../drawings/drawing1.xml", False)])
    book.sheet("Second", sheet_xml([row(1, c("A1", inline="Second gauge"))], after='<drawing r:id="rIdD"/>'),
               rels=[("rIdD", f"{REL}/drawing", "../drawings/drawing2.xml", False)])
    return book.build()


# Pictures: 1 (read), 2 (decorative), 3 (EMF, unread), 4 (read), 5 (repeat of 1); the linked one is not numbered.
PICTURE_EXPECTED = {"pictures": 5, "model_read": 2, "decorative": 1, "duplicate": 1, "linked": 1, "visual_unread": 1}


# -- not workbooks (AC-7) ----------------------------------------------------------------


def html_file():
    return b"<html><body><table><tr><td>1</td></tr></table></body></html>"


def pk_without_directory():
    return b"PK\x03\x04" + b"\0" * 60


def duplicate_member_names():
    book = Book()
    book.sheet("S", sheet_xml([row(1, c("A1", 1))]))
    parts = zip_parts(book.build())
    return zip_bytes([*parts, ("XL/Worksheets/SHEET1.xml", parts[-1][1])])


def zip_parts(data):
    import zipfile
    from io import BytesIO
    with zipfile.ZipFile(BytesIO(data)) as archive:
        return [(i.filename, archive.read(i.filename)) for i in archive.infolist()]


def encrypted_member_workbook():
    book = Book()
    book.sheet("S", sheet_xml([row(1, c("A1", 1))]))
    return book.build(flags={"xl/worksheets/sheet1.xml": 0x1})


def xlsb_like():
    book = Book(main_type="application/vnd.ms-excel.sheet.binary.macroEnabled.main", main_name="xl/workbook.bin")
    book.defaults["bin"] = "application/vnd.ms-excel.sheet.binary.macroEnabled.main"
    data = zip_parts(book.build())
    return zip_bytes([(n, b"\x00\x01binary" if n == "xl/workbook.bin" else x) for n, x in data])


def strict_workbook():
    book = Book()
    book.package_rels[0] = ("rId1", "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument",
                            "xl/workbook.xml", False)
    book.sheet("S", sheet_xml([row(1, c("A1", 1))]))
    return book.build()


def empty_sheet_workbook():
    return small_workbook([])


def cut_sheet_workbook():
    book = Book()
    book.sheet("S", sheet_xml([row(1, c("A1", 1), c("B1", 2))])[:-60])
    return book.build()


def bad_ref_workbook():
    return small_workbook([row(1, c("A1", 1), c("XFE1", 2))])


def out_of_order_workbook():
    return small_workbook([row(3, c("A3", 1)), row(2, c("A2", 1))])


def bad_shared_string_workbook():
    return small_workbook([row(1, c("A1", 9, "s"))], strings=["one"])


def outside_target_workbook():
    book = Book()
    book.sheet("S", sheet_xml([row(1, c("A1", 1))], after='<drawing r:id="rIdD"/>'),
               rels=[("rIdD", f"{REL}/drawing", "../../../../etc/outside.xml", False)])
    return book.build()


# -- hostile workbooks (AC-8) ------------------------------------------------------------


def padded_sheet(padding_bytes, *, random_bytes=False):
    """A valid sheet part of about `padding_bytes` bytes: one cell and a comment of filler."""
    if random_bytes:
        seed, chunks, size = b"pad", [], 0
        counter = 0
        while size < padding_bytes:
            piece = hashlib.sha256(seed + str(counter).encode()).hexdigest()
            chunks.append(piece)
            size += len(piece)
            counter += 1
        filler = "".join(chunks)
    else:
        filler = "x" * padding_bytes
    return sheet_xml([row(1, c("A1", 1))], before=f"<!--{filler}-->")


def declared_size_workbook(declared=512 * 1024 * 1024):
    """Hostile 1: a sheet part declaring 512 MiB in under 1 MiB."""
    from pptx_fixtures import declare_size
    book = Book()
    book.sheet("S", sheet_xml([row(1, c("A1", 1))]))
    return declare_size(book.build(), "xl/worksheets/sheet1.xml", declared)


def ratio_workbook():
    """Hostile 2: a 2 MiB sheet part that compresses far more than 200:1."""
    book = Book()
    book.sheet("S", padded_sheet(2 * 1024 * 1024))
    return book.build()


def members_workbook(count=10_001):
    book = Book()
    book.sheet("S", sheet_xml([row(1, c("A1", 1))]))
    parts = zip_parts(book.build())
    parts += [(f"xl/extra/f{index}.txt", b"x") for index in range(count - len(parts))]
    return zip_bytes(parts)


def streamed_total_workbook():
    """Hostile 4: three sheet parts declaring just under 256 MiB each and passing the ratio check."""
    from pptx_fixtures import declare_size
    book = Book()
    for index in range(3):
        book.sheet(f"S{index}", padded_sheet(1_400_000, random_bytes=True))
    data = book.build(store=tuple(f"xl/worksheets/sheet{n}.xml" for n in (1, 2, 3)))
    for number in (1, 2, 3):
        data = declare_size(data, f"xl/worksheets/sheet{number}.xml", 255 * 1024 * 1024)
    return data


def many_sheets_workbook(count=1001):
    book = Book()
    book.sheet("S", sheet_xml([row(1, c("A1", 1))]))
    for index in range(1, count):
        book.sheets.append((f"S{index}", "visible", "rIdS1"))
    return book.build()


def many_cells_workbook(cells):
    """`cells` numbered cell elements in one sheet, ten to a row."""
    rows = []
    for start in range(0, cells, 10):
        rows.append(row(start // 10 + 1, *[c(None, (start + i) % 977) for i in range(min(10, cells - start))]))
    return small_workbook(rows)


def many_strings_workbook(count):
    book = Book()
    book.strings([str(index) for index in range(count)])
    book.sheet("S", sheet_xml([row(1, c("A1", 0, "s"))]))
    return book.build()


def deep_workbook(depth=65):
    nest = "<e>" * (depth - 1) + "</e>" * (depth - 1)
    book = Book()
    book.sheet("S", sheet_xml([row(1, c("A1", 1))], after=nest))
    return book.build()


def doctype_workbook(straddle=False):
    sheet = sheet_xml([row(1, c("A1", 1))])
    doctype = '<!DOCTYPE s [<!ENTITY e "boom">]>'
    if straddle:
        head, tail = sheet.split("<worksheet", 1)
        pad = "<!--" + "x" * (64 * 1024 - len(head.encode()) - len("<!--") - len("-->") - 4) + "-->"
        sheet = head + pad + doctype + "<worksheet" + tail
    else:
        head, tail = sheet.split("?>", 1)
        sheet = head + "?>" + doctype + tail
    book = Book()
    book.sheet("S", sheet)
    return book.build()


def utf16_sheet_workbook():
    text = ('<?xml version="1.0" encoding="UTF-16"?>' + sheet_xml([row(1, c("A1", 1))]).split("?>", 1)[1])
    book = Book()
    book.sheet("S", b"\xff\xfe" + text.encode("utf-16-le"))
    return book.build()


def sparse_workbook():
    rows = [row(1, c("A1", 1)), row(1048576, c("XFD1048576", 2))]
    book = Book()
    book.sheet("S", sheet_xml(rows, before='<dimension ref="A1:XFD1048576"/>'))
    return book.build()


def external_targets_workbook(port=9):
    book = Book()
    book.defaults["png"] = "image/png"
    book.part("xl/drawings/drawing1.xml", drawing_xml([anchor(pic(2, "rIdL", embed=False))]), DRAWING_CT)
    book.part("xl/drawings/_rels/drawing1.xml.rels", rels_xml([
        ("rIdL", f"{REL}/image", f"http://127.0.0.1:{port}/a.png", True)]))
    book.wb_rels.append(("rIdX", f"{REL}/externalLink", f"http://127.0.0.1:{port}/book.xlsx", True))
    book.wb_rels.append(("rIdQ", f"{REL}/connections", f"http://127.0.0.1:{port}/c.xml", True))
    book.sheet("S", sheet_xml([row(1, c("A1", inline="link"))],
                              after='<hyperlinks><hyperlink ref="A1" r:id="rIdH"/></hyperlinks>'
                                    '<drawing r:id="rIdD"/>'),
               rels=[("rIdH", f"{REL}/hyperlink", f"http://127.0.0.1:{port}/h", True),
                     ("rIdD", f"{REL}/drawing", "../drawings/drawing1.xml", False)])
    return book.build()


def macro_workbook():
    book = Book(main_type="application/vnd.ms-excel.sheet.macroEnabled.main+xml")
    book.part("xl/vbaProject.bin", b"\xd0\xcf\x11\xe0" + b"\0" * 5000, "application/vnd.ms-office.vbaProject")
    book.wb_rels.append(("rIdVba", "http://schemas.microsoft.com/office/2006/relationships/vbaProject",
                         "vbaProject.bin", False))
    book.sheet("S", sheet_xml([row(1, c("A1", 1))]))
    book.sheet("Macro", b"<not-xml <<<", kind="macrosheet")
    return book.build(flags={"xl/vbaProject.bin": 0x0})


def long_text_workbook(characters=40_000):
    """Hostile 16: long shared and inline strings, a long text box, long alt text, a long link and chart title."""
    book = Book()
    book.defaults["png"] = "image/png"
    pipes = "|" * characters
    book.strings([pipes])
    book.part("xl/media/image1.png", digits_png("4821"))
    chart = chart_xml(title="T" * 3000, categories=["a", "b"], series=[("S", [1, 2])])
    book.part("xl/charts/chart1.xml", chart, CHART_CT)
    drawing = drawing_xml([anchor(text_box(2, ["y" * 70_000])), anchor(pic(3, "rId1", alt="z" * 40_000)),
                           anchor(chart_frame(4, "rId2"), (6, 0), (11, 10))])
    book.part("xl/drawings/drawing1.xml", drawing, DRAWING_CT)
    book.part("xl/drawings/_rels/drawing1.xml.rels", rels_xml([
        ("rId1", f"{REL}/image", "../media/image1.png", False), ("rId2", f"{REL}/chart", "../charts/chart1.xml",
                                                                 False)]))
    target = "https://example.test/" + "p" * 3000
    book.sheet("S", sheet_xml([row(1, c("A1", 0, "s"), c("B1", inline=pipes)), row(2, c("A2", inline="link"))],
                              after='<hyperlinks><hyperlink ref="A2" r:id="rIdH"/></hyperlinks>'
                                    '<drawing r:id="rIdD"/>'),
               rels=[("rIdH", f"{REL}/hyperlink", target, True),
                     ("rIdD", f"{REL}/drawing", "../drawings/drawing1.xml", False)])
    return book.build()


def spaced(seed, char, length=32_767):
    """`length` characters: `char`, with a hexadecimal digit (from a fixed seed) after every 64."""
    import random
    digits = random.Random(seed)
    out = []
    while len(out) < length:
        out.extend([char] * 64)
        out.append("0123456789abcdef"[digits.randrange(16)])
    return "".join(out[:length])


def pipe_text(index, length=32_767):
    """`length` characters, almost all `|`: one hexadecimal digit in 64 keeps the part under the 200:1 ratio.

    SPEC-019 asks for strings of `|` only; 1,900 identical strings compress about 1,000:1 and the ratio limit would
    refuse the sheet part, so the run could not reach its subject. The escaped size is within 2% of the all-pipe case.
    """
    return spaced(index, "|", length)


def at_limit_workbook(strings=1900, length=32_767):
    """One sheet of `strings` inline strings of exactly `length` characters, almost all `|`."""
    rows = [row(index + 1, c(f"A{index + 1}", inline=pipe_text(index, length))) for index in range(strings)]
    return small_workbook(rows)


def at_limit_csv(records=750, length=32_767):
    """`records` records of two comma-separated fields of `length` characters: `\\` with a hexadecimal digit after
    every 64, so that the delimiter rule finds the comma (fields of `|` would make the pipe the delimiter)."""
    return "".join(f"{spaced(2 * index, chr(92), length)},{spaced(2 * index + 1, chr(92), length)}\n"
                   for index in range(records)).encode()


# -- CSV (AC-9, AC-10) -------------------------------------------------------------------------

RECORDS = [
    ["Имя", "Қала", "Сумма", "Дата"],
    ["Айгүл", "Астана", "1,5", "2025-01-02"],
    ["Ғалым", "Қарағанды", "2", "03.04.2025"],
    ["Нұрлан", "Өскемен", "3,25", "2025-05-06 07:08"],
    ["Ұлан", "Шымкент", "4", "2025-05-07"],
    ["Һаула", "Іле", "5", "2025-05-08"],
    ["Дина", "Орал", "6", "2025-05-09"],
    ["Тимур", "Ақтау", "7", "2025-05-10"],
    ["Мадина", "Атырау", "8", "2025-05-11"],
    ["Арман", "Павлодар", "9", "2025-05-12"],
    ["Жанар", "Семей", "10", "2025-05-13"],
    ["Серік", "Тараз", "11", "2025-05-14"],
]
RUSSIAN_RECORDS = [[v.replace("ә", "а").replace("ғ", "г").replace("қ", "к").replace("ң", "н").replace("ө", "о")
                    .replace("ұ", "у").replace("ү", "у").replace("һ", "х").replace("і", "и").replace("Ғ", "Г")
                    .replace("Қ", "К").replace("Ө", "О").replace("Ұ", "У").replace("Һ", "Х").replace("І", "И")
                    for v in record] for record in RECORDS]


def csv_text(records, delimiter=",", newline="\n"):
    def field(value):
        if any(ch in value for ch in (delimiter, '"', "\n", "\r")):
            return '"' + value.replace('"', '""') + '"'
        return value
    return newline.join(delimiter.join(field(v) for v in record) for record in records) + newline


def csv_variants():
    """The same 12 records under each dialect, encoding and line end."""
    text = csv_text(RECORDS)
    return {
        "comma": text.encode(),
        "semicolon": csv_text(RECORDS, ";").encode(),
        "tab": csv_text(RECORDS, "\t").encode(),
        "pipe": csv_text(RECORDS, "|").encode(),
        "sep_line": ("sep=;\n" + csv_text(RECORDS, ";")).encode(),
        "bom": b"\xef\xbb\xbf" + text.encode(),
        "utf16le": b"\xff\xfe" + text.encode("utf-16-le"),
        "utf16be": b"\xfe\xff" + text.encode("utf-16-be"),
        "crlf": csv_text(RECORDS, newline="\r\n").encode(),
        "cr": csv_text(RECORDS, newline="\r").encode(),
    }


def csv_large(rows=50_001, columns=4):
    lines = ["id;name;amount;when"]
    for index in range(1, rows):
        lines.append(f"{index};name{index % 7};{index % 100},{index % 10};2025-01-{index % 28 + 1:02d}")
    return ("\n".join(lines) + "\n").encode()


# -- the pre-merge amendment (AC-14 to AC-17) ----------------------------------------------

GENERAL_WHOLE = [  # (`v`, shown) in the order of AC-14: the example table of "General"
    ("123456789012", "123456789012"), ("987654321098", "987654321098"), ("100000000001", "100000000001"),
    ("-123456789012", "-123456789012"), ("-12345678901", "-12345678901"),
    ("999999999999999", "999999999999999"), ("1.23456789012E+11", "123456789012"),
    ("123456789012.0", "123456789012"), ("123456789012345.6", "123456789012346"),
    ("123456789012.5", "1.23457E+11"), ("-12345678901.5", "-1.2346E+10"), ("1E15", "1E+15"),
    ("999999999999999.9", "1E+15"), ("1234567890123456", "1.23457E+15"),
]
OVER_CAP_CODE = "0." + "0" * 40  # 41 digit placeholders, past the cap of 32
REVIEW_CODES = ["[Blue]General", OVER_CAP_CODE, '"Code: "@', "yyyy-mm-dd", "yyyy-mm-dd hh:mm"]
REVIEW_STYLE = {"blue": 1, "overcap": 2, "code": 3, "date": 4, "datetime": 5, "dxf_only": 6}
REVIEW_STYLES = (
    f'{XML_HEAD}<styleSheet xmlns="{NS_M}"><numFmts count="{len(REVIEW_CODES)}">'
    + "".join(f'<numFmt numFmtId="{165 + i}" formatCode="{_numfmt(code)}"/>' for i, code in enumerate(REVIEW_CODES))
    + '</numFmts><cellXfs count="7"><xf numFmtId="0"/>'
    + "".join(f'<xf numFmtId="{165 + i}"/>' for i in range(len(REVIEW_CODES)))
    + '<xf numFmtId="164"/></cellXfs><dxfs count="1"><dxf><numFmt numFmtId="164" formatCode="0.00%"/></dxf></dxfs>'
    "</styleSheet>")


def review_workbook() -> bytes:
    """AC-14: `review.xlsx`. Every expected value is in `REVIEW_EXPECTED`, written by hand."""
    book = Book()
    book.styles(REVIEW_STYLES)
    book.strings([""])
    rows = []
    for index, (value, _) in enumerate(GENERAL_WHOLE, 1):
        cells = [c(f"A{index}", value)]
        if index == 1:  # the same value under `[Blue]General` and under a code past the caps
            cells += [c("B1", GENERAL_WHOLE[3][0], s=1), c("C1", GENERAL_WHOLE[3][0], s=2)]
        if index == 2:
            cells += [c("B2", GENERAL_WHOLE[8][0], s=1), c("C2", GENERAL_WHOLE[8][0], s=2)]
        rows.append(row(index, *cells))
    # rows 1-14 hold the General values (rows 1 and 2 also hold B and C); the other cells sit in rows 15 onwards
    rows += [
        row(15, c("D15", None, "s"), c("E15", "", "s"), c("F15", " ", "s")),
        row(16, c("G16", 0, "s", s=3), c("H16", 0, "s", s=3)),
        row(17, c("H17", inline="kept")),
        row(18, c("A18", "45658.999999", s=4), c("B18", "45658.999999", s=5), c("C18", "45658.9999999999", s=4)),
        row(19, c("D19", "#N/A\u0085x", "e"), c("E19", "2025-01-02_x0001_", "d"), c("F19", "1_0\u0085")),
        row(20, c("A20", 7), c("B20", "1_0", f="1+1"), c("C20", inline="a_x0001_b"), c("D20", f="1")),
        row(21, c("B21", "0.5", s=6)),
    ]
    after = '<mergeCells count="1"><mergeCell ref="A20:D20"/></mergeCells>'
    book.sheet("Review", sheet_xml(rows, after=after))
    for name, state in (("Odd", "x y=1"), ("Upper", "HIDDEN"), ("Hid", "hidden"), ("Deep", "veryHidden")):
        book.sheet(name, sheet_xml([row(1, c("A1", inline=f"value {name}"))]), state=state)
    return book.build()


REVIEW_EXPECTED = {
    "sheet1": {**{f"A{i}": shown for i, (_, shown) in enumerate(GENERAL_WHOLE, 1)},
               "B1": "-123456789012", "C1": "-123456789012", "B2": "123456789012346", "C2": "123456789012346",
               "H17": "kept", "A18": "2025-01-01", "B18": "2025-01-02 00:00", "C18": "2025-01-02",
               "D19": "#N/Ax", "E19": "2025-01-02", "F19": "1_0", "A20": "7", "B21": "0.5"},
    "absent_columns": ["G"], "empty_cells": ["D15", "E15", "F15", "G16", "H16"],
    "counts": {"sheets": 5, "cells": 31, "controls_removed": 3, "values_invalid": 1, "formulas": 0,
               "formulas_without_value": 0, "merged_ranges": 1, "merged_hidden_values": 2, "hidden_sheets": 1,
               "very_hidden_sheets": 1, "formats_unsupported": 2, "texts_cut": 0, "dates_out_of_range": 0},
    "states": ["visible", "other", "other", "hidden", "veryHidden"],
}


def review_order_workbooks():
    """AC-14: a cell naming another row than its row's; and one after a row without `r`."""
    named = small_workbook([row(2, c("A5", 1))])
    unnumbered = small_workbook([row(1, c("A1", 1)), row(None, c("A3", 2))])
    return {"named_row": named, "unnumbered_row": unnumbered}


FORMATS_CODES = [
    '0"' + "x" * 253 + '"',                                                 # 1: 256 characters
    "0." + "0" * 31 + "%%%%" + '"' + "x" * 216 + '"',                      # 2: 255 characters, at every cap
    "0." + "0" * 32,                                                        # 3: 33 digit placeholders
    "0%%%%%",                                                               # 4a: five %
    "0%%%%",                                                                # 4b: four %
    "0." + "0" * 70_000,                                                    # 5: 70,002 characters
    "@" * 255,                                                              # 6: a text section
]
MAX_NEGATIVE = "-1.7976931348623157E308"


def formats_workbook(*, bulk_cells=0) -> bytes:
    """AC-15: `formats.xlsx`, one sheet, each of the codes on its value; with `bulk_cells`, a second sheet of
    that many cells under code 2 instead (values cycling between the two ends of the double range)."""
    book = Book()
    book.styles(f'{XML_HEAD}<styleSheet xmlns="{NS_M}"><numFmts count="{len(FORMATS_CODES)}">'
                + "".join(f'<numFmt numFmtId="{165 + i}" formatCode="{_numfmt(code)}"/>'
                          for i, code in enumerate(FORMATS_CODES))
                + f'</numFmts><cellXfs count="{1 + len(FORMATS_CODES)}"><xf numFmtId="0"/>'
                + "".join(f'<xf numFmtId="{165 + i}"/>' for i in range(len(FORMATS_CODES))) + "</cellXfs></styleSheet>")
    rows = [row(1, c("A1", "5", s=1)), row(2, c("A2", "1", s=2), c("B2", MAX_NEGATIVE, s=2)),
            row(3, c("A3", "1.5", s=3)), row(4, c("A4", "0.5", s=4), c("B4", "0.5", s=5)),
            row(5, c("A5", "1E300", s=6)), row(6, c("A6", inline="y" * 32_767, s=7))]
    book.sheet("Formats", sheet_xml(rows))
    return book.build()


def formats_expected():
    """The shown values of AC-15, by hand. `1` under code 2 is 10^8 written out; the negative value is the 15 digits
    of the double's maximum followed by 302 zeros."""
    tail = "%%%%" + "x" * 216
    return {"A1": "5", "A2": "100000000." + "0" * 31 + tail,
            "B2": "-179769313486232" + "0" * 302 + "." + "0" * 31 + tail,
            "A3": "1.5", "A4": "0.5", "B4": "50000000%%%%", "A5": "1E+300"}


def csv_decimal_files():
    """AC-17 files 1 to 9, as `name -> bytes`; the amounts are fictional."""
    amounts = [f"{1000 + i},50" for i in range(30)]
    small = [f"{10 + i % 90},30" for i in range(30)]
    dates = [f"{i % 9 + 1:02d}.02.2025" for i in range(30)]
    return {
        "owner1": "".join(f"{d};{a};{m}\r\n" for d, a, m in zip(dates, amounts, small)).encode(),
        "owner2": "".join(f"{d};{a};{m};Оплата, аванс\r\n" for d, a, m in zip(dates, amounts, small))
        .encode("cp1251"),
        "owner3": "".join(f"{a};12,30;7,5\r\n" for a in amounts).encode(),
        "numbers": b"1,2,3\n4,5,6\n",
        "gaps": b"a,b\n\n\nc,d\n",
        "utf32le": b"\xff\xfe\x00\x00" + "Привет;мир\n".encode("utf-32-le"),
        "utf32be": b"\x00\x00\xfe\xff" + "Привет;мир\n".encode("utf-32-be"),
        "names1251": "".join(f"Иванов, И.;Оплата, аванс;{a}\r\n" for a in amounts).encode("cp1251"),
        "comma_semicolon_text": "".join(f"{i},{i}.5,{i},ok; checked\n" for i in range(30)).encode(),
        "comma_pipe_text": "".join(f"{i},{i}.5,{i},a|b\n" for i in range(30)).encode(),
    }


def whole_sheet_pictures_workbook(pictures=10_000, rows=100_000, columns=10) -> bytes:
    """AC-16 run 7, in memory: `pictures` anchors over A1:XFD1048576 sharing one media part, over a sheet of `rows`
    rows of `columns` numbers each (`picture_text_expected` gives what rows 1 to 64 show)."""
    book = Book()
    book.defaults["png"] = "image/png"
    book.part("xl/media/image1.png", digits_png("4821"))
    anchors = [anchor(pic(index + 2, "rId1", name=f"P{index}"), (0, 0), (16383, 1_048_575)) for index in range(pictures)]
    book.part("xl/drawings/drawing1.xml", drawing_xml(anchors), DRAWING_CT)
    book.part("xl/drawings/_rels/drawing1.xml.rels", rels_xml([("rId1", f"{REL}/image", "../media/image1.png", False)]))
    book.sheet("Wide", sheet_xml([row(r, *[c(f"{chr(65 + k)}{r}", r * columns + k) for k in range(columns)])
                                  for r in range(1, rows + 1)], after='<drawing r:id="rIdD"/>'),
               rels=[("rIdD", f"{REL}/drawing", "../drawings/drawing1.xml", False)])
    return book.build()


def picture_text_expected(columns=10):
    """The shown text of rows 1 to 64 of that sheet, row by row, cells joined by ` | `, cut at 2,000 characters."""
    lines = [" | ".join(str(r * columns + k) for k in range(columns)) for r in range(1, 65)]
    return "\n".join(lines)[:2000]


# -- the language workbooks (SPEC-019 AC-18) -----------------------------------------------------------------

LANGUAGE_RU = [
    ["Склад", "Поставки шли без задержек", "Отгрузка", "Хранение", "Приёмка", "Мы обсудим это в пятницу"],
    ["Осень", "Новые стеллажи", "Ряды с номерами", "Свет в зале", "Весы", "Нужна проверка склада"],
    ["Зима", "Ящики для овощей", "Холодная секция", "Журнал смены", "Ключи", "Сдать в пятницу"],
    ["Весна", "Сорок новых ящиков", "Дальний угол", "Таблички", "Тележки", "Хватит денег и рук"],
    ["Лето", "Яблоки из сада", "Тёплая секция", "Список рядов", "Замки", "Ждём ответа от всех"],
    ["Октябрь", "Груши и сливы", "Боковой проход", "График работы", "Лампы там", "Решим вместе"],
    ["Ноябрь", "Цифры за месяц", "Главный склад", "Отчёт отдела", "Щиты и", "Покажем на встрече"],
    ["Декабрь", "Итоги года", "Малый склад", "План на зиму", "Полки", "Обсудим позже всё"],
]
LANGUAGE_EN = [
    ["Warehouse", "Deliveries arrived without delay", "Dispatch", "Storage", "Receiving", "We will discuss it on Friday"],
    ["Autumn", "The new shelves", "Rows with numbers", "Light in the hall", "Scales", "A check of the rows is needed"],
    ["Winter", "Boxes for the vegetables", "The cold section", "The shift log", "Keys", "Hand in the log on Friday"],
    ["Spring", "Forty new boxes", "The far corner", "Signs for the rows", "Carts and ladders", "There is enough money"],
    ["Summer", "Apples from the garden", "The warm section", "A list of the rows", "Locks and keys",
     "We wait for the answer"],
    ["October", "Pears and plums", "The side aisle", "The work schedule", "Lamps and the wires", "We decide together"],
    ["November", "The figures of the month", "The main warehouse", "The report of the team", "Panels of the hall",
     "We show it at the meeting"],
    ["December", "The results of the year", "The small warehouse", "The plan for the winter", "Shelves and boxes",
     "We talk about it later"],
]
LANGUAGE_FIGURE_ALT = "A picture containing diagram"
PCS_STYLES = (f'{XML_HEAD}<styleSheet xmlns="{NS_M}"><numFmts count="1"><numFmt numFmtId="164" '
              'formatCode="0 &quot;pcs&quot;"/></numFmts><cellXfs count="2"><xf numFmtId="0"/>'
              '<xf numFmtId="164"/></cellXfs></styleSheet>')


def _language_rows(table, extra=None):
    """The text cells as shared strings: the rows of XML and the strings. `extra(row_number)` gives more cells."""
    strings, rows = [], []
    for number, phrases in enumerate(table, 1):
        cells = []
        for column, phrase in enumerate(phrases):
            cells.append(c(f"{'ABCDEF'[column]}{number}", len(strings), "s"))
            strings.append(phrase)
        rows.append(row(number, *cells, *(extra(number) if extra else ())))
    return rows, strings


def _figure_book(rows, strings, *, name="Sheet1", figures=1, styles=None):
    """One workbook whose first sheet holds `rows` and the wordless figure, over cells and large enough to qualify;
    `figures` 2 adds a second sheet with a second, different drawing and the first drawing's bytes again."""
    book = Book()
    book.defaults["png"] = "image/png"
    if styles:
        book.styles(styles)
    book.strings(strings)
    first = language_fixtures.wordless_png()
    book.part("xl/media/image1.png", first)
    image = f"{REL}/image"
    book.part("xl/drawings/drawing1.xml", drawing_xml([anchor(pic(2, "rId1", alt=LANGUAGE_FIGURE_ALT), (0, 26), (4, 36))]),
              DRAWING_CT)
    book.part("xl/drawings/_rels/drawing1.xml.rels", rels_xml([("rId1", image, "../media/image1.png", False)]))
    book.sheet(name, sheet_xml(rows, after='<drawing r:id="rIdD"/>'),
               rels=[("rIdD", f"{REL}/drawing", "../drawings/drawing1.xml", False)])
    if figures > 1:
        book.part("xl/media/image2.png", language_fixtures.second_wordless_png())
        book.part("xl/media/image3.png", first)   # the first drawing's bytes, stored again in another part
        book.part("xl/drawings/drawing2.xml", drawing_xml([anchor(pic(2, "rId2"), (0, 2), (4, 12)),
                                                           anchor(pic(3, "rId3"), (0, 14), (4, 24))]), DRAWING_CT)
        book.part("xl/drawings/_rels/drawing2.xml.rels", rels_xml([("rId2", image, "../media/image2.png", False),
                                                                   ("rId3", image, "../media/image3.png", False)]))
        book.sheet("Second", sheet_xml([row(1, c("A1", inline="Second figure"))], after='<drawing r:id="rIdD"/>'),
                   rels=[("rIdD", f"{REL}/drawing", "../drawings/drawing2.xml", False)])
    return book.build()


def language_workbooks():
    """AC-18's six invented workbooks by name; every stated hint is asserted before a file is written."""
    ru_rows, ru_strings = _language_rows(LANGUAGE_RU)
    en_rows, en_strings = _language_rows(LANGUAGE_EN)
    ru_text = "\n\n".join(" ".join(r) for r in LANGUAGE_RU)
    language_fixtures.assert_hint("1", ru_text, "ru")
    assert language_fixtures.letters(ru_text) == (496, 0), language_fixtures.letters(ru_text)
    en_text = "\n\n".join(" ".join(r) for r in LANGUAGE_EN)
    language_fixtures.assert_hint("2", en_text, "en")
    assert language_fixtures.letters(en_text) == (0, 672), language_fixtures.letters(en_text)
    words = language_fixtures.SHORT.split(" ")
    short = [" ".join(words[:5]), " ".join(words[5:10]), " ".join(words[10:15]), " ".join(words[15:])]
    assert language_fixtures.letters(" ".join(short))[0] == 125
    language_fixtures.assert_hint("3", "\n\n".join(short), None)
    short_rows, short_strings = _language_rows([short[:2], short[2:]])

    def left_out(number):
        cells = [c(f"H{number}", number - 1, s=1)]
        cells.append(c(f"I{number}", (number - 1) % 2, "b"))
        return cells
    numbers = [row(number, c(f"H{number}", number - 1, s=1), c(f"I{number}", (number - 1) % 2, "b"))
               for number in range(9, 25)]
    left_rows, left_strings = _language_rows(LANGUAGE_RU, lambda number: left_out(number))
    left_rows = left_rows + numbers
    shown = " ".join(f"{number} pcs" for number in range(24)) + " " + " ".join(
        "TRUE" if number % 2 else "FALSE" for number in range(24)) + " Sheet1"
    language_fixtures.assert_hint("4 as read", ru_text, "ru")
    written = ru_text + "\n\n" + shown
    assert language_fixtures.letters(written) == (496, 185), language_fixtures.letters(written)
    language_fixtures.assert_hint("4 as shown", written, None)
    return {
        "lang-1-russian.xlsx": _figure_book(ru_rows, ru_strings),
        "lang-2-english.xlsx": _figure_book(en_rows, en_strings),
        "lang-3-short.xlsx": _figure_book(short_rows, short_strings),
        "lang-4-left-out.xlsx": _figure_book(left_rows, left_strings, name="Sheet1", styles=PCS_STYLES),
        "lang-5-two-pictures.xlsx": _figure_book(ru_rows, ru_strings, figures=2),
        "lang-6-no-picture.xlsx": small_workbook(ru_rows, strings=ru_strings),
    }


def write_all(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    files = {
        "main.xlsx": main_workbook(), "pictures.xlsx": picture_workbook(), "docx.xlsx": docx_bytes(),
        "cfb_encrypted.xlsx": cfb(True), "cfb_plain.xls": cfb(False), "html.xls": html_file(),
        "pk_only.xlsx": pk_without_directory(), "duplicate.xlsx": duplicate_member_names(),
        "encrypted_member.xlsx": encrypted_member_workbook(), "xlsb.xlsx": xlsb_like(),
        "strict.xlsx": strict_workbook(), "empty_sheet.xlsx": empty_sheet_workbook(),
        "cut.xlsx": cut_sheet_workbook(), "bad_ref.xlsx": bad_ref_workbook(),
        "out_of_order.xlsx": out_of_order_workbook(), "bad_shared.xlsx": bad_shared_string_workbook(),
        "outside_target.xlsx": outside_target_workbook(), "empty.xlsx": b"",
        "large.csv": csv_large(),
    }
    for name, data in csv_variants().items():
        files[f"{name}.csv"] = data
    files.update(language_workbooks())
    for name, data in files.items():
        (directory / name).write_bytes(data)
        print(name, hashlib.sha256(data).hexdigest(), len(data))


if __name__ == "__main__":
    write_all(sys.argv[1])
