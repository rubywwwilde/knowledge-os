"""Cutting a note into units and cards (SPEC-063, "Cutting a note into units"). No model call, no network.

A unit is an exact byte range of the note (`note_start`, `note_end`) of at most 2,000 characters. The cutting is deterministic:
the same note bytes give the same units and the same unit IDs. A note whose reader refuses it, or that has no reader, is cut
by its headings.
"""

from __future__ import annotations

import re
import string
from bisect import bisect_right
from dataclasses import dataclass, field

import yaml

from kos_search import readers
from kos_search.textproc import normalize_term

LIMIT = 2000
WINDOW_MS = 60_000
PUNCTUATION = set(string.punctuation + "·")

ANCHOR = re.compile(r'<a id="[^"]*"></a>')
MARKER = re.compile(r"<!--/?mdfy.*?-->")
BACKSLASH = re.compile(r"\\([!-/:-@\[-`{-~])")
ENTITY = re.compile(r"&#([0-9]+);")
SLIDE_HEAD = re.compile(r'^## Slide ([0-9]+)\b')
SHEET_HEAD = re.compile(r'^## Sheet ([0-9]+)(?: \([a-z ]+(?:, [a-z ]+)*\))?(?: · (.*?))?(?: <a id="[^"]*"></a>)?\s*$')
ANCHOR_ID = re.compile(r'<a id="([^"]*)"></a>')
TABLE_HEAD = re.compile(r"^\|\s*#\s*\|")
TABLE_RULE = re.compile(r"^\|[\s:|-]+\|?\s*$")
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
FENCE = re.compile(r"^(```|~~~)")
FACT_FIELDS = ("title", "force", "target", "value", "amount", "date", "author", "period", "party", "role")
CARD_TYPES = {"b": "brief", "t": "contents", "k": "fact", "o": "outcome", "p": "contents"}   # `p`: a long text's part (SPEC-076)


