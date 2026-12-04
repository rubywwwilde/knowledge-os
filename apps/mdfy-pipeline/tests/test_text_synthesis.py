import json
from types import SimpleNamespace

import pytest

from memory_os import section_models, text_synthesis
from memory_os.description import TYPE_SCHEMA
from memory_os.model_roles import ModelError
from memory_os.section_models import _json_line
from memory_os.text_synthesis import synthesize_text


def _entry(number, quote=None, summary="A short explanation."):
    key = f"fragment-{number}"
    quote = quote or f"Consider case {number}."
    link = {"fragment_id": key, "start_byte": number * 1000,
            "end_byte": number * 1000 + len(quote.encode()), "source": "native", "quote": quote}
    return {"title": f"Passage {number}", "summary": summary, "claims": [],
            "passages": [link], "time_cues": [{"literal": "LOCAL", "evidence": [link]}]}


def _chapter(*references):
    return {
        "title": "The irrigation plan", "summary": "The discussion returns to access for growers.",
        "fragment_ids": [ref.split(":")[0] for ref in references],
        "evidence": list(references), "concepts": [],
    }


def _guide(*references, outcomes=None):
    return {"chapters": [_chapter(*references)],
            "synthesis": {"overview": [{"statement": "Growers discussed access.", "evidence": list(references)}],
                          "outcomes": outcomes or []}}


class _Model:
    roles = SimpleNamespace(text="fictional-model")

    def __init__(self, answer=None):
        self.answer = answer
        self.calls = []

    def _ask(self, prompt, user, schema, **trace):
        rows = [json.loads(row) for row in user.splitlines()]
        self.calls.append((rows, trace))
        if trace.get("editorial"):
            chapters = [candidate["id"] for row in rows for candidate in row["chapters"]]
            overview = [candidate["id"] for row in rows for candidate in row["overview"]]
            response = {
                "chapters": [{"title": "Irrigation", "summary": "Access for growers.",
                              "candidates": list(dict.fromkeys([chapters[0], chapters[-1]])),
                              "concepts": [], "grounded_concepts": []}],
                "synthesis": {"overview": [{"statement": "Growers discussed access.",
                                            "candidates": list(dict.fromkeys([overview[0], overview[-1]]))}],
                              "outcomes": []},
            }
        elif self.answer is None:
            # Keep the first and last available real references so repeated reduction
            # must carry evidence and physical coverage through more than one level.
            quotes = [ref for row in rows for ref in row["quotes"]]
            response = _guide(*dict.fromkeys([quotes[0], quotes[-1]]))
        else:
            response = self.answer
        if trace["final_round"]:
            response = {**response, "doc_type": "meeting_notes", "topic": "Grower access",
                        "summary": "Growers discussed access.", "tags": [],
                        "people": [], "organizations": [], "places": []}
        return response


def _trace(*args, **facts):
    pass


def test_synthesis_links_return_and_omits_unsupported_optional_fields():
    fragments = {"fragment-1": _entry(1), "fragment-2": _entry(2),
                 "fragment-3": _entry(3, "Reva: I will send the plan by Friday.")}
    outcome = {
        "kind": "action", "statement": "Reva will send the plan.",
        "modality": "confirmed", "certainty": "explicit", "evidence": ["fragment-3:1"],
        "attribution": {"value": "Unseen speaker", "evidence": ["unknown:1"]},
        "actor": {"value": "Reva", "evidence": ["fragment-3:1"]},
        "due": {"value": "by Tuesday", "evidence": ["fragment-3:1"]},
    }
    answer = _guide("fragment-3:1", "fragment-1:1", outcomes=[outcome])
    answer["chapters"][0]["concepts"] = [
        {"label": "A different subject", "evidence": ["fragment-2:1"]},
    ]
    model = _Model(answer)
    result = synthesize_text(fragments, model, _trace)
    chapter, = result["chapters"]
    assert chapter["fragment_ids"] == ["fragment-1", "fragment-3"]
    assert "concepts" not in chapter
    action, = result["synthesis"]["outcomes"]
    assert action["actor"]["value"] == "Reva"
    assert "due" not in action and "attribution" not in action
    assert "tags" not in result and result["enriched_by"] == "fictional-model"
    rows, _ = model.calls[0]
    assert rows[2]["quotes"] == {"fragment-3:1": "Reva: I will send the plan by Friday."}
    assert "LOCAL" not in json.dumps(rows)


