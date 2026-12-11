"""The graph's trusted, fixed-recipient inference broker for one Harness attempt (SPEC-089 "Runtime").

It runs alone in a trusted container, stdlib only (this file is mounted as `/carrier.py` and run with `python3`). The worker reaches it
through a unix socket in a shared volume and nothing else. It forwards inference requests to OpenRouter for one model and the
provider object below, rebuilds every request (reasoning off, `temperature` 0, at most 16,384 output tokens), refuses hosted tools and
other models, and writes one JSON line per event to standard output: never a body, never the key.

Three caps hold for every request of the pass, the lead's and every child's: the control's `requests` (1 to 4,000, a guard against a broken
counter), the control's `limit` (USD, above 0 and at most 1.00) reserved at the provider's price ceiling (`budget`), and 16 MiB for one
request (`size`; a memory bound of this process, not a limit on reading). Money and time are the bounds that matter (SPEC-096 Amendment (f)).

A refusal is permanent or for now (SPEC-095's C1). A permanent one (`requests`, `size`, or `budget` when the money already settled plus this
request's reservation passes the limit) is recorded as a `stop` event with its reason and a `denied` row with `permanent` true; the runner
stops the worker at once, and the broker answers every later request with that refusal (HTTP 400, the bare reason) without forwarding it. A
`budget` refusal caused only by requests still in flight is for now: HTTP 429, a `denied` row with `permanent` false, no `stop` event and no
latch, so that the Harness's own retry can succeed once the request in flight has settled (SPEC-096 part 7). Every such refusal
writes its own row (the host counts them and logs the first of a run). Every row is written under one lock (the budget's), in the order of the decisions, as one write.
"""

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
MAX_BYTES = 384 * 1024                          # the control line `_bootstrap` reads; no longer the size of a request
MAX_OUTPUT = 16384
MAX_RESPONSE = 512 * 1024                       # kept for the pin only: the graph's broker has no reply that is not a stream (`MAX_STREAM` bounds it)
MAX_STREAM = 4 * 1024 * 1024                    # a streamed reply: 16,384 one-token events fit (Enrich's, F12)
MAX_ERROR_BODY = 16 * 1024
CONTEXT_REFUSAL = "context_length_exceeded"     # R6: what the pinned adapter maps to CONTEXT_WINDOW_EXCEEDED
CONTEXT_WORDS = ("context_length_exceeded", "context length", "context window", "context_length")
PROVIDERS = {"wafer", "deepinfra"}
MAX_IO_SECONDS = 45
BYTES_PER_TOKEN = 2
TEMPERATURE = 0
THINKING = "disabled"
QUOTA_CODES = ("insufficient_quota", "billing_hard_limit_reached", "credit_balance_exhausted")
SOCKET = "/broker/generation.sock"
UPSTREAM = ("openrouter.ai", 443, True)     # host, port, https; a test points it at a local server


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


LOCK = threading.RLock()                        # one lock for the budget and the log: a row is written in the order the decision was made


def _record(event, **fields):
    line = _json({"event": event, **fields}).decode()
    with LOCK:
        sys.stdout.write(line + "\n")              # one write, so that two threads never interleave a line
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


def _generation_request(body):
    """The request the broker forwards, rebuilt from what the worker sent, or `ValueError(reason)`."""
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
        selected_messages.append({"role": row["role"], "content": _content(row.get("content"), allowed_tools)})
    output_tokens = body.get("max_tokens", MAX_OUTPUT)
    if type(output_tokens) is not int or output_tokens < 1:
        raise ValueError("shape")
    filtered = {"model": MODEL, "provider": PROVIDER, "messages": selected_messages,
                "max_tokens": min(MAX_OUTPUT, output_tokens), "stream": True, "thinking": {"type": "disabled"},
                "temperature": TEMPERATURE}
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


class Capped(Exception):
    """A cap refusal: `reason` is `requests`, `share` (Amendment (h)), `budget` or `size`. `permanent` is false only for a `budget` refusal caused by requests in flight."""

    def __init__(self, reason, permanent=True):
        super().__init__(reason)
        self.reason = reason
        self.permanent = permanent


class Budget:
    """The attempt's caps. A request is reserved at the provider's ceiling price until its real cost is known."""

    def __init__(self, limit, max_requests, share=None):    # the pass's own caps, always the control's: no default carries an older spec's caps
        self.limit = limit                      # the caps' budget: settled spend and reservations are held under it
        self.max_requests = max_requests
        self.share = share                      # SPEC-096 Amendment (h): the pass's own share, held on settled spend only (the control always gives it)
        self.charged = 0.                   # settled spend and the reservations of requests in flight
        self.settled = 0.                   # settled spend only
        self.requests = 0
        self.stopped = None
        self.lock = LOCK

    @staticmethod
    def upper_for(size, max_tokens):
        return (((size + 4096) / BYTES_PER_TOKEN) * .30 + max_tokens * 1.20) / 1_000_000

    def check(self, size):
        """Whether a request of `size` bytes can never be reserved, at its least price (one output token): a permanent `Capped`, else `None`. It
        reserves, writes and counts nothing, and a for-now answer is left to the rebuilt request after the body is read (a refusal before
        the body is read would reach a worker still sending as a reset, not as the 429)."""
        return self.reserve(size, 1, commit=False)

    def reserve(self, size, max_tokens, row=None, commit=True):
        """Reserves, or raises `Capped`. The `request` row (with the fields of `row`) is written under the lock, so that the rows of the
        log come in the order of the decisions."""
        upper = self.upper_for(size, max_tokens)
        with self.lock:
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


