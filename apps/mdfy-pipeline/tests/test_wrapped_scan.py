"""Controlled page and OCR replies through both conversion routes."""

import pytest

from memory_os.converters import scan_merge
from memory_os.markdown_escape import escape_block
from test_scan_merge import convert, isolated_route  # noqa: F401


@pytest.mark.parametrize("kind", ["image", "pdf"])
@pytest.mark.parametrize("scan", ["Әдіс *құны* 320   ₸\tитого 4 шт. \u041aөк түс",
                                 "Әдіс *құны* 320\n₸ итого 4 шт. Көк түс"])
def test_wrapped(tmp_path, monkeypatch, kind, scan, isolated_route):
    shared = ["Әдіс *құны*", "320 ₸", "итого", "4", "шт. Көк", "түс"]
    local = ["Первый"] + shared
    result = convert(tmp_path, monkeypatch, kind, local, scan + "\nКонец", local + ["Конец"])
    body, eligible, report, (trace,) = result
    assert trace["paired"] == 1 and trace["uncertain"] == 2
    assert trace["paired_local"] == 6 and trace["paired_scan"] == len(scan.splitlines())
    assert trace["retained"] == 3
    for word in ("Первый", "Конец", "Әдіс", "итого"):
        assert body.decode().count(word) == eligible.count(word) == 1
    row, = [r for r in report["items"] if r["location"].get("scan_match") == "paired"]
    assert body[row["start_byte"]:row["end_byte"]].decode() == escape_block(scan)
    assert "bbox" not in row["location"] and row["location"]["origins"] == ["ocr", "page_model"]
    spans = row["location"]["source_spans"]
    assert len(spans) == len(shared)
    for n, (span, word) in enumerate(zip(spans, shared)):
        assert span["location"]["bbox"]["t"] == 35 + n * 25
        raw = body[span["start_byte"]:span["end_byte"]].decode()
        assert " ".join(raw.split()) == escape_block(word)
    ids = {r["id"] for r in report["items"]}
    assert all(set(c) <= ids and len(set(c)) == len(c) for c in report["metrics"]["projected_proposals"])
    again = convert(tmp_path, monkeypatch, kind, local, scan + "\nКонец", local + ["Конец"])
    assert again == result


@pytest.mark.parametrize("lines,scan,columns,paired", [
    (["First 9", "Second"], "First 8 Second", False, 0),
    (["First", "Second", "First", "Second"], "First Second", False, 0),
    (["First", "Second"], "First Second", True, 0),
    (["First", "Second"], "FirstSecond", False, 0),
    (["First", "Second"], "First\nSecond", True, 2),
    (["First Second"], "First\nSecond", False, 1),
    (["First", "Second"], "First Second", False, 1),
])
def test_conservative_blocks(lines, scan, columns, paired):
    rows = [{"id": str(i), "kind": "paragraph", "text": text,
             "location": {"bbox": dict(l=(i if columns else 0), r=(i if columns else 0)+1,
                                       t=i, b=i+1, coord_origin="TOPLEFT")}} for i, text in enumerate(lines)]
    facts = []
    scan_merge.reconcile(rows, scan, {"page": 1}, "x", "ocr", facts)
    assert facts[0]["paired"] == paired


@pytest.mark.parametrize("kind", ["image", "pdf"])
def test_six_lines_quoted_repeat(tmp_path, monkeypatch, kind, isolated_route):
    lines = ["Акт *91*", "Аяқталды", "Сумма 14", "Аяқталды", "Сумма 14", "Барлығы 28"]
    scan = " ".join(lines)
    body, eligible, report, (facts,) = convert(tmp_path, monkeypatch, kind, lines, scan, lines)
    assert (facts["paired"], facts["paired_local"], facts["paired_scan"], facts["uncertain"]) == (1, 6, 1, 0)
    assert body.decode().count(escape_block(scan)) == eligible.count(escape_block(scan)) == 1
    assert eligible.count("Сумма 14") == 2


def test_alignment_exhaustion():
    rows = [{"id": str(n), "kind": "paragraph", "text": "word", "location": {}} for n in range(501)]
    log = []
    result = scan_merge.reconcile(rows, "line\n" * 501, {"page": 1}, "x", "ocr", log)
    assert log[0]["alignment_limited"] == 1 and log[0]["uncertain"] == 1002
    assert sum(row["location"].get("scan_match") == "alternative" for row in result) == 1002
