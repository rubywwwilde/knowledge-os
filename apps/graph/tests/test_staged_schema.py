"""The schema check of each pass of a staged run: its kinds and fields, ids and labels, the order of resolving a type, the
reasons SPEC-074 adds, proposals that name a registry type, and the keys of a proposed name (slice 2; AC-3, AC-17)."""

import tempfile
from pathlib import Path

import pytest

from kos_graph import registry
from kos_graph.extraction.draft import AnswerRejected, StageContext, name_index, validate_stage
from kos_graph.extraction.registry_view import ModelView
from kos_graph.inbox.keys import proposal_keys, same_keys

from extraction_support import registry_base
from helpers import work_ext
from staged_support import links, proposal, roots, subtype, subtypes
from extraction_support import link, obj, value, date

VIEW = ModelView(registry_base())
VIEW_MS = ModelView(registry.load_with_base([work_ext(Path(tempfile.mkdtemp()))]))     # Work has a hidden subtype: Milestone
LABELS = frozenset({"K-0000", "K-0001"})


def roots_ctx(view=VIEW, **more):
    return StageContext("roots", view, LABELS, False, **more)


def sub_ctx(objects=("a", "b"), **more):
    more.setdefault("names", name_index([("a", "Отчёт", None), ("b", "Площадка", None)]))
    return StageContext("subtypes", VIEW_MS, LABELS, False, root="work", objects=objects, **more)


def links_ctx(listed=("p1", "o1"), meeting=False, **more):
    return StageContext("links", VIEW, frozenset({*LABELS, *listed, "C-NOTE"}), meeting, **more)


def reason(answer, ctx):
    with pytest.raises(AnswerRejected) as caught:
        validate_stage(answer, ctx)
    return caught.value.reason


# ---- kinds and fields per pass

def test_each_pass_takes_its_own_kinds_and_another_kind_is_unknown():
    assert reason(roots(link("l", "member_of", "K-0000", "K-0001", "q")), roots_ctx()) == "unknown_kind"
    assert reason(roots(obj("o", "person", "A", "q")), links_ctx()) == "unknown_kind"
    assert reason(subtypes(obj("o", "person", "A", "q")), sub_ctx()) == "unknown_kind"
    assert reason(roots(value("v", "K-0000", "role", "boss", "q")), roots_ctx()) == "unknown_kind"


def test_the_roots_object_has_the_fields_of_specification_069_and_a_proposal_has_a_level():
    ok = validate_stage(roots(obj("o1", "Person", "Анна", "q", aliases=["А"]), proposal("t1", "root", "Концепт", "d", "q")),
                        roots_ctx())
    assert [i["type"] for i in ok["items"] if i["kind"] == "object"] == ["person"]
    assert reason(roots({"id": "t1", "kind": "type_proposal", "name": "N", "definition": "d", "quote": "q"}), roots_ctx()) \
        == "field_missing"
    assert reason(roots(proposal("t1", "root", "N", "d", "q", parent="Work")), roots_ctx()) == "field_unknown"
    assert reason(roots(proposal("t1", "subtype", "N", "d", "q")), roots_ctx()) == "level_invalid"
    assert reason(roots(proposal("t1", "link", "N", "d", "q")), roots_ctx()) == "level_invalid"
    assert reason(links(proposal("t1", "root", "N", "d", "q")), links_ctx()) == "level_invalid"
    assert reason(subtypes(proposal("t1", "root", "N", "d", "q", parent="Work")), sub_ctx()) == "level_invalid"


def test_a_subtypes_proposal_names_this_root_as_its_parent():
    good = proposal("t1", "subtype", "Площадка", "d", "q", parent="work")
    out = validate_stage(subtypes(subtype("s1", "a", "t1"), subtype("s2", "b", "Task"), good), sub_ctx())
    assert [i["parent"] for i in out["items"] if i["kind"] == "type_proposal"] == ["work"]
    assert reason(subtypes(subtype("s1", "a", "Task"), subtype("s2", "b", "Task"),
                           proposal("t1", "subtype", "N", "d", "q", parent="Person")), sub_ctx()) == "parent_invalid"


# ---- ids and labels

@pytest.mark.parametrize("ident", ["K-0001", "M-REC", "C-NOTE", "C-1", "bad id"])
def test_an_id_that_looks_like_a_label_is_invalid(ident):
    assert reason(roots(obj(ident, "person", "A", "q")), roots_ctx()) == "id_invalid"


