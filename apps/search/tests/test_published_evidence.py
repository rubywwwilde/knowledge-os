"""Exercise the graph writer and the search reader against one invented store."""

import hashlib
from pathlib import Path
import sys

import pytest

from graph_fixture import read_all, search_result
from kos_search.answer import budget, passages_of
from kos_search.cut import Cut, Meta, Unit
from kos_search.graph import GraphReader, _Run
from kos_search.store import Index


@pytest.fixture
def publish(tmp_path):
    graph = Path(__file__).resolve().parents[2] / "graph"
    sys.path[:0] = [str(graph / "src"), str(graph / "tests")]
    try:
        from helpers import Env
        from kos_graph.extraction.index import ObjectIndex
        from test_claim_evidence import CID1, extract
    finally:
        del sys.path[:2]
    env = Env(tmp_path)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Test Owner", [], run=None, owner=True)
    idx = Index(tmp_path / "idx").open()

    def run(words, **kwargs):
        record, source, body = extract(env, words, **kwargs)
        digest = "sha256:" + hashlib.sha256(body).hexdigest()
        width = len(words.encode())
        start = len(source) - width

        def read(*, epoch=1, holders=("other", "F"), note=digest, offset=0):
            u = Unit("test-f1", "fragment", 5, 5 + width, anchor="f1", source_start=start + offset,
                     source_end=len(source) + offset, text=words, ordinal=0)
            idx.replace_note(CID1, note, epoch, len(source), Cut("harness", None, Meta(kind="text"), [u], []))
            idx.put_holders([(CID1, list(holders), False)])
            p, _ = budget(passages_of(search_result(idx, CID1), False)[0], idx)
            reader = GraphReader(str(tmp_path / "store"))
            return read_all(reader, "test", "Nora Submit report", p, idx, {}, False).public()

        return record, read

    yield run
    idx.close()
    env.store.close()


def test_join_after_restart_is_bound_to_the_writer_and_rendering(publish):
    record, read = publish("Nora will submit report by 15 May.", written="15 May")
    for _ in range(2):
        out = read()
        facts = {f["relation"]: f for f in out["facts"]}
        assert set(facts) == {"due_date", "assigned_to"}, out
        assert facts["due_date"]["value"] == "15 May" and facts["due_date"]["validFrom"] is None
        for f in facts.values():
            stored = next(row for row in record["facts"] if row["key"] == f["assertion"])
            assert f["verified"] and stored["evidence"] == f["evidence"]
            assert f["evidence"]["fileId"] == "F"
    for changed in [{"epoch": 2}, {"holders": ["other"]}, {"note": "sha256:" + "b" * 64}, {"offset": 4}]:
        assert read(**changed)["facts"] == []


def test_review_only_while_the_same_passage_is_visible(publish):
    record, read = publish("Evan will submit report.", actor="Nora")      # the model's doer is not named in the quote: kept and marked
    assert record["review"]
    for _ in range(2):
        out = read()
        assert out["facts"] and all("doer_not_named" in f["marks"] for f in out["facts"] if f["relation"] == "assigned_to")
        assert out["review"] == [{**item, "passage": 1} for item in record["review"]]
    assert not read(epoch=2).get("review")


def test_a_writing_with_no_day_beside_the_day_of_its_note_is_not_said_to_be_replaced(publish):
    _, read = publish("Nora will submit report by Friday, 4 December.", written="4 December", also=["Friday"], header="30 November 2025")
    due = {f["asWritten"] or f["value"]: f for f in read()["facts"] if f["relation"] == "due_date"}
    assert {written: f["current"] for written, f in due.items()} == {"4 December": True, "Friday": True}
    assert due["Friday"]["marks"] == ["date_unresolved"] and [a["asWritten"] for a in due["Friday"]["alternatives"]] == ["4 December", "Friday"]


def test_the_weekday_of_a_deadline_moved_in_the_same_note_is_not_current(publish):
    moved = {"change": "moved", "previous_as_written": "4 December", "modality": "decided"}
    _, read = publish("The deadline of Nora to submit report was moved from Friday, 4 December to 11 December.", written="4 December",
                      also=["Friday", ("11 December", moved)], header="10 November 2025")
    due = {f["asWritten"] or f["value"]: f["current"] for f in read()["facts"] if f["relation"] == "due_date"}
    assert due == {"4 December": False, "Friday": False, "11 December": True}


