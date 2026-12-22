"""SPEC-096 AC-6: the money and the time of the passes, with a fake runner and an injected clock (no container, no model, no key).
A pass's budget, the stop reasons `note_cap`, `command_cap` and `no_time`, a lost broker row, and the broker's own bounds."""

import json

import pytest

from conftest import write_stand_models
from extraction_support import obj
from harness_support import HARNESS_MODELS, good, items
from test_amendment4 import CIDS, ThreeNotes
from test_extraction_cli import QUOTE, URL, last, run

from kos_graph.extraction import commands
from kos_graph.harness import broker, pins, runner
from kos_graph.store import Store

from harness_support import events


@pytest.fixture
def stand(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, data = ThreeNotes(), str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    return lake, data, tmp_path


class Script:
    """The fake runner of one command: each call takes the next step of `steps`; a step is `(answer, charged, seconds, reason, rows_lost)`."""

    def __init__(self, steps):
        self.steps, self.specs, self.now = list(steps), [], 1000.0

    def clock(self):
        return self.now

    def __call__(self, spec):
        self.specs.append(spec)
        step = self.steps.pop(0)
        if isinstance(step, Exception):                  # the runtime failed before this pass could run
            raise step
        answer, charged, seconds, reason, lost = (*step, None, False)[:5] if len(step) < 5 else step
        lost = bool(lost)
        self.now += seconds
        requests = [{"n": 1, "bytes": 100, "temperature": 0, "thinking": "disabled", "status": 200, "provider": "wafer", "tokens_in": 1,
                     "tokens_out": 1, "cost": charged, "charged": charged}] if charged else []
        if answer is None:
            return runner.Result(outcome="failed", reason=reason or "harness_failed", requests=requests, seconds=seconds, rows_lost=lost,
                                 limit=spec.limit)
        return runner.Result(outcome="answered", answer=answer.encode(), requests=requests, seconds=seconds, rows_lost=lost, limit=spec.limit)


def process(lake, data, capsys, monkeypatch, script, *cids, cap="0.5"):
    original = commands._harness_route

    def stood_in(*args):
        harness, refusal = original(*args)
        harness.runtime_check = lambda: None
        harness.attempt_runner = script
        harness.clock = script.clock
        return harness, refusal
    monkeypatch.setattr(commands, "_harness_route", stood_in)
    monkeypatch.delenv("KOS_GRAPH_CHECKING", raising=False)
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    args = [x for cid in cids for x in ("--content-id", cid)]
    return run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", cap, *args,
                "--today", "2027-02-01"], lake, capsys)


def decided(err):
    return events(err, "HARNESS_PASSES_DECIDED")


DRAFT, SAME = good(), items(changed=False)
CHANGED = items(obj("o3", "organization", "Alder Co", QUOTE), changed=True)      # a change set: one item added (A4)