class Refused(Exception):
    """A note a reader of ours will not cut; `reason` is a stable lowercase code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Unit:
    unit_id: str
    family: str
    note_start: int
    note_end: int
    anchor: str | None = None
    source_start: int | None = None
    source_end: int | None = None
    decoding: str = "none"
    page_first: int | None = None
    page_last: int | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    segment_first: int | None = None
    segment_last: int | None = None
    slide: int | None = None
    sheet: int | None = None
    sheet_name: str | None = None
    columns: str | None = None
    row_first: int | None = None
    row_last: int | None = None
    context: str = ""
    text: str = ""
    lead_in: str = ""         # repeated header lines of a later row block: indexed, never a byte range
    ordinal: int = 0


@dataclass
class Card:
    card_id: str
    type: str
    text: str
    unit_id: str | None


@dataclass
class Meta:
    kind: str | None = None
    doc_type: str | None = None
    topic: str | None = None
    summary: str | None = None
    tags: list[str] = field(default_factory=list)
    terms: list[tuple[str, str]] = field(default_factory=list)   # (field, normalized value)


@dataclass
class Cut:
    reader: str
    refusal: str | None
    meta: Meta
    units: list[Unit]
    cards: list[Card]
    attempted: str = ""   # the reader tried first; differs from `reader` when it refused the note


# -- lines and pieces ---------------------------------------------------------------------------------------------


@dataclass
class Line:
    s: int   # first byte
    e: int   # byte after the last, the line feed excluded
    t: str


def scan(raw: bytes, a: int, b: int) -> list[Line]:
    """The lines of `raw[a:b]`; a trailing line feed ends the last line without opening another."""
    lines: list[Line] = []
    position = a
    while position < b:
        end = raw.find(b"\n", position, b)
        if end < 0:
            end = b
        lines.append(Line(position, end, raw[position:end].decode("utf-8", errors="replace")))
        position = end + 1
    return lines


def visible(text: str) -> str:
    return ANCHOR.sub("", MARKER.sub("", text)).strip()


def clean(raw: bytes, decoding: str) -> str:
    """The unit's text: the decoded slice with the pipeline's own markup removed (SPEC-063, "Text, coverage and identifiers")."""
    text = ANCHOR.sub("", MARKER.sub("", raw.decode("utf-8", errors="replace")))
    if decoding == "backslash":
        text = BACKSLASH.sub(r"\1", text)
    elif decoding == "entities":
        text = decode_entities(text)
    return text.strip()


def decode_entities(text: str) -> str:
    def one(match: re.Match) -> str:
        char = chr(int(match[1]))
        return char if char in PUNCTUATION and match[1] == str(ord(char)) else match[0]

    return ENTITY.sub(one, text)


def decoding_for(kind: str | None) -> str:
    if kind in ("text", "pdf"):
        return "none"
    if kind == "media":
        return "entities"
    return "backslash"


def pack(lines: list[Line], limit: int = LIMIT) -> list[tuple[int, int]]:
    """Pieces of at most `limit` characters over a run of contiguous lines, as byte ranges. The cut falls on blank lines first,
    then on line ends, and finally on a character boundary. A line holding only the pipeline's markup counts as a blank line."""
    if not lines:
        return []
    chars = [len(line.t) for line in lines]
    start_char = []
    total = 0
    for length in chars:
        start_char.append(total)
        total += length + 1
    atoms: list[tuple[int, int, int, int]] = []   # (byte start, byte end, char start, char end)

    def line_atoms(i: int, j: int) -> None:
        for k in range(i, j + 1):
            if chars[k] <= limit:
                atoms.append((lines[k].s, lines[k].e, start_char[k], start_char[k] + chars[k]))
                continue
            text = lines[k].t
            offset = lines[k].s
            for a in range(0, len(text), limit):
                b = min(len(text), a + limit)
                width = len(text[a:b].encode())
                atoms.append((offset, offset + width, start_char[k] + a, start_char[k] + b))
                offset += width

    i = 0
    n = len(lines)
    while i < n:
        if not visible(lines[i].t):
            i += 1
            continue
        j = i
        while j + 1 < n and visible(lines[j + 1].t):
            j += 1
        if start_char[j] + chars[j] - start_char[i] <= limit:
            atoms.append((lines[i].s, lines[j].e, start_char[i], start_char[j] + chars[j]))
        else:
            line_atoms(i, j)
        i = j + 1
    pieces: list[tuple[int, int]] = []
    current: list[int] | None = None   # [byte start, byte end, char start, char end]
    for atom in atoms:
        if current is not None and atom[3] - current[2] <= limit:
            current[1], current[3] = atom[1], atom[3]
            continue
        if current is not None:
            pieces.append((current[0], current[1]))
        current = [atom[0], atom[1], atom[2], atom[3]]
    if current is not None:
        pieces.append((current[0], current[1]))
    return pieces


def ids_for(base: str, count: int) -> list[str]:
    """One piece keeps the bare ID; several are numbered `.1`, `.2`, …"""
    return [base] if count == 1 else [f"{base}.{k}" for k in range(1, count + 1)]


# -- the header ---------------------------------------------------------------------------------------------------


def parse_header(raw: bytes) -> tuple[dict | None, int]:
    """The YAML header and the byte where the body starts; (None, 0) when the note has no readable header."""
    if not raw.startswith(b"---\n"):
        return None, 0
    end = raw.find(b"\n---\n\n", 3)
    if end < 0:
        return None, 0
    try:
        header = yaml.safe_load(raw[4:end].decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError):
        return None, 0
    if not isinstance(header, dict):
        return None, 0
    return header, end + 6


def meta_of(header: dict | None) -> Meta:
    meta = Meta()
    if not header:
        return meta
    for key in ("kind", "doc_type", "topic", "summary"):
        value = header.get(key)
        if isinstance(value, str) and value.strip():
            setattr(meta, key, " ".join(value.split()))
    tags = header.get("tags")
    if isinstance(tags, list):
        meta.tags = [str(tag) for tag in tags if isinstance(tag, (str, int, float)) and str(tag).strip()]
    for name in ("people", "organizations", "places", "tags"):
        values = header.get(name)
        if isinstance(values, list):
            seen = set()
            for value in values:
                if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                    normal = normalize_term(str(value))
                    if normal and normal not in seen:
                        seen.add(normal)
                        meta.terms.append((name, normal))
    return meta


