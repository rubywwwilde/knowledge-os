"""Cutting a note into units and cards (SPEC-063, "Cutting a note into units"). No model call, no network.

A unit is an exact byte range of the note (`note_start`, `note_end`) whose `text` is at most `UNIT_BYTES` (2,000) UTF-8 bytes,
so 8 units fit the answer's budget (`answer.PASSAGES_BYTES`) and each reaches the answer writer whole. The bound is on the text:
a speech unit's range may be longer, as its note writes characters as `&#NN;`. The cutting is deterministic: the same note bytes
give the same units and the same unit IDs. A note whose reader refuses it, or that has no reader, is cut by its headings.
"""

from __future__ import annotations

from hashlib import sha256
import json
import re
import string
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

import yaml
from html import unescape

from kos_search import readers, semantic
from kos_search.semantic import BR, UNIT_BYTES, SourceContentMismatch, cell_text, fit_end, soft_end
from kos_search.textproc import normalize_term

LIMIT = 2000
WINDOW_MS = 60_000
PUNCTUATION = set(string.punctuation + "·")

ANCHOR = re.compile(r'<a id="[^"]*"></a>')
MARKER = re.compile(r"<!--/?mdfy.*?-->")
BACKSLASH = re.compile(r"\\([!-/:-@\[-`{-~])")
ENTITY = re.compile(r"&#([0-9]+);")
SPEECH_BLOCK = re.compile(rb"<!--[ \t]*mdfy-speech-timeline-v[0-9]+.*?-->", re.DOTALL)
SPEECH_ROW = re.compile(r"^\s*-\s+\[[^\]\n]*\]\(#speech-s[0-9]+\)[ \t]*(.*)$")
SPEECH_HEADINGS = {"## Time Contents", "## Transcript"}
SLIDE_HEAD = re.compile(r'^## Slide ([0-9]+)\b')
SHEET_HEAD = re.compile(r'^## Sheet ([0-9]+)(?: \([a-z ]+(?:, [a-z ]+)*\))?(?: · (.*?))?(?: <a id="[^"]*"></a>)?\s*$')
ANCHOR_ID = re.compile(r'<a id="([^"]*)"></a>')
TABLE_HEAD = re.compile(r"^\|\s*#\s*\|")
TABLE_RULE = re.compile(r"^\|[\s:|-]+\|?\s*$")
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
FENCE = re.compile(r"^(```|~~~)")
FENCE_OPEN = re.compile(r"(`{3,}|~{3,})")
TABLE_OPEN = re.compile(r"<table(?:[ \t][^<>]*)?>\Z")
TR_OPEN = re.compile(r"<tr(?:[ \t][^<>]*)?>\Z")
CELL_LINE = re.compile(r'<(th|td)((?: rowspan="[0-9]+")?(?: colspan="[0-9]+")?)>(.*)</\1>\Z', re.DOTALL)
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
    semantic: str | None = None   # versioned source metadata, serialized in the index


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
    metadata_sha256: str | None = None
    metadata_reason: str | None = None
    dropped_units: int = 0   # SPEC-097 S0-6: fragments that yielded no unit, and the cards of those fragments
    moved_cards: int = 0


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


def decode_backslash(text: str) -> str:
    """SPEC-063's `backslash` decoding: a backslash before an ASCII punctuation character is removed."""
    return BACKSLASH.sub(r"\1", text)


def clean(raw: bytes, decoding: str, kind: str | None = None, in_fence=False, head: str = "", tail: str = "",
          cut_start: bool = False, cut_end: bool = False) -> str:
    """The unit's text: the decoded slice with the pipeline's own markup removed (SPEC-063, "Text, coverage and identifiers").
    A converted note's table runs (`kind` present, neither `text` nor `media`, outside fenced code) read as plain cells
    (SPEC-106, Part 2); `in_fence` is the fence state at the slice's start, and the decoding applies to the lines outside table
    runs only."""
    text = ANCHOR.sub("", MARKER.sub("", raw.decode("utf-8", errors="replace")))
    decode = decode_backslash if decoding == "backslash" else decode_entities if decoding == "entities" else None
    return render_text(text, in_fence, tables=has_tables(kind), decode=decode, decode_fenced=True, head=head, tail=tail,
                       cut_start=cut_start, cut_end=cut_end).strip()


# -- fenced code and the table of a converted note (SPEC-106, Part 2) --------------------------------------------------


def has_tables(kind: str | None) -> bool:
    """The note kinds whose HTML tables are cut into plain cells: a header `kind` that is present and neither `text` nor `media`."""
    return isinstance(kind, str) and bool(kind) and kind not in ("text", "media")


def fence_step(state, line: str):
    """The fence state after a line: None outside code; inside, (character, length) of the opening line, or True when the opening
    is not known (it closes on any line of 3 or more backticks or tildes). A line opening with 3 or more backticks or tildes opens
    a fence, closed by a line of at least as many of the same character and nothing else."""
    if state:
        shut = line.rstrip(" \t\r")
        if state is True:
            return None if len(shut) >= 3 and shut[0] in "`~" and set(shut) == {shut[0]} else state
        return None if len(shut) >= state[1] and set(shut) == {state[0]} else state
    found = FENCE_OPEN.match(line)
    return (found[1][0], len(found[1])) if found else None


class Fences:
    """The fence state at any byte of a body, found by one scan from the body's start (never from a fragment's start)."""

    def __init__(self, raw: bytes = b"", start: int = 0) -> None:
        self.start = start
        self.starts: list[int] = []
        self.after: list = []
        state = None
        for line in scan(raw, start, len(raw)):
            state = fence_step(state, line.t)
            self.starts.append(line.s)
            self.after.append(state)

    def at(self, byte: int):
        """The state in effect at a slice starting at `byte`: before its line when it starts the line, after the line when the
        slice starts inside it."""
        index = bisect_right(self.starts, byte) - 1
        if index < 0:
            return None
        if self.starts[index] == byte:
            return self.after[index - 1] if index else None
        return self.after[index]


def fences_of(raw: bytes, start: int, kind: str | None) -> Fences:
    """The fence map of a body, built only for the kinds whose tables are cut (no other note's text depends on it)."""
    return Fences(raw, start) if has_tables(kind) else NO_FENCES


NO_FENCES = Fences()


def _caption(lines: list[str], fenced: list[bool], i: int) -> tuple[int, list[str]] | None:
    """A caption from line `i` (starting `<caption>`) to the first line ending `</caption>`, with no other `<`: its next line
    and its text lines."""
    if not lines[i].startswith("<caption>"):
        return None
    for j in range(i, len(lines)):
        if fenced[j] or "\r" in lines[j]:
            return None
        if lines[j].endswith("</caption>"):
            break
    else:
        return None
    inner = lines[i:j + 1]
    inner[0] = inner[0][len("<caption>"):]
    if len(inner) == 1 and not lines[i].endswith("</caption>"):
        return None
    inner[-1] = inner[-1][:len(inner[-1]) - len("</caption>")]
    return (j + 1, inner) if all("<" not in part for part in inner) else None


