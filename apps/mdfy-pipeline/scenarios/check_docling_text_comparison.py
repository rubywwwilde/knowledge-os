"""Qualify SPEC-083 at authenticated HTTP on frozen synthetic bytes.

Use the module's Python, a pinned offline worker and tokenizer, and a fresh
evidence directory. No description, Search or downstream model is run.
"""

import argparse
from contextlib import closing, contextmanager, nullcontext
from dataclasses import replace
import errno
from fcntl import LOCK_EX, flock
import json
import os
from pathlib import Path
import shlex
import socket
import sqlite3
import subprocess
import sys
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

import yaml

from check_docling_comparison import (
    ATTEMPTS, ComparisonError, RssSampler, digest, fingerprint, independent_commit,
    local_environment, module_fingerprint, ms, read_json, require, service, write_json,
)
from docling_text_fixtures import (
    Block, Fixture, TARGET, UNDERSCORES, corpus, frozen_raw_interval, normalized, text_fixture,
)
from memory_os.converters.docling_comparison import NO_NETWORK
from service_env import clean_environment
from t325_corpus import _digital_control


WORKER_VERSION = "2.99.0"
TARGET_PATH = Path(TARGET.removeprefix("file://"))


def independent_envelope(note):
    opening, separator, payload = note["markdown"].encode("utf-8").partition(b"\n")
    require(opening == b"---" and separator, "base_note_header_missing")
    header, separator, body = payload.partition(b"\n---\n\n")
    require(separator and yaml.safe_load(header) == note["header"], "base_note_header_differs")
    return body


def freeze(directory, fixtures):
    directory.mkdir()
    originals = {}
    manifest = []
    for fixture in fixtures:
        fixture_dir = directory / fixture.name
        fixture_dir.mkdir()
        path = fixture_dir / fixture.filename
        path.write_bytes(fixture.raw)
        originals[fixture.name] = path
        pairs = dict(fixture.boundary_pairs)
        entry = {"id": fixture.name, "filename": fixture.filename, "raw_sha256": digest(fixture.raw),
                 "kind": fixture.kind, "mode": fixture.mode, "raw_bytes": len(fixture.raw),
                 "legacy_setting": fixture.legacy, "expected_refusal": fixture.refusal}
        if fixture.source is not None:
            (fixture_dir / "expected.SOURCE").write_bytes(fixture.source)
            write_json(fixture_dir / "boundaries.json", fixture.boundary_pairs)
            require(normalized(fixture.raw[fixture.bom_bytes:], fixture.codec) == fixture.source,
                    f"authored_oracle_invalid_{fixture.name}")
            entry.update(encoding=fixture.encoding, basis=fixture.basis, bom_bytes=fixture.bom_bytes,
                         expected_sha256=digest(fixture.source), expected_bytes=len(fixture.source),
                         eligible_start_byte=fixture.eligible_start_byte,
                         local_only=fixture.local_only, frontmatter_unclosed=fixture.frontmatter_unclosed,
                         blocks=[{**block, "raw_start_byte": pairs[block["start_byte"]],
                                  "raw_end_byte": pairs[block["end_byte"]]} for block in fixture.blocks])
        manifest.append(entry)
    write_json(directory.parent / "manifest.json", manifest)
    return originals


def submit(api, path, sha, hint):
    return api.call("POST", "/v1/notes", {"path": str(path), "format": hint,
                    "expected_sha256": sha, "submission_id": str(uuid4()), "wait_seconds": 0})


def one_log(log, marker, **facts):
    rows = [line for line in log.splitlines() if f"][{marker}]" in line and
            all(f"{key}={value}" in line.split() for key, value in facts.items())]
    require(len(rows) == 1, f"trace_count_{marker.lower()}_{len(rows)}")
    return rows[0]


def private_trace(log, fixture, path, token):
    require(str(path) not in log and token not in log, "shared_trace_contains_path_or_credentials")
    if fixture.source is None:
        return
    for block in fixture.blocks:
        text = fixture.source[block["start_byte"]:block["end_byte"]].decode("utf-8")
        require(not any(len(line.strip()) >= 15 and line.strip() in log for line in text.splitlines()),
                "shared_trace_contains_source_content")


