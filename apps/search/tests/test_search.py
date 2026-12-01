"""Filters before ranking, the fusion steps, versions, holders, epochs (SPEC-063 AC-5, AC-6, AC-10..AC-13) without the model."""

from __future__ import annotations

import numpy as np
import pytest

from kos_search.cut import cut_note
from kos_search.embed import VectorEngine
from kos_search.rank import Malformed, search
from kos_search.store import Index
from support import FIXTURES, content_id, note_id, plain_note


@pytest.fixture
def index(tmp_path):
    opened = Index(tmp_path / "search").open()
    yield opened
    opened.close()


@pytest.fixture
def engine(index):
    return VectorEngine(index, None)


def put(index, name: str, raw: bytes, epoch: int = 1, files: list[str] | None = None) -> str:
    cid = content_id(name)
    index.replace_note(cid, note_id(raw), epoch, len(raw), cut_note(raw))
    if files is not None:
        index.put_holders([(cid, files)])
    return cid


def ask(index, engine, query, **body):
    return search(index, engine, {"query": query, "versions": "all", **body}, "00000000-0000-0000-0000-000000000000")


def test_a_filter_is_applied_before_the_engines_cut_their_lists_to_fifty(index, engine):
    for k in range(70):
        put(index, f"doc{k}", plain_note("docx", f"# Part\n\nThe quay lantern number {k} shines over the quay lantern."))
    pdf = put(index, "pdf", plain_note("text", "# Part\n\nOne quay lantern stands in the yard.", doc_type="report"))
    unfiltered = ask(index, engine, "quay lantern", limit=50)
    assert len(unfiltered["notes"]) == 50   # the unfiltered answer is full of other notes
    answer = ask(index, engine, "quay lantern", filters={"kinds": ["text"]})
    assert [n["contentId"] for n in answer["notes"]] == [pdf]
    answer = ask(index, engine, "quay lantern", filters={"doc_types": ["report"], "kinds": ["text"]})
    assert [n["contentId"] for n in answer["notes"]] == [pdf]
    assert ask(index, engine, "quay lantern", filters={"kinds": ["epub"]})["notes"] == []


def test_header_list_filters_match_after_casefolding_and_collapsing_whitespace(index, engine):
    a = put(index, "a", plain_note("text", "# P\n\nLantern oil stock.", people=["Ilse  Brandt"], tags=["Harbour Works"]))
    put(index, "b", plain_note("text", "# P\n\nLantern oil stock.", people=["Someone Else"]))
    got = ask(index, engine, "lantern oil", filters={"people": ["ilse brandt"]})
    assert [n["contentId"] for n in got["notes"]] == [a]
    got = ask(index, engine, "lantern oil", filters={"tags": ["HARBOUR works"], "people": ["Ilse Brandt"]})
    assert [n["contentId"] for n in got["notes"]] == [a]
    assert ask(index, engine, "lantern oil", filters={"places": ["nowhere"]})["notes"] == []


def test_versions_and_file_filters_use_the_holders_and_every_file_ever_named(index, engine):
    old = put(index, "old", plain_note("text", "# P\n\nThe old heron text."), files=["f1", "f2"])
    new = put(index, "new", plain_note("text", "# P\n\nThe new text."), files=[])
    index.put_holders([(old, ["f2"]), (new, ["f1"])])
    current = ask(index, engine, "old heron", versions="current")
    assert [(n["contentId"], n["fileIds"], n["current"]) for n in current["notes"]] == [(old, ["f2"], True)]
    index.put_holders([(old, [])])
    assert ask(index, engine, "old heron", versions="current")["notes"] == []
    everything = ask(index, engine, "old heron", versions="all")
    assert [(n["contentId"], n["fileIds"], n["current"]) for n in everything["notes"]] == [(old, [], False)]
    by_file = ask(index, engine, "text", versions="all", filters={"file_ids": ["f1"]})
    assert {n["contentId"] for n in by_file["notes"]} == {old, new}
    by_file = ask(index, engine, "text", versions="current", filters={"file_ids": ["f1"]})
    assert {n["contentId"] for n in by_file["notes"]} == {new}


def test_holders_sent_before_the_note_arrives_are_kept(index, engine):
    cid = content_id("early")
    index.put_holders([(cid, ["file-a"])])
    raw = plain_note("text", "# P\n\nThe early heron.")
    index.replace_note(cid, note_id(raw), 1, len(raw), cut_note(raw))
    assert ask(index, engine, "early heron", versions="current")["notes"][0]["fileIds"] == ["file-a"]
    index.remove_note(cid)
    assert index.reader().execute("SELECT file_id FROM holders WHERE content_id = ?", (cid,)).fetchall()[0][0] == "file-a"


