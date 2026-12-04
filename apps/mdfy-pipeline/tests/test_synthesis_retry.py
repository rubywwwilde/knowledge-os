"""SPEC-065: a rejected synthesis answer is asked once more, with the hint for its check (T-083)."""

import hashlib
import json
import subprocess
from collections import Counter
from types import SimpleNamespace

import pytest

from memory_os import model_roles, section_models, text_editorial, text_synthesis
from memory_os.model_roles import ModelError
from memory_os.section_models import _rejected
from memory_os.speech import guide as speech_guide
from memory_os.speech.brief import ACTION_RULE, SpeechBrief
from memory_os.text_synthesis import synthesize_text


def sha(value):
    raw = value if isinstance(value, str) else json.dumps(value, sort_keys=True, separators=(",", ":"),
                                                          ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _entry(number, quote=None):
    key = f"fragment-{number}"
    quote = quote or f"Consider case {number}. " + "Detail. " * 40
    link = {"fragment_id": key, "start_byte": number * 1000,
            "end_byte": number * 1000 + len(quote.encode()), "source": "native", "quote": quote}
    return {"title": f"Passage {number}", "summary": "A short explanation.", "claims": [],
            "passages": [link], "time_cues": [{"literal": "LOCAL", "evidence": [link]}]}


def _fragments(count):
    return {f"fragment-{number}": _entry(number) for number in range(1, count + 1)}


CATALOG = {"doc_type": "meeting_notes", "topic": "Grower access", "summary": "Growers discussed access.",
           "tags": [], "people": [], "organizations": [], "places": []}


def _typed(schema):
    """Whether the overview of this schema carries a kind (the speech schemas)."""
    return "kind" in schema["properties"]["synthesis"]["properties"]["overview"]["items"]["properties"]


def _valid(system, user, schema, coverage):
    """A valid answer to any synthesis request the code sends."""
    rows = [json.loads(row) for row in user.splitlines()]
    kind = {"kind": None} if _typed(schema) else {}
    if coverage.get("editorial"):
        chapters = [item["id"] for row in rows for item in row["chapters"]]
        overview = [item["id"] for row in rows for item in row["overview"]]
        return {**CATALOG,
                "chapters": [{"title": "Irrigation", "summary": "Access for growers.",
                              "candidates": list(dict.fromkeys([chapters[0], chapters[-1]])),
                              "concepts": [], "grounded_concepts": []}],
                "synthesis": {"overview": [{"statement": "Growers discussed access.", **kind,
                                            "candidates": list(dict.fromkeys([overview[0], overview[-1]]))}],
                              "outcomes": []}}
    refs = list(dict.fromkeys(ref for row in rows for ref in row["quotes"]))
    refs = list(dict.fromkeys([refs[0], refs[-1]]))
    answer = {"chapters": [{"title": "The irrigation plan", "summary": "The discussion returns to access.",
                            "fragment_ids": list(dict.fromkeys(ref.split(":")[0] for ref in refs)),
                            "evidence": refs, "concepts": []}],
              "synthesis": {"overview": [{"statement": "Growers discussed access.", "evidence": refs, **kind}],
                            "outcomes": []}}
    return {**answer, **CATALOG} if coverage["final_round"] else answer


class Script:
    """A scripted model: `overrides` maps a 1-based request number to an answer, an error or a function."""

    def __init__(self, overrides=None, dispatch=None):
        self.roles = SimpleNamespace(text="fictional-model")
        self.fact_counts = Counter()
        self.overrides = overrides or {}
        self.dispatch = dispatch
        self.requests = []

    def _ask(self, system, user, schema, **coverage):
        number = len(self.requests) + 1
        sent = system
        if self.dispatch is not None:
            sent = self.dispatch(system)
        self.requests.append(SimpleNamespace(system=system, sent=sent, user=user, schema=schema,
                                             coverage=coverage))
        answer = self.overrides.get(number, _valid)
        if callable(answer):
            answer = answer(system, user, schema, coverage)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Log:
    def __init__(self):
        self.events = []

    def __call__(self, importance, event, **facts):
        self.events.append((importance, event, facts))

    def of(self, event):
        return [(importance, facts) for importance, name, facts in self.events if name == event]


def _small(monkeypatch, limit=8000):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", limit)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", limit)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", limit // 2 - 1)


