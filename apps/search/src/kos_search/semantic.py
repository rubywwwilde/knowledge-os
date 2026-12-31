"""Validation and projection for the Search fragment metadata wire format."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from hashlib import sha256
from html import unescape
import json
import math
import re
import unicodedata

from markdown_it import MarkdownIt


FORMAT_VERSION = 1
READER = "semantic"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
BARE_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})\Z")
LINE_END = re.compile(r"\r\n?|\n")
BYTE_LINE_END = re.compile(rb"\r\n?|\n")
PARAGRAPH = re.compile(r"(?:\r\n|\r(?!\n)|(?<!\r)\n)[ \t]*(?:\r\n|\r(?!\n)|(?<!\r)\n)")
HTML_TABLE = re.compile(r"<table\b[^>]*>.*?</table\s*>", re.IGNORECASE | re.DOTALL)
HTML_ROW = re.compile(r"<tr\b[^>]*>.*?</tr\s*>", re.IGNORECASE | re.DOTALL)
HTML_HEAD = re.compile(r"<th\b[^>]*>(.*?)</th\s*>", re.IGNORECASE | re.DOTALL)
HTML_TAG = re.compile(r"<[^>]+>")
BR = re.compile(r"<br(?: ?/)?>")
MARKDOWN = MarkdownIt("commonmark").enable("table")


class SourceContentMismatch(Exception):
    """A trusted versioned envelope names a different original file."""


class MetadataRefusal(ValueError):
    """The note can be indexed, but the optional object cannot be used."""


def cell_text(value: str) -> str:
    """SPEC-106, Part 2: the plain text of one table cell's HTML: each `<br>` form one space, `html.unescape`, trimmed."""
    return unescape(BR.sub(" ", value)).strip()


def content_digest(value) -> str | None:
    if isinstance(value, str):
        if DIGEST.fullmatch(value):
            return value
        if BARE_DIGEST.fullmatch(value):
            return "sha256:" + value
    return None


def text_value(value) -> bool:
    return isinstance(value, str) and bool(value.strip()) and not re.search(r"[\ud800-\udfff]", value)


def string_list(value) -> list[str]:
    return [item for item in value if text_value(item)] if isinstance(value, list) else []


