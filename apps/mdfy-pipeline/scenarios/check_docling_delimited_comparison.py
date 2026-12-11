"""Run SPEC-084 against authenticated loopback HTTP and read SQLite independently.

Pass the pinned worker, tokenizer and a new work directory. Only synthetic CSV
and TSV sources are sent. T-326 is exercised through its offline assembler.
"""

import argparse
from contextlib import closing, contextmanager, nullcontext
import csv
from fcntl import LOCK_EX, flock
from io import StringIO
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from time import monotonic
from uuid import uuid4

from check_docling_comparison import (
    ARMS, ATTEMPTS, MARKDOWN, ROOT, ComparisonError, RssSampler, check_out, digest,
    fingerprint, independent_commit, inspect_handoff, local_environment, markdown_boundaries,
    module_fingerprint, ms, read_json, require, service, write_json,
)
from check_docling_text_comparison import (
    independent_envelope, observed_fifo, one_log, rewrite_reply, sqlite_attempt, submit,
    test_network_denial, worker_script,
)
from docling_delimited_fixtures import CANARY, FILE_URL, REMOTE_URL, Fixture, bounds, corpus, inline_marker, refusals
from service_env import clean_environment
from t325_corpus import _digital_control


T326 = ROOT.parents[2] / "sandbox" / "t326-dsh-npm-2026-12-06"
HOST = ROOT.parent / "server"
WORKER_VERSION = "2.99.0"
CENSUS_KEYS = (
    "rows", "columns", "cells", "ragged_rows", "quote_irregular", "controls_removed", "long_cells",
    "texts_cut", "large_sheets", "sheets_not_sent", "rows_not_sent", "rows_omitted",
)
FIXTURE_MUTATIONS = {
    "changed-cell": 'reply["items"][0]["cells"][3]["text"] = "substituted fictional value"',
    "duplicate-cell": 'cells = reply["items"][0]["cells"]\ncells[3] = cells[2]',
    "missing-cell": 'reply["items"][0]["cells"].pop(3)',
    "relocated-cell": 'reply["items"][0]["cells"][3]["row"] = 17',
    "missing-proposal": 'reply["chunks"] = []',
    "foreign-proposal": 'reply["chunks"][0].append("#/tables/999")',
    "ambiguous-proposal": 'reply["chunks"][0].append(reply["chunks"][0][0])',
}
CONVERSION_FAULTS = {
    **dict.fromkeys(("changed-cell", "duplicate-cell", "missing-cell", "relocated-cell"),
                    "comparison_csv_cell_mismatch"),
    "worker-unavailable": "comparison_runtime_unavailable",
    "worker-failed": "comparison_worker_failed",
    "source-replaced": "source_changed",
}
HANDOFF_FAULTS = {
    "missing-proposal": "comparison_chunks_missing",
    "foreign-proposal": "comparison_chunk_reference_invalid",
    "ambiguous-proposal": "comparison_chunk_reference_invalid",
    "invalid-range": "comparison_csv_range_invalid",
    "inline-marker": "comparison_reserved_marker",
    "comparison-marker": "comparison_reserved_marker",
}


def census(fixture):
    return dict.fromkeys(CENSUS_KEYS, 0) | fixture.census


def letters(column):
    label = ""
    while column:
        column, digit = divmod(column - 1, 26)
        label = chr(65 + digit) + label
    return label


