"""SPEC-121 AC-7: describe (with a stubbed Harness that stops before any model) takes a note whose receipt is `ready` with
no chunk as it took the same note under the earlier `failed / comparison_chunks_missing` receipt. Search's own cutter is
checked by `apps/search` (run from there with `uv run --locked`), not here."""

import hashlib
import json
from pathlib import Path

import pytest

import test_docling_holds_a10 as a10
from memory_os import door_steps
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.converters import docling_route
from memory_os.notes import split_note
from test_harness_amendment10 import EPOCH, PAGE, UNIT, describe, harness_roles, spy_run, stub_page_job  # noqa: F401
from test_spec117_copy import A4, raw_pdf, needs_font

pytestmark = [a10.needs_worker, needs_font]


def test_a_heading_only_pdf_with_a_ready_receipt_and_no_chunk_is_described_like_any_other(
        tmp_path, monkeypatch, stub_page_job, harness_roles):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    data = raw_pdf(A4, text="Weekly Order")
    directory = tmp_path / "receipts"
    directory.mkdir()
    docling_route.configure(directory)
    source = tmp_path / "source.pdf"
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    trial = cmp.Trial(directory, Path(a10.PYTHON), Path(a10.TOKENIZER), office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, source, "pdf", digest, EPOCH, UNIT, PAGE, lambda *a, **k: None)
    report = json.loads((directory / f"{digest}.{EPOCH}.json").read_text())
    assert (report["status"], report["reason"], report["chunks"]) == ("ready", None, [])
    note = door_steps._note(markdown)
    row = {"kind": "pdf", "sha256": digest, "source": str(source), "epoch": EPOCH, "item_id": "i-pdf",
           "note": json.dumps(note), "note_sha256": note["sha256"],
           "provenance": json.dumps(provenance | {"reader": cmp.READER})}
    calls = spy_run(monkeypatch)
    result, trace = describe(row, harness_roles, calls)
    [call] = calls
    assert call["body"] == split_note(markdown)[1]
    assert not any(facts.get("harness_reason") == "section_map_unavailable" for facts in trace.of("HARNESS_NOT_PUBLISHED"))
