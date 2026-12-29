"""Reading a note into eligible text and header seeds (SPEC-069, steps 3, 5 and 6), by the pipeline's compact reader (a speech note, by its speech reader).

The reader (`scenarios/compact_note_reader.py`, with `literal_rule.py` beside it) is loaded by its path, as search loads
it, and copied nowhere. The eligible text is the reader's `eligible_runs` (or the text from `eligible_start`) of the
unmarked body; the front matter of the source file, which the pipeline keeps literal, is never read or sent.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import apart
from .registry_view import RESERVED_OBJECT_TYPES

MAX_ELIGIBLE_CHARS = 48_000
MAX_PASSAGE = 4096
_MODULE = {}


class ReaderRefused(Exception):
    """The compact reader refuses the note (or cannot be loaded): the run ends `skipped` `reader_not_supported`."""


def readers_dir() -> Path:
    return Path(__file__).resolve().parents[4] / "mdfy-pipeline" / "scenarios"


def load_reader(folder: Path | None = None, *, format_name: str = "compact"):
    folder = folder or readers_dir()
    key = (folder, format_name)
    if key in _MODULE:
        return _MODULE[key]
    path = folder / f"{format_name}_note_reader.py"
    try:
        spec = importlib.util.spec_from_file_location(f"kos_graph_reader_{format_name}", path)
        module = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(folder))
        try:
            spec.loader.exec_module(module)
        finally:
            try:
                sys.path.remove(str(folder))
            except ValueError:
                pass
    except Exception as error:
        raise ReaderRefused("reader_unloadable") from error
    _MODULE[key] = module
    return module


@dataclass
class Segment:
    char_start: int
    byte_lo: int
    text: str


@dataclass
class EligibleText:
    text: str
    segments: list
    sha256: str
    for_names: str | None = None      # the runs with what parts them in the note: a name is looked for here. `text` and its digest have nothing between them

    def __post_init__(self):
        if self.for_names is None:
            self.for_names = self.text

    @property
    def chars(self) -> int:
        return len(self.text)


@dataclass
class Passage:
    unit: str | None
    byte_range: tuple | None
    quote: str


@dataclass
class Row:
    """An identity row: the value as written, an optional role, and the passage the reader binds to it."""
    name: str
    value: str
    role: str | None = None
    passage: Passage | None = None


@dataclass
class Seeds:
    doc_type: str | None = None
    title: Row | None = None
    date: Row | None = None
    parties: list = field(default_factory=list)
    people: list = field(default_factory=list)
    organizations: list = field(default_factory=list)
    outcomes: list = field(default_factory=list)
    dated: list = field(default_factory=list)
    typed: list | None = None
    untyped: list = field(default_factory=list)     # SPEC-097: names a format-2 note gives without a type (the draft and the seed text only)

    def mentions(self, resolve_type=None) -> list:
        """(text, registry type key) of every name the header gives, without repeats."""
        if self.typed is not None:
            resolve_type = resolve_type or str.casefold
            return list(dict.fromkeys((name, key) for name, type_name in self.typed
                                      if (key := resolve_type(type_name)) is not None
                                      and key not in RESERVED_OBJECT_TYPES))
        found, seen = [], set()
        for text, type_key in ([(n, "person") for n in self.people] + [(p.value, "person") for p in self.parties]
                               + [(n, "organization") for n in self.organizations]
                               + [(o["actor"], "person") for o in self.outcomes if o.get("actor")]):
            if (text, type_key) not in seen:
                seen.add((text, type_key))
                found.append((text, type_key))
        return found


@dataclass
class NoteRead:
    note_content_id: str
    source: bytes
    header: dict
    fragments: list
    eligible: EligibleText
    seeds: Seeds
    doc_type: str | None
    material: str = "text"             # SPEC-069 amendment 34, SPEC-104 A1: `transcripts` for a speech note and for a note of `kind: media`, else `text`

    @property
    def records_meeting(self) -> bool:
        return self.doc_type == "meeting_notes"


def _eligible(source: bytes, read: dict) -> EligibleText:
    runs = read.get("eligible_runs")
    if runs is None:
        start = read.get("eligible_start", len(source))
        runs = [(start, len(source))] if start < len(source) else []
    segments, chunks, parted, offset, end = [], [], [], 0, None
    for lo, hi in runs:
        chunk = source[lo:hi]
        if end is not None:
            parted.append(_between(source[end:lo].decode("utf-8", "replace")))
        end = hi
        text = chunk.decode("utf-8")
        segments.append(Segment(offset, lo, text))
        chunks.append(chunk)
        parted.append(text)
        offset += len(text)
    joined = b"".join(chunks)          # the runs' bytes, in order, with nothing between them
    return EligibleText(joined.decode("utf-8"), segments, hashlib.sha256(joined).hexdigest(), "".join(parted))


def _between(gap: str) -> str:
    """What parts two eligible runs, for the reading of names: the gap's signs and spaces without its words, which are not eligible (a table of a
    web page has ` | ` there). A gap of marks alone parts nothing: they may stand inside a word."""
    gap = apart(gap)
    return re.sub(r"\w+", " ", gap) if re.search(r"[^\W_]|[\s|]", gap) else ""


def _passage(entry: dict, field_name: str, read: dict) -> Passage | None:
    ids = (entry.get("evidence") or {}).get(field_name) or []
    if not ids:
        return None
    span = read["spans"].get(min(ids))
    if not span:
        return None
    fragment = next((f for f in read["fragments"] if f["id"] == span["fragment"]), None)
    if fragment is None or not span["text"] or len(span["text"]) > MAX_PASSAGE:
        return None
    start = fragment["start"] + span["start"]
    return Passage(fragment.get("unit") or f"fragment:{fragment['id']}", (start, fragment["start"] + span["end"]), span["text"])


def build_seeds(read: dict) -> Seeds:
    header = read["header"]
    seeds = Seeds(doc_type=header.get("doc_type"))
    seeds.people = [str(x) for x in header.get("people") or []]
    seeds.organizations = [str(x) for x in header.get("organizations") or []]
    for entry in read["guide"]:
        letter, kind, fields = entry["id"][0], entry.get("kind"), entry.get("fields") or {}
        if letter == "k" and kind == "identity":
            if "title" in fields and seeds.title is None:
                seeds.title = Row("title", fields["title"], None, _passage(entry, "title", read))
            elif "date" in fields and seeds.date is None:
                seeds.date = Row("date", fields["date"], None, _passage(entry, "date", read))
            elif "party" in fields:
                seeds.parties.append(Row("party", fields["party"], fields.get("role"), _passage(entry, "party", read)))
        elif letter == "k" and kind in ("event", "requirement") and fields.get("date"):
            seeds.dated.append({"statement": fields.get("statement", ""), "date": fields["date"]})
        elif letter == "o":
            seeds.outcomes.append({"kind": kind, **{k: v for k, v in fields.items() if k in ("statement", "actor", "due")}})
    return seeds


def _literal_passage(name, source, fragments, runs):
    if not isinstance(name, str) or not name.strip():
        return None
    literal = name.encode("utf-8")
    for fragment in fragments:
        for lo, hi in runs:
            left, right = max(lo, fragment["start"]), min(hi, fragment["end"])
            at = source.find(literal, left, right)
            if at >= 0:
                return Passage(fragment.get("unit") or f"fragment:{fragment['id']}", (at, at + len(literal)), name)
    return None


def _source_start(compact, source):
    normalized = source.replace(b"\r\n", b"\n")
    start = compact.eligible_start(normalized)
    if normalized == source or not start:
        return start
    if start == len(normalized):
        return len(source)
    lines = normalized.count(b"\n", 0, start)
    return sum(len(line) + 1 for line in source.split(b"\n", lines)[:lines])


def _harness_note(reader, note, compact):
    read = reader.read_note(note)
    source, header = read["source"], read["header"]
    fragments = [{"id": number, "anchor": fragment["id"], "start": fragment["source_start_byte"],
                  "end": fragment["source_end_byte"]}
                 for number, fragment in enumerate(read["fragments"], 1)]
    start = _source_start(compact, source)
    if "eligible_runs" not in header and header.get("kind") == "text":
        runs = [(start, len(source))] if start < len(source) else []
    else:
        runs = [(max(lo, start), hi) for lo, hi in compact.eligible_runs(header, source) if hi > start]
    eligible = _eligible(source, {"eligible_runs": runs})
    by_anchor = {fragment["anchor"]: fragment for fragment in fragments}

    def anchors(item):
        values = item.get("anchors")
        if not isinstance(values, list):
            return []
        return [by_anchor[value] for value in values if isinstance(value, str) and value in by_anchor]

    seeds = Seeds(doc_type=header.get("doc_type"), typed=[])
    for field in ("title", "date"):
        value = header.get(field)
        if passage := _literal_passage(value, source, fragments, runs):
            setattr(seeds, field, Row(field, value, passage=passage))
    two = read.get("version") == 2

    def quoted(item):
        """SPEC-097 part 9: a format-2 row's literal check looks in the byte ranges of its quotes, not in whole fragments."""
        if not two:
            return anchors(item)
        found = []
        for low, high in item.get("at") or []:
            home = next((f for f in fragments if f["start"] <= low < f["end"]), None)
            if home is not None:
                found.append({"id": home["id"], "unit": home.get("unit"), "start": low, "end": high})
        return found

    for mention in header.get("mentions", []):
        name, type_name = mention.get("name"), mention.get("type")
        if not _literal_passage(name, source, quoted(mention), runs):
            continue
        if isinstance(type_name, str) and type_name.strip():
            seeds.typed.append((name, type_name))
        elif two:
            seeds.untyped.append(name)
    for item in header.get("outcomes", []):
        kind, statement = item.get("kind"), item.get("statement")
        cited = quoted(item)
        visible = any(lo < f["end"] and hi > f["start"] for f in cited for lo, hi in runs)
        if (visible and isinstance(kind, str) and kind in ("agreement", "decision", "action", "promise", "proposal", "open_question")
                and isinstance(statement, str) and statement.strip()):
            fields = {k: item[k] for k in ("actor", "due") if _literal_passage(item.get(k), source, cited, runs)}
            seeds.outcomes.append({"kind": kind, "statement": statement, **fields})
    return NoteRead(hashlib.sha256(note).hexdigest(), source, header, fragments, eligible, seeds, seeds.doc_type, material_of(header))


