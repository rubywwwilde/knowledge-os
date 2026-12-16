"""SPEC-104 C12, AC-42 (3) to (5) and AC-43's log forms (T-151): what the runner and the route make of the broker's rows of a cut reply. The rows are
the ones the broker writes (`test_spec104_c12_broker`), fed to the real `AttemptState`; the route runs with the fake runner of `test_harness_cut`.
No container, no model, no key."""

import base64
import json
import os
import re
import types

import pytest

from harness_support import events, good, items
from test_amendment4 import CIDS
from test_harness_budget import decided, process, stand  # noqa: F401
from test_harness_cut import Steps, ended, part, reviewed

from kos_graph.harness import runner
from kos_graph.harness.route import HarnessRoute
from kos_graph.harness.runner import AttemptState

DIGEST = "d" * 64
CAP = 16384


def b64(text):
    return base64.b64encode(text.encode()).decode()


def request_row(n, retry_of="-", *, temperature=0, top_p="-", upper=0.02, **more):
    return {"event": "request", "request": n, "request_bytes": 1000, "charged_upper_usd": upper, "temperature": temperature, "thinking": "disabled",
            "top_p": top_p, "thinking_budget": "-", "max_output": CAP, "asked": CAP, "repeats": 0, "period": 0, "retry_of": retry_of, **more}


def outcome_row(n, *, tokens=CAP, finish="max_tokens", withheld="-", delivered="ok", held=125.3, cost=0.0102, status=200, **more):
    row = {"event": "outcome", "request": n, "status": status, "provider": "wafer", "input_tokens": 3000, "output_tokens": tokens, "cost_usd": cost,
           "charged_upper_usd": cost, "reserved_usd": 0.02, "finish": finish, "text_blocks": 0, "thinking_blocks": 0, "tool_blocks": 1, "tool": "bash",
           "reasoning_tokens": "-", **more}
    if withheld is not None:
        row.update(withheld=withheld, delivered=delivered, held_seconds=held)
    return row


SECOND_CUT = [request_row(1), outcome_row(1, withheld="retry", delivered="-"),
              request_row(2, 1, temperature=100, top_p=95), outcome_row(2, withheld="stop", delivered="ok", held=120.1),
              {"event": "stop", "reason": "reply_cut", "request": 2, "cuts": 2}]


def stopped(parts=(), *, keep=True, collect="ok", rows_=SECOND_CUT, **more):
    state = AttemptState(DIGEST)
    for row in rows_:
        state.receive_broker(row)
    if parts:
        state.receive_worker({"carrier_parts": [b64(p) for p in parts], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    return state.result(returncode=1, seconds=130.0, exited=False, keep_parts=keep, collect=collect if keep else "-", **more)


def stop_cut(parts=(), **more):
    return lambda spec: stopped(parts, keep=spec.keep_parts, **more)


# ---- AC-42 (3): the attempt ends at the stop row

def test_the_attempt_state_ends_a_draft_the_broker_stopped_for_a_second_cut_as_a_cap_and_collects_its_parts():
    result = stopped([part(1, 40), part(41, 40)])
    assert (result.outcome, result.reason, result.bound_reason, result.stop_kind, result.collect, result.cut) == (
        "answered", None, "harness_reply_cut", "reply_cut", "ok", False)
    assert len(result.parts) == 2 and result.stop == "reply_cut"
    assert (result.replies_cut, result.retried, result.undelivered) == (2, 1, 0)
    assert runner.CAP_REASONS["reply_cut"] == "harness_reply_cut" and "reply_cut" not in runner.MONEY_STOPS


def test_a_review_the_broker_stopped_for_a_second_cut_keeps_nothing_and_is_not_collected():
    result = stopped([part(1, 40)], keep=False)
    assert (result.outcome, result.reason, result.bound_reason, result.collect, result.stop_kind) == ("failed", "harness_reply_cut", None, "-", "reply_cut")


FAKE_AGENT_DOCKER = """\
#!/usr/bin/env python3
import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_DOCKER_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
flag = os.environ["FAKE_STOPPED"]
text = " ".join(args)
if args[:1] == ["run"] and "-broker" in text:                # the broker: its rows, then it stays up
    sys.stdin.readline()
    rows = open(os.environ["FAKE_BROKER_ROWS"]).read().splitlines()
    print(rows[0], flush=True)                                # `ready`
    for _ in range(400):                                      # the rest only once the worker runs, as the broker's rows come in a real pass
        if os.path.exists(flag + ".started"):
            break
        time.sleep(0.05)
    for line in rows[1:]:
        print(line, flush=True)
    time.sleep(40)
elif args[:1] == ["run"] and "-setup" in text:
    sys.stdin.read()
elif args[:1] == ["run"]:                                    # the worker: runs until the agent is stopped, then exports its parts
    open(flag + ".started", "w").close()
    sys.stdin.read()
    for _ in range(400):
        if os.path.exists(flag):
            print(open(os.environ["FAKE_WORKER_ROW"]).read().strip(), flush=True)
            break
        time.sleep(0.05)
elif args[:1] == ["exec"]:
    open(flag, "w").close()
"""


@pytest.fixture
def fake_agent(tmp_path, monkeypatch):
    """A `docker` that is a script: the broker container writes the rows the test gives it; the worker waits for the host to stop the agent (the
    `exec`) and then writes its parts. Real `run_attempt` over it: no container, no model."""
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "docker"
    script.write_text(FAKE_AGENT_DOCKER)
    script.chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))
    monkeypatch.setenv("FAKE_STOPPED", str(tmp_path / "stopped"))

    def run(rows, *, cancel_on=None, keep=True):
        files = {"REQUEST.md": b"x\n"}
        (tmp_path / "broker-rows").write_text("".join(json.dumps(r) + "\n" for r in [{"event": "ready"}, *rows]))
        (tmp_path / "worker-row").write_text(json.dumps({"carrier_parts": [b64(part(1, 40))], "bundle_sha256": runner.bundle_digest(files), "bundle_bytes": 1}))
        monkeypatch.setenv("FAKE_BROKER_ROWS", str(tmp_path / "broker-rows"))
        monkeypatch.setenv("FAKE_WORKER_ROW", str(tmp_path / "worker-row"))
        seen = []
        spec = runner.Spec(files=files, prompt="p\n", key="stub-key", seconds=60, keep_parts=keep, collect_seconds=10,
                           on_broker_row=seen.append, cancelled=lambda: cancel_on is not None and any(cancel_on(r) for r in seen))
        result = runner.run_attempt(spec)
        return result, [line.split() for line in log.read_text().splitlines()]
    return run


