"""SPEC-104 B3 to B5 (AC-14, AC-15 and the B5 fields): a backfill link through a known object that an item names by its label, the
inverse-merge fit by the type an object has now, and the two new counts of BACKFILL_DROPPED. Invented data only."""

import json

import pytest

from conftest import write_stand_models
from extraction_support import answer, link, obj
from harness_support import HARNESS_MODELS, items
from staged_support import links, proposal, roots
from test_amendment4 import apply as apply_release, entries, inbox, preview as preview_release, refused, release_one, sql, write
from test_amendment4 import ThreeNotes, staged  # noqa: F401 - the fixture's lake and the staged-run helper
from test_amendment4 import stand3  # noqa: F401 - fixture
from test_backfill_type_conflict import apply, build, labels_of, preview, rows
from test_extraction_cli import QUOTE
from test_types_backfill import CLIENT, HEX

from kos_graph import retype as retype_mod
from kos_graph.inbox import backfill as backfill_mod
from kos_graph.store import Store


# ---- B3 and B5, through a whole backfill run --------------------------------------------------------------------------------------


def backfill(tmp_path, capsys, monkeypatch, route, build_items):
    """A backfill of the type-conflict stand (Supplier is the new type, Supplies runs from it to every root) with the answer `build_items(labels)`
    gives; returns the stored draft, the log and the data directory."""
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, data, tmp = build(tmp_path, capsys, route)
    labels = labels_of(tmp, lake, data, capsys, True)
    before = {r["type_key"]: r["n"] for r in rows(data, "SELECT type_key, COUNT(*) AS n FROM idx_objects GROUP BY type_key")}
    rows_ = build_items(labels)
    ans = tmp / "ans"
    ans.mkdir(exist_ok=True)
    if route == "direct":
        (ans / f"{HEX}.backfill.1.json").write_text(answer(*rows_))
        err = apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--answer-dir", str(ans))
    else:
        (ans / f"{HEX}.backfill.1.json").write_text(items(*rows_))
        (ans / f"{HEX}.backfill.2.json").write_text(items(changed=False))
        err = apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--route", "harness", "--spend-cap", "0.5",
                    "--answer-dir", str(ans))
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    return {"draft": draft, "err": err, "data": data, "before": before}


def the_items(labels):
    """Only objects the direct route's block of 60 shows (labels below K-0060) are named."""
    return [obj("o1", "supplier", "Harbour Permit", QUOTE),
            obj("p1", "work", "Work Known 00", QUOTE, match=labels["Work Known 00"]),                # a built-in type naming a known work
            obj("p2", "work", "A Stranger", QUOTE),                                                 # `match: new`: nothing to resolve to
            obj("p3", "person", "Project Known 00", QUOTE, match=labels["Project Known 00"]),       # a label of an incompatible type
            obj("g1", "product", "Product Known 01", QUOTE, match=labels["Product Known 01"]),
            obj("c1", "supplier", "Product Known 00", QUOTE, match=labels["Product Known 00"]),     # a new type naming a known product: type_conflict
            link("l1", "supplies", "o1", "p1", CLIENT),        # via a label: claimed
            link("l2", "supplies", "o1", "p2", CLIENT),        # `match: new`: unknown
            link("l3", "supplies", "o1", "p3", CLIENT),        # a person item on a project's label: unknown
            link("l4", "supplies", "o1", "g1", CLIENT),        # a product item on a product's label: claimed
            link("l5", "supplies", "o1", "c1", CLIENT)]        # the other end dropped type_conflict: unknown, of a conflict


@pytest.mark.parametrize("route", ["direct", "harness"])
def test_ac14_a_link_through_a_known_object_that_an_item_names_is_claimed(tmp_path, capsys, monkeypatch, route):
    got = backfill(tmp_path, capsys, monkeypatch, route, the_items)
    by = {i["id"]: i for i in got["draft"]["items"]}
    assert (by["p1"]["dropped"], by["g1"]["dropped"], by["c1"]["dropped"]) == ("type_not_new", "type_not_new", "type_conflict")
    assert by["l1"]["range"] == "ok" and by["l1"]["to"] != "p1" and "to_key" not in by["l1"] and by["l1"]["via_item"] == {"to": "p1"}
    assert by["l4"]["range"] == "ok" and "to_key" not in by["l4"] and by["l4"]["via_item"] == {"to": "g1"}
    assert [by[k]["range"] for k in ("l2", "l3", "l5")] == ["endpoint_unknown"] * 3
    assert all("via_item" not in by[k] for k in ("l2", "l3", "l5"))
    assert "endpoint_unknown=3" in got["err"] and "endpoint_via_label=2" in got["err"] and "endpoint_of_conflict=1" in got["err"]
    # the batch wrote the two claims to the known objects, and no object of a type that was not missing was made
    known = {r["name"]: {r["object_id"], r["lake_id"]} for r in rows(got["data"], "SELECT object_id, lake_id, name FROM idx_objects")}
    claimed = rows(got["data"], "SELECT value, value_kind FROM asrt_assertions WHERE relation_key='supplies'")
    assert len(claimed) == 2 and {r["value"] for r in claimed} <= known["Work Known 00"] | known["Product Known 01"]
    assert {r["value"] in known["Work Known 00"] for r in claimed} == {True, False}
    after = {r["type_key"]: r["n"] for r in rows(got["data"], "SELECT type_key, COUNT(*) AS n FROM idx_objects GROUP BY type_key")}
    assert {k: after.get(k, 0) - got["before"].get(k, 0) for k in after if k != "supplier"} == {k: 0 for k in after if k != "supplier"}


