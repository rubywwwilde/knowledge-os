"""SPEC-015, pre-merge review: the renderer's link targets, link breaks, footnote labels, definitions with blocks,
textless list items, table shape and limits, and body size stop, on small invented snippets (AC-12, AC-13, AC-15)."""

import pytest

from memory_os.converters import docx_render
from memory_os.converters.docx_archive import DocxRefusal
from memory_os.converters.docx_render import Renderer, assemble, encode_target
from memory_os.notes import MAX_MARKDOWN_BYTES


def md(html):
    return assemble(Renderer().render(html).blocks, {}).body


def ref(kind, number):
    letter = "footnote" if kind == "f" else "endnote"
    return f'<a href="#{letter}-{number}" id="{letter}-ref-{number}">[{number}]</a>'


def note(kind, number, inner):
    letter = "footnote" if kind == "f" else "endnote"
    return f'<li id="{letter}-{number}">{inner}</li>'


# -- link targets and breaks in link text --------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("https://example.invalid/a|b", "https://example.invalid/a%7Cb"),
    ("https://example.invalid/a\\", "https://example.invalid/a%5C"),
    ("https://example.invalid/%%c%%", "https://example.invalid/%25%25c%25%25"),
    ("https://example.invalid/?t==m==", "https://example.invalid/?t%3D%3Dm%3D%3D"),
    ("https://example.invalid/a`b", "https://example.invalid/a%60b"),
    ("https://example.invalid/?a=1&amp;b=2", "https://example.invalid/?a=1%26amp;b=2"),
    ("https://example.invalid/?a=1&#X41;b", "https://example.invalid/?a=1%26#X41;b"),
    ("https://example.invalid/?a&b;c", "https://example.invalid/?a%26b;c"),
    ("https://example.invalid/a b(c)<d>", "https://example.invalid/a%20b%28c%29%3Cd%3E"),
    ("https://example.invalid/[[w]]", "https://example.invalid/%5B%5Bw%5D%5D"),
    ("https://example.invalid/a\x7fb", "https://example.invalid/a%7Fb"),
    ("https://example.invalid/~user/a_b", "https://example.invalid/%7Euser/a%5Fb"),
    ("https://example.invalid/p?q=a%20b&lang=en#sec-2", "https://example.invalid/p?q=a%20b&lang=en#sec-2"),
    ("mailto:a@example.invalid?subject=x%2Fy", "mailto:a@example.invalid?subject=x%2Fy"),
    ("http://[::1]/p", "http://[::1]/p"),
    ("https://example.invalid/?a=1&b=2;c=3", "https://example.invalid/?a=1&b=2;c=3"),
    ("https://example.invalid/?t=abc=", "https://example.invalid/?t=abc="),
])
def test_link_targets_are_encoded_by_the_four_steps(raw, expected):
    assert encode_target(raw) == expected


def test_a_break_inside_link_text_is_one_space_of_the_source_and_is_escaped_in_context():
    assert md('<p><a href="https://e.invalid/">one<br />two</a> after</p>') == "[one two](https://e.invalid/) after\n"
    assert md('<p><a href="https://e.invalid/">a<br />#tag</a></p>') == "[a \\#tag](https://e.invalid/)\n"
    assert md('<table><tr><td><a href="https://e.invalid/">one<br />two</a></td></tr></table>') == (
        "| [one two](https://e.invalid/) |\n| --- |\n")
    assert md('<h2><a href="https://e.invalid/">one<br />two</a></h2>') == "## [one two](https://e.invalid/)\n"


# -- footnote labels and definitions with blocks ---------------------------------------------------

def test_a_note_first_referenced_in_a_definition_gets_no_label_twice():
    html = (f"<p>a{ref('f', 1)}</p><ol>" + note("f", 1, f"<p>n1{ref('f', 3)}</p>") + note("f", 2, "<p>unref</p>")
            + note("f", 3, "<p>n3</p>") + "</ol>")
    assert md(html) == "a[^1]\n\n[^1]: n1[^2]\n\n[^2]: n3\n\n[^3]: unref\n"


def test_worklist_order_numbers_unreferenced_notes_in_source_order_each_written_when_numbered():
    html = (f"<p>a{ref('f', 2)}</p><ol>" + note("f", 1, f"<p>one{ref('f', 3)}</p>") + note("f", 2, "<p>two</p>")
            + note("f", 3, "<p>three</p>") + "</ol>")
    assert md(html) == "a[^1]\n\n[^1]: two\n\n[^2]: one[^3]\n\n[^3]: three\n"


def test_a_footnote_naming_an_endnote_numbers_it_in_the_endnote_sequence():
    html = (f"<p>a{ref('f', 1)}{ref('e', 5)}</p><ol>" + note("f", 1, f"<p>f{ref('e', 6)}</p>")
            + "</ol><ol>" + note("e", 5, "<p>e5</p>") + note("e", 6, "<p>e6</p>") + "</ol>")
    assert md(html) == "a[^1][^e1]\n\n[^1]: f[^e2]\n\n[^e1]: e5\n\n[^e2]: e6\n"


def test_a_definition_with_a_paragraph_a_list_and_a_table_separates_its_blocks():
    inner = ("<p>n</p><ul><li>i1</li><li>i2</li></ul>"
             "<table><tr><td>c1</td><td>c2</td></tr></table>")
    assert md(f"<p>a{ref('f', 1)}</p><ol>" + note("f", 1, inner) + "</ol>") == (
        "a[^1]\n\n[^1]: n\n\n    - i1\n    - i2\n\n    | c1 | c2 |\n    | --- | --- |\n")