def test_an_id_equal_to_a_label_listed_to_the_pass_is_repeated_and_so_is_a_repeat_in_the_answer():
    assert reason(links(link("p1", "member_of", "p1", "o1", "q")), links_ctx()) == "id_repeated"
    assert reason(subtypes(subtype("a", "a", "Task"), subtype("b", "b", "Task")), sub_ctx()) == "id_repeated"
    assert reason(roots(obj("o", "person", "A", "q"), obj("o", "person", "B", "q")), roots_ctx()) == "id_repeated"
    assert validate_stage(links(link("l1", "member_of", "p1", "o1", "q")), links_ctx())["items"][0]["type"] == "member_of"


# ---- resolving a type, in the order of the specification

def test_a_roots_type_is_a_pass_root_then_a_hidden_subtype_as_a_hint_then_x_y_then_a_type_made_by_code_then_a_proposal_then_an_open_entry():
    forms = {"рабочее место": ("entry", "P-0003"), "старый термин": ("type", "task"), "старая веха": ("type", "milestone")}
    ctx = roots_ctx(VIEW_MS, forms=forms)
    out = validate_stage(roots(
        obj("a", "PEOPLE", "A", "q"), obj("b", "project", "B", "q"), obj("c", "Content", "C", "q"),
        obj("d", "tp", "D", "q"), obj("e", "Рабочее место", "E", "q"), obj("f", "старый термин", "F", "q"),
        obj("g", "Milestone", "G", "q"), obj("h", "Work (Task)", "H", "q"), obj("i", "Thing (Person)", "I", "q"),
        obj("j", "Work (Milestone)", "J", "q"), obj("k", "System work", "K", "q"), obj("l", "старая веха", "L", "q"),
        proposal("tp", "root", "Идея", "d", "q")), ctx)["items"]
    by = {i["id"]: i for i in out if i["kind"] == "object"}
    assert (by["a"]["type"], by["a"]["root"]) == ("person", "person") and "hint" not in by["a"]
    assert (by["b"]["type"], by["b"]["root"]) == ("project", "project") and "hint" not in by["b"]        # a pass root, no hint
    assert by["c"]["reserved"] is True and by["c"]["type"] == "content" and by["c"]["root"] is None
    assert by["d"]["type"] is None and by["d"]["instance"] == {"level": "root", "proposal": "tp"}
    assert by["e"]["instance"] == {"level": "root", "entry": "P-0003"} and by["e"]["type"] is None
    assert (by["f"]["type"], by["f"]["root"]) == ("task", "task") and "hint" not in by["f"]          # a form merged into a pass root
    assert (by["g"]["type"], by["g"]["root"], by["g"]["hint"]) == ("work", "work", "milestone")       # a hidden subtype: its pass root
    assert (by["h"]["type"], by["h"]["type_as_given"]) == ("task", "Work (Task)")                    # `<X> (<Y>)` as `<Y>`
    assert by["i"]["type"] == "person"                                                              # `<X>` when `<Y>` is no type: here X unknown, Y a type
    assert (by["j"]["type"], by["j"]["hint"]) == ("work", "milestone")
    assert (by["k"]["type"], by["k"]["reserved"]) == ("system_work", True)                          # System work is made by code
    assert (by["l"]["type"], by["l"]["hint"]) == ("work", "milestone")                               # a form merged into a hidden subtype
    assert by["a"]["type_as_given"] == "PEOPLE"
    assert "dropped" not in by["a"]


def test_an_unknown_root_type_drops_that_item_only_and_the_answer_is_taken():
    out = validate_stage(roots(obj("o", "Unknown thing", "A", "q"), obj("p", "person", "B", "q"), obj("w", "Nothing (Nowhere)", "W", "q"), obj("x", "Work (Nothing)", "X", "q")),
                         roots_ctx())["items"]
    by = {i["id"]: i for i in out}
    assert by["o"]["dropped"] == "unknown_type" and by["w"]["dropped"] == "unknown_type" and "dropped" not in by["p"]
    assert by["x"]["type"] == "work" and "dropped" not in by["x"]                          # `<X>` when `<Y>` resolves to nothing


