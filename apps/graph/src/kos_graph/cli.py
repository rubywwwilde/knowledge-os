"""The command `kos-graph`: arguments, the run's log, the output line and the exit codes of the shared table."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import uuid

from kos_graph import __version__, fault, log, registry as registry_mod
from kos_graph.claims import read_batches
from kos_graph.dates import parse_iso
from kos_graph.errors import (GraphError, InboxRefused, InputRefused, LakeAddressRefused, LakeError, StoreRefused, TestLakeRefused,
                              UsageError)
from kos_graph.guard import SEPARATE, binding_mode, check_workspace, connect_test_lake, mark_test_lake, mark_with_files, open_test_lake
from kos_graph.lake import LakeClient
from kos_graph.store import Store

WRITING = {"lake mark-test", "schema ensure", "enter", "project", "prepare", "owner", "process", "show", "export",
           "inbox accept", "inbox merge", "inbox defer", "inbox reject", "inbox reopen", "inbox add", "types apply",
           "store relabel-material"}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError("usage", message=message)


def _parser() -> argparse.ArgumentParser:
    p = Parser(prog="kos-graph")
    top = p.add_subparsers(dest="group", required=True, parser_class=Parser)

    def common(sp, url=True, test_lake=True, registry=False, today=False):
        if url:
            sp.add_argument("--url", required=True)
        sp.add_argument("--data", required=True)
        if test_lake:
            sp.add_argument("--test-lake", action="store_true")
        if registry:
            sp.add_argument("--registry", action="append", default=[])
            if test_lake:                      # a writing command may also empty the recorded set (SPEC-074)
                sp.add_argument("--registry-none", action="store_true")
        if today:
            sp.add_argument("--today")
        sp.add_argument("--log-level", type=int, default=4)
        sp.add_argument("--operation-id")

    lake = top.add_parser("lake")
    lsub = lake.add_subparsers(dest="sub", required=True, parser_class=Parser)
    mark = lsub.add_parser("mark-test")
    common(mark, test_lake=False)
    mark.add_argument("--new-empty-lake", action="store_true")
    mark.add_argument("--with-files", action="store_true")
    mark.add_argument("--separate-user-types", action="store_true",
                      help="With --with-files on first setup, create separate graph definitions even for matching names.")
    check = lsub.add_parser("check")
    common(check)
    schema = top.add_parser("schema")
    ssub = schema.add_subparsers(dest="sub", required=True, parser_class=Parser)
    ens = ssub.add_parser("ensure")
    common(ens, registry=True)
    enter = top.add_parser("enter")
    common(enter, registry=True, today=True)
    enter.add_argument("--claims", required=True)
    project = top.add_parser("project")
    common(project, registry=True, today=True)
    history = top.add_parser("history")
    common(history, test_lake=False, registry=True)
    who = history.add_mutually_exclusive_group(required=True)
    who.add_argument("--object")
    who.add_argument("--ref")
    history.add_argument("--as-of", required=True)
    history.add_argument("--all", action="store_true")
    history.add_argument("--json", action="store_true")
    store = top.add_parser("store")
    stsub = store.add_subparsers(dest="sub", required=True, parser_class=Parser)
    info = stsub.add_parser("info")
    info.add_argument("--data", required=True)
    info.add_argument("--log-level", type=int, default=4)
    info.add_argument("--operation-id")
    relabel = stsub.add_parser("relabel-material")             # SPEC-104 A4: the material of the stored runs, from their notes
    common(relabel)
    relabel.add_argument("--again", action="store_true")
    idx = top.add_parser("index")
    isub = idx.add_subparsers(dest="sub", required=True, parser_class=Parser)
    icheck = isub.add_parser("check")
    icheck.add_argument("--data", required=True)
    icheck.add_argument("--log-level", type=int, default=4)
    icheck.add_argument("--operation-id")
    reg = top.add_parser("registry")
    rsub = reg.add_subparsers(dest="sub", required=True, parser_class=Parser)
    rshow = rsub.add_parser("show")
    rshow.add_argument("--data", required=True)
    rshow.add_argument("--json", action="store_true")
    rshow.add_argument("--toml", action="store_true")
    rshow.add_argument("--log-level", type=int, default=4)
    rshow.add_argument("--operation-id")
    from kos_graph.extraction import commands as extraction_commands
    extraction_commands.add_parsers(top, common)
    from kos_graph.inbox import commands as inbox_commands
    inbox_commands.add_parsers(top)
    from kos_graph.inbox import types_commands
    types_commands.add_parsers(top)
    from kos_graph import ledger_commands
    ledger_commands.add_parsers(top)              # SPEC-074 Amendment 6 (`retype`) and SPEC-069 amendment 37 (`emptied`)
    return p


def _day(text: str | None) -> dt.date:
    if text is None:
        return dt.datetime.now(dt.UTC).date()
    d = parse_iso(text)
    if d is None:
        raise UsageError("bad_date")
    return d


def _summary_line(S, client, command, run_id, outcome) -> dict:
    out = {"run_id": run_id, "command": command, "outcome": outcome}
    out.update(S.counts if S else {})
    if command == "process" and S:              # SPEC-069 amendment 37 and SPEC-074 Amendment 6: the note runs' totals
        out["trashed"] = S.counts.get("objects_trashed", 0)
        out["retyped"] = S.__dict__.get("retyped", 0)
    out["contradictions"] = S.contradictions if S else []
    out["lake_calls"] = {t: len(v) for t, v in (client.timings if client else {}).items()}
    out["lake_ms"] = int(sum(sum(v) for v in (client.timings if client else {}).values()) * 1000)
    return out


class Run:
    def __init__(self, args, command, run_id, transport):
        self.args, self.command, self.run_id, self.transport = args, command, run_id, transport
        self.store = None
        self.client = None
        self.S = None
        self.result = None

    def lake(self, store, test_lake):
        try:
            client, writer = connect_test_lake(self.args.url, self.run_id, store, test_lake, self.transport)
        except TestLakeRefused as e:
            self.client = getattr(e, "client", None)
            raise
        self.client = client
        return writer

    def execute(self) -> int:
        a, cmd = self.args, self.command
        from kos_graph.extraction import commands as extraction_commands
        if cmd in extraction_commands.COMMANDS:
            return extraction_commands.execute(self, cmd)
        if cmd == "store info":
            store = Store.open(a.data, write=False)
            try:
                print(json.dumps(store.info(), ensure_ascii=False))
            finally:
                store.close()
            return 0
        if cmd == "store relabel-material":
            return self.relabel_material()
        if cmd == "index check":
            return self.index_check()
        if cmd == "history":
            return self.history()
        if cmd == "registry show":
            return self.registry_show()
        if cmd.startswith("retype ") or cmd.startswith("emptied "):
            from kos_graph import ledger_commands
            return ledger_commands.execute(self, cmd)
        if cmd.startswith("types "):
            from kos_graph.inbox import types_commands
            return types_commands.execute(self, cmd)
        if cmd.startswith("inbox ") or cmd == "mcp":
            from kos_graph.inbox import commands as inbox_commands
            return inbox_commands.execute(self, cmd)
        if cmd == "lake check":
            return self.lake_check()
        if cmd == "lake mark-test" and a.separate_user_types and not a.with_files:
            raise UsageError("separate_requires_with_files")
        if cmd == "lake mark-test" and a.new_empty_lake == a.with_files:
            raise UsageError("mark_option_twice" if a.with_files else "new_empty_lake_missing")  # before anything, the store included, is created
        if cmd == "lake mark-test" and a.with_files:
            check_workspace(a.url, a.data)
        self.store = Store.open(a.data)
        if cmd == "lake mark-test":
            # A request to convert an ordinary binding is never a setup run. Record its refusal only in the log.
            if not (a.separate_user_types and self.store.marker and not self.store.meta(SEPARATE)):
                self.store.start_run(self.run_id, cmd)
            try:
                self.client = LakeClient(a.url, self.run_id, transport=self.transport)
            except LakeAddressRefused:
                log.event(9, "guard", "TEST_LAKE_REFUSED", reason="not_loopback")
                raise TestLakeRefused("not_loopback") from None
            if a.with_files:
                marker, how = mark_with_files(self.client, self.store, separate_user_types=a.separate_user_types)
                self.result = {"marker": marker, "mark": how, **binding_mode(self.store)}
            else:
                self.result = {"marker": mark_test_lake(self.client, self.store)}
            return 0
        composed = registry_mod.compose_for_store(self.store, a.registry, a.registry_none, writing=True)
        reg = composed.registry
        self.store.start_run(self.run_id, cmd)     # after the composition: a refused registry leaves no run row
        batches = None
        if cmd == "enter":
            try:
                text = open(a.claims, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                raise InputRefused("not_json", line=0) from None
            batches = read_batches(text)
            _check_declarations(batches, reg)
        today = _day(getattr(a, "today", None))
        writer = self.lake(self.store, a.test_lake)
        registry_mod.precheck(reg, self.store)                                # every refusal the store alone can give, then
        registry_mod.record_files(self.store, composed, self.run_id)       # the first write: after the composition passed
        counts = registry_mod.ensure(reg, self.client, writer, self.store)
        if cmd == "schema ensure":
            self.result = {"schema": counts}
            return 0
        from kos_graph.session import Session
        S = Session(self.store, writer, reg, today)
        self.S = S
        if cmd == "project":
            from kos_graph.project import run_project
            run_project(S)
            return 0
        from kos_graph.enter import enter_batches
        from kos_graph import retype as retype_mod
        retype_mod.read_back(self.store, self.client, reg, self.run_id)           # SPEC-122: the owner's type change in the Lake, read before the first batch
        res = enter_batches(self.store, writer, reg, batches, today, run=None)
        self.S_counts = res["summary"]
        S.counts.update({k: v for k, v in res["summary"].items() if k in S.counts})
        S.contradictions = res["summary"]["contradictions"]
        self.result = {"batches_detail": res["batches"]}
        return 1 if S.counts["refused"] else 0

    def relabel_material(self) -> int:
        """SPEC-104 A4: reads the Lake only (after the test-Lake guard) and writes the store only; the store's lock is taken as a writing command takes it."""
        from kos_graph.extraction import material
        a = self.args
        self.store = Store.open(a.data)
        self.lake(self.store, a.test_lake)             # the guard: a refusal writes nothing
        self.store.start_run(self.run_id, self.command)
        counts = material.relabel(self.store, self.client, again=a.again)
        self.result = {"material_relabel": counts, "material_checked": material.checked(self.store)}
        return 0

    def registry_show(self) -> int:
        from kos_graph import registry_show
        a = self.args
        store = Store.open(a.data, write=False)
        try:
            reg = registry_mod.compose_for_store(store, [], False, writing=False).registry
            d = registry_show.describe(reg, store.schema_version)
        finally:
            store.close()
        if a.toml:
            print(registry_show.toml(reg))
        elif a.json:
            print(json.dumps({"run_id": self.run_id, **d}, ensure_ascii=False))
        else:
            print(registry_show.words(d))
        return 0

    def index_check(self) -> int:
        """SPEC-069 amendment 25: reads the store only (no lock, no Lake) and prints the stored cross-script aliases of Persons that fail the guard."""
        from kos_graph.extraction.index_check import check
        store = Store.open(self.args.data, write=False)
        try:
            reg = registry_mod.compose_for_store(store, [], False, writing=False).registry if store.schema_version >= 2 else None
            out = check(store, reg)
        finally:
            store.close()
        log.event(8, "index", "INDEX_CHECKED", aliases_checked=out["aliases_checked"], aliases_failing=out["aliases_failing"])
        print(json.dumps({"run_id": self.run_id, "store_version": store.schema_version, **out}, ensure_ascii=False))
        return 0

    def lake_check(self) -> int:
        store = Store.open(self.args.data, write=False)  # no store: exit 5 `unreadable`; only a writing command creates one
        try:
            self.lake(store, self.args.test_lake)
        finally:
            store.close()
        return 0

    def history(self) -> int:
        from kos_graph.history import format_lines, read_history
        from kos_graph.session import Session
        a = self.args
        as_of = parse_iso(a.as_of)
        if as_of is None:
            raise UsageError("bad_date")
        store = Store.open(a.data, write=False)
        try:
            reg = registry_mod.compose_for_store(store, a.registry, False, writing=False).registry
            try:
                client = LakeClient(a.url, self.run_id, transport=self.transport)
            except LakeAddressRefused:
                log.event(9, "guard", "TEST_LAKE_REFUSED", reason="not_loopback")
                raise TestLakeRefused("not_loopback") from None
            self.client = client
            marker = store.marker
            S = Session(store, None, reg, None, None, client=client)
            object_id = a.object
            if a.ref:
                row = store.get_ref(marker, a.ref) if marker else None
                if row is None:
                    raise InputRefused("object_not_found", line=0)
                object_id = row["lake_id"]
            out = read_history(S, object_id, as_of, a.all)
        finally:
            store.close()
        print(json.dumps(out, ensure_ascii=False) if a.json else format_lines(out))
        return 0


