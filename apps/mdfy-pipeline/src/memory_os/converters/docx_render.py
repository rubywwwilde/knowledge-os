"""Render mammoth's small HTML vocabulary to Markdown, keeping the origin of every byte (SPEC-015)."""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from ..markdown_escape import escape_block, escape_inline

RENDERER_VERSION = 2
VOID = {"br", "img", "hr"}
STAND_IN = "\ufffc"  # stands in the source of a line for each generated item, dropped again by position
ALLOWED_SCHEMES = ("http:", "https:", "mailto:")
LINK_ENCODE = re.compile(r"[\x00-\x20<>()]")
PICTURE_PREFIX = "docx-picture:"
ALT_LIMIT = 500
NATIVE_TEXT_LIMIT = 2000

# A piece is (text, eligible, tag); tag is ("picture", N) for a placement and None otherwise.
Piece = tuple[str, bool, tuple | None]


def _eligible(text: str) -> list[Piece]:
    return [(text, True, None)] if text else []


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
    import unicodedata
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
            out.extend(_eligible(separator))
        out.extend(chunk)
    return out


@dataclass
class Block:
    pieces: list[Piece]
    pictures: list[int] = field(default_factory=list)  # numbers first placed in this block

    @property
    def native(self) -> str:
        return "".join(text for text, eligible, _ in self.pieces if eligible)


@dataclass
class Rendered:
    blocks: list[Block]
    order: list[str]            # picture digests by number
    placements: dict[int, int]  # picture number -> placements


class Renderer:
    def __init__(self):
        self.order: list[str] = []
        self.numbers: dict[str, int] = {}
        self.placements: dict[int, int] = {}
        self.labels: dict[str, dict[str, int]] = {"footnote": {}, "endnote": {}}
        self._block_pictures: list[int] = []

    # -- inline ------------------------------------------------------------------------------------

    def _note_label(self, href: str) -> str | None:
        for kind in ("footnote", "endnote"):
            if href.startswith(f"#{kind}-") and not href.startswith(f"#{kind}-ref-"):
                labels = self.labels[kind]
                key = href[1:]
                if key not in labels:
                    labels[key] = len(labels) + 1
                number = labels[key]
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
                items.append(("link", LINK_ENCODE.sub(lambda m: f"%{ord(m.group()):02X}", href), inner))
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
                if kind == "plain":
                    out.extend(_eligible(text))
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
                out.extend(_eligible(marker + text + marker))
            elif kind == "pic":
                out.append(self._placement(token[1], token[2]))
            elif kind == "raw":
                out.extend(_eligible(token[1]))
            elif kind == "link":
                inner = self._line(token[2], escape_inline)
                out.extend(_eligible("["))
                out.extend(inner)
                out.extend(_eligible(f"]({token[1]})"))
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
                entries.extend(nested)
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

    def _table(self, table: Node) -> list[Piece]:
        grid: dict[tuple[int, int], list[Piece]] = {}
        occupied: set[tuple[int, int]] = set()
        columns = 0
        rows = self._rows(table)
        for row_index, cells in enumerate(rows):
            column = 0
            for cell, colspan, rowspan in cells:
                while (row_index, column) in occupied:
                    column += 1
                parts = self._cell_parts(cell)
                grid[(row_index, column)] = join_chunks(parts, "<br>")
                for r in range(row_index, row_index + rowspan):
                    for c in range(column, column + colspan):
                        occupied.add((r, c))
                column += colspan
            columns = max(columns, column, *(c + 1 for (r, c) in occupied if r == row_index))
        if not rows or columns == 0:
            return []
        lines = []
        for row_index in range(len(rows)):
            pieces = _eligible("|")
            for column in range(columns):
                pieces += _eligible(" ") + grid.get((row_index, column), []) + _eligible(" |")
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
        paragraphs: list[list[Piece]] = []
        for kind, content in self._groups(item.children):
            nodes = content if kind == "inline" else content.children
            chunk = self.inline(nodes)
            if chunk:
                paragraphs.append(chunk)
        head = _eligible(f"[^{label}]:")
        if not paragraphs:
            return head
        parts = head + _eligible(" ") + indent(paragraphs[0], "", "    ")
        for paragraph in paragraphs[1:]:
            parts.extend(_eligible("\n\n"))
            parts.extend(indent(paragraph, "    ", "    "))
        return parts

    def render(self, html: str) -> Rendered:
        root = parse_html(html)
        blocks: list[Block] = []
        notes: dict[str, dict[str, Node]] = {"footnote": {}, "endnote": {}}

        def add(pieces: list[Piece]) -> None:
            if any(text.strip(_WS) for text, _, _ in pieces):
                blocks.append(Block(pieces, self._block_pictures))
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
                add(self._block(content))

        # Definitions follow the last block: footnotes first, in order of first reference.
        for kind, prefix in (("footnote", ""), ("endnote", "e")):
            labels = self.labels[kind]
            ordered = sorted(notes[kind], key=lambda key: labels.get(key, len(labels) + 1))
            unreferenced = len(labels)
            for key in ordered:
                if key in labels:
                    number = labels[key]
                else:
                    unreferenced += 1
                    number = unreferenced
                add(self._definition(f"{prefix}{number}", notes[kind][key]))
        return Rendered(blocks, list(self.order), dict(self.placements))


def _span(cell: Node, name: str) -> int:
    value = cell.attrs.get(name, "1")
    return int(value) if value.isdigit() and 1 <= int(value) <= 1000 else 1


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


def assemble(blocks: list[Block], readings: dict[int, str]) -> Assembled:
    """Join blocks and place each reading after the block holding its first placement."""
    pieces: list[Piece] = []
    after_reading = False
    for index, block in enumerate(blocks):
        if index:
            pieces.append(("\n" if after_reading else "\n\n", True, None))
        pieces.extend(block.pieces)
        after_reading = False
        placed = [number for number in block.pictures if number in readings]
        if placed:
            pieces.append(("\n", True, None))
            for number in placed:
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
        elif tag:
            placements.append((tag[1], offset, end))
        if spans and spans[-1]["eligible"] == eligible:
            spans[-1]["end_byte"] = end
        else:
            spans.append({"start_byte": offset, "end_byte": end, "eligible": eligible})
        out.append(text)
        offset = end
    return Assembled("".join(out), spans, reading_ranges, placements)