def joined(*parts: str | None) -> str:
    kept: list[str] = []
    for part in parts:
        if part and (not kept or kept[-1] != part):
            kept.append(part)
    return " · ".join(kept)


def field_text(fields: dict) -> str:
    values = []
    for value in fields.values():
        if isinstance(value, list):
            values.append(", ".join(str(item) for item in value))
        elif value is not None:
            values.append(str(value))
    return " · ".join(value for value in values if value)


# -- the entry ----------------------------------------------------------------------------------------------------


COMPACT_VERSIONS = (3, 4, 6)   # the versions the compact reader knows
EARLIER_VERSIONS = (1, 2)   # earlier notes that carry the marker without the compact wire (PDF, office): their own path, as before


def cut_note(raw: bytes) -> Cut:
    """Cut a note. Never raises for a note a reader refuses: such a note is cut by its headings and the refusal is named."""
    header, body_start = parse_header(raw)
    meta = meta_of(header)
    refusal: str | None = None
    reader = "fallback"
    try:
        if header is None:
            refusal = "invalid_header"
        elif meta.kind == "media" and "speech_timeline_version" in header:
            reader = "speech"
            cut = cut_speech(raw, header, body_start, meta)
            return Cut("speech", None, meta, *cut)
        elif meta.kind == "pdf":
            reader = "pdf"
            if header.get("fact_version") not in (1, 2):
                raise Refused("no_facts")
            cut = cut_pdf(raw, header, body_start, meta)
            return Cut("pdf", None, meta, *cut)
        elif "section_map_version" in header and header["section_map_version"] not in COMPACT_VERSIONS + EARLIER_VERSIONS:
            reader = "compact"   # a compact note of a version no reader knows (DEC-075: 5 is skipped): headings, the refusal named
            raise Refused("unknown_section_map_version")
        elif header.get("section_map_version") in COMPACT_VERSIONS:
            reader = "compact"
            cut = cut_compact(raw, header, body_start, meta)
            return Cut("compact", None, meta, *cut)
        elif meta.kind in ("pptx", "xlsx", "csv"):
            cut = cut_office(raw, body_start, meta)
            return Cut("office", None, meta, *cut)
    except Refused as error:
        refusal = error.reason
    except Exception as error:   # a reader's own refusal or an unforeseen shape: the note is still cut by its headings
        refusal = re.sub(r"[^a-z0-9_]", "_", str(getattr(error, "reason", None) or type(error).__name__).lower())[:40]
    units, cards = cut_headings(raw, body_start, meta)
    return Cut("fallback", refusal, meta, units, cards, attempted=reader)


def note_card_text(meta: Meta) -> str:
    return " · ".join(part for part in (meta.topic, meta.summary, ", ".join(meta.tags) if meta.tags else None) if part)


def bare_value(card: Card) -> bool:
    """A fact or credit card of at most 3 words (a word holds a letter or a digit): a name, a date, a quarter (DEC-065)."""
    if card.type not in ("fact", "credit"):
        return False
    return sum(1 for word in card.text.split() if any(ch.isalnum() for ch in word)) <= 3


def finish(units: list[Unit], cards: list[Card], meta: Meta) -> tuple[list[Unit], list[Card]]:
    """Unit IDs unique in the note, ordinals in byte order, the note card."""
    units.sort(key=lambda unit: (unit.note_start, unit.note_end))
    seen: dict[str, int] = {}
    for ordinal, unit in enumerate(units, 1):
        base = unit.unit_id
        seen[base] = seen.get(base, 0) + 1
        if seen[base] > 1:
            unit.unit_id = f"{base}.{seen[base]}"
        unit.ordinal = ordinal
    text = note_card_text(meta)
    cards = [card for card in cards if card.unit_id is not None and not bare_value(card)]   # a card that cites no unit, or only a value, is never indexed
    if text:
        cards.append(Card("note", "note", text, None))
    return units, cards


# -- fallback: heading sections ------------------------------------------------------------------------------------


