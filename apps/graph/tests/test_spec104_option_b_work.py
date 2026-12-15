"""SPEC-104 B11 and B12 under option (b): Publication narrows Work too, so a book typed a bare Work is retypable like a Product one is.
The fill's coverage of Publication must not hide a Work book from the backfill (B12), a hold of a Work book is a candidate (B11), and the fill lifts it.
Invented data only; no model call."""

import json

import pytest

from extraction_support import link, obj
from staged_support import links, proposal, roots
from test_amendment6_retype import AUTHOR, CID, ORG, PACK, TODAY, apply, labels, lake_id_of, lake_types, preview, rows, run, set_type_writes, type_of
from test_extraction_cli import NoteLake, URL, process
from test_spec104_publications_lift import (BY, GUIDE, ONE, OWNER, Q_GUIDE, Q_ONE, Q_THIRD, TWO, Q_TWO, coverage, held_lines, kinds, known_marks,
                                            put_answer)


@pytest.fixture(autouse=True)
def checking(monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")


def work_stand(tmp_path, capsys):
    """Two books typed a bare Work, a Task, an author, a publisher and a model proposal of Publication (the fill covers it); the pack accepted."""
    lake, data, tmp = NoteLake(), str(tmp_path / "w"), tmp_path / "w"
    tmp.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", OWNER, "--alias", "I"], lake, capsys)[0] == 0
    (tmp / "r.json").write_text(roots(
        obj("o4", "person", AUTHOR, f"By {AUTHOR}"), obj("o5", "organization", ORG, ORG), obj("o1", "work", ONE, Q_ONE),
        obj("o2", "work", TWO, Q_TWO), obj("o3", "task", GUIDE, Q_GUIDE),
        proposal("tp", "root", "Publication", "A book that exists.", Q_THIRD), obj("c1", "tp", "Third Notebook", Q_THIRD)))
    (tmp / "l.json").write_text(links())
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                             "--answer-file", f"links:{tmp}/l.json", "--today", TODAY)
    assert code == 0, (out, err[-2000:])
    code, out, err = run(["inbox", "add", "--data", data, "--from", str(PACK), *BY], lake, capsys)
    assert code == 0, out
    for e in sorted(json.loads(out.strip().splitlines()[-1])["added"], key=lambda e: e["place"]):
        assert run(["inbox", "accept", "--data", data, "--entry", e["entry"], *BY], lake, capsys)[0] == 0
    assert type_of(data, ONE) == type_of(data, TWO) == "work"
    return lake, data, tmp


def test_b12_a_fill_that_covered_publication_still_offers_the_backfill_a_work_book(tmp_path, capsys, monkeypatch):
    lake, data, tmp = work_stand(tmp_path, capsys)
    p = preview(lake, data, capsys)
    assert p["backfill"]["notes"] == 1 and "publication" in kinds(p), kinds(p)
    assert not [r for r in rows(data, "SELECT name FROM idx_objects WHERE type_key='product'")], "a Product would offer it, not the Work books"
    apply(lake, data, capsys, "--no-backfill")
    assert coverage(data)["publication"] == "draft"
    p = preview(lake, data, capsys)
    assert p["backfill"]["notes"] == 1 and "publication" in kinds(p)            # re-offered although covered: the Work books are retypable
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    marks = known_marks(known)
    assert marks[ONE] == marks[TWO] == "may be: Publication" and not marks.get(GUIDE)
    assert not marks.get(AUTHOR) and not marks.get(OWNER)


def test_b11_a_held_work_book_is_a_candidate_and_the_fill_retypes_it_once_a_link_supports_it(tmp_path, capsys, monkeypatch):
    lake, data, tmp = work_stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]),
                     link("b3", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"))         # an author alone: held (B9.1)
    out, err = apply(lake, data, capsys, "--answer-dir", str(ans))
    assert type_of(data, ONE) == "work" and not set_type_writes(lake) and len(held_lines(err)) == 1 and "OBJECT_RETYPED" not in err
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    held = [i for i in draft["items"] if i["kind"] == "object" and i.get("held_type")]
    assert len(held) == 1 and held[0]["held_type"] == "publication" and held[0]["held_as"] == "work"


def test_b11_a_work_book_with_an_author_and_a_publisher_is_retyped_by_the_backfill(tmp_path, capsys, monkeypatch):
    lake, data, tmp = work_stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]),
                     link("b3", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b5", "published_by", "b1", names[ORG], ORG))
    out, err = apply(lake, data, capsys, "--answer-dir", str(ans))
    assert type_of(data, ONE) == "publication" and lake_types(lake, lake_id_of(data, ONE)) == ["Publication"] and not held_lines(err)
    assert type_of(data, TWO) == "work"
