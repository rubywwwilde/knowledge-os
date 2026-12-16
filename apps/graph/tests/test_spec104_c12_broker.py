"""SPEC-104 C12, AC-41 to AC-43 (T-151): a reply cut at the output cap is never handed to the worker. The broker in-process on a unix socket and a
fake upstream on loopback (`c12_support`); no network, no key. `KEEPALIVE_SECONDS` and the wait step are scaled down by the tests that wait, the
ratios kept (25 s of upstream silence against a 10 s keepalive is 1.0 s against 0.4 s)."""

import base64
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from c12_support import (CAP, RUNAWAY, CutStand, cut_reply, dsh_reads, error_event, noncut_reply, refusal, short_reply, turn_request)

from kos_graph.harness import broker

FIXTURE = Path(__file__).parent / "fixtures" / "c12-noncut-stream.json"


@pytest.fixture
def made(monkeypatch):
    stands = []
    monkeypatch.setattr(broker, "KEEPALIVE_SECONDS", 0.4, raising=False)
    monkeypatch.setattr(broker, "WAIT_STEP", 0.05, raising=False)

    def build(replies, **more):
        stands.append(CutStand(monkeypatch, replies, **more))
        return stands[-1]
    yield build
    for stand in stands:
        stand.stop()


def pair(stand):
    """The two requests the upstream got, as `(first raw, second raw)`."""
    assert len(stand.upstream.raw) == 2, [r[:60] for r in stand.upstream.raw]
    return stand.upstream.raw


def kinds(stand, *names):
    return [r for r in stand.rows if r["event"] in names]


# ---- AC-41 (a), (b): the cut reply is withheld, the request asked again once with B's sampling, the retry's reply written whole

@pytest.mark.parametrize("go", [False, True], ids=["defaults", "declared_recipient"])
def test_a_cut_reply_is_withheld_the_request_is_asked_again_once_with_bs_sampling_and_the_retrys_reply_is_written_whole(made, go):
    stand = made([cut_reply(), short_reply()], go=go).start()
    reply = stand.post(turn_request())
    first, second = pair(stand)
    assert re.subn(rb'"temperature":0(?=[,}])', b'"temperature":1.0,"top_p":0.95', first) == (second, 1)     # byte for byte but these two
    assert reply.status == 200 and reply.headers["content-type"] == "text/event-stream"
    assert all(c == b": keepalive\n" for c in reply.comments)
    starts = [e for e in reply.events() if e["type"] == "message_start"]
    assert len(starts) == 1 and reply.events()[-1]["type"] == "message_stop"
    assert b"max_tokens" not in reply.body and RUNAWAY.encode() not in reply.body and b"toolu_cut" not in reply.body
    assert any(e.get("delta", {}).get("stop_reason") == "tool_use" for e in reply.events())
    rows = kinds(stand, "request", "outcome", "stop", "denied")
    assert [(r["event"], r["request"]) for r in rows] == [("request", 1), ("outcome", 1), ("request", 2), ("outcome", 2)]
    one, out1, two, out2 = rows
    assert one["retry_of"] == "-" and (two["retry_of"], two["temperature"], two["top_p"]) == (1, 100, 95)
    assert (out1["finish"], out1["withheld"], out1["delivered"]) == ("max_tokens", "retry", "-")
    assert (out2["withheld"], out2["delivered"], out2["finish"]) == ("-", "ok", "tool_use")
    for name in ("tool", "calls", "sig", "asked", "repeats", "period", "write_repeats_seen", "max_output", "thinking"):
        assert two[name] == one[name], name
    assert two["tool"] == "bash" and isinstance(two["sig"], int)
    assert out1["cost_usd"] == 0.0102 and out2["cost_usd"] == 0.0021
    assert stand.budget.settled == pytest.approx(0.0102 + 0.0021) and stand.budget.charged == pytest.approx(stand.budget.settled)
    assert isinstance(out1["held_seconds"], float) and RUNAWAY not in json.dumps(stand.rows)


