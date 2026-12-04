"""A discovery request that times out is asked once more at the same size, never split (SPEC-072, AC-2)."""

import json
import time

import pytest

from memory_os.model_roles import ModelError, Role
from memory_os.section_windows import SectionMapError
from test_discovery_recovery import BODY, NOTE, PDF_BODY, Provider, native, pdf


LEFT = 120  # time left, in seconds, that no test here relies on


class Timing(Provider):
    """A provider whose `timeout` step is a stall of the call, as the streamed transport reports it (SPEC-072)."""

    def ask(self, role, system, user, schema, timeout):
        if self.script and self.script[0] == "timeout":
            self.script.pop(0)
            self.dispatches += 1
            self.requests.append((system, user, "timeout"))
            error = ModelError("model_timeout")
            error.child_end = "first_content_stall"
            raise error
        return super().ask(role, system, user, schema, timeout)


def with_time_left(provider, seconds):
    provider.models.deadline = time.monotonic() + seconds
    return provider


def requests_of(provider):
    """Every discovery request as (system, user, step, unit): the unit is its part, or None for the whole window."""
    return list(zip(provider.requests, [facts.get("part") for facts in provider.named("SECTION_MODEL_REQUEST")]))


def run_script(monkeypatch, script):
    provider = with_time_left(Timing(monkeypatch, script), LEFT + 600)
    try:
        fragments, _ = native(provider)
    except (ModelError, SectionMapError) as error:
        return provider, None, error
    return provider, fragments, None


def steps(provider):
    return [request[2] for request in provider.requests]


def test_a_timeout_is_asked_again_with_the_same_text_and_no_note_and_does_not_use_an_answer(monkeypatch):
    provider, fragments, _ = run_script(monkeypatch, ["timeout"])
    first, second = provider.requests
    assert first[:2] == second[:2] and steps(provider) == ["timeout", "ok"] and len(fragments) == 1
    failed, = provider.named("SECTION_MODEL_FAILED")
    assert (failed["reason"], failed["child_end"], failed["window"]) == ("model_timeout", "first_content_stall", 1)
    retry, = provider.named("SECTION_MODEL_RETRY")
    assert retry == {"call": 1, "reason": "model_timeout", "phase": "discovery", "window": 1, "candidates": 7,
                     "source_characters": len(BODY), "attempt": 2}
    assert not provider.named("SECTION_WINDOW_SPLIT") and not provider.named("SECTION_RECORD_REJECTED")
    validated, = provider.named("SECTION_WINDOW_VALIDATED")
    assert validated["attempt"] == 2 and "part" not in validated


def test_a_unit_that_times_out_twice_ends_the_description_after_two_requests_and_is_not_split(monkeypatch):
    provider, _, error = run_script(monkeypatch, ["timeout", "timeout"])
    assert str(error) == "model_timeout" and len(provider.requests) == 2
    assert not provider.named("SECTION_WINDOW_SPLIT")


def test_rejected_then_timed_out_then_answered_is_done_after_three_requests_with_the_retry_note_twice(monkeypatch):
    provider, fragments, _ = run_script(monkeypatch, ["bad", "timeout"])
    first, second, third = provider.requests
    assert len(fragments) == 1 and first[:2] == (first[0], first[1]) and second[1] == third[1] == first[1]
    assert second[0] == third[0] == first[0] + NOTE  # the request after the timeout has the note it had
    assert [(r.get("attempt"), r.get("part")) for r in provider.named("SECTION_MODEL_REQUEST")] == [
        (None, None), (2, None), (3, None)]
    assert [(r["reason"], r["attempt"]) for r in provider.named("SECTION_MODEL_RETRY")] == [
        ("section_map_invalid", 2), ("model_timeout", 3)]
    assert len(provider.named("SECTION_RECORD_REJECTED")) == 1 and not provider.named("SECTION_WINDOW_SPLIT")
    assert provider.named("SECTION_WINDOW_VALIDATED")[0]["attempt"] == 3


def test_rejected_timed_out_rejected_splits_and_the_parts_answer(monkeypatch):
    provider, fragments, _ = run_script(monkeypatch, ["bad", "timeout", "bad"])
    assert len(provider.requests) == 5 and len(fragments) == 2
    split, = provider.named("SECTION_WINDOW_SPLIT")
    assert split["reason"] == "section_map_invalid"
    assert [r.get("part") for r in provider.named("SECTION_MODEL_REQUEST")] == [None, None, None, 1, 2]


def test_rejected_timed_out_timed_out_ends_the_description_after_three_requests(monkeypatch):
    provider, _, error = run_script(monkeypatch, ["bad", "timeout", "timeout"])
    assert str(error) == "model_timeout" and len(provider.requests) == 3
    assert not provider.named("SECTION_WINDOW_SPLIT")
    assert provider.requests[1][:2] == provider.requests[2][:2]


