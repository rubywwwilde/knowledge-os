"""The test stand's stub (SPEC-105, "The test stand's stub", AC-14): `scenarios/answer_stub.py` started as a subprocess on a free
loopback port, scripted by a file, controlled and read over its two stand routes."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from support import APP

STUB = APP / "scenarios" / "answer_stub.py"
KEY = "sk-invented-key-0001"
CHECK_FORMAT = {"type": "json_schema", "json_schema": {"name": "check", "schema": {}}}
ANSWER_FORMAT = {"type": "json_schema", "json_schema": {"name": "answer", "schema": {}}}
MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "S1 (cites 1): A decision.\nS2 (cites 1): A date."}]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Stand:
    def __init__(self, process, port):
        self.process, self.port = process, port
        self.ready = json.loads(process.stdout.readline())

    def call(self, method: str, path: str, body=None, headers=None, raw: bytes | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
            connection.request(method, path, data, {"Content-Type": "application/json", **(headers or {})})
            response = connection.getresponse()
            payload = response.read()
            return response.status, dict(response.getheaders()), payload
        finally:
            connection.close()

    def post(self, path: str, body: dict, **more):
        status, headers, payload = self.call("POST", path, body, **more)
        return status, headers, payload

    def chat(self, format: dict = ANSWER_FORMAT, **more):
        return self.post("/chat/completions", {"model": "m", "messages": MESSAGES, "response_format": format}, **more)

    def script(self, script: dict):
        return self.call("POST", "/__stub/script", script)

    def requests(self) -> dict:
        return json.loads(self.call("GET", "/__stub/requests")[2])


@contextlib.contextmanager
def started(tmp_path, script, *extra):
    path = tmp_path / "script.json"
    path.write_text(json.dumps(script))
    port = free_port()
    # stdin is a pipe this process alone holds: its close, by exit or by SIGKILL, is the stub's request to stop (no teardown runs then).
    process = subprocess.Popen([sys.executable, "-B", str(STUB), "--port", str(port), "--script", str(path), *extra],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env={**os.environ, "KOS_SEARCH_EXIT_WITH_HOST": "1"})
    try:
        yield Stand(process, port)
    finally:
        process.stdin.close()
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        process.stdout.close()
        process.stderr.close()


def message_of(payload: bytes) -> str:
    return json.loads(payload)["choices"][0]["message"]["content"]


def test_it_prints_its_ready_line_and_answers_on_loopback_only(tmp_path):
    with started(tmp_path, {}) as stand:
        assert stand.ready == {"url": f"http://127.0.0.1:{stand.port}", "pid": stand.process.pid}
        status, _headers, payload = stand.chat()
        assert status == 200 and json.loads(message_of(payload))["statements"][0]["cites"] == [1]    # `tests/stub.py`'s default


def test_an_answer_call_gets_the_scripts_content_and_cost_and_a_check_call_its_own_lists_step(tmp_path):
    script = {"answer": [{"content": {"answerable": True, "statements": [], "missing": "x"}, "cost": 0.005}],
              "check": [{"content": {"verdicts": [{"item": "S1", "verdict": "overstated", "reason": "stronger_than_source", "absence": False, "support": []}]}, "cost": None}]}
    with started(tmp_path, script) as stand:
        status, _h, payload = stand.chat()
        assert status == 200 and json.loads(message_of(payload)) == {"answerable": True, "statements": [], "missing": "x"}
        assert json.loads(payload)["usage"]["cost"] == 0.005 and json.loads(payload)["provider"] == "Stub_Up"
        status, _h, payload = stand.chat(CHECK_FORMAT)
        assert json.loads(message_of(payload)) == {"verdicts": [{"item": "S1", "verdict": "overstated", "reason": "stronger_than_source", "absence": False, "support": []}]}
        assert "cost" not in json.loads(payload)["usage"]


def test_the_defaults_answer_a_check_with_every_statement_supported_and_cost_what_the_spec_says(tmp_path):
    with started(tmp_path, {}) as stand:
        _s, _h, payload = stand.chat(CHECK_FORMAT)
        assert json.loads(message_of(payload)) == {"verdicts": [
            {"item": f"S{n}", "verdict": "supported", "reason": "matches", "absence": False, "support": [1]} for n in (1, 2)]}
        assert json.loads(payload)["usage"]["cost"] == 0.0004
        assert json.loads(stand.chat()[2])["usage"]["cost"] == 0.0008
        _s, _h, payload = stand.post("/embeddings", {"input": ["a", "b"], "dimensions": 4})
        data = json.loads(payload)
        assert [len(row["embedding"]) for row in data["data"]] == [4, 4] and data["usage"]["cost"] == 4.8e-07
        _s, _h, payload = stand.post("/rerank", {"query": "pilot week", "documents": ["the pilot week", "harbour"]})
        rows = json.loads(payload)["results"]
        assert [row["index"] for row in rows] == [0, 1] and rows[0]["relevance_score"] > rows[1]["relevance_score"]


def test_each_list_is_consumed_in_order_and_the_last_step_repeats(tmp_path):
    script = {"answer": [{"content": {"n": 1}}, {"content": {"n": 2}}], "check": [{"content": {"verdicts": []}}]}
    with started(tmp_path, script) as stand:
        seen = [json.loads(message_of(stand.chat()[2]))["n"] for _ in range(4)]
        assert seen == [1, 2, 2, 2]
        for _ in range(3):
            assert json.loads(message_of(stand.chat(CHECK_FORMAT)[2])) == {"verdicts": []}
        steps = [(r["kind"], r["step"]) for r in stand.requests()["requests"]]
        assert steps == [("answer", 0), ("answer", 1), ("answer", 1), ("answer", 1)] + [("check", 0)] * 3


def test_a_status_with_retry_after_a_delay_and_the_two_wrong_replies(tmp_path):
    script = {"answer": [{"status": 429, "retry_after": 5}, {"status": 500}, {"delay": 0.4}, {"wrong": "content"}, {"wrong": "body"}]}
    with started(tmp_path, script) as stand:
        status, headers, payload = stand.chat()
        assert status == 429 and headers["Retry-After"] == "5" and json.loads(payload) == {"error": "x"}
        status, headers, payload = stand.chat()
        assert status == 500 and "Retry-After" not in headers and json.loads(payload) == {"error": "x"}
        started_at = time.monotonic()
        status, _h, payload = stand.chat()
        assert status == 200 and time.monotonic() - started_at >= 0.4
        status, _h, payload = stand.chat()
        assert status == 200 and message_of(payload) == "this is not json" and json.loads(payload)["choices"]
        status, _h, payload = stand.chat()
        assert status == 200
        with pytest.raises(ValueError):
            json.loads(payload)


def test_a_request_the_stub_still_delays_is_already_recorded(tmp_path):
    with started(tmp_path, {"check": [{"delay": 2}]}) as stand:
        import threading

        thread = threading.Thread(target=lambda: stand.chat(CHECK_FORMAT), daemon=True)
        thread.start()
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and stand.requests()["count"] == 0:
            time.sleep(0.05)
        assert [r["kind"] for r in stand.requests()["requests"]] == ["check"]
        thread.join(timeout=10)


def test_the_script_is_replaced_over_the_control_route_and_a_malformed_one_changes_nothing(tmp_path):
    with started(tmp_path, {"answer": [{"status": 500}]}) as stand:
        assert stand.chat()[0] == 500
        status, _h, payload = stand.script({"answer": [{"content": {"n": 7}}]})
        assert status == 200 and json.loads(payload) == {"ok": True}
        assert json.loads(message_of(stand.chat()[2])) == {"n": 7}
        for bad in ({"answer": [{"status": 99}]}, {"answer": [{"color": "red"}]}, {"other": []}, {"answer": {}}, [], {"check": [{"content": 1}]},
                    {"embed": [{"content": {}}]}, {"answer": [{"delay": 121}]}, {"answer": [{"retry_after": -1}]},
                    {"answer": [{"wrong": "other"}]}, {"answer": [{"cost": -1}]}):
            status, _h, payload = stand.script(bad)
            assert status == 400 and json.loads(payload)["ok"] is False, bad
        assert json.loads(message_of(stand.chat()[2])) == {"n": 7}        # the script that stood still stands
        assert stand.call("POST", "/__stub/script", raw=b"not json")[0] == 400
        stand.script({"answer": [{"content": {"n": 1}}, {"content": {"n": 2}}]})
        assert json.loads(message_of(stand.chat()[2])) == {"n": 1}         # a new script restarts every list


def test_the_requests_are_listed_by_kind_without_the_authorization_header(tmp_path):
    with started(tmp_path, {}) as stand:
        stand.chat(headers={"Authorization": f"Bearer {KEY}", "X-Session-Id": "abc"})
        stand.chat(CHECK_FORMAT, headers={"Authorization": "Bearer wrong"})
        stand.post("/embeddings", {"input": ["x"]})
        stand.post("/rerank", {"query": "q", "documents": ["d"]})
        listed = stand.requests()
        assert listed["count"] == 4 and [r["kind"] for r in listed["requests"]] == ["answer", "check", "embed", "rerank"]
        assert [r["seq"] for r in listed["requests"]] == [1, 2, 3, 4]
        first = listed["requests"][0]
        assert first["authOk"] is True and first["headers"]["x-session-id"] == "abc" and "authorization" not in first["headers"]
        assert listed["requests"][1]["authOk"] is False and listed["requests"][2]["authOk"] is False
        assert all("authorization" not in r["headers"] for r in listed["requests"])
        assert first["body"]["response_format"]["json_schema"]["name"] == "answer" and first["status"] == 200
        assert first["path"] == "/chat/completions" and stand.call("GET", "/__stub/other")[0] == 404
        assert stand.call("POST", "/elsewhere", {})[0] == 404 and stand.requests()["count"] == 4


def test_record_writes_the_same_records_to_a_file_of_mode_600(tmp_path):
    record = tmp_path / "requests.jsonl"
    with started(tmp_path, {"answer": [{"status": 503}]}, "--record", str(record)) as stand:
        stand.chat()
        stand.chat(CHECK_FORMAT)
        listed = stand.requests()["requests"]
    lines = [json.loads(line) for line in record.read_text().splitlines()]
    assert lines == listed and [(r["kind"], r["status"]) for r in lines] == [("answer", 503), ("check", 200)]
    assert stat.S_IMODE(os.stat(record).st_mode) == 0o600


def test_one_stderr_line_per_request_and_none_of_a_body(tmp_path):
    with started(tmp_path, {"answer": [{"status": 500}]}) as stand:
        stand.chat(headers={"Authorization": f"Bearer {KEY}"})
        stand.chat(CHECK_FORMAT)
        stand.process.send_signal(signal.SIGTERM)
        assert stand.process.wait(timeout=10) == 0
        err = stand.process.stderr.read()
    assert err.splitlines() == ["STUB_REQUEST seq=1 kind=answer status=500 step=0", "STUB_REQUEST seq=2 kind=check status=200 step=-"]


def refused(tmp_path, script_text=None, port=None, missing_script=False):
    path = tmp_path / "script.json"
    if script_text is not None:
        path.write_text(script_text)
    command = [sys.executable, "-B", str(STUB), "--port", str(port if port is not None else free_port()),
               "--script", str(tmp_path / "missing.json" if missing_script else path)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=30)
    return done.returncode, done.stderr.strip(), done.stdout


@pytest.mark.parametrize("port", ["0", "1023", "65536", "-5", "abc", "80", "+5000", " 5000 ", "5000\n", "５０００", ""])
def test_a_port_outside_1024_to_65535_exits_2(tmp_path, port):
    assert refused(tmp_path, "{}", port=port) == (2, "STUB_REFUSED reason=port_invalid", "")


@pytest.mark.parametrize("text", ["not json", "[]", '{"answer": [{"status": 99}]}', '{"unknown": []}', '{"answer": [{"content": 5}]}'])
def test_a_malformed_script_file_exits_2(tmp_path, text):
    assert refused(tmp_path, text) == (2, "STUB_REFUSED reason=script_malformed", "")


def test_an_unreadable_script_file_and_a_port_in_use_exit_2(tmp_path):
    assert refused(tmp_path, missing_script=True) == (2, "STUB_REFUSED reason=script_unreadable", "")
    with started(tmp_path, {}) as stand:
        other = tmp_path / "other"
        other.mkdir()
        (other / "script.json").write_text("{}")
        assert refused(other, "{}", port=stand.port) == (2, "STUB_REFUSED reason=port_in_use", "")


def test_sigint_and_sigterm_end_it_with_exit_0(tmp_path):
    for sig in (signal.SIGTERM, signal.SIGINT):
        folder = tmp_path / sig.name
        folder.mkdir()
        with started(folder, {}) as stand:
            stand.process.send_signal(sig)
            assert stand.process.wait(timeout=10) == 0


def test_an_absent_or_empty_list_records_step_null_and_an_empty_or_unreadable_body_records_null(tmp_path):
    with started(tmp_path, {"embed": []}) as stand:
        stand.chat(CHECK_FORMAT)
        stand.post("/embeddings", {"input": ["x"]})
        assert stand.call("POST", "/chat/completions", raw=b"")[0] == 200
        assert stand.call("POST", "/chat/completions", raw=b"not json")[0] == 200
        records = stand.requests()["requests"]
    assert [r["step"] for r in records] == [None, None, None, None]
    assert [r["body"] is None for r in records] == [False, False, True, True]
    assert [r["kind"] for r in records] == ["check", "embed", "answer", "answer"]


def test_a_record_path_that_cannot_be_opened_exits_2_and_an_existing_file_becomes_mode_600(tmp_path):
    script = tmp_path / "script.json"
    script.write_text("{}")
    done = subprocess.run([sys.executable, "-B", str(STUB), "--port", str(free_port()), "--script", str(script), "--record",
                           str(tmp_path / "missing" / "r.jsonl")], capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stderr.strip(), done.stdout) == (2, "STUB_REFUSED reason=record_unwritable", "")
    existing = tmp_path / "old.jsonl"
    existing.write_text("")
    existing.chmod(0o644)
    (tmp_path / "run").mkdir()
    with started(tmp_path / "run", {}, "--record", str(existing)):
        assert stat.S_IMODE(os.stat(existing).st_mode) == 0o600


def test_a_content_length_that_is_not_a_number_gets_400_and_the_stub_goes_on(tmp_path):
    with started(tmp_path, {}) as stand:
        with socket.create_connection(("127.0.0.1", stand.port), timeout=10) as sock:
            sock.sendall(b"POST /chat/completions HTTP/1.1\r\nHost: x\r\nContent-Length: abc\r\n\r\n{}")
            reply = b"".join(iter(lambda: sock.recv(4096), b""))        # the server closes after the 400: read to the end
        assert reply.startswith(b"HTTP/1.1 400") and b'{"error":"x"}' in reply
        assert stand.chat()[0] == 200
        records = stand.requests()["requests"]
        assert [(r["kind"], r["status"], r["body"] is None) for r in records[:1]] == [("answer", 400, True)] and records[1]["status"] == 200
        assert stand.process.poll() is None


def test_wrong_content_on_embed_and_rerank_is_a_body_that_is_not_json(tmp_path):
    with started(tmp_path, {"embed": [{"wrong": "content"}], "rerank": [{"wrong": "content"}]}) as stand:
        for path, body in (("/embeddings", {"input": ["x"]}), ("/rerank", {"query": "q", "documents": ["d"]})):
            status, _h, payload = stand.post(path, body)
            assert status == 200
            with pytest.raises(ValueError):
                json.loads(payload)


def test_a_router_call_and_a_selection_call_have_their_own_lists(tmp_path):
    router = {"model": "m", "messages": [{"role": "system", "content": "You route a question to the graph or to the notes."},
                                         {"role": "user", "content": "q"}], "max_tokens": 16}
    select = {"model": "m", "query": "q", "documents": ['a — x | current — "quote"', 'b — y | no longer current — "quote"']}
    script = {"route": [{"content": "graph", "cost": 0.5}], "select": [{"scores": [0.2, 0.9]}]}
    with started(tmp_path, script) as stand:
        status, _h, payload = stand.post("/chat/completions", router)
        assert status == 200 and message_of(payload) == "graph" and json.loads(payload)["usage"]["cost"] == 0.5
        status, _h, payload = stand.post("/rerank", select)
        assert [row["relevance_score"] for row in sorted(json.loads(payload)["results"], key=lambda r: r["index"])] == [0.2, 0.9]
        plain = stand.post("/rerank", {"model": "m", "query": "q", "documents": ["a", "b"]})[2]
        assert json.loads(plain)["usage"]["cost"] == 4.8e-07
        assert [r["kind"] for r in stand.requests()["requests"]] == ["route", "select", "rerank"]


def test_a_killed_starter_does_not_leave_the_stub_running(tmp_path):
    code = ("import sys, time\nsys.path.insert(0, sys.argv[1])\nfrom pathlib import Path\nfrom test_answer_stub import started\n"
            "with started(Path(sys.argv[2]), {}) as stand:\n    print(stand.process.pid, flush=True)\n    time.sleep(300)\n")
    holder = subprocess.Popen([sys.executable, "-B", "-c", code, str(Path(__file__).parent), str(tmp_path)], stdout=subprocess.PIPE, text=True)
    stub = 0
    try:
        stub = int(holder.stdout.readline())
        os.kill(stub, 0)
        os.kill(holder.pid, signal.SIGKILL)       # no teardown runs, as when a run is killed
        holder.wait()
        end = time.monotonic() + 20
        gone = False
        while time.monotonic() < end and not gone:
            try:
                os.kill(stub, 0)
                time.sleep(0.2)
            except ProcessLookupError:
                gone = True
        assert gone, "the stub outlived its killed starter"
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait()
        if stub:
            try:
                os.kill(stub, signal.SIGTERM)
            except ProcessLookupError:
                pass
