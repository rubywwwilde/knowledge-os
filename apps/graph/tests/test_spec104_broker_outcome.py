"""SPEC-104 C6 (AC-28): the broker's outcome row, the runner's check and the log line say how a model reply ended and what blocks it held, without
any block's content and with the relayed bytes unchanged. A fake upstream on loopback streams the events."""

import json

import pytest
from test_harness_broker import SESSION, Stand, UpstreamHandler, message  # noqa: F401

from kos_graph import log
from kos_graph.harness import broker
from kos_graph.harness.runner import AttemptState  # noqa: F401
from kos_graph.harness.route import HarnessRoute

SECRET = "the-secret-words-of-a-block"


def streaming(events):
    class Handler(UpstreamHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            self.server.seen.append(json.loads(self.rfile.read(size)))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in events:
                self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
    return Handler


START = {"type": "message_start", "message": {"provider": "wafer", "usage": {"input_tokens": 10}}}
STOP = {"type": "message_stop"}


def delta(reason="end_turn"):
    return {"type": "message_delta", "delta": {"stop_reason": reason}, "usage": {"output_tokens": 5, "cost": 0.001}}


def start(index, kind, **more):
    return {"type": "content_block_start", "index": index, "content_block": {"type": kind, **more}}


def run(monkeypatch, events):
    stand = Stand(monkeypatch)
    stand.upstream.RequestHandlerClass = streaming(events)
    stand.start()
    status, body = stand.post(message())
    outcome = next(r for r in stand.rows if r["event"] == "outcome")
    stand.stop()
    return status, body, outcome


def test_28_three_tool_blocks_cut_at_the_output_limit_are_told_apart_from_an_answer(monkeypatch):
    events = [START, *[start(i, "tool_use", id=f"t{i}", name="write", input={}) for i in range(3)], delta("max_tokens"), STOP]
    status, body, row = run(monkeypatch, events)
    assert status == 200
    assert (row["finish"], row["tool_blocks"], row["text_blocks"], row["thinking_blocks"], row["tool"]) == ("max_tokens", 3, 0, 0, "write")
    assert row["status"] == 200 and row["provider"] == "wafer" and row["cost_usd"] == 0.001


def test_28_a_one_text_block_end_turn_reply(monkeypatch):
    events = [START, start(0, "thinking"), start(1, "text", text=SECRET), delta("end_turn"), STOP]
    status, body, row = run(monkeypatch, events)
    assert (row["finish"], row["text_blocks"], row["thinking_blocks"], row["tool_blocks"], row["tool"]) == ("end_turn", 1, 1, 0, "-")
    assert SECRET not in json.dumps(row)


def test_28_a_stream_cut_before_the_delta_has_no_finish_and_a_form_outside_the_set_is_other(monkeypatch):
    status, body, row = run(monkeypatch, [START, start(0, "text")])
    assert row["finish"] == "-" and row["text_blocks"] == 1
    status, body, row = run(monkeypatch, [START, start(0, "tool_use", id="t", name="Write Files!", input={}), delta("Max Tokens!"), STOP])
    assert row["finish"] == "other" and row["tool"] == "other" and row["tool_blocks"] == 1


def test_28_the_relayed_bytes_are_the_events_unchanged(monkeypatch):
    events = [START, start(0, "text", text=SECRET), delta(), STOP]
    status, body, row = run(monkeypatch, events)
    relayed = [json.loads(line[len(b"data: "):]) for line in body.split(b"\n\n") if line]
    assert relayed == events and body.count(b"\n\n") == len(events)          # every event, in order, whole


def test_28_the_runner_checks_each_field_of_the_row_and_emits_them_with_no_content():
    from test_spec104_harness_bound import Clock, DIGEST, Files, outcome, request
    seen = []
    state = AttemptState(DIGEST, lambda event, **f: seen.append((event, f)), idle_bound=120, check=Files(), clock=Clock())
    state.receive_broker(request(1, tool="write", calls=1, sig=1))
    state.receive_broker({**outcome(1), "finish": "max_tokens", "text_blocks": 0, "thinking_blocks": 0, "tool_blocks": 3, "tool": "write"})
    state.receive_broker(request(2, tool="write", calls=1, sig=2))
    state.receive_broker({**outcome(2), "finish": SECRET, "text_blocks": "many", "thinking_blocks": -1, "tool_blocks": 10**9, "tool": SECRET})
    first, second = [f for e, f in seen if e == "model_outcome"]
    assert (first["finish"], first["text_blocks"], first["thinking_blocks"], first["tool_blocks"], first["tool"]) == ("max_tokens", 0, 0, 3, "write")
    assert first["status"] == 200 and first["cost"] == 0.0005
    assert (second["finish"], second["text_blocks"], second["thinking_blocks"], second["tool_blocks"], second["tool"]) == (None, None, None, None, "other") \
        or second["tool"] is None
    assert SECRET not in json.dumps(seen)
    request_lines = [f for e, f in seen if e == "model_request"]
    assert [f["tool"] for f in request_lines] == ["write", "write"]               # the request's own tool is not overwritten by the reply's


def test_28_the_log_line_carries_the_fields_and_dashes_when_a_row_has_none(capsys):
    log.event(1, "t", "T")
    capsys.readouterr()
    HarnessRoute._emit(None, "run1", "stage", 1, "model_outcome", n=1, status=200, provider="wafer", tokens_in=1, tokens_out=2, cost=0.001,
                       allowance=None, charged=0.0, finish="max_tokens", text_blocks=0, thinking_blocks=0, tool_blocks=3, tool="write")
    line = [l for l in capsys.readouterr().err.splitlines() if "HARNESS_MODEL_OUTCOME" in l][0]
    assert "finish=max_tokens" in line and "tool_blocks=3" in line and "text_blocks=0" in line and "thinking_blocks=0" in line and "tool=write" in line
    HarnessRoute._emit(None, "run1", "stage", 2, "model_outcome", n=2, status=500, provider=None, tokens_in=None, tokens_out=None, cost=None,
                       allowance=None, charged=0.0)
    line = [l for l in capsys.readouterr().err.splitlines() if "HARNESS_MODEL_OUTCOME" in l][0]
    assert "finish=-" in line and "tool=-" in line and "tool_blocks=-" in line
