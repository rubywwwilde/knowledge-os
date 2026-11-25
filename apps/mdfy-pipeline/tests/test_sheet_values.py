"""Cell values: canonical numbers, number formats, dates, string clean-up and escaping of cell text."""

import pytest

from memory_os.converters import xlsx
from memory_os.converters.sheet_render import cut_escaped, letters, split_long, table_text
from memory_os.converters.xlsx_values import (canonical, clean_string, parse_format, parse_number)

CANONICAL = [("0.1", "0.1"), ("123456789012345678", "1.23456789012346E+17"), ("1E-12", "1E-12"),
             ("999999999999999.9", "1E+15"), ("-0", "0"), ("0", "0"), ("1.50", "1.5"), ("100", "100"),
             ("0.000000001", "0.000000001"), ("0.0000000005", "5E-10"), ("123456789012345", "123456789012345"),
             ("1234567890123456", "1.23456789012346E+15"), ("-2.5", "-2.5"), ("2.5E3", "2500"),
             ("0.15084917392450198", "0.150849173924502"), ("1.7976931348623157E308", "1.79769313486232E+308"),
             ("0.1234567890123455", "0.123456789012346"), (".5", "0.5"), ("+3", "3"), ("1.", "1")]


@pytest.mark.parametrize("text,expected", CANONICAL)
def test_canonical_numbers(text, expected):
    assert canonical(parse_number(text)) == expected


@pytest.mark.parametrize("text", ["1_000", "1 000", "INF", "NaN", "１２", "1e999", "", "1,5", "--1", "0x10", "1e", " 5"])
def test_values_that_do_not_fit_a_number(text):
    assert parse_number(text) is None


KINDS = [
    ("General", "number"), ("@", "number"), ("0.0%", "number"), ('0.00" %"', "number"), ("dd.mm.yyyy hh:mm", "date"),
    ("h:mm", "date"), ("mm:ss", "date"), ("ss.000", "date"), ("[$-F400]h:mm:ss AM/PM", "date"),
    ("mmm yyyy", "date"), ("[h]:mm:ss", "elapsed"), ("[mm]:ss", "elapsed"), ("yyyy-mm-dd", "date"),
    ("m/d/yy", "date"), ('"Date: "yyyy', "date"), ("[Red]0.00", "number"), ('"yyyy"0', "number"),
    ("0.00E+00", "number"), ("h:mm;@", "date"), ("hh:mm AM/PM", "date"), ("mm", "date"), ("\\d0", "number"),
]


@pytest.mark.parametrize("code,expected", KINDS)
def test_format_kinds(code, expected):
    assert parse_format(code).kind == expected


def show(code, value, system=1900):
    from memory_os.converters.xlsx_values import format_value
    return format_value(parse_number(value), parse_format(code), system)[0].replace("\u202f", "_")


