"""SPEC-337 parts 2 and 3: the copy of a Word file that Docling reads, and the guard that tells a paragraph missing from its reply.

Pure: invented parts of a Word file, edited in place by `word_copy` and read back. The end-to-end test with the pinned Docling worker
is in `test_docling_default.py`."""

import pytest
from lxml import etree

from memory_os.converters.docx_copy import letters, missing, word_copy
from memory_os.converters.docx_numbers import MATH_BREAK, W

from test_docx_numbers import DEFINITION, NS, abstract, lvl, num, p


def document(inside):
    return etree.fromstring(f"<w:document {NS}><w:body>{inside}<w:sectPr/></w:body></w:document>")


def copy(inside, definitions="", styles="", notes=None):
    root = document(inside)
    numbering = etree.fromstring(f"<w:numbering {NS}>{definitions}</w:numbering>") if definitions else None
    parts = {kind: etree.fromstring(f"<w:{kind}s {NS}>{body}</w:{kind}s>") for kind, body in (notes or {}).items()}
    counts, expected = word_copy(root, numbering, etree.fromstring(f"<w:styles {NS}>{styles}</w:styles>") if styles else None, parts)
    return root, counts, expected


def text_of(paragraph):
    return "".join(t.text or "" for t in paragraph.iter(W + "t"))


def texts(root):
    return [text_of(x) for x in root.iter(W + "p")]


def lists(root):
    """The list id of each paragraph that is still an item, None for the others."""
    return [x.find(f"{W}pPr/{W}numPr/{W}numId").get(W + "val") if x.find(f"{W}pPr/{W}numPr") is not None else None
            for x in root.iter(W + "p")]


LIST = DEFINITION + num(1, 1)


# ---- numbers and runs of items --------------------------------------------------------------------------------------------

def test_the_number_is_the_first_word_of_the_paragraph_and_no_list_is_left_to_docling_to_count():
    root, counts, _ = copy(p(1, text="First") + p(1, text="Second") + p(1, 1, text="Under"), LIST)
    assert texts(root) == ["1. First", "2. Second", "2.1. Under"]
    assert counts == {"numbers": 3, "unknown": 0, "notes": 0}
    assert all(node.find(W + "numId").get(W + "val").startswith("9") for node in root.iter(W + "numPr"))      # a list defined nowhere


def test_two_parts_of_one_list_with_text_between_are_two_lists_so_docling_cannot_join_them():
    root, _, _ = copy(p(1, text="A") + p(1, text="B") + p(text="Between") + p(1, text="C"), LIST)
    ids = lists(root)
    assert texts(root) == ["1. A", "2. B", "Between", "3. C"]
    assert ids[0] == ids[1] and ids[2] is None and ids[3] not in (None, ids[0])


def test_a_blank_line_does_not_end_a_run_and_a_table_does():
    blank = "<w:p/>"
    table = '<w:tbl><w:tblGrid><w:gridCol/></w:tblGrid><w:tr><w:tc><w:p><w:r><w:t>cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
    root, _, _ = copy(p(1, text="A") + blank + p(1, text="B") + table + p(1, text="C"), LIST)
    ids = [i for i in lists(root) if i]
    assert ids[0] == ids[1] and ids[2] != ids[0]


def test_levels_of_a_run_have_no_gaps_even_when_the_list_begins_deep():
    root, _, _ = copy(p(1, 1, text="Deep") + p(1, 0, text="Top"), LIST)
    levels = [n.find(W + "ilvl").get(W + "val") for n in root.iter(W + "numPr")]
    assert levels == ["0", "0"]


def test_a_heading_ends_the_run_and_stands_with_its_number_without_being_an_item():
    styles = ('<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
              '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style>')
    definitions = abstract(1, lvl(0, style="Heading1")) + num(1, 1)
    root, _, _ = copy(p(using="Heading1", text="Subject") + p(using="Heading1", text="Next"), definitions, styles)
    assert texts(root) == ["1. Subject", "2. Next"] and lists(root) == [None, None]


def test_an_unknown_number_is_written_as_the_words_and_counted_apart():
    root, counts, _ = copy(p(1, text="Clause"), abstract(1, lvl(0, "ordinalText")) + num(1, 1))
    assert texts(root) == ["[number not shown] Clause"] and counts["unknown"] == 1 and counts["numbers"] == 0


def test_bullets_stay_bullets_and_a_sign_is_written():
    definitions = abstract(1, lvl(0, "bullet", text="\u2022"), lvl(1, "bullet", text="\u2713")) + num(1, 1)
    root, counts, _ = copy(p(1, 0, text="Dot") + p(1, 1, text="Tick"), definitions)
    assert texts(root) == ["Dot", "\u2713 Tick"] and counts["numbers"] == 1


