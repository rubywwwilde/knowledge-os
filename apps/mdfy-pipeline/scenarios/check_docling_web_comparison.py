"""Exercise SPEC-085 over authenticated HTTP and read SQLite independently.

Use an empty evidence path, the pinned worker/tokenizer and the original fictional
book. All picture calls use an isolated loopback ledger. No Harness process runs.
"""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from copy import deepcopy
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import subprocess
import sys
from threading import Thread
from time import monotonic
from urllib.parse import unquote_to_bytes, urlsplit
from uuid import uuid4
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image

from check_docling_comparison import (
    ARMS, MARKDOWN, ROOT, ComparisonError, RssSampler, bytes_in_source, check_out, digest, fingerprint,
    inspect_handoff, local_environment, markdown_boundaries, module_fingerprint, ms, ordered_literals,
    read_json, require, score, service, write_json,
)
from check_docling_delimited_comparison import (
    confirm_refusal, database, inspect_sqlite, log_rows,
)
from check_docling_text_comparison import (
    independent_envelope, one_log, submit, test_network_denial, worker_script,
)
from docling_web_fixtures import FROZEN, MIXED_ROWS, PIXEL_ORACLE, SIBLING, SIBLING_BYTES, corpus, refusals, resource_fixture

READER = "pandoc_local_document"
CANDIDATE = "docling-comparison"
MODEL = "synthetic-picture-ledger"
VISUAL_TEXT = "A purple rectangle, a teal angled path and an orange outlined circle."
VISUAL_CONTEXT_LINE = "The field group archived the diagram."
RESERVED_CASES = {"inline-marker", "reserved-fence"}
PUBLISH_EVENTS = ("DOCLING_COMPARISON_WEB_INPUT", "DOCLING_COMPARISON_EXTRACTED", "DOCLING_COMPARISON_HANDOFF")


def frozen(root, fixtures):
    originals = root / "originals"
    originals.mkdir()
    sources = {}
    manifest = {}
    for fixture in fixtures:
        require(fixture.sha == FROZEN.get(fixture.name, fixture.sha), f"original_fixture_changed_{fixture.name}")
        folder = originals / fixture.key
        folder.mkdir()
        path = folder / fixture.name
        path.write_bytes(fixture.raw)
        sources[fixture.key] = path
        manifest[fixture.key] = {
            "name": fixture.name, "kind": fixture.kind, "sha256": fixture.sha, "bytes": len(fixture.raw),
            "encoding": fixture.encoding, "present": fixture.present, "absent": fixture.absent,
            "candidate_absent": fixture.candidate_absent, "probes": fixture.probes,
            "expected_spine": fixture.expected_spine, "empty_spines": fixture.empty_spines, "grid": fixture.grid,
        }
    write_json(root / "fixture-manifest.json", manifest)
    return sources


def file_revision(args):
    sources = [Path(__file__), Path(__file__).with_name("docling_web_fixtures.py"),
               ROOT.parent / "server/src/FolderWatch.ts",
               Path(__file__).with_name("check_docling_comparison.py"),
               args.assembler / "assemble_out.py", args.assembler / "check-structured.py"]
    return {
        "runtime": module_fingerprint(), "python": fingerprint(Path(sys.executable)),
        "worker": fingerprint(args.docling_python), "tokenizer": fingerprint(args.tokenizer),
        "pandoc": fingerprint(args.pandoc), "sources": {file.name: fingerprint(file) for file in sources},
    }


def host_hints(fixtures):
    names = [fixture.name for fixture in fixtures]
    script = """import { hintOfName } from "./src/FolderWatch.ts";
const names = JSON.parse(process.argv[1]);
console.log(JSON.stringify(Object.fromEntries(names.map(name => [name, hintOfName(name) ?? null]))));
"""
    run = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps([*names, "host-blob"])],
                         cwd=ROOT.parent / "server", env=local_environment(), capture_output=True, check=True,
                         text=True, timeout=20)
    hints = json.loads(run.stdout)
    require(hints.pop("host-blob", "missing") is None
            and all(hints.get(fixture.name) == fixture.kind for fixture in fixtures), "host_web_aliases_changed")
    return hints

def authenticate(api):
    with closing(HTTPConnection("127.0.0.1", api.port, timeout=5)) as connection:
        connection.request("GET", "/v1/status")
        response = connection.getresponse()
        response.read()
        require(response.status == 401, "unauthenticated_status_read_was_accepted")


def member_evidence(raw):
    """Read URI resolution, bytes and spine order using only the fixture ZIP and XML."""
    namespaces = {"c": "urn:oasis:names:tc:opendocument:xmlns:container",
                  "o": "http://www.idpf.org/2007/opf"}
    with ZipFile(BytesIO(raw)) as package:
        root = ElementTree.fromstring(package.read("META-INF/container.xml"))
        opf_name = root.find("c:rootfiles/c:rootfile", namespaces).attrib["full-path"]
        opf = ElementTree.fromstring(package.read(opf_name))
        manifest = {node.attrib["id"]: str(PurePosixPath(opf_name).parent / node.attrib["href"])
                    for node in opf.findall("o:manifest/o:item", namespaces)}
        spine = [node.attrib["idref"] for node in opf.findall("o:spine/o:itemref", namespaces)]
        entries = {name: package.read(name) for name in package.namelist() if not name.endswith("/")}
    return [(identifier, manifest[identifier], entries[manifest[identifier]]) for identifier in spine], entries


def episode_codec(raw, fallback="utf-8"):
    if raw.startswith(b"\xfe\xff"):
        return "utf-16-be", 2
    if raw.startswith(b"\xff\xfe"):
        return "utf-16-le", 2
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8", 3
    return fallback, 0


def source_span(raw, interval, codec, bom):
    start, end = interval
    require(type(start) is int and type(end) is int and bom <= start < end <= len(raw), "origin_range_outside_source")
    require(not codec.startswith("utf-16") or (start - bom) % 2 == (end - bom) % 2 == 0,
            "origin_range_splits_utf16")
    return raw[start:end].decode(codec)


class StartTag(HTMLParser):
    def handle_starttag(self, tag, attrs):
        self.tag, self.attrs = tag, dict(attrs)


def original_tag(raw, interval, codec, bom, expected):
    fragment = source_span(raw, interval, codec, bom)
    parser = StartTag()
    parser.feed(fragment)
    require(getattr(parser, "tag", None) == expected and parser.get_starttag_text() == fragment,
            "origin_interval_is_not_its_original_tag")
    return parser.attrs


