"""Read an enriched speech note back and require that its visible guide follows its index.

Used by the writer to validate the bytes it is about to publish and by anything else that must
open a base note, a version-1 note or a version-2 note from its exported bytes alone. The rules
are those of the host's reader: any inconsistency is `media_timeline_invalid`.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass

from ..compact_index import FACT_FIELDS, FACT_KINDS, FIELDS, KINDS, LINE_LIMIT, QUALIFIERS, encode_record, guide_records
from .. import header_items
from ..compact_wire import literal
from ..facts import IDENTITY, OPTIONAL, REQUIRED
from ..literal import holds, joined
from ..notes import split_note
from . import timecodes
from .brief_rules import matched_kinds
from .timeline import (
    APPENDIX, ENTITY, GUIDE_END, GUIDE_START, SpeechWireError, build_base, read_base, read_rows, timed_segments,
)

_ROW = re.compile(r"(?P<indent>  )?- (?P<text>.+?) (?P<links>\[[^\]\n]*\]\(#speech-s[1-9][0-9]*\)"
                  r"(?: \[[^\]\n]*\]\(#speech-s[1-9][0-9]*\))*) <!--mdfy-speech-(?P<id>[btok][1-9][0-9]*)-->")
_TYPED = re.compile(r"\*\*([a-z_]+)\*\* (.+)")
_KEYWORD_TOKEN = re.compile(r"&#[0-9]+;|; ")
_HEADINGS = {"b": "Brief", "t": "Contents", "k": "Contents", "o": "Outcomes"}
_ALLOWED = {"b": {"statement"}, "t": {"title", "description", "keywords"}, "o": {"statement", *QUALIFIERS}}
_REQUIRED = {"b": {"statement"}, "t": {"title", "description"}, "o": {"statement"}}
_INVALID = "media_timeline_invalid"


@dataclass(frozen=True)
class GuideRow:
    row_id: str
    kind: str | None
    bindings: dict
    values: dict
    reached: tuple
    selection: timecodes.Selection | None
    links: str


@dataclass(frozen=True)
class EnrichedNote:
    header: dict
    version: int  # 0 for a base note
    visible: str
    segments: list
    spans: dict
    rows: tuple


def _fail():
    raise SpeechWireError(_INVALID)


def _parse(line):
    """Bound a record line before parsing it."""
    if len(line.encode("utf-8")) > LINE_LIMIT:
        _fail()
    record = json.loads(line)
    if type(record) is not list:
        _fail()
    return record


def _spans(lines, segments):
    spans = {}
    for line in lines:
        record = _parse(line)
        if line.encode("utf-8") != encode_record(record) or len(record) != 5 or record[0] != "span":
            _fail()
        _, identifier, ordinal, lo, hi = record
        if (any(type(value) is not int for value in record[1:]) or identifier != len(spans) + 1
                or not 1 <= ordinal <= len(segments)):
            _fail()
        raw = segments[ordinal - 1].text.encode("utf-8")
        if not 0 <= lo < hi <= len(raw) or (previous := spans.get(identifier - 1)) and previous >= (ordinal, lo, hi):
            _fail()
        raw[lo:hi].decode("utf-8")
        spans[identifier] = (ordinal, lo, hi)
    return spans


def _joined(lines):
    """Group the guide records of each row and join its `guide-more` continuations."""
    rows = []
    position = 0
    while position < len(lines):
        record = _parse(lines[position])
        if len(record) != 4 or record[0] != "guide" or type(record[1]) is not str or type(record[3]) is not dict:
            _fail()
        _, row_id, kind, fields = record
        consumed = [lines[position]]
        fields = {name: [list(item) for item in ids] if name == "keywords" else list(ids)
                  for name, ids in fields.items()}
        position += 1
        while position < len(lines) and (more := _parse(lines[position]))[0] == "guide-more":
            if len(more) != 5:
                _fail()
            _, other, field, ordinal, ids = more
            if other != row_id:
                _fail()
            if field == "keywords":
                lists = fields.setdefault(field, [])
                if ordinal == len(lists) + 1:
                    lists.append([])
                elif ordinal != len(lists):
                    _fail()
                lists[-1].extend(ids)
            elif ordinal is not None:
                _fail()
            else:
                fields.setdefault(field, []).extend(ids)
            consumed.append(lines[position])
            position += 1
        if [line.decode("utf-8") for line in guide_records(row_id, kind, fields)] != consumed:
            _fail()
        rows.append((row_id, kind, fields))
    return rows


def _fact_fields_fault(kind, names):
    """Whether the fields of a fact row are not exactly those its kind allows."""
    names = set(names)
    if kind == "identity":
        main = names & set(IDENTITY)
        return len(main) != 1 or bool(names - main - ({"role"} if "party" in main else set()))
    required = {"statement", *REQUIRED[kind]}
    return not required <= names <= required | set(OPTIONAL.get(kind, ()))


def _check_row(row_id, kind, fields, spans, version, counters):
    group = row_id[0]
    number = int(row_id[1:])
    later = {"b": "tko", "t": "o", "k": "o", "o": ""}[group]
    if str(number) != row_id[1:] or number != counters[group] + 1 or any(counters[other] for other in later):
        _fail()
    counters[group] = number
    if group == "k":
        if version not in (3,) or kind not in FACT_KINDS or _fact_fields_fault(kind, fields):
            _fail()
        if list(fields) != [f for f in FIELDS if f in fields]:
            _fail()
        valid = True
    elif not _REQUIRED[group] <= fields.keys() <= _ALLOWED[group] or list(fields) != [f for f in FIELDS if f in fields]:
        _fail()
        valid = False
    if group == "k":
        pass
    elif group == "o":
        valid = kind in KINDS
    elif group == "b":
        valid = kind is None or (version in (2, 3) and kind in KINDS)
    else:
        valid = kind is None
    if not valid:
        _fail()
    for name, ids in fields.items():
        for item in ids if name == "keywords" else [ids]:
            if (not item or item != sorted(set(item)) or not set(item) <= spans.keys()
                    or any(type(i) is not int for i in item)):
                _fail()


def _decode(value):
    """One visible value: decimal entities decoded, and only the canonical writing accepted."""
    text = ENTITY.sub(lambda match: chr(int(match[0][2:-1])), value)
    if (not text or any(ord(c) < 32 or ord(c) == 127 for c in text) or " ".join(text.split()) != text
            or literal(text) != value):
        _fail()
    return text


def _keywords(value):
    """Split a Contents row's keywords at `; `, except at a `;` that closes a decimal entity."""
    fields = []
    start = 0
    for token in _KEYWORD_TOKEN.finditer(value):
        if token[0] == "; ":
            fields.append(_decode(value[start:token.start()]))
            start = token.end()
    fields.append(_decode(value[start:]))
    return fields


