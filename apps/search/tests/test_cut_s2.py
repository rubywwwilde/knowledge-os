"""SPEC-097 part S2 (AC-10): a format-2 note's cards land on the unit of each quote, a gisted section has a card, a unit's context
carries the gist of its section, and typed mentions give terms. The notes come from the pipeline's base generator and are read by
the real harness reader."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "scenarios"))

from spec097_base_generator import make_note  # noqa: E402

from kos_search.cut import LIMIT, cut_note  # noqa: E402

FILLER = ("The harbour crew logged every mooring line and every fender they checked that day. " * 40).strip()


def source_of(*parts):
    return "\n\n".join(parts) + "\n"


def cards_of(cut, kind):
    return [card for card in cut.cards if card.type == kind]


def unit_holding(cut, needle, source):
    position = source.encode().index(needle.encode())
    return next(u for u in cut.units if u.source_start <= position < u.source_end)


LONG = source_of("# Harbour log", "Mara opened the log on 3 March.", FILLER, "Late in the day Arman agreed to order the ropes.",
                 "## Winter", "The crane was serviced in December.")
CUTS = [0, LONG.index("## Winter")]
SECTIONS = [dict(level=1, title="Harbour log", anchor_fragment=1, gist="The harbour crew keep a daily log.",
                 keywords=["log", "mooring", "fenders", "extra"]),
            dict(level=2, title="Winter", anchor_fragment=2, gist="The crane is serviced in winter.", keywords=["crane"])]


def make(**more):
    args = dict(cuts=CUTS, sections=SECTIONS,
                points=[dict(statement="Mara opened the log.", quotes=["Mara opened the log"])],
                topics=[dict(title="Servicing", description="Winter service.", keywords=["crane"],
                             quotes=["Late in the day Arman", "The crane was serviced"]),
                        dict(title="Ropes", description="Ordering ropes.", keywords=["rope"], quotes=["order the ropes"]),
                        dict(title="Third", description="x", keywords=["x"], quotes=["Late in the day"])],
                outcomes=[dict(kind="agreement", statement="Arman orders ropes.", actor="Arman",
                               quotes=["Arman agreed to order the ropes"])],
                mentions=[dict(name="Mara", type="person", quotes=["Mara"]), dict(name="Arman", quotes=["Arman"]),
                          dict(name="Harbour", type="place", quotes=["harbour"])])
    args.update(more)
    return make_note(LONG, **args)


def test_each_card_targets_the_unit_that_holds_the_start_of_its_quote():
    cut = cut_note(make())
    assert cut.reader == "semantic" and len(cut.units) > 2         # the long fragment is several units
    point = cards_of(cut, "brief")
    assert [c.card_id.split(".")[0] for c in point] == ["b1"]
    assert point[0].unit_id == unit_holding(cut, "Mara opened the log", LONG).unit_id
    assert point[0].card_id == f"b1.{point[0].unit_id}"
    outcome = cards_of(cut, "outcome")[0]
    assert outcome.unit_id == unit_holding(cut, "Arman agreed to order", LONG).unit_id
    # a topic quoted in two fragments has a card on each of its two units
    contents = [c for c in cards_of(cut, "contents") if c.card_id.startswith("t1.")]
    assert {c.unit_id for c in contents} == {unit_holding(cut, "Late in the day Arman", LONG).unit_id,
                                              unit_holding(cut, "The crane was serviced", LONG).unit_id}
    assert len({c.card_id for c in cut.cards}) == len(cut.cards)


def test_every_unit_that_holds_a_range_start_has_a_card_and_no_card_names_another_unit():
    cut = cut_note(make())
    ids = {unit.unit_id for unit in cut.units}
    assert all(card.unit_id in ids for card in cut.cards if card.type != "note")
    carded = {card.unit_id for card in cut.cards if card.type in ("brief", "contents", "outcome")}
    for needle in ("Mara opened the log", "Late in the day Arman", "The crane was serviced", "order the ropes"):
        assert unit_holding(cut, needle, LONG).unit_id in carded


def test_a_gisted_section_has_a_section_card_on_its_first_unit():
    cut = cut_note(make())
    sections = cards_of(cut, "section")
    assert [c.card_id for c in sections] == ["section-s1", "section-s2"]
    assert sections[0].text == "Harbour log · The harbour crew keep a daily log. · log, mooring, fenders, extra"
    assert sections[0].unit_id == cut.units[0].unit_id
    assert sections[1].unit_id == next(u for u in cut.units if u.anchor == "mdfy-v3-0-f2").unit_id


def test_a_unit_context_carries_the_gist_the_section_keywords_and_at_most_two_topic_titles():
    cut = cut_note(make())
    first = cut.units[0]
    assert "The harbour crew keep a daily log." in first.context
    assert "log, mooring" not in first.context and "extra" not in first.context     # at most 3 keywords, joined one by one
    assert first.context.split(" · ").count("extra") == 0
    ropes = unit_holding(cut, "Late in the day Arman", LONG)
    titles = [t for t in ("Servicing", "Ropes", "Third") if t in ropes.context]
    assert titles == ["Servicing", "Ropes"]                      # three topics start here: two are borrowed, in header order
    winter = next(u for u in cut.units if u.anchor == "mdfy-v3-0-f2")
    assert "The crane is serviced in winter." in winter.context and "crane" in winter.context
    assert "Servicing" in winter.context                         # t1's second range starts in this unit
    assert "rope" not in ropes.context.replace("Ropes", "")      # a topic's own keywords are no longer borrowed


def test_typed_mentions_give_terms_untyped_ones_give_none():
    meta = cut_note(make()).meta
    assert ("people", "mara") in meta.terms and ("places", "harbour") in meta.terms
    assert not any(term[1] == "arman" for term in meta.terms)


def test_a_format_1_style_note_without_at_is_not_given_range_cards():
    # the cut asks the reader's version: a note the reader calls version 1 keeps today's cards (covered by test_cut_s0)
    cut = cut_note(make())
    assert cut.dropped_units == 0 and cut.moved_cards == 0


def test_a_range_in_a_dropped_heading_only_fragment_counts_for_the_next_kept_unit():
    source = source_of("# Log", "Intro text about the log of the day.", "## Weather", "Mara noted the wind in the morning.")
    cuts = [0, source.index("## Weather"), source.index("Mara noted")]
    sections = [dict(level=1, title="Log", anchor_fragment=1), dict(level=2, title="Weather", anchor_fragment=2)]
    raw = make_note(source, cuts=cuts, sections=sections,
                    points=[dict(statement="The weather section is titled.", quotes=["## Weather"]),
                            dict(statement="Mara noted wind.", quotes=["Mara noted the wind"])])
    cut = cut_note(raw)
    assert cut.dropped_units == 1 and cut.moved_cards == 1
    cards = {c.card_id.split(".")[0]: c for c in cards_of(cut, "brief")}
    assert cards["b1"].unit_id == cards["b2"].unit_id == next(u for u in cut.units if u.anchor == "mdfy-v3-0-f3").unit_id
    assert cards["b1"].card_id == f"b1.{cards['b1'].unit_id}"
    assert not any("mdfy-v3-0-f2" in card.card_id for card in cut.cards)


def test_moved_cards_counts_cards_not_ranges():
    source = source_of("# Log", "Intro text about the log of the day.", "## Weather", "Mara noted the wind in the morning.")
    cuts = [0, source.index("## Weather"), source.index("Mara noted")]
    sections = [dict(level=1, title="Log", anchor_fragment=1), dict(level=2, title="Weather", anchor_fragment=2)]
    raw = make_note(source, cuts=cuts, sections=sections,
                    points=[dict(statement="Weather twice.", quotes=["## Weather", "Weather"])])
    cut = cut_note(raw)
    assert cut.dropped_units == 1 and cut.moved_cards == 1
