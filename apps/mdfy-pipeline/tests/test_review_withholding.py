"""A passage the source review cannot settle withholds only what it alone supports (SPEC-017, DEC-021),
and every rejection of the review or of the synthesis names its check. Invented text, scripted model."""

import json
from types import SimpleNamespace

import pytest

from memory_os import section_models, text_synthesis
from memory_os import text_source_review as review
from memory_os.model_roles import ModelError
from memory_os.text_editorial import restore_choices
from memory_os.text_synthesis import _check_of, synthesize_text
from test_text_synthesis import _entry, _ExpandedModel, _guide, _Model


def paragraph(k):
    return f"P{k:03d} says the tide gauge reading {k} was recorded at the pier.\n\n"


class Text:
    """P invented paragraphs, one fragment and one review passage each."""

    def __init__(self, count):
        self.paragraphs = [paragraph(k) for k in range(1, count + 1)]
        self.body = "".join(self.paragraphs)
        self.starts = [sum(len(p.encode()) for p in self.paragraphs[:k]) for k in range(count)]
        self.ends = [*self.starts[1:], len(self.body.encode())]
        self.spans = [{"start_byte": 0, "end_byte": len(self.body.encode()), "eligible": True}]
        self.fragments = {f"fragment-{k}": {"start_byte": self.starts[k - 1], "end_byte": self.ends[k - 1]}
                          for k in range(1, count + 1)}
        self.order = {key: n for n, key in enumerate(self.fragments, 1)}

    def link(self, k, lo=0, hi=None):
        """Evidence inside passage k: the whole sentence, or the bytes lo..hi of passage k."""
        start = self.starts[k - 1]
        size = self.ends[k - 1] - start
        return {"fragment_id": f"fragment-{k}", "source": "native", "start_byte": start + lo,
                "end_byte": start + (size if hi is None else hi), "quote": self.paragraphs[k - 1].strip()}

    def span(self, k, lo, hi):
        return {**self.link(k), "start_byte": self.starts[k - 1] + lo, "end_byte": self.starts[k - 1] + hi}

    def passage(self, k):
        return self.starts[k - 1], self.ends[k - 1]


def chapter(title, links, concepts=()):
    return {"title": title, "summary": f"{title} summary.", "evidence": list(links),
            "fragment_ids": sorted({link["fragment_id"] for link in links}, key=lambda v: int(v.split("-")[1])),
            "concepts": [{"label": label, "evidence": list(evidence)} for label, evidence in concepts]}


def outcome(statement, links, kind="action", **fields):
    return {"kind": kind, "statement": statement, "evidence": list(links), "modality": "promise",
            "certainty": "explicit", **{key: {"value": value, "evidence": list(evidence)}
                                        for key, (value, evidence) in fields.items()}}


def result_of(chapters, overview, outcomes=()):
    return {"chapters": list(chapters), "topic": "Tide gauges", "summary": "Readings were recorded.",
            "synthesis": {"overview": [{"statement": s, "evidence": list(e)} for s, e in overview],
                          **({"outcomes": list(outcomes)} if outcomes else {})}}


EMPTY = {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}


class Scripted:
    """The review model: it answers every request with no edits, except as a rule says."""

    roles = SimpleNamespace(text="fictional-model")

    def __init__(self, reject=(), *, only_agreement=False, answer=None, raises=None):
        self.reject = {f"r{n}" for n in reject}
        self.only_agreement = only_agreement
        self.answer = answer
        self.raises = raises
        self.requests = []

    def _ask(self, prompt, user, schema, **facts):
        rows = [json.loads(line) for line in user.splitlines()]
        self.requests.append((rows, facts))
        held = {row["id"] for row in rows[1:-1]}  # a row that is not the batch's first
        if self.answer is not None and (self.reject is None or held or not self.reject):
            if self.raises:
                raise self.raises
            return self.answer
        if self.reject.intersection(held) and (facts["agreement_check"] or not self.only_agreement):
            return {**EMPTY, "chapters": "invalid"}
        return EMPTY


def run(text, result, model):
    events = []

    def trace(importance, block, **facts):
        events.append((block, {**facts, "requests": len(model.requests)}))

    try:
        output = review.review_guide(text.body, text.spans, text.fragments, result, model, trace, text.order)
    except ModelError as error:
        output = error
    return output, events


def named(events, block):
    return [facts for name, facts in events if name == block]