def test_an_outcome_row_is_written_before_the_retrys_request_row_and_each_request_is_booked_once(made):
    stand = made([cut_reply(), short_reply()]).start()
    stand.post(turn_request())
    order = [(r["event"], r["request"]) for r in kinds(stand, "request", "outcome")]
    assert order.index(("outcome", 1)) < order.index(("request", 2)) and len(order) == 4
    assert stand.budget.requests == 2


# ---- AC-41 (c) and AC-43: with no cut, the same data lines, the same status line and headers but Date; only comment lines are added

@pytest.mark.parametrize("sampling", [None,
                                      {"temperature": 100, "top_p": 95, "thinking_budget": None, "max_output": 16384},
                                      {"temperature": 100, "top_p": 95, "thinking_budget": 8192, "max_output": 32768}], ids=["defaults", "B", "C"])
def test_a_stream_that_is_not_cut_reaches_the_worker_as_the_same_data_lines_with_one_upstream_request(made, sampling):
    golden = json.loads(FIXTURE.read_text())
    stand = made([noncut_reply()]).start(sampling=sampling)
    reply = stand.post(turn_request())
    assert reply.data == base64.b64decode(golden["body_b64"])
    assert reply.status == golden["status"] and reply.headers["content-type"] == golden["content_type"]
    assert reply.headers["server"] == BaseHTTPRequestHandler.server_version + " " + BaseHTTPRequestHandler.sys_version
    assert set(reply.headers) == {"server", "date", "content-type"} and all(c == b": keepalive\n" for c in reply.comments)
    assert len(stand.upstream.raw) == 1
    outcome = stand.rows_of("outcome")[0]
    assert (outcome["withheld"], outcome["delivered"], outcome["finish"]) == ("-", "ok", "tool_use")
    assert stand.rows_of("request")[0]["retry_of"] == "-"


# ---- AC-41 (d): the retry keeps the cap and the thinking settings

def test_a_cut_at_a_cap_of_32768_is_asked_again_at_32768_and_only_temperature_and_top_p_differ(made):
    stand = made([cut_reply(), short_reply()]).start(sampling={"temperature": 0, "top_p": None, "thinking_budget": None, "max_output": 32768})
    stand.post(turn_request())
    first, second = [json.loads(raw) for raw in pair(stand)]
    assert first["max_tokens"] == second["max_tokens"] == 32768 and first["thinking"] == second["thinking"] == {"type": "disabled"}
    assert {k for k in second if first.get(k) != second[k]} == {"temperature", "top_p"} and (second["temperature"], second["top_p"]) == (1.0, 0.95)
    assert stand.rows_of("request")[1]["max_output"] == 32768


def test_a_cut_with_thinking_on_is_asked_again_with_thinking_on_its_budget_and_the_cap(made):
    stand = made([cut_reply(), short_reply()]).start(sampling={"temperature": 100, "top_p": 95, "thinking_budget": 8192, "max_output": 32768})
    stand.post(turn_request())
    first, second = pair(stand)
    assert first == second                                                    # B's values are already C's: the same body
    assert json.loads(second)["thinking"] == {"type": "enabled", "budget_tokens": 8192} and json.loads(second)["max_tokens"] == 32768


def test_any_other_temperature_or_top_p_the_user_set_is_replaced_by_bs_for_the_retry_only(made):
    stand = made([cut_reply(), short_reply()]).start(sampling={"temperature": 30, "top_p": 50, "thinking_budget": None, "max_output": 16384})
    stand.post(turn_request())
    first, second = [json.loads(raw) for raw in pair(stand)]
    assert (first["temperature"], first["top_p"]) == (0.3, 0.5) and (second["temperature"], second["top_p"]) == (1.0, 0.95)
    assert [r["temperature"] for r in stand.rows_of("request")] == [30, 100]


