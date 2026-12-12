"""Amendment 31: a deadline that bounds the whole call, a cap on the answer, a truncated answer rejected by name, a timeout not retried
(SPEC-069, AC-23). Invented text; stubs on loopback only; no model."""

import json
import socket
import time

import pytest

from kos_graph import fault, log
from kos_graph.extraction import draft as draft_mod, model as model_mod, prompt as prompt_mod
from kos_graph.extraction.registry_view import ModelView

from deadline_support import (Stub, answer_after, forever, one_byte_at_a_time, silent, wait_no_workers, workers_alive)
from extraction_support import answer, obj, registry_base
from test_extraction_model import CTX, GOOD, PROMPT, Transport, env, ok, source

DEADLINE = 2


@pytest.fixture(autouse=True)
def _log_and_fault():
    log.setup("00000000-0000-7000-8000-000000000031", 4, "process")
    fault.arm(None)
    yield
    fault.arm(None)
    assert wait_no_workers(1.0), "a worker thread of the transport is still alive"


def timed_post(stub_script, *, scheme="http", deadline=DEADLINE):
    stub = Stub(stub_script)
    try:
        transport = model_mod.HttpTransport(deadline=deadline)
        started = time.monotonic()
        with pytest.raises(TimeoutError) as caught:
            transport.post(f"{scheme}://127.0.0.1:{stub.port}/v1/chat/completions", {"Content-Type": "application/json"}, b"{}")
        elapsed = time.monotonic() - started
        deadline_at = started + deadline
        time.sleep(1.1 if not stub.closed_at else 0)
        for _ in range(30):
            if stub.closed_at:
                break
            time.sleep(0.1)
        return caught.value, elapsed, stub, deadline_at
    finally:
        stub.close()


OK_HEAD = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n"


