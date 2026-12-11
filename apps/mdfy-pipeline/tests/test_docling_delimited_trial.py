"""Narrow failure and addressing regressions for the isolated CSV comparison."""

import csv
import hashlib
import io

import pytest

from memory_os.converters import csv_table
from memory_os.converters import docling_comparison as comparison
from memory_os.converters import docling_delimited_trial as trial
from memory_os.notes import split_note


def quiet(*args, **kwargs):
    pass


def wire_for(data):
    return trial.transport(csv_table.admit(data, quiet), comparison.SOURCE_LIMIT)


def worker_reply(wire):
    grid = list(csv.reader(io.StringIO(wire.data.decode(), newline="")))
    cells = [{"row": r, "column": c, "end_row": r + 1, "end_column": c + 1, "row_span": 1, "column_span": 1,
              "header": r == 0, "text": value}
             for r, row in enumerate(grid) for c, value in enumerate(row)]
    return {"items": [{"id": "#/tables/0", "kind": "table", "shape": [len(grid), len(grid[0])], "cells": cells}],
            "chunks": [["#/tables/0"], ["#/tables/0"]], "versions": dict(trial.PINNED),
            "metrics": {"transport_sha256": wire.digest, "resource_fetch": dict(trial.RESOURCE_FETCH)}}


def test_explicit_transport_even_for_ragged_quoted_one_column_records():
    wire = wire_for(b'sep=~\r\n"001"~~"a""b"~\r\n\r\n"X\r\nY"~ \t\r\nend')
    assert wire.data == (b'"record ""id""","A","B","C","D"\r\n'
                         b'"1","001","","a""b",""\r\n"3","X\r\nY"," \t","",""\r\n'
                         b'"4","end","","",""\r\n')
    ref, rows = trial.recover(worker_reply(wire), wire)
    assert ref == "#/tables/0"
    assert rows == [(1, ["001", "", 'a"b', ""]), (3, ["X\r\nY", " \t"]), (4, ["end"])]


@pytest.mark.parametrize("defect", ["missing", "duplicate", "relocated", "span", "header", "padding",
                                    "value", "shape", "ordinal", "synthetic_header"])
def test_worker_must_return_every_distinct_cell_and_its_original_span(defect):
    wire = wire_for(b"sep=;\na;b\na")
    reply = worker_reply(wire)
    table = reply["items"][0]
    cells = table["cells"]
    if defect == "missing":
        cells.pop()
    elif defect == "duplicate":
        cells[-1] = cells[1]
    elif defect == "relocated":
        cells[3]["column"], cells[4]["column"] = 1, 0
    elif defect == "span":
        cells[-1]["row_span"] = 2
    elif defect == "header":
        cells[-1]["header"] = True
    elif defect == "padding":
        cells[-1]["text"] = " "
    elif defect == "value":
        cells[4]["text"] = "A"
    elif defect == "shape":
        table["shape"].reverse()
        table["shape"][0] += 1
    elif defect == "ordinal":
        cells[6]["text"] = "1"
    else:
        cells[0]["text"] = "record id"
    with pytest.raises(trial.Invalid, match="comparison_csv_cell_mismatch"):
        trial.recover(reply, wire)


def test_native_refusal_precedes_trial_scope():
    with pytest.raises(csv_table.CsvError, match="csv_malformed"):
        wire_for(b'sep=;\n' + b'x;y\n' * 300 + b'"unclosed')


@pytest.mark.parametrize(("data", "category"), [
    (b"x\n" * 257, "records"), (b"sep=;\n" + b";" * 64 + b"x", "columns"),
    (b"sep=;\nx" + b";" * 63 + b"\n" + b"x\n" * 63, "positions"),
    (b"x" * 32768, "field_chars"),
    (b"sep=;\n" + (b"x" * 32767 + b"\n") * 32, "transport_bytes"),
])
def test_preflight_scope_limits(data, category):
    with pytest.raises(trial.ScopeLimit) as raised:
        wire_for(data)
    assert raised.value.category == category


