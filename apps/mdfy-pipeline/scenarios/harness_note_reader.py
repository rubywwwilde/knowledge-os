"""Read the versioned Harness note after checking framing and source identity."""

from hashlib import sha256
import re
import unicodedata

import yaml


MAX_HEADER_BYTES = 256 * 1024
HEADER_END = b"\n---\n\n"
GUIDE_OPEN = re.compile(rb"<!--(?P<prefix>mdfy-v3-(?:0|[1-9][0-9]*)-)guide-->\n## Contents\n")
SOURCE_HASH = re.compile(r"sha256:[0-9a-f]{64}")
OPEN_FIRST = re.compile(rb"<!--(?P<prefix>mdfy-v3-(?:0|[1-9][0-9]*)-)open-f1-->")
GUIDE_LINE = re.compile(rb"<!--mdfy-v3-(?:0|[1-9][0-9]*)-guide-->")
MARK_FORM = "B"     # SPEC-097 part 5, chosen by the Obsidian check (AC-1, 2026-12-10): `^PfK` on its own line, then an empty line
GROUPS_V2 = (("summary_points", "b", {"statement"}), ("topics", "t", {"title", "description", "keywords"}),
             ("outcomes", "o", {"kind", "statement", "actor", "due"}), ("mentions", "m", {"name", "type"}))
TYPE_KEY = re.compile(r"[a-z][a-z0-9_]{0,63}")
NAVIGATION_BANNED = set('[]|#^"\\')
DOC_TYPES = {"meeting_notes", "correspondence", "note", "article", "lecture", "book", "document"}


class ReaderError(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


class HeaderLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        event = self.peek_event()
        if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None) is not None:
            raise ReaderError("harness_header_alias")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        pairs = self.construct_pairs(node, deep=deep)
        result = {}
        for key, value in pairs:
            if not isinstance(key, str) or key in result:
                raise ReaderError("harness_header_keys")
            result[key] = value
        return result


def _require(condition, reason):
    if not condition:
        raise ReaderError(reason)


def _header_end(raw, separator):
    return raw.find(separator, 4, 4 + MAX_HEADER_BYTES + len(separator))


def _split(raw):
    _require(raw.startswith(b"---\n"), "harness_header_framing")
    end = _header_end(raw, HEADER_END)
    _require(end >= 0, "harness_header_framing")
    return raw[4:end], end + len(HEADER_END)


def has_version(raw):
    """Identify declared versioned notes while preserving legacy reader selection."""
    if not raw.startswith(b"---\n"):
        return False
    end = _header_end(raw, b"\n---\n")
    if end < 0:
        return False
    prefix = raw[4:end]
    if b"enrich_format_version" not in prefix:
        return False
    try:
        header = yaml.safe_load(prefix)
    except (yaml.YAMLError, UnicodeError, RecursionError):
        return bool(re.search(rb"(?m)^\s*['\"]?enrich_format_version['\"]?\s*:", prefix))
    return isinstance(header, dict) and "enrich_format_version" in header


def _header(front):
    try:
        header = yaml.load(front.decode("utf-8"), Loader=HeaderLoader)
    except (yaml.YAMLError, UnicodeError, RecursionError) as error:
        raise ReaderError("harness_header_invalid") from error
    _require(isinstance(header, dict), "harness_header_invalid")
    version = header.get("enrich_format_version")
    _require(type(version) is int and version in (1, 2), "harness_version_unsupported")
    size = header.get("source_bytes")
    digest = header.get("source_sha256")
    _require(type(size) is int and size > 0, "harness_source_length")
    _require(isinstance(digest, str) and SOURCE_HASH.fullmatch(digest), "harness_source_digest")
    doc_type, summary = header.get("doc_type"), header.get("summary")
    _require(isinstance(doc_type, str) and doc_type in DOC_TYPES, "harness_document_type")
    _require(isinstance(summary, str) and summary.strip() and len(summary) <= (800 if version == 1 else 400)
             and "\n" not in summary and "\r" not in summary, "harness_summary")
    # SPEC-113 part 4: the optional mark of a summary that rests on a file's name; no other value is allowed.
    _require("summary_from" not in header or (type(header["summary_from"]) is str and header["summary_from"] == "name"),
             "harness_summary_from")
    return header


def _entries(header, key):
    rows = header.get(key, [])
    _require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows), "harness_header_entries")
    return rows


def _guide(raw, start):
    opening = GUIDE_OPEN.match(raw, start)
    _require(opening is not None, "harness_guide_open")
    prefix = opening["prefix"]
    end_line = b"<!--" + prefix + b"guide-end-->\n"
    end = raw.find(end_line, opening.end())
    _require(end >= opening.end() and raw[end-1:end] == b"\n", "harness_guide_end")
    return prefix, raw[opening.end():end], end + len(end_line)


