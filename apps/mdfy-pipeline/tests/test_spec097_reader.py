"""SPEC-097 part R (AC-5, AC-6): the reader accepts format 2 in the block-mark form AC-1 chose (B) and refuses what parts 5 and 6
refuse. Offline; the notes come from the base generator, which does not use the writer."""

from pathlib import Path
import re

import pytest

from memory_os import harness_note_reader as reader
from spec097_base_generator import make_note

SOURCE = "# Orchard\n\nPlan the orchard with Mara on 18 November.\n\n## Bees\n\nThe bees arrive in May. Mara will order them.\n"
CUTS = [0, SOURCE.index("## Bees")]
SECTIONS = [dict(level=1, title="Orchard", anchor_fragment=1),
            dict(level=2, title="Bees", anchor_fragment=2, gist="Bees come in May.", keywords=["bees"])]
ROWS = dict(points=[dict(statement="Mara plans.", quotes=["Plan the orchard with Mara"])],
            topics=[dict(title="Orchard", description="d", keywords=["k"], quotes=["Plan the orchard", "The bees arrive"])],
            outcomes=[dict(kind="promise", statement="Mara orders.", actor="Mara", quotes=["Mara will order them"])],
            mentions=[dict(name="Mara", type="person", quotes=["Mara"])])


def note(**more):
    args = dict(cuts=CUTS, sections=SECTIONS, **ROWS)
    args.update(more)
    return make_note(SOURCE, **args)


def refused(raw):
    with pytest.raises(reader.ReaderError) as caught:
        reader.read_note(raw)
    return caught.value.reason


def edit(raw, old, new, count=1):
    assert old.encode() in raw, old
    return raw.replace(old.encode(), new.encode(), count)


def test_a_format_2_note_restores_its_source_byte_for_byte():
    result = reader.read_note(note())
    assert result["version"] == 2 and result["source"] == SOURCE.encode()
    assert [f["id"] for f in result["fragments"]] == ["mdfy-v3-0-f1", "mdfy-v3-0-f2"]
    assert result["sections"][1]["gist"] == "Bees come in May."
    # a fragment's payload is what lies between the mark and the closing marker
    raw = note()
    first = result["fragments"][0]
    assert raw[first["note_start_byte"]:first["note_end_byte"]] == SOURCE.encode()[:CUTS[1]]


def test_a_one_fragment_note_with_marks_and_no_sections_has_no_navigation():
    text = "Mara: see you on the 18th.\nArman: yes.\n"
    raw = make_note(text, mentions=[dict(name="Mara", quotes=["Mara"])], points=[dict(statement="s", quotes=["see you"])])
    assert b"navigation" not in raw
    assert reader.read_note(raw)["sections"] is None


def test_a_source_without_a_final_newline_is_restored():
    text = "No newline at the end"
    result = reader.read_note(make_note(text, points=[dict(statement="s", quotes=["No newline"])]))
    assert result["source"] == text.encode()


def test_the_twin_is_byte_identical():
    here = Path(reader.__file__)
    assert here.read_bytes() == (here.parents[2] / "scenarios" / "harness_note_reader.py").read_bytes()


def test_format_1_still_reports_its_version():
    assert reader.read_note.__doc__ and "version" in reader.read_note.__doc__


@pytest.mark.parametrize("old,new,reason", [
    # R1
    ("summary: An invented work.", "summary: " + "x" * 401, "harness_summary"),
    ("enrich_format_version: 2", "enrich_format_version: 3", "harness_version_unsupported"),
    # R4: a range out of the source, wrongly ordered, a boolean, a pair of one
    ("at: [[11, 37]]", "at: [[11, 999]]", "harness_item_ranges"),
    ("at: [[11, 37]]", "at: [[37, 11]]", "harness_item_ranges"),
    ("at: [[11, 37]]", "at: [[true, 37]]", "harness_item_ranges"),
    ("at: [[11, 37]]", "at: [[11]]", "harness_item_ranges"),
    ("at: [[11, 37]]", "at: []", "harness_item_ranges"),
    ("at: [[11, 27], [64, 79]]", "at: [[64, 79], [11, 27]]", "harness_item_ranges"),
    ("at: [[11, 27], [64, 79]]", "at: [[11, 27], [11, 27]]", "harness_item_ranges"),
    # R5: anchors unlike the fragments the ranges touch
    ('anchors: ["mdfy-v3-0-f1"]\n  at: [[11, 37]]', 'anchors: ["mdfy-v3-0-f2"]\n  at: [[11, 37]]', "harness_item_anchors"),
    ('anchors: ["mdfy-v3-0-f1", "mdfy-v3-0-f2"]', 'anchors: ["mdfy-v3-0-f2", "mdfy-v3-0-f1"]', "harness_item_anchors"),
    # R6
    ("- id: b1", "- id: b2", "harness_header_entries"),
    ("  type: person", "  type: Person", "harness_header_entries"),
    ("  gist: Bees come in May.", "  gist: ''", "harness_sections"),
    # R7
    ('- "[[#^mdfy-v3-0-f2|Bees]]"', '- "[[#^mdfy-v3-0-f2|Hives]]"', "harness_navigation"),
])
def test_each_broken_copy_is_refused_with_its_reason(old, new, reason):
    assert refused(edit(note(), old, new)) == reason


