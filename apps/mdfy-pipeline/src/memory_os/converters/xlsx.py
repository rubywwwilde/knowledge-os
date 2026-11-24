"""Read an XLSX workbook from its XML into one Markdown part per sheet, without opening it in a spreadsheet program.

The native layer is a pure function of the package bytes, the converter ID and the Python minor version.
Pictures are only located here; reading them with the page model is the caller's job
(`memory_os.sheet_reader`), and `render` places any readings it is given.
"""

import heapq
import re
import xml.etree.ElementTree as ET
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from operator import itemgetter

from ..markdown_escape import escape_inline

from . import pptx
from .pptx_package import Package, PptxError, classify_container
from .sheet_render import (DRAWING_BUDGET, build_body, KEPT_LINE, MAX_TEXT, PH, Accumulator, Cell, Ctx, Placement, block_escape,
                           header_yaml, normalize_block, remainder_unit, split_long)
from . import xlsx_package
from .xlsx_package import Budget, Stream, XlsxError, check_streamed, malformed, over_limit, translate
from .xlsx_values import (MAX_CODE, Format, builtin_format, canonical, clean_string, format_value, is_dirty,
                          over_cap_format, parse_format, parse_number, text_display)

READER = "xlsx-ooxml/2"

M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
R = f"{{{RNS}}}"
XDR = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
CX = "http://schemas.microsoft.com/office/drawing/2014/chartex"
STRICT = "http://purl.oclc.org/ooxml/"
URI_CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
WORKBOOK = f"{{{M}}}workbook"

MAIN_TYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml":
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel.sheet.macroEnabled.main+xml": "application/vnd.ms-excel.sheet.macroEnabled.12",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml":
        "application/vnd.openxmlformats-officedocument.spreadsheetml.template",
    "application/vnd.ms-excel.template.macroEnabled.main+xml": "application/vnd.ms-excel.template.macroEnabled.12",
}
BINARY_MAIN = "application/vnd.ms-excel.sheet.binary.macroEnabled.main"
SHEET_TYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml": "worksheet",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.chartsheet+xml": "chartsheet",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.dialogsheet+xml": "dialogsheet",
    "application/vnd.ms-excel.macrosheet+xml": "macrosheet",
    "application/vnd.ms-excel.intlmacrosheet+xml": "macrosheet",
}
UNSUPPORTED_PICTURE_TYPES = pptx.UNSUPPORTED_PICTURE_TYPES

MAX_DEPTH = xlsx_package.MAX_DEPTH
MAX_SHEETS = 1000
MAX_CELLS = 5_000_000
LANGUAGE_TEXT_LIMIT = 16_000   # PDF's cap on the eligible text it hints from
MAX_SHARED = 2_000_000
MAX_MERGES = 100_000
MAX_HYPERLINKS = 100_000
MAX_PICTURES = 10_000
MAX_DRAWING_OBJECTS = 20_000
MAX_CHARTS = 1000
MAX_CHART_BLOCK = 60_000
MAX_GROUP_DEPTH = 16
MAX_FILL_CELLS = 2000
MAX_NUMFMTS = 4096
MAX_XFS = 65_536
PICTURE_ROWS = 64  # rows of its anchor a picture collects native text from
PICTURE_TEXT = 2000
SHEET_STATES = ("visible", "hidden", "veryHidden")
MAX_NAME = 200
DECORATIVE_EMU = 457_200
MAX_REF_COLUMN, MAX_REF_ROW = 16384, 1_048_576

COUNTERS = ("sheets", "chart_sheets", "hidden_sheets", "very_hidden_sheets", "macro_sheets", "dialog_sheets", "cells",
            "formulas", "formulas_without_value", "values_invalid", "dates_out_of_range", "controls_removed",
            "rich_values", "merged_ranges", "merged_hidden_values", "hidden_rows", "hidden_columns", "hyperlinks",
            "links_dropped", "long_cells", "names_cut", "texts_cut", "formats_ambiguous", "formats_unsupported", "values_hidden", "drawing_blocks_not_sent", "large_sheets",
            "sheets_not_sent", "rows_not_sent", "rows_omitted", "comments", "threaded_comments", "data_validations",
            "conditional_formats", "header_footer", "tables", "pivot_tables", "external_links", "connections",
            "macros", "objects", "charts", "charts_from_cells", "charts_unread", "text_boxes", "drawn_unread",
            "other_unread", "pictures", "model_read", "visual_unread", "decorative", "duplicate", "linked")

_REF = re.compile(r"([A-Z]{1,3})([0-9]{1,7})")
_AREA = re.compile(r"\$?([A-Z]{1,3})\$?([0-9]{1,7})(?::\$?([A-Z]{1,3})\$?([0-9]{1,7}))?")
_ESCAPE_MARK = re.compile(r"\\([!-/:-@\[-`{-~])")


class NoteInvalid(Exception):
    """A saved note cannot be re-derived from the source."""


def column_number(text: str) -> int:
    number = 0
    for char in text:
        number = number * 26 + ord(char) - 64
    return number


def parse_ref(ref: str | None):
    """(row, column) of an A1 reference inside A1:XFD1048576, or None."""
    found = _REF.fullmatch(ref or "")
    if not found:
        return None
    column, row = column_number(found.group(1)), int(found.group(2))
    return (row, column) if 1 <= column <= MAX_REF_COLUMN and 1 <= row <= MAX_REF_ROW else None


def encode_target(raw: str) -> str | None:
    """A hyperlink target made safe for `(…)`, or None when it must not be shown as a link."""
    if len(raw) > 2000 or not raw.lower().startswith(("http:", "https:", "mailto:")):
        return None
    if any(ord(char) < 32 or ord(char) == 127 or (char.isspace() and char != " ") for char in raw):
        return None
    out = []
    for char in raw:
        if 33 <= ord(char) <= 126 and char not in "<>()|\\`":
            out.append(char)
        else:
            out.extend(f"%{byte:02X}" for byte in char.encode())
    return "".join(out)


# -- model ---------------------------------------------------------------------------------


@dataclass
class Picture:
    number: int
    sheet: int
    media_part: str | None
    declared_type: str | None
    qualifies: bool
    anchor: tuple | None  # (from_row, from_col, to_row, to_col), one-based; None for an absolute anchor
    native_text: str = ""


@dataclass
class DrawObject:
    kind: str  # chart, cx, content, text, drawn, other, pic, linked
    chart_part: str | None = None
    picture: Picture | None = None
    alt: str | None = None
    alt_cut: bool = False


@dataclass
class Sheet:
    ordinal: int
    name: str
    state: str
    part: str
    kind: str  # worksheet, chartsheet, dialogsheet, macrosheet
    rels: dict = field(default_factory=dict)
    drawing: str | None = None
    objects: list = field(default_factory=list)
    comment_parts: list = field(default_factory=list)
    threaded_parts: list = field(default_factory=list)
    scan: object = None
    columns: list = field(default_factory=list)
    wanted: set = field(default_factory=set)
    captured: dict = field(default_factory=dict)
    capture_lost: bool = False
    has_cells: bool = False
    has_content: bool = False


@dataclass
class Scan:
    cells: int = 0
    columns: set = field(default_factory=set)
    merges: list = field(default_factory=list)
    links: list = field(default_factory=list)
    hidden: bytearray = field(default_factory=lambda: bytearray(MAX_REF_COLUMN))  # one flag per column
    link_map: dict = field(default_factory=dict)
    hf_text: bool = False


@dataclass
class Native:
    ctx: Ctx
    main_type: str
    media_type: str
    properties: dict
    sheets: list[Sheet]
    placed: object
    pictures: list[Picture]
    package: Package
    size: int
    date_system: int
    order: list = field(default_factory=list)


@dataclass
class Rendered:
    body: str
    spans: list[dict]
    summary: dict[str, int]
    decisions: dict[int, tuple[str, str | None]]
    reading_ranges: dict[int, tuple[int, int]]
    prefix: str
    eligible_bytes: int
    placed: object


