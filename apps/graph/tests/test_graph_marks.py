"""SPEC-326 B3 to B5: a link the model gave is kept; code marks only what a language-independent check doubts. Invented text only,
injected answers, no network."""

import pytest

from extraction_support import answer, date, link, obj, value
from test_second_look import Stand, pairs_answer, same


def facts(run):
    return {f["relation"]: f for f in run.draft["claimEvidence"]["facts"]}


def marks(run, relation):
    return facts(run)[relation]["evidence"]["marks"]


def reviews(run):
    return [r["reason"] for r in run.draft["claimEvidence"]["review"]]


def assign(tmp_path, text, quote, *, doer="Зарин", task="Send the invoice", **extra):
    items = [obj("p", "person", doer, text), obj("t", "task", task, text), link("l", "assigned_to", "t", "p", quote, **extra)]
    return Stand(tmp_path).run(1, text, items)


def test_a_named_doer_carries_no_mark_and_an_unnamed_one_is_kept_and_marked(tmp_path):
    named = assign(tmp_path / "a", "Зарин will send the invoice.", "Зарин will send the invoice.", doer_text="Зарин")
    assert marks(named, "assigned_to") == [] and facts(named)["assigned_to"]["evidence"]["actor"] == "Зарин"
    unnamed = assign(tmp_path / "b", "The invoice will be sent tomorrow.", "The invoice will be sent tomorrow.")
    assert marks(unnamed, "assigned_to") == ["doer_not_named"] and "doer_not_named" in reviews(unnamed)


def test_the_doer_is_named_through_an_inflected_alias_the_note_writes(tmp_path):
    text = "Задачу отправить счёт взял Зарином."
    items = [obj("p", "person", "Зарин", text, aliases=["Зарином"]), obj("t", "task", "Отправить счёт", text),
             link("l", "assigned_to", "t", "p", text, doer_text="Зарином")]
    run = Stand(tmp_path).run(1, text, items)
    assert marks(run, "assigned_to") == []


def test_a_doer_text_that_names_another_person_is_not_enough(tmp_path):
    text = "Зарин asked Мирас to send the invoice."
    items = [obj("p", "person", "Зарин", text), obj("q", "person", "Мирас", text), obj("t", "task", "Send the invoice", text),
             link("l", "assigned_to", "t", "p", text, doer_text="Зарин asked Мирас")]
    assert marks(Stand(tmp_path).run(1, text, items), "assigned_to") == ["doer_not_named"]


def test_the_owner_without_a_doer_text_is_named_when_the_note_has_no_turns(tmp_path):
    text = "Send the invoice."
    items = [obj("o", "person", "Берик Нурланов", text, match="K-0000"), obj("t", "task", "Send the invoice", text),
             link("l", "assigned_to", "t", "o", text)]
    assert marks(Stand(tmp_path).run(1, text, items), "assigned_to") == []


@pytest.mark.parametrize("modality,kind,basis", [("proposed", "proposal", "explicit"), ("decided", "decision", "explicit"),
                                                  ("reported", "report", "explicit"), ("hypothesis", "statement", "hypothetical"),
                                                  ("conditional", "statement", "hypothetical"), ("negated", "statement", "explicit"),
                                                  ("completed", "statement", "explicit"), (None, "statement", "explicit")])
def test_modality_maps_to_kind_and_basis_and_the_link_is_kept(tmp_path, modality, kind, basis):
    extra = {"modality": modality} if modality else {}
    run = assign(tmp_path, "Зарин will send the invoice.", "Зарин will send the invoice.", doer_text="Зарин", **extra)
    evidence = facts(run)["assigned_to"]["evidence"]
    assert (evidence["kind"], evidence["basis"], evidence["modality"]) == (kind, basis, modality or "asserted")      # A3: absent reads as asserted
    assert evidence["negated"] is (modality == "negated")


def test_a_number_of_the_task_missing_from_the_quote_is_marked(tmp_path):
    text = "Зарин will send tickets."
    run = assign(tmp_path, text, text, doer_text="Зарин", task="Send 24 tickets")
    assert "number_unmatched" in marks(run, "assigned_to")


