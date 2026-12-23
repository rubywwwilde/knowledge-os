"""The graph's trusted, fixed-recipient inference broker for one Harness attempt (SPEC-089 "Runtime").

It runs alone in a trusted container, stdlib only (this file is mounted as `/carrier.py` and run with `python3`). The worker reaches it
through a unix socket in a shared volume and nothing else. It forwards inference requests to the one recipient the host puts on the control
line (the models file's declared provider, `model_config.harness_route`; OpenRouter with the provider object below, or another provider
with no upstream pin), rebuilds every request (reasoning off, `temperature` 0, at most 16,384 output tokens, each unless the control's `sampling` sets it:
SPEC-104 C7), refuses hosted tools and
other models, and writes one JSON line per event to standard output: never a body, never the key.

SPEC-104 C12 (T-151): a reply is held until its stop reason is known. A reply cut at the output cap (`max_tokens`) is never handed to the worker
(a tool call cut in the middle of its input cannot run, and the worker exits on it, keeping nothing): the request is asked again once for the
pass with B's sampling, and a second cut stops the pass with its reason `reply_cut`. While it holds a reply, or the retry waits, the broker keeps
the worker's idle watchdog pulsed with a comment line (`: keepalive`) from a writer thread of its own; the chosen reply is written whole, once.
C12.11 (T-165): once the pass has been cut, every later request of its worker carries the retry's sampling too, chosen at its reservation.

A fourth refusal is the pass's own (SPEC-096 amendment (k)): a request whose conversation ends with `repeats` tool turns of the same
calls with the same results is refused as `repeat` before its reservation, books 0 and writes no `request` row. Amendment (l) widens it to a
periodic suffix of up to `repeat_periods` turns, `T(p) = max(repeats, repeat_cycles * p)` turns long.
Under (n), the first such hit instead goes through at B, shared across all callers. A write hit still stops immediately.

Three caps hold for every request of the pass, the lead's and every child's: the control's `requests` (1 to 4,000, a guard against a broken
counter), the control's `limit` (USD, above 0 and at most 1.00) reserved at the provider's price ceiling (`budget`), and 16 MiB for one
request (`size`; a memory bound of this process, not a limit on reading). Money and time are the bounds that matter (SPEC-096 Amendment (f)).

SPEC-096 amendment (m), T-127: an upstream 401, on every recipient (the OpenRouter pin included), is a refused key: written as a `denied` row
`key_refused` (`status` 401, `permanent` true, `cause`), latched, settled at 0, and every later request of the pass is refused by the latch before
its reservation. The broker also ends with its host: once `ready`, it reads its standard input to the end and stops serving then (`_watch_host`).

A refusal is permanent or for now (SPEC-095's C1). A permanent one (`requests`, `size`, or `budget` when the money already settled plus this
request's reservation passes the limit) is recorded as a `stop` event with its reason and a `denied` row with `permanent` true; the runner
stops the worker at once, and the broker answers every later request with that refusal (HTTP 400, the bare reason) without forwarding it. A
`budget` refusal caused only by requests still in flight is for now: HTTP 429, a `denied` row with `permanent` false, no `stop` event and no
latch, so that the Harness's own retry can succeed once the request in flight has settled (SPEC-096 part 7). Every such refusal
writes its own row (the host counts them and logs the first of a run). Every row is written under one lock (the budget's), in the order of the decisions, as one write.
"""

import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
import os
import re
import socket
from socketserver import ThreadingMixIn
import sys
import threading
import time
import uuid

MODEL = "deepseek/deepseek-v4.1-flash"
PROVIDER = {
    "order": ["wafer", "deepinfra"],
    "only": ["wafer", "deepinfra"],
    "allow_fallbacks": True,
    "max_price": {"prompt": 0.30, "completion": 1.20, "request": 0},
}
LIMIT_CEILING = 1.00
PASSES_REQUEST_MAX_BYTES = 16 * 1024 * 1024     # one request: a memory bound of this process (Enrich's R1, by name and value)
PASSES_MAX_REQUESTS = 4000                      # a pass's requests: a guard against a broken counter (Enrich's R2)
PASSES_MAX_MESSAGES = 2 * PASSES_MAX_REQUESTS + 2   # the messages of one request: a guard against a broken client (Enrich's, F11)
REQUESTS_CEILING = PASSES_MAX_REQUESTS
WRITE_TOOLS = ("write", "edit")                  # SPEC-104 C9.1: the calls that make a turn a write turn
WRITE_REPEAT_LIMIT = 3                           # the default of the control's `write_repeats`
POLL_TOOLS = ("job_output", "job_list")          # the Harness's job tools: a quiet job returns the same result each time, which is waiting (SPEC-096 amendment (k), k1)
MAX_BYTES = 384 * 1024                          # the control line `_bootstrap` reads; no longer the size of a request
MAX_OUTPUT = 16384
MAX_OUTPUT_CEILING = 32768                      # SPEC-104 C7.1: the largest reply a control line may ask for
STREAM_BYTES_PER_TOKEN = 256                    # SPEC-104 C7.4: `MAX_STREAM` is this many bytes for each output token of the cap (4 MiB at 16,384)
MAX_RESPONSE = 512 * 1024                       # kept for the pin only: the graph's broker has no reply that is not a stream (`MAX_STREAM` bounds it)
MAX_STREAM = 4 * 1024 * 1024                    # a streamed reply: 16,384 one-token events fit (Enrich's, F12)
MAX_ERROR_BODY = 16 * 1024
CONTEXT_REFUSAL = "context_length_exceeded"     # R6: what the pinned adapter maps to CONTEXT_WINDOW_EXCEEDED
CONTEXT_WORDS = ("context_length_exceeded", "context length", "context window", "context_length")
PROVIDERS = {"wafer", "deepinfra"}
MAX_IO_SECONDS = 45
# SPEC-327 B0: the wait for the next byte from a local recipient (loopback, `free`) once the connection is made, the same number as the
# pipeline's broker (a test compares them). Not a setting; connecting keeps MAX_IO_SECONDS.
LOCAL_WAIT_SECONDS = 285
LOCAL_PASS_CEILING_SECONDS = 1800
CLOUD_PASS_CEILING_SECONDS = 720
CUT_RETRY_TEMPERATURE = 100         # SPEC-104 C12.2: B's sampling (hundredths), for the one request that asks a cut reply again
CUT_RETRY_TOP_P = 95
CUT_RETRIES = 1                     # per pass: the first cut is asked again, the next one stops the pass
KEEPALIVE_SECONDS = 10              # SPEC-104 C12.1: the worker is written to at least this often while a reply is held (its idle watchdog is 45 s)
WAIT_STEP = 1.0                     # SPEC-104 C12.9: every wait of the retry is in steps of at most this
KEEPALIVE_LINE = b": keepalive\n\n"
BYTES_PER_TOKEN = 2
TEMPERATURE = 0
THINKING = "disabled"
THINKING_MIN = 1024
# SPEC-104 C7.1: the control line's `sampling`, each value its default's: temperature and top_p in hundredths, thinking's budget (None: off).
DEFAULT_SAMPLING = {"temperature": 0, "top_p": None, "thinking_budget": None, "max_output": MAX_OUTPUT}
QUOTA_CODES = ("insufficient_quota", "billing_hard_limit_reached", "credit_balance_exhausted")
SOCKET = "/broker/generation.sock"
USER_AGENT = "knowledge-os/1.0"
# SPEC-096 amendment (j), j3 (SPEC-099's E4): what the broker reads of a refusal from a recipient without the upstream pin.
ALLOWANCE_CAUSES = QUOTA_CODES
ALLOWANCE_RETRY_SECONDS = 30
SHORT_RETRY_AFTER = 60
CAUSES = frozenset(ALLOWANCE_CAUSES) | {"forbidden", "unauthorized", "invalid_api_key", "authentication_error",
                                      "rate_limit_exceeded", "rate_limit_error", "permission_error", "overloaded_error"}
PROVIDER_FORM = re.compile(r"[a-z][a-z0-9_]{0,29}")
STOP_REASONS = ("end_turn", "max_tokens", "stop_sequence", "tool_use", "pause_turn", "refusal", "model_context_window_exceeded")
TOOL_NAMES = ("read", "read_file", "bash", "grep", "glob", "write", "edit", "workflow", "subagent", "subagent_fork", "job_output", "job_list")
MODEL_FORM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
HOST_FORM = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
PATH_FORM = re.compile(r"/[!-~]{0,254}/messages")
SESSION_HEADER_FORM = re.compile(r"x-[a-z0-9-]{1,40}")
USAGE_SEGMENT = re.compile(r"[a-z_]{1,32}")
SESSION_FORM = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
LOOPBACK = ("127.0.0.1", "::1")
DOCKER_HOST_NAME = "host.docker.internal"   # the broker container's name for the Mac (Docker Desktop; `host-gateway` elsewhere)
# What `harness_route` answers for today's OpenRouter route: the default of the helpers, for a caller that gives no recipient.
OPENROUTER_RECIPIENT = {"provider": "openrouter", "scheme": "https", "host": "openrouter.ai", "port": 443,
                        "path": "/api/v1/messages", "model": MODEL, "upstream_pin": True, "session_header": None,
                        "settled_cost": ["cost"], "drawn_allowance": None}


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


