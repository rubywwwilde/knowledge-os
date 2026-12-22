"""SPEC-326 A1: a due date that names no single calendar day is kept as written and marked `date_unresolved`. Invented text only."""

from extraction_support import date, link, obj, value
from helpers import assertion_rows
from kos_graph.extraction import batch as batch_mod
from test_second_look import Stand


def facts(run):
    return {f["relation"]: f for f in run.draft["claimEvidence"]["facts"]}


def items_for(text, **due):
    return [obj("p", "person", "Berik Aman", text), obj("t", "task", "Print the badges", text),
            link("a", "assigned_to", "t", "p", text, doer_text="Berik"), value("v", "t", "due_date", due.pop("written"), text, **due)]


def test_a_weekday_due_date_is_kept_as_written_with_the_mark_and_no_reading(tmp_path):
    text = "Berik will print the badges by Friday."
    run = Stand(tmp_path).run(1, text, items_for(text, written="Friday", reading={"year": None, "month": 5, "day": None}),
                              note_date="2031-05-12")
    claim = next(c for c in run.batch["claims"] if c["relation"] == "due_date")
    assert claim["unresolved"] is True and claim["value"] == {"date": "Friday"} and "reading" not in claim
    evidence = facts(run)["due_date"]["evidence"]
    assert evidence["marks"] == ["date_unresolved"] and evidence["asWritten"] == "Friday" and evidence["reading"] is None
    assert evidence["basis"] == "explicit" and evidence["dates"] == []


def test_a_month_with_a_year_is_unresolved_and_keeps_the_fitting_reading(tmp_path):
    text = "Berik will print the badges by March 2031."
    run = Stand(tmp_path).run(1, text, items_for(text, written="March 2031", reading={"year": 2031, "month": 3, "day": None}),
                              note_date="2031-01-12")
    evidence = facts(run)["due_date"]["evidence"]
    assert "date_unresolved" in evidence["marks"] and evidence["reading"] == {"year": 2031, "month": 3, "day": None}


def test_a_month_written_as_a_word_alone_stores_no_reading(tmp_path):
    text = "Berik will print the badges by March."
    run = Stand(tmp_path).run(1, text, items_for(text, written="March", reading={"year": None, "month": 3, "day": None}),
                              note_date="2031-01-12")
    assert facts(run)["due_date"]["evidence"]["reading"] is None


def test_a_date_item_about_a_task_that_names_no_day_becomes_an_unresolved_due_date(tmp_path):
    text = "Berik will print the badges by Friday."
    items = [obj("p", "person", "Berik Aman", text), obj("t", "task", "Print the badges", text),
             link("a", "assigned_to", "t", "p", text, doer_text="Berik"), date("d", "t", "Friday", "ends", text)]
    run = Stand(tmp_path).run(1, text, items, note_date="2031-05-12")
    assert "date_unresolved" in facts(run)["due_date"]["evidence"]["marks"]


def test_a_due_date_a_quote_does_not_hold_stays_in_the_draft_only(tmp_path):
    text = "Berik will print the badges by Friday."
    run = Stand(tmp_path).run(1, text, items_for(text, written="Thursday"), note_date="2031-05-12")
    assert "due_date" not in facts(run) and run.built.stats["dates_kept"] >= 1


def test_without_a_reference_date_a_relative_date_is_kept_as_unresolved_with_no_reading():
    assert batch_mod._unresolved("Friday", None) is True
    assert batch_mod._unresolved("15 May 2031", None) is False          # an absolute day needs no reference
    assert batch_mod._unresolved_reading("March 2031", {"year": 2031, "month": 3, "day": None}, None) is None
    assert batch_mod._unresolved("Friday", __import__("datetime").date(2031, 5, 12)) is True
    assert batch_mod._unresolved("15 May 2031", __import__("datetime").date(2031, 5, 12)) is False


def test_the_assertion_is_stored_as_text_with_the_words_as_written(tmp_path):
    stand = Stand(tmp_path)
    text = "Berik will print the badges by Friday."
    stand.run(1, text, items_for(text, written="Friday"), note_date="2031-05-12")
    rows = [r for r in assertion_rows(stand.env) if r["relation_key"] == "due_date"]
    assert len(rows) == 1 and rows[0]["value_kind"] == "text" and rows[0]["value"] == "Friday"
    assert rows[0]["as_written"] == "Friday" and rows[0]["precision"] == "day" and rows[0]["time_kind"] == "holds_at"


def test_a_stated_move_never_applies_to_a_pair_with_an_unresolved_value(tmp_path):
    from kos_graph import corrections
    row = {"relation_key": "due_date", "value_kind": "text", "origin": "model", "time_kind": "holds_at", "precision": "day", "quote": "q",
           "reference_rule": "document_date", "mentioned": False}
    assert corrections.eligible(row) is False


def test_the_hand_off_accepts_the_unresolved_key_only_as_true_on_a_date_value():
    import pytest
    from kos_graph import claims
    base = {"origin": "model", "subject": {"ref": "a"}, "relation": "due_date", "quote": "q", "unit": "u"}
    claims._check_claim({**base, "value": {"date": "Friday"}, "unresolved": True}, 1)
    for bad in ({"value": {"date": "Friday"}, "unresolved": False}, {"value": {"text": "Friday"}, "unresolved": True}):
        with pytest.raises(Exception):
            claims._check_claim({**base, **bad}, 1)


def test_the_trace_names_an_unresolved_due_date_with_its_precision(tmp_path, capsys):
    stand = Stand(tmp_path)
    text = "Berik will print the badges by March 2031."
    capsys.readouterr()
    stand.run(1, text, items_for(text, written="March 2031"), note_date="2031-01-12")
    lines = [line for line in capsys.readouterr().err.splitlines() if "[DATE_UNRESOLVED]" in line]
    assert len(lines) == 1 and "precision=month" in lines[0]