def test_a_subtypes_type_is_a_type_of_the_subtree_the_root_itself_a_proposal_or_an_open_entry_of_this_root():
    ctx = sub_ctx(forms={"сессия": ("entry", "P-0009")})
    out = validate_stage(subtypes(subtype("s1", "a", "task"), subtype("s2", "b", "Work"), proposal("t", "subtype", "N", "d", "q", parent="Work")),
                         ctx)["items"]
    assert [i["type"] for i in out if i["kind"] == "subtype"] == ["task", "work"]
    out = validate_stage(subtypes(subtype("s1", "a", "t"), subtype("s2", "b", "Сессия"), proposal("t", "subtype", "N", "d", "q", parent="Work")),
                         ctx)["items"]
    first, second = [i for i in out if i["kind"] == "subtype"]
    assert first["type"] is None and first["instance"] == {"level": "subtype", "proposal": "t"}
    assert second["instance"] == {"level": "subtype", "entry": "P-0009"}
    out = validate_stage(subtypes(subtype("s1", "a", "Person"), subtype("s2", "b", "Work (Milestone)")), sub_ctx())["items"]
    assert out[0]["dropped"] == "unknown_type" and out[1]["type"] == "milestone"             # one item dropped, `<X> (<Y>)` taken
    out = validate_stage(subtypes(subtype("s1", "a", "task"), subtype("s2", "b", "x")), sub_ctx(forms={"x": ("type", "person")}))["items"]
    assert "dropped" not in out[0] and out[1]["dropped"] == "unknown_type"


def test_a_second_subtype_item_for_an_object_is_dropped_and_a_missing_one_refuses_nothing():
    out = validate_stage(subtypes(subtype("s1", "a", "task")), sub_ctx())["items"]
    assert len(out) == 1 and "dropped" not in out[0]                                       # `b` has none: it keeps its pass root, no refusal
    out = validate_stage(subtypes(subtype("s1", "a", "task"), subtype("s2", "a", "project"), subtype("s3", "b", "task")), sub_ctx())["items"]
    assert [i.get("dropped") for i in out] == [None, "subtype_repeated", None]


def test_a_subtypes_object_resolves_by_its_name_or_drops_that_item_and_an_ambiguous_name_drops_too():
    out = validate_stage(subtypes(subtype("s1", "zz", "task"), subtype("s2", "Отчёт", "task"), subtype("s3", "площадка", "task")),
                         sub_ctx())["items"]
    assert out[0]["dropped"] == "unknown_reference"
    assert (out[1]["object"], out[1]["object_as_given"], out[1]["ref_by"]) == ("a", "Отчёт", "name")
    assert (out[2]["object"], out[2]["ref_by"]) == ("b", "name")
    twice = sub_ctx(names=name_index([("a", "Отчёт", None), ("b", "отчёт", None)]))
    assert validate_stage(subtypes(subtype("s1", "Отчёт", "task")), twice)["items"][0]["dropped"] == "unknown_reference"
    assert reason(subtypes(subtype("s1", "a", "task"), {"id": "s2", "kind": "subtype", "object": "b"}), sub_ctx()) == "field_missing"


def test_a_links_type_is_any_class_a_proposal_or_an_open_entry_and_about_is_a_listed_label_or_an_item_of_the_answer():
    ctx = links_ctx(forms={"дружит с": ("entry", "P-0004")})
    out = validate_stage(links(
        link("l1", "Member of", "p1", "o1", "q"), link("l2", "records", "C-NOTE", "K-0001", "q"), link("l3", "t", "p1", "o1", "q"),
        link("l4", "дружит с", "K-0001", "o1", "q"), value("v1", "p1", "role", "boss", "q"),
        date("d1", "l1", "3 ноября", "holds at", "q"), date("d2", "v1", "до 5", "ends", "q"),
        proposal("t", "link", "Новая связь", "d", "q")), ctx)["items"]
    by = {i["id"]: i for i in out}
    assert by["l1"]["type"] == "member_of" and by["l2"]["type"] == "records"
    assert by["l3"]["type"] is None and by["l3"]["instance"] == {"level": "link", "proposal": "t"}
    assert by["l4"]["instance"] == {"level": "link", "entry": "P-0004"} and by["d1"]["date_kind"] == "holds_at"
    one = lambda *items: {i["id"]: i for i in validate_stage(links(*items), ctx)["items"]}      # noqa: E731
    assert one(link("l1", "Nonsense", "p1", "o1", "q"))["l1"]["dropped"] == "unknown_type"      # one item dropped, not the answer
    assert one(link("l1", "member_of", "zz", "o1", "q"))["l1"]["dropped"] == "unknown_reference"
    assert one(link("l1", "member_of", "p1", "M-REC", "q"))["l1"]["dropped"] == "unknown_reference"     # no meeting recorded
    assert "dropped" not in validate_stage(links(link("l1", "member_of", "p1", "M-REC", "q")), links_ctx(meeting=True))["items"][0]
    both = one(link("l1", "member_of", "p1", "o1", "q"), date("d", "zz", "x", "ends", "q"), link("l2", "member_of", "zz", "o1", "q"),
               date("d2", "l2", "x", "ends", "q"), value("v9", "zz", "role", "boss", "q"), date("d3", "v9", "x", "ends", "q"))
    assert "dropped" not in both["l1"] and both["d"]["dropped"] == "unknown_reference"
    assert both["l2"]["dropped"] == "unknown_reference" and both["d2"]["dropped"] == "unknown_reference"     # the dates about it go too
    assert both["v9"]["dropped"] == "unknown_reference" and both["d3"]["dropped"] == "unknown_reference"
    assert reason(links(value("v", "p1", "nonsense", "x", "q")), ctx) == "unknown_class"
    assert reason(links(value("v", "p1", "state", "weird", "q")), ctx) == "unknown_member"


