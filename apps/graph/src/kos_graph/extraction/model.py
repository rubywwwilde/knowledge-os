"""The model: its configuration and refusals, the one request, retries, the schema retry and the checking injection (SPEC-069, steps 1, 8, 9).

The job and its key come from the instance's models file through the pipeline's `model_config.py`, loaded by its path as
search loads it, and nowhere else. Nothing here prints a key, a path or a variable's name. The call is one chat completion
to `<base_url>/chat/completions` of the job's own `base_url` (SPEC-069 amendment 26, rev 2: the models file names the provider and the model, this module names none): no proxy, no redirect.
The deadline bounds the whole call (amendment 31): the caller waits on a worker thread for 240 s (585 s for a local recipient, SPEC-327 B0) at most and then shuts the worker's socket down;
every request caps its answer at `MAX_ANSWER_TOKENS`; a timeout is not retried.
A `local` job (amendment 30) may be `http` or `https` on a loopback host with a key; a `cloud` job stays `https` on the default port.
"""

from __future__ import annotations

import hashlib
import http.client
import importlib.util
import json
import re
import socket
import ssl
import sys
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from kos_graph import fault, log
from kos_graph.errors import UsageError
from kos_graph.extraction import draft as draft_mod
from kos_graph.extraction import provider
from kos_graph.extraction.provider import current_attempt_id as current_attempt_id
from kos_graph.extraction import prompt as prompt_mod

SYSTEM_LINE = "You extract objects and links from one note. Reply with JSON only."   # as the winning runs sent it
DEADLINE_SECONDS = 240      # amendment 31: a call is over by then, whatever the server sends
LOCAL_DEADLINE_SECONDS = 585    # SPEC-327 B0: a local recipient is served slowly, not cut: the whole call, in the caller's thread and on the socket
MAX_ANSWER_TOKENS = 8192   # amendment 31: the cap on one answer, in every request
RETRY_DELAYS = (2, 8)
RETRY_AFTER_MAX = 30
ALLOWANCE_RETRY_AFTER_MAX = 60   # on an allowance provider (one that declares `drawn_allowance`) a `Retry-After` up to 60 s is a short wait (SPEC-096 amendment (j), j4)
ALLOWANCE_WAIT = 30              # the wait before the one resend of a first exhaustion signal
USER_AGENT = "knowledge-os/1.0"  # the client's own, to every provider (SPEC-064, sixth amendment)
MODULE_NAME = "kos_graph_model_config"
CONFIG_VARIABLE = "KOS_MODELS_CONFIG"
CHECKING_VARIABLE = "KOS_GRAPH_CHECKING"
REFUSAL_ORDER = ("model_not_configured", "key_missing", "base_url_not_https", "layer_not_allowed",
                 "prompt_not_filled")


class ConfigRefused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class ModelUnavailable(Exception):
    def __init__(self, reason: str = "model_unavailable"):
        super().__init__(reason)
        self.reason = reason


class ScheduledRouteRefused(ModelUnavailable):
    """A scheduled request lost its local route. End the command, even at a second look."""

    def __init__(self, record=None):
        super().__init__("scheduled_local_required")
        self.record = record


QUOTA_CODES = ("insufficient_quota", "billing_hard_limit_reached", "credit_balance_exhausted")
CAUSES = frozenset(QUOTA_CODES) | {"forbidden", "unauthorized", "invalid_api_key", "authentication_error",
                                   "rate_limit_exceeded", "rate_limit_error", "permission_error", "overloaded_error"}
QUOTA_TYPE = "insufficient_quota"
QUOTA_MESSAGE = "The model provider reports that this account has no credit; no further note was read."
ALLOWANCE_MESSAGE = ("The model provider reports that the subscription's allowance for this period is used up; it resets later; "
                     "no further note was read.")
ALLOWANCE_CODE = "allowance"


class QuotaExhausted(ModelUnavailable):
    """An answer of HTTP 429 whose error code says the account has no credit (SPEC-074 Amendment 3): not retried, not waited for; the
    note run ends `not_done` `quota_exhausted` and the command starts no further note run (exit 8)."""

    def __init__(self, attempt: int, code: str, record=None, status: int = 429, cause: str = "-"):
        super().__init__("quota_exhausted")
        self.attempt, self.code, self.record, self.status, self.cause = attempt, code, record, status, cause


def log_quota(error: QuotaExhausted, not_started: int) -> None:
    """The one event of a command that stopped for want of credit: the fixed sentence is its `message` field. `status` is 429 for
    a provider's 429 and 402 (SPEC-069 amendment 26), `code` the provider's error code (a numeric 402 for a 402)."""
    if error.code == ALLOWANCE_CODE:          # the provider's subscription allowance, with its own reason and sentence (SPEC-096 amendment (j), j4)
        log.event(10, "model", "MODEL_QUOTA_EXHAUSTED", attempt=error.attempt, status=error.status, code=error.code, cause=error.cause,
                  not_started=not_started, message=ALLOWANCE_MESSAGE, reason="allowance_exhausted", error_class="QuotaExhausted")
        return
    log.event(10, "model", "MODEL_QUOTA_EXHAUSTED", attempt=error.attempt, status=error.status, code=error.code, not_started=not_started,
              message=QUOTA_MESSAGE, reason="quota_exhausted", error_class="QuotaExhausted")


def stop_reason(error) -> str:
    """The reason a command's output line names for the quota that stopped it: `allowance_exhausted` for an exhausted subscription allowance,
    `quota_exhausted` for any other quota (SPEC-096 amendment (j), j4)."""
    return "allowance_exhausted" if getattr(error, "code", None) == ALLOWANCE_CODE else "quota_exhausted"


PROVIDER_REFUSED_AFTER = 2     # note runs in a row that end `provider_refused` before the command starts no further one


class ProviderRefused(ModelUnavailable):
    """An answer of HTTP 403 (a moderation flag, a guardrail, or an exhausted key or workspace budget; the provider does not
    tell them apart by code): not retried; the note run ends `not_done` `provider_refused` (SPEC-069 amendment 26)."""

    def __init__(self, attempt: int, record=None, status: int = 403):
        super().__init__("provider_refused")
        self.attempt, self.record, self.status = attempt, record, status


