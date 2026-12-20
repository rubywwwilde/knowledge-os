"""The same strict Messages consumer drives both standalone brokers over Unix sockets."""

import http.client
import json
import socket
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from memory_os import harness_broker
from test_harness_local_recipient import _graph_broker, _recipient


@contextmanager
def serving(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for event in self.server.reply:
            data = event if isinstance(event, bytes) else json.dumps(event).encode()
            self.wfile.write(self.server.prefix + data + b"\n\n")


class Stand:
    def __init__(self, module, patch, stack):
        self.module, self.patch, self.stack = module, patch, stack
        self.rows, self.seen, self.received, self.errors = [], [], [], []
        self.path = stack.enter_context(tempfile.TemporaryDirectory()) + "/b.sock"
        self.upstream = stack.enter_context(serving(HTTPServer(("127.0.0.1", 0), Upstream)))
        self.upstream.seen = self.seen
        self.upstream.prefix = b"data: "
        patch.setattr(module, "_record", lambda event, **kw: self.rows.append(dict(event=event, **kw)))
        patch.setattr(module, "DOCKER_HOST_NAME", "127.0.0.1")

    def start(self, route="local", limit=1., cap=2):
        module = self.module
        host, port = self.upstream.server_address
        local = route == "local"
        if local:
            recipient = _recipient(port=port)
        else:
            # Intercept HTTPS before DNS. Only the loopback stub can receive the rebuilt POST.
            self.patch.setattr(http.client, "HTTPSConnection",
                               lambda name, number, timeout: http.client.HTTPConnection(host, port, timeout=timeout))
            recipient = _recipient(free=False, scheme="https", port=443, host="model.example.com",
                                   upstream_pin=route == "pinned")
        target = module._recipient(recipient)
        deadline = time.monotonic() + 10
        if module is harness_broker:
            self.patch.setattr(module, "SOCKET", self.path)
            server = module.UnixServer("stub", deadline, limit=limit, max_requests=cap, recipient=target)
        else:
            budget = module.Budget(limit, cap, free=local)
            server = module.UnixServer("stub", deadline, budget, self.path, recipient=target)
        self.budget = server.budget
        self.patch.setattr(server, "handle_error", lambda *args: self.errors.append("handler"))
        self.stack.enter_context(serving(server))

    def post(self, reply, *extra, status=200):
        self.upstream.reply = reply
        body = {"model": self.module.MODEL, "max_tokens": 100, "stream": True,
                "tools": [{"name": "add", "input_schema": {"type": "object"}}],
                "messages": [{"role": "user", "content": "sum"}, *extra]}
        payload = json.dumps(body).encode()
        headers = (b"POST /v1/messages HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
                   b"Content-Length: %d\r\n\r\n" % len(payload))
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(self.path)
            # The broker can refuse at the headers and close before a separate body write.
            sock.sendall(headers + payload)
            with http.client.HTTPResponse(sock) as response:
                response.begin()
                data = response.read()
                assert response.status == status
                self.wire = data
                events = [json.loads(line[5:]) for line in data.splitlines()
                          if line.startswith(b"data:") and line[5:].strip() != b"[DONE]"]
                self.received.append((response.status, events))
                assert not self.errors
                return events

    def outcomes(self, *costs, denied=None):
        assert len(self.seen) == self.budget.requests == len(costs)
        assert [r["reason"] for r in self.rows if r["event"] == "denied"] == ([] if denied is None else [denied])
        pairs = [r for r in self.rows if r["event"] in ("request", "outcome")]
        assert len(pairs) == 2 * len(costs)
        for n, cost in enumerate(costs, 1):
            req, out = pairs[2*n-2:2*n]
            assert (req["event"], out["event"], req["request"], out["request"]) == ("request", "outcome", n, n)
            assert out["status"] == 200 and out["cost_usd"] == cost
            assert out["reserved_usd"] == req["charged_upper_usd"]
            assert (out["reserved_usd"] == 0) == self.budget.free
            assert out["charged_upper_usd"] == (cost or 0)
            if self.module is harness_broker:
                assert out["complete"] is (cost is not None)
            else:
                assert out["delivered"] == "ok"
        assert self.budget.charged == pytest.approx(sum(c or 0 for c in costs))
        assert self.budget.settled == pytest.approx(self.budget.charged)
        return pairs[1::2]


@pytest.fixture(params=["pipeline", "graph"])
def stand(request, monkeypatch):
    with ExitStack() as stack:
        yield Stand(harness_broker if request.param == "pipeline" else _graph_broker(), monkeypatch, stack)


TOOL = {"type": "tool_use", "id": "call17", "name": "add"}
START = {"type": "message_start", "message": {}}
STOP = {"type": "message_stop"}
END = {"type": "content_block_stop", "index": 0}


def start(block):
    return {"type": "content_block_start", "index": 0, "content_block": block}


def fragment(text):
    return {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": text}}


def finish(reason):
    return {"type": "message_delta", "delta": {"stop_reason": reason}}


def consume(events):
    first = events[1]
    block = first["content_block"]
    assert isinstance(block.get("input"), dict), "tool start requires object input"
    assert first == start(dict(TOOL, input={}))
    assert events[-3:] == [END, finish("tool_use"), STOP]
    fragments = [e["delta"]["partial_json"] for e in events[2:-3] if e["index"] == first["index"]]
    assert len(fragments) >= 2
    args = json.loads("".join(fragments))
    result = str(args["left"] + args["right"])
    return ({"role": "assistant", "content": [dict(block, input=args)]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": block["id"], "content": result}]})


@pytest.mark.parametrize("left,right", [(19, 23), (-8, 12)])
def test_local_split_arguments_round_trip(stand, left, right):
    stand.start()
    args = {"left": left, "right": right}
    raw = json.dumps(args)
    tail = [fragment(raw[:5]), fragment(raw[5:11]), fragment(raw[11:]), END, finish("tool_use"), STOP]
    events = stand.post([START, start(TOOL), *tail])
    assistant, user = consume(events)
    assert events == [START, start(dict(TOOL, input={})), *tail]
    final = [START, start({"type": "text", "text": "received"}), END, finish("end_turn"), STOP]
    assert stand.post(final, assistant, user) == final
    assert stand.seen[1]["messages"][1:] == [
        {"role": "assistant", "content": [dict(TOOL, input=args)]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": TOOL["id"], "content": str(left + right)}]}]
    first, last = stand.outcomes(0, 0)
    assert all(row["provider_outcome"] == "ok" for row in stand.rows if row["event"] == "provider_closed")
    assert all(post["tools"][0]["name"] == "add" for post in stand.seen)
    assert '"add"' not in json.dumps(stand.rows) and TOOL["id"] not in json.dumps(stand.rows)
    if stand.module is not harness_broker:
        assert (first["tool_blocks"], first["tool"], first["finish"]) == (1, "other", "tool_use")
        assert (last["text_blocks"], last["finish"]) == (1, "end_turn")


def test_local_compact_data_fields(stand):
    stand.start()
    stand.upstream.prefix = b"data:"
    tail = [fragment('{"left":3,'), fragment('"right":4}'), END, finish("tool_use"), STOP]
    events = stand.post([START, start(TOOL), *tail, b"[DONE]"])
    assert events == [START, start(dict(TOOL, input={})), *tail]
    assert stand.wire.endswith(b"data:[DONE]\n\n")
    stand.outcomes(0)


def test_local_compact_non_object_stops_the_stream(stand):
    stand.start()
    stand.upstream.prefix = b"data:"
    assert stand.post([START, [], STOP]) == [START]
    stand.outcomes(None, denied="upstream_stream")


def test_cloud_compact_data_is_forwarded_unchanged(stand):
    stand.start("pinned")
    stand.upstream.prefix = b"data:"
    assert stand.post([start(TOOL)]) == [start(TOOL)]
    assert stand.wire == b"data:" + json.dumps(start(TOOL)).encode() + b"\n\n"
    out, = [r for r in stand.rows if r["event"] == "outcome"]
    assert out["cost_usd"] is None and out["charged_upper_usd"] > 0


@pytest.mark.parametrize("event", [
    *(start(dict(TOOL, input=value)) for value in ({"left": 7}, {}, None, False)),
    start({"type": "text", "text": ""}), start([]), {"type": "ping", "content_block": TOOL},
])
def test_local_existing_input_and_unrelated_events(stand, event):
    stand.start()
    stream = [START, event, END, finish("end_turn"), STOP]
    assert stand.post(stream) == stream
    stand.outcomes(0)


@pytest.mark.parametrize("route", ["pinned", "unpinned"])
@pytest.mark.parametrize("tool", [TOOL, dict(TOOL, input={"right": 9})])
def test_cloud_preserves_tool_and_settles_usage(stand, route, tool):
    stand.start(route)
    first = {"provider": "wafer", "usage": {"input_tokens": 123}}
    cost = 0.00001
    usage = {"output_tokens": 19, "cost": cost}
    reply = stand.post([dict(START, message=dict(first, usage=dict(first["usage"], output_tokens=None))),
                        start(tool), END, dict(finish("tool_use"), usage=dict(usage, input_tokens=None)), STOP])
    assert reply == [dict(START, message=first), start(tool), END, dict(finish("tool_use"), usage=usage), STOP]
    out, = stand.outcomes(cost)
    assert stand.seen[0]["tools"][0]["name"] == "add"
    assert '"add"' not in json.dumps(stand.rows) and TOOL["id"] not in json.dumps(stand.rows)
    assert (out["input_tokens"], out["output_tokens"]) == (123, 19)
    assert out["provider"] == ("wafer" if route == "pinned" else None)
    assert ("provider" in stand.seen[0]) == (route == "pinned")
    if stand.module is not harness_broker:
        assert (out["tool_blocks"], out["tool"], out["finish"]) == (1, "other", "tool_use")


@pytest.mark.parametrize("bad", [b"{", [], None], ids=["invalid", "array", "eof"])
def test_broken_local_tool_reply_stops_at_prefix(stand, bad):
    stand.start()
    part = fragment('{"left":')
    suffix = [] if bad is None else [bad, fragment('5,"right":1}'), END, finish("tool_use"), STOP]
    events = stand.post([START, start(TOOL), part, *suffix])
    stand.outcomes(None, denied=None if bad is None else "upstream_stream")
    assert events == [START, start(dict(TOOL, input={})), part]


def test_invalid_local_controls(stand):
    for invalid in (_recipient(host="model.example.com", scheme="https"), _recipient(upstream_pin=True)):
        with pytest.raises(RuntimeError, match="input"):
            stand.module._recipient(invalid)
    assert stand.seen == stand.rows == []


def test_local_request_cap(stand):
    stand.start(cap=1)
    assert stand.post([START, STOP]) == [START, STOP]
    stand.post([START, STOP], status=400)
    stand.outcomes(0, denied="requests")


def test_paid_budget_cap(stand):
    stand.start("pinned", limit=1e-9)
    stand.post([START, STOP], status=400)
    stand.outcomes(denied="budget")


@pytest.mark.parametrize("reason,parts,outcome,code", [
    ("end_turn", None, "ok", None),
    ("refusal", None, "refused", "provider_refused"),
    ("model_context_window_exceeded", None, "cut", "stream_cut"),
    ("tool_use", ['{"private_marker":'], "failed", "stream_invalid"),
    ("tool_use", ['{"x":true,', '}'], "failed", "stream_invalid"),
    ("tool_use", ['{"x":0', '1}'], "failed", "stream_invalid"),
    ("tool_use", ['{"x":"\\', 'q"}'], "failed", "stream_invalid"),
    ("tool_use", ['{"x":n', 'ul}'], "failed", "stream_invalid"),
    ("tool_use", ['[]'], "failed", "stream_invalid"),
    ("tool_use", ['{}', '{}'], "failed", "stream_invalid"),
    ("tool_use", [None], "failed", "stream_invalid"),
    ("tool_use", ['{"x":' + '[' * 64 + '0' + ']' * 64 + '}'], "unknown", "unknown"),
    ("tool_use", list(r' {"private_marker":[-1.25e+3,0,true,false,null,{},{"k":"\u0022\n"}]} '), "ok", None),
])
def test_provider_observation_preserves_paid_delivery_and_accounting(stand, reason, parts, outcome, code):
    stand.start("pinned")
    cost = 0.00001
    events = [dict(START, message={"provider": "wafer", "usage": {"input_tokens": 123}})]
    if parts is not None:
        events.extend([start(dict(TOOL, name="read", input={})), *(fragment(x) for x in parts), END])
    events.extend([dict(finish(reason), usage={"output_tokens": 19, "cost": cost}), STOP])
    assert stand.post(events) == events
    native, = stand.outcomes(cost)
    if parts is not None and stand.module is not harness_broker:
        assert native["tool"] == "read"
    assert "private_marker" not in str(stand.rows) and TOOL["id"] not in str(stand.rows)
    sent, finished, closed = [row for row in stand.rows if row["event"] in
                              ("provider_dispatched", "provider_finished", "provider_closed")]
    assert finished["http_status"] == 200 and closed["dispatch_count"] == 1
    assert sent["attempt_id"] == finished["attempt_id"]
    assert sent["request_id"] == finished["request_id"] == closed["request_id"]
    for row in (finished, closed):
        assert row["provider_outcome"] == outcome and row.get("provider_reason") == code
    if outcome == "ok":
        assert closed["winner_id"] == sent["attempt_id"]
    else:
        assert "winner_id" not in closed


def test_observation_size_limit_never_truncates_a_valid_worker_reply(stand, monkeypatch):
    monkeypatch.setattr(stand.module._ToolSyntax, "MAX_CHARS", 12)
    stand.start()
    events = [START, start(dict(TOOL, input={})), fragment('{"secret":'), fragment('"hidden"}'),
              END, finish("tool_use"), STOP]
    assert stand.post(events) == events
    stand.outcomes(0)
    finished, closed = [row for row in stand.rows if row["event"] in ("provider_finished", "provider_closed")]
    assert finished["provider_outcome"] == closed["provider_outcome"] == "unknown"
    assert "winner_id" not in closed and "hidden" not in str(stand.rows)
