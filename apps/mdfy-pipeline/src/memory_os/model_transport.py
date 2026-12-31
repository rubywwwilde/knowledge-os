"""One bounded Chat Completions exchange. The parent enforces a wall-clock deadline."""

from contextvars import ContextVar
import http.client
import json
import os
import signal
import socket
import re
import ssl
import sys
from time import monotonic
from urllib.parse import urlsplit


MAX_RESPONSE = 512 * 1024
# The client's own user agent, sent to every provider (SPEC-064, sixth amendment): it names the product, never a machine or a library.
USER_AGENT = "knowledge-os/1.0"
SESSION_HEADER_FORM = re.compile(r"x-[a-z0-9-]{1,40}")
SESSION_FORM = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
# How often the child checks that its owner is alive and its own deadline holds. A constant of the
# code, fed by no setting or request field.
OWNER_CHECK_SECONDS = 0.5
# The closed codes a streamed call can end with beside today's (SPEC-072); the parent adds `parent_timeout`.
STALL_ENDS = ("first_content_stall", "silence_stall", "reasoning_stall")
CHILD_ENDS = frozenset(STALL_ENDS + ("answer_limit", "deadline"))
# A delta that carries one of these as a non-empty string is progress; SSE comments, empty and role-only
# deltas are not.
PROGRESS_KEYS = ("content", "refusal", "reasoning", "reasoning_content")


class Stopped(Exception):
    """A streamed call the child ends by its own rule: `code` is a member of `CHILD_ENDS`."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


# What the timer of a streamed call looks at: set by `stream_exchange`, read by the timer in `main`.
watch = {"on": False, "sent": 0.0, "last": None, "first": 0, "silence": 0, "reasoning": None, "answered": False}


def progress_valid(limits):
    if limits is None:
        return True
    numbers = all(type(limits[key]) in (int, float) and limits[key] > 0 for key in ("first", "silence"))
    optional = all(limits.get(key) is None or (type(limits[key]) is int and limits[key] > 0)
                   for key in ("answer", "response"))
    guard = limits.get("reasoning") is None or (type(limits["reasoning"]) in (int, float) and limits["reasoning"] > 0)
    return type(limits) is dict and numbers and optional and guard


def session_valid(request):
    """`session_header` and `session` come together or not at all, each in its form."""
    header, session = request.get("session_header"), request.get("session")
    if header is None and session is None:
        return True
    return (type(header) is str and type(session) is str and bool(SESSION_HEADER_FORM.fullmatch(header))
            and bool(SESSION_FORM.fullmatch(session)))


def check_request(request):
    """A request from our own parent that cannot be parsed is not a model's bad answer."""
    try:
        endpoint = urlsplit(request["endpoint"])
        valid = (endpoint.scheme in ("http", "https") and bool(endpoint.hostname)
                 and type(request["payload"]) is dict and type(request["payload"]["model"]) is str
                 and type(request["key"]) is str and isinstance(request["timeout"], (int, float))
                 and endpoint.port != 0 and progress_valid(request.get("progress")) and session_valid(request))
    except (KeyError, TypeError, ValueError, AttributeError):
        valid = False
    if not valid:
        raise RequestInvalid()


class RequestInvalid(Exception):
    """The request on standard input is not one this transport can send."""


def progress_of(delta):
    return any(type(delta.get(key)) is str and delta[key] for key in PROGRESS_KEYS)


def iter_lines(response, first):
    """The lines of a body, read in chunks (so a stall or a trickle is seen), starting with the bytes `first`
    already read. A line longer than the response limit is yielded as it is, for the caller to refuse."""
    buffer = first
    while True:
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            yield line
        if len(buffer) > MAX_RESPONSE:
            yield buffer
            return
        chunk = response.read1(65536)
        if not chunk:
            break
        buffer += chunk
    if buffer:
        yield buffer


