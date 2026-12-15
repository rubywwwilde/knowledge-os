"""Exercise SPEC-086 through authenticated loopback HTTP and read SQLite separately.

The pinned worker and its model weights stay offline. An optional local role records
visual dispatch. Archived downstream output is inspected without running a consumer.
"""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from html import unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from math import ceil, prod
from pathlib import Path
import posixpath
import re
import shutil
import sqlite3
import subprocess
import sys
from threading import Thread
from time import monotonic
from uuid import uuid4
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image

from check_docling_comparison import (
    ARMS, ROOT, ComparisonError, RssSampler, bytes_in_source, check_out, digest, fingerprint,
    inspect_handoff, local_environment, markdown_boundaries, module_fingerprint, ms, ordered_literals,
    read_json, require, score, service, write_json,
)
from check_docling_delimited_comparison import confirm_refusal, database, inspect_sqlite, log_rows
from check_docling_text_comparison import independent_envelope, one_log, submit, test_network_denial, worker_script
from check_docling_web_comparison import authenticate, digest_control
from docling_office_fixtures import MAIN_TYPES, VBA_MARKER, cases

MODEL = "office-picture-ledger"
CANDIDATE = "docling-comparison"
OOXML_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
OOXML_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
OOXML_X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
OOXML_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
OOXML_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WORK_MARKER = b"mdfy-v3-0-"


def host_hints(fixtures):
    script = """import { hintOfName } from "./src/FolderWatch.ts";
const names = JSON.parse(process.argv[1]);
console.log(JSON.stringify(Object.fromEntries(names.map(name => [name, hintOfName(name) ?? null]))));
"""
    names = [fixture.name for fixture in fixtures]
    run = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps([*names, "extensionless"])],
                         cwd=ROOT.parent / "server", env=local_environment(), capture_output=True, check=True,
                         text=True, timeout=20)
    result = json.loads(run.stdout)
    # The PDF route is inferred from its signature, independently of its filename or any other host hint.
    require(result.pop("extensionless", "missing") is None and all(
        result.get(fixture.name) == (None if fixture.kind == "pdf" else fixture.kind) for fixture in fixtures
    ), "host_format_map_or_pdf_precedence_changed")
    return result


def fingerprint_runtime(args):
    module = module_fingerprint()
    if args.runtime_source:
        files = [("src/" + str(path.relative_to(args.runtime_source)), fingerprint(path))
                 for path in sorted((args.runtime_source / "memory_os").rglob("*.py"))]
        module = digest(json.dumps(files, ensure_ascii=False).encode())
    sources = [
        Path(__file__), Path(__file__).with_name("docling_office_fixtures.py"),
        Path(__file__).with_name("check_docling_comparison.py"), ROOT.parent / "server/src/FolderWatch.ts",
        args.assembler / "assemble_out.py", args.assembler / "check-structured.py",
    ]
    return {"module": module, "worker": fingerprint(args.worker), "tokenizer": fingerprint(args.tokenizer),
            "files": {path.name: fingerprint(path) for path in sources}}


def frozen(args):
    fixtures = {fixture.key: fixture for fixture in cases(args.frozen, args.broad)}
    originals = args.work / "originals"
    originals.mkdir()
    paths, manifest = {}, {}
    for key, fixture in fixtures.items():
        path = originals / fixture.name
        path.write_bytes(fixture.raw)
        paths[key] = path
        manifest[key] = {name: value for name, value in vars(fixture).items() if name != "raw"} | {
            "sha256": fixture.sha, "bytes": len(fixture.raw), "kind": fixture.kind,
        }
    write_json(args.work / "fixture-manifest.json", manifest)
    return fixtures, paths


@contextmanager
def picture_ledger(answer):
    rows = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            data = self.rfile.read(int(self.headers["Content-Length"]))
            request = json.loads(data)
            content = request["messages"][-1]["content"]
            text = [part["text"] for part in content if part["type"] == "text"]
            images = [part["image_url"]["url"] for part in content if part["type"] == "image_url"]
            require(request["model"] == MODEL and len(images) == 1 and 1 <= len(text) <= 2,
                    "unexpected_local_picture_body")
            prefix, pixels = images[0].split(",", 1)
            raster = base64.b64decode(pixels, validate=True)
            with Image.open(BytesIO(raster)) as image:
                dimensions = list(image.size)
            context = text[-1] if len(text) == 2 else ""
            context_source = context.partition("\n")[2] if context else ""
            rows.append({
                "request_sha256": digest(data), "request_bytes": len(data), "raster_sha256": digest(raster),
                "media_type": prefix.removeprefix("data:").removesuffix(";base64"), "dimensions": dimensions,
                "context_sha256": digest(context.encode()) if context else None, "context_bytes": len(context.encode()),
                "bound_native_context_sha256": digest(context_source.encode()),
                "context_contains_pixel_answer": answer.casefold() in context.casefold(),
                "context_contains_bycatch": any(word in context for word in (
                    "Speaker memo", "Hidden row marker", "No hidden current value", "Omitted document header",
                    VBA_MARKER.decode(), "Deleted figure discussion", "Hidden worksheet marker",
                )),
                "prompt_sha256": digest(text[0].encode()), "system_sha256": digest(request["messages"][0]["content"].encode()),
                "model": MODEL,
            })
            reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
                {"text": answer, "claims": [], "credits": []})}}]}
            payload = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield http.server_port, rows
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def xml_parts(raw):
    with ZipFile(BytesIO(raw)) as package:
        return {name: package.read(name) for name in package.namelist()}


def relationships(parts, part):
    directory, basename = posixpath.split(part)
    data = parts.get(posixpath.join(directory, "_rels", basename + ".rels"))
    return {node.attrib["Id"]: node.attrib for node in ElementTree.fromstring(data)} if data else {}


