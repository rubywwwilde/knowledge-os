"""SPEC-118 part 2 (AC-3): a driver run in the pinned Docling interpreter. It loads the worker's own file and the image
module by path, as the worker does, patches Docling's `StandardPdfPipeline._make_ocr_model` or the image module's
`ocr_scale_milli` in the driver's own process (no hook in the production code), calls `extract_png` directly and
prints one JSON line: what it returned or the worker's error.

usage: spec118_driver.py CHILD_FILE IMAGE_MODULE_FILE MODE PNG_FILE
MODE: plain | other_model | scale_not_3 | force:<milli> | two_pipelines"""

import json
import runpy
import sys
import types

child_file, module_file, mode, png_file = sys.argv[1:5]
child = runpy.run_path(child_file)
worker = types.SimpleNamespace(**child)
module = runpy.run_path(module_file)
source = open(png_file, "rb").read()

from docling.document_converter import DocumentConverter  # noqa: E402
from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline  # noqa: E402

converted = []
real_convert = DocumentConverter.convert


def convert(self, *args, **kwargs):
    converted.append(1)
    return real_convert(self, *args, **kwargs)


DocumentConverter.convert = convert
real_make = StandardPdfPipeline._make_ocr_model

if mode == "other_model":
    StandardPdfPipeline._make_ocr_model = lambda self, art_path: object()
elif mode == "scale_not_3":
    def make(self, art_path):
        model = real_make(self, art_path)
        model.scale = 2
        return model
    StandardPdfPipeline._make_ocr_model = make
elif mode.startswith("force:"):
    forced = int(mode.split(":")[1])
    # `run_path` hands back a copy of the module's globals: the functions look names up in their own dictionary.
    module["extract_png"].__globals__["ocr_scale_milli"] = lambda width, height: forced

try:
    result = module["extract_png"](source, worker)
    print(json.dumps({"ok": True, "metrics": result["metrics"], "items": len(result["items"]),
                      "boxes": [i["location"]["bbox"] for i in result["items"]], "converted": len(converted)}))
except Exception as error:  # the driver reports; it never raises
    print(json.dumps({"ok": False, "error": f"{type(error).__name__}:{error}", "converted": len(converted)}))