def test_the_limit_is_a_count_of_passages_never_below_one_and_never_above_three():
    assert [review.unreviewed_limit(p) for p in (1, 9, 10, 19, 20, 29, 30, 112, 400)] == [1, 1, 1, 1, 2, 2, 3, 3, 3]


def test_one_unreviewed_passage_withholds_exactly_what_it_alone_supports():
    text = Text(12)
    keep_straddle = text.span(5, 20, 60), text.link(6)
    straddle = {**text.link(5), "end_byte": text.starts[5] + 8}  # starts in passage 5, ends in passage 6
    result = result_of(
        [chapter("Only five", [text.link(5)]),
         chapter("Mixed", [text.link(2)], concepts=[("Gone", [text.link(5)]), ("Kept", [text.link(3)])]),
         chapter("Straddling", [straddle])],
        [("Brief five", [text.link(5)]), ("Brief six", [text.link(6)]), ("Brief both", [text.link(5), text.link(7)])],
        [outcome("Only five", [text.link(5)], actor=("Ira", [text.link(5)])),
         outcome("Kept", [text.link(2)], actor=("Ira", [text.link(5)]), due=("by June", [text.link(2)]))],
    )
    model = Scripted(reject=[5])
    output, events = run(text, result, model)
    assert output is result
    lo, hi = text.passage(5)
    withheld, = named(events, "TEXT_SOURCE_REVIEW_WITHHELD")
    assert (withheld["passage"], withheld["start_byte"], withheld["end_byte"], withheld["agreement_check"]) == (5, lo, hi, 0)
    assert [c["title"] for c in output["chapters"]] == ["Mixed", "Straddling"]
    assert [c["id"] for c in output["chapters"]] == ["chapter-1", "chapter-2"]
    assert [c["label"] for c in output["chapters"][0]["concepts"]] == ["Kept"]
    assert [row["statement"] for row in output["synthesis"]["overview"]] == ["Brief six", "Brief both"]
    kept, = output["synthesis"]["outcomes"]
    assert kept["statement"] == "Kept" and "actor" not in kept and kept["due"]["value"] == "by June"
    complete, = named(events, "TEXT_SOURCE_REVIEW_COMPLETE")
    assert (complete["unreviewed_passages"], complete["unreviewed_bytes"], complete["withheld_chapters"],
            complete["withheld_overview"], complete["withheld_outcomes"], complete["withheld_fields"]) == (
        1, hi - lo, 1, 1, 1, 2)
    assert (complete["chapters"], complete["overview"], complete["outcomes"]) == (2, 2, 1)
    # Two rejections of the single passage, each naming its check; then the review went on.
    rejected = [f for f in named(events, "TEXT_SOURCE_REVIEW_REJECTED") if f.get("passage") is None]
    assert {f["check"] for f in rejected} == {"shape"} and {f["attempt"] for f in rejected} >= {1, 2}
    assert len(model.requests) > len(rejected)


def test_a_review_with_nothing_unreviewed_carries_no_new_keys_and_withholds_nothing():
    text = Text(12)
    result = result_of([chapter("One", [text.link(5)])], [("Brief", [text.link(5)])])
    output, events = run(text, result, Scripted())
    complete, = named(events, "TEXT_SOURCE_REVIEW_COMPLETE")
    assert not named(events, "TEXT_SOURCE_REVIEW_WITHHELD")
    assert set(complete) == {"windows", "reviewed_bytes", "eligible_bytes", "chapters", "overview", "outcomes", "requests"}
    assert len(output["chapters"]) == 1


def test_two_adjacent_unreviewed_passages_are_one_union_for_an_item_that_spans_both():
    text = Text(30)
    across = {**text.link(5), "start_byte": text.starts[4] + 10, "end_byte": text.starts[5] + 20}
    result = result_of(
        [chapter("Keep", [text.link(2)])],
        [("Across both", [across]), ("In five and six", [text.link(5), text.link(6)]),
         ("Five and eight", [text.link(5), text.link(8)]), ("Elsewhere", [text.link(9)])])
    output, events = run(text, result, Scripted(reject=[5, 6]))
    assert [row["statement"] for row in output["synthesis"]["overview"]] == ["Five and eight", "Elsewhere"]
    assert [f["passage"] for f in named(events, "TEXT_SOURCE_REVIEW_WITHHELD")] == [5, 6]
    complete, = named(events, "TEXT_SOURCE_REVIEW_COMPLETE")
    assert complete["unreviewed_passages"] == 2 and complete["withheld_overview"] == 2
    assert complete["unreviewed_bytes"] == sum(hi - lo for lo, hi in (text.passage(5), text.passage(6)))


