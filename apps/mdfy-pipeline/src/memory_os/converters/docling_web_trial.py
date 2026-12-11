"""Source-addressed, inert HTML transport for the optional EPUB and saved-page comparison."""

from array import array
from dataclasses import dataclass, field
from hashlib import sha256
from html import escape, unescape
from html.parser import HTMLParser
import json
import posixpath
import re

from . import local_document as local
from .docx_render import Node


def digest(data):
    return sha256(data).hexdigest()


class Held(Exception):
    """The source exceeds a bound of the isolated comparison."""


class Fragment(str):
    """Sanitizer output with the source event that produced it."""

    def __new__(cls, value, origin):
        result = super().__new__(cls, value)
        result.origin = origin
        return result


class Parts(list):
    def append(self, value):
        if len(self) >= 2 * local.MAX_ELEMENTS:
            raise Held("comparison_web_event_limit")
        part = Fragment(value, self.origin)
        part.source_tag = getattr(self, "source_tag", None)
        super().append(part)


class AddressedSanitizer(local._Sanitizer):
    def __init__(self, raw, markup, kind, pictures, resolve, title):
        super().__init__(pictures, resolve, epub=kind == "epub", generated_title=title,
                         project_spans=True, omit_aria_hidden=kind == "html")
        self.convert_charrefs = False
        self.parts = Parts()
        self.aria_excluded = 0
        self.aria_prose = 0
        self._aria_scope = False
        self._aria_figure = False
        encoding = local._markup_encoding(raw, kind)
        bom = 0
        if encoding == "utf-16":
            encoding, bom = ("utf-16-le" if raw[:2] == b"\xff\xfe" else "utf-16-be"), 2
        elif encoding == "utf-8-sig":
            encoding, bom = "utf-8", 3 if raw.startswith(b"\xef\xbb\xbf") else 0
        self.encoding = encoding
        self.raw_markup = raw[bom:].decode(encoding)
        self.lines = array("I", [0])
        self.offsets = array("I", [bom])
        byte = bom
        for index, char in enumerate(self.raw_markup):
            byte += len(char.encode(encoding))
            self.offsets.append(byte)
            if char == "\n":
                self.lines.append(index + 1)
        self.feed(markup)
        self.close()

    def index(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def mark(self, size):
        start = self.index()
        self.parts.origin = (self.offsets[start], self.offsets[start + size])

    def _start(self, tag, attrs, closed):
        self.mark(len(self.get_starttag_text()))
        self.parts.source_tag = tag
        if self._aria_scope and not self.suppressed:
            self._aria_scope = False
        starts_scope = False
        if self.omit_aria_hidden and (dict(attrs).get("aria-hidden") or "").lower() == "true":
            self.aria_excluded += 1
            starts_scope = not self.suppressed
        super()._start(tag, attrs, closed)
        if starts_scope and self.suppressed:
            self._aria_scope = True
            self._aria_figure = tag == "figure"  # a hidden figure and its caption are a hidden picture, not prose

    def handle_endtag(self, tag):
        start = self.index()
        self.mark(self.raw_markup.find(">", start) + 1 - start)
        super().handle_endtag(tag)

    def handle_data(self, value):
        self.mark(len(value))
        if self._aria_scope:
            if not self.suppressed:
                self._aria_scope = False
            elif value.strip() and not self._aria_figure:
                self.aria_prose += 1  # text inside a subtree that `aria-hidden="true"` removed (SPEC-090)
        super().handle_data(value)

    def entity(self, prefix, name):
        start = self.index()
        end = start + len(prefix) + len(name)
        if self.raw_markup[end:end + 1] == ";":
            end += 1
        self.mark(end - start)
        super().handle_data(unescape(self.raw_markup[start:end]))

    def handle_entityref(self, name):
        self.entity("&", name)

    def handle_charref(self, name):
        self.entity("&#", name)


class Element(Node):
    def __init__(self, tag, attrs, origin, number):
        super().__init__(tag, attrs)
        self.origin, self.number, self.source_tag = origin, number, tag


class StartTag(HTMLParser):
    def handle_starttag(self, tag, attrs):
        self.attrs = dict(attrs)


def tree(parts):
    root = Element("body", {}, None, 0)
    stack = [root]
    attr_parser = StartTag()
    for number, part in enumerate(parts, 1):
        if part.startswith("</"):
            closing = part[2:-1]
            for idx in range(len(stack) - 1, 0, -1):
                if stack[idx].tag == closing:
                    del stack[idx:]
                    break
        elif part.startswith("<"):
            tag = part[1:-1].split(" ", 1)[0]
            # Optional paragraph/list ends must become explicit before Docling sees the input.
            optional = "li" if tag == "li" else "p" if tag in local.HTML_CLOSES_PARAGRAPH else None
            if optional:
                barriers = local.HTML_LISTS | local.HTML_CELLS | {"table"} if optional == "li" else local.HTML_PARAGRAPH_SCOPE
                for idx in range(len(stack) - 1, 0, -1):
                    ancestor = stack[idx].tag
                    if ancestor == optional:
                        del stack[idx:]
                        break
                    if ancestor in barriers:
                        break
            attrs = {}
            if " " in part:
                attr_parser.feed(part)
                attrs = attr_parser.attrs
            node = Element(tag, attrs, part.origin, number)
            node.source_tag = part.source_tag or tag
            stack[-1].children.append(node)
            if tag not in local.VOID:
                if len(stack) >= local.MAX_DEPTH:
                    raise Held("comparison_web_depth_limit")
                stack.append(node)
        elif part:
            stack[-1].children.append(Fragment(unescape(part), part.origin))
    return root


def children(node):
    yield node
    if isinstance(node, Element):
        for child in node.children:
            yield from children(child)


BLOCK = frozenset(("p", "pre", "ol", "ul", "blockquote", "table", "figure", "hr",
                   "h1", "h2", "h3", "h4", "h5", "h6"))


def blocks(parent):
    inline = []
    def flush():
        if any(isinstance(n, Element) or n.strip() for n in inline):
            node = Element("p", {}, None, parent.number)
            node.children = inline.copy()
            return [node]
        return []
    for node in parent.children:
        if isinstance(node, Element) and (node.tag in BLOCK or node.tag == "div"):
            yield from flush()
            inline.clear()
            if node.tag == "div":
                yield from blocks(node)
            else:
                yield node
        else:
            inline.append(node)
    yield from flush()


def inert(node):
    if isinstance(node, str):
        return escape(node, quote=False)
    attrs = {k: v for k, v in node.attrs.items() if k in {"rowspan", "colspan", "alt"}}
    # The worker sees only a private occurrence number. Pixels remain in the parent.
    if node.tag == "img":
        attrs["data-slot"] = str(node.number)
    start = "<" + node.tag + "".join(f' {k}="{escape(v, quote=True)}"' for k, v in attrs.items()) + ">"
    if node.tag in local.VOID:
        return start
    return start + "".join(inert(child) for child in node.children) + f"</{node.tag}>"


@dataclass
class Chapter:
    address: dict
    blocks: list
    nodes: list
    wire: list
    encoding: str
    aria_excluded: int
    aria_prose: int = 0


@dataclass
class Book:
    chapters: list = field(default_factory=list)
    pictures: dict = field(default_factory=dict)
    assets: dict = field(default_factory=dict)
    raster_bytes: int = 0
    markup_bytes: int = 0
    block_count: int = 0


def admit(source, kind, trace, transport_limit):
    if not source:
        raise local.LocalDocumentError("empty_source", "sanitize")
    book = Book()
    original = digest(source)

    def chapter(ordinal, identifier, member, raw, markup, title, resolve):
        if len(raw) > local.MAX_HTML:
            raise Held("comparison_web_markup_limit")
        if ordinal:
            address = {"spine": ordinal, "manifest_id": identifier, "member": member, "member_sha256": digest(raw)}
        else:
            address = {}
        address["source_sha256"] = original
        def picture(value):
            asset = resolve(value)
            key = f"picture-slot-{len(book.pictures) + 1}.png"
            location = {"asset_sha256": digest(asset.data) if asset.data and not asset.reason else None,
                        "reason": asset.reason, "media_type": asset.media_type}
            if value.lower().startswith("data:"):
                location["resource"] = "data"
            elif ordinal and asset.data and not asset.reason:
                location["member"] = local._package_path(posixpath.dirname(member), value)
            if asset.data:
                book.raster_bytes += len(asset.data)
                if book.raster_bytes > 24 * 1024**2:
                    raise Held("comparison_web_image_limit")
            book.assets[key] = location
            return asset
        sanitized = AddressedSanitizer(raw, markup, kind, book.pictures, picture, title)
        root = tree(sanitized.parts)
        groups, nodes, wire = [], [], []
        for outer in blocks(root):
            content = list(children(outer))
            if not any((isinstance(n, str) and n.strip()) or
                       (isinstance(n, Element) and n.tag in {"img", "hr", "table"}) for n in content):
                continue
            groups.append(outer)
            nodes.append(content)
            piece = inert(outer)
            book.markup_bytes += len(piece.encode())
            book.block_count += 1
            if book.markup_bytes > min(transport_limit, local.MAX_HTML) or book.block_count > 8192:
                raise Held("comparison_web_transport_limit")
            wire.append(piece)
        book.chapters.append(Chapter(address, groups, nodes, wire, sanitized.encoding, sanitized.aria_excluded,
                                    sanitized.aria_prose))
        return sum(len(p.encode()) for p in sanitized.parts), sanitized.elements

    if kind == "html":
        chapter(0, None, None, source, local._decode_markup(source, kind), "", local._html_picture)
    else:
        local._epub_markup(source, book.pictures, trace, project_spans=True, chapter_reader=chapter)
    wire = json.dumps([c.wire for c in book.chapters], ensure_ascii=False, separators=(",", ":")).encode()
    if len(wire) > transport_limit:
        raise Held("comparison_web_transport_limit")
    return book, wire


def literal(node):
    if isinstance(node, str):
        return str(node)
    if node.tag == "br":
        return "\n"
    return "".join(literal(child) for child in node.children)


def compact(text):
    return " ".join(text.split())


def intervals(node):
    return [list(part.origin) for part in children(node) if isinstance(part, str)]


def table_grid(node, renderer):
    rows = renderer._rows(node)
    shape, width = renderer._shape(rows)
    if width > 512 or renderer.slots > 100_000:
        raise Held("comparison_web_grid_limit")
    cells = []
    for row, placements in enumerate(shape, 1):
        for cell in placements:
            cells.append({"node": cell.node.number, "origin": [row, cell.column + 1],
                          "tag": cell.node.tag, "rowspan": cell.rowspan, "colspan": cell.colspan,
                          "tag_interval": list(cell.node.origin), "source_intervals": intervals(cell.node),
                          "text": literal(cell.node), "slots": [n.attrs["src"] for n in children(cell.node)
                                                                  if isinstance(n, Element) and n.tag == "img"]})
    return {"shape": [len(rows), width], "cells": cells}


def prepare_grids(book):
    from .docx_render import Renderer
    renderer = Renderer(project_spans=True)
    grids = {}
    for chapter in book.chapters:
        for content in chapter.nodes:
            for node in content:
                if isinstance(node, Element) and node.tag == "table":
                    grids[id(node)] = table_grid(node, renderer)
    return grids


def bindings(node, book):
    placements = {}
    def visit(part, owners, caption=None):
        if isinstance(part, str):
            return
        if part.origin is not None:
            owners = owners + [{"tag": part.source_tag, "node": part.number}]
        if part.tag == "figure":
            captions = [n for n in part.children if isinstance(n, Element) and n.tag == "figcaption"]
            def owned_images(container):
                for child in container.children:
                    if isinstance(child, Element) and child.tag != "figure":
                        if child.tag == "img":
                            yield child
                        else:
                            yield from owned_images(child)
            caption = captions[0] if len(captions) == len(list(owned_images(part))) == 1 else None
        if part.tag == "img":
            key = part.attrs["src"]
            placements[key] = book.assets[key] | {"slot": key, "node": part.number, "owners": owners,
                                                 "tag_interval": list(part.origin), "alt": part.attrs.get("alt", "")}
            if caption is not None and (label := compact(literal(caption))):
                placements[key].update(label=label, label_source="figcaption", caption_node=caption.number,
                                       caption_intervals=intervals(caption))
            elif alt := part.attrs.get("alt"):
                placements[key].update(label=alt, label_source="alt")
        for child in part.children:
            visit(child, owners, caption)
    visit(node, [])
    return placements


# HTMLDocumentBackend._clean_unicode in the pinned backend applies these replacements.
# They are comparisons only. The published supplement keeps the original punctuation.
DOCLING_UNICODE = str.maketrans({
    **dict.fromkeys("‐‑‒–—―", "-"), **dict.fromkeys("‘’", "'"), **dict.fromkeys("“”", '"'),
    **dict.fromkeys("\u200b\u200c\u200d\u00ad\ufeff\u2060", ""), "…": "...",
})


def reconcile(outer, observed, grid):
    """Check ordered worker values against the outer source block before using either contribution."""
    texts = [item["text"] for item in observed if "text" in item]
    native = literal(outer)
    flat = lambda text: "".join(text.split())
    if outer.tag == "table":
        tables = [item["cells"] for item in observed if "cells" in item]
        if len(tables) != 1 or len(tables[0]) != len(grid["cells"]):
            raise ValueError("comparison_web_table_unowned")
        cell_nodes = {n.number: n for n in children(outer) if isinstance(n, Element) and n.tag in {"th", "td"}}
        mode = "docling-cells"
        for actual, source in zip(tables[0], grid["cells"], strict=True):
            node = cell_nodes[source["node"]]
            if flat(actual["text"]) != flat(source["text"]):
                raise ValueError("comparison_web_cell_mismatch")
            if (actual["origin"], actual["rowspan"], actual["colspan"], actual["header"]) != (
                    source["origin"], source["rowspan"], source["colspan"], source["tag"] == "th"):
                mode = "source-cell-roles-and-spans"
            if (len(node.children) == 1 and isinstance(node.children[0], str)
                    and node.children[0] == actual["text"]):
                node.children[0] = Fragment(actual["text"], node.children[0].origin)
        return mode
    if len(texts) == 1 and native == texts[0] and len(outer.children) == 1 and isinstance(outer.children[0], str):
        outer.children[0] = Fragment(texts[0], outer.children[0].origin)
        return "docling-literal"
    alt = {flat(n.attrs["alt"]) for n in children(outer)
           if isinstance(n, Element) and n.tag == "img" and n.attrs.get("alt")}
    target, cursor, matched = flat(native).translate(DOCLING_UNICODE), 0, 0
    alt = {label.translate(DOCLING_UNICODE) for label in alt}
    for item in observed:
        run = flat(item.get("text", "")).translate(DOCLING_UNICODE)
        if not run:
            continue
        start = target.find(run, cursor)
        if start == -1:
            if item["label"] == "caption" and run in alt:
                continue
            raise ValueError("comparison_web_literal_mismatch")
        matched += len(run)
        cursor = start + len(run)
    if not observed and outer.tag != "hr" and not any(isinstance(n, Element) and n.tag == "img" for n in children(outer)):
        raise ValueError("comparison_web_block_unowned")
    if native.translate(DOCLING_UNICODE) != native and flat(" ".join(texts)) != flat(native):
        return "source-literal-unicode"
    return "docling-text-with-source-markup" if matched == len(target) else "source-literal-supplement"


def block_pieces(node, renderer, bindings):
    from .docx_render import AUTHORED, PICTURE_PREFIX, indent, join_chunks
    if node.tag == "pre":
        text = literal(node)
        fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
        return [(fence + "\n", True, None), (text, True, AUTHORED),
                (("" if text.endswith("\n") else "\n") + fence, True, None)]
    if node.tag == "hr":
        return [("---", True, None)]
    for part in children(node):
        if isinstance(part, Element) and part.tag == "img":
            key = part.attrs["src"]
            part.attrs["src"] = PICTURE_PREFIX + key
            if bindings[key].get("label_source") == "figcaption":
                part.attrs["alt"] = ""
    if node.tag == "figure":
        pieces = []
        inline = []
        for child in node.children:
            if isinstance(child, Element) and child.tag in {"p", "figcaption", "table", "ul", "ol"}:
                if run := renderer.inline(inline):
                    pieces.append(run)
                inline.clear()
                if line := renderer._block(child):
                    pieces.append(line)
            else:
                inline.append(child)
        if run := renderer.inline(inline):
            pieces.append(run)
        return join_chunks(pieces, "\n\n")
    if node.tag == "table":
        captions = [renderer.inline(child.children) for child in node.children
                    if isinstance(child, Element) and child.tag == "caption"]
        return join_chunks([part for part in [*captions, renderer._block(node)] if part], "\n")
    if node.tag == "blockquote":
        groups = blocks(node)
        quoted = [renderer._block(group) for group in groups]
        return indent(join_chunks(quoted, "\n\n"), "> ", "> ")
    return renderer._block(node)


def reconcile_document(book, reply, grids, identity):
    from .docx_render import Block, Renderer, Rendered
    renderer = Renderer(project_spans=True)
    groups = iter(reply["items"])
    records, payload, visual_blocks = [], [], []
    actual_refs = set()
    for spine_index, chapter in enumerate(book.chapters, 1):
        stack = []
        heading_paths = set()
        reserved = {compact(literal(n)) for n in chapter.blocks if re.fullmatch("h[1-6]", n.tag)}
        prefix = [f'epub:spine:{spine_index}'] if "spine" in chapter.address else []
        for idx, (outer, content) in enumerate(zip(chapter.blocks, chapter.nodes, strict=True), 1):
            group = next(groups, {})
            if (group.get("ordinal"), group.get("block")) != (spine_index, idx):
                raise ValueError("comparison_web_order_invalid")
            record_id = f"{spine_index}/block/{idx}"
            observed = group["observed"]
            refs = [o["ref"] for o in observed]
            if len(refs) != len(set(refs)) or actual_refs.intersection(refs):
                raise ValueError("comparison_web_reference_invalid")
            actual_refs.update(refs)
            for ref in refs:
                if not ref.startswith(f"{spine_index}/#/"):
                    raise ValueError("comparison_web_reference_invalid")
            placement = bindings(outer, book)
            grid = grids.get(id(outer))
            contribution = reconcile(outer, observed, grid)
            location = chapter.address | {"block": idx, "node": outer.number, "source_tag": outer.tag,
                                         "tag_interval": outer.origin, "source_intervals": intervals(outer),
                                         "source_nodes": [{"node": n.number, "tag": n.source_tag, "interval": n.origin}
                                                          for n in content if isinstance(n, Element) and n.origin],
                                         "contribution": contribution, "docling_items": observed}
            kind = {"ul": "list", "ol": "list", "table": "table", "figure": "picture", "pre": "code",
                    "blockquote": "quote", "hr": "delimiter"}.get(outer.tag, "paragraph")
            if re.fullmatch("h[1-6]", outer.tag):
                kind = "heading"
                level = int(outer.tag[1])
                text = compact(literal(outer))
                while stack and stack[-1][0] >= level:
                    stack.pop()
                parents = tuple(label for _, label in stack)
                discriminator = text
                if parents + (text,) in heading_paths:
                    count = 2
                    while f"{text} [{count}]" in reserved or parents + (f"{text} [{count}]",) in heading_paths:
                        count += 1
                    discriminator = f"{text} [{count}]"
                stack.append((level, discriminator))
                heading_paths.add(parents + (discriminator,))
                location.update(heading_level=level, heading_label=text)
            if placement:
                location["pictures"] = list(placement.values())
            if grid:
                location["grid"] = grid
            record = {"id": record_id, "kind": kind, "location": location,
                      "headings": prefix + [label for _, label in stack]}
            records.append(record)
            pieces = block_pieces(outer, renderer, placement)
            if not pieces:
                raise ValueError("comparison_web_empty_item")
            payload.append(pieces)
            visual_blocks.append(Block(pieces, renderer._block_pictures, outer.tag))
            renderer._block_pictures = []
    if next(groups, None) is not None:
        raise ValueError("comparison_web_order_invalid")
    if set(renderer.order) != set(book.pictures) or any(v != 1 for v in renderer.placements.values()):
        raise ValueError("comparison_web_picture_ownership_invalid")
    rendered = Rendered(visual_blocks, renderer.order, renderer.placements)
    return records, payload, local.Document(rendered, book.pictures, identity, local.TABLE_PROFILE)


def project_proposals(records, raw_proposals):
    owners = {ref["ref"]: record for record in records for ref in record["location"]["docling_items"]}
    proposals, covered = [], set()
    for raw in raw_proposals:
        if not isinstance(raw, list) or not raw or any(not isinstance(ref, str) or ref not in owners for ref in raw):
            raise ValueError("comparison_web_chunk_reference_invalid")
        if len({owners[ref]["location"].get("spine") for ref in raw}) != 1:
            raise ValueError("comparison_web_chunk_chapter_invalid")
        proposals.append(list(dict.fromkeys(owners[ref]["id"] for ref in raw)))
        covered.update(raw)
    optional = {"title", "section_header", "picture", "caption"}
    for record in records:
        actual = record["location"]["docling_items"]
        if any(ref["label"] not in optional and ref["ref"] not in covered for ref in actual):
            raise ValueError("comparison_web_chunk_coverage_invalid")
        if not any(ref["ref"] in covered for ref in actual):
            record["supplement"] = True
    return proposals


def validated_pictures(book, deadline):
    from time import monotonic
    from .. import visual_input as visual
    cache, blobs, slots = {}, {}, {}
    total = 0
    for key, picture in book.pictures.items():
        if picture.reason:
            continue
        address = book.assets[key]
        unique = (address["asset_sha256"], picture.media_type)
        if unique not in cache:
            if len(cache) >= visual.MAX_DECODES or monotonic() + visual.NORMALIZE_SECONDS >= deadline:
                raise Held("comparison_web_image_limit")
            cache[unique] = visual.normalize_picture(picture.data, picture.media_type)
        outcome = cache[unique]
        if isinstance(outcome, visual.PictureRefusal):
            book.pictures[key] = local.Picture(reason=outcome.reason)
            address["reason"] = outcome.reason
            continue
        total += len(outcome.data)
        if total > 24 * 1024**2:
            raise Held("comparison_web_image_limit")
        normalized = digest(outcome.data)
        address.update(normalized_sha256=normalized, normalized_media_type=outcome.media_type,
                       normalized_bytes=len(outcome.data))
        slots[key] = outcome
        blobs[normalized + ".png"] = outcome.data
    return slots, blobs


def output_pieces(pieces, *, code):
    """Separate converter-owned emphasis and Markdown escapes from authored output bytes."""
    from string import punctuation
    from .docx_render import AUTHORED
    escaped = re.compile(r"\\([" + re.escape(punctuation) + "])")
    for value, eligible, tag in pieces:
        if tag != AUTHORED or code:
            yield value, eligible, tag
            continue
        emphasis = re.fullmatch(r"(\*{1,3})(.+)\1", value, re.S)
        if emphasis:
            marker, value = emphasis.groups()
            yield marker, False, None
        start = 0
        for match in escaped.finditer(value):
            if match.start() > start:
                yield value[start:match.start()], True, tag
            yield "\\", False, None
            yield match[1], True, tag
            start = match.end()
        if start < len(value):
            yield value[start:], True, tag
        if emphasis:
            yield marker, False, None


def publish_body(records, payload, document, outcomes, directory):
    from ..markdown_escape import escape_inline
    from ..notes import MAX_MARKDOWN_BYTES
    from .docx_render import AUTHORED, TABLE_PICTURE
    parts, spans = [], []
    offset = range_count = 0
    def append(value, eligible):
        nonlocal offset
        if not value:
            return
        end = offset + len(value.encode())
        if end > MAX_MARKDOWN_BYTES:
            raise Held("comparison_web_markdown_limit")
        if spans and spans[-1]["eligible"] == eligible:
            spans[-1]["end_byte"] = end
        else:
            spans.append({"start_byte": offset, "end_byte": end, "eligible": eligible})
        parts.append(value)
        offset = end

    for index, (record, pieces) in enumerate(zip(records, payload, strict=True)):
        location = record["location"]
        pictures = {item["slot"]: item for item in location.get("pictures", [])}
        contributions = []
        record["start_byte"] = offset
        for value, eligible, tag in output_pieces(pieces, code=record["kind"] == "code"):
            if not value:
                continue
            start = offset
            contribution = "authored" if tag == AUTHORED else "generated"
            if tag and tag[0] in {"picture", TABLE_PICTURE}:
                number = tag[1]
                key = document.rendered.order[number - 1]
                fact = pictures[key]
                label = escape_inline(fact["label"]) if fact.get("label_source") == "alt" else f"Picture {number}"
                if normalized := fact.get("normalized_sha256"):
                    value = f"![{label}]({directory}/{normalized}.png)"
                else:
                    value = f"[{label}]"
                outcome = outcomes[number - 1]
                fact["outcome"] = outcome
                fact["start_byte"] = offset
                append(value, False)
                if "text" in outcome:
                    reading = escape_inline(outcome["text"].replace("\n", " "))
                    if tag[0] == TABLE_PICTURE:
                        reading = reading.replace("|", "&#124;")
                    append(f" (Picture {number} · model reading: ", False)
                    fact["reading_start_byte"] = offset
                    append(reading, False)
                    fact["reading_end_byte"] = offset
                    append(")", False)
                else:
                    reason = outcome["reason"]
                    phrase = local.PICTURE_WORDS.get(reason, reason)
                    append(f" (Picture {number} · {phrase})", False)
                fact["end_byte"] = offset
                contribution = "picture"
            else:
                append(value, eligible and tag == AUTHORED)
            if contributions and contributions[-1]["source"] == contribution:
                contributions[-1]["end_byte"] = offset
            else:
                range_count += 1
                if range_count > 100_000:
                    raise Held("comparison_web_range_limit")
                contributions.append({"start_byte": start, "end_byte": offset, "source": contribution})
        record["end_byte"] = offset
        location["output_ranges"] = contributions
        append("\n" if index == len(records) - 1 else "\n\n", False)
        location["separator_range"] = [record["end_byte"], offset]
    return "".join(parts), spans
