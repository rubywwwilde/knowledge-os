"""Trusted, fixed-recipient DeepSeek Harness inference carrier.

The recipient is fixed for an attempt by the host, which builds it from the models file (`model_config.harness_route`) and
puts it on the control line; the sandboxed worker cannot choose it (SPEC-099, amendment of 2026-12-12)."""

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
SOCKET = "/broker/generation.sock"
PROVIDER = {
    "order": ["wafer", "deepinfra"],
    "only": ["wafer", "deepinfra"],
    "allow_fallbacks": True,
    "max_price": {"prompt": 0.30, "completion": 1.20, "request": 0},
}
GENERATION_LIMIT = .10      # an attempt's own money ceiling; the epoch's is USD 0.20 (SPEC-081 amendment 6, part 3)
PASS_LIMIT_MAX = 10.00      # SPEC-095, part 8: the largest control `limit` the host may send; the route's own bound is the day's ceiling
MAX_GENERATION_REQUESTS = 80
MAX_BYTES = 384 * 1024
# SPEC-095 amendment of 2026-12-09, part D (R1, R2): the passes route sends these two bounds in the control line; every other
# mode keeps the two above. They are memory and runaway guards, not an estimate of what a file may cost: money and time bind first.
PASSES_REQUEST_MAX_BYTES = 16 * 1024 * 1024
PASSES_MAX_REQUESTS = 4000
MAX_MESSAGES = 256                              # the checked route's bound on the messages of one request
PASSES_MAX_MESSAGES = 2 * PASSES_MAX_REQUESTS + 2   # the passes route's guard: a request count (R2) allows one message pair each
CONTEXT_REFUSAL = "context_length_exceeded"      # R6: what the pinned adapter maps to CONTEXT_WINDOW_EXCEEDED
CONTEXT_WORDS = ("context_length_exceeded", "context length", "context window", "context_length")
MAX_REFUSAL_BYTES = 64 * 1024
# SPEC-081 amendment 3, part 1: the lead's output limit is 16,384 tokens; the review call keeps its own 6,000.
MAX_OUTPUT = 16384
# A generation stream may carry 16,384 one-token events (up to about 2.2 MiB); a review response stays small.
MAX_STREAM = 4 * 1024 * 1024
PROVIDERS = {"wafer", "deepinfra"}
MAX_IO_SECONDS = 45
# SPEC-327 B0: the wait for the next byte from a local recipient (loopback, `free`), once the connection is made. Not a setting: the
# agent's own client gives up at about 301 seconds whatever it is told, so a longer wait would only repeat a request still open
# at the model. The graph's broker holds the same number (a test compares them); the bridge and the agent wait 15 seconds longer.
LOCAL_WAIT_SECONDS = 285
LOCAL_PASS_CEILING_SECONDS = 1800
CLOUD_PASS_CEILING_SECONDS = 720
# A request is reserved at the provider's ceiling price (PROVIDER max_price) for an estimated token
# count of bytes / BYTES_PER_TOKEN. UTF-8 text, Cyrillic included, runs at 2 bytes per token or
# more, so this over-covers a request that is billed in full and never prices a cached prefix as new
# input. The reservation lasts only until the response's real cost is known (Budget.settle), so the
# per-attempt cap judges settled real spend plus the calls in flight.
BYTES_PER_TOKEN = 2
CEILING_PRICE = PROVIDER["max_price"]
TOOL_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
USER_AGENT = "knowledge-os/1.0"
# SPEC-099, amendment of 2026-12-12, E4: what the broker reads of a refusal from a recipient without the upstream pin.
ALLOWANCE_CAUSES = frozenset({"insufficient_quota", "billing_hard_limit_reached", "credit_balance_exhausted"})
ALLOWANCE_RETRY_SECONDS = 30
SHORT_RETRY_AFTER = 60
MAX_CAUSE_BYTES = 16 * 1024
# A provider-supplied code can itself be private text. Only known categories
# survive into the broker stream, including every code used to decide a resend.
CAUSES = ALLOWANCE_CAUSES | {"forbidden", "unauthorized", "invalid_api_key", "authentication_error",
                             "rate_limit_exceeded", "rate_limit_error", "permission_error", "overloaded_error"}
PROVIDER_FORM = re.compile(r"[a-z][a-z0-9_]{0,29}")
MODEL_FORM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
HOST_FORM = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
PATH_FORM = re.compile(r"/[!-~]{0,254}/messages")
SESSION_HEADER_FORM = re.compile(r"x-[a-z0-9-]{1,40}")
USAGE_SEGMENT = re.compile(r"[a-z_]{1,32}")
LOOPBACK = ("127.0.0.1", "::1")
DOCKER_HOST_NAME = "host.docker.internal"   # the broker container's name for the Mac (Docker Desktop; `host-gateway` elsewhere)