def test_a_speaker_the_unit_does_not_name_is_dropped_and_marked(tmp_path):
    text = "Зарин will send the invoice."
    run = assign(tmp_path, text, text, doer_text="Зарин", modality="reported", speaker="Нурсултан")
    evidence = facts(run)["assigned_to"]["evidence"]
    assert evidence["speaker"] is None and "speaker_unconfirmed" in evidence["marks"]


def test_a_repeated_quote_is_no_longer_withheld(tmp_path):
    text = "Зарин will send the invoice. Зарин will send the invoice."
    run = assign(tmp_path, text, "Зарин will send the invoice.", doer_text="Зарин")
    assert "assigned_to" in facts(run)


def project_note(tmp_path, body, quote, **extra):
    items = [obj("p", "person", "Зарин", body), obj("g", "project", "Кварцит", body), obj("t", "task", "Send the invoice", body),
             link("a", "assigned_to", "t", "p", quote, doer_text="Зарин"), link("l", "part_of", "t", "g", quote, **extra)]
    return Stand(tmp_path).run(1, body, items)


def test_a_task_to_project_link_names_the_project_in_the_quote(tmp_path):
    run = project_note(tmp_path, "For Кварцит, Зарин will send the invoice.", "For Кварцит, Зарин will send the invoice.")
    assert marks(run, "part_of") == []


def test_the_project_may_be_named_by_an_earlier_heading(tmp_path):
    body = "# Кварцит\n\nЗарин will send the invoice."
    run = project_note(tmp_path, body, "Зарин will send the invoice.", context_quote="# Кварцит")
    assert marks(run, "part_of") == []


def test_a_context_span_after_the_quote_is_dropped_and_the_end_is_marked(tmp_path):
    body = "Зарин will send the invoice.\n\n# Кварцит"
    run = project_note(tmp_path, body, "Зарин will send the invoice.", context_quote="# Кварцит")
    assert marks(run, "part_of") == ["end_not_named"]


def test_an_unsure_identity_keeps_the_link_and_goes_to_review(tmp_path):
    stand = Stand(tmp_path)
    first, second = "Iris will sign deeds.", "Iris will order badges."

    def items(text, task, match):
        return [obj("a", "person", "Iris", text, match=match), obj("t", "task", task, text),
                link("l", "assigned_to", "t", "a", text, doer_text="Iris")]
    stand.run(1, first, items(first, "Sign deeds", "new"))
    run = stand.run(2, second + "\n\nFresh supplies.", items(second, "Order badges", "new"), second=pairs_answer(same(1, "Fresh supplies.")))
    assert "identity_unresolved" in marks(run, "assigned_to")
    assert "identity_uncertain" in reviews(run)
    assert facts(run)["assigned_to"]["evidence"].get("candidates") == ["Iris"]


# ---- dates (B5)


def due(tmp_path, text, written, *, reading=None, note_date="2029-05-01", **extra):
    more = {**extra, **({"reading": reading} if reading else {})}
    items = [obj("p", "person", "Зарин", text), obj("t", "task", "Send the invoice", text),
             link("a", "assigned_to", "t", "p", text, doer_text="Зарин"), value("v", "t", "due_date", written, text, **more)]
    return Stand(tmp_path).run(1, text, items, note_date=note_date)


def test_a_year_the_note_does_not_write_is_marked_with_its_basis(tmp_path):
    run = due(tmp_path, "Зарин will send the invoice by 15 May.", "15 May")
    evidence = facts(run)["due_date"]["evidence"]
    assert "year_inferred" in evidence["marks"] and evidence["inferred"] is True
    assert evidence["asWritten"] == "15 May"
    assert evidence["yearQualifier"]["written"] == "15 May" and evidence["yearQualifier"]["basis"] == evidence["dates"][0]["rule"] == "document_date"


