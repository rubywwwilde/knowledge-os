"""A year the text does not write is never taken from the file's own date, which a copy resets, and never shown as written in the document
(SPEC-326 B5 and Amendment 1; SPEC-069 step 5). Invented text only."""

import json

import pytest

from extraction_support import date, link, obj, value
from helpers import assertion_rows
from kos_graph.extraction import reference as reference_mod
from test_second_look import CIDS, Stand

COPIED = "2026-12-01T10:00:00Z"          # the modification time `Stand` gives every file: the day the archive was copied


def facts(run):
    return {f["relation"]: f for f in run.draft["claimEvidence"]["facts"]}


def claim_of(run, relation):
    found = [c for c in run.batch["claims"] if c["relation"] == relation]
    assert len(found) == 1, found
    return found[0]


def letter(sentence, written, **due):
    return [obj("p", "person", "Berik Aman", sentence), obj("t", "task", "Hand in the report", sentence),
            link("a", "assigned_to", "t", "p", sentence, doer_text="Berik"), value("v", "t", "due_date", written, sentence, **due)]


def own_day_run(tmp_path, header, line, written, reading=None):
    """A meeting note whose header line is `header` and in which `line` writes the meeting's own date, with a deadline of 15 April."""
    sentence = "Berik will hand in the report by 15 April."
    items = [*letter(sentence, "15 April"), obj("m", "meeting", "Weekly meeting", line, match="M-REC"),
             date("d", "m", written, "holds_at", line, **({"reading": reading} if reading else {}))]
    return meeting_run(tmp_path, header, items, body="{}\n\n" + f"{line}\n\n{sentence}")[1]


# ---- the header's date


def test_an_archive_letter_dated_by_day_and_month_is_not_given_the_year_it_was_copied_in():
    refs = reference_mod.resolve_references("17 января", True, COPIED)
    assert refs.document_date is None and refs.meeting_date is None
    assert refs.as_draft()["document_date"] == {"as_written": "17 января", "resolved": None}      # the date as written is kept
    assert reference_mod.resolve_references("17 января 2019 года", False, COPIED).document_date == "2019-01-17"


@pytest.mark.parametrize("written", ["вчера", "today", "17.01"])
def test_a_header_date_that_needs_another_day_is_not_read_against_the_copys_day(written):
    assert reference_mod.resolve_references(written, True, COPIED).document_date is None


def test_a_deadline_of_an_archive_letter_is_not_said_to_fall_in_the_year_of_the_copy(tmp_path):
    sentence = "Berik will hand in the report by 15 April."
    stand = Stand(tmp_path)
    run = stand.run(1, f"17 January\n\n{sentence}", letter(sentence, "15 April"), note_date="17 January")
    assert run.batch["source"]["reference"]["document_date"] is None
    claim = claim_of(run, "due_date")
    assert claim["value"] == {"date": "15 April"} and claim["unresolved"] is True
    evidence = facts(run)["due_date"]["evidence"]
    assert evidence["asWritten"] == "15 April" and "date_unresolved" in evidence["marks"] and "yearQualifier" not in evidence
    row = next(r for r in assertion_rows(stand.env) if r["relation_key"] == "due_date")
    assert (row["value_kind"], row["value"], row["reference_rule"]) == ("text", "15 April", "modified_time_weak")


def test_a_deadline_the_model_gives_as_a_date_of_the_task_has_no_year_of_the_copy_either(tmp_path):
    sentence = "Berik will hand in the report by 15 April."
    items = [*letter(sentence, "15 April")[:3], date("d", "t", "15 April", "ends", sentence, reading={"year": None, "month": 4, "day": 15})]
    run = Stand(tmp_path).run(1, sentence, items)
    claim = claim_of(run, "due_date")
    assert claim["unresolved"] is True and claim["reading"] == {"year": None, "month": 4, "day": 15}     # what two such dates are compared by
    assert facts(run)["due_date"]["evidence"]["marks"] == ["date_unresolved"]


def test_tomorrow_in_an_undated_archive_note_is_not_the_day_after_the_copy(tmp_path):
    sentence = "Berik will hand in the report завтра."
    claim = claim_of(Stand(tmp_path).run(1, sentence, letter(sentence, "завтра")), "due_date")
    assert claim["value"] == {"date": "завтра"} and claim["unresolved"] is True


JOINED = [("Berik joined the Alder team on 15 April.", "15 April", None),
          ("Берик пришёл в команду Alder team 15 апреля.", "15 апреля", None),
          ("Берік Alder team командасына 15 сәуірде қосылды.", "15 сәуірде", {"year": None, "month": 4, "day": 15}),
          ("Berik kam am 15. April zum Alder team.", "15. April", {"year": None, "month": 4, "day": 15})]


