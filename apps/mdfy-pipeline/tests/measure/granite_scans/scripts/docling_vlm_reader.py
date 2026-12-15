"""Granite Docling V2 through Docling 2.99's own VlmPipeline (MLX, DOCLANG). argv: weights_dir out.json pdf..."""
import json, resource, sys, tempfile, time
from pathlib import Path
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import VlmPipelineOptions
from docling.datamodel.pipeline_options_vlm_model import InlineVlmOptions, InferenceFramework, ResponseFormat
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.pipeline.vlm_pipeline import VlmPipeline

weights, out = Path(sys.argv[1]), Path(sys.argv[2])
# Measurement-only shim: docling 2.99 imports docling_core.experimental.doclang, which no docling-core release here has.
import types
from docling_core.transforms.deserializer.doclang import DocLangDocDeserializer
class DoclangDeserializer(DocLangDocDeserializer):
    def deserialize(self, text, **kw):
        return self.deserialize_str(text, **kw)
shim = types.ModuleType("docling_core.experimental.doclang"); shim.DoclangDeserializer = DoclangDeserializer
sys.modules["docling_core.experimental.doclang"] = shim
REPO = "ibm-granite/granite-docling-v2-500m-mlx"
with tempfile.TemporaryDirectory() as art:
    (Path(art) / REPO.replace("/", "--")).symlink_to(weights, target_is_directory=True)
    vlm = InlineVlmOptions(repo_id=REPO, prompt="<doclang>", response_format=ResponseFormat.DOCLANG,
                           inference_framework=InferenceFramework.MLX, scale=2.0, temperature=0.0,
                           max_new_tokens=16384, supported_devices=["mps"])
    opts = VlmPipelineOptions(vlm_options=vlm, artifacts_path=art, enable_remote_services=False)
    conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_cls=VlmPipeline, pipeline_options=opts)})
    t0 = time.perf_counter(); conv.initialize_pipeline(InputFormat.PDF); init = time.perf_counter() - t0
    res = {}
    for pdf in sys.argv[3:]:
        s = time.perf_counter()
        r = conv.convert(pdf)
        res[Path(pdf).stem] = {"seconds": round(time.perf_counter() - s, 2), "status": str(r.status),
                               "markdown": r.document.export_to_markdown()}
        print(Path(pdf).stem, res[Path(pdf).stem]["seconds"], r.status, flush=True)
out.write_text(json.dumps({"reader": "docling-vlm-pipeline", "init_seconds": round(init, 2),
                           "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20),
                           "pages": res}, ensure_ascii=False, indent=1))
