"""Links that a retype leaves out of range (SPEC-074 Amendment 6, item 8).

A retype never removes a link. A current link assertion whose class does not admit the object's new type on its side is kept, counted
(`RETYPE_LINK_OUT_OF_RANGE`) and offered to the owner as a widening: one inbox entry of kind `link_type`, `origin: code`, that widens the
class by adding the new type to that side, with the assertions as its instances. While that widening is not rejected, later runs keep
claiming such a link (`keep_links`); a reject withdraws the links at once, with the Lake (`reject_with_lake`).
"""

from __future__ import annotations

import json

from kos_graph import log, retype
from kos_graph.extraction.draft import C_NOTE, M_REC
from kos_graph.inbox import place
from kos_graph.inbox.keys import proposal_keys
from kos_graph.store import now_iso

CODE_WIDENED = ("mentioned_in", "same_as", "possibly_same_as")    # code widens these itself for each new root (reading N-6)
OPEN = ("pending", "deferred", "accepted")
_COUNTED: set = set()          # (command run, Lake ID) whose kept links this command already counted: one RETYPE_LINK_OUT_OF_RANGE each
SIDES = {"domain": "subject_types", "range": "object_types"}


def _admits(registry, cls, side: str, type_key: str) -> bool:
    allowed = getattr(cls, SIDES[side])
    if side == "range" and not allowed:
        return True
    return any(registry.compatible(type_key, t) for t in allowed)


def _entries(store, cls_key: str, side: str, type_key: str) -> list:
    out = []
    for row in store.q("SELECT * FROM inbox_entries WHERE kind='link_type' AND widens=? AND origin='code' ORDER BY entry_id", (cls_key,)):
        suggested = json.loads(row["suggested_json"] or "{}")
        if type_key in (suggested.get(side) or []):
            out.append(row)
    return out


def rejected(store, cls_key: str, side: str, type_key: str) -> bool:
    """The owner rejected the widening of this class, side and type: it is never proposed again and such links are not kept."""
    return any(r["status"] == "rejected" for r in _entries(store, cls_key, side, type_key))


def propose(store, run: str, registry, cls_key: str, side: str, type_key: str, instances: list) -> str | None:
    """Joins the open entry of this class, side and type, or proposes one; adds each instance once (by its key). Returns the entry, or
    None when the owner rejected it."""
    if rejected(store, cls_key, side, type_key):
        return None
    open_rows = [r for r in _entries(store, cls_key, side, type_key) if r["status"] in OPEN]
    if open_rows:
        entry_id = open_rows[0]["entry_id"]
    else:
        cls = registry.classes[cls_key]
        entry_id = place.next_entry_id(store)
        n, latin, stem = proposal_keys(cls.name)
        definition = registry.definitions.get(cls_key) if hasattr(registry, "definitions") else None
        store.conn.execute(
            "INSERT INTO inbox_entries (entry_id, kind, level, parent, name, normalised, latin_key, stem_key, definition, origin, "
            "suggested_json, widens, status, created_run, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?)",
            (entry_id, "link_type", "link", None, cls.name, n, latin, stem, definition, "code",
             json.dumps({"name": cls.name, side: [type_key]}, sort_keys=True), cls_key, run, now_iso()))
    rows_ = store.q("SELECT item_key, content_id, quote FROM inbox_instances WHERE entry_id=?", (entry_id,))
    have = {r["item_key"] for r in rows_}
    same = {(r["content_id"], r["quote"]) for r in rows_}
    for inst in instances:
        # one link is one instance: the press's link item and the assertion the retype finds are the same link (R5-1 N-5)
        if inst["item_key"] in have or (inst["content_id"], inst.get("quote")) in same:
            continue
        have.add(inst["item_key"])
        same.add((inst["content_id"], inst.get("quote")))
        start, end = (inst.get("byte_range") or (None, None))
        store.conn.execute(
            "INSERT INTO inbox_instances (entry_id, run, draft_id, item_key, content_id, note_content_id, kind, level, written, name, "
            "quote, quote_found, unit, byte_start, byte_end) VALUES (?,?,?,?,?,?,'link','link',?,?,?,?,?,?,?)",
            (entry_id, run, inst.get("draft_id"), inst["item_key"], inst["content_id"], inst.get("note_content_id") or inst["content_id"],
             1 if inst.get("written") else 0, cls_key, inst.get("quote"), 1 if inst.get("quote") else 0, inst.get("unit"), start, end))
    return entry_id


