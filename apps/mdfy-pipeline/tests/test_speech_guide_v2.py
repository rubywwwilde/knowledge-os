"""The speech guide: typed summary points, caps, derived timecodes, writer and reader (guide version 5; the
earlier versions are read from the goldens)."""

import json
import re

import pytest

from memory_os.model_roles import ModelError
from memory_os.notes import split_note
from memory_os.speech.brief import SpeechBrief, caps, matched_kinds
from memory_os.speech.guide import describe
from memory_os.speech.guide_wire import read_note
from memory_os.speech.timeline import APPENDIX, SpeechWireError, read_base
from speech_guide_harness import (
    DIGEST, chapter, final_answer, make_item, outcome, roles, run,
)

LINE = "Fiction line {n} about the harbor."
PAD = " More fictional words about the quay and the tide." * 14


REQUIRED = ("every proposal", "every accepted or assigned follow-up", "A typed statement restates outcomes of that one kind only",
            "outcomes of different kinds go in separate statements", "name or role spoken in the source",
            "first-person promise gives no actor", "nobody accepts", "names no person or role",
            "never publish it as an action outcome", "work assigned to a named person or role",
            "an imperative addressed to them", '"X will", "X must"', '"X can", "X could"',
            "at most a proposal", "agreement", "proposal", "goal", "action", "open_question")


def heads(count):
    return [LINE.format(n=n) for n in range(count)]


def meeting(count=8, starts=None, pad=PAD, length=5_000):
    """Segments 30 s apart (so each is a passage of its own) unless `starts` says otherwise."""
    starts = starts or [n * 30_000 for n in range(count)]
    return [(start, start + length, head + pad) for start, head in zip(starts, heads(count), strict=True)]


def spans_of(markdown, row_id, field="statement"):
    """The `(segment ordinal, start, end)` spans a guide record binds to one field."""
    index = records(markdown)
    spans = {r[1]: tuple(r[2:]) for r in index if r[0] == "span"}
    row = next(r for r in index if r[0] == "guide" and r[1] == row_id)
    return [spans[i] for i in row[3][field]]


def standard(rows, texts, *, brief, outcomes=None, chapters=None):
    hs = heads(len(texts))
    chapters = chapters or [chapter(rows, hs, [0, 2, 4, 6])]
    made = [outcome(rows, hs, kind, statement, where, **fields) for kind, statement, where, fields in (outcomes or [])]
    return final_answer(rows, hs, chapters, brief, made)


def review_quote(user, head):
    """A review row ID and quote: the passage row of the review request that holds this sentence."""
    for line in user.splitlines():
        record = json.loads(line)
        if "text" in record and head in record["text"]:
            return {"row": record["id"], "quote": head}
    raise AssertionError("no review row holds the sentence")


def guide_text(markdown):
    return markdown.split("<!--mdfy-speech-guide-->\n\n")[1].split("<!--mdfy-speech-guide-end-->")[0]


def records(markdown):
    appendix = markdown.split(APPENDIX)[1]
    return [json.loads(line) for line in appendix[:-4].splitlines() if line.startswith("[")]


def counts(events, name):
    return next(facts for event, facts in events if event == name)


def described(monkeypatch, segments, plan, final, review=None):
    events = []
    state, reason, markdown, fake, wire = run(monkeypatch, segments, plan, final, review, trace=events)
    if state == "done":  # a successful description emits no failure event
        assert "MEDIA_BOUNDARY_FAILED" not in [event for event, _ in events]
    return state, reason, markdown, fake, wire, events


PLAN = [(0, [0, 1, 2, 3, 4, 5, 6, 7])]


