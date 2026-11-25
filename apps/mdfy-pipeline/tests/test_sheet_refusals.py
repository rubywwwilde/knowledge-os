"""AC-7 and AC-10: files that are not readable workbooks or tables are refused with stable reasons."""

import hashlib

import pytest
import sheet_fixtures as fixtures
from pptx_fixtures import docx_bytes

from memory_os.converters import csv_table
from memory_os.model_roles import ModelRoles
from sheet_support import convert, failure

XLSX_CASES = [
    ("empty", b"", "empty_source", None, "unsupported"),
    ("encrypted_cfb", fixtures.cfb(True), "xlsx_encrypted", None, "unsupported"),
    ("legacy_cfb", fixtures.cfb(False), "xlsx_legacy_binary", None, "unsupported"),
    ("html", fixtures.html_file(), "xlsx_not_workbook", None, "unsupported"),
    ("no_directory", fixtures.pk_without_directory(), "xlsx_malformed", "zip", "failed"),
    ("duplicate", fixtures.duplicate_member_names(), "xlsx_malformed", "duplicate", "failed"),
    ("encrypted_member", fixtures.encrypted_member_workbook(), "xlsx_encrypted", "member", "unsupported"),
    ("docx", docx_bytes(), "xlsx_not_workbook", None, "unsupported"),
    ("xlsb", fixtures.xlsb_like(), "xlsx_binary_unsupported", None, "unsupported"),
    ("strict", fixtures.strict_workbook(), "xlsx_strict_unsupported", None, "unsupported"),
    ("empty_sheet", fixtures.empty_sheet_workbook(), "empty_source", None, "unsupported"),
    ("cut", fixtures.cut_sheet_workbook(), "xlsx_malformed", "xml", "failed"),
    ("cell_ref", fixtures.bad_ref_workbook(), "xlsx_malformed", "cell_ref", "failed"),
    ("order", fixtures.out_of_order_workbook(), "xlsx_malformed", "order", "failed"),
    ("shared_string", fixtures.bad_shared_string_workbook(), "xlsx_malformed", "shared_string", "failed"),
    ("target", fixtures.outside_target_workbook(), "xlsx_malformed", "target", "failed"),
]


@pytest.mark.parametrize("name,data,reason,check,outcome", XLSX_CASES, ids=[c[0] for c in XLSX_CASES])
def test_an_unreadable_workbook_is_refused_with_its_reason(tmp_path, name, data, reason, check, outcome):
    result, events, _ = convert(tmp_path, data, "xlsx", roles=ModelRoles())
    assert result.reason == reason and result.outcome == outcome and result.markdown is None
    blocks = [e.block for e in events]
    assert blocks.count("FAILED") == 1 and blocks[-1] == "FINISHED" and "NOTE_RENDERED" not in blocks
    failed = failure(events)
    assert failed.facts.get("check") == check and failed.facts["reason"] == reason
    assert not any(e.block.startswith("PAGE_MODEL") for e in events)
    for event in events:
        assert "Мониторинг" not in event.text and "file.xlsx" not in event.text and "/tmp" not in event.text


def test_a_wrong_expected_digest_is_a_changed_source(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.main_workbook(), "xlsx", roles=ModelRoles(), digest="1" * 64)
    assert result.reason == "source_changed" and result.outcome == "failed"
    assert failure(events).facts["stage"] == "identity"


def test_an_invalid_digest_and_a_relative_path_are_refused(tmp_path):
    assert convert(tmp_path, b"x", "xlsx", roles=ModelRoles(), digest="bad")[0].reason == "invalid_digest"
    from memory_os.sheet_reader import read_host_xlsx
    assert read_host_xlsx("relative.xlsx", "0" * 64, roles=ModelRoles()).reason == "invalid_path"


# -- CSV -----------------------------------------------------------------------------------

