"""A table in a converted note is cut into rows of plain cells, a described unit's escapes are decoded, and nothing else changes
(SPEC-106, Part 2; AC-4, AC-5's cut part). Invented notes; a Docling picture base as SPEC-108 writes it (the picture's items, then
`Visual transcription (picture N)` and the page model's reading as an escaped paragraph)."""

from __future__ import annotations

from hashlib import sha256

import pytest
import yaml

import re

from kos_search import cut as cut_module
from kos_search import store
from kos_search.cut import LIMIT, Fences, edge_text, cell_text, cell_text_lines, clean, cut_note, fence_step, table_text
from support import FIXTURES, plain_note

CONTENT = "1" * 64
PREFIX = "mdfy-v3-17-"
FORBIDDEN = ("<table", "<tr", "<th", "<td", "</t", "<br", "&amp;")

EXAMPLE_TABLE = """<table>
<tr>
<th>Item</th>
<th>Qty</th>
<th>Note</th>
</tr>
<tr>
<td>Milk</td>
<td>2</td>
<td>R&amp;D kitchen</td>
</tr>
<tr>
<td>Bread</td>
<td></td>
<td>morning<br>shift</td>
</tr>
</table>"""
EXAMPLE_ROWS = "Item | Qty | Note\nMilk | 2 | R&D kitchen\nBread |  | morning shift"
READING = "Visual transcription (picture 1)\n\nThe R\\&D kitchen logs invoice INV\\_2024\\_001 each week\\.\n"


def described(fragments: list[bytes], kind: str = "image") -> bytes:
    """A real Harness note whose source is the concatenation of `fragments` (the way the module's own tests build one)."""
    source = b"".join(fragments)
    fields = {"kind": kind, "doc_type": "document", "summary": "Invented picture.", "sha256": CONTENT, "enrich_format_version": 1,
              "source_bytes": len(source), "source_sha256": "sha256:" + sha256(source).hexdigest()}
    note = bytearray(("---\n" + yaml.safe_dump(fields, allow_unicode=True) + "---\n\n").encode())
    note.extend(f"<!--{PREFIX}guide-->\n## Contents\n<!--{PREFIX}guide-end-->\n".encode())
    for number, payload in enumerate(fragments, 1):
        note.extend(f'<!--{PREFIX}open-f{number}--><a id="{PREFIX}f{number}"></a>\n'.encode() + payload
                    + (b"" if payload.endswith(b"\n") else b"\n") + f"<!--{PREFIX}close-f{number}-->\n".encode())
    return bytes(note)


def picture(*tables: str, reading: str = READING) -> list[bytes]:
    """The pieces of a picture's source: its heading and items, then the page model's reading."""
    return [("## Picture 1\n\n" + "\n\n".join(tables) + "\n\n").encode(), reading.encode()]


def at_13(monkeypatch) -> None:
    """The cut of 13: no table reading and no backslash decoding of a described unit."""
    monkeypatch.setattr(cut_module, "has_tables", lambda kind: False)


def shape(cut) -> list[tuple]:
    return [(u.unit_id, u.family, u.note_start, u.note_end, u.source_start, u.source_end, u.anchor, u.context) for u in cut.units]


def plain(cut) -> None:
    for unit in cut.units:
        assert not any(mark in unit.text for mark in FORBIDDEN), unit.text


# -- the rule on a text -----------------------------------------------------------------------------------------------


def test_the_example_table_reads_as_its_rows():
    assert table_text(EXAMPLE_TABLE, False) == EXAMPLE_ROWS
    assert table_text("before\n" + EXAMPLE_TABLE + "\nafter\n", False) == "before\n" + EXAMPLE_ROWS + "\nafter\n"


def test_a_cell_is_its_text_with_breaks_as_spaces_entities_decoded_and_trimmed():
    assert cell_text("morning<br>shift") == "morning shift"
    assert cell_text("a<br/>b<br />c") == "a b c"
    assert cell_text("  R&amp;D &lt;x&gt; &quot;q&quot; &#x27;s ") == "R&D <x> \"q\" 's"
    assert cell_text("") == ""