def test_new_enriched_note_is_version_5_with_the_base_unchanged_and_typed_summary_points(monkeypatch):
    segments = meeting()
    hs = heads(8)

    def final(rows):
        return standard(rows, segments, brief=[
            ("We will build the new pier", [2, 6], "action"),
            ("A quay might be added", [4], "action"),  # no outcome of this kind covers it
            ("The harbor has a tide", [5], None),
        ], outcomes=[("action", "Build the pier", [2], {"actor": ("harbor", [3])}),
                     ("proposal", "Add a quay", [4], {})])

    state, reason, markdown, fake, wire, events = described(monkeypatch, segments, PLAN, final)
    assert (state, reason) == ("done", "described")
    header, body = split_note(markdown)
    base_header, base_body = split_note(wire)
    assert header["speech_guide_version"] == 5 and header["speech_timeline_version"] == 1
    assert all(header[key] == value for key, value in base_header.items())
    assert base_body.removesuffix("-->\n") in body and APPENDIX in body
    assert read_base(wire)[2][0].text == segments[0][2]

    guide = guide_text(markdown)
    rows = [line for line in guide.splitlines() if line.startswith("- ")]
    assert guide.startswith("## Contents\n\n") and "## Brief" not in guide and "## Outcomes" not in guide
    assert len(rows) == 1 and rows[0].startswith("- Harbor topic [0:00:00") and rows[0].endswith("<!--mdfy-speech-t1-->")
    points = header["summary_points"]
    assert [(p["id"], p.get("kind"), p["statement"]) for p in points] == [
        ("b1", "action", "We will build the new pier"), ("b2", None, "A quay might be added"),
        ("b3", None, "The harbor has a tide")]
    assert points[0]["anchors"] == ["speech-s3..speech-s3", "speech-s7..speech-s7"]
    index = records(markdown)
    assert [s[0] for s in spans_of(markdown, "b1")] == [3, 7]
    assert next(r for r in index if r[0] == "guide" and r[1] == "b1")[2] == "action"
    assert next(r for r in index if r[0] == "guide" and r[1] == "b2")[2] is None
    outcome_rows = [r for r in index if r[0] == "guide" and r[1].startswith("o")]
    assert [r[2] for r in outcome_rows] == ["action", "proposal"]
    assert header["outcomes"][0]["actor"] == "harbor" and header["outcomes"][0]["id"] == "o1"

    selected = counts(events, "SPEECH_REFERENCES_SELECTED")
    assert selected["typed_brief"] == 1 and selected["brief_kind_unmatched"] == 1
    assert selected["editorial"] == 0
    assert selected["rows"] == 6 and selected["shown"] == sum(
        row.count("](#speech-s") for row in guide.splitlines() if row.startswith("- "))
    assert selected["max_shown_row"] == 2 and selected["longest_shown_ms"] == 5_000
    assert counts(events, "SPEECH_GUIDE_VALIDATED")["guide_version"] == 5
    names = [event for event, _ in events]
    assert names.index("SPEECH_REFERENCES_SELECTED") < names.index("SPEECH_GUIDE_VALIDATED")
    # The note can be opened from its bytes alone.
    note = read_note(markdown, expected_digest=DIGEST)
    assert note.version == 5 and [row.kind for row in note.rows if row.row_id[0] == "b"] == ["action", None, None]


def test_the_index_keeps_every_span_of_every_field_though_only_three_are_shown(monkeypatch):
    # Segments 3 to 5 sit together (the heaviest passage); 1 and 8 are far apart, first and last.
    segments = meeting(8, starts=[0, 100_000, 200_000, 201_000, 202_000, 203_000, 300_000, 400_000], length=800)

    def final(rows):
        return standard(rows, segments, brief=[("A long account", [0, 1, 2, 3, 4, 5, 6, 7], None)])

    state, _, markdown, _, _, _ = described(monkeypatch, segments, PLAN, final)
    assert state == "done"
    anchors = split_note(markdown)[0]["summary_points"][0]["anchors"]
    assert anchors == ["speech-s1..speech-s1", "speech-s2..speech-s2", "speech-s3..speech-s6",
                       "speech-s7..speech-s7", "speech-s8..speech-s8"]
    index = records(markdown)
    statement = next(r for r in index if r[0] == "guide" and r[1] == "b1")[3]["statement"]
    assert len(statement) == 8
    assert sum(1 for r in index if r[0] == "span") == 8


