"""SPEC-327 B0 and B2: a local page model gets its long wait for one call, and an outage of the page endpoint (HTTP 429 or 500 and above)
has its own reason, `model_unavailable`, apart from a refusal. Invented files only; the endpoint is a loopback stub."""

import http.server
import threading

import pytest

from memory_os import model_roles, model_transport
from memory_os.model_roles import ModelRoles
from test_model_config import HEAD, LOCAL, OPENAI, write

DIGEST = "d" * 64


def roles_for(tmp_path, provider, job_use, rule=""):
    path = write(tmp_path, HEAD + provider + f'[jobs.read_pages]\nuse = ["{job_use}"]\n' + rule)
    return ModelRoles.from_env({"KOS_MODELS_CONFIG": path, "STUB_KEY": "k" * 8})


@pytest.fixture
def asked(monkeypatch):
    seen = []

    def ask(self, system, user, schema, timeout, **extra):
        seen.append(timeout)
        return {"text": "visible", "claims": [], "credits": []}
    monkeypatch.setattr(model_roles.Role, "ask", ask)
    return seen


def test_a_local_page_model_gets_285_seconds_for_one_call(tmp_path, asked):
    roles = roles_for(tmp_path, LOCAL, "mac_llm:m-local")
    roles.page_reader(DIGEST)(1, b"x", "scan")
    assert asked == [285]
    assert model_roles.LOCAL_CALL_SECONDS == 285 and model_roles.PAGE_BUDGET_SECONDS == 600


def test_a_cloud_page_model_keeps_90_seconds(tmp_path, asked):
    rule = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["pages"]\nsources = "all"\n'
    roles = roles_for(tmp_path, OPENAI, "openai:m-one", rule)
    roles.page_reader(DIGEST)(1, b"x", "scan")
    assert asked == [90]


def test_a_page_model_given_only_by_variables_keeps_90_seconds(asked):
    roles = ModelRoles.from_env({"MEMORY_OS_PAGE_MODEL": "m", "MEMORY_OS_PAGE_ENDPOINT": "http://127.0.0.1:9/v1"})
    roles.page_reader(DIGEST)(1, b"x", "scan")
    assert asked == [90]       # its locality is undeclared: no long wait


def test_the_long_call_never_passes_the_end_of_the_files_budget(tmp_path, asked, monkeypatch):
    roles = roles_for(tmp_path, LOCAL, "mac_llm:m-local")
    monkeypatch.setattr(model_roles, "PAGE_BUDGET_SECONDS", 100)
    roles.page_reader(DIGEST)(1, b"x", "scan")
    assert 99 <= asked[0] <= 100


class Answer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(self.server.status)
        self.end_headers()
        self.wfile.write(b"{}")


@pytest.mark.parametrize("status, reason", [(429, "model_unavailable"), (500, "model_unavailable"), (503, "model_unavailable"),
                                            (599, "model_unavailable"), (400, "model_refused"), (401, "model_key_refused"),
                                            (403, "model_refused"), (404, "model_refused"), (422, "model_refused")])
def test_the_page_endpoints_status_gives_its_reason(status, reason):
    server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
    server.status = status
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        answer = model_transport.exchange({"endpoint": f"http://127.0.0.1:{server.server_address[1]}/v1", "key": "", "timeout": 5,
                                           "payload": {"model": "m"}})
    finally:
        server.shutdown()
        server.server_close()
    assert answer == {"error": reason}
