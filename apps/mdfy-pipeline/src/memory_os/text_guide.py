"""Ground and publish the compact v3 guide and evidence index for native text."""

import re
from bisect import bisect_right
from collections import Counter, defaultdict
from hashlib import sha256

from . import facts as header_facts
from . import header_items
from .compact_index import KINDS, QUALIFIERS, checked_record, encode_record, fragment_records, guide_records
from .compact_wire import prefix_for, render_wire, value
from .converters.text import _frontmatter_end
from .section_evidence import _LABELS, _text
from .section_map import MAX_SECTIONS
from .section_windows import SectionMapError, SectionSource, markdown_blocks


_CLOCK = r"(?:[0-9]{1,3}:)?[0-9]{1,3}:[0-5][0-9](?:[.,][0-9]{1,3})?"
_LEADING_CLOCK = re.compile(rf"^(?:\[(?P<bracket>{_CLOCK})\]|(?P<bare>{_CLOCK})(?=\s|$))[ \t]*")
_SPEAKER = re.compile(r"(?P<name>[^\W\d_][^:*\n]{0,63}?)(?:\*\*|__)?:(?:\*\*|__)?(?=\s|$)")
_UNKNOWN_SPEAKER = re.compile(r"\[[^]\n]+\]:")
_BOLD = re.compile(r"(?:\*\*|__)")
_CREDIT_LABEL = re.compile("|".join(_LABELS.values()), re.IGNORECASE)
_SPEAKER_WORD = re.compile(r"[^\W\d_][^\W_]*(?:[-’'][^\W_]+)*")
_PROSE_LABELS = {"abstract", "answer", "author", "background", "conclusion", "date", "example",
                 "figure", "footer", "header", "important", "note", "objective", "question",
                 "references", "remark", "source", "speaker unknown", "summary", "table", "title",
                 "open question", "unknown", "warning"}
_CATALOG_FIELDS = ("doc_type", "topic", "summary", "tags", "people", "organizations", "places",
                   "enriched_by", "summary_method")


def _speaker(text, explicit):
    match = _SPEAKER.match(text)
    if not match:
        return False, None
    name = match["name"]
    if name != name.strip() or name.casefold() in _PROSE_LABELS or _CREDIT_LABEL.fullmatch(name):
        return True, None
    words = name.split()
    if (len(words) > 4
            or not all(_SPEAKER_WORD.fullmatch(word) for word in words if not word.isdecimal())):
        return True, None
    if not explicit and not all(word[0].isupper() or not word[0].islower()
                                or word in {"de", "da", "van", "von"} for word in words):
        return True, None
    return True, name


def _line_cues(line, follows_clock):
    text = line.lstrip(" \t")
    at = len(line) - len(text)
    bold = _BOLD.match(text)
    if bold:
        at += bold.end()
    clock = _LEADING_CLOCK.match(line[at:])
    clock_span = None
    if clock:
        key = "bracket" if clock["bracket"] else "bare"
        clock_span = at + clock.start(key), at + clock.end(key)
        at += clock.end()
        text = line[at:]
        decoration = _BOLD.match(text)
        if decoration:
            at += decoration.end()
            at += len(line[at:]) - len(line[at:].lstrip(" \t"))
    text = line[at:]
    labeled, label = _speaker(text, explicit=bool(clock or bold or follows_clock))
    speaker_span = (at, at + len(label)) if label else None
    return clock_span, speaker_span, labeled or bool(clock or _UNKNOWN_SPEAKER.match(text)), bool(clock and not text)


def _physical_cues(body, starts, eligible_end):
    """Recognize explicit transcript labels in prose and carry them through continuations."""
    cues = defaultdict(set)
    lines = body.split("\n")
    offsets = [0]
    for line in lines[:-1]:
        offsets.append(offsets[-1] + len(line.encode("utf-8")) + 1)
    attributed_lines = {}
    follows_clock = False
    previous_run_end = None
    for block in markdown_blocks(body):
        if block.type != "paragraph_open":
            follows_clock = False
            continue
        # A bare new paragraph can introduce unknown speech. Only the
        # authored lines of a single paragraph establish a continuation.
        speaker = None
        first, last = block.map
        for line_number in range(first, last):
            line = lines[line_number]
            start = offsets[line_number]
            run_end = eligible_end(start)
            if run_end != previous_run_end:
                speaker = None
                follows_clock = False
            previous_run_end = run_end
            if run_end is None:
                continue
            line_end = offsets[line_number + 1] - 1 if line_number + 1 < len(offsets) else start + len(line.encode())
            if run_end < line_end:
                # An inline placement ends the eligible prefix of this physical line.
                line = line.encode()[:run_end - start].decode()
            number = bisect_right(starts, start)
            clock, label, new_turn, follows_clock = _line_cues(line, follows_clock)

            def coordinates(bounds):
                lo, hi = bounds
                return number, start + len(line[:lo].encode("utf-8")), start + len(line[:hi].encode("utf-8"))

            if clock:
                cues[number].add(("time", coordinates(clock)))
            if new_turn:
                speaker = coordinates(label) if label else None
            if speaker:
                cues[number].add(("speaker", speaker))
                attributed_lines[start] = (speaker, run_end)
    return cues, offsets, attributed_lines