def transport_oracle(rows):
    """Serialize the independently addressed records using the transport contract."""
    width = max(len(fields) for _, fields in rows)
    data = StringIO(newline="")
    writer = csv.writer(data, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(['record "id"', *(letters(column) for column in range(1, width + 1))])
    for record, fields in rows:
        writer.writerow([record, *fields, *[""] * (width - len(fields))])
    return data.getvalue().encode("utf-8"), [len(rows) + 1, width + 1]


def freeze(work, fixtures):
    manifest, paths = [], {}
    for fixture in fixtures:
        directory = work / "originals" / fixture.name
        directory.mkdir(parents=True)
        path = directory / ("blob" if fixture.blob else fixture.filename)
        path.write_bytes(fixture.raw)
        paths[fixture.name] = path
        entry = {"id": fixture.name, "filename": fixture.filename, "submitted_name": path.name,
                 "host_alias": fixture.alias, "format_hint": "csv", "raw_sha256": digest(fixture.raw),
                 "raw_bytes": len(fixture.raw), "resolved_kind": fixture.signature, "settings": fixture.env,
                 "refusal": fixture.refusal, "refusal_limit": fixture.refusal_limit, "scope": fixture.scope,
                 "observed": fixture.observed, "form": fixture.form}
        if fixture.rows:
            oracle = {"records": fixture.records, "encoding": fixture.encoding, "encoding_basis": fixture.basis,
                      "delimiter": fixture.label, "separator": fixture.separator, "sep_line": fixture.directive,
                      "rows": [{"record": ordinal, "fields": fields} for ordinal, fields in fixture.rows],
                      "census": census(fixture), "display_assertions": fixture.display}
            entry["address_oracle_sha256"] = save_json(directory / "oracle.json", oracle)
            if not fixture.scope:
                transport, shape = transport_oracle(fixture.rows)
                entry.update(transport_sha256=digest(transport), transport_bytes=len(transport), shape=shape)
                if fixture.name.startswith("transport-"):
                    require(len(transport) == int(fixture.name.split("-")[1]), "frozen_transport_limit_fixture_differs")
        manifest.append(entry)
    save_json(work / "manifest.json", manifest)
    return paths


def save_json(path, value):
    write_json(path, value)
    return fingerprint(path)


def host_hints():
    names = ["Invented.CsV", "Keeper.TsV", "blob"]
    program = """import { hintOfName } from './src/FolderWatch.ts';
console.log(JSON.stringify(JSON.parse(process.argv[1]).map(name => hintOfName(name) ?? null)));"""
    observed = subprocess.run(["node", "--input-type=module", "-e", program, json.dumps(names)],
                              cwd=HOST, env=local_environment(), capture_output=True, timeout=10, check=True)
    hints = json.loads(observed.stdout)
    require(hints == ["csv", "csv", None], "host_hint_selection_differs")
    return dict(zip(names, hints, strict=True))


def runtime_fingerprint(args):
    sources = [Path(__file__), Path(__file__).with_name("docling_delimited_fixtures.py"),
               Path(__file__).with_name("check_docling_comparison.py"),
               Path(__file__).with_name("check_docling_text_comparison.py"),
               HOST / "src" / "FolderWatch.ts", T326 / "assemble_out.py", T326 / "check-structured.py"]
    return {"module": module_fingerprint(), "python": fingerprint(Path(sys.executable)),
            "worker": fingerprint(args.docling_python), "tokenizer": fingerprint(args.tokenizer),
            "sources": {path.name: fingerprint(path) for path in sources}}


@contextmanager
def resource_observer():
    CANARY.parent.mkdir(exist_ok=True)
    with CANARY.with_suffix(".lock").open("ab") as lock:
        flock(lock, LOCK_EX)
        with observed_fifo(CANARY) as opens:
            yield opens


@contextmanager
def database(instance):
    uri = (instance / "door.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=4)) as db:
        db.row_factory = sqlite3.Row
        yield db


def sqlite_schema(db):
    return {table: [row["name"] for row in db.execute(f"PRAGMA table_info({table})")]
            for table in ("items", "attempts", "events")}


def inspect_sqlite(instance, snapshot, changes, per_item, previous, directory):
    sha = snapshot["sha256"]
    with database(instance) as db:
        schemas = sqlite_schema(db)
        require({"item_id", "sha256", "kind", "source", "provenance", "epoch", "note_sha256", "reason"}
                <= set(schemas["items"]) and {"step", "released", "unit"} <= set(schemas["attempts"])
                and {"change", "fields", "seq", "at"} <= set(schemas["events"]), "unexpected_sqlite_schema")
        item = db.execute("SELECT kind, source, reason, provenance FROM items WHERE sha256 = ?", (sha,)).fetchone()
        stored = db.execute(
            "SELECT seq, at, item_id, change, fields FROM events WHERE item_id = ? "
            "AND change != 'fragment_metadata_written' ORDER BY seq", (snapshot["item_id"],),
        ).fetchall()
    events = [{"seq": row["seq"], "at": row["at"], "item_id": row["item_id"],
               "change": "started_again" if row["change"] == "restarted" else row["change"],
               **json.loads(row["fields"])} for row in stored]
    require(events == changes == per_item["events"] and not per_item["more"]
            and per_item["sha256"] == sha and per_item["item_id"] == snapshot["item_id"],
            "item_log_changes_db_disagree")
    commit = independent_commit(instance, snapshot, changes, previous)
    attempt = sqlite_attempt(instance, sha, commit)
    require(sum(unit["unit"] == commit["unit"] for unit in per_item["units"]) == 1, "item_log_conversion_unit_absent")
    require(item is not None and item["reason"] == snapshot["stages"]["convert"].get("reason"),
            "sqlite_conversion_reason_differs")
    provenance = json.loads(item["provenance"]) if item["provenance"] else None
    result = {**commit, "schema": schemas, "sqlite_attempt": attempt, "provenance": provenance,
              "kind": item["kind"], "source_path_sha256": digest(item["source"].encode())}
    save_json(directory / "commit.json", result)
    return result


def log_rows(log, marker):
    return [line for line in log.splitlines() if f"][{marker}]" in line]


def check_native_note(fixture, sha, path, note, body, spans):
    header = note["header"]
    require(header["sha256"] == sha and header["size_bytes"] == len(fixture.raw) and header["kind"] == fixture.signature,
            "note_source_identity_differs")
    if fixture.signature == "pdf":
        require(b"Single-column survey control" in body, "pdf_signature_reader_content_missing")
        return
    require(header["source_encoding"] == fixture.encoding
            and header["csv_dialect"] == {"delimiter": fixture.label, "sep_line": fixture.directive}
            and header["csv_census"] == census(fixture), "native_encoding_dialect_or_census_differs")
    require(isinstance(spans, list) and spans, "missing_committed_eligibility")
    cursor = 0
    for item in spans:
        require(item["start_byte"] == cursor and 0 <= cursor < item["end_byte"] <= len(body)
                and type(item["eligible"]) is bool, "invalid_committed_eligibility")
        body[cursor:item["end_byte"]].decode("utf-8")
        cursor = item["end_byte"]
    require(cursor == len(body), "eligibility_does_not_cover_body")
    require(body.endswith(b"\n") and all(example.encode() in body for example in fixture.display), "display_oracle_differs")
    require(b'record "id"' not in body and digest(path.read_bytes()) == sha, "generated_header_or_source_changed")
    if fixture.form == "large":
        require(b"**Shape**" in body and b"rows 1" in body and b"mdfy-csv-0-rows" in body
                and any(not s["eligible"] and b"entry 225" in body[s["start_byte"]:s["end_byte"]] for s in spans),
                "profile_sample_or_kept_rows_absent")
    if fixture.scope == "kept_units":
        require(any(not s["eligible"] and b"retained ending" in body[s["start_byte"]:s["end_byte"]] for s in spans)
                and b"<!--mdfy-csv-0-more-1-end-->" in body, "long_cell_remainder_not_kept")
    if not fixture.scope:
        independently_read_display(fixture, body, spans)
    if fixture.name == "tab-bom-resources":
        tokens = MARKDOWN.parse(body.decode())
        require(not any(child.type in {"image", "link_open", "html_inline"}
                        and (FILE_URL in (child.content or "") or REMOTE_URL in (child.content or "")
                             or FILE_URL in str(child.attrs) or REMOTE_URL in str(child.attrs))
                        for token in tokens for child in token.children or ()), "resource_markup_was_activated")


def independently_read_display(fixture, body, spans):
    expected = dict(fixture.rows)
    all_columns = sorted({index for fields in expected.values() for index, field in enumerate(fields, 1)
                          if field.strip(" \r\n\t")})
    seen = []
    for span in spans:
        start, end = span["start_byte"], span["end_byte"]
        block = body[start:end]
        if not span["eligible"] or not block.startswith(b"| # |"):
            continue
        tokens = MARKDOWN.parse(block.decode())
        rows = []
        for token in tokens:
            if token.type == "tr_open":
                rows.append([])
            if token.type == "inline":
                parts = []
                for part in token.children or ():
                    if part.type == "text":
                        parts.append(part.content)
                    elif part.type == "html_inline" and part.content == "<br>":
                        parts.append("\n")
                    else:
                        raise ComparisonError("cell_created_unexpected_inline_structure")
                rows[-1].append("".join(parts))
        require(rows[0] == ["#", *(letters(column) for column in all_columns)], "markdown_address_header_differs")
        for ordinal, *values in rows[1:]:
            record = int(ordinal)
            seen.append(record)
            fields = expected[record]
            display = []
            for column in all_columns:
                field = fields[column - 1] if column <= len(fields) else ""
                value = field.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").strip(" \n")
                if fixture.replay and (record, column) == (9, 4):
                    value = value[:100] + " … (D9)"
                display.append(value)
            require(values == display, f"independent_markdown_values_differ_at_record_{record}")
    require(seen == list(expected), "independent_markdown_lost_original_row_order")



def check_native_trace(log, fixture, facts):
    # The ordinary reader has its own operation. Correlate it through READER_RETURNED,
    # while the comparison adapter uses the convert unit's operation directly.
    returned = log_rows(log, "READER_RETURNED")
    owner = facts
    if returned:
        require(len(returned) == 1 and f'unit={facts["unit"]}' in returned[0].split(), "ordinary_reader_trace_not_correlated")
        operation = re.search(r"\breader_operation=(\S+)", returned[0])
        require(operation is not None, "ordinary_reader_operation_absent")
        selected = "\n".join(line for line in log.splitlines() if operation.group(1) in line)
        owner = {}
    else:
        selected = log
    one_log(selected, "CSV_DECODED", **owner, encoding=fixture.encoding, basis=fixture.basis,
            controls_removed=census(fixture)["controls_removed"])
    one_log(selected, "CSV_DIALECT_CHOSEN", **owner, delimiter=fixture.label, sep_line=int(fixture.directive))
    one_log(selected, "CSV_PARSED", **owner, records=fixture.records, form=fixture.form,
            **{key: census(fixture)[key] for key in ("rows", "columns", "cells", "ragged_rows", "quote_irregular")})


def parse_table_block(block):
    """Read actual displayed columns and statement order from the rendered block."""
    tokens = MARKDOWN.parse(block.decode())
    require(tokens[0].type == "table_open" and tokens[-1].type == "table_close"
            and sum(token.type == "table_open" for token in tokens) == 1, "item_does_not_slice_one_markdown_table")
    lines = block.splitlines()
    header = re.fullmatch(rb"\| # ((?:\| [A-Z]+ )+)\|", lines[0])
    require(header is not None, "display_column_addresses_absent")
    labels = re.findall(rb"[A-Z]+", header[1])
    return ([int(re.match(rb"\| (\d+) \|", line)[1]) for line in lines[2:]],
            [sum((byte - 64) * 26 ** power for power, byte in enumerate(reversed(label))) for label in labels])


def inspect_items(fixture, body, report, spans):
    items = report["items"]
    parent = report["csv"]["table_ref"]
    require(items and len({item["id"] for item in items}) == len(items), "duplicate_or_missing_physical_items")
    eligible = [span for span in spans if span["eligible"]]
    require(len(eligible) == len(items), "physical_items_not_bijective_with_eligible_blocks")
    all_records, paragraphs = [], []
    by_record = dict(fixture.rows)
    expected_columns = sorted({column for _, fields in fixture.rows for column, value in enumerate(fields, 1)
                               if value.strip(" \r\n\t")})
    for item, span in zip(items, eligible, strict=True):
        start, end = item["start_byte"], item["end_byte"]
        require((start, end) == (span["start_byte"], span["end_byte"])
                and item["headings"] == [] and item["location"]["table_ref"] == parent
                and item["id"] != parent, "physical_item_interval_heading_or_identity_differs")
        block = body[start:end]
        if item["kind"] == "table":
            records, columns = parse_table_block(block)
            require(item["location"]["records"] == records and item["location"]["columns"] == columns == expected_columns
                    and all(number in by_record for number in records), "table_item_source_ownership_differs")
            all_records.extend(records)
        elif item["kind"] == "paragraph":
            address = item["location"]
            record, column = address["record"], address["column"]
            require(block.startswith(f"**{letters(column)}{record}** · ".encode())
                    and by_record[record][column - 1].encode() in block, "long_cell_span_ownership_differs")
            paragraphs.append((record, column))
        else:
            raise ComparisonError("unexpected_physical_item_kind")
    require(all_records == list(by_record), "physical_tables_lose_or_repeat_addresses")
    if fixture.replay:
        require(paragraphs == [(9, 4)] and sum(item["kind"] == "table" for item in items) >= 2,
                "multi_block_or_long_paragraph_missing")


def confirm_refusal(call, reason):
    try:
        call()
    except (ComparisonError, ValueError) as error:
        require(str(error) == reason, f"unexpected_refusal_{error}")
        return reason
    raise ComparisonError(f"accepted_invalid_input_{reason}")


def chunks_at(cut, size):
    return [{"start_byte": 0, "end_byte": cut, "headings": []},
            {"start_byte": cut, "end_byte": size, "headings": []}]


def t326_replays(directory, body, report):
    sys.path.insert(0, str(T326))
    try:
        from assemble_out import assemble, boundary_plan
    finally:
        sys.path.remove(str(T326))
    chunks = report["chunks"]
    items = report["items"]
    boundaries = markdown_boundaries(body)
    legal = next(item["start_byte"] for item in items[1:] if item["start_byte"] in boundaries)
    table = next(item for item in items if item["kind"] == "table")
    lines = body[table["start_byte"]:table["end_byte"]].splitlines(keepends=True)
    internal = table["start_byte"] + sum(map(len, lines[:3]))
    require(table["start_byte"] < internal < table["end_byte"] and internal not in boundaries,
            "bad_replay_cut_is_not_between_table_rows")
    allowed = inspect_handoff(body, {**report, "chunks": chunks_at(legal, len(body))}, True)
    inspected = confirm_refusal(lambda: inspect_handoff(body, {**report, "chunks": chunks_at(internal, len(body))}, True),
                                "chunk_breaks_block_or_utf8_coverage")
    plan = boundary_plan(body, chunks, markdown_boundaries)
    require(legal in plan["allowed_starts"] and internal not in plan["allowed_starts"]
            and plan["required_starts"] == [0], "assembler_boundary_plan_differs")

    def proposal(cut):
        return json.dumps({"fields": {"doc_type": "note", "summary": "Fictional harbour observations."},
                           "fragment_starts": [0, cut]})

    out = assemble(body, proposal(legal), plan)
    (directory / "OUT").write_bytes(out)
    checked, restored = check_out(body, out, chunks)
    require(checked["status"] == "pass" and restored == body
            and checked["fragment_ranges"] == [[0, legal], [legal, len(body)]], "valid_structured_output_not_restored")
    rejected = confirm_refusal(lambda: assemble(body, proposal(internal), plan), "invalid fragment starts")
    # Supply a deliberately corrupted plan to obtain an otherwise well-formed OUT for
    # the independent validator. The real assembler plan above rejects this start.
    corrupt = assemble(body, proposal(internal), {**plan, "allowed_starts": [*plan["allowed_starts"], internal]})
    (directory / "OUT.invalid-table-cut").write_bytes(corrupt)
    invalid, restored = check_out(body, corrupt, chunks)
    require(invalid["status"] == "fail" and invalid["reason"] == "out_anchor_splits_protected_or_markdown_block"
            and restored == body, "independent_output_validator_accepted_table_cut")
    results = {"legal_cut": legal, "invalid_table_cut": internal, "plan": plan, "inspector_legal": allowed,
               "inspector_invalid": inspected, "assembler_invalid": rejected, "validator_legal": checked,
               "validator_invalid": invalid}
    save_json(directory / "t326-replays.json", results)
    return results


def prove_receipt_binding(directory, backing, note, report, raw, saved, previous):
    from memory_os.converters.docling_comparison import ComparisonError as ReceiptError, read_csv_receipt

    sha, epoch, unit = (report[key] for key in ("source_sha256", "epoch", "unit"))
    markdown = note["markdown"]
    require(read_csv_receipt(backing, sha, epoch, unit, markdown, saved) == report, "current_bound_receipt_unreadable")
    tampered = directory / "receipt-probes"
    tampered.mkdir()
    target = tampered / f"{sha}.{epoch}.json"
    target.write_bytes(raw + b" ")
    probes = {"wrong_unit": (backing, unit + "-different", markdown, saved),
              "wrong_note_bytes": (backing, unit, markdown + "\n", saved),
              "tampered_receipt_bytes": (tampered, unit, markdown, saved)}
    if previous is not None:
        old = (backing / f"{sha}.{previous['epoch']}.json").read_bytes()
        stale = tampered / "stale"
        stale.mkdir()
        (stale / target.name).write_bytes(old)
        probes["earlier_epoch_receipt"] = (stale, unit, markdown, saved)
    for label, (location, selected, source, proof) in probes.items():
        try:
            read_csv_receipt(location, sha, epoch, selected, source, proof)
        except ReceiptError as error:
            require(error.reason == "comparison_csv_receipt_invalid", "receipt_probe_refusal_differs")
        else:
            raise ComparisonError(f"receipt_probe_accepted_{label}")
    save_json(directory / "receipt-binding.json", {key: "comparison_csv_receipt_invalid" for key in probes})



def candidate_receipt(args, directory, fixture, backing, note, body, commit, facts, log, previous, control):
    sha, epoch, unit = facts["sha256"], facts["epoch"], facts["unit"]
    path = backing / f"{sha}.{epoch}.json"
    raw = path.read_bytes()
    report = json.loads(raw)
    (directory / "item-map.json").write_bytes(raw)
    saved = commit["provenance"]
    require(saved["comparison_receipt_sha256"] == digest(raw)
            and (saved["epoch"], saved["unit"], saved["note_sha256"]) == (epoch, unit, note["sha256"])
            and (report["source_sha256"], report["epoch"], report["unit"], report["note_sha256"])
            == (sha, epoch, unit, note["sha256"]) and report["markdown_sha256"] == digest(body),
            "receipt_note_source_or_attempt_digest_differs")
    if fixture.replay:
        prove_receipt_binding(directory, backing, note, report, raw, saved, previous)
    expected_transport, shape = transport_oracle(fixture.rows)
    observed = report["csv"]
    metrics, versions = report["metrics"], report["versions"]
    require(observed == {"encoding": fixture.encoding, "basis": fixture.basis, "delimiter": fixture.label,
                         "delimiter_character": fixture.separator, "sep_line": fixture.directive,
                         "census": census(fixture), "spans": saved["spans"], "transport_sha256": digest(expected_transport),
                         "table_ref": "#/tables/0", "shape": shape,
                         "rows": [{"record": ordinal, "fields": list(fields)} for ordinal, fields in fixture.rows]},
            "worker_recovered_coordinates_values_or_transport_differs")
    require(metrics["transport_sha256"] == observed["transport_sha256"]
            and metrics["matched_source_fields"] == sum(len(fields) for _, fields in fixture.rows)
            and metrics["proposal_count"] == len(metrics["docling_proposals"])
            and metrics["asset_count"] == 0 and metrics["worker_ms"] > 0
            and metrics["resource_fetch"] == {"local": False, "remote": False, "images": False}
            and metrics["egress"] == {"enforcement": "macos_deny_network", "recipients": [], "requests": 0, "request_bytes": 0}
            and not any(path.is_dir() for path in backing.iterdir()), "candidate_worker_or_resource_facts_differ")
    require(versions["docling"] == WORKER_VERSION and versions["docling-core"] == "2.82.0"
            and versions["transformers"] == "5.8.1" and versions["tokenizers"] == "0.22.2"
            and versions["tokenizer_sha256"] == fingerprint(args.tokenizer) and versions["chunk_max_tokens"] == 512,
            "actual_docling_or_chunker_identity_differs")
    handoff_reason = HANDOFF_FAULTS.get(control)
    one_log(log, "DOCLING_COMPARISON_EXTRACTED", **facts, items=1, docling=WORKER_VERSION,
            count=metrics["proposal_count"], duration_ms=metrics["worker_ms"])
    one_log(log, "DOCLING_COMPARISON_HANDOFF", **facts, outcome="failed" if handoff_reason else "ready",
            reason=handoff_reason or "-", body_sha256=digest(body), count=0 if handoff_reason else 1)
    result = {"worker_child_ms": metrics["worker_ms"], "worker_invocations": 1, "transport_shape": shape,
              "matched_source_fields": metrics["matched_source_fields"], "handoff": report["status"],
              "proposal_count": metrics["proposal_count"], "asset_count": metrics["asset_count"],
              "receipt_sha256": digest(raw), "versions": versions}
    if handoff_reason:
        require(report["status"] == "failed" and report["reason"] == handoff_reason and not report["chunks"]
                and report["chunk_parent"] is None and not (directory / "CHUNKS").exists(), "invalid_handoff_returned_valid_chunks")
        result["reason"] = handoff_reason
        if control == "comparison-marker":
            require(b"<!--mdfy-v3-17-open-f1-->" in body, "comparison_marker_injection_did_not_run")
        return result
    require(report["status"] == "ready" and report["reason"] is None
            and report["chunk_parent"] == {"table_ref": observed["table_ref"]}
            and all(proposal == ["#/tables/0"] for proposal in metrics["docling_proposals"]),
            "verified_table_proposals_missing_or_unowned")
    inspected = inspect_handoff(body, report, True)
    inspect_items(fixture, body, report, saved["spans"])
    (chunk,) = report["chunks"]
    require(chunk["start_byte"] == 0 and chunk["end_byte"] == len(body) and chunk["headings"] == [],
            "coalesced_chunk_not_full_source")
    save_json(directory / "CHUNKS", report["chunks"])
    result.update(inspector=inspected, chunks=1)
    if fixture.replay:
        require(metrics["proposal_count"] > 1, "pinned_chunker_did_not_subdivide_docling_table")
        result["t326_replays"] = t326_replays(directory, body, report)
    return result


def refusal_probe(fixture, arm, snapshot, log, facts, backing, previous, control):
    reason = CONVERSION_FAULTS.get(control)
    if control == "malformed-after-success" and previous:
        reason = "comparison_reply_invalid"
    expected = fixture.refusal or reason or ("comparison_csv_scope_limit" if arm == "candidate" and fixture.scope else None)
    if expected is None:
        return None
    wanted = "unsupported" if expected in {"empty_source", "csv_not_text", "csv_encoding_unsupported"} else "failed"
    conversion = snapshot["stages"]["convert"]
    require(conversion.get("reason") == expected and conversion["state"] == wanted,
            f"unexpected_conversion_{conversion['state']}_{conversion.get('reason')}")
    require(snapshot["note"] is None and not log_rows(log, "DOCLING_COMPARISON_EXTRACTED")
            and not log_rows(log, "DOCLING_COMPARISON_HANDOFF"), "nonqualifying_attempt_published_candidate")
    if backing:
        report_path = backing / f"{facts['sha256']}.{facts['epoch']}.json"
        require(not report_path.exists(), "nonqualifying_attempt_kept_receipt")
        if reason:
            stage = "source" if control == "source-replaced" else "worker"
            one_log(log, "UNIT_FAILED", **facts, stage=stage, reason=reason)
            if control == "malformed-after-success":
                prior = backing / f"{facts['sha256']}.{previous['epoch']}.json"
                require(prior.is_file() and read_json(prior)["status"] == "ready"
                        and fingerprint(prior) == previous["receipt_sha256"], "prior_success_artifact_missing")
        elif fixture.scope:
            observed = {"count": fixture.observed} if fixture.observed is not None else {}
            if fixture.scope == "form":
                observed = {"form": fixture.form}
            one_log(log, "DOCLING_COMPARISON_CSV_HELD", **facts, reason=expected, limit_kind=fixture.scope, **observed)
            one_log(log, "UNIT_FAILED", **facts, stage="scope", reason=expected)
        else:
            limit = {"limit_kind": fixture.refusal_limit} if fixture.refusal_limit else {}
            one_log(log, "UNIT_FAILED", **facts, stage="source" if expected == "source_limit" else "admission", reason=expected, **limit)
    elif fixture.refusal:
        rows = log_rows(log, "READER_RETURNED")
        require(len(rows) == 1 and f"reason={expected}" in rows[0].split(), "ordinary_refusal_trace_missing")
        if fixture.refusal_limit:
            operation = re.search(r"\breader_operation=(\S+)", rows[0])
            require(operation is not None and any(operation[1] in line and f"limit_kind={fixture.refusal_limit}" in line.split()
                                                  for line in log.splitlines()), "ordinary_reader_refusal_limit_missing")
    return {"disposition": "held" if arm == "candidate" and fixture.scope else "failed" if reason else "refused",
            "reason": expected, "limit": fixture.scope or fixture.refusal_limit,
            "worker_invocations": int(reason is not None and control != "worker-unavailable")}


def run_attempt(args, api, fixture, path, directory, backing, previous, arm, control):
    directory.mkdir()
    sha = digest(fixture.raw)
    log_path = directory.parent / "service.log"
    offset = log_path.stat().st_size
    result = {"fixture": fixture.name, "format": fixture.alias, "arm": arm, "control": control,
              "attempt": "warm" if previous else "cold", "raw_sha256": sha, "raw_bytes": len(fixture.raw),
              "service_pid": api.process.pid, "startup_ms": api.startup_ms if previous is None else None}
    sampler = RssSampler(api.process.pid, args.sample_interval)
    started = monotonic()
    try:
        with sampler:
            require(path.read_bytes() == fixture.raw, "source_changed_before_submission")
            submitted = (api.call("POST", f"/v1/notes/{sha}/again", {"wait_seconds": 0}) if previous
                         else submit(api, path, sha, "csv"))
            snapshot = api.final(sha, previous["epoch"] if previous else None, args.timeout)
            wall_time = ms(started)
        changes = api.changes(sha)
        per_item = api.call("GET", f"/v1/notes/{sha}/log")
        for name, value in (("submission", submitted), ("http-result", snapshot),
                            ("changes", changes), ("item-log", per_item)):
            save_json(directory / f"{name}.json", value)
        require(snapshot["sha256"] == sha, "http_source_digest_differs")
        commit = inspect_sqlite(directory.parent / "instance", snapshot, changes, per_item, previous, directory)
        require(commit["kind"] == fixture.signature and commit["source_path_sha256"] == digest(str(path).encode()),
                "sqlite_intake_kind_or_path_differs")
        facts = {key: commit[key] for key in ("item_id", "epoch", "unit")} | {"sha256": sha}
        result.update(epoch=commit["epoch"], unit=commit["unit"], conversion=commit["committed_convert"],
                      route=commit["route"], conversion_ms=commit["conversion_ms"], wall_ms=wall_time)
        log = log_path.read_bytes()[offset:].decode()
        require(not any(log_rows(log, marker) for marker in
                        ("MODEL_STARTED", "PAGE_MODEL_STARTED", "DESCRIPTION_STARTED", "MODEL_CALL_STARTED"))
                and str(path) not in log and api.token not in log, "conversion_trace_has_private_content_or_model_use")
        if previous is None:
            one_log(log, "SOURCE_CHECKED", operation=submitted["operation"], sha256=sha, format="csv",
                    size_bytes=len(fixture.raw))
            one_log(log, "SOURCE_VERIFIED", operation=submitted["operation"], sha256=sha)
            one_log(log, "ROUTE_SELECTED", operation=submitted["operation"], sha256=sha, kind=fixture.signature)
        candidate = arm == "candidate" and control != "unlisted" and fixture.signature == "csv"
        if candidate:
            one_log(log, "DOCLING_COMPARISON_SELECTED", **facts, route="docling-comparison")
        else:
            require(not log_rows(log, "DOCLING_COMPARISON_SELECTED"), "unlisted_or_signature_control_selected_candidate")
        failed = refusal_probe(fixture, arm, snapshot, log, facts, backing, previous, control)
        if failed:
            result.update(failed)
            if control == "source-replaced":
                require(path.read_bytes() != fixture.raw, "source_replacement_not_observed")
        else:
            note = snapshot["note"]
            require(note is not None and commit["committed_convert"] == "done", "no_readable_note")
            body = independent_envelope(note)
            (directory / "CONVERSION.md").write_bytes(note["markdown"].encode())
            (directory / "SOURCE").write_bytes(body)
            provenance = commit["provenance"] or {}
            check_native_note(fixture, sha, path, note, body, provenance.get("spans"))
            if fixture.signature == "csv":
                check_native_trace(log, fixture, facts)
                save_json(directory / "spans.json", provenance["spans"])
            converter = note["header"]["converter"]
            require((candidate and converter == commit["route"] == "docling-comparison")
                    or (fixture.signature == "csv" and not candidate and converter == "csv-rfc4180/1")
                    or (fixture.signature == "pdf" and converter != "docling-comparison"),
                    "actual_conversion_reader_differs")
            result.update(converter=converter, disposition="candidate" if candidate else "reference",
                          note_sha256=note["sha256"], source_sha256=digest(body), source_bytes=len(body),
                          spans_sha256=fingerprint(directory / "spans.json"), worker_invocations=0)
            if candidate:
                result.update(candidate_receipt(args, directory, fixture, backing, note, body, commit, facts, log, previous, control))
                if result["handoff"] == "failed":
                    result["disposition"] = "handoff_failed"
            elif backing:
                require(not (backing / f"{sha}.{commit['epoch']}.json").exists(), "reference_published_candidate_receipt")
        sample = sampler.report()
        require(sample["samples"] > 0 and sample["peak_combined_rss_bytes"] > 0, "process_rss_sampling_absent")
        result["verified"] = True
    except (ComparisonError, OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as error:
        result.update(verified=False, problem=str(error))
    finally:
        result["rss"] = sampler.report()
        (directory / "conversion.log").write_bytes(log_path.read_bytes()[offset:])
        save_json(directory / "receipt.json", result)
    return result


def mismatch_control(api, fixture, path, sha, directory):
    wrong = "0" * 64
    submitted = submit(api, path, wrong, "csv")
    request = submitted["submission"]["id"]
    refusal = confirm_refusal(lambda: api.call("GET", f"/v1/notes/{wrong}?submission_id={request}&wait_seconds=1"),
                              "http_409_changed_since_submitted")
    log = (directory / "service.log").read_text()
    one_log(log, "DIGEST_MISMATCH", operation=submitted["operation"], sha256=wrong, verified=sha)
    one_log(log, "RECEIPT_REFUSED", operation=submitted["operation"], sha256=wrong,
            submission_id=request, reason="changed_since_submitted")
    with database(directory / "instance") as db:
        schema = sqlite_schema(db)
        require(all(schema.values()) and all(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
                                             for table in ("items", "attempts")), "wrong_source_admitted_or_started")
    result = {"verified": True, "fixture": fixture.name, "format": fixture.alias, "arm": "candidate",
              "control": "digest-mismatch", "disposition": "refused", "reason": "changed_since_submitted",
              "http_refusal": refusal, "worker_invocations": 0}
    save_json(directory / "submission.json", submitted)
    save_json(directory / "receipt.json", result)
    return result


def service_fault(directory, control):
    """Inject a single boundary fault at Python startup in this loopback service."""
    hook = directory / "hook"
    hook.mkdir()
    if control == "invalid-range":
        code = """from memory_os.converters import docling_delimited_trial as target
original = target.physical_items

def invalid_items(*args, **kwargs):
    items = original(*args, **kwargs)
    items[0]["end_byte"] -= 1
    return items

target.physical_items = invalid_items
"""
    else:
        code = """from memory_os.converters import csv_table as target
original = target.render

def marked_render(native):
    rendered = original(native)
    addition = "<!--mdfy-v3-17-open-f1-->\\n"
    end = {**rendered.spans[-1], "end_byte": rendered.spans[-1]["end_byte"] + len(addition)}
    return rendered._replace(body=rendered.body + addition, spans=[*rendered.spans[:-1], end])

target.render = marked_render
"""
    (hook / "sitecustomize.py").write_text(code)
    return str(hook)


def prepare_worker(args, fixture, path, directory, backing, control):
    python = args.docling_python
    replacement = path
    sentinel = backing / "worker-invoked"
    if fixture.refusal or fixture.scope:
        python = backing / "must-not-run-python"
        worker_script(python, args.docling_python,
                      f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\nraise SystemExit(91)")
    elif control == "worker-unavailable":
        python = backing / "unavailable-python"
    elif control == "worker-failed":
        python = backing / "failure-python"
        worker_script(python, args.docling_python, "import sys\nsys.stdin.buffer.read()\nraise SystemExit(73)")
    elif control == "malformed-after-success":
        python = backing / "switching-python"
        worker_script(python, args.docling_python,
                      "import os, sys\nos.execv(sys.executable, [sys.executable, *sys.argv[1:]])")
    elif control in FIXTURE_MUTATIONS:
        python = backing / "mutation-python"
        rewrite_reply(python, args.docling_python, FIXTURE_MUTATIONS[control])
    elif control == "source-replaced":
        python = backing / "source-replacement-python"
        replacement = directory / "source-under-test"
        rewrite_reply(python, args.docling_python, f"""host = Path({str(replacement)!r})
changed = host.with_suffix(".replacement")
changed.write_bytes(b"Changed synthetic source.\\n")
changed.replace(host)
""".rstrip())
    return python, replacement, sentinel


def run_pair(args, fixture, path, directory, arm, control=None):
    directory.mkdir(parents=True)
    configured = dict(fixture.env)
    backing = sentinel = python = None
    if arm == "candidate":
        backing = directory / "candidate"
        backing.mkdir()
        sha = digest(fixture.raw)
        save_json(backing / "allow.json", {} if control == "unlisted" else {sha: "csv"})
        python, path, sentinel = prepare_worker(args, fixture, path, directory, backing, control)
        configured.update(MEMORY_OS_T325_DIRECTORY=str(backing), MEMORY_OS_T325_PYTHON=str(python),
                          MEMORY_OS_T325_TOKENIZER=str(args.tokenizer))
        if control in {"invalid-range", "comparison-marker"}:
            configured["PYTHONPATH"] = service_fault(directory, control)
    environment = clean_environment(local_environment(), **configured)
    results = []
    try:
        with service(directory, environment) as api:
            status = api.call("GET", "/v1/status")
            require(not any(status["models"].values()), "unexpected_model_role_configured")
            save_json(directory / "status.json", status)
            if control == "digest-mismatch":
                return [mismatch_control(api, fixture, path, digest(fixture.raw), directory)]
            previous = None
            for attempt in ATTEMPTS:
                if previous and control == "malformed-after-success":
                    worker_script(python, args.docling_python,
                                  "import sys\nsys.stdin.buffer.read()\nprint('{broken JSON')\n")
                if control == "source-replaced":
                    path.write_bytes(fixture.raw)
                measured = run_attempt(args, api, fixture, path, directory / attempt, backing, previous, arm, control)
                results.append(measured)
                if not measured["verified"] or ("epoch" not in measured):
                    break
                previous = measured
            require(sentinel is None or not sentinel.exists(), "refusal_or_scope_invoked_worker")
    except (ComparisonError, OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as error:
        result = {"fixture": fixture.name, "arm": arm, "control": control, "verified": False, "problem": str(error)}
        save_json(directory / "service-failure.json", result)
        results.append(result)
    return results


def controls():
    baseline = corpus()[0]
    pdf, _ = _digital_control()
    return {
        **dict.fromkeys(FIXTURE_MUTATIONS, baseline),
        **dict.fromkeys(("unlisted", "digest-mismatch", "worker-failed", "worker-unavailable", "source-replaced",
                        "invalid-range", "comparison-marker", "malformed-after-success"), baseline),
        "inline-marker": inline_marker(),
        "pdf-signature": Fixture("pdf-with-csv-suffix", "Survey.CSV", pdf, signature="pdf"),
    }


def arm_agreement(fixtures, attempts):
    results = {}
    for fixture in fixtures:
        rows = [row for row in attempts if row["fixture"] == fixture.name and row["verified"]]
        stats = {"format": fixture.alias, "expected_disposition": (
            "refused" if fixture.refusal else "held" if fixture.scope else "qualifies"),
            "shape": [len(fixture.rows), max((len(fields) for _, fields in fixture.rows), default=0)],
            "checked_attempts": len(rows)}
        if len(rows) != len(ARMS) * len(ATTEMPTS):
            results[fixture.name] = {**stats, "agreement": False, "reason": "unverified_or_missing_attempt"}
        elif fixture.refusal:
            results[fixture.name] = {**stats, "agreement": len({(row["conversion"], row["reason"]) for row in rows}) == 1,
                                     "reason": fixture.refusal}
        elif fixture.scope:
            reference = [row for row in rows if row["arm"] == "reference"]
            candidate = [row for row in rows if row["arm"] == "candidate"]
            results[fixture.name] = {**stats, "agreement": len({row["source_sha256"] for row in reference}) == 1
                                     and all(row["disposition"] == "held" and row["worker_invocations"] == 0
                                             for row in candidate), "reason": fixture.scope}
        else:
            result = len({(row["source_sha256"], row["spans_sha256"]) for row in rows}) == 1
            results[fixture.name] = {**stats, "agreement": result, "paired_epochs": 2 if result else 0,
                                     "body_sha256": rows[0]["source_sha256"], "eligibility_sha256": rows[0]["spans_sha256"]}
    return results


def format_totals(fixtures, attempts, agreements, qualifies, checks):
    formats = {}
    for alias in ("csv", "tsv"):
        cases = {fixture.name: agreements[fixture.name] for fixture in fixtures if fixture.alias == alias}
        rows = [row for row in attempts if row.get("format") == alias]
        cost = {}
        for arm in ARMS:
            for attempt in ATTEMPTS:
                matched = [row for row in rows if row["arm"] == arm and row.get("attempt") == attempt
                           and row["verified"] and cases[row["fixture"]]["expected_disposition"] == "qualifies"]
                cost[f"{arm}_{attempt}"] = [
                    {"fixture": row["fixture"], "wall_ms": row["wall_ms"], "conversion_ms": row["conversion_ms"],
                     "startup_ms": row["startup_ms"], "worker_child_ms": row.get("worker_child_ms"),
                     "rss_samples": row["rss"]["samples"], "sample_interval_ms": row["rss"]["interval_ms"],
                     "peak_sampled_combined_rss_bytes": row["rss"]["peak_combined_rss_bytes"]}
                    for row in matched]
        formats[alias] = {"verdict": "qualified_on_tested_compact_envelope" if qualifies else "unqualified",
                          "cases": cases, "cost": cost, "verified_attempts": sum(row["verified"] for row in rows),
                          "verified_paired_epochs": sum(case.get("paired_epochs", 0) for case in cases.values()),
                          "controls": [{key: row.get(key) for key in ("control", "attempt", "disposition", "reason", "verified")}
                                       for row in checks if row.get("format") == alias]}
    return formats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--docling-python", required=True, type=Path)
    parser.add_argument("--tokenizer", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--sample-interval", type=float, default=0.05)
    parser.add_argument("--only", action="append", help="Select a fixture ID or a control for focused HTTP diagnostics")
    args = parser.parse_args()
    args.work = args.work.absolute()
    if (not args.docling_python.is_absolute() or not args.docling_python.is_file()
            or not args.tokenizer.is_absolute() or not args.tokenizer.is_file()
            or args.sample_interval <= 0 or args.timeout <= 0):
        parser.error("Absolute installed runtime paths and positive timing settings are required")
    fixtures = (*corpus(), *bounds(), *refusals())
    extra = controls()
    allowed = {fixture.name for fixture in fixtures} | set(extra)
    chosen = set(args.only or allowed)
    if not chosen <= allowed:
        parser.error(f"Unknown selection {sorted(chosen - allowed)}")
    args.work.mkdir(parents=True)
    unique = {fixture.name: fixture for fixture in (*fixtures, *extra.values())}
    paths = freeze(args.work, unique.values())
    before = runtime_fingerprint(args)
    save_json(args.work / "runtime.json", before)
    hints = host_hints()
    network = test_network_denial(args.docling_python)
    monitor = "tab-bom-resources" in chosen
    attempts, checks = [], []
    with resource_observer() if monitor else nullcontext([]) as opens:
        for fixture in fixtures:
            if fixture.name not in chosen:
                continue
            for arm in ARMS:
                rows = run_pair(args, fixture, paths[fixture.name], args.work / fixture.name / arm, arm)
                attempts.extend(rows)
                for row in rows:
                    print(json.dumps(row, ensure_ascii=False), flush=True)
        for name, fixture in extra.items():
            if name not in chosen:
                continue
            rows = run_pair(args, fixture, paths[fixture.name], args.work / "controls" / name, "candidate", name)
            checks.extend(rows)
            for row in rows:
                print(json.dumps(row, ensure_ascii=False), flush=True)
    network.update(local_target_read_opens=len(opens), local_target_observations=opens,
                   local_target_observer_calibrated=monitor, requests=0, request_bytes=0, asset_count=0)
    after = runtime_fingerprint(args)
    agreements = arm_agreement([fixture for fixture in fixtures if fixture.name in chosen], attempts)
    expected_attempts = sum(fixture.name in chosen for fixture in fixtures) * len(ARMS) * len(ATTEMPTS)
    expected_controls = sum((1 if name == "digest-mismatch" else 2) for name in extra if name in chosen)
    complete = (before == after and len(attempts) == expected_attempts and len(checks) == expected_controls
                and not opens and all(row["verified"] for row in (*attempts, *checks))
                and all(case["agreement"] for case in agreements.values()))
    qualified = complete and not args.only
    save_json(args.work / "run.json",
              {"verified": complete, "qualified": qualified, "selection": args.only, "runtime_at_start": before,
               "runtime_at_end": after, "runtime_stable": before == after, "host_hint_selection": hints,
               "sampling_interval_ms": args.sample_interval * 1000,
               "cache_conditions": {"cold": "fresh service and SQLite instance",
                                    "warm": "new epoch in same service; fresh worker subprocess",
                                    "host": "host filesystem and installed packages already available"},
               "egress": network, "attempts": attempts, "controls": checks,
               "formats": format_totals([fixture for fixture in fixtures if fixture.name in chosen],
                                        attempts, agreements, qualified, checks)})
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
