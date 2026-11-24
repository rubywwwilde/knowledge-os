"""SPEC-020 AC-8 (T-026): the real host returns a stored earlier note byte for byte.

Takes a saved standalone-service instance (a directory that holds `door.sqlite3`, e.g. a measurement run's `data/mdfy-pipeline`)
and the invented source it was made from, builds a host folder from a COPY (instance under `data/mdfy-pipeline`, the source as
`blobs/<sha256>`, the item's `source` column rewritten to that blob), starts the host (`pnpm start`) over it with no model role,
reads the item through the service, places the same source in a watched inbox and compares what the host returns with the saved
note's bytes, and the stored rows before and after.

    python scenarios/t026_saved_notes_host.py NEW_WORKDIR SAVED_INSTANCE SAVED_NOTE.md SOURCE

Prints verdicts only. Exit status 0 only if every verdict is `pass`.
"""
import json
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from hashlib import file_digest, sha256
from pathlib import Path

from check_host_pipeline import MODEL_VARIABLES, Host, sql_rows
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, place_source


def verdict(name, ok, **detail):
    print(json.dumps({"check": name, "verdict": "pass" if ok else "fail", **detail}), flush=True)
    return ok


def stored(instance):
    return [(r["sha256"], r["epoch"], sha256((r["note"] or "").encode()).hexdigest())
            for r in sql_rows(instance / "door.sqlite3", "SELECT sha256, epoch, note FROM items")]


def main(argv):
    work, saved_instance, saved_note, source = Path(argv[1]), Path(argv[2]), Path(argv[3]), Path(argv[4])
    os.umask(0o077)
    work.mkdir(mode=0o700)
    for name in [n for n in os.environ if n.startswith("MEMORY_OS_") and n != "MEMORY_OS_WHISPER_MODEL"]:
        os.environ.pop(name, None)
    os.environ.pop("OPENAI_API_KEY", None)
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    copy = work / "saved"
    (copy / "data").mkdir(parents=True)
    (copy / "blobs").mkdir()
    shutil.copytree(saved_instance, copy / "data" / "mdfy-pipeline")
    shutil.copyfile(source, copy / "blobs" / digest)
    with closing(sqlite3.connect(copy / "data" / "mdfy-pipeline" / "door.sqlite3")) as db, db:
        db.execute("UPDATE items SET source = ? WHERE sha256 = ?", (str(copy / "blobs" / digest), digest))
    before = stored(copy / "data" / "mdfy-pipeline")
    saved = saved_note.read_bytes()
    inbox = work / "inbox"
    inbox.mkdir()
    host = Host(work, "host", persisted=copy)
    with host.run():
        host.ready()
        item = host.item(digest)
        returned = item["note"]["markdown"].encode()
        host.watch(inbox)
        place_source(source, inbox / ("placement" + source.suffix))
        result = await_result(host, digest)
        again = host.item(digest)["note"]["markdown"].encode()
    after = stored(host.instance)
    ok = verdict("host_returns_saved_bytes", returned == saved and again == saved)
    ok &= verdict("result_after_replacement_equal", result.get("ok") is True and result.get("markdown", "").encode() == saved,
                  host_ok=result.get("ok"), host_reason=result.get("reason"))
    ok &= verdict("sqlite_note_unchanged", before == after, rows_before=len(before), rows_after=len(after))
    ok &= verdict("final", item["final"] is True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