def joined(sentence, *dates):
    return [obj("p", "person", "Berik Aman", sentence, aliases=["Берик", "Берік"]), obj("o", "organization", "Alder team", sentence),
            link("m", "member_of", "p", "o", sentence, doer_text=sentence.split()[0]),
            *(date(f"d{n}", "m", written, kind, sentence, **({"reading": reading} if reading else {})) for n, (written, kind, reading) in enumerate(dates))]


@pytest.mark.parametrize("sentence,written,reading", JOINED)
def test_a_links_day_without_a_year_is_not_given_the_copys_year_and_its_words_stay_on_the_fact(tmp_path, sentence, written, reading):
    stand = Stand(tmp_path / "undated")
    run = stand.run(1, sentence, joined(sentence, (written, "starts", reading)))
    assert "time" not in claim_of(run, "member_of")
    evidence = facts(run)["member_of"]["evidence"]
    assert evidence["asWritten"] == written and "date_unresolved" in evidence["marks"] and evidence["dates"] == []
    row = next(r for r in assertion_rows(stand.env) if r["relation_key"] == "member_of")
    assert (row["time_kind"], row["valid_from"], row["reference_rule"]) == ("holds_at", "2026-12-01", "modified_time_weak")
    dated = Stand(tmp_path / "dated").run(1, sentence, joined(sentence, (written, "starts", reading)), note_date="1 May 2019")
    assert claim_of(dated, "member_of")["time"][0]["as_written"] == written
    marks = facts(dated)["member_of"]["evidence"]["marks"]
    assert "year_inferred" in marks and "date_unresolved" not in marks


def test_the_day_a_link_keeps_does_not_hide_the_one_left_out(tmp_path):
    sentence = "Berik was in the Alder team from 15 April to 20 May 2031."
    run = Stand(tmp_path).run(1, sentence, joined(sentence, ("15 April", "starts", None), ("20 May 2031", "ends", None)))
    assert claim_of(run, "member_of")["time"] == [{"as_written": "20 May 2031", "kind": "ends"}]
    evidence = facts(run)["member_of"]["evidence"]
    assert evidence["asWritten"] == "20 May 2031 | 15 April" and "date_unresolved" in evidence["marks"]


# ---- a full stop is no part of a date


@pytest.mark.parametrize("sentence,written", [
    ("Berik will hand in the report by 15 April 2031.", "15 April 2031."), ("Берик сдаст отчёт до 15 апреля 2031 года.", "15 апреля 2031 года."),
    ("Berik gibt den Bericht ab am 15.04.2031.", "15.04.2031."), ("Берік есепті тапсырады: 15.04.2031.", "15.04.2031.")])
def test_a_deadline_that_closes_its_sentence_reaches_the_graph(tmp_path, sentence, written):
    stand = Stand(tmp_path)
    stand.run(1, sentence, letter(sentence, written))
    row = next(r for r in assertion_rows(stand.env) if r["relation_key"] == "due_date")
    assert (row["value_kind"], row["value"], row["as_written"]) == ("date", "2031-04-15", written)          # the words stay whole


def test_a_links_day_that_closes_its_sentence_is_read_too(tmp_path):
    sentence = "Berik joined the Alder team on 15 April 2031."
    stand = Stand(tmp_path)
    stand.run(1, sentence, joined(sentence, ("15 April 2031.", "starts", None)))
    row = next(r for r in assertion_rows(stand.env) if r["relation_key"] == "member_of")
    assert (row["time_kind"], row["valid_from"], row["as_written"]) == ("starts", "2031-04-15", "15 April 2031.")


# ---- a year inferred from the document's own date is openly inferred


@pytest.mark.parametrize("header,written,day", [
    ("28 December 2019", "15 January", "2020-01-15"),              # the turn of the year, forwards
    ("9 January 2020", "20 December", "2019-12-20"),               # and backwards
    ("12 March 2019", "15 April", "2019-04-15")])
def test_a_deadline_without_a_year_is_read_from_the_documents_own_date_and_says_so(tmp_path, header, written, day):
    sentence = f"Berik will hand in the report by {written}."
    run = Stand(tmp_path).run(1, f"{header}\n\n{sentence}", letter(sentence, written), note_date=header)
    evidence = facts(run)["due_date"]["evidence"]
    assert evidence["dates"][0]["resolved"] == day and "year_inferred" in evidence["marks"]
    assert evidence["yearQualifier"] == {"written": written, "year": int(day[:4]), "basis": "document_date"}