def test_the_real_run_attempt_collects_a_stopped_draft_for_a_reply_cut_as_for_a_repeat_or_a_money_stop(fake_agent):
    assert "reply_cut" in runner.COLLECT_STOPS and {"repeat", "share", "budget"} <= set(runner.COLLECT_STOPS)
    result, calls = fake_agent(SECOND_CUT)
    assert (result.outcome, result.reason, result.bound_reason, result.stop_kind, result.collect) == ("answered", None, "harness_reply_cut", "reply_cut", "ok")
    assert len(result.parts) == 1 and (result.replies_cut, result.retried) == (2, 1)
    assert any(c[:1] == ["exec"] for c in calls)      # the agent was stopped, not the container: `exec`
    assert not any(c[:1] == ["kill"] for c in calls)


def test_the_real_run_attempt_for_a_review_keeps_nothing_and_does_not_collect_at_a_reply_cut(fake_agent):
    result, calls = fake_agent(SECOND_CUT, keep=False)
    assert (result.outcome, result.reason, result.collect) == ("failed", "harness_reply_cut", "-") and not result.parts
    assert not any(c[:1] == ["exec"] for c in calls)


def test_a_cancel_while_the_retry_is_held_ends_the_real_run_attempt_cancelled_the_settled_cut_at_its_cost_and_the_unsettled_retry_at_its_reservation(fake_agent):
    held = [request_row(1, upper=0.02), outcome_row(1, withheld="retry", delivered="-", cost=0.0102, charged_upper_usd=0.0102),
            request_row(2, 1, temperature=100, top_p=95, upper=0.0205)]               # the retry is in flight: no outcome row
    result, calls = fake_agent(held, cancel_on=lambda row: row.get("event") == "request" and row.get("request") == 2)
    assert (result.reason, result.outcome) == ("harness_cancelled", "failed") and not result.parts and not any(c[:1] == ["exec"] for c in calls)
    assert result.charged == pytest.approx(0.0102 + 0.0205) and (result.replies_cut, result.retried) == (1, 1)      # the fields are C12's


def test_a_cancel_while_the_retry_waits_ends_the_real_run_attempt_cancelled_the_settled_cut_at_its_cost(fake_agent):
    waiting = [request_row(1, upper=0.02), outcome_row(1, withheld="retry", delivered="-", cost=0.0102, charged_upper_usd=0.0102)]     # no retry request yet
    result, calls = fake_agent(waiting, cancel_on=lambda row: row.get("event") == "outcome")
    assert (result.reason, result.outcome) == ("harness_cancelled", "failed") and not result.parts
    assert result.charged == pytest.approx(0.0102) and (result.replies_cut, result.retried) == (1, 0)