def _form(lines: list[str], fenced: list[bool], i: int):
    """The HTML table form of line `i` as (next line, kind, payload), or None."""
    line = lines[i]
    if fenced[i] or "\r" in line or not line.startswith("<"):
        return None
    if TABLE_OPEN.match(line) or line == "</table>":
        return i + 1, "tag", None
    if TR_OPEN.match(line) or line == "</tr>":
        return i + 1, "row", None
    found = CELL_LINE.match(line)
    if found:
        return (i + 1, "cell", found[3]) if "<" not in BR.sub("", found[3]) else None
    caption = _caption(lines, fenced, i)
    return (caption[0], "caption", caption[1]) if caption else None


def _run_lines(forms: list) -> list[str] | None:
    """The plain lines of one table run, or None when its cells and caption give no text."""
    out: list[str] = []
    cells: list[str] = []
    seen = False

    def flush() -> None:
        nonlocal cells
        if cells:
            out.append(" | ".join(cells))
        cells = []

    for _, kind, payload in forms:
        if kind == "cell":
            cells.append(cell_text(payload))
            seen = seen or bool(cells[-1])
        elif kind == "row":
            flush()
        elif kind == "caption":
            flush()
            for part in payload:
                text = cell_text(part)
                if text:
                    out.append(text)
                    seen = True
    flush()
    return out if seen else None


CELL_START = re.compile(r'<t[dh](?: rowspan="[0-9]+")?(?: colspan="[0-9]+")?>')
TAG = re.compile(r"<[^<>]*>")


def edge_text(raw: bytes, a: int, b: int, kind: str | None) -> tuple[str, str]:
    """For a piece `raw[a:b]` of a converted note: the rest of its first line before `a` and of its last line after `b`, empty when
    the piece starts and ends on line ends (only a line longer than a unit is split inside)."""
    if not has_tables(kind):
        return "", ""
    head = raw[raw.rfind(b"\n", 0, a) + 1:a] if a > 0 and raw[a - 1:a] != b"\n" else b""
    stop = raw.find(b"\n", b)
    tail = raw[b:len(raw) if stop < 0 else stop] if b < len(raw) and raw[b:b + 1] != b"\n" else b""
    return head.decode("utf-8", errors="replace"), tail.decode("utf-8", errors="replace")


def _cell_piece(line: str, head: str, tail: str) -> str | None:
    """A piece of a table cell that a unit's edge split (a cell longer than a unit): the piece's text without the cell's tags, cut
    or whole, `<br>` a space, character references decoded. None when the line is not a cell's."""
    whole = head + line + tail
    if not CELL_START.match(whole):
        return None
    first, last = len(head), len(head) + len(line)
    kept, at = [], first
    for tag in TAG.finditer(whole):
        a, b = max(tag.start(), first), min(tag.end(), last)
        if a >= b:
            continue
        kept.append(whole[at:a])
        if BR.fullmatch(tag[0]) and tag.start() >= first and tag.end() <= last:
            kept.append(" ")
        at = b
    kept.append(whole[at:last])
    return cell_text("".join(kept))


def render_text(text: str, in_fence, *, tables: bool, decode=None, decode_fenced: bool = True, head: str = "",
                tail: str = "", cut_start: bool = False, cut_end: bool = False) -> str:
    """`text` with each table run (when `tables`) read as its plain cells and `decode` applied to every other line, fenced code
    included only when `decode_fenced`. Lines are split on LF only; what is not a table run keeps its bytes. `head` and `tail`
    are the rest of the text's first and last line outside it: a piece of a table cell split by a unit's edge loses the cell's
    tags, whole or cut. `cut_start` and `cut_end` say the text was cut from its body at that end: a run of table tags with no cell
    there belongs to a table that the cut split, and is dropped; at the body's own start or end it stays."""
    if decode_fenced and not head and not tail and (not tables or "<" not in text):
        return decode(text) if decode else text
    lines = text.split("\n")
    fenced: list[bool] = []
    state = in_fence or None
    for line in lines:
        before = state
        state = fence_step(state, line)
        fenced.append(bool(before) or bool(state))
    edge: dict[int, str] = {}
    dropped = False
    if tables and (head or tail):
        for index in {0, len(lines) - 1}:
            if not fenced[index]:
                found = _cell_piece(lines[index], head if index == 0 else "", tail if index == len(lines) - 1 else "")
                if found is not None:
                    edge[index] = found
    out: list[str] = []
    i = 0
    while i < len(lines):
        if i in edge:
            out.append(edge[i])
            i += 1
            continue
        form = _form(lines, fenced, i) if tables else None
        if form is None:
            line = lines[i]
            out.append(decode(line) if decode and (decode_fenced or not fenced[i]) else line)
            i += 1
            continue
        forms, j = [], i
        while j < len(lines) and j not in edge and (form := _form(lines, fenced, j)) is not None:
            forms.append(form)
            j = form[0]
        plain = _run_lines(forms)
        at_edge = (cut_start and not any(line.strip() for line in lines[:i])) or (
            cut_end and not any(line.strip() for line in lines[j:]))
        if plain is None and (edge or at_edge) and all(kind in ("tag", "row") for _, kind, _ in forms) and not (
                any(lines[k] == "</table>" for k in range(i, j)) and any(TABLE_OPEN.match(lines[k]) for k in range(i, j))):
            dropped = True          # tags of a table that a unit's edge cut (no whole table, no cell): a piece of one has none left
        elif plain is None:   # no text in it: left as it stands
            for k in range(i, j):
                out.append(decode(lines[k]) if decode and decode_fenced else lines[k])
        else:
            out.extend(plain)
        i = j
    result = "\n".join(out)
    return result if result.strip() or not text.strip() or dropped else text      # no whole table's unit is emptied


def cell_text_lines(text: str) -> str:
    """The first step of a graph quote's unit form: the whole tag lines of a table dropped, each whole cell line (and each whole
    caption line) replaced by its `cell_text`; every other line stays. Lines are split on LF only; no fence is consulted."""
    lines = text.split("\n")
    fenced = [False] * len(lines)
    out: list[str] = []
    i = 0
    while i < len(lines):
        form = _form(lines, fenced, i)
        if form is None:
            out.append(lines[i])
            i += 1
        elif form[1] == "cell":
            out.append(cell_text(form[2]))
            i = form[0]
        elif form[1] == "caption":
            out.extend(cell_text(part) for part in form[2])
            i = form[0]
        else:
            i = form[0]
    return "\n".join(out)