def relationship_target(part, rel):
    if rel.get("TargetMode") == "External":
        return None
    target = rel["Target"]
    return target[1:] if target.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(part), target))


def original_office(fixture):
    parts = xml_parts(fixture.raw)
    relationships_root = relationships(parts, "")
    main = next(relationship_target("", rel) for rel in relationships_root.values()
                if rel["Type"].endswith("/officeDocument"))
    doc = ElementTree.fromstring(parts[main])
    rels = relationships(parts, main)
    if fixture.kind == "docx":
        paragraphs = []
        for paragraph, node in enumerate(doc.iter(OOXML_W + "p"), 1):
            drawings = []
            for order, draw in enumerate(node.iter(OOXML_A + "blip"), 1):
                entry = draw.attrib.get(OOXML_R + "embed") or draw.attrib.get(OOXML_R + "link")
                target = relationship_target(main, rels[entry]) if entry in rels else None
                drawings.append({"part": target, "raw_sha256": digest(parts[target]) if target in parts else None,
                                 "paragraph": paragraph, "drawing": order})
            paragraphs.append(drawings)
        return {"main": main, "paragraphs": paragraphs, "parts": parts}
    kind, ns, tag = ("slide", OOXML_P, "sldId") if fixture.kind == "pptx" else ("sheet", OOXML_X, "sheet")
    sections = {}
    for ordinal, node in enumerate(doc.iter(ns + tag), 1):
        part = relationship_target(main, rels[node.attrib[OOXML_R + "id"]])
        child = ElementTree.fromstring(parts[part])
        section = {kind: ordinal, "part": part}
        if kind == "slide":
            section["hidden"] = child.attrib.get("show") == "0"
            section["shapes"] = {shape.attrib["id"] for shape in child.iter(ns + "cNvPr")}
            section["notes"] = next((relationship_target(part, entry) for entry in relationships(parts, part).values()
                                     if entry["Type"].endswith("/notesSlide")), None)
        else:
            section.update(name=node.attrib["name"], visibility=node.attrib.get("state", "visible"),
                           original_cells={cell.attrib.get("r"): cell for cell in child.iter(ns + "c")})
        sections[ordinal] = section
    return {"main": main, "sections": sections, "parts": parts}


def independent_geometry(original):
    # Poppler checks effective page metadata independently of the worker's PDFium.
    run = subprocess.run(["pdfinfo", "-f", "1", "-l", "128", "-box", "-"], input=original, capture_output=True,
                         check=True, timeout=20, env=local_environment())
    data = run.stdout.decode()
    count = int(re.search(r"(?m)^Pages:\s+(\d+)$", data)[1])
    crops = {int(number): tuple(map(float, (left, top, right, bottom))) for number, left, top, right, bottom in
             re.findall(r"(?m)^Page\s+(\d+) CropBox:\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)", data)}
    rotations = {int(number): int(rotation) for number, rotation in
                 re.findall(r"(?m)^Page\s+(\d+) rot:\s+(\d+)", data)}
    results = []
    for ordinal in range(1, count + 1):
        left, bottom, right, top = crops[ordinal]
        rotation = rotations[ordinal]
        width, height = (top - bottom, right - left) if rotation in (90, 270) else (right - left, top - bottom)
        require(0 < width < 100_000 and 0 < height < 100_000, "independent_pdf_box_unusable")
        sizes = [{"scale": scale, "output": [ceil(width * scale), ceil(height * scale)],
                  "physical": [ceil(width * scale * 1.5), ceil(height * scale * 1.5)]}
                 for scale in (1, 2, 3)]
        results.append({"page": ordinal, "width": width, "height": height, "rotation": rotation, "scales": sizes})
    return results


def independent_preflight(fixture, report):
    guard = report["office"]["preflight"]
    if fixture.kind == "pdf":
        geometry = independent_geometry(fixture.raw)
        extremes = []
        retained_pixels, transient_pixels = 0, 0
        for page in geometry:
            for size in page["scales"]:
                retained_pixels += 2 * prod(size["output"])
                transient_pixels = max(transient_pixels, 4 * prod(size["physical"]))
                if max(size["physical"]) > 4096 or prod(size["physical"]) > 12_000_000:
                    extremes.append({"page": page["page"], **size})
        minimum_pixels = retained_pixels + transient_pixels
        if report.get("reason") == "comparison_office_pdf_geometry_unsupported":
            require(fixture.key == "pdf-escaped-userunit" and b"/User#55nit 2" in fixture.raw,
                    "guard_reported_unsupported_geometry_for_ordinary_fixture")
            return {"geometry": geometry, "refused_pdf_name": "UserUnit", "bitmap_allocations": 0}
        if not extremes:
            require(guard["render_lanes"] == 1 and guard["retained_pixels"] == retained_pixels
                    and guard["transient_pixels"] == transient_pixels and guard["pixels"] == minimum_pixels,
                    "single_lane_and_retained_page_reservation_differs")
        if fixture.key == "native-950":
            require(geometry[0]["width"] == geometry[0]["height"] == 950 and len(extremes) == 1
                    and extremes[0]["physical"] == [4275, 4275] and extremes[0]["output"] == [2850, 2850],
                    "native_950_guard_arithmetic_differs")
            # SPEC-117: the worker reads a copy scaled by the largest factor of three decimals whose renders fit the
            # raster limit (the area limit binds a square: 592,592 pt2 is a side of 769.8 pt, so 0.810), and the
            # receipt names both sizes.
            [scaled] = guard["scaled"]
            copy_page = guard["pages"][0]
            physical = copy_page["scales"][2]["physical"]
            require(scaled["page"] == 1 and scaled["factor"] == 0.81 and scaled["width"] == scaled["height"] == 950
                    and abs(scaled["copy_width"] - 950 * 0.81) < 0.01 and copy_page["width"] == scaled["copy_width"]
                    and copy_page["height"] == scaled["copy_height"]
                    and max(physical) <= 4096 and prod(physical) <= 12_000_000, "native_950_scaled_copy_differs")
        elif fixture.key == "pdf-total":
            require(not extremes and minimum_pixels > 96_000_000
                    and guard["pixels"] >= minimum_pixels and guard["raster_bytes"] > 384_000_000,
                    "book_raster_reservation_differs")
        elif not report.get("reason"):
            for expected, seen in zip(geometry, guard["pages"], strict=True):
                require(all(expected[key] == seen[key] for key in ("page", "width", "height", "rotation"))
                        and all(all(actual[key] == stated[key] for key in ("scale", "output", "physical"))
                                for actual, stated in zip(expected["scales"], seen["scales"], strict=True)),
                        "measured_pdf_page_geometry_differs")
            require(not extremes and guard["pixels"] >= minimum_pixels and guard["pixels"] <= 96_000_000
                    and guard["raster_bytes"] <= 384_000_000, "pdf_intermediate_bound_not_enforced")
        return {"geometry": geometry, "independent_byte_floor": 4 * minimum_pixels, "oversize": extremes}
    if fixture.kind == "xlsx":
        if not report.get("reason"):
            subtype = "xlsx" if fixture.alias == "xls" else fixture.alias
            require(guard["subtype"] == MAIN_TYPES[subtype], "workbook_original_subtype_changed")
        for oracle in fixture.coordinates:
            if "padded" in oracle:
                require(guard["padded"] == oracle["padded"] and guard["merged"] == oracle["merged"],
                        "workbook_padded_or_merged_rectangle_differs")
    return {}


