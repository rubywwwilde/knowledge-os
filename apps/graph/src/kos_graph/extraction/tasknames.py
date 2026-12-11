"""SPEC-069 amendment 37, item 3: a task is named by its action, without its doer. The prompt decides the name; code only warns.

After the links (the staged links stage, a Harness answer's links, or the single answer's links), each Task item with an `assigned_to`
link is checked: its name holds the doer when one of its words equals, by the normalised, Latin or stem key, a word of a strong form of
the link's endpoint (the endpoint item's name and aliases, or the known object's strong forms, the owner's included). The draft item
gains `name_has_doer: true`; the run logs `TASK_NAME_HAS_DOER` once with the count. The name is never rewritten.
"""

from __future__ import annotations

from kos_graph.extraction.draft import ikey
from kos_graph.extraction.normalize import latin_key, normalise, stem_word

TASK = "task"
LINK = "assigned_to"


def _word_keys(text: str) -> set:
    keys = set()
    for word in normalise(text).split(" "):
        if word:
            keys.update({("n", word), ("l", latin_key(word)), ("s", stem_word(word))})
    return keys


def _endpoint_forms(ref: str, items_by_id: dict, labels: dict, index) -> list:
    item = items_by_id.get(ref)
    if item is not None and item["kind"] == "object":
        return [item["name"], *item.get("aliases", [])]
    object_id = labels.get(ref, ref)
    known = index.get(object_id) if index is not None else None
    return list(known.strong_forms()) if known is not None else []


def check(items: list, index, labels: dict) -> int:
    """Marks each Task item whose name holds a word of its doer's strong forms (`name_has_doer: true`); returns the count."""
    live = [i for i in items if not i.get("dropped")]
    by_id = {}
    for item in live:
        by_id[item["id"]] = item
        by_id.setdefault(ikey(item), item)
    count = 0
    for item in live:
        if item["kind"] != "object" or item.get("type") != TASK:
            continue
        name_keys = _word_keys(item["name"])
        own = {item["id"], ikey(item)}
        doers = [i["to"] for i in live if i["kind"] == "link" and i.get("type") == LINK and i.get("from") in own]
        hit = False
        for ref in doers:
            for form in _endpoint_forms(ref, by_id, labels, index):
                if name_keys & _word_keys(form):
                    hit = True
                    break
            if hit:
                break
        if hit:
            item["name_has_doer"] = True
            count += 1
    return count


def log_count(log, run: str, count: int) -> None:
    if count:
        log.event(6, "match", "TASK_NAME_HAS_DOER", run=run, count=count)
