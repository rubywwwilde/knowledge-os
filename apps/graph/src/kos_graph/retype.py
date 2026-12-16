"""The retype ledger (SPEC-074 Amendment 6): a release whose root type `narrows` another root retypes, in place, the known object that
a claim of the new type names.

`asrt_retypes` is append-only: a rule row is written when `enter` gives a known object its new Lake type (`set_type`), an owner row
(SPEC-122, `decided_by: owner`) when the read-back finds that the owner changed the type in the app; the undo fields of a rule row are
set once by `retype undo`. Matching reads the latest row of each object (`state_of`): a rule row not undone makes the object joinable by
items of its former type, an undone rule row fixes the object's type (`retype_held: undone`), an owner row fixes it too (`retype_held:
owner`, and `retype undo` refuses it). The index follows the ledger (`reconcile_index`), so a crash between the entry and the hand-off
leaves the index right at the next run.
"""

from __future__ import annotations

import json
import time

from kos_graph import log
from kos_graph.store import now_iso

CODE_MADE = ("content", "meeting_recording", "system_work", "assertion")     # never retyped (Amendment 6, item 3)


def latest_rows(store, marker: str | None = None) -> dict:
    """`{lake_id: row}`: the latest ledger row of each object (under `marker` when given)."""
    sql = "SELECT * FROM asrt_retypes" + (" WHERE lake_marker=?" if marker else "") + " ORDER BY retype_id"
    out: dict = {}
    for row in store.q(sql, (marker,) if marker else ()):
        out[row["lake_id"]] = row
    return out


def is_owner_row(row) -> bool:
    """A row the read-back wrote (SPEC-122): the owner set the type in the app, and the store holds it there."""
    return row is not None and row["decided_by"] == "owner"


def state(row) -> tuple | None:
    """`(from_type, to_type, undone)` of a ledger row, the shape `Registry.match_compatible` takes; `undone` is a bool. An owner row not undone
    reads as held at the owner's type (SPEC-122): `(to_type, from_type, "owner")`, so the third value is `"owner"`, not a bool: every truth test of
    it treats the object as held, the object's other type is the former type (an item of it joins), and `settle` names the hold `owner`."""
    if not row:
        return None
    if is_owner_row(row) and not row["undone_at"]:
        return (row["to_type"], row["from_type"], "owner")
    return (row["from_type"], row["to_type"], bool(row["undone_at"]))


def states_by_object(store) -> dict:
    """`{object_id: state(latest row)}` for every index object with a ledger row (any marker: one store holds one Lake): `(from_type, to_type, undone)`,
    or for an owner row not undone `(to_type, from_type, "owner")` (SPEC-122). The third value is `False`, `True` or `"owner"`; consumers test it for
    truth (held or not) and compare it with `"owner"` only to name the hold; none may read it as a bool or take slot 0 as the former type blindly."""
    if not store.one("SELECT name FROM sqlite_master WHERE type='table' AND name='asrt_retypes'"):
        return {}                                   # a store before step 7, read only
    rows = latest_rows(store)
    if not rows:
        return {}
    out = {}
    for r in store.q("SELECT object_id, lake_id FROM idx_objects WHERE lake_id IS NOT NULL"):
        if r["lake_id"] in rows:
            out[r["object_id"]] = state(rows[r["lake_id"]])
    return out


def reconcile_index(store) -> int:
    """Each run, before its first match (reading S-3): `idx_objects.type_key` (and `asrt_refs.type_key`) follow the latest row of each
    object: `to_type` for a row not undone, `from_type` for an undone one. Returns the number of index rows changed."""
    changed = 0
    for lake_id, row in latest_rows(store).items():
        want = row["from_type"] if row["undone_at"] else row["to_type"]
        cur = store.conn.execute("UPDATE idx_objects SET type_key=? WHERE lake_id=? AND type_key!=?", (want, lake_id, want))
        changed += cur.rowcount
        store.conn.execute("UPDATE asrt_refs SET type_key=? WHERE lake_marker=? AND lake_id=? AND type_key!=?",
                           (want, row["lake_marker"], lake_id, want))
    if changed:
        store.conn.commit()
    return changed


def retypable(registry, known_type: str, is_owner: bool) -> bool:
    """The owner and the objects made by code are never retyped (Amendment 6, item 3)."""
    return not is_owner and known_type not in CODE_MADE and (registry is None or known_type not in registry.object_types
                                                             or not registry.object_types[known_type].system)


def may_join(registry, item_type: str, known_type: str, st, is_owner: bool) -> bool:
    """`Registry.match_compatible` with the object's ledger state and whether it may be retyped; with no registry, the same type only."""
    if registry is None:
        return item_type == known_type
    return registry.match_compatible(item_type, known_type, st, retypable(registry, known_type, is_owner))


