"""The empty-object trash (SPEC-069 amendment 37, item 2): an object this module made that no current assertion names any more goes
to the Lake's trash after the batch that withdrew its last assertion, unless someone touched it.

It runs after SPEC-070 step 4 of a batch whose withdrawal ran, over the objects that are the subject or the object value of an assertion
this batch withdrew, and over the file's held objects. An object is trashed when all of these hold:

- (a) this module made it on this Lake (an `asrt_refs` row under the marker);
- (b) it is of no type made by code;
- (c) it is not the owner;
- (d) at least one assertion names it, and every one is withdrawn;
- (e) nobody touched it: its Lake name and types are the index's, it holds no value but its aliases (each one the index knows) and the
  partners of assertions' Subject and Object, and no entry noted a person's work on a value or a link of the facts that name it;
- (f) it was never trashed or restored before, and is not in the trash already: one a person put there gets a row of its own reason, so
  that it is never trashed by code after they take it out, and no claim brings it back.

The hold: when the batch's run has the extractor version and prompt digest of the run of the file's previous complete batch (a batch with
no run row, as `enter`'s, never holds) and it would trash more than half of the supported objects or more than 20, nothing is trashed and
the rows are held; the file's next complete batch judges them again. `asrt_emptied` keeps every row, `emptied restore`, a claim and the
app's own restore bring an object back, and an object restored by any way is never trashed by code again.
"""

from __future__ import annotations

from kos_graph import log
from kos_graph.byhand import HAND
from kos_graph.errors import LakeRefused
from kos_graph.registry import CODE_OBJECT_TYPES, STAGED_CODE_TYPES
from kos_graph.session import property_values
from kos_graph.store import now_iso

CODE_TYPES = frozenset(CODE_OBJECT_TYPES) | frozenset(STAGED_CODE_TYPES)
HOLD_MORE_THAN = 20
BY_PERSON = "trashed_by_person"


# ---- reading the ledger

def rows_of(store, marker: str, lake_id: str) -> list:
    return store.q("SELECT * FROM asrt_emptied WHERE lake_marker=? AND lake_id=? ORDER BY emptied_id", (marker, lake_id))


def in_trash(store, marker: str, lake_id: str) -> dict | None:
    """The row of an object code trashed and nobody restored, else None."""
    for row in reversed(rows_of(store, marker, lake_id)):
        if row["trashed_at"] and not row["restored_at"]:
            return row
    return None


def ever_trashed_or_restored(store, marker: str, lake_id: str) -> bool:
    return any(r["trashed_at"] or r["restored_at"] for r in rows_of(store, marker, lake_id))


def held_rows(store, marker: str, file: str) -> list:
    return store.q("SELECT * FROM asrt_emptied WHERE lake_marker=? AND file=? AND held_at IS NOT NULL AND released_at IS NULL "
                   "AND trashed_at IS NULL ORDER BY emptied_id", (marker, file))


def supported_before(store, marker: str, file: str) -> set:
    """The objects the file's current assertions name (read before the batch), as subject or object value."""
    out = set()
    for a in store.q("SELECT DISTINCT a.subject_id, a.value_kind, a.value FROM asrt_assertions a JOIN asrt_made_by m ON m.key=a.key "
                     "JOIN asrt_batches x ON x.batch_id=m.batch_id WHERE x.lake_marker=? AND x.file=? AND a.status!='withdrawn' "
                     "AND a.state='written'", (marker, file)):
        out.add(a["subject_id"])
        if a["value_kind"] == "object":
            out.add(a["value"])
    return out


def _naming(store, marker: str, lake_id: str) -> list:
    return store.q("SELECT key, status FROM asrt_assertions WHERE lake_marker=? AND state='written' AND (subject_id=? OR "
                   "(value_kind='object' AND value=?))", (marker, lake_id, lake_id))


# ---- restoring

def mark_restored(store, row: dict, by: str, *, who=None, basis=None, run=None, content_id=None) -> None:
    store.conn.execute("UPDATE asrt_emptied SET restored_at=?, restored_by=?, restored_who=?, restored_basis=?, restore_run=?, "
                       "restore_content_id=? WHERE emptied_id=?", (now_iso(), by, who, basis, run, content_id, row["emptied_id"]))


def restore_named(S, lake_ids, content_id: str | None) -> None:
    """Step 1 of entry: an object a claim names that code trashed is brought back first (`OBJECT_RESTORED reason=claimed`); one the app
    already brought back is recorded `restored_by: app`."""
    for lake_id in dict.fromkeys(lake_ids):
        row = in_trash(S.store, S.marker, lake_id)
        if row is None:
            continue
        try:
            obj = S.client.get_object(lake_id)["object"]
        except LakeRefused:
            continue
        if obj.get("trashed") and row["reason"] == BY_PERSON:
            continue                                  # the person's trash stands
        with S.store.tx():
            if obj.get("trashed"):
                S.writer.restore(lake_id, kind="identity")
                mark_restored(S.store, row, "claim", run=S.run or log.run_id(), content_id=content_id)
                S.bump("objects_restored")
                log.event(8, "enter", "OBJECT_RESTORED", lake_id=lake_id, reason="claimed")
            else:
                mark_restored(S.store, row, "app")
                log.event(8, "enter", "OBJECT_RESTORED", lake_id=lake_id, reason="app")
        S._info.pop(lake_id, None)


