"""SPEC-087 through the authenticated service, a separate SQLite read and an offline assembler."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from math import ceil, floor, sqrt
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from threading import Thread
from time import monotonic

from PIL import Image, ImageDraw, ImageOps
import numpy

from check_docling_comparison import (
    ARMS, ROOT, RssSampler, ComparisonError, bytes_in_source, check_out, digest, fingerprint,
    inspect_handoff, local_environment, markdown_boundaries, module_fingerprint, ms, read_json,
    require, service, write_json,
)
from check_docling_delimited_comparison import confirm_refusal, inspect_sqlite, log_rows
from check_docling_text_comparison import independent_envelope, one_log, submit, test_network_denial, worker_script
from check_docling_web_comparison import authenticate, digest_control
from image_fixtures import CAPTURED, PLANTED, build, encode, font, gradient, planted_exif, raw_png, scan_pages

CANDIDATE = "docling-comparison"
MODEL = "image-loopback-ledger"
FRAME_LIMIT = 300_000_000
PINNED_LAYOUT_OCR = "8e8d05286a50f01178e9c5d76180a79ff138f9b9cb11887c1779c2ad9d415dad"
ALIASES = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "heic", "heif", "avif"}
OLD_NAMES = {
    "rotated.jpg": "rotated.JPG", "still.png": "still.PNG", "anim.gif": "anim.GIF", "anim.webp": "anim.WeBP",
    "anim.avif": "anim.AViF", "lzw.tif": "lzw.TiFF", "two.heic": "two.HEiF", "exif.heic": "exif.HEIC",
    "still.bmp": "still.BmP", "pair.mpo": "pair.JPG", "scan.tif": "scan.TIFF",
}
CONTROLS = ("wrong-digest", "unlisted", "wrong-manifest-kind", "restricted", "page-limited", "unavailable-worker",
            "replace-after-worker", "reserved-marker", "zero-proposals", "bad-box", "bad-pixel-binding")


@dataclass(frozen=True)
class Case:
    key: str
    path: Path
    facts: dict
    cut_variant: bool = False

    @property
    def kind(self):
        return "image"

    @property
    def sha(self):
        return self.facts["sha256"]


def make_cases(args):
    fixtures = args.work / "originals"
    expectations = build(fixtures)
    cases = {}

    def add(key, name, raw, **facts):
        path = fixtures / name
        path.write_bytes(raw)
        cases[key] = Case(key, path, {"size_bytes": len(raw), "sha256": digest(raw), **facts}, key in {"repeat-blank", "adjacent-repeat"})

    for name, facts in expectations.items():
        path = fixtures / name
        visible = OLD_NAMES.get(name, name)
        if visible != name:
            path = path.rename(fixtures / visible)
        key = name if name != "pair.mpo" else "pair-as-jpg"
        if name in {"noise.jpg", "wide.png", "diagram_ru.png"}:
            # These fixture types can be tested independently of borderline normalized shapes.
            continue
        elif name == "pages_17.tif":
            facts["candidate_reason"] = "comparison_image_unit_limit"
        cases[key] = Case(key, path, facts)
    require(digest(args.mixed.read_bytes()) == "0b51977d3acb3a3be29c87acace489beebb676ce8ba748296037a7a12f533b53",
            "mixed_pdf_or_office_donor_raster_identity_changed")
    add("mixed", "mixed.PnG", args.mixed.read_bytes(), units=[[1200, 820]], picture_format="PNG", media_type="image/png",
        visible_text="MARSH INSPECTION LOG", frames_ignored=0)
    first, _ = scan_pages()
    repeated = first.resize((900, 600), Image.Resampling.LANCZOS)
    blank = Image.new("L", repeated.size, 255)
    add("repeat-blank", "repeat-blank.TIFF", encode(repeated, "TIFF", save_all=True, append_images=[blank, repeated]),
        units=[[900, 600]] * 3, picture_format="TIFF", media_type="image/tiff", frames_ignored=0,
        blank_ordinal=2, repeat_ordinals=[1, 3])
    add("adjacent-repeat", "Adjacent-repeat.TIFF",
        encode(repeated, "TIFF", save_all=True, append_images=[repeated, blank], compression="tiff_lzw"),
        units=[[900, 600]] * 3, picture_format="TIFF", media_type="image/tiff", frames_ignored=0,
        blank_ordinal=3, repeat_ordinals=[1, 2])
    turned = gradient(700, 440, 2)
    brush = ImageDraw.Draw(turned)
    brush.rectangle((30, 290, 220, 405), fill=(216, 37, 44))
    brush.rectangle((480, 40, 650, 160), fill=(25, 90, 218))
    brush.text((80, 105), "LOCK 943", font=font(95), fill=(250, 250, 240))
    add("turned-landmarks", "turned-landmarks.JPEG", encode(turned, "JPEG", quality=90, exif=planted_exif().tobytes()),
        units=[[440, 700]], picture_format="JPEG", media_type="image/jpeg", frames_ignored=0,
        captured_at="2026-05-14T10:22:31+05:00")
    # Compressing an asymmetric high-entropy source past 4 MiB forces a scale step
    # in addition to EXIF orientation without forcing a worker that exceeds the cap.
    noisy = numpy.random.default_rng(87).integers(0, 256, (1550, 1900, 3), dtype=numpy.uint8)
    large = Image.fromarray(noisy)
    brush = ImageDraw.Draw(large)
    brush.rectangle((200, 1000, 600, 1450), fill=(216, 37, 44))
    brush.rectangle((1200, 120, 1700, 550), fill=(25, 90, 218))
    add("scaled-landmarks", "scaled-landmarks.PNG", encode(large, "PNG", exif=planted_exif().tobytes()),
        units=[[1550, 1900]], media_type="image/png", picture_format="PNG", frames_ignored=0,
        captured_at="2026-05-14T10:22:31+05:00")
    for key, width in (("edge-in", 1733), ("edge-out", 1734)):
        # SPEC-118: the strip past the old scale-3 edge is read, at a lower OCR scale, not held.
        add(key, f"{key}.PNG", raw_png(width, 15), units=[[width, 15]], picture_format="PNG", media_type="image/png")
    page = Image.new("L", (1300, 1100), 250)
    ImageDraw.Draw(page).rectangle((120, 700, 400, 900), fill=35)
    # SPEC-118: each frame is bounded on its own, so two such pages are both read.
    add("aggregate", "aggregate.TIFF", encode(page, "TIFF", save_all=True, append_images=[page]),
        units=[[1300, 1100]] * 2, picture_format="TIFF", media_type="image/tiff")
    write_json(args.work / "manifest.json", {key: {"fixture_name": case.path.name, **case.facts} for key, case in cases.items()})
    return cases


def host_admission(cases):
    names = [case.path.name for case in cases.values()]
    aliases = {suffix: "Synthetic." + suffix.swapcase() for suffix in ALIASES}
    query = [*names, *aliases.values(), "Synthetic.MPO", "blob"]
    script = """import {hintOfName} from "./src/FolderWatch.ts";
