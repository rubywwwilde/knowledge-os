"""A rejected discovery answer is asked again once, then its window is split once (SPEC-017)."""

import json
import time

import pytest

from memory_os import section_models
from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.section_map import build_section_map
from memory_os.section_models import RETRY_NOTE, SectionModels
from memory_os.section_windows import SectionMapError, SectionSource, Window, split_window
from memory_os.text_fragments import build_fragments
from speech_golden_cases import CASES, DURATION
from speech_guide_harness import run, script_discovery

DIGEST = "1" * 64
BODY = "Tide one.\n\nTide two.\n\nTide three.\n\nTide four.\n\nTide five.\n\nTide six.\n\nTide seven.\n"
SPANS = [{"start_byte": 0, "end_byte": len(BODY.encode()), "eligible": True}]
NOTE = RETRY_NOTE.format(check="fragment_fields", field="summary", rule="blank")


def fragment(start, summary="Tides were discussed."):
    return {"start": start, "title": "Tides", "summary": summary, "credits": [], "claims": [],
            "time_cues": [], "concepts": [], "mentions": [], "passages": [], "signals": []}


class Provider:
    """The model role under the request layer: a script of steps for discovery requests."""

    def __init__(self, monkeypatch, script, kind="text"):
        self.script = list(script)
        self.requests = []  # (system, user, step)
        self.dispatches = 0
        monkeypatch.setattr(Role, "ask", lambda role, *args, **_: self.ask(role, *args))
        self.events = []
        self.models = SectionModels(ModelRoles(text_role=Role("fixture", "http://127.0.0.1", "")), DIGEST,
                                    lambda _, name, **facts: self.events.append((name, facts)),
                                    time.monotonic() + 60, kind=kind)

    def ask(self, role, system, user, schema, timeout):
        self.dispatches += 1
        step = self.script.pop(0) if self.script else "ok"
        self.requests.append((system, user, step))
        if step == "drop":
            error = ModelError("model_unreachable")
            error.child_end, error.transport_error = "exit_ok", "reset"
            raise error
        if step == "cut":
            raise ModelError("model_answer_truncated")
        if step == "limit":  # an answer past the answer limit (SPEC-072), not one the provider cut
            error = ModelError("model_answer_truncated")
            error.child_end = "answer_limit"
            raise error
        if step == "junk":
            raise ModelError("model_answer_invalid")
        properties = schema.get("properties", {})
        if "fragments" not in properties and "sections" not in properties:
            return {}
        rows = [json.loads(line) for line in user.split("\n")]
        blank = "  " if step == "bad" else None
        if "fragments" in properties:
            return {"fragments": [fragment(1, **({"summary": blank} if blank else {}))]}
        word = rows[0]["text"].split()[0].strip(".")
        return {"sections": [{"start": 1, "title": blank or "Tides", "summary": "Summary", "keywords": [word],
                              "credits": [], "claims": []}]}

    def named(self, name):
        return [facts for event, facts in self.events if event == name]


def native(provider, body=BODY, spans=None):
    return build_fragments(body, spans or [{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}],
                           provider.models, lambda level, name, **facts: provider.events.append((name, facts)))


def test_one_rejected_answer_is_asked_again_with_the_same_text_and_a_fixed_sentence(monkeypatch):
    provider = Provider(monkeypatch, ["bad"])
    fragments, _ = native(provider)
    (first, second) = provider.requests
    assert first[1] == second[1] and first[2] == "bad"
    assert second[0] == first[0] + NOTE
    assert "Tide" not in NOTE and "fragment_fields" in NOTE and "summary" in NOTE and "blank" in NOTE
    assert len(provider.requests) == 2 and len(fragments) == 1
    rejected, = provider.named("SECTION_RECORD_REJECTED")
    assert rejected == {"phase": "discovery", "window": 1, "record": 1, "check": "fragment_fields",
                        "field": "summary", "rule": "blank"}
    retry, = provider.named("SECTION_MODEL_RETRY")
    assert retry == {"call": 1, "reason": "section_map_invalid", "check": "fragment_fields", "phase": "discovery",
                     "window": 1, "candidates": 7, "source_characters": len(BODY), "attempt": 2}
    assert provider.named("SECTION_WINDOW_SPLIT") == []
    validated, = provider.named("SECTION_WINDOW_VALIDATED")
    assert validated["attempt"] == 2 and "part" not in validated
    assert [facts.get("attempt") for facts in provider.named("SECTION_MODEL_REQUEST")] == [None, 2]


