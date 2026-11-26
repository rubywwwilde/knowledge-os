"""Read a PPTX deck from its XML into one Markdown part per slide, without rendering slides.

The native layer is a pure function of the package bytes, the converter ID and the Python minor
version. Pictures are only located here; reading them with the page model is the caller's job
(`memory_os.pptx_reader`), and `render` places any readings it is given.
"""

import re
from dataclasses import dataclass, field

import yaml

from ..markdown_escape import escape_block, escape_inline
from .pptx_package import MAX_XML_TOTAL, Package, PptxError, classify_container, malformed, over_limit

READER = "pptx-ooxml/1"
MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"

MAX_SLIDES = 2000
MAX_SHAPES = 10_000
MAX_DEPTH = 16
MAX_TABLE_CELLS = 100_000
MAX_CHART_COST = 2000
MAX_CHART_SERIES = 255
MAX_CHART_LEVELS = 16
MAX_CHART_CELLS = 2000
MAX_START_AT = 32_767
MAX_SMARTART_DEPTH = 16
MAX_CHARACTERS = 2_000_000
LANGUAGE_TEXT_LIMIT = 16_000   # PDF's cap on the eligible text it hints from
DECORATIVE_PT = 24
DECORATIVE_AREA = 0.01
EMU_PER_PT = 12700

_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
_CX = "http://schemas.microsoft.com/office/drawing/2014/chartex"
_INK = "http://schemas.microsoft.com/office/drawing/2016/ink"
_STRICT = "http://purl.oclc.org/ooxml/"
P, A, R, C, DGM, MC, A14, P14 = (f"{{{ns}}}" for ns in (_P, _A, _R, _C, _DGM, _MC, _A14, _P14))

URI_TABLE = "http://schemas.openxmlformats.org/drawingml/2006/table"
URI_CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
URI_DIAGRAM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
URI_OLE = "http://schemas.openxmlformats.org/presentationml/2006/ole"

MAIN_TYPES = {
    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml": "presentation",
    "application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml": "slideshow",
    "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml": "template",
    "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml": "presentation-macro",
    "application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml": "slideshow-macro",
    "application/vnd.ms-powerpoint.template.macroEnabled.main+xml": "template-macro",
}
UNSUPPORTED_PICTURE_TYPES = {"image/x-emf", "image/emf", "image/x-wmf", "image/wmf", "image/svg+xml"}
CATEGORY_PLOTS = {"barChart", "bar3DChart", "lineChart", "line3DChart", "areaChart", "area3DChart",
                  "pieChart", "pie3DChart", "ofPieChart", "doughnutChart", "radarChart"}
XY_PLOTS = {"scatterChart", "bubbleChart"}
AXES = (f"{C}catAx", f"{C}valAx", f"{C}dateAx", f"{C}serAx")

COUNT_KEYS = ("slides", "hidden", "notes", "tables", "charts", "charts_unread", "relations",
              "connectors_unattached", "smartart", "equations", "ink", "pictures", "model_read",
              "visual_unread", "decorative", "duplicate", "linked", "media", "objects", "fills",
              "drawn_unread", "other_unread", "boilerplate", "comments")


class NoteInvalid(Exception):
    """A saved note cannot be re-derived from the source."""


# -- small helpers -------------------------------------------------------------------------


def to_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def xsd_bool(value, default=False) -> bool:
    if value in ("1", "true"):
        return True
    if value in ("0", "false"):
        return False
    return default


def single_line(paragraphs) -> str:
    text = " ".join(paragraphs)
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return re.sub(" +", " ", text).strip()


escape_cell = escape_inline


NO_BULLETS = (None,) * 9


def find_bullet(properties):
    """The first bullet element of a paragraph or list-level property node: None when it names none,
    `"none"`, `"char"` (character or picture bullet) or the `startAt` number of automatic numbering."""
    if properties is None:
        return None
    for child in properties:
        if child.tag == A + "buNone":
            return "none"
        if child.tag in (A + "buChar", A + "buBlip"):
            return "char"
        if child.tag == A + "buAutoNum":
            start = to_int(child.get("startAt"))
            return min(max(start, 1), MAX_START_AT) if start is not None else 1
    return None


def style_bullets(style) -> tuple:
    """The bullet of each of the nine levels of a list style (`a:lstStyle`, `p:bodyStyle`, ...)."""
    if style is None:
        return NO_BULLETS
    return tuple(find_bullet(style.find(f"{A}lvl{number}pPr")) for number in range(1, 10))


def rich_paragraphs(body) -> list[tuple[int, str, object]]:
    """Return (level, text, own bullet) for every paragraph of a text body; runs and fields are concatenated."""
    result = []
    if body is None:
        return result
    for paragraph in body.findall(A + "p"):
        properties = paragraph.find(A + "pPr")
        level = to_int(properties.get("lvl")) if properties is not None else 0
        level = min(max(level or 0, 0), 8)
        parts = []
        for child in paragraph:
            if child.tag in (A + "r", A + "fld"):
                node = child.find(A + "t")
                parts.append(node.text or "" if node is not None else "")
            elif child.tag == A + "br":
                parts.append("\n")
        text = "".join(parts).replace("\r\n", "\n").replace("\r", "\n").strip()
        result.append((level, text, find_bullet(properties)))
    return result


def paragraphs(body) -> list[tuple[int, str]]:
    """Return (level, text) for every paragraph of a text body."""
    return [(level, text) for level, text, _ in rich_paragraphs(body)]