LOCK = threading.RLock()                        # one lock for the budget and the log: a row is written in the order the decision was made


def _record(event, **fields):
    line = _json({"event": event, **fields}).decode()
    with LOCK:
        sys.stdout.write(line + "\n")              # one write, so that two threads never interleave a line
        sys.stdout.flush()


# One handler serves one logical generation at a time. A cut reserves
# again, whereas the allowance resend shares the original reservation.
_LOCAL = threading.local()


class _Generation:
    def __init__(self):
        self.request_id = str(uuid.uuid4())
        self.count = 0
        self.last = self.pending = None
        self.outcome, self.reason = "refused", "preflight"

    def emit(self, event, **fields):
        try:
            _record(event, request_id=self.request_id, **fields)
        except Exception:
            pass  # A missing observation must never cause a resend.

    def dispatch(self, call):
        lineage = dict(attempt_kind="retry", parent_attempt_id=self.last) if self.last else dict(attempt_kind="initial")
        self.last = call.attempt_id
        self.count += 1
        self.pending = call
        self.emit("provider_dispatched", attempt_id=self.last, request=call.request, **lineage)

    def finish(self, outcome, reason=None):
        self.outcome, self.reason = outcome, reason
        if self.pending is not None:
            call, self.pending = self.pending, None
            fields = {} if call.status is None else dict(http_status=call.status)
            if reason:
                fields["provider_reason"] = reason
            self.emit("provider_finished", attempt_id=self.last, request=call.request, provider_outcome=outcome, **fields)

    def close(self):
        if self.pending is not None:
            self.finish("unknown", "unknown")
        fields = dict(provider_reason=self.reason) if self.reason else dict(winner_id=self.last)
        self.emit("provider_closed", dispatch_count=self.count, provider_outcome=self.outcome, **fields)


def _at(usage, path):
    """The value at a dotted path under `usage` (the path's segments after `usage`), or None."""
    value = usage
    for segment in path:
        value = value.get(segment) if isinstance(value, dict) else None
    return None if isinstance(value, (dict, list)) else value


def _number(value):
    if type(value) in (int, float) and 0 <= value < 10 and math.isfinite(value):
        return float(value)
    return None


def _count(value):
    return value if type(value) is int and 0 <= value <= 2_000_000 else None


def _provider(value):
    return value.lower() if isinstance(value, str) and value.lower() in PROVIDERS else None


def _dash(value):
    return "-" if value is None else value


def _object(value):
    return value if isinstance(value, dict) else {}


def _cached(value):
    if isinstance(value, dict) and value.get("type") == "ephemeral":
        return {"cache_control": {"type": "ephemeral"}}
    return {}


def _content(value, tools, *, result=False, thinking=False):
    """`thinking` admits, in an assistant message only, the thinking blocks a reply carried (SPEC-104 C7.5), copied as they came."""
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        raise ValueError("content")
    blocks = []
    for block in value:
        row = _object(block)
        kind = row.get("type")
        if kind == "text" and isinstance(row.get("text"), str):
            selected = {"text": row["text"]}
        elif thinking and not result and kind == "thinking" and isinstance(row.get("thinking"), str) and isinstance(row.get("signature"), str):
            blocks.append({"type": kind, "thinking": row["thinking"], "signature": row["signature"]})
            continue
        elif thinking and not result and kind == "redacted_thinking" and isinstance(row.get("data"), str):
            blocks.append({"type": kind, "data": row["data"]})
            continue
        elif not result and kind == "tool_use" and isinstance(row.get("id"), str) and (
            isinstance(row.get("name"), str) and row["name"] in tools and isinstance(row.get("input"), dict)
        ):
            selected = {key: row[key] for key in ("id", "name", "input")}
        elif not result and kind == "tool_result" and isinstance(row.get("tool_use_id"), str):
            selected = {"tool_use_id": row["tool_use_id"], "content": _content(row.get("content", ""), tools, result=True)}
            if type(row.get("is_error")) is bool:
                selected["is_error"] = row["is_error"]
        else:
            raise ValueError("content")
        blocks.append({"type": kind, **selected, **_cached(row.get("cache_control"))})
    return blocks


def _sampling(value):
    """The control line's `sampling` checked against its bounds (SPEC-104 C7.1), as the dict `DEFAULT_SAMPLING` has; `RuntimeError("input")` when
    it is outside them. Absent is the defaults. A value given equal to its default is the default."""
    if value is None:
        return dict(DEFAULT_SAMPLING)
    if not isinstance(value, dict) or set(value) != set(DEFAULT_SAMPLING):
        raise RuntimeError("input")
    temperature, top_p, budget, cap = (value[name] for name in ("temperature", "top_p", "thinking_budget", "max_output"))
    if (type(temperature) is not int or not 0 <= temperature <= 200
            or (top_p is not None and (type(top_p) is not int or not 1 <= top_p <= 100))
            or type(cap) is not int or not 1 <= cap <= MAX_OUTPUT_CEILING
            or (budget is not None and (type(budget) is not int or not THINKING_MIN <= budget <= cap - 1))):
        raise RuntimeError("input")
    return {"temperature": temperature, "top_p": top_p, "thinking_budget": budget, "max_output": cap}


def _generation_request(body, recipient=None, sampling=None):
    """The request the broker forwards, rebuilt from what the worker sent, or `ValueError(reason)`. `sampling` is the control line's (SPEC-104 C7):
    at the defaults the body is the earlier one byte for byte."""
    sampling = sampling or DEFAULT_SAMPLING
    if not isinstance(body, dict):
        raise ValueError("shape")
    if body.get("model") not in (MODEL, "deepseek-flash"):
        raise ValueError("model")
    tools = body.get("tools", [])
    if not isinstance(tools, list) or len(tools) > 64:
        raise ValueError("hosted_tool")
    allowed_tools = {}
    for tool in tools:
        row = _object(tool)
        name = row.get("name")
        if (row.get("type") not in (None, "custom") or not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or name in allowed_tools
                or not isinstance(row.get("input_schema"), dict)):
            raise ValueError("hosted_tool")
        selected = {key: row[key] for key in ("name", "input_schema")}
        if isinstance(row.get("description"), str):
            selected["description"] = row["description"]
        allowed_tools[name] = {**selected, **_cached(row.get("cache_control"))}
    messages = body.get("messages")
    if not isinstance(messages, list) or not 0 < len(messages) <= PASSES_MAX_MESSAGES:
        raise ValueError("messages")
    selected_messages = []
    for message in messages:
        row = _object(message)
        if row.get("role") not in ("user", "assistant"):
            raise ValueError("messages")
        selected_messages.append({"role": row["role"], "content": _content(row.get("content"), allowed_tools,
                                                                           thinking=row["role"] == "assistant" and sampling["thinking_budget"] is not None)})
    output_tokens = body.get("max_tokens", MAX_OUTPUT)
    if type(output_tokens) is not int or output_tokens < 1:
        raise ValueError("shape")
    recipient = recipient or OPENROUTER_RECIPIENT
    filtered = {"model": recipient["model"]}
    if recipient["upstream_pin"]:          # OpenRouter's upstream table only where the route pins it (SPEC-096 amendment (j), j2)
        filtered["provider"] = PROVIDER
    cap = sampling["max_output"]
    max_tokens = min(MAX_OUTPUT, output_tokens) if cap == MAX_OUTPUT else cap      # a cap set apart from the default is the request's, whatever the worker asked
    if sampling["thinking_budget"] is not None:
        max_tokens = max(max_tokens, sampling["thinking_budget"] + 1)     # the `messages` protocol refuses a thinking budget that is not below `max_tokens`; the bounds keep it below the cap
    filtered.update({"messages": selected_messages,
                     "max_tokens": max_tokens,
                     "stream": True,
                     "thinking": {"type": "disabled"} if sampling["thinking_budget"] is None
                     else {"type": "enabled", "budget_tokens": sampling["thinking_budget"]},     # `disabled` is always sent when off: Go thinks when the key is absent
                     "temperature": TEMPERATURE if sampling["temperature"] == 0 else sampling["temperature"] / 100})
    if sampling["top_p"] is not None:
        filtered["top_p"] = sampling["top_p"] / 100
    if "system" in body:
        filtered["system"] = _content(body["system"], {}, result=True)
    if allowed_tools:
        filtered["tools"] = list(allowed_tools.values())
    if "tool_choice" in body:
        choice = _object(body["tool_choice"])
        kind = choice.get("type")
        if kind not in ("auto", "none", "any", "tool"):
            raise ValueError("hosted_tool")
        filtered["tool_choice"] = {"type": kind}
        if kind == "tool":
            name = choice.get("name")
            if not isinstance(name, str) or name not in allowed_tools:
                raise ValueError("hosted_tool")
            filtered["tool_choice"]["name"] = name
        if type(choice.get("disable_parallel_tool_use")) is bool:
            filtered["tool_choice"]["disable_parallel_tool_use"] = choice["disable_parallel_tool_use"]
    return filtered