def test_a_caption_a_spanned_cell_and_a_pipe_in_a_cell_read_as_written_by_the_rule():
    text = ('<table>\n<caption>Stock &quot;March&quot;\nsecond &amp; last</caption>\n<tr>\n<th rowspan="2" colspan="2">Group</th>\n'
            '<th>Count</th>\n</tr>\n<tr>\n<td>x | y</td>\n</tr>\n</table>')
    assert table_text(text) == 'Stock "March"\nsecond & last\nGroup | Count\nx | y'


def test_what_is_not_a_table_form_is_left_as_it_is():
    for text in ['<table class="t"><tr><td>a</td></tr></table>', "<div>x</div>", "<td>a<b>b</b></td>", '<td colspan="2" rowspan="2">a</td>',
                 "<td>a</td>\r", "<caption>no end\nmore", "<tr><td>a</td></tr>", '<td rowspan="x">a</td>']:
        assert table_text(text) == text, text
    assert table_text("<table>\n</table>") == "<table>\n</table>"
    assert table_text("<td></td>\n<td> </td>") == "<td></td>\n<td> </td>"      # no text in it: left as it stands


def test_a_table_inside_fenced_code_keeps_its_bytes_and_the_fence_state_comes_from_the_start_of_the_body():
    fenced = "```\n<table>\n<tr>\n<td>R&amp;D</td>\n</tr>\n</table>\n```"
    assert table_text(fenced) == fenced
    assert table_text(fenced + "\n" + EXAMPLE_TABLE).endswith(EXAMPLE_ROWS)
    assert table_text("````\n```\n<td>a&amp;b</td>\n````\n<td>a&amp;b</td>") == "````\n```\n<td>a&amp;b</td>\n````\na&b"
    assert table_text("~~~\n<td>a&amp;b</td>\n```\n<td>a&amp;b</td>\n~~~") == "~~~\n<td>a&amp;b</td>\n```\n<td>a&amp;b</td>\n~~~"
    # a slice that starts inside a fence is told so; one that starts after it is not
    assert table_text("<td>a&amp;b</td>", True) == "<td>a&amp;b</td>"
    raw = b"## t\n\n```\n<td>a</td>\nmore\n```\n\n<td>b</td>\n"
    fences = Fences(raw, 0)
    assert fences.at(raw.index(b"<td>a")) and fences.at(raw.index(b"more")) and not fences.at(raw.index(b"<td>b"))
    assert not fences.at(0) and fence_step(None, "```python") == ("`", 3) and fence_step(("`", 3), "``") == ("`", 3)


def test_the_unit_form_of_a_graph_quote_drops_tag_lines_and_reads_whole_cell_lines():
    assert cell_text_lines("<tr>\n<td>R&amp;D kitchen</td>\n</tr>") == "R&D kitchen"
    assert cell_text_lines("<th>Item</th>\n<th>Qty</th>") == "Item\nQty"
    assert cell_text_lines("x <td>y</td>") == "x <td>y</td>"      # not a whole line: left to the caller's other steps


# -- a described picture ---------------------------------------------------------------------------------------------


def test_a_described_pictures_table_reads_as_rows_and_its_reading_loses_the_escapes_it_was_given():
    note = described(picture(EXAMPLE_TABLE))
    cut = cut_note(note)
    assert cut.reader == "semantic"
    first, second = cut.units
    assert EXAMPLE_ROWS in first.text and "## Picture 1" in first.text
    assert "R&D" in second.text and "INV_2024_001" in second.text and "each week." in second.text and "\\" not in second.text
    plain(cut)
    assert [unit.decoding for unit in cut.units] == ["backslash", "backslash"]
    for unit in cut.units:
        assert note[unit.note_start:unit.note_end] == (b"".join(picture(EXAMPLE_TABLE)))[unit.source_start:unit.source_end]