def test_a_guide_row_hit_returns_the_unit_it_cites_and_a_note_with_many_cards_gains_nothing(index, engine):
    raw = (FIXTURES / "text_v4" / "facts.md").read_bytes()
    cid = put(index, "facts", raw)
    got = ask(index, engine, "A fictional agreement", units_per_note=10)
    note = got["notes"][0]
    assert note["contentId"] == cid
    vias = {v for unit in note["units"] for v in unit["via"]}
    assert "brief" in vias or "note" in vias
    cards = index.reader().execute("SELECT card_id, unit_id FROM cards WHERE content_id = ? AND type = 'brief'", (cid,)).fetchall()
    cited = {row[1] for row in cards}
    assert cited & {unit["unitId"] for unit in note["units"]}
    assert note["score"] == max(unit["score"] for unit in note["units"]) and note["score"] <= 2.0 + 1e-9


def test_the_note_card_counts_for_one_unit_only(index, engine):
    body = "# One\n\nFirst paragraph about nothing.\n\n# Two\n\nSecond paragraph about nothing.\n\n# Three\n\nThird.\n"
    cid = put(index, "n", plain_note("text", body, topic="Floating docks", tags=["pontoon"]))
    got = ask(index, engine, "pontoon", units_per_note=10)
    units = got["notes"][0]["units"]
    assert [u["unitId"] for u in units if "note" in u["via"]] == ["h1"]   # no unit holds the word: the note's first unit
    assert len(units) == 1 and units[0]["matched"] == ["words", "exact"]
    body2 = "# One\n\nFirst.\n\n# Two\n\nThe pontoon is in the second part and the pontoon floats.\n"
    put(index, "n2", plain_note("text", body2, topic="Floating docks", tags=["pontoon"]))
    units = next(n for n in ask(index, engine, "pontoon", units_per_note=10)["notes"] if n["contentId"] != cid)["units"]
    assert [u["unitId"] for u in units if "note" in u["via"]] == ["h2"]   # the unit that already scores best


def test_a_note_ranks_by_its_best_unit_and_units_follow_in_score_order(index, engine):
    put(index, "m", plain_note("text", "# A\n\nlantern\n\n# B\n\nlantern lantern lantern harbour\n\n# C\n\nunrelated"))
    unit_scores = [u["score"] for u in ask(index, engine, "lantern harbour", units_per_note=3)["notes"][0]["units"]]
    assert unit_scores == sorted(unit_scores, reverse=True)


def test_a_vector_hit_is_fused_with_weight_two_and_the_engine_is_named(index, engine):
    cid = put(index, "v", plain_note("text", "# A\n\nAlpha text.\n\n# B\n\nBeta text."))
    engine.state, engine.dims = "ready", 4
    docs = {row["ref"]: row["doc"] for row in index.w.execute("SELECT doc, ref FROM docs WHERE kind = 'unit'")}
    vectors = {docs["h1"]: [1, 0, 0, 0], docs["h2"]: [0.6, 0.8, 0, 0]}
    index.store_vectors([(doc, np.asarray(v, dtype=np.float32).tobytes()) for doc, v in vectors.items()])
    engine.embed_query = lambda text: np.asarray([1, 0, 0, 0], dtype=np.float32)
    got = search(index, engine, {"query": "zzqx", "versions": "all", "units_per_note": 5}, "00000000-0000-0000-0000-000000000000")
    assert got["engines"]["vectors"] == "used"
    units = got["notes"][0]["units"]
    assert [u["unitId"] for u in units] == ["h1", "h2"] and units[0]["matched"] == ["vector"]
    assert units[0]["score"] == 2.0 and units[1]["score"] == 0.0
    assert cid == got["notes"][0]["contentId"]


def test_an_engine_that_cannot_take_part_is_named(index, engine):
    put(index, "x", plain_note("text", "# A\n\nplain words here."))
    got = ask(index, engine, "the of and")
    assert got["engines"] == {"words": "used", "exact": "no_terms", "vectors": "not_configured", "reranker": "not_needed"}
    assert ask(index, engine, "???")["engines"]["words"] == "no_terms"


