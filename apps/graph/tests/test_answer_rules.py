"""What code does with an answer the model gave: nothing the note states is lost to an empty field, a missing doer or an unmarked deadline
(SPEC-326 A2, A3 and B4; SPEC-103 A3 rule 3). Invented text only."""

import datetime as dt
import json

import pytest

from extraction_support import date, link, obj, registry_base, value
from helpers import assertion_rows
from kos_graph import claims, project
from kos_graph.errors import InputRefused
from kos_graph.extraction.run import ModelView
from kos_graph.harness import passes as passes_mod
from test_second_look import Stand
from test_spec103_tasks import CID, Q2, QUOTE, Store, events, items, last, process, stand  # noqa: F401 (the Harness stand)

DOER = "Iris will print the badges by 20 May 2031."
NOBODY = "The roof is to be repaired by 1 June 2031."


def drafted(run):
    return {i["id"]: i for i in run.draft["items"]}


def facts(run):
    return [(f["relation"], f["evidence"]) for f in run.draft["claimEvidence"]["facts"]]


def badges(**person):
    return [obj("p", "person", "Iris Fenn", DOER, aliases=["Iris"], **person), obj("t", "task", "Print the badges", DOER),
            link("a", "assigned_to", "t", "p", DOER, doer_text="Iris"), value("v", "t", "due_date", "20 May 2031", DOER, aspect="planned")]


# ---- an empty optional field


@pytest.mark.parametrize("empty", [None, "", "  "])
@pytest.mark.parametrize("name", ["given", "candidate"])
def test_an_empty_optional_field_does_not_cost_the_person_the_whole_note(tmp_path, name, empty):
    run = Stand(tmp_path).run(1, DOER, badges(**{name: empty}))
    assert run.result == "handoff", run.reason
    assert {"assigned_to", "due_date"} <= {r for r, _ in facts(run)} and name not in drafted(run)["p"]
    assert "given_invalid" not in drafted(run)["p"]


@pytest.mark.parametrize("empty", [None, ""])
def test_an_empty_optional_field_does_not_cost_a_pass_the_person_and_his_links(empty):
    screened = passes_mod.screen([obj("p", "person", "Iris Fenn", DOER, given=empty)], kinds=passes_mod.KINDS,
                                 view=ModelView(registry_base()), labels={}, has_meeting=False)
    assert [i["id"] for i in screened.survivors] == ["p"] and not screened.remarks


@pytest.mark.parametrize("wrong", [7, ["Iris"]])
def test_an_optional_field_of_another_type_is_still_refused(tmp_path, wrong):
    run = Stand(tmp_path).run(1, DOER, badges(given=wrong))
    assert (run.result, run.reason) == ("not_done", "schema_failed")


# ---- a task whose doer the note does not name


def test_a_deadline_of_a_task_whose_doer_the_note_does_not_name_is_kept_and_marked(tmp_path):
    items_ = [obj("t", "task", "Repair the roof", NOBODY), obj("w", "project", "Warehouse works", "Warehouse works"),
              link("w1", "part_of", "t", "w", NOBODY), value("v", "t", "due_date", "1 June 2031", NOBODY)]
    stand_ = Stand(tmp_path)
    run = stand_.run(1, f"Warehouse works\n\n{NOBODY}", items_)
    assert not drafted(run)["t"].get("dropped") and drafted(run)["t"]["doer_not_named"] is True
    marks = {r: e["marks"] for r, e in facts(run)}
    assert "doer_not_named" in marks["due_date"] and "doer_not_named" in marks["part_of"]
    assert "doer_not_named" in {r["reason"] for r in run.draft["claimEvidence"]["review"]}
    assert [r["value"] for r in assertion_rows(stand_.env) if r["relation_key"] == "due_date"] == ["2031-06-01"]
    assert not [r for r in assertion_rows(stand_.env) if r["relation_key"] == "assigned_to"]


