"""AC-1 and AC-2: the native layer of a fictional deck, determinism and re-derivation."""

import copy
import json
from dataclasses import asdict

import pytest

import pptx_fixtures as fixtures
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note
from pptx_support import convert


@pytest.fixture(scope="module")
def deck():
    return fixtures.main_deck()


def run(tmp_path, data, **options):
    result, events, digest = convert(tmp_path, data, roles=ModelRoles(), **options)
    return result, events, digest


def test_main_deck_gives_one_part_per_slide(tmp_path, deck):
    result, events, _ = run(tmp_path, deck)
    assert result.reason is None and result.model is None
    header, body = split_note(result.markdown)
    assert header["kind"] == "pptx" and header["converter"] == "pptx-ooxml/1"
    headings = [line for line in body.splitlines() if line.startswith("## Slide ")]
    assert len(headings) == 10
    assert [h.split()[2].rstrip("(") for h in headings] == [str(n) for n in range(1, 11)]
    assert headings[8].startswith("## Slide 9 (hidden) · Hidden planning")
    assert headings[0].startswith("## Slide 1 · Harbor Visits Annual Review <a id=")
    assert result.slides == fixtures.MAIN_EXPECTED
    kinds = [e.block for e in events]
    assert kinds[:7] == ["STARTED", "VALIDATED", "ROLES_READY", "SOURCE_OPENED", "SOURCE_READ",
                         "IDENTITY_VERIFIED", "ROUTE_SELECTED"]
    assert kinds.count("PPTX_SLIDE_READ") == 10 and kinds[-1] == "FINISHED"
    assert events[-1].facts["outcome"] == "success"


def test_text_follows_the_shape_tree_and_tables_and_charts_match(tmp_path, deck):
    body = split_note(run(tmp_path, deck)[0].markdown)[1]
    assert "- Piers\n  - North pier\n  - South pier\n- Boats\n\nClosing remark" in body  # bullets from the master
    assert "Status: green\n\nNext review in May" in body and "- Status" not in body
    assert "3. First step\n4. Second step\n  - a detail\n5. Third step" in body
    assert "| Gull |  | a\\|b |" in body and "| Heron second | 4 | back\\\\slash |" in body
    assert "| North pier | 14 | 22 |  | 31 |" in body
    assert "| Series | 2025 / Наурыз | 2025 / Сәуір | 2026 / Мамыр | 2026 / Маусым |" in body
    assert "**Chart 1** · column\nVisits by pier\nMonth\nVisits\n" in body
    assert "| Run A | (1, 2.5); (2, 3.1); (3, 4.0) |" in body
    assert "- Report → Inspect\n- Inspect — Fix" in body
    assert "- Plan\n  - Design\n- Build\n- Test" in body
    assert "Energy relation\n\n*Equation (slide 8) — not read*" in body
    assert "*Chart (slide 8) — not read*" in body
    assert "isn't available" not in body and "Equation image fallback" not in body
    assert "**Speaker notes**\n\nMention the south pier.\n\nӘріптер: әғқңөұүһі" in body
    assert "**Speaker notes**\n\nThank the crew." in body
    assert "Click to add" not in body and "Fictional Quay Board" not in body.replace(
        "Prepared for the fictional Quay Board", "")
    assert "## Slide 2 · Порты және әғқңөұүһі" in body


def test_same_bytes_give_the_same_note_and_spans_partition_the_body(tmp_path, deck):
    first, _, _ = run(tmp_path, deck)
    second, _, _ = run(tmp_path, deck)
    assert (first.markdown, first.spans, first.slides) == (second.markdown, second.spans, second.slides)
    body = split_note(first.markdown)[1].encode()
    cursor = 0
    for span in first.spans:
        assert span["start_byte"] == cursor and span["end_byte"] > cursor
        body[span["start_byte"]:span["end_byte"]].decode("utf-8")  # a UTF-8 boundary
        cursor = span["end_byte"]
    assert cursor == len(body)
    for span in first.spans:
        text = body[span["start_byte"]:span["end_byte"]].decode()
        if span["eligible"]:
            assert "<a id=" not in text and "not read" not in text and text.strip("\n") == text
        else:
            assert "Slide" not in text.replace("(slide", "") or "<a id=" in text or "not read" in text
    for slide in range(1, 11):
        heading = f"## Slide {slide}".encode()
        start = body.index(heading)
        covering = next(s for s in first.spans if s["start_byte"] <= start < s["end_byte"])
        assert covering["eligible"] and covering["slide"] == slide and covering["start_byte"] == start


