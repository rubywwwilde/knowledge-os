"""A source-review answer past the answer limit splits its window, never asked again at its size (SPEC-072, part 2)."""

import pytest

from memory_os import text_source_review as review
from memory_os.description import TYPE_SCHEMA
from memory_os.model_roles import ModelError
from memory_os.text_synthesis import synthesize_text
from test_synthesis_retry import Log, _real
from test_text_route import decoded_rows, synthesized
from test_text_source_review import _empty, _input, _outcome, _ref


def runaway():
    error = ModelError("model_answer_truncated")
    error.child_end = "answer_limit"
    return error


def cut_by_the_provider():
    return ModelError("model_answer_truncated")  # finish_reason `length`: no child_end


class Role:
    """Answers the type request, the synthesis and, in order from `script`, the review requests."""

    name = "fictional-model"

    def __init__(self, script):
        self.script = list(script)
        self.reviews = []

    def ask(self, system, user, schema, timeout, **_):
        if schema is TYPE_SCHEMA:
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "note"}
        if schema is not review.SCHEMA:
            return synthesized(decoded_rows(user))
        self.reviews.append((system, user))
        step = self.script.pop(0) if self.script else None
        if callable(step):
            raise step()
        return _empty() if step is None else step


def describe(monkeypatch, script, source=None):
    role, log = Role(script), Log()
    models, trace = _real(role, log, monkeypatch=monkeypatch)
    body, spans, fragments = _input() if source is None else source
    result = synthesize_text(fragments, models, trace, body=body, spans=spans)
    return result, role, log


def one_passage_input():
    body, spans, fragments = _input()
    keep = fragments["fragment-1"]
    only = {"fragment-1": {**keep, "end_byte": len(body.encode())}}
    cut = body.encode()[:keep["end_byte"]].decode()
    return cut, [{"start_byte": 0, "end_byte": spans[0]["end_byte"], "eligible": False},
                 {**spans[1], "end_byte": len(cut.encode())}], only


def stall():
    error = ModelError("model_timeout")
    error.child_end = "first_content_stall"
    return error


@pytest.mark.parametrize("step", [runaway, cut_by_the_provider], ids=["answer-limit", "length"])
def test_a_review_window_that_runs_away_splits_at_once_and_is_not_asked_again_at_its_size(monkeypatch, step):
    result, role, log = describe(monkeypatch, [step])
    assert result["doc_type"] and len(role.reviews) == 3  # the window, then its two halves: no same-size retry
    assert role.reviews[0][1] != role.reviews[1][1] and role.reviews[1][1] != role.reviews[2][1]
    split, = log.of("TEXT_SOURCE_REVIEW_SUBDIVIDED")
    assert split[1]["reason"] == "model_answer_truncated" and {"window", "first", "last"} <= split[1].keys()
    assert not log.of("SECTION_MODEL_RETRY") and not log.of("TEXT_SOURCE_REVIEW_WITHHELD")


def test_a_one_passage_window_that_runs_away_twice_is_withheld_and_the_description_goes_on(monkeypatch):
    # The window splits at once; its first half is one new passage: asked once more with the retry text, then withheld.
    result, role, log = describe(monkeypatch, [runaway, runaway, runaway])
    assert len(role.reviews) == 4 and not log.of("SECTION_MODEL_RETRY")
    first_half, again = role.reviews[1], role.reviews[2]
    assert first_half[1] == again[1] and again[0] == first_half[0] + review.RETRY + (
        " Rewrite the affected prose as short, complete sentences well within the character limit.")
    rejected = [facts for _, facts in log.of("TEXT_SOURCE_REVIEW_REJECTED")]
    assert [(f["attempt"], f["reason"], f["check"]) for f in rejected] == [
        (1, "model_answer_truncated", "answer_limit"), (2, "model_answer_truncated", "answer_limit")]
    withheld, = log.of("TEXT_SOURCE_REVIEW_WITHHELD")
    assert withheld[1]["passage"] == 1
    complete, = log.of("TEXT_SOURCE_REVIEW_COMPLETE")
    assert complete[1]["unreviewed_passages"] == 1 and result["chapters"]