def _fragments(raw, cursor, prefix, size, marked=False):
    closing_pattern = re.compile(rb"(?m)^<!--" + re.escape(prefix) + rb"(open|close)-f([1-9][0-9]*)-->[^\n]*\n")
    fragments, payloads = [], []
    source_cursor = 0
    while cursor < len(raw):
        number = str(len(fragments) + 1).encode("ascii")
        anchor = prefix + b"f" + number
        opening = b"<!--" + prefix + b'open-f' + number + b'--><a id="' + anchor + b'"></a>\n'
        if marked:      # format 2, form B: the block mark `^PfK` on its own line, then one empty line
            opening += b"^" + anchor + b"\n\n"
        closing = b"<!--" + prefix + b"close-f" + number + b"-->\n"
        _require(raw.startswith(opening, cursor), "harness_anchor_open")
        start = cursor + len(opening)
        match = closing_pattern.search(raw, start)
        _require(match is not None and match[0] == closing, "harness_anchor_close")
        end = match.start()
        cursor = match.end()
        payload = raw[start:end]
        if cursor == len(raw) and source_cursor + len(payload) == size + 1:
            _require(payload.endswith(b"\n") and not payload[:-1].endswith(b"\n"), "harness_source_length")
            payload = payload[:-1]
            end -= 1
        _require(bool(payload), "harness_empty_fragment")
        _require(prefix not in payload, "harness_namespace_in_source")
        try:
            payload.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ReaderError("harness_fragment_utf8") from error
        right = source_cursor + len(payload)
        fragments.append({"id": anchor.decode("ascii"), "source_start_byte": source_cursor,
                          "source_end_byte": right, "note_start_byte": start, "note_end_byte": end})
        payloads.append(payload)
        source_cursor = right
    _require(bool(fragments) and source_cursor == size, "harness_source_length")
    return b"".join(payloads), fragments


def _v2_start(raw, start):
    """Format 2 has no Contents: the body begins with the first fragment's opening marker, which gives the namespace."""
    _require(GUIDE_LINE.match(raw, start) is None, "harness_guide_present")
    opening = OPEN_FIRST.match(raw, start)
    _require(opening is not None, "harness_anchor_open")
    return opening["prefix"]


def _one_line(value, limit):
    return (isinstance(value, str) and value.strip() != "" and len(value) <= limit
            and not any(c in value for c in "\r\n\u2028\u2029"))


def _utf8_edge(source, position):
    return position == len(source) or source[position] & 0xc0 != 0x80


def _at(row, source, fragments, runs):
    """R4 and R5: a format-2 row's `at` ranges, and its `anchors` as the fragments they touch."""
    at = row.get("at")
    _require(isinstance(at, list) and at, "harness_item_ranges")
    previous = None
    for pair in at:
        _require(isinstance(pair, list) and len(pair) == 2 and all(type(n) is int for n in pair), "harness_item_ranges")
        a, b = pair
        _require(0 <= a < b <= len(source) and _utf8_edge(source, a) and _utf8_edge(source, b)
                 and (runs is None or any(left <= a and b <= right for left, right in runs)), "harness_item_ranges")
        _require(previous is None or previous < (a, b), "harness_item_ranges")
        previous = (a, b)
    touched = [fragment["id"] for fragment in fragments
               if any(fragment["source_start_byte"] < b and a < fragment["source_end_byte"] for a, b in at)]
    _require(row.get("anchors") == touched, "harness_item_anchors")


def _rows_v2(header, source, fragments, runs):
    """R4 to R6 for the rows of `summary_points`, `topics`, `outcomes` and `mentions` of a format-2 header."""
    for key, prefix, allowed in GROUPS_V2:
        rows = _entries(header, key)
        for number, row in enumerate(rows, 1):
            _require(row.keys() <= {"id", "anchors", "at"} | allowed and row.get("id") == f"{prefix}{number}",
                     "harness_header_entries")
            _at(row, source, fragments, runs)
            for name in allowed - {"keywords", "type", "actor", "due", "description"}:
                _require(isinstance(row.get(name), str) and row[name].strip() != "", "harness_header_entries")
            for name in ("actor", "due"):
                _require(name not in row or (isinstance(row[name], str) and row[name].strip()), "harness_header_entries")
            if key == "topics":
                _require("description" not in row or (isinstance(row["description"], str) and row["description"].strip()),
                         "harness_header_entries")
                words = row.get("keywords", [])
                _require(isinstance(words, list) and all(isinstance(w, str) and w.strip() for w in words), "harness_header_entries")
            if key == "mentions":
                _require(_one_line(row["name"], 120), "harness_header_entries")
                _require("type" not in row or (isinstance(row["type"], str) and TYPE_KEY.fullmatch(row["type"])),
                         "harness_header_entries")


