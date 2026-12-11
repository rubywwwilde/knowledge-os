"""SPEC-074 Amendment 3: an account with no credit stops the command at the first answer saying so (AC-18, injected), the fault
`quota_at:<n>`, `types preview --registry` recording nothing, and `types apply`'s D-3 path (AC-17, AC-18)."""

import json

import pytest

from kos_graph import fault, log
from kos_graph.extraction import model as model_mod
from kos_graph.store import Store

from extraction_support import link, obj
from staged_support import links, roots
from test_extraction_cli import CID, QUOTE, URL, last, process, run, stand  # noqa: F401  (the stand fixture)
from test_extraction_model import source
from test_staged_cli import staged_files
from test_types_backfill import BY, GOOD, _fault, answers_dir, apply, preview, prepared, rows  # noqa: F401

SENTENCE = "The model provider reports that this account has no credit; no further note was read."


def test_the_fault_value_is_valid_and_fires_at_the_nth_request_once():
    assert fault.valid("quota_at:3") and not fault.valid("quota_at:0") and not fault.valid("quota_at:")
    fault.arm("quota_at:2")
    assert [fault.quota_due(), fault.quota_due(), fault.quota_due()] == [False, True, False]
    fault.arm(None)
    assert fault.quota_due() is False


@pytest.mark.parametrize("code", ["insufficient_quota", "billing_hard_limit_reached"])
def test_a_429_with_a_quota_code_is_not_retried_or_waited_for(tmp_path, code):
    src, transport, sleeps = source(tmp_path, model_mod.Response(429, {}, json.dumps({"error": {"code": code}}).encode()))
    with pytest.raises(model_mod.QuotaExhausted) as caught:
        src.get(1, "prompt")
    assert caught.value.reason == "quota_exhausted" and caught.value.code == code and caught.value.attempt == 1
    assert len(transport.calls) == 1 and sleeps == [] and caught.value.record.http_status == 429


@pytest.mark.parametrize("error,shown", [
    ({"type": "insufficient_quota", "code": "credit_balance_exhausted", "message": "x"}, "credit_balance_exhausted"),   # the live answer
    ({"type": "insufficient_quota", "message": "x"}, "insufficient_quota"),                                              # only a type
    ({"type": "insufficient_quota", "code": "other_code"}, "insufficient_quota")])
def test_a_429_whose_type_or_code_says_no_credit_is_quota_exhausted(tmp_path, error, shown):
    src, transport, sleeps = source(tmp_path, model_mod.Response(429, {}, json.dumps({"error": error}).encode()))
    with pytest.raises(model_mod.QuotaExhausted) as caught:
        src.get(1, "prompt")
    assert caught.value.code == shown and len(transport.calls) == 1 and sleeps == []


def test_a_passing_429_is_still_retried(tmp_path):
    from test_extraction_model import ok
    src, transport, sleeps = source(tmp_path, model_mod.Response(429, {}, b'{"error":{"code":"rate_limit_exceeded"}}'), ok("{}"))
    assert src.get(1, "prompt").http_status == 200 and len(transport.calls) == 2 and len(sleeps) == 1


def test_process_stops_at_the_quota_answer_starts_no_further_note_run_and_exits_8(stand, capsys, monkeypatch):
    lake, data, _, tmp = stand
    r, li = staged_files(tmp)
    monkeypatch.setenv("KOS_GRAPH_FAULT", "quota_at:3")
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--content-id", CID, "--content-id", CID,
                             "--again", "--answer-file", f"roots:{r}", "--answer-file", f"links:{li}", "--today", "2027-02-01")
    summary = last(out)
    assert code == 8 and summary["stopped"] == "quota_exhausted" and summary["not_started"] == 1 and summary["outcome"] == "not_done"
    assert (summary["done"], summary["not_done"], summary["notes"]) == (1, 1, 2)
    runs = rows(data, "SELECT result, reason, calls FROM run_runs ORDER BY started_at, rowid")
    assert [(r["result"], r["reason"]) for r in runs] == [("done", None), ("not_done", "quota_exhausted")]
    assert len(rows(data, "SELECT * FROM draft_calls WHERE run=(SELECT run FROM run_runs WHERE reason='quota_exhausted')")) == 1
    assert "FAULT_ARMED" in err and "fault=quota_at:3" in err and "FAULT_FIRED" in err
    line = next(l for l in err.splitlines() if "MODEL_QUOTA_EXHAUSTED" in l)
    assert "[IMP:10]" in line and "not_started=1" in line and "status=429" in line and "code=insufficient_quota" in line
    assert f"message={SENTENCE.replace(' ', '_')}" in line      # SPEC-070's line form joins a value's words with `_` and "reason=quota_exhausted" in line and "error_class=QuotaExhausted" in line
    assert err.count("MODEL_QUOTA_EXHAUSTED") == 1 and "MODEL_CALL_FAILED" not in err and "retry=yes" not in err
    assert all(l.startswith("20") for l in err.splitlines() if l.strip())                  # every stderr line is in SPEC-070's form
    finished = next(l for l in err.splitlines() if "][RUN_FINISHED]" in l)
    assert "outcome=not_done" in finished and "reason=quota_exhausted" in finished


