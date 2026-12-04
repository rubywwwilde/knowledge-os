"""A text call is judged by its progress, not its length (SPEC-072, part 1, AC-1).

A local streaming fixture server on loopback and the limits lowered for the test: first content 1 s, silence
0.5 s, answer 2,000 characters. No test calls a real provider."""

import json
import subprocess
import threading
from types import SimpleNamespace
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from memory_os import model_roles
from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.section_models import SectionModels

DIGEST = "2" * 64
SCHEMA = {"type": "object"}
ANSWER = {"ok": True}
DONE = b"data: [DONE]\n\n"


def data(delta=None, finish=None):
    choice = {"index": 0, "delta": delta if delta is not None else {}, "finish_reason": finish}
    return b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n"


def content(text, finish=None):
    return data({"content": text}, finish)


def pieces(total, size=10):
    """A JSON answer of about `total` characters, as content deltas."""
    text = json.dumps({"ok": True, "text": "x" * (total - 20)})
    return [text[start:start + size] for start in range(0, len(text), size)]


class Fixture:
    """A Chat Completions endpoint on loopback: `script(write)` writes the streamed body; `status` and
    `plain` replace the stream by a status or by one non-streamed completion."""

    def __init__(self):
        self.bodies = []
        self.script = None
        self.status = 200
        self.plain = None
        self.raw = None  # (content type, script): a 200 reply with those headers and a body the script writes
        self.ctype = "text/event-stream"

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if outer.status != 200:
                    self.send_response(outer.status)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if outer.plain is not None:
                    body = json.dumps(outer.plain).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(200)
                script = outer.script
                if outer.raw is not None:
                    outer.ctype, script = outer.raw
                self.send_header("Content-Type", outer.ctype)
                self.end_headers()  # the body ends when the connection closes

                def write(chunk):
                    self.wfile.write(chunk)
                    self.wfile.flush()

                try:
                    script(write)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}"
        return self


@pytest.fixture
def fixture(monkeypatch):
    monkeypatch.setattr(model_roles, "FIRST_CONTENT_SECONDS", 1)
    monkeypatch.setattr(model_roles, "SILENCE_SECONDS", 0.5)
    monkeypatch.setattr(model_roles, "ANSWER_LIMIT", 2000)
    monkeypatch.setattr(model_roles, "REASONING_STALL_SECONDS", 2)
    started = Fixture().start()
    yield started
    started.server.shutdown()
    started.server.server_close()


def models_of(fixture, deadline_seconds=60):
    events = []
    roles = ModelRoles(text_role=Role("fixture", fixture.endpoint, ""))
    models = SectionModels(roles, DIGEST, lambda _, name, **facts: events.append((name, facts)),
                           time.monotonic() + deadline_seconds, kind="text")
    return models, events


def ask(fixture, script, deadline_seconds=60):
    fixture.script = script
    models, events = models_of(fixture, deadline_seconds)
    try:
        # Discovery retries in its own unit, not in `_ask`.
        return models._ask("system", "user", SCHEMA, phase="discovery", window=1), events
    except ModelError as error:
        failed = [facts for name, facts in events if name == "SECTION_MODEL_FAILED"]
        return (str(error), failed[-1].get("child_end") if failed else None), events


def test_an_answer_that_streams_for_three_seconds_is_not_cut(fixture):
    def script(write):
        for part in pieces(300):
            write(content(part))
            time.sleep(0.1)
        write(content("", "stop"))

    started = time.monotonic()
    answer, events = ask(fixture, script)
    assert answer["ok"] is True and time.monotonic() - started >= 2.5
    assert [name for name, _ in events] == ["SECTION_MODEL_REQUEST", "SECTION_MODEL_RETURNED"]


def test_a_first_content_after_the_limit_is_a_first_content_stall(fixture):
    def script(write):
        time.sleep(1.6)
        write(content(json.dumps(ANSWER), "stop"))

    started = time.monotonic()
    assert ask(fixture, script)[0] == ("model_timeout", "first_content_stall")
    assert time.monotonic() - started < 1.55


def test_a_silence_inside_the_answer_is_a_silence_stall(fixture):
    def script(write):
        write(content('{"ok":'))
        time.sleep(1.5)
        write(content("true}", "stop"))

    started = time.monotonic()
    assert ask(fixture, script)[0] == ("model_timeout", "silence_stall")
    assert time.monotonic() - started < 1.4


