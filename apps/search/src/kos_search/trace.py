"""Content-free observations. Scopes stay on the caller, immutable IDs travel with each transport attempt."""

from __future__ import annotations

import hashlib
import re
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from kos_search import log


def emit(block, importance=8, **fields):
    try:
        log.event(importance, "search_trace", block, **fields)
    except Exception:
        # A broken sink must not change the return value or retry a paid action.
        pass


def gap(op, boundary):
    emit("SEARCH_TRACE_GAP", operation_id=op, trace_boundary=boundary)


_caller = ContextVar("search_caller", default={})
request = ContextVar("search_request", default=None)


@contextmanager
def caller(**fields):
    token = _caller.set({k: v for k, v in fields.items() if v is not None})
    try:
        yield
    finally:
        _caller.reset(token)


def result_fields(outcome):
    if outcome is None:
        return dict(provider_outcome="unknown", provider_reason="interrupted")
    if outcome.key_refused:
        return dict(provider_outcome="refused", provider_reason="key")
    if outcome.ok:
        return dict(provider_outcome="ok")
    reason = outcome.kind
    if reason not in ("timeout", "unauthorized", "rate_limited", "server_error", "bad_answer", "unreachable"):
        reason = "other"
    if reason == "bad_answer" and outcome.finish_reason == "length":
        return dict(provider_outcome="cut", provider_reason="length")
    status = "timeout" if reason == "timeout" else "refused" if reason in ("unauthorized", "rate_limited") else "failed"
    return dict(provider_outcome=status, provider_reason=reason)


class Request:
    def __init__(self, op, role, purpose):
        stage = purpose if purpose in ("route", "select", "check") else role
        self.fields = dict(operation_id=op, request_id=str(uuid.uuid4()), job=role, purpose=purpose,
                           provider_stage=stage, **_caller.get())
        if stage == "answer":
            self.fields.setdefault("writer_round", 2 if purpose == "retry" else 1)
        self.lock = threading.Lock()
        self.sent = []
        self.result = None
        self.refusal = None

    def __enter__(self):
        self.token = request.set(self)
        emit("PROVIDER_REQUESTED", **self.fields)
        return self

    def __exit__(self, *_):
        request.reset(self.token)
        outcome = self.result
        summary = result_fields(outcome)
        if self.refusal:
            summary.update(provider_outcome="refused", provider_reason=self.refusal)
        if outcome is not None and outcome.ok and outcome.attempt_id:
            summary["winner_id"] = outcome.attempt_id
        with self.lock:
            count = len(self.sent)
            # A timeout may be returned by the coordinator, not a worker.
            # Attribute it only when there was exactly one physical send.
            if count == 1 and outcome is not None and not outcome.attempt_id:
                outcome.attempt_id = self.sent[0]
        emit("PROVIDER_CLOSED", **self.fields, dispatch_count=count, **summary)

    def dispatch(self, attempt):
        with self.lock:
            self.sent.append(attempt.attempt_id)
            attempt.dispatched = True
        parent = attempt.parent_attempt_id
        relation = dict(attempt_kind="initial")
        if parent:
            relation.update(attempt_kind="hedge" if attempt.number == 2 else "retry", parent_attempt_id=parent)
        emit("PROVIDER_DISPATCHED", **self.fields, attempt_id=attempt.attempt_id, **relation)

    def finish(self, attempt, outcome):
        if not attempt.dispatched:
            return
        details = result_fields(outcome)
        if outcome is not None:
            details["cost"] = "-" if outcome.cost is None else format(outcome.cost, ".10g")
        if attempt.http_status is not None:
            details["http_status"] = attempt.http_status
        if attempt.cut:
            details.update(provider_outcome="cut", provider_reason="incomplete")
        elif outcome is not None and outcome.finish_reason == "length":
            details.update(provider_outcome="cut", provider_reason="length")
        elif attempt.cancelled.is_set() and not attempt.body_complete and attempt.response is not None:
            details.update(provider_outcome="cancelled", provider_reason="local_cancel")
        emit("PROVIDER_FINISHED", **self.fields, attempt_id=attempt.attempt_id, local_cancel=attempt.cancelled.is_set(),
             body_complete=attempt.body_complete, **details)


def denied(op, role, purpose, reason):
    with Request(op, role, purpose) as refused:
        refused.refusal = reason


def spend(op, row, state, amount):
    if row is not None:
        emit("ANSWER_SPEND", operation_id=op, ledger_row=row, spend_state=state, booked_cost=format(amount, ".10g"))


def opaque(identifier):
    return hashlib.sha256(identifier.encode("utf-8", "surrogatepass")).hexdigest()


def identity(content, unit, note, epoch):
    def digest(value):
        return value[7:] if isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value) else "-"

    return dict(digest=digest(content), unit_sha256=opaque(unit), note_sha256=digest(note), epoch=epoch)


def ranking(op, fused, note_rows, reranked, kept, ranks):
    try:
        rerank_order = {key: n for n, key in enumerate(reranked, 1)}
        for n, key in enumerate(fused, 1):
            cid, unit = key
            note = note_rows[cid]["row"]
            emit("QUERY_RANKED", operation_id=op, fused_rank=n, rerank_ordinal=rerank_order.get(key, 0),
                 rank=ranks.get(key, 0), rank_result="returned" if key in ranks else "limit" if key in kept else "note_cap",
                 **identity(cid, unit, note["note_content_id"], note["epoch"]))
    except Exception:
        gap(op, "ranking")


