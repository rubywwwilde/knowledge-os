"""AC-1: a fictional workbook gives one part per sheet with every cell value as specified."""

import re

import sheet_fixtures as fixtures
from memory_os.markdown_escape import escape_inline
from memory_os.model_roles import ModelRoles
from sheet_support import cells_by_sheet, convert, unescape


def main(tmp_path):
    return convert(tmp_path, fixtures.main_workbook(), "xlsx", roles=ModelRoles())


def test_five_parts_in_workbook_order_with_their_marks(tmp_path):
    result, _, _ = main(tmp_path)
    assert result.outcome == "done", result.reason
    body = result.markdown
    headings = re.findall(r"^## Sheet (\d+)(?: \(([^)]*)\))? · (.*?) <a id=\"mdfy-xlsx-0-s\1\"></a>$", body, re.M)
    assert [(n, marks) for n, marks, _ in headings] == [("1", ""), ("2", "hidden"), ("3", "very hidden"),
                                                       ("4", "chart sheet"), ("5", "")]
    assert headings[0][2] == escape_inline(fixtures.SHEET_NAME)
    assert "*Macro sheet — not read*" in body


def test_every_shown_cell_equals_its_expected_value_and_its_escaped_form(tmp_path):
    result, _, _ = main(tmp_path)
    shown = cells_by_sheet(result.markdown)[1]
    expected = dict(fixtures.SHEET1_EXPECTED)
    long_text = expected.pop("C26")
    assert shown.pop("C25") == f"[link text]({fixtures.LINK_SHOWN})"
    expected.pop("C25")
    assert set(shown) | {"C25"} == set(fixtures.SHEET1_EXPECTED)
    for address, value in expected.items():
        assert unescape(shown[address]) == value, address
        assert shown[address] == escape_inline(value.strip(" \t\r\n")).replace("\n", "<br>"), address
    assert shown["C26"] == long_text[:100] + " … (C26)"


def test_tables_start_at_the_first_shown_row_and_column_and_skip_empty_ones(tmp_path):
    result, _, _ = main(tmp_path)
    rows = re.findall(r"^\| (\d+) \|", result.markdown.split("## Sheet 2")[0], re.M)
    assert [int(r) for r in rows] == fixtures.SHEET1_SHOWN_ROWS
    assert "| # | C | D | E | F | G | I |" in result.markdown


def test_merged_range_shows_its_top_left_value_once(tmp_path):
    result, _, _ = main(tmp_path)
    assert result.markdown.count("Merged top") == 1
    assert "covered" not in result.markdown
    assert result.summary["merged_hidden_values"] == 1 and result.summary["merged_ranges"] == 1


def test_the_long_cell_follows_its_block_and_its_markers_are_text(tmp_path):
    result, _, _ = main(tmp_path)
    body = result.markdown
    paragraph = body[body.index("**C26** · "):body.index("**Chart 1**")]
    lines = paragraph.split("\n")
    assert "\\---\\" in lines and "\\- item\\" in lines and "1\\. second\\" in lines
    assert not any(re.match(r"^(---|- |1\. )", line) for line in lines)


def test_charts_text_boxes_and_connectors(tmp_path):
    result, _, _ = main(tmp_path)
    body = result.markdown
    assert "| Series | Q1 / Jan | Q1 / Feb | Q2 / Mar | Q2 / Apr |" in body
    assert "**Chart 2** · column\n\\<!--\n" in body
    assert "## Sheet 2 (hidden)" in body
    assert body.count("*Chart (sheet 1) — not read*") == 1
    assert "**Text box**\n\nCounts from the north gauge only.\n\n\\# x" in body
    assert "**Chart 3** · column\nSheet chart" in body
    assert result.summary["drawn_unread"] == 1 and result.summary["text_boxes"] == 1
    assert "FALLBACKTEXT" not in body


def test_nothing_that_is_counted_only_appears(tmp_path):
    result, _, _ = main(tmp_path)
    for secret in ("SECRETCOMMENT", "SECRETHEADER", "Hidden Person", "Last Editor", "PHONETICREADING",
                   "example.test/a b"):
        assert secret not in result.markdown
    assert fixtures.LINK_SHOWN in result.markdown
    assert result.markdown.count("](") == 1


def test_the_summary_equals_the_expected_counts_and_no_request_is_made(tmp_path):
    result, events, _ = main(tmp_path)
    for key, value in fixtures.MAIN_COUNTS.items():
        assert result.summary[key] == value, key
    expected_cells = len(fixtures.SHEET1_EXPECTED) + 1 + 2
    assert result.summary["cells"] == expected_cells
    assert result.model is None
    assert not any(e.block.startswith("PAGE_MODEL") for e in events)


def test_the_header_names_properties_without_people(tmp_path):
    result, _, _ = main(tmp_path)
    head = result.markdown.split("\n---\n\n", 1)[0]
    assert "xlsx_properties: {title: Monitoring әғқңөұүһі, created: '2025-01-02T03:04:05Z', " \
           "modified: '2025-02-02T23:05:06Z'}" in head
    assert "Ivan Invented" not in head
    assert head.count("\n") <= 9


