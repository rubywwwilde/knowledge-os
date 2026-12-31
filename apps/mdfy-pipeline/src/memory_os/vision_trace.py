"""One Door unit owns the Vision calls made while converting its source."""

from contextlib import contextmanager
from contextvars import ContextVar
from itertools import count
from uuid import uuid4

from . import page_spend
from .page_gate import KEYS, LIMIT


_unit = ContextVar("vision_unit", default=None)
_slot = ContextVar("vision_slot", default=None)
current = ContextVar("vision_request", default=None)


@contextmanager
def unit(trace):
    with _unit.set((trace, count(1))), page_spend.counting(trace):
        yield


@contextmanager
def slot(choice):
    # An office ordinal can denote a slide or sheet, and a scan is a picture
    # on a particular PDF page. Retain their separate source coordinates.
    coordinates = {key: choice[key] for key in ("page", "picture", "sheet", "slide", "occurrence")
                   if type(choice.get(key)) is int and 0 < choice[key] < 10**9}
    with _slot.set(coordinates):
        yield


def picture(ordinal):
    """The picture's own number: an Office reader's ordinal can be a slide or a sheet, and its slot knows the picture."""
    return (_slot.get() or {}).get("picture", ordinal)


def _result(reason):
    if reason is None:
        return {"provider_outcome": "ok"}
    if reason in ("model_refused", "model_not_configured", "model_budget", "source_not_authorized",
                  "page_not_authorized", "visual_unit_not_authorized", "model_request_invalid",
                  "egress_not_allowed", "model_abstained", "native_text_repeated", "model_output_limit", *KEYS):
        outcome = "refused"
    elif reason in LIMIT:
        outcome, reason = "refused", "budget"
    elif reason == "model_timeout":
        outcome = "timeout"
    elif reason == "model_answer_truncated":
        outcome = "cut"
    elif reason in ("model_answer_invalid", "model_unreachable", "model_unavailable", "model_response_limit", "invalid_page_answer"):
        outcome = "failed"
    else:
        outcome, reason = "failed", "preflight"
    return {"provider_outcome": outcome, "provider_reason": reason}


class _Request:
    def __init__(self, trace, **scope):
        self.trace = trace
        self.scope = dict(scope, request_id=str(uuid4()), provider_stage="vision", job="read_pages")
        self.attempt_id = None
        self.dispatched = False
        self.gap = None

    def emit(self, block, **facts):
        try:
            self.trace(8, block, **self.scope, **facts)
        except Exception:
            pass  # Dropping evidence cannot change a conversion or cause another model call.

    def prepare(self):
        self.attempt_id = str(uuid4())
        self.gap = "receipt_missing"
        return self.attempt_id

    def receipt(self, envelope):
        if not isinstance(envelope, dict) or not {"attempt_id", "dispatched"} <= envelope.keys():
            return
        status = envelope.get("http_status")
        if (envelope["attempt_id"] != self.attempt_id or type(envelope["dispatched"]) is not bool
                or envelope.keys() - {"attempt_id", "dispatched", "http_status", "error", "content",
                                      "child_end", "transport_error"}
                or ("http_status" in envelope and (type(status) is not int or not 100 <= status <= 599))
                or ("content" in envelope) == ("error" in envelope)
                or ("error" in envelope and not isinstance(envelope["error"], str))
                or (not envelope["dispatched"] and ("content" in envelope or status is not None))):
            self.gap = "receipt_invalid"
            return
        self.gap = None
        self.dispatched = envelope["dispatched"]
        if self.dispatched:
            self.emit("PROVIDER_DISPATCHED", attempt_id=self.attempt_id, attempt_kind="initial")
            self.emit("PROVIDER_FINISHED", attempt_id=self.attempt_id, **_result(envelope.get("error")),
                      **({"http_status": status} if status is not None else {}))

    def close(self, error):
        facts = {}
        if self.gap:
            # The child may have sent the request. Count only witnessed dispatches.
            facts.update(provider_outcome="unknown", provider_reason=self.gap, pending_attempt_id=self.attempt_id)
        elif error is not None:
            facts.update(_result(error.args[0] if error.args and isinstance(error.args[0], str) else "preflight"))
        elif self.dispatched:
            facts.update(provider_outcome="ok", winner_id=self.attempt_id)
        else:
            facts.update(provider_outcome="unknown", provider_reason="receipt_missing")
        self.emit("PROVIDER_CLOSED", dispatch_count=int(self.dispatched), **facts)


@contextmanager
def reading(unit_kind, ordinal, mode, retry):
    owner = _unit.get()
    if owner is None:
        yield
        return
    trace, sequence = owner
    request = _Request(trace, vision_call=next(sequence), vision_unit="page" if unit_kind == "page" else "picture",
                       ordinal=ordinal if type(ordinal) is int and 0 < ordinal < 10**9 else 0,
                       vision_mode=mode if type(mode) is str and mode in ("scan", "mixed", "describe") else "invalid",
                       diagram_retry=retry is True, **(_slot.get() or {}))
    with current.set(request):
        request.emit("PROVIDER_REQUESTED")
        try:
            yield
        except BaseException as error:
            request.close(error)
            raise
        else:
            request.close(None)