def _dispatcher(monkeypatch):
    """The real speech dispatcher over a role that only returns its system text."""
    seen = []
    role = SimpleNamespace(ask=lambda system, user, schema, timeout, speech=None, **_: seen.append(system))
    roles = SimpleNamespace(authorized_speech_role=lambda digest: (role, "recipient"))
    dispatcher = speech_guide._Dispatch(roles, "d" * 64)

    def dispatch(system):
        dispatcher.ask(system, "", {}, 1)
        return seen[-1]
    return dispatch


def requests_digest(model):
    """Digests of every request of a run: system text as asked, as dispatched, user message and schema."""
    return [(sha(r.system), sha(r.sent), sha(r.user), sha(r.schema)) for r in model.requests]


def run_case(name, monkeypatch):
    log = Log()
    if name == "native-final":
        model = Script()
        synthesize_text(_fragments(3), model, log)
    elif name == "native-levels":
        _small(monkeypatch)
        monkeypatch.setattr(text_synthesis.text_editorial, "build_plan", lambda records, **kwargs: (" " * 9001, {}))
        model = Script()
        synthesize_text(_fragments(30), model, log)
    elif name == "native-editorial":
        _small(monkeypatch)
        model = Script()
        synthesize_text(_fragments(30), model, log)
    elif name == "speech-final":
        model = Script(dispatch=_dispatcher(monkeypatch))
        synthesize_text(_fragments(3), model, log, options=SpeechBrief(4, 4))
    else:
        assert name == "speech-levels"
        _small(monkeypatch)
        model = Script(dispatch=_dispatcher(monkeypatch))
        synthesize_text(_fragments(30), model, log, options=SpeechBrief(4, 4))
    return model, log


CASES = ("native-final", "native-levels", "native-editorial", "speech-final", "speech-levels")


# The digests of every synthesis request of the five runs above: each is the SHA-256 of "system as asked|system as
# dispatched|user message|schema" digests joined by "|". They were taken at 06517fd, before SPEC-065, and still
# hold at 2721fb9, since T-082 did not change the prompts. After an intended prompt change, re-pin by printing
# `sha("|".join(parts))` for each of `requests_digest(run_case(name, ...)[0])`.
REFERENCE = {
    "native-final": ["d5ed5fd5646ba71c69812af3492b898845a611bb2e0bfa06eed52602ab8b4ee1"],
    "native-levels": [
        "a9438e8f88511f258d6569a5dc4b0a617f1511962d507ad5a23fda67bcb3471f",
        "b665afe1e34f37d9277a97eb57fcf47456ba01541504e72cb03394cec39675d9",
        "6cea61fd658c64942179bed05ab6c38f6528e3d0229e2e3815198c3555a0fd5a",
    ],
    "native-editorial": [
        "a9438e8f88511f258d6569a5dc4b0a617f1511962d507ad5a23fda67bcb3471f",
        "b665afe1e34f37d9277a97eb57fcf47456ba01541504e72cb03394cec39675d9",
        "aee9be6870a81f3c701c9ceb587d15d7326c4cb0c962a70d782939418a126f92",
    ],
    "speech-final": ["46394333cf1a0bc29ad7d4a792f8082ac4e3db54d06dfb17e948d1855aad57f8"],
    "speech-levels": [
        "97f78bcf75f1c7ff58f2aa1e8c7a7837ec762ebb25fc4cd9da15f72d0efbeef2",
        "ce72ca4c5a8db54fb9a1579acd66b9a515cac56d822cfb11725c5d1f9b2ea919",
        "65b1810d2324c0c48a962fc240d6703400858920b0b92c1fbfe31c5ee68eb08e",
    ],
}

# SPEC-065 "The rule", written out here so that the code is not compared with itself.
RETRY = ("\nThe previous answer to this same request was rejected (check: {check}). "
         "Answer again in full for the same rows, following the schema and every stated limit.")
