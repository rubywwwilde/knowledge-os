"""Controlled transport and answer observations on invented inputs."""

import json
import threading
import uuid

from kos_search import trace
from kos_search.answer import answer_validator
from kos_search.jobs import CloudJob, Job, Secret, Timing
from test_answer import fake_search, rig, unit


def events(lines, block):
    return [dict(item.split("=", 1) for item in line.split(f"[{block}] ")[1].split())
            for line in lines.splitlines() if f"[{block}] " in line]


def test_transport_ids_join_reverse_finish_and_local_cancellation(monkeypatch, capfd):
    job = Job("invented", "chat-completions", "http://127.0.0.1:1", "model", None, None, "local", None, {})
    cloud = CloudJob("answer", job, lambda: (Secret("private-marker"), None))
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    ids, active = [], threading.local()
    original = cloud._send

    def observe(attempt, *args):
        active.attempt = attempt.attempt_id
        return original(attempt, *args)

    class Response:
        status = 200
        def read1(self, _limit):
            if hasattr(self, "read"):
                return b""
            self.read = True
            return json.dumps({"choices": [{"message": {"content": '{"answerable":false,"statements":[]}'}}]}).encode()

        def close(self):
            pass

    def send(request, timeout):
        assert "private-marker" not in request.full_url
        ids.append(active.attempt)
        if len(ids) == 1:
            entered.set()
            assert release.wait(3)
        return Response()

    finish = trace.Request.finish

    def record(self, attempt, outcome):
        finish(self, attempt, outcome)
        if attempt.attempt_id == ids[0]:
            finished.set()

    monkeypatch.setattr(trace.Request, "finish", record)
    monkeypatch.setattr(cloud, "_send", observe)
    monkeypatch.setattr(cloud.opener, "open", send)
    outcome = cloud.call(str(uuid.uuid4()), "query", "/chat/completions", {"model": "model"}, answer_validator(), 1,
                         hedge_after=0.08, deadline=2)
    assert entered.is_set() and outcome.ok and len(set(ids)) == 2
    release.set()
    assert finished.wait(2)
    logs = capfd.readouterr().err
    assert "private-marker" not in logs
    dispatched = events(logs, "PROVIDER_DISPATCHED")
    assert [e["attempt_id"] for e in dispatched] == ids
    assert dispatched[1]["parent_attempt_id"] == ids[0] and dispatched[1]["attempt_kind"] == "hedge"
    assert [e["attempt_id"] for e in events(logs, "PROVIDER_FINISHED")] == ids[::-1]
    assert events(logs, "PROVIDER_CANCELLED")[0]["attempt_id"] == ids[0]
    closed, = events(logs, "PROVIDER_CLOSED")
    assert (closed["dispatch_count"], closed["winner_id"]) == ("2", ids[1])
    assert trace.request.get() is None


def test_unsent_key_denial_and_transport_cut(monkeypatch, capfd):
    job = Job("invented", "chat-completions", "http://127.0.0.1:1", "model", None, None, "local", None, {})
    cloud = CloudJob("answer", job, lambda: (None, "key_missing"))
    def call():
        return cloud.call(str(uuid.uuid4()), "query", "/chat/completions", {}, answer_validator(), 1, hedge_after=None, deadline=2)

    assert call().key_refused
    lines = capfd.readouterr().err
    assert not events(lines, "PROVIDER_DISPATCHED")
    closed, = events(lines, "PROVIDER_CLOSED")
    assert (closed["dispatch_count"], closed["provider_outcome"]) == ("0", "refused")

    class Short:
        status, length = 200, 9
        def read1(self, _limit):
            return b""
        def close(self):
            pass

    cloud.get_key = lambda: (Secret(""), None)
    monkeypatch.setattr(cloud.opener, "open", lambda *args, **kwargs: Short())
    assert call().kind == "bad_answer"
    finished, = events(capfd.readouterr().err, "PROVIDER_FINISHED")
    assert (finished["http_status"], finished["body_complete"], finished["provider_outcome"]) == ("200", "false", "cut")


