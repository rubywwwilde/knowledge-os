"""AC-14 to AC-17 (SPEC-019, the pre-merge amendment of 2026-11-24): cell values and counters, number-format caps,
merged ranges, hidden columns, element and style budgets, picture anchors, and the CSV dialect.

Every expected value is written by hand in `scenarios/sheet_fixtures.py` or here; each test asserts the one value the
specification gives. The picture tests read the native layer directly, so they do not depend on a model.
"""

import re
import time
from xml.parsers import expat

import pytest
import sheet_fixtures as fixtures
from host_vocabulary import load
from sheet_support import cells_by_sheet, convert, failure, unescape

from memory_os.converters import csv_table, xlsx, xlsx_package, xlsx_values
from memory_os.model_roles import ModelRoles


def shown(result, sheet=1):
    return {address: unescape(text) for address, text in cells_by_sheet(result.markdown)[sheet].items()}


def sheet_book(rows, *, before="", after="", styles=None, strings=None):
    book = fixtures.Book()
    if styles:
        book.styles(styles)
    if strings is not None:
        book.strings(strings)
    book.sheet("Sheet1", fixtures.sheet_xml(rows, before=before, after=after))
    return book.build()


def run(tmp_path, data, kind="xlsx", **options):
    result, events, _ = convert(tmp_path, data, kind, roles=ModelRoles(), **options) if kind == "xlsx" \
        else convert(tmp_path, data, kind, **options)
    return result, events


# -- AC-14 ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def review(tmp_path_factory):
    return run(tmp_path_factory.mktemp("review"), fixtures.review_workbook())


def test_whole_numbers_keep_all_their_digits_and_the_others_keep_the_general_rules(review):
    result, _ = review
    assert result.outcome == "done" and result.reason is None
    cells = shown(result)
    for index, (_, expected) in enumerate(fixtures.GENERAL_WHOLE, 1):
        assert cells[f"A{index}"] == expected, (index, fixtures.GENERAL_WHOLE[index - 1][0])
    # the same values under `[Blue]General` and under a code past the caps
    assert (cells["B1"], cells["C1"], cells["B2"], cells["C2"]) == (
        "-123456789012", "-123456789012", "123456789012346", "123456789012346")


def test_a_cell_with_an_empty_v_is_empty_and_an_empty_text_takes_no_text_section(review):
    result, _ = review
    cells = shown(result)
    for address in fixtures.REVIEW_EXPECTED["empty_cells"]:
        assert address not in cells, address
    letters = re.search(r"^\| # \| (.+) \|$", result.markdown, re.M).group(1).split(" | ")
    assert "G" not in letters and "H" in letters  # the column with no other value is absent
    assert "Code:" not in result.markdown
    assert cells["H17"] == "kept"


def test_a_date_only_format_rounds_no_time_and_a_date_time_rounds_to_the_second(review):
    cells = shown(review[0])
    assert (cells["A18"], cells["B18"], cells["C18"]) == ("2025-01-01", "2025-01-02 00:00", "2025-01-02")


def test_values_shown_as_written_are_cleaned_like_strings(review):
    result, _ = review
    cells = shown(result)
    assert cells["D19"] == "#N/Ax" and cells["E19"] == "2025-01-02" and cells["F19"] == "1_0"
    assert "\u0085" not in result.markdown and "\u0001" not in result.markdown
    assert result.summary["controls_removed"] == 3 and result.summary["values_invalid"] == 1


def test_a_numfmt_inside_dxfs_never_replaces_a_cells_code(review):
    assert shown(review[0])["B21"] == "0.5"


def test_a_merged_range_shows_its_top_left_and_a_covered_cell_touches_one_counter_at_most(review):
    result, _ = review
    cells = shown(result)
    assert cells["A20"] == "7" and "B20" not in cells and "C20" not in cells and "D20" not in cells
    counts = result.summary
    expected = fixtures.REVIEW_EXPECTED["counts"]
    for key, value in expected.items():
        assert counts[key] == value, key
    assert counts["merged_hidden_values"] == 2  # D20 holds no value