HINTS = {
    # The type request's check (SPEC-071, Revision 3); its rejection is exercised in `test_doc_type.py`.
    "meeting_evidence": ("Copy each piece of meeting_record from the row whose ID it gives, character for character, "
                         "as one continuous part of that row with every word in the form it has there; give a "
                         "piece only from a row that carries it, or leave the lists empty."),
    "answer_format": "Return one JSON object that follows the response schema, with no text, markup or code "
                     "fence before or after it.",
    "shape": "Give every required field and no other, keep each list within its stated minimum and maximum "
             "number of items, use only the listed choice values, and keep every text non-empty, free of "
             "control characters and within its stated length.",
    "required_evidence": "Cite in each chapter and each overview statement only reference IDs that appear as "
                         "keys of a quotes dictionary in this request, copied exactly. Never invent, shorten or "
                         "alter a reference ID.",
    "chapter_references": "Set each chapter's fragment_ids to exactly the fragment IDs of its evidence (the "
                          "prefix of each reference ID before the colon): every listed fragment needs at least "
                          "one cited reference, every cited reference's fragment must be listed, and each "
                          "fragment ID is listed once. Drop a fragment you do not cite, or cite a reference "
                          "from it.",
    "missing_guide": "Give at least one chapter and at least one overview statement, each supported by "
                     "reference IDs sent with this request.",
    "unknown_candidate": "Select only candidate IDs, concept labels and concept_support quote IDs offered in "
                         "this request for the chapter candidates you selected, copied exactly, each at most "
                         "once in a list. An overview statement may cite an agreement candidate only when it "
                         "carries source_quotes.",
    "candidate_reused": "Use each chapter candidate in only one chapter.",
    "concept_repeated": "Give each concept label once per chapter: a grounded_concepts label must not repeat a "
                        "label in concepts or another grounded_concepts entry.",
    "outcome_unreviewed": "Select an agreement, or an action with no named actor, as an outcome only when its "
                          "candidate carries source_quotes; otherwise leave it out of outcomes.",
}


def expected_retry(system, check):
    return system + RETRY.format(check=check) + " " + HINTS[check]


@pytest.mark.parametrize("name", CASES)
def test_a_run_with_valid_answers_sends_the_requests_of_06517fd(name, monkeypatch):
    model, log = run_case(name, monkeypatch)
    combined = [sha("|".join(parts)) for parts in requests_digest(model)]
    assert combined == REFERENCE[name]
    assert [r.coverage["attempt"] for r in model.requests] == [1] * len(model.requests)
    assert log.of("TEXT_SYNTHESIS_REJECTED") == []


# ---- the first answers that are rejected, by check --------------------------------------------------------------

def _wrong_shape(answer):
    return {**answer, "extra": 1}


def _unknown_reference(answer):
    answer["chapters"][0]["evidence"] = ["fragment-9:9"]
    return answer


def _unlisted_fragment(answer):
    answer["chapters"][0]["fragment_ids"] = [*answer["chapters"][0]["fragment_ids"], "fragment-99"]
    return answer


def _unknown_candidate(answer):
    answer["chapters"][0]["candidates"] = ["zz"]
    return answer


def _reused_candidate(answer):
    answer["chapters"].append({**answer["chapters"][0], "candidates": answer["chapters"][0]["candidates"][:1]})
    return answer


def _repeated_concept(answer):
    chapter = answer["chapters"][0]
    chapter["concepts"] = ["Delivery"]
    chapter["grounded_concepts"] = [{"label": "Delivery", "evidence": ["e1"]}]
    return answer


def _unreviewed_outcome(answer):
    answer["synthesis"]["outcomes"] = ["o1"]
    return answer


def _with_concept(system, user, schema, coverage):
    answer = _valid(system, user, schema, coverage)
    ref = answer["chapters"][0]["evidence"][0]
    answer["chapters"][0]["concepts"] = [{"label": "Delivery", "evidence": [ref]}]
    return answer


def _with_agreement(system, user, schema, coverage):
    answer = _valid(system, user, schema, coverage)
    ref = answer["chapters"][0]["evidence"][0]
    answer["synthesis"]["outcomes"] = [{
        "kind": "agreement", "statement": "They agreed to open the channel.", "evidence": [ref],
        "modality": "stated", "certainty": "firm", "attribution": None, "actor": None, "due": None}]
    return answer


