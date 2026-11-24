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
MAX_CHART_VALUES = 2000
MAX_CHARACTERS = 2_000_000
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
            return start if start is not None and start >= 0 else 1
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
    A bullet gives an item `- `, automatic numbering an item `N. `, both indented two spaces per level;
    anything else is a plain paragraph. Numbering counts per level: a deeper paragraph does not
    interrupt it, a shallower or an unnumbered paragraph at that level restarts it.
    """
    counters: dict[int, int] = {}
    entries = []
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
        pad = "  " * level
        marker = None
        if isinstance(bullet, int):
            counters[level] = counters[level] + 1 if level in counters else bullet
            marker = f"{counters[level]}. "
        else:
            counters.pop(level, None)
            if bullet == "char":
                marker = "- "
        text = escape_block(text)
        if marker is None:
            entries.append((False, text))
        else:
            first, *rest = text.split("\n")
            entries.append((True, pad + marker + first + "".join(f"\n{pad}{' ' * len(marker)}{line}" for line in rest)))
    out = ""
    for index, (listed, text) in enumerate(entries):
        if index:
            out += "\n" if listed and entries[index - 1][0] else "\n\n"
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


@dataclass
class Rendered:
    body: str
    spans: list[dict]
    summary: dict[str, int]
    decisions: dict[int, tuple[str, str | None]]
    reading_ranges: dict[int, tuple[int, int]]
    prefix: str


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


def _ext(properties):
    if properties is None:
        return None
    extent = properties.find(f"{A}xfrm/{A}ext")
    if extent is None:
        return None
    width, height = to_int(extent.get("cx")), to_int(extent.get("cy"))
    return (width, height) if width is not None and height is not None else None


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
            tag = element.tag
            if tag in (P + "sp", P + "pic", P + "graphicFrame", P + "grpSp", P + "cxnSp"):
                self.shapes += 1
                if self.shapes > MAX_SHAPES:
                    raise over_limit("shapes")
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
        choice = element.find(MC + "Choice")
        if choice is None:
            self.counts["other_unread"] += 1
            self.note("Content")
            return
        shape = choice.find(P + "sp")
        if shape is not None and any(True for _ in shape.iter(A14 + "m")):
            self.counts["equations"] += sum(1 for _ in shape.iter(A14 + "m"))
            self.shape(shape, equation=True)
            self.note("Equation")
            return
        tags = {node.tag for node in choice.iter()}
        uris = {node.get("uri") for node in choice.iter(A + "graphicData")}
        if _CX in uris or any(tag.startswith(f"{{{_CX}}}") for tag in tags):
            self.counts["charts_unread"] += 1
            self.note("Chart")
        elif P + "contentPart" in tags or any(tag.startswith(f"{{{_INK}}}") for tag in tags):
            self.counts["ink"] += 1
        elif P14 + "media" in tags or A + "videoFile" in tags or A + "audioFile" in tags:
            self.counts["media"] += 1
            self.note("Audio" if A + "audioFile" in tags and A + "videoFile" not in tags else "Video")
        elif P + "oleObj" in tags or URI_OLE in uris:
            self.counts["objects"] += 1
            self.note("Embedded object")
        else:
            self.counts["other_unread"] += 1
            self.note("Content")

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
        if not rows:
            return
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
        lines.extend("| " + " | ".join(row) + " |" for row in rows[1:])
        self.counts["tables"] += 1
        self.add("text", "\n".join(lines))

    def chart(self, data):
        node = data.find(C + "chart")
        rel = self.rels.get(node.get(R + "id")) if node is not None else None
        if rel is None or rel.external:
            self.counts["charts_unread"] += 1
            self.note("Chart")
            return
        self.slide.items.append(("deferred", lambda: self.read_chart(rel)))

    def read_chart(self, rel):
        root = self.shared.package.xml(rel.target)
        block = chart_block(root, self.shared.chart_number + 1)
        del root
        if block is None:
            self.counts["charts_unread"] += 1
            self.note("Chart")
            return
        self.shared.chart_number += 1
        self.counts["charts"] += 1
        self.add("text", block)

    def smartart(self, data):
        ids = data.find(DGM + "relIds")
        rel = self.rels.get(ids.get(R + "dm")) if ids is not None else None
        if rel is None or rel.external:
            self.counts["other_unread"] += 1
            return
        self.slide.items.append(("deferred", lambda: self.read_smartart(rel)))

    def read_smartart(self, rel):
        root = self.shared.package.xml(rel.target)
        lines = smartart_lines(root)
        del root
        if lines:
            self.counts["smartart"] += 1
            self.add("text", "\n".join(lines))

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
                found = next((e for e in entries if e[1] == (match[1] if match else wanted)), None)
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
            wanted = match[1] if match else kind
            found = next((e for e in entries if e[1] == wanted), None)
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


def _points(cache):
    """Return (count, {index: text}) from a cache or literal; (0, {}) when it has no points."""
    if cache is None:
        return 0, {}
    values = {}
    for point in cache.findall(C + "pt"):
        index = to_int(point.get("idx"))
        node = point.find(C + "v")
        if index is not None and node is not None:
            values[index] = node.text or ""
    declared = cache.find(C + "ptCount")
    count = to_int(declared.get("val")) if declared is not None else None
    if count is None or count < 0:
        count = max(values) + 1 if values else 0
    return count, values


def _data(reference):
    """Find the cache or literal under a `c:cat`, `c:val`, `c:xVal`, `c:yVal` or `c:tx` node."""
    if reference is None:
        return None
    for node in reference.iter():
        if node.tag in (C + "strCache", C + "numCache", C + "strLit", C + "numLit", C + "multiLvlStrCache"):
            return node
    return None


def _series_name(series, number):
    reference = series.find(C + "tx")
    if reference is not None:
        cache = _data(reference)
        if cache is not None:
            _, values = _points(cache)
            return values.get(0, "")
        node = reference.find(C + "v")
        if node is not None:
            return node.text or ""
    return f"Series {number}"


def _categories(cache):
    if cache is None:
        return 0, {}
    if cache.tag == C + "multiLvlStrCache":
        levels = [_points(level) for level in cache.findall(C + "lvl")]
        declared = cache.find(C + "ptCount")
        count = to_int(declared.get("val")) if declared is not None else None
        count = count if count is not None and count >= 0 else max((c for c, _ in levels), default=0)
        merged = {}
        for index in range(min(count, MAX_CHART_VALUES + 1)):
            names = []
            for _, values in reversed(levels):  # outer level first; a label holds until the next one
                earlier = [position for position in values if position <= index]
                label = values[max(earlier)] if earlier else ""
                if label:
                    names.append(label)
            merged[index] = " / ".join(names)
        return count, merged
    return _points(cache)


def chart_block(root, number: int) -> str | None:
    """Render a chart part as a label, title lines and a table, or None when it cannot be read."""
    chart = root.find(C + "chart")
    plot = chart.find(C + "plotArea") if chart is not None else None
    if plot is None:
        return None
    plots = [child for child in plot if child.tag.startswith(C) and child.tag.endswith("Chart")]
    names = [child.tag[len(C):] for child in plots]
    category = [n in CATEGORY_PLOTS for n in names]
    if not plots or not (all(category) or not any(category) and all(n in XY_PLOTS for n in names)):
        return None
    labels = []
    for name, node in zip(names, plots):
        label = name[:-len("Chart")]
        if name in ("barChart", "bar3DChart"):
            direction = node.find(C + "barDir")  # `col` is the schema default: vertical bars are a column chart
            if direction is None or direction.get("val", "col") != "bar":
                label = "column" + label[len("bar"):]
        if label not in labels:
            labels.append(label)
    lines = [f"**Chart {number}** · {', '.join(labels)}"]
    lines.extend(rich_lines(chart.find(C + "title")))
    for axis in plot:
        if axis.tag in AXES:
            lines.extend(rich_lines(axis.find(C + "title")))
    series = [(index, item) for plot_node in plots for index, item in enumerate(plot_node.findall(C + "ser"), 1)]
    values_seen = 0
    if all(category):
        categories, rows, width = {}, [], 0
        have_categories = False
        for ordinal, (_, item) in enumerate(series, 1):
            count, values = _points(_data(item.find(C + "val")))
            values_seen += count
            if not have_categories and item.find(C + "cat") is not None:
                cat_count, categories = _categories(_data(item.find(C + "cat")))
                values_seen += cat_count
                have_categories = True
                width = max(width, cat_count)
            width = max(width, count)
            rows.append((_series_name(item, ordinal), values, count))
        if values_seen > MAX_CHART_VALUES or not any(row[1] for row in rows):
            return None
        header = [escape_cell(single_line([categories.get(i, "")]) if have_categories else str(i + 1)) for i in range(width)]
        table = ["| " + " | ".join(["Series", *header]) + " |", "|" + " --- |" * (width + 1)]
        for name, values, _ in rows:
            cells = [escape_cell(values.get(i, "")) for i in range(width)]
            table.append("| " + " | ".join([escape_cell(single_line([name])), *cells]) + " |")
    else:
        rows = []
        for ordinal, (_, item) in enumerate(series, 1):
            x_count, xs = _points(_data(item.find(C + "xVal")))
            y_count, ys = _points(_data(item.find(C + "yVal")))
            values_seen += x_count + y_count
            if values_seen > MAX_CHART_VALUES:
                return None
            pairs = [f"({xs.get(i, '')}, {ys.get(i, '')})" for i in range(max(x_count, y_count))
                     if xs.get(i) or ys.get(i)]
            rows.append((_series_name(item, ordinal), "; ".join(pairs), bool(ys)))
        if not any(row[2] for row in rows):
            return None
        table = ["| Series | Points (x, y) |", "| --- | --- |"]
        table.extend(f"| {escape_cell(single_line([name]))} | {escape_cell(pairs)} |" for name, pairs, _ in rows)
    return "\n".join(lines) + "\n\n" + "\n".join(table)


def smartart_lines(root) -> list[str]:
    """List the text of the data part's node points, nested by `parOf` connections when they form a tree."""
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
    if tree:
        roots = sorted((key for key in nodes if key not in parent), key=lambda key: (sequence.get(key, 1 << 30), nodes[key][0]))
        lines, seen = [], set()
        stack = [(key, 0) for key in reversed(roots)]
        while stack:
            key, depth = stack.pop()
            if key in seen:
                tree = False
                break
            seen.add(key)
            text = nodes[key][1]
            if text:
                lines.append("  " * depth + f"- {escape_block(text)}")
            stack.extend((child, depth + (1 if text else 0)) for _, _, child in sorted(children.get(key, []), reverse=True))
        if tree and len(seen) == len(nodes):
            return lines
    return [f"- {escape_block(nodes[key][1])}" for key in flat if nodes[key][1]]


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
            walker.add("text", "**Speaker notes**")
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
    prefix_number = 0
    while any(f"mdfy-pptx-{prefix_number}-" in text for text in strings):
        prefix_number += 1
    prefix = f"mdfy-pptx-{prefix_number}-"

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
                _place_picture(payload, decisions[payload.number], readings, first, prefix, put)
    put("\n", False, len(native.slides))

    body_parts, spans, ranges = [], [], {}
    offset = 0
    for text, eligible, slide, reading in pieces:
        if not text:
            continue
        end = offset + len(text.encode("utf-8"))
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
    return Rendered("".join(body_parts), spans, summary, decisions, ranges, prefix)


def _place_picture(picture, decision, readings, first, prefix, put):
    slide, kind = picture.slide, decision[0]
    number = picture.number
    if kind == "read":
        put("\n\n", False, slide)
        put(f"### Picture {number} (slide {slide})\n\n<!--{prefix}picture-{number}-->\n", False, slide)
        put(readings[number], False, slide, number)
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
