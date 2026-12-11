"""SPEC-096 Amendment (h), AC-28: the pass share binds on settled spend; the note and command caps keep binding on reservations.

The real `Budget.reserve` in-process, and the route with the real broker and a scripted upstream (no container, no model, no key). (ii) is the
reproduction of the owner's case: it runs through the route, so each build gives the broker its own `limit` (and, from (h) on, its `share`)."""

import threading

import pytest

from harness_support import events, items
from test_amendment4 import CIDS
from test_harness_amendment_f import DRAFT, LIMIT_FOR_NOW, Entry, Scripted, finish, hold_first, settle_first
from test_harness_runtime import docker_ready
from test_harness_broker import message
from test_harness_budget import process, stand  # noqa: F401

from kos_graph.harness import broker, pins, runner

OWNER_LARGEST = 413_480


class RouteBroker:
    """The route's attempt runner with the real broker: each pass starts a `Budget` from the pass's own spec, as `run_attempt` hands the
    broker its control, and its `work(stand, spec)` posts as the worker would and returns `(answer or None, exit code)`."""

    def __init__(self, monkeypatch, works, limit=None):
        self.monkeypatch, self.works, self.specs, self.now, self.stands = monkeypatch, list(works), [], 1000.0, []
        self.limit = limit                                      # a test's own `limit` for the first pass, in place of the route's

    def clock(self):
        return self.now

    def __call__(self, spec):
        number = len(self.specs)
        self.specs.append(spec)
        scripted = Scripted(self.monkeypatch)
        self.stands.append(scripted)
        share = getattr(spec, "share", None)                    # (h): the pass share; before (h) the route folded it into `limit`
        limit = self.limit if self.limit is not None and number == 0 else spec.limit
        scripted.start(broker.Budget(limit, spec.requests, **({} if share is None else {"share": share})))
        try:
            answer, code = self.works[min(number, len(self.works) - 1)](scripted, spec)
            _, result = finish(scripted, spec.files, answer=answer, returncode=code, emit=spec.emit)
        finally:
            scripted.stop()
        result.limit = spec.limit
        self.now += 10
        return result


def owner_shape(answer):
    """AC-28 (ii): a clean pass of the owner's shape. 55 requests growing to 413,480 bytes, each reserved at the pins' ceiling for 16,384 output
    tokens; the first 54 settle 0.00165 each (0.0891 settled, at least 0.0878, before the largest), the largest settles 0.0009: 0.09 in all,
    every real cost under 0.005."""
    sizes = [7_400 * n for n in range(1, 55)] + [OWNER_LARGEST]
    costs = [0.00165] * 54 + [0.0009]

    def work(scripted, spec):
        scripted.upstream.script = [Entry(cost=cost) for cost in costs]
        scripted.statuses = [scripted.post(message("x" * size, max_tokens=pins.MAX_OUTPUT_TOKENS))[0] for size in sizes]
        return answer, 0
    return work