def unit_form(text: str) -> str:
    """A graph quote (a raw substring of the source) as a described unit's text holds it (SPEC-106, "The join's needle"): whole
    table tag lines dropped, whole cell and caption lines read by `cell_text` (a cell's backslash stays: Docling writes cell text
    with `html.escape` only), every other line with its `<br>` a space, its backslash before ASCII punctuation removed and its
    character references decoded."""
    lines = text.split("\n")
    fenced = [False] * len(lines)
    out: list[str] = []
    i = 0
    while i < len(lines):
        form = _form(lines, fenced, i)
        if form is None:
            out.append(unescape(decode_backslash(BR.sub(" ", lines[i]))))
            i += 1
        else:
            if form[1] == "cell":
                out.append(cell_text(form[2]))
            elif form[1] == "caption":
                out.extend(cell_text(part) for part in form[2])
            i = form[0]
    return "\n".join(out)


def table_text(text: str, in_fence=False) -> str:
    """Each table run of `text` read as its plain cells (SPEC-106, Part 2); nothing else changes. `in_fence` is the fence state at
    the start of `text`."""
    return render_text(text, in_fence, tables=True)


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


def line_pieces(text: str, limit: int = UNIT_BYTES) -> list[tuple[int, int]]:
    """Character ranges of one line of at most `limit` UTF-8 bytes each, cut where `semantic.soft_end` says."""
    pieces, start = [], 0
    while start < len(text):
        stop = fit_end(text, start, len(text), limit)
        if stop < len(text):
            stop = soft_end(text, start, stop)
        pieces.append((start, stop))
        start = stop
    return pieces


def pack(lines: list[Line], limit: int = UNIT_BYTES) -> list[tuple[int, int]]:
    """Pieces of at most `limit` bytes of the note over a run of contiguous lines, as byte ranges. The cut falls on blank lines
    first, then on line ends, then inside a line where `semantic.soft_end` says, and finally on a character boundary. A line
    holding only the pipeline's markup counts as a blank line. The bound is in bytes, the answer's own measure (`UNIT_BYTES`), so
    a unit of any script reaches the answer writer whole; at one byte a character it is `LIMIT`."""
    if not lines:
        return []
    atoms: list[tuple[int, int]] = []   # (byte start, byte end)

    def line_atoms(i: int, j: int) -> None:
        for k in range(i, j + 1):
            if lines[k].e - lines[k].s <= limit:
                atoms.append((lines[k].s, lines[k].e))
                continue
            text = lines[k].t
            offset = lines[k].s
            for a, b in line_pieces(text, limit):
                width = len(text[a:b].encode())
                atoms.append((offset, offset + width))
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
        if lines[j].e - lines[i].s <= limit:
            atoms.append((lines[i].s, lines[j].e))
        else:
            line_atoms(i, j)
        i = j + 1
    pieces: list[tuple[int, int]] = []
    current: list[int] | None = None   # [byte start, byte end]
    for atom in atoms:
        if current is not None and atom[1] - current[0] <= limit:
            current[1] = atom[1]
            continue
        if current is not None:
            pieces.append((current[0], current[1]))
        current = [atom[0], atom[1]]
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
    except (yaml.YAMLError, UnicodeError, ValueError, RecursionError):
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


def cut_note(raw: bytes, *, content_id: str | None = None, note_content_id: str | None = None,
             fragment_metadata=None) -> Cut:
    """Cut a note, or fall back with the reader refusal. Conflicting trusted identities raise."""
    header, body_start = parse_header(raw)
    meta = meta_of(header)
    refusal: str | None = None
    reader = "fallback"
    try:
        if _versioned_harness(raw, header):
            reader = semantic.READER
            meta = _semantic_meta(header)
            return cut_semantic(raw, content_id, note_content_id, fragment_metadata)
        elif header is None:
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
    except SourceContentMismatch:
        raise
    except Refused as error:
        refusal = error.reason
    except Exception as error:   # a reader's own refusal or an unforeseen shape: the note is still cut by its headings
        refusal = re.sub(r"[^a-z0-9_]", "_", str(getattr(error, "reason", None) or type(error).__name__).lower())[:40]
    units, cards = cut_headings(raw, body_start, meta)
    return Cut("fallback", refusal, meta, units, cards, attempted=reader,
               metadata_reason="metadata_reader_refused" if fragment_metadata is not None else None)


def _versioned_harness(raw: bytes, header: dict | None) -> bool:
    if header is not None:
        return "enrich_format_version" in header
    return (raw.startswith(b"---\n") and b"enrich_format_version" in raw[:256 * 1024]
            and readers.load("harness").has_version(raw))


def _semantic_meta(header: dict | None) -> Meta:
    header = header or {}
    fields = {name: header[name] for name in ("kind", "doc_type", "summary") if semantic.text_value(header.get(name))}
    if semantic.text_value(header.get("title")):
        fields["topic"] = header["title"]
    return meta_of(fields)


def _source_header(source: bytes) -> dict:
    prefix = source[:256 * 1024].removeprefix(b"\xef\xbb\xbf")
    authored, _ = parse_header(prefix.replace(b"\r\n", b"\n").replace(b"\r", b"\n"))
    return authored or {}


SPEECH_TRANSCRIPT = re.compile(rb"(?m)^## Transcript[ \t]*\r?$")
SPEECH_LINK = re.compile(rb"\]\(#speech-s[0-9]+\)")


def _speech_source(header: dict, source: bytes) -> bool:
    """The described note is a recording (its own header says `kind: media`) and its source has the speech note's shape: a
    `## Transcript` heading and rows with `](#speech-sN)` links. The pipeline hands the Harness the speech note's body without its
    front matter (so the source's own header cannot say it); a source with its front matter has the same shape."""
    return (header.get("kind") == "media" and SPEECH_TRANSCRIPT.search(source) is not None
            and SPEECH_LINK.search(source) is not None)


def _speech_noise(source: bytes) -> list[tuple[int, int]]:
    """Byte ranges of a speech note that carry no spoken words: its front matter, if the source has one, and its trailing timeline
    comment (which a fragment boundary may cut in two)."""
    ranges = [(0, semantic.front_matter_end(source))]
    ranges.extend(match.span() for match in SPEECH_BLOCK.finditer(source))
    return [(a, b) for a, b in ranges if a < b]