# ---- B3, the judgement alone: a Concept item, and what resolves to nothing ----------------------------------------------------------


class Reg:
    """The registry's part `_check_links` reads: concept is a root, a person is not compatible with a concept."""
    class Cls:
        subject_types = ["publication"]
        object_types = ["person", "concept"]
    classes = {"authored_by": Cls}

    def compatible(self, a, b):
        return a == b


class Mem:
    types = {"obj-1": "concept", "obj-2": "organization"}

    def type_of(self, object_id):
        return self.types.get(object_id)


def check(items_, labels, covered=True):
    class Item:
        missing_links = ["authored_by"]
        unread_objects = frozenset()
    dropped = {"endpoint_unknown": 0, "endpoint_via_label": 0, "endpoint_of_conflict": 0}
    book = {"id": "b", "key": "k.b", "kind": "object", "type": "publication", "name": "A Book", "match": "new", "decision": "new"}
    base = [book, *items_]
    backfill_mod._check_links(base, Item(), Reg(), Mem(), labels, False, dropped)
    return {i["id"]: i for i in base}, dropped


def test_ac14_a_concept_item_on_a_known_concept_resolves_and_the_others_do_not():
    concept = {"id": "c", "key": "k.c", "kind": "object", "type": "concept", "name": "Slow Reading", "match": "K-1", "dropped": "type_not_new"}
    fresh = {"id": "n", "key": "k.n", "kind": "object", "type": "concept", "name": "New Idea", "match": "new", "dropped": "type_not_new"}
    other = {"id": "o", "key": "k.o", "kind": "object", "type": "concept", "name": "Org", "match": "K-2", "dropped": "type_not_new"}
    schema = {"id": "s", "key": "k.s", "kind": "object", "type": "concept", "name": "Bad", "match": "K-1", "dropped": "unknown_reference"}
    ls = [{"id": f"l{n}", "key": f"k.l{n}", "kind": "link", "type": "authored_by", "from": "b", "to": to}
          for n, to in enumerate(("c", "n", "o", "s"), 1)]
    by, dropped = check([concept, fresh, other, schema, *ls], {"K-1": "obj-1", "K-2": "obj-2"})
    assert (by["l1"]["to"], by["l1"]["via_item"], "to_key" in by["l1"], by["l1"]["range"]) == ("K-1", {"to": "c"}, False, "ok")
    assert [by[k]["range"] for k in ("l2", "l3", "l4")] == ["endpoint_unknown"] * 3
    assert [by[k]["to_key"] for k in ("l2", "l3", "l4")] == ["k.n", "k.o", "k.s"]
    assert dropped == {"endpoint_unknown": 3, "endpoint_via_label": 1, "endpoint_of_conflict": 0}


def test_b5_a_link_b3_resolved_is_counted_even_when_its_other_end_stays_unknown():
    concept = {"id": "c", "key": "k.c", "kind": "object", "type": "concept", "name": "Slow Reading", "match": "K-1", "dropped": "type_not_new"}
    fresh = {"id": "n", "key": "k.n", "kind": "object", "type": "concept", "name": "New Idea", "match": "new", "dropped": "type_not_new"}
    link_ = {"id": "l", "key": "k.l", "kind": "link", "type": "authored_by", "from": "b", "to": "c"}
    half = {"id": "h", "key": "k.h", "kind": "link", "type": "authored_by", "from": "n", "to": "c"}      # one end resolved, the other unknown
    by, dropped = check([concept, fresh, link_, half], {"K-1": "obj-1"})
    assert (by["l"]["range"], by["h"]["range"]) == ("ok", "endpoint_unknown") and by["h"]["via_item"] == {"to": "c"}
    assert dropped == {"endpoint_unknown": 1, "endpoint_via_label": 2, "endpoint_of_conflict": 0}


# ---- B4 -----------------------------------------------------------------------------------------------------------------------------


