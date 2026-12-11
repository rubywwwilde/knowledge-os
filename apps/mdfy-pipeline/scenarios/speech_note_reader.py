"""Offline reader of a watched-speech note (base, guide version 1, 2, 3 or 5).

Written from SPEC-010 and SPEC-011 alone. From the exported bytes it verifies the header and the
two digests, parses the transcript and the timeline, recovers every span of every field of every
guide row (after joining `guide-more` lines), recomputes the visible timecodes of version 2 by the
four steps of "Visible timecodes" and applies the kind check of "Brief with status". It reports the
size caps with the counts but does not refuse a note over a cap (DEC-010: the caps bind the writer). A note that breaks a rule raises `NoteRefused` with a stable reason.

Needs only PyYAML and the note bytes. No database, network, model or other module code.
`python speech_note_reader.py NOTE.md` prints counts and a verdict, never text.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import statistics
import string
import sys

import yaml

from literal_rule import holds

KINDS = ("agreement", "proposal", "goal", "action", "open_question")
FIELDS = ("statement", "title", "description", "keywords", "attribution", "actor", "due",
          "condition", "scope", "modality", "certainty",
          "force", "target", "value", "amount", "date", "author", "period", "party", "role")
QUALIFIERS = FIELDS[4:11]
# Guide version 3 adds fact rows (`k`) to Contents. This reader applies version 2's rules to every row of such a
# note (structure, kinds, timecodes); the fact-field and literal-value rules belonged to `guide_wire.py` (removed by SPEC-099) and belong to the host.
FACT_KINDS = ("identity", "event", "quantity", "requirement", "target")
FACT_FIELDS = ("title", *FIELDS[11:])
IDENTITY_FIELDS = ("title", "author", "date", "period", "party")
FACT_RANK = ("title", "force", "target", "value", "amount", "date", "author", "period", "party", "role")
LINE_LIMIT = 2048
ESCAPES = str.maketrans({c: f"\\u{ord(c):04x}" for c in "-<>&"})
PUNCTUATION = set(string.punctuation + "·")
PASSAGE_GAP_MS = 20_000
PASSAGE_SPAN_MS = 120_000
MAX_SHOWN = 3
GUIDE_OPEN, GUIDE_CLOSE = "<!--mdfy-speech-guide-->", "<!--mdfy-speech-guide-end-->"
APPENDIX_OPEN = "<!-- mdfy-speech-timeline-v1"
INT = r"(?:0|[1-9][0-9]*)"
LINK_V1 = re.compile(r"\[§([1-9][0-9]*)\]\(#speech-s([1-9][0-9]*)\)")
STAMP = r"(0|[1-9][0-9]*):([0-5][0-9]):([0-5][0-9])"
TOKEN_V2 = re.compile(r"\[" + STAMP + "–" + STAMP + r"\]\(#speech-s([1-9][0-9]*)\)")
TOKENS_V1_TAIL = re.compile(r"^(.*?) (\[§[1-9][0-9]*\]\(#speech-s[1-9][0-9]*\)(?: \[§[1-9][0-9]*\]\(#speech-s[1-9][0-9]*\))*)$")
_T2 = (r"\[(?:0|[1-9][0-9]*):[0-5][0-9]:[0-5][0-9]–(?:0|[1-9][0-9]*):[0-5][0-9]:[0-5][0-9]"
       r"\]\(#speech-s[1-9][0-9]*\)")
TOKENS_V2_TAIL = re.compile(r"^(.*?) (" + _T2 + "(?: " + _T2 + ")*)$")


class NoteRefused(ValueError):
    """The note breaks a rule. `reason` is a stable lowercase token; `detail` is counts only."""

    def __init__(self, reason, detail=""):
        super().__init__(reason if not detail else f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def need(valid, reason, detail=""):
    if not valid:
        raise NoteRefused(reason, detail)


def integer(value):
    return type(value) is int


def encode_record(record):
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).translate(ESCAPES)


def stamp_ms(ms):
    return f"{ms // 3600000}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def stamp_s(seconds):
    return f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def entity_encode(text):
    return "".join(f"&#{ord(c)};" if c in PUNCTUATION else c for c in text)


def entity_decode(encoded, reason):
    def one(match):
        char = chr(int(match[1]))
        need(char in PUNCTUATION and match[1] == str(ord(char)), reason, "noncanonical entity")
        return char

    need(not any(c in PUNCTUATION for c in re.sub(r"&#[0-9]+;", "", encoded)), reason,
         "unescaped punctuation")
    return re.sub(r"&#([0-9]+);", one, encoded)


def caps(transcript_bytes):
    """SPEC-011 'Size follows the transcript': (Brief cap, Contents cap)."""
    return min(12, 2 + transcript_bytes // 1000), min(24, 2 + transcript_bytes // 500)


# ---------------------------------------------------------------------------------- selection


def passages_of(reached, timeline):
    """Step 2. `reached` ascending ordinals; timeline[n] = (start_ms, end_ms). -> list of dicts."""
    result = []
    for n in reached:
        start, end = timeline[n][:2]
        if result:
            last = result[-1]
            gap = start - timeline[last["last_reached"]][1]
            need(gap >= 0, "invalid_speech_timeline", "negative gap")
            if gap <= PASSAGE_GAP_MS and end - timeline[last["first"]][0] <= PASSAGE_SPAN_MS:
                last["last"] = last["last_reached"] = n
                continue
        result.append({"first": n, "last": n, "last_reached": n})
    for p in result:
        p["start_ms"], p["end_ms"] = timeline[p["first"]][0], timeline[p["last"]][1]
    return result


def select_passages(row, spans, timeline):
    """Steps 1-3 for one parsed row. Returns (reached, passages, chosen_indexes_ascending)."""
    segment_of = {i: spans[i]["segment"] for i in spans}
    by_field = {}
    for name, ids in row["evidence"].items():
        by_field[name] = sorted({i for group in ids for i in group} if name == "keywords" else set(ids))
    reached = sorted({segment_of[i] for ids in by_field.values() for i in ids})
    passages = passages_of(reached, timeline)
    where = {}
    for index, p in enumerate(passages):
        for n in reached:
            if p["first"] <= n <= p["last"]:
                where[n] = index
    if row["section"] == "fact":
        primary_name = "statement" if "statement" in by_field else next(n for n in IDENTITY_FIELDS if n in by_field)
    else:
        primary_name = "description" if row["section"] == "contents" else "statement"
    primary = by_field[primary_name]
    owned = {}
    for i in primary:
        owned.setdefault(where[segment_of[i]], set()).add(i)
    chosen = []

    def add(index):
        if index is not None and index not in chosen and len(chosen) < MAX_SHOWN:
            chosen.append(index)

    if owned:
        add(max(owned, key=lambda k: (len(owned[k]), -k)))            # (i)
        add(max(owned))                                              # (ii)
        if row["section"] in ("outcomes", "fact"):                   # (iii)
            for name in (("actor", "due", "condition", "scope", "attribution") if row["section"] == "outcomes"
                         else [n for n in FACT_RANK if n != primary_name]):
                if name in by_field:
                    add(where[segment_of[by_field[name][0]]])
        add(min(owned))                                              # (iv)
    return reached, passages, sorted(chosen), {k: len(v) for k, v in owned.items()}


def render_timecodes(passages, chosen, timeline):
    out = []
    for index in chosen:
        p = passages[index]
        low = timeline[p["first"]][0] // 1000
        high = -(-timeline[p["last"]][1] // 1000)
        out.append(f"[{stamp_s(low)}–{stamp_s(high)}](#speech-s{p['first']})")
    return out


# ---------------------------------------------------------------------------------- parsing


def split_note(raw):
    need(isinstance(raw, bytes), "invalid_structure", "bytes required")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise NoteRefused("invalid_structure", "not UTF-8") from None
    need(text.startswith("---\n") and "\r" not in text and text.endswith("\n")
         and not text.endswith("\n\n"), "invalid_structure", "framing or newline")
    need("\n---\n\n" in text, "invalid_structure", "header separator")
    block, body = text[4:].split("\n---\n\n", 1)
    try:
        header = yaml.safe_load(block)
    except yaml.YAMLError:
        raise NoteRefused("invalid_note_header", "yaml") from None
    need(isinstance(header, dict), "invalid_note_header", "not a mapping")
    return header, body


def read_header(header):
    need(header.get("kind") == "media", "invalid_note_header", "kind")
    need(integer(header.get("speech_timeline_version")) and header["speech_timeline_version"] == 1,
         "invalid_note_header", "timeline version")
    for key in ("duration_ms", "audio_stream"):
        need(integer(header.get(key)) and header[key] >= 0, "invalid_note_header", key)
    for key in ("transcript_sha256", "timeline_sha256", "sha256"):
        need(isinstance(header.get(key), str) and re.fullmatch(r"[0-9a-f]{64}", header[key]),
             "invalid_note_header", key)
    need(header.get("media_kind") in ("audio", "video"), "invalid_note_header", "media_kind")
    if "speech_seam_cuts" in header:
        # SPEC-010 amendment 1: the seams the transcript was cut at, as row-label clocks in time order.
        cuts = header["speech_seam_cuts"]
        need(isinstance(cuts, list) and 1 <= len(cuts) <= 4095, "invalid_note_header", "seam cuts list")
        previous = 1
        for label in cuts:
            found = isinstance(label, str) and re.fullmatch(r"(0|[1-9][0-9]*):([0-5][0-9]):([0-5][0-9])\.([0-9]{3})", label)
            need(found, "invalid_note_header", "seam cut label")
            value = ((int(found[1]) * 60 + int(found[2])) * 60 + int(found[3])) * 1000 + int(found[4])
            need(stamp_ms(value) == label and previous <= value <= header["duration_ms"],
                 "invalid_note_header", "seam cut value")
            previous = value
    if "speech_guide_version" in header:
        version = header["speech_guide_version"]
        need(integer(version) and version in (1, 2, 3, 5), "invalid_note_header", "guide version value")
        need(isinstance(header.get("enriched_by"), str) and header["enriched_by"],
             "invalid_note_header", "enriched_by missing")
        return version
    need("enriched_by" not in header, "invalid_note_header", "enriched_by without guide version")
    return None


def parse_body(body, version):
    lines = body.split("\n")
    need(lines[-1] == "" and lines[-2] == "-->", "invalid_structure", "appendix close")
    lines = lines[:-2]
    position = 0
    guide_lines = None
    if version is not None:
        need(lines[0] == GUIDE_OPEN and GUIDE_CLOSE in lines, "invalid_structure", "guide markers")
        stop = lines.index(GUIDE_CLOSE)
        need(lines[1] == "" and lines[stop - 1] == "" and lines[stop + 1] == "", "invalid_structure",
             "guide blank lines")
        guide_lines = lines[2:stop]
        position = stop + 2
    else:
        need(GUIDE_OPEN not in lines and GUIDE_CLOSE not in lines, "invalid_note_header",
             "guide present without guide version")
    need(lines[position:position + 2] == ["## Time Contents", ""], "invalid_structure", "time contents")
    position += 2
    tc_start = position
    while lines[position] != "":
        position += 1
    time_contents = lines[tc_start:position]
    need(lines[position:position + 3] == ["", "## Transcript", ""], "invalid_structure", "transcript")
    position += 3
    rows_start = position
    while lines[position] != "":
        position += 1
    transcript_rows = lines[rows_start:position]
    need(lines[position + 1] == APPENDIX_OPEN, "invalid_structure", "appendix open")
    appendix = lines[position + 2:]
    need(transcript_rows and time_contents, "invalid_structure", "empty list")
    return guide_lines, time_contents, transcript_rows, appendix


def read_transcript(rows, timeline):
    texts = []
    for n, (line, (start, _end, _sb, _eb)) in enumerate(zip(rows, timeline[1:], strict=True), 1):
        prefix = f'- <a id="speech-s{n}"></a>[{stamp_ms(start)}](#speech-s{n}) '
        need(line.startswith(prefix), "invalid_speech_timeline", "transcript row label or anchor")
        encoded = line[len(prefix):]
        text = entity_decode(encoded, "invalid_speech_timeline")
        need(text and " ".join(text.split()) == text and entity_encode(text) == encoded
             and not any(ord(c) < 32 or c == "\x7f" for c in text), "invalid_speech_timeline",
             "segment text form")
        texts.append(text)
    return texts


def read_timeline(lines, header, count_hint):
    timeline = [None]
    rows = []
    for line in lines:
        match = re.fullmatch(rf"s({INT}) ({INT}) ({INT}) ({INT}) ({INT})", line)
        need(match is not None, "invalid_speech_timeline", "timeline row syntax")
        n, a, b, c, d = map(int, match.groups())
        need(n == len(timeline), "invalid_speech_timeline", "timeline ordinal")
        timeline.append((a, b, c, d))
        rows.append(line)
    need(len(timeline) - 1 == count_hint, "invalid_speech_timeline", "row count")
    previous_end = 0
    byte = 0
    for n in range(1, len(timeline)):
        a, b, c, d = timeline[n]
        need(a < b and a >= previous_end and b <= header["duration_ms"], "invalid_speech_timeline",
             "time order or bound")
        need(c == byte and d > c, "invalid_speech_timeline", "byte ranges")
        previous_end, byte = b, d + 1
    digest = sha256(("".join(r + "\n" for r in rows)
                     + f"{header['duration_ms']} {header['audio_stream']}\n").encode()).hexdigest()
    need(digest == header["timeline_sha256"], "timeline_digest")
    return timeline


def bucket_check(time_contents, timeline):
    first = {}
    for n in range(1, len(timeline)):
        first.setdefault(timeline[n][0] // 300000, n)
    expected = [f"- [{stamp_ms(bucket * 300000)}](#speech-s{n})" for bucket, n in sorted(first.items())]
    need(time_contents == expected, "invalid_speech_timeline", "time contents buckets")


def read_records(lines):
    def unique(pairs):
        result = dict(pairs)
        need(len(pairs) == len(result), "noncanonical_record", "repeated key")
        return result

    out = []
    for line in lines:
        need(len(line.encode()) <= LINE_LIMIT and all(ord(c) >= 32 and c != "\x7f" for c in line),
             "noncanonical_record", "line bound or control")
        try:
            row = json.loads(line, object_pairs_hook=unique)
        except json.JSONDecodeError:
            raise NoteRefused("noncanonical_record", "json") from None
        need(isinstance(row, list) and row and encode_record(row) == line, "noncanonical_record",
             "canonical JSON")
        out.append(row)
    return out


def read_spans(records, texts_bytes):
    spans = {}
    position = 0
    last = (0, -1, -1)
    while position < len(records) and records[position][0] == "span":
        row = records[position]
        position += 1
        need(len(row) == 5 and all(integer(x) for x in row[1:]), "invalid_span", "arity or type")
        _, ident, n, start, end = row
        need(ident == len(spans) + 1 and 1 <= n <= len(texts_bytes), "invalid_span", "id or segment")
        data = texts_bytes[n - 1]
        need(0 <= start < end <= len(data), "invalid_span", "range outside segment")
        need((n, start, end) > last, "invalid_span", "order or duplicate")
        need(start == 0 or (data[start] & 0xC0) != 0x80, "invalid_span", "UTF-8 alignment")
        need(end == len(data) or (data[end] & 0xC0) != 0x80, "invalid_span", "UTF-8 alignment")
        spans[ident] = {"id": ident, "segment": n, "start": start, "end": end}
        last = (n, start, end)
    return position, spans


ITEM_ORDER = {
    "summary_points": ("id", "kind", "statement", "anchors"),
    "topics": ("id", "title", "description", "keywords", "anchors"),
    "facts": ("id", "kind", "topic", "statement", "title", *FIELDS[11:], "anchors"),
    "outcomes": ("id", "kind", "statement", *QUALIFIERS, "anchors"),
}
SECTION = {"summary_points": "brief", "topics": "contents", "facts": "fact", "outcomes": "outcomes"}
LETTER = {"summary_points": "b", "topics": "t", "facts": "k", "outcomes": "o"}
ANCHOR = re.compile(r"speech-s([1-9][0-9]*)\.\.speech-s([1-9][0-9]*)")
DATE_FIELDS = ("date", "period", "due")


def read_topic_rows(lines):
    """Guide version 5: `## Contents` and one row per topic, its title and its timecodes."""
    need(lines[:2] == ["## Contents", ""], "invalid_structure", "guide heading")
    rows = []
    position = 2
    while position < len(lines) and lines[position]:
        number = len(rows) + 1
        marker = f" <!--mdfy-speech-t{number}-->"
        line = lines[position]
        need(line.startswith("- ") and line.endswith(marker), "invalid_structure", "guide row")
        match = TOKENS_V2_TAIL.match(line[2:-len(marker)])
        need(match is not None, "missing_or_malformed_references", f"row t{number} lacks timecodes")
        rows.append({"id": f"t{number}", "title": plain(match[1]), "timecodes": re.findall(_T2, match[2])})
        position += 1
    need(rows and lines[position:] == [""], "invalid_structure", "empty list, extra guide lines or missing blank line")
    return rows


def flat(value):
    return isinstance(value, str) and bool(value) and " ".join(value.split()) == value and all(
        ord(c) >= 32 and c != "\x7f" for c in value)


def item_rows(header, topics, segment_count):
    """Guide version 5: the rows built from the header items, in header order (`b`, `t`, `k`, `o`)."""
    rows = []
    for name, order in ITEM_ORDER.items():
        items = header.get(name, [])
        need(isinstance(items, list) and (items or name not in header), "invalid_note_header", f"{name} list")
        for number, item in enumerate(items, 1):
            need(isinstance(item, dict) and {"id", "anchors"} <= set(item)
                 and list(item) == [key for key in order if key in item], "invalid_note_header", f"{name} item keys")
            need(item["id"] == f"{LETTER[name]}{number}", "invalid_note_header", f"{name} item identifier")
            values = {key: value for key, value in item.items() if key not in ("id", "kind", "topic", "anchors")}
            for key, value in values.items():
                need(all(flat(word) for word in value) and value if key == "keywords" and isinstance(value, list)
                     else flat(value), "invalid_note_header", f"{name} item value")
            kind = item.get("kind")
            if name == "summary_points":
                need(kind is None and "kind" not in item or kind in KINDS, "invalid_note_header", "summary point kind")
            elif name == "outcomes":
                need(kind in KINDS, "invalid_note_header", "outcome kind")
            elif name == "facts":
                need(kind in FACT_KINDS and ("topic" in item) == (kind != "identity"), "invalid_note_header",
                     "fact kind or topic")
            anchors = item["anchors"]
            need(isinstance(anchors, list) and anchors, "invalid_note_header", "empty anchors")
            ends = []
            for anchor in anchors:
                found = isinstance(anchor, str) and ANCHOR.fullmatch(anchor)
                need(found and int(found[1]) <= int(found[2]) <= segment_count, "invalid_note_header",
                     "anchor form or segment")
                ends.append((int(found[1]), int(found[2])))
            need(ends == sorted(set(ends)), "invalid_note_header", "anchor order or repeat")
            rows.append({"id": item["id"], "section": SECTION[name], "kind": kind, "visible": values,
                         "tokens": anchors, "item": item})
    topic_ids = [row["id"] for row in rows if row["section"] == "contents"]
    need(topic_ids == [row["id"] for row in topics]
         and [r["visible"]["title"] for r in rows if r["section"] == "contents"] == [t["title"] for t in topics],
         "invalid_structure", "Contents rows differ from the header topics")
    for row in rows:
        if row["section"] == "contents":
            row["timecodes"] = topics[int(row["id"][1:]) - 1]["timecodes"]
        elif row["section"] == "fact":
            need(row["item"].get("topic") is None or row["item"]["topic"] in topic_ids, "invalid_note_header",
                 "fact topic")
            names = set(row["visible"])
            if row["kind"] == "identity":
                main = names & set(IDENTITY_FIELDS)
                need(len(main) == 1 and names - main <= ({"role"} if "party" in main else set()),
                     "invalid_note_header", "identity fields")
            else:
                required = {"statement", *{"event": ("date",), "quantity": ("amount",),
                                           "requirement": ("force",), "target": ("target",)}[row["kind"]]}
                optional = {"requirement": {"date"}, "target": {"value"}}.get(row["kind"], set())
                need(required <= names <= required | optional, "invalid_note_header", "fact fields")
    return rows


def check_items(note):
    """Guide version 5: the facts' values hold literally in their spans, the order of the facts, the derived dates."""
    spans, texts = note["spans"], note["segments"]
    header = note["header"]
    identity_keys, nested_keys, last = [], {}, 0

    def piece(span_id):
        span = spans[span_id]
        return texts[span["segment"] - 1].encode()[span["start"]:span["end"]].decode()

    for row in note["rows"]:
        if row["section"] != "fact":
            continue
        for name, value in row["visible"].items():
            if name != "statement":
                need(holds(value, " ".join(piece(i) for i in sorted(row["evidence"][name]))), "value_not_literal",
                     f"row {row['id']}")
        low = min(i for ids in row["evidence"].values() for i in ids)
        key = encode_record([row["kind"], row["visible"], row["evidence"]])
        if row["kind"] == "identity":
            need(last == 0, "fact_order", "identity after a content fact")
            group = next(n for n in IDENTITY_FIELDS if n in row["visible"])
            identity_keys.append((IDENTITY_FIELDS.index(group), low, key))
        else:
            number = int(row["item"]["topic"][1:])
            need(number >= last, "fact_order", "topic order")
            last = number
            nested_keys.setdefault(number, []).append((low, key))
    need(all(keys == sorted(keys) for keys in [identity_keys, *nested_keys.values()]), "fact_order", "row order")
    found = {}
    for row in note["rows"]:
        if row["section"] in ("fact", "outcomes"):
            for name in DATE_FIELDS:
                if name in row["item"]:
                    carriers = found.setdefault(" ".join(row["item"][name].split()), [])
                    if row["item"] not in carriers:
                        carriers.append(row["item"])
    expected = [{"id": f"d{n}", "date": literal, "items": [i["id"] for i in carriers],
                 "anchors": sorted({a for i in carriers for a in i["anchors"]},
                                   key=lambda a: tuple(int(x) for x in re.findall(r"[0-9]+", a)))}
                for n, (literal, carriers) in enumerate(found.items(), 1)]
    need(header.get("dates", []) == expected, "dates_differ", f"{len(expected)} expected")