DISPLAY = [
    # General: 11 characters, scientific when plain does not fit
    ("General", "0.1", "0.1"), ("General", "123456789012345678", "1.23457E+17"), ("General", "1E-12", "1E-12"),
    ("General", "0.00001234", "1.234E-05"), ("General", "-12345678901", "-12345678901"),
    ("General", "99999999999.5", "1E+11"), ("General", "12345.6789012345", "12345.6789"),
    ("General", "123456789.123", "123456789.1"), ("General", "0", "0"), ("General", "-0.5", "-0.5"),
    ("General", "100000000000", "100000000000"), ("General", "99999999999", "99999999999"),
    ("General", "0.00012345678901", "0.000123457"), ("General", "1E-4", "0.0001"),
    # decimals, rounding on the decimal value, the sign judged before rounding
    ("0.00", "2.675", "2.68"), ("0.00", "-0.001", "-0.00"), ("0", "-0.4", "-0"), ("0.0", "0.05", "0.1"),
    ("0", "0.5", "1"), ("0", "-0.5", "-1"), ("0.00", "1234.5", "1234.50"),
    # placeholders
    ("#.##", "5", "5."), ("#.##", "0.5", ".5"), ("#.##", "0", "."), ("0.0??", "1.5", "1.5"), ("0.0##", "1.2", "1.2"),
    ("0.0##", "1.234", "1.234"), ("?0", "5", "5"), ("000-0000", "5551234", "555-1234"), ("00", "123", "123"),
    ("0.0?? \"kg\"", "1.5", "1.5   kg"), ("#,##0", "1234567.5", "1_234_568"), ("0,000", "5", "0_005"),
    # sections
    ('0;(0)', "-5", "(5)"), ('0;(0)', "5", "5"), ('0;(0);"zero"', "0", "zero"), ('0;-0;"–"', "0", "–"),
    ("\"$\"#,##0.00", "-1234.5", "-$1_234.50"), (";;;", "5", ""), ("0;;", "-5", ""), ('"Yes";"Yes";"No"', "3", "Yes"),
    ('"Yes";"Yes";"No"', "0", "No"), ("0.00;[Red]-0.00", "-1.5", "-1.50"),
    # scaling and percent
    ("#,##0,", "1234567", "1_235"), ('0.0,,"M"', "1234567", "1.2M"), ('#,##0.0,," M"', "1234567", "1.2 M"),
    ("#,##0,.00", "1234567", "1_234.57"), ("0,.0", "12345", "12.3"), ("0%", "0.5", "50%"), ("0.0%", "0.125", "12.5%"),
    ("0.0%", "0.688188223748111", "68.8%"), ("0.00%", "-0.0125", "-1.25%"),
    # scientific
    ("0.00E+00", "12345", "1.23E+04"), ("0.00E+00", "9.999", "1.00E+01"), ("##0.0E+0", "999999", "1.0E+6"),
    ("##0.0E+0", "12345", "12.3E+3"), ("0.0E-0", "0.00012", "1.2E-4"), ("0.0E-0", "12000", "1.2E4"),
    ("0.00E+00", "0", "0.00E+00"), ("0.00E+00", "-12345", "-1.23E+04"),
    # General inside sections and literals
    ("[Blue]General", "5", "5"), ('General" kg"', "5", "5 kg"), ("General;-General", "-5", "-5"),
    ("General;(General)", "-5", "(5)"), ("@", "5", "5"), ("[$€-407] #,##0.00", "1234.5", "€ 1_234.50"),
    ('#,##0.00 "₸"', "1234.5", "1_234.50 ₸"), ("0 \\k\\g", "5", "5 kg"), ("0_)", "5", "5"), ("0 ABC", "5", "5 ABC"),
    # conditions and fractions fall back to General
    ("# ?/?", "1.5", "1.5"), ("[>100]0;0", "150", "150"), ("0/8", "0.5", "0.5"),
    # built-in ids are tested below
]


@pytest.mark.parametrize("code,value,shown", DISPLAY)
def test_numbers_are_shown_as_their_format_displays_them(code, value, shown):
    assert show(code, value) == shown


def test_values_hidden_and_unsupported_flags():
    from memory_os.converters.xlsx_values import format_value
    flags = lambda code, value: format_value(parse_number(value), parse_format(code), 1900)[5:]  # noqa: E731
    assert flags(";;;", "5") == (True, False) and flags(";;;", "0") == (False, False)
    assert flags('"Yes";"Yes";"No"', "3") == (True, False) and flags('"Yes";"Yes";"No"', "0") == (False, False)
    assert flags('0;(0);"zero"', "0") == (False, False) and flags("0.00", "5") == (False, False)
    assert flags("[>100]0;0", "5") == (False, True) and flags("# ?/?", "5") == (False, True)


def test_text_cells_use_the_text_section():
    from memory_os.converters.xlsx_values import text_display
    assert text_display(parse_format('"Code: "@'), "x") == ("Code: x", False)
    assert text_display(parse_format("0;0;0;[Red]@\" !\""), "x") == ("x !", False)
    assert text_display(parse_format("0.00"), "x") == ("x", False) and text_display(parse_format("0;0"), "x") == ("x", False)
    assert text_display(parse_format("@@@"), "abc", 7) == ("abcabca", True)


