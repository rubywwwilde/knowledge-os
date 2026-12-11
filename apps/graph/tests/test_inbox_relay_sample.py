"""Recorded samples for the server's tests of the inbox (SPEC-101 part 1, item 3), beside `test_graph_run_lines.py`: the module's own
`kos-graph mcp` server runs on an invented store with pending, deferred, accepted and merged entries and with recorded runs, and every
call, answer and log line it writes is kept. With `KOS_GRAPH_SAMPLE_OUT` set to a folder the tests write there

- `graph-inbox.jsonl`: first the `tools/list` answer (`{call: "tools/list", answer: {tools}, stderr}`), then one `{call: {name, arguments},
  answer: {content, structuredContent, isError?}, stderr}` per call: the reading tools, `types_preview` on each route, each writing tool
  once done and once refused, and `in_use` while the test holds the store's lock;
- `apply-runs.jsonl`: one `{exit, line, stderr}` per `types apply` (way `--no-backfill`, way `--max-calls` with the answer folder, and a
  refused one: a stale digest), as `graph-runs.jsonl` holds a press's. The server's fixtures `graph-runs.jsonl` gets these lines appended.

Without the variable the tests only check what the samples must hold. Invented names only; no network, no model."""

import io
import json
import os
import re
from pathlib import Path

import pytest

from kos_graph import log, mcp_server
from kos_graph.store import Store

from staged_support import add_entry, add_instances
from test_graph_run_lines import Kept, LEVEL, as_real_ids
from test_extraction_cli import CID, run, stand  # noqa: F401  (the fixture)
from test_inbox_spend import put_run
from test_types_backfill import BY, GOOD, answers_dir, prepared, preview
from types_support import make_stand

OUT = os.environ.get("KOS_GRAPH_SAMPLE_OUT")
ID = {"jsonrpc": "2.0"}
OPERATION = "00000000-0000-4000-8000-000000000101"


def write(name: str, rows) -> None:
    if OUT:
        folder = Path(OUT)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