def test_a_transport_check_with_no_hint_is_logged_as_it_is_and_given_the_answer_format_hint():
    """No such check reaches synthesis today; if one does, the log keeps its code and no key is added."""
    systems = []

    class Models:
        def _ask(self, system, user, schema, **coverage):
            systems.append(system)
            if len(systems) == 1:
                raise _rejected("section_map_invalid", "fields", 0, "answer", "fields")
            return {"answer": 1}

    log = Log()
    result = text_synthesis._answered(Models(), log, "SYSTEM", "USER", {}, {"level": 1}, lambda answer: answer,
                                      (ValueError,), phase="synthesis")
    assert result == {"answer": 1}
    assert log.of("TEXT_SYNTHESIS_REJECTED") == [
        (8, {"reason": "section_map_invalid", "check": "fields", "attempt": 1, "level": 1})]
    assert systems[1] == "SYSTEM" + text_synthesis.RETRY_TEXT.format(check="fields") + " " + \
        text_synthesis.HINTS["answer_format"]


def _rejecting(mutate):
    return lambda system, user, schema, coverage: mutate(_valid(system, user, schema, coverage))


def _unparsable(*_):
    return _rejected("section_map_invalid", "answer_format", 0, "answer", "format")


# (check, run, number of the request whose answer is rejected, the rejected answer, earlier answers)
REJECTIONS = [
    ("answer_format", "native-final", 1, _unparsable, {}),
    ("answer_format", "native-levels", 1, _unparsable, {}),
    ("answer_format", "native-editorial", 3, _unparsable, {}),
    ("shape", "native-final", 1, _rejecting(_wrong_shape), {}),
    ("shape", "native-levels", 2, _rejecting(_wrong_shape), {}),
    ("shape", "speech-final", 1, _rejecting(_wrong_shape), {}),
    ("shape", "native-editorial", 3, _rejecting(_wrong_shape), {}),
    ("required_evidence", "native-final", 1, _rejecting(_unknown_reference), {}),
    ("required_evidence", "native-levels", 1, _rejecting(_unknown_reference), {}),
    ("required_evidence", "speech-final", 1, _rejecting(_unknown_reference), {}),
    ("chapter_references", "native-final", 1, _rejecting(_unlisted_fragment), {}),
    ("chapter_references", "native-levels", 2, _rejecting(_unlisted_fragment), {}),
    ("chapter_references", "speech-levels", 1, _rejecting(_unlisted_fragment), {}),
    # Nothing is left of the editorial answer once its unoffered IDs are dropped (SPEC-077): the guide's minimums refuse.
    ("missing_guide", "native-editorial", 3, _rejecting(_unknown_candidate), {}),
    ("missing_guide", "speech-levels", 3, _rejecting(_unknown_candidate), {}),
    ("candidate_reused", "native-editorial", 3, _rejecting(_reused_candidate), {}),
]


def _run(name, monkeypatch, overrides, log, seen=None):
    """Run one of the cases with the given scripted answers; `seen` collects the model before the run."""
    options = None
    if name.startswith("speech"):
        options = SpeechBrief(4, 4)
    levels = name.endswith(("levels", "editorial"))
    if levels:
        _small(monkeypatch)
    if name == "native-levels":
        monkeypatch.setattr(text_synthesis.text_editorial, "build_plan", lambda records, **kwargs: (" " * 9001, {}))
    model = Script(overrides, dispatch=_dispatcher(monkeypatch) if options else None)
    if seen is not None:
        seen.append(model)
    result = synthesize_text(_fragments(30 if levels else 3), model, log, options=options)
    return model, result