class Styles:
    """The number formats of a workbook. Codes are parsed at most once per conversion, on first use, and dropped
    with the workbook (SPEC-019, "Parsed codes are kept per conversion")."""

    def __init__(self):
        self.numfmts: dict[int, str | None] = {}  # None: a code past the length cap, never kept
        self.xfs: list[int] = []
        self.cache: dict[int, Format] = {}
        self.codes: dict[str, Format] = {}

    def format(self, index: int) -> Format:
        found = self.cache.get(index)
        if found is None:
            number = self.xfs[index] if 0 <= index < len(self.xfs) else 0
            if number in self.numfmts:
                code = self.numfmts[number]
                found = over_cap_format() if code is None else parse_format(code, self.codes)
            else:
                found = builtin_format(number, self.codes)
            self.cache[index] = found
        return found


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# -- opening -------------------------------------------------------------------------------


class Book:
    def __init__(self, data: bytes, event):
        self.data = data
        self.event = event
        self.ctx = Ctx("xlsx", COUNTERS)
        self.strings: list[str] = []
        self.dirty: set[int] = set()
        self.cut: set[int] = set()
        self.styles = Styles()
        self.sheets: list[Sheet] = []
        self.properties: dict = {}
        self.pictures: list[Picture] = []
        self.order: list = []  # note order: a Picture, or the sheet ordinal of a linked picture
        self.chart_total = 0
        self.drawing_total = 0
        self.language_rows: list[str] = []    # the text cells of each row, collected by the second pass
        self.language_boxes: list[str] = []   # the paragraphs of the text boxes, in note order
        self.language_length = 0
        self.budget = Budget()
        self.date_system = 1900
        self.overrides: dict = {}
        self.defaults: dict = {}
        self.main_type = ""
        self.media_type = ""

    def add_language(self, text: str, box: bool = False) -> None:
        """Keep one part of the text the language hint reads, until the cut (SPEC-019, "Language of the picture
        readings"): a row's text cells joined by a space, or one paragraph of a text box."""
        if self.language_length > LANGUAGE_TEXT_LIMIT or not text:
            return
        self.language_length += len(text) + 2
        (self.language_boxes if box else self.language_rows).append(text)

    def language_text(self) -> str:
        """The collected text, cell rows first, then the text-box paragraphs, joined by a blank line and cut."""
        return "\n\n".join(self.language_rows + self.language_boxes)[:LANGUAGE_TEXT_LIMIT]

    def by_name(self) -> dict:
        if not hasattr(self, "_by_name"):
            self._by_name = {}
            for sheet in self.sheets:
                self._by_name.setdefault(sheet.name.lower(), sheet)
        return self._by_name

    def content_type(self, part: str) -> str | None:
        found = self.overrides.get(part.lower())
        if found:
            return found
        extension = part.rsplit(".", 1)[-1].lower() if "." in part else ""
        return self.defaults.get(extension)


def refuse_container(data: bytes) -> None:
    kind = classify_container(data)
    if kind == "empty":
        raise XlsxError("empty_source")
    if kind == "encrypted":
        raise XlsxError("xlsx_encrypted")
    if kind == "legacy":
        raise XlsxError("xlsx_legacy_binary")
    if kind == "other":
        raise XlsxError("xlsx_not_workbook")


def open_book(data: bytes, event) -> Book:
    """Inspect the package and read its structure: workbook, styles, shared strings, drawings and charts."""
    book = Book(data, event)
    try:
        return _open(book)
    except PptxError as error:
        raise translate(error) from None


def _open(book: Book) -> Book:
    data, event, ctx = book.data, book.event, book.ctx
    package = Package(data)
    book.package = package
    overrides, defaults = package.content_types()
    book.overrides, book.defaults = overrides, defaults
    office = [rel for rel in package.package_relationships().values() if rel.kind == "officeDocument"]
    if not office or office[0].external:
        raise XlsxError("xlsx_not_workbook")
    main = office[0].target
    if office[0].type.startswith(STRICT):
        raise XlsxError("xlsx_strict_unsupported")
    main_type = overrides.get(main.lower()) or defaults.get(main.rsplit(".", 1)[-1].lower() if "." in main else "")
    if main_type == BINARY_MAIN:
        raise XlsxError("xlsx_binary_unsupported")
    if main_type not in MAIN_TYPES:
        raise XlsxError("xlsx_not_workbook")
    root = package.xml(main)
    if root.tag.startswith(f"{{{STRICT}"):
        raise XlsxError("xlsx_strict_unsupported")
    if root.tag != WORKBOOK:
        raise XlsxError("xlsx_not_workbook")
    book.main_type, book.media_type = main_type, MAIN_TYPES[main_type]
    properties = root.find(f"{{{M}}}workbookPr")
    book.date_system = 1904 if properties is not None and properties.get("date1904") in ("1", "true") else 1900
    listed = root.findall(f"{{{M}}}sheets/{{{M}}}sheet")
    if len(listed) > MAX_SHEETS:
        raise over_limit("sheets")
    rels = package.relationships(main)
    book.properties = _core_properties(package)
    macros = any(rel.kind == "vbaProject" for rel in rels.values()) or package.find("xl/vbaProject.bin") is not None
    ctx.counts["macros"] = 1 if macros else 0
    ctx.counts["external_links"] = sum(1 for rel in rels.values() if rel.kind == "externalLink")
    ctx.counts["connections"] = sum(1 for rel in rels.values() if rel.kind == "connections")
    for ordinal, element in enumerate(listed, 1):
        rel = rels.get(element.get(R + "id") or "")
        if rel is None or rel.external:
            raise malformed("target")
        kind = SHEET_TYPES.get(book.content_type(rel.target) or "")
        if kind is None:
            kind = {"worksheet": "worksheet", "chartsheet": "chartsheet", "dialogsheet": "dialogsheet",
                    "macrosheet": "macrosheet"}.get(rel.kind)
        if kind is None:
            raise malformed("target")
        name = " ".join([element.get("name") or ""])
        if len(name) > MAX_NAME:
            name = name[:MAX_NAME] + " …"
            ctx.counts["names_cut"] += 1
        state = element.get("state")
        if state is None:
            state = "visible"
        elif state not in SHEET_STATES:
            state = "other"  # never the raw attribute: it would reach the trace
        book.sheets.append(Sheet(ordinal, name, state, rel.target, kind))
    ctx.counts["sheets"] = len(book.sheets)
    for sheet in book.sheets:
        ctx.counts["chart_sheets"] += sheet.kind == "chartsheet"
        ctx.counts["macro_sheets"] += sheet.kind == "macrosheet"
        ctx.counts["dialog_sheets"] += sheet.kind == "dialogsheet"
        ctx.counts["hidden_sheets"] += sheet.state == "hidden"
        ctx.counts["very_hidden_sheets"] += sheet.state == "veryHidden"
    event(9, "XLSX_INSPECTED", main_type=("template" if "template" in main_type else "workbook") + ("_macro" if "macroEnabled" in main_type else ""), members=package.member_count(),
          sheets=len(book.sheets), date_system=book.date_system)
    del root

    streamed = []
    styles = next((rel.target for rel in rels.values() if rel.kind == "styles" and not rel.external), None)
    shared = next((rel.target for rel in rels.values() if rel.kind == "sharedStrings" and not rel.external), None)
    for sheet in book.sheets:
        if sheet.kind in ("worksheet", "chartsheet"):
            sheet.rels = package.relationships(sheet.part)
        if sheet.kind != "worksheet":
            continue
        streamed.append((sheet.part, 2))
        for rel in sheet.rels.values():
            if rel.external:
                continue
            if rel.kind == "comments":
                sheet.comment_parts.append(rel.target)
            elif rel.kind == "threadedComment":
                sheet.threaded_parts.append(rel.target)
            elif rel.kind == "table":
                ctx.counts["tables"] += 1
            elif rel.kind == "pivotTable":
                ctx.counts["pivot_tables"] += 1
            elif rel.kind == "queryTable":
                ctx.counts["connections"] += 1
            elif rel.kind == "drawing":
                sheet.drawing = rel.target
        streamed.extend((part, 1) for part in sheet.comment_parts + sheet.threaded_parts)
    for sheet in book.sheets:
        if sheet.kind == "chartsheet":
            for rel in sheet.rels.values():
                if rel.kind == "drawing" and not rel.external:
                    sheet.drawing = rel.target
    streamed.extend((part, 1) for part in (styles, shared) if part)
    declared = check_streamed(package, streamed)
    event(9, "XLSX_PARTS_CHECKED", streamed_parts=len(streamed), declared_bytes=declared)

    if styles:
        _read_styles(package, styles, book.styles, book.budget)
    if shared:
        _read_shared_strings(book, shared)
    event(9, "XLSX_SHARED_STRINGS_READ", strings=len(book.strings), characters=sum(len(s) for s in book.strings))
    for sheet in book.sheets:
        for part in sheet.comment_parts:
            ctx.counts["comments"] += _count_elements(package, part, "comment", book.budget)
        for part in sheet.threaded_parts:
            ctx.counts["threaded_comments"] += _count_elements(package, part, "threadedComment", book.budget)
    _scan_drawings(book)
    return book