def test_mixed_statement_lineage_reuse_and_untrusted_fields(rig, capfd):
    marker = "hidden_marker"
    result = fake_search([unit(1, 'A green dome covered the west wing.'), unit(2, marker, family="speech")])
    result["notes"][0]["fileIds"] = [marker]
    answer = {"answerable": True, "statements": [
        {"text": 'The "green dome" is present. The "hidden_marker" is missing.', "cites": [1]},
        {"text": marker, "cites": [10**30]},
        {"text": "An arch was approved.", "cites": [1], "kinds": ["decision"]},
        {"text": "The west wing has a dome.", "cites": [1], "facts": [7]},
    ]}
    made, stub = rig(lambda _: answer, result=result)
    stub.finish_reason = marker
    stub.upstream = marker
    stub.check_fn = lambda _: {"verdicts": [
        {"item": "S1", "verdict": "overstated", "reason": "stronger_than_source", "absence": False, "support": []},
        {"item": "S2", "verdict": "unsupported", "reason": "not_in_passages", "absence": False, "support": []},
        {"item": "S3", "verdict": "supported", "reason": "matches", "absence": False, "support": [1]}]}
    query = "What was above the wing?"
    first = str(uuid.uuid4())
    made.ask(query=query, op=first)
    capfd.readouterr()
    served = made.ask(query=query, op=str(uuid.uuid4()), search_operation_id=first)
    logs = capfd.readouterr().err
    assert marker not in logs and "SEARCH_TRACE_GAP" not in logs
    assert served["searchReused"] is True and events(logs, "ANSWER_SEARCH")[0]["search_operation_id"] == first
    assert [e["quote_state"] for e in events(logs, "ANSWER_QUOTE")] == ["text", "miss"]
    assert [(e["candidate"], e["category"]) for e in events(logs, "ANSWER_REMOVAL")] == [
        ("1", "meaning"), ("2", "passage"), ("3", "meaning")]
    item, = events(logs, "ANSWER_RETAINED")
    assert item["candidate"] == "4" and item["statement_id"] == served["answer"]["statements"][0]["id"]
    assert events(logs, "ANSWER_VERDICT")[0]["check_ordinal"] == "1"
    assert [e["ref_state"] for e in events(logs, "ANSWER_REFERENCE") if e["ref_kind"] == "fact"] == ["ignored"]
    requests = events(logs, "PROVIDER_REQUESTED")
    assert len(requests) == 2
    for request in requests:
        assert [e["spend_state"] for e in events(logs, "ANSWER_SPEND") if e["ledger_row"] == request["ledger_row"]] == [
            "reserved", "settled"]


def test_writer_rounds_and_malformed_reply(rig, capfd):
    replies = iter(["The bridge opens in spring.", "Мост откроют весной."])
    made, stub = rig(lambda _: {"answerable": True, "statements": [{"text": next(replies), "cites": [1]}]},
                     result=fake_search([unit(1, "Мост откроют весной.")]), timing=Timing())
    served = made.ask(query="Когда откроют мост?")
    logs = capfd.readouterr().err
    first, retry = events(logs, "ANSWER_ROUND")
    assert first["attempt_id"] != retry["attempt_id"]
    assert events(logs, "ANSWER_REMOVAL")[0]["writer_round"] == "1"
    assert events(logs, "ANSWER_RETAINED")[0]["writer_round"] == "2" and served["answer"]["state"] == "answered"
    assert events(logs, "PROVIDER_REQUESTED")[1]["repair_of"] == first["attempt_id"]
    stub.chat_fn = lambda _: "invalid-anonymous-marker"
    made.ask(query="Когда откроют мост?", op=str(uuid.uuid4()))
    logs = capfd.readouterr().err
    assert not events(logs, "ANSWER_CANDIDATE") and "invalid-anonymous-marker" not in logs
    assert events(logs, "ANSWER_ROUND")[0]["parse_state"] == "invalid"


def test_bounded_writer_and_unavailable_capture(monkeypatch, capfd):
    with trace.Writer({"operation_id": str(uuid.uuid4())}) as writer:
        writer.candidate(1, {"facts": [], "cites": [1] * 10000}, 1, {})
    assert len(events(capfd.readouterr().err, "SEARCH_TRACE_GAP")) == 1
    def broken(*args, **kwargs):
        raise OSError("marker")
    monkeypatch.setattr(trace.log, "event", broken)
    trace.denied(str(uuid.uuid4()), "answer", "query", "held")
    assert trace.writer() is None and trace.request.get() is None
