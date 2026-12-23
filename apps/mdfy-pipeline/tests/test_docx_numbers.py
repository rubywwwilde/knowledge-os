"""SPEC-337 part 1: the numbers a reader of a Word file sees before a paragraph, worked out from the file's own numbering.

Pure: the files are small invented XML parts, read with lxml and with `xml.etree` (the converter and the citation worker use
one each, and give the same answer). Each expected number is worked out by hand from the standard (ECMA-376 part 1, 17.9)
and from what Microsoft publishes for Word; a case the specification names as a choice says so in its test."""

from xml.etree import ElementTree

import pytest
from lxml import etree

from memory_os.converters.docx_numbers import UNKNOWN, W, notes, numbers, own_text

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"')
READERS = [etree.fromstring, ElementTree.fromstring]


def lvl(level, fmt="decimal", text=None, start=1, restart=None, legal=False, style=None, extra=""):
    return (f'<w:lvl w:ilvl="{level}">' + (f'<w:start w:val="{start}"/>' if start is not None else "")
            + f'<w:numFmt w:val="{fmt}"/>' + (f'<w:lvlRestart w:val="{restart}"/>' if restart is not None else "")
            + (f'<w:pStyle w:val="{style}"/>' if style else "") + ("<w:isLgl/>" if legal else "")
            + f'<w:lvlText w:val="{text if text is not None else "%" + str(level + 1) + "."}"/>{extra}</w:lvl>')


def abstract(identity, *levels, link=None):
    return (f'<w:abstractNum w:abstractNumId="{identity}">' + (f'<w:numStyleLink w:val="{link}"/>' if link else "")
            + "".join(levels) + "</w:abstractNum>")


def num(identity, definition, *overrides):
    return f'<w:num w:numId="{identity}"><w:abstractNumId w:val="{definition}"/>' + "".join(overrides) + "</w:num>"


def override(level, start=None, inside=""):
    return (f'<w:lvlOverride w:ilvl="{level}">' + (f'<w:startOverride w:val="{start}"/>' if start is not None else "") + inside
            + "</w:lvlOverride>")


def style(identity, based=None, number=None, level=None, default=False, kind="paragraph"):
    pr = (f'<w:numPr>{f"<w:ilvl w:val={chr(34)}{level}{chr(34)}/>" if level is not None else ""}'
          f'{f"<w:numId w:val={chr(34)}{number}{chr(34)}/>" if number is not None else ""}</w:numPr>')
    return (f'<w:style w:type="{kind}" w:styleId="{identity}"' + (' w:default="1"' if default else "") + ">"
            + (f'<w:basedOn w:val="{based}"/>' if based else "") + f"<w:pPr>{pr}</w:pPr></w:style>")


def p(number=None, level=0, using=None, text="x"):
    pr = (f'<w:pStyle w:val="{using}"/>' if using else "") + (
        f'<w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{number}"/></w:numPr>' if number is not None else "")
    return f"<w:p><w:pPr>{pr}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"


def read(paragraphs, definitions="", styles="", reader=etree.fromstring, parts=True):
    """The numbers of the paragraphs of a body, in order."""
    body = reader(f"<w:body {NS}>{''.join(paragraphs)}</w:body>")
    numbering = reader(f"<w:numbering {NS}>{definitions}</w:numbering>") if parts else None
    styled = reader(f"<w:styles {NS}>{styles}</w:styles>") if parts else None
    return [number for _, number, _ in numbers(body, numbering, styled)[0]]


def counting(*paragraphs):
    return [p(1, level) for level in paragraphs]


# ---- levels, restarts, formats -------------------------------------------------------------------------------------

@pytest.mark.parametrize("reader", READERS)
def test_a_level_counts_on_and_starts_again_when_a_higher_level_is_used(reader):
    definitions = abstract(1, lvl(0), lvl(1, text="%1.%2."), lvl(2, text="%1.%2.%3.")) + num(1, 1)
    assert read(counting(0, 1, 1, 2, 0, 1), definitions, reader=reader) == ["1.", "1.1.", "1.2.", "1.2.1.", "2.", "2.1."]