def test_a_task_with_its_doer_is_not_marked(tmp_path):
    run = Stand(tmp_path).run(1, DOER, badges())
    assert "doer_not_named" not in drafted(run)["t"] and all("doer_not_named" not in e["marks"] for _, e in facts(run))


def test_a_task_is_never_linked_to_a_thing_that_can_do_nothing(tmp_path):
    items_ = [obj("t", "task", "Repair the roof", NOBODY), obj("k", "product", "Roof kit", "Roof kit"),
              link("a", "assigned_to", "t", "k", NOBODY), value("v", "t", "due_date", "1 June 2031", NOBODY)]
    run = Stand(tmp_path).run(1, f"Roof kit\n\n{NOBODY}", items_)
    assert drafted(run)["a"]["dropped"] == "task_without_doer" and not drafted(run)["t"].get("dropped")
    assert [r for r, _ in facts(run) if r in ("assigned_to", "due_date")] == ["due_date"]


def test_an_assistants_advice_that_names_no_doer_is_still_nobodys_task(tmp_path):
    advice = "Repair the roof by 1 June 2031."
    text = f"**Берик Нурланов:** What about the roof?\n\n**ChatGPT:** {advice}"
    items_ = [obj("c", "product", "ChatGPT", "**ChatGPT:**"), obj("t", "task", "Repair the roof", advice),
              value("v", "t", "due_date", "1 June 2031", advice)]
    run = Stand(tmp_path).run(1, text, items_)
    assert [drafted(run)[k]["dropped"] for k in ("t", "v")] == ["task_without_doer"] * 2 and not facts(run)


def test_the_next_review_pass_is_told_of_a_task_without_a_doer_and_the_task_is_kept(stand, capsys):
    lake, data, tmp = stand
    ledger = "The Client shall give the Supplier read-only access to the ledger by 1 March 2027."
    first = items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("t1", "task", "give read-only access to the ledger", ledger),
                  value("v1", "t1", "due_date", "1 March 2027", ledger))
    bundles = tmp / "b"
    code, out, err = process(lake, data, capsys, tmp, {1: first, 2: items(changed=False)}, "--bundle-dir", str(bundles))
    assert code == 0 and last(out)["done"] == 1
    folder = next(bundles.iterdir()) / "extract" / "2"
    assert [(r["item"], r["reason"], r["kept"]) for r in json.loads((folder / "REMARKS.json").read_text())] == [("t1", "task_without_doer", True)]
    assert {i["id"] for i in json.loads((folder / "PREVIOUS.json").read_text())["items"]} == {"o1", "t1", "v1"}
    row = events(err, "TASKS_CHECKED")[0]
    assert (row["tasks"], row["task_without_doer"], row["doer_not_named"], row["dependents_dropped"]) == ("1", "0", "1", "0")
    rows = Store.open(data, write=False).q("SELECT value FROM asrt_assertions WHERE relation_key='due_date'")
    assert [r["value"] for r in rows] == ["2027-03-01"]


IDLE = {"Repair the roof one day.": [], "Крышу когда-нибудь починить, с весны.": [("с весны", "starts")], "Шатырды бір күні жөндеу керек.": [],
        "Das Dach irgendwann reparieren.": []}


@pytest.mark.parametrize("sentence", IDLE)
def test_a_task_with_no_doer_and_nothing_said_of_it_stays_in_the_draft(tmp_path, sentence):
    """Nothing in the graph could carry the mark: no Task, no `mentioned_in`, and the next note does not declare it either."""
    stand_ = Stand(tmp_path)
    run = stand_.run(1, sentence, [obj("t", "task", "Repair the roof", sentence), *(date("d", "t", w, k, sentence) for w, k in IDLE[sentence])])
    task = drafted(run)["t"]
    assert task["dropped"] == "task_without_doer" and task["doer_not_named"] is True and "object_id" not in task
    assert (run.counts["tasks_dropped"], run.counts["created"]) == (1, 0) and not stand_.objects("task")
    assert not [r for r in assertion_rows(stand_.env) if r["relation_key"] == "mentioned_in"]
    later = stand_.run(2, DOER, badges())
    assert [o["name"] for o in later.batch["objects"] if o.get("type") == "task"] == ["Print the badges"]


