"""SPEC-104 part C9: a write or edit turn seen three times in a pass's conversation, consecutive or not, stops it as a repeat (AC-34), and the idle
bound is 60 for a note of at most 2,000 characters (AC-35). The broker runs in-process against a fake upstream; the runner's state machine is driven
by scripted broker rows; the route's lines are read from the log. No network, no model, no Docker. Invented data only."""

import pytest

from harness_support import events, items
from test_amendment4 import CIDS
from test_harness_budget import decided, process, stand  # noqa: F401
from test_harness_cut import DIGEST, Steps, b64, broker_rows, reviewed
from test_harness_repeat import LS, OTHER, TWO, body, feed, log_of, made, refused_at_start, request_row, rows_of, started  # noqa: F401
from test_spec104_harness_bound import drive, idle_pass, written

from kos_graph.harness import broker, pins, runner
from kos_graph.harness.runner import AttemptState

WRITE = ("write", {"path": "/work/scratch/answer.part1.json", "content": "{}"}, "ok")
WRITE_TWO = ("write", {"path": "/work/scratch/answer.part2.json", "content": "{}"}, "ok")
EDIT = ("edit", {"path": "/work/scratch/answer.part1.json", "old": "a", "new": "b"}, "edited")


def wbody(turns, **shape):
    """`test_harness_repeat.body` with the `edit` tool declared as well."""
    request = body(turns, **shape)
    request["tools"] = [*request["tools"], {"name": "edit", "input_schema": {"type": "object"}}]
    return request


def varying(n):
    """`n` bash turns whose results change every two rounds, as F-4's were (no two equal turns in a row)."""
    return [("bash", {"command": "ls /work/scratch"}, f"listing {k // 2}") if k % 2 == 0 else ("bash", {"command": f"head -c {k} SOURCE.md"}, f"text {k}")
            for k in range(n)]


def alternating(write, rounds):
    """F-4's shape: the same write turn between varying bash turns."""
    turns = []
    for k, between in enumerate(varying(rounds)):
        turns += [write, between]
    return turns


# ---- AC-34: the broker ----------------------------------------------------------------------------------------------------

def test_34_the_third_occurrence_of_a_write_turn_between_varying_calls_is_refused_before_its_reservation(made):
    s = made()
    turns = alternating(WRITE, 4)                       # W, b0, W, b1, W, b2 ...: the third W is turn index 4
    statuses = [s.post(wbody(turns[:k]))[0] for k in range(len(turns) + 1)]
    assert statuses == [200] * 5 + [400] * 4            # requests carrying 0..4 turns go; the one carrying the third W (5 turns) is refused
    assert rows_of(s, "stop") == [{"event": "stop", "reason": "repeat", "kind": "write", "repeats": 3, "tool": "write", "calls": 1}]
    assert len(rows_of(s, "request")) == 5 and len(s.upstream.seen) == 5          # no request row, no reservation, nothing sent for the refused one
    assert s.server.budget.requests == 5
    assert [r["write_repeats_seen"] for r in rows_of(s, "request")] == [0, 1, 1, 2, 2]


def test_34_a_write_turn_counts_consecutively_too_and_edit_counts_like_write(made):
    s = made(repeats=8)
    assert [s.post(wbody([WRITE] * k))[0] for k in range(4)] == [200, 200, 200, 400]
    t = made(repeats=8)
    assert [t.post(wbody([EDIT] * k))[0] for k in range(4)] == [200, 200, 200, 400]
    assert rows_of(t, "stop")[0]["kind"] == "write" and rows_of(t, "stop")[0]["tool"] == "edit"


def test_34_two_writes_with_other_inputs_or_other_results_never_count_together(made):
    s = made()
    other_result = ("write", WRITE[1], "failed: disk full")
    mixed = [WRITE, ("bash", *OTHER[1:]), WRITE_TWO, ("bash", *LS[1:]), other_result, EDIT, WRITE, ("read", {"path": "x"}, "y"), WRITE_TWO, other_result]
    assert [s.post(wbody(mixed[:k]))[0] for k in range(len(mixed) + 1)] == [200] * (len(mixed) + 1)
    assert not rows_of(s, "stop") and max(r["write_repeats_seen"] for r in rows_of(s, "request")) == 2