def log_provider_refused(not_started: int, status: int = 403) -> None:
    """The one event of a command that stopped after two note runs in a row ended `provider_refused`."""
    log.event(10, "model", "MODEL_PROVIDER_REFUSED_STOP", status=status, not_started=not_started, reason="provider_refused",
              error_class="ProviderRefused")


def in_flight_budget(response) -> bool:
    """The one passing 402: `error.metadata.limit_source` is `openrouter_in_flight_budget` and a `Retry-After` header is given."""
    try:
        source = json.loads(response.body.decode("utf-8", "replace"))["error"]["metadata"]["limit_source"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return source == "openrouter_in_flight_budget" and any(k.lower() == "retry-after" for k in response.headers)


def _quota_code(body: bytes) -> str | None:
    """The provider's code of a no-credit answer: its error `code` when one of `QUOTA_CODES`, else its `type` when that is
    `insufficient_quota` (SPEC-074 Amendment 3, live answer); None for any other 429."""
    try:
        error = json.loads(body.decode("utf-8", "replace"))["error"]
        code, kind = error.get("code"), error.get("type")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if code in QUOTA_CODES:
        return code
    return kind if kind == QUOTA_TYPE else None


def _cause(body: bytes) -> str:
    """The error body's `code` (a string), else its `type`, lower-cased and kept when it is an allowed code, else `-`; never the message."""
    try:
        error = json.loads(body.decode("utf-8", "replace"))["error"]
        value = error.get("code") if isinstance(error.get("code"), str) else error.get("type")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return "-"
    value = value.lower() if isinstance(value, str) else ""
    return value if value in CAUSES else "-"


def _retry_after_seconds(headers: dict):
    """The `Retry-After` header as an integer number of seconds, or None when it is absent or not a plain integer."""
    for name, value in headers.items():
        if name.lower() == "retry-after":
            text = str(value).strip()
            return int(text) if re.fullmatch(r"[0-9]{1,9}", text) else None
    return None


# ---- configuration (step 1) --------------------------------------------------------------------------------------


def module_path() -> Path:
    return Path(__file__).resolve().parents[4] / "mdfy-pipeline" / "src" / "memory_os" / "model_config.py"


def load_module(path: Path | None = None):
    """The models module, or None when it is missing, raises while it loads or lacks a function this module calls."""
    try:
        spec = importlib.util.spec_from_file_location(MODULE_NAME, path or module_path())
        module = importlib.util.module_from_spec(spec)
        sys.modules[MODULE_NAME] = module   # dataclasses look their module up here
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(MODULE_NAME, None)
            return None
        if not all(callable(getattr(module, n, None)) for n in ("extract_graph_job", "resolve_key", "extract_graph_allows")):
            sys.modules.pop(MODULE_NAME, None)
            return None
        return module
    except Exception:
        sys.modules.pop(MODULE_NAME, None)
        return None


CONTAINER_RUNTIME_NAME = "kos_graph_container_runtime"


def container_runtime_path() -> Path:
    return Path(__file__).resolve().parents[4] / "mdfy-pipeline" / "src" / "memory_os" / "container_runtime.py"


def load_container_runtime(path: Path | None = None):
    """The pipeline's standard-library file that asks the container runtime whether it answers and whether the pinned image is there
    (SPEC-324, Amendment 1, C1), loaded by its path as `model_config.py` is; None when it cannot be loaded."""
    try:
        spec = importlib.util.spec_from_file_location(CONTAINER_RUNTIME_NAME, path or container_runtime_path())
        module = importlib.util.module_from_spec(spec)
        sys.modules[CONTAINER_RUNTIME_NAME] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(CONTAINER_RUNTIME_NAME, None)
            return None
        if not all(callable(getattr(module, n, None)) for n in ("daemon_answers", "image_state")):
            sys.modules.pop(CONTAINER_RUNTIME_NAME, None)
            return None
        return module
    except Exception:
        sys.modules.pop(CONTAINER_RUNTIME_NAME, None)
        return None


@dataclass
class Setup:
    job: dict = field(repr=False)   # holds the key's variable name: never in a repr or a log
    key: object            # a ResolvedKey: prints as `<key>`
    model: str
    host: str
    layer: str
    base_url: str = ""
    module: object = field(default=None, repr=False)          # the models module that gave the job: it judges each note's source
    environ: dict = field(default_factory=dict, repr=False)   # what it was given (the file's variable alone)
    recipient: dict | None = field(default=None, repr=False)  # the Harness route's recipient, `harness_route`'s answer (SPEC-096 amendment (j))

    scheduled: bool = False

    @property
    def request_table(self) -> dict:
        return dict(self.job.get("request") or {})


class _NoKey:
    """The key of a local server that takes none: it prints as `<no key>` and gives no value, so no Authorization header is sent."""

    def value(self):
        return None

    def __repr__(self):
        return "<no key>"


NO_KEY = _NoKey()


def _scheduled_job(module, base):
    # Older configuration modules cannot confirm both the app route and the recipient.
    read = getattr(module, "scheduled_graph_job", None)
    job = read(dict(base)) if callable(read) else None
    if (not isinstance(job, dict) or job.get("locality") != "local" or job.get("key_env")
            or job.get("forwards_to") is not None or loopback_host(job.get("base_url")) is None):
        raise ConfigRefused("scheduled_local_required")
    return job


def configure(environ: dict, *, module=None, prompt: str | None = None, scheduled: bool = False) -> Setup:
    """The job and its key, or raises `ConfigRefused(reason)`: the first refusal of step 1 in its order."""
    module = module or load_module()
    if module is None:
        raise ConfigRefused("config_unreadable")
    base = {CONFIG_VARIABLE: environ[CONFIG_VARIABLE]} if environ.get(CONFIG_VARIABLE) else {}
    job = _scheduled_job(module, base) if scheduled else module.extract_graph_job(dict(base))
    if "refused" in job:
        raise ConfigRefused(job["refused"])
    given = dict(base)
    name = job.get("key_env")
    if name and environ.get(name):
        given[name] = environ[name]
    key = module.resolve_key(job, given)
    if (isinstance(key, dict) and job.get("locality") == "local" and key.get("refused") == "key_not_referenced"
            and job.get("forwards_to") is None and loopback_host(job.get("base_url")) is not None):
        key = NO_KEY      # SPEC-327 D7: a local server on loopback that takes no key, on the direct route and by the schedule; a named key that is missing, a cloud provider and a proxy stay refused
    if isinstance(key, dict):
        raise ConfigRefused(key.get("refused", "key_missing"))
    # amendment 26, rev 2: the models file's rule judges provider and model; only this is ours. Amendment 30: the job's
    # locality picks the rule: a `local` job is judged by `loopback_host` alone, every other job by `https_host` as before.
    host = (loopback_host if job.get("locality") == "local" else https_host)(job.get("base_url"))
    if host is None:
        raise ConfigRefused("base_url_not_https")
    if job.get("layer") not in ALLOWED_LAYERS:    # SPEC-069 amendment 24: the owner layer by DEC-335
        raise ConfigRefused("layer_not_allowed")
    if not prompt_mod.filled(prompt):
        raise ConfigRefused("prompt_not_filled")
    return Setup(job, key, job["model"], host, job["layer"], job["base_url"], module, dict(base), scheduled=scheduled)


def configure_injected(environ: dict, *, module=None) -> Setup:
    """A checking run's setup (SPEC-069 amendment 28, revision 2): step 1's job question and `layer_not_allowed`, and nothing else: no key, no
    host check, no filled prompt. Raises `ConfigRefused(reason)` as `configure` does (`model_not_configured`, the file's first reason, or
    `layer_not_allowed`). The setup's `key` is None and its host is `-`: such a run sends nothing."""
    module = module or load_module()
    if module is None:
        raise ConfigRefused("config_unreadable")
    base = {CONFIG_VARIABLE: environ[CONFIG_VARIABLE]} if environ.get(CONFIG_VARIABLE) else {}
    job = module.extract_graph_job(dict(base))
    if "refused" in job:
        raise ConfigRefused(job["refused"])
    if job.get("layer") not in ALLOWED_LAYERS:
        raise ConfigRefused("layer_not_allowed")
    return Setup(job, None, job["model"], "-", job["layer"], job.get("base_url") or "", module, dict(base))


def https_host(base_url) -> str | None:
    """The host of a `base_url` that is `https` on the default port with no user, query or fragment; None otherwise."""
    if not isinstance(base_url, str):
        return None
    try:
        parts = urllib.parse.urlsplit(base_url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or port not in (None, 443) or parts.username is not None \
            or parts.password is not None or parts.query or parts.fragment or "?" in base_url or "#" in base_url or "@" in parts.netloc:
        return None
    return parts.hostname


LOOPBACK = frozenset({"127.0.0.1", "::1"})   # equal to `model_config.py`'s; a test compares them (amendment 30)


def loopback_host(base_url) -> str | None:
    """The host of a `base_url` that is `http` or `https` on a loopback host (`LOOPBACK`) at a port other than 0, with no user,
    password, query or fragment; None otherwise (amendment 30; for a `local` job only)."""
    if not isinstance(base_url, str):
        return None
    try:
        parts = urllib.parse.urlsplit(base_url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.hostname not in LOOPBACK or port == 0 or parts.username is not None \
            or parts.password is not None or parts.query or parts.fragment or "?" in base_url or "#" in base_url or "@" in parts.netloc:
        return None
    return parts.hostname


ALLOWED_LAYERS = ("synthetic", "owner")   # never "customer": the models file refuses it earlier


def log_configured(setup: Setup, injected: bool = False) -> None:
    """`MODEL_CONFIGURED`; a checking run's (`injected`) names no host and no key (SPEC-069 amendment 28, revision 2)."""
    if injected:
        log.event(8, "model", "MODEL_CONFIGURED", job="extract_graph", provider=setup.job.get("provider"), model=setup.model,
                  locality=setup.job.get("locality"), injected=1)
        return
    log.event(8, "model", "MODEL_CONFIGURED", job="extract_graph", provider=setup.job.get("provider"), model=setup.model,
              locality=setup.job.get("locality"), host=setup.host,
              key="found" if setup.key is not None and setup.key.value() is not None else "none")


def egress_check(setup: Setup, content_id: str, also=(), run: str | None = None, injected: bool = False, material: str = "text",
                 counting: bool = False) -> tuple:
    """`(reason or None, answer)`: SPEC-069 amendment 27's question for one note, `also` the other sources to judge in the same call. On a
    yes the answer holds `scope` and `also` and `EGRESS_DECIDED` is logged (amendment 28, revision 2; `injected` says whether the run
    sends nothing); on a no `EGRESS_REFUSED` is logged and `reason` is `egress_not_allowed` or the models module's refusal. Amendment 34: `material` is the
    note's (`text`, or `transcripts` for a speech note) and `also` holds `(digest, material)` pairs (a bare digest is `text`). `counting`: the
    question is asked only to count the notes that wait, no run is made and nothing is sent; no line is logged (the caller logs one `EGRESS_COUNTED`)."""
    try:
        pairs = {(d if isinstance(d, str) else d[0]): ("text" if isinstance(d, str) else d[1]) for d in also}
        answer = setup.module.extract_graph_allows(setup.job, content_id.split(":", 1)[-1], dict(setup.environ), material, pairs)
    except Exception:
        answer = {"refused": "config_unreadable"}
    if answer.get("allowed") is True:
        if counting:
            return None, answer
        judged = answer.get("also") or {}
        log.event(7, "model", "EGRESS_DECIDED", run=run, job="extract_graph", provider=setup.job.get("provider"), model=setup.model,
                  material=material, scope=answer.get("scope"), also_allowed=sum(1 for v in judged.values() if v),
                  also_refused=sum(1 for v in judged.values() if not v), injected=int(bool(injected)))
        return None, answer
    reason = answer.get("refused") or answer.get("reason") or "egress_not_allowed"
    if counting:
        return reason, answer
    log.event(9, "model", "EGRESS_REFUSED", run=run, job="extract_graph", provider=setup.job.get("provider"), model=setup.model,
              material=material, reason=reason)
    return reason, answer


def egress_decision(setup: Setup, content_id: str) -> str | None:
    """SPEC-069 amendment 27: whether the file's egress rule lets this note's source go to the job's provider. `None` when it does, else
    the reason the note run ends `not_done` with (`egress_not_allowed`, or the models module's refusal). Logs `EGRESS_REFUSED`; the only
    digest involved is the content ID the run already logs."""
    return egress_check(setup, content_id)[0]


def log_refused(reason: str) -> None:
    block = "MODEL_NOT_CONFIGURED" if reason == "model_not_configured" else "MODEL_REFUSED"
    log.event(9, "model", block, job="extract_graph", reason=reason)


# ---- checking: injected answers ----------------------------------------------------------------------------------


def require_checking(answer_files: list, environ: dict, content_ids: list | None = None) -> None:
    """`--answer-file` without `KOS_GRAPH_CHECKING=1` is a misuse (`checking_off`, exit 2), and so is one given with other
    than exactly one content ID (`answer_files_need_one_content`): the files are that one note run's answers."""
    if answer_files and environ.get(CHECKING_VARIABLE) != "1":
        raise UsageError("checking_off")
    quota = (environ.get("KOS_GRAPH_FAULT") or "").startswith("quota_at:")     # AC-18: the same answers stand in for every note run
    if answer_files and content_ids is not None and len(content_ids) != 1 and not quota:
        raise UsageError("answer_files_need_one_content")


def require_live_pass(live_pass, answer_files: list, environ: dict) -> None:
    """`--live-pass` is checking only (SPEC-069 amendment 28, revision 2). When several misuses apply the first of this order is given:
    `checking_off`, `live_pass_without_answers`, `live_pass_and_answer`; the answer-file misuses (`require_checking`) follow."""
    if not live_pass:
        return
    if environ.get(CHECKING_VARIABLE) != "1":
        raise UsageError("checking_off")
    if not answer_files:
        raise UsageError("live_pass_without_answers")
    if any(str(spec).partition(":")[0] == "second_look" and ":" in str(spec) for spec in answer_files):
        raise UsageError("live_pass_and_answer")


# ---- the request --------------------------------------------------------------------------------------------------


def request_body(setup: Setup, prompt_text: str, system_line: str = SYSTEM_LINE, retry_hint: str | None = None) -> bytes:
    messages = [{"role": "system", "content": system_line}, {"role": "user", "content": prompt_text}]
    if retry_hint is not None:           # a staged or backfill retry: the first body with one more user message (SPEC-074 step 9)
        messages.append({"role": "user", "content": retry_hint})
    body = {"model": setup.model, "messages": messages, "response_format": {"type": "json_object"},
            "max_tokens": MAX_ANSWER_TOKENS}
    body.update(setup.request_table)
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes


def request_address(url: str) -> tuple:
    """`(host, port, path)` of a request's URL (amendment 31, reading B-1): the host without an IPv6 literal's brackets, the port always
    explicit (80 for `http`, 443 for `https` when the URL names none), the target its path alone (step 1 refuses a query or fragment)."""
    parts = urllib.parse.urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return parts.hostname, port, parts.path


class _Call:
    """The state of one call, held under one lock: the registered socket, the outcome, whether the caller gave up, the phase."""

    def __init__(self):
        self.trace = provider.active.get()
        self.lock = threading.Lock()
        self.sock = None
        self.result = None       # a `Response` or an exception instance, set once by the worker
        self.expired = False
        self.phase = "connect"
        self.bytes = 0


class _Connection(http.client.HTTPConnection):
    """An `HTTPConnection` that never closes the socket it is handed: the call's register owns it (the caller may still have to shut it
    down while the body is read, and the worker closes it on every way out)."""

    def close(self):
        self.sock = None


class HttpTransport:
    """One POST: no proxy, no redirect, and a deadline for the whole call (amendment 31). The caller waits on a daemon worker thread
    for `deadline` seconds at most; when the time is up it shuts the worker's registered socket down and raises `TimeoutError` (carrying
    `phase` and `bytes`), whatever the worker is blocked in."""

    observes_send = True

    def __init__(self, deadline: float = DEADLINE_SECONDS):
        self.deadline = deadline

    def post(self, url: str, headers: dict, body: bytes) -> Response:
        call = _Call()
        until = time.monotonic() + self.deadline
        worker = threading.Thread(target=self._work, args=(call, url, headers, body, until), daemon=True, name="graph-model-call")
        worker.start()
        worker.join(self.deadline)
        with call.lock:
            outcome = call.result
            if outcome is None:
                call.expired = True
                if call.trace:
                    call.trace.detached = True
                if call.sock is not None:
                    try:
                        socket.socket.shutdown(call.sock, socket.SHUT_RDWR)   # the base-class method: a TLS socket's `_sslobj` is not touched
                    except Exception:
                        pass
                phase, received = call.phase, call.bytes
        if outcome is None:
            raise self._timeout(phase, received)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    @staticmethod
    def _timeout(phase: str, received: int) -> TimeoutError:
        error = TimeoutError()
        error.phase, error.bytes = phase, received
        return error

    def _set_phase(self, call: _Call, phase: str) -> None:
        with call.lock:
            call.phase = phase

    def _register(self, call: _Call, sock) -> bool:
        """Registers `sock` as the call's; False, the socket closed, when the caller has already given up."""
        with call.lock:
            if call.expired:
                try:
                    sock.close()
                except Exception:
                    pass
                return False
            call.sock = sock
            return True

    def _release(self, call: _Call) -> None:
        with call.lock:
            sock, call.sock = call.sock, None
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    def _work(self, call: _Call, url: str, headers: dict, body: bytes, until: float) -> None:
        token = provider.active.set(call.trace)
        try:
            outcome = self._request(call, url, headers, body, until)
        except TimeoutError:
            with call.lock:
                outcome = self._timeout(call.phase, call.bytes)
        except BaseException:      # an OSError, an HTTPException, an SSL error: the call has no answer
            outcome = ConnectionError()
        finally:
            provider.active.reset(token)
            self._release(call)
        with call.lock:
            if not call.expired and call.result is None:
                call.result = outcome
                return
        # A deadline expired while the worker was in flight. Do not attribute
        # the late completion to the caller or imply a parsed response.
        if call.trace and call.trace.started:
            if isinstance(outcome, TimeoutError):
                call.trace.finish("timeout", "timeout")
            elif isinstance(outcome, BaseException):
                call.trace.finish("failed", "transport")
            else:
                call.trace.finish("unknown", "late_reply")

    def _left(self, until: float) -> float:
        return max(until - time.monotonic(), 0.1)

    def _connect(self, call: _Call, scheme: str, host: str, port: int, until: float):
        failure: BaseException = ConnectionError()
        for family, kind, proto, _name, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
            sock = socket.socket(family, kind, proto)
            if not self._register(call, sock):
                raise ConnectionError()
            try:
                sock.settimeout(self._left(until))
                sock.connect(address)
            except OSError as error:
                self._release(call)
                if isinstance(error, TimeoutError):
                    raise
                failure = error
                continue
            if scheme == "https":
                self._set_phase(call, "tls")
                context = ssl.create_default_context()
                wrapped = context.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)   # detaches `sock`
                with call.lock:
                    call.sock = None      # the raw object is detached; the wrapped one takes its place in the register
                if not self._register(call, wrapped):
                    raise ConnectionError()
                wrapped.settimeout(self._left(until))
                wrapped.do_handshake()
                return wrapped
            return sock
        raise failure

    def _request(self, call: _Call, url: str, headers: dict, body: bytes, until: float) -> Response:
        scheme = urllib.parse.urlsplit(url).scheme
        host, port, path = request_address(url)
        sock = self._connect(call, scheme, host, port, until)
        self._set_phase(call, "headers")
        connection = _Connection(host, port)
        connection.default_port = 443 if scheme == "https" else 80      # `Host` carries the port unless it is the scheme's own
        connection.sock = sock
        sent = {**headers, "User-Agent": USER_AGENT, "Connection": "close"}
        sock.settimeout(self._left(until))
        if call.trace:
            call.trace.dispatch()
        connection.request("POST", path, body=body, headers=sent)
        reply = connection.getresponse()
        if call.trace:
            call.trace.http_status = reply.status
        self._set_phase(call, "body")
        chunks, received = [], 0
        try:
            while True:
                sock.settimeout(self._left(until))
                chunk = reply.read1(65536)      # what has arrived, not a full buffer
                if not chunk:
                    break
                chunks.append(chunk)
                received += len(chunk)
                call.bytes = received
        finally:
            reply.close()
        data = b"".join(chunks)
        promised = reply.getheader("Content-Length")
        if promised is not None and promised.strip().isdigit() and int(promised) != len(data):
            raise http.client.IncompleteRead(data, int(promised) - len(data))
        return Response(reply.status, dict(reply.getheaders()), data)


@dataclass
class CallRecord:
    """One request and its answer as `draft_calls` keeps them."""
    attempt: int
    request_sha256: str | None = None
    request_body: str | None = None
    answer_body: str | None = None
    answer_text: str = ""
    http_status: int | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_reasoning: int = 0
    cost: float | None = None         # the figure at the provider's declared `settled_cost` (default `usage.cost`) in US dollars; None when the answer gives none
    seconds: float = 0.0
    rejection: str | None = None
    injected: bool = False
    stage: str | None = None          # the pass of a staged run (SPEC-074); None for a single run's request
    finish: str = "-"                 # `stop`, `length`, `other` or `-` (none given; an injected answer carries none)
    allowance: float | None = None    # the figure at the provider's declared `drawn_allowance`; None when none is declared or given
    previous: tuple = ()             # earlier physical sends of this scheduled request

    def sends(self):
        return [*self.previous, self]


def _tokens(payload: dict) -> tuple[int, int, int]:
    usage = payload.get("usage") or {}
    details = usage.get("completion_tokens_details") or {}
    return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0), int(details.get("reasoning_tokens") or 0)


def _figure(payload: dict, path: tuple = ("cost",)):
    """The number at a dotted path under `usage` (the path's segments after `usage`), or None when the answer gives none."""
    value = payload.get("usage") or {}
    for segment in path:
        value = value.get(segment) if isinstance(value, dict) else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _cost(payload: dict, path: tuple = ("cost",), tokens_out: int = 0):
    """The request's spend in US dollars, as returned at `path` (default `usage.cost`), or None when the answer gives none. On a provider
    that declares another field, a figure of 0 while output tokens were produced is unknown, never free (SPEC-064's zero rule)."""
    cost = _figure(payload, path)
    if cost == 0 and tuple(path) != ("cost",) and tokens_out > 0:
        return None
    return cost


def totals(calls: list) -> dict:
    """What a list of calls came to: the real requests, tokens, `cost` (the sum of the costs given) and `cost_unknown` (real requests
    whose answer gave none), and seconds."""
    real = [c for c in calls if not c.injected]
    return {"calls": len(real), "tokens_in": sum(c.tokens_in for c in calls), "tokens_out": sum(c.tokens_out for c in calls),
            "tokens_reasoning": sum(c.tokens_reasoning for c in calls),
            "cost": round(sum(c.cost for c in real if c.cost is not None), 8),
            "cost_unknown": sum(1 for c in real if c.cost is None),
            "seconds": round(sum(c.seconds or 0 for c in real), 3)}


def pass_stat(calls: list) -> dict:
    """The record of one pass in `run_runs.stages_json`: requests, tokens, seconds, `cost` and `cost_unknown`."""
    t = totals(calls)
    return {"requests": t["calls"], "tokens_in": t["tokens_in"], "tokens_out": t["tokens_out"],
            "tokens_reasoning": t["tokens_reasoning"], "seconds": t["seconds"], "cost": t["cost"], "cost_unknown": t["cost_unknown"]}


def cost_text(value, unknown: int = 0, calls: int = 1) -> str:
    """A cost as the log writes it: six decimals, or `-` when no call gave one."""
    return "-" if not calls or (unknown >= calls) else f"{value:.6f}"


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _finish(payload: dict) -> str:
    """`finish_reason` of the first choice as the log and the record keep it: `stop`, `length`, `other` (any other value, never written
    as given) or `-` (none)."""
    value = payload["choices"][0].get("finish_reason")
    if value is None:
        return "-"
    return value if value in ("stop", "length") else "other"


def _failure_reason(status: int) -> str:
    if status == 429:
        return "rate_limited"
    return "server_error" if status >= 500 else "http_status"


def _wait(headers: dict, default: float, cap: float = RETRY_AFTER_MAX) -> float:
    for name, value in headers.items():
        if name.lower() == "retry-after":
            try:
                seconds = float(value)
            except ValueError:
                return default
            return seconds if 0 <= seconds <= cap else default
    return default


def _path(dotted):
    """The segments after `usage` of a declared dotted path (`usage.opencode.list_cost` gives `("opencode", "list_cost")`); `("cost",)` when none."""
    parts = str(dotted or "usage.cost").split(".")[1:]
    return tuple(parts) or ("cost",)


class ModelSource:
    """The real call: `get(attempt, prompt_text)` returns a `CallRecord`, or raises `ModelUnavailable`."""

    def __init__(self, setup: Setup, transport=None, sleep=time.sleep, run: str | None = None, eligible_sha256: str = "-"):
        local = (setup.job or {}).get("locality") == "local"
        self.setup, self.transport, self.sleep, self.run = setup, transport or HttpTransport(
            LOCAL_DEADLINE_SECONDS if local else DEADLINE_SECONDS), sleep, run
        self.eligible_sha256 = eligible_sha256
        self.injected = False
        self._session, self._session_run = None, None

    def begin_run(self, run: str, eligible_sha256: str, session: str | None = None) -> None:
        """Set this source to a note run: its events name the run and the note's text, and its requests carry `session` (one random UUID
        for the whole note run, shared by the stages and the second look's source; a fresh one when none is given)."""
        self.run, self.eligible_sha256 = run, eligible_sha256
        self._session, self._session_run = session or str(uuid.uuid4()), run

    def _session_value(self) -> str:
        """One random UUID per note run (its stages, retries, the backfill and the second look), never derived from content: a new one when the
        run the source is set to is another than the last."""
        if self._session is None or self._session_run != self.run:
            self._session, self._session_run = str(uuid.uuid4()), self.run
        return self._session

    def get(self, attempt: int, prompt_text: str, *, stage: str | None = None, stage_attempt: int | None = None,
            system_line: str = SYSTEM_LINE, root_place: int | None = None, retry_hint: str | None = None) -> CallRecord:
        phase = stage.split(":", 1)[0] if stage else "single"
        trace = provider.DirectRequest(self.run, attempt, phase, stage_attempt or 1, root_place)
        try:
            return self._get(trace, attempt, prompt_text, stage, system_line, root_place, retry_hint)
        except ScheduledRouteRefused:
            trace.logical = provider.result("refused", "scheduled_local_required")
            raise
        finally:
            trace.close()

    def _get(self, trace, attempt, prompt_text, stage, system_line, root_place, retry_hint):
        body = request_body(self.setup, prompt_text, system_line, retry_hint)
        digest = hashlib.sha256(body).hexdigest()
        headers = {"Content-Type": "application/json"}
        if self.setup.key.value() is not None:
            headers["Authorization"] = f"Bearer {self.setup.key.value()}"
        job = self.setup.job
        if job.get("session_header"):
            headers[job["session_header"]] = self._session_value()
        settled, drawn = _path(job.get("settled_cost")), job.get("drawn_allowance")
        allowance_provider = drawn is not None
        url = self.setup.base_url + "/chat/completions"
        record = CallRecord(attempt, digest, body.decode("utf-8"), stage=stage)
        extra = dict(_stage_fields(stage, root_place), request_id=trace.request_id)
        retry, signals, logged = 0, 0, False
        while retry <= len(RETRY_DELAYS):
            if self.setup.scheduled:
                # A fresh read for every actual send, including a retry and the second look.
                try:
                    current = _scheduled_job(self.setup.module, self.setup.environ)
                except ConfigRefused:
                    current = None
                if (current is None or current != job or loopback_host(url) != self.setup.host
                        or current["base_url"] != self.setup.base_url):
                    log.event(9, "model", "SCHEDULED_ROUTE_REFUSED", run=self.run, request_id=trace.request_id, reason="scheduled_local_required")
                    # A refused retry made no new request. Retain the failure(s) that caused the retry.
                    raise ScheduledRouteRefused(record if logged else None)
                if logged:
                    attempt += 1
                    record = CallRecord(attempt, digest, record.request_body, stage=stage, previous=tuple(record.sends()))
                    logged = False
            if not logged:
                log.event(7, "model", "MODEL_CALL_SENT", run=self.run, attempt=attempt, model=self.setup.model, host=self.setup.host,
                          request_sha256=digest, eligible_sha256=self.eligible_sha256, **extra)
                logged = True
            started = time.monotonic()
            record.http_status = None
            retryable, reason, error_class, headers_back, where = False, "unreachable", "ConnectionError", {}, {}
            wait_override = None
            try:
                response = trace.send(self.transport, url, headers, body)
            except TimeoutError as error:      # amendment 31: not retried; the same request would hold the same deadline again
                reason, error_class = "timeout", "TimeoutError"
                if getattr(error, "phase", None) is not None:
                    where = {"phase": error.phase, "bytes": getattr(error, "bytes", 0)}
            except ConnectionError:
                retryable, reason, error_class = False, "unreachable", "ConnectionError"
            else:
                record.seconds = time.monotonic() - started
                record.http_status = response.status
                if response.status == 200:
                    answer = self._answered(record, response, started, settled, drawn)
                    log.event(7, "model", "MODEL_CALL_ANSWERED", run=self.run, request_id=trace.request_id,
                              attempt_id=trace.attempt_id, attempt=record.attempt, status=response.status,
                              tokens_in=record.tokens_in, tokens_out=record.tokens_out, tokens_reasoning=record.tokens_reasoning,
                              cost="-" if record.cost is None else f"{record.cost:.6f}",
                              allowance="-" if record.allowance is None else f"{record.allowance:.6f}",
                              ms=int(record.seconds * 1000), finish=record.finish, **_stage_name(record.stage))
                    if record.finish == "length":
                        trace.finish("cut", "stream_cut")
                    elif not isinstance(record.answer_text, str) or not record.answer_text:
                        trace.finish("failed", "invalid_reply")
                    else:
                        trace.finish("ok")
                    return answer
                if response.status == 429 and allowance_provider:
                    # An allowance provider's 429 (SPEC-096 amendment (j), j4): a short wait is retried by the delays; an exhaustion signal is
                    # retried once after `ALLOWANCE_WAIT`, and a second ends the command; any other 429 is a rate limit.
                    wait = _retry_after_seconds(response.headers)
                    short = wait is not None and 1 <= wait <= ALLOWANCE_RETRY_AFTER_MAX
                    code = _quota_code(response.body)
                    if not short and ((wait is not None and wait > ALLOWANCE_RETRY_AFTER_MAX) or code):
                        signals += 1
                        if signals >= 2:
                            record.rejection = "quota_exhausted"
                            raise QuotaExhausted(attempt, ALLOWANCE_CODE, record, 429, _cause(response.body))
                        log.event(8, "model", "MODEL_CALL_FAILED", run=self.run, request_id=trace.request_id, attempt_id=trace.attempt_id,
                                  attempt=attempt, reason="allowance_signal",
                                  error_class="HTTPError", retry="yes", cause=_cause(response.body), wait_seconds=ALLOWANCE_WAIT,
                                  ms=_ms(started), **_stage_name(stage))
                        record.rejection = "allowance_signal"
                        self.sleep(ALLOWANCE_WAIT)
                        continue
                    reason, retryable, error_class, headers_back = "rate_limited", True, "HTTPError", response.headers
                    wait_override = ALLOWANCE_RETRY_AFTER_MAX
                elif response.status == 429 and _quota_code(response.body):
                    record.http_status, record.rejection = 429, "quota_exhausted"
                    raise QuotaExhausted(attempt, _quota_code(response.body), record)
                else:
                    passing_402 = response.status == 402 and in_flight_budget(response)
                    if response.status == 402 and not passing_402:      # no credit (amendment 26)
                        record.rejection = "quota_exhausted"
                        raise QuotaExhausted(attempt, "402", record, 402)
                    if response.status == 403:                          # refused by the provider; not retried
                        record.rejection = "provider_refused"
                        log.event(8, "model", "MODEL_CALL_FAILED", run=self.run, request_id=trace.request_id, attempt_id=trace.attempt_id,
                                  attempt=attempt, reason="provider_refused",
                                  error_class="HTTPError", retry="no", ms=_ms(started), **_stage_name(stage))
                        raise ProviderRefused(attempt, record)
                    reason = "rate_limited" if passing_402 else _failure_reason(response.status)
                    retryable = response.status == 429 or passing_402 or response.status >= 500
                    error_class, headers_back = "HTTPError", response.headers
            will_retry = retryable and retry < len(RETRY_DELAYS)
            log.event(8, "model", "MODEL_CALL_FAILED", run=self.run, request_id=trace.request_id, attempt_id=trace.attempt_id,
                      attempt=attempt, reason=reason, error_class=error_class,
                      retry="yes" if will_retry else "no", ms=_ms(started), **where, **_stage_name(stage))
            record.seconds = time.monotonic() - started       # the last try's record, kept with the failure (reading N-8)
            record.rejection, record.answer_body, record.answer_text = reason, None, ""
            if not will_retry:
                raise self._unavailable(record)
            self.sleep(_wait(headers_back, RETRY_DELAYS[retry], wait_override or RETRY_AFTER_MAX))
            retry += 1
        raise self._unavailable(record)

    @staticmethod
    def _unavailable(record: CallRecord) -> ModelUnavailable:
        error = ModelUnavailable("model_unavailable")
        error.record = record
        return error

    def _answered(self, record: CallRecord, response: Response, started: float, settled: tuple = ("cost",), drawn=None) -> CallRecord:
        text = response.body.decode("utf-8", "replace")
        record.answer_body = text
        record.rejection = None        # an earlier try's failure is not this answer's
        try:
            payload = json.loads(text)
            record.answer_text = payload["choices"][0]["message"]["content"] or ""
            record.finish = _finish(payload)
            record.tokens_in, record.tokens_out, record.tokens_reasoning = _tokens(payload)
            record.cost = _cost(payload, settled, record.tokens_out)
            record.allowance = _figure(payload, _path(drawn)) if drawn else None
        except (ValueError, KeyError, IndexError, TypeError):
            record.answer_text = ""
        return record


class InjectedSource:
    """Checking only: the given answers, in order, in the place of the model's answers to a run's attempts."""

    injected = True

    def __init__(self, answers: list, run: str | None = None, second_look: str | None = None):
        self.answers, self.run = list(answers), run
        self.second_look_text = second_look        # SPEC-069 amendment 28, revision 2: the answer to the second look, when one was given

    def get(self, attempt: int, prompt_text: str) -> CallRecord:
        text = self.answers[attempt - 1] if attempt <= len(self.answers) else ""
        log.event(9, "model", "ANSWER_INJECTED", run=self.run, attempt=attempt, answer_sha256=hashlib.sha256(text.encode()).hexdigest())
        return CallRecord(attempt, None, None, text, text, None, injected=True)


def _stage_name(stage: str | None) -> dict:
    """`stage` for the answer and failure events of a pass (SPEC-069 amendment 28, revision 2); nothing for a single run's request."""
    return {} if stage is None else {"stage": stage.split(":", 1)[0]}


def _stage_fields(stage: str | None, root_place: int | None) -> dict:
    """What a log line names of a pass: its kind (`roots`, `subtypes`, `links`) and, for a subtypes pass, its root's place among
    the roots; never the root's key."""
    if stage is None:
        return {}
    fields = {"stage": stage.split(":", 1)[0]}
    if root_place is not None:
        fields["root"] = root_place
    return fields


class StagedInjectedSource:
    """Checking only, a staged run: the answers given per pass (`roots`, `subtypes:<root key>`, `links`), in order. The first
    answer of a pass answers its attempt 1, the second its attempt 2; a pass whose answer is needed and not given has an empty
    one (`not_json`)."""

    injected = True

    def __init__(self, answers: dict, run: str | None = None, second_look: str | None = None):
        self.answers, self.run = {k: list(v) for k, v in answers.items()}, run
        self.second_look_text = second_look        # SPEC-069 amendment 28, revision 2: the answer to the second look, when one was given

    def get(self, attempt: int, prompt_text: str, *, stage: str | None = None, stage_attempt: int | None = None,
            system_line: str = SYSTEM_LINE, root_place: int | None = None, retry_hint: str | None = None) -> CallRecord:
        given = self.answers.get(stage, [])
        text = given[stage_attempt - 1] if stage_attempt is not None and stage_attempt <= len(given) else ""
        log.event(9, "model", "ANSWER_INJECTED", run=self.run, attempt=attempt, **_stage_fields(stage, root_place),
                  answer_sha256=hashlib.sha256(text.encode()).hexdigest())
        return CallRecord(attempt, None, None, text, text, None, injected=True, stage=stage)


class InjectedAnswer:
    """Checking only: the one answer given to the second look, as a source of its single request."""

    injected = True

    def __init__(self, text: str, run: str | None = None):
        self.text, self.run = text, run

    def get(self, attempt: int, prompt_text: str, *, stage: str | None = None, stage_attempt: int | None = None,
            system_line: str = SYSTEM_LINE, root_place: int | None = None, retry_hint: str | None = None) -> CallRecord:
        log.event(9, "model", "ANSWER_INJECTED", run=self.run, attempt=attempt, **_stage_fields(stage, root_place),
                  answer_sha256=hashlib.sha256(self.text.encode()).hexdigest())
        return CallRecord(attempt, None, None, self.text, self.text, None, injected=True, stage=stage)


def ask_once(source, number: int, prompt_text: str, *, stage: str, system_line: str) -> CallRecord:
    """One request that has no schema retry (SPEC-069 amendment 28, revision 2: the second look is not asked again). The fault
    `quota_at:` counts it like any request. `ModelUnavailable` passes up with `calls` holding the failed record when there is one."""
    try:
        if fault.quota_due():
            raise QuotaExhausted(number, "insufficient_quota", CallRecord(
                number, http_status=429, rejection="quota_exhausted", injected=bool(getattr(source, "injected", False)), stage=stage))
        return source.get(number, prompt_text, stage=stage, stage_attempt=1, system_line=system_line)
    except ModelUnavailable as error:
        error.calls = error.record.sends() if getattr(error, "record", None) is not None else []
        raise


# ---- the attempts and the schema check (steps 8 and 9) -------------------------------------------------------------


def retry_hint(rejected: "draft_mod.AnswerRejected") -> str:
    """The message a staged or backfill retry appends after the user message (SPEC-074 step 9): the reason and the JSON path of the
    item or field refused, `$` when the reason is about the whole answer."""
    whole = rejected.reason in ("not_json", "not_an_object", "items_missing", "too_many_items", "answer_truncated") \
        or rejected.where in draft_mod.WHOLE_ANSWER_WHERE
    where = "$" if whole else rejected.where
    given, allowed = getattr(rejected, "given", None), getattr(rejected, "allowed", ())
    said = ""                                     # SPEC-069 amendment 37: the value as sent and the field's closed list
    if given is not None and allowed:
        said = f' (you gave "{given}"; allowed: ' + ", ".join(f'"{a}"' for a in allowed) + ")"
    elif given is not None:
        said = f' (you gave "{given}")'
    return (f"Your previous answer was refused: {rejected.reason} at {where}{said}. "
            "Write the whole JSON object again and follow the rules above.")


@dataclass
class Obtained:
    items: list | None            # the checked answer's items; None when both attempts failed the schema
    calls: list = field(default_factory=list)
    failures: list = field(default_factory=list)   # [{attempt, reason}]


def obtain(source, ctx, prompt_text: str, *, run: str | None = None, stage: str | None = None,
           system_line: str | None = None, number_from: int = 1, root_place: int | None = None) -> Obtained:
    """One request; an answer that fails the schema check is kept with its reason and the same request is sent once more.
    A second failure leaves `items` None. `ModelUnavailable` from the source passes up, with the calls made so far kept in
    `source.calls` of the caller's choosing.

    A staged run's pass names its `stage` and `system_line`; its attempts are numbered across the run from `number_from`,
    and the fault `malformed_stage:<stage>` (or `malformed_first` on the roots pass) turns its first real answer malformed."""
    out = Obtained(None)
    hint = None
    for attempt in (1, 2):
        number = number_from + len(out.calls)
        try:
            if fault.quota_due():
                raise QuotaExhausted(number, "insufficient_quota", CallRecord(
                    number, http_status=429, rejection="quota_exhausted", injected=bool(getattr(source, "injected", False)),
                    stage=stage))
            if stage is None:
                record = source.get(number, prompt_text)
            else:
                record = source.get(number, prompt_text, stage=stage, stage_attempt=attempt, system_line=system_line,
                                    root_place=root_place, retry_hint=hint)
        except ModelUnavailable as error:
            if getattr(error, "record", None) is not None:
                out.calls.extend(error.record.sends())
            error.calls = out.calls
            error.failures = out.failures
            raise
        out.calls.extend(record.sends())
        text = record.answer_text
        if stage is None:
            malformed = fault.armed() == "malformed_first" and not record.injected and attempt == 1
            fired = "malformed_first"
        else:
            malformed = not record.injected and attempt == 1 and fault.malformed_stage(stage.split(":", 1)[0])
            fired = fault.armed()
        if malformed:
            log.event(10, "cli", "FAULT_FIRED", command=log.command(), fault=fired, count=1,
                      reason="test_setting", error_class="-")
            text = "malformed: the first real answer is counted malformed"
        try:
            if record.finish == "length":       # amendment 31: judged before the schema check, whatever the text
                raise draft_mod.AnswerRejected("answer_truncated", "answer")
            checked = draft_mod.validate(text, ctx) if stage is None else draft_mod.validate_stage(text, ctx)
            for checked_item in checked["items"]:      # the Harness route's remark list only (amendment 37); never stored
                checked_item.pop("dropped_allowed", None)
        except draft_mod.AnswerRejected as rejected:
            record.rejection = rejected.reason
            hint = retry_hint(rejected)
            failure = {"attempt": attempt, "reason": rejected.reason}
            if stage is not None:
                failure = {"stage": stage, **failure}
            out.failures.append(failure)
            extra = _stage_fields(stage, root_place)
            log.event(9, "model", "ANSWER_REJECTED", run=run, attempt=record.attempt, reason=rejected.reason, **extra)
            continue
        out.items = checked["items"]
        return out
    return out