def read_guide_visible(lines, version):
    if version == 5:
        return read_topic_rows(lines)
    rows = []
    position = 0
    counts = Counter()
    for heading, letter, section in (("Brief", "b", "brief"), ("Contents", "t", "contents"),
                                     ("Outcomes", "o", "outcomes")):
        if heading == "Outcomes" and position == len(lines):
            break
        need(lines[position:position + 2] == [f"## {heading}", ""], "invalid_structure",
             "guide heading")
        position += 2
        count = 0
        while position < len(lines) and lines[position]:
            count += 1
            line = lines[position]
            position += 1
            fact = version == 3 and heading == "Contents" and re.search(r" <!--mdfy-speech-k[1-9][0-9]*-->$", line)
            if fact:
                counts["k"] += 1
                ident = f"k{counts['k']}"
            else:
                counts["t" if heading == "Contents" else letter] += 1
                ident = f"{letter}{counts['t' if heading == 'Contents' else letter]}"
            marker = f" <!--mdfy-speech-{ident}-->"
            indent = "  " if fact and not re.match(r"- \*\*identity\*\* ", line.lstrip()) else ""
            need(line.startswith(indent + "- ") and line.endswith(marker), "invalid_structure", "guide row")
            value = line[len(indent) + 2:-len(marker)]
            tail = TOKENS_V2_TAIL if version in (2, 3) else TOKENS_V1_TAIL
            match = tail.match(value)
            need(match is not None, "missing_or_malformed_references",
                 f"row {ident} lacks references of version {version}")
            tokens = re.findall(_T2 if version in (2, 3) else r"\[§[1-9][0-9]*\]\(#speech-s[1-9][0-9]*\)",
                                match[2])
            rows.append({"id": ident, "section": "fact" if fact else section, "text": match[1], "tokens": tokens,
                         **(fact_visible(match[1]) if fact else visible_fields(match[1], section))})
        need(count and lines[position:position + 1] == [""], "invalid_structure",
             "empty list or missing blank line")
        position += 1
    need(position == len(lines), "invalid_structure", "extra guide lines")
    return rows