def settle(decision, registry, item_type: str, known_type: str | None, st, is_owner: bool):
    """Amendment 6, item 3: an `enriched` decision on a known object whose type `item_type` narrows becomes `retyped` (with
    `retyped_from`); on an object whose retype was undone it stays `enriched` with `retype_held: undone`, and on an object whose type the owner
    set in the app (an owner row, SPEC-122) with `retype_held: owner`. Every other decision is kept."""
    if decision.decision != "enriched" or registry is None or known_type is None or registry.compatible(item_type, known_type):
        return decision
    if st is not None and st[2]:
        decision.retype_held = "owner" if st[2] == "owner" else "undone"
        return decision
    if st is not None and not st[2] and st[0] == item_type:
        return decision                                   # an item of the former type itself joins the retyped object; its type stays (SPEC-104 B2)
    if registry.narrowing_pair(item_type, known_type) and retypable(registry, known_type, is_owner):
        decision.decision = "retyped"
        decision.retyped_from = known_type
    return decision


# ---- SPEC-104 B11: the candidate type of a held object
class Candidates(dict):
    """`held_candidates`' result: `{object_id: candidate}` of the latest held item of each object across the store (B11.1), and `by_note`,
    `{note_content_id: {object_id: candidate}}`, the latest held item of each object among the drafts made on one version of a note (the
    version's `note_content_id`; a later version of the same source has its own, so a lift never copies a quote read from an older text). A
    candidate is `{"held_type", "held_as", "item", "draft", "content_id", "note_content_id"}`."""

    def __init__(self):
        super().__init__()
        self.by_note: dict = {}

    def of_note(self, note_content_id) -> dict:
        """The candidates whose held item stands in a draft made on this version of the note: the only ones its fill may lift (their quotes and
        byte ranges are read from this text)."""
        return self.by_note.get(note_content_id, {})


def held_candidates(store) -> Candidates:
    """`{object_id: {"held_type", "held_as", "item", "draft", "content_id"}}` (SPEC-104 B11.1): of each object, the latest held item (one that carries
    `held_type`, which `hold_publications` writes) across the store's complete drafts, by draft order, whatever draft holds the link that would
    support it; `.of_note(content_id)` is the same among one note's drafts. One scan of the drafts. The caller keeps a candidate only while
    the object still has the type `held_as`, the type the hold gave it; an object whose latest ledger row is an owner row (SPEC-122) has none."""
    out = Candidates()
    if store.schema_version < 3:
        return out
    for row in store.q("SELECT draft_json FROM draft_drafts WHERE status='complete' AND draft_json LIKE '%held_type%' ORDER BY draft_id"):
        draft = json.loads(row["draft_json"])
        source = draft.get("source") or {}
        content_id, version = source.get("content_id"), source.get("note_content_id")
        for item in draft["items"]:
            if item["kind"] == "object" and item.get("held_type") and item.get("object_id"):
                cand = {"held_type": item["held_type"], "held_as": item.get("held_as"), "item": item, "draft": draft, "content_id": content_id,
                        "note_content_id": version}
                out[item["object_id"]] = cand
                out.by_note.setdefault(version, {})[item["object_id"]] = cand
    for object_id, st in states_by_object(store).items():           # SPEC-122: an owner row ends the object's candidacy, whatever type the owner set
        if st[2] == "owner":
            out.pop(object_id, None)
            for held in out.by_note.values():
                held.pop(object_id, None)
    return out


def candidate_type(cands: dict, object_id, type_now):
    """The type an object is read as by B11's two places: `held_type` while the object has the type its hold gave it, else None."""
    c = cands.get(object_id) if object_id else None
    return c["held_type"] if c is not None and c["held_as"] == type_now else None


