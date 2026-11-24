"""A discovery call that times out is absorbed by one split, within the call limit (SPEC-017, AC-10)."""

import json
import time

import pytest

from memory_os.model_roles import ModelError
from memory_os.model_roles import CALL_SECONDS, DISCOVERY_CALL_SECONDS
from memory_os.section_windows import SectionMapError
from test_discovery_recovery import BODY, Provider, native, pdf


class Timing(Provider):
    """A provider whose `timeout` step is the parent's own timeout of the call, as the transport reports it."""

    def ask(self, role, system, user, schema, timeout):
        if self.script and self.script[0] == "timeout":
            self.script.pop(0)
            self.dispatches += 1
            self.requests.append((system, user, "timeout"))
            error = ModelError("model_timeout")
            error.child_end = "parent_timeout"
            raise error
        return super().ask(role, system, user, schema, timeout)


def with_time_left(provider, seconds):
    provider.models.deadline = time.monotonic() + seconds
    return provider


def test_a_timeout_with_more_than_the_call_limit_left_splits_at_once_and_asks_each_part_once(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout"]), DISCOVERY_CALL_SECONDS + 600)
    fragments, _ = native(provider)
    whole, part1, part2 = provider.requests
    rows = [json.loads(line) for line in whole[1].split("\n")]
    one, two = ([json.loads(line) for line in request[1].split("\n")] for request in (part1, part2))
    assert len(provider.requests) == provider.dispatches == 3  # no same-size retry, no re-send
    assert [row["text"] for row in one + two] == [row["text"] for row in rows]
    assert "".join(row["text"] for row in one + two) == BODY
    (a, b) = fragments.values()  # the two parts' fragments meet at the cut
    assert a["end_byte"] == b["start_byte"] == len("".join(row["text"] for row in one).encode())
    assert b["end_byte"] == len(BODY.encode())
    split, = provider.named("SECTION_WINDOW_SPLIT")
    assert split == {"phase": "discovery", "window": 1, "candidates": 7, "split_after": 3, "reason": "model_timeout"}
    assert not provider.named("SECTION_RECORD_REJECTED") and not provider.named("SECTION_MODEL_RETRY")
    failed, = provider.named("SECTION_MODEL_FAILED")
    assert (failed["reason"], failed["child_end"], failed["window"]) == ("model_timeout", "parent_timeout", 1)
    assert [facts.get("part") for facts in provider.named("SECTION_WINDOW_VALIDATED")] == [1, 2]


def test_a_part_that_also_times_out_ends_the_description_with_the_timeout_reason(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout", "timeout"]), DISCOVERY_CALL_SECONDS + 600)
    with pytest.raises(ModelError, match="model_timeout"):
        native(provider)
    assert len(provider.requests) == 2  # the window and its first part; the other part is never asked
    assert len(provider.named("SECTION_WINDOW_SPLIT")) == 1


def test_a_timeout_with_the_call_limit_or_less_left_ends_with_the_budget_reason_and_is_not_split(monkeypatch):
    for left in (DISCOVERY_CALL_SECONDS - 1, 60):
        provider = with_time_left(Timing(monkeypatch, ["timeout"]), left)
        with pytest.raises(ModelError, match="model_budget"):
            native(provider)
        assert len(provider.requests) == 1 and not provider.named("SECTION_WINDOW_SPLIT")


def test_a_retry_that_times_out_after_a_rejected_first_answer_also_splits(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["bad", "timeout"]), DISCOVERY_CALL_SECONDS + 600)
    fragments, _ = native(provider)
    assert len(provider.requests) == 4 and len(fragments) == 2  # first answer, the retry, two parts
    assert len(provider.named("SECTION_RECORD_REJECTED")) == 1  # the timeout is not a rejected record
    split, = provider.named("SECTION_WINDOW_SPLIT")
    assert split["reason"] == "model_timeout"
    assert [(r.get("part"), r.get("attempt")) for r in provider.named("SECTION_MODEL_REQUEST")] == [
        (None, None), (None, 2), (1, None), (2, None)]


def test_a_part_that_times_out_after_its_own_rejected_answer_ends_the_description(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout", "bad", "timeout"]), DISCOVERY_CALL_SECONDS + 600)
    with pytest.raises(ModelError, match="model_timeout"):
        native(provider)
    assert len(provider.requests) == 3


def test_a_single_candidate_window_that_times_out_ends_with_the_timeout_reason(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout"]), DISCOVERY_CALL_SECONDS + 600)
    with pytest.raises(ModelError, match="model_timeout"):
        native(provider, "Only one block.\n", None)
    assert len(provider.requests) == 1 and not provider.named("SECTION_WINDOW_SPLIT")


def test_a_pdf_window_that_times_out_is_split_like_a_text_window(monkeypatch):
    provider = with_time_left(Timing(monkeypatch, ["timeout"], kind="pdf"), DISCOVERY_CALL_SECONDS + 600)
    toc, _ = pdf(provider)
    assert len(provider.requests) == 3 and len(toc) == 2
    assert provider.named("SECTION_WINDOW_SPLIT")[0]["reason"] == "model_timeout"


def test_no_script_with_timeouts_costs_more_than_six_requests_per_window(monkeypatch):
    from itertools import product

    for script in product(["bad", "cut", "timeout", "ok"], repeat=6):
        provider = with_time_left(Timing(monkeypatch, script), DISCOVERY_CALL_SECONDS + 6000)
        try:
            native(provider)
        except (ModelError, SectionMapError):
            pass
        assert provider.dispatches <= 6, script


class Held(Provider):
    """A provider whose reply takes `("hold", seconds)`: it returns when the limit it was sent with allows it, else the
    parent's own timeout ends the call, as the transport reports it. `timeouts` keeps the limit of every request."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timeouts = []

    def ask(self, role, system, user, schema, timeout):
        self.timeouts.append(timeout)
        if self.script and isinstance(self.script[0], tuple):
            _, seconds = self.script.pop(0)
            if seconds > timeout:
                self.dispatches += 1
                self.requests.append((system, user, "timeout"))
                error = ModelError("model_timeout")
                error.child_end = "parent_timeout"
                raise error
        return super().ask(role, system, user, schema, timeout)


def test_the_limits_are_90_seconds_for_every_request_and_120_for_discovery():
    assert (CALL_SECONDS, DISCOVERY_CALL_SECONDS) == (90, 120)


def test_a_discovery_request_is_sent_with_the_discovery_limit_and_a_synthesis_request_with_90(monkeypatch):
    provider = with_time_left(Held(monkeypatch, []), 600)
    native(provider)
    assert provider.timeouts == [DISCOVERY_CALL_SECONDS]
    provider.models._ask("system", "{}", {"properties": {}}, phase="synthesis", level=1)
    assert provider.timeouts == [DISCOVERY_CALL_SECONDS, CALL_SECONDS]
    provider = with_time_left(Held(monkeypatch, []), 100)  # the time left is the smaller limit
    native(provider)
    assert provider.timeouts[0] < 101


def test_a_discovery_reply_held_for_100_seconds_is_used_where_at_90_it_would_have_split(monkeypatch):
    provider = with_time_left(Held(monkeypatch, [("hold", 100)]), DISCOVERY_CALL_SECONDS + 600)
    fragments, _ = native(provider)
    assert len(provider.requests) == 1 and not provider.named("SECTION_WINDOW_SPLIT") and fragments
    assert not provider.named("SECTION_MODEL_FAILED")


def test_a_discovery_reply_held_past_120_seconds_is_split_once(monkeypatch):
    provider = with_time_left(Held(monkeypatch, [("hold", 121)]), DISCOVERY_CALL_SECONDS + 600)
    fragments, _ = native(provider)
    failed, = provider.named("SECTION_MODEL_FAILED")
    assert failed["reason"] == "model_timeout"
    split, = provider.named("SECTION_WINDOW_SPLIT")
    assert split["reason"] == "model_timeout" and len(provider.requests) == 3 and len(fragments) == 2


def test_a_discovery_reply_held_past_120_seconds_with_120_or_less_left_ends_with_the_budget_reason(monkeypatch):
    provider = with_time_left(Held(monkeypatch, [("hold", 121)]), DISCOVERY_CALL_SECONDS - 1)
    with pytest.raises(ModelError, match="model_budget"):
        native(provider)
    assert not provider.named("SECTION_WINDOW_SPLIT")


def test_a_synthesis_reply_held_for_100_seconds_still_times_out_at_90(monkeypatch):
    provider = with_time_left(Held(monkeypatch, [("hold", 100)]), 600)
    with pytest.raises(ModelError, match="model_timeout"):
        provider.models._ask("system", "{}", {"properties": {}}, phase="synthesis", level=1)
    assert provider.timeouts == [CALL_SECONDS]