def _speech_text(source: bytes, start: int, stop: int, noise: list[tuple[int, int]]) -> str:
    """SPEC-063, "Text, coverage and identifiers": the decoded bytes `[start, stop)` of a speech note, with the pipeline's own
    markup removed (anchors, `mdfy` comments, the timeline block, the row's `- ` and timecode link, a contents line that is only
    a timecode link, the two section headings) and `&#NN;` of ASCII punctuation or `·` read as the character. The rows join with
    one space, as the speech family's windows do. The ranges of the unit stay those of the raw bytes."""
    kept, at = [], start
    for a, b in noise:
        if b <= at or a >= stop:
            continue
        kept.append(source[at:max(at, a)])
        at = min(stop, max(at, b))
    kept.append(source[at:stop])
    text = ANCHOR.sub("", MARKER.sub("", b"".join(kept).decode("utf-8", errors="replace")))
    parts = []
    for line in text.splitlines():
        line = line.strip()
        if line in SPEECH_HEADINGS:
            continue
        row = SPEECH_ROW.match(line)
        line = (row[1] if row else line).strip()
        if line:
            parts.append(line)
    return decode_entities(" ".join(parts))


def _source_date_context(value: object, title: str | None) -> str:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            return ""
    if type(value) is not date:
        return ""
    label = "Дата источника" if title and re.search(r"[А-Яа-яЁё]", title) else "Source date"
    return f"{label}: {value.isoformat()}"


def _compact_addresses(unit: Unit, locations: list[dict]) -> None:
    kinds = {location["kind"] for location in locations}
    if kinds == {"page"}:
        numbers = sorted({location["number"] for location in locations})
        if numbers[-1] - numbers[0] + 1 == len(numbers):
            unit.page_first, unit.page_last = numbers[0], numbers[-1]
    elif kinds == {"slide"}:
        numbers = {location["number"] for location in locations}
        if len(numbers) == 1:
            unit.slide = next(iter(numbers))
    elif kinds == {"sheet"}:
        sheets = {(location["number"], location["name"]) for location in locations}
        if len(sheets) == 1:
            unit.sheet, unit.sheet_name = next(iter(sheets))
            cells = {(location.get("fromCell"), location.get("toCell")) for location in locations}
            if len(cells) == 1:
                first, last = next(iter(cells))
                if first is not None:
                    left, top = semantic.cell_address(first)
                    right, bottom = semantic.cell_address(last)
                    unit.columns, unit.row_first, unit.row_last = f"{left}-{right}", top, bottom
    elif kinds == {"time"}:
        times = sorted((location["startMs"], location["endMs"]) for location in locations)
        covered = times[0][0]
        for start, stop in times:
            if start > covered:
                return
            covered = max(covered, stop)
        unit.start_ms, unit.end_ms = times[0][0], covered


BORROWED_TOPICS = 2      # SPEC-097 S0-2: topic titles and keywords a unit's context may borrow
BORROWED_KEYWORDS = 3


@dataclass(frozen=True)
class SectionRow:
    index: int            # the fragment the row is anchored at
    level: int
    shown: str | None     # its title as a path shows it; None for a `title_from: none` title
    ident: str = ""       # SPEC-097 S2: the row's ID, its gist and its keywords (format 2 only)
    gist: str | None = None
    keywords: tuple = ()


def section_rows(header: dict, anchors: list[str]) -> list[SectionRow] | None:
    """SPEC-097 S0-1: the header's level-1 and level-2 `sections` rows in header order; None when there are none."""
    rows = header.get("sections")
    if not isinstance(rows, list):
        return None
    position = {anchor: index for index, anchor in enumerate(anchors)}
    found = []
    for row in rows:
        if not isinstance(row, dict) or row.get("anchor") not in position or type(row.get("level")) is not int \
                or row["level"] not in (1, 2):
            continue
        title = row.get("title")
        gist = row.get("gist")
        found.append(SectionRow(position[row["anchor"]], row["level"],
                                title if semantic.text_value(title) and row.get("title_from") != "none" else None,
                                str(row.get("id") or ""), gist if semantic.text_value(gist) else None,
                                tuple(semantic.string_list(row.get("keywords")))))
    return found or None


def section_stacks(rows: list[SectionRow], count: int) -> list[list[SectionRow]]:
    """Per fragment, the rows of the enclosing level-1 and level-2 sections, outermost first."""
    starts: dict[int, list[SectionRow]] = {}
    for row in rows:
        starts.setdefault(row.index, []).append(row)
    stacks, stack = [], []
    for index in range(count):
        for row in starts.get(index, ()):
            while stack and stack[-1].level >= row.level:
                stack.pop()
            stack.append(row)
        stacks.append(list(stack))
    return stacks


def heading_lines_only(source: bytes, start: int, stop: int, found: list[semantic.Heading], starts: list[int]) -> bool:
    """SPEC-097 S0-3: every non-blank line of the fragment lies inside the line map of a literal heading."""
    position = start
    for match in semantic.BYTE_LINE_END.finditer(source, start, stop):
        line, position = source[position:match.start()], match.end()
        if line.strip() and not _in_heading(found, starts, match.start() - len(line)):
            return False
    tail = source[position:stop]
    return not tail.strip() or _in_heading(found, starts, position + len(tail) - len(tail.lstrip()))


def _in_heading(found: list[semantic.Heading], starts: list[int], byte: int) -> bool:
    at = bisect_right(starts, byte) - 1
    return at >= 0 and byte < found[at].end


def clear_levels(source: bytes, found: list[semantic.Heading], listed: list) -> list[bool]:
    """For each literal heading, whether it is clear that it stands above the headings under it. A project written a level too deep
    or too high looks like a section of the project before it, so the levels are believed only where they repeat: the lowest
    headings under a heading all stand in one place, and in the same place under another heading beside it, if one is beside it
    (a heading with nothing under it, such as a line above a title, is none). And the section map, `listed` (the level it gives
    each heading, or None), must not have singled out a heading under this one: it does the same with all those right under it, and
    a map that puts one of them beside this heading leaves none out, as a map of all headings at one level does."""
    lowest, right_under, under = ([set() for _ in found] for _ in range(3))
    beside, repeated = Counter(), Counter()     # by the heading above: how many headings stand there, and the places of the lowest under them
    for k, heading in enumerate(found):
        *above, _ = heading.chain
        after = found[k + 1] if k + 1 < len(found) else None
        leaf = after is None or k not in after.chain
        beside[tuple(above)] += not leaf or bool(source[heading.end:after.start if after else len(source)].strip())
        if above:
            right_under[above[-1]].add(listed[k])
        for upper in above:
            under[upper].add(listed[k])
            if leaf:
                lowest[upper].add((len(above), heading.level))
    for k, heading in enumerate(found):
        repeated.update((heading.chain[:-1], place) for place in lowest[k])

    def is_clear(k: int) -> bool:
        if len(lowest[k]) != 1 or len(right_under[k]) != 1:
            return False
        if listed[k] is not None and None in under[k] and any(level is not None and level <= listed[k] for level in under[k]):
            return False
        above = found[k].chain[:-1]
        return beside[above] == 1 or repeated[above, *lowest[k]] > 1

    return [is_clear(k) for k in range(len(found))]


