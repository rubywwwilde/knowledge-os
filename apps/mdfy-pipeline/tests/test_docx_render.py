"""The HTML to Markdown renderer of SPEC-015, on small invented snippets."""

import pytest

from memory_os.converters.docx_render import Renderer, assemble, native_text_for


def md(html):
    renderer = Renderer()
    rendered = renderer.render(html)
    return assemble(rendered.blocks, {}).body


def pic(digest="aa", alt="x"):
    return f'<img alt="{alt}" src="docx-picture:{digest}" />'


@pytest.mark.parametrize("raw,expected", [
    ("a*b_c`d\\e", "a\\*b\\_c\\`d\\\\e"),
    ("<b>&copy;[x](y)|~$#", "\\<b>\\&copy;\\[x\\](y)\\|\\~\\$#"),
    ("==x== %%y%% =z %w", "\\=\\=x\\=\\= \\%\\%y\\%\\% =z %w"),
    ("a > b #tag", "a > b \\#tag"),
])
def test_authored_text_is_escaped_with_the_shared_rules(raw, expected):
    assert md(f"<p>{raw.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')}</p>") == expected + "\n"


@pytest.mark.parametrize("raw,expected", [
    ("+ a", "\\+ a"), ("- a", "\\- a"), ("= a", "\\= a"), ("12. a", "12\\. a"), ("3) a", "3\\) a"),
    ("a. b", "a. b"), ("1a. b", "1a. b"), ("12 a", "12 a"),
])
def test_line_initial_markers_are_escaped_in_a_paragraph_but_not_in_a_cell(raw, expected):
    assert md(f"<p>{raw}</p>") == expected + "\n"
    cell = md(f"<table><tr><td>{raw}</td></tr></table>")
    assert cell == f"| {raw} |\n| --- |\n"


def test_escaping_crosses_runs_and_stand_ins_are_placed_by_position():
    assert md("<p>1<strong>.</strong> x</p>") == "1\\. x\n"
    assert md('<p>x!<a href="https://e.invalid">l</a></p>') == "x\\![l](https://e.invalid)\n"
    assert md(f"<p>x ^{pic()}</p>") == "x \\^[Picture 1: x]\n"
    assert md(f"<p>{pic()}(u) \ufffc ok</p>") == "[Picture 1: x]\\(u) \ufffc ok\n"
    assert md("<h2>Plan #</h2>") == "## Plan \\#\n"


def test_bold_and_italic_move_white_space_outside_and_empty_runs_are_dropped():
    assert md("<p>A<strong> bold </strong>end</p>") == "A **bold** end\n"
    assert md("<p>a<strong></strong>b<em>  </em>c</p>") == "ab  c\n"
    assert md("<p><strong><em>x</em></strong> y</p>") == "***x*** y\n"


def test_markers_are_dropped_where_commonmark_would_not_close_them():
    assert md("<p><strong>Note:</strong>text</p>") == "Note:text\n"
    assert md("<p>a<em>(x)</em></p>") == "a(x)\n"
    assert md("<p><strong>Note:</strong> text</p>") == "**Note:** text\n"


def test_breaks_tabs_and_edge_white_space():
    assert md("<p>  a<br />b\tc <br /></p>") == "a\\\nb c\n"
    assert md("<p><br />x</p>") == "x\n"
    assert md("<p>   </p><p>y</p>") == "y\n"


def test_links_keep_only_http_https_and_mailto_and_encode_the_target():
    assert md('<p><a href="https://x.example/a b(c)">t</a></p>') == "[t](https://x.example/a%20b%28c%29)\n"
    assert md('<p><a href="mailto:me@x.example">m</a></p>') == "[m](mailto:me@x.example)\n"
    assert md('<p><a href="#bookmark">inner</a> <a href="file:///x">f</a></p>') == "inner f\n"
    assert md('<p>a<a href="https://x.example"> text </a>b</p>') == "a [text](https://x.example) b\n"


def test_a_link_containing_a_picture_keeps_its_text_and_the_placement_follows():
    assert md(f'<p><a href="https://x.example">t{pic("aa", "alt")}</a></p>') == "[t](https://x.example)[Picture 1: alt]\n"
    assert md(f'<p><a href="https://x.example">{pic()}</a></p>') == "[Picture 1: x]\n"


def test_picture_numbers_follow_first_placement_by_digest_and_alt_is_cut_and_escaped():
    html = f"<p>{pic('aa', 'one')}{pic('bb', 'two')}{pic('aa', 'again')}</p><p>{pic('bb', '')}</p>"
    assert md(html) == "[Picture 1: one][Picture 2: two][Picture 1: again]\n\n[Picture 2]\n"
    body = md(f'<p><img alt="  {"w   " * 400} * " src="docx-picture:cc" /></p>')
    assert body == f"[Picture 1: {'w ' * 250}]\n"
    assert md('<p><img alt="a*b" src="docx-picture:dd" /><img src="docx-dropped" /></p>') == "[Picture 1: a\\*b]\n"


