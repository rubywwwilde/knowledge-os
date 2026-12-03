"""Standalone SPEC-009 / SPEC-020 / SPEC-073 reader of compact notes, versions 3, 4 and 6. Needs only MarkdownIt, PyYAML and the
note bytes (and `literal_rule.py`, the one rule for a literal value)."""

from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
import string

from markdown_it import MarkdownIt
import yaml

from literal_rule import holds


ROLES = ("title", "author", "date")
SECTIONS = ("spans", "cues", "claims", "concepts", "mentions")
FIELDS = ("statement", "title", "description", "keywords", "attribution", "actor",
          "due", "condition", "scope", "modality", "certainty",
          "force", "target", "value", "amount", "date", "author", "period", "party", "role", "summary")
QUALIFIERS = FIELDS[4:11]
FACT_FIELDS = FIELDS[11:20]   # `summary` (SPEC-076) is the field of a part record only
KINDS = {"agreement", "proposal", "goal", "action", "open_question"}
FACT_KINDS = ("identity", "event", "quantity", "requirement", "target")
IDENTITY = ("title", "author", "date", "period", "party")
REQUIRED = {"event": ("date",), "quantity": ("amount",), "requirement": ("force",), "target": ("target",)}
OPTIONAL = {"requirement": ("date",), "target": ("value",)}
LINE_LIMIT = 2048
ESCAPES = str.maketrans({c: f"\\u{ord(c):04x}" for c in "-<>&"})
PUNCTUATION = set(string.punctuation + "·")


def need(valid, reason):
    if not valid:
        raise ValueError(reason)


def integer(value):
    return type(value) is int


def encode(record):
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False).translate(ESCAPES)


def records(lines):
    def unique_keys(pairs):
        result = dict(pairs)
        need(len(pairs) == len(result), "repeated record key")
        return result

    for line in lines:
        need(len(line.encode()) <= LINE_LIMIT and all(ord(c) >= 32 and c != "\x7f" for c in line),
             "record line bound or control character")
        row = json.loads(line, object_pairs_hook=unique_keys)
        need(isinstance(row, list) and row and encode(row) == line, "noncanonical JSON record")
        yield row


def eligible_start(source):
    lines = source.decode().split("\n")
    if lines[0] != "---":
        return 0
    start = next((i for i, line in enumerate(lines[1:], 1)
                  if line.strip() and not line.lstrip().startswith("#")), None)
    need(start is not None, "source front matter is ambiguous")
    candidate = lines[start].lstrip()
    directive_pattern = r"%(?:YAML|TAG)(?:[ \t]|$)"
    directive = re.match(directive_pattern, candidate)
    shaped = re.match(r'''(?:[\[{]|[^\W\d][\w .-]*:(?:\s|$)|"(?:[^"\\]|\\.)*":|'(?:[^']|'')*':)''', candidate)
    if not directive and not shaped and lines[start] not in ("---", "..."):
        return 0
    if directive:
        start = next((i for i, line in enumerate(lines[start:], start)
                      if line.strip() and not line.lstrip().startswith("#")
                      and not re.match(directive_pattern, line.lstrip())), None)
        need(start is not None and lines[start] == "---", "source directive delimiter missing")
        start += 1
    end = next((i for i, line in enumerate(lines[start:], start) if line in ("---", "...")), None)
    need(end is not None, "source front matter is unclosed")
    return len("\n".join(lines[:end + 1]).encode()) + (end + 1 < len(lines))


def eligible_runs(header, source):
    if "eligible_runs" not in header:
        need(header["kind"] == "text", "invalid eligible runs")
        start = eligible_start(source)
        return [[start, len(source)]] if start < len(source) else []

    runs = header["eligible_runs"]
    need(isinstance(runs, list), "invalid eligible runs")
    previous_end = -1
    for run in runs:
        need(isinstance(run, list) and len(run) == 2 and all(integer(n) for n in run),
             "invalid eligible runs")
        lo, hi = run
        need(previous_end < lo < hi <= len(source)
             and source[lo] & 0xc0 != 0x80
             and (hi == len(source) or source[hi] & 0xc0 != 0x80), "invalid eligible runs")
        previous_end = hi
    return runs