def original_asset(src, chapter_member, members):
    if src.startswith("data:"):
        media, data = src.split(",", 1)
        value = unquote_to_bytes(data)
        return None, base64.b64decode(value, validate=True) if ";base64" in media else value
    if chapter_member and not urlsplit(src).scheme and not src.startswith("/"):
        path = list(PurePosixPath(chapter_member).parent.parts)
        for segment in PurePosixPath(src).parts:
            if segment == "..":
                if not path:
                    return None, None
                path.pop()
            elif segment != ".":
                path.append(segment)
        member = "/".join(path)
        return member, members.get(member)
    return None, None


def verify_picture(picture, item, raw, codec, bom, members, body, assets):
    location = item["location"]
    attrs = original_tag(raw, picture["tag_interval"], codec, bom, "img")
    require(picture["alt"] == attrs.get("alt", "") and picture["owners"][-1] ==
            {"tag": "img", "node": picture["node"]}, "picture_origin_changes_alt_or_owner")
    nodes = {node["node"]: node["tag"] for node in location["source_nodes"]}
    require(all(nodes.get(owner["node"]) == owner["tag"] for owner in picture["owners"]),
            "foreign_picture_ancestor")
    if picture.get("label_source") == "figcaption":
        caption = "".join(source_span(raw, pair, codec, bom) for pair in picture["caption_intervals"])
        require(" ".join(unescape(caption).split()) == picture["label"]
                and nodes[picture["caption_node"]] == "figcaption", "caption_not_resolved_in_original_owner")
    elif picture.get("label_source") == "alt":
        require(picture["label"] == attrs["alt"], "wrong_alt_fallback")
    view = bytes_in_source(body, picture)
    require(item["start_byte"] <= picture["start_byte"] < picture["end_byte"] <= item["end_byte"],
            "picture_crosses_markup_owner")
    if asset := picture.get("asset_sha256"):
        member, original = original_asset(attrs["src"], location.get("member"), members)
        require(original is not None and asset == digest(original) and picture.get("member") == member,
                "picture_asset_owner_or_original_digest_differs")
        if normalized := picture.get("normalized_sha256"):
            published = assets / f"{normalized}.png"
            data = published.read_bytes()
            require(picture["normalized_media_type"] == "image/png"
                    and picture["normalized_bytes"] == len(data) and normalized == digest(data)
                    and f"/{published.name})" in view, "published_picture_missing_or_moved")
            with Image.open(BytesIO(original)) as source, Image.open(BytesIO(data)) as emitted:
                require(source.convert("RGBA").tobytes() == emitted.convert("RGBA").tobytes(),
                        "candidate_picture_pixels_changed")
    elif reason := picture.get("reason"):
        require(picture["outcome"] == {"reason": reason}, "refused_resource_called_visual_role")
    return picture.get("normalized_sha256")


def projected_grid(item, raw, codec, bom, body, expect_merged):
    location = item["location"]
    grid = location["grid"]
    height, width = grid["shape"]
    occupancy = {}
    for cell in grid["cells"]:
        tag = cell["tag"]
        attrs = original_tag(raw, cell["tag_interval"], codec, bom, tag)
        require(tag in {"td", "th"} and all(int(attrs.get(name, 1)) == cell[name] > 0
                                           for name in ("rowspan", "colspan")), "original_table_role_or_span_changed")
        row, column = cell["origin"]
        raw_fragments = "".join(source_span(raw, pair, codec, bom) for pair in cell["source_intervals"])
        normalized = lambda value: "".join(unescape(value).split())
        require(normalized(raw_fragments) == normalized(cell["text"]), "cell_literal_does_not_resolve_in_original")
        for slot_row in range(row, row + cell["rowspan"]):
            for slot_col in range(column, column + cell["colspan"]):
                key = slot_row, slot_col
                require(0 < slot_row <= height and 0 < slot_col <= width and key not in occupancy,
                        "source_grid_overlaps_or_escapes_bounds")
                occupancy[key] = cell
    if expect_merged:
        origin = occupancy[3, 2]
        require(all(occupancy[key] is origin for key in ((3, 3), (4, 2), (4, 3))) and origin["text"] == "42"
                and len(origin["slots"]) == 1 and not occupancy[5, 2]["text"] and not occupancy[5, 2]["slots"]
                and list(occupancy[5, 2]["origin"]) == [5, 2], "merged_grid_origin_or_continuation_differs")
        output = bytes_in_source(body, item)
        require(len(re.findall(r"(?<![A-Za-z0-9])42(?=\s|!|<|\|)", output)) == 1 and output.count("![Cell diagram](") == 1
                and output.count("↖ R3C2") == 3,
                "published_merged_grid_duplicates_value_or_picture_or_loses_covered_slots")
    return {"shape": [height, width], "origin_cells": len(grid["cells"]), "occupied_slots": len(occupancy)}