const names = JSON.parse(process.argv[1]);
console.log(JSON.stringify(Object.fromEntries(names.map(name=>[name,hintOfName(name) ?? null]))));
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps(query)],
                            cwd=ROOT.parent / "server", env=local_environment(), capture_output=True, check=True,
                            text=True, timeout=20)
    hints = json.loads(result.stdout)
    require(all(hints[name] == "image" for name in aliases.values()) and hints["Synthetic.MPO"] is None
            and hints["blob"] is None, "image_alias_or_mpo_exclusion_changed")
    return hints


def runtime_facts(args):
    module = module_fingerprint()
    if args.runtime_source:
        files = [("src/" + str(path.relative_to(args.runtime_source)), fingerprint(path))
                 for path in sorted((args.runtime_source / "memory_os").rglob("*.py"))]
        module = digest(json.dumps(files, ensure_ascii=False).encode())
    relevant = [Path(__file__), Path(__file__).with_name("image_fixtures.py"),
                args.assembler / "assemble_out.py", args.assembler / "check-structured.py"]
    return {"module": module, "driver": {path.name: fingerprint(path) for path in relevant},
            "worker": fingerprint(args.worker), "tokenizer": fingerprint(args.tokenizer)}


def original_png(case, ordinal):
    """Reconstruct the normalized send string without calling the production decoder."""
    with Image.open(case.path) as container:
        container.seek(ordinal - 1)
        container_name = container.format
        rotation = container.getexif().get(0x0112, 1)
        width, height = container.size
        horizontal, vertical = (height, width) if rotation in (5, 6, 7, 8) else (width, height)
        factor = min(1.0, 2048 / max(horizontal, vertical), sqrt(4_000_000 / (horizontal * vertical)))
        if factor < 1 and container_name in {"JPEG", "MPO"}:
            draft = tuple(max(1, int(edge * factor)) for edge in (width, height))
            container.draft(None, draft)
        container.load()
        # Pillow's EXIF transpose is a distinct orientation implementation of the same published contract.
        turned = ImageOps.exif_transpose(container)
        if turned.mode.startswith("I;16"):
            data = numpy.asarray(turned, dtype=numpy.uint32)
            oriented = Image.fromarray(((255 * data + 32767) // 65535).astype(numpy.uint8))
        elif turned.mode == "1":
            oriented = turned.convert("L")
        elif turned.mode in ("L", "RGB"):
            oriented = turned
        elif turned.mode in ("RGBA", "RGBa", "LA", "La", "PA") or "transparency" in turned.info:
            rgba = turned.convert("RGBA")
            oriented = Image.alpha_composite(Image.new("RGBA", rgba.size, (255,)*4), rgba).convert("RGB")
        else:
            oriented = turned.convert("RGB")
    for step in range(9):
        final = tuple(max(1, int(edge * factor)) for edge in (horizontal, vertical))
        scaled = oriented.copy() if final == oriented.size else oriented.resize(final, Image.Resampling.LANCZOS)
        scaled.info.clear()
        png = encode(scaled, "PNG")
        if len(png) <= 4 * 1024 * 1024:
            return png, scaled, [horizontal, vertical], step
        factor *= .85
    raise ComparisonError("independent_normalization_exceeded_cap")


def trace_private(trace, api, blob):
    require(str(blob) not in trace and api.token not in trace
            and not any(marker in trace for marker in PLANTED.values()), "trace_leaked_original_metadata_or_credentials")


def independent_charge(width, height):
    """SPEC-118 part 1, reckoned again here: the OCR scale is the largest in thousandths below 3 whose render fits
    (edge 5200, area 16 Mpx) and keeps every box inside the frame, at least 2; the charge is scales 1, 2 and that one,
    each a backing image and one copy of four-byte pixels."""
    def side(n, k):
        return -(-n * k // 1000)
    def fits(k):
        return max(side(width, k), side(height, k)) <= 5200 and side(width, k) * side(height, k) <= 16_000_000
    def inside(k):
        scale = k / 1000   # as Docling computes it: the render is round(side * scale), the boxes are divided by scale
        return all(round(n * scale) / scale <= n for n in (width, height))
    k = 3000
    while not (fits(k) and (k == 3000 or inside(k))):
        k -= 1
        require(k >= 2000, "independent_ocr_scale_below_two")
    return sum(side(width, s) * side(height, s) * 8 for s in (1000, 2000, k))


def read_pixels(case, report, directory):
    reconstructed = {}
    for ordinal, entry in report["image"]["pixels"].items():
        png, scaled, displayed, steps = original_png(case, int(ordinal))
        require((digest(png), list(scaled.size), displayed, steps) ==
                (entry["sha256"], entry["normalized"], entry["displayed"], entry["steps"]),
                f"independently_reconstructed_pixels_differ_picture_{ordinal}")
        require(not any(marker.encode() in png for marker in PLANTED.values()), "private_exif_in_normalized_pixels")
        if case.key == "rgba.png":
            require(scaled.getpixel((0, 0)) == (255, 255, 255) and scaled.getpixel((60, 40)) == (200, 0, 0),
                    "png_alpha_background_mismatch")
        if case.key == "transparent.gif":
            require(scaled.getpixel((0, 0)) == (255, 255, 255) and scaled.getpixel((20, 10)) == (0, 0, 0),
                    "gif_alpha_background_mismatch")
        if case.key == "gray16.png":
            require([scaled.getpixel((x, 0)) for x in range(3)] == [0, 128, 255], "gray16_scale_mismatch")
        if case.key == "turned-landmarks":
            red, blue = scaled.getpixel((80, 100)), scaled.getpixel((335, 550))
            require(red[0] > red[2] * 3 and blue[2] > blue[0] * 3, "turned_asymmetric_landmarks_moved")
        if case.key == "scaled-landmarks":
            width, height = scaled.size
            red = scaled.getpixel((int(.18*width), int(.21*height)))
            blue = scaled.getpixel((int(.79*width), int(.76*height)))
            require(steps >= 1 and red[0] > red[2] * 3 and blue[2] > blue[0] * 3,
                    "rotated_scaled_asymmetric_landmarks_moved")
        reconstructed[int(ordinal)] = png
    write_json(directory / "original-pixel-check.json", {
        "outputs": report["image"]["pixels"], "independent_pngs": len(reconstructed),
        "independent_raster_bytes": sum(independent_charge(*fact["normalized"])
                                        for fact in report["image"]["pixels"].values()),
    })
    return reconstructed


def independent_edges(location, normalized, displayed):
    box = location["bbox"]
    left, top, right, bottom = [box[key] for key in "ltrb"]
    width, height = normalized
    require(box["coord_origin"] in {"TOPLEFT", "BOTTOMLEFT"}, "unknown_box_coordinate_origin")
    if box["coord_origin"] == "BOTTOMLEFT":
        top, bottom = height - top, height - bottom
    require(0 <= left < right <= width and 0 <= top < bottom <= height, "worker_invented_outside_pixel_geometry")
    def proportion(size):
        output = width, height
        bounds = (left, top, right, bottom)
        return [(floor if index < 2 else ceil)(edge * size[index % 2] / output[index % 2])
                for index, edge in enumerate(bounds)]
    return proportion(normalized), proportion(displayed)


def inspect_items(case, body, report):
    slots = report["image"]["pixels"]
    items = report["items"]
    starts, refs, text = {}, {}, {}
    previous = 0
    for item in items:
        view = bytes_in_source(body, item)
        n = item["location"]["picture"]
        require(1 <= n <= len(case.facts["units"]) and item["start_byte"] >= previous
                and item["headings"][0] == f"Picture {n}" and item["id"].startswith(f"picture-{n}/"),
                "image_item_range_ordinal_or_owner_changed")
        previous = item["end_byte"]
        starts.setdefault(n, item["start_byte"])
        loc = item["location"]
        require("source_byte" not in loc and "text_byte" not in loc, "raster_ocr_claims_original_text_bytes")
        if loc["origin"] in {"ocr", "layout"}:
            frame = slots[str(n)]
            require((loc["page"], loc["pixel_sha256"]) == (1, frame["sha256"])
                    and item["id"] == f"picture-{n}/{loc['docling_ref']}", "local_item_reference_not_bound_to_own_unit")
            boxes = independent_edges(loc, frame["normalized"], frame["displayed"])
            require(boxes == (loc["normalized_box"], loc["displayed_box"]), "reference_box_rounding_mismatch")
            refs[item["id"]] = loc["docling_ref"]
            if loc["origin"] == "ocr":
                text.setdefault(n, []).append(view)
        if loc["origin"] == "page_model":
            require(loc["pixel_sha256"] == slots[str(n)]["sha256"], "page_reading_bound_to_foreign_pixels")
    require(list(starts) == list(range(1, len(case.facts["units"]) + 1)), "published_image_unit_missing_or_reordered")
    for proposal in report["metrics"]["docling_proposals"]:
        require(proposal and all(ref in refs for ref in proposal), "foreign_hybrid_chunker_reference")
    if case.key == "scan.tif":
        code = case.facts["code"]
        require(code.casefold() in " ".join(text.get(2, ())).casefold()
                and not any(code.casefold() in value.casefold() for value in text.get(1, ())), "second_page_code_escaped_its_owner")
    if case.cut_variant:
        blank = case.facts["blank_ordinal"]
        first, second = case.facts["repeat_ordinals"]
        refs_by_unit = [{local for scoped, local in refs.items() if scoped.startswith(f"picture-{unit}/")}
                        for unit in (first, second)]
        require(blank not in text and slots[str(blank)]["ocr_cells"] == 0
                and slots[str(first)]["sha256"] == slots[str(second)]["sha256"]
                and text[first] == text[second] and bool(set.intersection(*refs_by_unit))
                and f"Picture {blank} not read".encode() in body, "repeated_local_refs_or_blank_ordinals_collapsed")
    if caption := case.facts.get("visible_text"):
        require(caption.lower() in " ".join(text.get(1, ())).lower()
                and any(item["location"]["origin"] == "layout" for item in items),
                "mixed_scan_lost_ocr_or_figure_region")
    return {"unit_starts": starts, "scoped_refs": refs, "ocr": text}


def assembler_replay(args, directory, body, report, independent):
    sys.path.insert(0, str(args.assembler))
    try:
        from assemble_out import assemble, boundary_plan
    finally:
        sys.path.remove(str(args.assembler))
    chunks = report["chunks"] or []
    plan = boundary_plan(body, chunks, markdown_boundaries)

    def proposal(starts):
        return json.dumps({"fields": {"doc_type": "document", "summary": "Fictional raster evidence."},
                           "fragment_starts": starts})

    if b"mdfy-v3-0-" in body:
        require(report["status"] == "failed" and report["reason"] == "comparison_reserved_marker" and not chunks,
                "reserved_image_quote_published_handoff")
        return {"status": "refused", "reason": confirm_refusal(lambda: assemble(body, proposal([0]), plan),
                                                               "empty source or marker namespace in use")}
    if report["status"] != "ready" or not chunks:
        # SPEC-121 part 3: a note with nothing to chunk is `ready` with no chunk, never failed
        require(report["status"] == "ready" and report["reason"] is None and not chunks, "unexpected_image_handoff_hold")
        return {"status": "held", "reason": "no_chunk_to_hand_over"}
    inspector = inspect_handoff(body, report, True)
    starts = [start for start in independent["unit_starts"].values()]
    require(starts == plan["required_starts"], "required_unit_starts_differ_from_original_output_ordinals")
    out = assemble(body, proposal(starts), plan)
    strict, recovered = check_out(body, out, chunks)
    require(strict["status"] == "pass" and recovered == body, "unchanged_validator_did_not_recover_image_source")
    for index in range(1, len(starts)):
        reduced = starts[:index] + starts[index + 1:]
        confirm_refusal(lambda: assemble(body, proposal(reduced), plan), "invalid fragment starts")
        crossing = assemble(body, proposal(reduced), plan | {"required_starts": reduced})
        require(check_out(body, crossing, chunks)[0]["reason"] == "out_anchor_crosses_candidate_section",
                "strict_validator_accepted_missing_picture_start")
    invalid = out.replace(b"<!--mdfy-v3-0-close-f1-->\n", b"<!--mdfy-v3-0-close-f1-->\n\n", 1)
    unanchored = check_out(body, invalid, chunks)[0]
    require(unanchored["status"] == "fail", "strict_validator_accepted_unanchored_separator")
    damaged = deepcopy(report)
    damaged["chunks"][0]["end_byte"] -= 1
    confirm_refusal(lambda: inspect_handoff(body, damaged, True), "chunk_breaks_block_or_utf8_coverage")
    (directory / "OUT.controlled").write_bytes(out)
    return {"status": "pass", "inspector": inspector, "plan": plan, "strict": strict,
            "omitted_unit_starts_rejected": starts[1:], "unknown_separator_rejection": unanchored["reason"]}


SCAN_TEXT = "Delivery note for the Harbour Lantern Society."
DESC = "The lines are printed in black on a white background."


@contextmanager
def picture_ledger():
    rows = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            message = self.rfile.read(int(self.headers["Content-Length"]))
            body = json.loads(message)
            schema = body["response_format"]["json_schema"]["schema"]
            user = body["messages"][-1]["content"]
            require(body["model"] == MODEL and user[1]["type"] == "image_url", "unexpected_image_role_request")
            prefix, encoded = user[1]["image_url"]["url"].split(",", 1)
            image = base64.b64decode(encoded, validate=True)
            with Image.open(BytesIO(image)) as png:
                dimensions = list(png.size)
            mode = "describe" if "kind" in schema["properties"] else "scan"
            ordinal = 1 + sum(row["mode"] == mode for row in rows)
            context = [part["text"] for part in user[2:]]
            leaked = any(marker in json.dumps(user[:1] + user[2:], ensure_ascii=False) for marker in (
                *PLANTED.values(), "7341-KESTREL", "Figure in picture", "mdfy-v3-0-", "PRIVATE-OCR-SENTINEL",
            ))
            require(not any(marker.encode() in image for marker in PLANTED.values()),
                    "worker_staged_exif_sent_as_visible_image_metadata")
            rows.append({"mode": mode, "ordinal": ordinal, "pixel_sha256": digest(image), "png_type": prefix,
                         "dimensions": dimensions, "visible_context_sha256": digest(context[0].encode()) if context else None,
                         "context_parts": len(context), "known_scan_context": context == [SCAN_TEXT],
                         "forbidden_context": leaked, "request_sha256": digest(message), "request_bytes": len(message),
                         "prompt_sha256": digest(user[0]["text"].encode()),
                         "system_sha256": digest(body["messages"][0]["content"].encode())})
            if mode == "scan":
                answer = {"text": SCAN_TEXT if ordinal == 1 else "", "claims": [], "credits": []}
            else:
                answer = {"kind": "scene", "summary": "", "prose": DESC,
                          "nodes": [], "edges": [], "callouts": [], "chart": {"unit": "", "categories": [], "series": []}}
            reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}]}
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield http.server_port, rows
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def visual_results(trace, rows, report, independent):
    ledger = report["image"]["visual"]
    sent = [row for row in ledger if row.get("requests")]
    require(len(rows) == len(sent) == len(log_rows(trace, "PAGE_MODEL_STARTED")),
            "actual_role_transport_not_correlated_with_page_trace")
    for row, from_receipt in zip(rows, sent, strict=True):
        ordinal, mode = from_receipt["picture"], from_receipt["mode"]
        require((ordinal, mode, row["pixel_sha256"], row["dimensions"]) ==
                (row["ordinal"], row["mode"], digest(independent[ordinal]), from_receipt["dimensions"])
                and row["png_type"] == "data:image/png;base64" and not row["forbidden_context"]
                and row["pixel_sha256"] == from_receipt["pixel_sha256"]
                and row["visible_context_sha256"] == from_receipt.get("context_sha256"),
                "visual_role_scope_context_or_raster_changed")
        if mode == "scan" or ordinal != 1:
            require(not row["context_parts"], "scan_or_abstained_ordinal_borrowed_transcription")
        else:
            require(row["known_scan_context"], "describe_lost_its_accepted_same_ordinal_scan")
    return {"requests": rows, "local_count": len(rows), "external_count": 0, "outcomes": ledger}


