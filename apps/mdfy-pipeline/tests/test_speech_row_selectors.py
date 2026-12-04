"""Source review of a long speech transcript cites evidence by row only (SPEC-062, AC-4).

Above B = 60,000 bytes of transcript the review schema accepts only the literal `@row` as a quote and the
review instruction is the native `PROMPT` with two replacements. At or below it the requests are those of
published `main` at `2e01b19`: the digests of `SHORT` were taken from that commit, by running this same
scripted scenario (`run`, with the answers of `BAD`) on a separate checkout of it.
"""

import hashlib
import json
import re
from types import SimpleNamespace

import pytest

from memory_os import text_source_review as review
from memory_os.model_roles import ModelError
from memory_os.speech import brief as speech_brief
from memory_os.speech.brief import SpeechBrief
from memory_os.text_synthesis import synthesize_text

EARLY = "Ira: I'll mail the sketches. I hope the permit is issued by June.\n"
LATE = "Rémi: I will test the wells by Friday. We could lease meters or install owned meters.\n"

# These are `_ask`-level digests (before the dispatcher appends `_SPEECH_BASE`), not the observer's dispatched form.
# B -> the review requests of `2e01b19`: the schema, the first-attempt prompt of both passes, and the prompt of
# the second attempt in each pass after the scripted rejection named by the key of `retry` (no unsupported actor
# or due: since SPEC-077 such a qualifier is dropped and the window accepted, with no second attempt).
SHORT = {
    5000: {
        "schema": "06c0d082772b355dd1b45e658ff646eeef028b55d742461a1b2129168405f99e",
        "first": "b5e66ebfff10daf8cdd0bf28d2877f1129073e98c4ebcb6fe54e75bd39e04bce",
        "agreement": "ac904c9cf7d2d6d363ed529257e74c9e99cdda7bf0a97170ef67f642b8cf47e0",
        "retry": {
            "quote_not_found": (
                "cea1e7fdebb7131622cbe299064010aa2fb3427c529cf640bf615890fc9a55ea",
                "bcda5fb60820543632adf4b29307927731b93703751f01a6c2ecd8b86254fae1"),
            "quote_ambiguous": (
                "77094fce7822462c171f0b4d3d2d1732213d8f09f5278dd961fbd801d5412d48",
                "f523eed5e211261e3c492df17c935859248069be2a6fc8ea6bc955ea6f8532e1"),
            "output_limit": (
                "59acbf51165552f19b4d7f6a42def2d98dfbd264fd3d304f5e03de73d02b5078",
                "9bb06be19d2fbb236b98f634bf655d523b9fa8d513e9cc9eae60791f76dadd41"),
            "shape": (
                "bd37b34c0853fca47b2ef8a579084ec3439f62768e7cef9be64cce70ba6ca28a",
                "1cfff03fbf715a106d5c52ff3b261950396215dd093d11ac51250755164dbcd6"),
            "unknown_row": (
                "bd37b34c0853fca47b2ef8a579084ec3439f62768e7cef9be64cce70ba6ca28a",
                "1cfff03fbf715a106d5c52ff3b261950396215dd093d11ac51250755164dbcd6"),
            "invalid_local_concept": (
                "bd37b34c0853fca47b2ef8a579084ec3439f62768e7cef9be64cce70ba6ca28a",
                "1cfff03fbf715a106d5c52ff3b261950396215dd093d11ac51250755164dbcd6"),
        },
    },
    60000: {
        "schema": "06c0d082772b355dd1b45e658ff646eeef028b55d742461a1b2129168405f99e",
        "first": "c5ad14c6af90d09268fb004484b0d4b7a9d285146259ea5c8321ed09844c1dc4",
        "agreement": "6d55e650fa57e9ada03970daa87a38599e9f7914db02bfe16253980c4f31120f",
        "retry": {
            "quote_not_found": (
                "7b570786213bdcb8b17ee6a5ea136f360310cb5e6e289d186daf898a5fd871f9",
                "bda507ca4f0cd8a89e87f0de0637eeab80beec704f7f1cbecf503332d6993c78"),
            "quote_ambiguous": (
                "6536807cecde20da67ec31d04e8fa2f9cffd185a893f9f38b460c3a70cbbfcd5",
                "f8d9cf2d80e6a64b68b973dc9ac1bfdef568e2ceb47a4e2a437e15fb15072b04"),
            "output_limit": (
                "98a2aea07750eb34df6c1b8f8a6ced633160519eef30eb3911c108a013e1cd3e",
                "e9d76d506bf47791050c5cdd6a25049940e6218b5763d889a23ffe0e5f05167d"),
            "shape": (
                "de2d0643de4fb98c3dac5fdb3640d85f70623c1ee92c9567ce99c916df08f035",
                "1ac6284a7a38f214b064a84874b33d382a531fb103e3e889e29b250c6b6a59c0"),
            "unknown_row": (
                "de2d0643de4fb98c3dac5fdb3640d85f70623c1ee92c9567ce99c916df08f035",
                "1ac6284a7a38f214b064a84874b33d382a531fb103e3e889e29b250c6b6a59c0"),
            "invalid_local_concept": (
                "de2d0643de4fb98c3dac5fdb3640d85f70623c1ee92c9567ce99c916df08f035",
                "1ac6284a7a38f214b064a84874b33d382a531fb103e3e889e29b250c6b6a59c0"),
        },
    },
}