def block_text(rich, layers=()) -> str:
    """Render the non-empty paragraphs, each by its resolved bullet.

    A paragraph's own bullet wins, then the first of `layers` (each a nine-level tuple) that names one.
    A bullet gives an item `- `, automatic numbering an item `N. `; anything else is a plain paragraph.
    Numbering counts per level: a deeper paragraph does not interrupt it, a shallower or an unnumbered
    paragraph at that level restarts it.

    Consecutive items form a run, which a plain paragraph ends. An item is indented to the content column
    of the nearest earlier item of its run whose level is lower (its indentation plus its marker's width),
    and not at all when it has none. An indented numbered item that opens a nested list and does not
    start at 1 gets a blank line before it, since CommonMark lets only a list starting at 1 interrupt a
    paragraph.
    """
    counters: dict[int, int] = {}
    entries = []  # (listed, text, blank line before)
    stack: list[tuple[int, int]] = []  # (level, content column) of the open items of the run
    for level, text, own in rich:
        if not text.strip():
            continue
        bullet = own
        for layer in layers:
            if bullet is not None:
                break
            bullet = layer[level]
        for deeper in [key for key in counters if key > level]:
            del counters[deeper]
        number = None
        marker = None
        if isinstance(bullet, int):
            counters[level] = counters[level] + 1 if level in counters else bullet
            number = counters[level]
            marker = f"{number}. "
        else:
            counters.pop(level, None)
            if bullet == "char":
                marker = "- "
        text = escape_block(text)
        if marker is None:
            stack.clear()
            entries.append((False, text, False))
            continue
        while stack and stack[-1][0] > level:
            stack.pop()
        opens = not stack or stack[-1][0] < level
        if stack and stack[-1][0] == level:
            stack.pop()
        pad = " " * (stack[-1][1] if stack else 0)
        stack.append((level, len(pad) + len(marker)))
        first, *rest = text.split("\n")
        item = pad + marker + first + "".join(f"\n{pad}{' ' * len(marker)}{line}" for line in rest)
        entries.append((True, item, bool(pad) and opens and number is not None and number != 1))
    out = ""
    for index, (listed, text, blank) in enumerate(entries):
        if index:
            out += "\n" if listed and entries[index - 1][0] and not blank else "\n\n"
        out += text
    return out


def rich_lines(node) -> list[str]:
    """Read title text of a chart (`c:title`) as one line."""
    if node is None:
        return []
    text = single_line(text for _, text in paragraphs(node.find(f"{C}tx/{C}rich")))
    return [escape_block(text)] if text else []


# -- native model ------------------------------------------------------------------------


@dataclass
class Picture:
    number: int
    slide: int
    media_part: str | None
    declared_type: str | None
    alt: str | None
    qualifies: bool
    linked: bool


class Generated(str):
    """A text item that code writes: a chart block or the speaker-notes label. The language hint never reads it."""

    def __new__(cls, text, native_range=None):
        value = str.__new__(cls, text)
        value.native_range = native_range
        return value


class EmptyTable(str):
    """The Markdown layout of an authored table with no cell text."""


@dataclass
class Slide:
    ordinal: int
    hidden: bool
    title: str
    items: list = field(default_factory=list)  # ("text", str) | ("note", str) | ("pic", Picture)
    counts: dict = field(default_factory=dict)


@dataclass
class Native:
    main_type: str
    slides: list[Slide]
    counts: dict[str, int]
    pictures: list[Picture]

    def slide_text(self, slide: Slide) -> str:
        parts = [slide.title] if slide.title else []
        parts.extend(payload for kind, payload in slide.items if kind == "text")
        return "\n".join(parts)

    def language_text(self, limit: int = LANGUAGE_TEXT_LIMIT) -> str:
        """The text the language hint reads (SPEC-016, "Language of the picture readings"): for each slide, hidden
        ones included, its title, its text items except the code-written ones, and its notes text, joined by a
        blank line and cut at `limit` characters."""
        parts: list[str] = []
        length = 0
        for slide in self.slides:
            for text in ([slide.title] if slide.title else []) + [
                    payload for kind, payload in slide.items if kind == "text" and not isinstance(payload, Generated)]:
                parts.append(text)
                length += len(text) + 2
            if length > limit:
                break
        return "\n\n".join(parts)[:limit]


@dataclass
class Rendered:
    body: str
    spans: list[dict]
    summary: dict[str, int]
    decisions: dict[int, tuple[str, str | None]]
    reading_ranges: dict[int, tuple[int, int]]
    prefix: str
    generated_native_ranges: dict[int, tuple[int, int] | None]


# -- inspection ----------------------------------------------------------------------------


def refuse_container(data: bytes) -> None:
    """Refuse bytes that are not a ZIP package, with the stable reason for each kind."""
    kind = classify_container(data)
    if kind == "empty":
        raise PptxError("empty_source")
    if kind == "encrypted":
        raise PptxError("pptx_encrypted")
    if kind == "legacy":
        raise PptxError("pptx_legacy_binary")
    if kind == "other":
        raise PptxError("pptx_not_presentation")


def inspect(package: Package):
    """Find the presentation part and check the package is a readable, non-Strict deck."""
    overrides, defaults = package.content_types()
    mains = {part: MAIN_TYPES[kind] for part, kind in overrides.items() if kind in MAIN_TYPES}
    if not mains:
        raise PptxError("pptx_not_presentation")
    office = [rel for rel in package.package_relationships().values() if rel.kind == "officeDocument"]
    if not office or office[0].external or office[0].target.lower() not in mains:
        raise PptxError("pptx_not_presentation")
    if office[0].type.startswith(_STRICT):
        raise PptxError("pptx_strict_unsupported")
    main = office[0].target
    root = package.xml(main)
    if root.tag.startswith(f"{{{_STRICT}"):
        raise PptxError("pptx_strict_unsupported")
    if root.tag != P + "presentation":
        raise PptxError("pptx_not_presentation")
    return main, mains[main.lower()], root, package.relationships(main), overrides, defaults


# -- the walker ----------------------------------------------------------------------------


_PREFIX_TOKEN = re.compile(r"mdfy-pptx-([0-9]+)-")
_ESCAPE_MARK = re.compile(r"\\([!-/:-@\[-`{-~])")