def test_lists_count_from_one_in_each_list_and_indent_by_marker_width():
    html = ("<ol><li>one<ul><li>sub a</li><li>sub b<ol><li>deep</li></ol></li></ul></li><li>two</li></ol>")
    assert md(html) == "1. one\n   - sub a\n   - sub b\n     1. deep\n2. two\n"
    assert md("<ol>" + "".join(f"<li>i{n}</li>" for n in range(1, 11)) + "</ol>").splitlines()[9] == "10. i10"


def test_a_list_item_without_text_gets_no_marker_and_its_list_keeps_the_indentation():
    assert md("<ul><li><ol><li>x</li><li>y</li></ol></li></ul>") == "1. x\n2. y\n"
    assert md("<ul><li>a</li><li><ul><li>b</li></ul></li></ul>") == "- a\n  - b\n"


def test_paragraphs_headings_and_blank_blocks():
    assert md("<h1>Title</h1><p>a</p><p></p><h2> </h2><h3>Sub</h3>") == "# Title\n\na\n\n### Sub\n"
    assert md("") == ""


def test_tables_with_merged_cells_cell_lists_and_nested_tables():
    html = ("<table><tr><td><p>A</p></td><td><p>B</p></td><td><p>C</p></td></tr>"
            '<tr><td rowspan="2"><p>R</p></td><td colspan="2"><p>wide</p></td></tr>'
            "<tr><td><p>p</p><p>q</p></td><td><ul><li>one</li><li>two</li></ul></td></tr>"
            "<tr><td>x|y<br />z</td><td><table><tr><td>n1</td><td>n2</td></tr></table></td><td></td></tr></table>")
    assert md(html) == (
        "| A | B | C |\n| --- | --- | --- |\n| R | wide |  |\n|  | p<br>q | • one<br>• two |\n"
        "| x\\|y<br>z | n1<br>n2 |  |\n")


def test_footnotes_are_numbered_by_first_reference_and_follow_the_last_block():
    html = ('<p>a<sup><a href="#footnote-7" id="footnote-ref-7">[1]</a></sup>b'
            '<sup><a href="#endnote-2" id="endnote-ref-2">[2]</a></sup>c'
            '<sup><a href="#footnote-3" id="footnote-ref-3">[3]</a></sup></p>'
            '<ol><li id="footnote-3"><p>third <a href="#footnote-ref-3">&#8593;</a></p></li>'
            '<li id="footnote-7"><p>seventh</p><p>more<br />lines</p><a href="#footnote-ref-7">x</a></li>'
            '<li id="endnote-2"><p>end</p></li></ol><p>after</p>')
    assert md(html) == ("a[^1]b[^e1]c[^2]\n\nafter\n\n[^1]: seventh\n\n    more\\\n    lines\n\n"
                        "[^2]: third\n\n[^e1]: end\n")


def test_native_text_for_a_picture_joins_its_block_and_the_next_without_placements():
    renderer = Renderer()
    rendered = renderer.render(f"<p>first {pic()} text</p><p>second</p><p>third</p>")
    assert native_text_for(rendered.blocks, 0) == "first  text\n\nsecond"
    assert native_text_for(rendered.blocks, 2) == "third"
    long = Renderer().render("<p>" + "x" * 3000 + "</p>")
    assert len(native_text_for(long.blocks, 0)) == 2000


def test_assembly_places_a_reading_after_the_block_of_the_first_placement():
    rendered = Renderer().render(f"<p>one {pic('aa')}</p><p>two</p>")
    assembled = assemble(rendered.blocks, {1: "A view."})
    assert assembled.body == ("one [Picture 1: x]\n\n**Picture 1 · model reading**\n\nA view.\n\n"
                              "**End of picture 1**\n\ntwo\n")
    start, end = assembled.readings[1]
    raw = assembled.body.encode()
    assert raw[start:end].decode() == "\n**Picture 1 · model reading**\n\nA view.\n\n**End of picture 1**\n"
    assert [(s["eligible"]) for s in assembled.spans] == [True, False, True, False, True]
    assert assembled.spans[-1]["end_byte"] == len(raw)
    ending = assemble(Renderer().render(f"<p>{pic('aa')}</p>").blocks, {1: "R"}).body
    assert ending.endswith("**End of picture 1**\n") and not ending.endswith("\n\n")
