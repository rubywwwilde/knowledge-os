"""A stub broker for the sealed-worker checks (SPEC-089 "The `workflow` check"): no network, no provider, no key.

It is mounted in the broker's place (`/carrier.py generation`), listens on the same socket and speaks the same event lines, and answers the
worker's model requests from a script handed over on standard input, in order: each entry is `{"text": "..."}` or
`{"tool_use": {"name": "...", "input": {...}}}`. A request past the script is answered with HTTP 500.
"""

import http.server
import json
import os
import socket
import socketserver
import sys
import threading
import time

SOCKET = "/broker/generation.sock"
MODEL = "deepseek/deepseek-v4.1-flash"


def _record(event, **fields):
    print(json.dumps({"event": event, **fields}, separators=(",", ":")), flush=True)


def _sse(name, data):
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


def _turn(entry, number):
    events = [_sse("message_start", {"type": "message_start", "message": {
        "id": f"msg_stub{number}", "type": "message", "role": "assistant", "model": MODEL, "content": [],
        "usage": {"input_tokens": 10, "output_tokens": 0}}})]
    if "tool_use" in entry:
        use = entry["tool_use"]
        events.append(_sse("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {
            "type": "tool_use", "id": f"toolu_stub{number}", "name": use["name"], "input": {}}}))
        events.append(_sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {
            "type": "input_json_delta", "partial_json": json.dumps(use["input"])}}))
        stop = "tool_use"
    else:
        events.append(_sse("content_block_start", {"type": "content_block_start", "index": 0,
                                                    "content_block": {"type": "text", "text": ""}}))
        events.append(_sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {
            "type": "text_delta", "text": entry["text"]}}))
        stop = "end_turn"
    events.append(_sse("content_block_stop", {"type": "content_block_stop", "index": 0}))
    events.append(_sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 5}}))
    events.append(_sse("message_stop", {"type": "message_stop"}))
    return b"".join(events)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(size)
        with self.server.lock:
            if self.server.closed:
                return
            number = self.server.count = self.server.count + 1
            _record("request", request=number, request_bytes=size, charged_upper_usd=0.0, temperature=0, thinking="disabled", repeats=0, period=0)
        script = self.server.script
        if number > len(script):
            self.send_response(500)
            self.end_headers()
            _record("outcome", request=number, status=500, provider=None, cost_usd=None, charged_upper_usd=0.0,
                    reserved_usd=0.0, input_tokens=None, output_tokens=None, quota=False)
            return
        body = _turn(script[number - 1], number)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        _record("outcome", request=number, status=200, provider="wafer", cost_usd=0.0, charged_upper_usd=0.0,
                reserved_usd=0.0, input_tokens=10, output_tokens=5, quota=False)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True

    def server_bind(self):
        self.socket.bind(self.server_address)
        self.server_name = "localhost"
        self.server_port = 0


def main():
    control = json.loads(sys.stdin.buffer.readline())
    deadline = time.monotonic() + control["seconds"]
    with Server(SOCKET, Handler) as server:
        server.script, server.count, server.lock = control["script"], 0, threading.Lock()
        server.closed = False
        host_gone = _watch_host(server)
        os.chmod(SOCKET, 0o666)
        _record("ready")
        server.timeout = .25
        while time.monotonic() < deadline and not host_gone.is_set():
            server.handle_request()


def _watch_host(server=None):
    """SPEC-096 amendment (m), m2.1: the host keeps this standard input open after the control line; its end of file means the host is gone or done,
    and the stub stops serving, as the broker does (the same reading of the descriptor)."""
    gone = threading.Event()
    try:
        descriptor = sys.stdin.buffer.fileno()
    except (OSError, ValueError, AttributeError):
        return gone                          # no descriptor (a test's in-memory stdin): there is no host pipe to watch, which is not a host that is gone

    def read():
        try:
            while os.read(descriptor, 4096):
                if server is not None:
                    with server.lock:
                        server.closed = True
                        _record("closed")
        except (OSError, ValueError):
            pass
        gone.set()

    threading.Thread(target=read, name="host-watch", daemon=True).start()
    return gone


if __name__ == "__main__":
    if sys.argv[1:] != ["generation"]:
        raise SystemExit(1)
    main()