def _core_properties(package: Package) -> dict:
    rel = next((rel for rel in package.package_relationships().values()
                if rel.kind == "core-properties" and not rel.external), None)
    if rel is None:
        return {}
    root = package.xml(rel.target)
    found = {}
    title = root.find("{http://purl.org/dc/elements/1.1/}title")
    if title is not None and title.text:
        text = " ".join(re.sub("[\x00-\x1f\x7f-\x9f]", " ", title.text).split())[:240]
        if text:
            found["title"] = text
    for key in ("created", "modified"):
        node = root.find(f"{{http://purl.org/dc/terms/}}{key}")
        value = _utc(node.text) if node is not None and node.text else None
        if value:
            found[key] = value
    return found


_W3C = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d)(?:\.\d+)?)?(Z|[+-]\d\d:\d\d)?")


def _utc(text: str) -> str | None:
    from datetime import datetime, timedelta, timezone
    found = _W3C.fullmatch(text.strip())
    if not found:
        return None
    year, month, day, hour, minute, second, zone = found.groups()
    try:
        moment = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second or 0),
                          tzinfo=timezone.utc)
    except ValueError:
        return None
    if zone and zone != "Z":
        offset = timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6]))
        moment = moment - offset if zone[0] == "+" else moment + offset
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _count_elements(package: Package, part: str, local: str, budget: Budget) -> int:
    count = 0

    def start(name, attributes):
        nonlocal count
        if name.rpartition(" ")[2] == local:
            count += 1

    Stream(package, part, start, lambda name: None, budget=budget).run()
    return count


def _read_styles(package: Package, part: str, styles: Styles, budget: Budget) -> None:
    """Only `styleSheet/numFmts/numFmt` and the `numFmtId` of each `styleSheet/cellXfs/xf` are kept; a `numFmt`
    anywhere else (inside `dxfs`, for conditional formats) is ignored. At most 4,096 and 65,536 of them."""
    stack: list[str] = []
    NUMFMTS, NUMFMT, CELLXFS, XF, SHEET = (f"{M} numFmts", f"{M} numFmt", f"{M} cellXfs", f"{M} xf",
                                          f"{M} styleSheet")
    seen = {"numfmts": 0}

    def start(name, attributes):
        stack.append(name)
        depth = len(stack)
        if name == NUMFMT and depth == 3 and stack[1] == NUMFMTS and stack[0] == SHEET:
            seen["numfmts"] += 1
            if seen["numfmts"] > MAX_NUMFMTS:
                raise over_limit("styles")
            code = attributes.get("formatCode") or ""
            styles.numfmts[_int(attributes.get("numFmtId"), -1)] = code if len(code) <= MAX_CODE else None
        elif name == XF and depth == 3 and stack[1] == CELLXFS and stack[0] == SHEET:
            if len(styles.xfs) >= MAX_XFS:
                raise over_limit("styles")
            styles.xfs.append(_int(attributes.get("numFmtId")))

    def end(name):
        stack.pop()

    Stream(package, part, start, end, budget=budget).run()


def _read_shared_strings(book: Book, part: str) -> None:
    strings, dirty, cut = book.strings, book.dirty, book.cut
    SI, T, RUN, PHONETIC = f"{M} si", f"{M} t", f"{M} r", f"{M} rPh"
    stack: list[str] = []
    buffer: list[str] = []
    state = {"length": 0, "cut": False, "capture": False}

    def start(name, attributes):
        stack.append(name)
        if name == SI:
            if len(strings) >= MAX_SHARED:
                raise over_limit("shared_strings")
            buffer.clear()
            state["length"], state["cut"] = 0, False
        elif name == T:
            parent = stack[-2] if len(stack) > 1 else ""
            grand = stack[-3] if len(stack) > 2 else ""
            state["capture"] = parent == SI or (parent == RUN and grand == SI)

    def text(data):
        if state["capture"]:
            room = MAX_TEXT - state["length"]
            if room <= 0:
                state["cut"] = True
                return
            if len(data) > room:
                data = data[:room]
                state["cut"] = True
            buffer.append(data)
            state["length"] += len(data)

    def end(name):
        stack.pop()
        if name == T:
            state["capture"] = False
        elif name == SI:
            value = "".join(buffer)
            index = len(strings)
            strings.append(value)
            if state["cut"]:
                cut.add(index)
            if is_dirty(value):
                dirty.add(index)

    Stream(book.package, part, start, end, text, budget=book.budget).run()
    del PHONETIC


# -- drawings ------------------------------------------------------------------------------


def _anchor_info(anchor):
    def cell(node):
        if node is None:
            return None
        row, col = node.find(XDR + "row"), node.find(XDR + "col")
        if row is None or col is None:
            return None
        row_n, col_n = pptx.to_int((row.text or "").strip()), pptx.to_int((col.text or "").strip())
        return (row_n + 1, col_n + 1) if row_n is not None and col_n is not None and row_n >= 0 and col_n >= 0 \
            else None

    extent = anchor.find(XDR + "ext")
    size = None
    if extent is not None:
        width, height = pptx.to_int(extent.get("cx")), pptx.to_int(extent.get("cy"))
        size = (width, height) if width is not None and height is not None else None
    start = cell(anchor.find(XDR + "from"))
    end = cell(anchor.find(XDR + "to"))
    if anchor.tag == XDR + "absoluteAnchor":
        return None, size
    if start is None:
        return None, size
    return (start + (end or start)), size


def _group_scale(group):
    transform = group.find(f"{XDR}grpSpPr/{A}xfrm")
    if transform is None:
        return 1.0, 1.0
    extent, child = transform.find(A + "ext"), transform.find(A + "chExt")
    if extent is None or child is None:
        return 1.0, 1.0
    values = [pptx.to_int(node.get(name)) for node, name in ((extent, "cx"), (child, "cx"), (extent, "cy"),
                                                              (child, "cy"))]
    if None in values:
        return 1.0, 1.0
    return (values[0] / values[1] if values[1] else 1.0, values[2] / values[3] if values[3] else 1.0)


def walk_drawing(root):
    """Yield (kind, element, scales, (anchor cells, anchor size)) for each drawn object, groups depth-first."""
    for anchor in root:
        if anchor.tag not in (XDR + "twoCellAnchor", XDR + "oneCellAnchor", XDR + "absoluteAnchor"):
            continue
        yield from _children(anchor, (), _anchor_info(anchor), 0)


def _children(parent, scales, info, depth):
    for child in parent:
        tag = child.tag
        if tag == XDR + "sp":
            yield "sp", child, scales, info
        elif tag == XDR + "cxnSp":
            yield "drawn", child, scales, info
        elif tag == XDR + "pic":
            yield "pic", child, scales, info
        elif tag == XDR + "graphicFrame":
            yield "frame", child, scales, info
        elif tag == XDR + "grpSp":
            if depth + 1 > MAX_GROUP_DEPTH:
                raise over_limit("depth")
            yield from _children(child, scales + (_group_scale(child),), info, depth + 1)
        elif tag == MC + "AlternateContent":
            yield "alt", child, scales, info
        elif tag == XDR + "contentPart":
            yield "other", child, scales, info


