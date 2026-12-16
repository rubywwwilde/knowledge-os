"""The owner's commands over the two ledgers: `retype list`/`retype undo` (SPEC-074 Amendment 6, item 9) and `emptied list`/
`emptied restore` (SPEC-069 amendment 37). The lists read the store; the undo and the restore pass the test-Lake guard first. Every
refusal exits 6 and writes nothing. Names and quotes go to the command's output only, never to the log."""

from __future__ import annotations

import json

from kos_graph import emptied, log, registry as registry_mod, retype, widening
from kos_graph.errors import InputRefused, LakeRefused
from kos_graph.store import Store, now_iso

COMMANDS = ("retype list", "retype undo", "emptied list", "emptied restore")


def add_parsers(top) -> None:
    from kos_graph.cli import Parser
    for group in ("retype", "emptied"):
        g = top.add_parser(group)
        sub = g.add_subparsers(dest="sub", required=True, parser_class=Parser)
        lst = sub.add_parser("list")
        lst.add_argument("--data", required=True)
        lst.add_argument("--json", action="store_true")
        if group == "retype":
            lst.add_argument("--object")
        else:
            lst.add_argument("--mcp")
            lst.add_argument("--test-lake", action="store_true")
        lst.add_argument("--log-level", type=int, default=4)
        lst.add_argument("--operation-id")
        act = sub.add_parser("undo" if group == "retype" else "restore")
        act.add_argument("--data", required=True)
        act.add_argument("--mcp")
        act.add_argument("--test-lake", action="store_true")
        act.add_argument("--object", required=True)
        act.add_argument("--by")
        act.add_argument("--basis")
        act.add_argument("--json", action="store_true")
        act.add_argument("--today")
        act.add_argument("--log-level", type=int, default=4)
        act.add_argument("--operation-id")


def _refuse(reason: str):
    raise InputRefused(reason, line=0)


def _by_basis(a) -> None:
    if a.by is None or not str(a.by).strip():
        _refuse("by_missing")
    if a.basis is None or not str(a.basis).strip():
        _refuse("basis_missing")


LEDGER_STEP = 7          # the store step that adds `asrt_retypes` and `asrt_emptied`


def _ledger_store(store) -> None:
    """A store below step 7 has neither ledger: refused `store_too_old` (exit 6), never an `OperationalError` (R5-1 S-4). A writing
    command migrates it first, so only the read-only lists meet this."""
    if (store.schema_version or 0) < LEDGER_STEP:
        _refuse("store_too_old")


def _print(a, answer: dict, words: str) -> None:
    print(json.dumps(answer, ensure_ascii=False) if a.json else words)


def execute(run, command: str) -> int:
    a = run.args
    if command == "retype list":
        store = Store.open(a.data, write=False)
        try:
            _ledger_store(store)
            rows = retype.listing(store, store.marker, a.object) if store.marker else []
        finally:
            store.close()
        _print(a, {"run_id": run.run_id, "retypes": rows},
               "\n".join(f"{r['object']} {r['name'] or '-'}: {r['from']} -> {r['to']}"
                         f"{' (set by the owner in the app)' if r['decided_by'] == 'owner' else ''}"
                         f"{' (undone ' + r['undone_at'] + ')' if r['undone_at'] else ''} | {r['quote'] or '-'}" for r in rows)
               or "No retypes.")
        return 0
    if command == "emptied list":
        if a.mcp:
            return _emptied_list_with_lake(run, a)
        store = Store.open(a.data, write=False)
        try:
            _ledger_store(store)
            rows = emptied.listing(store, store.marker, _names(store)) if store.marker else []
        finally:
            store.close()
        _print(a, {"run_id": run.run_id, "emptied": rows}, _emptied_words(rows))
        return 0
    _by_basis(a)
    run.store = Store.open(a.data)
    store = run.store
    marker = store.marker
    if command == "retype undo":
        rows = retype.listing(store, marker, a.object) if marker else []
        if not rows:
            _refuse("object_unknown")
        row = store.one("SELECT * FROM asrt_retypes WHERE lake_marker=? AND lake_id=? ORDER BY retype_id DESC LIMIT 1", (marker, a.object))
        if row["undone_at"]:
            _refuse("already_undone")
        if retype.is_owner_row(row):
            _refuse("owner_set")                      # SPEC-122: the owner set this type in the app; the owner changes it there
    else:
        row = emptied.in_trash(store, marker, a.object) if marker else None
        if row is None:
            _refuse("object_unknown" if not (marker and emptied.rows_of(store, marker, a.object)) else "not_trashed")
    S = _session(run, a, store)
    if command == "retype undo":
        return _undo(run, a, S, row)
    return _restore(run, a, S, row)


def _session(run, a, store):
    from kos_graph.cli import _day
    from kos_graph.session import Session
    a.url = a.mcp
    reg = registry_mod.compose_for_store(store, [], False, writing=True).registry
    writer = run.lake(store, a.test_lake)              # the guard: a refusal ends the command before any write
    store.start_run(run.run_id, run.command)
    registry_mod.ensure(reg, run.client, writer, store)
    S = Session(store, writer, reg, _day(getattr(a, "today", None)))
    run.S = S
    return S