def test_an_answer_past_the_limit_without_an_end_is_the_answer_limit(fixture):
    def script(write):
        for part in pieces(3200, 100):
            write(content(part))
            time.sleep(0.01)
        time.sleep(3)

    started = time.monotonic()
    assert ask(fixture, script)[0] == ("model_answer_truncated", "answer_limit")
    assert time.monotonic() - started < 2


def test_a_call_still_streaming_at_the_deadline_ends_with_the_budget(fixture):
    def script(write):
        for part in pieces(1900, 5):
            write(content(part))
            time.sleep(0.05)

    assert ask(fixture, script, deadline_seconds=1.5)[0][0] == "model_budget"


def test_a_length_finish_is_a_truncated_answer_without_a_child_end(fixture):
    assert ask(fixture, lambda write: write(content('{"ok":', "length")))[0] == ("model_answer_truncated", "exit_ok")


def test_a_refusal_is_refused(fixture):
    assert ask(fixture, lambda write: write(data({"refusal": "no"}, "stop")))[0] == ("model_refused", "exit_ok")


def test_another_finish_reason_is_refused(fixture):
    assert ask(fixture, lambda write: write(content("{}", "content_filter")))[0] == ("model_refused", "exit_ok")


def test_a_status_429_is_refused(fixture):
    fixture.status = 429
    assert ask(fixture, None)[0] == ("model_refused", "exit_ok")


def test_a_stream_that_ends_without_a_finish_reason_is_invalid(fixture):
    def script(write):
        write(content('{"ok":true}'))
        write(DONE)

    assert ask(fixture, script)[0] == ("section_map_invalid", "exit_ok")  # rejected as today


def test_comment_lines_and_empty_deltas_are_not_progress(fixture):
    def script(write):
        for _ in range(20):
            write(b": keep-alive\n\n")
            write(data({"role": "assistant"}))
            write(data({"content": ""}))
            time.sleep(0.1)

    assert ask(fixture, script)[0] == ("model_timeout", "first_content_stall")


def test_a_reasoning_delta_is_progress(fixture):
    def script(write):
        for _ in range(15):
            write(data({"reasoning": "thinking"}))
            time.sleep(0.1)
        write(content(json.dumps(ANSWER), "stop"))

    assert ask(fixture, script)[0]["ok"] is True


def test_the_direct_summary_keeps_its_response_limit_not_the_answer_limit(fixture):
    def script(write):
        for part in pieces(3000, 100):
            write(content(part))
        write(content("", "stop"))

    fixture.script = script
    role = Role("fixture", fixture.endpoint, "")
    assert role.ask("s", "u", SCHEMA, 30, progress="direct")["ok"] is True
    with pytest.raises(ModelError, match="model_answer_truncated") as caught:
        role.ask("s", "u", SCHEMA, 30, progress="text")
    assert caught.value.child_end == "answer_limit"


def test_the_direct_summary_past_the_response_limit_is_the_response_limit(fixture, monkeypatch):
    monkeypatch.setattr(model_roles, "MAX_RESPONSE", 1000)

    def script(write):
        for part in pieces(3000, 100):
            write(content(part))

    fixture.script = script
    with pytest.raises(ModelError, match="model_response_limit"):
        Role("fixture", fixture.endpoint, "").ask("s", "u", SCHEMA, 30, progress="direct")


def test_every_text_request_body_is_today_plus_stream_true(fixture):
    fixture.script = lambda write: write(content(json.dumps(ANSWER), "stop"))
    role = Role("fixture", fixture.endpoint, "", request={"reasoning_effort": "low"})
    role.ask("s", "u", SCHEMA, 30, progress="text")
    role.ask("s", "u", SCHEMA, 30, progress="direct")
    fixture.plain = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(ANSWER)}}]}
    role.ask("s", "u", SCHEMA, 30)
    streamed, direct, single = fixture.bodies
    assert streamed == direct == {**single, "stream": True}
    assert set(single) == {"reasoning_effort", "model", "messages", "response_format"}


