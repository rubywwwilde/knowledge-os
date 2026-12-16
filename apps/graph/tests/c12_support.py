"""SPEC-104 C12 (T-151): the shared stand of its tests. A fake upstream that answers a list of scripted replies (with a delay before its status
and between its lines), a raw client that stamps every chunk it reads, a reader of what the worker read (comments, events, one `message_start`),
and a reader of the pinned dsh's rules for an in-stream `error` event (rc.5, `dsh-llm-deepseek` `providerError` and `dsh-llm` `isQuotaExceededError`
and `isContextWindowExceededError`: a fixture of those rules, not dsh itself). No network, no key."""

import json
import re
import shutil
import socket
import tempfile
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from kos_graph.harness import broker

SESSION = "11111111-2222-3333-4444-555555555555"
RUNAWAY = "RUNAWAYMARK"       # inside a cut reply's tool input: the worker must never read it
CAP = 16384


# ---- the replies the fake upstream gives

def cut_reply(cost=0.0102, tokens=CAP, last_provider=None, **more):
    """The reply recorded in T-147 (request 5 of both notes): one `bash` tool call cut in the middle of its input, `max_tokens`."""
    return {"events": [
        {"type": "message_start", "message": {"provider": "wafer", "usage": {"input_tokens": 3000}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "toolu_cut", "name": "bash", "input": {}}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": '{"command":"cat <<EOF ' + RUNAWAY}},
        {"type": "message_delta", "delta": {"stop_reason": "max_tokens"},
         "usage": {"output_tokens": tokens, "cost": cost, "opencode": {"list_cost": cost}}},
        {"type": "message_stop", **({"provider": last_provider} if last_provider else {})}], **more}


def short_reply(cost=0.0021, tokens=300, **more):
    """A short `write` call that ends `tool_use`."""
    return {"events": [
        {"type": "message_start", "message": {"provider": "wafer", "usage": {"input_tokens": 3000}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "toolu_ok", "name": "write", "input": {}}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": '{"path":"a.json","content":"{}"}'}},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"},
         "usage": {"output_tokens": tokens, "cost": cost, "opencode": {"list_cost": cost}}},
        {"type": "message_stop"}], **more}


def refusal(status, body=b"{}", **headers):
    return {"status": status, "body": body, "headers": headers}


class CutUpstream(HTTPServer):
    """Answers the n-th request with the n-th reply (the last one again past the end). A reply is `{"events": [...], "gaps": {line index: seconds},
    "status_delay": seconds, "tail": bytes after the events}` or a refusal."""

    def __init__(self, replies):
        super().__init__(("127.0.0.1", 0), CutUpstreamHandler)
        self.replies = list(replies)
        self.raw = []                       # every request body, as bytes
        self.guard = threading.Lock()

    @property
    def seen(self):
        return [json.loads(raw) for raw in self.raw]


class CutUpstreamHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        with self.server.guard:
            n = len(self.server.raw)
            self.server.raw.append(body)
        reply = self.server.replies[min(n, len(self.server.replies) - 1)]
        time.sleep(reply.get("status_delay", 0))
        status = reply.get("status", 200)
        if status != 200:
            self.send_response(status)
            for name, value in reply.get("headers", {}).items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()
            self.wfile.write(reply.get("body", b"{}"))
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for i, event in enumerate(reply["events"]):
            time.sleep(reply.get("gaps", {}).get(i, 0))
            self.wfile.write(f"event: {event['type']}\n".encode() + b"data: " + json.dumps(event).encode() + b"\n\n")
            self.wfile.flush()
        if reply.get("tail"):                # bytes after the last event: a line that breaks the broker's reading of the stream
            self.wfile.write(reply["tail"])
            self.wfile.flush()


# ---- the stand: the broker in-process on a unix socket, the fake upstream on loopback

GO = {"provider": "opencode", "upstream_pin": False, "settled_cost": ["opencode", "list_cost"], "drawn_allowance": None}     # Go's form


