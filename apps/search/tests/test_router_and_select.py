"""SPEC-106 on the answer: the language rule (AC-2, AC-3), the graph asked for per question (AC-7, AC-8), the router and its
fallbacks (AC-11), the selection of facts (AC-12) and the log (AC-15). A stub is the only model; every name is invented."""

from __future__ import annotations

import json
import re
import time
from dataclasses import replace

import pytest

from kos_search import answer as answer_module, graph as graph_module
from graph_world import build, search_passages
from kos_search.answer import script_of
from kos_search.rank import Malformed
from kos_search.store import Index
from spec106_rig import TIMING, build as build_rig, close
from stub import Stub
from test_answer import OP
from test_answer_graph import BODY, checked, written

OPS = [f"00000000-0000-0000-0000-0000000001{k:02d}" for k in range(40)]
QUESTION = BODY["query"]
INSTRUCTION = ("Write every statement and missing in {} script, the script of the question, even when the passages are in another "
               "script; a name written in another script may stay as written, inside double quotation marks.")


class Rig:
    def __init__(self, tmp_path, number, graphed=None, **options):
        tmp_path = tmp_path / f"rig{number}"
        tmp_path.mkdir()
        self.made = Index(tmp_path / "idx").open()
        index = self.made
        self.stub = Stub()
        if graphed is None:
            self.world = build(tmp_path, index)
            folder, self.result = self.world.folder, search_passages(self.world)[0]
        else:
            folder, self.result = graphed(tmp_path, index)
        self.index = index
        self.answerer, self.reranker, self.env = build_rig(tmp_path, index, self.stub, graph=folder, **options)
        self.count = 0

    def ask(self, **more):
        self.count += 1
        body = {**BODY, **more}
        return self.answerer.answer(body, OPS[self.count], lambda request, operation: self.result, self.index)

    def close(self):
        close(self.answerer, self.reranker)
        self.stub.close()
        self.made.close()


@pytest.fixture
def make(tmp_path):
    rigs = []

    def new(graphed=None, **options):
        rigs.append(Rig(tmp_path, len(rigs), graphed, **options))
        return rigs[-1]

    yield new
    for rig in rigs:
        rig.close()


def routes(rig):
    return [r for r in rig.stub.of("/chat/completions") if not r["body"].get("response_format")]


def selects(rig):
    return [r for r in rig.stub.of("/rerank") if re.search(r"\| (?:no longer current|current) — ", " ".join(r["body"]["documents"]))]


# -- AC-2: the script of a text -----------------------------------------------------------------------------------------------


def test_script_of_takes_the_most_words_outside_quotes_and_names_nothing_it_cannot():
    assert script_of("Какие задачи у Тимура?") == "cyrillic" and script_of("Who is on our team?") == "latin"
    assert script_of("Что значит «Knowledge OS» для Тимура?") == "cyrillic"           # a quoted name does not decide
    assert script_of("Скажи, что такое API gateway Kafka?") == "cyrillic"                    # capitalised words yield
    assert script_of("东京的天气怎么样") == "cjk" and script_of("はいどうぞ") == "cjk"
    assert script_of("12345 !!!") is None and script_of("") is None


# -- AC-7: the graph is asked for per question --------------------------------------------------------------------------------


def test_without_a_router_and_without_a_request_the_graph_is_off_and_null_is_malformed(make, capfd):
    rig = make(answer="cloud")
    got = rig.ask()
    assert got["answer"]["graph"]["state"] == "off" and not routes(rig)
    assert "graph_decided_by=not_configured" in capfd.readouterr().err
    with pytest.raises(Malformed):
        rig.ask(graph=None)
    with pytest.raises(Malformed):
        rig.ask(graph="yes")
    assert rig.ask(graph=True)["answer"]["graph"]["state"] == "used"


def test_a_request_that_names_the_graph_never_calls_the_router(make, capfd):
    rig = make(answer="cloud", router="cloud")
    rig.stub.route_fn = lambda body: "search"
    on, off = rig.ask(graph=True), rig.ask(graph=False)
    assert on["answer"]["graph"]["state"] == "used" and off["answer"]["graph"]["state"] == "off" and not routes(rig)
    assert capfd.readouterr().err.count("graph_decided_by=request") >= 2


# -- AC-11: the router --------------------------------------------------------------------------------------------------------