def test_a_note_replaced_has_only_the_new_units_and_an_epoch_change_keeps_the_rows(index, engine):
    first = plain_note("text", "# A\n\nThe first heron text.")
    cid = put(index, "r", first)
    before = [tuple(r) for r in index.reader().execute("SELECT unit_id, note_start, note_end, text FROM units").fetchall()]
    index.set_epoch(cid, 9)
    assert [tuple(r) for r in index.reader().execute("SELECT unit_id, note_start, note_end, text FROM units").fetchall()] == before
    assert index.note_row(cid)["epoch"] == 9
    second = plain_note("text", "# A\n\nThe second kestrel text.\n\n# B\n\nMore.")
    assert index.replace_note(cid, note_id(second), 10, len(second), cut_note(second)) is True
    assert not any("first heron" in u["text"] for n in ask(index, engine, "first heron")["notes"] for u in n["units"])
    assert ask(index, engine, "kestrel")["notes"][0]["note"]["epoch"] == 10
    assert index.reader().execute("SELECT count(*) FROM units WHERE content_id = ?", (cid,)).fetchone()[0] == index.note_row(cid)["units"] == 2


def test_the_request_shape_is_checked_again(index, engine):
    for bad in ({}, {"query": ""}, {"query": "x", "limit": 0}, {"query": "x", "limit": 51}, {"query": "x", "units_per_note": 11},
                {"query": "x", "versions": "some"}, {"query": "x", "extra": 1}, {"query": "x", "filters": {"nope": ["a"]}},
                {"query": "x", "filters": {"kinds": []}}, {"query": "x" * 1001}):
        with pytest.raises(Malformed):
            search(index, engine, bad, "00000000-0000-0000-0000-000000000000")


def test_ties_are_ordered_the_same_after_the_notes_arrive_in_another_order(tmp_path):
    """AC-7: equal scores are broken by the documents' own names, never by row numbers, which a rebuild changes."""
    notes = {f"twin{k}": plain_note("text", f"# Part\n\nThe ferry lantern {'x' * k} glows.") for k in range(12)}
    notes.update({f"same{k}": plain_note("text", "# Part\n\nThe ferry lantern glows.", topic=f"t{k}") for k in range(12)})
    answers = []
    for order, name in ((sorted(notes), "a"), (sorted(notes, reverse=True), "b")):
        built = Index(tmp_path / name).open()
        vectors = VectorEngine(built, None)
        for key in order:
            put(built, key, notes[key])
        vectors.state, vectors.dims = "ready", 2
        docs = [row[0] for row in built.w.execute("SELECT doc FROM docs")]
        built.store_vectors([(doc, np.asarray([1, 0], dtype=np.float32).tobytes()) for doc in docs])   # all tied
        vectors.embed_query = lambda text: np.asarray([1, 0], dtype=np.float32)
        got = search(built, vectors, {"query": "ferry lantern", "versions": "all", "limit": 50, "units_per_note": 3},
                     "00000000-0000-0000-0000-000000000000")
        answers.append([(n["contentId"], [(u["unitId"], u["score"]) for u in n["units"]]) for n in got["notes"]])
        built.close()
    assert answers[0] == answers[1]


def test_the_filler_lets_a_waiting_query_go_first_and_sizes_its_batches(index):
    import threading
    import time
    from kos_search import embed
    vectors = VectorEngine(index, None)
    # The first batch is one document; then a batch holds as many characters as fit about BATCH_SECONDS.
    pending = [(k, "x" * 1000) for k in range(8)]
    assert len(vectors._sized(pending)) == 1
    vectors._learn([(0, "x" * 1000)], embed.BATCH_SECONDS / 2)       # 1,000 characters took half the budget
    assert len(vectors._sized(pending)) == 2
    assert len(vectors._sized([(0, "x" * 50_000)])) == 1                # a long one still goes alone
    assert len(vectors._sized([(k, "x" * 10) for k in range(8)])) == 8
    # While a query waits for the model, the filler does not take it.
    order = []
    vectors.model = type("Model", (), {"encode": lambda self, texts, **_: [[1.0, 0.0] for _ in texts]})()
    vectors.model_lock.acquire()          # a batch in progress
    query = threading.Thread(target=lambda: (vectors.embed_query("q"), order.append("query")))
    query.start()
    while vectors.queries_waiting == 0:
        time.sleep(0.001)
    filler = threading.Thread(target=lambda: (vectors._yield_to_queries(), vectors.model_lock.acquire(), order.append("fill"),
                                              vectors.model_lock.release()))
    filler.start()
    time.sleep(0.05)
    vectors.model_lock.release()          # the batch ends
    query.join(2)
    filler.join(2)
    assert order == ["query", "fill"]
