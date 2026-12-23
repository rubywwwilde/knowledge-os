import json
import re

import pytest

from fakelake import FakeLake

from kos_graph import cli, fault
from kos_graph.store import Store

from helpers import batch, person, role_claim

URL = "http://127.0.0.1:1/mcp"
LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} \[IMP:\d+\]\[[a-z_]+\]\[[A-Z_]+\] run_id=[0-9a-f-]{36}( |$)")


def run(args, lake, capsys, monkeypatch=None, env=None):
    capsys.readouterr()
    code = cli.main(args, transport=lake)
    out = capsys.readouterr()
    return code, out.out, out.err


def write_claims(tmp_path, batches, name="c.jsonl"):
    p = tmp_path / name
    p.write_text("".join(json.dumps(b) + "\n" for b in batches))
    return str(p)


@pytest.fixture
def marked(tmp_path, capsys):
    lake = FakeLake()
    code, out, _ = run(["lake", "mark-test", "--url", URL, "--data", str(tmp_path / "s"), "--new-empty-lake"], lake, capsys)
    assert code == 0 and lake.events == 2
    return lake, str(tmp_path / "s")


def test_mark_without_its_flag_is_misuse_and_writes_nothing(tmp_path, capsys):
    lake = FakeLake()
    code, out, err = run(["lake", "mark-test", "--url", URL, "--data", str(tmp_path / "s")], lake, capsys)
    assert code == 2 and lake.events == 0 and json.loads(out)["outcome"] == "refused"


def test_unknown_option_is_misuse(tmp_path, capsys):
    code, out, err = run(["enter", "--bogus"], FakeLake(), capsys)
    assert code == 2


def test_the_mark_and_the_check(marked, capsys):
    lake, data = marked
    code, out, err = run(["lake", "check", "--url", URL, "--data", data, "--test-lake"], lake, capsys)
    assert code == 0
    code, out, err = run(["lake", "check", "--url", URL, "--data", data], lake, capsys)
    assert code == 4 and "reason=flag_missing" in err
    code, out, err = run(["lake", "mark-test", "--url", URL, "--data", data + "2", "--new-empty-lake"], lake, capsys)
    assert code == 4 and "reason=lake_not_empty" in err and lake.events == 2


def test_the_guard_refuses_with_exit_4_and_no_write(marked, tmp_path, capsys):
    lake, data = marked
    claims = write_claims(tmp_path, [batch(claims=[role_claim("p1", "x", "Ann is x.")], objects=[person()])])
    n = lake.events
    for extra, reason in (([], "flag_missing"), (["--test-lake", "--url", "http://192.0.2.1:1/mcp"], "not_loopback")):
        args = ["enter", "--data", data, "--claims", claims] + (["--url", URL] if "--url" not in extra else []) + extra
        code, out, err = run(args, lake, capsys)
        assert code == 4 and f"reason={reason}" in err and "LAKE_WRITE" not in err
        assert json.loads(out)["outcome"] == "refused" and "RUN_FINISHED" in err and "outcome=refused" in err
    assert lake.events == n


def test_enter_exit_codes_and_the_output_line(marked, tmp_path, capsys):
    lake, data = marked
    good = batch(claims=[role_claim("p1", "CTO", "Ann is CTO.")], objects=[person()])
    code, out, err = run(["enter", "--url", URL, "--data", data, "--test-lake", "--claims", write_claims(tmp_path, [good]),
                          "--today", "2026-11-09"], lake, capsys)
    assert code == 0
    summary = json.loads(out.strip().splitlines()[-1])
    assert summary["outcome"] == "done" and summary["assertions_written"] == 1 and summary["objects_created"] == 1
    assert summary["lake_calls"]["add_value"] > 10 and summary["contradictions"] == []
    assert all(LINE.match(l) for l in err.splitlines()), [l for l in err.splitlines() if not LINE.match(l)][:2]
    rid = summary["run_id"]
    assert all(f"run_id={rid}" in l for l in err.splitlines())
    finished = [l for l in err.splitlines() if "[RUN_FINISHED]" in l][0]
    assert "outcome=done" in finished and "assertions_written=1" in finished and "claims=1" in finished
    bad = batch("g", "y", [role_claim("p1", "CTO", "Ann is CTO."), {"subject": {"ref": "p1"}, "relation": "zzz", "quote": "x"}],
                [person()])
    code, out, err = run(["enter", "--url", URL, "--data", data, "--test-lake", "--claims", write_claims(tmp_path, [bad], "d.jsonl"),
                          "--today", "2026-11-09"], lake, capsys)
    assert code == 1 and json.loads(out.strip().splitlines()[-1])["refused"] == 1