def _span(text):
    """An assertion's `byte_range` as stored (`start-end`), as a pair."""
    if not text:
        return None
    start, _, end = str(text).partition("-")
    return (int(start), int(end)) if start.isdigit() and end.isdigit() else None


# ---- after a retype, in `enter`
def after_retype(S, lake_id: str, new_type: str) -> int:
    """The current link assertions that name the object on a side whose class does not admit `new_type`: kept, counted and offered as
    widenings. Returns how many there are."""
    reg = S.reg
    rows = S.store.q("SELECT * FROM asrt_assertions WHERE lake_marker=? AND state='written' AND status!='withdrawn' AND "
                     "relation_kind='link' AND (subject_id=? OR (value_kind='object' AND value=?))", (S.marker, lake_id, lake_id))
    groups: dict = {}
    for a in rows:
        cls = reg.classes.get(a["relation_key"])
        if cls is None or a["relation_key"] in CODE_WIDENED:
            continue
        for side, mine in (("domain", a["subject_id"] == lake_id), ("range", a["value_kind"] == "object" and a["value"] == lake_id)):
            if mine and not _admits(reg, cls, side, new_type):
                groups.setdefault((a["relation_key"], side), []).append(a)
    count = sum(len(v) for v in groups.values())
    entries = []
    for (cls_key, side), assertions in groups.items():
        entry = propose(S.store, S.run or log.run_id(), reg, cls_key, side, new_type,
                        [{"item_key": "assertion:" + a["key"], "content_id": a["content_id"], "quote": a["quote"], "unit": a["unit"],
                          "byte_range": _span(a["byte_range"]), "written": True} for a in assertions])
        if entry:
            entries.append(entry)
    _log_out_of_range(lake_id, count, entries)
    return count


def _log_out_of_range(lake_id: str, links: int, entries: list) -> None:
    """`RETYPE_LINK_OUT_OF_RANGE` once per object and command (R5-2 S-1): the press counts K's kept link items before `enter` retypes
    K, and the retype then finds the same links."""
    key = (log.run_id(), lake_id)
    if not links or key in _COUNTED:
        return
    _COUNTED.add(key)
    log.event(7, "enter", "RETYPE_LINK_OUT_OF_RANGE", lake_id=lake_id, links=links, entries=len(set(entries)))   # a count: the relay keeps integers


# ---- later runs: a link item kept while its widening is open (B-1), or judged by a kept type (an undone retype)
def keep_links(items: list, *, labels: dict, index, registry, store, records_meeting: bool = False) -> list:
    """After the decisions. A link item `out_of_range` whose endpoint is an object retyped (a ledger row not undone, or an item of the same
    answer decided `retyped`) is claimed when its class admits the former type on that side and the widening is not rejected; it gets
    `range: ok` and `widen: [{class, side, type}]`. A link item with an endpoint held by an undo (`retype_held: undone`) is judged again
    against the object's kept type, in both directions: `ok` when the kept type fits (the range check ran on the item's type), else
    `out_of_range` (R5-1 B-2). Returns the kept items."""
    if registry is None:
        return []
    ledger = retype.states_by_object(store)
    objs = {i["id"]: i for i in items if i["kind"] == "object" and i.get("id")}

    def info(token):
        """`(type to judge by, former type or None, held, object ID or None)` of an endpoint, or None when unknown. A held item is judged
        by its kept type."""
        if token in objs:
            o = objs[token]
            if o.get("dropped"):
                return None
            oid = o.get("object_id")
            if o.get("decision") == "retyped":
                return o["type"], o.get("retyped_from"), False, oid
            if o.get("retype_held") and oid:
                known = index.get(oid)
                return (known.type_key if known else o["type"]), None, True, oid
            st = ledger.get(oid) if oid else None
            if st and not st[2]:
                return st[1], st[0], False, oid
            return o["type"], None, False, oid
        if token in labels:
            oid = labels[token]
            known = index.get(oid)
            if known is None:
                return None
            st = ledger.get(oid)
            return known.type_key, (st[0] if st and not st[2] else None), False, oid
        if token == M_REC:
            return ("meeting", None, False, None) if records_meeting else None
        if token == C_NOTE:
            return ("meeting_recording" if records_meeting else "content"), None, False, None
        return None

    kept = []
    for item in items:
        if item["kind"] != "link" or item.get("dropped") or item.get("instance"):
            continue
        cls = registry.classes.get(item["type"])
        if cls is None or item["type"] in CODE_WIDENED:
            continue
        a, b = info(item.get("from")), info(item.get("to"))
        if a is None or b is None:
            continue
        if (a[2] or b[2]) and item.get("range", "ok") in ("ok", "out_of_range"):
            if _admits(registry, cls, "domain", a[0]) and _admits(registry, cls, "range", b[0]):
                item["range"] = "ok"                     # in range under the kept type: claimed as before the retype
                continue
            item["range"] = "out_of_range"               # the owner chose the old type: no claim for it, unless the other side widens
        if item.get("range") != "out_of_range":
            continue
        widen, fits = [], True
        for side, (now, former, _, _) in (("domain", a), ("range", b)):
            if _admits(registry, cls, side, now):
                continue
            if former and _admits(registry, cls, side, former) and not rejected(store, item["type"], side, now):
                widen.append({"class": item["type"], "side": side, "type": now, "object": (a if side == "domain" else b)[3]})
            else:
                fits = False
        if fits and widen:
            item["range"], item["widen"] = "ok", widen
            kept.append(item)
    return kept


