"""Exercise request validation and lifecycle at the service's process boundary."""

import http.client
import hashlib
import json
import os
import select
import signal
import socket
import subprocess
import sys
from contextlib import contextmanager
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest

from service_env import clean_environment

TOKEN = "fictional-test-token-01234567890123"


def command(instance, *args):
    return [sys.executable, "-B", "-m", "memory_os.cli", "serve", "--instance", str(instance), *args]


@contextmanager
def running(instance):
    with subprocess.Popen(command(instance), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, env=clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN)) as process:
        started = False
        try:
            assert select.select([process.stdout], [], [], 5)[0], "service did not report startup"
            line = process.stdout.readline()
            assert line, process.stderr.read()
            started = True
            ready = json.loads(line)
            assert ready == {"ready": True, "url": ready["url"], "pid": process.pid,
                             "contract": "memory-os-door/2"}
            url = urlsplit(ready["url"])
            assert url.scheme == "http" and url.hostname == "127.0.0.1"
            yield url.port, process
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            status = process.wait(timeout=5)
            if started:
                assert status == 0, process.stderr.read()
                assert process.stdout.read() == ""


def call(port, method, target, *, body=None, encode_chunked=False, **headers):
    headers = {key.replace("_", "-"): value for key, value in headers.items()}
    if all(key.lower() != "authorization" for key in headers):
        headers["Authorization"] = f"Bearer {TOKEN}"
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request(method, target, body=body, headers=headers, encode_chunked=encode_chunked)
        response = connection.getresponse()
        result = json.load(response)
        assert UUID(result["operation"]).version == 7
        assert response.headers["X-Operation-Id"] == result["operation"]
        assert response.headers["Content-Type"] == "application/json; charset=utf-8"
        return response.status, result
    finally:
        connection.close()


def test_access_and_route_errors(tmp_path):
    with running(tmp_path) as (port, _):
        cases = [
            ("GET", "/v1/status", {"Host": "invalid", "Origin": "invalid", "Authorization": ""},
             403, "host_not_allowed"),
            ("GET", "/v1/status", {"Origin": "invalid", "Authorization": ""}, 403, "origin_not_allowed"),
            ("GET", "/v1/status", {"Authorization": "Bearer too-short"}, 401, "unauthorized"),
            ("PUT", "/v1/status", {}, 405, "method_not_allowed"),
            ("GET", "//v1/status", {}, 404, "unknown_endpoint"),
            ("GET", "/v1/status?extra=1", {}, 400, "usage"),
        ]
        operations = set()
        for method, target, headers, expected, code in cases:
            status, result = call(port, method, target, **headers)
            assert status == expected
            assert result["result"] is None and result["errors"][0]["code"] == code
            assert result["operation"] not in operations
            operations.add(result["operation"])
        status, result = call(port, "GET", "/v1/status", Host=f"localhost:{port}", Origin=f"http://localhost:{port}")
        assert status == 200 and result["queued"] == 0
        status, result = call(port, "GET", "/v1/changes")
        assert status == 200 and result["items"] == []


@pytest.mark.parametrize(("body", "media", "status", "code"), [
    (b"", None, 400, "usage"),
    (b"{}", None, 415, "unsupported_media_type"),
    (b"{}", "application/json; charset=latin1", 415, "unsupported_media_type"),
    (b"[]", "application/json", 400, "usage"),
    (b'{"path":"x","wait_seconds":true}', "application/json", 400, "invalid_wait"),
    (b'{"path":"x","wait_seconds":"1"}', "application/json", 400, "invalid_wait"),
    (b'{"path":"x","wait_seconds":121}', "application/json", 400, "invalid_wait"),
    (b'{"path":"\\u0000"}', "application/json", 400, "usage"),
    (b'{"path":"\\ud800"}', "application/json", 400, "usage"),
    (b'{"path":"\xff"}', "application/json", 400, "usage"),
    (b'{"path":"x","path":"y"}', "application/json", 400, "usage"),
    (b'{"path":"x","extra":1}', "application/json", 400, "usage"),
    (b'{"path":"x","format":[]}', "application/json", 400, "usage"),
    (b'{"path":"x","format":{}}', "application/json", 400, "usage"),
    (b'{"path":"x","format":null}', "application/json", 400, "usage"),
    (json.dumps({"path": "é" * 2049}, ensure_ascii=False).encode(), "application/json", 400, "path_too_long"),
    (b' ' * 65537, "application/json", 413, "request_too_large"),
    (b'{"path":"x"}', 'application/json; charset="utf-8"', 422, "path_not_absolute"),
])
def test_submit_body_errors(tmp_path, body, media, status, code):
    with running(tmp_path) as (port, _):
        headers = {"Content_Type": media} if media else {}
        actual_status, result = call(port, "POST", "/v1/notes", body=body, **headers)
        assert actual_status == status
        assert result["errors"][0]["code"] == code