@pytest.mark.parametrize(("review_kind", "review_edit", "expected_kind", "count"), [
    ("proposal", "replace", "proposal", 2),
    (None, "replace", None, 2),
    (None, "extend", "action", 2),
    ("proposal", "extend", "proposal", 2),
    (None, "remove", None, 1),
])
def test_review_replace_extend_and_remove_decide_the_kind(monkeypatch, review_kind, review_edit,
                                                          expected_kind, count):
    segments = meeting(8)
    hs = heads(8)

    def final(rows):
        return standard(rows, segments, brief=[("We will build the new pier", [2], "action"),
                                               ("The harbor has a tide", [5], None)],
                        outcomes=[("action", "Build the pier", [2], {}), ("proposal", "Add a quay", [4], {})])

    def review(user):
        row = None if review_edit == "remove" else {
            "statement": "Pier and quay", "evidence": [review_quote(user, hs[4])], "kind": review_kind}
        change = {"id": "s1", "edit": review_edit, "row": row}
        return {"chapters": [], "overview": [change], "outcomes": [], "concepts": [], "catalog": None}

    state, reason, markdown, _, _, events = described(monkeypatch, segments, PLAN, final, review)
    assert (state, reason) == ("done", "described")
    briefs = [r for r in records(markdown) if r[0] == "guide" and r[1].startswith("b")]
    assert len(briefs) == count
    if review_edit == "remove":
        assert [r[2] for r in briefs] == [None]  # the plain remark is what is left, as b1
    else:
        assert briefs[0][2] == expected_kind
        first = split_note(markdown)[0]["summary_points"][0]
        assert first.get("kind") == expected_kind and first["statement"] == "Pier and quay"
    # An extension of the action keeps its statement spans and still matches its outcome.
    assert counts(events, "SPEECH_REFERENCES_SELECTED")["brief_kind_unmatched"] == 0


def test_review_replace_to_a_kind_without_a_matching_outcome_is_dropped_and_counted(monkeypatch):
    segments = meeting(8)
    hs = heads(8)

    def final(rows):
        return standard(rows, segments, brief=[("We will build the new pier", [2], "action")],
                        outcomes=[("action", "Build the pier", [2], {})])

    def review(user):
        row = {"statement": "A quay", "evidence": [review_quote(user, hs[5])], "kind": "action"}
        return {"chapters": [], "overview": [{"id": "s1", "edit": "replace", "row": row}],
                "outcomes": [], "concepts": [], "catalog": None}

    state, _, markdown, _, _, events = described(monkeypatch, segments, PLAN, final, review)
    assert state == "done"
    assert counts(events, "SPEECH_REFERENCES_SELECTED")["brief_kind_unmatched"] == 1
    assert "kind" not in split_note(markdown)[0]["summary_points"][0]
    assert next(r for r in records(markdown) if r[0] == "guide" and r[1] == "b1")[2] is None


def test_review_add_takes_the_kind_of_the_review_row(monkeypatch):
    segments = meeting(8)
    hs = heads(8)

    def final(rows):
        return standard(rows, segments, brief=[("The harbor has a tide", [5], None)],
                        outcomes=[("proposal", "Add a quay", [4], {})])

    def review(user):
        row = {"statement": "A quay is proposed", "evidence": [review_quote(user, hs[4])], "kind": "proposal"}
        return {"chapters": [], "overview": [{"id": "new", "edit": "add", "row": row}],
                "outcomes": [], "concepts": [], "catalog": None}

    _, _, markdown, _, _, _ = described(monkeypatch, segments, PLAN, final, review)
    assert [r[2] for r in records(markdown) if r[0] == "guide" and r[1].startswith("b")] == [None, "proposal"]


def test_caps_follow_the_transcript_size_at_their_edges():
    assert [caps(b) for b in (0, 499, 500, 999, 1000, 1499, 9_999, 10_000, 11_499, 11_500, 12_000, 10**7)] == [
        (2, 2), (2, 2), (2, 3), (2, 3), (3, 4), (3, 4), (11, 21), (12, 22), (12, 24), (12, 24), (12, 24), (12, 24)]
    assert SpeechBrief.for_transcript(1000) == SpeechBrief(3, 4)


def test_native_schemas_are_not_changed_by_deriving_the_speech_ones():
    from memory_os.text_source_review import SCHEMA
    from memory_os.text_synthesis import EDITORIAL_SCHEMA, FINAL_SCHEMA

    options = SpeechBrief.for_transcript(5_000)
    for derived, native in ((options.final_schema, FINAL_SCHEMA), (options.editorial_schema, EDITORIAL_SCHEMA)):
        assert derived["properties"]["chapters"]["maxItems"] == 12
        overview = derived["properties"]["synthesis"]["properties"]["overview"]
        assert overview["maxItems"] == 7 and "kind" in overview["items"]["properties"]
        assert overview["items"]["required"][-1] == "kind"
        assert "kind" not in native["properties"]["synthesis"]["properties"]["overview"]["items"]["properties"]
    row = options.review_schema["properties"]["overview"]["items"]["properties"]["row"]["anyOf"][1]
    assert "kind" in row["properties"] and "kind" not in SCHEMA["properties"]["overview"]["items"][
        "properties"]["row"]["anyOf"][1]["properties"]