def asset_observed(original, asset_dir, slot):
    raw = slot.get("raw_sha256")
    normalized = slot.get("normalized_sha256")
    if not normalized or original is None:
        return normalized
    if original and raw:
        part = slot["media_part"]
        require(digest(original["parts"][part]) == raw, "asset_owned_by_wrong_original_media_part")
    target = next((entry for entry in asset_dir.glob(f"{normalized}.*") if entry.is_file()), None)
    require(target is not None and digest(target.read_bytes()) == normalized, "published_asset_digest_or_path_missing")
    return normalized


def original_page(preflight, number):
    """The page as the person's file has it: the preflight's page, in the original's size when the worker read a scaled
    copy (SPEC-117 part 2: every location of the receipt is in the original's points)."""
    page = dict(preflight["pages"][number - 1])
    for entry in preflight.get("scaled", []):
        if entry["page"] == number:
            page.update(width=entry["width"], height=entry["height"])
    return page


def independently_map(fixture, body, report, assets):
    items = report["items"]
    package = original_office(fixture) if fixture.kind != "pdf" else None
    office = report["office"]
    slots = office.get("slots") or []
    normalized = [asset_observed(package, assets, slot) for slot in slots]
    require(len({item["id"] for item in items}) == len(items), "duplicate_original_item_identity")
    probes, starts = {}, {}
    prior_end = 0
    for item in items:
        view = bytes_in_source(body, item)
        require(item["start_byte"] >= prior_end, "unordered_office_item_intervals")
        prior_end = item["end_byte"]
        loc = item["location"]
        if fixture.kind == "pdf":
            if "page" in loc:
                page = original_page(office["preflight"], loc["page"])
                require(page["page"] == loc["page"], "wrong_pdf_document_page")
                box = loc.get("bbox")
                if isinstance(box, dict):
                    left, top, right, bottom = [box[key] for key in ("l", "t", "r", "b")]
                    require(-1 <= min(left,right) < max(left,right) <= page["width"]+1
                            and -1 <= min(top,bottom) < max(top,bottom) <= page["height"]+1,
                            "pdf_item_region_is_outside_original_page")
            continue
        if fixture.kind == "docx":
            paragraph = loc.get("paragraph")
            require(loc["part"] == package["main"] and 1 <= paragraph <= len(package["paragraphs"])
                    and "page" not in loc and "bbox" not in loc, "word_location_manufactured_or_out_of_range")
            for place in loc.get("placements", []):
                matches = [p for p in package["paragraphs"][paragraph - 1]
                           if p["raw_sha256"] == place["raw_sha256"] and p["part"] == place["media_part"]]
                require(matches and place["paragraph"] == paragraph, "word_picture_owned_by_wrong_paragraph_or_part")
                probes[f"word-paragraph-{paragraph}"] = place
            if fixture.key.startswith("word-inline") and paragraph in (2, 3):
                before, after = (("Left larch", "Right birch") if paragraph == 2
                                 else ("The spare housing", "Terminal pressure"))
                image = view.find("![")
                require(0 <= view.find(before) < image < view.find(after)
                        and item["start_byte"] in markdown_boundaries(body), "word_inline_asset_or_paragraph_boundary_changed")
            continue
        key = "slide" if fixture.kind == "pptx" else "sheet"
        ordinal = loc[key]
        source = package["sections"][ordinal]
        require(loc["part"] == source["part"], "wrong_original_section_relationship")
        starts.setdefault(ordinal, item["start_byte"])
        if key == "slide":
            require(loc["hidden"] == source["hidden"], "slide_hidden_state_changed")
            if shape := loc.get("shape_id", loc.get("shape")):
                require(str(shape) in source["shapes"], "slide_shape_has_foreign_owner")
            if notes := loc.get("notes_part"):
                require(notes == source["notes"], "speaker_note_borrowed_from_different_slide")
        else:
            require(loc["sheet_name"] == source["name"] and loc["visibility"] == source["visibility"],
                    "workbook_name_visibility_or_order_changed")
            for cell in loc.get("cells", []):
                address = cell["address"]
                require(addr := re.fullmatch(r"[A-Z]+[1-9][0-9]*", address), "invalid_original_cell_address")
                require(cell["owner"] == address or re.fullmatch(r"[A-Z]+[1-9][0-9]*", cell["owner"]),
                        "cell_owner_is_not_an_orignal_address")
                begin, end = cell["start_byte"], cell["end_byte"]
                require(item["start_byte"] <= begin <= end <= item["end_byte"], "cell_range_escapes_owner_table")
                probes[f"{ordinal}/{addr[0]}"] = {"display": unescape(body[begin:end].decode()), **cell}
    if fixture.kind in ("pptx", "xlsx"):
        require(list(starts) == list(package["sections"]), "empty_or_hidden_section_disappears_from_handoff")
    if fixture.kind == "xlsx":
        for case in fixture.coordinates:
            if "address" not in case:
                continue
            address = case["address"]
            cell = probes[f"{case['sheet']}/{address}"]
            owner = case.get("owner", address)
            display = case["display"] if owner == address else probes[f"{case['sheet']}/{owner}"]["display"]
            require(cell.get("owner") == owner and cell["display"] == display
                    and all(cell.get(flag) == case[flag] for flag in ("hidden_row", "hidden_column") if flag in case),
                    f"workbook_physical_display_or_merged_owner_differs_{address}")
        for case in fixture.coordinates:
            if "anchor" not in case:
                continue
            eligible = [slot for slot in slots if slot.get("sheet") == case["sheet"]
                        and slot.get("occurrence") == case["occurrence"]]
            require(len(eligible) == 1 and eligible[0].get("address") == case["anchor"]
                    and eligible[0].get("end_address") == case["end_anchor"], "drawing_anchor_moved_or_invented")
    if fixture.key == "deck-ordered":
        for section in fixture.sections:
            note = section["note"]
            if note:
                candidates = [item for item in items if item["location"]["slide"] == section["slide"]
                              and note in bytes_in_source(body, item)]
                require(len(candidates) == 1 and body.count(note.encode()) == 1, "speaker_note_repeated_or_moved")
    if fixture.kind == "pdf" and fixture.coordinates:
        evidence = []
        for case in fixture.coordinates:
            expected = case["bbox"]
            landmark = case.get("kind", "picture")
            observed = [item["location"] for item in items if item["kind"] == "table"] if landmark == "table" else slots
            cases = []
            for slot in observed:
                location = slot.get("location") or slot
                if location.get("page") != case["page"] or not (box := location.get("bbox")):
                    continue
                if isinstance(box, dict):
                    left, top, right, bottom = (box[key] for key in ("l","t","r","b"))
                    if str(box.get("coord_origin", "")).upper().endswith("BOTTOMLEFT"):
                        height = original_page(office["preflight"], case["page"])["height"]
                        top, bottom = height - top, height - bottom
                    box = [min(left, right), min(top, bottom), max(left, right), max(top, bottom)]
                match = all(abs(a-b) <= case["tolerance_pt"] for a, b in zip(box, expected, strict=True))
                cases.append({"kind": landmark, "page": case["page"], "expected": expected,
                              "observed": box, "within_tolerance": match})
            require(any(item["within_tolerance"] for item in cases), f"pdf_{landmark}_geometry_not_in_frozen_region")
            evidence.extend(cases)
        probes["physical_region_comparison"] = evidence
    return {"independent_locations": probes, "section_starts": starts, "asset_digests": normalized}