def test_the_router_gets_only_the_question_and_its_word_decides(make, capfd):
    rig = make(answer="cloud", router="cloud")
    rig.stub.route_fn = lambda body: "graph\n"
    got = rig.ask()
    err = capfd.readouterr().err
    assert got["answer"]["graph"]["state"] == "used"
    (call,) = routes(rig)
    body = call["body"]
    assert body["messages"][1]["content"] == QUESTION and body["messages"][0]["content"].startswith("You route a question")
    assert body["max_tokens"] == 16 and "response_format" not in body and body["reasoning_effort"] == "none"
    line = written(err)
    assert line["graph_decided_by"] == "router" and line["prompt_version"] == "a6" and float(line["route_cost"]) > 0
    rig.stub.route_fn = lambda body: "search"
    assert rig.ask()["answer"]["graph"]["state"] == "off"
    assert written(capfd.readouterr().err)["graph_decided_by"] == "router"


def test_a_router_without_reasoning_settings_is_told_to_reason_none_and_one_that_reasons_gets_room(make):
    rig = make(answer="cloud", router="cloud")
    rig.ask()
    assert routes(rig)[0]["body"]["reasoning_effort"] == "none" and routes(rig)[0]["body"]["max_tokens"] == 16
    other = make(answer="cloud", router="cloud", router_request={"reasoning": {"enabled": False}})
    other.ask()
    assert routes(other)[0]["body"]["max_tokens"] == 1024 and "reasoning_effort" not in routes(other)[0]["body"]


@pytest.mark.parametrize("content", ["Graph", "graph, search", "I think graph", "", "{\"a\": 1}"])
def test_a_reply_that_is_not_exactly_one_word_falls_back_to_the_notes(make, capfd, content):
    rig = make(answer="cloud", router="cloud")
    rig.stub.route_fn = lambda body: content
    got = rig.ask()
    assert got["answer"]["graph"]["state"] == "off" and got["answer"]["state"] == "answered"
    assert written(capfd.readouterr().err)["graph_decided_by"] == "router_fallback_format"


def test_a_router_that_is_late_refused_or_broken_leaves_the_answer_to_the_notes(make, capfd):
    rig = make(answer="cloud", router="cloud")
    rig.stub.script = [{"delay": 1.5}]
    assert rig.ask()["answer"]["graph"]["state"] == "off"
    assert written(capfd.readouterr().err)["graph_decided_by"] == "router_fallback_timeout"
    rig.stub.script = [{"status": 500}, {"status": 500}]
    assert rig.ask()["answer"]["graph"]["state"] == "off"
    assert written(capfd.readouterr().err)["graph_decided_by"] == "router_fallback_error"


def test_a_local_router_books_nothing_and_needs_no_key(make, capfd):
    rig = make(answer="local", router="local")
    rig.stub.route_fn = lambda body: "graph"
    got = rig.ask()
    assert got["answer"]["graph"]["state"] == "used"
    line = written(capfd.readouterr().err)
    assert line["graph_decided_by"] == "router" and float(line["route_cost"]) == 0 and not routes(rig)[0]["headers"].count("authorization")


def test_a_day_cap_reached_by_the_answers_own_reservation_stops_the_router_before_any_call(make, capfd):
    rig = make(answer="cloud", router="cloud", caps={"spend_cap_per_answer": 0.02, "spend_cap_per_day": 0.02})
    rig.stub.route_fn = lambda body: "graph"
    got = rig.ask()
    assert written(capfd.readouterr().err)["graph_decided_by"] == "router_fallback_daily_cap"
    assert not routes(rig) and got["answer"]["graph"]["state"] == "off" and got["answer"]["state"] == "answered"


def facts_world(tmp_path, index):
    """Two named seeds, 15 links each: 30 candidates."""
    from graph_fixture import search_result
    from spec106_world import world

    objects = [("Alpha Seed", "person"), ("Bravo Seed", "person")] + [(f"{n} leaf {k}", "task") for n in "AB" for k in range(15)]
    assertions = [dict(kind="link", subject=f"{'Alpha' if n == 'A' else 'Bravo'} Seed", relation="about", target=f"{n} leaf {k}",
                       quote=f"{'Alpha' if n == 'A' else 'Bravo'} link {k} stands") for n in "AB" for k in range(15)]
    w = world(tmp_path, index, objects, assertions)
    return w.folder, search_result(index, w.content)


def test_thirty_candidates_fifteen_above_the_score_send_twelve_in_score_order(make, capfd):
    rig = make(graphed=facts_world, answer="cloud", rerank="cloud")

    def score(query, doc):
        match = re.search(r"Alpha link (\d+) stands", doc)
        return 0.5 + 0.02 * int(match[1]) if match else 0.1
    rig.stub.score_fn = score
    got = rig.ask(query="Alpha Seed and Bravo Seed", graph=True)
    err = capfd.readouterr().err
    sent = [f["quote"] for f in got["answer"]["graph"]["facts"]]
    assert sent == [f"Alpha link {k} stands" for k in range(14, 2, -1)]
    assert "facts_scored=30" in err and "facts_below_score=15" in err and "facts_not_selected=18" in err
    assert "facts_selected_by=rerank" in err and len(selects(rig)[0]["body"]["documents"]) == 30


