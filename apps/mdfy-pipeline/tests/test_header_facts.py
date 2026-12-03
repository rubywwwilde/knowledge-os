"""SPEC-020: the five kinds of fact in the header of a text, speech and PDF note.

Scripted model answers on invented sources; nothing here calls a model or reads a real file.
"""

import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import literal_rule
import pdf_note_reader
import speech_note_reader
from compact_note_reader import read_note as read_text_note
from header_fact_cases import (
    CATALOG, FACTS, FIXTURES, PDF_CREDITS, PDF_FACTS, TEXT, describe_pdf, describe_text, fact, facts_object, rows_of,
    text_script,
)
from memory_os import facts as header_facts, literal
from memory_os.model_roles import ModelError
from memory_os.speech.guide_wire import read_note as read_speech_note
from memory_os.speech.timeline import SpeechWireError
from memory_os.text_fragments import _parse_window, build_fragments
from memory_os.text_synthesis import synthesize_text
from memory_os.section_windows import Rejection, SectionMapError, Window
from speech_golden_cases import FIXTURES as SPEECH, V2, V3

# --- the one rule for a literal value ------------------------------------------------------------------

NOT_HOLDING = [
    ("500", "1500 requests"), ("5 s", "45 s idle"), ("must", "mustard"),
    ("200", "EUR 14,200"), ("14", "EUR 14,200"), ("200", "EUR 14 200"),
    ("14,200", "EUR 14,200.50"), ("5", "about 4.5 hours"),
    ("0,3 °C", "±0,3 °C"), ("30 °C", "−30 °C"),
    ("https://example.invalid/a", "https://example.invalid/a?b=1"), ("15", "15:00"),
    ("kestrel-shelving", "joel.achterberg@kestrel-shelving.example.invalid"),
    ("30 s", "30 s30"), ("a  b", "a  b"), ("", "text"), (" x", " x"), ("x\ty", "x\ty"),
]
HOLDING = [
    ("14,200", "EUR 14,200"), ("14 200", "EUR 14 200"), ("14 200", "EUR 14 200"),
    ("€14,200", "pay €14,200"), ("±0,3 °C", "±0,3 °C"),
    ("−30 °C", "−30 °C"), ("4.5", "about 4.5 hours"),
    ("https://example.invalid/a?b=1", "see https://example.invalid/a?b=1 now"), ("15:00", "at 15:00"),
    ("joel.achterberg@kestrel-shelving.example.invalid", "write joel.achterberg@kestrel-shelving.example.invalid"),
    ("Ltd", "Kestrel Ltd."), ("Fenna", "Fenna’s boat"), ("Мира", "Мира: да"),
    ("4.5", "4.6 4.5 4.6"), ("45 seconds", "so make it 45 seconds, not thirty"),
    ("45 seconds", "so make it 45\nseconds, not thirty"), ("45 seconds", "make it 45 seconds"),
    ("14,200", "14,200"), ("shall", "The Client shall give"),
]


CASES = json.loads((FIXTURES / "literal_rule_cases.json").read_text(encoding="utf-8"))  # shared with the host


@pytest.mark.parametrize("implementation", [literal, literal_rule])
def test_the_literal_rule_gives_the_shared_verdict_on_every_case_of_the_case_file(implementation):
    assert [case["name"] for case in CASES if implementation.holds(case["value"], case["text"]) != case["holds"]] == []
    assert len(CASES) >= 47 and any(case["holds"] for case in CASES) and any(not case["holds"] for case in CASES)


@pytest.mark.parametrize("implementation", [literal, literal_rule])
def test_the_literal_rule_refuses_every_cut_and_accepts_every_whole_copy(implementation):
    assert [case for case in NOT_HOLDING if implementation.holds(*case)] == []
    assert [case for case in HOLDING if not implementation.holds(*case)] == []


def test_the_two_implementations_of_the_rule_agree_on_every_case_and_on_random_strings():
    import random

    rng = random.Random(20)
    alphabet = "ab 1,.:/-+±−%  \n'’@"
    for _ in range(3000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 14)))
        start = rng.randrange(len(text))
        value = literal.collapse(text[start:start + rng.randint(1, 6)])
        assert literal.holds(value, text) == literal_rule.holds(value, text), (value, text)


def test_a_value_must_equal_its_collapse_and_hold_no_control_character():
    assert not literal.holds("a  b", "a  b") and not literal.holds(" a", " a") and not literal.holds("a\x07", "a\x07")
    assert literal.collapse(" a 　\n b ") == "a b"


def test_the_known_limits_are_accepted_by_code():
    # A value cut at an ASCII space or without its unit still passes; a person's reading catches it.
    assert literal.holds("200", "сумма 14 200 тенге")
    assert literal.holds("15", "15%") and literal.holds("50", "£50")


# --- golden notes ----------------------------------------------------------------------------------------

def test_the_text_golden_note_is_the_writer_output_and_the_independent_reader_accepts_it(tmp_path, monkeypatch):
    result, events, sent = describe_text(tmp_path, monkeypatch)
    assert (result.outcome, result.reason) == ("done", "described")
    golden = (FIXTURES / "text_v6" / "facts.md").read_text(encoding="utf-8")
    assert result.note["markdown"] == golden
    note = read_text_note(golden)
    assert note["header"]["section_map_version"] == 6
    kinds = [(row["id"], row["kind"]) for row in note["guide"] if row["id"][0] == "k"]
    assert kinds[:6] == [("k1", "identity")] * 0 + [(f"k{n}", "identity") for n in range(1, 7)]
    assert Counter(kind for _, kind in kinds) == {"identity": 6, "requirement": 3, "quantity": 2, "target": 3,
                                                  "event": 1}
    assert note["graph"]["edges"]  # the projection holds a node per fact row
    assert any(key.endswith("/guide/k7") for key in note["graph"]["nodes"])
    published = next(facts for block, facts in events if block == "HEADER_FACTS_PUBLISHED")
    assert published == {"route": "text", "facts_discovered": 13, "facts_chosen": 9, "facts_dropped": 0,
                         "facts_trimmed": 0, "facts_cap": 25, "facts": 9, "facts_event": 1, "facts_quantity": 2,
                         "facts_requirement": 3, "facts_target": 3, "identity_rows": 6, "identity_conflict": 1,
                         "identity_dropped": 0}


def test_requests_carry_aliases_of_at_most_sixteen_characters_never_stable_ids(tmp_path, monkeypatch):
    _, _, sent = describe_text(tmp_path, monkeypatch)
    final = next(user for kind, _, user in sent if kind == "final")
    offered = [item["id"] for row in rows_of(final) for item in row["facts"]]
    assert offered == [f"x{n}" for n in range(1, 10)] and max(map(len, offered)) <= 16
    assert "mdfy-smap" not in " ".join(item["id"] for row in rows_of(final) for item in row["facts"])
    assert not any("quotes" in item for row in rows_of(final) for item in row["facts"])
    assert not any(".k" in item["id"] for row in rows_of(final) for item in row["facts"])


def test_the_pdf_golden_note_is_the_writer_output_and_the_independent_reader_accepts_it(tmp_path, monkeypatch):
    result, events, _ = describe_pdf(tmp_path, monkeypatch)
    assert (result.outcome, result.reason) == ("done", "described")
    golden = (FIXTURES / "pdf_facts_v2" / "facts.md").read_text(encoding="utf-8")
    assert result.note["markdown"] == golden
    read = pdf_note_reader.read_note(golden)
    assert [row["values"] for row in read["identity"]] == [
        {"title": "Harbour Works Agreement"}, {"author": "Wen Okafor"}, {"date": "14 January 2027"},
        {"party": "Kestrel Shelving Ltd", "role": "Supplier"}]
    assert read["header"]["fact_version"] == 2 and list(read["facts"].values())[0][0]["values"] == {
        "force": "shall", "date": "by 1 March 2027"}
    published = next(facts for block, facts in events if block == "HEADER_FACTS_PUBLISHED")
    assert published["route"] == "pdf" and published["facts"] == 3 and published["identity_rows"] == 4
    window = next(info for name, info in events if name == "SECTION_WINDOW_VALIDATED")
    assert [window[f"facts_{kind}"] for kind in header_facts.READ_ORDER] == [1, 1, 2, 0, 0]
    assert sum(window[f"facts_{kind}"] for kind in header_facts.READ_ORDER) == window["facts"] == 4
    # Identity records first (the three credits, then the supplier), then the section's other facts in order; every
    # record names its section, and the sections hold no `facts` of their own.
    assert [(fact["id"], fact["source"], fact.get("topic")) for fact in read["header"]["facts"]] == [
        ("k1", "credit", None), ("k2", "credit", None), ("k3", "credit", None), ("k4", "fact", "mdfy-smap-0-1"),
        ("k5", "fact", "mdfy-smap-0-1"), ("k6", "fact", "mdfy-smap-0-1"), ("k7", "fact", "mdfy-smap-0-1")]
    assert "facts" not in read["header"]["section_toc"]["mdfy-smap-0-1"]
    assert [item["id"] for item in read["header"]["dates"]] == ["d1", "d2"]


def test_the_speech_golden_note_is_covered_by_the_speech_golden_tests():
    note = read_speech_note((SPEECH / "facts_all.md").read_text(encoding="utf-8"))
    assert note.version == 5 and any(row.row_id == "k1" and row.kind == "identity" for row in note.rows)


# --- discovery: grounding by code -------------------------------------------------------------------------

class Model:
    """A discovery model: answers every request with the given fragments and facts."""

    def __init__(self, facts, fragments=None):
        self.facts = facts
        self.fragments = fragments
        self.fact_counts = Counter()
        self.calls = 0

    def _ask(self, prompt, user, schema, **coverage):
        self.calls += 1
        fragments = self.fragments or [_fragment(1)]
        return {"fragments": fragments, "facts": facts_object(self.facts)}


def _fragment(start):
    return {"start": start, "title": "Part", "summary": "A part.", "credits": [], "claims": [], "time_cues": [],
            "concepts": [], "mentions": [], "passages": [], "signals": []}


def discover(body, facts, fragments=None):
    model = Model(facts, fragments)
    events = []
    spans = [{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}]
    store, credits = build_fragments(body, spans, model, lambda level, name, **info: events.append((name, info)))
    return store, credits, events, model


BODY = ("The fee is EUR 14,200 for 1500 requests.\n\nThe Client shall pay by 1 March 2027. The Client shall pay again.\n\n"
        "A note about mustard and 45 s idle time.\n")


def omitted(events):
    return {info["check"]: info["count"] for name, info in events if name == "FRAGMENT_EVIDENCE_OMITTED"}


def test_a_value_that_fails_the_literal_rule_drops_its_fact_and_is_counted():
    store, _, events, model = discover(BODY, [
        fact("quantity", "Requests", ["for 1500 requests"], amount="500"),
        fact("quantity", "Fee", ["The fee is EUR 14,200"], amount="200"),
        fact("quantity", "Idle", ["45 s idle time"], amount="5 s"),
        fact("requirement", "A fine", ["A note about mustard"], force="must"),
        fact("quantity", "Fee", ["The fee is EUR 14,200"], amount="EUR 14,200"),
    ])
    (kept,) = [f for e in store.values() for f in e["facts"]]
    assert kept["amount"]["value"] == "EUR 14,200" and kept["id"].endswith(".k1")
    assert omitted(events) == {"fact_value": 4}
    assert model.fact_counts["discovered"] == 1
    validated = next(info for name, info in events if name == "SECTION_WINDOW_VALIDATED")
    assert validated["facts"] == 1


