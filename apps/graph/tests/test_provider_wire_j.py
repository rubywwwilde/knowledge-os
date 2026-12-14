"""SPEC-096 amendment (j): the graph's direct client on a provider that declares its wire (AC-30 to AC-33), the Harness route's
recipient and the run fingerprint. Invented files and keys; the transport is a script, nothing is sent."""

import hashlib
import json
import subprocess
import threading
import time
import types
from pathlib import Path

import pytest

from kos_graph.extraction import model as model_mod
from kos_graph.harness import broker, config as harness_config, pins
from test_extraction_model import HEAD, PROMPT, Transport, env, ok

DECLARED = ('[providers.go]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://go.example.com/openai/v1"\n'
            'key = { env = "INVENTED_KEY_VAR" }\nsession_header = "x-opencode-session"\n'
            'settled_cost = "usage.opencode.list_cost"\ndrawn_allowance = "usage.opencode.allowance"\n')
FLASH = '[jobs.extract_graph]\nuse = ["go:deepseek-v4.1-flash"]\n'
RULE = '[[egress]]\nto = "go"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
FILE = HEAD + DECLARED + FLASH + RULE


def answered(cost, allowance=0.0004, tokens=5):
    body = {"choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": tokens, "cost": 0,
                      "opencode": {"list_cost": cost, "allowance": allowance}}}
    return model_mod.Response(200, {}, json.dumps(body).encode())


def refusal(status, code="x", headers=None):
    return model_mod.Response(status, headers or {}, json.dumps({"error": {"code": code, "message": "never kept"}}).encode())


def source(tmp_path, *replies):
    setup = model_mod.configure(env(tmp_path, FILE), prompt=PROMPT)
    transport, sleeps = Transport(*replies), []
    return model_mod.ModelSource(setup, transport, sleeps.append, run="r1", eligible_sha256="e" * 64), transport, sleeps


# AC-30 · the declared figure and the session -------------------------------------------------------------------------

def test_the_call_settles_on_the_declared_figure_and_carries_the_allowance(tmp_path):
    src, transport, _ = source(tmp_path, answered(0.002))
    record = src.get(1, "p")
    assert record.cost == 0.002 and record.allowance == 0.0004


def test_a_declared_zero_with_output_tokens_is_unknown(tmp_path):
    record = source(tmp_path, answered(0, tokens=9))[0].get(1, "p")
    assert record.cost is None
    assert source(tmp_path, answered(0, tokens=0))[0].get(1, "p").cost == 0


def test_one_session_for_a_run_and_a_new_one_when_the_run_changes(tmp_path):
    src, transport, _ = source(tmp_path, answered(0.1), answered(0.1), answered(0.1))
    src.get(1, "p")
    src.get(2, "p")
    src.run = "r2"
    src.get(3, "p")
    sessions = [headers["x-opencode-session"] for _, headers, _ in transport.calls]
    assert sessions[0] == sessions[1] != sessions[2]
    assert all(len(s) == 36 and s == s.lower() for s in sessions)
    assert hashlib.sha256(sessions[0].encode()).hexdigest() not in json.dumps(json.loads(transport.calls[0][2]))   # never in the body


def test_no_session_header_when_none_is_declared(tmp_path):
    plain = FILE.replace('session_header = "x-opencode-session"\n', "")
    setup = model_mod.configure(env(tmp_path, plain), prompt=PROMPT)
    transport = Transport(answered(0.1))
    model_mod.ModelSource(setup, transport, lambda s: None, run="r1").get(1, "p")
    assert not any(name.lower().startswith("x-opencode") for name in transport.calls[0][1])


def test_the_client_names_itself(tmp_path):
    assert model_mod.USER_AGENT == "knowledge-os/1.0"


# AC-31 · the allowance provider's 429 -------------------------------------------------------------------------------------

def test_a_short_429_waits_its_retry_after_up_to_60_and_is_not_an_exhaustion(tmp_path):
    src, transport, sleeps = source(tmp_path, refusal(429, headers={"Retry-After": "45"}), answered(0.1))
    assert src.get(1, "p").http_status == 200 and sleeps == [45]


