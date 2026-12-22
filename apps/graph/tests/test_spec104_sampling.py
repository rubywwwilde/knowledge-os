"""SPEC-104 C7 (AC-29, AC-30, AC-31): the graph's Harness route has settable sampling. The broker on a fake upstream on loopback, the control
line, the commands' options, the fingerprint and the log. At the defaults nothing sent changes. Invented data only, no network, no model."""

import hashlib
import io
import json
import signal
import sys

import pytest
from harness_support import events, good, items, process, stand  # noqa: F401
from test_harness_broker import SESSION, Stand, message  # noqa: F401
from test_harness_budget import feed
from test_provider_wire_j import BODY
from test_spec104_broker_outcome import START, STOP, delta, start, streaming
from test_extraction_cli import CID, URL, last, run
from test_harness_backfill import models  # noqa: F401  (the models file of the Harness backfill tests)
from test_extraction_cli import stand as cli_stand  # noqa: F401  (the 4-tuple stand of the types tests)

from kos_graph.extraction import commands
from kos_graph.harness import broker, passes, pins, route as route_mod, runner

SECRET = "the-thinking-words-of-a-block"
TOOLS = [{"name": "write", "input_schema": {"type": "object"}}]


def sampling_mod():
    from kos_graph.harness import sampling
    return sampling


def wire(temperature=0, top_p=None, budget=None, cap=16384):
    return {"temperature": temperature, "top_p": top_p, "thinking_budget": budget, "max_output": cap}


def posted(monkeypatch, sampling, events=None, **more):
    """One request through the broker at `sampling`: `(status, relayed body, upstream's request, the broker's rows)`."""
    stand = Stand(monkeypatch)
    try:
        if events is not None:
            stand.upstream.RequestHandlerClass = streaming(events)
        stand.start(sampling=sampling)
        status, body = stand.post(message(**more))
        return status, body, (stand.upstream.seen or [None])[0], stand.rows
    finally:
        stand.stop()


# ---- AC-29: the values, the body, the bounds ---------------------------------------------------------------------------------

def test_29_at_the_defaults_the_body_is_todays_byte_for_byte_and_an_explicit_default_is_the_default():
    todays = broker._json(broker._generation_request(BODY, broker.OPENROUTER_RECIPIENT))
    assert hashlib.sha256(todays).hexdigest() == "f4755715fafa44611d0f20a57f9e8cb79d9befc839fd0d29aa126cd5d0c95e81"
    mod = sampling_mod()
    for given in (wire(), mod.Sampling().control(), mod.from_options().control(), mod.from_options("0", None, None, "16384").control(),
                  mod.from_options("0.00", None, None, "16384").control()):
        assert broker._json(broker._generation_request(BODY, broker.OPENROUTER_RECIPIENT, broker._sampling(given))) == todays
    assert mod.from_options("0", None, None, "16384").default and not mod.from_options("0.01").default


def test_29_temperature_and_top_p_are_sent_as_decimals_top_p_after_temperature(monkeypatch):
    status, _, sent, rows = posted(monkeypatch, wire(100, 95))
    assert status == 200
    assert sent["temperature"] == 1.0 and isinstance(sent["temperature"], float) and sent["top_p"] == 0.95
    keys = list(sent)
    assert keys.index("top_p") == keys.index("temperature") + 1
    assert sent["thinking"] == {"type": "disabled"} and sent["max_tokens"] == 100       # thinking still off, the cap still the default
    request = next(r for r in rows if r["event"] == "request")
    assert (request["temperature"], request["top_p"], request["thinking"], request["thinking_budget"]) == (100, 95, "disabled", "-")


def test_29_a_thinking_budget_and_a_larger_cap_take_effect_even_when_the_worker_asked_less(monkeypatch):
    status, _, sent, rows = posted(monkeypatch, wire(0, None, 8192, 32768), max_tokens=16384)
    assert status == 200
    assert sent["thinking"] == {"type": "enabled", "budget_tokens": 8192} and sent["max_tokens"] == 32768 and sent["temperature"] == 0
    assert "top_p" not in sent
    request = next(r for r in rows if r["event"] == "request")
    assert (request["max_output"], request["asked"], request["thinking"], request["thinking_budget"], request["top_p"]) == (32768, 16384, "enabled", 8192, "-")
    # the reservation is `upper_for(size, cap)`
    assert request["charged_upper_usd"] == broker.Budget.upper_for(request["request_bytes"], 32768)


