"""The answer's schema check: every refusal code, the resolution of types, classes and members, the export (SPEC-069, "The draft")."""

import json

import pytest

from kos_graph.extraction import draft
from kos_graph.extraction.draft import AnswerRejected, Context, validate
from kos_graph.extraction.registry_view import ModelView

from extraction_support import answer, date, link, obj, registry_base, value

CTX = Context(ModelView(registry_base()), frozenset({"K-0000", "K-0001"}), True)
NO_MEETING = Context(ModelView(registry_base()), frozenset({"K-0000"}), False)
Q = "Kamila asked Timur to send the plan."


def reason(raw, ctx=CTX):
    with pytest.raises(AnswerRejected) as caught:
        validate(raw, ctx)
    return caught.value.reason


def good():
    return [obj("a", "person", "Kamila", Q), obj("b", "Person", "Timur", Q, match="K-0001"),
            link("l", "assigned_to", "a", "b", Q)]


def test_a_valid_answer_is_accepted_with_keys_resolved():
    items = validate(answer(*good()), CTX)["items"]
    assert [i["type"] for i in items] == ["person", "person", "assigned_to"]
    assert items[1]["type_as_given"] == "Person"


def test_every_reason_of_the_closed_list_is_reachable():
    assert reason("not json") == "not_json"
    assert reason(b"\xff\xfe") == "not_json"
    assert reason("[]") == "not_an_object"
    assert reason('{"x": 1}') == "items_missing"
    assert reason(answer({"id": "a", "kind": "thing"})) == "unknown_kind"
    assert reason(answer({"id": "a"})) == "unknown_kind"
    bad = obj("a", "person", "K", Q)
    del bad["aliases"]
    assert reason(answer(bad)) == "field_missing"
    assert reason(answer({**obj("a", "person", "K", Q), "extra": 1})) == "field_unknown"
    assert reason(answer(obj("a", "person", 5, Q))) == "field_type"
    assert reason(answer({**obj("a", "person", "K", Q), "aliases": "x"})) == "field_type"
    assert reason(answer(date("d", "M-REC", "1 May", "sometime", Q))) == "field_type"
    assert reason(answer(obj("K-1", "person", "K", Q))) == "id_invalid"
    assert reason(answer(obj("M-2", "person", "K", Q))) == "id_invalid"
    assert reason(answer(obj("x" * 33, "person", "K", Q))) == "id_invalid"
    assert reason(answer(obj("a b", "person", "K", Q))) == "id_invalid"
    assert reason(answer(obj("a", "person", "K", Q), obj("a", "person", "T", Q))) == "id_repeated"
    assert reason(answer(obj("a", "spaceship", "K", Q))) == "unknown_type"
    assert reason(answer(obj("a", "person", "K", Q), value("v", "a", "mood", "x", Q))) == "unknown_class"
    assert reason(answer(obj("a", "task", "K", Q), value("v", "a", "state", "dancing", Q))) == "unknown_member"
    assert reason(answer(obj("a", "person", "K", Q, match="K-0099"))) == "unknown_reference"
    assert reason(answer(obj("a", "person", "K", Q, match="M-REC")), NO_MEETING) == "unknown_reference"
    assert reason(answer(obj("a", "person", "K", "x" * 401))) == "quote_too_long"
    many = [obj(f"i{n}", "person", f"P{n}", Q) for n in range(301)]
    assert reason(answer(*many)) == "too_many_items"
    assert set(draft.REASONS) == {"not_json", "not_an_object", "items_missing", "unknown_kind", "field_missing",
                                  "field_unknown", "field_type", "id_invalid", "id_repeated", "unknown_type",
                                  "unknown_class", "unknown_member", "unknown_reference", "quote_too_long",
                                  "too_many_items", "answer_truncated"}   # amendment 31: judged by `finish_reason`, not by the text


def test_three_hundred_items_are_allowed():
    many = [obj(f"i{n}", "person", f"P{n}", Q) for n in range(300)]
    assert len(validate(answer(*many), CTX)["items"]) == 300


def test_the_first_reason_is_the_first_of_the_list():
    # an unknown kind outranks a missing field and an unknown type, whatever their place in the answer
    first = obj("a", "spaceship", "K", Q)
    second = {"id": "b", "kind": "oops"}
    assert reason(answer(first, second)) == "unknown_kind"
    assert reason(answer(obj("a", "spaceship", "K", Q), obj("a", "person", "K", Q))) == "id_repeated"


