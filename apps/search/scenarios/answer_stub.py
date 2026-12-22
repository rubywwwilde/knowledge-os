"""The test stand's stub provider (SPEC-105, "The test stand's stub", Amendment 1 second part): the answer's, the check's, the
embedding and the rerank calls of the search child, answered from a script and recorded, on a loopback port a shell names.

Run from `apps/search` with `uv run --locked python -B scenarios/answer_stub.py --port PORT --script SCRIPT.json [--record FILE]`.

Test-only and invented-data only: it answers with what its script says and with invented vectors and scores, never forwards a
request, binds `127.0.0.1` only and reads no file but its script. Standard library only, plus `tests/stub.py`, loaded by its
path for the shapes and defaults it answers with (`default_vector`, `default_score`, `default_chat`, `default_check`,
`is_check`, `is_route`, `is_select`, `default_route`), so the stand's stub and the tests' stub answer alike.

Once listening it prints one JSON line on stdout, `{"url": "http://127.0.0.1:PORT", "pid": N}`, and serves until SIGTERM or SIGINT
(exit 0). It refuses to start with exit 2 and one stderr line `STUB_REFUSED reason=<reason>` (`port_invalid`, `port_in_use`,
`script_unreadable`, `script_malformed`, `record_unwritable`: the `--record` file cannot be opened for appending). One stderr line
per request, `STUB_REQUEST seq=N kind=<embed|rerank|answer|check|route|select> status=<status> step=<index>` (`step=-` when the kind's list is
absent or empty), and nothing of a body.

The script is a JSON object with the optional lists `answer`, `check`, `embed`, `rerank` and, since SPEC-106, `route` (the
question router's calls; `content` is the one word it answers, a string) and `select` (the rerank calls that select graph facts;
`scores` is the list of scores by document position, absent the defaults). A step has `status` (integer
100-599, default 200; another than 200 answers `{"error":"x"}`), `retry_after` (integer 0-3600, the `Retry-After` header of a
status other than 200), `delay` (seconds, 0-120, waited before answering), `wrong` (`"content"`: a 200 whose message content is
not JSON; `"body"`: a 200 whose HTTP body is not JSON; for `embed` and `rerank`, which have no message, `"content"` is `"body"`),
`content` (`answer` and `check`: the model's JSON; `route`: a string; absent, the defaults of `tests/stub.py`) and `cost` (a number >= 0, or
null for a usage without cost; absent: 0.0008 for an answer, 0.0004 for a check, 4.8e-07 for embed and rerank). Each list is
consumed one step per request of its kind, in order; when one step is left it serves every later request of that kind. An absent
or empty list serves the defaults (its records carry `step: null`). A request whose `Content-Length` is not a non-negative
integer is answered `400 {"error":"x"}`, recorded with `body: null`, and the server goes on; a request with no body, or a body that
is not JSON, is recorded with `body: null`.

Two routes serve the stand, which the child never calls: `POST /__stub/script` (a script as its body) replaces the script and
restarts every list (`200 {"ok": true}`; a malformed one is `400` and the old script stays); `GET /__stub/requests` answers
`{"count": N, "requests": [...]}`, each record `{"seq", "kind", "path", "headers", "authOk", "body", "step", "status"}`, the
headers with lower-case names and without `authorization`. A request is recorded when it arrives (its step and status are known
then), so a request the stub still delays is already counted. With `--record` each record is also appended to that file as one
JSON line (the file is set to mode 600 at start, whether the stub creates it or it exists).
"""

from __future__ import annotations

import argparse
import errno
import importlib.util
import inspect
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LISTS = ("answer", "check", "embed", "rerank", "route", "select")
STEP_KEYS = frozenset({"status", "retry_after", "delay", "wrong", "content", "cost", "scores"})
DEFAULT_COST = {"answer": 0.0008, "check": 0.0004, "embed": 4.8e-07, "rerank": 4.8e-07, "route": 0.0001, "select": 4.8e-07}


