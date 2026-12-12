"""A loopback Chat Completions server that shows what a request carried, never what it said (SPEC-064).

Acceptance tooling for the models file: it tells which key reached which provider and which extra request
parameters reached the body. It answers 503, or, when started with a recording made by `replay_provider.py`, replays
it (the same status and body for the n-th request with the same body digest). Use it on invented material only.

    python scenarios/recording_provider_stub.py [--recording FILE] [--log FILE] [--port N]

Stdout: one JSON line `{"base_url": ...}`. Stop it with SIGTERM. For each request one JSON line is appended to
`--log` (and kept in `records` when used in a process): `path`, `model`, `keys` (the sorted top-level keys of the
body), `extra` (the canonical JSON of each body key outside `model`, `messages` and `response_format`), and
`authorization_sha256` (the SHA-256 of the whole `Authorization` header value, or `none`), and `headers` (each request header's
lower-cased name with the SHA-256 of its value). Never a header value,
the messages or any text of the request. Stub keys are invented strings.
"""
import argparse
import hashlib
import json
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay_provider import body_bytes, digest_of, read_recording  # noqa: E402

CORE = ("model", "messages", "response_format")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def authorization_digest(header):
    return hashlib.sha256(header.encode()).hexdigest() if header else "none"


class RecordingProvider:
    """`RecordingProvider(recording=None, log=None).start()`; `.base_url`, `.records`, `.stop()`."""

    def __init__(self, recording=None, log=None, port=0):
        self.table = read_recording(recording) if recording else {}
        self.log = Path(log) if log else None
        self.records = []
        self.seen = {}
        self.lock = threading.Lock()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = {}
                record = {"path": self.path, "model": body.get("model") if isinstance(body, dict) else None,
                          "keys": sorted(body) if isinstance(body, dict) else [],
                          "extra": {key: canonical(value) for key, value in sorted(body.items())
                                    if key not in CORE} if isinstance(body, dict) else {},
                          "authorization_sha256": authorization_digest(self.headers.get("Authorization")),
                          # each request header's name and the SHA-256 of its value, never a value (SPEC-064, sixth amendment)
                          "headers": [[name.lower(), hashlib.sha256(value.encode()).hexdigest()]
                                      for name, value in self.headers.items()]}
                digest = digest_of(raw)
                with provider.lock:
                    provider.records.append(record)
                    provider.seen[digest] = provider.seen.get(digest, 0) + 1
                    answer = provider.table.get((digest, provider.seen[digest]))
                    if provider.log is not None:
                        with provider.log.open("a") as stream:
                            stream.write(json.dumps(record) + "\n")
                status, data = (answer[0], body_bytes(answer[1])) if answer else (503, b"{}")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.base_url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--recording")
    parser.add_argument("--log")
    parser.add_argument("--port", type=int, default=0)
    arguments = parser.parse_args(argv)
    provider = RecordingProvider(arguments.recording, arguments.log, arguments.port).start()
    print(json.dumps({"base_url": provider.base_url}), flush=True)
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    stopped.wait()
    provider.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