def _fact_values(text):
    """The kind and the decoded visible values of a fact row, in visible order."""
    first, *parts = text.split(" · ")
    typed = re.fullmatch(r"\*\*([a-z_]+)\*\* (.+)", first)
    if not typed or typed[1] not in FACT_KINDS:
        _fail()
    kind = typed[1]
    values = {}
    labelled = parts
    if kind == "identity":
        labelled = [typed[2], *parts]
    else:
        values["statement"] = _decode(typed[2])
    order = ("title", *FACT_FIELDS)
    last = -1
    for part in labelled:
        label, equals, rest = part.partition("=")
        name = label.lower()
        if not equals or label != name.capitalize() or name not in order or order.index(name) <= last:
            _fail()
        last = order.index(name)
        values[name] = _decode(rest)
    return kind, values


def _values(group, text, version):
    """The kind and the decoded visible values of a row, in visible order."""
    if group == "k":
        return _fact_values(text)
    first, *parts = text.split(" · ")
    typed = _TYPED.fullmatch(first)
    if group == "b":
        if parts:
            _fail()
        if typed and version in (2, 3):
            return typed[1], {"statement": _decode(typed[2])}
        return None, {"statement": _decode(first)}
    if group == "t":
        if len(parts) not in (1, 2):
            _fail()
        values = {"title": _decode(first), "description": _decode(parts[0])}
        if len(parts) == 2:
            values["keywords"] = _keywords(parts[1])
        return None, values
    if not typed or typed[1] not in KINDS:
        _fail()
    values = {"statement": _decode(typed[2])}
    last = -1
    for part in parts:
        index = next((n for n, key in enumerate(QUALIFIERS) if part.startswith(key.title() + "=")), -1)
        if index <= last:
            _fail()
        last = index
        values[QUALIFIERS[index]] = _decode(part[len(QUALIFIERS[index]) + 1:])
    return typed[1], values