NUMBERING = re.compile(r"\W*(?:(?:\d+\.)*\d+[.)]\s*|\d+(?:\.\d+)+\s+)")


def _titled(line: str, title: str) -> bool:
    """The line is the section's title, for which the describing step asks without markup and numbering."""
    words = re.findall(r"\w+", title.casefold())
    return bool(words) and words in (re.findall(r"\w+", line.casefold()), re.findall(r"\w+", NUMBERING.sub("", line.casefold(), count=1)))


def cut_semantic(raw: bytes, content_id: str | None, note_content_id: str | None, envelope) -> Cut:
    reader = readers.load("harness")
    verified = reader.read_note(raw)
    header, source, fragments = verified["header"], verified["source"], verified["fragments"]
    v2 = verified.get("version") == 2                    # SPEC-097 part 8, S2: cards and contexts by the quotes' ranges
    original = semantic.content_digest(header.get("sha256"))
    if original is None:
        raise Refused("harness_original_digest")
    if content_id is not None and original != semantic.content_digest(content_id):
        raise SourceContentMismatch("source_content_mismatch")
    note_id = note_content_id or "sha256:" + sha256(raw).hexdigest()
    source_digest = header["source_sha256"]
    optional, metadata_digest, metadata_reason = semantic.metadata_for(
        envelope, content_id=original, note_content_id=note_id, source_sha256=source_digest,
        source=source, fragments=fragments)
    meta = _semantic_meta(header)
    authored = _source_header(source)
    speech = _speech_source(header, source)
    tabular = has_tables(meta.kind) and not speech     # SPEC-106, Part 2: a converted note's tables and escapes
    fences = fences_of(source, 0, meta.kind)
    noise = _speech_noise(source) if speech else []
    source_title = authored.get("title")
    rerank_title = meta.topic or (source_title if semantic.text_value(source_title) else None)
    date_context = _source_date_context(authored.get("date"), rerank_title)
    entries = {fragment["id"]: [] for fragment in fragments}
    term_fields = {"person": "people", "organization": "organizations", "place": "places"}
    terms = set()
    linked = []
    for kind, entry, anchors in semantic.linked_entries(header, source, set(entries)):
        linked.append((kind, entry))
        for anchor in anchors:
            entries[anchor].append((kind, entry))
        if kind == "mentions" and entry["type"].casefold() in term_fields:
            term = (term_fields[entry["type"].casefold()], normalize_term(entry["name"]))
            if term[1] and term not in terms:
                meta.terms.append(term)
                terms.add(term)

    found = semantic.headings(source)
    heading_starts = [heading.start for heading in found]
    count = len(fragments)

    def extent(index: int) -> tuple[int, int]:
        return fragments[index]["source_start_byte"], fragments[index]["source_end_byte"]

    rows = section_rows(header, [fragment["id"] for fragment in fragments])
    stacks = section_stacks(rows, count) if rows else None
    body_start = semantic.front_matter_end(source)

    def plain(title: str) -> str:
        """A literal heading's title as the text of a unit has it: a converted note's escapes decoded (SPEC-106)."""
        return decode_backslash(title) if tabular else title

    def heading_before(byte: int) -> int:
        return bisect_right(heading_starts, byte) - 1

    def first_byte(begin: int, end: int) -> int:
        """The first content byte of a range, after front matter and blank lines."""
        begin = max(begin, body_start) if begin < body_start <= end else begin
        return min(begin + len(source[begin:end]) - len(source[begin:end].lstrip()), end - 1)

    place_of = {row.index: first_byte(*extent(row.index)) for row in rows or ()}   # where each row's section begins
    row_places = sorted((place, index) for index, place in place_of.items())
    governing, by_section = [], []
    for number, fragment in enumerate(fragments):
        start, stop = fragment["source_start_byte"], fragment["source_end_byte"]
        payload = source[start:stop]
        first = min(start + len(payload) - len(payload.lstrip()), stop - 1)
        at = bisect_right(heading_starts, first) - 1
        governing.append(at)
        # S0-1: the header's path where it knows the governing literal heading G (a level-1 or level-2 row is anchored at a
        # fragment no later than this one and starts at or after G), or where there is no G; otherwise the literal path. A
        # row starts at its fragment's first content byte, after front matter and blank lines.
        low = bisect_left(row_places, (heading_starts[at], -1)) if at >= 0 else 0
        by_section.append(bool(rows) and (at < 0 or any(
            place >= heading_starts[at] and index <= number for place, index in row_places[low:])))

    # The pipeline puts the first section of a map at byte 0 wherever it was found (SPEC-095), often on the document's title or on
    # the picture of a page. It begins at the line that is its title; without such a line it stays where the pipeline put it.
    if rows and rows[0].shown:
        at, stop = place_of[rows[0].index], place_of[rows[1].index] if len(rows) > 1 else len(source)
        for line in source[at:stop].splitlines(keepends=True):
            if _titled(plain(line.decode("utf-8", errors="replace")), rows[0].shown):
                place_of[rows[0].index] = at
                break
            at += len(line)
    row_at: dict[int, SectionRow] = {}   # a literal heading -> the row that stands at it
    for row in rows or ():
        if _in_heading(found, heading_starts, place_of[row.index]):
            row_at[k := heading_before(place_of[row.index])] = row
            place_of[row.index] = heading_starts[k]
    by_model = header.get("section_map") != "headings"      # a map made by code from the headings adds nothing to what they say
    nests = len({row.level for row in rows or ()}) == 2 and sum(row.level == 1 for row in rows) > 1
    under: dict[int, set] = {}      # a literal heading -> the levels the map gives to the headings right under it
    for k, row in row_at.items():
        if len(found[k].chain) > 1:
            under.setdefault(found[k].chain[-2], set()).add(row.level)

    clear = clear_levels(source, found, [row_at[k].level if k in row_at else None for k in range(len(found))])

    def above(k: int, said: tuple = ()) -> list[int]:
        """The literal headings that a passage right under heading `k` names: that one, the headings above it as far as the levels are
        clear, and those that stand above the first passage of its fragment as well, `said`."""
        return [h for h in found[k].chain if h == k or clear[h] or h in said] if k >= 0 else []

    def at_line(row: SectionRow) -> bool:
        """The row's section begins with a plain line, not with a literal heading."""
        return row_at.get(heading_before(place_of[row.index])) is not row

    def closed(k: int, byte: int) -> bool:
        """The map ends the section of literal heading `k` before `byte`, though by the source's levels it goes on. A section of the
        map ends at the next one that is not inside it, if the map puts sections into sections or that next one begins with a
        plain line, which has no level in the source. A heading that the map does not list ends at any section that begins with a
        plain line, and at one of a higher level than a section the map has right under the heading."""
        before = next((row for row in reversed(rows) if place_of[row.index] <= heading_starts[k]), None)
        after = [row for row in rows if heading_starts[k] < place_of[row.index] <= byte]
        if before is not None and row_at.get(k) is before:
            after = [row for row in after if row.level <= before.level]
            return bool(after) and (nests or any(at_line(row) for row in after))
        return any(at_line(row) or before is not None and row.level < max(under.get(k, (1,))) for row in after)

    def section_path(index: int, begin: int, end: int) -> tuple[dict[int, str], list[SectionRow]]:
        """S0-1, for a range of a fragment: (each heading above it by the place where it starts, the rows whose sections hold it).
        Where the header knows the governing heading these are the enclosing rows of the map, without one that begins after the
        range, and beside them the literal headings above the range (`above`), without one whose section the map has ended. A
        literal heading at which such a row stands has the row's title. The source's levels end no section of the map: a section
        written or printed at the level of its project looks like the next project, so where the map leaves a project out, the one
        before it stays, and the project's own heading stands after it. Elsewhere these are the literal headings alone."""
        byte = first_byte(begin, end)
        chain = above(heading_before(byte), () if by_section[index] or governing[index] < 0 else found[governing[index]].chain)
        held = [row for row in stacks[index] if place_of[row.index] < end]
        path = {heading_starts[k]: plain(found[k].title) for k in chain
                if not (by_section[index] and by_model and closed(k, byte))}
        for row in held:
            if by_section[index] and row.shown:
                path[place_of[row.index]] = row.shown
        return dict(sorted(path.items())), held

    def pieces_for(index: int) -> list:
        """(offset, width, text, lead_in) of the units of a fragment, by the raw bytes: the offsets and widths are those of
        `semantic.split_fragment` on the raw text. For a recording a boundary inside an `&#NN;` moves to its start, each piece's
        text is cleaned after the split, and a piece with no words is no unit."""
        start, stop = fragments[index]["source_start_byte"], fragments[index]["source_end_byte"]
        fragment_text = source[start:stop].decode()
        out, consumed = [], 0
        cuts = list(semantic.split_fragment(fragment_text, LIMIT, UNIT_BYTES))
        if speech and len(cuts) > 1:
            inside = [match.span() for match in ENTITY.finditer(fragment_text)]
            for k in range(len(cuts) - 1):
                edge = cuts[k][1]
                hit = next((a for a, b in inside if a < edge < b), None)
                if hit is not None and hit > cuts[k][0]:
                    cuts[k] = (cuts[k][0], hit, cuts[k][2])
                    cuts[k + 1] = (hit, cuts[k + 1][1], cuts[k + 1][2])
        for first, last, lead_in in cuts:
            width = len(fragment_text[first:last].encode())
            if speech:
                text = _speech_text(source, start + consumed, start + consumed + width, noise)
                if text:
                    out.append((consumed, width, text, lead_in))
            elif tabular:
                head, tail = edge_text(source, start + consumed, start + consumed + width, meta.kind)
                cut_start, cut_end = consumed > 0, consumed + width < stop - start      # cut from its fragment by the splitting
                text = render_text(fragment_text[first:last], fences.at(start + consumed), tables=True,
                                   decode=decode_backslash, decode_fenced=False, head=head, tail=tail,
                                   cut_start=cut_start, cut_end=cut_end)
                out.append((consumed, width, text, lead_in))
            else:
                out.append((consumed, width, fragment_text[first:last], lead_in))
            consumed += width
        return out

    # A recording's fragment whose cleaned text is empty (only anchors, a contents link, the timeline block) holds no words to
    # index: it yields no unit, like a heading-only fragment; this is decided before the S0 rule below, so a heading-only fragment
    # is never dropped in favour of a later fragment that is then emptied. No unit covers the bytes of a dropped fragment.
    pieces_of: dict[int, list] = {}
    kept = [True] * count
    if speech:
        for index in range(count):
            pieces_of[index] = pieces_for(index)
            kept[index] = bool(pieces_of[index])
    # S0-3 and S0-4: from the last fragment back, a heading-only fragment yields no unit when a later fragment keeps one and
    # that next kept unit's heading part holds its titles. The last fragment always keeps its unit.
    next_kept = None
    for index in range(count - 1, -1, -1):
        if not kept[index]:
            continue
        start, stop = fragments[index]["source_start_byte"], fragments[index]["source_end_byte"]
        if next_kept is not None and heading_lines_only(source, start, stop, found, heading_starts):
            inside = [k for k, heading in enumerate(found) if start <= heading.start < stop]
            if by_section[next_kept]:
                anchored = [row for row in rows if row.index == index]
                kept[index] = not (len(inside) == 1 and len(anchored) == 1 and anchored[0].shown
                                   and heading_starts[inside[0]] in section_path(next_kept, *extent(next_kept))[0])
            else:
                chain = found[governing[next_kept]].chain if governing[next_kept] >= 0 else ()
                kept[index] = not all(k in chain for k in inside)
        if kept[index]:
            next_kept = index
    for index in range(count):
        if kept[index] and index not in pieces_of:
            pieces_of[index] = pieces_for(index)
    target_of = [index if kept[index] else next((j for j in range(index + 1, count) if kept[j]),
                                                 next((j for j in range(index - 1, -1, -1) if kept[j]), index))
                 for index in range(count)]

    units, cards = [], []
    first_units: dict[int, str] = {}   # the first unit of each kept fragment
    fragment_units: dict[int, list] = {}   # S2-1: (unit start byte, unit) of each kept fragment, in order
    placed: set[tuple[str, int]] = set()   # (entry id, target fragment): one card per entry on one unit (S0-5)
    pending: list[tuple[Card, int]] = []   # cards whose target fragment's first unit is known after the loop
    moved = 0
    moved_to: list[int] = []   # the target fragment of each card moved off a dropped fragment
    for index, fragment in enumerate(fragments):
        anchor = fragment["id"]
        start, stop = fragment["source_start_byte"], fragment["source_end_byte"]
        note_start, note_stop = fragment["note_start_byte"], fragment["note_end_byte"]
        payload = source[start:stop]
        at = governing[index]
        metadata = {"headingPath": [found[k].title for k in found[at].chain] if at >= 0 else [], "topicIds": [],
                    "mentionIds": [], "keywords": [], "locations": [], **optional.get(anchor, {})}
        topic_titles = []
        for kind, entry in entries[anchor]:
            if kind == "topics":
                metadata["topicIds"].append(entry["id"])
                metadata["keywords"].extend(semantic.string_list(entry.get("keywords")))
                if semantic.text_value(entry.get("title")):
                    topic_titles.append(entry["title"])
            elif kind == "mentions":
                metadata["mentionIds"].append(entry["id"])
        metadata["keywords"] = list(dict.fromkeys(metadata["keywords"]))
        parent = {"noteRange": semantic.projected_range(note_start, note_stop),
                  "sourceRange": semantic.projected_range(start, stop),
                  "sourceSha256": source_digest, "metadata": metadata}
        # Format 1 borrows the titles and keywords of the topics linked to the fragment. Format 2 does not (S2-3): it has the innermost
        # section's gist and keywords, and the topics of a unit's own ranges come below.
        borrowed = () if v2 else (*list(dict.fromkeys(topic_titles))[:BORROWED_TOPICS], *metadata["keywords"][:BORROWED_KEYWORDS])
        pieces = pieces_of.get(index, []) if kept[index] else []
        unit_ids = ids_for(anchor, len(pieces))
        emitted: list[str] = []
        for unit_id, (consumed, width, piece, lead_in) in zip(unit_ids, pieces):
            if tabular and not piece.strip() and source[start + consumed:start + consumed + width].strip():
                continue    # only the tags of a table that an edge cut: no words to index or embed; the other units keep their IDs
            emitted.append(unit_id)
            unit_start, unit_stop = start + consumed, start + consumed + width
            own = parent
            here = heading_before(first_byte(unit_start, unit_stop)) if consumed else at
            if here != at:      # a later unit of a long fragment may stand under other headings than its first
                own = {**parent, "metadata": {**metadata, "headingPath": [found[k].title for k in above(here, found[at].chain if at >= 0 else ())]}}
            path, held = section_path(index, unit_start, unit_stop) if rows else ({}, ())
            heading_path = path.values() if rows else [plain(title) for title in own["metadata"]["headingPath"]]
            near = next((row for row in reversed(held) if v2 and row.gist), None)
            context = joined(meta.topic, *heading_path, metadata.get("title"),
                             *((near.gist, *near.keywords[:BORROWED_KEYWORDS]) if near else borrowed))
            rerank_context = (joined(rerank_title, metadata.get("title"), *topic_titles[:1]) if topic_titles
                              else joined(rerank_title, *heading_path, metadata.get("title"),
                                          *metadata["keywords"][:BORROWED_KEYWORDS]))
            if date_context:
                rerank_context = "\n".join(part for part in (rerank_context, date_context) if part)
            locations = semantic.clipped_locations(metadata["locations"], unit_start, unit_stop)
            result = {"sourceRange": semantic.projected_range(unit_start, unit_stop),
                      "locations": locations, "fragment": own}
            if rerank_context != context:
                result["rerankContext"] = rerank_context
            unit = Unit(unit_id, "fragment", note_start + consumed, note_start + consumed + width,
                        anchor=anchor, source_start=unit_start, source_end=unit_stop,
                        context=context, text=piece, lead_in=lead_in, decoding="entities" if speech else "backslash" if tabular else "none",
                        semantic=json.dumps(result, ensure_ascii=False, separators=(",", ":")))
            _compact_addresses(unit, locations)
            units.append(unit)
            fragment_units.setdefault(index, []).append((unit_start, unit))
        if emitted:
            first_units[index] = emitted[0]
        target = target_of[index]
        for kind, entry in (() if v2 else entries[anchor]):
            if kind == "topics" and semantic.text_value(entry.get("title")):
                description = entry.get("description")
                text = joined(entry["title"], description if semantic.text_value(description) else None,
                              ", ".join(semantic.string_list(entry.get("keywords"))))
                card = Card("", "contents", text, None)
            elif kind in ("summary_points", "outcomes") and semantic.text_value(entry.get("statement")):
                card = Card("", "brief" if kind == "summary_points" else "outcome", entry["statement"], None)
            else:
                continue
            if not kept[index]:
                moved_to.append(target)
            if (entry["id"], target) in placed:
                continue   # S0-5: one card per entry on one unit
            placed.add((entry["id"], target))
            card.card_id = f"{entry['id']}.{fragments[target]['id']}"
            cards.append(card)
            pending.append((card, target))
    for card, target in pending:
        card.unit_id = first_units.get(target)
    moved += sum(1 for target in moved_to if target in first_units)   # a card that lands on no unit is not moved to one
    if v2:
        moved += quote_cards(header, source, fragments, linked, units, cards, kept, target_of, first_units, fragment_units)
    units, cards = finish(units, cards, meta)
    return Cut(semantic.READER, None, meta, units, cards,
               metadata_sha256=metadata_digest, metadata_reason=metadata_reason,
               dropped_units=kept.count(False), moved_cards=moved)