def test_the_sheet_state_is_one_of_four_values_and_never_the_raw_attribute(review):
    result, events = review
    reads = [e for e in events if e.block == "XLSX_SHEET_READ"]
    assert [e.facts["state"] for e in reads] == fixtures.REVIEW_EXPECTED["states"]
    _, forms = load()
    assert all(forms["sheet_state"].fullmatch(e.facts["state"]) for e in reads)
    assert not any("y=1" in e.text for e in events)
    assert set(reads[1].facts) == {"operation_id", "sha256", "reader", "sheet", "type", "state", "form", "cells", "rows",
                                   "columns", "formulas", "charts", "text_boxes", "pictures", "long_cells",
                                   "eligible_bytes", "kept_candidates"}
    headings = re.findall(r"^## Sheet (\d) ?(\([^)]*\))?", result.markdown, re.M)
    assert headings == [("1", ""), ("2", ""), ("3", ""), ("4", "(hidden)"), ("5", "(very hidden)")]
    assert result.summary["hidden_sheets"] == 1 and result.summary["very_hidden_sheets"] == 1


@pytest.mark.parametrize("name", ["named_row", "unnumbered_row"])
def test_a_cell_must_name_its_own_row(tmp_path, name):
    result, events = run(tmp_path, fixtures.review_order_workbooks()[name])
    assert result.reason == "xlsx_malformed" and result.markdown is None
    failed = failure(events)
    assert failed.facts["check"] == "order" and failed.facts["stage"] == "read"


def test_a_cell_naming_its_own_row_is_read(tmp_path):
    data = sheet_book([fixtures.row(2, fixtures.c("A2", 1)), fixtures.row(None, fixtures.c("B3", 2))])
    assert shown(run(tmp_path, data)[0]) == {"A2": "1", "B3": "2"}


def test_empty_values_of_every_type_are_empty_cells(tmp_path):
    cells = [fixtures.c(f"{col}1", v, t) for col, v, t in
             (("A", None, "s"), ("B", "", "n"), ("C", " ", "str"), ("D", "\n", "e"), ("E", "", "d"), ("F", None, "b"))]
    data = sheet_book([fixtures.row(1, *cells, fixtures.c("G1", 5))], strings=["x"])
    result, _ = run(tmp_path, data)
    assert shown(result) == {"G1": "5"} and result.summary["values_invalid"] == 0


def test_a_shared_string_index_that_names_nothing_is_still_refused(tmp_path):
    data = sheet_book([fixtures.row(1, fixtures.c("A1", 9, "s"))], strings=["x"])
    result, events = run(tmp_path, data)
    assert result.reason == "xlsx_malformed" and failure(events).facts["check"] == "shared_string"
    assert run(tmp_path, sheet_book([fixtures.row(1, fixtures.c("A1", "1_0", "s"))], strings=["x"]))[0].reason \
        == "xlsx_malformed"


def test_a_text_section_applies_to_text_that_shows_but_never_to_an_empty_one(tmp_path):
    styles = fixtures.REVIEW_STYLES
    data = sheet_book([fixtures.row(1, fixtures.c("A1", 0, "s", s=3), fixtures.c("B1", 1, "s", s=3),
                                    fixtures.c("C1", 2, "s", s=3))], styles=styles, strings=["", " \t", "word"])
    assert shown(run(tmp_path, data)[0]) == {"C1": "Code: word"}


def test_general_through_the_converter_covers_the_keyword_the_no_format_case_and_the_fallbacks(tmp_path):
    codes = ["[Blue]General", 'General" kg"', "[>100]0;0", "# ?/?"]
    styles = (f'{fixtures.XML_HEAD}<styleSheet xmlns="{fixtures.NS_M}"><numFmts count="{len(codes)}">'
              + "".join(f'<numFmt numFmtId="{165 + i}" formatCode="{fixtures._numfmt(code)}"/>'
                        for i, code in enumerate(codes))
              + '</numFmts><cellXfs count="6"><xf numFmtId="0"/>'
              + "".join(f'<xf numFmtId="{165 + i}"/>' for i in range(len(codes))) + '<xf numFmtId="52"/></cellXfs>'
              "</styleSheet>")
    row = [fixtures.c(f"{chr(65 + i)}1", "-123456789012", s=i) for i in range(6)]
    result, _ = run(tmp_path, sheet_book([fixtures.row(1, *row)], styles=styles))
    assert shown(result) == {"A1": "-123456789012", "B1": "-123456789012", "C1": "-123456789012 kg",
                             "D1": "-123456789012", "E1": "-123456789012", "F1": "-123456789012"}
    assert result.summary["formats_unsupported"] == 2 and result.summary["formats_ambiguous"] == 1


