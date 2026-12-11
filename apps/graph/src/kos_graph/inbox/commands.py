"""The commands `inbox list|show|accept|merge|defer|reject|reopen|add` and `mcp` (SPEC-074): arguments and output; the work is in
`inbox/service.py`, the same functions the tools call. No inbox command opens the Lake or calls a model; `list` and `show` take
no lock."""

from __future__ import annotations

import json
import sys

from kos_graph.inbox import service
from kos_graph.store import Store

WRITING = ("accept", "merge", "defer", "reject", "reopen", "add")


def _common(sp) -> None:
    sp.add_argument("--data", required=True)
    sp.add_argument("--log-level", type=int, default=4)
    sp.add_argument("--operation-id")


def add_parsers(top) -> None:
    from kos_graph.cli import Parser
    inbox = top.add_parser("inbox")
    sub = inbox.add_subparsers(dest="sub", required=True, parser_class=Parser)
    lst = sub.add_parser("list")
    _common(lst)
    lst.add_argument("--status", action="append", choices=service.STATUSES)
    lst.add_argument("--json", action="store_true")
    show = sub.add_parser("show")
    _common(show)
    show.add_argument("--entry", required=True)
    show.add_argument("--examples", type=int, default=5)
    show.add_argument("--json", action="store_true")
    for name in ("accept", "merge", "defer", "reject", "reopen"):
        sp = sub.add_parser(name)
        _common(sp)
        sp.add_argument("--entry", required=True)
        sp.add_argument("--by")
        sp.add_argument("--basis")
        if name == "accept":
            sp.add_argument("--name")
            sp.add_argument("--key")
            sp.add_argument("--parent")
            sp.add_argument("--definition")
            sp.add_argument("--alias", action="append")
            sp.add_argument("--domain", action="append")
            sp.add_argument("--range", action="append")
        if name == "reject":                  # SPEC-074 Amendment 6: a code entry's reject writes the Lake
            sp.add_argument("--mcp")
            sp.add_argument("--test-lake", action="store_true")
        if name == "merge":
            sp.add_argument("--into", required=True)
            sp.add_argument("--inverse", action="store_true")
    add = sub.add_parser("add")
    _common(add)
    add.add_argument("--by")
    add.add_argument("--basis")
    add.add_argument("--from", dest="from_file")
    add.add_argument("--kind", choices=service.KINDS)
    add.add_argument("--level", choices=("root", "subtype"))
    add.add_argument("--name")
    add.add_argument("--definition")
    add.add_argument("--parent")
    add.add_argument("--widens")
    add.add_argument("--key")
    add.add_argument("--alias", action="append")
    add.add_argument("--domain", action="append")
    add.add_argument("--range", action="append")
    mcp = top.add_parser("mcp")
    _common(mcp)


def _reject(run, store, rid, a) -> dict:
    """`inbox reject`; an entry of `origin: code` needs `--mcp URL --test-lake`, passes the guard and withdraws its links in this run."""
    row = store.one("SELECT origin FROM inbox_entries WHERE entry_id=?", (a.entry,))
    if row is None or row["origin"] != "code" or not getattr(a, "mcp", None):
        return service.inbox_reject(store, rid, a.entry, a.by, a.basis)
    from kos_graph import registry as registry_mod
    from kos_graph.cli import _day
    from kos_graph.session import Session
    service._check_by_basis(a.by, a.basis, a.entry)
    a.url = a.mcp
    reg = registry_mod.compose_for_store(store, [], False, writing=True).registry
    writer = run.lake(store, a.test_lake)            # the guard, before any write
    registry_mod.ensure(reg, run.client, writer, store)
    S = Session(store, writer, reg, _day(None))
    run.S = S
    return service.inbox_reject(store, rid, a.entry, a.by, a.basis, lake=S)


def execute(run, command: str) -> int:
    a = run.args
    if command == "mcp":
        from kos_graph import mcp_server
        return mcp_server.serve(sys.stdin, sys.stdout, a.data)
    action = command.split(" ", 1)[1]
    if action in ("list", "show"):
        store = Store.open(a.data, write=False)
        try:
            answer = service.inbox_list(store, a.status) if action == "list" else service.inbox_show(store, a.entry, a.examples)
        finally:
            store.close()
        if a.json:
            print(json.dumps({"run_id": run.run_id, **answer}, ensure_ascii=False))
        else:
            print(service.words_list(answer) if action == "list" else service.words_show(answer))
        return 0
    run.store = Store.open(a.data)
    run.store.start_run(run.run_id, command)
    store, rid = run.store, run.run_id
    if action == "accept":
        result = service.inbox_accept(store, rid, a.entry, a.by, a.basis, a.name, a.key, a.parent, a.definition, a.alias, a.domain,
                                      a.range)
    elif action == "merge":
        result = service.inbox_merge(store, rid, a.entry, a.into, a.by, a.basis, a.inverse)
    elif action == "reject":
        result = _reject(run, store, rid, a)
    elif action in ("defer", "reopen"):
        result = getattr(service, f"inbox_{action}")(store, rid, a.entry, a.by, a.basis)
    else:
        pack = None
        if a.from_file:
            try:
                pack = open(a.from_file, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                from kos_graph.inbox.service import refuse
                refuse("bad_pack", place=0)
        result = service.inbox_add(store, rid, a.by, a.basis, pack, a.kind, a.level, a.name, a.definition, a.parent, a.widens,
                                   a.key, a.alias, a.domain, a.range)
    run.result = result
    return 0