# What `harness_route` answers for today's OpenRouter route: the body helper's default, and nothing else.
OPENROUTER_RECIPIENT = {"provider": "openrouter", "scheme": "https", "host": "openrouter.ai", "port": 443,
                        "path": "/api/v1/messages", "model": MODEL, "upstream_pin": True, "session_header": None,
                        "settled_cost": ["cost"], "drawn_allowance": None}


class Refused(RuntimeError):
    def __init__(self, reason, permanent):
        super().__init__(reason)
        self.permanent = permanent


def listed_prices(rows):
    """The highest listed uncached input and output price among the pinned providers (USD per million), or None when
    the table is not one row per pinned provider of positive, finite values not above the ceiling."""
    if not isinstance(rows, list) or len(rows) != len(PROVIDERS):
        return None
    seen = set()
    best_in = best_out = 0.
    for row in rows:
        row = _object(row)
        name = row.get("provider")
        values = (row.get("input"), row.get("output"))
        if (name not in PROVIDERS or name in seen
                or any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in values)
                or values[0] > CEILING_PRICE["prompt"] or values[1] > CEILING_PRICE["completion"]):
            return None
        seen.add(name)
        best_in, best_out = max(best_in, float(values[0])), max(best_out, float(values[1]))
    return best_in, best_out


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


# SPEC-095 part I-4: one lock for the log and for the generation server's budget. A row is serialised first and then written whole,
# one `write` and one `flush` under the lock, so two handler threads never interleave the text of one row with the line break of
# another; and the generation budget writes its `request` and `denied` rows while it holds the same lock, so the log is in the
# order of the decisions.
LOCK = threading.RLock()


# This module also ships as a single file. Each handler owns one logical request,
# including any allowance resend. Neither ID enters the untrusted worker or the POST.
_active = threading.local()


def _record(event, **fields):
    observation = getattr(_active, "observation", None)
    if observation is not None:
        fields["request_id"] = observation.request_id
    line = _json({"event": event, **fields}).decode()
    with LOCK:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


class _Observation:
    def __init__(self):
        self.request_id = str(uuid.uuid4())
        self.attempt = self.parent = self.status = None
        self.call = None
        self.count = 0
        self.outcome = "unknown"
        self.reason = "unknown"

    def emit(self, event, **facts):
        try:
            _record(event, request_id=self.request_id, **facts)
        except Exception:
            # The independently expected send remains a gap. Never retry for a logging error.
            pass

    def dispatch(self):
        self.count += 1
        self.attempt = self.call.attempt_id
        self.status = None
        self.result("unknown", "unknown")
        self.emit("provider_dispatched", attempt_id=self.attempt,
                  attempt_kind="initial" if self.parent is None else "retry",
                  **({} if self.parent is None else {"parent_attempt_id": self.parent}))

    def result(self, outcome, reason=None):
        self.outcome, self.reason = outcome, reason

    def finish(self):
        if self.attempt is not None:
            self.emit("provider_finished", attempt_id=self.attempt, provider_outcome=self.outcome,
                      **({} if self.reason is None else {"provider_reason": self.reason}),
                      **({} if self.status is None else {"http_status": self.status}))
            self.parent, self.attempt = self.attempt, None

    def close(self):
        self.finish()
        self.emit("provider_closed", dispatch_count=self.count, provider_outcome=self.outcome,
                  **({} if self.reason is None else {"provider_reason": self.reason}),
                  **({"winner_id": self.parent} if self.outcome == "ok" else {}))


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


def _object(value):
    return value if isinstance(value, dict) else {}


def _cached(value):
    if isinstance(value, dict) and value.get("type") == "ephemeral":
        return {"cache_control": {"type": "ephemeral"}}
    return {}


def _content(value, tools, *, result=False):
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


def _usage_cached(usage):
    """Cached input tokens: `usage.cache_read_input_tokens` of the Messages shape; None when the usage carries none."""
    return _count(usage.get("cache_read_input_tokens"))


def _total_input(usage):
    """Uncached plus cached input tokens; None when either is missing."""
    uncached, cached = _count(usage.get("input_tokens")), _usage_cached(usage)
    return None if uncached is None or cached is None else uncached + cached


