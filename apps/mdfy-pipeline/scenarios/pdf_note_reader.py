"""Standalone reader of a PDF note with facts (SPEC-020, SPEC-073). Needs only PyYAML and the note bytes.

`read_note(bytes)` refuses a note without `fact_version: 1` or `2` (version 2 holds the facts as top-level
records with anchors, see `_read_v2`), recovers the unmarked body between the section
markers, checks every fact's evidence against the body, the kind's fields and the literal rule, and requires the
visible Contents rows to equal the published records: the identity rows (every native credit of
`document_credits` and the identity facts of `section_toc`), then each section's other facts, in order. Caps bind
the writer only. It does not re-derive which facts the writer dropped.
"""

import json
import re
import string

import yaml

from literal_rule import holds

KINDS = ("identity", "event", "quantity", "requirement", "target")
IDENTITY = ("title", "author", "date", "period", "party")
FACT_FIELDS = ("force", "target", "value", "amount", "date", "author", "period", "party", "role")
LABELLED = ("title", *FACT_FIELDS)
REQUIRED = {"event": ("date",), "quantity": ("amount",), "requirement": ("force",), "target": ("target",)}
OPTIONAL = {"requirement": ("date",), "target": ("value",)}
COMMENT_ESCAPES = str.maketrans({char: f"\\u{ord(char):04x}" for char in "-<>&"})
FACT_ESCAPES = str.maketrans({c: f"&#{ord(c)};" for c in string.punctuation + "·"})
SECTION_ESCAPES = str.maketrans({c: f"&#{ord(c)};" for c in string.punctuation})


def need(valid, reason):
    if not valid:
        raise ValueError(reason)