def test_a_cancel_during_the_collect_after_a_reply_cut_ends_the_real_run_attempt_cancelled_and_keeps_nothing(fake_agent):
    result, calls = fake_agent(SECOND_CUT, cancel_on=lambda row: row.get("event") == "stop")
    assert (result.reason, result.outcome) == ("harness_cancelled", "failed") and not result.parts
    assert (result.stop_kind, result.replies_cut, result.retried) == ("reply_cut", 2, 1)      # the stop it cut short stays in `stop_kind` (C8)


def test_a_cancel_while_a_reply_is_held_ends_harness_cancelled_the_settled_cut_at_its_cost_and_the_unsettled_request_at_its_reservation():
    held = [request_row(1, upper=0.02), outcome_row(1, withheld="retry", delivered="-", cost=0.0102, charged_upper_usd=0.0102),
            request_row(2, 1, temperature=100, top_p=95, upper=0.0205)]               # the retry is in flight: no outcome row
    result = stopped(rows_=held, keep=True, collect="cancelled", cancelled=True)
    assert result.reason == "harness_cancelled" and result.outcome == "failed"
    assert result.charged == pytest.approx(0.0102 + 0.0205) and result.replies_cut == 1 and result.retried == 1


# ---- the rows' new fields are checked, logged and counted

def log_of(capsys, state_rows, *, number=1):
    """`{(event, request): fields}` of the lines the route writes for broker rows through the real `AttemptState`'s emitter; a line with no
    request is `(event, None)`."""
    route = types.SimpleNamespace(_emit=None)
    state = AttemptState(DIGEST, emit=lambda kind, **f: HarnessRoute._emit(route, "run1", "stage", number, kind, **f))
    capsys.readouterr()
    for row in state_rows:
        state.receive_broker(row)
    out = {}
    for line in capsys.readouterr().err.splitlines():
        found = re.search(r"\[(HARNESS_[A-Z_]+)\] (.*)$", line)
        if found:
            fields = dict(part.split("=", 1) for part in found[2].split(" ") if "=" in part)
            out[(found[1], fields.get("request"))] = fields
    return out


def test_the_model_request_and_outcome_lines_carry_retry_of_withheld_delivered_and_held_seconds(capsys):
    lines = log_of(capsys, SECOND_CUT)
    assert lines[("HARNESS_MODEL_REQUEST", "1")]["retry_of"] == "-" and lines[("HARNESS_MODEL_REQUEST", "2")]["retry_of"] == "1"
    assert (lines[("HARNESS_MODEL_REQUEST", "2")]["temperature"], lines[("HARNESS_MODEL_REQUEST", "2")]["top_p"]) == ("100", "95")
    first, second = lines[("HARNESS_MODEL_OUTCOME", "1")], lines[("HARNESS_MODEL_OUTCOME", "2")]
    assert (first["withheld"], first["delivered"], first["held_seconds"], first["finish"]) == ("retry", "-", "125.3", "max_tokens")
    assert (second["withheld"], second["delivered"], second["held_seconds"]) == ("stop", "ok", "120.1")
    assert lines[("HARNESS_CAP_REACHED", None)]["reason"] == "reply_cut"


def test_a_row_of_the_older_broker_or_the_stub_reads_dash_and_a_form_that_fails_its_check_reads_dash(capsys):
    old = [request_row(1), outcome_row(1, withheld=None, finish="tool_use")]
    old[0].pop("retry_of")
    lines = log_of(capsys, old)
    outcome, request = lines[("HARNESS_MODEL_OUTCOME", "1")], lines[("HARNESS_MODEL_REQUEST", "1")]
    assert request["retry_of"] == "-" and (outcome["withheld"], outcome["delivered"], outcome["held_seconds"]) == ("-", "-", "-")
    bad = [request_row(1, "x y"), outcome_row(1, withheld="maybe", delivered="yes", held="long")]
    lines = log_of(capsys, bad)
    outcome = lines[("HARNESS_MODEL_OUTCOME", "1")]
    assert (outcome["withheld"], outcome["delivered"], outcome["held_seconds"]) == ("-", "-", "-")
    assert lines[("HARNESS_MODEL_REQUEST", "1")]["retry_of"] == "-"


def test_undelivered_counts_the_outcome_rows_whose_worker_was_gone():
    result = stopped(rows_=[request_row(1), outcome_row(1, finish="tool_use", delivered="closed"), request_row(2), outcome_row(2, finish="tool_use")],
                     keep=False)
    assert (result.undelivered, result.replies_cut, result.retried) == (1, 0, 0)