def _check_declarations(batches, reg) -> None:
    for b in batches:
        for d in b.objects:
            if "type" in d and "lake_id" in d and d["type"] not in reg.object_types:
                raise InputRefused("unknown_type", line=b.line)          # SPEC-074 Amendment 6: a retype names a type the registry holds
            if "type" in d and (d["type"] not in reg.object_types or reg.object_types[d["type"]].system):
                raise InputRefused("bad_shape", line=b.line)


def main(argv=None, transport=None) -> int:
    run_id = str(uuid.uuid7())
    try:
        args = _parser().parse_args(argv)
    except UsageError as e:
        sys.stderr.write(f"kos-graph: {e.fields.get('message', 'usage')}\n")
        return 2
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 0
    command = " ".join(x for x in (args.group, getattr(args, "sub", None)) if x)
    log.setup(run_id, args.log_level, command, getattr(args, "operation_id", None))
    spec = os.environ.get("KOS_GRAPH_FAULT")
    if spec is not None and not fault.valid(spec):
        log.event(10, "cli", "RUN_FAILED", command=command, step="fault", reason="fault_unknown", error_class="UsageError")
        sys.stderr.write("kos-graph: KOS_GRAPH_FAULT is not a known value\n")
        return 2
    started = time.perf_counter()
    log.event(6, "cli", "RUN_STARTED", command=command, version=__version__,
              today=getattr(args, "today", None) or dt.datetime.now(dt.UTC).date().isoformat())
    if spec:
        fault.arm(spec)
        log.event(10, "cli", "FAULT_ARMED", command=command, fault=spec, reason="test_setting", error_class="-")
    run = Run(args, command, run_id, transport)
    outcome, code, reason, step = "done", 0, None, "run"
    refused_fields: dict = {}
    try:
        try:
            code = run.execute()
            if code in (7, 8):
                outcome = "not_done"
            if code == 8:
                reason = "allowance_exhausted" if (run.result or {}).get("stopped") == "allowance_exhausted" else "quota_exhausted"
        except UsageError as e:
            log.event(10, "cli", "RUN_FAILED", command=command, step="arguments", reason=e.reason, error_class="UsageError")
            outcome, code, reason = "refused", 2, e.reason
        except InputRefused as e:
            log.event(9, "cli", "INPUT_REFUSED", line=e.fields.get("line", 0), reason=e.reason)
            outcome, code, reason = "refused", 6, e.reason
        except (TestLakeRefused, StoreRefused) as e:
            outcome, code, reason = "refused", e.exit_code, e.reason
            refused_fields = {k: v for k, v in e.fields.items() if k in ("message", "mark_type", "mark_object")}
        except GraphError as e:
            code, reason = e.exit_code, e.reason
            if isinstance(e, InboxRefused):          # the refusal's line names the entry, and the one that uses it (SPEC-074)
                refused_fields = {k: v for k, v in e.fields.items() if k in ("entry", "used_by", "place", "instance", "unknown_types", "accept_first")}
            if e.exit_code == 6:
                outcome = "refused"
            else:
                outcome = "not_done"
                if not isinstance(e, LakeError):
                    log.event(10, "cli", "RUN_FAILED", command=command, step=step, reason=e.reason, error_class=type(e).__name__)
                else:
                    log.event(10, "cli", "RUN_FAILED", command=command, step="lake", reason=e.reason, error_class=type(e).__name__)
        except Exception as e:  # an error nobody foresaw is reported at the entry point
            outcome, code, reason = "not_done", 5, "unforeseen"
            log.event(10, "cli", "RUN_FAILED", command=command, step=step, reason="unforeseen", error_class=type(e).__name__)
        except KeyboardInterrupt:  # Ctrl-C: reported, and raised again so that the process ends as it did
            outcome, reason = "not_done", "stopped"
            log.event(10, "cli", "RUN_FAILED", command=command, step=step, reason="stopped", error_class="KeyboardInterrupt")
            raise
    finally:
        S = run.S
        summary = _summary_line(S, run.client, command, run_id, outcome)
        if reason:
            summary["reason"] = reason
        summary.update(refused_fields)
        if run.result:
            summary.update({k: v for k, v in run.result.items() if k != "batches_detail"})
        counts = {k: v for k, v in summary.items() if isinstance(v, int) and k not in ("lake_ms",)}
        ms = int((time.perf_counter() - started) * 1000)
        log.event(9, "cli", "RUN_FINISHED", command=command, outcome=outcome, **counts, ms=ms,
                  **({"reason": reason} if code == 8 else {}))
        if run.store is not None:
            try:
                run.store.end_run(run_id, outcome, json.dumps(summary, ensure_ascii=False))
            except Exception:
                pass
            run.store.close()
        if run.client:
            try:
                run.client.close()
            except Exception:
                pass
        if command in WRITING or outcome != "done":
            if command not in ("history", "store info", "registry show", "index check", "inbox list", "inbox show", "types preview", "mcp") or outcome != "done":
                print(json.dumps(summary, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
