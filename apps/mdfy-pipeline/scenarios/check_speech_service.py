"""Drive the module's own HTTP service (no host) over one invented recording and keep its raw log.

The standalone service logs the worker's events unfiltered on stderr, which the host re-encodes; this driver
is the way to read every event of a description by itself. It starts `memory-os serve` on an empty instance,
submits the absolute path as a media item, polls until the item is final and saves the note, the item
snapshot, the event feed and the log. The text role is set from the environment of this command, or from
`--endpoint` and `--model` (a controlled provider on loopback). Prints counts and states only.

    python scenarios/check_speech_service.py NEW_DIRECTORY SOURCE [--endpoint URL --model NAME] [--no-role]
"""
import argparse
from hashlib import file_digest
import http.client
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
from time import monotonic, sleep

from service_env import clean_environment

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def call(port, token, method, route, data=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        connection.request(method, route, None if data is None else json.dumps(data),
                           {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--endpoint", default="https://api.openai.com/v1")
    parser.add_argument("--model", default="gpt-6.1-terra")
    parser.add_argument("--no-role", action="store_true")
    parser.add_argument("--no-audit", action="store_true",
                        help="do not install the egress observer (it needs the real OpenAI recipient and model)")
    parser.add_argument("--unlisted", action="store_true")
    parser.add_argument("--timeout", type=int, default=3300)
    args = parser.parse_args(argv)
    os.umask(0o077)
    root, source = args.root.resolve(), args.source.resolve(strict=True)
    root.mkdir(mode=0o700)
    instance = root / "data" / "mdfy-pipeline"
    instance.mkdir(parents=True)
    with source.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    token = secrets.token_urlsafe(40)
    # A real-provider run names its key; nothing else of the developer's `MEMORY_OS_*` settings goes in.
    env = clean_environment(**({"OPENAI_API_KEY": os.environ["OPENAI_API_KEY"]} if "OPENAI_API_KEY" in os.environ else {}))
    env.update(MEMORY_OS_DOOR_TOKEN=token, PYTHONDONTWRITEBYTECODE="1",
               MEMORY_OS_WHISPER_MODEL=os.environ["MEMORY_OS_WHISPER_MODEL"])
    if not args.no_role:
        env.update(MEMORY_OS_TEXT_MODEL=args.model, MEMORY_OS_TEXT_ENDPOINT=args.endpoint,
                   MEMORY_OS_SPEECH_TEXT_MODEL=args.model, MEMORY_OS_SPEECH_TEXT_ENDPOINT=args.endpoint,
                   MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256="0" * 63 + "1" if args.unlisted else digest)
    if not args.no_role and not args.no_audit:
        # The same observer the host drivers use: provider-counts.json beside the run, counts only.
        bootstrap = root / "audit"
        bootstrap.mkdir()
        (bootstrap / "sitecustomize.py").write_text(
            "import os\nif os.environ.get('DATA_DIR'):\n from speech_egress_audit import install\n install()\n")
        env.update(DATA_DIR=str(root / "data"), MEMORY_OS_ALLOWED_SHA256=digest,
                   MEMORY_OS_ALLOWED_MODEL=args.model, MEMORY_OS_RESTRICT_MODEL_ACCESS="1",
                   SPEECH_ACCEPTANCE_AUDIT=str(root / "provider-counts.json"),
                   PYTHONPATH=os.pathsep.join((str(bootstrap), str(HERE))))
    with (root / "stderr").open("wb") as err:
        process = subprocess.Popen([sys.executable, "-B", "-m", "memory_os.cli", "serve", "--instance",
                                    str(instance), "--port", "0"], cwd=ROOT, env=env,
                                   stdout=subprocess.PIPE, stderr=err, text=True)
        try:
            ready = json.loads(process.stdout.readline())
            port = int(ready["url"].rsplit(":", 1)[1].split("/")[0])
            status, body = call(port, token, "POST", "/v1/notes",
                                {"path": str(source), "format": "media", "expected_sha256": digest,
                                 "wait_seconds": 0})
            started = monotonic()
            while True:
                status, body = call(port, token, "GET", f"/v1/notes/{digest}?wait_seconds=20")
                result = body
                if result.get("final") or monotonic() - started > args.timeout:
                    break
                sleep(0.5)
            item = result
            (root / "item.json").write_text(json.dumps(body, indent=1))
            note = (item.get("note") or {}).get("markdown")
            if note:
                (root / "final.md").write_text(note)
            status, feed = call(port, token, "GET", "/v1/changes?after_event=0&limit=200")
            (root / "feed.json").write_text(json.dumps(feed, indent=1))
            stages = {k: [v.get("state"), v.get("reason")] for k, v in item.get("stages", {}).items()}
            print(json.dumps({"digest": digest, "final": item.get("final"), "stages": stages,
                              "note_bytes": len(note.encode()) if note else 0,
                              "seconds": round(monotonic() - started, 1)}))
        finally:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
