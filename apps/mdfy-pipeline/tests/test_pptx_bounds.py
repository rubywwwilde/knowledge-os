"""AC-7, AC-12 and AC-13: hostile structure, charts, SmartArt and the anchor prefix stay within bounds.

Each deck is read in a child process; the time and the peak resident memory come from the child
(bytes on every platform), and the peak must also exceed 16 MiB so a wrong unit fails the test.
"""

import pytest

import pptx_fixtures as fixtures
from memory_os.notes import split_note
from pptx_measure import measure, within_bounds


def body_of(found):
    return split_note(found["markdown"])[1]


# -- AC-7 ----------------------------------------------------------------------------------

AC7 = [
    ("declared size", fixtures.declared_size_deck, "pptx_limit"),
    ("ratio", fixtures.ratio_deck, "pptx_limit"),
    ("members", fixtures.members_deck, "pptx_limit"),
    ("xml bytes", fixtures.xml_bytes_deck, "pptx_limit"),
    ("slides", fixtures.slides_deck, "pptx_limit"),
    ("depth", fixtures.depth_deck, "pptx_limit"),
    ("table cells", fixtures.table_cells_deck, "pptx_limit"),
    ("doctype", fixtures.doctype_deck, "pptx_malformed"),
    ("utf-16", fixtures.utf16_deck, "pptx_malformed"),
    ("dense", fixtures.dense_deck, None),
    ("media ratio", fixtures.media_ratio_deck, None),
    ("external links", fixtures.external_links_deck, None),
    ("macro", fixtures.macro_deck, None),
]


@pytest.mark.parametrize("name,build,reason", AC7, ids=[a[0] for a in AC7])
def test_ac7_every_hostile_deck_finishes_within_time_and_memory(tmp_path, name, build, reason):
    found = measure(tmp_path, build())
    assert found["reason"] == reason
    within_bounds(found)


# -- AC-12 ---------------------------------------------------------------------------------


def chart_lines(body):
    return [line for line in body.splitlines() if line.startswith("**Chart ")]


def test_ac12_deck_1_bare_series_do_not_build_rows(tmp_path):
    found = measure(tmp_path, fixtures.empty_series_chart_deck())
    within_bounds(found)
    assert found["reason"] is None
    assert found["slides"]["charts_unread"] == 1 and found["slides"]["charts"] == 0
    assert "*Chart (slide 1) — not read*" in body_of(found)


def test_ac12_deck_2_255_series_are_read_and_256_are_not(tmp_path):
    read = measure(tmp_path, fixtures.many_series_chart_deck(255))
    within_bounds(read)
    rows = [line for line in body_of(read).splitlines() if line.startswith("| S") and "| Series |" not in line]
    assert len(rows) == 255 and read["slides"]["charts"] == 1
    refused = measure(tmp_path, fixtures.many_series_chart_deck(256))
    assert refused["slides"]["charts"] == 0 and refused["slides"]["charts_unread"] == 1


def test_ac12_deck_3_a_series_without_a_point_gives_no_row(tmp_path):
    found = measure(tmp_path, fixtures.gap_series_chart_deck())
    rows = [line for line in body_of(found).splitlines()
            if (line.startswith("| S") and "| Series |" not in line) or line.startswith("| Hollow")]
    assert rows == ["| S0 | 1 |", "| S2 | 1 |"]


def test_ac12_deck_4_a_table_over_2000_cells_is_not_read(tmp_path):
    found = measure(tmp_path, fixtures.wide_chart_deck())
    within_bounds(found)
    assert found["slides"]["charts_unread"] == 1 and found["slides"]["charts"] == 0


def test_ac12_deck_5_a_huge_level_cache_is_refused_without_being_expanded(tmp_path):
    found = measure(tmp_path, fixtures.huge_levels_chart_deck())
    within_bounds(found)
    assert found["reason"] is None and found["slides"]["charts_unread"] == 20
    assert body_of(found).count("*Chart (slide 1) — not read*") == 20


def test_ac12_deck_6_sixteen_levels_are_read_and_seventeen_are_not(tmp_path):
    assert measure(tmp_path, fixtures.level_count_chart_deck(16))["slides"]["charts"] == 1
    refused = measure(tmp_path, fixtures.level_count_chart_deck(17))
    assert refused["slides"]["charts"] == 0 and refused["slides"]["charts_unread"] == 1


def test_ac12_deck_7_points_out_of_idx_order_give_the_same_table(tmp_path):
    ascending = measure(tmp_path, fixtures.chart_deck(fixtures.column_chart_xml()))
    descending = measure(tmp_path, fixtures.descending_levels_deck())
    table = lambda found: [line for line in body_of(found).splitlines() if line.startswith("|")]
    assert table(descending) == table(ascending) and "2025 / Наурыз" in table(ascending)[0]


def test_ac12_deck_8_a_chart_part_in_three_frames_is_read_once_and_placed_three_times(tmp_path):
    found = measure(tmp_path, fixtures.shared_chart_part_deck())
    body = body_of(found)
    assert found["slides"]["charts"] == 3
    labels = chart_lines(body)
    assert labels == ["**Chart 1** · column", "**Chart 2** · column", "**Chart 3** · column"]
    tables = [line for line in body.splitlines() if line.startswith("| North pier")]
    assert len(tables) == 3 and len(set(tables)) == 1


def test_ac12_the_chart_part_is_inflated_and_parsed_once_per_deck(tmp_path):
    from memory_os.converters import pptx
    from memory_os.converters.pptx_package import Package
    parsed = []
    original = Package.xml

    def spy(self, name):
        parsed.append(name)
        return original(self, name)

    Package.xml = spy
    try:
        native, _ = pptx.read_native(fixtures.shared_chart_part_deck())
    finally:
        Package.xml = original
    assert native.counts["charts"] == 3 and parsed.count("ppt/charts/chart1.xml") == 1