def test_a_whole_number_is_the_same_by_both_routes_for_every_length(tmp_path):
    for digits in range(1, 16):
        text = "7" * digits
        assert xlsx_values.format_value(xlsx_values.parse_number(text), xlsx_values.GENERAL, 1900)[0] == text
    for text in ("007", "0.5", "1e3", "100.0", "-0"):
        expected = {"007": "7", "0.5": "0.5", "1e3": "1000", "100.0": "100", "-0": "0"}[text]
        assert xlsx_values.format_value(xlsx_values.parse_number(text), xlsx_values.GENERAL, 1900)[0] == expected


# -- AC-15 ---------------------------------------------------------------------------------


def test_codes_stay_within_their_caps_and_a_display_never_fails_the_conversion(tmp_path):
    result, events = run(tmp_path, fixtures.formats_workbook())
    assert result.outcome == "done" and events[-1].facts["outcome"] == "success"
    assert not any(e.block == "FAILED" for e in events)
    cells = shown(result, 1)
    expected = fixtures.formats_expected()
    paragraphs = {a: unescape(t) for a, t in re.findall(r"^\*\*([A-Z]+\d+)\*\* · (.*)$", result.markdown, re.M)}
    for address, text in expected.items():
        # a display of over 300 characters is a long cell: its whole text follows the row block ("Long cells")
        assert (cells[address] if address in cells and address not in paragraphs else paragraphs[address]) == text, address
    assert result.summary["formats_unsupported"] == 4
    assert cells["A6"].startswith("y" * 100 + " … (A6)") and cells["B2"].endswith(" … (B2)")
    assert paragraphs["A6"].startswith("y" * 1900) and paragraphs["A6"].endswith(" …")
    assert result.summary["texts_cut"] == 1 and result.summary["long_cells"] == 2
    assert len(result.markdown.encode()) < 100_000


def test_code_one_past_each_cap_is_shown_by_general_and_code_at_each_cap_is_applied():
    parse = xlsx_values.parse_format
    value = xlsx_values.parse_number("1.5")
    assert parse('0"' + "x" * 253 + '"').unsupported and not parse('0"' + "x" * 252 + '"').unsupported
    assert not parse("0." + "0" * 31).unsupported and parse("0." + "0" * 32).unsupported  # 32 and 33 placeholders
    assert not parse("0%%%%").unsupported and parse("0%%%%%").unsupported
    assert not parse("0.00E+" + "0" * 29).unsupported and parse("0.00E+" + "0" * 30).unsupported  # exponent zeros count
    assert not parse("0;0;0;0").unsupported and not parse("0;0;0;0;0.00000000000000000000000000000000000").unsupported
    assert xlsx_values.format_value(value, parse("0." + "0" * 40), 1900)[0] == "1.5"
    assert xlsx_values.format_value(value, parse("ss." + "0" * 33), 1900)[6] is True  # a date code too


def test_an_arithmetic_error_in_a_display_shows_the_general_rule_and_counts(monkeypatch):
    def boom(*_):
        raise xlsx_values.InvalidOperation()

    monkeypatch.setattr(xlsx_values, "number_display", boom)
    value = xlsx_values.parse_number("1E300")
    out = xlsx_values.format_value(value, xlsx_values.parse_format("0.00"), 1900)
    assert out[0] == "1E+300" and out[6] is True


def test_parsed_codes_are_kept_per_conversion_and_not_between_conversions(tmp_path):
    assert not hasattr(xlsx_values, "_CACHE")
    assert xlsx_values.parse_format("0.00") is not xlsx_values.parse_format("0.00")
    cache = {}
    assert xlsx_values.parse_format("0.00", cache) is xlsx_values.parse_format("0.00", cache) and len(cache) == 1
    assert run(tmp_path, fixtures.formats_workbook())[0].outcome == "done"
    assert xlsx_values.parse_format("0.00") is not xlsx_values.parse_format("0.00")


