"""SPEC-097 part 9 (AC-11): the graph reads a format-2 Harness note. Typed mentions are seeds, untyped ones the draft's
`Named, without a type` line; a mention is looked for in the ranges of its quotes; the draft's rows carry quote-level ranges
(`from: format_2`); a format-1 note renders as before. The notes come from the pipeline's base generator."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "scenarios"))

from spec097_base_generator import make_note  # noqa: E402

import pytest  # noqa: E402

from kos_graph import log  # noqa: E402
from kos_graph.extraction import note as note_mod  # noqa: E402
from kos_graph.harness import inputs, passes  # noqa: E402

@pytest.fixture(autouse=True)
def keep_the_log_state():
    """`helpers.Env` sets the log's level for the whole process; give it back so test order does not matter."""
    saved = dict(log._STATE)
    yield
    log._STATE.clear()
    log._STATE.update(saved)


SOURCE = ("# Orchard plan\n\nMara and Arman plan the orchard. Kestrel Ltd sells the trees.\n\n"
          "## Bees\n\nThe bees arrive in May. Mara will order them from Kestrel Ltd.\n")
CUTS = [0, SOURCE.index("## Bees")]


def build():
    return make_note(
        SOURCE, cuts=CUTS, title="Orchard plan", doc_type="meeting_notes",
        sections=[dict(level=1, title="Orchard plan", anchor_fragment=1),
                  dict(level=2, title="Bees", anchor_fragment=2, gist="Bees arrive in May.", keywords=["bees"])],
        points=[dict(statement="Mara and Arman plan.", quotes=["Mara and Arman plan the orchard"])],
        topics=[dict(title="Trees", description="Where trees come from.", keywords=["trees"],
                     quotes=["Kestrel Ltd sells the trees", "order them from Kestrel Ltd"])],
        outcomes=[dict(kind="promise", statement="Mara orders the bees.", actor="Mara", quotes=["Mara will order them"])],
        mentions=[dict(name="Mara", type="person", quotes=["Mara will order"]),
                  dict(name="Kestrel Ltd", type="organization", quotes=["Kestrel Ltd sells"]),
                  dict(name="Orchard", quotes=["# Orchard plan"])])


def test_typed_mentions_are_seeds_and_untyped_ones_fill_the_new_list():
    read = note_mod.read_note_bytes(build())
    assert read.seeds.mentions() == [("Mara", "person"), ("Kestrel Ltd", "organization")]
    assert read.seeds.untyped == ["Orchard"]
    text = note_mod.render_seeds(read.seeds)
    lines = text.splitlines()
    assert "Named, without a type: Orchard" in lines
    assert lines.index("Named, without a type: Orchard") > lines.index("People named: Mara")      # after the typed lines
    assert any(line.startswith("Outcome (promise): Mara orders the bees.; actor: Mara") for line in lines)


def test_a_mention_is_checked_in_the_ranges_of_its_quotes_not_in_whole_fragments():
    # "Arman" lies in the first fragment, but the mention quotes the second one: its name is not in its range
    raw = make_note(SOURCE, cuts=CUTS, doc_type="meeting_notes",
                    mentions=[dict(name="Arman", type="person", quotes=["The bees arrive"])])
    assert note_mod.read_note_bytes(raw).seeds.mentions() == []
    ok = make_note(SOURCE, cuts=CUTS, mentions=[dict(name="Arman", type="person", quotes=["Mara and Arman plan"])])
    assert note_mod.read_note_bytes(ok).seeds.mentions() == [("Arman", "person")]


def test_the_header_draft_of_format_2_has_quote_level_ranges_and_from_format_2():
    raw = build()
    read = note_mod.read_note_bytes(raw)
    draft, origin = inputs.header_draft(read, raw, None, None)
    assert origin == "format_2" and draft["from"] == "format_2"
    rows = {row["id"]: row for row in draft["rows"]}
    text = read.eligible.text
    point = rows["b1"]["ranges"]
    assert [text[a:b] for a, b in point] == ["Mara and Arman plan the orchard"]
    assert [text[a:b] for a, b in rows["t1"]["ranges"]] == ["Kestrel Ltd sells the trees", "order them from Kestrel Ltd"]
    assert rows["m1"]["fields"] == {"name": "Mara", "type": "person"}
    assert rows["m3"]["fields"] == {"name": "Orchard"}                      # untyped: name only
    assert rows["s2"]["fields"] == {"level": 2, "title": "Bees", "gist": "Bees arrive in May.", "keywords": ["bees"]}
    # a quote is narrower than its fragment
    fragment = [a for a in inputs.fragment_ranges(read)][0][1]
    assert point[0][1] - point[0][0] < fragment[1] - fragment[0]


def test_the_draft_prompt_no_longer_says_facts():
    assert "facts, topics, outcomes" not in passes.DRAFT
    assert "summary points, sections, topics, outcomes and named mentions" in passes.DRAFT
    assert "its quotes came from (in an older note, the whole passage)" in passes.DRAFT


def test_format_1_still_gives_fragment_ranges_and_from_format_1():
    from test_extraction_note import versioned_note
    raw = versioned_note(b"# Workshop\nMarlow.\n")
    read = note_mod.read_note_bytes(raw)
    draft, origin = inputs.header_draft(read, raw, None, None)
    assert origin == "format_1"
    mention = next(row for row in draft["rows"] if row["kind"] == "mention")
    assert mention["ranges"] and mention["ranges"][0][0] == 0        # the whole fragment, as before


def test_a_format_2_note_of_another_original_cannot_reach_extraction(tmp_path):
    from extraction_support import params
    from helpers import Env
    from kos_graph.extraction.run import process_note

    env = Env(tmp_path)
    published = make_note(SOURCE, cuts=CUTS, mentions=[dict(name="Mara", type="person", quotes=["Mara and"])])
    result = process_note(params(env.store, registry=env.reg), content_id="sha256:" + "b" * 64, note=published, epoch=0)
    assert (result.result, result.reason) == ("skipped", "source_content_mismatch")