def test_29_a_cap_below_the_default_is_the_requests_whatever_the_worker_asked(monkeypatch):
    _, _, sent, rows = posted(monkeypatch, wire(0, None, None, 50), max_tokens=100)
    assert sent["max_tokens"] == 50
    assert next(r for r in rows if r["event"] == "request")["asked"] == 100


@pytest.mark.parametrize("sampling", [wire(), wire(100, 95), wire(0, None, 4096, 32768), wire(200, 1)])
def test_29_a_workers_own_temperature_and_thinking_are_overridden_and_thinking_is_never_omitted(monkeypatch, sampling):
    _, _, sent, _ = posted(monkeypatch, sampling, temperature=0.3, top_p=0.2, thinking={"type": "enabled", "budget_tokens": 5})
    assert "thinking" in sent
    assert sent["thinking"] == ({"type": "disabled"} if sampling["thinking_budget"] is None
                                else {"type": "enabled", "budget_tokens": sampling["thinking_budget"]})
    assert sent["temperature"] == sampling["temperature"] / 100
    assert sent.get("top_p") == (None if sampling["top_p"] is None else sampling["top_p"] / 100)


BAD = [wire(201), wire(-1), wire(1.5), wire(100, 0), wire(100, 101), wire(100, 0.5), wire(0, None, 1023, 16384), wire(0, None, 16384, 16384),
       wire(0, None, 32768, 32768), wire(0, None, 8192, 32769), wire(0, None, None, 0), wire(0, None, None, 32769), wire(0, None, "8192"),
       wire(True), {"temperature": 0}, {**wire(), "extra": 1}, "temperature", [0, None, None, 16384]]


def test_29_the_brokers_bootstrap_refuses_a_sampling_outside_its_bounds_and_takes_the_edges(monkeypatch):
    reached = []

    class Reached(Exception):
        pass

    def server(*args, **kwargs):
        reached.append(kwargs["sampling"])
        raise Reached()
    monkeypatch.setattr(broker, "UnixServer", server)
    for value in BAD:
        feed(monkeypatch, {"limit": 0.29, "share": 0.17, "requests": 4000, "sampling": value})
        with pytest.raises(RuntimeError, match="input"):
            broker._bootstrap(["generation"])
    assert reached == []
    for value in (wire(0, 1, 1024, 1025), wire(200, 100, 32767, 32768), wire(0, None, None, 1), wire(), wire(0, None, 1024, 16384)):
        feed(monkeypatch, {"limit": 0.29, "share": 0.17, "requests": 4000, "sampling": value})
        with pytest.raises(Reached):
            broker._bootstrap(["generation"])
        assert reached[-1] == value
    feed(monkeypatch, {"limit": 0.29, "share": 0.17, "requests": 4000})          # no `sampling`: the defaults
    with pytest.raises(Reached):
        broker._bootstrap(["generation"])
    assert reached[-1] == wire()


def test_29_a_reply_of_32768_tokens_streams_whole_within_the_larger_bound_and_not_within_the_default_one(monkeypatch):
    chunk = {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "x" * 60000}}
    events = [START, start(0, "text"), *[chunk] * 90, delta(), STOP]                 # about 5.4 MB: more than 4 MiB, less than 8 MiB
    status, body, _, rows = posted(monkeypatch, wire(0, None, None, 32768), events)
    assert status == 200 and body.count(b"\n\n") == len(events) and not [r for r in rows if r["event"] == "denied"]
    assert next(r for r in rows if r["event"] == "outcome")["finish"] == "end_turn"
    status, body, _, rows = posted(monkeypatch, wire(), events)
    assert [r["reason"] for r in rows if r["event"] == "denied"] == ["response_size"]


# ---- the runner, the route and the commands carry it -------------------------------------------------------------------------