def test_requests_state_the_caps_and_the_kind_for_small_and_large_transcripts(monkeypatch):
    for count, pad, expected in ((6, "", (2, 2)), (24, PAD * 2, (12, 24))):
        segments = meeting(count, pad=pad)
        size = len("\n".join(text for _, _, text in segments).encode())
        assert caps(size) == expected

        def final(rows):
            return standard(rows, segments, brief=[("The harbor has a tide", [2], None)],
                            chapters=[chapter(rows, heads(count), [0, 2])])

        plan = [(0, [0, 2, 4])]
        state, _, _, fake, _, _ = described(monkeypatch, segments, plan, final)
        assert state == "done"
        final_request = next(r for r in fake.requests if "synthesis" in r[2]["properties"]
                             and "catalog" not in r[2]["properties"])
        system, _, schema = final_request
        node = schema["properties"]["synthesis"]["properties"]["overview"]
        assert (node["maxItems"], schema["properties"]["chapters"]["maxItems"]) == expected
        assert f"at most {expected[0]} Brief statements and {expected[1]} Contents chapters" in system
        assert "decision" in system and all(kind in system for kind in (
            "agreement", "proposal", "goal", "action", "open_question"))
        assert all(text in system for text in REQUIRED)
        review = next(r for r in fake.requests if "catalog" in r[2]["properties"])
        assert f"at most {expected[0]} Brief statements and {expected[1]} Contents chapters" in review[0]
        assert all(text in review[0] for text in REQUIRED)
        assert "kind" in review[2]["properties"]["overview"]["items"]["properties"]["row"]["anyOf"][1]["properties"]


@pytest.mark.parametrize("where", ["brief", "contents"])
def test_an_answer_over_a_cap_fails_invalid_and_keeps_the_base(monkeypatch, where):
    segments = meeting(6, pad="")  # 2 Brief and 2 Contents rows at most
    hs = heads(6)

    def final(rows):
        brief = [(f"Statement {n}", [2], None) for n in range(3 if where == "brief" else 1)]
        chapters = [chapter(rows, hs, [0, 2], f"Topic {n}") for n in range(3 if where == "contents" else 1)]
        return standard(rows, segments, brief=brief, chapters=chapters)

    state, reason, markdown, _, wire, events = described(monkeypatch, segments, [(0, [0, 2, 4])], final)
    assert (state, reason, markdown) == ("failed", "section_map_invalid", None)
    assert any(event == "TEXT_SYNTHESIS_REJECTED" for event, _ in events)
    assert any(event == "MEDIA_BOUNDARY_FAILED" and facts["reason"] == "section_map_invalid"
               for event, facts in events)
    assert read_base(wire)  # the stored base is untouched by construction: nothing was returned


@pytest.mark.parametrize("where", ["brief", "contents"])
def test_a_review_that_pushes_a_published_count_over_a_cap_fails_with_the_limit(monkeypatch, where):
    segments = meeting(6, pad="")
    hs = heads(6)

    def final(rows):
        return standard(rows, segments, brief=[("One", [2], None), ("Two", [4], None)],
                        chapters=[chapter(rows, hs, [0, 2], "A"), chapter(rows, hs, [4], "B")])

    def review(user):
        row = {"statement": "Three", "evidence": [review_quote(user, hs[0])], "kind": None}
        change = {"id": "new", "edit": "add", "row": row}
        if where == "contents":
            row = {"title": "C", "summary": "Third.", "evidence": [review_quote(user, hs[0])], "concepts": []}
            return {"chapters": [{"id": "new", "edit": "add", "row": row}], "overview": [], "outcomes": [],
                    "concepts": [], "catalog": None}
        return {"chapters": [], "overview": [change], "outcomes": [], "concepts": [], "catalog": None}

    state, reason, markdown, _, _, events = described(monkeypatch, segments, [(0, [0, 2, 4])], final, review)
    assert (state, reason, markdown) == ("failed", "section_map_limit", None)
    failed = [facts for event, facts in events if event == "MEDIA_BOUNDARY_FAILED"]
    assert failed == [{"stage": "speech_description_packaging", "reason": "section_map_limit",
                       "error_class": "SectionMapError"}]