def test_a_valid_answer_makes_one_request_with_the_old_keys(monkeypatch):
    provider = Provider(monkeypatch, [])
    native(provider)
    assert len(provider.requests) == 1 and RETRY_NOTE[:20] not in provider.requests[0][0]
    request, = provider.named("SECTION_MODEL_REQUEST")
    assert set(request) == {"call", "characters", "phase", "window", "candidates", "source_characters"}
    prepared, = provider.named("SECTION_WINDOW_PREPARED")
    assert set(prepared) == {"phase", "window", "stream_start", "stream_end", "characters", "candidates"}
    assert not provider.named("SECTION_MODEL_RETRY") and not provider.named("SECTION_RECORD_REJECTED")


def test_two_rejections_split_the_window_at_the_specified_cut_and_cover_every_character_once(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "bad"])
    fragments, _ = native(provider)
    whole, again, part1, part2 = provider.requests
    rows = [json.loads(line) for line in whole[1].split("\n")]
    assert len(rows) == 7 and again[1] == whole[1] and part1[0] == part2[0] == whole[0]
    one, two = ([json.loads(line) for line in request[1].split("\n")] for request in (part1, part2))
    # m = 7 // 2 = 3: part 1 holds candidates 1-3, part 2 candidates 4-7, both renumbered from 1.
    assert [row["candidate"] for row in one] == [1, 2, 3] and [row["candidate"] for row in two] == [1, 2, 3, 4]
    assert [row["text"] for row in one + two] == [row["text"] for row in rows]
    assert "".join(row["text"] for row in one + two) == BODY
    (a, b) = fragments.values()
    assert (a["start_byte"], a["end_byte"], b["start_byte"], b["end_byte"]) == (
        0, len("".join(row["text"] for row in one).encode()), len("".join(row["text"] for row in one).encode()),
        len(BODY.encode()))
    split, = provider.named("SECTION_WINDOW_SPLIT")
    assert split == {"phase": "discovery", "window": 1, "candidates": 7, "split_after": 3, "reason": "section_map_invalid"}
    parts = [facts for facts in provider.named("SECTION_WINDOW_PREPARED") if "part" in facts]
    assert [(p["part"], p["candidates"]) for p in parts] == [(1, 3), (2, 4)]
    assert parts[0]["stream_end"] == parts[1]["stream_start"] and parts[1]["stream_end"] == len(BODY)
    assert parts[0]["characters"] + parts[1]["characters"] == len(BODY)
    requests = provider.named("SECTION_MODEL_REQUEST")
    assert [(r["window"], r.get("part"), r.get("attempt")) for r in requests] == [
        (1, None, None), (1, None, 2), (1, 1, None), (1, 2, None)]
    assert [facts.get("part") for facts in provider.named("SECTION_WINDOW_VALIDATED")] == [1, 2]
    assert len(provider.named("SECTION_RECORD_REJECTED")) == 2


