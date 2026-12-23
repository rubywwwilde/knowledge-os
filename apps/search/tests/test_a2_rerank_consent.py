"""SPEC-327 B5, the reranker of search: passages of a recording go to it only when its consent names that recording; the others are left
out of the request, stay in the answer and keep their place. Invented text, a fake reranker on no network."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kos_search.cut import cut_note
from kos_search.embed import VectorEngine
from kos_search.jobs import Consent, source_digest
from kos_search.rank import search
from kos_search.rerank import Reranked
from kos_search.store import Index
from support import content_id, note_id, plain_note

OP = "00000000-0000-0000-0000-0000000000e1"
Q = "quillfeather"


@pytest.fixture
def index(tmp_path):
    opened = Index(tmp_path / "search").open()
    yield opened
    opened.close()


class Fake:
    """A reranker that keeps every request and scores a document by the digit after its marker, high for a low digit."""

    def __init__(self, consent: Consent) -> None:
        self.job = SimpleNamespace(job=SimpleNamespace(consent=consent, transcripts=consent.everything, locality="local", model="m"))
        self.requests: list[list[str]] = []
        self.state = "ready"

    def precheck(self):
        return None

    def rerank(self, query, documents, operation_id, **more):
        self.requests.append(list(documents))
        scores = [1.0 - 0.1 * int(next(ch for ch in doc.split("mark")[1] if ch.isdigit())) if "mark" in doc else 0.1 for doc in documents]
        return Reranked(scores=scores, requests=1, ms=1)


def put(index, name, kind, body):
    raw = plain_note(kind, body)
    cid = content_id(name)
    index.replace_note(cid, note_id(raw), 1, len(raw), cut_note(raw))
    return cid


def world(index):
    return {
        "text": put(index, "plain", "text", f"# T\n\n{Q} {Q} {Q} mark4 about a quay.\n"),
        "text2": put(index, "plain-two", "text", f"# T\n\n{Q} mark5 about a quay.\n"),
        "one": put(index, "rec-one", "media", f"# R\n\n{Q} {Q} mark2 spoken about a quay.\n"),
        "two": put(index, "rec-two", "media", f"# R\n\n{Q} {Q} mark1 spoken in secret about a quay.\n"),
    }


def ask(index, fake):
    return search(index, VectorEngine(index, None), {"query": Q, "versions": "all", "limit": 10, "units_per_note": 3}, OP, fake)


def sent(fake):
    return "\n".join(doc for request in fake.requests for doc in request)


def test_only_the_named_recording_and_the_text_note_reach_the_request_and_the_other_stays_in_the_answer(index):
    ids = world(index)
    fake = Fake(Consent(digests=frozenset({source_digest(ids["one"])})))
    answer = ask(index, fake)
    assert "spoken about" in sent(fake) and "mark4" in sent(fake)
    assert "secret" not in sent(fake) and "mark1" not in sent(fake)
    assert {n["contentId"] for n in answer["notes"]} == set(ids.values())           # search still finds the unnamed one


def test_a_consent_for_another_recording_or_none_sends_no_recording_and_all_sends_every_one(index):
    ids = world(index)
    other = Fake(Consent(digests=frozenset({"c" * 64})))
    ask(index, other)
    assert "spoken" not in sent(other) and "mark4" in sent(other)
    everything = Fake(Consent(everything=True))
    ask(index, everything)
    assert "secret" in sent(everything) and "spoken about" in sent(everything)


def test_the_withheld_passage_keeps_the_place_the_search_gave_it_while_the_scored_ones_are_ordered_by_score(index):
    ids = world(index)
    plain = ask(index, Fake(Consent()))
    place = [n["contentId"] for n in plain["notes"]].index(ids["two"])
    fake = Fake(Consent(digests=frozenset({source_digest(ids["one"])})))
    answer = ask(index, fake)
    assert [n["contentId"] for n in answer["notes"]].index(ids["two"]) == place
    assert all(unit.get("relevance") is None for n in answer["notes"] if n["contentId"] == ids["two"] for unit in n["units"])


def test_the_log_says_how_many_passages_the_reranker_did_not_get(index, capsys):
    ids = world(index)
    for consent, count in ((Consent(digests=frozenset({source_digest(ids["one"])})), 1), (Consent(), 2), (Consent(everything=True), 0)):
        capsys.readouterr()
        ask(index, Fake(consent))
        line = next(line for line in capsys.readouterr().err.splitlines() if "[QUERY_ANSWERED]" in line)
        assert f"rerank_withheld={count} " in line + " "