BUILT_IN = {
    1: ("1235", "-1235", "0"), 2: ("1234.57", "-1234.57", "0.00"), 3: ("1_235", "-1_235", "0"),
    4: ("1_234.57", "-1_234.57", "0.00"), 5: ("1_235", "(1_235)", "0"), 6: ("1_235", "(1_235)", "0"),
    7: ("1_234.57", "(1_234.57)", "0.00"), 8: ("1_234.57", "(1_234.57)", "0.00"), 9: ("123457%", "-123457%", "0%"),
    10: ("123456.78%", "-123456.78%", "0.00%"), 11: ("1.23E+03", "-1.23E+03", "0.00E+00"),
    37: ("1_235", "(1_235)", "0"), 38: ("1_235", "(1_235)", "0"), 39: ("1_234.57", "(1_234.57)", "0.00"),
    40: ("1_234.57", "(1_234.57)", "0.00"), 41: ("1_235", "(1_235)", "-"), 42: ("1_235", "(1_235)", "-"),
    43: ("1_234.57", "(1_234.57)", "-"), 44: ("1_234.57", "(1_234.57)", "-"), 48: ("1.2E+3", "-1.2E+3", "0.0E+0"),
    49: ("1234.5678", "-1234.5678", "0"), 0: ("1234.5678", "-1234.5678", "0"), 34: ("1234.5678", "-1234.5678", "0"),
    12: ("1234.5678", "-1234.5678", "0"), 999: ("1234.5678", "-1234.5678", "0"),
}


@pytest.mark.parametrize("number", sorted(BUILT_IN))
def test_built_in_ids_show_their_codes_without_the_currency_symbol(number):
    from memory_os.converters.xlsx_values import builtin_format, format_value
    fmt = builtin_format(number)
    shown = lambda text: format_value(parse_number(text), fmt, 1900)[0].replace("\u202f", "_")  # noqa: E731
    assert (shown("1234.5678"), shown("-1234.5678"), shown("0")) == BUILT_IN[number]


SHOWN_DATES = [
    ("yyyy-mm-dd", "45659", "2025-01-02"), ("yyyy-mm-dd hh:mm:ss", "45659.5", "2025-01-02 12:00:00"),
    ("yyyy-mm-dd hh:mm", "45659.99999999", "2025-01-03 00:00"), ("yyyy-mm-dd", "1", "1900-01-01"),
    ("yyyy-mm-dd", "59", "1900-02-28"), ("yyyy-mm-dd", "60", "1900-02-29"), ("yyyy-mm-dd", "61", "1900-03-01"),
    ("yyyy-mm-dd", "2958465", "9999-12-31"), ("yyyy-mm-dd", "2958466", "2958466"), ("yyyy-mm-dd", "0", "0"),
    ("yyyy-mm-dd", "-3", "-3"), ("h:mm:ss", "0.75", "18:00:00"), ("h:mm:ss", "1.75", "18:00:00"),
    ("h:mm:ss", "0.99999999", "00:00:00"), ("h:mm:ss", "-0.5", "-0.5"), ("[h]:mm:ss", "1.5", "36:00:00"),
    ("[h]:mm:ss", "0", "0:00:00"), ("[h]:mm:ss", "-1", "-1"), ("h:mm", "0.5735995370370370", "13:45"),
    ("h:mm AM/PM", "0.75", "18:00"), ("hh:mm:ss.00", "0.5735995370370370", "13:45:59.00"),
    ("mm:ss", "0.0014467592592592592", "02:05"), ("ss", "0.0014467592592592592", "02:05"),
    ("[m]:ss", "1.5", "2160:00"), ("[s]", "0.5", "43200"), ("[h]:mm", "1.5", "36:00"),
    ("hh:mm:ss.0", "0.99999999", "00:00:00.0"), ("h", "0.75", "18"),
    ("yyyy-mm-dd hh:mm:ss.0", "45659.5735995370370", "2025-01-02 13:45:59.0"),
]


@pytest.mark.parametrize("code,value,shown", SHOWN_DATES)
def test_dates_and_times_follow_their_units_in_iso_order(code, value, shown):
    assert show(code, value) == shown


def test_the_1904_system_counts_from_1904():
    assert show("yyyy-mm-dd", "0", 1904) == "1904-01-01" and show("yyyy-mm-dd", "1461", 1904) == "1908-01-01"
    assert show("yyyy-mm-dd", "-1", 1904) == "-1" and show("yyyy-mm-dd", str(45659 - 1462), 1904) == "2025-01-02"


@pytest.mark.parametrize("number,kind", [(27, "date"), (31, "date"), (36, "date"), (50, "date"), (51, "date"),
                                         (54, "date"), (57, "date"), (58, "date"), (32, "time"), (33, "time")])
def test_east_asian_ids_that_agree_in_every_locale(number, kind):
    from memory_os.converters.xlsx_values import builtin_format
    fmt = builtin_format(number)
    assert not fmt.ambiguous and fmt.kind == "date" and fmt.has_date == (kind == "date") \
        and (fmt.hours and fmt.minutes) == (kind == "time")