def test_never_restart_and_restart_after_a_chosen_level_are_followed():
    levels = (lvl(0), lvl(1, text="(%2)", restart=0), lvl(2, text="[%3]", restart=2))
    assert read(counting(0, 1, 0, 1), abstract(1, *levels) + num(1, 1)) == ["1.", "(1)", "2.", "(2)"]
    assert read(counting(0, 1, 2, 1, 2, 0, 1, 2), abstract(1, *levels) + num(1, 1)) == [
        "1.", "(1)", "[1]", "(2)", "[1]", "2.", "(3)", "[1]"]      # level 3 restarts after level 2 (and 1); level 2 never restarts


def test_a_level_without_a_start_begins_at_zero_as_the_standard_says():
    assert read(counting(0, 0), abstract(1, lvl(0, start=None)) + num(1, 1)) == ["0.", "1."]


def test_the_template_is_filled_in_with_the_text_around_the_numbers():
    levels = (lvl(0, text="Статья %1."), lvl(1, text="%1.%2)"), lvl(2, text="(%3)"))
    assert read(counting(0, 1, 2), abstract(1, *levels) + num(1, 1)) == ["Статья 1.", "1.1)", "(1)"]


def test_a_template_that_names_a_level_below_its_own_loses_that_part_only():
    assert read(counting(0, 1), abstract(1, lvl(0), lvl(1, text="%1.%3.")) + num(1, 1)) == ["1.", "1.."]       # named limit


def test_legal_numbering_writes_every_part_in_digits_and_a_none_level_stays_empty():
    plain = abstract(1, lvl(0, "upperRoman"), lvl(1, text="%1.%2."))
    legal = abstract(1, lvl(0, "upperRoman"), lvl(1, text="%1.%2.", legal=True))
    assert read(counting(0, 1), plain + num(1, 1)) == ["I.", "I.1."]
    assert read(counting(0, 1), legal + num(1, 1)) == ["I.", "1.1."]
    hidden = abstract(1, lvl(0, "none", text=""), lvl(1, text="%1.%2.", legal=True))
    assert read(counting(0, 1, 1), hidden + num(1, 1)) == ["", ".1.", ".2."]


def test_a_paragraph_with_an_empty_text_is_counted_as_word_counts_it():
    definitions = abstract(1, lvl(0)) + num(1, 1)
    assert read([p(1, 0, text=""), p(1, 0)], definitions) == ["1.", "2."]


@pytest.mark.parametrize("fmt, last, shown", [
    ("decimal", 32_767, "32767"), ("decimalZero", 5, "05"), ("lowerRoman", 3999, "mmmcmxcix"), ("upperRoman", 3999, "MMMCMXCIX"),
    ("lowerLetter", 780, "z" * 30), ("upperLetter", 780, "Z" * 30), ("russianLower", 28, "я"), ("russianUpper", 28, "Я"),
    ("lowerLetter", 27, "aa"), ("russianLower", 1, "а"), ("lowerRoman", 4, "iv")])
def test_each_format_is_written_at_its_last_value(fmt, last, shown):
    assert read([p(1)], abstract(1, lvl(0, fmt, text="%1)", start=last)) + num(1, 1)) == [f"{shown})"]


@pytest.mark.parametrize("fmt, last", [("decimal", 32_767), ("lowerRoman", 3999), ("upperRoman", 3999), ("lowerLetter", 780),
                                       ("upperLetter", 780), ("russianLower", 28), ("russianUpper", 28)])
def test_one_beyond_the_last_value_of_a_format_is_said_to_be_unknown(fmt, last):
    assert read([p(1)], abstract(1, lvl(0, fmt, start=last + 1)) + num(1, 1)) == [UNKNOWN]
    assert read([p(1), p(1)], abstract(1, lvl(0, fmt, start=last)) + num(1, 1))[1] == UNKNOWN       # counting on reaches it