def test_a_written_year_is_never_marked_inferred(tmp_path):
    evidence = facts(due(tmp_path, "Зарин will send the invoice by 15 May 2029.", "15 May 2029"))["due_date"]["evidence"]
    assert "year_inferred" not in evidence["marks"] and "yearQualifier" not in evidence


def test_a_month_word_resolves_through_the_models_reading(tmp_path):
    run = due(tmp_path, "Зарин шотты 15 ақпан дейін жібереді.", "15 ақпан", reading={"year": None, "month": 2, "day": 15})
    assert facts(run)["due_date"]["evidence"]["dates"][0]["resolved"].endswith("-02-15")


def test_a_reading_that_does_not_hold_every_digit_is_not_accepted(tmp_path):
    run = due(tmp_path, "Зарин шотты 15 ақпан дейін жібереді.", "15 ақпан", reading={"year": None, "month": 2, "day": 16})
    evidence = facts(run)["due_date"]["evidence"]          # the grammar does not know the word: kept as written (SPEC-326 A1), the bad reading dropped
    assert "date_unresolved" in evidence["marks"] and evidence["reading"] is None


def test_a_decided_move_gives_one_current_value_and_an_earlier_one_with_moved_to(tmp_path):
    text = "Deadline moved from 10 May 2029 to 20 May 2029."
    items = [obj("t", "task", "Send the invoice", text), obj("o", "person", "Берик Нурланов", text, match="K-0000"),
             link("a", "assigned_to", "t", "o", text),
             value("v1", "t", "due_date", "10 May 2029", text, modality="asserted"),
             value("v2", "t", "due_date", "20 May 2029", text, modality="decided", change="moved", previous_as_written="10 May 2029")]
    stand = Stand(tmp_path)
    run = stand.run(1, text, items, note_date="2029-05-01")
    due_facts = [f for f in run.draft["claimEvidence"]["facts"] if f["relation"] == "due_date"]
    assert sorted(("moved_to" in f["evidence"], "moved_from" in f["evidence"]) for f in due_facts) == [(False, True), (True, False)]
    rows = {r["value"]: r for r in stand.env.store.q("SELECT value, time_kind, valid_to FROM asrt_assertions WHERE relation_key='due_date'")}
    assert {v: r["time_kind"] for v, r in rows.items()} == {"2029-05-10": "starts_and_ends", "2029-05-20": "starts"}
    assert rows["2029-05-10"]["valid_to"] is not None and rows["2029-05-20"]["valid_to"] is None


def test_a_proposed_move_never_replaces_the_deadline(tmp_path):
    text = "Deadline could move from 10 May 2029 to 20 May 2029."
    items = [obj("t", "task", "Send the invoice", text), obj("o", "person", "Берик Нурланов", text, match="K-0000"),
             link("a", "assigned_to", "t", "o", text),
             value("v1", "t", "due_date", "10 May 2029", text),
             value("v2", "t", "due_date", "20 May 2029", text, modality="proposed", change="moved", previous_as_written="10 May 2029")]
    run = Stand(tmp_path).run(1, text, items)
    due_facts = [f for f in run.draft["claimEvidence"]["facts"] if f["relation"] == "due_date"]
    assert len(due_facts) == 2 and all("moved_to" not in f["evidence"] and "moved_from" not in f["evidence"] for f in due_facts)


# ---- the optional link look (B4): off by default, marks and never removes