def cut_headings(raw: bytes, body_start: int, meta: Meta) -> tuple[list[Unit], list[Card]]:
    lines = scan(raw, body_start, len(raw))
    decoding = decoding_for(meta.kind)
    units: list[Unit] = []
    stack: list[tuple[int, str]] = []
    sections: list[tuple[int, int, list[str] | None]] = []   # first line, last line + 1, heading path (None: before the first heading)
    in_fence = False
    start = 0
    path: list[str] | None = None
    for index, line in enumerate(lines):
        if FENCE.match(line.t):
            in_fence = not in_fence
            continue
        match = None if in_fence else HEADING.match(line.t)
        if not match:
            continue
        if index > start or path is not None:
            sections.append((start, index, path))
        level, title = len(match[1]), clean(match[2].encode(), decoding)
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        path = [item[1] for item in stack]
        start = index
    sections.append((start, len(lines), path))
    heading_no = 0
    lead_no = 0
    for first, stop, path in sections:
        pieces = pack(lines[first:stop])
        if not pieces:
            continue
        if path is None:
            lead_no += 1
            base, family, context = f"lead{lead_no}", "lead", joined(meta.topic)
        else:
            heading_no += 1
            base, family, context = f"h{heading_no}", "heading", joined(meta.topic, *path)
        for unit_id, (a, b) in zip(ids_for(base, len(pieces)), pieces):
            text = clean(raw[a:b], decoding)
            if text:
                units.append(Unit(unit_id, family, a, b, decoding=decoding, context=context, text=text))
    return finish(units, [], meta)


# -- office: tables, slides, sheets ---------------------------------------------------------------------------------


@dataclass
class Scope:
    kind: str            # slide | sheet
    number: int
    name: str | None
    anchor: str | None


def scope_of(text: str) -> Scope | None:
    match = SLIDE_HEAD.match(text)
    if match:
        found = ANCHOR_ID.search(text)
        return Scope("slide", int(match[1]), None, found[1] if found else None)
    match = SHEET_HEAD.match(text)
    if match:
        found = ANCHOR_ID.search(text)
        name = BACKSLASH.sub(r"\1", match[2]).strip() if match[2] else None
        return Scope("sheet", int(match[1]), name or None, found[1] if found else None)
    return None


def table_head(lines: list[Line], i: int) -> bool:
    return (i + 1 < len(lines) and TABLE_HEAD.match(lines[i].t) is not None and TABLE_RULE.match(lines[i + 1].t) is not None)


def header_columns(text: str) -> str | None:
    cells = [cell.strip() for cell in text.strip().strip("|").split("|")]
    letters = [cell for cell in cells[1:] if cell]
    return f"{letters[0]}-{letters[-1]}" if letters else None


def row_number(text: str) -> int | None:
    cell = text.strip().lstrip("|").split("|", 1)[0].strip()
    return int(cell) if cell.isdigit() else None


def office_units(raw: bytes, lines: list[Line], base: str, decoding: str, scope: Scope | None = None) -> list[Unit]:
    """The office rules over a run of lines: a table whose header begins with `#` is cut into row blocks; every other piece
    between tables, slides and sheets is cut into lead units."""
    units: list[Unit] = []
    counters: dict[str, int] = {}
    n = len(lines)
    sizes = [len(line.t) for line in lines]

    def prefix() -> str:
        return ".".join(part for part in (base, f"{scope.kind}{scope.number}" if scope else "") if part)

    def fill(unit: Unit) -> Unit:
        unit.decoding = decoding
        if scope:
            unit.anchor = scope.anchor
            if scope.kind == "slide":
                unit.slide = scope.number
            else:
                unit.sheet, unit.sheet_name = scope.number, scope.name
        return unit

    def flush(first: int, stop: int) -> None:
        for a, b in pack(lines[first:stop]):
            key = prefix()
            counters[key] = counters.get(key, 0) + 1
            name = f"{key}.lead{counters[key]}" if key else f"lead{counters[key]}"
            text = clean(raw[a:b], decoding)
            if text:
                units.append(fill(Unit(name, "lead", a, b, text=text)))

    run = 0
    i = 0
    while i < n:
        found = scope_of(lines[i].t)
        if found:
            flush(run, i)
            scope, run = found, i
        if table_head(lines, i):
            flush(run, i)
            j = i + 2
            while j < n and lines[j].t.startswith("|"):
                j += 1
            table_units(raw, lines, i, j, prefix(), decoding, fill, units, sizes)
            run = i = j
            continue
        i += 1
    flush(run, n)
    return units