def _unique_pairs(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise MetadataRefusal("metadata_json_invalid")
    return result


def _invalid_number(_value):
    raise MetadataRefusal("metadata_json_invalid")


def _extent(value) -> tuple[int, int] | None:
    if not isinstance(value, dict) or set(value) != {"start_byte", "end_byte"}:
        return None
    start, stop = value["start_byte"], value["end_byte"]
    return (start, stop) if type(start) is int and type(stop) is int and 0 <= start < stop else None


def _utf8_boundary(source: bytes, position: int) -> bool:
    return position == len(source) or source[position] & 0xC0 != 0x80


def _bounded_number(value) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def cell_address(value) -> tuple[str, int] | None:
    match = CELL.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return None
    letters, row = match[1], int(match[2])
    if (len(letters), letters) <= (3, "XFD") and row <= 1_048_576:
        return letters, row
    return None


def _validate_bbox(box) -> dict:
    dims = {"left", "top", "right", "bottom", "page_width", "page_height"}
    if (not isinstance(box, dict) or set(box) != dims | {"origin", "unit"}
            or box["origin"] != "top_left" or box["unit"] != "pt"
            or not all(_bounded_number(box[key]) for key in dims)
            or not 0 <= box["left"] < box["right"] <= box["page_width"]
            or not 0 <= box["top"] < box["bottom"] <= box["page_height"]):
        raise MetadataRefusal("metadata_location_invalid")
    names = {"page_width": "pageWidth", "page_height": "pageHeight"}
    return {names.get(key, key): value for key, value in box.items()}


def _address(item: dict) -> dict:
    kind = item.get("kind")
    keys = {"kind", "source_range"}
    location = {"kind": kind}
    if kind == "time":
        start, end = item.get("start_ms"), item.get("end_ms")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= (1 << 53) - 1:
            raise MetadataRefusal("metadata_location_invalid")
        keys.update(("start_ms", "end_ms"))
        location.update(startMs=start, endMs=end)
    elif kind in ("page", "slide", "sheet"):
        number = item.get("number")
        if type(number) is not int or not 1 <= number <= (1 << 53) - 1:
            raise MetadataRefusal("metadata_location_invalid")
        location["number"] = number
        keys.add("number")
        if kind == "page" and "bbox" in item:
            keys.add("bbox")
            location["bbox"] = _validate_bbox(item["bbox"])
        if kind == "sheet":
            keys.add("name")
            if not text_value(item.get("name")):
                raise MetadataRefusal("metadata_location_invalid")
            location["name"] = item["name"]
            if "from_cell" in item or "to_cell" in item:
                keys.update(("from_cell", "to_cell"))
                first, last = cell_address(item.get("from_cell")), cell_address(item.get("to_cell"))
                if (not first or not last or first[1] > last[1]
                        or (len(first[0]), first[0]) > (len(last[0]), last[0])):
                    raise MetadataRefusal("metadata_location_invalid")
                location.update(fromCell=item["from_cell"], toCell=item["to_cell"])
    else:
        raise MetadataRefusal("metadata_location_invalid")
    if set(item) != keys:
        raise MetadataRefusal("metadata_location_invalid")
    return location


def projected_range(start: int, stop: int) -> dict[str, int]:
    return {"offset": start, "bytes": stop - start}


def _locations(values, source: bytes, fragment_start: int, fragment_stop: int) -> list[dict]:
    if not isinstance(values, list) or not values:
        raise MetadataRefusal("metadata_location_invalid")
    locations, seen = [], set()
    previous_start = fragment_start
    for item in values:
        extent = _extent(item.get("source_range")) if isinstance(item, dict) else None
        if (not extent or not previous_start <= extent[0] < extent[1] <= fragment_stop
                or not all(_utf8_boundary(source, value) for value in extent)):
            raise MetadataRefusal("metadata_location_range")
        address = _address(item)
        address["sourceRange"] = projected_range(*extent)
        identity = json.dumps(address, sort_keys=True, ensure_ascii=False)
        if identity not in seen:
            locations.append(address)
            seen.add(identity)
        previous_start = extent[0]
    return locations


def metadata_for(envelope, *, content_id, note_content_id, source_sha256, source, fragments):
    """Return optional metadata by anchor, its accepted digest and the refusal reason."""
    if envelope is None:
        return {}, None, None
    try:
        return _read_metadata(envelope, content_id, note_content_id, source_sha256, source, fragments)
    except MetadataRefusal as error:
        return {}, None, str(error)


def _read_metadata(envelope, content_id, note_content_id, source_sha256, source, fragments):
    if not isinstance(envelope, dict) or type(envelope.get("version")) is not int or envelope["version"] != FORMAT_VERSION:
        raise MetadataRefusal("metadata_version_unsupported")
    received = envelope.get("sha256")
    if not isinstance(received, str) or not DIGEST.fullmatch(received):
        raise MetadataRefusal("metadata_digest_invalid")
    if set(envelope) == {"version", "sha256", "omitted"} and envelope["omitted"] == "too_large":
        raise MetadataRefusal("metadata_request_too_large")
    payload = envelope.get("json")
    if set(envelope) != {"version", "sha256", "json"} or not isinstance(payload, str):
        raise MetadataRefusal("metadata_envelope_invalid")
    try:
        encoded = payload.encode("utf-8")
    except UnicodeError as error:
        raise MetadataRefusal("metadata_json_invalid") from error
    if received != "sha256:" + sha256(encoded).hexdigest():
        raise MetadataRefusal("metadata_digest_mismatch")
    try:
        document = json.loads(payload, object_pairs_hook=_unique_pairs, parse_constant=_invalid_number)
    except (ValueError, RecursionError) as error:
        raise MetadataRefusal("metadata_json_invalid") from error
    if not isinstance(document, dict) or set(document) != {"content_id", "note_content_id", "source_sha256", "fragments"}:
        raise MetadataRefusal("metadata_json_invalid")
    if (document["content_id"], document["note_content_id"], document["source_sha256"]) != (
            content_id, note_content_id, source_sha256):
        raise MetadataRefusal("metadata_identity_mismatch")
    if not isinstance(document["fragments"], list) or not document["fragments"]:
        raise MetadataRefusal("metadata_fragments_invalid")
    by_id = {entry["id"]: (position, entry) for position, entry in enumerate(fragments)}
    mapped = {}
    previous = -1
    for item in document["fragments"]:
        fields = {"title", "heading_path", "locations"}
        if (not isinstance(item, dict) or not set(item) & fields
                or set(item) - (fields | {"anchor", "source_range"})):
            raise MetadataRefusal("metadata_fragment_invalid")
        anchor = item.get("anchor")
        if not isinstance(anchor, str) or anchor not in by_id:
            raise MetadataRefusal("metadata_anchor_unknown")
        position, fragment = by_id[anchor]
        if position <= previous:
            raise MetadataRefusal("metadata_anchor_order")
        previous = position
        start, stop = fragment["source_start_byte"], fragment["source_end_byte"]
        if _extent(item.get("source_range")) != (start, stop):
            raise MetadataRefusal("metadata_fragment_range")
        metadata = {}
        if "title" in item:
            if not text_value(item["title"]):
                raise MetadataRefusal("metadata_fragment_title")
            metadata["title"] = item["title"]
        if "heading_path" in item:
            path = item["heading_path"]
            if not isinstance(path, list) or not path or not all(text_value(value) for value in path):
                raise MetadataRefusal("metadata_heading_path")
            metadata["headingPath"] = path
        if "locations" in item:
            metadata["locations"] = _locations(item["locations"], source, start, stop)
        mapped[anchor] = metadata
    return mapped, received, None


def clipped_locations(locations: list[dict], start: int, stop: int) -> list[dict]:
    result = []
    for address in locations:
        extent = address["sourceRange"]
        first = max(start, extent["offset"])
        last = min(stop, extent["offset"] + extent["bytes"])
        if first < last:
            result.append({**address, "sourceRange": projected_range(first, last)})
    return result


@dataclass(frozen=True)
class Heading:
    start: int            # first byte of its first line
    end: int              # the byte after its last line (a setext heading has two)
    chain: tuple[int, ...]   # indexes of the headings of its path, itself last
    title: str
    level: int


def front_matter_end(source: bytes) -> int:
    """The byte after a source-authored front matter, or 0."""
    match = re.match(rb"---[ \t]*(?:\r\n|\r|\n).*?(?:\r\n|\r|\n)(?:---|\.\.\.)[ \t]*(?:\r\n|\r|\n|$)", source, re.DOTALL)
    return match.end() if match else 0


def headings(source: bytes) -> list[Heading]:
    """Literal document headings, without Markdown in code or source-authored front matter. One parse serves the heading
    path of a unit and the decision that a fragment holds nothing but headings (SPEC-097 S0-1, S0-3, S0-4)."""
    start = front_matter_end(source)
    body = source[start:]
    offsets = [start, *(start + match.end() for match in BYTE_LINE_END.finditer(body))]
    tokens = MARKDOWN.parse(body.decode())
    result, stack = [], []
    for index, token in enumerate(tokens):
        if token.type != "heading_open" or token.level != 0 or token.map is None:
            continue
        title = tokens[index + 1].content.strip()
        if not title:
            continue
        level = int(token.tag[1])
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, len(result)))
        end = offsets[token.map[1]] if token.map[1] < len(offsets) else len(source)
        result.append(Heading(offsets[token.map[0]], end, tuple(position for _, position in stack), title, level))
    return result