# ---- AC-41 (e): the worker is kept awake while a reply or the retry is held

def test_the_worker_is_never_silent_for_more_than_a_keepalive_while_the_upstream_is_silent(made):
    slow = 1.0      # 25 s against a keepalive of 10 s, scaled
    stand = made([cut_reply(gaps={2: slow}), short_reply(status_delay=slow, gaps={3: slow})]).start()
    reply = stand.post(turn_request())
    assert reply.status == 200 and len(reply.comments) >= 5
    assert reply.max_gap() <= broker.KEEPALIVE_SECONDS + 0.4, reply.max_gap()
    assert all(c == b": keepalive\n" for c in reply.comments)
    # no comment line fell inside a line of the reply: without the comments the stream is exactly the second reply's
    expected = b"".join(f"event: {e['type']}\n".encode() + b"data: " + broker._json(e) + b"\n\n" for e in short_reply()["events"])
    assert reply.data == expected
    for row in stand.rows_of("outcome"):
        assert row["held_seconds"] >= slow


def test_a_comment_line_is_written_every_keepalive_while_the_retry_waits_for_its_reservation(made, monkeypatch):
    monkeypatch.setattr(broker, "WAIT_STEP", 0.05, raising=False)
    stand = made([cut_reply(cost=0.004, gaps={0: 0.5}), short_reply(status_delay=3.0, cost=0.002), short_reply()])
    size = len(broker._json(broker._generation_request(turn_request(), stand.recipient)))
    upper = broker.Budget.upper_for(size, 5000)
    stand.start(broker.Budget(0.004 + 1.5 * upper, 80))
    answers = {}
    first = threading.Thread(target=lambda: answers.update(a=stand.post(turn_request(1))))
    first.start()
    time.sleep(0.1)                                                           # the cut request is in flight; the child's request follows it
    second = threading.Thread(target=lambda: answers.update(b=stand.post(turn_request(2))))
    second.start()
    first.join(30)
    second.join(30)
    assert answers["a"].events()[-1]["type"] == "message_stop"
    assert len(answers["a"].comments) >= 6 and answers["a"].max_gap() <= broker.KEEPALIVE_SECONDS + 0.4       # the wait is about 2.5 s: a comment each 0.4 s
    assert not stand.rows_of("denied", reason="budget")                       # it waited for its reservation, and wrote no `denied` row
    rows = [(r["event"], r["request"]) for r in kinds(stand, "request", "outcome")]
    assert rows.index(("outcome", 2)) < rows.index(("request", 3))            # the retry was reserved once the request in flight had settled
    assert len(stand.upstream.raw) == 3


# ---- a worker that went away

def test_a_write_to_a_worker_that_is_gone_ends_the_hold_and_the_outcome_row_says_closed(made):
    stand = made([short_reply(status_delay=0.2, gaps={2: 1.0})]).start()
    stand.post(turn_request(), hold_open=lambda sock: sock.close())
    deadline = time.monotonic() + 10
    while not stand.rows_of("outcome") and time.monotonic() < deadline:
        time.sleep(0.05)
    assert stand.rows_of("outcome")[0]["delivered"] == "closed"


def test_a_cut_reply_whose_worker_is_gone_is_not_asked_again_and_its_outcome_row_says_closed(made):
    """SPEC-104 C12.2: the retry is sent only while the worker's connection is open."""
    stand = made([cut_reply(status_delay=0.2, gaps={3: 2.0}), short_reply()]).start()
    stand.post(turn_request(), hold_open=lambda sock: sock.close())
    deadline = time.monotonic() + 10
    while not stand.rows_of("outcome") and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.5)
    outcomes = stand.rows_of("outcome")
    assert len(stand.upstream.raw) == 1 and len(outcomes) == 1 and not stand.rows_of("stop")
    assert (outcomes[0]["finish"], outcomes[0]["withheld"], outcomes[0]["delivered"]) == ("max_tokens", "retry", "closed")