@pytest.mark.parametrize("count", [2, 3, 4, 5, 8, 11, 256])
def test_the_split_is_exact_for_every_window_size(count):
    window = Window(10, 10 + count * 7, tuple(10 + 7 * n for n in range(count)))
    one, two = split_window(window, count // 2)
    assert one.start == window.start and one.end == two.start == window.positions[count // 2]
    assert two.end == window.end and one.positions + two.positions == window.positions
    assert one.positions[0] == one.start and two.positions[0] == two.start
    assert len(one.positions) == count // 2 and len(two.positions) == count - count // 2


def test_a_part_is_retried_once_and_never_split_again(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "bad", "bad", "ok", "bad", "ok"])
    fragments, _ = native(provider)
    assert len(provider.requests) == 6 and len(fragments) == 2
    assert [(r.get("part"), r.get("attempt")) for r in provider.named("SECTION_MODEL_REQUEST")] == [
        (None, None), (None, 2), (1, None), (1, 2), (2, None), (2, 2)]
    assert len(provider.named("SECTION_WINDOW_SPLIT")) == 1
    retries = provider.named("SECTION_MODEL_RETRY")
    assert [(r.get("part"), r["attempt"]) for r in retries] == [(None, 2), (1, 2), (2, 2)]


def test_a_part_that_fails_twice_ends_the_description_after_exactly_six_answers(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "bad", "bad", "ok", "bad", "bad", "ok", "ok", "ok"])
    with pytest.raises(SectionMapError, match="section_map_invalid") as caught:
        native(provider)
    assert type(caught.value) is SectionMapError  # the failure class is what it was before
    assert len(provider.requests) == provider.dispatches == 6
    rejected = provider.named("SECTION_RECORD_REJECTED")[-1]
    assert rejected["part"] == 2 and rejected["attempt"] == 2


def test_a_window_of_one_candidate_is_asked_twice_and_not_split(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "bad", "ok"])
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        native(provider, "Only one block.\n", None)
    assert len(provider.requests) == 2 and not provider.named("SECTION_WINDOW_SPLIT")


def test_a_cut_answer_goes_straight_to_the_split_and_is_not_asked_again_at_the_same_size(monkeypatch):
    provider = Provider(monkeypatch, ["cut"])
    fragments, _ = native(provider)
    assert len(provider.requests) == 3 and len(fragments) == 2
    rejected, = provider.named("SECTION_RECORD_REJECTED")
    assert rejected == {"phase": "discovery", "window": 1, "record": 0, "check": "answer_truncated",
                        "field": "answer", "rule": "truncated"}
    split, = provider.named("SECTION_WINDOW_SPLIT")
    assert split["reason"] == "model_answer_truncated" and split["split_after"] == 3
    assert not provider.named("SECTION_MODEL_RETRY")


def test_a_cut_answer_of_a_part_or_of_a_single_candidate_ends_with_the_truncated_reason(monkeypatch):
    provider = Provider(monkeypatch, ["cut", "ok", "cut"])
    with pytest.raises(ModelError, match="model_answer_truncated"):
        native(provider)
    assert len(provider.requests) == 3
    provider = Provider(monkeypatch, ["cut"])
    with pytest.raises(ModelError, match="model_answer_truncated"):
        native(provider, "Only one block.\n", None)
    assert len(provider.requests) == 1


def test_a_second_cut_after_a_rejection_splits_with_the_truncated_reason(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "cut"])
    native(provider)
    assert len(provider.requests) == 4
    assert provider.named("SECTION_WINDOW_SPLIT")[0]["reason"] == "model_answer_truncated"


def test_a_cut_final_answer_ends_with_the_truncated_reason_and_is_not_asked_again(monkeypatch):
    provider = Provider(monkeypatch, ["cut"])
    toc = {"id-1": dict(title="Title", summary="Summary", keywords=["key"], eligible_bytes=1, local_bytes=0)}
    with pytest.raises(ModelError, match="model_answer_truncated"):
        provider.models.synthesize(toc)
    assert provider.dispatches == 1


def test_an_unparseable_answer_is_a_rejection_with_its_own_check(monkeypatch):
    provider = Provider(monkeypatch, ["junk"])
    native(provider)
    rejected, = provider.named("SECTION_RECORD_REJECTED")
    assert (rejected["record"], rejected["check"], rejected["field"], rejected["rule"]) == (
        0, "answer_format", "answer", "format")
    assert len(provider.requests) == 2
    assert RETRY_NOTE.format(check="answer_format", field="answer", rule="format") in provider.requests[1][0]


