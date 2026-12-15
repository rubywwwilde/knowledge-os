"""Granite Docling V2 500M for part 8: per-word minimum token probabilities, outcome per page, timing.
argv: weights out.json route(auto|fine) warmup_pdf item...   item = key=path[#page]  (pdf page or picture)
Run in the measurement environment with `-I`; one warm-up read first, not recorded.
Rendering as in the first measurement: 144 dpi for a PDF page, the picture as it is."""
import json, math, re, resource, sys, tempfile, time, unicodedata
from importlib.metadata import version
from pathlib import Path
import mlx.core as mx
import pypdfium2
from PIL import Image
from mlx_vlm import load, stream_generate
from mlx_vlm.prompt_utils import apply_chat_template
from docling_core.transforms.deserializer.doclang import DocLangDocDeserializer
from docling_core.types.doc import PictureItem, TableItem, TextItem

MAX_TOKENS = 4096  # GRANITE_MAX_TOKENS
weights, out, route, warm = sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4]
t0 = time.perf_counter()
model, proc = load(weights)
tok = proc.tokenizer
prompt = apply_chat_template(proc, model.config, "<doclang>", num_images=1)
load_s = time.perf_counter() - t0
WRD = re.compile(r"[^\W_]+", re.U)
TAG = re.compile(r"<[^>]*>")
tmp = tempfile.mkdtemp()


def to_png(spec, key):
    path, _, page = spec.partition("#")
    png = f"{tmp}/{key}.png"
    if path.lower().endswith(".pdf"):
        pypdfium2.PdfDocument(path)[int(page or 1) - 1].render(scale=144 / 72).to_pil().convert("RGB").save(png)
    else:
        Image.open(path).convert("RGB").save(png)
    return png


def read(png, which):
    if which == "auto":
        tiles = proc.image_processor(Image.open(png), return_tensors="np")
        fine = bool(model.predict_fine_route(mx.array(tiles["pixel_values"]), mx.array(tiles["pixel_attention_mask"])).item())
    else:
        fine = which == "fine"
    ids, ps, nones = [], [], 0
    for r in stream_generate(model, proc, prompt, image=[png], max_tokens=MAX_TOKENS, temperature=0.0, fine_route=fine):
        if r.token is None: continue
        if r.logprobs is None: nones += 1; continue
        lp = r.logprobs.reshape(-1)
        ids.append(int(r.token)); ps.append(math.exp(float(lp[int(r.token)].item())))
    chars, prev = [], ""
    for i in range(len(ids)):  # a character's probability: the lowest of the tokens that make it
        cur = tok.decode(ids[:i + 1], skip_special_tokens=False)
        k = 0
        while k < min(len(prev), len(cur)) and prev[k] == cur[k]: k += 1
        carry = min(chars[k:], default=1.0)
        chars = chars[:k] + [min(ps[i], carry)] * (len(cur) - k)
        prev = cur
    return fine, ids, prev, chars, nones


def analyse(text, chars, ntok):
    text = text.split("<|end_of_text|>")[0]  # the end token is not part of the DocLang
    words = [(m.group(), round(min(chars[m.start():m.end()]), 4)) for m in WRD.finditer(TAG.sub(lambda m: " " * len(m.group()), text))]
    stop = text.rstrip().endswith("</doclang>")
    md, rmd, err, items = "", "", None, 0
    try:
        doc = DocLangDocDeserializer().deserialize_str(text); md = doc.export_to_markdown()
        parts = []  # what the route keeps (part 3 step 6): text items and tables; picture elements and furniture are dropped
        for it, _ in doc.iterate_items():
            if isinstance(it, TextItem) and it.text.strip(): items += 1; parts.append(it.text)
            elif isinstance(it, TableItem) and it.data.table_cells: items += 1; parts.append(it.export_to_markdown(doc))
        rmd = "\n\n".join(parts)
    except Exception as e:
        err = type(e).__name__ + ": " + str(e)[:160]
    if ntok >= MAX_TOKENS and not stop: outcome = "truncated"
    elif err: outcome = "invalid"
    elif items == 0: outcome = "empty"
    else: outcome = "read"
    return words, md, rmd, err, items, stop, outcome


read(to_png(warm, "warm"), route)  # warm-up, not recorded
results = {}; peak_all = 0
for spec in sys.argv[5:]:
    key, _, src = spec.partition("=")
    mx.reset_peak_memory()
    s = time.perf_counter()
    png = to_png(src, key)
    fine, ids, text, chars, nones = read(png, route)
    dt = time.perf_counter() - s
    words, md, rmd, err, items, stop, outcome = analyse(text, chars, len(ids))
    peak = round(mx.get_peak_memory() / 2**20); peak_all = max(peak_all, peak)
    results[key] = {"seconds": round(dt, 3), "mlx_peak_mib": peak, "pixels": list(Image.open(png).size), "fine": fine, "tokens": len(ids), "logprob_none": nones, "outcome": outcome,
                    "stop_string": stop, "body_items": items, "deserialize_error": err, "markdown": md, "route_markdown": rmd, "doclang": text, "words": words}
    print(key, round(dt, 2), "s fine", fine, "tok", len(ids), outcome, flush=True)
out.write_text(json.dumps({
    "reader": "granite-" + route, "load_seconds": round(load_s, 2), "mlx_peak_mib": peak_all,
    "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20), "max_tokens": MAX_TOKENS,
    "versions": {k: version(k) for k in ("mlx", "mlx-vlm", "transformers", "docling-core", "pillow")},
    "pages": results}, ensure_ascii=False))
