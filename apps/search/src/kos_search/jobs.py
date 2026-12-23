"""The two model jobs of search (SPEC-063, "Jobs"): their descriptions, the key, the HTTP calls and one state per cloud job.

Nothing here prints a key, a key's file or variable name, a URL path or query, a request or an answer body. Only the standard
library is used for HTTP. A job's state is shared by its probe, the filler and queries.
"""

from __future__ import annotations

import json
import math
import queue
import re
import socket
import threading
import time
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from typing import Any, Callable
from urllib.parse import urlsplit

from kos_search import log, trace

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
USER_AGENT = "kos-search/1"
ANSWER_USER_AGENT = "knowledge-os/1.0"   # the client's own value, sent by the answer job to every provider (SPEC-091 Amendment 2, B2)
DEFAULT_SETTLED_COST = "usage.cost"
SESSION_HEADER_FORM = re.compile(r"x-[a-z0-9-]{1,40}")
USAGE_PATH_FORM = re.compile(r"usage(\.[a-z_]{1,32}){1,3}")
MIN_RETRY_AFTER = 1.0
MAX_REQUEST_THREADS = 16
INSTRUCTION = "Instruct: Given a question, retrieve passages of personal notes that answer it\nQuery: "
MAX_ANSWER_BYTES = 64 * 1024 * 1024


@dataclass
class Timing:
    """The constants of SPEC-063; a test shortens them."""
    embed_hedge: float = 5.0
    embed_deadline: float = 15.0
    rerank_hedge: float = 5.0
    rerank_deadline: float = 10.0
    batch_deadline: float = 30.0
    probe_deadline: float = 30.0
    cooldown: float = 30.0
    retry_cap: float = 60.0
    backoff_start: float = 1.0
    backoff_cap: float = 60.0
    failed_probe: float = 60.0
    answer_hedge: float = 12.0          # SPEC-091: the answer's own figures, apart from search's
    answer_deadline: float = 30.0
    check_hedge: float = 6.0            # SPEC-105: the meaning check's own figures; the answer as a whole has `answer_total`
    check_deadline: float = 15.0
    answer_total: float = 60.0
    select_deadline: float = 5.0
    model_min_left: float = 2.0         # less than this left of `answer_total` before a selection call: no call
    # SPEC-327 B0: an answer job on a model declared `local` waits longer. Both calls go to the same model, and an unfinished check
    # rejects the whole answer, so the check gets as long as the answer; the three figures replace the three above for that job only.
    local_answer_deadline: float = 75.0
    local_check_deadline: float = 75.0
    local_answer_total: float = 160.0

    def localized(self) -> "Timing":
        return replace(self, answer_deadline=self.local_answer_deadline, check_deadline=self.local_check_deadline,
                       answer_total=self.local_answer_total)


# -- the key -------------------------------------------------------------------------------------------------------


class Secret:
    """A value that never prints itself."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "<secret>"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("a secret is not serialised")



# -- the job's description -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    provider: str
    protocol: str
    base_url: str | None
    model: str
    dimensions: int | None
    routing: dict | None
    locality: str
    weights: str | None = None          # a local job's folder; never logged or stored
    request: dict | None = None         # the answer job's chat-completions extras (SPEC-091); never logged
    session_header: str | None = None   # the header an answer's session goes in (SPEC-091 Amendment 2, B1); the answer job only
    settled_cost: str = DEFAULT_SETTLED_COST   # the dotted `usage` path whose number is a request's spend
    drawn_allowance: str | None = None  # the dotted `usage` path of the USD drawn from a subscription's allowance
    transcripts: bool = True            # a rerank job: whether facts of a recording may go to it (SPEC-106); a local one runs only with it
    listed: frozenset = frozenset()     # a local rerank job: the recordings a rule names for it (SPEC-327 B5)

    @property
    def consent(self) -> "Consent":
        return Consent(self.transcripts, self.listed)

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or "-" if self.base_url else "-"


REFUSAL = re.compile(r"[a-z_]{1,64}")
DIGEST_FORM = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Consent:
    """Which recordings may go to one job (SPEC-327 B5, DEC-446): every one (`everything`, a rule for all sources) or those whose
    source digest a rule names for exactly this recipient and model. `goes` is the one function that decides, per passage or fact."""
    everything: bool = False
    digests: frozenset = frozenset()

    def goes(self, digest: str) -> bool:
        return self.everything or digest in self.digests

    def __bool__(self) -> bool:
        # A truth test that predates the list means "all": a list alone is never mistaken for it.
        return self.everything


def as_consent(value) -> "Consent":
    """A `Consent`, or the bool of an earlier caller (all or none)."""
    return value if isinstance(value, Consent) else Consent(everything=value is True)


def source_digest(content_id: str) -> str:
    """The digest of a note's source, the part of its content ID after the colon."""
    return content_id.split(":", 1)[-1]