@pytest.mark.parametrize("answer, expected", [
    ({"fragments": [fragment(1, summary="s" * 401)]}, ("summary", "length")),
    ({"fragments": [fragment(1, summary="a\x00b")]}, ("summary", "control")),
    ({"fragments": [{**fragment(1), "credits": [{"role": "boss", "value": "v", "quote": "q"}]}]}, ("credits", "enum")),
    ({"fragments": [{**fragment(1), "signals": "x"}]}, ("signals", "type")),
    ({"fragments": [{**fragment(1), "concepts": [{"label": "a"}]}]}, ("concepts", "keys")),
    ({"fragments": [{**fragment(1), "mentions": [{"quote": "q"}] * 9}]}, ("mentions", "count")),
    ({"fragments": [fragment(2)]}, ("start", "order")),
    ({"fragments": [fragment(True)]}, ("start", "type")),
    ({"fragments": []}, ("answer", "count")),
    ({"fragments": [fragment(1), {"start": 2}]}, ("answer", "keys")),
])
def test_the_codes_of_a_rejection_name_the_failed_field_and_rule(answer, expected):
    from memory_os.section_windows import Rejection
    from memory_os.text_fragments import _parse_window

    with pytest.raises(Rejection) as caught:
        _parse_window(answer, Window(0, 9, (0, 3, 6)))
    assert (caught.value.field, caught.value.rule) == expected


def test_nothing_of_a_rejected_answer_is_kept(monkeypatch):
    # A second record is invalid; the valid first record is not kept alone.
    class Mixed(Provider):
        def ask(self, role, system, user, schema, timeout):
            answer = super().ask(role, system, user, schema, timeout)
            if len(self.requests) == 1:
                answer["fragments"].append({**fragment(2), "title": ""})
            return answer

    provider = Mixed(monkeypatch, [])
    fragments, _ = native(provider)
    assert len(provider.requests) == 2 and len(fragments) == 1
    rejected, = provider.named("SECTION_RECORD_REJECTED")
    assert (rejected["record"], rejected["field"], rejected["rule"]) == (2, "title", "blank")


def test_every_recovery_request_passes_the_call_gate(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "bad", "bad", "bad"])
    monkeypatch.setattr(section_models, "TEXT_CALLS", 3)
    with pytest.raises(ModelError, match="model_budget"):
        native(provider)
    assert provider.dispatches == 3 == provider.models.calls


def test_the_deadline_falls_during_recovery_and_ends_with_the_budget_reason(monkeypatch):
    provider = Provider(monkeypatch, ["bad"])
    ask = Role.ask

    def late(role, system, user, schema, timeout, **_):
        answer = ask(role, system, user, schema, timeout)
        provider.models.deadline = time.monotonic()  # the first answer returns at the deadline
        return answer

    monkeypatch.setattr(Role, "ask", late)
    with pytest.raises(ModelError, match="model_budget"):
        native(provider)
    assert provider.dispatches == 1


def test_every_recovery_request_repeats_the_source_check(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "bad"])
    guards = []
    provider.models.check_source = lambda: guards.append(True)
    native(provider)
    assert len(guards) == provider.dispatches == 4


def test_a_changed_source_during_recovery_ends_the_description(monkeypatch):
    provider = Provider(monkeypatch, ["bad"])
    guards = []

    def check():
        guards.append(True)
        if len(guards) == 2:
            raise ModelError("source_changed")

    provider.models.check_source = check
    with pytest.raises(ModelError, match="source_changed"):
        native(provider)
    assert provider.dispatches == 1


