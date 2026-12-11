"""Check that Docling is the default route for the qualified formats on one live stand (SPEC-090).

The driver starts nothing and calls no model. A Verifier starts the stand as the scenario page says, places the
corpus with `place`, waits until every item is final, and then runs `check`. `check` reads, independently of each
other, the service's HTTP replies, `door.sqlite3` (opened read-only), the receipts in `docling/`, the host's relayed
log and the forwarding proxy's request log, and judges them against the manifest frozen before the run.

Run it with the module's own Python, from `apps/mdfy-pipeline` (the driver imports `memory_os`; with any other
Python it stops and says so):

    uv run --locked python -B scenarios/check_docling_default.py manifest > manifest.json
    uv run --locked python -B scenarios/check_docling_default.py place --manifest manifest.json --corpus CORPUS \
        --watched WATCHED
    uv run --locked python -B scenarios/check_docling_default.py check --manifest manifest.json --instance INSTANCE \
        --service http://127.0.0.1:PORT --evidence NEW_EVIDENCE_DIR --host-log HOST.log --proxy-log PROXY.jsonl \
        [--service-log PIPELINE.log] [--earlier-host-log BASELINE_HOST.log] [--ready-with S --ready-without S] \
        [--peak-rss-mib N] [--mcp-dir DIR_OF_SAVED_read_note_BYTES] [--second-epoch-log SECOND_HOST.log] \
        [--epoch first|again]
    uv run --locked python -B scenarios/check_docling_default.py routes --host-log HOST.log \
        --expect SHA=docling/qualified ...
    uv run --locked python -B scenarios/check_docling_default.py versions --instance INSTANCE --service URL \
        --host-log HOST.log --first SHA --second SHA --marker TEXT --replaced-file WATCHED_FILE

(`.venv/bin/python` of the module does the same as `uv run`.)

The host's relayed log is one JSON object per line (`block`, `function`, `importance` and the line's keys); the
service's own stderr log (`--service-log`) is the `[IMP:n][function][BLOCK]` text form. AC-9's picture-read time comes from the
service's log, because the host drops some of those lines.

`check` takes one time cut before it reads anything, then reads every log at once, and compares only the lines up to
the cut: the driver's own HTTP requests (which the service logs at once and the host relays a moment later) never
enter the AC-4 comparison. `--epoch first` (the default) judges the first conversions of every file (item epoch 0);
`--epoch again` judges the conversions that `again` started later. Reads, bytes and times of the other epoch are
not mixed in, and a note that a later epoch replaced is not compared with MCP bytes saved before it.

The service's token is read from `MEMORY_OS_DOOR_TOKEN` in the driver's environment. The only network address the
driver opens is that loopback URL. Every input is invented. The result is `report.json` in the evidence directory and
a non-zero exit status when any check failed.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import statistics
import sys
import time
import urllib.request
import wave
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

try:
    from memory_os import harness_note_reader
    from memory_os.notes import split_note
except ModuleNotFoundError as error:   # the system Python has no `memory_os`
    if (error.name or "").split(".")[0] != "memory_os":
        raise
    raise SystemExit("this driver imports memory_os: run it with the module's own Python from apps/mdfy-pipeline, "
                     "for example `uv run --locked python -B scenarios/check_docling_default.py ...` or "
                     ".venv/bin/python") from None

CONVERTER = "docling-comparison"
MODEL = "deepseek/deepseek-v4.1-flash"
PROVIDERS = {"wafer", "deepinfra"}
SPEND_CAP_USD = 1.00
WORKER_MEDIAN_LIMIT_S = 25.0
READY_DIFFERENCE_LIMIT_S = 2.0
PEAK_RSS_LIMIT_MIB = 3 * 1024
SYNC_FILES = 300
FORBIDDEN = re.compile(r"comparison_(?:csv|web|office|image)_policy_invalid|comparison_image_recipient_invalid|"
                       r"comparison_office_visual_relay_required")
LINE = re.compile(r"(?:(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+) )?\[IMP:(\d+)\]\[(\w+)\]\[([A-Z][A-Z_0-9]+)\] ?(.*)")
PAIR = re.compile(r"([a-z_0-9]+)=(\S*)")
NEW_BLOCKS = ("DOCLING_RUNTIME_CHECKED", "DOCLING_SETTING_RETIRED", "DOCLING_SETTING_INVALID",
              "CONVERT_ROUTE_SELECTED", "DOCLING_FALLBACK", "CONVERT_ROUTE_FINISHED")

# The frozen manifest (SPEC-090, acceptance criteria). A `prefix` is the start of the digest the spec names; a file the
# driver generates has none until `place` freezes its digest. `expect` is `docling`, `earlier` or `skipped`.
CORPUS = [
    {"name": "scan-control.pdf", "prefix": "ba9d4b56", "kind": "pdf", "expect": "docling", "quote": None},
    {"name": "survey-control.pdf", "prefix": "ebae3e2f", "kind": "pdf", "expect": "docling", "judged": False},
    {"name": "winter-survey.pdf", "prefix": "dfc4c288", "kind": "pdf", "expect": "docling"},
    {"name": "html-resources.html", "prefix": "80ed6753", "kind": "html", "expect": "docling"},
    {"name": "maple.html", "prefix": "91661d53", "kind": "html", "expect": "docling", "quote": None},
    {"name": "aria-hidden.html", "prefix": None, "kind": "html", "expect": "earlier", "reason": "qualified",
     "fallback": "held", "docling_reason": "comparison_web_aria_hidden_prose", "generated": True,
     "contains": "Hidden paragraph that a reader may not skip."},
    {"name": "dune2.docx", "prefix": "9bbf9dd9", "kind": "docx", "expect": "docling", "quote": None},
    {"name": "dune.docx", "prefix": "7cd08284", "kind": "docx", "expect": "earlier", "reason": "qualified",
     "fallback": "held", "docling_reason": "comparison_office_word_table_ownership"},
    {"name": "ember.pptx", "prefix": "ef4ea008", "kind": "pptx", "expect": "docling", "quote": None},
    {"name": "flint.xlsx", "prefix": "49edbcb4", "kind": "xlsx", "expect": "docling", "quote": None},
    {"name": "within.csv", "prefix": None, "kind": "csv", "expect": "docling", "generated": True},
    {"name": "within.tsv", "prefix": None, "kind": "csv", "expect": "docling", "generated": True},
    {"name": "held.csv", "prefix": None, "kind": "csv", "expect": "earlier", "reason": "qualified",
     "fallback": "held", "supplied": True},
    {"name": "chapter-picture.epub", "prefix": None, "kind": "epub", "expect": "docling", "supplied": True,
     "quote": None},
    {"name": "gale.png", "prefix": "47b10f72", "kind": "image", "expect": "docling", "quote": None,
     "receipt_may_fail_with": "comparison_chunks_missing"},
    {"name": "short.wav", "prefix": None, "kind": "media", "expect": "earlier", "reason": "kind_not_switched",
     "generated": True},
    {"name": "heldout__n-invitation-en.md", "prefix": None, "kind": "text", "expect": "earlier",
     "reason": "kind_not_switched", "supplied": True},
    {"name": "plain.txt", "prefix": None, "kind": "text", "expect": "earlier", "reason": "kind_not_switched",
     "generated": True},
    {"name": "unregistered.zzz", "prefix": None, "kind": "unknown", "expect": "skipped", "generated": True},
]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def generated(name):
    """The invented bytes of a file that the driver makes itself."""
    if name == "aria-hidden.html":
        return (b"<html><head><title>Notes</title></head><body><h1>Harbor notes</h1>"
                b"<p>The visible paragraph names the pier.</p>"
                b"<p aria-hidden=\"true\">Hidden paragraph that a reader may not skip.</p></body></html>")
    if name == "within.csv":
        return b"item,count,place\nlantern,4,pier\nrope,9,shed\ncrate,12,yard\n"
    if name == "within.tsv":
        return b"item\tcount\tplace\nlantern\t4\tpier\nrope\t9\tshed\ncrate\t12\tyard\n"
    if name == "plain.txt":
        return "The harbor office opens at six.\nThe crate count is recorded twice a day.\n".encode()
    if name == "unregistered.zzz":
        return b"An invented file of a suffix that nothing reads.\n"
    if name == "short.wav":
        import io

        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(16000)
            sound.writeframes(b"\x00\x00" * 16000)
        return buffer.getvalue()
    raise KeyError(name)


def parse_log(lines):
    """`[(importance, function, block, facts)]` from the service's own stderr log (the `[IMP:n]` text form).

    A line's timestamp, when it has one, is kept in the fact `_at` as seconds."""
    found = []
    for line in lines:
        match = LINE.search(line)
        if match:
            facts = dict(PAIR.findall(match[5]))
            if match[1]:
                facts["_at"] = datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S,%f").timestamp()
            found.append((int(match[2]), match[3], match[4], facts))
    return found


