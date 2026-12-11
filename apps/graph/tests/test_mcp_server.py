"""The module's own MCP server over standard input and output: the framing, the ten tools with their schemas, and the same
answers as the commands (SPEC-074 slice 4; DEC-076; AC-7 over MCP)."""

import io
import json
import sys

import pytest
from fakelake import FakeLake

from kos_graph import cli, log, mcp_server
from kos_graph.inbox import tools
from kos_graph.store import Store

from staged_support import add_entry, add_instances
from test_cli import run
from test_inbox_commands import BY, PACK, cmd, rows, status

BYARGS = {"by": "tester", "basis": "SPEC-074/AC-7"}


@pytest.fixture(autouse=True)
def _log():
    log.setup("00000000-0000-7000-8000-000000000005", 4, "test")


def make(tmp_path, capsys, name="d"):
    d = str(tmp_path / name)
    assert run(["prepare", "--data", d], FakeLake(), capsys)[0] == 0
    s = Store.open(d)
    add_entry(s, "P-0001", "Идея", "root", definition="An idea.", forms=["Идеи"])
    add_entry(s, "P-0002", "Книга", "root", status="deferred", definition="A book.")
    add_entry(s, "P-0003", "Слог", "root", definition="A syllable.")
    add_entry(s, "P-0004", "Задание", "root", definition="A duty.")
    add_instances(s, "P-0001", "sha256:a", "sha256:b")
    s.close()
    return d


def rpc(data, *messages, raw=None):
    lines = raw if raw is not None else "".join(json.dumps(m) + "\n" for m in messages)
    out = io.StringIO()
    code = mcp_server.serve(io.StringIO(lines), out, data)
    assert code == 0
    return [json.loads(line) for line in out.getvalue().splitlines()]


def call(data, name, arguments=None, ident=1):
    [reply] = rpc(data, {"jsonrpc": "2.0", "id": ident, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}})
    return reply


def structured(reply):
    return reply["result"]["structuredContent"]


def strip(d):
    return {k: v for k, v in d.items() if k != "run_id"}