def test_a_quote_that_matches_nothing_or_two_passages_or_no_quote_at_all():
    store, _, events, _ = discover(BODY, [
        fact("requirement", "Pay", ["The Client shall pay"], force="shall"),  # two matches in the body
        fact("requirement", "Pay", ["No such words were said"], force="shall"),  # no match
        fact("quantity", "Fee", ["The fee is EUR 14,200"], amount="EUR 14,200"),
    ])
    assert [f["kind"] for e in store.values() for f in e["facts"]] == ["quantity"]
    assert omitted(events) == {"fact_without_evidence": 2}


def test_no_fact_quote_check_is_emitted_any_more():
    _, _, events, _ = discover(BODY, [fact("quantity", "Fee", ["No such words"], amount="x")])
    assert "fact_quote" not in omitted(events)


def test_an_optional_value_that_holds_nowhere_is_removed_alone():
    store, _, events, _ = discover(BODY, [
        fact("requirement", "Pay", ["The Client shall pay by 1 March 2027"], force="shall", date="by 1 March")])
    (kept,) = [f for e in store.values() for f in e["facts"]]
    assert "date" in kept  # "by 1 March" is a whole-word prefix of the passage and holds
    store, _, events, _ = discover(BODY, [
        fact("requirement", "Pay", ["The Client shall pay by 1 March 2027"], force="shall", date="by 2 March")])
    (kept,) = [f for e in store.values() for f in e["facts"]]
    assert "date" not in kept and kept["force"]["value"] == "shall" and omitted(events) == {"fact_value": 1}


QUOTE = "The fee is EUR 14,200"


def _event(**changes):
    return {**fact("event", "x", [QUOTE], date="a"), **changes}


def _object(**lists):
    return {**{kind: [] for kind in header_facts.READ_ORDER}, **lists}


def _shape(facts, characters=len(BODY)):
    from memory_os.text_fragments import _parse_facts
    try:
        _parse_facts({"fragments": [], "facts": facts}, characters)
    except Rejection as raised:
        assert raised.check == "fact_shape"
        return raised.field, raised.rule
    return None


SHAPE_FAULTS = [
    ("the earlier single list", [dict(fact("event", "x", [QUOTE], date="a"), kind="event")], ("facts", "type")),
    ("an empty earlier single list", [], ("facts", "type")),
    ("a missing list", {k: [] for k in ("identity", "requirement", "quantity", "event")}, ("facts", "keys")),
    ("an unknown list", _object(bonus=[]), ("facts", "keys")),
    ("a list that is no list", _object(target={}), ("target_list", "type")),
    ("17 records in one content list", _object(event=[_event()] * 17), ("event_list", "count")),
    ("7 identity records", _object(identity=[dict(fact("identity", "", [QUOTE], party="A", role="B"))] * 7),
     ("identity_list", "count")),
    ("B + 1 content records over two lists", _object(event=[_event()] * 4, quantity=[
        dict(fact("quantity", "x", [QUOTE], amount="a"))] * 3), ("facts", "count")),
    ("a statement over 80", _object(event=[_event(statement="s" * 81)]), ("statement", "length")),
    ("a blank statement", _object(event=[_event(statement="")]), ("statement", "blank")),
    ("a quote over 160", _object(event=[_event(quote="q" * 161)]), ("quote", "length")),
    ("an identity quote over 320", _object(identity=[
        {"field": "party", "value": "A", "role": "", "quote": "q" * 321}]), ("quote", "length")),
    ("a value over 120", _object(event=[_event(date="d" * 121)]), ("date", "length")),
    ("a value that is no string", _object(event=[_event(date=["a"])]), ("date", "type")),
    ("an extra key", _object(event=[_event(kind="event")]), ("event_list", "keys")),
    ("a missing key", _object(event=[{k: v for k, v in _event().items() if k != "quote"}]), ("event_list", "keys")),
    ("a record that is no object", _object(event=["x"]), ("event_list", "type")),
    ("an identity field outside its five names", _object(identity=[
        {"field": "owner", "value": "A", "role": "", "quote": QUOTE}]), ("field", "enum")),
    ("an identity field that is no string", _object(identity=[
        {"field": 3, "value": "A", "role": "", "quote": QUOTE}]), ("field", "type")),
    ("a record of another kind's shape", _object(requirement=[_event()]), ("requirement_list", "keys")),
]


@pytest.mark.parametrize(("name", "facts", "expected"), SHAPE_FAULTS, ids=[case[0] for case in SHAPE_FAULTS])
def test_a_shape_fault_is_a_fault_of_the_answer_with_its_closed_code(name, facts, expected):
    # The window of BODY holds about 130 characters, so B = 6.
    assert _shape(facts) == expected


def test_a_shape_fault_follows_the_retry_then_split():
    window = Window(0, len(BODY), (0, 41))
    from memory_os.text_fragments import _parse_facts

    with pytest.raises(Rejection) as raised:
        _parse_window({"fragments": [_fragment(1)], "facts": _object(event=[_event()] * 17)}, window)
        _parse_facts({"fragments": [], "facts": _object(event=[_event()] * 17)}, len(BODY))
    assert (raised.value.check, raised.value.field, raised.value.rule) == ("fact_shape", "event_list", "count")


def test_an_answer_of_b_content_records_and_six_identity_records_is_accepted_and_one_more_is_not():
    bound = header_facts.fact_bound(len(BODY))
    parties = [dict(fact("identity", "", [QUOTE], party=f"P{n}", role="R")) for n in range(6)]
    events = [_event(date=str(n)) for n in range(bound)]
    assert _shape(_object(identity=parties, event=events)) is None
    assert _shape(_object(identity=parties, event=[*events, _event()])) == ("facts", "count")
    assert _shape(_object(identity=[*parties, parties[0]], event=events)) == ("identity_list", "count")
    # An answer with no facts key reads as five empty lists.
    from memory_os.text_fragments import _parse_facts
    assert _parse_facts({"fragments": []}, len(BODY)) == []


def test_the_lists_are_read_in_the_order_identity_requirement_quantity_event_target_each_in_answer_order():
    from memory_os.text_fragments import _parse_facts

    write = lambda order: {kind: [dict(r) for r in RECORDS[kind]] for kind in order}  # noqa: E731
    RECORDS = {
        "target": [dict(fact("target", "T", [QUOTE], target="t1")), dict(fact("target", "U", [QUOTE], target="t2"))],
        "event": [dict(fact("event", "E", [QUOTE], date="d1"))],
        "quantity": [dict(fact("quantity", "Q", [QUOTE], amount="a1"))],
        "requirement": [dict(fact("requirement", "R", [QUOTE], force="must", date="by d")),
                        dict(fact("requirement", "S", [QUOTE], force="may"))],
        "identity": [dict(fact("identity", "", [QUOTE], title="Ti")), dict(fact("identity", "", [QUOTE], party="Pa",
                                                                                role="Ro"))],
    }
    forward = _parse_facts({"fragments": [], "facts": write(header_facts.READ_ORDER)}, 10_000)
    backward = _parse_facts({"fragments": [], "facts": write(reversed(header_facts.READ_ORDER))}, 10_000)
    assert forward == backward  # the order the lists are written in does not matter
    assert [(row["kind"], row["statement"]) for row in forward] == [
        ("identity", ""), ("identity", ""), ("requirement", "R"), ("requirement", "S"), ("quantity", "Q"),
        ("event", "E"), ("target", "T"), ("target", "U")]
    # Each row is the earlier single record: the values of its kind, `[]` for every other field.
    first = forward[2]
    assert first["force"] == [{"value": "must"}] and first["date"] == [{"value": "by d"}] and first["amount"] == []
    assert forward[1]["party"] == [{"value": "Pa"}] and forward[1]["role"] == [{"value": "Ro"}]


def test_stable_ids_and_the_note_do_not_depend_on_the_order_the_lists_are_written_in(tmp_path, monkeypatch):
    forward = text_script(facts=facts_object(FACTS))
    reverse = text_script(facts=dict(reversed(list(facts_object(FACTS).items()))))
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = describe_text(tmp_path / "a", monkeypatch, script=forward)[0].note["markdown"]
    second = describe_text(tmp_path / "b", monkeypatch, script=reverse)[0].note["markdown"]
    assert first == second == (FIXTURES / "text_v6" / "facts.md").read_text(encoding="utf-8")


def test_the_per_kind_counts_of_a_window_sum_to_its_facts():
    store, _, events, _ = discover(BODY, [
        fact("requirement", "Pay", ["The Client shall pay by 1 March 2027"], force="shall"),
        fact("quantity", "Fee", [QUOTE], amount="EUR 14,200"),
        fact("event", "Day", ["by 1 March 2027. The Client"], date="1 March 2027"),
        fact("identity", "", ["A note about mustard"], title="A note"),
    ])
    validated = next(info for name, info in events if name == "SECTION_WINDOW_VALIDATED")
    kinds = {kind: validated[f"facts_{kind}"] for kind in header_facts.READ_ORDER}
    assert kinds == {"identity": 1, "requirement": 1, "quantity": 1, "event": 1, "target": 0}
    assert sum(kinds.values()) == validated["facts"] == 4
    # Stable ordinals follow the reading order: identity k1, requirement k2, quantity k3, event k4.
    ids = {f["kind"]: f["id"].rsplit(".", 1)[1] for e in store.values() for f in e["facts"]}
    assert ids == {"identity": "k1", "requirement": "k2", "quantity": "k3", "event": "k4"}


def test_an_empty_required_value_or_a_role_beside_another_field_is_dropped_alone_and_counted_as_fact_fields():
    quote = ["The fee is EUR 14,200"]
    store, _, events, _ = discover(BODY, [
        fact("event", "x", quote, date=""),  # the required value is empty
        fact("requirement", "x", quote, force=""),
        fact("identity", "", quote, party="", role="Supplier"),  # the value is empty
        fact("identity", "", quote, title="The fee", role="Supplier"),  # a role beside a field other than party
        fact("quantity", "Fee", quote, amount="EUR 14,200"),
    ])
    assert [f["kind"] for e in store.values() for f in e["facts"]] == ["quantity"]
    assert omitted(events) == {"fact_fields": 4}
    validated = next(info for name, info in events if name == "SECTION_WINDOW_VALIDATED")
    assert validated["facts"] == 1 and validated["facts_quantity"] == 1 and validated["facts_identity"] == 0


def test_a_discovery_answer_without_the_facts_key_has_none():
    store, _, events, _ = discover(BODY, [])
    assert all("facts" not in entry for entry in store.values())
    assert next(info for name, info in events if name == "SECTION_WINDOW_VALIDATED")["facts"] == 0