def test_timed_out_rejected_rejected_splits_and_the_parts_answer(monkeypatch):
    provider, fragments, _ = run_script(monkeypatch, ["timeout", "bad", "bad"])
    assert len(provider.requests) == 5 and len(fragments) == 2
    assert provider.named("SECTION_WINDOW_SPLIT")[0]["reason"] == "section_map_invalid"
    assert provider.requests[0][0] == provider.requests[1][0] and provider.requests[2][0] == provider.requests[0][0] + NOTE
    assert [r["reason"] for r in provider.named("SECTION_MODEL_RETRY")] == ["model_timeout", "section_map_invalid"]


def test_timed_out_rejected_timed_out_ends_the_description_after_three_requests(monkeypatch):
    provider, _, error = run_script(monkeypatch, ["timeout", "bad", "timeout"])
    assert str(error) == "model_timeout" and len(provider.requests) == 3


def test_a_first_answer_past_the_answer_limit_splits_at_once_like_a_truncated_one(monkeypatch):
    provider, fragments, _ = run_script(monkeypatch, ["limit"])
    assert len(provider.requests) == 3 and len(fragments) == 2
    assert provider.named("SECTION_WINDOW_SPLIT")[0]["reason"] == "model_answer_truncated"


def test_a_truncated_first_answer_splits_at_once_and_the_parts_answer(monkeypatch):
    provider, fragments, _ = run_script(monkeypatch, ["cut"])
    assert len(provider.requests) == 3 and len(fragments) == 2
    assert provider.named("SECTION_WINDOW_SPLIT")[0]["reason"] == "model_answer_truncated"


def test_a_window_rejected_twice_is_split_as_before(monkeypatch):
    provider, fragments, _ = run_script(monkeypatch, ["bad", "bad"])
    assert len(provider.requests) == 4 and len(fragments) == 2
    assert provider.named("SECTION_WINDOW_SPLIT")[0]["reason"] == "section_map_invalid"


@pytest.mark.parametrize("part_steps, expected", [
    (["timeout", "ok"], "done"),            # a part that times out once is asked again
    (["timeout", "timeout"], "timeout"),    # a part's second timeout ends the description
    (["bad", "timeout", "ok"], "done"),     # rejected, timed out, answered
    (["bad", "timeout", "timeout"], "timeout"),
    (["timeout", "bad", "ok"], "done"),
    (["bad", "bad"], "invalid"),            # a part is not split again
    (["bad", "timeout", "bad"], "invalid"),
    (["cut"], "truncated"),                 # a truncated part ends the description
    (["limit"], "truncated"),               # so does a part's answer past the answer limit
    (["timeout", "bad", "bad"], "invalid"),
    (["timeout", "bad", "timeout"], "timeout"),
])
def test_a_part_follows_the_same_bounds_and_is_never_split_again(monkeypatch, part_steps, expected):
    provider, fragments, error = run_script(monkeypatch, ["bad", "bad", *part_steps])
    assert not provider.named("SECTION_WINDOW_SPLIT")[1:]
    if expected == "done":
        assert error is None and len(fragments) == 2
    else:
        assert str(error) == {"timeout": "model_timeout", "invalid": "section_map_invalid",
                              "truncated": "model_answer_truncated"}[expected]
    assert all(r.get("part") in (None, 1, 2) for r in provider.named("SECTION_MODEL_REQUEST"))
    from collections import Counter

    per_unit = Counter(r.get("part") for r in provider.named("SECTION_MODEL_REQUEST"))
    assert max(per_unit.values()) <= 3  # a unit sends at most 3 requests


def test_the_worst_case_is_nine_requests_for_a_window_and_six_answers(monkeypatch):
    script = ["bad", "timeout", "bad",   # the whole window: 3 requests, 2 answers, then a split
              "bad", "timeout", "ok",    # part 1: rejected, timed out, answered
              "bad", "timeout", "ok"]    # part 2
    provider, fragments, error = run_script(monkeypatch, script)
    assert error is None and len(fragments) == 2
    assert len(provider.requests) == provider.dispatches == 9
    assert sum(step != "timeout" for step in steps(provider)) == 6  # answers
    assert provider.named("SECTION_WINDOW_SPLIT")[0]["reason"] == "section_map_invalid"
    assert not [e for e in provider.named("SECTION_WINDOW_SPLIT") if e["reason"] == "model_timeout"]


