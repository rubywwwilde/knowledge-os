"""Exercise the graph writer and the search reader against one invented store."""

import hashlib
from pathlib import Path
import sys

import pytest

from graph_fixture import read_all, search_result
from kos_search.answer import budget, passages_of
from kos_search.cut import Cut, Meta, Unit
from kos_search.graph import GraphReader
from kos_search.store import Index


@pytest.fixture
def publish(tmp_path):
    graph = Path(__file__).resolve().parents[2] / "graph"
    sys.path[:0] = [str(graph / "src"), str(graph / "tests")]
    try:
        from helpers import Env
        from kos_graph.extraction.index import ObjectIndex
        from test_claim_evidence import CID1, extract
    finally:
        del sys.path[:2]
    env = Env(tmp_path)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Test Owner", [], run=None, owner=True)
    idx = Index(tmp_path / "idx").open()

    def run(words, **kwargs):
        record, source, body = extract(env, words, **kwargs)
        digest = "sha256:" + hashlib.sha256(body).hexdigest()
        width = len(words.encode())
        start = len(source) - width

        def read(*, epoch=1, holders=("other", "F"), note=digest, offset=0):
            u = Unit("test-f1", "fragment", 5, 5 + width, anchor="f1", source_start=start + offset,
                     source_end=len(source) + offset, text=words, ordinal=0)
            idx.replace_note(CID1, note, epoch, len(source), Cut("harness", None, Meta(kind="text"), [u], []))
            idx.put_holders([(CID1, list(holders), False)])
            p, _ = budget(passages_of(search_result(idx, CID1), False)[0], idx)
            reader = GraphReader(str(tmp_path / "store"))
            return read_all(reader, "test", "Nora Submit report", p, idx, {}, False).public()

        return record, read

    yield run
    idx.close()
    env.store.close()


def test_join_after_restart_is_bound_to_the_writer_and_rendering(publish):
    record, read = publish("Nora will submit report by 15 May.", written="15 May")
    for _ in range(2):
        out = read()
        facts = {f["relation"]: f for f in out["facts"]}
        assert set(facts) == {"due_date", "assigned_to"}, out
        assert facts["due_date"]["value"] == "15 May" and facts["due_date"]["validFrom"] is None
        for f in facts.values():
            stored = next(row for row in record["facts"] if row["key"] == f["assertion"])
            assert f["verified"] and stored["evidence"] == f["evidence"]
            assert f["evidence"]["fileId"] == "F"
    for changed in [{"epoch": 2}, {"holders": ["other"]}, {"note": "sha256:" + "b" * 64}, {"offset": 4}]:
        assert read(**changed)["facts"] == []


def test_review_only_while_the_same_passage_is_visible(publish):
    record, read = publish("Nora may submit report.")
    for _ in range(2):
        out = read()
        assert not out["facts"]
        assert out["review"] == [{**item, "passage": 1} for item in record["review"]]
    assert not read(epoch=2).get("review")


def test_supported_statement_survives_an_invented_year_and_wrong_citation(publish):
    from kos_search.answer import check

    _, read = publish("Nora will submit report by 15 May.", written="15 May")
    evidence = {f["n"]: f for f in read()["facts"]}
    facts = {n: f["passage"] for n, f in evidence.items()}
    assert len(facts) == 2
    passages = [{"n": 1, "text": "Nora will submit report by 15 May.", "context": ""},
                {"n": 2, "text": "Nora was there.", "context": ""}]
    supported = {"text": "Nora will submit the report by 15 May.", "cites": [1], "facts": list(facts)}
    parsed = {"answerable": True, "missing": "", "statements": [
        {**supported, "cites": [2]}, supported, {**supported, "text": "Expected on 15 May 2030."}]}
    checked = check(parsed, passages, "When is the report due?", facts, evidence=evidence)
    assert checked["state"] == "answered" and checked["removed"]["fact"] == 2
    assert [s["text"] for s in checked["kept"]] == [supported["text"]]


def test_only_a_reproducible_total_has_a_calculation():
    from kos_search.claim_evidence import calculations

    answer = [{"id": "s1", "text": "They have 53 crates.", "cites": [1, 2]}]
    assert calculations(answer, {1: "18 crates", 2: "35 crates", 3: "7 crates"}) == [
        {"statement": "s1", "operation": "+", "result": "53 crates",
         "operands": [{"passage": 1, "value": "18"}, {"passage": 2, "value": "35"}]}]
    assert not calculations(answer, {1: "53 crates", 2: "35 crates"})
    assert not calculations(answer, {1: "18 tons", 2: "35 crates"})


def test_dates_in_one_passage_are_scoped_to_the_statement():
    from kos_search.answer import check

    first = "The regional permit expires on 16 March."
    second = "The international permit expires on 16 March 2035."
    passages = [{"n": 1, "text": first + " " + second, "context": ""}]
    evidence = {n: {"passage": 1, "evidence": {"dates": [{"written": written, "inferred": n == 1}]}}
                for n, written in [(1, "16 March"), (2, "16 March 2035")]}
    moved = "On 16 March 2035, the international permit expires."
    for listed in ([2], []):
        result = check({"answerable": True, "missing": "", "statements": [
            {"text": first, "cites": [1], "facts": [1]},
            {"text": first[:-1] + " 2035.", "cites": [1], "facts": []},
            {"text": first[:-1] + " 2037.", "cites": [1], "facts": [1]},
            {"text": moved.replace("international", "regional"), "cites": [1], "facts": listed},
            {"text": moved, "cites": [1], "facts": listed},
            {"text": second, "cites": [1], "facts": listed}]}, passages, "When?", {1: 1, 2: 1}, evidence=evidence)
        assert [s["text"] for s in result["kept"]] == [first, moved, second]
        assert result["removed"]["fact"] == 3


def test_model_verdict_does_not_settle_a_disputed_date():
    from kos_search.claim_evidence import qualify_dates
    from kos_search.graph import GraphOutcome

    words = "Ника подготовит смету до 16 июля."
    other = "Вика подаст заявку до 16 июля."
    ev = {"start": 0, "end": 60, "wording": words}
    graph = GraphOutcome(facts=[
        {"n": 1, "passage": 1, "verified": True, "evidence": ev},
        {"n": 2, "passage": 1, "verified": True, "evidence": {"start": 61, "end": 121, "wording": other}}],
        review=[{"reason": "date_conflict", "passage": 1, "alternatives": ["16 июля", "18 июля"], "evidence": ev}])
    statements = [{"text": text, "check": "supported", "cites": [n], "facts": facts}
                  for text, n, facts in [(words, 1, [1]), (words.replace("16", "18"), 1, []),
                                         ("Ника подготовит смету.", 1, [1]), (other, 1, [2]),
                                         (words, 2, []), ("Подготовит 116 июля.", 1, [])]]
    qualify_dates(statements, graph)
    assert statements[0]["text"] == words and statements[0]["facts"] == [1]
    for s in statements[:2]:
        assert s["check"] == "unresolved"
        assert s["qualifier"] == {"reason": "date_conflict", "alternatives": ["16 июля", "18 июля"], "passages": [1]}
    assert all(s["check"] == "supported" and "qualifier" not in s for s in statements[2:])