def _visible(guide):
    rows = []
    heading = None
    for line in guide.split("\n"):
        if line.startswith("## "):
            heading = line[3:]
        elif line:
            match = _ROW.fullmatch(line)
            if not match:
                _fail()
            rows.append((heading, match["text"], match["links"], match["id"], bool(match["indent"])))
    out = []
    last = None
    for heading, text, links, row_id, indent in rows:
        if heading != last:
            out.append(("\n" if last else "") + f"## {heading}\n\n")
            last = heading
        out.append(f"{'  ' if indent else ''}- {text} {links} <!--mdfy-speech-{row_id}-->\n")
    if "".join(out) + ("\n" if rows else "") != guide:
        _fail()
    return rows


_ITEM_ORDER = {
    "summary_points": ("id", "kind", "statement", "anchors"),
    "topics": ("id", "title", "description", "keywords", "anchors"),
    "facts": ("id", "kind", "topic", "statement", "title", *FACT_FIELDS, "anchors"),
    "outcomes": ("id", "kind", "statement", *QUALIFIERS, "anchors"),
}
_LETTER = {"summary_points": "b", "topics": "t", "facts": "k", "outcomes": "o"}
_META = ("id", "kind", "topic", "anchors")


def _flat(text):
    return type(text) is str and bool(text) and " ".join(text.split()) == text and not any(
        ord(c) < 32 or ord(c) == 127 for c in text)


def _header_items(header, segment_count):
    """The header items of a version-5 note, validated by shape: `[(name, item, values)]` in header order."""
    result = []
    for name, order in _ITEM_ORDER.items():
        items = header.get(name, [])
        if type(items) is not list or (name != "dates" and name in header and not items):
            _fail()
        for number, item in enumerate(items, 1):
            if type(item) is not dict or list(item) != [key for key in order if key in item] or not {"id", "anchors"} <= set(item):
                _fail()
            if item["id"] != f"{_LETTER[name]}{number}":
                _fail()
            values = {key: value for key, value in item.items() if key not in _META}
            for key, value in values.items():
                if not (all(_flat(word) for word in value) and value if key == "keywords" and type(value) is list
                        else _flat(value)):
                    _fail()
            anchors = item["anchors"]
            if type(anchors) is not list or not anchors:
                _fail()
            ends = []
            for anchor in anchors:
                match = type(anchor) is str and header_items.SPEECH_ANCHOR.fullmatch(anchor)
                if not match or not int(match[1]) <= int(match[2]) <= segment_count:
                    _fail()
                ends.append((int(match[1]), int(match[2])))
            if ends != sorted(set(ends)):
                _fail()
            kind = item.get("kind")
            if name == "summary_points" and not (kind is None and "kind" not in item or kind in KINDS):
                _fail()
            if name == "outcomes" and kind not in KINDS:
                _fail()
            if name == "facts":
                if kind not in FACT_KINDS or _fact_fields_fault(kind, values) or (
                        ("topic" in item) != (kind != "identity")):
                    _fail()
            if name in ("topics", "summary_points", "outcomes") and "topic" in item:
                _fail()
            result.append((name, item, values))
    return result