def test_a_range_outside_every_eligible_run_is_refused():
    raw = make_note(SOURCE, cuts=CUTS, eligible_runs=[[0, 30]], points=[dict(statement="s", quotes=["Plan the orchard"])])
    assert reader.read_note(raw)["eligible_runs"] == [[0, 30]]
    bad = make_note(SOURCE, cuts=CUTS, eligible_runs=[[0, 20]], points=[dict(statement="s", quotes=["Plan the orchard with Mara"])])
    assert refused(bad) == "harness_item_ranges"


def test_navigation_without_sections_or_missing_with_sections_is_refused():
    bare = make_note(SOURCE, cuts=CUTS, extra=['navigation:', '- "[[#^mdfy-v3-0-f1|x]]"'])
    assert refused(bare) == "harness_navigation"
    without = re.sub(rb"navigation:\n(- .*\n)+", b"", note())
    assert refused(without) == "harness_navigation"


def test_a_title_with_a_link_character_navigates_by_its_fragment_number():
    sections = [dict(level=1, title="A ^ B", anchor_fragment=1), dict(level=2, title="Bees", anchor_fragment=2)]
    raw = make_note(SOURCE, cuts=CUTS, sections=sections)
    assert b'- "[[#^mdfy-v3-0-f1|\xc2\xa71]]"' in raw
    assert reader.read_note(raw)["sections"][0]["title"] == "A ^ B"


def test_a_contents_block_is_refused_as_present():
    raw = note()
    start = raw.index(b"<!--mdfy-v3-0-open-f1-->")
    guide = b"<!--mdfy-v3-0-guide-->\n## Contents\n<!--mdfy-v3-0-guide-end-->\n"
    assert refused(raw[:start] + guide + raw[start:]) == "harness_guide_present"


def test_marks_are_all_or_nothing_and_exactly_form_b():
    raw = note()
    assert refused(edit(raw, "^mdfy-v3-0-f2\n\n", "")) == "harness_anchor_open"                    # one fragment unmarked
    assert refused(edit(raw, '"></a>\n^mdfy-v3-0-f1\n\n', '"></a> ^mdfy-v3-0-f1\n')) == "harness_anchor_open"   # form A
    assert refused(edit(raw, "^mdfy-v3-0-f1\n\n", "^mdfy-v3-0-f1\n")) == "harness_anchor_open"       # no empty line
    unmarked = re.sub(rb"\^mdfy-v3-0-f[0-9]+\n\n", b"", raw)
    assert refused(unmarked) == "harness_anchor_open"                                              # form "none" is not accepted


def test_a_source_digest_mismatch_is_refused():
    assert refused(edit(note(), "Plan the orchard with Mara on", "Plan the orchard with Mira on")) == "harness_source_digest"


def test_format_1_notes_are_unchanged(tmp_path):
    """The format-1 path is not touched: the same bytes give the same result apart from the new `version` key."""
    from harness_support import make_plan  # noqa: F401  (the helper module is importable beside the tests)
    from memory_os import harness_validation as hv
    plan = make_plan("# One\n\nThe pilot boat was inspected by Mara.\n")
    note_text = hv.render_note(plan, {"doc_type": "document", "summary": "Boats."}, "invented-model")
    result = reader.read_note(note_text.encode())
    assert result["version"] == 1 and result["source"] == plan.source