def quote_cards(header: dict, source: bytes, fragments: list, linked: list, units: list[Unit], cards: list[Card],
                kept: list[bool], target_of: list[int], first_units: dict, fragment_units: dict) -> int:
    """SPEC-097 S2-1 to S2-3, format 2: a card of each point, topic and outcome on every distinct unit that holds the start of
    one of its `at` ranges (a range that starts in a fragment with no unit counts for the next kept unit, S0-5), the section cards
    of the sections that have a gist, and the titles of at most two topics with a range in a unit added to its context.
    Returns the count of ranges that started in a fragment with no unit."""
    starts = [fragment["source_start_byte"] for fragment in fragments]
    moved = 0
    landed_moved = False     # the last range started in a dropped fragment; counted only when its card is new

    def unit_of(position: int, count: bool = True) -> str | None:
        nonlocal landed_moved
        landed_moved = False
        index = bisect_right(starts, position) - 1
        if index < 0:
            return None
        if not kept[index]:
            landed_moved = count
            return first_units.get(target_of[index])
        places = fragment_units.get(index)
        if not places:
            return None
        chosen = places[0][1]
        for begin, unit in places:
            if begin <= position:
                chosen = unit
        return chosen.unit_id

    titles: dict[str, list[str]] = {}
    seen: set[str] = set()
    for kind, entry in linked:
        if kind not in ("summary_points", "topics", "outcomes"):
            continue
        ranges = entry.get("at")
        if not isinstance(ranges, list):
            continue
        if kind == "topics" and semantic.text_value(entry.get("title")):
            description = entry.get("description")
            text = joined(entry["title"], description if semantic.text_value(description) else None,
                          ", ".join(semantic.string_list(entry.get("keywords"))))
            kind_type = "contents"
        elif kind in ("summary_points", "outcomes") and semantic.text_value(entry.get("statement")):
            text, kind_type = entry["statement"], "brief" if kind == "summary_points" else "outcome"
        else:
            continue
        for pair in ranges:
            if not (isinstance(pair, list) and len(pair) == 2 and type(pair[0]) is int):
                continue
            unit_id = unit_of(pair[0])
            if unit_id is None:
                continue
            if kind == "topics":
                row = titles.setdefault(unit_id, [])
                if entry["title"] not in row:
                    row.append(entry["title"])
            card_id = f"{entry['id']}.{unit_id}"
            if card_id in seen:
                continue
            seen.add(card_id)
            moved += 1 if landed_moved else 0
            cards.append(Card(card_id, kind_type, text, unit_id))
    by_id = {unit.unit_id: unit for unit in units}
    for unit_id, row in titles.items():
        unit = by_id[unit_id]
        unit.context = joined(unit.context, *row[:BORROWED_TOPICS])
    for row in header.get("sections") or ():
        if not isinstance(row, dict) or not semantic.text_value(row.get("gist")) or not semantic.text_value(row.get("title")):
            continue
        anchor = next((i for i, fragment in enumerate(fragments) if fragment["id"] == row.get("anchor")), None)
        if anchor is None:
            continue
        unit_id = first_units.get(target_of[anchor])
        if unit_id is None:
            continue
        text = joined(row["title"] if row.get("title_from") != "none" else None, row["gist"],
                      ", ".join(semantic.string_list(row.get("keywords"))))
        cards.append(Card(f"section-{row.get('id', anchor + 1)}", "section", text, unit_id))
    return moved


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
    fences = fences_of(raw, body_start, meta.kind)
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
        level, title = len(match[1]), clean(match[2].encode(), decoding, meta.kind, False)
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
        for k, (unit_id, (a, b)) in enumerate(zip(ids_for(base, len(pieces)), pieces)):
            text = clean(raw[a:b], decoding, meta.kind, fences.at(a), *edge_text(raw, a, b, meta.kind), k > 0, k < len(pieces) - 1)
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