def test_a_statement_is_never_removed_for_a_wrong_citation_or_an_inferred_year_but_marked(publish):
    from kos_search.answer import check

    _, read = publish("Nora will submit report by 15 May.", written="15 May", header="1 April 2030")
    evidence = {f["n"]: f for f in read()["facts"]}
    facts = {n: f["passage"] for n, f in evidence.items()}
    assert len(facts) == 2
    inferred = next(d for f in evidence.values() for d in f["evidence"]["dates"] if d["inferred"])
    year = inferred["resolved"][:4]
    passages = [{"n": 1, "text": "Nora will submit report by 15 May.", "context": ""},
                {"n": 2, "text": "Nora was there.", "context": ""}]
    supported = {"text": "Nora will submit the report by 15 May.", "cites": [1], "facts": list(facts)}
    parsed = {"answerable": True, "missing": "", "statements": [
        {**supported, "cites": [2]}, supported, {**supported, "text": f"Expected on 15 May {int(year) + 1}."},
        {**supported, "text": f"Expected on 15 May {year}."}]}
    checked = check(parsed, passages, "When is the report due?", facts, evidence=evidence)
    assert checked["state"] == "answered" and checked["removedTotal"] == 0 and len(checked["kept"]) == 4
    first, second, wrong_year, inferred_year = checked["kept"]
    assert first["cites"] == [2, 1] and "recited" in first["marks"] and "year_inferred" not in first["marks"]
    assert second["marks"] == []
    assert wrong_year["marks"] == ["number_not_in_cited"] and "yearQualifier" not in wrong_year
    assert inferred_year["marks"] == ["year_inferred"] and inferred_year["yearQualifier"] == {
        "written": "15 May", "year": int(year), "basis": inferred["rule"]}


def test_a_year_written_in_the_cited_line_is_not_inferred_and_a_year_never_makes_a_number_miss_when_inferred():
    from kos_search.answer import check

    line = "Nora will submit report by 15 May 2030."
    evidence = {1: {"passage": 1, "evidence": {"dates": [{"written": "15 May", "inferred": True, "rule": "document_date"}]}}}
    passages = [{"n": 1, "text": line + "\nOther line.", "context": ""}]
    parsed = {"answerable": True, "missing": "", "statements": [
        {"text": "Due 15 May 2030.", "cites": [1], "facts": []}, {"text": "Due 15 May 2031.", "cites": [1], "facts": []}]}
    got = check(parsed, passages, "When?", {1: 1}, evidence=evidence)
    assert got["kept"][0]["marks"] == []
    assert got["kept"][1]["marks"] == ["year_inferred"] and got["kept"][1]["yearQualifier"]["year"] == 2031


def test_every_inferred_year_of_a_statement_is_carried_and_none_is_a_number_miss():
    from kos_search.answer import check

    dates = [{"written": "15 May", "inferred": True, "rule": "document_date"}, {"written": "3 June", "inferred": True, "rule": "modified_time_weak"}]
    evidence = {1: {"passage": 1, "evidence": {"dates": dates}}}
    passages = [{"n": 1, "text": "Report by 15 May. Review on 3 June.", "context": ""}]
    parsed = {"answerable": True, "missing": "", "statements": [
        {"text": "Report by 15 May 2031 and review on 3 June 2032.", "cites": [1], "facts": []}]}
    got = check(parsed, passages, "When?", {1: 1}, evidence=evidence)
    (item,) = got["kept"]
    assert item["marks"] == ["year_inferred"]
    assert [(q["written"], q["year"], q["basis"]) for q in item["yearQualifiers"]] == [
        ("15 May", 2031, "document_date"), ("3 June", 2032, "modified_time_weak")]
    assert item["yearQualifier"] == item["yearQualifiers"][0]