def navigation_of(sections, prefix):
    """R7: the `navigation` strings of a format-2 note, rebuilt from its `sections` (SPEC-097 part 5)."""
    token = prefix.decode("ascii") if isinstance(prefix, bytes) else prefix
    rows = []
    for row in sections:
        title = row["title"]
        shown = title if not any(c in NAVIGATION_BANNED for c in title) else "\u00a7" + row["anchor"][len(token) + 1:]
        rows.append(f"[[#^{row['anchor']}|{shown}]]")
    return rows


def _navigation_v2(header, sections, prefix):
    if sections:
        _require(header.get("navigation") == navigation_of(sections, prefix), "harness_navigation")
    else:
        _require("navigation" not in header, "harness_navigation")


def _guide_matches(raw_guide, prefix, topics, sections=None):
    expected = []
    token = prefix.decode("ascii")
    for i, item in enumerate(sections or (), 1):
        # SPEC-093, part 4: a section row, the indent before the dash, then the topic rows.
        expected.append(f"{'  ' * (item['level'] - 1)}- {item['title']} [§{item['anchor'][len(token)+1:]}](#{item['anchor']}) "
                        f"<!--{token}s{i}-->\n")
    for i, topic in enumerate(topics, 1):
        title, anchors = topic.get("title"), topic.get("anchors")
        _require(topic.get("id") == f"t{i}" and isinstance(title, str) and title.strip()
                 and "\r" not in title and "\n" not in title and "<!--" not in title
                 and isinstance(anchors, list) and anchors, "harness_guide_topics")
        links = []
        for anchor in anchors:
            _require(isinstance(anchor, str) and re.fullmatch(re.escape(token) + r"f[1-9][0-9]*", anchor),
                     "harness_guide_topics")
            links.append(f"[§{anchor[len(token)+1:]}](#{anchor})")
        expected.append(f"- {title} {' '.join(links)} <!--{token}t{i}-->\n")
    _require(raw_guide == "".join(expected).encode("utf-8"), "harness_guide_topics")


def _eligible_runs(header, source):
    """The header's `eligible_runs` checked against the recovered source (SPEC-081 amendment 8, part 2), or None when the
    header has none: at least one run; each run two integers with start < end <= the source's length; runs in order and apart
    (a start greater than the previous end, so adjacent spans are one run); both ends on UTF-8 character boundaries."""
    if "eligible_runs" not in header:
        return None
    runs = header["eligible_runs"]
    _require(isinstance(runs, list) and runs, "harness_eligible_runs")
    previous_end = -1
    for run in runs:
        _require(isinstance(run, list) and len(run) == 2 and all(type(n) is int for n in run), "harness_eligible_runs")
        start, end = run
        _require(previous_end < start < end <= len(source) and source[start] & 0xc0 != 0x80
                 and (end == len(source) or source[end] & 0xc0 != 0x80), "harness_eligible_runs")
        previous_end = end
    return [list(run) for run in runs]


def _credit_ranges(header, source, runs):
    """The header's `credit_ranges` checked against the recovered source (SPEC-081 amendment 9, part 5), or None when the header
    has none: a nonempty mapping whose keys are among `title` and `date`; the header holds each key as text; each value two
    integers (not booleans) with 0 <= start < end <= the source's length, both on UTF-8 character boundaries; the header holds
    `eligible_runs` and each range lies outside every run; the range's bytes decode to the header's value for that key."""
    if "credit_ranges" not in header:
        return None
    ranges = header["credit_ranges"]
    _require(isinstance(ranges, dict) and ranges and set(ranges) <= {"title", "date"} and runs is not None,
             "harness_credit_ranges")
    checked = {}
    for key in ("title", "date"):
        if key not in ranges:
            continue
        value, span = header.get(key), ranges[key]
        _require(isinstance(value, str) and isinstance(span, list) and len(span) == 2 and all(type(n) is int for n in span),
                 "harness_credit_ranges")
        start, end = span
        _require(0 <= start < end <= len(source) and source[start] & 0xc0 != 0x80
                 and (end == len(source) or source[end] & 0xc0 != 0x80)
                 and all(end <= left or right <= start for left, right in runs), "harness_credit_ranges")
        _require(source[start:end] == value.encode("utf-8"), "harness_credit_ranges")
        checked[key] = [start, end]
    return checked


SECTION_FROM = {"model", "line", "lead", "none"}
SECTION_FORMAT_DEPTH = 4
MODEL_BANNED = set("<>[]{}\\`|*_~#\u00a7")