def _generation_request(body, max_messages=MAX_MESSAGES, recipient=None):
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
    if not isinstance(messages, list) or not 0 < len(messages) <= max_messages:
        raise ValueError("messages")
    selected_messages = []
    for message in messages:
        row = _object(message)
        if row.get("role") not in ("user", "assistant"):
            raise ValueError("messages")
        selected_messages.append({"role": row["role"], "content": _content(row.get("content"), allowed_tools)})
    output_tokens = body.get("max_tokens", MAX_OUTPUT)
    if type(output_tokens) is not int or output_tokens < 1:
        raise ValueError("shape")
    filtered = _base_request(selected_messages, min(MAX_OUTPUT, output_tokens), stream=True, recipient=recipient)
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


def _base_request(messages, max_tokens, *, stream, recipient=None):
    """The body sent upstream. The recipient's model; OpenRouter's `provider` table only with the upstream pin (SPEC-099, E2).
    With no recipient it is today's OpenRouter body."""
    recipient = recipient or OPENROUTER_RECIPIENT
    body = {"model": recipient["model"]}
    if recipient["upstream_pin"]:
        body["provider"] = PROVIDER
    body.update({"messages": messages, "max_tokens": max_tokens, "stream": stream, "thinking": {"type": "disabled"}})
    return body


def ceiling_reservation(size, max_tokens):
    return (((size + 4096) / BYTES_PER_TOKEN) * CEILING_PRICE["prompt"] + max_tokens * CEILING_PRICE["completion"]) / 1_000_000


class Budget:
    """Cover the in-flight calls at an estimated cost until their real cost is known.

    With the models file's listed prices a request is reserved at the highest listed price of the pinned providers;
    without them, or after a settlement above a reservation, at the ceiling price (`max_price`)."""

    def __init__(self, limit, max_requests, prices=None, rows=False, free=False):
        self.limit = limit
        self.free = free       # a local recipient on loopback: no price, every request reserved and settled at 0 (SPEC-064 seventh amendment)
        self.max_requests = max_requests
        self.prices = prices
        self.short = False
        self.charged = 0.      # settled spend plus the reservations in flight
        self.settled = 0.
        self.requests = 0
        # `rows` (the generation server's budget, part I-4): the decisions are written as rows while the shared lock is held.
        self.rows = rows
        self.lock = LOCK if rows else threading.Lock()

    def reserve(self, size, max_tokens, role=None, row=None):
        """Returns (request number, reservation, ceiling-formula amount, basis). With `rows` it also writes, before it returns or
        raises and while it holds the lock, the `request` row of a reservation (with `role` and the fields of `row`, if any) or the
        `denied` row of a refusal."""
        ceiling = 0. if self.free else ceiling_reservation(size, max_tokens)
        with self.lock:
            if self.free:
                upper, basis = 0., "free"
            elif self.prices is None or self.short:
                upper, basis = ceiling, "ceiling"
            else:
                upper = (((size + 4096) / BYTES_PER_TOKEN) * self.prices[0] + max_tokens * self.prices[1]) / 1_000_000
                basis = "listed"
            # The request cap and the money ceiling are two causes with two reason codes.
            refusal = None
            if self.requests >= self.max_requests:
                refusal = Refused("requests", True)
            elif self.settled + upper > self.limit:
                refusal = Refused("budget", True)
            elif self.charged + upper > self.limit:
                refusal = Refused("budget", False)
            if refusal is not None:
                if self.rows:
                    _record("denied", role=role, reason=str(refusal), status=400 if refusal.permanent else 429,
                            permanent=refusal.permanent)
                raise refusal
            self.requests += 1
            self.charged += upper
            if self.rows:
                _record("request", role=role, request=self.requests, request_bytes=size, max_tokens=max_tokens,
                        charged_upper_usd=upper, basis=basis, **(row or {}))
            return self.requests, upper, ceiling, basis

    def settle(self, upper, cost, ceiling=None, basis="ceiling"):
        """Replace the reservation by the real cost; an outcome without a cost is charged the ceiling formula.
        Returns True when the cost passed a listed-price reservation."""
        with self.lock:
            amount = cost if cost is not None else (upper if ceiling is None else ceiling)
            self.charged += amount - upper
            self.settled += amount
            if cost is not None and basis == "listed" and cost > upper:
                self.short = True
                return True
            return False


class UpstreamSilent(TimeoutError):
    """A local recipient let its wait pass without a byte, after the connection was made (SPEC-327 B0)."""


def _remaining(deadline, limit=None):
    amount = deadline - time.monotonic()
    if amount <= 0:
        raise RuntimeError("timeout")
    return min(MAX_IO_SECONDS if limit is None else limit, amount)


def _silent(deadline):
    """Whether a timeout of a local wait was the model's silence: the wait passed in full. Near the end of a pass the wait is shortened to the
    time left, and running out of that is the pass's own end, never a latched `upstream_silent`."""
    return deadline - time.monotonic() > 1.0


