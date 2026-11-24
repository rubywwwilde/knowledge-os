"""AC-2: workbooks from independent producers (XlsxWriter, openpyxl) convert to the values given to them."""

import datetime

import openpyxl
import xlsxwriter
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.worksheet.datavalidation import DataValidation

from memory_os.model_roles import ModelRoles
from sheet_fixtures import digits_png
from sheet_support import cells_by_sheet, convert, unescape

WHEN = datetime.datetime(2025, 3, 4, 13, 45, 30)
STRINGS = ["North pier", "ұ ү қ", "a | b", "#hash"]


def write_xlsxwriter(path, *, date_1904=False, constant_memory=False, picture=None):
    book = xlsxwriter.Workbook(path, {"date_1904": date_1904, "constant_memory": constant_memory})
    sheet = book.add_worksheet("Data")
    date = book.add_format({"num_format": "yyyy-mm-dd"})
    moment = book.add_format({"num_format": "yyyy-mm-dd hh:mm:ss"})
    percent = book.add_format({"num_format": "0.0%"})
    money = book.add_format({"num_format": '#,##0.00 "₸"'})
    writes = [(index, 0, "string", text) for index, text in enumerate(STRINGS)]
    writes += [(0, 1, "number", 1234.5), (1, 1, "number", 7), (2, 1, "datetime", (WHEN, date)),
               (3, 1, "datetime", (WHEN, moment)), (4, 1, "number", (0.125, percent)),
               (5, 1, "number", (99.5, money)), (15, 1, "number", (0.688188223748111, percent)), (6, 1, "boolean", True), (7, 1, "boolean", False),
               (8, 1, "formula", ("=1/0", "#DIV/0!")), (9, 1, "formula", ("=SUM(B1:B2)", 1241.5))]
    for index in range(4):
        writes.append((index + 10, 0, "string", ["North", "South", "East", "West"][index]))
        writes.append((index + 10, 1, "number", [14, 22, 9, 11][index]))
    for row_number, column, kind, value in sorted(writes, key=lambda item: (item[0], item[1])):
        if kind == "string":
            sheet.write_string(row_number, column, value)
        elif kind == "number":
            sheet.write_number(row_number, column, *(value if isinstance(value, tuple) else (value,)))
        elif kind == "datetime":
            sheet.write_datetime(row_number, column, *value)
        elif kind == "boolean":
            sheet.write_boolean(row_number, column, value)
        else:
            sheet.write_formula(row_number, column, value[0], None, value[1])
    if not constant_memory:
        sheet.merge_range("D1:E1", "Merged value")
        sheet.write_comment("A1", "XWCOMMENT")
        sheet.write_url("A6", "https://example.test/x", string="site")
        sheet.data_validation("C3", {"validate": "list", "source": ["a", "b"]})
        sheet.conditional_format("B1:B2", {"type": "cell", "criteria": ">", "value": 3,
                                           "format": book.add_format({"bold": True})})
    if not constant_memory:
        chart = book.add_chart({"type": "column"})
        chart.add_series({"categories": "=Data!$A$11:$A$14", "values": "=Data!$B$11:$B$14", "name": "Visits"})
        sheet.insert_chart("G2", chart)
        shown = book.add_worksheet("Hidden")
        shown.write_string(0, 0, "hidden text")
        shown.hide()
        secret = book.add_worksheet("Secret")
        secret.write_string(0, 0, "secret text")
        secret.very_hidden()
        second = book.add_chart({"type": "line"})
        second.add_series({"categories": "=Data!$A$11:$A$14", "values": "=Data!$B$11:$B$14"})
        book.add_chartsheet("Chart sheet").set_chart(second)
    if picture is not None:
        sheet.insert_image("G20", picture, {"description": "Gauge picture", "object_position": 3})
    book.close()


EXPECTED = {
    "A1": "North pier", "A2": "ұ ү қ", "A3": "a | b", "A4": "#hash",
    "B1": "1234.5", "B2": "7", "B3": "2025-03-04", "B4": "2025-03-04 13:45:30", "B5": "12.5%", "B6": "99.50 ₸",
    "B7": "TRUE", "B8": "FALSE", "B9": "#DIV/0!", "B10": "1241.5",
    "B16": "68.8%", "A11": "North", "B11": "14", "A12": "South", "B12": "22", "A13": "East", "B13": "9", "A14": "West", "B14": "11",
}


def shown_of(tmp_path, data, sheet=1, **options):
    result, events, _ = convert(tmp_path, data, "xlsx", roles=ModelRoles(), **options)
    assert result.outcome == "done", result.reason
    return result, {a: unescape(t) for a, t in cells_by_sheet(result.markdown)[sheet].items()}


def test_xlsxwriter_values_equal_the_values_given(tmp_path):
    path = tmp_path / "w.xlsx"
    write_xlsxwriter(path)
    result, shown = shown_of(tmp_path, path.read_bytes())
    for address, value in EXPECTED.items():
        assert shown[address] == value, address
    assert shown["D1"] == "Merged value"
    assert result.summary["merged_ranges"] == 1 and result.summary["comments"] == 1
    assert result.summary["hyperlinks"] == 1 and result.summary["data_validations"] == 1
    assert result.summary["conditional_formats"] == 1
    assert result.summary["hidden_sheets"] == 1 and result.summary["very_hidden_sheets"] == 1
    assert result.summary["chart_sheets"] == 1
    assert "[site](https://example.test/x)" in result.markdown
    assert "## Sheet 2 (hidden) · Hidden" in result.markdown and "## Sheet 3 (very hidden) · Secret" in result.markdown
    assert "XWCOMMENT" not in result.markdown


