"""The recorder passes a streamed upstream through and records the assembled completion (SPEC-077, AC-6)."""

import hashlib
import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import replay_provider
from sse_completion import stream_of, strip_stream

REQUEST = json.dumps({"model": "m", "messages": [{"role": "user", "content": "u"}], "stream": True}).encode()
DIGEST = hashlib.sha256(strip_stream(REQUEST)[0]).hexdigest()


def chunk(delta=None, finish=None, **extra):
    choice = {"index": 0, "delta": delta if delta is not None else {}, "finish_reason": finish}
    return b"data: " + json.dumps({"id": "gen-1", "created": 1700000000, "model": "fixture", **extra,
                                   "choices": [choice]}).encode() + b"\n\n"


DONE = b"data: [DONE]\n\n"


class Upstream:
    """A loopback streaming provider: each request is answered by the next script, `script(write, upstream)`."""

    def __init__(self):
        self.scripts, self.bodies, self.write_failed = [], [], threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                script = outer.scripts.pop(0)
                if script[0] == "json":  # a 200 completion that is not an event stream
                    body = json.dumps(script[1]).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if script[0] == "status":
                    body = json.dumps(script[2]).encode()
                    self.send_response(script[1])
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

                def write(data):
                    try:
                        self.wfile.write(data)
                        self.wfile.flush()
                    except OSError:
                        outer.write_failed.set()
                        raise

                try:
                    script[1](write)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"


@pytest.fixture
def stand(tmp_path):
    upstream = Upstream()
    recording, partial, counts = tmp_path / "rec.jsonl", tmp_path / "rec.partial.jsonl", tmp_path / "counts.json"
    tool = replay_provider.Tool("record", recording, upstream.url, counts=counts, timeout=5, partial=partial)
    server = ThreadingHTTPServer(("127.0.0.1", 0), replay_provider.handler_of(tool))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stand = type("Stand", (), {})()
    stand.upstream, stand.tool, stand.port = upstream, tool, server.server_port
    stand.recording, stand.partial, stand.counts = recording, partial, counts
    yield stand
    server.shutdown()
    server.server_close()
    upstream.server.shutdown()
    upstream.server.server_close()


