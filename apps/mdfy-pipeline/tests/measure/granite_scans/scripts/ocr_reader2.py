"""ocr-current for part 8: pdf and picture files, per page text, with the worker's own Docling options (variant current).
argv: worker_file out.json warmup_file file...   (files: pdf, jpg or png; a multi-page pdf gives keys <stem>-p<N>)
Run in the pinned Docling runtime with `-I`; one warm-up read first, not recorded."""
import importlib.util, json, resource, sys, tempfile, time
from importlib.metadata import version
from pathlib import Path

child_path, out, warm = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
spec = importlib.util.spec_from_file_location("child", child_path)
child = importlib.util.module_from_spec(spec); spec.loader.exec_module(child)

from docling.datamodel.base_models import InputFormat
from docling.document_converter import DocumentConverter, ImageFormatOption

t0 = time.perf_counter()
with tempfile.TemporaryDirectory() as artifacts:
    versions = {}
    option = child.pdf_options(Path(artifacts), versions)
    conv = DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.IMAGE],
        format_options={InputFormat.PDF: option, InputFormat.IMAGE: ImageFormatOption(pipeline_options=option.pipeline_options)})
    conv.initialize_pipeline(InputFormat.PDF); conv.initialize_pipeline(InputFormat.IMAGE)
    init = time.perf_counter() - t0
    conv.convert(warm)
    results = {}
    for path in sys.argv[4:]:
        p = Path(path); s = time.perf_counter()
        res = conv.convert(path); dt = time.perf_counter() - s
        doc = res.document; n = len(res.pages)
        for k in range(1, n + 1):
            key = p.stem if n == 1 else f"{p.stem}-p{k}"
            cells = res.pages[k - 1].cells
            results[key] = {"seconds": round(dt / n, 2), "file_seconds": round(dt, 2),
                            "markdown": doc.export_to_markdown(page_no=k),
                            "ocr_cells": sum(1 for c in cells if c.from_ocr), "kind": "image" if p.suffix.lower() in (".jpg", ".png") else "pdf"}
        print(p.stem, n, "page(s)", round(dt, 2), "s", flush=True)
out.write_text(json.dumps({
    "reader": "ocr-current", "init_seconds": round(init, 2),
    "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20),
    "versions": {k: version(k) for k in ("docling", "docling-core", "docling-ibm-models", "transformers", "rapidocr", "onnxruntime")},
    "rec": child.OCR_MODELS["rec_model_path"], "cls": child.OCR_ORIENTATION_CLASSIFIER,
    "pages": results}, ensure_ascii=False, indent=1))