def test_a_display_is_clamped_and_a_text_section_is_built_only_up_to_the_limit():
    fmt = xlsx_values.parse_format("@" * 255)
    text, cut = xlsx_values.text_display(fmt, "y" * 32_767)
    assert cut and len(text) == 32_767
    short, cut = xlsx_values.text_display(fmt, "yy", 1000)
    assert not cut and len(short) == 510


# -- AC-16 (scaled; the full sizes run in `scenarios/check_sheet_limits.py`) -----------------


def merged(refs):
    return "<mergeCells>" + "".join(f'<mergeCell ref="{ref}"/>' for ref in refs) + "</mergeCells>"


def test_overlapping_merged_ranges_are_refused_before_any_sheet_is_read(tmp_path):
    ranges = ["A1:B2"] * 3000
    data = sheet_book([fixtures.row(1, fixtures.c("A1", 1))], after=merged(ranges))
    started = time.monotonic()
    result, events = run(tmp_path, data)
    assert result.reason == "xlsx_malformed" and failure(events).facts["check"] == "merge"
    assert time.monotonic() - started < 5
    assert not any(e.block == "XLSX_SHEET_READ" for e in events)


@pytest.mark.parametrize("pair", [("A1:C3", "C3:D4"), ("B2:B9", "A5:C5"), ("A1:A1", "A1:A1"), ("A1:D4", "B2:C3"),
                                  ("C1:D2", "A1:C1")])
def test_two_ranges_sharing_a_cell_are_refused(tmp_path, pair):
    data = sheet_book([fixtures.row(1, fixtures.c("A1", 1))], after=merged(pair))
    assert run(tmp_path, data)[0].reason == "xlsx_malformed"


@pytest.mark.parametrize("pair", [("A1:B1", "A2:B2"), ("A1:A3", "B1:B3"), ("A1:C1", "D1:E1"), ("B2:C3", "D4:E5")])
def test_ranges_that_share_no_cell_are_read(tmp_path, pair):
    data = sheet_book([fixtures.row(1, fixtures.c("A1", 1))], after=merged(pair))
    assert run(tmp_path, data)[0].outcome == "done"


def test_disjoint_ranges_over_many_rows_are_covered_in_logarithmic_time(tmp_path):
    columns, rows = 400, 30
    refs = [f"{fixtures_letters(col)}1:{fixtures_letters(col)}1000000" for col in range(1, columns + 1)]
    body = [fixtures.row(r, *[fixtures.c(f"{fixtures_letters(col)}{r}", r) for col in range(1, columns + 1)])
            for r in range(1, rows + 1)]
    body += [fixtures.row(r) for r in range(rows + 1, 20_000)]
    started = time.monotonic()
    result, _ = run(tmp_path, sheet_book(body, after=merged(refs)))
    assert result.outcome == "done" and time.monotonic() - started < 20
    counts = result.summary
    assert counts["merged_ranges"] == columns and counts["merged_hidden_values"] == columns * (rows - 1)
    assert len(shown(result)) == columns  # row 1 only: the top-left cells


def fixtures_letters(number):
    from memory_os.converters.sheet_render import letters
    return letters(number)


def test_a_range_enters_at_the_first_row_read_at_or_after_its_first_row(tmp_path):
    # the range B2:B4 has no row element for row 2 and 3: it still covers row 4's cell
    data = sheet_book([fixtures.row(1, fixtures.c("A1", 1)), fixtures.row(4, fixtures.c("B4", "covered"),
                                                                           fixtures.c("C4", "free"))],
                      after=merged(["B2:B4"]))
    result, _ = run(tmp_path, data)
    assert shown(result) == {"A1": "1", "C4": "free"} and result.summary["merged_hidden_values"] == 1


