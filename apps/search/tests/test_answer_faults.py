"""SPEC-106 Amendment 4: the route call's own session, a reply that fails validation keeps what is readable, and a bad reply
fails its own answer only (the job is held after three faults in a row). A stub is the only provider; texts are invented."""

from __future__ import annotations

import re
import time

import pytest

from kos_search.jobs import Outcome
from test_answer_graph import written
from test_router_and_select import ASK, RETRY_TIMING, RIGHT, WRONG, make, rows, routes, scripted  # noqa: F401  (the fixture)

BROKEN = "this is not the schema"


def sessions(rig):
    return [(r["path"], r["header_values"].get("x-session"), (r["body"].get("response_format") or {}).get("json_schema", {}).get("name"))
            for r in rig.stub.of("/chat/completions")]


def test_the_route_call_has_its_own_session_and_the_answer_its_retry_and_its_check_share_one(make):
    rig = make(answer="cloud", router="cloud", session=True, timing=RETRY_TIMING)
    rig.stub.route_fn = lambda body: "search"
    scripted(rig, WRONG, RIGHT)                                     # a wrong script, so a retry; the right reply has a date: a check
    got = rig.ask(query=ASK)["answer"]
    assert got["state"] == "answered"
    taken = {name: [s for _p, s, n in sessions(rig) if n == name] for name in ("answer", "check")}
    route = [s for _p, s, n in sessions(rig) if n is None]
    assert len(route) == 1 and len(taken["answer"]) == 2 and len(taken["check"]) == 1          # route, answer + retry, check
    shared = set(taken["answer"]) | set(taken["check"])
    assert len(shared) == 1 and route[0] and route[0] not in shared


def test_a_200_that_is_not_the_schema_with_a_cut_is_answer_cut_booked_at_its_real_cost(make, capfd):
    rig = make(answer="cloud")
    rig.stub.chat_fn = lambda body: BROKEN
    rig.stub.finish_reason = "length"
    got = rig.ask()["answer"]
    err = capfd.readouterr().err
    assert got["state"] == "failed" and got["reason"] == "answer_cut"
    call = [line for line in err.splitlines() if "PROVIDER_CALL" in line and "purpose=query" in line][0]
    assert "finish_reason=length" in call and re.search(r"reply_bytes=\d+", call) and "out_tokens=40" in call and BROKEN not in err
    assert "ANSWER_OVER_CAP" not in err and [amount for amount, _ in rows(rig)] == [0.0008]


def test_the_same_with_no_usage_books_the_cap_and_a_stop_is_a_bad_answer(make, capfd):
    rig = make(answer="cloud")
    rig.stub.chat_fn = lambda body: BROKEN
    rig.stub.finish_reason = "length"
    rig.stub.chat_usage = {"prompt_tokens": 5}
    got = rig.ask()["answer"]
    assert got["reason"] == "answer_cut" and [amount for amount, _ in rows(rig)] == [0.02]
    other = make(answer="cloud")
    other.stub.chat_fn = lambda body: BROKEN
    other.stub.finish_reason = "stop"
    got = other.ask()["answer"]
    assert got["state"] == "failed" and got["reason"] == "bad_answer"
    assert "finish_reason=stop" in capfd.readouterr().err


def test_one_bad_reply_fails_its_own_answer_only_and_the_next_is_asked(make, capfd):
    rig = make(answer="cloud")
    scripted(rig, BROKEN, RIGHT)
    first = rig.ask(query=ASK)["answer"]
    assert first["state"] == "failed" and first["reason"] == "bad_answer" and rig.answerer.job.state == "ready"
    second = rig.ask(query=ASK)["answer"]
    err = capfd.readouterr().err
    assert second["state"] == "answered" and rig.answerer.job.state == "ready" and rig.answerer.job.faults_in_row == 0
    assert "ANSWER_JOB_FAILED" not in err and "ANSWER_JOB_UNAVAILABLE" not in err
    assert sum("[PROVIDER_CALL]" in line and "purpose=query" in line for line in err.splitlines()) == 2


def test_three_bad_replies_in_a_row_hold_the_job_and_the_fourth_question_is_not_asked(make, capfd):
    rig = make(answer="cloud")
    rig.stub.chat_fn = lambda body: BROKEN
    for _ in range(3):
        assert rig.ask()["answer"]["reason"] == "bad_answer"
    job = rig.answerer.job
    assert job.state == "unavailable" and job.reason == "bad_answer"
    calls, taken = len(rig.stub.of("/chat/completions")), rows(rig)
    capfd.readouterr()
    fourth = rig.ask()["answer"]
    err = capfd.readouterr().err
    line = written(err)
    assert fourth["state"] == "unavailable" and fourth["reason"] == "job_held" and line["held_by"] == "bad_answer"
    assert len(rig.stub.of("/chat/completions")) == calls and "PROVIDER_CALL" not in err and rows(rig) == taken
    assert line["cost"] == "-" or float(line["cost"]) == 0
    assert 0 < int(line["retry_after_ms"]) <= int(job.timing.cooldown * 1000)