def test_the_roots_match_is_new_a_candidate_label_or_the_recorded_meeting():
    assert validate_stage(roots(obj("o", "person", "A", "q", match="K-0001")), roots_ctx())
    assert reason(roots(obj("o", "person", "A", "q", match="K-0042")), roots_ctx()) == "unknown_reference"
    assert reason(roots(obj("o", "person", "A", "q", match="M-REC")), roots_ctx()) == "unknown_reference"
    assert validate_stage(roots(obj("o", "work", "A", "q", match="M-REC")), StageContext("roots", VIEW, LABELS, True))


def test_the_first_reason_in_the_order_of_the_checks_is_the_one_given():
    assert reason("not json", roots_ctx()) == "not_json" and reason("[]", roots_ctx()) == "not_an_object"
    assert reason("{}", roots_ctx()) == "items_missing" and reason('{"items": 5}', roots_ctx()) == "field_type"
    assert reason('{"items": [], "x": 1}', roots_ctx()) == "field_unknown"
    long_quote = "x" * 401
    assert reason(roots(obj("o", "person", "A", long_quote)), roots_ctx()) == "quote_too_long"
    assert reason(roots(*[obj(f"o{i}", "person", "A", "q") for i in range(301)]), roots_ctx()) == "too_many_items"


# ---- a proposal that names a registry type

def test_a_proposal_whose_keys_equal_a_registry_types_name_or_alias_is_resolved_to_it():
    ctx = roots_ctx()
    out = validate_stage(roots(obj("o", "t1", "Омар", "q"), obj("w", "t2", "Дело", "q"), proposal("t1", "root", "People", "d", "q"),
                               proposal("t2", "root", "task", "d", "q"), proposal("t3", "root", "Идея", "d", "q")), ctx)["items"]
    by = {i["id"]: i for i in out}
    assert by["t1"]["existing"] == "person" and by["t2"]["existing"] == "task" and by["t3"]["existing"] is None
    assert (by["o"]["type"], by["o"]["via_proposal"]) == ("person", "t1")
    assert (by["w"]["type"], by["w"]["root"]) == ("task", "task") and "hint" not in by["w"]          # a pass root
    out = validate_stage(links(link("l", "t", "p1", "o1", "q"), proposal("t", "link", "member of", "d", "q")), links_ctx())["items"]
    assert out[0]["type"] == "member_of" and out[1]["existing"] == "member_of"
    out = validate_stage(subtypes(subtype("s1", "a", "t"), subtype("s2", "b", "task"), proposal("t", "subtype", "Project", "d", "q", parent="Work")),
                         sub_ctx())["items"]
    assert out[0]["type"] == "project" and out[2]["existing"] == "project"


def test_the_keys_of_a_proposed_name_meet_across_case_number_script_and_inflection():
    assert same_keys(proposal_keys("Concepts"), proposal_keys("concept"))
    assert same_keys(proposal_keys("Понятия"), proposal_keys("понятие"))
    assert same_keys(proposal_keys("Idea"), proposal_keys("IDEAS"))
    assert not same_keys(proposal_keys("Idea"), proposal_keys("Bus"))
    assert proposal_keys("Gas")[1] == "gas"                                       # a final s is kept on a word of 3 letters
    assert proposal_keys("")[0] == "" and not same_keys(proposal_keys(""), proposal_keys(""))
    assert proposal_keys("Новые понятия")[2] == " ".join(sorted(proposal_keys("понятия новые")[2].split()))