def test_a_range_that_ended_before_the_next_row_covers_nothing_and_a_top_left_is_shown(tmp_path):
    data = sheet_book([fixtures.row(1, fixtures.c("A1", "top"), fixtures.c("B1", "cov")),
                       fixtures.row(5, fixtures.c("A5", "later"), fixtures.c("B5", "later2"))], after=merged(["A1:B2"]))
    result, _ = run(tmp_path, data)
    assert shown(result) == {"A1": "top", "A5": "later", "B5": "later2"}
    assert result.summary["merged_hidden_values"] == 1


def test_a_covered_cell_builds_nothing_and_touches_only_its_own_counter(tmp_path):
    cells = [fixtures.c("A1", 1),
             fixtures.c("B1", "1_0", f="1"),                       # a covered formula with an invalid value
             fixtures.c("C1", inline="a_x0001_b" + "\x85"),       # controls
             fixtures.c("D1", f="2"),                              # no cached value
             fixtures.c("E1", "5e999"),                            # out of the double range
             fixtures.c("F1", None, "s", s=0)]                     # an empty shared string
    data = sheet_book([fixtures.row(1, *cells)], after=merged(["A1:F1"]), strings=[""])
    result, _ = run(tmp_path, data)
    counts = result.summary
    assert counts["merged_hidden_values"] == 3  # B1, C1, E1 hold a value (D1 and F1 do not)
    for key in ("formulas", "formulas_without_value", "values_invalid", "controls_removed", "texts_cut",
                "dates_out_of_range", "formats_ambiguous", "formats_unsupported", "values_hidden", "rich_values"):
        assert counts[key] == 0, key
    assert counts["cells"] == 1


def hidden_cols(entries, values):
    cols = "<cols>" + "".join(f'<col min="{lo}" max="{hi}" width="{9 + index % 7}" hidden="{flag}"/>'
                              for index, (lo, hi, flag) in enumerate(entries)) + "</cols>"
    return sheet_book([fixtures.row(1, *[fixtures.c(f"{fixtures_letters(col)}1", col) for col in values])], before=cols)


def test_hidden_columns_are_one_map_of_flags(tmp_path):
    entries = [(5, 5, "1"), (2, 3, "true"), (9, 9, "0"), (12, 40, "1"), (7, 7, "false"), (0, 3, "1"), (20000, 20001, "1")]
    result, _ = run(tmp_path, hidden_cols(entries, [1, 2, 3, 4, 5, 7, 9, 12, 16384]))
    assert result.summary["hidden_columns"] == 4  # columns 2, 3, 5 and 12 hold values; 16384 is not covered
    many = [(16384, 16384, "1")] * 20_000
    started = time.monotonic()
    result, _ = run(tmp_path, hidden_cols(many, [1, 16384]))
    assert result.summary["hidden_columns"] == 1 and time.monotonic() - started < 10
    spans = [(1, 16384, "1")] * 300
    assert run(tmp_path, hidden_cols(spans, range(1, 400)))[0].summary["hidden_columns"] == 399


def count_elements(*parts):
    total = 0

    def start(*_):
        nonlocal total
        total += 1

    for xml in parts:
        parser = expat.ParserCreate()
        parser.StartElementHandler = start
        parser.Parse(xml.encode() if isinstance(xml, str) else xml, True)
    return total


def test_the_elements_of_the_streamed_parts_are_budgeted_at_their_start_tags(tmp_path, monkeypatch):
    sheet = fixtures.sheet_xml([fixtures.row(r, fixtures.c(f"A{r}", r)) for r in range(1, 51)],
                               after="<extra>" + "<e/>" * 200 + "</extra>")
    sst = fixtures.XML_HEAD + f'<sst xmlns="{fixtures.NS_M}"><si><t>x</t></si></sst>'
    total = count_elements(sheet, sst)
    book = fixtures.Book()
    book.strings(["x"])
    book.sheet("S", sheet)
    data = book.build()
    monkeypatch.setattr(xlsx_package, "MAX_ELEMENTS", total)
    assert run(tmp_path, data)[0].outcome == "done"
    monkeypatch.setattr(xlsx_package, "MAX_ELEMENTS", total - 1)
    result, events = run(tmp_path, data)
    assert result.reason == "xlsx_limit" and failure(events).facts["limit_kind"] == "elements"
    assert not any(e.block == "XLSX_SHEET_READ" for e in events)