def listed_digests(data) -> frozenset | None:
    """The `transcripts_listed` of a description as a set, `frozenset()` when absent, None when it is not a list of digests."""
    value = data.get("transcripts_listed", [])
    if not isinstance(value, list) or any(not isinstance(item, str) or not DIGEST_FORM.fullmatch(item) for item in value):
        return None
    return frozenset(value)


def _strings(data: dict, keys: tuple[str, ...]) -> dict | None:
    out = {}
    for key in keys:
        value = data.get(key)
        if not isinstance(value, str) or not value:
            return None
        out[key] = value
    return out


def parse_job(data, protocol: str) -> tuple[str, Job | str | None]:
    """The answer of `embed_job` or `rerank_job` for one job, in SPEC-064's three forms, given as the object it is
    (`protocol` is `embeddings` or `rerank`, the job's own).

    (`not_configured`, None); (`refused`, code); (`malformed_job`, None); (`job_not_run`, `http` | `local`), a valid description
    this slice does not run; (`not_run`, reason), a local rerank job without the rule that names `transcripts`; or
    (`configured`, Job), an HTTP job on a cloud provider, a local rerank job on loopback or the local embed job.
    """
    if data is None:
        return "not_configured", None
    if not isinstance(data, dict):
        return "malformed_job", None
    if "refused" in data:
        code = data["refused"]
        return ("refused", code) if isinstance(code, str) and REFUSAL.fullmatch(code) else ("malformed_job", None)
    strings = _strings(data, ("provider", "protocol", "origin"))
    if strings is None or strings["protocol"] not in (protocol, "sentence-transformers"):
        return "malformed_job", None
    if strings["protocol"] == "sentence-transformers":
        weights = _strings(data, ("weights",))
        if weights is None or data.get("locality") != "local":
            return "malformed_job", None
        if protocol != "embeddings":
            return "job_not_run", "local"                    # a local reranker
        return "configured", Job(strings["provider"], "sentence-transformers", None, "", None, None, "local", weights["weights"])
    more = _strings(data, ("model", "locality"))
    base = data.get("base_url")
    if more is None or more["locality"] not in ("cloud", "local") or not isinstance(base, str) or not base:
        return "malformed_job", None
    request = data.get("request", False)       # the key is required; `null` is read as `{}`
    if request is None:
        request = {}
    if not isinstance(request, dict) or set(request) - {"dimensions", "provider"}:
        return "malformed_job", None
    dimensions, routing = request.get("dimensions"), request.get("provider")
    if "dimensions" in request and (type(dimensions) is not int or not 1 <= dimensions <= 8192 or protocol != "embeddings"):
        return "malformed_job", None
    if "provider" in request and not isinstance(routing, dict):
        return "malformed_job", None
    try:
        parts = urlsplit(base)
        port = parts.port
    except ValueError:
        return "malformed_job", None
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment or "?" in base or "#" in base:
        return "malformed_job", None
    if more["locality"] == "local":
        # SPEC-106: a local `rerank` job on loopback runs, only with a rule that names `transcripts` (facts of a recording reach
        # it); a local HTTP `embed` job stays not run.
        if protocol != "rerank":
            return "job_not_run", "http"
        if parts.hostname not in ("127.0.0.1", "::1") or parts.scheme not in ("http", "https") or not port:
            return "malformed_job", None
        listed = listed_digests(data)
        if listed is None:
            return "malformed_job", None
        everything = data.get("transcripts") is True
        if not everything and not listed:
            return "not_run", "transcripts_not_allowed"
        return "configured", Job(strings["provider"], protocol, base.rstrip("/"), more["model"], None, routing, "local",
                                 transcripts=everything, listed=listed)
    if parts.scheme == "https" and parts.hostname:
        pass
    elif parts.scheme == "http" and parts.hostname == "127.0.0.1" and port:
        pass
    else:
        return "malformed_job", None
    return "configured", Job(strings["provider"], protocol, base.rstrip("/"), more["model"], dimensions, routing, "cloud",
                             transcripts=data.get("transcripts") is not False)


# -- one request ----------------------------------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def make_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


@dataclass
class Outcome:
    kind: str                      # ok, rate_limited, server_error, unreachable, timeout, unauthorized, bad_answer; or, with `key_refused`, the refusal of `resolve_key`
    status: str = "-"              # for the log: an HTTP status, timeout, unreachable, abandoned, or - when nothing was sent
    data: Any = None
    retry_after: float | None = None
    upstream: str = "-"
    tokens: int | None = None
    cost: float | None = None
    elapsed_ms: int = 0
    requests: int = 0              # requests sent for the call (1, or 2 with a hedge)
    key_refused: bool = False      # the key was refused before any request: `kind` is the refusal of `resolve_key`
    out_tokens: int | None = None  # the completion's tokens (a chat call only)
    allowance: float | None = None  # the figure at the job's `drawn_allowance` path (an answer call only)
    finish_reason: str | None = None  # a chat reply's `finish_reason` code, read even when the reply fails validation (never its text)
    reply_bytes: int | None = None  # the size of the body of a 200 read to its end
    in_tokens: int | None = None    # `usage.prompt_tokens` alone (no fallback), for the log
    cached_tokens: int | None = None  # `usage.prompt_tokens_details.cached_tokens`, for the log

    attempt_id: str | None = None
    request_id: str | None = None

    @property
    def ok(self) -> bool:
        return self.kind == "ok"

    @property
    def engine_status(self) -> str:
        """What the answer states for this call's own outcome (never the live state another thread may have changed)."""
        if self.kind == "timeout":
            return "timed_out"
        if self.kind in FAILED_KINDS or self.key_refused:
            return "failed"
        return "unavailable"