def plain(encoded):
    def entity(match):
        decoded = chr(int(match[1]))
        need(decoded in PUNCTUATION and match[1] == str(ord(decoded)), "noncanonical HTML entity")
        return decoded

    need(not any(c in PUNCTUATION for c in re.sub(r"&#[0-9]+;", "", encoded)),
         "unescaped guide punctuation")
    value = re.sub(r"&#([0-9]+);", entity, encoded)
    need(value and " ".join(value.split()) == value, "untrimmed or empty guide value")
    return value


def fact_fields(rest, kind, parts):
    """The decoded visible fields of a fact row: `rest` is the text after the kind token."""
    fields = {}
    labelled = parts
    if kind == "identity":
        labelled = [rest, *parts]
    else:
        fields["statement"] = plain(rest)
    order = ("title", *FACT_FIELDS)
    last = -1
    for part in labelled:
        label, equals, text = part.partition("=")
        name = label.lower()
        need(equals and label == name.capitalize() and name in order and order.index(name) > last,
             "invalid fact label or order")
        last = order.index(name)
        fields[name] = plain(text)
    return fields


ITEM_ORDER = {
    "summary_points": ("id", "statement", "anchors"),
    "topics": ("id", "part", "title", "description", "keywords", "anchors"),
    "parts": ("id", "title", "summary", "anchors"),
    "facts": ("id", "kind", "topic", "statement", "title", *FACT_FIELDS, "anchors"),
    "outcomes": ("id", "kind", "statement", *QUALIFIERS, "anchors"),
}
LETTERS = {"summary_points": "b", "topics": "t", "parts": "p", "facts": "k", "outcomes": "o"}
DATE_FIELDS = ("date", "period", "due")


def topic_rows(lines, prefix):
    """Version 6: the guide holds `## Contents` and nothing else. A row is a topic's title and its links; with
    parts (SPEC-076) a part row (`pN`, one or two links, not indented) is followed by its topic rows, indented by
    two spaces, and the first row is a part row."""
    need(lines[:2] == ["## Contents", ""], "guide heading or blank line")
    parsed = []
    counts = Counter()
    position = 2
    while position < len(lines) and lines[position]:
        found = re.fullmatch(r"(  )?- (.*) <!--" + re.escape(prefix) + r"([pt])([1-9][0-9]*)-->", lines[position])
        need(found is not None, "topic row wire format")
        indent, letter = bool(found[1]), found[3]
        counts[letter] += 1
        need(int(found[4]) == counts[letter], "topic row wire format")
        if not parsed:
            tree = letter == "p"
        need(indent == (letter == "t" and tree) and (tree or letter == "t"), "Contents tree indentation")
        match = re.search(r" ((?:\[§[1-9][0-9]*\]\(#" + re.escape(prefix) + r"f[1-9][0-9]*\)(?: |$))+)$", found[2])
        need(match is not None, "missing or malformed source links")
        links = [int(m[1]) for m in re.finditer(r"\[§([1-9][0-9]*)\]\(#" + re.escape(prefix) + r"f\1\)", match[1])]
        need(len(links) == match[1].count("[§") and links == sorted(set(links)), "source link ordering or target")
        need(letter == "t" or len(links) <= 2, "part row links")
        parsed.append({"id": f"{letter}{counts[letter]}", "kind": None,
                       "fields": {"title": plain(found[2][:match.start()])}, "links": links, "indent": indent})
        position += 1
    need(parsed and lines[position:] == [""], "empty list, extra guide lines or missing blank line")
    return parsed


def anchor_key(anchor):
    return tuple(int(part) for part in re.findall(r"[0-9]+", anchor))