def stream_exchange(request, response, limits, first=b""):
    """Read a streamed Chat Completions answer. Progress is a content, refusal or reasoning delta; the
    timer in `main` ends the call by `watch` when there is none for too long. The answer is the
    concatenation of the content deltas, and its end is mapped as the single exchange maps it."""
    content, size, refusal, finish = [], 0, False, None
    answer_limit, response_limit = limits.get("answer"), limits.get("response")
    try:
        for line in iter_lines(response, first):
            if len(line) > MAX_RESPONSE:
                return {"error": "model_response_limit"}
            line = line.strip()
            if not line.startswith(b"data:"):
                continue  # a comment or another SSE field: not progress
            data = line[5:].strip()
            if data == b"[DONE]":
                break
            chunk = json.loads(data.decode("utf-8"))
            if type(chunk) is not dict:
                return {"error": "model_answer_invalid"}
            if "error" in chunk:
                return {"error": "model_refused"}
            choices = chunk.get("choices")
            if not choices:
                continue  # for example a trailing usage chunk
            choice = choices[0]
            delta = choice.get("delta") or {}
            if progress_of(delta):
                watch["last"] = monotonic()
            if any(type(delta.get(key)) is str and delta[key] for key in ("content", "refusal")):
                watch["answered"] = True  # answer content has begun: the reasoning guard is done
            if type(delta.get("content")) is str and delta["content"]:
                content.append(delta["content"])
                size += len(delta["content"]) if response_limit is None else len(delta["content"].encode())
                if response_limit is None and answer_limit is not None and size > answer_limit:
                    return {"error": "model_answer_truncated", "child_end": "answer_limit"}
                if response_limit is not None and size > response_limit:
                    return {"error": "model_response_limit"}
            if type(delta.get("refusal")) is str and delta["refusal"]:
                refusal = True
            if choice.get("finish_reason") is not None:
                finish = choice["finish_reason"]
                break
    finally:
        watch["on"] = False
    if finish is None:
        return {"error": "model_answer_invalid"}
    if finish != "stop" or refusal:
        if finish == "length" and not refusal:
            return {"error": "model_answer_truncated"}
        return {"error": "model_refused"}
    return {"content": "".join(content)}


# Private to this transport invocation. The adapter may witness the identity at
# connection.request. The model sees only the original payload and headers.
_receipt = ContextVar("receipt", default=None)


def current_attempt_id():
    receipt = _receipt.get()
    return receipt["attempt_id"] if receipt is not None else None


def exchange(request):
    check_request(request)
    speech = request.get("speech")
    if speech is not None and (request["endpoint"], request["payload"]["model"]) != (
            speech["endpoint"], speech["model"]):
        return {"error": "speech_recipient_mismatch"}
    endpoint = urlsplit(request["endpoint"])
    client = http.client.HTTPSConnection if endpoint.scheme == "https" else http.client.HTTPConnection
    connection = client(endpoint.hostname, endpoint.port, timeout=request["timeout"])
    limits = request.get("progress")
    if limits is not None:
        watch.update(on=True, sent=monotonic(), last=None, first=limits["first"], silence=limits["silence"],
                     reasoning=limits.get("reasoning"), answered=False)
    try:
        headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
        if request.get("session_header"):
            headers[request["session_header"]] = request["session"]
        if request["key"]:
            headers["Authorization"] = "Bearer " + request["key"]
        body = json.dumps(request["payload"], ensure_ascii=False).encode()
        receipt = _receipt.get()
        if receipt is not None:
            receipt["dispatched"] = True
        connection.request("POST", endpoint.path.rstrip("/") + "/chat/completions", body, headers)
        response = connection.getresponse()
        if receipt is not None and 100 <= response.status <= 599:
            receipt["http_status"] = response.status
        if speech is not None and 300 <= response.status < 400:
            return {"error": "speech_redirect_refused"}
        if response.status != 200:
            # SPEC-327 B2: a busy or broken endpoint (429, 500 and above) is an outage, not a refusal of this picture.
            return {"error": "model_unavailable" if response.status == 429 or response.status >= 500 else
                    "model_key_refused" if response.status == 401 else "model_refused"}
        if limits is None:
            data = response.read(MAX_RESPONSE + 1)
        else:
            first = b""
            if "text/event-stream" not in (response.getheader("Content-Type") or "").lower():
                # Not declared as a stream: the first bytes tell. A body that starts with `data:` is a stream
                # (some servers declare another type; any SSE field line or comment opens one); anything else is one
                # complete completion, read in chunks so that the first-content and silence limits still judge its
                # bytes (SPEC-072). The headers are no progress: the first-content limit runs until the first body
                # byte. That byte is progress, and from it the silence limit judges the chunks that follow.
                first = response.read1(65536)
                if not first.lstrip().startswith((b"data:", b":", b"event:", b"id:")):
                    if first:
                        watch["last"] = monotonic()
                    watch["answered"] = bool(first)  # a complete completion is no stream of reasoning
                    chunks, total = [first], len(first)
                    while total <= MAX_RESPONSE:
                        chunk = response.read1(65536)
                        if not chunk:
                            break
                        watch["last"] = monotonic()
                        watch["answered"] = True
                        chunks.append(chunk)
                        total += len(chunk)
                    data = b"".join(chunks)
                    first = None
            if first is not None:
                return stream_exchange(request, response, limits, first)
        if len(data) > MAX_RESPONSE:
            return {"error": "model_response_limit"}
        completion = json.loads(data.decode("utf-8"))
        if receipt is not None and isinstance(completion, dict) and isinstance(completion.get("usage"), dict):
            receipt["usage"] = completion["usage"]      # what the call cost, whatever became of its answer (`page_spend`)
        choice = completion["choices"][0]
        message = choice["message"]
        if choice.get("finish_reason") != "stop" or message.get("refusal"):
            # A reply cut at the output limit is told from a refusal.
            if choice.get("finish_reason") == "length" and not message.get("refusal"):
                return {"error": "model_answer_truncated"}
            return {"error": "model_refused"}
        if not isinstance(message["content"], str):
            return {"error": "model_answer_invalid"}
        return {"content": message["content"]}
    finally:
        watch["on"] = False
        connection.close()