def sqlite_attempt(instance, sha, commit):
    with closing(sqlite3.connect((instance / "door.sqlite3").as_uri() + "?mode=ro", uri=True, timeout=4)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT a.unit, a.item_id, a.epoch, a.released FROM attempts a JOIN items i USING (item_id) "
            "WHERE i.sha256 = ? AND a.epoch = ? AND a.step = 'convert'",
            (sha, commit["epoch"]),
        ).fetchall()
    require(len(rows) == 1, "sqlite_conversion_attempt_count_incorrect")
    relation = dict(rows[0])
    require(all(relation[key] == commit[key] for key in ("unit", "item_id", "epoch"))
            and relation["released"] == 0, "sqlite_attempt_unit_mismatch")
    return relation


def byte_range(fixture, item):
    start, end = item["start_byte"], item["end_byte"]
    require(type(start) is int and type(end) is int and 0 <= start < end <= len(fixture.source),
            "receipt_canonical_block_bounds")
    require(start in dict(fixture.boundary_pairs) and end in dict(fixture.boundary_pairs),
            "receipt_splits_character")
    raw_start, raw_end = frozen_raw_interval(fixture, start, end)
    require((item["raw_start_byte"], item["raw_end_byte"]) == (raw_start, raw_end),
            "receipt_raw_interval_differs_from_frozen_occurrence")
    require(normalized(fixture.raw[raw_start:raw_end], fixture.codec) == fixture.source[start:end],
            "receipt_raw_interval_does_not_round_trip")
    return start, end


def mapped_items(fixture, report):
    items = report["items"]
    require(len({item["id"] for item in items}) == len(items), "receipt_item_duplicate_id")
    observed = {block["name"]: [] for block in fixture.blocks}
    for item in items:
        start, end = byte_range(fixture, item)
        if fixture.mode == "literal":
            continue
        # Some block mappers own the line terminator as well as the authored text.
        blocks = [block for block in fixture.blocks if block["start_byte"] <= start < block["end_byte"]
                  and fixture.source[block["end_byte"]:end].strip(b"\n") == b""]
        require(len(blocks) == 1, "receipt_item_crosses_authored_block")
        block = blocks[0]
        require(item["headings"] == block["headings"], "receipt_item_wrong_heading_occurrence")
        observed[block["name"]].append(item)
    return observed


def check_chunks(fixture, chunks):
    require(isinstance(chunks, list) and chunks, "structured_chunks_missing")
    cursor = 0
    valid_starts = {0, len(fixture.source), *(b["start_byte"] for b in fixture.blocks)}
    for chunk in chunks:
        require(set(chunk) == {"start_byte", "end_byte", "headings"}, "chunk_wire_shape_changed")
        start, end = chunk["start_byte"], chunk["end_byte"]
        require(type(start) is int and type(end) is int and start == cursor and start < end
                and start in valid_starts and end in valid_starts, "chunk_gap_overlap_or_internal_block_boundary")
        blocks = [block for block in fixture.blocks if start <= block["start_byte"] < end]
        require(blocks and all(block["end_byte"] <= end and chunk["headings"] == block["headings"]
                              for block in blocks), "chunk_crosses_authored_heading_or_protected_block")
        cursor = end
    require(cursor == len(fixture.source), "structured_chunks_do_not_cover_source")
    if any(block["name"] == "code" for block in fixture.blocks):
        code = next(block for block in fixture.blocks if block["name"] == "code")
        owner = next(chunk for chunk in chunks if chunk["start_byte"] <= code["start_byte"] < chunk["end_byte"])
        require(UNDERSCORES.encode() in fixture.source[owner["start_byte"]:owner["end_byte"]],
                "protected_code_fidelity_lost")