CSV_CASES = [
    ("empty", b"", "empty_source", None, None, "unsupported"),
    ("bom_spaces", b"\xef\xbb\xbf  \n \t\n", "empty_source", None, None, "unsupported"),
    ("xlsx_renamed", fixtures.main_workbook(), "csv_not_text", None, None, "unsupported"),
    ("utf16_ru_no_bom", "Имя;Сумма\nДа;1\n".encode("utf-16-le"), "csv_not_text", "nul", None, "unsupported"),
    ("utf16_kz_no_bom", "Қала;Сан\nҰлан;ә\n".encode("utf-16-le"), "csv_not_text", "nul", None, "unsupported"),
    ("utf16_odd", b"\xff\xfe" + "a;b\n".encode("utf-16-le") + b"x", "csv_encoding_unsupported", "bom_invalid", None,
     "unsupported"),
    ("bom_invalid", b"\xef\xbb\xbfa;b\n\xff\xfe;1\n", "csv_encoding_unsupported", "bom_invalid", None, "unsupported"),
    ("byte_98", b"a;b\n\x98;1\n", "csv_encoding_unsupported", "encoding_unknown", None, "unsupported"),
    ("nul", b"a;b\nx\x00y;2\n", "csv_not_text", "nul", None, "unsupported"),
    ("quote", b'a;b\n"open;1\n', "csv_malformed", "quote", None, "failed"),
]


@pytest.mark.parametrize("name,data,reason,check,limit,outcome", CSV_CASES, ids=[c[0] for c in CSV_CASES])
def test_an_unreadable_csv_is_refused_with_its_reason(tmp_path, name, data, reason, check, limit, outcome):
    result, events, _ = convert(tmp_path, data, "csv", roles=ModelRoles())
    assert result.reason == reason and result.outcome == outcome and result.markdown is None
    failed = failure(events)
    assert failed.facts.get("check") == check and failed.facts["reason"] == reason
    assert [e.block for e in events].count("FAILED") == 1 and events[-1].block == "FINISHED"


def test_csv_limits(tmp_path, monkeypatch):
    big_field = ("a;" + "x" * (csv_table.MAX_FIELD + 1) + "\n").encode()
    result, events, _ = convert(tmp_path, big_field, "csv")
    assert (result.reason, failure(events).facts["limit_kind"]) == ("csv_limit", "field")
    # A row of white space is no record, and its field is still bounded: the bytes are read all the same.
    blank = (" " * (csv_table.MAX_FIELD + 1) + ";\n").encode()
    result, events, _ = convert(tmp_path, blank, "csv")
    assert (result.reason, failure(events).facts["limit_kind"]) == ("csv_limit", "field")
    # A semicolon table whose middle field holds more commas than a record may have fields: the comma's trial parse
    # is not cut off by the record limit, and the right delimiter still wins on the shape of the sample.
    rich = ("a;b\nc;" + "," * (csv_table.MAX_COLUMNS + 10) + "\nd;e\n").encode()
    result, events, _ = convert(tmp_path, rich, "csv")
    assert result.outcome == "done" and result.markdown is not None, (result.reason, failure(events).facts)
    wide = (";".join(["1"] * (csv_table.MAX_COLUMNS + 1)) + "\n").encode()
    result, events, _ = convert(tmp_path, wide, "csv")
    assert (result.reason, failure(events).facts["limit_kind"]) == ("csv_limit", "columns")
    monkeypatch.setattr(csv_table, "MAX_FIELDS", 1000)
    result, events, _ = convert(tmp_path, b"1\n" * 1001, "csv")
    assert (result.reason, failure(events).facts["limit_kind"]) == ("csv_limit", "cells")
    result, _, _ = convert(tmp_path, b"1\n" * 1000, "csv")
    assert result.outcome == "done"


def test_an_unknown_legacy_setting_fails_before_decoding(tmp_path, monkeypatch):
    monkeypatch.setenv(csv_table.SETTING, "koi8")
    result, events, _ = convert(tmp_path, "а;б\n1;2\n".encode("cp1251"), "csv")
    assert result.reason == "csv_setting_invalid" and result.outcome == "failed"
    assert "CSV_DECODED" not in [e.block for e in events]


def test_a_csv_wrong_digest_and_empty_lines(tmp_path):
    result, _, _ = convert(tmp_path, b"a;b\n", "csv", digest="2" * 64)
    assert result.reason == "source_changed"
    result, _, _ = convert(tmp_path, b"\n" * 2_000_000, "csv")
    assert result.reason == "empty_source"


def test_hashing_is_of_the_bytes_not_the_name(tmp_path):
    data = b"a;b\n1;2\n"
    first = convert(tmp_path, data, "csv", name="one.csv")[0]
    second = convert(tmp_path, data, "csv", name="two.bin")[0]
    assert first.markdown == second.markdown and first.sha256 == hashlib.sha256(data).hexdigest()