def configure(args, directory, case, arm, control, port):
    env = local_environment()
    if args.runtime_source:
        env["PYTHONPATH"] = str(args.runtime_source)
    backing = None
    if arm == "candidate":
        backing = directory / "candidate"
        backing.mkdir()
        manifest = {} if control == "unlisted" else {
            case.sha: {"kind": "docx" if control == "wrong-manifest-kind" else "image", "mode": "local-image"},
        }
        write_json(backing / "allow.json", manifest)
        worker = args.worker
        if control == "unavailable-worker":
            worker = directory / "unavailable-python"
        if control in {"reserved-marker", "zero-proposals", "bad-box", "bad-pixel-binding", "replace-after-worker"}:
            worker = directory / "worker-observer"
            mutations = {
                "reserved-marker": '''text = next(item for item in reply["items"] if item["kind"] == "paragraph")
text["text"] += " and literal mdfy-v3-0- embedded in ordinary prose."''',
                "zero-proposals": 'reply["chunks"] = []',
                "bad-box": 'reply["items"][0]["location"]["bbox"]["l"] = -100',
                "bad-pixel-binding": 'reply["metrics"]["transport_sha256"] = "0" * 64',
                "replace-after-worker": f'''host = Path({str(directory / 'blob')!r})
new = host.with_name("replacement")
new.write_bytes(b"Changed fictional source")
new.replace(host)''',
            }
            worker_script(worker, args.worker, f"""import json
from pathlib import Path
import subprocess
import sys
run = subprocess.run([sys.executable, *sys.argv[1:]], input=sys.stdin.buffer.read(), capture_output=True)
sys.stderr.buffer.write(run.stderr)
if run.returncode:
    sys.exit(run.returncode)
reply = json.loads(run.stdout)
{mutations[control]}
sys.stdout.write(json.dumps(reply))
""")
        env.update(MEMORY_OS_T325_DIRECTORY=str(backing), MEMORY_OS_T325_PYTHON=str(worker),
                   MEMORY_OS_T325_TOKENIZER=str(args.tokenizer))
    if control in {"restricted", "page-limited"}:
        env.update(MEMORY_OS_RESTRICT_MODEL_ACCESS="1", MEMORY_OS_ALLOWED_SHA256=case.sha,
                   MEMORY_OS_ALLOWED_MODEL=MODEL)
        if control == "page-limited":
            env["MEMORY_OS_ALLOWED_PAGES"] = "1"
    if port is not None:
        config = directory / "models.toml"
        config.write_text(f"""version = 1

[instance]
layer = "synthetic"

[providers.ledger]
protocol = "chat-completions"
locality = "local"
base_url = "http://127.0.0.1:{port}/v1"

[jobs.read_pages]
use = ["ledger:{MODEL}"]
language = "en"
""")
        env["KOS_MODELS_CONFIG"] = str(config)
    return env, backing