def table_units(raw, lines, head, stop, key, decoding, fill, units, chars) -> None:
    """Row blocks of one table: lines[head] and lines[head + 1] are the header and its rule, lines[head + 2:stop] the rows."""
    columns = header_columns(lines[head].t)
    rows = list(range(head + 2, stop))

    def span(i: int, j: int) -> int:
        return sum(chars[i:j + 1]) + (j - i)

    def make(a: int, b: int, first: int | None, last: int | None, lead_in: str) -> None:
        name = ".".join(part for part in (key, f"c{columns}" if columns else "",
                                           f"r{first}-{last}" if first is not None else "") if part)
        text = clean(raw[a:b], decoding)
        if text:
            unit = Unit(name, "rows", a, b, text=text, columns=columns, row_first=first, row_last=last, lead_in=lead_in)
            units.append(fill(unit))

    position = 0
    first_block = True
    first_row_text = lines[rows[0]].t if rows else ""
    lead_in = "\n".join([lines[head].t, lines[head + 1].t, first_row_text])
    while position < len(rows) or first_block:
        start_line = head if first_block else rows[position]
        end_line = None
        count = 0
        while position + count < len(rows):
            candidate = rows[position + count]
            if span(start_line, candidate) > LIMIT:
                break
            end_line = candidate
            count += 1
        if first_block and count == 0:   # the header and its rule alone: the first row does not fit beside them
            make(lines[head].s, lines[head + 1].e, None, None, "")
            first_block = False
            continue
        if count == 0:   # one row longer than a unit: its characters are cut at a boundary
            line = lines[rows[position]]
            number = row_number(line.t)
            for a, b in pack([line]):
                make(a, b, number, number, lead_in)
            position += 1
            continue
        last_row = rows[position + count - 1]
        first_no = row_number(lines[rows[position]].t)
        last_no = row_number(lines[last_row].t)
        make(lines[start_line].s, lines[last_row].e, first_no, last_no, "" if first_block else lead_in)
        position += count
        first_block = False


def cut_office(raw: bytes, body_start: int, meta: Meta) -> tuple[list[Unit], list[Card]]:
    """A base PPTX, XLSX or CSV note (no reader of the pipeline's: its layout is the converters')."""
    lines = scan(raw, body_start, len(raw))
    decoding = decoding_for(meta.kind)
    if meta.kind == "pptx":
        units = slide_units(raw, lines, decoding)
    elif meta.kind == "xlsx":
        units = office_units(raw, lines, "", decoding)
    else:
        units = office_units(raw, lines, "csv", decoding)
    for unit in units:
        unit.context = joined(meta.topic, unit.sheet_name)
    return finish(units, [], meta)


def slide_units(raw: bytes, lines: list[Line], decoding: str) -> list[Unit]:
    units: list[Unit] = []
    marks = [(i, scope_of(line.t)) for i, line in enumerate(lines)]
    marks = [(i, found) for i, found in marks if found and found.kind == "slide"]
    edges = [0] + [i for i, _ in marks] + [len(lines)]
    if not marks:
        edges = [0, len(lines)]
    lead_no = 0
    for index in range(len(edges) - 1):
        first, stop = edges[index], edges[index + 1]
        pieces = pack(lines[first:stop])
        if not pieces:
            continue
        found = marks[index - 1][1] if marks and index > 0 else None
        if found is None:
            base = None
            lead_no += 1
        for k, (a, b) in enumerate(pieces):
            text = clean(raw[a:b], decoding)
            if not text:
                continue
            if found is None:
                name = f"lead{lead_no}" if len(pieces) == 1 else f"lead{lead_no}.{k + 1}"
                units.append(Unit(name, "lead", a, b, decoding=decoding, text=text))
            else:
                name = f"slide{found.number}" if len(pieces) == 1 else f"slide{found.number}.{k + 1}"
                units.append(Unit(name, "slide", a, b, anchor=found.anchor, slide=found.number, decoding=decoding, text=text))
    return units