def _evidence_list(evidence):
    return evidence if type(evidence) is list else [evidence]


class _Evidence:
    def __init__(self, body, spans, fragments, kind="text"):
        if "\r" in body:
            raise SectionMapError()
        self.raw = body.encode("utf-8")
        if kind == "text":
            source = SectionSource(body, spans, paginated=False)
            boundary = _frontmatter_end(body)
            if boundary is None:
                raise SectionMapError()
            start = len(body[:boundary].encode("utf-8"))
            expected = [(0, start, False)] if start else []
            if start < len(self.raw):
                expected.append((start, len(self.raw), True))
            if expected != [(s["start_byte"], s["end_byte"], s["eligible"]) for s in source.spans]:
                raise SectionMapError()
        self.runs = []
        cursor = 0
        for span in spans:
            lo, hi, eligible = span["start_byte"], span["end_byte"], span["eligible"]
            if (type(lo) is not int or type(hi) is not int or type(eligible) is not bool
                    or lo != cursor or not lo < hi <= len(self.raw)
                    or (hi < len(self.raw) and self.raw[hi] & 0xc0 == 0x80)):
                raise SectionMapError()
            if eligible:
                if self.runs and self.runs[-1][1] == lo:
                    self.runs[-1][1] = hi
                else:
                    self.runs.append([lo, hi])
            cursor = hi
        if cursor != len(self.raw):
            raise SectionMapError()
        self.run_starts = [lo for lo, _ in self.runs]
        self.eligible_bytes = sum(hi - lo for lo, hi in self.runs)
        self.numbers = {key: number for number, key in enumerate(fragments, 1)}
        self.ranges = []
        cursor = 0
        for entry in fragments.values():
            lo, hi = entry["start_byte"], entry["end_byte"]
            if type(lo) is not int or type(hi) is not int or lo != cursor or not lo < hi <= len(self.raw):
                raise SectionMapError()
            self.raw[lo:hi].decode("utf-8")
            self.ranges.append((lo, hi))
            cursor = hi
        if cursor != len(self.raw):
            raise SectionMapError()
        self.registry = set()

    def eligible_end(self, offset):
        run = bisect_right(self.run_starts, offset) - 1
        if run >= 0 and offset < self.runs[run][1]:
            return self.runs[run][1]
        return None

    def register(self, number, lo, hi, *, store=True):
        start, end = self.ranges[number - 1]
        if (type(lo) is not int or type(hi) is not int or not start <= lo < hi <= end
                or hi > (self.eligible_end(lo) or 0)):
            raise SectionMapError()
        self.raw[lo:hi].decode("utf-8")
        span = number, lo, hi
        if store:
            self.registry.add(span)
        return span

    def links(self, evidence, *, owner=None, store=True):
        refs = set()
        for item in _evidence_list(evidence):
            number = self.numbers[item["fragment_id"]]
            if (item.get("source") != "native" or "page" in item
                    or (owner is not None and number != owner)):
                raise SectionMapError()
            lo, hi = item["start_byte"], item["end_byte"]
            span = self.register(number, lo, hi, store=store)
            if self.raw[lo:hi] != item["quote"].encode("utf-8"):
                raise SectionMapError()
            refs.add(span)
        if not refs:
            raise SectionMapError()
        return sorted(refs)

    def literal(self, ref):
        _, lo, hi = ref
        return self.raw[lo:hi].decode("utf-8")

    def narrow(self, ref, literal):
        text = self.literal(ref)
        # Short literal names and clocks must not match inside another token.
        matches = list(re.finditer(r"(?<!\w)" + re.escape(literal) + r"(?!\w)", text))
        if len(matches) != 1:
            return None
        match = matches[0]
        lo = ref[1] + len(text[:match.start()].encode("utf-8"))
        return ref[0], lo, lo + len(literal.encode("utf-8"))