@pytest.mark.parametrize("name, script, phase", [
    ("silent", silent, "headers"),
    ("trickled headers", lambda: one_byte_at_a_time(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"), "headers"),
    ("trickled body", lambda: forever(OK_HEAD, b"x"), "body"),
    ("short content length", lambda: iter([(0, b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\nConnection: close\r\n\r\n0123456789")]), "body"),
])
def test_a_call_ends_by_its_deadline_whatever_the_server_sends(name, script, phase):
    error, elapsed, stub, deadline_at = timed_post(script)
    assert DEADLINE <= elapsed <= DEADLINE + 1.0, name
    assert error.phase == phase and isinstance(error.bytes, int)
    if phase == "body" and name == "short content length":
        assert error.bytes == 10
    assert stub.closed_at and stub.closed_at[0] <= deadline_at + 1.0, "the connection was not closed within 1 s of the deadline"


def test_a_tls_handshake_that_is_never_answered_ends_by_its_deadline():
    error, elapsed, stub, deadline_at = timed_post(silent, scheme="https")
    assert DEADLINE <= elapsed <= DEADLINE + 1.0 and error.phase == "tls"
    assert stub.closed_at and stub.closed_at[0] <= deadline_at + 1.0


def test_a_timeout_log_line_names_the_phase_and_the_bytes(tmp_path, capsys):
    stub = Stub(lambda: forever(OK_HEAD, b"x", 0.2))
    try:
        setup = model_mod.configure(env(tmp_path, _local(tmp_path, f"http://127.0.0.1:{stub.port}/v1"), key=None), prompt=PROMPT)
        src = model_mod.ModelSource(setup, model_mod.HttpTransport(deadline=1), lambda s: None, run="r1")
        with pytest.raises(model_mod.ModelUnavailable) as caught:
            src.get(1, "invented prompt")
    finally:
        stub.close()
    line = next(l for l in capsys.readouterr().err.splitlines() if "MODEL_CALL_FAILED" in l)
    assert "reason=timeout" in line and "retry=no" in line and "phase=body" in line and "bytes=" in line and "ms=" in line
    ms = int(line.split("ms=")[1].split()[0])
    assert 1000 <= ms <= 2500
    assert caught.value.record.rejection == "timeout" and caught.value.record.answer_body is None


def _local(tmp_path, url):
    from test_extraction_model import local_models
    return local_models(tmp_path, url)


# ---- under the deadline

def good_body():
    return json.dumps({"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}], "usage": {}}).encode()


def test_a_200_answer_is_returned_whole_also_one_answered_just_before_the_deadline():
    for delay in (0, 1.5):
        stub = Stub(lambda d=delay: answer_after(d, good_body()))
        try:
            reply = model_mod.HttpTransport(deadline=DEADLINE).post(f"http://127.0.0.1:{stub.port}/v1/chat/completions", {}, b"{}")
        finally:
            stub.close()
        assert reply.status == 200 and json.loads(reply.body)["choices"][0]["finish_reason"] == "stop"
        assert wait_no_workers(1.0)


def test_a_302_is_returned_as_302_and_not_followed_and_no_proxy_is_used(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    stub = Stub(lambda: iter([(0, b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:1/never\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")]))
    try:
        reply = model_mod.HttpTransport(deadline=DEADLINE).post(f"http://127.0.0.1:{stub.port}/v1/chat/completions", {}, b"{}")
    finally:
        stub.close()
    assert reply.status == 302 and len(stub.accepted_at) == 1


def test_a_closed_port_gives_connection_error():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    with pytest.raises(ConnectionError):
        model_mod.HttpTransport(deadline=DEADLINE).post(f"http://127.0.0.1:{port}/v1/chat/completions", {}, b"{}")


def test_a_body_shorter_than_its_content_length_that_ends_is_a_connection_error_never_an_answer():
    import threading

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]

    def serve():
        conn, _ = listener.accept()
        conn.recv(65536)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\nConnection: close\r\n\r\n0123456789")
        conn.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        with pytest.raises(ConnectionError):
            model_mod.HttpTransport(deadline=DEADLINE).post(f"http://127.0.0.1:{port}/v1/chat/completions", {}, b"{}")
    finally:
        t.join(2)
        listener.close()


def _header_stub(family, host):
    import http.server

    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            seen.append([(k, v) for k, v in self.headers.items()])
            data = good_body()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    class Server(http.server.HTTPServer):
        address_family = family

    server = Server((host, 0), Handler)
    import threading
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen


@pytest.mark.parametrize("family, host, literal", [(socket.AF_INET, "127.0.0.1", "127.0.0.1"), (socket.AF_INET6, "::1", "[::1]")])
def test_the_headers_are_exactly_those_urllib_sent_and_one_authorization_header(family, host, literal):
    try:
        server, seen = _header_stub(family, host)
    except OSError:
        pytest.skip("no such loopback address on this host")
    try:
        url = f"http://{literal}:{server.server_port}/v1/chat/completions"
        reply = model_mod.HttpTransport(deadline=DEADLINE).post(
            url, {"Content-Type": "application/json", "Authorization": "Bearer invented-key"}, b"{}")
    finally:
        server.shutdown()
        server.server_close()
    import sys
    assert reply.status == 200 and len(seen) == 1
    names = [k for k, _ in seen[0]]
    assert sorted(names) == sorted(["Host", "Accept-Encoding", "Content-Length", "Content-Type", "Authorization", "User-Agent", "Connection"])
    got = dict(seen[0])
    assert got["User-Agent"] == "knowledge-os/1.0"      # the client's own name replaces urllib's (SPEC-096 amendment (j), j4)
    assert got["Connection"] == "close" and got["Accept-Encoding"] == "identity" and got["Authorization"] == "Bearer invented-key"
    assert got["Host"] == f"{literal}:{server.server_port}"


def test_the_address_is_derived_from_the_url():
    f = model_mod.request_address
    assert f("http://[::1]/v1/chat/completions") == ("::1", 80, "/v1/chat/completions")
    assert f("https://[::1]/v1/chat/completions") == ("::1", 443, "/v1/chat/completions")
    assert f("http://127.0.0.1:8080/v1/chat/completions") == ("127.0.0.1", 8080, "/v1/chat/completions")
    assert f("https://openrouter.ai/api/v1/chat/completions") == ("openrouter.ai", 443, "/api/v1/chat/completions")


# ---- the cap, the constants, the request

def test_the_constants_the_cap_in_every_request_and_the_closed_set_of_the_models_file():
    assert model_mod.DEADLINE_SECONDS == 240 and model_mod.MAX_ANSWER_TOKENS == 8192
    module = model_mod.load_module()
    assert "max_tokens" not in module.ALL_REQUEST_KEYS


def test_request_body_holds_the_cap_after_response_format_and_before_the_request_table(tmp_path):
    setup = model_mod.configure(env(tmp_path, GOOD + '[jobs.extract_graph.request]\nreasoning_effort = "low"\n'), prompt=PROMPT)
    for hint in (None, "a hint"):
        keys = list(json.loads(model_mod.request_body(setup, "p", retry_hint=hint)))
        assert keys == ["model", "messages", "response_format", "max_tokens", "reasoning_effort"]
        assert json.loads(model_mod.request_body(setup, "p", retry_hint=hint))["max_tokens"] == 8192


# ---- a truncated answer

def length(content="{}"):
    body = {"choices": [{"message": {"content": content}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 8192, "completion_tokens_details": {"reasoning_tokens": 0}}}
    return model_mod.Response(200, {}, json.dumps(body).encode())


def finishing(content, finish):
    body = {"choices": [{"message": {"content": content}, "finish_reason": finish}], "usage": {}}
    return model_mod.Response(200, {}, json.dumps(body).encode())


VALID_STAGE = json.dumps({"items": [{"id": "a", "kind": "object", "type": "person", "name": "Kamila", "aliases": [],
                                     "match": "new", "quote": "Kamila came."}]})


def staged_ctx():
    return draft_mod.StageContext.__new__(draft_mod.StageContext)


def test_finish_is_logged_stop_none_and_other(tmp_path, capsys):
    for reply, expected in ((finishing("{}", "stop"), "finish=stop"), (ok("{}"), "finish=-"), (finishing("{}", "content_filter"), "finish=other"),
                            (length(), "finish=length")):
        src, _, _ = source(tmp_path, reply)
        record = src.get(1, "p")
        assert record.finish == expected.split("=")[1]
    err = capsys.readouterr().err
    for expected in ("finish=stop", "finish=-", "finish=other", "finish=length"):
        assert expected in err
    assert "content_filter" not in err


def test_a_single_run_rejects_a_truncated_answer_even_when_its_text_is_valid_and_sends_the_same_request_twice(tmp_path, capsys):
    valid = answer(obj("a", "person", "Kamila", "Kamila came."))
    src, transport, _ = source(tmp_path, length(valid), length(valid))
    got = model_mod.obtain(src, CTX, "p", run="r1")
    assert got.items is None and [f["reason"] for f in got.failures] == ["answer_truncated", "answer_truncated"]
    assert [c.rejection for c in got.calls] == ["answer_truncated"] * 2 and transport.calls[0][2] == transport.calls[1][2]
    err = capsys.readouterr().err
    assert err.count("ANSWER_REJECTED") == 2 and "reason=answer_truncated" in err and "finish=length" in err
    src, transport, _ = source(tmp_path, length(valid), finishing(valid, "stop"))
    assert model_mod.obtain(src, CTX, "p").items


def test_a_staged_pass_retries_a_truncated_answer_with_the_hint_for_the_whole_answer(tmp_path):
    from staged_support import roots
    answer_text = roots()
    src, transport, _ = source(tmp_path, length(answer_text), length(answer_text))
    ctx = _stage_ctx()
    got = model_mod.obtain(src, ctx, "p", stage="roots", system_line="s")
    assert got.items is None and [f["reason"] for f in got.failures] == ["answer_truncated"] * 2
    assert [f["stage"] for f in got.failures] == ["roots", "roots"]
    first, second = (json.loads(c[2]) for c in transport.calls)
    assert second["messages"][:2] == first["messages"] and len(second["messages"]) == 3
    assert second["messages"][2] == {"role": "user", "content": (
        "Your previous answer was refused: answer_truncated at $. Write the whole JSON object again and follow the rules above.")}
    src, transport, _ = source(tmp_path, length(answer_text), finishing(answer_text, "stop"))
    assert model_mod.obtain(src, ctx, "p", stage="roots", system_line="s").items == []


def _stage_ctx():
    view = ModelView(registry_base())
    return draft_mod.StageContext(stage="roots", view=view, labels=frozenset({"K-0000"}), has_meeting=False) \
        if "stage" in draft_mod.StageContext.__dataclass_fields__ else draft_mod.StageContext(view, frozenset({"K-0000"}), False)


def test_answer_truncated_joins_the_reasons():
    assert "answer_truncated" in draft_mod.REASONS and "answer_truncated" in draft_mod.STAGE_REASONS


# ---- a timeout is not retried, a failed request is kept

def test_a_timeout_is_one_failed_line_with_ms_and_no_sleep_and_a_429_still_waits(tmp_path, capsys):
    src, transport, sleeps = source(tmp_path, TimeoutError(), ok("{}"))
    with pytest.raises(model_mod.ModelUnavailable):
        src.get(1, "p")
    assert sleeps == [] and len(transport.calls) == 1
    line = next(l for l in capsys.readouterr().err.splitlines() if "MODEL_CALL_FAILED" in l)
    assert "reason=timeout" in line and "retry=no" in line and "ms=" in line


@pytest.mark.parametrize("reply, reason", [(model_mod.Response(503, {}, b"down"), "server_error"), (ConnectionError(), "unreachable"),
                                           (TimeoutError(), "timeout")])
def test_every_request_that_fails_leaves_its_last_try_in_the_kept_calls(tmp_path, reply, reason):
    src, _, _ = source(tmp_path, reply, reply, reply)
    src.sleep = lambda s: None
    with pytest.raises(model_mod.ModelUnavailable) as caught:
        model_mod.obtain(src, CTX, "p", run="r1")
    calls = caught.value.calls
    assert len(calls) == 1 and calls[0].rejection == reason and calls[0].answer_body is None and calls[0].request_sha256


def test_an_answer_after_a_retried_failure_does_not_keep_the_failures_reason(tmp_path):
    src, _, _ = source(tmp_path, model_mod.Response(429, {}, b""), ok("{}"))
    src.sleep = lambda s: None
    record = src.get(1, "p")
    assert record.rejection is None and record.http_status == 200