def test_the_discovery_schema_has_five_lists_each_holding_only_its_kinds_fields():
    from memory_os.text_fragments import FRAGMENT_SCHEMA

    facts = FRAGMENT_SCHEMA["properties"]["facts"]
    assert "facts" in FRAGMENT_SCHEMA["required"] and facts["additionalProperties"] is False
    assert list(facts["properties"]) == ["identity", "requirement", "quantity", "event", "target"]
    assert facts["required"] == list(facts["properties"])
    shapes = {kind: list(spec["items"]["properties"]) for kind, spec in facts["properties"].items()}
    assert shapes == {
        "identity": ["field", "value", "role", "quote"],
        "requirement": ["statement", "quote", "force", "date"],
        "quantity": ["statement", "quote", "amount"],
        "event": ["statement", "quote", "date"],
        "target": ["statement", "quote", "target", "value"],
    }
    assert all(spec["items"]["required"] == shapes[kind] and spec["items"]["additionalProperties"] is False
               for kind, spec in facts["properties"].items())
    assert facts["properties"]["identity"]["maxItems"] == 6
    assert all(facts["properties"][kind]["maxItems"] == 16 for kind in shapes if kind != "identity")
    assert facts["properties"]["identity"]["items"]["properties"]["field"]["enum"] == [
        "title", "author", "date", "period", "party"]
    assert facts["properties"]["identity"]["items"]["properties"]["quote"]["maxLength"] == 320
    assert all(facts["properties"][kind]["items"]["properties"]["quote"]["maxLength"] == 160
               for kind in shapes if kind != "identity")
    event = facts["properties"]["event"]["items"]["properties"]
    assert event["statement"]["maxLength"] == 80 and event["quote"]["maxLength"] == 160
    assert event["date"]["maxLength"] == 120 and "quotes" not in event


INSTRUCTION_SENTENCES = (
    "on coverage first", "in the order requirement, quantity, event, target", "at most 6 records",  # order, identity limit
    "Whose statement", "says what its quote says", "the referent of a word in the quote",
    "the rest of the quoted sentence", "the headings above the quote", "nothing worked out",  # what a statement may say
    "A signer or minute-keeper is a party", "never a header label", "never the date heading of an entry",
    "A requirement is not an outcome", "an imperative step of a procedure", "an exercise", "cookie or privacy notice",
    "a present-tense description", "a delay inside a procedure",
    "Contract defined terms", "copied exactly", "Nothing is computed", "never an event",
    # the third correction
    "what a participant states as the document's business is the document's own voice",
    "a clause read out, a rule stated, a decision recorded", "Name the speaker only for one participant's own view",
    "a request, promise or intention someone voices in conversation",
    "A rule stated or read out in a meeting or call is a requirement like any other",
    'a "Required" or "Optional" marker', "is not a force",
    "(1) the side the source assigns to the party", "(2) the organisation it acts for or its function",
    "only when the source states neither for that party, (3) its address",
    "A party's name is never an address", "no organisation is worked out from an e-mail domain",
    "for an identity record at most 320",
)


def _routes_discovery_requests():
    """The discovery instruction each of the three routes sends: native text, speech and PDF."""
    from memory_os.facts import bound_note
    from memory_os.section_models import DISCOVERY_PROMPT as pdf_prompt
    from memory_os.speech import guide as speech_guide
    from memory_os.text_fragments import DISCOVERY_PROMPT as text_prompt

    return {"text": text_prompt + bound_note(8_878), "pdf": pdf_prompt + bound_note(8_569),
            "speech": text_prompt + bound_note(2_477)}, speech_guide


@pytest.mark.parametrize("route", ["text", "pdf", "speech"])
def test_every_discovery_request_states_the_coverage_order_the_bounds_and_the_definitions(route):
    prompts, _ = _routes_discovery_requests()
    prompt = literal.collapse(prompts[route])
    assert [sentence for sentence in INSTRUCTION_SENTENCES if sentence not in prompt] == []
    bound = {"text": 14, "pdf": 14, "speech": 8}[route]
    assert f"at most {bound} facts in the four content lists together" in prompt
    assert "at most 6 identity records" in prompt


def test_the_speech_route_sends_the_text_discovery_instruction_with_its_own_rules(monkeypatch):
    from speech_golden_cases import CASES
    from speech_guide_harness import run

    seen = []
    segments, plan, final, *rest = CASES["facts_all"]
    from speech_guide_harness import FakeModel
    original = FakeModel.ask

    def spy(self, system, user, schema, timeout):
        seen.append(system)
        return original(self, system, user, schema, timeout)

    monkeypatch.setattr(FakeModel, "ask", spy)
    run(monkeypatch, segments, plan, final, duration_ms=7_200_000, facts=rest[0])
    discovery = literal.collapse(next(system for system in seen if "Besides the fragments" in literal.collapse(system)))
    assert [sentence for sentence in INSTRUCTION_SENTENCES if sentence not in discovery] == []
    assert "at most 6 identity records" in discovery and "in the four content lists together" in discovery


# --- synthesis: choosing facts by id ----------------------------------------------------------------------

def evidence(number, quote, at):
    return {"fragment_id": f"fragment-{number}", "source": "native", "quote": quote,
            "start_byte": number * 1000 + at, "end_byte": number * 1000 + at + len(quote.encode())}


def stored(number, ordinal, kind, statement, **values):
    quote = f"Source line {number} {ordinal}."
    item = evidence(number, quote, ordinal * 100)
    result = {"id": f"fragment-{number}.k{ordinal}", "kind": kind, "statement": statement, "evidence": [item]}
    for name, text in values.items():
        result[name] = {"value": text, "evidence": [item]}
    return result


def entry(number, *facts):
    quote = f"Consider case {number}."
    link = {"fragment_id": f"fragment-{number}", "start_byte": number * 1000 + 900,
            "end_byte": number * 1000 + 900 + len(quote.encode()), "source": "native", "quote": quote}
    return {"title": f"Passage {number}", "summary": "A short explanation.", "claims": [], "passages": [link],
            "facts": list(facts)}


class Chooser:
    """A synthesis model that chooses the facts the script names, by alias, and keeps every request."""

    roles = SimpleNamespace(text="fictional-model")

    def __init__(self, choose):
        self.choose = choose
        self.calls = []
        self.fact_counts = Counter()

    def _ask(self, prompt, user, schema, **trace):
        rows = rows_of(user)
        self.calls.append((rows, trace, user))
        quotes = [ref for row in rows for ref in row["quotes"]]
        chapters = []
        for number, row in enumerate(rows, 1):
            refs = list(row["quotes"])
            chapters.append({"title": f"Chapter {number}", "summary": "A chapter.", "evidence": refs,
                             "fragment_ids": [row["fragment_id"]], "concepts": [],
                             "facts": self.choose(number, row)})
        response = {"chapters": chapters,
                    "synthesis": {"overview": [{"statement": "An overview.", "evidence": quotes}], "outcomes": []}}
        if trace["final_round"]:
            response.update(CATALOG)
        return response


def trace_sink(events):
    return lambda importance, name, **info: events.append((name, info))


def three_fragments():
    return {
        "fragment-1": entry(1, stored(1, 1, "requirement", "Must pay", force="must"),
                            stored(1, 2, "quantity", "A sum", amount="EUR 4,850")),
        "fragment-2": entry(2, stored(2, 1, "event", "A vote", date="18 March")),
        "fragment-3": entry(3, stored(3, 1, "target", "A place", target="section 4", value="30 s")),
    }


def test_each_chapter_chooses_offered_facts_and_the_stable_ids_come_back():
    model = Chooser(lambda n, row: [item["id"] for item in row.get("facts", ())])
    events = []
    result = synthesize_text(three_fragments(), model, trace_sink(events))
    assert [chapter["facts"] for chapter in result["chapters"]] == [
        ["fragment-1.k1", "fragment-1.k2"], ["fragment-2.k1"], ["fragment-3.k1"]]
    validated = next(info for name, info in events if name == "TEXT_SYNTHESIS_VALIDATED")
    assert validated["facts"] == 4 and validated["omitted_facts"] == 0 and validated["facts_offered"] == 4
    assert model.fact_counts["chosen"] == 4


def test_the_per_kind_synthesis_counters_sum_to_the_facts_offered_and_chosen():
    model = Chooser(lambda n, row: [item["id"] for item in row.get("facts", ()) if item["kind"] != "target"])
    events = []
    synthesize_text(three_fragments(), model, trace_sink(events))
    validated = next(info for name, info in events if name == "TEXT_SYNTHESIS_VALIDATED")
    kinds = ("requirement", "quantity", "event", "target")
    assert [validated[f"offered_{kind}"] for kind in kinds] == [1, 1, 1, 1]
    assert [validated[f"chosen_{kind}"] for kind in kinds] == [1, 1, 1, 0]
    assert sum(validated[f"offered_{kind}"] for kind in kinds) == validated["facts_offered"] == 4
    assert sum(validated[f"chosen_{kind}"] for kind in kinds) == validated["facts"] == 3


def test_every_intermediate_final_and_editorial_request_says_not_to_choose_a_superseded_value(monkeypatch):
    from memory_os import text_synthesis

    monkeypatch.setattr(text_synthesis, "_groups", lambda records: [records[:2], records[2:]])
    fragments = {f"fragment-{n}": entry(n, stored(n, 1, "event", f"Event {n}", date=f"{n} March")) for n in range(1, 5)}
    prompts = []

    class Levels(Chooser):
        def _ask(self, prompt, user, schema, **trace):
            rows = rows_of(user)
            prompts.append((trace.get("editorial", 0), trace["final_round"], literal.collapse(prompt)))
            if trace.get("editorial"):
                candidates = [candidate for row in rows for candidate in row["chapters"]]
                chapters = [{"title": f"Edited {n}", "summary": "A chapter.", "candidates": [candidate["id"]],
                             "concepts": [], "grounded_concepts": [], "facts": []}
                            for n, candidate in enumerate(candidates, 1)]
                overview = [{"statement": "An overview.", "candidates": [rows[0]["overview"][0]["id"]]}]
                return {**CATALOG, "chapters": chapters, "synthesis": {"overview": overview, "outcomes": []}}
            return super()._ask(prompt, user, schema, **trace)

    synthesize_text(fragments, Levels(lambda n, row: []), lambda *a, **k: None)
    assert {(editorial, final) for editorial, final, _ in prompts} == {(0, 0), (1, 1)}
    for _, _, prompt in prompts:
        assert "Do not choose a fact whose value another offered fact revises" in prompt
        assert "not by the order of offering" in prompt
        for sentence in ("In chapter titles and summaries and in overview statements",
                         "state no ranking, comparison, trend, range or total the source does not state",
                         "state an assumption, condition, offer or proposal as such, never as a duty or a decision",
                         "name the person or source a claim belongs to"):
            assert sentence in prompt


def test_a_final_only_request_carries_the_superseded_value_rule_too(tmp_path, monkeypatch):
    _, _, sent = describe_text(tmp_path, monkeypatch)
    final = next(system for kind, system, _ in sent if kind == "final")
    assert "Do not choose a fact whose value another offered fact revises" in literal.collapse(final)
    assert "state no ranking, comparison, trend, range or total the source does not state" in literal.collapse(final)


def test_an_unknown_id_an_uncited_fragments_fact_and_a_second_showing_are_dropped_and_counted():
    def choose(number, row):
        if number == 1:
            return ["x1", "x9", "x1", "x3"]  # an unknown alias, a repeat, a fact of another fragment
        return ["x3"] if number == 2 else []

    model = Chooser(choose)
    events = []
    result = synthesize_text(three_fragments(), model, trace_sink(events))
    first, second = result["chapters"][0], result["chapters"][1]
    assert first["facts"] == ["fragment-1.k1"] and "facts" not in second or second["facts"] != ["fragment-1.k1"]
    validated = next(info for name, info in events if name == "TEXT_SYNTHESIS_VALIDATED")
    assert validated["omitted_facts"] >= 3


