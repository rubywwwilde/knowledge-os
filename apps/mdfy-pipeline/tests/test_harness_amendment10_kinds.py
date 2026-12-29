"""T-328 (SPEC-081 amendment 10, AC-67 and AC-69) for every kind of base, not only the office ones.

AC-67: a text, an image, a web (html), a delimited (csv), a PDF with a scanned page and a whisper media base each reach the
Harness with the stored body byte for byte and with the eligible ranges part 3 names; a 20 MB media source and a 20 MB image
source pass the source check; a base an earlier reader stored ends `skipped / section_map_unavailable` for each Docling kind,
and a Docling base is told from it by what its converter stores (the CSV base stores no `reader`).

AC-69: a note published through the real `harness_enrich.run` (only `generate` and `review`, the two calls that reach the
provider, are scripted) is read by both copies of `harness_note_reader` and by the graph's `_harness_note`; html and pdf keep
their item map.

Offline: invented data only; a scripted Docling worker, a stubbed page job and a scripted generator and reviewer. No
model, no network. The graph reader is imported from the graph app beside this module (as in a full checkout), or from the folder
named by `KOS_GRAPH_SRC`; the test is skipped where there is none."""

import base64
import csv
import hashlib
import html
import importlib
import io
import json
import os
from pathlib import Path
import re
import struct
import sys
import zlib

import pytest

import harness_note_reader as reader_copy
from memory_os import door_steps, fragment_metadata, harness_enrich, harness_note_reader, harness_structured, harness_worker
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_delimited_trial as delimited
from memory_os.converters import docling_image_trial as image_trial
from memory_os.converters import docling_office_trial as office
from memory_os.converters import docling_route
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note
from memory_os.reader import MAX_SOURCE_BYTES
from memory_os.routes import read_source_text
from memory_os.speech.timeline import build_base
from test_docling_default import isolated_route  # noqa: F401
from test_harness_amendment10 import (EPOCH, PAGE, UNIT, VERSIONS, Trace, files, harness_roles,  # noqa: F401
                                      spy_run, stub_page_job)

HERE = Path(__file__).resolve().parent
SCENARIOS = HERE.parent / "scenarios"
SPEC = importlib.util.spec_from_file_location("a10_pdf_measure", HERE / "measure" / "docling_pdf_memory.py")
measure = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(measure)

REAL_RUN = harness_enrich.run
MEDIA_META = {"duration_ms": 9_000, "audio_stream": 0, "media_kind": "audio", "container": "wav"}
SEGMENTS = [(0, 2_500, "Lamps are lit at dusk."), (2_500, 6_000, "Tom & Jerry <wave> at the quay."),
            (6_000, 9_000, "The ferry leaves at nine.")]
READING = "Reading of the picture."


@pytest.fixture(autouse=True)
def profile(isolated_route, monkeypatch):  # noqa: F811
    """Every case runs under the Harness profile, after the route fixture cleared the environment."""
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")


def quiet(*_args, **_facts):
    return None


# --- the stored bases, as each converter leaves them -------------------------------------------------------------------------

def row_of(kind, path, digest, markdown, provenance):
    note = door_steps._note(markdown)
    return {"kind": kind, "sha256": digest, "source": str(path), "epoch": EPOCH, "item_id": "i-" + kind,
            "note": json.dumps(note), "note_sha256": note["sha256"], "provenance": json.dumps(provenance)}


def receipts(tmp_path):
    folder = tmp_path / "receipts"
    folder.mkdir(exist_ok=True)
    docling_route.configure(folder)
    return folder


def written(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    return path, hashlib.sha256(data).hexdigest()


def csv_worker(trial, kind, source, **_options):
    """The reply of the delimited worker: the transport table, cell for cell."""
    rows = list(csv.reader(io.StringIO(source.decode(), newline="")))
    cells = [{"text": text, "header": r == 0, "row": r, "column": c, "end_row": r + 1, "end_column": c + 1,
              "row_span": 1, "column_span": 1} for r, line in enumerate(rows) for c, text in enumerate(line)]
    return {"items": [{"id": "#/tables/0", "kind": "table", "cells": cells, "shape": [len(rows), len(rows[0])]}],
            "chunks": [["#/tables/0"]], "versions": delimited.PINNED,
            "metrics": {"transport_sha256": hashlib.sha256(source).hexdigest(), "resource_fetch": delimited.RESOURCE_FETCH}}


def csv_base(tmp_path, monkeypatch, data=b"name,count\nApples,3\nPears,5\n"):
    folder = receipts(tmp_path)
    monkeypatch.setattr(cmp, "read_worker", csv_worker)
    path, digest = written(tmp_path, "source.csv", data)
    trial = cmp.Trial(folder, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), None, default=True)
    markdown, _, provenance = cmp.prepare_csv(trial, path, digest, EPOCH, UNIT, quiet)
    return row_of("csv", path, digest, markdown, provenance), markdown