def check_text_report(directory, fixture, sha, report, log, facts, expected_handoff):
    expected_text = {"mode": fixture.mode, "raw_bytes": len(fixture.raw), "encoding": fixture.encoding,
                     "basis": fixture.basis, "bom_bytes": fixture.bom_bytes,
                     "markdown_bytes": len(fixture.source), "eligible_start_byte": fixture.eligible_start_byte,
                     "frontmatter_unclosed": fixture.frontmatter_unclosed, "local_only": fixture.local_only}
    require(isinstance(report["text"], dict) and
            all(report["text"].get(key) == value for key, value in expected_text.items()),
            "receipt_decoder_provenance_differs")
    require(report["source_sha256"] == sha and report["markdown_sha256"] == digest(fixture.source),
            "receipt_body_or_source_digest_differs")
    parsed = report["metrics"]
    worker_version = report["versions"]["docling"]
    require(worker_version == WORKER_VERSION, "wrong_or_unobserved_docling_worker_version")
    require(parsed["parse_status"] == "success" and parsed["parse_item_count"] > 0
            and bool(report["versions"]["docling-core"]), "docling_parse_not_observed")
    require(parsed["resource_fetch"] == {"local": False, "remote": False, "images": False},
            "worker_resource_fetch_policy_changed")
    require(parsed["egress"]["enforcement"] == "macos_deny_network" and parsed["egress"]["requests"] == 0
            and parsed["egress"]["recipients"] == [], "worker_egress_receipt_is_not_local_only")
    require(type(parsed["worker_ms"]) is int and parsed["worker_ms"] > 0, "worker_lifetime_not_measured")
    one_log(log, "DOCLING_COMPARISON_SELECTED", **facts, mode=fixture.mode)
    one_log(log, "DOCLING_COMPARISON_TEXT_NORMALIZED", **facts, mode=fixture.mode,
            raw_bytes=len(fixture.raw), body_bytes=len(fixture.source), body_sha256=digest(fixture.source),
            encoding=fixture.encoding, basis=fixture.basis, local_bytes=fixture.eligible_start_byte,
            frontmatter_unclosed=int(fixture.frontmatter_unclosed))
    one_log(log, "DOCLING_COMPARISON_EXTRACTED", **facts, mode=fixture.mode,
            items=parsed["parse_item_count"], docling=worker_version, count=parsed["proposal_count"],
            duration_ms=parsed["worker_ms"])
    one_log(log, "DOCLING_COMPARISON_HANDOFF", **facts, mode=fixture.mode, outcome=report["status"],
            reason=report["reason"] or "-", body_sha256=digest(fixture.source), count=len(report["chunks"] or ()))
    if expected_handoff:
        require(report["status"] == "failed" and report["reason"] == expected_handoff
                and report["chunks"] is None, "candidate_handoff_failure_not_distinct")
        if expected_handoff == "comparison_chunk_reference_invalid":
            require(any("#/texts/999999" in proposal for proposal in parsed["docling_proposals"]),
                    "mutated_hybrid_proposal_not_observed")
        for item in report["items"]:
            byte_range(fixture, item)
    else:
        require(report["status"] == "ready", report.get("reason") or "candidate_handoff_not_ready")
        owners = mapped_items(fixture, report)
        if fixture.mode == "literal":
            require(report["chunks"] is None and parsed["proposal_count"] == 0, "literal_handoff_exported_chunks")
        else:
            require(parsed["proposal_count"] == len(parsed["docling_proposals"]) > 0,
                    "no_actual_hybrid_chunker_proposals")
            require(all(owners[block["name"]] for block in fixture.blocks), "authored_block_has_no_ownership")
            mapped_refs = {ref for item in report["items"] for ref in item["docling_refs"]}
            require(all(proposal and all(ref in mapped_refs for ref in proposal)
                        for proposal in parsed["docling_proposals"]),
                    "actual_hybrid_proposal_lacks_source_occurrence")
            check_chunks(fixture, report["chunks"])
            for first, second in (("duplicate-a", "duplicate-b"), ("heading-day-shift", "heading-night-shift")):
                if first in owners and second in owners:
                    first_refs = {ref for item in owners[first] for ref in item["docling_refs"]}
                    second_refs = {ref for item in owners[second] for ref in item["docling_refs"]}
                    require(first_refs and second_refs and first_refs.isdisjoint(second_refs),
                            "duplicate_occurrences_share_docling_identity")
            if any(block["name"] == "code" for block in fixture.blocks):
                require("docling_underscore_run_shortened" in parsed["losses"],
                        "expected_docling_fidelity_loss_unreported")
            write_json(directory / "CHUNKS", report["chunks"])
    return {"handoff": report["status"], "handoff_reason": report.get("reason"),
            "docling": worker_version, "items": len(report["items"]), "proposals": parsed["proposal_count"],
            "chunks": len(report["chunks"] or ()), "losses": parsed["losses"], "local_only": fixture.local_only,
            "worker_child_ms": parsed["worker_ms"], "observed_recipients": []}