# ---- C12.6: the judgment of a cut answer is the reply's own stop reason, not a token count

WORKER_FAILED_WITH_EXPORT = [request_row(1, upper=0.04), request_row(2, upper=0.04)]


def failed_after(outcomes, parts=(1,)):
    state = AttemptState(DIGEST)
    for row in [request_row(n) for n in range(1, len(outcomes) + 1)] + outcomes:
        state.receive_broker(row)
    state.receive_worker({"carrier_parts": [b64(part(1, 40))], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    return state.result(returncode=1, seconds=5.0)


def test_a_reply_of_20000_tokens_that_ended_tool_use_at_a_cap_of_32768_is_not_a_cut_and_the_failure_stands():
    result = failed_after([outcome_row(1, tokens=20_000, finish="tool_use", withheld="-")])
    assert (result.outcome, result.reason, result.cut) == ("failed", "harness_worker_exit", False)


def test_a_relayed_reply_that_ended_max_tokens_at_a_cap_of_8192_is_a_cut_and_the_export_is_kept():
    result = failed_after([outcome_row(1, tokens=8192, finish="max_tokens", withheld=None)])
    assert (result.outcome, result.reason, result.cut) == ("answered", None, True)


def test_a_withheld_value_the_row_gets_wrong_never_reads_as_a_relayed_reply():
    result = failed_after([outcome_row(1, tokens=8192, finish="max_tokens", withheld="bogus")])
    assert (result.outcome, result.reason, result.cut) == ("failed", "harness_worker_exit", False)


def test_a_withheld_cut_followed_by_a_failed_worker_is_judged_by_its_own_failure_not_as_a_cut_answer():
    result = failed_after([outcome_row(1, finish="max_tokens", withheld="retry", delivered="-"), outcome_row(2, tokens=300, finish="tool_use")])
    assert (result.outcome, result.reason, result.cut) == ("failed", "harness_worker_exit", False)


# ---- AC-42 (4): the route

def pass_ends(err):
    return [(e["pass"], e["outcome"], e["reason"], e["bound"], e["replies_cut"], e["retried"], e["undelivered"]) for e in events(err, "HARNESS_PASS_ENDED")]


def note_finished(err):
    return [(e["result"], e["reason"]) for e in events(err, "NOTE_RUN_FINISHED")]


def test_a_note_whose_every_pass_is_stopped_for_a_second_cut_ends_not_done_harness_reply_cut(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(*[stop_cut([], collect="empty")] * 3)
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert pass_ends(err) == [(str(n), "no_output", "harness_reply_cut", "reply_cut", "2", "1", "0") for n in (1, 2, 3)]
    assert decided(err)[0]["reason"] == "none_kept" and note_finished(err) == [("not_done", "harness_reply_cut")] and code == 7
    assert "harness_worker_exit" not in err and "reason=harness_failed" not in err


def test_a_note_whose_first_pass_is_stopped_for_a_second_cut_and_whose_second_describes_ends_done(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_cut([], collect="empty"), reviewed(good()), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert [e[:3] for e in pass_ends(err)][:2] == [("1", "no_output", "harness_reply_cut"), ("2", "described", "-")]
    assert note_finished(err) == [("done", "-")] and "harness_worker_exit" not in err and not script.specs[1].files.get("PREVIOUS.json")


def test_a_stopped_draft_that_had_written_parts_before_its_second_cut_keeps_them_and_a_review_keeps_nothing(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_cut([part(1, 40), part(41, 40)]), stop_cut([part(1, 5, changed=True)]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    first, second = events(err, "HARNESS_PASS_ENDED")[:2]
    assert (first["outcome"], first["reason"], first["bound"], first["kept_parts"], first["collect"]) == ("described", "-", "reply_cut", "2", "ok")
    assert (second["outcome"], second["reason"], second["collect"]) == ("no_output", "harness_reply_cut", "-")
    assert decided(err)[0]["published"] == "1" and any(e["reason"] == "answer_cut" for e in events(err, "HARNESS_ITEM_REMARK"))


def test_notes_with_mixed_reasons_stay_harness_failed_and_each_pass_line_names_its_own(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_cut([], collect="empty"), lambda spec: runner.Result(outcome="failed", reason="harness_worker_exit"),
                   stop_cut([], collect="empty"))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert [e[2] for e in pass_ends(err)] == ["harness_reply_cut", "harness_worker_exit", "harness_reply_cut"] and note_finished(err) == [("not_done", "harness_failed")]
