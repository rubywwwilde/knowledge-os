"""Native text never becomes live Markdown or HTML: chart text, relations, SmartArt, alt text, notes and slide text."""

import io
import zipfile
from xml.sax.saxutils import escape

import pytest
from markdown_it import MarkdownIt

import pptx_fixtures as fixtures
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note
from memory_os.section_windows import SectionSource, markdown_blocks
from pptx_support import convert

HOSTILE = ["<!--", "# heading", "---", "- item", "*bold*", "[[wiki]]", "$x$", "<div>x</div>", "1. one", "> quote",
           "`code`", "[a](http://example.invalid)"]


def headings_slides(tokens):
    return len([t for t in tokens if t.type == "heading_open" and t.tag == "h2"])


def assert_inert(result, headings):
    """The note parses with no HTML, only its own headings, and its spans still make section windows."""
    body = split_note(result.markdown)[1]
    parser = MarkdownIt("commonmark").enable("table")
    tokens = parser.parse(body)
    flat = [child for token in tokens for child in [token, *(token.children or [])]]
    html = [t.content for t in flat if t.type in ("html_block", "html_inline")]
    assert [c for c in html if not (c.startswith('<a id="mdfy-pptx-') or c == "</a>")] == []  # only our own anchors
    assert len(html) == 2 * headings_slides(tokens)
    assert not [t for t in flat if t.type in ("fence", "code_block", "blockquote_open", "hr")]
    assert len([t for t in tokens if t.type == "heading_open"]) == headings
    assert not [t for t in flat if t.type in ("link_open", "image")]
    assert all(token.type != "html_block" for token in markdown_blocks(body))
    SectionSource(body, result.spans, paginated=False)


def swapped(old, new):
    """The main deck with one text replaced in its parts (the new text is XML-escaped)."""
    parts = []
    with zipfile.ZipFile(io.BytesIO(fixtures.main_deck())) as archive:
        for info in archive.infolist():
            content = archive.read(info)
            parts.append((info.filename, content.replace(old.encode(), escape(new).encode())))
    return fixtures.zip_bytes(parts)


@pytest.mark.parametrize("text", HOSTILE)
@pytest.mark.parametrize("place", ["Visits by pier", "North pier", "Наурыз", "Report", "Build", "Harbor Visits",
                                   "Fleet table", "Thank the crew.", "Closing remark", "Questions welcome"])
def test_hostile_text_in_any_place_stays_inert(tmp_path, place, text):
    result, _, _ = convert(tmp_path, swapped(place, text), roles=ModelRoles())
    assert result.reason is None
    assert_inert(result, headings=10)


def test_hostile_text_is_kept_readable_as_text(tmp_path):
    result, _, _ = convert(tmp_path, swapped("Visits by pier", "<!--"), roles=ModelRoles())
    assert "\\<!--" in result.markdown and "<!--" not in result.markdown.replace("\\<!--", "")


def test_alt_text_and_the_slide_title_are_escaped(tmp_path):
    deck = fixtures.DeckBuilder()
    deck.part("ppt/media/image1.png", fixtures.digits_png("12"))
    deck.slide(fixtures.title(2, "<!-- title") + fixtures.picture(3, "rId1", alt="<!-- alt"),
               relationships=[("rId1", f"{fixtures.REL}/image", "../media/image1.png", False)], layout=False)
    result, _, _ = convert(tmp_path, deck.build(), roles=ModelRoles())
    assert "## Slide 1 · \\<!-- title" in result.markdown and "Alt text: \\<!-- alt" in result.markdown
    assert_inert(result, headings=1)