def test_a_fact_chosen_by_two_chapters_is_shown_only_by_the_first_in_contents_order():
    # Both chapters cite fragment 1, so both may choose x1; only the first in Contents order keeps it.
    fragments = {"fragment-1": entry(1, stored(1, 1, "event", "A vote", date="18 March"))}

    class Two(Chooser):
        def _ask(self, prompt, user, schema, **trace):
            response = super()._ask(prompt, user, schema, **trace)
            second = {**response["chapters"][0], "title": "Chapter 2"}
            response["chapters"].append(second)
            return response

    model = Two(lambda n, row: ["x1"])
    events = []
    result = synthesize_text(fragments, model, trace_sink(events))
    assert [chapter.get("facts") for chapter in result["chapters"]] == [["fragment-1.k1"], None]
    assert next(info for name, info in events if name == "TEXT_SYNTHESIS_VALIDATED")["omitted_facts"] == 1


def test_a_chapter_answer_over_eight_facts_is_an_invalid_shape():
    many = entry(1, *(stored(1, n, "event", f"Event {n}", date=f"{n} March") for n in range(1, 11)))
    model = Chooser(lambda n, row: [item["id"] for item in row["facts"]])
    with pytest.raises(ModelError) as raised:
        synthesize_text({"fragment-1": many}, model, lambda *a, **k: None)
    assert str(raised.value) == "section_map_invalid"
    assert len(model.calls[0][0][0]["facts"]) == 10 and header_facts.CHAPTER_FACTS == 8


def test_a_missing_facts_key_of_a_chapter_chooses_none():
    model = Chooser(lambda n, row: [])
    original = model._ask

    def without(prompt, user, schema, **trace):
        answer = original(prompt, user, schema, **trace)
        for chapter in answer["chapters"]:
            del chapter["facts"]
        return answer

    model._ask = without
    result = synthesize_text(three_fragments(), model, lambda *a, **k: None)
    assert all("facts" not in chapter for chapter in result["chapters"])


def many_facts(fragments=3, per=4, size=90):
    return {f"fragment-{n}": entry(n, *(stored(n, k, "event", f"Event {n} {k} " + "w" * size, date=f"{k} March")
                                        for k in range(1, per + 1))) for n in range(1, fragments + 1)}


def test_when_the_fact_budget_is_short_facts_are_offered_round_robin_and_the_path_is_the_records_alone(monkeypatch):
    from memory_os import text_synthesis

    many = many_facts()
    plain = {key: {name: value for name, value in item.items() if name != "facts"} for key, item in many.items()}
    probe = Chooser(lambda n, row: [])
    synthesize_text(plain, probe, lambda *a, **k: None)
    base = len(probe.calls[0][2])
    monkeypatch.setattr(text_synthesis, "FACT_BUDGET", 700)
    model = Chooser(lambda n, row: [])
    synthesize_text(many, model, lambda *a, **k: None)
    (rows, _, user), = model.calls
    assert len(model.calls) == len(probe.calls) == 1  # the path is that of the records alone
    offered = [item["id"] for row in rows for item in row.get("facts", ())]
    assert 0 < len(offered) < 12 and 0 < len(user) - base <= 700
    # Round-robin: the first fact of each fragment comes before the second of any.
    counts = [len(row.get("facts", ())) for row in rows]
    assert max(counts) - min(counts) <= 1


def test_facts_are_offered_up_to_twelve_thousand_characters_when_the_records_nearly_fill_sixty_thousand():
    fragments = many_facts(fragments=11, per=8, size=170)
    for item in fragments.values():
        item["summary"] = "S" * 5_000
    plain = {key: {name: value for name, value in item.items() if name != "facts"} for key, item in fragments.items()}
    probe = Chooser(lambda n, row: [])
    synthesize_text(plain, probe, lambda *a, **k: None)
    records = len(probe.calls[0][2])
    assert 55_000 < records < 60_000 and len(probe.calls) == 1
    model = Chooser(lambda n, row: [])
    synthesize_text(fragments, model, lambda *a, **k: None)
    assert len(model.calls) == 1  # one final request, as with the records alone
    (rows, _, user), = model.calls
    offered = sum(len(row.get("facts", ())) for row in rows)
    added = len(user) - records
    assert 11_000 < added <= 12_000 and offered > 40 and len(user) > 60_000


# --- identity ---------------------------------------------------------------------------------------------

def credit(role, value, number=1, at=0):
    return {"value": value, "fragment_id": f"fragment-{number}",
            "evidence": evidence(number, value, at)}


def ident(kind_field, value, number=1, at=500, **extra):
    quote = f"{value} is said."
    item = evidence(number, quote, at)
    row = {"id": f"fragment-{number}.k{at}", "kind": "identity", "evidence": [item],
           kind_field: {"value": value, "evidence": [item]}}
    row.update({name: {"value": text, "evidence": [item]} for name, text in extra.items()})
    return row


def test_every_native_credit_shows_uncapped_and_a_fact_fills_only_a_missing_role():
    authors = [credit("author", f"Author {n}", at=n * 10) for n in range(1, 10)]
    credits = {"title": credit("title", "A Title", at=0), "authors": authors}
    counts = Counter()
    rows = header_facts.identity_rows(credits, [ident("date", "1 May 2027"), ident("period", "Q2 2027")], counts)
    assert [list(row["values"]) for row in rows] == [["title"]] + [["author"]] * 9 + [["date"], ["period"]]
    assert [row["source"] for row in rows].count("credit") == 10 and counts["identity_dropped"] == 0


def test_a_fact_that_disagrees_with_a_credit_is_dropped_and_one_that_repeats_it_adds_no_row():
    credits = {"title": credit("title", "A Title")}
    counts = Counter()
    rows = header_facts.identity_rows(credits, [ident("title", "Another Title"), ident("title", "a  title", at=900)],
                                      counts)
    assert [row["values"] for row in rows] == [{"title": "A Title"}] and counts["identity_conflict"] == 1


def test_a_role_the_credits_found_two_values_for_is_not_filled_by_facts():
    counts = Counter()
    rows = header_facts.identity_rows({}, [ident("title", "A Title")], counts, withheld=("title",))
    assert rows == [] and counts["identity_dropped"] == 1


SUPPLIER = ("Kestrel Shelving Ltd, registered in the Republic of Fenland under number 4410298, whose registered "
            "office is at 12 Quay Road, Port Harbour PH1 2AB (the \"Supplier\")")


def test_an_identity_quote_of_161_to_320_characters_is_accepted_and_its_party_and_role_hold():
    assert 161 < len(SUPPLIER) <= 320
    body = f"THIS AGREEMENT is made between {SUPPLIER} and the Client.\n"
    for length in (161, len(SUPPLIER), 320):
        assert _shape(_object(identity=[{"field": "party", "value": "Kestrel Shelving Ltd", "role": "Supplier",
                                         "quote": "q" * length}]), len(body)) is None
    store, _, events, _ = discover(body, [fact("identity", "", [SUPPLIER], party="Kestrel Shelving Ltd", role="Supplier")])
    (kept,) = [f for e in store.values() for f in e["facts"]]
    assert kept["party"]["value"] == "Kestrel Shelving Ltd" and kept["role"]["value"] == "Supplier"
    assert omitted(events) == {}
    # A content record's quote of 161 characters is still a shape fault; 321 for an identity record is one too.
    assert _shape(_object(event=[_event(quote="q" * 161)]), len(body)) == ("quote", "length")
    assert _shape(_object(identity=[{"field": "party", "value": "A", "role": "", "quote": "q" * 321}]),
                  len(body)) == ("quote", "length")


def test_the_first_identity_fact_of_a_role_fills_a_missing_title_or_date_and_the_others_are_dropped():
    counts = Counter()
    agree = header_facts.identity_rows({}, [ident("title", "A Title"), ident("title", "a title", at=900)], counts)
    assert len(agree) == 1 and counts["identity_dropped"] == 1
    counts = Counter()
    rows = header_facts.identity_rows({}, [ident("date", "2 May", at=900), ident("date", "1 May")], counts)
    assert [row["values"] for row in rows] == [{"date": "1 May"}] and counts["identity_dropped"] == 1
    # The first by source order wins; with the date credit withheld for two values neither fact is shown.
    counts = Counter()
    assert header_facts.identity_rows({}, [ident("date", "1 May"), ident("date", "2 May", at=900)], counts,
                                      withheld=("date",)) == []
    assert counts["identity_dropped"] == 2


def test_two_identity_dates_in_one_quote_are_decided_by_the_tie_break_whatever_the_answer_order():
    quote = "Made on 1 May and signed on 2 May 2027."
    item = evidence(1, quote, 500)

    def row(value, ordinal):
        return {"id": f"fragment-1.k{ordinal}", "kind": "identity", "evidence": [item],
                "date": {"value": value, "evidence": [item]}}

    shown = []
    for order in (("1 May", "2 May 2027"), ("2 May 2027", "1 May")):
        counts = Counter()
        rows = header_facts.identity_rows({}, [row(value, n) for n, value in enumerate(order, 1)], counts)
        shown.append([r["values"]["date"] for r in rows])
        assert counts["identity_dropped"] == 1
    assert shown[0] == shown[1] and len(shown[0]) == 1


def test_the_caps_bind_fact_sourced_rows_only_and_the_first_in_source_order_wins():
    counts = Counter()
    parties = [ident("party", f"Party {n}", at=n * 10, role="Side") for n in range(1, 16)]
    authors = [ident("author", f"Writer {n}", at=1000 + n * 10) for n in range(1, 11)]
    periods = [ident("period", "Q1"), ident("period", "q1", at=900), ident("period", "Q2", at=950)]
    rows = header_facts.identity_rows({}, [*parties, *authors, *periods], counts)
    by = Counter(next(iter(row["values"])) for row in rows)
    assert by == {"party": 12, "author": 8, "period": 1}
    assert counts["identity_dropped"] == 3 + 2 + 1
    assert [row["values"]["party"] for row in rows if "party" in row["values"]][0] == "Party 1"


def test_a_party_takes_its_role_from_the_same_fact_and_a_party_repeated_adds_no_row():
    counts = Counter()
    rows = header_facts.identity_rows({}, [ident("party", "Brightwater Ltd", role="Client"),
                                            ident("party", "brightwater ltd", at=900, role="Other")], counts)
    assert [row["values"] for row in rows] == [{"party": "Brightwater Ltd", "role": "Client"}]


def test_a_pdf_credit_read_by_the_page_model_gets_no_row():
    page_credit = {"value": "A Title", "evidence": {**evidence(1, "A Title", 0), "source": "page_model"}}
    assert header_facts.credit_rows({"title": page_credit}) == []