def validate_receipt(directory, backing, note, commit, case, previous):
    from memory_os.converters.docling_image_trial import read_receipt

    epoch, unit, sha = commit["epoch"], commit["unit"], case.sha
    path = backing / f"{sha}.{epoch}.json"
    raw = path.read_bytes()
    report = json.loads(raw)
    provenance = commit["provenance"]
    require(digest(raw) == provenance["comparison_receipt_sha256"]
            and (report["source_sha256"], report["epoch"], report["unit"], report["kind"], report["mode"]) ==
            (sha, epoch, unit, "image", "local-image"), "image_receipt_not_bound_to_saved_unit")
    require(read_receipt(backing, sha, epoch, unit, note["markdown"], provenance) == report, "receipt_read_mismatch")
    confirm_refusal(lambda: read_receipt(backing, sha, epoch, unit + "-earlier", note["markdown"], provenance),
                    "comparison_image_receipt_invalid")
    if previous:
        old = (backing / f"{sha}.{previous['epoch']}.json").read_bytes()
        tampered = directory / "candidate-stale"
        tampered.mkdir()
        (tampered / path.name).write_bytes(old)
        confirm_refusal(lambda: read_receipt(tampered, sha, epoch, unit, note["markdown"], provenance),
                        "comparison_image_receipt_invalid")
    if case.cut_variant:
        for name, mutate in {
            "unit": lambda data: data["items"][1]["location"].update(picture=2),
            "range": lambda data: data["items"][1].update(end_byte=1),
            "raster": lambda data: data["image"]["pixels"]["1"].update(sha256="0" * 64),
        }.items():
            bad = deepcopy(report)
            mutate(bad)
            tampered = directory / f"changed-{name}"
            tampered.mkdir()
            write_json(tampered / path.name, bad)
            confirm_refusal(lambda: read_receipt(tampered, sha, epoch, unit, note["markdown"], provenance),
                            "comparison_image_receipt_invalid")
    (directory / "item-map.json").write_bytes(raw)
    return report