def transport_error(error):
    """The closed code of an unreachable endpoint's failure class; never a message or an address."""
    if isinstance(error, socket.gaierror):
        return "dns"
    if isinstance(error, ConnectionRefusedError):
        return "refused"
    if isinstance(error, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return "reset"
    if isinstance(error, ssl.SSLError):
        return "tls"
    if isinstance(error, http.client.HTTPException):
        return "http_protocol"
    return "os_error"


def finish(result):
    """Write a complete result and leave with status 0: the timer and the alarm signal are put
    away first, so nothing of the child's own can end it between the result and its exit."""
    if hasattr(signal, "setitimer"):
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, signal.SIG_IGN)
    json.dump(result, sys.stdout)
    sys.stdout.flush()


def main():
    receipt = {}
    try:
        try:
            request = json.load(sys.stdin)
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise RequestInvalid() from None
        if type(request) is not dict:
            raise RequestInvalid()
        attempt = request.get("attempt_id")
        if isinstance(attempt, str) and SESSION_FORM.fullmatch(attempt):
            receipt = {"attempt_id": attempt, "dispatched": False}
        check_request(request)
        limits = request.get("progress")
        if ("parent_pid" in request or limits is not None) and hasattr(signal, "setitimer"):
            # A killed service cannot reap its transport. Keep the same deadline in the child
            # and close the socket promptly if the owning worker disappears. A streamed call
            # also judges its progress here, on a finer beat.
            parent_pid = request.get("parent_pid")
            deadline = monotonic() + request["timeout"]
            beat = OWNER_CHECK_SECONDS if limits is None else min(
                OWNER_CHECK_SECONDS, max(0.02, limits["silence"] / 5))
            def check_owner(signum, frame):
                now = monotonic()
                if parent_pid is not None and os.getppid() != parent_pid:
                    os._exit(1)
                if watch["on"]:
                    if now >= deadline:
                        raise Stopped("deadline")
                    if watch["last"] is None and now - watch["sent"] > watch["first"]:
                        raise Stopped("first_content_stall")
                    if watch["last"] is not None and now - watch["last"] > watch["silence"]:
                        raise Stopped("silence_stall")
                    if (watch["reasoning"] is not None and not watch["answered"]
                            and now - watch["sent"] > watch["reasoning"]):
                        raise Stopped("reasoning_stall")  # reasoning counts as progress, but never as an answer
                elif now >= deadline:
                    os._exit(1)
            signal.signal(signal.SIGALRM, check_owner)
            signal.setitimer(signal.ITIMER_REAL, beat, beat)
            check_owner(None, None)
        with _receipt.set(receipt or None):
            result = exchange(request)
    except RequestInvalid:
        result = {"error": "model_request_invalid"}
    except Stopped as stop:
        result = {"error": "model_timeout", "child_end": stop.code}
    except TimeoutError:
        result = {"error": "model_timeout"}
    except (OSError, http.client.HTTPException) as error:
        result = {"error": "model_unreachable", "transport_error": transport_error(error)}
    except (KeyError, IndexError, ValueError, TypeError, AttributeError, RecursionError):
        result = {"error": "model_answer_invalid"}
    finish({**result, **receipt})


if __name__ == "__main__":
    main()