def test_elements_outside_sheetdata_count_and_the_second_pass_is_not_charged(tmp_path, monkeypatch):
    sheet = fixtures.sheet_xml([fixtures.row(1, fixtures.c("A1", 1))], before="<cols>" + '<col min="1" max="1"/>' * 50
                               + "</cols>", after="<z>" + "<y/>" * 100 + "</z>")
    total = count_elements(sheet)
    monkeypatch.setattr(xlsx_package, "MAX_ELEMENTS", total)
    book = fixtures.Book()
    book.sheet("S", sheet)
    assert run(tmp_path, book.build())[0].outcome == "done"


def styles_xml(numfmts, xfs, codes=None, extra=""):
    codes = codes or ["0.00"] * numfmts
    return (f'{fixtures.XML_HEAD}<styleSheet xmlns="{fixtures.NS_M}"><numFmts count="{numfmts}">'
            + "".join(f'<numFmt numFmtId="{165 + i}" formatCode="{fixtures._numfmt(code)}"/>'
                      for i, code in enumerate(codes[:numfmts]))
            + f'</numFmts><cellXfs count="{xfs}">' + "".join(f'<xf numFmtId="{165 + i % max(numfmts, 1)}"/>'
                                                              for i in range(xfs)) + f"</cellXfs>{extra}</styleSheet>")


def test_styles_are_capped_and_each_cell_is_shown_by_its_own_code(tmp_path, monkeypatch):
    monkeypatch.setattr(xlsx, "MAX_NUMFMTS", 5)
    monkeypatch.setattr(xlsx, "MAX_XFS", 8)
    codes = ["0", "0.0", "0.00", "0.000", "0.0000"]
    cells = [fixtures.c(f"{fixtures_letters(i + 1)}1", "1.5", s=i) for i in range(8)]
    result, _ = run(tmp_path, sheet_book([fixtures.row(1, *cells)], styles=styles_xml(5, 8, codes)))
    assert result.outcome == "done"
    assert [shown(result)[f"{fixtures_letters(i + 1)}1"] for i in range(8)] == [
        "2", "1.5", "1.50", "1.500", "1.5000", "2", "1.5", "1.50"]
    over_formats, events = run(tmp_path, sheet_book([fixtures.row(1, fixtures.c("A1", 1))], styles=styles_xml(6, 3)))
    assert over_formats.reason == "xlsx_limit" and failure(events).facts["limit_kind"] == "styles"
    over_xfs, events = run(tmp_path, sheet_book([fixtures.row(1, fixtures.c("A1", 1))], styles=styles_xml(2, 9)))
    assert over_xfs.reason == "xlsx_limit" and failure(events).facts["limit_kind"] == "styles"


def test_only_the_numfmts_of_stylesheet_numfmts_and_the_xfs_of_cellxfs_are_read(tmp_path):
    extra = ('<cellStyleXfs count="1"><xf numFmtId="9"/></cellStyleXfs>'
             '<dxfs count="1"><dxf><numFmt numFmtId="165" formatCode="0.00%"/></dxf></dxfs>')
    data = sheet_book([fixtures.row(1, fixtures.c("A1", "0.5", s=0), fixtures.c("B1", "0.5", s=1))],
                      styles=styles_xml(1, 1, ["0.0"], extra=extra))
    assert shown(run(tmp_path, data)[0]) == {"A1": "0.5", "B1": "0.5"}  # style 1 does not exist: General


def test_a_numfmt_past_the_length_cap_is_not_kept_and_shows_general(tmp_path):
    code = "0" + '"' + "x" * 260 + '"'
    shared = f'{fixtures.XML_HEAD}<styleSheet xmlns="{fixtures.NS_M}"><numFmts count="1"><numFmt numFmtId="165" formatCode="{fixtures._numfmt(code)}"/></numFmts><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="165"/></cellXfs></styleSheet>'
    result, _ = run(tmp_path, sheet_book([fixtures.row(1, fixtures.c("A1", "5", s=1), fixtures.c("B1", inline="t", s=1))],
                                         styles=shared))
    assert shown(result) == {"A1": "5", "B1": "t"} and result.summary["formats_unsupported"] == 1


