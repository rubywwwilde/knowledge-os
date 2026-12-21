"""SPEC-104 part C: the log of every model turn (C1, AC-6), the bound on requests with no new answer state (C2, C3, AC-7, AC-8), how a stopped pass
ends (C4, AC-9) and the answer-state check (AC-10). The broker runs in-process against a fake upstream; the runner's state machine is driven by
scripted broker rows, a fake clock and a replaced answer-state check; the check script runs on a temporary folder. No network, no model, no Docker.
Invented data only."""

import hashlib
import json
import math
import re
import subprocess
import sys
import time
import types

import pytest

from harness_support import events, good, items
from test_amendment4 import CIDS
from test_harness_budget import decided, process, stand  # noqa: F401
from test_harness_cut import DIGEST, Steps, b64, part, reviewed
from test_harness_repeat import LS, OTHER, body, log_of, made, request_row, rows_of  # noqa: F401

from kos_graph.harness import broker, passes, pins, runner
from kos_graph.harness.route import HarnessRoute
from kos_graph.harness.runner import AttemptState

TWO = [part(1, 40), part(41, 12)]
MARKER = "zebra-quartz-marker"


def sha(text) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def record_of(*calls):
    """The turn's record as the specification describes it, built here and not by the broker."""
    return json.dumps([[name, given, [result], False] for name, given, result in calls], sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sig_of(record) -> int:
    return int(sha(record)[:8], 16)


def turn(*calls, results=None):
    """The last two messages of a conversation: an assistant message with the calls and the user message with their results."""
    said = [{"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": given} for i, (name, given, _) in enumerate(calls)]
    back = [{"type": "tool_result", "tool_use_id": f"toolu_{i}", "content": result} for i, (_, _, result) in enumerate(calls)]
    return [{"role": "user", "content": "go"}, {"role": "assistant", "content": said}, {"role": "user", "content": results or back}]


# ---- AC-6: the broker's row ----------------------------------------------------------------------------------------------------

def test_6_a_request_after_a_turn_of_one_bash_call_logs_the_tool_the_count_and_the_hash_of_the_record():
    assert broker.last_turn(turn(LS)) == {"tool": "bash", "calls": 1, "sig": sig_of(record_of(LS))}
    assert 0 <= broker.last_turn(turn(LS))["sig"] <= 4_294_967_295


def test_6_a_turn_of_two_calls_logs_the_first_one_s_name_and_two_calls():
    got = broker.last_turn(turn(LS, ("read", {"path": "SOURCE.md"}, "text")))
    assert (got["tool"], got["calls"]) == ("bash", 2) and got["sig"] == sig_of(record_of(LS, ("read", {"path": "SOURCE.md"}, "text")))


def test_6_two_turns_that_differ_only_in_a_result_give_two_sigs_and_equal_turns_one():
    one, other = broker.last_turn(turn(LS)), broker.last_turn(turn(("bash", LS[1], "a.json\nc.json")))
    assert one["sig"] != other["sig"] and one["sig"] == broker.last_turn(turn(LS))["sig"]


def test_6_a_turn_of_a_job_tool_has_a_sig_though_the_repeat_rule_does_not_count_it():
    job = ("job_output", {"id": "j1"}, "still running")
    assert broker.last_turn(turn(job)) == {"tool": "job_output", "calls": 1, "sig": sig_of(record_of(job))}
    assert broker._turn_signature(*turn(job)[-2:]) is None                    # the repeat rule's own signature is as it was


def test_6_the_first_request_and_a_request_after_a_text_reply_carry_none_of_the_three():
    assert broker.last_turn([{"role": "user", "content": "go"}]) == {}
    text = [{"role": "user", "content": "go"}, {"role": "assistant", "content": [{"type": "text", "text": "done"}]},
            {"role": "user", "content": "more"}]
    assert broker.last_turn(text) == {}


def test_6_results_that_do_not_answer_the_calls_give_the_tool_and_the_count_but_no_sig():
    stray = [{"type": "tool_result", "tool_use_id": "toolu_other", "content": "x"}]
    assert broker.last_turn(turn(LS, results=stray)) == {"tool": "bash", "calls": 1}


def test_6_the_requests_row_of_the_real_broker_carries_the_fields_and_none_of_the_turn_s_text(made):
    s = made()
    secret = ("bash", {"command": f"echo {MARKER}"}, f"{MARKER} came back")
    assert [s.post(body(turns))[0] for turns in ([], [secret], [secret, OTHER])] == [200, 200, 200]
    first, second, third = rows_of(s, "request")
    assert not {"tool", "calls", "sig"} & set(first)
    assert (second["tool"], second["calls"], second["sig"]) == ("bash", 1, sig_of(record_of(secret)))
    assert third["sig"] == sig_of(record_of(OTHER)) and third["sig"] != second["sig"]
    assert MARKER not in json.dumps(s.rows)                                    # no input, result or text of a turn is in any row


def test_6_the_repeat_rule_is_as_it_was_and_its_pins_are_unchanged():
    assert pins.ACCEPTED_BROKER_SHA256 == "5cf97e93202a990b0ea592186512b305d9cc07554a605964549816ba689ec841"
    assert (pins.REPEAT_LIMIT, pins.REPEAT_CYCLES, pins.REPEAT_PERIOD_MAX, pins.PASS_SECONDS, pins.PASS_USD, pins.NOTE_USD) == (6, 3, 4, 600, 0.17, 0.50)
    messages = body([LS] * 8)["messages"]
    assert broker.repeat_run(messages, 8, 3, 4)[:3] == (8, 1, True)


# ---- AC-6: the runner's check and the log ---------------------------------------------------------------------------------------

def line_of(capsys, **row):
    lines, _ = log_of(capsys, [{**request_row(1, 0, 0), **row}])
    return [line for line in lines if "HARNESS_MODEL_REQUEST" in line][0]


def test_6_the_runner_logs_a_row_s_three_fields_idle_included_and_a_dash_for_absent_ones(capsys):
    assert "tool=bash calls=2 sig=4294967295 idle=1 " in line_of(capsys, tool="bash", calls=2, sig=4_294_967_295)
    assert "tool=- calls=- sig=- idle=1 " in line_of(capsys)


@pytest.mark.parametrize("row, expected", [
    ({"tool": "Bad-Name"}, "tool=other"), ({"tool": "x" * 40}, "tool=other"), ({"tool": 7}, "tool=other"), ({"tool": "read_file"}, "tool=read_file"),
    ({"sig": 4_294_967_296}, "sig=-"), ({"sig": -1}, "sig=-"), ({"sig": "7"}, "sig=-"), ({"sig": True}, "sig=-"), ({"sig": 0}, "sig=0"),
    ({"calls": 0}, "calls=-"), ({"calls": 65}, "calls=-"), ({"calls": "2"}, "calls=-"), ({"calls": 64}, "calls=64")])
def test_6_a_value_out_of_its_form_logs_other_or_a_dash(capsys, row, expected):
    assert expected + " " in line_of(capsys, **row)


def test_6_nothing_a_row_may_carry_beyond_the_three_fields_reaches_a_line(capsys):
    lines, _ = log_of(capsys, [{**request_row(1, 0, 0), "tool": "bash", "calls": 1, "sig": 5, "input": MARKER, "text": MARKER, "name": MARKER}])
    assert lines and not any(MARKER in line for line in lines)


# ---- the bound: a driver of scripted rows ----------------------------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Files:
    """A replaced answer-state check: `state` is what the files hold now (`None`: nothing); `fails(call number)` makes a check fail."""

    def __init__(self, fails=lambda number: False):
        self.state, self.calls, self.fails = None, 0, fails

    def __call__(self):
        self.calls += 1
        if self.fails(self.calls):
            return None
        return self.state or (0, 0, "")


def written(label, size=10):
    return (1, size, sha(label))


def request(n, **more):
    return {**request_row(n, 0, 0), "charged_upper_usd": 0.001, **more}


def outcome(n):
    return {"event": "outcome", "request": n, "status": 200, "provider": "wafer", "input_tokens": 1000, "output_tokens": 107, "cost_usd": 0.0005,
            "reserved_usd": 0.001, "charged_upper_usd": 0.0005}


def drive(total, *, bound=120, files=None, writes=None, step=1.0, emit=None, row=None):
    """Forwards up to `total` requests, one every `step` seconds, as the runner's loop does: a state's `writes[n]` is in the files when request `n`
    arrives, every request but a stopped pass's last one settles, and the loop sends no request after the stop. Returns `(state, requests sent)`."""
    clock, files = Clock(), files if files is not None else Files()
    state = AttemptState(DIGEST, emit, idle_bound=bound, check=files, clock=clock)
    n = 0
    for n in range(1, total + 1):
        clock.now += step
        if writes and n in writes:
            files.state = writes[n]
        state.receive_broker(request(n, **(row(n) if row else {})))
        if state.no_progress:
            break
        state.receive_broker(outcome(n))
    state.files = files
    return state, n


def test_7_the_bound_is_60_up_to_2000_characters_120_up_to_60000_and_grows_with_a_larger_note():
    # SPEC-104 C9.2 (AC-35): the older 120 now holds only above 2,000 characters; 374, 499 and 603 characters are 60.
    assert [runner.idle_bound_for(c) for c in (0, 374, 499, 603, 2000)] == [60] * 5
    assert [runner.idle_bound_for(c) for c in (2001, 2537, 3226, 52_278, 60_000)] == [120] * 5
    assert [runner.idle_bound_for(c) for c in (60_001, 62_632)] == [121, 126]
    assert (pins.IDLE_MIN, pins.IDLE_CHARS, pins.ANSWER_CHECK_SECONDS, pins.ANSWER_CHECK_TIMEOUT) == (120, 500, 10, 5)


def test_7_the_chat_case_171_requests_with_no_file_ever_is_stopped_at_the_120th_and_no_121st_is_forwarded():
    sent = []
    state, n = drive(171, emit=lambda kind, **f: sent.append((kind, f)), row=lambda n: {"tool": "bash", "calls": 1, "sig": n})
    assert n == 120 and state.no_progress
    stop = [f for kind, f in sent if kind == "no_progress"]
    assert stop == [dict(requests=120, idle=120, idle_bound=120, answer_states=0, checks=state.checks, checks_failed=0)]
    result = state.result(returncode=1, exited=False, keep_parts=True, collect="empty", seconds=600.0)
    assert (result.outcome, result.reason, result.stop_kind, result.collect) == ("failed", "harness_no_progress", "no_progress", "empty")
    assert (result.idle_max, result.idle_bound, result.answer_states, result.checks_failed) == (120, 120, 0, 0) and len(result.requests) == 120


def test_7_the_button_case_187_requests_in_a_two_turn_cycle_is_stopped_at_the_120th_and_a_review_keeps_nothing():
    state, n = drive(187, row=lambda n: {"repeats": 2, "period": 2} if n > 2 else {})
    assert n == 120
    result = state.result(returncode=1, exited=False, keep_parts=False, collect="-", seconds=600.0)
    assert (result.outcome, result.reason, result.stop_kind, result.parts, result.answer) == ("failed", "harness_no_progress", "no_progress", None, None)


def test_7_a_draft_that_writes_at_request_3_then_forwards_200_more_stops_at_123_and_is_published_with_its_part():
    files = Files()
    state, n = drive(203, files=files, writes={3: written("a")}, step=10.0)
    assert n == 123 and state.idle == 120 and state.seen == {written("a")}
    state.receive_worker({"carrier_parts": [b64(p) for p in TWO], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    result = state.result(returncode=1, exited=False, keep_parts=True, collect="ok", seconds=600.0)
    assert (result.outcome, result.reason, result.bound_reason, result.stop_kind, result.answer_states) == (
        "answered", None, "harness_no_progress", "no_progress", 1)
    assert len(result.parts) == 2


def test_7_a_delete_followed_by_a_write_of_a_state_seen_before_is_not_progress():
    files = Files()
    state, n = drive(300, files=files, writes={3: written("a"), 40: None, 60: written("a")}, step=10.0)
    assert n == 123 and state.seen == {written("a")}


def test_7_a_changed_file_is_a_new_state_and_deleting_all_of_them_is_not_progress():
    state, n = drive(400, writes={3: written("a"), 50: written("a", size=11), 60: None}, step=10.0)
    assert n == 170 and len(state.seen) == 2                                       # the second state at 50 resets the count: 50 + 120


def test_7_a_new_state_at_request_119_starts_idle_again_from_0():
    state, n = drive(400, writes={119: written("late")})
    assert n == 240 and state.seen == {written("late")} and state.idle_max == 120


def test_7_a_state_of_no_file_is_never_progress():
    assert drive(300, writes={5: (0, 0, "")})[1] == 120


# ---- AC-8 -------------------------------------------------------------------------------------------------------------------------

def test_8_on_a_large_note_a_pass_of_125_requests_without_a_state_that_then_writes_ends_by_itself():
    bound = runner.idle_bound_for(62_632)
    state, n = drive(125, bound=bound)
    assert n == 125 and not state.no_progress and state.idle_max == 125 < bound
    state.files.state = written("late")
    result = state.result(returncode=0, exited=True, seconds=300.0)
    assert result.stop_kind is None and (result.idle_max, result.idle_bound) == (125, 126)


def test_8_a_pass_of_77_requests_that_writes_at_its_70th_ends_by_itself():
    state, n = drive(77, bound=runner.idle_bound_for(62_632), writes={70: written("a")})
    assert n == 77 and not state.no_progress and state.idle_max == 70 and state.seen == {written("a")}


def test_8_a_pass_that_writes_a_new_state_every_50_requests_runs_past_120():
    state, n = drive(500, writes={k: written(f"s{k}") for k in range(50, 500, 50)})
    assert n == 500 and not state.no_progress and state.idle_max < 120


def test_8_a_pass_of_113_requests_that_writes_only_at_its_last_ends_by_itself():
    state, n = drive(113, writes={113: written("last")})
    assert n == 113 and not state.no_progress and state.idle_max == 113 and state.seen == set()      # no check came after the write: the host's export judges it


def test_8_a_pass_with_no_bound_is_never_stopped_and_asks_nothing():
    state, n = drive(500, bound=None, step=20.0)
    assert n == 500 and not state.no_progress and state.files.calls == 0 and state.idle_max == 500
    result = state.result(returncode=0, exited=True)
    assert (result.idle_bound, result.checks) == (None, 0)


def test_8_no_check_is_made_after_the_loop_ends():
    state, _ = drive(150, writes={3: written("a")}, step=10.0)
    calls = state.files.calls
    state.check = None                                                             # what `run_attempt` does when its loop ends
    for n in range(1000, 1010):
        state.receive_broker(request(n))
    assert state.files.calls == calls


# ---- AC-10: checks that fail -------------------------------------------------------------------------------------------------------

def test_10_a_pass_whose_checks_all_fail_is_never_stopped_by_the_bound_and_counts_them():
    files = Files(fails=lambda number: True)
    state, n = drive(300, files=files)
    assert n == 300 and not state.no_progress
    assert state.checks == state.checks_failed == files.calls and state.checks_failed > 120      # from the 120th request, a check at every row
    result = state.result(returncode=0, exited=True)
    assert (result.checks, result.checks_failed, result.stop_kind) == (state.checks, state.checks, None)


def test_10_one_success_after_failures_that_sees_no_progress_stops_the_pass():
    files = Files(fails=lambda number: number <= 25)                              # 12 periodic checks and then every row from the 120th fail
    state, n = drive(300, files=files)
    assert state.no_progress and n == 120 + 14 and state.checks == 26                # calls 1 to 11 by the clock, then one at every row from the 120th
    assert state.checks_failed == 25


def test_10_a_failed_check_is_asked_again_at_the_next_row_only_when_idle_is_at_the_bound():
    files = Files(fails=lambda number: True)
    state, _ = drive(119, files=files)
    assert state.checks == 11                                                      # every 10 s, the clock's: the rows 10, 20 ... 110


@pytest.mark.parametrize("output", [
    b"", b"\n", b'{"files":1,"bytes":5,"digest":"' + b"a" * 64 + b'"}\n{"files":1,"bytes":5,"digest":"' + b"a" * 64 + b'"}\n',
    b'{"files":1,"bytes":5,"digest":"' + b"a" * 5000 + b'"}\n', b"not json\n", b"[1]\n", b'{"files":1,"bytes":5}\n',
    b'{"files":1,"bytes":5,"digest":"' + b"a" * 64 + b'","name":"x"}\n', b'{"files":"1","bytes":5,"digest":"' + b"a" * 64 + b'"}\n',
    b'{"files":true,"bytes":5,"digest":"' + b"a" * 64 + b'"}\n', b'{"files":17,"bytes":5,"digest":"' + b"a" * 64 + b'"}\n',
    b'{"files":-1,"bytes":5,"digest":"' + b"a" * 64 + b'"}\n', b'{"files":1,"bytes":-5,"digest":"' + b"a" * 64 + b'"}\n',
    b'{"files":1,"bytes":5,"digest":"' + b"A" * 64 + b'"}\n', b'{"files":1,"bytes":5,"digest":"abc"}\n', b'{"files":1,"bytes":5,"digest":7}\n',
    b'{"files":1,"files":2,"bytes":5,"digest":"' + b"a" * 64 + b'"}\n', b'{"files":NaN,"bytes":5,"digest":"' + b"a" * 64 + b'"}\n'])
def test_10_an_output_that_is_not_the_one_line_of_the_three_fields_is_a_failed_check(output):
    assert runner.parse_answer_state(output) is None


def test_10_the_one_good_line_is_a_state_and_a_state_of_no_file_is_empty():
    line = b'{"files":2,"bytes":9,"digest":"' + b"a" * 64 + b'"}\n'
    assert runner.parse_answer_state(line) == (2, 9, "a" * 64) and runner.parse_answer_state(line.rstrip()) == (2, 9, "a" * 64)
    assert runner.parse_answer_state(b'{"files":0,"bytes":0,"digest":"' + b"b" * 64 + b'"}\n') == (0, 0, "")


def test_10_a_check_that_times_out_or_exits_with_an_error_is_failed(monkeypatch):
    def timing_out(*args, **kwargs):
        assert kwargs["timeout"] == pins.ANSWER_CHECK_TIMEOUT and args[0][:4] == ["docker", "exec", "--user", "1000:1000"]
        raise subprocess.TimeoutExpired("docker", 5)
    monkeypatch.setattr(runner.subprocess, "run", timing_out)
    assert runner.answer_state("docker", "worker") is None
    good_line = b'{"files":1,"bytes":2,"digest":"' + b"c" * 64 + b'"}\n'
    for code, expected in ((0, (1, 2, "c" * 64)), (1, None)):
        monkeypatch.setattr(runner.subprocess, "run", lambda *a, code=code, **k: types.SimpleNamespace(returncode=code, stdout=good_line, stderr=b""))   # the check captures standard error since T-389
        assert runner.answer_state("docker", "worker") == expected
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no docker")))
    assert runner.answer_state("docker", "worker") is None


def test_10_a_check_never_waits_past_the_pass_time_bound(monkeypatch):
    seen = []
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: seen.append(k["timeout"]) or types.SimpleNamespace(returncode=1, stdout=b"", stderr=b""))
    monkeypatch.setattr(runner.time, "monotonic", lambda: 100.0)
    assert runner._check_in_time("docker", "worker", 100.5) is None and seen == []          # under a second left: no check is made
    assert runner._check_in_time("docker", "worker", 90.0) is None and seen == []           # past the bound: none either
    assert runner._check_in_time("docker", "worker", 102.5) is None and seen == [2.5]       # the check waits only what is left
    assert runner._check_in_time("docker", "worker", 200.0) is None and seen == [2.5, pins.ANSWER_CHECK_TIMEOUT]


def test_10_a_stuck_check_dies_by_its_own_alarm_and_prints_nothing(tmp_path):
    assert runner.ANSWER_STATE.startswith(f"import signal\nsignal.alarm({pins.ANSWER_CHECK_TIMEOUT - 1})")
    stuck = runner.ANSWER_STATE.replace(f"signal.alarm({pins.ANSWER_CHECK_TIMEOUT - 1})", "signal.alarm(1)").replace(
        "limit =", "import time\ntime.sleep(30)\nlimit =", 1)
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-I", "-c", stuck, str(tmp_path)], capture_output=True, timeout=20)
    assert done.returncode != 0 and done.stdout == b"" and time.monotonic() - started < 10


# ---- AC-10: the check script on a folder -----------------------------------------------------------------------------------------

def scratch_state(folder):
    done = subprocess.run([sys.executable, "-I", "-c", runner.ANSWER_STATE, str(folder)], capture_output=True, timeout=30)
    assert done.returncode == 0 and done.stderr == b""
    return done.stdout, runner.parse_answer_state(done.stdout)


def digest_of(*files):
    """What the script's digest is: the sorted `name size sha256` lines, joined by newlines."""
    return sha("\n".join(sorted(f"{name} {len(data)} {hashlib.sha256(data).hexdigest()}" for name, data in files)))


def test_10_the_script_holds_the_state_of_answer_json_alone_when_it_exists_and_the_parts_do_not_count(tmp_path):
    (tmp_path / "answer.json").write_bytes(b"{}")
    (tmp_path / "answer.part1.json").write_bytes(b"[1]")
    raw, state = scratch_state(tmp_path)
    assert state == (1, 2, digest_of(("answer.json", b"{}")))
    assert set(json.loads(raw)) == {"files", "bytes", "digest"} and b"answer" not in raw


def test_10_parts_1_2_and_4_count_as_parts_1_and_2(tmp_path):
    for number in (1, 2, 4):
        (tmp_path / f"answer.part{number}.json").write_bytes(b"x" * number)
    assert scratch_state(tmp_path)[1] == (2, 3, digest_of(("answer.part1.json", b"x"), ("answer.part2.json", b"xx")))


def test_10_an_empty_answer_json_is_a_state_and_a_folder_with_no_answer_is_empty(tmp_path):
    (tmp_path / "answer.json").write_bytes(b"")
    assert scratch_state(tmp_path)[1] == (1, 0, digest_of(("answer.json", b"")))
    (tmp_path / "answer.json").unlink()
    (tmp_path / "other.json").write_bytes(b"{}")
    assert scratch_state(tmp_path)[1] == (0, 0, "")


def test_10_a_link_at_an_answer_name_and_a_directory_named_like_a_part_are_not_read_and_not_counted(tmp_path):
    real = tmp_path / "elsewhere.txt"
    real.write_bytes(b"secret")
    (tmp_path / "answer.json").symlink_to(real)
    (tmp_path / "answer.part1.json").mkdir()
    assert scratch_state(tmp_path)[1] == (0, 0, "")
    (tmp_path / "answer.part1.json").rmdir()
    (tmp_path / "answer.part1.json").write_bytes(b"1")
    (tmp_path / "answer.part2.json").symlink_to(real)
    assert scratch_state(tmp_path)[1] == (1, 1, digest_of(("answer.part1.json", b"1")))


def test_10_the_state_changes_with_a_file_s_content_and_not_with_its_time(tmp_path):
    (tmp_path / "answer.part1.json").write_bytes(b"one")
    first = scratch_state(tmp_path)[1]
    (tmp_path / "answer.part1.json").write_bytes(b"two")
    second = scratch_state(tmp_path)[1]
    (tmp_path / "answer.part1.json").write_bytes(b"one")
    assert first != second and scratch_state(tmp_path)[1] == first


def test_10_the_parts_stop_at_16(tmp_path):
    for number in range(1, 20):
        (tmp_path / f"answer.part{number}.json").write_bytes(b"x")
    assert scratch_state(tmp_path)[1][0] == pins.ANSWER_PARTS


# ---- AC-9 and the log, through the route ------------------------------------------------------------------------------------------

def idle_pass(parts=(), *, writes=None, step=10.0, in_flight=None):
    """A fake runner's step: the real `AttemptState` driven as the loop drives it, with the spec's emitter and bound; a draft that stopped has its
    export collected (`parts`, or nothing), a review keeps nothing."""
    def run(spec):
        files = Files()
        state, n = drive_with(spec, files, writes, step)
        if parts:
            state.receive_worker({"carrier_parts": [b64(p) for p in parts], "bundle_sha256": DIGEST, "bundle_bytes": 1})
        return state.result(returncode=1, exited=False, keep_parts=spec.keep_parts, seconds=600.0,
                            collect=("ok" if parts else "empty") if spec.keep_parts else "-")
    return run


def drive_with(spec, files, writes, step):
    clock = Clock()
    state = AttemptState(DIGEST, spec.emit, idle_bound=spec.idle_bound, check=files, clock=clock)
    for n in range(1, 400):
        clock.now += step
        if writes and n in writes:
            files.state = writes[n]
        state.receive_broker(request(n, tool="bash", calls=1, sig=n))
        if state.no_progress:
            return state, n
        state.receive_broker(outcome(n))
    raise AssertionError("the pass was never stopped")


def test_7_the_route_gives_each_pass_the_bound_of_its_note_s_size(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(good()), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    chars = [int(e["source_chars"]) for e in events(err, "HARNESS_PASS_STARTED")]
    assert len(chars) == 2 and chars[0] == chars[1] and chars[0] > 0
    bound = pins.IDLE_SMALL if chars[0] <= pins.IDLE_SMALL_CHARS else max(120, math.ceil(chars[0] / 500))     # C9.2: the note of the stand is short
    assert [spec.idle_bound for spec in script.specs] == [bound] * 2 and bound in (60, 120)


def test_9_a_stopped_draft_whose_collected_export_passes_the_check_is_published_described_with_bound_no_progress(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(idle_pass(TWO, writes={3: written("a")}), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["outcome"], end["reason"], end["bound"], end["kept_parts"], end["collect"]) == ("described", "-", "no_progress", "2", "ok")
    assert (end["requests"], end["idle_max"], end["idle_bound"], end["answer_states"]) == ("123", "120", "120", "1")
    assert int(end["checks"]) >= 3 and end["checks_failed"] == "0"
    stopped = events(err, "HARNESS_NO_PROGRESS_STOPPED")
    assert len(stopped) == 1 and (stopped[0]["requests"], stopped[0]["idle"], stopped[0]["idle_bound"], stopped[0]["answer_states"]) == (
        "123", "120", "120", "1")
    assert all(int(stopped[0][k]) >= 0 for k in ("checks", "checks_failed")) and decided(err)[0]["published"] == "1"
    assert script.specs[0].keep_parts and script.specs[0].idle_bound == 120 and not script.specs[1].keep_parts


def test_9_the_stop_is_logged_before_the_pass_ends_and_each_request_line_says_its_idle(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(idle_pass(TWO, writes={3: written("a")}), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    names = re.findall(r"\]\[(HARNESS_(?:NO_PROGRESS_STOPPED|PASS_ENDED|MODEL_REQUEST))\]", err)
    first = names.index("HARNESS_PASS_ENDED")
    assert names[:first] == ["HARNESS_MODEL_REQUEST"] * 123 + ["HARNESS_NO_PROGRESS_STOPPED"]
    requests = events(err, "HARNESS_MODEL_REQUEST")[:123]
    assert (requests[0]["tool"], requests[0]["calls"], requests[0]["sig"]) == ("bash", "1", "1")
    assert [r["idle"] for r in requests[:5]] == ["1", "2", "3", "1", "2"] and requests[-1]["idle"] == "120"


def test_9_a_stopped_draft_with_nothing_collected_and_a_stopped_review_end_no_output_and_the_passes_go_on(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(idle_pass([]), idle_pass([]), idle_pass([]))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    ends = events(err, "HARNESS_PASS_ENDED")
    assert [(e["outcome"], e["reason"], e["bound"], e["collect"]) for e in ends] == [("no_output", "harness_no_progress", "no_progress", "empty")] * 3
    assert len(script.specs) == 3 and all(spec.keep_parts for spec in script.specs)       # no kept answer: each next pass is a draft again
    assert decided(err)[0]["reason"] == "harness_no_progress" and decided(err)[0]["published"] == "0"
    assert code == 7 and "reason=harness_no_progress" in err


def test_9_a_stopped_review_ends_no_output_and_the_next_pass_runs(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(good()), idle_pass(TWO), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    ends = events(err, "HARNESS_PASS_ENDED")
    assert [(e["outcome"], e["reason"]) for e in ends] == [("described", "-"), ("no_output", "harness_no_progress"), ("unchanged", "-")]
    assert ends[1]["bound"] == "no_progress" and ends[1]["collect"] == "-" and ends[1]["kept_parts"] == "0" and not script.specs[1].keep_parts
    assert len(script.specs) == 3 and decided(err)[0]["published"] == "1"


def test_9_the_request_in_flight_at_the_stop_stays_booked_at_its_reservation_without_an_outcome():
    state, n = drive(300, row=lambda n: {"charged_upper_usd": 0.06} if n == 120 else {})
    assert n == 120
    result = state.result(returncode=1, exited=False, keep_parts=True, collect="empty", seconds=600.0)
    assert result.ceiling_usd == pytest.approx(0.06) and result.charged == pytest.approx(119 * 0.0005 + 0.06) and not result.rows_lost
    assert result.requests[-1]["cost"] is None and result.requests[-1]["status"] is None


def test_9_a_cap_row_that_came_first_keeps_its_own_reason():
    state, _ = drive(60)
    state.receive_broker({"event": "stop", "reason": "repeat", "repeats": 8, "period": 1, "tool": "bash", "calls": 1})
    state.no_progress = True
    assert state.result(returncode=1, exited=False).reason == "harness_repeat"


# ---- AC-10 and the log: nothing of the scratch -------------------------------------------------------------------------------------

def test_10_no_file_name_content_or_digest_of_the_scratch_reaches_any_line(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    secret = (2, 777, sha(MARKER))

    def run(spec):
        files = Files()
        files.state = secret
        state, n = drive_with(spec, files, {50: (2, 888, sha(MARKER + "2"))}, 10.0)
        return state.result(returncode=1, exited=False, keep_parts=spec.keep_parts, seconds=600.0, collect="empty" if spec.keep_parts else "-")
    code, out, err = process(lake, data, capsys, monkeypatch, Steps(run, run, run), CIDS[0], cap="1.0")
    assert "HARNESS_NO_PROGRESS_STOPPED" in err
    for needle in (sha(MARKER), sha(MARKER + "2"), MARKER):
        assert needle not in err, needle
    ours = [l for l in err.splitlines() if any(f"[{name}]" in l for name in ("HARNESS_NO_PROGRESS_STOPPED", "HARNESS_MODEL_REQUEST", "HARNESS_PASS_ENDED"))]
    assert ours and not any("answer." in l for l in ours)


def test_10_a_pass_that_ran_no_worker_says_dashes_for_every_idle_field(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, monkeypatch, Steps(reviewed(good()), reviewed(items(changed=False))), CIDS[0], cap="1.0")
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["idle_max"], end["idle_bound"], end["answer_states"], end["checks"], end["checks_failed"]) == ("-",) * 5


def test_c_the_new_events_and_fields_are_written_by_the_route(capsys):
    route = types.SimpleNamespace()
    HarnessRoute._emit(route, "run1", "extract", 2, "no_progress", requests=120, idle=120, idle_bound=120, answer_states=0, checks=12, checks_failed=1)
    line = [l for l in capsys.readouterr().err.splitlines() if "HARNESS_NO_PROGRESS_STOPPED" in l][0]
    assert line.endswith("stage=extract pass=2 requests=120 idle=120 idle_bound=120 answer_states=0 checks=12 checks_failed=1")
    assert "[IMP:8]" in line and runner.CAP_REASONS.get("no_progress") is None and "harness_no_progress" not in runner.INFRASTRUCTURE


def test_c_the_bound_s_constants_are_in_no_digest(monkeypatch):
    before = passes.passes_digest()
    for name, value in (("IDLE_MIN", 5), ("IDLE_CHARS", 7), ("IDLE_SMALL", 9), ("IDLE_SMALL_CHARS", 11), ("WRITE_REPEAT_LIMIT", 5), ("ANSWER_CHECK_SECONDS", 1), ("ANSWER_CHECK_TIMEOUT", 1)):
        monkeypatch.setattr(pins, name, value)
    assert passes.passes_digest() == before