# ---- SPEC-122: the read-back of the owner's type change
def read_back(store, client, registry, run_id: str) -> dict:
    """At the start of a graph command that reads the Lake, after the test-Lake guard: the Lake's type of each index object with a Lake ID
    is read (one `list_objects` per root type of `registry` the store has a Lake ID for) and a type the owner changed in the app is written
    once as an owner row of `asrt_retypes` (`decided_by: owner`, `from_type` the index's, `to_type` the Lake's); the index and the refs then
    take it. A Lake type the registry cannot name (a type made in the app, several types, a type made by code) is left as it is. Returns the
    counts `calls`, `objects`, `changed`, `kept`, `unlisted`. Nothing is written to the Lake."""
    counts = {"calls": 0, "objects": 0, "changed": 0, "kept": 0, "unlisted": 0}
    marker = store.marker
    if marker is None or not store.one("SELECT name FROM sqlite_master WHERE type='table' AND name='asrt_retypes'"):
        return counts
    started = time.perf_counter()
    reconcile_index(store)                                  # the index follows the ledger first, as before
    objects = store.q("SELECT lake_id, type_key FROM idx_objects WHERE lake_id IS NOT NULL")
    counts["objects"] = len(objects)
    listed: dict = {}
    key_by_id: dict = {}
    if objects:
        ids = store.registry_ids(marker)
        key_by_id = {r["lake_id"]: k for (kind, k), r in ids.items() if kind == "object_type"}
        for root in registry.roots():
            row = ids.get(("object_type", root.key))
            if row is None:
                continue
            counts["calls"] += 1
            for o in client.list_objects(row["lake_id"]):                    # a failed call ends the command before any row is written
                if not o.get("trashed") and isinstance(o.get("id"), str):
                    listed[o["id"]] = list(o.get("typeIds") or [])
    changes = []
    for obj in objects:
        type_ids = listed.get(obj["lake_id"])
        if type_ids is None:
            counts["unlisted"] += 1
            continue
        key = key_by_id.get(type_ids[0]) if len(type_ids) == 1 else None
        spec = registry.object_types.get(key) if key else None
        if spec is None or not registry.staged_extractable(spec):
            counts["kept"] += 1
            continue
        if key != obj["type_key"]:
            changes.append((obj["lake_id"], obj["type_key"], key))
    if changes:
        with store.tx():
            for lake_id, from_type, to_type in changes:
                store.conn.execute(
                    "INSERT INTO asrt_retypes (lake_marker, lake_id, from_type, to_type, release, entry, run, content_id, assertion_key, "
                    "decided_by, at) VALUES (?,?,?,?,NULL,NULL,?,NULL,NULL,'owner',?)", (marker, lake_id, from_type, to_type, run_id, now_iso()))
        reconcile_index(store)
        for lake_id, _, _ in changes:
            log.event(8, "retype", "OWNER_RETYPE_READ", lake_id=lake_id)
    counts["changed"] = len(changes)
    log.event(6, "retype", "LAKE_TYPES_READ", calls=counts["calls"], objects=counts["objects"], changed=counts["changed"], kept=counts["kept"],
              unlisted=counts["unlisted"], ms=int((time.perf_counter() - started) * 1000))
    return counts


# ---- writing (enter, step 1)
def record(store, *, marker: str, lake_id: str, from_type: str, to_type: str, release, entry, run: str, content_id: str | None,
           assertion_key: str | None) -> int:
    cur = store.conn.execute(
        "INSERT INTO asrt_retypes (lake_marker, lake_id, from_type, to_type, release, entry, run, content_id, assertion_key, decided_by, at) "
        "VALUES (?,?,?,?,?,?,?,?,?,'rule',?)",
        (marker, lake_id, from_type, to_type, release, entry, run, content_id, assertion_key, now_iso()))
    store.conn.execute("UPDATE asrt_refs SET type_key=? WHERE lake_marker=? AND lake_id=?", (to_type, marker, lake_id))
    store.conn.execute("UPDATE idx_objects SET type_key=? WHERE lake_id=?", (to_type, lake_id))
    return cur.lastrowid


def narrowing_origin(registry, to_type: str) -> tuple:
    """`(release, entry)` whose entry gave `to_type` its `narrows` (None, None for a type of the base)."""
    origin = registry.narrow_origin.get(registry.root_of(to_type) or to_type, {}) if registry is not None else {}
    return origin.get("release"), origin.get("entry")


# ---- reading
def listing(store, marker: str, lake_id: str | None = None) -> list:
    """The rows of `asrt_retypes` with the object's name (the index) and the quote of its membership assertion: the owner's output."""
    sql = "SELECT * FROM asrt_retypes WHERE lake_marker=?" + (" AND lake_id=?" if lake_id else "") + " ORDER BY retype_id"
    out = []
    for r in store.q(sql, (marker, lake_id) if lake_id else (marker,)):
        obj = store.one("SELECT name FROM idx_objects WHERE lake_id=?", (r["lake_id"],))
        quote = None
        if r["assertion_key"]:
            a = store.one("SELECT quote FROM asrt_assertions WHERE lake_marker=? AND key=? ORDER BY rowid DESC", (marker, r["assertion_key"]))
            quote = a["quote"] if a else None
        out.append({"retype": r["retype_id"], "object": r["lake_id"], "name": obj["name"] if obj else None, "from": r["from_type"],
                    "to": r["to_type"], "release": r["release"], "entry": r["entry"], "run": r["run"], "content_id": r["content_id"],
                    "assertion": r["assertion_key"], "quote": quote, "decided_by": r["decided_by"], "at": r["at"],
                    "undone_at": r["undone_at"], "undone_by": r["undone_by"], "undone_basis": r["undone_basis"]})
    return out


def type_changes(store, marker: str, lake_id: str) -> list:
    """`history --json`'s `type_changes` (Amendment 6, item 7)."""
    return [{"from": r["from_type"], "to": r["to_type"], "at": r["at"], "run": r["run"], "content_id": r["content_id"],
             "assertion": r["assertion_key"], "decided_by": r["decided_by"], "undone_at": r["undone_at"]}
            for r in store.q("SELECT * FROM asrt_retypes WHERE lake_marker=? AND lake_id=? ORDER BY retype_id", (marker, lake_id))]