def read_note(markdown):
    try:
        return _read(markdown.decode() if isinstance(markdown, bytes) else markdown)
    except (IndexError, KeyError, TypeError, AttributeError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ValueError("malformed pdf note") from error


def _line(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _body(marked, prefix, toc):
    """The unmarked body: the section contents between their markers, checked against the section ranges."""
    start = f"<!--mdfy:toc:{prefix}-->\n"
    end = f"<!--/mdfy:toc:{prefix}-->\n\n"
    need(marked.startswith(start) and marked.count(end) == 1, "contents block")
    contents = marked[len(start):marked.index(end)]
    tagged = marked[marked.index(end) + len(end):].encode()
    pieces = []
    cursor = 0
    for number, (identifier, entry) in enumerate(toc.items(), 1):
        need(identifier == f"{prefix}{number}", "section identifier")
        opening = f'\n\n<a id="{identifier}"></a><!--mdfy:section:{identifier}-->\n\n'.encode()
        closing = f"\n\n<!--/mdfy:section:{identifier}-->\n\n".encode()
        need(tagged.startswith(opening, cursor), "section opening")
        cursor += len(opening)
        stop = tagged.index(closing, cursor)
        pieces.append(tagged[cursor:stop])
        cursor = stop + len(closing)
    need(cursor == len(tagged), "trailing bytes")
    body = b"".join(pieces)
    offset = 0
    for piece, entry in zip(pieces, toc.values(), strict=True):
        need(entry["start_byte"] == offset and entry["end_byte"] == offset + len(piece), "section range")
        offset += len(piece)
    return contents, body


def _fact_text(kind, statement, values):
    labelled = [f"{field.title()}={values[field].translate(FACT_ESCAPES)}" for field in LABELLED if field in values]
    if kind == "identity":
        labelled[0] = f"**identity** {labelled[0]}"
        return " · ".join(labelled)
    return " · ".join([f"**{kind}** {statement.translate(FACT_ESCAPES)}", *labelled])


def _span(record):
    return record["start_byte"], record["end_byte"]


def _fact_values(fact, body, bounds):
    """Check one stored fact and return `(kind, statement or None, values, evidence per field)`."""
    kind = fact["kind"]
    need(kind in KINDS, "unknown fact kind")
    names = {name for name in (*IDENTITY, *FACT_FIELDS) if name in fact}
    if kind == "identity":
        main = names & set(IDENTITY)
        need(len(main) == 1 and names - main <= ({"role"} if "party" in main else set()), "identity fields")
        need("statement" not in fact or fact["statement"] == "" or isinstance(fact["statement"], str), "statement")
    else:
        required = set(REQUIRED[kind])
        need(required <= names <= required | set(OPTIONAL.get(kind, ())), "fact fields")
        need(isinstance(fact["statement"], str) and fact["statement"] == " ".join(fact["statement"].split())
             and 0 < len(fact["statement"]) <= 80, "statement")
    quotes = fact["evidence"]
    need(isinstance(quotes, list) and len(quotes) == 1, "fact evidence")
    for record in quotes:
        _evidence(record, body, bounds)
    need([_span(record) for record in quotes] == sorted(_span(record) for record in quotes), "evidence order")
    values = {}
    evidence = {}
    for name in LABELLED:
        if name not in fact:
            continue
        cell = fact[name]
        need(isinstance(cell, dict) and cell.keys() == {"value", "evidence"} and isinstance(cell["value"], str),
             "value record")
        need(len(cell["evidence"]) == 1 and cell["evidence"][0] in quotes, "value evidence")
        record = cell["evidence"][0]
        need(holds(cell["value"], record["quote"]), "value is not a literal of its source")
        values[name] = cell["value"]
        evidence[name] = [record]
    return kind, fact.get("statement") or None, values, evidence


def _evidence(record, body, bounds):
    need(isinstance(record, dict) and record.keys() == {"quote", "start_byte", "end_byte", "page", "source"}
         and record["source"] == "native" and type(record["page"]) is int and record["page"] >= 1, "evidence record")
    lo, hi = record["start_byte"], record["end_byte"]
    need(type(lo) is int and type(hi) is int and bounds[0] <= lo < hi <= bounds[1], "evidence outside its section")
    need(body[lo:hi] == record["quote"].encode(), "evidence quote differs from the body")


def _position(kind, statement, evidence, quotes):
    records = [*(quotes if kind != "identity" else ()), *(r for items in evidence.values() for r in items)]
    return min(_span(record) for record in records)


def _tie(kind, statement, values, evidence, quotes):
    """The tie-break bytes: the canonical encoding of `[K, values, ranges]` (SPEC-020, order within a Contents row)."""
    ranges = {} if kind == "identity" else {"statement": [list(_span(record)) for record in quotes]}
    ranges.update({name: [list(_span(record)) for record in items] for name, items in evidence.items()})
    shown = {**({"statement": statement} if statement else {}), **values}
    return _line([kind, shown, ranges]).translate(COMMENT_ESCAPES).encode()


def _read(markdown):
    need(markdown.startswith("---\n") and "\r" not in markdown, "YAML opening or newline format")
    block, marked = markdown[4:].split("\n---\n\n", 1)
    header = yaml.safe_load(block)
    need(header.get("kind") == "pdf" and header.get("fact_version") in (1, 2) and header.get("section_map_version") == 1
         and header.get("evidence_version") == 1, "not a PDF note with fact_version 1 or 2")
    toc = header["section_toc"]
    prefix = re.match(r"<!--mdfy:toc:(mdfy-smap-(?:0|[1-9][0-9]*)-)-->\n", marked)[1]
    if header["fact_version"] == 2:
        return _read_v2(header, marked, toc, prefix)
    contents, body = _body(marked, prefix, toc)
    credits = header.get("document_credits", {})
    identity = []  # (group, position, row)
    nested = {}
    seen = set()
    for identifier, entry in toc.items():
        rows = []
        previous = None
        for ordinal, fact in enumerate(entry.get("facts", ()), 1):
            need(re.fullmatch(re.escape(identifier) + r"\.k[1-9][0-9]*", fact["id"]), "fact identifier")
            need(fact["id"] not in seen, "repeated fact identifier")
            seen.add(fact["id"])
            kind, statement, values, evidence = _fact_values(fact, body, (entry["start_byte"], entry["end_byte"]))
            position = _position(kind, statement, evidence, fact["evidence"])
            row = {"kind": kind, "statement": statement, "values": values}
            if kind == "identity":
                group = next(name for name in IDENTITY if name in values)
                identity.append((IDENTITY.index(group), (position, _tie(kind, None, values, evidence, [])), row))
            else:
                key = (position, _tie(kind, statement, values, evidence, fact["evidence"]))
                need(previous is None or key >= previous, "fact order")
                previous = key
                rows.append(row)
        nested[identifier] = rows
    for role, items in (("title", [credits.get("title")]), ("author", credits.get("authors", [])),
                        ("date", [credits.get("date")])):
        for item in filter(None, items):
            if item["evidence"].get("source") == "native":
                identity.append((IDENTITY.index(role),
                                 (min(_span(item["evidence"])),
                                  _tie("identity", None, {role: item["value"]}, {role: [item["evidence"]]}, [])),
                                 {"kind": "identity", "statement": None, "values": {role: item["value"]}}))
    identity.sort(key=lambda item: item[:2])
    keys = [(row["kind"], tuple(row["values"].items()), position) for _, position, row in identity]
    need(len(keys) == len(set(keys)), "repeated identity row")
    expected = []
    if identity:
        expected.extend(f"- {_fact_text('identity', None, row['values'])}" for _, _, row in identity)
        expected.append("")
    for number, (identifier, entry) in enumerate(toc.items(), 1):
        keywords = ", ".join(word.translate(SECTION_ESCAPES) for word in entry["keywords"])
        expected.append(f"{number}. [{entry['title'].translate(SECTION_ESCAPES)}]({entry['anchor']}) — "
                        f"{entry['summary'].translate(SECTION_ESCAPES)} — Keywords: {keywords}")
        expected.extend(f"{' ' * (len(str(number)) + 2)}- {_fact_text(row['kind'], row['statement'], row['values'])}"
                        for row in nested[identifier])
    need(contents == "\n## Contents\n\n" + "\n".join(expected) + "\n\n", "visible rows differ from the records")
    return {"header": header, "body": body, "identity": [row for _, _, row in identity], "facts": nested}


RECORD_ORDER = ("id", "kind", "source", "topic", "statement", "evidence", *FACT_FIELDS, "title", "anchors")
CREDIT_ORDER = ("id", "kind", "source", *LABELLED, "anchors")
ANCHOR = re.compile(r"mdfy-smap-(0|[1-9][0-9]*)-([1-9][0-9]*)")


def _anchor_key(anchor):
    return tuple(int(part) for part in re.findall(r"[0-9]+", anchor))


def _spans(record):
    spans = []
    for name, value in record.items():
        if name == "evidence":
            spans.extend(_span(item) for item in value)
        elif isinstance(value, dict) and "evidence" in value:
            evidence = value["evidence"]
            spans.extend(_span(item) for item in (evidence if isinstance(evidence, list) else [evidence]))
    return spans


def _read_v2(header, marked, toc, prefix):
    """Fact version 2: top-level `facts` with anchors; the visible Contents holds the section rows only."""
    need(all("facts" not in entry for entry in toc.values()), "facts inside a section")
    contents, body = _body(marked, prefix, toc)
    rows = [f"{number}. [{entry['title'].translate(SECTION_ESCAPES)}]({entry['anchor']})"
            for number, entry in enumerate(toc.values(), 1)]
    need(contents == "\n## Contents\n\n" + "\n".join(rows) + "\n\n", "visible rows differ from the sections")
    nonce = prefix[len("mdfy-smap-"):-1]
    sections = [(identifier, entry["start_byte"], entry["end_byte"]) for identifier, entry in toc.items()]
    credits = header.get("document_credits", {})
    native = {}
    for role, items in (("title", [credits.get("title")]), ("author", credits.get("authors", [])),
                        ("date", [credits.get("date")])):
        for item in filter(None, items):
            if item["evidence"].get("source") == "native":
                native[(role, item["value"], json.dumps(item["evidence"], sort_keys=True))] = item
    facts = header.get("facts", [])
    need(isinstance(facts, list) and (facts or "facts" not in header), "facts list")
    identity, nested, credit_keys, seen_keys, previous = [], {}, set(), set(), None
    order_identity, content_order, last_section = [], {}, 0
    for number, record in enumerate(facts, 1):
        need(isinstance(record, dict) and record.get("id") == f"k{number}", "fact identifier")
        source = record.get("source")
        need(source in ("credit", "fact") and record.get("kind") in KINDS, "fact source or kind")
        order = CREDIT_ORDER if source == "credit" else RECORD_ORDER
        need(list(record) == [key for key in order if key in record] and "anchors" in record, "fact keys or order")
        if source == "credit":
            need(record["kind"] == "identity" and "topic" not in record, "credit record kind")
            (role,) = [name for name in LABELLED if name in record]
            need(role in ROLES_OF_CREDITS, "credit record field")
            cell = record[role]
            need(isinstance(cell, dict) and cell.keys() == {"value", "evidence"}, "value record")
            key = (role, cell["value"], json.dumps(cell["evidence"], sort_keys=True))
            need(key in native and key not in credit_keys, "credit record differs from document_credits")
            credit_keys.add(key)
            _evidence(cell["evidence"], body, (0, len(body)))
            kind, statement, values = "identity", None, {role: cell["value"]}
            evidence = {role: [cell["evidence"]]}
            quotes = []
        else:
            need(record.get("topic") in toc, "fact topic")
            kind, statement, values, evidence = _fact_values(
                record, body, (toc[record["topic"]]["start_byte"], toc[record["topic"]]["end_byte"]))
            quotes = record["evidence"]
        position = _position(kind, statement, evidence, quotes)
        row = {"kind": kind, "statement": statement, "values": values}
        tie = _tie(kind, statement, values, evidence, quotes)
        found = sorted({identifier for lo, hi in _spans(record) for identifier, start, end in sections
                        if start < hi and lo < end}, key=_anchor_key)
        anchors = record["anchors"]
        need(isinstance(anchors, list) and anchors and all(isinstance(a, str) and ANCHOR.fullmatch(a) and
                                                          ANCHOR.fullmatch(a)[1] == nonce for a in anchors)
             and anchors == found, "anchors differ from the evidence")
        if kind == "identity":
            need(not content_order, "identity after a content fact")
            group = next(name for name in IDENTITY if name in values)
            order_identity.append((IDENTITY.index(group), (position, tie)))
            identity.append(row)
            seen_keys.add((kind, tuple(values.items()), position))
        else:
            need(source == "fact", "content record source")
            index = list(toc).index(record["topic"]) + 1
            need(index >= last_section, "fact order by section")
            if index != last_section:
                previous = None
            last_section = index
            need(previous is None or (position, tie) >= previous, "fact order")
            previous = (position, tie)
            content_order[number] = True
            nested.setdefault(record["topic"], []).append(row)
    need(order_identity == sorted(order_identity), "identity row order")
    need(credit_keys == set(native), "credit without its identity record")
    need(len(seen_keys) == len(identity), "repeated identity row")
    items = [(record["id"], record) for record in facts]
    found = {}
    for _, record in items:
        for name in ("date", "period"):
            if name in record:
                carriers = found.setdefault(" ".join(record[name]["value"].split()), [])
                if record not in carriers:
                    carriers.append(record)
    expected = [{"id": f"d{n}", "date": literal, "items": [r["id"] for r in carriers],
                 "anchors": sorted({a for r in carriers for a in r["anchors"]}, key=_anchor_key)}
                for n, (literal, carriers) in enumerate(found.items(), 1)]
    need(header.get("dates", []) == expected, "dates differ from the records")
    return {"header": header, "body": body, "identity": identity, "facts": nested, "dates": expected}


ROLES_OF_CREDITS = ("title", "author", "date")