def _sections(header, source, fragments, runs, prefix, version=1):
    """The header's `section_map` and `sections` checked against the recovered source and the fragments (SPEC-093, part 4), or
    None when the header has neither. The two keys come together. Levels are bound by the format (1 to 4), not by the
    producer's setting; the language and grounding checks of a model title are the producer's own."""
    if "section_map" not in header and "sections" not in header:
        return None
    rows = header.get("sections")
    _require("section_map" in header and header["section_map"] in ("model", "headings")
             and isinstance(rows, list) and rows, "harness_sections")
    ids = {fragment["id"]: number for number, fragment in enumerate(fragments)}
    token = prefix.decode("ascii")
    last_anchor, previous = -1, 0
    checked = []
    for number, row in enumerate(rows, 1):
        _require(isinstance(row, dict) and {"id", "level", "title", "anchor", "title_from"} <= row.keys()
                 and row.keys() <= {"id", "level", "title", "anchor", "title_from", "title_range",
                                    *(("gist", "keywords") if version == 2 else ())}
                 and row["id"] == f"s{number}", "harness_sections")
        if version == 2:    # R6: a section row may hold a one-line gist and a nonempty list of one-line keywords
            _require("gist" not in row or _one_line(row["gist"], 200), "harness_sections")
            _require("keywords" not in row or (isinstance(row["keywords"], list) and row["keywords"]
                                                and all(_one_line(word, 10**6) for word in row["keywords"])), "harness_sections")
        level, title, anchor, kind = row["level"], row["title"], row["anchor"], row["title_from"]
        _require(type(level) is int and 1 <= level <= SECTION_FORMAT_DEPTH and level <= previous + 1
                 and (number > 1 or level == 1), "harness_sections")
        _require(isinstance(anchor, str) and anchor in ids and ids[anchor] > last_anchor
                 and (number > 1 or ids[anchor] == 0), "harness_sections")
        _require(isinstance(title, str) and title and len(title) <= 120 and "\r" not in title and "\n" not in title
                 and "<!--" not in title and "-->" not in title, "harness_sections")
        _require(isinstance(kind, str) and kind in SECTION_FROM, "harness_sections")
        previous, last_anchor = level, ids[anchor]
        checked.append((row, ids[anchor]))
    for number, (row, index) in enumerate(checked):
        kind, title = row["title_from"], row["title"]
        low = fragments[index]["source_start_byte"]
        high = fragments[checked[number + 1][1]]["source_start_byte"] if number + 1 < len(checked) else len(source)
        if kind == "model":
            _require("title_range" not in row and title == title.strip() and len(title) <= 120, "harness_sections")
            _require(not any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in title)
                     and not any(c in MODEL_BANNED for c in title) and "mdfy-" not in title and "://" not in title
                     and title[0] not in "-+=" and not re.match(r"[0-9]+[.)]", title), "harness_sections")
        elif kind == "none":
            _require("title_range" not in row and title == "§" + row["anchor"][len(token) + 1:], "harness_sections")
        else:
            span = row.get("title_range")
            _require(isinstance(span, list) and len(span) == 2 and all(type(n) is int for n in span), "harness_sections")
            start, end = span
            _require(low <= start < end <= high and source[start] & 0xc0 != 0x80
                     and (end == len(source) or source[end] & 0xc0 != 0x80), "harness_sections")
            _require(runs is None or any(a <= start and end <= b for a, b in runs), "harness_sections")
            _require(source[start:end] == title.encode("utf-8"), "harness_sections")
    return [dict(row) for row, _ in checked]


def read_note(raw):
    """Return verified source and half-open byte ranges in the source and published note, the eligible runs the header names
    (None when it names none), the credit ranges it names (None when it names none), its section map (None when it has
    none) and the format `version` (1 or 2, SPEC-097)."""
    front, start = _split(raw)
    header = _header(front)
    version = header["enrich_format_version"]
    if version == 2:
        prefix, cursor = _v2_start(raw, start), start
    else:
        prefix, guide, cursor = _guide(raw, start)
    source, fragments = _fragments(raw, cursor, prefix, header["source_bytes"], marked=version == 2)
    _require("sha256:" + sha256(source).hexdigest() == header["source_sha256"], "harness_source_digest")
    runs = _eligible_runs(header, source)
    credits = _credit_ranges(header, source, runs)
    sections = _sections(header, source, fragments, runs, prefix, version)
    if version == 2:
        _rows_v2(header, source, fragments, runs)
        _navigation_v2(header, sections, prefix)
    else:
        _guide_matches(guide, prefix, _entries(header, "topics"), sections)
        for key in ("summary_points", "mentions", "outcomes"):
            _entries(header, key)
    return {"header": header, "source": source, "fragments": fragments, "eligible_runs": runs,
            "credit_ranges": credits, "sections": sections, "version": version}