# The route's texts, copied from SPEC-062.
CONCEPT_OLD = "Quote the actual words describing the substance."
CONCEPT_NEW = ("For each local concept use rows from just one fragment listed in the local_concepts map. "
               "A fragment outside that map provides context only.")
NINE_OLD = [
    "Use one or more exact contiguous quotes for each edited field.",
    "For a short, relevant native paragraph select its row ID and use the literal `@row` as its quote.",
    "Code will recover that whole original paragraph, including any authored speaker label.",
    "Prefer this selector for turns, avoiding transcription errors or ambiguous short quotations.",
    "For long or mixed-topic passages, select a precise excerpt instead.",
    "Specify the native row ID and copy each excerpt's original punctuation, casing and spaces.",
    "Choose uniquely identifiable words in that row.",
    "Keep each quote inside one paragraph.",
    "If speaker and statement are on separate paragraphs, cite two excerpts.",
]
CITE_NEW = ("For each edited field cite the shortest provided native row that establishes it. Use that row's ID "
            "and the literal `@row` as the quote. Code recovers the exact source text of the selected row. Cite "
            "multiple rows when support depends on separated turns. Omit an edit if the supplied rows cannot "
            "establish it.")
KEPT = [
    "Use separate excerpts for widely separated positions, and cite the full local clause or exchange when "
    "attribution or scope depends on context.",
    "For local concepts, keep all support in the one fragment where each concept is expressed.",
]
RETRY = ("A proposed edit failed validation. Double-check every edit target and check that each evidence row ID "
         "supports the field. For a local concept, use only rows from one fragment in local_concepts. Omit an "
         "edit without support.")
ACTOR_HINT = ("The actor value must appear literally in a row you cite for it. Cite the row that holds it, or "
              "leave this field null when no supplied row establishes it.")
OUTPUT_HINT = " Rewrite the affected prose as short, complete sentences well within the character limit."
NATIVE_RETRY_WORDS = ["quote mismatch", "occurs", "verbatim clause", "verify every quote",
                      "Use unique complete words", "include the exact label", "cite the clause containing"]


def digest(value):
    raw = value if isinstance(value, str) else json.dumps(value, sort_keys=True, separators=(",", ":"),
                                                          ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def collapse(text):
    return " ".join(text.split())


def loose(text):
    """A pattern for `text` in which every run of whitespace may be any other run (a wrapped line)."""
    return r"\s+".join(re.escape(word) for word in text.split())


def link_of(fragment, start, text):
    return {"fragment_id": fragment, "source": "native", "start_byte": start,
            "end_byte": start + len(text.encode()), "quote": text}


def small_input():
    body = EARLY + LATE
    mid = len(EARLY.encode())
    end = len(body.encode())
    spans = [{"start_byte": 0, "end_byte": end, "eligible": True}]
    fragments = {
        "fragment-1": {"title": "Plans", "summary": "Permit.", "start_byte": 0, "end_byte": mid,
                       "passages": [link_of("fragment-1", 0, EARLY.strip())]},
        "fragment-2": {"title": "Meters", "summary": "Meters.", "start_byte": mid, "end_byte": end,
                       "passages": [link_of("fragment-2", mid, LATE.strip())]},
    }
    return body, spans, fragments


def ref(row, quote):
    return {"row": row, "quote": quote}


def empty():
    return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}


def outcome(statement, evidence, **fields):
    return {"kind": "action", "statement": statement, "evidence": [evidence],
            **dict.fromkeys(QUALIFIERS), **fields}


def overview(statement, *evidence):
    return {"statement": statement, "kind": None, "evidence": list(evidence)}