def test_28_ii_a_clean_pass_of_the_owners_shape_is_not_refused_in_a_draft_or_a_review(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    run_ = RouteBroker(monkeypatch, [owner_shape(DRAFT), owner_shape(items(changed=False))])
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    draft, review = run_.stands[0], run_.stands[1]
    settled_before_largest = sum(r["cost_usd"] for r in draft.rows_of("outcome")[:54])
    assert settled_before_largest >= 0.0878
    ends = events(err, "HARNESS_PASS_ENDED")
    assert draft.statuses == [200] * 55, (draft.statuses[-3:], ends[0]["reason"])            # on eeaa3fd: the 55th is refused for good (400)
    assert review.statuses == [200] * 55
    assert (ends[0]["outcome"], ends[0]["reason"], ends[0]["bound"]) == ("described", "-", "-")
    assert (ends[1]["outcome"], ends[1]["bound"]) == ("unchanged", "-")
    assert not events(err, "HARNESS_CAP_REACHED")
    assert float(ends[0]["cost"]) == pytest.approx(0.09)


def test_28_iii_a_looping_pass_is_refused_for_good_at_the_first_request_after_0_17_settled(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand

    def loop(scripted, spec):
        scripted.upstream.script = [Entry(cost=0.004) for _ in range(100)]
        scripted.statuses = []
        while not scripted.statuses or scripted.statuses[-1] == 200:
            scripted.statuses.append(scripted.post(message("x" * 400_000, max_tokens=pins.MAX_OUTPUT_TOKENS))[0])
        return None, 1
    run_ = RouteBroker(monkeypatch, [loop, owner_shape(DRAFT), owner_shape(items(changed=False))])
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    looped = run_.stands[0]
    settled = [r["cost_usd"] for r in looped.rows_of("outcome")]
    assert looped.statuses == [200] * 43 + [400] and round(sum(settled), 8) == 0.172            # 42 settle 0.168 < 0.17; the 43rd crosses it
    assert [r["reason"] for r in looped.rows_of("stop")] == ["share"]
    assert looped.rows_of("denied", reason="share")[0]["permanent"] is True
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["outcome"], end["reason"], end["bound"]) == ("no_output", "harness_budget", "pass_usd")
    assert float(end["cost"]) < pins.PASS_USD + 0.004
    assert [e["reason"] for e in events(err, "HARNESS_CAP_REACHED")] == ["share"]
    assert events(err, "HARNESS_PASS_STARTED")[0]["budget_usd"] == "0.49000000"                # the caps' L, the share apart


def test_28_iv_two_requests_admitted_at_0_165_settled_are_both_forwarded_and_the_next_is_refused_for_the_share(monkeypatch):
    monkeypatch.setattr(broker, "_record", lambda *a, **k: None)
    budget = broker.Budget(0.49, 4000, share=pins.PASS_USD)
    _, first = budget.reserve(1000, 100)
    budget.settle(first, 0.165)
    held = [budget.reserve(400_000, pins.MAX_OUTPUT_TOKENS)[1] for _ in range(2)]               # both in flight, admitted under the share
    for upper in held:
        budget.settle(upper, 0.01)
    assert round(budget.settled, 8) == 0.185
    with pytest.raises(broker.Capped) as refused:
        budget.reserve(1000, 100)
    assert (refused.value.reason, refused.value.permanent, budget.stopped) == ("share", True, "share")


def test_28_iv_a_tie_of_the_share_and_the_caps_names_the_share(monkeypatch):
    monkeypatch.setattr(broker, "_record", lambda *a, **k: None)
    budget = broker.Budget(0.17, 4000, share=0.17)
    _, upper = budget.reserve(1000, 100)
    budget.settle(upper, 0.17)
    with pytest.raises(broker.Capped) as refused:
        budget.reserve(1000, 100)
    assert refused.value.reason == "share"


def test_28_v_a_cap_budget_below_the_share_refuses_a_400_kb_request_for_good_with_budget_and_bound_command_cap(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand

    def work(scripted, spec):
        scripted.upstream.script = [Entry(cost=0.05)]
        scripted.statuses = [scripted.post(message())[0], scripted.post(message("x" * 400_000, max_tokens=pins.MAX_OUTPUT_TOKENS))[0]]
        return None, 1
    run_ = RouteBroker(monkeypatch, [work])
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="0.13")
    scripted = run_.stands[0]
    assert run_.specs[0].limit == pytest.approx(0.12) and broker.Budget.upper_for(400_000 + 200, pins.MAX_OUTPUT_TOKENS) > 0.07
    assert scripted.statuses == [200, 400] and [r["reason"] for r in scripted.rows_of("stop")] == ["budget"]
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["outcome"], end["reason"], end["bound"]) == ("no_output", "harness_budget", "command_cap")
    assert [e["reason"] for e in events(err, "HARNESS_CAP_REACHED")] == ["budget"]


def test_28_vi_a_refusal_for_now_with_the_share_set_is_as_f_s(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand

    def work(scripted, spec):
        gate = threading.Event()
        scripted.upstream.script = [Entry(gate=gate), Entry()]
        first = hold_first(scripted, gate)
        scripted.seen_status = [scripted.post(message())[0]]
        settle_first(scripted, gate, first)
        scripted.seen_status.append(scripted.post(message())[0])
        return DRAFT, 0
    run_ = RouteBroker(monkeypatch, [work, owner_shape(items(changed=False))], limit=LIMIT_FOR_NOW)
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    scripted = run_.stands[0]
    assert scripted.server.budget.share == pins.PASS_USD
    assert scripted.seen_status == [429, 200] and scripted.rows_of("stop") == []
    assert scripted.rows_of("denied", reason="budget") == [{"event": "denied", "reason": "budget", "status": 429, "permanent": False}]
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["outcome"], end["reason"], end["budget_waits"], end["bound"]) == ("described", "-", "1", "-")


def test_28_the_route_gives_the_broker_the_share_and_the_runner_the_control(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    run_ = RouteBroker(monkeypatch, [owner_shape(DRAFT), owner_shape(items(changed=False))])
    process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    assert [s.share for s in run_.specs] == [pins.PASS_USD] * 2 and runner.CAP_REASONS["share"] == "harness_budget"
    assert runner.Spec(files={}, prompt="", key="k").share == pins.PASS_USD


@pytest.mark.skipif(not docker_ready(), reason="no Docker or the pinned image is absent")
@pytest.mark.parametrize("share", [0, 1.01])
def test_28_vii_a_control_with_a_bad_share_fails_the_pass_harness_broker_unavailable(share):
    spec = runner.Spec(files={"REQUEST.md": b"probe\n"}, prompt="probe\n", key="stub-key", seconds=30, share=share)
    with pytest.raises(runner.InfraError, match="harness_broker_unavailable"):
        runner.run_attempt(spec)
