"""SPEC-327 B5, search: one function decides per passage whether a recording may go to a job, by the digest of its source.
Two invented recordings, one named by a rule: nothing of the other reaches a passage, a fact, a value, a name or a rerank request."""

from __future__ import annotations

import pytest

from graph_fixture import Fixture, add_note, cid, range_of, read_all
from kos_search.answer import parse_answer_job, passages_of
from kos_search.graph import GraphReader
from kos_search.jobs import Consent, as_consent, parse_job, source_digest
from kos_search.store import Index

OP = "00000000-0000-0000-0000-0000000000d2"
FIRST, SECOND = cid("recording-one"), cid("recording-two")
TEXT = "The launch plan stays near budget. Review on Friday."
OTHER = "The launch plan moves to March. Review on Monday."


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


def two_recordings(tmp_path, index):
    """One graph, two recordings, one task `launch plan` with a value from each, and a person named only in the second."""
    first = add_note(index, FIRST, [{"id": "a1", "anchor": "a-f1", "text": TEXT}], kind="media", reader="harness")
    second = add_note(index, SECOND, [{"id": "b1", "anchor": "b-f1", "text": OTHER}], kind="media", reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-a", FIRST, "transcripts")
    g.run_row("run-b", SECOND, "transcripts")
    task = g.obj("launch plan", "task", run="run-a")
    g.value(task, "remark_a", "text", "stays near budget", content=FIRST, unit="fragment:1",
            byte_range=range_of(first, "a1", "The launch plan stays near budget"), quote="The launch plan stays near budget", epoch=1)
    g.value(task, "remark_b", "text", "moves to March", content=SECOND, unit="fragment:1",
            byte_range=range_of(second, "b1", "The launch plan moves to March"), quote="The launch plan moves to March", epoch=1)
    g.close()
    return GraphReader(str(tmp_path / "graph"))


def read(reader, index, consent):
    return read_all(reader, OP, "launch plan", [], index, {"versions": "all", "filters": {}}, consent)


def shown(out):
    return "\n".join(out.lines)


def test_the_consent_function_judges_by_the_digest_and_a_bool_means_all_or_none():
    one = source_digest(FIRST)
    assert Consent(digests=frozenset({one})).goes(one) and not Consent(digests=frozenset({one})).goes(source_digest(SECOND))
    assert as_consent(True).goes("x" * 64) and not as_consent(False).goes(one)
    assert not Consent(digests=frozenset({one})) and Consent(everything=True)        # a legacy truth test never opens a list


def test_a_graph_fact_of_the_named_recording_goes_and_nothing_of_the_other_does(tmp_path, index):
    reader = two_recordings(tmp_path, index)
    out = read(reader, index, Consent(digests=frozenset({source_digest(FIRST)})))
    text = shown(out)
    assert "stays near budget" in text
    assert "moves to March" not in text and "March" not in text and "Monday" not in text
    assert out.counters["facts_withheld"] == 1 and out.counters["facts_sent"] == 1


def test_another_recipient_model_or_no_rule_sends_neither(tmp_path, index):
    reader = two_recordings(tmp_path, index)
    none = read(reader, index, Consent())
    assert none.counters["facts_sent"] == 0 and "budget" not in shown(none) and "March" not in shown(none)
    elsewhere = read(reader, index, Consent(digests=frozenset({"c" * 64})))
    assert elsewhere.counters["facts_sent"] == 0 and "March" not in shown(elsewhere) and "budget" not in shown(elsewhere)


def test_every_recording_goes_when_all_are_open(tmp_path, index):
    reader = two_recordings(tmp_path, index)
    out = read(reader, index, Consent(everything=True))
    assert out.counters["facts_sent"] == 2 and "March" in shown(out) and "budget" in shown(out)


def test_a_name_read_only_from_the_unnamed_recording_stays_out(tmp_path, index):
    first = add_note(index, FIRST, [{"id": "a1", "anchor": "a-f1", "text": "Task 0 goes to Dana Orazova."}], kind="media", reader="harness")
    second = add_note(index, SECOND, [{"id": "b1", "anchor": "b-f1", "text": "Task 0 also goes to Aigerim Sadykova."}],
                      kind="media", reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-a", FIRST, "transcripts")
    g.run_row("run-b", SECOND, "transcripts")
    task = g.obj("Task 0", "task", run="run-a")
    dana, aigerim = g.obj("Dana Orazova", run="run-a"), g.obj("Aigerim Sadykova", run="run-b")
    g.link(task, "assigned_to", dana, content=FIRST, unit="fragment:1", byte_range=range_of(first, "a1", "Task 0 goes to Dana Orazova"),
           quote="Task 0 goes to Dana Orazova", epoch=1)
    g.link(task, "assigned_to", aigerim, content=SECOND, unit="fragment:1",
           byte_range=range_of(second, "b1", "Task 0 also goes to Aigerim Sadykova"), quote="Task 0 also goes to Aigerim Sadykova", epoch=1)
    g.close()
    out = read_all(GraphReader(str(tmp_path / "graph")), OP, "Task 0", [], index, {"versions": "all", "filters": {}},
                   Consent(digests=frozenset({source_digest(FIRST)})))
    names = [o["name"] for objects in out.objects.values() for o in objects]
    assert "Dana Orazova" in shown(out) and "Aigerim" not in shown(out) and "Aigerim Sadykova" not in names


def result_of(index, content, anchor):
    return {"notes": [{"contentId": content, "kind": "media", "fileIds": [], "topic": None, "note": {"contentId": content, "epoch": 1},
                       "units": [{"unitId": "u", "rank": 1, "anchor": anchor, "range": [0, 5], "context": "", "text": "words",
                                  "truncated": False, "family": "section"}]}]}


def test_the_passages_of_one_recording_go_and_those_of_the_other_are_withheld_and_counted(index):
    both = {"notes": [result_of(index, FIRST, "a")["notes"][0], result_of(index, SECOND, "b")["notes"][0]]}
    both["notes"][1]["units"][0]["rank"] = 2
    chosen, withheld = passages_of(both, Consent(digests=frozenset({source_digest(FIRST)})))
    assert [p["contentId"] for p in chosen] == [FIRST] and withheld == 1
    chosen, withheld = passages_of(both, False)
    assert chosen == [] and withheld == 2
    chosen, withheld = passages_of(both, True)
    assert len(chosen) == 2 and withheld == 0


def answer_description(**more):
    return {"provider": "mac_llm", "protocol": "chat-completions", "base_url": "http://127.0.0.1:9001/v1", "model": "qwen4",
            "request": None, "locality": "local", "origin": "file", "transcripts": False, "capPerAnswer": 0.02, "capPerDay": 1.0, **more}


def test_the_answer_job_reads_the_listed_digests_and_refuses_a_malformed_list_or_a_cloud_list():
    kind, spec = parse_answer_job(answer_description(transcripts_listed=["a" * 64]))
    assert kind == "configured" and spec.consent.goes("a" * 64) and not spec.consent.goes("b" * 64) and not spec.consent.everything
    assert parse_answer_job(answer_description())[1].consent == Consent()           # an older answer lacks the key
    for bad in (["short"], "a" * 64, [1], ["A" * 64]):
        assert parse_answer_job(answer_description(transcripts_listed=bad))[0] == "malformed_job"
    cloud = answer_description(locality="cloud", base_url="https://example.com/v1", transcripts_listed=["a" * 64])
    assert parse_answer_job(cloud)[0] == "malformed_job"           # a cloud answer job needs a rule for all sources


RERANK = {"provider": "mac_llm", "protocol": "rerank", "origin": "file", "model": "rank1", "base_url": "http://127.0.0.1:9001/v1",
          "request": None, "locality": "local"}


def test_a_local_reranker_runs_with_some_recordings_open_and_stays_not_run_with_none():
    assert parse_job(RERANK, "rerank") == ("not_run", "transcripts_not_allowed")
    assert parse_job(dict(RERANK, transcripts=False, transcripts_listed=[]), "rerank") == ("not_run", "transcripts_not_allowed")
    kind, job = parse_job(dict(RERANK, transcripts=False, transcripts_listed=["a" * 64]), "rerank")
    assert kind == "configured" and job.consent.goes("a" * 64) and not job.consent.goes("b" * 64)
    kind, job = parse_job(dict(RERANK, transcripts=True), "rerank")
    assert kind == "configured" and job.consent.everything
