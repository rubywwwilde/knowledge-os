"""T-326 (SPEC-081 amendment 10): a PDF page with more than one picture that Docling's OCR reads is converted.

The owner's 9-page A4 PDF ended `comparison_worker_failed`. Its first page holds several pictures, and Docling's OCR
renders each one as a crop of the page at scale 3. The window guard charged every crop after the first as a whole
page render at scale 3: about 9.0 million pixels and 36.1 MB against a window balance of about 9.2 million pixels and
35.4 MB. The guard refused, Docling caught the refusal as a failed page, the conversion ended `partial_success`, and
the parent did not read that code because of its underscore, so the log said only `comparison_worker_failed`.

The invented PDFs below are built here. The worker tests run the real local Docling worker (the pinned interpreter
named by `MEMORY_OS_T325_PYTHON` and `MEMORY_OS_T325_TOKENIZER`) and skip without it. No model is called."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import zlib

import pytest

from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office

HERE = Path(__file__).resolve().parent
CHILD = HERE.parent / "src/memory_os/converters/docling_structured_child.py"
PYTHON, TOKENIZER = os.environ.get("MEMORY_OS_T325_PYTHON", ""), os.environ.get("MEMORY_OS_T325_TOKENIZER", "")
needs_worker = pytest.mark.skipif(
    not (PYTHON and TOKENIZER and Path(PYTHON).is_file() and Path(TOKENIZER).is_file() and Path(cmp.SANDBOX).is_file()),
    reason="the pinned Docling interpreter is not configured")
A4 = (595, 842)


def picture(seed):
    """An invented picture, 480 x 320 RGB, flate-compressed: bands and blocks, no text."""
    rows = bytearray()
    for y in range(320):
        for x in range(480):
            rows.extend((((x // 24 + seed) * 37) % 256, ((y // 16 + seed) * 53) % 256, ((x + y) // 40 * 29) % 256))
    return zlib.compress(bytes(rows), 6)


def pdf_with_pictures(pages=4, pictures_on_first=3):
    """An invented A4 PDF. Page 1 holds `pictures_on_first` separate pictures and a line of text; the other pages hold
    text only."""
    width, height = A4
    objects = [None, None, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    names = []
    for index in range(pictures_on_first):
        data = picture(index)
        objects.append(f"<< /Type /XObject /Subtype /Image /Width 480 /Height 320 /ColorSpace /DeviceRGB"
                       f" /BitsPerComponent 8 /Filter /FlateDecode /Length {len(data)} >>\nstream\n".encode()
                       + data + b"\nendstream")
        names.append((f"P{index}", len(objects)))
    xobjects = " ".join(f"/{name} {number} 0 R" for name, number in names)
    kids = []
    for number in range(1, pages + 1):
        lines = [f"BT /F1 11 Tf 50 810 Td (Invented harbour ledger page {number}) Tj ET"]
        if number == 1:
            # Three pictures of about 20% of the page each, stacked with gaps, as separate OCR regions.
            for index, (name, _) in enumerate(names):
                lines.append(f"q 330 0 0 220 130 {560 - index * 260} cm /{name} Do Q")
        else:
            for line in range(30):
                lines.append(f"BT /F1 11 Tf 50 {780 - line * 20} Td (copper meadow lantern {number} {line}) Tj ET")
        content = "\n".join(lines).encode()
        page_id, content_id = len(objects) + 1, len(objects) + 2
        kids.append(f"{page_id} 0 R")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Resources << /Font"
                       f" << /F1 3 0 R >> /XObject << {xobjects} >> >> /Contents {content_id} 0 R >>".encode())
        objects.append(f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream")
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Count {pages} /Kids [{' '.join(kids)}] >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Root 1 0 R /Size {len(objects) + 1} >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(out)


# --- The parent reads every reason the worker can give (no worker needed) ---------------------------------------------

class Ran:
    def __init__(self, code, stderr):
        self.returncode, self.stderr = code, stderr


def failed_worker(monkeypatch, tmp_path, code, stderr):
    python = tmp_path / "python"
    python.write_text("")
    python.chmod(0o755)
    trial = cmp.Trial(tmp_path, python, python, office.MODE, default=True)
    monkeypatch.setattr(cmp.subprocess, "run", lambda *a, **k: Ran(code, stderr))
    with pytest.raises(cmp.ComparisonError) as caught:
        cmp.read_worker(trial, "pdf", b"%PDF-1.4\n", raster_guard={})
    return caught.value.reason


@pytest.mark.skipif(not Path(cmp.SANDBOX).is_file(), reason="the macOS sandbox is not here")
@pytest.mark.parametrize(("code", "stderr", "reason"), [
    (1, b"docling-structured:conversion-partial-success\n", "docling_conversion_partial_success"),
    (1, b"docling-structured:conversion-partial_success\n", "docling_conversion_partial_success"),
    (1, b"docling-structured:pdf-raster-reservation\n", "docling_pdf_raster_reservation"),
    (1, b"noise\ndocling-structured:worker-KeyError\n", "docling_worker_keyerror"),
    (-9, b"", "comparison_worker_signal_9"),
    (-11, b"partial line without a code", "comparison_worker_signal_11"),
    (3, b"no code here\n", "comparison_worker_exit_3"),
])
def test_the_workers_failure_reaches_the_log_as_a_code(monkeypatch, tmp_path, code, stderr, reason):
    found = failed_worker(monkeypatch, tmp_path, code, stderr)
    assert found == reason
    # `docling_reason` (SPEC-090) is a reason code of at most 72 lower-case letters, digits, `_`, `.` and `-`.
    vocabulary = json.loads((HERE / "fixtures/host_vocabulary.json").read_text())
    assert vocabulary["keys"]["docling_reason"] == "reason_code"
    import re

    assert re.fullmatch(vocabulary["forms"]["reason_code"]["pattern"], found)


# --- The worker converts a page with several OCR regions --------------------------------------------------------------

def run_child(data, facts, child=CHILD):
    env = {"PATH": os.defpath, "T325_TOKENIZER": TOKENIZER, "HF_HUB_CACHE": str(Path.home() / ".cache/huggingface/hub"),
           "HF_HUB_OFFLINE": "1", "ORT_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false",
           "T327_RASTER_GUARD": json.dumps(facts, separators=(",", ":"))}
    command = [cmp.SANDBOX, "-p", cmp.NO_NETWORK, PYTHON, "-I", "-B", str(child), "pdf", "local-office"]
    return subprocess.run(command, input=data, capture_output=True, env=env, timeout=600, check=False)


@needs_worker
def test_a_page_with_three_pictures_read_by_ocr_converts_under_the_window_guard(tmp_path):
    data = pdf_with_pictures()
    facts = office.admit(data, "pdf", lambda *a, **k: None).facts
    assert facts["window_pages"] == 3 and facts["windows"] == 2
    trial = cmp.Trial(tmp_path, Path(PYTHON), Path(TOKENIZER), office.MODE, default=True)
    reply = cmp.read_worker(trial, "pdf", data, raster_guard=facts)
    pictures = [item for item in reply["items"] if item["kind"] == "picture" and item["location"].get("page") == 1]
    assert pictures                                   # Docling may split a picture; none is lost to a failed page
    assert {item["location"].get("page") for item in reply["items"]} >= {1, 2, 3, 4}


@needs_worker
def test_a_guard_refusal_inside_docling_is_reported_by_its_own_code(tmp_path):
    """A guard with no room left: the refusal Docling catches as a failed page still names the guard."""
    data = pdf_with_pictures(pages=1)
    facts = office.admit(data, "pdf", lambda *a, **k: None).facts
    tight = dict(facts, pixels=facts["pixel_limit"], raster_bytes=facts["byte_limit"])
    # Every render is covered by the reservation, but the picture crops are charged: with no balance they are refused.
    result = run_child(data, tight)
    assert result.returncode == 1
    assert result.stderr.decode("utf-8", "replace").splitlines()[-1] == "docling-structured:pdf-raster-reservation"


# --- The window account (AC-67): unit tests of `RasterGuard`, no worker needed -----------------------------------------

def raster_guard(balance_px=10_000_000, balance_bytes=40_000_000):
    """The child's `RasterGuard`, loaded from its file: the child imports only the standard library at the top."""
    spec = importlib.util.spec_from_file_location("a10_structured_child", CHILD)
    child = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(child)
    guard = child.RasterGuard({"pixel_limit": balance_px, "pixels": 0,
                               "byte_limit": balance_bytes, "raster_bytes": 0})
    return child, guard


