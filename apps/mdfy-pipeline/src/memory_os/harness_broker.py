"""Trusted, fixed-recipient DeepSeek Harness inference carrier."""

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
REVIEW_LIMIT = .025
STRUCTURE_LIMIT = .02       # SPEC-093: one structure call's own money ceiling (the section map before generation)
STRUCTURE_OUTPUT = 4000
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
REVIEW_OUTPUT = 6000
# A generation stream may carry 16,384 one-token events (up to about 2.2 MiB); a review response stays small.
MAX_STREAM = 4 * 1024 * 1024
MAX_RESPONSE = 512 * 1024
PROVIDERS = {"wafer", "deepinfra"}
MAX_IO_SECONDS = 45
# A request is reserved at the provider's ceiling price (PROVIDER max_price) for an estimated token
# count of bytes / BYTES_PER_TOKEN. UTF-8 text, Cyrillic included, runs at 2 bytes per token or
# more, so this over-covers a request that is billed in full and never prices a cached prefix as new
# input. The reservation lasts only until the response's real cost is known (Budget.settle), so the
# per-attempt cap judges settled real spend plus the calls in flight.
BYTES_PER_TOKEN = 2
CEILING_PRICE = PROVIDER["max_price"]
TOOL_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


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


def _record(event, **fields):
    line = _json({"event": event, **fields}).decode()
    with LOCK:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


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


def _generation_request(body, max_messages=MAX_MESSAGES):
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
    filtered = _base_request(selected_messages, min(MAX_OUTPUT, output_tokens), stream=True)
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


def _base_request(messages, max_tokens, *, stream):
    return {"model": MODEL, "provider": PROVIDER, "messages": messages, "max_tokens": max_tokens,
            "stream": stream, "thinking": {"type": "disabled"}}


def ceiling_reservation(size, max_tokens):
    return (((size + 4096) / BYTES_PER_TOKEN) * CEILING_PRICE["prompt"] + max_tokens * CEILING_PRICE["completion"]) / 1_000_000


class Budget:
    """Cover the in-flight calls at an estimated cost until their real cost is known.

    With the models file's listed prices a request is reserved at the highest listed price of the pinned providers;
    without them, or after a settlement above a reservation, at the ceiling price (`max_price`)."""

    def __init__(self, limit, max_requests, prices=None, rows=False):
        self.limit = limit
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
        ceiling = ceiling_reservation(size, max_tokens)
        with self.lock:
            if self.prices is None or self.short:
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


def _remaining(deadline):
    amount = deadline - time.monotonic()
    if amount <= 0:
        raise RuntimeError("timeout")
    return min(MAX_IO_SECONDS, amount)


def _request(key, raw, deadline):
    connection = http.client.HTTPSConnection("openrouter.ai", timeout=_remaining(deadline))
    try:
        connection.request("POST", "/api/v1/messages", raw, {
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        })
        return connection, connection.getresponse()
    except BaseException:
        connection.close()
        raise


def _read(response, deadline):
    data = bytearray()
    while len(data) <= MAX_RESPONSE:
        _remaining(deadline)
        part = response.read1(min(65536, MAX_RESPONSE + 1 - len(data)))
        if not part:
            return json.loads(data)
        data.extend(part)
    raise ValueError("response_size")


class Call:
    """Record only allowlisted response attributes and bounded usage counters."""

    def __init__(self, key, payload, budget, deadline, role, session=None, max_bytes=MAX_BYTES):
        self.key = key
        self.deadline = deadline
        self.budget = budget
        self.raw = _json(payload)
        if len(self.raw) > max_bytes:
            raise ValueError("size")
        self.role = role
        self.max_tokens = payload["max_tokens"]
        self.request, self.upper, self.ceiling, self.basis = budget.reserve(len(self.raw), self.max_tokens, self.role)
        self.status = None
        self.provider = None
        self.usage = {}
        self.stop_reason = None
        self.complete = False
        if not budget.rows:      # a `rows` budget has written the row itself, while it held its lock (part I-4)
            _record("request", role=self.role, request=self.request, request_bytes=len(self.raw),
                    max_tokens=self.max_tokens, charged_upper_usd=self.upper, basis=self.basis)

    def open(self):
        connection, response = _request(self.key, self.raw, self.deadline)
        self.status = response.status
        return connection, response

    def observe(self, value):
        row = _object(value)
        for holder in (row, _object(row.get("message"))):
            claimed = holder.get("provider")
            if claimed is not None:
                provider = _provider(claimed)
                if provider is None or self.provider not in (None, provider):
                    raise RuntimeError("provider")
                self.provider = provider
            self.usage.update({key: amount for key, amount in _object(holder.get("usage")).items()
                               if key in ("input_tokens", "output_tokens", "cost", "cache_read_input_tokens")
                               and amount is not None})
            delta = _object(holder.get("delta"))
            if isinstance(delta.get("stop_reason"), str):
                self.stop_reason = delta["stop_reason"]
            if isinstance(holder.get("stop_reason"), str):
                self.stop_reason = holder["stop_reason"]

    def finish(self):
        cost = _number(self.usage.get("cost")) if self.complete else None
        short = self.budget.settle(self.upper, cost, self.ceiling, self.basis)
        if short:
            _record("reservation_short", role=self.role, request=self.request, cost_usd=cost, reserved_usd=self.upper)
        _record("outcome", role=self.role, request=self.request, status=self.status,
                provider=self.provider, cost_usd=cost,
                charged_upper_usd=(self.ceiling if cost is None else cost), reserved_usd=self.upper,
                request_bytes=len(self.raw), max_tokens=self.max_tokens,
                input_tokens=_count(self.usage.get("input_tokens")),
                cached_tokens=_usage_cached(self.usage), total_input_tokens=_total_input(self.usage),
                output_tokens=_count(self.usage.get("output_tokens")),
                output_capped=self.stop_reason == "max_tokens")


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


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, status, reason, permanent=False, recorded=False):
        if not recorded:
            _record("denied", role="generation", reason=reason, status=status, permanent=permanent)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        kind = "invalid_request_error" if status == 400 and permanent else "api_error"
        self.wfile.write(_json({"type": "error", "error": {"type": kind, "message": reason}}))

    def do_POST(self):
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
            payload = _generation_request(json.loads(raw), self.server.max_messages)
            if self.server.first_request():
                names = {tool["name"] for tool in payload.get("tools", [])}
                if not self.server.required_tools <= names:
                    return self._reply(400, "tools", True)
            if self.server.session_id is not None:
                payload["session_id"] = self.server.session_id
            call = Call(self.server.key, payload, self.server.budget, self.server.deadline, "generation",
                        max_bytes=self.server.request_max_bytes)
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
            return
        reply_started = False
        try:
            connection, response = call.open()
            with response:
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
        except (OSError, ValueError, RuntimeError, http.client.HTTPException):
            if not reply_started:
                return self._reply(502, "upstream")
            _record("denied", role="generation", reason="upstream_stream")
        finally:
            if call.status is not None:
                connection.close()
            call.finish()

    def _stream(self, response, call):
        total = 0
        while total <= MAX_STREAM:
            _remaining(call.deadline)
            line = response.readline(min(65537, MAX_STREAM + 1 - total))
            if not line:
                return
            total += len(line)
            if len(line) > 65536 or total > MAX_STREAM:
                raise ValueError("response_size")
            if line.startswith(b"data: ") and line.strip() != b"data: [DONE]":
                event = json.loads(line[6:])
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
                 request_max_bytes=None, max_requests=None, max_messages=None):
        self.key = key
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
                             MAX_GENERATION_REQUESTS if max_requests is None else max_requests, prices, rows=True)
        self._threads_available = threading.BoundedSemaphore(12)
        super().__init__(SOCKET, Handler)

    def first_request(self):
        """True once, for the attempt's first well-formed request: the tools check is made on that request alone."""
        with self._first_lock:
            first, self._first = self._first, False
            return first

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