def web_worker(trial, kind, source, **_options):
    blocks = [("Harbour", "1/#/texts/0"), ("Harbour lanterns.", "1/#/texts/1"), ("Lit at dusk.", "1/#/texts/2")]
    return {"items": [{"ordinal": 1, "block": n, "observed": [{"ref": ref, "text": text, "label": "text"}]}
                      for n, (text, ref) in enumerate(blocks, 1)],
            "chunks": [[ref for _, ref in blocks]], "versions": VERSIONS | {"docling-parse": "6.2.0"}, "metrics": {}}


def html_base(tmp_path, monkeypatch):
    folder = receipts(tmp_path)
    monkeypatch.setattr(cmp, "read_worker", web_worker)
    path, digest = written(tmp_path, "source.html",
                           b"<html><body><h1>Harbour</h1><p>Harbour lanterns.</p><p>Lit at dusk.</p></body></html>")
    trial = cmp.Trial(folder, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), "local-web", default=True)
    markdown, _, provenance = cmp.prepare_web(trial, path, "html", digest, EPOCH, UNIT, PAGE, quiet)
    return row_of("html", path, digest, markdown, provenance), markdown


def image_worker(trial, kind, source, **_options):
    return {"items": [{"id": "#/texts/0", "label": "text", "kind": "paragraph", "text": "HARBOUR OFFICE",
                       "location": {"page": 1, "bbox": {"l": 10, "t": 10, "r": 200, "b": 40, "coord_origin": "TOPLEFT"}}}],
            "chunks": [["#/texts/0"]], "versions": dict(image_trial.PINS),
            "metrics": {"transport_sha256": hashlib.sha256(source).hexdigest(), "dimensions": [360, 240], "ocr_cells": 1,
                                "ocr_scale_milli": 3000}}


def image_base(tmp_path, monkeypatch, data=None):
    folder = receipts(tmp_path)
    monkeypatch.setattr(cmp, "read_worker", image_worker)
    path, digest = written(tmp_path, "source.png", data or files.png(2))
    trial = cmp.Trial(folder, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), image_trial.MODE, default=True)
    markdown, _, provenance = image_trial.prepare(trial, path, digest, EPOCH, UNIT, PAGE, quiet,
                                                  confirm_attempt=lambda: None)
    return row_of("image", path, digest, markdown, provenance), markdown


def pdf_base(tmp_path, monkeypatch):
    """Two pages: a scan, whose region the worker names as a picture with its crop, and a text page."""
    folder = receipts(tmp_path)
    items = [{"id": "#/pictures/0", "kind": "picture", "text": "", "image": base64.b64encode(files.png(1)).decode(),
              "location": {"page": 1, "bbox": {"l": 0, "t": 0, "r": 595, "b": 842, "coord_origin": "TOPLEFT"}}},
             {"id": "#/texts/0", "kind": "paragraph", "text": "Lamps on the quay.",
              "location": {"page": 2, "bbox": {"l": 50, "t": 40, "r": 300, "b": 60, "coord_origin": "TOPLEFT"}}}]

    def worker(trial, kind, source, **_options):
        return {"items": json.loads(json.dumps(items)), "chunks": [[item["id"] for item in items]],
                "versions": VERSIONS, "metrics": {"transport_sha256": hashlib.sha256(source).hexdigest()}}

    monkeypatch.setattr(cmp, "read_worker", worker)
    path, digest = written(tmp_path, "source.pdf", measure.build_pdf(2, scanned=(1,)))
    trial = cmp.Trial(folder, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, path, "pdf", digest, EPOCH, UNIT, PAGE, quiet)
    return row_of("pdf", path, digest, markdown, provenance), markdown


def text_base(tmp_path, monkeypatch, name="source.md"):
    data = (b"---\ntitle: Harbour log\ntags: [boat]\n---\n"
            b"The pilot boat is repaired, and the yard invoice was paid.\nTide tables are posted at the gate.\n")
    path, digest = written(tmp_path, name, data)
    source = read_source_text("text", str(path), digest)
    note = door_steps._note(source.markdown)
    row = {"kind": "text", "sha256": digest, "source": str(path), "epoch": EPOCH, "item_id": "i-text",
           "note": json.dumps(note), "note_sha256": note["sha256"],
           "provenance": json.dumps({"epoch": EPOCH, "note_sha256": note["sha256"]})}
    return row, source.markdown


