"""A looping answer's repeats (SPEC-069 amendment 29, change 4): code, no word list, no type or language rule.

A model at temperature 0 may loop: after its good items it gives the same objects again with shorter and shorter names, each quote cut
from the first's. An object item B of one answer is a *repeat* of an earlier object item A when both have a found quote, neither is of a
reserved type, neither is the recorded meeting, they have the same final type and the same `match`, B's byte range lies within A's, and
B's name stands in A's name (`mergeguard.stands`). The rule acts only when the answer holds at least `REPEAT_MIN` repeats. A repeat makes
no object and adds no form; its draft item gets `decision` `repeat`, `repeat_of` (the stored ID of the kept item, the first, fullest item
of its chain) and, after step 11, `object_id` (the kept item's). Every link, value or date item that names it resolves as if it named the
kept item (`batch`).
"""

from __future__ import annotations

from kos_graph import log
from kos_graph.extraction import mergeguard
from kos_graph.extraction.draft import M_REC, ikey
from kos_graph.extraction.registry_view import RESERVED_OBJECT_TYPES

REPEAT_MIN = 3
DECISION = "repeat"


def _signature(item: dict) -> tuple:
    """The item's final type; an instance of a proposed type (type None) is told from another by its proposal or entry."""
    instance = item.get("instance") or {}
    return (item.get("type"), instance.get("level"), instance.get("proposal"), instance.get("entry"))


def _candidate(item: dict) -> bool:
    """Condition 1: an object item with a found quote and a byte range, of no reserved type, not the recorded meeting."""
    if item.get("kind") != "object" or item.get("dropped") or item.get("reserved"):
        return False
    if item.get("type") in RESERVED_OBJECT_TYPES or item.get("match") == M_REC:
        return False
    rng = item.get("byte_range")
    return bool(item.get("quote_found")) and bool(rng) and len(rng) == 2 and isinstance(item.get("name"), str)


def find(items: list, *, threshold: int = REPEAT_MIN, ending: int = mergeguard.MERGE_ENDING) -> dict:
    """`{repeat item key: kept item key}` for the answer's items in answer order, empty when fewer than `threshold` repeats are found."""
    earlier: list = []
    first: dict = {}                      # repeat key -> the earlier item it is a repeat of
    kept_of: dict = {}                    # repeat key -> the first, fullest item of its chain
    for item in items:
        if not _candidate(item):
            continue
        key = ikey(item)
        for other in earlier:
            a, b = other["byte_range"], item["byte_range"]
            if (_signature(other) == _signature(item) and other.get("match") == item.get("match")
                    and a[0] <= b[0] and b[1] <= a[1] and mergeguard.stands(item["name"], other["name"], ending)):
                first[key] = other
                kept_of[key] = kept_of.get(ikey(other), ikey(other))
                break
        earlier.append(item)
    return dict(kept_of) if len(kept_of) >= threshold else {}


def apply(items: list, *, run: str, stage: str, threshold: int = REPEAT_MIN) -> dict:
    """Marks the answer's repeats in place and logs `ANSWER_REPEATS` when the rule acts; returns `{repeat key: kept key}`."""
    found = find(items, threshold=threshold)
    if not found:
        return {}
    for item in items:
        key = ikey(item)
        if key in found:
            item["decision"], item["layer"], item["repeat_of"] = DECISION, "none", found[key]
    log.event(6, "extract", "ANSWER_REPEATS", run=run, stage=stage, items=sum(1 for i in items if i.get("kind") == "object"),
              repeats=len(found), kept=len(set(found.values())))
    return found


def is_repeat(item: dict) -> bool:
    return item.get("decision") == DECISION


def live(items: list) -> list:
    """The items step 11 decides: the answer's object items less its repeats."""
    return [i for i in items if not is_repeat(i)]


def resolve(items: list) -> None:
    """After step 11: each repeat takes the object of its kept item (a kept item with none, such as an instance of a proposed type, gives it
    none)."""
    by_key = {ikey(i): i for i in items}
    for item in items:
        if is_repeat(item):
            kept = by_key.get(item["repeat_of"])
            if kept is not None and kept.get("object_id"):
                item["object_id"] = kept["object_id"]
