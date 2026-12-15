"""SPEC-104 B2, option (b): Publication takes over objects of exactly the types it narrows, Work among them (AC-13, AC-16 for option (b),
AC-17). Checking runs (`types apply --answer-dir`) with injected answers on invented data and a stub Lake that answers `set_type` as the app's
tool, plus unit tests of the registry, the ledger and the backfill's known block. No model is called."""

import json
from pathlib import Path

import pytest

from extraction_support import link, obj
from staged_support import links, roots
from test_amendment6_retype import PACK, apply, backfill, labels, lake_types, preview, set_type_writes
from test_extraction_cli import CID, URL, NoteLake, process, run
from test_types_backfill import BY, rows

from kos_graph import retype
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.matching import Decision
from kos_graph.inbox import backfill as backfill_mod
from kos_graph.registry import compose_for_store
from kos_graph.store import Store

TITLE, QUAY, AUTHOR, MAKER, LEDGER = "Harbour Works Agreement", "Quay Notes", "Wen Okafor", "Kestrel Shelving Ltd", "ledger"
QUAY_Q = "The harbour keeps quay 1 open for visiting boats."
ANSWER_Q = "The Supplier should answer within 15 days of receiving it."
MADE_Q = "This agreement is made on 14 January 2027 between Kestrel Shelving Ltd"
TODAY = "2027-02-01"


@pytest.fixture(autouse=True)
def checking(monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")


def stand(tmp_path, capsys, pack=PACK, book_type="work", extra=(), name="s"):
    """The module's invented note, run once before the release: two books typed `book_type`, a person, an organization, a Product decoy
    and the `extra` objects; then the pack at `pack` added and its eight entries accepted."""
    lake, data, tmp = NoteLake(), str(tmp_path / name), tmp_path / name
    tmp.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    (tmp / "r.json").write_text(roots(obj("o1", book_type, TITLE, TITLE), obj("o2", book_type, QUAY, QUAY_Q),
                                      obj("o3", "person", AUTHOR, f"By {AUTHOR}"), obj("o4", "organization", MAKER, MADE_Q),
                                      obj("o5", "product", LEDGER, "read-only access to the ledger"), *extra))
    (tmp / "l.json").write_text(links())
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                             "--answer-file", f"links:{tmp}/l.json", "--today", TODAY)
    assert code == 0, (out, err[-2000:])
    code, out, _ = run(["inbox", "add", "--data", data, "--from", str(pack), *BY], lake, capsys)
    assert code == 0, out
    for n in range(1, 9):
        assert run(["inbox", "accept", "--data", data, "--entry", f"P-000{n}", *BY], lake, capsys)[0] == 0
    return lake, data, tmp


def type_of(data, name):
    return rows(data, "SELECT type_key FROM idx_objects WHERE name=?", (name,))[0]["type_key"]


def registry_of(data):
    store = Store.open(data, write=False)
    try:
        return compose_for_store(store, [], False, writing=False).registry
    finally:
        store.close()


def old_pack(tmp_path):
    """The pack as it was released before this task: Publication `narrows = ["product"]`."""
    text = PACK.read_text()
    assert 'narrows = ["product", "work"]' in text
    path = tmp_path / "old-pack.toml"
    path.write_text(text.replace('narrows = ["product", "work"]', 'narrows = ["product"]'))
    return path


# ---- the registry, the ledger and settle (AC-13)
def test_the_pack_gives_publication_both_narrowings_and_concept_product_alone():
    text = PACK.read_text()
    assert 'key = "publication"\nnarrows = ["product", "work"]' in text and 'key = "concept"\nnarrows = ["product"]' in text


def test_narrowing_is_exact_work_is_narrowed_and_its_subtypes_are_not(tmp_path, capsys):
    lake, data, _ = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    reg = registry_of(data)
    assert reg.narrows("publication") == ["product", "work"] and reg.narrows("concept") == ["product"]
    assert reg.narrowing_pair("publication", "work") and reg.narrowing_pair("publication", "product")
    for sub in ("task", "project", "meeting", "system_work"):
        assert sub in reg.object_types and not reg.narrowing_pair("publication", sub), sub
    assert not reg.narrowing_pair("concept", "work") and reg.narrowing_pair("concept", "product")
    assert not reg.narrowing_pair("publication", "person") and not reg.narrowing_pair("publication", "publication")
    assert not reg.match_compatible("publication", "task") and not reg.match_compatible("publication", "meeting")
    assert reg.match_compatible("publication", "work") and reg.match_compatible("publication", "product")
    assert not reg.match_compatible("publication", "work", None, retypable=False)


def test_the_former_type_joins_by_equality_only(tmp_path, capsys):
    lake, data, _ = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    reg = registry_of(data)
    ledger = ("work", "publication", False)               # a book that was a bare Work, retyped
    assert reg.match_compatible("work", "publication", ledger) and reg.match_compatible("publication", "publication", ledger)
    assert not reg.match_compatible("task", "publication", ledger)
    assert not reg.match_compatible("project", "publication", ledger) and not reg.match_compatible("meeting", "publication", ledger)
    assert not reg.match_compatible("product", "publication", ledger)
    assert reg.match_compatible("product", "publication", ("product", "publication", False))     # Product, which has no subtype: as before
    assert not reg.match_compatible("work", "publication", ("product", "publication", False))


