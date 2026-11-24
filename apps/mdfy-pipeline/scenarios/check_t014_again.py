"""SPEC-012 AC-1, second half: an explicit `again` on the item that failed, in the store of the earlier run.

Copies the saved host folder of the failed run (data, blobs), starts the real host over the copy with the text
role OFF, sends `again` for the item and waits for the final result. The copy keeps the failed item and its
history; nothing in the saved folder is touched.

    python scenarios/check_t014_again.py NEW_DIRECTORY SAVED_HOST_FOLDER SOURCE
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from hashlib import file_digest

from check_host_pipeline import MODEL_VARIABLES, Host, sql_rows
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, export
import speech_note_reader as reader


# The GPU switch must reach the host: dropping it made earlier runs CPU runs (the first four attempts at AC-1).
KEEP = ("MEMORY_OS_WHISPER_MODEL", "MEMORY_OS_WHISPER_GPU")


def main(argv=None):
    root, saved, source = (Path(a).resolve() for a in (argv or sys.argv[1:4]))
    os.umask(0o077)
    root.mkdir(mode=0o700)
    copy = root / "store"
    subprocess.run(["/bin/cp", "-c", "-R", str(saved), str(copy)], check=True)
    for name in [n for n in os.environ if n.startswith("MEMORY_OS_") and n not in KEEP]:
        os.environ.pop(name)
    os.environ.pop("OPENAI_API_KEY", None)
    print("host receives MEMORY_OS_* variables:", sorted(n for n in os.environ if n.startswith("MEMORY_OS_")), flush=True)
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    before = sql_rows(copy / "data" / "mdfy-pipeline" / "door.sqlite3", "SELECT epoch, convert, note FROM items WHERE sha256=?", (digest,))
    host = Host(root, "host", persisted=copy)
    with host.run():
        host.ready()
        item = host.item(digest)
        first = {"epoch": item["epoch"], "convert": item["stages"]["convert"], "final": item["final"]}
        result = await_result(host, digest, host.issue("again", digest))
        note, states = export(host, source, digest, root, "final", result)
    parsed = reader.read_speech_note(note["markdown"].encode())
    print(json.dumps({"before": {**first, "stored_note": before[0]["note"] is not None}, "after_stages": states,
                      "note_sha256": note["sha256"], "transcript_sha256": parsed["header"]["transcript_sha256"],
                      "segments": len(parsed["segments"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