def _chart_target(frame) -> tuple[str, str | None]:
    """("chart", relationship id), ("cx", None) or ("other", None) for a graphic frame."""
    data = frame.find(f"{A}graphic/{A}graphicData")
    if data is None:
        return "other", None
    if any(node.tag.startswith(f"{{{CX}}}") for node in data):
        return "cx", None
    if data.get("uri") == URI_CHART:
        node = data.find(C + "chart")
        if node is not None and node.get(R + "id"):
            return "chart", node.get(R + "id")
    return "other", None


def _size_qualifies(element, scales, info) -> bool:
    properties = element.find(XDR + "spPr")
    extent = properties.find(f"{A}xfrm/{A}ext") if properties is not None else None
    width = height = None
    if extent is not None:
        width, height = pptx.to_int(extent.get("cx")), pptx.to_int(extent.get("cy"))
    if width is None or height is None:
        size = info[1]
        if size is None:
            return True
        width, height = size
    for scale_x, scale_y in scales:
        width, height = width * scale_x, height * scale_y
    return not (width <= DECORATIVE_EMU and height <= DECORATIVE_EMU)


def _alt(element, path: str):
    node = element.find(path)
    raw = (node.get("descr") or "") if node is not None else ""
    return raw


def _scan_drawings(book: Book) -> None:
    """Step 1: record every drawing's objects, the pictures' facts and the cells that charts and pictures need."""
    package = book.package
    by_name = book.by_name()
    for sheet in book.sheets:
        if sheet.drawing is None:
            continue
        root = package.xml(sheet.drawing)
        rels = package.relationships(sheet.drawing)
        for kind, element, scales, info in walk_drawing(root):
            book.drawing_total += 1
            if book.drawing_total > MAX_DRAWING_OBJECTS:
                raise over_limit("drawing_objects")
            sheet.objects.append(_describe(book, sheet, rels, kind, element, scales, info, by_name))
        del root
    for sheet in book.sheets:
        sheet.has_content = any(obj.kind in ("chart", "cx", "text", "pic", "linked") for obj in sheet.objects)


def _describe(book, sheet, rels, kind, element, scales, info, by_name) -> DrawObject:
    package = book.package
    if kind == "frame":
        kind, rid = _chart_target(element)
        if kind == "chart":
            rel = rels.get(rid)
            if rel is None or rel.external:
                raise malformed("target")
            book.chart_total += 1
            if book.chart_total > MAX_CHARTS:
                raise over_limit("charts")
            root = package.xml(rel.target)
            for ref in _unfilled(root):
                target = _area(ref, book, by_name)
                if target is not None:
                    owner, cells = target
                    owner.wanted.update(cells)
            return DrawObject("chart", chart_part=rel.target)
        return DrawObject(kind)
    if kind == "alt":
        has_cx = any(node.tag.startswith(f"{{{CX}}}") for node in element.iter())
        return DrawObject("cx" if has_cx else "content")
    if kind == "sp":
        body = element.find(XDR + "txBody")
        if body is not None and any(text.strip() for _, text in pptx.paragraphs(body)):
            return DrawObject("text")
        return DrawObject("drawn")
    if kind == "pic":
        blip = element.find(f"{XDR}blipFill/{A}blip")
        embed = blip.get(R + "embed") if blip is not None else None
        link = blip.get(R + "link") if blip is not None else None
        if blip is None or (embed is None and link is None):
            return DrawObject("other")
        alt = _alt(element, f"{XDR}nvPicPr/{XDR}cNvPr")
        alt_cut = len(alt) > MAX_TEXT
        alt = alt[:MAX_TEXT]
        media = declared = None
        linked = embed is None
        if embed is not None:
            rel = rels.get(embed)
            if rel is None:
                raise malformed("target")
            if rel.external:
                linked = True
            else:
                media, declared = rel.target, book.content_type(rel.target)
        if linked:
            book.order.append(sheet.ordinal)
            return DrawObject("linked", alt=alt or None, alt_cut=alt_cut)
        book.pictures.append(Picture(len(book.pictures) + 1, sheet.ordinal, media, declared,
                                     _size_qualifies(element, scales, info), info[0]))
        book.order.append(book.pictures[-1])
        if len(book.pictures) > MAX_PICTURES:
            raise over_limit("pictures")
        return DrawObject("pic", picture=book.pictures[-1], alt=alt or None, alt_cut=alt_cut)
    return DrawObject(kind)


def _unfilled(root):
    """The `c:strRef` and `c:numRef` elements that have a formula and no cache."""
    for ref in root.iter():
        if ref.tag in (C + "strRef", C + "numRef"):
            has_cache = ref.find(C + "strCache") is not None or ref.find(C + "numCache") is not None
            if ref.find(C + "f") is not None and not has_cache:
                yield ref


def _area(ref, book: Book, by_name):
    """(sheet, [(row, column), ...]) when the reference is one area on one row or column of a worksheet here."""
    formula = (ref.find(C + "f").text or "").strip()
    sheet_name, bang, cells = formula.rpartition("!")
    if not bang:
        return None
    if sheet_name.startswith("'") and sheet_name.endswith("'") and len(sheet_name) >= 2:
        sheet_name = sheet_name[1:-1].replace("''", "'")
    sheet = by_name.get(sheet_name.lower())
    if sheet is None or sheet.kind != "worksheet":
        return None
    found = _AREA.fullmatch(cells)
    if not found:
        return None
    first = parse_ref(found.group(1) + found.group(2))
    last = parse_ref((found.group(3) or found.group(1)) + (found.group(4) or found.group(2)))
    if first is None or last is None or last[0] < first[0] or last[1] < first[1]:
        return None
    if first[0] != last[0] and first[1] != last[1]:
        return None
    count = (last[0] - first[0] + 1) * (last[1] - first[1] + 1)
    if count > MAX_FILL_CELLS:
        return None
    return sheet, [(row, col) for row in range(first[0], last[0] + 1) for col in range(first[1], last[1] + 1)]


# -- worksheets ----------------------------------------------------------------------------


_KIND = {f"{M} {local}": local for local in (
    "c", "row", "v", "is", "rPh", "t", "f", "sheetData", "mergeCell", "hyperlink", "col", "dataValidation",
    "conditionalFormatting", "control", "oleObject", "headerFooter")}


WHITE = " \t\r\n"
ONES = b"\x01" * MAX_REF_COLUMN
_COLUMN = itemgetter(0)  # a Cell's column


def _range_key(item):
    return item[0], item[1]


def check_merges(merges) -> None:
    """Two merged ranges of one sheet that share a cell are `xlsx_malformed` (`check=merge`), in O(m log m): the
    ranges are swept by first row, and the ranges open at a row cannot share a column, so a new range is compared
    only with its neighbours by first column."""
    active: list = []  # (first column, last column) of the open ranges, ordered
    expiry: list = []  # (last row, first column)
    for first_row, first_col, last_row, last_col, _ in sorted(merges, key=_range_key):
        while expiry and expiry[0][0] < first_row:
            del active[bisect_left(active, (heapq.heappop(expiry)[1],))]
        at = bisect_left(active, (first_col,))
        if (at and active[at - 1][1] >= first_col) or (at < len(active) and active[at][0] <= last_col):
            raise malformed("merge")
        active.insert(at, (first_col, last_col))
        heapq.heappush(expiry, (last_row, first_col))


