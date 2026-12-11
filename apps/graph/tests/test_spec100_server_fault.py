"""SPEC-100 AC-5, the graph's part: a fault of the app's server (the MCP framework's internal-error text on a tool result) is told apart
from the app's refusal. It raises `LakeServerFault`, logs `LAKE_FAILED reason=server_fault` once, stops the command with exit 5,
`not_done` and `RUN_FAILED step=lake reason=server_fault`, and no `LakeRefused` handler takes it; the next run completes the interrupted
batch. The faults go through the real `HttpTransport.call_raw`, with the Lake answered in process. Invented data only."""

import json

import pytest

from kos_graph import cli, log
from kos_graph.errors import LakeError, LakeRefused, LakeServerFault
from kos_graph.lake import SERVER_FAULT_TEXT, HttpTransport

from fakelake import FakeLake
from helpers import batch, person, role_claim
from test_extraction_cli import URL          # the loopback address the module's tests use; nothing listens there


class FaultTransport(HttpTransport):
    """`HttpTransport` with its `_rpc` answered by a fake Lake: the result is shaped as the MCP framework shapes it, so `call_raw` runs
    as it does against the app. `fault` = (tool, n): the n-th call of that tool answers the framework's internal-error text, once."""

    def __init__(self, lake, fault=None):
        self.lake, self.fault, self.seen = lake, fault, {}
        self.url, self.client_name, self.session, self._id = URL, "kos-graph/test", "S", 0

    def initialize(self):
        pass

    def close(self):
        pass

    def _rpc(self, method, params, tool="-"):
        name, args = params["name"], params["arguments"]
        self.seen[name] = self.seen.get(name, 0) + 1
        if self.fault is not None and self.fault == (name, self.seen[name]):
            self.fault = None
            return {"content": [{"type": "text", "text": SERVER_FAULT_TEXT}], "isError": True}
        if name == "read_note":
            return self.lake.call_raw(name, args)
        try:
            out = self.lake.call(name, args)
        except LakeRefused as e:
            return {"content": [{"type": "text", "text": e.message}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(out)}], "structuredContent": out}


def run(args, transport, capsys):
    capsys.readouterr()
    code = cli.main(args, transport=transport)
    out = capsys.readouterr()
    return code, out.out, out.err


def last(out):
    return json.loads(out.strip().splitlines()[-1])


# ---- the transport: the exact text is a fault, any other error text is a refusal, on a read and on a write

def test_the_framework_text_is_a_server_fault_and_logged_once_on_a_read(capsys):
    log.setup("00000000-0000-7000-8000-000000000100", 4, "test")
    t = FaultTransport(FakeLake(), fault=("list_types", 1))
    capsys.readouterr()
    with pytest.raises(LakeServerFault) as e:
        t.call("list_types", {})
    err = capsys.readouterr().err
    assert e.value.reason == "server_fault" and e.value.exit_code == 5 and e.value.logged
    assert isinstance(e.value, LakeError) and not isinstance(e.value, LakeRefused)
    failed = [l for l in err.splitlines() if "LAKE_FAILED" in l]
    assert len(failed) == 1 and "reason=server_fault" in failed[0] and "error_class=LakeServerFault" in failed[0]


@pytest.mark.parametrize("text", ["No object o9", SERVER_FAULT_TEXT.rstrip("."), "Tool execution failed due to an internal server error. x"])
def test_any_other_error_text_is_still_a_refusal(text):
    class Other(FaultTransport):
        def _rpc(self, method, params, tool="-"):
            return {"content": [{"type": "text", "text": text}], "isError": True}
    with pytest.raises(LakeRefused) as e:
        Other(FakeLake()).call("get_object", {"id": "o9"})
    assert e.value.reason == "refused" and e.value.message == text


# ---- `enter`: the command stops at the faulted write, the next batch is not started, and the next run completes the entry

def _claims(tmp_path):
    path = tmp_path / "c.jsonl"
    path.write_text("".join(json.dumps(batch(f"f{i}", f"t{i}", [role_claim("p1", f"role{i}", f"Ann is role{i}.")], [person()],
                                             document_date=f"2026-0{i + 1}-01")) + "\n" for i in range(3)))
    return str(path)


