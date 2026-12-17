"""SPEC-096 (n), (o): invented conversations, recorded loopback replies, no paid models."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import time

import pytest

from c12_support import cut_reply, refusal, short_reply
from kos_graph.harness import broker, runner
from kos_graph.harness.route import HarnessRoute
from test_harness_repeat import LS, OTHER, body
from test_spec104_c12_broker import made  # noqa: F401


def looping(stand):
    stand.start()
    stand.server.repeats, stand.server.cycles, stand.server.periods = 6, 3, 4
    return stand


def test_54_only_one_helper_can_take_the_chance(made):
    stand = looping(made([short_reply()]))
    with ThreadPoolExecutor(2) as pool:
        statuses = list(pool.map(lambda t: stand.post(body([t] * 6)).status, [LS, OTHER]))
    assert sorted(statuses) == [200, 400]
    assert len(stand.upstream.raw) == stand.budget.requests == 1
    assert stand.upstream.seen[0]["temperature"] == 1.0


@pytest.mark.parametrize("cut_first", [True, False])
def test_55_cut_and_chance_are_independent(made, cut_first):
    stand = looping(made([cut_reply(), short_reply(), short_reply()]))
    first, second = ([LS], [LS] * 6) if cut_first else ([LS] * 6, [OTHER])
    for turns in [first, second]:
        assert stand.post(body(turns)).status == 200
    assert stand.post(body([LS, OTHER] * 3)).status == 400
    assert [r["retry_of"] for r in stand.rows_of("request")] == ["-", 1, "-"]
    assert [r["temperature"] for r in stand.upstream.seen] == [0 if cut_first else 1, 1, 1]
    assert len(stand.rows_of("outcome")) == 3
    assert stand.budget.charged == pytest.approx(.0144)


@pytest.mark.parametrize("cut", [False, True])
def test_55_refusal_on_chance_or_resend(made, cut):
    stand = looping(made(([cut_reply()] if cut else []) + [refusal(401)], go=True))
    stand.post(body([LS] * 6))
    assert stand.post(body([OTHER])).status == 401
    assert len(stand.upstream.raw) == 1 + cut
    assert stand.rows_of("outcome")[-1]["charged_upper_usd"] == 0
    assert stand.budget.charged == pytest.approx(.0102 if cut else 0)


def test_57_a_cut_after_closure_cannot_start_a_retry(made):
    stand = made([cut_reply(gaps={2: .2})]).start()
    stand.post(body([LS]), hold_open=lambda sock: stand.budget.close_admission())
    end = time.monotonic() + 3
    while not stand.rows_of("outcome") and time.monotonic() < end:
        time.sleep(.01)
    assert len(stand.upstream.raw) == stand.budget.requests == 1
    assert stand.rows_of("outcome")[0]["cost_usd"] == .0102
    assert not stand.rows_of("stop")


def test_57_admission_also_fences_a_resend_under_an_old_reservation(made):
    stand = made([refusal(429, Retry_After="61")], go=True)
    stand.recipient["drawn_allowance"] = ["cost"]
    stand.start()
    with ThreadPoolExecutor(1) as pool:
        reply = pool.submit(stand.post, body([LS]))
        end = time.monotonic() + 2
        while not stand.rows_of("denied") and time.monotonic() < end:
            time.sleep(.01)
        stand.budget.close_admission()
        reply.result(timeout=1)
    assert stand.rows_of("denied")[0]["reason"] == "provider_allowance_signal"
    assert len(stand.upstream.raw) == stand.budget.requests == 1
    assert stand.rows_of("outcome")[0]["charged_upper_usd"] == 0


def request(n):
    return dict(event="request", request=n, charged_upper_usd=.02)


def outcome(n, charge=.001, status=200):
    return dict(event="outcome", request=n, cost_usd=charge, charged_upper_usd=charge, status=status, reserved_usd=.02)


class Controlled:
    eof = False
    dropped = 0
    on_broker_row = cancelled = None
    now = 0

    def __init__(self, *batches):
        self.batches = iter(batches)
        self.events = []
        self.state = runner.AttemptState("digest", lambda event, **f: self.events.append((event, f)),
                                         pinned=False, clock=lambda: self.now, idle_bound=runner.idle_bound_for(2001),
                                         check=lambda: (0, 0, ""))
        for n in range(1, 121):
            self.state.receive_broker(request(n))
            if n < 120:
                self.state.receive_broker(outcome(n))
        assert self.state.no_progress

    def close_admission(self):
        return True

    def rows(self, wait):
        self.now += wait
        return next(self.batches, [])

    def settle(self, deadline=60):
        cancelled = runner._settle_idle(self, self.state, self, deadline, lambda: None)
        assert self.events[-1][0] == "idle_settlement"
        self.result = self.state.result(returncode=1, cancelled=cancelled)
        return self.events[-1][1]


CLOSED = {"event": "closed"}


def test_57_idle_with_racing_helper_valid_zero_and_duplicates(capsys):
    pipe = Controlled([request(121), CLOSED], [outcome(120), outcome(120, 0), outcome(122, 0)], [outcome(121, 0, 429)])
    fields = pipe.settle()
    assert fields == dict(pending=2, settled=2, unresolved=0, exit="complete", elapsed_ms=150)
    assert pipe.result.charged == pytest.approx(.12)
    assert pipe.result.reason == runner.NO_PROGRESS
    HarnessRoute._emit(None, "run1", "stage", 2, "idle_settlement", **fields)
    assert "HARNESS_IDLE_SETTLEMENT" in capsys.readouterr().err


@pytest.mark.parametrize("deadline", [.25, 60])
def test_58_unconfirmed_charge_is_retained_for_one_shared_grace(deadline):
    pipe = Controlled([request(121), CLOSED, outcome(120, "bad"), outcome(121, 0, False),
                       dict(outcome(120, 0), reserved_usd=.08), outcome(122, 0)])
    assert pipe.settle(deadline) == dict(pending=2, settled=0, unresolved=2, exit="timeout", elapsed_ms=min(5000, deadline * 1000))
    assert pipe.result.charged == pytest.approx(.159)
    assert pipe.result.reason == runner.NO_PROGRESS


def test_58_cancel_key_refused_and_failed_closure_interrupt_the_wait():
    pipe = Controlled([CLOSED])
    pipe.cancelled = lambda: pipe.now >= .1
    assert pipe.settle()["exit"] == "cancelled" and pipe.result.reason == "harness_cancelled"
    pipe = Controlled([CLOSED, dict(event="denied", reason="key_refused", permanent=True), outcome(120, 0, 401)])
    assert pipe.settle()["exit"] == "key_refused" and pipe.result.reason == "harness_key_refused"
    assert pipe.result.charged == pytest.approx(.119)
    pipe = Controlled()
    pipe.close_admission = lambda: False
    assert pipe.settle()["exit"] == "unavailable" and pipe.now == 0
    pipe.result.limit = .30
    assert pipe.result.rows_lost and pipe.result.charged == .30


def test_57_last_charge_after_120_real_loopback_requests(made):
    # Price per reply is small enough for 120 requests within the same allowance.
    stand = made([short_reply(.0001)] * 119 + [short_reply(.0002, gaps={2: .4})], go=True).start(broker.Budget(.29, 120))
    state = runner.AttemptState("digest", pinned=False, idle_bound=runner.idle_bound_for(2001), check=lambda: (0, 0, ""))
    offset = 0

    def rows(wait):
        nonlocal offset
        if not stand.rows[offset:]:
            time.sleep(wait)
        with stand.rows_lock:
            batch = stand.rows[offset:]
            offset += len(batch)
        return batch

    def close():
        stand.budget.close_admission()
        return True

    spec = runner.Spec({}, "", "invented")
    pipe = SimpleNamespace(eof=False, dropped=0, close_admission=close, rows=rows)
    for _ in range(119):
        assert stand.post(body([LS])).status == 200
        for row in rows(0):
            state.receive_broker(row)
    assert not state.no_progress
    with ThreadPoolExecutor(1) as pool:
        reply = pool.submit(stand.post, body([LS]))
        end = time.monotonic() + 3
        while len(stand.upstream.raw) < 120 and time.monotonic() < end:
            time.sleep(.005)
        for row in rows(0):
            state.receive_broker(row)
        assert state.no_progress and 120 not in state.settled
        assert not runner._settle_idle(pipe, state, spec, end, lambda: None)
        assert reply.result().status == 200
    assert len(stand.upstream.raw) == 120 and 120 in state.settled
    assert state.result(returncode=1).charged == pytest.approx(.0121)
    assert stand.budget.charged == pytest.approx(.0121)
    with pytest.raises(ConnectionAbortedError):
        stand.budget.reserve(100, 100)


def test_57_real_runner_closes_and_drains_after_worker_disconnect(tmp_path):
    from test_harness_repeat import repeating
    from test_t127_live import docker_ready, instance_of, listing, recipient_of, stub
    if not docker_ready():
        pytest.skip("pinned image unavailable")
    upstream = stub(400, delay=1.5)
    events = []
    try:
        spec = repeating(runner.Spec({"REQUEST.md": b"probe"}, "probe", "invented", recipient=recipient_of(upstream),
                                     instance=instance_of(tmp_path), start="a" * 16,
                                     idle_bound=1, emit=lambda event, **f: events.append((event, f))), [])
        result = runner.run_attempt(spec)
        assert len(upstream.times) == 1
        assert result.reason == runner.NO_PROGRESS
        assert result.requests[0]["status"] == 400
        summary, = [f for name, f in events if name == "idle_settlement"]
        assert summary["exit"] == "complete" and summary["settled"] == 1
        assert listing(spec.instance) == ([], [])
    finally:
        upstream.shutdown()
        upstream.server_close()


def test_57_already_settled_exits_at_ack_and_eof_interrupts_the_wait():
    pipe = Controlled([CLOSED])
    pipe.state.receive_broker(outcome(120))
    summary = pipe.settle()
    assert summary == dict(pending=0, settled=0, unresolved=0, elapsed_ms=50, exit="complete")
    pipe = Controlled()
    pipe.eof = True
    assert pipe.settle()["exit"] == "unavailable" and pipe.now == 0
    pipe.result.limit = .30
    assert pipe.result.rows_lost and pipe.result.charged == .30


def test_58_late_stop_does_not_replace_a_confirmed_idle_stop():
    pipe = Controlled([CLOSED, {"event": "stop", "reason": "size"}, outcome(120)])
    assert pipe.settle()["exit"] == "complete"
    assert pipe.result.reason == runner.NO_PROGRESS


def test_57_the_server_relay_keeps_the_exit_and_counts(capsys, monkeypatch):
    import json
    from pathlib import Path
    import shutil
    import subprocess
    from kos_graph import log

    server = Path(__file__).resolve().parents[2] / "server"
    if not shutil.which("node") or not (server / "node_modules/effect").exists():
        pytest.skip("server dependencies unavailable")
    monkeypatch.setattr(log, "_STATE", dict(log._STATE))
    operation = "00000000-0000-4000-8000-000000000032"
    log.setup(operation, 6, "process", operation)
    pipe = Controlled([CLOSED], [outcome(120)])
    pipe.settle()
    for event, fields in pipe.events[-4:]:
        HarnessRoute._emit(None, operation, "extract", 1, event, **fields)
    lines = capsys.readouterr().err
    code = """