@pytest.mark.parametrize("fmt", ["cardinalText", "ordinal", "ordinalText", "chineseCounting", "arabicAlpha", "hebrew1", "bahtText"])
def test_a_format_that_is_not_written_here_is_said_to_be_unknown(fmt):
    assert read([p(1)], abstract(1, lvl(0, fmt)) + num(1, 1)) == [UNKNOWN]


def test_a_format_of_a_later_word_in_alternate_content_is_unknown():
    later = lvl(0, extra='<mc:AlternateContent><mc:Choice Requires="w14"><w:numFmt w:val="custom"/></mc:Choice></mc:AlternateContent>')
    assert read([p(1)], abstract(1, later) + num(1, 1)) == [UNKNOWN]


def test_a_format_of_none_gives_an_empty_number_and_a_bullet_gives_none_unless_it_is_a_sign():
    assert read(counting(0), abstract(1, lvl(0, "none", text="")) + num(1, 1)) == [""]
    bullets = abstract(1, lvl(0, "bullet", text="\u2022"), lvl(1, "bullet", text="\u2713"), lvl(2, "bullet", text="\u2718"))
    assert read(counting(0, 1, 2), bullets + num(1, 1)) == ["", "\u2713", "\u2718"]


# ---- overrides and shared definitions ---------------------------------------------------------------------------------

DEFINITION = abstract(1, lvl(0), lvl(1, text="%1.%2."))


def test_two_lists_of_one_definition_without_an_override_are_counted_on():
    assert read([p(1), p(1), p(2), p(2)], DEFINITION + num(1, 1) + num(2, 1)) == ["1.", "2.", "3.", "4."]        # a choice of SPEC-337


def test_an_override_of_the_start_holds_for_the_first_use_and_the_list_starts_again():
    sheet = DEFINITION + num(1, 1) + num(2, 1, override(0, 1)) + num(3, 1, override(0, 4))
    assert read([p(1), p(1), p(2), p(2)], sheet) == ["1.", "2.", "1.", "2."]
    assert read([p(1), p(1), p(3), p(3)], sheet) == ["1.", "2.", "4.", "5."]


def test_an_override_holds_at_each_restart_of_its_level():
    sheet = DEFINITION + num(1, 1, override(1, 3))
    assert read(counting(0, 1, 1, 0, 1), sheet) == ["1.", "1.3.", "1.4.", "2.", "2.3."]


def test_a_start_written_inside_the_level_of_an_override_is_ignored_as_word_ignores_it():
    inside = lvl(0, "lowerLetter", text="%1)", start=9)
    sheet = abstract(1, lvl(0)) + num(1, 1, override(0, inside=inside))
    assert read([p(1), p(1)], sheet) == ["a)", "b)"]        # the format of the override, the start of the definition


# ---- the second level first ------------------------------------------------------------------------------------------

def test_a_list_that_begins_at_its_second_level_shows_the_unused_first_level_as_its_start():
    assert read(counting(1, 0, 1), DEFINITION + num(1, 1)) == ["1.1.", "1.", "1.1."]        # a choice of SPEC-337
    assert read(counting(1, 1), DEFINITION + num(1, 1)) == ["1.1.", "1.2."]
    started = abstract(1, lvl(0, start=3), lvl(1, text="%1.%2."))
    assert read(counting(1, 0), started + num(1, 1)) == ["3.1.", "3."]


# ---- the list comes from the paragraph, its style, the style it is based on, or a link ------------------------------------

def test_the_numbers_of_a_style_and_the_style_it_is_based_on_are_counted_and_a_paragraph_own_list_goes_first():
    levels = abstract(1, lvl(0, style="Clause"), lvl(1, text="%1.%2.", style="Sub")) + num(1, 1) + abstract(2, lvl(0, "lowerLetter")) + num(2, 2)
    styles = style("Clause", number=1) + style("Sub", number=1) + style("Child", based="Sub") + style("Plain")
    paragraphs = [p(using="Clause"), p(using="Sub"), p(using="Child"), p(using="Plain"), p(2, 0, using="Clause"), p(using="Clause")]
    assert read(paragraphs, levels, styles) == ["1.", "1.1.", "1.2.", "", "a.", "2."]