def heading_paths(source: bytes) -> tuple[list[int], list[list[str]]]:
    """The start of each literal heading and the titles of its path."""
    found = headings(source)
    return [heading.start for heading in found], [[found[k].title for k in heading.chain] for heading in found]


def linked_entries(header: dict, source: bytes, anchors: set[str]):
    """Yield valid note-level entries in note order and the known anchors each reaches."""
    fields = (("summary_points", "b"), ("topics", "t"), ("mentions", "m"), ("outcomes", "o"))
    for key, prefix in fields:
        entries = header.get(key)
        if not isinstance(entries, list):
            continue
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            identifier = entry.get("id")
            if not isinstance(identifier, str) or not re.fullmatch(fr"{prefix}[1-9][0-9]*", identifier):
                continue
            reached = list(dict.fromkeys(anchor for anchor in string_list(entry.get("anchors")) if anchor in anchors))
            if not reached or identifier in seen:
                continue
            if key == "mentions":
                name, kind = entry.get("name"), entry.get("type")
                if not text_value(name) or not text_value(kind) or name.encode() not in source:
                    continue
            seen.add(identifier)
            yield key, entry, reached


def _table_positions(text: str, offsets: list[int]):
    tokens = MARKDOWN.parse(text)
    tables = []
    opened = None
    for token in tokens:
        if token.type == "html_block" and token.map is not None:
            base = offsets[token.map[0]]
            stop = offsets[token.map[1]] if token.map[1] < len(offsets) else len(text)
            for match in HTML_TABLE.finditer(text, base, stop):
                rows = list(HTML_ROW.finditer(text, match.start(), match.end()))
                header_rows = []
                for row in rows:
                    cells = HTML_HEAD.findall(row.group())
                    if not cells:
                        break
                    header_rows.append((row.end(), " | ".join(cell_text(HTML_TAG.sub("", BR.sub(" ", cell))) for cell in cells)))
                header_end = header_rows[-1][0] if header_rows else match.start()
                header = "\n".join(value for _, value in header_rows)
                tables.append((match.start(), match.end(), header_end, header, [row.start() for row in rows]))
        elif token.type == "table_open" and token.map is not None:
            start, stop = token.map
            end = offsets[stop] if stop < len(offsets) else len(text)
            header_end = offsets[start + 2] if start + 2 < len(offsets) else end
            header = text[offsets[start]:offsets[start + 1]].strip()
            opened = (offsets[start], end, header_end, header, [])
        elif token.type == "tr_open" and opened is not None and token.map is not None:
            opened[4].append(offsets[token.map[0]])
        elif token.type == "table_close" and opened is not None:
            tables.append(opened)
            opened = None
    return tables


