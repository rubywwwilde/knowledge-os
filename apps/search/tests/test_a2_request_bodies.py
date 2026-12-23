"""SPEC-327 B5, test 17: what really leaves the search process. Two invented recordings, one named by a rule: every request body of the
answer's model (the first round, the second round and the meaning check) and of the reranker is captured at a stub on loopback, and nothing
of the other recording is in any of them: passage, fact, value, date, conflict, review entry, or a name read only there."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from graph_fixture import Fixture, add_note, cid, range_of, search_result
from kos_search import claim_evidence
from kos_search.answer import Answerer
from kos_search.cli import configure_jobs
from kos_search.graph import GraphReader
from kos_search.jobs import Timing, source_digest
from kos_search.models import Models
from kos_search.store import Index
from spec106_rig import FLASH, RERANKER, close, models_file
from stub import Stub, is_check

OP = "00000000-0000-0000-0000-000000001700"
OPEN, CLOSED = cid("recording-open"), cid("recording-closed")
A, B = source_digest(OPEN), source_digest(CLOSED)
QUESTION = "When is the launch plan due and who gets it?"
SAID = {OPEN: ("The launch plan is due 2027-03-08.", "The launch plan goes to Dana Orazova.", "The budget is near 40 units."),
        CLOSED: ("The launch plan is due 2027-04-09.", "The launch plan goes to Aigerim Sadykova.", "The budget is near 90 units.")}
# A word or a value that only that recording holds: its description's topic, its passages, its date, its number, its person.
ONLY = {OPEN: ("Northern call", "2027-03-08", "Dana", "Orazova", "40 units"),
        CLOSED: ("Southern call", "2027-04-09", "Aigerim", "Sadykova", "90 units")}
TOPIC = {OPEN: "Northern call", CLOSED: "Southern call"}


def person_of(content):
    return SAID[content][1].rstrip(".").split(" goes to ")[1]


def world(tmp_path, index, monkeypatch, described):
    """`described`: the recordings whose note carries a description (the reader of such a note, and its topic); the others are bare
    transcripts. The graph holds a date, a person and an open question from each, and the dates contradict each other."""
    g = Fixture(tmp_path / "graph")
    task = None
    review = []
    for number, content in enumerate((OPEN, CLOSED), 1):
        run = f"run-{number}"
        g.run_row(run, content, "transcripts")
        topic = TOPIC[content] if content in described else ""
        rows = [{"id": f"{number}{k}", "anchor": f"speech-s{number}{k}", "text": text, "context": topic, "family": "speech",
                 "segments": (k, k)} for k, text in enumerate(SAID[content], 1)]
        spans = add_note(index, content, rows, kind="media", file_ids=(f"file-{number}",), topic=topic or None,
                         reader="harness" if topic else "speech")
        task = task or g.obj("launch plan", "task", run=run)
        person = g.obj(person_of(content), run=run)
        due, to, budget = (text.rstrip(".") for text in SAID[content])
        day = due.split()[-1]
        g.value(task, "due_date", "date", day, content=content, unit="segment:1", byte_range=range_of(spans, f"{number}1", due), quote=due)
        g.link(task, "assigned_to", person, content=content, unit="segment:2", byte_range=range_of(spans, f"{number}2", to), quote=to)
        g.value(task, "remark", "text", budget, content=content, unit="segment:3", byte_range=range_of(spans, f"{number}3", budget), quote=budget)
        review.append({"reason": "date_conflict", "alternatives": [day], "evidence": {
            "contentId": content, "unit": "segment:1", "quote": due, "wording": due, "start": 0, "end": 1, "noteContentId": "n", "epoch": 1}})
    g.close()
    names = [person_of(content) for content in SAID]

    def load(db, assertions):
        for a in assertions:
            doubt = {"marks": ["identity_unresolved"], "candidates": names} if a["relation"] == "remark" else {"marks": []}
            a["evidence"] = {"kind": "fact", "basis": "stated", "contentId": a["content_id"], "unit": a["unit"], "start": 0, "end": 1,
                             "wording": a["quote"], "quote": a["quote"], "noteContentId": "n", "epoch": 1, "dates": [], **doubt}
        return [dict(item) for item in review]

    monkeypatch.setattr(claim_evidence, "load", load)
    for name in ("version_matches", "inside", "matches_passage"):
        monkeypatch.setattr(claim_evidence, name, lambda *a: True)
    return tmp_path / "graph"


def rule(provider, model, *digests):
    lines = ["[[egress]]", f'to = "{provider}"', 'layers = ["synthetic"]', 'material = ["transcripts"]', f"models = {json.dumps([model])}"]
    if not digests:
        return "\n".join([*lines, 'sources = "all"']) + "\n"
    listed = ", ".join(f'{{ sha256 = "{digest}" }}' for digest in digests)
    return "\n".join([*lines, 'sources = "listed"', 'recorded = "an invented consent"', f"listed = [ {listed} ]"]) + "\n"


@pytest.fixture
def rigs(tmp_path, monkeypatch):
    made = []

    def build(described, *rules, make=world):
        folder = tmp_path / f"rig{len(made)}"
        (folder / "state").mkdir(parents=True)
        index = Index(folder / "idx").open()
        graph = make(folder, index, monkeypatch, described)
        stub = Stub()
        env = models_file(folder, stub, answer="local", rerank="local")
        with open(env["KOS_MODELS_CONFIG"], "a") as file:
            file.write("".join(rules))
        models = Models(env)
        _vectors, reranker = configure_jobs(index, env, models)
        answerer = Answerer.configure(models, folder / "state", timing=Timing(), graph=GraphReader(str(graph)), reranker=reranker)
        made.append(SimpleNamespace(index=index, stub=stub, answerer=answerer, reranker=reranker))
        answerer.start()
        reranker.start()
        if reranker.job is not None:
            reranker.job.wait_ready(5)
        return made[-1]

    yield build
    for rig in made:
        close(rig.answerer, rig.reranker)
        rig.stub.close()
        rig.index.close()


def ask(rig, contents=(OPEN, CLOSED)):
    """One answer in two rounds and its check: the first reply is in the wrong script, the second cites a passage and a fact."""
    replies = []

    def chat(body):
        replies.append(body)
        if len(replies) == 1:
            return {"answerable": True, "missing": "", "missing_parts": [],
                    "statements": [{"text": "План запуска готов к сроку.", "cites": [1], "facts": [], "kinds": []}]}
        return {"answerable": True, "missing": "Nothing says who pays for it.", "missing_parts": [],
                "statements": [{"text": "The launch plan has a due date and a person.", "cites": [1], "facts": [1], "kinds": ["date"]},
                               {"text": "The launch plan stays near its budget.", "cites": [1], "facts": [], "kinds": []}]}

    rig.stub.chat_fn = chat
    rig.stub.score_fn = lambda query, document: 1.0                                             # every fact passes the reranker
    result = search_result(rig.index, *contents)
    got = rig.answerer.answer({"query": QUESTION, "versions": "current", "filters": {}, "graph": True}, OP,
                              lambda request, operation: result, rig.index)
    bodies = [r["body"] for r in rig.stub.of("/chat/completions")]
    writes, checks = [b for b in bodies if not is_check(b)], [b for b in bodies if is_check(b)]
    reranks = [r["body"] for r in rig.stub.of("/rerank") if "launch plan" in json.dumps(r["body"])]
    return got, writes, checks, reranks


def text(bodies):
    return json.dumps(bodies, ensure_ascii=False)


def holds(bodies, content):
    return [word for word in ONLY[content] if word in text(bodies)]


@pytest.mark.parametrize("described", [(), (OPEN,), (CLOSED,), (OPEN, CLOSED)])
def test_no_request_of_the_answer_or_the_reranker_holds_anything_of_the_recording_that_is_not_named(rigs, described):
    rig = rigs(described, rule("mac_chat", FLASH, A), rule("mac_rerank", RERANKER, A))
    got, writes, checks, reranks = ask(rig)
    assert (len(writes), len(checks), bool(reranks)) == (2, 1, True), got["answer"]          # both rounds, the check, the facts' reranker
    assert "Links from the graph" in text(writes[:1]) and "was not in" in text(writes[1]) and "2027-03-08" in text(checks)
    for bodies in (writes[:1], writes[1:], checks, reranks):
        assert holds(bodies, CLOSED) == []
    assert {"2027-03-08", "Orazova", "40 units"} <= set(holds(writes[:1], OPEN))             # the named one does go


@pytest.mark.parametrize("rules", [(), (rule("mac_chat", "another/model", A),), (rule("mac_rerank", RERANKER, A),)])
def test_with_no_rule_or_one_for_another_model_or_recipient_nothing_of_either_goes_to_the_answers_model(rigs, rules):
    _got, writes, checks, _ = ask(rigs((OPEN, CLOSED), *rules))
    assert writes == checks == []                                                            # no passage may go, so nothing is asked


def test_with_every_recording_open_both_go_as_before(rigs):
    _got, writes, checks, reranks = ask(rigs((OPEN, CLOSED), rule("mac_chat", FLASH), rule("mac_rerank", RERANKER)))
    for day in ("2027-03-08", "2027-04-09"):
        assert day in text(writes[:1]) and day in text(writes[1:]) and day in text(reranks)
    assert checks