def test_outcome_cannot_borrow_qualifiers_from_an_unlinked_passage():
    fragments = {"fragment-1": _entry(1, "Reva will submit the irrigation plan."),
                 "fragment-2": _entry(2, "The survey is due by Friday.")}
    outcome = {
        "kind": "action", "statement": "Reva will submit the irrigation plan.",
        "modality": "confirmed", "certainty": "explicit", "evidence": ["fragment-1:1"],
        "attribution": None, "actor": {"value": "Reva", "evidence": ["fragment-1:1"]},
        "due": {"value": "by Friday", "evidence": ["fragment-2:1"]},
    }
    answer = _guide("fragment-1:1", "fragment-2:1", outcomes=[outcome])
    result = synthesize_text(fragments, _Model(answer), _trace)
    action, = result["synthesis"]["outcomes"]
    assert "actor" in action and "due" not in action


def test_reduction_makes_progress_across_levels_with_end_to_end_evidence(monkeypatch):
    monkeypatch.setattr(text_synthesis.text_editorial, "build_plan", lambda records, **kwargs: (" " * 4001, {}))
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 4000)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 4000)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 1999)
    fragments = {f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 52,
                                              "Background. " * 30)
                 for number in range(1, 51)}
    model = _Model()
    result = synthesize_text(fragments, model, _trace)
    original = [row["fragment_id"] for rows, _ in model.calls for row in rows if "fragment_id" in row]
    assert original == list(fragments)
    rows, trace = model.calls[-1]
    assert trace["final_round"] and trace["level"] >= 3
    assert rows[0]["first"] == 1 and rows[-1]["last"] == 50
    chapter, = result["chapters"]
    assert chapter["fragment_ids"] == ["fragment-1", "fragment-50"]
    assert chapter["evidence"][-1] == fragments["fragment-50"]["passages"][0]


def test_incidental_only_intermediate_can_keep_coverage_without_inventing_a_topic(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 2000)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 2000)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 999)
    fragments = {
        f"fragment-{number}": _entry(number, "Incidental. " * 35, "Background. " * 30)
        for number in range(1, 3)
    }
    fragments["fragment-3"] = _entry(3, "Substantive. " * 35, "Finding. " * 40)

    class Model(_Model):
        def _ask(self, prompt, user, schema, **trace):
            if not trace["final_round"]:
                assert trace["first"] == 1 and trace["last"] == 2
                self.calls.append(([json.loads(row) for row in user.splitlines()], trace))
                return {"chapters": [], "synthesis": {"overview": [], "outcomes": []}}
            return super()._ask(prompt, user, schema, **trace)

    model = Model()
    result = synthesize_text(fragments, model, _trace)
    final, _ = model.calls[-1]
    assert final[0]["first"] == 1 and final[0]["last"] == 2 and not final[0]["quotes"]
    assert result["chapters"][0]["fragment_ids"] == ["fragment-3"]


@pytest.mark.parametrize("bad_field", ["fragment_ids", "overview evidence"])
def test_invalid_required_references_fail_the_description(bad_field):
    answer = _guide("fragment-1:1")
    if bad_field == "fragment_ids":
        answer["chapters"][0]["fragment_ids"] = ["fragment-2"]
    else:
        answer["synthesis"]["overview"][0]["evidence"] = ["fragment-2:1"]
    with pytest.raises(ModelError, match="section_map_invalid"):
        synthesize_text({"fragment-1": _entry(1)}, _Model(answer), _trace)


class _ExpandedModel(_Model):
    def __init__(self, oversized_range):
        super().__init__()
        self.oversized_range = oversized_range

    def _ask(self, prompt, user, schema, **trace):
        answer = super()._ask(prompt, user, schema, **trace)
        if not trace["final_round"] and (trace["first"], trace["last"]) == self.oversized_range:
            first = answer["synthesis"]["overview"][0]
            answer["synthesis"]["overview"].extend(
                {"statement": f"Observation {number}. " + "Additional detail. " * 28,
                 "evidence": first["evidence"]}
                for number in range(3)
            )
        return answer


def test_oversized_intermediate_subdivides_and_keeps_original_evidence(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 3480)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 3480)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 1739)
    fragments = {
        f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 48,
                                    "Background. " * 29)
        for number in range(1, 6)
    }
    model = _ExpandedModel((1, 3))
    result = synthesize_text(fragments, model, _trace)

    assert [(trace["first"], trace["last"]) for _, trace in model.calls[:3]] == [
        (1, 3), (2, 3), (4, 5),
    ]
    rows, trace = model.calls[-1]
    assert trace["final_round"] and rows[0]["first"] == 1 and rows[-1]["last"] == 5
    assert any(row["quotes"].get("fragment-3:1") == fragments["fragment-3"]["passages"][0]["quote"]
               for rows, _ in model.calls[1:] for row in rows)
    assert result["chapters"][0]["evidence"][-1] == fragments["fragment-5"]["passages"][0]


def test_subdivision_detects_no_progress_without_retrying_same_group(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 2000)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 2000)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 999)
    fragments = {
        f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 48,
                                    "Background. " * 29)
        for number in range(1, 4)
    }
    model = _ExpandedModel((1, 2))
    with pytest.raises(ModelError, match="section_map_limit"):
        synthesize_text(fragments, model, _trace)
    assert len(model.calls) == 1