def test_the_page_read_and_the_catalog_description_send_no_stream_key_and_keep_90_seconds(fixture, monkeypatch):
    fixture.plain = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(ANSWER)}}]}
    timeouts = []
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: timeouts.append(kwargs["timeout"]) or real(
        *args, **kwargs))
    roles = ModelRoles(page_role=Role("fixture", fixture.endpoint, ""), text_role=Role("fixture", fixture.endpoint, ""))
    for call in (lambda: roles.page_reader(DIGEST)(1, b"png", "scan"), lambda: roles.describe(DIGEST, "text")):
        with pytest.raises(ModelError, match="model_answer_invalid"):  # the answer's shape is not the point
            call()
    assert len(fixture.bodies) == 2 and all("stream" not in body for body in fixture.bodies)
    assert all(85 < timeout <= model_roles.CALL_SECONDS == 90 for timeout in timeouts)
    assert "DISCOVERY_CALL_SECONDS" not in vars(model_roles)


@contextmanager
def nothing():
    yield


def test_the_trace_names_the_codes_and_never_the_answer(fixture):
    def script(write):
        write(content('{"secret answer text":'))
        time.sleep(1.5)

    _, events = ask(fixture, script)
    failed, = [facts for name, facts in events if name == "SECTION_MODEL_FAILED"]
    assert (failed["reason"], failed["child_end"]) == ("model_timeout", "silence_stall")
    assert isinstance(failed["elapsed_ms"], int)
    assert "secret" not in json.dumps(events)


# --- the record and replay tools answer a streamed request (SPEC-072, scenarios/replay_provider.py)

def test_a_streamed_request_is_hashed_without_its_stream_key_and_replayed_as_a_stream(tmp_path, fixture):
    import hashlib
    from pathlib import Path

    import replay_provider
    from sse_completion import strip_stream

    # One completion of an existing recording, replayed for a request made before the `stream` key existed.
    recorded = Path(__file__).parent / "fixtures" / "replay" / "t021-text-greenhouse.jsonl"
    completion = json.loads(recorded.read_text().splitlines()[0])["body"]
    answer = json.loads(completion["choices"][0]["message"]["content"])
    old = json.dumps({"model": "fixture", "messages": [{"role": "user", "content": "u"}], "response_format": {}},
                     ensure_ascii=False).encode()
    streamed = json.dumps({**json.loads(old), "stream": True}, ensure_ascii=False).encode()
    assert strip_stream(streamed) == (old, True) and strip_stream(old) == (old, False)
    recording = tmp_path / "recording.jsonl"
    recording.write_text(json.dumps({"request_sha256": hashlib.sha256(old).hexdigest(), "occurrence": 1,
                                     "status": 200, "body": completion}) + "\n")
    tool = replay_provider.Tool("replay", recording)
    server = ThreadingHTTPServer(("127.0.0.1", 0), replay_provider.handler_of(tool))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # Role.ask builds its own body, so send the recorded one by hand as the transport would, then read it.
        import http.client
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
        connection.request("POST", "/chat/completions", streamed, {"Content-Type": "application/json"})
        response = connection.getresponse()
        text = response.read().decode()
        assert response.status == 200 and "text/event-stream" in response.getheader("Content-Type")
        assert text.rstrip().endswith("data: [DONE]") and '"finish_reason": "stop"' in text
        content = "".join(json.loads(line[6:])["choices"][0]["delta"].get("content", "")
                          for line in text.splitlines() if line.startswith("data: {"))
        assert json.loads(content) == answer
    finally:
        server.shutdown()
        server.server_close()
    assert tool.served == 1 and tool.unknown == 0



# --- a 200 reply that is not declared as a stream (SPEC-072 review, N3 and N4)

def plain_ask(fixture, script, ctype="application/json", progress="text", timeout=30):
    fixture.raw = (ctype, script)
    return Role("fixture", fixture.endpoint, "").ask("s", "u", SCHEMA, timeout, progress=progress)


COMPLETION = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(ANSWER)}}]}).encode()


def test_a_complete_completion_with_progress_on_is_read_in_chunks_and_answered(fixture):
    def script(write):
        for at in range(0, len(COMPLETION), 20):
            write(COMPLETION[at:at + 20])
            time.sleep(0.1)  # a trickle faster than the silence limit is progress

    assert plain_ask(fixture, script)["ok"] is True