class _Shared:
    def __init__(self, package, overrides, defaults, slide_size):
        self.package = package
        self.overrides = overrides
        self.defaults = defaults
        self.slide_size = slide_size
        self.counts = dict.fromkeys(COUNT_KEYS, 0)
        self.pictures: list[Picture] = []
        self.chart_number = 0
        self.table_cells = 0
        self.characters = 0
        self.layouts: dict[str, tuple[list, str | None, dict]] = {}
        self.default_bullets = NO_BULLETS
        self.chart_parts: dict[str, "ChartRead | None"] = {}  # each chart part is read once per deck
        self.smartart_parts: dict[str, str] = {}  # likewise each SmartArt data part: its list text

    def spend(self, text: str) -> None:
        """Count native characters: the source text, not the backslashes the escaping added."""
        self.characters += len(_ESCAPE_MARK.sub(r"\1", text))
        if self.characters > MAX_CHARACTERS:
            raise over_limit("characters")

    def content_type(self, part: str) -> str | None:
        found = self.overrides.get(part.lower())
        if found:
            return found
        extension = part.rsplit(".", 1)[-1].lower() if "." in part else ""
        return self.defaults.get(extension)

    def layout_entries(self, part: str) -> tuple[list, str | None, dict]:
        """Placeholder sizes and bullets of a layout or master, the master part a layout points to, and
        the master's text-style bullets."""
        if part not in self.layouts:
            root = self.package.xml(part)
            entries = []
            for shape in root.iter(P + "sp"):
                holder = shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
                if holder is None:
                    continue
                entries.append((holder.get("idx"), holder.get("type") or "obj", _ext(shape.find(P + "spPr")),
                                style_bullets(shape.find(f"{P}txBody/{A}lstStyle"))))
            styles = {}
            texts = root.find(P + "txStyles")
            if texts is not None:
                styles = {name: style_bullets(texts.find(P + tag)) for name, tag in
                          (("title", "titleStyle"), ("body", "bodyStyle"), ("other", "otherStyle"))}
            master = None
            del root, texts
            for rel in self.package.relationships(part).values():
                if rel.kind == "slideMaster" and not rel.external:
                    master = rel.target
            self.layouts[part] = (entries, master, styles)
        return self.layouts[part]


SHAPE_TAGS = (P + "sp", P + "pic", P + "graphicFrame", P + "grpSp", P + "cxnSp")


def _ext(properties):
    if properties is None:
        return None
    extent = properties.find(f"{A}xfrm/{A}ext")
    if extent is None:
        return None
    width, height = to_int(extent.get("cx")), to_int(extent.get("cy"))
    return (width, height) if width is not None and height is not None else None


MASTER_TYPES = {"ctrTitle": "title", "obj": "body", "subTitle": "body", "body": "body",
                "dt": "dt", "ftr": "ftr", "sldNum": "sldNum", "title": "title"}


def master_type(kind):
    """The type a master placeholder has for a slide or layout placeholder of this type, or None."""
    return MASTER_TYPES.get(kind or "obj")


def master_match(entries, kind):
    wanted = master_type(kind)
    if wanted is None:
        return None
    return next((e for e in entries if master_type(e[1]) == wanted), None)