@contextmanager
def local_resource_observer():
    """A FIFO reader would unblock here and leave an independently observed open."""
    path = TARGET_PATH
    path.parent.mkdir(exist_ok=True)
    with path.with_suffix(".lock").open("ab") as lock:
        flock(lock, LOCK_EX)
        with observed_fifo(path) as opens:
            yield opens


@contextmanager
def observed_fifo(path):
    os.mkfifo(path, mode=0o600)
    stopped = Event()
    connected = Event()
    opens = []

    def monitor():
        while not stopped.is_set():
            try:
                descriptor = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as error:
                if error.errno != errno.ENXIO:
                    opens.append(f"observer_error_{error.errno}")
                    return
            else:
                os.close(descriptor)
                opens.append("read_open")
                connected.set()
            stopped.wait(0.005)

    worker = Thread(target=monitor, name="text-fixture-local-open-observer", daemon=True)
    worker.start()
    try:
        # Calibrate against a known reader and discard those observations.
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            require(connected.wait(2), "local_target_open_observer_not_working")
        finally:
            os.close(descriptor)
        stopped.wait(0.02)
        opens.clear()
        yield opens
    finally:
        stopped.set()
        worker.join()
        path.unlink()


def test_network_denial(worker):
    """Observe localhost success before, and denial under, the worker's Seatbelt profile."""
    with closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        probe = "import socket,sys; socket.create_connection(('127.0.0.1',int(sys.argv[1])),1).close()"
        command = [str(worker), "-I", "-B", "-c", probe, str(port)]
        reference = subprocess.run(command, capture_output=True, timeout=8, env=local_environment())
        restricted = subprocess.run(["/usr/bin/sandbox-exec", "-p", NO_NETWORK, *command],
                                    capture_output=True, timeout=8, env=local_environment())
        require(reference.returncode == 0, "loopback_network_probe_failed_outside_worker_sandbox")
        require(restricted.returncode != 0 and b"PermissionError" in restricted.stderr
                and b"sandbox_apply:" not in restricted.stderr, "worker_network_policy_not_observed")
    return {"baseline_socket_connected": True, "sandbox_socket_denied": True, "recipient_count": 0}