def test_a_faulty_claims_file_exits_6_with_no_event(marked, tmp_path, capsys):
    lake, data = marked
    n = lake.events
    p = tmp_path / "bad.jsonl"
    p.write_text(json.dumps(batch(claims=[], objects=[])) + "\nnot json\n")
    code, out, err = run(["enter", "--url", URL, "--data", data, "--test-lake", "--claims", str(p)], lake, capsys)
    assert code == 6 and "[INPUT_REFUSED]" in err and "reason=not_json" in err and lake.events == n
    undeclared = batch(claims=[], objects=[{"ref": "x", "type": "assertion", "name": "n"}])
    code, out, err = run(["enter", "--url", URL, "--data", data, "--test-lake", "--claims",
                          write_claims(tmp_path, [undeclared], "u.jsonl")], lake, capsys)
    assert code == 6 and lake.events == n


def test_a_faulty_registry_exits_6(marked, tmp_path, capsys):
    lake, data = marked
    reg = tmp_path / "r.toml"
    reg.write_text('format = "kos-graph.registry/1"\nversion = "0.2"\nbogus = 1\n')
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", str(reg)], lake, capsys)
    assert code == 6 and "reason=unknown_field" in err


def test_schema_ensure_twice_writes_nothing_the_second_time(marked, capsys):
    lake, data = marked
    args = ["schema", "ensure", "--url", URL, "--data", data, "--test-lake"]
    assert run(args, lake, capsys)[0] == 0
    n = lake.events
    code, out, err = run(args, lake, capsys)
    assert code == 0 and lake.events == n and "[SCHEMA_ENSURED]" in err and "created=0" in err


def test_a_second_writer_is_refused_with_exit_3(marked, capsys):
    lake, data = marked
    held = Store.open(data)
    try:
        code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake"], lake, capsys)
    finally:
        held.close()
    assert code == 3 and "reason=in_use" in err and "[LAKE_WRITE]" not in err


def test_a_newer_store_exits_5_and_is_left_alone(marked, capsys):
    lake, data = marked
    s = Store.open(data)
    s.set_meta("schema_version", "999")
    s.close()
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake"], lake, capsys)
    assert code == 5 and "reason=too_new" in err


def test_an_unknown_fault_value_is_misuse(marked, monkeypatch, capsys):
    lake, data = marked
    monkeypatch.setenv("KOS_GRAPH_FAULT", "explode")
    code, out, err = run(["store", "info", "--data", data], lake, capsys)
    assert code == 2


def test_a_known_fault_is_armed_and_logged(marked, tmp_path, monkeypatch, capsys):
    lake, data = marked
    monkeypatch.setenv("KOS_GRAPH_FAULT", "exit:after_object:99")
    code, out, err = run(["store", "info", "--data", data], lake, capsys)
    fault.arm(None)
    assert code == 0 and "[FAULT_ARMED]" in err and "reason=test_setting" in err and "error_class=-" in err


def test_the_lake_unreachable_exits_5(marked, tmp_path, capsys):
    from kos_graph.errors import LakeUnreachable

    class Down(FakeLake):
        def call(self, tool, args):
            raise LakeUnreachable(tool=tool)
    lake, data = marked
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake"], Down(), capsys)
    assert code == 5 and "RUN_FAILED" in err and "reason=unreachable" in err


