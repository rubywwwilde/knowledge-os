"""The HTTP transport against a stub of the app's endpoint on loopback: JSON and event-stream answers, the session, the client name."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from kos_graph import lake
from kos_graph.errors import LakeError, LakeProtocolError, LakeRefused, LakeUnreachable
from kos_graph.lake import LakeClient

SEEN = []


class Handler(BaseHTTPRequestHandler):
    mode = "json"

    def log_message(self, *a):
        pass

    def do_DELETE(self):
        SEEN.append(("DELETE", {k.lower(): v for k, v in self.headers.items()}, None))
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(("POST", {k.lower(): v for k, v in self.headers.items()}, body))
        if "id" not in body:
            self.send_response(202)
            self.end_headers()
            return
        method = body["method"]
        if method == "initialize":
            result = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "stub"}}
        else:
            name = body["params"]["name"]
            if name == "boom":
                result = {"content": [{"type": "text", "text": "No object x"}], "isError": True}
            elif name == "rpc":
                self.reply({"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32602, "message": "bad"}})
                return
            elif name == "fault":
                result = {"content": [{"type": "text", "text": lake.SERVER_FAULT_TEXT}], "isError": True}
            elif name == "dropped":
                return
            elif name == "http_500":
                self.send_error(500)
                return
            elif name == "slow":
                time.sleep(1.0)
                result = {"content": [{"type": "text", "text": "{}"}]}
            elif name == "text_only":
                result = {"content": [{"type": "text", "text": json.dumps({"objects": [{"id": "a"}]})}]}
            else:
                result = {"content": [{"type": "text", "text": "{}"}], "structuredContent": {"objects": []}}
        self.reply({"jsonrpc": "2.0", "id": body["id"], "result": result}, session=method == "initialize")

    def reply(self, payload, session=False):
        raw = json.dumps(payload)
        if Handler.mode == "sse":
            raw = f"event: message\ndata: {{}}\n\nevent: message\ndata: {raw}\n\n"
        self.send_response(200)
        self.send_header("content-type", "text/event-stream" if Handler.mode == "sse" else "application/json")
        if session:
            self.send_header("mcp-session-id", "S1")
        self.send_header("content-length", str(len(raw.encode())))
        self.end_headers()
        self.wfile.write(raw.encode())


@pytest.fixture
def server():
    SEEN.clear()
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/mcp"
    srv.shutdown()


@pytest.mark.parametrize("mode", ["json", "sse"])
def test_session_client_name_and_both_answer_forms(server, mode):
    Handler.mode = mode
    c = LakeClient(server, "run-42")
    assert c.list_objects() == []
    init = SEEN[0][2]
    assert init["params"]["clientInfo"]["name"] == "kos-graph/run-42" and init["params"]["protocolVersion"] == "2025-06-18"
    assert all("origin" not in h for _, h, _ in SEEN)
    assert [b["method"] for _, _, b in SEEN[:3]] == ["initialize", "notifications/initialized", "tools/call"]
    assert SEEN[2][1]["mcp-session-id"] == "S1"
    c.close()
    assert SEEN[-1][0] == "DELETE" and SEEN[-1][1]["mcp-session-id"] == "S1"
    assert len(c.timings["list_objects"]) == 1


def test_a_text_only_answer_is_read_as_json(server):
    Handler.mode = "json"
    c = LakeClient(server, "r")
    assert c.transport.call.__name__ == "call"
    c.transport.initialize()
    assert c.transport.call("text_only", {}) == {"objects": [{"id": "a"}]}


def test_refusal_and_protocol_errors(server):
    Handler.mode = "json"
    c = LakeClient(server, "r")
    c.transport.initialize()
    with pytest.raises(LakeRefused) as e:
        c.transport.call("boom", {})
    assert e.value.message == "No object x" and e.value.reason == "refused"
    with pytest.raises(LakeProtocolError) as e:
        c.transport.call("rpc", {})
    assert e.value.reason == "protocol"


def test_unreachable_and_deadline(server, monkeypatch):
    c = LakeClient("http://127.0.0.1:9/mcp", "r")
    with pytest.raises(LakeUnreachable) as e:
        c.list_types()
    assert e.value.reason == "unreachable"
    Handler.mode = "json"
    monkeypatch.setattr(lake, "DEADLINE", 0.2)
    c = LakeClient(server, "r")
    c.transport.initialize()
    with pytest.raises(LakeUnreachable) as e:
        c.transport.call("slow", {})
    assert e.value.reason == "deadline"


def test_only_a_refusal_and_a_connection_never_made_prove_that_nothing_was_written(server, monkeypatch):
    Handler.mode = "json"
    monkeypatch.setattr(lake, "DEADLINE", 0.2)
    c = LakeClient(server, "r")
    c.transport.initialize()
    proven = {}
    for tool in ("boom", "fault", "rpc", "http_500", "dropped", "slow"):
        with pytest.raises(LakeError) as e:
            c.transport.call(tool, {})
        proven[tool] = lake.changed_nothing(e.value)
    with pytest.raises(LakeUnreachable) as e:
        LakeClient("http://127.0.0.1:9/mcp", "r").transport.call("boom", {})
    assert lake.changed_nothing(e.value) and [tool for tool, sure in proven.items() if sure] == ["boom"]