# -- compact notes ------------------------------------------------------------------------------------------------


def unit_at(units: list[Unit], starts: list[int], position: int) -> Unit | None:
    """The unit holding a source byte; a byte in a gap goes to the unit after it."""
    if not units:
        return None
    index = bisect_right(starts, position) - 1
    if index < 0:
        return units[0]
    if units[index].source_end is not None and position >= units[index].source_end and index + 1 < len(units):
        return units[index + 1]
    return units[index]


def cut_compact(raw: bytes, header: dict, body_start: int, meta: Meta) -> tuple[list[Unit], list[Card]]:
    note = readers.load("compact").read_note(raw)
    lines = scan(raw, body_start, len(raw))
    first = re.fullmatch(r"<!--(mdfy-v3-(?:0|[1-9][0-9]*)-)guide-->", lines[0].t) if lines else None
    if not first:
        raise Refused("guide_framing")
    prefix = first[1]
    by_text: dict[str, int] = {}
    for index, line in enumerate(lines):
        by_text.setdefault(line.t, index)
    decoding = decoding_for(meta.kind)
    topics = [entry for entry in note["guide"] if entry["id"][0] == "t"]
    part_titles = {entry["id"]: entry["fields"]["title"] for entry in note["guide"] if entry["id"][0] == "p"}
    units: list[Unit] = []
    for fragment in note["fragments"]:
        n = fragment["id"]
        opening = by_text.get(f'<!--{prefix}open-f{n}--><a id="{prefix}f{n}"></a>')
        closing = by_text.get(f"<!--{prefix}close-f{n}-->")
        if opening is None or closing is None or closing < opening + 3:
            raise Refused("fragment_markers")
        content_start = lines[opening + 1].s
        content_end = lines[closing - 2].e
        if raw[content_start:content_end] != fragment["source"]:
            raise Refused("fragment_bytes")
        region = lines[opening + 1:closing - 1]
        holder = next((entry for entry in topics if n in entry["links"]), None)
        title = holder["fields"].get("title") if holder else None
        part_title = part_titles.get(holder.get("part")) if holder else None
        base = f"f{n}"
        found = []
        marks = [i for i, line in enumerate(region) if scope_of(line.t)]
        edges = sorted(set([0, *marks, len(region)]))
        for first, stop in zip(edges, edges[1:]):
            part = region[first:stop]
            scope = scope_of(part[0].t)
            has_table = any(table_head(part, i) for i in range(len(part)))
            if has_table or (scope and scope.kind == "sheet"):
                pieces = office_units(raw, part, base, decoding)
                for unit in pieces:
                    unit.anchor = unit.anchor or fragment["anchor"]
                found.extend(pieces)
                continue
            name = f"{base}.slide{scope.number}" if scope else base
            for unit_id, (a, b) in zip(ids_for(name, len(pack(part))), pack(part)):
                text = clean(raw[a:b], decoding)
                if not text:
                    continue
                unit = Unit(unit_id, "slide" if scope else "fragment", a, b, anchor=(scope.anchor if scope else None) or fragment["anchor"],
                            decoding=decoding, text=text, slide=scope.number if scope else None)
                found.append(unit)
        for unit in found:
            unit.source_start = fragment["start"] + (unit.note_start - content_start)
            unit.source_end = fragment["start"] + (unit.note_end - content_start)
            unit.context = joined(meta.topic, part_title, title, unit.sheet_name)
            units.append(unit)
    cards: list[Card] = []
    spans = note["spans"]
    units_sorted = sorted(units, key=lambda unit: unit.source_start)
    starts = [unit.source_start for unit in units_sorted]
    fragments = {fragment["id"]: fragment for fragment in note["fragments"]}

    def target(span_id: int) -> str | None:
        span = spans[span_id]
        found = unit_at(units_sorted, starts, fragments[span["fragment"]]["start"] + span["start"])
        return found.unit_id if found else None

    for entry in note["guide"]:
        kind = CARD_TYPES.get(entry["id"][0])
        first_span = next((ids[0] if ids and not isinstance(ids[0], list) else (ids[0][0] if ids and ids[0] else None)
                           for ids in entry["evidence"].values() if ids), None)
        text = field_text(entry["fields"])
        if kind and text and first_span is not None:
            cards.append(Card(entry["id"], kind, text, target(first_span)))
    seen: dict[str, int] = {}
    for credit in note["credits"]:
        role = credit["role"]
        seen[role] = seen.get(role, 0) + 1
        name = f"credit-{role}" if seen[role] == 1 else f"credit-{role}-{seen[role]}"
        cards.append(Card(name, "credit", credit["value"], target(credit["evidence"][0])))
    return finish(units, cards, meta)


