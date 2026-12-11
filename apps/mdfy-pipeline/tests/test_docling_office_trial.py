"""Regressions specific to the digest-scoped PDF and Office adapter."""

import io
import json

import pypdfium2
import pytest

from memory_os.converters import docling_comparison as comparison
from memory_os.converters import docling_office_trial as office
from memory_os.converters import pdf_text, xlsx
from memory_os.model_roles import ModelRoles
from sheet_fixtures import Book, c, row, sheet_xml


def workbook(rows, merge=None, sheets=1):
    book = Book()
    extra = (
        f'<mergeCells count="1"><mergeCell ref="{merge}"/></mergeCells>'
        if merge
        else ""
    )
    for n in range(sheets):
        book.sheet(f"Stock {n + 1}", sheet_xml(rows, after=extra))
    return book.build()


def geometry(count, width, height):
    with pypdfium2.PdfDocument.new() as document:
        for _ in range(count):
            document.new_page(width, height).close()
        out = io.BytesIO()
        document.save(out)
        return out.getvalue()


def test_geometry_accounts_for_physical_copy_and_all_retained_pages():
    with pytest.raises(office.Held, match="pdf_raster_limit") as error:
        office.pdf_geometry(geometry(1, 950, 950))
    assert error.value.facts["physical"] == [4275, 4275]
    record = office.pdf_geometry(geometry(2, 500, 600))
    assert record["render_lanes"] == 1
    # The pixel total also reserves one scale-2 render of the largest page, for a scan (`docling_office_trial.py`, `scan_slot`).
    scan_slot = 2 * (2 * 500) * (2 * 600)
    assert record["pixels"] == record["retained_pixels"] + record["transient_pixels"] + scan_slot
    assert record["transient_pixels"] >= 3 * 2250 * 2700
    # A long book is no longer refused for its page count: it is rendered in windows of at most MAX_WINDOW pages, and
    # `pdf_book_limit` is held only where a window of one page does not fit.
    book = office.pdf_geometry(geometry(16, 500, 600))
    assert (book["window_pages"], book["windows"]) == (8, 2)
    assert book["pixels"] <= book["pixel_limit"]


def test_geometry_holds_escaped_geometry_names_only():
    ordinary = geometry(1, 400, 500)
    assert office.pdf_geometry(ordinary + b"\n% /Unrelated#20Name\n")["pages"][0]["width"] == 400
    with pytest.raises(office.Held, match="pdf_geometry_unsupported"):
        office.pdf_geometry(ordinary + b"\n/Type /User#55nit\n")
    # An object-stream name is no longer held, escaped or not (SPEC-081 amendment 10, part 9): object streams are the usual layout.
    assert office.pdf_geometry(ordinary + b"\n/Type /#4fbjStm\n")["pages"][0]["width"] == 400


def test_malformed_pdf_preserves_admission_reason():
    with pytest.raises(pdf_text.PdfReadError, match="malformed_pdf"):
        office.admit(b"%PDF-1.7\ncorrupt fictional bytes\n", "pdf", lambda *_args, **_facts: None)


@pytest.mark.parametrize(
    "rows,merge,sheets,reason",
    [
        (
            [row(1, c("A1", 1)), row(100001, c("A100001", 2))],
            None,
            1,
            "sheet_grid_limit",
        ),
        ([row(1, c("A1", 1))], "A1:A100001", 1, "sheet_grid_limit"),
        ([row(1, c("A1", 1)), row(90000, c("A90000", 2))], None, 6, "sheet_grid_limit"),
    ],
)
def test_padded_or_merged_workbook_refused_before_worker(
    tmp_path, monkeypatch, rows, merge, sheets, reason
):
    raw = workbook(rows, merge, sheets)
    file = tmp_path / "blob"
    file.write_bytes(raw)
    digest = office.sha(raw)
    trial = comparison.Trial(tmp_path, file, file, office.MODE)
    monkeypatch.setattr(
        comparison, "read_worker", lambda *a, **kw: pytest.fail("worker started")
    )
    with pytest.raises(comparison.ComparisonError, match=reason):
        comparison.prepare_office(
            trial,
            str(file),
            "xlsx",
            digest,
            0,
            "unit-a",
            ModelRoles(),
            lambda *a, **kw: None,
        )
    held = json.loads((tmp_path / f"{digest}.0.json").read_bytes())
    assert held["office"]["worker_starts"] == 0
    assert held["reason"] == "comparison_office_" + reason


def test_offset_grid_matches_visited_rectangle_and_physical_sheet_order():
    raw = workbook(
        [row(100001, c("C100001", 8)), row(100002, c("D100002", 9))], sheets=2
    )
    book = xlsx.open_book(raw, lambda *a, **kw: None)
    grid = office.worksheet_grids(book)
    assert grid["padded"] == 8
    assert [s["sheet"] for s in grid["sheets"]] == [1, 2]
    assert [s["bounds"] for s in grid["sheets"]] == [[100001, 3, 100002, 4]] * 2


def test_legacy_binary_admission_is_preserved():
    with pytest.raises(xlsx.XlsxError, match="xlsx_legacy_binary"):
        office.admit(
            bytes.fromhex("d0cf11e0a1b11ae1") + bytes(2048),
            "xlsx",
            lambda *a, **kw: None,
        )


@pytest.mark.parametrize(
    "endpoint,allowed",
    [
        ("http://127.0.0.1:41234/v1", True),
        ("http://[::1]:41234/v1", True),
        ("http://localhost:41234/v1", True),
        ("https://example.invalid/v1", False),
        ("https://localhost.example.invalid/v1", False),
        ("https://localhost@remote.invalid/v1", False),
    ],
)
def test_visual_trial_requires_loopback_capture_or_relay(endpoint, allowed):
    assert office._local_visual_endpoint(endpoint) is allowed


def test_direct_remote_role_holds_slot_before_reader(monkeypatch):
    from memory_os.model_roles import Role

    role = ModelRoles(
        page_role=Role("synthetic-test", "https://example.invalid/v1", "")
    )
    admission = office.Admission(pictures=[{"picture": 1, "occurrence": 1}])
    monkeypatch.setattr(
        office.docx, "_read_pictures", lambda *a: pytest.fail("reader started")
    )
    readings, unread, requests = office.read_office_slots(
        admission,
        "docx",
        role,
        "1" * 64,
        lambda: pytest.fail("dispatch started"),
        lambda *a, **kw: None,
    )
    assert not readings and not requests
    assert unread == {1: "comparison_office_visual_relay_required"}
    assert admission.pictures[0]["outcome"] == unread[1]