def _arm(connection, deadline):
    """Give a connected socket to a local recipient the long wait, never past the end of the pass."""
    try:
        connection.sock.settimeout(_remaining(deadline, LOCAL_WAIT_SECONDS))
    except AttributeError:
        pass


def _request(key, raw, deadline, recipient=None, session=None):
    recipient = recipient or OPENROUTER_RECIPIENT
    client = http.client.HTTPSConnection if recipient["scheme"] == "https" else http.client.HTTPConnection
    # The broker runs in its own container: a local model on this Mac's loopback is reached through Docker's name for the
    # host (SPEC-064 seventh amendment); the container's own 127.0.0.1 is not the Mac's.
    host = DOCKER_HOST_NAME if recipient.get("free") else recipient["host"]
    connection = client(host, recipient["port"], timeout=_remaining(deadline))
    headers = {
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
        "anthropic-version": "2023-06-01",
        "User-Agent": USER_AGENT,
    }
    if recipient["session_header"] and session is not None:
        headers[recipient["session_header"]] = session
    local = recipient.get("free") is True
    connected = False
    try:
        observation = getattr(_active, "observation", None)
        if observation is not None:
            observation.dispatch()
        if local:
            connection.connect()          # connecting keeps the short wait; only what follows is the model's own time
            connected = True
            _arm(connection, deadline)
        connection.request("POST", recipient["path"], raw, headers)
        return connection, connection.getresponse()
    except BaseException as error:
        connection.close()
        if connected and isinstance(error, TimeoutError) and _silent(deadline):
            raise UpstreamSilent from None
        raise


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
    """Record only allowlisted response attributes and bounded usage counters."""

    def __init__(self, key, payload, budget, deadline, role, session=None, max_bytes=MAX_BYTES, recipient=None):
        self.key = key
        self.recipient = recipient or OPENROUTER_RECIPIENT
        self.session = session
        self.attempt_id = None
        self.stream_invalid = False
        self.tool_syntax = _ToolSyntax()
        self.skipped = False       # a latch set by another request ended this one before anything was sent: it settles at 0
        self.signalled = False     # this request's first exhaustion signal was seen and its one resend sent
        self.deadline = deadline
        self.budget = budget
        self.raw = _json(payload)
        if len(self.raw) > max_bytes:
            raise ValueError("size")
        self.role = role
        self.max_tokens = payload["max_tokens"]
        self.request, self.upper, self.ceiling, self.basis = budget.reserve(len(self.raw), self.max_tokens, self.role)
        self.status = None
        self.connection = None
        self.provider = None
        self.usage = {}
        self.figure = None        # the number at the recipient's `settled_cost` path, the last seen
        self.allowance = None     # the number at its `drawn_allowance` path, the last seen
        self.stop_reason = None
        self.complete = False
        if not budget.rows:      # a `rows` budget has written the row itself, while it held its lock (part I-4)
            _record("request", role=self.role, request=self.request, request_bytes=len(self.raw),
                    max_tokens=self.max_tokens, charged_upper_usd=self.upper, basis=self.basis)

    def open(self):
        self.attempt_id = str(uuid.uuid4())
        observation = getattr(_active, "observation", None)
        if observation is not None:
            observation.call = self
        connection, response = _request(self.key, self.raw, self.deadline, self.recipient, self.session)
        self.status = response.status
        self.connection = connection
        if observation is not None:
            observation.status = response.status
            if response.status != 200:
                observation.result("refused" if 400 <= response.status < 500 else "failed", "http_status")
        return connection, response

    def observe(self, value):
        row = _object(value)
        try:
            self.tool_syntax.observe(row)
        except Exception:
            self.tool_syntax.limited = True  # A diagnostic failure cannot break a worker stream.
        block = _object(row.get("content_block"))
        if (row.get("type") == "error" or
                row.get("type") == "content_block_start" and block.get("type") == "tool_use"
                and not isinstance(block.get("input"), dict)):
            self.stream_invalid = True  # Observe only. Preserve the A1 event and the original settlement.
        for holder in (row, _object(row.get("message"))):
            claimed = holder.get("provider")
            if claimed is not None and self.recipient["upstream_pin"]:   # the upstream is judged only where the route pins it
                provider = _provider(claimed)
                if provider is None or self.provider not in (None, provider):
                    raise RuntimeError("provider")
                self.provider = provider
            usage = _object(holder.get("usage"))
            self.usage.update({key: amount for key, amount in usage.items()
                               if key in ("input_tokens", "output_tokens", "cost", "cache_read_input_tokens")
                               and amount is not None})
            for name, path in (("figure", self.recipient["settled_cost"]), ("allowance", self.recipient["drawn_allowance"])):
                found = None if path is None else _at(usage, path)
                if found is not None:
                    setattr(self, name, found)
            delta = _object(holder.get("delta"))
            if isinstance(delta.get("stop_reason"), str):
                self.stop_reason = delta["stop_reason"]
            if isinstance(holder.get("stop_reason"), str):
                self.stop_reason = holder["stop_reason"]

    def settled_cost(self):
        """The request's spend: the number at the recipient's `settled_cost` path of the last `usage`, taken when it is a finite
        number from 0 to below 10. For a recipient that declares another field than `usage.cost`, a figure of 0 while output
        tokens were produced is unknown, never free (SPEC-064's zero rule). None when unknown."""
        if not self.complete:
            return None
        if self.recipient.get("free"):
            return 0.     # a local model on loopback costs nothing; it reports no cost
        cost = _number(self.figure)
        if cost == 0 and self.recipient["settled_cost"] != ["cost"] and (_count(self.usage.get("output_tokens")) or 0) > 0:
            return None
        return cost

    def finish(self):
        cost = self.settled_cost()
        # Without the upstream pin, a request answered with a status other than 200 before any body settles at 0 (SPEC-099, E3);
        # a key the provider did not accept settles at 0 on every route (SPEC-109, K1).
        if self.skipped or self.status == 401 or (not self.recipient["upstream_pin"] and self.status is not None
                                                  and self.status != 200):
            cost = 0.
        short = self.budget.settle(self.upper, cost, self.ceiling, self.basis)
        if short:
            _record("reservation_short", role=self.role, request=self.request, cost_usd=cost, reserved_usd=self.upper)
        _record("outcome", role=self.role, request=self.request, status=self.status,
                provider=self.provider, cost_usd=cost, allowance_usd=_number(self.allowance),
                charged_upper_usd=(self.ceiling if cost is None else cost), reserved_usd=self.upper,
                request_bytes=len(self.raw), max_tokens=self.max_tokens,
                input_tokens=_count(self.usage.get("input_tokens")),
                cached_tokens=_usage_cached(self.usage), total_input_tokens=_total_input(self.usage),
                output_tokens=_count(self.usage.get("output_tokens")),
                output_capped=self.stop_reason == "max_tokens", complete=self.complete)


