"""A model key the provider refuses is named as such (SPEC-109, part K; AC-1 and AC-2). The provider is a stub behind the
broker's `_request`; no network is used."""

import json

import pytest

from memory_os import harness_broker, harness_worker
from test_harness_broker_recipient import GO, Scripted, error, rows, stream
from test_harness_spec095 import clean  # noqa: F401  (autouse: the pilot cap and a clean environment)
from test_harness_spec095_size import Unix, real_broker, post  # noqa: F401  (fixtures and helpers)


# K1 · the broker ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("recipient", [GO, None], ids=["declared", "openrouter_pin"])
def test_a_401_is_latched_as_key_refused_and_the_next_request_is_not_sent(real_broker, capsys, recipient):
    upstream = Scripted((401, {}, error("invalid_api_key")), (200, {}, stream()))
    path = real_broker(upstream, **({} if recipient is None else {"recipient": recipient}))
    status, body = post(path)
    assert status == 401 and b"key_refused" in body and b"authentication_error" in body
    assert post(path)[0] == 401 and len(upstream.sent) == 1           # refused before any send, never forwarded
    log = rows(capsys)
    assert [r["event"] for r in log].count("request") == 1           # the latched refusal reserves nothing
    denied = [r for r in log if r["event"] == "denied"]
    assert denied[0]["reason"] == "key_refused" and denied[0]["status"] == 401 and denied[0]["permanent"] is True
    assert denied[0]["cause"] == "invalid_api_key"
    assert all(r["reason"] == "key_refused" for r in denied)
    [outcome] = [r for r in log if r["event"] == "outcome"]
    assert outcome["status"] == 401 and outcome["cost_usd"] == 0 and outcome["charged_upper_usd"] == 0   # on the pin too


def test_the_key_refusal_cause_is_a_bounded_code_never_the_message(real_broker, capsys):
    upstream = Scripted((401, {}, json.dumps({"error": {"code": "Bad Key!", "message": "secret text"}}).encode()))
    post(real_broker(upstream, recipient=GO))
    out = capsys.readouterr().out
    assert "secret text" not in out
    denied = [json.loads(line) for line in out.splitlines() if line.startswith("{") and '"denied"' in line]
    assert denied[0]["cause"] == "-"


def test_a_500_is_still_a_temporary_upstream_fault(real_broker, capsys):
    upstream = Scripted((500, {}, error("server_error")), (200, {}, stream()))
    path = real_broker(upstream, recipient=GO)
    assert post(path)[0] == 502
    assert post(path)[0] == 200 and len(upstream.sent) == 2


# K2 · the worker's meter ----------------------------------------------------------------------------------------------------

def test_the_worker_latches_a_permanent_key_refusal():
    assert "key_refused" in harness_worker.BROKER_CAUSES and "key_refused" in harness_worker.LATCHED_CAUSES
    budget = harness_worker._PilotBudget(0.5)
    events = []
    reason = budget.receive({"event": "denied", "role": "generation", "reason": "key_refused", "status": 401,
                             "permanent": True, "cause": "invalid_api_key"}, lambda name, **facts: events.append((name, facts)),
                            "generation")
    assert reason == "key_refused" and budget.latched == "key_refused"
    assert events[0][0] == "harness_model_refused" and events[0][1]["cause"] == "invalid_api_key"
    assert events[0][1]["status"] == 401 and events[0][1]["permanent"] is True


# K3, K4 · the description ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code", [0, 1])
def test_a_latched_key_refusal_ends_the_description_model_key_refused_after_one_pass(monkeypatch, code):
    from test_harness_provider_door import REQUEST, denied, door
    failure, events = door(monkeypatch, [REQUEST, denied("key_refused", True, 401, "invalid_api_key")], code)
    assert (failure.reason, failure.detail) == ("model_key_refused", "harness_key_refused")
    assert [n for n, _ in events].count("HARNESS_PASS_STARTED") == 1               # no second pass


def test_passes_that_all_end_on_upstream_faults_end_model_unreachable(monkeypatch):
    from test_harness_provider_door import REQUEST, door
    upstream = {"event": "denied", "role": "generation", "reason": "upstream", "permanent": False, "status": 502}
    failure, events = door(monkeypatch, [REQUEST, upstream], 1)
    ended = [f for n, f in events if n == "HARNESS_PASS_ENDED"]
    assert len(ended) == 3 and all(f["reason"] == "harness_upstream" for f in ended)
    assert (failure.reason, failure.detail) == ("model_unreachable", "harness_no_description")


def test_a_model_that_answered_after_an_upstream_fault_is_not_unreachable(monkeypatch):
    """Review finding: a 502, then a finished 200 answer, then the worker exits 1; the attempt did reach the model."""
    from test_harness_provider_door import OUTCOME, REQUEST, door
    upstream = {"event": "denied", "role": "generation", "reason": "upstream", "permanent": False, "status": 502}
    failure, events = door(monkeypatch, [REQUEST, upstream, {**REQUEST, "request": 2},
                                         {**OUTCOME, "request": 2, "complete": True}], 1)
    assert [f["reason"] for n, f in events if n == "HARNESS_PASS_ENDED"] != ["harness_upstream"] * 3
    assert failure.reason != "model_unreachable"


def test_a_stream_that_breaks_mid_answer_stays_an_upstream_fault(monkeypatch):
    """Second review: the broker writes `denied upstream_stream`, then its 200 outcome row of an unfinished answer."""
    from test_harness_provider_door import OUTCOME, REQUEST, door
    broken = {"event": "denied", "role": "generation", "reason": "upstream_stream"}
    failure, events = door(monkeypatch, [REQUEST, broken, {**OUTCOME, "complete": False}], 1)
    assert [f["reason"] for n, f in events if n == "HARNESS_PASS_ENDED"] == ["harness_upstream_stream"] * 3
    assert (failure.reason, failure.detail) == ("model_unreachable", "harness_no_description")


def test_a_run_without_a_description_for_another_cause_stays_model_answer_invalid(monkeypatch):
    from test_harness_provider_door import OUTCOME, REQUEST, door
    failure, _ = door(monkeypatch, [REQUEST, OUTCOME], 1)
    assert (failure.reason, failure.detail) == ("model_answer_invalid", "harness_no_description")


def test_a_ceiling_stays_the_cause_when_a_request_in_flight_answers_after_it(monkeypatch):
    """Second review: the lead's request answers 200 after a helper hit the attempt's request cap."""
    from test_harness_provider_door import OUTCOME, REQUEST, door
    capped = {"event": "denied", "role": "generation", "reason": "requests", "permanent": True, "status": 429}
    failure, events = door(monkeypatch, [REQUEST, capped, OUTCOME], 1)
    assert "harness_attempt_requests" in [f.get("reason") for n, f in events if n == "HARNESS_PASS_ENDED"]
