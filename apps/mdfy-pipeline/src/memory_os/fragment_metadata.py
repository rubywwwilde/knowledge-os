"""Build optional Search metadata from trusted publication and conversion evidence."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite
import re

from markdown_it import MarkdownIt


_HASH = re.compile(r"[0-9a-f]{64}")
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")


@dataclass(frozen=True)
class FragmentMetadata:
    """An encoded, validated envelope for one original file and one published note."""

    content_id: str
    note_content_id: str
    sha256: str
    json: str


def _bare(value):
    return value.removeprefix("sha256:") if isinstance(value, str) else None


def _range(start, end):
    return {"start_byte": start, "end_byte": end}


def _boundary(source, offset):
    return 0 <= offset <= len(source) and (offset == len(source) or source[offset] & 0xc0 != 0x80)


def _positive(value):
    return type(value) is int and value > 0


def _cell(address):
    if not isinstance(address, str) or (match := _CELL.fullmatch(address)) is None:
        return None
    letters, row = match.groups()
    column = 0
    for letter in letters:
        column = column * 26 + ord(letter) - ord("A") + 1
    row = int(row)
    return (column, row) if column <= 16384 and row <= 1048576 else None


def _page_box(box):
    # Older converter maps do not record page dimensions. A page number remains usable.
    names = ("left", "top", "right", "bottom", "page_width", "page_height")
    if (not isinstance(box, dict) or box.get("origin") != "top_left" or box.get("unit") != "pt"
            or not all(type(box.get(key)) is int or type(box.get(key)) is float and isfinite(box[key])
                       for key in names)):
        return None
    left, top, right, bottom, width, height = (box[key] for key in names)
    if 0 <= left < right <= width and 0 <= top < bottom <= height:
        return {"origin": "top_left", "unit": "pt", **{key: box[key] for key in names}}
    return None


def _address(location, duration_ms):
    page = location.get("page")
    if _positive(page):
        result = {"kind": "page", "number": page}
        if box := _page_box(location.get("bbox")):
            result["bbox"] = box
        return result
    slide = location.get("slide")
    if _positive(slide):
        return {"kind": "slide", "number": slide}
    sheet, name = location.get("sheet"), location.get("sheet_name")
    if _positive(sheet) and isinstance(name, str) and name.strip():
        result = {"kind": "sheet", "number": sheet, "name": name}
        first = location.get("address")
        last = location.get("end_address", first)
        start, end = _cell(first), _cell(last)
        if start and end and start[0] <= end[0] and start[1] <= end[1]:
            result.update(from_cell=first, to_cell=last)
        return result
    start, end = location.get("start_ms"), location.get("end_ms")
    if _positive(duration_ms) and type(start) is int and type(end) is int and 0 <= start < end <= duration_ms:
        return {"kind": "time", "start_ms": start, "end_ms": end}
    return None


def _source_items(item_map, source):
    items = item_map.get("items")
    if not isinstance(items, list):
        raise ValueError("invalid converter item map")
    previous_end = 0
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("invalid converter item")
        start, end = item.get("start_byte"), item.get("end_byte")
        if (type(start) is not int or type(end) is not int or not previous_end <= start < end
                or not _boundary(source, start) or not _boundary(source, end)):
            raise ValueError("invalid converter item range")
        location = item.get("location", {})
        if not isinstance(location, dict):
            raise ValueError("invalid converter item location")
        previous_end = end
        yield start, end, location


def _headings(source):
    """Yield the actual heading paths and Markdown byte offsets in reading order."""
    offsets = [0, *(line.end() for line in re.finditer(rb"\r\n|\r|\n", source))]
    stack = []
    tokens = MarkdownIt("commonmark").parse(source.decode("utf-8"))
    for token, inline in zip(tokens, tokens[1:]):
        if token.type != "heading_open" or token.map is None or inline.type != "inline":
            continue
        level = int(token.tag[1:])
        while stack and stack[-1][0] >= level:
            stack.pop()
        title = inline.content.strip()
        if title:
            stack.append((level, title))
            yield offsets[token.map[0]], [label for _, label in stack]




def _verify_publication(markdown, content_id, read_note):
    original = _bare(content_id)
    if not original or not _HASH.fullmatch(original):
        raise ValueError("invalid original content ID")
    checked = read_note(markdown)
    header, source = checked["header"], checked["source"]
    if (_bare(header.get("sha256")) != original
            or _bare(header.get("source_sha256")) != sha256(source).hexdigest()):
        raise ValueError("published note does not match the original content ID")
    return original, checked


def _bind_items(markdown, original, checked, item_map, verified_titles, duration_ms):
    header, source = checked["header"], checked["source"]
    source_digest = _bare(header["source_sha256"])
    if (_bare(item_map.get("source_sha256")) != original
            or _bare(item_map.get("markdown_sha256")) != source_digest):
        raise ValueError("converter item map does not match the accepted note")

    items = list(_source_items(item_map, source))
    headings = iter(_headings(source))
    heading = next(headings, None)
    current_path = []
    entries = []
    index = 0
    for fragment in checked["fragments"]:
        anchor = fragment["id"]
        start, end = fragment["source_start_byte"], fragment["source_end_byte"]
        entry = {"anchor": anchor, "source_range": _range(start, end)}
        if verified_titles is not None:
            title = verified_titles.get(anchor)
            if isinstance(title, str) and title.strip():
                entry["title"] = title
        payload = source[start:end]
        first = end - len(payload.lstrip())
        while heading is not None and heading[0] <= first and heading[0] < end:
            current_path = heading[1]
            heading = next(headings, None)
        if current_path:
            entry["heading_path"] = current_path

        while index < len(items) and items[index][1] <= start:
            index += 1
        locations, seen = [], set()
        for item in range(index, len(items)):
            left, right, location = items[item]
            if left >= end:
                break
            regions = location.get("regions", ())
            if not isinstance(regions, list):
                regions = []
            for region in (location, *(value for value in regions if isinstance(value, dict))):
                address = _address(region, duration_ms)
                if address is not None:
                    address["source_range"] = _range(max(start, left), min(end, right))
                    key = json.dumps(address, sort_keys=True)
                    if key not in seen:
                        locations.append(address)
                        seen.add(key)
        if locations:
            entry["locations"] = locations
        if len(entry) > 2:
            entries.append(entry)
    if not entries:
        return None

    note_digest = sha256(markdown).hexdigest()
    payload = json.dumps({"content_id": "sha256:" + original, "note_content_id": "sha256:" + note_digest,
                          "source_sha256": "sha256:" + source_digest, "fragments": entries},
                         ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return FragmentMetadata(original, note_digest, "sha256:" + sha256(payload.encode("utf-8")).hexdigest(), payload)


def prepare_accepted_harness_description(
    markdown: bytes, content_id: str, *, read_note: Callable[[bytes], dict], item_map: Mapping | None = None,
    verified_titles: Mapping[str, str] | None = None, duration_ms: int | None = None,
) -> tuple[dict, FragmentMetadata | None]:
    """Prepare a trusted, already accepted description and any available metadata for commit."""
    original, checked = _verify_publication(markdown, content_id, read_note)
    note = {"sha256": sha256(markdown).hexdigest(), "markdown": markdown.decode("utf-8"), "header": checked["header"]}
    metadata = None
    if item_map is not None:
        try:
            metadata = _bind_items(markdown, original, checked, item_map, verified_titles, duration_ms)
        except ValueError:
            # A stale or invalid optional map cannot withhold a verified note.
            pass
    return note, metadata