def test_trace_follows_the_specified_stages(tmp_path):
    _, events, _ = main(tmp_path)
    blocks = [e.block for e in events]
    assert blocks.count("XLSX_SHEET_SCANNED") == 3 and blocks.count("XLSX_SHEET_READ") == 5
    assert next(e for e in events if e.block == "ROUTE_SELECTED").facts["kind"] == "xlsx"
    inspected = next(e for e in events if e.block == "XLSX_INSPECTED")
    assert inspected.facts["sheets"] == "5" and inspected.facts["date_system"] == "1900"
    forms = [e.facts["form"] for e in events if e.block == "XLSX_SHEET_READ"]
    assert set(forms) <= {"full", "none"}
    assert blocks[-1] == "FINISHED" and events[-1].facts["outcome"] == "success"


def cells(tmp_path, rows, **options):
    data = fixtures.small_workbook(rows, **options)
    result, events, _ = convert(tmp_path, data, "xlsx", roles=ModelRoles())
    assert result.outcome == "done", result.reason
    return result, {a: unescape(t) for a, t in cells_by_sheet(result.markdown)[1].items()}


def test_cell_types_that_do_not_fit_are_shown_as_written_and_counted(tmp_path):
    c, row = fixtures.c, fixtures.row
    result, shown = cells(tmp_path, [
        row(1, c("A1", "2", "b"), c("B1", "abc"), c("C1", "1e999"), c("D1", "text", "str"), c("E1", "#N/A", "e")),
        row(2, c("A2", "7", "s", extra=' vm="1"'), c("B2", "0x10"), c("C2", " 5")),
    ], strings=["a", "b", "c", "d", "e", "f", "g", "h"])
    assert shown == {"A1": "2", "B1": "abc", "C1": "1e999", "D1": "text", "E1": "#N/A", "A2": "h", "B2": "0x10",
                     "C2": "5"}
    assert result.summary["values_invalid"] == 5 and result.summary["rich_values"] == 1


def test_a_value_over_the_text_limit_is_cut_and_counted(tmp_path):
    c, row = fixtures.c, fixtures.row
    long = "ab" * 20_000
    result, shown = cells(tmp_path, [row(1, c("A1", long, "str"), c("B1", "5"))])
    body = result.markdown
    paragraph = body[body.index("**A1** · "):body.index("<!--mdfy-xlsx-0-more-1-->")]
    remainder = body[body.index("<!--mdfy-xlsx-0-more-1-->\n") + len("<!--mdfy-xlsx-0-more-1-->\n"):
                     body.index("\n<!--mdfy-xlsx-0-more-1-end-->")]
    assert remainder.endswith(" …") and result.summary["texts_cut"] == 1
    kept = sum(ch in "ab" for ch in paragraph.removeprefix("**A1** · ") + remainder)
    assert kept == 32_767 and shown["A1"].endswith(" … (A1)")


def test_covered_cells_and_empty_rows_do_not_widen_the_table(tmp_path):
    c, row = fixtures.c, fixtures.row
    book = fixtures.Book()
    book.sheet("S", fixtures.sheet_xml([row(2, c("B2", 1), c("C2", 2)), row(3, c("B3", 3)), row(4)],
                                       after='<mergeCells count="1"><mergeCell ref="B2:C3"/></mergeCells>'))
    result, events, _ = convert(tmp_path, book.build(), "xlsx", roles=ModelRoles())
    shown = {a: unescape(t) for a, t in cells_by_sheet(result.markdown)[1].items()}
    assert shown == {"B2": "1"} and "| # | B | C |" in result.markdown
    assert result.summary["merged_hidden_values"] == 2 and result.summary["cells"] == 1


def test_a_custom_format_overrides_a_built_in_id_and_an_unknown_style_is_general(tmp_path):
    c, row = fixtures.c, fixtures.row
    styles = (f'{fixtures.XML_HEAD}<styleSheet xmlns="{fixtures.NS_M}"><numFmts count="1">'
              '<numFmt numFmtId="14" formatCode="0.0"/></numFmts><cellXfs count="3"><xf numFmtId="0"/>'
              '<xf numFmtId="14"/><xf numFmtId="15"/></cellXfs></styleSheet>')
    _, shown = cells(tmp_path, [row(1, c("A1", "45659", s=1), c("B1", "45659", s=2), c("C1", "45659", s=9))],
                     styles=styles)
    assert shown == {"A1": "45659.0", "B1": "2025-01-02", "C1": "45659"}


def test_dates_in_a_worksheet_with_the_1904_system_flag(tmp_path):
    c, row = fixtures.c, fixtures.row
    styles = (f'{fixtures.XML_HEAD}<styleSheet xmlns="{fixtures.NS_M}"><cellXfs count="2"><xf numFmtId="0"/>'
              '<xf numFmtId="14"/></cellXfs></styleSheet>')
    result, shown = cells(tmp_path, [row(1, c("A1", "0", s=1), c("B1", "1462", s=1))], styles=styles, date1904=True)
    assert shown == {"A1": "1904-01-01", "B1": "1908-01-02"}