def after_cut(sampling):
    """The sampling of a request sent after the pass's first cut, the retry's included (SPEC-104 C12.2, C12.11): B's temperature and top_p,
    the rest of the pass's own (thinking and its budget, the cap)."""
    return {**sampling, "temperature": CUT_RETRY_TEMPERATURE, "top_p": CUT_RETRY_TOP_P}


def retry_payload(payload):
    """The body of a cut request asked again (SPEC-104 C12.2), and of every later request of a pass already cut (C12.11): the same, byte for
    byte, but for B's `temperature` and `top_p`, which come right after each other (`top_p` is added when the first body has none, as
    `_generation_request` adds it)."""
    again = {}
    for key, value in payload.items():
        if key == "top_p":
            continue
        again[key] = value
        if key == "temperature":
            again[key] = CUT_RETRY_TEMPERATURE / 100
            again["top_p"] = CUT_RETRY_TOP_P / 100
    return again


def _turn_signature(assistant, user, jobs=False):
    """The signature of one tool turn, or `None` when the two messages are not one (SPEC-096 amendment (k), k1): an assistant message holding
    `tool_use` blocks, none of them a job tool, and the user message's `tool_result` blocks answering exactly those ids, each once. The
    signature is, in order, each call's name, input, result strings and `is_error`; ids, `cache_control` and `text` blocks are left out."""
    if assistant.get("role") != "assistant" or user.get("role") != "user":
        return None
    said, back = assistant.get("content"), user.get("content")
    if not isinstance(said, list) or not isinstance(back, list):
        return None
    uses = [block for block in said if block.get("type") == "tool_use"]
    results = [block for block in back if block.get("type") == "tool_result"]
    if not uses or (not jobs and any(block["name"] in POLL_TOOLS for block in uses)):
        return None
    ids = [block["id"] for block in uses]
    if len(set(ids)) != len(ids) or sorted(block["tool_use_id"] for block in results) != sorted(ids) or len(results) != len(ids):
        return None
    answers = {block["tool_use_id"]: block for block in results}
    calls = []
    for block in uses:
        answer = answers[block["id"]]
        content = answer.get("content", "")
        strings = [content] if isinstance(content, str) else [part.get("text") for part in content]
        calls.append([block["name"], block["input"], strings, answer.get("is_error", False)])
    return json.dumps(calls, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def last_turn(messages):
    """The log's facts of the conversation's last tool turn (SPEC-104 C1): `{"tool", "calls", "sig"}`, each only when it holds. `tool` is the
    first call's name and `calls` their number (the last assistant message's `tool_use` blocks, the user message after it); `sig` is the first
    8 hexadecimal digits of the SHA-256 of the turn's record, as an unsigned integer. The record is `_turn_signature`'s text with the job tools
    included, so `sig` says only whether two turns were the same: nothing of a call, result or name is kept. `{}` when the conversation does
    not end with a tool turn; no `sig` when the results do not answer exactly the turn's calls."""
    if len(messages) < 2 or messages[-2].get("role") != "assistant" or messages[-1].get("role") != "user":
        return {}
    said = messages[-2].get("content")
    uses = [block for block in said if block.get("type") == "tool_use"] if isinstance(said, list) else []
    if not uses or not isinstance(uses[0].get("name"), str):
        return {}
    name = uses[0]["name"]
    turn = {"tool": name if name in TOOL_NAMES else "other", "calls": len(uses)}
    record = _turn_signature(messages[-2], messages[-1], jobs=True)
    if record is not None:
        turn["sig"] = int(hashlib.sha256(record.encode()).hexdigest()[:8], 16)
    return turn


def threshold(period, repeats, cycles):
    """`T(p)`: the turns after which a cycle of `period` is refused (SPEC-096 amendment (l), l1)."""
    return max(repeats, cycles * period)


def repeat_run(messages, repeats, cycles=2, periods=1):
    """`(n, period, stop, tool, calls)` for the rebuilt `messages` (amendment (l), l1; with `periods` 1 it is (k)'s rule exactly).

    The turns `s_0`, `s_1`, ... are the signatures of the tool turns taken pair by pair from the end, without a gap, at most `M` of them
    (`M` the largest threshold). `L_p` is the longest suffix of period `p`: `min(m, p + c_p)`, `c_p` the run of `j` with `s_j == s_(j+p)`
    while `j + p < m`. The request is refused (`stop`) when `L_p >= T(p)` for some `p`; its `period` is then the smallest such `p`. Else
    `period` is the `p` with the largest `L_p - T(p)`, the smallest on a tie. `n` is that period's `L_p`; `(0, 0)` when `m` is 0."""
    limit = max(threshold(p, repeats, cycles) for p in range(1, periods + 1))
    turns = []
    for k in range(limit):
        if len(messages) < 2 * k + 2:
            break
        signature = _turn_signature(messages[-2 * k - 2], messages[-2 * k - 1])
        if signature is None:
            break
        turns.append(signature)
    m = len(turns)
    if not m:
        return 0, 0, False, "-", 0
    best = None
    for p in range(1, periods + 1):
        c = 0
        while c + p < m and turns[c] == turns[c + p]:
            c += 1
        length = min(m, p + c)
        gap = length - threshold(p, repeats, cycles)
        if gap >= 0:
            best = (length, p, True)
            break
        if best is None or gap > best[3]:
            best = (length, p, False, gap)
    uses = [block for block in messages[-2]["content"] if block.get("type") == "tool_use"]
    return best[0], best[1], best[2], uses[0]["name"], len(uses)


def write_repeat_run(messages, limit):
    """`(seen, stop, tool, calls)` for the rebuilt `messages` (SPEC-104 C9.1): over the whole conversation, how often each write turn's record
    occurs, consecutive or not. A write turn is a tool turn (as `_turn_signature` defines it) with a call of `write` or `edit`; its record is
    `_turn_signature`'s. `seen` is the largest count of one record; `stop` is true when one reaches `limit`, with `tool` the first call and `calls`
    the number of calls of the turn that reached it. Messages that are not a tool turn are skipped; a conversation is counted on its own, and
    turns the harness compacted out of the history are not seen, so both err toward not stopping."""
    counts = {}
    seen, found = 0, None
    for i in range(len(messages) - 1):
        assistant, user = messages[i], messages[i + 1]
        if assistant.get("role") != "assistant" or user.get("role") != "user":
            continue
        said = assistant.get("content")
        uses = [block for block in said if block.get("type") == "tool_use"] if isinstance(said, list) else []
        if not any(block.get("name") in WRITE_TOOLS for block in uses):
            continue
        record = _turn_signature(assistant, user)
        if record is None:
            continue
        counts[record] = counts.get(record, 0) + 1
        seen = max(seen, counts[record])
        if found is None and counts[record] >= limit:
            found = (uses[0]["name"], len(uses))
    return seen, found is not None, found[0] if found else "-", found[1] if found else 0


class Capped(Exception):
    """A cap refusal: `reason` is `requests`, `share` (Amendment (h)), `budget` or `size`. `permanent` is false only for a `budget` refusal caused by requests in flight."""

    def __init__(self, reason, permanent=True):
        super().__init__(reason)
        self.reason = reason
        self.permanent = permanent


class Budget:
    """The attempt's caps. A request is reserved at the provider's ceiling price until its real cost is known."""

    def __init__(self, limit, max_requests, share=None, free=False):    # the pass's own caps, always the control's: no default carries an older spec's caps
        self.free = free                        # a local recipient on loopback: reserved and settled at 0 (SPEC-064 seventh amendment)
        self.limit = limit                      # the caps' budget: settled spend and reservations are held under it
        self.max_requests = max_requests
        self.share = share                      # SPEC-096 Amendment (h): the pass's own share, held on settled spend only (the control always gives it)
        self.charged = 0.                   # settled spend and the reservations of requests in flight
        self.settled = 0.                   # settled spend only
        self.requests = 0
        self.stopped = None
        self.lock = LOCK
        self.closed = False
        self.sending = 0
        self.closing = threading.Event()

    def close_admission(self):
        # No new reservation. Fence POST writes (including a resend under an old
        # reservation), never response reads. A stalled write costs at most the host grace.
        with self.lock:
            self.closed = True
            self.closing.set()
            if not self.sending:
                _record("closed")

    @staticmethod
    def upper_for(size, max_tokens):
        return (((size + 4096) / BYTES_PER_TOKEN) * .30 + max_tokens * 1.20) / 1_000_000

    def check(self, size):
        """Whether a request of `size` bytes can never be reserved, at its least price (one output token): a permanent `Capped`, else `None`. It
        reserves, writes and counts nothing, and a for-now answer is left to the rebuilt request after the body is read (a refusal before
        the body is read would reach a worker still sending as a reset, not as the 429)."""
        return self.reserve(size, 1, commit=False)

    def admits(self, size, max_tokens):
        """SPEC-104 C12.2: whether a request of `size` bytes and `max_tokens` could be reserved, without reserving, writing or counting: `now`
        (it fits), `wait` (it fits once the requests in flight have settled) or `never` (a latch is set, or `requests`, `share` or the money
        settled plus its reservation refuses it for good)."""
        upper = 0. if self.free else self.upper_for(size, max_tokens)
        with self.lock:
            if (self.stopped or self.requests >= self.max_requests or (self.share is not None and self.settled >= self.share)
                    or self.settled + upper > self.limit):
                return "never"
            return "wait" if self.charged + upper > self.limit else "now"

    def reserve(self, size, max_tokens, row=None, commit=True, *, deadline=None):
        """Reserves, or raises `Capped`. The `request` row (with the fields of `row`) is written under the lock, so that the rows of the
        log come in the order of the decisions."""
        upper = 0. if self.free else self.upper_for(size, max_tokens)
        with self.lock:
            if self.closed:
                raise ConnectionAbortedError
            if self.stopped:
                raise Capped(self.stopped)
            if self.requests >= self.max_requests:
                self.stopped = "requests"
                raise Capped("requests")
            if self.share is not None and self.settled >= self.share:   # permanent: the pass has really spent its share (Amendment (h))
                self.stopped = "share"
                raise Capped("share")
            if self.settled + upper > self.limit:           # permanent: even with nothing in flight this request does not fit
                self.stopped = "budget"
                raise Capped("budget")
            if self.charged + upper > self.limit:           # for now: it would fit once the requests in flight have settled
                if not commit:
                    return None
                _record("denied", reason="budget", status=429, permanent=False)        # every one: the host counts them and logs the first of a run
                raise Capped("budget", permanent=False)
            if not commit:
                return None
            if deadline is not None:
                _remaining(deadline)   # parsing, rebuilding and waiting for the lock take pass time
            self.requests += 1
            self.charged += upper
            _record("request", request=self.requests, charged_upper_usd=upper, **(row or {}))
            return self.requests, upper

    def stop(self, reason):
        with self.lock:
            if not self.stopped:
                self.stopped = reason
            return self.stopped

    def settle(self, upper, cost):
        amount = upper if cost is None else cost            # a request with no known cost stays committed at its reservation
        with self.lock:
            self.settled += amount
            self.charged += amount - upper


class DeadlineExpired(RuntimeError):
    pass


class UpstreamSilent(TimeoutError):
    """A local recipient let its wait pass without a byte, after the connection was made (SPEC-327 B0)."""


def _remaining(deadline, limit=None):
    amount = deadline - time.monotonic()
    if amount <= 0:
        raise DeadlineExpired("timeout")
    return min(MAX_IO_SECONDS if limit is None else limit, amount)


def _silent(deadline):
    """Whether a timeout of a local wait was the model's silence: the wait passed in full. Near the end of a pass the wait is shortened to the time
    left, and running out of that is the pass's own end, never a latched `upstream_silent`."""
    return deadline - time.monotonic() > 1.0


def _arm(connection, deadline):
    """Give the connected socket of a local recipient the long wait, never past the end of the pass."""
    try:
        connection.sock.settimeout(_remaining(deadline, LOCAL_WAIT_SECONDS))
    except AttributeError:
        pass


def _request(call):
    recipient, deadline = call.recipient, call.deadline
    session, key, raw = call.session, call.key, call.raw
    cls = http.client.HTTPSConnection if recipient["scheme"] == "https" else http.client.HTTPConnection
    # The broker runs in its own container: a local model on this Mac's loopback is reached through Docker's name for the
    # host (SPEC-064 seventh amendment); the container's own 127.0.0.1 is not the Mac's.
    host = DOCKER_HOST_NAME if recipient.get("free") else recipient["host"]
    connection = cls(host, recipient["port"], timeout=_remaining(deadline))
    local = False
    headers = {
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
        "anthropic-version": "2023-06-01",
        "User-Agent": USER_AGENT,
    }
    if recipient["session_header"] and session is not None:
        headers[recipient["session_header"]] = session
    try:
        # A slow handshake must not turn an old reservation into a POST
        # after the host closed admission. Count writes, never response reads.
        if call.budget.closed:
            call.skipped = True
            raise ConnectionAbortedError
        try:
            connection.connect()
        except OSError:
            # DNS, TCP and TLS all precede the POST. Its write and response
            # deliberately stay outside this handler: either can hide a charge.
            call.skipped = True
            _remaining(deadline)
            raise
        with LOCK:
            if call.budget.closed:
                call.skipped = True
                raise ConnectionAbortedError
            call.budget.sending += 1
        local = recipient.get("free") is True
        try:
            _remaining(deadline)
            if local:
                _arm(connection, deadline)
            if (trace := getattr(call, "trace", None)) is not None:
                trace.dispatch(call)
            connection.request("POST", recipient["path"], raw, headers)
        finally:
            with LOCK:
                call.budget.sending -= 1
                if call.budget.closed and not call.budget.sending:
                    _record("closed")
        return connection, connection.getresponse()
    except BaseException as error:
        connection.close()
        if local and isinstance(error, TimeoutError) and not isinstance(error, UpstreamSilent) and not call.skipped and _silent(deadline):
            raise UpstreamSilent from None
        raise


def _quota(body):
    try:
        error = json.loads(body)["error"]
        return error.get("code") in QUOTA_CODES or error.get("type") in QUOTA_CODES
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def _cause(body):
    """The error body's `code` (a string), else its `type`, lower-cased and kept when it is an allowed code, else `-`; never the message."""
    try:
        error = json.loads(body)["error"]
        value = error.get("code") if isinstance(error.get("code"), str) else error.get("type")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return "-"
    value = value.lower() if isinstance(value, str) else ""
    return value if value in CAUSES else "-"


def _retry_after(response):
    """The `Retry-After` header as an integer number of seconds, or None when it is absent or not a plain integer."""
    value = (response.getheader("Retry-After") or "").strip()
    return int(value) if re.fullmatch(r"[0-9]{1,9}", value) else None


def _context_refusal(body):
    """R6: whether a provider's HTTP 400 body names the context length (its error code, type or message). Never raises."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return False
    error = data.get("error") if isinstance(data, dict) else None
    texts = []
    for holder in (error, data):
        if isinstance(holder, dict):
            texts += [holder.get("code"), holder.get("type"), holder.get("message")]
    return any(isinstance(text, str) and any(word in text.lower() for word in CONTEXT_WORDS) for text in texts)


class _ToolSyntax:
    """Observe one Messages tool block at a time without assembling or saving arguments.

    The two standalone brokers ship separately. Keep this grammar in sync via
    test_harness_tool_stream. The limits apply to observation only, never delivery.
    """
    MAX_CHARS = 256 * 1024
    MAX_DEPTH = 64
    # Streaming JSON numbers. Symbols 0 and 1 denote zero and any nonzero digit.
    NUMBERS = {
        "minus": {"0": "zero", "1": "integer"},
        "zero": {".": "dot", "e": "exponent"},
        "integer": {"0": "integer", "1": "integer", ".": "dot", "e": "exponent"},
        "dot": {"0": "fraction", "1": "fraction"},
        "fraction": {"0": "fraction", "1": "fraction", "e": "exponent"},
        "exponent": {"+": "sign", "-": "sign", "0": "digits", "1": "digits"},
        "sign": {"0": "digits", "1": "digits"},
        "digits": {"0": "digits", "1": "digits"},
    }

    def __init__(self):
        self.index = self.state = None
        self.stack = []
        self.remaining = self.MAX_CHARS
        self.escaped = self.invalid = self.limited = False
        self.hex_left = 0
        self.literal = ""

    def observe(self, event):
        if self.invalid or self.limited:
            return
        kind = event.get("type")
        index = event.get("index")
        if kind in ("content_block_start", "content_block_stop", "message_stop"):
            # Some streams end the final block directly with message_stop.
            if self.index is not None and kind == "content_block_stop" and (type(index) is not int or index != self.index):
                self.invalid = True
            if self.state not in (None, "done"):
                self.invalid = True
            self.index = self.state = None
            if kind == "content_block_start" and _object(event.get("content_block")).get("type") == "tool_use":
                if type(index) is int and 0 <= index <= 0x7fffffff:
                    self.index = index
                else:
                    self.invalid = True
        elif kind == "content_block_delta":
            delta = _object(event.get("delta"))
            if delta.get("type") != "input_json_delta":
                self.invalid = self.index is not None
                return
            part = delta.get("partial_json")
            if type(index) is not int or index != self.index or not isinstance(part, str):
                self.invalid = True
                return
            self.remaining -= len(part)
            if self.remaining < 0:
                self.limited = True
                return
            if self.state is None:
                self.state = "root"
            for char in part:
                if not self._step(char):
                    self.invalid = not self.limited
                    return

    def _step(self, char):
        state = self.state
        if state in ("key_string", "string"):
            if self.hex_left:
                self.hex_left -= 1
                return char in "0123456789abcdefABCDEF"
            if self.escaped:
                self.escaped = False
                self.hex_left = 4 if char == "u" else 0
                return char in '"\\/bfnrtu'
            if char == '"':
                self.state = "colon" if state == "key_string" else "after"
            self.escaped = char == "\\"
            return char >= " "
        if self.literal:
            if char != self.literal[0]:
                return False
            self.literal = self.literal[1:]
            return True
        if state in self.NUMBERS:
            symbol = "1" if "1" <= char <= "9" else "e" if char == "E" else char
            transition = self.NUMBERS[state].get(symbol)
            if transition:
                self.state = transition
                return True
            if state not in ("integer", "zero", "fraction", "digits"):
                return False
            state = self.state = "after"
        if char in " \t\n\r":
            return True
        if char in "}]" and state in ("after", "first_key", "first_value"):
            if not self.stack or self.stack.pop() != char:
                return False
            self.state = "after" if self.stack else "done"
        elif state == "after" and char == ",":
            self.state = "key" if self.stack[-1] == "}" else "value"
        elif state in ("key", "first_key") and char == '"':
            self.state = "key_string"
        elif state == "colon" and char == ":":
            self.state = "value"
        elif state in ("root", "value", "first_value"):
            if state == "root" and char != "{":
                return False
            if char in "{[":
                if len(self.stack) >= self.MAX_DEPTH:
                    self.limited = True
                    return False
                self.stack.append("}" if char == "{" else "]")
                self.state = "first_key" if char == "{" else "first_value"
            elif char == '"':
                self.state = "string"
            elif char in "tfn":
                self.literal = {"t": "rue", "f": "alse", "n": "ull"}[char]
                self.state = "after"
            elif char == "-" or "0" <= char <= "9":
                self.state = "minus" if char == "-" else "zero" if char == "0" else "integer"
            else:
                return False
        else:
            return False
        return True


class Call:
    """Records only allowlisted response attributes and bounded counters; never a body."""

    def __init__(self, key, payload, budget, deadline, recipient=None, session=None, repeats=0, period=0, turn=None, sampling=None, asked=None,
                 retry_of=None):
        self.trace = getattr(_LOCAL, "trace", None)
        self.attempt_id = None
        self.stream_invalid = False
        self.tool_syntax = _ToolSyntax()
        self.identity = {"request_id": self.trace.request_id} if self.trace else {}
        self.key = key
        self.payload = payload       # the rebuilt request: a retry's body is made from it (SPEC-104 C12.2)
        self.recipient = recipient or OPENROUTER_RECIPIENT
        self.session = session
        self.skipped = False       # a latch set by another request ended this one before anything was sent: it settles at 0
        self.signalled = False     # this request's first exhaustion signal was seen and its one resend sent
        self.deadline = deadline
        self.budget = budget
        self.raw = _json(payload)
        if len(self.raw) > PASSES_REQUEST_MAX_BYTES:
            raise Capped("size")
        self.request, self.upper = budget.reserve(len(self.raw), payload["max_tokens"], {
            **self.identity, "request_bytes": len(self.raw), "temperature": (sampling or DEFAULT_SAMPLING)["temperature"], "thinking": payload["thinking"]["type"],
            "top_p": _dash((sampling or DEFAULT_SAMPLING)["top_p"]), "thinking_budget": _dash((sampling or DEFAULT_SAMPLING)["thinking_budget"]),
            "max_output": payload["max_tokens"], "asked": asked if asked is not None else payload["max_tokens"],     # SPEC-104 C7.7
            "repeats": repeats, "period": period, "retry_of": _dash(retry_of), **(turn or {})}, deadline=deadline)
        self.finished = False      # `finish` runs once: the cut request's before its retry is reserved, not again at the handler's end
        self.withheld = "-"        # SPEC-104 C12.5: `retry` (cut, withheld, asked again) or `stop` (cut, withheld, the pass stopped)
        self.delivered = "-"       # `ok` or `closed` once the reply or the `error` event was written to the worker; `-` when nothing was to be written
        self.held = None           # seconds from the upstream's 200 to the end of its stream
        self.status = None
        self.provider = None
        self.usage = {}
        self.figure = None        # the number at the recipient's `settled_cost` path, the last seen
        self.allowance = None     # the number at its `drawn_allowance` path, the last seen
        self.complete = False
        self.quota = False
        self.stop_reason = None   # SPEC-104 C6: how the reply ended and what blocks it opened; types and one tool name, never a content
        self.blocks = {"text": 0, "thinking": 0, "tool_use": 0}
        self.first_tool = None
        self.reasoning = None     # SPEC-104 C7.4: the integer at `usage.opencode.tokens.reasoning`, the last seen

    def shape(self, event):
        """Reads, from a stream event the broker already relays, the reply's stop reason and the types of its blocks (and the first tool's name).
        Nothing of a block's text, thinking or input is read."""
        kind = event.get("type")
        if kind == "error":
            self.stream_invalid = True
        if kind == "content_block_start":
            block = _object(event.get("content_block"))
            name = {"text": "text", "thinking": "thinking", "redacted_thinking": "thinking", "tool_use": "tool_use"}.get(block.get("type"))
            if name is not None:
                self.blocks[name] += 1
                tool = block.get("name")
                if name == "tool_use" and not isinstance(block.get("input"), dict):
                    self.stream_invalid = True
                if name == "tool_use" and self.first_tool is None:
                    self.first_tool = tool if tool in TOOL_NAMES else "other"
        elif kind == "message_delta":
            reason = _object(event.get("delta")).get("stop_reason")
            if reason is not None:
                self.stop_reason = reason if reason in STOP_REASONS else "other"

    def open(self):
        # A resend shares the reservation, not the first response's 429.
        # Until this attempt receives a status its charge is unknown.
        self.status = None
        self.attempt_id = str(uuid.uuid4())
        try:
            connection, response = _request(self)
        except DeadlineExpired:
            # Both deadline checks in _request precede the POST. A timeout after
            # the write is different: the upstream may already have charged it.
            self.skipped = True
            raise
        self.status = response.status
        self.connection = connection
        if self.trace and self.status != 200:
            self.trace.finish("refused" if 400 <= self.status < 500 else "failed", "http_status")
        return connection, response

    def observe(self, value):
        row = _object(value)
        try:
            self.tool_syntax.observe(row)
        except Exception:
            self.tool_syntax.limited = True  # A diagnostic failure cannot break a worker stream.
        for holder in (row, _object(row.get("message"))):
            claimed = holder.get("provider")
            if claimed is not None and self.recipient["upstream_pin"]:   # the upstream is judged only where the route pins it
                provider = _provider(claimed)
                if provider is None or self.provider not in (None, provider):
                    raise RuntimeError("provider")
                self.provider = provider
            usage = _object(holder.get("usage"))
            self.usage.update({key: amount for key, amount in usage.items()
                               if key in ("input_tokens", "output_tokens", "cost") and amount is not None})
            found = _at(usage, ["opencode", "tokens", "reasoning"])      # the one usage path read by name (the models file has no field for it)
            if found is not None:
                self.reasoning = found
            for name, path in (("figure", self.recipient["settled_cost"]), ("allowance", self.recipient["drawn_allowance"])):
                found = None if path is None else _at(usage, path)
                if found is not None:
                    setattr(self, name, found)

    def settled_cost(self):
        """The request's spend: the number at the recipient's `settled_cost` path of the last `usage`, never `usage.cost` when another field
        is declared. A declared figure of 0 while output tokens were produced is unknown, never free. None when unknown."""
        if not self.complete:
            return None
        if self.recipient.get("free"):
            return 0.     # a local model on loopback costs nothing; it reports no cost
        cost = _number(self.figure)
        if cost == 0 and self.recipient["settled_cost"] != ["cost"] and (_count(self.usage.get("output_tokens")) or 0) > 0:
            return None
        return cost

    def finish(self):
        if self.finished:
            return
        self.finished = True
        cost = self.settled_cost()
        # Without the upstream pin, a request answered with a status other than 200 before any body settles at 0 (SPEC-099, E3).
        # A 401 settles at 0 on every recipient, the pinned one included (SPEC-096 amendment (m), m1.1): the provider refused the key and did no work.
        if self.skipped or self.status == 401 or (not self.recipient["upstream_pin"] and self.status is not None and self.status != 200):
            cost = 0.
        self.budget.settle(self.upper, cost)
        _record("outcome", request=self.request, **self.identity, status=self.status, provider=self.provider, cost_usd=cost,
                **({"skipped": True} if self.skipped else {}),
                allowance_usd=_number(self.allowance),
                charged_upper_usd=(self.upper if cost is None else cost), reserved_usd=self.upper,
                input_tokens=_count(self.usage.get("input_tokens")), output_tokens=_count(self.usage.get("output_tokens")),
                quota=self.quota, finish=self.stop_reason or "-", text_blocks=self.blocks["text"], thinking_blocks=self.blocks["thinking"],
                tool_blocks=self.blocks["tool_use"], tool=self.first_tool or "-", reasoning_tokens=_dash(_count(self.reasoning)),
                withheld=self.withheld, delivered=self.delivered, held_seconds=_dash(self.held))