@pytest.mark.parametrize("kind", ["text", "pdf", "media"])
def test_an_unreachable_model_is_asked_once_more_for_every_kind(monkeypatch, kind):
    provider = Provider(monkeypatch, ["drop"], kind=kind)
    if kind == "media":
        monkeypatch.setattr(ModelRoles, "authorized_text_role", lambda self, digest: self.text_role)
    assert provider.models._ask("system", "same", {}, phase="discovery") == {}
    assert provider.dispatches == provider.models.calls == 2
    retry, = provider.named("SECTION_MODEL_RETRY")
    assert retry["reason"] == "model_unreachable"
    provider = Provider(monkeypatch, ["drop", "drop"], kind=kind)
    with pytest.raises(ModelError, match="model_unreachable"):
        provider.models._ask("system", "same", {}, phase="discovery")
    assert provider.dispatches == 2


def test_a_dropped_connection_in_recovery_is_re_sent_with_the_same_tags(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "drop"])
    native(provider)
    assert len(provider.requests) == 3
    resent = [facts for facts in provider.named("SECTION_MODEL_RETRY") if facts["reason"] == "model_unreachable"]
    assert [(facts.get("attempt"), facts["window"]) for facts in resent] == [(2, 1)]
    failed, = provider.named("SECTION_MODEL_FAILED")
    assert set(failed) == {"call", "reason", "elapsed_ms", "child_end", "transport_error", "phase", "window",
                           "candidates", "source_characters", "attempt"}
    assert (failed["call"], failed["reason"], failed["child_end"], failed["transport_error"]) == (
        2, "model_unreachable", "exit_ok", "reset")


# PDF: the same mechanism through the parser of section maps.

PDF_BODY = "Alpha one.\n\nBeta two.\n\nGamma three.\n\nDelta four.\n"


def pdf(provider):
    source = SectionSource(PDF_BODY, [{"start_byte": 0, "end_byte": len(PDF_BODY.encode()), "page": 1, "eligible": True}])
    spans = source.spans
    return build_section_map(PDF_BODY, spans, provider.models.discover,
                             lambda level, name, **facts: provider.events.append((name, facts)),
                             recover=True, models=provider.models)


def test_pdf_discovery_retries_then_splits_with_the_window_number_kept(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "bad"], kind="pdf")
    toc, marked = pdf(provider)
    whole, again, part1, part2 = provider.requests
    assert whole[1] == again[1] and again[0] == whole[0] + RETRY_NOTE.format(check="metadata", field="title", rule="blank")
    one, two = ([json.loads(line) for line in request[1].split("\n")] for request in (part1, part2))
    assert [row["candidate"] for row in one] == [1, 2] and [row["candidate"] for row in two] == [1, 2]
    assert "".join(row["text"] for row in one + two) == PDF_BODY
    (a, b) = toc.values()
    assert (a["start_byte"], a["end_byte"], b["start_byte"], b["end_byte"]) == (
        0, len("Alpha one.\n\nBeta two.\n\n"), len("Alpha one.\n\nBeta two.\n\n"), len(PDF_BODY))
    assert {facts["window"] for facts in provider.named("SECTION_MODEL_REQUEST")} == {1}
    assert provider.models.windows == 0  # recovery never advances the counter
    rejected = provider.named("SECTION_RECORD_REJECTED")
    assert [(r["check"], r["field"], r["rule"]) for r in rejected] == [("metadata", "title", "blank")] * 2
    assert provider.named("SECTION_WINDOW_SPLIT")[0]["split_after"] == 2
    assert provider.named("SECTION_WINDOW_VALIDATED")[-1]["part"] == 2


