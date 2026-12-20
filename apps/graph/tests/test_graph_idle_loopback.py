"""SPEC-096 (o). Hold actual upstream replies until the idle stop, then reconcile the two ledgers."""
from concurrent.futures import ThreadPoolExecutor
from socketserver import ThreadingMixIn
from threading import Event
import time

import pytest

import c12_support
from c12_support import refusal, short_reply
from harness_support import events, good, items
from kos_graph.harness import broker, runner
from test_amendment4 import CIDS
from test_harness_budget import process, stand  # noqa: F401
from test_harness_cut import Steps, reviewed
from test_harness_repeat import LS, OTHER, body
from test_spec104_c12_broker import made  # noqa: F401


class ConcurrentUpstream(ThreadingMixIn, c12_support.CutUpstream):
    """One helper can still be running when the lead reaches the bound."""


class HeldReply(dict):
    def __init__(self, reply):
        super().__init__(reply)
        self.received, self.release = Event(), Event()

    def get(self, key, default=None):
        if key == "status_delay":  # the upstream recorded the POST, before sending any status
            self.received.set()
            assert self.release.wait(10)
        return super().get(key, default)


class Ledger:
    """Read the real broker's rows in order, standing in for its stdout pipe."""
    eof = False
    dropped = 0

    def __init__(self, server):
        self.server = server
        self.offset = 0

    def close_admission(self):
        self.server.budget.close_admission()
        return True

    def rows(self, wait=0):
        if self.offset == len(self.server.rows):
            time.sleep(wait)
        with self.server.rows_lock:
            rows = self.server.rows[self.offset:]
            self.offset += len(rows)
        return rows


def idle_state(ledger):
    events = []
    state = runner.AttemptState("digest", lambda name, **f: events.append((name, f)), pinned=False,
                                idle_bound=runner.idle_bound_for(2001), check=lambda: (0, 0, ""))
    for row in ledger.rows():
        state.receive_broker(row)
    # The final dispatch follows the reservation that tripped the idle bound.
    decisions = [(name, fields) for name, fields in events if not name.startswith("provider_")]
    assert state.no_progress and decisions[-1][0] == "no_progress"
    assert decisions[-1][1]["idle"] == 120
    dispatched = [f for name, f in events if name == "provider_dispatched"]
    assert len(dispatched) == len({f["attempt_id"] for f in dispatched}) == 120
    assert [f["request"] for f in dispatched] == list(range(1, 121))
    return state, events