def _event_of(status, reason, kind):
    """The in-stream `error` event (type, message) that stands for an HTTP answer once the worker has its 200 (SPEC-104 C12.2's table): the type
    is what the pinned dsh reads its code from, and whether it retries."""
    if status == 401:
        return "authentication_error", "key_refused"          # AUTH, not retried: the key was refused (SPEC-096 amendment (m), m1.1)
    if status == 403:
        return "permission_error", "upstream"                 # AUTH, not retried
    if status == 402:
        return "invalid_request_error", "insufficient_quota"   # QUOTA, not retried
    if status == 429:
        return "rate_limit_error", reason                     # RATE_LIMIT, retried
    if status == 408:
        return "invalid_request_error", reason                 # `timeout`: not retried
    if status >= 500:
        return "api_error", "upstream"                        # SERVER, retried
    return kind, reason                                        # a cap's 400 (`invalid_request_error`), R6's context refusal


class Wire:
    """The worker's side of one request from its 200 on (SPEC-104 C12.1). Every write to the worker takes the one lock, so a comment line never
    falls inside a line of the reply or of the `error` event. A writer thread of its own writes `: keepalive` at least every `KEEPALIVE_SECONDS`
    since the last write, whatever the broker is blocked on (the upstream's read, the retry's reservation or status); `stop` ends and joins it
    before the reply or the event is written. A write that fails sets `closed` (the worker's socket is gone) and ends the writer."""

    def __init__(self, handler):
        self.handler = handler
        self.lock = threading.Lock()
        self.closed = False
        self.last = time.monotonic()
        self.done = threading.Event()
        self.thread = None

    def open(self):
        """The 200 and its headers, then the writer. False when the worker's socket is gone."""
        with self.lock:
            try:
                self.handler.send_response(200)
                self.handler.send_header("Content-Type", "text/event-stream")
                self.handler.end_headers()
            except OSError:
                self.closed = True
                return False
            self.last = time.monotonic()
        self.thread = threading.Thread(target=self._keep, daemon=True)
        self.thread.start()
        return True

    def write(self, data):
        with self.lock:
            if self.closed:
                return False
            try:
                self.handler.wfile.write(data)
                self.handler.wfile.flush()
            except OSError:
                self.closed = True
                return False
            self.last = time.monotonic()
            return True

    def _keep(self):
        while True:
            step = min(1.0, KEEPALIVE_SECONDS / 4)
            if self.done.wait(step):
                return
            if time.monotonic() - self.last >= KEEPALIVE_SECONDS - step and not self.write(KEEPALIVE_LINE):
                return

    def stop(self):
        self.done.set()
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join()