def native_of(data):
    events = []
    book = xlsx.open_book(data, lambda *a, **k: events.append((a, k)))
    return xlsx.read_native(book, len(data), lambda *a, **k: events.append((a, k)))


def test_a_pictures_native_text_comes_from_at_most_64_rows_and_2000_characters():
    native = native_of(fixtures.whole_sheet_pictures_workbook(pictures=40, rows=500))
    expected = fixtures.picture_text_expected()
    assert len(native.pictures) == 40
    assert all(p.native_text == expected for p in native.pictures) and len(expected) == 2000


def test_native_text_cells_are_joined_row_by_row_under_the_anchor_columns(tmp_path):
    book = fixtures.Book()
    book.defaults["png"] = "image/png"
    book.part("xl/media/image1.png", fixtures.digits_png("4821"))
    anchors = [fixtures.anchor(fixtures.pic(2, "rId1"), (1, 1), (2, 3)),           # B2:C4
               fixtures.anchor(fixtures.pic(3, "rId1"), (0, 0), (0, 70)),          # A1:A71, 64 rows
               fixtures.anchor(fixtures.pic(4, "rId1"), (3, 5), (4, 6))]           # D6:E7: no cell there
    book.part("xl/drawings/drawing1.xml", fixtures.drawing_xml(anchors), fixtures.DRAWING_CT)
    book.part("xl/drawings/_rels/drawing1.xml.rels", fixtures.rels_xml(
        [("rId1", f"{fixtures.REL}/image", "../media/image1.png", False)]))
    rows = [fixtures.row(r, fixtures.c(f"A{r}", f"a{r}"), fixtures.c(f"B{r}", f"b{r}"), fixtures.c(f"C{r}", f"c{r}"),
                         fixtures.c(f"D{r}", f"d{r}") if r < 6 else "") for r in range(1, 81)]
    book.sheet("S", fixtures.sheet_xml(rows, after='<drawing r:id="rIdD"/>'),
               rels=[("rIdD", f"{fixtures.REL}/drawing", "../drawings/drawing1.xml", False)])
    native = native_of(book.build())
    first, second, third = (p.native_text for p in native.pictures)
    assert first == "b2 | c2\nb3 | c3\nb4 | c4"
    assert second.split("\n")[0] == "a1" and len(second.split("\n")) == 64 and second.split("\n")[-1] == "a64"
    assert third == ""  # column D holds a value only above row 6 and column E none: nothing under the anchor


def test_the_picture_text_collector_visits_each_picture_at_most_64_times(monkeypatch):
    calls = []
    original = xlsx._PictureText.visit

    def counting(self, row, cells):
        calls.append(len(self.active))
        return original(self, row, cells)

    monkeypatch.setattr(xlsx._PictureText, "visit", counting)
    native_of(fixtures.whole_sheet_pictures_workbook(pictures=30, rows=400))
    assert sum(calls) <= 30 * 64 + 400


# -- AC-17 ---------------------------------------------------------------------------------

FILES = fixtures.csv_decimal_files()


def head_of(result):
    return result.markdown.split("\n---\n\n", 1)[0]


def columns_of(result):
    return len(re.search(r"^\| # \| (.+) \|$", result.markdown, re.M).group(1).split(" | "))


def test_the_owners_semicolon_file_with_decimal_commas_is_split_by_semicolons(tmp_path):
    result, events = run(tmp_path, FILES["owner1"], "csv")
    assert "delimiter: semicolon" in head_of(result) and "source_encoding: utf-8" in head_of(result)
    assert columns_of(result) == 3
    cells = shown(result)
    assert cells["B1"] == "1000,50" and cells["C10"] == "19,30" and cells["A1"] == "01.02.2025"
    assert next(e for e in events if e.block == "CSV_DIALECT_CHOSEN").facts["delimiter"] == "semicolon"


def test_the_same_with_a_fourth_text_field_in_windows_1251(tmp_path):
    result, _ = run(tmp_path, FILES["owner2"], "csv")
    assert "delimiter: semicolon" in head_of(result) and "source_encoding: windows-1251" in head_of(result)
    assert columns_of(result) == 4 and shown(result)["D1"] == "Оплата, аванс"