def test_an_exhaustion_signal_is_retried_once_after_30_seconds_then_stops_the_command(tmp_path):
    src, transport, sleeps = source(tmp_path, refusal(429, "insufficient_quota"), refusal(429, "insufficient_quota"))
    with pytest.raises(model_mod.QuotaExhausted) as stop:
        src.get(1, "p")
    assert (stop.value.code, stop.value.cause, stop.value.status) == ("allowance", "insufficient_quota", 429)
    assert sleeps == [30] and len(transport.calls) == 2


def test_the_first_signal_decides_nothing(tmp_path):
    src, transport, sleeps = source(tmp_path, refusal(429, headers={"Retry-After": "3600"}), answered(0.1))
    assert src.get(1, "p").http_status == 200 and sleeps == [30]


def test_any_other_429_follows_the_retry_delays(tmp_path):
    src, transport, sleeps = source(tmp_path, refusal(429, "rate_limit_exceeded"), answered(0.1))
    assert src.get(1, "p").http_status == 200 and sleeps == [2]


def test_a_403_stays_provider_refused(tmp_path):
    src = source(tmp_path, refusal(403))[0]
    with pytest.raises(model_mod.ProviderRefused):
        src.get(1, "p")


def test_the_allowance_stop_has_its_own_sentence_and_reason(tmp_path, capsys):
    import io
    from kos_graph import log
    error = model_mod.QuotaExhausted(1, "allowance", None, 429, "insufficient_quota")
    model_mod.log_quota(error, 3)
    line = capsys.readouterr().err
    assert "reason=allowance_exhausted" in line and "cause=insufficient_quota" in line and "code=allowance" in line
    assert log._value(model_mod.ALLOWANCE_MESSAGE) in line and model_mod.stop_reason(error) == "allowance_exhausted"
    assert model_mod.stop_reason(model_mod.QuotaExhausted(1, "402", None, 402)) == "quota_exhausted"


# AC-32 · the route -------------------------------------------------------------------------------------------------------

# AC-33 · the broker, the fingerprint, the body ---------------------------------------------------------------------------

def test_the_brokers_exhaustion_causes_are_the_clients_quota_codes():
    assert set(broker.ALLOWANCE_CAUSES) == set(model_mod.QUOTA_CODES)


BODY = {"model": "deepseek/deepseek-v4.1-flash", "max_tokens": 321, "system": [{"type": "text", "text": "S"}],
        "messages": [{"role": "user", "content": "hi"}], "tools": [{"name": "write", "input_schema": {"type": "object"}}],
        "tool_choice": {"type": "auto"}, "temperature": 1, "thinking": {"type": "enabled"}}


def test_the_body_to_openrouter_is_byte_identical_to_the_earlier_brokers():
    """The digest below was taken from the broker of the accepted fingerprint on this same input: the OpenRouter form must not move."""
    sent = broker._json(broker._generation_request(BODY, broker.OPENROUTER_RECIPIENT))
    assert hashlib.sha256(sent).hexdigest() == "f4755715fafa44611d0f20a57f9e8cb79d9befc839fd0d29aa126cd5d0c95e81"


def test_the_body_to_a_declared_recipient_names_its_model_and_has_no_provider_table():
    declared = {**broker.OPENROUTER_RECIPIENT, "model": "deepseek-v4.1-flash", "upstream_pin": False}
    sent = broker._json(broker._generation_request(BODY, declared))
    assert b'"provider"' not in sent and sent.startswith(b'{"model":"deepseek-v4.1-flash"')
    assert hashlib.sha256(sent).hexdigest() == "e741619d6bd563b10e7e436df874568df6a29ec1e17943c93e0d4491be64a8ea"


def test_the_passes_digest_of_the_run_fingerprint_is_unchanged():
    from kos_graph.harness import passes
    assert passes.passes_digest() == "184c5e2c7c8622a86fda3e1bb3b2ac9382b8ebc2287f7cac64e259af1fac0f1e"


# AC-33 · the graph's broker on a recipient without the upstream pin -------------------------------------------------------

def declared_stand(monkeypatch, status, body, **more):
    from test_harness_broker import Stand
    stand = Stand(monkeypatch, status=status, body=body)
    stand.recipient = {**stand.recipient, "upstream_pin": False, "session_header": "x-opencode-session",
                       "settled_cost": ["opencode", "list_cost"], **more}
    monkeypatch.setattr(broker, "ALLOWANCE_RETRY_SECONDS", 0)
    return stand