def test_a_bad_reply_a_timeout_and_a_bad_reply_hold_the_job_together(make):
    rig = make(answer="cloud")
    rig.stub.chat_fn = lambda body: BROKEN
    rig.ask()
    rig.stub.script = [{"delay": 1.5}]
    assert rig.ask()["answer"]["state"] == "timed_out"
    assert rig.answerer.job.state == "ready" and rig.answerer.job.faults_in_row == 2
    rig.ask()
    assert rig.answerer.job.state == "unavailable" and rig.answerer.job.reason == "bad_answer"


def test_a_refused_key_fails_the_job_at_once_and_the_next_answer_is_held_by_it(make, capfd):
    rig = make(answer="cloud")
    rig.stub.script = [{"status": 401}]
    assert rig.ask()["answer"]["state"] == "failed" and rig.answerer.job.state == "failed"
    capfd.readouterr()
    got = rig.ask()["answer"]
    assert got["state"] == "failed" and got["reason"] == "job_held" and written(capfd.readouterr().err)["held_by"] == "unauthorized"


def test_search_jobs_keep_the_table_and_a_bad_reply_restarts_a_held_jobs_cool_down(make):
    rig = make(answer="cloud", rerank="cloud")
    rig.reranker.job.observe(Outcome("bad_answer", "200"), "query", "op")
    assert rig.reranker.job.state == "failed"                                # SPEC-063's table, unchanged
    job = rig.answerer.job
    for _ in range(3):
        job.observe(Outcome("bad_answer", "200"), "query", "op")
    assert job.state == "unavailable"
    job.cooldown_until = time.monotonic() - 1                                # the cool-down has passed: one call may go
    assert job.gate() is None
    job.observe(Outcome("bad_answer", "200"), "query", "op")
    assert job.state == "unavailable" and job.cooldown_until > time.monotonic() + job.timing.cooldown / 2 and job.gate() is not None


def test_a_retry_cut_at_max_tokens_logs_answer_cut(make, capfd):
    from test_router_and_select import RETRY_TIMING, WRONG

    rig = make(answer="cloud", timing=RETRY_TIMING)
    replies = [WRONG]
    rig.stub.chat_fn = lambda body: replies.pop(0) if replies else BROKEN                      # the retry's reply is not the schema
    original = rig.stub.chat_fn
    count = []

    def cut(body):
        count.append(1)
        rig.stub.finish_reason = "length" if len(count) > 1 else None
        return original(body)

    rig.stub.chat_fn = cut
    got = rig.ask(query=ASK)["answer"]
    line = written(capfd.readouterr().err)
    assert got["state"] == "rejected" and got["reason"] == "wrong_language"
    assert line["retried"] == "1" and line["retry_result"] == "answer_cut"


def _query_call(err):
    return [line for line in err.splitlines() if "PROVIDER_CALL" in line and "purpose=query" in line][0]


def test_provider_call_logs_in_tokens_and_cached_tokens_from_the_real_go_shape(make, capfd):
    rig = make(answer="cloud")
    rig.stub.chat_usage = {"prompt_tokens": 1032, "completion_tokens": 72, "total_tokens": 1104, "cost": 0.0008,
                           "prompt_tokens_details": {"cached_tokens": 1009}}
    rig.ask()
    call = _query_call(capfd.readouterr().err)
    assert "in_tokens=1032" in call and "cached_tokens=1009" in call


def test_provider_call_logs_a_dash_when_the_fields_are_absent_and_never_falls_back(make, capfd):
    rig = make(answer="cloud")
    rig.stub.chat_usage = {"total_tokens": 1104, "completion_tokens": 72, "cost": 0.0008}      # no prompt_tokens, no details
    rig.ask()
    call = _query_call(capfd.readouterr().err)
    assert "in_tokens=-" in call and "cached_tokens=-" in call and "tokens=1104" in call


def test_a_reply_that_is_not_the_schema_still_logs_its_cached_tokens(make, capfd):
    rig = make(answer="cloud")
    rig.stub.chat_fn = lambda body: BROKEN
    rig.stub.chat_usage = {"prompt_tokens": 500, "completion_tokens": 40, "cost": 0.0008, "prompt_tokens_details": {"cached_tokens": 480}}
    rig.ask()
    call = _query_call(capfd.readouterr().err)
    assert "in_tokens=500" in call and "cached_tokens=480" in call


def test_on_the_job_gate_the_search_passages_are_named_though_no_call_was_made(make, capfd):
    rig = make(answer="cloud")
    rig.stub.script = [{"status": 401}]
    assert rig.ask()["answer"]["state"] == "failed"
    capfd.readouterr()
    got = rig.ask()["answer"]
    lines = capfd.readouterr().err.splitlines()
    at = next(i for i, line in enumerate(lines) if "[ANSWER_PASSAGES]" in line)
    assert "[ANSWER_WRITTEN]" in lines[at + 1] and got["reason"] == "job_held"
    kept = written("\n".join(lines))
    named = dict(re.findall(r"(\w+)=(\S+)", lines[at].split("] ", 1)[-1]))["sent_passages"].split(",")
    assert kept["requests"] == "0" and len(named) == int(kept["passages_sent"]) == len(got["passages"]) >= 1
    assert named == [f"{p['contentId']}:{p['unitId']}" for p in got["passages"]]