def _remaining(deadline):
    amount = deadline - time.monotonic()
    if amount <= 0:
        raise RuntimeError("timeout")
    return min(MAX_IO_SECONDS, amount)


def _request(key, raw, deadline):
    host, port, secure = UPSTREAM
    cls = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    connection = cls(host, port, timeout=_remaining(deadline))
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


def _quota(body):
    try:
        error = json.loads(body)["error"]
        return error.get("code") in QUOTA_CODES or error.get("type") in QUOTA_CODES
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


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


class Call:
    """Records only allowlisted response attributes and bounded counters; never a body."""

    def __init__(self, key, payload, budget, deadline):
        self.key = key
        self.deadline = deadline
        self.budget = budget
        self.raw = _json(payload)
        if len(self.raw) > PASSES_REQUEST_MAX_BYTES:
            raise Capped("size")
        self.request, self.upper = budget.reserve(len(self.raw), payload["max_tokens"], {
            "request_bytes": len(self.raw), "temperature": payload["temperature"], "thinking": payload["thinking"]["type"]})
        self.status = None
        self.provider = None
        self.usage = {}
        self.complete = False
        self.quota = False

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
                               if key in ("input_tokens", "output_tokens", "cost") and amount is not None})

    def finish(self):
        cost = _number(self.usage.get("cost")) if self.complete else None
        self.budget.settle(self.upper, cost)
        _record("outcome", request=self.request, status=self.status, provider=self.provider, cost_usd=cost,
                charged_upper_usd=(self.upper if cost is None else cost), reserved_usd=self.upper,
                input_tokens=_count(self.usage.get("input_tokens")), output_tokens=_count(self.usage.get("output_tokens")),
                quota=self.quota)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, status, reason, record=True, kind="api_error"):
        if record:
            _record("denied", reason=reason, status=status)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(_json({"type": "error", "error": {"type": kind, "message": reason}}))

    def _capped(self, reason, permanent=True):
        """A permanent refusal latches, is recorded as the pass's `stop` and answers HTTP 400 with the bare reason (Enrich's way); one for now
        (`budget`, requests in flight) answers HTTP 429, latches nothing and writes no `stop`."""
        if permanent:
            stopped = self.server.budget.stop(reason)
            if not self.server.announced:
                self.server.announced = True
                _record("stop", reason=stopped)
            _record("denied", reason=stopped, status=400, permanent=True)
            return self._reply(400, stopped, record=False, kind="invalid_request_error")
        return self._reply(429, reason, record=False)             # its `denied` row was written under the budget's lock

    def do_POST(self):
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
            payload = _generation_request(json.loads(raw))
            call = Call(self.server.key, payload, self.server.budget, self.server.deadline)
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
        reply_started = False
        connection = None
        try:
            connection, response = call.open()
            with response:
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
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                reply_started = True
                self._stream(response, call)
        except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
            if str(error) == "provider":
                _record("denied", reason="provider", status=502)
            if not reply_started:
                return self._reply(502, "upstream", record=False)
            # a stream past MAX_STREAM has its own reason, so that the log tells it from a broken stream (F12)
            _record("denied", reason="response_size" if str(error) == "response_size" else "upstream_stream", status=502)
        finally:
            if connection is not None:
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
            if total > MAX_STREAM or len(line) > 65536:     # the total and one line are the same bound, told from a broken stream (F12)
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

    def __init__(self, key, deadline, budget, path=None):
        self.key = key
        self.deadline = deadline
        self.budget = budget
        self.announced = False
        self._threads_available = threading.BoundedSemaphore(12)
        super().__init__(path or SOCKET, Handler)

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


def _bootstrap(argv):
    raw = sys.stdin.buffer.readline(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not raw.endswith(b"\n"):
        raise RuntimeError("input")
    control = json.loads(raw)
    key, seconds = control["key"], control["seconds"]
    limit, requests, share = control.get("limit"), control.get("requests"), control.get("share")
    if (type(limit) not in (int, float) or not 0 < limit <= LIMIT_CEILING or not math.isfinite(limit)
            or type(share) not in (int, float) or not 0 < share <= LIMIT_CEILING or not math.isfinite(share)
            or type(requests) is not int or not 1 <= requests <= REQUESTS_CEILING):
        raise RuntimeError("input")
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,512}", key):
        raise RuntimeError("key")
    if type(seconds) not in (int, float) or not 0 < seconds <= 720:
        raise RuntimeError("timeout")
    deadline = time.monotonic() + seconds
    if argv == ["generation"]:
        with UnixServer(key, deadline, Budget(float(limit), requests, float(share))) as server:
            os.chmod(SOCKET, 0o666)
            _record("ready")
            server.timeout = .25
            while time.monotonic() < deadline:
                server.handle_request()
    else:
        raise RuntimeError("mode")


if __name__ == "__main__":
    try:
        _bootstrap(sys.argv[1:])
    except (KeyError, OSError, TypeError, ValueError, RuntimeError, http.client.HTTPException) as error:
        reason = str(error)
        _record("error", reason=reason if reason in {"input", "key", "mode", "timeout"} else "transport")
        raise SystemExit(1) from None
