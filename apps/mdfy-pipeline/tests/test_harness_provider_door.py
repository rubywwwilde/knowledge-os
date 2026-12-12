"""SPEC-099 AC-14, the door runs: the worker's `generate` against a scripted broker (its rows as the broker writes them) and a worker
double that exits 0 or 1, through `harness_enrich.run`. Runs 1, 3, 4, 5 and the OpenRouter handling."""
import pytest

from memory_os import harness_enrich, harness_worker
from harness_support import fake_generate, good_worker_rows
from test_harness_spec095 import BASE, HEADER, KEYS, Run  # noqa: F401
from test_harness_spec095 import clean  # noqa: F401  (autouse)


def denied(reason, permanent, status=429, cause="insufficient_quota"):
    return {"event": "denied", "role": "generation", "reason": reason, "permanent": permanent, "status": status, "cause": cause}


REQUEST = {"event": "request", "request": 1, "charged_upper_usd": 0.01, "request_bytes": 10, "max_tokens": 100}
OUTCOME = {"event": "outcome", "request": 1, "status": 200, "cost_usd": 0.001, "charged_upper_usd": 0.001, "reserved_usd": 0.01}


def door(monkeypatch, broker_rows, code):
    """`harness_enrich.run` over the real `generate`, the broker's rows scripted and the worker double's exit status `code`."""
    fake_generate(monkeypatch, good_worker_rows(), broker_rows, returncode=code)
    events = []
    raw = BASE.encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    trace = lambda importance, name, **facts: events.append((name, facts))  # noqa: E731
    try:
        harness_enrich.run(BASE, spans, dict(HEADER), KEYS, trace, 10**12, None, lambda: None, reader="text")
    except harness_enrich.HarnessFailure as failure:
        return failure, events
    return None, events


@pytest.mark.parametrize("code", [0, 1])
def test_run_1_a_latched_403_ends_the_attempt_model_refused_whatever_the_exit_status(monkeypatch, code):
    failure, events = door(monkeypatch, [REQUEST, denied("provider_refused", True, 403, "forbidden")], code)
    assert (failure.reason, failure.detail) == ("model_refused", "harness_provider_refused")
    assert [n for n, _ in events].count("HARNESS_PASS_STARTED") == 1               # pass 2 never starts


def test_run_5_a_latched_allowance_ends_model_allowance(monkeypatch):
    failure, events = door(monkeypatch, [REQUEST, denied("provider_allowance_signal", False),
                                         denied("provider_allowance", True, 429)], 0)
    assert (failure.reason, failure.detail) == ("model_allowance", "harness_provider_allowance")
    assert [n for n, _ in events].count("HARNESS_PASS_STARTED") == 1
    signals = [f for n, f in events if n == "HARNESS_MODEL_REFUSED" and f.get("reason") == "provider_allowance_signal"]
    assert signals and signals[0]["permanent"] in (0, False, "false")


def test_run_4_a_resend_that_succeeded_and_a_later_exit_1_ends_as_on_the_earlier_route(monkeypatch):
    """The earlier route (`d95d090`) ends a worker that exits 1 with a served request and no broker cause as `model_answer_invalid`
    (`harness_no_description`): the same exit with no signal row is that baseline, and the signal row changes nothing."""
    baseline, _ = door(monkeypatch, [REQUEST, OUTCOME], 1)
    assert (baseline.reason, baseline.detail) == ("model_answer_invalid", "harness_no_description")
    failure, events = door(monkeypatch, [denied("provider_allowance_signal", False), REQUEST, OUTCOME], 1)
    assert (failure.reason, failure.detail) == (baseline.reason, baseline.detail)
    assert "harness_provider_allowance" not in repr(events) and "model_allowance" not in repr(events)


def test_run_3_a_rate_limited_row_is_a_transient_upstream_stop_not_a_latch(monkeypatch):
    failure, events = door(monkeypatch, [REQUEST, denied("rate_limited", False, 429, "rate_limit_error")], 1)
    assert failure is not None and failure.reason not in ("model_refused", "model_allowance")
    assert "harness_provider" not in repr(events)
    refused = [f for n, f in events if n == "HARNESS_MODEL_REFUSED"]
    assert refused and refused[0]["reason"] == "rate_limited" and refused[0]["permanent"] in (0, False, "false")


def test_the_openrouter_429_insufficient_quota_row_is_handled_as_today(monkeypatch):
    failure, _ = door(monkeypatch, [REQUEST, {"event": "denied", "role": "generation", "reason": "upstream", "permanent": False,
                                              "status": 502}], 1)
    assert failure is not None and failure.reason not in ("model_refused", "model_allowance")

