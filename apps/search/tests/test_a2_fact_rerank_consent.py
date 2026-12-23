"""SPEC-327 B5, the reranker of the facts: a fact's line goes to it only when its own consent covers the source of the fact and of every
name and value in the line, whatever the answer's model may receive. Invented recordings and names, a fake reranker on no network."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from graph_fixture import Fixture, add_note, cid, range_of
from kos_search import claim_evidence
from kos_search.graph import GraphReader, select_facts
from kos_search.jobs import Consent, Timing, source_digest
from kos_search.store import Index

OP = "00000000-0000-0000-0000-0000000000e3"
FIRST, SECOND, PLAIN, OTHER = cid("recording-one"), cid("recording-two"), cid("plain-document"), cid("another-document")
A, B = source_digest(FIRST), source_digest(SECOND)


def only(*digests):
    return Consent(digests=frozenset(digests))


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


class Fake:
    """A reranker that keeps what it is sent and scores everything high."""

    def __init__(self, consent):
        self.job = SimpleNamespace(job=SimpleNamespace(consent=consent, locality="local"))
        self.sent: list[str] = []

    def precheck(self):
        return None

    def rerank(self, query, documents, operation_id, **more):
        self.sent.extend(documents)
        return SimpleNamespace(outcome=None, scores=[1.0] * len(documents), status=None)


def ask(tmp_path, index, answer, rerank, query="launch plan"):
    reader = GraphReader(str(tmp_path / "graph"))
    got = reader.read(OP, query, [], index, {"versions": "all", "filters": {}}, answer)
    fake = Fake(rerank)
    context = SimpleNamespace(selection={}, reranker=fake, left=lambda: 30, timing=Timing(), operation_id=OP, reserve=lambda: 1,
                              settle=lambda *a: None, price=lambda *a: 0, spec=None)
    chosen = select_facts(got.candidates, query, got.seeds, context)
    return "\n".join(fake.sent), reader.finish(got, chosen, context.selection)


def a_name_from_a_recording(tmp_path, index, text="The launch plan goes to AO."):
    """A document says who gets the plan by initials; only the first recording says whose initials they are."""
    add_note(index, FIRST, [{"id": "a1", "anchor": "a-f1", "text": "Our new colleague AO is Aigerim Sadykova."}], kind="media", reader="harness")
    note = add_note(index, PLAIN, [{"id": "d1", "anchor": "d-f1", "text": text}], kind="text", reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-a", FIRST, "transcripts")
    g.run_row("run-d", PLAIN, "text")
    task, person = g.obj("launch plan", "task", run="run-d"), g.obj("Aigerim Sadykova", run="run-a")
    quote = text.rstrip(".")
    g.link(task, "assigned_to", person, content=PLAIN, unit="fragment:1", byte_range=range_of(note, "d1", quote), quote=quote, epoch=1)
    return g


@pytest.mark.parametrize("answer", [only(A), Consent(everything=True)])
def test_a_name_read_only_from_a_recording_the_reranker_may_not_have_stays_out_of_its_request(tmp_path, index, answer, capsys):
    a_name_from_a_recording(tmp_path, index).close()
    sent, out = ask(tmp_path, index, answer, only(B))
    assert sent == "" and "Aigerim Sadykova" in "\n".join(out.lines)              # the answer's own consent opens the name
    assert out.counters["facts_rerank_withheld"] == 1
    assert "facts_rerank_withheld=1" in capsys.readouterr().err


def test_the_name_goes_when_the_reranker_may_have_that_recording_or_every_one(tmp_path, index):
    a_name_from_a_recording(tmp_path, index).close()
    for consent in (only(A), Consent(everything=True)):
        sent, out = ask(tmp_path, index, only(A), consent)
        assert "Aigerim Sadykova" in sent and out.counters["facts_rerank_withheld"] == 0


def test_the_name_goes_when_a_document_or_the_facts_own_text_holds_it(tmp_path, index):
    g = a_name_from_a_recording(tmp_path, index, "The launch plan goes to Aigerim Sadykova.")
    g.close()
    assert "Aigerim Sadykova" in ask(tmp_path, index, only(A), only(B))[0]


@pytest.mark.parametrize("said, goes", [("Aigerim Sadykova is here.", True), ("She is here.", False)])
def test_a_name_that_a_document_gave_too_is_no_recordings_name_when_its_note_holds_it(tmp_path, index, said, goes):
    """The graph's model writes a document's names with the names of the whole store before it: only the note says where a name is from."""
    g = a_name_from_a_recording(tmp_path, index)
    add_note(index, OTHER, [{"id": "o1", "anchor": "o-f1", "text": said}], kind="text", reader="harness")
    g.run_row("run-o", OTHER, "text")
    g.key(g.objects["Aigerim Sadykova"], "Aigerim Sadykova", "run-o", "name")
    g.close()
    assert ("Aigerim Sadykova" in ask(tmp_path, index, only(A), only(B))[0]) is goes


def test_a_fact_of_one_open_recording_with_a_name_of_another_needs_both(tmp_path, index):
    add_note(index, FIRST, [{"id": "a1", "anchor": "a-f1", "text": "Our new colleague AO is Aigerim Sadykova."}], kind="media", reader="harness")
    second = add_note(index, SECOND, [{"id": "b1", "anchor": "b-f1", "text": "The launch plan goes to AO."}], kind="media", reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-a", FIRST, "transcripts")
    g.run_row("run-b", SECOND, "transcripts")
    task, person = g.obj("launch plan", "task", run="run-b"), g.obj("Aigerim Sadykova", run="run-a")
    g.link(task, "assigned_to", person, content=SECOND, unit="fragment:1", byte_range=range_of(second, "b1", "The launch plan goes to AO"),
           quote="The launch plan goes to AO", epoch=1)
    g.close()
    for consent, goes in ((only(A), False), (only(B), False), (only(A, B), True)):
        assert ("Aigerim" in ask(tmp_path, index, only(A, B), consent)[0]) is goes


# -- what the evidence of a fact adds to its line: another note's date, and the names an identity doubt is about ----------------------


def with_evidence(monkeypatch, evidence):
    """The evidence of a published fact, laid over the invented store: `evidence` gives the extra fields by content ID."""
    def load(db, assertions):
        for a in assertions:
            if a["content_id"] in evidence:
                a["evidence"] = {"kind": "fact", "basis": "stated", "contentId": a["content_id"], "unit": "fragment:1", "start": 0, "end": 1,
                                 "marks": [], "dates": [], **evidence[a["content_id"]]}
        return []

    monkeypatch.setattr(claim_evidence, "load", load)
    for name in ("version_matches", "inside", "matches_passage"):
        monkeypatch.setattr(claim_evidence, name, lambda *a: True)


def test_a_date_of_another_recording_in_the_line_needs_that_recording_too(tmp_path, index, monkeypatch):
    note = add_note(index, PLAIN, [{"id": "d1", "anchor": "d-f1", "text": "The launch plan is due 2027-03-08."}], kind="text", reader="harness")
    first = add_note(index, FIRST, [{"id": "a1", "anchor": "a-f1", "text": "The launch plan is due 2027-04-09."}], kind="media", reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-a", FIRST, "transcripts")
    g.run_row("run-d", PLAIN, "text")
    task = g.obj("launch plan", "task", run="run-d")
    for content, given, unit, day in ((PLAIN, note, "d1", "2027-03-08"), (FIRST, first, "a1", "2027-04-09")):
        quote = f"The launch plan is due {day}"
        g.value(task, "due_date", "date", day, content=content, unit="fragment:1", byte_range=range_of(given, unit, quote), quote=quote, epoch=1)
    g.close()
    with_evidence(monkeypatch, {PLAIN: {}, FIRST: {}})
    sent, out = ask(tmp_path, index, only(A), only(B))
    assert "2027-04-09" not in sent and any("2027-04-09" in line for line in out.lines)
    assert "2027-04-09" in ask(tmp_path, index, only(A), only(A))[0]


def test_the_names_an_identity_doubt_lists_follow_the_consent_of_each_job(tmp_path, index, monkeypatch):
    """The doubt's names come from the whole graph. One that only a closed recording gave is not listed to the answer's model either."""
    add_note(index, FIRST, [{"id": "a1", "anchor": "a-f1", "text": "Aigerim Sadykova joined."}], kind="media", reader="harness")
    note = add_note(index, PLAIN, [{"id": "d1", "anchor": "d-f1", "text": "The launch plan stays with Aigerim."}], kind="text", reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-a", FIRST, "transcripts")
    g.run_row("run-d", PLAIN, "text")
    task = g.obj("launch plan", "task", run="run-d")
    g.obj("Aigerim Omarova", run="run-d")
    g.obj("Aigerim Sadykova", run="run-a")
    g.value(task, "remark", "text", "stays with Aigerim", content=PLAIN, unit="fragment:1",
            byte_range=range_of(note, "d1", "The launch plan stays with Aigerim"), quote="The launch plan stays with Aigerim", epoch=1)
    g.close()
    with_evidence(monkeypatch, {PLAIN: {"marks": ["identity_unresolved"], "candidates": ["Aigerim Omarova", "Aigerim Sadykova"]}})
    closed = "\n".join(ask(tmp_path, index, Consent(), only(B))[1].lines)
    assert "Omarova" in closed and "Sadykova" not in closed
    sent, out = ask(tmp_path, index, only(A), only(B))
    assert "Sadykova" not in sent and "Sadykova" in "\n".join(out.lines)
    assert "Sadykova" in ask(tmp_path, index, only(A), only(A))[0]