def test_the_link_look_is_off_by_default_and_with_it_on_only_a_no_or_unclear_marks(tmp_path, monkeypatch):
    from kos_graph.extraction import linklook, model as model_mod
    text = "Зарин will send the invoice."
    items = [obj("p", "person", "Зарин", text), obj("t", "task", "Send the invoice", text),
             link("l", "assigned_to", "t", "p", text, doer_text="Зарин")]
    asked = []
    reply = ['{"answers": [{"id": "L1", "answer": "no"}, {"id": "L9", "answer": "no"}]}']

    def source():
        injected = model_mod.InjectedSource([answer(*items)])
        injected.link_look = lambda rendered: asked.append(rendered) or reply[0]
        return injected
    stand = Stand(tmp_path)
    off = stand.run(1, text, items, source=source())
    assert not asked and marks(off, "assigned_to") == []                       # off: nothing is asked
    monkeypatch.setenv(linklook.SETTING, "1")
    on = Stand(tmp_path / "on").run(1, text, items, source=source())
    assert len(asked) == 1 and marks(on, "assigned_to") == ["link_look_disagrees"] and "link_look_disagrees" in reviews(on)
    assert facts(on)["assigned_to"]                                              # kept
    reply[0] = "not json"
    again = Stand(tmp_path / "again").run(1, text, items, source=source())
    assert marks(again, "assigned_to") == []
    with pytest.raises(linklook.LinkLookUnavailable):                              # on, with a route that offers no look: a visible stop
        linklook.looker_for(type("P", (), {"source": object()})())
    assert linklook.parse('{"answers": [{"id": "L1", "answer": "maybe"}]}', ["L1"]) == {}


# ---- roles: a doer_text that names someone else is a swap, in any note shape

TURNS = "**Берик Нурланов:** Please send the invoice.\n\n**Мирас Ахметов:** Invoices go out on Friday."


def owner_link(tmp_path, text, quote, **extra):
    items = [obj("o", "person", "Берик Нурланов", text, match="K-0000"), obj("q", "person", "Мирас Ахметов", text),
             obj("t", "task", "Send the invoice", text), link("l", "assigned_to", "t", "o", quote, **extra)]
    return Stand(tmp_path).run(1, text, items)


def test_an_owner_link_whose_doer_text_names_someone_else_is_marked_with_and_without_turns(tmp_path):
    plain = "Мирас Ахметов will send the invoice."
    assert marks(owner_link(tmp_path / "a", plain, plain, doer_text="Мирас Ахметов"), "assigned_to") == ["doer_not_named"]
    assert marks(owner_link(tmp_path / "b", TURNS, "Please send the invoice.", doer_text="Мирас Ахметов"), "assigned_to") == ["doer_not_named"]


def test_a_link_quoted_in_another_persons_turn_is_marked_for_the_owner(tmp_path):
    assert marks(owner_link(tmp_path / "a", TURNS, "Invoices go out on Friday."), "assigned_to") == ["doer_not_named"]
    assert marks(owner_link(tmp_path / "b", TURNS, "Please send the invoice."), "assigned_to") == []        # his own turn


def test_a_move_never_lands_on_a_day_resolved_from_the_modified_time(tmp_path):
    text = "Deadline moved from 10 May 2029 to 20 May 2029."
    items = [obj("t", "task", "Send the invoice", text), obj("o", "person", "Берик Нурланов", text, match="K-0000"),
             link("a", "assigned_to", "t", "o", text),
             value("v1", "t", "due_date", "10 May 2029", text, modality="asserted"),
             value("v2", "t", "due_date", "20 May 2029", text, modality="decided", change="moved", previous_as_written="10 May 2029")]
    stand = Stand(tmp_path)
    run = stand.run(1, text, items)                                   # no document date: the reference is the weak modified time
    assert not [f for f in facts_all(run) if "moved_to" in f["evidence"] or "moved_from" in f["evidence"]]
    kinds = {r["time_kind"] for r in stand.env.store.q("SELECT time_kind FROM asrt_assertions WHERE relation_key='due_date'")}
    assert kinds == {"holds_at"}


def facts_all(run):
    return run.draft["claimEvidence"]["facts"]


# ---- the model's reading of a date is a reading of the text, never an addition to it

@pytest.mark.parametrize("text, reading, fits", [
    ("March 2025", {"year": 2025, "month": 3, "day": 1}, False),            # a day the text does not write
    ("15 ақпан", {"year": None, "month": 2, "day": 15}, True),
    ("15 ақпан 10:30", {"year": None, "month": 2, "day": 15}, True),         # a time of day is no part of the date
    ("ақпан", {"year": None, "month": 2, "day": None}, True),                # a month in words: the reading gives the month
    ("февраль", {"year": None, "month": 2, "day": None}, True),
    ("February", {"year": None, "month": 2, "day": None}, True),
    ("ақпан", {"year": None, "month": 2, "day": 3}, False),                  # no digit: no day may come from the reading
    ("February", {"year": 2031, "month": 2, "day": None}, False),            # no digit: no year may come from the reading
    ("февраль", {"year": None, "month": None, "day": None}, False),
    ("15 ақпан", {"year": 2031, "month": 2, "day": 15}, False),              # a year the text does not write
    ("15 ақпан", {"year": None, "month": 2, "day": 16}, False)])