def test_29_the_runner_puts_the_sampling_on_the_control_line_the_broker_accepts(monkeypatch):
    mod = sampling_mod()
    spec = runner.Spec(files={}, prompt="p", key="k")
    assert runner.control_of(spec, 1e9)["sampling"] == wire()
    chosen = mod.Sampling(100, 95, 8192, 32768)
    spec = runner.Spec(files={}, prompt="p", key="k", sampling=chosen)
    control = runner.control_of(spec, 1e9)
    assert control["sampling"] == wire(100, 95, 8192, 32768) and broker._sampling(control["sampling"]) == control["sampling"]


def test_29_the_options_are_read_into_hundredths_and_refused_outside_their_bounds():
    mod = sampling_mod()
    assert mod.from_options("1.0", "0.95", "8192", "32768") == mod.Sampling(100, 95, 8192, 32768)
    assert mod.from_options("2", "1", None, "1") == mod.Sampling(200, 100, None, 1) and mod.from_options("0.07").temperature == 7
    for kwargs, reason in (({"temperature": "2.01"}, "harness_temperature_invalid"), ({"temperature": "-0.1"}, "harness_temperature_invalid"),
                           ({"temperature": "hot"}, "harness_temperature_invalid"), ({"temperature": "0.955"}, "harness_temperature_invalid"),
                           ({"top_p": "0"}, "harness_top_p_invalid"), ({"top_p": "1.01"}, "harness_top_p_invalid"),
                           ({"max_output": "32769"}, "harness_max_output_invalid"), ({"max_output": "0"}, "harness_max_output_invalid"),
                           ({"thinking_budget": "1023"}, "harness_thinking_budget_invalid"),
                           ({"thinking_budget": "16384"}, "harness_thinking_budget_invalid"),
                           ({"thinking_budget": "32768", "max_output": "32768"}, "harness_thinking_budget_invalid")):
        with pytest.raises(commands.UsageError) as raised:
            mod.from_options(**kwargs)
        assert raised.value.reason == reason, kwargs
    assert mod.from_options(thinking_budget="32767", max_output="32768").thinking_budget == 32767


def test_29_process_refuses_a_setting_outside_its_bounds_with_exit_2_and_takes_none_on_the_direct_route(stand, capsys):   # noqa: F811
    lake, data, tmp = stand
    base = ["process", "--data", data, "--mcp", URL, "--test-lake", "--content-id", CID]
    for extra, reason in ((["--harness-temperature", "2.5"], "harness_temperature_invalid"), (["--harness-top-p", "0"], "harness_top_p_invalid"),
                          (["--harness-top-p", "1.5"], "harness_top_p_invalid"), (["--harness-max-output", "40000"], "harness_max_output_invalid"),
                          (["--harness-thinking-budget", "512"], "harness_thinking_budget_invalid"),
                          (["--harness-thinking-budget", "16384"], "harness_thinking_budget_invalid")):
        code, out, _ = run([*base, "--route", "harness", "--spend-cap", "0.5", *extra], lake, capsys)
        assert code == 2 and last(out)["reason"] == reason, extra
    for extra in (["--harness-temperature", "1.0"], ["--harness-top-p", "0.9"], ["--harness-thinking-budget", "2048"], ["--harness-max-output", "20000"]):
        code, out, _ = run([*base, "--passes", "single", *extra], lake, capsys)
        assert code == 2 and last(out)["reason"] == "harness_option_on_direct_route", extra


def checking_pass(stand, capsys, *more):
    lake, data, tmp = stand
    seen = []
    original = commands._harness_route

    def capturing(*args):
        harness, refusal = original(*args)
        seen.append(harness)
        return harness, refusal
    commands._harness_route = capturing
    try:
        code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)}, *more, "--again")
    finally:
        commands._harness_route = original
    return code, err, seen[0]