def media_base(tmp_path, monkeypatch, size=None):
    """A whisper base over an invented recording. `size` makes a larger source of the same kind (a sparse file)."""
    path = tmp_path / "talk.wav"
    if size is None:
        data = b"invented audio bytes"
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        length = len(data)
    else:
        with path.open("wb") as handle:
            handle.truncate(size)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        length = size
    markdown = build_base(digest, length, MEDIA_META, SEGMENTS)
    note = door_steps._note(markdown)
    header = note["header"]
    row = {"kind": "media", "sha256": digest, "source": str(path), "epoch": EPOCH, "item_id": "i-media",
           "note": json.dumps(note), "note_sha256": note["sha256"],
           "provenance": json.dumps({"epoch": EPOCH, "note_sha256": note["sha256"],
                                     "transcript_sha256": header["transcript_sha256"],
                                     "timeline_sha256": header["timeline_sha256"]})}
    return row, markdown


BUILDERS = {"text": text_base, "image": image_base, "html": html_base, "csv": csv_base, "pdf": pdf_base,
            "media": media_base}


# --- what reaches `run` ------------------------------------------------------------------------------------------------------

def reached(row, roles, monkeypatch, tmp_path):
    """The one call `run` got: its input, the eligible bytes and the log of the describe step."""
    calls = spy_run(monkeypatch)
    trace = Trace()
    result = door_steps._describe_harness(row, roles, trace, 10**12, None, "synthetic", str(tmp_path / "instance"))
    assert len(calls) == 1, (result.outcome, result.reason, trace.events[-3:])
    [call] = calls
    body = call["body"].encode("utf-8")
    _, eligible = harness_enrich.source_view(body, call["spans"])
    check_ranges(body, eligible)
    return call, body, eligible, trace


def check_ranges(body, eligible):
    """Part 3's check of every eligible range: ascending, apart, inside the body, on UTF-8 boundaries, one with text."""
    cursor = -1
    for start, end in eligible:
        assert cursor < start < end <= len(body)                                 # apart: a gap of at least one byte
        assert (body[start] & 0xC0) != 0x80 and (end == len(body) or (body[end] & 0xC0) != 0x80)
        cursor = end
    assert any(body[a:b].strip() for a, b in eligible)

def merged_ranges(body, spans):
    """What the spans give once a whitespace-only gap is eligible: an independent reading of the rule."""
    ranges = []
    for span in spans:
        start, end = span["start_byte"], span["end_byte"]
        if span["eligible"] or not body[start:end].strip():
            if ranges and ranges[-1][1] == start:
                ranges[-1] = (ranges[-1][0], end)
            else:
                ranges.append((start, end))
    return ranges


def eligible_text(body, eligible):
    return [body[a:b].decode("utf-8") for a, b in eligible]


def test_a_text_base_reaches_run_byte_for_byte_with_its_front_matter_not_eligible(tmp_path, monkeypatch, harness_roles):
    row, markdown = text_base(tmp_path, monkeypatch)
    call, body, eligible, _ = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and call["options"]["reader"] == "text"
    joined = "".join(eligible_text(body, eligible))
    assert "The pilot boat is repaired" in joined and "Tide tables are posted" in joined
    assert "title:" not in joined and "tags:" not in joined                      # the front matter is the host's


def test_a_txt_source_is_a_text_base_too(tmp_path, monkeypatch, harness_roles):
    row, markdown = text_base(tmp_path, monkeypatch, name="source.txt")
    call, body, eligible, _ = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and eligible


def test_an_image_base_reaches_run_with_the_text_it_read_and_both_readings(tmp_path, monkeypatch, harness_roles, stub_page_job):
    row, markdown = image_base(tmp_path, monkeypatch)
    call, body, eligible, trace = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and call["options"]["reader"] == "docling"
    joined = "".join(eligible_text(body, eligible))
    # The OCR-only line remains available. The separate description can quote the scan.
    assert "HARBOUR OFFICE" in call["body"] and "HARBOUR OFFICE" in joined
    assert joined.count(READING) == 2
    assert "Uncertain alignment" not in joined and "Visual description (picture 1)" not in joined
    assert not trace.of("HARNESS_NOT_RUN")


