import json
from types import SimpleNamespace

import pytest

from memory_os import text_editorial, text_synthesis
from memory_os.model_roles import ModelError
from memory_os.text_synthesis import _Record, _editorial


def _record(ordinal):
    identifier = f"fragment-{ordinal}"
    ref = f"{identifier}:1"
    quote = f"RAW_SENTINEL_{ordinal}. Reva: I will deliver by Friday."
    evidence = {ref: {"fragment_id": identifier, "start_byte": ordinal * 100,
                      "end_byte": ordinal * 100 + len(quote), "source": "native", "quote": quote}}
    chapter = {
        "title": "Irrigation", "summary": "How the plan will be delivered.",
        "evidence": [ref], "fragment_ids": [identifier],
        "concepts": [{"label": "Delivery", "evidence": [ref]}],
    }
    outcome = {"kind": "action", "statement": "Reva will deliver the plan.",
               "modality": "confirmed", "certainty": "explicit", "evidence": [ref],
               "actor": {"value": "Reva", "evidence": [ref]},
               "due": {"value": "by Friday", "evidence": [ref]}}
    overview = {"statement": "Delivery is planned.", "evidence": [ref]}
    contribution = {"chapters": [chapter], "synthesis": {"overview": [overview], "outcomes": [outcome]}}
    return _Record(ordinal, ordinal, "unused original payload", evidence, contribution)


def _answer():
    return {
        "doc_type": "meeting_notes", "topic": "Irrigation", "summary": "The topic was irrigation.",
        "tags": [], "people": ["Reva"], "organizations": [], "places": [],
        "chapters": [{"title": "Shared delivery plan", "summary": "Delivery of the irrigation plan.",
                      "candidates": ["c2", "c1"], "concepts": ["Delivery"], "grounded_concepts": []}],
        "synthesis": {
            "overview": [{"statement": "Delivery is planned.", "candidates": ["s1", "s2"]}],
            "outcomes": ["o2"],
        },
    }


class _Model:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def _ask(self, prompt, user, schema, **facts):
        self.calls.append((user, facts))
        return self.answer


def _trace(*args, **facts):
    pass


def test_editorial_wire_only_sends_compact_candidates_and_restores_exact_support():
    records = [_record(1), _record(2)]
    model = _Model(_answer())
    result = _editorial(records, model, _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    payload, facts = model.calls[0]
    rows = list(map(json.loads, payload.splitlines()))
    assert facts["final_round"] == facts["editorial"] == 1
    assert [row["first"] for row in rows] == [1, 2]
    assert "start_byte" not in payload and '"quotes"' not in payload
    assert rows[1]["outcomes"][0]["due"] == "by Friday"
    chapter, = result["chapters"]
    assert chapter["fragment_ids"] == ["fragment-1", "fragment-2"]
    assert chapter["concepts"][0]["label"] == "Delivery"
    assert len(chapter["concepts"][0]["evidence"]) == 2
    picked, = result["synthesis"]["outcomes"]
    assert picked["kind"] == "action" and picked["certainty"] == "explicit"
    assert picked["due"]["evidence"] == picked["actor"]["evidence"] == list(records[1].evidence.values())


@pytest.mark.parametrize("candidate", ["missing", "c1", ["o2", "o2"]])
def test_editorial_rejects_invented_cross_kind_or_duplicate_outcomes(candidate):
    records = [_record(1), _record(2)]
    answer = _answer()
    answer["synthesis"]["outcomes"] = [candidate] if isinstance(candidate, str) else candidate
    with pytest.raises(ModelError, match="section_map_invalid"):
        _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)


def test_unprocessed_or_oversized_plan_stays_on_normal_hierarchy(monkeypatch):
    processed = _record(1)
    unprocessed = SimpleNamespace(contribution=None)
    assert text_editorial.build_plan([processed, unprocessed]) is None
    model = _Model(_answer())
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 100)
    assert _editorial([processed], model, _trace, {"fragment-1": 1}, 2) is None
    assert not model.calls


def _agreement_record():
    record = _record(2)
    action = record.contribution["synthesis"]["outcomes"][0]
    action.update(kind="agreement", statement="Both participants endorsed the planting method.")
    ref = action["evidence"][0]
    record.evidence[ref]["quote"] = (
        "Reva: Use the sloping plots. Sol: I prefer the level plots. "
        "Yes, keeping extra water available is the goal."
    )
    return record