def header_entries(header, visible, prefix, fragment_count):
    """Version 6: the guide entries (`id`, `kind`, `fields`, `links`, `indent`, `topic`) built from the header items
    in header order, after the visible Contents rows are checked against the topics."""
    nonce = prefix[len("mdfy-v3-"):-1]
    entries = []
    for name, order in ITEM_ORDER.items():
        items = header.get(name, [])
        need(isinstance(items, list) and (items or name not in header), "header item list")
        for number, item in enumerate(items, 1):
            need(isinstance(item, dict) and {"id", "anchors"} <= set(item)
                 and list(item) == [key for key in order if key in item], "header item keys or order")
            ident = f"{LETTERS[name]}{number}"
            need(item["id"] == ident, "header item identifier")
            need(name != "parts" or "title" in item, "part title")
            fields = {key: value for key, value in item.items() if key not in ("id", "kind", "topic", "part", "anchors")}
            for key, value in fields.items():
                need(all(flat(word) for word in value) and value if key == "keywords" and isinstance(value, list)
                     else flat(value), "header item value")
            kind = item.get("kind")
            if name == "outcomes":
                need(kind in KINDS, "invalid outcome kind")
            elif name == "facts":
                need(kind in FACT_KINDS and ("topic" in item) == (kind != "identity"), "fact kind or topic")
            else:
                need("kind" not in item, "kind outside outcomes and facts")
            anchors = item["anchors"]
            need(isinstance(anchors, list) and anchors, "empty anchors")
            links = []
            for anchor in anchors:
                found = isinstance(anchor, str) and re.fullmatch(r"mdfy-v3-(0|[1-9][0-9]*)-f([1-9][0-9]*)", anchor)
                need(found and found[1] == nonce and int(found[2]) <= fragment_count, "anchor outside the body")
                links.append(int(found[2]))
            need(links == sorted(set(links)), "anchor order or repeat")
            entries.append({"id": ident, "kind": kind, "fields": fields, "links": links,
                            "indent": name == "facts" and kind != "identity",
                            **({"topic": item["topic"]} if "topic" in item else {}),
                            **({"part": item["part"]} if "part" in item else {})})
    topics = [entry for entry in entries if entry["id"][0] == "t"]
    parts = [entry for entry in entries if entry["id"][0] == "p"]
    check_parts(topics, parts, visible, header)
    known = {entry["id"] for entry in topics}
    need(all(entry["topic"] in known for entry in entries if "topic" in entry), "fact topic")
    return entries


def check_parts(topics, parts, visible, header):
    """SPEC-076: `part` on every topic exactly when `parts` is present, the membership and extent rules, and the
    Contents tree equal to the header (part rows with their links, then their topic rows)."""
    need(("parts" in header) == bool(parts) and all(("part" in topic) == bool(parts) for topic in topics),
         "topic part without parts or parts without topic part")
    if parts:
        names = [part["id"] for part in parts]
        order = [names.index(topic["part"]) if topic["part"] in names else -1 for topic in topics]
        need(order[0] == 0 and all(b - a in (0, 1) for a, b in zip(order, order[1:])) and order[-1] == len(parts) - 1,
             "topic part membership")
        previous = 0
        for part in parts:
            mine = [topic["links"] for topic in topics if topic["part"] == part["id"]]
            low, high = min(map(min, mine)), max(map(max, mine))
            need(part["links"] == sorted({low, high}) and low > previous, "part anchors are not its first and last fragment")
            previous = high
        shown = [row for part in parts for row in (
            {"id": part["id"], "fields": {"title": part["fields"]["title"]}, "links": part["links"], "indent": True},
            *({"id": topic["id"], "fields": {"title": topic["fields"]["title"]}, "links": topic["links"],
               "indent": True} for topic in topics if topic["part"] == part["id"]))]
    else:
        shown = [{"id": topic["id"], "fields": {"title": topic["fields"]["title"]}, "links": topic["links"],
                  "indent": False} for topic in topics]
    for row in shown:
        row["indent"] = row["id"][0] == "t" and bool(parts)
    need([(row["id"], row["fields"], row["links"], row["indent"]) for row in visible]
         == [(row["id"], row["fields"], row["links"], row["indent"]) for row in shown],
         "Contents rows differ from the header topics")


def flat(text):
    return isinstance(text, str) and bool(text) and " ".join(text.split()) == text and all(
        ord(c) >= 32 and c != "\x7f" for c in text)


def dates_of(header, entries):
    """The derived `dates`, as the writer builds them: one record per distinct literal, in header order."""
    items = [(item, entry) for name in ("facts", "outcomes") for item, entry in zip(header.get(name, []),
             [e for e in entries if e["id"][0] == LETTERS[name]], strict=True)]
    found = {}
    for item, _ in items:
        for name in DATE_FIELDS:
            if name in item:
                carriers = found.setdefault(" ".join(item[name].split()), [])
                if item not in carriers:
                    carriers.append(item)
    return [{"id": f"d{n}", "date": literal, "items": [item["id"] for item in carriers],
             "anchors": sorted({a for item in carriers for a in item["anchors"]}, key=anchor_key)}
            for n, (literal, carriers) in enumerate(found.items(), 1)]


