"""AC-13 of SPEC-115: a local run of the BUILT worker (`src/memory_os/converters/granite_child.py`) over the part 8 set.

No paid call, no network: the worker runs under `/usr/bin/sandbox-exec` with the network denied, as the service runs
it. Run it with the pipeline's own interpreter (it needs pypdfium2 and the service package) and `-I`:

    MEMORY_OS_GRANITE_PYTHON=... MEMORY_OS_GRANITE_WEIGHTS=... \\
      uv run --locked python -I scripts/run_built_worker.py OUT.json WARM ITEM... [--refs DIR]

argv: `OUT.json`, then `WARM` (one input read first and not recorded, as the measurement did), then the items.
An item is `key=path[#page][@frame]`:
  - a PDF with `#page` (from 1) is rendered at page scale 2 (144 dpi) with PDFium, as the Docling worker renders a
    scan, and sent as a PNG;
  - a picture is sent as a PNG at its own pixels; with `@frame` it is first made the image route's frame by the
    route's own `normalize_picture` (the longer edge bounded to 2048), and that PNG is sent.
Each PNG goes with its SHA-256. `--refs DIR` reads `DIR/<stem>.txt` for a reference of the item's file (a picture or
a one-page PDF), `DIR/<stem>-p<N>.txt` for a page of a longer one, and scores the word recall (multiset, as the
measurement's `score.py`).

The worker's peak memory footprint comes from `/usr/bin/time -l`; the logs of the run (`<OUT>.time`, `<OUT>.err`) are
kept beside the output. The output holds, per item, the size, `scaled`, the outcome, the tokens, the seconds and the
recall, and the pass line for AC-13: the photo reads in full in both forms and the footprint is at most 4.5 GB
(decimal).
"""

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SANDBOX = "/usr/bin/sandbox-exec"
NO_NETWORK = "(version 1) (allow default) (deny network*)"
FOOTPRINT_LIMIT = 4_500_000_000
WORD = re.compile(r"\w+(?:[.@-]\w+)*")


def png_of_page(path, page):
    import pypdfium2

    document = pypdfium2.PdfDocument(path)
    try:
        image = document[page - 1].render(scale=2).to_pil().convert("RGB")
    finally:
        document.close()
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def png_of_picture(path, frame):
    data = Path(path).read_bytes()
    if frame:
        from memory_os import visual_input

        normalized = visual_input.normalize_picture(data)
        if not isinstance(normalized, visual_input.NormalizedPicture):
            raise SystemExit(f"run_built_worker: {path.name} is refused by normalize_picture")
        return normalized.data
    from PIL import Image

    out = io.BytesIO()
    with Image.open(io.BytesIO(data)) as image:
        image.convert("RGB").save(out, "PNG")
    return out.getvalue()


def load_item(spec):
    key, _, source = spec.partition("=") if "=" in spec else ("warm", "", spec)
    frame = source.endswith("@frame")
    source = source.removesuffix("@frame")
    path, _, page = source.partition("#")
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        return key, path, png_of_page(str(path), int(page or 1)), int(page or 0)
    return key, path, png_of_picture(path, frame), 0


def words(text):
    return WORD.findall(text.lower())


def text_of(items):
    parts = []
    for item in items:
        if item["kind"] == "table":
            parts.extend(cell["text"] for row in item["rows"] for cell in row)
        else:
            parts.append(item["text"])
    return "\n".join(parts)


def reference_of(refs, path, page):
    if refs is None:
        return None
    for name in ((f"{path.stem}-p{page}.txt",) if page else ()) + (f"{path.stem}.txt",):
        if (refs / name).is_file():
            return (refs / name).read_text(encoding="utf-8")
    return None


def recall(reference, text):
    from collections import Counter

    wanted, found = Counter(words(reference)), Counter(words(text))
    return sum((wanted & found).values()), sum(wanted.values())


def footprint(log):
    found = re.search(r"^\s*(\d+)\s+peak memory footprint", log, re.M)
    return int(found.group(1)) if found else None


def main(argv):
    refs = None
    if "--refs" in argv:
        at = argv.index("--refs")
        refs = Path(argv[at + 1])
        argv = argv[:at] + argv[at + 2:]
    out, warm, specs = Path(argv[0]), argv[1], argv[2:]
    python, weights = os.environ["MEMORY_OS_GRANITE_PYTHON"], os.environ["MEMORY_OS_GRANITE_WEIGHTS"]
    from memory_os.converters import granite_child

    loaded = [load_item(spec) for spec in (warm, *specs)]
    request = {"budget_seconds": 1_200, "pages": [
        {"key": f"i{n}", "sha256": hashlib.sha256(data).hexdigest(), "png": base64.b64encode(data).decode()}
        for n, (_, _, data, _) in enumerate(loaded)]}
    env = {"PATH": os.defpath, "GRANITE_WEIGHTS": weights, "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
           "TRANSFORMERS_OFFLINE": "1", "DO_NOT_TRACK": "1", "TOKENIZERS_PARALLELISM": "false"}
    command = ["/usr/bin/time", "-l", SANDBOX, "-p", NO_NETWORK, python, "-I", "-B", granite_child.__file__]
    result = subprocess.run(command, input=json.dumps(request).encode(), capture_output=True, env=env, timeout=1_800)
    log = result.stderr.decode("utf-8", "replace")
    out.with_suffix(".time").write_text(log)
    if result.returncode:
        raise SystemExit(f"run_built_worker: the worker exited {result.returncode}; see {out.with_suffix('.time')}")
    reply = json.loads(result.stdout)
    rows = {}
    for (key, path, data, page), row in list(zip(loaded, reply["pages"]))[1:]:   # the first read is the warm-up
        text = text_of(row["items"]) if row["outcome"] == "read" else ""
        record = {"dimensions": row["dimensions"], "scaled": row["scaled"], "outcome": row["outcome"],
                  "tokens": row["tokens"], "seconds": round(row["duration_ms"] / 1000, 3),
                  "granite_items": len(row["items"])}
        reference = reference_of(refs, path, page)
        if reference is not None:
            record["recall"] = list(recall(reference, text))
        rows[key] = record
    peak = footprint(log)
    summary = {"worker": {"load_ms": reply["load_ms"], "mlx_peak_mib": reply["peak_mib"],
                          "footprint_bytes": peak, "versions": reply["versions"],
                          "manifest_sha256": reply["manifest_sha256"]},
               "pages": rows, "limits": {"footprint_bytes": FOOTPRINT_LIMIT}}
    photo = {key: row for key, row in rows.items() if key.startswith("photo") and "recall" in row}
    summary["ac13"] = {
        "photo_in_full": bool(photo) and all(row["recall"][0] == row["recall"][1] for row in photo.values()),
        "photo_scaled": bool(photo) and all(row["scaled"] == 1 for row in photo.values()),
        "footprint_within_limit": peak is not None and peak <= FOOTPRINT_LIMIT,
    }
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps(summary["ac13"]), flush=True)
    return 0 if all(summary["ac13"].values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