def test_xlsxwriter_chart_table_equals_its_cache(tmp_path):
    path = tmp_path / "w.xlsx"
    write_xlsxwriter(path)
    result, _ = shown_of(tmp_path, path.read_bytes())
    assert "**Chart 1** · column" in result.markdown
    assert "| Series | North | South | East | West |\n| --- | --- | --- | --- | --- |\n| Visits | 14 | 22 | 9 | 11 |" \
        in result.markdown
    assert result.summary["charts_from_cells"] == 0 and result.summary["charts"] == 2


def test_the_1904_workbook_shows_the_same_date(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    write_xlsxwriter(first / "w.xlsx")
    write_xlsxwriter(second / "w.xlsx", date_1904=True)
    _, a = shown_of(first, (first / "w.xlsx").read_bytes())
    result, b = shown_of(second, (second / "w.xlsx").read_bytes())
    assert a["B3"] == b["B3"] == "2025-03-04" and a["B4"] == b["B4"]
    assert "date_system=1904" in "".join(e.text for e in convert(second, (second / "w.xlsx").read_bytes(), "xlsx",
                                                                 roles=ModelRoles())[1])


def test_constant_memory_workbook_with_inline_strings_gives_the_same_body(tmp_path):
    shared, inline = tmp_path / "a", tmp_path / "b"
    shared.mkdir()
    inline.mkdir()
    write_xlsxwriter(shared / "w.xlsx", constant_memory=False)
    write_xlsxwriter(inline / "w.xlsx", constant_memory=True)
    with_strings = (shared / "w.xlsx").read_bytes()
    assert b"inlineStr" in __import__("zipfile").ZipFile(inline / "w.xlsx").read("xl/worksheets/sheet1.xml")
    _, a = shown_of(shared, with_strings)
    _, b = shown_of(inline, (inline / "w.xlsx").read_bytes())
    for address in EXPECTED:
        assert a[address] == b[address] == EXPECTED[address]


def write_openpyxl(path):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Data"
    sheet["A1"], sheet["B1"] = "Month", "Visits"
    for index, (name, value) in enumerate([("Mar", 14), ("Apr", 22), ("May", 9)], 2):
        sheet.cell(index, 1, name)
        sheet.cell(index, 2, value)
    sheet["D1"] = WHEN
    sheet["D2"] = datetime.date(2025, 3, 4)
    sheet["D3"] = 0.25
    sheet["D3"].number_format = "0.0%"
    sheet["D4"] = "=SUM(B2:B4)"
    sheet["D5"] = True
    sheet["D6"] = "#N/A"
    sheet["D6"].data_type = "e"
    sheet.merge_cells("F1:G1")
    sheet["F1"] = "Merged"
    sheet["A8"].comment = Comment("OPCOMMENT", "Someone")
    sheet["A9"] = "link"
    sheet["A9"].hyperlink = "https://example.test/o"
    validation = DataValidation(type="list", formula1='"x,y"')
    sheet.add_data_validation(validation)
    validation.add("A10")
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=4), titles_from_data=True)
    chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=4))
    sheet.add_chart(chart, "J2")
    book.create_sheet("Late").sheet_state = "hidden"
    book.create_sheet("Deep").sheet_state = "veryHidden"
    book.save(path)


def test_openpyxl_values_and_the_chart_filled_from_cells(tmp_path):
    path = tmp_path / "o.xlsx"
    write_openpyxl(path)
    result, shown = shown_of(tmp_path, path.read_bytes())
    expected = {"A1": "Month", "B1": "Visits", "A2": "Mar", "B2": "14", "A3": "Apr", "B3": "22", "A4": "May",
                "B4": "9", "D1": "2025-03-04 13:45:30", "D2": "2025-03-04", "D3": "25.0%", "D5": "TRUE",
                "D6": "#N/A", "F1": "Merged", "A9": "[link](https://example.test/o)"}
    for address, value in expected.items():
        assert shown[address] == value, address
    assert "D4" not in shown and result.summary["formulas"] == 1 and result.summary["formulas_without_value"] == 1
    assert "| Series | Mar | Apr | May |\n| --- | --- | --- | --- |\n| Visits | 14 | 22 | 9 |" in result.markdown
    assert result.summary["charts_from_cells"] == 1 and result.summary["charts"] == 1
    assert "OPCOMMENT" not in result.markdown and result.summary["comments"] == 1
    assert result.summary["hidden_sheets"] == 1 and result.summary["very_hidden_sheets"] == 1
    assert "(hidden) · Late" in result.markdown and "(very hidden) · Deep" in result.markdown
    assert result.markdown.count("*No cells with values*") == 2


def test_an_embedded_picture_is_numbered_with_its_alt_text_and_unread_without_a_role(tmp_path):
    png = tmp_path / "p.png"
    png.write_bytes(digits_png("4821"))
    path = tmp_path / "w.xlsx"
    write_xlsxwriter(path, picture=str(png))
    result, _ = shown_of(tmp_path, path.read_bytes())
    assert result.summary["pictures"] == 1 and result.summary["visual_unread"] == 1
    assert "*Picture 1 (sheet 1) — not read*" in result.markdown
    assert "Alt text: Gauge picture" in result.markdown