class Refused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def load_defaults():
    path = Path(__file__).resolve().parents[1] / "tests" / "stub.py"
    spec = importlib.util.spec_from_file_location("kos_search_stub_defaults", path)
    if spec is None or spec.loader is None:
        raise Refused("script_unreadable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_step(name: str, step) -> dict:
    if not isinstance(step, dict) or not set(step) <= STEP_KEYS:
        raise Refused("script_malformed")
    status = step.get("status", 200)
    if not isinstance(status, int) or isinstance(status, bool) or not 100 <= status <= 599:
        raise Refused("script_malformed")
    if "retry_after" in step and (not isinstance(step["retry_after"], int) or isinstance(step["retry_after"], bool)
                                  or not 0 <= step["retry_after"] <= 3600):
        raise Refused("script_malformed")
    if "delay" in step and (not is_number(step["delay"]) or not 0 <= step["delay"] <= 120):
        raise Refused("script_malformed")
    if "wrong" in step and step["wrong"] not in ("content", "body"):
        raise Refused("script_malformed")
    if "content" in step and (name not in ("answer", "check", "route")
                              or not isinstance(step["content"], str if name == "route" else dict)):
        raise Refused("script_malformed")
    if "scores" in step and (name != "select" or not isinstance(step["scores"], list) or not all(is_number(x) for x in step["scores"])):
        raise Refused("script_malformed")
    if "cost" in step and step["cost"] is not None and (not is_number(step["cost"]) or step["cost"] < 0):
        raise Refused("script_malformed")
    return step


def validate_script(data) -> dict[str, list[dict]]:
    if not isinstance(data, dict) or not set(data) <= set(LISTS):
        raise Refused("script_malformed")
    out: dict[str, list[dict]] = {}
    for name in LISTS:
        steps = data.get(name, [])
        if not isinstance(steps, list):
            raise Refused("script_malformed")
        out[name] = [validate_step(name, step) for step in steps]
    return out


def read_script(path: str) -> dict[str, list[dict]]:
    try:
        raw = Path(path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refused("script_unreadable") from None
    try:
        return validate_script(json.loads(raw))
    except ValueError:
        raise Refused("script_malformed") from None


def parse_port(text: str | None) -> int:
    if text is None or not (text.isascii() and text.isdigit()):
        raise Refused("port_invalid")
    port = int(text)
    if not 1024 <= port <= 65535:
        raise Refused("port_invalid")
    return port


class Stand:
    """The script, the counters of its lists and the records, behind one lock."""

    def __init__(self, script: dict, record_path: str | None, defaults) -> None:
        self.lock = threading.Lock()
        self.script, self.used = script, {name: 0 for name in LISTS}
        self.records: list[dict] = []
        self.defaults = defaults
        self.key = inspect.signature(defaults.Stub).parameters["key"].default
        self.record_fd = None
        if record_path:
            try:
                self.record_fd = os.open(record_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                os.fchmod(self.record_fd, 0o600)
            except OSError:
                raise Refused("record_unwritable") from None

    def replace(self, script: dict) -> None:
        with self.lock:
            self.script, self.used = script, {name: 0 for name in LISTS}

    def take(self, kind: str) -> tuple[dict, int | None]:
        steps = self.script[kind]
        index = min(self.used[kind], len(steps) - 1) if steps else None
        self.used[kind] += 1
        return (steps[index] if steps else {}), index

    def record(self, kind: str, path: str, headers, body, step: int | None, status: int) -> int:
        entry = {"seq": len(self.records) + 1, "kind": kind, "path": path,
                 "headers": {k.lower(): v for k, v in headers if k.lower() != "authorization"},
                 "authOk": dict((k.lower(), v) for k, v in headers).get("authorization") == f"Bearer {self.key}",
                 "body": body, "step": step, "status": status}
        self.records.append(entry)
        if self.record_fd is not None:
            os.write(self.record_fd, (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
        sys.stderr.write(f"STUB_REQUEST seq={entry['seq']} kind={kind} status={status} step={'-' if step is None else step}\n")
        sys.stderr.flush()
        return entry["seq"]


def make_handler(stand: Stand):
    defaults = stand.defaults

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args) -> None:
            return

        def send(self, status: int, data: bytes, content_type: str = "application/json", extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def reply(self, status: int, payload) -> None:
            self.send(status, json.dumps(payload).encode("utf-8"))

        def body(self):
            raw = self.rfile.read(self.length) if self.length else b""
            try:
                return json.loads(raw) if raw else None
            except ValueError:
                return None

        def do_GET(self) -> None:
            if self.path != "/__stub/requests":
                return self.reply(404, {"error": "x"})
            with stand.lock:
                records = list(stand.records)
            self.reply(200, {"count": len(records), "requests": records})

        def do_POST(self) -> None:
            try:
                self.serve()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def kind_of(self, parsed: dict) -> str | None:
            path = self.path.split("?", 1)[0]
            if path.endswith("/embeddings"):
                return "embed"
            if path.endswith("/rerank"):
                return "select" if defaults.is_select(parsed) else "rerank"
            if path.endswith("/chat/completions"):
                return "check" if defaults.is_check(parsed) else "route" if defaults.is_route(parsed) else "answer"
            return None

        def serve(self) -> None:
            text = self.headers.get("Content-Length", "0") or "0"
            if not (text.isascii() and text.isdigit()):
                self.close_connection = True
                kind = self.kind_of({})
                if kind is not None:
                    with stand.lock:
                        stand.record(kind, self.path, list(self.headers.items()), None, None, 400)
                return self.send(400, b'{"error":"x"}', extra={"Connection": "close"})
            self.length = int(text)
            body = self.body()
            if self.path == "/__stub/script":
                try:
                    stand.replace(validate_script(body))
                except Refused:
                    return self.reply(400, {"ok": False, "error": "script_malformed"})
                return self.reply(200, {"ok": True})
            parsed = body if isinstance(body, dict) else {}
            kind = self.kind_of(parsed)
            if kind is None:
                return self.reply(404, {"error": "x"})
            with stand.lock:
                step, index = stand.take(kind)
                status = step.get("status", 200)
                stand.record(kind, self.path, list(self.headers.items()), body, index, status)
            if step.get("delay"):
                time.sleep(step["delay"])
            if status != 200:
                extra = {"Retry-After": str(step["retry_after"])} if step.get("retry_after") is not None else None
                return self.send(status, b'{"error":"x"}', extra=extra)
            wrong = step.get("wrong")
            if wrong == "body" or (wrong == "content" and kind in ("embed", "rerank")):
                return self.send(200, b"this is not json", "text/plain")
            cost = step["cost"] if "cost" in step else DEFAULT_COST[kind]
            try:
                payload = self.payload(kind, parsed, step, wrong, cost)
            except (KeyError, IndexError, TypeError, ValueError, AttributeError):
                return self.reply(400, {"error": "x"})
            self.reply(200, payload)

        def payload(self, kind: str, body: dict, step: dict, wrong: str | None, cost) -> dict:
            if kind in ("answer", "check", "route"):
                if wrong == "content":
                    content = "this is not json"
                else:
                    fallback = {"answer": defaults.default_chat, "check": defaults.default_check, "route": defaults.default_route}[kind]
                    content = step["content"] if "content" in step else fallback(body)
                    content = content if isinstance(content, str) else json.dumps(content)
                usage = {"prompt_tokens": 120, "completion_tokens": 40}
                if cost is not None:
                    usage["cost"] = cost
                return {"choices": [{"message": {"role": "assistant", "content": content}}], "provider": "Stub_Up", "usage": usage}
            usage_extra = {} if cost is None else {"cost": cost}
            if kind == "embed":
                texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
                dims = body.get("dimensions") or defaults.DIMS
                rows = [{"index": k, "embedding": defaults.default_vector(text, dims)} for k, text in enumerate(texts)]
                return {"data": rows, "provider": "Stub_Up", "usage": {"prompt_tokens": 5 * len(texts), **usage_extra}}
            scores = step.get("scores")
            rows = [{"index": k, "relevance_score": (scores[k] if scores and k < len(scores) else
                                                     defaults.default_score(body["query"], doc))} for k, doc in enumerate(body["documents"])]
            rows.sort(key=lambda row: -row["relevance_score"])
            return {"results": rows, "provider": "Stub_Up", "usage": {"total_tokens": 9, **usage_extra}}

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The test stand's stub provider (SPEC-105).", exit_on_error=False)
    parser.add_argument("--port")
    parser.add_argument("--script")
    parser.add_argument("--record")
    try:
        args, extra = parser.parse_known_args(argv)
        if extra:
            raise Refused("script_malformed")
        port = parse_port(args.port)
        if not args.script:
            raise Refused("script_unreadable")
        script = read_script(args.script)
        defaults = load_defaults()
        stand = Stand(script, args.record, defaults)
        try:
            server = Server(("127.0.0.1", port), make_handler(stand))
        except OSError as error:
            raise Refused("port_in_use" if error.errno == errno.EADDRINUSE else "port_invalid") from None
    except (Refused, argparse.ArgumentError, OSError) as error:
        reason = error.reason if isinstance(error, Refused) else ("script_unreadable" if isinstance(error, OSError) else "port_invalid")
        sys.stderr.write(f"STUB_REFUSED reason={reason}\n")
        return 2

    def stop(*_args) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if os.environ.get("KOS_SEARCH_EXIT_WITH_HOST") == "1":
        # As for the search child: the starter keeps a pipe on this stdin and never writes to it; its end (even by SIGKILL of the
        # starter) means the starter is gone, and the stub stops like SIGTERM. Without the variable nothing is read.
        def watch_starter() -> None:
            try:
                descriptor = sys.stdin.fileno()
                while os.read(descriptor, 4096):
                    pass
            except (OSError, ValueError, AttributeError):
                pass
            stop()

        threading.Thread(target=watch_starter, name="starter-watch", daemon=True).start()
    sys.stdout.write(json.dumps({"url": f"http://127.0.0.1:{server.server_address[1]}", "pid": os.getpid()}) + "\n")
    sys.stdout.flush()
    server.serve_forever()
    server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