def test_an_html_base_reaches_run_with_the_provenance_spans(tmp_path, monkeypatch, harness_roles):
    row, markdown = html_base(tmp_path, monkeypatch)
    spans = json.loads(row["provenance"])["spans"]
    call, body, eligible, trace = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and call["options"]["reader"] == "docling"
    # The receipt's spans, and the whitespace between its items, merged (amendment 10 corrected, point 1).
    assert eligible == merged_ranges(body, spans)
    joined = eligible_text(body, eligible)
    assert len(joined) == 1 and joined[0].split() == ["Harbour", "Harbour", "lanterns.", "Lit", "at", "dusk."]
    assert "\n\n" in joined[0]                                                   # the separators are eligible
    assert trace.of("HARNESS_CONVERSION_BOUND")                                  # html keeps its item map


def test_a_csv_base_reaches_run_with_the_provenance_spans(tmp_path, monkeypatch, harness_roles):
    row, markdown = csv_base(tmp_path, monkeypatch)
    provenance = json.loads(row["provenance"])
    assert set(provenance) == {"epoch", "unit", "note_sha256", "spans", "comparison_receipt_sha256"}   # no `reader`
    call, body, eligible, trace = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and call["options"]["reader"] == "docling"
    assert eligible == merged_ranges(body, provenance["spans"]) == [(0, len(body))]
    text = "".join(eligible_text(body, eligible))
    assert "| 2 | Apples | 3 |" in text and "| 3 | Pears | 5 |" in text
    assert not trace.of("HARNESS_NOT_PUBLISHED") or trace.of("HARNESS_NOT_PUBLISHED")[0]["harness_reason"] == "spy"


def test_a_pdf_base_with_a_scan_masks_the_picture_link_and_keeps_its_reading(tmp_path, monkeypatch, harness_roles, stub_page_job):
    row, markdown = pdf_base(tmp_path, monkeypatch)
    call, body, eligible, trace = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1]
    joined = "".join(eligible_text(body, eligible))
    assert READING in joined and "Lamps on the quay." in joined
    assert "![" not in joined and ".assets/" not in joined                       # the link is not eligible
    assert re.search(rb"!\[[^\]]*\]\([^)]*\.png\)", body)                        # and it is in the body
    assert trace.of("HARNESS_CONVERSION_BOUND")                                  # pdf keeps its item map


def test_a_media_base_offers_only_the_segment_texts_after_each_time_link(tmp_path, monkeypatch, harness_roles):
    row, markdown = media_base(tmp_path, monkeypatch)
    call, body, eligible, _ = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and call["options"]["reader"] == "whisper"
    rows = re.findall(rb"^- <a id=\"speech-s(\d+)\"></a>\[[^\]]+\]\(#speech-s\1\) (.*)$", body, re.M)
    assert len(rows) == len(SEGMENTS) == len(eligible)
    for (number, text), (start, end) in zip(rows, eligible):
        assert body[start:end] == text + b"\n"                                   # the row's text and the `\n` ending it
        assert body[:start].endswith(b"](#speech-s" + number + b") ")            # right after the time link
    # The text is entity-escaped in the row: each eligible range unescapes to its segment's text.
    assert [html.unescape(body[a:b].decode().rstrip("\n")) for a, b in eligible] == [text for _, _, text in SEGMENTS]
    assert b"&#38;" in body and b"&#60;" in body
    joined = b"".join(body[a:b] for a, b in eligible)
    for hidden in (b"## Transcript", b"Time Contents", b"<!--", b"speech-s"):
        assert hidden not in joined


def test_a_media_source_of_20_mb_is_checked_by_the_streaming_check_and_described(tmp_path, monkeypatch, harness_roles):
    row, markdown = media_base(tmp_path, monkeypatch, size=20 * 1024 * 1024)
    assert Path(row["source"]).stat().st_size > 16 * 1024 * 1024
    call, body, eligible, trace = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and eligible
    assert trace.of("HARNESS_NOT_PUBLISHED")[0]["harness_reason"] == "spy"       # it got as far as `run`


def padded_png(size):
    """A valid PNG of `size` bytes: a private ancillary chunk after IHDR holds the padding (every reader skips it)."""
    base = files.png(3)
    pad = size - len(base) - 12
    chunk = b"prVt"
    body = (struct.pack(">I", pad) + chunk + b"\x00" * pad + struct.pack(">I", zlib.crc32(chunk + b"\x00" * pad)))
    return base[:33] + body + base[33:]


