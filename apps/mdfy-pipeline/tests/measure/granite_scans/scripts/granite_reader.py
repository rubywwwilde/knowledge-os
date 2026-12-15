"""Read pages with Granite Docling V2 via mlx-vlm. argv: weights_dir out.json route(auto|fine|coarse) pdf..."""
import json, resource, sys, time, tempfile
from pathlib import Path
import mlx.core as mx
import pypdfium2
from mlx_vlm import generate, load
from mlx_vlm.prompt_utils import apply_chat_template
from docling_core.transforms.deserializer.doclang import DocLangDocDeserializer

weights, out, route = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
t0 = time.perf_counter()
model, processor = load(weights)
prompt = apply_chat_template(processor, model.config, "<doclang>", num_images=1)
load_s = time.perf_counter() - t0
mx.reset_peak_memory()
results = {}
with tempfile.TemporaryDirectory() as tmp:
    for pdf in sys.argv[4:]:
        name = Path(pdf).stem
        png = f"{tmp}/{name}.png"
        s = time.perf_counter()
        pypdfium2.PdfDocument(pdf)[0].render(scale=144 / 72).to_pil().convert("RGB").save(png)
        from PIL import Image
        if route == "auto":
            tiles = processor.image_processor(Image.open(png), return_tensors="np")
            fine = bool(model.predict_fine_route(mx.array(tiles["pixel_values"]), mx.array(tiles["pixel_attention_mask"])).item())
        else:
            fine = route == "fine"
        r = generate(model, processor, prompt, image=[png], max_tokens=16384, temperature=0.0, fine_route=fine, verbose=False)
        gen_s = time.perf_counter() - s
        try:
            md = DocLangDocDeserializer().deserialize_str(r.text).export_to_markdown()
            err = None
        except Exception as e:  # keep going; report
            md, err = "", type(e).__name__ + ": " + str(e)[:200]
        results[name] = {"seconds": round(gen_s, 2), "fine": fine, "tokens": getattr(r, "generation_tokens", None),
                         "markdown": md, "doclang": r.text, "deserialize_error": err}
        print(name, round(gen_s, 1), "s fine", fine, "tok", results[name]["tokens"], flush=True)
out.write_text(json.dumps({
    "reader": Path(weights).name, "route": route, "load_seconds": round(load_s, 2),
    "mlx_peak_mib": round(mx.get_peak_memory() / 2**20),
    "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20),
    "pages": results}, ensure_ascii=False, indent=1))
