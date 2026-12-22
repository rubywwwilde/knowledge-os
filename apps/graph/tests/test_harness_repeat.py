"""SPEC-096 amendment (k), "Stop on repetition": AC-35 ((n) forwards one threshold request at B, then refuses), AC-36 (fewer repeats, other
results and the job tools do not stop), AC-37 (the pass ends as (g) ends one by money, and says so) and AC-38 (no note is read again).
The broker runs in-process against a fake upstream on loopback, the passes against a fake runner; the image tests use the pinned image
and a loopback stub. Invented data only."""
import dataclasses
import io
import json
import re
import subprocess
import sys
import types
import uuid

import pytest

from extraction_support import obj
from harness_support import events, good, items
from test_amendment4 import CIDS
from test_harness_amendment_g import _Clocked, docker, first_end, identities  # noqa: F401
from test_harness_broker import SESSION, Stand
from test_harness_budget import decided, process, stand  # noqa: F401
from test_harness_cut import DIGEST, Steps, b64, broker_rows, ended, part, reviewed

from kos_graph.extraction import extractor_version
from kos_graph.harness import broker, inputs, passes, pins, runner
from kos_graph.harness.route import HarnessRoute
from kos_graph.harness.runner import AttemptState

TOOLS = [{"name": name, "input_schema": {"type": "object"}} for name in ("bash", "read", "write", "job_output", "job_list", "job_kill")]
LS = ("bash", {"command": "ls /work/scratch"}, "a.json\nb.json")
OTHER = ("bash", {"command": "ls /work"}, "scratch")
TWO = [part(1, 40), part(41, 12)]