def test_a_style_that_does_not_name_a_level_gives_the_level_it_states():
    assert read([p(using="Clause"), p(using="Deep")], DEFINITION + num(1, 1), style("Clause", number=1) + style("Deep", number=1, level=1)) == [
        "1.", "1.1."]


def test_the_default_paragraph_style_gives_its_numbers_to_a_paragraph_that_names_no_style():
    assert read([p(), p()], DEFINITION + num(1, 1), style("Normal", number=1, default=True)) == ["1.", "2."]


def test_a_paragraph_with_list_zero_has_no_number_whatever_its_style_says():
    assert read([p(using="Clause"), p(0, 0, using="Clause"), p(using="Clause")], DEFINITION + num(1, 1), style("Clause", number=1)) == [
        "1.", "", "2."]


def test_a_link_to_a_numbering_style_leads_to_the_definition_that_holds_the_levels():
    sheet = abstract(1, link="Linked") + num(1, 1) + abstract(2, lvl(0, "lowerLetter", text="%1)")) + num(2, 2)
    assert read([p(1), p(1)], sheet, style("Linked", number=2)) == ["a)", "b)"]


# ---- damaged files are read, and no wrong number is written -----------------------------------------------------------

def test_styles_and_links_in_a_circle_are_read_and_a_missing_part_gives_no_number():
    circle = style("A", based="B", number=1) + style("B", based="A")
    assert read([p(using="A"), p(using="B")], DEFINITION + num(1, 1), circle) == ["1.", "2."]
    assert read([p(1)], abstract(1, link="Loop") + num(1, 1), style("Loop", number=1)) == [""]
    assert read([p(1), p(using="A")], "", "", parts=False) == ["", ""]
    assert read([p(1)], "") == [""]


def test_four_thousand_chained_styles_are_followed_for_fifty_steps_only():
    chain = "".join(style(f"S{n}", based=f"S{n + 1}") for n in range(4000)) + style("S4000", number=1)
    assert read([p(using="S0"), p(using="S3900"), p(using="S3955")], DEFINITION + num(1, 1), chain) == ["", "", "1."]


@pytest.mark.parametrize("start", ["999999999", "-5", "99999999999", "x", "1.5"])
def test_a_false_start_is_an_unknown_number_and_not_a_wrong_one(start):
    assert read([p(1)], abstract(1, lvl(0, start=start)) + num(1, 1)) == [UNKNOWN]


def test_a_template_over_255_characters_is_an_unknown_number():
    assert read([p(1)], abstract(1, lvl(0, text="%1" + "x" * 200_000)) + num(1, 1)) == [UNKNOWN]
    assert read([p(1)], abstract(1, lvl(0, text="%1" + "x" * 250)) + num(1, 1)) == ["1" + "x" * 250]


# ---- what is counted -----------------------------------------------------------------------------------------------------

def body(inside):
    return ElementTree.fromstring(f"<w:body {NS}>{inside}</w:body>")


def test_a_deleted_paragraph_is_not_counted_and_one_moved_away_is_not_a_paragraph_of_the_note():
    gone = f'<w:p><w:pPr><w:rPr><w:del w:id="1"/></w:rPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr></w:p>'
    moved = '<w:moveFrom w:id="2"><w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr></w:p></w:moveFrom>'
    numbering = ElementTree.fromstring(f"<w:numbering {NS}>{DEFINITION}{num(1, 1)}</w:numbering>")
    rows, _ = numbers(body(p(1) + gone + moved + p(1)), numbering, None)
    assert [number for _, number, _ in rows] == ["1.", "", "2."]


def test_a_numbered_paragraph_in_a_text_box_is_unknown_and_does_not_move_the_count():
    box = f'<w:p><w:r><w:txbxContent>{p(1)}</w:txbxContent></w:r></w:p>'
    numbering = ElementTree.fromstring(f"<w:numbering {NS}>{DEFINITION}{num(1, 1)}</w:numbering>")
    rows, _ = numbers(body(p(1) + box + p(1)), numbering, None)
    assert [number for _, number, _ in rows if number] == ["1.", UNKNOWN, "2."]