# ---- a deadline the model leaves unmarked


@pytest.mark.parametrize("given, modality, aspect", [
    ({}, "planned", "planned"), ({"modality": "decided"}, "planned", "planned"), ({"modality": "asserted"}, "planned", "planned"),
    ({"modality": "conditional"}, "conditional", "planned"), ({"modality": "proposed"}, "proposed", "planned"),
    ({"aspect": "completed"}, "completed", "completed"), ({"modality": "completed"}, "completed", "completed")])
@pytest.mark.parametrize("as_value", [True, False])
def test_a_deadline_is_a_plan_unless_the_model_says_otherwise(tmp_path, given, modality, aspect, as_value):
    due = value("v", "t", "due_date", "20 May 2031", DOER, **given) if as_value else date("v", "t", "20 May 2031", "ends", DOER, **given)
    run = Stand(tmp_path).run(1, DOER, [*badges()[:3], due])
    found = [e for r, e in facts(run) if r == "due_date"]
    if not as_value and aspect == "completed":
        assert not found                              # a done act's date is no deadline (SPEC-326 A2)
        return
    assert [(e["modality"], e["aspect"], e["stance"]) for e in found] == [(modality, aspect, given.get("modality", "asserted")
                                                                          if given.get("modality") != "completed" else "asserted")]


@pytest.mark.parametrize("state,said,aspect", [("done", "The badges are done.", None), ("cancelled", "The badges are cancelled.", None),
                                               ("in progress", "The badges are in progress.", "planned")])
def test_the_deadline_of_a_finished_task_is_not_said_to_lie_ahead(tmp_path, state, said, aspect):
    given = [*badges()[:3], value("v", "t", "due_date", "20 May 2031", DOER), value("s", "t", "state", state, said)]
    found = [e for r, e in facts(Stand(tmp_path).run(1, f"{DOER}\n\n{said}", given)) if r == "due_date"]
    assert [e.get("aspect") for e in found] == [aspect]


def test_only_a_deadline_is_a_plan_by_itself(tmp_path):
    run = Stand(tmp_path).run(1, DOER, badges())
    assert {r: e.get("aspect") for r, e in facts(run)} == {"assigned_to": None, "due_date": "planned"}


# ---- one due date the answer gives twice


def task_of_iris(sentence):
    return [obj("t", "task", "Print the badges", sentence), obj("p", "person", "Iris Fenn", sentence, aliases=["Iris"]),
            link("a", "assigned_to", "t", "p", sentence, doer_text="Iris")]


def deadlines(tmp_path, sentence, *dues, note_date="1 May 2031"):
    """The due dates the graph holds of one Task, as `(value, status)`, with the draft's items and the evidence of each due date."""
    stand_ = Stand(tmp_path)
    run = stand_.run(1, sentence, [*task_of_iris(sentence), *dues], note_date=note_date)
    rows = [(r["value"], r["status"]) for r in assertion_rows(stand_.env) if r["relation_key"] == "due_date"]
    return sorted(rows), drafted(run), [e for r, e in facts(run) if r == "due_date"]


def two(sentence, first, second, first_more=None, second_more=None):
    return [value("v", "t", "due_date", first, sentence, **(first_more or {})), value("w", "t", "due_date", second, sentence, **(second_more or {}))]


def day_reading(year, month, day):
    return {"reading": {"year": year, "month": month, "day": day}}