def independent_map(fixture, body, report, assets):
    chapters, members = member_evidence(fixture.raw) if fixture.kind == "epub" else ([], {})
    reported = report["web"]["chapters"]
    if chapters:
        require(len(reported) == len(chapters), "missing_manifest_spine_occurrence")
        for ordinal, (expected, chapter) in enumerate(zip(chapters, reported, strict=True), 1):
            identifier, member, raw = expected
            require((ordinal, identifier, member, digest(raw), fixture.sha) == tuple(
                chapter[key] for key in ("spine", "manifest_id", "member", "member_sha256", "source_sha256")),
                "spine_identity_differs_from_original_package")
        if fixture.expected_spine:
            require(tuple(c["manifest_id"] for c in reported) == fixture.expected_spine
                    and tuple(c["spine"] for c in reported if not c["item_count"]) == fixture.empty_spines,
                    "spine_order_or_empty_chapters_changed")
    else:
        require(len(reported) == 1 and reported[0]["source_sha256"] == fixture.sha, "invalid_html_chapter_receipt")
    if fixture.encoding:
        require(reported[0]["encoding"] in {fixture.encoding, fixture.encoding.replace("cp", "windows-"),
                                           fixture.encoding.removesuffix("-sig")}, "html_decoding_basis_differs")
    starts, ordinals, references, pictures, asset_digests, grids = {}, {}, {}, {}, set(), []
    end = 0
    authored_headings = {}
    protected = []
    for item in report["items"]:
        location = item["location"]
        ordinal = location.get("spine", 1)
        require(1 <= ordinal <= len(reported) and location["source_sha256"] == fixture.sha
                and item["start_byte"] == end, "item_has_foreign_owner_or_gap")
        chapter = reported[ordinal - 1]
        raw = chapters[ordinal - 1][2] if chapters else fixture.raw
        codec, bom = episode_codec(raw, fixture.encoding or "utf-8")
        if chapters:
            require(all(location[key] == chapter[key] for key in ("spine", "manifest_id", "member", "member_sha256"))
                    and item["headings"][0] == f"epub:spine:{ordinal}"
                    and item["id"].startswith(f"{ordinal}/"), "item_belongs_to_different_spine")
            headings = item["headings"][1:]
        else:
            headings = item["headings"]
        tag_interval = location.get("tag_interval")
        if tag_interval:
            original_tag(raw, tag_interval, codec, bom, location["source_tag"])
        for node in location["source_nodes"]:
            original_tag(raw, node["interval"], codec, bom, node["tag"])
        literal = "".join(source_span(raw, pair, codec, bom) for pair in location["source_intervals"])
        view = bytes_in_source(body, item)
        if item["kind"] == "heading":
            label = location["heading_label"]
            require(headings and ordered_literals(view, [label])
                    and " ".join(unescape(literal).split()) == label
                    and location["heading_level"] == int(location["source_tag"][1:]), "authored_heading_changed")
            authored_headings[item["id"]] = label
        starts.setdefault(ordinal, item["start_byte"])
        ordinals[ordinal] = ordinals.get(ordinal, 0) + 1
        for observed in location["docling_items"]:
            ref = observed["ref"]
            require(ref not in references and (not chapters or ref.startswith(f"{ordinal}/")),
                    "duplicate_or_foreign_docling_item_identity")
            references[ref] = item["id"]
        for picture in location.get("pictures", []):
            normalized = verify_picture(picture, item, raw, codec, bom, members, body, assets)
            require(picture["slot"] not in pictures, "duplicate_picture_slot")
            pictures[picture["slot"]] = {"spine": ordinal, "item": item["id"], **picture}
            if normalized:
                asset_digests.add(normalized)
        if "grid" in location:
            grids.append(projected_grid(item, raw, codec, bom, body, fixture.grid))
        if item["kind"] in {"table", "list", "code"}:
            protected.append([item["start_byte"], item["end_byte"], item["kind"]])
        cursor = item["start_byte"]
        for part in location["output_ranges"]:
            bytes_in_source(body, part)
            require(part["start_byte"] == cursor and part["source"] in {"authored", "generated", "picture"},
                    "missing_output_byte_ownership")
            cursor = part["end_byte"]
        start, end = location["separator_range"]
        require(cursor == item["end_byte"] == start and body[start:end] in (b"\n\n", b"\n"),
                "separator_not_bound_to_previous_published_item")
    require(end == len(body) and {path.stem for path in assets.glob("*.png")} == asset_digests,
            "partial_output_map_or_extra_assets")
    require(list(starts) == sorted(starts)
            and all(ordinals.get(chapter.get("spine", 1), 0) == chapter["item_count"] for chapter in reported),
            "chapter_item_counts_or_order_differ")
    spans = report["web"]["spans"]
    cursor = 0
    for span in spans:
        bytes_in_source(body, span)
        require(span["start_byte"] == cursor and type(span["eligible"]) is bool, "invalid_eligibility_partition")
        cursor = span["end_byte"]
    require(cursor == len(body), "eligibility_partition_does_not_cover_source")
    require(all(not span["eligible"] or span["end_byte"] <= picture["start_byte"]
                or picture["end_byte"] <= span["start_byte"] for picture in pictures.values() for span in spans),
            "generated_picture_payload_in_eligible_source")
    for proposal in report["metrics"]["docling_proposals"]:
        require(proposal and all(ref in references for ref in proposal), "unverified_docling_proposal_reference")
    if fixture.key == "repeated-spine":
        expected_captions = [
            (2, "Caption for the annex"), (3, "Caption for the logbook"), (4, "Caption for the annex"),
            (6, "A different caption for identical pixels"),
        ]
        figures = [p for p in pictures.values() if p.get("label_source") == "figcaption"]
        require([(p["spine"], p["label"]) for p in figures] == expected_captions
                and figures[0]["asset_sha256"] == figures[2]["asset_sha256"]
                and figures[1]["asset_sha256"] == figures[3]["asset_sha256"]
                and figures[0]["asset_sha256"] != figures[1]["asset_sha256"],
                "equal_pixels_or_repeated_chapters_collapsed_or_incorrectly_resolved")
        require(len(re.findall(r'Порт 🧭 (?:\\)?& duplicate signal\.', body.decode())) == 3
                and all(item["headings"] == [f"epub:spine:{item['location']['spine']}"] for item in report["items"]
                        if item["location"]["spine"] in (5, 6)), "repeated_literal_lost_or_heading_state_leaked")
    if fixture.key == "interleaved":
        require("epub:spine:2" in authored_headings.values()
                and b"# epub:spine:2" in body and any(p.get("member") == "OEBPS/annex/diagram.png"
                                                     for p in pictures.values() if p["spine"] == 1),
                "literal_spine_discriminator_or_legal_parent_asset_changed")
    return {"chapter_starts": starts, "authored_headings": authored_headings, "pictures": pictures,
            "protected": protected, "tables": grids, "worker_items": len(references)}


def controlled_replay(args, directory, fixture, body, report, mapped):
    sys.path.insert(0, str(args.assembler))
    try:
        from assemble_out import assemble, boundary_plan
    finally:
        sys.path.remove(str(args.assembler))
    proposal = lambda starts: json.dumps({"fields": {"doc_type": "note", "summary": "Fictional navigation evidence."},
                                           "fragment_starts": starts})
    if fixture.key in RESERVED_CASES:
        if fixture.key == "inline-marker":
            plan = boundary_plan(body, [], markdown_boundaries)
            refusal = confirm_refusal(lambda: assemble(body, proposal([0]), plan),
                                      "empty source or marker namespace in use")
        else:
            refusal = confirm_refusal(lambda: inspect_handoff(body, report, True), "reserved_source_marker")
        return {"status": "refused", "reason": refusal}
    chunks = report["chunks"]
    plan = boundary_plan(body, chunks, markdown_boundaries)
    starts = list(mapped["chapter_starts"].values()) if fixture.kind == "epub" else [0]
    require(set(starts) <= set(plan["required_starts"]), "assembler_missed_chapter_transition")
    known = plan["required_starts"]
    output = assemble(body, proposal(known), plan)
    strict, recovered = check_out(body, output, chunks)
    require(strict["status"] == "pass" and recovered == body, "strict_assembler_recovery_differs")
    (directory / "OUT.controlled").write_bytes(output)
    for edge in starts[1:]:
        confirm_refusal(lambda: assemble(body, proposal([start for start in known if start != edge]), plan),
                        "invalid fragment starts")
    protected = []
    for begin, end, kind in mapped["protected"]:
        if kind == "table":
            protected.append([begin, end])
            require(not any(begin < cut < end for cut in plan["allowed_starts"]), "assembler_plan_splits_long_table")
    return {"status": "pass", "plan": plan, "omitted_chapter_starts_rejected": starts[1:],
            "protected_tables": protected, "strict": strict, "out_sha256": digest(output),
            "consumer_requests": 0}


