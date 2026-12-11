"""SPEC-097 base generator: invented format-2 notes written straight from parts 2 and 5 of the specification.

It does not use the writer (`harness_validation._render`): part R's readers, the server, search and the graph are tested on
what it makes, so a fault of the writer cannot hide a fault of a reader. Only invented text goes in.

    from spec097_base_generator import make_note
    raw = make_note(source, cuts=[0, 120], sections=[...], points=[...], ...)

`source` is text. `cuts` are the byte starts of the fragments (the first is 0). Each item row names its quotes; `at` is the
first occurrence of each quote in the source and `anchors` are the fragments those ranges touch. Block form B marks every
fragment, `navigation` follows the sections.
"""

import json
import re
from hashlib import sha256

ENVELOPE = (("kind", "text"), ("media_type", "text/markdown"), ("sha256", "a" * 64), ("size_bytes", 1), ("converter", "invented"))
BANNED = set('[]|#^"\\')


def _json(value):
    """The flow form of part 2: JSON, characters kept, U+007F to U+009F escaped."""
    return re.sub("[\x7f-\x9f]", lambda found: f"\\u{ord(found[0]):04x}", json.dumps(value, ensure_ascii=False))


def _scalar(key, value):
    """One YAML line `key: value` of a plain scalar, quoted when the text needs it."""
    if isinstance(value, bool) or isinstance(value, int):
        return f"{key}: {str(value).lower() if isinstance(value, bool) else value}"
    text = str(value)
    if (text == "" or text != text.strip() or re.match(r"[-?:,\[\]{}#&*!|>'\"%@`]", text) or ": " in text or " #" in text
            or text.lower() in ("true", "false", "null", "yes", "no", "on", "off", "~")
            or re.fullmatch(r"[-+]?[0-9][0-9_.:e+-]*", text)):
        return f"{key}: " + _json(text) if "'" in text else f"{key}: '{text}'"
    return f"{key}: {text}"


def _at(body, quotes):
    found = []
    for quote in quotes:
        start = body.index(quote.encode())
        found.append([start, start + len(quote.encode())])
    return sorted(found)


def make_note(source, *, cuts=(0,), prefix="mdfy-v3-0-", doc_type="document", summary="An invented work.", title=None,
              date=None, author=None, credit_ranges=None, eligible_runs=None, section_map="model", sections=(), points=(),
              topics=(), outcomes=(), mentions=(), navigation=True, extra=None):
    """The bytes of a format-2 note. `sections` are dicts with level, title, anchor_fragment (1-based), title_from (default
    model), optional title_range, gist, keywords. Rows: points `{"statement", "quotes"}`; topics `{"title", "description",
    "keywords", "quotes"}`; outcomes `{"kind", "statement", "actor", "due", "quotes"}`; mentions `{"name", "type", "quotes"}`."""
    body = source.encode("utf-8")
    starts = list(cuts)
    ends = [*starts[1:], len(body)]
    rows = ["---"]
    for key, value in ENVELOPE:
        rows.append(_scalar(key, value))
    rows.append(_scalar("enriched_by", "invented-model"))
    rows.append("enrich_format_version: 2")
    rows.append(_scalar("source_sha256", "sha256:" + sha256(body).hexdigest()))
    rows.append(f"source_bytes: {len(body)}")
    if eligible_runs is not None:
        rows.append("eligible_runs: " + json.dumps([list(r) for r in eligible_runs]))
    if credit_ranges:
        rows.append("credit_ranges: " + json.dumps(credit_ranges))
    rows.append(f"doc_type: {doc_type}")
    for key, value in (("title", title), ("author", author), ("date", date)):
        if value is not None:
            rows.append(_scalar(key, value))
    rows.append(_scalar("summary", summary))
    if sections:
        rows.append(f"section_map: {section_map}")
        rows.append("sections:")
        for number, item in enumerate(sections, 1):
            how = item.get("title_from", "model")
            anchor = f"{prefix}f{item['anchor_fragment']}"
            title_text = item["title"] if how != "none" else f"§{item['anchor_fragment']}"
            rows.append(f"- id: s{number}")
            rows.append(f"  level: {item['level']}")
            rows.append("  " + _scalar("title", title_text))
            rows.append(f"  anchor: {anchor}")
            rows.append(f"  title_from: {how}")
            if "title_range" in item:
                rows.append("  title_range: " + json.dumps(list(item["title_range"])))
            if item.get("gist"):
                rows.append("  " + _scalar("gist", item["gist"]))
            if item.get("keywords"):
                rows.append("  keywords: " + _json(item["keywords"]))

    def group(name, prefix_letter, items, keys):
        if not items:
            return
        rows.append(f"{name}:")
        for number, item in enumerate(items, 1):
            at = _at(body, item["quotes"])
            anchors = [f"{prefix}f{n}" for n, (left, right) in enumerate(zip(starts, ends), 1)
                       if any(left < b and a < right for a, b in at)]
            rows.append(f"- id: {prefix_letter}{number}")
            rows.append("  anchors: " + _json(anchors))
            rows.append("  at: " + json.dumps(at))
            for key in keys:
                if key in item:
                    rows.append("  " + (f"{key}: " + _json(item[key]) if key == "keywords" else _scalar(key, item[key])))

    group("summary_points", "b", points, ("statement",))
    group("topics", "t", topics, ("title", "description", "keywords"))
    group("outcomes", "o", outcomes, ("kind", "statement", "actor", "due"))
    group("mentions", "m", mentions, ("name", "type"))
    if sections and navigation:
        rows.append("navigation:")
        for number, item in enumerate(sections, 1):
            how = item.get("title_from", "model")
            title_text = item["title"] if how != "none" else f"§{item['anchor_fragment']}"
            shown = title_text if not any(c in BANNED for c in title_text) else f"§{item['anchor_fragment']}"
            rows.append("- " + json.dumps(f"[[#^{prefix}f{item['anchor_fragment']}|{shown}]]", ensure_ascii=False))
    for line in extra or ():
        rows.append(line)
    out = ("\n".join(rows) + "\n---\n\n").encode("utf-8")
    for number, (left, right) in enumerate(zip(starts, ends), 1):
        payload = body[left:right]
        out += (f'<!--{prefix}open-f{number}--><a id="{prefix}f{number}"></a>\n^{prefix}f{number}\n\n').encode()
        out += payload + (b"" if payload.endswith(b"\n") else b"\n")
        out += f"<!--{prefix}close-f{number}-->\n".encode()
    return out