def test_an_image_source_of_20_mb_is_checked_with_the_readers_limit_and_described(tmp_path, monkeypatch, harness_roles,
                                                                                  stub_page_job):
    data = padded_png(20 * 1024 * 1024)
    assert 16 * 1024 * 1024 < len(data) <= MAX_SOURCE_BYTES
    row, markdown = image_base(tmp_path, monkeypatch, data)
    call, body, eligible, trace = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and READING in "".join(eligible_text(body, eligible))
    assert trace.of("HARNESS_NOT_PUBLISHED")[0]["harness_reason"] == "spy"


# --- a Docling base is told from an earlier reader's by what the converter stores ---------------------------------------------

def earlier(kind, provenance):
    """The provenance an earlier reader stored for the kind: no comparison receipt and no unit."""
    spans = provenance.get("spans", [])
    if kind in ("html", "csv", "image"):
        return {"reader": "pandoc_local_document", "epoch": EPOCH, "note_sha256": provenance["note_sha256"],
                "outcomes": [], "spans": spans}
    return {"reader": "docling", "epoch": EPOCH, "note_sha256": provenance["note_sha256"], "readings": []}


@pytest.mark.parametrize("kind", ["csv", "html", "image", "pdf"])
def test_an_earlier_readers_base_for_each_docling_kind_ends_skipped_with_no_request(tmp_path, monkeypatch, harness_roles,
                                                                                    stub_page_job, kind):
    row, _ = BUILDERS[kind](tmp_path, monkeypatch)
    row["provenance"] = json.dumps(earlier(kind, json.loads(row["provenance"])))
    calls = spy_run(monkeypatch)
    trace = Trace()
    result = door_steps._describe_harness(row, harness_roles, trace, 10**12, None, "synthetic", str(tmp_path / "instance"))
    assert (result.outcome, result.reason) == ("skipped", "section_map_unavailable") and not calls
    assert trace.of("HARNESS_NOT_PUBLISHED")[0]["harness_reason"] == "earlier_base"


def test_a_csv_provenance_that_names_a_reader_or_lacks_its_receipt_is_not_a_docling_base():
    live = {"epoch": 1, "unit": "u", "note_sha256": "0" * 64, "spans": [], "comparison_receipt_sha256": "1" * 64}
    assert door_steps._has_docling_receipt("csv", live)
    assert door_steps._has_docling_receipt("csv", live | {"reader": cmp.READER})
    assert not door_steps._has_docling_receipt("csv", live | {"reader": "csv-rfc4180/1"})
    assert not door_steps._has_docling_receipt("csv", {k: v for k, v in live.items() if k != "comparison_receipt_sha256"})
    office_form = live | {"reader": cmp.READER, "readings": 0}
    assert door_steps._has_docling_receipt("docx", office_form) and door_steps._has_docling_receipt("image", office_form)
    assert not door_steps._has_docling_receipt("html", office_form | {"reader": "pandoc_local_document"})
    assert not door_steps._has_docling_receipt("pdf", {k: v for k, v in office_form.items() if k != "unit"})


# --- AC-69: published through the real `run`, read by every reader -----------------------------------------------------------

def graph_note_module():
    """The graph's `note.py`, imported from the graph app beside this module or from `KOS_GRAPH_SRC` (stdlib only)."""
    folder = os.environ.get("KOS_GRAPH_SRC") or str(HERE.parents[1] / "graph" / "src")
    if not (Path(folder) / "kos_graph" / "extraction" / "note.py").is_file():
        return None
    sys.path.insert(0, folder)
    try:
        for name in [n for n in sys.modules if n == "kos_graph" or n.startswith("kos_graph.")]:
            del sys.modules[name]
        return importlib.import_module("kos_graph.extraction.note")
    finally:
        sys.path.remove(folder)


DRAFTS = {   # the quotes lie in the eligible text of each base
    "text": ("The pilot boat is repaired", "the yard invoice was paid"),
    "docx": ("First paragraph.", "Second paragraph."),
    "image": ("HARBOUR OFFICE", READING),
    "html": ("Harbour lanterns.", "Lit at dusk."),
    "csv": ("| 2 | Apples | 3 |", "| 3 | Pears | 5 |"),
    "pdf": ("Lamps on the quay.", "Reading of the picture."),
    "media": ("Lamps are lit at dusk", "The ferry leaves at nine"),
}


def docx_base(tmp_path, monkeypatch):
    from test_harness_amendment10 import docx_items, stored
    data = files.docx(["First paragraph.", "Second paragraph."], pictures=[files.png(1)])
    row, markdown, _ = stored(tmp_path, monkeypatch, "docx", data, docx_items())
    return row, markdown