def assert_header(header, original, case):
    require(header["sha256"] == case.sha and header["size_bytes"] == case.facts["size_bytes"]
            and header["kind"] == "image", "published_note_misidentified_original_bytes")
    for name in ("media_type", "picture_format", "captured_at"):
        if name in case.facts:
            require(header.get(name) == case.facts[name], f"published_header_differs_{name}")
    if "frames_ignored" in case.facts:
        require(header.get("frames_ignored", 0) == case.facts["frames_ignored"], "ignored_frame_count_changed")
    expected = case.facts.get("units")
    observed = header["pictures"]
    if expected:
        require(observed == [{"picture": n, "width": size[0], "height": size[1]} for n, size in enumerate(expected, 1)],
                "displayed_image_dimensions_or_ordinals_changed")
    require(not any(marker in original for marker in (*PLANTED.values(), CAPTURED)), "discarded_metadata_leaked_into_body")


def reason_expected(case, selected, control):
    controls = {
        "unavailable-worker": "comparison_runtime_unavailable",
        "replace-after-worker": "source_changed",
        "bad-box": "comparison_image_geometry_invalid",
        "bad-pixel-binding": "comparison_image_binding_invalid",
    }
    if control in controls:
        return controls[control]
    if selected and "candidate_reason" in case.facts:
        return case.facts["candidate_reason"]
    return case.facts.get("reason") if "units" not in case.facts else None