@pytest.mark.parametrize("check, name, number, rejected, earlier", REJECTIONS)
def test_a_rejected_answer_is_asked_again_with_the_hint_of_its_check(check, name, number, rejected, earlier,
                                                                    monkeypatch):
    monkeypatch.setattr(text_editorial, "QUOTE_BUDGET", 0 if check == "outcome_unreviewed" else 12_000)
    # What a run is when the same valid answer comes first.
    baseline_log = Log()
    baseline_model, expected = _run(name, monkeypatch, dict(earlier), baseline_log)
    log = Log()
    # Answers after the rejected one move one request later.
    overrides = {**{key: value for key, value in earlier.items() if key < number}, number: rejected}
    overrides.update({key + 1: value for key, value in earlier.items() if key >= number})
    model, result = _run(name, monkeypatch, overrides, log)
    first, second = model.requests[number - 1], model.requests[number]
    assert len(model.requests) == len(baseline_model.requests) + 1
    assert (second.user, second.schema) == (first.user, first.schema)
    assert second.system == expected_retry(first.system, check)
    assert {key: value for key, value in second.coverage.items() if key != "attempt"} == \
        {key: value for key, value in first.coverage.items() if key != "attempt"}
    assert (first.coverage["attempt"], second.coverage["attempt"]) == (1, 2)
    if name.startswith("speech"):
        suffix = first.sent[len(first.system):]
        assert suffix and second.sent == second.system + suffix
        assert ACTION_RULE not in HINTS[check]
    assert result == expected
    keys = {"editorial", "level", "first", "last"} if first.coverage.get("editorial") else \
        {"level", "first", "last", "final_round"}
    assert log.of("TEXT_SYNTHESIS_REJECTED") == [
        (8, {"reason": "section_map_invalid", "check": check, "attempt": 1,
             **{key: value for key, value in first.coverage.items() if key in keys}})]
    assert log.of("TEXT_SYNTHESIS_VALIDATED") == baseline_log.of("TEXT_SYNTHESIS_VALIDATED")
    assert model.fact_counts == baseline_model.fact_counts


def test_every_check_an_answer_can_reach_and_every_request_type_is_covered():
    # `unknown_candidate`, `concept_repeated` and `outcome_unreviewed` no longer refuse an editorial answer (SPEC-077);
    # their hints stay in the table, unsent.
    assert {case[0] for case in REJECTIONS} == set(HINTS) - {
        "meeting_evidence", "unknown_candidate", "concept_repeated", "outcome_unreviewed"}
    covered = {(name, number) for _, name, number, _, _ in REJECTIONS}
    assert {("native-levels", 1), ("native-final", 1), ("native-editorial", 3), ("speech-final", 1),
            ("speech-levels", 3)} <= covered  # intermediate, final, editorial, speech final, speech editorial


def test_the_code_chooses_the_retry_text_and_hint_of_each_check():
    for check, hint in HINTS.items():
        assert text_synthesis.retry_system("SYSTEM", check) == expected_retry("SYSTEM", check)
        assert hint in text_synthesis.retry_system("SYSTEM", check)
        assert ACTION_RULE not in text_synthesis.HINTS[check]
    # `missing_guide` cannot be reached from an answer: the code maps the error to the check of its hint.
    assert text_synthesis._check_of(ValueError("missing required guide")) == "missing_guide"
    assert set(text_synthesis.HINTS) == set(HINTS)


# ---- a rejected answer leaves no count behind --------------------------------------------------------------------

def test_an_editorial_rejection_after_an_omitted_fact_counts_nothing(monkeypatch):
    def omits_a_fact_then_fails(system, user, schema, coverage):
        answer = _valid(system, user, schema, coverage)
        answer["chapters"][0]["facts"] = ["x99"]  # not offered: restore_choices counts an omitted fact
        answer["synthesis"]["overview"][0]["candidates"] = ["zz"]  # and then the answer is rejected
        return answer

    log = Log()
    model, _ = _run("native-editorial", monkeypatch, {3: omits_a_fact_then_fails}, log)
    baseline_log = Log()
    baseline, _ = _run("native-editorial", monkeypatch, {}, baseline_log)
    assert [check for _, facts in log.of("TEXT_SYNTHESIS_REJECTED") for check in [facts["check"]]] == \
        ["missing_guide"]  # the only overview statement named an unoffered ID: it is dropped, none is left
    validated, = log.of("TEXT_SYNTHESIS_VALIDATED")[-1:]
    assert validated[1]["omitted_facts"] == 0
    assert log.of("TEXT_SYNTHESIS_VALIDATED") == baseline_log.of("TEXT_SYNTHESIS_VALIDATED")
    assert model.fact_counts == baseline.fact_counts
    assert model.fact_counts["dropped"] == 0