def test_exit_8_takes_precedence_over_7_and_1(stand, capsys, monkeypatch):
    lake, data, _, tmp = stand
    r, li = staged_files(tmp)
    monkeypatch.setenv("KOS_GRAPH_FAULT", "quota_at:1")
    code, out, _ = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{r}",
                           "--answer-file", f"links:{li}")
    assert code == 8 and last(out)["not_started"] == 0 and last(out)["not_done"] == 1


def test_types_apply_keeps_its_release_and_fills_stops_the_backfill_at_the_quota_answer_and_the_preview_lists_what_remains(stand, capsys, monkeypatch):
    lake, data, tmp = prepared(stand, capsys)
    p = preview(lake, data, capsys)
    monkeypatch.setenv("KOS_GRAPH_FAULT", "quota_at:1")
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", answers_dir(tmp, GOOD), expected=8)
    assert out["stopped"] == "quota_exhausted" and out["not_started"] == 0 and out["release"] == 1 and out["backfills"]["not_done"] == 1
    row = rows(data, "SELECT result, reason FROM run_runs WHERE mode='backfill'")[0]
    assert (row["result"], row["reason"]) == ("not_done", "quota_exhausted")
    assert rows(data, "SELECT COUNT(*) AS n FROM reg_releases")[0]["n"] == 1 and "MODEL_QUOTA_EXHAUSTED" in err
    monkeypatch.delenv("KOS_GRAPH_FAULT")
    assert preview(lake, data, capsys)["backfill"]["notes"] == 1


# ---- types preview with a set of its own -----------------------------------------------------------------------------------

EXT = 'format = "kos-graph.registry/1"\nversion = "0.2"\n[[object_type]]\nkey = "badge"\nname = "Badge"\nparent = "thing"\nsince = "0.2"\n'


def test_types_preview_with_a_set_records_nothing_puts_it_in_the_digest_and_an_apply_with_the_same_set_matches(stand, capsys):
    lake, data, _, tmp = stand
    prepared(stand, capsys, accept=False)
    ext = tmp / "ext.toml"
    ext.write_text(EXT)
    s = Store.open(data, write=False)
    before = s.q("SELECT * FROM reg_files")
    s.close()
    plain = preview(lake, data, capsys)
    with_set = preview(lake, data, capsys, "--registry", str(ext))
    assert before == [] and rows(data, "SELECT * FROM reg_files") == []                    # recorded nothing
    assert with_set["version"] == "0.2" and with_set["digest"] != plain["digest"] and len(with_set["registry_files"]) == 1
    assert [c["types"] for c in with_set["backfill"]["contents"]] == [["badge"]]
    none = preview(lake, data, capsys, "--registry-none")
    assert none["digest"] == plain["digest"] and none["registry_files"] == []
    code, out, err = run(["types", "preview", "--data", data, "--registry", str(ext), "--registry-none"], lake, capsys)
    assert code == 2
    d = answers_dir(tmp, json.dumps({"items": []}))
    out, err = apply(lake, data, capsys, with_set["digest"], "--registry", str(ext), "--answer-dir", d)
    assert out["backfills"]["done"] == 1 and [r["file_id"] for r in rows(data, "SELECT file_id FROM reg_files")] == ["F-1"]


def test_a_types_apply_refused_after_its_composition_leaves_the_recorded_file_set_as_it_was(stand, capsys):
    lake, data, _, tmp = stand
    ext = tmp / "ext.toml"
    ext.write_text(EXT)
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", str(ext)], lake, capsys)
    assert code == 0, out
    p = preview(lake, data, capsys, "--registry-none")                 # the set to give is the empty one: older than the Lake has seen
    events = lake.events
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", p["digest"], *BY, "--registry-none"],
                         lake, capsys)
    assert code == 6 and last(out)["reason"] == "registry_older_than_lake" and "REGISTRY_FILES_RECORDED" not in err
    assert lake.events == events
    assert [(r["file_id"], r["replaced_at"]) for r in rows(data, "SELECT file_id, replaced_at FROM reg_files")] == [("F-1", None)]
