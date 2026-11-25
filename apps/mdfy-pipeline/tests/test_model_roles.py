import json
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from memory_os import model_roles
from memory_os.description import validate_description
from memory_os.model_roles import ModelError, ModelRoles, Role


def test_disabled_and_partial_configuration():
    assert ModelRoles.from_env({}) == ModelRoles()
    for env in [
        {"MEMORY_OS_PAGE_MODEL": "fixture"},
        {"MEMORY_OS_PAGE_ENDPOINT": "http://127.0.0.1"},
        {"MEMORY_OS_RESTRICT_MODEL_ACCESS": "1"},
        {"MEMORY_OS_ALLOWED_PAGES": "2"},
        {"MEMORY_OS_PAGE_ENDPOINT": "https://example.invalid", "MEMORY_OS_PAGE_MODEL": "fixture"},
        {"MEMORY_OS_PAGE_ENDPOINT": "http://example.invalid", "MEMORY_OS_PAGE_MODEL": "fixture"},
    ]:
        with pytest.raises(ModelError, match="invalid_model_config"):
            ModelRoles.from_env(env)


def test_scope_is_checked_before_any_model_dispatch(monkeypatch):
    env = {"MEMORY_OS_RESTRICT_MODEL_ACCESS": "1", "MEMORY_OS_ALLOWED_MODEL": "fixture",
           "MEMORY_OS_ALLOWED_SHA256": "1"*64, "MEMORY_OS_ALLOWED_PAGES": "2,4",
           "OPENAI_API_KEY": "dummy"}
    for role in ("TEXT", "PAGE"):
        env[f"MEMORY_OS_{role}_MODEL"] = "fixture"
        env[f"MEMORY_OS_{role}_ENDPOINT"] = "https://api.openai.com/v1"
    roles = ModelRoles.from_env(env)
    monkeypatch.setattr(Role, "ask", lambda *a: {"text": "visible", "claims": [], "credits": []})
    assert roles.page_reader("1"*64)(2, b"x", "mixed") == {"text": "visible", "claims": [], "credits": []}
    with pytest.raises(ModelError, match="page_not_authorized"):
        roles.page_reader("1"*64)(3, b"x", "mixed")
    with pytest.raises(ModelError, match="source_not_authorized"):
        roles.describe("2"*64, "native")
    env["MEMORY_OS_PAGE_MODEL"] = "other"
    with pytest.raises(ModelError, match="invalid_model_config"):
        ModelRoles.from_env(env)


def test_description_validation():
    header = dict(doc_type="article", topic="A topic", summary="An excerpt.", tags=["a", "a"],
                  people=[], organizations=[], places=[])
    assert validate_description(header)["tags"] == ["a"]
    for changes in ({"tags": []}, {"summary": 17}, {"people": ["a"*121]}, {"topic": "a\u0000b"},
                    {"sha256": "fake"}, {"places": [None]}, {"doc_type": "invented"}):
        with pytest.raises(ValueError):
            validate_description(header | changes)


@pytest.mark.parametrize("content", ['{"sections":[],"sections":[]}', '{"value":NaN}'])
def test_role_rejects_non_strict_json_answer(monkeypatch, content):
    output = json.dumps({"content": content}).encode("utf-8")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess([], 0, output))
    role = Role("fixture", "http://127.0.0.1", "")
    with pytest.raises(ModelError, match="model_answer_invalid"):
        role.ask("test", "fiction", {}, 1)


@contextmanager
def endpoint(action):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.server.calls += 1
            action(self)
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.calls = 0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Role("fixture", f"http://127.0.0.1:{server.server_port}", ""), server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_trickling_response_has_absolute_deadline():
    def slow(handler):
        handler.send_response(200)
        handler.end_headers()
        for _ in range(30):
            try:
                handler.wfile.write(b" ")
                handler.wfile.flush()
                time.sleep(0.1)
            except OSError:
                break
    with endpoint(slow) as (role, server):
        start = time.monotonic()
        with pytest.raises(ModelError, match="model_timeout"):
            role.ask("test", "fiction", {}, 0.8)
        assert time.monotonic() - start < 2
        assert server.calls == 1


def test_redirect_is_never_followed():
    def redirect(handler):
        handler.send_response(307)
        handler.send_header("Location", "/other")
        handler.end_headers()
    with endpoint(redirect) as (role, server):
        with pytest.raises(ModelError, match="model_refused"):
            role.ask("test", "fiction", {}, 2)
        assert server.calls == 1


def test_page_call_budget_is_per_conversion(monkeypatch):
    monkeypatch.setattr(model_roles, "PAGE_CALLS", 1)
    monkeypatch.setattr(Role, "ask", lambda *args: {"text": "fixture", "claims": [], "credits": []})
    roles = ModelRoles(page_role=Role("fixture", "http://127.0.0.1", ""))
    read = roles.page_reader("x")
    assert read(1, b"x", "mixed") == {"text": "fixture", "claims": [], "credits": []}
    with pytest.raises(ModelError, match="model_budget"):
        read(2, b"x", "scan")
    assert roles.page_reader("x")(2, b"x", "scan") == {"text": "fixture", "claims": [], "credits": []}