def test_ids_ranges_anchors_and_contexts_are_those_of_13(monkeypatch):
    note = described(picture(EXAMPLE_TABLE))
    new = cut_note(note)
    at_13(monkeypatch)
    old = cut_note(note)
    assert [u.decoding for u in old.units] == ["none", "none"] and "R\\&D" in old.units[1].text
    assert shape(new) == shape(old) and [c.card_id for c in new.cards] == [c.card_id for c in old.cards]
    assert [u.semantic for u in new.units] == [u.semantic for u in old.units] and [u.lead_in for u in new.units] == [u.lead_in for u in old.units]


def test_a_two_line_caption_a_spanned_cell_a_pipe_cell_and_a_table_of_only_empty_cells():
    caption = ('<table>\n<caption>Stock &quot;March&quot;\nsecond &amp; last</caption>\n<tr>\n<th rowspan="2">Group</th>\n<th>Count</th>\n'
               '</tr>\n<tr>\n<td>x | y</td>\n<td>5</td>\n</tr>\n</table>')
    empty = "<table>\n<tr>\n<td></td>\n<td></td>\n</tr>\n</table>"
    cut = cut_note(described(picture(caption, empty)))
    text = cut.units[0].text
    assert 'Stock "March"\nsecond & last\nGroup | Count\nx | y | 5' in text
    assert text.count("Group") == 1 and "rowspan" not in text
    assert empty in text                                    # the only table with no text stays as written
    assert not any(mark in text.replace(empty, "") for mark in FORBIDDEN)


def test_a_table_past_the_limit_has_its_second_piece_start_at_a_body_row_and_carry_both_header_rows():
    head = "<table>\n<tr>\n<th>Group</th>\n<th>Count</th>\n</tr>\n<tr>\n<th>Sub</th>\n<th>Total</th>\n</tr>\n"
    rows = "".join(f"<tr>\n<td>Row {n:03d} of the kitchen list</td>\n<td>{n}</td>\n</tr>\n" for n in range(1, 90))
    table = head + rows + "</table>"
    fragments = [b"## Picture 1\n\n" + table.encode() + b"\n"]
    note = described(fragments)
    cut = cut_note(note)
    texts = [unit.text for unit in cut.units]
    assert len(texts) > 1 and all(len(text) <= LIMIT for text in texts)
    assert texts[0].startswith("## Picture 1\n\nGroup | Count\nSub | Total\nRow 001 of the kitchen list | 1")
    second_raw = fragments[0][cut.units[1].source_start:cut.units[1].source_end]
    assert second_raw.startswith(b"<tr>\n<td>Row ") and texts[1].startswith("Row ") and " | " in texts[1]
    assert cut.units[1].lead_in == "Group | Count\nSub | Total"
    plain(cut)
    joined = "\n".join(texts)
    assert [f"Row {n:03d} of the kitchen list | {n}" in joined for n in range(1, 90)] == [True] * 89
    assert [u.source_start for u in cut.units][0] == 0 and cut.units[-1].source_end == len(fragments[0])


def test_a_th_cell_of_the_lead_in_reads_by_the_cell_rule():
    head = '<table>\n<tr>\n<th>R&amp;D<br>team</th>\n<th>N</th>\n</tr>\n'
    rows = "".join(f"<tr>\n<td>Row {n:03d} of the kitchen list</td>\n<td>{n}</td>\n</tr>\n" for n in range(1, 90))
    cut = cut_note(described([b"## P\n\n" + (head + rows + "</table>").encode() + b"\n"]))
    assert cut.units[1].lead_in == "R&D team | N"


def test_the_same_table_in_an_undescribed_base_reads_the_same_rows():
    body = "## Picture 1\n\n" + EXAMPLE_TABLE + "\n\nVisual transcription (picture 1)\n\nThe R\\&D kitchen logs invoice INV\\_2024\\_001.\n"
    cut = cut_note(plain_note("image", body))
    assert cut.reader == "fallback"
    text = "\n".join(unit.text for unit in cut.units)
    assert EXAMPLE_ROWS in text and "R&D kitchen logs invoice INV_2024_001." in text
    plain(cut)
    assert {unit.decoding for unit in cut.units} == {"backslash"}