def test_a_final_rejection_after_the_guide_counted_omissions_counts_nothing(monkeypatch):
    def omits_then_fails(system, user, schema, coverage):
        answer = _valid(system, user, schema, coverage)
        first = answer["chapters"][0]
        first["facts"] = ["zz"]  # an unknown fact
        first["concepts"] = [{"label": "Unsupported", "evidence": ["fragment-9:9"]}]  # an unsupported concept
        answer["chapters"].append({**first, "evidence": ["fragment-9:9"]})  # then a chapter without evidence
        return answer

    log = Log()
    model, _ = _run("native-final", monkeypatch, {1: omits_then_fails}, log)
    baseline_log = Log()
    baseline, _ = _run("native-final", monkeypatch, {}, baseline_log)
    assert [facts["check"] for _, facts in log.of("TEXT_SYNTHESIS_REJECTED")] == ["required_evidence"]
    validated, = log.of("TEXT_SYNTHESIS_VALIDATED")
    assert (validated[1]["omitted_facts"], validated[1]["omitted_concepts"], validated[1]["omitted_evidence"]) \
        == (0, 0, 0)
    assert log.of("TEXT_SYNTHESIS_VALIDATED") == baseline_log.of("TEXT_SYNTHESIS_VALIDATED")
    assert model.fact_counts == baseline.fact_counts and model.fact_counts["dropped"] == 0


# ---- a second rejection fails as today, and nothing else is retried -----------------------------------------------

SECOND = [
    ("native-final", 1, _unparsable),
    ("native-final", 1, _rejecting(_unknown_reference)),
    ("speech-final", 1, _rejecting(_wrong_shape)),
    ("native-levels", 1, _rejecting(_unlisted_fragment)),
    ("native-editorial", 3, _rejecting(_unknown_candidate)),
    ("speech-levels", 3, _rejecting(_wrong_shape)),
]


@pytest.mark.parametrize("name, number, rejected", SECOND)
def test_a_second_rejection_fails_section_map_invalid_after_exactly_two_requests(name, number, rejected,
                                                                                monkeypatch):
    log = Log()
    overrides = {number: rejected, number + 1: rejected}
    with pytest.raises(ModelError, match="^section_map_invalid$"):
        _run(name, monkeypatch, overrides, log)
    rejections = log.of("TEXT_SYNTHESIS_REJECTED")
    assert [(importance, facts["attempt"]) for importance, facts in rejections] == [(8, 1), (4, 2)]
    assert rejections[0][1]["check"] == rejections[1][1]["check"]
    assert not [1 for _, facts in log.of("TEXT_SYNTHESIS_VALIDATED") if facts["final_round"]]  # no guide was made


def test_a_second_rejection_sends_no_third_request(monkeypatch):
    seen = []
    with pytest.raises(ModelError, match="^section_map_invalid$"):
        _run("native-final", monkeypatch, {1: _rejecting(_wrong_shape), 2: _rejecting(_wrong_shape),
                                          3: _valid}, Log(), seen)
    assert len(seen[0].requests) == 2


@pytest.mark.parametrize("error", ["model_answer_truncated", "model_refused", "model_budget", "model_timeout",
                                   "model_unreachable"])
def test_an_error_that_is_not_a_rejection_is_not_retried(error, monkeypatch):
    seen = []
    log = Log()
    with pytest.raises(ModelError, match=f"^{error}$"):
        _run("native-final", monkeypatch, {1: ModelError(error), 2: _valid}, log, seen)
    assert len(seen[0].requests) == 1 and not log.of("TEXT_SYNTHESIS_REJECTED")