def test_references_name_items_of_the_right_kind_or_a_given_label():
    ok = [obj("a", "person", "K", Q), value("v", "a", "role", "founder", Q), date("d", "v", "1 May", "starts", Q),
          date("m", "M-REC", "3 May", "holds_at", Q), link("l", "member_of", "K-0001", "M-REC", Q)]
    assert validate(answer(*ok), CTX)
    assert reason(answer(date("d", "ghost", "1 May", "starts", Q))) == "unknown_reference"
    assert reason(answer(obj("a", "person", "K", Q), link("l", "member_of", "a", "d", Q),
                         date("d", "a", "1 May", "starts", Q))) == "unknown_reference"     # a link ends at a date item
    assert reason(answer(obj("a", "person", "K", Q), obj("b", "person", "T", Q, candidate="a"))) == "unknown_reference"


def test_a_type_proposal_and_a_candidate_mark():
    items = [{"id": "p", "kind": "type_proposal", "parent": "Project", "name": "Course", "definition": "A taught series.",
              "quote": Q},
             obj("a", "project", "Course A", Q, candidate="p")]
    out = validate(answer(*items), CTX)["items"]
    assert out[0]["parent"] == "project" and out[0]["parent_kind"] == "object"
    link_parent = {"id": "q", "kind": "type_proposal", "parent": "Assigned to", "name": "Reviews", "definition": "d", "quote": Q}
    assert validate(answer(link_parent), CTX)["items"][0]["parent_kind"] == "link"
    assert reason(answer({**items[0], "parent": "Galaxy"})) == "unknown_type"


def test_value_classes_members_are_mapped_from_their_names():
    items = [obj("a", "task", "Plan", Q), value("v", "a", "State", "in progress", Q), value("w", "a", "Due date", "by 1 May", Q)]
    out = validate(answer(*items), CTX)["items"]
    assert out[1]["member"] == "state.in_progress" and out[1]["class"] == "state"
    assert out[2]["class"] == "due_date" and "member" not in out[2]
    assert reason(answer(obj("a", "task", "Plan", Q), value("v", "a", "date", "1 May", Q))) == "unknown_class"   # not the model's


def test_aliases_of_types_match_case_folded():
    assert validate(answer(obj("a", "PEOPLE", "K", Q)), CTX)["items"][0]["type"] == "person"


def test_export_to_draft_version_one_leaves_values_and_the_recorded_meeting_out():
    items = [
        {**obj("a", "person", "Kamila", Q, match="K-0001"), "quote_found": True, "unit": "fragment:1", "byte_range": [1, 5],
         "object_id": "OBJ-A"},
        {**obj("m", "meeting", "Call", Q, match="M-REC"), "quote_found": True},
        {**link("l", "participant_of", "a", "m", Q), "quote_found": True},
        {**link("l2", "member_of", "K-0001", "a", Q), "quote_found": True},
        {**value("v", "a", "role", "lead", Q), "quote_found": True},
        {**date("d", "m", "1 May", "holds_at", Q), "quote_found": True},
        {**date("d2", "a", "2 May", "starts", Q), "quote_found": True},
    ]
    d = draft.build_draft(run="r", extractor_version="1", registry_version="0.1", prompt_digest="-", content_id="sha256:a",
                          note_content_id="sha256:b", epoch=1, eligible_sha256="e", reference={},
                          labels={"K-0001": "OBJ-X"}, recorded_meeting=None, items=items, failures=[])
    out = draft.export_v1(d)
    assert out["draft_version"] == 1
    ids = [i["id"] for i in out["items"]]
    assert ids == ["a", "l2", "d2"]
    assert out["items"][0]["match"] == "OBJ-X" and out["items"][1]["from"] == "OBJ-X"
    assert json.loads(draft.canonical(d))["draft_version"] == 2


def test_the_date_kind_the_prompt_writes_as_holds_at_is_accepted_and_stored_as_the_key():
    out = validate(answer(obj("m", "meeting", "Call", Q, match="M-REC"), date("d", "m", "1 May", "holds at", Q)), CTX)["items"]
    assert out[1]["date_kind"] == "holds_at" and out[1]["date_kind_as_given"] == "holds at"
    assert reason(answer(date("d", "M-REC", "1 May", "whenever", Q))) == "field_type"


def test_export_leaves_out_objects_that_were_never_written_and_marks_resolution():
    items = [{**obj("a", "person", "Kamila", Q), "quote_found": True, "decision": "enriched", "layer": "rule", "object_id": "OBJ-A"},
             {**obj("b", "person", "Ghost", Q), "quote_found": False, "decision": "quote_not_found"},
             {**link("l", "member_of", "a", "b", Q), "quote_found": True}]
    d = draft.build_draft(run="r", extractor_version="1", registry_version="0.1", prompt_digest="-", content_id="sha256:a",
                          note_content_id="sha256:b", epoch=1, eligible_sha256="e", reference={}, labels={}, recorded_meeting=None,
                          items=items, failures=[])
    out = draft.export_v1(d, object_names={"person": "Person"}, owner_id="OBJ-A")["items"]
    assert [i["id"] for i in out] == ["a"]
    assert out[0]["resolved_to"] == "K-0000" and out[0]["merged_by"] == "rule" and out[0]["type"] == "Person"