class Handler(BaseHTTPRequestHandler):
    wire = None        # the worker's side once a 200 was sent: from then on an answer is an in-stream `error` event
    current = None     # the request being served (the retry once it is made)

    def log_message(self, *args):
        pass

    def _error_event(self, kind, message):
        """SPEC-104 C12.2: the answer to the worker once its 200 is sent, one `error` event, after which the stream ends."""
        self.wire.stop()
        ok = self.wire.write(b"event: error\ndata: " + _json({"type": "error", "error": {"type": kind, "message": message}}) + b"\n\n")
        if self.current is not None and not self.current.finished:
            self.current.delivered = "ok" if ok else "closed"

    def _reply(self, status, reason, record=True, kind="api_error", retry_after=None):
        if getattr(self, "trace", None) and not self.trace.count:
            if reason in ("budget", "requests", "share", "repeat", "size", "key_refused", "provider_refused", "provider_allowance"):
                self.trace.finish("refused", reason)
            elif reason == "timeout":
                self.trace.finish("timeout", "timeout")
        if record:
            _record("denied", reason=reason, status=status)
        if self.wire is not None:
            return self._error_event(*_event_of(status, reason, kind))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if retry_after is not None:
            self.send_header("Retry-After", str(retry_after))
        self.end_headers()
        self.wfile.write(_json({"type": "error", "error": {"type": kind, "message": reason}}))

    def _stop(self, reason, **facts):
        # Record the decision under LOCK. The socket write always runs outside it.
        with LOCK:
            stopped = self.server.budget.stop(reason)
            if not self.server.announced:
                self.server.announced = True
                if "tool" in facts and facts["tool"] not in TOOL_NAMES:
                    facts["tool"] = "other"
                _record("stop", reason=stopped, **(facts if stopped == reason else {}))
            _record("denied", reason=stopped, status=400, permanent=True)
            return stopped

    def _capped(self, reason, permanent=True, **facts):
        if permanent:
            return self._reply(400, self._stop(reason, **facts), record=False, kind="invalid_request_error")
        return self._reply(429, reason, record=False)             # its denied row was written under the budget's lock

    def do_POST(self):
        trace = self.trace = _LOCAL.trace = _Generation()
        try:
            trace.emit("provider_requested")
            return self._generate()
        finally:
            del _LOCAL.trace
            trace.close()

    def _generate(self):
        if self.server.budget.closed:
            return
        if self.path != "/v1/messages":
            return self._reply(404, "path")
        if self.server.budget.stopped:
            return self._capped(self.server.budget.stopped)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get("Transfer-Encoding") or size <= 0:
                return self._reply(400, "size")
            if size > PASSES_REQUEST_MAX_BYTES:
                return self._capped("size")
            self.server.budget.check(size)             # money first: a body that no price could cover is not read (the rebuilt request is checked again)
            self.connection.settimeout(min(5, _remaining(self.server.deadline)))
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self._reply(400, "size")
            asking = json.loads(raw)
            payload = _generation_request(asking, self.server.recipient, self.server.sampling)
            if self.server.latched() is not None:
                return self._latched()                  # before the reservation: no `request` row and no charge
            repeats = period = 0
            cycle = False
            if self.server.repeats is not None:
                repeats, period, cycle, tool, calls = repeat_run(payload["messages"], self.server.repeats, self.server.cycles, self.server.periods)
            seen, write, write_tool, write_calls = write_repeat_run(payload["messages"], self.server.write_repeats)
            turn = {**last_turn(payload["messages"]), "write_repeats_seen": seen}
            asked = asking.get("max_tokens", MAX_OUTPUT)
            with LOCK:  # (n): one pass-wide chance, spent only on a successful reservation
                if self.server.budget.closed:
                    return
                stopped = None
                if cycle and self.server.used_chance:
                    stopped = self._stop("repeat", repeats=repeats, period=period, tool=tool, calls=calls)
                elif write and self.server.repeats is not None:
                    stopped = self._stop("repeat", kind="write", repeats=seen, tool=write_tool, calls=write_calls)
                else:
                    sampling = self.server.sampling
                    if cycle or self.server.used_chance or self.server.cuts:
                        payload, sampling = retry_payload(payload), after_cut(sampling)
                    call = Call(self.server.key, payload, self.server.budget, self.server.deadline, self.server.recipient,
                                self.server.session, repeats, period, turn, sampling, asked)
                    if cycle:
                        self.server.used_chance = True
            if stopped:
                return self._reply(400, stopped, record=False, kind="invalid_request_error")
        except Capped as cap:
            return self._capped(cap.reason, cap.permanent)
        except (ValueError, TypeError, RecursionError) as error:
            reason = str(error)
            return self._reply(403, reason if reason in {
                "content", "hosted_tool", "messages", "model", "shape", "size",
            } else "shape")
        except RuntimeError as error:
            return self._reply(408, "timeout" if str(error) == "timeout" else "shape")
        except OSError:
            return
        self._forward(call, {"repeats": repeats, "period": period, "turn": turn, "asked": asked})

    def _forward(self, call, again):
        """The request upstream and the answer to the worker (SPEC-104 C12.1 to C12.3). The upstream's status comes first and is answered as
        before; at its 200 the worker gets the 200 and its headers and is kept awake while the reply is held; a reply that ended `max_tokens` is
        withheld (`_cut`); any other is written whole."""
        calls = [call]
        connection = None
        try:
            while True:
                call = self.current = calls[-1]
                if self.server.latched() is not None:       # another request may have latched while this one was reserving
                    call.skipped = True
                    return self._latched()
                connection, response = call.open()
                while response.status in (403, 429) and not call.recipient["upstream_pin"]:
                    # Without the upstream pin a 403 and a 429 are told apart (SPEC-096 amendment (j), j3; SPEC-099's E4). The resend of a first
                    # exhaustion signal goes under the same reservation, and the answer to it is read the same way.
                    if not self._refusal(call, response):
                        return
                    connection.close()
                    if self.server.latched() is not None:   # the wait was long: a request of another thread may have latched meanwhile
                        call.skipped = True
                        return self._latched()
                    connection, response = call.open()
                with response:
                    if response.status == 401:
                        # SPEC-096 amendment (m), m1.1: the provider did not accept the key, on every recipient. It is latched like a 403: no later
                        # request of the pass is forwarded and the worker is told the cause instead of `upstream`. The request settles at 0.
                        cause = _cause(response.read(MAX_ERROR_BODY))
                        self.server.latch_once((401, "key_refused", cause))
                        _record("denied", reason="key_refused", status=401, permanent=True, cause=cause)
                        return self._reply(401, "key_refused", record=False, kind="authentication_error")
                    if response.status != 200:
                        body = response.read(MAX_ERROR_BODY)        # read once, for the quota check and R6
                        if response.status == 400 and _context_refusal(body):
                            # R6: the provider says the conversation is too long. The pinned adapter reads a 400 whose message holds
                            # `context_length_exceeded` as CONTEXT_WINDOW_EXCEEDED and compacts; the bare `upstream` it could not read.
                            _record("denied", reason="context_length", status=400)     # no `permanent` field: it latches nothing
                            return self._reply(400, CONTEXT_REFUSAL, record=False, kind="invalid_request_error")
                        call.quota = response.status == 402 or (response.status == 429 and _quota(body))
                        status = 402 if call.quota else (403 if response.status == 403 else 502)
                        return self._reply(status, "upstream", record=False)
                    if self.wire is None:                     # SPEC-104 C12.1: the 200 and its headers now, then nothing of the reply until it is known
                        self.wire = Wire(self)
                        self.wire.open()
                    began = time.monotonic()
                    lines, failure = self._hold(response, call)
                    call.held = round(time.monotonic() - began, 1)
                    if isinstance(failure, (DeadlineExpired, TimeoutError)):
                        self.trace.finish("timeout", "timeout")
                    elif failure is not None or call.stream_invalid:
                        self.trace.finish("failed", "stream_invalid")
                    elif not call.complete or call.stop_reason in ("max_tokens", "model_context_window_exceeded"):
                        self.trace.finish("cut", "stream_cut")
                    elif call.stop_reason == "refusal":
                        self.trace.finish("refused", "provider_refused")
                    elif call.tool_syntax.invalid:
                        self.trace.finish("failed", "stream_invalid")
                    elif call.tool_syntax.limited:
                        self.trace.finish("unknown", "unknown")
                    else:
                        self.trace.finish("ok")
                connection.close()
                connection = None
                if call.stop_reason != "max_tokens":        # C12.1: a reply that ended `max_tokens` is never written, a broken stream too
                    return self._deliver(call, lines, failure)
                lines = None                                # the cut reply's lines are not kept through the retry's hold
                if failure is not None and str(failure) == "provider":
                    # a reply from a provider the pin denies is not asked again: today's rule for a denied provider is no second try. The reply
                    # stays withheld, the breach is logged as it always was, and the worker reads an upstream failure (C12.1).
                    _record("denied", reason="provider", status=502)
                    call.withheld = "denied_provider"
                    return self._reply(502, "upstream", record=False)
                retry = self._cut(call, again)
                if retry is None:
                    return
                calls.append(retry)
        except DeadlineExpired:
            self.trace.finish("timeout", "timeout")
            return self._reply(408, "timeout", record=False)
        except UpstreamSilent:
            # SPEC-327 B0: the first silent request ends the pass. It is latched like a refusal: no later request is forwarded.
            self.server.latch_once((504, "upstream_silent", "-"))
            self.trace.finish("timeout", "timeout")
            _record("denied", reason="upstream_silent", status=504, permanent=True)
            return self._reply(504, "upstream_silent", record=False)
        except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
            if isinstance(error, TimeoutError):
                self.trace.finish("timeout", "timeout")
            else:
                self.trace.finish("failed", "transport")
            return self._reply(502, "upstream", record=False)
        finally:
            if connection is not None:
                connection.close()
            if self.wire is not None:
                self.wire.stop()
            for each in calls:
                each.finish()

    def _deliver(self, call, lines, failure):
        """The held reply, written whole to the worker, its own lines in their order. A stream that broke or passed its bound is written up to where
        it ended and the connection closed, with its `denied` row, as before (F12)."""
        wire = self.wire
        wire.stop()
        ok = not wire.closed
        for line in lines:
            ok = wire.write(line)
            if not ok:
                break
        call.delivered = "ok" if ok else "closed"
        if not ok:
            self.trace.finish("cancelled", "worker_closed")
        if isinstance(failure, UpstreamSilent):
            self.server.latch_once((504, "upstream_silent", "-"))
            _record("denied", reason="upstream_silent", status=504, permanent=True)
        elif failure is not None:
            if str(failure) == "provider":
                _record("denied", reason="provider", status=502)
            # a stream past MAX_STREAM has its own reason, so that the log tells it from a broken stream (F12)
            _record("denied", reason="response_size" if str(failure) == "response_size" else "upstream_stream", status=502)

    def _gone(self):
        """Whether the worker's connection is gone, found by writing one comment line (a unix socket's write to a closed peer fails at once), not
        by waiting for the writer thread's next write (SPEC-104 C12.2)."""
        return self.wire.closed or not self.wire.write(KEEPALIVE_LINE)

    def _cut(self, call, again):
        """A reply that ended `max_tokens` is never written to the worker (SPEC-104 C12.2, C12.3). The cut request is finished first (settled
        by its own cost, its `outcome` row written, once). The pass's first cut is asked again: the retry's call, or None when the worker was
        answered instead (an `error` event). A cut when the pass has already asked once stops it with `reply_cut`."""
        server = self.server
        with LOCK:
            if server.budget.closed:
                call.withheld = "stop"
                return None
            server.cuts += 1
            cuts = server.cuts
        if cuts > CUT_RETRIES:
            call.withheld = "stop"
            with LOCK:
                stopped = server.budget.stop("reply_cut")
            self._error_event("invalid_request_error", stopped)
            call.finish()                                        # the `outcome` row, then the pass's one `stop` row
            with LOCK:
                if not server.announced:
                    server.announced = True
                    _record("stop", reason=stopped, **({"request": call.request, "cuts": cuts} if stopped == "reply_cut" else {}))
            return None
        call.withheld = "retry"
        if self._gone():                                         # the worker's connection is gone: a retry would pay for a reply nobody reads
            call.delivered = "closed"
            call.finish()
            return None
        call.finish()
        payload = retry_payload(call.payload)
        size, max_tokens = len(_json(payload)), payload["max_tokens"]
        try:
            while True:                    # the worker is kept awake by the writer thread; every wait is a step of at most `WAIT_STEP`
                if server.budget.closed:
                    return None
                if server.latched() is not None:
                    self._latched()
                    return None
                if server.budget.admits(size, max_tokens) != "wait":
                    break
                left = server.deadline - time.monotonic()
                if left <= 0:
                    self._reply(408, "timeout", record=False)
                    return None
                time.sleep(min(WAIT_STEP, left))
            if self._gone():                                     # the worker went while the retry waited: its outcome row is written already
                return None
            return Call(server.key, payload, server.budget, server.deadline, server.recipient, server.session, again["repeats"],
                        again["period"], again["turn"], after_cut(server.sampling),
                        again["asked"], retry_of=call.request)
        except Capped as cap:
            self._capped(cap.reason, cap.permanent)
            return None

    def _latched(self):
        """A request after a latched refusal: refused as the latch says, before its reservation, with its own `denied` row."""
        status, reason, cause = self.server.latched()
        _record("denied", reason=reason, status={"provider_refused": 403, "key_refused": 401, "upstream_silent": 504}.get(reason, 429), permanent=True, cause=cause)
        return self._reply(status, reason, record=False, kind="authentication_error" if reason == "key_refused" else "api_error")

    def _refusal(self, call, response):
        """Answer the worker for an upstream 403 or 429 of a recipient without the upstream pin. Returns True when the same body is to be
        sent once more (the first exhaustion signal, after the wait), else False (the worker was answered)."""
        server = self.server
        cause = _cause(response.read(MAX_ERROR_BODY))
        if response.status == 403:
            server.latch_once((403, "provider_refused", cause))
            _record("denied", reason="provider_refused", status=403, permanent=True, cause=cause)
            self._reply(403, "upstream", record=False)
            return False
        wait = _retry_after(response)
        if wait is not None and 1 <= wait <= SHORT_RETRY_AFTER:
            _record("denied", reason="rate_limited", status=429, permanent=False, cause=cause)
            self._reply(429, "rate_limited", record=False, retry_after=wait)
            return False
        exhausted = call.recipient["drawn_allowance"] is not None and (
            (wait is not None and wait > SHORT_RETRY_AFTER) or cause in ALLOWANCE_CAUSES)
        if not exhausted:
            _record("denied", reason="rate_limited", status=429, permanent=False, cause=cause)
            self._reply(429, "rate_limited", record=False)
            return False
        # Only this request's own resend failing counts as the second signal (SPEC-099, E4 as corrected; SPEC-096 j3).
        first, call.signalled = not call.signalled, True
        if first and server.deadline - time.monotonic() >= ALLOWANCE_RETRY_SECONDS:
            _record("denied", reason="provider_allowance_signal", status=429, permanent=False, cause=cause)
            return not server.budget.closing.wait(ALLOWANCE_RETRY_SECONDS)
        server.latch_once((402, "provider_allowance", cause))
        call.quota = True                                     # the outcome row's `quota`: the runner ends the pass `quota_exhausted`
        _record("denied", reason="provider_allowance", status=429, permanent=True, cause=cause)
        self._reply(402, "upstream", record=False)
        return False

    def _hold(self, response, call):
        """Reads the upstream stream to its end into memory, observing each event as the broker always has (`observe`, `shape`, the usage rewrite),
        and returns `(lines, failure)`: the lines it would have written to the worker, in order, and the error that ended the stream early (a
        broken stream or one past its bound), else None. Nothing is written to the worker here."""
        # SSE permits omitting the space after the colon. Keep the cloud parser unchanged.
        local = call.recipient.get("free") is True
        prefix = b"data:" if local else b"data: "
        lines, total = [], 0
        bound = max(MAX_STREAM, STREAM_BYTES_PER_TOKEN * self.server.sampling["max_output"])     # SPEC-104 C7.4: 8 MiB at a cap of 32,768
        try:
            while total <= bound:
                _remaining(call.deadline)
                if local and getattr(call, "connection", None) is not None:
                    _arm(call.connection, call.deadline)
                try:
                    line = response.readline(min(65537, bound + 1 - total))
                except TimeoutError:
                    if local and _silent(call.deadline):
                        raise UpstreamSilent from None
                    raise
                if not line:
                    break
                total += len(line)
                if total > bound or len(line) > 65536:     # the total and one line are the same bound, told from a broken stream (F12)
                    raise ValueError("response_size")
                if line.startswith(prefix) and line.rstrip() not in (b"data: [DONE]", b"data:[DONE]"):
                    event = json.loads(line[len(prefix):])
                    if local:
                        if not isinstance(event, dict):
                            raise ValueError("upstream_stream")
                        if event.get("type") == "content_block_start":
                            block = _object(event.get("content_block"))
                            if block.get("type") == "tool_use":
                                # Local tools may supply all arguments in later input_json_delta events.
                                block.setdefault("input", {})
                    call.observe(event)
                    call.shape(event)
                    for holder in (event, _object(event.get("message"))):
                        if isinstance(holder.get("usage"), dict):
                            holder["usage"] = {key: item for key, item in holder["usage"].items() if item is not None}
                    line = b"data: " + _json(event) + b"\n"
                    if event.get("type") == "message_stop":
                        call.complete = True
                lines.append(line)
        except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
            return lines, error
        return lines, None

    def do_GET(self):
        return self._reply(404, "path")