class _Cover:
    """The merged ranges that cover the current row, ordered by first column (a strict order once overlaps are
    refused). A range enters at the first row element read at or after its first row and leaves after its last
    row; a cell's range is found by binary search on its column."""

    def __init__(self, ranges):
        self.pending = sorted(ranges, key=_range_key)
        self.position = 0
        self.active: list = []  # (first column, last column, first row)
        self.expiry: list = []  # (last row, first column)

    def at(self, row: int) -> None:
        active, expiry, pending = self.active, self.expiry, self.pending
        while expiry and expiry[0][0] < row:
            del active[bisect_left(active, (heapq.heappop(expiry)[1],))]
        while self.position < len(pending) and pending[self.position][0] <= row:
            first_row, first_col, last_row, last_col, _ = pending[self.position]
            self.position += 1
            if last_row >= row:
                active.insert(bisect_left(active, (first_col,)), (first_col, last_col, first_row))
                heapq.heappush(expiry, (last_row, first_col))

    def covers(self, row: int, col: int) -> bool:
        """Whether the cell lies in a range other than as its top-left cell."""
        active = self.active
        if not active:
            return False
        at = bisect_right(active, (col, MAX_REF_ROW)) - 1
        if at < 0:
            return False
        first_col, last_col, first_row = active[at]
        return last_col >= col and not (row == first_row and col == first_col)


class _PictureText:
    """The shown text under each picture's anchor, from at most the first 64 rows of the anchor's span that hold a
    shown cell, and at most 2,000 characters; in a row the cells under the anchor are found by binary search."""

    def __init__(self, pictures):
        self.pending = sorted(((p.anchor[0], p) for p in pictures), key=lambda item: (item[0], item[1].number))
        self.position = 0
        self.active: list = []  # [picture, rows seen, length, parts]
        self.found: dict[int, list[str]] = {}

    def visit(self, row: int, cells) -> None:
        pending = self.pending
        while self.position < len(pending) and pending[self.position][0] <= row:
            picture = pending[self.position][1]
            self.position += 1
            parts: list[str] = []
            self.found[picture.number] = parts
            self.active.append([picture, 0, 0, parts])
        if not self.active:
            return
        keep = []
        for entry in self.active:
            picture = entry[0]
            _, c1, r2, c2 = picture.anchor
            if row > r2:
                continue
            entry[1] += 1
            low = bisect_left(cells, c1, key=_COLUMN)
            high = bisect_right(cells, c2, key=_COLUMN)
            if low < high:
                line = " | ".join(cell.text for cell in cells[low:high])
                entry[3].append(line)
                entry[2] += len(line) + 1
            if entry[1] < PICTURE_ROWS and entry[2] < PICTURE_TEXT:
                keep.append(entry)
        self.active = keep

    def text(self, number: int) -> str:
        return "\n".join(self.found.get(number, []))[:PICTURE_TEXT]


