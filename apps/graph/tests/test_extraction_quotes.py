"""The quote finder: exact, whitespace collapsed, absent, front matter only; unit and byte range (SPEC-069, step 10; AC-6)."""

from kos_graph.extraction import note as note_mod, quotes
from extraction_support import FRONT, StubReader, make_note

BODY = ("# Weekly sync\n\nKamila asked Timur to send the plan by Friday.\n\n"
        "They agreed   that the budget\nstays as it is.\n\nÜmit joined late, after the break.")


def read(front=FRONT):
    reader = StubReader()
    raw = make_note(reader, "q", BODY, front=front)
    return note_mod.read_note_bytes(raw, reader)


def test_an_exact_quote_is_found_with_its_fragment_and_a_byte_range_that_holds_it():
    r = read()
    found = quotes.find(r.eligible, r.fragments, "asked Timur to send the plan")
    assert found.found and found.unit == "fragment:2"
    lo, hi = found.byte_range
    assert r.source[lo:hi].decode() == "asked Timur to send the plan" == found.text


def test_whitespace_is_collapsed_when_the_exact_form_is_not_there():
    r = read()
    found = quotes.find(r.eligible, r.fragments, "They agreed that the budget stays as it is.")
    assert found.found and found.unit == "fragment:3"
    lo, hi = found.byte_range
    assert " ".join(r.source[lo:hi].decode().split()) == "They agreed that the budget stays as it is."
    assert found.text == r.source[lo:hi].decode() != "They agreed that the budget stays as it is."


def test_multibyte_text_has_byte_offsets_not_character_offsets():
    r = read()
    found = quotes.find(r.eligible, r.fragments, "joined late")
    lo, hi = found.byte_range
    assert r.source[lo:hi] == "joined late".encode() and lo > len(BODY[: BODY.index("joined")]) - 2


def test_a_quote_that_is_not_in_the_note_or_only_in_the_front_matter_is_not_found():
    r = read()
    assert not quotes.find(r.eligible, r.fragments, "Nobody wrote this sentence.").found
    assert not quotes.find(r.eligible, r.fragments, "owner_secret: front-matter-only").found
    assert not quotes.find(r.eligible, r.fragments, "   ").found
    assert quotes.find(r.eligible, r.fragments, "owner_secret").byte_range is None


def test_runs_are_searched_one_by_one_and_a_quote_never_spans_two():
    r = read()
    r.eligible.segments.clear()
    r.eligible.segments.extend([note_mod.Segment(0, 0, "alpha beta"), note_mod.Segment(11, 20, "gamma delta")])
    assert not quotes.find(r.eligible, [], "beta gamma").found
    assert quotes.find(r.eligible, [], "gamma").byte_range == (20, 25)


def test_numeric_separator_is_not_a_clause_boundary():
    reader = StubReader()
    raw = make_note(reader, "numbers", "Total 21.84. Next.\n\nДата 07.05.2031.\n\nValue ۳.۱۴.")
    r = note_mod.read_note_bytes(raw, reader)
    for text in ("Total 21", "Total 21.", "84.", "Дата 07.05", "Дата 07.05.", "2031.", "Value ۳", "Value ۳."):
        result = quotes.find(r.eligible, r.fragments, text)
        assert result.found and not result.complete_clause, text
    for text in ("Total 21.84", "Total 21.84.", "Next.", "Дата 07.05.2031", "Дата 07.05.2031.", "Value ۳.۱۴"):
        assert quotes.find(r.eligible, r.fragments, text).complete_clause, text
