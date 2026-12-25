"""Part 9's measurement (SPEC-081 amendment 10): the PDF worker's memory by page count.

Run by hand, never collected by the test suite. Local Docling only: no model, no network.

    MEMORY_OS_T325_PYTHON=<pinned Docling interpreter> \
    MEMORY_OS_T325_TOKENIZER=<tokenizer.json> \
    uv run --locked python tests/measure/docling_pdf_memory.py

The module's own interpreter runs the parent (it builds the PDFs and takes the guard facts from
the module's `pdf_geometry`); the pinned Docling interpreter runs each worker.

The paths come from the environment or from `--python` and `--tokenizer`; none is written into
a file of the module. The figures go to standard output.

For each run the script starts the worker's own code (`docling_structured_child.py`) in the
Docling interpreter, with `T327_RASTER_GUARD` sized to admit the file, hooks the page render,
and reports:
- the peak resident memory of the worker process (`ru_maxrss`, in bytes);
- the largest number of distinct pages that hold a live rendered image at any moment;
- the number of scan assets returned, and the wall time.
"""

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

CHILD = Path(__file__).resolve().parents[2] / "src/memory_os/converters/docling_structured_child.py"
A4 = (595, 842)
PEAK_8_LIMIT = 2733 * 1024**2
PEAK_LIMIT = 4096 * 1024**2
TIME_LIMIT_128 = 120
RUN_LIMIT = 1200

WORDS = ("ledger harbor orchard lantern meadow copper violet quarry timber anchor "
         "pillow saddle thistle velvet willow zephyr breeze cobalt dolphin ember").split()