def tamper_checks(fixture, body, report, assets):
    if report["status"] != "ready":
        return {}
    results = {}
    for name in ("overlap", "gap", "split_protected", "chapter_owner", "asset_binding"):
        broken = deepcopy(report)
        authority = lambda: inspect_handoff(body, broken, True)
        if name == "chapter_owner":
            if fixture.kind != "epub":
                continue
            broken["items"][0]["location"]["spine"] += 1
            authority = lambda: independent_map(fixture, body, broken, assets)
        elif name == "asset_binding":
            pictures = [p for item in broken["items"] for p in item["location"].get("pictures", [])
                        if p.get("normalized_sha256")]
            if not pictures:
                continue
            pictures[0]["asset_sha256"] = "0" * 64
            authority = lambda: independent_map(fixture, body, broken, assets)
        elif name == "split_protected":
            block = next((item for item in broken["items"] if item["kind"] in {"table", "list"}), None)
            if block is None:
                continue
            cut = body.find(b"\n", block["start_byte"], block["end_byte"]) + 1
            if not block["start_byte"] < cut < block["end_byte"]:
                continue
            chunk = next(chunk for chunk in broken["chunks"] if chunk["start_byte"] <= block["start_byte"] < chunk["end_byte"])
            index = broken["chunks"].index(chunk)
            broken["chunks"][index:index + 1] = [{**chunk, "end_byte": cut}, {**chunk, "start_byte": cut}]
        elif name == "overlap":
            if len(broken["chunks"]) < 2:
                continue
            broken["chunks"][1]["start_byte"] -= 1
        else:
            broken["chunks"][0]["start_byte"] += 1
        try:
            authority()
        except ComparisonError as failure:
            results[name] = str(failure)
        else:
            raise ComparisonError(f"inspector_accepted_corrupt_{name}")
    return results


def archived_output(args, fixture, arm, directory, body, report):
    result = {"status": "held", "reason": "no_matching_consumer_observation",
              "live_model_requests": 0, "window_edges_observed": False}
    if args.archive is None or fixture.key not in {"saved-html", "html-resources"}:
        return result
    archived = args.archive / fixture.key / arm / directory.name
    old_source, old_chunks = archived / "SOURCE", archived / "CHUNKS"
    current_chunks = directory / "CHUNKS"
    result["immutable_inputs"] = {
        "prior_source_sha256": fingerprint(old_source), "current_source_sha256": digest(body),
        "prior_chunks_sha256": fingerprint(old_chunks), "current_chunks_sha256": fingerprint(current_chunks),
        "current_item_map_sha256": fingerprint(directory / "item-map.json"),
        "prior_input_receipt_sha256": fingerprint(archived / "inputs.json"),
        "validator_sha256": fingerprint(args.assembler / "check-structured.py"),
        "prior_boundary_plan_sha256": fingerprint(archived / "BOUNDARIES.json"),
        "local_replay_sha256": fingerprint(directory / "t326-replay.json"),
    }
    out = archived / "OUT"
    if out.is_file():
        strict, recovered = check_out(body, out.read_bytes(), (report or {}).get("chunks") or [])
        result.update(archive_out_sha256=fingerprint(out), strict_against_current=strict,
                      recovered_current_source_exactly=recovered == body)
    if not old_source.is_file():
        result["reason"] = "no_archived_consumer_input_for_variant"
    elif fingerprint(old_source) != digest(body) or fingerprint(old_chunks) != fingerprint(current_chunks):
        result["reason"] = "archived_consumer_input_bytes_differ"
    else:
        result["reason"] = "consumer_configuration_item_map_and_boundary_identity_unproven"
    return result