def test_a_reading_holds_only_what_the_text_writes(text, reading, fits):
    from kos_graph import dates
    assert dates.reading_fits(text, reading) is fits


def test_a_reading_that_cannot_be_built_falls_back_to_the_grammar_not_to_an_error():
    import datetime as dt
    from kos_graph import dates
    span = dates.resolve("15 февраля 2027", None, {"year": 2027, "month": 2, "day": 15})
    assert span.lo == dt.date(2027, 2, 15)
    huge = dates.resolve("15 февраля 2027", dt.date(2026, 1, 1), {"year": 2027, "month": 2, "day": 99})        # not a day: the grammar reads it
    assert huge.lo == dt.date(2027, 2, 15)
    with pytest.raises(dates.DateError):                                                                      # no reference for a no-year reading
        dates.resolve("15 ақпан", None, {"year": None, "month": 2, "day": 15})


def test_only_a_missing_span_withholds_a_claim(tmp_path, monkeypatch, capsys):
    from kos_graph.extraction import evidence
    real = evidence._span
    monkeypatch.setattr(evidence, "_span", lambda read, facts, claim: None if claim.get("relation") == "assigned_to" else real(read, facts, claim))
    text = "Зарин will send the invoice."
    run = assign(tmp_path, text, text, doer_text="Зарин")
    assert "assigned_to" not in facts(run)                                       # withheld: no span to show
    assert "span_missing" in capsys.readouterr().err


def test_a_quote_used_by_two_links_is_counted_as_repeated(tmp_path, capsys):
    text = "Зарин will send the invoice."
    items = [obj("p", "person", "Зарин", text), obj("t", "task", "Send the invoice", text),
             obj("u", "task", "Pay the invoice", text),
             link("l", "assigned_to", "t", "p", text), link("m", "assigned_to", "u", "p", text)]
    Stand(tmp_path).run(1, text, items)
    err = capsys.readouterr().err
    assert "quotes_repeated=1" in err and "quotes_repeated=0" in err


def test_a_month_in_words_resolves_to_that_month_from_the_readings_month(tmp_path):
    from kos_graph import dates
    import datetime as dt
    for word in ("ақпан", "февраль", "February"):
        span = dates.resolve(word, dt.date(2031, 1, 10), {"year": None, "month": 2, "day": None})
        assert (span.lo.month, span.lo.day, span.hi.month) == (2, 1, 2) and span.precision == dates.MONTH


def test_a_quote_cut_inside_a_written_date_never_makes_a_move(tmp_path):
    text = "Deadline moved from 04.05.2031 to 07.05.2031."
    cut = "Deadline moved from 04.05.2031 to 07.05"                    # the quote ends inside the new date
    items = [obj("t", "task", "Send the invoice", text), obj("o", "person", "Берик Нурланов", text, match="K-0000"),
             link("a", "assigned_to", "t", "o", cut),
             value("v1", "t", "due_date", "04.05.2031", cut, modality="asserted"),
             value("v2", "t", "due_date", "07.05", cut, modality="decided", change="moved", previous_as_written="04.05.2031")]
    stand = Stand(tmp_path)
    run = stand.run(1, text, items, note_date="2031-05-01")
    rows = stand.env.store.q("SELECT time_kind FROM asrt_assertions WHERE relation_key='due_date'")
    assert rows and {r["time_kind"] for r in rows} == {"holds_at"}
    assert not any("moved_to" in f["evidence"] or "moved_from" in f["evidence"] for f in run.draft["claimEvidence"]["facts"])