def assembler_replays(args, attempt_dir, body, report, mapped):
    sys.path.insert(0, str(args.assembler))
    try:
        from assemble_out import assemble, boundary_plan
    finally:
        sys.path.remove(str(args.assembler))
    chunks = report["chunks"] or []
    plan = boundary_plan(body, chunks, markdown_boundaries)

    def proposal(starts):
        return json.dumps({"fields": {"doc_type": "document", "summary": "Synthetic inspection record."},
                           "fragment_starts": starts})

    if WORK_MARKER in body:
        require(report["status"] == "failed" and report["reason"] == "comparison_reserved_marker"
                and not chunks, "reserved_marker_candidate_handoff_not_refused")
        rejected = confirm_refusal(lambda: assemble(body, proposal([0]), plan),
                                   "empty source or marker namespace in use")
        return {"status": "refused", "reason": rejected}
    checks = inspect_handoff(body, report, True)
    required = plan["required_starts"]
    sections = list(mapped["section_starts"].values())
    require(set(sections) <= set(required), "assembler_dropped_original_slide_or_sheet_transition")
    out = assemble(body, proposal(required), plan)
    checked, recovered = check_out(body, out, chunks)
    require(checked["status"] == "pass" and recovered == body, "controlled_out_does_not_restore_note_bytes")
    foils = {}
    for start in sections[1:]:
        remaining = [offset for offset in required if offset != start]
        confirm_refusal(lambda: assemble(body, proposal(remaining), plan), "invalid fragment starts")
        crossing = assemble(body, proposal(remaining), {**plan, "required_starts": remaining})
        invalid, _ = check_out(body, crossing, chunks)
        require(invalid.get("reason") == "out_anchor_crosses_candidate_section", "strict_out_accepted_cross_section")
        foils[str(start)] = invalid["reason"]
    altered = out.replace(b"<!--mdfy-v3-0-close-f1-->\n", b"<!--mdfy-v3-0-close-f1-->\n\n", 1)
    invalid, _ = check_out(body, altered, chunks)
    require(invalid["status"] == "fail", "strict_out_accepted_an_unanchored_byte")
    damaged = deepcopy(report)
    damaged["markdown_sha256"] = "0" * 64
    confirm_refusal(lambda: inspect_handoff(body, damaged, True), "sidecar_source_body_digest_mismatch")
    (attempt_dir / "OUT.controlled").write_bytes(out)
    return {"status": "pass", "plan": plan, "inspector": checks, "strict": checked,
            "archived_consumer_requests": 0, "omitted_transitions_rejected": foils,
            "unanchored_separator_rejected": invalid["reason"]}