def test_a_403_is_latched_and_the_next_request_never_reaches_the_provider(monkeypatch):
    from test_harness_broker import message
    stand = declared_stand(monkeypatch, 403, json.dumps({"error": {"code": "forbidden"}}).encode(), drawn_allowance=None)
    try:
        stand.start()
        assert stand.post(message())[0] == 403 and stand.post(message())[0] == 403
        assert len(stand.upstream.seen) == 1
        denied = [r for r in stand.rows if r["event"] == "denied"]
        assert denied[0]["reason"] == "provider_refused" and denied[0]["cause"] == "forbidden"
        assert [r["cost"] if "cost" in r else r.get("cost_usd") for r in stand.rows if r["event"] == "outcome"][0] == 0.0
    finally:
        stand.stop()


def test_a_second_exhaustion_signal_latches_the_allowance_and_marks_the_quota(monkeypatch):
    from test_harness_broker import message
    stand = declared_stand(monkeypatch, 429, json.dumps({"error": {"code": "insufficient_quota"}}).encode(),
                           drawn_allowance=["opencode", "allowance"])
    try:
        stand.start()
        status, _ = stand.post(message())
        assert status == 402 and len(stand.upstream.seen) == 2
        assert stand.post(message())[0] == 402 and len(stand.upstream.seen) == 2
        assert [r["reason"] for r in stand.rows if r["event"] == "denied"][:2] == ["provider_allowance_signal", "provider_allowance"]
    finally:
        stand.stop()


def test_the_body_sent_to_a_declared_recipient_has_no_provider_table(monkeypatch):
    from test_harness_broker import message
    stand = declared_stand(monkeypatch, 200, None, drawn_allowance=None)
    stand.recipient = {**stand.recipient, "model": "deepseek-v4.1-flash"}
    try:
        stand.start()
        assert stand.post({**message(), "model": pins.MODEL})[0] == 200
        sent = stand.upstream.seen[0]
        assert "provider" not in sent and sent["model"] == "deepseek-v4.1-flash"
    finally:
        stand.stop()


# AC-32 · the route of the graph's Harness job ----------------------------------------------------------------------------

MESSAGES = DECLARED.replace("[providers.go]", "[providers.go_messages]").replace('protocol = "chat-completions"', 'protocol = "messages"') \
    .replace("/openai/v1", "/anthropic/v1")
HARNESS_JOB = '[jobs.extract_graph_harness]\nuse = ["go_messages:deepseek-v4.1-flash"]\n'
RULE_MESSAGES = '[[egress]]\nto = "go_messages"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'


def harness_setup(tmp_path, text):
    return harness_config.configure(env(tmp_path, text), injected=True)


def test_a_declared_recipient_is_admitted_with_its_wire(tmp_path):
    setup = harness_setup(tmp_path, HEAD + DECLARED + MESSAGES + FLASH + HARNESS_JOB + RULE + RULE_MESSAGES)
    recipient = setup.recipient
    assert recipient["upstream_pin"] is False and recipient["host"] == "go.example.com" and recipient["model"] == "deepseek-v4.1-flash"
    assert recipient["session_header"] == "x-opencode-session" and recipient["settled_cost"] == ["opencode", "list_cost"]


def test_a_declared_recipient_without_its_own_settled_cost_is_refused(tmp_path):
    text = HEAD + DECLARED + MESSAGES.replace('settled_cost = "usage.opencode.list_cost"\n', "") + FLASH + HARNESS_JOB + RULE + RULE_MESSAGES
    with pytest.raises(model_mod.ConfigRefused) as refused:
        harness_setup(tmp_path, text)
    assert refused.value.reason == "harness_route_refused"


# --- the review's fixes -----------------------------------------------------------------------------------------------------