class WorksheetReader:
    """Stream one worksheet part. Pass one counts and records structure; pass two renders rows."""

    def __init__(self, book: Book, sheet: Sheet, second: bool, scan: Scan, acc: Accumulator | None = None):
        self.book = book
        self.sheet = sheet
        self.second = second
        self.scan = scan
        self.acc = acc
        self.ctx = book.ctx
        self.row = 0
        self.prev_row = 0
        self.col = 0
        self.prev_col = 0
        self.cells: list[Cell] = []
        self.row_texts: list[str] = []   # the stored strings of the row's text cells, for the language hint
        self.row_values = False
        self.row_hidden = False
        self.cell = None
        self.collect = None
        self.in_is = self.in_rph = self.in_t = False
        self.v: list[str] = []
        self.v_len = 0
        self.v_cut = False
        self.i_text: list[str] = []
        self.i_len = 0
        self.i_cut = False
        self.in_sheetdata = False
        self.in_hf = False
        self.depth = 0
        self.links = {}
        self.budget = None if second else book.budget  # the elements of the first pass are counted
        self.cover = None
        self.pictures = None
        if second:
            self.links = scan.link_map
            self.cover = _Cover(scan.merges) if scan.merges else None
            anchored = [p for p in book.pictures if p.sheet == sheet.ordinal and p.anchor is not None]
            self.pictures = _PictureText(anchored) if anchored else None

    # -- handlers --------------------------------------------------------------------------

    def start(self, name, attributes):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise over_limit("depth")
        budget = self.budget
        if budget is not None:
            budget.used += 1
            if budget.used > budget.limit:
                raise over_limit("elements")
        kind = _KIND.get(name)
        if kind is None:
            if self.in_hf and name.startswith(M):
                self.collect = "hf"
            return
        if self.in_sheetdata:
            if kind == "c":
                self._start_cell(attributes)
            elif kind == "row":
                self._start_row(attributes)
            elif kind == "v":
                self.collect = "v"
                self.v.clear()
                self.v_len = 0
                self.v_cut = False
            elif kind == "is":
                self.in_is = True
                self.i_text.clear()
                self.i_len = 0
                self.i_cut = False
            elif kind == "rPh":
                self.in_rph = True
            elif kind == "t" and self.in_is and not self.in_rph:
                self.in_t = True
            elif kind == "f":
                if self.cell is not None:
                    self.cell["f"] = True
            return
        if kind == "sheetData":
            self.in_sheetdata = True
        elif self.second:
            return
        elif kind == "mergeCell":
            self._merge(attributes)
        elif kind == "hyperlink":
            self._hyperlink(attributes)
        elif kind == "col":
            low, high = _int(attributes.get("min")), _int(attributes.get("max"))
            if attributes.get("hidden") in ("1", "true") and 0 < low <= high and low <= MAX_REF_COLUMN:
                high = min(high, MAX_REF_COLUMN)
                self.scan.hidden[low - 1:high] = ONES[:high - low + 1]  # one map of flags, no list of entries
        elif kind == "dataValidation":
            self.ctx.counts["data_validations"] += 1
        elif kind == "conditionalFormatting":
            self.ctx.counts["conditional_formats"] += 1
        elif kind in ("control", "oleObject"):
            self.ctx.counts["objects"] += 1
        elif kind == "headerFooter":
            self.in_hf = True

    def end(self, name):
        self.depth -= 1
        kind = _KIND.get(name)
        if kind is None:
            if self.in_hf:
                self.collect = None
            return
        if kind == "sheetData":
            self.in_sheetdata = False
        elif kind == "headerFooter":
            self.in_hf = False
        elif not self.in_sheetdata:
            if self.in_hf:
                self.collect = None
            return
        elif kind == "c":
            self._end_cell()
        elif kind == "row":
            self._end_row()
        elif kind == "v":
            self.collect = None
        elif kind == "is":
            self.in_is = False
        elif kind == "rPh":
            self.in_rph = False
        elif kind == "t":
            self.in_t = False

    def text(self, data):
        if self.in_t:
            room = MAX_TEXT - self.i_len
            if room <= 0:
                self.i_cut = True
                return
            if len(data) > room:
                data = data[:room]
                self.i_cut = True
            self.i_text.append(data)
            self.i_len += len(data)
        elif self.collect == "v":
            room = MAX_TEXT - self.v_len
            if room <= 0:
                self.v_cut = True
                return
            if len(data) > room:
                data = data[:room]
                self.v_cut = True
            self.v.append(data)
            self.v_len += len(data)
        elif self.collect == "hf" and data.strip():
            self.scan.hf_text = True

    # -- structure (pass one) --------------------------------------------------------------

    def _merge(self, attributes):
        if len(self.scan.merges) >= MAX_MERGES:
            raise over_limit("merges")
        ref = attributes.get("ref") or ""
        first, _, last = ref.partition(":")
        start, end = parse_ref(first), parse_ref(last or first)
        if start is not None and end is not None and end[0] >= start[0] and end[1] >= start[1]:
            self.scan.merges.append((start[0], start[1], end[0], end[1], None))

    def _hyperlink(self, attributes):
        if len(self.scan.links) >= MAX_HYPERLINKS:
            raise over_limit("hyperlinks")
        first = (attributes.get("ref") or "").partition(":")[0]
        start = parse_ref(first)
        rid = attributes.get(f"{RNS} id")
        self.scan.links.append((start, rid))

    # -- rows and cells --------------------------------------------------------------------

    def _start_row(self, attributes):
        number = attributes.get("r")
        if number is None:
            row = self.prev_row + 1
        else:
            row = _int(number, 0)
            if not 1 <= row <= MAX_REF_ROW:
                raise malformed("cell_ref")
        if row <= self.prev_row:
            raise malformed("order")
        if row > MAX_REF_ROW:
            raise malformed("cell_ref")
        self.row = row
        self.prev_row = row
        self.prev_col = 0
        self.cells = []
        self.row_texts = []
        self.row_values = False
        self.row_hidden = attributes.get("hidden") in ("1", "true")
        if self.cover is not None:
            self.cover.at(row)

    def _start_cell(self, attributes):
        ref = attributes.get("r")
        if ref is None:
            col = self.prev_col + 1
            if col > MAX_REF_COLUMN:
                raise malformed("cell_ref")
        else:
            parsed = parse_ref(ref)
            if parsed is None:
                raise malformed("cell_ref")
            if parsed[0] != self.row:
                raise malformed("order")  # a cell names the row it stands in
            col = parsed[1]
        if col <= self.prev_col:
            raise malformed("order")
        self.prev_col = col
        style = attributes.get("s")
        try:
            style = int(style) if style else 0
        except ValueError:
            style = 0
        self.cell = {"col": col, "t": attributes.get("t") or "n", "s": style,
                     "vm": attributes.get("vm") is not None, "f": False}
        self.v.clear()
        self.v_len = 0
        self.v_cut = False
        self.i_text.clear()
        self.i_len = 0
        self.i_cut = False
        if not self.second:
            self.scan.cells += 1
            self.ctx.counts["_cells_seen"] += 1
            if self.ctx.counts["_cells_seen"] > MAX_CELLS:
                raise over_limit("cells")

    def _end_row(self):
        if not self.second:
            return
        if self.row_texts:
            self.book.add_language(" ".join(self.row_texts))
        cells = self.cells
        if cells:
            if self.row_hidden:
                self.ctx.counts["hidden_rows"] += 1
            self.acc.add_row(self.row, cells)
            if self.pictures is not None:
                self.pictures.visit(self.row, cells)

    def _end_cell(self):
        cell = self.cell
        self.cell = None
        if cell is None:
            return
        sheet = self.sheet
        col, kind = cell["col"], cell["t"]
        if not self.second:
            if self._holds_value(kind):
                self.scan.columns.add(col)
            return
        row = self.row
        if self.cover is not None and self.cover.covers(row, col):
            if self._holds_value(kind):  # a covered cell touches no counter but this one, and builds nothing
                self.ctx.counts["merged_hidden_values"] += 1
            return
        built = self._build(cell)
        if built is None:
            return
        link = self.links.get((row, col))
        if link:
            built = built._replace(link=link)
        self.cells.append(built)
        if (row, col) in sheet.wanted:
            self._capture(sheet, row, col, built, cell)

    def _shared(self, text: str) -> str:
        """The shared string a `v` names; `check=shared_string` when it names none."""
        index = int(text) if text.isascii() and text.isdigit() else -1
        strings = self.book.strings
        if not 0 <= index < len(strings):
            raise malformed("shared_string")
        return strings[index], index

    def _holds_value(self, kind: str) -> bool:
        """Whether the cell holds a value, by the rule of the first pass: its text, after the clean-up of strings
        and after white space is removed at both ends, is not empty. No format is applied and nothing is counted."""
        if kind == "s":
            text = "".join(self.v).strip(WHITE)
            if not text:
                return False  # no shared-string index is looked up for an empty `v`
            text, index = self._shared(text)
            if index in self.book.dirty:
                text = clean_string(text)[0]
        else:
            text = "".join(self.i_text) if kind == "inlineStr" else "".join(self.v)
            if is_dirty(text):
                text = clean_string(text)[0]
        return text.strip(WHITE) != ""

    def _written(self, text: str) -> str:
        """A value shown as written is cleaned like a string."""
        if is_dirty(text):
            text, removed = clean_string(text)
            self.ctx.counts["controls_removed"] += removed
        return text

    def _build(self, cell) -> Cell | None:
        ctx = self.ctx
        counts = ctx.counts
        kind, col = cell["t"], cell["col"]
        if cell["f"]:
            counts["formulas"] += 1
        if cell["vm"]:
            counts["rich_values"] += 1
        v_text = "".join(self.v)
        cut = self.v_cut
        cls, key, label = "t", None, ""
        is_string = kind in ("s", "inlineStr", "str")
        if kind == "s":
            text = ""
            if v_text.strip(WHITE):
                text, index = self._shared(v_text.strip(WHITE))
                cut = index in self.book.cut
                if index in self.book.dirty:
                    text, removed = clean_string(text)
                    counts["controls_removed"] += removed
        elif kind in ("inlineStr", "str"):
            text = "".join(self.i_text) if kind == "inlineStr" else v_text
            cut = self.i_cut if kind == "inlineStr" else cut
            if is_dirty(text):
                text, removed = clean_string(text)
                counts["controls_removed"] += removed
        elif kind == "b":
            text = v_text
            if text.strip() == "1":
                text, cls = "TRUE", "b"
            elif text.strip() == "0":
                text, cls = "FALSE", "b"
            elif text.strip(WHITE):
                counts["values_invalid"] += 1
                text = self._written(text)
        elif kind == "e":
            text, cls = self._written(v_text), "e"
        elif kind == "d":
            text = self._written(v_text)
            cls, key, label = "d", text, text
        else:
            text = v_text
            if text.strip(WHITE):
                fmt = self.book.styles.format(cell["s"])
                value = parse_number(text) if not cut else None
                if value is None:
                    counts["values_invalid"] += 1
                    text = self._written(text)
                else:
                    if fmt.ambiguous:
                        counts["formats_ambiguous"] += 1
                    text, cls, key, label, out_of_range, hidden, unsupported = format_value(
                        value, fmt, self.book.date_system)
                    counts["dates_out_of_range"] += out_of_range
                    counts["values_hidden"] += hidden
                    counts["formats_unsupported"] += unsupported
        if is_string:
            if not text.strip(WHITE):  # an empty text is an empty cell: a text section is never applied to it
                if cell["f"] and not v_text.strip(WHITE) and not self.i_text:
                    counts["formulas_without_value"] += 1
                return None
            self.row_texts.append(text)   # as stored: before a text section of the number format is applied
            if cell["s"]:
                fmt = self.book.styles.format(cell["s"])
                if fmt.kind == "number":
                    text, longer = text_display(fmt, text)
                    cut = cut or longer
        if cut or len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + " …"
            counts["texts_cut"] += 1
        if not text.strip(WHITE):
            if cell["f"] and not v_text.strip(WHITE) and not self.i_text:
                counts["formulas_without_value"] += 1
            return None
        if cls == "t":
            key, label = None, ""
        return Cell(col, text, cls, key, label, None)

    def _capture(self, sheet: Sheet, row: int, col: int, built: Cell, cell) -> None:
        """Remember what a chart that has no cache needs from this cell."""
        ctx = self.ctx
        if ctx.candidate_bytes > 11 * 1024 * 1024:
            sheet.capture_lost = True
            return
        text = built.text
        if cell["t"] == "n":
            value = parse_number("".join(self.v))
            if value is not None:
                text = canonical(value)
        text = re.sub("[\r\n\t]", " ", text)[:2001]
        ctx.candidate_bytes += len(text) + 16
        sheet.captured[(row, col)] = text


def _hyperlink_targets(book: Book, sheet: Sheet, scan: Scan) -> dict:
    """Map each linked cell to a safe external target, counting what cannot be shown as a link."""
    found = {}
    counts = book.ctx.counts
    for start, rid in scan.links:
        counts["hyperlinks"] += 1
        rel = sheet.rels.get(rid or "")
        target = encode_target(rel.raw_target) if rel is not None and rel.external else None
        if target is None or start is None:
            counts["links_dropped"] += 1
        else:
            found[start] = target
    return found