@pytest.mark.parametrize("sentence, first, second, more", [
    ("Iris will print the badges by 16 May (16.05.2031).", "16 May", "16.05.2031", {}),
    ("Iris распечатает бейджи до 16 мая, 16.05.2031.", "16 мая", "16.05.2031", {}),
    ("Iris бейджерді 16 мамыр (16.05.2031) дейін басып шығарады.", "16 мамыр", "16.05.2031", day_reading(None, 5, 16)),
    ("Iris druckt die Ausweise bis 16. Mai (16.05.2031).", "16. Mai", "16.05.2031", day_reading(None, 5, 16)),
    ("Iris бейджерді 16 мам. (16.05.2031) дейін басып шығарады.", "16 мам.", "16.05.2031", day_reading(None, 5, 16)),
    ("Iris распечатает бейджи до 16.05., 16.05.2031.", "16.05.", "16.05.2031", {})])                                       # the closing stop belongs to the writing
def test_a_day_written_twice_is_one_deadline_and_both_writings_stay_on_it(tmp_path, sentence, first, second, more):
    """Shown to be the same day: the shorter writing has the day and the month of the whole one beside it."""
    for n, dues in enumerate((two(sentence, first, second, more), [two(sentence, first, second)[1], date("v", "t", first, "ends", sentence, **more)])):
        rows, items_, found = deadlines(tmp_path / str(n), sentence, *dues, note_date=None)
        assert rows == [("2031-05-16", "current")] and items_["v"]["same_date_as"] == "w"
        assert [(e["asWritten"], e["marks"]) for e in found] == [(f"{second} | {first}", [])]


@pytest.mark.parametrize("sentence, first, second, note_date", [
    ("Iris will print the badges by Friday, 16.05.", "Friday", "16.05", "1 May 2025"),
    ("Iris will print the badges by 16 May (Friday).", "Friday", "16 May", "1 May 2025"),
    ("Iris распечатает бейджи до пятницы, 16 мая 2025 года.", "пятницы", "16 мая 2025 года", None),
    ("Iris бейджерді жұмаға, 16.05.2025 дейін басып шығарады.", "жұмаға", "16.05.2025", None),
    ("Iris druckt die Ausweise bis Freitag, 16.05.2025.", "Freitag", "16.05.2025", "1 May 2025"),
    ("Iris will print the badges by the 16th, 16 May 2025.", "the 16th", "16 May 2025", None),
    ("Iris will print the badges by Fri., 16 May.", "Fri.", "16 May", "1 May 2025"),
    ("Iris распечатает бейджи до пт., 16.05.", "пт.", "16.05.", "1 May 2025"),
    ("Iris druckt die Ausweise am 16.05. (Freitag).", "Freitag", "16.05.", "1 May 2025")])
def test_a_writing_that_shows_no_day_stays_beside_the_day_and_does_not_hide_it(tmp_path, sentence, first, second, note_date):
    """Code cannot tell whether Friday is the 16th: both are stored, the day is the current value, and the other is marked with its words."""
    for n, dues in enumerate((two(sentence, first, second), [two(sentence, first, second)[1], date("v", "t", first, "ends", sentence)])):
        stand_ = Stand(tmp_path / str(n))
        run = stand_.run(1, sentence, [*task_of_iris(sentence), *dues], note_date=note_date)
        rows = {r["value"]: r for r in assertion_rows(stand_.env) if r["relation_key"] == "due_date"}
        assert set(rows) == {"2025-05-16", first} and not any("same_date_as" in i for i in drafted(run).values())
        statuses, *_ = project.compute_statuses(stand_.env.project(dt.date(2027, 1, 1)), rows[first]["subject_id"], "due_date")
        assert {v: statuses[r["key"]] for v, r in rows.items()} == {"2025-05-16": "current", first: "superseded"}
        assert {e["asWritten"]: "date_unresolved" in e["marks"] for r, e in facts(run) if r == "due_date"} == {first: True, second: False}