# -- AC-12: the selection of facts --------------------------------------------------------------------------------------------


def test_the_reranker_picks_the_facts_and_without_one_the_code_chooses(make, capfd):
    rig = make(answer="cloud", rerank="cloud")
    rig.stub.score_fn = lambda query, doc: 0.9 if "assigned to" in doc else 0.1
    got = rig.ask(graph=True)
    err = capfd.readouterr().err
    assert got["answer"]["graph"]["state"] == "used" and len(selects(rig)) == 1 and "facts_selected_by=rerank" in err
    assert {f["relation"] for f in got["answer"]["graph"]["facts"]} == {"assigned_to"}
    plain = make(answer="cloud")
    plain.ask(graph=True)
    assert "facts_selected_by=code_not_configured" in capfd.readouterr().err and not selects(plain)


def selected_by(err):
    return re.findall(r"facts_selected_by=(\S+)", err)[-1]


def test_a_failing_select_call_leaves_the_search_reranker_ready_and_the_code_chooses(make, capfd):
    for script, want in (([{"status": 500}], "code_error"), ([{"hang": 2.0}], "code_timeout"), ([{"status": 400}], "code_error")):
        rig = make(answer="cloud", rerank="cloud")
        rig.stub.script = list(script)
        got = rig.ask(graph=True)
        assert selected_by(capfd.readouterr().err) == want and got["answer"]["graph"]["state"] == "used"
        assert rig.reranker.state == "ready" and rig.reranker.precheck() is None          # the next search still reranks


def test_a_refused_key_closes_the_reranker_and_the_next_selection_makes_no_call(make, capfd):
    rig = make(answer="cloud", rerank="cloud")
    rig.stub.script = [{"status": 401}]
    rig.ask(graph=True)
    assert selected_by(capfd.readouterr().err) == "code_refused" and rig.reranker.state == "failed"
    before = len(rig.stub.of("/rerank"))
    rig.ask(graph=True)
    assert selected_by(capfd.readouterr().err) == "code_refused" and len(rig.stub.of("/rerank")) == before


def test_a_selection_with_no_time_left_makes_no_call(make, capfd, monkeypatch):
    rig = make(answer="cloud", rerank="cloud")
    monkeypatch.setattr(answer_module.ModelContext, "left", lambda self: 1.0)
    rig.ask(graph=True)
    assert selected_by(capfd.readouterr().err) == "code_no_time" and not selects(rig)


def test_a_local_rerank_waits_for_its_rule(make):
    local = make(answer="local", rerank="local")
    assert local.reranker.state == "not_configured" and local.reranker.reason == "transcripts_not_allowed"
    ruled = make(answer="local", rerank="local", rerank_rule=True, router=None)
    assert ruled.reranker.state == "ready"


# -- AC-11: the state of the router and of the search reranker -----------------------------------------------------------------


def test_one_router_timeout_leaves_it_ready_three_in_a_row_make_it_unavailable_and_a_bad_answer_changes_nothing(make):
    rig = make(answer="cloud", router="cloud")
    job = rig.answerer.router.job
    rig.stub.script = [{"status": 400}]
    rig.ask()
    assert job.state == "ready"
    for number in range(1, 4):
        rig.stub.script = [{"delay": 1.5}]
        rig.ask()
        assert job.state == ("ready" if number < 3 else "unavailable")
    before = len(routes(rig))
    rig.ask()
    assert len(routes(rig)) == before                              # the gate is closed: no call


def test_a_refused_key_of_the_router_is_a_refusal_and_closes_it(make, capfd):
    rig = make(answer="cloud", router="cloud")
    rig.stub.script = [{"status": 401}]
    rig.ask()
    assert written(capfd.readouterr().err)["graph_decided_by"] == "router_fallback_refused" and rig.answerer.router.job.state == "failed"
    before = len(routes(rig))
    rig.ask()
    assert written(capfd.readouterr().err)["graph_decided_by"] == "router_fallback_refused" and len(routes(rig)) == before


# -- spend: the booking of a call with no figure, a local call, a call that raised -------------------------------------------------


def rows(rig):
    with rig.answerer.ledger._open() as db:
        return db.execute("SELECT amount, settled FROM spend ORDER BY id").fetchall()


