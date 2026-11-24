"""One bounded Chat Completions exchange. The parent enforces a wall-clock deadline."""

import http.client
import json
import os
import signal
import socket
import ssl
import sys
from time import monotonic
from urllib.parse import urlsplit


MAX_RESPONSE = 512 * 1024
# How often the child checks that its owner is alive and its own deadline holds. A constant of the
# code, fed by no setting or request field.
OWNER_CHECK_SECONDS = 0.5


def check_request(request):
    """A request from our own parent that cannot be parsed is not a model's bad answer."""
    try:
        endpoint = urlsplit(request["endpoint"])
        valid = (endpoint.scheme in ("http", "https") and bool(endpoint.hostname)
                 and type(request["payload"]) is dict and type(request["payload"]["model"]) is str
                 and type(request["key"]) is str and isinstance(request["timeout"], (int, float))
                 and endpoint.port != 0)
    except (KeyError, TypeError, ValueError, AttributeError):
        valid = False
    if not valid:
        raise RequestInvalid()


class RequestInvalid(Exception):
    """The request on standard input is not one this transport can send."""


def exchange(request):
    check_request(request)
    speech = request.get("speech")
    if speech is not None and (request["endpoint"], request["payload"]["model"]) != (
            speech["endpoint"], speech["model"]):
        return {"error": "speech_recipient_mismatch"}
    endpoint = urlsplit(request["endpoint"])
    client = http.client.HTTPSConnection if endpoint.scheme == "https" else http.client.HTTPConnection
    connection = client(endpoint.hostname, endpoint.port, timeout=request["timeout"])
    try:
        headers = {"Content-Type": "application/json"}
        if request["key"]:
            headers["Authorization"] = "Bearer " + request["key"]
        connection.request("POST", endpoint.path.rstrip("/") + "/chat/completions",
                           json.dumps(request["payload"], ensure_ascii=False).encode(), headers)
        response = connection.getresponse()
        if speech is not None and 300 <= response.status < 400:
            return {"error": "speech_redirect_refused"}
        if response.status != 200:
            return {"error": "model_refused"}
        data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE:
            return {"error": "model_response_limit"}
        completion = json.loads(data.decode("utf-8"))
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
    try:
        try:
            request = json.load(sys.stdin)
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise RequestInvalid() from None
        if type(request) is not dict:
            raise RequestInvalid()
        check_request(request)
        if "parent_pid" in request and hasattr(signal, "setitimer"):
            # A killed service cannot reap its transport. Keep the same deadline in the child
            # and close the socket promptly if the owning worker disappears.
            parent_pid = request["parent_pid"]
            deadline = monotonic() + request["timeout"]
            def check_owner(signum, frame):
                if os.getppid() != parent_pid or monotonic() >= deadline:
                    os._exit(1)
            signal.signal(signal.SIGALRM, check_owner)
            signal.setitimer(signal.ITIMER_REAL, OWNER_CHECK_SECONDS, OWNER_CHECK_SECONDS)
            check_owner(None, None)
        result = exchange(request)
    except RequestInvalid:
        result = {"error": "model_request_invalid"}
    except TimeoutError:
        result = {"error": "model_timeout"}
    except (OSError, http.client.HTTPException) as error:
        result = {"error": "model_unreachable", "transport_error": transport_error(error)}
    except (KeyError, IndexError, ValueError, TypeError, RecursionError):
        result = {"error": "model_answer_invalid"}
    finish(result)


if __name__ == "__main__":
    main()
