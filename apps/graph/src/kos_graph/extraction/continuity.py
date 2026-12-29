"""Recover a managed endpoint entered by ref before it had an extraction index row."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict

from kos_graph import log
from kos_graph.extraction import matching
from kos_graph.extraction.draft import ikey
from kos_graph.extraction.registry_view import RESERVED_LINK_TYPES


def _literal(text):
    # No transliteration, stemming, alias or punctuation inference.
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _roles(items):
    """Keep the two ends together. Even a unique quote can mention two people of the same name."""
    objects = {ikey(i): i for i in items if i["kind"] == "object" and i.get("quote_found") and not i.get("dropped")}
    roles = defaultdict(set)
    for link in items:
        if (link["kind"] != "link" or not link.get("quote_found") or link.get("reserved") or link.get("dropped")
                or link.get("range", "ok") != "ok" or link["type"] in (*RESERVED_LINK_TYPES, "same_as", "possibly_same_as")):
            continue
        passage = _literal(link.get("quote_at_range") or link["quote"])
        pair = tuple(link.get(side + "_key", link[side]) for side in ("from", "to"))
        if any(key not in objects or not objects[key].get("object_id") for key in pair):
            continue
        names = [_literal(objects[key]["name"]) for key in pair]
        if names[0] == names[1] or not all(names):
            continue
        if all(len(re.findall(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", passage)) == 1 for name in names):
            roles[link["type"], passage].add(pair)
    return objects, roles


def recover(index, file, content_id, items, eligible, get_object, run):
    """Only a one-to-one match can supply an ID. Never override an index decision or a refused merge."""
    if not any(i.get("decision") == "new" for i in items):
        return {}
    store = index.store
    rows = store.q(
        """WITH prior AS (
             SELECT relation_key, quote, subject_id, value FROM asrt_assertions
             WHERE lake_marker=? AND file=? AND content_id=? AND state='written' AND status='current'
             AND value_kind='object' AND subject_id<>value AND quote IS NOT NULL
           ), endpoints AS (
             SELECT relation_key, quote, subject_id, value, subject_id AS lake_id FROM prior
             UNION SELECT relation_key, quote, subject_id, value, value FROM prior
           )
           SELECT e.*, r.ref, r.type_key, t.lake_id AS type_id, i.object_id FROM endpoints e
           JOIN asrt_refs r ON r.lake_marker=? AND r.lake_id=e.lake_id
           JOIN asrt_registry_ids t ON t.lake_marker=r.lake_marker AND t.kind='object_type' AND t.key=r.type_key
           LEFT JOIN idx_objects i ON i.ref=r.ref
           WHERE (i.lake_id=r.lake_id OR (i.ref IS NULL AND r.lake_id NOT IN
                 (SELECT lake_id FROM idx_objects WHERE lake_id IS NOT NULL)))
           AND r.type_key NOT IN ('content', 'meeting_recording', 'assertion', 'system_work')""",
        (store.marker, file, content_id, store.marker))
    if not any(row["object_id"] is None for row in rows):
        return {}
    objects, roles = _roles(items)
    # The normal matcher can collapse two different draft keys onto the same new object.
    # Binding it would give the other key this Lake ID too, even if its link cites a different passage.
    uses = Counter(item.get("object_id") for item in objects.values())
    guard = matching.OwnerGuard(index.owner())
    text = _literal(eligible.text)
    reasons, live = {}, {}
    refs, edges = defaultdict(dict), set()
    for row in rows:
        lake_id = row["lake_id"]
        refs[lake_id][row["ref"]] = row
        if row["object_id"] is None:
            reasons[lake_id] = "no_matching_evidence"
        edges.add((row["relation_key"], _literal(row["quote"]), row["subject_id"], row["value"]))

    def compatible(key, lake_id):
        if len(refs[lake_id]) != 1:
            return False
        row = next(iter(refs[lake_id].values()))
        item = objects[key]
        if uses[item["object_id"]] != 1:
            if lake_id in reasons:
                reasons[lake_id] = "ambiguous"
            return False
        if row["object_id"] is not None:
            if item.get("decision") != "enriched" or item["object_id"] != row["object_id"] or item.get("pairs"):
                return False
        elif item.get("decision") != "new" or item["match"] != "new" or guard.is_owner_form(item["name"]):
            return False
        if lake_id not in live:
            live[lake_id] = get_object(lake_id)["object"]
        obj = live[lake_id]
        if obj["id"] != lake_id or obj.get("trashed") or obj["typeIds"] != [row["type_id"]]:
            if lake_id in reasons:
                reasons[lake_id] = "unavailable_or_retyped"
            return False
        return item["type"] == row["type_key"] and _literal(item["name"]) == _literal(obj["name"])

    candidates, reverse = defaultdict(set), defaultdict(set)
    pairs = []
    for relation, passage, subject, target in edges:
        if subject not in reasons and target not in reasons:
            continue
        matches = roles.get((relation, passage))
        if not matches or text.count(passage) != 1:
            continue
        for source_key, target_key in matches:
            pair = ((source_key, subject), (target_key, target))
            if all(compatible(*end) for end in pair):
                pairs.append(pair)
                for key, lake_id in pair:
                    candidates[key].add(lake_id)
                    reverse[lake_id].add(key)
                    if lake_id in reasons:
                        reasons[lake_id] = "ambiguous"
    recovered = {}
    for pair in pairs:
        if any(len(candidates[key]) != 1 or len(reverse[lake_id]) != 1 for key, lake_id in pair):
            continue
        for key, lake_id in pair:
            if lake_id in reasons:
                recovered[key] = (next(iter(refs[lake_id])), lake_id, live[lake_id]["name"])
                reasons[lake_id] = "unique_endpoint"
    for lake_id, reason in reasons.items():
        log.event(8, "match", "REF_IDENTITY", run=run, content_id=content_id, lake_id=log.holder(lake_id), reason=reason)
    return recovered