FAILED_KINDS = ("unauthorized", "bad_answer")
CHECK_NO_CHANGE = ("server_error", "unreachable", "bad_answer")
NUMBERED_PER_ATTEMPT = ("query", "check", "select", "retry")      # a call numbered 1 (and 2 for its hedge), not by the job's running count
MAX_COST_CHARS = 24


def format_number(value: float) -> str:
    """A cost in a bounded form: ten significant digits at most, so a sum of floats never prints as a 20-digit repr."""
    return format(value, ".10g")


def format_cost(values: list[float]) -> str:
    return format_number(sum(values)) if values else "-"


def _retry_after(headers) -> float | None:
    raw = headers.get("Retry-After") if headers is not None else None
    if raw is None:
        return None
    try:
        value = float(raw.strip())
    except ValueError:
        return 30.0       # an HTTP date counts as 30 s
    if value != value:
        return 30.0
    return max(value, MIN_RETRY_AFTER)        # 0 or less would make the probe loop tightly


class _Attempt:
    def __init__(self, number: int) -> None:
        self.number = number
        self.attempt_id = str(uuid.uuid4())
        self.request = trace.request.get()
        self.parent_attempt_id = None
        self.dispatched = self.cut = self.body_complete = False
        self.http_status = None
        self.started = time.monotonic()
        self.cancelled = threading.Event()
        self.response = None
        self.done = False
        self.session: str | None = None      # the answer's session, one for every request of the answer (a hedge included)

    def cancel(self) -> None:
        self.cancelled.set()
        if self.request:
            trace.emit("PROVIDER_CANCELLED", **self.request.fields, attempt_id=self.attempt_id, dispatched=self.dispatched)
        response = self.response
        if response is not None:
            try:
                sock = response.fp.raw._sock
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                response.close()
            except Exception:
                pass


def _figure(usage: dict, dotted: str):
    """The number at a dotted path under `usage` (`usage.opencode.list_cost`), taken when it is finite and 0 or more; else None."""
    value = usage
    for segment in str(dotted).split(".")[1:]:
        value = value.get(segment) if isinstance(value, dict) else None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    value = float(value)
    return value if math.isfinite(value) and value >= 0 else None


def _sanitize_upstream(value) -> str:
    if not isinstance(value, str):
        return "-"
    # A reply's provider field is arbitrary remote data, including when it looks like a short word.
    return trace.opaque(value)[:32] if 0 < len(value) <= 1024 else "-"


def rotated_routing(routing) -> dict | None:
    """A copy of a job's routing whose `order` is rotated by one (second entry first), for a query's hedge; None when the
    hedge sends the first request's body (no routing, no `order`, an `order` that is no list or has one entry)."""
    order = routing.get("order") if isinstance(routing, dict) else None
    if not isinstance(order, list) or len(order) < 2:
        return None
    return {**routing, "order": order[1:] + order[:1]}


ROUTER_HOSTS = ("openrouter.ai", "127.0.0.1", "::1")      # a cloud job on one of these hosts goes through a router (SPEC-120 Amendment 1)
RESERVED_WORDS = ("unpinned", "unknown")                   # never an upstream word