@pytest.mark.parametrize("header,line,written,reading", [
    ("17 January", "Minutes of 17 January 2019.", "17 January 2019", None),
    ("17 января", "Протокол от 17 января 2019 года.", "17 января 2019 года", None),
    ("17 қаңтар", "2019 жылғы 17 қаңтар хаттамасы.", "2019 жылғы 17 қаңтар", {"year": 2019, "month": 1, "day": 17}),
    ("17. Januar", "Protokoll vom 17. Januar 2019.", "17. Januar 2019", {"year": 2019, "month": 1, "day": 17}),
    ("today", "Written on 17 January 2019.", "17 January 2019", None)])
def test_the_meetings_own_full_date_gives_the_header_its_year(tmp_path, header, line, written, reading):
    run = own_day_run(tmp_path, header, line, written, reading)
    assert run.batch["source"]["reference"]["document_date"] == "2019-01-17"
    assert facts(run)["due_date"]["evidence"]["dates"][0]["resolved"] == "2019-04-15"


@pytest.mark.parametrize("about,day", [("C-NOTE", "2019-01-17"), ("own", "2019-01-17"), ("other", None)])
def test_only_a_date_about_the_note_or_its_meeting_completes_the_header(about, day):
    refs = reference_mod.resolve_references("17 January", False, COPIED)
    items = [obj("own", "meeting", "Board meeting", "q", match="M-REC"), obj("other", "meeting", "Founding meeting", "q"),
             date("d", about, "17 January 2019", "holds_at", "q")]
    assert reference_mod.complete(refs, items).document_date == day


@pytest.mark.parametrize("others", [["5 May 2016"], ["17 January 2016", "17 January 2019"]])
def test_another_day_of_the_document_is_never_taken_for_the_day_the_header_writes(tmp_path, others):
    """The earlier meeting a letter speaks of is not the letter's day; two years that both fit leave the year open."""
    sentence = "Berik will hand in the report by 15 April."
    lines = [f"The last meeting was on {day}." for day in others]
    text = "\n\n".join(["17 January", *lines, sentence])
    items = [*letter(sentence, "15 April")]
    for n, (day, line) in enumerate(zip(others, lines)):
        items += [obj(f"m{n}", "meeting", f"Meeting {n}", line), date(f"d{n}", f"m{n}", day, "holds_at", line)]
    run = Stand(tmp_path).run(1, text, items, note_date="17 January")
    assert run.batch["source"]["reference"]["document_date"] is None
    assert claim_of(run, "due_date")["unresolved"] is True


@pytest.mark.parametrize("header,other", [
    ("today", "5 May 2016"), ("сегодня", "5 мая 2016 года"), ("17 January", "17 January 2009"), ("17 января", "17 января 2009 года")])
def test_a_header_that_fits_another_meetings_day_is_not_shown_to_be_that_day(tmp_path, header, other):
    """`today` fits every day and `17 January` fits one of every year: the date of another meeting is still not the document's own."""
    line, sentence = f"The founding meeting was on {other}.", "Berik will hand in the report by 15 April."
    items = [*letter(sentence, "15 April"), obj("m", "meeting", "Founding meeting", line), date("d", "m", other, "holds_at", line)]
    run = Stand(tmp_path).run(1, "\n\n".join([header, line, sentence]), items, note_date=header)
    assert run.batch["source"]["reference"]["document_date"] is None
    assert claim_of(run, "due_date")["unresolved"] is True and "date_unresolved" in facts(run)["due_date"]["evidence"]["marks"]


@pytest.mark.parametrize("header,written,reading", [
    ("17 қаңтар", "2019 жылғы 5 ақпан", {"year": 2019, "month": 2, "day": 5}), ("17. Januar", "5. Februar 2019", {"year": 2019, "month": 2, "day": 5}),
    ("17 қаңтар", "2019 жылғы 17 ақпан", {"year": 2019, "month": 2, "day": 17})])
def test_a_header_the_closed_tables_cannot_read_still_needs_its_own_day_and_month(tmp_path, header, written, reading):
    run = own_day_run(tmp_path, header, f"{written}: Berik wrote this.", written, reading)
    assert run.batch["source"]["reference"]["document_date"] is None and claim_of(run, "due_date")["unresolved"] is True


@pytest.mark.parametrize("header", [None, "2019 жылғы 17 қаңтар"])
def test_the_date_of_an_earlier_meeting_is_not_taken_for_the_documents_own(tmp_path, header):
    """A letter with no date, or with one the closed tables cannot read, that speaks of a meeting of 2016 was not written in 2016."""
    line, sentence = "The last meeting was on 5 May 2016.", "Berik will hand in the report by 15 April."
    items = [*letter(sentence, "15 April"), obj("m", "meeting", "Last meeting", line), date("d", "m", "5 May 2016", "holds_at", line)]
    run = Stand(tmp_path).run(1, "\n\n".join([header or "A letter", line, sentence]), items, note_date=header)
    assert run.batch["source"]["reference"]["document_date"] is None and claim_of(run, "due_date")["unresolved"] is True
    assert next(r["value"] for r in run.batch["claims"] if r["relation"] == "date") == {"date": "5 May 2016"}      # the meeting keeps its own day