def test_each_eligible_span_is_source_data_only(tmp_path, deck):
    result, _, _ = run(tmp_path, deck)
    body = split_note(result.markdown)[1].encode()
    eligible = "".join(body[s["start_byte"]:s["end_byte"]].decode() for s in result.spans if s["eligible"])
    assert "Speaker notes" in eligible and "Hidden planning" in eligible and "Thank the crew." in eligible
    assert "mdfy-pptx" not in eligible and "—" not in eligible.replace("Inspect — Fix", "")


def reverify(tmp_path, data, saved):
    result, events, _ = run(tmp_path, data, saved=saved)
    return result, events


def test_reverify_reproduces_and_detects_changes(tmp_path, deck):
    original, _, _ = run(tmp_path, deck)
    saved = json.loads(json.dumps(asdict(original)))
    again, events = reverify(tmp_path, deck, saved)
    assert again.reason is None and again.markdown == original.markdown and again.spans == original.spans
    revs = [e for e in events if e.block == "PPTX_REVERIFIED"]
    assert revs[0].facts["outcome"] == "match" and int(revs[0].facts["spans"]) == len(original.spans)

    tampered = copy.deepcopy(saved)
    tampered["provenance"]["readings"] = {"1": "invented reading"}
    result, events = reverify(tmp_path, deck, tampered)
    assert result.reason == "pptx_note_invalid" and result.markdown is None

    changed = fixtures.altered_main_deck()
    result, events = reverify(tmp_path, changed, saved | {"sha256": __import__("hashlib").sha256(changed).hexdigest()})
    assert result.reason == "pptx_note_invalid"
    assert [e for e in events if e.block == "PPTX_REVERIFIED"][0].facts["outcome"] == "mismatch"

    result, _ = reverify(tmp_path, deck, {})
    assert result.reason == "pptx_note_invalid"


def test_prefix_is_the_smallest_not_present_in_the_native_text(tmp_path):
    deck = fixtures.main_deck_with("Questions welcome", "see mdfy-pptx-0-s9 or so")
    body = split_note(run(tmp_path, deck)[0].markdown)[1]
    assert 'id="mdfy-pptx-1-s1"' in body and 'id="mdfy-pptx-0-s1"' not in body


def test_deck_without_any_text_keeps_headings_ineligible(tmp_path):
    deck = fixtures.DeckBuilder()
    deck.slide("", layout=False)
    result, _, _ = run(tmp_path, deck.build())
    assert result.reason is None and not any(s["eligible"] for s in result.spans)


def test_title_only_deck_keeps_headings_eligible(tmp_path):
    deck = fixtures.DeckBuilder()
    deck.slide(fixtures.title(2, "Only titles"), layout=False)
    result, _, _ = run(tmp_path, deck.build())
    assert result.spans[0]["eligible"] and result.spans[0]["start_byte"] == 0


def test_booleans_follow_xsd(tmp_path):
    deck = fixtures.DeckBuilder()
    deck.slide(fixtures.title(2, "A"), show="0", layout=False)
    deck.slide(fixtures.title(2, "B"), show="true", layout=False)
    deck.slide(fixtures.title(2, "C"), show="false", layout=False)
    result, _, _ = run(tmp_path, deck.build())
    assert result.slides["hidden"] == 2