def _local_annotations(number, fragment, index, physical, speakers_at):
    rows = defaultdict(list)
    for kind, ref in sorted(physical):
        rows["cues"].append((kind, [index.register(*ref)]))
    for cue in fragment.get("time_cues", ()):
        # Time cues are source literals. Keep soft wraps for exact UTF-8 offsets.
        literal = cue["literal"]
        if not _text(literal, 120, quote=True):
            raise SectionMapError()
        for ref in index.links(cue["evidence"], owner=number, store=False):
            narrowed = index.narrow(ref, literal)
            if narrowed:
                rows["cues"].append(("time", [index.register(*narrowed)]))
    for item in fragment.get("claims", ()):
        refs = index.links(item["evidence"], owner=number)
        attribution = item.get("attribution")
        resolved = None
        if type(attribution) is dict:
            resolved = (value(attribution["value"]), index.links(attribution["evidence"]))
        elif attribution:
            label = value(attribution)
            speakers = {span for ref in refs if (span := speakers_at(ref[1])) is not None}
            applicable = [span for span in speakers if index.literal(span) == label]
            if not applicable:
                # Literal narrative attribution must identify the source of
                # speech, not merely mention a name in the assertion.
                applicable = [span for ref in refs if (span := index.narrow(ref, label))
                              and span[1] == ref[1]]
            if applicable:
                resolved = (label, [index.register(*span) for span in applicable])
        rows["claims"].append((value(item["subject"]), value(item["relation"]), value(item["object"]),
                                refs, resolved))
    for item in fragment.get("concepts", ()):
        rows["concepts"].append((value(item["label"]), index.links(item["evidence"], owner=number)))
    for item in fragment.get("mentions", ()):
        rows["mentions"].append((index.links(item, owner=number)[0],))
    return rows


def _credits(credits, index):
    for role, records in (("title", [credits.get("title")]), ("author", credits.get("authors", [])),
                          ("date", [credits.get("date")])):
        found = []
        for item in filter(None, records):
            found.append((value(item["value"]), index.links(item["evidence"])))
        for label, refs in sorted(found, key=lambda pair: (pair[1], pair[0])):
            yield role, label, refs


def _guide_rows(fields, index):
    brief, topics, outcomes = [], [], []
    for number, item in enumerate(fields["synthesis"]["overview"], 1):
        brief.append((f"b{number}", None, {"statement": value(item["statement"])},
                      {"statement": index.links(item["evidence"])}))
    for number, item in enumerate(fields["chapters"], 1):
        display = {"title": value(item["title"]), "description": value(item["summary"])}
        support = {"title": index.links(item.get("title_evidence", item["evidence"])),
                   "description": index.links(item.get("description_evidence", item["evidence"]))}
        if concepts := item.get("concepts"):
            display["keywords"] = [value(concept["label"]) for concept in concepts]
            support["keywords"] = [index.links(concept["evidence"]) for concept in concepts]
        topics.append((f"t{number}", None, display, support))
    for number, item in enumerate(fields["synthesis"].get("outcomes", []), 1):
        kind = item["kind"]
        if kind not in KINDS:
            raise SectionMapError()
        display = {"statement": value(item["statement"])}
        support = {"statement": index.links(item["evidence"])}
        for field in QUALIFIERS:
            qualifier = item.get(field)
            if qualifier is None:
                continue
            if type(qualifier) is dict:
                display[field] = value(qualifier["value"])
                support[field] = index.links(qualifier["evidence"])
            elif field in {"modality", "certainty"}:
                display[field] = value(qualifier)
                support[field] = support["statement"]
            else:
                raise SectionMapError()
        outcomes.append((f"o{number}", kind, display, support))
    if not brief or not topics:
        raise SectionMapError()
    return brief, topics, outcomes


def _resolved(index, evidence):
    """The spans of a part's evidence; anything that does not resolve is a `section_map_invalid`."""
    try:
        return index.links(evidence, store=False)
    except SectionMapError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError):
        raise SectionMapError() from None


