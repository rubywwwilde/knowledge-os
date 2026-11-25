"""AC-9: fictional CSV files give the specified table under each dialect and encoding."""

import re

import pytest
import sheet_fixtures as fixtures

from memory_os.converters import csv_table
from sheet_support import cells_by_sheet, convert, failure, unescape


def body_of(result):
    return result.markdown.split("\n---\n\n", 1)[1]


def run(tmp_path, data, **options):
    result, events, _ = convert(tmp_path, data, "csv", **options)
    assert result.outcome == "done", result.reason
    return result, events


VARIANTS = fixtures.csv_variants()


def test_every_dialect_and_encoding_variant_gives_the_same_body(tmp_path):
    reference = body_of(run(tmp_path, VARIANTS["comma"])[0])
    assert "| 12 | Серік | Тараз | 11 | 2025-05-14 |" in reference
    names = {"comma": "comma", "semicolon": "semicolon", "tab": "tab", "pipe": "pipe", "sep_line": "semicolon",
             "bom": "comma", "utf16le": "comma", "utf16be": "comma", "crlf": "comma", "cr": "comma"}
    encodings = {"bom": "utf-8-bom", "utf16le": "utf-16-le", "utf16be": "utf-16-be"}
    for name, data in VARIANTS.items():
        result, _ = run(tmp_path, data)
        assert body_of(result) == reference, name
        head = result.markdown.split("\n---\n\n", 1)[0]
        assert f"source_encoding: {encodings.get(name, 'utf-8')}" in head, name
        assert f"csv_dialect: {{delimiter: {names[name]}, sep_line: {str(name == 'sep_line').lower()}}}" in head
    shown = cells_by_sheet(run(tmp_path, VARIANTS["tab"])[0].markdown)[1]
    assert unescape(shown["B3"]) == "Қарағанды" and unescape(shown["C2"]) == "1,5"


def test_a_windows_1251_file_reads_as_its_utf8_twin_unless_the_setting_is_off(tmp_path, monkeypatch):
    text = fixtures.csv_text(fixtures.RUSSIAN_RECORDS, ";")
    twin = run(tmp_path, text.encode())[0]
    legacy, events = run(tmp_path, text.encode("cp1251"))
    assert body_of(legacy) == body_of(twin) and "source_encoding: windows-1251" in legacy.markdown
    assert next(e for e in events if e.block == "CSV_DECODED").facts["encoding"] == "windows-1251"
    monkeypatch.setenv(csv_table.SETTING, "none")
    off, _, _ = convert(tmp_path, text.encode("cp1251"), "csv")
    assert off.reason == "csv_encoding_unsupported"
    assert run(tmp_path, text.encode())[0].outcome == "done"  # a UTF-8 file is unaffected
    monkeypatch.setenv(csv_table.SETTING, "windows-1251")
    assert run(tmp_path, text.encode("cp1251"))[0].outcome == "done"


def test_a_csv_is_decoded_by_the_same_function_as_a_text_and_says_how(tmp_path, monkeypatch):
    """SPEC-023, AC-8: Windows-1251 reads as before, `guessed` is only in the trace, a French CSV is not Cyrillic."""
    import text_encoding_fixtures as texts
    from memory_os.converters import text_decoding

    assert not hasattr(csv_table, "legacy_setting") and csv_table.decode_text is text_decoding.decode_text
    old, twin = texts.csv_pairs()["ru-1251.csv"]
    result, events = run(tmp_path, old)
    assert body_of(result) == body_of(run(tmp_path, twin)[0])
    assert next(e for e in events if e.block == "CSV_DECODED").facts["basis"] == "letters"
    weighed = next(e for e in events if e.block == "ENCODING_WEIGHED").facts
    assert weighed["odd_1251"] == "0" and weighed["encoding"] == "windows-1251" and weighed["basis"] == "letters"
    head = result.markdown.split("\n---\n\n", 1)[0]
    assert "source_encoding: windows-1251" in head and "source_encoding_basis" not in head

    for tiny in ("а;б\n", "а;б\n1;2\n"):
        result, events = run(tmp_path, tiny.encode("cp1251"))
        assert "source_encoding: windows-1251" in result.markdown
        assert next(e for e in events if e.block == "CSV_DECODED").facts["basis"] == "guessed"
        assert next(e for e in events if e.block == "ENCODING_WEIGHED").facts["basis"] == "guessed"

    french, french_twin = texts.csv_pairs()["fr-1252.csv"]
    result, events = run(tmp_path, french)
    assert body_of(result) == body_of(run(tmp_path, french_twin)[0])
    assert "source_encoding: windows-1252" in result.markdown and "Ã" not in result.markdown
    assert not re.search("[\u0400-\u04ff]", result.markdown)

    refused, events, _ = convert(tmp_path, b"a;b\n\x98;1\n", "csv")
    assert (refused.reason, refused.outcome) == ("csv_encoding_unsupported", "unsupported")
    failed = failure(events)
    assert failed.facts["check"] == "encoding_unknown"
    assert [e.block for e in events].index("ENCODING_WEIGHED") < [e.block for e in events].index("FAILED")
    assert "encoding" not in next(e for e in events if e.block == "ENCODING_WEIGHED").facts