def _review(key, deadline, prompt):
    payload = _base_request([{"role": "user", "content": prompt}], REVIEW_OUTPUT, stream=False)
    call = Call(key, payload, Budget(REVIEW_LIMIT, 1), deadline, "review")
    try:
        connection, response = call.open()
        try:
            with response:
                if response.status != 200:
                    raise RuntimeError("upstream")
                value = _read(response, deadline)
                call.observe(value)
                call.complete = True
                if value.get("stop_reason") != "end_turn":
                    raise RuntimeError("review_incomplete")
                blocks = value.get("content")
                if not isinstance(blocks, list) or not blocks or any(
                    not isinstance(block, dict) or block.get("type") != "text"
                    or not isinstance(block.get("text"), str) for block in blocks
                ):
                    raise RuntimeError("review_shape")
                _record("result", text="".join(block["text"] for block in blocks))
        finally:
            connection.close()
    finally:
        call.finish()


def _structure(key, deadline, prompt):
    """SPEC-093, part 2: `_review`'s single call, not streamed, for the section map; reserved at the ceiling price."""
    payload = _base_request([{"role": "user", "content": prompt}], STRUCTURE_OUTPUT, stream=False)
    call = Call(key, payload, Budget(STRUCTURE_LIMIT, 1), deadline, "structure")
    try:
        connection, response = call.open()
        try:
            with response:
                if response.status != 200:
                    raise RuntimeError("upstream")
                value = _read(response, deadline)
                call.observe(value)
                call.complete = True
                if value.get("stop_reason") != "end_turn":
                    raise RuntimeError("review_incomplete")
                blocks = value.get("content")
                if not isinstance(blocks, list) or not blocks or any(
                    not isinstance(block, dict) or block.get("type") != "text"
                    or not isinstance(block.get("text"), str) for block in blocks
                ):
                    raise RuntimeError("review_shape")
                _record("result", text="".join(block["text"] for block in blocks))
        finally:
            connection.close()
    finally:
        call.finish()


def _bootstrap(argv):
    raw = sys.stdin.buffer.readline(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not raw.endswith(b"\n"):
        raise RuntimeError("input")
    control = json.loads(raw)
    key, seconds = control["key"], control["seconds"]
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,512}", key):
        raise RuntimeError("key")
    if type(seconds) not in (int, float) or not 0 < seconds <= 720:
        raise RuntimeError("timeout")
    session_id = control.get("session_id")
    if session_id is not None and (not isinstance(session_id, str) or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", session_id)):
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
    if argv == ["generation"]:
        with UnixServer(key, deadline, session_id, prices, tools, **({} if limit is None else {"limit": limit}),
                        **passes) as server:
            os.chmod(SOCKET, 0o666)
            _record("ready")
            server.timeout = .25
            while time.monotonic() < deadline:
                server.handle_request()
    elif argv == ["review"] and isinstance(control.get("prompt"), str):
        _review(key, deadline, control["prompt"])
    elif argv == ["structure"] and isinstance(control.get("prompt"), str):
        _structure(key, deadline, control["prompt"])
    else:
        raise RuntimeError("mode")


if __name__ == "__main__":
    try:
        _bootstrap(sys.argv[1:])
    except (KeyError, OSError, TypeError, ValueError, RuntimeError, http.client.HTTPException) as error:
        reason = str(error)
        _record("error", reason=reason if reason in {
            "budget", "input", "key", "mode", "provider", "requests", "review_incomplete", "review_shape",
            "size", "timeout", "upstream",
        } else "transport")
        raise SystemExit(1) from None