def test_only_a_reproducible_total_has_a_calculation():
    from kos_search.claim_evidence import calculations

    answer = [{"id": "s1", "text": "They have 53 crates.", "cites": [1, 2]}]
    assert calculations(answer, {1: "18 crates", 2: "35 crates", 3: "7 crates"}) == [
        {"statement": "s1", "operation": "+", "result": "53 crates",
         "operands": [{"passage": 1, "value": "18"}, {"passage": 2, "value": "35"}]}]
    assert not calculations(answer, {1: "53 crates", 2: "35 crates"})
    assert not calculations(answer, {1: "18 tons", 2: "35 crates"})


def test_model_verdict_does_not_settle_a_disputed_date_and_matching_is_by_digits():
    from kos_search.claim_evidence import qualify_dates
    from kos_search.graph import GraphOutcome

    words = "Ника подготовит смету до 16 июля."
    other = "Вика подаст заявку до 16 июля."
    ev = {"start": 0, "end": 60, "wording": words}
    graph = GraphOutcome(facts=[
        {"n": 1, "passage": 1, "verified": True, "evidence": ev},
        {"n": 2, "passage": 1, "verified": True, "evidence": {"start": 61, "end": 121, "wording": other}}],
        review=[{"reason": "date_conflict", "passage": 1, "alternatives": ["16 июля", "18 июля", "в июле"], "evidence": ev}])
    statements = [{"text": text, "check": "supported", "cites": [n], "facts": facts}
                  for text, n, facts in [(words, 1, [1]), (words.replace("16", "18"), 1, []),
                                         ("Ника подготовит смету.", 1, [1]), (other, 1, [2]),
                                         (words, 2, []), ("Подготовит 116 июля.", 1, []),
                                         ("Nika prepares the estimate by 18.07.", 1, []), ("Ника подготовит смету в июле.", 1, [])]]
    qualify_dates(statements, graph)
    assert statements[0]["text"] == words and statements[0]["facts"] == [1]
    for s in [*statements[:2], statements[6]]:
        assert s["check"] == "unresolved"
        assert s["qualifier"] == {"reason": "date_conflict", "alternatives": ["16 июля", "18 июля", "в июле"], "passages": [1]}
    assert all(s["check"] == "supported" and "qualifier" not in s for s in [*statements[2:6], statements[7]])



def test_a_year_in_another_line_of_the_passage_does_not_make_the_year_written_on_the_dates_line():
    from kos_search.answer import check

    evidence = {1: {"passage": 1, "evidence": {"dates": [{"written": "20 February", "inferred": True, "rule": "document_date"}]}}}
    passages = [{"n": 1, "text": "Date: 4 March 2031\nThe pump report is due by 20 February.\nOther line.", "context": ""}]
    parsed = {"answerable": True, "missing": "", "statements": [
        {"text": "The pump report is due by 20 February 2031.", "cites": [1], "facts": []}]}
    (item,) = check(parsed, passages, "When?", {1: 1}, evidence=evidence)["kept"]
    assert item["marks"] == ["year_inferred"] and item["yearQualifier"]["year"] == 2031


def test_a_year_that_belongs_to_another_date_on_the_same_line_does_not_make_this_dates_year_written():
    from kos_search.answer import check

    evidence = {1: {"passage": 1, "evidence": {"dates": [{"written": "20 Zorn", "inferred": True, "rule": "document_date"}]}}}
    passages = [{"n": 1, "text": "Pumps by 20 Zorn, review on 3 Brim 2031.", "context": ""}]
    parsed = {"answerable": True, "missing": "", "statements": [
        {"text": "Pumps by 20 Zorn 2031.", "cites": [1], "facts": []}]}
    (item,) = check(parsed, passages, "When?", {1: 1}, evidence=evidence)["kept"]
    assert item["marks"] == ["year_inferred"] and item["yearQualifier"]["year"] == 2031
    own = [{"n": 1, "text": "Pumps by 2031 20 Zorn, review on 3 Brim.", "context": ""}]
    (item,) = check(parsed, own, "When?", {1: 1}, evidence=evidence)["kept"]
    assert item["marks"] == [] and "yearQualifier" not in item