def body(turns, *, cache=False, words=False, reminders=False, error=lambda i: False, tools=True):
    """A request of a conversation that has had `turns` (name, input, result) turns: what the Harness's worker sends."""
    messages = [{"role": "user", "content": "go"}]
    for i, (name, given, result) in enumerate(turns):
        use = {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": given}
        if cache and i % 2 == 0:
            use["cache_control"] = {"type": "ephemeral"}
        said = ([{"type": "text", "text": f"I will look again, try {i}"}] if words else []) + [use]
        back = [{"type": "tool_result", "tool_use_id": f"toolu_{i}", "content": result, **({"is_error": True} if error(i) else {})}]
        if reminders:
            back.append({"type": "text", "text": f"reminder {i}: keep going"})
        messages += [{"role": "assistant", "content": said}, {"role": "user", "content": back}]
    return {"model": pins.MODEL, "max_tokens": 100, "messages": messages, **({"tools": TOOLS} if tools else {})}


def started(monkeypatch, repeats=pins.REPEAT_LIMIT, limit=0.29, requests=80, cycles=pins.REPEAT_CYCLES, periods=pins.REPEAT_PERIOD_MAX):
    s = Stand(monkeypatch)
    s.server = broker.UnixServer("k", __import__("time").monotonic() + 30, broker.Budget(limit, requests), s.path,
                                 recipient=s.recipient, session=SESSION, repeats=repeats, cycles=cycles, periods=periods)
    __import__("threading").Thread(target=s.server.serve_forever, daemon=True).start()
    return s


def send_all(s, turns, **shape):
    """The requests of a loop: request `k` carries `k - 1` of the turns; returns every status."""
    return [s.post(body(turns[:k], **shape))[0] for k in range(len(turns) + 1)]


def rows_of(s, event):
    return [r for r in s.rows if r["event"] == event]


@pytest.fixture
def socket_dir():
    """A short folder for a unix socket (the path limit is small), removed at the end."""
    import shutil
    import tempfile
    folder = __import__("pathlib").Path(tempfile.mkdtemp(prefix="gb", dir="/tmp"))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def made(monkeypatch):
    stands = []

    def make(**kw):
        stands.append(started(monkeypatch, **kw))
        return stands[-1]
    yield make
    for s in stands:
        s.stop()


# ---- AC-35 ----------------------------------------------------------------------------------------------------------------------

def test_35_i_the_eighth_request_of_the_same_call_with_the_same_result_is_refused_and_books_nothing(made):
    s = made()
    statuses = send_all(s, [LS] * 7)
    assert statuses == [200] * 7 + [400]
    status, data = s.post(body([LS] * 7))
    assert json.loads(data) == {"type": "error", "error": {"type": "invalid_request_error", "message": "repeat"}}
    assert rows_of(s, "stop") == [{"event": "stop", "reason": "repeat", "repeats": 7, "period": 1, "tool": "bash", "calls": 1}]
    assert [(d["reason"], d["status"], d["permanent"]) for d in rows_of(s, "denied")] == [("repeat", 400, True)] * 2
    requests = rows_of(s, "request")
    assert [r["repeats"] for r in requests] == list(range(7)) and [r["request"] for r in requests] == list(range(1, 8))
    assert [r["period"] for r in requests] == [0] + [1] * 6
    assert len(rows_of(s, "outcome")) == 7 and len(s.upstream.seen) == 7
    budget = s.server.budget
    assert budget.requests == 7 and budget.settled == pytest.approx(0.007) and budget.charged == pytest.approx(budget.settled)


def test_35_ii_and_iv_ids_cache_marks_words_and_reminders_change_nothing(made):
    for shape in (dict(cache=True, words=True), dict(reminders=True), dict(cache=True, words=True, reminders=True)):
        s = made()
        assert send_all(s, [LS] * 7, **shape) == [200] * 7 + [400]
        assert [r["repeats"] for r in rows_of(s, "request")] == list(range(7))
        assert rows_of(s, "stop")[0]["repeats"] == 7 and len(s.upstream.seen) == 7


def test_35_iii_a_helper_s_loop_latches_the_pass_for_the_other_conversation_with_one_stop_row(made):
    s = made()
    ordinary = {"model": pins.MODEL, "max_tokens": 100, "messages": [{"role": "user", "content": "other conversation"}]}
    assert [s.post(body([LS] * k))[0] for k in range(7)] == [200] * 7
    assert s.post(ordinary)[0] == 200                      # an ordinary request of the second conversation still goes
    assert s.post(body([LS] * 7))[0] == 400
    status, data = s.post(ordinary)
    assert status == 400 and json.loads(data)["error"]["message"] == "repeat"
    assert len(rows_of(s, "stop")) == 1


def test_35_v_without_the_rule_the_same_requests_are_all_forwarded_and_the_first_six_bodies_are_the_same(made):
    ruled = made()                                                      # one stand at a time: they share the patched `_record`
    assert send_all(ruled, [LS] * 7) == [200] * 7 + [400]
    earlier = list(ruled.upstream.seen)
    open_ = made(repeats=4000)
    assert send_all(open_, [LS] * 7) == [200] * 8
    assert len(open_.upstream.seen) == 8 and open_.upstream.seen[:6] == earlier[:6]
    assert [r["repeats"] for r in rows_of(open_, "request")] == list(range(7)) + [7] and not rows_of(open_, "stop")


def test_35_vi_the_bodies_the_broker_forwards_are_those_of_the_earlier_broker(made):
    from test_graph_pipeline_agreement import earlier_broker_bytes
    assert pins.ACCEPTED_BROKER_SHA256 == __import__("hashlib").sha256(earlier_broker_bytes()).hexdigest()
    sent = {k: v for k, v in body([LS] * 3).items()}
    s = made()
    assert s.post(sent)[0] == 200
    forwarded = s.upstream.seen[0]
    assert set(forwarded) == {"model", "messages", "max_tokens", "stream", "thinking", "temperature", "provider", "tools"}
    assert "repeats" not in json.dumps(forwarded)                                   # the rule adds no byte to a forwarded body


def test_35_two_concurrent_first_refusals_write_exactly_one_stop_row(made, monkeypatch):
    import threading
    import time as time_module

    def slow_get(self):
        value = self.__dict__.get("_announced", False)
        time_module.sleep(.3)                       # widens the window between the check and the set that the lock must close
        return value
    monkeypatch.setattr(broker.UnixServer, "announced", property(slow_get, lambda self, value: self.__dict__.__setitem__("_announced", value)),
                        raising=False)
    s = made()
    assert send_all(s, [LS] * 6) == [200] * 7
    statuses = []
    threads = [threading.Thread(target=lambda: statuses.append(s.post(body([LS] * 8))[0])) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert statuses == [400, 400] and len(rows_of(s, "stop")) == 1 and len(rows_of(s, "denied")) == 2


# ---- AC-36 ----------------------------------------------------------------------------------------------------------------------

def no_stop(s, turns, **shape):
    assert send_all(s, turns, **shape) == [200] * (len(turns) + 1)
    assert not rows_of(s, "stop") and not [d for d in rows_of(s, "denied") if d["reason"] == "repeat"]
    return [r["repeats"] for r in rows_of(s, "request")]


def test_36_i_five_equal_turns_a_different_one_and_five_more_do_not_stop(made):
    runs = no_stop(made(), [LS] * 5 + [OTHER] + [LS] * 5)
    assert max(runs) == 5 and runs[6] == 2 and runs[7] == 3          # B alone is a suffix of period 2 (2 turns); A, B, A is one of period 2 (3 turns)


def test_36_ii_results_that_differ_in_one_character_do_not_stop(made):
    assert max(no_stop(made(), [("bash", LS[1], f"out {i}") for i in range(12)])) == 2        # no turn repeats: only the trivial suffix of period 2


def test_36_iv_b_polling_a_background_job_is_waiting_not_a_loop(made):
    start = ("bash", {"command": "sleep 5", "run_in_background": True}, "job 1 started")
    poll = ("job_output", {"id": "1"}, "still running")
    runs = no_stop(made(), [start] + [poll] * 12 + [("job_output", {"id": "1"}, "done")])
    assert runs == [0, 1] + [0] * 13
    assert max(no_stop(made(), [("job_list", {}, "1 running")] * 12)) == 0
    assert max(no_stop(made(), [("job_kill", {"id": "1"}, "no such job")] * 6)) == 6        # a kill changes a job: counted as any call


def test_36_the_run_stops_at_the_first_pair_that_is_no_tool_turn(made):
    s = made()
    plain = [{"role": "assistant", "content": "thinking aloud"}, {"role": "user", "content": "go on"}]
    request = body([LS] * 6)
    request["messages"] = request["messages"][:1] + plain + request["messages"][1:]
    assert s.post(request)[0] == 200 and rows_of(s, "request")[0]["repeats"] == 6
    request["messages"].append({"role": "assistant", "content": "no tool here"})
    request["messages"].append({"role": "user", "content": "x"})
    assert s.post(request)[0] == 200 and rows_of(s, "request")[1]["repeats"] == 0


def test_36_a_result_that_answers_other_ids_is_no_turn(made):
    s = made()
    request = body([LS] * 8)
    request["messages"][-1]["content"][0]["tool_use_id"] = "toolu_other"
    assert s.post(request)[0] == 200 and rows_of(s, "request")[0]["repeats"] == 0


def test_36_parallel_calls_count_as_one_turn_with_their_calls_in_order(made):
    s = made()
    uses = [{"type": "tool_use", "id": f"u{k}", "name": "bash", "input": {"command": f"ls {k}"}} for k in range(3)]
    results = [{"type": "tool_result", "tool_use_id": f"u{k}", "content": f"r{k}"} for k in range(3)]
    request = {"model": pins.MODEL, "max_tokens": 100, "tools": TOOLS, "messages": [{"role": "user", "content": "go"}]}
    for k in range(8):
        request["messages"] += [{"role": "assistant", "content": [{**u, "id": f"{u['id']}_{k}"} for u in uses]},
                                {"role": "user", "content": [{**r, "tool_use_id": f"{r['tool_use_id']}_{k}"} for r in results[::-1]]}]
    assert s.post(request)[0] == 200
    assert s.post(request)[0] == 400
    assert rows_of(s, "stop") == [{"event": "stop", "reason": "repeat", "repeats": 8, "period": 1, "tool": "bash", "calls": 3}]


def feed(monkeypatch, control, drop=()):
    given = {"key": "k", "seconds": 60, "recipient": broker.OPENROUTER_RECIPIENT, "session": SESSION, "limit": 0.29, "share": 0.17,
             "requests": 4000, "repeats": 8, "repeat_cycles": 3, "repeat_periods": 4, **control}
    for name in drop:
        given.pop(name)
    monkeypatch.setattr(sys, "stdin", type("In", (), {"buffer": io.BytesIO((json.dumps(given) + "\n").encode())})())


class Reached(Exception):
    pass


def reached_with(monkeypatch, control, drop=()):
    def server(*args, **kwargs):
        raise Reached(kwargs["repeats"], kwargs["cycles"], kwargs["periods"])
    monkeypatch.setattr(broker, "UnixServer", server)
    feed(monkeypatch, control, drop)
    with pytest.raises(Reached) as reached:
        broker._bootstrap(["generation"])
    return reached.value.args


def refused_at_start(monkeypatch, control, drop=()):
    monkeypatch.setattr(broker, "UnixServer", lambda *a, **k: pytest.fail("the broker started"))
    feed(monkeypatch, control, drop)
    with pytest.raises(RuntimeError, match="input"):
        broker._bootstrap(["generation"])


def test_36_v_the_control_must_carry_repeats_from_2_to_4000(monkeypatch):
    for good_value in (2, 8, 4000):
        assert reached_with(monkeypatch, {"repeats": good_value}) == (good_value, 3, 4)
    for bad in ({"repeats": 1}, {"repeats": 4001}, {"repeats": "8"}, {"repeats": 8.0}, {"repeats": True}, {"repeats": None}):
        refused_at_start(monkeypatch, bad)
    refused_at_start(monkeypatch, {}, drop=("repeats",))
    assert pins.REPEAT_LIMIT == 6 and pins.POLL_TOOLS == broker.POLL_TOOLS == ("job_output", "job_list")


def test_41_vi_the_control_must_carry_repeat_cycles_from_2_to_1000_and_repeat_periods_from_1_to_8(monkeypatch):
    assert reached_with(monkeypatch, {"repeat_cycles": 2, "repeat_periods": 1}) == (8, 2, 1)
    assert reached_with(monkeypatch, {"repeat_cycles": 1000, "repeat_periods": 8}) == (8, 1000, 8)
    for bad in ({"repeat_cycles": 1}, {"repeat_cycles": 1001}, {"repeat_periods": 0}, {"repeat_periods": 9}, {"repeat_cycles": "3"},
                {"repeat_periods": 4.0}, {"repeat_periods": True}):
        refused_at_start(monkeypatch, bad)
    refused_at_start(monkeypatch, {}, drop=("repeat_cycles",))
    refused_at_start(monkeypatch, {}, drop=("repeat_periods",))
    assert (pins.REPEAT_CYCLES, pins.REPEAT_PERIOD_MAX) == (3, 4)


# ---- AC-40 and AC-41: the cycles of amendment (l) ----------------------------------------------------------------------------------

def step(name, result=None):
    return ("bash", {"command": f"ls /work/scratch/{name}"}, result or f"result of {name}")


def cycle(names, turns, **results):
    return [step(names[i % len(names)], results.get(names[i % len(names)])) for i in range(turns)]


def refused_at(s, turns, **shape):
    """Posts the prefixes of a conversation in turn, and returns how many turns the first refused request carried (None when none was)."""
    for k in range(len(turns) + 1):
        if s.post(body(turns[:k], **shape))[0] == 400:
            return k
    return None


def check_stop(s, k, period, repeats):
    stops = rows_of(s, "stop")
    assert stops == [{"event": "stop", "reason": "repeat", "repeats": repeats, "period": period, "tool": "bash", "calls": 1}], stops
    assert [(d["reason"], d["status"], d["permanent"]) for d in rows_of(s, "denied")] == [("repeat", 400, True)]
    requests = rows_of(s, "request")
    assert (requests[-1]["temperature"], requests[-1]["top_p"], requests[-1]["retry_of"]) == (100, 95, "-")
    assert s.upstream.seen[-1]["temperature"] == 1 and s.upstream.seen[-1]["top_p"] == .95
    assert all(payload["temperature"] == 0 for payload in s.upstream.seen[:-1])
    assert len(requests) == k and len(rows_of(s, "outcome")) == k and len(s.upstream.seen) == k      # the refused request is nowhere
    assert s.server.budget.settled == pytest.approx(0.001 * k) and s.server.budget.charged == pytest.approx(s.server.budget.settled)


def test_40_i_a_cycle_of_two_stops_at_seven_turns_with_period_2(made):
    s = made()
    k = refused_at(s, cycle("AB", 16))
    assert k == 7
    check_stop(s, 7, 2, 7)
    assert [r["period"] for r in rows_of(s, "request")] == [0, 1, 2, 2, 2, 2, 2]
    assert [r["repeats"] for r in rows_of(s, "request")] == [0, 1, 2, 3, 4, 5, 6]


def test_40_ii_a_cycle_of_three_stops_at_ten_turns_with_period_3(made):
    s = made()
    assert refused_at(s, cycle("ABC", 16)) == 10
    check_stop(s, 10, 3, 10)


def test_40_iii_the_cycle_of_the_stand_x_y_y_y_stops_at_thirteen_turns_with_period_4(made):
    s = made()
    assert refused_at(s, cycle("XYYY", 16, Y="same Y result")) == 13
    check_stop(s, 13, 4, 12)


def test_40_iv_the_same_call_with_an_alternating_is_error_and_two_calls_in_turn_stop_at_seven_turns(made):
    s = made()
    assert refused_at(s, [LS] * 16, error=lambda i: i % 2 == 1) == 7
    check_stop(s, 7, 2, 7)
    s2 = made()
    assert refused_at(s2, [LS, OTHER] * 8) == 7
    check_stop(s2, 7, 2, 7)


def test_40_v_the_cycle_after_five_other_turns_stops_at_its_own_thirteenth_turn(made):
    s = made()
    turns = [step(f"other{i}") for i in range(5)] + cycle("XYYY", 16, Y="same Y result")
    assert refused_at(s, turns) == 18
    check_stop(s, 18, 4, 12)


def test_40_vi_with_one_period_only_the_cycles_run_to_sixteen_turns(made):
    for names, results in (("AB", {}), ("ABC", {}), ("XYYY", {"Y": "same Y result"})):
        s = made(periods=1)
        assert send_all(s, cycle(names, 16, **results)) == [200] * 17
        assert not rows_of(s, "stop") and {r["period"] for r in rows_of(s, "request")} == {0, 1}
        s.rows.clear()


def test_40_vii_an_identical_run_stops_where_k_stops_it_with_period_1(made):
    s = made()
    assert refused_at(s, [LS] * 16, cache=True, words=True, reminders=True) == 7
    check_stop(s, 7, 1, 7)
    assert [r["period"] for r in rows_of(s, "request")] == [0] + [1] * 6


def test_41_i_an_edit_and_test_cycle_whose_test_result_changes_each_round_does_not_stop(made):
    s = made()
    turns = [step(name, f"test run {i // 4}" if name == "D" else None) for i, name in enumerate("ABCD" * 4)]
    assert send_all(s, turns) == [200] * 17 and not rows_of(s, "stop")


def test_41_ii_a_cycle_of_five_does_not_stop(made):
    s = made()
    assert send_all(s, cycle("ABCDE", 15)) == [200] * 16 and not rows_of(s, "stop")


def test_41_iii_a_cycle_broken_by_a_different_turn_does_not_stop_and_without_it_does(made):
    s = made()
    turns = cycle("ABCD", 8) + [step("F")] + cycle("ABCD", 8)
    assert send_all(s, turns) == [200] * 18 and not rows_of(s, "stop")
    s2 = made()
    assert refused_at(s2, cycle("ABCD", 16)) == 13
    check_stop(s2, 13, 4, 12)


def test_41_v_a_cycle_with_a_job_poll_after_every_round_does_not_stop(made):
    s = made()
    poll = ("job_output", {"id": "1"}, "still running")
    turns = [t for k in range(4) for t in (*cycle("ABCD", 4), poll)]
    assert send_all(s, turns) == [200] * 21 and not rows_of(s, "stop")


def test_41_a_cycle_of_four_done_twice_is_not_three_rounds(made):
    s = made()
    assert send_all(s, cycle("ABCD", 8)) == [200] * 9 and not rows_of(s, "stop")


def test_40_the_request_row_names_the_period_closest_to_its_threshold(made):
    s = made()
    send_all(s, cycle("XYYY", 11, Y="same Y result"))
    last = rows_of(s, "request")[-1]
    assert (last["repeats"], last["period"]) == (11, 4)                                          # 11 of 12, not the 3 of period 1
    assert rows_of(s, "request")[0]["period"] == 0 and rows_of(s, "request")[0]["repeats"] == 0


# ---- AC-37 ----------------------------------------------------------------------------------------------------------------------

STOP_ROW = {"event": "stop", "reason": "repeat", "repeats": 8, "period": 1, "tool": "bash", "calls": 1}
STOP_ROW_4 = {**STOP_ROW, "repeats": 12, "period": 4}                  # the cycle X, Y, Y, Y of the stand


def repeat_stopped(parts, *, keep=True, collect="ok", row=STOP_ROW):
    """What `run_attempt` gives for a pass the broker stopped for repetition: its forwarded requests (one turn more each), the stop row, the parts exported."""
    state = AttemptState(DIGEST)
    for entry in broker_rows(*[3000] * row["repeats"]):
        state.receive_broker({**entry, "repeats": entry["request"] - 1, "period": 0 if entry["request"] == 1 else row["period"], "write_repeats_seen": 2}
                             if entry["event"] == "request" else entry)
    state.receive_broker(row)
    if parts:
        state.receive_worker({"carrier_parts": [b64(p) for p in parts], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    return state.result(returncode=1, seconds=5.0, exited=False, keep_parts=keep, collect=collect if keep else "-")


def stop_repeat(parts, **more):
    return lambda spec: repeat_stopped(parts, keep=spec.keep_parts, **more)


def test_37_the_attempt_state_ends_a_pass_the_broker_stopped_for_repetition_as_a_cap():
    result = repeat_stopped(TWO)
    assert (result.outcome, result.reason, result.bound_reason, result.stop_kind, result.collect) == (
        "answered", None, "harness_repeat", "repeat", "ok")
    assert len(result.parts) == 2 and result.exit_status is None and (result.repeat_max, result.repeat_period) == (8, 1)
    assert [r["repeats"] for r in result.requests] == list(range(8)) and result.requests[1]["period"] == 1
    assert result.charged == pytest.approx(8 * 0.005)                       # the refused request has no row: the pass costs what it settled
    review = repeat_stopped(TWO, keep=False)
    assert (review.outcome, review.reason, review.collect, review.bound_reason) == ("failed", "harness_repeat", "-", None)
    assert runner.CAP_REASONS["repeat"] == "harness_repeat" and "repeat" not in runner.MONEY_STOPS


def test_37_i_a_draft_stopped_for_repetition_keeps_its_52_items_with_answer_cut_and_the_review_is_told(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_repeat(TWO), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert script.specs[0].keep_parts and not script.specs[1].keep_parts
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["cut"], end["bound"], end["kept_parts"], end["collect"], end["exit_status"]) == (
        "described", "-", "0", "repeat", "2", "ok", "-")
    assert end["repeat_max"] == "8"
    checked = events(err, "HARNESS_PASS_CHECKED")[0]
    assert (checked["proposed"], checked["kept"]) == ("52", "52")
    assert any(r["reason"] == "answer_cut" for r in json.loads(script.specs[1].files[inputs.REMARKS_FILE]))
    assert len(json.loads(script.specs[1].files[inputs.PREVIOUS_FILE])["items"]) == 52 and decided(err)[0]["published"] == "1"


def test_42_a_draft_that_loops_on_x_y_y_y_ends_described_with_period_4_on_its_end_line(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_repeat(TWO, row=STOP_ROW_4), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["bound"], end["kept_parts"], end["collect"], end["repeat_max"], end["repeat_period"]) == (
        "described", "repeat", "2", "ok", "12", "4")
    assert any(r["reason"] == "answer_cut" for r in json.loads(script.specs[1].files[inputs.REMARKS_FILE]))


def test_42_a_pass_whose_stop_row_failed_its_check_ends_with_dashes_for_both(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_repeat(TWO, row={**STOP_ROW, "period": 9}), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["bound"], end["repeat_max"], end["repeat_period"]) == ("repeat", "-", "-")


def test_37_ii_a_draft_stopped_for_repetition_with_no_answer_file_ends_no_output_harness_repeat(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_repeat([], collect="empty"), reviewed(good()), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = first_end(err)
    assert (end["outcome"], end["reason"], end["collect"], end["kept_parts"], end["bound"], end["repeat_max"]) == (
        "no_output", "harness_repeat", "empty", "0", "repeat", "8")
    assert ended(err)[1][0] == "2"                                           # the next pass starts


def test_37_iii_a_review_stopped_for_repetition_is_not_collected_and_the_draft_stays_published(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(good()), stop_repeat(TWO), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    second = events(err, "HARNESS_PASS_ENDED")[1]
    assert (second["outcome"], second["reason"], second["collect"], second["kept_parts"], second["repeat_max"]) == (
        "no_output", "harness_repeat", "-", "0", "8")
    assert not script.specs[1].keep_parts and ended(err)[2] == ("3", "unchanged", "-") and decided(err)[0]["published"] == "1"


def test_37_iv_a_note_whose_every_pass_loops_ends_not_done_harness_repeat_and_the_command_goes_on(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(*[stop_repeat([], collect="empty")] * 3)
    code, out, err, reasons = note_reason(script, stand, capsys, monkeypatch)
    assert reasons == ["harness_repeat"]
    assert "reason=harness_repeat" in err and decided(err)[0]["reason"] == "none_kept" and decided(err)[0]["published"] == "0"
    assert [e[2] for e in ended(err)] == ["harness_repeat"] * 3
    assert "reason=harness_failed" not in err and "harness_repeat" not in runner.INFRASTRUCTURE
    from kos_graph.harness import route
    assert "harness_repeat" not in route.INFRASTRUCTURE and "harness_repeat" not in route.UPSTREAM


def note_reason(script, stand, capsys, monkeypatch):
    """Runs the note and returns `(code, out, err, reasons)`, the reasons being those of the `PassesResult`s `_none_kept` gave."""
    lake, data, tmp = stand
    given, original = [], HarnessRoute._none_kept

    def recording(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        given.append(result.reason)
        return result
    monkeypatch.setattr(HarnessRoute, "_none_kept", recording)
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    return code, out, err, given


UNFOUNDED = items(obj("o1", "organization", "Company One", "a quote that is nowhere in the note"))


def test_37_iv_b_a_stopped_draft_whose_collected_part_fails_the_check_still_makes_the_note_harness_repeat(stand, capsys, monkeypatch):  # noqa: F811
    script = Steps(*[stop_repeat([UNFOUNDED])] * 3)
    code, out, err, reasons = note_reason(script, stand, capsys, monkeypatch)
    assert [e[1:] for e in ended(err)] == [("no_output", "harness_repeat")] * 3                 # the passes' own lines say so
    assert code == 7 and decided(err)[0]["reason"] == "none_kept" and reasons == ["harness_repeat"]


@pytest.mark.parametrize("kind, passes_reason", [("time", "harness_timeout"), ("money", "harness_budget")])
def test_37_iv_c_the_time_and_money_ends_keep_the_note_reason_harness_failed_as_g_gives_it(stand, capsys, monkeypatch, kind, passes_reason):  # noqa: F811
    from test_harness_amendment_g import stop
    script = Steps(*[stop([UNFOUNDED], kind)] * 3)
    code, out, err, reasons = note_reason(script, stand, capsys, monkeypatch)
    assert [e[1:] for e in ended(err)] == [("no_output", passes_reason)] * 3 and reasons == ["harness_failed"]


def test_37_a_note_that_looped_in_one_pass_and_failed_otherwise_is_harness_failed(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_repeat([], collect="empty"), stop_repeat([], collect="empty"),
                   lambda spec: runner.Result(outcome="failed", reason="harness_worker_exit"))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert "reason=harness_failed" in err


def log_of(capsys, state_rows, *, number=1):
    """The lines the route writes for the rows of a broker, through the real `AttemptState` emitter."""
    route = types.SimpleNamespace(_emit=None)
    state = AttemptState(DIGEST, emit=lambda kind, **f: HarnessRoute._emit(route, "run1", "stage", number, kind, **f))
    capsys.readouterr()
    for row in state_rows:
        state.receive_broker(row)
    return [line for line in capsys.readouterr().err.splitlines() if "HARNESS_" in line], state


def request_row(n, repeats, period=1):
    return {"event": "request", "request": n, "request_bytes": 100, "charged_upper_usd": 0.01, "temperature": 0, "thinking": "disabled",
            "repeats": repeats, "period": period}


def test_37_v_the_stop_is_logged_as_harness_repeat_stopped_in_place_of_the_cap_line(capsys):
    lines, state = log_of(capsys, [request_row(1, 7), STOP_ROW], number=2)
    stopped = [line for line in lines if "HARNESS_REPEAT_STOPPED" in line]
    assert len(stopped) == 1 and not [line for line in lines if "HARNESS_CAP_REACHED" in line]
    assert re.search(r"\[IMP:8\].*run=run1 stage=stage pass=2 kind=cycle repeats=8 period=1 tool=bash calls=1$", stopped[0])
    assert "repeats=7" in [line for line in lines if "HARNESS_MODEL_REQUEST" in line][0]
    assert state.stop == "repeat"


FIXTURE = __import__("pathlib").Path(__file__).parent / "fixtures" / "repeat-lines.txt"


def route_lines(capsys):
    """The lines the route writes for a pass stopped for repetition, with the stamp and the ids replaced (the relay test fills them in)."""
    lines, _ = log_of(capsys, [{**request_row(11, 11, 4), "write_repeats_seen": 2}, {**request_row(12, 0), "repeats": None, "period": 9}, STOP_ROW_4], number=1)
    dashed, _ = log_of(capsys, [{"event": "stop", "reason": "repeat", "repeats": 0, "period": 0, "calls": 65, "tool": "Bash"}], number=1)
    lines += dashed
    result = repeat_stopped(TWO, row=STOP_ROW_4)
    result.bound, result.kept_parts = "repeat", 2
    capsys.readouterr()
    HarnessRoute._log_end(types.SimpleNamespace(), "run1", "extract", 1, result, types.SimpleNamespace(outcome="described", reason=None), "-")
    ended = [line for line in capsys.readouterr().err.splitlines() if "HARNESS_PASS_ENDED" in line]
    out = []
    for line in [*lines, *ended]:
        line = re.sub(r"^\S+ \S+ ", "TIME ", line)
        out.append(re.sub(r"\] run_id=\S+( operation_id=\S+)? run=\S+ stage=\S+", "] @IDS@", line).replace("@IDS@ ", "@IDS@ stage=extract ", 1))
    return [line.replace("stage=stage ", "").replace("stage=extract stage=extract", "stage=extract") for line in out]


def test_37_v_the_lines_the_relay_test_reads_are_those_the_route_writes(capsys):
    """`GraphRun.test.ts` reads this file: the lines cannot drift from the route's own writing."""
    written = "\n".join(route_lines(capsys)) + "\n"
    assert FIXTURE.read_text() == written, "regenerate tests/fixtures/repeat-lines.txt from route_lines()"
    assert written.count("HARNESS_REPEAT_STOPPED") == 2 and "bound=repeat" in written and "repeat_max=12 repeat_period=4" in written


def test_37_vii_values_out_of_range_are_logged_as_a_dash(capsys):
    for repeats, period, calls, tool in ((0, 1, 1, "bash"), (4001, 1, 1, "bash"), (8, 0, 1, "bash"), (8, 9, 1, "bash"), (8, 1, 0, "bash"),
                                         (8, 1, 65, "bash"), (8, 1, 1, "Bash"), (8, 1, 1, "a" * 65), ("8", 1, 1, "bash"), (8, "1", 1, "bash"),
                                         (8, 1, 1, 7), (4001, 2, 1, "bash"), (9, 9, 1, "bash")):
        lines, state = log_of(capsys, [{"event": "stop", "reason": "repeat", "repeats": repeats, "period": period, "calls": calls, "tool": tool}])
        text = [line for line in lines if "HARNESS_REPEAT_STOPPED" in line][0]
        dash = {"repeats": repeats in (0, 4001, "8"), "period": period in (0, 9, "1"), "calls": calls in (0, 65),
                "tool": tool in ("Bash", "a" * 65, 7)}
        for key, missing in dash.items():
            assert (f"{key}=-" in text) == missing, (key, text)
        assert "a" * 65 not in text and "Bash" not in text
        result = state.result(returncode=1, exited=False)                  # (C): when either value fails its check both are `-`
        assert (result.repeat_max, result.repeat_period) == ((None, None) if dash["repeats"] or dash["period"] else (repeats, period))
    for repeats, period in ((-1, 1), ("8", 1), (4001, 1), (None, 1), (3, 9), (3, -1), (3, "1"), (3, None)):
        lines, _ = log_of(capsys, [request_row(1, repeats, period)])
        text = [line for line in lines if "HARNESS_MODEL_REQUEST" in line][0]
        assert ("repeats=-" in text) == (repeats in (-1, "8", 4001, None)) and ("period=-" in text) == (period in (9, -1, "1", None)), text
    lines, state = log_of(capsys, [{"event": "request", "request": 1, "request_bytes": 100, "charged_upper_usd": 0.01, "temperature": 0,
                                    "thinking": "disabled"}])
    assert "repeats=-" in lines[0] and "period=-" in lines[0]                  # a row of an older broker has neither
    assert (state.result(returncode=0).repeat_max, state.result(returncode=0).repeat_period) == (0, 0)


def test_42_a_pass_that_was_not_stopped_reports_the_request_closest_to_its_threshold_the_earliest_on_a_tie():
    def result_of(*pairs):
        state = AttemptState(DIGEST)
        for n, (repeats, period) in enumerate(pairs, 1):
            state.receive_broker(request_row(n, repeats, period))
        return state.result(returncode=0, exited=True)
    tied = result_of((0, 0), (3, 1), (9, 4))                       # both are 3 below their thresholds (6 and 12)
    assert (tied.repeat_max, tied.repeat_period) == (3, 1)
    assert (result_of((9, 4), (3, 1)).repeat_max, result_of((9, 4), (3, 1)).repeat_period) == (9, 4)
    nearer = result_of((3, 1), (7, 3), (2, 2))                    # 7 of 9 is 2 below; 3 of 6 is 3 below
    assert (nearer.repeat_max, nearer.repeat_period) == (7, 3)
    assert [(r.repeat_max, r.repeat_period) for r in (result_of(), result_of((0, 0)))] == [(0, 0), (0, 0)]
    left_out = result_of((4001, 1), (5, 9), (2, 2))                # a row failing its check is left out
    assert (left_out.repeat_max, left_out.repeat_period) == (2, 2)


def test_37_the_runner_puts_repeats_on_the_control_line():
    """The control line the runner builds is the one the broker accepts: `repeats` is on it, and the broker's own start-up reads it."""
    spec = runner.Spec(files={}, prompt="", key="k")
    control = json.loads(json.dumps(runner.control_of(spec, __import__("time").monotonic() + 60)))
    assert control["repeats"] == pins.REPEAT_LIMIT == 6 and control["requests"] == pins.PASS_REQUESTS
    assert (control["repeat_cycles"], control["repeat_periods"]) == (pins.REPEAT_CYCLES, pins.REPEAT_PERIOD_MAX) == (3, 4)
    assert json.loads(json.dumps(runner.control_of(dataclasses.replace(spec, repeats=3), 0)))["repeats"] == 3


def test_37_the_control_line_the_runner_builds_starts_the_real_broker(monkeypatch):
    control = runner.control_of(runner.Spec(files={}, prompt="", key="k"), __import__("time").monotonic() + 60)
    monkeypatch.setattr(sys, "stdin", type("In", (), {"buffer": io.BytesIO(json.dumps(control).encode() + b"\n")})())
    seen = {}

    def server(*args, **kwargs):
        seen.update(kwargs)
        raise Reached()
    monkeypatch.setattr(broker, "UnixServer", server)
    with pytest.raises(Reached):
        broker._bootstrap(["generation"])
    assert (seen["repeats"], seen["cycles"], seen["periods"]) == (pins.REPEAT_LIMIT, pins.REPEAT_CYCLES, pins.REPEAT_PERIOD_MAX)


def test_37_the_stub_broker_accepts_the_control_with_repeats_and_logs_the_run(monkeypatch, capsys, socket_dir):
    import http.client
    import socket as socket_module
    import threading
    from kos_graph.harness import stub_broker
    path = str(socket_dir / "s.sock")
    monkeypatch.setattr(stub_broker, "SOCKET", path)
    control = {**runner.control_of(runner.Spec(files={}, prompt="", key="k"), 0), "seconds": 3, "script": [{"text": "ok"}]}
    monkeypatch.setattr(sys, "stdin", type("In", (), {"buffer": io.BytesIO(json.dumps(control).encode() + b"\n")})())
    thread = threading.Thread(target=stub_broker.main, daemon=True)
    thread.start()

    class Connection(http.client.HTTPConnection):
        def connect(inner):
            inner.sock = socket_module.socket(socket_module.AF_UNIX)
            inner.sock.connect(path)
    for _ in range(100):
        try:
            connection = Connection("localhost")
            connection.request("POST", "/v1/messages", json.dumps(body([LS] * 2)), {"Content-Type": "application/json"})
            break
        except OSError:
            __import__("time").sleep(.05)
    assert connection.getresponse().status == 200
    thread.join(6)
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    first = [r for r in rows if r["event"] == "request"][0]
    assert (first["repeats"], first["period"]) == (0, 0)


# ---- AC-37 on the pinned image: the real broker stops the second cycle ------------------------

AGENT = r'''
import http.client, json, time
task = json.load(open("/work/inputs/.rt/agent.json"))
for number, text in enumerate(task["parts"], 1):
    with open("/work/scratch/answer.part%d.json" % number, "w") as handle:
        handle.write(text)
host, port = task["bridge"]
for _ in range(2):
    connection = http.client.HTTPConnection(host, port, timeout=10)
    connection.request("POST", "/v1/messages", json.dumps(task["body"]), {"Content-Type": "application/json"})
    connection.getresponse().read()
    connection.close()
while True:
    time.sleep(1)
'''


def repeating(spec, parts):
    from test_harness_amendment_g import DSH_LINE
    assert runner.WORKER.count(DSH_LINE) == 1
    host, port = re.search(r"baseURL: http://([0-9.]+):(\d+)", runner.OVERLAY).groups()
    task = {"parts": parts, "bridge": [host, int(port)], "body": body([LS] * 2)}
    return dataclasses.replace(spec, key="stub-key", seconds=60, repeats=2, repeat_cycles=2, repeat_periods=1,
                               worker_script=runner.WORKER.replace(DSH_LINE, "python3 /work/inputs/.rt/agent.py || status=$?"),
                               runtime_files={"agent.py": AGENT.encode(), "agent.json": json.dumps(task).encode()})


def image_attempt(parts, keep=True):
    spec = runner.Spec(files={"REQUEST.md": b"probe\n"}, prompt="probe\n", key="stub-key", seconds=60, limit=0.17, keep_parts=keep)
    from test_t127_live import stub, recipient_of
    upstream = stub(400)
    try:
        result = runner.run_attempt(repeating(dataclasses.replace(spec, recipient=recipient_of(upstream)), parts))
        assert len(upstream.times) == 1
        return result
    finally:
        upstream.shutdown()
        upstream.server_close()


@docker
def test_37_i_image_a_draft_that_repeats_is_stopped_and_its_two_parts_are_collected(identities):
    result = image_attempt(TWO)
    assert (result.outcome, result.reason, result.bound_reason, result.collect, result.stop_kind) == (
        "answered", None, "harness_repeat", "ok", "repeat")
    assert len(result.parts) == 2 and result.exit_status is None and result.seconds <= 60
    assert len(result.requests) == 1 and result.charged == 0 and (result.repeat_max, result.repeat_period) == (2, 1)


@docker
def test_37_iii_image_a_review_that_repeats_is_stopped_and_not_collected(identities):
    result = image_attempt(TWO, keep=False)
    assert (result.outcome, result.reason, result.collect, result.stop_kind) == ("failed", "harness_repeat", "-", "repeat")
    assert result.exit_status is None


@docker
def test_37_image_with_no_answer_file_the_collection_is_empty(identities):
    result = image_attempt([])
    assert (result.outcome, result.reason, result.collect) == ("failed", "harness_repeat", "empty")


# ---- AC-38 ----------------------------------------------------------------------------------------------------------------------

def test_38_the_stop_reads_no_note_again(monkeypatch):
    from kos_graph.inbox import preview
    from kos_graph.extraction import persist
    assert passes.passes_digest().startswith("900d919e") and extractor_version(True, "harness") == "3.14.9"
    assert pins.ACCEPTED_BROKER_SHA256 == "5cf97e93202a990b0ea592186512b305d9cc07554a605964549816ba689ec841"
    store = types.SimpleNamespace(schema_version=3, q=lambda sql: [{"source_content_id": "c1"}, {"source_content_id": "c2"}])
    monkeypatch.setattr(persist, "latest_done", lambda store, content: {"extractor_version": "3.14.9", "prompt_digest": passes.passes_digest()})
    assert preview._press_contents(store, "harness") == set()
    monkeypatch.setattr(persist, "latest_done", lambda store, content: {"extractor_version": "3.14.9", "prompt_digest": "0" * 64})
    assert preview._press_contents(store, "harness") == {"c1", "c2"}                    # the check does see a change of the digest