def _part_rows(fields, topic_rows, index):
    """The parts of a long text (SPEC-076): `(rows, part_of, dropped)`.

    `rows` hold each part's id, its display (`title`, optional `summary`), its support (the spans that bind each
    field, all inside the part's fragments), its fragment extent and its chapter positions. A span outside the
    extent (one that review windows carried in from a neighbour) is dropped and counted once per part; a field
    left with no span refuses the note."""
    parts = fields["parts"]
    if type(parts) is not list or not parts:
        raise SectionMapError()
    reached = [header_items.ordinals(row[3]) for row in topic_rows]
    rows, part_of, cursor, previous_last, dropped = [], {}, 1, 0, 0
    for number, part in enumerate(parts, 1):
        if type(part) is not dict:
            raise SectionMapError()
        bounds = part.get("chapters")
        if type(bounds) is not list or len(bounds) != 2 or any(type(item) is not int for item in bounds):
            raise SectionMapError()
        first_chapter, last_chapter = bounds
        if first_chapter != cursor or not first_chapter <= last_chapter <= len(topic_rows):
            raise SectionMapError()
        cursor = last_chapter + 1
        extent = set().union(*reached[first_chapter - 1:last_chapter])
        first, last = min(extent), max(extent)
        if first <= previous_last:
            raise SectionMapError()
        previous_last = last
        display = {"title": value(part.get("title"))}
        if "summary" in part:
            display["summary"] = value(part["summary"])
        shared = part.get("evidence")
        support, outside = {}, set()
        for name in display:
            found = _resolved(index, part.get(f"{name}_evidence", shared))
            support[name] = [ref for ref in found if first <= ref[0] <= last]
            outside.update(set(found) - set(support[name]))
            if not support[name]:
                raise SectionMapError()
        index.registry.update(ref for refs in support.values() for ref in refs)
        dropped += len(outside)
        rows.append({"id": f"p{number}", "display": display, "support": support, "first": first, "last": last,
                     "chapters": (first_chapter, last_chapter)})
        part_of.update({f"t{chapter}": f"p{number}" for chapter in range(first_chapter, last_chapter + 1)})
    if cursor != len(topic_rows) + 1:
        raise SectionMapError()
    return rows, part_of, dropped


def _encode_annotations(annotations, ids):
    for field, rows in annotations.items():
        encoded = {}
        for row in rows:
            if field in {"cues", "concepts"}:
                first, refs = row
                data = [first, sorted({ids[ref] for ref in refs})]
                key = data[1][0]
            elif field == "mentions":
                key = ids[row[0]]
                data = [key]
            else:
                subject, relation, obj, refs, attribution = row
                assertion_ids = sorted({ids[ref] for ref in refs})
                attribution = ([attribution[0], sorted({ids[ref] for ref in attribution[1]})]
                               if attribution else None)
                data = [subject, relation, obj, assertion_ids, attribution]
                key = min(assertion_ids[0], attribution[1][0]) if attribution else assertion_ids[0]
            encoded[key, encode_record(data)] = data
        # Keep typed data, with canonical tuple order and no duplicate annotations.
        yield field, [[ordinal, *encoded[key]] for ordinal, key in enumerate(sorted(encoded), 1)]