def _context_refusal(response):
    """R6: whether the provider's HTTP 400 names the context length (its error code or message). Reads at most 64 KiB of the body
    and never raises: a body that is not JSON, or does not name it, is not a context refusal."""
    try:
        body = json.loads(response.read(MAX_REFUSAL_BYTES))
    except (OSError, ValueError, http.client.HTTPException):
        return False
    error = body.get("error") if isinstance(body, dict) else None
    texts = []
    for holder in (error, body):
        if isinstance(holder, dict):
            texts += [holder.get("code"), holder.get("type"), holder.get("message")]
    return any(isinstance(text, str) and any(word in text.lower() for word in CONTEXT_WORDS) for text in texts)


def _cause(response):
    """The error body's `code` (a string), else its `type`, lower-cased and kept when it is an allowed code, else `-`. Reads at most 16 KiB
    and never the message; never raises (SPEC-099, E4)."""
    try:
        body = json.loads(response.read(MAX_CAUSE_BYTES))
    except (OSError, ValueError, http.client.HTTPException):
        return "-"
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    value = error.get("code") if isinstance(error.get("code"), str) else error.get("type")
    value = value.lower() if isinstance(value, str) else ""
    return value if value in CAUSES else "-"


def _retry_after(response):
    """The `Retry-After` header as an integer number of seconds, or None when it is absent or not a plain integer."""
    value = (response.getheader("Retry-After") or "").strip()
    return int(value) if re.fullmatch(r"[0-9]{1,9}", value) else None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, status, reason, permanent=False, recorded=False, cause=None, retry_after=None):
        observation = getattr(_active, "observation", None)
        if observation is not None and reason != "upstream":
            code = reason if reason in ("budget", "requests", "timeout", "provider_refused",
                                       "provider_allowance", "rate_limited", "key_refused",
                                       CONTEXT_REFUSAL) else "preflight"
            observation.result("timeout" if code == "timeout" else "refused", code)
        if not recorded:
            extra = {} if cause is None else {"cause": cause}
            _record("denied", role="generation", reason=reason, status=status, permanent=permanent, **extra)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if retry_after is not None:
            self.send_header("Retry-After", str(retry_after))
        self.end_headers()
        kind = ("invalid_request_error" if status == 400 and permanent else "authentication_error" if status == 401
                else "api_error")
        self.wfile.write(_json({"type": "error", "error": {"type": kind, "message": reason}}))

    def do_POST(self):
        observation = _active.observation = _Observation()
        try:
            observation.emit("provider_requested")
            return self._post(observation)
        finally:
            observation.close()
            del _active.observation

    def _post(self, observation):
        if self.path != "/v1/messages":
            return self._reply(404, "path")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= self.server.request_max_bytes or self.headers.get("Transfer-Encoding"):
                return self._reply(400, "size")
            self.connection.settimeout(min(5, _remaining(self.server.deadline)))
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self._reply(400, "size")
            recipient = self.server.recipient
            payload = _generation_request(json.loads(raw), self.server.max_messages, recipient)
            if self.server.first_request():
                names = {tool["name"] for tool in payload.get("tools", [])}
                if not self.server.required_tools <= names:
                    return self._reply(400, "tools", True)
            latched = self.server.latched()
            if latched is not None:
                # A latched refusal ends every later request of the attempt, before its reservation: no `request` row, no charge.
                return self._reply(latched[0], latched[1], True, cause=latched[2])
            if self.server.session_id is not None and not recipient["session_header"]:
                payload["session_id"] = self.server.session_id
            call = Call(self.server.key, payload, self.server.budget, self.server.deadline, "generation",
                        session=self.server.session_id, max_bytes=self.server.request_max_bytes, recipient=recipient)
        except (ValueError, TypeError, RecursionError) as error:
            reason = str(error)
            return self._reply(403, reason if reason in {
                "content", "hosted_tool", "messages", "model", "shape", "size",
            } else "shape")
        except Refused as error:
            # The generation server's budget has written the `denied` row itself, under its lock (part I-4).
            reason, rows = str(error), self.server.budget.rows
            if error.permanent:
                return self._reply(400, reason, True, rows)
            return self._reply(429, reason, False, rows)
        except RuntimeError as error:
            return self._reply(408, str(error))
        except OSError:
            observation.result("failed", "transport")
            return
        reply_started = False
        connection = None
        try:
            latched = self.server.latched()          # another request may have latched while this one was reserving
            if latched is not None:
                call.skipped = True
                return self._reply(latched[0], latched[1], True, cause=latched[2])
            connection, response = call.open()
            while response.status in (403, 429) and not call.recipient["upstream_pin"]:
                # Without the upstream pin a 403 and a 429 are told apart (SPEC-099, E4). The resend of a first exhaustion signal
                # is sent under the same reservation, and the answer to it is read the same way.
                again = self._refusal(call, response)
                if again is None:
                    return
                connection.close()
                latched = self.server.latched()      # the wait was long: a request of another thread may have latched meanwhile
                if latched is not None:
                    call.skipped = True
                    return self._reply(latched[0], latched[1], True, cause=latched[2])
                connection, response = call.open()
            with response:
                if response.status == 401:
                    # SPEC-109, K1: the provider did not accept the key, on every recipient. It is latched like a 403: no
                    # later request of the attempt is forwarded, and the worker is told the cause instead of `upstream`.
                    cause = _cause(response)
                    self.server.latch_once((401, "key_refused", cause))
                    _record("denied", role="generation", reason="key_refused", status=401, permanent=True, cause=cause)
                    return self._reply(401, "key_refused", True, True)
                if response.status != 200:
                    if self.server.context_refusal and response.status == 400 and _context_refusal(response):
                        # R6: the provider says the conversation is too long. The pinned adapter reads a 400 whose message holds
                        # `context_length_exceeded` as CONTEXT_WINDOW_EXCEEDED and compacts; the bare `upstream` it could not read.
                        return self._reply(400, CONTEXT_REFUSAL, True)
                    return self._reply(502, "upstream")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                reply_started = True
                self._stream(response, call)
                if call.stream_invalid:
                    observation.result("failed", "stream_invalid")
                elif not call.complete or call.stop_reason in ("max_tokens", "model_context_window_exceeded"):
                    observation.result("cut", "stream_cut")
                elif call.stop_reason == "refusal":
                    observation.result("refused", "provider_refused")
                elif call.tool_syntax.invalid:
                    observation.result("failed", "stream_invalid")
                elif call.tool_syntax.limited:
                    observation.result("unknown", "unknown")
                else:
                    observation.result("ok")
        except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
            if isinstance(error, UpstreamSilent):
                # SPEC-327 B0: the first silent request ends the pass. It is latched like a refusal, so no later request is forwarded.
                self.server.latch_once((504, "upstream_silent", "-"))
                observation.result("timeout", "timeout")
                _record("denied", role="generation", reason="upstream_silent", status=504, permanent=True)
                if not reply_started:
                    return self._reply(504, "upstream_silent", True, True)
                return
            if isinstance(error, TimeoutError) or isinstance(error, RuntimeError) and str(error) == "timeout":
                observation.result("timeout", "timeout")
            else:
                observation.result("failed", "stream_invalid" if reply_started else "transport")
            if not reply_started:
                return self._reply(502, "upstream")
            _record("denied", role="generation", reason="upstream_stream")
        finally:
            if call.status is not None and connection is not None:
                connection.close()
            call.finish()

    def _refusal(self, call, response):
        """Answer the worker for an upstream 403 or 429 of a recipient without the upstream pin, by SPEC-099's E4 table. Returns True
        when the same body is to be sent once more (the first exhaustion signal, after the wait), else None (the worker was answered)."""
        server, recipient = self.server, call.recipient
        status = response.status
        cause = _cause(response)
        if status == 403:
            server.latch_once((403, "provider_refused", cause))
            _record("denied", role="generation", reason="provider_refused", status=403, permanent=True, cause=cause)
            self._reply(403, "provider_refused", True, True)
            return None
        wait = _retry_after(response)
        if wait is not None and 1 <= wait <= SHORT_RETRY_AFTER:
            _record("denied", role="generation", reason="rate_limited", status=429, permanent=False, cause=cause)
            self._reply(429, "rate_limited", False, True, retry_after=wait)
            return None
        exhausted = recipient["drawn_allowance"] is not None and (
            (wait is not None and wait > SHORT_RETRY_AFTER) or cause in ALLOWANCE_CAUSES)
        if not exhausted:
            _record("denied", role="generation", reason="rate_limited", status=429, permanent=False, cause=cause)
            self._reply(429, "rate_limited", False, True)
            return None
        # Only this request's own resend failing counts as the second signal: two simultaneous first signals each get one resend and
        # neither latches the other (SPEC-099, E4 as corrected).
        first, call.signalled = not call.signalled, True
        if first and server.deadline - time.monotonic() >= ALLOWANCE_RETRY_SECONDS:
            _record("denied", role="generation", reason="provider_allowance_signal", status=429, permanent=False,
                    cause=cause)
            _active.observation.result("refused", "provider_allowance")
            _active.observation.finish()
            time.sleep(ALLOWANCE_RETRY_SECONDS)
            return True
        server.latch_once((400, "provider_allowance", cause))
        _record("denied", role="generation", reason="provider_allowance", status=429, permanent=True, cause=cause)
        self._reply(400, "provider_allowance", True, True)
        return None

    def _stream(self, response, call):
        # SSE permits omitting the space after the colon. Keep the cloud parser unchanged.
        local = call.recipient.get("free") is True
        prefix = b"data:" if local else b"data: "
        total = 0
        while total <= MAX_STREAM:
            _remaining(call.deadline)
            if local and call.connection is not None:
                _arm(call.connection, call.deadline)
            try:
                line = response.readline(min(65537, MAX_STREAM + 1 - total))
            except TimeoutError:
                if local and _silent(call.deadline):
                    raise UpstreamSilent from None
                raise
            if not line:
                return
            total += len(line)
            if len(line) > 65536 or total > MAX_STREAM:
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
                for holder in (event, _object(event.get("message"))):
                    if isinstance(holder.get("usage"), dict):
                        holder["usage"] = {key: item for key, item in holder["usage"].items() if item is not None}
                line = b"data: " + _json(event) + b"\n"
                if event.get("type") == "message_stop":
                    call.complete = True
            self.wfile.write(line)
            self.wfile.flush()

    def do_GET(self):
        return self._reply(404, "path")