def test_settle_retypes_work_not_a_subtype_and_a_work_item_joins_the_retyped_book(tmp_path, capsys):
    lake, data, _ = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    reg = registry_of(data)

    def settled(item_type, known_type, st=None):
        return retype.settle(Decision("x", "enriched", "rule", "o"), reg, item_type, known_type, st, False)
    d = settled("publication", "work")
    assert (d.decision, d.retyped_from) == ("retyped", "work")
    for sub in ("task", "project", "meeting", "system_work"):
        assert settled("publication", sub).decision == "enriched", sub
    assert settled("publication", "product").retyped_from == "product"
    assert settled("work", "publication", ("work", "publication", False)).decision == "enriched"       # a Work item joins, type stays
    assert settled("task", "publication", ("work", "publication", False)).decision == "enriched"       # settle leaves a joined decision as it is
    assert not reg.match_compatible("task", "publication", ("work", "publication", False))             # ... and matching never joins it


# ---- the preview (AC-13)
def test_the_retype_pool_counts_work_and_product_objects_only(tmp_path, capsys):
    extra = (obj("o6", "task", "Supplier answer", ANSWER_Q), obj("o7", "project", "Shelving works", MAKER))
    lake, data, _ = stand(tmp_path, capsys, extra=extra)
    kinds = {r["name"]: r["type_key"] for r in rows(data, "SELECT name, type_key FROM idx_objects")}
    assert kinds[TITLE] == kinds[QUAY] == "work" and kinds[LEDGER] == "product"
    subtypes = [n for n in ("Supplier answer", "Shelving works") if kinds.get(n) in ("task", "project", "meeting")]
    assert subtypes, kinds                                  # the stand holds at least one subtype of Work the pool must not count
    p = preview(lake, data, capsys)
    assert p["narrows"] == 3 and p["retype_pool"] == 3     # the two books (Work) and the Product; no Task or Project
    assert {e["key"]: e.get("narrows") for e in p["release"]["entries"] if e["kind"] == "object_type"} == {
        "concept": ["product"], "publication": ["product", "work"]}


# ---- the backfill (AC-13)
def test_a_publication_item_retypes_a_known_work_and_is_a_type_conflict_against_a_known_task(tmp_path, capsys, monkeypatch):
    extra = (obj("o6", "task", "Supplier answer", ANSWER_Q), obj("o7", "project", "Shelving works", MAKER))
    lake, data, tmp = stand(tmp_path, capsys, extra=extra)
    kinds = {r["name"]: r["type_key"] for r in rows(data, "SELECT name, type_key FROM idx_objects")}
    sub = next(n for n in ("Supplier answer", "Shelving works") if kinds.get(n) in ("task", "project", "meeting"))
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    by_name = {r.split("\t")[2]: r for r in known[1:]}
    assert by_name[TITLE].endswith("may be: Publication") and "may be" not in by_name[sub] and "may be" not in by_name[AUTHOR]
    assert by_name[LEDGER].endswith("may be: Concept, Publication")
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        obj("b2", "publication", sub, ANSWER_Q, match=names[sub]),
                        link("s1", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("s2", "published_by", "b1", names[MAKER], MADE_Q))                  # B9.1: a Publication needs an author and a publisher
    assert "type_conflict=1" in err and type_of(data, TITLE) == "publication" and type_of(data, sub) == kinds[sub]
    assert err.count("OBJECT_RETYPED") == 1 and len(set_type_writes(lake)) == 1 and len(rows(data, "SELECT * FROM asrt_retypes")) == 1


