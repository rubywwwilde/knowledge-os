"""The Granite Docling V2 worker (SPEC-115).

It runs by path under the Granite runtime's interpreter, in a sandbox with the network denied, and reads scanned pages
from PNGs. Its imports are standard library only; mlx, mlx-vlm, Pillow and docling-core are imported inside the
functions that need them, so the service and the tests can import this module for its constants and its pure
functions with no Granite runtime.

Protocol: one JSON request on stdin, one JSON reply on stdout; on failure the last stderr line is
`granite-child:<reason>` and the exit status is 1.

    request  {"budget_seconds": number, "pages": [{"key": str, "sha256": hex, "png": base64}]}
    reply    {"manifest_sha256", "versions", "load_ms", "peak_mib", "pages": [page, ...]}
    page     {"key", "sha256", "outcome", "tokens", "scaled", "duration_ms", "dimensions": [w, h],
              "items": [...], "words": [...], "aligned", "unaligned"}

An item is `{"n", "kind", "box": [l, t, r, b]}` on the 512 grid, with `level` and `text` (heading, paragraph, code),
`text` and `members` (list), or `rows` (table); a caption of a table has `caption_for`. A word is the place and the
lowest token probability of a word under REPORT_BELOW: `{"item", "unit", "ord", "word", "p"}`. The units of an item are
`t` (its text), `m<i>` (line i of a list) and `c<r>.<j>` (cell j of row r, as the rows list it).
"""

import base64
import difflib
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
import unicodedata

GRANITE_MODEL = "500m"
GRANITE_ROUTE = "fine"
GRANITE_MAX_TOKENS = 4096
GRANITE_MAX_PIXELS = 2_100_000
GRANITE_PAGE_MIN = 15
REPORT_BELOW = 0.90
INPUT_LIMIT = 40 * 1024 * 1024
OUTPUT_LIMIT = 48 * 1024 * 1024
PAGE_LIMIT = 64
GRID = 512
PNG = b"\x89PNG\r\n\x1a\n"

# The eight files of the pinned revision b0962ae8a2958cd3a77047935711409c9c8ebddd (part 1).
WEIGHTS = {
    "chat_template.jinja": "a4b0bf4348b014acca131da664d05b61e39d5dc8af980f1913846a57ccc6d289",
    "config.json": "7d28f137c5bdff9d2677b9f42115d2bd666afed9b8a33f934ba682722acadc59",
    "generation_config.json": "a9841f04a9bdc454da2b014adabe9af0e2a8fa7b6a2672db28b61748628badc0",
    "model.safetensors": "26ec996ed1a8790482751d935280d6c5e9cb19644032558a9abd213059d2e62f",
    "model.safetensors.index.json": "1550d337a24e8ccad019227d2dfd3d7ca44a340ffe9805d7f4232e0798389638",
    "processor_config.json": "cf36736a8c0cdc9cb2e357f293747d8d777e7b96b01c952e5eb569834ef259cd",
    "tokenizer.json": "15021f1dcf6a15acdd41da0894165be39af26e75ca96b0bcd9db9a444fa62461",
    "tokenizer_config.json": "a8a0bf02f3fdfde227f0365b65c9a6cd32f69fb69eec0903504267e1d943cca5",
}
MANIFEST_SHA256 = "d9cac68d421add665bf609e16862fa252172e6849dfa62128e0157fd7c6e0da9"
WORD = re.compile(r"[^\W_]+", re.U)
TAG = re.compile(r"<[^>]*>")
KEY = re.compile(r"[A-Za-z0-9._:-]{1,64}")


class ChildError(Exception):
    """A reason the worker names on its last stderr line."""


