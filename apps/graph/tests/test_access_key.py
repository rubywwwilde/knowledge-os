"""SPEC-362: the graph's `/mcp` client under access keys. A real loopback server stands in for the app."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from kos_graph import lake
from kos_graph.errors import LakeProtocolError


@pytest.fixture
def app(monkeypatch):
    seen = {"auth": [], "other": 0}
    answers = {"code": 200}

    class Other(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["other"] += 1
            self.send_response(200)
            self.end_headers()

        log_message = lambda *a: None  # noqa: E731

    other = HTTPServer(("127.0.0.1", 0), Other)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["auth"].append(self.headers.get("authorization"))
            self.rfile.read(int(self.headers.get("content-length") or 0))
            if answers["code"] == 302:
                self.send_response(302)
                self.send_header("location", f"http://127.0.0.1:{other.server_port}/")
            else:
                self.send_response(answers["code"])
                self.send_header("content-type", "application/json")
            self.end_headers()
            if answers["code"] == 200:
                self.wfile.write(json.dumps({"result": {}}).encode())

        log_message = lambda *a: None  # noqa: E731

    server = HTTPServer(("127.0.0.1", 0), Handler)
    for s in (server, other):
        Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(lake, "_key", lake._KEY_UNREAD)
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{other.server_port}")
    yield f"http://127.0.0.1:{server.server_port}/mcp", seen, answers
    server.shutdown()
    other.shutdown()


def test_the_key_leaves_the_environment_and_goes_as_a_bearer_header(app, monkeypatch):
    url, seen, _ = app
    monkeypatch.setenv(lake.KEY_VARIABLE, "kos_agent_invented")
    transport = lake.HttpTransport(url, "r1")
    assert lake.KEY_VARIABLE not in os.environ
    transport._post({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert seen["auth"] == ["Bearer kos_agent_invented"]
    assert lake.HttpTransport(url, "r2")._key == "kos_agent_invented"     # read once, kept for the run's other clients
    assert seen["other"] == 0                                              # the proxy of the environment was not asked


def test_no_redirect_is_followed_and_a_refusal_names_the_way_out(app, monkeypatch):
    url, seen, answers = app
    monkeypatch.delenv(lake.KEY_VARIABLE, raising=False)
    answers["code"] = 302
    with pytest.raises(LakeProtocolError):
        lake.HttpTransport(url, "r1")._post({})
    assert seen["other"] == 0
    for key, code, reason in ((None, 401, "key_needed"), ("kos_agent_invented", 401, "key_unknown"), ("kos_agent_invented", 403, "other_key")):
        answers["code"] = code
        monkeypatch.setattr(lake, "_key", key)
        with pytest.raises(lake.LakeKeyRefused) as refused:
            lake.HttpTransport(url, "r1")._post({})
        assert refused.value.reason == reason and lake.KEY_VARIABLE in refused.value.message
        assert lake.changed_nothing(refused.value)     # so the next command has no lost write to wait for