@contextmanager
def ledger(action=None):
    requests = []
    remote = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            remote.append(self.path)
            self.send_error(404)

        def do_POST(self):
            if action is None or self.path != "/v1/chat/completions":
                remote.append(self.path)
                self.send_error(404)
                return
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            body = json.loads(raw)
            messages = body["messages"]
            text_parts = [part["text"] for part in messages[-1]["content"] if part["type"] == "text"]
            image_urls = [part["image_url"]["url"] for part in messages[-1]["content"] if part["type"] == "image_url"]
            require(body["model"] == MODEL and len(image_urls) == 1 and len(text_parts) in (1, 2),
                    "loopback_role_request_drift")
            prefix, raster = image_urls[0].split(",", 1)
            context = text_parts[-1] if len(text_parts) == 2 else None
            mode = body["response_format"]["json_schema"]["name"]
            requests.append({
                "model": body["model"], "logical_mode": mode, "request_sha256": digest(raw),
                "request_bytes": len(raw), "media_type": prefix.removeprefix("data:").removesuffix(";base64"),
                "raster_sha256": digest(base64.b64decode(raster, validate=True)),
                "context_sha256": digest(context.encode()) if context else None, "context_bytes": len(context.encode()) if context else 0,
                "context_has_caption": "Fictional route figure" in (context or ""),
                "context_has_pixel_oracle": any(feature in (context or "").casefold() for feature in PIXEL_ORACLE),
                "system_sha256": digest(messages[0]["content"].encode()), "prompt_sha256": digest(text_parts[0].encode()),
            })
            answer = {
                "copy": VISUAL_CONTEXT_LINE if context else VISUAL_TEXT,
                "scan": "" if context else VISUAL_TEXT,
                "abstain": "",
                "accept": VISUAL_TEXT,
            }[action]
            reply = {"choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps({"text": answer, "claims": [], "credits": []})}}]}
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port, requests, remote
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def configure(args, directory, fixture, arm, control, visual_port):
    environment = local_environment()
    environment["MEMORY_OS_LOCAL_DOCUMENT_PANDOC"] = str(args.pandoc)
    backing = None
    worker = args.docling_python
    if arm == "candidate":
        backing = directory / "candidate"
        backing.mkdir()
        entry = {"kind": fixture.kind, "mode": "local-web"}
        if control == "different-kind":
            entry["kind"] = "epub" if fixture.kind == "html" else "html"
        elif control == "legacy-manifest":
            entry = "html"
        write_json(backing / "allow.json", {} if control == "unlisted" else {fixture.sha: entry})
        if control == "unavailable-worker":
            worker = directory / "missing-worker"
        elif control in {"changed-after-preflight", "worker-failure-on-warm", "oversized-worker-output"}:
            worker = directory / "worker-wrapper"
            code = "import os, sys\nos.execv(sys.executable, [sys.executable, *sys.argv[1:]])"
            if control == "changed-after-preflight":
                source = directory / "intake" / "host-blob"
                code = f"""from pathlib import Path
import os
import sys
source = Path({str(source)!r})
replacement = source.with_name("replacement")
replacement.write_bytes(b"<p>Fictional replacement bytes</p>")
replacement.replace(source)
os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
"""
            elif control == "oversized-worker-output":
                code = "import sys\nsys.stdin.buffer.read()\nsys.stdout.buffer.write(b'x' * (48 * 1024 * 1024 + 1))"
            worker_script(worker, args.docling_python, code)
        environment.update(MEMORY_OS_T325_DIRECTORY=str(backing), MEMORY_OS_T325_PYTHON=str(worker),
                           MEMORY_OS_T325_TOKENIZER=str(args.tokenizer))
    if control == "restricted":
        environment.update(MEMORY_OS_RESTRICT_MODEL_ACCESS="1", MEMORY_OS_ALLOWED_SHA256=fixture.sha,
                           MEMORY_OS_ALLOWED_MODEL="synthetic-restricted")
    if visual_port is not None:
        config = directory / "models.toml"
        config.write_text(f"""version = 1

[instance]
layer = "synthetic"

[providers.ledger]
protocol = "chat-completions"
locality = "local"
base_url = "http://127.0.0.1:{visual_port}/v1"

[jobs.read_pages]
use = ["ledger:{MODEL}"]
""")
        environment["KOS_MODELS_CONFIG"] = str(config)
    return environment, backing, worker


def receipt_binding(fixture, directory, commit, snapshot, backing):
    from memory_os.converters.docling_comparison import read_web_receipt

    sha, epoch, unit = fixture.sha, commit["epoch"], commit["unit"]
    report_file = backing / f"{sha}.{epoch}.json"
    raw = report_file.read_bytes()
    report = json.loads(raw)
    provenance = commit["provenance"]
    note = snapshot["note"]
    require(report_file.is_file() and digest(raw) == provenance["comparison_receipt_sha256"]
            and report["note_sha256"] == note["sha256"] and report["source_sha256"] == sha
            and (report["epoch"], report["unit"], report["kind"]) == (epoch, unit, fixture.kind),
            "web_receipt_detached_from_durable_conversion")
    require(read_web_receipt(backing, sha, epoch, unit, note["markdown"], provenance) == report,
            "production_receipt_reader_does_not_verify_current_receipt")
    confirm_refusal(lambda: read_web_receipt(backing, sha, epoch, unit + "-old", note["markdown"], provenance),
                    "comparison_web_receipt_invalid")
    confirm_refusal(lambda: read_web_receipt(backing, sha, epoch, unit, note["markdown"] + "\n", provenance),
                    "comparison_web_receipt_invalid")
    (directory / "item-map.json").write_bytes(raw)
    assets = report_file.with_suffix(".assets")
    if assets.is_dir():
        shutil.copytree(assets, directory / assets.name)
    return report, directory / assets.name


def visible_markdown_rows(body):
    """Read published cells, applying the Markdown renderer's inline line-break semantics."""
    tables = []
    rows = None
    for token in MARKDOWN.parse(body.decode()):
        if token.type == "table_open":
            rows = []
        elif token.type == "tr_open" and rows is not None:
            rows.append([])
        elif token.type == "inline" and rows is not None:
            cell = "".join(child.content if child.type in {"text", "code_inline"}
                           else "\n" if child.type in {"softbreak", "hardbreak"}
                           or child.type == "html_inline" and re.fullmatch(r"<br\s*/?>", child.content, re.I)
                           else "" for child in token.children or [])
            rows[-1].append(cell)
        elif token.type == "table_close":
            tables.append(rows)
            rows = None
    return tables


def same_long_grid(body, probe):
    expected = deepcopy(probe["rows"])
    for span in probe["spans"]:
        row, column = span["row"], span["column"]
        for current_row in range(row, row + span["rowspan"]):
            for current_col in range(column, column + span["colspan"]):
                if (current_row, current_col) == (row, column):
                    continue
                expected[current_row][current_col] = (expected[row][column] if row == 0 and expected[row][column]
                                                       else f"↖ R{row + 1}C{column + 1}")
    return expected in visible_markdown_rows(body)


def oracle(fixture, body, arm, directory, named_original, report):
    text = body.decode()
    present = {word: ordered_literals(text, [word]) for word in fixture.present}
    absent = {word: word not in text for word in fixture.absent + (fixture.candidate_absent if arm == "candidate" else ())}
    results = {"present": present, "absent": absent}
    if fixture.key == "legacy-epub-b":
        tokens = report["items"] if report else []
        order = fixture.present
        results["legacy_source_order"] = ordered_literals(text, [*order[:-1], "EPUBB-PICTURE-BEFORE",
                                                                  "EPUBB-PICTURE-AFTER", order[-1]])
        results["legacy_nesting"] = bool(re.search(r"(?m)^[-*]\s+.*west pier.*\n[ \t]+[-*]\s+.*lantern", text))
        if tokens:
            results["legacy_time_is_in_final_spine"] = any("20:35" in bytes_in_source(body, item)
                                                          and item["location"]["spine"] ==
                                                          report["web"]["chapters"][-1]["spine"] for item in tokens)
    if fixture.key == "aria-prose":
        results["aria_only_prose_retained"] = "Aria-only neutral marker." in text
    if fixture.key == "aria-figure":
        results["aria_figure_retained"] = "Ordinary aria figure sentinel." in text
    if fixture.probes:
        results["t325_probes"] = score(body, fixture.probes, directory / "SOURCE", named_original, report)
    if fixture.key == "mixed-roles":
        results["present"]["mixed_original_roles_line_break_and_footer"] = MIXED_ROWS in visible_markdown_rows(body)
    if fixture.key == "saved-html":
        probe = next(probe for probe in fixture.probes if probe["id"] == "routing-register")
        results["spec053_published_grid_matches_every_cell"] = same_long_grid(body, probe)
    return results


def qualify_oracle(fixture, facts, arm):
    flags = [*facts["present"].values(), *facts["absent"].values()]
    flags.extend(value for key, value in facts.items() if key.startswith("legacy_"))
    for name, result in facts.get("t325_probes", {}).items():
        # Standalone aria-only visibility is measured independently on each arm.
        if arm == "reference" and name == "hidden-caption":
            continue
        if name == "routing-register" and facts.get("spec053_published_grid_matches_every_cell"):
            # T325's frozen scorer expects a different table representation and drops inline <br>.
            continue
        if result["status"] != "not_run":
            flags.append(result["status"] == "pass" and all(status == "pass" for status in result.get("answers", {}).values()))
    if fixture.key == "aria-prose":
        return "held"
    return "pass" if all(flags) else "held"


def check_visual(action, ledger_rows, trace, mapped):
    phases = log_rows(trace, "PAGE_MODEL_STARTED")
    require(len(ledger_rows) == len(phases) and ledger_rows, "loopback_model_ledger_and_dispatch_trace_differ")
    verified = [p for p in mapped["pictures"].values() if p.get("normalized_sha256")]
    require(verified and all(row["media_type"] == "image/png" and not row["context_has_pixel_oracle"]
                             and row["context_bytes"] <= 2048 + 100 for row in ledger_rows), "visual_context_or_media_bound")
    per_picture = {}
    for row, event in zip(ledger_rows, phases, strict=True):
        fields = dict(piece.split("=", 1) for piece in event.split() if "=" in piece)
        number = int(fields["picture"])
        require(1 <= number <= len(mapped["pictures"]), "model_call_has_unknown_picture_occurrence")
        picture = list(mapped["pictures"].values())[number - 1]
        require(row["raster_sha256"] == picture["normalized_sha256"], "model_call_sent_different_raster")
        row["mode"] = fields["mode"]
        row["bound_occurrence"] = {"slot": picture["slot"], "item": picture["item"], "spine": picture["spine"]}
        per_picture.setdefault(number, []).append(row)
    for number, rows in per_picture.items():
        picture = list(mapped["pictures"].values())[number - 1]
        expected = ["mixed"] if action == "accept" else ["mixed", "mixed" if action == "copy" else "scan"]
        require([row["mode"] for row in rows] == expected and rows[0]["context_sha256"]
                and (len(rows) == 1 or rows[1]["context_sha256"] is None), "picture_retry_mode_or_context_differs")
        if action == "abstain":
            require(picture["outcome"] == {"reason": "model_abstained"}, "terminal_visual_refusal_lost")
        else:
            require(picture["outcome"] == {"text": VISUAL_TEXT} and "reading_start_byte" in picture,
                    "visual_reading_not_bound_to_published_slot")
    return {"status": "pass", "requests": ledger_rows, "pixel_oracle": PIXEL_ORACLE,
            "synthetic_answer": True, "external_requests": 0}


def digest_control(api, fixture, path, directory):
    wrong = "0" * 64
    submitted = submit(api, path, wrong, fixture.kind)
    identifier = submitted["submission"]["id"]
    refusal = confirm_refusal(lambda: api.call("GET", f"/v1/notes/{wrong}?submission_id={identifier}&wait_seconds=1"),
                              "http_409_changed_since_submitted")
    with database(directory / "instance") as db:
        require(all(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0 for table in ("items", "attempts")),
                "wrong_digest_created_durable_item")
    one_log((directory / "service.log").read_text(), "DIGEST_MISMATCH",
            operation=submitted["operation"], sha256=wrong, verified=fixture.sha)
    write_json(directory / "submission.json", submitted)
    return [{"verified": True, "fixture": fixture.key, "arm": "candidate", "control": "wrong-digest",
             "refusal": refusal, "worker_invocations": 0}]


def attempt(args, api, fixture, directory, path, original, arm, backing, previous, control, visual):
    directory.mkdir()
    sha = fixture.sha
    log_path = directory.parent / "service.log"
    offset = log_path.stat().st_size
    sampler = RssSampler(api.process.pid, args.sample_interval)
    started = monotonic()
    result = {"fixture": fixture.key, "format": fixture.alias, "kind": fixture.kind, "arm": arm,
              "control": control, "temperature": directory.name, "original_sha256": sha,
              "original_bytes": len(fixture.raw), "startup_ms": api.startup_ms if previous is None else None,
              "service_pid": api.process.pid}
    try:
        with sampler:
            require(path.read_bytes() == fixture.raw, "original_bytes_changed_before_submission")
            submitted = (api.call("POST", f"/v1/notes/{sha}/again", {"wait_seconds": 0}) if previous else
                         submit(api, path, sha, fixture.kind))
            snapshot = api.final(sha, previous["epoch"] if previous else None, args.timeout)
            result["wall_ms"] = ms(started)
        changes = api.changes(sha)
        item_log = api.call("GET", f"/v1/notes/{sha}/log")
        for name, value in (("submission", submitted), ("http-result", snapshot), ("changes", changes), ("item-log", item_log)):
            write_json(directory / f"{name}.json", value)
        facts = inspect_sqlite(directory.parent / "instance", snapshot, changes, item_log, previous, directory)
        require((snapshot["sha256"], facts["kind"], facts["source_path_sha256"]) == (sha, fixture.kind, digest(str(path).encode())),
                "submission_durable_digest_kind_path_mismatch")
        trace = log_path.read_bytes()[offset:].decode()
        if previous is None:
            operation = submitted["operation"]
            require(submitted["submission"]["id"] is not None, "asynchronous_submission_unbound")
            one_log(trace, "SOURCE_CHECKED", operation=operation, sha256=sha, format=fixture.kind,
                    size_bytes=len(fixture.raw))
            one_log(trace, "SOURCE_VERIFIED", operation=operation, sha256=sha)
            one_log(trace, "ROUTE_SELECTED", operation=operation, sha256=sha, kind=fixture.kind)
        require(str(path) not in trace and api.token not in trace and SIBLING not in trace,
                "source_path_or_credentials_in_public_trace")
        terminal = snapshot["stages"]["convert"]
        result.update(epoch=facts["epoch"], unit=facts["unit"], route=facts["route"], conversion=terminal["state"],
                      conversion_ms=facts["conversion_ms"], reason=terminal.get("reason"))
        selected = arm == "candidate" and control not in {"unlisted", "different-kind", "restricted"}
        require(bool(log_rows(trace, "DOCLING_COMPARISON_SELECTED")) == selected, "wrong_comparison_arm_selected")
        if selected:
            one_log(trace, "DOCLING_COMPARISON_SELECTED", route=CANDIDATE, **(
                {} if control == "legacy-manifest" else {"mode": "local-web"}))
        native_refusal = fixture.reason if selected or fixture.key != "oversized-grid" else None
        expected_reason = (native_refusal or {
            "unavailable-worker": "comparison_runtime_unavailable",
            "changed-after-preflight": "source_changed",
            "worker-failure-on-warm": "comparison_worker_failed" if previous else None,
            "oversized-worker-output": "comparison_reply_too_large",
        }.get(control))
        if expected_reason:
            reason = terminal.get("reason")
            alternatives = {
                "table_limit": {"comparison_web_grid_limit", "comparison_web_docx_xml_limit", "local_document_docx_xml_limit"},
                "local_document_limit": {"comparison_web_transport_limit", "comparison_web_markup_limit"},
            }.get(expected_reason, set())
            require(reason in {expected_reason, *alternatives} and terminal["state"] in {"failed", "unsupported"}
                    and snapshot["note"] is None, f"refusal_expected_{expected_reason}_observed_{reason}")
            if backing:
                require(not (backing / f"{sha}.{facts['epoch']}.json").exists()
                        and not (backing / f"{sha}.{facts['epoch']}.assets").exists(), "failed_epoch_borrowed_candidate_artifact")
            if native_refusal:
                require(not log_rows(trace, PUBLISH_EVENTS[0]) and not log_rows(trace, "PANDOC_STARTED"),
                        "native_refusal_called_conversion_worker")
            require(not log_rows(trace, "PAGE_MODEL_STARTED"), "refused_conversion_dispatched_visual")
            if control == "changed-after-preflight":
                require(path.read_bytes() != fixture.raw, "source_replacement_not_observed")
            result["failure_trace"] = one_log(trace, "UNIT_FAILED", reason=reason)
        else:
            require(terminal["state"] == "done" and snapshot["note"] is not None,
                    f"conversion_not_readable_{terminal.get('reason')}")
            note = snapshot["note"]
            body = independent_envelope(note)
            (directory / "CONVERSION.md").write_bytes(note["markdown"].encode())
            (directory / "SOURCE").write_bytes(body)
            converter = CANDIDATE if selected else READER
            require(note["header"]["converter"] == facts["route"] == converter and note["header"]["kind"] == fixture.kind
                    and note["header"]["sha256"] == sha and note["header"]["size_bytes"] == len(fixture.raw),
                    "published_note_header_reader_or_original_bytes_differ")
            result.update(note_sha256=note["sha256"], body_sha256=digest(body), body_bytes=len(body), converter=converter)
            report = None
            if selected and control != "legacy-manifest":
                for marker in PUBLISH_EVENTS:
                    one_log(trace, marker)
                report, assets = receipt_binding(fixture, directory, facts, snapshot, backing)
                versions = report["versions"]
                require(versions["docling"] == "2.99.0" and versions["docling-core"] == "2.82.0"
                        and versions["docling-parse"] == "6.2.0" and versions["tokenizer_sha256"] == fingerprint(args.tokenizer),
                        "pinned_worker_or_tokenizer_mismatch")
                result.update(handoff=report["status"], handoff_reason=report["reason"],
                              receipt_sha256=fingerprint(directory / "item-map.json"), worker=versions,
                              worker_ms=report["metrics"]["worker_ms"], worker_network=report["metrics"]["worker_egress"])
                mapped = independent_map(fixture, body, report, assets)
                write_json(directory / "independent-map.json", mapped)
                if fixture.key in RESERVED_CASES:
                    collision = b"mdfy-v3-0-" if fixture.key == "inline-marker" else b"<!--mdfy-v3-9-open-f1-->"
                    require(collision in body and report["status"] == "failed"
                            and report["reason"] == "comparison_reserved_marker" and report["chunks"] is None,
                            "reserved_midline_marker_published_handoff")
                else:
                    result["inspector"] = inspect_handoff(body, report, True)
                    write_json(directory / "CHUNKS", report["chunks"])
                result["tampering_refused"] = tamper_checks(fixture, body, report, assets)
                write_json(directory / "t326-replay.json", controlled_replay(args, directory, fixture, body, report, mapped))
                if visual:
                    action, rows = visual
                    result["visual"] = check_visual(action, rows, trace, mapped)
                if fixture.key == "inert-resources":
                    statuses = [p["outcome"].get("reason") for p in mapped["pictures"].values()]
                    require(statuses == ["picture_external", "picture_missing", "model_not_configured", "picture_malformed"]
                            and all(p.get("asset_sha256") != digest(SIBLING_BYTES) for p in mapped["pictures"].values()),
                            "isolated_image_refusals_or_asset_ownership_differ")
            if not visual:
                require(not log_rows(trace, "PAGE_MODEL_STARTED"), "default_trial_dispatched_visual")
            result["oracle"] = oracle(fixture, body, arm, directory, original, report)
            result["local_qualification"] = qualify_oracle(fixture, result["oracle"], arm)
            result["downstream"] = archived_output(args, fixture, arm, directory, body, report)
            require(path.read_bytes() == fixture.raw, "original_bytes_changed_by_conversion")
        result["verified"] = True
    except (ComparisonError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, sqlite3.Error) as error:
        result.update(verified=False, problem=str(error))
    finally:
        result["rss"] = sampler.report()
        if result["verified"] and not result["rss"]["peak_combined_rss_bytes"]:
            result.update(verified=False, problem="process_rss_sample_unavailable")
        (directory / "conversion.log").write_bytes(log_path.read_bytes()[offset:])
        write_json(directory / "receipt.json", result)
    return result


def replay(directory, environment, fixture, previous, rows):
    before = len(rows)
    old = read_json(directory / previous["temperature"] / "http-result.json")
    previous_events = read_json(directory / previous["temperature"] / "changes.json")
    with service(directory, environment, replay=True) as api:
        snapshot = api.call("GET", f"/v1/notes/{fixture.sha}")
        changes = api.changes(fixture.sha)
    require(len(rows) == before and old["note"] == snapshot["note"] and old["epoch"] == snapshot["epoch"]
            and changes == previous_events and snapshot["final"], "saved_note_replay_changed_bytes_events_or_dispatched_model")
    result = {"status": "pass", "note_sha256": (snapshot["note"] or {}).get("sha256"),
              "epoch": snapshot["epoch"], "model_requests": len(rows) - before}
    write_json(directory / "historical-replay.json", result)
    return result


def exercise(args, fixture, original, arm, category, control=None, visual_action=None, inert=False):
    path_directory = args.work / category / fixture.key / (control or visual_action or arm)
    path_directory.mkdir(parents=True)
    results = []
    with ledger(visual_action) as (port, rows, remote):
        if inert:
            fixture = resource_fixture(port)
            original.write_bytes(fixture.raw)
        host_folder = path_directory / "intake"
        host_folder.mkdir()
        # The host uses its case-insensitive filename mapping and sends a kind for its extensionless blob.
        path = host_folder / "host-blob"
        path.write_bytes(fixture.raw)
        if inert:
            (host_folder / SIBLING).write_bytes(SIBLING_BYTES)
            with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
                connection.request("GET", "/calibrate")
                require(connection.getresponse().status == 404 and remote == ["/calibrate"],
                        "external_resource_listener_calibration_failed")
            remote.clear()
        configured, backing, worker = configure(args, path_directory, fixture, arm, control, port if visual_action else None)
        try:
            previous = None
            with service(path_directory, configured) as api:
                authenticate(api)
                status = api.call("GET", "/v1/status")
                write_json(path_directory / "status.json", status)
                require(not status["models"]["text"] and bool(status["models"]["page"]) == bool(visual_action),
                        "unexpected_service_model_roles")
                if control == "wrong-digest":
                    return digest_control(api, fixture, path, path_directory)
                warm = not args.cold_only and (category == "matrix" or control == "worker-failure-on-warm")
                for temperature in ("cold", "warm") if warm else ("cold",):
                    if previous and not previous["verified"]:
                        break
                    if previous and control == "worker-failure-on-warm":
                        worker_script(worker, args.docling_python, "import sys\nsys.stdin.buffer.read()\nsys.exit(19)")
                    offset = len(rows)
                    result = attempt(args, api, fixture, path_directory / temperature, path, original, arm, backing,
                                     previous, control, (visual_action, rows) if visual_action else None)
                    previous = result
                    if result.get("verified"):
                        result["ledger_delta"] = len(rows) - offset
                    results.append(result)
                    print(json.dumps({key: result.get(key) for key in ("fixture", "arm", "control", "temperature", "verified",
                                     "local_qualification", "reason", "problem")}, ensure_ascii=False), flush=True)
                if inert:
                    require(not remote and sorted(child.name for child in host_folder.iterdir()) == ["host-blob", SIBLING],
                            "external_resource_fetch_or_extracted_member_observed")
            if previous and previous.get("verified") and previous["conversion"] == "done":
                previous["historical_replay"] = replay(path_directory, configured, fixture, previous, rows)
        except (ComparisonError, OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
            failed = {"fixture": fixture.key, "arm": arm, "control": control, "verified": False, "problem": str(error)}
            write_json(path_directory / "service-failure.json", failed)
            results.append(failed)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--worker", dest="docling_python", type=Path, required=True)
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--pandoc", type=Path, required=True)
    parser.add_argument("--legacy-book", type=Path, required=True)
    parser.add_argument("--assembler", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--only", action="append", default=[], help="repeat for every fixture key to run")
    parser.add_argument("--arm", choices=ARMS)
    parser.add_argument("--cold-only", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=250)
    parser.add_argument("--sample-interval", type=float, default=0.05)
    parser.add_argument("--matrix-only", action="store_true")
    parser.add_argument("--visual-only", action="store_true")
    args = parser.parse_args()
    for name in ("work", "tokenizer", "pandoc", "legacy_book", "assembler"):
        setattr(args, name, getattr(args, name).resolve())
    args.docling_python = args.docling_python.absolute()
    if args.archive:
        args.archive = args.archive.resolve()
    args.work.mkdir(parents=True, exist_ok=False)
    fixtures = list(corpus(args.legacy_book))
    negatives = list(refusals()) if not (args.matrix_only or args.visual_only) else []
    all_fixtures = {fixture.key: fixture for fixture in [*fixtures, *negatives]}
    unknown = set(args.only) - all_fixtures.keys()
    if unknown:
        parser.error(f"unknown fixtures: {', '.join(sorted(unknown))}")
    hints = host_hints(all_fixtures.values())
    originals = frozen(args.work, all_fixtures.values())
    before = file_revision(args)
    network = test_network_denial(args.docling_python)
    pandoc = subprocess.run([str(args.pandoc), "--version"], capture_output=True, text=True, check=True,
                            env=local_environment()).stdout.splitlines()[0]
    work = []

    def add(fixture, arm, category, **options):
        if (not args.only or fixture.key in args.only) and (args.arm is None or args.arm == arm):
            work.append((fixture, originals[fixture.key], arm, category, options))

    if not args.visual_only:
        for fixture in fixtures:
            for arm in ARMS:
                add(fixture, arm, "matrix")
        for fixture in negatives:
            for arm in ARMS:
                add(fixture, arm, "refusals")
        if not args.matrix_only:
            ordinary = all_fixtures["single-visual"]
            for control in ("unlisted", "different-kind", "restricted", "unavailable-worker", "wrong-digest",
                            "changed-after-preflight", "worker-failure-on-warm", "oversized-worker-output", "legacy-manifest"):
                add(ordinary, "candidate", "routing", control=control)
    if not args.matrix_only:
        for action in ("copy", "scan", "abstain"):
            add(all_fixtures["single-visual"], "candidate", "visual", visual_action=action)
        add(all_fixtures["repeated-spine"], "candidate", "visual", visual_action="accept")

    def run(job):
        fixture, original, arm, category, options = job
        return exercise(args, fixture, original, arm, category, **options)

    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        results = [result for batch in executor.map(run, work) for result in batch]
    if not (args.matrix_only or args.visual_only or args.only or args.arm == "reference"):
        inert = resource_fixture(0)
        inert_original = args.work / "inert-resource-original.html"
        results += exercise(args, inert, inert_original, "candidate", "resources", inert=True)
    after = file_revision(args)
    require(all(fingerprint(originals[key]) == fixture.sha for key, fixture in all_fixtures.items()),
            "fixture_manifest_bytes_changed_during_measurement")
    require(before == after, "runtime_or_scenario_changed_during_measurement")
    failures = [result for result in results if not result.get("verified")]
    write_json(args.work / "run.json", {
        "acceptance": "SPEC-085", "fingerprints": before, "pandoc_version": pandoc,
        "host_filename_hints": hints,
        "worker_network_probe": network, "results": results, "failed_checks": len(failures),
        "visual_live": {"status": "held", "reason": "loopback_only", "paid_requests": 0},
        "long_table_window": {"status": "held", "reason": "no_consumer_window_observed"},
    })
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