BUILDERS["docx"] = docx_base




def publish(kind, tmp_path, monkeypatch, roles):
    """The real `run` (the passes route) over the stored base with a scripted draft and an unchanged review."""
    row, markdown = BUILDERS[kind](tmp_path, monkeypatch)
    body = split_note(markdown)[1]
    doc, summary = DRAFTS[kind]
    answers = [{"fields": {"doc_type": {"value": "document", "evidence": [doc]},
                           "summary": {"value": "A short note about the harbour.", "evidence": [summary]}}},
               {"fields": {}, "changed": False}]
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "2.00")
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    monkeypatch.setattr(harness_enrich, "generate", lambda **kw: answers.pop(0))
    trace = Trace()
    instance = tmp_path / "instance"
    instance.mkdir(exist_ok=True)
    result = door_steps._describe_harness(row, roles, trace, 10**12, None, "synthetic", str(instance))
    return row, body, result, trace


ALL_KINDS = ["text", "docx", "image", "html", "csv", "pdf", "media"]


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_each_published_note_is_read_by_both_reader_copies_and_recovers_the_stored_body(
        tmp_path, monkeypatch, harness_roles, stub_page_job, kind):
    row, body, result, trace = publish(kind, tmp_path, monkeypatch, harness_roles)
    assert (result.outcome, result.reason) == ("done", "described"), trace.events[-3:]
    markdown = result.note["markdown"]
    [verified] = trace.of("HARNESS_HANDOFF_VERIFIED")
    assert verified["kind"] == row["kind"] if kind != "docx" else verified["kind"] == "docx"
    assert verified["reader"] == {"text": "text", "media": "whisper"}.get(kind, "docling")
    assert verified["source_bytes"] == len(body.encode())
    first = harness_note_reader.read_note(markdown.encode())
    second = reader_copy.read_note(markdown.encode())
    assert first["source"] == second["source"] == body.encode()                  # the recovered source is the stored body
    assert first["header"] == second["header"] and first["fragments"] == second["fragments"]
    header = first["header"]
    assert header["enrich_format_version"] == 1 and header["kind"] == row["kind"]
    assert not {"speech_timeline_version", "transcript_sha256", "timeline_sha256"} & set(header)


def test_a_described_recording_is_described_again_from_the_transcript_its_conversion_left(
        tmp_path, monkeypatch, harness_roles, stub_page_job):
    """A start of the description alone keeps the described note (SPEC-011): what is described is the text under it, not that note."""
    row, body, result, _ = publish("media", tmp_path, monkeypatch, harness_roles)
    described = result.note
    assert split_note(described["markdown"])[1] != body

    def again(markdown):
        note = door_steps._note(markdown)
        monkeypatch.setitem(BUILDERS, "media", lambda *_: ({**row, "note": json.dumps(note), "note_sha256": note["sha256"]}, markdown))
        return publish("media", tmp_path, monkeypatch, harness_roles)[2]

    second = again(described["markdown"])
    assert (second.outcome, second.reason, second.note) == ("done", "described", described)
    # A text that is not the one the conversion left is not described.
    third = again(described["markdown"].replace("The ferry leaves", "The ferry waits"))
    assert (third.outcome, third.reason, third.note) == ("failed", "section_map_invalid", None)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_each_published_note_is_read_by_the_graphs_harness_reader(tmp_path, monkeypatch, harness_roles, stub_page_job, kind):
    note = graph_note_module()
    if note is None:
        pytest.skip("the graph app is not beside this module and KOS_GRAPH_SRC is not set")
    monkeypatch.setattr(note, "readers_dir", lambda: SCENARIOS)
    note._MODULE.clear()
    row, body, result, trace = publish(kind, tmp_path, monkeypatch, harness_roles)
    assert result.outcome == "done", trace.events[-3:]
    markdown = result.note["markdown"].encode()
    assert not note._is_speech(markdown)                                         # never taken for a speech note
    read = note.read_note_bytes(markdown)                                        # `_harness_note` through the dispatch
    assert read.source == body.encode() and read.doc_type == "document"
    assert read.eligible and any(DRAFTS[kind][0] in text for text in [read.source.decode()])
    note._MODULE.clear()


