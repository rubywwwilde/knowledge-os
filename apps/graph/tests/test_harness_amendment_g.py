"""SPEC-096 Amendment (g), AC-25 and AC-26: a pass ended by time or money keeps a draft's written parts, and a pass spends at most `PASS_USD`.

`AttemptState` and route tests with a fake runner (no container, no model, no key); the broker in-process with a fake upstream; and, where the
pinned image is present, the real runner with a fake looping agent in place of `dsh` (the real broker refuses its one request for good before
sending it anywhere, or the pass's deadline passes)."""

import dataclasses
import hashlib
import json
import re
import subprocess
import time
import types
import uuid

import pytest

from conftest import write_stand_models
from extraction_support import link, obj
from harness_support import HARNESS_MODELS, events, good, items
from harness_support import process as checking_process
from test_amendment4 import CIDS
from test_extraction_cli import QUOTE, URL, run
from test_harness_broker import Stand, message
from test_harness_budget import Script, decided, process, stand  # noqa: F401
from test_harness_cut import DIGEST, Steps, b64, broker_rows, ended, part, reviewed
from test_harness_runtime import docker_ready

from kos_graph.extraction import extractor_version
from kos_graph.harness import broker, inputs, passes, pins, runner
from kos_graph.harness.runner import AttemptState