def test_29_the_options_reach_the_route_and_the_pass_start_line_and_move_the_digest(stand, capsys):   # noqa: F811
    mod = sampling_mod()
    code, err, harness = checking_pass(stand, capsys)
    first = events(err, "HARNESS_PASS_STARTED")[0]
    assert code == 0 and harness.sampling == mod.Sampling() and harness.sampling.default
    assert (first["temperature"], first["top_p"], first["thinking_budget"], first["max_output"]) == ("0", "-", "-", "16384")
    code, err, harness = checking_pass(stand, capsys, "--harness-temperature", "1.0", "--harness-top-p", "0.95", "--harness-thinking-budget", "8192",
                                       "--harness-max-output", "32768")
    second = events(err, "HARNESS_PASS_STARTED")[0]
    assert code == 0 and harness.sampling == mod.Sampling(100, 95, 8192, 32768)
    assert (second["temperature"], second["top_p"], second["thinking_budget"], second["max_output"]) == ("100", "95", "8192", "32768")
    assert second["prompt_sha256"] != first["prompt_sha256"]


def test_31_an_explicit_value_equal_to_its_default_gives_todays_line_and_digest(stand, capsys):   # noqa: F811
    code, err, harness = checking_pass(stand, capsys)
    plain = events(err, "HARNESS_PASS_STARTED")[0]
    code, err, harness = checking_pass(stand, capsys, "--harness-temperature", "0", "--harness-max-output", "16384")
    same = events(err, "HARNESS_PASS_STARTED")[0]
    assert harness.sampling.default and same["prompt_sha256"] == plain["prompt_sha256"]
    assert (same["temperature"], same["top_p"], same["thinking_budget"], same["max_output"]) == ("0", "-", "-", "16384")


def test_29_the_route_hands_its_sampling_to_the_runner_in_the_pass_spec():
    mod = sampling_mod()
    specs = []
    route = route_mod.HarnessRoute(setup=None, cap=.5, sampling=mod.Sampling(100, 95, None, 20000))
    route.attempt_runner = lambda spec: specs.append(spec) or runner.Result(reason="harness_failed")
    # `_execute` builds the spec from the route's own setting
    route.setup = type("S", (), {"key": type("K", (), {"value": lambda self: "k"})(), "recipient": None, "model": "m"})()
    route._execute("run", "extract", 1, {"a": b"x"}, "prompt", 0.1, 60)
    assert specs[0].sampling == mod.Sampling(100, 95, None, 20000)


def test_29_types_apply_reads_the_same_options(cli_stand, capsys, models, monkeypatch):
    from test_harness_backfill import DRAFT, answers
    from test_types_backfill import BY, preview, prepared
    from kos_graph.inbox import types_commands
    mod = sampling_mod()
    lake, data, tmp = prepared(cli_stand, capsys)
    digest = preview(lake, data, capsys)["digest"]
    seen = []
    original = types_commands._harness_route
    monkeypatch.setattr(types_commands, "_harness_route", lambda a, refusal, cap, sampling=None: (seen.append(sampling), original(a, refusal, cap, sampling))[1])
    base = ["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", "2027-02-01"]
    code, out, err = run([*base, "--route", "harness", "--spend-cap", "0.5", "--answer-dir", answers(tmp, p1=DRAFT, p2=items(changed=False)),
                          "--harness-temperature", "1.0", "--harness-top-p", "0.95", "--harness-thinking-budget", "8192", "--harness-max-output", "32768"],
                         lake, capsys)
    assert seen == [mod.Sampling(100, 95, 8192, 32768)]
    assert code in (0, 1) and events(err, "HARNESS_PASS_STARTED")[0]["thinking_budget"] == "8192"
    for extra, reason in (([ "--route", "harness", "--spend-cap", "0.5", "--harness-top-p", "2"], "harness_top_p_invalid"),
                          (["--harness-temperature", "1.0"], "harness_option_on_direct_route")):
        code, out, _ = run([*base, *extra], lake, capsys)
        assert code == 2 and last(out)["reason"] == reason


# ---- AC-30: thinking blocks both ways, the reasoning tokens -------------------------------------------------------------------

THINKING = {"type": "thinking", "thinking": SECRET, "signature": ""}
REDACTED = {"type": "redacted_thinking", "data": "opaque-data"}
TOOL_USE = {"type": "tool_use", "id": "toolu_1", "name": "write", "input": {}}
TURN = [{"role": "user", "content": "go"}, {"role": "assistant", "content": [THINKING, REDACTED, TOOL_USE]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "done"}]}]