def test_a_straddling_span_keeps_its_item():
    text = Text(12)
    straddle = {**text.link(5), "start_byte": text.starts[4] + 10, "end_byte": text.ends[4] + 7}
    result = result_of([chapter("One", [text.link(2)])], [("Straddles", [straddle])])
    output, _ = run(text, result, Scripted(reject=[5]))
    assert [row["statement"] for row in output["synthesis"]["overview"]] == ["Straddles"]


def test_the_passage_that_would_exceed_the_limit_ends_the_description_before_any_further_request():
    text = Text(12)  # at most 1 of 12
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])])
    model = Scripted(reject=[3, 8])
    output, events = run(text, result, model)
    assert isinstance(output, ModelError) and str(output) == "section_map_invalid"
    limit, = [f for f in named(events, "TEXT_SOURCE_REVIEW_REJECTED") if f["check"] == "unreviewed_limit"]
    assert limit["passage"] == 8 and limit["unreviewed_passages"] == 2
    assert limit["requests"] == len(model.requests)  # no request after it
    assert not named(events, "TEXT_SOURCE_REVIEW_COMPLETE") and not named(events, "TEXT_SOURCE_REVIEW_WITHHELD")


@pytest.mark.parametrize("rejected, allowed", [([3, 8, 12], True), ([3, 8, 12, 20], False)])
def test_thirty_passages_allow_three_and_not_four(rejected, allowed):
    text = Text(30)
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])])
    output, events = run(text, result, Scripted(reject=rejected))
    assert (output is result) == allowed
    assert bool(named(events, "TEXT_SOURCE_REVIEW_COMPLETE")) == allowed


def test_a_passage_exhausted_in_both_passes_counts_once_and_keeps_the_first_pass():
    text = Text(12)
    agreement = outcome("They agreed", [text.link(5), text.link(2)], kind="agreement")
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])], [agreement])
    model = Scripted(reject=[5])
    output, events = run(text, result, model)
    assert output is result
    assert any(facts["agreement_check"] for facts, in [(f,) for _, f in model.requests])
    withheld, = named(events, "TEXT_SOURCE_REVIEW_WITHHELD")
    assert withheld["passage"] == 5 and withheld["agreement_check"] == 0
    assert named(events, "TEXT_SOURCE_REVIEW_COMPLETE")[0]["unreviewed_passages"] == 1
    assert [o["statement"] for o in output["synthesis"]["outcomes"]] == ["They agreed"]  # kept: also rests on passage 2


def test_a_passage_first_exhausted_in_the_agreement_pass_says_so():
    text = Text(12)
    agreement = outcome("They agreed", [text.link(5), text.link(2)], kind="agreement")
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])], [agreement])
    output, events = run(text, result, Scripted(reject=[5], only_agreement=True))
    withheld, = named(events, "TEXT_SOURCE_REVIEW_WITHHELD")
    assert withheld["passage"] == 5 and withheld["agreement_check"] == 1


def test_no_chapter_left_ends_the_description_with_its_check():
    text = Text(12)
    result = result_of([chapter("Only", [text.link(5)])], [("Brief", [text.link(1)])])
    output, events = run(text, result, Scripted(reject=[5]))
    assert isinstance(output, ModelError) and str(output) == "section_map_invalid"
    assert named(events, "TEXT_SOURCE_REVIEW_WITHHELD") and not named(events, "TEXT_SOURCE_REVIEW_COMPLETE")
    assert named(events, "TEXT_SOURCE_REVIEW_REJECTED")[-1]["check"] == "no_guide_left"


def test_no_brief_row_left_ends_the_description_with_its_check():
    text = Text(12)
    result = result_of([chapter("Only", [text.link(1)])], [("Brief", [text.link(5)])])
    output, events = run(text, result, Scripted(reject=[5]))
    assert str(output) == "section_map_invalid"
    assert named(events, "TEXT_SOURCE_REVIEW_REJECTED")[-1]["check"] == "no_guide_left"


