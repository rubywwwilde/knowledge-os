"""Decks written by python-pptx (a dev-only dependency) read as their authors wrote them.

The hand-written fixtures prove the reader against the specification; these decks come from an
independent writer of real PowerPoint markup, so a wrong namespace or URI cannot hide in both.
"""

import io

import pytest

pptx = pytest.importorskip("pptx")
from pptx.chart.data import CategoryChartData, XyChartData  # noqa: E402
from pptx.enum.chart import XL_CHART_TYPE  # noqa: E402
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE  # noqa: E402
from pptx.util import Inches  # noqa: E402

import pptx_fixtures as fixtures  # noqa: E402
from memory_os.model_roles import ModelRoles  # noqa: E402
from memory_os.notes import split_note  # noqa: E402
from pptx_support import convert  # noqa: E402


def build():
    deck = pptx.Presentation()
    first = deck.slides.add_slide(deck.slide_layouts[0])
    first.shapes.title.text = "Quarterly review"
    first.placeholders[1].text = "Prepared by the fictional crew"
    box = first.shapes.add_textbox(Inches(1), Inches(5), Inches(4), Inches(1))
    box.text_frame.text = "Text box line one"
    box.text_frame.add_paragraph().text = "Text box line two"
    box = first.shapes.add_textbox(Inches(1), Inches(5), Inches(4), Inches(1))
    box.text_frame.text = "Text box line one"
    box.text_frame.add_paragraph().text = "Text box line two"

    bullets = deck.slides.add_slide(deck.slide_layouts[1])
    bullets.shapes.title.text = "Agenda"
    frame = bullets.placeholders[1].text_frame
    frame.text = "Piers"
    for text, level in (("North pier", 1), ("Boats", 0)):
        paragraph = frame.add_paragraph()
        paragraph.text, paragraph.level = text, level

    tabular = deck.slides.add_slide(deck.slide_layouts[5])
    tabular.shapes.title.text = "Fleet"
    table = tabular.shapes.add_table(4, 2, Inches(1), Inches(2), Inches(6), Inches(2)).table
    for row, values in enumerate((("Boat", "Crew"), ("Gull", "4"), ("Heron", "a|b"))):
        for column, value in enumerate(values):
            table.cell(row, column).text = value
    table.cell(3, 0).text = "Wide cell"
    table.cell(3, 0).merge(table.cell(3, 1))

    charted = deck.slides.add_slide(deck.slide_layouts[5])
    charted.shapes.title.text = "Visits"
    data = CategoryChartData()
    data.categories = ["Mar", "Apr", "May"]
    data.add_series("North pier", (14, 22, 31))
    data.add_series("South pier", (9, 11, 12))
    charted.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(6), Inches(4), data)

    nested = deck.slides.add_slide(deck.slide_layouts[5])
    nested.shapes.title.text = "Quarters"
    data = CategoryChartData()
    first_quarter = data.add_category("Q1")
    first_quarter.add_sub_category("Jan")
    first_quarter.add_sub_category("Feb")
    data.add_category("Q2").add_sub_category("Apr")
    data.add_series("Visits", (5, 6, 7))
    nested.shapes.add_chart(XL_CHART_TYPE.LINE, Inches(1), Inches(2), Inches(6), Inches(4), data)

    noted = deck.slides.add_slide(deck.slide_layouts[5])
    noted.shapes.title.text = "Notes slide"
    noted.notes_slide.notes_text_frame.text = "Remember the south pier."

    pictured = deck.slides.add_slide(deck.slide_layouts[5])
    pictured.shapes.title.text = "A picture"
    pictured.shapes.add_picture(io.BytesIO(fixtures.digits_png("2468")), Inches(1), Inches(2), Inches(3), Inches(2))

    grouped = deck.slides.add_slide(deck.slide_layouts[5])
    grouped.shapes.title.text = "Groups"
    group = grouped.shapes.add_group_shape()
    box = group.shapes.add_textbox(Inches(1), Inches(2), Inches(2), Inches(1))
    box.text_frame.text = "Inside the group"
    start = grouped.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1), Inches(4), Inches(2), Inches(1))
    start.text_frame.text = "Alpha"
    end = grouped.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5), Inches(4), Inches(2), Inches(1))
    end.text_frame.text = "Beta"
    link = grouped.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 1, 1)
    link.begin_connect(start, 3)
    link.end_connect(end, 1)

    hidden = deck.slides.add_slide(deck.slide_layouts[5])
    hidden.shapes.title.text = "Backup slide"
    hidden._element.set("show", "0")

    scatter = deck.slides.add_slide(deck.slide_layouts[5])
    scatter.shapes.title.text = "Runs"
    data = XyChartData()
    series = data.add_series("Run A")
    for x, y in ((1, 2.5), (2, 3.5)):
        series.add_data_point(x, y)
    scatter.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, Inches(1), Inches(2), Inches(6), Inches(4), data)

    placeholder = deck.slides.add_slide(deck.slide_layouts[8])
    placeholder.shapes.title.text = "Picture placeholder"
    placeholder.placeholders[1].insert_picture(io.BytesIO(fixtures.digits_png("1357")))

    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


