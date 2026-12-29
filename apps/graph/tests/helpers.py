"""Test scaffolding: a store, a fake Lake marked and ensured, and a small builder of invented batches."""

from __future__ import annotations

import datetime as dt
import hashlib

from fakelake import FakeLake

from kos_graph import log, registry
from kos_graph.guard import connect_test_lake, mark_test_lake
from kos_graph.lake import LakeClient
from kos_graph.session import Session
from kos_graph.store import Store

TODAY = dt.date(2026, 11, 9)


def sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class Env:
    def __init__(self, tmp_path, extra_registry=None, ensure=True, mark=True, level=11):
        log.setup("00000000-0000-7000-8000-000000000001", level, "test")
        self.commands = 1
        self.lake = FakeLake()
        self.store = Store.open(tmp_path / "store")
        self.reg = registry.load_with_base(extra_registry or [])
        self.client = LakeClient("http://127.0.0.1:1/mcp", "run1", transport=self.lake)
        if mark:
            mark_test_lake(self.client, self.store)
        _, self.writer = connect_test_lake("http://127.0.0.1:1/mcp", "run1", self.store, True, self.lake) if mark else (None, None)
        self.client = self.writer.client if self.writer else self.client
        if ensure and mark:
            registry.ensure(self.reg, self.client, self.writer, self.store)

    def command(self, name, work):
        """One command as `cli.main` runs it: a run ID of its own and a row in the store, which ends `done` only when the work came back."""
        self.commands += 1
        run_id = f"00000000-0000-7000-8000-{self.commands:012d}"
        log._STATE["run_id"] = run_id
        self.store.start_run(run_id, name)
        answer = work()
        self.store.end_run(run_id, "done", "{}")
        return answer

    def enter(self, batches, today=TODAY, run=None):
        from kos_graph.enter import enter_batches
        return self.command("enter", lambda: enter_batches(self.store, self.writer, self.reg, batches, today, run))

    def project(self, today=TODAY):
        from kos_graph.project import run_project
        S = Session(self.store, self.writer, self.reg, today)
        self.command("project", lambda: run_project(S))
        return S


def batch(file="f1", text="x", claims=(), objects=(), document_date="2026-09-01", complete=True, epoch=1,
          meeting_date=None, modified_at=None, content_id=None):
    return {"format": "kos-graph.claims/1",
            "source": {"file": file, "content_id": content_id or sha(text), "note_epoch": epoch, "note_content_id": None,
                       "reference": {"document_date": document_date, "meeting_date": meeting_date, "modified_at": modified_at},
                       "complete": complete},
            "objects": list(objects), "claims": list(claims)}


def person(ref="p1", name="Ann Alpha", aliases=()):
    return {"ref": ref, "type": "person", "name": name, "aliases": list(aliases)}


def role_claim(ref, role, quote, written=None, kind="holds_at", subject_ref=None):
    c = {"origin": "model", "subject": {"ref": ref}, "relation": "role", "value": {"text": role}, "quote": quote}
    if written:
        c["time"] = [{"as_written": written, "kind": kind}]
    return c


def lake_id(env, ref):
    return env.store.get_ref(env.store.marker, ref)["lake_id"]


EXT = '''format = "kos-graph.registry/1"
version = "0.2"
[[value_class]]
key = "weight"
name = "Weight"
subject_types = ["person", "organization"]
value_kind = "numbers"
single_valued = {single}
since = "0.2"
[[value_class]]
key = "badge"
name = "Badge"
subject_types = ["person"]
value_kind = "texts"
single_valued = false
since = "0.2"
'''


WORK_EXT = '''format = "kos-graph.registry/1"
version = "0.1"

[[object_type]]
key = "milestone"
name = "Milestone"
parent = "work"
aliases = []
since = "0.1"
system = false
'''


def work_ext(tmp_path, name="work_ext.toml"):
    """An invented extension file that gives Work a hidden subtype, so that the subtypes pass runs for Work (SPEC-074 Amendment 2)."""
    path = tmp_path / name
    path.write_text(WORK_EXT)
    return path


def ext_registry(tmp_path, single="true", name="ext.toml"):
    path = tmp_path / name
    path.write_text(EXT.format(single=single))
    return path


def lake_values(env, ref_or_id, prop_name):
    oid = ref_or_id if ref_or_id in env.lake.objs else lake_id(env, ref_or_id)
    view = env.lake.t_get_object(oid)
    for group in (view["properties"], view["extraProperties"]):
        for p in group:
            if p["name"] == prop_name:
                return [v["object"]["text"] if v["object"]["text"] is not None else v["object"]["name"] for v in p["values"]]
    return []


def assertion_rows(env, **where):
    sql = "SELECT * FROM asrt_assertions" + "".join(f" {'WHERE' if i == 0 else 'AND'} {k}=?" for i, k in enumerate(where))
    return env.store.q(sql, tuple(where.values()))


def assertion_values(env, lake_id_, prop_name):
    return lake_values(env, lake_id_, prop_name)


def forbidden_strings() -> list:
    """Strings no file of the repository's output may hold: a home path, plus the machine's own list (one per line, lower case),
    kept outside the repository and named by `KOS_FORBIDDEN_STRINGS_FILE`, so the repository never spells a name it forbids."""
    import os
    found = ["/users/"]
    path = os.environ.get("KOS_FORBIDDEN_STRINGS_FILE")
    if path:
        from pathlib import Path as _P
        found += [line.strip().lower() for line in _P(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return found