def propose_kept(store, run: str, registry, kept: list, content_id: str, note_content_id: str | None, draft_id=None) -> int:
    """The instances of the kept link items join their widenings (or propose them); logs `RETYPE_LINK_OUT_OF_RANGE` once for each
    retyped object, with the entries. Returns the count."""
    per_object: dict = {}
    for item in kept:
        for w in item.get("widen", []):
            unit, byte_range, quote = item.get("unit"), item.get("byte_range"), item.get("quote_at_range") or item.get("quote")
            entry = propose(store, run, registry, w["class"], w["side"], w["type"],
                            [{"item_key": f"{run}:{item.get('key') or item.get('id')}", "content_id": content_id,
                              "note_content_id": note_content_id, "quote": quote, "unit": unit, "byte_range": byte_range,
                              "draft_id": draft_id, "written": True}])
            links, entries = per_object.setdefault(w.get("object"), [0, []])
            per_object[w.get("object")][0] = links + 1
            if entry:
                entries.append(entry)
    for object_id, (links, entries) in per_object.items():
        row = store.one("SELECT lake_id FROM idx_objects WHERE object_id=?", (object_id,)) if object_id else None
        _log_out_of_range((row and row["lake_id"]) or "-", links, entries)
    return len(kept)


# ---- the owner's reject, with the Lake (R2-B1)
def entry_assertions(S, entry_id: str) -> list:
    """The current link assertions of a code entry's instances: those an instance names by key, and those of the entry's class that
    name, on the widened side, an object of the widened type."""
    row = S.store.one("SELECT * FROM inbox_entries WHERE entry_id=?", (entry_id,))
    suggested = json.loads(row["suggested_json"] or "{}")
    keys = {r["item_key"].split(":", 1)[1] for r in S.store.q("SELECT item_key FROM inbox_instances WHERE entry_id=?", (entry_id,))
            if r["item_key"].startswith("assertion:")}
    out, seen = [], set()
    candidates = S.store.q("SELECT * FROM asrt_assertions WHERE lake_marker=? AND state='written' AND status!='withdrawn' AND "
                           "relation_key=?", (S.marker, row["widens"]))
    for a in candidates:
        match = a["key"] in keys
        if not match:
            for side, types in (("domain", suggested.get("domain") or []), ("range", suggested.get("range") or [])):
                lake_id = a["subject_id"] if side == "domain" else (a["value"] if a["value_kind"] == "object" else None)
                if lake_id and types:
                    ref = S.store.one("SELECT type_key FROM idx_objects WHERE lake_id=?", (lake_id,))
                    if ref and ref["type_key"] in types and not _admits(S.reg, S.reg.classes[row["widens"]], side, ref["type_key"]):
                        match = True
        if match and a["key"] not in seen:
            seen.add(a["key"])
            out.append(a)
    return out


def withdraw(S, rows: list, reason: str, entry: str | None, basis: str | None) -> int:
    """Sets each assertion `withdrawn` (a status write) with its reason, and brings those groups' projection up to date in the same run."""
    from kos_graph.project import look, recompute, set_status
    touched = set()
    for a in rows:
        look(S, a["subject_id"], a["relation_key"])
        set_status(S, a, a["status"], "withdrawn", reason, entry, basis)
        S.bump("withdrawn")
        log.event(8, "enter", "WITHDRAWN", key=log.short(a["key"]), reason=reason)
        touched.add((a["subject_id"], a["relation_key"]))
    if touched:
        recompute(S, touched)
    return len(rows)
