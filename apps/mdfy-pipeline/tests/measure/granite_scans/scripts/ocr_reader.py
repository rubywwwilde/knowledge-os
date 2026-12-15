"""Read pages with the worker's own Docling PDF options. argv: child.py variant out.json pdf..."""
import importlib.util, json, resource, sys, tempfile, time
from pathlib import Path

child_path, variant, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
spec = importlib.util.spec_from_file_location("child", child_path)
child = importlib.util.module_from_spec(spec); spec.loader.exec_module(child)
if variant == "earlier":
    child.OCR_MODELS = dict(child.OCR_MODELS, rec_model_path="PP-OCRv6_rec_small.onnx")
    child.OCR_ORIENTATION_CLASSIFIER = True

from docling.datamodel.base_models import InputFormat
from docling.document_converter import DocumentConverter

t0 = time.perf_counter()
with tempfile.TemporaryDirectory() as artifacts:
    versions = {}
    option = child.pdf_options(Path(artifacts), versions)
    conv = DocumentConverter(allowed_formats=[InputFormat.PDF], format_options={InputFormat.PDF: option})
    conv.initialize_pipeline(InputFormat.PDF)
    init = time.perf_counter() - t0
    results = {}
    for pdf in sys.argv[4:]:
        s = time.perf_counter()
        doc = conv.convert(pdf).document
        results[Path(pdf).stem] = {"seconds": round(time.perf_counter() - s, 2), "markdown": doc.export_to_markdown()}
out.write_text(json.dumps({
    "variant": variant, "rec": child.OCR_MODELS["rec_model_path"], "cls": child.OCR_ORIENTATION_CLASSIFIER,
    "init_seconds": round(init, 2), "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20),
    "pages": results}, ensure_ascii=False, indent=1))
print(variant, "init", round(init, 1), {k: v["seconds"] for k, v in results.items()})