def _read_items(header, shown, records, spans, segments, timeline):
    """Version 5: the header items, their index records and the visible Contents rows must agree."""
    items = _header_items(header, len(segments))
    if any(key in header and type(header[key]) is not list for key in header_items.ITEM_KEYS):
        _fail()
    expected_ids = [item["id"] for _, item, _ in items]
    if len(set(expected_ids)) != len(expected_ids) or [r[0] for r in records] != expected_ids:
        _fail()
    topics = {item["id"]: number for number, (name, item, _) in enumerate(items) if name == "topics"}
    topic_rows = [(item, values) for name, item, values in items if name == "topics"]
    if not topic_rows or [(h, i, d) for h, _, _, i, d in shown] != [
            ("Contents", item["id"], False) for item, _ in topic_rows]:
        _fail()
    ordinal_of = {identifier: span[0] for identifier, span in spans.items()}
    counters = dict.fromkeys("btko", 0)
    used, identities, rows = set(), set(), []
    identity_keys, nested_keys, last_topic = [], {}, 0
    visible = {row[3]: row for row in shown}
    for (name, item, values), (row_id, kind, fields) in zip(items, records, strict=True):
        letter = row_id[0]
        _check_row(row_id, kind, fields, spans, 3 if letter == "k" else 2, counters)
        if kind != item.get("kind") or list(values) != list(fields) or len(
                values.get("keywords", ())) != len(fields.get("keywords", ())):
            _fail()
        flat = {key: [i for group in ids for i in group] if key == "keywords" else ids for key, ids in fields.items()}
        used.update(i for ids in flat.values() for i in ids)
        reached = tuple(sorted({ordinal_of[i] for ids in flat.values() for i in ids}))
        found = header_items.speech_anchors(timeline, timecodes.passages)(set(reached))
        if found != item["anchors"]:
            _fail()
        if letter == "k":
            for key, value in values.items():
                if key != "statement":
                    pieces = [segments[spans[i][0] - 1].text.encode("utf-8")[spans[i][1]:spans[i][2]].decode("utf-8")
                              for i in sorted(fields[key])]
                    if not holds(value, joined(pieces)):
                        _fail()
            low = min(i for found_ids in fields.values() for i in found_ids)
            key = encode_record([kind, values, fields])
            if kind == "identity":
                if nested_keys or last_topic:
                    _fail()
                identity_keys.append((IDENTITY.index(next(n for n in IDENTITY if n in fields)), low, key))
            else:
                number = topics.get(item["topic"])
                if number is None or int(item["topic"][1:]) < last_topic:
                    _fail()
                last_topic = int(item["topic"][1:])
                nested_keys.setdefault(last_topic, []).append((low, key))
        duplicate = json.dumps([letter, kind, values, fields])
        if duplicate in identities:
            _fail()
        identities.add(duplicate)
        selection, expected = timecodes.derive(
            fields, ordinal_of, timeline, outcome=letter in "ok",
            **({"rank": timecodes.FACT_RANK} if letter == "k" else {}))
        links = " ".join(item["anchors"])
        if letter == "t":
            row = visible[row_id]
            if _decode(row[1]) != values["title"] or row[2] != expected or row[4]:
                _fail()
            links = expected
        rows.append(GuideRow(row_id, kind, fields, values, reached, selection, links))
    if used != spans.keys() or any(keys != sorted(keys) for keys in [identity_keys, *nested_keys.values()]):
        _fail()
    if header_items.derive_dates([item for name, item, _ in items if name in ("facts", "outcomes")]) != header.get("dates", []):
        _fail()

    def statements(group):
        return [(row.kind, [spans[i] for i in row.bindings["statement"]]) for row in rows if row.row_id[0] == group]

    if matched_kinds(statements("b"), statements("o"))[1]:
        _fail()
    return rows