def test_a_body_that_stalls_after_its_first_chunks_is_a_silence_stall(fixture):
    def script(write):
        write(COMPLETION[:10])
        time.sleep(0.2)
        write(COMPLETION[10:20])
        time.sleep(1.5)

    started = time.monotonic()
    with pytest.raises(ModelError, match="model_timeout") as caught:
        plain_ask(fixture, script)
    assert caught.value.child_end == "silence_stall" and time.monotonic() - started < 1.5


def test_headers_and_then_nothing_is_a_first_content_stall(fixture):
    with pytest.raises(ModelError, match="model_timeout") as caught:
        plain_ask(fixture, lambda write: time.sleep(2))
    assert caught.value.child_end == "first_content_stall"


def test_a_body_that_comes_after_early_headers_has_the_first_content_limit_not_the_silence_limit(fixture):
    def script(write):
        time.sleep(0.8)  # past the 0.5 s silence limit, inside the 1 s first-content limit
        write(COMPLETION)

    assert plain_ask(fixture, script)["ok"] is True


def test_a_misdeclared_stream_that_opens_with_a_comment_or_a_field_is_read_as_a_stream(fixture):
    def script(write):
        write(b": keep-alive\n\nevent: message\n\n")
        write(content(json.dumps(ANSWER), "stop"))
        write(DONE)

    assert plain_ask(fixture, script, "text/plain")["ok"] is True


def test_a_first_body_chunk_is_progress_and_the_silence_limit_takes_over(fixture, monkeypatch):
    monkeypatch.setattr(model_roles, "SILENCE_SECONDS", 3)  # the gap below is past first-content (1 s), inside silence

    def script(write):
        time.sleep(0.5)  # inside the 1 s first-content limit
        write(COMPLETION[:20])
        time.sleep(1.3)  # the second chunk comes at 1.8 s: only the silence limit may judge this gap
        write(COMPLETION[20:])

    assert plain_ask(fixture, script)["ok"] is True


def test_a_body_trickled_slower_than_the_silence_limit_is_cut(fixture):
    def script(write):
        for at in range(0, 60, 10):  # one chunk every 0.8 s, past the 0.5 s limit
            write(COMPLETION[at:at + 10])
            time.sleep(0.8)

    with pytest.raises(ModelError, match="model_timeout") as caught:
        plain_ask(fixture, script)
    assert caught.value.child_end == "silence_stall"


@pytest.mark.parametrize("ctype", ["text/plain", "Text/Event-Stream; charset=utf-8", "application/json"])
def test_an_event_stream_is_read_as_one_whatever_its_declared_type_or_case(fixture, ctype):
    def script(write):
        write(content(json.dumps(ANSWER), "stop"))
        write(DONE)

    assert plain_ask(fixture, script, ctype)["ok"] is True


# --- the transport's own codes, pinned through Role.ask

def ask_role(fixture, script, progress="text"):
    fixture.script = script
    return Role("fixture", fixture.endpoint, "").ask("s", "u", SCHEMA, 30, progress=progress)


def codes(fixture, script):
    with pytest.raises(ModelError) as caught:
        ask_role(fixture, script)
    return str(caught.value), caught.value.child_end


def test_a_stream_that_ends_without_a_finish_reason_is_the_transports_answer_invalid(fixture):
    assert codes(fixture, lambda write: (write(content('{"ok":true}')), write(DONE))) == (
        "model_answer_invalid", "exit_ok")


@pytest.mark.parametrize("chunk", [b'data: {"choices":["x"]}\n\n', b'data: {"choices":[{"delta":["x"]}]}\n\n',
                                   b'data: ["x"]\n\n', b"data: {not json}\n\n"])
def test_a_malformed_chunk_is_an_invalid_answer_not_an_unreachable_endpoint(fixture, chunk):
    assert codes(fixture, lambda write: write(chunk)) == ("model_answer_invalid", "exit_ok")


def test_a_malformed_message_of_a_complete_completion_is_an_invalid_answer(fixture):
    fixture.plain = {"choices": [{"finish_reason": "stop", "message": "x"}]}
    with pytest.raises(ModelError, match="model_answer_invalid"):
        Role("fixture", fixture.endpoint, "").ask("s", "u", SCHEMA, 30)


def test_an_error_chunk_is_refused(fixture):
    assert codes(fixture, lambda write: write(b'data: {"error": {"message": "x"}}\n\n')) == (
        "model_refused", "exit_ok")


