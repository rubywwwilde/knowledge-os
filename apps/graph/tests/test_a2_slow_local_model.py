"""SPEC-327 B0, the graph broker's half: a slow local model is served, a silent one ends the pass at once, a cloud recipient keeps its
45 seconds. The upstream is a real loopback server; only the constants are shortened."""

import http.client
import http.server
import io
import json
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from kos_graph.harness import broker, pins

GOOD = [{"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}},
        {"type": "message_stop"}]


def sse(*events):
    return b"".join(b"data:" + json.dumps(event).encode() + b"\n\n" for event in events)


class Stub:
    def __init__(self, first_byte=0., after_headers=0., middle=0., stop_in_middle=False):
        self.requests = 0
        stub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def do_POST(self):
                stub.requests += 1
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                try:
                    time.sleep(first_byte)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.flush()
                    time.sleep(after_headers)
                    self.wfile.write(sse(GOOD[0]))
                    self.wfile.flush()
                    time.sleep(middle)
                    if not stop_in_middle:
                        self.wfile.write(sse(*GOOD[1:]))
                        self.wfile.flush()
                except OSError:
                    pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def recipient(port, free=True):
    return {"provider": "mac_model", "scheme": "http", "host": "127.0.0.1", "port": port, "path": "/v1/messages",
            "model": "local-flash-model", "upstream_pin": False, "session_header": None, "settled_cost": ["cost"],
            "drawn_allowance": None, "free": free}


@pytest.fixture
def start(monkeypatch):
    monkeypatch.setattr(broker, "DOCKER_HOST_NAME", "127.0.0.1")
    monkeypatch.setattr(broker, "MAX_IO_SECONDS", 1)
    monkeypatch.setattr(broker, "LOCAL_WAIT_SECONDS", 3)
    rows = []
    monkeypatch.setattr(broker, "_record", lambda event, **f: rows.append({"event": event, **f}))
    made = []

    def go(stub, free=True, seconds=60):
        folder = Path(tempfile.mkdtemp(prefix="gb", dir="/tmp"))
        path = str(folder / "s.sock")
        server = broker.UnixServer("k", time.monotonic() + seconds, broker.Budget(0.29, 80, free=free), path,
                                   recipient=recipient(stub.port, free), session="11111111-2222-3333-4444-555555555555")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        made.append((server, folder, stub))
        return path
    yield go, rows
    for server, folder, stub in made:
        server.shutdown()
        server.server_close()
        stub.close()
        shutil.rmtree(folder, ignore_errors=True)


def post(path):
    class Connection(http.client.HTTPConnection):
        def connect(inner):
            inner.sock = socket.socket(socket.AF_UNIX)
            inner.sock.settimeout(20)
            inner.sock.connect(path)
    body = {"model": pins.MODEL, "max_tokens": 100, "messages": [{"role": "user", "content": "hi"}]}
    connection = Connection("localhost")
    began = time.monotonic()
    connection.request("POST", "/v1/messages", json.dumps(body), {"Content-Type": "application/json"})
    reply = connection.getresponse()
    data = reply.read()
    connection.close()
    return reply.status, data, time.monotonic() - began


def test_the_local_wait_is_285_seconds_the_cloud_keeps_45_and_the_two_brokers_agree():
    from memory_os import harness_broker
    assert broker.LOCAL_WAIT_SECONDS == harness_broker.LOCAL_WAIT_SECONDS == 285
    assert broker.MAX_IO_SECONDS == harness_broker.MAX_IO_SECONDS == 45
    assert broker.LOCAL_PASS_CEILING_SECONDS == harness_broker.LOCAL_PASS_CEILING_SECONDS == 1800
    assert broker.CLOUD_PASS_CEILING_SECONDS == harness_broker.CLOUD_PASS_CEILING_SECONDS == 720


def test_a_first_byte_after_the_cloud_wait_but_inside_the_local_one_is_served(start):
    go, rows = start
    stub = Stub(first_byte=2.)
    status, body, took = post(go(stub))
    assert status == 200 and b"message_stop" in body and took >= 2 and stub.requests == 1
    assert next(r for r in rows if r["event"] == "outcome")["status"] == 200


def test_the_same_late_first_byte_from_a_cloud_recipient_is_cut_at_its_wait(start):
    go, rows = start
    stub = Stub(first_byte=2.)
    status, body, took = post(go(stub, free=False))
    assert status == 502 and took < 2
    assert not [r for r in rows if r.get("reason") == "upstream_silent"]


def test_a_gap_inside_the_answer_inside_the_local_wait_is_served(start):
    go, rows = start
    status, body, took = post(go(Stub(after_headers=2., middle=2.)))
    assert status == 200 and b"message_stop" in body and took >= 4


@pytest.mark.parametrize("stub", [Stub(first_byte=60.), Stub(after_headers=60.), Stub(middle=60., stop_in_middle=True)],
                         ids=["before_status", "after_headers", "inside_answer"])
def test_a_silent_local_model_ends_the_pass_after_one_wait(start, stub):
    go, rows = start
    path = go(stub)
    status, body, took = post(path)
    assert 2.5 <= took < 8 and b"message_stop" not in body
    second_status, second_body, second_took = post(path)
    assert second_status == 504 and second_took < 1
    assert stub.requests == 1
    denied = [r for r in rows if r["event"] == "denied" and r.get("reason") == "upstream_silent"]
    assert denied and denied[0]["permanent"] is True


def test_a_connection_that_cannot_be_made_is_not_silence(start):
    go, rows = start
    stub = Stub()
    path = go(stub)
    stub.close()
    status, body, _ = post(path)
    assert status == 502
    assert not [r for r in rows if r.get("reason") == "upstream_silent"]


@pytest.mark.parametrize("free, seconds, allowed", [(True, 1800, True), (True, 1801, False), (False, 720, True), (False, 721, False)])
def test_the_ceiling_of_a_pass_is_1800_seconds_for_a_local_recipient_and_720_for_a_cloud_one(monkeypatch, free, seconds, allowed):
    value = recipient(9001, free) if free else dict(broker.OPENROUTER_RECIPIENT)
    base = {"key": "k" * 8, "seconds": seconds, "recipient": value, "limit": 0.1, "share": 0.1, "requests": 5, "repeats": 5,
            "repeat_cycles": 2, "repeat_periods": 1, "session": "11111111-2222-3333-4444-555555555555"}
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(base).encode() + b"\n")))
    monkeypatch.setattr(broker, "UnixServer", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
    try:
        broker._bootstrap(["generation"])
    except KeyboardInterrupt:
        assert allowed
    except RuntimeError as error:
        assert not allowed and str(error) == "timeout"


@pytest.mark.parametrize("stub", [Stub(first_byte=60.), Stub(after_headers=60.), Stub(middle=60., stop_in_middle=True)],
                         ids=["before_status", "after_headers", "inside_answer"])
def test_a_wait_cut_short_by_the_end_of_the_pass_is_a_timeout_not_silence(start, stub):
    go, rows = start
    status, body, took = post(go(stub, seconds=2))
    assert took < 2.9 and b"upstream_silent" not in body
    assert not [r for r in rows if r.get("reason") == "upstream_silent"]