def test_text_moved_in_is_text_and_a_formula_is_one_break():
    paragraph = ElementTree.fromstring(
        f'<w:p {NS}><w:r><w:t>a</w:t></w:r><w:moveTo><w:r><w:t>b</w:t></w:r></w:moveTo><w:del><w:r><w:delText>c</w:delText></w:r></w:del>'
        '<m:oMath><m:r><m:t>q</m:t></m:r></m:oMath><w:r><w:t>d</w:t></w:r></w:p>')
    assert own_text(paragraph) == "ab\x00d"


def test_foot_notes_are_marked_in_the_order_of_their_references_and_end_notes_have_their_own_marks():
    text = (f'<w:p><w:r><w:footnoteReference w:id="7"/></w:r><w:r><w:endnoteReference w:id="3"/></w:r>'
            f'<w:r><w:footnoteReference w:id="2"/></w:r></w:p>')
    parts = {"footnote": ElementTree.fromstring(f'<w:footnotes {NS}><w:footnote w:id="2"/><w:footnote w:id="7"/></w:footnotes>'),
             "endnote": ElementTree.fromstring(f'<w:endnotes {NS}><w:endnote w:id="3"/></w:endnotes>')}
    found, marks = notes(body(text), parts)
    assert [mark for mark, _ in found] == ["[^1]", "[^2]", "[^e1]"]
    assert marks[(W + "footnoteReference", "7")] == "[^1]" and marks[(W + "footnoteReference", "2")] == "[^2]"
    assert notes(body(text), {})[0] == []


def test_a_row_that_was_deleted_takes_no_number_and_does_not_move_the_count():
    row = f'<w:tbl><w:tblGrid><w:gridCol/></w:tblGrid><w:tr><w:trPr><w:del w:id="1"/></w:trPr><w:tc>{p(1)}</w:tc></w:tr></w:tbl>'
    kept = f'<w:tbl><w:tblGrid><w:gridCol/></w:tblGrid><w:tr><w:tc>{p(1)}</w:tc></w:tr></w:tbl>'
    numbering = ElementTree.fromstring(f"<w:numbering {NS}>{DEFINITION}{num(1, 1)}</w:numbering>")
    rows, _ = numbers(body(p(1) + row + kept), numbering, None)
    assert [number for _, number, _ in rows] == ["1.", "2."]


def test_a_paragraph_hidden_as_a_whole_takes_no_number_but_one_with_its_mark_or_a_run_in_view_does():
    """Rests on how Word works (hidden paragraphs are not counted while hidden text is off), not on a run of Word: neither is on this machine."""
    hide = "<w:vanish/>"
    whole_ = (f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:rPr>{hide}</w:rPr></w:pPr>'
              f'<w:r><w:rPr>{hide}</w:rPr><w:t>hidden</w:t></w:r></w:p>')
    styled = '<w:p><w:pPr><w:pStyle w:val="Secret"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>hidden by style</w:t></w:r></w:p>'
    mark_only = (f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:rPr>{hide}</w:rPr></w:pPr>'
                 '<w:r><w:t>shown words</w:t></w:r></w:p>')
    run_only = (f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:rPr>{hide}</w:rPr><w:t>x</w:t></w:r>'
                '<w:r><w:t>in view</w:t></w:r></w:p>')
    off = f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:rPr><w:vanish w:val="0"/></w:rPr></w:pPr><w:r><w:rPr><w:vanish w:val="false"/></w:rPr><w:t>y</w:t></w:r></w:p>'
    styles = '<w:style w:type="paragraph" w:styleId="Secret"><w:rPr><w:vanish/></w:rPr></w:style>'
    got = read([p(1), whole_, styled, mark_only, run_only, off, p(1)], DEFINITION + num(1, 1), styles)
    assert got == ["1.", "", "", "2.", "3.", "4.", "5."]