def verify_fixture(args, api, fixture, path, directory, backing, arm, previous, control):
    directory.mkdir()
    sha = digest(fixture.raw)
    log_path = directory.parent / "service.log"
    log_offset = log_path.stat().st_size
    receipt = {"fixture": fixture.name, "format": fixture.mode, "arm": arm,
               "attempt": "warm" if previous else "cold", "raw_sha256": sha,
               "control": control, "service_pid": api.process.pid,
               "service_startup_ms": api.startup_ms if previous is None else None}
    sampler = RssSampler(api.process.pid, args.sample_interval)
    started = monotonic()
    try:
        with sampler:
            require(path.read_bytes() == fixture.raw, "fixture_changed_before_submission")
            submitted = (api.call("POST", f"/v1/notes/{sha}/again", {"wait_seconds": 0}) if previous
                         else submit(api, path, sha, "text" if fixture.kind == "pdf" else fixture.kind))
            write_json(directory / "submission.json", submitted)
            snapshot = api.final(sha, previous["epoch"] if previous else None, args.timeout)
            change = api.changes(sha)
            write_json(directory / "http-result.json", snapshot)
            write_json(directory / "changes.json", change)
            commit = independent_commit(directory.parent / "instance", snapshot, change, previous)
            commit["sqlite_attempt"] = sqlite_attempt(directory.parent / "instance", sha, commit)
            write_json(directory / "commit.json", commit)
            receipt.update(epoch=commit["epoch"], unit=commit["unit"], conversion_ms=commit["conversion_ms"],
                           route=commit["route"], conversion=commit["committed_convert"])
        require(snapshot["sha256"] == sha, "http_source_digest_mismatch")
        facts = {key: commit[key] for key in ("item_id", "epoch", "unit")} | {"sha256": sha}
        log = log_path.read_bytes()[log_offset:].decode("utf-8")
        private_trace(log, fixture, path, api.token)
        if previous is None:
            one_log(log, "ROUTE_SELECTED", operation=submitted["operation"], sha256=sha, kind=fixture.kind)
        conversion = snapshot["stages"]["convert"]
        expected_worker_failure = (
            "comparison_runtime_unavailable" if control == "worker-unavailable" else
            "comparison_reply_invalid" if control == "malformed-after-success" and previous else
            "comparison_reply_too_large" if control == "reply-limit" else
            "source_changed" if control == "source-replaced" else None
        )
        report_path = backing / f"{sha}.{snapshot['epoch']}.json" if backing else None
        model_events = ("MODEL_STARTED", "PAGE_MODEL_STARTED", "DESCRIPTION_STARTED", "MODEL_CALL_STARTED")
        require(not any(f"][{event}]" in log for event in model_events), "unexpected_model_trace")
        if fixture.refusal or expected_worker_failure:
            reason = fixture.refusal or expected_worker_failure
            expected_state = "unsupported" if reason in {"empty_source", "unsupported_format"} else "failed"
            require(conversion["state"] == expected_state and conversion["reason"] == reason,
                    f"refusal_differs_{conversion['state']}_{conversion.get('reason')}")
            require(snapshot["note"] is None and (report_path is None or not report_path.exists())
                    and "][DOCLING_COMPARISON_EXTRACTED]" not in log, "refusal_published_candidate_success")
            if expected_worker_failure:
                stage = "source" if control == "source-replaced" else "worker"
                one_log(log, "UNIT_FAILED", **facts, stage=stage, reason=reason)
                if control == "source-replaced":
                    require(path.read_bytes() != fixture.raw, "source_replacement_not_observed")
                if control == "malformed-after-success" and previous:
                    cold = backing / f"{sha}.{previous['epoch']}.json"
                    require(cold.is_file() and read_json(cold)["status"] == "ready", "missing_prior_success_control")
            elif arm == "candidate":
                one_log(log, "DOCLING_COMPARISON_TEXT_REFUSED", **facts, mode=fixture.mode,
                        outcome=expected_state, reason=reason)
                one_log(log, "UNIT_FAILED", **facts, stage="normalize", reason=reason)
            receipt["reason"] = reason
        else:
            require(conversion["state"] == "done" and snapshot["note"] is not None,
                    f"expected_readable_note_{conversion.get('reason')}")
            note = snapshot["note"]
            header = note["header"]
            candidate = (arm == "candidate" and control != "unlisted" and fixture.kind != "pdf")
            require(header["sha256"] == sha and header["size_bytes"] == len(fixture.raw)
                    and header["kind"] == fixture.kind, "source_header_identity_mismatch")
            body = independent_envelope(note)
            (directory / "CONVERSION.md").write_bytes(note["markdown"].encode("utf-8"))
            (directory / "SOURCE").write_bytes(body)
            receipt.update(converter=header["converter"], note_sha256=note["sha256"],
                           normalized_sha256=digest(body), normalized_bytes=len(body))
            if fixture.source is not None:
                require(body == fixture.source, "normalized_note_body_differs_from_frozen_bytes")
                if fixture.encoding not in {"utf-8", "utf-8-bom"}:
                    require(header["source_encoding"] == fixture.encoding
                            and header["source_encoding_basis"] == fixture.basis, "source_note_encoding_mismatch")
                else:
                    require("source_encoding" not in header and "source_encoding_basis" not in header,
                            "utf8_note_encoding_header_changed")
            if candidate:
                require(commit["route"] == header["converter"] == "docling-comparison"
                        and report_path.is_file(), "verified_candidate_worker_result_missing")
                report = read_json(report_path)
                write_json(directory / "item-map.json", report)
                require(report["source_sha256"] == sha and report["markdown_sha256"] == digest(body),
                        "candidate_receipt_digest_mismatch")
                if fixture.kind == "text":
                    expected_handoff = (
                        "comparison_reserved_marker" if control == "reserved-marker" else
                        "comparison_chunk_reference_invalid" if control == "unknown-proposal" else
                        "source_frontmatter_unclosed" if fixture.frontmatter_unclosed else None
                    )
                    receipt.update(check_text_report(directory, fixture, sha, report, log, facts, expected_handoff))
                else:
                    require(report["status"] == "ready" and report["chunks"],
                            "legacy_manifest_no_longer_exports_chunks")
                    one_log(log, "DOCLING_COMPARISON_EXTRACTED", **facts)
            else:
                require(header["converter"] != "docling-comparison" and
                        "][DOCLING_COMPARISON_EXTRACTED]" not in log and
                        (report_path is None or not report_path.exists()), "control_selected_candidate")
                if fixture.kind == "text":
                    require(header["converter"] == "utf8", "reference_text_reader_changed")
            if fixture.kind == "pdf":
                require(b"Single-column survey control" in body, "pdf_signature_reader_content_missing")
            if fixture.kind == "html":
                require(b"Harbour register" in body, "legacy_manifest_reader_content_missing")
        receipt["verified"] = True
    except (ComparisonError, OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
        receipt.update(verified=False, problem=str(error))
    finally:
        receipt["elapsed_ms"] = ms(started)
        receipt["rss"] = sampler.report()
        (directory / "conversion.log").write_bytes(log_path.read_bytes()[log_offset:])
        write_json(directory / "receipt.json", receipt)
    return receipt


def mismatch_control(api, path, sha, directory):
    supplied_sha = "0" * 64
    submitted = submit(api, path, supplied_sha, "text")
    request_id = submitted["submission"]["id"]
    write_json(directory / "submission.json", submitted)
    try:
        api.call("GET", f"/v1/notes/{supplied_sha}?submission_id={request_id}&wait_seconds=1")
    except ComparisonError as failure:
        response = str(failure)
    else:
        response = "unexpected_success"
    require(response == "http_409_changed_since_submitted", f"source_mismatch_http_{response}")
    log = (directory / "service.log").read_text()
    one_log(log, "DIGEST_MISMATCH", operation=submitted["operation"], sha256=supplied_sha, verified=sha)
    one_log(log, "RECEIPT_REFUSED", operation=submitted["operation"], sha256=supplied_sha,
            submission_id=request_id, reason="changed_since_submitted")
    with closing(sqlite3.connect((directory / "instance" / "door.sqlite3").as_uri() + "?mode=ro",
                                 uri=True, timeout=4)) as db:
        require(db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0, "mismatch_admitted_item")
        require(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0, "mismatch_started_worker")
    return {"verified": True, "control": "digest-mismatch", "http_result": response}


def worker_script(path, interpreter, code):
    """Install a synthetic test driver within the isolated candidate directory."""
    path.unlink(missing_ok=True)
    command = f'exec {shlex.quote(str(interpreter))} -I -B -c {shlex.quote(code)} "$@"'
    path.write_text(f"#!/bin/sh\n{command}\n", encoding="utf-8")
    path.chmod(0o700)


def rewrite_reply(path, interpreter, mutation):
    worker_script(path, interpreter, f"""\
import json
from pathlib import Path
import subprocess
import sys

result = subprocess.run([{str(interpreter)!r}, *sys.argv[1:]], input=sys.stdin.buffer.read(),
                        capture_output=True, check=False)
sys.stderr.buffer.write(result.stderr)
if result.returncode:
    sys.exit(result.returncode)
reply = json.loads(result.stdout)
{mutation}
sys.stdout.write(json.dumps(reply))
""")


def run_pair(args, fixture, path, directory, arm, control=None):
    directory.mkdir(parents=True)
    backing = None
    worker = args.docling_python
    configured = {"MEMORY_OS_LEGACY_TEXT_ENCODING": fixture.legacy}
    if arm == "candidate":
        backing = directory / "candidate"
        backing.mkdir()
        sha = digest(fixture.raw)
        manifest_entry = (fixture.kind if fixture.kind == "html" else {"kind": "text", "mode": fixture.mode})
        write_json(backing / "allow.json", {} if control == "unlisted" else {sha: manifest_entry})
        if control == "worker-unavailable":
            worker = backing / "unavailable-python"
        elif control == "malformed-after-success":
            worker = backing / "switching-python"
            worker_script(worker, args.docling_python,
                          "import os, sys\nos.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n")
        elif control == "reply-limit":
            worker = backing / "large-reply-python"
            worker_script(worker, args.docling_python, "import sys\nsys.stdin.buffer.read()\n"
                          "sys.stdout.buffer.write(b'x' * (48 * 1024 * 1024 + 1))\n")
        elif control == "unknown-proposal":
            worker = backing / "proposal-mutation-python"
            rewrite_reply(worker, args.docling_python, 'reply["chunks"][0].append("#/texts/999999")')
        elif control == "source-replaced":
            worker = backing / "source-replacement-python"
            path = directory / "source-under-test.txt"
            rewrite_reply(worker, args.docling_python, f"""\
host = Path({str(path)!r})
replacement = host.with_suffix(".replacement")
replacement.write_bytes(b"Changed synthetic source.\\n")
replacement.replace(host)
""".rstrip())
        configured.update(MEMORY_OS_T325_DIRECTORY=str(backing), MEMORY_OS_T325_PYTHON=str(worker),
                          MEMORY_OS_T325_TOKENIZER=str(args.tokenizer))
    environment = clean_environment(local_environment(), **configured)
    receipts = []
    try:
        with service(directory, environment) as api:
            status = api.call("GET", "/v1/status")
            require(not any(status["models"].values()), "unexpected_model_role_configured")
            write_json(directory / "status.json", status)
            if control == "digest-mismatch":
                return [mismatch_control(api, path, digest(fixture.raw), directory)]
            previous = None
            for condition in ATTEMPTS:
                if previous and not previous["verified"]:
                    break
                if previous and control == "malformed-after-success":
                    worker_script(worker, args.docling_python, "import sys\nsys.stdin.buffer.read()\nprint('{broken')\n")
                if control == "source-replaced":
                    path.write_bytes(fixture.raw)
                measured = verify_fixture(args, api, fixture, path, directory / condition,
                                          backing, arm, previous, control)
                receipts.append(measured)
                previous = measured
    except (ComparisonError, OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
        result = {"fixture": fixture.name, "arm": arm, "control": control, "verified": False, "problem": str(error)}
        write_json(directory / "service-failure.json", result)
        receipts.append(result)
    return receipts


def controls(fixtures):
    literal = fixtures[0]
    reserved = text_fixture("reserved-anchors", "reserved.md", "markdown", (
        Block("heading", "# Field note", ("Field note",)),
        Block("body", "An invented pre-existing fragment.\n<!--mdfy-v3-17-open-f1-->", ("Field note",)),
    ))
    pdf, _ = _digital_control()
    proposal = next(fixture for fixture in fixtures if fixture.name == "markdown-windows-1252")
    return (
        ("unlisted", literal),
        ("digest-mismatch", literal),
        ("worker-unavailable", literal),
        ("reply-limit", literal),
        ("malformed-after-success", literal),
        ("unknown-proposal", proposal),
        ("source-replaced", literal),
        ("literal-through-md-alias", replace(literal, name="literal-md-alias", filename="night-shift.md")),
        ("pdf-signature", Fixture("pdf-with-text-name", "survey.txt", "literal", pdf, kind="pdf")),
        ("legacy-manifest", Fixture("legacy-manifest-html", "old-trial.html", "markdown",
                                    b"<!doctype html><html><body><h1>Harbour register</h1><p>Watch left.</p></body></html>",
                                    kind="html")),
        ("reserved-marker", reserved),
    )


def format_totals(fixtures, attempts):
    output = {}
    for mode in ("literal", "markdown"):
        cases = [fixture for fixture in fixtures if fixture.mode == mode]
        rows = [row for row in attempts if row.get("fixture") in {fixture.name for fixture in cases}]
        positive_count = sum(fixture.refusal is None for fixture in cases)
        failures = [row for row in rows if not row["verified"]]
        required = len(cases) * 4
        losses = sorted({loss for row in rows for loss in row.get("losses", ())})
        costs = {}
        for arm in ("reference", "candidate"):
            for run in ATTEMPTS:
                measures = [row for row in rows if row["arm"] == arm and row.get("attempt") == run
                            and row.get("conversion") == "done" and row["verified"]]
                costs[f"{arm}_{run}"] = {
                    "attempts": len(measures),
                    "conversion_ms": [row["conversion_ms"] for row in measures],
                    "peak_sampled_combined_rss_bytes": [row["rss"]["peak_combined_rss_bytes"] for row in measures],
                    "worker_child_ms": [row.get("worker_child_ms") for row in measures] if arm == "candidate" else [],
                }
        output[mode] = {"verdict": "qualified_on_corpus" if len(rows) == required and not failures else "held",
                        "fixtures": len(cases), "positive_fixtures": positive_count,
                        "refusal_fixtures": len(cases) - positive_count, "required_attempts": required,
                        "verified_attempts": sum(row["verified"] for row in rows), "losses": losses,
                        "failed_attempts": [{key: row.get(key) for key in ("fixture", "arm", "attempt", "problem")}
                                            for row in failures], "cost": costs}
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path, help="Fresh evidence directory")
    parser.add_argument("--docling-python", required=True, type=Path, help="Pinned Docling worker interpreter")
    parser.add_argument("--tokenizer", required=True, type=Path, help="Pinned local tokenizer JSON")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--sample-interval", type=float, default=0.05)
    parser.add_argument("--only", action="append", help="Select a fixture id or control for a focused run")
    args = parser.parse_args()
    args.work = args.work.absolute()
    if (not args.docling_python.is_absolute() or not args.docling_python.is_file() or
            not args.tokenizer.is_absolute() or not args.tokenizer.is_file() or
            args.timeout <= 0 or args.sample_interval <= 0):
        parser.error("Absolute existing runtime paths and positive timing settings are required")
    args.work.mkdir(parents=True)
    fixtures = corpus()
    extra = controls(fixtures)
    known = set(fixture.name for fixture in fixtures) | set(control for control, _ in extra)
    if args.only and not set(args.only) <= known:
        parser.error(f"Unknown fixture or control: {sorted(set(args.only) - known)}")
    unique_fixtures = {fixture.name: fixture for fixture in (*fixtures, *(fixture for _, fixture in extra))}
    originals = freeze(args.work / "originals", unique_fixtures.values())
    attempts, checks = [], []
    source_start = module_fingerprint()
    write_json(args.work / "runtime.json", {"service_source_sha256_at_start": source_start})
    network = test_network_denial(args.docling_python)
    monitor_target = not args.only or "markdown-utf16-le" in args.only
    observer = local_resource_observer() if monitor_target else nullcontext([])
    with observer as opens:
        for fixture in fixtures:
            if args.only and fixture.name not in args.only:
                continue
            for arm in ("reference", "candidate"):
                rows = run_pair(args, fixture, originals[fixture.name], args.work / fixture.name / arm, arm)
                attempts.extend(rows)
                for row in rows:
                    print(json.dumps(row, ensure_ascii=False), flush=True)
        for control, fixture in extra:
            if args.only and control not in args.only:
                continue
            rows = run_pair(args, fixture, originals[fixture.name], args.work / "controls" / control,
                            "candidate", control)
            checks.extend(rows)
            for row in rows:
                print(json.dumps(row, ensure_ascii=False), flush=True)
    network["local_target_read_opens"] = len(opens)
    network["local_target_observations"] = opens
    network["local_target_observer_calibrated"] = monitor_target
    formats = format_totals(fixtures, attempts)
    source_end = module_fingerprint()
    source_stable = source_start == source_end
    controls_pass = len(checks) == 2 * len(extra) - 1 and all(row["verified"] for row in checks)
    passed = (bool(attempts or checks) and all(row["verified"] for row in attempts + checks)
              and not opens and source_stable)
    if not args.only:
        passed = passed and controls_pass and all(fmt["verdict"] == "qualified_on_corpus" for fmt in formats.values())
    for fmt in formats.values():
        if not controls_pass or opens or not source_stable:
            fmt["verdict"] = "held"
    write_json(args.work / "run.json",
               {"verified": passed, "selection": args.only, "service_source_sha256_at_start": source_start,
                "service_source_sha256_at_end": source_end, "service_source_stable": source_stable,
                "worker_tokenizer_sha256": fingerprint(args.tokenizer), "sampling_interval_ms": args.sample_interval * 1000,
                "cache_conditions": {"cold": "fresh service and SQLite instance",
                                     "warm": "new epoch in same service; fresh worker subprocess",
                                     "host": "host filesystem and installed packages already available"},
                "egress": network, "formats": formats, "attempts": attempts, "controls": checks})
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