def test_connectors_with_missing_or_ambiguous_ends_are_counted(tmp_path):
    deck = fixtures.DeckBuilder()
    shapes = (fixtures.shape(10, "A", [fixtures.paragraph("One")]) + fixtures.shape(10, "Dup", [fixtures.paragraph("Two")])
              + fixtures.shape(11, "B", [fixtures.paragraph("Three")]) + fixtures.shape(12, "Blank", [])
              + fixtures.connector(20, 10, 11, tail=True)      # ambiguous start
              + fixtures.connector(21, 11, 12, tail=True)      # end without text
              + fixtures.connector(22, 11, 99, tail=True)      # unknown end
              + fixtures.connector(23, 11, 11, head=True, tail=True))
    deck.slide(shapes, layout=False)
    result, _, _ = run(tmp_path, deck.build())
    assert result.slides["connectors_unattached"] == 3 and result.slides["relations"] == 1
    assert "- Three ↔ Three" in result.markdown


def test_arrowhead_directions(tmp_path):
    deck = fixtures.DeckBuilder()
    shapes = (fixtures.shape(10, "A", [fixtures.paragraph("Start")]) + fixtures.shape(11, "B", [fixtures.paragraph("End")])
              + fixtures.connector(20, 10, 11, head=True))
    deck.slide(shapes, layout=False)
    assert "- Start ← End" in run(tmp_path, deck.build())[0].markdown


def test_unreadable_chart_and_media_are_disclosed(tmp_path):
    deck = fixtures.DeckBuilder()
    nocache = (fixtures.XML_HEAD + f'<c:chartSpace xmlns:c="{fixtures.NS_C}"><c:chart><c:plotArea><c:stockChart>'
               "</c:stockChart></c:plotArea></c:chart></c:chartSpace>").encode()
    deck.part("ppt/charts/chart1.xml", nocache, "application/vnd.openxmlformats-officedocument.drawingml.chart+xml")
    chart = fixtures.graphic(3, "http://schemas.openxmlformats.org/drawingml/2006/chart", f'<c:chart xmlns:c="{fixtures.NS_C}" r:id="rId9"/>')
    ole = fixtures.alternate(fixtures.graphic(4, "http://schemas.openxmlformats.org/presentationml/2006/ole", f'<p:oleObj xmlns:p="{fixtures.NS_P}"/>'),
                             fixtures.shape(4, "F", [fixtures.paragraph("preview")]), "v")
    ink = fixtures.alternate("<p:contentPart/>", fixtures.shape(5, "F", [fixtures.paragraph("ink fallback")]), "aink")
    deck.slide(chart + ole + ink, relationships=[("rId9", f"{fixtures.REL}/chart", "../charts/chart1.xml", False)],
               layout=False)
    result, _, _ = run(tmp_path, deck.build())
    assert result.slides["charts_unread"] == 1 and result.slides["objects"] == 1 and result.slides["ink"] == 1
    assert "*Embedded object (slide 1) — not read*" in result.markdown and "preview" not in result.markdown
    assert "ink fallback" not in result.markdown


def test_single_line_places_join_paragraphs_and_collapse_whitespace(tmp_path):
    deck = fixtures.DeckBuilder()
    heading = fixtures.shape(2, "T", ["<a:p><a:r><a:t>One\ttwo</a:t></a:r><a:br/><a:r><a:t>  three   </a:t></a:r></a:p>",
                                      fixtures.paragraph("four")], ph='type="title"')
    deck.slide(heading + fixtures.table([[fixtures.cell("a\nb"), fixtures.cell("x|y\\z")]]), layout=False)
    result, _, _ = run(tmp_path, deck.build())
    body = split_note(result.markdown)[1]
    assert body.startswith("## Slide 1 · One two three four <a id=")
    assert "| a b | x\\|y\\\\z |" in body