def notice_app_restores(store, client, marker: str) -> int:
    """`emptied list --mcp`: the rows of objects the app brought back from the trash are recorded `restored_by: app`."""
    found = 0
    for row in store.q("SELECT * FROM asrt_emptied WHERE lake_marker=? AND trashed_at IS NOT NULL AND restored_at IS NULL", (marker,)):
        try:
            obj = client.get_object(row["lake_id"])["object"]
        except LakeRefused:
            continue
        if not obj.get("trashed"):
            with store.tx():
                mark_restored(store, row, "app")
            log.event(8, "enter", "OBJECT_RESTORED", lake_id=row["lake_id"], reason="app")
            found += 1
    return found


# ---- judging

def _touched(S, lake_id: str, ref: dict, view: dict) -> bool:
    if S.store.one("SELECT 1 FROM asrt_retypes WHERE lake_marker=? AND lake_id=? AND decided_by='owner'", (S.marker, lake_id)):
        return True                                   # SPEC-122: the owner set its type in the app, and the store has read it
    if any(c["reason"] in HAND for c in S.store.changes([a["key"] for a in _naming(S.store, S.marker, lake_id)])):
        return True                                   # a value or a link of a fact about it is noted as a person's work, a removal too
    obj = view["object"]
    idx = S.store.one("SELECT object_id, name FROM idx_objects WHERE lake_id=?", (lake_id,))
    if idx is not None and obj["name"] != idx["name"]:
        return True
    types = sorted(S.type_by_id.get(t, t) for t in obj["typeIds"])
    if types != [ref["type_key"]]:
        return True
    known = {r["form"] for r in S.store.q("SELECT form FROM idx_keys WHERE object_id=?", (idx["object_id"],))} if idx else set()
    aliases = S.ids.get(("value_class", "aliases"), {}).get("lake_id")
    partners = {S.ids.get(("assertion_property", f"assertion.{k}"), {}).get("partner_id") for k in ("subject", "object")} - {None}
    partner_names = {"Subject of", "Object of"} if not partners else set()
    for group in (view["properties"], view["extraProperties"]):
        for p in group:
            if not p["values"]:
                continue
            if p["propertyId"] in partners or p["name"] in partner_names:
                continue
            if aliases and p["propertyId"] == aliases:
                if any(v["object"].get("text") not in known for v in p["values"]):
                    return True
                continue
            return True
    return False


def _judge(S, lake_id: str) -> str | None:
    """None when the object may be trashed, else why it is kept: `not_ours` (no log), `made_by_code`, `owner`, `touched`, `current`,
    `done` (trashed or restored before), `trashed_by_person`."""
    ref = S.store.one("SELECT * FROM asrt_refs WHERE lake_marker=? AND lake_id=? ORDER BY at DESC", (S.marker, lake_id))
    if ref is None:
        return "not_ours"
    naming = _naming(S.store, S.marker, lake_id)
    if not naming or any(a["status"] != "withdrawn" for a in naming):
        return "current"                      # first: EMPTY_KEPT is only for an object whose every assertion is withdrawn (R5-1 N-2)
    if ref["type_key"] in CODE_TYPES:
        return "made_by_code"
    if S.store.one("SELECT 1 FROM idx_objects WHERE lake_id=? AND owner=1", (lake_id,)):
        return "owner"
    if ever_trashed_or_restored(S.store, S.marker, lake_id):
        return "done"
    try:
        view = S.client.get_object(lake_id)
    except LakeRefused:
        return "touched"
    if view["object"].get("trashed"):
        return BY_PERSON
    return "touched" if _touched(S, lake_id, ref, view) else None


def _run_row(store, run: str | None):
    if not run:
        return None
    return store.one("SELECT extractor_version, prompt_digest FROM run_runs WHERE run=?", (run,))


def _previous_run_row(store, marker: str, file: str, batch_id: int):
    prev = store.one("SELECT digest FROM asrt_batches WHERE lake_marker=? AND file=? AND complete=1 AND batch_id<? "
                     "ORDER BY batch_id DESC LIMIT 1", (marker, file, batch_id))
    if prev is None:
        return None
    return store.one("SELECT r.extractor_version, r.prompt_digest FROM run_writes w JOIN run_runs r ON r.run=w.run "
                     "WHERE w.batch_digest=? ORDER BY w.write_id DESC LIMIT 1", (prev["digest"],))