def test_chunked_request(tmp_path):
    with running(tmp_path) as (port, _):
        headers = {"Content_Type": "application/json", "encode_chunked": True}
        status, result = call(port, "POST", "/v1/notes", body=[b'{"path":', b'"relative"}'], **headers)
        assert status == 422 and result["errors"][0]["code"] == "path_not_absolute"
        status, result = call(port, "POST", "/v1/notes", body=[b" " * 65537], **headers)
        assert status == 413 and result["errors"][0]["code"] == "request_too_large"


def test_document_receipt_is_opt_in_and_uses_the_expected_digest(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source = tmp_path / "blob"
    source.write_bytes(b"fictional notes independent of their suffix")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    ticket = str(uuid4())
    body = {"path": str(source), "expected_sha256": digest, "submission_id": ticket}

    with running(instance) as (port, _):
        def submit(fields):
            return call(port, "POST", "/v1/notes", body=json.dumps(fields), Content_Type="application/json")

        for invalid in ({**body, "submission_id": None}, {**body, "submission_id": []}, {**body, "wait_seconds": 1},
                        {**body, "format": "media"}, {**body, "format": {}}, {**body, "expected_sha256": None}):
            status, result = submit(invalid)
            assert status == 400 and result["errors"][0]["code"] == "usage"
        status, submitted = submit(body)
        assert status == 200 and submitted["item_id"] is None
        assert submitted["submission"] == {"id": ticket, "sha256": digest, "outcome": "queued"}
        status, settled = call(port, "GET", f"/v1/notes/{digest}?submission_id={ticket}&wait_seconds=2")
        assert status == 200 and settled["final"] and settled["kind"] == "unknown"
        assert settled["submission"]["receipt"]["kind"] == "unknown"


def test_again_and_query_validation(tmp_path):
    with running(tmp_path) as (port, _):
        digest = "a" * 64
        cases = [
            ("POST", f"/v1/notes/{digest}/again", 404, "item_not_found"),
            ("GET", "/v1/notes/bad", 400, "invalid_ref"),
            ("GET", "/v1/notes/bad?wait_seconds=bad", 400, "invalid_ref"),
            ("GET", f"/v1/notes/{digest}?wait_seconds=1.0", 400, "invalid_wait"),
            ("GET", f"/v1/notes/{digest}?wait_seconds=121", 400, "invalid_wait"),
            ("GET", "/v1/changes?after_event=1", 400, "invalid_cursor"),
            ("GET", "/v1/changes?after_event=-1", 400, "invalid_cursor"),
            ("GET", "/v1/changes?limit=1001", 400, "invalid_limit"),
            ("GET", "/v1/changes?item=bad", 400, "invalid_ref"),
            ("GET", f"/v1/changes?item={digest}", 404, "item_not_found"),
        ]
        for method, target, status, code in cases:
            actual_status, result = call(port, method, target)
            assert actual_status == status
            assert result["errors"][0]["code"] == code


def test_startup_errors(tmp_path):
    with running(tmp_path) as (_, _):
        retry = subprocess.run(command(tmp_path), env=clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN),
                               capture_output=True, text=True, timeout=5)
        assert retry.returncode == 3
        assert retry.stdout == "" and "reason=instance_in_use" in retry.stderr

    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = occupied.getsockname()[1]
        cases = [
            ([], "", 2, "invalid_token"),
            ([], "a" * 31 + " ", 2, "invalid_token"),
            (["--port", "65536"], TOKEN, 2, "usage"),
            (["--port", str(port)], TOKEN, 1, "bind_failed"),
        ]
        for options, token, status, reason in cases:
            result = subprocess.run(command(tmp_path, *options),
                                    env=clean_environment(MEMORY_OS_DOOR_TOKEN=token),
                                    capture_output=True, text=True, timeout=5)
            assert result.returncode == status
            assert result.stdout == "" and f"reason={reason}" in result.stderr
            assert str(tmp_path) not in result.stderr and TOKEN not in result.stderr