class UnixServer(ThreadingMixIn, HTTPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True
    request_queue_size = 12

    def __init__(self, key, deadline, session_id=None, prices=None, required_tools=(), limit=None,
                 request_max_bytes=None, max_requests=None, max_messages=None, recipient=None):
        self.key = key
        self.recipient = recipient or OPENROUTER_RECIPIENT
        self.latch = None              # (status, reason, cause) of a refusal that ends every later request of the attempt
        self.latch_lock = threading.Lock()   # the latch is set and read by request threads: one lock
        self.deadline = deadline
        self.session_id = session_id
        self.required_tools = frozenset(required_tools)
        self._first = True
        self._first_lock = threading.Lock()
        # The passes route's two bounds (SPEC-095, part D); without them, today's. Only they turn the context answer on (R6).
        self.request_max_bytes = MAX_BYTES if request_max_bytes is None else request_max_bytes
        self.context_refusal = request_max_bytes is not None
        # The bound on the messages of one request is its own setting (R8): the passes route's guard when the control sends it,
        # else the checked route's 256.
        self.max_messages = MAX_MESSAGES if max_messages is None else max_messages
        self.budget = Budget(GENERATION_LIMIT if limit is None else limit,
                             MAX_GENERATION_REQUESTS if max_requests is None else max_requests, prices, rows=True,
                             free=bool(self.recipient.get("free")))
        self._threads_available = threading.BoundedSemaphore(12)
        super().__init__(SOCKET, Handler)

    def first_request(self):
        """True once, for the attempt's first well-formed request: the tools check is made on that request alone."""
        with self._first_lock:
            first, self._first = self._first, False
            return first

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
        _record("denied", role="generation", reason="transport")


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
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,512}", key):
        raise RuntimeError("key")
    if argv != ["generation"]:
        raise RuntimeError("input")     # the one mode: the dead `review` and `structure` are removed (SPEC-099, E2)
    recipient = _recipient(control.get("recipient"))
    ceiling = LOCAL_PASS_CEILING_SECONDS if recipient["free"] else CLOUD_PASS_CEILING_SECONDS
    if type(seconds) not in (int, float) or not 0 < seconds <= ceiling:
        raise RuntimeError("timeout")
    session_id = control.get("session_id")
    if session_id is not None and (not isinstance(session_id, str) or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", session_id)):
        raise RuntimeError("input")
    if recipient["session_header"] and session_id is None:
        raise RuntimeError("input")
    prices = None
    if "listed_prices" in control:
        prices = listed_prices(control["listed_prices"])
        if prices is None:
            _record("listed_prices_refused")     # the ceiling formula reserves instead
    tools = control.get("tools", [])
    if (not isinstance(tools, list) or len(tools) > 64
            or any(not isinstance(name, str) or not TOOL_NAME.fullmatch(name) for name in tools)):
        raise RuntimeError("input")
    # The attempt's own money ceiling, as the host set it (amendment 6, part 3); the constant when it sends none.
    limit = control.get("limit")
    if limit is not None and (type(limit) not in (int, float) or not 0 < limit <= PASS_LIMIT_MAX):
        raise RuntimeError("input")
    # The passes route's request size and request count (SPEC-095 amendment of 2026-12-09, part D): ints within the constants.
    passes = {}
    for name, ceiling in (("request_max_bytes", PASSES_REQUEST_MAX_BYTES), ("max_requests", PASSES_MAX_REQUESTS),
                          ("max_messages", PASSES_MAX_MESSAGES)):
        if name in control:
            if type(control[name]) is not int or not 0 < control[name] <= ceiling:
                raise RuntimeError("input")
            passes[name] = control[name]
    deadline = time.monotonic() + seconds
    host_gone = _watch_host()
    with UnixServer(key, deadline, session_id, prices, tools, **({} if limit is None else {"limit": limit}),
                    recipient=recipient, **passes) as server:
        os.chmod(SOCKET, 0o666)
        _record("ready")
        server.timeout = .25
        while time.monotonic() < deadline and not host_gone.is_set():
            server.handle_request()


def _watch_host():
    """SPEC-109, C1: the host keeps this stdin open after the control line for as long as the call lives. Its end of file means
    the host is gone or done: the returned event is set and the broker stops serving, so it never outlives a host that died
    without removing it."""
    gone = threading.Event()

    def read():
        # The descriptor, not a read of `sys.stdin.buffer`: a blocked read of the buffered stream holds its lock, and the
        # close of stdin at interpreter shutdown would then abort Python (T-153). Only the end of file matters here, so
        # bytes `readline` buffered past the control line need no reading. The descriptor is taken from the buffer, the
        # same fd 0, because the tests' stand-in for the host's pipe (`HeldStdin`) replaces only `sys.stdin.buffer`.
        try:
            descriptor = sys.stdin.buffer.fileno()
            while os.read(descriptor, 4096):
                pass
        except (OSError, ValueError, AttributeError):
            pass
        gone.set()

    threading.Thread(target=read, name="host-watch", daemon=True).start()
    return gone


if __name__ == "__main__":
    try:
        _bootstrap(sys.argv[1:])
    except (KeyError, OSError, TypeError, ValueError, RuntimeError, http.client.HTTPException) as error:
        reason = str(error)
        _record("error", reason=reason if reason in {
            "budget", "input", "key", "mode", "provider", "requests", "size", "timeout", "upstream",
        } else "transport")
        raise SystemExit(1) from None