def replace_overview(statement, *evidence):
    return {**empty(), "overview": [{"id": "s1", "edit": "replace", "row": overview(statement, *evidence)}]}


QUALIFIERS = review.QUALIFIERS

# One scripted rejection each; the first attempt of a pass answers with it and the second with nothing.
BAD = {
    "quote_not_found": lambda: replace_overview("X.", ref("r1", "spurious quote")),
    "quote_ambiguous": lambda: replace_overview("X.", ref("r1", "the")),
    "unsupported_actor": lambda: {**empty(), "outcomes": [{"id": "o1", "edit": "replace", "row": outcome(
        "Ira will mail.", ref("r1", "@row"), actor={"value": "Zed", "evidence": [ref("r1", "@row")]})}]},
    "unsupported_due": lambda: {**empty(), "outcomes": [{"id": "o1", "edit": "replace", "row": outcome(
        "Ira will mail.", ref("r1", "@row"), due={"value": "by Tuesday", "evidence": [ref("r1", "@row")]})}]},
    "output_limit": lambda: replace_overview("Two clauses. " + "x" * 587, ref("r1", "@row")),
    "shape": lambda: {"chapters": 1},
    "unknown_row": lambda: replace_overview("X.", ref("r99", "@row")),
    "invalid_local_concept": lambda: {**empty(), "concepts": [
        {"label": "Two", "evidence": [ref("r1", "@row"), ref("r2", "@row")]}]},
}


def synthesis_answer(agreement):
    first = "fragment-1:1"
    return {
        "chapters": [{"title": "Sketches", "summary": "Mailing.", "fragment_ids": ["fragment-1"],
                      "evidence": [first], "concepts": []}],
        "synthesis": {"overview": [overview("Mail.", first)],
                      "outcomes": [{"kind": "agreement" if agreement else "action",
                                    "statement": "Ira will mail the sketches.", "evidence": [first],
                                    "modality": "promise", "certainty": "explicit",
                                    "due": {"value": "by June", "evidence": [first]},
                                    "actor": {"value": "Ira", "evidence": [first]}, "attribution": None}]},
        "doc_type": "meeting_notes", "topic": "T", "summary": "S.", "tags": [],
        "people": [], "organizations": [], "places": [],
    }


def run(options, script=None, *, agreement=False, inputs=None):
    """One description's review with scripted answers: the requests sent and the trace events.

    `script(facts, native_rows)` answers a review request; the default is no edit.
    """
    requests, events = [], []

    class Model:
        roles = SimpleNamespace(text="fictional-model")

        def _ask(self, system, user, schema, **facts):
            if not facts.get("source_review"):
                return synthesis_answer(agreement)
            rows = [json.loads(line) for line in user.splitlines()]
            requests.append({"system": system, "schema": schema, "attempt": facts["attempt"],
                             "agreement": facts["agreement_check"]})
            answer = script(facts, [row for row in rows if "text" in row]) if script else None
            return empty() if answer is None else answer

    body, spans, fragments = inputs or small_input()
    error = None
    try:
        result = synthesize_text(fragments, Model(), lambda *args, **facts: events.append((args[1], facts)),
                                 body=body, spans=spans, options=options)
    except ModelError as raised:
        result, error = None, raised
    return SimpleNamespace(requests=requests, events=events, result=result, error=error)


def first_attempt_bad(name):
    return lambda facts, rows: BAD[name]() if facts["attempt"] == 1 else None


# AC-4, short speech


@pytest.mark.parametrize("size", sorted(SHORT))
def test_short_speech_requests_equal_those_of_2e01b19(size):
    expected = SHORT[size]
    options = SpeechBrief.for_transcript(size)
    assert not options.review_row_selectors
    plain = run(options)
    assert [(r["attempt"], digest(r["system"]), digest(r["schema"])) for r in plain.requests] == [
        (1, expected["first"], expected["schema"])]
    both = run(options, agreement=True)
    assert [(r["agreement"], r["attempt"], digest(r["system"]), digest(r["schema"])) for r in both.requests] == [
        (0, 1, expected["first"], expected["schema"]), (1, 1, expected["agreement"], expected["schema"])]
    for name, (ordinary, agreed) in expected["retry"].items():
        second = run(options, first_attempt_bad(name))
        assert [(r["attempt"], digest(r["system"])) for r in second.requests] == [
            (1, expected["first"]), (2, ordinary)], name
        both = run(options, first_attempt_bad(name), agreement=True)
        assert [(r["agreement"], r["attempt"], digest(r["system"])) for r in both.requests] == [
            (0, 1, expected["first"]), (0, 2, ordinary), (1, 1, expected["agreement"]), (1, 2, agreed)], name


