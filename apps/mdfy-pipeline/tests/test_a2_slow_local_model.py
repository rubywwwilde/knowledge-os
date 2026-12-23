"""SPEC-327 B0, the broker's half: a slow local model is served, a silent one ends the pass at once, a cloud recipient keeps its 45 seconds.

The upstream is a real loopback server; the constants are shortened in the double, never the logic."""

import http.server
import json
import os
import shutil
import socket
import tempfile
import threading
import time

import pytest

from memory_os import harness_broker

REAL_REQUEST = harness_broker._request


def sse(*events):
    return b"".join(b"data:" + json.dumps(event).encode() + b"\n\n" for event in events)


GOOD = [{"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}},
        {"type": "message_stop"}]


class Stub:
    """A loopback model. `plan` is `first_byte` seconds before the status, `after_headers` before the first event, `middle` before the rest."""

    def __init__(self, first_byte=0., after_headers=0., middle=0., stop_in_middle=False):
        self.first_byte, self.after_headers, self.middle, self.stop_in_middle = first_byte, after_headers, middle, stop_in_middle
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
                    time.sleep(stub.first_byte)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.flush()
                    time.sleep(stub.after_headers)
                    self.wfile.write(sse(GOOD[0]))
                    self.wfile.flush()
                    time.sleep(stub.middle)
                    if not stub.stop_in_middle:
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
def wait(monkeypatch):
    """The wait of a local recipient shortened to 3 seconds and the cloud's to 1; the broker reaches the stub by its loopback name."""
    monkeypatch.setattr(harness_broker, "DOCKER_HOST_NAME", "127.0.0.1")
    monkeypatch.setattr(harness_broker, "MAX_IO_SECONDS", 1)
    monkeypatch.setattr(harness_broker, "LOCAL_WAIT_SECONDS", 3)


@pytest.fixture
def broker(monkeypatch, wait):
    made = []

    def start(stub, free=True, seconds=60):
        directory = tempfile.mkdtemp(prefix="hb")
        path = os.path.join(directory, "g.sock")
        monkeypatch.setattr(harness_broker, "SOCKET", path)
        monkeypatch.setattr(harness_broker, "_request", REAL_REQUEST)
        server = harness_broker.UnixServer("k" * 8, time.monotonic() + seconds, "11111111-2222-3333-4444-555555555555",
                                           limit=5., recipient=recipient(stub.port, free))
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start()
        made.append((server, directory, stub))
        return path
    yield start
    for server, directory, stub in made:
        server.shutdown()
        server.server_close()
        stub.close()
        shutil.rmtree(directory, ignore_errors=True)


class Unix(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=20)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(20)
        self.sock.connect(self.path)


def post(path):
    body = json.dumps({"model": harness_broker.MODEL, "max_tokens": 50, "messages": [{"role": "user", "content": "hi"}]})
    connection = Unix(path)
    started = time.monotonic()
    connection.request("POST", "/v1/messages", body, {"Content-Type": "application/json"})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, data, time.monotonic() - started


def rows(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]


import http.client  # noqa: E402  (Unix above subclasses it)


def test_the_wait_of_a_local_recipient_is_285_seconds_and_the_cloud_keeps_45():
    assert harness_broker.LOCAL_WAIT_SECONDS == 285
    assert harness_broker.MAX_IO_SECONDS == 45


def test_a_first_byte_after_the_cloud_wait_but_inside_the_local_one_is_served(broker, capsys):
    stub = Stub(first_byte=2.)
    status, body, took = post(broker(stub))
    assert status == 200 and b"message_stop" in body and took >= 2
    assert stub.requests == 1
    assert [r for r in rows(capsys) if r["event"] == "outcome"][0]["complete"] is True


def test_the_same_late_first_byte_from_a_cloud_recipient_is_cut_at_its_wait(broker, capsys):
    stub = Stub(first_byte=2.)
    status, body, took = post(broker(stub, free=False))
    assert status == 502 and b"upstream" in body and took < 2
    assert stub.requests == 1
    assert not [r for r in rows(capsys) if r.get("reason") == "upstream_silent"]


def test_a_gap_inside_the_answer_inside_the_local_wait_is_served(broker):
    status, body, took = post(broker(Stub(after_headers=2., middle=2.)))
    assert status == 200 and b"message_stop" in body and took >= 4


@pytest.mark.parametrize("stub", [Stub(first_byte=60.), Stub(after_headers=60.), Stub(middle=60., stop_in_middle=True)],
                         ids=["before_status", "after_headers", "inside_answer"])
def test_a_silent_local_model_ends_the_pass_after_one_wait(broker, capsys, stub):
    path = broker(stub)
    status, body, took = post(path)
    assert 2.5 <= took < 8
    if status != 200:
        assert status == 504 and b"upstream_silent" in body
    # The latch: the next request of the pass is refused before anything is sent, and the stub sees no second request.
    second_status, second_body, second_took = post(path)
    assert second_status == 504 and b"upstream_silent" in second_body and second_took < 1
    assert stub.requests == 1
    denied = [r for r in rows(capsys) if r["event"] == "denied" and r.get("reason") == "upstream_silent"]
    assert denied and denied[0]["permanent"] is True


def test_a_connection_that_cannot_be_made_is_not_silence(broker, capsys):
    stub = Stub()
    path = broker(stub)
    stub.close()
    status, body, _ = post(path)
    assert status == 502 and b"upstream_silent" not in body
    assert not [r for r in rows(capsys) if r.get("reason") == "upstream_silent"]


def test_the_wait_is_cut_by_the_end_of_the_pass_not_extended_past_it(broker):
    stub = Stub(first_byte=60.)
    status, body, took = post(broker(stub, seconds=2))
    assert took < 2.9


@pytest.mark.parametrize("free, seconds, allowed", [(True, 1800, True), (True, 1801, False), (False, 720, True), (False, 721, False)])
def test_the_ceiling_of_a_pass_is_1800_seconds_for_a_local_recipient_and_720_for_a_cloud_one(monkeypatch, free, seconds, allowed):
    import io
    import sys
    from types import SimpleNamespace
    value = recipient(9001, free) if free else dict(harness_broker.OPENROUTER_RECIPIENT)
    control = json.dumps({"key": "k" * 8, "seconds": seconds, "recipient": value})
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(control.encode() + b"\n")))
    monkeypatch.setattr(harness_broker, "_watch_host", lambda: SimpleNamespace(is_set=lambda: True))
    monkeypatch.setattr(harness_broker, "UnixServer", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
    if allowed:
        with pytest.raises(KeyboardInterrupt):
            harness_broker._bootstrap(["generation"])
    else:
        with pytest.raises(RuntimeError, match="^timeout$"):
            harness_broker._bootstrap(["generation"])


@pytest.mark.parametrize("stub", [Stub(first_byte=60.), Stub(after_headers=60.), Stub(middle=60., stop_in_middle=True)],
                         ids=["before_status", "after_headers", "inside_answer"])
def test_a_wait_cut_short_by_the_end_of_the_pass_is_a_timeout_not_silence(broker, capsys, stub):
    """The wait near the end of a pass is shortened to the time left; running out of that time is the pass's end, and the endpoint is not
    latched as silent for it."""
    status, body, took = post(broker(stub, seconds=2))
    assert took < 2.9 and b"upstream_silent" not in body
    assert not [r for r in rows(capsys) if r.get("reason") == "upstream_silent"]
