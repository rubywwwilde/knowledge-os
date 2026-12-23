"""SPEC-330 point 2: a year that no cited line puts beside the day is a mark, by digits and position only; the mark is set again
from the final citations. Every text is invented."""

from __future__ import annotations

import pytest

from kos_search import answer as answer_module
from kos_search import claim_evidence
from kos_search.answer import check

HEADER = "2025-02-14 · Camp"
BODY = "Registration closes on 15 февраля."


def apart(statement, *lines, skip=frozenset()):
    return claim_evidence.years_apart(statement, list(lines), skip)


# -- the year rule: one case for each clause of the text ---------------------------------------------------------------------------


def test_a_year_beside_a_day_that_no_cited_line_puts_together_is_counted():
    assert apart("Registration closes on 15 февраля 2025.", HEADER, BODY) == 1


@pytest.mark.parametrize("line", ["Registration closes on 15 февраля 2025.", "Registration closes on 2025, 15 февраля", "deadline 15.02.2025"])
def test_a_line_that_writes_the_year_beside_the_day_removes_the_count(line):
    assert apart("Registration closes on 15 февраля 2025.", line) == 0


def test_a_year_with_no_day_beside_it_is_not_counted():
    assert apart("The camp ran in 2025 for two weeks.", BODY) == 0


def test_at_most_one_word_may_lie_between_the_year_and_the_day():
    assert apart("On 15 or so in 2025 it closed.", BODY) == 0          # three words between: not beside
    assert apart("On 15 of 2025 it closed.", BODY) == 1                # one word between: beside
    assert apart("On 15 of 2025 it closed.", "15 of 2025") == 0
    assert apart("It closed 15 февраля 2025.", "It closed 15 февраля") == 1


def test_in_an_all_digit_date_the_year_stands_beside_both_other_runs():
    # without the clause the line's year would stand beside the month only, and the statement's day would look unmatched
    assert apart("Registration closes on 15 февраля 2025.", "deadline 15.02.2025") == 0
    assert apart("Registration closes on 15 февраля 2025.", "deadline 2025-02-15") == 0
    assert apart("Registration closes on 15 февраля 2025.", "deadline 02/15/2025") == 0
    assert apart("deadline 15.02.2025", "Registration closes on 15 февраля 2025.") == 1     # its month digit has no line that puts it beside the year
    assert apart("Registration closes on 15 февраля 2025.", "deadline 15.02-2025") == 1       # not one separator: not a date of three runs


def test_a_year_outside_1900_to_2099_and_a_day_outside_1_to_31_are_not_read():
    assert apart("On 15 февраля 1850.", BODY) == 0
    assert apart("On 45 февраля 2025.", BODY) == 0
    assert apart("On 15 февраля 2100.", BODY) == 0


def test_a_year_shown_with_its_year_qualifier_is_skipped():
    assert apart("Registration closes on 15 февраля 2025.", HEADER, BODY, skip={"2025"}) == 0


# -- the mark, on the check of the answer ------------------------------------------------------------------------------------------


def one(text, passages, query="When does registration close?", meaning=None, evidence=None, cites=(1,)):
    parsed = {"answerable": True, "missing": "", "statements": [{"text": text, "cites": list(cites)}]}
    return check(parsed, passages, query, meaning=meaning)


PASSAGES = [{"n": 1, "text": BODY, "context": HEADER}, {"n": 2, "text": "Registration closes on 15 февраля 2025.", "context": "Notice"}]


def test_the_statement_gets_number_not_in_cited_when_no_cited_line_has_the_year_beside_the_day():
    marked = one("Registration closes on 15 февраля 2025.", PASSAGES)["kept"][0]
    assert marked["marks"] == ["number_not_in_cited"]
    assert one("Registration closes on 15 февраля 2025.", PASSAGES, cites=(2,))["kept"][0]["marks"] == []
    assert one("Registration closes on 15 февраля.", PASSAGES)["kept"][0]["marks"] == []


def test_a_year_in_the_context_header_beside_its_own_day_counts_as_a_cited_line():
    passages = [{"n": 1, "text": BODY, "context": "Notice of 15 февраля 2025"}]
    assert one("Registration closes on 15 февраля 2025.", passages)["kept"][0]["marks"] == []


def supported(items, missing):
    return items, {"state": "done", "missingVerdict": None}


def recited(cites):
    def meaning(items, missing):
        return [{**item, "cites": list(cites), "marks": [*item["marks"], "recited"]} for item in items], {"state": "done", "missingVerdict": None}
    return meaning


def test_the_mark_goes_when_the_check_gives_a_citation_that_has_the_year_beside_the_day():
    got = one("Registration closes on 15 февраля 2025.", PASSAGES, meaning=recited([2]))["kept"][0]
    assert got["cites"] == [2] and "number_not_in_cited" not in got["marks"] and "recited" in got["marks"]


def test_the_mark_appears_when_the_check_moves_the_statement_to_a_citation_without_the_year_beside_the_day():
    got = one("Registration closes on 15 февраля 2025.", PASSAGES, cites=(2,), meaning=recited([1]))["kept"][0]
    assert got["cites"] == [1] and "number_not_in_cited" in got["marks"] and "recited" in got["marks"]


def test_the_mark_stays_when_the_final_citations_still_lack_the_year_and_is_not_doubled():
    got = one("Registration closes on 15 февраля 2025.", PASSAGES, meaning=recited([1]))["kept"][0]
    assert got["marks"].count("number_not_in_cited") == 1


def test_a_changed_mark_is_written_again_with_the_count_of_years_apart(monkeypatch):
    seen = []

    class Writer:
        def candidate(self, *args): pass

        def event(self, block, ordinal, **fields):
            if block == "ANSWER_MARKED":
                seen.append(fields)

    monkeypatch.setattr(answer_module.trace, "writer", lambda: Writer())
    one("Registration closes on 15 февраля 2025.", PASSAGES, meaning=recited([2]))
    assert [f["years_apart"] for f in seen] == [1, 0] and "number_not_in_cited" in seen[0]["marks"] and "number_not_in_cited" not in seen[1]["marks"]