def test_matched_kinds_needs_the_same_kind_segment_and_intersecting_half_open_range():
    outcomes = [("action", [(3, 10, 20)])]
    kept = lambda *rows: matched_kinds(list(rows), outcomes)  # noqa: E731
    assert kept(("action", [(3, 19, 30)])) == (["action"], 0)
    assert kept(("action", [(3, 20, 30)])) == ([None], 1)  # touching, not overlapping
    assert kept(("action", [(3, 0, 10)])) == ([None], 1)
    assert kept(("action", [(4, 10, 20)])) == ([None], 1)  # another segment
    assert kept(("proposal", [(3, 10, 20)])) == ([None], 1)  # another kind
    assert kept((None, [(3, 10, 20)])) == ([None], 0)
    assert matched_kinds([("action", [(3, 10, 20)])], []) == ([None], 1)


# The editorial request (a long transcript's final synthesis) also carries the kind and the caps.
from test_text_editorial import _answer, _record, _trace  # noqa: E402

from memory_os import text_synthesis  # noqa: E402
from memory_os.text_editorial import PROMPT as EDITORIAL_PROMPT  # noqa: E402
from memory_os.text_synthesis import EDITORIAL_SCHEMA, _editorial  # noqa: E402


class _Recording:
    def __init__(self, answer):
        self.answer = answer
        self.sent = []

    def _ask(self, prompt, user, schema, **facts):
        self.sent.append((prompt, schema))
        return self.answer


def _editorial_run(options, answer):
    model = _Recording(answer)
    order = {"fragment-1": 1, "fragment-2": 2}
    return model, _editorial([_record(1), _record(2)], model, _trace, order, 2, options)


def test_editorial_instruction_states_kinds_caps_and_the_actor_rule():
    text = SpeechBrief(5, 9).editorial_prompt
    assert "at most 5 Brief statements and 9 Contents chapters" in text
    assert all(part in text for part in REQUIRED)


def test_editorial_request_and_result_carry_the_kind_in_speech_mode_only():
    answer = _answer()
    answer["synthesis"]["overview"][0]["kind"] = "action"
    options = SpeechBrief.for_transcript(5_000)
    model, result = _editorial_run(options, answer)
    prompt, schema = model.sent[0]
    assert prompt == EDITORIAL_PROMPT + options.editorial_prompt and schema == options.editorial_schema
    assert result["synthesis"]["overview"][0]["kind"] == "action"
    assert schema["properties"]["synthesis"]["properties"]["overview"]["maxItems"] == 7

    model, result = _editorial_run(None, _answer())
    assert model.sent[0] == (EDITORIAL_PROMPT, EDITORIAL_SCHEMA)
    assert "kind" not in result["synthesis"]["overview"][0]


@pytest.mark.parametrize("excess", ["brief", "contents", "kind"])
def test_editorial_answer_over_a_cap_or_with_an_unknown_kind_is_invalid(excess):
    answer = _answer()
    answer["synthesis"]["overview"][0]["kind"] = "decision" if excess == "kind" else None
    if excess == "brief":
        answer["synthesis"]["overview"] *= 3
    if excess == "contents":
        answer["chapters"] *= 3
    with pytest.raises(ModelError, match="section_map_invalid"):
        _editorial_run(SpeechBrief(2, 2), answer)


def test_the_synthesis_says_whether_the_editorial_path_made_the_guide(monkeypatch):
    fragments = {"fragment-1": {"title": "A", "summary": "B"}, "fragment-2": {"title": "C", "summary": "D"}}
    seen = []
    shrunk = text_synthesis._Record(1, 2, "x", {}, {"chapters": [], "synthesis": {"overview": []}})
    monkeypatch.setattr(text_synthesis, "_groups", lambda records: [[record] for record in records])
    monkeypatch.setattr(text_synthesis, "_reduce_intermediate", lambda *args, **kwargs: [shrunk])
    monkeypatch.setattr(text_synthesis, "_editorial", lambda *args, **_: seen.append(args[-1]) or {"topic": "t"})

    class Models:
        roles = type("Roles", (), {"text": "speech-fixture"})()

    options = SpeechBrief(2, 2)
    assert text_synthesis._synthesize_text(fragments, Models(), _trace, options) == {
        "topic": "t", "enriched_by": "speech-fixture", "editorial": 1}
    assert seen == [options]
    assert text_synthesis._synthesize_text(fragments, Models(), _trace) == {
        "topic": "t", "enriched_by": "speech-fixture"}


