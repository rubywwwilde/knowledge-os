"""SPEC-096 amendment (m), T-127: the broker's refused key (m1.1, AC-44) and its end with its host (m2.1, AC-47). The broker in-process on a unix
socket against a fake upstream on loopback (`c12_support`), and, for AC-47, `broker.py generation` run as a process. No network, no key."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
from pathlib import Path

import pytest

from c12_support import CutStand, GO, SESSION, cut_reply, error_event, refusal, turn_request

from kos_graph.harness import broker

REFUSED = json.dumps({"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}).encode()
FORMS = [pytest.param(False, id="openrouter_form"), pytest.param(True, id="go_form")]


@pytest.fixture
def made(monkeypatch):
    stands = []

    def build(replies, **more):
        stands.append(CutStand(monkeypatch, replies, **more))
        return stands[-1]
    yield build
    for stand in stands:
        stand.stop()


def rows(stand, *names):
    return [r for r in stand.rows if r["event"] in names]


# ---- AC-44: the broker's side

@pytest.mark.parametrize("go", FORMS)
def test_44_a_401_is_latched_named_and_settled_at_zero_and_the_next_request_is_not_forwarded(made, go):
    stand = made([refusal(401, REFUSED)], go=go).start()
    first = stand.post(turn_request(1))
    second = stand.post(turn_request(2))
    assert first.status == 401 and json.loads(first.body) == {"type": "error", "error": {"type": "authentication_error", "message": "key_refused"}}
    assert second.status == 401 and len(stand.upstream.raw) == 1                      # the stub saw one request
    denied = rows(stand, "denied")
    assert [(d["reason"], d["status"], d["permanent"], d["cause"]) for d in denied] == [("key_refused", 401, True, "authentication_error")] * 2
    requests, outcomes = rows(stand, "request"), rows(stand, "outcome")
    assert len(requests) == 1 and len(outcomes) == 1                                  # the second request has no `request` row and no `outcome` row
    order = [r["event"] for r in stand.rows]
    assert order.index("denied") < order.index("outcome")
    assert outcomes[0]["status"] == 401 and outcomes[0]["cost_usd"] == 0 and outcomes[0]["charged_upper_usd"] == 0
    assert stand.budget.settled == 0 and stand.budget.charged == 0
    assert "invalid x-api-key" not in json.dumps(stand.rows)


@pytest.mark.parametrize("go", FORMS)
def test_44_a_401_on_the_retry_of_a_cut_reply_is_one_authentication_error_event(made, go):
    stand = made([cut_reply(), refusal(401, REFUSED)], go=go).start()
    reply = stand.post(turn_request())
    assert reply.status == 200
    assert error_event(reply) == ("error", "authentication_error", "key_refused")
    assert len(rows(stand, "denied")) == 1 and rows(stand, "denied")[0]["reason"] == "key_refused"
    outcomes = rows(stand, "outcome")
    assert [o["status"] for o in outcomes] == [200, 401] and outcomes[1]["cost_usd"] == 0 and outcomes[1]["charged_upper_usd"] == 0


# ---- AC-47: the broker ends when its host's pipe closes

CONTROL = {"key": "invented-key-0000", "seconds": 120, "limit": 0.29, "share": 0.29, "requests": 80, "repeats": 3, "repeat_cycles": 2,
           "repeat_periods": 1, "write_repeats": 3, "session": SESSION}


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.seen += 1
        self.send_response(401)
        self.end_headers()
        self.wfile.write(REFUSED)


def test_47_the_broker_answers_while_stdin_is_open_and_exits_within_two_seconds_of_its_end(tmp_path):
    upstream = HTTPServer(("127.0.0.1", 0), Quiet)
    upstream.seen = 0
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    folder = Path(tempfile.mkdtemp(prefix="gb", dir="/tmp"))
    socket_path = str(folder / "s.sock")
    control = {**CONTROL, "recipient": {**broker.OPENROUTER_RECIPIENT, "scheme": "http", "host": "127.0.0.1", "port": upstream.server_address[1],
                                        "upstream_pin": False, "provider": "opencode", "session_header": None}}
    code = ("import sys; sys.path.append(%r); from kos_graph.harness import broker; broker.SOCKET = %r; broker._bootstrap(['generation'])"
            % (str(Path(__file__).resolve().parents[1] / "src"), socket_path))
    child = subprocess.Popen([sys.executable, "-B", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        child.stdin.write(json.dumps(control).encode() + b"\n")
        child.stdin.flush()
        assert json.loads(child.stdout.readline()) == {"event": "ready"}
        sock = socket.socket(socket.AF_UNIX)
        sock.settimeout(10)
        sock.connect(socket_path)
        body = json.dumps(turn_request()).encode()
        sock.sendall(b"POST /v1/messages HTTP/1.0\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        answer = b""
        while chunk := sock.recv(65536):
            answer += chunk
        sock.close()
        assert answer.startswith(b"HTTP/1.0 ") and child.poll() is None          # answered while stdin is open
        time.sleep(1.0)
        assert child.poll() is None                                                  # and keeps serving: stdin is still open
        began = time.monotonic()
        child.stdin.close()                                                          # the host is gone
        child.wait(timeout=10)
        assert time.monotonic() - began < 2.5 and child.returncode == 0              # far before its 120 s deadline
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()
        upstream.shutdown()
        upstream.server_close()
        import shutil
        shutil.rmtree(folder, ignore_errors=True)


def test_47_the_stub_broker_does_not_read_a_stdin_with_no_descriptor_as_a_host_that_is_gone(monkeypatch):
    """T-127 fix round 2: an in-memory stdin (as the tests give the stub) has no descriptor to watch; that is not an end of file."""
    import io
    import sys
    import time
    from kos_graph.harness import stub_broker
    fake = type("In", (), {"buffer": io.BytesIO(b"")})()
    monkeypatch.setattr(sys, "stdin", fake)
    gone = stub_broker._watch_host()
    time.sleep(.3)
    assert not gone.is_set()


def test_47_the_broker_does_not_read_a_stdin_with_no_descriptor_as_a_host_that_is_gone(monkeypatch):
    """T-127 fix round 3: the broker's own watch, as the stub's (round 2): no descriptor is no host pipe to watch, not an end of file."""
    import io
    import sys
    import time
    fake = type("In", (), {"buffer": io.BytesIO(b"")})()
    monkeypatch.setattr(sys, "stdin", fake)
    gone = broker._watch_host()
    time.sleep(.3)
    assert not gone.is_set()