def test_pdf_wrapped_claim_keeps_its_literal_evidence_in_one_request(monkeypatch):
    body = "Écho records a\n  high tide.\n"
    spans = [{"start_byte": 0, "end_byte": len(body.encode()), "page": 1, "eligible": True}]
    quote = "records a\n  high tide."
    class Wrapped(Provider):
        def ask(self, *args, **kwargs):
            answer = super().ask(*args, **kwargs)
            answer["sections"][0]["claims"] = [{
                "subject": "Écho\tstation", "relation": "records\r\n  changes",
                "object": "a high\u2028tide", "attribution": "station\u2029reading", "quote": quote,
            }]
            return answer

    provider = Wrapped(monkeypatch, [], kind="pdf")
    toc, _ = build_section_map(body, spans, provider.models.discover, recover=True, models=provider.models)
    section, = toc.values()
    claim, = section["claims"]
    evidence = claim.pop("evidence")
    assert claim == {"subject": "Écho station", "relation": "records changes",
                     "object": "a high tide", "attribution": "station reading"}
    assert evidence["quote"] == body.encode()[evidence["start_byte"]:evidence["end_byte"]].decode() == quote
    assert provider.dispatches == 1


@pytest.mark.parametrize(("field", "value", "rule"), [
    ("object", "high\n\x07tide", "control"), ("quote", "high\x07tide", "control"),
    ("subject", "a" * 159 + "\r\nb", "length"), ("relation", 3, "type"),
])
def test_pdf_malformed_claim_still_rejects_the_answer(monkeypatch, field, value, rule):
    class Invalid(Provider):
        def ask(self, *args, **kwargs):
            answer = super().ask(*args, **kwargs)
            claim = dict(subject="Tide", relation="covers\na", object="bank", attribution="Observer",
                         quote="Alpha one.")
            claim[field] = value
            answer["sections"][0]["claims"] = [claim]
            return answer

    provider = Invalid(monkeypatch, [], kind="pdf")
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        pdf(provider)
    rejected = provider.named("SECTION_RECORD_REJECTED")
    assert all((r["check"], r["field"], r["rule"]) == ("evidence_fields", "claims", rule) for r in rejected)
    assert len(rejected) == provider.dispatches == 4


def test_pdf_discovery_keeps_nothing_of_a_rejected_answer(monkeypatch):
    class Late(Provider):
        def ask(self, role, system, user, schema, timeout):
            answer = super().ask(role, system, user, schema, timeout)
            if len(self.requests) == 1:  # a valid first record, then a keyword the window does not hold
                answer["sections"].append({**answer["sections"][0], "start": 2, "keywords": ["absent"]})
            return answer

    provider = Late(monkeypatch, [], kind="pdf")
    toc, _ = pdf(provider)
    assert len(provider.requests) == 2 and len(toc) == 1
    rejected, = provider.named("SECTION_RECORD_REJECTED")
    assert (rejected["check"], rejected["field"], rejected["rule"], rejected["record"]) == (
        "keyword_grounding", "keywords", "grounding", 2)


class PdfKeywords(Provider):
    def __init__(self, monkeypatch, keywords, script=()):
        super().__init__(monkeypatch, script, kind="pdf")
        self.keywords = keywords

    def ask(self, *args, **kwargs):
        answer = super().ask(*args, **kwargs)
        answer["sections"][0]["keywords"] = self.keywords
        return answer


def test_pdf_keeps_good_keyword_siblings_without_a_retry(monkeypatch):
    provider = PdfKeywords(monkeypatch, ["Gamma", "unknown term", "wrong\nline", "Alpha"])
    toc, _ = pdf(provider)
    section, = toc.values()
    assert section["keywords"] == ["Gamma", "Alpha"] and provider.dispatches == 1
    assert not provider.named("SECTION_RECORD_REJECTED")