def two_requests(monkeypatch, sampling, events):
    stand = Stand(monkeypatch)
    try:
        stand.upstream.RequestHandlerClass = streaming(events)
        stand.start(sampling=sampling)
        first = stand.post(message(tools=TOOLS))
        second = stand.post({**message(tools=TOOLS), "messages": TURN})
        return first, second, list(stand.upstream.seen), stand.rows
    finally:
        stand.stop()


def test_30_with_thinking_on_a_thinking_block_reaches_the_worker_and_comes_back_unchanged_in_the_next_request(monkeypatch):
    events = [START, start(0, "thinking", thinking="", signature=""), start(1, "tool_use", id="toolu_1", name="write", input={}), delta("tool_use"), STOP]
    (status, body), (status2, _), seen, rows = two_requests(monkeypatch, wire(100, 95, 8192, 32768), events)
    relayed = [json.loads(line[len(b"data: "):]) for line in body.split(b"\n\n") if line]
    assert status == 200 and relayed == events
    assert status2 == 200 and seen[1]["messages"][1]["content"] == [THINKING, REDACTED, TOOL_USE]
    outcome = next(r for r in rows if r["event"] == "outcome")
    assert outcome["thinking_blocks"] == 1 and outcome["tool_blocks"] == 1 and SECRET not in json.dumps(rows)       # nothing of its text reaches a row


def test_30_with_thinking_off_a_thinking_block_in_a_request_is_refused_content_as_today(monkeypatch):
    events = [START, start(0, "text"), delta(), STOP]
    (_, _), (status2, _), seen, rows = two_requests(monkeypatch, wire(), events)
    assert status2 == 403 and len(seen) == 1
    assert [r["reason"] for r in rows if r["event"] == "denied"] == ["content"] and SECRET not in json.dumps(rows)


@pytest.mark.parametrize("bad", [
    {"role": "user", "content": [THINKING]},                                   # a thinking block is the assistant's alone
    {"role": "assistant", "content": [{"type": "thinking", "thinking": SECRET}]},      # no signature
    {"role": "assistant", "content": [{"type": "thinking", "thinking": 1, "signature": ""}]},
    {"role": "assistant", "content": [{"type": "redacted_thinking", "data": 7}]},
    {"role": "assistant", "content": [{"type": "tool_result", "tool_use_id": "t", "content": [THINKING]}]}])
def test_30_even_with_thinking_on_a_malformed_thinking_block_or_one_in_a_user_message_is_refused(monkeypatch, bad):
    stand = Stand(monkeypatch)
    try:
        stand.start(sampling=wire(0, None, 4096, 16384))
        assert stand.post({**message(), "messages": [{"role": "user", "content": "x"}, bad]})[0] == 403
        assert stand.post({**message(), "system": [THINKING]})[0] == 403
        assert stand.upstream.seen == []
    finally:
        stand.stop()


def declared_run(monkeypatch, usage):
    stand = Stand(monkeypatch)
    stand.recipient = {**stand.recipient, "upstream_pin": False, "settled_cost": ["opencode", "list_cost"]}
    stand.upstream.RequestHandlerClass = streaming([START, start(0, "text"), {**delta(), "usage": usage}, STOP])
    try:
        stand.start(sampling=wire(0, None, 2048, 4096))
        assert stand.post(message())[0] == 200
        return next(r for r in stand.rows if r["event"] == "outcome")
    finally:
        stand.stop()


def test_30_the_reasoning_tokens_are_read_from_the_opencode_usage_and_the_cost_still_from_the_declared_path(monkeypatch):
    row = declared_run(monkeypatch, {"output_tokens": 900, "cost": 0, "opencode": {"list_cost": 0.002, "tokens": {"reasoning": 77}}})
    assert row["reasoning_tokens"] == 77 and row["cost_usd"] == 0.002 and row["output_tokens"] == 900
    row = declared_run(monkeypatch, {"output_tokens": 9, "cost": 0, "opencode": {"list_cost": 0.002}})
    assert row["reasoning_tokens"] == "-" and row["cost_usd"] == 0.002
    row = declared_run(monkeypatch, {"output_tokens": 9, "cost": 0, "opencode": {"list_cost": 0.002, "tokens": {"reasoning": "many"}}})
    assert row["reasoning_tokens"] == "-"