@pytest.fixture(scope="module")
def note(tmp_path_factory):
    result, events, _ = convert(tmp_path_factory.mktemp("pp"), build(), roles=ModelRoles())
    assert result.reason is None
    return result, split_note(result.markdown)[1]


def test_titles_bullets_and_hidden_slide(note):
    result, body = note
    assert result.slides["slides"] == 11 and result.slides["hidden"] == 1
    assert "## Slide 1 · Quarterly review" in body and "Prepared by the fictional crew" in body
    assert "- Prepared" not in body                       # the subtitle layout says no bullet
    assert "Text box line one\n\nText box line two" in body and "- Text box" not in body  # text boxes are plain
    assert "- Prepared" not in body                       # the subtitle layout says no bullet
    assert "Text box line one\n\nText box line two" in body and "- Text box" not in body  # text boxes are plain
    assert "- Piers\n  - North pier\n- Boats" in body
    assert "## Slide 9 (hidden) · Backup slide" in body


def test_a_table_is_a_table(note):
    result, body = note
    assert result.slides["tables"] == 1
    assert "| Boat | Crew |\n| --- | --- |\n| Gull | 4 |\n| Heron | a\\|b |\n| Wide cell |  |" in body


def test_category_and_multi_level_charts(note):
    result, body = note
    assert result.slides["charts"] == 3 and result.slides["charts_unread"] == 0
    assert "**Chart 1** · column\n" in body and "**Chart 2** · line\n" in body  # a column chart is not a bar chart
    assert "| Series | Mar | Apr | May |" in body and "| North pier | 14 | 22 | 31 |" in body
    assert "| South pier | 9 | 11 | 12 |" in body
    assert "| Series | Q1 / Jan | Q1 / Feb | Q2 / Apr |" in body and "| Visits | 5 | 6 | 7 |" in body
    assert "| Run A | (1, 2.5); (2, 3.5) |" in body


def test_speaker_notes_picture_group_and_connector(note):
    result, body = note
    assert "**Speaker notes**\n\nRemember the south pier." in body and result.slides["notes"] == 1
    assert result.slides["pictures"] == 2 and result.slides["visual_unread"] == 2
    assert "*Picture 2 (slide 11) — not read*" in body
    assert "*Picture 1 (slide 7) — not read*" in body
    assert "Inside the group" in body
    assert "- Alpha — Beta" in body and result.slides["relations"] == 1


def test_an_unknown_graphic_frame_is_disclosed_not_dropped(tmp_path):
    deck = fixtures.DeckBuilder()
    frame = fixtures.graphic(3, "http://example.invalid/unknown", "<x/>")
    deck.slide(fixtures.title(2, "Odd") + frame, layout=False)
    result, _, _ = convert(tmp_path, deck.build(), roles=ModelRoles())
    assert result.slides["other_unread"] == 1 and "*Content (slide 1) — not read*" in result.markdown


def test_chart_names_and_categories_are_single_line_trimmed(tmp_path):
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Spaces"
    data = CategoryChartData()
    data.categories = ["  Mar\t", " Apr  two "]
    data.add_series("\t North   pier  ", (1, 2))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(6), Inches(4), data)
    buffer = io.BytesIO()
    deck.save(buffer)
    result, _, _ = convert(tmp_path, buffer.getvalue(), roles=ModelRoles())
    body = split_note(result.markdown)[1]
    assert "| Series | Mar | Apr two |\n| --- | --- | --- |\n| North pier | 1 | 2 |" in body