@pytest.mark.parametrize("kind", ["html", "pdf"])
def test_an_html_and_a_pdf_note_keep_their_item_map_and_bind_fragment_metadata(tmp_path, monkeypatch, harness_roles,
                                                                                stub_page_job, kind):
    row, body, result, trace = publish(kind, tmp_path, monkeypatch, harness_roles)
    assert result.outcome == "done" and result.harness_item_map is not None
    markdown = result.note["markdown"].encode()
    note, accepted = fragment_metadata.prepare_accepted_harness_description(
        markdown, row["sha256"], read_note=harness_note_reader.read_note, item_map=result.harness_item_map)
    assert accepted is not None


@pytest.mark.parametrize("kind", ["text", "docx", "image", "csv", "media"])
def test_the_other_kinds_hand_no_item_map(tmp_path, monkeypatch, harness_roles, stub_page_job, kind):
    row, body, result, trace = publish(kind, tmp_path, monkeypatch, harness_roles)
    assert result.outcome == "done" and result.harness_item_map is None


# --- amendment 10 corrected after its live check (2026-12-08): AC-67's added cases ---------------------------------------------



def claim_draft(doc_quote, summary_quote):
    return {"fragment_starts": [0], "fields": {
        "doc_type": {"value": "note", "evidence": [doc_quote]},
        "summary": {"value": "A short note about the harbour.", "evidence": [summary_quote]}}}




def scanned_pdf(tmp_path, monkeypatch, roles):
    """Two scanned pages. Page 1: a full-page scan, with Docling's OCR of the same line the page job reads. Page 2: a
    picture and a text item inside it (its `location.picture` is the picture's id)."""
    folder = receipts(tmp_path)
    box = {"l": 0, "t": 0, "r": 595, "b": 842, "coord_origin": "TOPLEFT"}
    small = {"l": 50, "t": 40, "r": 300, "b": 60, "coord_origin": "TOPLEFT"}
    png = base64.b64encode(files.png(1)).decode()
    items = [{"id": "full-page-scan:1", "kind": "picture", "text": "Full-page scan", "image": png, "supplement": True,
              "location": {"page": 1, "bbox": box, "supplement": "full-page-scan"}},
             {"id": "#/texts/0", "kind": "paragraph", "text": "Quay reading 1.", "location": {"page": 1, "bbox": small}},
             {"id": "#/pictures/0", "kind": "picture", "text": "", "image": png,
              "location": {"page": 2, "bbox": box}},
             {"id": "#/texts/1", "kind": "paragraph", "text": "Harbour sign.",
              "location": {"page": 2, "bbox": small, "picture": "#/pictures/0"}}]

    def worker(trial, kind, source, **_options):
        return {"items": json.loads(json.dumps(items)), "chunks": [[item["id"] for item in items]],
                "versions": VERSIONS, "metrics": {"transport_sha256": hashlib.sha256(source).hexdigest()}}

    monkeypatch.setattr(cmp, "read_worker", worker)
    path, digest = written(tmp_path, "scan.pdf", measure.build_pdf(2, scanned=(1, 2)))
    trial = cmp.Trial(folder, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, path, "pdf", digest, EPOCH, UNIT, roles, quiet)
    return row_of("pdf", path, digest, markdown, provenance), markdown


@pytest.fixture
def numbered_readings(monkeypatch):
    from memory_os import visual_input

    monkeypatch.setattr(visual_input, "read_visual", lambda unit, ordinal, *a, **k: visual_input.VisualReading(
        text=f"Quay reading {ordinal}.", claims=[], credits=[]))
    monkeypatch.setattr(visual_input.VisualSession, "admit", lambda self, *a, **k: None, raising=False)




def test_the_same_scanned_pages_without_a_reading_keep_the_ocr_eligible(tmp_path, monkeypatch, harness_roles):
    row, markdown = scanned_pdf(tmp_path, monkeypatch, ModelRoles())
    report = json.loads(next((tmp_path / "receipts").glob("*.json")).read_text())
    assert not [slot for slot in report["office"]["slots"] if slot.get("outcome") == "read"]
    call, body, eligible, _ = reached(row, harness_roles, monkeypatch, tmp_path)
    joined = "".join(eligible_text(body, eligible))
    assert "Quay reading 1." in joined and "Harbour sign." in joined


def report_of(items, **extra):
    return {"kind": "image", "items": items, **extra}


def item_at(source, text, kind="paragraph", **location):
    start = source.index(text.encode())
    return {"id": location.pop("id"), "kind": kind, "start_byte": start, "end_byte": start + len(text.encode()),
            "location": location}