def test_history_and_store_info(marked, tmp_path, capsys):
    lake, data = marked
    good = batch(claims=[role_claim("p1", "CTO", "Ann is CTO.")], objects=[person()])
    run(["enter", "--url", URL, "--data", data, "--test-lake", "--claims", write_claims(tmp_path, [good]), "--today",
         "2026-11-09"], lake, capsys)
    code, out, err = run(["history", "--url", URL, "--data", data, "--ref", "p1", "--as-of", "2026-11-09", "--json"], lake, capsys)
    answer = json.loads(out)
    assert code == 0 and answer["classes"][0]["values"][0]["value"] == "CTO" and "[HISTORY_READ]" in err
    code, out, err = run(["history", "--url", URL, "--data", data, "--ref", "nobody", "--as-of", "2026-11-09", "--json"], lake, capsys)
    assert code == 6 and "reason=object_not_found" in err
    code, out, err = run(["store", "info", "--data", data], lake, capsys)
    info = json.loads(out)
    assert code == 0 and info["schema_version"] == 8 and info["test_lake_marker"] and info["counts"]["asrt_assertions"] == 1


def test_a_relayed_operation_id_is_on_every_event(marked, capsys):
    lake, data = marked
    code, out, err = run(["store", "info", "--data", data, "--operation-id", "op-123"], lake, capsys)
    assert code == 0 and all(" operation_id=op-123" in l for l in err.splitlines() if l)


def test_with_files_marks_a_lake_in_use_and_a_repeat_says_already(tmp_path, capsys):
    lake = FakeLake()
    lake.t_create_object("report")
    lake.t_create_type("books")
    data = str(tmp_path / "s")
    code, out, err = run(["lake", "mark-test", "--url", URL, "--data", data, "--with-files"], lake, capsys)
    assert code == 4 and json.loads(out)["reason"] == "own_types" and "2 types" not in json.loads(out)["message"] and "1 types" in json.loads(out)["message"]
    assert "reason=own_types own_types=1" in err and lake.events == 2 and "message" not in err
    other = FakeLake()
    other.t_create_object("report")
    code, out, err = run(["lake", "mark-test", "--url", URL, "--data", data, "--with-files"], other, capsys)
    line = json.loads(out)
    assert code == 0 and line["mark"] == "new" and line["outcome"] == "done" and "how=new" in err and other.events == 3
    code, out, err = run(["lake", "mark-test", "--url", URL, "--data", data, "--with-files"], other, capsys)
    assert code == 0 and json.loads(out)["mark"] == "already" and "how=already" in err and other.events == 3
    assert run(["lake", "check", "--url", URL, "--data", data, "--test-lake"], other, capsys)[0] == 0


def test_both_options_or_neither_is_misuse_and_creates_nothing(tmp_path, capsys):
    lake = FakeLake()
    data = tmp_path / "never"
    for extra in (["--new-empty-lake", "--with-files"], []):
        code, out, err = run(["lake", "mark-test", "--url", URL, "--data", str(data)] + extra, lake, capsys)
        assert code == 2 and lake.events == 0 and lake.calls == [] and not data.exists() and json.loads(out)["outcome"] == "refused"


def test_a_folder_of_another_workspace_is_refused_before_the_store_and_the_lake(tmp_path, capsys):
    lake = FakeLake()
    data = tmp_path / "d" / "graph"
    code, out, err = run(["lake", "mark-test", "--url", "http://127.0.0.1:1/w/a/mcp", "--data", str(data), "--with-files"], lake, capsys)
    assert code == 4 and json.loads(out)["reason"] == "other_workspace" and "same one" in json.loads(out)["message"]
    assert lake.calls == [] and not data.exists() and "LAKE_CONNECTED" not in err and "reason=other_workspace" in err


def test_the_old_form_refusals_carry_words_and_the_names_of_the_mark(marked, tmp_path, capsys):
    lake, data = marked
    code, out, err = run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)
    line = json.loads(out)
    assert code == 4 and line["reason"] == "store_already_bound" and line["mark_type"] == "kos-graph test lake"
    assert line["mark_object"].startswith("test-lake:") and line["message"] and lake.events == 2
    code, out, err = run(["lake", "mark-test", "--url", URL, "--data", data + "2", "--new-empty-lake"], lake, capsys)
    assert json.loads(out)["reason"] == "lake_not_empty" and "--with-files" in json.loads(out)["message"]
    assert "mark_type" not in json.loads(out)