def test_reviewed_bytes_that_differ_from_eligible_bytes_end_with_the_coverage_check():
    text = Text(12)
    text.fragments["fragment-12"]["end_byte"] -= 20
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])])
    output, events = run(text, result, Scripted())
    assert str(output) == "section_map_invalid"
    rejected = named(events, "TEXT_SOURCE_REVIEW_REJECTED")[-1]
    assert rejected["check"] == "coverage" and rejected["reviewed_bytes"] < rejected["eligible_bytes"]


def ref(row, quote="@row"):
    return {"row": row, "quote": quote}


def edit(group, identifier, kind, row):
    return {**EMPTY, group: [{"id": identifier, "edit": kind, "row": row}]}


def row(**fields):
    return {"title": "T", "summary": "S.", "evidence": [ref("r1")], "concepts": [], **fields}


QUALIFIERS = dict.fromkeys(review.QUALIFIERS)
BAD = {
    "shape": {**EMPTY, "outcomes": "x"},
    "unknown_row": edit("chapters", "c1", "replace", row(evidence=[ref("r99")])),
    "quote_not_found": edit("chapters", "c1", "replace", row(evidence=[ref("r1", "words that are absent")])),
    "output_limit": edit("chapters", "c1", "replace", row(summary="a" * 600)),
    "invalid_addition": edit("chapters", "x", "add", row()),
    "invalid_identifier": edit("chapters", "c9", "replace", row()),
    "invalid_removal": edit("chapters", "c1", "remove", row()),
    "invalid_replacement": edit("chapters", "c1", "replace", None),
    "invalid_local_concept": {**EMPTY, "concepts": [{"label": "L", "evidence": [ref("r1"), ref("r2")]}]},
    "missing_guide": edit("chapters", "c1", "remove", None),
}


@pytest.mark.parametrize("check", sorted(BAD))
def test_each_rejected_review_answer_names_its_check(check):
    text = Text(3)
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])],
                       [outcome("Do it", [text.link(1)])])
    _, events = run(text, result, Scripted(answer=BAD[check]))
    seen = {f["check"] for f in named(events, "TEXT_SOURCE_REVIEW_REJECTED") if "attempt" in f}
    # A halved batch that lacks the cited second row is also an unknown row.
    assert check in seen and seen <= {check, "unknown_row"}
    assert seen == {check} or check == "invalid_local_concept"


def test_an_unparseable_review_answer_is_the_request_layers_code_not_the_validators():
    error = ModelError("section_map_invalid")
    error.rejection = ("answer_format", 0, "answer", "format")
    text = Text(3)
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])])
    _, events = run(text, result, Scripted(answer=EMPTY, raises=error))
    assert {f["check"] for f in named(events, "TEXT_SOURCE_REVIEW_REJECTED") if "attempt" in f} == {"answer_format"}


@pytest.mark.parametrize("message, check", [
    ("out of range review addition", "addition_out_of_range"), ("invalid synthesis list", "shape"),
    ("empty description value", "shape"), ("quote not found in r4", "quote_not_found"), ("quote ambiguous in r4 2", "quote_ambiguous"),
    ("row quote invalid in r4", "row_quote_invalid"),
    ("a message no code names", "shape"),
])
def test_the_remaining_review_messages_map_to_a_code(message, check):
    assert review._review_check(ValueError(message)) == check


# Synthesis.

class Capture:
    def __init__(self):
        self.events = []

    def __call__(self, importance, block, **facts):
        self.events.append((block, facts))

    def checks(self):
        return [f["check"] for name, f in self.events if name == "TEXT_SYNTHESIS_REJECTED"]


@pytest.mark.parametrize("answer, check", [
    ({**_guide("fragment-1:1"), "chapters": "x"}, "shape"),
    ({**_guide("fragment-1:1"), "chapters": [{**_guide("fragment-1:1")["chapters"][0], "fragment_ids": ["fragment-2"]}]},
     "chapter_references"),
])
def test_a_rejected_synthesis_answer_names_its_check(answer, check):
    capture = Capture()
    with pytest.raises(ModelError, match="section_map_invalid"):
        synthesize_text({"fragment-1": _entry(1)}, _Model(answer), capture)
    assert capture.checks() == [check, check]  # the same answer is rejected again by its one retry (SPEC-065)