def _undo(run, a, S, row) -> int:
    """Item 9: while the object's Lake type is exactly the row's `to_type`: `set_type` back, the memberships of `to_type` and T's own links
    withdrawn (`retype_undone`), the index and the refs back, the row's undo fields set."""
    lake_id, old, new = row["lake_id"], row["from_type"], row["to_type"]
    try:
        obj = S.client.get_object(lake_id)["object"]
    except LakeRefused:
        _refuse("object_unknown")
    if obj.get("trashed"):
        _refuse("in_trash")
    if list(obj["typeIds"]) != [S.rid("object_type", new)]:
        _refuse("type_changed")                     # any other ID, one the registry does not map included, is the owner's (R5-1 B-3)
    S.writer.set_type(lake_id, S.rid("object_type", old), kind="identity")
    reg = S.reg
    members = S.store.q("SELECT * FROM asrt_assertions WHERE lake_marker=? AND state='written' AND status!='withdrawn' AND "
                        "subject_id=? AND relation_kind='membership' AND relation_key=?", (S.marker, lake_id, new))
    own = []
    for a_row in S.store.q("SELECT * FROM asrt_assertions WHERE lake_marker=? AND state='written' AND status!='withdrawn' AND "
                           "relation_kind='link' AND (subject_id=? OR (value_kind='object' AND value=?))", (S.marker, lake_id, lake_id)):
        cls = reg.classes.get(a_row["relation_key"])
        if cls is None or a_row["relation_key"] in widening.CODE_WIDENED:
            continue
        for side, mine in (("domain", a_row["subject_id"] == lake_id),
                           ("range", a_row["value_kind"] == "object" and a_row["value"] == lake_id)):
            if mine and widening._admits(reg, cls, side, new) and not widening._admits(reg, cls, side, old):
                own.append(a_row)
                break
    widening.withdraw(S, members + own, "retype_undone", None, a.basis)
    with S.store.tx():
        S.store.conn.execute("UPDATE asrt_retypes SET undone_at=?, undone_by=?, undone_basis=?, undo_run=? WHERE retype_id=?",
                             (now_iso(), a.by, a.basis, run.run_id, row["retype_id"]))
        S.store.conn.execute("UPDATE idx_objects SET type_key=? WHERE lake_id=?", (old, lake_id))
        S.store.conn.execute("UPDATE asrt_refs SET type_key=? WHERE lake_marker=? AND lake_id=?", (old, S.marker, lake_id))
    log.event(9, "retype", "RETYPE_UNDONE", lake_id=lake_id, withdrawn=len(members), links_withdrawn=len(own))
    links = []
    for a_row in own:
        other = a_row["value"] if a_row["subject_id"] == lake_id else a_row["subject_id"]
        named = S.store.one("SELECT name FROM idx_objects WHERE lake_id=?", (other,))
        links.append({"class": a_row["relation_key"], "other": named["name"] if named else other})
    run.result = {"object": lake_id, "from": new, "to": old, "links_withdrawn": len(own), "links": links}
    words = f"The type of {lake_id} is {old} again."
    if own:
        words += (f" These {len(own)} links were withdrawn with the undo: "
                  + "; ".join(f"{x['class']} {x['other']}" for x in links)
                  + f". If you set the type back to {new} in the app, the note's next run claims them again.")
    _print(a, {"run_id": run.run_id, **run.result}, words)
    return 0


def _restore(run, a, S, row) -> int:
    lake_id = row["lake_id"]
    try:
        obj = S.client.get_object(lake_id)["object"]
    except LakeRefused:
        _refuse("object_unknown")
    with S.store.tx():
        if obj.get("trashed"):
            S.writer.restore(lake_id, kind="identity")
            emptied.mark_restored(S.store, row, "command", who=a.by, basis=a.basis, run=run.run_id)
            S.bump("objects_restored")
            log.event(8, "enter", "OBJECT_RESTORED", lake_id=lake_id, reason="command")
        else:                                           # the app brought it back already: recorded, no write
            emptied.mark_restored(S.store, row, "app")
            log.event(8, "enter", "OBJECT_RESTORED", lake_id=lake_id, reason="app")
    run.result = {"object": lake_id, "restored": True}
    _print(a, {"run_id": run.run_id, **run.result}, f"{lake_id} is back from the trash.")
    return 0


def _names(store) -> dict:
    return {r["lake_id"]: r["name"] for r in store.q("SELECT lake_id, name FROM idx_objects WHERE lake_id IS NOT NULL")}


def _emptied_words(rows: list) -> str:
    return "\n".join(f"{r['lake_id']} {r['name'] or '-'}: {r['state']} ({r['file']})" for r in rows) or "No emptied objects."


def _emptied_list_with_lake(run, a) -> int:
    """With `--mcp URL --test-lake`: passes the test-Lake guard (the store's bound Lake only), then reads each trashed object's state and
    records the app's restores (`restored_by: app`). The record is a write, so the guard comes first (R5-1 S-3)."""
    run.store = Store.open(a.data)
    store = run.store
    a.url = a.mcp
    run.lake(store, a.test_lake)                        # the guard: a refusal ends the command before any write
    store.start_run(run.run_id, "emptied list")
    marker = store.marker
    if marker:
        emptied.notice_app_restores(store, run.client, marker)
    rows = emptied.listing(store, marker, _names(store)) if marker else []
    _print(a, {"run_id": run.run_id, "emptied": rows}, _emptied_words(rows))
    return 0