def historical_check(args, fixture, arm, attempt_dir, body, report):
    value = {"status": "held", "reason": "no_live_consumer_observation"}
    if not args.archive or fixture.key != "pdf-stress":
        return value
    path = args.archive / "pdf-stress" / arm / attempt_dir.name
    old_source, old_chunks, old_out = (path / name for name in ("SOURCE", "CHUNKS", "OUT"))
    value.update(prior_source_sha256=fingerprint(old_source), prior_chunks_sha256=fingerprint(old_chunks),
                 strict_validator_sha256=fingerprint(args.assembler / "check-structured.py"),
                 archived_out_sha256=fingerprint(old_out))
    if not old_source.exists() or not old_out.exists():
        return value
    checked, recovered = check_out(body, old_out.read_bytes(), (report or {}).get("chunks") or [])
    value.update(strict_current=checked, restored_exact=recovered == body, reason="consumer_dependency_identity_unverified")
    if digest(body) != fingerprint(old_source) or fingerprint(attempt_dir / "CHUNKS") != fingerprint(old_chunks):
        value["reason"] = "archived_consumer_inputs_differ"
    return value


def correlate_visual(fixture, recorded, trace, report):
    events = [line for line in trace.splitlines() if "][PAGE_MODEL_STARTED]" in line]
    require(len(recorded) == len(events), "transport_requests_do_not_match_operation_trace")
    slots = report["office"].get("slots", [])
    current = report["office"].get("requests", [])
    require(len(current) == len(recorded), "bound_request_census_differs_from_loopback")
    for request, event, bound in zip(recorded, events, current, strict=True):
        fields = dict(part.split("=", 1) for part in event.split() if "=" in part)
        ordinal = int(next(fields[key] for key in ("picture", "slide", "sheet", "page") if key in fields))
        unit_key = {"pptx": "slide", "xlsx": "sheet"}.get(fixture.kind, "picture")
        choices = [slot for slot in slots if slot.get(unit_key, slot.get("ordinal")) == ordinal
                   and slot.get("normalized_sha256") == request["raster_sha256"]]
        require(choices and bound["normalized_sha256"] == request["raster_sha256"]
                and bound["mode"] == fields["mode"] and bound["mime"] == request["media_type"],
                "picture_request_wrong_asset_or_occurrence")
        require(request["media_type"] == "image/png" and not request["context_contains_pixel_answer"]
                and not request["context_contains_bycatch"] and request["context_bytes"] <= 2048 * 4 + 100,
                "picture_context_contains_foreign_or_unbounded_material")
        require(bound["context_sha256"] == request["bound_native_context_sha256"], "picture_request_context_digest_differs")
        request.update(mode=fields["mode"], language=fields.get("language"), slot=choices[0], reported_outcome=bound["outcome"])
    return {"status": "pass" if recorded else "held", "reason": None if recorded else "no_local_visual_dispatch",
            "requests": recorded, "external_requests": 0}


def configure(args, directory, fixture, arm, control, visual):
    environment = local_environment()
    if args.runtime_source:
        environment["PYTHONPATH"] = str(args.runtime_source)
    backing, worker = None, args.worker
    if arm == "candidate" and fixture.kind is not None:
        backing = directory / "candidate"
        backing.mkdir()
        entry = {"kind": fixture.kind, "mode": "local-office"}
        write_json(backing / "allow.json", {} if control == "unlisted" else {fixture.sha: entry})
        if control == "unavailable-worker":
            worker = directory / "missing-worker"
        elif control in {"replace-after-read", "malformed-on-warm", "oversized-reply"}:
            worker = directory / "worker-wrapper"
            code = "import os,sys\nos.execv(sys.executable,[sys.executable,*sys.argv[1:]])"
            if control == "replace-after-read":
                location = directory / "intake" / "blob"
                code = f"""import os, sys
from pathlib import Path
source = Path({str(location)!r})
new = source.with_name("replacement")
new.write_bytes(b"Replaced fictional Office bytes")
new.replace(source)
os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
"""
            elif control == "oversized-reply":
                code = "import sys\nsys.stdin.buffer.read()\nsys.stdout.buffer.write(b'x' * (48*1024*1024+1))"
            worker_script(worker, args.worker, code)
        if fixture.alias in ("xlsm", "xltm") and control is None:
            worker = directory / "worker-input-observer"
            evidence = directory / "observed-workbook-transport.json"
            worker_script(worker, args.worker, f"""from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile
wire = sys.stdin.buffer.read()
with ZipFile(BytesIO(wire)) as package:
    names = package.namelist()
    code = [name for name in names if name.lower().endswith(".bin") or "vbaproject" in name.lower()]
summary = {{"sha256": sha256(wire).hexdigest(), "parts": len(names), "executable_parts": len(code)}}
Path({str(evidence)!r}).write_text(json.dumps(summary))
sys.exit(subprocess.run([sys.executable, *sys.argv[1:]], input=wire).returncode)
""")
        environment.update(MEMORY_OS_T325_DIRECTORY=str(backing), MEMORY_OS_T325_PYTHON=str(worker),
                           MEMORY_OS_T325_TOKENIZER=str(args.tokenizer))
    if control in {"restricted", "page-limited"}:
        environment.update(MEMORY_OS_RESTRICT_MODEL_ACCESS="1", MEMORY_OS_ALLOWED_SHA256=fixture.sha,
                           MEMORY_OS_ALLOWED_MODEL=MODEL)
        if control == "page-limited":
            environment["MEMORY_OS_ALLOWED_PAGES"] = "1"
    if visual is not None:
        config = directory / "models.toml"
        config.write_text(f"""version = 1

[instance]
layer = "synthetic"

[providers.ledger]
protocol = "chat-completions"
locality = "local"
base_url = "http://127.0.0.1:{visual}/v1"

[jobs.read_pages]
use = ["ledger:{MODEL}"]
language = "en"
""")
        environment["KOS_MODELS_CONFIG"] = str(config)
    return environment, backing, worker