def fact_visible(text):
    """The kind and the decoded visible fields of a fact row, in visible order (structure only)."""
    first, *parts = text.split(" · ")
    token = re.match(r"\*\*([a-z_]+)\*\* ", first)
    need(token and token[1] in FACT_KINDS, "invalid_structure", "fact kind token")
    kind, fields = token[1], {}
    rest = first[token.end():]
    labelled = [rest, *parts] if kind == "identity" else parts
    if kind != "identity":
        fields["statement"] = plain(rest)
    order = -1
    for part in labelled:
        label, equals, value = part.partition("=")
        name = label.lower()
        need(equals and label == name.capitalize() and name in FACT_FIELDS and FACT_FIELDS.index(name) > order,
             "invalid_structure", "fact label or order")
        order = FACT_FIELDS.index(name)
        fields[name] = plain(value)
    return {"kind": kind, "visible": fields}


def plain(encoded):
    value = entity_decode(encoded, "invalid_structure")
    need(value and " ".join(value.split()) == value, "invalid_structure", "untrimmed or empty value")
    return value


def visible_fields(text, section):
    kind = None
    fields = {}
    if section == "contents":
        parts = text.split(" · ")
        need(len(parts) in (2, 3), "invalid_structure", "topic fields")
        fields = {"title": plain(parts[0]), "description": plain(parts[1])}
        if len(parts) == 3:
            cuts = [m for m in re.finditer(r"&#[0-9]+;|; ", parts[2]) if m[0] == "; "]
            starts = [0, *(m.end() for m in cuts)]
            ends = [*(m.start() for m in cuts), len(parts[2])]
            fields["keywords"] = [plain(parts[2][a:b]) for a, b in zip(starts, ends, strict=True)]
        return {"kind": None, "visible": fields}
    statement, *qualifiers = text.split(" · ")
    token = re.match(r"\*\*([a-z_]+)\*\* ", statement)
    if token:
        need(token[1] in KINDS, "invalid_structure", "kind token")
        kind = token[1]
        statement = statement[token.end():]
    fields["statement"] = plain(statement)
    for qualifier in qualifiers:
        label, equals, value = qualifier.partition("=")
        name = label.lower()
        need(section == "outcomes" and equals and label == name.capitalize() and name in QUALIFIERS
             and name not in fields, "invalid_structure", "qualifier")
        fields[name] = plain(value)
    need(list(fields) == [k for k in FIELDS if k in fields], "invalid_structure", "qualifier order")
    return {"kind": kind, "visible": fields}