def test_two_brief_items_that_become_identical_once_a_kind_is_dropped_publish_one_row(monkeypatch):
    segments = meeting(8)

    def final(rows):
        return standard(rows, segments, brief=[("Same words", [5], "action"), ("Same words", [5], None),
                                               ("Other words", [6], None)])

    state, _, markdown, _, _, events = described(monkeypatch, segments, PLAN, final)
    assert state == "done"
    selected = counts(events, "SPEECH_REFERENCES_SELECTED")
    assert (selected["duplicate_rows_dropped"], selected["brief_kind_unmatched"]) == (1, 1)
    assert [point["statement"] for point in split_note(markdown)[0]["summary_points"]] == ["Same words", "Other words"]
    assert [r[1] for r in records(markdown) if r[0] == "guide" and r[1].startswith("b")] == ["b1", "b2"]
    assert len(read_note(markdown).rows) == 3  # two Brief rows and one Contents row


def test_identical_contents_and_outcome_rows_are_dropped_too_and_counted(monkeypatch):
    segments = meeting(8)
    hs = heads(8)

    def final(rows):
        return standard(rows, segments, brief=[("A remark", [5], None), ("A remark", [5], None)],
                        chapters=[chapter(rows, hs, [0, 2], "Same topic"), chapter(rows, hs, [0, 2], "Same topic"),
                                  chapter(rows, hs, [4], "Other topic")],
                        outcomes=[("goal", "Reach it", [2], {}), ("goal", "Reach it", [2], {}),
                                  ("goal", "Reach it", [3], {})])

    state, _, markdown, _, _, events = described(monkeypatch, segments, PLAN, final)
    assert state == "done"
    assert counts(events, "SPEECH_REFERENCES_SELECTED")["duplicate_rows_dropped"] == 3
    ids = [r[1] for r in records(markdown) if r[0] == "guide"]
    assert ids == ["b1", "t1", "t2", "o1", "o2"]  # consecutive after the drops


def test_a_duplicate_is_dropped_before_the_caps_are_checked(monkeypatch):
    segments = meeting(6, pad="")  # at most 2 Brief rows
    hs = heads(6)

    def final(rows):
        return standard(rows, segments, brief=[("One", [2], None), ("Two", [4], None)],
                        chapters=[chapter(rows, hs, [0, 2])])

    def review(user):
        row = {"statement": "One", "evidence": [review_quote(user, hs[2])], "kind": None}
        return {"chapters": [], "overview": [{"id": "new", "edit": "add", "row": row}], "outcomes": [],
                "concepts": [], "catalog": None}

    state, reason, markdown, _, _, events = described(monkeypatch, segments, [(0, [0, 2, 4])], final, review)
    assert (state, reason) == ("done", "described")
    assert counts(events, "SPEECH_REFERENCES_SELECTED")["duplicate_rows_dropped"] == 1
    assert len(read_note(markdown).rows) == 3



def test_the_rule_on_what_a_task_is_reaches_every_request_of_a_speech_description_once(monkeypatch):
    from memory_os.model_roles import Role
    from memory_os.speech import guide
    from memory_os.speech.brief import ACTION_RULE

    seen = []
    monkeypatch.setattr(Role, "ask", lambda role, system, user, schema, timeout, speech=None, **_: seen.append(system))
    dispatch = guide._Dispatch(roles(), DIGEST)
    # A request without the Brief rules (discovery, intermediate) gets the rule from the dispatcher.
    dispatch.ask("native discovery prompt", "{}", {}, 1)
    # A final, editorial or review request already states it, so it is not repeated.
    dispatch.ask("native prompt" + SpeechBrief(3, 4).final_prompt, "{}", {}, 1)
    assert [system.count(ACTION_RULE) for system in seen] == [1, 1]
    assert all("A literal first-person promise can support an action" in system for system in seen)