def test_oversized_singleton_stops_without_bypassing_the_cap(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 2000)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 2000)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 999)
    fragments = {
        f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 80,
                                    "Background. " * 30)
        for number in range(1, 3)
    }
    model = _ExpandedModel((1, 1))
    with pytest.raises(ModelError, match="section_map_limit"):
        synthesize_text(fragments, model, _trace)
    assert len(model.calls) == 1


@pytest.mark.parametrize("count", [35, 75])
def test_initial_fan_in_shrinks_only_when_whole_text_requires_reduction(count):
    fragments = {
        f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 48,
                                    "Background. " * 29)
        for number in range(1, count + 1)
    }
    model = _Model()
    synthesize_text(fragments, model, _trace)
    if count == 35:
        assert len(model.calls) == 1 and model.calls[0][1]["final_round"]
    else:
        intermediates = [rows for rows, trace in model.calls if trace["level"] == 1 and not trace["final_round"]]
        assert len(intermediates) > 1
        assert all(len("\n".join(_json_line(row) for row in rows)) <= text_synthesis.INITIAL_GROUP_TARGET
                   for rows in intermediates)


@pytest.mark.parametrize(("first_error", "leaf_error", "expected_error"), [
    ("model_timeout", None, None),
    ("model_timeout", "model_timeout", "model_timeout"),
    ("model_timeout", "model_budget", "model_budget"),
    ("model_budget", None, "model_budget"),
])
def test_intermediate_timeout_gets_only_smaller_attempts_on_the_same_budget(
    monkeypatch, first_error, leaf_error, expected_error,
):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 2450)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 2450)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 1224)
    fragments = {
        f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 48,
                                    "Background. " * 29)
        for number in range(1, 4)
    }

    class Model(_Model):
        def _ask(self, prompt, user, schema, **trace):
            answer = super()._ask(prompt, user, schema, **trace)
            span = trace["first"], trace["last"]
            if not trace["final_round"] and span == (1, 2):
                raise ModelError(first_error)
            if not trace["final_round"] and span == (1, 1) and leaf_error:
                raise ModelError(leaf_error)
            return answer

    model = Model()
    if expected_error:
        with pytest.raises(ModelError, match=expected_error):
            synthesize_text(fragments, model, _trace)
        assert len(model.calls) == (1 if first_error == "model_budget" else 2)
    else:
        result = synthesize_text(fragments, model, _trace)
        assert [(facts["first"], facts["last"]) for _, facts in model.calls[:3]] == [(1, 2), (1, 1), (2, 2)]
        assert model.calls[-1][1]["final_round"]
        assert result["chapters"][0]["fragment_ids"] == ["fragment-1", "fragment-3"]


def test_grouped_final_also_reviews_unabridged_native_source(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 2450)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 2450)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 1224)
    fragments = {}
    lines = []
    cursor = 0
    for number in range(1, 9):
        quoted = f"Case {number} contains a measurement."
        source = quoted + "\n" + f"Unabridged detail {number}.\n"
        entry = _entry(number, quoted, "Background. " * 27)
        end = cursor + len(source.encode())
        entry.update(start_byte=cursor, end_byte=end)
        entry["passages"][0].update(start_byte=cursor, end_byte=cursor + len(quoted.encode()))
        fragments[f"fragment-{number}"] = entry
        lines.append(source)
        cursor = end
    body = "".join(lines)

    class Model(_Model):
        def _ask(self, prompt, user, schema, **trace):
            if schema is TYPE_SCHEMA:  # the type request (SPEC-071) is no synthesis request
                return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "note"}
            if not trace.get("source_review"):
                return super()._ask(prompt, user, schema, **trace)
            rows = [json.loads(row) for row in user.splitlines()]
            self.calls.append((rows, trace))
            return {
                "chapters": [], "outcomes": [], "overview": [], "catalog": None,
                "concepts": [{"label": "Eighth case detail",
                              "evidence": [{"row": "r8", "quote": "Unabridged detail 8."}]}],
            }

    model = Model()
    synthesize_text(fragments, model, _trace, body=body,
                    spans=[{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}])
    assert any(not facts["final_round"] for _, facts in model.calls)
    assert model.calls[-2][1]["final_round"]
    rows, facts = model.calls[-1]
    assert facts["source_review"] and "".join(row["text"] for row in rows[:-1]) == body
    concept, = fragments["fragment-8"]["concepts"]
    evidence, = concept["evidence"]
    assert evidence["quote"] == "Unabridged detail 8."
    assert body.encode()[evidence["start_byte"]:evidence["end_byte"]] == b"Unabridged detail 8."
