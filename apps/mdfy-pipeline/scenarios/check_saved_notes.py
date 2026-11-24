"""SPEC-011 AC-5: earlier speech notes are unaffected by the change.

The base note and the version-1 note of the invented meeting were saved on the code before this change.
This driver, run on the changed code, (1) checks their digests and that the offline reader reads both,
(2) gives both to the host's validator (`check_host_validator.py`), (3) optionally restarts the real host over
a copy of each saved instance, places the same recording again and compares what the host returns with the
saved file byte for byte, and what SQLite holds before and after. Prints verdicts and counts only.

    python scenarios/check_saved_notes.py NEW_DIRECTORY BASE_NOTE V1_NOTE \\
        [--instances BASE_INSTANCE V1_INSTANCE --source SURVEY.wav]

The instances are the saved host folders of the two runs (each holds `data`, `blobs`). The restart needs the
pinned Whisper weights set (MEMORY_OS_WHISPER_MODEL) only because the host starts; no recognition or model
request is made, and with no text role the stored descriptions must stay as they are.
"""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from check_host_pipeline import MODEL_VARIABLES, Host, sql_rows
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_watched_speech import await_result, place_source
import check_host_validator
import speech_note_reader as reader

SAVED = {"base": "38629d1a1aea9b4678fac19109d73ff3def99b1d2b292e5f6233d22b94720f71",
         "v1": "ba624048aabac23a3bb30122cb83c21312189ff399c6ef4032e8365820ecd425"}


def verdict(name, ok, **detail):
    print(json.dumps({"check": name, "verdict": "pass" if ok else "fail", **detail}), flush=True)
    return ok


def stored(instance):
    rows = sql_rows(instance / "door.sqlite3", "SELECT sha256, epoch, note FROM items")
    return [(r["sha256"], r["epoch"], sha256((r["note"] or "").encode()).hexdigest()) for r in rows]


def restart(root, label, saved_instance, note_path, source, roles):
    copy = root / f"{label}-instance"
    clone = ["/bin/cp", "-c", "-R"] if sys.platform == "darwin" else ["cp", "-R"]
    subprocess.run([*clone, str(saved_instance), str(copy)], check=True)
    for name in [n for n in os.environ if n.startswith("MEMORY_OS_") and n != "MEMORY_OS_WHISPER_MODEL"]:
        os.environ.pop(name, None)
    os.environ.pop("OPENAI_API_KEY", None)
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    if roles:
        # The configuration of the saved runs, with the recipient replaced by a closed loopback port so that no
        # request can leave this machine; the speech allowlist empty for the base run, the digest for v1.
        for name in ("MEMORY_OS_TEXT_MODEL", "MEMORY_OS_SPEECH_TEXT_MODEL"):
            os.environ[name] = "gpt-6.1-terra"
        for name in ("MEMORY_OS_TEXT_ENDPOINT", "MEMORY_OS_SPEECH_TEXT_ENDPOINT"):
            os.environ[name] = "http://127.0.0.1:9/v1"  # nothing listens: a description attempt cannot reach any model
        os.environ["MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256"] = "" if label == "base" else digest
    # An item keeps the absolute path of its host blob; the copy lives elsewhere, so that one column is
    # rewritten in the copy (the host refuses a receipt whose item names another source path). The note,
    # events and every other column are untouched; the check below compares the note digests.
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(copy / "data" / "mdfy-pipeline" / "door.sqlite3")) as connection, connection:
        for (digest_value,) in connection.execute("SELECT sha256 FROM items").fetchall():
            connection.execute("UPDATE items SET source = ? WHERE sha256 = ?",
                               (str(copy / "blobs" / digest_value), digest_value))
    before = stored(copy / "data" / "mdfy-pipeline")
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    saved = note_path.read_bytes()
    inbox = root / f"{label}-inbox"
    inbox.mkdir()
    host = Host(root, f"{label}-host", persisted=copy)
    with host.run():
        host.ready()
        item = host.item(digest)
        returned = item["note"]["markdown"].encode()
        host.watch(inbox)
        place_source(source, inbox / ("placement" + source.suffix))
        result = await_result(host, digest)
        again = host.item(digest)["note"]["markdown"].encode()
    after = stored(host.instance)
    ok = verdict(f"{label}:host_returns_saved_bytes", returned == saved and again == saved,
                 item_before_placement=returned == saved, item_after_placement=again == saved)
    ok &= verdict(f"{label}:result_after_replacement_equal", result.get("ok") is True
                  and result.get("markdown", "").encode() == saved, host_ok=result.get("ok"),
                  host_reason=result.get("reason"), keys=sorted(result)[:12],
                  markdown_equal=result.get("markdown", "").encode() == saved)
    ok &= verdict(f"{label}:sqlite_note_unchanged", before == after, rows_before=len(before), rows_after=len(after))
    ok &= verdict(f"{label}:final", item["final"] is True)
    return ok


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("base_note", type=Path)
    parser.add_argument("v1_note", type=Path)
    parser.add_argument("--instances", nargs=2, type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--roles", action="store_true",
                        help="restart with the saved runs' text-role settings (no key); default: no role")
    args = parser.parse_args(argv)
    os.umask(0o077)
    args.root.mkdir(mode=0o700)
    root, ok = args.root.resolve(), True
    notes = {"base": args.base_note, "v1": args.v1_note}
    for label, path in notes.items():
        ok &= verdict(f"{label}:digest_is_the_saved_one", sha256(path.read_bytes()).hexdigest() == SAVED[label])
        note = reader.read_speech_note(path.read_bytes())
        ok &= verdict(f"{label}:offline_reader_reads", True, guide_version=note["guide_version"],
                      rows=len(note["rows"]))
    host = check_host_validator.judge(list(notes.values()))
    for row in host:
        label = "base" if Path(row["path"]).name == notes["base"].name else "v1"
        ok &= verdict(f"{label}:host_validator_accepts", row["accepted"] is True and row.get("body_sha256")
                      == check_host_validator.body_sha256(row["path"]), reason=row.get("reason"))
    if args.instances:
        if not args.source:
            parser.error("--instances needs --source")
        for (label, path), instance in zip(notes.items(), args.instances, strict=True):
            ok &= restart(root, label, instance.resolve(), path.resolve(), args.source.resolve(strict=True),
                          args.roles)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