def submit_original(api, fixture, path, control):
    hint = "docx" if control == "pdf-over-hint" else "xlsx" if control == "wrong-hint" else fixture.kind if fixture.kind != "pdf" else None
    if hint is not None:
        return submit(api, path, fixture.sha, hint)
    return api.call("POST", "/v1/notes", {"path": str(path), "expected_sha256": fixture.sha,
                    "submission_id": str(uuid4()), "wait_seconds": 0})


def expected_reason(fixture, candidate, control, previous):
    overrides = {
        "unavailable-worker": "comparison_runtime_unavailable",
        "replace-after-read": "source_changed",
        "wrong-hint": "xlsx_not_workbook",
        "malformed-on-warm": "comparison_reply_invalid" if previous else None,
        "oversized-reply": "comparison_reply_too_large",
    }
    return overrides.get(control, fixture.candidate_reason if candidate else fixture.reference_reason)


def check_terminal_reason(expected, actual):
    alternatives = {
        "malformed_pdf": {"comparison_result_invalid", "comparison_office_pdf_invalid"},
        "xlsx_malformed": {"comparison_office_sheet_merge_invalid", "xlsx_not_workbook"},
        "xlsx_not_workbook": {"xlsx_malformed", "format_mismatch", "unsupported_source"},
    }
    require(actual == expected or actual in alternatives.get(expected, set()),
            f"expected_{expected or 'conversion'}_observed_{actual}")


def durable_refusal(instance, snapshot, changes):
    with database(instance) as db:
        row = db.execute("SELECT item_id, kind, note, note_sha256, reason, epoch, convert FROM items WHERE sha256 = ?",
                         (snapshot["sha256"],)).fetchone()
    terminal = snapshot["stages"]["convert"]
    require(row is not None and row["kind"] == snapshot.get("kind", row["kind"]) and row["note"] is None
            and row["note_sha256"] is None and row["convert"] == terminal["state"] and row["reason"] == terminal["reason"]
            and row["epoch"] == snapshot["epoch"] and changes, "refusal_http_and_sqlite_disagree")
    return {"epoch": row["epoch"], "route": None, "unit": None, "kind": row["kind"], "provenance": None,
            "item_id": row["item_id"]}


def read_report(directory, backing, snapshot, commit, fixture):
    sha, epoch = fixture.sha, commit["epoch"]
    path = backing / f"{sha}.{epoch}.json"
    raw = path.read_bytes()
    report = json.loads(raw)
    (directory / "item-map.json").write_bytes(raw)
    require((report["source_sha256"], report["epoch"], report["unit"], report["kind"], report["mode"]) ==
            (sha, epoch, commit["unit"], fixture.kind, "local-office"), "candidate_receipt_detached_from_committed_attempt")
    note = snapshot["note"]
    if note:
        provenance = commit["provenance"]
        require(report["note_sha256"] == note["sha256"]
                and digest(raw) == provenance["comparison_receipt_sha256"], "office_receipt_not_bound_to_note_and_db")
        from memory_os.converters.docling_comparison import read_office_receipt
        require(read_office_receipt(backing, sha, epoch, commit["unit"], note["markdown"], provenance) == report,
                "office_receipt_failed_production_binding_check")
        reason = "comparison_office_receipt_invalid"
        confirm_refusal(lambda: read_office_receipt(backing, sha, epoch, commit["unit"] + "-old", note["markdown"], provenance),
                        reason)
        confirm_refusal(lambda: read_office_receipt(backing, sha, epoch, commit["unit"], note["markdown"] + "\n", provenance),
                        reason)
    assets = backing / f"{sha}.assets"
    mirror = directory / assets.name
    if assets.is_dir():
        shutil.copytree(assets, mirror)
    return report, mirror