class Session:
    """One call of the module's MCP server per child, as the app starts it: `initialize`, the call, end of input."""

    def __init__(self, data, capsys):
        self.data, self.capsys, self.rows = data, capsys, []
        log.setup("00000000-0000-7000-8000-000000000101", 6, "test", OPERATION)       # as `mcp --operation-id` sets it

    def rpc(self, method, params=None):
        lines = [{**ID, "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                 {**ID, "id": 1, "method": method, **({"params": params} if params is not None else {})}]
        out = io.StringIO()
        self.capsys.readouterr()
        assert mcp_server.serve(io.StringIO("".join(json.dumps(m) + "\n" for m in lines)), out, self.data) == 0
        err = self.capsys.readouterr().err
        replies = [json.loads(x) for x in out.getvalue().splitlines()]
        return replies[1]["result"], [as_real_ids(x) for x in err.splitlines() if "[IMP:" in x]

    def call(self, name, arguments=None):
        arguments = arguments or {}
        result, stderr = self.rpc("tools/call", {"name": name, "arguments": arguments})
        self.rows.append({"call": {"name": name, "arguments": arguments}, "answer": result, "stderr": stderr})
        return result


def s_of(result):
    return result["structuredContent"]


def make_inbox(tmp_path, capsys):
    env, data = make_stand(tmp_path, ["Кольцо доверия", "Кольцо доверия", "Кольца доверия"])
    s = Store.open(data)
    add_entry(s, "P-0003", "Книга", "root", status="deferred", definition="A book.")
    add_entry(s, "P-0004", "Тема", "root", definition="A topic.")
    add_entry(s, "P-0005", "Тетрадь", "root", definition="A notebook.")
    add_entry(s, "P-0006", "Курс", "root", status="merged", merged_into="person", definition="A course.")
    add_entry(s, "P-0007", "Узел", "root", status="merged", merged_into="P-0005", definition="A node.")
    add_entry(s, "P-0008", "Дело", "root", status="rejected")
    add_entry(s, "P-0009", "Схема", "root", status="accepted", definition="A scheme.")
    for entry in ("P-0003", "P-0004", "P-0005", "P-0006", "P-0007", "P-0009"):
        add_instances(s, entry, "sha256:" + "a" * 64, "sha256:" + "b" * 64)
    add_entry(s, "P-0010", "File", "root", definition="A file.", forms=("Files",))               # SPEC-101 Amendment (a): a built-in name
    add_instances(s, "P-0010", "sha256:" + "a" * 64, quote="Файл лежит в папке проекта.", name="Файл")
    add_entry(s, "P-0011", "Узор", "root", definition="A pattern.")                            # at zero: its note was read again without it
    add_instances(s, "P-0011", "sha256:" + "c" * 64, quote="Узор из старой заметки.", name="Узор")
    from kos_graph.extraction import persist
    with s.tx():
        persist.start_run(s, run="run-P-0011-later", run_id="r", trigger="cli", content_id="sha256:" + "c" * 64, note_content_id="sha256:n",
                          epoch=1, extractor_version="3", prompt_digest="d", registry_version="0.1", model="m", injected=False, mode="staged")
        persist.finish_run(s, "run-P-0011-later", "done", None, {})
    s.close()
    for n, c in enumerate((0.01, 0.02, 0.03), 1):
        put_run(data, f"rec-b{n}", content="sha256:" + str(n) * 64, mode="backfill", cost=c, route="harness", attempts=(c,))
    put_run(data, "rec-f", content="sha256:" + "4" * 64, mode="staged", cost=0.2, seconds=90, route="harness", attempts=(0.2,))
    return data


def test_the_module_server_answers_the_calls_the_app_relays_and_the_samples_are_kept(tmp_path, capsys):
    data = make_inbox(tmp_path, capsys)
    ses = Session(data, capsys)
    listed, stderr = ses.rpc("tools/list")
    names = [t["name"] for t in listed["tools"]]
    assert names == ["inbox_list", "inbox_show", "inbox_accept", "inbox_merge", "inbox_defer", "inbox_reject", "inbox_reopen", "inbox_add",
                     "types_preview", "registry_show"]
    first = {"call": "tools/list", "answer": listed, "stderr": stderr}

    # reads
    every = ["pending", "deferred", "accepted", "merged"]
    rows = s_of(ses.call("inbox_list", {"status": every}))["entries"]
    assert {e["entry"]: e["merged_into"] for e in rows if e["merged_into"]} == {"P-0006": "person", "P-0007": "P-0005"}
    assert {e["status"] for e in rows} == set(every)
    ses.call("inbox_list")
    shown = s_of(ses.call("inbox_show", {"entry": "P-0001", "examples": 3}))
    assert shown["examples"] and all(x["quote"] for x in shown["examples"]) and shown["entry"]["merged_into"] is None
    link = s_of(ses.call("inbox_show", {"entry": "P-0002", "examples": 3}))
    assert link["entry"]["kind"] == "link_type"
    zero = s_of(ses.call("inbox_show", {"entry": "P-0011", "examples": 3}))
    assert (zero["entry"]["notes"], zero["entry"]["instances"], zero["entry"]["notes_ever"], zero["entry"]["instances_ever"]) == (0, 0, 1, 1)
    assert zero["examples"] and all(x["earlier"] and x["quote"] is not None for x in zero["examples"])
    builtin = s_of(ses.call("inbox_show", {"entry": "P-0010", "examples": 3}))
    assert builtin["entry"]["builtin"] == "file" and builtin["examples"] and not builtin["examples"][0]["earlier"]
    assert rows[0]["builtin"] is None and {e["entry"]: e["builtin"] for e in rows}["P-0010"] == "file"
    registry = s_of(ses.call("registry_show"))
    assert registry["roots"] and "made_by_code" in registry and not {"assertion", "time_kind"} & {r["key"] for r in registry["roots"]}
    direct = s_of(ses.call("types_preview", {"route": "direct"}))
    assert s_of(ses.call("types_preview"))["spend"]["route"] == "harness"          # no route: the route of the latest done full run (C-1)
    harness = s_of(ses.call("types_preview", {"route": "harness"}))
    assert direct["digest"] == harness["digest"] and harness["spend"]["route"] == "harness" and direct["spend"]["route"] == "direct"
    assert harness["spend"]["backfill"]["from"] in ("last_backfill_runs", "none")

    # each writing tool once done and once refused
    done = s_of(ses.call("inbox_accept", {"entry": "P-0001", "basis": "Accepted on the Inbox page", "by": "owner (Inbox page)"}))
    assert done["status"] == "accepted"
    refused = ses.call("inbox_accept", {"entry": "P-0001", "basis": "again", "by": "owner (Inbox page)"})
    assert refused["isError"] and s_of(refused)["reason"] == "entry_not_open"
    assert s_of(ses.call("inbox_merge", {"entry": "P-0004", "into": "P-0005", "basis": "Merged", "by": "owner (Inbox page)"}))["status"] == "merged"
    assert s_of(ses.call("inbox_merge", {"entry": "P-0004", "into": "P-0005", "basis": "again", "by": "owner (Inbox page)"}))["reason"] == "entry_not_open"
    assert s_of(ses.call("inbox_defer", {"entry": "P-0005", "basis": "Later", "by": "owner (Inbox page)"}))["status"] == "deferred"
    assert s_of(ses.call("inbox_defer", {"entry": "P-0005", "basis": "again", "by": "owner (Inbox page)"}))["reason"] == "entry_not_open"
    assert s_of(ses.call("inbox_reject", {"entry": "P-0003", "basis": "Rejected", "by": "owner (Inbox page)"}))["status"] == "rejected"
    assert s_of(ses.call("inbox_reject", {"entry": "P-9999", "basis": "none", "by": "owner (Inbox page)"}))["reason"] == "entry_unknown"
    assert s_of(ses.call("inbox_reopen", {"entry": "P-0003", "basis": "Reopened", "by": "owner (Inbox page)"}))["status"] == "pending"
    assert s_of(ses.call("inbox_reopen", {"entry": "P-0002", "basis": "pending", "by": "owner (Inbox page)"}))["reason"] == "entry_not_open"
    assert ses.call("inbox_accept", {"entry": "P-0002", "basis": "no by"})["isError"]          # `by` is the function's, not the schema's
    after = s_of(ses.call("inbox_list", {"status": ["accepted", "merged"]}))["entries"]
    assert {e["entry"] for e in after if e["release"] is None and not str(e["merged_into"]).startswith("P-")} >= {"P-0001", "P-0006"}

    # a call that loses the store's lock is `in_use`
    holder = Store.open(data)
    try:
        locked = ses.call("inbox_defer", {"entry": "P-0002", "basis": "Later", "by": "owner (Inbox page)"})
    finally:
        holder.close()
    assert locked["isError"] and s_of(locked)["reason"] == "in_use"
    assert not ses.call("inbox_list")["structuredContent"]["entries"] == []

    # no event of the module's log holds a name, a quote or a definition
    text = json.dumps(ses.rows, ensure_ascii=False)
    for row in ses.rows:
        for line in row["stderr"]:
            for secret in ("Кольцо", "Книга", "Тема", "owner (Inbox page)", "Accepted on the Inbox page"):
                assert secret not in line
    assert all(OPERATION in line for row in ses.rows for line in row["stderr"])         # every event carries the caller's operation
    assert "A topic." in text                      # the answers hold them; the log does not
    write("graph-inbox.jsonl", [first, *ses.rows])


def apply_row(kept, code, out, err):
    return kept.take(code, out, err)


def test_a_types_apply_without_re_reading_is_recorded(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    kept = Kept()
    p = preview(lake, data, capsys)
    pull = ["types", "apply", "--data", data, "--mcp", "http://127.0.0.1:1/mcp", "--test-lake", "--today", "2027-02-01", *LEVEL]
    # a stale digest is refused (exit 6) and starts nothing
    code, out, err = run([*pull, "--preview", "0" * 64, f"--by=owner (Inbox page)", f"--basis=-a why that starts with a dash", "--no-backfill"], lake, capsys)
    assert code == 6 and "preview_stale" in err
    kept.take(code, out, err)
    code, out, err = run([*pull, "--preview", p["digest"], f"--by=owner (Inbox page)", f"--basis=-a why that starts with a dash", "--no-backfill"],
                         lake, capsys)
    assert code == 0, err[-1500:]
    row = kept.take(code, out, err)
    line = kept.runs[-1]["line"]
    assert line["backfills"]["requests"] == 0 and line["release"] == 1 and any("RELEASE_APPLIED" in x for x in kept.runs[-1]["stderr"])
    assert not any("-a why" in x or "owner (Inbox page)" in x for x in kept.runs[-1]["stderr"])
    write("apply-runs-no-backfill.jsonl", kept.runs)


def test_a_types_apply_with_re_reading_is_recorded(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    kept = Kept()
    p = preview(lake, data, capsys)
    d = answers_dir(tmp, GOOD)
    code, out, err = run(["types", "apply", "--data", data, "--mcp", "http://127.0.0.1:1/mcp", "--test-lake", "--today", "2027-02-01", *LEVEL,
                          "--preview", p["digest"], "--by=owner's agent (MCP: invented client)", "--basis=Applied and re-read",
                          "--max-calls", str(p["backfill"]["calls"]), "--answer-dir", d], lake, capsys)
    assert code == 0, err[-1500:]
    kept.take(code, out, err)
    line = kept.runs[-1]["line"]
    assert line["backfills"]["done"] == 1 and "BACKFILL_SELECTED" in "".join(kept.runs[-1]["stderr"])
    # the same call over the limit is refused at the module
    lake2_code, out, err = run(["types", "apply", "--data", data, "--mcp", "http://127.0.0.1:1/mcp", "--test-lake", *LEVEL, "--preview", "0" * 64,
                                "--by=x", "--basis=y", "--max-calls", "0"], lake, capsys)
    assert lake2_code == 6
    write("apply-runs-backfill.jsonl", kept.runs)