def test_a_table_with_every_line_ending_in_a_carriage_return_and_a_text_note_keep_their_bytes(monkeypatch):
    crlf = EXAMPLE_TABLE.replace("\n", "\r\n")        # the last line has no CR: `</table>` stays
    note = described(picture(crlf))        # the table ends its fragment, which is no cut: `</table>` stays
    new = cut_note(note)
    mixed = EXAMPLE_TABLE.replace("<td>Milk</td>", "<td>Milk</td>\r")
    text = cut_note(described(picture(mixed))).units[0].text
    assert "<td>Milk</td>\r" in text and "Bread |  | morning shift" in text
    at_13(monkeypatch)
    old = cut_note(note)
    assert crlf in new.units[0].text and shape(new) == shape(old)


def test_a_text_note_keeps_its_markdown_and_html_whether_described_or_not():
    body = '## Notes\n\n<div>x</div>\n\n<table class="t"><tr><td>a</td></tr></table>\n\n' + EXAMPLE_TABLE + "\n\nR\\&D stays.\n"
    cut = cut_note(plain_note("text", body))
    texts = "\n".join(unit.text for unit in cut.units)
    assert "<div>x</div>" in texts and '<table class="t"><tr><td>a</td></tr></table>' in texts and EXAMPLE_TABLE in texts
    assert {unit.decoding for unit in cut.units} == {"none"}
    note = described([("## Notes\n\n" + body.split("\n\n", 1)[1]).encode()], kind="text")
    cut = cut_note(note)
    assert cut.reader == "semantic" and [u.decoding for u in cut.units] == ["none"] and EXAMPLE_TABLE in cut.units[0].text
    assert "R\\&D stays." in cut.units[0].text


def test_a_described_note_with_no_kind_keeps_its_bytes():
    source = ("## P\n\n" + EXAMPLE_TABLE + "\n\nR\\&D\n").encode()
    fields = {"doc_type": "document", "summary": "x", "sha256": CONTENT, "enrich_format_version": 1, "source_bytes": len(source),
              "source_sha256": "sha256:" + sha256(source).hexdigest()}
    note = ("---\n" + yaml.safe_dump(fields) + "---\n\n" + f"<!--{PREFIX}guide-->\n## Contents\n<!--{PREFIX}guide-end-->\n"
            + f'<!--{PREFIX}open-f1--><a id="{PREFIX}f1"></a>\n').encode() + source + f"<!--{PREFIX}close-f1-->\n".encode()
    cut = cut_note(note)
    assert cut.reader == "semantic" and cut.units[0].decoding == "none" and EXAMPLE_TABLE in cut.units[0].text and "R\\&D" in cut.units[0].text


def test_a_table_and_a_backslash_inside_fenced_code_keep_their_bytes_in_a_described_note():
    code = "```\n<table>\n<tr>\n<td>R&amp;D</td>\n</tr>\n</table>\nINV\\_1 and <br> here\n```"
    note = described(picture(code, EXAMPLE_TABLE))
    cut = cut_note(note)
    text = cut.units[0].text
    assert code in text and EXAMPLE_ROWS in text
    assert "R\\&D" not in cut.units[1].text and "R&D" in cut.units[1].text
    # the fence state comes from the start of the source: a unit that starts inside the fence is still fenced
    long_code = "```\n" + "".join(f"<td>R&amp;D {n}</td>\n" for n in range(180)) + "```\n"
    note = described([b"## P\n\n" + long_code.encode() + b"\n" + EXAMPLE_TABLE.encode() + b"\n"])
    cut = cut_note(note)
    assert len(cut.units) > 1
    joined = "".join(unit.text for unit in cut.units)
    assert joined.count("R&amp;D") == 180 and EXAMPLE_ROWS in joined


def test_a_described_recording_keeps_the_speech_cleaning_of_13(monkeypatch):
    from test_cut_speech_source import SPOKEN, described as described_recording, recording

    note = described_recording(recording(SPOKEN))
    new = cut_note(note)
    at_13(monkeypatch)
    old = cut_note(note)
    assert [(u.text, u.decoding) for u in new.units] == [(u.text, u.decoding) for u in old.units]
    assert {u.decoding for u in new.units} == {"entities"} and shape(new) == shape(old)