def stopped(parts, *, kind="money", keep=True, collect="ok", requests=(3000, 3000), in_flight=None, single=None, cap_reason="share"):
    """What `run_attempt` gives for a pass that time (`time`) or money (`money`, m1) stopped, or that ended by itself after refusals for now
    (`waits`, m2), with `parts` exported (texts) or none. `in_flight`: the reservation of a request with no outcome. Since Amendment (h) a money
    stop is the pass's share (`share`) unless `cap_reason` names the caps (`budget`)."""
    state = AttemptState(DIGEST)
    for row in broker_rows(*requests):
        state.receive_broker(row)
    if in_flight is not None:
        state.receive_broker({"event": "request", "request": len(requests) + 1, "request_bytes": 1000, "charged_upper_usd": in_flight,
                              "temperature": 0, "thinking": "disabled"})
    if kind == "money":
        state.receive_broker({"event": "stop", "reason": cap_reason})
    elif kind == "waits":
        state.receive_broker({"event": "denied", "reason": "budget", "status": 429, "permanent": False})
    if single is not None:
        state.receive_worker({"carrier_answer": b64(single), "bundle_sha256": DIGEST, "bundle_bytes": 1})
    elif parts:
        state.receive_worker({"carrier_parts": [b64(p) for p in parts], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    host = kind in ("time", "money")
    return state.result(returncode=1, timed_out=kind == "time", seconds=5.0, exited=not host, keep_parts=keep,
                        collect=collect if host and keep else "-")


def stop(parts, kind="money", **more):
    """A fake runner's step: the stopped pass as the route's spec asks (a draft keeps its parts, a review does not)."""
    return lambda spec: stopped(parts, kind=kind, keep=spec.keep_parts, **more)


def first_end(err):
    return events(err, "HARNESS_PASS_ENDED")[0]


TWO = [part(1, 40), part(41, 12)]


# ---- AttemptState: what a stopped pass comes to

@pytest.mark.parametrize("kind, reason", [("money", "harness_budget"), ("time", "harness_timeout"), ("waits", "harness_budget")])
def test_a_stopped_draft_with_parts_goes_on_to_the_check_and_keeps_the_stop_s_reason_aside(kind, reason):
    result = stopped(TWO, kind=kind)
    assert (result.outcome, result.reason, result.bound_reason, result.cut) == ("answered", None, reason, False)
    assert len(result.parts) == 2 and result.stop_kind == {"waits": "budget_waits"}.get(kind, kind)
    assert result.exit_status is None if kind != "waits" else result.exit_status == 1      # m2: the worker ended by itself


@pytest.mark.parametrize("kind", ["money", "time"])
def test_a_stopped_review_is_not_collected_and_ends_with_its_stop_s_reason(kind):
    result = stopped(TWO, kind=kind, keep=False)
    assert (result.outcome, result.reason, result.collect, result.bound_reason) == ("failed", f"harness_{'budget' if kind == 'money' else 'timeout'}", "-", None)


def test_a_stopped_draft_whose_export_names_another_bundle_is_an_attestation_fault():
    state = AttemptState(DIGEST)
    state.receive_broker({"event": "stop", "reason": "budget"})
    state.receive_worker({"carrier_parts": [b64(part(1, 2))], "bundle_sha256": "e" * 64, "bundle_bytes": 1})
    result = state.result(returncode=1, exited=False, keep_parts=True, collect="ok")
    assert (result.outcome, result.reason) == ("failed", "harness_attestation")


def test_other_caps_are_not_collected():
    state = AttemptState(DIGEST)
    state.receive_broker({"event": "stop", "reason": "requests"})
    state.receive_worker({"carrier_parts": [b64(part(1, 2))], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    result = state.result(returncode=1, exited=False, keep_parts=True)
    assert (result.outcome, result.reason, result.stop_kind) == ("failed", "harness_attempt_requests", None)


def test_26_iii_a_request_in_flight_at_a_time_stop_is_booked_at_its_reservation_and_ceiling_usd_equals_it():
    result = stopped([], kind="time", in_flight=0.02016)
    assert result.requests[-1]["cost"] is None and result.requests[-1]["charged"] == 0.02016
    assert result.ceiling_usd == 0.02016 and result.charged == pytest.approx(0.005 * 2 + 0.02016)


# ---- the route: AC-25

def test_25_i_a_draft_stopped_by_money_keeps_its_52_items_with_answer_cut_and_the_review_is_told(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop(TWO), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert script.specs[0].keep_parts and not script.specs[1].keep_parts                   # only a draft is collected
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["cut"], end["bound"], end["kept_parts"], end["collect"]) == (
        "described", "-", "0", "pass_usd", "2", "ok")
    assert end["exit_status"] == "-" and end["parts"] == "2" and end["parts_dropped"] == "0"
    checked = events(err, "HARNESS_PASS_CHECKED")[0]
    assert (checked["proposed"], checked["kept"]) == ("52", "52")
    assert any(e["reason"] == "answer_cut" and e["item"] == "answer" for e in events(err, "HARNESS_ITEM_REMARK"))
    assert any(r["reason"] == "answer_cut" for r in json.loads(script.specs[1].files[inputs.REMARKS_FILE]))
    assert len(json.loads(script.specs[1].files[inputs.PREVIOUS_FILE])["items"]) == 52
    assert decided(err)[0]["published"] == "1"


def test_25_ii_a_draft_stopped_by_time_ends_described_with_bound_time(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop(TWO, "time"), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["bound"], end["kept_parts"], end["collect"], end["exit_status"]) == (
        "described", "-", "time", "2", "ok", "-")
    assert any(r["reason"] == "answer_cut" for r in json.loads(script.specs[1].files[inputs.REMARKS_FILE]))


def test_25_iii_a_part_cut_in_the_middle_is_dropped_and_the_two_written_parts_are_kept(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    cut = part(53, 10)[:40]
    script = Steps(stop([*TWO, cut]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["parts"], end["parts_dropped"], end["kept_parts"], end["bound"]) == ("described", "3", "1", "2", "pass_usd")
    assert [e["reason"] for e in events(err, "HARNESS_ITEM_REMARK")].count("part_invalid") == 1


@pytest.mark.parametrize("kind, reason", [("money", "harness_budget"), ("time", "harness_timeout")])
def test_25_iv_a_stopped_draft_with_no_answer_file_is_no_output_with_its_stop_s_reason(stand, capsys, monkeypatch, kind, reason):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop([], kind, collect="empty"), reviewed(good()), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["collect"], end["kept_parts"], end["exit_status"]) == ("no_output", reason, "empty", "0", "-")
    assert end["bound"] == ("pass_usd" if kind == "money" else "time")


def test_25_iv_b_a_stopped_draft_whose_parts_are_all_unreadable_keeps_nothing_and_ends_with_its_stop_s_reason(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop(["not json", "[1]"]), reviewed(good()), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["kept_parts"], end["parts_dropped"]) == ("no_output", "harness_budget", "0", "2")


def test_25_iv_c_a_stopped_draft_whose_check_keeps_no_item_ends_with_its_stop_s_reason_not_nothing_kept(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    unfounded = items(obj("o1", "organization", "Company One", "a quote that is nowhere in the note"))
    script = Steps(stop([unfounded], "time"), reviewed(good()), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["bound"]) == ("no_output", "harness_timeout", "time")
    assert ended(err)[1][1] == "described"                       # pass 2 drafts again: no draft was kept


@pytest.mark.parametrize("kind, reason", [("money", "harness_budget"), ("time", "harness_timeout")])
def test_25_v_a_review_stopped_by_time_or_money_is_not_collected_and_the_draft_stays_published(stand, capsys, monkeypatch, kind, reason):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(good()), stop([part(1, 40, changed=True), part(41, 12)], kind), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    second = events(err, "HARNESS_PASS_ENDED")[1]
    assert (second["outcome"], second["reason"], second["collect"], second["kept_parts"]) == ("no_output", reason, "-", "0")
    assert second["exit_status"] == "-" and not script.specs[1].keep_parts
    assert ended(err)[2] == ("3", "unchanged", "-") and len(script.specs) == 3
    assert decided(err)[0]["published"] == "1"


def test_25_vi_an_exec_that_fails_ends_the_pass_as_today_with_collect_failed(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop([], collect="failed"), reviewed(good()), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["collect"], end["kept_parts"], end["exit_status"]) == (
        "no_output", "harness_budget", "failed", "0", "-")


def test_25_vii_a_worker_that_fails_by_itself_after_refusals_for_now_keeps_its_two_parts(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop(TWO, "waits"), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["bound"], end["kept_parts"], end["collect"], end["budget_waits"]) == (
        "described", "-", "budget_waits", "2", "-", "1")
    assert end["exit_status"] == "1"                             # nothing was stopped: the worker's own status is logged


def test_25_a_draft_stopped_after_an_empty_first_pass_is_kept_as_pass_2_s_draft(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop([], "time", collect="empty"), stop(TWO), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert [s.keep_parts for s in script.specs] == [True, True, False]
    assert ended(err) == [("1", "no_output", "harness_timeout"), ("2", "described", "-"), ("3", "unchanged", "-")]


def test_25_a_clean_pass_logs_no_bound(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(good()), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    for end in events(err, "HARNESS_PASS_ENDED"):
        assert (end["bound"], end["kept_parts"], end["collect"], end["ceiling_usd"]) == ("-", "0", "-", "0.00000000")


def test_25_viii_a_backfill_draft_stopped_by_money_keeps_its_parts(tmp_path, capsys, monkeypatch):
    from test_harness_backfill import CLIENT
    from test_types_backfill import BY, prepared, preview
    from kos_graph.inbox import types_commands

    lake, data, tmp = prepared(_note_stand(tmp_path, capsys, monkeypatch), capsys)
    p = preview(lake, data, capsys)
    monkeypatch.delenv("KOS_GRAPH_CHECKING", raising=False)
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    first = items(obj("o1", "supplier", "Kestrel Supply Desk", QUOTE), link("l1", "supplies", "o1", "K-0002", CLIENT))
    second = items(obj("o2", "supplier", "Kestrel Supply Desk Two", QUOTE))
    script = Steps(stop([first, second]), reviewed(items(changed=False)))
    original = types_commands._harness_route

    def stood_in(*args):
        harness, refusal = original(*args)
        harness.runtime_check = lambda: None
        harness.attempt_runner = script
        harness.clock = script.clock
        return harness, refusal
    monkeypatch.setattr(types_commands, "_harness_route", stood_in)
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", p["digest"], *BY, "--today", "2027-02-01",
                          "--route", "harness", "--spend-cap", "1.0"], lake, capsys)
    end = first_end(err)
    assert script.specs[0].keep_parts and end["stage"] == "backfill"
    assert (end["outcome"], end["reason"], end["bound"], end["kept_parts"], end["collect"], end["exit_status"]) == (
        "described", "-", "pass_usd", "2", "ok", "-")
    assert any(r["reason"] == "answer_cut" for r in json.loads(script.specs[1].files[inputs.REMARKS_FILE]))


def _note_stand(tmp_path, capsys, monkeypatch):
    """`harness_support.stand` (one invented note, a checking run), built here: its fixture's name is taken by `test_harness_budget.stand`."""
    from test_extraction_cli import NoteLake
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, data = NoteLake(), str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    return lake, data, None, tmp_path


def test_25_the_prompts_the_passes_digest_the_overlay_and_the_exporter_are_f_s():
    assert hashlib.sha256(runner.OVERLAY.encode()).hexdigest() == "406e9f48663f07a88a5b68a629e9fb923f8f87c1eb0edcab6962a0170d3e59ce"
    assert passes.passes_digest() == "900d919eac8e4d2a34e869c33862a1a1b384794198d9d0dcad1a8281e928203c"


# ---- the stop and the collection, without Docker

class Pipe:
    def __init__(self, rows, ends_after):
        self.pending, self.ends_after, self.calls = list(rows), ends_after, 0
        self.done = self.eof = False

    def rows(self, wait=0):
        self.calls += 1
        if self.ends_after is not None and self.calls >= self.ends_after:
            self.done = self.eof = True
            out, self.pending = self.pending, []
            return out
        return []


def test_25_ii_b_the_broker_ending_during_the_collection_is_no_fault_of_it(monkeypatch):
    commands = []
    monkeypatch.setattr(runner, "_exec", lambda docker, worker, script: commands.append(script) or True)
    worker = Pipe([{"carrier_parts": [b64(p) for p in TWO], "bundle_sha256": DIGEST, "bundle_bytes": 1}], ends_after=4)
    ended_broker = types.SimpleNamespace(done=True, eof=True, rows=lambda wait=0: [])
    state = AttemptState(DIGEST)
    spec = runner.Spec(files={}, prompt="", key="k", keep_parts=True)
    assert runner._stop_and_collect("docker", "w", worker, ended_broker, state, spec) == "ok"
    assert commands[0] == runner.STOP_AGENT == "kill -s KILL -- -1" and len(state.answers) == 1
    result = state.result(returncode=1, timed_out=True, exited=False, keep_parts=True, collect="ok")
    assert (result.outcome, result.bound_reason) == ("answered", "harness_timeout")


def test_25_vi_an_exec_that_fails_is_collect_failed_and_a_worker_that_does_not_end_in_time_too(monkeypatch):
    monkeypatch.setattr(runner, "_exec", lambda docker, worker, script: False)
    broker_pipe = types.SimpleNamespace(done=False, eof=False, rows=lambda wait=0: [])
    spec = runner.Spec(files={}, prompt="", key="k", keep_parts=True, collect_seconds=.3)
    assert runner._stop_and_collect("docker", "w", Pipe([], None), broker_pipe, AttemptState(DIGEST), spec) == "failed"
    monkeypatch.setattr(runner, "_exec", lambda docker, worker, script: True)
    started = time.monotonic()
    assert runner._stop_and_collect("docker", "w", Pipe([], None), broker_pipe, AttemptState(DIGEST), spec) == "failed"
    assert time.monotonic() - started < 2


def test_25_iv_a_worker_that_ends_with_no_export_is_collect_empty(monkeypatch):
    monkeypatch.setattr(runner, "_exec", lambda docker, worker, script: True)
    broker_pipe = types.SimpleNamespace(done=False, eof=False, rows=lambda wait=0: [])
    spec = runner.Spec(files={}, prompt="", key="k", keep_parts=True)
    assert runner._stop_and_collect("docker", "w", Pipe([{"carrier_exit": 137}], 2), broker_pipe, AttemptState(DIGEST), spec) == "empty"


def test_the_second_sweep_spares_the_exporter_and_the_exit_row():
    sweep = runner.STOP_SWEEP
    assert "/.rt/export.py" in sweep and "/.rt/exit.py" in sweep and 'test "$p" = 1' in sweep
    assert runner.STOP_GAP == pytest.approx(.2) and pins.COLLECT_SECONDS == 10 and pins.COLLECT_SECONDS < pins.HORIZON_MARGIN


# ---- AC-26: the money

# AC-26 (i) as Amendment (h) restates it: the broker's `limit` is the caps' `L` again, and the share 0.17 is apart from it.
@pytest.mark.parametrize("cap, budget, term", [("1.00", 0.49, "note_cap"), ("0.12", 0.11, "command_cap"), ("0.10", 0.09, "command_cap")])
def test_26_i_the_budget_of_pass_1(stand, capsys, monkeypatch, cap, budget, term):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop([], collect="empty", cap_reason="budget"))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap=cap)
    assert round(script.specs[0].limit, 8) == budget and script.specs[0].share == 0.17
    start = events(err, "HARNESS_PASS_STARTED")[0]
    assert (start["budget_usd"], start["share_usd"]) == (f"{budget:.8f}", "0.17000000") and first_end(err)["bound"] == term


def test_26_i_no_pass_starts_with_a_command_left_of_0_0999(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Script([])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="0.0999")
    assert script.specs == [] and not events(err, "HARNESS_PASS_STARTED") and "reason=harness_budget" in err      # before pass 1
    assert json.loads(out.strip().splitlines()[-1])["not_done"] == 1


def test_26_i_pass_3_after_0_34_spent_gets_0_15_bound_by_the_note(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    from test_harness_budget import CHANGED, DRAFT, SAME
    script = Script([(DRAFT, 0.17, 10), (CHANGED, 0.17, 10), (SAME, 0.01, 10)])
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert [round(s.limit, 8) for s in script.specs] == [0.49, 0.32, 0.15] and {s.share for s in script.specs} == {0.17}


def test_26_i_a_money_stop_is_named_by_the_brokers_stop_reason(stand, capsys, monkeypatch):  # noqa: F811
    """Amendment (h), h3: `share` is `pass_usd`; `budget` is `command_cap` when command left <= note left at the pass's start, else `note_cap`."""
    lake, data, tmp = stand
    for cid, cap, reason, bound in ((CIDS[0], "0.25", "share", "pass_usd"), (CIDS[1], "0.15", "budget", "command_cap"),
                                    (CIDS[2], "1.0", "budget", "note_cap")):
        script = Steps(reviewed(good()), reviewed(part(1, 3, changed=True)), stop([], cap_reason=reason))
        code, out, err = process(lake, data, capsys, monkeypatch, script, cid, cap=cap)
        third = events(err, "HARNESS_PASS_ENDED")[2]
        assert (third["outcome"], third["reason"], third["bound"]) == ("no_output", "harness_budget", bound), (cap, reason)


def test_26_ii_the_real_broker_at_0_17_refuses_for_good_a_request_that_does_not_fit_after_0_10_settled(monkeypatch):
    s = Stand(monkeypatch, cost=0.05)
    try:
        s.start(broker.Budget(pins.PASS_USD, pins.PASS_REQUESTS))
        assert [s.post(message())[0] for _ in range(2)] == [200, 200]                    # 0.10 settled
        status, _ = s.post(message("x" * 400_000, max_tokens=pins.MAX_OUTPUT_TOKENS))  # its reservation, about 0.0805, passes 0.17
        assert status == 400
    finally:
        s.stop()
    refusal = [r for r in s.rows if r["event"] == "denied" and r.get("reason") == "budget"]
    assert refusal and refusal[0]["permanent"] is True and [r["reason"] for r in s.rows if r["event"] == "stop"] == ["budget"]
    caps = []
    state = AttemptState(DIGEST, lambda kind, **f: caps.append(kind) if kind == "cap" else None)
    for row in s.rows:
        state.receive_broker(row)
    result = state.result(returncode=1, exited=False, keep_parts=True, collect="empty")
    assert caps == ["cap"] and result.reason == "harness_budget" and result.stop_kind == "money"
    assert result.charged == pytest.approx(0.10) and result.charged <= pins.PASS_USD and result.ceiling_usd == 0


def test_26_iv_a_checking_run_s_passes_log_no_bound(tmp_path, capsys, monkeypatch):
    lake, data, _, tmp = _note_stand(tmp_path, capsys, monkeypatch)
    code, out, err = checking_process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    ends = events(err, "HARNESS_PASS_ENDED")
    assert len(ends) == 2
    assert all((e["bound"], e["kept_parts"], e["collect"], e["ceiling_usd"]) == ("-", "0", "-", "0.00000000") for e in ends)


def test_26_v_the_version_is_3_11_7_and_the_direct_ones_are_unchanged():
    assert (extractor_version(True, "harness"), extractor_version(True, "direct"), extractor_version(False, "direct")) == ("3.14.9", "3.14", "2.14")
    assert pins.PASS_USD == 0.17 and pins.PASS_SECONDS == 600 and pins.MIN_PASS_USD == 0.09


# ---- the real runner on the pinned image

docker = pytest.mark.skipif(not docker_ready(), reason="no Docker or the pinned image is absent")
DSH_LINE = ("dsh --profile headless --patch /work/inputs/.rt/overlay.yml --json \\\n"
            "    --permission-mode workspace-write --approval-policy never - 2>>/work/dsh/worker-stderr || status=$?")
# A looping agent in `dsh`'s place: it writes its parts, asks once (the real broker refuses for good: the request's reservation is over the
# test's limit, so nothing is sent on), then loops as an agent that never ends would.
AGENT = r'''
import http.client, json, time
task = json.load(open("/work/inputs/.rt/agent.json"))
for number, text in enumerate(task["parts"], 1):
    with open("/work/scratch/answer.part%d.json" % number, "w") as handle:
        handle.write(text)
if task["ask"]:
    host, port = task["bridge"]
    connection = http.client.HTTPConnection(host, port, timeout=10)
    connection.request("POST", "/v1/messages", json.dumps({"model": task["model"], "max_tokens": 16384,
                       "messages": [{"role": "user", "content": "loop"}]}), {"Content-Type": "application/json"})
    connection.getresponse().read()
    connection.close()
while True:
    time.sleep(1)
'''


def looping(spec, parts, *, ask, seconds):
    assert runner.WORKER.count(DSH_LINE) == 1
    host, port = re.search(r"baseURL: http://([0-9.]+):(\d+)", runner.OVERLAY).groups()
    task = {"parts": parts, "ask": ask, "bridge": [host, int(port)], "model": pins.MODEL}
    return dataclasses.replace(spec, key="stub-key", seconds=seconds, limit=0.01 if ask else spec.limit,
                               worker_script=runner.WORKER.replace(DSH_LINE, "python3 /work/inputs/.rt/agent.py || status=$?"),
                               runtime_files={"agent.py": AGENT.encode(), "agent.json": json.dumps(task).encode()})


@pytest.fixture
def identities(monkeypatch):
    names = []

    def recorded():
        value = uuid.uuid4()
        names.append("graph-harness-" + value.hex[:16])
        return value
    monkeypatch.setattr(runner, "uuid", types.SimpleNamespace(uuid4=recorded))
    yield names
    for name in names:
        left = subprocess.run([runner.docker_command(), "ps", "-a", "-q", "--filter", f"name={name}"], capture_output=True, text=True).stdout
        volumes = subprocess.run([runner.docker_command(), "volume", "ls", "-q", "--filter", f"name={name}"], capture_output=True, text=True).stdout
        assert not left.strip() and not volumes.strip(), name                          # no container or volume is left (SPEC-089 AC-13)


def attempt(parts, *, ask, seconds, keep=True):
    spec = runner.Spec(files={"REQUEST.md": b"probe\n"}, prompt="probe\n", key="stub-key", seconds=seconds, limit=0.17, keep_parts=keep)
    return runner.run_attempt(looping(spec, parts, ask=ask, seconds=seconds))


@docker
def test_25_i_image_a_money_stop_stops_the_agent_and_collects_both_parts(identities):
    result = attempt(TWO, ask=True, seconds=60)
    assert (result.outcome, result.reason, result.bound_reason, result.collect, result.stop_kind) == (
        "answered", None, "harness_budget", "ok", "money")
    assert len(result.parts) == 2 and result.exit_status is None and result.seconds <= 60
    assert result.requests == [] and result.charged == 0                              # refused for good before anything was sent


@docker
def test_25_ii_image_a_time_stop_with_the_broker_ending_at_its_own_deadline_collects_and_is_no_broker_fault(identities):
    result = attempt(TWO, ask=False, seconds=20)
    assert (result.outcome, result.bound_reason, result.collect, result.stop_kind) == ("answered", "harness_timeout", "ok", "time")
    assert len(result.parts) == 2 and result.exit_status is None
    assert result.seconds <= 20 + pins.COLLECT_SECONDS + 8


@docker
def test_25_iv_image_a_stop_with_no_answer_file_is_collect_empty(identities):
    result = attempt([], ask=True, seconds=60)
    assert (result.outcome, result.reason, result.collect) == ("failed", "harness_budget", "empty") and result.exit_status is None


@docker
def test_25_v_image_a_review_is_not_collected(identities):
    result = attempt(TWO, ask=True, seconds=60, keep=False)
    assert (result.outcome, result.reason, result.collect) == ("failed", "harness_budget", "-") and result.exit_status is None


@docker
def test_25_vi_image_an_exec_that_fails_is_collect_failed_and_the_worker_is_removed(identities, monkeypatch):
    monkeypatch.setattr(runner, "_exec", lambda docker, worker, script: False)
    result = attempt(TWO, ask=True, seconds=60)
    assert (result.outcome, result.reason, result.collect) == ("failed", "harness_budget", "failed") and result.exit_status is None


@docker
def test_25_i_image_through_the_route_the_draft_is_described_with_52_items_and_the_review_is_told(stand, capsys, monkeypatch, identities):  # noqa: F811
    lake, data, tmp = stand
    calls = []

    def runner_of(spec):
        calls.append(spec)
        if len(calls) == 1:
            return runner.run_attempt(looping(spec, TWO, ask=True, seconds=60))
        return reviewed(items(changed=False))(spec)
    code, out, err = process(lake, data, capsys, monkeypatch, _Clocked(runner_of), CIDS[0], cap="1.0")
    end = first_end(err)
    # the image's money stop is the caps' (`budget`): a stop by the share needs a settled request, so a provider; the fake runner's tests cover it
    assert (end["outcome"], end["reason"], end["cut"], end["bound"], end["kept_parts"], end["collect"], end["exit_status"]) == (
        "described", "-", "0", "note_cap", "2", "ok", "-")
    assert events(err, "HARNESS_PASS_CHECKED")[0]["proposed"] == "52" and len(events(err, "HARNESS_CAP_REACHED")) == 1
    assert any(r["reason"] == "answer_cut" for r in json.loads(calls[1].files[inputs.REMARKS_FILE]))
    assert float(end["seconds"]) <= 60


class _Clocked:
    def __init__(self, call):
        self.call = call

    def clock(self):
        return time.monotonic()

    def __call__(self, spec):
        return self.call(spec)


@docker
def test_the_probe_of_the_stop_passes_on_the_pinned_image(identities):
    from kos_graph.harness import probe
    result = probe.stop_check()
    assert result["ok"], result