class CutStand:
    def __init__(self, monkeypatch, replies, *, go=False):
        self.upstream = CutUpstream(replies)
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.rows = []
        self.rows_lock = threading.Lock()

        def record(event, **fields):
            with self.rows_lock:
                self.rows.append({"event": event, **fields})
        monkeypatch.setattr(broker, "_record", record)
        self.recipient = {**broker.OPENROUTER_RECIPIENT, "scheme": "http", "host": "127.0.0.1", "port": self.upstream.server_address[1],
                          **(GO if go else {})}
        self.folder = Path(tempfile.mkdtemp(prefix="gc", dir="/tmp"))
        self.path = str(self.folder / "s.sock")
        self.server = None

    def start(self, budget=None, sampling=None):
        self.budget = budget or broker.Budget(0.29, 80)
        self.server = broker.UnixServer("k", time.monotonic() + 60, self.budget, self.path, recipient=self.recipient, session=SESSION,
                                        **({} if sampling is None else {"sampling": sampling}))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def post(self, body, *, hold_open=None):
        """The worker's request and everything it reads: a `Reply`. `hold_open` is called with the connection once the 200 is read; it may close it."""
        sock = socket.socket(socket.AF_UNIX)
        sock.settimeout(60)
        sock.connect(self.path)
        payload = json.dumps(body).encode()
        sock.sendall(b"POST /v1/messages HTTP/1.0\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(payload) + payload)
        chunks = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append((time.monotonic(), data))
            if hold_open is not None and b"\r\n\r\n" in b"".join(c for _, c in chunks):
                hold_open(sock)
                break
        sock.close()
        return Reply(chunks)

    def rows_of(self, event, **match):
        with self.rows_lock:
            return [r for r in self.rows if r["event"] == event and all(r.get(k) == v for k, v in match.items())]

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.upstream.shutdown()
        self.upstream.server_close()
        shutil.rmtree(self.folder, ignore_errors=True)


@dataclass
class Reply:
    chunks: list = field(default_factory=list)

    @property
    def raw(self):
        return b"".join(c for _, c in self.chunks)

    @property
    def head(self):
        return self.raw.partition(b"\r\n\r\n")[0].decode()

    @property
    def status(self):
        return int(self.head.split("\r\n")[0].split()[1])

    @property
    def headers(self):
        return {k.lower(): v for k, v in (line.split(": ", 1) for line in self.head.split("\r\n")[1:])}

    @property
    def body(self):
        return self.raw.partition(b"\r\n\r\n")[2]

    @property
    def lines(self):
        """The body's lines that are not comments and not the blank line that follows a comment."""
        out, comment = [], False
        for line in self.body.splitlines(keepends=True):
            if line.startswith(b":"):
                comment = True
                continue
            if comment and line == b"\n":
                comment = False
                continue
            comment = False
            out.append(line)
        return out

    @property
    def comments(self):
        return [line for line in self.body.splitlines(keepends=True) if line.startswith(b":")]

    @property
    def data(self):
        """What the worker read of the reply without its comment lines."""
        return b"".join(self.lines)

    def events(self):
        return [json.loads(line[6:]) for line in self.lines if line.startswith(b"data: ")]

    def max_gap(self):
        """The longest time between two chunks, the 200's included, to the last one."""
        stamps = [t for t, _ in self.chunks]
        return max((b - a for a, b in zip(stamps, stamps[1:])), default=0.0)


# ---- what dsh makes of what the worker read (rc.5; the cited lines of the amendment)

QUOTA = re.compile(r"\binsufficient[\s_-]+(?:quota|balance|credits?)\b|\b(?:quota|usage[\s_-]+limit)[\s_-]+(?:exceeded|exhausted|reached)\b", re.I)
CONTEXT = re.compile(r"(?:^|[^a-z0-9])context[\s_-](?:length|window)[\s_-](?:exceed(?:ed|s)?|overflow(?:ed)?|limit[\s_-]exceeded)(?:$|[^a-z0-9])", re.I)


def dsh_reads(reply: Reply) -> dict:
    """`{"code": the failure's code or None, "message_starts": n, "comments": n}`: comment lines are ignored (they only pulse the watchdog), an
    `error` event fails the request with the code its type and text give, a second `message_start` is `MALFORMED_RESPONSE`."""
    starts, code = 0, None
    for block in reply.body.split(b"\n\n"):
        lines = [line for line in block.decode().split("\n") if line and not line.startswith(":")]
        if not lines:
            continue
        name = next((line[7:] for line in lines if line.startswith("event: ")), None)
        data = next((line[6:] for line in lines if line.startswith("data: ")), None)
        if data is None:
            continue
        event = json.loads(data)
        if name is not None and name != event["type"]:
            return {"code": "MALFORMED_RESPONSE", "message_starts": starts, "comments": len(reply.comments)}
        if event["type"] == "message_start":
            starts += 1
            if starts > 1:
                return {"code": "MALFORMED_RESPONSE", "message_starts": starts, "comments": len(reply.comments)}
        if event["type"] == "error":
            error = event.get("error", {})
            kind, message = error.get("type", ""), error.get("message", "")
            detail = f"{kind}  {message}"
            if kind in ("authentication_error", "permission_error"):
                code = "AUTH"
            elif QUOTA.search(detail):
                code = "QUOTA"
            elif kind == "rate_limit_error":
                code = "RATE_LIMIT"
            elif CONTEXT.search(detail):
                code = "CONTEXT_WINDOW_EXCEEDED"
            elif kind == "invalid_request_error":
                code = "INVALID_REQUEST"
            elif kind in ("api_error", "overloaded_error"):
                code = "SERVER"
            else:
                code = "SERVER"
            break
    return {"code": code, "message_starts": starts, "comments": len(reply.comments)}


def error_event(reply: Reply):
    """The one `error` event the worker read, as `(event line name, type, message)`, else None."""
    for block in reply.body.split(b"\n\n"):
        lines = [line for line in block.decode().split("\n") if line and not line.startswith(":")]
        data = next((line[6:] for line in lines if line.startswith("data: ")), None)
        if data and json.loads(data).get("type") == "error":
            event = json.loads(data)
            return next((line[7:] for line in lines if line.startswith("event: ")), None), event["error"]["type"], event["error"]["message"]
    return None


# ---- the worker's requests

TOOLS = [{"name": "bash", "input_schema": {"type": "object"}}, {"name": "write", "input_schema": {"type": "object"}}]


def turn_request(n=1, **more):
    """A request whose conversation ends with one tool turn (so the row carries `tool`, `calls` and `sig`)."""
    messages = [{"role": "user", "content": f"go {n}"},
                {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{n}", "name": "bash", "input": {"command": f"ls {n}"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{n}", "content": "ok"}]}]
    return {"model": broker.MODEL, "max_tokens": 5000, "messages": messages, "tools": TOOLS, **more}


# ---- a recorded stream that is not cut, and what the broker at `5e231a3` relayed of it (tests/fixtures/c12-noncut-stream.json)

def noncut_reply(gaps=None):
    return {"events": [
        {"type": "message_start", "message": {"provider": "wafer", "usage": {"input_tokens": 3000, "cache_read_input_tokens": None, "cost": None}}},
        {"type": "ping"},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Reading the note."}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "bash", "input": {}}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"command":"cat note/SOURCE.md"}'}},
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 83, "cost": 0.0011, "extra": None}},
        {"type": "message_stop"}], "gaps": gaps or {}}
