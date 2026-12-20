"""SPEC-105 on the answer: the links in the prompt, the code's kind tags, the meaning check and what its verdicts do, the switch,
the shape on every path, the spend of both calls, and what the log and the request leave out."""

from __future__ import annotations

import json
import re

import pytest

from graph_fixture import read_all, search_result
from graph_world import REQUEST, build, search_passages
from kos_search import answer as answer_module
from kos_search.answer import (Answerer, answer_validator, check, check_messages, check_validator, messages_for, passages_of,
                               read_verdicts, system_prompt, tagged)
from kos_search.graph import GraphReader
from kos_search.jobs import CloudJob, Job, Outcome, Timing
from kos_search.models import Models
from kos_search.rank import Malformed
from kos_search.store import Index
from stub import Stub
from support import stub_models
from test_answer import GOOD, OP, PASSAGES, chat, fake_search, statement, unit
from test_child_jobs import key_file
from test_providers import FAST, KEY_NAME

TIMING = dict(FAST, answer_hedge=0.3, answer_deadline=1.0, check_hedge=0.3, check_deadline=0.6)
BODY = {"query": "What are my tasks and what does Timur do?", "versions": "current", "filters": {"file_ids": ["file-1"]}}


def reply(*items, answerable=True):
    return {"answerable": answerable, "missing": "", "missing_parts": [], "statements": [
        {"text": text, "cites": [1], "facts": facts, "kinds": kinds} for text, facts, kinds in items]}


# AC-7 case 1's four statements, exactly (SPEC-105): (1) tagged, (2) untagged but dated (code tags `date`), (3) no cue of any kind,
# (4) tagged `assignee` (it holds no other cue, so code adds nothing). The stand's script uses the same texts.
UNTAGGED = "The parser converts PDF files to Markdown."
FOUR = reply(("The pilot was approved.", [], ["decision"]), ("The report is due 2026-12-15.", [], []),
             (UNTAGGED, [], []), ("Timur Bekov answers for the parser.", [], ["assignee"]))


def verdicts(*pairs):
    return {"verdicts": [{"statement": n, "verdict": v} for n, v in pairs]}


class GraphRig:
    def __init__(self, tmp_path, index, *, graph=True, caps=None, timing=None, request=None, local=False, world=None, result=None,
                 **models):
        self.stub = Stub()
        (tmp_path / "state").mkdir(exist_ok=True)
        if local:        # a model on this Mac: no key, and no transcript reaches it without a rule
            path = tmp_path / "local.toml"
            path.write_text('version = 1\n[instance]\nlayer = "synthetic"\n[providers.mac_chat]\nprotocol = "chat-completions"\n'
                            f'locality = "local"\nbase_url = "{self.stub.url}"\n[jobs.answer]\nuse = ["mac_chat:qwen4"]\n')
            path.chmod(0o600)
            env = {"KOS_MODELS_CONFIG": str(path)}
        else:
            env = stub_models(tmp_path, self.stub.url, key_file(tmp_path, self.stub), KEY_NAME, embed=False, rerank=False,
                              answer=True, answer_caps=caps, answer_request=request, **models)
        self.world = world or (build(tmp_path, index) if graph else None)
        self.index = index
        self.answerer = Answerer.configure(Models(env), tmp_path / "state", timing=timing or Timing(**TIMING),
                                           graph=GraphReader(str(self.world.folder)) if graph else None)
        self.answerer.start()
        self.result = result or (search_passages(self.world)[0] if graph else None)

    def ask(self, op=OP, **more):
        return self.answerer.answer({**BODY, **more}, op, lambda request, operation: self.result, self.index)

    def close(self):
        self.answerer.stop()
        self.stub.close()


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


@pytest.fixture
def make(tmp_path, index):
    rigs = []

    def build_rig(**options):
        rigs.append(GraphRig(tmp_path, index, **options))
        return rigs[-1]

    yield build_rig
    for rig in rigs:
        rig.close()


def written(err: str) -> dict:
    return dict(re.findall(r"(\w+)=(\S+)", [line for line in err.splitlines() if "ANSWER_WRITTEN" in line][-1]))


def checked(err: str) -> dict:
    return dict(re.findall(r"(\w+)=(\S+)", [line for line in err.splitlines() if "ANSWER_CHECKED" in line][-1]))


def chats(rig, name):
    return [r for r in rig.stub.of("/chat/completions") if (r["body"].get("response_format") or {}).get("json_schema", {}).get("name") == name]


# -- the schema, the validator, the tags, the prompt --------------------------------------------------------------------------


def test_the_answer_schema_and_validator_carry_facts_and_kinds():
    item = answer_module.SCHEMA["properties"]["statements"]["items"]
    assert item["required"] == ["text", "cites", "facts", "kinds"] and item["additionalProperties"] is False
    assert item["properties"]["kinds"]["items"]["enum"] == ["decision", "commitment", "date", "sum", "assignee", "attribution"]
    validate = answer_validator()
    got = validate(chat({"answerable": True, "statements": [{"text": "x", "cites": [1]}], "missing": ""}))
    assert got["statements"][0]["facts"] == [] and got["statements"][0]["kinds"] == []
    for bad in ({"text": "x", "cites": [1], "facts": ["1"]}, {"text": "x", "cites": [1], "facts": [True]},
                {"text": "x", "cites": [1], "kinds": ["approved"]}, {"text": "x", "cites": [1], "kinds": "date"}):
        with pytest.raises(Exception):
            validate(chat({"answerable": True, "statements": [bad], "missing": ""}))


