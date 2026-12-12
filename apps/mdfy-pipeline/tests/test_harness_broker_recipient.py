"""The Enrich broker sends to the recipient its control line declares and settles on the declared figure (SPEC-099, amendment of
2026-12-12, E1 to E6; AC-11 to AC-14). The provider is a stub behind the broker's `_request`; no network is used."""

import json
import time
from types import SimpleNamespace

import pytest

from memory_os import harness_broker, harness_worker
from test_harness_spec095_size import Unix, real_broker, post, spend  # noqa: F401  (fixtures and helpers)

GO = {"provider": "go_messages", "scheme": "https", "host": "go.example.com", "port": 443, "path": "/anthropic/v1/messages",
      "model": "deepseek-v4.1-flash", "upstream_pin": False, "session_header": "x-opencode-session",
      "settled_cost": ["opencode", "list_cost"], "drawn_allowance": ["opencode", "allowance"]}
SESSION = "11111111-2222-3333-4444-555555555555"


def stream(cost=0.001, out=1, usage_extra=None):
    usage = {"output_tokens": out, "opencode": {"list_cost": cost, "allowance": 0.0004}, "cost": 0, **(usage_extra or {})}
    return [b'data: {"type":"message_start","message":{"usage":{"input_tokens":5}}}\n', b"\n",
            b'data: ' + json.dumps({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": usage}).encode() + b"\n", b"\n",
            b'data: {"type":"message_stop"}\n']


class Scripted:
    """The provider's answers in order: `(status, headers, body_or_lines)`; the last one repeats. Keeps what it was sent."""

    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def __call__(self, key, raw, deadline, recipient=None, session=None):
        self.sent.append((raw, recipient, session))
        status, headers, body = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        lines = list(body) if isinstance(body, list) else []
        data = b"" if isinstance(body, list) else body
        response = SimpleNamespace(status=status, getheader=lambda name, default=None: headers.get(name, default),
                                   readline=lambda n=0: lines.pop(0) if lines else b"",
                                   read=lambda n=-1: data[:n] if n >= 0 else data)
        response.__enter__ = lambda: response
        return SimpleNamespace(close=lambda: None), _Ctx(response)


class _Ctx:
    def __init__(self, inner):
        self.status, self.readline, self.read, self.getheader = inner.status, inner.readline, inner.read, inner.getheader

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def rows(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]


def start(real_broker, upstream, **kw):
    return real_broker(upstream, recipient=GO, **kw)


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(harness_broker, "ALLOWANCE_RETRY_SECONDS", 0)


def error(code):
    return json.dumps({"error": {"code": code, "message": "never kept"}}).encode()


# AC-11: the recipient and the declared figure -----------------------------------------------------------------------------

def test_the_declared_recipient_gets_its_model_no_provider_table_and_the_declared_cost_settles(real_broker, capsys):
    upstream = Scripted((200, {}, stream(cost=0.002)))
    path = start(real_broker, upstream)
    assert post(path)[0] == 200
    sent = json.loads(upstream.sent[0][0])
    assert sent["model"] == "deepseek-v4.1-flash" and "provider" not in sent and upstream.sent[0][1] == GO
    outcome = [r for r in rows(capsys) if r["event"] == "outcome"][0]
    assert outcome["cost_usd"] == 0.002 and outcome["allowance_usd"] == 0.0004     # Go's zero `usage.cost` is not the figure


def test_a_declared_zero_with_output_tokens_is_unknown_and_charged_the_ceiling(real_broker, capsys):
    path = start(real_broker, Scripted((200, {}, stream(cost=0, out=7))))
    assert post(path)[0] == 200
    outcome = [r for r in rows(capsys) if r["event"] == "outcome"][0]
    assert outcome["cost_usd"] is None and outcome["charged_upper_usd"] == outcome["reserved_usd"]


def test_the_request_carries_the_user_agent_and_the_session_header(monkeypatch):
    seen = {}

    class Connection:
        def __init__(self, host, port, timeout=None):
            seen["where"] = (host, port)

        def request(self, method, path, body, headers):
            seen.update(path=path, headers=headers)

        def getresponse(self):
            return "answer"

    monkeypatch.setattr(harness_broker.http.client, "HTTPSConnection", Connection)
    harness_broker._request("k" * 8, b"{}", time.monotonic() + 5, GO, SESSION)
    assert seen["where"] == ("go.example.com", 443) and seen["path"] == "/anthropic/v1/messages"
    assert seen["headers"]["User-Agent"] == "knowledge-os/1.0" and seen["headers"]["x-opencode-session"] == SESSION
    harness_broker._request("k" * 8, b"{}", time.monotonic() + 5, {**GO, "session_header": None}, SESSION)
    assert not any(name.startswith("x-opencode") for name in seen["headers"])


# AC-12: the one mode ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["review", "structure", "other"])
def test_the_broker_serves_the_generation_mode_only(monkeypatch, mode):
    import io
    import sys
    control = json.dumps({"key": "k" * 8, "seconds": 5, "recipient": harness_broker.OPENROUTER_RECIPIENT})
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(control.encode() + b"\n")))
    with pytest.raises(RuntimeError, match="^input$"):
        harness_broker._bootstrap([mode])


