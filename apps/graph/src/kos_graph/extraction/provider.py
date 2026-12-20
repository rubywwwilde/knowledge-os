"""Direct model observations. The deadline and the socket may finish separately."""

from contextvars import ContextVar
import uuid

from kos_graph import log


active = ContextVar("graph_send", default=None)


def current_attempt_id() -> str | None:
    request = active.get()
    return request.attempt_id if request else None


def result(outcome, reason=None):
    fields = {"provider_outcome": outcome}
    if reason:
        fields["provider_reason"] = reason
    return fields


class DirectRequest:
    """One get, including serial transport retries. Schema retries have their own get."""

    def __init__(self, run, number, stage, ordinal, root):
        self.request_id = str(uuid.uuid4())
        self.fields = dict(run=run, request_id=self.request_id, provider_stage="graph_direct",
                           attempt=number, stage=stage, stage_attempt=ordinal)
        if root is not None:
            self.fields["root"] = root
        self.dispatched = 0
        self.parent = self.attempt_id = self.http_status = None
        self.logical = result("unknown", "unknown")
        self.started = self.detached = False
        self.event("PROVIDER_REQUESTED")

    def event(self, block, **fields):
        log.event(7, "model", block, **self.fields, **fields)

    def dispatch(self):
        if not self.started:
            self.started = True
            self.dispatched += 1
            retry = dict(attempt_kind="retry", parent_attempt_id=self.parent) if self.parent else dict(attempt_kind="initial")
            self.event("PROVIDER_DISPATCHED", attempt_id=self.attempt_id, **retry)
            self.parent = self.attempt_id

    def finish(self, outcome, reason=None):
        fields = result(outcome, reason)
        if not self.detached:
            self.logical = fields
        if self.started:
            status = {} if self.http_status is None else dict(http_status=self.http_status)
            self.event("PROVIDER_FINISHED", attempt_id=self.attempt_id, **status, **fields)
            self.started = False

    def close(self):
        winner = {"winner_id": self.parent} if self.parent and self.logical["provider_outcome"] == "ok" else {}
        self.event("PROVIDER_CLOSED", dispatch_count=self.dispatched, **self.logical, **winner)

    def send(self, transport, url, headers, body):
        self.attempt_id = str(uuid.uuid4())
        self.http_status = None
        token = active.set(self)
        try:
            # For an injected adapter, post itself is the transport boundary.
            # The built-in adapter reports the write after DNS, connect and TLS.
            if not getattr(transport, "observes_send", False):
                self.dispatch()
            response = transport.post(url, headers, body)
            self.http_status = response.status
            if response.status != 200:
                self.finish("refused" if 400 <= response.status < 500 else "failed", "http_status")
            return response
        except TimeoutError:
            if self.detached:
                self.logical = result("timeout", "timeout")
            else:
                self.finish("timeout", "timeout")
            raise
        except Exception:
            self.finish("failed", "transport")
            raise
        finally:
            active.reset(token)