def test_a_review_entry_of_an_unsure_identity_reaches_the_facts_it_covers_as_a_mark():
    reader = _Run.__new__(_Run)
    reader.conflicts = {}
    span = {"contentId": "sha256:c", "unit": "fragment:1", "start": 10, "end": 30}
    reader.out = type("Out", (), {"review": [{"reason": "identity_uncertain", "alternatives": ["same_person", "different_people"],
                                              "evidence": span, "passage": 1}]})()

    def fact(start, end, marks=()):
        return {"key": "k", "evidence": {"contentId": "sha256:c", "unit": "fragment:1", "start": start, "end": end, "marks": list(marks)}}

    assert reader.marks_of(fact(20, 40)) == ["identity_unresolved"]                 # overlaps the unsure item's own span
    assert reader.marks_of(fact(30, 40)) == [] and reader.marks_of(fact(0, 10)) == []        # touches only
    assert reader.marks_of(fact(20, 40, ["identity_unresolved"])) == ["identity_unresolved"]
    assert "identity_unresolved" not in reader.marks_of({"key": "k", "evidence": {**fact(0, 5)["evidence"], "unit": "fragment:2"}})


def test_a_review_entry_that_names_its_object_marks_only_a_fact_that_has_that_end():
    reader = _Run.__new__(_Run)
    reader.conflicts = {}
    span = {"contentId": "sha256:c", "unit": "fragment:1", "start": 10, "end": 30, "objects": ["L-1"]}
    reader.out = type("Out", (), {"review": [{"reason": "identity_uncertain", "alternatives": [], "evidence": span, "passage": 1}]})()
    ev = {"contentId": "sha256:c", "unit": "fragment:1", "start": 20, "end": 40, "marks": []}
    assert reader.marks_of({"key": "k", "subject": "L-9", "value_kind": "object", "value": "L-1", "evidence": ev}) == ["identity_unresolved"]
    assert reader.marks_of({"key": "k", "subject": "L-9", "value_kind": "object", "value": "L-8", "evidence": ev}) == []
    assert reader.marks_of({"key": "k", "subject": "L-9", "value_kind": "text", "value": "L-1", "evidence": ev}) == []


# -- SPEC-326 A1: a due date that names no single day is compared by components only ----------------------------------------------------

def _dates(*values):
    """A reader over due-date values of one subject: `("day", "2031-05-16")` or `("unresolved", "Friday", reading_or_None)`."""
    import types
    assertions = []
    for n, spec in enumerate(values):
        base = {"kind": "value", "subject": "S", "relation": "due_date", "key": f"k{n}", "content_id": f"c{n}"}
        if spec[0] == "day":
            assertions.append({**base, "value_kind": "date", "value": spec[1]})
        else:
            assertions.append({**base, "value_kind": "text", "value": spec[1],
                               "evidence": {"marks": ["date_unresolved"], "asWritten": spec[1], "reading": spec[2]}})
    reader = _Run.__new__(_Run)
    reader.loaded = types.SimpleNamespace(assertions=assertions, objects={"S": {}}, trashed=set())
    reader.conflict_visible = lambda a: True
    return reader


def test_an_unresolved_due_date_with_no_reading_beside_a_day_is_no_conflict_and_lists_both_without_picking():
    reader = _dates(("day", "2031-05-16"), ("unresolved", "Friday", None))
    assert reader.date_conflicts() == {}
    assert [a["asWritten"] for a in reader.unresolved_alternatives["k1"]] == ["2031-05-16", "Friday"]
    assert "k0" not in reader.unresolved_alternatives


def test_an_unresolved_due_date_whose_reading_agrees_on_every_component_is_no_conflict():
    reader = _dates(("day", "2031-05-16"), ("unresolved", "May 2031", {"year": 2031, "month": 5, "day": None}))
    assert reader.date_conflicts() == {} and "k1" in reader.unresolved_alternatives


def test_an_unresolved_due_date_whose_reading_differs_in_one_component_is_a_conflict_for_both():
    reader = _dates(("day", "2031-05-16"), ("unresolved", "June 2031", {"year": 2031, "month": 6, "day": None}))
    found = reader.date_conflicts()
    assert set(found) == {"k0", "k1"} and len(found["k0"]) == 2 and not reader.unresolved_alternatives