def test_a_worker_that_left_less_than_a_keepalive_before_the_cut_is_found_by_the_probe_and_the_retry_is_not_sent(made, monkeypatch):
    """SPEC-104 C12.2: nothing but a write at the decision can tell here: the writer thread's own keepalive is 30 s away."""
    monkeypatch.setattr(broker, "KEEPALIVE_SECONDS", 30.0)
    stand = made([cut_reply(status_delay=0.1, gaps={3: 0.5}), short_reply()]).start()
    stand.post(turn_request(), hold_open=lambda sock: sock.close())
    deadline = time.monotonic() + 10
    while not stand.rows_of("outcome") and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.3)
    outcomes = stand.rows_of("outcome")
    assert len(stand.upstream.raw) == 1 and len(outcomes) == 1 and not stand.rows_of("stop") and len(stand.rows_of("request")) == 1
    assert (outcomes[0]["withheld"], outcomes[0]["delivered"]) == ("retry", "closed")


def test_a_cut_reply_whose_stream_then_broke_is_still_a_cut_and_never_written(made):
    stand = made([cut_reply(tail=b"data: {broken\n"), short_reply()]).start()
    reply = stand.post(turn_request())
    assert len(stand.upstream.raw) == 2 and b"toolu_cut" not in reply.body and RUNAWAY.encode() not in reply.body
    assert reply.events()[-1]["type"] == "message_stop" and not stand.rows_of("denied")


def test_a_cut_reply_from_a_provider_the_pin_denies_logs_the_denied_row_is_withheld_and_is_not_asked_again(made):
    stand = made([cut_reply(last_provider="intruder"), short_reply()]).start()      # a provider the pin denies, named by the last event
    reply = stand.post(turn_request())
    assert len(stand.upstream.raw) == 1 and RUNAWAY.encode() not in reply.body
    assert stand.rows_of("denied", reason="provider", status=502) and error_event(reply)[:2] == ("error", "api_error")
    assert [r["withheld"] for r in stand.rows_of("outcome")] == ["denied_provider"] and not stand.rows_of("stop")


# ---- AC-42 (1), (2): a second cut stops the pass at once with its reason; the retry's refusals reach dsh as named error events

def test_a_second_cut_stops_the_pass_with_reply_cut_and_the_worker_reads_one_named_error_event(made):
    stand = made([cut_reply(), cut_reply()]).start()
    reply = stand.post(turn_request())
    assert error_event(reply) == ("error", "invalid_request_error", "reply_cut")
    assert dsh_reads(reply) == {"code": "INVALID_REQUEST", "message_starts": 0, "comments": len(reply.comments)}
    assert RUNAWAY.encode() not in reply.body and b"max_tokens" not in reply.body
    rows = kinds(stand, "request", "outcome", "stop", "denied")
    assert [(r["event"], r["request"]) for r in rows[:4]] == [("request", 1), ("outcome", 1), ("request", 2), ("outcome", 2)]
    assert (rows[1]["withheld"], rows[1]["delivered"]) == ("retry", "-") and (rows[3]["withheld"], rows[3]["delivered"]) == ("stop", "ok")
    stops = stand.rows_of("stop")
    assert len(stops) == 1 and stops[0] == {"event": "stop", "reason": "reply_cut", "request": 2, "cuts": 2} and rows[4] is stops[0]
    later = stand.post(turn_request(5))
    assert later.status == 400 and b"reply_cut" in later.body and len(stand.upstream.raw) == 2
    assert stand.rows_of("denied", reason="reply_cut") and len(stand.rows_of("stop")) == 1