def _read(markdown, expected_digest):
    header, body = split_note(markdown)
    version = header.get("speech_guide_version")
    if version is None:
        header, visible, segments = read_base(markdown, expected_digest=expected_digest)
        return EnrichedNote(header, 0, visible, segments, {}, ())
    if type(version) is not int or version not in (1, 2, 3, 5):
        _fail()
    if expected_digest is not None and header["sha256"] != expected_digest:
        _fail()
    opening, closing = GUIDE_START + "\n", GUIDE_END + "\n"
    if not body.startswith(opening):
        _fail()
    guide, rest = body[len(opening):].split(closing, 1)
    visible, appendix = rest.split(APPENDIX)
    if not appendix.endswith("-->\n"):
        _fail()
    lines = appendix[:-4].split("\n")[:-1]
    count = len(visible.split("## Transcript\n\n")[1].strip("\n").split("\n"))
    timeline_lines, index_lines = lines[:count], lines[count:]
    candidates = read_rows(visible, timeline_lines)
    base_header, base_body = split_note(build_base(header["sha256"], header["size_bytes"], header, candidates))
    if (any(header.get(key) != value for key, value in base_header.items())
            or base_body != visible + APPENDIX + "".join(line + "\n" for line in timeline_lines) + "-->\n"):
        _fail()
    segments = timed_segments(candidates, header["duration_ms"])
    timeline = [(segment.start_ms, segment.end_ms) for segment in segments]
    boundary = next((n for n, line in enumerate(index_lines) if not line.startswith('["span",')), len(index_lines))
    spans = _spans(index_lines[:boundary], segments)
    records = _joined(index_lines[boundary:])
    shown = _visible(guide)
    if version == 5:
        rows = _read_items(header, shown, records, spans, segments, timeline)
        return EnrichedNote(header, version, visible, segments, spans, tuple(rows))
    if [row[0] for row in records] != [row[3] for row in shown]:
        _fail()
    ordinal_of = {identifier: span[0] for identifier, span in spans.items()}
    counters = dict.fromkeys("btko", 0)
    used, identities, rows = set(), set(), []
    topic_seen = False
    identity_keys, nested_keys = [], {}
    for (row_id, kind, fields), (heading, text, links, _, indent) in zip(records, shown, strict=True):
        _check_row(row_id, kind, fields, spans, version, counters)
        visible_kind, values = _values(row_id[0], text, version)
        if row_id[0] == "t":
            topic_seen = True
        if row_id[0] == "k":
            # Identity rows open the Contents list; the other facts nest under a topic row.
            if indent != (kind != "identity") or (kind == "identity") == topic_seen:
                _fail()
            for name, value in values.items():
                if name != "statement":
                    ids = sorted(fields[name])
                    pieces = [segments[spans[i][0] - 1].text.encode("utf-8")[spans[i][1]:spans[i][2]].decode("utf-8")
                              for i in ids]
                    if not holds(value, joined(pieces)):
                        _fail()
            low = min(i for found in fields.values() for i in found)
            if kind == "identity":
                group = next(name for name in IDENTITY if name in fields)
                identity_keys.append((IDENTITY.index(group), low, encode_record([kind, values, fields])))
            else:
                nested_keys.setdefault(counters["t"], []).append((low, encode_record([kind, values, fields])))
        elif indent:
            _fail()
        if (heading != _HEADINGS[row_id[0]] or visible_kind != kind or list(values) != list(fields)
                or len(values.get("keywords", ())) != len(fields.get("keywords", ()))):
            _fail()
        identity = json.dumps([row_id[0], kind, values, fields])
        if identity in identities:
            _fail()
        identities.add(identity)
        flat = {name: [i for item in ids for i in item] if name == "keywords" else ids
                for name, ids in fields.items()}
        used.update(i for ids in flat.values() for i in ids)
        reached = tuple(sorted({ordinal_of[i] for ids in flat.values() for i in ids}))
        selection = None
        if version == 1:
            expected = " ".join(f"[§{ordinal}](#speech-s{ordinal})" for ordinal in reached)
        else:
            selection, expected = timecodes.derive(
                fields, ordinal_of, timeline, outcome=row_id[0] in "ok",
                **({"rank": timecodes.FACT_RANK} if row_id[0] == "k" else {}))
        if links != expected:
            _fail()
        rows.append(GuideRow(row_id, kind, fields, values, reached, selection, links))
    if used != spans.keys():
        _fail()
    ordered = [identity_keys, *nested_keys.values()]
    if any(keys != sorted(keys) for keys in ordered):
        _fail()
    if version in (2, 3):
        def statements(group):
            return [(row.kind, [spans[i] for i in row.bindings["statement"]])
                    for row in rows if row.row_id[0] == group]

        if matched_kinds(statements("b"), statements("o"))[1]:
            _fail()
    return EnrichedNote(header, version, visible, segments, spans, tuple(rows))


def read_note(markdown, *, expected_digest=None):
    """Open a base, version-1 or version-2 note; any inconsistency is `media_timeline_invalid`."""
    try:
        return _read(markdown, expected_digest)
    except SpeechWireError:
        raise
    except Exception:  # noqa: BLE001 - nothing malformed may leave as another error (e.g. recursion)
        raise SpeechWireError(_INVALID) from None


def reference_counts(note):
    """Counts that describe the shown timecodes of a version-2 note (no text)."""
    selections = [row.selection for row in note.rows]
    # Version 5 shows timecodes in the Contents rows only; its other items are header records.
    shown = [len(row.selection.shown) if note.version != 5 or row.row_id[0] == "t" else 0 for row in note.rows]
    timeline = [(segment.start_ms, segment.end_ms) for segment in note.segments]
    longest = max((timeline[p.last - 1][1] - timeline[p.first - 1][0]
                   for row in note.rows if note.version != 5 or row.row_id[0] == "t"
                   for p in row.selection.shown), default=0)
    return {"rows": len(selections), "spans": len(note.spans),
            "reached_segments": sum(len(selection.reached) for selection in selections),
            "passages": sum(len(selection.passages) for selection in selections),
            "shown": sum(shown), "max_shown_row": max(shown, default=0), "longest_shown_ms": longest}