# -- PDF section maps ---------------------------------------------------------------------------------------------


def cut_pdf(raw: bytes, header: dict, body_start: int, meta: Meta) -> tuple[list[Unit], list[Card]]:
    note = readers.load("pdf").read_note(raw)
    toc = header["section_toc"]
    marked = raw[body_start:]
    prefix = re.match(rb"<!--mdfy:toc:(mdfy-smap-(?:0|[1-9][0-9]*)-)-->\n", marked)[1].decode()
    end_marker = f"<!--/mdfy:toc:{prefix}-->\n\n".encode()
    cursor = marked.index(end_marker) + len(end_marker)
    units: list[Unit] = []
    first_unit: dict[str, str] = {}
    for number, (identifier, entry) in enumerate(toc.items(), 1):
        opening = f'\n\n<a id="{identifier}"></a><!--mdfy:section:{identifier}-->\n\n'.encode()
        closing = f"\n\n<!--/mdfy:section:{identifier}-->\n\n".encode()
        cursor += len(opening)
        stop = marked.index(closing, cursor)
        a, b = body_start + cursor, body_start + stop
        cursor = stop + len(closing)
        lines = scan(raw, a, b)
        pieces = pack(lines)
        for unit_id, (pa, pb) in zip(ids_for(f"s{number}", len(pieces)), pieces):
            text = clean(raw[pa:pb], "none")
            if not text:
                continue
            units.append(Unit(unit_id, "section", pa, pb, anchor=entry["anchor"].lstrip("#"),
                              source_start=entry["start_byte"] + (pa - a), source_end=entry["start_byte"] + (pb - a),
                              page_first=entry["first_page"], page_last=entry["last_page"],
                              context=joined(meta.topic, entry["title"]), text=text))
            first_unit.setdefault(identifier, unit_id)
    units_sorted = sorted(units, key=lambda unit: unit.source_start)
    starts = [unit.source_start for unit in units_sorted]

    def at(position: int) -> str | None:
        found = unit_at(units_sorted, starts, position)
        return found.unit_id if found else None

    cards: list[Card] = []
    for number, (identifier, entry) in enumerate(toc.items(), 1):
        text = " · ".join(part for part in (entry["title"], entry["summary"], ", ".join(entry["keywords"])) if part)
        cards.append(Card(f"section-{number}", "section", text, first_unit.get(identifier)))
        for fact in entry.get("facts", ()):
            values = [fact["statement"]] if fact.get("statement") else []
            values += [fact[name]["value"] for name in FACT_FIELDS if name in fact]
            if values:
                cards.append(Card(fact["id"], "fact", " · ".join(values), at(fact["evidence"][0]["start_byte"])))
    if header.get("fact_version") == 2:
        # Fact version 2 (SPEC-073): the facts are top-level records. A credit-sourced identity record is already a
        # `credit` card from `document_credits`, so it makes no card here.
        for fact in header.get("facts") or ():
            if fact.get("source") == "credit":
                continue
            values = [fact["statement"]] if fact.get("statement") else []
            values += [fact[name]["value"] for name in FACT_FIELDS if name in fact]
            evidence = fact.get("evidence") or ()
            if not values or not evidence:
                continue
            cards.append(Card(fact["id"], "fact", " · ".join(values), at(evidence[0]["start_byte"])))
    credits = header.get("document_credits") or {}
    for role, items in (("title", [credits.get("title")]), ("author", credits.get("authors") or []),
                        ("date", [credits.get("date")])):
        for count, item in enumerate(filter(None, items), 1):
            name = f"credit-{role}" if count == 1 else f"credit-{role}-{count}"
            evidence = item.get("evidence") or {}
            where = at(evidence["start_byte"]) if "start_byte" in evidence else None
            cards.append(Card(name, "credit", item["value"], where))
    return finish(units, cards, meta)