class _SlideWalker:
    def __init__(self, shared: _Shared, slide: Slide, rels):
        self.shared = shared
        self.slide = slide
        self.rels = rels
        self.counts = shared.counts
        self.title: str | None = None
        self.shapes = 0
        self.ids: dict[str, list] = {}
        self.connectors: list = []
        self.layout_part = next((r.target for r in rels.values() if r.kind == "slideLayout" and not r.external), None)

    # -- dispatch ------------------------------------------------------------------------

    def walk(self, container, depth=0, scales=((1.0, 1.0),)):
        for element in container:
            self.dispatch(element, depth, scales)

    def count_shape(self):
        self.shapes += 1
        if self.shapes > MAX_SHAPES:
            raise over_limit("shapes")

    def dispatch(self, element, depth, scales):
        """Read one element of a container at group level `depth`."""
        tag = element.tag
        if tag in SHAPE_TAGS:
            self.count_shape()
        if tag == P + "sp":
            self.shape(element)
        elif tag == P + "pic":
            self.picture(element, scales)
        elif tag == P + "graphicFrame":
            self.frame(element)
        elif tag == P + "grpSp":
            if depth + 1 > MAX_DEPTH:
                raise over_limit("depth")
            self.register(element, None)
            self.walk(element, depth + 1, scales + (_group_scale(element),))
        elif tag == P + "cxnSp":
            self.connector(element)
        elif tag == MC + "AlternateContent":
            self.alternate(element, depth, scales)
        elif tag == P + "contentPart":
            self.counts["ink"] += 1

    def register(self, element, text):
        node = element.find(f"./*/{P}cNvPr")
        if node is not None and node.get("id") is not None:
            self.ids.setdefault(node.get("id"), []).append(text)

    def add(self, kind, payload):
        if kind != "pic":
            self.shared.spend(payload)
        self.slide.items.append((kind, payload))

    def note(self, label):
        self.add("note", f"*{label} (slide {self.slide.ordinal}) — not read*")

    # -- shapes --------------------------------------------------------------------------

    def shape(self, element, equation=False):
        properties = element.find(P + "spPr")
        holder = element.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
        kind = holder.get("type") if holder is not None else None
        body = element.find(P + "txBody")
        rich = rich_paragraphs(body)
        if sum(len(text) for _, text, _ in rich) > MAX_CHARACTERS:
            raise over_limit("characters")  # before the text is copied, joined or escaped
        flat = single_line(text for _, text, _ in rich)
        if kind in ("dt", "ftr", "sldNum"):
            self.counts["boilerplate"] += 1
            self.register(element, None)
            return
        if properties is not None and properties.find(A + "blipFill") is not None:
            self.counts["fills"] += 1
        if flat:
            self.register(element, flat)
            if kind in ("title", "ctrTitle") and self.title is None:
                self.title = flat
                self.shared.spend(flat)
            else:
                shape_bullets = style_bullets(body.find(A + "lstStyle"))
                placeholder = None if holder is None else (holder.get("idx"), kind)
                self.slide.items.append(("deferred", lambda: self.add(
                    "text", block_text(rich, self.bullet_layers(shape_bullets, placeholder)))))
        else:
            self.register(element, None)
            cnv = element.find(f"{P}nvSpPr/{P}cNvSpPr")
            is_box = cnv is not None and xsd_bool(cnv.get("txBox"))
            if holder is None and not is_box and not equation:
                self.counts["drawn_unread"] += 1

    def connector(self, element):
        self.register(element, None)
        container = element.find(f"{P}nvCxnSpPr/{P}cNvCxnSpPr")
        start = container.find(A + "stCxn") if container is not None else None
        end = container.find(A + "endCxn") if container is not None else None
        line = element.find(f"{P}spPr/{A}ln")

        def arrow(name):
            node = line.find(A + name) if line is not None else None
            return node is not None and node.get("type") not in (None, "none")

        self.connectors.append((start.get("id") if start is not None else None,
                                end.get("id") if end is not None else None,
                                arrow("headEnd"), arrow("tailEnd")))

    def relations(self):
        items = []
        for start, end, head, tail in self.connectors:
            ends = []
            for identifier in (start, end):
                found = self.ids.get(identifier, []) if identifier is not None else []
                ends.append(found[0] if len(found) == 1 and found[0] else None)
            if ends[0] is None or ends[1] is None:
                self.counts["connectors_unattached"] += 1
                continue
            mark = "↔" if head and tail else "←" if head else "→" if tail else "—"
            items.append(f"- {escape_block(ends[0])} {mark} {escape_inline(ends[1])}")
        if items:
            self.counts["relations"] += len(items)
            self.add("text", "\n".join(items))

    # -- alternate content ---------------------------------------------------------------

    def alternate(self, element, depth, scales):
        """Decide each direct child of the Choice by its own kind; the Fallback is never read.

        Children that are ordinary shapes are walked one group level below, so a Choice counts toward
        the group limit like a group does."""
        choice = element.find(MC + "Choice")
        unknown = choice is None
        for child in choice if choice is not None else ():
            tag = child.tag
            if tag == P + "sp":
                body = child.find(P + "txBody")
                found = sum(1 for _ in body.iter(A14 + "m")) if body is not None else 0
                if found:
                    self.count_shape()
                    self.counts["equations"] += found
                    self.shape(child, equation=True)
                    self.note("Equation")
                else:
                    self.walk_choice_child(child, depth, scales)
            elif tag == P + "graphicFrame":
                data = child.find(f"{A}graphic/{A}graphicData")
                uri = data.get("uri") if data is not None else None
                if uri == _CX or (data is not None and any(node.tag.startswith(f"{{{_CX}}}") for node in data)):
                    self.count_shape()
                    self.register(child, None)
                    self.counts["charts_unread"] += 1
                    self.note("Chart")
                elif uri == URI_OLE or (data is not None and data.find(P + "oleObj") is not None):
                    self.count_shape()
                    self.register(child, None)
                    self.counts["objects"] += 1
                    self.note("Embedded object")
                else:
                    self.walk_choice_child(child, depth, scales)
            elif tag == P + "contentPart" or tag.startswith(f"{{{_INK}}}"):
                self.counts["ink"] += 1
            elif tag in SHAPE_TAGS or tag == MC + "AlternateContent":
                self.walk_choice_child(child, depth, scales)
            else:
                unknown = True
        if unknown or (choice is not None and len(choice) == 0):
            self.counts["other_unread"] += 1
            self.note("Content")

    def walk_choice_child(self, child, depth, scales):
        if depth + 1 > MAX_DEPTH:
            raise over_limit("depth")
        self.dispatch(child, depth + 1, scales)

    # -- frames --------------------------------------------------------------------------

    def frame(self, element):
        self.register(element, None)
        data = element.find(f"{A}graphic/{A}graphicData")
        uri = data.get("uri") if data is not None else None
        if uri == URI_TABLE:
            self.table(data)
        elif uri == URI_CHART:
            self.chart(data)
        elif uri == URI_DIAGRAM:
            self.smartart(data)
        elif uri == URI_OLE or (data is not None and data.find(P + "oleObj") is not None):
            self.counts["objects"] += 1
            self.note("Embedded object")
        else:
            self.counts["other_unread"] += 1
            self.note("Content")

    def table(self, data):
        table = data.find(A + "tbl")
        rows = []
        for row in table.findall(A + "tr") if table is not None else []:
            cells = []
            for cell in row.findall(A + "tc"):
                self.shared.table_cells += 1
                if self.shared.table_cells > MAX_TABLE_CELLS:
                    raise over_limit("table_cells")
                properties = cell.find(A + "tcPr")
                if properties is not None and properties.find(A + "blipFill") is not None:
                    self.counts["fills"] += 1
                covered = xsd_bool(cell.get("hMerge")) or xsd_bool(cell.get("vMerge"))
                cells.append("" if covered else escape_cell(single_line(
                    text for _, text in paragraphs(cell.find(A + "txBody")))))
            rows.append(cells)
        width = max((len(row) for row in rows), default=0)
        if not width:  # no rows, or rows with no cell: nothing to read, nothing to disclose
            return
        rows = [row + [""] * (width - len(row)) for row in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
        lines.extend("| " + " | ".join(row) + " |" for row in rows[1:])
        self.counts["tables"] += 1
        block = "\n".join(lines)
        self.add("text", block if any(any(row) for row in rows) else EmptyTable(block))

    def chart(self, data):
        node = data.find(C + "chart")
        rel = self.rels.get(node.get(R + "id")) if node is not None else None
        if rel is None or rel.external:
            self.counts["charts_unread"] += 1
            self.note("Chart")
            return
        self.slide.items.append(("deferred", lambda: self.read_chart(rel)))

    def read_chart(self, rel):
        shared = self.shared
        if rel.target not in shared.chart_parts:
            root = shared.package.xml(rel.target)
            shared.chart_parts[rel.target] = read_chart_part(root, MAX_CHARACTERS - shared.characters)
            del root
        outcome = shared.chart_parts[rel.target]
        if outcome is None:
            self.counts["charts_unread"] += 1
            self.note("Chart")
            return
        shared.chart_number += 1
        self.counts["charts"] += 1
        self.add("text", outcome.source_block(shared.chart_number))

    def smartart(self, data):
        ids = data.find(DGM + "relIds")
        rel = self.rels.get(ids.get(R + "dm")) if ids is not None else None
        if rel is None or rel.external:
            self.counts["other_unread"] += 1
            self.note("SmartArt")
            return
        self.slide.items.append(("deferred", lambda: self.read_smartart(rel)))

    def read_smartart(self, rel):
        shared = self.shared
        if rel.target in shared.smartart_parts:
            text = shared.smartart_parts[rel.target]
            if text:
                self.add("text", text)  # a later placement is charged its whole text at once
        else:
            root = shared.package.xml(rel.target)
            lines = smartart_lines(root, shared.spend)  # each line is charged as it is built
            del root
            text = "\n".join(lines)
            shared.smartart_parts[rel.target] = text
            if text:
                self.slide.items.append(("text", text))
        if text:
            self.counts["smartart"] += 1

    # -- pictures ------------------------------------------------------------------------

    def picture(self, element, scales):
        self.register(element, None)
        properties = element.find(f"{P}nvPicPr/{P}nvPr")
        if properties is not None:
            tags = {node.tag: node for node in properties.iter()}
            if any(tag in tags for tag in (A + "videoFile", A + "audioFile", A + "quickTimeFile", P14 + "media")):
                self.counts["media"] += 1
                for tag in (A + "videoFile", A + "audioFile", A + "quickTimeFile", P14 + "media"):
                    link = tags[tag].get(R + "link") if tag in tags else None
                    if link and self.rels.get(link) is not None and self.rels[link].external:
                        self.counts["linked"] += 1
                        break
                audio = A + "audioFile" in tags and A + "videoFile" not in tags
                self.note("Audio" if audio else "Video")
                return
        blip = element.find(f"{P}blipFill/{A}blip")
        embed = blip.get(R + "embed") if blip is not None else None
        link = blip.get(R + "link") if blip is not None else None
        if blip is None or (embed is None and link is None):
            self.counts["other_unread"] += 1
            self.note("Content")
            return
        description = element.find(f"{P}nvPicPr/{P}cNvPr")
        alt = single_line([description.get("descr") or ""]) if description is not None else ""
        number = len(self.shared.pictures) + 1
        media_part = declared = None
        linked = False
        if embed is not None:
            rel = self.rels.get(embed)
            if rel is None:
                raise malformed("target")
            if rel.external:
                linked = True
            else:
                media_part, declared = rel.target, self.shared.content_type(rel.target)
        else:
            linked = True
        picture = Picture(number, self.slide.ordinal, media_part, declared, alt or None, True, linked)
        self.shared.pictures.append(picture)
        if linked:
            self.slide.items.append(("pic", picture))
            return
        size = _ext(element.find(P + "spPr"))
        holder = element.find(f"{P}nvPicPr/{P}nvPr/{P}ph")
        if size is None and holder is not None and self.layout_part is not None:
            wanted = (holder.get("idx"), holder.get("type") or "obj")

            def resolve():
                picture.qualifies = self.fits(self.inherited(*wanted), scales)
                self.slide.items.append(("pic", picture))

            self.slide.items.append(("deferred", resolve))
            return
        picture.qualifies = self.fits(size, scales)
        self.slide.items.append(("pic", picture))

    def fits(self, size, scales) -> bool:
        if size is None:
            return True
        width, height = size
        for scale_x, scale_y in scales:
            width, height = width * scale_x, height * scale_y
        if min(width, height) < DECORATIVE_PT * EMU_PER_PT:
            return False
        sheet = self.shared.slide_size
        return not sheet or width * height >= DECORATIVE_AREA * sheet[0] * sheet[1]

    def bullet_layers(self, shape_bullets, placeholder) -> list:
        """The list styles to consult after a paragraph's own bullet, in the specified order."""
        layers = [shape_bullets]
        if placeholder is None:
            layers.append(self.shared.default_bullets)
            return layers
        idx, kind = placeholder
        wanted = kind or "obj"
        master = None
        if self.layout_part is not None:
            entries, master, _ = self.shared.layout_entries(self.layout_part)
            match = next((e for e in entries if (e[0] == idx if idx is not None else e[1] == wanted)), None)
            if match:
                layers.append(match[3])
            if master:
                entries, _, styles = self.shared.layout_entries(master)
                found = master_match(entries, match[1] if match else wanted)
                if found:
                    layers.append(found[3])
                group = ("title" if kind in ("title", "ctrTitle") else
                         "body" if kind in (None, "body", "subTitle", "obj") else "other")
                layers.append(styles.get(group, NO_BULLETS))
        return layers

    def inherited(self, idx, kind):
        entries, master, _ = self.shared.layout_entries(self.layout_part)
        match = next((e for e in entries if (e[0] == idx if idx is not None else e[1] == kind)), None)
        if match and match[2]:
            return match[2]
        if master:
            entries, _, _ = self.shared.layout_entries(master)
            found = master_match(entries, match[1] if match else kind)
            if found and found[2]:
                return found[2]
        return None

    def finish(self):
        """Run the reads that need another part, after the slide's own tree is released."""
        pending, self.slide.items = self.slide.items, []
        for item in pending:
            if item[0] == "deferred":
                item[1]()
            else:
                self.slide.items.append(item)


def _group_scale(group):
    transform = group.find(f"{P}grpSpPr/{A}xfrm")
    if transform is None:
        return 1.0, 1.0
    extent, child = transform.find(A + "ext"), transform.find(A + "chExt")
    if extent is None or child is None:
        return 1.0, 1.0
    values = [to_int(node.get(name)) for node, name in ((extent, "cx"), (child, "cx"), (extent, "cy"), (child, "cy"))]
    if None in values:
        return 1.0, 1.0
    return (values[0] / values[1] if values[1] else 1.0, values[2] / values[3] if values[3] else 1.0)


# -- charts and SmartArt -------------------------------------------------------------------


def _scan(cache):
    """Return (count, number of `c:pt`, [(idx, text)]) of a cache or literal, building no string.

    The count is `c:ptCount`, or one more than the highest index when that is absent. Only points with
    an index and a value are listed; a negative index is never read."""
    if cache is None:
        return 0, 0, []
    items = []
    total = 0
    for point in cache.findall(C + "pt"):
        total += 1
        index = to_int(point.get("idx"))
        node = point.find(C + "v")
        if index is not None and index >= 0 and node is not None:
            items.append((index, node))
    declared = cache.find(C + "ptCount")
    count = to_int(declared.get("val")) if declared is not None else None
    if count is None or count < 0:
        count = max((index for index, _ in items), default=-1) + 1
    return count, total, items


def _values(count, items, *, line=True):
    """The points below `count` as {index: text}; the last point of an index wins."""
    found = {}
    for index, node in items:
        if index < count:
            found[index] = node.text or ""
    return {index: single_line([text]) for index, text in found.items()} if line else found


def _data(reference):
    """Find the cache or literal under a `c:cat`, `c:val`, `c:xVal`, `c:yVal` or `c:tx` node."""
    if reference is None:
        return None
    for node in reference.iter():
        if node.tag in (C + "strCache", C + "numCache", C + "strLit", C + "numLit", C + "multiLvlStrCache"):
            return node
    return None


def _series_name(series):
    """The stored name, or None when the renderer supplies a series number."""
    reference = series.find(C + "tx")
    if reference is not None:
        cache = _data(reference)
        if cache is not None:
            found = None
            for point in cache.findall(C + "pt"):
                node = point.find(C + "v")
                if to_int(point.get("idx")) == 0 and node is not None:
                    found = node.text or ""
            return found or ""
        node = reference.find(C + "v")
        if node is not None:
            return node.text or ""
    return None


@dataclass
class ChartRead:
    """What one chart part gives: its plot type names, title lines and table, placed once per frame."""

    labels: list[str]
    titles: list[str]
    table: str
    has_native_table: bool

    def block(self, number: int) -> str:
        return "\n".join([f"**Chart {number}** · {', '.join(self.labels)}", *self.titles]) + "\n\n" + self.table

    def source_block(self, number: int) -> Generated:
        """Render the usual chart but record where its native title or table content starts and ends."""
        block = self.block(number)
        if not self.titles and not self.has_native_table:
            return Generated(block)
        start = block.index("\n") + (1 if self.titles else 2)
        end = len(block) if self.has_native_table else len(block) - len(self.table) - 2
        return Generated(block, (start, end))


def _category_labels(levels, count):
    """The labels of a multi-level cache, each level forward-filled in one sorted pass.

    `levels` run inner to outer as stored; a label holds from its point until the next one of its level.
    Returns the per-level lists of single-line labels, outer level first, each `count` long."""
    filled = []
    for level in reversed(levels):
        points = sorted(_values(count, level).items())
        labels, cursor, current = [], 0, ""
        for index in range(count):
            while cursor < len(points) and points[cursor][0] <= index:
                current = points[cursor][1]
                cursor += 1
            labels.append(current)
        filled.append(labels)
    return filled


def read_chart_part(root, remaining: int) -> ChartRead | None:
    """Read a chart part into a label, title lines and a table, or None when it cannot be read.

    Every check runs before any row, joined label or table text is built: at most 255 series, a cost
    budget of 2,000 charged as each cache is read, at most 16 category levels, at most 2,000 value
    cells, and category labels that fit the characters the deck has left (`remaining`)."""
    chart = root.find(C + "chart")
    plot = chart.find(C + "plotArea") if chart is not None else None
    if plot is None:
        return None
    plots = [child for child in plot if child.tag.startswith(C) and child.tag.endswith("Chart")]
    names = [child.tag[len(C):] for child in plots]
    category = [n in CATEGORY_PLOTS for n in names]
    if not plots or not (all(category) or not any(category) and all(n in XY_PLOTS for n in names)):
        return None
    series = [item for plot_node in plots for item in plot_node.findall(C + "ser")]
    if len(series) > MAX_CHART_SERIES:
        return None
    spent = 0
    rows = []
    has_native_table = False
    if all(category):
        levels = None      # the levels of a multi-level category cache, as stored
        categories = []
        cat_count = 0
        have_categories = False
        for ordinal, item in enumerate(series, 1):
            count, total, items = _scan(_data(item.find(C + "val")))
            spent += max(1, count, total)
            if spent > MAX_CHART_COST:
                return None
            if not have_categories and item.find(C + "cat") is not None:
                have_categories = True
                cache = _data(item.find(C + "cat"))
                if cache is not None and cache.tag == C + "multiLvlStrCache":
                    scanned = [_scan(level) for level in cache.findall(C + "lvl")]
                    if len(scanned) > MAX_CHART_LEVELS:
                        return None
                    node = cache.find(C + "ptCount")
                    declared = to_int(node.get("val")) if node is not None else None
                    cat_count = declared if declared is not None and declared >= 0 else max((c for c, _, _ in scanned), default=0)
                    spent += max(cat_count, sum(t for _, t, _ in scanned))
                    levels = [found for _, _, found in scanned]
                else:
                    cat_count, total_cat, cat_items = _scan(cache)
                    spent += max(cat_count, total_cat)
                    categories = cat_items
                if spent > MAX_CHART_COST:
                    return None
            values = _values(count, items)
            if values:
                name = _series_name(item)
                has_native_table |= bool(single_line([name or ""])) or any(values.values())
                rows.append((name if name is not None else f"Series {ordinal}", values, count))
        if not rows:
            return None
        width = max([cat_count] + [count for _, _, count in rows])
        if len(rows) * width > MAX_CHART_CELLS:
            return None
        if levels is not None:
            filled = _category_labels(levels, cat_count)
            length = 0
            for index in range(cat_count):
                present = [labels[index] for labels in filled if labels[index]]
                length += sum(len(label) for label in present) + 3 * max(len(present) - 1, 0)
            if length > remaining:
                return None
            headers = {}
            for index in range(cat_count):
                headers[index] = " / ".join(labels[index] for labels in filled if labels[index])
        else:
            headers = _values(cat_count, categories)
        has_native_table |= any(headers.values())
        header = [escape_cell(headers.get(i, "") if have_categories else str(i + 1)) for i in range(width)]
        table = ["| " + " | ".join(["Series", *header]) + " |", "|" + " --- |" * (width + 1)]
        for name, values, _ in rows:
            cells = [escape_cell(values.get(i, "")) for i in range(width)]
            table.append("| " + " | ".join([escape_cell(single_line([name])), *cells]) + " |")
    else:
        for ordinal, item in enumerate(series, 1):
            x_count, x_total, x_items = _scan(_data(item.find(C + "xVal")))
            y_count, y_total, y_items = _scan(_data(item.find(C + "yVal")))
            spent += max(1, x_count + y_count, x_total + y_total)
            if spent > MAX_CHART_COST:
                return None
            xs, ys = _values(x_count, x_items), _values(y_count, y_items)
            if xs or ys:
                pairs = [f"({xs.get(i, '')}, {ys.get(i, '')})" for i in range(max(x_count, y_count))
                         if xs.get(i) or ys.get(i)]
                name = _series_name(item)
                has_native_table |= bool(single_line([name or ""]) or pairs)
                rows.append((name if name is not None else f"Series {ordinal}", "; ".join(pairs)))
        if not rows:
            return None
        table = ["| Series | Points (x, y) |", "| --- | --- |"]
        table.extend(f"| {escape_cell(single_line([name]))} | {escape_cell(pairs)} |" for name, pairs in rows)
    labels = []
    for name, node in zip(names, plots):
        label = name[:-len("Chart")]
        if name in ("barChart", "bar3DChart"):
            direction = node.find(C + "barDir")  # `col` is the schema default: vertical bars are a column chart
            if direction is None or direction.get("val", "col") != "bar":
                label = "column" + label[len("bar"):]
        if label not in labels:
            labels.append(label)
    titles = list(rich_lines(chart.find(C + "title")))
    for axis in plot:
        if axis.tag in AXES:
            titles.extend(rich_lines(axis.find(C + "title")))
    return ChartRead(labels, titles, "\n".join(table), has_native_table)


def smartart_lines(root, spend=None) -> list[str]:
    """List the text of the data part's node points, nested by `parOf` connections when they form a tree.

    The list is nested only when the connections form a tree at most 16 levels deep, which a first pass
    over them decides before any line is built; otherwise it is flat in `srcOrd` order. `spend(line)`
    charges each line to the deck's character budget as it is built."""
    points = root.find(DGM + "ptLst")
    connections = root.find(DGM + "cxnLst")
    nodes: dict[str, tuple[int, str]] = {}
    for order, point in enumerate(points.findall(DGM + "pt") if points is not None else []):
        if (point.get("type") or "node") != "node" or point.get("modelId") is None:
            continue
        body = point.find(DGM + "t")
        nodes[point.get("modelId")] = (order, single_line(text for _, text in paragraphs(body)))
    parent: dict[str, str] = {}
    sequence: dict[str, int] = {}
    children: dict[str, list[tuple[int, int, str]]] = {}
    tree = True
    for connection in connections.findall(DGM + "cxn") if connections is not None else []:
        if (connection.get("type") or "parOf") != "parOf":
            continue
        source, target = connection.get("srcId"), connection.get("destId")
        if target not in nodes:
            continue
        order = to_int(connection.get("srcOrd"))
        order = order if order is not None else 1 << 30
        sequence[target] = min(sequence.get(target, order), order)
        if source in nodes:
            if target in parent:
                tree = False
            parent[target] = source
            children.setdefault(source, []).append((order, nodes[target][0], target))
    flat = sorted(nodes, key=lambda key: (sequence.get(key, 1 << 30), nodes[key][0]))
    roots = []
    if tree:  # the first pass: a tree reached from its roots, within the depth limit, no line built
        roots = sorted((key for key in nodes if key not in parent), key=lambda key: (sequence.get(key, 1 << 30), nodes[key][0]))
        seen, deepest = set(), 0
        walk = [(key, 0) for key in roots]
        while walk and tree:
            key, depth = walk.pop()
            if key in seen:
                tree = False
                break
            seen.add(key)
            deepest = max(deepest, depth)
            walk.extend((child, depth + (1 if nodes[key][1] else 0)) for _, _, child in children.get(key, ()))
        tree = tree and len(seen) == len(nodes) and deepest < MAX_SMARTART_DEPTH
    lines = []

    def add(line):
        if spend is not None:
            spend(line)
        lines.append(line)

    if tree:
        stack = [(key, 0) for key in reversed(roots)]
        while stack:
            key, depth = stack.pop()
            text = nodes[key][1]
            if text:
                add("  " * depth + f"- {escape_block(text)}")
            stack.extend((child, depth + (1 if text else 0)) for _, _, child in sorted(children.get(key, []), reverse=True))
        return lines
    for key in flat:
        if nodes[key][1]:
            add(f"- {escape_block(nodes[key][1])}")
    return lines


# -- reading a deck ------------------------------------------------------------------------


@dataclass
class Deck:
    package: Package
    main_type: str
    parts: list[str]
    shared: _Shared


def open_deck(data: bytes) -> Deck:
    """Check the container, the package and the slide list; nothing of a slide is parsed yet."""
    refuse_container(data)
    package = Package(data)
    main, main_type, presentation, rels, overrides, defaults = inspect(package)
    listed = presentation.find(P + "sldIdLst")
    entries = listed.findall(P + "sldId") if listed is not None else []
    if not entries:
        raise PptxError("empty_source")
    if len(entries) > MAX_SLIDES:
        raise over_limit("slides")
    size = presentation.find(P + "sldSz")
    slide_size = None
    if size is not None and to_int(size.get("cx")) and to_int(size.get("cy")):
        slide_size = (to_int(size.get("cx")), to_int(size.get("cy")))
    parts = []
    for entry in entries:
        rel = rels.get(entry.get(R + "id"))
        if rel is None or rel.external:
            raise malformed("target")
        parts.append(rel.target)
    default_bullets = style_bullets(presentation.find(P + "defaultTextStyle"))
    del presentation
    declared = 0
    for part in parts:
        declared += package.check_xml_part(part)
    if declared + package.xml_total > MAX_XML_TOTAL:
        raise over_limit("xml_bytes")
    shared = _Shared(package, overrides, defaults, slide_size)
    shared.default_bullets = default_bullets
    return Deck(package, main_type, parts, shared)


def read_slides(deck: Deck, on_slide=None) -> Native:
    """Read every slide in list order. `on_slide(slide)` is called after each one."""
    shared = deck.shared
    slides = []
    for ordinal, part in enumerate(deck.parts, 1):
        before = dict(shared.counts)
        slide = _read_slide(shared, ordinal, part)
        slide.counts = {key: shared.counts[key] - before[key] for key in COUNT_KEYS}
        slides.append(slide)
        if on_slide is not None:
            on_slide(slide)
    shared.counts["slides"] = len(slides)
    shared.counts["pictures"] = len(shared.pictures)
    return Native(deck.main_type, slides, shared.counts, shared.pictures)


def read_native(data: bytes) -> tuple[Native, Package]:
    deck = open_deck(data)
    return read_slides(deck), deck.package


def _read_slide(shared: _Shared, ordinal: int, part: str) -> Slide:
    package = shared.package
    rels = package.relationships(part)
    root = package.xml(part)
    slide = Slide(ordinal, not xsd_bool(root.get("show"), True), "")
    walker = _SlideWalker(shared, slide, rels)
    common = root.find(P + "cSld")
    background = common.find(P + "bg") if common is not None else None
    if background is not None and any(True for _ in background.iter(A + "blipFill")):
        shared.counts["fills"] += 1
    tree = common.find(P + "spTree") if common is not None else None
    if tree is not None:
        walker.walk(tree)
    del root, common, background, tree
    walker.finish()
    walker.relations()
    slide.title = walker.title or ""
    shared.counts["hidden"] += slide.hidden
    shared.counts["comments"] += sum(1 for rel in rels.values() if rel.kind in ("comments", "comment"))
    notes = next((rel for rel in rels.values() if rel.kind == "notesSlide" and not rel.external), None)
    if notes is not None:
        text = _notes_text(package.xml(notes.target))
        if text:
            shared.counts["notes"] += 1
            walker.add("text", Generated("**Speaker notes**"))
            walker.add("text", text)
    return slide


def _notes_text(root) -> str:
    blocks = []
    for shape in root.iter(P + "sp"):
        holder = shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
        if holder is not None and holder.get("type") == "body":
            body = shape.find(P + "txBody")
            text = block_text(rich_paragraphs(body), [style_bullets(body.find(A + "lstStyle"))] if body is not None else [])
            if text:
                blocks.append(text)
    return "\n\n".join(blocks)


# -- the note ------------------------------------------------------------------------------


def render_pptx_note(body: str, sha256: str, size_bytes: int) -> str:
    header = yaml.safe_dump({"kind": "pptx", "media_type": MEDIA_TYPE, "sha256": sha256,
                             "size_bytes": size_bytes, "converter": READER}, sort_keys=False)
    return f"---\n{header}---\n\n{body}"


def render(native: Native, readings: dict[int, str], unread: dict[int, str]) -> Rendered:
    """Place picture readings and disclosure lines and build the body with its spans.

    `readings` maps a picture number to its accepted text; `unread` maps a number to the reason it
    was not read. A picture that is neither is a decorative, linked or repeated one, derived here
    from the source alone.
    """
    decisions: dict[int, tuple[str, str | None]] = {}
    accepted: dict[str, int] = {}
    for picture in native.pictures:
        number = picture.number
        if picture.linked:
            decision = ("linked", None)
        elif not picture.qualifies:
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
    first = {media: native.pictures[n - 1] for media, n in accepted.items()}

    strings = [readings[n] for n in sorted(readings)]
    for slide in native.slides:
        strings.append(slide.title)
        for kind, payload in slide.items:
            if kind == "text":
                strings.append(payload)
            elif kind == "pic" and payload.alt:
                strings.append(payload.alt)
    used = set()  # one scan of every string for the numbers its `mdfy-pptx-N-` tokens hold
    for text in strings:
        used.update(_PREFIX_TOKEN.findall(text))
    prefix_number = 0
    while str(prefix_number) in used:
        prefix_number += 1
    prefix = f"mdfy-pptx-{prefix_number}-"
    placed = {number: escape_block(text) for number, text in readings.items()}  # model text is placed inert

    content = any(s.title or any(k == "text" or (k == "pic" and p.alt) for k, p in s.items) for s in native.slides)

    pieces: list[tuple[str, bool, int, int | None]] = []  # text, eligible, slide, reading number

    def put(text, eligible, slide, reading=None):
        pieces.append((text, eligible, slide, reading))

    for slide in native.slides:
        number = slide.ordinal
        heading = f"## Slide {number}" + (" (hidden)" if slide.hidden else "")
        if slide.title:
            heading += f" · {escape_inline(slide.title)}"
        if number > 1:
            put("\n\n", False, number - 1)
        put(heading, content, number)
        put(f' <a id="{prefix}s{number}"></a>', False, number)
        for kind, payload in slide.items:
            if kind == "text":
                put("\n\n", False, number)
                put(payload, True, number)
            elif kind == "note":
                put("\n\n", False, number)
                put(payload, False, number)
            else:
                _place_picture(payload, decisions[payload.number], placed, first, prefix, put)
    put("\n", False, len(native.slides))

    body_parts, spans, ranges, generated_native_ranges = [], [], {}, {}
    offset = 0
    for text, eligible, slide, reading in pieces:
        if not text:
            continue
        end = offset + len(text.encode("utf-8"))
        if isinstance(text, Generated):
            native_range = text.native_range
            generated_native_ranges[offset] = None if native_range is None else (
                offset + len(text[:native_range[0]].encode("utf-8")),
                offset + len(text[:native_range[1]].encode("utf-8")))
        elif isinstance(text, EmptyTable):
            generated_native_ranges[offset] = None
        if reading is not None:
            ranges[reading] = (offset, end)
        if spans and spans[-1]["slide"] == slide and spans[-1]["eligible"] == eligible:
            spans[-1]["end_byte"] = end
        else:
            spans.append({"start_byte": offset, "end_byte": end, "eligible": eligible, "slide": slide})
        body_parts.append(text)
        offset = end

    summary = dict(native.counts)
    for key in ("model_read", "visual_unread", "decorative", "duplicate"):
        summary[key] = 0
    names = {"read": "model_read", "unread": "visual_unread", "decorative": "decorative", "duplicate": "duplicate"}
    for decision, _ in decisions.values():
        if decision in names:
            summary[names[decision]] += 1
    summary["linked"] += sum(1 for p in native.pictures if p.linked)
    return Rendered("".join(body_parts), spans, summary, decisions, ranges, prefix, generated_native_ranges)


def _place_picture(picture, decision, placed, first, prefix, put):
    slide, kind = picture.slide, decision[0]
    number = picture.number
    if kind == "read":
        put("\n\n", False, slide)
        put(f"### Picture {number} (slide {slide})\n\n<!--{prefix}picture-{number}-->\n", False, slide)
        put(placed[number], False, slide, number)
        put(f"\n<!--{prefix}picture-{number}-end-->", False, slide)
    elif kind == "unread":
        put("\n\n", False, slide)
        put(f"*Picture {number} (slide {slide}) — not read*", False, slide)
    elif kind == "duplicate":
        original = first[picture.media_part]
        put("\n\n", False, slide)
        put(f"*Picture {number} (slide {slide}) — same picture as Picture {original.number} "
            f"(slide {original.slide})*", False, slide)
    elif kind == "linked":
        put("\n\n", False, slide)
        put(f"*Linked picture (slide {slide}) — not fetched*", False, slide)
    if picture.alt:
        put("\n\n", False, slide)
        put(f"Alt text: {escape_inline(picture.alt)}", True, slide)
