"""The transport child: its mapping of replies, and a complete answer is never lost to its own timer."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from memory_os import model_roles, model_transport
from memory_os.model_roles import ModelError, Role

TESTS = Path(__file__).parent
LAUNCHER = str(TESTS / "fixtures" / "transport_launcher.py")
ANSWER = {"ok": True, "text": "x" * 40}


@contextmanager
def stub(reply, delay=0.0):
    """A loopback Chat Completions endpoint answering `reply = (status, body)` after `delay` seconds."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            time.sleep(delay)
            status, body = reply
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def completion(finish="stop", refusal=None, content=json.dumps(ANSWER)):
    return 200, {"choices": [{"finish_reason": finish, "message": {"content": content, "refusal": refusal}}]}


def request(endpoint, timeout=30, **extra):
    return {"endpoint": endpoint, "key": "", "timeout": timeout, **extra,
            "payload": {"model": "fixture", "messages": []}}


@pytest.mark.parametrize("reply, expected", [
    (completion("stop"), {"content": json.dumps(ANSWER)}),
    (completion("length"), {"error": "model_answer_truncated"}),
    (completion("length", refusal="no"), {"error": "model_refused"}),
    (completion("content_filter"), {"error": "model_refused"}),
    (completion("tool_calls"), {"error": "model_refused"}),
    (completion("stop", refusal="no"), {"error": "model_refused"}),
    ((503, {"error": "busy"}), {"error": "model_unavailable"}),     # SPEC-327 B2: an outage is not a refusal
    ((500, {"error": "failing"}), {"error": "model_unavailable"}),
    ((429, {"error": "slow down"}), {"error": "model_unavailable"}),
    ((400, {"error": "bad request"}), {"error": "model_refused"}),
    ((404, {"error": "no such model"}), {"error": "model_refused"}),
])
def test_the_reply_is_mapped_to_a_stable_code(reply, expected):
    with stub(reply) as endpoint:
        assert model_transport.exchange(request(endpoint)) == expected


@pytest.mark.parametrize("error, code", [
    (ConnectionRefusedError(), "refused"), (ConnectionResetError(), "reset"), (BrokenPipeError(), "reset"),
    (model_transport.http.client.RemoteDisconnected("x"), "reset"),
    (model_transport.socket.gaierror(), "dns"), (model_transport.ssl.SSLError(), "tls"),
    (model_transport.http.client.BadStatusLine("x"), "http_protocol"), (OSError(), "os_error"),
])
def test_an_unreachable_endpoint_is_reported_with_a_closed_class_code(error, code):
    assert model_transport.transport_error(error) == code


def test_a_closed_port_reports_refused_through_the_whole_child():
    with stub(completion()) as endpoint:
        pass  # the port is closed again
    with pytest.raises(ModelError, match="model_unreachable") as caught:
        Role("fixture", endpoint, "").ask("s", "u", {}, 20)
    assert (caught.value.child_end, caught.value.transport_error) == ("exit_ok", "refused")
    assert isinstance(caught.value.elapsed_ms, int)


def child(endpoint, launcher=LAUNCHER, parent=None, timeout=30):
    payload = json.dumps(request(endpoint, timeout, parent_pid=parent or os.getpid())).encode()
    return subprocess.run([sys.executable, "-I", "-S", launcher], input=payload, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env={}, timeout=60, check=False)


def test_a_complete_answer_survives_a_1_ms_timer_in_300_of_300_calls():
    with stub(completion()) as endpoint, ThreadPoolExecutor(8) as pool:
        done = list(pool.map(lambda _: child(endpoint), range(300)))
    assert [row.returncode for row in done] == [0] * 300
    assert all(json.loads(row.stdout) == {"content": json.dumps(ANSWER)} for row in done)


def test_a_stable_error_result_is_also_written_with_status_0():
    with stub((503, {})) as endpoint:
        done = child(endpoint)
    assert done.returncode == 0 and json.loads(done.stdout) == {"error": "model_unavailable"}
    with stub((400, {})) as endpoint:
        done = child(endpoint)
    assert done.returncode == 0 and json.loads(done.stdout) == {"error": "model_refused"}


def test_the_product_child_has_the_documented_half_second_interval():
    assert model_transport.OWNER_CHECK_SECONDS == 0.5


def test_a_child_whose_parent_is_gone_exits_within_a_second():
    # The middle process starts the real child against an endpoint that never answers, prints the
    # child's pid and exits: the child is orphaned during the exchange.
    middle = (
        "import json, subprocess, sys, os\n"
        f"p = subprocess.Popen([sys.executable, '-I', '-S', {str(Path(model_transport.__file__))!r}], "
        "stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={})\n"
        "p.stdin.write(json.dumps({**json.loads(sys.argv[1]), 'parent_pid': os.getpid()}).encode())\n"
        "p.stdin.close()\n"
        "print(p.pid, flush=True)\n"
        "import time; time.sleep(0.6)\n"  # the child is past its start and waiting on the endpoint
    )
    with stub(completion(), delay=20) as endpoint:
        started = subprocess.run([sys.executable, "-c", middle, json.dumps(request(endpoint, 60))],
                                 capture_output=True, text=True, timeout=30)
        pid = int(started.stdout)
        left = time.monotonic()
        while time.monotonic() - left < 5:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.02)
        assert time.monotonic() - left < 1.0
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_the_parent_stays_strict_about_a_child_that_did_not_exit_with_status_0(monkeypatch):
    output = json.dumps({"content": json.dumps(ANSWER)}).encode()
    for code, end in ((-signal.SIGALRM, "signal_alarm"), (-signal.SIGKILL, "signal_other"), (1, "exit_error")):
        monkeypatch.setattr(subprocess, "run", lambda *a, code=code, **k: subprocess.CompletedProcess([], code, output))
        with pytest.raises(ModelError, match="model_unreachable") as caught:
            Role("fixture", "http://127.0.0.1", "").ask("s", "u", {}, 5)
        assert caught.value.child_end == end and caught.value.transport_error is None


def test_how_the_child_ended_is_classified_for_the_other_ends(monkeypatch):
    role = Role("fixture", "http://127.0.0.1", "")

    def expire(*args, **kwargs):
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(subprocess, "run", expire)
    with pytest.raises(ModelError, match="model_timeout") as caught:
        role.ask("s", "u", {}, 5)
    assert caught.value.child_end == "parent_timeout"

    def missing(*args, **kwargs):
        raise FileNotFoundError("x")

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(ModelError, match="model_unreachable") as caught:
        role.ask("s", "u", {}, 5)
    assert caught.value.child_end == "spawn_failed"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0, b"not json"))
    with pytest.raises(ModelError, match="model_answer_invalid") as caught:
        role.ask("s", "u", {}, 5)
    assert caught.value.child_end == "output_unreadable"


def test_the_real_child_returns_the_answer_through_role_ask(monkeypatch):
    with stub(completion()) as endpoint:
        assert Role("fixture", endpoint, "").ask("s", "u", {}, 20) == ANSWER
    monkeypatch.setattr(model_roles, "TRANSPORT", LAUNCHER)
    with stub(completion()) as endpoint:
        assert Role("fixture", endpoint, "").ask("s", "u", {}, 20) == ANSWER