def test_a_cut_then_a_reply_that_is_not_cut_then_a_cut_asks_again_once_and_the_later_cut_stops_the_pass(made):
    stand = made([cut_reply(), short_reply(), cut_reply()]).start()
    one = stand.post(turn_request(1))
    assert one.events()[-1]["type"] == "message_stop" and dsh_reads(one)["code"] is None
    two = stand.post(turn_request(2))
    assert error_event(two) == ("error", "invalid_request_error", "reply_cut")
    assert [r["retry_of"] for r in stand.rows_of("request")] == ["-", 1, "-"] and len(stand.upstream.raw) == 3
    assert stand.rows_of("outcome")[2]["withheld"] == "stop" and stand.rows_of("stop")[0]["cuts"] == 2


def test_a_cut_of_a_child_request_in_flight_when_the_first_cut_settles_is_the_passes_second_and_stops_it(made):
    stand = made([cut_reply(gaps={0: 0.3}), cut_reply(gaps={0: 1.2}), short_reply()]).start()
    answers = {}
    lead = threading.Thread(target=lambda: answers.update(lead=stand.post(turn_request(1))))
    lead.start()
    time.sleep(0.1)
    child = threading.Thread(target=lambda: answers.update(child=stand.post(turn_request(2))))
    child.start()
    lead.join(30)
    child.join(30)
    assert answers["lead"].events()[-1]["type"] == "message_stop"             # the lead's retry was asked once and answered
    assert error_event(answers["child"]) == ("error", "invalid_request_error", "reply_cut")
    assert len(stand.upstream.raw) == 3 and len(stand.rows_of("stop", reason="reply_cut")) == 1
    assert sorted(r["withheld"] for r in stand.rows_of("outcome")) == ["-", "retry", "stop"]


def test_a_retry_that_only_waits_for_requests_in_flight_waits_then_goes_and_one_that_never_fits_ends_the_pass(made):
    stand = made([cut_reply(cost=0.004, gaps={0: 0.5}), short_reply(status_delay=3.0, cost=0.002), short_reply()])
    size = len(broker._json(broker._generation_request(turn_request(), stand.recipient)))
    upper = broker.Budget.upper_for(size, 5000)
    assert broker.Budget(1.0, 80).admits(size, 5000) == "now"
    stand.start(broker.Budget(0.004 + 1.5 * upper, 80))
    answers = {}
    first = threading.Thread(target=lambda: answers.update(a=stand.post(turn_request(1))))
    first.start()
    time.sleep(0.1)
    second = threading.Thread(target=lambda: answers.update(b=stand.post(turn_request(2))))
    second.start()
    time.sleep(1.0)                                                          # the cut settled at 0.5 s; the other request holds its money until 3.1 s
    assert stand.budget.admits(size, 5000) == "wait"
    first.join(30)
    second.join(30)
    assert dsh_reads(answers["a"])["code"] is None and len(stand.upstream.raw) == 3 and not stand.rows_of("denied", reason="budget")


def test_a_retry_the_money_can_never_cover_ends_the_pass_by_the_cap_with_an_invalid_request_event(made):
    stand = made([cut_reply(cost=0.0102), short_reply()]).start(broker.Budget(0.29, 80, share=0.005))
    reply = stand.post(turn_request())
    assert error_event(reply) == ("error", "invalid_request_error", "share") and dsh_reads(reply)["code"] == "INVALID_REQUEST"
    assert stand.rows_of("stop", reason="share") and stand.rows_of("denied", reason="share", permanent=True) and len(stand.upstream.raw) == 1
    assert [r["withheld"] for r in stand.rows_of("outcome")] == ["retry"] and len(stand.rows_of("request")) == 1


@pytest.mark.parametrize("name, go, refused, event, code, rows", [
    ("403", True, refusal(403, b'{"error":{"code":"forbidden"}}'), ("permission_error", "upstream"), "AUTH", {"reason": "provider_refused", "permanent": True}),
    ("402", False, refusal(402, b'{"error":{"code":"insufficient_quota"}}'), ("invalid_request_error", "insufficient_quota"), "QUOTA", None),
    ("context", False, refusal(400, b'{"error":{"message":"context_length_exceeded"}}'), ("invalid_request_error", "context_length_exceeded"),
     "CONTEXT_WINDOW_EXCEEDED", {"reason": "context_length"}),
    ("429", True, refusal(429, b'{"error":{"code":"slow_down"}}', Retry_After="5"), ("rate_limit_error", "rate_limited"), "RATE_LIMIT",
     {"reason": "rate_limited", "permanent": False}),
    ("502", False, refusal(503), ("api_error", "upstream"), "SERVER", None)])
