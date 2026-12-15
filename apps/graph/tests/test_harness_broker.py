"""SPEC-089: the broker (in-process, a fake upstream on loopback), the attempt's event lines and the input bundle (AC-2, AC-6 offline)."""

import base64
import http.client
import json
import shutil
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from kos_graph.harness import broker, pins
from kos_graph.harness.runner import AttemptState, strict_object

DIGEST = "d" * 64
SESSION = "11111111-2222-3333-4444-555555555555"


class Upstream(HTTPServer):
    def __init__(self, status=200, body=None, provider="wafer", cost=0.001):
        super().__init__(("127.0.0.1", 0), UpstreamHandler)
        self.status, self.body, self.provider, self.cost = status, body, provider, cost
        self.seen = []


class UpstreamHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers["Content-Length"])
        self.server.seen.append(json.loads(self.rfile.read(size)))
        if self.server.status != 200:
            self.send_response(self.server.status)
            self.end_headers()
            self.wfile.write(self.server.body or b"{}")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        events = [{"type": "message_start", "message": {"provider": self.server.provider, "usage": {"input_tokens": 10}}},
                  {"type": "message_delta", "usage": {"output_tokens": 5, "cost": self.server.cost}},
                  {"type": "message_stop"}]
        for event in events:
            self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")


class Stand:
    def __init__(self, monkeypatch, **upstream):
        self.upstream = Upstream(**upstream)
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.rows = []
        monkeypatch.setattr(broker, "_record", lambda event, **f: self.rows.append({"event": event, **f}))
        self.recipient = {**broker.OPENROUTER_RECIPIENT, "scheme": "http", "host": "127.0.0.1", "port": self.upstream.server_address[1]}
        self.folder = Path(tempfile.mkdtemp(prefix="gb", dir="/tmp"))      # a short path for the unix socket; removed by `stop`
        self.path = str(self.folder / "s.sock")
        self.server = None

    def start(self, budget=None, sampling=None):      # SPEC-104 C7: `sampling` is the control line's object (hundredths); None is the defaults
        self.server = broker.UnixServer("k", time.monotonic() + 30, budget or broker.Budget(0.29, 80), self.path,
                                    recipient=self.recipient, session=SESSION, **({} if sampling is None else {"sampling": sampling}))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def post(self, body, path="/v1/messages"):
        outer = self

        class Connection(http.client.HTTPConnection):
            def connect(inner):
                inner.sock = socket.socket(socket.AF_UNIX)
                inner.sock.connect(outer.path)
        connection = Connection("localhost")
        try:
            connection.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        except (BrokenPipeError, ConnectionResetError):
            pass          # a refusal made before the body was read closes the connection under a client still sending; the reply is already there
        reply = connection.getresponse()
        data = reply.read()
        connection.close()
        return reply.status, data

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.upstream.shutdown()
        self.upstream.server_close()
        shutil.rmtree(self.folder, ignore_errors=True)


@pytest.fixture
def stand(monkeypatch):
    s = Stand(monkeypatch)
    yield s
    s.stop()


def message(text="hello", **more):
    return {"model": pins.MODEL, "max_tokens": 100, "messages": [{"role": "user", "content": text}], **more}


def test_the_broker_rebuilds_the_request_forces_the_pins_and_records_no_body(stand):
    stand.start()
    status, _ = stand.post(message(temperature=1.0, thinking={"type": "enabled"}))
    assert status == 200
    sent = stand.upstream.seen[0]
    assert sent["model"] == pins.MODEL and sent["temperature"] == 0 and sent["thinking"] == {"type": "disabled"}
    assert sent["provider"]["order"] == ["wafer", "deepinfra"] and sent["max_tokens"] == 100
    outcome = next(r for r in stand.rows if r["event"] == "outcome")
    assert outcome["status"] == 200 and outcome["provider"] == "wafer" and outcome["cost_usd"] == 0.001
    assert "hello" not in json.dumps(stand.rows) and "Bearer" not in json.dumps(stand.rows)


def test_another_model_and_a_hosted_tool_are_refused_without_a_forward(stand):
    stand.start()
    assert stand.post({**message(), "model": "other/model"})[0] == 403
    assert stand.post(message(tools=[{"type": "web_search_20250305", "name": "web_search"}]))[0] == 403
    assert stand.upstream.seen == []
    assert {r["reason"] for r in stand.rows if r["event"] == "denied"} == {"model", "hosted_tool"}