def scan_worksheet(book: Book, sheet: Sheet) -> Scan:
    """Pass one: count the cell elements, find the shown columns and the structure after the cell data."""
    scan = Scan()
    reader = WorksheetReader(book, sheet, False, scan)
    Stream(book.package, sheet.part, reader.start, reader.end, reader.text, tracks_depth=True).run()
    check_merges(scan.merges)
    scan.link_map = _hyperlink_targets(book, sheet, scan)
    counts = book.ctx.counts
    counts["merged_ranges"] += len(scan.merges)
    counts["header_footer"] += scan.hf_text
    columns = sorted(scan.columns)
    counts["hidden_columns"] += sum(scan.hidden[col - 1] for col in columns)
    sheet.columns = columns
    sheet.scan = scan
    return scan


def read_worksheet(book: Book, sheet: Sheet, acc: Accumulator) -> None:
    """Pass two: stream the rows into the accumulator, and keep what charts and pictures need."""
    reader = WorksheetReader(book, sheet, True, sheet.scan, acc)
    Stream(book.package, sheet.part, reader.start, reader.end, reader.text, tracks_depth=True).run()
    if reader.pictures is not None:
        for picture in book.pictures:
            if picture.sheet == sheet.ordinal and picture.anchor is not None:
                picture.native_text = reader.pictures.text(picture.number)


# -- assembly ------------------------------------------------------------------------------


def _heading(sheet: Sheet) -> str:
    marks = []
    if sheet.kind == "chartsheet":
        marks.append("chart sheet")
    if sheet.state == "hidden":
        marks.append("hidden")
    elif sheet.state == "veryHidden":
        marks.append("very hidden")
    text = f"## Sheet {sheet.ordinal}"
    if marks:
        text += f" ({', '.join(marks)})"
    name = sheet.name.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    return text + f" · {escape_inline(name)}"


def read_native(book: Book, size: int, event) -> "Native":
    """Steps 2 to 4.2: scan, read every sheet, place drawing blocks and the kept units."""
    ctx = book.ctx
    ctx.counts["_cells_seen"] = 0
    for sheet in book.sheets:
        if sheet.kind == "worksheet":
            scan = scan_worksheet(book, sheet)
            event(9, "XLSX_SHEET_SCANNED", sheet=sheet.ordinal, cells=scan.cells, columns=len(sheet.columns),
                  merges=len(scan.merges), hyperlinks=len(scan.links))
    del ctx.counts["_cells_seen"]
    head: dict[int, list] = {}
    cells_items: dict[int, list] = {}
    contents = {}
    for sheet in book.sheets:
        heading = _heading(sheet)
        ctx.cells_left = max(0, ctx.cells_left - len(heading.encode()))
        items = []
        if sheet.ordinal > 1:
            items.append(("S", "\n\n", False, sheet.ordinal))
        items.append(("F", heading, True, sheet.ordinal))
        items.append(("F", f' <a id="{PH}s{sheet.ordinal}"></a>', False, sheet.ordinal))
        head[sheet.ordinal] = items
        before = dict(ctx.counts)
        form = "none"
        rows = columns = candidates = eligible = 0
        content_items: list = []
        if sheet.kind == "worksheet":
            acc = Accumulator(ctx, sheet.ordinal, sheet.columns)
            read_worksheet(book, sheet, acc)
            content = acc.finish()
            form, content_items = content.form, content.items
            rows, columns, candidates, eligible = content.rows, content.columns, content.kept_rows, \
                content.eligible_bytes
            sheet.has_cells = rows > 0
        elif sheet.kind == "macrosheet":
            content_items = [("S", "\n\n", False, sheet.ordinal),
                             ("F", "*Macro sheet — not read*", False, sheet.ordinal)]
        elif sheet.kind == "dialogsheet":
            content_items = [("S", "\n\n", False, sheet.ordinal),
                             ("F", "*Dialog sheet — not read*", False, sheet.ordinal)]
        ctx.cells_left = max(0, ctx.cells_left)
        cells_items[sheet.ordinal] = content_items
        contents[sheet.ordinal] = form
        counts = ctx.counts
        event(7, "XLSX_SHEET_READ", sheet=sheet.ordinal, type=sheet.kind, state=sheet.state, form=form,
              cells=counts["cells"] - before["cells"],
              rows=rows, columns=columns, formulas=counts["formulas"] - before["formulas"],
              charts=sum(1 for o in sheet.objects if o.kind in ("chart", "cx")),
              text_boxes=sum(1 for o in sheet.objects if o.kind == "text"),
              pictures=sum(1 for o in sheet.objects if o.kind == "pic"),
              long_cells=counts["long_cells"] - before["long_cells"], eligible_bytes=eligible,
              kept_candidates=candidates)
    if not any(sheet.has_cells or sheet.has_content for sheet in book.sheets):
        raise XlsxError("empty_source")

    items = []
    placed_blocks = eligible_blocks = kept_blocks = 0
    budget = DRAWING_BUDGET
    for sheet in book.sheets:
        items.extend(head[sheet.ordinal])
        items.extend(cells_items[sheet.ordinal])
        drawing, budget, blocks, kept = _drawing_items(book, sheet, budget)
        placed_blocks += blocks
        kept_blocks += kept
        if sheet.kind == "worksheet" and not sheet.has_cells and not drawing:
            items.extend([("S", "\n\n", False, sheet.ordinal),
                          ("F", "*No cells with values*", False, sheet.ordinal)])
        items.extend(drawing)
        items.append(("O", sheet.ordinal))
    eligible_blocks = DRAWING_BUDGET - budget
    event(9, "XLSX_DRAWINGS_PLACED", blocks=placed_blocks, eligible_bytes=eligible_blocks, kept_blocks=kept_blocks)
    ctx.counts["pictures"] = len(book.pictures)
    placed = Placement(ctx, items, len(book.pictures)).run()
    ctx.counts["rows_omitted"] = placed.rows_omitted
    event(9, "XLSX_KEPT_BUDGET", budget=placed.budget, native_bytes=placed.native_bytes,
          pictures=len(book.pictures), kept_units=placed.kept_units, omitted_units=placed.omitted_units)
    return Native(ctx, book.main_type, book.media_type, book.properties, book.sheets, placed, book.pictures,
                  book.package, size, book.date_system, book.order)