def test_initialize_ping_and_the_notification_follow_the_protocol(tmp_path, capsys):
    d = make(tmp_path, capsys)
    replies = rpc(d, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                  {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                  {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    assert [r["id"] for r in replies] == [1, 2, 3]
    assert replies[0]["result"]["protocolVersion"] == "2025-03-26" and replies[2]["result"]["protocolVersion"] == "2025-06-18"
    assert replies[0]["result"]["serverInfo"]["name"] == "kos-graph" and replies[0]["result"]["capabilities"] == {"tools": {}}
    assert replies[1]["result"] == {}


def test_tools_list_gives_the_ten_tools_with_closed_input_schemas(tmp_path, capsys):
    d = make(tmp_path, capsys)
    [reply] = rpc(d, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    listed = reply["result"]["tools"]
    assert [t["name"] for t in listed] == ["inbox_list", "inbox_show", "inbox_accept", "inbox_merge", "inbox_defer", "inbox_reject",
                                           "inbox_reopen", "inbox_add", "types_preview", "registry_show"]
    assert all(t["inputSchema"]["type"] == "object" and t["inputSchema"]["additionalProperties"] is False and t["description"] for t in listed)
    by = {t["name"]: t["inputSchema"] for t in listed}
    assert by["inbox_show"]["required"] == ["entry"] and by["inbox_merge"]["required"] == ["entry", "into"]
    assert by["inbox_show"]["properties"]["examples"] == {"type": "integer", "minimum": 1, "maximum": 10}
    assert by["inbox_accept"]["properties"]["aliases"] == {"type": "array", "items": {"type": "string"}}
    assert by["types_preview"]["properties"] == {"price_in": {"type": "number"}, "price_out": {"type": "number"},
                                                 "route": {"type": "string", "enum": ["direct", "harness", "auto"]}}
    assert set(by["inbox_add"]["properties"]) == {"by", "basis", "pack", "kind", "level", "name", "definition", "parent", "widens",
                                                  "key", "aliases", "domain", "range"}
    assert "required" not in by["inbox_accept"]["properties"] and "by" not in by["inbox_accept"].get("required", [])


def test_protocol_errors(tmp_path, capsys):
    d = make(tmp_path, capsys)
    out = rpc(d, raw='not json\n{"jsonrpc":"2.0","id":7,"method":"nothing/here"}\n[]\n{"jsonrpc":"2.0","id":8,"method":"tools/call",'
                      '"params":{"name":"no_such_tool","arguments":{}}}\n\n{"jsonrpc":"2.0","method":"unknown/notice"}\n')
    assert [(r["id"], r["error"]["code"]) for r in out] == [(None, -32700), (7, -32601), (None, -32600), (8, -32602)]
    err = capsys.readouterr().err
    assert "MCP_PROTOCOL_ERROR" in err and "code=-32700" in err and "MCP_SERVER_READY" in err and "tools=10" in err


def test_arguments_that_do_not_match_the_schema_give_invalid_arguments_with_the_field(tmp_path, capsys):
    d = make(tmp_path, capsys)
    for name, args, field in (("inbox_show", {"entry": 5}, "entry"), ("inbox_show", {}, "entry"),
                              ("inbox_show", {"entry": "P-0001", "examples": 11}, "examples"),
                              ("inbox_show", {"entry": "P-0001", "examples": True}, "examples"),
                              ("inbox_list", {"status": ["bogus"]}, "status"), ("inbox_list", {"status": "pending"}, "status"),
                              ("inbox_accept", {"entry": "P-0001", "aliases": "one"}, "aliases"),
                              ("inbox_accept", {"entry": "P-0001", "extra": 1}, "extra"), ("inbox_defer", ["x"], "arguments"),
                              ("types_preview", {"price_in": "1"}, "price_in"), ("registry_show", {"format": "toml"}, "format"),
                              ("inbox_add", {"kind": "other"}, "kind")):
        reply = call(d, name, args)
        assert reply["result"]["isError"] is True and structured(reply) == {"reason": "invalid_arguments", "field": field}, (name, args)
    assert status(d, "P-0001") == "pending"


def test_a_read_tool_answers_what_its_command_prints_but_for_the_run_id(tmp_path, capsys):
    d = make(tmp_path, capsys)
    code, out, _ = cmd(capsys, d, "list", "--json")
    reply = call(d, "inbox_list")
    assert "isError" not in reply["result"] and strip(structured(reply)) == strip(out)
    assert json.loads(reply["result"]["content"][0]["text"]) == structured(reply) and structured(reply)["run_id"] != out["run_id"]
    code, out, _ = cmd(capsys, d, "list", "--status", "deferred", "--json")
    assert strip(structured(call(d, "inbox_list", {"status": ["deferred"]}))) == strip(out)
    code, out, _ = cmd(capsys, d, "show", "--entry", "P-0001", "--examples", "2", "--json")
    assert strip(structured(call(d, "inbox_show", {"entry": "P-0001", "examples": 2}))) == strip(out)
    code, out, _ = run(["registry", "show", "--data", d, "--json"], FakeLake(), capsys)[0:2] + (None,)
    shown = json.loads(out)
    reg = structured(call(d, "registry_show", {"format": "json"}))
    assert strip(reg) == strip(shown) and reg["version"] == "0.1" and reg["store_version"] == 7


def test_every_writing_tool_gives_what_its_command_gives_on_the_same_state(tmp_path, capsys):
    a, b = make(tmp_path, capsys, "a"), make(tmp_path, capsys, "b")
    pairs = [
        (["accept", "--entry", "P-0001", "--name", "Notion", "--definition", "A thought.", "--alias", "Thought", *BY],
         "inbox_accept", {"entry": "P-0001", "name": "Notion", "definition": "A thought.", "aliases": ["Thought"], **BYARGS}),
        (["merge", "--entry", "P-0004", "--into", "task", *BY], "inbox_merge", {"entry": "P-0004", "into": "task", **BYARGS}),
        (["defer", "--entry", "P-0003", *BY], "inbox_defer", {"entry": "P-0003", **BYARGS}),
        (["reject", "--entry", "P-0002", *BY], "inbox_reject", {"entry": "P-0002", **BYARGS}),
        (["reopen", "--entry", "P-0003", *BY], "inbox_reopen", {"entry": "P-0003", **BYARGS}),
        (["add", "--kind", "object_type", "--name", "Place", "--definition", "A place.", "--alias", "Spot", *BY],
         "inbox_add", {"kind": "object_type", "name": "Place", "definition": "A place.", "aliases": ["Spot"], **BYARGS}),
        (["add", "--from", str(PACK), *BY], "inbox_add", {"pack": PACK.read_text(encoding="utf-8"), **BYARGS}),
    ]
    for args, tool, arguments in pairs:
        code, out, _ = cmd(capsys, a, *args)
        reply = call(b, tool, arguments)
        assert code == 0 and "isError" not in reply["result"], (tool, structured(reply))
        got = structured(reply)
        assert {k: v for k, v in got.items() if k != "run_id"} == {k: out[k] for k in got if k != "run_id"}, tool
    for table in ("inbox_entries", "inbox_forms", "inbox_decisions"):
        strip_cols = lambda rs: [{k: v for k, v in r.items() if k not in ("decided_at", "created_at", "run_id", "run", "created_run")} for r in rs]  # noqa: E731
        assert strip_cols(rows(a, f"SELECT * FROM {table} ORDER BY 1, 2")) == strip_cols(rows(b, f"SELECT * FROM {table} ORDER BY 1, 2")), table


def test_a_refusal_is_an_error_result_with_its_reason_and_entry_and_leaves_the_inbox_unchanged(tmp_path, capsys):
    d = make(tmp_path, capsys)
    before = rows(d, "SELECT * FROM inbox_entries") + rows(d, "SELECT * FROM inbox_decisions")
    for tool, args, reason, entry in (("inbox_accept", {"entry": "P-0099", **BYARGS}, "entry_unknown", "P-0099"),
                                      ("inbox_defer", {"entry": "P-0001"}, "by_missing", "P-0001"),
                                      ("inbox_defer", {"entry": "P-0001", "by": "x"}, "basis_missing", "P-0001"),
                                      ("inbox_reopen", {"entry": "P-0001", **BYARGS}, "entry_not_open", "P-0001"),
                                      ("inbox_merge", {"entry": "P-0001", "into": "P-0001", **BYARGS}, "merge_into_itself", "P-0001")):
        reply = call(d, tool, args)
        assert reply["result"]["isError"] is True and structured(reply) == {"reason": reason, "entry": entry}, tool
    assert rows(d, "SELECT * FROM inbox_entries") + rows(d, "SELECT * FROM inbox_decisions") == before
    err = capsys.readouterr().err
    assert "INBOX_REFUSED" in err and "MCP_TOOL_CALLED" in err and "outcome=refused" in err and "command=mcp:inbox_accept" in err


def test_a_writing_call_while_another_process_holds_the_store_is_in_use_and_a_read_is_not(tmp_path, capsys):
    d = make(tmp_path, capsys)
    held = Store.open(d)
    try:
        reply = call(d, "inbox_defer", {"entry": "P-0001", **BYARGS})
        assert reply["result"]["isError"] is True and structured(reply)["reason"] == "in_use"
        assert "isError" not in call(d, "inbox_list")["result"]
    finally:
        held.close()
    assert "isError" not in call(d, "inbox_defer", {"entry": "P-0001", **BYARGS})["result"]


def test_types_preview_answers_what_its_command_prints_but_for_the_run_id(tmp_path, capsys):
    d = make(tmp_path, capsys)
    assert cmd(capsys, d, "accept", "--entry", "P-0001", *BY)[0] == 0
    code, out, _ = run(["types", "preview", "--data", d, "--json", "--price-in", "1", "--price-out", "2"], FakeLake(), capsys)
    assert code == 0
    shown = json.loads(out)
    reply = call(d, "types_preview", {"price_in": 1, "price_out": 2})
    assert "isError" not in reply["result"] and strip(structured(reply)) == strip(shown)
    assert shown["release"]["number"] == 1 and shown["from_draft"]["model_calls"] == 0
    reply = call(d, "types_preview", {"price_in": 1})
    assert reply["result"]["isError"] is True and structured(reply)["reason"] == "invalid_arguments"
    assert "isError" not in call(d, "types_preview")["result"]


def test_a_missing_store_is_an_error_result_not_a_crash(tmp_path):
    reply = call(str(tmp_path / "none"), "inbox_list")
    assert reply["result"]["isError"] is True and structured(reply)["reason"] == "unreadable"


def test_the_command_serves_standard_input_to_standard_output_with_protocol_messages_only(tmp_path, capsys, monkeypatch):
    d = make(tmp_path, capsys)
    capsys.readouterr()
    lines = "".join(json.dumps(m) + "\n" for m in ({"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                                                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                     "params": {"name": "inbox_list", "arguments": {}}}))
    monkeypatch.setattr(sys, "stdin", io.StringIO(lines))
    code = cli.main(["mcp", "--data", d])
    out = capsys.readouterr()
    assert code == 0
    messages = [json.loads(l) for l in out.out.splitlines()]
    assert [m["id"] for m in messages] == [1, 2] and all(m["jsonrpc"] == "2.0" for m in messages)
    assert "MCP_SERVER_READY" in out.err and "RUN_STARTED" in out.err
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert cli.main(["mcp", "--data", d]) == 0 and capsys.readouterr().out == ""


def test_the_server_never_reaches_for_the_lake_or_a_model():
    import inspect
    source = inspect.getsource(mcp_server) + inspect.getsource(tools)
    for word in ("LakeClient", "connect_test_lake", "urllib", "ModelSource", "os.environ"):
        assert word not in source