def guide_rows(lines, prefix, facts):
    parsed = []
    position = 0
    counts = Counter()
    for heading, letters in (("Brief", "b"), ("Contents", "tk"), ("Outcomes", "o")):
        if heading == "Outcomes" and position == len(lines):
            break
        need(lines[position:position + 2] == [f"## {heading}", ""], "guide heading or blank line")
        position += 2
        count = 0
        while position < len(lines) and lines[position]:
            count += 1
            line = lines[position]
            position += 1
            found = re.fullmatch(r"(  )?- (.*) <!--" + re.escape(prefix) + r"([" + letters + r"])([1-9][0-9]*)-->",
                                 line)
            need(found is not None, "guide row wire format")
            indent, value, letter = bool(found[1]), found[2], found[3]
            counts[letter] += 1
            need(int(found[4]) == counts[letter], "row numbering")
            need(facts or letter != "k", "fact row in a note without facts")
            ident = f"{letter}{counts[letter]}"
            link = r"\[§([1-9][0-9]*)\]\(#" + re.escape(prefix) + r"f\1\)"
            # Bind link number and displayed number independently for all repeated links.
            match = re.search(r" ((?:\[§[1-9][0-9]*\]\(#" + re.escape(prefix)
                              + r"f[1-9][0-9]*\)(?: |$))+)$", value)
            need(match is not None, "missing or malformed source links")
            links = [int(m[1]) for m in re.finditer(link, match[1])]
            need(len(links) == match[1].count("[§") and links == sorted(set(links)),
                 "source link ordering or target")
            fields = {}
            kind = None
            parts = value[:match.start()].split(" · ")
            if letter == "t":
                need(not indent and len(parts) in (2, 3), "topic fields")
                fields = {"title": plain(parts[0]), "description": plain(parts[1])}
                if len(parts) == 3:
                    delimiters = [token for token in re.finditer(r"&#[0-9]+;|; ", parts[2])
                                  if token[0] == "; "]
                    starts = [0, *(token.end() for token in delimiters)]
                    ends = [*(token.start() for token in delimiters), len(parts[2])]
                    fields["keywords"] = [plain(parts[2][a:b]) for a, b in zip(starts, ends, strict=True)]
            elif letter == "k":
                token = re.match(r"\*\*([a-z_]+)\*\* ", parts[0])
                need(token is not None and token[1] in FACT_KINDS, "invalid fact kind")
                kind = token[1]
                fields = fact_fields(parts[0][token.end():], kind, parts[1:])
                # Identity rows open the list; every other fact nests under a topic row.
                need(indent == (kind != "identity"), "fact row indentation")
            else:
                need(not indent, "indented row")
                statement, *qualifiers = parts
                if letter == "o":
                    token = re.match(r"\*\*([a-z_]+)\*\* ", statement)
                    need(token is not None and token[1] in KINDS, "invalid outcome kind")
                    kind = token[1]
                    statement = statement[token.end():]
                fields["statement"] = plain(statement)
                for qualifier in qualifiers:
                    label, equals, value = qualifier.partition("=")
                    name = label.lower()
                    need(letter == "o" and equals and label == name.capitalize()
                         and name in QUALIFIERS and name not in fields, "invalid qualifier")
                    fields[name] = plain(value)
                need(list(fields) == [key for key in FIELDS if key in fields], "qualifier order")
            parsed.append({"id": ident, "kind": kind, "fields": fields, "links": links, "indent": indent})
        need(count and lines[position:position + 1] == [""], "empty list or missing blank line")
        position += 1
    need(position == len(lines), "extra guide lines")
    return parsed