def test_a_text_box_keeps_line_breaks_and_lists_indent_by_level(tmp_path):
    deck = fixtures.DeckBuilder()
    shapes = (fixtures.shape(3, "One", ["<a:p><a:r><a:t>line</a:t></a:r><a:br/><a:r><a:t>next</a:t></a:r></a:p>"])
              + fixtures.shape(4, "Two", [fixtures.paragraph("a", 0, fixtures.BU_CHAR), fixtures.paragraph("", 1),
                                           fixtures.paragraph("b\nc", 2, fixtures.BU_CHAR)]))
    deck.slide(shapes, layout=False)
    body = split_note(run(tmp_path, deck.build())[0].markdown)[1]
    assert "line\nnext" in body and "- a\n    - b\n      c" in body


def test_the_bullet_is_resolved_paragraph_then_shape_then_placeholder_then_defaults(tmp_path):
    deck = fixtures.DeckBuilder()
    deck.standard_layouts()   # the master's body style bullets levels 1-3
    deck.default_text_style = f"<p:defaultTextStyle><a:lvl1pPr>{fixtures.BU_CHAR}</a:lvl1pPr></p:defaultTextStyle>"
    none_style = f"<a:lvl1pPr>{fixtures.BU_NONE}</a:lvl1pPr>"
    shapes = (
        fixtures.shape(2, "inherited", [fixtures.paragraph("body one"), fixtures.paragraph("body two")], ph='idx="1"')
        + fixtures.shape(3, "shape style", [fixtures.paragraph("plain one"), fixtures.paragraph("plain two")],
                         ph='idx="1"', list_style=none_style)
        + fixtures.shape(4, "own wins", [fixtures.paragraph("kept", bullet=fixtures.BU_NONE),
                                          fixtures.paragraph("bullet", bullet=fixtures.BU_CHAR)],
                         ph='idx="1"', list_style=none_style)
        + fixtures.shape(5, "box", [fixtures.paragraph("default one"), fixtures.paragraph("default two")], box=True)
        + fixtures.shape(6, "box none", [fixtures.paragraph("none one"), fixtures.paragraph("none two")],
                         box=True, list_style=none_style))
    deck.slide(shapes)
    body = split_note(run(tmp_path, deck.build())[0].markdown)[1]
    assert "- body one\n- body two" in body
    assert "plain one\n\nplain two" in body
    assert "kept\n\n- bullet" in body
    assert "- default one\n- default two" in body
    assert "none one\n\nnone two" in body


def test_automatic_numbering_counts_per_level_and_restarts():
    from memory_os.converters.pptx import block_text
    rich = [(0, "a", 3), (0, "b", 3), (1, "deeper", "char"), (0, "c", 3), (0, "plain", None),
            (0, "d", 7), (1, "x", 1), (1, "y", 1), (0, "e", 7)]
    assert block_text(rich) == "3. a\n4. b\n  - deeper\n5. c\n\nplain\n\n7. d\n  1. x\n  2. y\n8. e"


def test_bar_charts_are_named_by_their_direction(tmp_path):
    deck = fixtures.DeckBuilder()
    base = fixtures.column_chart_xml().decode()
    for number, (tag, direction) in enumerate((("barChart", "bar"), ("barChart", "col"), ("barChart", None),
                                               ("bar3DChart", "bar"), ("bar3DChart", "col")), 1):
        chart = base.replace("barChart", tag)
        chart = chart.replace('<c:barDir val="col"/>', f'<c:barDir val="{direction}"/>' if direction else "")
        deck.part(f"ppt/charts/chart{number}.xml", chart, "application/vnd.openxmlformats-officedocument.drawingml.chart+xml")
        deck.slide(fixtures.graphic(3, "http://schemas.openxmlformats.org/drawingml/2006/chart",
                                    f'<c:chart xmlns:c="{fixtures.NS_C}" r:id="rId1"/>'),
                   relationships=[("rId1", f"{fixtures.REL}/chart", f"../charts/chart{number}.xml", False)], layout=False)
    body = split_note(run(tmp_path, deck.build())[0].markdown)[1]
    assert [line for line in body.splitlines() if line.startswith("**Chart")] == [
        "**Chart 1** · bar", "**Chart 2** · column", "**Chart 3** · column", "**Chart 4** · bar3D",
        "**Chart 5** · column3D"]