def test_30_two_turns_that_differ_only_in_their_thinking_blocks_have_the_same_signature_and_count_as_repeats():
    def conversation(thinking):
        messages = [{"role": "user", "content": "go"}]
        for n in range(3):
            said = [*([{"type": "thinking", "thinking": f"t{n}{thinking}", "signature": f"s{n}"}] if thinking else []),
                    {"type": "tool_use", "id": f"toolu_{n}", "name": "write", "input": {"x": 1}}]
            messages += [{"role": "assistant", "content": said},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"toolu_{n}", "content": "same"}]}]
        return messages
    plain, thought, other = conversation(False), conversation("a"), conversation("b")
    assert broker.last_turn(plain) == broker.last_turn(thought) == broker.last_turn(other) and "sig" in broker.last_turn(plain)
    stopped = broker.repeat_run(plain, 3, 2, 1)
    assert stopped[2] is True and broker.repeat_run(thought, 3, 2, 1) == stopped == broker.repeat_run(other, 3, 2, 1)


# ---- AC-31: the fingerprint and the log ---------------------------------------------------------------------------------------

def test_31_the_fingerprints_and_the_overlay_stand_at_the_defaults():
    mod = sampling_mod()
    assert passes.passes_digest() == "900d919eac8e4d2a34e869c33862a1a1b384794198d9d0dcad1a8281e928203c"
    assert passes.passes_digest(mod.Sampling()) == passes.passes_digest(mod.from_options("0", None, None, "16384")) == passes.passes_digest()
    assert pins.ACCEPTED_BROKER_SHA256 == "5cf97e93202a990b0ea592186512b305d9cc07554a605964549816ba689ec841"


def test_31_each_non_default_setting_alone_changes_the_digest_and_the_same_settings_give_the_same_one():
    mod = sampling_mod()
    base = passes.passes_digest()
    varied = [mod.Sampling(100), mod.Sampling(0, 95), mod.Sampling(0, None, 1024), mod.Sampling(0, None, None, 32768), mod.Sampling(0, None, None, 8000)]
    digests = [passes.passes_digest(s) for s in varied]
    assert len({base, *digests}) == len(varied) + 1
    assert passes.passes_digest(mod.Sampling(100, 95, 8192, 32768)) == passes.passes_digest(mod.from_options("1.0", "0.95", "8192", "32768"))
    assert mod.Sampling(100, 95, 8192, 32768).digest_line() == "sampling t=100 p=95 think=8192 out=32768"
    assert mod.Sampling().digest_line() == "sampling t=0 p=- think=- out=16384"
    assert passes.passes_digest(mod.Sampling(100)) != passes.passes_digest(mod.Sampling(0, 100))


