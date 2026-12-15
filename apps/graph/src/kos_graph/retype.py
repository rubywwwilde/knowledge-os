"""The retype ledger (SPEC-074 Amendment 6): a release whose root type `narrows` another root retypes, in place, the known object that
a claim of the new type names.

`asrt_retypes` is append-only: a row is written when `enter` gives a known object its new Lake type (`set_type`), and its undo fields are
set once by `retype undo`. Matching reads the latest row of each object (`state_of`): a row not undone makes the object joinable by items
of its former type, an undone row fixes the object's type (`retype_held: undone`). The index follows the ledger (`reconcile_index`), so
a crash between the entry and the hand-off leaves the index right at the next run.
"""

from __future__ import annotations

import json

from kos_graph.store import now_iso

CODE_MADE = ("content", "meeting_recording", "system_work", "assertion")     # never retyped (Amendment 6, item 3)


def latest_rows(store, marker: str | None = None) -> dict:
    """`{lake_id: row}`: the latest ledger row of each object (under `marker` when given)."""
    sql = "SELECT * FROM asrt_retypes" + (" WHERE lake_marker=?" if marker else "") + " ORDER BY retype_id"
    out: dict = {}
    for row in store.q(sql, (marker,) if marker else ()):
        out[row["lake_id"]] = row
    return out


def state(row) -> tuple | None:
    """`(from_type, to_type, undone)` of a ledger row, the shape `Registry.match_compatible` takes."""
    return (row["from_type"], row["to_type"], bool(row["undone_at"])) if row else None


def states_by_object(store) -> dict:
    """`{object_id: (from_type, to_type, undone)}` for every index object with a ledger row (any marker: one store holds one Lake)."""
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
    `retyped_from`); on an object whose retype was undone it stays `enriched` with `retype_held: undone`. Every other decision is kept."""
    if decision.decision != "enriched" or registry is None or known_type is None or registry.compatible(item_type, known_type):
        return decision
    if st is not None and st[2]:
        decision.retype_held = "undone"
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
    the object still has the type `held_as`, the type the hold gave it."""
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
    return out


def candidate_type(cands: dict, object_id, type_now):
    """The type an object is read as by B11's two places: `held_type` while the object has the type its hold gave it, else None."""
    c = cands.get(object_id) if object_id else None
    return c["held_type"] if c is not None and c["held_as"] == type_now else None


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

