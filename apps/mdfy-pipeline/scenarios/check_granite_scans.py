"""Check SPEC-115 (Granite reads scanned pages) on one live stand. See `SPEC-115-granite-reads-scans.md`.

The driver starts nothing and calls no model. `freeze` writes the corpus digests into a manifest; `check` reads the
service's HTTP replies, `door.sqlite3` (read-only), the receipts in `docling/` and the host's relayed log (one JSON
object per line) and judges them for the named stand. Run it with the module's own Python from `apps/mdfy-pipeline`.
The token comes from `MEMORY_OS_DOOR_TOKEN`; the only address opened is the loopback service URL.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

try:
    from memory_os.notes import split_note
except ModuleNotFoundError as error:
    if (error.name or "").split(".")[0] != "memory_os":
        raise
    raise SystemExit("this driver imports memory_os: run it with the module's own Python from apps/mdfy-pipeline") from None

CONVERTER = "docling-comparison"
FILES = {   # name: what stand A must do with it
    "multi.pdf": "pdf", "photo.jpg": "held", "photo-1100.jpg": "granite", "ru-plain.jpg": "granite_or_held",
    "no-text.png": "held",
    "kk.pdf": "kazakh", "ru-kk-mix.pdf": "kazakh", "ru-kk-lines.pdf": "kazakh", "ru-kk-names.pdf": "pdf",
    "dense.pdf": "kazakh"}   # ru-kk-names is not Kazakh-bearing (read by Granite); dense.pdf is (kept on OCR)
GRANITE_BLOCKS = ("GRANITE_RUNTIME_CHECKED", "GRANITE_READ_STARTED", "GRANITE_PAGE_READ", "GRANITE_READ_FINISHED")
FORBIDDEN = re.compile(r"/Users/|/private/|/var/|sk-[A-Za-z0-9]|OPENROUTER|OPENCODE")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def host_events(path):
    found = []
    for line in Path(path).read_text(errors="replace").splitlines():
        if line.startswith("{"):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and isinstance(record.get("block"), str):
                found.append(record)
    return found


class Stand:
    def __init__(self, instance, service, token):
        if urlsplit(service).hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise SystemExit("the service address must be on loopback")
        self.instance, self.service, self.token = Path(instance), service.rstrip("/"), token
        self.db = sqlite3.connect(f"file:{self.instance / 'door.sqlite3'}?mode=ro", uri=True)

    def note(self, digest):
        request = urllib.request.Request(f"{self.service}/v1/notes/{digest}", headers={"Authorization": "Bearer " + self.token})
        with urllib.request.urlopen(request, timeout=30) as reply:  # noqa: S310 - loopback only, checked above
            return json.loads(reply.read())

    def receipts(self, digest):
        return [json.loads(p.read_bytes()) for p in sorted((self.instance / "docling").glob(f"{digest}.*.json"))]


def judge(stand_name, manifest, stand, events, problems, figures):
    """Judge one stand. The per-file expectations are those the scenario page gives for that stand, and no other."""
    def mine(digest, *blocks):
        return [e for e in events if e.get("sha256") == digest and e["block"] in blocks]

    def started_at(digest):
        """Where the file's conversion unit starts in the host log: its `CONVERT_ROUTE_SELECTED` line (the earliest
        line of the unit), never an earlier line that merely carries the digest (intake, hand-off)."""
        return next((i for i, e in enumerate(events)
                     if e.get("sha256") == digest and e["block"] == "CONVERT_ROUTE_SELECTED"), None)

    judged = 0
    page_model_pages = 0

    checked = [(i, e) for i, e in enumerate(events) if e["block"] == "GRANITE_RUNTIME_CHECKED"]
    off_at = None
    if not checked:
        problems.append("no GRANITE_RUNTIME_CHECKED line")
    else:
        # The first line is the start check; it must say available on every stand (D's weights are refused at the call).
        if checked[0][1].get("outcome") != "available":
            problems.append(f"the start check says {checked[0][1].get('outcome')}/{checked[0][1].get('reason')}")
        later = [(i, e) for i, e in checked[1:] if e.get("outcome") == "unavailable" and e.get("reason") == "runtime_unavailable"]
        if stand_name in ("C", "D"):
            if len(later) != 1:
                problems.append(f"{stand_name}: expected one later GRANITE_RUNTIME_CHECKED runtime_unavailable, found {len(later)}")
            off_at = later[0][0] if later else None
        elif later:
            problems.append(f"{stand_name}: Granite was turned off during the run")
    for event in events:
        if event["block"] in GRANITE_BLOCKS and FORBIDDEN.search(json.dumps(event)):
            problems.append(f"{event['block']} holds a path or a key")
    fired_at = next((i for i, e in enumerate(events) if e["block"] == "FAULT_FIRED" and e.get("step") == "granite"
                     and e.get("mode") == "raise"), None)
    if stand_name == "C":
        if fired_at is None:
            problems.append("C: no FAULT_FIRED step=granite mode=raise")
        finished = [e for e in events if e["block"] == "GRANITE_READ_FINISHED"]
        if not finished or finished[0].get("outcome") != "unavailable" \
                or finished[0].get("granite_reason") != "granite_metal_unavailable":
            problems.append("C: expected the first GRANITE_READ_FINISHED unavailable/granite_metal_unavailable")
    if stand_name == "D":
        finished = [e for e in events if e["block"] == "GRANITE_READ_FINISHED"]
        if not any(e.get("granite_reason") == "granite_weights_mismatch" for e in finished):
            problems.append("D: no GRANITE_READ_FINISHED granite_reason=granite_weights_mismatch")
    for name, expect in FILES.items():
        digest = manifest["files"].get(name)
        if digest is None:
            problems.append(f"{name}: not in the manifest")
            continue
        if stand_name == "E" and name != "photo-1100.jpg":
            continue   # E judges only photo-1100
        if stand_name == "B" and name != "multi.pdf":
            continue   # B judges only what the page says for B: multi.pdf
        reply = stand.note(digest)
        started = started_at(digest)
        if not reply.get("final"):
            problems.append(f"{name}: the item is not final")
        header = (reply.get("note") or {}).get("header", {})
        markdown = (reply.get("note") or {}).get("markdown", "")
        receipts = stand.receipts(digest)
        items = receipts[-1]["items"] if receipts else []
        granite_items = [i for i in items if (i.get("location") or {}).get("origin") == "granite"]
        pages = mine(digest, "GRANITE_PAGE_READ")
        read = [e for e in pages if e.get("outcome") == "read"]
        held = [e for e in mine(digest, "DOCLING_FALLBACK", "UNIT_FAILED")
                if e.get("reason") == "docling_held" or e.get("docling_reason") == "comparison_image_raster_limit"]
        figures[name] = {"granite_items": len(granite_items), "pages_read": len(read), "held": bool(held)}

        if stand_name in ("C", "D"):
            # AC-7: the file multi.pdf goes first. A file whose processing starts after the fault fired (C) or after
            # Granite was turned off (D) sends nothing; a file started before is not judged.
            after = fired_at if stand_name == "C" else off_at
            if after is None or started is None or started < after:
                continue
            judged += 1
            if granite_items or mine(digest, *GRANITE_BLOCKS):
                problems.append(f"{name}: Granite was off, yet it has a GRANITE_* line or Granite items")
            if header.get("converter") != CONVERTER and not held:
                problems.append(f"{name}: converter {header.get('converter')!r}")
            continue

        if expect == "held" or (expect == "granite_or_held" and held):
            if not any(e.get("stage") == "scope" and e.get("reason") == "docling_held"
                       and e.get("docling_reason") == "comparison_image_raster_limit" for e in held):
                problems.append(f"{name}: expected DOCLING_FALLBACK stage=scope docling_held comparison_image_raster_limit")
            if mine(digest, *GRANITE_BLOCKS):
                problems.append(f"{name}: a held picture has a GRANITE_* line")
            if not header or header.get("converter") == CONVERTER:
                problems.append(f"{name}: a held picture needs a note of the earlier route, got converter {header.get('converter')!r}")
            continue
        if expect == "granite_or_held":
            expect = "granite"
        if header.get("converter") != CONVERTER:
            problems.append(f"{name}: converter {header.get('converter')!r}")
            continue

        if stand_name == "B":
            # B: the pages the page model read (the receipt's office slots with outcome read) have no Granite item
            # and no GRANITE_PAGE_READ line.
            slots = ((receipts[-1].get("office") or {}).get("slots") or []) if receipts else []
            model_read = {slot["page"] for slot in slots if slot.get("outcome") == "read" and isinstance(slot.get("page"), int)}
            model_read.discard(None)
            page_model_pages += len(model_read)
            figures[name]["page_model_pages"] = len(model_read)
            for item in granite_items:
                if (item.get("location") or {}).get("page") in model_read:
                    problems.append(f"{name}: page {(item['location'])['page']} was read by the page model and has a Granite item")
            for line in pages:
                if line.get("page", line.get("picture")) in model_read:
                    problems.append(f"{name}: page {line.get('page', line.get('picture'))} was read by the page model and has a GRANITE_PAGE_READ line")
            continue
        if stand_name == "E":
            if granite_items:
                problems.append(f"{name}: Granite items although the budget had run out")
            finished = mine(digest, "GRANITE_READ_FINISHED")
            if not finished or finished[-1].get("granite_reason") != "granite_no_time":
                problems.append(f"{name}: expected granite_no_time")
            if any(e.get("reason") == "comparison_image_timeout" for e in mine(digest, "DOCLING_FALLBACK", "UNIT_FAILED")):
                problems.append(f"{name}: Docling itself timed out")
        elif expect == "granite" and not (granite_items and read):
            problems.append(f"{name}: expected a Granite reading")
        if stand_name == "A":
            if expect == "pdf" and not granite_items:
                problems.append(f"{name}: no page was read by Granite")
            if name == "photo-1100.jpg" and any(e.get("scaled") != 0 for e in read):
                problems.append(f"{name}: expected GRANITE_PAGE_READ outcome=read scaled=0")
            if expect == "kazakh":
                # AC-8: classed before the reading, nothing sent, the OCR kept, one count on the scan line.
                if granite_items:
                    problems.append(f"{name}: a Kazakh-bearing page was read by Granite")
                begun = mine(digest, "GRANITE_READ_STARTED")
                if len(begun) != 1 or begun[0].get("pages") != 0 or not begun[0].get("kept_ocr"):
                    problems.append(f"{name}: expected GRANITE_READ_STARTED pages=0 kept_ocr>=1")
                if pages or mine(digest, "GRANITE_READ_FINISHED"):
                    problems.append(f"{name}: a Kazakh-kept file has GRANITE_PAGE_READ or GRANITE_READ_FINISHED")
                dropped = mine(digest, "DOCLING_SCAN_OCR_DROPPED")
                if not dropped or dropped[-1].get("unread") != 1 or dropped[-1].get("local") != 0:
                    problems.append(f"{name}: expected DOCLING_SCAN_OCR_DROPPED unread=1 local=0")
        if receipts and receipts[-1].get("markdown_sha256") != sha(split_note(markdown)[1].encode()) \
                and "enrich_format_version" not in header:
            problems.append(f"{name}: the receipt's markdown digest is not the note body's")
        finished = [e for e in events if e.get("sha256") == digest and e["block"] == "CONVERT_ROUTE_FINISHED"]
        if finished and finished[-1].get("fallback") != "none":
            problems.append(f"{name}: fallback {finished[-1].get('fallback')}")
    if stand_name in ("C", "D") and judged == 0:
        problems.append(f"{stand_name}: no file was converted after {'the fault' if stand_name == 'C' else 'Granite went off'}")
    if stand_name == "B" and page_model_pages == 0:
        problems.append("B: the page model read no page of multi.pdf, so the criterion was not exercised")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--corpus", required=True)
    check = sub.add_parser("check")
    check.add_argument("--stand", choices="ABCDE", required=True)
    for flag in ("manifest", "instance", "service", "host_log", "evidence"):
        check.add_argument("--" + flag.replace("_", "-"), required=True)
    args = parser.parse_args(argv)
    if args.command == "freeze":
        corpus = Path(args.corpus)
        files = {name: sha((corpus / name).read_bytes()) for name in FILES if (corpus / name).is_file()}
        missing = sorted(set(FILES) - set(files))
        json.dump({"files": files, "missing": missing}, sys.stdout, indent=1)
        print()
        return 1 if missing else 0
    manifest = json.loads(Path(args.manifest).read_text())
    token = os.environ.get("MEMORY_OS_DOOR_TOKEN")
    if not token:
        raise SystemExit("MEMORY_OS_DOOR_TOKEN is not set")
    problems, figures = [], {}
    judge(args.stand, manifest, Stand(args.instance, args.service, token), host_events(args.host_log), problems, figures)
    Path(args.evidence).mkdir(parents=True, exist_ok=True)
    (Path(args.evidence) / "report.json").write_text(json.dumps({"stand": args.stand, "problems": problems,
                                                                 "figures": figures}, indent=1))
    for problem in problems:
        print("PROBLEM:", problem)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