def office_units(raw: bytes, lines: list[Line], base: str, decoding: str, scope: Scope | None = None,
                 kind: str | None = None, fences: Fences = NO_FENCES) -> list[Unit]:
    """The office rules over a run of lines: a table whose header begins with `#` is cut into row blocks; every other piece
    between tables, slides and sheets is cut into lead units."""
    units: list[Unit] = []
    counters: dict[str, int] = {}
    n = len(lines)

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
        flushed = pack(lines[first:stop])
        for k, (a, b) in enumerate(flushed):
            key = prefix()
            counters[key] = counters.get(key, 0) + 1
            name = f"{key}.lead{counters[key]}" if key else f"lead{counters[key]}"
            text = clean(raw[a:b], decoding, kind, fences.at(a), *edge_text(raw, a, b, kind), k > 0, k < len(flushed) - 1)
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
            table_units(raw, lines, i, j, prefix(), decoding, fill, units, kind, fences)
            run = i = j
            continue
        i += 1
    flush(run, n)
    return units


def table_units(raw, lines, head, stop, key, decoding, fill, units, kind=None, fences=NO_FENCES) -> None:
    """Row blocks of one table: lines[head] and lines[head + 1] are the header and its rule, lines[head + 2:stop] the rows."""
    columns = header_columns(lines[head].t)
    rows = list(range(head + 2, stop))

    def span(i: int, j: int) -> int:   # bytes of the note, the answer's measure (`UNIT_BYTES`)
        return lines[j].e - lines[i].s

    def make(a: int, b: int, first: int | None, last: int | None, lead_in: str) -> None:
        name = ".".join(part for part in (key, f"c{columns}" if columns else "",
                                           f"r{first}-{last}" if first is not None else "") if part)
        text = clean(raw[a:b], decoding, kind, fences.at(a), *edge_text(raw, a, b, kind))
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
            if span(start_line, candidate) > UNIT_BYTES:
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
    fences = fences_of(raw, body_start, meta.kind)
    if meta.kind != "csv" and not any(scope_of(line.t) for line in lines):
        return cut_headings(raw, body_start, meta)     # the converters in use write `# Slide N` and `# <the sheet's name>`
    if meta.kind == "pptx":
        units = slide_units(raw, lines, decoding, meta.kind, fences)
    elif meta.kind == "xlsx":
        units = office_units(raw, lines, "", decoding, kind=meta.kind, fences=fences)
    else:
        units = office_units(raw, lines, "csv", decoding, kind=meta.kind, fences=fences)
    for unit in units:
        unit.context = joined(meta.topic, unit.sheet_name)
    return finish(units, [], meta)