def selection(op, search_id, reused, notes, chosen, passages, max_passages):
    try:
        emit("ANSWER_SEARCH", operation_id=op, search_operation_id=search_id, search_reused=reused,
             units=sum(len(note["units"]) for note in notes))
        selected = {(p["contentId"], p["unitId"]): p["n"] for p in chosen}
        order = sorted((u["rank"], note["contentId"], u["unitId"]) for note in notes for u in note["units"])
        last = max((rank for rank, cid, unit in order if (cid, unit) in selected), default=0)
        for rank, cid, unit in order:
            n = selected.get((cid, unit))
            result = "chosen" if n else "transcripts"
            if n and n > len(passages):
                result = "budget"
            elif not n and len(selected) == max_passages and rank > last:
                result = "limit"
            emit("ANSWER_SELECTION", operation_id=op, rank=rank, passage=n or 0, selection_result=result)
    except Exception:
        gap(op, "selection")


def graph_selection(op, candidates, selected, facts):
    try:
        chosen = {item.key for item in selected}
        supplied = {f["assertion"]: f["n"] for f in facts}
        for ordinal, item in enumerate(candidates, 1):
            if ordinal > 256:
                gap(op, "graph")
                break
            emit("ANSWER_GRAPH_SELECTION", operation_id=op, graph_ordinal=ordinal, assertion_sha256=opaque(item.key),
                 selected=item.key in chosen, fact=supplied.get(item.key, 0))
    except Exception:
        gap(op, "graph")


def inputs(op, passages, facts, context_chars):
    # Shared writer input for both rounds. Actual sends are witnessed at dispatch.
    try:
        for p in passages:
            source = p.get("sourceRange")
            coordinates = {}
            if source is not None:
                if all(type(source.get(k)) is int and 0 <= source[k] < 10**15 for k in ("offset", "bytes")):
                    coordinates.update(source_offset=source["offset"], source_bytes=source["bytes"])
                else:
                    gap(op, "input")
            emit("ANSWER_PASSAGE", operation_id=op, passage=p["n"], passage_origin=p["origin"],
                 **identity(p["contentId"], p["unitId"], p["note"]["contentId"], p["note"]["epoch"]),
                 note_offset=p["range"]["offset"], note_bytes=p["range"]["bytes"], sent_bytes=p["sentBytes"],
                 context_chars=min(context_chars, len(p["context"])), sent_whole=p["sentWhole"], stale=p["_stale"], **coordinates)
            if len(p["fileIds"]) > 64:
                gap(op, "holders")
            for ordinal, file_id in enumerate(p["fileIds"][:64], 1):
                emit("ANSWER_HOLDER", operation_id=op, passage=p["n"], holder_ordinal=ordinal, file_sha256=opaque(file_id))
        for f in facts:
            emit("ANSWER_FACT", operation_id=op, fact=f["n"], passage=f["passage"], assertion_sha256=opaque(f["assertion"]),
                 verified=bool(f.get("verified")), current=f["current"])
    except Exception:
        gap(op, "input")


def round_result(op, number, outcome, parse_error):
    fields = dict(operation_id=op, writer_round=number)
    if outcome.request_id:
        fields["request_id"] = outcome.request_id
    if outcome.attempt_id:
        fields["attempt_id"] = outcome.attempt_id
    if outcome.ok:
        emit("ANSWER_ROUND", **fields, parse_state="parsed", statements=len(outcome.data["statements"]),
             reply_answerable=outcome.data["answerable"])
    elif outcome.kind == "bad_answer" and outcome.status.startswith("2"):
        emit("ANSWER_ROUND", **fields, parse_state="invalid", reply_error=parse_error or "other")
    else:
        emit("ANSWER_ROUND", **fields, parse_state="unavailable")
    return fields


_writer = ContextVar("search_writer", default=None)


class Writer:
    """Bridge original ordinals across validation and the checker's independent numbering."""
    def __init__(self, fields):
        self.fields = fields
        self.remaining = 512

    def __enter__(self):
        self.token = _writer.set(self)
        return self

    def __exit__(self, *_):
        _writer.reset(self.token)

    def event(self, block, candidate, importance=8, **fields):
        if self.remaining > 0:
            emit(block, importance, **self.fields, candidate=candidate, **fields)
        elif self.remaining == 0:
            gap(self.fields["operation_id"], "writer")
        if self.remaining >= 0:
            self.remaining -= 1

    def candidate(self, ordinal, statement, count, facts):
        self.event("ANSWER_CANDIDATE", ordinal, reply_cites=len(statement["cites"]), reply_facts_listed=len(statement.get("facts", ())))
        for name, refs in (("passage", statement["cites"]), ("fact", statement.get("facts", ()))):
            for pos, n in enumerate(refs, 1):
                if self.remaining < 0:
                    return
                supplied = 1 <= n <= count if name == "passage" else n in facts
                self.event("ANSWER_REFERENCE", ordinal, ref_kind=name, ref_ordinal=pos, ref_number=n if 0 < n < 10**9 else 0,
                           ref_state="ignored" if name == "fact" and not facts else "supplied" if supplied else "missing")


def writer():
    return _writer.get()