def test_the_first_pass_gets_the_cap_less_a_cent_and_the_second_what_is_left_of_the_note_less_a_cent(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setattr(pins, "PASS_USD", 0.50)          # SPEC-096 (g): the note's arithmetic, with the pass share out of the way (AC-6 (3))
    script = Script([(DRAFT, 0.05, 10)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="0.10")
    assert round(script.specs[0].limit, 8) == 0.09 and script.specs[0].requests == 4000
    assert len(script.specs) == 1 and decided(err)[0]["reason"] == "command_cap"        # 0.10 less 0.05 less 0.01 is under a pass's 0.09
    script = Script([(DRAFT, 0.05, 10), (SAME, 0.01, 10)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[1], cap="0.5")
    assert [round(spec.limit, 8) for spec in script.specs] == [0.49, 0.44]               # the note's 0.50, then 0.50 - 0.05, each less 0.01
    assert [e["budget_usd"] for e in events(err, "HARNESS_PASS_STARTED")] == ["0.49000000", "0.44000000"]
    assert decided(err)[0]["reason"] == "unchanged"


def test_a_command_cap_that_leaves_less_than_a_pass_ends_the_note_command_cap_and_the_next_note_budget(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Script([(DRAFT, 0.09, 10), (DRAFT, 0.09, 10)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], CIDS[1], cap="0.10")
    row = decided(err)[0]
    assert (row["passes"], row["published"], row["reason"]) == ("1", "1", "command_cap")
    assert len(script.specs) == 1 and "harness_budget" in err
    assert last(out)["done"] == 1 and last(out)["not_done"] == 1


def test_the_note_cap_ends_the_passes_with_note_cap(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Script([(DRAFT, 0.43, 10), (CHANGED, 0.0, 10)])         # 0.50 less 0.43 is 0.07, less the margin 0.06: under a pass's minimum 0.09
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert len(script.specs) == 1 and decided(err)[0]["reason"] == "note_cap" and decided(err)[0]["published"] == "1"


def test_a_pass_stopped_by_the_broker_budget_is_a_pass_without_output_and_the_note_goes_on(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Script([(None, 0.09, 10, "harness_budget"), (DRAFT, 0.05, 10), (SAME, 0.01, 10)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="0.5")
    ended = events(err, "HARNESS_PASS_ENDED")
    assert [(e["outcome"], e["reason"]) for e in ended] == [("no_output", "harness_budget"), ("described", "-"), ("unchanged", "-")]
    assert decided(err)[0]["published"] == "2" and last(out)["done"] == 1


def test_a_pass_that_runs_out_of_its_600_seconds_is_a_pass_without_output(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Script([(None, 0.01, 600, "harness_timeout"), (DRAFT, 0.05, 10), (SAME, 0.01, 10)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert script.specs[0].seconds == 600
    assert events(err, "HARNESS_PASS_ENDED")[0]["reason"] == "harness_timeout" and decided(err)[0]["published"] == "2"


def test_no_pass_starts_with_less_than_180_seconds_to_the_horizon(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    # pass 1 and 2 take 600 s each: 1770 - 1200 = 570 left for pass 3, and a third pass runs; a second note run would start with 0
    script = Script([(DRAFT, 0.02, 600), (CHANGED, 0.02, 1000)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert len(script.specs) == 2 and decided(err)[0]["reason"] == "no_time"      # 1770 - 1600 = 170 s left: under the 180
    script = Script([(DRAFT, 0.02, 600), (CHANGED, 0.02, 985), (SAME, 0.01, 10)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[1])
    assert len(script.specs) == 3 and script.specs[2].seconds == 185 and decided(err)[-1]["reason"] == "unchanged"
    started = events(err, "HARNESS_PASS_STARTED")
    assert started[2]["seconds_left"] == "185"


def test_a_pass_whose_broker_rows_were_lost_counts_at_its_whole_budget_and_is_marked_uncertain(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setattr(pins, "PASS_USD", 0.50)          # SPEC-096 (g): a lost pass counted at 0.49 is more than two passes of 0.17 (AC-6 (3b))
    script = Script([(DRAFT, 0.0, 10, None, True), (SAME, 0.0, 10)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    first = events(err, "HARNESS_PASS_ENDED")[0]
    assert first["uncertain"] == "1" and first["cost"] == "0.49000000"
    # 0.50 less 0.49 counted is 0.01: under a pass's minimum, so no second pass
    assert len(script.specs) == 1 and decided(err)[0]["reason"] == "note_cap"


def feed(monkeypatch, control):
    import io
    import sys
    raw = (json.dumps({"key": "k", "seconds": 60, "recipient": broker.OPENROUTER_RECIPIENT,
                            "session": "11111111-2222-3333-4444-555555555555", "repeats": 8, "repeat_cycles": 3, "repeat_periods": 4, **control}) + "\n").encode()
    monkeypatch.setattr(sys, "stdin", type("In", (), {"buffer": io.BytesIO(raw)})())


class Reached(Exception):
    pass


def test_the_brokers_control_takes_a_limit_up_to_a_dollar_and_requests_up_to_4000_and_refuses_the_rest(monkeypatch):
    def refuse_server(*args, **kwargs):
        assert args[2].limit == pytest.approx(0.29) and args[2].max_requests == 4000          # what the control gave goes into the budget
        assert args[2].share == pytest.approx(0.17)                                          # SPEC-096 Amendment (h): and the pass's share
        raise Reached()
    monkeypatch.setattr(broker, "UnixServer", refuse_server)
    feed(monkeypatch, {"limit": 0.29, "share": 0.17, "requests": 4000})
    with pytest.raises(Reached):
        broker._bootstrap(["generation"])
    s = {"share": 0.17}
    for control in ({"limit": 1.01, "requests": 4000, **s}, {"limit": 0.29, "requests": 4001, **s}, {"limit": 0, "requests": 4000, **s},
                    {"limit": 0.29, **s}, {"requests": 4000, **s}, {"limit": 0.29, "requests": 0, **s}, {"limit": "0.29", "requests": 4000, **s},
                    {"limit": 0.29, "requests": 1.5, **s},
                    # AC-28 (vii): no share, a share of 0, a share past the ceiling, a share that is no number
                    {"limit": 0.29, "requests": 4000}, {"limit": 0.29, "requests": 4000, "share": 0}, {"limit": 0.29, "requests": 4000, "share": 1.01},
                    {"limit": 0.29, "requests": 4000, "share": "0.17"}):
        feed(monkeypatch, control)
        with pytest.raises(RuntimeError, match="input"):
            broker._bootstrap(["generation"])
    assert broker.LIMIT_CEILING == 1.00 and broker.REQUESTS_CEILING == 4000


def test_every_pass_ending_in_the_request_limit_ends_the_note_harness_request_limit_none_kept(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Script([(None, 0.05, 10, "harness_request_limit")] * 3)
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert code == 7 and last(out)["not_done"] == 1 and "reason=harness_request_limit" in err
    assert decided(err)[0]["reason"] == "none_kept" and decided(err)[0]["published"] == "0"


def test_a_described_pass_1_and_two_request_limits_publish_pass_1_with_last_pass_empty(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Script([(DRAFT, 0.02, 10), (None, 0.05, 10, "harness_request_limit"), (None, 0.05, 10, "harness_request_limit")])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert code == 0 and last(out)["done"] == 1
    assert decided(err)[0]["published"] == "1" and decided(err)[0]["reason"] == "last_pass_empty"


@pytest.mark.parametrize("reason", ["harness_runtime_unavailable", "harness_sandbox_setup"])
def test_a_docker_failure_in_the_second_pass_keeps_the_first_passs_rows_cost_and_decision_then_stops_the_command(stand, capsys, monkeypatch, reason):
    lake, data, tmp = stand
    script = Script([(DRAFT, 0.05, 10), runner.InfraError(reason)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], CIDS[1], cap="0.5")
    assert code == 7 and len(script.specs) == 2                                  # pass 2 failed to run; the command stops, the second note never starts
    row = decided(err)[0]
    assert (row["passes"], row["published"], row["reason"]) == ("1", "1", reason)
    assert row["cost"] == "0.05000000" and events(err, "HARNESS_PASS_ENDED")[0]["cost"] == "0.05000000"
    store = Store.open(data, write=False)
    attempts = store.q("SELECT attempt, outcome, cost FROM run_harness_attempts")
    assert [(a["attempt"], a["outcome"], round(a["cost"], 8)) for a in attempts] == [(1, "described", 0.05)]
    assert len(store.q("SELECT * FROM draft_calls")) == 1                         # pass 1's call is stored, with the run
    assert f"reason={reason}" in err


def test_a_docker_failure_in_the_first_pass_stores_nothing_and_is_decided_with_no_pass(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Script([runner.InfraError("harness_sandbox_setup")])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="0.5")
    row = decided(err)[0]
    assert code == 7 and (row["passes"], row["published"], row["reason"]) == ("0", "0", "harness_sandbox_setup")
    assert Store.open(data, write=False).q("SELECT * FROM run_harness_attempts") == []