def lines_of(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def post(stand, body=REQUEST):
    connection = http.client.HTTPConnection("127.0.0.1", stand.port, timeout=10)
    connection.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
    return connection, connection.getresponse()


def hang_up(connection, response):
    """Close the client's end for real: the response holds a file on the socket, which `close` alone leaves open."""
    import socket

    try:
        response.fp.raw._sock.shutdown(socket.SHUT_RDWR)  # http.client has handed its socket to the response
    except (OSError, AttributeError):
        pass
    response.close()
    connection.close()


def wait(condition, seconds=3):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return condition()


FULL = [chunk({"role": "assistant"}), chunk({"content": "Hel"}), chunk({"content": "lo"}),
        chunk({}, "stop"), chunk(usage={"prompt_tokens": 1}), DONE]


def test_a_full_answer_passes_through_unchanged_and_is_recorded_as_one_completion(stand):
    stand.upstream.scripts.append(("events", lambda write: [write(event) for event in FULL]))
    connection, response = post(stand)
    assert response.status == 200 and "text/event-stream" in response.getheader("Content-Type")
    assert response.read() == b"".join(FULL)
    connection.close()
    assert stand.upstream.bodies[0]["stream"] is True  # the upstream was asked to stream
    row, = lines_of(stand.recording)
    assert (row["request_sha256"], row["occurrence"], row["status"]) == (DIGEST, 1, 200)
    body = row["body"]
    assert (body["id"], body["created"], body["model"]) == ("gen-1", 1700000000, "fixture")
    assert body["choices"][0]["message"] == {"role": "assistant", "content": "Hello"}
    assert body["choices"][0]["finish_reason"] == "stop"
    replayed = stream_of(json.dumps(body).encode()).decode()
    assert '"content": "Hello"' in replayed and '"finish_reason": "stop"' in replayed
    counts = json.loads(stand.counts.read_text())
    assert (counts["recorded"], counts["abandoned"], counts["upstream_incomplete"]) == (1, 0, 0)
    assert not stand.partial.exists()


def test_a_client_that_closes_right_after_the_finish_reason_still_gets_its_answer_recorded(stand):
    def script(write):
        for event in FULL[:4]:
            write(event)
        time.sleep(0.5)  # the usage chunk and `[DONE]` come after the client has gone
        for event in FULL[4:]:
            write(event)

    stand.upstream.scripts.append(("events", script))
    connection, response = post(stand)
    seen = b""
    while b'"finish_reason": "stop"' not in seen:
        seen += response.fp.readline()
    hang_up(connection, response)
    assert wait(lambda: len(lines_of(stand.recording)) == 1)
    row, = lines_of(stand.recording)
    assert row["body"]["choices"][0]["message"]["content"] == "Hello"
    replayed = stream_of(json.dumps(row["body"]).encode()).decode()
    assert '"finish_reason": "stop"' in replayed and '"content": "Hello"' in replayed
    time.sleep(0.8)
    counts = json.loads(stand.counts.read_text())
    assert (counts["abandoned"], counts["upstream_incomplete"]) == (0, 0) and not stand.partial.exists()


def test_a_line_received_when_the_client_has_gone_is_kept_in_the_partial_line(stand):
    """T-158: the partial line keeps the content and reasoning *received* from the upstream, so a line that arrived
    but could not be delivered, because the client had gone, counts too. The client's going is forced exactly on the
    reasoning line: a handler whose writes fail from that line on."""
    import socket

    class Gone(OSError):
        pass

    class Wire:
        def __init__(self):
            self.gone = False

        def write(self, data):
            if self.gone or b"thinking" in data:
                self.gone = True
                raise Gone("the client has gone")

        def flush(self):
            pass

    left, right = socket.socketpair()
    handler = type("Handler", (), {"wfile": Wire(), "connection": left, "send_response": lambda self, status: None,
                                   "send_header": lambda self, *pair: None, "end_headers": lambda self: None})()
    stand.upstream.scripts.append(("events", lambda write: [write(chunk({"content": "part"})),
                                                            write(chunk({"reasoning": "thinking"})),
                                                            write(chunk({"content": "x"}))]))
    try:
        replay_provider.record_stream(stand.tool, handler, REQUEST, strip_stream(REQUEST)[0])
    finally:
        left.close()
        right.close()
    partial, = lines_of(stand.partial)
    assert (partial["ended"], partial["content"], partial["reasoning"]) == ("abandoned", "part", "thinking")
    assert lines_of(stand.recording) == []


def test_a_client_that_disconnects_mid_stream_records_nothing_stops_reading_and_leaves_a_partial_line(stand):
    def endless(write):
        write(chunk({"content": "part"}))
        write(chunk({"reasoning": "thinking"}))
        for _ in range(200):
            write(chunk({"content": "x"}))
            time.sleep(0.05)

    stand.upstream.scripts.append(("events", endless))
    connection, response = post(stand)
    # Hang up once both chunks have reached the client, so that the recorder has surely received them (T-158).
    for _ in range(8):  # a handful of lines; at the end of the stream readline gives b"" and the assertion fails
        line = response.fp.readline()
        if b"thinking" in line or not line:
            break
    assert b"thinking" in line
    hang_up(connection, response)
    assert wait(lambda: stand.upstream.write_failed.is_set(), 5)  # the upstream is no longer read
    assert wait(lambda: lines_of(stand.partial))
    assert lines_of(stand.recording) == []
    partial, = lines_of(stand.partial)
    assert (partial["partial"], partial["ended"], partial["attempt"], partial["request_sha256"]) == (
        True, "abandoned", 1, DIGEST)
    assert partial["content"].startswith("part") and partial["reasoning"] == "thinking"
    assert partial["content_chars"] == len(partial["content"]) and "error" not in partial
    counts = json.loads(stand.counts.read_text())
    assert (counts["abandoned"], counts["upstream_incomplete"], counts["recorded"]) == (1, 0, 0)
    # The request asked again is occurrence 1 of its digest.
    stand.upstream.scripts.append(("events", lambda write: [write(event) for event in FULL]))
    again, reply = post(stand)
    reply.read()
    again.close()
    row, = lines_of(stand.recording)
    assert row["occurrence"] == 1


def test_a_200_json_completion_is_recorded_and_passed_through_not_counted_incomplete_and_replays(stand):
    completion = {"id": "gen-2", "created": 1, "model": "fixture", "choices": [
        {"index": 0, "message": {"role": "assistant", "content": "Plain"}, "finish_reason": "stop"}]}
    stand.upstream.scripts.append(("json", completion))
    connection, response = post(stand)
    assert response.status == 200 and json.loads(response.read()) == completion
    connection.close()
    row, = lines_of(stand.recording)
    assert (row["status"], row["body"]) == (200, completion)
    counts = json.loads(stand.counts.read_text())
    assert (counts["recorded"], counts["abandoned"], counts["upstream_incomplete"]) == (1, 0, 0)
    assert not stand.partial.exists()
    tool = replay_provider.Tool("replay", stand.recording)
    server = ThreadingHTTPServer(("127.0.0.1", 0), replay_provider.handler_of(tool))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        replay = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        replay.request("POST", "/v1/chat/completions", REQUEST, {})
        answer = replay.getresponse()
        assert answer.status == 200 and b'"content": "Plain"' in answer.read()  # served at once, as a stream
        replay.close()
    finally:
        server.shutdown()
        server.server_close()


def test_an_upstream_that_ends_without_a_finish_reason_records_nothing(stand):
    stand.upstream.scripts.append(("events", lambda write: (write(chunk({"content": "cut"})), write(DONE))))
    connection, response = post(stand)
    response.read()
    connection.close()
    assert wait(lambda: lines_of(stand.partial))
    assert lines_of(stand.recording) == []
    partial, = lines_of(stand.partial)
    assert (partial["ended"], partial["content"]) == ("no_finish", "cut")
    counts = json.loads(stand.counts.read_text())
    assert (counts["upstream_incomplete"], counts["abandoned"], counts["recorded"]) == (1, 0, 0)


def test_an_error_event_records_nothing_and_its_partial_line_holds_a_code_never_the_providers_text(stand):
    message = "Provider Acme failed at https://api.acme-provider.invalid/v1/chat with key sk-secret"
    stand.upstream.scripts.append(("events", lambda write: (
        write(chunk({"content": "so far"})),
        write(b"data: " + json.dumps({"error": {"code": "rate_limited", "message": message}}).encode() + b"\n\n"))))
    connection, response = post(stand)
    response.read()
    connection.close()
    assert wait(lambda: lines_of(stand.partial))
    assert lines_of(stand.recording) == []
    partial, = lines_of(stand.partial)
    assert partial["ended"] == "error_event" and partial["content"] == "so far"
    assert partial["error"] == {"status": 200, "code": "rate_limited", "reason": "upstream_error_event"}
    text = stand.partial.read_text()
    assert "Acme" not in text and "acme-provider" not in text and "https://" not in text and "sk-secret" not in text
    assert json.loads(stand.counts.read_text())["upstream_incomplete"] == 1


def test_a_code_that_is_not_a_code_is_not_kept(stand):
    stand.upstream.scripts.append(("events", lambda write: write(
        b"data: " + json.dumps({"error": {"code": "see https://x.invalid now"}}).encode() + b"\n\n")))
    connection, response = post(stand)
    response.read()
    connection.close()
    assert wait(lambda: lines_of(stand.partial))
    assert lines_of(stand.partial)[0]["error"]["code"] is None


def test_a_reply_that_is_not_200_is_passed_through_and_recorded_with_its_status_and_body(stand):
    stand.upstream.scripts.append(("status", 429, {"error": {"message": "slow down"}}))
    connection, response = post(stand)
    body = response.read()
    connection.close()
    assert response.status == 429 and json.loads(body) == {"error": {"message": "slow down"}}
    row, = lines_of(stand.recording)
    assert (row["status"], row["body"]) == (429, {"error": {"message": "slow down"}})
    counts = json.loads(stand.counts.read_text())
    assert (counts["abandoned"], counts["upstream_incomplete"]) == (0, 0) and not stand.partial.exists()


def test_no_line_holds_a_key_a_request_body_a_header_an_address_or_a_time(stand, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret")
    stand.upstream.scripts.extend([("events", lambda write: write(chunk({"content": "x"}))),
                                   ("events", lambda write: [write(event) for event in FULL])])
    for _ in range(2):
        connection, response = post(stand)
        response.read()
        connection.close()
    assert wait(lambda: lines_of(stand.partial) and lines_of(stand.recording))
    everything = stand.partial.read_text() + stand.recording.read_text() + stand.counts.read_text()
    for forbidden in ("sk-test-secret", "127.0.0.1", "Authorization", "messages", "time"):
        assert forbidden not in everything
    assert set(lines_of(stand.partial)[0]) == {"request_sha256", "partial", "attempt", "ended", "status", "content",
                                               "reasoning", "content_chars", "reasoning_chars"}


def test_replay_serves_from_the_recording_only_and_never_from_the_partial_file(stand, tmp_path):
    abandoned = json.dumps({"model": "m", "messages": [{"role": "user", "content": "other"}], "stream": True}).encode()
    stand.upstream.scripts.extend([("events", lambda write: write(chunk({"content": "x"}))),
                                   ("events", lambda write: [write(event) for event in FULL])])
    connection, response = post(stand, abandoned)  # a different digest: its stream ends with no finish reason
    response.read()
    connection.close()
    connection, response = post(stand)
    response.read()
    connection.close()
    assert wait(lambda: lines_of(stand.partial) and lines_of(stand.recording))
    partial, = lines_of(stand.partial)
    assert partial["request_sha256"] == hashlib.sha256(strip_stream(abandoned)[0]).hexdigest() != DIGEST
    with pytest.raises(ValueError):  # a partial line copied into a recording fails loudly
        replay_provider.read_recording(stand.partial)
    tool = replay_provider.Tool("replay", stand.recording)
    server = ThreadingHTTPServer(("127.0.0.1", 0), replay_provider.handler_of(tool))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        connection.request("POST", "/v1/chat/completions", REQUEST, {})
        first = connection.getresponse()
        assert first.status == 200 and b'"content": "Hello"' in first.read()
        connection.close()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        connection.request("POST", "/v1/chat/completions", abandoned, {})
        assert connection.getresponse().status == 503  # the partial file holds this digest; replay never reads it
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
