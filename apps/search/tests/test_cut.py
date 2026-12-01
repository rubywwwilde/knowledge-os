"""The cutting rules (SPEC-063 AC-8, AC-9): exact slices, at most 2,000 characters, no overlap, coverage, stable unit IDs."""

from __future__ import annotations

import glob
import os
from pathlib import Path

import pytest

from kos_search.cut import cut_note
from support import (FIXTURES, table, base_csv, base_markdown, base_pptx, base_xlsx, body_region, check_units, compact_regions,
                     plain_note, speech_base_note)

GOLDEN_SPEECH = sorted((FIXTURES / "speech_v3").glob("*.md")) + sorted((FIXTURES / "speech_v2").glob("*.md"))


def ids(cut):
    return [(u.unit_id, u.note_start, u.note_end, u.text) for u in cut.units]


def twice(raw: bytes):
    first, second = cut_note(raw), cut_note(raw)
    assert ids(first) == ids(second)
    assert [(c.card_id, c.unit_id) for c in first.cards] == [(c.card_id, c.unit_id) for c in second.cards]
    return first


def test_the_golden_compact_note_is_cut_by_fragment_and_covered():
    raw = (FIXTURES / "text_v4" / "facts.md").read_bytes()
    cut = twice(raw)
    assert cut.reader == "compact" and cut.refusal is None
    check_units(raw, cut, compact_regions(raw))
    assert all(u.family == "fragment" and u.anchor.startswith("mdfy-v3-") for u in cut.units)
    assert cut.units[0].unit_id == "f1"
    assert all(u.source_start is not None for u in cut.units)
    assert {c.type for c in cut.cards} >= {"brief", "contents", "fact", "note"}
    assert all(c.unit_id in {u.unit_id for u in cut.units} for c in cut.cards if c.type != "note")


def test_the_golden_pdf_note_is_cut_by_section_with_its_pages():
    raw = (FIXTURES / "pdf_facts" / "facts.md").read_bytes()
    cut = twice(raw)
    assert cut.reader == "pdf"
    assert [u.unit_id for u in cut.units] == ["s1"]
    unit = cut.units[0]
    assert (unit.page_first, unit.page_last) == (1, 1) and unit.anchor == "mdfy-smap-0-1" and unit.decoding == "none"
    check_units(raw, cut)
    assert any(c.type == "section" and c.unit_id == "s1" for c in cut.cards)
    assert not any(c.type == "credit" for c in cut.cards)   # the fixture's credits are bare values (DEC-065): not cards