def test_a_cloud_router_and_select_call_with_no_cost_figure_are_booked_at_the_cap_and_local_ones_at_zero(make, capfd):
    rig = make(answer="cloud", router="cloud", rerank="cloud")
    rig.stub.route_fn = lambda body: "graph"
    rig.stub.route_usage = {"prompt_tokens": 5, "completion_tokens": 1}
    rig.stub.cost = None
    rig.stub.score_fn = lambda query, doc: 0.9
    rig.ask()
    line = written(capfd.readouterr().err)
    assert float(line["route_cost"]) == 0.02 and all(settled for _a, settled in rows(rig))
    assert 0.02 in [amount for amount, _ in rows(rig)] and len(rows(rig)) == 3                # route, select, answer
    assert len(selects(rig)) == 1
    local = make(answer="local", router="local", rerank="local", rerank_rule=True)
    local.stub.route_fn = lambda body: "graph"
    local.stub.route_usage = {"prompt_tokens": 5, "completion_tokens": 1}
    local.stub.score_fn = lambda query, doc: 0.9
    local.ask()
    err = capfd.readouterr().err
    assert float(written(err)["route_cost"]) == 0 and "select_cost=0" in err and len(selects(local)) == 1
    assert [amount for amount, _ in rows(local)] == [0.0, 0.0, 0.0]


def test_a_router_that_raises_after_its_reservation_is_settled_at_the_cap_and_the_answer_goes_on(make, capfd, monkeypatch):
    rig = make(answer="cloud", router="cloud")

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(rig.answerer.router.job, "call", boom)
    got = rig.ask()
    line = written(capfd.readouterr().err)
    assert line["graph_decided_by"] == "router_fallback_error" and got["answer"]["state"] == "answered"
    taken = rows(rig)
    assert all(settled for _a, settled in taken) and 0.02 in [amount for amount, _ in taken]
    assert float(line["route_cost"]) == 0.02 == max(amount for amount, _ in taken)