def _outcome_state(pinned):
    from kos_graph.harness.runner import AttemptState
    state = AttemptState("d" * 64, None, pinned=pinned)
    state.receive_broker({"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.05})
    state.receive_broker({"event": "outcome", "request": 1, "status": 403, "provider": None, "input_tokens": 0, "output_tokens": 0,
                          "cost_usd": 0.0, "allowance_usd": None, "charged_upper_usd": 0.0})
    return state.requests[1]["charged"]


def test_a_declared_recipients_non_200_settles_at_zero_and_the_pinned_one_keeps_the_reservation():
    assert _outcome_state(pinned=False) == 0.0
    assert _outcome_state(pinned=True) == 0.05


def test_one_session_serves_the_stages_and_the_second_look_of_a_note_run():
    from kos_graph.extraction import model as model_mod
    a = model_mod.ModelSource.__new__(model_mod.ModelSource)
    b = model_mod.ModelSource.__new__(model_mod.ModelSource)
    a.begin_run("r1", "e" * 64, "00000000-0000-4000-8000-000000000000")
    b.begin_run("r1", "e" * 64, "00000000-0000-4000-8000-000000000000")
    assert a._session == b._session and a.run == "r1"


# --- SPEC-099 AC-14 runs 6 and 7: two requests at once -----------------------------------------------------------------------

def two_at_once(monkeypatch, later):
    """Both first signals reach the provider before either resend; `later` is the status of every later call (200 or 429). The later
    waiter's wait ends only after the first request's resend has latched (run 7) or at once (run 6)."""
    import http.server
    from test_harness_broker import Stand, message, UpstreamHandler
    stand = declared_stand(monkeypatch, 200, None, drawn_allowance=["opencode", "allowance"])
    gate, count, lock, latched, sleepers = threading.Barrier(2, timeout=5), [0], threading.Lock(), threading.Event(), []
    body = json.dumps({"error": {"code": "insufficient_quota"}}).encode()

    class Handler(UpstreamHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            self.server.seen.append(json.loads(self.rfile.read(size)))
            with lock:
                count[0] += 1
                nth = count[0]
            if nth <= 2:
                try:
                    gate.wait()
                except threading.BrokenBarrierError:
                    pass
            if nth <= 2 or later == 429:
                self.send_response(429)
                self.send_header("Retry-After", "3600")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in ({"type": "message_start", "message": {"usage": {"input_tokens": 10}}},
                          {"type": "message_delta", "usage": {"output_tokens": 5, "opencode": {"list_cost": 0.001}}},
                          {"type": "message_stop"}):
                self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")

    stand.upstream.RequestHandlerClass = Handler
    original = broker.UnixServer.latch_once

    def latch_once(server, value):
        result = original(server, value)
        latched.set()
        return result

    monkeypatch.setattr(broker.UnixServer, "latch_once", latch_once)

    def sleep(seconds):
        with lock:
            sleepers.append(1)
            mine = len(sleepers)
        if mine > 1 and later == 429:
            assert latched.wait(5)

    monkeypatch.setattr(broker, "time", types.SimpleNamespace(monotonic=time.monotonic, sleep=sleep))
    stand.recipient = {**stand.recipient, "settled_cost": ["opencode", "list_cost"]}
    stand.start()
    results = []
    threads = [threading.Thread(target=lambda: results.append(stand.post(message())[0])) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    return stand, results


def test_ac14_run_6_two_simultaneous_first_signals_each_get_one_resend_and_neither_latches(monkeypatch):
    stand, results = two_at_once(monkeypatch, 200)
    try:
        assert results == [200, 200] and len(stand.upstream.seen) == 4
        denied = [r["reason"] for r in stand.rows if r["event"] == "denied"]
        assert denied == ["provider_allowance_signal"] * 2
        assert [r["event"] for r in stand.rows].count("request") == 2
    finally:
        stand.stop()


def test_ac14_run_7_the_later_waiter_is_not_resent_once_the_first_resend_has_latched(monkeypatch):
    from test_harness_broker import message
    stand, results = two_at_once(monkeypatch, 429)
    try:
        assert sorted(results) == [402, 402] and len(stand.upstream.seen) == 3
        outcomes = [r for r in stand.rows if r["event"] == "outcome"]
        assert len(outcomes) == 2 and all(r["cost_usd"] == 0 and r["charged_upper_usd"] == 0 for r in outcomes)
        before = len([r for r in stand.rows if r["event"] == "request"])
        assert stand.post(message())[0] == 402 and len(stand.upstream.seen) == 3
        assert len([r for r in stand.rows if r["event"] == "request"]) == before      # a later request writes no `request` row
    finally:
        stand.stop()