def test_nine_authors_in_a_byline_and_an_unreviewed_opening_still_publish_nine_credit_rows(tmp_path, monkeypatch):
    names = [f"Author {chr(64 + n)}" for n in range(1, 10)]
    byline = ", ".join(names)
    source = f"# A Long Byline\nBy {byline}\n15 January 2027\n\nThe fee is EUR 14,200 for the work.\n"
    quote = "The fee is EUR 14,200 for the work"
    fee = fact("quantity", "The fee", [quote], amount="EUR 14,200")
    opening = fact("identity", "", ["15 January 2027"], period="15 January 2027")
    base = text_script(facts=[fee, opening])
    state = {"reviews": 0}

    def script(kind, user):
        if kind == "discovery":
            first = {"start": 1, "title": "Part", "summary": "A part.",
                     "credits": [{"role": "author", "value": name, "quote": f"By {byline}"} for name in names],
                     "claims": [], "concepts": [], "mentions": [], "time_cues": [], "signals": [],
                     "passages": [{"quote": quote}]}
            return {"fragments": [first], "facts": facts_object([fee, opening])}
        if kind == "review":
            # The whole batch is refused twice, then the opening passage (r1) alone twice: it stays unreviewed.
            state["reviews"] += 1
            return {"chapters": "x"} if state["reviews"] <= 4 else {
                "chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        return base(kind, user)

    result, events, _ = describe_text(tmp_path, monkeypatch, source, script)
    assert (result.outcome, result.reason) == ("done", "described")
    assert any(name == "TEXT_SOURCE_REVIEW_WITHHELD" for name, _ in events)
    note = read_text_note(result.note["markdown"])
    authors = [row for row in note["guide"] if row["kind"] == "identity" and "author" in row["fields"]]
    assert len(authors) == 9 and len(note["credits"]) == 9
    # The fact-sourced period lies wholly in the unreviewed opening: withheld. The credits are not.
    assert not any("period" in row["fields"] for row in note["guide"])
    published = next(info for name, info in events if name == "HEADER_FACTS_PUBLISHED")
    assert published["identity_rows"] == 9 and published["facts_dropped"] == 1 and published["facts"] == 1


# --- review and withholding of facts ---------------------------------------------------------------------

TWO = ("Para one says the fee is EUR 4,850, due by 2 May 2027, and Wen shall inspect.\n\n"
       "Para two says The Client shall pay later and Wen shall report.\n")


def two_part(tmp_path, monkeypatch, facts, review, source=TWO, split=False):
    def script(kind, user):
        rows = rows_of(user)
        if kind == "discovery":
            def part(start, quote):
                return {"start": start, "title": f"Part {start}", "summary": "A part.", "credits": [], "claims": [],
                        "concepts": [], "mentions": [], "time_cues": [], "signals": [],
                        "passages": [{"quote": quote}]}
            second = next(row["candidate"] for row in rows if row["text"].startswith("Para two"))
            parts = [part(1, "Para one says"), part(second, "Para two says")] if split else [part(1, "Para one says")]
            if not split:
                parts[0]["passages"].append({"quote": "Para two says"})
            return {"fragments": parts, "facts": facts_object(facts)}
        if kind == "final":
            chapters = []
            for number, row in enumerate(rows, 1):
                chapters.append({"title": f"Chapter {number}", "summary": "A chapter.", "evidence": list(row["quotes"]),
                                 "fragment_ids": [row["fragment_id"]], "concepts": [],
                                 "facts": [item["id"] for item in row.get("facts", ())]})
            return {**CATALOG, "chapters": chapters,
                    "synthesis": {"overview": [{"statement": "An overview.",
                                                "evidence": [ref for row in rows for ref in row["quotes"]]}],
                                  "outcomes": []}}
        return review(rows)

    return describe_text(tmp_path, monkeypatch, source, script)


def empty_review(rows):
    return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}


def fact_rows(markdown):
    note = read_text_note(markdown)
    return [(row["kind"], row["fields"]) for row in note["guide"] if row["id"][0] == "k"]


FEE = fact("quantity", "The fee", ["the fee is EUR 4,850"], amount="EUR 4,850")
SHALL = fact("requirement", "The Client pays", ["The Client shall pay later"], force="shall")


def chapter_edit(edit, identifier, row_id):
    row = None if edit == "remove" else {"title": "Revised", "summary": "A revised chapter.",
                                        "evidence": [{"row": row_id, "quote": "@row"}], "concepts": []}
    return {"chapters": [{"id": identifier, "edit": edit, "row": row}], "overview": [], "outcomes": [],
            "concepts": [], "catalog": None}


@pytest.mark.parametrize(("edit", "row_id", "kept"), [
    ("replace", "r2", ["The Client pays"]),  # the revised chapter cites only fragment 2: fragment 1's fact goes
    ("extend", "r2", ["The fee", "The Client pays"]),  # extend keeps both the old and the new citations
    ("remove", "r2", ["The Client pays"]),  # a removed chapter takes its facts with it
    ("replace", "r1", ["The fee", "The Client pays"]),  # still cites fragment 1: kept
])
def test_review_keeps_facts_through_replace_and_extend_and_drops_them_with_remove(tmp_path, monkeypatch, edit, row_id,
                                                                                     kept):
    result, events, _ = two_part(tmp_path, monkeypatch, [FEE, SHALL],
                                 lambda rows: chapter_edit(edit, "c1", row_id) if rows[-1].get("chapters") else None,
                                 split=True)
    assert (result.outcome, result.reason) == ("done", "described")
    statements = []
    note = read_text_note(result.note["markdown"])
    statements = [row["fields"]["statement"] for row in note["guide"] if row["id"][0] == "k"]
    assert statements == kept


def test_an_added_chapter_has_no_facts(tmp_path, monkeypatch):
    added = {"chapters": [{"id": "new", "edit": "add", "row": {
        "title": "Added", "summary": "An added chapter.", "evidence": [{"row": "r2", "quote": "@row"}], "concepts": []}}],
        "overview": [], "outcomes": [], "concepts": [], "catalog": None}
    sent = {"done": False}

    def review(rows):
        if sent["done"]:
            return empty_review(rows)
        sent["done"] = True
        return added

    result, events, _ = two_part(tmp_path, monkeypatch, [FEE, SHALL], review, split=True)
    note = read_text_note(result.note["markdown"])
    topics = [row for row in note["guide"] if row["id"][0] == "t"]
    nested = [row["fields"]["statement"] for row in note["guide"] if row["id"][0] == "k"]
    assert [row["fields"]["title"] for row in topics] == ["Chapter 1", "Added", "Chapter 2"] and len(nested) == 2


def test_an_unreviewed_passage_withholds_a_fact_whose_quote_lies_wholly_in_it(tmp_path, monkeypatch):
    state = {"n": 0}
    only = fact("quantity", "The fee", ["the fee is EUR 4,850"], amount="EUR 4,850")  # wholly in r1
    dated = fact("requirement", "Wen inspects", ["Wen shall inspect"], force="shall")  # in r1 too
    kept = fact("requirement", "The Client pays", ["The Client shall pay later"], force="shall")  # in r2

    def review(rows):
        state["n"] += 1
        return {"chapters": "x"} if state["n"] <= 4 else empty_review(rows)

    result, events, _ = two_part(tmp_path, monkeypatch, [only, dated, kept], review)
    assert (result.outcome, result.reason) == ("done", "described")
    rows = fact_rows(result.note["markdown"])
    assert [(kind, sorted(fields)) for kind, fields in rows] == [("requirement", ["force", "statement"])]
    assert rows[0][1]["statement"] == "The Client pays"
    published = next(info for name, info in events if name == "HEADER_FACTS_PUBLISHED")
    assert published["facts_dropped"] == 2 and published["facts"] == 1


# --- the total cap, order and duplicates ------------------------------------------------------------------

def row_of(kind, at, statement="s", **values):
    item = {"quote": "q", "start_byte": at, "end_byte": at + 1}
    return {"kind": kind, "statement": statement, "values": values, "evidence": {"statement": [item]},
            "source": "fact", "id": None}


def test_over_the_total_cap_facts_are_kept_round_robin_over_contents_rows():
    counts = Counter()
    topics = [[row_of("event", 10 * n + k, f"{n}{k}", date=f"{n}{k}") for k in range(4)] for n in range(3)]
    kept = header_facts.choose(topics, 7, counts)
    assert [[row["statement"] for row in rows] for rows in kept] == [["00", "01", "02"], ["10", "11"], ["20", "21"]]
    assert counts["facts_trimmed"] == 5
    assert header_facts.cap_for(0) == 4 and header_facts.cap_for(1000) == 6 and header_facts.cap_for(10**6) == 48


def test_identical_rows_are_dropped_once_and_the_row_order_is_the_source_order():
    counts = Counter()
    kept = header_facts.choose([[row_of("event", 30, "b", date="x"), row_of("event", 10, "a", date="x"),
                                 row_of("event", 10, "a", date="x")]], 48, counts)
    assert [row["statement"] for row in kept[0]] == ["a", "b"] and counts["facts_duplicate"] == 1


# --- readers refuse what the rules forbid -----------------------------------------------------------------

GOLD = (FIXTURES / "text_v6" / "facts.md").read_text(encoding="utf-8")
EARLIER = (FIXTURES / "text_v4" / "facts.md").read_text(encoding="utf-8")
P = "mdfy-v3-0-"