def material_of(header: dict) -> str:
    """SPEC-104 A1: a note whose header says `kind: media` (a recording the Harness described) is a transcript; any other kind, or none, is text."""
    return "transcripts" if header.get("kind") == "media" else "text"


SPEECH_GUIDE_VERSION = 5


def _is_speech(note: bytes) -> bool:
    """SPEC-069 amendment 34: the header (the bytes before the first line `---` after the opening one) holds the key `speech_timeline_version`."""
    return b"\nspeech_timeline_version:" in note.partition(b"\n---\n")[0]


def _speech_note(reader, note: bytes) -> NoteRead:
    """A speech note of guide version 5 by the pipeline's speech reader (amendment 34): the transcript, whole, is the one eligible run, its
    rows are the units `segment:<n>` (anchor `speech-s<n>`, range from the timeline), and the reader's rows and spans are mapped to the shape
    `build_seeds` reads (a span's `fragment` is its `segment`, its `text` its bytes in the row)."""
    read = reader.read_speech_note(note)
    if read.get("guide_version") != SPEECH_GUIDE_VERSION:
        raise ReaderRefused("guide_version_not_read")
    transcript, timeline = read["transcript"], read["timeline"]
    fragments = [{"id": n, "start": timeline[n][2], "end": timeline[n][3], "anchor": f"speech-s{n}", "unit": f"segment:{n}",
                  "start_ms": timeline[n][0], "end_ms": timeline[n][1]}
                 for n in range(1, len(timeline))]
    segments = [text.encode() for text in read["segments"]]
    spans = {ident: {**span, "fragment": span["segment"],
                     "text": segments[span["segment"] - 1][span["start"]:span["end"]].decode()}
             for ident, span in read["spans"].items()}
    guide = [{"id": row["id"], "kind": row["kind"], "fields": row["visible"], "evidence": row["evidence"]} for row in read["rows"]]
    mapped = {"header": read["header"], "guide": guide, "spans": spans, "fragments": fragments}
    try:
        eligible = _eligible(transcript, {"eligible_runs": [(0, len(transcript))]})
    except UnicodeDecodeError as error:
        raise ReaderRefused("reader_refused") from error
    seeds = build_seeds(mapped)
    return NoteRead(hashlib.sha256(note).hexdigest(), transcript, read["header"], fragments, eligible, seeds,
                    read["header"].get("doc_type"), "transcripts")


