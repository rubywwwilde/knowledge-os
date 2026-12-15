"""A loopback Chat Completions process that records a real model's answers and replays them.

Acceptance tooling, built to the text of SPEC-013 ("Proving 'unchanged'"). The service reaches it through its
ordinary endpoint settings (MEMORY_OS_PAGE_ENDPOINT, and the Harness base URL, all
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
        A streamed request (`"stream": true`, SPEC-072) is forwarded as a stream and the upstream's events go to the
        caller as they arrive, so the caller judges the answer by its progress as it would the real provider. One line
        is recorded once the upstream's finish reason has arrived, holding the assembled completion (`id`, `created`,
        `model`, `choices[0].message` with the joined content and any refusal, and the finish reason), whether or not
        the caller reads on. Nothing is recorded for a stream the caller abandons before the finish reason, that ends
        with none, or that sends an error event: it is counted in the counts file (`abandoned`, `upstream_incomplete`),
        the upstream is no longer read, and, with `--partial PATH`, one analysis line goes to that separate file (the
        digest, `partial: true`, the number of the attempt, how it ended, the content and reasoning received and, for an
        error event, its status, code and the fixed reason `upstream_error_event`, never the provider's text). Replay
        never reads the partial file. A reply that is not 200, or a 200 that is not an event stream, is passed through
        and recorded as before. The finish reason can still be recorded after the caller has gone, in the short window
        before a write to it fails; the run and its replay stay in step, since the service had the answer.
replay  Answers the n-th request with a digest from that digest's n-th recorded occurrence: same status, same
        body. A digest or occurrence not in the recording gets HTTP 503 and is counted. A changed request
        therefore shows up as a failure, never as a silent new answer.

A request that asks to stream (`"stream": true`, SPEC-072) is hashed without that key, so recordings made before the
key still match, is forwarded without it, and is answered as an event stream of the recorded completion.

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
import queue
import re
import select
import socket
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from urllib.parse import urlsplit

from sse_completion import reply, strip_stream

LINE_KEYS = ("request_sha256", "occurrence", "status", "body")
CODE = re.compile(r"[A-Za-z0-9_.-]{1,60}")  # an error event's code is kept only when it is a code, never a message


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
                 append=False, partial=None):
        self.mode, self.recording, self.upstream = mode, Path(recording), upstream
        self.partial = Path(partial) if partial else None
        self.abandoned = self.upstream_incomplete = 0
        self.partials = {}  # digest -> number of partial lines written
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
            row.update(recorded=self.served, upstream_errors=self.upstream_errors, abandoned=self.abandoned,
                       upstream_incomplete=self.upstream_incomplete)
        pending = self.counts.with_suffix(self.counts.suffix + ".tmp")
        pending.write_text(json.dumps(row))
        pending.replace(self.counts)

    def record_line(self, digest, status, body):
        """One recording line for a request: its digest, its occurrence (counted only here), status and body."""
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

    def record_partial(self, digest, ended, content, reasoning, error=None):
        """Count a stream that was not recorded and, with `--partial`, keep what arrived for analysis: the digest, the
        kind of end, the content and reasoning received and, for an error event, its status, code and a fixed reason
        (never the provider's text). No key, request body, header, address or time."""
        with self.lock:
            self.requests += 1
            if ended == "abandoned":
                self.abandoned += 1
            else:
                self.upstream_incomplete += 1
            attempt = self.partials[digest] = self.partials.get(digest, 0) + 1
            if self.partial is not None:
                row = {"request_sha256": digest, "partial": True, "attempt": attempt, "ended": ended, "status": 200,
                       "content": content, "reasoning": reasoning, "content_chars": len(content),
                       "reasoning_chars": len(reasoning), **({"error": error} if error is not None else {})}
                self.partial.parent.mkdir(parents=True, exist_ok=True)
                with self.partial.open("a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            self.write_counts()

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


def _closed(sock):
    """True when the peer has closed its end (a readable socket that reads nothing)."""
    try:
        readable, _, _ = select.select([sock], [], [], 0)
        return bool(readable) and sock.recv(1, socket.MSG_PEEK) == b""
    except OSError:
        return True


def _upstream_lines(response, lines):
    """Read the upstream's body into `lines` as it arrives; `None` marks its end."""
    try:
        while True:
            line = response.readline()
            if not line:
                break
            lines.put(line)
    except (OSError, http.client.HTTPException, ValueError):
        pass
    lines.put(None)


def record_stream(tool, handler, original, stripped):
    """Record mode for a streamed request: pass the upstream's events through as they arrive and record the assembled
    completion once its finish reason has come (SPEC-077). A stream that is abandoned by the client, ends with no
    finish reason or sends an error event is not recorded: it is counted and, with `--partial`, written there."""
    digest = digest_of(stripped)
    target = urlsplit(tool.upstream)
    client = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
    connection = client(target.hostname, target.port, timeout=tool.timeout)
    headers = {"Content-Type": "application/json"}
    key = os.environ.get(tool.key_env)
    if key:
        headers["Authorization"] = "Bearer " + key
    try:
        connection.request("POST", target.path.rstrip("/") + "/chat/completions", original, headers)
        response = connection.getresponse()
    except (OSError, http.client.HTTPException):
        connection.close()
        with tool.lock:
            tool.requests += 1
            tool.upstream_errors += 1
            tool.write_counts()
        payload = b'{"error":"upstream_unreachable"}'
        handler.send_response(502)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(payload)))
        handler.end_headers()
        handler.wfile.write(payload)
        return
    declared = (response.getheader("Content-Type") or "").lower()
    if response.status != 200 or "text/event-stream" not in declared:
        # A JSON reply, not events (a status such as 429, or a 200 completion from a provider that ignored `stream`):
        # passed through and recorded as the non-streamed path does, and counted as neither abandoned nor incomplete.
        body = response.read()
        connection.close()
        text = body.decode("utf-8", "replace")
        try:
            recorded_body = json.loads(text)
        except ValueError:
            recorded_body = text
        tool.record_line(digest, response.status, recorded_body)
        handler.send_response(response.status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)
        return
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.end_headers()
    lines = queue.Queue()
    Thread(target=_upstream_lines, args=(response, lines), daemon=True).start()
    meta, content, reasoning, refusal = {}, [], [], []
    finish, ended, error = None, None, None
    recorded = False
    while True:
        try:
            line = lines.get(timeout=0.2)
        except queue.Empty:
            if _closed(handler.connection):
                ended = "abandoned"
                break
            continue
        if line is None:
            ended = None if recorded else "no_finish"
            break
        # What arrived counts as received before it is passed on (T-158): a line the client can no longer take still
        # goes into the partial line's content and reasoning. Only a finish the client was given is recorded.
        chunk = None
        text = line.strip()
        if not recorded and text.startswith(b"data:") and text[5:].strip() != b"[DONE]":
            try:
                chunk = json.loads(text[5:])
            except ValueError:
                pass
        choice = {}
        if isinstance(chunk, dict) and "error" not in chunk:
            for name in ("id", "created", "model"):
                if name in chunk:
                    meta.setdefault(name, chunk[name])
            choices = chunk.get("choices") or [{}]
            choice = choices[0] if isinstance(choices[0], dict) else {}
            delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
            if isinstance(delta.get("content"), str):
                content.append(delta["content"])
            for name in ("reasoning", "reasoning_content"):
                if isinstance(delta.get(name), str):
                    reasoning.append(delta[name])
            if isinstance(delta.get("refusal"), str):
                refusal.append(delta["refusal"])
        try:
            handler.wfile.write(line)
            handler.wfile.flush()
        except OSError:
            if not recorded:
                ended = "abandoned"
            break
        if not isinstance(chunk, dict):
            continue
        if "error" in chunk:
            ended, err = "error_event", chunk["error"] if isinstance(chunk["error"], dict) else {}
            code = err.get("code")
            code = str(code) if isinstance(code, (str, int)) and CODE.fullmatch(str(code)) else None
            error = {"status": response.status, "code": code, "reason": "upstream_error_event"}
            break
        if choice.get("finish_reason") is not None:
            finish = choice["finish_reason"]
            message = {"role": "assistant", "content": "".join(content)}
            if refusal:
                message["refusal"] = "".join(refusal)
            tool.record_line(digest, 200, {**meta, "choices": [{"index": 0, "message": message,
                                                               "finish_reason": finish}]})
            recorded = True  # the service may read on to the usage chunk and `[DONE]`, or close now
    try:  # stops reading the upstream at once, whatever the reader thread holds (the response owns the socket)
        (connection.sock or response.fp.raw._sock).shutdown(socket.SHUT_RDWR)
    except (OSError, AttributeError):
        pass
    connection.close()
    if recorded:
        return
    tool.record_partial(digest, ended or "no_finish", "".join(content), "".join(reasoning), error)


def handler_of(tool):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *ignored):
            pass

        def do_POST(self):
            # The `stream` key is not part of a recording's digest; a streamed request is answered with the stream
            # of the recorded completion (SPEC-072).
            original = self.rfile.read(int(self.headers["Content-Length"]))
            raw, streamed = strip_stream(original)
            if streamed and tool.mode == "record":
                record_stream(tool, self, original, raw)
                return
            status, payload = tool.handle(raw)
            content_type, payload = reply(streamed, status, payload)
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return Handler


def serve(tool, port=0):
    Handler = handler_of(tool)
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
    record.add_argument("--partial", help="a file for the abandoned or incomplete streams (analysis only; replay never reads it)")
    replay = commands.add_parser("replay", parents=[common])
    replay.add_argument("recording")
    args = parser.parse_args(argv)
    tool = Tool(args.mode, args.recording, getattr(args, "upstream", None), args.key_env, args.counts, args.timeout,
                getattr(args, "append", False), getattr(args, "partial", None))
    serve(tool, args.port)


if __name__ == "__main__":
    sys.exit(main())