class AnchorIds(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = Counter()

    def handle_starttag(self, tag, attributes):
        for name, value in attributes:
            if name == "id" or (tag == "a" and name == "name"):
                self.active[value] += 1


def framing(marked, facts, version=4):
    lines = marked.split("\n")
    opening = re.fullmatch(r"<!--(mdfy-v3-(0|[1-9][0-9]*)-)guide-->", lines[0])
    need(opening is not None and lines[1] == "" and lines[-1] == "", "guide framing")
    prefix = opening[1]
    stop = lines.index(f"<!--{prefix}guide-end-->")
    guide = topic_rows(lines[2:stop], prefix) if version == 6 else guide_rows(lines[2:stop], prefix, facts)
    source = bytearray()
    fragments = []
    active = [lines[0], lines[stop]]
    position = stop + 1
    index_open = f"<!--{prefix}index"
    while lines[position] != index_open:
        n = len(fragments) + 1
        anchor = f"{prefix}f{n}"
        start = f'<!--{prefix}open-f{n}--><a id="{anchor}"></a>'
        end = f"<!--{prefix}close-f{n}-->"
        need(lines[position] == start, "fragment opening")
        position += 1
        close = lines.index(end, position)
        need(close >= position + 2 and lines[close - 1] == "", "fragment padding")
        chunk = "\n".join(lines[position:close - 1]).encode()
        need(chunk, "empty fragment")
        fragments.append({"id": n, "start": len(source), "end": len(source) + len(chunk),
                          "source": chunk, "anchor": anchor, "annotations": {}})
        source.extend(chunk)
        position = close + 1
        active.extend((start, end))
    need(fragments and lines[-2] == f"{prefix}index-end-->", "appendix framing")
    body = bytes(source)
    need(prefix.encode() not in body and all(f"mdfy-v3-{i}-".encode() in body for i in range(int(opening[2]))),
         "nonminimal or colliding prefix")
    # CommonMark HTML tokens independently establish that authored markup does not absorb wrappers.
    renderer = MarkdownIt("commonmark", {"html": True, "inline_definitions": True}).enable("table")
    environment = {}
    tokens = renderer.parse(marked, environment)
    ids = AnchorIds()
    ids.feed(renderer.renderer.render(tokens, renderer.options, environment))
    ids.close()
    need(all(ids.active[row["anchor"]] == 1 for row in fragments), "ambiguous or inactive rendered anchor")
    html = [token.content.rstrip("\n") for token in tokens if token.type == "html_block"]
    need(all(html.count(marker) == 1 for marker in active), "inactive or swallowed fragment marker")
    targets = []
    for token in tokens:
        if token.map and token.map[0] < stop and token.type == "inline":
            targets.extend(child.attrGet("href") for child in token.children if child.type == "link_open")
    need(targets == [f"#{prefix}f{number}" for row in guide for number in row["links"]],
         "inactive or extra visible guide link")
    appendix = "\n".join(lines[position:-1])
    need(html.count(appendix) == 1, "inactive or swallowed appendix")
    return body, fragments, guide, list(records(lines[position + 1:-2]))


def fragment_records(rows, fragments, runs):
    spans = {}
    run_starts = [lo for lo, _ in runs]
    position = 0
    for fragment in fragments:
        n = fragment["id"]
        row = rows[position]
        position += 1
        expected = ["fragment", n, fragment["start"], fragment["end"]]
        need(len(row) == 5 and row[:4] == expected and all(integer(x) for x in row[1:4]),
             "fragment byte partition")
        combined = fragment["annotations"]
        previous = None
        while True:
            sections = row[-1]
            need(isinstance(sections, dict) and list(sections) == [s for s in SECTIONS if s in sections],
                 "fragment section types or order")
            for key, tuples in sections.items():
                need(isinstance(tuples, list) and tuples and all(isinstance(t, list) for t in tuples),
                     "empty or malformed tuple group")
                need(not combined or SECTIONS.index(key) >= SECTIONS.index(next(reversed(combined))),
                     "section continuation order")
                if previous is not None:
                    expanded = {s: ts[:] for s, ts in previous[-1].items()}
                    expanded.setdefault(key, []).append(tuples[0])
                    need(len(encode([*previous[:-1], expanded]).encode()) > LINE_LIMIT,
                         "nonmaximal fragment record packing")
                    previous = None
                combined.setdefault(key, []).extend(tuples)
            if position == len(rows) or rows[position][0] != "more":
                break
            previous = row
            row = rows[position]
            position += 1
            need(len(row) == 3 and integer(row[1]) and row[1] == n and row[2], "invalid fragment continuation")
        last = (-1, -1)
        for row in combined.get("spans", []):
            need(len(row) == 3 and all(integer(x) for x in row), "span arity or type")
            span, start, end = row
            raw = fragment["source"]
            need(span == len(spans) + 1 and (start, end) > last and 0 <= start < end <= len(raw),
                 "span order, uniqueness or outside fragment")
            run = bisect_right(run_starts, fragment["start"] + start) - 1
            need(run >= 0 and fragment["start"] + end <= runs[run][1], "invalid eligible runs")
            literal = raw[start:end].decode()
            spans[span] = {"id": span, "fragment": n, "start": start, "end": end, "text": literal}
            last = (start, end)
    return position, spans


def read_note(markdown: str | bytes):
    """Recover typed guide, fragments, native evidence and local graph from an offline v3 note."""
    try:
        return _read(markdown)
    except (IndexError, KeyError, TypeError, OverflowError, yaml.YAMLError) as exc:
        raise ValueError("malformed compact note") from exc


def _read(markdown):
    raw = markdown.encode() if isinstance(markdown, str) else markdown
    content = raw.decode()
    need(content.startswith("---\n") and "\r" not in content, "YAML opening or newline format")
    yaml_block, marked = content[4:].split("\n---\n\n", 1)
    header = yaml.safe_load(yaml_block)
    need(isinstance(header, dict) and isinstance(header["kind"], str) and header["kind"]
         and type(header["section_map_version"]) is int and header["section_map_version"] in (3, 4, 6)
         and type(header["evidence_version"]) is int and header["evidence_version"] == 2,
         "wrong header version or kind")
    version = header["section_map_version"]
    facts = version in (4, 6)
    legacy_fields = {"section_toc", "fragment_map", "chapters", "synthesis"}
    if header["kind"] != "image":
        legacy_fields.add("document_credits")
    need(not (legacy_fields & header.keys()), "legacy data in v3 header")
    source, fragments, guide, rows = framing(marked, facts, version)
    need(sha256(source).hexdigest() == header["unmarked_body_sha256"], "unmarked body digest mismatch")
    runs = eligible_runs(header, source)
    position, spans = fragment_records(rows, fragments, runs)
    if version == 6:
        guide = header_entries(header, guide, re.match(r"<!--(mdfy-v3-(?:0|[1-9][0-9]*)-)guide-->", marked)[1], len(fragments))
    note_id = sha256(raw).hexdigest()
    nodes, edges = {}, []

    def node(key, **fields):
        nodes[f"{note_id}/{key}"] = fields

    def edge(origin, role, target):
        edges.append((f"{note_id}/{origin}", role, f"{note_id}/{target}"))

    def refs(ids, fragment=None):
        need(isinstance(ids, list) and ids and all(integer(i) and i in spans for i in ids)
             and sorted(set(ids)) == ids, "missing, dangling or noncanonical evidence")
        need(fragment is None or all(spans[i]["fragment"] == fragment for i in ids), "evidence outside fragment")
        return ids

    def attach(origin, role, ids):
        for ref in ids:
            edge(origin, role, f"span/{ref}")

    def values(*parts):
        need(all(isinstance(value, str) and value and " ".join(value.split()) == value
                 for value in parts), "invalid annotation value")

    for span, info in spans.items():
        node(f"span/{span}", **info)
        edge(f"span/{span}", "source", f"fragment/{info['fragment']}")
    for fragment in fragments:
        n = fragment["id"]
        fragment_key = f"fragment/{n}"
        node(fragment_key, start=fragment["start"], end=fragment["end"], anchor=fragment["anchor"])
        for section, tuples in fragment["annotations"].items():
            if section == "spans":
                continue
            last = None
            for ordinal, row in enumerate(tuples, 1):
                need(integer(row[0]) and row[0] == ordinal, "annotation ordinal")
                kind = section[:-1]
                key = f"{kind}/{n}/{ordinal}"
                attrs = None
                if section == "cues":
                    _, cue, ids = row
                    need(cue in {"speaker", "time"} and len(refs(ids)) == 1, "invalid cue")
                    need(spans[ids[0]]["fragment"] == n or
                         cue == "speaker" and spans[ids[0]]["fragment"] < n, "invalid continued cue")
                    node(key, kind=cue, value=spans[ids[0]]["text"])
                elif section == "claims":
                    _, subject, relation, obj, ids, attribution = row
                    values(subject, relation, obj)
                    refs(ids, n)
                    node(key, subject=subject, relation=relation, object=obj)
                    if attribution is not None:
                        attr, attrs = attribution
                        values(attr)
                        refs(attrs)
                        nodes[f"{note_id}/{key}"]["attribution"] = attr
                        attach(key, "attribution", attrs)
                elif section == "concepts":
                    _, label, ids = row
                    values(label)
                    refs(ids, n)
                    node(key, label=label)
                else:
                    _, ref = row
                    ids = refs([ref], n)
                    node(key, value=spans[ref]["text"])
                ordering = (min(ids[0], attrs[0]) if attrs else ids[0], encode(row[1:]).encode())
                need(last is None or ordering > last, "duplicate or unsorted annotation")
                last = ordering
                edge(key, "fragment", fragment_key)
                attach(key, "evidence", ids)

    credits = []
    previous = None
    singleton_roles = set()
    while position < len(rows) and rows[position][0] == "credit":
        _, role, value, ids = rows[position]
        position += 1
        need(role in ROLES and role not in singleton_roles, "unknown or duplicate singleton credit role")
        if role != "author":
            singleton_roles.add(role)
        refs(ids)
        values(value)
        ordering = (ROLES.index(role), ids[0])
        need(previous is None or ordering >= previous, "out-of-order credit")
        previous = ordering
        credits.append({"role": role, "value": value, "evidence": ids})
        key = f"credit/{len(credits)}"
        node(key, role=role, value=value)
        attach(key, "evidence", ids)

    seen_bindings = set()
    topic = 0
    for entry in guide:
        topic += entry["id"][0] == "t"
        marker, ident, kind, fields = rows[position]
        position += 1
        need(marker == "guide" and ident == entry["id"] and kind == entry["kind"]
             and isinstance(fields, dict), "guide binding out of order or invalid")
        if not fields:
            position, fields = binding_continuations(rows, position, entry, refs)
        need(list(fields) == list(entry["fields"]), "guide field lacks evidence or is not visible")
        links = set()
        key = f"guide/{ident}"
        node(key, kind=kind, **entry["fields"])
        if ident[0] == "k" and kind != "identity":
            edge(key, "topic", f"guide/{entry['topic']}" if version == 6 else f"guide/t{topic}")
        for field, value in fields.items():
            if field == "keywords":
                need(isinstance(value, list) and len(value) == len(entry["fields"][field]),
                     "keyword evidence cardinality")
                groups = value
            else:
                groups = [value]
            for ids in groups:
                refs(ids)
                attach(key, field, ids)
                links.update(spans[i]["fragment"] for i in ids)
        if ident[0] == "p":
            # A part's anchors are a range (DEC-078): its spans lie between its first and its last fragment.
            need(links and entry["links"][0] <= min(links) and max(links) <= entry["links"][-1],
                 "part span outside the part's fragments")
        else:
            need(sorted(links) == entry["links"], "guide links disagree with typed bindings")
        binding = encode([ident[0], kind, entry["fields"], fields])
        need(binding not in seen_bindings, "duplicate guide row")
        seen_bindings.add(binding)
        entry["evidence"] = fields
    need(position == len(rows), "unexpected trailing records")
    if version == 6:
        check_facts(guide, credits, spans, nested_topics=True)
        need(dates_of(header, guide) == header.get("dates", []), "dates differ from the items")
    elif facts:
        check_facts(guide, credits, spans)
    return {**({"dates": header.get("dates", [])} if version == 6 else {}),
            **({"parts": header["parts"]} if version == 6 and "parts" in header else {}), "source": source, "header": header, "fragments": fragments, "spans": spans,
            "guide": guide, "credits": credits, "graph": {"nodes": nodes, "edges": edges},
            "markdown_sha256": note_id, **({"eligible_runs": runs} if "eligible_runs" in header
                                          else {"eligible_start": runs[0][0] if runs else len(source)})}


def literal(value, ids, spans):
    need(holds(value, " ".join(spans[i]["text"] for i in sorted(ids))), "value is not a literal of its source")


def check_facts(guide, credits, spans, nested_topics=False):
    """SPEC-020: identity rows before the first topic, other facts under a topic, each by its kind's fields;
    literal values; order and the identity row of every credit. Caps bind the writer only."""
    credit_keys = [(c["role"], c["value"], tuple(c["evidence"])) for c in credits]
    matched = Counter()
    topic = 0
    identity_order = []
    nested = {}
    last = 0
    for entry in guide:
        letter = entry["id"][0]
        topic += letter == "t"
        if letter != "k":
            continue
        if nested_topics:
            # Version 6: every fact follows every topic row; a content fact names its topic.
            number = int(entry["topic"][1:]) if "topic" in entry else 0
            if number:
                need(number >= last, "fact row order by topic")
                last = number
            else:
                need(last == 0, "identity row after a content fact")
            topic = number
        kind, fields, ids = entry["kind"], entry["fields"], entry["evidence"]
        names = set(fields)
        low = min(i for found in ids.values() for i in found)
        if kind == "identity":
            need(topic == 0, "identity row after a topic row")
            main = names & set(IDENTITY)
            need(len(main) == 1 and names - main <= ({"role"} if "party" in main else set()), "identity fields")
            group = next(iter(main))
            key = (group, fields[group], tuple(ids[group]))
            if key in credit_keys and names == {group}:
                matched[key] += 1
            else:
                for name in names:
                    literal(fields[name], ids[name], spans)
            identity_order.append((IDENTITY.index(group), low, encode([kind, fields, ids]).encode()))
        else:
            need(topic > 0, "fact row before a topic row")
            required = {"statement", *REQUIRED[kind]}
            need(required <= names <= required | set(OPTIONAL.get(kind, ())), "fact fields")
            for name in names - {"statement"}:
                literal(fields[name], ids[name], spans)
            nested.setdefault(topic, []).append((low, encode([kind, fields, ids]).encode()))
    need(all(matched[key] == 1 for key in credit_keys), "credit without its identity row")
    need(identity_order == sorted(identity_order), "identity row order")
    need(all(rows == sorted(rows) for rows in nested.values()), "fact row order")


def binding_continuations(rows, position, entry, refs):
    fields = {}
    previous = None
    previous_line = None
    while position < len(rows) and rows[position][0] == "guide-more":
        line = rows[position]
        _, ident, field, ordinal, ids = line
        position += 1
        need(ident == entry["id"] and field in entry["fields"], "unknown guide continuation")
        refs(ids)
        if field == "keywords":
            need(integer(ordinal) and 1 <= ordinal <= len(entry["fields"][field]), "keyword ordinal")
            groups = fields.setdefault(field, [[] for _ in entry["fields"][field]])
            target = groups[ordinal - 1]
        else:
            need(ordinal is None, "ordinal on non-keyword field")
            target = fields.setdefault(field, [])
        order = (FIELDS.index(field), ordinal or 0)
        need(previous is None or order >= previous, "guide continuation ordering")
        if order == previous:
            need(target[-1] < ids[0] and
                 len(encode([*previous_line[:-1], previous_line[-1] + ids[:1]]).encode()) > LINE_LIMIT,
                 "nonmaximal or repeated guide continuation")
        target.extend(ids)
        previous = order
        previous_line = line
    need(len(encode(["guide", entry["id"], entry["kind"], fields]).encode()) > LINE_LIMIT,
         "unnecessary guide continuation")
    return position, fields


# -- evidence back to source bytes (SPEC-023, "Evidence and source bytes") ----------------------


@lru_cache(maxsize=8)
def _units(encoding, source):
    """Parallel offset lists of the source's units: (body byte offsets, source byte offsets), each ending with the
    total. A unit is one decoded character, or a CR LF pair; a bare CR and a CR LF give the body one LF."""
    mark = 2 if encoding.startswith("utf-16") else 3 if source.startswith(b"\xef\xbb\xbf") and encoding == "utf-8" else 0
    codec = {"windows-1251": "cp1251", "windows-1252": "cp1252"}.get(encoding, encoding)
    text = source[mark:].decode(codec)
    single = codec in ("cp1251", "cp1252")
    body, raw = [0], [mark]
    position = 0
    while position < len(text):
        char = text[position]
        width = 1 if single else len(char.encode(codec))
        if char == "\r" and text.startswith("\r\n", position):
            width += 1 if single else len("\n".encode(codec))
            position += 1
            char = "\n"
        elif char == "\r":
            char = "\n"
        position += 1
        body.append(body[-1] + len(char.encode()))
        raw.append(raw[-1] + width)
    return body, raw


def source_range(header, source, start, end):
    """The source byte range `(first, stop)` of the body range `[start, end)` (half-open UTF-8 byte offsets in the
    unmarked normalized body), given the note's header and the source bytes (`sha256` in the header names them).

    The range starts at the first byte of the unit that holds body byte `start` and stops after the unit that holds
    body byte `end - 1`; an empty range at `start` maps to the first byte of that unit, or to the source end."""
    encoding = header.get("source_encoding", "utf-8")
    body, raw = _units(encoding, bytes(source))
    need(0 <= start <= end <= body[-1], "range outside the body")
    first = bisect_right(body, start) - 1
    if start == end:
        return raw[first], raw[first]
    last = bisect_right(body, end - 1) - 1
    return raw[first], raw[last + 1]