def test_a_timed_out_intermediate_is_still_subdivided_and_its_parts_start_at_attempt_one(monkeypatch):
    log = Log()
    model, _ = _run("native-levels", monkeypatch, {1: ModelError("model_timeout")}, log)
    attempts = [r.coverage["attempt"] for r in model.requests]
    assert attempts == [1] * len(attempts)
    assert log.of("TEXT_SYNTHESIS_SUBDIVIDED") and not log.of("TEXT_SYNTHESIS_REJECTED")
    first, second = model.requests[0], model.requests[1]
    assert (first.coverage["first"], first.coverage["last"]) != (second.coverage["first"], second.coverage["last"])
    assert second.system == first.system  # a part is a fresh first request: no retry text


# ---- the request layer: the transport re-dispatch, the call limit and the deadline ---------------------------------

class _Clock:
    now = 1000.0


class _Role:
    name = "fictional-model"

    def __init__(self, answers):
        self.answers = list(answers)
        self.timeouts = []
        self.systems = []

    def ask(self, system, user, schema, timeout, **_):
        self.timeouts.append(timeout)
        self.systems.append(system)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer(system, user, schema) if callable(answer) else answer


def _real(role, log, *, calls=0, budget=1200.0, monkeypatch=None, advance=None):
    clock = _Clock()
    monkeypatch.setattr(section_models, "monotonic", lambda: clock.now)

    def trace(importance, event, **facts):
        if event == "TEXT_SYNTHESIS_REJECTED" and advance:
            clock.now += advance
        log(importance, event, **facts)

    roles = SimpleNamespace(text="fictional-model", authorized_text_role=lambda digest, kind=None: role)
    models = section_models.SectionModels(roles, "a" * 64, trace, clock.now + budget, kind="text")
    models.calls = calls
    return models, trace


def _good(coverage_final=1):
    return lambda system, user, schema: _valid(system, user, schema, {"final_round": coverage_final})


def _bad(system, user, schema):
    return _wrong_shape(_valid(system, user, schema, {"final_round": 1}))


def test_the_transport_re_dispatch_of_a_retry_keeps_its_attempt(monkeypatch):
    role = _Role([_bad, ModelError("model_unreachable"), _good()])
    log = Log()
    models, trace = _real(role, log, monkeypatch=monkeypatch)
    synthesize_text(_fragments(3), models, trace)
    requests = log.of("SECTION_MODEL_REQUEST")
    assert [facts["attempt"] for _, facts in requests] == [1, 2, 2]
    assert [facts["attempt"] for _, facts in log.of("SECTION_MODEL_RETRY")] == [2]
    assert [facts["attempt"] for _, facts in log.of("SECTION_MODEL_FAILED")] == [2]
    assert [facts["attempt"] for _, facts in log.of("SECTION_MODEL_RETURNED")] == [1, 2]
    assert role.systems[1] == role.systems[2] and role.systems[1].startswith(role.systems[0])
    assert [facts["attempt"] for _, facts in log.of("TEXT_SYNTHESIS_REJECTED")] == [1]
    # The retry is logged as a rejection and a request, never as a transport retry of its own.
    assert [facts["call"] for _, facts in log.of("SECTION_MODEL_RETRY")] == [2]


def test_a_real_role_sends_two_payloads_that_differ_only_in_the_system_message(monkeypatch):
    """The lowest seam of `Role.ask` is the child process: it is stubbed, so nothing touches the network."""
    extras = {"reasoning": {"enabled": False}}
    role = model_roles.Role("fictional-model", "https://example.invalid/v1", "test-key", request=extras)
    answers = [_bad, _good()]
    envelopes = []

    def child(argv, input, **kwargs):
        envelope = json.loads(input)
        envelopes.append(envelope)
        payload = envelope["payload"]
        answer = answers.pop(0)(payload["messages"][0]["content"], payload["messages"][1]["content"],
                                payload["response_format"]["json_schema"]["schema"])
        out = json.dumps({"content": json.dumps(answer)}).encode()
        return subprocess.CompletedProcess(argv, 0, stdout=out)

    monkeypatch.setattr(model_roles.subprocess, "run", child)
    log = Log()
    models, trace = _real(role, log, monkeypatch=monkeypatch)
    synthesize_text(_fragments(3), models, trace)
    first, second = (envelope["payload"] for envelope in envelopes)
    assert len(envelopes) == 2
    assert first["reasoning"] == second["reasoning"] == {"enabled": False}
    assert first["model"] == second["model"] == "fictional-model"
    assert first["response_format"] == second["response_format"]
    assert first["messages"][1] == second["messages"][1]
    assert {key: first[key] for key in first if key != "messages"} == \
        {key: second[key] for key in second if key != "messages"}
    system = first["messages"][0]["content"]
    assert second["messages"] == [{"role": "system", "content": expected_retry(system, "shape")}, first["messages"][1]]
    assert [facts["attempt"] for _, facts in log.of("TEXT_SYNTHESIS_REJECTED")] == [1]


