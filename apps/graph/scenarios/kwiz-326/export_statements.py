"""Export the kept statements of a graph store as JSON lines for `score_links.py` (SPEC-326 AC-3, AC-7). Reads the store only.

    python3 export_statements.py --data STORE_DIR --note-map MAP.json --notes NOTES_DIR > statements.jsonl

`MAP.json` maps a note name of the set (such as `P01`) to the file ID the note was ingested under; `NOTES_DIR` holds the note files, so
the byte range of a stored quote is turned into the code-point offsets the set uses. A line: `note`, `start`, `end`, `relation`,
`subject`, `object`, `modality`, `speaker`, `marks`, `key`. No model is called and nothing is written to the store."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path


def rows(db: sqlite3.Connection, sql: str, args=()) -> list:
    db.row_factory = sqlite3.Row
    return [dict(r) for r in db.execute(sql, args)]


def export(data: Path, note_map: dict, notes: Path):
    """The assertions of the store whose evidence span is in a note of the map; the evidence is read from the stored drafts."""
    db = sqlite3.connect(f"file:{data / 'graph.sqlite'}?mode=ro", uri=True)
    names = {r["lake_id"]: r["name"] for r in rows(db, "SELECT lake_id, name FROM idx_objects WHERE lake_id IS NOT NULL")}
    by_file = {file_id: note for note, file_id in note_map.items()}
    evidence = {}
    for r in rows(db, "SELECT draft_json FROM draft_drafts WHERE status='complete' ORDER BY draft_id"):
        for fact in json.loads(r["draft_json"]).get("claimEvidence", {}).get("facts", []):
            if fact.get("key"):
                evidence[fact["key"]] = fact["evidence"]
    texts = {}
    for assertion in rows(db, "SELECT key, relation_key, subject_id, value, file, status FROM asrt_assertions ORDER BY entry_order"):
        note = by_file.get(assertion["file"])
        ev = evidence.get(assertion["key"])
        if note is None or not ev:
            continue
        raw = texts.setdefault(note, (notes / f"{note}.md").read_bytes())
        yield {"note": note, "start": len(raw[:ev["start"]].decode("utf-8", "ignore")), "end": len(raw[:ev["end"]].decode("utf-8", "ignore")),
               "relation": assertion["relation_key"], "subject": names.get(assertion["subject_id"], assertion["subject_id"]),
               "object": names.get(assertion["value"], assertion["value"]), "modality": ev.get("modality"),
               "speaker": ev.get("speaker"), "marks": ev.get("marks", []), "status": assertion["status"], "key": assertion["key"]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--note-map", required=True, type=Path)
    parser.add_argument("--notes", required=True, type=Path)
    args = parser.parse_args(argv)
    for line in export(args.data, json.loads(args.note_map.read_text(encoding="utf-8")), args.notes):
        sys.stdout.write(json.dumps(line, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