def attempt(args, api, fixture, original, intake, directory, arm, control, backing, previous, ledger):
    directory.mkdir()
    log_path = directory.parent / "service.log"
    offset = log_path.stat().st_size
    started = monotonic()
    mode_expected = arm == "candidate" and fixture.kind and control not in {
        "unlisted", "restricted", "page-limited", "wrong-hint",
    }
    result = {"fixture": fixture.key, "name": fixture.name, "format": fixture.alias, "kind": fixture.kind,
              "source_sha256": fixture.sha, "arm": arm, "control": control, "temperature": directory.name,
              "service_pid": api.process.pid, "operation": None, "consumer": {"status": "held"}}
    sampler = RssSampler(api.process.pid, args.sample_interval)
    try:
        with sampler:
            require(intake.read_bytes() == fixture.raw, "source_changed_before_intake")
            submitted = (api.call("POST", f"/v1/notes/{fixture.sha}/again", {"wait_seconds": 0}) if previous
                         else submit_original(api, fixture, intake, control))
            snapshot = api.final(fixture.sha, previous["epoch"] if previous else None, args.timeout)
        result.update(operation=submitted["operation"], wall_ms=ms(started))
        changes = api.changes(fixture.sha)
        per_item = api.call("GET", f"/v1/notes/{fixture.sha}/log")
        for name, value in (("submission", submitted), ("http-result", snapshot), ("changes", changes), ("item-log", per_item)):
            write_json(directory / f"{name}.json", value)
        terminal = snapshot["stages"]["convert"]
        stages = any(row["change"] == "step_started" and row.get("step") == "convert" for row in changes)
        commit = (inspect_sqlite(directory.parent / "instance", snapshot, changes, per_item, previous, directory)
                  if stages else durable_refusal(directory.parent / "instance", snapshot, changes))
        result.update(epoch=commit["epoch"], unit=commit["unit"], route=commit["route"],
                      conversion=terminal["state"], reason=terminal.get("reason"))
        trace = log_path.read_bytes()[offset:].decode()
        require(str(intake) not in trace and api.token not in trace, "intake_path_or_credentials_in_trace")
        selected = bool(log_rows(trace, "DOCLING_COMPARISON_SELECTED"))
        require(selected == bool(mode_expected), "wrong_office_comparison_routing")
        if selected:
            one_log(trace, "DOCLING_COMPARISON_SELECTED", mode="local-office", sha256=fixture.sha,
                    epoch=commit["epoch"], unit=commit["unit"])
        note = snapshot["note"]
        report = mirror = None
        report_exists = backing and (backing / f"{fixture.sha}.{commit['epoch']}.json").is_file()
        if report_exists:
            report, mirror = read_report(directory, backing, snapshot, commit, fixture)
        expected = expected_reason(fixture, mode_expected, control, previous)
        if expected or not note:
            if report:
                result["receipt_sha256"] = fingerprint(directory / "item-map.json")
                if fixture.kind in {"pdf", "xlsx"} and (terminal.get("reason") or "").startswith(
                    ("comparison_office_pdf_", "comparison_office_sheet_grid_limit")
                ):
                    result["guard"] = independent_preflight(fixture, report)
            require(note is None and not log_rows(trace, "PAGE_MODEL_STARTED"), "unread_input_or_worker_failure_dispatched_visual")
            if mode_expected and expected in {"xlsx_limit", "xlsx_legacy_binary", "xlsx_malformed", "malformed_pdf"}:
                require(report and report["office"]["worker_starts"] == 0
                        and not log_rows(trace, "DOCLING_OFFICE_WORKER_START"), "malformed_office_input_started_worker")
            if expected and expected.startswith(("comparison_office_pdf_", "comparison_office_sheet_grid_limit")):
                require(report and report["office"]["worker_starts"] == 0 and not log_rows(trace, "DOCLING_OFFICE_WORKER_START")
                        and not log_rows(trace, "DOCLING_COMPARISON_EXTRACTED"), "preflight_hold_started_worker")
            check_terminal_reason(expected, terminal.get("reason"))
            result["disposition"] = "preflight_hold" if expected and expected.startswith("comparison_office_") else "refusal"
        else:
            body = independent_envelope(note)
            (directory / "SOURCE").write_bytes(body)
            (directory / "CONVERSION.md").write_bytes(note["markdown"].encode())
            require(note["header"]["sha256"] == fixture.sha and note["header"]["kind"] == fixture.kind
                    and note["header"]["size_bytes"] == len(fixture.raw), "committed_office_header_changes_original_identity")
            result.update(note_sha256=note["sha256"], body_sha256=digest(body), body_bytes=len(body),
                          converter=note["header"]["converter"])
            text = body.decode()
            scores = score(body, fixture.probes, directory / "SOURCE", original, report) if fixture.probes else {}
            result["oracle"] = {"present": {line: ordered_literals(text, [line]) for line in fixture.present},
                                "absent": {line: line not in text for line in fixture.absent}, "frozen": scores}
            if selected:
                require(report is not None and report["markdown_sha256"] == digest(body)
                        and note["header"]["converter"] == CANDIDATE, "successful_office_candidate_has_no_bound_receipt")
                versions = report["versions"]
                require(versions["docling"] == "2.99.0" and versions["docling-core"] == "2.82.0"
                        and versions["tokenizer_sha256"] == fingerprint(args.tokenizer), "worker_or_tokenizer_drift")
                result.update(receipt_sha256=fingerprint(directory / "item-map.json"), handoff=report["status"],
                              handoff_reason=report.get("reason"), versions=versions, metrics=report.get("metrics"))
                result["guard"] = independent_preflight(fixture, report)
                mapped = independently_map(fixture, body, report, mirror)
                write_json(directory / "independent-map.json", mapped)
                if report["chunks"]:
                    write_json(directory / "CHUNKS", report["chunks"])
                if report["status"] == "ready" or WORK_MARKER in body:
                    result["local_assembly"] = assembler_replays(args, directory, body, report, mapped)
                if ledger is not None:
                    result["visual"] = correlate_visual(fixture, ledger, trace, report)
            if ledger is None:
                require(not log_rows(trace, "PAGE_MODEL_STARTED"), "unconfigured_visual_role_was_called")
            result["consumer"] = historical_check(args, fixture, arm, directory, body, report)
            if fixture.kind == "xlsx" and fixture.alias in ("xlsm", "xltm") and report:
                observed = read_json(directory.parent / "observed-workbook-transport.json")
                require(VBA_MARKER not in body and observed["executable_parts"] == 0
                        and observed["sha256"] == report["metrics"]["transport_sha256"]
                        and report["office"]["preflight"]["census"]["macros"] == 1,
                        "macro_payload_survived_projection_or_census_lost")
                result["macro_transport"] = observed
            result["disposition"] = "converted"
            oracle_positive = all(result["oracle"]["present"].values()) and all(result["oracle"]["absent"].values())
            scores_complete = all(check["status"] == "pass" and all(status == "pass" for status in check.get("answers", {}).values())
                                  for check in scores.values())
            result["local_qualification"] = ("pass" if oracle_positive and scores_complete
                                              and (not selected or result["handoff"] == "ready") else "held")
        result["verified"] = True
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, sqlite3.Error, ComparisonError) as error:
        result.update(verified=False, problem=str(error))
    finally:
        (directory / "conversion.log").write_bytes(log_path.read_bytes()[offset:])
        result["rss"] = sampler.report()
        write_json(directory / "receipt.json", result)
    print(json.dumps({key: result.get(key) for key in ("fixture", "arm", "temperature", "control", "reason", "handoff",
                                                       "verified", "problem")}, ensure_ascii=False), flush=True)
    return result