# -- the other readers --------------------------------------------------------------------------------------------------


def pdf_with(addition: bytes) -> bytes:
    raw = (FIXTURES / "pdf_facts" / "facts.md").read_bytes()
    raw = raw.replace(b"Limit: 500 requests per minute.\n", b"Limit: 500 requests per minute.\n" + addition, 1)
    return raw.replace(b"end_byte: 195\n", b"end_byte: %d\n" % (195 + len(addition)), 1)


def test_a_pdf_base_reads_its_table_and_keeps_a_fenced_one_and_its_backslashes():
    fenced = "```\n<table>\n<tr>\n<td>F&amp;G</td>\n</tr>\n</table>\nA\\_B\n```\n"
    table = "<table>\n<tr>\n<td>R&amp;D</td>\n<td>2</td>\n</tr>\n</table>\nINV\\_7\n"
    cut = cut_note(pdf_with((fenced + table).encode()))
    assert cut.reader == "pdf" and len(cut.units) == 1
    unit = cut.units[0]
    assert fenced.rstrip("\n") in unit.text
    assert unit.text.endswith("R&D | 2\nINV\\_7") and unit.decoding == "none"      # no decoding for PDF: its cutter keeps escapes


def test_a_pdf_base_that_the_reader_refuses_is_cut_by_headings_with_the_same_rows():
    body = "# Report\n\n" + EXAMPLE_TABLE + "\n\n```\n<td>a&amp;b</td>\n```\n"
    cut = cut_note(plain_note("pdf", body))
    assert cut.reader == "fallback"
    texts = "\n".join(unit.text for unit in cut.units)
    assert EXAMPLE_ROWS in texts and "<td>a&amp;b</td>" in texts and "<table" not in texts


def test_a_fence_opened_before_a_slice_keeps_the_slice_in_the_fallback_cut():
    body = "# One\n\n```\n<td>a&amp;b</td>\n\n# not a heading\n\n<td>c&amp;d</td>\n```\n\n# Two\n\n<td>e&amp;f</td>\n"
    cut = cut_note(plain_note("pdf", body))
    texts = "\n".join(unit.text for unit in cut.units)
    assert "<td>a&amp;b</td>" in texts and "<td>c&amp;d</td>" in texts and "e&f" in texts


def test_clean_applies_the_decoding_to_the_lines_outside_table_runs_only():
    raw = b"R\\&D\n<td>a\\&amp;b</td>\n<td>c</td>\nINV\\_1\n"
    assert clean(raw, "backslash", "image", False) == "R&D\na\\&b | c\nINV_1"
    assert clean(raw, "backslash", "text", False) == "R&D\n<td>a&amp;b</td>\n<td>c</td>\nINV_1"
    assert clean(raw, "backslash", None, False) == "R&D\n<td>a&amp;b</td>\n<td>c</td>\nINV_1"
    assert clean(b"<td>a</td>", "none", "media", False) == "<td>a</td>" and clean(b"<td>a</td>", "none", "pdf", True) == "<td>a</td>"


GOLDEN = sorted(path for path in FIXTURES.rglob("*.md") if b"<table" not in path.read_bytes())


@pytest.mark.parametrize("path", GOLDEN, ids=[str(path.relative_to(FIXTURES)) for path in GOLDEN])
def test_every_golden_fixture_without_a_table_is_cut_as_in_13(path, monkeypatch):
    raw = path.read_bytes()
    new = cut_note(raw)
    at_13(monkeypatch)
    old = cut_note(raw)
    assert new.reader == old.reader and shape(new) == shape(old)
    assert [(c.card_id, c.type, c.text, c.unit_id) for c in new.cards] == [(c.card_id, c.type, c.text, c.unit_id) for c in old.cards]
    for unit, before in zip(new.units, old.units):
        assert (unit.lead_in, unit.semantic) == (before.lead_in, before.semantic)
        if new.reader == "semantic":
            assert unit.text.replace("\\", "") == before.text.replace("\\", "") or unit.text == before.text
        else:
            assert (unit.text, unit.decoding) == (before.text, before.decoding)


