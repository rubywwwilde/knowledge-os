"""SPEC-094: a content in the trash is searched under neither value of `versions`, its mark rides the holders, an index made
before the mark opens as it is, and the answer does not reuse a cached search that holds such a content."""

from __future__ import annotations

import sqlite3

import pytest

from kos_search.cut import cut_note
from kos_search.embed import VectorEngine
from kos_search.rank import search
from kos_search.store import Index
from support import content_id, note_id, plain_note
from test_answer import GOOD, OP, fake_search, rig, unit  # noqa: F401  (rig is a fixture)


@pytest.fixture
def index(tmp_path):
    opened = Index(tmp_path / "search").open()
    yield opened
    opened.close()


def put(index, name: str, text: str) -> str:
    raw = plain_note("text", f"# P\n\n{text}")
    cid = content_id(name)
    index.replace_note(cid, note_id(raw), 1, len(raw), cut_note(raw))
    return cid


def ask(index, query, **body):
    return search(index, VectorEngine(index, None), {"query": query, **body}, "00000000-0000-0000-0000-000000000000")


def found(index, query, **body) -> set[str]:
    return {n["contentId"] for n in ask(index, query, **body)["notes"]}


def test_a_content_marked_in_the_trash_is_left_out_under_both_versions_and_every_filter(index):
    x = put(index, "x", "The zorble lantern marker stands alone.")
    y = put(index, "y", "The zorble lantern shared marker stands twice.")
    old = put(index, "old", "The zorble lantern earlier version marker.")
    index.put_holders([(x, ["A"], True), (y, ["B1", "B2"], False), (old, [])])
    for versions in ("current", "all"):
        assert x not in found(index, "zorble lantern", versions=versions)
        assert x not in found(index, "zorble lantern", versions=versions, filters={"file_ids": ["A"]})
        assert x not in found(index, "zorble lantern", versions=versions, filters={"content_ids": [x]})
        assert y in found(index, "zorble lantern", versions=versions, filters={"file_ids": ["B2"]})
    # An earlier version (no holders, no mark) is found under `all` only, as before.
    assert old in found(index, "zorble lantern", versions="all")
    assert old not in found(index, "zorble lantern", versions="current")
    # The mark is cleared by a send without it: nothing was indexed again.
    index.put_holders([(x, ["A"])])
    assert x in found(index, "zorble lantern", versions="current")
    assert index.reader().execute("SELECT count(*) FROM in_trash").fetchone()[0] == 0


def test_a_content_in_the_trash_with_no_open_holder_stays_marked_and_a_restore_brings_it_back(index):
    x = put(index, "x", "The zorble lantern marker stands alone.")
    index.put_holders([(x, [], True)])
    assert found(index, "zorble lantern", versions="all") == set()
    index.put_holders([(x, ["A"], False)])
    assert found(index, "zorble lantern", versions="current") == {x}


def test_an_index_made_before_the_mark_opens_with_its_notes_and_no_rebuild(tmp_path):
    first = Index(tmp_path / "search").open()
    x = put(first, "x", "The zorble lantern marker stands alone.")
    first.put_holders([(x, ["A"])])
    first.close()
    with sqlite3.connect(tmp_path / "search" / "index.sqlite3") as db:
        db.execute("DROP TABLE in_trash")
    again = Index(tmp_path / "search").open()
    try:
        assert again.action == "opened" and again.reason is None
        assert found(again, "zorble lantern", versions="current") == {x}
        assert again.reader().execute("SELECT count(*) FROM notes").fetchone()[0] == 1
        again.put_holders([(x, ["A"], True)])
    finally:
        again.close()


def test_the_marks_survive_an_emptied_index(index):
    x = put(index, "x", "The zorble lantern marker stands alone.")
    index.put_holders([(x, ["A"], True)])
    index._empty()
    assert index.reader().execute("SELECT content_id FROM in_trash").fetchall()[0][0] == x


def test_the_holders_route_takes_the_mark_as_a_boolean_and_nothing_else(child):
    instance = child()
    cid = content_id("holder")
    instance.put_note(cid, plain_note("text", "# Heron\n\nA grey zorble heron stands at the quay.\n"))
    call = lambda entry: instance.call("PUT", "/v1/holders", {"contents": [entry]})  # noqa: E731
    assert call({"content_id": cid, "file_ids": ["f"], "in_trash": True}) == (200, {"updated": 1})
    assert instance.search("grey zorble heron", versions="all")["notes"] == []
    assert call({"content_id": cid, "file_ids": ["f"]}) == (200, {"updated": 1})
    assert [n["contentId"] for n in instance.search("grey zorble heron", versions="current")["notes"]] == [cid]
    assert call({"content_id": cid, "file_ids": ["f"], "in_trash": "yes"})[0] == 400
    assert call({"content_id": cid, "file_ids": ["f"], "other": 1})[0] == 400
    assert call({"content_id": cid, "in_trash": True})[0] == 400
    instance.stop()


def test_a_cached_search_holding_a_content_now_in_the_trash_is_not_reused(rig, index):  # noqa: F811
    made, _ = rig(lambda body: GOOD)
    request = {"query": "When does the pool open?", "limit": 20, "units_per_note": 3, "versions": "current", "filters": {}}
    cached = "11111111-1111-1111-1111-111111111111"
    body = {**request, "search_operation_id": cached}
    note = made.result["notes"][0]["contentId"]
    made.answerer.cache.put(cached, request, made.result)
    # Control: no note of the search is in the trash.
    got = made.answerer.answer(body, OP, made.search, index)
    assert got["searchReused"] is True and not made.searches
    index.put_holders([(note, [], True)])
    made.result = {**made.result, "notes": []}                    # the child's own search now leaves the note out
    got = made.answerer.answer(body, OP, made.search, index)
    assert got["searchReused"] is False and len(made.searches) == 1
    assert got["answer"]["passages"] == [] and got["answer"]["state"] == "no_passages"