def eligible_of(source, report):
    spans = harness_structured.source_spans(source, report)
    assert spans[0]["start_byte"] == 0 and spans[-1]["end_byte"] == len(source)
    assert all(a["end_byte"] == b["start_byte"] for a, b in zip(spans, spans[1:]))
    assert all(not (a["eligible"] and b["eligible"]) for a, b in zip(spans, spans[1:]))     # merged
    return [source[s["start_byte"]:s["end_byte"]].decode() for s in spans if s["eligible"]]


IMAGE_BODY = (b"## Picture 1\n\nHARBOUR OFFICE\n\nVisual transcription (picture 1)\n\nHARBOUR OFFICE read\n\n"
              b"Visual description (picture 1)\n\nA sign above a door.\n")


def image_items(source, modes):
    items = [item_at(source, "## Picture 1", id="picture-1/heading", picture=1, origin="generated"),
             item_at(source, "HARBOUR OFFICE", id="picture-1/#/texts/0", picture=1, docling_ref="#/texts/0", origin="ocr")]
    if "scan" in modes:
        items += [item_at(source, "Visual transcription (picture 1)", id="picture-1/scan-label", picture=1, origin="generated"),
                  item_at(source, "HARBOUR OFFICE read", id="picture-1/scan", picture=1, origin="page_model", mode="scan")]
    if "describe" in modes:
        items += [item_at(source, "Visual description (picture 1)", id="picture-1/describe-label", picture=1, origin="generated"),
                  item_at(source, "A sign above a door.", id="picture-1/describe", picture=1, origin="page_model",
                          mode="describe")]
    return items


def test_an_image_ocr_is_masked_only_beside_a_scan_reading():
    scan = eligible_of(IMAGE_BODY, report_of(image_items(IMAGE_BODY, ["scan", "describe"])))
    assert "HARBOUR OFFICE" not in "".join(scan).replace("HARBOUR OFFICE read", "")        # the OCR line only
    assert any("HARBOUR OFFICE read" in text for text in scan) and any("Picture 1" in t for t in scan)
    described = eligible_of(IMAGE_BODY, report_of(image_items(IMAGE_BODY, ["describe"])))
    assert any("HARBOUR OFFICE" in text for text in described)                  # a description is not verbatim
    none = eligible_of(IMAGE_BODY, report_of(image_items(IMAGE_BODY, [])))
    assert any("HARBOUR OFFICE" in text for text in none)


def test_a_pdf_item_that_the_receipt_does_not_attribute_stays_eligible():
    body = b"![Picture](a.assets/b.png)\n\nQuay reading 1.\n\nOther text.\n\nInside.\n"
    picture = item_at(body, "![Picture](a.assets/b.png)\n\nQuay reading 1.", kind="picture",
                      id="#/pictures/0", page=1, picture=1)
    other = item_at(body, "Other text.", id="#/texts/0", page=2)
    inside = item_at(body, "Inside.", id="#/texts/1", page=3, picture="#/pictures/9")      # a picture with no reading
    report = {"kind": "pdf", "items": [picture, other, inside], "office": {"slots": [{"picture": 1, "outcome": "read"}]}}
    joined = "".join(eligible_of(body, report))
    assert "Other text." in joined and "Inside." in joined and "Quay reading 1." in joined and "![" not in joined
    inside["location"]["picture"] = "#/pictures/0"
    assert "Inside." not in "".join(eligible_of(body, report))                     # now it is inside a read picture


def test_whitespace_between_items_and_the_tail_is_eligible_and_content_is_not_touched():
    body = b"One.\n\nTwo.\n\n![P](x/y.png)\nReading.\n\n  \n"
    items = [item_at(body, "One.", id="a"), item_at(body, "Two.", id="b"),
             item_at(body, "![P](x/y.png)\nReading.", kind="picture", id="c")]
    texts = eligible_of(body, {"kind": "docx", "items": items})
    assert texts == ["One.\n\nTwo.\n\n", "\nReading.\n\n  \n"]
    spans = [{"start_byte": 0, "end_byte": 4, "eligible": True}, {"start_byte": 4, "end_byte": 6, "eligible": False},
             {"start_byte": 6, "end_byte": 10, "eligible": True}]
    assert harness_structured._whitespace_eligible(b"One.\n\nTwo.", spans) == [
        {"start_byte": 0, "end_byte": 10, "eligible": True}]
    assert harness_structured._whitespace_eligible(b"One.XXTwo.", spans)[1]["eligible"] is False




def refused(epoch):
    return [facts for name, facts in epoch.events if name == "HARNESS_QUOTE_REFUSED"]