def test_reviewed_agreement_can_support_narrow_overview_without_publishing_broad_outcome():
    records = [_record(1), _agreement_record()]
    answer = _answer()
    answer["synthesis"] = {
        "overview": [{"statement": "Sol endorsed the water reserve goal and preferred the level plots.",
                      "candidates": ["o2"]}],
        "outcomes": [],
    }
    model = _Model(answer)
    result = _editorial(records, model, _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    rows = list(map(json.loads, model.calls[0][0].splitlines()))
    assert rows[0]["outcomes"][0]["source_quotes"] == [records[0].evidence["fragment-1:1"]["quote"]]
    assert rows[1]["outcomes"][0]["source_quotes"] == [records[1].evidence["fragment-2:1"]["quote"]]
    assert "outcomes" not in result["synthesis"]
    assert result["synthesis"]["overview"][0]["evidence"] == list(records[1].evidence.values())


@pytest.mark.parametrize("field", ["outcomes", "overview"])
def test_agreement_without_complete_quote_budget_cannot_be_selected(monkeypatch, field):
    monkeypatch.setattr(text_editorial, "QUOTE_BUDGET", 25)
    records = [_record(1), _agreement_record()]
    answer = _answer()
    if field == "overview":
        answer["synthesis"]["outcomes"] = []
        answer["synthesis"]["overview"][0]["candidates"] = ["o2"]
    model = _Model(answer)
    with pytest.raises(ModelError, match="section_map_invalid"):
        _editorial(records, model, _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    assert "source_quotes" not in model.calls[0][0]


def test_chapter_concept_must_belong_to_a_selected_candidate():
    records = [_record(1), _record(2)]
    records[1].contribution["chapters"][0]["concepts"][0]["label"] = "A different concept"
    answer = _answer()
    answer["chapters"][0]["candidates"] = ["c1"]
    answer["chapters"][0]["concepts"] = ["A different concept"]
    with pytest.raises(ModelError, match="section_map_invalid"):
        _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)


@pytest.mark.parametrize("kind", ["goal", "action", "proposal", "open_question"])
def test_overview_can_cite_existing_non_agreement_outcomes(kind):
    records = [_record(1), _record(2)]
    candidate = records[1].contribution["synthesis"]["outcomes"][0]
    candidate["kind"] = kind
    answer = _answer()
    answer["synthesis"]["overview"][0]["candidates"] = ["o2"]
    result = _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    assert result["synthesis"]["overview"][0]["evidence"] == list(records[1].evidence.values())
    assert result["synthesis"]["outcomes"][0]["kind"] == kind


@pytest.mark.parametrize("candidate", ["o3", "c1"])
def test_overview_cannot_cite_missing_or_wrong_kind_candidate(candidate):
    records = [_record(1), _record(2)]
    answer = _answer()
    answer["synthesis"]["overview"][0]["candidates"] = [candidate]
    with pytest.raises(ModelError, match="section_map_invalid"):
        _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)


def test_instruction_without_review_quotes_is_only_eligible_for_overview(monkeypatch):
    monkeypatch.setattr(text_editorial, "QUOTE_BUDGET", 0)
    records = [_record(1), _record(2)]
    action = records[1].contribution["synthesis"]["outcomes"][0]
    action.pop("actor")
    action["modality"] = "Instruction"
    answer = _answer()
    answer["synthesis"]["overview"][0]["candidates"] = ["o2"]
    with pytest.raises(ModelError, match="section_map_invalid"):
        _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    answer["synthesis"]["outcomes"] = []
    result = _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    assert result["synthesis"]["overview"][0]["evidence"] == list(records[1].evidence.values())


@pytest.mark.parametrize("chosen", ["e2", "e100"])
def test_editorial_rejects_invented_or_out_of_chapter_concept_support(chosen):
    answer = _answer()
    chapter = answer["chapters"][0]
    chapter["candidates"] = ["c1"]
    chapter["grounded_concepts"] = [{"label": "Staging contrasted with delivery", "evidence": [chosen]}]
    with pytest.raises(ModelError, match="section_map_invalid"):
        _editorial([_record(1), _record(2)], _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)


def test_editorial_recovers_omitted_concept_from_exact_chapter_support():
    records = [_record(1), _record(2)]
    records[0].evidence["fragment-1:1"]["quote"] = "Compare staging the plan with delivering it."
    answer = _answer()
    chapter = answer["chapters"][0]
    chapter["grounded_concepts"] = [{"label": "Staging versus delivery", "evidence": ["e1"]}]
    model = _Model(answer)
    result = _editorial(records, model, _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    row = json.loads(model.calls[0][0].splitlines()[0])
    assert row["chapters"][0]["concept_support"][0] == {
        "id": "e1", "quote": "Compare staging the plan with delivering it.",
    }
    assert result["chapters"][0]["concepts"][1] == {
        "label": "Staging versus delivery", "evidence": list(records[0].evidence.values()),
    }
