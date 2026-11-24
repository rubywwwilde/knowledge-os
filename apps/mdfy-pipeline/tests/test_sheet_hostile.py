"""AC-8: hostile workbooks are refused or disclosed within bounds (the limits are lowered where a run would be slow;
`scenarios/check_sheet_limits.py` runs the real numbers under /usr/bin/time)."""

import socket

import pytest
import sheet_fixtures as fixtures

from memory_os.converters import pptx, xlsx
from memory_os.model_roles import ModelRoles
from sheet_support import cells_by_sheet, convert, failure


def refused(tmp_path, data, reason, **where):
    result, events, _ = convert(tmp_path, data, "xlsx", roles=ModelRoles())
    assert result.reason == reason, result.reason
    failed = failure(events)
    for key, value in where.items():
        assert failed.facts.get(key) == value, (key, failed.facts)
    return result, events


def test_declared_size_ratio_members_and_total(tmp_path):
    refused(tmp_path, fixtures.declared_size_workbook(), "xlsx_limit", limit_kind="declared_size")
    refused(tmp_path, fixtures.ratio_workbook(), "xlsx_limit", limit_kind="ratio")
    refused(tmp_path, fixtures.members_workbook(), "xlsx_limit", limit_kind="members")
    _, events = refused(tmp_path, fixtures.streamed_total_workbook(), "xlsx_limit", limit_kind="stream_bytes")
    assert "XLSX_SHEET_SCANNED" not in [e.block for e in events]  # refused before any part was read


def test_sheet_cell_and_shared_string_counts(tmp_path, monkeypatch):
    refused(tmp_path, fixtures.many_sheets_workbook(1001), "xlsx_limit", limit_kind="sheets")
    monkeypatch.setattr(xlsx, "MAX_CELLS", 1000)
    _, events = refused(tmp_path, fixtures.many_cells_workbook(1001), "xlsx_limit", limit_kind="cells")
    assert "XLSX_SHEET_READ" not in [e.block for e in events]  # in the first pass
    result, _, _ = convert(tmp_path, fixtures.many_cells_workbook(1000), "xlsx", roles=ModelRoles())
    assert result.outcome == "done"
    monkeypatch.setattr(xlsx, "MAX_SHARED", 100)
    refused(tmp_path, fixtures.many_strings_workbook(101), "xlsx_limit", limit_kind="shared_strings")
    assert convert(tmp_path, fixtures.many_strings_workbook(100), "xlsx", roles=ModelRoles())[0].outcome == "done"


def test_nesting_doctypes_and_encodings(tmp_path):
    refused(tmp_path, fixtures.deep_workbook(65), "xlsx_limit", limit_kind="depth")
    assert convert(tmp_path, fixtures.deep_workbook(64), "xlsx", roles=ModelRoles())[0].outcome == "done"
    refused(tmp_path, fixtures.doctype_workbook(), "xlsx_malformed", check="doctype")
    refused(tmp_path, fixtures.doctype_workbook(straddle=True), "xlsx_malformed", check="doctype")
    refused(tmp_path, fixtures.utf16_sheet_workbook(), "xlsx_malformed", check="encoding")


def test_a_sparse_sheet_gives_two_rows_and_two_columns_at_once(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.sparse_workbook(), "xlsx", roles=ModelRoles())
    assert result.outcome == "done"
    shown = cells_by_sheet(result.markdown)[1]
    assert shown == {"A1": "1", "XFD1048576": "2"}
    assert "| # | A | XFD |" in result.markdown
    assert int(next(e for e in events if e.block == "FINISHED").facts["duration_ms"]) < 1000


def test_external_targets_are_counted_and_never_fetched(tmp_path):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(0.3)
    data = fixtures.external_targets_workbook(listener.getsockname()[1])
    result, _, _ = convert(tmp_path, data, "xlsx", roles=ModelRoles())
    assert result.outcome == "done" and result.summary["linked"] == 1 and result.summary["hyperlinks"] == 1
    assert result.summary["external_links"] == 1 and result.summary["connections"] == 1
    with pytest.raises(socket.timeout):
        listener.accept()
    listener.close()


def test_a_macro_part_is_never_inflated_and_a_macro_sheet_never_parsed(tmp_path):
    result, _, _ = convert(tmp_path, fixtures.macro_workbook(), "xlsx", roles=ModelRoles())
    assert result.outcome == "done" and result.summary["macros"] == 1 and result.summary["macro_sheets"] == 1
    assert "*Macro sheet — not read*" in result.markdown
    assert result.markdown.split("\n---\n\n")[0].count("ms-excel.sheet.macroEnabled.12") == 1


def test_long_texts_are_cut_and_their_remainders_are_kept(tmp_path, monkeypatch):
    def forbidden(root, remaining):
        raise AssertionError("read_chart_part must not be called for a chart over its text limit")

    monkeypatch.setattr(pptx, "read_chart_part", forbidden)
    result, events, _ = convert(tmp_path, fixtures.long_text_workbook(), "xlsx", roles=ModelRoles())
    assert result.outcome == "done", result.reason
    assert result.summary["texts_cut"] == 4  # shared, inline, text box, alt text
    assert result.summary["links_dropped"] == 1 and result.summary["charts_unread"] == 1
    assert "*Chart (sheet 1) — not read*" in result.markdown and "https://example.test" not in result.markdown
    body = result.markdown.split("\n---\n\n", 1)[1].encode()
    assert result.markdown.count("<!--mdfy-xlsx-0-more-") >= 2
    for span in result.spans:
        if span["eligible"]:
            for line in body[span["start_byte"]:span["end_byte"]].decode().split("\n"):
                assert len(line) <= 2002 or line.startswith("|")
    assert len(result.markdown.encode()) < 12 * 1024 * 1024 + 8192


def test_the_limit_sized_workbook_and_csv_are_read_without_a_cut(tmp_path):
    result, _, _ = convert(tmp_path, fixtures.at_limit_workbook(60), "xlsx", roles=ModelRoles())
    assert result.outcome == "done" and result.summary["texts_cut"] == 0
    assert len(result.markdown.encode()) < 12 * 1024 * 1024 + 8192
    csv, _, _ = convert(tmp_path, fixtures.at_limit_csv(40), "csv")
    assert csv.outcome == "done" and csv.summary["texts_cut"] == 0
