"""SPEC-097 part S0 (amended): the section path where the header knows the heading, bounded borrowed text, heading-only
fragments dropped only when their titles reach the next kept unit, one card per entry on a unit, and the cut's log counters.

The module's harness reader has its own tests; here the cut's reading of a header is under test, so a stub reader hands
over an invented note's header, source and fragments."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import pytest
import yaml

from kos_search import cut as cut_module
from kos_search import readers, store
from kos_search.cut import cut_note

DIGEST = "sha256:" + "ab" * 32


def build(parts, header_extra, monkeypatch):
    """`parts`: [(anchor, source text)]. Returns the note bytes, with a stub reader that accepts it."""
    source = "".join(text for _, text in parts).encode()
    header = {"kind": "text", "enrich_format_version": 1, "sha256": DIGEST, "source_sha256": DIGEST,
              "title": "Invented log", **header_extra}
    front = b"---\n" + yaml.safe_dump(header, sort_keys=False, allow_unicode=True).encode() + b"---\n\n"
    raw = front + source
    fragments, at = [], 0
    for anchor, text in parts:
        width = len(text.encode())
        fragments.append({"id": anchor, "source_start_byte": at, "source_end_byte": at + width,
                          "note_start_byte": len(front) + at, "note_end_byte": len(front) + at + width})
        at += width
    real = readers.load

    class Accept:
        @staticmethod
        def read_note(_raw):
            return {"header": header, "source": source, "fragments": fragments}

    monkeypatch.setattr(readers, "load", lambda name: Accept if name == "harness" else real(name))
    monkeypatch.setattr(cut_module.readers, "load", readers.load)
    monkeypatch.setattr(cut_module, "_versioned_harness", lambda _raw, _header: True)
    return raw


def section(number, level, title, anchor, title_from="line"):
    return {"id": f"s{number}", "level": level, "title": title, "anchor": anchor, "title_from": title_from,
            "title_range": [0, 1]}


def topic(number, title, anchor, keywords):
    return {"id": f"t{number}", "title": title, "description": f"About {title}.", "keywords": keywords, "anchors": [anchor]}


def card(cut, card_id):
    return next(c for c in cut.cards if c.card_id == card_id)


def rerank_context(unit):
    return json.loads(unit.semantic).get("rerankContext")


DATED = "---\ndate: 2026-03-01\n---\n\n"
def A(number):
    return f"mdfy-v3-0-f{number}"


def anchored(*texts):
    return [(A(number), text) for number, text in enumerate(texts, 1)]


def contexts(cut):
    return {unit.unit_id: unit.context for unit in cut.units}


def kept_anchors(cut):
    return [unit.anchor for unit in cut.units]


def cards_by_id(cut):
    return {c.card_id: c.unit_id for c in cut.cards if c.type != "note"}


def assert_cards_follow_rank(cut):
    """No card id names a dropped anchor; rank links each card to its entry (`rank.py` `repeated_semantic_cards`);
    no entry has two cards on one unit."""
    from kos_search.rank import _semantic_card_ref
    seen = set()
    units = {unit.unit_id for unit in cut.units}
    for c in cut.cards:
        if c.type == "note":
            continue
        entry, anchor = _semantic_card_ref(c.card_id)
        assert c.unit_id in units and (c.unit_id == anchor or c.unit_id.startswith(anchor + ".")), c
        assert (entry, c.unit_id) not in seen, c
        seen.add((entry, c.unit_id))


LOG = anchored("# Log\n\nIntro text here.\n", "## March\n", "Body of march.\n", "## April\n\nBody of april.\n", "## May\n")


def log_note(monkeypatch, **extra):
    sections = [section(1, 1, "Harbour log", A(1)), section(2, 2, "Model March", A(2), "model"),
                section(3, 2, "\u00a71", A(4), "none"), section(4, 2, "May again", A(5))]
    return build(LOG, {"sections": sections, "summary_points": [
        {"id": "b1", "anchors": [A(2)], "statement": "March opens the spring plan in the harbour."},
        {"id": "b2", "anchors": [A(5)], "statement": "May closes the plan with the final count."}], **extra}, monkeypatch)


def test_the_cut_version_is_the_earlier_value_plus_one():
    assert store.CUT_VERSION == 10 + 1 + 1 + 1 + 1 + 1 + 1     # S0 raised it to 11, S2 (SPEC-097) to 12, a described recording's clean text to 13, a converted note's tables and escapes (SPEC-106) to 14, units bounded in bytes to 15, every heading above a unit to 16


def test_the_context_holds_the_section_path_with_model_titles_and_leaves_out_a_replaced_title(monkeypatch):
    cut = cut_note(log_note(monkeypatch))
    by_id = contexts(cut)
    assert by_id[A(1)] == "Invented log \u00b7 Harbour log"                      # note title, then the level-1 section
    assert by_id[A(3)] == "Invented log \u00b7 Harbour log \u00b7 Model March"        # the model title, not the literal "March"
    assert by_id[A(4)] == "Invented log \u00b7 Harbour log \u00b7 April"        # `title_from: none`: the source's own heading, not \u00a71


def test_without_sections_the_literal_heading_path_is_kept(monkeypatch):
    cut = cut_note(build(LOG, {}, monkeypatch))
    assert contexts(cut)[A(3)] == "Invented log \u00b7 Log \u00b7 March"


def test_a_level_one_section_closes_the_level_two_before_it_and_model_titles_differ_from_the_headings(monkeypatch):
    parts = anchored("# One\n\nText.\n", "## Inner\n\nMore text.\n", "# Two\n\nLater text.\n")
    sections = [section(1, 1, "Alpha", A(1), "model"), section(2, 2, "Beta", A(2), "model"), section(3, 1, "Gamma", A(3), "model")]
    cut = cut_note(build(parts, {"sections": sections}, monkeypatch))
    assert contexts(cut) == {A(1): "Invented log \u00b7 Alpha", A(2): "Invented log \u00b7 Alpha \u00b7 Beta", A(3): "Invented log \u00b7 Gamma"}


def test_a_map_that_stops_before_later_literal_headings_gives_the_literal_path_there(monkeypatch):
    parts = anchored("# Log\n\nIntro.\n", "## July\n\nJuly text.\n", "## August\n\nAugust text.\n", "More august text.\n")
    sections = [section(1, 1, "Model log", A(1), "model"), section(2, 2, "Model July", A(2), "model")]
    cut = cut_note(build(parts, {"sections": sections}, monkeypatch))
    by_id = contexts(cut)
    assert by_id[A(2)] == "Invented log \u00b7 Model log \u00b7 Model July"       # the header knows July's heading
    assert by_id[A(3)] == "Invented log \u00b7 Log \u00b7 August"                  # it does not know August: the source's own path
    assert by_id[A(4)] == "Invented log \u00b7 Log \u00b7 August"


def test_front_matter_before_the_title_does_not_hide_the_model_title_from_a_fragment_without_a_row(monkeypatch):
    parts = anchored(DATED + "# Title\n\nIntro.\n", "Body text without a row.\n")
    cut = cut_note(build(parts, {"sections": [section(1, 1, "Model title", A(1), "model")]}, monkeypatch))
    assert contexts(cut)[A(2)] == "Invented log \u00b7 Model title"       # not the literal "Title"
    assert contexts(cut)[A(1)] == "Invented log \u00b7 Model title"


def test_leading_blank_lines_before_the_title_do_not_hide_the_model_title(monkeypatch):
    parts = anchored("\n\n# Title\n\nIntro.\n", "Body text without a row.\n")
    cut = cut_note(build(parts, {"sections": [section(1, 1, "Model title", A(1), "model")]}, monkeypatch))
    assert set(contexts(cut).values()) == {"Invented log \u00b7 Model title"}


def test_a_stale_row_that_opens_with_a_paragraph_does_not_claim_the_next_heading_it_never_mapped(monkeypatch):
    parts = anchored("# Log\n\nIntro.\n", "July wrap-up text.\n\n## August\n\nAugust text.\n", "More august text.\n")
    sections = [section(1, 1, "Model log", A(1), "model"), section(2, 2, "July wrap-up", A(2), "model")]
    cut = cut_note(build(parts, {"sections": sections}, monkeypatch))
    assert contexts(cut)[A(3)] == "Invented log \u00b7 Log \u00b7 August"


def test_a_lead_row_that_opens_with_text_does_not_claim_a_later_heading(monkeypatch):
    parts = anchored("Notes.\n\n## Budget\n\nBudget text.\n", "More budget text.\n")
    cut = cut_note(build(parts, {"sections": [section(1, 1, "Weekly notes", A(1), "model")]}, monkeypatch))
    assert contexts(cut)[A(2)] == "Invented log \u00b7 Budget"


def test_a_missing_frozen_digest_file_fails_the_sample_check(monkeypatch):
    monkeypatch.setenv("KOS_SEARCH_SPEC097_BEFORE", "/nonexistent/cut-before.json")
    with pytest.raises(AssertionError):
        frozen_digests(os.environ["KOS_SEARCH_SPEC097_BEFORE"])


def test_a_level_three_row_is_ignored_in_the_path(monkeypatch):
    parts = anchored("# One\n\nText.\n", "## Mid\n\nMid text.\n", "More text after.\n")
    sections = [section(1, 1, "Alpha", A(1), "model"), section(2, 2, "Beta", A(2), "model"),
                section(3, 3, "Deep model title", A(3), "model")]
    cut = cut_note(build(parts, {"sections": sections}, monkeypatch))
    assert contexts(cut)[A(3)] == "Invented log \u00b7 Alpha \u00b7 Beta"


def test_a_unit_borrows_at_most_two_topic_titles_and_three_keywords_in_header_order(monkeypatch):
    parts = anchored("# One\n\nText of the only fragment.\n")
    topics = [topic(n, f"Topic {n}", A(1), [f"k{n}a", f"k{n}b"]) for n in range(1, 6)]
    cut = cut_note(build(parts, {"sections": [section(1, 1, "One", A(1))], "topics": topics}, monkeypatch))
    (unit,) = cut.units
    assert unit.context == "Invented log \u00b7 One \u00b7 Topic 1 \u00b7 Topic 2 \u00b7 k1a \u00b7 k1b \u00b7 k2a"
    metadata = json.loads(unit.semantic)["fragment"]["metadata"]
    assert metadata["keywords"] == [f"k{n}{x}" for n in range(1, 6) for x in "ab"]      # what callers get is unchanged
    assert metadata["topicIds"] == [f"t{n}" for n in range(1, 6)]


def test_the_rerank_context_takes_the_section_path_and_bounds_its_keywords(monkeypatch):
    parts = anchored(DATED + "# One\n\nText of the only fragment.\n")
    topics = [{"id": "t1", "title": "  ", "keywords": ["a", "b", "c", "d"], "anchors": [A(1)]}]
    cut = cut_note(build(parts, {"sections": [section(1, 1, "Model One", A(1), "model")], "topics": topics}, monkeypatch))
    assert rerank_context(cut.units[0]) == "Invented log \u00b7 Model One \u00b7 a \u00b7 b \u00b7 c\nSource date: 2026-03-01"


def test_the_rerank_context_with_a_topic_title_is_unchanged(monkeypatch):
    parts = anchored(DATED + "# One\n\nText of the only fragment.\n")
    cut = cut_note(build(parts, {"sections": [section(1, 1, "Model One", A(1))],
                                 "topics": [topic(1, "Topic 1", A(1), ["k"])]}, monkeypatch))
    assert rerank_context(cut.units[0]) == "Invented log \u00b7 Topic 1\nSource date: 2026-03-01"


def test_a_heading_only_fragment_whose_section_is_in_the_next_units_path_is_dropped_and_its_cards_move(monkeypatch):
    cut = cut_note(log_note(monkeypatch))
    assert kept_anchors(cut) == [A(1), A(3), A(4), A(5)]            # A(2) dropped; the last fragment keeps its unit
    assert next(u for u in cut.units if u.anchor == A(3)).text.strip() == "Body of march."
    assert (cut.dropped_units, cut.moved_cards) == (1, 1)
    assert cards_by_id(cut)["b1." + A(3)] == A(3) and "b1." + A(2) not in cards_by_id(cut)
    assert cards_by_id(cut)["b2." + A(5)] == A(5)
    assert_cards_follow_rank(cut)


def test_a_heading_only_fragment_followed_by_a_sibling_of_its_level_keeps_its_unit(monkeypatch):
    parts = anchored("# One\n\nText.\n", "## A\n", "## B\n\nB text.\n")
    for extra in ({}, {"sections": [section(1, 1, "One", A(1)), section(2, 2, "A", A(2)), section(3, 2, "B", A(3))]}):
        cut = cut_note(build(parts, extra, monkeypatch))
        assert kept_anchors(cut) == [A(1), A(2), A(3)] and cut.dropped_units == 0


def test_a_level_three_heading_only_section_is_judged_by_the_literal_path_or_kept_under_the_map(monkeypatch):
    parts = anchored("# One\n\nText.\n", "### Deep\n", "Deep text.\n")
    literal = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(literal) == [A(1), A(3)]                    # its heading is in the next unit's literal path
    mapped = cut_note(build(parts, {"sections": [section(1, 1, "One", A(1)), section(2, 3, "Deep", A(2)),
                                                 section(3, 2, "Later", A(3))]}, monkeypatch))
    assert kept_anchors(mapped) == [A(1), A(2), A(3)]               # a level-3 row is no section: the title would be lost


def test_a_setext_heading_only_fragment_is_dropped_by_the_literal_rule(monkeypatch):
    parts = anchored("One\n===\n\nText.\n\n", "Two\n---\n", "Two text.\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(1), A(3)]


def test_comment_lines_in_a_fence_keep_their_unit(monkeypatch):
    parts = anchored("Intro.\n\n```\n", "# comment\n# other\n", "```\n\nAfter.\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(1), A(2), A(3)]


def test_a_first_fragment_of_front_matter_and_a_title_keeps_its_unit(monkeypatch):
    parts = anchored(DATED + "# One\n", "Text of one.\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(1), A(2)]


def test_a_heading_inside_a_quote_or_a_list_is_never_a_heading_only_fragment(monkeypatch):
    parts = anchored("# One\n\nText.\n", "> # quoted\n", "- # listed\n", "Tail.\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(1), A(2), A(3), A(4)]


def test_the_last_fragment_always_keeps_its_unit_and_a_run_of_them_is_decided_from_the_end(monkeypatch):
    parts = anchored("# One\n\nText.\n", "# Two\n", "## Sub\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(1), A(3)]                        # Two is in Sub's path: dropped; Sub is last: kept
    parts = anchored("# One\n\nText.\n", "## A\n", "## B\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(1), A(2), A(3)]
    parts = anchored("# One\n", "## Sub\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(2)] and cut.dropped_units == 1   # One is in Sub's literal path


def test_a_note_whose_every_fragment_is_heading_only_still_has_its_last_unit(monkeypatch):
    parts = anchored("# One\n", "# Two\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(1), A(2)]


def test_a_dropped_first_fragment_moves_its_cards_to_the_next_kept_unit(monkeypatch):
    parts = anchored("# One\n", "Text.\n")
    cut = cut_note(build(parts, {"summary_points": [{"id": "b1", "anchors": [A(1)], "statement": "One says its title."}]}, monkeypatch))
    assert kept_anchors(cut) == [A(2)] and cards_by_id(cut) == {"b1." + A(2): A(2)}
    assert_cards_follow_rank(cut)


def test_an_entry_anchored_on_a_dropped_fragment_and_the_one_after_gets_one_card_there(monkeypatch):
    parts = anchored("# One\n", "Text.\n")
    entry = {"id": "b1", "anchors": [A(1), A(2)], "statement": "One says its title and its text."}
    cut = cut_note(build(parts, {"summary_points": [entry]}, monkeypatch))
    assert cards_by_id(cut) == {"b1." + A(2): A(2)}
    assert (cut.dropped_units, cut.moved_cards) == (1, 1)
    # the order of the anchors does not change the result
    entry["anchors"] = [A(2), A(1)]
    again = cut_note(build(parts, {"summary_points": [entry]}, monkeypatch))
    assert cards_by_id(again) == {"b1." + A(2): A(2)}


def test_a_fragment_with_text_under_its_heading_is_kept(monkeypatch):
    parts = anchored("# One\n\nText.\n", "## Two\n\nMore.\n")
    cut = cut_note(build(parts, {}, monkeypatch))
    assert kept_anchors(cut) == [A(1), A(2)] and (cut.dropped_units, cut.moved_cards) == (0, 0)


def frozen_digests(path):
    """The pre-S0 unit text digests; a path that is set but names no file is a failure, not a skip."""
    assert Path(path).is_file(), f"KOS_SEARCH_SPEC097_BEFORE names no file: {path}"
    return {name: {unit[0]: unit[3] for unit in note["units"]} for name, note in json.loads(Path(path).read_text()).items()}


SAMPLES = os.environ.get("KOS_SEARCH_SPEC097_SAMPLES")
LONG_LOG = "01a25aa7-f670"
FROZEN = os.environ.get("KOS_SEARCH_SPEC097_BEFORE")   # `cut-before.json`: units of the 19 samples cut before S0


@pytest.mark.skipif(not SAMPLES, reason="the 19 invented format-1 audit samples are outside the repository")
def test_on_the_audit_samples_the_bounds_hold_cards_are_sound_and_the_long_log_drops_exactly_four():
    paths = sorted(Path(SAMPLES).glob("*.md"))
    assert len(paths) == 19
    frozen = frozen_digests(FROZEN) if FROZEN else {}
    for path in paths:
        raw = path.read_bytes()
        cut = cut_note(raw)
        header = yaml.safe_load(raw[4:raw.index(b"\n---\n", 4)])
        topic_titles = [t["title"] for t in header.get("topics", [])]
        section_titles = {row["title"] for row in header.get("sections", [])}
        section_titles |= {m.group(1).strip() for m in re.finditer(r"^#{1,6}[ \t]+(.+?)[ \t]*$", raw.decode(), re.M)}   # the literal path
        for unit in cut.units:
            parts = unit.context.split(" \u00b7 ")[1:]            # after the note title
            assert sum(1 for part in parts if part in topic_titles and part not in section_titles) <= 2, (path.name, unit.unit_id)
            assert sum(1 for part in parts if part not in topic_titles and part not in section_titles) <= 3, (path.name, unit.unit_id)
        assert_cards_follow_rank(cut)
        if FROZEN:   # the pre-S0 unit texts: only the dropped units differ
            before = frozen[path.name[:13]]
            after = {unit.unit_id: hashlib.sha1(unit.text.encode()).hexdigest()[:8] for unit in cut.units}
            assert all(before[unit_id] == digest for unit_id, digest in after.items()), path.name
            dropped = set(before) - set(after)
            assert len(dropped) == (4 if path.name.startswith(LONG_LOG) else 0), (path.name, sorted(dropped))
        if path.name.startswith(LONG_LOG):
            anchors = {unit.anchor for unit in cut.units}
            assert {f"mdfy-v3-0-f{n}" for n in range(1, 65)} - anchors == {f"mdfy-v3-0-f{n}" for n in (14, 26, 38, 50)}
            assert "mdfy-v3-0-f2" in anchors                                       # March: followed by level-2 sections
            assert cut.dropped_units == 4
            late = {unit.anchor: unit.context for unit in cut.units if unit.anchor in ("mdfy-v3-0-f62", "mdfy-v3-0-f63", "mdfy-v3-0-f64")}
            assert "August 2026" in late["mdfy-v3-0-f62"] and "October 2026" in late["mdfy-v3-0-f63"] \
                and "November 2026" in late["mdfy-v3-0-f64"]                        # their own literal path, not July's
            assert not any("July 2026" in context for context in late.values())