def test_required_evidence_and_missing_guide_have_their_codes():
    capture = Capture()
    answer = _guide("fragment-1:1")
    answer["synthesis"]["overview"][0]["evidence"] = ["fragment-2:1"]
    with pytest.raises(ModelError):
        synthesize_text({"fragment-1": _entry(1)}, _Model(answer), capture)
    assert capture.checks() == ["required_evidence"] * 2  # and once more for the retry (SPEC-065)
    assert _check_of(ValueError("missing required guide")) == "missing_guide"


def test_an_unparseable_synthesis_answer_logs_its_event_before_the_step_fails():
    error = ModelError("section_map_invalid")
    error.rejection = ("answer_format", 0, "answer", "format")

    class Broken(_Model):
        def _ask(self, *args, **facts):
            raise error

    capture = Capture()
    with pytest.raises(ModelError, match="section_map_invalid"):
        synthesize_text({"fragment-1": _entry(1)}, Broken(), capture)
    assert capture.checks() == ["answer_format"] * 2  # the retry is rejected the same way (SPEC-065)
    assert capture.events[0][1]["reason"] == "section_map_invalid"


def test_the_three_limit_rejections_name_their_check(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 2000)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 2000)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 999)
    big = {f"fragment-{n}": _entry(n, f"Case {n}. " + "Detail. " * 48, "Background. " * 29) for n in range(1, 4)}
    capture = Capture()
    with pytest.raises(ModelError, match="section_map_limit"):
        synthesize_text(big, _ExpandedModel((1, 2)), capture)
    assert capture.checks() == ["no_progress"]
    singles = {f"fragment-{n}": _entry(n, f"Case {n}. " + "Detail. " * 80, "Background. " * 30) for n in range(1, 3)}
    capture = Capture()
    with pytest.raises(ModelError, match="section_map_limit"):
        synthesize_text(singles, _ExpandedModel((1, 1)), capture)
    assert capture.checks() == ["contribution_limit"]
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 10)
    capture = Capture()
    with pytest.raises(ModelError, match="section_map_limit"):
        synthesize_text({"fragment-1": _entry(1)}, _Model(), capture)
    assert capture.checks() == ["record_limit"]


INDEXES = {
    "chapters": {"c1": {"evidence": [], "fragment_ids": [], "concepts": [{"label": "L", "evidence": []}]},
                 "c2": {"evidence": [], "fragment_ids": []}},
    "overview": {}, "concept_support": {}, "reviewed_outcomes": set(),
    "outcomes": {"o1": {"kind": "agreement"}},
}


def picked(candidates, **fields):
    return {"title": "T", "summary": "S", "candidates": candidates, "concepts": [], "grounded_concepts": [], **fields}


def test_a_candidate_placed_in_two_chapters_still_refuses_and_names_its_check():
    chapters = [picked(["c1"]), picked(["c1"])]
    with pytest.raises(ModelError, match="section_map_invalid") as caught:
        restore_choices({"chapters": chapters, "synthesis": {"overview": [], "outcomes": []}}, INDEXES, ())
    assert caught.value.check == "candidate_reused" == _check_of(caught.value)


@pytest.mark.parametrize("chapters, outcomes, dropped", [
    ([picked(["c9"])], [], {("unknown_candidate", "chapters"): 1, ("no_candidate_left", "chapters"): 1}),
    ([picked(["c1", "c1"])], [], {("repeated_candidate", "chapters"): 1}),
    ([picked(["c1"], concepts=["L"], grounded_concepts=[{"label": "L", "evidence": []}])], [],
     {("concept_repeated", "concepts"): 1}),
    ([picked(["c1"])], ["o1"], {("outcome_unreviewed", "outcomes"): 1}),
])
def test_each_other_editorial_slip_is_dropped_and_counted(chapters, outcomes, dropped):
    from memory_os.text_editorial import resolve_choices

    _, drops = resolve_choices({"chapters": chapters, "synthesis": {"overview": [], "outcomes": outcomes}},
                               {**INDEXES, "outcomes": {"o1": {"kind": "agreement"}}}, ())
    assert dict(drops) == dropped