def _drawing_items(book: Book, sheet: Sheet, budget: int):
    """Step 4.1 for one sheet: the blocks of its drawing, in drawing order, against the drawing budget."""
    ctx = book.ctx
    counts = ctx.counts
    ordinal = sheet.ordinal
    if not sheet.objects:
        return [], budget, 0, 0
    package = book.package
    root = package.xml(sheet.drawing)
    walked = list(walk_drawing(root))
    items: list = []
    blocks = kept = 0

    def place(eligible_items, eligible_bytes, full_text):
        """Eligible while the block fits; else one kept unit, after the kept line."""
        nonlocal budget, blocks, kept
        if eligible_bytes <= budget:
            budget -= eligible_bytes
            blocks += 1
            items.extend(eligible_items)
        else:
            kept += 1
            counts["drawing_blocks_not_sent"] += 1
            items.append(("U", f"\n\n{KEPT_LINE}\n\n{full_text}\n", ordinal))

    for obj, (_, element, scales, info) in zip(sheet.objects, walked):
        kind = obj.kind
        if kind == "chart":
            block = _chart(book, obj.chart_part, counts["charts"] + 1)
            if block is None:
                counts["charts_unread"] += 1
                items.extend([("S", "\n\n", False, ordinal), ("F", f"*Chart (sheet {ordinal}) — not read*", False,
                                                                ordinal)])
            else:
                counts["charts"] += 1
                place([("S", "\n\n", False, ordinal), ("F", block, True, ordinal)], len(block.encode()), block)
        elif kind == "cx":
            counts["charts_unread"] += 1
            items.extend([("S", "\n\n", False, ordinal), ("F", f"*Chart (sheet {ordinal}) — not read*", False,
                                                            ordinal)])
        elif kind == "content":
            counts["other_unread"] += 1
            items.extend([("S", "\n\n", False, ordinal), ("F", f"*Content (sheet {ordinal}) — not read*", False,
                                                            ordinal)])
        elif kind == "text":
            counts["text_boxes"] += 1
            texts = _text_paragraphs(ctx, element)
            for text in texts:
                book.add_language(text, box=True)
            eligible_items = [("S", "\n\n", False, ordinal), ("F", "**Text box**", True, ordinal)]
            full = ["**Text box**"]
            size = len("**Text box**")
            for text in texts:
                norm = normalize_block(text)
                head, rest = split_long(ctx, norm, None, 0)
                eligible_items.extend([("S", "\n\n", False, ordinal), ("F", head, True, ordinal)])
                size += len(head.encode())
                if rest is not None:
                    eligible_items.append(("U", remainder_unit(ctx, rest), ordinal))
                full.append(block_escape(norm))
            place(eligible_items, size, "\n\n".join(full))
        elif kind == "drawn":
            counts["drawn_unread"] += 1
        elif kind in ("other",):
            counts["other_unread"] += 1
        elif kind == "linked":
            counts["linked"] += 1
            items.extend([("S", "\n\n", False, ordinal), ("F", f"*Linked picture (sheet {ordinal}) — not fetched*",
                                                            False, ordinal)])
        elif kind == "pic":
            items.append(("P", obj.picture.number, ordinal))
        if kind in ("pic", "linked") and obj.alt:
            alt = _cut_text(ctx, obj.alt, obj.alt_cut)
            norm = normalize_block(alt)
            if norm:
                prefix = "Alt text: "
                head, rest = split_long(ctx, norm, None, len(prefix))
                eligible_items = [("S", "\n\n", False, ordinal), ("F", prefix + head, True, ordinal)]
                if rest is not None:
                    eligible_items.append(("U", remainder_unit(ctx, rest), ordinal))
                place(eligible_items, len((prefix + head).encode()), prefix + block_escape(norm))
    del root
    return items, budget, blocks, kept


def _cut_text(ctx, text: str, was_cut: bool) -> str:
    if was_cut or len(text) > MAX_TEXT:
        ctx.counts["texts_cut"] += 1
        return text[:MAX_TEXT] + " …"
    return text


def _text_paragraphs(ctx, element) -> list[str]:
    body = element.find(XDR + "txBody")
    texts, total, cut = [], 0, False
    for _, text in pptx.paragraphs(body):
        if not text.strip():
            continue
        room = MAX_TEXT - total
        if room <= 0:
            cut = True
            break
        if len(text) > room:
            text, cut = text[:room], True
        total += len(text)
        texts.append(text)
    if cut:
        ctx.counts["texts_cut"] += 1
        texts[-1] += " …"
    return texts


def _chart(book: Book, part: str, number: int) -> str | None:
    """Parse the chart, fill references that hold no cache from the cells, apply the guards, render it."""
    root = book.package.xml(part)
    by_name = book.by_name()
    filled = False
    for ref in list(_unfilled(root)):
        target = _area(ref, book, by_name)
        if target is None:
            continue
        sheet, cells = target
        if sheet.capture_lost:
            continue
        tag = C + ("strCache" if ref.tag == C + "strRef" else "numCache")
        cache = ET.SubElement(ref, tag)
        ET.SubElement(cache, C + "ptCount").set("val", str(len(cells)))
        for index, point in enumerate(cells):
            value = sheet.captured.get(point)
            if value is not None:
                item = ET.SubElement(cache, C + "pt")
                item.set("idx", str(index))
                ET.SubElement(item, C + "v").text = value
        filled = True
    total = 0
    for node in root.iter(C + "v"):
        size = len(node.text or "")
        total += size
        if size > 2000:
            return None
    for title in root.iter(C + "title"):
        for node in title.iter(A + "t"):
            size = len(node.text or "")
            total += size
            if size > 2000:
                return None
    if total > 50_000:
        return None
    read = pptx.read_chart_part(root, MAX_CHART_BLOCK)
    block = read.block(number) if read is not None else None
    if block is None or len(block) > MAX_CHART_BLOCK or any(len(line) > 2000 for line in block.split("\n")):
        return None
    if filled:
        book.ctx.counts["charts_from_cells"] += 1
    return block


# -- the note ------------------------------------------------------------------------------

_USED = re.compile(r"mdfy-xlsx-(\d{1,9})-")


def decide(native: Native, readings: dict[int, str], unread: dict[int, str]) -> dict[int, tuple[str, str | None]]:
    decisions: dict[int, tuple[str, str | None]] = {}
    accepted: dict[str, int] = {}
    for picture in native.pictures:
        number = picture.number
        if not picture.qualifies:
            decision = ("decorative", None)
        elif picture.media_part in accepted and number not in readings:
            decision = ("duplicate", None)
        elif number in readings:
            decision = ("read", None)
            accepted.setdefault(picture.media_part, number)
        else:
            decision = ("unread", unread.get(number))
        if number in readings and decision[0] != "read":
            raise NoteInvalid("reading for a picture that cannot hold one")
        decisions[number] = decision
    if set(readings) - set(decisions) or set(unread) - set(decisions):
        raise NoteInvalid("saved picture without a source picture")
    return decisions


def render(native: Native, readings: dict[int, str], unread: dict[int, str]) -> Rendered:
    """Place picture readings and disclosure lines, choose the prefix and build the body with its spans."""
    decisions = decide(native, readings, unread)
    first: dict[str, "Picture"] = {}
    for picture in native.pictures:
        if decisions[picture.number][0] == "read":
            first.setdefault(picture.media_part, picture)
    pieces = []
    for text, eligible, sheet, slot in native.placed.pieces:
        if slot is None:
            pieces.append((text, eligible, sheet, None))
            continue
        lead = "" if pieces and pieces[-1][0].endswith("\n\n") else "\n\n"  # an area ends with its blank line
        picture = native.pictures[slot[1] - 1]
        kind = decisions[picture.number][0]
        number = picture.number
        if kind == "read":
            pieces.append((f"{lead}### Picture {number} (sheet {sheet})\n\n<!--{PH}picture-{number}-->\n", False,
                           sheet, None))
            pieces.append((readings[number], False, sheet, number))
            pieces.append((f"\n<!--{PH}picture-{number}-end-->", False, sheet, None))
        elif kind == "unread":
            pieces.append((f"{lead}*Picture {number} (sheet {sheet}) — not read*", False, sheet, None))
        elif kind == "duplicate":
            original = first[picture.media_part]
            pieces.append((f"{lead}*Picture {number} (sheet {sheet}) — same picture as Picture {original.number} "
                           f"(sheet {original.sheet})*", False, sheet, None))
    if not (pieces and pieces[-1][0].endswith("\n")):  # an area ends the body with its own blank line
        pieces.append(("\n", False, len(native.sheets), None))

    body, spans, ranges, prefix, number = build_body(pieces, "xlsx", sheets=True)
    if number > 999_999:
        raise XlsxError("xlsx_limit", limit="prefix")

    summary = {key: native.ctx.counts[key] for key in COUNTERS}
    for key in ("model_read", "visual_unread", "decorative", "duplicate"):
        summary[key] = 0
    names = {"read": "model_read", "unread": "visual_unread", "decorative": "decorative", "duplicate": "duplicate"}
    for decision, _ in decisions.values():
        if decision in names:
            summary[names[decision]] += 1
    eligible_bytes = sum(span["end_byte"] - span["start_byte"] for span in spans if span["eligible"])
    return Rendered(body, spans, summary, decisions, ranges, prefix, eligible_bytes, native.placed)


def render_note(native: Native, rendered: Rendered, sha256: str) -> str:
    pairs = [("kind", "xlsx"), ("media_type", native.media_type), ("sha256", sha256),
             ("size_bytes", native.size), ("converter", READER), ("xlsx_properties", native.properties),
             ("xlsx_census", rendered.summary)]
    return header_yaml(pairs) + rendered.body
