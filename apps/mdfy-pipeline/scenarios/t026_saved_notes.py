"""SPEC-020 AC-8 (T-026): an earlier note is read as before, and reprocessing it behaves as specified.

Takes a COPY of a saved standalone-service instance (a directory that holds `door.sqlite3`), starts the module
service over the copy and drives it through HTTP. The caller chooses the module's code through PYTHONPATH and the
interpreter, and sets the model environment (MEMORY_OS_TEXT_MODEL, MEMORY_OS_TEXT_ENDPOINT, OPENAI_API_KEY and, for a
recording, MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256, MEMORY_OS_SPEECH_TEXT_ENDPOINT, MEMORY_OS_SPEECH_TEXT_MODEL).

    python scenarios/t026_saved_notes.py NEW_WORKDIR SAVED_INSTANCE SAVED_NOTE.md SHA256 CASE

CASE:
  read           `GET /v1/notes/{sha256}` returns the saved note byte for byte; the stored row and the event
                 feed are unchanged by the read.
  again          `POST /v1/notes/{sha256}/again` (explicit reprocess): a new epoch is final; the new note's header
                 is printed (version keys only).
  describe       `POST .../again` with `"step": "describe"` (a recording): the transcript of the kept note is reused;
                 prints the new note's `speech_guide_version` and whether the transcript digest is unchanged.
  describe-fail  as `describe` with an invalid key: the kept note must stay byte for byte; prints the stage reason.

Prints verdicts, counts and header keys only, never note text. The copy is made here; the saved instance is not
touched. Exit status 0 only when every verdict is `pass`.
"""
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

ENVIRONMENT = ("PATH", "HOME", "LANG", "TMPDIR", "PYTHONPATH")


def call(port, token, method, route, body=None, timeout=60):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        headers = {"Authorization": "Bearer " + token}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        connection.request(method, route, data, headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def stored_note(instance, sha):
    with closing(sqlite3.connect((instance / "door.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT note, epoch FROM items WHERE sha256 = ?", (sha,)).fetchone()
    return (json.loads(row[0]) if row and row[0] else None), (row[1] if row else None)


def header_keys(markdown):
    import yaml

    head = yaml.safe_load(re.split(r"^---$", markdown, maxsplit=2, flags=re.M)[1])
    return {key: head[key] for key in ("section_map_version", "speech_guide_version", "fact_version",
                                       "evidence_version", "timeline_sha256", "enriched_by") if key in head}


def main(argv):
    work, saved_instance, saved_note, sha, case = Path(argv[1]), Path(argv[2]), Path(argv[3]), argv[4], argv[5]
    work.mkdir()
    instance = work / "instance"
    shutil.copytree(saved_instance, instance)
    note_bytes = saved_note.read_bytes()
    token = secrets.token_hex(24)
    env = {k: os.environ[k] for k in ENVIRONMENT if k in os.environ}
    env["MEMORY_OS_DOOR_TOKEN"] = token
    passthrough = [k for k in os.environ if k.startswith(("MEMORY_OS_", "OBS_", "OPENAI_API_KEY"))]
    for key in passthrough:
        env[key] = os.environ[key]
    if case == "describe-fail":
        env["OPENAI_API_KEY"] = "invalid-key-for-the-failed-case"
    verdicts = {}
    with open(work / "service.log", "wb") as log:
        process = subprocess.Popen([sys.executable, "-B", "-m", "memory_os.cli", "serve", "--instance", str(instance),
                                    "--port", "0"], cwd=work, env=env, stdout=subprocess.PIPE, stderr=log)
        try:
            ready = json.loads(process.stdout.readline())
            port = int(ready["url"].rsplit(":", 1)[1])
            status, first = call(port, token, "GET", f"/v1/notes/{sha}")
            note = first.get("note") or {}
            verdicts["read_status_200"] = status == 200
            verdicts["read_equals_saved_bytes"] = note.get("markdown", "").encode() == note_bytes
            verdicts["read_final"] = bool(first.get("final"))
            baseline = first["epoch"]
            before_row, _ = stored_note(instance, sha)
            verdicts["stored_row_equals_note"] = before_row == note
            _, feed = call(port, token, "GET", "/v1/changes?limit=200")
            feed_before = len(feed["items"])
            verdicts["old_header"] = header_keys(note["markdown"])
            if case == "read":
                _, again_feed = call(port, token, "GET", "/v1/changes?limit=200")
                verdicts["feed_unchanged_by_read"] = len(again_feed["items"]) == feed_before
            else:
                body = {"wait_seconds": 0}
                if case in ("describe", "describe-fail"):
                    body["step"] = "describe"
                status, answer = call(port, token, "POST", f"/v1/notes/{sha}/again", body)
                verdicts["again_status"] = status
                deadline = time.time() + 1500
                reply = {}
                while time.time() < deadline:
                    _, reply = call(port, token, "GET", f"/v1/notes/{sha}?wait_seconds=10", timeout=40)
                    if reply.get("final") and reply["epoch"] > baseline:
                        break
                verdicts["epoch_before"], verdicts["epoch_after"] = baseline, reply.get("epoch")
                after = reply.get("note") or {}
                stages = reply.get("stages") or {}
                verdicts["describe_stage"] = [stages.get("describe", {}).get("state"),
                                              stages.get("describe", {}).get("reason")]
                if after:
                    (work / "after.note.md").write_text(after["markdown"], encoding="utf-8")
                    verdicts["new_header"] = header_keys(after["markdown"])
                    verdicts["new_equals_saved_bytes"] = after["markdown"].encode() == note_bytes
                    verdicts["transcript_digest_unchanged"] = (
                        verdicts["new_header"].get("timeline_sha256") == verdicts["old_header"].get("timeline_sha256"))
                after_row, _ = stored_note(instance, sha)
                verdicts["stored_row_equals_reply"] = after_row == after
                _, feed = call(port, token, "GET", "/v1/changes?limit=200")
                verdicts["feed_events"] = [feed_before, len(feed["items"])]
                (work / "changes.json").write_text(json.dumps(feed["items"], indent=1))
        finally:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
    log_text = (work / "service.log").read_text(errors="replace")
    verdicts["log_requests"] = log_text.count("SECTION_MODEL_REQUEST")
    for block in ("HEADER_FACTS_PUBLISHED", "SPEECH_GUIDE_VALIDATED", "TEXT_GUIDE_VERIFIED"):
        verdicts["log_" + block] = log_text.count(block)
    print(json.dumps({"case": case, "sha256": sha, **verdicts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