def test_the_control_line_must_name_a_recipient_and_a_session_when_a_header_is_declared(monkeypatch):
    import io
    import sys
    for control in ({"key": "k" * 8, "seconds": 5},
                    {"key": "k" * 8, "seconds": 5, "recipient": GO}):
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(control).encode() + b"\n")))
        with pytest.raises(RuntimeError, match="^input$"):
            harness_broker._bootstrap(["generation"])


# AC-13: the refusal table -------------------------------------------------------------------------------------------------

def test_a_403_is_latched_and_the_next_request_is_refused_before_its_reservation(real_broker, capsys):
    upstream = Scripted((403, {}, error("forbidden")))
    path = start(real_broker, upstream)
    assert post(path)[0] == 403
    assert post(path)[0] == 403 and len(upstream.sent) == 1
    log = rows(capsys)
    assert [r["event"] for r in log].count("request") == 1
    denied = [r for r in log if r["event"] == "denied"]
    assert denied[0]["reason"] == "provider_refused" and denied[0]["cause"] == "forbidden" and denied[0]["permanent"] is True
    assert [r for r in log if r["event"] == "outcome"][0]["cost_usd"] == 0.0     # a non-200 without the pin settles at 0


def test_a_short_429_is_rate_limited_and_not_latched(real_broker, capsys):
    upstream = Scripted((429, {"Retry-After": "5"}, error("rate_limit_exceeded")), (200, {}, stream()))
    path = start(real_broker, upstream)
    assert post(path)[0] == 429
    assert post(path)[0] == 200
    denied = [r for r in rows(capsys) if r["event"] == "denied"]
    assert denied[0]["reason"] == "rate_limited" and denied[0]["permanent"] is False


@pytest.mark.parametrize("headers,code", [({"Retry-After": "3600"}, "x"), ({}, "insufficient_quota"), ({}, "credit_balance_exhausted")])
def test_the_first_exhaustion_signal_resends_under_the_same_reservation_and_decides_nothing(real_broker, capsys, headers, code):
    upstream = Scripted((429, headers, error(code)), (200, {}, stream()))
    path = start(real_broker, upstream)
    assert post(path)[0] == 200 and len(upstream.sent) == 2
    log = rows(capsys)
    assert [r["event"] for r in log].count("request") == 1
    assert [r["reason"] for r in log if r["event"] == "denied"] == ["provider_allowance_signal"]


def test_a_second_exhaustion_signal_latches_the_allowance(real_broker, capsys):
    upstream = Scripted((429, {"Retry-After": "3600"}, error("insufficient_quota")))
    path = start(real_broker, upstream)
    status, body = post(path)
    assert status == 400 and b"provider_allowance" in body and len(upstream.sent) == 2
    assert post(path)[0] == 400 and len(upstream.sent) == 2        # refused before any send
    reasons = [r["reason"] for r in rows(capsys) if r["event"] == "denied"]
    assert reasons[:2] == ["provider_allowance_signal", "provider_allowance"]


def test_a_429_on_a_provider_without_an_allowance_is_only_rate_limited(real_broker, capsys):
    upstream = Scripted((429, {"Retry-After": "3600"}, error("insufficient_quota")))
    path = real_broker(upstream, recipient={**GO, "drawn_allowance": None})
    assert post(path)[0] == 429 and len(upstream.sent) == 1
    assert [r["reason"] for r in rows(capsys) if r["event"] == "denied"] == ["rate_limited"]


def test_with_less_than_the_wait_to_the_deadline_the_signal_counts_as_second(real_broker, monkeypatch):
    upstream = Scripted((429, {"Retry-After": "3600"}, error("x")))
    path = real_broker(upstream, recipient=GO)
    monkeypatch.setattr(harness_broker, "ALLOWANCE_RETRY_SECONDS", 10 ** 6)          # more than the attempt's whole time
    assert post(path)[0] == 400 and len(upstream.sent) == 1