def read_bindings(records, position, rows, spans):
    """Guide and guide-more records in visible row order. Fills row['evidence'], row['record_kind']."""
    def ids_ok(ids):
        need(isinstance(ids, list) and ids and all(integer(i) and i in spans for i in ids)
             and sorted(set(ids)) == ids, "invalid_guide_record", "dangling or noncanonical ids")
        return ids

    for row in rows:
        need(position < len(records), "invalid_guide_record", "missing guide record")
        record = records[position]
        position += 1
        need(len(record) == 4 and record[0] == "guide" and record[1] == row["id"]
             and isinstance(record[3], dict), "invalid_guide_record", "order or shape")
        kind, fields = record[2], record[3]
        need(kind is None or kind in KINDS or (row["section"] == "fact" and kind in FACT_KINDS),
             "invalid_guide_record", "kind value")
        if not fields:
            fields = {}
            prior, prior_line = None, None
            while position < len(records) and records[position][0] == "guide-more":
                line = records[position]
                need(len(line) == 5 and line[1] == row["id"] and line[2] in row["visible"],
                     "invalid_guide_record", "continuation target")
                _, _, field, ordinal, ids = line
                position += 1
                ids_ok(ids)
                if field == "keywords":
                    need(integer(ordinal) and 1 <= ordinal <= len(row["visible"]["keywords"]),
                         "invalid_guide_record", "keyword ordinal")
                    groups = fields.setdefault("keywords", [[] for _ in row["visible"]["keywords"]])
                    target = groups[ordinal - 1]
                else:
                    need(ordinal is None, "invalid_guide_record", "ordinal on plain field")
                    target = fields.setdefault(field, [])
                order = (FIELDS.index(field), ordinal or 0)
                need(prior is None or order >= prior, "invalid_guide_record", "continuation order")
                if order == prior:
                    need(target[-1] < ids[0] and len(encode_record(
                        [*prior_line[:-1], prior_line[-1] + ids[:1]]).encode()) > LINE_LIMIT,
                        "invalid_guide_record", "nonmaximal continuation")
                target.extend(ids)
                prior, prior_line = order, line
            need(fields and len(encode_record(["guide", row["id"], kind, fields]).encode()) > LINE_LIMIT,
                 "invalid_guide_record", "unnecessary or empty continuation")
        need(list(fields) == list(row["visible"]), "invalid_guide_record",
             "fields differ from the visible row")
        for name, value in fields.items():
            if name == "keywords":
                need(isinstance(value, list) and len(value) == len(row["visible"]["keywords"]),
                     "invalid_guide_record", "keyword cardinality")
                for group in value:
                    ids_ok(group)
            else:
                ids_ok(value)
        row["evidence"] = fields
        row["record_kind"] = kind
    need(position == len(records), "invalid_guide_record", "trailing records")