@pytest.mark.parametrize("path", GOLDEN_SPEECH, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_the_golden_speech_notes_are_cut_in_windows_of_segments(path: Path):
    raw = path.read_bytes()
    cut = twice(raw)
    assert cut.reader == "speech", cut.refusal
    from kos_search import readers

    texts = readers.load("speech").read_speech_note(raw)["segments"]
    check_units(raw, cut, speech_texts=texts)
    for unit in cut.units:
        assert unit.family == "speech" and unit.anchor == f"speech-s{unit.segment_first}" and unit.decoding == "entities"
        assert unit.end_ms - unit.start_ms <= 60_000 or unit.segment_first == unit.segment_last
    assert sorted(s for u in cut.units for s in range(u.segment_first, u.segment_last + 1)) == list(range(1, len(texts) + 1))


def test_a_base_speech_note_has_no_cards_and_windows_close_before_sixty_seconds():
    raw = speech_base_note([f"Segment {k} speaks about the quay." for k in range(1, 8)], gap_ms=20_000)
    cut = twice(raw)
    assert cut.reader == "speech" and cut.cards == []
    assert [(u.segment_first, u.segment_last) for u in cut.units] == [(1, 3), (4, 6), (7, 7)]
    assert cut.units[0].unit_id == "w1-3" and cut.units[0].start_ms == 0 and cut.units[0].end_ms == 44_000
    assert cut.units[0].text == "Segment 1 speaks about the quay. Segment 2 speaks about the quay. Segment 3 speaks about the quay."


def test_a_speech_segment_over_two_thousand_characters_is_cut_at_a_character_boundary():
    long = ("A sentence, with punctuation. " * 90).strip()
    raw = speech_base_note(["Short one.", long, "Short two."])
    cut = twice(raw)
    pieces = [u for u in cut.units if u.segment_first == 2 and u.segment_last == 2]
    assert [u.unit_id for u in pieces] == ["w2-2.1", "w2-2.2"]
    assert "".join(u.text for u in pieces) == long and all(len(u.text) <= 2000 for u in pieces)
    check_units(raw, cut)


def test_a_base_xlsx_note_has_lead_units_and_row_blocks_with_columns_and_rows():
    raw = base_xlsx()
    cut = twice(raw)
    assert cut.reader == "office"
    check_units(raw, cut, [body_region(raw)])
    first = [u for u in cut.units if u.sheet == 1 and u.family == "rows"]
    assert first[0].unit_id.startswith("sheet1.cA-C.r1-") and first[0].columns == "A-C"
    assert first[0].lead_in == "" and "| # | A | B | C |" in raw[first[0].note_start:first[0].note_end].decode()
    assert all(b.row_first == a.row_last + 1 for a, b in zip(first, first[1:])) and first[-1].row_last == 80
    later = first[1]
    assert "| # | A | B | C |" not in raw[later.note_start:later.note_end].decode()
    assert later.lead_in.splitlines()[0] == "| # | A | B | C |" and later.lead_in.splitlines()[2].startswith("| 1 |")
    assert all(u.sheet_name == "Berths" and u.anchor == "mdfy-xlsx-0-s1" for u in cut.units if u.sheet == 1)
    wide = [u.unit_id for u in cut.units if u.sheet == 2 and u.family == "rows"]
    assert wide == ["sheet2.cA-H.r1-5", "sheet2.cAA-AH.r1-5"]
    leads = [u for u in cut.units if u.family == "lead"]
    assert any(u.unit_id == "sheet1.lead1" for u in leads) and any("Shape" in u.text for u in leads)
    assert all(u.text for u in cut.units) and not any("mdfy" in u.text for u in cut.units)   # markers are no text


def test_a_base_csv_note_is_cut_into_row_blocks():
    raw = base_csv()
    cut = twice(raw)
    check_units(raw, cut, [body_region(raw)])
    assert all(u.family == "rows" and u.columns == "A-D" and u.sheet is None for u in cut.units)
    assert cut.units[0].unit_id == "csv.cA-D.r1-" + str(cut.units[0].row_last)
    assert cut.units[-1].row_last == 220 and len(cut.units) > 5


def test_a_base_pptx_note_is_cut_by_slide():
    raw = base_pptx()
    cut = twice(raw)
    check_units(raw, cut, [body_region(raw)])
    names = [u.unit_id for u in cut.units]
    assert names[0] == "lead1" and names[1] == "slide1"
    assert "slide2.1" in names and "slide2.2" in names and "slide3" in names
    slide1 = cut.units[1]
    assert slide1.slide == 1 and slide1.anchor == "mdfy-pptx-0-s1"
    assert next(u for u in cut.units if u.unit_id == "slide3").slide == 3


def test_a_markdown_note_is_cut_by_heading_with_the_heading_path_in_the_context():
    raw = base_markdown()
    cut = twice(raw)
    assert cut.reader == "fallback" and cut.refusal is None
    check_units(raw, cut, [body_region(raw)])
    by_id = {u.unit_id: u for u in cut.units}
    assert by_id["lead1"].family == "lead" and by_id["h1"].context == "Harbour"
    assert by_id["h2"].context == "Harbour · Piers" and "# not a heading" in by_id["h2"].text
    cranes = [u for u in cut.units if u.context == "Harbour · Cranes"]
    assert len(cranes) >= 2 and cranes[0].unit_id == "h3.1" and all(len(u.text) <= 2000 for u in cranes)
    assert by_id[[u.unit_id for u in cut.units if u.context == "Closing"][0]].family == "heading"


def test_a_pdf_note_without_facts_is_cut_by_headings_and_names_the_refusal():
    raw = plain_note("pdf", "# One\n\nText of the first part.\n\n# Two\n\nText of the second part.\n", sha256="f" * 64)
    cut = twice(raw)
    assert cut.reader == "fallback" and cut.refusal == "no_facts" and cut.attempted == "pdf"
    assert [u.unit_id for u in cut.units] == ["h1", "h2"]


def test_a_note_a_reader_refuses_is_cut_by_headings():
    raw = plain_note("text", "# Title\n\nBody.\n", section_map_version=4, evidence_version=2)
    cut = cut_note(raw)
    assert cut.reader == "fallback" and cut.refusal and cut.attempted == "compact"
    assert [u.unit_id for u in cut.units] == ["h1"]


def test_a_long_line_is_cut_at_a_character_boundary_without_loss():
    body = "# Head\n\n" + ("x" * 4500) + "\n"
    raw = plain_note("text", body, sha256="1" * 64)
    cut = twice(raw)
    assert [len(u.text) for u in cut.units] == [6, 2000, 2000, 500]
    assert [u.unit_id for u in cut.units] == ["h1.1", "h1.2", "h1.3", "h1.4"]
    check_units(raw, cut, [body_region(raw)])


def test_the_note_card_exists_only_for_a_note_with_a_topic_summary_or_tags():
    with_topic = plain_note("text", "# A\n\nBody.\n", topic="Pier lights", tags=["lights"])
    without = plain_note("text", "# A\n\nBody.\n")
    assert [c.card_id for c in cut_note(with_topic).cards] == ["note"]
    assert cut_note(without).cards == []


RECON = Path(os.environ.get("KOS_SEARCH_RECON_NOTES", "/nonexistent"))


@pytest.mark.skipif(not RECON.exists(), reason="the invented enriched notes are outside the repository")
def test_the_enriched_notes_outside_the_repository_keep_the_invariants():
    for name in glob.glob(str(RECON / "*.note.md")):
        raw = Path(name).read_bytes()
        cut = twice(raw)
        regions = compact_regions(raw) if cut.reader == "compact" else None
        check_units(raw, cut, regions)


@pytest.mark.skipif(not RECON.exists(), reason="the invented enriched notes are outside the repository")
def test_an_enriched_office_note_never_has_a_unit_across_two_slides_or_sheets():
    import re

    seen_slides = seen_sheets = 0
    for name in glob.glob(str(RECON / "*.note.md")):
        raw = Path(name).read_bytes()
        cut = cut_note(raw)
        for unit in cut.units:
            heads = re.findall(r"^## (Slide|Sheet) \d+", raw[unit.note_start:unit.note_end].decode(), re.M)
            assert len(heads) <= 1, (name, unit.unit_id)
            if heads and heads[0] == "Slide":
                seen_slides += 1
                assert unit.slide is not None and ".slide" in unit.unit_id
            if heads and heads[0] == "Sheet":
                seen_sheets += 1
                assert unit.sheet is not None and ".sheet" in unit.unit_id
    assert seen_slides and seen_sheets



def test_a_hidden_chart_sheet_is_a_sheet_of_its_own():
    body = ("## Sheet 1 · Berths <a id=\"mdfy-xlsx-0-s1\"></a>\n\n" + table(["A", "B"], 1, 3, "x") +
            "\n\n## Sheet 2 (chart sheet, hidden) · Plan <a id=\"mdfy-xlsx-0-s2\"></a>\n\nChart text.\n")
    cut = cut_note(plain_note("xlsx", body, sha256="a" * 64))
    last = cut.units[-1]
    assert (last.sheet, last.sheet_name, last.unit_id) == (2, "Plan", "sheet2.lead1")


def test_a_damaged_index_file_is_emptied_and_rebuilt(tmp_path):
    from kos_search.store import Index

    (tmp_path / "idx").mkdir()
    (tmp_path / "idx" / "index.sqlite3").write_bytes(b"this is not a database" * 100)
    index = Index(tmp_path / "idx").open()
    assert (index.action, index.reason) == ("emptied", "damaged")
    index.close()


def test_a_bare_value_fact_or_credit_is_not_a_card_but_a_statement_or_a_long_value_stays():
    from kos_search.cut import Card, bare_value

    assert bare_value(Card("k1", "fact", "Q3 2026", "f1")) and bare_value(Card("c", "credit", "Mira Voss", "f1"))
    assert bare_value(Card("k2", "fact", "12 · 14 · —", "f1"))                      # a separator is not a word
    assert not bare_value(Card("k3", "fact", "The ferry leaves at noon", "f1"))
    assert not bare_value(Card("c2", "credit", "The Harbour Cranes Handbook", "f1"))
    assert not bare_value(Card("b1", "brief", "Short", "f1")) and not bare_value(Card("note", "note", "Short", None))