def exercise(args, fixture, original, arm, control, use_ledger):
    category = "visual" if use_ledger else "routing" if control else "matrix"
    directory = args.work / category / fixture.key / (control or arm)
    directory.mkdir(parents=True)
    blob = directory / "intake" / "blob"
    blob.parent.mkdir()
    blob.write_bytes(fixture.raw)
    results = []
    with (picture_ledger(fixture.visual) if use_ledger else nullcontext((None, []))) as (port, requests):
        environment, backing, worker = configure(args, directory, fixture, arm, control, port)
        try:
            with service(directory, environment) as api:
                authenticate(api)
                status = api.call("GET", "/v1/status")
                require(not status["models"]["text"] and bool(status["models"]["page"]) == use_ledger,
                        "other_model_job_active_in_acceptance")
                write_json(directory / "status.json", status)
                if control == "wrong-digest":
                    return digest_control(api, fixture, blob, directory)
                previous = None
                retry = not args.cold_only and not use_ledger and (not control or control == "malformed-on-warm")
                for temperature in ("cold", "warm") if retry else ("cold",):
                    if previous and ("epoch" not in previous or previous["conversion"] in {"skipped", "unsupported"}):
                        break
                    if previous and control == "malformed-on-warm":
                        worker_script(worker, args.worker, "import sys\nsys.stdin.buffer.read()\nprint('{broken')")
                    previous = attempt(args, api, fixture, original, blob, directory / temperature, arm, control,
                                       backing, previous, requests if use_ledger else None)
                    results.append(previous)
                    if "conversion" not in previous:
                        break
            if use_ledger and previous and previous.get("verified") and previous.get("disposition") == "converted":
                request_count = len(requests)
                with service(directory, environment, replay=True) as reopened:
                    replayed = reopened.call("GET", f"/v1/notes/{fixture.sha}")
                require(replayed["note"]["sha256"] == previous["note_sha256"]
                        and request_count == len(requests), "reading_replayed_a_model_request_or_changed_note")
                write_json(directory / "replay.json", {"note_sha256": replayed["note"]["sha256"], "model_requests": 0})
        except (ComparisonError, OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
            result = {"fixture": fixture.key, "arm": arm, "control": control, "verified": False, "problem": str(error)}
            write_json(directory / "service-failure.json", result)
            results.append(result)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    for name in ("worker", "tokenizer", "assembler", "frozen", "broad"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--runtime-source", type=Path, help="immutable src directory also placed on PYTHONPATH")
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--arm", choices=ARMS)
    parser.add_argument("--ledger", action="store_true")
    parser.add_argument("--ledger-only", action="store_true")
    parser.add_argument("--routing", action="store_true")
    parser.add_argument("--cold-only", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=245)
    parser.add_argument("--sample-interval", type=float, default=.05)
    args = parser.parse_args()
    for name in ("work", "assembler", "tokenizer", "frozen", "broad", "archive", "runtime_source"):
        if path := getattr(args, name):
            setattr(args, name, path.resolve())
    args.worker = args.worker.absolute()
    if args.runtime_source:
        import memory_os
        require(Path(memory_os.__file__).resolve().parent.parent == args.runtime_source, "parent_python_not_using_pinned_source")
    args.work.mkdir(parents=True)
    fixtures, originals = frozen(args)
    if unknown := sorted(set(args.only) - fixtures.keys()):
        parser.error(f"unknown fixtures: {', '.join(unknown)}")
    hints = host_hints(fixtures.values())
    before = fingerprint_runtime(args)
    sandbox = test_network_denial(args.worker)
    work = []

    def add(fixture, arm, control=None, local_visuals=False):
        if (not args.only or fixture.key in args.only) and (args.arm is None or args.arm == arm):
            work.append((fixture, originals[fixture.key], arm, control, local_visuals))

    for fixture in fixtures.values():
        for arm in ARMS:
            if not args.ledger_only:
                add(fixture, arm)
        if fixture.visual and (args.ledger or args.ledger_only):
            add(fixture, "candidate", local_visuals=True)
    if args.routing:
        fixture = fixtures["word-frozen"]
        for control in ("unlisted", "restricted", "unavailable-worker", "replace-after-read", "wrong-hint",
                        "wrong-digest", "malformed-on-warm", "oversized-reply"):
            add(fixture, "candidate", control)
        for control in ("page-limited", "pdf-over-hint"):
            add(fixtures["pdf-digital"], "candidate", control)

    require(len(fixtures) == len(originals), "duplicate_fixture_identifier")
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        runs = pool.map(lambda entry: exercise(args, *entry), work)
        results = [attempt for batch in runs for attempt in batch]
    after = fingerprint_runtime(args)
    stable = before == after and all(fingerprint(path) == fixtures[key].sha for key, path in originals.items())
    failures = [result for result in results if not result.get("verified")]
    write_json(args.work / "run.json", {
        "acceptance": "SPEC-086", "fingerprints": before, "ending_fingerprints": after, "stable": stable,
        "host_filename_hints": hints,
        "worker_network_probe": sandbox, "results": results, "failed_checks": len(failures),
        "external_visual": {"status": "held", "reason": "local_ledger_only", "requests": 0},
    })
    return 1 if failures or not stable else 0


if __name__ == "__main__":
    sys.exit(main())