# AC-4, the boundary


def quote_nodes(node):
    """Every `quote` property schema of a review schema."""
    if isinstance(node, dict):
        if "quote" in node.get("properties", {}):
            yield node["properties"]["quote"]
        for value in node.values():
            yield from quote_nodes(value)
    elif isinstance(node, list):
        for value in node:
            yield from quote_nodes(value)


def test_the_boundary_is_its_own_constant_and_states_60000():
    assert speech_brief.ROW_SELECTOR_BYTES == 60_000
    assert not hasattr(speech_brief, "INPUT_LIMIT")
    assert not SpeechBrief.for_transcript(60_000).review_row_selectors
    assert SpeechBrief.for_transcript(60_001).review_row_selectors
    assert not SpeechBrief(3, 4).review_row_selectors


def test_the_review_schema_accepts_only_the_selector_above_60000():
    copied = SpeechBrief.for_transcript(60_000).review_schema
    selector = SpeechBrief.for_transcript(60_001).review_schema
    copied_nodes = list(quote_nodes(copied))
    assert copied_nodes and all(node == {"type": "string", "minLength": 1, "maxLength": 800}
                                          for node in copied_nodes), copied_nodes[:1]
    selector_nodes = list(quote_nodes(selector))
    assert len(selector_nodes) == len(copied_nodes) and all(
        node == {"type": "string", "enum": ["@row"]} for node in selector_nodes)
    # Chapter, Brief, outcome, qualifier, concept and catalog evidence all share one quote shape.
    assert selector != copied
    for schema in (copied, selector):
        row = schema["properties"]["overview"]["items"]["properties"]["row"]["anyOf"][1]
        assert "kind" in row["properties"] and row["required"][-1] == "kind"
    # The native schema is the one the native tests pin; deriving the selector one does not touch it.
    assert all(node == {"type": "string", "minLength": 1, "maxLength": 800} for node in quote_nodes(review.SCHEMA))
    assert digest(review.SCHEMA) == "d7f462644081784d518ceee79d1b519e065da6c05f80e18189007f0590a6daad"