@pytest.mark.parametrize("exhausted", [False, True])
def test_57_helper_and_queued_caller(made, monkeypatch, stand, capsys, exhausted):
    monkeypatch.setattr(c12_support, "CutUpstream", ConcurrentUpstream)
    helper, lead = HeldReply(short_reply(.0003)), HeldReply(short_reply(.0002))
    server = made([short_reply(.0001)] * 118 + [helper, lead], go=True)
    payload = broker._generation_request(body([LS]), server.recipient)
    upper = broker.Budget.upper_for(len(broker._json(payload)), payload["max_tokens"])
    limit = .0118 + 2 * upper + 1e-12 if exhausted else .49
    server.start(broker.Budget(limit, 200))
    ledger = Ledger(server)
    for _ in range(118):
        assert server.post(body([LS])).status == 200

    queued, resume = Event(), Event()
    build = broker._generation_request

    def wait_before_reserving(*args):
        payload = build(*args)
        queued.set()
        assert resume.wait(10)
        return payload

    with ThreadPoolExecutor(3) as pool:
        try:
            first = pool.submit(server.post, body([LS]))
            assert helper.received.wait(3)
            last = pool.submit(server.post, body([LS]))
            assert lead.received.wait(3)
            assert server.budget.charged == pytest.approx(.0118 + 2 * upper)
            if exhausted:
                assert server.budget.limit == pytest.approx(server.budget.charged)
            monkeypatch.setattr(broker, "_generation_request", wait_before_reserving)
            waiting = pool.submit(server.post, body([OTHER]))
            assert queued.wait(3)
            state, log = idle_state(ledger)
            assert len(state.settled) == 118

            def advance(row):
                if row["event"] == "closed":
                    lead.release.set()
                elif row["event"] == "outcome" and row["request"] == 120:
                    helper.release.set()
                    resume.set()  # a reservation could now fit, but admission is closed

            spec = runner.Spec({}, "", "invented", on_broker_row=advance)
            assert not runner._settle_idle(ledger, state, spec, time.monotonic() + 5, lambda: None)
            assert last.result(timeout=1).status == first.result(timeout=1).status == 200
            assert not waiting.result(timeout=1).raw
        finally:
            for gate in (helper.release, lead.release, resume):
                gate.set()

    summary, = [fields for name, fields in log if name == "idle_settlement"]
    assert (summary["exit"], summary["pending"], summary["settled"], summary["unresolved"]) == ("complete", 2, 2, 0)
    assert summary["elapsed_ms"] < 1000
    assert len(server.upstream.raw) == server.budget.requests == len(server.rows_of("outcome")) == 120
    assert not server.rows_of("stop") and not server.rows_of("denied")
    result = state.result(returncode=1)
    assert result.reason == runner.NO_PROGRESS and result.ceiling_usd == 0
    assert [r["charged"] for r in result.requests[-2:]] == [.0003, .0002]
    assert result.charged == .0123 and server.budget.charged == pytest.approx(.0123)
    if not exhausted:
        lake, data, _ = stand
        script = Steps(result, reviewed(good()), reviewed(items(changed=False)))
        code, _, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
        assert code == 0
        assert [spec.limit for spec in script.specs] == [.49, .4777, .4677]
        assert events(err, "HARNESS_PASS_ENDED")[0]["cost"] == "0.01230000"


@pytest.mark.parametrize("stop", ["key_refused", "timeout", "cancelled"])
def test_58_delayed_last_status(made, stop):
    last = HeldReply(refusal(401) if stop == "key_refused" else short_reply(.0002))
    server = made([short_reply(.0001)] * 119 + [last], go=True).start(broker.Budget(.49, 200))
    ledger = Ledger(server)
    for _ in range(119):
        assert server.post(body([LS])).status == 200
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(server.post, body([LS]))
        try:
            assert last.received.wait(3)
            state, log = idle_state(ledger)
            held = server.rows_of("request")[-1]["charged_upper_usd"]
            assert server.budget.charged == pytest.approx(.0119 + held)
            spec = runner.Spec({}, "", "invented", cancelled=lambda: stop == "cancelled" and state.closed)
            deadline = state.idle_started + (.25 if stop == "timeout" else 5)
            cancelled = runner._settle_idle(ledger, state, spec, deadline, last.release.set if stop == "key_refused" else lambda: None)
            summary, = [fields for name, fields in log if name == "idle_settlement"]
            assert summary["exit"] == stop and summary["pending"] == 1
            if stop == "timeout":
                assert 250 <= summary["elapsed_ms"] < 1000  # clipped to the pass, not the five-second grace
            if stop == "key_refused":
                assert pending.result(timeout=1).status == 401
                for row in ledger.rows():  # the denial may precede the zero-cost outcome
                    state.receive_broker(row)
                result = state.result(returncode=1)
                assert result.reason == "harness_key_refused" and result.requests[-1]["charged"] == 0
                assert result.charged == .0119 and server.budget.charged == pytest.approx(.0119)
            else:
                assert summary["unresolved"] == 1 and summary["settled"] == 0
                assert not pending.done()
                result = state.result(returncode=1, cancelled=cancelled)
                assert result.reason == ("harness_cancelled" if stop == "cancelled" else runner.NO_PROGRESS)
                assert result.charged == round(.0119 + held, 8) and result.ceiling_usd == round(held, 8)
        finally:
            last.release.set()
    assert len(server.upstream.raw) == server.budget.requests == 120