def test_the_check_of_a_one_passage_rejection_names_the_end_of_the_answer(monkeypatch):
    for step, check in ((runaway, "answer_limit"), (cut_by_the_provider, "answer_truncated")):
        _, _, log = describe(monkeypatch, [runaway, step, step])  # the window splits; its first half fails twice
        assert [f["check"] for _, f in log.of("TEXT_SOURCE_REVIEW_REJECTED")] == [check, check]


def test_a_review_whose_first_window_is_one_passage_and_runs_away_twice_leaves_nothing_to_publish(monkeypatch):
    with pytest.raises(ModelError, match="section_map_invalid"):  # its items are withheld: no guide is left
        describe(monkeypatch, [runaway, runaway], source=one_passage_input())


def test_a_runaway_in_the_agreement_pass_splits_its_window_and_is_not_asked_again_at_its_size(monkeypatch):
    agree = {**_empty(), "outcomes": [{"id": "new", "edit": "add", "row": {
        **_outcome("Lease meters.", _ref("r2", "@row")), "kind": "agreement"}}]}
    result, role, log = describe(monkeypatch, [agree, runaway])
    assert "competing suggestions" not in role.reviews[0][0] and "competing suggestions" in role.reviews[1][0]
    assert len(role.reviews) == 4 and "competing suggestions" in role.reviews[3][0]  # the window and two halves
    split, = log.of("TEXT_SOURCE_REVIEW_SUBDIVIDED")
    assert split[1]["reason"] == "model_answer_truncated" and not log.of("SECTION_MODEL_RETRY")


def test_runaways_past_the_limit_on_unreviewed_passages_end_the_description(monkeypatch):
    # Two passages allow one unreviewed: the window splits, the first half is withheld, the second runs away twice.
    log = Log()
    models, trace = _real(Role([runaway] * 5), log, monkeypatch=monkeypatch)
    body, spans, fragments = _input()
    with pytest.raises(ModelError, match="section_map_invalid"):
        synthesize_text(fragments, models, trace, body=body, spans=spans)
    limit, = [f for _, f in log.of("TEXT_SOURCE_REVIEW_REJECTED") if f.get("check") == "unreviewed_limit"]
    assert limit["unreviewed_passages"] == 2


def test_a_stall_then_a_runaway_inside_one_ask_sends_the_stall_retry_and_then_splits(monkeypatch):
    result, role, log = describe(monkeypatch, [stall, runaway])
    retry, = log.of("SECTION_MODEL_RETRY")
    assert retry[1]["reason"] == "model_timeout" and "child_end" not in retry[1]
    assert len(role.reviews) == 4  # the stall, its retry (the runaway), then the two halves
    split, = log.of("TEXT_SOURCE_REVIEW_SUBDIVIDED")
    assert split[1]["reason"] == "model_answer_truncated"


def test_a_description_publishes_its_note_after_a_one_passage_runaway(tmp_path, monkeypatch):
    from time import monotonic

    from memory_os import door_steps
    from memory_os.model_roles import Role as RealRole
    from test_text_route import TEXT_ROLE, TYPE_ANSWER, discovered, source_item
    from memory_os.text_fragments import FRAGMENT_SCHEMA

    script = [runaway]  # the one passage runs away once and is answered at its second attempt
    reviews = []

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        if schema is review.SCHEMA:
            reviews.append(system)
            if script:
                raise script.pop(0)()
            return _empty()
        if schema == FRAGMENT_SCHEMA:
            return discovered("Maps", "A map.", "The island map is open.")
        return synthesized(decoded_rows(user))

    monkeypatch.setattr(RealRole, "ask", ask)
    item, _ = source_item(tmp_path, "The island map is open.\n".encode())
    events = []
    result = door_steps.describe(item, TEXT_ROLE, lambda importance, name, **facts: events.append((name, facts)),
                                 monotonic() + 30)
    assert result.outcome == "done" and result.note and len(reviews) == 2 and review.RETRY in reviews[1]
    names = [name for name, _ in events]
    assert names.count("TEXT_SOURCE_REVIEW_REJECTED") == 1 and "SECTION_MODEL_RETRY" not in names