def test_a_definition_that_opens_with_a_list_or_table_is_its_label_alone_first():
    html = f"<p>a{ref('f', 1)}</p><ol>" + note("f", 1, "<ul><li>i1</li><li>i2</li></ul>") + "</ol>"
    assert md(html) == "a[^1]\n\n[^1]:\n\n    - i1\n    - i2\n"
    html = f"<p>a{ref('f', 1)}</p><ol>" + note("f", 1, "<table><tr><td>c</td></tr></table>") + "</ol>"
    assert md(html) == "a[^1]\n\n[^1]:\n\n    | c |\n    | --- |\n"


# -- textless list items ---------------------------------------------------------------------------

def test_a_textless_items_nested_list_attaches_to_the_nearest_earlier_marked_item():
    assert md("<ol><li>x</li><li><ul><li>p</li></ul></li><li>y</li></ol>") == "1. x\n   - p\n2. y\n"
    assert md("<ul><li><ul><li>p</li></ul></li><li>y</li></ul>") == "- p\n- y\n"
    assert md("<ul><li><ul><li>a</li></ul></li><li><ul><li>b</li></ul></li></ul>") == "- a\n- b\n"
    assert md("<ul><li>a</li><li><ul><li>b</li></ul></li><li><ul><li>c</li></ul></li></ul>") == "- a\n  - b\n  - c\n"


# -- table shape, clipping and limits --------------------------------------------------------------

def test_a_row_span_past_the_last_row_is_clipped_to_the_table():
    renderer = Renderer()
    body = assemble(renderer.render(
        '<table><tr><td rowspan="5">a</td><td>b</td></tr><tr><td>c</td></tr></table>').blocks, {}).body
    assert body == "| a | b |\n| --- | --- |\n|  | c |\n"
    assert renderer.slots == 4  # two rows of two columns, covered slots included


def test_span_values_that_are_not_whole_numbers_count_as_one_and_a_row_span_has_no_cap_of_its_own():
    rows = "".join(f"<tr><td>r{n}</td></tr>" for n in range(1, 1300))
    html = (f'<table><tr><td colspan="0">a</td><td colspan="x">b</td><td colspan="1001">c</td>'
            f'<td rowspan="-1">d</td><td rowspan="1500">e</td></tr>{rows}</table>')
    renderer = Renderer()
    renderer.render(html)
    assert renderer.slots == 1300 * (1 + 1 + 1 + 1 + 1)
    shifted = md('<table><tr><td rowspan="1200">m</td><td>x</td></tr>'
                 + "".join(f"<tr><td>{n}</td></tr>" for n in range(1, 1250)) + "</table>").split("\n")
    assert shifted[1200] == "|  | 1199 |"  # row 1199 is the span's last covered row
    assert shifted[1201] == "| 1200 |  |"


def test_the_slots_of_all_tables_in_one_conversion_are_limited_and_nothing_of_the_table_is_rendered():
    cell = '<td colspan="1000">x</td>'
    table = lambda rows: "<table>" + f"<tr>{cell}</tr>" * rows + "</table>"
    assert Renderer().render(table(1000)).blocks  # exactly 1,000,000 slots
    with pytest.raises(DocxRefusal) as refusal:
        Renderer().render(table(1001))
    assert (refusal.value.reason, refusal.value.check, refusal.value.stage) == ("docx_xml_limit", "table", "render")
    with pytest.raises(DocxRefusal):
        Renderer().render(table(500) + "<p>between</p>" + table(500) + table(1))
    with pytest.raises(DocxRefusal) as refusal:  # one row wider than what remains
        Renderer().render("<table><tr>" + "<td></td>" * 1000 + "</tr>" * 1 + "</table>" + table(1000))
    assert refusal.value.check == "table"


def test_tables_inside_list_items_and_definitions_count_and_a_nested_table_does_not():
    renderer = Renderer()
    renderer.render(f"<ul><li><table><tr><td>a</td><td>b</td></tr></table></li></ul><p>x{ref('f', 1)}</p><ol>"
                    + note("f", 1, "<table><tr><td>c</td></tr></table>") + "</ol>")
    assert renderer.slots == 3
    renderer = Renderer()
    renderer.render("<table><tr><td><table><tr><td>n1</td><td>n2</td></tr></table></td></tr></table>")
    assert renderer.slots == 1


def test_a_cell_of_a_covered_column_keeps_its_text_in_the_first_slot_only():
    html = ('<table><tr><td colspan="3">wide</td></tr><tr><td>a</td><td>b</td><td>c</td></tr></table>')
    assert md(html) == "| wide |  |  |\n| --- | --- | --- |\n| a | b | c |\n"


# -- the body stops at the note limit --------------------------------------------------------------

def test_the_body_stops_as_soon_as_it_passes_the_note_limit_and_counts_its_bytes_without_assembling(monkeypatch):
    rendered = Renderer().render("<p>one</p><p>two</p><ul><li>x</li></ul>")
    assert rendered.body_bytes == len(assemble(rendered.blocks, {}).body.encode())
    assert Renderer().render("").body_bytes == 0
    monkeypatch.setattr(docx_render, "MAX_MARKDOWN_BYTES", 40)
    Renderer().render("<p>" + "a" * 38 + "</p>")  # 38 + LF fits
    Renderer().render("<p>" + "a" * 39 + "</p>")  # 39 + LF = 40 fits
    with pytest.raises(DocxRefusal) as refusal:
        Renderer().render("<p>" + "a" * 40 + "</p>")
    assert (refusal.value.reason, refusal.value.stage) == ("markdown_limit", "render")
    with pytest.raises(DocxRefusal):
        Renderer().render("<p>" + "a" * 20 + "</p><p>" + "b" * 20 + "</p>")  # 42 with its separator
    assert MAX_MARKDOWN_BYTES == 16 * 1024 * 1024