def test_34_an_error_result_is_another_record_than_the_same_result_without_the_flag(made):
    s = made()
    body_ = wbody([WRITE, OTHER, WRITE, LS], error=lambda i: i == 2)           # the second W is_error, the first is not
    request = {**body_, "messages": body_["messages"] + [{"role": "assistant", "content": [{"type": "tool_use", "id": "t9", "name": "write", "input": WRITE[1]}]},
                                                          {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t9", "content": "ok"}]}]}
    assert s.post(request)[0] == 200 and rows_of(s, "request")[0]["write_repeats_seen"] == 2


@pytest.mark.parametrize("call", [LS, ("read", {"path": "SOURCE.md"}, "text")])
def test_34_the_same_bash_or_read_turn_seen_three_times_or_more_not_consecutively_is_not_stopped(made, call):
    s = made()
    turns = []
    for k in range(6):
        turns += [call, ("bash", {"command": f"echo {k}"}, str(k))]
    assert [s.post(wbody(turns[:k]))[0] for k in range(len(turns) + 1)] == [200] * (len(turns) + 1)
    assert not rows_of(s, "stop") and all(r["write_repeats_seen"] == 0 for r in rows_of(s, "request"))


def test_34_text_replies_and_unanswered_turns_are_skipped_and_do_not_break_the_count(made):
    s = made()
    request = wbody([WRITE, OTHER, WRITE, OTHER, WRITE])
    request["messages"][5:5] = [{"role": "assistant", "content": [{"type": "text", "text": "thinking"}]}, {"role": "user", "content": "go on"}]
    assert s.post(request)[0] == 400 and rows_of(s, "stop")[0]["repeats"] == 3


def test_34_a_conversation_is_counted_on_its_own(made):
    s = made()
    assert [s.post(wbody([WRITE] * 2))[0] for _ in range(3)] == [200] * 3          # a helper's request with two of its own
    assert not rows_of(s, "stop")
    assert s.post(wbody([WRITE] * 3))[0] == 400


def test_54_simultaneous_first_hit_keeps_write_precedence(made):
    s = made(repeats=3, cycles=2, periods=1)
    assert s.post(wbody([WRITE] * 3))[0] == 400
    assert rows_of(s, "stop")[0]["kind"] == "write" and not s.upstream.seen


def test_54_simultaneous_second_hit_keeps_cycle_precedence(made):
    s = made(repeats=3, cycles=2, periods=1)
    assert s.post(body([LS] * 3))[0] == 200
    assert s.post(wbody([WRITE] * 3))[0] == 400
    stop = rows_of(s, "stop")[0]
    assert stop.get("kind", "cycle") == "cycle" and stop["period"] == 1 and stop["repeats"] == 3


def test_34_the_write_rule_is_in_force_only_where_the_repeat_rule_is(monkeypatch):
    s = started(monkeypatch)
    try:
        assert s.server.write_repeats == pins.WRITE_REPEAT_LIMIT == broker.WRITE_REPEAT_LIMIT == 3
    finally:
        s.stop()
    assert broker.write_repeat_run(wbody([WRITE] * 2)["messages"], 3)[:2] == (2, False)
    assert broker.write_repeat_run(wbody([WRITE] * 3)["messages"], 3) == (3, True, "write", 1)
    assert broker.write_repeat_run(wbody([WRITE] * 3)["messages"], 4)[:2] == (3, False)


def test_34_the_control_carries_write_repeats_from_2_to_1000(monkeypatch):
    def reached(control, drop=()):
        class Reached(Exception):
            pass

        def server(*args, **kwargs):
            raise Reached(kwargs["write_repeats"])
        monkeypatch.setattr(broker, "UnixServer", server)
        feed(monkeypatch, control, drop)
        with pytest.raises(Reached) as got:
            broker._bootstrap(["generation"])
        return got.value.args[0]
    assert [reached({"write_repeats": v}) for v in (2, 3, 1000)] == [2, 3, 1000]
    assert reached({}) == pins.WRITE_REPEAT_LIMIT                       # a control without it keeps the default
    for bad in (1, 1001, "3", 3.0, True, None):
        refused_at_start(monkeypatch, {"write_repeats": bad})


def test_34_the_runner_puts_write_repeats_in_the_control():
    spec = runner.Spec(files={}, prompt="p", key="k", seconds=60, limit=0.17)
    assert runner.control_of(spec, __import__("time").monotonic() + 60)["write_repeats"] == pins.WRITE_REPEAT_LIMIT == 3


# ---- AC-34: the runner and the route -----------------------------------------------------------------------------------------

WRITE_STOP = {"event": "stop", "reason": "repeat", "kind": "write", "repeats": 3, "tool": "write", "calls": 1}


def request_with(n, seen):
    return {**request_row(n, 0, 0), "write_repeats_seen": seen}


def test_34_the_stop_row_of_a_write_is_logged_with_kind_write_and_no_period(capsys):
    lines, state = log_of(capsys, [request_with(1, 0), request_with(2, 1), request_with(3, 2), WRITE_STOP], number=2)
    stopped = [line for line in lines if "HARNESS_REPEAT_STOPPED" in line]
    assert len(stopped) == 1 and stopped[0].endswith("pass=2 kind=write repeats=3 period=- tool=write calls=1")
    assert state.stop == "repeat"
    requests = [line for line in lines if "HARNESS_MODEL_REQUEST" in line]
    assert [line.split("write_repeats_seen=")[1].split()[0] for line in requests] == ["0", "1", "2"]


def test_34_a_row_without_the_field_or_with_a_value_out_of_range_logs_a_dash(capsys):
    lines, state = log_of(capsys, [request_row(1, 0, 0), {**request_row(2, 0, 0), "write_repeats_seen": 1001},
                                   {**request_row(3, 0, 0), "write_repeats_seen": "2"}, {**request_row(4, 0, 0), "write_repeats_seen": -1}])
    assert all("write_repeats_seen=-" in line for line in lines if "HARNESS_MODEL_REQUEST" in line)
    assert state.result(returncode=0).write_repeat_max == 0


def test_34_a_kind_that_is_neither_write_nor_cycle_fails_its_check_and_logs_a_dash(capsys):
    lines, _ = log_of(capsys, [{**WRITE_STOP, "kind": "Other"}])
    assert "kind=- repeats=3" in [line for line in lines if "HARNESS_REPEAT_STOPPED" in line][0]
    lines, _ = log_of(capsys, [{"event": "stop", "reason": "repeat", "repeats": 8, "period": 1, "tool": "bash", "calls": 1}])
    assert "kind=cycle repeats=8 period=1" in [line for line in lines if "HARNESS_REPEAT_STOPPED" in line][0]


def write_stopped(parts, *, keep=True, collect="ok", seen=(0, 1, 1, 2, 2), row=WRITE_STOP):
    """What `run_attempt` gives for a pass the broker stopped for a repeated write: the forwarded requests, the stop row, the parts exported."""
    state = AttemptState(DIGEST)
    for entry in broker_rows(*[3000] * len(seen)):
        if entry["event"] == "request":
            entry = {**entry, "repeats": 0, "period": 0, "write_repeats_seen": seen[entry["request"] - 1]}
        state.receive_broker(entry)
    state.receive_broker(row)
    if parts:
        state.receive_worker({"carrier_parts": [b64(p) for p in parts], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    return state.result(returncode=1, seconds=5.0, exited=False, keep_parts=keep, collect=collect if keep else "-")


def test_34_a_write_stop_ends_the_pass_as_a_repeat_with_write_repeat_max_3_from_the_stop_row():
    result = write_stopped(TWO)
    assert (result.outcome, result.reason, result.bound_reason, result.stop_kind, result.collect) == ("answered", None, "harness_repeat", "repeat", "ok")
    assert result.write_repeat_max == 3 and len(result.requests) == 5 and len(result.parts) == 2     # the refused request wrote no request row (N-66)
    assert result.charged == pytest.approx(5 * 0.005)
    review = write_stopped(TWO, keep=False)
    assert (review.outcome, review.reason, review.collect) == ("failed", "harness_repeat", "-")


def test_34_write_repeat_max_is_the_largest_seen_and_a_stop_row_that_fails_its_check_adds_nothing():
    assert write_stopped([], seen=(0, 2, 1), row={**WRITE_STOP, "repeats": 1}).write_repeat_max == 2
    assert write_stopped([], seen=(0, 1), row={**WRITE_STOP, "repeats": 1001}).write_repeat_max == 1
    assert write_stopped([], seen=(0, 1), row={**WRITE_STOP, "repeats": 0}).write_repeat_max == 1
    assert AttemptState(DIGEST).result(returncode=0).write_repeat_max == 0


def test_34_a_pass_that_ran_no_worker_says_a_dash_for_write_repeat_max(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, monkeypatch, Steps(reviewed(items(changed=False))), CIDS[0], cap="1.0")
    ends = [line for line in err.splitlines() if "[HARNESS_PASS_ENDED]" in line]
    assert ends and all("write_repeat_max=- " in line for line in ends)


def stop_write(parts, **more):
    return lambda spec: write_stopped(parts, keep=spec.keep_parts, **more)


def test_34_a_draft_stopped_by_a_repeated_write_is_collected_and_published_described_and_the_end_line_says_so(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_write(TWO), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert script.specs[0].keep_parts and not script.specs[1].keep_parts
    assert (end["outcome"], end["reason"], end["bound"], end["kept_parts"], end["collect"], end["write_repeat_max"]) == (
        "described", "-", "repeat", "2", "ok", "3")
    assert decided(err)[0]["published"] == "1"


def test_34_a_review_stopped_by_a_repeated_write_keeps_nothing(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(items(changed=False)), stop_write(TWO))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    second = events(err, "HARNESS_PASS_ENDED")[1]
    assert (second["outcome"], second["reason"], second["collect"], second["kept_parts"], second["write_repeat_max"]) == (
        "no_output", "harness_repeat", "-", "0", "3")


def test_34_the_cycle_minimum_is_six_and_other_limits_stay_fixed():
    assert (pins.WRITE_REPEAT_LIMIT, pins.REPEAT_LIMIT, pins.REPEAT_CYCLES, pins.REPEAT_PERIOD_MAX) == (3, 6, 3, 4)


# ---- AC-35: the idle bound ----------------------------------------------------------------------------------------------------

def test_35_the_idle_bound_is_60_up_to_2000_characters_120_above_and_126_for_62632():
    assert [runner.idle_bound_for(c) for c in (0, 285, 340, 1621, 2000)] == [60] * 5
    assert [runner.idle_bound_for(c) for c in (2001, 2537, 60_000)] == [120] * 3
    assert runner.idle_bound_for(62_632) == 126
    assert (pins.IDLE_SMALL, pins.IDLE_SMALL_CHARS, pins.IDLE_MIN, pins.IDLE_CHARS) == (60, 2000, 120, 500)


def test_35_a_pass_of_f_5_s_shape_bash_turns_and_no_new_answer_state_is_stopped_at_60_requests():
    sent = []
    state, n = drive(120, bound=runner.idle_bound_for(340), emit=lambda kind, **f: sent.append((kind, f)), row=lambda n: {"tool": "bash", "calls": 1, "sig": n})
    assert n == 60 and state.no_progress
    stop = [f for kind, f in sent if kind == "no_progress"]
    assert stop == [dict(requests=60, idle=60, idle_bound=60, answer_states=0, checks=state.checks, checks_failed=0)]
    result = state.result(returncode=1, exited=False, keep_parts=True, collect="empty", seconds=600.0)
    assert (result.reason, result.stop_kind, result.idle_bound) == ("harness_no_progress", "no_progress", 60)


def test_35_a_pass_that_writes_a_new_state_at_request_37_and_then_goes_quiet_for_59_requests_is_not_stopped():
    state, n = drive(37 + 59, bound=runner.idle_bound_for(340), writes={37: written("a")}, step=10.0)
    assert n == 96 and not state.no_progress and state.idle == 59 and state.seen == {written("a")}
    state, n = drive(300, bound=60, writes={37: written("a")}, step=10.0)
    assert n == 97 and state.no_progress                              # the 60th quiet request after the write


def test_35_the_trace_names_idle_bound_60_on_the_stop_and_on_the_end_line(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    monkeypatch.setattr(runner, "idle_bound_for", lambda chars: runner.pins.IDLE_SMALL)       # the stand's note is above 2,000 characters
    script = Steps(idle_pass(TWO, writes={3: written("a")}), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["idle_bound"], end["idle_max"], end["bound"]) == ("60", "60", "no_progress")
    assert events(err, "HARNESS_NO_PROGRESS_STOPPED")[0]["idle_bound"] == "60"
    assert script.specs[0].idle_bound == 60


def test_35_the_route_gives_a_short_note_the_small_bound(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    chars = int(events(err, "HARNESS_PASS_STARTED")[0]["source_chars"])
    expected = 60 if chars <= 2000 else max(120, -(-chars // 500))
    assert script.specs[0].idle_bound == expected == runner.idle_bound_for(chars)


def test_35_the_small_bound_and_its_limit_are_in_no_digest(monkeypatch):
    from kos_graph.harness import passes
    before = passes.passes_digest()
    for name, value in (("IDLE_SMALL", 7), ("IDLE_SMALL_CHARS", 9), ("WRITE_REPEAT_LIMIT", 5)):
        monkeypatch.setattr(pins, name, value)
    assert passes.passes_digest() == before