def test_two_unresolved_values_conflict_only_by_a_component_both_hold():
    differ = _dates(("unresolved", "May 2031", {"year": 2031, "month": 5, "day": None}),
                    ("unresolved", "June 2031", {"year": 2031, "month": 6, "day": None}))
    assert set(differ.date_conflicts()) == {"k0", "k1"}
    apart = _dates(("unresolved", "May 2031", {"year": 2031, "month": 5, "day": None}), ("unresolved", "Friday", None))
    assert apart.date_conflicts() == {} and set(apart.unresolved_alternatives) == {"k0", "k1"}


def test_a_single_unresolved_due_date_shows_alone_with_its_mark_and_no_alternatives():
    reader = _dates(("unresolved", "Friday", None))
    assert reader.date_conflicts() == {} and reader.unresolved_alternatives == {}


def test_a_value_that_is_no_date_is_no_alternative_of_another_though_a_date_of_each_was_left_out():
    reader = _dates(("unresolved", "cook", None), ("unresolved", "head of the Alder team", None))
    for a, words in zip(reader.loaded.assertions, ("since the fair", "since spring")):
        a["relation"], a["evidence"]["asWritten"] = "role", words
    assert reader.date_conflicts() == {} and reader.unresolved_alternatives == {}
    meeting = _dates(("unresolved", "17 January", {"year": None, "month": 1, "day": 17}), ("day", "2031-01-18"))
    for a in meeting.loaded.assertions:
        a["relation"] = "date"
    assert set(meeting.date_conflicts()) == {"k0", "k1"}               # a meeting's date is one: it still takes part


def test_a_fact_with_the_unresolved_mark_carries_its_reading_and_alternatives_and_the_writer_is_told_the_rule():
    from kos_search.answer import PROMPT_LINKS
    reader = _dates(("day", "2031-05-16"), ("unresolved", "Friday", None))
    reader.date_conflicts()
    reader.out = type("Out", (), {"review": []})()
    reader.conflicts = {}
    fact = reader.loaded.assertions[1]
    fields = reader.display_fields(fact)
    assert fields["marks"] == ["date_unresolved"] and fields["reading"] is None and len(fields["alternatives"]) == 2
    assert "reading" not in reader.display_fields(reader.loaded.assertions[0])
    assert "`date_unresolved`" in PROMPT_LINKS and "pick none" in PROMPT_LINKS


def test_a_grouping_found_only_by_its_groups_counts_as_them_for_the_year_qualifier_and_the_conflict():
    from kos_search.answer import check

    evidence = {1: {"passage": 1, "evidence": {"dates": [{"written": "5 May", "inferred": True, "year": 2027, "rule": "modified_time_weak"}]}}}
    passages = [{"n": 1, "text": "Camp starts on 5 May; 300 people come.", "context": ""}]
    texts = ("On 5 May 300 people come in 2027.", "On May 5 300 people come in 2027.")
    got = [check({"answerable": True, "missing": "", "statements": [{"text": t, "cites": [1], "facts": []}]}, passages, "When?", {1: 1},
                 evidence=evidence)["kept"][0] for t in texts]
    assert [item["marks"] for item in got] == [["year_inferred"], ["year_inferred"]]
    assert got[0]["yearQualifier"] == got[1]["yearQualifier"] and got[1]["yearQualifier"]["year"] == 2027

    from kos_search.claim_evidence import qualify_dates
    from kos_search.graph import GraphOutcome

    ev = {"start": 0, "end": 40, "wording": "Camp starts on 5 May; 300 people come."}
    graph = GraphOutcome(facts=[], review=[{"reason": "date_conflict", "passage": 1, "alternatives": ["5 May", "7 May"], "evidence": ev}])
    sources = {1: ["camp starts on 5 may; 300 people come.", ""]}
    statements = [{"text": t, "check": "supported", "cites": [1], "facts": []} for t in ("On 5 May 300 people come.", "On May 5 300 people come.")]
    qualify_dates(statements, graph, sources)
    assert [s["check"] for s in statements] == ["unresolved", "unresolved"]
