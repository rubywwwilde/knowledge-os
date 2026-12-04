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


@pytest.mark.parametrize("candidate, kept", [("missing", 0), ("c1", 0), (["o2", "o2"], 1)])
def test_editorial_drops_invented_cross_kind_or_duplicate_outcomes(candidate, kept):
    records = [_record(1), _record(2)]
    answer = _answer()
    answer["synthesis"]["outcomes"] = [candidate] if isinstance(candidate, str) else candidate
    result = _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    assert len(result["synthesis"].get("outcomes", [])) == kept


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
    if field == "overview":  # the only statement cited an unreviewed agreement: none is left, the guide is refused
        with pytest.raises(ModelError, match="section_map_invalid"):
            _editorial(records, model, _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    else:  # the outcome is dropped; the rest is kept
        result = _editorial(records, model, _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
        assert not result["synthesis"].get("outcomes")
    assert "source_quotes" not in model.calls[0][0]


def test_a_concept_that_does_not_belong_to_a_selected_candidate_is_dropped():
    records = [_record(1), _record(2)]
    records[1].contribution["chapters"][0]["concepts"][0]["label"] = "A different concept"
    answer = _answer()
    answer["chapters"][0]["candidates"] = ["c1"]
    answer["chapters"][0]["concepts"] = ["A different concept"]
    result = _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    assert not result["chapters"][0].get("concepts")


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
    result = _editorial(records, _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    assert not result["synthesis"].get("outcomes")  # the outcome needs quotes it has not: dropped
    assert result["synthesis"]["overview"][0]["evidence"] == list(records[1].evidence.values())


@pytest.mark.parametrize("chosen", ["e2", "e100"])
def test_editorial_drops_an_invented_or_out_of_chapter_concept_support(chosen):
    answer = _answer()
    chapter = answer["chapters"][0]
    chapter["candidates"] = ["c1"]
    chapter["grounded_concepts"] = [{"label": "Staging contrasted with delivery", "evidence": [chosen]}]
    result = _editorial([_record(1), _record(2)], _Model(answer), _trace, {"fragment-1": 1, "fragment-2": 2}, 2)
    assert [concept["label"] for concept in result["chapters"][0].get("concepts", [])] == ["Delivery"]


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


# --- SPEC-077: the final editorial answer keeps what it may and drops what it may not --------------------------

def _plan_indexes():
    ref = lambda n: {"fragment_id": f"f{n}", "start_byte": n, "end_byte": n + 1}  # noqa: E731
    return {
        "chapters": {
            "c1": {"evidence": ["r1"], "fragment_ids": ["f1"], "concepts": [{"label": "A", "evidence": ["r1"]}]},
            "c2": {"evidence": ["r2"], "fragment_ids": ["f2"], "concepts": [{"label": "B", "evidence": ["r2"]}]},
            "c3": {"evidence": ["r3"], "fragment_ids": ["f3"]},
        },
        "overview": {"s1": {"evidence": ["r1"]}, "s2": {"evidence": ["r2"]}},
        "outcomes": {"o1": {"kind": "action", "actor": {"value": "x"}, "evidence": ["r1"]},
                     "o2": {"kind": "agreement", "evidence": ["r2"]},
                     "o3": {"kind": "agreement", "evidence": ["r3"]},
                     "o4": {"kind": "action", "evidence": ["r1"]}},
        "reviewed_outcomes": {"o3"},
        "concept_support": {"e1": ("c1", "r1"), "e2": ("c2", "r2")},
        "facts": {},
    }


def _picked(candidates, **fields):
    return {"title": "T", "summary": "S", "candidates": candidates, "concepts": [], "grounded_concepts": [], **fields}


def _resolve(chapters, overview=None, outcomes=()):
    answer = {"chapters": chapters, "synthesis": {
        "overview": overview or [{"statement": "O", "candidates": ["s1"]}], "outcomes": list(outcomes)}}
    return text_editorial.resolve_choices(answer, _plan_indexes(), ())


@pytest.mark.parametrize("chapters, overview, outcomes, expected", [
    ([_picked(["c1", "c9"])], None, [], {("unknown_candidate", "chapters"): 1}),
    ([_picked(["c1", "c1"])], None, [], {("repeated_candidate", "chapters"): 1}),
    ([_picked(["c1"], concepts=["A", "Z"])], None, [], {("foreign_concept", "concepts"): 1}),
    ([_picked(["c1"], concepts=["A", "A"])], None, [], {("concept_repeated", "concepts"): 1}),
    ([_picked(["c1"], grounded_concepts=[{"label": "G", "evidence": ["e1", "e1"]}])], None, [],
     {("concept_repeated", "concept_support"): 1}),
    ([_picked(["c1"], grounded_concepts=[{"label": "G", "evidence": ["e1", "e2"]}])], None, [],
     {("foreign_support", "concept_support"): 1}),
    ([_picked(["c1"], concepts=["A"], grounded_concepts=[{"label": "A", "evidence": ["e1"]}])], None, [],
     {("concept_repeated", "concepts"): 1}),
    ([_picked(["c1"])], [{"statement": "O", "candidates": ["s1", "o2"]}], [],
     {("unreviewed_agreement", "overview"): 1}),
    ([_picked(["c1"])], None, ["o4", "o1"], {("outcome_unreviewed", "outcomes"): 1}),
    ([_picked(["c9"]), _picked(["c1"])], None, [],
     {("unknown_candidate", "chapters"): 1, ("no_candidate_left", "chapters"): 1}),
    ([_picked(["c1"])], [{"statement": "O", "candidates": ["o2"]}, {"statement": "P", "candidates": ["s1"]}], [],
     {("unreviewed_agreement", "overview"): 1, ("no_candidate_left", "overview"): 1}),
    ([_picked(["c1"], grounded_concepts=[{"label": "G", "evidence": ["e2"]}])], None, [],
     {("foreign_support", "concept_support"): 1, ("no_candidate_left", "concepts"): 1}),
])
def test_each_kind_of_slip_is_dropped_and_counted_and_the_rest_is_kept(chapters, overview, outcomes, expected):
    choices, drops = _resolve(chapters, overview, outcomes)
    assert dict(drops) == expected
    assert choices["chapters"] and choices["synthesis"]["overview"]  # what remains is restored
    assert choices["chapters"][-1]["evidence"] == ["r1"]


def test_a_kept_part_keeps_its_evidence_and_a_dropped_one_takes_only_what_depends_on_it():
    choices, drops = _resolve(
        [_picked(["c1", "c2", "c9"], concepts=["A", "B", "Z"],
                 grounded_concepts=[{"label": "G", "evidence": ["e1", "e2", "e1"]}])],
        [{"statement": "O", "candidates": ["s2", "s1", "s2"]}], ["o1", "o1", "o4", "o9"])
    chapter, = choices["chapters"]
    assert chapter["evidence"] == ["r1", "r2"] and chapter["fragment_ids"] == ["f1", "f2"]
    assert [item["label"] for item in chapter["concepts"]] == ["A", "B", "G"]
    assert chapter["concepts"][2]["evidence"] == ["r1", "r2"]
    assert choices["synthesis"]["overview"][0]["evidence"] == ["r2", "r1"]
    assert [item["evidence"] for item in choices["synthesis"]["outcomes"]] == [["r1"]]
    assert drops.total == 7  # c9, Z, e1 (repeated), s2 (repeated), o1 (repeated), o4 (unreviewed), o9
    assert ("concept_repeated", "concept_support") in drops


def test_a_chapter_dropped_for_having_no_candidate_left_counts_its_facts_as_omitted():
    indexes = _plan_indexes()
    answer = {"chapters": [_picked(["c9"], facts=["x1", "x2"]), _picked(["c1"])],
              "synthesis": {"overview": [{"statement": "O", "candidates": ["s1"]}], "outcomes": []}}
    text_editorial.resolve_choices(answer, indexes, ())
    assert indexes["omitted_facts"] == 2


def test_the_drop_lines_and_the_validated_line_carry_their_counts_for_text_and_speech():
    from memory_os.speech.brief import SpeechBrief

    for options in (None, SpeechBrief(4, 4)):
        records = [_record(1), _record(2)]
        answer = _answer()
        answer["chapters"][0]["candidates"] = ["c2", "c1", "c9"]
        answer["synthesis"]["outcomes"] = ["o2", "o2", "o7"]
        if options is not None:
            answer["synthesis"]["overview"][0]["kind"] = None
        events = []
        result = _editorial(records, _Model(answer), lambda importance, name, **facts: events.append((name, facts)),
                            {"fragment-1": 1, "fragment-2": 2}, 2, options=options)
        dropped = [facts for name, facts in events if name == "TEXT_EDITORIAL_DROPPED"]
        assert {(f["check"], f["field"], f["count"]) for f in dropped} == {
            ("unknown_candidate", "chapters", 1), ("repeated_candidate", "outcomes", 1),
            ("unknown_candidate", "outcomes", 1)}
        assert all({"level", "first", "last", "attempt"} <= f.keys() and f["attempt"] == 1 for f in dropped)
        validated, = [facts for name, facts in events if name == "TEXT_SYNTHESIS_VALIDATED"]
        assert validated["count"] == 3
        assert [name for name, _ in events].index("TEXT_EDITORIAL_DROPPED") < [n for n, _ in events].index(
            "TEXT_SYNTHESIS_VALIDATED")
        assert set(result["chapters"][0]["fragment_ids"]) == {"fragment-1", "fragment-2"}


def test_a_valid_answer_writes_no_drop_line_and_no_count():
    events = []
    _editorial([_record(1), _record(2)], _Model(_answer()), lambda i, name, **facts: events.append((name, facts)),
               {"fragment-1": 1, "fragment-2": 2}, 2)
    assert "TEXT_EDITORIAL_DROPPED" not in [name for name, _ in events]
    assert "count" not in [facts for name, facts in events if name == "TEXT_SYNTHESIS_VALIDATED"][0]


def test_an_overview_that_cites_only_an_unreviewed_agreement_is_refused_missing_guide_twice(monkeypatch):
    monkeypatch.setattr(text_editorial, "QUOTE_BUDGET", 25)
    answer = _answer()
    answer["synthesis"]["outcomes"] = []
    answer["synthesis"]["overview"][0]["candidates"] = ["o2"]
    events = []
    with pytest.raises(ModelError, match="section_map_invalid"):
        _editorial([_record(1), _agreement_record()], _Model(answer),
                   lambda importance, name, **facts: events.append((name, facts)),
                   {"fragment-1": 1, "fragment-2": 2}, 2)
    assert [(f["check"], f["attempt"]) for name, f in events if name == "TEXT_SYNTHESIS_REJECTED"] == [
        ("missing_guide", 1), ("missing_guide", 2)]
    assert {f["check"] for name, f in events if name == "TEXT_EDITORIAL_DROPPED"} == {
        "unreviewed_agreement", "no_candidate_left"}


# --- AC-3: valid answers give today's result, from a reference copy of today's function -----------------------

def _reference_candidates(ids, index):
    if len(set(ids)) != len(ids) or any(identifier not in index for identifier in ids):
        raise ValueError("unknown_candidate")
    return [index[identifier] for identifier in ids]


def _reference_restore(answer, indexes, optional_fields):
    """A copy of `restore_choices` as it was before SPEC-077, kept here so the new function is not compared with itself."""
    chapters, used = [], set()
    for picked in answer["chapters"]:
        ids = picked["candidates"]
        candidates = _reference_candidates(ids, indexes["chapters"])
        if used.intersection(ids):
            raise ValueError("candidate_reused")
        used.update(ids)
        concepts = {}
        for candidate in candidates:
            for concept in candidate.get("concepts", []):
                concepts.setdefault(concept["label"], []).append(concept)
        chapter_support = {identifier: ref for identifier, (chapter, ref) in indexes["concept_support"].items()
                           if chapter in ids}
        facts = []
        for alias in picked.get("facts", ()):
            found = indexes.get("facts", {}).get(alias)
            if found is None or found[1] not in ids or found[0] in facts:
                indexes["omitted_facts"] = indexes.get("omitted_facts", 0) + 1
            else:
                facts.append(found[0])
        selected_concepts = [
            {"label": label, "evidence": text_editorial._union(items, "evidence")}
            for label, items in zip(picked["concepts"], _reference_candidates(picked["concepts"], concepts), strict=True)]
        labels = set(picked["concepts"])
        for concept in picked["grounded_concepts"]:
            label = concept["label"]
            if label in labels:
                raise ValueError("concept_repeated")
            labels.add(label)
            refs = _reference_candidates(concept["evidence"], chapter_support)
            selected_concepts.append({"label": label, "evidence": list(dict.fromkeys(refs))})
        chapters.append({
            "title": picked["title"], "summary": picked["summary"],
            "evidence": text_editorial._union(candidates, "evidence"),
            "fragment_ids": text_editorial._union(candidates, "fragment_ids"),
            "concepts": selected_concepts, **({"facts": facts} if facts else {})})
    synthesis = answer["synthesis"]
    reviewed = indexes["reviewed_outcomes"]
    overview_index = {**indexes["overview"],
                      **{identifier: candidate for identifier, candidate in indexes["outcomes"].items()
                         if candidate["kind"] != "agreement" or identifier in reviewed}}
    overview = []
    for picked in synthesis["overview"]:
        candidates = _reference_candidates(picked["candidates"], overview_index)
        overview.append({"statement": picked["statement"], "evidence": text_editorial._union(candidates, "evidence"),
                         **({"kind": picked["kind"]} if "kind" in picked else {})})
    selected = _reference_candidates(synthesis["outcomes"], indexes["outcomes"])
    if any(text_editorial._requires_quotes(candidate) and identifier not in reviewed
           for identifier, candidate in zip(synthesis["outcomes"], selected, strict=True)):
        raise ValueError("outcome_unreviewed")
    return {"chapters": chapters,
            "synthesis": {"overview": overview,
                          "outcomes": [{**dict.fromkeys(optional_fields), **candidate} for candidate in selected]}}


def _generated(rng):
    """A random plan and a valid answer over it: every ID offered, once; no slip."""
    count = rng.randint(1, 6)
    chapters = {}
    support = {}
    for n in range(1, count + 1):
        concepts = [{"label": f"L{n}{k}", "evidence": [f"r{n}"]} for k in range(rng.randint(0, 2))]
        chapters[f"c{n}"] = {"evidence": [f"r{n}", f"q{n}"], "fragment_ids": [f"f{n}"], "concepts": concepts}
        for k in range(rng.randint(0, 2)):
            support[f"e{len(support) + 1}"] = (f"c{n}", f"s{n}{k}")
    outcomes = {f"o{n}": {"kind": rng.choice(["action", "agreement", "goal"]), "evidence": [f"r{n}"],
                          **({"actor": {"value": "x"}} if rng.random() < 0.5 else {})} for n in range(1, rng.randint(1, 5))}
    reviewed = {identifier for identifier in outcomes if rng.random() < 0.5}
    offered_facts = {f"x{n}": (f"fact{n}", cid) for n, cid in enumerate(
        [cid for cid in sorted(chapters) for _ in range(rng.randint(0, 2))], 1)}
    indexes = {"chapters": chapters, "overview": {f"s{n}": {"evidence": [f"t{n}"]} for n in range(1, rng.randint(2, 5))},
               "outcomes": outcomes, "reviewed_outcomes": reviewed, "concept_support": support,
               "facts": offered_facts}
    order = rng.sample(sorted(chapters), len(chapters))
    groups, picked = [], []
    for identifier in order:
        if groups and rng.random() < 0.4:
            groups[-1].append(identifier)
        else:
            groups.append([identifier])
    for ids in groups:
        labels = list(dict.fromkeys(concept["label"] for cid in ids for concept in chapters[cid]["concepts"]))
        chosen = rng.sample(labels, rng.randint(0, len(labels)))
        pool = [e for e, (cid, _) in support.items() if cid in ids]
        grounded = [{"label": f"G{len(picked)}{k}", "evidence": rng.sample(pool, rng.randint(1, len(pool)))}
                    for k in range(rng.randint(0, 2))] if pool else []
        mine = [alias for alias, (_, cid) in offered_facts.items() if cid in ids]
        picked.append({"title": "T", "summary": "S", "candidates": ids, "concepts": chosen,
                       "grounded_concepts": grounded, "facts": rng.sample(mine, rng.randint(0, len(mine)))})
    allowed = [identifier for identifier, c in outcomes.items()
               if identifier in reviewed or not text_editorial._requires_quotes(c)]
    overview_ids = list(indexes["overview"]) + [i for i, c in outcomes.items()
                                                if c["kind"] != "agreement" or i in reviewed]
    answer = {"chapters": picked, "synthesis": {
        "overview": [{"statement": "S", "candidates": rng.sample(overview_ids, rng.randint(1, len(overview_ids))),
                      **({"kind": rng.choice([None, "goal", "agreement"])} if rng.random() < 0.5 else {})}
                     for _ in range(rng.randint(1, 3))],
        "outcomes": rng.sample(allowed, rng.randint(0, len(allowed)))}}
    return answer, indexes


def test_200_generated_valid_answers_give_the_result_of_the_function_before_spec_077_and_no_drop():
    import copy
    import random

    rng = random.Random(77)
    for _ in range(200):
        answer, indexes = _generated(rng)
        old_indexes, new_indexes = copy.deepcopy(indexes), copy.deepcopy(indexes)
        expected = _reference_restore(copy.deepcopy(answer), old_indexes, ("modality",))
        choices, drops = text_editorial.resolve_choices(copy.deepcopy(answer), new_indexes, ("modality",))
        assert choices == expected and not drops and old_indexes == new_indexes  # the omitted-fact count included
        assert text_editorial.restore_choices(copy.deepcopy(answer), copy.deepcopy(indexes), ("modality",)) == expected


def test_every_key_of_the_drop_line_is_in_the_host_vocabulary_and_no_reason_is_new():
    """SPEC-077, AC-5: the host relays the new line unchanged (`PipelineProcess.ts` is not changed)."""
    from pathlib import Path

    vocabulary = json.loads((Path(__file__).parent / "fixtures" / "host_vocabulary.json").read_text())
    for key in ("check", "field", "count", "level", "first", "last", "attempt"):
        assert key in vocabulary["keys"]
    assert not {"unknown_candidate", "repeated_candidate", "foreign_concept", "foreign_support", "no_candidate_left",
                "unreviewed_agreement"} & set(vocabulary["reasons"])  # these are `check` codes, not reasons


def test_a_drop_line_goes_through_the_real_logger_and_the_host_vocabulary_collector_accepts_it(
        host_vocabulary_collector, caplog):
    from memory_os import door

    caplog.set_level("INFO")  # the module's logger is silent below warnings until a test asks
    problems = len(host_vocabulary_collector.problems)
    for check, field in (("unknown_candidate", "chapters"), ("concept_repeated", "concept_support"),
                         ("no_candidate_left", "overview")):
        door._trace(8, "describe", "TEXT_EDITORIAL_DROPPED", "operation", check=check, field=field, count=2,
                    level=2, first=1, last=4, attempt=1)
    assert any("TEXT_EDITORIAL_DROPPED" in row and "check=concept_repeated" in row
               for row in host_vocabulary_collector.seen)
    assert len(host_vocabulary_collector.problems) == problems