def test_a_work_item_joins_the_retyped_book_and_a_task_item_does_not(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
             link("s1", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("s2", "published_by", "b1", names[MAKER], MADE_Q))       # B9.1: author and publisher
    assert type_of(data, TITLE) == "publication"
    store = Store.open(data)
    try:
        index = ObjectIndex(store)
        reg = compose_for_store(store, [], False, writing=False).registry
        oid = rows(data, "SELECT object_id FROM idx_objects WHERE name=?", (TITLE,))[0]["object_id"]
        retype.reconcile_index(store)
        assert index.joins(reg, oid, "work") and index.joins(reg, oid, "publication")
        assert not index.joins(reg, oid, "task") and not index.joins(reg, oid, "project") and not index.joins(reg, oid, "meeting")
    finally:
        store.close()


def test_the_known_block_offers_a_bare_work_only_when_the_note_names_it(tmp_path, capsys, monkeypatch):
    lake, data, _ = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    store = Store.open(data)
    index = ObjectIndex(store)
    with store.tx():
        for n in range(80):
            index.add_object("work", f"Work Known {n:02d}", [], run=None)
        for n in range(10):
            index.add_object("person", f"Person Known {n:02d}", [], run=None)
        index.add_object("work", "Salt Road Almanac", [], run=None)
        index.add_object("product", "Unnamed Product", [], run=None)
    reg = compose_for_store(store, [], False, writing=False).registry
    item = backfill_mod.BackfillItem(content_id=CID, note_content_id="n", epoch=1, run="none", draft={"items": []}, registry_version="0",
                                     sort=(), missing_objects=["publication"])
    monkeypatch.setattr(backfill_mod, "note_objects", lambda store_, item_: [])
    index = ObjectIndex(store)
    lines, label_map, cut = backfill_mod.known_block(store, index, reg, item, "The Salt Road Almanac was bought on a quiet day.", None,
                                                     shown=("authored_by",))
    store.close()
    text = "\n".join(lines)
    assert "Work Known" not in text and "Unnamed Product" not in text                 # nothing is offered that the note does not name
    persons = [line for line in lines if "| person |" in line]
    assert len(persons) == 1 + 1 + 10                                                    # the owner, the stand's person, and every person the class needs
    almanac = next(line for line in lines if "Salt Road Almanac" in line)
    assert almanac.endswith(" | may be: Publication") and cut == 0
    assert not any(" | task |" in line and "may be" in line for line in lines)


# ---- the acceptance's order (AC-16, option b)
def test_the_acceptance_order_both_books_become_publications_and_their_links_are_claimed(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)               # phase 1: both books are bare Work, Quiet Ledger's analogue a Product
    assert type_of(data, TITLE) == type_of(data, QUAY) == "work" and type_of(data, LEDGER) == "product"
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(
        lake, data, tmp, capsys,
        obj("b1", "publication", TITLE, TITLE, match=names[TITLE]), obj("b2", "publication", QUAY, QUAY_Q, match=names[QUAY]),
        obj("b3", "person", AUTHOR, f"By {AUTHOR}", match=names[AUTHOR]),                 # a person item that names the known person
        link("l1", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"),                  # to a person by label
        link("l2", "authored_by", "b2", "b3", f"By {AUTHOR}"),                           # through a person item with a label (B3)
        link("l3", "published_by", "b1", names[MAKER], MADE_Q),
        link("l4", "cites", "b2", "b1", QUAY_Q))
    assert "type_conflict=0" in err and err.count("OBJECT_RETYPED") == 2
    assert type_of(data, TITLE) == type_of(data, QUAY) == "publication" and type_of(data, LEDGER) == "product"
    assert sorted(lake_types(lake, rows(data, "SELECT lake_id FROM idx_objects WHERE name=?", (n,))[0]["lake_id"])[0] for n in (TITLE, QUAY)) == [
        "Publication", "Publication"]
    claimed = {r["relation_key"]: r["n"] for r in rows(
        data, "SELECT relation_key, COUNT(*) AS n FROM asrt_assertions WHERE status='current' AND relation_key IN "
              "('authored_by','published_by','cites') GROUP BY relation_key")}
    assert claimed == {"authored_by": 2, "published_by": 1, "cites": 1}
    assert len(rows(data, "SELECT * FROM asrt_retypes")) == 2 and len(set_type_writes(lake)) == 2     # the Product decoy is not retyped
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE name=?", (TITLE,))[0]["n"] == 1


def test_a_book_phase_one_made_a_product_is_retyped_as_before(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys, book_type="product")
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        link("s1", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("s2", "published_by", "b1", names[MAKER], MADE_Q))       # B9.1: author and publisher
    assert "type_conflict=0" in err and type_of(data, TITLE) == "publication"


# ---- a workspace where Publication is already released (AC-17)
def test_a_release_that_narrows_product_alone_leaves_a_work_book_alone(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys, pack=old_pack(tmp_path))
    p = preview(lake, data, capsys)
    assert p["narrows"] == 2 and p["retype_pool"] == 1                                    # the Product decoy only: no Work object counts
    entries_before = rows(data, "SELECT COUNT(*) AS n FROM inbox_entries")[0]["n"]
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    books = [r for r in known[1:] if r.split("\t")[2] in (TITLE, QUAY)]
    assert len(books) == 2 and not any("may be" in r for r in books)                      # no mark on a Work
    types_before = rows(data, "SELECT name, type_key FROM idx_objects ORDER BY name")
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]))
    assert "type_conflict=1" in err and "OBJECT_RETYPED" not in err
    assert [dict(r) for r in rows(data, "SELECT name, type_key FROM idx_objects ORDER BY name")] == [dict(r) for r in types_before]
    assert not set_type_writes(lake) and not rows(data, "SELECT * FROM asrt_retypes")
    assert rows(data, "SELECT COUNT(*) AS n FROM inbox_entries")[0]["n"] == entries_before     # no inbox entry is made
    reg = registry_of(data)
    assert reg.narrows("publication") == ["product"] and not reg.narrowing_pair("publication", "work")
    assert not reg.match_compatible("publication", "work")