def test_the_cut_version_is_16():
    assert store.CUT_VERSION == 16   # SPEC-106 raised it to 14; units bounded in bytes to 15; every heading above a unit to 16


# -- the table's words are found (SPEC-106 AC-5, the cut's part) ---------------------------------------------------------


def test_a_cell_word_and_r_and_d_find_the_unit_by_words_and_by_exact_terms(tmp_path):
    from kos_search.embed import VectorEngine
    from kos_search.rank import search
    from kos_search.store import Index
    from support import content_id, note_id

    note = described(picture(EXAMPLE_TABLE))
    index = Index(tmp_path / "search").open()
    try:
        index.replace_note(content_id("picture"), note_id(note), 1, len(note), cut_note(note))
        engine = VectorEngine(index, None)

        def ask(query):
            return search(index, engine, {"query": query, "versions": "all"}, "00000000-0000-0000-0000-000000000000")

        for query, engine_name in (("morning shift", "words"), ("R&D kitchen", "exact"), ("INV_2024_001", "exact")):
            answer = ask(query)
            assert answer["engines"][engine_name] == "used", query
            assert [n["contentId"] for n in answer["notes"]] == [content_id("picture")], query
            text = " ".join(unit["text"] for unit in answer["notes"][0]["units"])
            assert "R&D" in text or "INV_2024_001" in text or "morning shift" in text
            assert not any(mark in text for mark in FORBIDDEN)
    finally:
        index.close()


# -- the join's needle and a cell longer than a unit (review findings) ---------------------------------------------------------


def test_a_graph_quote_from_the_raw_source_is_found_in_the_units_text_by_its_unit_form():
    from kos_search import graph
    from kos_search.cut import unit_form
    from kos_search.normal import check_form

    table = EXAMPLE_TABLE.replace("<td>Milk</td>", "<td>Milk</td>\n<td>a\\_b</td>")
    parts = picture(table)
    cut = cut_note(described(parts))
    unit_text = {u.unit_id: check_form(u.text) for u in cut.units}
    source = b"".join(parts).decode()
    quotes = ["<td>R&amp;D kitchen</td>", "<td>morning<br>shift</td>", "R\\&D kitchen logs invoice INV\\_2024\\_001",
              "<tr>\n<td>Bread</td>", "<td>a\\_b</td>"]
    assert "<td>Milk</td>\n<td>a\\_b</td>" in source          # two cells' lines: the unit holds them on one line with a separator
    assert not any(check_form(unit_form("<td>Milk</td>\n<td>a\\_b</td>")) in text for text in unit_text.values())
    for quote in quotes:
        assert quote in source
        assert any(check_form(unit_form(quote)) in text for text in unit_text.values()), quote
    # Docling writes a cell with html.escape alone: a backslash in a cell is the cell's own and stays, in the text and the needle
    assert "a\\_b" in cut.units[0].text and unit_form("<td>a\\_b</td>") == "a\\_b"
    # graph.py's form for the plain cells
    for quote in quotes[:3]:
        assert any(check_form(graph.unit_form(quote)) in text for text in unit_text.values()), quote