def test_amounts_of_decimal_commas_only_and_the_comma_file_of_numbers_keep_their_delimiters(tmp_path):
    result, _ = run(tmp_path, FILES["owner3"], "csv")
    assert "delimiter: semicolon" in head_of(result) and columns_of(result) == 3
    result, _ = run(tmp_path, FILES["numbers"], "csv")
    assert "delimiter: comma" in head_of(result) and columns_of(result) == 3


def test_text_with_commas_is_not_split_by_the_comma(tmp_path):
    result, _ = run(tmp_path, FILES["names1251"], "csv")
    assert "delimiter: semicolon" in head_of(result) and "source_encoding: windows-1251" in head_of(result)
    assert columns_of(result) == 3
    cells = shown(result)
    assert cells["A1"] == "Иванов, И." and cells["B1"] == "Оплата, аванс"


@pytest.mark.parametrize("name,tail", [("comma_semicolon_text", "ok; checked"), ("comma_pipe_text", "a|b")])
def test_a_comma_file_with_a_semicolon_or_a_pipe_in_its_text_stays_a_comma_file(tmp_path, name, tail):
    result, _ = run(tmp_path, FILES[name], "csv")
    assert "delimiter: comma" in head_of(result) and columns_of(result) == 4
    assert shown(result)["D1"] == tail


def test_groups_of_digits_in_decimal_commas_count(tmp_path):
    spaced = "".join(f"01.02.2025;-1 {i:03d},50;x\n" for i in range(30)).encode()
    nobreak = "".join(f"01.02.2025;1 {i:03d},50;x\n" for i in range(30)).encode()
    narrow = "".join(f"01.02.2025;1 {i:03d},50;x\n" for i in range(30)).encode()
    for data in (spaced, nobreak, narrow):
        assert "delimiter: semicolon" in head_of(run(tmp_path, data, "csv")[0])
    assert not csv_table._decimal_comma("1,234.50") and not csv_table._decimal_comma(",5")
    assert not csv_table._decimal_comma("1,") and not csv_table._decimal_comma("Оплата, аванс")
    assert csv_table._decimal_comma(" 12,30\t") and csv_table._decimal_comma("1 000,5")
    assert not csv_table._decimal_comma("1 000,5")  # a thin space is not a group separator


def test_a_full_tie_goes_to_the_semicolon(tmp_path):
    result, _ = run(tmp_path, b"a;b,c\nd;e,f\n", "csv")
    assert "delimiter: semicolon" in head_of(result)
    result, _ = run(tmp_path, b"a,b\nc,d\n", "csv")
    assert "delimiter: comma" in head_of(result)


def test_the_trace_counts_records_with_empty_lines(tmp_path):
    result, events = run(tmp_path, FILES["gaps"], "csv")
    parsed = next(e for e in events if e.block == "CSV_PARSED").facts
    assert parsed["records"] == "4" and parsed["rows"] == "2"
    assert sorted(shown(result)) == ["A1", "A4", "B1", "B4"]


@pytest.mark.parametrize("name", ["utf32le", "utf32be"])
def test_a_utf32_byte_order_mark_is_refused(tmp_path, name):
    result, events = run(tmp_path, FILES[name], "csv")
    assert result.reason == "csv_encoding_unsupported" and result.markdown is None and result.outcome == "unsupported"
    assert failure(events).facts["reason"] == "csv_encoding_unsupported"


def test_utf16_files_are_still_read_and_the_encoding_value_matches_its_form(tmp_path):
    _, forms = load()
    seen = set()
    for data in (b"\xff\xfe" + "a;b\n".encode("utf-16-le"), b"\xfe\xff" + "a;b\n".encode("utf-16-be"),
                 b"\xef\xbb\xbfa;b\n", b"a;b\n", "а;б\n".encode("cp1251") + b"\x98"[:0]):
        result, events = run(tmp_path, data, "csv")
        assert result.outcome == "done", result.reason
        value = next(e for e in events if e.block == "CSV_DECODED").facts["encoding"]
        assert forms["text_encoding"].fullmatch(value)
        seen.add(value)
    assert seen == {"utf-16-le", "utf-16-be", "utf-8-bom", "utf-8", "windows-1251"}