def test_with_recovery_off_a_first_timeout_ends_the_description_after_one_request(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout"]), LEFT + 600)
    spans = [{"start_byte": 0, "end_byte": len(BODY.encode()), "page": 1, "eligible": True}]
    from memory_os.section_map import build_section_map

    with pytest.raises(ModelError, match="model_timeout"):
        build_section_map(PDF_BODY, [{**spans[0], "end_byte": len(PDF_BODY.encode())}], provider.models.discover,
                          lambda level, name, **facts: provider.events.append((name, facts)), recover=False)
    assert len(provider.requests) == 1
    assert not provider.named("SECTION_MODEL_RETRY") and not provider.named("SECTION_WINDOW_SPLIT")


def test_a_stall_is_a_timeout_whatever_time_is_left_and_the_deadline_is_the_budget(monkeypatch):
    for left in (LEFT - 1, 60):
        provider = with_time_left(Timing(monkeypatch, ["timeout"]), left)
        fragments, _ = native(provider)  # a stall is asked again, not turned into the budget by the time left
        assert len(provider.requests) == 2 and len(fragments) == 1 and not provider.named("SECTION_WINDOW_SPLIT")
    provider = with_time_left(Timing(monkeypatch, ["timeout"]), 600)

    def stopped(role, system, user, schema, timeout, **_):
        error = ModelError("model_timeout")
        error.child_end = "parent_timeout"  # the deadline ended the call
        raise error

    monkeypatch.setattr(Role, "ask", stopped)
    with pytest.raises(ModelError, match="model_budget"):
        native(provider)


def test_a_single_candidate_window_that_times_out_once_is_asked_again(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout"]), LEFT + 600)
    fragments, _ = native(provider, "Only one block.\n", None)
    assert len(provider.requests) == 2 and len(fragments) == 1


def test_a_pdf_window_that_times_out_once_is_asked_again_like_a_text_window(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout"], kind="pdf"), LEFT + 600)
    toc, _ = pdf(provider)
    assert len(provider.requests) == 2 and len(toc) == 1
    assert not provider.named("SECTION_WINDOW_SPLIT")


def test_no_script_costs_a_window_more_than_nine_requests_six_answers_or_a_unit_more_than_three(monkeypatch):
    from collections import Counter
    from itertools import product

    scripts = [*product(["bad", "timeout"], repeat=9), *product(["bad", "cut", "timeout", "ok"], repeat=5)]
    for script in scripts:
        provider = with_time_left(Timing(monkeypatch, script), LEFT + 6000)
        try:
            native(provider)
        except (ModelError, SectionMapError):
            pass
        assert provider.dispatches <= 9, script
        assert sum(step != "timeout" for step in steps(provider)) <= 6, script
        per_unit = Counter(facts.get("part") for facts in provider.named("SECTION_MODEL_REQUEST"))
        assert max(per_unit.values()) <= 3, script
        assert not [e for e in provider.named("SECTION_WINDOW_SPLIT") if e["reason"] == "model_timeout"], script


class Held(Provider):
    """A provider that keeps the `timeout` every request was sent with."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timeouts = []
        monkeypatch = args[0]
        monkeypatch.setattr(Role, "ask", lambda role, system, user, schema, timeout, **kwargs: self.held(
            role, system, user, schema, timeout, kwargs.get("progress")))

    def held(self, role, system, user, schema, timeout, progress):
        self.timeouts.append((timeout, progress))
        return super().ask(role, system, user, schema, timeout)


def test_every_text_request_is_sent_with_all_the_time_left_and_the_progress_rule(monkeypatch):
    provider = with_time_left(Held(monkeypatch, []), 600)
    native(provider)
    provider.models._ask("system", "{}", {"properties": {}}, phase="synthesis", level=1)
    assert [progress for _, progress in provider.timeouts] == ["text", "text"]
    assert all(590 < timeout <= 600 for timeout, _ in provider.timeouts)


def test_a_reply_that_stalls_twice_in_a_synthesis_request_is_a_timeout_not_the_budget(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout", "timeout"]), 600)
    with pytest.raises(ModelError, match="model_timeout"):
        provider.models._ask("system", "{}", {"properties": {}}, phase="synthesis", level=1)


def test_a_reasoning_stall_is_asked_again_by_its_unit_like_any_other_stall(monkeypatch):
    class Reasoning(Timing):
        def ask(self, role, system, user, schema, timeout):
            if self.script and self.script[0] == "timeout":
                self.script.pop(0)
                self.dispatches += 1
                self.requests.append((system, user, "timeout"))
                error = ModelError("model_timeout")
                error.child_end = "reasoning_stall"
                raise error
            return Provider.ask(self, role, system, user, schema, timeout)

    provider = with_time_left(Reasoning(monkeypatch, ["timeout"]), LEFT + 600)
    fragments, _ = native(provider)
    assert len(provider.requests) == 2 and len(fragments) == 1 and not provider.named("SECTION_WINDOW_SPLIT")
    failed, = provider.named("SECTION_MODEL_FAILED")
    assert (failed["reason"], failed["child_end"]) == ("model_timeout", "reasoning_stall")
