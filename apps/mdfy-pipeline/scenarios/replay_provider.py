"""A loopback Chat Completions process that records a real model's answers and replays them.

Acceptance tooling, built to the text of SPEC-013 ("Proving 'unchanged'"). The service reaches it through its
ordinary endpoint settings (MEMORY_OS_TEXT_ENDPOINT, MEMORY_OS_PAGE_ENDPOINT, MEMORY_OS_SPEECH_TEXT_ENDPOINT, all
set to the printed `base_url`); the service has no switch for it. Use it on fictional fixtures only.

    python scenarios/replay_provider.py record UPSTREAM_BASE_URL RECORDING [--counts FILE] [--append]
    python scenarios/replay_provider.py replay RECORDING [--counts FILE]

Stdout: one JSON line `{"mode": ..., "base_url": ...}`. Stop it with SIGTERM.

record  Forwards each request unchanged to UPSTREAM, with the key from the environment variable named by
        `--key-env` (default OPENAI_API_KEY), and appends one JSON line to RECORDING with exactly
        `request_sha256` (SHA-256 of the exact request body bytes), `occurrence` (1-based count of earlier
        requests with that digest, plus one), `status` (the upstream's HTTP status) and `body` (its complete
        response body, `id`, `created` and `finish_reason` as received). Never request bodies, headers, the key,
        the upstream address or any time of its own. An upstream that cannot be reached is answered 502 and
        recorded as nothing. A non-empty RECORDING is refused unless `--append` (a second capture would repeat
        occurrence numbers).
replay  Answers the n-th request with a digest from that digest's n-th recorded occurrence: same status, same
        body. A digest or occurrence not in the recording gets HTTP 503 and is counted. A changed request
        therefore shows up as a failure, never as a silent new answer.

The same model name must be configured in record and replay: the request body holds only `model`, `messages`
and `response_format`, so a different model name is a different digest.

`--counts FILE` is rewritten after every request with counts and digests only: mode, requests, served or
recorded, unknown, and the (digest, occurrence) pairs that were not in the recording. Recordings belong under
tests/fixtures/replay/, one file per fixture and role setup, and hold model output about fictional fixtures.
"""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import urlsplit

LINE_KEYS = ("request_sha256", "occurrence", "status", "body")


def digest_of(raw):
    return hashlib.sha256(raw).hexdigest()


def body_bytes(body):
    return body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode()


def read_recording(path):
    """{(digest, occurrence): (status, body)}; refuses any line that is not exactly the four keys."""
    table = {}
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        row = json.loads(line)
        if tuple(row) != LINE_KEYS:
            raise ValueError(f"recording line {number} does not hold exactly {LINE_KEYS}")
        key = (row["request_sha256"], row["occurrence"])
        if key in table:
            raise ValueError(f"recording line {number} repeats {key[1]} of a digest")
        table[key] = (row["status"], row["body"])
    return table


class Tool:
    def __init__(self, mode, recording, upstream=None, key_env="OPENAI_API_KEY", counts=None, timeout=300,
                 append=False):
        self.mode, self.recording, self.upstream = mode, Path(recording), upstream
        self.key_env, self.counts, self.timeout = key_env, Path(counts) if counts else None, timeout
        self.lock = Lock()
        self.seen = {}
        self.requests = self.served = self.unknown = self.upstream_errors = 0
        self.missing = []
        if mode == "replay":
            self.table = read_recording(self.recording)
        else:
            self.table = {}
            if self.recording.exists() and self.recording.stat().st_size:
                if not append:
                    raise SystemExit("the recording exists and is not empty; use --append or a new file")
                for digest, occurrence in read_recording(self.recording):
                    self.seen[digest] = max(self.seen.get(digest, 0), occurrence)
            self.recording.parent.mkdir(parents=True, exist_ok=True)

    def write_counts(self):
        if not self.counts:
            return
        row = {"mode": self.mode, "requests": self.requests}
        if self.mode == "replay":
            row.update(served=self.served, unknown=self.unknown,
                       unknown_requests=[{"request_sha256": d, "occurrence": n} for d, n in self.missing])
        else:
            row.update(recorded=self.served, upstream_errors=self.upstream_errors)
        pending = self.counts.with_suffix(self.counts.suffix + ".tmp")
        pending.write_text(json.dumps(row))
        pending.replace(self.counts)

    def forward(self, raw):
        target = urlsplit(self.upstream)
        client = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        connection = client(target.hostname, target.port, timeout=self.timeout)
        headers = {"Content-Type": "application/json"}
        key = os.environ.get(self.key_env)
        if key:
            headers["Authorization"] = "Bearer " + key
        try:
            connection.request("POST", target.path.rstrip("/") + "/chat/completions", raw, headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def handle(self, raw):
        digest = digest_of(raw)
        if self.mode == "record":
            try:
                status, answer = self.forward(raw)
            except (OSError, http.client.HTTPException):
                with self.lock:
                    self.requests += 1
                    self.upstream_errors += 1
                    self.write_counts()
                return 502, b'{"error":"upstream_unreachable"}'
            text = answer.decode("utf-8", "replace")
            try:
                body = json.loads(text)
            except ValueError:
                body = text
            with self.lock:
                self.requests += 1
                occurrence = self.seen[digest] = self.seen.get(digest, 0) + 1
                line = json.dumps({"request_sha256": digest, "occurrence": occurrence, "status": status,
                                   "body": body}, ensure_ascii=False)
                with self.recording.open("a") as f:
                    f.write(line + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                self.served += 1
                self.write_counts()
            return status, answer
        with self.lock:
            self.requests += 1
            occurrence = self.seen[digest] = self.seen.get(digest, 0) + 1
            found = self.table.get((digest, occurrence))
            if found is None:
                self.unknown += 1
                self.missing.append((digest, occurrence))
            else:
                self.served += 1
            self.write_counts()
        if found is None:
            return 503, b'{"error":"not_recorded"}'
        return found[0], body_bytes(found[1])


def serve(tool, port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *ignored):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            status, payload = tool.handle(raw)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        tool.write_counts()
        print(json.dumps({"mode": tool.mode, "base_url": f"http://127.0.0.1:{server.server_port}/v1"}), flush=True)
        server.serve_forever()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--port", type=int, default=0)
    common.add_argument("--counts")
    common.add_argument("--key-env", default="OPENAI_API_KEY")
    common.add_argument("--timeout", type=float, default=300)
    commands = parser.add_subparsers(dest="mode", required=True)
    record = commands.add_parser("record", parents=[common])
    record.add_argument("upstream")
    record.add_argument("recording")
    record.add_argument("--append", action="store_true")
    replay = commands.add_parser("replay", parents=[common])
    replay.add_argument("recording")
    args = parser.parse_args(argv)
    tool = Tool(args.mode, args.recording, getattr(args, "upstream", None), args.key_env, args.counts, args.timeout,
                getattr(args, "append", False))
    serve(tool, args.port)


if __name__ == "__main__":
    sys.exit(main())
