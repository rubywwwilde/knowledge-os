"""Local structural handoff for a native timed speech note. The media never enters Docling.

The worker loads this module by path in its isolated interpreter. Service dependencies
are imported inside parent functions.
"""

from dataclasses import replace
from hashlib import sha256
import html
import json
import math
import re
from time import monotonic

MODE = "local-media"
CUE_LIMIT = 2048
VTT_LIMIT = 2 * 1024**2
REPLY_LIMIT = 8 * 1024**2
WORKER_SECONDS = 90
PUBLICATION_RESERVE = 5
PREFIX = "cue: "
PINS = {
    "docling": "2.99.0",
    "docling-core": "2.82.0",
    "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08",
}
CLOCK = r"[0-9]{2}:[0-5][0-9]:[0-5][0-9]\.[0-9]{3}"
TIMES = re.compile(f"({CLOCK}) --> ({CLOCK})")


class Held(ValueError):
    """Fixed comparison disposition. The native recognition result remains authoritative."""


def digest(data):
    return sha256(data).hexdigest()


def receipt_name(digest_key, epoch, unit):
    """Retries of one epoch receive independent evidence files."""
    return f"{digest_key}.{epoch}.{digest(unit.encode())}.json"


def trial_allowed(roles, source_digest):
    """Allow local Whisper, and bypass restricted or externally configured routes."""
    from ..model_roles import text_limit_of

    if roles.policy is not None and roles.policy.layer != "synthetic":
        return False
    return (
        roles.allowed_digest is None
        and not roles.allowed_pages
        and text_limit_of(roles, source_digest) is None
        and roles.page_role is None
    )