import {graphFields} from './src/GraphRun.ts'
import {pipelineStderr} from './src/PipelineProcess.ts'
import {readFileSync} from 'node:fs'
const models = new Set()
const relay = pipelineStderr("a".repeat(64), (_, block, fields) => console.log(JSON.stringify([block, fields])),
    models, { operationId: process.argv[1], classify: graphFields(models), everyMs: 0 })
relay(readFileSync(0))
"""
    result = subprocess.run(["node", "--input-type=module", "-e", code, operation], cwd=server, input=lines,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    events = dict(json.loads(line) for line in result.stdout.splitlines())
    assert "RELAY_DROPPED" not in events
    assert events["HARNESS_MODEL_REQUEST"]["idle"] == 120
    assert events["HARNESS_NO_PROGRESS_STOPPED"]["idle_bound"] == 120
    assert events["HARNESS_MODEL_OUTCOME"]["request"] == 120
    summary = events["HARNESS_IDLE_SETTLEMENT"]
    assert (summary["pending"], summary["settled"], summary["unresolved"], summary["outcome"]) == (1, 1, 0, "complete")


def test_58_close_during_connect_stops_post_and_settles_the_unsent_call(made, monkeypatch):
    stand = made([short_reply()], go=True).start()
    original = broker.http.client.HTTPConnection.connect

    def connect(connection):
        original(connection)
        stand.budget.close_admission()

    monkeypatch.setattr(broker.http.client.HTTPConnection, "connect", connect)
    stand.post(body([LS]))
    assert stand.upstream.raw == []
    assert stand.rows_of("outcome")[0]["skipped"]
    for pinned in [True, False]:
        state = runner.AttemptState("digest", pinned=pinned)
        for row in stand.rows:
            state.receive_broker(row)
        assert state.settled == {1} and state.requests[1]["charged"] == 0


@pytest.mark.parametrize("reason", ["requests", "budget", "timeout"])
def test_55_bound_at_chance_does_not_consume_it(made, reason):
    stand = looping(made([short_reply()]))
    if reason == "requests":
        stand.budget.max_requests = 1
        stand.post(body([LS]))
    elif reason == "budget":
        stand.budget.limit = .00001
    else:
        stand.server.deadline = time.monotonic() - 1
    reply = stand.post(body([LS] * 6))
    assert reply.status == (408 if reason == "timeout" else 400)
    assert not stand.server.used_chance
    assert len(stand.upstream.raw) == stand.budget.requests == int(reason == "requests")


def test_55_a_second_cut_on_the_chance_resend_ends_as_reply_cut(made):
    stand = looping(made([cut_reply(), cut_reply()]))
    stand.post(body([LS] * 6))
    assert stand.rows_of("stop")[0]["reason"] == "reply_cut"
    assert [row["retry_of"] for row in stand.rows_of("request")] == ["-", 1]
    assert stand.budget.charged == pytest.approx(.0204)


@pytest.mark.parametrize("cost", [.01, None, "0", False])
def test_58_inconsistent_charge_never_retires_a_request(cost):
    pipe = Controlled()
    pipe.state.receive_broker(dict(outcome(120, 0), cost_usd=cost))
    assert 120 not in pipe.state.settled and pipe.state.requests[120]["charged"] == .02
    pipe.state.receive_broker(outcome(120, .003))
    assert 120 in pipe.state.settled and pipe.state.requests[120]["charged"] == .003


@pytest.mark.parametrize("missing", ["cost_usd", "reserved_usd", "status"])
def test_58_missing_confirmation_before_idle_does_not_mask_later_settlement(missing):
    state = runner.AttemptState("digest", pinned=False, idle_bound=120, check=lambda: (0, 0, ""))
    state.receive_broker(request(1))
    incomplete = outcome(1, 0)
    del incomplete[missing]
    state.receive_broker(incomplete)
    assert not state.settled and state.requests[1]["charged"] == .02
    for n in range(2, 121):
        state.receive_broker(request(n))
    assert state.no_progress
    state.receive_broker(incomplete)
    assert not state.settled and state.requests[1]["charged"] == .02
    state.receive_broker(outcome(1, .003))
    assert state.settled == {1} and state.requests[1]["charged"] == .003


@pytest.mark.parametrize("cut", [False, True])
def test_55_expiry_while_preparing_a_retry_is_not_an_admission(made, monkeypatch, cut):
    from c12_support import error_event
    stand = looping(made([cut_reply(), short_reply()]))
    original = broker.retry_payload

    def expired(payload):
        stand.server.deadline = time.monotonic() - 1
        return original(payload)

    monkeypatch.setattr(broker, "retry_payload", expired)
    reply = stand.post(body([LS] * (1 if cut else 6)))
    if cut:
        assert error_event(reply) == ("error", "invalid_request_error", "timeout")
    else:
        assert reply.status == 408
    assert not stand.server.used_chance
    assert len(stand.upstream.raw) == len(stand.rows_of("request")) == stand.budget.requests == int(cut)
    assert stand.budget.charged == pytest.approx(stand.budget.settled)


def test_55_expiry_at_connect_does_not_charge_an_unsent_request(made, monkeypatch):
    stand = looping(made([short_reply()]))
    original = broker.http.client.HTTPConnection.connect

    def connect(connection):
        original(connection)
        monkeypatch.setattr(broker, "time", SimpleNamespace(monotonic=lambda: stand.server.deadline + 1))

    monkeypatch.setattr(broker.http.client.HTTPConnection, "connect", connect)
    reply = stand.post(body([LS] * 6))
    assert reply.status == 408
    assert not stand.upstream.raw
    assert stand.rows_of("outcome")[0]["skipped"]
    assert stand.budget.charged == 0


@pytest.mark.parametrize("stage,expired", [("connect", True), ("connect", False), ("getresponse", True)])
def test_55_expiry_inside_socket_operation(made, monkeypatch, stage, expired):
    stand = looping(made([short_reply()]))
    original = getattr(broker.http.client.HTTPConnection, stage)

    def timed_out(connection):
        if stage == "getresponse":
            original(connection).close()  # POST reached upstream but its reply is lost to the broker
        if expired:
            monkeypatch.setattr(broker, "time", SimpleNamespace(monotonic=lambda: stand.server.deadline + 1))
        raise TimeoutError()

    monkeypatch.setattr(broker.http.client.HTTPConnection, stage, timed_out)
    reply = stand.post(body([LS] * 6))
    unsent = stage == "connect"
    assert reply.status == (408 if unsent and expired else 502)
    assert len(stand.upstream.raw) == int(not unsent)
    assert bool(stand.rows_of("outcome")[0].get("skipped")) == unsent
    assert (stand.budget.charged == 0) == unsent


def test_55_expiry_after_resend_does_not_inherit_the_first_429(made, monkeypatch):
    stand = made([refusal(429, Retry_After="61"), short_reply()], go=True)
    stand.recipient["drawn_allowance"] = ["cost"]
    stand.start()
    monkeypatch.setattr(broker, "ALLOWANCE_RETRY_SECONDS", 0)
    original = broker.http.client.HTTPConnection.getresponse

    def lose_second_response(connection):
        response = original(connection)
        if response.status == 429:
            return response
        response.close()
        raise TimeoutError()

    monkeypatch.setattr(broker.http.client.HTTPConnection, "getresponse", lose_second_response)
    assert stand.post(body([LS])).status == 502
    assert len(stand.upstream.raw) == 2 and stand.budget.requests == 1
    outcome, = stand.rows_of("outcome")
    assert outcome["status"] is None and outcome["cost_usd"] is None
    assert stand.budget.charged == outcome["reserved_usd"] > 0