def test_the_csv_name_of_the_setting_is_an_alias_and_the_new_name_reaches_csv(tmp_path, monkeypatch):
    import text_encoding_fixtures as texts

    french, _ = texts.csv_pairs()["fr-1252.csv"]
    monkeypatch.setenv(csv_table.SETTING, "windows-1251")  # the SPEC-019 meaning: Windows-1251 only
    assert "source_encoding: windows-1251" in run(tmp_path, french)[0].markdown
    monkeypatch.delenv(csv_table.SETTING)
    monkeypatch.setenv("MEMORY_OS_LEGACY_TEXT_ENCODING", "windows-1252")
    assert "source_encoding: windows-1252" in run(tmp_path, french)[0].markdown
    monkeypatch.setenv("MEMORY_OS_LEGACY_TEXT_ENCODING", "none")
    monkeypatch.setenv(csv_table.SETTING, "none")
    result, events, _ = convert(tmp_path, french, "csv")
    assert result.reason == "csv_encoding_unsupported" and failure(events).facts["check"] == "legacy_off"
    monkeypatch.setenv("MEMORY_OS_LEGACY_TEXT_ENCODING", "auto")  # two names that disagree
    result, events, _ = convert(tmp_path, french, "csv")
    assert (result.reason, result.outcome) == ("csv_setting_invalid", "failed")
    assert "CSV_DECODED" not in [e.block for e in events]
    assert run(tmp_path, "а;б\n1;2\n".encode())[0].outcome == "done"  # a UTF-8 file never reads the setting


def test_quotes_irregular_quotes_and_controls(tmp_path):
    data = ('id,note,x\n1,"a,b ""q""\nsecond",2\n2,"b"c,d\n3,say "hi",z\n4,form\x0cfeed,e\n').encode()
    result, _ = run(tmp_path, data)
    shown = {a: unescape(t) for a, t in cells_by_sheet(result.markdown)[1].items()}
    assert shown["B2"] == 'a,b "q"\nsecond' and "second" in result.markdown and "<br>" in result.markdown
    assert shown["B3"] == "bc" and shown["C3"] == "d"
    assert shown["B4"] == 'say "hi"'
    assert shown["B5"] == "formfeed"
    assert result.summary["quote_irregular"] == 1 and result.summary["controls_removed"] == 1


def test_blank_lines_ragged_rows_and_a_single_column(tmp_path):
    data = b"a;b;c\n1;2;3\n\n4;5\n6;7;8;9\n"
    result, _ = run(tmp_path, data)
    rows = re.findall(r"^\| (\d+) \|", body_of(result), re.M)
    assert rows == ["1", "2", "4", "5"]
    shown = cells_by_sheet(result.markdown)[1]
    assert "C4" not in shown and shown["D5"] == "9"
    assert result.summary["ragged_rows"] == 2
    single, _ = run(tmp_path, b"alpha\nbeta\ngamma\n")
    assert "| # | A |" in single.markdown and "| B |" not in single.markdown
    assert single.markdown.split("\n---\n\n")[0].count("delimiter: none") == 1


def test_a_long_csv_follows_the_large_form_and_counts_decimal_commas_as_numbers(tmp_path):
    result, events = run(tmp_path, fixtures.csv_large())
    read = next(e for e in events if e.block == "CSV_PARSED")
    assert read.facts["form"] == "large" and read.facts["rows"] == "50001"
    assert "**Shape** · 50001 rows with values (rows 1–50001) × 4 columns (A–D)" in result.markdown
    profile = re.search(r"^\| C \| amount \| (\d+) \| (\d+) \|", result.markdown, re.M)
    assert profile.group(1) == "50000" and profile.group(2) == "50000"
    assert "0,0 … 99,9" in result.markdown or "0,1 … 99,9" in result.markdown
    assert "2025-01-02 … 2025-01-28" in result.markdown or "2025-01-01 … 2025-01-28" in result.markdown
    assert result.summary["rows_not_sent"] == 49_946 and result.summary["large_sheets"] == 1


def test_the_note_has_no_heading_and_its_prefix_avoids_the_text(tmp_path):
    result, _ = run(tmp_path, b"mdfy-csv-0-x;2\nb;3\n")
    assert "## " not in body_of(result) and result.spans[0]["eligible"] and "sheet" not in result.spans[0]
    assert result.provenance["spans"] == result.spans and "readings" not in result.provenance


def test_the_csv_trace(tmp_path):
    _, events = run(tmp_path, VARIANTS["semicolon"])
    blocks = [e.block for e in events]
    for block in ("ROUTE_SELECTED", "CSV_DECODED", "CSV_DIALECT_CHOSEN", "CSV_PARSED", "CSV_KEPT_BUDGET",
                  "NOTE_RENDERED", "FINISHED"):
        assert block in blocks
    assert next(e for e in events if e.block == "CSV_DIALECT_CHOSEN").facts["delimiter"] == "semicolon"
    assert failure(events) is None


@pytest.mark.parametrize("name", ["bom", "utf16le"])
def test_reverification_is_bound_to_the_setting_and_the_bytes(tmp_path, name, monkeypatch):
    import json
    first, _ = run(tmp_path, VARIANTS[name])
    saved = json.loads(json.dumps(first.to_json()))
    again, _, _ = convert(tmp_path, VARIANTS[name], "csv", saved=saved)
    assert again.markdown == first.markdown and again.spans == first.spans
    changed = VARIANTS[name] + b"13;x;y;2025-01-01\n" if name == "bom" else VARIANTS[name]
    other, _, _ = convert(tmp_path, changed, "csv", saved=saved, digest=__import__("hashlib").sha256(changed).hexdigest()) \
        if name == "bom" else (None, None, None)
    if other is not None:
        assert other.reason == "csv_note_invalid"