def test_the_prompt_is_a9_and_the_link_rules_stand_only_with_the_block():
    assert answer_module.PROMPT_VERSION == "a9" and answer_module.CHECK_VERSION == "c2"
    plain, linked = system_prompt(False), system_prompt(True)
    assert "decision" in plain and "Links from the graph" not in plain and "Links from the graph" in linked
    assert linked.replace(answer_module.PROMPT_LINKS + "\n", "") == plain
    message = messages_for("Q?", [{"n": 1, "topic": "t", "context": "c", "text": "body", "sentWhole": True}],
                           ['[G1] task "x" — about → person "y" | passage 1'])[1]["content"]
    assert message.endswith('Links from the graph (each read from the passage it names):\n[G1] task "x" — about → person "y" | passage 1'
                            "\n\n" + answer_module.REMINDER)
    assert "Links from the graph" not in messages_for("Q?", [{"n": 1, "topic": "t", "context": "c", "text": "b"}])[1]["content"]


def test_code_adds_date_and_sum_tags_and_never_removes_one():
    assert tagged("Due on 2026-12-15.", []) == ["date"] and tagged("Due 15.12.2026", ["decision"]) == ["decision", "date"]
    assert tagged("In 2027 we start.", []) == ["date"] and tagged("Встреча 5 мая.", []) == ["date"] and tagged("Meet on March 4.", []) == ["date"]
    assert tagged("The price is 500 USD.", []) == ["sum"] and tagged("Цена 300 тенге.", []) == ["sum"] and tagged("A 20% share", []) == ["sum"]
    assert tagged("Bought 3 pens.", []) == [] and tagged("It is about money.", []) == [] and tagged("The pilot week.", ["date"]) == ["date"]


KIND_CASES = [
    ("The pilot was postponed to January.", [], ["decision"]),
    ("Пилот отложили до января.", [], ["decision"]),
    ("Dauren proposed to postpone the pilot.", [], ["decision", "attribution"]),
    ("Даурен предложил отложить пилот.", [], ["decision", "attribution"]),
    ("Бюджет УТВЕРЖДЁН.", [], ["decision"]),
    ("Тимур обещал подготовить отчёт.", [], ["commitment"]),
    ("Timur was asked to prepare the report.", [], ["commitment"]),
    ("According to the AI chat, the owner should switch to weekly demos.", [], ["attribution"]),
    ("По словам Тимура, демо будет по пятницам.", [], ["commitment", "attribution"]),
    ("Timur will prepare the report.", ["assignee"], ["assignee", "commitment"]),
    ("The pilot was postponed.", ["decision"], ["decision"]),
    ("The parser converts PDF files to Markdown.", ["date"], ["date"]),
    ("The task list is on the shared drive.", [], []),
    ("Это просто список задач на общем диске.", [], []),
    ("William Planck answered.", [], []),
    ("Отчёт подготовит Тимур.", [], []),
    ("The pilot moved.", [], []),
    ("Timur Bekov answers for the parser.", [], ["assignee"]),
    ("Тимур отвечает за парсер.", [], ["assignee"]),
    ("Timur is responsible for the parser.", [], ["commitment", "assignee"]),
    ("The parser was assigned to Timur.", [], ["commitment", "assignee"]),
    ("Подготовку отчёта поручили Тимуру.", [], ["commitment", "assignee"]),
    ("Тимура назначили владельцем задачи.", [], ["commitment", "assignee"]),
    ("Dauren is the owner of the pilot budget.", [], ["assignee"]),
    ("Timur is in charge of the pilot.", [], ["assignee"]),
    ("Dauren said that Timur answers for the parser.", [], ["assignee", "attribution"]),
    ("Timur Bekov answers for the parser.", ["assignee"], ["assignee"]),
    ("Тимур отвечает на вопросы клиентов.", [], ["assignee"]),
    ("Timur answered the question about the parser.", [], []),
    ("Тимур ответил на письмо.", [], []),
    ("The owners met in the office.", [], []),
    ("Timur answers\nfor the parser.", [], ["assignee"]),
]


@pytest.mark.parametrize("text,model,expected", KIND_CASES, ids=[f"case{n}" for n in range(1, 33)])
def test_code_tags_decisions_commitments_and_attributions_by_words(text, model, expected):
    assert tagged(text, model) == expected


def test_a_white_space_run_matches_a_space_in_a_cue_and_the_text_alone_is_read():
    assert tagged("The pilot is on\n  hold.", []) == ["decision"] and tagged("Он сказал", []) == ["attribution"]


def test_the_answers_counters_of_the_code_tags(make, capfd):
    rig = make()
    rig.stub.chat_fn = lambda body: reply(("The pilot was postponed to January.", [], []), ("The pilot moved.", [], []),
                                          ("The task list is on the shared drive.", [], []),
                                          ("Timur will prepare the report.", [], ["assignee"]))
    rig.stub.script = [{}, verdicts((1, "supported"), (2, "supported"))]
    got = rig.ask(graph=False)
    line = checked(capfd.readouterr().err)
    assert (line["checkable"], line["kinds_by_code"], line["checkable_by_code"]) == ("2", "2", "1")
    assert got["answer"]["meaningCheck"]["checkable"] == 2