def test_open_call_limit_and_disconnect(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source = tmp_path / "fictional-source"
    source.write_text("fictional unsupported source")
    scenario = os.path.join(os.path.dirname(__file__), "..", "scenarios", "serve_controlled.py")
    control_in, control_out = os.pipe()
    event_in, event_out = os.pipe()
    sockets = []
    try:
        with os.fdopen(event_in, "rb", buffering=0) as events, (tmp_path / "trace").open("w") as trace:
            with subprocess.Popen(
                [sys.executable, "-B", scenario, "--instance", str(instance), "--hold", "pre_take",
                 "--control-fd", str(control_in), "--events-fd", str(event_out)],
                pass_fds=(control_in, event_out), stdout=subprocess.PIPE, stderr=trace,
                env=clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN),
            ) as process:
                os.close(control_in)
                os.close(event_out)
                control_in = event_out = -1
                try:
                    assert select.select([process.stdout], [], [], 5)[0], "service did not report startup"
                    port = urlsplit(json.loads(process.stdout.readline())["url"]).port
                    status, result = call(port, "POST", "/v1/notes", body=json.dumps({"path": str(source)}),
                                          Content_Type="application/json")
                    assert status == 200
                    assert select.select([events], [], [], 3)[0]
                    assert json.loads(events.readline())["boundary"] == "pre_take"
                    digest = result["submission"]["sha256"]
                    request = (f"GET /v1/notes/{digest}?wait_seconds=120 HTTP/1.1\r\n"
                               f"Host: 127.0.0.1:{port}\r\nAuthorization: Bearer {TOKEN}\r\n\r\n")
                    for _ in range(64):
                        connection = socket.create_connection(("127.0.0.1", port), timeout=3)
                        sockets.append(connection)
                        connection.sendall(request.encode("ascii"))
                        assert select.select([events], [], [], 3)[0]
                        assert json.loads(events.readline())["boundary"] == "wait_entered"

                    status, result = call(port, "GET", "/v1/status")
                    assert status == 503 and result["errors"][0]["code"] == "door_busy"
                    sockets.pop().close()
                    # The dropped call releases its slot without releasing the held worker.
                    for _ in range(50):
                        status, result = call(port, "GET", "/v1/status")
                        if status == 200:
                            break
                        assert result["errors"][0]["code"] == "door_busy"
                        select.select([], [], [], 0.01)
                    assert status == 200 and result["queued"] == 1
                finally:
                    for connection in sockets:
                        connection.close()
                    process.send_signal(signal.SIGTERM)
                    assert process.wait(timeout=5) == 0
    finally:
        for descriptor in (control_in, control_out, event_out):
            if descriptor >= 0:
                os.close(descriptor)


@pytest.mark.parametrize("settings", [
    {"MEMORY_OS_PAGE_MODEL": "fictional.page"},
    {"MEMORY_OS_PAGE_ENDPOINT": "http://127.0.0.1:1234/v1"},
    {"MEMORY_OS_PAGE_MODEL": "fictional.page", "MEMORY_OS_PAGE_ENDPOINT": "http://localhost:1234/v1"},
])
def test_invalid_role_configuration_refuses_startup_without_creating_instance(tmp_path, settings):
    result = subprocess.run(
        command(tmp_path),
        env=clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN, **settings),
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 6 and result.stdout == ""   # status 6: a refused model configuration (SPEC-064)
    assert "reason=invalid_model_config" in result.stderr
    assert not list(tmp_path.iterdir())
    assert all(value not in result.stderr for value in settings.values())
