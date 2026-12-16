"""SPEC-104 B9.1 as amended (AC-40), the middle rule: a Publication is supported by a publisher alone, or by an author and a `cites` to or from
another supported publication. The judgement alone, the three routes (note run, backfill, fill) and a held `published_by` at the fill.
Invented data only."""

import json
from types import SimpleNamespace

import pytest

from extraction_support import link, obj
from test_amendment6_retype import AUTHOR, ORG, TITLE, apply, backfill, labels, lake_id_of, lake_types, rows, set_type_writes, stand, type_of
from test_spec104_publications_hold import Index, Reg, book, edge, finished, full_run, held_lines, judge, kept
from test_spec104_publications_lift import held_stand, hold_both

LAMPS = "Lamps on the Quay"


@pytest.fixture(autouse=True)
def checking(monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")


# ---- the judgement alone ----------------------------------------------------------------------------------------------------------


def test_40_a_publisher_alone_supports_a_new_book_and_a_retype():
    by, held, counts = judge(book("a"), edge("l1", "published_by", "a", "K-2"),
                             book("b", "retyped", object_id="prod"), edge("l2", "published_by", "b", "K-2"))
    assert kept(by, "a", "b") == [None, None] and not held and counts == {"publications_held": 0, "links_held": 0}
    assert by["a"]["type"] == "publication" and by["b"]["decision"] == "retyped"


def test_40_an_author_and_a_citation_of_a_book_a_publisher_alone_supports_are_both_supported_in_one_run():
    by, held, _ = judge(book("a"), book("b"), edge("l1", "authored_by", "a", "K-1"), edge("l2", "cites", "a", "b"),
                        edge("l3", "published_by", "b", "K-2"))
    assert kept(by, "a", "b") == [None, None] and not held
    by, held, _ = judge(book("a"), book("b"), edge("l1", "authored_by", "a", "K-1"), edge("l2", "cites", "b", "a"),      # `cites` to the item as well as from it
                        edge("l3", "published_by", "b", "K-2"))
    assert kept(by, "a", "b") == [None, None] and not held
    by, held, _ = judge(book("a"), book("b"), edge("l1", "authored_by", "a", "K-1"), edge("l2", "cites", "a", "b"))       # the cited book has no support: neither is
    assert kept(by, "a", "b") == ["unsupported"] * 2


def test_40_an_author_and_a_citation_of_an_existing_publication_is_still_supported():
    by, held, _ = judge(book("a"), edge("l1", "authored_by", "a", "K-1"), edge("l2", "cites", "a", "K-3"))
    assert kept(by, "a") == [None] and not held


def test_40_an_author_alone_and_a_citation_alone_stay_held_as_products_with_their_type_held():
    by, held, counts = judge(
        book("a"), edge("l1", "authored_by", "a", "K-1"),                         # "Oren plans a book", "The Salt Road Winters": an author alone
        book("b"), edge("l2", "cites", "b", "K-3"),                               # a citation of an existing Publication alone
        book("c"), book("d"), edge("l3", "cites", "c", "d"), edge("l4", "published_by", "d", "K-2"),   # a citation of a book a publisher supports, no author
        book("e", "retyped", object_id="prod"), edge("l5", "authored_by", "e", "K-1"))        # an author alone, a retype
    assert kept(by, "a", "b", "c", "e") == ["unsupported"] * 4 and kept(by, "d") == [None]
    assert [by[k]["type"] for k in "abc"] == ["product"] * 3 and by["e"]["decision"] == "enriched"
    assert counts["publications_held"] == 4 and (by["a"]["held_type"], by["a"]["held_as"]) == ("publication", "product")


def test_40_the_publishers_decoy_with_its_publisher_alone_or_with_an_author_passes_the_known_limit():
    by, held, _ = judge(book("lamps"), edge("l1", "published_by", "lamps", "K-2"))                         # Fennick House will publish the next book
    assert kept(by, "lamps") == [None] and not held
    by, held, _ = judge(book("lamps"), edge("l1", "published_by", "lamps", "K-2"), edge("l2", "authored_by", "lamps", "K-1"))      # and Ines Harrow wrote it
    assert kept(by, "lamps") == [None] and not held and by["lamps"]["type"] == "publication"


@pytest.mark.parametrize("who", ["K-0000", "C-NOTE", "M-REC"])
def test_40_the_owner_the_note_and_the_recording_do_not_count_as_an_author(who):
    by, held, _ = judge(book("a"), book("s"), edge("l1", "authored_by", "a", who), edge("l2", "cites", "a", "s"), edge("l3", "published_by", "s", "K-2"))
    assert kept(by, "a", "s") == ["unsupported", None]                         # `s` is supported by its publisher, `a` has no author that counts
    by, held, _ = judge(book("a"), edge("l1", "authored_by", "a", who), edge("l2", "cites", "a", "K-3"))
    assert kept(by, "a") == ["unsupported"]                                    # nor with a citation of an existing Publication
    by, held, _ = judge(book("a"), book("s"), edge("l1", "authored_by", "a", who), edge("l2", "authored_by", "a", "K-1"),
                        edge("l3", "cites", "a", "s"), edge("l4", "published_by", "s", "K-2"))
    assert kept(by, "a", "s") == [None, None]                                  # another author beside them does count


def test_40_a_chain_keeps_its_rounds_with_the_author_required_on_every_item_of_branch_b():
    by, held, _ = judge(book("a"), book("b"), book("c"), edge("l1", "cites", "a", "b"), edge("l2", "cites", "b", "c"),
                        edge("l3", "published_by", "c", "K-2"), edge("l4", "authored_by", "a", "K-1"), edge("l5", "authored_by", "b", "K-1"))
    assert kept(by, "a", "b", "c") == [None] * 3 and not held
    by, held, _ = judge(book("a"), book("b"), book("c"), edge("l1", "cites", "a", "b"), edge("l2", "cites", "b", "c"),
                        edge("l3", "published_by", "c", "K-2"), edge("l4", "authored_by", "a", "K-1"))        # `b` has no author: the chain breaks there
    assert kept(by, "a", "b", "c") == ["unsupported", "unsupported", None]


# ---- the note run -----------------------------------------------------------------------------------------------------------------


def test_40_a_full_run_retypes_a_book_with_its_publisher_alone_and_makes_the_decoy_a_publication(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    err = full_run(lake, data, tmp, capsys, obj("o1", "publication", TITLE, TITLE), obj("o4", "organization", ORG, ORG),
                   obj("o5", "publication", LAMPS, f"By {AUTHOR}"), obj("o3", "person", AUTHOR, f"By {AUTHOR}"),
                   link("l1", "published_by", "o1", "o4", ORG), link("l2", "published_by", "o5", "o4", ORG), link("l3", "authored_by", "o5", "o3", f"By {AUTHOR}"))
    assert type_of(data, TITLE) == "publication" and type_of(data, LAMPS) == "publication" and not held_lines(err)
    assert "publications_held=0" in finished(err)[-1] and "retyped=1" in finished(err)[-1]


def test_40_a_full_run_holds_an_author_alone_and_a_citation_alone(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    err = full_run(lake, data, tmp, capsys, obj("o1", "publication", TITLE, TITLE), obj("o3", "person", AUTHOR, f"By {AUTHOR}"),
                   obj("o5", "publication", "The Salt Road Winters", f"By {AUTHOR}"),
                   link("l1", "authored_by", "o1", "o3", f"By {AUTHOR}"), link("l2", "authored_by", "o5", "o3", f"By {AUTHOR}"))
    assert type_of(data, TITLE) == "product" and type_of(data, "The Salt Road Winters") == "product" and "OBJECT_RETYPED" not in err
    assert len(held_lines(err)) == 2 and "publications_held=2" in finished(err)[-1]


# ---- the backfill -----------------------------------------------------------------------------------------------------------------


def test_40_a_backfill_retypes_a_book_with_its_publisher_alone_and_makes_the_decoy_a_publication(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        link("b2", "published_by", "b1", names[ORG], ORG),
                        obj("b3", "publication", LAMPS, f"By {AUTHOR}"), link("b4", "published_by", "b3", names[ORG], ORG),
                        link("b5", "authored_by", "b3", names[AUTHOR], f"By {AUTHOR}"))
    assert type_of(data, TITLE) == "publication" and type_of(data, LAMPS) == "publication"
    assert lake_types(lake, lake_id_of(data, LAMPS)) == ["Publication"] and not held_lines(err)
    assert err.count("OBJECT_RETYPED") == 1 and "publications_held=0" in finished(err)[-1]


def test_40_a_backfill_holds_an_author_alone(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"),
                        obj("b3", "publication", "The Salt Road Winters", f"By {AUTHOR}"), link("b4", "authored_by", "b3", names[AUTHOR], f"By {AUTHOR}"))
    assert type_of(data, TITLE) == "product" and type_of(data, "The Salt Road Winters") == "product" and len(held_lines(err)) == 2


def test_40_a_backfill_supports_an_author_with_a_citation_of_a_book_a_publisher_alone_supports(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "cites", "b1", "b5", ORG),
                        obj("b5", "publication", LAMPS, f"By {AUTHOR}"), link("b6", "published_by", "b5", names[ORG], ORG))
    assert type_of(data, TITLE) == "publication" and type_of(data, LAMPS) == "publication" and not held_lines(err)


# ---- the fill ---------------------------------------------------------------------------------------------------------------------


def test_40_the_fill_retypes_a_held_book_when_only_the_publisher_entry_is_merged(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "plain")
    hold_both(lake, data, tmp, names, capsys)
    assert type_of(data, TITLE) == "product"
    code, out, err = merge(pname, "published_by")                            # the author's entry is not merged: the owner is the only author
    assert code == 0, err[-800:]
    out, err = apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, TITLE) == "publication" and lake_types(lake, lake_id_of(data, TITLE)) == ["Publication"]
    assert err.count("OBJECT_RETYPED") == 1 and type_of(data, "The council") == "product"          # the guide, owner-authored, stays a Product
    kinds = {r["relation_key"] for r in rows(data, "SELECT relation_key FROM asrt_assertions WHERE status='current' "
                                                   "AND relation_key IN ('authored_by','published_by')")}
    assert "published_by" in kinds          # the merged link is written; the owner's authored_by is a copy the lift writes back, and supported nothing


class _Mem:
    owner_id = "own"
    retypes: dict = {}
    objs = {"prod": {"type": "product"}, "press": {"type": "organization"}, "ann": {"type": "person"}, "own": {"type": "person"}}

    def type_of(self, object_id):
        return self.objs[object_id]["type"]

    def retype(self, *args):
        pass

    def put_back(self, *args):
        pass


class _Registry(Reg):
    object_types = {k: SimpleNamespace(system=False) for k in ("publication", "product", "person", "organization")}

    def narrowing_pair(self, a, b):
        return (a, b) == ("publication", "product")


def test_40_a_held_published_by_the_hold_dropped_counts_at_the_fill_as_support_for_the_lifted_book():
    from kos_graph import retype
    from kos_graph.extraction import batch
    from kos_graph.inbox import fill
    held = {"items": [{"id": "b1", "key": "b1", "kind": "object", "type": "publication", "name": "One", "quote": "q", "object_id": "prod",
                       "decision": "enriched", "retype_held": "unsupported", "held_type": "publication", "held_as": "product"},
                      {"id": "b2", "key": "b2", "kind": "link", "type": "published_by", "from": "b1", "to": "K-9", "quote": "q", "from_key": "b1",
                       "to_key": "K-9", "dropped": "publication_held"}],
            "given": {"labels": {"K-9": "press"}}, "source": {"content_id": "c1", "note_content_id": "c1"}}
    store = SimpleNamespace(schema_version=8, one=lambda sql, args=(): None, q=lambda sql, args=(): [{"draft_json": json.dumps(held)}])
    cands = retype.held_candidates(store).of_note("c1")
    plan = SimpleNamespace(content_id="c1", cands=cands)
    fill_link = {"type": "authored_by", "from_key": "L1", "to_key": "L2"}              # the link the fill writes touches the held book
    items, copies, labels_ = fill.lifts(plan, [fill_link], {"L1": "prod", "L2": "ann"}, _Mem(), _Registry(), 0)
    assert [(i["decision"], i["type"]) for i in items] == [("retyped", "publication")]
    assert [c["type"] for c in copies] == ["published_by"]                             # the dropped link is copied back
    held_items, _ = batch.hold_publications(items + copies, Index(), _Registry(), mem=_Mem(), labels={**labels_, "L:press": "press"})
    assert not held_items and items[0]["decision"] == "retyped"
    items2, _, _ = fill.lifts(plan, [fill_link], {"L1": "prod", "L2": "ann"}, _Mem(), _Registry(), 0)
    held_items, _ = batch.hold_publications(items2, Index(), _Registry(), mem=_Mem(), labels=labels_)       # without the copy it is held again
    assert len(held_items) == 1


# ---- N-89: the material's expected.json ---------------------------------------------------------------------------------------------


def test_40_expected_json_orders_the_publishers_decoy_in_phase_3_and_records_it_as_a_known_limit_not_a_decoy():
    from pathlib import Path
    folder = Path(__file__).resolve().parents[1] / "scenarios" / "publications"
    expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    assert any(entry.startswith("publisher-plans.md") for entry in expected["order"]["phase_3"]) and (folder / "publisher-plans.md").exists()
    assert [e["name"] for e in expected["known_limits"]] == [LAMPS] and LAMPS not in [d["name"] for d in expected["decoys"]]
    assert LAMPS in (folder / "publisher-plans.md").read_text(encoding="utf-8")