def test_every_form_of_the_new_events_uses_only_keys_of_the_shared_sample():
    from test_speech_trace_sample import sample_lines

    sample = sample_lines()
    forms = []
    text = Text(12)
    one = result_of([chapter("Only", [text.link(5)]), chapter("Kept", [text.link(1)])],
                    [("Brief", [text.link(1)])], [outcome("Do", [text.link(5)])])
    forms += run(text, one, Scripted(reject=[5]))[1]
    forms += run(text, result_of([chapter("Only", [text.link(5)])], [("B", [text.link(1)])]), Scripted(reject=[5]))[1]
    forms += run(text, result_of([chapter("One", [text.link(1)])], [("B", [text.link(1)])]), Scripted(reject=[3, 8]))[1]
    text.fragments["fragment-12"]["end_byte"] -= 20
    forms += run(text, result_of([chapter("One", [text.link(1)])], [("B", [text.link(1)])]), Scripted())[1]
    seen = {name for name, _ in forms}
    assert {"TEXT_SOURCE_REVIEW_WITHHELD", "TEXT_SOURCE_REVIEW_REJECTED", "TEXT_SOURCE_REVIEW_COMPLETE"} <= seen
    for name, facts in forms:
        if ("describe", name) in sample and name.startswith("TEXT_SOURCE_REVIEW"):
            assert set(facts) - {"requests"} <= set(sample[("describe", name)][1]), name


# An ambiguous, a missing and an invalid review quote: three codes, and a hint for the ambiguous one.

def entry(text, start=0):
    return review._Passage("r1", "", "fragment-1", start, text)


@pytest.mark.parametrize("quote, text, code, count", [
    ("the pier", "At the pier we met. At the pier we left.\n", "quote_ambiguous", 2),
    ("..", "...\n", "quote_ambiguous", 2),  # overlapping copies count
    ("tide", "The pier was quiet.\n", "quote_not_found", 0),
    ("One.\n\nTwo.", "One.\n\nTwo.\n", "quote_not_found", 0),  # a blank line is refused before matching
    ("@row", "  \n", "row_quote_invalid", 0),
    ("@row", "x" * 801, "row_quote_invalid", 0),
])
def test_a_review_quote_is_counted_with_the_rule_of_exact_link(quote, text, code, count):
    with pytest.raises(ValueError) as caught:
        review._links([{"row": "r1", "quote": quote}], {"r1": entry(text)})
    assert review._review_check(caught.value) == code
    if count:
        assert str(caught.value).endswith(f"r1 {count}")


@pytest.mark.parametrize("quote, text", [
    ("cat", "Concat cat.\n"), ("ca", "Concat cat. \n"), ("Éva", "Éva: hi. Evan\n"), ("a b", "a b\n"),
    ("pier.", "At the pier. Then\n"), ("2", "A 2 B\n"),
])
def test_every_quote_accepted_before_is_still_accepted(quote, text):
    from memory_os.text_fragments import _exact_link

    runs = ((0, 0, None, text),)
    before = _exact_link(quote, runs)
    assert (before is not None) == (review._occurrences(quote, runs) == 1)
    if before is not None:
        assert review._links([{"row": "r1", "quote": quote}], {"r1": entry(text)})[0]["start_byte"] == before["start_byte"]


class Ambiguous(Scripted):
    """The first answer to a batch cites a quote that occurs twice; later answers are no edits."""

    def __init__(self):
        super().__init__()
        self.systems = []

    def _ask(self, prompt, user, schema, **facts):
        self.systems.append((prompt, user, facts["attempt"]))
        if facts["attempt"] == 1:
            return edit("chapters", "c1", "replace", row(evidence=[ref("r1", "tide gauge reading")]))
        return EMPTY


def test_the_retry_after_an_ambiguous_quote_carries_the_extend_hint_with_the_row_and_the_count():
    text = Text(1)
    text.paragraphs[0] = "The tide gauge reading rose. The tide gauge reading fell.\n\n"
    text.body = text.paragraphs[0]
    text.ends = [len(text.body.encode())]
    text.spans = [{"start_byte": 0, "end_byte": text.ends[0], "eligible": True}]
    text.fragments["fragment-1"]["end_byte"] = text.ends[0]
    model = Ambiguous()
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])])
    _, events = run(text, result, model)
    first, second = model.systems
    assert first[1] == second[1]  # the same user text
    assert second[0].startswith(first[0]) and second[0].endswith(
        " The quote you cited in row r1 occurs 2 times in that row. "
        "Extend it with adjacent words of the same row until it occurs only once.")
    assert [f["check"] for f in named(events, "TEXT_SOURCE_REVIEW_REJECTED")] == ["quote_ambiguous"]
    assert named(events, "TEXT_SOURCE_REVIEW_COMPLETE")