def verify_attempt(args, api, case, directory, blob, backing, previous, arm, control, rows):
    directory.mkdir()
    log_path = directory.parent / "service.log"
    offset = log_path.stat().st_size
    sampler = RssSampler(api.process.pid, args.interval)
    started = monotonic()
    sha = case.sha
    result = {"fixture": case.key, "name": case.path.name, "arm": arm, "control": control, "sha256": sha,
              "temperature": directory.name, "service_pid": api.process.pid, "startup_ms": api.startup_ms if not previous else None,
              "consumer": {"status": "held", "reason": "no_actual_consumer_run"}, "external_visual_requests": 0}
    try:
        with sampler:
            require(fingerprint(blob) == sha, "input_changed_before_submission")
            submitted = (api.call("POST", f"/v1/notes/{sha}/again", {"wait_seconds": 0}) if previous
                         else submit(api, blob, sha, "image"))
            state = api.final(sha, previous["epoch"] if previous else None, args.timeout)
        result["wall_ms"] = ms(started)
        changes = api.changes(sha)
        log = api.call("GET", f"/v1/notes/{sha}/log")
        for label, value in (("submission", submitted), ("http-result", state), ("changes", changes), ("item-log", log)):
            write_json(directory / f"{label}.json", value)
        facts = inspect_sqlite(directory.parent / "instance", state, changes, log, previous, directory)
        result.update(epoch=facts["epoch"], unit=facts["unit"], route=facts["route"], operation=submitted["operation"],
                      conversion=facts["committed_convert"], conversion_ms=facts["conversion_ms"], reason=state["stages"]["convert"].get("reason"))
        require(facts["kind"] == "image" and state["sha256"] == sha
                and facts["source_path_sha256"] == digest(str(blob).encode()), "extensionless_image_intake_identity_changed")
        trace = log_path.read_bytes()[offset:].decode()
        trace_private(trace, api, blob)
        if not previous:
            one_log(trace, "SOURCE_CHECKED", operation=submitted["operation"], sha256=sha, format="image")
            one_log(trace, "SOURCE_VERIFIED", operation=submitted["operation"], sha256=sha)
        selected = arm == "candidate" and control not in {"restricted", "page-limited", "unlisted", "wrong-manifest-kind"}
        require(bool(log_rows(trace, "DOCLING_COMPARISON_SELECTED")) == selected, "image_trial_selected_in_wrong_scope")
        starts = log_rows(trace, "DOCLING_COMPARISON_IMAGE_WORKER")
        art = (backing / f"{sha}.{facts['epoch']}.json") if backing else None
        if selected:
            one_log(trace, "DOCLING_COMPARISON_SELECTED", mode="local-image", sha256=sha,
                    epoch=facts["epoch"], unit=facts["unit"])
        else:
            require(not starts and not log_rows(trace, "DOCLING_COMPARISON_IMAGE_PREFLIGHT")
                    and (not art or not art.exists()), "ordinary_route_touched_candidate_worker_or_staged_receipt")
        expected = reason_expected(case, selected, control)
        note = state["note"]
        if expected:
            require(not note and result["reason"] == expected and (not art or not art.exists())
                    and not rows and not log_rows(trace, "PAGE_MODEL_STARTED"),
                    f"expected_{expected}_observed_{result['reason']}")
            worker_controls = {"unavailable-worker", "replace-after-worker", "bad-box", "bad-pixel-binding"}
            require((len(starts) == 1) if control in worker_controls else not starts, "failed_image_boundary_worker_count_changed")
            result["disposition"] = "held" if expected.startswith("comparison_image_") and control not in worker_controls else "refused"
            if expected == "comparison_image_raster_limit":
                sizes = [original_png(case, ordinal)[1].size for ordinal in range(1, len(case.facts["units"]) + 1)]
                charges = []
                for size in sizes:
                    try:
                        charges.append(independent_charge(*size))
                    except SystemExit:
                        charges.append(None)
                require(any(c is None or c > 300_000_000 for c in charges),
                        "candidate_image_preflight_differs_from_independent_allocation")
                result["guard"] = {"normalized_dimensions": sizes, "charges": charges, "worker_starts": 0}

        else:
            require(note and facts["committed_convert"] == "done", f"unreadable_image_base_{result['reason']}")
            body = independent_envelope(note)
            header = note["header"]
            assert_header(header, body.decode(), case)
            require(header["converter"] == (CANDIDATE if selected else "pillow"), "image_reader_mislabeled")
            (directory / "SOURCE").write_bytes(body)
            (directory / "CONVERSION.md").write_bytes(note["markdown"].encode())
            result.update(note_sha256=note["sha256"], body_sha256=digest(body), body_bytes=len(body),
                          reader=header["converter"], disposition="converted")
            if selected:
                report = validate_receipt(directory, backing, note, facts, case, previous)
                layout = None
                if starts:
                    pins = {key: report["versions"][key] for key in (
                        "docling-parse", "onnxruntime", "rapidocr", "layout_revision", "table_revision", "pdf_artifact_sha256",
                    )}
                    layout = digest(json.dumps(pins, sort_keys=True, separators=(",", ":")).encode())
                    require(layout == PINNED_LAYOUT_OCR, "worker_layout_or_ocr_assets_changed")
                require(report["metrics"]["worker_starts"] == len(starts)
                        and report["metrics"]["worker_egress"]["requests"] == 0
                        and (not starts or report["versions"]["docling"] == "2.99.0"
                             and report["versions"]["docling-core"] == "2.82.0"
                             and report["versions"]["tokenizer_sha256"] == fingerprint(args.tokenizer)),
                        "worker_egress_pin_or_invocation_count_changed")
                independent = read_pixels(case, report, directory)
                mapping = inspect_items(case, body, report)
                write_json(directory / "original-location-check.json", mapping)
                if report["chunks"]:
                    write_json(directory / "CHUNKS", report["chunks"])
                result["structural"] = assembler_replay(args, directory, body, report, mapping)
                if rows is not None:
                    result["visual"] = visual_results(trace, rows, report, independent)
                on_decode = case.facts.get("reason")
                if on_decode:
                    require(report["image"]["unread"] == {"1": on_decode} and len(starts) == 0,
                            "corrupt_pixel_unit_reached_ocr_or_borrowed_content")
                result.update(handoff=report["status"], versions=report["versions"], layout_ocr_sha256=layout,
                              pixels=report["image"]["pixels"], worker_ms=report["metrics"]["worker_ms"],
                              worker_starts=report["metrics"]["worker_starts"], receipt_sha256=fingerprint(directory / "item-map.json"))
            elif rows is not None:
                require(not rows, "restricted_unconfigured_page_role_reached_ledger")
        if rows is None:
            require(not log_rows(trace, "PAGE_MODEL_STARTED"), "default_no_model_case_dispatched_an_image")
        result["verified"] = True
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, sqlite3.Error, ComparisonError) as error:
        result.update(verified=False, problem=str(error))
    finally:
        (directory / "conversion.log").write_bytes(log_path.read_bytes()[offset:])
        result["rss"] = sampler.report()
        write_json(directory / "receipt.json", result)
    print(json.dumps({key: result.get(key) for key in ("fixture", "arm", "control", "temperature", "verified", "reason", "handoff", "problem")}),
          flush=True)
    return result