def manifest_sha256():
    return hashlib.sha256(json.dumps(WEIGHTS, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def scaled_size(width, height):
    """The size the image is read at (part 3, "The size of the input")."""
    width, height = max(1, width), max(1, height)
    if width * height <= GRANITE_MAX_PIXELS:
        return width, height
    factor = math.sqrt(GRANITE_MAX_PIXELS / (width * height))
    new_w, new_h = round(width * factor), round(height * factor)
    new_w, new_h = max(1, new_w), max(1, new_h)
    while new_w * new_h > GRANITE_MAX_PIXELS:
        if new_h >= new_w:
            new_h -= 1
        else:
            new_w -= 1
    return new_w, new_h


def png_size(data):
    """The size in the header of a PNG, or None."""
    if len(data) < 24 or data[:8] != PNG or data[12:16] != b"IHDR":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def words_of(text):
    """The word tokens of a text unit, in order, as `(ordinal, word)`."""
    return [(index, found.group()) for index, found in enumerate(WORD.finditer(text))]


def word_probabilities(text, chars):
    """The words of DocLang text, with the lowest probability of their characters; tags are blanked first."""
    blanked = TAG.sub(lambda tag: " " * len(tag.group()), text)
    return [(found.group(), min(chars[found.start():found.end()], default=1.0)) for found in WORD.finditer(blanked)]


def char_probabilities(tokenizer, ids, probabilities):
    """A character's probability: the lowest of the tokens that make it (a letter split over two tokens)."""
    chars, previous = [], ""
    for index in range(len(ids)):
        current = tokenizer.decode(ids[:index + 1], skip_special_tokens=False)
        if current.startswith(previous):
            keep = len(previous)          # the usual case: the text only grew
        else:                             # a split character changed its tail
            keep = len(os.path.commonprefix([previous, current]))
        carry = min(chars[keep:], default=1.0)
        chars = chars[:keep] + [min(probabilities[index], carry)] * (len(current) - keep)
        previous = current
    return previous, chars


def _grid_box(item):
    """The first provenance box of an item as `[l, t, r, b]` on the grid, top left origin, or None."""
    for prov in getattr(item, "prov", None) or []:
        box = prov.bbox
        left, top, right, bottom = float(box.l), float(box.t), float(box.r), float(box.b)
        if str(getattr(box.coord_origin, "value", box.coord_origin)) == "BOTTOMLEFT":
            top, bottom = GRID - top, GRID - bottom
        if all(math.isfinite(v) for v in (left, top, right, bottom)):
            return [min(left, right), min(top, bottom), max(left, right), max(top, bottom)]
    return None


def _rows(table):
    """The rows of a table as the Docling worker writes them: a list of cell dicts per row."""
    height, width = table.num_rows, table.num_cols
    if height <= 0 or width <= 0 or height * width > 100_000:
        return []
    by_start, covered = {}, set()
    for cell in sorted(table.table_cells, key=lambda c: (c.start_row_offset_idx, c.start_col_offset_idx)):
        row, column = cell.start_row_offset_idx, cell.start_col_offset_idx
        end_row, end_col = cell.end_row_offset_idx, cell.end_col_offset_idx
        if not (0 <= row < end_row <= height and 0 <= column < end_col <= width):
            continue
        merged = {(r, c) for r in range(row, end_row) for c in range(column, end_col)}
        if covered & merged:
            continue
        covered |= merged
        by_start[(row, column)] = {"text": cell.text, "rowspan": end_row - row, "colspan": end_col - column,
                                   "header": bool(cell.column_header or cell.row_header or cell.row_section)}
    empty = {"text": "", "rowspan": 1, "colspan": 1, "header": False}
    return [[by_start.get((r, c), dict(empty)) for c in range(width) if (r, c) in by_start or (r, c) not in covered]
            for r in range(height)]


def items_of(doc):
    """The body items of a deserialized DocLang document, in the forms of part 3 step 6 (without page ids)."""
    from docling_core.types.doc import CodeItem, DocItemLabel, KeyValueItem, ListItem, PictureItem, TableItem

    result, recorded = [], set()
    captions = {}
    for item, _ in doc.iterate_items():
        for caption in getattr(item, "captions", None) or []:
            captions[caption.cref] = item.self_ref
    owner_ids = {}
    run = None
    run_key = None

    def record(block):
        block["n"] = len(result) + 1
        result.append(block)
        return block

    def text_block(item, **extra):
        text = getattr(item, "text", None)
        if isinstance(item, KeyValueItem):
            cells = getattr(getattr(item, "graph", None), "cells", None) or []
            text = " ".join(" ".join(str(cell.text).split()) for cell in sorted(cells, key=lambda c: c.cell_id)
                            if str(getattr(cell, "text", "")).strip())
        if not isinstance(text, str) or not text.strip():
            return None
        block = {"kind": "paragraph", "text": text, "box": _grid_box(item)}
        if isinstance(item, CodeItem):
            block["kind"] = "code"
        elif item.label in {DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER}:
            level = 1 if item.label == DocItemLabel.TITLE else getattr(item, "level", 1)
            block.update(kind="heading", level=min(6, max(1, int(level))))
        block.update(extra)
        return record(block)

    for item, _ in doc.iterate_items():
        ref = item.self_ref
        if ref in recorded:
            continue
        if ref in captions:
            continue  # written after its owner
        if isinstance(item, ListItem) and item.text.strip():
            parent = item.parent.cref if item.parent is not None else None
            if run is None or parent != run_key:
                run = record({"kind": "list", "text": "", "box": _grid_box(item), "members": []})
                run_key = parent
            if run["text"]:
                run["text"] += "\n"
            run["text"] += " ".join(item.text.splitlines())
            run["members"].append({"id": f'{run["n"]}:{len(run["members"]) + 1}', "marker": item.marker or "",
                                   "ordered": bool(item.enumerated), "box": _grid_box(item)})
            recorded.add(ref)
            continue
        run = None
        if isinstance(item, PictureItem):
            owner = None  # a dropped picture; its captions are paragraphs
        elif isinstance(item, TableItem):
            rows = _rows(item.data)
            if not any(cell["text"].strip() for row in rows for cell in row):
                rows = []   # a table with no text is not an item
            owner = record({"kind": "table", "rows": rows, "box": _grid_box(item)}) if rows else None
            if owner is not None:
                owner_ids[ref] = owner["n"]
        else:
            text_block(item)
            owner = None
        for caption in getattr(item, "captions", None) or []:
            target = caption.resolve(doc)
            extra = {"caption_for": owner["n"]} if owner is not None else {}
            if text_block(target, **extra) is not None:
                recorded.add(caption.cref)
    return result


def units_of(block):
    """The text units of an item, in order, as `(unit, text)`."""
    kind = block["kind"]
    if kind == "table":
        return [(f"c{r}.{j}", cell["text"]) for r, row in enumerate(block["rows"]) for j, cell in enumerate(row)]
    if kind == "list":
        return [(f"m{i}", line) for i, line in enumerate(block["text"].split("\n"))]
    return [("t", block["text"])]


def attach_words(blocks, spoken, unplaced=None):
    """Match the words of the deserialized items to the words the model spoke, and return the low ones.

    `spoken` is `[(word, probability)]` over the whole DocLang text. Both sides are matched as sequences; a word
    that finds no counterpart has no probability and is not reported."""
    placed = []
    for block in blocks:
        for unit, text in units_of(block):
            for ordinal, word in words_of(text):
                placed.append((block["n"], unit, ordinal, word))
    left = [unicodedata.normalize("NFC", w).casefold() for _, _, _, w in placed]
    right = [unicodedata.normalize("NFC", w).casefold() for w, _ in spoken]
    probability = {}
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
            for offset in range(i2 - i1):
                probability[i1 + offset] = spoken[j1 + offset][1]
    low = []
    for index, (item, unit, ordinal, word) in enumerate(placed):
        value = probability.get(index)
        if value is None:
            if unplaced is not None:   # Amendment 2: each unaligned word is returned with its place, no probability
                unplaced.append({"item": item, "unit": unit, "ord": ordinal, "word": word})
        elif value < REPORT_BELOW:
            low.append({"item": item, "unit": unit, "ord": ordinal, "word": word, "p": round(float(value), 4)})
    return low, len(probability), len(placed) - len(probability)


def analyse(text, chars, token_count, unplaced=None):
    """From the DocLang text to the outcome, the items and the low words of one page."""
    from docling_core.transforms.deserializer.doclang import DocLangDocDeserializer

    text = text.split("<|end_of_text|>")[0]
    stop = text.rstrip().endswith("</doclang>")
    if token_count >= GRANITE_MAX_TOKENS and not stop:
        return "truncated", [], [], 0, 0
    try:
        doc = DocLangDocDeserializer().deserialize_str(text)
        blocks = items_of(doc)
    except Exception:  # noqa: BLE001 - any failure of the deserializer is the page's `invalid`
        return "invalid", [], [], 0, 0
    if not blocks:
        return "empty", [], [], 0, 0
    low, aligned, unaligned = attach_words(blocks, word_probabilities(text, chars), unplaced)
    return "read", blocks, low, aligned, unaligned


def check_metal():
    import mlx.core as mx

    if not mx.metal.is_available() or mx.default_device().type != mx.DeviceType.gpu:
        raise ChildError("metal-unavailable")
    return mx


def verify_weights(folder):
    """Hash the eight files; the reasons are `weights-unavailable` (missing) and `weights-mismatch`."""
    paths = {}
    for name in WEIGHTS:
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            raise ChildError("weights-unavailable")
        paths[name] = path
    for name, path in paths.items():
        digest = hashlib.sha256()
        with open(path, "rb") as stream:
            while block := stream.read(8 * 1024 * 1024):
                digest.update(block)
        if digest.hexdigest() != WEIGHTS[name]:
            raise ChildError("weights-mismatch")
    return paths


def link_weights(paths, directory):
    """A folder of links to exactly the eight files: nothing else of the weights folder can reach the loader."""
    private = os.path.join(directory, "model")
    os.mkdir(private, 0o700)
    for name, path in paths.items():
        os.symlink(path, os.path.join(private, name))
    return private


def read_request():
    raw = sys.stdin.buffer.read(INPUT_LIMIT + 1)
    if not raw or len(raw) > INPUT_LIMIT:
        raise ChildError("input-invalid")
    try:
        request = json.loads(raw)
        budget = request["budget_seconds"]
        pages = request["pages"]
        if (isinstance(budget, bool) or not isinstance(budget, (int, float)) or not 0 < budget <= 1_200
                or not isinstance(pages, list) or not 0 < len(pages) <= PAGE_LIMIT):
            raise ValueError
        result, seen = [], set()
        for page in pages:
            key, digest = page["key"], page["sha256"]
            if (not isinstance(key, str) or not KEY.fullmatch(key) or key in seen
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise ValueError
            seen.add(key)
            data = base64.b64decode(page["png"], validate=True)
            if hashlib.sha256(data).hexdigest() != digest or png_size(data) is None:
                raise ValueError
            result.append((key, digest, data))
    except (ValueError, KeyError, TypeError):
        raise ChildError("input-invalid") from None
    work = request.get("work")
    return float(budget), result, work if isinstance(work, str) else ""


def versions():
    from importlib.metadata import version

    return {name: version(name) for name in ("mlx", "mlx-vlm", "transformers", "docling-core", "pillow")}


def main(started):
    import io
    import resource

    output = os.dup(sys.stdout.fileno())
    with open(os.devnull, "wb") as discard:
        os.dup2(discard.fileno(), sys.stdout.fileno())
    for name, value in (("HF_HUB_OFFLINE", "1"), ("HF_HUB_DISABLE_TELEMETRY", "1"), ("TRANSFORMERS_OFFLINE", "1"),
                        ("TOKENIZERS_PARALLELISM", "false"), ("DO_NOT_TRACK", "1")):
        os.environ[name] = value
    folder = os.environ.get("GRANITE_WEIGHTS", "")
    if not os.path.isabs(folder):
        raise ChildError("weights-unavailable")
    budget, pages, work = read_request()
    mx = check_metal()
    import importlib.util

    for name in ("mlx_vlm", "docling_core"):
        if importlib.util.find_spec(name) is None:
            raise ChildError("module-missing")
    paths = verify_weights(folder)
    from PIL import Image

    own = None if os.path.isabs(work) and os.path.isdir(work) else tempfile.TemporaryDirectory()
    directory = work if own is None else own.name
    try:
        private = link_weights(paths, directory)
        loading = time.perf_counter()
        try:
            from mlx_vlm import load, stream_generate
            from mlx_vlm.prompt_utils import apply_chat_template

            model, processor = load(private)
            prompt = apply_chat_template(processor, model.config, "<doclang>", num_images=1)
        except ModuleNotFoundError:
            raise ChildError("module-missing") from None
        except Exception:  # noqa: BLE001
            raise ChildError("load-failed") from None
        load_ms = int((time.perf_counter() - loading) * 1000)
        tokenizer = processor.tokenizer
        results = []
        for key, digest, data in pages:
            record = {"key": key, "sha256": digest, "tokens": 0, "scaled": 0, "duration_ms": 0,
                      "items": [], "words": [], "aligned": 0, "unaligned": 0, "unaligned_words": []}
            results.append(record)
            if budget - (time.monotonic() - started) < GRANITE_PAGE_MIN:
                record.update(outcome="not_started", dimensions=list(png_size(data)))
                continue
            began = time.perf_counter()
            try:
                with Image.open(io.BytesIO(data)) as source:
                    image = source.convert("RGB")
                width, height = image.size
                record["dimensions"] = [width, height]
                size = scaled_size(width, height)
                if size != (width, height):
                    image = image.resize(size, Image.LANCZOS)
                    record["scaled"] = 1
                path = os.path.join(directory, "page.png")
                image.save(path)
                ids, probabilities = [], []
                for step in stream_generate(model, processor, prompt, image=[path], max_tokens=GRANITE_MAX_TOKENS,
                                            temperature=0.0, fine_route=GRANITE_ROUTE == "fine"):
                    if step.token is None:
                        continue
                    if step.logprobs is None:
                        raise ChildError("no-logprobs")
                    row = step.logprobs.reshape(-1)
                    ids.append(int(step.token))
                    probabilities.append(math.exp(float(row[int(step.token)].item())))
                text = tokenizer.decode(ids, skip_special_tokens=False)
                if len(ids) < GRANITE_MAX_TOKENS or text.split("<|end_of_text|>")[0].rstrip().endswith("</doclang>"):
                    text, chars = char_probabilities(tokenizer, ids, probabilities)
                else:
                    chars = []   # cut at the token limit: the page is `truncated` and its words are never used
                unplaced = []
                outcome, blocks, low, aligned, unaligned = analyse(text, chars, len(ids), unplaced)
                record.update(outcome=outcome, tokens=len(ids), items=blocks, words=low, aligned=aligned,
                              unaligned=unaligned, unaligned_words=unplaced,
                              duration_ms=int((time.perf_counter() - began) * 1000))
            except (ChildError, ModuleNotFoundError):
                raise
            except Exception as error:  # noqa: BLE001 - Amendment 2: one page's failure marks that page and goes on
                record.update(outcome="invalid", tokens=0, items=[], words=[], aligned=0, unaligned=0,
                              unaligned_words=[], duration_ms=int((time.perf_counter() - began) * 1000),
                              **{"class": ("worker_" + type(error).__name__)[:30]})
        reply = {"manifest_sha256": manifest_sha256(), "versions": versions(), "load_ms": load_ms,
                 "peak_mib": round(mx.get_peak_memory() / 2**20),
                 "rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20), "pages": results}
    finally:
        if own is not None:
            own.cleanup()
    encoded = json.dumps(reply, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(encoded) > OUTPUT_LIMIT:
        raise ChildError("worker-OutputLimit")
    with os.fdopen(output, "wb") as out:
        out.write(encoded)


if __name__ == "__main__":
    start = time.monotonic()
    try:
        main(start)
    except ChildError as error:
        print(f"granite-child:{error}", file=sys.stderr)
        raise SystemExit(1) from None
    except ModuleNotFoundError:
        print("granite-child:module-missing", file=sys.stderr)
        raise SystemExit(1) from None
    except Exception as error:  # noqa: BLE001
        print(f"granite-child:worker-{type(error).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