def test_a_rerank_that_raises_is_booked_at_the_cap_for_a_cloud_job_and_zero_for_a_local_one(make, capfd, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    cloud = make(answer="cloud", rerank="cloud")
    monkeypatch.setattr(cloud.reranker, "rerank", boom)
    cloud.ask(graph=True)
    assert selected_by(capfd.readouterr().err) == "code_error" and 0.02 in [amount for amount, _ in rows(cloud)]
    local = make(answer="local", rerank="local", rerank_rule=True)
    monkeypatch.setattr(local.reranker, "rerank", boom)
    local.ask(graph=True)
    assert selected_by(capfd.readouterr().err) == "code_error" and [amount for amount, _ in rows(local)][0] == 0.0
    assert all(settled for _a, settled in rows(local))


# -- time: the answer leaves the meaning check its own time ----------------------------------------------------------------------


def test_the_answers_deadline_is_what_is_left_less_the_checks_own_time(make, monkeypatch):
    rig = make(answer="cloud", timing={**TIMING, "answer_deadline": 30.0, "answer_total": 6.0, "check_deadline": 0.6})
    seen = []
    real = rig.answerer.job.call

    def spy(*args, **kwargs):
        seen.append(kwargs["deadline"])
        return real(*args, **kwargs)

    monkeypatch.setattr(rig.answerer.job, "call", spy)
    rig.ask()
    assert 4.0 < seen[0] <= 6.0 - 0.6 - 1.0
    wide = make(answer="cloud")
    seen.clear()
    monkeypatch.setattr(wide.answerer.job, "call", spy)
    wide.ask()
    assert seen[0] == 1.0                                          # the stand's own answer_deadline is the smaller


# -- AC-2 and AC-3: the answer speaks the question's language -----------------------------------------------------------------


def test_an_answer_in_another_script_is_rejected_and_the_prompt_names_the_script(make, capfd):
    rig = make(answer="cloud")
    reply = {"answerable": True, "missing": "", "statements": [{"text": "The notes hold something about it.", "cites": [1]}]}
    rig.stub.chat_fn = lambda body: reply
    got = rig.ask(query="Какая неделя лагеря?")
    answer = got["answer"]
    assert answer["state"] == "rejected" and answer["reason"] == "wrong_language"
    sent = [r for r in rig.stub.of("/chat/completions")][0]["body"]["messages"][1]["content"]
    assert "Script:" not in sent and sent.endswith(INSTRUCTION.format("Cyrillic"))
    line = written(capfd.readouterr().err)
    assert line["question_script"] == "cyrillic" and line["answer_script"] == "latin"
    same = make(answer="cloud")
    same.stub.chat_fn = lambda body: reply
    assert same.ask(query="What is the camp week?")["answer"]["state"] == "answered"


def test_answerable_with_no_statement_is_rejected_for_it(make):
    rig = make(answer="cloud")
    rig.stub.chat_fn = lambda body: {"answerable": True, "missing": "", "statements": []}
    got = rig.ask()["answer"]
    assert got["state"] == "rejected" and got["reason"] == "no_statements"


# -- AC-8: one decision point, the context, the caps and the time ---------------------------------------------------------------


def test_the_context_carries_the_operation_and_books_through_the_ledger(make, monkeypatch):
    rig = make(answer="cloud", router="cloud", rerank="cloud")
    rig.stub.route_fn = lambda body: "graph"
    seen = []
    real = answer_module.graph_wanted

    def spy(query, requested, context):
        seen.append(context)
        return real(query, requested, context)

    monkeypatch.setattr(answer_module, "graph_wanted", spy)
    rig.ask()
    (context,) = seen
    assert context.operation_id == OPS[1] and context.ledger is rig.answerer.ledger and context.reranker is rig.reranker
    assert context.router is rig.answerer.router and len(context.run.costs) >= 3          # route, select, answer
    assert context.run.day_total is not None and context.route["cost"] > 0


def test_the_router_makes_no_call_when_the_reservation_is_refused_or_no_time_is_left(make, capfd, monkeypatch):
    rig = make(answer="cloud", router="cloud", rerank="cloud")
    monkeypatch.setattr(answer_module.ModelContext, "reserve", lambda self: None)
    got = rig.ask()
    err = capfd.readouterr().err
    assert written(err)["graph_decided_by"] == "router_fallback_daily_cap" and not routes(rig) and got["answer"]["graph"]["state"] == "off"
    got = rig.ask(graph=True)                                 # the selection too: no call, the code chooses
    assert "facts_selected_by=code_daily_cap" in capfd.readouterr().err and not selects(rig) and got["answer"]["graph"]["state"] == "used"
    monkeypatch.undo()
    monkeypatch.setattr(answer_module.ModelContext, "left", lambda self: 1.0)
    rig.ask()
    assert written(capfd.readouterr().err)["graph_decided_by"] == "router_fallback_no_time" and not routes(rig)


def test_select_runs_once_outside_the_graph_deadline(make, monkeypatch, capfd):
    rig = make(answer="cloud", rerank="cloud")
    rig.stub.score_fn = lambda query, doc: 0.9
    calls = []
    real = answer_module.select_facts

    def slow(candidates, query, seeds, context):
        calls.append(len(candidates))
        time.sleep(0.5)
        return real(candidates, query, seeds, context)

    monkeypatch.setattr(answer_module, "select_facts", slow)
    monkeypatch.setattr(graph_module, "GRAPH_DEADLINE", 0.3)
    got = rig.ask(graph=True)
    assert calls and len(calls) == 1 and got["answer"]["graph"]["state"] == "used"
    assert capfd.readouterr().err.count("GRAPH_READ") == 1


# -- the consent of transcripts: a recording's fact never leaves for a model without it ---------------------------------------------


QUOTE = "Aigerim leads the pilot."
SPOKEN = "Aigerim Omarova Pilot Rollout"


class SpeechRig:
    def __init__(self, tmp_path, index, stub, **options):
        from graph_fixture import search_result
        from test_graph import small_world

        reader, content = small_world(tmp_path, index, ["Aigerim Omarova", "Pilot Rollout"], family="speech", links=[(0, 1)])
        from graph_fixture import add_note, cid

        plain = cid("plain-" + str(tmp_path))
        add_note(index, plain, [{"id": "p1", "anchor": "p-f1", "text": "The pilot week is planned for spring."}])
        self.index, self.stub = index, stub
        self.result = search_result(index, plain, content)
        self.answerer, self.reranker, _env = build_rig(tmp_path, index, stub, graph=tmp_path / "graph", **options)
        self.count = 0

    def ask(self, **more):
        self.count += 1
        return self.answerer.answer({**BODY, "query": SPOKEN, **more}, OPS[self.count], lambda request, op: self.result, self.index)

    def close(self):
        close(self.answerer, self.reranker)


def sent_anywhere(stub) -> str:
    return " ".join(json.dumps(r["body"], ensure_ascii=False) for r in stub.requests)


@pytest.fixture
def speech(tmp_path):
    made = []

    def new(**options):
        index = Index(tmp_path / f"speech{len(made)}").open()
        stub = Stub()
        rig = SpeechRig(tmp_path / f"s{len(made)}", index, stub, **options) if (tmp_path / f"s{len(made)}").mkdir() is None else None
        made.append((rig, stub, index))
        return rig

    yield new
    for rig, stub, index in made:
        rig.close()
        stub.close()
        index.close()


@pytest.mark.parametrize("rerank", [None, "cloud"])
def test_a_recordings_fact_reaches_no_model_without_the_consent_of_transcripts(speech, capfd, rerank):
    rig = speech(answer="local", router="local", rerank=rerank)         # the answer's provider has no rule naming transcripts
    rig.stub.route_fn = lambda body: "graph"
    got = rig.ask()
    assert got["answer"]["graph"]["state"] in ("none_found", "off") or got["answer"]["graph"].get("facts") in ([], None)
    assert QUOTE not in sent_anywhere(rig.stub) and "Pilot Rollout" not in " ".join(
        json.dumps(r["body"]) for r in rig.stub.requests if r["path"].endswith("/rerank"))
    assert "facts_withheld=1" in capfd.readouterr().err


def test_with_the_consent_of_transcripts_the_recordings_fact_may_go(speech, capfd):
    rig = speech(answer="cloud", rerank="cloud")
    rig.stub.score_fn = lambda query, doc: 0.9
    got = rig.ask(graph=True)
    assert got["answer"]["graph"]["state"] == "used"
    assert "facts_withheld=0" in capfd.readouterr().err and QUOTE in sent_anywhere(rig.stub)


def test_a_local_http_rerank_without_the_rule_is_never_called_to_select(speech, tmp_path):
    rig = speech(answer="cloud", rerank="local")
    assert rig.reranker.state == "not_configured"
    rig.ask(graph=True)
    assert not rig.stub.of("/rerank")


# -- AC-5: the counters add up on the other terminal paths --------------------------------------------------------------------------

TERMINALS = ("facts_trashed", "facts_kind_other", "facts_no_source", "facts_not_allowed", "join_none", "facts_withheld",
             "facts_duplicate", "facts_beyond_text", "facts_name_withheld", "facts_value_withheld", "facts_not_selected",
             "facts_capped", "facts_sent")


def test_the_counters_add_up_on_no_seeds_none_selected_and_a_timed_out_read(make, monkeypatch, capfd):
    rig = make(answer="cloud")
    reader = rig.answerer.graph
    request = {"versions": "all", "filters": {}}
    nobody = reader.read(OP, "Какая погода?", [], rig.index, request, False)
    assert nobody.done and nobody.outcome.reason == "no_seeds"
    got = reader.read(OP, QUESTION, [], rig.index, request, False)
    none = reader.finish(got, [])
    assert none.reason == "none_selected" and none.counters["facts_found"] > 0
    assert none.counters["facts_found"] == sum(none.counters[k] for k in TERMINALS) and none.counters["facts_not_selected"] > 0
    assert sum(nobody.outcome.counters[k] for k in TERMINALS) == nobody.outcome.counters["facts_found"] == 0
    monkeypatch.setattr(graph_module, "GRAPH_DEADLINE", -1.0)
    late = reader.read(OP, QUESTION, [], rig.index, request, False)
    assert late.done and late.outcome.state == "timed_out"
    assert sum(late.outcome.counters[k] for k in TERMINALS) == late.outcome.counters["facts_found"]
    assert capfd.readouterr().err.count("GRAPH_READ") == 3


def test_a_rerank_job_that_may_not_receive_transcripts_never_gets_a_recordings_fact(speech, capfd):
    rig = speech(answer="cloud", rerank="cloud")                     # the answer is consented: the fact is a candidate
    rig.stub.score_fn = lambda query, doc: 0.9
    rig.reranker.job.job = replace(rig.reranker.job.job, transcripts=False)
    got = rig.ask(graph=True)
    err = capfd.readouterr().err
    assert got["answer"]["graph"]["state"] == "used" and not rig.stub.of("/rerank")[1:] and "facts_selected_by=code_transcripts_held" in err
    assert all(QUOTE not in json.dumps(r["body"]) for r in rig.stub.of("/rerank"))            # only the probe went to the job
    assert QUOTE in json.dumps([r["body"] for r in rig.stub.of("/chat/completions")])          # the consented answer still has it


# -- Amendment 2: the instruction twice, and the answer's side of the script rule ------------------------------------------------


def says(text, statement="x"):
    return {"answerable": True, "missing": "", "statements": [{"text": text, "cites": [1]}]}


def test_the_instruction_is_the_last_line_of_both_messages_and_only_with_a_script(make):
    rig = make(answer="cloud")
    rig.ask(query="Какая неделя лагеря?", graph=True)
    system, user = rig.stub.of("/chat/completions")[0]["body"]["messages"]
    line = INSTRUCTION.format("Cyrillic")
    assert system["content"].endswith("\n" + line) and user["content"].endswith("\n\n" + line) and "Script:" not in user["content"]
    assert user["content"].count(line) == 1
    other = make(answer="cloud")
    other.ask(query="東京の天気は？")
    system, user = other.stub.of("/chat/completions")[0]["body"]["messages"]
    assert system["content"].endswith(INSTRUCTION.format("Chinese or Japanese")) and user["content"].endswith(INSTRUCTION.format("Chinese or Japanese"))
    bare = make(answer="cloud")
    bare.ask(query="Q3?")
    system, user = bare.stub.of("/chat/completions")[0]["body"]["messages"]
    assert "script, the script of the question" not in system["content"] + user["content"] and "Script:" not in user["content"]


@pytest.mark.parametrize("text,answer_script,state", [
    ("Owner: Марат Султанов.", "-", "answered"),
    ("The owner is Марат Султанов.", "latin", "answered"),
    ("Марат Султанов подписал договор.", "cyrillic", "rejected"),
])
def test_the_answers_script_counts_only_lower_case_words_outside_quotes(make, capfd, text, answer_script, state):
    rig = make(answer="cloud")
    rig.stub.chat_fn = lambda body: says(text)
    got = rig.ask(query="Who owns the contract?")["answer"]
    line = written(capfd.readouterr().err)
    assert got["state"] == state and line["answer_script"] == answer_script and line["question_script"] == "latin"
    assert (got.get("reason") == "wrong_language") == (state == "rejected")


def test_a_cjk_answer_and_an_arabic_answer_count_all_their_words():
    from kos_search.answer import script_of

    assert script_of("会議は金曜日に行われます", answer=True) == "cjk" and script_of("الاجتماع يوم الجمعة", answer=True) == "arabic"
    assert script_of("Owner: Марат Султанов.", answer=True) is None and script_of("Owner: Марат Султанов.") == "cyrillic"
    assert script_of("The owner is «Марат Султанов» here", answer=True) == "latin"
    assert script_of("The owner is Марат Султанов.", answer=True) == "latin"
    assert script_of("OK", answer=True) is None


def test_the_instruction_follows_the_links_block_in_the_user_message():
    from kos_search.answer import messages_for

    passages = [{"n": 1, "topic": "t", "context": "c", "text": "body"}]
    user = messages_for("Какие задачи?", passages, ['[G1] x | passage 1'], "cyrillic")[1]["content"]
    assert user.index("Links from the graph") < user.index("[G1]") < user.index("Write every statement") and user.endswith("quotation marks.")


# -- the one retry of a wrong-script answer (SPEC-106 Amendment 2) -------------------------------------------------------------------

RETRY_TIMING = {**TIMING, "answer_deadline": 30.0}
ASK = "Какая неделя лагеря?"
WRONG = {"answerable": True, "missing": "", "statements": [{"text": "The camp week starts on 2026-12-15.", "cites": [1]}]}
RIGHT = {"answerable": True, "missing": "", "statements": [{"text": "Неделя лагеря начинается 2026-12-15.", "cites": [1]}]}


def scripted(rig, *replies):
    queue = list(replies)
    rig.stub.chat_fn = lambda body: queue.pop(0) if len(queue) > 1 else queue[0]


def answer_calls(rig):
    return chats(rig, "answer")


def chats(rig, name):
    return [r for r in rig.stub.of("/chat/completions") if (r["body"].get("response_format") or {}).get("json_schema", {}).get("name") == name]


def test_a_wrong_script_answer_is_asked_again_once_and_the_second_reply_goes_through_the_whole_check(make, capfd):
    rig = make(answer="cloud", timing=RETRY_TIMING)
    scripted(rig, WRONG, RIGHT)
    got = rig.ask(query=ASK)["answer"]
    err = capfd.readouterr().err
    line = written(err)
    assert got["state"] == "answered" and got["statements"][0]["text"].startswith("Неделя") and line["retried"] == "1"
    first, second = (call["body"]["messages"] for call in answer_calls(rig))
    assert second[:2] == first and [m["role"] for m in second[2:]] == ["assistant", "user"]
    assert json.loads(second[2]["content"])["statements"][0]["text"] == WRONG["statements"][0]["text"] and "was not in Cyrillic script" in second[3]["content"]
    assert len(chats(rig, "check")) == 1                                    # only the right reply was checked for its meaning
    assert re.search(r"PROVIDER_CALL.*purpose=retry", err) and line["retry_skipped"] == "-" and line["retry_result"] == "answered"
    assert [settled for _a, settled in rows(rig)] == [1, 1, 1]


def test_a_second_wrong_reply_is_rejected_as_today_with_no_third_call_and_no_check(make, capfd):
    rig = make(answer="cloud", timing=RETRY_TIMING)
    scripted(rig, WRONG)
    got = rig.ask(query=ASK)["answer"]
    line = written(capfd.readouterr().err)
    assert got["state"] == "rejected" and got["reason"] == "wrong_language" and len(answer_calls(rig)) == 2
    assert not chats(rig, "check") and line["retried"] == "1" and line["retry_result"] == "wrong_language"


def test_a_failed_retry_call_leaves_the_rejection_and_a_refused_key_closes_the_job(make, capfd):
    rig = make(answer="cloud", timing=RETRY_TIMING)
    scripted(rig, WRONG)
    rig.stub.script = [{}, {"status": 401}]
    got = rig.ask(query=ASK)["answer"]
    assert got["state"] == "rejected" and got["reason"] == "wrong_language" and rig.answerer.job.state == "failed"
    assert written(capfd.readouterr().err)["retried"] == "1"


def test_the_observe_row_of_a_retry_is_a_querys(make):
    from kos_search.jobs import Outcome

    rig = make(answer="cloud", timing=RETRY_TIMING)
    job = rig.answerer.job
    for number in (1, 2, 3):
        job.observe(Outcome("timeout", "timeout"), "retry", OPS[number])
        assert job.state == ("ready" if number < 3 else "unavailable")
    other = make(answer="cloud", timing=RETRY_TIMING)
    other.answerer.job.observe(Outcome("unauthorized", "401"), "retry", OPS[1])
    assert other.answerer.job.state == "failed"


@pytest.mark.parametrize("options,reason", [
    ({"timing": {**RETRY_TIMING, "answer_total": 6.0}}, "no_time"),
    ({"timing": RETRY_TIMING, "caps": {"spend_cap_per_answer": 0.001}}, "cap"),
    ({"timing": RETRY_TIMING, "caps": {"spend_cap_per_day": 0.0008}}, "daily_cap"),
])
def test_the_retry_is_skipped_for_time_for_the_answers_cap_and_for_the_days_cap(make, capfd, options, reason):
    rig = make(answer="cloud", **options)
    scripted(rig, WRONG)
    got = rig.ask(query=ASK)["answer"]
    line = written(capfd.readouterr().err)
    assert got["state"] == "rejected" and got["reason"] == "wrong_language" and len(answer_calls(rig)) == 1
    assert line["retry_skipped"] == reason and line["retried"] == "0" and not chats(rig, "check")


def test_a_first_call_with_no_cost_figure_is_booked_at_the_cap_so_the_retry_is_skipped(make, capfd):
    rig = make(answer="cloud", timing=RETRY_TIMING)
    rig.stub.chat_cost = None
    scripted(rig, WRONG)
    rig.ask(query=ASK)
    line = written(capfd.readouterr().err)
    assert line["retry_skipped"] == "cap" and len(answer_calls(rig)) == 1 and rows(rig)[0][0] == 0.02


def test_a_right_script_answer_makes_no_retry_and_a_closed_job_skips_it_as_unavailable(make, capfd):
    rig = make(answer="cloud", timing=RETRY_TIMING)
    scripted(rig, RIGHT)
    assert rig.ask(query=ASK)["answer"]["state"] == "answered"
    line = written(capfd.readouterr().err)
    assert line["retried"] == "0" and line["retry_skipped"] == "-" and line["retry_ms"] == "0" and len(answer_calls(rig)) == 1
    from kos_search import answer as module

    closed = make(answer="cloud", timing=RETRY_TIMING)
    scripted(closed, WRONG)
    real = closed.answerer.job.gate
    calls = []

    def gate():
        calls.append(1)
        return None if len(calls) == 1 else "unavailable"      # open for the first call, closed when the retry looks

    closed.answerer.job.gate = gate
    assert closed.ask(query=ASK)["answer"]["reason"] == "wrong_language"
    line = written(capfd.readouterr().err)
    assert line["retry_skipped"] == "unavailable" and line["retried"] == "0" and len(answer_calls(closed)) == 1
    assert module and real


def test_the_retry_logs_the_passage_count_and_its_own_time(make, capfd):
    rig = make(answer="cloud", timing=RETRY_TIMING)
    scripted(rig, WRONG, RIGHT)
    rig.stub.mode = {"delay": 0.05}
    rig.ask(query=ASK)
    err = capfd.readouterr().err
    calls = [line for line in err.splitlines() if "PROVIDER_CALL" in line and "purpose=retry" in line]
    first = [line for line in err.splitlines() if "PROVIDER_CALL" in line and "purpose=query" in line]
    assert len(calls) == 1 and re.search(r"documents=(\d+)", calls[0])[1] == re.search(r"documents=(\d+)", first[0])[1]
    assert int(written(err)["retry_ms"]) >= 50