# ---------------------------------------------------------------------------------- the reader


def read_speech_note(raw):
    """Verify and recover a note. Returns a dict; raises NoteRefused."""
    try:
        return _read(raw)
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, NoteRefused):
            raise
        raise NoteRefused("invalid_structure", type(exc).__name__) from None


def _read(raw):
    header, body = split_note(raw)
    version = read_header(header)
    guide_lines, time_contents, transcript_rows, appendix = parse_body(body, version)
    timeline_count = len(transcript_rows)
    timeline_lines = appendix[:timeline_count]
    timeline = read_timeline(timeline_lines, header, timeline_count)
    texts = read_transcript(transcript_rows, timeline)
    data = [t.encode() for t in texts]
    transcript = b"\n".join(data)
    need(sha256(transcript).hexdigest() == header["transcript_sha256"], "transcript_digest")
    need(all(timeline[n][3] - timeline[n][2] == len(data[n - 1]) for n in range(1, len(timeline)))
         and timeline[-1][3] == len(transcript), "invalid_speech_timeline", "ranges vs text")
    bucket_check(time_contents, timeline)
    records = read_records(appendix[timeline_count:])
    result = {"header": header, "guide_version": version, "transcript": transcript,
              "segments": texts, "timeline": timeline, "spans": {}, "rows": [], "size": len(raw),
              "note_sha256": sha256(raw).hexdigest(), "transcript_bytes": len(transcript)}
    if version is None:
        need(not records, "invalid_note_header", "guide records without guide version")
        return result
    rows = read_guide_visible(guide_lines, version)
    position, spans = read_spans(records, data)
    if version == 5:
        rows = item_rows(header, rows, len(data))
        need(len({row["id"] for row in rows}) == len(rows), "duplicate_row")
    read_bindings(records, position, rows, spans)
    result.update(rows=rows, spans=spans)
    used = {i for row in rows for ids in row["evidence"].values()
            for i in ([j for g in ids for j in g] if isinstance(ids[0], list) else ids)}
    need(used == set(spans), "unused_span", f"{len(set(spans) - used)} unused")
    seen = set()
    for row in rows:
        key = encode_record([row["id"][0], row["kind"], row["visible"], row["evidence"]])
        need(key not in seen, "duplicate_row")
        seen.add(key)
    judge(result)
    if version == 5:
        check_items(result)
    return result