def test_an_unresolved_due_date_with_no_reference_date_reaches_the_graph_with_unknown_validity(tmp_path):
    from helpers import Env, batch
    from test_enter import ext_registry
    env = Env(tmp_path, extra_registry=[ext_registry(tmp_path)])
    quote = "Berik will print the badges by Friday."
    objects = [{"ref": "t", "type": "task", "name": "Print the badges", "aliases": []}]
    c = {"origin": "model", "subject": {"ref": "t"}, "relation": "due_date", "value": {"date": "Friday"}, "unresolved": True, "quote": quote}
    res = env.enter([batch("f", quote, [c], objects, document_date=None)])
    outcome = res["batches"][0]["claims"][0]
    assert outcome["outcome"] != "refused", outcome
    row = assertion_rows(env)[0]
    assert (row["value_kind"], row["value"], row["valid_from"], row["valid_to"]) == ("text", "Friday", None, None)
    assert (row["time_kind"], row["precision"], row["as_written"], row["reference_date"]) == ("holds_at", "day", "Friday", None)


def test_an_unresolved_value_never_outranks_a_value_that_has_a_day_and_alone_it_is_the_value():
    import datetime as dt
    from kos_graph import rules
    today = dt.date(2031, 6, 1)
    dated = rules.A("d", ("date", "2031-05-20"), dt.date(2031, 5, 1), dt.date(2031, 5, 1), "holds_at", dt.date(2031, 5, 1), 0)
    unknown = rules.A("u", ("text", "Friday"), None, None, "holds_at", None, 1, date_class=True)
    both = rules.single_group([dated, unknown], today)
    assert both.winner.key == "d" and both.statuses == {"d": "current", "u": "superseded"} and not both.pairs
    alone = rules.single_group([unknown], today)
    assert alone.winner.key == "u" and alone.value == ("text", "Friday") and alone.statuses == {"u": "current"}


def test_through_the_graph_the_dated_due_date_stays_current_beside_an_unresolved_one(tmp_path):
    import datetime as dt
    from helpers import Env, batch
    from test_enter import ext_registry
    from kos_graph import project
    env = Env(tmp_path, extra_registry=[ext_registry(tmp_path)])
    objects = [{"ref": "t", "type": "task", "name": "Print the badges", "aliases": []}]
    quote = "Berik will print the badges by 15 May 2031 or on Friday."
    dated = {"origin": "model", "subject": {"ref": "t"}, "relation": "due_date", "value": {"date": "15 May 2031"}, "quote": quote}
    unknown = {"origin": "model", "subject": {"ref": "t"}, "relation": "due_date", "value": {"date": "Friday"}, "unresolved": True, "quote": quote}
    env.enter([batch("f1", quote, [dated], objects, document_date="2031-05-01")])
    env.enter([batch("f2", quote + " ", [unknown], objects, document_date=None)])
    rows = {r["value"]: r for r in assertion_rows(env)}
    S = env.project(dt.date(2031, 6, 1))
    statuses, *_ = project.compute_statuses(S, rows["2031-05-15"]["subject_id"], "due_date")
    assert statuses[rows["2031-05-15"]["key"]] == "current" and statuses[rows["Friday"]["key"]] == "superseded"


def test_an_unresolved_value_with_no_reference_date_keeps_the_precision_it_reached(tmp_path):
    from helpers import Env, batch
    from test_enter import ext_registry
    env = Env(tmp_path, extra_registry=[ext_registry(tmp_path)])
    objects = [{"ref": "t", "type": "task", "name": "Print the badges", "aliases": []}]
    for n, (written, expected) in enumerate((("March 2031", "month"), ("2031", "year"), ("Friday", "day"))):   # `day` for none: no registry member
        quote = f"Berik will print the badges by {written}."
        c = {"origin": "model", "subject": {"ref": "t"}, "relation": "due_date", "value": {"date": written}, "unresolved": True, "quote": quote}
        env.enter([batch(f"f{n}", quote, [c], objects, document_date=None)])
        assert assertion_rows(env, value=written)[0]["precision"] == expected, written


def test_an_assertion_with_no_validity_in_another_relation_competes_as_before_and_one_in_a_date_relation_is_unresolved():
    import datetime as dt
    from kos_graph import rules
    today = dt.date(2031, 6, 1)
    dated = rules.A("d", ("text", "Ann"), dt.date(2031, 5, 1), dt.date(2031, 5, 1), "holds_at", dt.date(2031, 5, 1), 0)
    other_writer = rules.A("u", ("text", "Bob"), None, None, "holds_at", None, 1)                  # no validity fields, not a date relation
    assert not rules.unresolved(other_writer)
    assert rules.single_group([dated, other_writer], today).winner.key == "u"                     # as before: it spans every day and wins
    assert rules.unresolved(rules.A("x", ("text", "Friday"), None, None, "holds_at", None, 1, date_class=True))
    assert not rules.unresolved(rules.A("y", ("object", "o1"), None, None, "holds_at", None, 1, date_class=True))   # only a text value


def test_the_loaders_set_the_date_class_from_the_registry(tmp_path):
    import datetime as dt
    from helpers import Env
    from test_enter import ext_registry
    from kos_graph import project
    env = Env(tmp_path, extra_registry=[ext_registry(tmp_path)])
    S = env.project(dt.date(2031, 6, 1))
    assert project._date_class(S, "due_date") is True and project._date_class(S, "role") is False