def test_ac12_the_smartart_part_is_parsed_once_and_each_placement_is_charged(tmp_path):
    from memory_os.converters import pptx
    from memory_os.converters.pptx_package import Package
    deck = fixtures.DeckBuilder()
    deck.standard_layouts()
    deck.part("ppt/diagrams/data1.xml", _part(fixtures.smartart_deck(3)[0]), fixtures.DATA_TYPE)
    frame = lambda i: fixtures.graphic(10 + i, fixtures.URI_DIAGRAM,
                                       f'<dgm:relIds xmlns:dgm="{fixtures.NS_DGM}" r:dm="rIdData"/>')
    rel = [("rIdData", f"{fixtures.REL}/diagramData", "../diagrams/data1.xml", False)]
    deck.slide(fixtures.title(2, "Smart") + frame(0) + frame(1), relationships=rel)
    parsed = []
    original = Package.xml
    Package.xml = lambda self, name: (parsed.append(name), original(self, name))[1]
    try:
        native, _ = pptx.read_native(deck.build())
    finally:
        Package.xml = original
    assert parsed.count("ppt/diagrams/data1.xml") == 1 and native.counts["smartart"] == 2


def _part(deck_bytes):
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(deck_bytes)) as archive:
        return archive.read("ppt/diagrams/data1.xml")


def test_ac12_deck_9_a_chain_of_40000_nodes_is_a_flat_list(tmp_path):
    data, size = fixtures.smartart_deck(40_000)
    assert size > 6_000_000
    found = measure(tmp_path, data)
    within_bounds(found)
    lines = [line for line in body_of(found).splitlines() if line.endswith("- x")]
    assert found["reason"] is None and len(lines) == 40_000 and all(line == "- x" for line in lines)


def test_ac12_deck_10_sixteen_levels_nest_and_seventeen_are_flat(tmp_path):
    nested = body_of(measure(tmp_path, fixtures.smartart_chain_deck(16)))
    assert max(len(line) - len(line.lstrip(" ")) for line in nested.splitlines()) == 30
    flat = body_of(measure(tmp_path, fixtures.smartart_chain_deck(17)))
    assert max(len(line) - len(line.lstrip(" ")) for line in flat.splitlines()) == 0
    assert len([line for line in flat.splitlines() if line == "- x"]) == 17


def test_ac12_deck_11_smartart_text_past_the_character_budget_refuses_the_deck(tmp_path):
    from pptx_support import convert, failure
    from memory_os.model_roles import ModelRoles
    data = fixtures.smartart_text_deck()
    result, events, _ = convert(tmp_path, data, roles=ModelRoles())
    assert result.reason == "pptx_limit" and failure(events).facts["limit_kind"] == "characters"
    within_bounds(measure(tmp_path, data))


def test_ac12_deck_12_a_long_outer_label_is_stopped_before_it_is_joined(tmp_path):
    found = measure(tmp_path, fixtures.long_label_chart_deck())
    within_bounds(found)
    assert found["reason"] is None and found["slides"]["charts_unread"] == 1 and found["slides"]["charts"] == 0
    assert "AAAAAAAAAA" not in found["markdown"]


def test_ac12_deck_12_a_short_label_of_the_same_shape_is_read(tmp_path):
    found = measure(tmp_path, fixtures.long_label_chart_deck(label=20, categories=30))
    assert found["slides"]["charts"] == 1
    assert "AAAAAAAAAAAAAAAAAAAA / q" in found["markdown"]


def test_ac12_deck_13_sixteen_wrappers_are_read_and_seventeen_are_refused(tmp_path):
    from pptx_support import convert, failure
    from memory_os.model_roles import ModelRoles
    result, _, _ = convert(tmp_path, fixtures.wrapped_text_deck(16), roles=ModelRoles())
    body = split_note(result.markdown)[1]
    boxes = [line for line in body.splitlines() if line.startswith("box ")]
    assert result.reason is None and len(boxes) == 17
    assert boxes == [f"box {n}" for n in range(16, -1, -1)]  # a Choice's text box comes before its inner wrapper
    refused, events, _ = convert(tmp_path, fixtures.wrapped_text_deck(17), roles=ModelRoles())
    assert refused.reason == "pptx_limit" and failure(events).facts["limit_kind"] == "depth"


# -- AC-13 ---------------------------------------------------------------------------------


def test_ac13_deck_1_the_prefix_is_chosen_in_one_pass(tmp_path):
    data, last = fixtures.prefix_token_deck()
    found = measure(tmp_path, data)
    assert found["reason"] is None
    assert found["seconds"] < 2 and 16 * 1024 * 1024 < found["peak_bytes"] < 400 * 1024 * 1024
    assert f'<a id="mdfy-pptx-{last + 1}-s1">' in found["markdown"]


def test_ac13_deck_2_a_token_is_matched_whole(tmp_path):
    found = measure(tmp_path, fixtures.near_prefix_deck())
    assert '<a id="mdfy-pptx-1-s1">' in found["markdown"]


@pytest.mark.parametrize("build", [lambda: fixtures.prefix_token_deck(60_000)[0], fixtures.near_prefix_deck])
def test_ac13_the_rederivation_reproduces_the_prefix(tmp_path, build):
    import json
    from dataclasses import asdict
    from memory_os.model_roles import ModelRoles
    from pptx_support import convert
    data = build()
    first, _, _ = convert(tmp_path, data, roles=ModelRoles())
    saved = json.loads(json.dumps(asdict(first)))
    again, _, _ = convert(tmp_path, data, roles=ModelRoles(), saved=saved)
    assert again.reason is None and again.markdown == first.markdown