def wrote_stand(stand3, capsys):
    """Note 1: a person wrote a book that the first run made a Work, through two model link types, `Wrote` and `Penned`; then the pack's release."""
    lake, data, tmp = stand3
    irina = obj("a", "person", "Irina Vesnina", CLIENT)
    staged(lake, data, capsys, tmp, 1, roots(obj("b", "work", "Kestrel Handbook", QUOTE), irina),
           links(proposal("lw", "link", "Wrote", "Who wrote a book.", QUOTE), proposal("lp", "link", "Penned", "Who penned a book.", QUOTE),
                 link("l1", "lw", "a", "b", QUOTE), link("l2", "lp", "a", "b", QUOTE)))
    release_one(lake, data, capsys, tmp)
    names = entries(lake, data, capsys)
    store = Store.open(data, write=False)
    try:
        book = next(r["object_id"] for r in store.q("SELECT object_id FROM idx_objects WHERE name='Kestrel Handbook'"))
    finally:
        store.close()
    return lake, data, names, book


def retype(data, object_id, type_key, undo=None, from_type="work"):
    """A release's retype of the object, written by the module's own ledger writer (`retype.record`), then the index put back as a crash
    between the ledger and the index would leave it: `undo` is a ledger row to mark undone instead of writing one. Returns the index type left."""
    store = Store.open(data)
    try:
        row = store.one("SELECT object_id, lake_id, type_key FROM idx_objects WHERE object_id=?", (object_id,))
        assert row["lake_id"] and store.marker
        with store.tx():
            if undo is None:
                retype_mod.record(store, marker=store.marker, lake_id=row["lake_id"], from_type=from_type, to_type=type_key, release=1,
                                  entry=None, run="00000000-0000-7000-8000-00000000000a", content_id=None, assertion_key=None)
            else:
                store.conn.execute("UPDATE asrt_retypes SET undone_at='2027-02-02T00:00:00Z', undone_by='owner' WHERE retype_id=?", (undo,))
            store.conn.execute("UPDATE idx_objects SET type_key=? WHERE object_id=?", (from_type, object_id))    # the index lags the ledger
        return store.one("SELECT MAX(retype_id) AS id FROM asrt_retypes")["id"]
    finally:
        store.close()


def index_type(data, object_id):
    return sql(data, "SELECT type_key FROM idx_objects WHERE object_id=?", (object_id,))[0]["type_key"]


def set_draft_object(data, object_id, present):
    """Take `object_id` off the book's item in the stored draft (an item never written), or put it back."""
    store = Store.open(data)
    with store.tx():
        for r in store.q("SELECT draft_id, draft_json FROM draft_drafts"):
            d = json.loads(r["draft_json"])
            for i in d["items"]:
                if i["kind"] == "object" and i["id"] == "b":
                    if present:
                        i["object_id"] = object_id
                    else:
                        i.pop("object_id", None)
            store.conn.execute("UPDATE draft_drafts SET draft_json=? WHERE draft_id=?", (json.dumps(d), r["draft_id"]))
    store.close()


def test_ac15_an_inverse_merge_is_judged_by_the_type_each_object_has_now(stand3, capsys):
    lake, data, names, book = wrote_stand(stand3, capsys)
    assert index_type(data, book) == "work"
    merge = ("merge", "--entry", names["Wrote"], "--into", "authored_by", "--inverse", *BY)
    # before the retype the book is a Work: refused
    refused(lake, data, capsys, "inverse_does_not_fit", *merge)
    row = retype(data, book, "publication")                # the ledger says Publication; the index still says Work
    assert index_type(data, book) == "work"
    # an item that was never written keeps its draft type: still refused
    set_draft_object(data, book, False)
    refused(lake, data, capsys, "inverse_does_not_fit", *merge)
    set_draft_object(data, book, True)
    # the suggested domain and range of an accepted link entry follow the ledger
    out, _ = inbox(lake, data, capsys, "accept", "--entry", names["Penned"], *BY)
    fields = json.loads(out.strip().splitlines()[-1])["fields"]
    assert fields["domain"] == ["person"] and fields["range"] == ["publication"]
    assert index_type(data, book) == "work"                # reading the type writes nothing (the command may still refuse)
    # the retype is undone, and the index (as a crash leaves it) says Publication: the object is a Work again, so the merge is refused
    retype(data, book, "work", undo=row)
    store = Store.open(data)
    with store.tx():
        store.conn.execute("UPDATE idx_objects SET type_key='publication' WHERE object_id=?", (book,))
    store.close()
    refused(lake, data, capsys, "inverse_does_not_fit", *merge)
    assert index_type(data, book) == "publication"         # the refused command wrote nothing
    # a second retype is written; the index says Work, the ledger Publication: the merge fits
    retype(data, book, "publication")
    out, _ = inbox(lake, data, capsys, *merge)
    assert json.loads(out.strip().splitlines()[-1])["merged_into"] == "authored_by"


from types_support import BY  # noqa: E402