def test_a_retry_after_the_128th_call_is_refused_by_the_gate(monkeypatch):
    role = _Role([_bad, _good()])
    log = Log()
    models, trace = _real(role, log, calls=127, monkeypatch=monkeypatch)
    with pytest.raises(ModelError, match="^model_budget$"):
        synthesize_text(_fragments(3), models, trace)
    assert len(role.timeouts) == 1 and models.calls == 128
    assert [facts["attempt"] for _, facts in log.of("TEXT_SYNTHESIS_REJECTED")] == [1]
    assert [facts["attempt"] for _, facts in log.of("SECTION_MODEL_REQUEST")] == [1]


def test_a_retry_after_the_deadline_is_refused_and_a_late_one_gets_the_time_left(monkeypatch):
    role = _Role([_bad, _good()])
    log = Log()
    models, trace = _real(role, log, advance=1300.0, monkeypatch=monkeypatch)
    with pytest.raises(ModelError, match="^model_budget$"):
        synthesize_text(_fragments(3), models, trace)
    assert len(role.timeouts) == 1
    assert [facts["attempt"] for _, facts in log.of("SECTION_MODEL_REQUEST")] == [1]

    role = _Role([_bad, _good()])
    models, trace = _real(role, Log(), advance=1150.0, monkeypatch=monkeypatch)
    synthesize_text(_fragments(3), models, trace)
    assert role.timeouts == [1200.0, 50.0]  # all the time left (SPEC-072)
    role = _Role([_bad, _good()])
    models, trace = _real(role, Log(), advance=10.0, monkeypatch=monkeypatch)
    synthesize_text(_fragments(3), models, trace)
    assert role.timeouts == [1200.0, 1190.0]


def test_an_answer_the_transport_cannot_parse_is_logged_and_asked_once_more(monkeypatch):
    role = _Role([ModelError("model_answer_invalid"), _good()])
    log = Log()
    models, trace = _real(role, log, monkeypatch=monkeypatch)
    synthesize_text(_fragments(3), models, trace)
    assert [(i, facts["check"], facts["attempt"]) for i, facts in log.of("TEXT_SYNTHESIS_REJECTED")] == \
        [(8, "answer_format", 1)]
    assert role.systems[1] == expected_retry(role.systems[0], "answer_format")


def test_an_editorial_answer_with_nothing_left_after_its_drops_is_refused_twice_and_ends_the_description(monkeypatch):
    # SPEC-077, AC-2: every chapter names only unoffered IDs, twice: `missing_guide`, then `section_map_invalid`.
    log = Log()
    bad = _rejecting(_unknown_candidate)
    seen = []
    with pytest.raises(ModelError, match="section_map_invalid"):
        _run("native-editorial", monkeypatch, {3: bad, 4: bad}, log, seen)
    assert len([r for r in seen[0].requests if r.coverage.get("editorial")]) == 2  # asked once more, no third time
    assert [(facts["check"], facts["attempt"]) for _, facts in log.of("TEXT_SYNTHESIS_REJECTED")][-2:] == [
        ("missing_guide", 1), ("missing_guide", 2)]
    dropped = log.of("TEXT_EDITORIAL_DROPPED")
    assert dropped and all(facts["check"] in {"unknown_candidate", "no_candidate_left"} for _, facts in dropped)
    assert [facts["attempt"] for _, facts in dropped][:1] == [1] and {facts["attempt"] for _, facts in dropped} == {1, 2}