def altered(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


def swap_lines(text, first, second):
    """Swap two whole lines that begin with the given strings."""
    lines = text.split("\n")
    a = next(n for n, line in enumerate(lines) if line.startswith(first))
    b = next(n for n, line in enumerate(lines) if line.startswith(second))
    lines[a], lines[b] = lines[b], lines[a]
    return "\n".join(lines)


def swap_items(text, first, second):
    """Swap the content of two header fact items, keeping their ids in place."""
    pattern = r"(?m)^    \{id: %s, (.*)\},?$"
    a, b = re.search(pattern % first, text), re.search(pattern % second, text)
    text = text.replace(a[0], "\0" + ("," if a[0].endswith(",") else "")).replace(b[0], "\1" + ("," if b[0].endswith(",") else ""))
    return text.replace("\0", f"    {{id: {first}, {b[1]}}}", 1).replace("\1", f"    {{id: {second}, {a[1]}}}", 1)


MUTATIONS = {
    "an anchor to a missing fragment": lambda t: altered(
        t, "date: 18 March, anchors: [mdfy-v3-0-f2]", "date: 18 March, anchors: [mdfy-v3-0-f9]"),
    "anchors that differ from the spans": lambda t: altered(
        t, "date: 18 March, anchors: [mdfy-v3-0-f2]", "date: 18 March, anchors: [mdfy-v3-0-f1]"),
    "anchors out of numeric order": lambda t: altered(
        t, "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f2]", "anchors: [mdfy-v3-0-f2, mdfy-v3-0-f1]"),
    "a repeated anchor": lambda t: altered(
        t, "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f2]", "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f1, mdfy-v3-0-f2]"),
    "an anchor of another note": lambda t: altered(
        t, "date: 18 March, anchors: [mdfy-v3-0-f2]", "date: 18 March, anchors: [mdfy-v3-7-f2]"),
    "an item without anchors": lambda t: altered(
        t, "date: 18 March, anchors: [mdfy-v3-0-f2]", "date: 18 March, anchors: []"),
    "a generated Brief section": lambda t: altered(
        t, "## Contents\n\n", f"## Brief\n\n- X [§1](#{P}f1) <!--{P}b1-->\n\n## Contents\n\n"),
    "a generated Outcomes section": lambda t: altered(
        t, f"<!--{P}guide-end-->", f"## Outcomes\n\n- **goal** X [§1](#{P}f1) <!--{P}o1-->\n\n<!--{P}guide-end-->"),
    "a Contents row with a description": lambda t: altered(
        t, f"- Part 1 [§1]", f"- Part 1 · A fictional chapter&#46; [§1]"),
    "a fact row in the Contents": lambda t: altered(
        t, f"- Part 2 [§2](#{P}f2) <!--{P}t2-->\n", f"- Part 2 [§2](#{P}f2) <!--{P}t2-->\n  - **event** X [§2](#{P}f2) <!--{P}k15-->\n"),
    "compact version 5": lambda t: altered(t, "section_map_version: 6", "section_map_version: 5"),
    "version 3 with header items": lambda t: altered(t, "section_map_version: 6", "section_map_version: 3"),
    "a duplicate item id": lambda t: altered(t, "{id: k2, kind: identity", "{id: k1, kind: identity"),
    "an item id out of sequence": lambda t: altered(t, "{id: k2, kind: identity", "{id: k22, kind: identity"),
    "a guide record out of header order": lambda t: swap_lines(t, '["guide","k1",', '["guide","k2",'),
    "a record of another item": lambda t: swap_lines(t, '["guide","t1",', '["guide","t2",'),
    "an unknown kind": lambda t: altered(t, "kind: target, topic: t2, statement: The schedule", "kind: fiction, topic: t2, statement: The schedule"),
    "a required field missing": lambda t: altered(t, ", force: shall, date: by 1 March 2027", ", date: by 1 March 2027"),
    "an outcome qualifier on a fact row": lambda t: altered(t, "force: shall,", "actor: shall,"),
    "an extra field": lambda t: altered(t, "amount: 'EUR 14,200.50',", "amount: 'EUR 14,200.50', date: EUR 14,"),
    "a value that cuts a digit group": lambda t: altered(t, "amount: 'EUR 14,200.50'", "amount: '200.50'"),
    "a value the source does not hold": lambda t: altered(t, "force: shall,", "force: must,"),
    "wrong order": lambda t: swap_items(t, "k12", "k13"),
    "an identity item with a topic": lambda t: altered(t, "{id: k1, kind: identity,", "{id: k1, kind: identity, topic: t1,"),
    "a content fact of an unknown topic": lambda t: altered(t, "kind: event, topic: t2", "kind: event, topic: t9"),
    "a content fact without a topic": lambda t: altered(t, "kind: event, topic: t2, ", "kind: event, "),
    "a credit without its identity item": lambda t: altered(t, '"Wen Okafor"', '"Wen Okafur"'),
    "dates that differ from the items": lambda t: altered(t, "    {id: d5, date: 18 March, items: [k15], anchors: [mdfy-v3-0-f2]}\n", ""),
    "a date of an item that does not carry it": lambda t: altered(t, "items: [k3]", "items: [k4]"),
    "an unknown header item key": lambda t: altered(t, "{id: b1, statement", "{id: b1, kind: goal, statement"),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_the_text_reader_refuses(name):
    with pytest.raises(ValueError):
        read_text_note(MUTATIONS[name](GOLD))


def test_the_text_reader_reads_the_golden_and_the_numeric_order_is_the_rule():
    assert read_text_note(GOLD)["header"]["section_map_version"] == 6
    from memory_os.header_items import anchor_key

    # `f2` comes before `f10`, never by string order.
    assert sorted([f"{P}f10", f"{P}f2", f"{P}f1"], key=anchor_key) == [f"{P}f1", f"{P}f2", f"{P}f10"]


def test_the_text_reader_still_reads_the_note_of_the_earlier_version_and_refuses_what_the_earlier_form_forbids():
    # The version-4 golden keeps its Brief, Contents with fact rows and Outcomes; it reads as it did.
    assert read_text_note(EARLIER)["header"]["section_map_version"] == 4
    assert "## Contents" in EARLIER and "  - **requirement**" in EARLIER
    with pytest.raises(ValueError):
        read_text_note(altered(EARLIER, "section_map_version: 4", "section_map_version: 5"))
    # A version-6 header over a version-4 body (and the reverse) is not a note.
    with pytest.raises(ValueError):
        read_text_note(altered(EARLIER, "section_map_version: 4", "section_map_version: 6"))


def test_the_text_reader_reads_a_note_the_writer_made_without_facts_or_outcomes(tmp_path, monkeypatch):
    # No credits and no fact rows: the header holds summary points and topics only, and no `facts` or `dates` key.
    result, _, _ = two_part(tmp_path, monkeypatch, [], empty_review)
    markdown = result.note["markdown"]
    note = read_text_note(markdown)
    assert note["header"]["section_map_version"] == 6 and "facts" not in note["header"] and "dates" not in note["header"]
    assert note["dates"] == []


SPEECH_GOLD = (SPEECH / "facts_all.md").read_text(encoding="utf-8")
SPEECH_TYPED = (SPEECH / "brief_typed.md").read_text(encoding="utf-8")
S = "mdfy-speech-"
SPEECH_MUTATIONS = {
    "an anchor to a missing segment": lambda t: altered(t, "- id: k6\n  kind: target\n  topic: t1\n  statement: The notes are under clause 4\n  target: clause 4\n  anchors:\n  - speech-s5..speech-s5", "- id: k6\n  kind: target\n  topic: t1\n  statement: The notes are under clause 4\n  target: clause 4\n  anchors:\n  - speech-s9..speech-s9"),
    "anchors that differ from the spans": lambda t: altered(t, "  date: 3 March\n  anchors:\n  - speech-s1..speech-s1", "  date: 3 March\n  anchors:\n  - speech-s4..speech-s4"),
    "a passage of one segment written as one anchor": lambda t: altered(t, "  amount: EUR 14,200\n  anchors:\n  - speech-s4..speech-s4", "  amount: EUR 14,200\n  anchors:\n  - speech-s4"),
    "anchors out of numeric order": lambda t: altered(
        t, "  - speech-s4..speech-s4\n  - speech-s5..speech-s5\nfacts:", "  - speech-s5..speech-s5\n  - speech-s4..speech-s4\nfacts:"),
    "a passage that ends before it starts": lambda t: altered(t, "speech-s2..speech-s3", "speech-s3..speech-s2"),
    "a value the source does not hold": lambda t: altered(t, "date: 3 March", "date: 4 March"),
    "a generated Brief section": lambda t: altered(t, "## Contents\n\n", "## Brief\n\n- X [0:00:00–0:00:04](#speech-s1) <!--mdfy-speech-b1-->\n\n## Contents\n\n"),
    "a generated Outcomes section": lambda t: altered(
        t, "<!--mdfy-speech-guide-end-->", "## Outcomes\n\n- **goal** X [0:00:00–0:00:04](#speech-s1) <!--mdfy-speech-o1-->\n\n<!--mdfy-speech-guide-end-->"),
    "a Contents row with a description": lambda t: altered(t, "- Harbor topic [", "- Harbor topic · A fictional chapter&#46; ["),
    "an unknown kind": lambda t: altered(t, "kind: event", "kind: fiction"),
    "a required field missing": lambda t: altered(t, "  date: 3 March\n", ""),
    "an outcome qualifier on a fact row": lambda t: altered(t, "  force: must not\n", "  actor: must not\n"),
    "a value that cuts a digit group": lambda t: altered(t, "  amount: EUR 14,200\n", "  amount: '200'\n"),
    "a timecode that differs from the selection": lambda t: altered(
        t, "[0:00:00–0:00:04](#speech-s1) [0:03:00", "[0:00:00–0:00:05](#speech-s1) [0:03:00"),
    "an identity item after a content fact": lambda t: swap_lines(t, "- id: k1", "- id: k2"),
    "an unknown version": lambda t: altered(t, "speech_guide_version: 5", "speech_guide_version: 4"),
    "version 2 with items": lambda t: altered(t, "speech_guide_version: 5", "speech_guide_version: 2"),
    "a duplicate item id": lambda t: altered(t, "- id: k3\n", "- id: k2\n"),
    "a guide record out of header order": lambda t: swap_lines(t, '["guide","k1",', '["guide","k2",'),
    "a date of an item that does not carry it": lambda t: altered(t, "  items:\n  - k2\n", "  items:\n  - k3\n"),
    "dates missing": lambda t: altered(t, "dates:\n", "skipped:\n"),
}


@pytest.mark.parametrize("name", sorted(SPEECH_MUTATIONS))
def test_the_speech_reader_refuses(name):
    mutated = SPEECH_MUTATIONS[name](SPEECH_GOLD)
    with pytest.raises(SpeechWireError):
        read_speech_note(mutated, expected_digest="b" * 64)
    # The offline reader refuses it too (the generated sections are refused for their form, the rest for a reason).
    with pytest.raises(speech_note_reader.NoteRefused):
        speech_note_reader.read_speech_note(mutated.encode("utf-8"))


def test_a_typed_summary_point_without_an_outcome_of_its_kind_is_refused_by_every_reader():
    mutated = altered(altered(SPEECH_TYPED, "- id: b2\n", "- id: b2\n  kind: proposal\n"),
                      '["guide","b2",null,', '["guide","b2","proposal",')
    with pytest.raises(SpeechWireError):
        read_speech_note(mutated, expected_digest="b" * 64)
    with pytest.raises(speech_note_reader.NoteRefused, match="kind_unmatched"):
        speech_note_reader.read_speech_note(mutated.encode("utf-8"))


PDF_GOLD = (FIXTURES / "pdf_facts_v2" / "facts.md").read_text(encoding="utf-8")
PDF_EARLIER = (FIXTURES / "pdf_facts" / "facts.md").read_text(encoding="utf-8")
PDF_MUTATIONS = {
    "a note without fact_version": lambda t: altered(t, "fact_version: 2\n", ""),
    "an unknown fact version": lambda t: altered(t, "fact_version: 2\n", "fact_version: 3\n"),
    "a visible row that differs from the sections": lambda t: altered(t, "1. [The agreement]", "1. [The agreements]"),
    "a Contents row with a summary": lambda t: altered(t, "1. [The agreement](#mdfy-smap-0-1)", "1. [The agreement](#mdfy-smap-0-1) — A summary"),
    "an anchor to a missing section": lambda t: altered(t, "  anchors:\n  - mdfy-smap-0-1\n- id: k2", "  anchors:\n  - mdfy-smap-0-9\n- id: k2"),
    "anchors that differ from the evidence": lambda t: altered(t, "  anchors:\n  - mdfy-smap-0-1\n- id: k2", "  anchors:\n  - mdfy-smap-0-2\n- id: k2"),
    "an item without anchors": lambda t: altered(t, "  anchors:\n  - mdfy-smap-0-1\n- id: k2", "  anchors: []\n- id: k2"),
    "a credit record that differs from document_credits": lambda t: altered(t, "value: Wen Okafor", "value: Wen Okafur"),
    "a credit record without its credit": lambda t: altered(t, "- id: k2\n  kind: identity\n  source: credit\n", "- id: k2\n  kind: identity\n  source: fact\n"),
    "a fact record outside its section": lambda t: altered(t, "start_byte: 91", "start_byte: 9100"),
    "a quote that is not in the body": lambda t: altered(t, "quote: The fee is EUR 14,200.50.", "quote: The fee is EUR 14,200.51."),
    "a value cut at a digit group": lambda t: altered(t, "value: EUR 14,200.50", "value: '200.50'"),
    "an unknown kind": lambda t: altered(t, "kind: requirement", "kind: fiction"),
    "a duplicate record id": lambda t: altered(t, "- id: k3\n", "- id: k2\n"),
    "facts inside a section": lambda t: altered(t, "section_toc:\n  mdfy-smap-0-1:\n", "section_toc:\n  mdfy-smap-0-1:\n    facts: []\n"),
    "dates that differ from the records": lambda t: altered(t, "dates:\n", "dates:\n- id: d9\n  date: 1 May 2000\n  items:\n  - k3\n  anchors:\n  - mdfy-smap-0-1\n"),
    "a fact record before an identity record": lambda t: swap_lines(t, "- id: k1", "- id: k5"),
}


@pytest.mark.parametrize("name", sorted(PDF_MUTATIONS))
def test_the_pdf_reader_refuses(name):
    with pytest.raises(ValueError):
        pdf_note_reader.read_note(PDF_MUTATIONS[name](PDF_GOLD))


def test_the_pdf_reader_reads_the_earlier_golden_by_its_own_rules():
    read = pdf_note_reader.read_note(PDF_EARLIER)
    assert read["header"]["fact_version"] == 1 and "dates" not in read


def test_the_pdf_reader_reads_a_note_the_writer_made_without_facts(tmp_path, monkeypatch):
    result, _, _ = describe_pdf(tmp_path, monkeypatch, facts=[], credits=[])
    read = pdf_note_reader.read_note(result.note["markdown"])
    assert read["identity"] == [] and read["header"]["fact_version"] == 2 and "facts" not in read["header"]
    assert all("facts" not in section for section in read["header"]["section_toc"].values())


def test_a_pdf_note_of_an_earlier_version_has_no_fact_version_and_is_not_read_as_one():
    earlier = altered(PDF_EARLIER, "fact_version: 1\n", "")
    with pytest.raises(ValueError):
        pdf_note_reader.read_note(earlier)


# --- failures keep the base note --------------------------------------------------------------------------

def test_an_invalid_final_answer_fails_the_text_and_pdf_descriptions_without_fact_rows(tmp_path, monkeypatch):
    base = text_script()
    (tmp_path / "text").mkdir()
    (tmp_path / "pdf").mkdir()

    def broken(kind, user):
        return {"chapters": "x"} if kind == "final" else base(kind, user)

    result, events, _ = describe_text(tmp_path / "text", monkeypatch, TEXT, broken)
    assert (result.outcome, result.reason, result.note) == ("failed", "section_map_invalid", None)
    assert not any(name == "HEADER_FACTS_PUBLISHED" for name, _ in events)
    # A PDF whose synthesis answer is not a catalog fails the same way and publishes no fact event.
    events = []
    outcome = describe_pdf(tmp_path / "pdf", monkeypatch, trace=events, synthesis={"nonsense": 1})[0]
    assert (outcome.outcome, outcome.reason, outcome.note) == ("failed", "section_map_invalid", None)
    assert not any(name == "HEADER_FACTS_PUBLISHED" for name, _ in events)


def test_a_rejected_facts_answer_is_asked_again_like_any_other_rejected_answer():
    answers = iter([[fact("event", "x", ["The fee is EUR 14,200"], date="a")] * 17,
                    [fact("quantity", "Fee", ["The fee is EUR 14,200"], amount="EUR 14,200")]])

    class Twice(Model):
        def _ask(self, prompt, user, schema, **coverage):
            self.facts = next(answers)
            return super()._ask(prompt, user, schema, **coverage)

    model = Twice([])
    events = []
    spans = [{"start_byte": 0, "end_byte": len(BODY.encode()), "eligible": True}]
    store, _ = build_fragments(BODY, spans, model, lambda level, name, **info: events.append((name, info)))
    assert model.calls == 2 and sum(len(entry["facts"]) for entry in store.values()) == 1
    rejected = next(info for name, info in events if name == "SECTION_RECORD_REJECTED")
    assert rejected["check"] == "fact_shape" and rejected["field"] == "event_list" and rejected["rule"] == "count"
    assert "attempt" not in rejected and events and any(name == "SECTION_MODEL_RETRY" for name, _ in events)


# --- facts through the intermediate level and the editorial request ---------------------------------------

def test_facts_travel_beside_the_intermediate_record_and_are_offered_again_under_the_editorial_candidates(monkeypatch):
    from memory_os import text_synthesis

    monkeypatch.setattr(text_synthesis, "_groups", lambda records: [records[:2], records[2:]])
    fragments = {f"fragment-{n}": entry(n, stored(n, 1, "event", f"Event {n}", date=f"{n} March")) for n in range(1, 5)}
    seen = []

    class Levels(Chooser):
        def _ask(self, prompt, user, schema, **trace):
            rows = rows_of(user)
            seen.append((trace.get("editorial", 0), trace["final_round"], rows))
            if trace.get("editorial"):
                candidates = [candidate for row in rows for candidate in row["chapters"]]
                assert all(len(candidate["facts"]) == 1 for candidate in candidates)
                chapters = [{"title": f"Edited {n}", "summary": "A chapter.", "candidates": [candidate["id"]],
                             "concepts": [], "grounded_concepts": [],
                             "facts": [candidate["facts"][0]["id"]]} for n, candidate in enumerate(candidates, 1)]
                overview = [{"statement": "An overview.", "candidates": [rows[0]["overview"][0]["id"]]}]
                return {**CATALOG, "chapters": chapters, "synthesis": {"overview": overview, "outcomes": []}}
            return super()._ask(prompt, user, schema, **trace)

    model = Levels(lambda n, row: [item["id"] for item in row.get("facts", ())])
    result = synthesize_text(fragments, model, lambda *a, **k: None)
    assert [(editorial, final) for editorial, final, _ in seen] == [(0, 0), (1, 1)]
    intermediate_rows = seen[0][2]
    assert sum(len(row.get("facts", ())) for row in intermediate_rows) == 4
    assert [chapter["facts"] for chapter in result["chapters"]] == [[f"fragment-{n}.k1"] for n in range(1, 5)]
    editorial_rows = seen[1][2]
    assert [item["id"] for candidate in editorial_rows[0]["chapters"] for item in candidate["facts"]] == [
        "x1", "x2", "x3", "x4"]
    # The record the editorial plan lists carries no fact in its chapter lines beyond the offered entries.
    assert all("quotes" not in item for candidate in editorial_rows[0]["chapters"] for item in candidate["facts"])


def test_an_editorial_fact_of_a_candidate_that_was_not_selected_is_dropped_and_counted(monkeypatch):
    from memory_os import text_synthesis

    monkeypatch.setattr(text_synthesis, "_groups", lambda records: [records[:2], records[2:]])
    fragments = {f"fragment-{n}": entry(n, stored(n, 1, "event", f"Event {n}", date=f"{n} March")) for n in range(1, 3)}

    class Levels(Chooser):
        def _ask(self, prompt, user, schema, **trace):
            if trace.get("editorial"):
                rows = rows_of(user)
                first = rows[0]["chapters"][0]
                other = rows[0]["chapters"][1]["facts"][0]["id"]
                return {**CATALOG, "chapters": [{"title": "Edited", "summary": "A chapter.", "candidates": [first["id"]],
                                                 "concepts": [], "grounded_concepts": [],
                                                 "facts": [first["facts"][0]["id"], other, "x99"]}],
                        "synthesis": {"overview": [{"statement": "O.", "candidates": [rows[0]["overview"][0]["id"]]}],
                                      "outcomes": []}}
            return super()._ask(prompt, user, schema, **trace)

    events = []
    model = Levels(lambda n, row: [item["id"] for item in row.get("facts", ())])
    result = synthesize_text(fragments, model, trace_sink(events))
    assert result["chapters"][0]["facts"] == ["fragment-1.k1"]
    editorial = next(info for name, info in events if name == "TEXT_SYNTHESIS_VALIDATED" and info.get("editorial"))
    assert editorial["omitted_facts"] == 2 and editorial["facts"] == 1


# --- without facts, the requests are those of the reference copy -------------------------------------------

REFERENCE = os.environ.get("MDFY_REFERENCE_SRC")  # a copy of the module's `src/` taken before SPEC-020's build

REQUESTS = """
import json, sys
from types import SimpleNamespace
from memory_os import text_synthesis
from memory_os.section_models import _json_line

text_synthesis._groups = lambda records: [records[:2], records[2:]]
CATALOG = dict(doc_type="article", topic="T", summary="S", tags=[], people=[], organizations=[], places=[])


def entry(number):
    quote = f"Consider case {number}."
    link = {"fragment_id": f"fragment-{number}", "start_byte": number * 1000, "source": "native", "quote": quote,
            "end_byte": number * 1000 + len(quote.encode())}
    return {"title": f"Passage {number}", "summary": "A short explanation.", "claims": [], "passages": [link]}


class Model:
    roles = SimpleNamespace(text="m")

    def __init__(self):
        self.log = []

    def _ask(self, prompt, user, schema, **trace):
        rows = [json.loads(line) for line in user.splitlines()]
        self.log.append([trace.get("editorial", 0), trace["final_round"], user])
        if trace.get("editorial"):
            candidates = [c["id"] for row in rows for c in row["chapters"]]
            return {**CATALOG, "chapters": [{"title": "E", "summary": "S", "candidates": candidates, "concepts": [],
                                              "grounded_concepts": []}],
                    "synthesis": {"overview": [{"statement": "O", "candidates": [rows[0]["overview"][0]["id"]]}],
                                  "outcomes": []}}
        chapters = [{"title": f"C{n}", "summary": "S", "evidence": list(row["quotes"]), "concepts": [],
                     "fragment_ids": [row["fragment_id"]]} for n, row in enumerate(rows, 1)]
        refs = [ref for row in rows for ref in row["quotes"]]
        answer = {"chapters": chapters, "synthesis": {"overview": [{"statement": "O", "evidence": refs}], "outcomes": []}}
        return {**answer, **CATALOG} if trace["final_round"] else answer


model = Model()
text_synthesis.synthesize_text({f"fragment-{n}": entry(n) for n in range(1, 5)}, model, lambda *a, **k: None)
print(json.dumps(model.log))
"""


def requests_of(src_path):
    environment = {**os.environ, "PYTHONPATH": src_path, "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-B", "-c", REQUESTS], capture_output=True, text=True, env=environment,
                          check=True)
    return json.loads(done.stdout)


@pytest.mark.skipif(not REFERENCE, reason="T-026 turns this into a frozen comparison once SPEC-020 is accepted; until then set MDFY_REFERENCE_SRC to a copy of the module's src/ from before SPEC-020")
def test_a_text_without_facts_sends_the_requests_of_the_reference_copy():
    from memory_os import text_synthesis as current

    here = os.path.dirname(current.__file__).rsplit("/memory_os", 1)[0]
    before, after = requests_of(REFERENCE), requests_of(here)
    assert [(editorial, final) for editorial, final, _ in before] == [(0, 0), (1, 1)]
    assert before == after


# --- the standalone speech reader of the acceptance scenarios reads versions 1 to 3 -------------------------

def test_the_scenario_speech_reader_applies_version_2_rules_to_every_row_of_a_version_3_note():
    import speech_note_reader as reader

    SPEECH_GOLD_V3 = (V3 / "facts_all.md").read_text(encoding="utf-8")
    note = reader.read_speech_note(SPEECH_GOLD_V3.encode())
    assert note["guide_version"] == 3 and [row["id"] for row in note["rows"]][:3] == ["b1", "k1", "t1"]
    assert [row["section"] for row in note["rows"]].count("fact") == 7
    assert reader.read_speech_note((V2 / "brief_typed.md").read_bytes())["guide_version"] == 2
    wrong = altered(SPEECH_GOLD_V3, "[0:01:00–0:01:08](#speech-s2) <!--mdfy-speech-k3-->",
                    "[0:01:00–0:01:04](#speech-s2) <!--mdfy-speech-k3-->")
    with pytest.raises(reader.NoteRefused):
        reader.read_speech_note(wrong.encode())
    with pytest.raises(reader.NoteRefused):
        reader.read_speech_note(altered(SPEECH_GOLD_V3, "speech_guide_version: 3", "speech_guide_version: 4").encode())
    assert reader.read_speech_note(SPEECH_GOLD.encode())["guide_version"] == 5


# --- readers do not check caps --------------------------------------------------------------

def test_a_note_over_a_cap_is_accepted_by_every_reader(tmp_path, monkeypatch):
    # The writer applies the caps; a reader accepts what it is given. Write past them with the caps lifted.
    from memory_os import section_map

    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    monkeypatch.setattr(section_map, "fact_bound", lambda characters: 99)  # a small page, many facts
    monkeypatch.setattr(header_facts, "MAX_FACTS", 99)
    monkeypatch.setattr(header_facts, "MAX_IDENTITY", 99)
    with monkeypatch.context() as patch:
        patch.setitem(header_facts.IDENTITY_CAPS, "party", 99)
        lines = [f"Side {n}: Party {n} Ltd" for n in range(1, 14)]
        facts = [fact("identity", "", [line], party=f"Party {n} Ltd", role=f"Side {n}")
                 for n, line in enumerate(lines, 1)]
        result, events, _ = describe_pdf(tmp_path / "a", patch, lines=lines, facts=facts, credits=[], keyword="Side")
    assert next(info for name, info in events if name == "HEADER_FACTS_PUBLISHED")["identity_rows"] == 13
    assert len(pdf_note_reader.read_note(result.note["markdown"])["identity"]) == 13
    with monkeypatch.context() as patch:
        patch.setattr(header_facts, "cap_for", lambda eligible_bytes: 99)
        lines = [f"The fee {n} is EUR {n}00." for n in range(1, 8)]
        facts = [fact("quantity", f"Fee {n}", [line], amount=f"EUR {n}00") for n, line in enumerate(lines, 1)]
        result, events, _ = describe_pdf(tmp_path / "b", patch, lines=lines, facts=facts, credits=[], keyword="fee")
    assert next(info for name, info in events if name == "HEADER_FACTS_PUBLISHED")["facts"] == 7
    assert sum(map(len, pdf_note_reader.read_note(result.note["markdown"])["facts"].values())) == 7


# --- ties of source position are broken by the bytes of [K, values, bindings] ------------------------------

def test_two_parties_in_one_quote_get_one_order_whatever_the_order_of_the_answer(tmp_path, monkeypatch):
    source = "Para one says Kestrel Ltd and Brightwater Ltd (Client) sign.\n\nPara two says nothing more.\n"
    quote = ["Kestrel Ltd and Brightwater Ltd (Client)"]
    kestrel = fact("identity", "", quote, party="Kestrel Ltd")
    bright = fact("identity", "", quote, party="Brightwater Ltd", role="Client")
    outputs = []
    for number, order in enumerate(([kestrel, bright], [bright, kestrel])):
        (tmp_path / str(number)).mkdir()
        result, _, _ = two_part(tmp_path / str(number), monkeypatch, order, empty_review, source=source)
        outputs.append(result.note["markdown"])
    assert outputs[0] == outputs[1]
    rows = [row["fields"] for row in read_text_note(outputs[0])["guide"] if row["id"][0] == "k"]
    assert rows == [{"party": "Brightwater Ltd", "role": "Client"}, {"party": "Kestrel Ltd"}]
    swapped = swap_items(outputs[0], "k1", "k2")
    assert swapped != outputs[0]
    with pytest.raises(ValueError):
        read_text_note(swapped)


def test_two_nested_facts_sharing_their_smallest_span_and_span_ids_are_ordered_by_their_values(tmp_path, monkeypatch):
    source = "Para one says the fee is EUR 40 and EUR 50 today.\n\nPara two says nothing more.\n"
    quote = ["the fee is EUR 40 and EUR 50"]
    first = fact("quantity", "First amount", quote, amount="EUR 40")
    second = fact("quantity", "Second amount", quote, amount="EUR 50")
    outputs = []
    for number, order in enumerate(([second, first], [first, second])):
        (tmp_path / str(number)).mkdir()
        result, _, _ = two_part(tmp_path / str(number), monkeypatch, order, empty_review, source=source)
        outputs.append(result.note["markdown"])
    assert outputs[0] == outputs[1]
    rows = [row["fields"]["statement"] for row in read_text_note(outputs[0])["guide"] if row["id"][0] == "k"]
    assert rows == ["First amount", "Second amount"]
    with pytest.raises(ValueError):
        read_text_note(swap_items(outputs[0], "k1", "k2"))


def test_the_pdf_reader_checks_the_same_tie_break_for_identity_rows(tmp_path, monkeypatch):
    lines = ["Kestrel Ltd and Brightwater Ltd (Client) sign here.", "The fee is EUR 14,200.50."]
    quote = ["Kestrel Ltd and Brightwater Ltd (Client)"]
    facts = [fact("identity", "", quote, party="Kestrel Ltd"),
             fact("identity", "", quote, party="Brightwater Ltd", role="Client")]
    result, _, _ = describe_pdf(tmp_path, monkeypatch, lines=lines, facts=facts, credits=[], keyword="sign")
    markdown = result.note["markdown"]
    read = pdf_note_reader.read_note(markdown)
    assert [row["values"]["party"] for row in read["identity"]] == ["Brightwater Ltd", "Kestrel Ltd"]
    # A note whose two identity records are swapped no longer follows the identity order.
    head, rest = markdown[4:].split("\n---\n\n", 1)
    header = yaml.safe_load(head)
    first, second = header["facts"][0], header["facts"][1]
    header["facts"][0], header["facts"][1] = {**second, "id": "k1"}, {**first, "id": "k2"}
    swapped = "---\n" + yaml.dump(header, sort_keys=False, allow_unicode=True) + "---\n\n" + rest
    assert swapped != markdown
    with pytest.raises(ValueError):
        pdf_note_reader.read_note(swapped)


# --- line breaks in generated strings, the fact bound per window or part ------------------------------------

WRAPPED = "The pier needs a lead of 45\nseconds before every call.\n\nThe tide is high.\n"


def test_a_fact_value_copied_across_a_line_break_is_kept_as_one_value():
    store, _, events, model = discover(WRAPPED, [
        fact("quantity", "The lead time", ["a lead of 45\nseconds before"], amount="45\nseconds")])
    (kept,) = [f for e in store.values() for f in e["facts"]]
    assert kept["amount"]["value"] == "45 seconds" and omitted(events) == {} and model.calls == 1


def test_another_control_character_in_a_fact_drops_only_that_fact_and_not_the_answer():
    store, _, events, model = discover(WRAPPED, [
        fact("quantity", "Bell", ["a lead of 45\nseconds before"], amount="45\x07 seconds"),
        fact("event", "Tide", ["The tide is high"], date="high"),
        fact("event", "Control\x07", ["The tide is high"], date="high")])
    assert [f["kind"] for e in store.values() for f in e["facts"]] == ["event"]
    assert omitted(events) == {"fact_value": 2} and model.calls == 1  # no retry: the answer was valid


def test_a_line_feed_in_a_text_summary_or_a_signal_is_collapsed_and_accepted():
    body = "Lea: I will calibrate it by\nFriday.\n"
    quote = "I will calibrate it by\nFriday."
    entry = {**_fragment(1), "title": "Tide\ngauges", "summary": "A  summary\twith\nbreaks.",
             "concepts": [{"label": "Gauge\ncalibration", "quote": "calibrate"}],
             "claims": [{"subject": "Lea", "relation": "will\ncalibrate", "object": "it", "attribution": "Lea\n",
                         "quote": "I will calibrate it by\nFriday."}],
             "signals": [{"kind": "action", "statement": "Lea will\ncalibrate it.", "modality": "commit\nment",
                          "certainty": "firm\t", "quotes": [quote], "attribution": [],
                          "actor": [],
                          "due": [{"value": "by\nFriday", "quote": quote}]}]}
    store, _, events, model = discover(body, [], fragments=[entry])
    (kept,) = store.values()
    assert kept["title"] == "Tide gauges" and kept["summary"] == "A summary with breaks."
    (signal,) = kept["signals"]
    assert signal["statement"] == "Lea will calibrate it." and signal["modality"] == "commit ment"
    # A due phrase copied across a line break is kept: the collapsed value is compared with the collapsed quote.
    assert signal["due"]["value"] == "by Friday" and model.calls == 1


def test_a_pdf_discovery_answer_with_the_earlier_single_list_or_too_many_records_is_a_shape_fault():
    from memory_os.section_map import build_section_map
    from memory_os.section_models import Sections

    body = "Alpha text: the lead is 45 seconds long.\n"
    spans = [{"start_byte": 0, "end_byte": len(body.encode()), "page": 1, "eligible": True}]
    section = {"start": 1, "title": "T", "summary": "S", "keywords": ["Alpha"], "credits": [], "claims": []}
    for facts, expected in ((dict(fact("quantity", "Lead", ["the lead is 45"], amount="45"), kind="quantity"),
                             ("facts", "type")),
                            (_object(event=[_event()] * 17), ("event_list", "count"))):
        facts = [facts] if expected == ("facts", "type") else facts
        events = []
        with pytest.raises(SectionMapError):
            build_section_map(body, spans, lambda candidates: Sections([section], facts),
                              lambda level, name, **info: events.append((name, info)), recover=False)
        rejected = next(info for name, info in events if name == "SECTION_RECORD_REJECTED")
        assert (rejected["check"], rejected["field"], rejected["rule"]) == ("fact_shape", *expected)


def test_a_pdf_section_title_with_a_line_feed_is_still_rejected_but_a_fact_value_is_collapsed():
    from memory_os.section_map import build_section_map
    from memory_os.section_models import Sections

    body = "Alpha text: the lead is 45\nseconds long.\n"
    spans = [{"start_byte": 0, "end_byte": len(body.encode()), "page": 1, "eligible": True}]

    def section(title):
        return {"start": 1, "title": title, "summary": "S", "keywords": ["Alpha"], "credits": [], "claims": []}

    good = Sections([section("T")], facts_object(
        [fact("quantity", "Lead", ["the lead is 45\nseconds long"], amount="45\nseconds")]))
    toc, _ = build_section_map(body, spans, lambda candidates: good, recover=False)
    (entry,) = toc.values()
    assert entry["facts"][0]["amount"]["value"] == "45 seconds"
    with pytest.raises(SectionMapError):
        build_section_map(body, spans, lambda candidates: Sections([section("T\nU")]), recover=False)


def test_each_split_part_gets_its_own_fact_bound():
    paragraphs = [f"Paragraph {n} " + "word " * 94 for n in range(3)]
    body = "\n\n".join(paragraphs) + "\n"
    prompts = []

    class Splitting(Model):
        def _ask(self, prompt, user, schema, **coverage):
            prompts.append(int(re.search(r"Return at most (\d+) facts", prompt)[1]))
            self.fragments = [{**_fragment(1), "summary": "  "}] if len(prompts) <= 2 else None
            return super()._ask(prompt, user, schema, **coverage)

    model = Splitting([])
    spans = [{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}]
    build_fragments(body, spans, model, None)
    # The whole window (about 1,500 characters) twice, then two parts of fewer than 1,000: a smaller bound each.
    assert prompts == [7, 7, 6, 6]