def test_east_asian_ids_that_depend_on_the_locale_show_the_general_number_and_are_counted(tmp_path):
    import sheet_fixtures as fixtures
    from sheet_support import cells_by_sheet, convert
    c, row = fixtures.c, fixtures.row
    styles = (f'{fixtures.XML_HEAD}<styleSheet xmlns="{fixtures.NS_M}"><cellXfs count="7"><xf numFmtId="0"/>'
              + "".join(f'<xf numFmtId="{n}"/>' for n in (34, 35, 52, 53, 55, 56)) + "</cellXfs></styleSheet>")
    cells = [c(f"{chr(65 + i)}1", "45659", s=i + 1) for i in range(6)] + [c("G1", "45659", s=0)]
    result, _, _ = convert(tmp_path, fixtures.small_workbook([row(1, *cells)], styles=styles), "xlsx")
    assert all(text == "45659" for text in cells_by_sheet(result.markdown)[1].values())
    assert result.summary["formats_ambiguous"] == 6 and "formats_ambiguous: 6" in result.markdown


def test_strings_decode_escapes_then_drop_controls():
    assert clean_string("_x005F_x0041_") == ("_x0041_", 0)
    assert clean_string("a_x0001_b") == ("ab", 1)
    assert clean_string("\x01x\x85y\x0b") == ("xy", 3)
    assert clean_string("keep\ttab\nnl\rcr") == ("keep\ttab\nnl\rcr", 0)
    assert clean_string("_xD800_z") == ("z", 1)
    assert clean_string("_x000a_") == ("\n", 0)
    assert clean_string("_xZZZZ_") == ("_xZZZZ_", 0)


def test_table_text_follows_the_four_steps():
    assert table_text("  a\tb \r\n") == "a b"
    assert table_text("x\r\ny\rz") == "x<br>y<br>z"
    assert table_text("a|b #c <i> [x](y)") == "a\\|b \\#c \\<i> \\[x\\](y)"
    assert table_text(" pad ") == " pad "
    assert table_text("1. a\n- b") == "1. a<br>- b"


def test_cutting_never_splits_an_escape_or_a_line_break():
    text = table_text("|" * 80 + "\nx")
    cut = cut_escaped(text, 11)
    assert cut == "\\|" * 5 and not cut.endswith("\\")
    assert cut_escaped("ab<br>cd", 4) == "ab"
    assert cut_escaped("ab<br>cd", 6) == "ab<br>"


def test_a_long_paragraph_splits_at_a_character_boundary_and_escapes_each_half():
    from collections import Counter
    ctx = type("X", (), {"counts": Counter()})()
    text = ("# head " + "word " * 600).strip()
    head, rest = split_long(ctx, text, None, 10)
    assert len(head) <= 1990 and head.endswith(" …") and head.startswith("\\# head")
    assert rest and not rest.startswith(" ")
    link, none = split_long(ctx, "short text", "https://example.test/x", 10)
    assert link == "[short text](https://example.test/x)" and none is None
    dropped, remainder = split_long(ctx, "w" * 3000, "https://example.test/x", 10)
    assert "](" not in dropped and ctx.counts["links_dropped"] == 1 and remainder


def test_column_letters_and_references():
    assert [letters(n) for n in (1, 26, 27, 52, 53, 702, 703, 16384)] == ["A", "Z", "AA", "AZ", "BA", "ZZ", "AAA",
                                                                            "XFD"]
    assert xlsx.parse_ref("XFD1048576") == (1048576, 16384) and xlsx.parse_ref("XFE1") is None
    assert xlsx.parse_ref("A0") is None and xlsx.parse_ref("a1") is None and xlsx.parse_ref(None) is None


def test_hyperlink_targets_are_made_safe():
    assert xlsx.encode_target("https://example.test/a b") == "https://example.test/a%20b"
    assert xlsx.encode_target("https://example.test/(x)|`\\<>") == "https://example.test/%28x%29%7C%60%5C%3C%3E"
    assert xlsx.encode_target("https://example.test/ü") == "https://example.test/%C3%BC"
    assert xlsx.encode_target("mailto:a@example.test") == "mailto:a@example.test"
    assert xlsx.encode_target("file:///etc/passwd") is None and xlsx.encode_target("Sheet2!A1") is None
    assert xlsx.encode_target("https://example.test/\tx") is None and xlsx.encode_target("https://a/" + "p" * 2000) is None