def test_openrouter_keeps_todays_handling_with_no_latch(real_broker, capsys):
    upstream = Scripted((403, {}, error("forbidden")), (200, {}, stream(cost=0.001, usage_extra={"cost": 0.001})))
    path = real_broker(upstream)                               # the OpenRouter recipient: the upstream pin
    assert post(path)[0] == 502
    assert post(path)[0] == 200 and len(upstream.sent) == 2


def test_the_cause_is_a_bounded_code_never_the_message(real_broker, capsys):
    upstream = Scripted((403, {}, json.dumps({"error": {"code": "Not A Code!", "message": "secret text"}}).encode()))
    post(start(real_broker, upstream))
    log = rows(capsys)
    assert "secret text" not in json.dumps(log) and [r["cause"] for r in log if r["event"] == "denied"] == ["-"]


# AC-14: the worker's mapping ----------------------------------------------------------------------------------------------

class Both:
    """Two request threads against the broker: every first upstream call of a thread waits at a gate, so that both first signals are
    in before either resend. `after_first(nth_thread_call)` answers the later calls."""

    def __init__(self, real_broker, monkeypatch, answers, wait_for_latch=False):
        import threading
        self.seen, self.lock, self.answers = {}, threading.Lock(), answers
        self.gate, self.upstream_calls = threading.Barrier(2, timeout=5), 0
        self.latched = threading.Event()
        self.sleepers = []
        self.first_sleeper = None
        outer = self
        original = harness_broker.UnixServer.latch_once

        def latch_once(server, value):
            result = original(server, value)
            outer.latched.set()
            return result

        monkeypatch.setattr(harness_broker.UnixServer, "latch_once", latch_once)

        def sleep(seconds):
            with outer.lock:
                outer.sleepers.append(threading.get_ident())
                mine = len(outer.sleepers)
            if mine > 1 and wait_for_latch:
                assert outer.latched.wait(5)          # the later waiter's wait ends after the first request's resend has latched

        monkeypatch.setattr(harness_broker, "time", SimpleNamespace(monotonic=time.monotonic, sleep=sleep))

        def upstream(key, raw, deadline, recipient=None, session=None):
            import threading as t
            who = t.get_ident()
            with outer.lock:
                outer.seen[who] = outer.seen.get(who, 0) + 1
                nth = outer.seen[who]
                outer.upstream_calls += 1
            if nth == 1:
                try:
                    outer.gate.wait()
                except t.BrokenBarrierError:
                    pass
            return Scripted(outer.answers(nth))(key, raw, deadline, recipient, session)

        self.path = start(real_broker, upstream)

    def post_both(self):
        import threading
        results = []
        threads = [threading.Thread(target=lambda: results.append(post(self.path)[0])) for _ in range(2)]
        [t.start() for t in threads]
        [t.join(20) for t in threads]
        return results


SIGNAL = (429, {"Retry-After": "3600"}, error("insufficient_quota"))


def test_ac14_run_6_two_simultaneous_first_signals_each_get_one_resend_and_neither_latches(real_broker, monkeypatch, capsys):
    both = Both(real_broker, monkeypatch, lambda nth: SIGNAL if nth == 1 else (200, {}, stream()))
    assert both.post_both() == [200, 200]
    log = rows(capsys)
    denied = [r["reason"] for r in log if r["event"] == "denied"]
    assert denied == ["provider_allowance_signal"] * 2 and both.upstream_calls == 4
    assert [r["event"] for r in log].count("request") == 2 and [r["event"] for r in log].count("outcome") == 2


def test_ac14_run_7_the_later_waiter_is_not_resent_once_the_first_resend_has_latched(real_broker, monkeypatch, capsys):
    both = Both(real_broker, monkeypatch, lambda nth: SIGNAL, wait_for_latch=True)
    assert both.post_both() == [400, 400]
    assert both.upstream_calls == 3                                  # two first signals and one resend: the other is not resent
    log = rows(capsys)
    denied = [r["reason"] for r in log if r["event"] == "denied"]
    assert denied.count("provider_allowance_signal") == 2 and denied.count("provider_allowance") >= 1
    outcomes = [r for r in log if r["event"] == "outcome"]
    assert len(outcomes) == 2 and all(r["cost_usd"] == 0 and r["charged_upper_usd"] == 0 for r in outcomes)
    assert post(both.path)[0] == 400 and both.upstream_calls == 3     # a later request is refused with no upstream call
    assert [r["event"] for r in rows(capsys)].count("request") == 0   # and writes no `request` row