def parse_host_log(lines):
    """The same tuples from the host's relayed log: one JSON object per line, values read as text."""
    found = []
    for line in lines:
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or not isinstance(record.get("block"), str):
            continue
        facts = {key: value if isinstance(value, str) else json.dumps(value) for key, value in record.items()
                 if key not in {"block", "function", "importance"}}
        found.append((int(record.get("importance") or 0), str(record.get("function") or ""), record["block"], facts))
    return found


def route_of(events, digest):
    """What the log alone says of one file: its route, why, the fallback, Docling's own reason and the outcome."""
    mine = [(block, facts) for _, _, block, facts in events if facts.get("sha256") == digest]
    selected = [facts for block, facts in mine if block == "CONVERT_ROUTE_SELECTED"]
    finished = [facts for block, facts in mine if block == "CONVERT_ROUTE_FINISHED"]
    fallback = [facts for block, facts in mine if block == "DOCLING_FALLBACK"]
    skipped = any(block == "CONVERSION_SKIPPED" for block, _ in mine)
    last_epoch = max((int(f["epoch"]) for f in selected if f.get("epoch", "").isdigit()), default=None)

    def latest(rows):
        rows = [f for f in rows if last_epoch is None or f.get("epoch") == str(last_epoch)]
        return rows[-1] if rows else None
    return {"selected": latest(selected), "finished": latest(finished), "fallback": latest(fallback),
            "skipped": skipped, "epoch": last_epoch}