def clock(ms):
    minutes, tail = divmod(ms, 60_000)
    hours, minutes = divmod(minutes, 60)
    seconds, millis = divmod(tail, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"


def carrier(segments):
    if not 0 < len(segments) <= CUE_LIMIT:
        raise Held("comparison_media_cue_limit")
    data = bytearray(b"WEBVTT\n\n")
    for n, cue in enumerate(segments, 1):
        if "mdfy-v3-0-" in cue.text:
            raise Held("comparison_reserved_marker")
        if len(cue.text) > VTT_LIMIT:
            raise Held("comparison_media_vtt_limit")
        line = (
            f"clip-{n}\n{clock(cue.start_ms)} --> {clock(cue.end_ms)}\n"
            f"{PREFIX}{html.escape(cue.text, quote=False)}\n\n"
        ).encode()
        if len(data) + len(line) > VTT_LIMIT:
            raise Held("comparison_media_vtt_limit")
        data.extend(line)
    return bytes(data)


def carrier_count(wire):
    """Only our three-line cue dialect can enter the VTT parser."""
    if not 0 < len(wire) <= VTT_LIMIT or not wire.startswith(b"WEBVTT\n\n") or not wire.endswith(b"\n\n"):
        raise Held("comparison_media_vtt_invalid")
    if wire.count(b"\n\n") > CUE_LIMIT + 1:
        raise Held("comparison_media_cue_limit")
    try:
        groups = wire[8:-2].decode().split("\n\n")
    except UnicodeError:
        raise Held("comparison_media_vtt_invalid") from None
    previous = "00:00:00.000"
    for ordinal, group in enumerate(groups, 1):
        lines = group.split("\n")
        if len(lines) != 3 or lines[0] != f"clip-{ordinal}" or not lines[2].startswith(PREFIX):
            raise Held("comparison_media_vtt_invalid")
        times = TIMES.fullmatch(lines[1])
        payload = lines[2][len(PREFIX) :]
        if (
            not times
            or not previous <= times[1] < times[2] <= "02:00:00.000"
            or not payload
            or not payload.strip()
            or "mdfy-v3-0-" in payload
            or "\r" in payload
            or "\x00" in payload
            or html.escape(html.unescape(payload), quote=False) != payload
        ):
            raise Held("comparison_media_vtt_invalid")
        previous = times[2]
    return len(groups)


def extract_vtt(source, worker):
    """Convert bounded, locally derived captions and return only cue and chunk evidence."""
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter

    try:
        expected = carrier_count(source)
    except Held:
        raise worker.WorkerError("media-vtt-invalid") from None
    tokenizer, versions = worker.worker_versions()
    if any(versions.get(k) != v for k, v in PINS.items()):
        raise worker.WorkerError("media-version-mismatch")
    converter = DocumentConverter(allowed_formats=[InputFormat.VTT])
    result = worker.convert_document(converter, "vtt", source)
    items = []
    for row in worker.docling_items(result.document):
        if (
            len(items) == expected
            or not isinstance(getattr(row, "text", None), str)
            or len(row.source or []) != 1
        ):
            raise worker.WorkerError("media-item-invalid")
        track = row.source[0].model_dump(mode="json")
        if track.get("kind") != "track" or track.get("voice") is not None:
            raise worker.WorkerError("media-item-invalid")
        items.append(
            {
                "id": row.self_ref,
                "text": row.text,
                "identifier": track["identifier"],
                "start_seconds": track["start_time"],
                "end_seconds": track["end_time"],
            }
        )
    if len(items) != expected:
        raise worker.WorkerError("media-cue-count")
    proposals = []
    refs = 0
    for group in worker.chunk_references(result.document, worker.hybrid_chunker(tokenizer)):
        refs += len(group)
        if len(proposals) >= 8192 or refs > 65536:
            raise worker.WorkerError("media-chunk-limit")
        proposals.append(group)
    reply = {
        "items": items,
        "chunks": proposals,
        "versions": versions,
        "metrics": {
            "transport_sha256": digest(source),
            "backend": converter.format_to_options[InputFormat.VTT].backend.__name__,
            "cue_count": expected,
        },
    }
    if len(json.dumps(reply, ensure_ascii=False).encode()) > REPLY_LIMIT:
        raise worker.WorkerError("media-reply-limit")
    return reply


def milliseconds(seconds):
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 <= seconds <= 7200:
        raise Held("comparison_media_time_invalid")
    return round(seconds * 1000)


def source_map(header, body, segments):
    """Locate the rendered, escaped text and its owning list row in the exact SOURCE."""
    from ..speech import timeline
    from ..compact_wire import literal

    heading = b"## Transcript\n\n"
    title_start = body.index(heading)
    list_start = title_start + len(heading)
    appendix_start = body.index(timeline.APPENDIX.encode())
    cursor = list_start
    rows = []
    for n, cue in enumerate(segments, 1):
        end = body.index(b"\n", cursor, appendix_start) + 1
        line = body[cursor : end - 1].decode()
        match = timeline.TEXT_ROW.fullmatch(line)
        if match is None or match[1] != str(n) or match[2] != literal(cue.text):
            raise Held("comparison_media_source_range_invalid")
        text_start = cursor + len(line[: match.start(2)].encode())
        location = {
            "origin": "local_asr",
            "source_sha256": header["sha256"],
            "stream": header["audio_stream"],
            "cue": n,
            "identifier": f"clip-{n}",
            "start_ms": cue.start_ms,
            "end_ms": cue.end_ms,
            "logical_start_byte": cue.start_byte,
            "logical_end_byte": cue.end_byte,
            "spoken_start_byte": text_start,
            "spoken_end_byte": end - 1,
            "text_sha256": digest(cue.text.encode()),
        }
        rows.append(
            {
                "id": f"#/texts/{n - 1}",
                "kind": "speech",
                "headings": ["Transcript"],
                "location": location,
                "start_byte": cursor,
                "end_byte": end,
            }
        )
        cursor = end
    if body[cursor:appendix_start] != b"\n":
        raise Held("comparison_media_source_range_invalid")
    rows[-1]["end_byte"] = appendix_start

    def generated(label, h, start, end):
        return {
            "id": label,
            "kind": "generated",
            "headings": [h],
            "location": {"origin": "generated", "role": label},
            "start_byte": start,
            "end_byte": end,
        }

    return (
        [
            generated("time-contents", "Time Contents", 0, title_start),
            generated("transcript-heading", "Transcript", title_start, list_start),
            *rows,
            generated("timing-appendix", "Transcript", appendix_start, len(body)),
        ],
        {
            "time_contents": [0, title_start],
            "transcript_list": [list_start, cursor],
            "timing_appendix": [appendix_start, len(body)],
        },
    )


def checked_items(segments, wire, reply):
    if (
        any(reply["versions"].get(k) != v for k, v in PINS.items())
        or reply["metrics"].get("transport_sha256") != digest(wire)
        or reply["metrics"].get("backend") != "WebVTTDocumentBackend"
    ):
        raise Held("comparison_media_worker_mismatch")
    rows = reply["items"]
    if len(rows) != len(segments) or reply["metrics"].get("cue_count") != len(segments):
        raise Held("comparison_media_cue_count")
    for n, (cue, row) in enumerate(zip(segments, rows, strict=True), 1):
        raw = row["text"]
        if (
            row["id"] != f"#/texts/{n - 1}"
            or row["identifier"] != f"clip-{n}"
            or raw != PREFIX + html.escape(cue.text, quote=False)
            or html.unescape(raw[len(PREFIX) :]) != cue.text
        ):
            raise Held("comparison_media_cue_mismatch")
        if (milliseconds(row["start_seconds"]), milliseconds(row["end_seconds"])) != (
            cue.start_ms,
            cue.end_ms,
        ):
            raise Held("comparison_media_time_mismatch")
    return checked_proposals(reply["chunks"], [r["id"] for r in rows])


def checked_proposals(groups, references):
    refs = {ref: number for number, ref in enumerate(references)}
    covered = set()
    previous_ref = -1
    if not groups or len(groups) > 8192:
        raise Held("comparison_media_proposals_missing")
    for group in groups:
        if (
            not isinstance(group, list)
            or not group
            or any(not isinstance(r, str) or r not in refs for r in group)
        ):
            raise Held("comparison_media_chunk_reference_invalid")
        positions = [refs[ref] for ref in group]
        if positions != sorted(set(positions)) or positions[0] < previous_ref:
            raise Held("comparison_media_chunk_reference_invalid")
        previous_ref = positions[-1]
        covered.update(group)
    if covered != refs.keys():
        raise Held("comparison_media_chunk_coverage_invalid")
    return groups


def project(body_size, protected, *, required_starts=(), max_block_bytes=None):
    """All recognized cues occupy one indivisible Markdown list. Preserve both source headings.

    A caller requiring an extra cut must prove it is a legal Markdown boundary. The
    canonical layout has a heading/list and an appendix boundary within Transcript.
    No consumer soft-window goal is treated as a hard limit.
    """
    heading = protected["time_contents"][1]
    list_start, list_end = protected["transcript_list"]
    appendix_start = protected["timing_appendix"][0]
    if max_block_bytes is not None and any(
        end - start > max_block_bytes for start, end in ((list_start, list_end), (appendix_start, body_size))
    ):
        raise Held("comparison_media_protected_limit")
    legal = {0, heading, list_start, appendix_start}
    if not set(required_starts) <= legal:
        raise Held("comparison_media_recut_unavailable")
    starts = sorted({0, heading, *required_starts})
    return [
        {
            "start_byte": start,
            "end_byte": end,
            "headings": ["Time Contents" if start < heading else "Transcript"],
        }
        for start, end in zip(starts, [*starts[1:], body_size], strict=True)
    ]


def prepare(trial, item, native, trace, *, unit, confirm_attempt, deadline=None):
    """Attach local comparison evidence to the successful, unchanged native StepResult."""
    from ..notes import split_note
    from ..reader import SourceError, check_source_identity
    from ..speech import timeline
    from . import docling_comparison as common

    if native.outcome != "done" or native.note is None:
        return native
    digest_key, epoch = item["sha256"], item["epoch"]
    if (
        trial.mode != MODE
        or item["kind"] != "media"
        or native.route != "whisper"
        or not isinstance(unit, str)
        or not unit
        or not callable(confirm_attempt)
    ):
        raise Held("comparison_media_attempt_invalid")
    try:
        confirm_attempt()
        check_source_identity(item["source"], native.source_identity)
    except (RuntimeError, SourceError):
        trace(9, "DOCLING_COMPARISON_MEDIA_HELD", reason="comparison_media_attempt_changed")
        return native
    markdown = native.note["markdown"]
    note_hash = digest(markdown.encode())
    started = monotonic()
    until = min(
        started + WORKER_SECONDS, deadline - PUBLICATION_RESERVE if deadline is not None else float("inf")
    )
    proof = native.provenance or {}
    report = {
        "source_sha256": digest_key,
        "epoch": epoch,
        "unit": unit,
        "mode": MODE,
        "kind": "media",
        "note_sha256": note_hash,
        "status": "held",
        "reason": None,
        "items": [],
        "chunks": None,
        "versions": {},
        "metrics": {"worker_attempts": 0, "worker_completed": 0},
        "consumer": "not_run",
    }
    try:
        header, _, cues = timeline.read_base(markdown, expected_digest=digest_key)
        if (
            native.note["sha256"] != note_hash
            or native.note["header"] != header
            or native.source_identity[2] != header["size_bytes"]
            or proof.get("epoch") != epoch
            or proof.get("note_sha256") != note_hash
            or any(proof.get(k) != header[k] for k in ("transcript_sha256", "timeline_sha256"))
        ):
            raise Held("comparison_media_native_invalid")
        body = split_note(markdown)[1].encode()
        report.update(
            markdown_sha256=digest(body),
            transcript_sha256=header["transcript_sha256"],
            timeline_sha256=header["timeline_sha256"],
            stream=header["audio_stream"],
        )
        if b"mdfy-v3-0-" in body:
            raise Held("comparison_reserved_marker")
        wire = carrier(cues)
        if monotonic() >= until:
            raise Held("comparison_media_deadline")
        confirm_attempt()
        check_source_identity(item["source"], native.source_identity)
        trace(
            8,
            "DOCLING_COMPARISON_MEDIA_INPUT",
            cues=len(cues),
            bytes_count=len(wire),
            transport_sha256=digest(wire),
            stream=header["audio_stream"],
        )
        report["metrics"].update(worker_attempts=1, vtt_bytes=len(wire), transport_sha256=digest(wire))
        reply = common.read_worker(trial, "vtt", wire, deadline=until)
        report["metrics"]["worker_completed"] = 1
        proposals = checked_items(cues, wire, reply)
        items, protected = source_map(header, body, cues)
        chunks = project(len(body), protected)
        report.update(
            status="ready", items=items, chunks=chunks, versions=reply["versions"], protected=protected
        )
        report["metrics"].update(
            worker_egress=common.EGRESS,
            backend=reply["metrics"]["backend"],
            docling_proposals=proposals,
            coalesced_proposals=len(proposals) - 1,
            reduced_chunk_granularity=len(proposals) > 1,
        )
    except Held as error:
        report["reason"] = str(error)
    except common.ComparisonError as error:
        report["reason"] = (
            error.reason
            if re.fullmatch(r"(?:comparison|docling)_[a-z0-9_]{1,80}", error.reason)
            else "comparison_media_worker_failed"
        )
    except (RuntimeError, SourceError):
        trace(9, "DOCLING_COMPARISON_MEDIA_HELD", reason="comparison_media_attempt_changed")
        return native
    except (KeyError, TypeError, ValueError, IndexError, OverflowError):
        report["reason"] = "comparison_media_data_invalid"
    report["metrics"]["candidate_ms"] = int((monotonic() - started) * 1000)
    try:
        encoded = json.dumps(report, ensure_ascii=False, allow_nan=False).encode()
        if len(encoded) > REPLY_LIMIT:
            raise Held("comparison_media_receipt_limit")
        confirm_attempt()
        check_source_identity(item["source"], native.source_identity)
        common._write(trial.directory / receipt_name(digest_key, epoch, unit), encoded)
    except (RuntimeError, SourceError, OSError, ValueError):
        trace(9, "DOCLING_COMPARISON_MEDIA_HELD", reason="comparison_media_receipt_unpublished")
        return native
    trace(
        8 if report["status"] == "ready" else 9,
        "DOCLING_COMPARISON_HANDOFF",
        outcome=report["status"],
        reason=report["reason"] or "-",
        count=len(report["chunks"] or []),
        note_sha256=note_hash,
    )
    return replace(
        native,
        provenance={
            **proof,
            "comparison_media": {
                "epoch": epoch,
                "unit": unit,
                "mode": MODE,
                "status": report["status"],
                "reason": report["reason"],
                "receipt_sha256": digest(encoded),
            },
        },
    )


def read_receipt(directory, digest_key, epoch, unit, markdown, provenance):
    """Offline replay fences the attempt, source bytes, timing map and legal published chunks."""
    from ..notes import split_note
    from ..speech import timeline

    try:
        bound = provenance["comparison_media"]
        with (directory / receipt_name(digest_key, epoch, unit)).open("rb") as handle:
            encoded = handle.read(REPLY_LIMIT + 1)
        if len(encoded) > REPLY_LIMIT or digest(encoded) != bound["receipt_sha256"]:
            raise ValueError
        report = json.loads(encoded)
        note_hash = digest(markdown.encode())
        if (
            (bound["epoch"], bound["unit"], bound["mode"]) != (epoch, unit, MODE)
            or (report["epoch"], report["unit"], report["mode"], report["kind"])
            != (epoch, unit, MODE, "media")
            or report["source_sha256"] != digest_key
            or report["note_sha256"] != note_hash
            or provenance["epoch"] != epoch
            or provenance["note_sha256"] != note_hash
            or (bound["status"], bound["reason"]) != (report["status"], report["reason"])
        ):
            raise ValueError
        header, _, cues = timeline.read_base(markdown, expected_digest=digest_key)
        body = split_note(markdown)[1].encode()
        if report["markdown_sha256"] != digest(body) or any(
            provenance[k] != header[k] or report[k] != header[k]
            for k in ("transcript_sha256", "timeline_sha256")
        ):
            raise ValueError
        if report["status"] == "ready":
            items, protected = source_map(header, body, cues)
            metrics = report["metrics"]
            proposals = checked_proposals(
                metrics["docling_proposals"], [row["id"] for row in items if row["kind"] == "speech"]
            )
            if (
                report["items"] != items
                or report["protected"] != protected
                or report["chunks"] != project(len(body), protected)
                or metrics["transport_sha256"] != digest(carrier(cues))
                or metrics["backend"] != "WebVTTDocumentBackend"
                or metrics["coalesced_proposals"] != len(proposals) - 1
                or any(report["versions"].get(k) != v for k, v in PINS.items())
            ):
                raise ValueError
        elif report["status"] != "held" or report["chunks"] is not None or not report["reason"]:
            raise ValueError
        return report
    except (KeyError, TypeError, IndexError, UnicodeError, ValueError, OSError, RecursionError):
        raise Held("comparison_media_receipt_invalid") from None