def test_31_the_request_row_and_the_log_lines_carry_the_settings(monkeypatch, capsys):
    from kos_graph import log
    _, _, _, rows = posted(monkeypatch, wire(150, 90, 2048, 4096), max_tokens=3000)
    request = next(r for r in rows if r["event"] == "request")
    assert {k: request[k] for k in ("temperature", "top_p", "thinking", "thinking_budget", "max_output", "asked")} == {
        "temperature": 150, "top_p": 90, "thinking": "enabled", "thinking_budget": 2048, "max_output": 4096, "asked": 3000}
    log.event(1, "t", "T")
    capsys.readouterr()
    state = runner.AttemptState("d" * 64, lambda event, **f: route_mod.HarnessRoute._emit(None, "run1", "stage", 1, event, **f))
    state.receive_broker({**request, "request": 1})
    state.receive_broker({"event": "outcome", "request": 1, "status": 200, "provider": "wafer", "reasoning_tokens": 40, "output_tokens": 50})
    lines = capsys.readouterr().err.splitlines()
    line = next(l for l in lines if "HARNESS_MODEL_REQUEST" in l)
    for field in ("temperature=150", "top_p=90", "thinking=enabled", "thinking_budget=2048", "max_output=4096", "asked=3000"):
        assert field in line, (field, line)
    assert "reasoning_tokens=40" in next(l for l in lines if "HARNESS_MODEL_OUTCOME" in l)
    state = runner.AttemptState("d" * 64, lambda event, **f: route_mod.HarnessRoute._emit(None, "run1", "stage", 2, event, **f))
    state.receive_broker({"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.01, "temperature": 0, "thinking": "disabled"})
    line = next(l for l in capsys.readouterr().err.splitlines() if "HARNESS_MODEL_REQUEST" in l)       # an older row: dashes
    assert "top_p=-" in line and "thinking_budget=-" in line and "max_output=-" in line and "asked=-" in line


def test_31_the_overlay_is_todays_and_no_command_keeps_dshs_session_logs():
    assert hashlib.sha256(runner.OVERLAY.encode()).hexdigest() == "406e9f48663f07a88a5b68a629e9fb923f8f87c1eb0edcab6962a0170d3e59ce"   # the overlay of `3ca40fe`
    assert "- id: session-log-deepseek\n  disabled: true\n" in runner.OVERLAY and "maxTokens: 16384" in runner.OVERLAY
    import argparse
    from kos_graph import cli

    def options(parser):
        found = []
        for action in parser._actions:
            found += action.option_strings
            if isinstance(action, argparse._SubParsersAction):
                for sub in action.choices.values():
                    found += options(sub)
        return found
    found = options(cli._parser())
    assert "--spend-cap" in found and not [o for o in found if "session" in o or "keep-log" in o or "dsh-log" in o]


# ---- review of T-117 -------------------------------------------------------------------------------------------------------------


def test_29_a_thinking_budget_is_always_below_the_requests_max_tokens_even_at_the_default_cap_when_the_worker_asked_less(monkeypatch):
    _, _, sent, rows = posted(monkeypatch, wire(0, None, 8192, 16384), max_tokens=100)          # the protocol refuses `budget_tokens >= max_tokens`
    assert sent["thinking"] == {"type": "enabled", "budget_tokens": 8192} and sent["max_tokens"] == 8193
    request = next(r for r in rows if r["event"] == "request")
    assert (request["max_output"], request["asked"], request["charged_upper_usd"]) == (8193, 100, broker.Budget.upper_for(request["request_bytes"], 8193))
    _, _, sent, _ = posted(monkeypatch, wire(0, None, 8192, 16384), max_tokens=12000)           # the worker's own ask, when it is above the budget, stands
    assert sent["max_tokens"] == 12000
    _, _, sent, _ = posted(monkeypatch, wire(0, None, None, 16384), max_tokens=100)             # thinking off: today's body
    assert sent["max_tokens"] == 100


@pytest.mark.parametrize("kwargs", [{"temperature": "1e999999999"}, {"temperature": "-1e999999999"}, {"temperature": "1E+99999999999999999999"},
                                    {"top_p": "1e999999999"}, {"top_p": "9" * 5000}, {"temperature": "NaN"}, {"top_p": "Infinity"},
                                    {"temperature": "sNaN"}, {"max_output": "9" * 5000}, {"thinking_budget": "1e3"}])
def test_29_a_value_too_large_to_compute_is_refused_like_any_other_bad_value(kwargs):
    with pytest.raises(commands.UsageError):
        sampling_mod().from_options(**kwargs)


def test_29_process_refuses_an_overflowing_decimal_with_exit_2(stand, capsys):   # noqa: F811
    lake, data, tmp = stand
    base = ["process", "--data", data, "--mcp", URL, "--test-lake", "--content-id", CID, "--route", "harness", "--spend-cap", "0.5"]
    for extra, reason in ((["--harness-temperature", "1e999999999"], "harness_temperature_invalid"),
                          (["--harness-top-p", "1e999999999"], "harness_top_p_invalid")):
        code, out, _ = run([*base, *extra], lake, capsys)
        assert code == 2 and last(out)["reason"] == reason, extra