def charged(guard, key, output, whole):
    """What `bounded_render` charges for one render: the uncovered part, at four bytes a pixel."""
    pixels = guard.uncovered(key, output, whole)
    if pixels:
        guard.charge(pixels, 4 * pixels)
    return pixels


def test_a_render_outside_the_current_window_is_charged_in_full():
    child, guard = raster_guard()
    guard.begin_window(range(0, 3))                          # pages 1-3 (0-based 0, 1, 2)
    assert charged(guard, (5, 3), 2_000_000, 9_000_000) == 2_000_000      # page 6: outside, charged whole
    assert charged(guard, (5, 3), 2_000_000, 9_000_000) == 2_000_000      # and again, with no coverage
    assert guard.balance == [10_000_000 - 4_000_000, 40_000_000 - 16_000_000]
    assert charged(guard, (0, 3), 2_000_000, 9_000_000) == 0              # page 1: inside, covered
    guard.end_window()
    assert guard.balance == [10_000_000, 40_000_000]                      # the window's charges are refunded
    with pytest.raises(child.WorkerError, match="pdf-raster-reservation"):
        guard.begin_window(range(0, 3))
        charged(guard, (7, 1), 10_000_001, 20_000_000)                    # outside and over the balance
    assert str(guard.error) == "pdf-raster-reservation"


def test_crops_past_one_whole_page_output_are_charged_only_the_excess():
    child, guard = raster_guard(100_000_000, 400_000_000)
    guard.begin_window(range(0, 3))
    whole = 9_000_000
    assert charged(guard, (0, 3), 4_000_000, whole) == 0                  # 4.0 of 9.0 million: covered
    assert charged(guard, (0, 3), 4_000_000, whole) == 0                  # 8.0: covered
    assert charged(guard, (0, 3), 3_000_000, whole) == 2_000_000          # 11.0: only the 2.0 past the page
    assert charged(guard, (0, 3), 1_500_000, whole) == 1_500_000          # past the page: the whole crop
    assert charged(guard, (0, 2), 3_000_000, 4_000_000) == 0              # another scale has its own cover
    assert charged(guard, (1, 3), whole, whole) == 0                      # a whole-page render of another page
    assert charged(guard, (1, 3), whole, whole) == whole                  # a repeated whole page: charged in full
    spent = 2_000_000 + 1_500_000 + whole
    assert guard.balance == [100_000_000 - spent, 400_000_000 - 4 * spent] and guard.error is None
