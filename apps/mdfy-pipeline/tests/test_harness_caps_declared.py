"""SPEC-099 AC-13 (b), (e), (f): spend settles on the declared figure and the caps bind on it. The broker rows are the real broker's,
read off its output; the host's meter and ceiling are driven with them; no network, no container."""
import json

import pytest

from memory_os import harness_broker, harness_enrich, harness_worker
from test_harness_broker_recipient import GO, Scripted, error, rows, start, stream  # noqa: F401  (no_wait is autouse there)
from test_harness_broker_recipient import no_wait  # noqa: F401
from test_harness_spec095 import BASE, Run, good  # noqa: F401
from test_harness_spec095 import clean  # noqa: F401  (autouse: resets the process total)
from test_harness_spec095_size import Unix, real_broker, post, decided  # noqa: F401


def broker_rows(real_broker, capsys, upstream, recipient=GO):
    path = real_broker(upstream, recipient=recipient)
    assert post(path)[0] == 200
    return [r for r in rows(capsys) if r["event"] in ("request", "outcome")]


# --- (b) the unknown figure charges the ceiling; OpenRouter's own figure wins over a stray `opencode` object ------------------

def test_ac13_b_no_opencode_object_charges_the_ceiling(real_broker, capsys):
    lines = [b'data: {"type":"message_start","message":{"usage":{"input_tokens":5}}}\n', b"\n",
             b'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":40,"cost":0}}\n', b"\n",
             b'data: {"type":"message_stop"}\n']
    request, outcome = broker_rows(real_broker, capsys, Scripted((200, {}, lines)))
    assert outcome["cost_usd"] is None and outcome["charged_upper_usd"] == request["charged_upper_usd"] > 0


def test_ac13_b_a_list_cost_of_zero_with_output_charges_the_ceiling(real_broker, capsys):
    request, outcome = broker_rows(real_broker, capsys, Scripted((200, {}, stream(cost=0, out=40))))
    assert outcome["cost_usd"] is None and outcome["charged_upper_usd"] == request["charged_upper_usd"] > 0


def test_ac13_b_openrouter_settles_on_usage_cost_and_ignores_an_opencode_object(real_broker, capsys):
    lines = stream(cost=9, usage_extra={"cost": 0.0042})        # `opencode.list_cost` 9 beside `cost` 0.0042
    _, outcome = broker_rows(real_broker, capsys, Scripted((200, {}, lines)), recipient=harness_broker.OPENROUTER_RECIPIENT)
    assert outcome["cost_usd"] == 0.0042 and outcome["allowance_usd"] in (None, "-")


# --- (e) the process total books the declared figure --------------------------------------------------------------------------

def test_ac13_e_the_owner_cap_books_the_declared_figure_not_zero(real_broker, capsys, monkeypatch):
    monkeypatch.setenv(harness_worker.PROFILE_ENV, "owner")
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "0.20")
    monkeypatch.setattr(harness_worker, "PILOT_DAY", harness_worker._utc_day())
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    request, outcome = broker_rows(real_broker, capsys, Scripted((200, {}, stream(cost=0.0123))))
    assert outcome["cost_usd"] == 0.0123 and outcome["charged_upper_usd"] == 0.0123
    events = []
    with harness_worker._reserve(0.05) as budget:
        budget.receive(request, lambda name, **f: events.append((name, f)), "generation")
        budget.receive(outcome, lambda name, **f: events.append((name, f)), "generation")
        assert budget.charge() == pytest.approx(0.0123)
    assert harness_worker.PILOT_CHARGED == pytest.approx(0.0123)
    assert [f["cost_usd"] for n, f in events if n == "harness_model_outcome"] == ["0.012300"]
    assert [f["allowance_usd"] for n, f in events if n == "harness_model_outcome"] == ["0.000400"]


# --- (f) harness_enrich.run with a generate double that enters `_reserve` and feeds the Go-form rows ---------------------------

def go_rows(number, upper, cost):
    return [{"event": "request", "request": number, "charged_upper_usd": upper, "request_bytes": 100, "max_tokens": 1000},
            {"event": "outcome", "request": number, "status": 200, "cost_usd": cost, "allowance_usd": cost / 2, "charged_upper_usd": cost,
             "reserved_usd": upper, "input_tokens": 10, "cached_tokens": 0, "output_tokens": 5}]


def pass_double(monkeypatch, cost, answer):
    """One pass as `generate` does it: the reservation, the broker's Go-form rows into the meter, the report."""
    def go(kw):
        with harness_worker._reserve(kw["limit"], kw.get("uncertain_margin")) as budget:
            for row in go_rows(len(budget.requests) + 1, kw["limit"], cost):
                budget.receive(row, lambda *a, **f: None, "generation")
            kw["report"].update(booked=budget.charge(), budget_permanent=False)
        return answer
    return go


CHANGED = {"fields": {}, "changed": True}
UNCHANGED = {"fields": {}, "changed": False}


def test_ac13_f_the_owner_cap_stops_pass_2_and_the_next_item_fails_model_budget(monkeypatch):
    monkeypatch.setenv(harness_worker.PROFILE_ENV, "owner")
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "0.20")
    monkeypatch.setattr(harness_worker, "PILOT_DAY", harness_worker._utc_day())
    first = Run(monkeypatch, BASE, [pass_double(monkeypatch, 0.16, good()), pass_double(monkeypatch, 0.16, UNCHANGED)])
    markdown = first.run()
    assert markdown.reason == "described" and len(first.calls) == 1
    done = decided(first)
    assert (done["reason"], done["passes"]) == ("ceiling_low", 1) and float(done["settled_usd"]) == pytest.approx(0.16)
    second = Run(monkeypatch, BASE, [pass_double(monkeypatch, 0.16, good())])
    with pytest.raises(harness_enrich.HarnessFailure) as stopped:
        second.run()
    assert (stopped.value.reason, stopped.value.detail) == ("model_budget", "harness_budget")
    assert decided(second)["passes"] == 0 and not second.calls


def test_ac13_f_the_description_cap_stops_pass_3_on_the_synthetic_layer(monkeypatch):
    monkeypatch.delenv(harness_worker.PROFILE_ENV, raising=False)
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "10")
    run = Run(monkeypatch, BASE, [pass_double(monkeypatch, 0.24, good()), pass_double(monkeypatch, 0.24, CHANGED),
                                  pass_double(monkeypatch, 0.24, CHANGED)])
    markdown = run.run()
    done = decided(run)
    assert markdown.reason == "described_capped" and len(run.calls) == 2
    assert (done["reason"], done["passes"]) == ("description_cap", 2) and float(done["settled_usd"]) == pytest.approx(0.48)