@pytest.mark.parametrize("key", ["reasoning_content", "refusal"])
def test_reasoning_content_and_refusal_deltas_are_progress(fixture, key):
    def script(write):
        for _ in range(15):  # 1.5 s, past the first-content limit of 1 s
            write(data({key: "x"}))
            time.sleep(0.1)
        write(data({}, "stop"))

    if key == "refusal":
        assert codes(fixture, script) == ("model_refused", "exit_ok")  # progress, then refused as it ends
    else:
        with pytest.raises(ModelError, match="model_answer_invalid"):  # progress, but no content: not parseable
            ask_role(fixture, script)


def test_the_progress_block_is_validated_by_the_transport():
    from memory_os import model_transport

    base = {"endpoint": "http://127.0.0.1:1", "key": "", "timeout": 5, "payload": {"model": "m"}}
    ok = {"first": 1, "silence": 1, "answer": 10, "response": None, "reasoning": 5}
    model_transport.check_request({**base, "progress": ok})
    for bad in ({**ok, "first": 0}, {**ok, "silence": "x"}, {**ok, "answer": -1}, {**ok, "response": 1.5},
                {**ok, "reasoning": 0}, {**ok, "reasoning": "x"},
                {"first": 1}, [1, 2]):
        with pytest.raises(model_transport.RequestInvalid):
            model_transport.check_request({**base, "progress": bad})


# --- how a deadline stop is told from a stall (section_models._ask_once)

@pytest.mark.parametrize("ended", ["parent_timeout", "deadline"])
def test_a_deadline_end_is_the_budget_even_with_time_left(monkeypatch, ended):
    def stopped(role, *args, **kwargs):
        error = ModelError("model_timeout")
        error.child_end = ended
        raise error

    monkeypatch.setattr(Role, "ask", stopped)
    models, _ = models_of(SimpleNamespace(endpoint="http://127.0.0.1:1"), 600)
    with pytest.raises(ModelError, match="^model_budget$"):
        models._ask("s", "u", SCHEMA, phase="discovery", window=1)


def test_a_stall_seen_after_the_deadline_is_the_budget(monkeypatch):
    def late(role, *args, **kwargs):
        time.sleep(0.4)
        error = ModelError("model_timeout")
        error.child_end = "silence_stall"
        raise error

    monkeypatch.setattr(Role, "ask", late)
    models, _ = models_of(SimpleNamespace(endpoint="http://127.0.0.1:1"), 0.2)
    with pytest.raises(ModelError, match="^model_budget$"):
        models._ask("s", "u", SCHEMA, phase="discovery", window=1)


# --- a stream of reasoning alone (SPEC-072 part 1, `reasoning_stall`)

def test_reasoning_that_streams_for_three_seconds_with_no_content_is_a_reasoning_stall(fixture):
    def script(write):
        for _ in range(40):  # a delta every 0.1 s: progress, so neither the first-content nor the silence limit
            write(data({"reasoning": "thinking"}))
            time.sleep(0.1)

    started = time.monotonic()
    assert codes(fixture, script) == ("model_timeout", "reasoning_stall")
    assert 1.8 < time.monotonic() - started < 3.0


def test_content_that_begins_before_the_guard_is_never_cut_by_it(fixture):
    def script(write):
        for _ in range(8):
            write(data({"reasoning_content": "thinking"}))
            time.sleep(0.1)
        for part in pieces(300):  # answer content for 3 s, past the 2 s guard
            write(content(part))
            time.sleep(0.1)
        write(content("", "stop"))

    assert ask_role(fixture, script)["ok"] is True


def test_a_reasoning_stall_is_asked_again_like_any_stall(fixture):
    fixture.script = lambda write: [(write(data({"reasoning": "x"})), time.sleep(0.1)) for _ in range(40)]
    models, events = models_of(fixture)
    with pytest.raises(ModelError, match="^model_timeout$"):  # a second one too: the retry is of the same kind
        models._ask("system", "user", SCHEMA, phase="synthesis", level=1)
    retry, = [facts for name, facts in events if name == "SECTION_MODEL_RETRY"]
    assert retry["reason"] == "model_timeout"
    assert [facts["child_end"] for name, facts in events if name == "SECTION_MODEL_FAILED"] == ["reasoning_stall"] * 2