def judge(note):
    """Version rules: version 1 visible links, version 2 timecodes, kind check."""
    timeline, spans, version = note["timeline"], note["spans"], note["guide_version"]
    shown_total = []
    for row in note["rows"]:
        reached, passages, chosen, owned = select_passages(row, spans, timeline)
        row.update(reached=reached, passages=passages, chosen=chosen)
        if version == 5:
            found = [f"speech-s{p['first']}..speech-s{p['last']}" for p in passages]
            need(row["tokens"] == found, "anchors_disagree", f"row {row['id']}: {len(row['tokens'])} cited, {len(found)} derived")
            if row["section"] == "contents":
                expected = render_timecodes(passages, chosen, timeline)
                need(row["timecodes"] == expected and 1 <= len(expected) <= MAX_SHOWN, "timecode_mismatch",
                     f"row {row['id']}: label or target differs")
                row["shown"] = [{"first": passages[i]["first"], "start_ms": passages[i]["start_ms"],
                                 "end_ms": passages[i]["end_ms"], "last": passages[i]["last"]} for i in chosen]
            else:
                row["shown"] = []
        elif version == 1:
            expected = [f"[§{n}](#speech-s{n})" for n in reached]
            need(row["tokens"] == expected, "links_disagree",
                 f"row {row['id']}: {len(row['tokens'])} shown, {len(expected)} reached")
            row["shown"] = []
        else:
            expected = render_timecodes(passages, chosen, timeline)
            need(len(row["tokens"]) == len(expected) and 1 <= len(row["tokens"]) <= MAX_SHOWN,
                 "timecode_mismatch", f"row {row['id']}: {len(row['tokens'])} shown, {len(expected)} expected")
            need(row["tokens"] == expected, "timecode_mismatch", f"row {row['id']}: label or target differs")
            row["shown"] = [{"first": passages[i]["first"], "start_ms": passages[i]["start_ms"],
                             "end_ms": passages[i]["end_ms"], "last": passages[i]["last"]}
                            for i in chosen]
        row["shown_count"] = len(row["shown"]) if version == 5 else len(row["tokens"])
        shown_total.append(row["shown_count"])
        need(row["kind"] == row["record_kind"], "invalid_guide_record", "visible kind differs from record")
        if row["section"] == "outcomes":
            need(row["kind"] in KINDS, "invalid_guide_record", "outcome without kind")
        if row["section"] == "contents":
            need(row["kind"] is None, "invalid_guide_record", "kind on topic")
        if row["section"] == "fact":
            need(row["kind"] in FACT_KINDS, "invalid_guide_record", "fact row without a fact kind")
        if row["section"] == "brief":
            need(list(row["evidence"]) == ["statement"], "invalid_guide_record", "brief holds only statement")
    if version == 1:
        need(all(r["kind"] is None for r in note["rows"] if r["section"] == "brief"), "invalid_note_header",
             "typed Brief row under guide version 1")
        return
    outcomes = [r for r in note["rows"] if r["section"] == "outcomes"]
    unmatched = 0
    for row in note["rows"]:
        if row["section"] == "brief" and row["kind"]:
            mine = [spans[i] for i in row["evidence"]["statement"]]
            ok = any(o["kind"] == row["kind"] and any(
                a["segment"] == b["segment"] and a["start"] < b["end"] and b["start"] < a["end"]
                for a in mine for i in o["evidence"]["statement"] for b in [spans[i]])
                for o in outcomes)
            unmatched += not ok
    need(unmatched == 0, "kind_unmatched", f"{unmatched} typed Brief rows without a matching outcome")
    # The caps bind the writer and are measured at acceptance (DEC-010); a reader does not refuse
    # a note over a cap. `counts` reports them as `caps` and `caps_ok`.