def _word(name: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", name.lower())[:32] or "_"


def unpinned_routing(routing) -> str | None:
    """Why a job's routing is not a pin (SPEC-120): `none` (no routing or no `order`), `several_upstreams` (an `order` of two
    or more entries; checked first), `fallbacks_allowed` (one entry, `allow_fallbacks` absent or not false) or `reserved_name`
    (the pinned name would be `unpinned` or `unknown`); None when the routing is pinned: an `order` of exactly one entry and
    `allow_fallbacks = false`."""
    order = routing.get("order") if isinstance(routing, dict) else None
    if not isinstance(order, list) or not order or not isinstance(order[0], str):
        return "none"
    if len(order) >= 2:
        return "several_upstreams"
    if routing.get("allow_fallbacks") is not False:
        return "fallbacks_allowed"
    return "reserved_name" if _word(order[0]) in RESERVED_WORDS else None


def upstream_word(routing) -> str:
    """How an upstream is written in the index, the log and the status: the pinned `order` entry lower-cased, each character
    outside `a-z`, `0-9` and `_` replaced by `_`, cut to 32 characters; `unpinned` for a job that is not pinned."""
    if unpinned_routing(routing) is not None:
        return "unpinned"
    return _word(routing["order"][0])


def job_upstream(job) -> tuple[str, str | None]:
    """(the job's upstream word, why it is unpinned or None) for a cloud embed job (SPEC-120, Amendment 1). A job through a
    router (`ROUTER_HOSTS`) is held by its `order`; any other cloud job is held to its provider, whose name is the word."""
    if job.host in ROUTER_HOSTS:
        why = unpinned_routing(job.routing)
        return ("unpinned", why) if why else (upstream_word(job.routing), None)
    word = _word(job.provider)
    return ("unpinned", "reserved_name") if word in RESERVED_WORDS else (word, None)


class CloudJob:
    """One cloud job: its state machine, its calls and its recovery."""

    def __init__(self, role: str, job: Job, get_key: Callable[[], tuple[Secret | None, str | None]],
                 timing: Timing | None = None, max_threads: int = MAX_REQUEST_THREADS,
                 first_key: tuple[Secret | None, str | None] | None = None) -> None:
        self.role = role                              # embed | rerank | answer
        self.job = job
        self.timing = timing or Timing()
        self.prefix = {"embed": "MODEL", "rerank": "RERANKER", "answer": "ANSWER_JOB"}[role]
        self.function = {"embed": "model_state", "rerank": "reranker_state", "answer": "answer_state"}[role]
        self.get_key = get_key                        # `resolve_key` of the models module: (secret, None) or (None, reason)
        self.opener = make_opener()
        self.cond = threading.Condition()
        self.state = "loading"
        self.reason: str | None = None
        self.since = time.monotonic()
        self.cooldown_until = 0.0
        self.faults_in_row = 0
        self.attempts = 0
        self.backoff = self.timing.backoff_start
        self.next_probe_at = 0.0
        self.dims: int | None = job.dimensions
        self.key: Secret | None = None
        self.key_reason: str | None = None
        self.key_lock = threading.Lock()
        self.first_key = first_key                    # the result of the start's resolution, used once by the first call
        self.slots = threading.BoundedSemaphore(max_threads)       # the request threads of this job, at most
        self.was_ready = False
        self.adopt_hook: Callable[[Any], None] | None = None       # the first valid answer of any purpose goes through it
        self.batch_pending: Callable[[], bool] | None = None       # whether the filler has a batch to retry
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None

    # -- the key ---------------------------------------------------------------------------------------------

    def ensure_key(self) -> tuple[Secret | None, str | None]:
        """The key for a call, read again when there is none or the job is `failed`. One lock: no worker sees a half-set key,
        and a call keeps the key it was given even when the file changes under it."""
        with self.key_lock:
            if self.first_key is not None:
                self.key, self.key_reason = self.first_key
                self.first_key = None
            elif self.key is None or self.state == "failed":
                self.key, self.key_reason = self.get_key()
            return self.key, self.key_reason

    # -- state -----------------------------------------------------------------------------------------------

    def _fields(self) -> dict:
        out = {"provider": self.job.provider, "model": self.job.model, "locality": self.job.locality}
        if self.role == "embed" and self.dims:
            out["dims"] = self.dims
        return out

    def _retry_left_ms(self) -> int:
        return max(int((self.cooldown_until - time.monotonic()) * 1000), 0)

    def status(self) -> dict:
        with self.cond:
            out: dict = {"state": self.state}
            if self.reason:
                out["reason"] = self.reason
            out.update(provider=self.job.provider, model=self.job.model, locality=self.job.locality)
            if self.role == "embed" and self.dims:
                out["dims"] = self.dims
            if self.state in ("unavailable", "failed"):
                out["retry_after_ms"] = self._retry_left_ms()
            return out

    def start_without_probe(self) -> None:
        """The answer job has no probe (a probe would be a paid generation): it is `ready` once its key is read, `failed`
        with the key's refusal when it is not, and the first call after that tries again."""
        op = log.new_operation_id()
        key, reason = self.ensure_key()
        with self.cond:
            if key is not None:
                self._set("ready", None, op, "key")
            else:
                self._set("failed", reason or "key_missing", op, "key")
                self.cooldown_until = 0.0
                self.next_probe_at = float("inf")

    def probe_now(self) -> bool:
        """SPEC-324, A5 (`index` retry): a job that waits to be probed is probed now; a ready or loading one is left as it is.
        Returns whether it changed anything."""
        with self.cond:
            if self.state not in ("unavailable", "failed"):
                return False
            self.cooldown_until = 0.0
            self.next_probe_at = 0.0
            self.cond.notify_all()
            return True

    def probe_due_in(self) -> float:
        with self.cond:
            return max(self.next_probe_at - time.monotonic(), 0.0)

    def gate(self) -> str | None:
        """None when a query may call the job; else the state the answer states."""
        with self.cond:
            if self.state == "ready":
                return None
            if self.state in ("unavailable", "failed") and time.monotonic() >= self.cooldown_until:
                return None
            return self.state

    def _log_state(self, block: str, importance: int, op: str, purpose: str | None, extra: dict | None = None) -> None:
        fields = self._fields()
        fields.update(extra or {})
        log.event(importance, self.function, block, operation_id=op, **fields)

    def _set(self, state: str, reason: str | None, op: str, purpose: str | None, retry_after: float | None = None) -> None:
        """Caller holds the condition."""
        changed = (state, reason) != (self.state, self.reason)
        previous = self.state
        self.state, self.reason = state, reason
        self.faults_in_row = 0
        if state == "ready":
            self.was_ready = True
            self.cooldown_until = 0.0
            self.attempts = 0
            self.backoff = self.timing.backoff_start
            self.next_probe_at = 0.0
        else:
            hold = min(retry_after if retry_after is not None else self.timing.cooldown, self.timing.retry_cap)
            self.cooldown_until = time.monotonic() + hold
            if state == "failed":
                delay = self.timing.failed_probe
            elif retry_after is not None:
                delay = min(retry_after, self.timing.retry_cap)
            else:
                delay = self.backoff
                self.backoff = min(self.backoff * 2, self.timing.backoff_cap)
            self.next_probe_at = time.monotonic() + delay
        if changed:
            if state == "ready":
                self._log_state(f"{self.prefix}_READY", 9, op, purpose, {"load_ms": int((time.monotonic() - self.since) * 1000)})
            else:
                extra = {"reason": reason, "retry_after_ms": self._retry_left_ms(), "purpose": purpose or "-"}
                self._log_state(f"{self.prefix}_{state.upper()}", 10, op, purpose, extra)
            if previous == "ready" or state == "ready":
                self.since = time.monotonic()
        self.cond.notify_all()

    def observe(self, outcome: Outcome, purpose: str, op: str) -> None:
        """Every result of a call moves the state (SPEC-063's table)."""
        with self.cond:
            kind = outcome.kind
            if kind == "ok":
                self._set("ready", None, op, purpose)
                return
            if purpose == "check" and kind in CHECK_NO_CHANGE:
                return               # a reply the check could not use must not shut the answers (SPEC-105, "The job's state")
            if purpose == "select" and kind != "unauthorized":
                return               # a slow or malformed selection never changes search's reranking; only a refused key does (SPEC-106)
            fault = kind == "timeout" and purpose in ("query", "check", "retry")
            # SPEC-106 Amendment 4: the answer job's `bad_answer` of a query or a retry fails its own answer only; it counts in the
            # same run as the timeouts, and the third in a row holds the job. Search's embed and rerank keep SPEC-063's table.
            fault = fault or (kind == "bad_answer" and self.role == "answer" and purpose in ("query", "retry"))
            if fault:
                self.faults_in_row += 1
                if self.faults_in_row >= 3:
                    self._set("unavailable", kind, op, purpose)
                elif self.state != "ready":
                    # A failed call of a job that is not ready (a query after the cool-down) starts the cool-down again;
                    # the state and the count of deadlines in a row are the table's.
                    self.cooldown_until = time.monotonic() + self.timing.cooldown
                return
            state = "failed" if kind in FAILED_KINDS or purpose == "key" else "unavailable"
            self._set(state, kind, op, purpose, outcome.retry_after)

    # -- the calls -------------------------------------------------------------------------------------------

    def _worker(self, attempt: _Attempt, key: Secret, path: str, body: bytes, validate, end: float, results: queue.Queue) -> None:
        try:
            outcome = None
            try:
                outcome = self._send(attempt, key, path, body, validate, end)
            finally:
                if attempt.request:
                    attempt.request.finish(attempt, outcome)
            if not attempt.cancelled.is_set():
                results.put((attempt, outcome))
        finally:
            self.slots.release()

    def _send(self, attempt: _Attempt, key: Secret, path: str, body: bytes, validate, end: float) -> Outcome:
        started = attempt.started
        def done(kind: str, status: str, **extra) -> Outcome:
            return Outcome(kind, status, elapsed_ms=int((time.monotonic() - started) * 1000), **extra)
        answering = self.role == "answer"      # the chat jobs: the client's own user agent and the declared cost figure
        headers = {"Content-Type": "application/json", "User-Agent": ANSWER_USER_AGENT if answering else USER_AGENT}
        if answering and self.job.session_header and attempt.session:
            headers[self.job.session_header] = attempt.session
        if key.reveal():                              # a local answer job may have no key (SPEC-091): no header then
            headers["Authorization"] = "Bearer " + key.reveal()
        request = urllib.request.Request(self.job.base_url + path, data=body, method="POST", headers=headers)
        try:
            left = end - time.monotonic()
            if left <= 0:
                return done("timeout", "timeout")
            if attempt.request:
                attempt.request.dispatch(attempt)
            response = self.opener.open(request, timeout=left)
        except urllib.error.HTTPError as error:
            retry = _retry_after(error.headers)
            code = error.code
            attempt.http_status = code
            try:
                error.close()
            except Exception:
                pass
            if code == 429:
                return done("rate_limited", str(code), retry_after=retry)
            if 500 <= code < 600:
                return done("server_error", str(code), retry_after=retry)
            if code in (401, 403):
                return done("unauthorized", str(code))
            return done("bad_answer", str(code))
        except (TimeoutError, socket.timeout):
            return done("timeout", "timeout")
        except urllib.error.URLError as error:
            if isinstance(error.reason, (TimeoutError, socket.timeout)):
                return done("timeout", "timeout")
            return done("unreachable", "unreachable")
        except OSError:
            return done("unreachable", "unreachable")
        except Exception:
            return done("bad_answer", "-")
        attempt.response = response
        status = str(getattr(response, "status", 200))
        if re.fullmatch(r"[1-5][0-9]{2}", status):
            attempt.http_status = int(status)
        try:
            chunks, size = [], 0
            while True:
                left = end - time.monotonic()
                if left <= 0 or attempt.cancelled.is_set():
                    return done("timeout", "timeout")
                try:
                    response.fp.raw._sock.settimeout(left)
                except Exception:
                    pass
                chunk = response.read1(65536)
                if not chunk:
                    # read1 may report EOF even when Content-Length has not been satisfied.
                    try:
                        remaining = getattr(response, "length", None)
                    except Exception:
                        remaining = None
                        if attempt.request:
                            trace.gap(attempt.request.fields["operation_id"], "transport")
                    attempt.cut = type(remaining) is int and remaining > 0
                    attempt.body_complete = not attempt.cut
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_ANSWER_BYTES:
                    return done("bad_answer", status)
        except (TimeoutError, socket.timeout):
            return done("timeout", "timeout")
        except OSError:
            return done("unreachable", "unreachable")
        except Exception:
            return done("bad_answer", status)
        finally:
            try:
                response.close()
            except Exception:
                pass
        try:
            data = json.loads(b"".join(chunks).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("shape")
        except Exception:
            return done("bad_answer", status, reply_bytes=size)
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        tokens = usage.get("prompt_tokens", usage.get("total_tokens"))
        out_tokens = usage.get("completion_tokens")
        out_tokens = out_tokens if type(out_tokens) is int and 0 <= out_tokens < 10 ** 15 else None
        cost = _figure(usage, self.job.settled_cost) if answering else _figure(usage, DEFAULT_SETTLED_COST)
        if answering and self.job.settled_cost != DEFAULT_SETTLED_COST and cost == 0 and (out_tokens or 0) > 0:
            cost = None      # a declared figure of 0 while the answer produced tokens is unknown, never free (SPEC-064's zero rule)
        tokens = tokens if type(tokens) is int and 0 <= tokens < 10 ** 15 else None
        in_tokens = usage.get("prompt_tokens")
        in_tokens = in_tokens if type(in_tokens) is int and 0 <= in_tokens < 10 ** 15 else None
        details = usage.get("prompt_tokens_details")
        cached = details.get("cached_tokens") if isinstance(details, dict) else None
        cached = cached if type(cached) is int and 0 <= cached < 10 ** 15 else None
        finish = None
        try:
            code = data["choices"][0].get("finish_reason")
            finish = code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,24}", code) else None
        except Exception:
            pass
        try:
            parsed = validate(data)
        except Exception:
            # a 200 that is not an answer keeps what is readable: its real cost (else the cap, by the caller), its tokens, its
            # finish code and its size, never its text (SPEC-106 Amendment 4)
            return done("bad_answer", status, tokens=tokens, cost=cost, out_tokens=out_tokens, finish_reason=finish, reply_bytes=size,
                        in_tokens=in_tokens, cached_tokens=cached)
        allowance = _figure(usage, self.job.drawn_allowance) if answering and self.job.drawn_allowance else None
        return done("ok", status, data=parsed, upstream=_sanitize_upstream(data.get("provider")), tokens=tokens, cost=cost,
                    out_tokens=out_tokens, allowance=allowance, finish_reason=finish, reply_bytes=size,
                    in_tokens=in_tokens, cached_tokens=cached)

    def _log_call(self, op: str, purpose: str, number: int, outcome: Outcome, documents: int) -> None:
        extra = {}
        if outcome.request_id:
            extra["request_id"] = outcome.request_id
        if outcome.attempt_id:
            extra["attempt_id"] = outcome.attempt_id
        if self.role == "answer":
            extra["out_tokens"] = outcome.out_tokens if outcome.out_tokens is not None else "-"
            extra["allowance"] = format_number(outcome.allowance) if outcome.allowance is not None else "-"
        extra["finish_reason"] = outcome.finish_reason if outcome.finish_reason in ("stop", "length", "content_filter", "tool_calls", "function_call") else "-"
        extra["reply_bytes"] = outcome.reply_bytes if outcome.reply_bytes is not None else "-"
        extra["in_tokens"] = outcome.in_tokens if outcome.in_tokens is not None else "-"
        extra["cached_tokens"] = outcome.cached_tokens if outcome.cached_tokens is not None else "-"
        log.event(8 if outcome.kind == "ok" or outcome.status == "abandoned" else 10, "provider_call", "PROVIDER_CALL",
                  operation_id=op, job=self.role, purpose=purpose, provider=self.job.provider, model=self.job.model,
                  host=self.job.host, upstream=outcome.upstream, status=outcome.status, attempt=number, documents=documents,
                  tokens=outcome.tokens if outcome.tokens is not None else "-",
                  cost=format_number(outcome.cost) if outcome.cost is not None else "-", elapsed_ms=outcome.elapsed_ms, **extra)

    def call(self, op: str, purpose: str, path: str, payload: dict, validate, documents: int, *, hedge_after: float | None,
             deadline: float, session: str | None = None) -> Outcome:
        """One call with a whole-call deadline and, when `hedge_after` is given, one hedge. Moves the state once."""
        with trace.Request(op, self.role, purpose) as request:
            request.result = self._call(op, purpose, path, payload, validate, documents, hedge_after, deadline, session)
            request.result.request_id = request.fields["request_id"]
            return request.result

    def _call(self, op, purpose, path, payload, validate, documents, hedge_after, deadline, session):
        key, reason = self.ensure_key()
        if key is None:
            outcome = Outcome(reason or "key_missing", key_refused=True)
            self.observe(outcome, "key", op)
            return outcome
        if purpose not in NUMBERED_PER_ATTEMPT:
            with self.cond:
                self.attempts += 1
                number = self.attempts
        else:
            number = 1
        hedge_body = None
        if hedge_after is not None:
            routing = rotated_routing(payload.get("provider"))
            if routing is not None:
                hedge_body = json.dumps({**payload, "provider": routing}).encode()      # a copy: the payload is not changed
        if session is None and self.role == "answer" and self.job.session_header:
            session = str(uuid.uuid4())      # one per answer (the caller passes its own for a check, so both share it), never from content
        outcome = self._adopted(self._run(op, purpose, key, path, json.dumps(payload).encode(), validate, documents, hedge_after,
                                          deadline, number, hedge_body, session))
        self.observe(outcome, purpose, op)
        return outcome

    def _adopted(self, outcome: Outcome) -> Outcome:
        """The first valid answer of any purpose is shown to the adopt hook before the state moves and before any vector of
        it is stored or compared."""
        if outcome.ok and self.adopt_hook:
            try:
                self.adopt_hook(outcome.data)
            except Exception:
                return Outcome("bad_answer", outcome.status, elapsed_ms=outcome.elapsed_ms, requests=outcome.requests)
        return outcome

    def _run(self, op, purpose, key, path, body, validate, documents, hedge_after, deadline, number,
             hedge_body: bytes | None = None, session: str | None = None) -> Outcome:
        start = time.monotonic()
        end = start + deadline
        results: queue.Queue = queue.Queue()
        attempts: list[_Attempt] = []

        def launch(n: int, wait: bool) -> bool:
            """Start a request thread when the job has a free slot (a hedge never waits for one)."""
            got = self.slots.acquire(timeout=max(end - time.monotonic(), 0.0)) if wait else self.slots.acquire(blocking=False)
            if not got:
                return False
            attempt = _Attempt(n)
            attempt.session = session
            if n == 2:
                attempt.parent_attempt_id = attempts[0].attempt_id
            elif attempt.request:
                attempt.parent_attempt_id = attempt.request.fields.get("retry_of")
            attempts.append(attempt)
            try:
                threading.Thread(target=self._worker, args=(attempt, key, path, hedge_body if n == 2 and hedge_body is not None else body, validate, end, results), daemon=True,
                                 name=f"request-{self.role}").start()
            except BaseException:
                attempts.pop()
                self.slots.release()
                raise
            return True

        def numbered(attempt: _Attempt) -> int:
            return attempt.number if purpose in NUMBERED_PER_ATTEMPT else number

        def record(attempt, result):
            if attempt.request:
                result.request_id = attempt.request.fields["request_id"]
            if attempt.dispatched:
                result.attempt_id = attempt.attempt_id
            self._log_call(op, purpose, numbered(attempt), result, documents)

        hedged = False
        if not launch(1, True):         # every slot stayed taken by calls that hang until the deadline
            outcome = Outcome("timeout", "timeout", elapsed_ms=int((time.monotonic() - start) * 1000), requests=0)
            if trace.request.get():
                outcome.request_id = trace.request.get().fields["request_id"]
            self._log_call(op, purpose, 1 if purpose in NUMBERED_PER_ATTEMPT else number, outcome, documents)   # nothing was sent, and the log says so
            return outcome
        open_attempts = 1
        last: Outcome | None = None
        while True:
            now = time.monotonic()
            wake = end
            if hedge_after is not None and not hedged:
                wake = min(end, start + hedge_after)
            try:
                attempt, outcome = results.get(timeout=max(wake - now, 0.0))
            except queue.Empty:
                now = time.monotonic()
                if hedge_after is not None and not hedged and now < end:
                    hedged = True
                    if launch(2, False):
                        open_attempts += 1
                    continue
                for pending in attempts:
                    if not pending.done:
                        pending.done = True
                        pending.cancel()
                        record(pending, Outcome("timeout", "timeout", elapsed_ms=int((time.monotonic() - pending.started) * 1000)))
                return Outcome("timeout", "timeout", elapsed_ms=int((time.monotonic() - start) * 1000), requests=len(attempts))
            attempt.done = True
            record(attempt, outcome)
            if outcome.ok:
                for other in attempts:
                    if not other.done:
                        other.done = True
                        other.cancel()
                        record(other, Outcome("abandoned", "abandoned", elapsed_ms=int((time.monotonic() - other.started) * 1000)))
                outcome.requests = len(attempts)
                return outcome
            last = outcome
            open_attempts -= 1
            if not hedged or open_attempts == 0:
                last.requests = len(attempts)
                return last

    # -- recovery ---------------------------------------------------------------------------------------------

    def start(self, probe_payload: dict, validate, documents: int = 1) -> None:
        """Start the supervisor: the probe now, and again without a query while the job is not ready."""
        self.thread = threading.Thread(target=self._supervise, args=(probe_payload, validate, documents),
                                       name=f"job-{self.role}", daemon=True)
        self.thread.start()

    def shutdown(self) -> None:
        self.stop.set()
        with self.cond:
            self.cond.notify_all()
        if self.thread:
            self.thread.join(timeout=5)

    def probe(self, probe_payload: dict, validate, documents: int) -> Outcome:
        return self.call(log.new_operation_id(), "probe", "/embeddings" if self.role == "embed" else "/rerank",
                         probe_payload, validate, documents, hedge_after=None, deadline=self.timing.probe_deadline)

    def _supervise(self, probe_payload: dict, validate, documents: int) -> None:
        log.event(8, "model_state" if self.role == "embed" else "reranker_state", f"{self.prefix}_LOADING",
                  operation_id=log.new_operation_id(), **self._fields())
        while not self.stop.is_set():
            # The database read happens before the lock is taken: a slow read must not hold what observe and gate wait on.
            pending = self.batch_pending is not None and self.state == "unavailable" and self.batch_pending()
            with self.cond:
                if self.state == "ready":
                    self.cond.wait(0.5)
                    continue
                wait = self.next_probe_at - time.monotonic()
                if wait > 0:
                    self.cond.wait(min(wait, 0.5))
                    continue
                if pending and self.state == "unavailable":
                    self.cond.wait(0.25)       # the filler retries its batch on this schedule; the probe waits for no batch
                    continue
            if self.stop.is_set():
                return
            try:
                self.probe(probe_payload, validate, documents)
            except Exception as error:     # never let the supervisor die
                log.event(10, "job_supervisor", "JOB_PROBE_FAILED", operation_id=log.new_operation_id(), job=self.role,
                          error_class=type(error).__name__)
                with self.cond:
                    self.next_probe_at = time.monotonic() + self.timing.failed_probe

    def wait_ready(self, timeout: float) -> bool:
        with self.cond:
            if self.state != "ready":
                self.cond.wait(timeout)
            return self.state == "ready"


# -- the shapes of the providers' answers ------------------------------------------------------------------------------


def embeddings_validator(count: int, dims: int | None) -> Callable[[dict], Any]:
    def validate(data: dict):
        import numpy as np

        rows = data.get("data")
        if not isinstance(rows, list) or len(rows) != count:
            raise ValueError("count")
        vectors: list = [None] * count
        for row in rows:
            index, vector = row.get("index"), row.get("embedding")
            if type(index) is not int or not 0 <= index < count or vectors[index] is not None or not isinstance(vector, list) or not vector:
                raise ValueError("row")
            vectors[index] = vector
        width = len(vectors[0])
        if any(len(v) != width for v in vectors) or (dims is not None and width != dims):
            raise ValueError("width")
        matrix = np.asarray(vectors, dtype=np.float32)
        if not np.isfinite(matrix).all():
            raise ValueError("value")
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        if (norms == 0).any():
            raise ValueError("zero")
        return matrix / norms
    return validate


def rerank_validator(count: int) -> Callable[[dict], list[float]]:
    def validate(data: dict) -> list[float]:
        rows = data.get("results")
        if not isinstance(rows, list) or len(rows) != count:
            raise ValueError("count")
        scores: list = [None] * count
        for row in rows:
            index, score = row.get("index"), row.get("relevance_score")
            if (type(index) is not int or not 0 <= index < count or scores[index] is not None
                    or not isinstance(score, (int, float)) or isinstance(score, bool) or score != score):
                raise ValueError("row")
            scores[index] = round(min(max(float(score), 0.0), 1.0), 6)
        return scores
    return validate
