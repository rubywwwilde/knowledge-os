"""SPEC-074 Amendments 1 and 2: which types a backfill treats as unread, the link classes it shows and writes for them, the `draft`
row it converts, and the release a run belongs to (AC-11, AC-12, AC-17)."""

import json

import pytest

from kos_graph import log, registry
from kos_graph.extraction import persist
from kos_graph.inbox import backfill as bf, fill as fill_mod
from kos_graph.store import Store

from test_registry_compose import CONCEPT, code_widens, make_release

CID = "sha256:" + "a" * 64
NOTE = "sha256:" + "b" * 64
CITES = ("link_class", "cites", {"key": "cites", "name": "Cites", "subject_types": ["concept"], "object_types": ["concept"],
                                 "single_valued": False, "aliases": [], "definition": "One idea cites another."}, "3")
DEVELOPED = ("link_class", "developed_by", {"key": "developed_by", "name": "Developed by", "subject_types": ["concept"],
                                             "object_types": ["person"], "single_valued": False, "aliases": [],
                                             "definition": "Who developed it."}, "2")
PLACE = ("object_type", "place", {"key": "place", "name": "Place", "parent": "thing", "aliases": [], "definition": "A location."}, "4")


@pytest.fixture(autouse=True)
def _log():
    log.setup("00000000-0000-7000-8000-000000000003", 4, "test")


@pytest.fixture
def store(tmp_path):
    s = Store.open(tmp_path / "s")
    with s.tx():                                   # a note read at 0.1, before any release
        persist.start_run(s, run="r1", run_id="x", trigger="cli", content_id=CID, note_content_id=NOTE, epoch=1,
                          extractor_version="3.1", prompt_digest="d", registry_version="0.1", model="m", injected=False,
                          mode="staged", registry_release=0)
        persist.finish_run(s, "r1", "done", None, {})
        persist.put_draft(s, {"run": "r1", "extractor_version": "3.1", "draft_version": 3, "registry_version": "0.1",
                              "prompt_digest": "d", "source": {"content_id": CID, "note_content_id": NOTE, "epoch": 1,
                                                               "eligible_sha256": "e"},
                              "reference": {}, "given": {"labels": {}}, "items": []}, "complete")
    yield s
    s.close()


def cover(store, type_key, how, release=1):
    with store.tx():
        store.conn.execute("INSERT INTO reg_coverage (content_id, note_content_id, type_key, how, run, release) VALUES (?,?,?,?,?,?)",
                           (CID, NOTE, type_key, how, "fill-run", release))


def plan(store):
    reg = registry.compose_for_store(store).registry
    items = bf.plan_backfill(store, reg)
    return reg, items


def test_a_type_born_in_the_runs_release_with_only_a_draft_row_is_unread_and_brings_its_classes_in(store):
    make_release(store, 1, [CONCEPT, DEVELOPED, CITES, *code_widens("concept")])
    cover(store, "concept", "draft")
    cover(store, "developed_by", "draft")                      # the fill covered both; `cites` has no instance: it is missing
    reg, [item] = plan(store)
    assert item.missing_objects == [] and item.missing_links == ["cites"] and item.release == 1
    assert item.unread_objects == frozenset({"concept"})
    assert bf.shown_classes(reg, item) == ["developed_by", "cites"]           # every missing class and every class touching unread Concept


def test_the_run_converts_the_draft_row_of_each_unread_type_whose_classes_it_showed(store):
    make_release(store, 1, [CONCEPT, DEVELOPED, CITES, *code_widens("concept")])
    cover(store, "concept", "draft")
    cover(store, "developed_by", "draft")
    reg, [item] = plan(store)
    shown = bf.shown_classes(reg, item)
    fill_mod.record_coverage(store, CID, NOTE, item.types(), "backfill", "bf-run", reg.release_count)
    bf._convert_draft_rows(store, item, shown, reg, "bf-run")
    rows = {r["type_key"]: r for r in store.q("SELECT * FROM reg_coverage")}
    assert (rows["concept"]["how"], rows["concept"]["run"], rows["concept"]["release"]) == ("backfill", "bf-run", 1)
    assert (rows["cites"]["how"], rows["developed_by"]["how"]) == ("backfill", "draft")      # a link class is no object type: untouched
    assert bf.plan_backfill(store, reg) == []                                              # nothing is missing now