class UnixServer(ThreadingMixIn, HTTPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True
    request_queue_size = 12

    def __init__(self, key, deadline, budget, path=None, recipient=None, session=None, repeats=None, cycles=2, periods=1, sampling=None, write_repeats=WRITE_REPEAT_LIMIT):
        self.key = key
        self.write_repeats = write_repeats     # the control's `write_repeats` (2 to 1,000), SPEC-104 C9.1
        self.sampling = sampling or dict(DEFAULT_SAMPLING)     # SPEC-104 C7: the control's `sampling`, already checked
        self.repeats = repeats         # the control's `repeats` (2 to 4,000), or None for a server built without the rule
        self.cycles, self.periods = cycles, periods    # amendment (l): the control's `repeat_cycles` (2 to 1,000) and `repeat_periods` (1 to 8)
        self.deadline = deadline
        self.budget = budget
        self.recipient = recipient or OPENROUTER_RECIPIENT
        self.session = session
        self.latch = None              # (reply status, reason, cause) of a refusal that ends every later request of the pass
        self.latch_lock = threading.Lock()   # set and read by request threads: one lock
        self.announced = False
        self.used_chance = False
        self.cuts = 0                  # SPEC-104 C12.2: the pass's replies cut at the output cap (the lead's and every child's), under `LOCK`
        self._threads_available = threading.BoundedSemaphore(12)
        super().__init__(path or SOCKET, Handler)

    def latched(self):
        with self.latch_lock:
            return self.latch

    def latch_once(self, value):
        """Set the latch when nothing has; the first refusal stays. Returns the latch in force."""
        with self.latch_lock:
            if self.latch is None:
                self.latch = value
            return self.latch

    def server_bind(self):
        self.socket.bind(self.server_address)
        self.server_name = "localhost"
        self.server_port = 0

    def process_request(self, request, client_address):
        if not self._threads_available.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._threads_available.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._threads_available.release()

    def handle_error(self, request, client_address):
        _record("denied", reason="transport", status=0)


def _segments(value, optional=False):
    """A usage path's segments after `usage`: 1 to 3 of `[a-z_]{1,32}`; None when `optional` and absent."""
    if value is None and optional:
        return None
    if (not isinstance(value, list) or not 1 <= len(value) <= 3
            or any(not isinstance(item, str) or not USAGE_SEGMENT.fullmatch(item) for item in value)):
        raise RuntimeError("input")
    return list(value)


def _recipient(value):
    """The control line's recipient (the `harness_route` answer), checked against its forms; `RuntimeError("input")` otherwise."""
    if not isinstance(value, dict):
        raise RuntimeError("input")
    scheme, host, port, path = value.get("scheme"), value.get("host"), value.get("port"), value.get("path")
    header = value.get("session_header")
    free = value.get("free", False)
    if (not isinstance(value.get("provider"), str) or not PROVIDER_FORM.fullmatch(value["provider"])
            or scheme not in ("https", "http") or not isinstance(host, str)
            or (scheme == "https" and not HOST_FORM.fullmatch(host)) or (scheme == "http" and host not in LOOPBACK)
            or type(port) is not int or not 1 <= port <= 65535
            or not isinstance(path, str) or not PATH_FORM.fullmatch(path)
            or not isinstance(value.get("model"), str) or not MODEL_FORM.fullmatch(value["model"])
            or type(value.get("upstream_pin")) is not bool
            or (header is not None and (not isinstance(header, str) or not SESSION_HEADER_FORM.fullmatch(header)))
            or type(free) is not bool or (free and (scheme != "http" or host not in LOOPBACK or value["upstream_pin"]))):
        raise RuntimeError("input")
    return {"provider": value["provider"], "scheme": scheme, "host": host, "port": port, "path": path,
            "model": value["model"], "upstream_pin": value["upstream_pin"], "session_header": header,
            "settled_cost": _segments(value.get("settled_cost")),
            "drawn_allowance": _segments(value.get("drawn_allowance"), True), "free": free}


def _bootstrap(argv):
    raw = sys.stdin.buffer.readline(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not raw.endswith(b"\n"):
        raise RuntimeError("input")
    control = json.loads(raw)
    key, seconds = control["key"], control["seconds"]
    limit, requests, share = control.get("limit"), control.get("requests"), control.get("share")
    repeats = control.get("repeats")
    cycles, periods = control.get("repeat_cycles"), control.get("repeat_periods")
    write_repeats = control.get("write_repeats", WRITE_REPEAT_LIMIT)     # SPEC-104 C9.1: a control without it keeps the default
    if type(write_repeats) is not int or not 2 <= write_repeats <= 1000:
        raise RuntimeError("input")
    if (type(repeats) is not int or not 2 <= repeats <= REQUESTS_CEILING or type(cycles) is not int or not 2 <= cycles <= 1000
            or type(periods) is not int or not 1 <= periods <= 8):
        raise RuntimeError("input")
    if (type(limit) not in (int, float) or not 0 < limit <= LIMIT_CEILING or not math.isfinite(limit)
            or type(share) not in (int, float) or not 0 < share <= LIMIT_CEILING or not math.isfinite(share)
            or type(requests) is not int or not 1 <= requests <= REQUESTS_CEILING):
        raise RuntimeError("input")
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,512}", key):
        raise RuntimeError("key")
    recipient = _recipient(control.get("recipient"))
    if type(seconds) not in (int, float) or not 0 < seconds <= (LOCAL_PASS_CEILING_SECONDS if recipient["free"] else CLOUD_PASS_CEILING_SECONDS):
        raise RuntimeError("timeout")
    session = control.get("session")
    if not isinstance(session, str) or not SESSION_FORM.fullmatch(session):
        raise RuntimeError("input")
    sampling = _sampling(control.get("sampling"))
    deadline = time.monotonic() + seconds
    if argv == ["generation"]:
        with UnixServer(key, deadline, Budget(float(limit), requests, float(share), free=recipient["free"]), recipient=recipient, session=session, repeats=repeats,
                        cycles=cycles, periods=periods, sampling=sampling, write_repeats=write_repeats) as server:
            host_gone = _watch_host(server.budget)
            os.chmod(SOCKET, 0o666)
            _record("ready")
            server.timeout = .25
            while time.monotonic() < deadline and not host_gone.is_set():
                server.handle_request()
    else:
        raise RuntimeError("mode")


def _watch_host(budget=None):
    """SPEC-096 amendment (m), m2.1 (SPEC-109, C1; the pipeline's `_watch_host`, copied): the host keeps this stdin open after the control line for as
    long as the pass lives. Its end of file means the host is gone or done: the returned event is set and the broker stops serving, so it never
    outlives a host that died without removing it."""
    gone = threading.Event()
    try:
        descriptor = sys.stdin.buffer.fileno()
    except (OSError, ValueError, AttributeError):
        return gone                          # no descriptor (an in-memory stdin): there is no host pipe to watch, which is not a host that is gone

    def read():
        # The descriptor, not a read of `sys.stdin.buffer`: a blocked read of the buffered stream holds its lock, and the close of stdin at
        # interpreter shutdown would then abort Python (T-153). The host sends a single close byte only after ready. Keep watching for EOF after closure.
        try:
            while os.read(descriptor, 4096):
                if budget is not None and not budget.closed:
                    budget.close_admission()
        except (OSError, ValueError):
            pass
        gone.set()

    threading.Thread(target=read, name="host-watch", daemon=True).start()
    return gone


if __name__ == "__main__":
    try:
        _bootstrap(sys.argv[1:])
    except (KeyError, OSError, TypeError, ValueError, RuntimeError, http.client.HTTPException) as error:
        reason = str(error)
        _record("error", reason=reason if reason in {"input", "key", "mode", "timeout"} else "transport")
        raise SystemExit(1) from None