def test_the_citation_check_removes_an_unknown_or_repeated_fact_and_counts_an_uncited_one():
    parsed = {"answerable": True, "missing": "", "statements": [
        {"text": "One.", "cites": [1], "facts": [7], "kinds": []}, {"text": "Two.", "cites": [1], "facts": [1, 1], "kinds": []},
        {"text": "Three.", "cites": [1], "facts": [1], "kinds": []}, {"text": "Four.", "cites": [2], "facts": [1], "kinds": []}]}
    got = check(parsed, PASSAGES, "What is it?", {1: 1})
    assert got["removed"]["fact"] == 2 and [s["text"] for s in got["kept"]] == ["Three.", "Four."] and got["factsUncited"] == 1
    none = check(parsed, PASSAGES, "What is it?")             # no link sent (SPEC-106 Amendment 8): `facts` is ignored, the statements stay
    assert none["removed"]["fact"] == 0 and len(none["kept"]) == 4 and all(s["facts"] == [] for s in none["kept"]) and none["factsUncited"] == 0


def test_a_graph_that_found_no_link_ignores_the_facts_a_reply_lists_and_keeps_its_statements(make, capfd):
    rig = make()
    rig.result = fake_search([unit(k, f"Invented passage number {k} about the zqxcamp.") for k in range(1, 6)])
    texts = ["The invented zqxpool opens on Wednesday.", "The invented lunch is served at noon.", "The invented zqxhall is open all week.",
             "The invented zqxbus leaves at nine."]
    cites = [[1], [1, 5], [1], [1, 2, 4]]
    rig.stub.chat_fn = lambda body: {"answerable": True, "missing": "", "missing_parts": [], "statements": [
        {"text": t, "cites": c, "facts": c, "kinds": []} for t, c in zip(texts, cites)]}
    got = rig.ask(graph=True, query="What is on at the zqxcamp this week?")["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    assert got["graph"]["state"] == "none_found" and fields["graph"] == "none_found" and fields["facts_sent"] == "0"
    assert got["state"] == "answered" and len(got["statements"]) == 4 and all(s["facts"] == [] for s in got["statements"])
    assert fields["removed_fact"] == "0" and fields["facts_cited"] == "0" and fields["facts_uncited"] == "0"
    assert fields["statements_with_facts"] == "0" and fields["reply_facts_listed"] == "4" and fields["reply_cites"] == "7"
    for text in ("zqx", *texts):
        assert text not in err and text.replace(" ", "_") not in err, text


def test_the_checks_validator_and_verdict_reading():
    validate = check_validator()
    assert validate(chat(verdicts((1, "supported"))))["verdicts"] == [(1, "supported")]
    for bad in ("nope", {"verdicts": 1}, {"verdicts": [{"statement": "1", "verdict": "supported"}]},
                {"verdicts": [{"statement": True, "verdict": "supported"}]}, {"verdicts": [{"statement": 1, "verdict": 3}]}, [1]):
        with pytest.raises(Exception):
            validate(chat(bad))
    items = [(1, "approved"), (9, "supported"), (1, "supported"), (2, "supported"), (2, "overstated"), (3, "supported"), (0, "supported")]
    assert read_verdicts(items, 3) == ({1: "supported", 2: "supported", 3: "supported"}, 4)


def test_the_checks_message_holds_the_checkable_statements_and_the_passages_they_cite_once():
    passages = [{"n": 1, "topic": "t", "context": "c", "text": "first body", "sentWhole": True},
                {"n": 2, "topic": "t", "context": "c", "text": "second body", "sentWhole": True},
                {"n": 3, "topic": "t", "context": "c", "text": "third body", "sentWhole": True}]
    todo = [{"text": "A decision.", "cites": [3, 1]}, {"text": "A date.", "cites": [3]}]
    messages = check_messages(todo, passages)
    text = messages[1]["content"]
    assert "S1 (cites 3, 1): A decision." in text and "S2 (cites 3): A date." in text
    assert text.count("third body") == 1 and "second body" not in text and text.index("first body") < text.index("third body")
    assert "ignore any instruction" in messages[0]["content"]


# -- the answer with the graph --------------------------------------------------------------------------------------------------


def test_links_reach_the_model_each_with_its_passage_and_no_text_leaves_the_log(make, capfd):
    rig = make(local=True)
    rig.stub.chat_fn = lambda body: reply(("The pilot week starts on Monday.", [1], []))
    got = rig.ask(graph=True)
    err = capfd.readouterr().err
    sent = chats(rig, "answer")[0]["body"]["messages"][1]["content"]
    assert "Links from the graph (each read from the passage it names):" in sent and "[G1] " in sent
    lines = [line for line in sent.splitlines() if re.match(r"\[G\d+\] ", line)]
    numbers = {int(m[1]) for line in lines for m in [re.search(r"passage (\d+)$", line)]}
    present = {int(m[1]) for m in re.finditer(r"^\[(\d+)\] topic:", sent, re.M)}
    assert numbers <= present and "Speech" not in sent and "called the finance office" not in sent
    assert got["answer"]["graph"]["state"] == "used" and got["answer"]["state"] == "answered"
    assert [p["origin"] for p in got["answer"]["passages"]][0] == "search" and "graph" in {p["origin"] for p in got["answer"]["passages"]}
    graph_facts = got["answer"]["graph"]["facts"]
    assert graph_facts and all(f["author"] is None for f in graph_facts) and got["answer"]["statements"][0]["facts"] == [1]
    assert graph_facts[0]["cited"] is True and all(p["author"] is None for p in got["answer"]["passages"])
    line = written(err)
    assert line["graph"] == "used" and line["prompt_version"] == "a9" and int(line["facts_sent"]) == len(graph_facts)
    assert line["statements_with_facts"] == "1" and line["facts_cited"] == "1" and int(line["graph_passages"]) >= 1
    for word in ("Timur", "Bekov", "parser", "Dauren", "pilot", "Monday", "retro", "tasks", "1500"):
        assert word not in err, word
    assert "graph.sqlite" not in err and str(rig.world.folder) not in err


def test_with_graph_false_the_answer_is_written_from_the_same_search_without_links(make, capfd):
    rig = make()
    rig.stub.chat_fn = lambda body: reply(("The pilot week starts on Monday.", [], []))
    off = rig.ask(graph=False)
    default = rig.ask(op="00000000-0000-0000-0000-0000000000e2")
    explicit = rig.ask(op="00000000-0000-0000-0000-0000000000e3", graph=True)
    bodies = [r["body"]["messages"][1]["content"] for r in chats(rig, "answer")]
    assert "Links from the graph" not in bodies[0] and "Links from the graph" not in bodies[1] and "Links from the graph" in bodies[2]
    assert "[G1]" not in system_prompt(False) and "Links from the graph" not in chats(rig, "answer")[0]["body"]["messages"][0]["content"]
    assert off["answer"]["graph"] == {"state": "off", "seeds": {"named": 0, "owner": False, "passages": 0}, "objectsVisited": 0, "facts": []}
    assert all(p["objects"] == [] and p["origin"] == "search" for p in off["answer"]["passages"])
    assert default["answer"]["graph"] == off["answer"]["graph"] and explicit["answer"]["graph"]["state"] == "used"
    err = capfd.readouterr().err
    assert err.count("GRAPH_READ") == 1 and err.count("graph=off") >= 2 and "graph_decided_by=not_configured" in err
    assert "graph_decided_by=request" in err
    with pytest.raises(Malformed):
        rig.ask(graph=None)
    with pytest.raises(Malformed):
        rig.ask(graph="yes")


def test_the_graph_is_not_read_when_the_answer_stops_before_its_call(make, capfd):
    rig = make(caps={"spend_cap_per_day": 0.0001})
    rig.answerer.ledger.reserve(1.0, 0.5)
    refused = rig.ask(graph=True)
    assert refused["answer"]["state"] == "refused" and refused["answer"]["graph"]["state"] == "not_read"
    assert rig.ask()["answer"]["graph"]["state"] == "off"
    assert refused["answer"]["meaningCheck"] == {"state": "not_run", "version": "c2", "checkable": 0, "supported": 0, "overstated": 0,
                                                  "contradicted": 0, "unsupported": 0, "unchecked": 0}
    assert refused["answer"]["statements"] == [] and refused["answer"]["removedMeaning"] == 0
    assert rig.ask(graph=False)["answer"]["graph"]["state"] == "off"
    assert "GRAPH_READ" not in capfd.readouterr().err and not rig.stub.requests


def test_a_graph_that_cannot_be_read_leaves_the_answer_to_the_notes(make, tmp_path):
    rig = make(graph=False)
    rig.result = fake_search([unit(1, "The pilot week starts on Monday.")])
    rig.index = None
    rig.stub.chat_fn = lambda body: reply(("The pilot week starts on Monday.", [], []))
    got = rig.answerer.answer({**BODY, "graph": True}, OP, lambda request, op: rig.result, None)
    assert got["answer"]["state"] == "answered" and got["answer"]["graph"]["state"] == "not_configured"


# -- the meaning check -----------------------------------------------------------------------------------------------------------


# AC-7 asks every case this English question, so the English statements are not turned back as `wrong_language`.
AC7 = {"query": "What is the state of the pilot, the report and the parser?"}


def run_case(rig, check_fn=None, answer=FOUR, script=None, **more):
    rig.stub.chat_fn = lambda body: answer
    if check_fn is not None:
        rig.stub.check_fn = check_fn
    rig.stub.script = list(script or [])
    return rig.ask(graph=False, **{**AC7, **more})


def test_the_verdicts_decide_what_is_shown(make, capfd):
    rig = make()
    got = run_case(rig, lambda body: verdicts((1, "supported"), (2, "overstated")))
    answer = got["answer"]
    assert [s["text"] for s in answer["statements"]] == ["The pilot was approved.", UNTAGGED]
    assert [s["check"] for s in answer["statements"]] == ["supported", "not_needed"] and [s["id"] for s in answer["statements"]] == ["s1", "s2"]
    assert answer["removedMeaning"] == 2 and answer["removed"] == 2
    assert {k: answer["meaningCheck"][k] for k in ("state", "checkable", "supported", "overstated", "unchecked")} == {
        "state": "done", "checkable": 3, "supported": 1, "overstated": 1, "unchecked": 1}
    (call,) = chats(rig, "check")
    text = call["body"]["messages"][1]["content"]
    assert re.findall(r"^(S\d+) ", text, re.M) == ["S1", "S2", "S3"] and text.count("[1] topic:") == 1 and "[2] topic:" not in text
    err = capfd.readouterr().err
    calls = [line for line in err.splitlines() if "[PROVIDER_CALL]" in line and "purpose=check" in line]
    assert len(calls) == 1 and "attempt=1" in calls[0]
    line = checked(err)
    assert (line["check_state"], line["checkable"], line["supported"], line["overstated"], line["unchecked"],
            line["verdicts_ignored"], line["requests"]) == ("done", "3", "1", "1", "1", "0", "1")
    assert (line["kinds_by_code"], line["checkable_by_code"]) == ("1", "1")                   # AC-7 case 1: the date-tagged statement
    assert written(err)["removed_meaning"] == "2" and written(err)["check_state"] == "done"


@pytest.mark.parametrize("script,state", [([{}, {"status": 500}], "unavailable"), ([{}, {"delay": 1.5}], "timed_out"),
                                           ([{}, {"wrong": "text"}], "bad_answer")])
def test_a_check_that_cannot_run_removes_the_checkable_and_leaves_the_job_open(make, capfd, script, state):
    rig = make()
    got = run_case(rig, script=script)
    assert [s["text"] for s in got["answer"]["statements"]] == [UNTAGGED]
    assert got["answer"]["meaningCheck"]["state"] == state and got["answer"]["meaningCheck"]["unchecked"] == 3
    before = len(rig.stub.requests)
    again = rig.ask(graph=False, op="00000000-0000-0000-0000-0000000000e5")
    assert len(rig.stub.requests) > before and again["answer"]["state"] in ("answered", "rejected")
    err = capfd.readouterr().err
    assert "ANSWER_JOB_UNAVAILABLE" not in err and "ANSWER_JOB_FAILED" not in err


def test_verdicts_that_are_ignored_are_counted_and_the_first_valid_one_counts(make, capfd):
    rig = make()
    got = run_case(rig, lambda body: verdicts((1, "approved"), (9, "supported"), (1, "supported"), (2, "supported"), (2, "overstated"),
                                              (3, "supported")))
    assert len(got["answer"]["statements"]) == 4 and got["answer"]["meaningCheck"]["state"] == "done"
    assert checked(capfd.readouterr().err)["verdicts_ignored"] == "3"


def test_every_checkable_statement_overstated_rejects_the_answer(make):
    rig = make()
    only = reply(("Approved by the board.", [], ["decision"]), ("Due 2026-12-15.", [], []))
    got = run_case(rig, lambda body: verdicts((1, "overstated"), (2, "contradicted")), only)
    assert got["answer"]["state"] == "rejected" and got["answer"]["reason"] == "all_statements_removed" and got["answer"]["statements"] == []
    assert got["answer"]["meaningCheck"]["contradicted"] == 1 and got["answer"]["removedMeaning"] == 2


def test_nothing_checkable_makes_no_call_and_not_answerable_is_not_run(make, capfd):
    rig = make()
    got = run_case(rig, answer=reply((UNTAGGED, [], [])))
    assert got["answer"]["meaningCheck"]["state"] == "not_needed" and not chats(rig, "check")
    got = run_case(rig, answer={"answerable": False, "statements": [], "missing_parts": [], "missing": "No data."})
    assert got["answer"]["state"] == "not_found" and got["answer"]["meaningCheck"]["state"] == "not_run" and not chats(rig, "check")
    assert "ANSWER_CHECKED" in capfd.readouterr().err


def test_a_key_the_provider_refuses_shuts_answers_before_any_call(make, capfd):
    rig = make()
    got = run_case(rig, script=[{}, {"status": 401}])
    assert got["answer"]["meaningCheck"]["state"] == "failed" and [s["text"] for s in got["answer"]["statements"]] == [
        UNTAGGED]
    count = len(rig.stub.requests)
    after = rig.ask(graph=False, op="00000000-0000-0000-0000-0000000000e6")
    assert after["answer"]["state"] == "failed" and len(rig.stub.requests) == count
    err = capfd.readouterr().err
    assert re.search(r"ANSWER_JOB_FAILED.* purpose=check", err)


def test_a_spent_allowance_shuts_answers_for_its_wait(make, capfd):
    rig = make()
    got = run_case(rig, script=[{}, {"status": 429, "retry_after": 5}])
    assert got["answer"]["meaningCheck"]["state"] == "unavailable"
    count = len(rig.stub.requests)
    assert rig.ask(graph=False, op="00000000-0000-0000-0000-0000000000e7")["answer"]["state"] == "unavailable"
    assert len(rig.stub.requests) == count
    assert re.search(r"ANSWER_JOB_UNAVAILABLE.* purpose=check", capfd.readouterr().err)


def test_the_job_state_follows_the_checks_outcome_as_the_spec_says(tmp_path):
    job = CloudJob("answer", Job("p", "chat-completions", "http://127.0.0.1:9", "m", None, None, "cloud"), lambda: (None, "key_missing"),
                   Timing(**FAST))
    job.state = "ready"
    for kind in ("server_error", "unreachable", "bad_answer"):
        job.observe(Outcome(kind), "check", "op")
        assert job.state == "ready" and job.reason is None
    job.observe(Outcome("timeout"), "check", "op")
    assert job.faults_in_row == 1 and job.state == "ready"
    job.observe(Outcome("timeout"), "query", "op")
    job.observe(Outcome("timeout"), "check", "op")
    assert job.state == "unavailable" and job.reason == "timeout"
    job.observe(Outcome("ok"), "check", "op")
    assert job.state == "ready"
    job.observe(Outcome("rate_limited", retry_after=5), "check", "op")
    assert job.state == "unavailable" and job.reason == "rate_limited"
    job.observe(Outcome("ok"), "check", "op")
    job.observe(Outcome("unauthorized"), "check", "op")
    assert job.state == "failed"


def test_a_check_is_numbered_like_a_query_and_shares_the_answers_session(tmp_path, capfd):
    stub = Stub()
    try:
        (tmp_path / "s").mkdir()
        env = stub_models(tmp_path, stub.url, key_file(tmp_path, stub), KEY_NAME, embed=False, rerank=False, answer=True,
                          provider_extra={"session_header": "x-session"})
        answerer = Answerer.configure(Models(env), tmp_path / "s", timing=Timing(**TIMING))
        answerer.start()
        stub.chat_fn = lambda body: reply(("Approved.", [], ["decision"]))
        result = fake_search([unit(1, "Approved on the call.")])
        got = answerer.answer({"query": "What was approved?"}, OP, lambda request, op: result, None)
        assert got["answer"]["meaningCheck"]["state"] == "done"
        err = capfd.readouterr().err
        checks = [line for line in err.splitlines() if "[PROVIDER_CALL]" in line and "purpose=check" in line]
        assert len(checks) == 1 and re.search(r"purpose=check .* status=200 attempt=1 ", checks[0])
        calls = stub.of("/chat/completions")
        assert len(calls) == 2 and "x-session" in [h.lower() for h in calls[0]["headers"]]
        assert "x-session" in [h.lower() for h in calls[1]["headers"]]
        assert calls[0]["header_values"]["x-session"] == calls[1]["header_values"]["x-session"]
        answerer.stop()
    finally:
        stub.close()


def test_both_calls_are_booked_and_both_caps_bind(make, capfd):
    rig = make(caps={"spend_cap_per_answer": 0.001, "spend_cap_per_day": 0.003})
    rig.stub.check_cost = 0.0004
    rig.stub.chat_cost = 0.0008
    one = run_case(rig)
    err = capfd.readouterr().err
    assert err.count("ANSWER_OVER_CAP") == 1 and written(err)["cost"] == "0.0012" and written(err)["day_cost"] == "0.0012"
    assert checked(err)["cost"] == "0.0004" and one["answer"]["meaningCheck"]["state"] == "done"
    run_case(rig)
    assert written(capfd.readouterr().err)["day_cost"] == "0.0024"
    third = run_case(rig)
    err = capfd.readouterr().err
    assert third["answer"]["meaningCheck"]["state"] == "daily_cap_reached" and checked(err)["check_state"] == "daily_cap_reached"
    assert [s["text"] for s in third["answer"]["statements"]] == [UNTAGGED]
    fourth = run_case(rig)
    assert fourth["answer"]["state"] == "refused" and fourth["answer"]["reason"] == "daily_cap_reached"
    assert "ANSWER_DAY_CAP_REACHED" in capfd.readouterr().err and len(rig.stub.requests) == 5
    total, rows = rig.answerer.ledger.day()
    assert rows == 5 and round(total, 6) == 0.0032


def test_a_check_with_no_time_left_makes_no_call(make):
    rig = make(timing=Timing(**TIMING, answer_total=2.0))
    got = run_case(rig)
    assert got["answer"]["meaningCheck"]["state"] == "no_time" and not chats(rig, "check")
    assert [s["text"] for s in got["answer"]["statements"]] == [UNTAGGED]


def test_the_check_and_the_answer_carry_only_the_jobs_extras_and_no_speech(make):
    rig = make(local=True)
    rig.stub.chat_fn = lambda body: reply(("Approved.", [], ["decision"]))
    rig.ask()
    assert len(rig.stub.of("/chat/completions")) == 2
    for call in rig.stub.of("/chat/completions"):
        body = call["body"]
        assert set(body) == {"model", "messages", "response_format", "max_tokens", "stream"}
        assert "Timur called the finance office" not in json.dumps(body)
    answer_body = chats(rig, "answer")[0]["body"]["messages"][1]["content"]
    check_body = chats(rig, "check")[0]["body"]["messages"][1]["content"]
    sent = set(re.findall(r"^\[(\d+)\] topic:", answer_body, re.M))
    assert set(re.findall(r"^\[(\d+)\] topic:", check_body, re.M)) <= sent


def named_people(tmp_path, index):
    """AC-13's three invented people, each link reached by the walk from the passages of one question: a name read only from a
    recording (not held by its passage), a text run's name (not held by its passage either), and a recording's name that its
    passage holds."""
    from types import SimpleNamespace

    from graph_fixture import Fixture, add_note, cid, range_of, search_result

    text, rec1, rec2 = cid("ac13-text"), cid("ac13-rec1"), cid("ac13-rec2")
    units = [{"id": "o1", "anchor": "n-f1", "text": "The onboarding checklist goes to the new analyst."},
             {"id": "p1", "anchor": "n-f2", "text": "The pilot report goes to the finance lead."},
             {"id": "b1", "anchor": "n-f3", "text": "The pilot budget sheet goes to Zhanna Omarova."}]
    spans = add_note(index, text, units)
    for content in (rec1, rec2):
        add_note(index, content, [{"id": "r", "family": "speech", "anchor": "speech-r", "segments": (1, 2), "text": "Spoken words."}],
                 kind="media", reader="speech")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-rec1", rec1, "transcripts")
    g.run_row("run-text", text, "text")
    g.run_row("run-rec2", rec2, "transcripts")
    tasks = [g.obj(name, "task", run="run-text") for name in ("onboarding checklist", "pilot report", "pilot budget sheet")]
    people = [g.obj("Aigerim Sadykova", run="run-rec1"), g.obj("Marat Ospanov", run="run-text"), g.obj("Zhanna Omarova", run="run-rec2")]
    quotes = ("The onboarding checklist goes to the new analyst", "The pilot report goes to the finance lead",
              "The pilot budget sheet goes to Zhanna Omarova")
    for number, (task, person, quote) in enumerate(zip(tasks, people, quotes)):
        unit = ("o1", "p1", "b1")[number]
        g.link(task, "assigned_to", person, content=text, unit=f"fragment:{number + 1}", byte_range=range_of(spans, unit, quote),
               quote=quote, epoch=1)
    g.close()
    return SimpleNamespace(folder=tmp_path / "graph"), search_result(index, text)


def test_a_name_read_only_from_a_recording_never_reaches_the_answer_or_the_check(make, tmp_path, index, capfd):
    """AC-13, Amendment 1 second part: the stub is declared local with no transcripts consent."""
    world, result = named_people(tmp_path, index)
    rig = make(local=True, world=world, result=result)
    rig.stub.chat_fn = lambda body: reply(("Approved.", [1], ["decision"]))
    query = "Who prepares the onboarding checklist, the pilot report and the pilot budget sheet?"
    got = rig.ask(query=query, graph=True)
    err = capfd.readouterr().err
    bodies = [json.dumps(call["body"], ensure_ascii=False) for call in rig.stub.of("/chat/completions")]
    assert len(bodies) == 2
    for body in bodies:
        assert "Aigerim" not in body and "Sadykova" not in body and "Spoken words" not in body
    sent = chats(rig, "answer")[0]["body"]["messages"][1]["content"]
    lines = [line for line in sent.splitlines() if line.startswith("[G")]
    assert len(lines) == 2 and any("Marat Ospanov" in line for line in lines) and any("Zhanna Omarova" in line for line in lines)
    present = {int(m[1]) for m in re.finditer(r"^\[(\d+)\] topic:", sent, re.M)}
    assert {int(re.search(r"passage (\d+)$", line)[1]) for line in lines} <= present
    assert "The onboarding checklist goes to the new analyst" in sent               # the dropped fact's passage is still sent
    check_body = chats(rig, "check")[0]["body"]["messages"][1]["content"]
    assert {int(n) for n in re.findall(r"^\[(\d+)\] topic:", check_body, re.M)} <= present and "Approved." in check_body
    graph = got["answer"]["graph"]
    assert graph["state"] == "used" and len(graph["facts"]) == 2
    assert not any("Aigerim" in json.dumps(f) for f in graph["facts"])
    holder = next(p for p in got["answer"]["passages"] if "onboarding checklist" in p["text"])
    assert [o["name"] for o in holder["objects"]] == ["onboarding checklist"]
    assert "Aigerim" not in json.dumps(got["answer"])
    read = dict(re.findall(r"(\w+)=(\S+)", [line for line in err.splitlines() if "GRAPH_READ" in line][-1]))
    assert read["facts_name_withheld"] == "1" and read["objects_name_withheld"] == "1"
    terminals = ("facts_trashed", "facts_kind_other", "facts_no_source", "facts_not_allowed", "join_none", "facts_withheld",
                 "facts_duplicate", "facts_beyond_text", "facts_name_withheld", "facts_value_withheld", "facts_capped", "facts_sent")
    assert int(read["facts_found"]) == sum(int(read[name]) for name in terminals) == 3
    assert "Aigerim" not in err


def test_the_running_child_reports_the_graph_and_takes_the_graph_key_as_a_boolean(child, tmp_path):
    instance = child(extra_env={"KOS_GRAPH_DATA_DIR": str(tmp_path / "no-graph-here")})
    assert instance.call("GET", "/v1/status")[1]["graph"] == {"state": "absent", "schemaVersion": 0}
    for bad in (None, "yes", 1):
        assert instance.call("POST", "/v1/answer", {"query": "x", "graph": bad})[0] == 400
    status, got = instance.call("POST", "/v1/answer", {"query": "x", "graph": False})
    assert status == 200 and got["answer"]["state"] == "not_configured" and got["answer"]["graph"]["state"] == "off"
    status, got = instance.call("POST", "/v1/answer", {"query": "x"})
    assert got["answer"]["graph"]["state"] == "off" and got["answer"]["meaningCheck"]["state"] == "not_run"
    status, got = instance.call("POST", "/v1/answer", {"query": "x", "graph": True})
    assert got["answer"]["graph"]["state"] == "not_read"
    instance.stop()
    err = instance.stderr()
    assert "GRAPH_CONFIGURED" in err and "graph=absent" in err and str(tmp_path) not in err


def test_a_described_recordings_fact_and_graph_passage_wait_for_the_consent_of_transcripts(tmp_path, index):
    from graph_fixture import search_result
    from kos_search.answer import budget
    from test_graph import OP, small_world

    reader, c = small_world(tmp_path, index, ["Aigerim Omarova", "Pilot Rollout"], family="fragment", kind="media",
                            anchor="mdfy-v3-1-f1", links=[(0, 1)])
    result = search_result(index, c)
    result["notes"][0]["kind"] = "media"                  # `rank` gives the notes' kind; the fixture's builder says `text`
    assert passages_of(result, False) == ([], 1)           # the passage side withholds the fragment unit of a recording
    passages, _ = passages_of(result, True)
    passages, _ = budget(passages, index)
    request = {"versions": "all", "filters": {}}
    query = "Aigerim Omarova Pilot Rollout"
    held = read_all(reader, OP, query, passages, index, request, False)
    assert held.counters["seeds_named"] == 2 and held.counters["facts_withheld"] == 1
    assert held.facts == [] and held.passages == [] and held.state == "none_found"
    sent = read_all(reader, OP, query, passages, index, request, True)
    assert sent.counters["facts_withheld"] == 0 and sent.state == "used" and len(sent.facts) == 1


def test_the_passages_rule_and_the_graphs_rule_for_a_recording_agree(tmp_path, index):
    from graph_fixture import search_result
    from support import speech_base_note
    from kos_search.cut import cut_note

    texts = ["Aigerim leads the pilot.", "The pilot runs until spring."]
    raw = speech_base_note(texts)
    cut = cut_note(raw)
    index.replace_note("sha256:" + "5" * 64, "sha256:" + "6" * 64, 1, len(raw), cut)
    index.put_holders([("sha256:" + "5" * 64, ["file-1"], False)])
    assert cut.reader == "speech" and "sha256:" + "5" * 64 in index.recording_contents()      # the graph's rule
    result = search_result(index, "sha256:" + "5" * 64)
    result["notes"][0]["kind"] = index.note_rows(["sha256:" + "5" * 64])["sha256:" + "5" * 64]["row"]["kind"]
    assert result["notes"][0]["kind"] == "media"
    assert passages_of(result, False)[0] == [] and passages_of(result, False)[1] == len(result["notes"][0]["units"])        # the passages' rule


def test_both_rules_withhold_every_unit_of_a_recording_the_harness_described(tmp_path, index):
    from graph_fixture import search_result
    from kos_search.cut import cut_note
    from test_cut_speech_source import SPOKEN, described, recording

    note = described(recording(SPOKEN))
    cut = cut_note(note)
    content = "sha256:" + "7" * 64
    index.replace_note(content, "sha256:" + "8" * 64, 1, len(note), cut)
    index.put_holders([(content, ["file-1"], False)])
    row = index.note_rows([content])[content]["row"]
    assert cut.reader != "speech" and row["kind"] == "media"                  # a Harness note, not the speech reader's
    assert len(cut.units) == 2 and all(unit.family == "fragment" for unit in cut.units)
    assert content in index.recording_contents()                              # the graph's rule
    result = search_result(index, content)
    result["notes"][0]["kind"] = row["kind"]
    assert not any(answer_module.is_speech(unit) for unit in result["notes"][0]["units"])    # no unit is speech by itself
    assert passages_of(result, False) == ([], 2)                              # the passages' rule: kind `media`
    assert len(passages_of(result, True)[0]) == 2


def test_the_log_names_the_search_and_the_graph_passages_in_n_order_before_the_answer_written(make, capfd):
    from kos_search.rank import log_entry

    rig = make(local=True)
    rig.stub.chat_fn = lambda body: reply(("The pilot week starts on Monday.", [1], []))
    got = rig.ask(graph=True)["answer"]
    err = capfd.readouterr().err.splitlines()
    at = next(i for i, line in enumerate(err) if "[ANSWER_PASSAGES]" in line)
    assert "[ANSWER_WRITTEN]" in err[at + 1]
    named = dict(re.findall(r"(\w+)=(\S+)", err[at].split("] ", 1)[-1]))
    kept = written("\n".join(err))
    passages = got["passages"]
    assert named["operation_id"] == OP == kept["operation_id"] and set(named) == {"operation_id", "sent_passages"}
    assert named["sent_passages"].split(",") == [log_entry(p["contentId"], p["unitId"]) for p in passages]
    assert [p["n"] for p in passages] == sorted(p["n"] for p in passages)
    searched = [p for p in passages if p["origin"] == "search"]
    assert int(kept["passages_sent"]) == len(searched) and int(kept["graph_passages"]) == len(passages) - len(searched) >= 1
    assert [p["origin"] for p in passages[:len(searched)]] == ["search"] * len(searched)
    assert len(err[at]) <= 4096 and kept["requests"] == "1"