def publish_text(body, spans, fragments, credits, fields, trace, counts=None, *, kind="text"):
    """Validate references, allocate shared IDs, and render one byte-exact publishable body."""
    fragment_store = fragments
    if len(fields["chapters"]) > MAX_SECTIONS:
        raise SectionMapError("section_map_limit")
    index = _Evidence(body, spans, fragments, kind)
    physical, offsets, attributed_lines = _physical_cues(
        body, [lo for lo, _ in index.ranges], index.eligible_end,
    )

    def speakers_at(offset):
        entry = attributed_lines.get(offsets[bisect_right(offsets, offset) - 1])
        if entry and offset < entry[1]:
            return entry[0]
        return None

    annotations = [_local_annotations(number, fragment, index, physical[number], speakers_at)
                   for number, fragment in enumerate(fragments.values(), 1)]
    document_credits = credits
    credits = list(_credits(credits, index))
    brief_rows, topic_rows, outcome_rows = _guide_rows(fields, index)
    part_rows, part_of, dropped = _part_rows(fields, topic_rows, index) if "parts" in fields else ([], None, 0)
    prefix = prefix_for(body)
    counts = Counter() if counts is None else counts
    cap = header_facts.cap_for(index.eligible_bytes)
    identity, nested = header_facts.plan_rows(fields["chapters"], fragment_store, document_credits,
                                              index.eligible_bytes, counts)
    header_facts.register([*identity, *(row for rows in nested for row in rows)], index)
    ids = {ref: span_id for span_id, ref in enumerate(sorted(index.registry), 1)}
    identity, nested = header_facts.sequence(identity, nested, ids)

    def fact_tuple(row):
        display = {**({"statement": value(row["statement"])} if "statement" in row else {}),
                   **{field: value(text) for field, text in row["values"].items()}}
        return row["id"], row["kind"], display, row["support"]

    topic_of = {row["id"]: topic[0] for topic, rows in zip(topic_rows, nested, strict=True) for row in rows}
    fact_rows = [*identity, *(row for rows in nested for row in rows)]
    anchors = header_items.compact_anchors(prefix)
    items = header_items.header_fields(
        header_items.summary_points(brief_rows, anchors), header_items.topics(topic_rows, anchors, part_of),
        header_items.facts(
            [{**row, "values": {field: value(text) for field, text in row["values"].items()},
              **({"statement": value(row["statement"])} if "statement" in row else {})} for row in fact_rows],
            anchors, lambda row: topic_of[row["id"]]),
        header_items.outcomes([(row_id, kind, display, support) for row_id, kind, display, support in outcome_rows],
                              anchors),
        parts_=header_items.parts([(row["id"], row["display"], row["first"], row["last"]) for row in part_rows],
                                  anchors))
    by_fragment = defaultdict(list)
    for (number, lo, hi), span_id in ids.items():
        start, _ = index.ranges[number - 1]
        by_fragment[number].append([span_id, lo - start, hi - start])
    records = []
    for number, ((lo, hi), local) in enumerate(zip(index.ranges, annotations, strict=True), 1):
        sections = {"spans": by_fragment[number], **dict(_encode_annotations(local, ids))}
        records.extend(fragment_records(number, lo, hi, sections))
    for role, label, refs in credits:
        records.append(checked_record(["credit", role, label, sorted({ids[ref] for ref in refs})]))
    topic_display = []
    references = 0
    # The index follows the header items: summary points, topics, parts, facts, outcomes.
    part_tuples = [(row["id"], None, row["display"], row["support"]) for row in part_rows]
    for row_id, row_kind, display, support in [*brief_rows, *topic_rows, *part_tuples, *map(fact_tuple, fact_rows),
                                               *outcome_rows]:
        bindings = {}
        fragments = set()
        for name, refs in support.items():
            group = refs if name == "keywords" else [refs]
            bindings[name] = [sorted({ids[ref] for ref in item}) for item in group]
            fragments.update(ref[0] for item in group for ref in item)
            references += sum(map(len, bindings[name]))
            if name != "keywords":
                bindings[name] = bindings[name][0]
        if row_id.startswith("t"):
            topic_display.append((row_id, row_kind, display, sorted(fragments)))
        records.extend(guide_records(row_id, row_kind, bindings))
    digest = sha256(index.raw).hexdigest()
    contents = topic_display
    if part_rows:
        # The Contents tree: each part row, then its topic rows.
        contents = []
        for row in part_rows:
            first, last = row["chapters"]
            contents.append((row["id"], None, {"title": row["display"]["title"]}, sorted({row["first"], row["last"]})))
            contents.extend(topic_display[first - 1:last])
    marked = render_wire(prefix, index.raw, index.ranges, contents, records, topics_only=True)
    header_facts.published_event(trace, kind, counts, identity, nested, cap, fragment_store)
    if trace:
        trace(9, "TEXT_GUIDE_VERIFIED", fragments=len(index.ranges), anchors=len(index.ranges),
              chapters=len(topic_rows), overview=len(brief_rows), outcomes=len(outcome_rows),
              facts=sum(map(len, nested)), identity_rows=len(identity),
              body_bytes=len(index.raw), eligible_bytes=index.eligible_bytes,
              unique_spans=len(ids), field_references=references, index_lines=len(records),
              unmarked_body_sha256=digest)
    header = header_items.HeaderFields(
        {**{key: fields[key] for key in _CATALOG_FIELDS if key in fields},
         **items, "section_map_version": 6, "evidence_version": 2, "unmarked_body_sha256": digest,
         **({"eligible_runs": index.runs} if kind != "text" or "summary_method" in fields else {})})
    header.part_spans_dropped = dropped
    return header, marked
