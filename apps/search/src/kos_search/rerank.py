"""The rerank job: scores how well each of the first units of an answer answers the query (SPEC-063, "Ranking")."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from kos_search import log
from kos_search.jobs import CloudJob, rerank_validator

RERANK_DEPTH = 20


@dataclass
class Reranked:
    scores: list[float] | None = None      # one 0..1 score per document, in the order sent
    status: str | None = None              # the status the answer states when there are no scores
    ms: int = 0
    requests: int = 0
    costs: list[float] = field(default_factory=list)


class Reranker:
    def __init__(self, job: CloudJob | None = None, start_state: tuple[str, str | None] | None = None) -> None:
        self.job = job
        self.start_state = start_state or ("not_configured", None)

    @property
    def state(self) -> str:
        return self.job.state if self.job else self.start_state[0]

    @property
    def reason(self) -> str | None:
        return self.job.reason if self.job else self.start_state[1]

    def status(self) -> dict:
        if self.job:
            return self.job.status()
        out: dict = {"state": self.start_state[0]}
        if self.start_state[1]:
            out["reason"] = self.start_state[1]
        return out

    def start(self) -> None:
        if not self.job:
            state, reason = self.start_state
            if state == "failed":       # failed by its description: logged once, no probe
                log.event(10, "reranker_state", "RERANKER_FAILED", operation_id=log.new_operation_id(), reason=reason, purpose="config")
            else:
                fields = {"reason": reason} if reason else {}
                log.event(8, "reranker_state", "RERANKER_NOT_CONFIGURED", operation_id=log.new_operation_id(), **fields)
            return
        payload = {"model": self.job.job.model, "query": "probe", "documents": ["probe"], "top_n": 1, "return_documents": False}
        if self.job.job.routing:
            payload["provider"] = self.job.job.routing
        self.job.start(payload, rerank_validator(1))

    def stop(self) -> None:
        if self.job:
            self.job.shutdown()

    def precheck(self) -> str | None:
        """None when a query may call the job; else the status the answer states."""
        if not self.job:
            return self.start_state[0]
        return self.job.gate()

    def rerank(self, query: str, documents: list[str], operation_id: str) -> Reranked:
        job = self.job
        started = time.monotonic()
        payload = {"model": job.job.model, "query": query, "documents": documents, "top_n": len(documents),
                   "return_documents": False}
        if job.job.routing:
            payload["provider"] = job.job.routing
        outcome = job.call(operation_id, "query", "/rerank", payload, rerank_validator(len(documents)), len(documents),
                           hedge_after=job.timing.rerank_hedge, deadline=job.timing.rerank_deadline)
        result = Reranked(ms=int((time.monotonic() - started) * 1000), requests=outcome.requests,
                          costs=[outcome.cost] if outcome.cost is not None else [])
        if outcome.ok:
            result.scores = outcome.data
        else:
            result.status = outcome.engine_status
        return result