@pytest.mark.parametrize("described_note", [True, False])
def test_a_cell_longer_than_a_unit_leaves_no_table_tag_in_any_unit(described_note):
    long = "ab&amp;cd<br>ef " * 140          # about 2,100 characters of cell
    table = f"<table>\n<tr>\n<th>Head</th>\n</tr>\n<tr>\n<td>{long}</td>\n</tr>\n<tr>\n<td>{long}</td>\n<td>short</td>\n</tr>\n</table>"
    if described_note:
        parts = [("## P\n\n" + table + "\n").encode()]
        note = described(parts)
        source = b"".join(parts)
    else:
        note = plain_note("image", "## P\n\n" + table + "\n")
    cut = cut_note(note)
    assert len(cut.units) >= 3 and all(len(unit.text) <= LIMIT for unit in cut.units)
    for unit in cut.units:
        assert not any(mark in unit.text for mark in FORBIDDEN), repr(unit.text[-120:]) + repr(unit.text[:60])
        assert "<" not in unit.text and ">" not in unit.text, unit.text[:80]
    joined = " ".join(unit.text for unit in cut.units)
    assert joined.count("ab&cd ef") >= 2 * 130 and "short" in joined and "Head" in joined
    assert all(unit.text.strip() for unit in cut.units)       # a piece of only table tags is no unit: nothing empty is indexed or embedded
    if described_note:      # the byte ranges stay the raw source's, and what no unit covers holds no word
        assert [note[u.note_start:u.note_end] for u in cut.units] == [source[u.source_start:u.source_end] for u in cut.units]
        gaps, at = [], 0
        for unit in cut.units:
            gaps.append(source[at:unit.source_start])
            at = unit.source_end
        gaps.append(source[at:])
        uncovered = b"".join(gaps).decode()
        assert uncovered.count("<tr>") >= 1 and not re.sub(r"</?(?:table|tr|td|th)>|\s", "", uncovered)
        # every other unit keeps the ID it had in 13
        ids = [u.unit_id for u in cut.units]
        assert ids == sorted(ids, key=lambda i: int(i.rsplit(".", 1)[1])) and len(set(ids)) == len(ids)
        assert ids[0] == "mdfy-v3-17-f1.1" and ids[1] != "mdfy-v3-17-f1.2"


def test_a_tag_only_run_is_dropped_only_where_the_piece_was_cut_from_its_body():
    from kos_search.cut import render_text

    def cut(text, start, end):
        return render_text(text, None, tables=True, cut_start=start, cut_end=end)

    assert cut("Text\n\n<table>\n", False, True) == "Text\n\n"
    assert cut("</tr>\n</table>\n\nNext paragraph", True, False) == "\nNext paragraph"
    assert cut("<table>\n</table>\n\nNext", True, True) == "<table>\n</table>\n\nNext"      # a whole empty table stays as written
    # a whole, never-split text keeps the tags of a run with no text (the spec's "left as it stands")
    assert table_text("<table>\n<tr>\n<td>a</td>\r\n<td>b</td>\n</tr>\n</table>") == "<table>\n<tr>\n<td>a</td>\r\nb"
    crlf_last_no_cr = "<table>\r\n<tr>\r\n<td>a</td>\r\n</tr>\r\n</table>"
    assert table_text(crlf_last_no_cr) == crlf_last_no_cr
    bad = "Para.\n\n<table>\n<tr>\n<td>a<b>b</b></td>\n</tr>\n</table>"
    assert table_text(bad) == bad
    assert clean(b"</tr>\n</table>", "none", "pdf", None) == "</tr>\n</table>"      # a whole unit: nothing cut, nothing dropped
    # a whole section or fragment that is followed by another keeps the tags of a run with no text
    section = "## One\n\nPara.\n\n<table>\n<tr>\n<td>a<b>b</b></td>\n</tr>\n</table>\n"
    body = (section + "\n## Two\n\nMore text.\n").encode()
    assert clean(body[:len(section)], "backslash", "pdf", None, *edge_text(body, 0, len(section), "pdf"), False, False) \
        == section.strip()
    cut = cut_note(described([section.encode(), b"## Two\n\nMore text.\n"]))
    assert cut.units[0].text == section
    cut = cut_note(plain_note("pdf", section + "\n## Two\n\nMore text.\n"))
    assert "".join(unit.text for unit in cut.units).count("</table>") == 1       # headings cut it into whole sections


def test_a_paragraph_then_a_table_leaves_no_tag_at_the_cut():
    paragraph = "A paragraph about the kitchen list. " * 54          # about 1,900 characters
    table = EXAMPLE_TABLE + "\n"
    parts = [("## P\n\n" + paragraph + "\n\n" + table).encode()]
    note = described(parts)
    source = parts[0]
    cut = cut_note(note)
    assert len(cut.units) >= 2
    for unit in cut.units:
        assert not any(mark in unit.text for mark in FORBIDDEN), unit.text[-60:]
        assert note[unit.note_start:unit.note_end] == source[unit.source_start:unit.source_end]
    assert EXAMPLE_ROWS in "\n".join(unit.text for unit in cut.units).replace(" \n", "\n")