def slide_units(raw: bytes, lines: list[Line], decoding: str, kind: str | None = None, fences: Fences = NO_FENCES) -> list[Unit]:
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
            text = clean(raw[a:b], decoding, kind, fences.at(a), *edge_text(raw, a, b, kind), k > 0, k < len(pieces) - 1)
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
    fences = fences_of(raw, body_start, meta.kind)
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
                pieces = office_units(raw, part, base, decoding, kind=meta.kind, fences=fences)
                for unit in pieces:
                    unit.anchor = unit.anchor or fragment["anchor"]
                found.extend(pieces)
                continue
            name = f"{base}.slide{scope.number}" if scope else base
            packed = pack(part)
            for k, (unit_id, (a, b)) in enumerate(zip(ids_for(name, len(packed)), packed)):
                text = clean(raw[a:b], decoding, meta.kind, fences.at(a), *edge_text(raw, a, b, meta.kind), k > 0, k < len(packed) - 1)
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
    fences = fences_of(raw, body_start, meta.kind)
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
        for k, (unit_id, (pa, pb)) in enumerate(zip(ids_for(f"s{number}", len(pieces)), pieces)):
            text = clean(raw[pa:pb], "none", meta.kind, fences.at(pa), *edge_text(raw, pa, pb, meta.kind), k > 0, k < len(pieces) - 1)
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
        size = len(texts[i - 1].encode())   # bytes, the answer's measure (`UNIT_BYTES`)
        while j + 1 <= count:
            span = timeline[j + 1][1] - timeline[i][0]
            if span > WINDOW_MS or size + 1 + len(texts[j].encode()) > UNIT_BYTES:
                break
            size += 1 + len(texts[j].encode())
            j += 1
        titles = [row["visible"].get("title") for row in topics if set(row["reached"]) & set(range(i, j + 1))]
        context = joined(meta.topic, *titles[:3])
        common = dict(family="speech", anchor=f"speech-s{i}", decoding="entities", start_ms=timeline[i][0],
                      end_ms=timeline[j][1], segment_first=i, segment_last=j, context=context)
        if i == j and len(texts[i - 1].encode()) > UNIT_BYTES:
            text = texts[i - 1]
            pieces = line_pieces(text)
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