def multibyte_input(total):
    """A transcript of exactly `total` UTF-8 bytes of multibyte text, in rows r1, r2 (800 characters), r3, ...."""
    first = "Ира: Я пришлю эскизы к июню.\n\n"
    text = first + "я" * 900 + "\n\n"
    remaining = total - len(text.encode())
    while remaining > 1600:
        text += "я" * 600 + "\n\n"
        remaining -= 1202
    text += ("x" if remaining % 2 else "") + "я" * (remaining // 2)
    assert len(text.encode()) == total
    body = text
    cut = len(first.encode())
    spans = [{"start_byte": 0, "end_byte": total, "eligible": True}]
    fragments = {
        "fragment-1": {"title": "Plans", "summary": "Permit.", "start_byte": 0, "end_byte": cut,
                       "passages": [link_of("fragment-1", 0, first.strip())]},
        "fragment-2": {"title": "Rest", "summary": "Rest.", "start_byte": cut, "end_byte": total,
                       "passages": [link_of("fragment-2", cut, "я" * 20)]},
    }
    return body, spans, fragments


def edit_first_row(quote_1, quote_2=None):
    def script(facts, rows):
        if facts["attempt"] == 1 and rows[0]["id"] == "r1":
            evidence = [ref("r1", quote_1)] + ([ref("r2", quote_2)] if quote_2 else [])
            return replace_overview("Ira will mail the sketches.", *evidence)
    return script


def test_a_copied_quote_resolves_at_60000_bytes_of_multibyte_text():
    inputs = multibyte_input(60_000)
    options = SpeechBrief.for_transcript(len(inputs[0].encode()))
    assert len(inputs[0].encode()) == 60_000 and not options.review_row_selectors
    done = run(options, edit_first_row("Я пришлю эскизы"), inputs=inputs)
    assert done.error is None
    row, = done.result["synthesis"]["overview"]
    assert row["statement"] == "Ira will mail the sketches."
    evidence, = row["evidence"]
    assert evidence["quote"] == "Я пришлю эскизы"
    assert inputs[0].encode()[evidence["start_byte"]:evidence["end_byte"]].decode() == "Я пришлю эскизы"
    assert all(request["attempt"] == 1 for request in done.requests)
    assert {event["check"] for name, event in done.events if name == "TEXT_SOURCE_REVIEW_REJECTED"} == set()


def test_a_copied_quote_fails_the_shape_check_at_60001_bytes():
    inputs = multibyte_input(60_001)
    options = SpeechBrief.for_transcript(len(inputs[0].encode()))
    assert options.review_row_selectors
    done = run(options, edit_first_row("Я пришлю эскизы"), inputs=inputs)
    assert done.error is None
    rejected = [event for name, event in done.events if name == "TEXT_SOURCE_REVIEW_REJECTED"]
    assert [(event["attempt"], event["check"]) for event in rejected] == [(1, "shape")]
    assert done.result["synthesis"]["overview"][0]["statement"] == "Mail."
    assert done.requests and all(
        node == {"type": "string", "enum": ["@row"]}
        for request in done.requests for node in quote_nodes(request["schema"]))


def test_row_selector_recovers_the_exact_bytes_of_a_row_without_surrounding_whitespace():
    inputs = multibyte_input(60_001)
    body = inputs[0].encode()
    options = SpeechBrief.for_transcript(len(body))
    done = run(options, edit_first_row("@row", "@row"), inputs=inputs)
    assert done.error is None
    first, cut = done.result["synthesis"]["overview"][0]["evidence"]
    assert body[first["start_byte"]:first["end_byte"]].decode() == "Ира: Я пришлю эскизы к июню."
    assert cut["quote"] == "я" * 800 and len(cut["quote"]) == 800
    assert body[cut["start_byte"]:cut["end_byte"]].decode() == "я" * 800
    assert not [name for name, _ in done.events if name == "TEXT_SOURCE_REVIEW_REJECTED"]


# AC-4, the instruction and the second attempt


def instruction_of(system, options):
    assert system.endswith(options.review_prompt)
    return system[:-len(options.review_prompt)]


def test_the_selector_instruction_is_native_prompt_with_exactly_two_replacements():
    options = SpeechBrief.for_transcript(60_001)
    instruction = instruction_of(run(options).requests[0]["system"], options)
    rest = instruction
    for new in (CONCEPT_NEW, CITE_NEW):
        rest, count = re.subn(loose(new), "", rest)
        assert count == 1
    native = review.PROMPT
    for old in (CONCEPT_OLD, " ".join(NINE_OLD)):
        native, count = re.subn(loose(old), "", native)
        assert count == 1
    assert rest == native  # byte for byte
    collapsed = collapse(instruction)
    assert not [sentence for sentence in [CONCEPT_OLD, *NINE_OLD] if sentence in collapsed]
    assert all(sentence in collapsed for sentence in KEPT)
    # The native strings themselves are not changed by the route.
    assert digest(review.PROMPT) == "36dc79644dce7ddefffe69731b16fa28f37fad04987416181bf67ef18e00d654"
    assert all(sentence in collapse(review.PROMPT) for sentence in [CONCEPT_OLD, *NINE_OLD, *KEPT])


def test_the_parts_of_the_system_prompt_follow_in_order_and_the_retry_names_its_hint():
    options = SpeechBrief.for_transcript(60_001)
    instruction = instruction_of(run(options).requests[0]["system"], options)
    done = run(options, first_attempt_bad("output_limit"), agreement=True)
    ordinary, retry_ordinary, agreement, retry_agreement = done.requests
    assert ordinary["system"] == instruction + options.review_prompt
    assert retry_ordinary["system"] == instruction + options.review_prompt + "\n" + RETRY + OUTPUT_HINT
    assert agreement["system"] == instruction + review.AGREEMENT_REVIEW + options.review_prompt
    assert retry_agreement["system"] == (instruction + review.AGREEMENT_REVIEW + options.review_prompt
                                         + "\n" + RETRY + OUTPUT_HINT)
    assert {digest(request["schema"]) for request in done.requests} == {digest(options.review_schema)}


@pytest.mark.parametrize("name", [name for name in BAD if not name.startswith("unsupported_")])
def test_the_second_attempt_has_the_route_retry_and_no_quote_hint(name):
    options = SpeechBrief.for_transcript(60_001)
    done = run(options, first_attempt_bad(name))
    first, second = done.requests
    suffix = second["system"][len(first["system"]):]
    assert suffix.startswith("\n" + RETRY)
    assert not [word for word in NATIVE_RETRY_WORDS if word in suffix]
    hint = suffix[len("\n" + RETRY):]
    expected = {"output_limit": OUTPUT_HINT}.get(name, "")
    assert hint == expected
    rejected = [event for event_name, event in done.events if event_name == "TEXT_SOURCE_REVIEW_REJECTED"]
    # A copied quote cannot reach the quote checks: the schema refuses it first.
    check = {"quote_not_found": "shape", "quote_ambiguous": "shape"}.get(name, name)
    assert [event["check"] for event in rejected] == [check]


def test_a_speech_actor_not_in_the_cited_rows_is_dropped_and_the_window_accepted():
    """SPEC-077, part 6: the row-selector route follows the same rule as the native one."""
    options = SpeechBrief.for_transcript(60_001)
    done = run(options, first_attempt_bad("unsupported_actor"))
    assert [r["attempt"] for r in done.requests] == [1]  # no second attempt
    validated = [event for name, event in done.events if name == "TEXT_SOURCE_REVIEW_VALIDATED"]
    assert validated and validated[0]["omitted_optional_fields"] == 1
    assert not [event for name, event in done.events if name == "TEXT_SOURCE_REVIEW_REJECTED"]


# AC-4, rejections


def test_unknown_row_and_a_concept_outside_one_active_fragment_are_rejected_then_retried(monkeypatch):
    monkeypatch.setattr(review, "BATCH_TARGET", 100)  # two windows: r1, then r1 as context and r2
    options = SpeechBrief.for_transcript(60_001)

    def script(facts, rows):
        if facts["attempt"] != 1:
            return None
        if facts["window"] == 1:
            return BAD["unknown_row"]()
        return {**empty(), "concepts": [{"label": "Context", "evidence": [ref("r1", "@row")]}]}

    done = run(options, script)
    assert done.error is None
    names = [(event_name, event.get("check"), event.get("window"), event.get("attempt"))
             for event_name, event in done.events if event_name.startswith("TEXT_SOURCE_REVIEW_")
             and event_name != "TEXT_SOURCE_REVIEW_COMPLETE"]
    assert names == [
        ("TEXT_SOURCE_REVIEW_REJECTED", "unknown_row", 1, 1), ("TEXT_SOURCE_REVIEW_VALIDATED", None, 1, None),
        ("TEXT_SOURCE_REVIEW_REJECTED", "invalid_local_concept", 2, 1),
        ("TEXT_SOURCE_REVIEW_VALIDATED", None, 2, None)]


def test_a_concept_citing_rows_of_two_fragments_is_rejected(monkeypatch):
    options = SpeechBrief.for_transcript(60_001)
    done = run(options, first_attempt_bad("invalid_local_concept"))
    rejected = [event["check"] for name, event in done.events if name == "TEXT_SOURCE_REVIEW_REJECTED"]
    assert rejected == ["invalid_local_concept"]
    assert [name for name, _ in done.events if name == "TEXT_SOURCE_REVIEW_VALIDATED"] == [
        "TEXT_SOURCE_REVIEW_VALIDATED"]


def test_two_rejections_subdivide_the_window_and_then_withhold_as_before():
    options = SpeechBrief.for_transcript(60_001)

    def script(facts, rows):
        if (facts["first"], facts["last"]) in {(1, 2), (2, 2)}:
            return BAD["unknown_row"]()

    done = run(options, script)
    assert done.error is None
    names = [name for name, _ in done.events if name.startswith("TEXT_SOURCE_REVIEW_")]
    assert names.count("TEXT_SOURCE_REVIEW_SUBDIVIDED") == 1
    assert names.count("TEXT_SOURCE_REVIEW_WITHHELD") == 1
    complete, = [event for name, event in done.events if name == "TEXT_SOURCE_REVIEW_COMPLETE"]
    assert complete["unreviewed_passages"] == 1 and complete["reviewed_bytes"] == complete["eligible_bytes"]


# The request observer (SPEC-062): offline, with a fake transport and a stored note; no network.


def load_observer():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scenarios" / "speech_egress_audit.py"
    spec = importlib.util.spec_from_file_location("speech_egress_audit_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("size", [5_000, 60_001])
def test_the_observer_records_identifiers_and_digests_only_and_binds_the_model(tmp_path, monkeypatch, size):
    import sqlite3
    import subprocess
    from memory_os.speech.guide import _SPEECH_BASE

    first, second = "Ira: I will mail the sketches.", "Remi: I will test the wells."
    transcript = first + "\n" + second
    markdown = ("---\nkind: media\n---\n\n## Transcript\n\n"
                f"- [0:00:00.000](#speech-s1) {first}\n- [0:00:04.000](#speech-s2) {second}\n\n")
    item_sha = "a" * 64
    data = tmp_path / "data"
    (data / "mdfy-pipeline").mkdir(parents=True)
    with sqlite3.connect(data / "mdfy-pipeline" / "door.sqlite3") as con:
        con.execute("CREATE TABLE items (sha256 TEXT, note TEXT, source TEXT)")
        con.execute("INSERT INTO items VALUES (?, ?, ?)", (item_sha, json.dumps({"markdown": markdown}), "/x/blob"))
    report = tmp_path / "audit" / "report.json"
    report.parent.mkdir()
    for name, value in {"DATA_DIR": str(data), "SPEECH_ACCEPTANCE_AUDIT": str(report),
                        "MEMORY_OS_ALLOWED_SHA256": item_sha, "MEMORY_OS_ALLOWED_MODEL": "model-x",
                        "MEMORY_OS_SPEECH_TEXT_MODEL": "model-x", "MEMORY_OS_TEXT_MODEL": "model-x",
                        "MEMORY_OS_SPEECH_TEXT_ENDPOINT": "https://api.openai.com/v1"}.items():
        monkeypatch.setenv(name, value)
    answer = {"chapters": [], "overview": [{"id": "Zeta", "edit": "SECRET EDIT", "row": {
        "statement": "SECRET WORDS", "kind": None, "evidence": [ref("r2", "@row"), ref("x1", "@row")]}}],
        "outcomes": [{"id": "new", "edit": "add", "row": None}],
        "concepts": [{"label": "SECRET LABEL", "evidence": [ref("r1", "@row"), ref("g7", "@row")]}], "catalog": None}
    reply = {"content": json.dumps(answer)}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=json.dumps(reply).encode()))
    observer = load_observer()
    observer.install()
    options = SpeechBrief.for_transcript(size)
    schema = options.review_schema
    # The system prompts as the dispatcher sends them: the `_ask`-level prompt of the real review path, then
    # `_SPEECH_BASE` (the review prompt holds the action rule, so that is the whole suffix).
    scripted = run(options, first_attempt_bad("output_limit"))
    ordinary, retried = (request["system"] + _SPEECH_BASE for request in scripted.requests)
    draft = {"chapters": [{"id": "c1", "fragments": ["f1", "f2"]}], "overview": [], "outcomes": [],
             "local_concepts": {"f2": []}, "catalog": {}}
    lines = [{"id": "r1", "fragment": "f1", "text": first + "\n"}, {"id": "r2", "fragment": "f2", "text": second}, draft]
    user = "\n".join(json.dumps(line) for line in lines)

    def packet(system, model="model-x", endpoint="https://api.openai.com/v1"):
        return json.dumps({"endpoint": endpoint, "speech": {"endpoint": endpoint, "model": model}, "payload": {
            "model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"json_schema": {"schema": schema}}}})

    result = subprocess.run(["python", "model_transport.py"], input=packet(ordinary))
    assert json.loads(result.stdout) == reply  # the answer comes back unchanged
    subprocess.run(["python", "model_transport.py"], input=packet(retried))
    saved = json.loads(report.read_text())
    record, retry = saved["dispatches"]
    assert [r["seq"] for r in saved["dispatches"]] == [1, 2] and record["characters"] == len(user)
    assert record["shape"] == "review" and record["agreement"] == 0
    assert record["quote_form"] == ("selector" if size > 60_000 else "copied")
    assert (record["second_attempt"], retry["second_attempt"]) == (0, 1)
    assert record["system_sha256"] == digest_of(ordinary) and record["schema_sha256"] == digest(schema)
    assert retry["system_sha256"] == digest_of(retried) != record["system_sha256"]
    # The retry's prefix is the same pass's first attempt: only the retry span is removed, the suffix stays.
    assert record["prefix_sha256"] == record["system_sha256"] == retry["prefix_sha256"]
    assert record["rows"] == [["r1", "f1"], ["r2", "f2"]]
    assert record["draft"]["chapters"] == [["c1", ["f1", "f2"]]] and record["local_fragments"] == ["f2"]
    assert record["edits"] == [["overview", "?", "?", ["r2", "?"]], ["outcomes", "add", "new", []]]
    assert record["concepts"] == [["r1", "?"]] and record["catalog"] == 0
    assert saved["row_ranges"] == {"r1": [0, len(first) + 1], "r2": [len(first) + 1, len(transcript)]}
    assert saved["fragment_ranges"] == {"f1": [0, len(first)], "f2": [len(first) + 1, len(transcript) - 1]}
    assert saved["tiled"] == 1
    assert not [word for word in ("SECRET", "Zeta", "x1", "g7") if word in report.read_text()]
    assert saved["refused"] == 0
    for wrong in (packet(ordinary, model="other"), packet(ordinary, endpoint="https://example.invalid/v1")):
        with pytest.raises(RuntimeError):
            subprocess.run(["python", "model_transport.py"], input=wrong)
    assert json.loads(report.read_text())["refused"] == 2
    monkeypatch.setenv("MEMORY_OS_TEXT_MODEL", "model-y")
    with pytest.raises(RuntimeError):
        subprocess.run(["python", "model_transport.py"], input=packet(ordinary))


def test_the_observer_accepts_the_type_request_and_refuses_a_foreign_row(tmp_path, monkeypatch):
    import sqlite3
    import subprocess
    from memory_os.description import TYPE_SCHEMA
    from memory_os.speech.guide import _SPEECH_BASE
    from memory_os.text_type import type_rows, type_system, type_user

    first, second = "Ira: I will mail the sketches.", "Remi: I will test the wells."
    transcript = first + "\n" + second
    markdown = ("---\nkind: media\n---\n\n## Transcript\n\n"
                f"- [0:00:00.000](#speech-s1) {first}\n- [0:00:04.000](#speech-s2) {second}\n\n")
    item_sha = "b" * 64
    data = tmp_path / "data"
    (data / "mdfy-pipeline").mkdir(parents=True)
    with sqlite3.connect(data / "mdfy-pipeline" / "door.sqlite3") as con:
        con.execute("CREATE TABLE items (sha256 TEXT, note TEXT, source TEXT)")
        con.execute("INSERT INTO items VALUES (?, ?, ?)", (item_sha, json.dumps({"markdown": markdown}), "/x/blob"))
    report = tmp_path / "audit" / "report.json"
    report.parent.mkdir()
    for name, value in {"DATA_DIR": str(data), "SPEECH_ACCEPTANCE_AUDIT": str(report),
                        "MEMORY_OS_ALLOWED_SHA256": item_sha, "MEMORY_OS_ALLOWED_MODEL": "model-x",
                        "MEMORY_OS_SPEECH_TEXT_MODEL": "model-x", "MEMORY_OS_TEXT_MODEL": "model-x",
                        "MEMORY_OS_SPEECH_TEXT_ENDPOINT": "https://api.openai.com/v1"}.items():
        monkeypatch.setenv(name, value)
    reply = {"content": json.dumps({"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "other"})}
    sent = []

    def transport(*args, **kwargs):
        sent.append(kwargs["input"])
        return SimpleNamespace(stdout=json.dumps(reply).encode())

    monkeypatch.setattr(subprocess, "run", transport)
    observer = load_observer()
    observer.install()
    spans = [{"start_byte": 0, "end_byte": len(transcript.encode()), "eligible": True}]
    rows = type_rows(transcript, spans)
    system = type_system("speech", rows) + _SPEECH_BASE

    def packet(user):
        return json.dumps({"endpoint": "https://api.openai.com/v1",
                           "speech": {"endpoint": "https://api.openai.com/v1", "model": "model-x"}, "payload": {
            "model": "model-x", "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"json_schema": {"schema": TYPE_SCHEMA}}}})

    good = packet(type_user(rows))
    result = subprocess.run(["python", "model_transport.py"], input=good)
    assert json.loads(result.stdout) == reply and sent == [good]  # the packet reached the transport
    saved = json.loads(report.read_text())
    assert saved["dispatches"][0]["shape"] == "type" and saved["refused"] == 0
    assert saved["requests"]["type"]["calls"] == 1 and saved["discovery"] == 0
    assert observer.classify(TYPE_SCHEMA) == "type"
    for line in ({"id": "L1", "text": first, "fragment": "f1"}, {"id": "L1", "text": "words never said"},
                 {"id": "r1", "text": first}):
        before = json.loads(report.read_text())["refused"]
        with pytest.raises(RuntimeError):
            subprocess.run(["python", "model_transport.py"], input=packet(json.dumps(line)))
        assert json.loads(report.read_text())["refused"] == before + 1
    assert sent == [good]  # a refused request never reaches the transport


def digest_of(text):
    return hashlib.sha256(text.encode()).hexdigest()