def test_size_is_preflighted_in_serialized_utf8_bytes(monkeypatch):
    data = 'sep=;\n"é""雪";x;\ny'.encode()
    expected = len(wire_for(data).data)
    monkeypatch.setattr(trial, "TRANSPORT_LIMIT", expected)
    assert len(wire_for(data).data) == expected
    monkeypatch.setattr(trial, "TRANSPORT_LIMIT", expected - 1)
    with pytest.raises(trial.ScopeLimit) as raised:
        wire_for(data)
    assert (raised.value.category, raised.value.observed) == ("transport_bytes", expected)


def test_verified_display_and_receipt_are_attempt_bound(tmp_path, monkeypatch):
    source = tmp_path / "blob"
    data = ('sep=;\n001;;"multiline\nvalue";\n\n' + 'q;' + 'я' * 330).encode()
    source.write_bytes(data)
    wire = wire_for(data)
    reply = worker_reply(wire)
    monkeypatch.setattr(comparison, "read_worker", lambda *args, **kwargs: reply)
    digest = hashlib.sha256(data).hexdigest()
    runtime = comparison.Trial(tmp_path, source, source)
    markdown, _, provenance = comparison.prepare_csv(runtime, source, digest, 2, "first", quiet)
    report = comparison.read_csv_receipt(tmp_path, digest, 2, "first", markdown, provenance)
    header, body = split_note(markdown)
    assert header["converter"] == comparison.READER
    assert body == csv_table.render(csv_table.read_native(data, quiet)).body
    assert report["status"] == "ready" and report["metrics"]["proposal_count"] == 2
    assert report["chunks"] == [{"start_byte": 0, "end_byte": len(body.encode()), "headings": []}]
    assert report["chunk_parent"] == {"table_ref": "#/tables/0"}
    table, paragraph = report["items"]
    assert table["location"] == {"records": [1, 3], "columns": [1, 2, 3], "table_ref": "#/tables/0"}
    assert paragraph["location"] == {"record": 3, "column": 2, "table_ref": "#/tables/0"}
    assert body.encode()[paragraph["start_byte"]:paragraph["end_byte"]].decode().startswith("**B3** · ")
    with pytest.raises(comparison.ComparisonError, match="comparison_csv_receipt_invalid"):
        comparison.read_csv_receipt(tmp_path, digest, 2, "next", markdown, provenance)
    receipt = tmp_path / f"{digest}.2.json"
    receipt.write_bytes(receipt.read_bytes() + b" ")
    with pytest.raises(comparison.ComparisonError, match="comparison_csv_receipt_invalid"):
        comparison.read_csv_receipt(tmp_path, digest, 2, "first", markdown, provenance)
    reply["items"][0]["cells"].pop()
    with pytest.raises(comparison.ComparisonError, match="comparison_csv_cell_mismatch"):
        comparison.prepare_csv(runtime, source, digest, 2, "next", quiet)
    assert not receipt.exists()


def test_handoff_fails_after_verified_conversion_on_bad_range_or_proposal(tmp_path, monkeypatch):
    data = b"one,two\nthree,four"
    wire = wire_for(data)
    reply = worker_reply(wire)
    admission = csv_table.admit(data, quiet)
    native = csv_table.place_rows(admission, wire.rows, quiet)
    rendered = csv_table.render(native)
    args = rendered, wire.rows, admission.columns, "#/tables/0"
    assert comparison._csv_handoff(*args, [])[1:] == (None, "comparison_chunks_missing")
    assert comparison._csv_handoff(*args, [["#/tables/1"]])[1:] == (None, "comparison_chunk_reference_invalid")
    owned = trial.physical_items(*args)
    owned[0]["end_byte"] -= 1
    monkeypatch.setattr(trial, "physical_items", lambda *ignored: owned)
    assert comparison._csv_handoff(*args, reply["chunks"])[1:] == (None, "comparison_csv_range_invalid")