class Stand:
    """The independent reads of one stand."""

    def __init__(self, instance, service, token):
        self.instance = Path(instance)
        host = urlsplit(service).hostname
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise SystemExit("the service address must be on loopback")
        self.service, self.token = service.rstrip("/"), token
        self.db = sqlite3.connect(f"file:{self.instance / 'door.sqlite3'}?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row

    def get(self, path):
        request = urllib.request.Request(self.service + path, headers={"Authorization": "Bearer " + self.token})
        with urllib.request.urlopen(request, timeout=30) as reply:  # noqa: S310 - loopback only, checked above
            return json.loads(reply.read())

    def note(self, digest):
        return self.get(f"/v1/notes/{digest}")

    def step_finished(self, digest):
        rows = self.db.execute(
            "SELECT e.fields FROM events e JOIN items i ON i.item_id = e.item_id "
            "WHERE i.sha256 = ? AND e.change = 'step_finished' ORDER BY e.seq", (digest,)).fetchall()
        return [json.loads(row["fields"]) for row in rows]

    def receipt(self, digest, epoch):
        path = self.instance / "docling" / f"{digest}.{epoch}.json"
        return json.loads(path.read_bytes()) if path.is_file() else None

    def receipts_of(self, digest):
        return sorted(p.name for p in (self.instance / "docling").glob(f"{digest}.*"))


def conversion_base(markdown):
    """The bytes the Docling route produced, which the receipt's `markdown_sha256` covers.

    For a note the Harness did not describe that is the note body. For one it described, it is the `source`
    that `memory_os.harness_note_reader.read_note` returns on the note's bytes (SPEC-090, Amendment 1)."""
    raw = markdown.encode()
    if harness_note_reader.has_version(raw):
        try:
            return harness_note_reader.read_note(raw)["source"]
        except harness_note_reader.ReaderError:
            return None
    return split_note(markdown)[1].encode()


def check_file(entry, stand, events, mcp_dir, problems, epoch="first", mcp_skipped=None):
    digest, name, expect = entry["sha256"], entry["name"], entry["expect"]

    def bad(message):
        problems.append(f"{name}: {message}")

    reply = stand.note(digest)
    steps = [s for s in stand.step_finished(digest) if s.get("step") == "convert"]
    story = route_of(events, digest)
    if not reply.get("final"):
        bad("the item is not final")
    markdown = (reply.get("note") or {}).get("markdown", "")
    header = (reply.get("note") or {}).get("header", {})
    if mcp_dir is not None:
        saved = Path(mcp_dir) / f"{digest}.md"
        replaced = epoch == "first" and (story["epoch"] or 0) != 0
        if replaced and saved.is_file():
            if mcp_skipped is not None:   # a later epoch replaced the note the saved MCP bytes came from
                mcp_skipped.append(name)
        elif saved.is_file() and saved.read_bytes() != markdown.encode():
            bad("the MCP note bytes differ from the HTTP note bytes")
    if "quote" in entry and not entry["quote"]:
        bad("a picture file needs a quote in the manifest: the text its picture shows, known from the fixture "
            "and not read from the note (set `quote` in manifest.json before `place`)")
    if expect == "skipped":
        if reply["stages"]["convert"].get("reason") != "unsupported_source" or not story["skipped"]:
            bad("an unknown file must end skipped / unsupported_source with CONVERSION_SKIPPED")
        if story["selected"]:
            bad("an unknown file must log no CONVERT_ROUTE_SELECTED")
        return
    selected, finished = story["selected"], story["finished"]
    if not selected or not finished:
        bad("no CONVERT_ROUTE_SELECTED / CONVERT_ROUTE_FINISHED pair in the log")
        return
    epoch = story["epoch"]
    last_route = steps[-1].get("route") if steps else None
    if expect == "docling":
        if header.get("converter") != CONVERTER or last_route != CONVERTER:
            bad(f"converter {header.get('converter')!r} / route {last_route!r}, expected {CONVERTER}")
        if (selected.get("route"), selected.get("reason")) != ("docling", "qualified"):
            bad(f"log selected {selected.get('route')}/{selected.get('reason')}, expected docling/qualified")
        if finished.get("fallback") != "none":
            bad(f"log finished with fallback={finished.get('fallback')}")
        receipt = stand.receipt(digest, epoch)
        if receipt is None:
            bad("no receipt in docling/")
        else:
            allowed = entry.get("receipt_may_fail_with")
            if receipt.get("status") != "ready" and not (receipt.get("status") == "failed"
                                                         and receipt.get("reason") == allowed):
                bad(f"receipt status {receipt.get('status')} / {receipt.get('reason')}")
            base = conversion_base(markdown)
            if base is None:
                bad("a Harness-described note could not be read back to its conversion base")
            elif receipt.get("markdown_sha256") != sha(base):
                bad("the receipt's markdown_sha256 is not the digest of the conversion base")
    else:
        if header.get("converter") == CONVERTER:
            bad("an earlier reader's note was expected")
        want = entry.get("reason")
        if selected.get("reason") != want:
            bad(f"log selected reason {selected.get('reason')!r}, expected {want!r}")
        if entry.get("fallback"):
            record = story["fallback"]
            if not record or finished.get("fallback") != entry["fallback"]:
                bad(f"expected fallback={entry['fallback']}, the log says {finished.get('fallback')}")
            elif entry.get("docling_reason") and record.get("docling_reason") != entry["docling_reason"]:
                bad(f"docling_reason {record.get('docling_reason')!r}, expected {entry['docling_reason']!r}")
            if finished.get("route") != "earlier":
                bad("a fallback must finish on route=earlier")
            if stand.receipt(digest, epoch) is not None:
                bad("a fallback left its attempt's receipt")
    if entry.get("contains") and entry["contains"] not in markdown:
        bad("the expected text is not in the note")
    if entry.get("quote") and entry["quote"] not in markdown:
        bad("the manifest's quote is not in the note")
    outcome = reply["stages"]["convert"].get("state")
    if finished.get("outcome") != outcome:
        bad(f"the log's outcome {finished.get('outcome')} differs from SQLite/HTTP {outcome}")


def picture_read_seconds(service_events):
    """Seconds of picture reading per `(sha256, unit)`: the `PAGE_MODEL_STARTED` to `PAGE_MODEL_ACCEPTED` intervals
    of the convert stage, from the service's own log (the host drops some of these lines)."""
    started, total = {}, {}
    for _, function, block, facts in service_events:
        if function != "convert" or "_at" not in facts:
            continue
        key = facts.get("sha256"), facts.get("unit"), facts.get("picture"), facts.get("mode")
        if block == "PAGE_MODEL_STARTED":
            started[key] = facts["_at"]
        elif block == "PAGE_MODEL_ACCEPTED" and key in started:
            unit = key[:2]
            total[unit] = total.get(unit, 0.0) + max(0.0, facts["_at"] - started.pop(key))
    return total


def conversions(events, service_events=()):
    """One record per Docling conversion in the host's log: worker, end-to-end and picture-read seconds."""
    reads = picture_read_seconds(service_events)
    workers = {(f.get("sha256"), f.get("unit")): int(f["duration_ms"]) / 1000 for _, _, block, f in events
               if block == "DOCLING_COMPARISON_EXTRACTED" and str(f.get("duration_ms", "")).isdigit()}
    found = []
    for _, _, block, facts in events:
        if block != "CONVERT_ROUTE_FINISHED" or facts.get("route") != "docling":
            continue
        key = facts.get("sha256"), facts.get("unit")
        found.append({"sha256": key[0], "unit": key[1], "epoch": int(facts.get("epoch") or 0),
                      "end_to_end_s": int(facts["duration_ms"]) / 1000, "worker_s": workers.get(key),
                      "picture_read_s": reads.get(key) if service_events else None})
    return found


def median_of(values):
    values = [value for value in values if value is not None]
    return round(statistics.median(values), 2) if values else None


def in_epoch(epoch, which):
    """Is an item epoch in the judged scope: `first` is the first conversion (epoch 0), `again` any later one."""
    return (epoch == 0) == (which == "first")


def timing_report(manifest, events, service_events, earlier_events, args, problems):
    """AC-9 (SPEC-090, Amendment 1): judge the worker time, report the rest, for the epoch `args.epoch` only."""
    which = getattr(args, "epoch", "first")
    kinds = {entry["sha256"]: entry["kind"] for entry in manifest}
    judged = {entry["sha256"] for entry in manifest if entry["expect"] == "docling" and entry.get("judged", True)}
    found = [row for row in conversions(events, service_events)
             if row["sha256"] in judged and in_epoch(row["epoch"], which)]
    first = found
    for row in first:
        if row["worker_s"] is None:
            problems.append(f"AC-9: {kinds[row['sha256']]} conversion {row['sha256'][:8]} logs no "
                            "DOCLING_COMPARISON_EXTRACTED duration_ms")
    worker_median = median_of(row["worker_s"] for row in first)
    if worker_median is not None and worker_median > WORKER_MEDIAN_LIMIT_S:
        problems.append(f"AC-9: the {which} epoch's median worker time {worker_median} s is over "
                        f"{WORKER_MEDIAN_LIMIT_S:.0f} s")
    for _, _, block, facts in events:
        if block == "DOCLING_FALLBACK" and "timeout" in (facts.get("reason", "") + facts.get("docling_reason", "")) \
                and in_epoch(int(facts.get("epoch") or 0), which):
            problems.append(f"AC-9: a conversion ended with fallback timeout ({facts.get('sha256', '')[:8]})")
    if args.ready_with is not None and args.ready_without is not None:
        if abs(args.ready_with - args.ready_without) >= READY_DIFFERENCE_LIMIT_S:
            problems.append(f"AC-9: start-to-ready differs by {abs(args.ready_with - args.ready_without):.2f} s")
    if args.peak_rss_mib is not None and args.peak_rss_mib > PEAK_RSS_LIMIT_MIB:
        problems.append(f"AC-9: peak RSS {args.peak_rss_mib:.0f} MiB is over {PEAK_RSS_LIMIT_MIB} MiB")
    per_kind = {}
    for row in found:
        per_kind.setdefault(kinds[row["sha256"]], []).append(row)
    earlier = {}
    for _, _, block, facts in earlier_events:
        if block == "CONVERT_ROUTE_FINISHED" and str(facts.get("duration_ms", "")).isdigit():
            earlier.setdefault(facts.get("sha256"), []).append(int(facts["duration_ms"]) / 1000)
    earlier_by_kind = {}
    for entry in manifest:
        earlier_by_kind.setdefault(entry["kind"], []).extend(earlier.get(entry["sha256"], []))
    report = {"epoch": which, "first_epoch_worker_median_s": worker_median,
              "per_kind": {kind: {"worker_median_s": median_of(r["worker_s"] for r in rows),
                                  "end_to_end_median_s": median_of(r["end_to_end_s"] for r in rows),
                                  "picture_read_median_s": median_of(r["picture_read_s"] for r in rows),
                                  "earlier_reader_median_s": median_of(earlier_by_kind.get(kind, []))}
                           for kind, rows in sorted(per_kind.items())},
              "files": [{"sha256": row["sha256"][:8], "kind": kinds[row["sha256"]], "epoch": row["epoch"],
                         "worker_s": row["worker_s"], "end_to_end_s": row["end_to_end_s"],
                         "picture_read_s": None if row["picture_read_s"] is None else round(row["picture_read_s"], 2)}
                        for row in found]}
    if worker_median is not None:
        report[f"first_sync_estimate_{SYNC_FILES}_files_minutes"] = round(SYNC_FILES * worker_median / 60, 1)
    return report


def place_lines(events):
    """Give each line its unit: the line's own `unit`; else the unit whose `CONVERT_ROUTE_SELECTED` to
    `CONVERT_ROUTE_FINISHED` window holds it; else the unit of another line that shares its `operation_id`.
    Returns `(per_unit, outside)`: block counts per unit, and block counts of the lines that fall in no window."""
    placed, current, by_operation = [], None, {}
    for _, _, block, facts in events:
        unit = facts.get("unit")
        operation = facts.get("operation_id") or facts.get("operation")
        if block == "CONVERT_ROUTE_SELECTED":
            current = unit
        if unit is None and current is not None:
            unit = current
        if unit is not None and operation:
            by_operation.setdefault(operation, unit)
        placed.append((block, unit, operation))
        if block == "CONVERT_ROUTE_FINISHED":
            current = None
    per_unit, outside = {}, {}
    for block, unit, operation in placed:
        unit = unit or by_operation.get(operation)
        if unit is None:
            outside[block] = outside.get(block, 0) + 1
        else:
            per_unit.setdefault(unit, {})
            per_unit[unit][block] = per_unit[unit].get(block, 0) + 1
    return per_unit, outside


def event_time(facts):
    """Seconds of a line: its own `_at` (service log) or its ISO `timestamp` (host log); None when it has none."""
    if "_at" in facts:
        return facts["_at"]
    if "timestamp" in facts:
        try:
            return timestamp_of(facts["timestamp"])
        except ValueError:
            return None
    return None


def up_to(events, cut):
    """The events logged at or before `cut` (seconds); a line with no time is kept."""
    if cut is None:
        return list(events)
    return [event for event in events if (event_time(event[3]) is None or event_time(event[3]) <= cut)]


def compare_logs(host_events, service_events, problems, cut=None):
    """AC-4: for every unit the service log selected a route for, each block appears as often in the host's log as
    in the service's own. A line without a `unit` is placed by its convert window and its `operation_id`; the lines
    outside every window are compared as a per-block total. A line the host dropped shows as a difference.
    `cut` is the time taken before the logs were read: later lines (the driver's own requests) are left out of
    both logs, so the comparison stays per unit and per block."""
    host_events, service_events = up_to(host_events, cut), up_to(service_events, cut)
    service_units, service_outside = place_lines(service_events)
    host_units, host_outside = place_lines(host_events)
    selected = {facts.get("unit") for _, _, block, facts in service_events if block == "CONVERT_ROUTE_SELECTED"}
    differences = 0
    for unit in sorted(u for u in selected if u):
        for block, number in service_units.get(unit, {}).items():
            relayed = host_units.get(unit, {}).get(block, 0)
            if relayed != number:
                differences += 1
                problems.append(f"AC-4: unit {unit[:8]} {block}: service log {number} lines, host log {relayed}")
    for block, number in service_outside.items():
        if host_outside.get(block, 0) < number:
            differences += 1
            problems.append(f"AC-4: outside every convert window {block}: service log {number}, "
                            f"host log {host_outside.get(block, 0)}")
    return {"units": len(selected), "differences": differences}


def timestamp_of(value):
    """Seconds from an ISO UTC time such as `2026-12-07T22:15:51.321Z`."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def epoch_window(service_events, which):
    """`(low, high)` seconds of the judged epoch in the service log, or `(None, None)` for all of it.

    Item epochs are not consecutive (`again` gives an item the epoch of its new revision), so the first epoch is the
    time before the first `CONVERT_ROUTE_SELECTED` of an epoch other than 0, and `again` is the time from it."""
    later = [facts["_at"] for _, _, block, facts in service_events
             if block == "CONVERT_ROUTE_SELECTED" and "_at" in facts and facts.get("epoch") not in (None, "0")]
    if which == "all" or (not later and which == "first"):
        return None, None
    if not later:
        return float("inf"), None   # no later epoch ran: nothing to judge
    return (None, min(later)) if which == "first" else (min(later), None)


def in_window(facts, window):
    low, high = window
    at = facts.get("_at")
    return at is None or ((low is None or at >= low) and (high is None or at < high))


def picture_requests(proxy_path, service_events, window=(None, None)):
    """Per `(sha256, unit)`: the reads (the unit's `PAGE_MODEL_STARTED` lines), the reads that failed before a request
    left, and, from the proxy's requests inside the unit's reading window, the distinct `payload_sha256` values
    with the total of their `payload_bytes`, each payload once (a retry repeats a payload and is not a read).

    Whatever function logs a `PAGE_MODEL_*` line counts: the Docling route logs it under `convert` with a `unit`, the
    earlier readers under `read_picture` (office, web, images) or `extract_text` (PDF) with no unit. `window`
    keeps one epoch's lines only."""
    rows = [json.loads(line) for line in Path(proxy_path).read_text().splitlines() if line.strip()]
    windows, started, unsent = {}, {}, {}
    for _, function, block, facts in service_events:
        if "_at" not in facts or not block.startswith("PAGE_MODEL_") or not in_window(facts, window):
            continue
        key = facts.get("sha256"), facts.get("unit")
        low, high = windows.get(key, (facts["_at"], facts["_at"]))
        windows[key] = min(low, facts["_at"]), max(high, facts["_at"])
        if block == "PAGE_MODEL_STARTED":
            started[key] = started.get(key, 0) + 1
        elif block == "PAGE_MODEL_REFUSED" and (facts.get("transport_error") or facts.get("child_end")):
            unsent[key] = unsent.get(key, 0) + 1
    found = {}
    for key, (low, high) in windows.items():
        payloads = {}
        for row in rows:
            if low - 0.1 <= float(row.get("at", 0)) <= high + 0.1:
                payloads.setdefault(row.get("payload_sha256"), int(row.get("payload_bytes") or 0))
        found[key] = {"reads": started.get(key, 0), "unsent": unsent.get(key, 0), "payloads": len(payloads),
                      "bytes": sum(payloads.values())}
    return found


PER_FILE_KINDS = {"docx", "pptx", "xlsx", "html", "epub"}
PER_KIND_TOTALS = {"pdf", "image"}
SIZE_MARGIN = 1.10


def read_totals(manifest, figures):
    """`{sha256: {reads, bytes, payloads, unsent}}` summed over a build's units of each file."""
    found = {}
    for (digest, _unit), row in figures.items():
        total = found.setdefault(digest, {"reads": 0, "bytes": 0, "payloads": 0, "unsent": 0})
        for key in total:
            total[key] += row[key]
    return found


def request_report(manifest, service_events, proxy_path, earlier_service_events, earlier_proxy_path, problems,
                   explained=(), epoch="first"):
    """AC-1 (trace) and AC-9 (the picture-read rule of SPEC-090, Amendment 1), for the epoch `epoch` of this build.

    Per file: the reads against the proxy's distinct payloads. Then the Docling route against the earlier reader:
    DOCX, PPTX, XLSX, HTML and EPUB per file (no more reads, at most 110 % of the bytes); PDF and images as a total
    per kind, where extra reads must be explained one by one (`explained` lists `{"name", "bytes"}`). A Docling
    file with no line at all in the earlier build's log cannot be compared and is a problem; a kind with no rule
    is listed under `no_picture_rule`, and is a problem when it logged reads. The earlier reader's reads are read from its `read_picture` lines too."""
    names = {entry["sha256"]: entry["name"] for entry in manifest}
    kinds = {entry["sha256"]: entry["kind"] for entry in manifest}
    docling = {entry["sha256"] for entry in manifest if entry["expect"] == "docling"}
    window = epoch_window(service_events, epoch)
    now = read_totals(manifest, picture_requests(proxy_path, service_events, window))
    report = {}
    for digest, figures in sorted(now.items(), key=lambda item: names.get(item[0], "")):
        name = names.get(digest, digest[:8])
        if figures["payloads"] != figures["reads"] - figures["unsent"]:
            problems.append(f"{name}: {figures['reads']} PAGE_MODEL_STARTED reads ({figures['unsent']} sent no "
                            f"request) but {figures['payloads']} distinct payloads at the proxy")
        report[name] = {"reads": figures["reads"], "bytes": figures["bytes"]}
    if not (earlier_service_events and earlier_proxy_path):
        return report
    before = read_totals(manifest, picture_requests(earlier_proxy_path, earlier_service_events))
    seen = {facts.get("sha256") for _, _, _, facts in earlier_service_events}
    nothing = {"reads": 0, "bytes": 0, "payloads": 0, "unsent": 0}
    totals, uncompared = {}, []
    for digest in sorted(docling, key=lambda d: names[d]):
        name, kind = names[digest], kinds[digest]
        mine = report.setdefault(name, {"reads": 0, "bytes": 0})
        if kind not in PER_FILE_KINDS | PER_KIND_TOTALS:
            uncompared.append(name)   # reported, never silent; a problem when the file did read pictures
            if mine["reads"]:
                problems.append(f"AC-9: {name}: the kind {kind} has no picture-read rule but {mine['reads']} "
                                "reads were logged; they cannot be compared")
            continue
        if digest not in seen:
            problems.append(f"AC-9: {name}: the earlier build's log has no line of this file, so its picture "
                            "reads cannot be compared")
            continue
        theirs = before.get(digest, nothing)
        report[name].update(earlier_reads=theirs["reads"], earlier_bytes=theirs["bytes"],
                            extra_reads=max(0, mine["reads"] - theirs["reads"]))
        if kind in PER_FILE_KINDS:
            if mine["reads"] > theirs["reads"] or mine["bytes"] > theirs["bytes"] * SIZE_MARGIN:
                problems.append(f"AC-9: {name}: Docling {mine['reads']} reads and {mine['bytes']} bytes, the "
                                f"earlier reader {theirs['reads']} and {theirs['bytes']} (margin 10 %)")
        else:
            total = totals.setdefault(kind, {"reads": 0, "bytes": 0, "earlier_reads": 0, "earlier_bytes": 0})
            total["reads"] += mine["reads"]
            total["bytes"] += mine["bytes"]
            total["earlier_reads"] += theirs["reads"]
            total["earlier_bytes"] += theirs["bytes"]
    if uncompared:
        report["no_picture_rule"] = uncompared
    listed = {}
    for entry in explained:
        listed.setdefault(entry.get("kind"), []).append(entry)
    for kind, total in sorted(totals.items()):
        allowed = listed.get(kind, [])
        extra = total["reads"] - total["earlier_reads"]
        allowed_bytes = sum(int(entry.get("bytes") or 0) for entry in allowed)
        total["explained_reads"] = len(allowed)
        if extra > len(allowed):
            problems.append(f"AC-9: {kind}: {extra} Docling reads over the earlier reader, {len(allowed)} explained")
        if total["bytes"] > total["earlier_bytes"] * SIZE_MARGIN + allowed_bytes:
            problems.append(f"AC-9: {kind}: {total['bytes']} bytes against {total['earlier_bytes']} (margin 10 %) "
                            f"plus {allowed_bytes} bytes of explained reads")
        report[f"total:{kind}"] = total
    return report


def check_proxy(path, problems):
    spend, count = 0.0, 0
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        count += 1
        if record.get("model") != MODEL:
            problems.append(f"proxy request to model {record.get('model')!r}")
        if record.get("provider") not in PROVIDERS:
            problems.append(f"proxy request to provider {record.get('provider')!r}")
        spend += float(record.get("cost") or 0)
    if spend > SPEND_CAP_USD:
        problems.append(f"spend {spend:.4f} USD is over the {SPEND_CAP_USD:.2f} USD cap")
    return count, spend


def check_log(events, lines, problems):
    if not any(block == "DOCLING_RUNTIME_CHECKED" and facts.get("outcome") == "available"
               for _, _, block, facts in events):
        problems.append("no DOCLING_RUNTIME_CHECKED outcome=available at start")
    if any(FORBIDDEN.search(line) for line in lines):
        problems.append("a trial-only refusal appears in the log")
    dropped = [line for line in lines if "RELAY_DROPPED" in line and any(b in line for b in NEW_BLOCKS)]
    if dropped:
        problems.append(f"the host dropped {len(dropped)} lines of the new blocks")
    for _, _, block, facts in events:
        if block == "CONVERT_ROUTE_SELECTED" and facts.get("route") not in {"docling", "earlier"}:
            problems.append("CONVERT_ROUTE_SELECTED with an unknown route")
    for line in lines:
        if re.search(r"(?:/[U]sers/|/h[o]me/|sk-[A-Za-z0-9]{8})", line) and any(b in line for b in NEW_BLOCKS):
            problems.append("a new block carries a path or a key")


def frozen(manifest):
    names = [entry["name"] for entry in manifest]
    if len(names) != len(set(names)):
        raise SystemExit("the manifest names a file twice")
    return manifest


def command_manifest(_args):
    json.dump(CORPUS, sys.stdout, indent=2)
    sys.stdout.write("\n")


def command_place(args):
    manifest = frozen(json.loads(Path(args.manifest).read_text()))
    corpus, watched = Path(args.corpus), Path(args.watched)
    missing = []
    for entry in manifest:
        source = corpus / entry["name"]
        if not source.is_file() and entry.get("generated"):
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(generated(entry["name"]))
        if not source.is_file():
            missing.append(entry["name"])
            continue
        digest = sha(source.read_bytes())
        if entry.get("prefix") and not digest.startswith(entry["prefix"]):
            raise SystemExit(f"{entry['name']}: digest {digest[:8]} is not the frozen {entry['prefix']}")
        entry["sha256"] = digest
    if missing:
        raise SystemExit("supply these invented files in the corpus directory: " + ", ".join(missing))
    Path(args.manifest).write_text(json.dumps(manifest, indent=2) + "\n")   # the digests are frozen before any run
    for entry in manifest:
        (watched / entry["name"]).write_bytes((corpus / entry["name"]).read_bytes())
    print(f"placed {len(manifest)} files; digests frozen in {args.manifest}")


def command_check(args):
    manifest = frozen(json.loads(Path(args.manifest).read_text()))
    if any("sha256" not in entry for entry in manifest):
        raise SystemExit("the manifest has no frozen digests: run `place` first")
    token = os.environ.get("MEMORY_OS_DOOR_TOKEN", "")
    if not token:
        raise SystemExit("set MEMORY_OS_DOOR_TOKEN in the driver's environment")
    stand = Stand(args.instance, args.service, token)
    cut = time.time()   # before any read: the driver's own requests below are logged after it and never compared
    lines = Path(args.host_log).read_text(errors="replace").splitlines()
    service_events = parse_log(Path(args.service_log).read_text(errors="replace").splitlines()) \
        if args.service_log else []
    earlier_events = parse_host_log(Path(args.earlier_host_log).read_text(errors="replace").splitlines()) \
        if args.earlier_host_log else []
    events = parse_host_log(lines)
    if not events:
        raise SystemExit("the host log holds no JSON line: it is the host's relayed log, one object per line")
    problems, mcp_skipped = [], []
    for entry in manifest:
        try:
            check_file(entry, stand, events, args.mcp_dir, problems, args.epoch, mcp_skipped)
        except (OSError, KeyError, ValueError) as error:
            problems.append(f"{entry['name']}: could not be read ({type(error).__name__})")
    check_log(events, lines, problems)
    requests, spend = (check_proxy(args.proxy_log, problems) if args.proxy_log else (None, None))
    if args.second_epoch_log:
        later = parse_host_log(Path(args.second_epoch_log).read_text(errors="replace").splitlines())
        again = {entry["name"] for entry in manifest if entry["name"] in {"ember.pptx", "scan-control.pdf",
                                                                         "html-resources.html", "within.csv"}}
        for entry in manifest:
            if entry["name"] in again and route_of(later, entry["sha256"])["selected"] is None:
                problems.append(f"{entry['name']}: no second-epoch route line")
        leftovers = {entry["name"]: stand.receipts_of(entry["sha256"]) for entry in manifest
                     if entry["name"] in again}
        report_extra = {"receipts_after_second_epoch": leftovers}
    else:
        report_extra = {}
    if mcp_skipped:
        report_extra["mcp_not_compared_replaced_by_a_later_epoch"] = mcp_skipped
    timing = timing_report(manifest, events, service_events, earlier_events, args, problems)
    if service_events:
        timing["log_comparison"] = compare_logs(events, service_events, problems, cut)
        if args.proxy_log:
            earlier_service = parse_log(Path(args.earlier_service_log).read_text(errors="replace").splitlines()) \
                if args.earlier_service_log else []
            explained = json.loads(Path(args.explained_reads).read_text()) if args.explained_reads else []
            timing["picture_reads"] = request_report(manifest, service_events, args.proxy_log, earlier_service,
                                                     args.earlier_proxy_log, problems, explained, args.epoch)
    evidence = Path(args.evidence)
    evidence.mkdir(parents=True, exist_ok=False)
    report = {"files": len(manifest), "problems": problems, "proxy_requests": requests, "spend_usd": spend,
              "timing": timing, **report_extra}
    (evidence / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 1 if problems else 0


def command_routes(args):
    """AC-3: the route each named digest took, per source (a models-file rule lists the sources it restricts)."""
    events = parse_host_log(Path(args.host_log).read_text(errors="replace").splitlines())
    problems = []
    for expected in args.expect:
        digest, _, want = expected.partition("=")
        route, _, reason = want.partition("/")
        selected = route_of(events, digest)["selected"]
        if not selected:
            problems.append(f"{digest[:8]}: no CONVERT_ROUTE_SELECTED line")
        elif (selected.get("route"), selected.get("reason")) != (route, reason):
            problems.append(f"{digest[:8]}: selected {selected.get('route')}/{selected.get('reason')}, "
                            f"expected {route}/{reason}")
        elif route == "docling" and route_of(events, digest)["finished"].get("fallback") != "none":
            problems.append(f"{digest[:8]}: a Docling file finished with a fallback")
    print(json.dumps({"problems": problems}, indent=2))
    return 1 if problems else 0


def replacement_window(events, digest, story):
    """`(start, end)` seconds of the old unit's worker: its `DOCLING_OFFICE_WORKER_START` to its
    `DOCLING_COMPARISON_EXTRACTED` line (AC-8: the replaced file's modification time falls between them)."""
    unit = (story["finished"] or {}).get("unit")
    start = end = None
    for _, _, block, facts in events:
        if facts.get("unit") != unit or "timestamp" not in facts:
            continue
        if block == "DOCLING_OFFICE_WORKER_START" and start is None:
            start = timestamp_of(facts["timestamp"])
        elif block == "DOCLING_COMPARISON_EXTRACTED":
            end = timestamp_of(facts["timestamp"])
    return (start, end) if start is not None and end is not None else None


def command_versions(args):
    """AC-8, live: two digests of one watched path, each `done` on Docling in its own unit and note."""
    token = os.environ.get("MEMORY_OS_DOOR_TOKEN", "")
    if not token:
        raise SystemExit("set MEMORY_OS_DOOR_TOKEN in the driver's environment")
    stand = Stand(args.instance, args.service, token)
    events = parse_host_log(Path(args.host_log).read_text(errors="replace").splitlines())
    problems, notes, units = [], {}, {}
    first_story = route_of(events, args.first)
    window = replacement_window(events, args.first, first_story)
    if window is None:
        problems.append("the first digest's log has no DOCLING_OFFICE_WORKER_START and DOCLING_COMPARISON_EXTRACTED")
    elif not window[0] <= os.stat(args.replaced_file).st_mtime <= window[1]:
        print(json.dumps({"problems": [], "not_judged": "the replacement did not land while the old worker ran: "
                                                        "repeat the run"}, indent=2))
        return 2
    for label, digest in (("first", args.first), ("second", args.second)):
        story = route_of(events, digest)
        finished = story["finished"]
        if not finished or (finished.get("route"), finished.get("fallback"), finished.get("outcome")) != (
                "docling", "none", "done"):
            problems.append(f"{label} digest: expected CONVERT_ROUTE_FINISHED docling / none / done")
        else:
            units[label] = finished.get("unit")
        if any(block in {"DOCLING_FALLBACK", "READER_RETURNED"} and facts.get("sha256") == digest
               for _, _, block, facts in events):
            problems.append(f"{label} digest: a DOCLING_FALLBACK or READER_RETURNED line")
        reply = stand.note(digest)
        markdown = (reply.get("note") or {}).get("markdown", "")
        notes[label] = markdown
        header = (reply.get("note") or {}).get("header", {})
        if reply["stages"]["convert"].get("state") != "done" or header.get("converter") != CONVERTER:
            problems.append(f"{label} digest: the note is not a done Docling note")
        receipt = stand.receipt(digest, story["epoch"])
        base = conversion_base(markdown)
        if receipt is None or base is None or receipt.get("markdown_sha256") != sha(base):
            problems.append(f"{label} digest: the receipt does not match the note's conversion base")
    if len(units) == 2 and units["first"] == units["second"]:
        problems.append("the two digests share one unit")
    if notes.get("first") == notes.get("second"):
        problems.append("the two digests returned the same note")
    if args.marker not in notes.get("second", ""):
        problems.append("the second digest's note lacks the marker only its bytes contain")
    if args.marker in notes.get("first", ""):
        problems.append("the first digest's note holds the second's marker")
    print(json.dumps({"problems": problems}, indent=2))
    return 1 if problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("manifest").set_defaults(run=command_manifest)
    place = commands.add_parser("place")
    place.add_argument("--manifest", required=True)
    place.add_argument("--corpus", required=True)
    place.add_argument("--watched", required=True)
    place.set_defaults(run=command_place)
    check = commands.add_parser("check")
    for name in ("manifest", "instance", "service", "evidence", "host-log"):
        check.add_argument("--" + name, required=True)
    for name in ("proxy-log", "mcp-dir", "second-epoch-log", "service-log", "earlier-host-log",
                 "earlier-service-log", "earlier-proxy-log", "explained-reads"):
        check.add_argument("--" + name)
    check.add_argument("--epoch", choices=("first", "again"), default="first")
    for name in ("ready-with", "ready-without", "peak-rss-mib"):
        check.add_argument("--" + name, type=float)
    check.set_defaults(run=command_check)
    routes = commands.add_parser("routes")
    routes.add_argument("--host-log", required=True)
    routes.add_argument("--expect", action="append", required=True, metavar="SHA=ROUTE/REASON")
    routes.set_defaults(run=command_routes)
    versions = commands.add_parser("versions")
    for name in ("instance", "service", "host-log", "first", "second", "marker", "replaced-file"):
        versions.add_argument("--" + name, required=True)
    versions.set_defaults(run=command_versions)
    args = parser.parse_args(argv)
    return args.run(args) or 0


if __name__ == "__main__":
    sys.exit(main())