def test_the_retrys_refusals_are_answered_as_in_stream_error_events_dsh_reads_by_their_type(made, name, go, refused, event, code, rows):
    stand = made([cut_reply(), refused], go=go).start()
    reply = stand.post(turn_request())
    assert reply.status == 200 and error_event(reply) == ("error", *event), name
    assert dsh_reads(reply) == {"code": code, "message_starts": 0, "comments": len(reply.comments)}
    assert RUNAWAY.encode() not in reply.body
    if rows is not None:
        assert stand.rows_of("denied", **rows), stand.rows
    outcomes = stand.rows_of("outcome")
    assert [r["request"] for r in outcomes] == [1, 2] and outcomes[0]["withheld"] == "retry"
    assert (outcomes[1]["withheld"], outcomes[1]["status"]) == ("-", refused["status"])
    if name == "402":
        assert outcomes[1]["quota"] is True


def test_the_deadline_while_the_retry_waits_is_a_timeout_event_dsh_does_not_retry(made, monkeypatch):
    monkeypatch.setattr(broker.Budget, "admits", lambda self, size, max_tokens: "wait")      # a request in flight that never settles
    stand = made([cut_reply(), short_reply()]).start()
    stand.server.deadline = time.monotonic() + 1.0
    reply = stand.post(turn_request())
    assert error_event(reply) == ("error", "invalid_request_error", "timeout") and dsh_reads(reply)["code"] == "INVALID_REQUEST"
    assert len(stand.upstream.raw) == 1 and not stand.rows_of("denied")      # the retry was never sent, and nothing was refused


def test_the_retry_is_not_a_request_of_the_worker_so_the_repeat_rules_are_not_run_again(made):
    stand = made([cut_reply(), short_reply()])
    stand.start()
    stand.server.repeats, stand.server.cycles, stand.server.periods = 2, 2, 1          # a rule under which a repeated request would be refused
    stand.post(turn_request())
    one, two = stand.rows_of("request")
    assert (one["repeats"], one["period"]) == (two["repeats"], two["period"]) and one["sig"] == two["sig"] and one["repeats"] >= 1
    assert not stand.rows_of("stop") and len(stand.upstream.raw) == 2


# ---- AC-43: the pins

def test_the_budget_check_that_reserves_and_writes_nothing_answers_now_wait_or_never():
    budget = broker.Budget(0.01, 3, share=0.01)
    upper = broker.Budget.upper_for(1000, 5000)
    assert budget.admits(1000, 5000) == "now" and budget.requests == 0 and budget.charged == 0
    budget.reserve(1000, 5000)
    assert budget.admits(1000, 5000) == "wait" and budget.charged == pytest.approx(upper)
    assert budget.admits(1000, 40_000) == "never" and not budget.stopped
    budget.settle(upper, 0.011)
    assert budget.admits(1000, 5000) == "never"                               # the share is spent
    stopped = broker.Budget(1.0, 3)
    stopped.stop("reply_cut")
    assert stopped.admits(10, 10) == "never"
    counted = broker.Budget(1.0, 1)
    counted.reserve(10, 10)
    assert counted.admits(10, 10) == "never" and not counted.stopped


def test_the_constants_of_the_amendment():
    assert (broker.CUT_RETRY_TEMPERATURE, broker.CUT_RETRY_TOP_P, broker.CUT_RETRIES, broker.KEEPALIVE_SECONDS) == (100, 95, 1, 10)