UNIT_BYTES = 2000   # a unit's UTF-8 bytes at most: 8 passages of this size fill the answer's 16,000 bytes, so each is sent whole
CLOSING = ("Po", "Pe", "Pf")   # Unicode punctuation that may end a thought: other, closing bracket, final quote
BREAKING = ("Po", "Pe")   # punctuation a piece may end just after when its script writes no spaces
AMBIGUOUS = {'"', "'"}    # Po, but may open a quotation: never the end of a piece


def fit_end(text: str, start: int, stop: int, limit: int) -> int:
    """The largest end in (start, stop] whose `text[start:end]` takes at most `limit` UTF-8 bytes; one character at least."""
    width = len(text[start:stop].encode())
    if width <= limit:
        return stop
    kept = len(text[start:stop].encode()[:limit].decode("utf-8", "ignore"))
    return start + max(1, kept)


def soft_end(text: str, start: int, stop: int) -> int:
    """Where a piece that must end inside a line ends, at or before `stop`, in the piece's latter half: after the last white space
    that follows punctuation, else after the last white space, else (a script written without spaces) just after the last
    punctuation of category Po or Pe other than the ASCII quote marks, which may open a quotation, else at `stop`, a character boundary. Unicode categories only, so no language's word list
    or full stop is assumed."""
    half = start + (stop - start) // 2
    space = mark = None
    for k in range(stop - 1, half, -1):
        if text[k].isspace():
            if unicodedata.category(text[k - 1]) in CLOSING:
                return k + 1
            space = space or k + 1
        elif mark is None and unicodedata.category(text[k - 1]) in BREAKING and text[k - 1] not in AMBIGUOUS:
            mark = k
    return space or mark or stop


def split_fragment(text: str, limit: int, byte_limit: int = UNIT_BYTES):
    """Yield contiguous character ranges of at most `limit` characters and `byte_limit` UTF-8 bytes, with repeated table headings
    outside their ranges."""
    if len(text) <= limit and len(text.encode()) <= byte_limit:
        yield 0, len(text), ""
        return
    offsets = [0, *(match.end() for match in LINE_END.finditer(text))]
    tables = _table_positions(text, offsets)
    preferred = sorted({match.end() for match in PARAGRAPH.finditer(text)}
                       | {edge for start, stop, _, _, rows in tables for edge in (start, *rows, stop)})
    start = 0
    while start < len(text):
        stop = fit_end(text, start, min(start + limit, len(text)), byte_limit)
        if stop < len(text):
            position = bisect_right(preferred, stop) - 1
            if position >= 0 and preferred[position] > start:
                stop = preferred[position]
            else:
                position = bisect_right(offsets, stop) - 1
                if offsets[position] > start:
                    stop = offsets[position]
                else:
                    stop = soft_end(text, start, stop)
            if stop > start + 1 and text[stop - 1:stop + 1] == "\r\n":
                stop -= 1
        header = next((value for beginning, end, header_end, value, _ in tables
                       if beginning < start < end and header_end <= start), "")
        yield start, stop, header
        start = stop