def test_a_python_pptx_chart_title_cannot_swallow_the_note(tmp_path):
    pptx = pytest.importorskip("pptx")
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Charts"
    data = CategoryChartData()
    data.categories = ["<!--", "# a"]
    data.add_series("[[wiki]]", (1, 2))
    chart = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(6), Inches(4), data).chart
    chart.has_title = True
    chart.chart_title.text_frame.text = "<!--"
    closing = deck.slides.add_slide(deck.slide_layouts[5])
    closing.shapes.title.text = "After the chart"
    buffer = io.BytesIO()
    deck.save(buffer)
    result, _, _ = convert(tmp_path, buffer.getvalue(), roles=ModelRoles())
    assert result.reason is None and "## Slide 2 · After the chart" in result.markdown
    assert "\\<!--" in result.markdown and "\\[\\[wiki\\]\\]" in result.markdown
    assert_inert(result, headings=2)


# -- AC-11 ---------------------------------------------------------------------------------

import re  # noqa: E402


def unescape(text):
    """Remove each backslash that precedes an ASCII punctuation character, left to right."""
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)


def structure(body):
    """The block-level tokens of the note (inline children excluded), as a type sequence."""
    return [t.type for t in MarkdownIt("commonmark").enable("table").parse(body)]


@pytest.mark.parametrize("value", fixtures.HOSTILE_STRINGS)
def test_ac11_hostile_text_cannot_add_markdown_structure(tmp_path, value):
    result, _, _ = convert(tmp_path, fixtures.hostile_deck(value), roles=ModelRoles())
    assert result.reason is None
    body = split_note(result.markdown)[1]
    plain, _, _ = convert(tmp_path, fixtures.hostile_deck("plainletters"), roles=ModelRoles())
    plain_body = split_note(plain.markdown)[1]
    assert "## Slide 2 · After the hostile slide" in body and "closing words" in body
    assert_inert(result, headings=2)
    assert structure(body) == structure(plain_body)
    SectionSource(body, result.spans, paginated=False)

    single = " ".join(value.split())
    stripped = value.lstrip(" \t")
    text = unescape(body)
    for expected in (
            f"## Slide 1 · {single}",
            f"first\n{stripped}",
            f"- {stripped}",
            f"**Speaker notes**\n\n{value.strip()}",
            f"| {single} |",
            f"· column\n{single}\n{single}\n\n| Series | {single} |\n| --- | --- |\n| {single} | {single} |",
            f"**Chart 2** · scatter\n\n| Series | Points (x, y) |\n| --- | --- |\n| R | ({single}, {single}) |",
            f"- {single} → {single}",
            f"Alt text: {single}"):
        assert expected in text, expected
    assert text.count(f"- {single}\n") >= 1  # the SmartArt node


@pytest.mark.parametrize("value", fixtures.LINE_BREAK_STRINGS, ids=["lf", "crlf", "cr", "tab"])
def test_ac11_a_line_break_in_a_single_line_place_cannot_add_structure(tmp_path, value):
    """A value with a line feed, a carriage return (written as a reference) or a tab stays on its line."""
    result, _, _ = convert(tmp_path, fixtures.hostile_deck(value), roles=ModelRoles())
    assert result.reason is None
    body = split_note(result.markdown)[1]
    plain = split_note(convert(tmp_path, fixtures.hostile_deck("plainletters"), roles=ModelRoles())[0].markdown)[1]
    assert_inert(result, headings=2)
    assert structure(body) == structure(plain)
    assert "## Slide 2 · After the hostile slide" in body
    single = " ".join(value.split())
    text = unescape(body)
    for expected in (f"## Slide 1 · {single} <a id=", f"| {single} |",
                     f"| Series | {single} |\n| --- | --- |\n| {single} | {single} |",
                     f"| R | ({single}, {single}) |", f"- {single} → {single}", f"Alt text: {single}"):
        assert expected in text, expected
    table_rows = lambda note: [line for line in note.splitlines() if line.startswith("|")]
    assert len(table_rows(body)) == len(table_rows(plain))
    for line in body.splitlines():  # the single-line places that are lines of their own: headings and table rows
        if line.startswith(("|", "## ")):
            assert "\r" not in line and "\t" not in line