# ---- tracked changes, fields, links, controls --------------------------------------------------------------------------------

def run(text):
    return f"<w:r><w:t xml:space='preserve'>{text}</w:t></w:r>"


def test_inserted_and_moved_words_stand_in_their_paragraph_and_deleted_and_moved_away_words_do_not():
    inside = ("<w:p>" + run("a ") + f'<w:ins w:id="1">{run("ins ")}</w:ins><w:del w:id="2"><w:r><w:delText>gone</w:delText></w:r></w:del>'
              f'<w:moveTo w:id="3">{run("moved ")}</w:moveTo><w:moveFrom w:id="4">{run("away")}</w:moveFrom>'
              f'<w:fldSimple w:instr="REF x">{run("clause 7 ")}</w:fldSimple><w:hyperlink>{run("link")}</w:hyperlink></w:p>')
    root, _, expected = copy(inside)
    assert texts(root) == ["a ins moved clause 7 link"]
    assert expected == ["a ins moved clause 7 link"]
    assert all(r.getparent().tag == W + "p" for r in root.iter(W + "r"))


def test_the_instruction_of_a_field_is_never_text():
    inside = ('<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>REF _Ref1 \\r</w:instrText></w:r>'
              '<w:r><w:fldChar w:fldCharType="separate"/></w:r>' + run("clause 2.2") + '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
    root, _, expected = copy(inside)
    assert texts(root) == ["clause 2.2"] and expected == ["clause 2.2"]


def test_a_content_control_around_a_clause_gives_the_clause_to_the_body_and_a_deleted_row_is_gone():
    control = f'<w:sdt><w:sdtPr><w:alias w:val="x"/></w:sdtPr><w:sdtContent>{p(1, text="Inside")}</w:sdtContent></w:sdt>'
    row = lambda name, mark: f'<w:tr><w:trPr>{mark}</w:trPr><w:tc><w:p><w:r><w:t>{name}</w:t></w:r></w:p></w:tc></w:tr>'
    table = f'<w:tbl><w:tblGrid><w:gridCol/></w:tblGrid>{row("kept", "")}{row("dropped", "<w:del/>")}</w:tbl>'
    root, _, _ = copy(control + table, LIST)
    assert texts(root) == ["1. Inside", "kept"]
    assert root.find(f".//{W}sdt") is None and [c.tag for c in root.find(W + "body")][:2] == [W + "p", W + "tbl"]


def test_raised_and_lowered_digits_stay_raised_and_lowered_and_other_looks_are_taken_off():
    raised = '<w:r><w:rPr><w:vertAlign w:val="superscript"/><w:b/></w:rPr><w:t>6</w:t></w:r>'
    lowered = '<w:r><w:rPr><w:vertAlign w:val="subscript"/></w:rPr><w:t>2</w:t></w:r>'
    word = '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>th</w:t></w:r>'
    root, _, _ = copy(f"<w:p>{run('10')}{raised}{run(' H')}{lowered}{run('O 5')}{word}</w:p>")
    assert texts(root) == ["10\u2076 H\u2082O 5th"] and root.find(f".//{W}rPr") is None


# ---- foot and end notes ---------------------------------------------------------------------------------------------------------

def test_a_note_stands_after_the_text_with_its_mark_and_the_reference_is_the_same_mark():
    body = f'<w:p>{run("Text")}<w:r><w:footnoteReference w:id="2"/></w:r></w:p><w:p>{run("More")}<w:r><w:endnoteReference w:id="3"/></w:r></w:p>'
    notes = {"footnote": f'<w:footnote w:id="2"><w:p><w:r><w:footnoteRef/></w:r>{run("first part")}</w:p><w:p>{run("second part")}</w:p></w:footnote>',
             "endnote": f'<w:endnote w:id="3"><w:p>{run("the end")}</w:p></w:endnote>'}
    root, counts, expected = copy(body, notes=notes)
    assert texts(root) == ["Text[^1]", "More[^e1]", "[^1] first part", "second part", "[^e1] the end"]
    assert counts["notes"] == 2 and expected == ["Text[^1]", "More[^e1]", "first part", "second part", "the end"]
    assert root.find(f".//{W}footnoteReference") is None and root.find(W + "body")[-1].tag == W + "sectPr"


def test_a_note_in_a_table_cell_is_written_after_a_line_of_its_own_mark():
    cell = f'<w:tbl><w:tblGrid><w:gridCol/></w:tblGrid><w:tr><w:tc><w:p>{run("In cell")}<w:r><w:footnoteReference w:id="2"/></w:r></w:p></w:tc></w:tr></w:tbl>'
    note = {"footnote": f'<w:footnote w:id="2"><w:tbl><w:tblGrid><w:gridCol/></w:tblGrid><w:tr><w:tc><w:p>{run("boxed note")}</w:p></w:tc></w:tr></w:tbl></w:footnote>'}
    root, _, _ = copy(cell, notes=note)
    assert texts(root) == ["In cell[^1]", "[^1] ", "boxed note"]


def test_a_reference_to_a_deleted_note_gives_no_note_and_the_note_of_a_deleted_reference_is_not_written():
    body = f'<w:p>{run("Text")}<w:del w:id="9"><w:r><w:footnoteReference w:id="2"/></w:r></w:del></w:p>'
    root, counts, expected = copy(body, notes={"footnote": f'<w:footnote w:id="2"><w:p>{run("never shown")}</w:p></w:footnote>'})
    assert texts(root) == ["Text"] and counts["notes"] == 0 and expected == ["Text"]


# ---- tables with rows of another width -----------------------------------------------------------------------------------------

def cells(*names, before=0, after=0, span=None):
    pr = (f'<w:gridBefore w:val="{before}"/>' if before else "") + (f'<w:gridAfter w:val="{after}"/>' if after else "")
    return ("<w:tr>" + (f"<w:trPr>{pr}</w:trPr>" if pr else "")
            + "".join(f'<w:tc>{f"<w:tcPr><w:gridSpan w:val={chr(34)}{span}{chr(34)}/></w:tcPr>" if span else ""}<w:p><w:r><w:t>{n}</w:t></w:r></w:p></w:tc>' for n in names)
            + "</w:tr>")


def rows_of(root):
    return [[text_of(c) for c in row.findall(W + "tc")] for row in root.iter(W + "tr")]


def test_every_row_of_a_table_gets_the_width_of_the_widest_and_no_cell_with_text_changes():
    table = ('<w:tbl><w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>' + cells("a1", "a2") + cells("b2", before=1)
             + cells("c1", after=1) + cells("d1") + cells("e1", "e2", "e3") + "</w:tbl>")
    root, _, _ = copy(table)
    assert rows_of(root) == [["a1", "a2", ""], ["", "b2", ""], ["c1", "", ""], ["d1", "", ""], ["e1", "e2", "e3"]]
    assert len(root.find(f".//{W}tblGrid")) == 3 and root.find(f".//{W}gridBefore") is None


def test_a_cell_that_spans_columns_counts_as_that_many():
    table = '<w:tbl><w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>' + cells("wide", span=2) + cells("x", "y") + "</w:tbl>"
    root, _, _ = copy(table)
    assert rows_of(root) == [["wide"], ["x", "y"]]


def test_a_huge_gap_is_bounded():
    table = '<w:tbl><w:tblGrid><w:gridCol/></w:tblGrid>' + cells("x", before=60_000) + "</w:tbl>"
    root, _, _ = copy(table)
    assert len(rows_of(root)[0]) <= 66


# ---- the guard -----------------------------------------------------------------------------------------------------------------------

def said(*texts_):
    return [{"text": t} for t in texts_]


def test_a_lost_paragraph_is_told_by_its_number_and_a_whole_reply_gives_none():
    assert missing(["Alpha beta", "Gamma delta", "Epsilon"], said("- 1. Alpha beta", "Epsilon")) == [2]
    assert missing(["Alpha beta", "Gamma delta"], said("- 1. Alpha beta", "**Gamma** delta")) == []


def test_form_is_never_an_alarm_but_a_wrong_order_is_not_seen_either():
    assert missing(["A\u2019s ten (10) items", "Second"], said("a\u2019s TEN \\(10\\) items<br>", "Second")) == []
    assert missing(["First one", "Second one"], said("Second one", "First one")) == []


def test_equal_paragraphs_are_each_looked_for_and_one_copy_for_two_is_one_lost():
    assert missing(["Same", "Same"], said("Same")) == [2]
    assert missing(["Same", "Same"], said("Same", "Same")) == []


def test_a_formula_divides_a_paragraph_and_is_not_compared():
    assert missing([f"Energy{MATH_BREAK}is large"], said("Energy", "E = m c\u00b2", "is large")) == []
    assert missing([f"Energy{MATH_BREAK}is large"], said("Energy", "E = m c\u00b2")) == [1]


def test_the_cells_of_a_table_in_a_reply_are_looked_in_too():
    items = [{"text": "", "rows": [[{"text": "Steel"}, {"text": "Iron"}], ["Tin"]]}]
    assert missing(["Steel", "Iron", "Tin"], items) == []
    assert missing(["Steel", "Zinc"], items) == [2]


def test_a_cell_merged_into_the_one_above_and_a_copy_of_a_text_box_for_old_programs_are_not_expected():
    merged = ('<w:tbl><w:tblGrid><w:gridCol/></w:tblGrid><w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p><w:r><w:t>top</w:t></w:r></w:p></w:tc></w:tr>'
              '<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p><w:r><w:t>hidden</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
    box = ('<w:p><mc:AlternateContent><mc:Choice Requires="wps"><w:txbxContent><w:p><w:r><w:t>boxed words</w:t></w:r></w:p></w:txbxContent></mc:Choice>'
           '<mc:Fallback><w:txbxContent><w:p><w:r><w:t>boxed words</w:t></w:r></w:p></w:txbxContent></mc:Fallback></mc:AlternateContent></w:p>')
    _, _, expected = copy(merged + box)
    assert "hidden" not in expected and expected.count("boxed words") == 1


def test_a_word_under_a_reading_aid_that_the_reply_loses_makes_the_paragraph_missing():
    ruby = ('<w:p><w:r><w:t>Before </w:t></w:r><w:ruby><w:rt><w:r><w:t>kana</w:t></w:r></w:rt><w:rubyBase><w:r><w:t>kanji</w:t></w:r></w:rubyBase></w:ruby></w:p>')
    _, _, expected = copy(ruby)
    assert missing(expected, said("Before")) == [1]
    assert missing(expected, said("Before kana kanji")) == []


def test_only_letters_and_digits_are_compared():
    assert letters("Ab-C! 12, \u00c9") == "abc12\u00e9" and letters("\uff21\uff22 \u2460") == "ab1"      # NFKC: full-width and circled forms


def test_a_paragraph_whose_mark_was_deleted_but_whose_words_remain_ends_the_run_of_items():
    merged = ('<w:p><w:pPr><w:rPr><w:del w:id="1"/></w:rPr></w:pPr>' + run("words that stay") + "</w:p>")
    root, _, _ = copy(p(1, text="A") + merged + p(1, text="B"), LIST)
    ids = lists(root)
    assert texts(root) == ["1. A", "words that stay", "2. B"] and ids[1] is None and ids[0] != ids[2]


def test_a_numbered_list_in_a_text_box_stands_once_and_not_again_in_the_copy_for_old_programs():
    item = p(1, text="boxed clause")
    box = (f'<w:p><mc:AlternateContent><mc:Choice Requires="wps"><w:txbxContent>{item}</w:txbxContent></mc:Choice>'
           f'<mc:Fallback><w:txbxContent>{p(text="boxed clause")}</w:txbxContent></mc:Fallback></mc:AlternateContent></w:p>')
    root, counts, _ = copy(box, LIST)
    assert sum("boxed clause" in (t.text or "") for t in root.iter(W + "t")) == 1 and counts["unknown"] == 1


def test_a_word_file_may_have_as_many_chunks_as_a_pdf_and_another_kind_keeps_its_limit(monkeypatch):
    """The worker stops at 16,384 chunks for a PDF and a Word file (SPEC-337) and at 8,192 for the others."""
    from memory_os.converters import docling_structured_child as child

    monkeypatch.setattr(child, "hybrid_chunker", lambda tokenizer: None)
    monkeypatch.setattr(child, "chunk_references", lambda doc, chunker: ([f"#/texts/{n}"] for n in range(9000)))
    items = [{"id": f"#/texts/{n}", "kind": "text", "location": {}} for n in range(9000)]
    with pytest.raises(child.WorkerError):
        child.chunk_document(None, items, {}, "tokenizer")
    assert len(child.chunk_document(None, items, {}, "tokenizer", child.PDF_ITEM_LIMIT)) == 9000


def test_a_picture_that_stands_only_in_the_copy_for_old_programs_stays_and_the_words_of_the_box_stand_once():
    ink = '<a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" r:embed="rId9" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
    box = (f'<w:p><mc:AlternateContent><mc:Choice Requires="wps"><w:txbxContent>{p(text="boxed words")}</w:txbxContent></mc:Choice>'
           f'<mc:Fallback><w:pict>{ink}<w:txbxContent>{p(text="boxed words")}</w:txbxContent></w:pict></mc:Fallback></mc:AlternateContent></w:p>')
    root, _, _ = copy(box)
    assert sum("boxed words" in (t.text or "") for t in root.iter(W + "t")) == 1
    assert len(list(root.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}blip"))) == 1