def _record_trashed(S, b, batch_id: int, lake_id: str, held: dict | None, reason: str) -> int:
    """The ledger row of an object that is in the trash: the held row it has, else a new one. Returns the count of its assertions."""
    assertions = len(_naming(S.store, S.marker, lake_id))
    if held:
        S.store.conn.execute("UPDATE asrt_emptied SET trashed_at=?, run=?, batch_id=?, reason=? WHERE emptied_id=?",
                             (now_iso(), S.run, batch_id, reason, held["emptied_id"]))
    else:
        S.store.conn.execute("INSERT INTO asrt_emptied (lake_marker, lake_id, run, batch_id, file, content_id, assertions, reason, trashed_at) "
                             "VALUES (?,?,?,?,?,?,?,?,?)", (S.marker, lake_id, S.run, batch_id, b.file, b.content_id, assertions, reason,
                                                            now_iso()))
    return assertions


def after_withdrawal(S, b, batch_id: int, withdrawn: list, supported: set) -> None:
    """The trash step of one batch whose withdrawal ran. `withdrawn` are the assertion rows this batch withdrew; `supported` the
    objects the file's current assertions named before the batch."""
    marker, store = S.marker, S.store
    held = held_rows(store, marker, b.file)
    candidates: list = []
    for a in withdrawn:
        candidates.append(a["subject_id"])
        if a["value_kind"] == "object":
            candidates.append(a["value"])
    for row in held:
        naming = _naming(store, marker, row["lake_id"])
        if any(a["status"] != "withdrawn" for a in naming):      # claimed again: released
            with store.tx():
                store.conn.execute("UPDATE asrt_emptied SET released_at=?, released_by='claim' WHERE emptied_id=?",
                                   (now_iso(), row["emptied_id"]))
            continue
        candidates.append(row["lake_id"])
    held_by_id = {r["lake_id"]: r for r in held}
    chosen: list = []
    for lake_id in dict.fromkeys(candidates):
        why = _judge(S, lake_id)
        if why is None:
            chosen.append(lake_id)
        elif why == BY_PERSON:
            with store.tx():
                _record_trashed(S, b, batch_id, lake_id, held_by_id.get(lake_id), BY_PERSON)
        elif why in ("made_by_code", "owner", "touched"):
            S.bump("empty_kept")
            log.event(6, "enter", "EMPTY_KEPT", lake_id=lake_id, reason=why)
    if not chosen:
        return
    supported_all = set(supported) | set(held_by_id)
    now, before = _run_row(store, S.run), _previous_run_row(store, marker, b.file, batch_id)
    same = now is not None and before is not None and (now["extractor_version"], now["prompt_digest"]) == \
        (before["extractor_version"], before["prompt_digest"])
    would = len(chosen)
    if same and (would * 2 > len(supported_all) or would > HOLD_MORE_THAN):
        with store.tx():
            for lake_id in chosen:
                if lake_id in held_by_id:
                    continue
                store.conn.execute("INSERT INTO asrt_emptied (lake_marker, lake_id, run, batch_id, file, content_id, assertions, held_at) "
                                   "VALUES (?,?,?,?,?,?,?,?)", (marker, lake_id, S.run, batch_id, b.file, b.content_id,
                                                                len(_naming(store, marker, lake_id)), now_iso()))
        log.event(9, "enter", "EMPTY_HELD", would=would, supported=len(supported_all))
        return
    for lake_id in chosen:
        S.writer.trash(lake_id, kind="identity")
        with store.tx():
            assertions = _record_trashed(S, b, batch_id, lake_id, held_by_id.get(lake_id), "no_current_assertion")
        S._info.pop(lake_id, None)
        S.bump("objects_trashed")
        log.event(8, "enter", "OBJECT_TRASHED", lake_id=lake_id, assertions=assertions)


# ---- the commands' views

def listing(store, marker: str, names: dict | None = None) -> list:
    names = names or {}
    out = []
    for r in store.q("SELECT * FROM asrt_emptied WHERE lake_marker=? ORDER BY emptied_id", (marker,)):
        state = ("restored" if r["restored_at"] else "trashed" if r["trashed_at"] else "released" if r["released_at"] else "held")
        out.append({"lake_id": r["lake_id"], "name": names.get(r["lake_id"]), "state": state, "file": r["file"],
                    "content_id": r["content_id"], "run": r["run"], "assertions": r["assertions"], "reason": r["reason"],
                    "held_at": r["held_at"], "released_at": r["released_at"], "released_by": r["released_by"],
                    "trashed_at": r["trashed_at"], "restored_at": r["restored_at"], "restored_by": r["restored_by"],
                    "restored_who": r["restored_who"], "restored_basis": r["restored_basis"]})
    return out


def trash_changes(store, marker: str, lake_id: str) -> list:
    """`history --json`'s `trash_changes` of one object (amendment 37, reading S-1): one row for each time code trashed it, with its
    restore when there was one."""
    return [{"trashed_at": r["trashed_at"], "run": r["run"], "content_id": r["content_id"], "reason": r["reason"],
             "assertions": r["assertions"], "restored_at": r["restored_at"], "restored_by": r["restored_by"],
             "restored_who": r["restored_who"], "restored_basis": r["restored_basis"], "restore_run": r["restore_run"],
             "restore_content_id": r["restore_content_id"]}
            for r in rows_of(store, marker, lake_id) if r["trashed_at"]]