def exercise(args, case, arm, control=None, visual=False):
    category = "controls" if control else "ledger" if visual else "matrix"
    directory = args.work / category / case.key / (control or arm)
    directory.mkdir(parents=True)
    blob = directory / "blob"
    blob.write_bytes(case.path.read_bytes())
    results = []
    with (picture_ledger() if visual else nullcontext((None, []))) as (port, ledger):
        environment, backing = configure(args, directory, case, arm, control, port)
        try:
            with service(directory, environment) as api:
                authenticate(api)
                status = api.call("GET", "/v1/status")
                require(not status["models"]["text"] and bool(status["models"]["page"]) == visual, "unexpected_visual_or_enrich_role")
                write_json(directory / "status.json", status)
                if control == "wrong-digest":
                    return digest_control(api, case, blob, directory)
                previous = None
                temperatures = ("cold", "warm") if not (control or visual or args.cold_only) else ("cold",)
                for name in temperatures:
                    if previous and "epoch" not in previous:
                        break
                    previous = verify_attempt(args, api, case, directory / name, blob, backing, previous, arm, control,
                                              ledger if visual else None)
                    results.append(previous)
            if visual and previous and previous["verified"] and previous.get("disposition") == "converted" and not control:
                count = len(ledger)
                with service(directory, environment, replay=True) as api:
                    replay = api.call("GET", f"/v1/notes/{case.sha}")
                    require(replay["note"]["sha256"] == previous["note_sha256"] and len(ledger) == count,
                            "saved_image_replay_dispatched_or_changed_note")
                write_json(directory / "historical-replay.json", {"note_sha256": replay["note"]["sha256"], "new_requests": 0})
        except (ComparisonError, OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
            result = {"fixture": case.key, "arm": arm, "control": control, "verified": False, "problem": str(error)}
            results.append(result)
            write_json(directory / "service-failure.json", result)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    for name in ("worker", "tokenizer", "assembler", "mixed"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--runtime-source", type=Path)
    parser.add_argument("--arm", choices=ARMS)
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("--ledger", action="store_true")
    parser.add_argument("--cold-only", action="store_true")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=245)
    parser.add_argument("--interval", type=float, default=.05)
    args = parser.parse_args()
    for name in ("work", "tokenizer", "assembler", "mixed", "runtime_source"):
        if path := getattr(args, name):
            setattr(args, name, path.resolve())
    args.worker = args.worker.absolute()
    if args.runtime_source:
        import memory_os
        require(Path(memory_os.__file__).resolve().parent.parent == args.runtime_source, "parent_not_using_pinned_image_runtime")
    args.work.mkdir(parents=True)
    cases = make_cases(args)
    if unknown := set(args.only) - cases.keys():
        parser.error(f"unknown cases: {', '.join(sorted(unknown))}")
    hints = host_admission(cases)
    before = runtime_facts(args)
    enforcement = test_network_denial(args.worker) if args.arm != "reference" else None
    matrix = [(case, arm) for key, case in cases.items() for arm in ARMS
              if (not args.only or key in args.only) and (not args.arm or arm == args.arm)]
    jobs = [(case, arm, None, False) for case, arm in matrix]
    if args.controls:
        jobs.extend((cases["mixed"], "candidate", control, control in {"reserved-marker", "replace-after-worker",
                                                                       "bad-box", "bad-pixel-binding"})
                    for control in CONTROLS)
    if args.ledger:
        jobs.append((cases["scan.tif"], "candidate", None, True))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = [result for batch in pool.map(lambda argv: exercise(args, *argv), jobs) for result in batch]
    after = runtime_facts(args)
    stable = before == after and all(fingerprint(case.path) == case.sha for case in cases.values())
    failures = [result for result in results if not result.get("verified")]
    write_json(args.work / "run.json", {
        "acceptance": "SPEC-087", "fingerprints": before, "ending_fingerprints": after, "stable": stable,
        "host_filename_hints": hints, "network_denial": enforcement, "external_visual": {"status": "held", "requests": 0},
        "failed_checks": len(failures), "results": results,
    })
    return 1 if failures or not stable else 0


if __name__ == "__main__":
    sys.exit(main())