def read_note_bytes(note: bytes, reader=None) -> NoteRead:
    """Read verified source and seeds from the note's declared format."""
    reader = reader or load_reader()
    try:
        if _is_speech(note):
            return _speech_note(load_reader(format_name="speech"), note)
        if b"enrich_format_version" in note.partition(b"\n---\n")[0]:
            harness = load_reader(format_name="harness")
            if harness.has_version(note):
                return _harness_note(harness, note, reader)
        read = reader.read_note(note)
    except (ValueError, KeyError, TypeError) as error:
        raise ReaderRefused("reader_refused") from error
    source = read["source"]
    try:
        eligible = _eligible(source, read)
    except UnicodeDecodeError as error:
        raise ReaderRefused("reader_refused") from error
    seeds = build_seeds(read)
    return NoteRead(hashlib.sha256(note).hexdigest(), source, read["header"], read["fragments"], eligible, seeds,
                    read["header"].get("doc_type"), material_of(read["header"]))


def render_seeds(seeds: Seeds, mentions=None) -> str:
    lines = []
    if seeds.doc_type:
        lines.append(f"Document type: {seeds.doc_type}")
    if seeds.title:
        lines.append(f"Title: {seeds.title.value}")
    if seeds.date:
        lines.append(f"Date as written: {seeds.date.value}")
    people, organizations = seeds.people, seeds.organizations
    if seeds.typed is not None:
        typed = seeds.mentions() if mentions is None else mentions
        people = [name for name, key in typed if key == "person"]
        organizations = [name for name, key in typed if key == "organization"]
        other = [f"{key}: {name}" for name, key in typed if key not in ("person", "organization")]
        if other:
            lines.append("Other named mentions: " + "; ".join(other))
    if people:
        lines.append("People named: " + "; ".join(people))
    if organizations:
        lines.append("Organizations named: " + "; ".join(organizations))
    if seeds.untyped:
        lines.append("Named, without a type: " + "; ".join(dict.fromkeys(seeds.untyped)))
    for party in seeds.parties:
        lines.append(f"Party: {party.value}" + (f" ({party.role})" if party.role else ""))
    for outcome in seeds.outcomes:
        extra = "".join(f"; {k}: {outcome[k]}" for k in ("actor", "due") if outcome.get(k))
        lines.append(f"Outcome ({outcome.get('kind')}): {outcome.get('statement', '')}{extra}")
    for fact in seeds.dated:
        lines.append(f"Dated: {fact['date']}: {fact['statement']}")
    return "\n".join(lines)
