"""Render mammoth's small HTML vocabulary to Markdown, keeping the origin of every byte (SPEC-015)."""

import re
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from html.parser import HTMLParser

from ..markdown_escape import escape_block, escape_inline
from ..notes import MAX_MARKDOWN_BYTES
from .docx_archive import DocxRefusal

RENDERER_VERSION = 2
VOID = {"br", "img", "hr"}
STAND_IN = "\ufffc"  # stands in the source of a line for each generated item, dropped again by position
ALLOWED_SCHEMES = ("http:", "https:", "mailto:")
MAX_TABLE_SLOTS = 1_000_000
MAX_COLUMN_SPAN = 1000

# Link targets (SPEC-015, "Link targets"): four steps, each writing % and two uppercase hexadecimal digits.
_BAD_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
_ALWAYS_ENCODED = re.compile(r"[\x00-\x20\x7f<>()\[\]{}\\|`^\"'*_~$]")
_REFERENCE_AMPERSAND = re.compile(r"&(?=(?:[A-Za-z][A-Za-z0-9]{0,31}|#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6});)")
_EQUALS_RUN = re.compile(r"={2,}")
_IPV6_HOST = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\[[0-9A-Fa-f:.]+\]")


def _hex(match: re.Match) -> str:
    return "".join(f"%{ord(char):02X}" for char in match.group())


def encode_target(target: str) -> str:
    """The link target written so that it stays one destination and adds no structure."""
    target = _BAD_PERCENT.sub("%25", target)
    host = _IPV6_HOST.match(target)
    kept = host.group() if host else ""
    target = kept + _ALWAYS_ENCODED.sub(_hex, target[len(kept):])
    target = _REFERENCE_AMPERSAND.sub("%26", target)
    return _EQUALS_RUN.sub(_hex_equals, target)


def _hex_equals(match: re.Match) -> str:
    return "%3D" * len(match.group())
PICTURE_PREFIX = "docx-picture:"
ALT_LIMIT = 500
NATIVE_TEXT_LIMIT = 2000
HINT_LIMIT = 16000   # PDF's cap on the eligible text it hints from

# A piece is (text, eligible, tag); tag is ("picture", N) for a placement, one of LEFT_OUT or READ_AS_SPACE for text
# the code wrote and the language hint does not read (SPEC-015, "Language of the picture readings"), or None.
Piece = tuple[str, bool, tuple | None]
TARGET = ("target",)   # a link's destination
LABEL = ("label",)     # a note label: `[^N]` or `[^eN]`
BREAK = ("break",)     # the `<br>` between a cell's paragraphs, read as a space
AUTHORED = ("authored",)  # text emitted from an authored run, including link captions
TABLE_PICTURE = "table_picture"  # a placement skipped inline when local-document text is sent to Enrich
LEFT_OUT = (TARGET, LABEL)


def _eligible(text: str, tag=None) -> list[Piece]:
    return [(text, True, tag)] if text else []


class Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag: str, attrs: dict[str, str]):
        self.tag = tag
        self.attrs = attrs
        self.children: list = []


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {})
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: (v or "") for k, v in attrs})
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, {k: (v or "") for k, v in attrs}))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def parse_html(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def _is_punctuation(char: str) -> bool:
    return unicodedata.category(char)[0] in "PS"


def _normalize(text: str) -> str:
    return text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")


_WS = " \t\n\r"


def indent(chunk: list[Piece], first: str, rest: str) -> list[Piece]:
    """Prefix `first` before the chunk and `rest` before each later non-empty line."""
    out: list[Piece] = _eligible(first)
    at_line_start = False
    for text, eligible, tag in chunk:
        for number, part in enumerate(text.split("\n")):
            if number:
                out.append(("\n", True, None))
                at_line_start = True
            if part:
                if at_line_start and rest:
                    out.append((rest, True, None))
                at_line_start = False
                out.append((part, eligible, tag))
    return out


def join_chunks(chunks: list[list[Piece]], separator: str) -> list[Piece]:
    out: list[Piece] = []
    for number, chunk in enumerate(chunks):
        if number:
            out.append((separator, True, BREAK if separator == "<br>" else None))
        out.extend(chunk)
    return out


@dataclass
class Block:
    pieces: list[Piece]
    pictures: list[int] = field(default_factory=list)  # numbers first placed in this block
    source_tag: str | None = None

    @property
    def native(self) -> str:
        return "".join(text for text, eligible, _ in self.pieces if eligible)


@dataclass
class Rendered:
    blocks: list[Block]
    order: list[str]            # picture digests by number
    placements: dict[int, int]  # picture number -> placements
    body_bytes: int = 0         # the body's UTF-8 bytes without readings, counted as the blocks were added

    @property
    def has_native_text(self) -> bool:
        return any(tag == AUTHORED for block in self.blocks for _, _, tag in block.pieces)


@dataclass(frozen=True, slots=True)
class _TableCell:
    column: int
    node: Node
    colspan: int
    rowspan: int


class Renderer:
    def __init__(self, *, project_spans: bool = False):
        self.order: list[str] = []
        self.numbers: dict[str, int] = {}
        self.placements: dict[int, int] = {}
        self.labels: dict[str, dict[str, int]] = {"footnote": {}, "endnote": {}}
        self.worklist: dict[str, deque] = {"footnote": deque(), "endnote": deque()}
        self.slots = 0  # slots of every gridded table so far in this conversion
        self.project_spans = project_spans
        self.table_bytes = 0
        self._block_pictures: list[int] = []

    # -- inline ------------------------------------------------------------------------------------

    def _number_note(self, kind: str, key: str) -> int:
        """The note's number in its kind's sequence; a note met for the first time takes the next one and goes to
        the end of that kind's worklist."""
        labels = self.labels[kind]
        if key not in labels:
            labels[key] = len(labels) + 1
            self.worklist[kind].append(key)
        return labels[key]

    def _note_label(self, href: str) -> str | None:
        for kind in ("footnote", "endnote"):
            if href.startswith(f"#{kind}-") and not href.startswith(f"#{kind}-ref-"):
                number = self._number_note(kind, href[1:])
                return f"[^{number}]" if kind == "footnote" else f"[^e{number}]"
        return None

    def _flatten(self, nodes: list, bold: bool, italic: bool, items: list) -> None:
        for node in nodes:
            if isinstance(node, str):
                text = _normalize(node)
                if text:
                    items.append(("t", text, bold, italic))
                continue
            tag = node.tag
            if tag == "br":
                items.append(("br",))
            elif tag == "img":
                source = node.attrs.get("src", "")
                if source.startswith(PICTURE_PREFIX):
                    items.append(("pic", source[len(PICTURE_PREFIX):], node.attrs.get("alt", "")))
            elif tag in ("strong", "b"):
                self._flatten(node.children, True, italic, items)
            elif tag in ("em", "i"):
                self._flatten(node.children, bold, True, items)
            elif tag == "a":
                self._flatten_link(node, bold, italic, items)
            else:
                self._flatten(node.children, bold, italic, items)

    def _flatten_link(self, node: Node, bold: bool, italic: bool, items: list) -> None:
        href = node.attrs.get("href")
        if href is not None and href.startswith("#"):
            label = self._note_label(href)
            if label is not None:
                items.append(("raw", label))
                return
            if href.startswith(("#footnote-ref-", "#endnote-ref-")):
                return
        inner: list = []
        self._flatten(node.children, bold, italic, inner)
        pictures = [item for item in inner if item[0] == "pic"]
        inner = [item for item in inner if item[0] != "pic"]
        if href is not None and href.lower().startswith(ALLOWED_SCHEMES):
            # A line break inside the text of a written link is one space of its source, as a tab is.
            inner = [("t", " ", bold, italic) if item[0] == "br" else item for item in inner]
            # Whitespace at the edges of the link text moves outside the brackets.
            lead = trail = ""
            while inner and inner[0][0] == "t" and not inner[0][1].strip(_WS):
                lead += inner.pop(0)[1]
            if inner and inner[0][0] == "t":
                stripped = inner[0][1].lstrip(_WS)
                lead += inner[0][1][: len(inner[0][1]) - len(stripped)]
                inner[0] = ("t", stripped, inner[0][2], inner[0][3])
            while inner and inner[-1][0] == "t" and not inner[-1][1].strip(_WS):
                trail = inner.pop()[1] + trail
            if inner and inner[-1][0] == "t":
                stripped = inner[-1][1].rstrip(_WS)
                trail = inner[-1][1][len(stripped):] + trail
                inner[-1] = ("t", stripped, inner[-1][2], inner[-1][3])
            if any(item[0] == "t" and item[1] for item in inner):
                if lead:
                    items.append(("t", lead, False, False))
                items.append(("link", encode_target(href), inner))
                if trail:
                    items.append(("t", trail, False, False))
            else:
                items.extend(inner)
        else:
            items.extend(inner)
        items.extend(pictures)

    def _placement(self, digest: str, alt: str) -> Piece:
        number = self.numbers.get(digest)
        if number is None:
            number = self.numbers[digest] = len(self.order) + 1
            self.order.append(digest)
            self._block_pictures.append(number)
        self.placements[number] = self.placements.get(number, 0) + 1
        alt = re.sub(r"[\t\n\r ]+", " ", alt).strip(" ")[:ALT_LIMIT]
        text = f"[Picture {number}: {escape_inline(alt)}]" if alt else f"[Picture {number}]"
        return text, False, ("picture", number)

    def _lines(self, items: list) -> list[list]:
        lines: list[list] = [[]]
        for item in items:
            if item[0] == "br":
                lines.append([])
            else:
                lines[-1].append(item)
        return lines

    @staticmethod
    def _strip_line(items: list) -> list:
        items = list(items)
        while items and items[0][0] == "t":
            stripped = items[0][1].lstrip(_WS)
            if stripped:
                items[0] = ("t", stripped, items[0][2], items[0][3])
                break
            items.pop(0)
        while items and items[-1][0] == "t":
            stripped = items[-1][1].rstrip(_WS)
            if stripped:
                items[-1] = ("t", stripped, items[-1][2], items[-1][3])
                break
            items.pop()
        return items

    def _line(self, items: list, escape=escape_block) -> list[Piece]:
        """Render one line. Its source is the text of its runs, with U+FFFC for each generated item; it is escaped
        once (SPEC-015, "Escaping"), each run takes its slice by the offset map and each stand-in is replaced by its
        generated text, by position."""
        merged: list = []
        for item in items:
            if (item[0] == "t" and merged and merged[-1][0] == "t"
                    and merged[-1][2] == item[2] and merged[-1][3] == item[3]):
                merged[-1] = ("t", merged[-1][1] + item[1], item[2], item[3])
            else:
                merged.append(item)
        tokens: list = []
        for item in merged:
            if item[0] == "t" and (item[2] or item[3]):
                text = item[1]
                core = text.strip(_WS)
                if not core:
                    tokens.append(("plain", text))
                    continue
                lead = text[: len(text) - len(text.lstrip(_WS))]
                trail = text[len(text.rstrip(_WS)):]
                if lead:
                    tokens.append(("plain", lead))
                tokens.append(("emph", core, item[2], item[3]))
                if trail:
                    tokens.append(("plain", trail))
            elif item[0] == "t":
                tokens.append(("plain", item[1]))
            else:
                tokens.append(item)

        def text_of(token):
            return token[1] if token[0] in ("plain", "emph") else None

        source: list[str] = []
        ranges: list[tuple[int, int]] = []
        length = 0
        for token in tokens:
            text = text_of(token)
            text = STAND_IN if text is None else text
            source.append(text)
            ranges.append((length, length + len(text)))
            length += len(text)
        escaped, offsets = escape("".join(source), with_map=True)

        out: list[Piece] = []
        for index, token in enumerate(tokens):
            kind = token[0]
            if kind in ("plain", "emph"):
                start, end = ranges[index]
                text = escaped[offsets[start]:offsets[end]]
                tag = AUTHORED if token[1].strip() else None
                if kind == "plain":
                    out.extend(_eligible(text, tag))
                    continue
                core = token[1]
                following = text_of(tokens[index + 1]) if index + 1 < len(tokens) else None
                next_char = following[0] if following else None
                before = text_of(tokens[index - 1]) if index else None
                keep = True
                if next_char and _is_punctuation(core[-1]) and next_char.isalnum():
                    keep = False
                if before and _is_punctuation(core[0]) and before[-1].isalnum():
                    keep = False
                marker = "" if not keep else "***" if token[2] and token[3] else "**" if token[2] else "*"
                out.extend(_eligible(marker + text + marker, tag))
            elif kind == "pic":
                out.append(self._placement(token[1], token[2]))
            elif kind == "raw":
                out.append((token[1], True, LABEL))
            elif kind == "link":
                inner = self._line(token[2], escape_inline)
                out.extend(_eligible("["))
                out.extend(inner)
                out.extend([("](", True, None), (token[1], True, TARGET), (")", True, None)])
        return out

    def inline(self, nodes: list, mode: str = "paragraph") -> list[Piece]:
        """Render inline content. Modes: paragraph (hard breaks), cell (<br>), heading (spaces)."""
        items: list = []
        self._flatten(nodes, False, False, items)
        lines = [self._strip_line(line) for line in self._lines(items)]
        while lines and not lines[0]:
            lines.pop(0)
        while lines and not lines[-1]:
            lines.pop()
        escape = escape_inline if mode == "cell" else escape_block
        rendered = [self._line(line, escape) for line in lines]
        separator = {"paragraph": "\\\n", "cell": "<br>", "heading": " "}[mode]
        if mode == "heading":
            rendered = [line for line in rendered if line]
        return join_chunks(rendered, separator)

    # -- blocks ------------------------------------------------------------------------------------

    @staticmethod
    def _is_block(node) -> bool:
        return not isinstance(node, str) and node.tag in (
            "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "div", "blockquote")

    def _groups(self, children: list) -> list:
        """Split a container's children into inline groups and block nodes, in order."""
        groups: list = []
        run: list = []
        for child in children:
            if self._is_block(child):
                if run:
                    groups.append(("inline", run))
                    run = []
                groups.append(("block", child))
            else:
                run.append(child)
        if run:
            groups.append(("inline", run))
        return groups

    def _list(self, node: Node) -> list[Piece]:
        entries: list[list[Piece]] = []
        last: tuple[list[Piece], str, int] | None = None  # parts, padding and paragraph count of the last marked item
        count = 0
        for item in node.children:
            if isinstance(item, str) or item.tag != "li":
                continue
            paragraphs: list[list[Piece]] = []
            nested: list[list[Piece]] = []
            for kind, content in self._groups(item.children):
                if kind == "inline":
                    chunk = self.inline(content)
                    if chunk:
                        paragraphs.append(chunk)
                elif content.tag in ("ul", "ol"):
                    nested_list = self._list(content)
                    if nested_list:
                        nested.append(nested_list)
                elif content.tag == "table":
                    chunk = self._table(content)
                    if chunk:
                        paragraphs.append(chunk)
                else:
                    chunk = self.inline(content.children)
                    if chunk:
                        paragraphs.append(chunk)
            if not paragraphs:
                # An item with no text of its own gets no marker. Its nested lists belong to the nearest earlier
                # item of this list that has one; with none, they stand at the item's own indentation.
                if last is None:
                    entries.extend(nested)
                else:
                    parts, pad, paragraph_count = last
                    for nested_list in nested:
                        parts.extend(_eligible("\n\n" if paragraph_count > 1 else "\n"))
                        parts.extend(indent(nested_list, pad, pad))
                continue
            count += 1
            marker = "- " if node.tag == "ul" else f"{count}. "
            pad = " " * len(marker)
            parts = indent(paragraphs[0], marker, pad)
            for paragraph in paragraphs[1:]:
                parts.extend(_eligible("\n\n"))
                parts.extend(indent(paragraph, pad, pad))
            for nested_list in nested:
                parts.extend(_eligible("\n\n" if len(paragraphs) > 1 else "\n"))
                parts.extend(indent(nested_list, pad, pad))
            entries.append(parts)
            last = (parts, pad, len(paragraphs))
        return join_chunks(entries, "\n")

    def _cell_parts(self, node: Node) -> list[list[Piece]]:
        parts: list[list[Piece]] = []
        for kind, content in self._groups(node.children):
            if kind == "inline":
                chunk = self.inline(content, "cell")
                if chunk:
                    parts.append(chunk)
            elif content.tag in ("ul", "ol"):
                parts.extend(self._cell_list(content))
            elif content.tag == "table":
                for row in self._rows(content):
                    for cell in row:
                        parts.extend(self._cell_parts(cell[0]))
            else:
                chunk = self.inline(content.children, "cell")
                if chunk:
                    parts.append(chunk)
        return parts

    def _cell_list(self, node: Node) -> list[list[Piece]]:
        parts: list[list[Piece]] = []
        for item in node.children:
            if isinstance(item, str) or item.tag != "li":
                continue
            for kind, content in self._groups(item.children):
                if kind == "inline" or content.tag not in ("ul", "ol"):
                    nodes = content if kind == "inline" else content.children
                    chunk = self.inline(nodes, "cell")
                    if chunk:
                        parts.append(_eligible("• ") + chunk)
                else:
                    parts.extend(self._cell_list(content))
        return parts

    @staticmethod
    def _rows(table: Node) -> list[list[tuple[Node, int, int]]]:
        rows = []

        def collect(node):
            for child in node.children:
                if isinstance(child, str):
                    continue
                if child.tag == "tr":
                    cells = []
                    for cell in child.children:
                        if not isinstance(cell, str) and cell.tag in ("td", "th"):
                            cells.append((cell, _span(cell, "colspan"), _span(cell, "rowspan")))
                    rows.append(cells)
                elif child.tag in ("thead", "tbody", "tfoot"):
                    collect(child)

        collect(table)
        return rows

    def _shape(self, rows: list[list[tuple[Node, int, int]]]) -> tuple[list[list[_TableCell]], int]:
        """The table's grid in one pass over its rows: where each cell starts, and the column count.

        One count per column keeps the rows a span above still covers, so each row costs its own width. The pass
        stops, with nothing rendered, at the first row that takes the conversion past the slot limit, or at a
        single row wider than what remains."""
        remaining = MAX_TABLE_SLOTS - self.slots
        count = len(rows)
        covered: list[int] = []
        shape: list[list[_TableCell]] = []
        columns = 0
        for row_index, cells in enumerate(rows):
            placed: list[_TableCell] = []
            column = 0
            for cell, colspan, rowspan in cells:
                while column < len(covered) and covered[column] > 0:
                    column += 1
                if self.project_spans:
                    # A wide cell needs a full free run. Word keeps its original start-only rule.
                    for position in range(column + 1, len(covered)):
                        if position >= column + colspan:
                            break
                        if covered[position]:
                            column = position + 1
                end = column + colspan
                if end > remaining:
                    raise DocxRefusal("docx_xml_limit", stage="render", check="table")
                if end > len(covered):
                    covered.extend([0] * (end - len(covered)))
                span = min(rowspan, count - row_index)  # never past the table's last row
                for position in range(column, end):
                    if covered[position] < span:
                        covered[position] = span
                placed.append(_TableCell(column, cell, colspan, span))
                column = end
            columns = max(columns, len(covered))
            if (row_index + 1) * columns > remaining:
                raise DocxRefusal("docx_xml_limit", stage="render", check="table")
            for position in range(len(covered)):
                if covered[position]:
                    covered[position] -= 1
            shape.append(placed)
        self.slots += count * columns
        return shape, columns

    def _table(self, table: Node) -> list[Piece]:
        rows = self._rows(table)
        if not rows:
            return []
        shape, columns = self._shape(rows)
        if columns == 0:
            return []
        if self.project_spans:
            return self._projected_table(shape, columns)

        lines = []
        for row_index, placed in enumerate(shape):
            pieces = _eligible("|")
            position = 0
            for cell in placed:
                if cell.column > position:  # a run of empty slots
                    pieces += _eligible("  |" * (cell.column - position))
                pieces += _eligible(" ") + join_chunks(self._cell_parts(cell.node), "<br>") + _eligible(" |")
                position = cell.column + 1
            if columns > position:
                pieces += _eligible("  |" * (columns - position))
            lines.append(pieces)
            if row_index == 0:
                lines.append(_eligible("|" + " --- |" * columns))
        return join_chunks(lines, "\n")

    @staticmethod
    def _repeated_header(parts: list[list[Piece]]) -> str:
        paragraphs = []
        for part in parts:
            if not any(tag == AUTHORED for _, _, tag in part):
                continue
            # Picture-only lines add no break to the repetition. Emphasis and authored text stay together.
            line = "".join(text for text, eligible, _ in part if eligible).strip()
            while line.startswith("<br>") or line.endswith("<br>"):
                line = line.removeprefix("<br>").removesuffix("<br>").strip()
            paragraphs.append(line)
        return "<br>".join(paragraphs)

    def _projected_table(self, shape: list[list[_TableCell]], columns: int) -> list[Piece]:
        # Blank grid, separator and newlines. Each slot adds its own value's exact UTF-8 size.
        rows = len(shape)
        size = rows * (1 + 3 * columns) + 1 + 6 * columns + rows

        def check_size() -> None:
            if self.table_bytes + size + 1 > MAX_MARKDOWN_BYTES:
                raise DocxRefusal("markdown_limit", stage="render", check="table")

        check_size()
        cells = []
        for row_index, row in enumerate(shape):
            planned = []
            for cell in row:
                parts = self._cell_parts(cell.node)
                origin = [(text, eligible, (TABLE_PICTURE, tag[1]) if tag and tag[0] == "picture" else tag)
                          for text, eligible, tag in join_chunks(parts, "<br>")]
                size += sum(len(text.encode("utf-8")) for text, _, _ in origin)
                continued = cell.rowspan * cell.colspan - 1
                continuation = []
                if continued:
                    header = self._repeated_header(parts) if cell.node.tag == "th" else ""
                    text = header or f"↖ R{row_index + 1}C{cell.column + 1}"
                    continuation = _eligible(text)
                    size += continued * len(text.encode("utf-8"))
                check_size()
                planned.append((cell, origin, continuation))
            cells.append(planned)
        self.table_bytes += size

        # Allocate covered slots only after the size check. The slots share immutable pieces.
        grid: list[list[list[Piece] | None]] = [[None] * columns for _ in shape]
        for row_index, row in enumerate(cells):
            for cell, origin, continuation in row:
                end = cell.column + cell.colspan
                for current in range(row_index, row_index + cell.rowspan):
                    start = cell.column + int(current == row_index)
                    grid[current][start:end] = [continuation] * (end - start)
                grid[row_index][cell.column] = origin

        lines = []
        prefix = ("|", True, None)
        blank = ("  |", True, None)
        opening = (" ", True, None)
        closing = (" |", True, None)
        for row_index, row in enumerate(grid):
            pieces = [prefix]
            for content in row:
                if content:
                    pieces.append(opening)
                    pieces.extend(content)
                    pieces.append(closing)
                else:
                    pieces.append(blank)
            lines.append(pieces)
            if row_index == 0:
                lines.append(_eligible("|" + " --- |" * columns))
        return join_chunks(lines, "\n")

    def _block(self, node: Node) -> list[Piece]:
        tag = node.tag
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = self.inline(node.children, "heading")
            return _eligible("#" * int(tag[1]) + " ") + text if text else []
        if tag in ("ul", "ol"):
            return self._list(node)
        if tag == "table":
            return self._table(node)
        return self.inline(node.children)

    def _definition(self, label: str, item: Node) -> list[Piece]:
        """A note's definition. Paragraphs, lists and tables are blocks; later ones are indented by four spaces and
        each is separated from its neighbours by an empty line. A definition whose first block is a list or a table
        is its label alone, an empty line, then the indented block."""
        blocks: list[tuple[str, list[Piece]]] = []
        for kind, content in self._groups(item.children):
            if kind == "inline":
                chunk, shape = self.inline(content), "paragraph"
            elif content.tag in ("ul", "ol"):
                chunk, shape = self._list(content), "block"
            elif content.tag == "table":
                chunk, shape = self._table(content), "block"
            else:
                chunk, shape = self.inline(content.children), "paragraph"
            if chunk:
                blocks.append((shape, chunk))
        parts = [(f"[^{label}]", True, LABEL), (":", True, None)]
        for number, (shape, chunk) in enumerate(blocks):
            if number == 0 and shape == "paragraph":
                parts += _eligible(" ") + indent(chunk, "", "    ")
            else:
                parts += _eligible("\n\n") + indent(chunk, "    ", "    ")
        return parts

    def render(self, html: str) -> Rendered:
        return self.render_tree(parse_html(html))

    def render_tree(self, root: Node) -> Rendered:
        blocks: list[Block] = []
        notes: dict[str, dict[str, Node]] = {"footnote": {}, "endnote": {}}
        body_bytes = 0

        def add(pieces: list[Piece], source_tag: str | None = None) -> None:
            nonlocal body_bytes
            if any(text.strip(_WS) for text, _, _ in pieces):
                body_bytes += sum(len(text.encode("utf-8")) for text, _, _ in pieces) + (2 if blocks else 0)
                blocks.append(Block(pieces, self._block_pictures, source_tag))
                # The body is the blocks, their separators and one LF. It stops as soon as it passes the note limit.
                if body_bytes + 1 > MAX_MARKDOWN_BYTES:
                    raise DocxRefusal("markdown_limit", stage="render")
            self._block_pictures = []

        for kind, content in self._groups(root.children):
            if kind == "inline":
                add(self.inline(content))
                continue
            items = [c for c in content.children if not isinstance(c, str) and c.tag == "li"]
            found = [(k, item) for item in items
                     for k in notes if item.attrs.get("id", "").startswith(f"{k}-")]
            if content.tag in ("ol", "ul") and found:
                for note_kind, item in found:
                    notes[note_kind][item.attrs["id"]] = item
            else:
                add(self._block(content), "caption" if "data-picture-caption" in content.attrs else content.tag)

        # Definitions follow the last block, footnotes first. Each kind is a worklist: the notes the body
        # references, in order of first reference, then every note a written definition names for the first time;
        # when it runs dry the first unnumbered note in source order is numbered and written, and the list goes on.
        for kind, prefix in (("footnote", ""), ("endnote", "e")):
            work, written = self.worklist[kind], set()
            pending = deque(notes[kind])
            while True:
                while work:
                    key = work.popleft()
                    if key in notes[kind] and key not in written:
                        written.add(key)
                        add(self._definition(f"{prefix}{self.labels[kind][key]}", notes[kind][key]))
                while pending and pending[0] in self.labels[kind]:
                    pending.popleft()
                if not pending:
                    break
                self._number_note(kind, pending.popleft())
        return Rendered(blocks, list(self.order), dict(self.placements), body_bytes + 1 if blocks else 0)


def _span(cell: Node, name: str) -> int:
    """A column span is a whole number from 1 to 1,000, else 1. A row span is a whole number of at least 1, else
    1; it has no cap here, the table's shape pass clips it to the table's last row."""
    value = cell.attrs.get(name, "1")
    if not re.fullmatch(r"[0-9]+", value):
        return 1
    number = int(value) if len(value) <= 12 else 10 ** 12
    if name == "colspan":
        return number if 1 <= number <= MAX_COLUMN_SPAN else 1
    return number if number >= 1 else 1


def hint_text(blocks: list[Block], limit: int = HINT_LIMIT) -> str:
    """The text the language hint reads (SPEC-015, "Language of the picture readings"): the eligible text of each
    top-level block, link targets and note labels left out, each `<br>` of a cell read as a space, the blocks joined
    by a blank line and the whole cut at `limit` characters."""
    parts: list[str] = []
    length = 0
    for block in blocks:
        part = "".join(" " if tag == BREAK else text for text, eligible, tag in block.pieces
                       if eligible and tag not in LEFT_OUT)
        if not part:
            continue
        parts.append(part)
        length += len(part) + 2
        if length > limit:
            break
    return "\n\n".join(parts)[:limit]


def native_text_for(blocks: list[Block], index: int) -> str:
    """Native text beside a picture: its block and the next one, placements removed, cut."""
    parts = [blocks[index].native]
    if index + 1 < len(blocks):
        parts.append(blocks[index + 1].native)
    return "\n\n".join(parts)[:NATIVE_TEXT_LIMIT]


@dataclass
class Assembled:
    body: str
    spans: list[dict]
    readings: dict[int, tuple[int, int]]
    placements: list[tuple[int, int, int]]


def assemble(blocks: list[Block], readings: dict[int, str],
             no_content: set[int] | frozenset[int] = frozenset(), *,
             unread: dict[int, str] | None = None) -> Assembled:
    """Join blocks and place each reading after the block holding its first placement; a picture whose two
    readings found nothing readable says so there instead (SPEC-015)."""
    pieces: list[Piece] = []
    unread = unread or {}
    after_reading = False
    for index, block in enumerate(blocks):
        if index:
            pieces.append(("\n" if after_reading else "\n\n", True, None))
        pieces.extend(block.pieces)
        after_reading = False
        placed = [number for number in block.pictures if number in readings or number in no_content or number in unread]
        if placed:
            pieces.append(("\n", True, None))
            for number in placed:
                if number not in readings:
                    reason = unread.get(number, "the model found no readable content")
                    pieces.append((f"\n**Picture {number} · not read: {reason}.**\n",
                                   False, None))
                    continue
                text = (f"\n**Picture {number} · model reading**\n\n{escape_block(readings[number])}\n\n"
                        f"**End of picture {number}**\n")
                pieces.append((text, False, ("reading", number)))
            after_reading = True
    if blocks and not after_reading:
        pieces.append(("\n", True, None))
    spans: list[dict] = []
    reading_ranges: dict[int, tuple[int, int]] = {}
    placements: list[tuple[int, int, int]] = []
    offset = 0
    out = []
    for text, eligible, tag in pieces:
        if not text:
            continue
        end = offset + len(text.encode("utf-8"))
        if tag and tag[0] == "reading":
            reading_ranges[tag[1]] = (offset, end)
        elif tag and tag[0] in ("picture", TABLE_PICTURE):
            placements.append((tag[1], offset, end))
        excluded_inline = tag is not None and tag[0] == TABLE_PICTURE
        if (spans and spans[-1]["eligible"] == eligible and
                spans[-1].get("inline_exclusion", False) == excluded_inline):
            spans[-1]["end_byte"] = end
        else:
            span = {"start_byte": offset, "end_byte": end, "eligible": eligible}
            if excluded_inline:
                span["inline_exclusion"] = True
            spans.append(span)
        out.append(text)
        offset = end
    return Assembled("".join(out), spans, reading_ranges, placements)