def figure():
    """An invented picture: a photo-like scene with shapes, as raw RGB, flate-compressed."""
    from PIL import Image, ImageDraw, ImageFilter

    image = Image.new("RGB", (480, 320))
    draw = ImageDraw.Draw(image)
    for y in range(320):
        draw.line([(0, y), (480, y)], fill=(40 + y // 3, 90 + y // 4, 200 - y // 3))
    draw.ellipse([330, 30, 410, 110], fill=(250, 220, 90))
    draw.polygon([(0, 320), (120, 140), (240, 320)], fill=(70, 110, 60))
    draw.polygon([(160, 320), (320, 110), (480, 320)], fill=(95, 85, 70))
    draw.rectangle([60, 250, 140, 300], fill=(180, 60, 50))
    image = image.filter(ImageFilter.GaussianBlur(1.2))
    return zlib.compress(image.tobytes(), 6)


def build_pdf(pages, scanned=(), pictures=()):
    """An invented A4 PDF: text pages, and image-only pages at the 1-based numbers in `scanned`."""
    objects = [None, None,
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    width, height = A4
    rows = bytearray()
    for y in range(height):
        band = 255 if (y // 14) % 2 else 40 + (y * 7) % 90
        rows.extend(bytes([band if (x // 9 + y // 14) % 3 else 255 for x in range(width)]))
    image = zlib.compress(bytes(rows), 6)
    objects.append(
        f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace /DeviceGray"
        f" /BitsPerComponent 8 /Filter /FlateDecode /Length {len(image)} >>\nstream\n".encode()
        + image + b"\nendstream")
    picture = figure()
    picture_object = len(objects) + 1
    objects.append(
        f"<< /Type /XObject /Subtype /Image /Width 480 /Height 320 /ColorSpace /DeviceRGB"
        f" /BitsPerComponent 8 /Filter /FlateDecode /Length {len(picture)} >>\nstream\n".encode()
        + picture + b"\nendstream")
    kids = []
    for number in range(1, pages + 1):
        if number in scanned:
            content = f"q {width} 0 0 {height} 0 0 cm /Im Do Q".encode()
        else:
            lines = []
            if number in pictures:
                lines.append("q 300 0 0 200 150 560 cm /Pic Do Q")
            for line in range(46 if number not in pictures else 30):
                text = " ".join(WORDS[(number * 7 + line * 3 + k) % len(WORDS)] for k in range(9))
                top = 520 if number in pictures else 800
                lines.append(f"BT /F1 11 Tf 50 {top - line * 16} Td ({text} {number}) Tj ET")
            content = "\n".join(lines).encode()
        content_id = len(objects) + 2
        page_id = len(objects) + 1
        kids.append(f"{page_id} 0 R")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}]"
            f" /Resources << /Font << /F1 3 0 R >> /XObject << /Im 4 0 R /Pic {picture_object} 0 R >> >>"
            f" /Contents {content_id} 0 R >>".encode())
        objects.append(f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream")
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Count {pages} /Kids [{' '.join(kids)}] >>".encode()
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        data.extend(f"{offset:010d} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Root 1 0 R /Size {len(objects) + 1} >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(data)


def admitting_guard(pages, window):
    """Facts that admit the run, with the window size of the run (128 means one pass)."""
    width, height = A4
    sizes = [{"scale": s, "output": [math.ceil(width * s), math.ceil(height * s)]} for s in (1, 2, 3)]
    record = {"width": width, "height": height, "scales": sizes}
    return {"pages": [record] * pages, "pixels": 0, "raster_bytes": 0, "window_pages": window,
            "pixel_limit": 10**13, "byte_limit": 10**15}


def run_worker(arguments):
    """Runs inside the Docling interpreter. Writes one JSON object to `arguments.result`."""
    import importlib.util
    import resource
    import threading
    import weakref
    from collections import defaultdict

    spec = importlib.util.spec_from_file_location("docling_structured_child", arguments.child)
    child = importlib.util.module_from_spec(spec)
    sys.modules["docling_structured_child"] = child
    spec.loader.exec_module(child)
    source = Path(arguments.pdf).read_bytes()
    facts = json.loads(Path(arguments.guard).read_text())
    os.environ["T327_RASTER_GUARD"] = json.dumps(facts)
    window = facts["window_pages"]
    child.guard_pdf_rasters()
    from docling.backend.docling_parse_backend import DoclingParsePageBackend

    inner = DoclingParsePageBackend.get_page_image
    live = defaultdict(int)
    state = {"peak": 0, "renders": 0}
    ranges = []
    outside = []
    lock = threading.Lock()

    def release(ordinal):
        with lock:
            live[ordinal] -= 1

    def counted(page, scale=1, cropbox=None):
        image = inner(page, scale, cropbox)
        ordinal = page._page_no
        with lock:
            live[ordinal] += 1
            state["renders"] += 1
            state["peak"] = max(state["peak"], sum(1 for count in live.values() if count > 0))
        weakref.finalize(image, release, ordinal)
        return image

    DoclingParsePageBackend.get_page_image = counted
    convert = child.convert_document

    def watched(converter, kind, data, page_range=None):
        result = convert(converter, kind, data, page_range)
        first, last = page_range or (1, arguments.pages)
        ranges.append([first, last])
        numbers = {page.page_no for page in result.pages} | set(result.document.pages)
        outside.extend(sorted(n for n in numbers if not first <= n <= last))
        return result

    child.convert_document = watched
    series = []
    try:
        import psutil
    except ImportError:
        sys.exit("psutil is not importable in the worker interpreter")
    process = psutil.Process()
    child.WINDOW_END = lambda index, first, last: series.append(process.memory_info().rss)
    started = time.monotonic()
    reply = child.extract("pdf", source)
    elapsed = time.monotonic() - started
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform != "darwin":
        peak *= 1024
    items = reply["items"]
    ids = [item["id"] for item in items]
    crops = sorted(item["location"].get("page") for item in items
                   if item["kind"] == "picture" and item.get("image")
                   and item["location"].get("supplement") != "full-page-scan")
    scans = sorted(item["location"]["page"] for item in items
                   if item["location"].get("supplement") == "full-page-scan" and item.get("image"))
    Path(arguments.result).write_text(json.dumps({
        "window_pages": window, "windows": ranges, "maxrss_bytes": peak,
        "live_pages_peak": state["peak"], "renders": state["renders"],
        "picture_crop_pages": crops, "scan_asset_pages": scans, "seconds": round(elapsed, 1),
        "items": len(items), "chunks": len(reply["chunks"]), "unique_ids": len(set(ids)) == len(ids),
        "pages_outside_window": outside,
        "rss_series": series,
        "losses": sorted({loss["reason"] for loss in reply["metrics"]["losses"]}),
    }))


def parent(arguments):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from memory_os.converters.docling_office_trial import pdf_geometry

    python = arguments.python or os.environ.get("MEMORY_OS_T325_PYTHON", "")
    tokenizer = arguments.tokenizer or os.environ.get("MEMORY_OS_T325_TOKENIZER", "")
    if not Path(python).is_file() or not Path(tokenizer).is_file():
        sys.exit("give --python and --tokenizer, or MEMORY_OS_T325_PYTHON and MEMORY_OS_T325_TOKENIZER")
    boundary = dict(scanned=(6, 7), pictures=(3, 4))
    plan = [("windows", 8, {}), ("windows", 32, {}), ("windows", 128, {}),
            ("windows", 9, boundary), ("onepass", 9, boundary)]
    results = []
    with tempfile.TemporaryDirectory(prefix="t326-measure-") as directory:
        for variant, pages, extra in plan:
            pdf = Path(directory) / f"{variant}-{pages}.pdf"
            pdf.write_bytes(build_pdf(pages, **extra))
            facts = pdf_geometry(pdf.read_bytes())
            if variant == "onepass":
                facts = admitting_guard(pages, 128)
            guard = Path(directory) / f"{variant}-{pages}.guard.json"
            guard.write_text(json.dumps(facts))
            result = Path(directory) / f"{variant}-{pages}.json"
            env = {
                "PATH": os.defpath,
                "T325_TOKENIZER": tokenizer,
                "HF_HUB_CACHE": os.environ.get("HF_HUB_CACHE", str(Path.home() / ".cache/huggingface/hub")),
                "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1",
                "ORT_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1", "TOKENIZERS_PARALLELISM": "false",
            }
            command = [python, "-I", "-B", str(Path(__file__).resolve()), "--run", "--pdf", str(pdf),
                       "--pages", str(pages), "--guard", str(guard), "--result", str(result),
                       "--child", str(arguments.child)]
            started = time.monotonic()
            row = {"variant": variant, "pages": pages, "reservation_pixels": facts.get("pixels"),
                   "reservation_bytes": facts.get("raster_bytes")}
            try:
                done = subprocess.run(command, env=env, timeout=RUN_LIMIT, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.PIPE, check=False)
                if done.returncode or not result.is_file():
                    row["failed"] = done.stderr.decode("utf-8", "replace")[-400:]
                else:
                    row.update(json.loads(result.read_text()))
            except subprocess.TimeoutExpired:
                row["failed"] = f"no finish within {RUN_LIMIT} s"
            row["wall_seconds"] = round(time.monotonic() - started, 1)
            results.append(row)
            print(json.dumps(row), flush=True)
    print()
    print(f"{'variant':8} {'pages':>5} {'W':>2} {'peak MiB':>9} {'live':>5} {'crops':>11} {'scans':>9} {'sec':>7}")
    for row in results:
        mib = f"{row['maxrss_bytes'] / 1024**2:9.0f}" if "maxrss_bytes" in row else "   failed"
        print(f"{row['variant']:8} {row['pages']:5} {row.get('window_pages', '-'):>2} {mib} "
              f"{row.get('live_pages_peak', '-'):>5} {str(row.get('picture_crop_pages', '-')):>11} "
              f"{str(row.get('scan_asset_pages', '-')):>9} {row['wall_seconds']:7}")
    verdict(results)


def median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def quartile(values, share):
    ordered = sorted(values)
    position = share * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def trend(series, problems):
    """The steady trend on 128 pages, recorded only: r_k is the resident size after window k, k from 1."""
    mib = [value / 1024**2 for value in series]
    print("resident size after each window, MiB: " + " ".join(f"{value:.0f}" for value in mib))
    if len(series) != 43:
        problems.append(f"the 128-page run read {len(series)} windows, not 43")
        return
    steady = series[4:43]
    early, late = median(series[4:14]), median(series[33:43])
    slopes = [(series[j] - series[i]) / (j - i)
              for i in range(4, 43) for j in range(i + 1, 43)]
    slope = median(slopes)
    print(f"r_5..r_43: IQR {(quartile(steady, 0.75) - quartile(steady, 0.25)) / 1024**2:.0f} MiB "
          f"(Q1 {quartile(steady, 0.25) / 1024**2:.0f}, Q3 {quartile(steady, 0.75) / 1024**2:.0f})")
    print(f"median r_34..r_43 {late / 1024**2:.0f} MiB, median r_5..r_14 {early / 1024**2:.0f} MiB, "
          f"rise {(late - early) / 1024**2:.0f} MiB (recorded only)")
    print(f"Theil-Sen slope {slope / 1024**2:.2f} MiB a window (recorded only)")
    # Recorded, not judged (SPEC-081 amendment 10, part 9 gate, final form): the hard conditions are the
    # absolute peak and live pages <= W.


def verdict(results):
    by = {(row["variant"], row["pages"]): row for row in results}
    windows = [row for row in results if row["variant"] == "windows"]
    problems = []
    if any("failed" in row for row in results):
        problems.append("a run did not finish")
    for row in windows:
        if row.get("live_pages_peak", 0) > row.get("window_pages", 0):
            problems.append(f"{row['pages']} pages: live pages {row['live_pages_peak']} exceed W")
        if not row.get("unique_ids", False):
            problems.append(f"{row['pages']} pages: item IDs are not unique")
        if row.get("pages_outside_window"):
            problems.append(f"{row['pages']} pages: pages outside their window")
    low, high = by.get(("windows", 8)), by.get(("windows", 128))
    if low and high and "maxrss_bytes" in low and "maxrss_bytes" in high:
        growth = high["maxrss_bytes"] - low["maxrss_bytes"]
        print(f"growth from 8 to 128 pages: {growth / 1024**2:.0f} MiB (recorded, no bound)")
        if low["maxrss_bytes"] > PEAK_8_LIMIT:
            problems.append("peak of 8 pages over 2733 MiB")
    for pages in (32, 128):
        row = by.get(("windows", pages))
        if row and row.get("maxrss_bytes", 0) > PEAK_LIMIT:
            problems.append(f"peak of {pages} pages over 4096 MiB")
    if high and "rss_series" in high:
        trend(high["rss_series"], problems)
    timed_out = bool(high and high["wall_seconds"] > TIME_LIMIT_128)
    if high:
        print(f"128 pages: {high['wall_seconds']} s (limit {TIME_LIMIT_128})")
    boundary, one = by.get(("windows", 9)), by.get(("onepass", 9))
    if boundary and one:
        for key, expected in (("picture_crop_pages", [3, 4]), ("scan_asset_pages", [6, 7])):
            if boundary.get(key) != expected or one.get(key) != expected:
                problems.append(f"9 pages: {key} windows {boundary.get(key)}, one pass {one.get(key)}")
    if problems:
        print("GATE FAIL: " + "; ".join(problems))
    elif timed_out:
        print("GATE FAIL (time only): the 128-page run took longer than 120 s")
    else:
        print("GATE PASS")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--run", action="store_true")
    cli.add_argument("--python")
    cli.add_argument("--tokenizer")
    cli.add_argument("--child", default=str(CHILD))
    cli.add_argument("--pdf")
    cli.add_argument("--pages", type=int)
    cli.add_argument("--guard")
    cli.add_argument("--result")
    arguments = cli.parse_args()
    run_worker(arguments) if arguments.run else parent(arguments)


if __name__ == "__main__":
    main()