def test_pdf_keyword_recovery_uses_only_its_own_native_runs(monkeypatch):
    prefix, middle, suffix = "École reports.\n\n", "Hidden observation.\n\n", "Gamma rises.\n"
    body = prefix + middle + suffix
    lo = len(prefix.encode())
    hi = lo + len(middle.encode())
    spans = [{"start_byte": 0, "end_byte": lo, "page": 1, "eligible": True},
             {"start_byte": lo, "end_byte": hi, "page": 1, "eligible": False},
             {"start_byte": hi, "end_byte": len(body.encode()), "page": 1, "eligible": True}]
    class TwoSections(PdfKeywords):
        def ask(self, *args, **kwargs):
            answer = super().ask(*args, **kwargs)
            answer["sections"].append({**answer["sections"][0], "start": 2, "keywords": ["École"]})
            return answer

    provider = TwoSections(monkeypatch, ["Hidden"])
    toc, _ = build_section_map(body, spans, provider.models.discover, recover=True, models=provider.models)
    left, right = toc.values()
    assert left["keywords"] == ["École", "reports"] and right["keywords"] == ["Gamma", "rises"]
    assert provider.dispatches == 2 and provider.requests[0][1] == provider.requests[1][1]


def test_pdf_split_parts_can_select_local_keywords_on_the_first_answer(monkeypatch):
    provider = PdfKeywords(monkeypatch, ["broken\nkeyword"], ["bad", "bad"])
    toc, _ = pdf(provider)
    left, right = toc.values()
    assert provider.dispatches == 4 and len(provider.named("SECTION_WINDOW_SPLIT")) == 1
    for section in (left, right):
        native = PDF_BODY[section["start_byte"]:section["end_byte"]]
        assert 1 <= len(section["keywords"]) <= 3 and all(term in native for term in section["keywords"])


def test_pdf_without_a_source_keyword_option_ends_after_its_retry(monkeypatch):
    provider = PdfKeywords(monkeypatch, ["missing"])
    body = "x.\n"
    spans = [{"start_byte": 0, "end_byte": len(body), "page": 1, "eligible": True}]
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        build_section_map(body, spans, provider.models.discover, recover=True, models=provider.models)
    assert provider.dispatches == 2


@pytest.mark.parametrize(("keywords", "rule"), [
    (["Alpha", 3], "type"), (["Alpha", ""], "blank"), (["Alpha", "x" * 81], "length"),
    (["Alpha", "Alpha"], "format"), ([], "count"), (["word"] * 9, "count"),
])
def test_pdf_keyword_recovery_preserves_shape_checks(monkeypatch, keywords, rule):
    provider = PdfKeywords(monkeypatch, keywords)
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        pdf(provider)
    assert provider.dispatches == 4
    assert all(event["rule"] == rule for event in provider.named("SECTION_RECORD_REJECTED"))


def test_pdf_discovery_truncated_answer_splits_at_once_and_unparseable_gets_its_check(monkeypatch):
    provider = Provider(monkeypatch, ["cut"], kind="pdf")
    toc, _ = pdf(provider)
    assert len(provider.requests) == 3 and len(toc) == 2
    provider = Provider(monkeypatch, ["junk"], kind="pdf")
    pdf(provider)
    rejected, = provider.named("SECTION_RECORD_REJECTED")
    assert (rejected["check"], rejected["record"], rejected["field"], rejected["rule"]) == (
        "answer_format", 0, "answer", "format")


def test_pdf_double_failure_of_a_part_ends_section_map_invalid(monkeypatch):
    provider = Provider(monkeypatch, ["bad", "bad", "ok", "bad", "bad"], kind="pdf")
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        pdf(provider)
    assert provider.dispatches == 5


def test_without_the_request_layer_a_rejected_map_answer_ends_at_once():
    body = "Alpha one.\n"
    spans = [{"start_byte": 0, "end_byte": len(body.encode()), "page": 1, "eligible": True}]
    asked = []
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        build_section_map(body, spans, lambda candidates: asked.append(candidates) or [], recover=False)
    assert len(asked) == 1


# Speech: the same mechanism over transcript segments.

SEGMENTS, _PLAN, FINAL = CASES["brief_typed"]
PLAN = [(0, [0, 1, 2]), (3, [3, 4, 5])]