def test_the_request_cap_stops_the_attempt_with_one_stop_row_and_refuses_every_later_request(stand):
    stand.start(broker.Budget(0.29, 2))
    assert [stand.post(message())[0] for _ in range(2)] == [200, 200]
    assert stand.post(message())[0] == 400 and stand.post(message())[0] == 400            # a permanent refusal: HTTP 400 with the bare reason
    stops = [r for r in stand.rows if r["event"] == "stop"]
    assert len(stops) == 1 and stops[0]["reason"] == "requests" and len(stand.upstream.seen) == 2


def test_the_budget_cap_reserves_at_the_price_ceiling(stand):
    stand.start(broker.Budget(0.0001, 80))
    assert stand.post(message())[0] == 400                # nothing in flight: settled spend plus the reservation passes the limit, so permanent
    assert next(r for r in stand.rows if r["event"] == "stop")["reason"] == "budget" and stand.upstream.seen == []
    assert next(r for r in stand.rows if r["event"] == "denied")["permanent"] is True


def test_a_request_over_384_kib_is_forwarded_and_the_size_bound_is_16_mib(stand):
    stand.start()
    assert stand.post(message("x" * (384 * 1024 + 10)))[0] == 200                           # the old bound is only an ordinary size now
    assert len(stand.upstream.seen) == 1 and not [r for r in stand.rows if r["event"] == "stop"]
    assert broker.PASSES_REQUEST_MAX_BYTES == pins.REQUEST_MAX_BYTES == 16 * 1024 * 1024


def test_a_402_from_upstream_is_a_quota_outcome(monkeypatch):
    s = Stand(monkeypatch, status=402, body=b'{"error":{"code":"insufficient_quota"}}')
    try:
        s.start()
        assert s.post(message())[0] == 402
        outcome = next(r for r in s.rows if r["event"] == "outcome")
        assert outcome["status"] == 402 and outcome["quota"] is True
    finally:
        s.stop()


def test_a_503_from_upstream_is_an_upstream_failure_and_a_provider_outside_the_pair_is_refused(monkeypatch):
    s = Stand(monkeypatch, status=503)
    try:
        s.start()
        assert s.post(message())[0] == 502
    finally:
        s.stop()
    s = Stand(monkeypatch, provider="someone-else")
    try:
        s.start()
        s.post(message())
        assert any(r["event"] == "denied" and r["reason"] == "provider" for r in s.rows)
    finally:
        s.stop()


# ---- the attempt's event lines

def state_with(rows_worker=(), rows_broker=()):
    state = AttemptState(DIGEST)
    for row in rows_broker:
        state.receive_broker(row)
    for row in rows_worker:
        state.receive_worker(row)
    return state


def test_an_exported_answer_is_kept_with_its_attestation():
    row = {"carrier_answer": base64.b64encode(b'{"items":[]}').decode(), "bundle_sha256": DIGEST, "bundle_bytes": 5}
    assert state_with([row]).answers == [(b'{"items":[]}', (DIGEST, 5))]


def test_a_cap_stop_is_remembered_once_and_a_quota_outcome_flags_quota():
    state = state_with(rows_broker=[{"event": "request", "request": 1, "request_bytes": 10},
                                    {"event": "outcome", "request": 1, "status": 402, "quota": True},
                                    {"event": "stop", "reason": "budget"}, {"event": "stop", "reason": "requests"}])
    assert state.stop == "budget" and state.quota and state.last_failed and state.last_status == 402


def test_subagent_calls_count_as_delegations():
    state = state_with([{"type": "session", "sessionId": "s" * 8}, {"type": "tool_call", "tool": "subagent"},
                        {"type": "tool_call", "tool": "workflow"}])
    assert state.delegations == 1 and state.tools["workflow"] == 1


def test_strict_object_refuses_duplicate_keys_and_non_objects():
    assert strict_object('{"a":1}') == {"a": 1}
    for bad in ('{"a":1,"a":2}', "[1]", "NaN", '{"a":NaN}'):
        with pytest.raises(ValueError):
            strict_object(bad)