SEPARATE = [
    ("Ерлан платит за аренду: 15 июня, 15 июля, 15 августа 2031 года.", None, {"15 июня": {}, "15 июля": {}, "15 августа 2031 года": {}},
     {"15 июня", "15 июля", "2031-08-15"}),
    ("Rent is due on 15 June, 15 July, 15 August 2031.", None, {"15 June": {}, "15 July": {}, "15 August 2031": {}},
     {"15 June", "15 July", "2031-08-15"}),
    ("Жалдау ақысы: 15 маусым, 15 шілде 2031.", None, {"15 маусым": day_reading(None, 6, 15), "15 шілде 2031": day_reading(2031, 7, 15)},
     {"15 маусым", "2031-07-15"}),
    ("Miete zum 15. Juni, 15. Juli 2031.", None, {"15. Juni": day_reading(None, 6, 15), "15. Juli 2031": day_reading(2031, 7, 15)},
     {"15. Juni", "2031-07-15"}),
    ("Payments: 6.05, 5.06.2031.", None, {"6.05": {}, "5.06.2031": {}}, {"6.05", "2031-06-05"}),
    ("Deadline: April → 19 May.", "1 May 2031", {"April": {}, "19 May": {}}, {"April", "2031-05-19"}),
    ("Deadline: April, 19 May.", "1 May 2031", {"April": {}, "19 May": {}}, {"April", "2031-05-19"}),
    ("Send it by Friday. 19 May is the fair.", "1 May 2031", {"Friday": {}, "19 May": {}}, {"Friday", "2031-05-19"}),
    ("Срок: пятница / 19 мая.", "1 May 2031", {"пятница": {}, "19 мая": {}}, {"пятница", "2031-05-19"}),
    ("Badges by Friday, 16 May.", "1 May 2031", {"Friday": {"aspect": "completed"}, "16 May": {}}, {"Friday", "2031-05-16"})]


@pytest.mark.parametrize("sentence, note_date, dues, expected", SEPARATE)
def test_two_deadlines_that_are_not_shown_to_be_one_day_both_stay(tmp_path, sentence, note_date, dues, expected):
    given = [value(f"v{n}", "t", "due_date", written, sentence, **more) for n, (written, more) in enumerate(dues.items())]
    rows, items_, found = deadlines(tmp_path, sentence, *given, note_date=note_date)
    assert {v for v, _ in rows} == expected and len(found) == len(expected) and not any("same_date_as" in i for i in items_.values())


@pytest.mark.parametrize("sentence, first, second", [
    ("Iris will print the badges by Friday and hand them out by 16 May.", "Friday", "16 May"),            # two dates, words between
    ("Iris will print the badges by the 15th, 16 May.", "the 15th", "16 May")])                           # a number the day does not hold
def test_two_deadlines_of_one_sentence_both_stay(tmp_path, sentence, first, second):
    rows, items_, _ = deadlines(tmp_path, sentence, *two(sentence, first, second))
    assert {v for v, _ in rows} == {first, "2031-05-16"} and not any("same_date_as" in i for i in items_.values())


@pytest.mark.parametrize("more", [{"change": "moved", "previous_as_written": "Friday"}, {"modality": "proposed"}])
def test_a_moved_or_a_proposed_date_is_never_taken_for_the_other_one(tmp_path, more):
    sentence = "Iris will print the badges by Friday, 16 May."
    rows, _, _ = deadlines(tmp_path, sentence, *two(sentence, "Friday", "16 May", None, more))
    assert {v for v, _ in rows} == {"Friday", "2031-05-16"}


def test_the_hand_off_takes_undated_only_beside_an_unresolved_date_with_no_time_of_its_own():
    base = {"origin": "model", "subject": {"ref": "a"}, "relation": "due_date", "quote": "q", "unit": "u", "value": {"date": "Friday"}}
    claims._check_claim({**base, "unresolved": True, "undated": True}, 1)
    for bad in ({"undated": True}, {"unresolved": True, "undated": False},
                {"unresolved": True, "undated": True, "time": [{"as_written": "q", "kind": "starts"}]}):
        with pytest.raises(InputRefused):
            claims._check_claim({**base, **bad}, 1)