# ---------------------------------------------------------------------------------- reporting


def guide_region(raw):
    """Bytes from the guide opening line to the end of the guide closing line (0 if no guide)."""
    start = raw.find(GUIDE_OPEN.encode() + b"\n")
    stop = raw.find(GUIDE_CLOSE.encode() + b"\n")
    return 0 if start < 0 or stop < 0 else stop + len(GUIDE_CLOSE) + 1 - start


def guide_region_without_links(raw):
    start = raw.find(GUIDE_OPEN.encode() + b"\n")
    if start < 0:
        return 0
    stop = raw.find(GUIDE_CLOSE.encode() + b"\n")
    text = raw[start:stop + len(GUIDE_CLOSE) + 1].decode()
    text = re.sub(r" \[§[1-9][0-9]*\]\(#speech-s[1-9][0-9]*\)", "", text)
    text = re.sub(r" " + _T2, "", text)
    return len(text.encode())


def counts(note, raw=None):
    """Counts only, in the vocabulary of SPEECH_REFERENCES_SELECTED plus sizes."""
    rows = note["rows"]
    out = {"guide_version": note["guide_version"], "segments": len(note["segments"]),
           "transcript_bytes": note["transcript_bytes"], "note_bytes": note["size"],
           "duration_ms": note["header"]["duration_ms"]}
    if not rows:
        return out
    by = Counter(r["section"] for r in rows)
    shown = [r["shown_count"] for r in rows]
    out.update(rows=len(rows), brief=by["brief"], contents=by["contents"], outcomes=by["outcomes"],
               typed_brief=sum(1 for r in rows if r["section"] == "brief" and r["kind"]),
               spans=len(note["spans"]), reached_segments=sum(len(r["reached"]) for r in rows),
               distinct_reached_segments=len({n for r in rows for n in r["reached"]}),
               passages=sum(len(r["passages"]) for r in rows), shown=sum(shown),
               shown_median_per_row=statistics.median(shown), max_shown_row=max(shown),
               kinds=dict(Counter(r["kind"] for r in rows if r["kind"])))
    if note["guide_version"] in (2, 3, 5):
        spans_ms = [s["end_ms"] - s["start_ms"] for r in rows for s in r["shown"]]
        out["longest_shown_ms"] = max(spans_ms)
        out["longest_shown_label_s"] = max(
            -(-s["end_ms"] // 1000) - s["start_ms"] // 1000 for r in rows for s in r["shown"])
        cap = caps(note["transcript_bytes"])
        out["caps"] = dict(zip(("brief", "contents"), cap))
        out["caps_ok"] = by["brief"] <= cap[0] and by["contents"] <= cap[1]
    else:
        out["longest_shown_ms"] = None
        out["visible_links_total"] = sum(shown)
    if raw is not None:
        out["guide_region_bytes"] = guide_region(raw)
        out["guide_region_without_links_bytes"] = guide_region_without_links(raw)
    return out


def resolve(note, span_id):
    """The span's exact transcript bytes (as text) and the enclosing playback interval."""
    span = note["spans"][span_id]
    data = note["segments"][span["segment"] - 1].encode()
    start, end, *_ = note["timeline"][span["segment"]]
    return data[span["start"]:span["end"]].decode(), start, end


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("note", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    raw = args.note.read_bytes()
    try:
        note = read_speech_note(raw)
    except NoteRefused as exc:
        print(json.dumps({"verdict": "refused", "reason": exc.reason, "detail": exc.detail}))
        return 1
    report = {"verdict": "read", **counts(note, raw)}
    print(json.dumps(report, indent=None if args.json else 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