def test_a_chat_lines_own_full_date_still_dates_the_words_in_it(tmp_path):
    sentence = "2019-03-05: Berik will hand in the report завтра."
    items = [*letter(sentence, "завтра"), date("d", "v", "2019-03-05", "holds_at", sentence)]
    run = Stand(tmp_path).run(1, sentence, items)
    claim = claim_of(run, "due_date")
    assert "unresolved" not in claim and claim["time"] == [{"as_written": "2019-03-05", "kind": "holds_at"}]
    entry = next(d for d in facts(run)["due_date"]["evidence"]["dates"] if d["kind"] == "value")
    assert entry["resolved"] == "2019-03-06" and entry["rule"] == "time_mention"


# ---- the meeting's own day


def meeting_run(tmp_path, header, items=(), body="Weekly meeting, {}.\n\nThe Alder team met."):
    from extraction_support import answer, make_note, params
    from kos_graph.extraction import model as model_mod, run as run_mod
    stand = Stand(tmp_path)
    raw = make_note(stand.reader, "m", body.format(header), doc_type="meeting_notes", title="Weekly meeting", date=header)
    p = params(stand.env.store, model_mod.InjectedSource([answer(*items)]), stand.reader)
    run = run_mod.process_note(p, content_id=CIDS[1], note=raw, epoch=0, file="F1", modified_at=COPIED)
    run_mod.complete_handoff(p, run, stand.env.enter([run.batch], run=run.run))
    return stand, run


@pytest.mark.parametrize("by_model", [False, True])
def test_the_day_of_an_archive_meeting_is_kept_as_written_and_marked_without_a_year(tmp_path, by_model):
    quote = "Weekly meeting, 17 January."
    items = [obj("m", "meeting", "Weekly meeting", quote, match="M-REC"), date("d", "m", "17 January", "holds_at", quote)] if by_model else []
    stand, run = meeting_run(tmp_path, "17 January", items)
    rows = [r for r in assertion_rows(stand.env) if r["relation_key"] == "date"]
    assert rows and {(r["value_kind"], r["value"], r["as_written"]) for r in rows} == {("text", "17 January", "17 January")}
    evidence = [f["evidence"] for f in run.draft["claimEvidence"]["facts"] if f["relation"] == "date"]
    assert evidence and all(e["marks"] == ["date_unresolved"] and e["asWritten"] == "17 January" for e in evidence)


def test_a_header_line_that_holds_no_date_is_not_shown_as_the_meetings_date(tmp_path):
    stand, _ = meeting_run(tmp_path, "not stated")
    assert not [r for r in assertion_rows(stand.env) if r["relation_key"] == "date"]


# ---- notes already in a graph


def test_a_fill_from_an_older_draft_does_not_reuse_the_year_of_the_copy():
    older = {"reference": {"document_date": {"as_written": "17 января", "resolved": "2027-01-17"},
                           "meeting_date": {"as_written": "17 января", "resolved": "2027-01-17"},
                           "modified_at": {"as_written": COPIED, "resolved": COPIED}}, "items": []}
    refs = reference_mod.of_draft(json.loads(json.dumps(older)))
    assert (refs.document_as_written, refs.document_date, refs.meeting_date, refs.modified_at) == ("17 января", None, None, COPIED)
    older["reference"]["document_date"] = {"as_written": "17 января 2019", "resolved": "2019-01-17"}
    assert reference_mod.of_draft(older).document_date == "2019-01-17"


@pytest.mark.parametrize("kind", ["holds_at", "starts"])
def test_a_fill_keeps_the_day_a_staged_answers_own_dated_line_gave(kind):
    header = "2019 жылғы 17 қаңтар"
    draft = {"reference": {"document_date": {"as_written": header, "resolved": "2019-01-17"},
                           "meeting_date": {"as_written": None, "resolved": None}, "modified_at": {"as_written": COPIED, "resolved": COPIED}},
             "items": [{"id": "m", "key": "roots:m", "kind": "object", "type": "meeting", "name": "Kickoff"},
                       {"id": "d", "key": "links:d", "kind": "date", "about": "m", "about_key": "roots:m", "as_written": header,
                        "date_kind": kind, "reading": {"year": 2019, "month": 1, "day": 17}}]}
    assert reference_mod.of_draft(draft).document_date == "2019-01-17"