def test_enter_stops_at_a_server_fault_and_the_next_run_completes_it(tmp_path, capsys):
    lake = FakeLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], FaultTransport(lake), capsys)[0] == 0
    common = ["enter", "--url", URL, "--data", data, "--test-lake", "--claims", _claims(tmp_path), "--today", "2026-11-09"]
    faulted = FaultTransport(lake, fault=("add_value", 2))
    code, out, err = run(common, faulted, capsys)
    assert code == 5 and last(out)["outcome"] == "not_done" and last(out)["reason"] == "server_fault"
    failed = [l for l in err.splitlines() if "LAKE_FAILED" in l]
    assert len(failed) == 1 and "reason=server_fault" in failed[0] and "error_class=LakeServerFault" in failed[0]
    assert "reason=refused" not in err
    run_failed = [l for l in err.splitlines() if "RUN_FAILED" in l]
    assert len(run_failed) == 1 and "step=lake" in run_failed[0] and "reason=server_fault" in run_failed[0]
    received = [l for l in err.splitlines() if "BATCH_RECEIVED" in l]
    assert len(received) < 3                                      # the batches after the faulted one are not started
    writes_at_fault = len(lake.writes())
    code, out, err = run(common, FaultTransport(lake), capsys)
    assert code == 0, err[-1500:]
    assert last(out)["outcome"] == "done" and len(lake.writes()) > writes_at_fault
    from types import SimpleNamespace
    from helpers import lake_values
    (ann,) = [oid for oid, o in lake.objs.items() if o.get("name") == "Ann Alpha"]
    assert lake_values(SimpleNamespace(lake=lake), ann, "Role") == ["role2"]           # the latest document's role is current
    from kos_graph.store import Store
    s = Store.open(data, write=False)
    try:
        rows = s.q("SELECT status FROM asrt_assertions WHERE relation_key='role' ORDER BY entry_order")
    finally:
        s.close()
    assert [r["status"] for r in rows] == ["superseded", "superseded", "current"]          # each batch entered once


# ---- `process`: exit 5, `not_done`, `RUN_FAILED step=lake`, and the next run completes the note's batch

def test_process_stops_at_a_server_fault_and_the_next_run_completes_it(tmp_path, capsys, monkeypatch):
    from test_extraction_cli import ANSWER, CID, NoteLake
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake = NoteLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], FaultTransport(lake), capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], FaultTransport(lake), capsys)[0] == 0
    answers = tmp_path / "a.json"
    answers.write_text(ANSWER)
    common = ["process", "--data", data, "--mcp", URL, "--test-lake", "--passes", "single", "--content-id", CID,
              "--answer-file", str(answers)]
    code, out, err = run(common, FaultTransport(lake, fault=("create_object", 2)), capsys)
    assert code == 5, err[-1500:]
    assert last(out)["outcome"] == "not_done" and last(out)["reason"] == "server_fault"
    assert len([l for l in err.splitlines() if "LAKE_FAILED" in l and "reason=server_fault" in l]) == 1
    assert "reason=refused" not in err
    assert any("RUN_FAILED" in l and "step=lake" in l and "reason=server_fault" in l for l in err.splitlines())
    names_at_fault = sorted(o["name"] for o in lake.objs.values())
    code, out, err = run(common, FaultTransport(lake), capsys)
    assert code == 0, err[-1500:]
    names = sorted(o["name"] for o in lake.objs.values())
    assert "Kestrel Shelving Ltd" in names and "Brightwater Ltd" in names and len(names) >= len(names_at_fault)
    assert names.count("Kestrel Shelving Ltd") == 1 and names.count("Brightwater Ltd") == 1     # completed, not doubled


def test_no_refusal_handler_takes_a_server_fault():
    import ast
    import pathlib
    src = pathlib.Path(cli.__file__).parent
    for path in sorted(src.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is not None:
                names = {n.id if isinstance(n, ast.Name) else getattr(n, "attr", "") for n in ast.walk(node.type)}
                assert "LakeServerFault" not in names, path.name
    assert not issubclass(LakeServerFault, LakeRefused)
