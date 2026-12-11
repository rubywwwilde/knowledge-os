"""The header items of the new note versions (SPEC-073): records with anchors, derived dates and anchor rules.

Compact notes (`section_map_version: 6`), speech notes (`speech_guide_version: 5`) and PDF notes
(`fact_version: 2`) keep what Enrich knows as header records. This module builds them from the rows the
writers already choose, and holds the one rule for an anchor: compact `mdfy-v3-N-fK`, speech
`speech-sA..speech-sB`, PDF `mdfy-smap-N-K`. Ordering is numeric, never by string.
"""

import re

ITEM_KEYS = ("summary_points", "topics", "parts", "facts", "outcomes", "dates")
DATE_FIELDS = ("date", "period", "due")


def anchor_key(anchor):
    """The numeric order of an anchor of any family (the integers it names, in reading order)."""
    return tuple(int(part) for part in re.findall(r"[0-9]+", anchor))


def ordinals(support):
    """The fragment (compact) or segment (speech) ordinals an item's support reaches."""
    found = set()
    for name, refs in support.items():
        for item in refs if name == "keywords" else [refs]:
            found.update(ref[0] for ref in item)
    return found






def _flat(text):
    return " ".join(text.split())


def summary_points(rows, anchors):
    result = []
    for row_id, kind, display, support, *_ in rows:
        item = {"id": row_id, **({"kind": kind} if kind else {}), "statement": display["statement"]}
        result.append({**item, "anchors": anchors(ordinals(support))})
    return result


def topics(rows, anchors, part_of=None):
    """`part_of` (SPEC-076) maps a topic id to its part id; it is given for every topic or for none."""
    result = []
    for row_id, _, display, support, *_ in rows:
        item = {"id": row_id, **({"part": part_of[row_id]} if part_of is not None else {}),
                "title": display["title"], "description": display["description"]}
        if "keywords" in display:
            item["keywords"] = list(display["keywords"])
        result.append({**item, "anchors": anchors(ordinals(support))})
    return result


def parts(rows, anchors):
    """The `parts` items (SPEC-076, DEC-078). `rows` are `(id, display, first, last)`: the part's id, its visible
    `title` and optional `summary`, and its first and last fragment (the extent of its topics). A part's anchors are
    that range's two ends (one anchor when they are the same fragment), not every fragment its evidence touches."""
    return [{"id": row_id, "title": display["title"], **({"summary": display["summary"]} if "summary" in display else {}),
             "anchors": anchors({first, last})} for row_id, display, first, last in rows]


def facts(rows, anchors, topic_of=None):
    """`rows` are fact rows (`id`, `kind`, `values`, optional `statement`, `support`) in header order;
    `topic_of(row)` names the topic id of a content fact."""
    result = []
    for row in rows:
        item = {"id": row["id"], "kind": row["kind"]}
        if row["kind"] != "identity" and topic_of is not None:
            item["topic"] = topic_of(row)
        if "statement" in row:
            item["statement"] = row["statement"]
        item.update(row["values"])
        result.append({**item, "anchors": anchors(ordinals(row["support"]))})
    return result


def outcomes(rows, anchors):
    result = []
    for row_id, kind, display, support, *_ in rows:
        result.append({"id": row_id, "kind": kind, **display, "anchors": anchors(ordinals(support))})
    return result


def _value(field):
    return field["value"] if isinstance(field, dict) else field






def cited(fields):
    """The distinct anchors the header items cite."""
    return {anchor for name in ITEM_KEYS for item in fields.get(name, ()) for anchor in item["anchors"]}




def counts(fields):
    """Counts of the `NOTE_HEADER_WRITTEN` event."""
    items = {name: len(fields.get(name, ())) for name in ITEM_KEYS}
    return {**items, "facts_identity": sum(item["kind"] == "identity" for item in fields.get("facts", ())),
            "anchors": len(cited(fields)), "part_spans_dropped": getattr(fields, "part_spans_dropped", 0)}


def header_text(markdown):
    """The header of a note, both fence lines included."""
    return markdown[:markdown.index("\n---\n\n") + 5]