def test_a_missing_quote_keeps_todays_hint_and_a_valid_run_sends_one_byte_identical_request():
    class Missing(Ambiguous):
        def _ask(self, prompt, user, schema, **facts):
            self.systems.append((prompt, user, facts["attempt"]))
            if facts["attempt"] == 1:
                return edit("chapters", "c1", "replace", row(evidence=[ref("r1", "absent words")]))
            return EMPTY

    text = Text(1)
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])])
    model = Missing()
    run(text, result, model)
    assert model.systems[1][0].endswith(" quote mismatch in r1. Find a short, unique verbatim clause in that native row.")
    valid = Scripted()
    run(Text(1), result_of([chapter("One", [Text(1).link(1)])], [("Brief", [Text(1).link(1)])]), valid)
    assert len(valid.requests) == 1


# --- SPEC-077, part 6: an unsupported actor or due is dropped and the window accepted -------------------------

def drop_case(*changes, count=3):
    text = Text(count)
    result = result_of([chapter("One", [text.link(1)])], [("Brief", [text.link(1)])],
                       [outcome("Do it", [text.link(1)])])
    answer = {**EMPTY}
    for group, item in changes:
        answer[group] = [*answer[group], item]
    model = Scripted(answer=answer)
    output, events = run(text, result, model)
    return text, output, events, model


def replace_outcome(**qualifiers):
    text = Text(3)
    return ("outcomes", {"id": "o1", "edit": "replace", "row": {
        "kind": "action", "statement": "S.", "evidence": [ref("r1")], **QUALIFIERS,
        **{key: {"value": value, "evidence": [ref("r1")]} for key, value in qualifiers.items()}}})


@pytest.mark.parametrize("qualifiers, dropped", [
    ({"actor": "Zed"}, 1), ({"due": "by Zed"}, 1), ({"actor": "Zed", "due": "by Zed"}, 2)])
def test_an_unsupported_actor_or_due_is_dropped_counted_and_the_window_is_accepted(qualifiers, dropped):
    _, output, events, model = drop_case(replace_outcome(**qualifiers))
    assert not isinstance(output, ModelError) and len(model.requests) == 1  # no second request, no subdivision
    validated, = named(events, "TEXT_SOURCE_REVIEW_VALIDATED")
    assert validated["omitted_optional_fields"] == dropped
    assert not named(events, "TEXT_SOURCE_REVIEW_REJECTED") and not named(events, "TEXT_SOURCE_REVIEW_SUBDIVIDED")
    item, = output["synthesis"]["outcomes"]
    assert "actor" not in item and "due" not in item and item["statement"] == "S."


def test_both_dropped_beside_another_valid_item_applies_the_rest():
    other = ("chapters", {"id": "c1", "edit": "replace", "row": {
        "title": "Reviewed", "summary": "S.", "evidence": [ref("r1")], "concepts": []}})
    _, output, events, model = drop_case(replace_outcome(actor="Zed", due="by Zed"), other)
    assert len(model.requests) == 1 and output["chapters"][0]["title"] == "Reviewed"
    assert named(events, "TEXT_SOURCE_REVIEW_VALIDATED")[0]["omitted_optional_fields"] == 2


def test_an_unsupported_actor_beside_an_unknown_row_is_still_refused_for_the_unknown_row():
    bad = ("chapters", {"id": "c1", "edit": "replace", "row": {
        "title": "T", "summary": "S.", "evidence": [ref("r99")], "concepts": []}})
    _, _, events, model = drop_case(replace_outcome(actor="Zed"), bad)
    checks = {f["check"] for f in named(events, "TEXT_SOURCE_REVIEW_REJECTED") if "attempt" in f}
    assert "unknown_row" in checks and not checks & {"unsupported_actor", "unsupported_due"}
    assert len(model.requests) > 1  # asked again, as today


def test_supported_actors_and_dues_give_todays_guide_and_log():
    _, output, events, model = drop_case(replace_outcome(actor="tide gauge", due="recorded at the pier"))
    validated, = named(events, "TEXT_SOURCE_REVIEW_VALIDATED")
    assert "omitted_optional_fields" not in validated and len(model.requests) == 1
    item, = output["synthesis"]["outcomes"]
    assert item["actor"]["value"] == "tide gauge" and item["due"]["value"] == "recorded at the pier"