# -- speech notes -------------------------------------------------------------------------------------------------


def entity_encode(text: str) -> str:
    return "".join(f"&#{ord(c)};" if c in PUNCTUATION else c for c in text)


def cut_speech(raw: bytes, header: dict, body_start: int, meta: Meta) -> tuple[list[Unit], list[Card]]:
    note = readers.load("speech").read_speech_note(raw)
    texts: list[str] = note["segments"]
    timeline = note["timeline"]
    count = len(texts)
    lines = scan(raw, body_start, len(raw))
    at = next((i for i, line in enumerate(lines) if line.t == "## Transcript"), None)
    if at is None:
        raise Refused("transcript_heading")
    rows: list[tuple[int, int]] = []
    for k in range(1, count + 1):
        line = lines[at + 1 + k]
        mark = f"](#speech-s{k}) "
        found = line.t.find(mark)
        if found < 0:
            raise Refused("row_label")
        a = line.s + len(line.t[:found + len(mark)].encode())
        if decode_entities(raw[a:line.e].decode()) != texts[k - 1]:
            raise Refused("row_text")
        rows.append((a, line.e))
    topics = [row for row in note["rows"] if row["id"][0] == "t"]
    units: list[Unit] = []
    i = 1
    while i <= count:
        j = i
        size = len(texts[i - 1])
        while j + 1 <= count:
            span = timeline[j + 1][1] - timeline[i][0]
            if span > WINDOW_MS or size + 1 + len(texts[j]) > LIMIT:
                break
            size += 1 + len(texts[j])
            j += 1
        titles = [row["visible"].get("title") for row in topics if set(row["reached"]) & set(range(i, j + 1))]
        context = joined(meta.topic, *titles[:3])
        common = dict(family="speech", anchor=f"speech-s{i}", decoding="entities", start_ms=timeline[i][0],
                      end_ms=timeline[j][1], segment_first=i, segment_last=j, context=context)
        if i == j and len(texts[i - 1]) > LIMIT:
            text = texts[i - 1]
            pieces = [(a, min(len(text), a + LIMIT)) for a in range(0, len(text), LIMIT)]
            note_at, source_at = rows[i - 1][0], timeline[i][2]
            for unit_id, (a, b) in zip(ids_for(f"w{i}-{j}", len(pieces)), pieces):
                wide, narrow = len(entity_encode(text[a:b]).encode()), len(text[a:b].encode())
                units.append(Unit(unit_id, note_start=note_at, note_end=note_at + wide, source_start=source_at,
                                  source_end=source_at + narrow, text=text[a:b], **common))
                note_at, source_at = note_at + wide, source_at + narrow
        else:
            units.append(Unit(f"w{i}-{j}", note_start=rows[i - 1][0], note_end=rows[j - 1][1], source_start=timeline[i][2],
                              source_end=timeline[j][3], text=" ".join(texts[i - 1:j]), **common))
        i = j + 1
    units_sorted = sorted(units, key=lambda unit: unit.source_start)
    starts = [unit.source_start for unit in units_sorted]
    spans = note["spans"]
    cards: list[Card] = []
    for row in note["rows"]:
        kind = CARD_TYPES.get(row["id"][0])
        evidence = row["evidence"]
        first_span = next((ids[0] if ids and not isinstance(ids[0], list) else (ids[0][0] if ids and ids[0] else None)
                           for ids in evidence.values() if ids), None)
        text = field_text(row["visible"])
        if kind and text and first_span is not None:
            span = spans[first_span]
            found = unit_at(units_sorted, starts, timeline[span["segment"]][2] + span["start"])
            cards.append(Card(row["id"], kind, text, found.unit_id if found else None))
    return finish(units, cards, meta)