def speech(monkeypatch, script, **options):
    seen, events = [], []
    with monkeypatch.context() as patch:
        state = script_discovery(patch, script, seen, **options)
        state["result"] = run(patch, SEGMENTS, PLAN, FINAL, duration_ms=DURATION, trace=events)
    return seen, events, state


def test_speech_description_recovers_from_a_double_rejection_and_covers_every_segment_once(monkeypatch):
    seen, events, state = speech(monkeypatch, ["bad", "bad"])
    outcome, reason, markdown, fake, _ = state["result"]
    assert (outcome, reason) == ("done", "described") and len(seen) == 4
    part1, part2 = ([json.loads(line) for line in user.split("\n")] for _, user, _ in seen[2:])
    assert [row["candidate"] for row in part1] == [1, 2, 3] and [row["candidate"] for row in part2] == [1, 2, 3]
    assert "".join(row["text"] for row in part1 + part2) == "\n".join(text for _, _, text in SEGMENTS)
    assert [name for name, _ in events].count("SECTION_WINDOW_SPLIT") == 1
    split = dict(events)["SECTION_WINDOW_SPLIT"]
    assert (split["split_after"], split["candidates"]) == (3, 6)


def test_speech_description_with_valid_answers_makes_the_same_requests_as_before(monkeypatch):
    seen, events, state = speech(monkeypatch, [])
    assert state["result"][:2] == ("done", "described") and len(seen) == 1
    assert not {"SECTION_MODEL_RETRY", "SECTION_WINDOW_SPLIT", "SECTION_RECORD_REJECTED"} & {name for name, _ in events}


def test_speech_description_fails_after_the_bounded_recovery(monkeypatch):
    seen, events, state = speech(monkeypatch, ["bad"] * 9)
    assert state["result"][:2] == ("failed", "section_map_invalid") and len(seen) == 4


def test_speech_cut_discovery_answer_splits_at_once(monkeypatch):
    seen, _, state = speech(monkeypatch, ["cut"])
    assert state["result"][:2] == ("done", "described") and len(seen) == 3


def test_speech_unreachable_request_is_sent_once_more(monkeypatch):
    # Dispatch 1 is discovery, 2 the type request (SPEC-071), 3 the first synthesis request.
    _, _, control = speech(monkeypatch, [])
    _, events, one = speech(monkeypatch, [], dispatches={1: "drop"})
    assert one["result"][:2] == ("done", "described") and one["all"] == control["all"] + 1
    assert dict(events)["SECTION_MODEL_RETRY"]["reason"] == "model_unreachable"
    _, events, two = speech(monkeypatch, [], dispatches={1: "drop", 2: "drop"})
    assert two["result"][:2] == ("failed", "model_unreachable") and two["all"] == 2
    # The type request is sent once more as well, and a second failure leaves the type to the synthesis answer.
    _, events, typed = speech(monkeypatch, [], dispatches={2: "drop"})
    assert typed["result"][:2] == ("done", "described") and typed["all"] == control["all"] + 1
    assert dict(events)["SECTION_MODEL_RETRY"]["reason"] == "model_unreachable"
    _, events, fallback = speech(monkeypatch, [], dispatches={2: "drop", 3: "drop"})
    assert fallback["result"][:2] == ("done", "described") and fallback["all"] == control["all"] + 1
    assert dict(events)["DOC_TYPE_DECIDED"]["basis"] == "synthesis"
    # A synthesis request that fails twice still fails the description.
    _, events, last = speech(monkeypatch, [], dispatches={3: "drop", 4: "drop"})
    assert last["result"][:2] == ("failed", "model_unreachable") and last["all"] == 4


def test_no_script_of_answers_costs_more_than_six_per_window(monkeypatch):
    from itertools import product

    for script in product(["bad", "cut", "ok"], repeat=6):
        provider = Provider(monkeypatch, script)
        try:
            native(provider)
        except (ModelError, SectionMapError):
            pass
        assert provider.dispatches <= 6, script