def test_an_unread_type_that_no_shown_class_touches_stays_unread(store):
    make_release(store, 1, [CONCEPT, PLACE, CITES, *code_widens("concept"), *code_widens("place")])
    cover(store, "concept", "draft")
    cover(store, "place", "draft")                             # Place has no class of its own
    reg, [item] = plan(store)
    assert item.unread_objects == frozenset({"concept", "place"}) and item.missing_links == ["cites"]
    shown = bf.shown_classes(reg, item)
    assert shown == ["cites"]
    bf._convert_draft_rows(store, item, shown, reg, "bf-run")
    assert {r["type_key"]: r["how"] for r in store.q("SELECT type_key, how FROM reg_coverage")} == {"concept": "backfill", "place": "draft"}


def test_a_type_of_an_earlier_release_is_never_unread_again(store):
    make_release(store, 1, [CONCEPT, DEVELOPED, *code_widens("concept")])
    make_release(store, 2, [PLACE, *code_widens("place")])
    cover(store, "concept", "draft")                           # release 1's types were covered by the draft alone, never backfilled
    cover(store, "developed_by", "draft")
    reg, [item] = plan(store)
    assert item.missing_objects == ["place"] and item.release == 2
    assert item.unread_objects == frozenset({"place"})
    assert bf.shown_classes(reg, item) == []                   # no class touches Place: the block names Place and no link class
    text = bf.new_types_text(reg, __import__("kos_graph.extraction.registry_view", fromlist=["ModelView"]).ModelView(reg), item, [])
    assert text.splitlines()[:3] == ["Object types:", "- Place: A location.", ""] and text.endswith("Link types:\n(none)")


def test_a_note_missing_types_of_both_releases_belongs_to_the_newer_and_shows_the_missing_classes_of_the_older(store):
    make_release(store, 1, [CONCEPT, DEVELOPED, CITES, *code_widens("concept")])
    make_release(store, 2, [PLACE, *code_widens("place")])
    cover(store, "concept", "draft")
    cover(store, "developed_by", "draft")
    reg, [item] = plan(store)
    assert item.release == 2 and item.missing_objects == ["place"] and item.missing_links == ["cites"]
    assert item.unread_objects == frozenset({"place"})        # Concept (release 1, draft only) is not unread for a release-2 run
    assert bf.shown_classes(reg, item) == ["cites"]            # `developed_by` is not shown: its Concept is no longer unread


def test_a_link_is_written_only_when_its_class_is_missing_or_an_endpoint_is_unread(store):
    make_release(store, 1, [CONCEPT, DEVELOPED, CITES, *code_widens("concept")])
    cover(store, "concept", "draft")
    cover(store, "developed_by", "draft")
    reg, [item] = plan(store)
    from kos_graph.extraction.draft import C_NOTE
    from kos_graph.inbox.memindex import MemIndex
    mem = MemIndex(store, reg)
    mem.add_object("concept", "Idea", "o-concept")
    mem.add_object("person", "Ann", "o-person")
    mem.add_object("organization", "Org", "o-org")
    labels = {"K-0001": "o-concept", "K-0002": "o-person", "K-0003": "o-org"}
    items = [{"kind": "link", "id": "a", "key": "b.a", "type": "developed_by", "from": "K-0001", "to": "K-0002"},   # Concept unread
             {"kind": "link", "id": "b", "key": "b.b", "type": "cites", "from": "K-0001", "to": "K-0001"},           # missing class
             {"kind": "link", "id": "c", "key": "b.c", "type": "member_of", "from": "K-0002", "to": "K-0003"}]       # old classes, old types
    dropped = {"type_not_new": 0, "link_type_not_shown": 0, "endpoint_unknown": 0}
    shown = bf.shown_classes(reg, item) + ["member_of"]
    counts = bf._check_links(items, item, reg, mem, labels, False, dropped)
    assert [i["range"] for i in items] == ["ok", "ok", "outside_backfill"] and counts["outside_backfill"] == 1
    assert shown                                               # (member_of shown here only to reach the write rule)
