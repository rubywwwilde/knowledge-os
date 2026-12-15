"""SPEC-104 B9 (AC-21): a planned or unfinished work is not made a Publication, retyped or new, unless its own run supports it with an author,
a publisher or a citation. Three routes (the note run, the backfill, the fill), the judgement alone, and the in-memory index a `types apply`
shares between its notes. Invented data only."""

import json

import pytest

from extraction_support import answer, link, obj
from staged_support import links, roots
from test_amendment6_retype import AUTHOR, CID, ORG, TITLE, TODAY, apply, backfill, first_run, labels, lake_id_of, lake_types, preview, rows, run, \
    set_type_writes, stand, type_of
from test_extraction_cli import NoteLake, process, run as cli_run
from test_types_backfill import BY

OWNER = "Owner Invented"
PLAN = "The Salt Road Readers"


@pytest.fixture(autouse=True)
def checking(monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")


def held_lines(err):
    return [line for line in err.splitlines() if "PUBLICATION_HELD" in line]


def finished(err):
    return [line for line in err.splitlines() if "NOTE_RUN_FINISHED" in line]


# ---- the backfill ---------------------------------------------------------------------------------------------------------------


def test_21_a_backfill_item_that_would_retype_a_product_and_has_only_the_owner_as_author_is_held(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        link("b2", "authored_by", "b1", names[OWNER], f"By {AUTHOR}"))
    lid = lake_id_of(data, TITLE)
    assert type_of(data, TITLE) == "product" and lake_types(lake, lid) == ["Product"] and not set_type_writes(lake)
    assert not rows(data, "SELECT * FROM asrt_retypes") and not rows(data, "SELECT * FROM asrt_assertions WHERE relation_key='publication'")
    assert not rows(data, "SELECT * FROM asrt_assertions WHERE relation_key='authored_by'")
    assert "OBJECT_RETYPED" not in err
    (line,) = held_lines(err)
    assert "kind=retype" in line and "type=product" in line and "reason=publication_unsupported" in line and "links_held=1" in line
    assert "publications_held=1" in finished(err)[-1] and "retyped=0" in finished(err)[-1]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    by = {i["id"]: i for i in draft["items"]}
    assert (by["b1"]["decision"], by["b1"]["retype_held"]) == ("enriched", "unsupported") and "retyped_from" not in by["b1"]
    assert by["b2"]["dropped"] == "publication_held"


def test_21_a_new_planned_work_is_made_a_product_with_its_type_held_and_the_lake_agrees(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", PLAN, f"By {AUTHOR}"),
                        link("b2", "authored_by", "b1", names[OWNER], f"By {AUTHOR}"))
    assert type_of(data, PLAN) == "product" and lake_types(lake, lake_id_of(data, PLAN)) == ["Product"]
    (line,) = held_lines(err)
    assert "kind=new" in line and "type=product" in line and "links_held=1" in line
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    b1 = next(i for i in draft["items"] if i["id"] == "b1")
    assert (b1["type"], b1["type_held"], b1["decision"]) == ("product", "unsupported", "new")
    assert not rows(data, "SELECT * FROM asrt_assertions WHERE relation_key='authored_by'")


def test_21_a_book_with_an_author_and_a_publisher_is_retyped_and_a_new_one_is_a_publication(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"),
                        obj("b3", "publication", "The Salt Road Almanac", f"By {AUTHOR}"),
                        link("b4", "authored_by", "b3", names[AUTHOR], f"By {AUTHOR}"),
                        link("b5", "published_by", "b1", names[ORG], ORG), link("b6", "published_by", "b3", names[ORG], ORG))      # B9.1: an author and a publisher
    assert type_of(data, TITLE) == "publication" and type_of(data, "The Salt Road Almanac") == "publication"
    assert err.count("OBJECT_RETYPED") == 1 and not held_lines(err) and "publications_held=0" in finished(err)[-1]
    assert "retyped=1" in finished(err)[-1]


# ---- the judgement alone --------------------------------------------------------------------------------------------------------


class Cls:
    def __init__(self, subject, object_=()):
        self.subject_types, self.object_types = list(subject), list(object_)


class Reg:
    """The registry's part the judgement reads: Publication narrows Product, four classes of the pack with Publication as subject."""
    object_types = {"publication": 1, "product": 1, "person": 1}
    classes = {"authored_by": Cls(["publication"], ["person", "organization"]), "published_by": Cls(["publication"], ["organization"]),
               "cites": Cls(["publication", "content"], ["publication"]), "about": Cls(["publication", "work"], ["concept", "product"])}

    def __init__(self, narrows=("product",)):
        self._narrows = list(narrows)

    def narrows(self, key):
        return list(self._narrows) if key == "publication" else []

    def compatible(self, a, b):
        return a == b


class Index:
    """The store's index: the owner and the known objects' types."""
    types = {"own": "person", "ann": "person", "press": "organization", "old": "publication", "idea": "concept", "prod": "product"}

    def owner(self):
        return type("K", (), {"object_id": "own"})()

    def get(self, object_id):
        return type("K", (), {"type_key": self.types[object_id]})() if object_id in self.types else None


LABELS = {"K-1": "ann", "K-2": "press", "K-3": "old", "K-4": "idea", "K-5": "prod"}


def book(ident, decision="new", type_="publication", object_id=None, **more):
    return {"id": ident, "key": f"k.{ident}", "kind": "object", "type": type_, "name": ident, "decision": decision, "quote_found": True,
            "object_id": object_id or f"o-{ident}", **({"retyped_from": "product"} if decision == "retyped" else {}), **more}


def edge(ident, type_, a, b):
    return {"id": ident, "key": f"k.{ident}", "kind": "link", "type": type_, "from": a, "to": b, "quote_found": True, "range": "ok"}


def judge(*rows_, registry=None, mem=None):
    from kos_graph.extraction import batch
    items_ = list(rows_)
    held, counts = batch.hold_publications(items_, Index(), registry or Reg(), mem=mem, labels=LABELS)
    return {i["id"]: i for i in items_}, held, counts


def kept(by, *ids):
    return [by[i].get("type_held") or by[i].get("retype_held") for i in ids]


def test_21_support_is_a_publisher_or_a_non_owner_author_and_a_citation_and_nothing_the_owner_the_note_or_a_subject_gives():
    by, held, counts = judge(
        book("a"), edge("la", "authored_by", "a", "K-1"), edge("la2", "published_by", "a", "K-2"),   # author and publisher: supported
        book("b"), edge("lb", "published_by", "b", "K-2"),                       # a publisher alone: supported (the middle B9.1 (a))
        book("c"), edge("lc", "authored_by", "c", "K-1"), edge("lc2", "cites", "c", "K-3"),          # author and a citation of an existing Publication: supported
        book("i"), edge("li", "authored_by", "i", "K-1"),                        # an author alone: held (the middle B9.1; B9.8's decoy)
        book("j"), edge("lj", "authored_by", "j", "K-0000"), edge("lj2", "published_by", "j", "K-2"),   # the owner as author, with a publisher: supported by the publisher (a)
        book("d"), edge("ld", "authored_by", "d", "K-0000"),                     # only the owner: held
        book("e"), edge("le", "about", "e", "K-4"),                              # only `about` a concept: held
        book("f"), edge("lf", "cites", "C-NOTE", "f"),                           # only cited from the note: held
        book("g"),                                                               # no link at all: held (the accepted false negative)
        book("h"), edge("lh", "cites", "h", "K-5"))                              # cites a Product, not a publication: held
    assert kept(by, "a", "b", "c", "j") == [None] * 4 and by["a"]["type"] == "publication"
    assert kept(by, "d", "e", "f", "g", "h", "i") == ["unsupported"] * 6 and [by[k]["type"] for k in "defghi"] == ["product"] * 6
    assert counts == {"publications_held": 6, "links_held": 5}                  # d's, e's, f's, h's and i's link: none admits a Product as its subject or object
    assert [(h.kind, h.type) for h in held] == [("new", "product")] * 6
    assert (by["i"]["held_type"], by["i"]["held_as"]) == ("publication", "product")   # B11.1: the type asked for and the type the hold gave


def test_21_the_links_of_a_held_item_that_its_class_does_not_admit_are_left_out_and_its_other_claims_stand():
    by, held, counts = judge(book("d"), edge("ld", "authored_by", "d", "K-0000"), edge("lm", "about", "d", "K-4"))
    assert by["ld"]["dropped"] == by["lm"]["dropped"] == "publication_held"
    assert counts["links_held"] == 2 and held[0].links == 2        # a Product is not an `about` subject in this registry: both go


def test_21_a_link_whose_class_admits_the_held_type_stays():
    registry = Reg()
    registry.classes = {**Reg.classes, "about": Cls(["publication", "product"], ["concept"])}
    by, held, counts = judge(book("d"), edge("ld", "authored_by", "d", "K-0000"), edge("lm", "about", "d", "K-4"), registry=registry)
    assert by["ld"]["dropped"] == "publication_held" and "dropped" not in by["lm"] and counts["links_held"] == 1


def test_21_two_items_that_only_cite_each_other_are_held_and_a_chain_with_one_author_is_supported():
    by, _, counts = judge(book("a"), book("b"), edge("l1", "cites", "a", "b"), edge("l2", "cites", "b", "a"))
    assert kept(by, "a", "b") == ["unsupported"] * 2 and counts["publications_held"] == 2
    by, held, counts = judge(book("a"), book("b"), book("c"), edge("l1", "cites", "a", "b"), edge("l2", "cites", "b", "c"),
                             edge("l3", "authored_by", "c", "K-1"), edge("l4", "published_by", "c", "K-2"),
                             edge("l5", "authored_by", "a", "K-1"), edge("l6", "authored_by", "b", "K-1"))      # each item needs its own author too
    by2, held2, _ = judge(book("a"), book("b"), book("c"), edge("l1", "cites", "a", "b"), edge("l2", "cites", "b", "c"),
                          edge("l3", "authored_by", "c", "K-1"), edge("l4", "published_by", "c", "K-2"))
    assert kept(by2, "a", "b", "c") == ["unsupported", "unsupported", None]      # B9.1 (b): the author is required in every round, a cites chain gives none
    assert kept(by, "a", "b", "c") == [None] * 3 and not held                   # found by repeating until nothing changes
    by, held, _ = judge(book("c"), edge("l3", "authored_by", "c", "K-1"), edge("l4", "published_by", "c", "K-2"), book("b"), book("a"),
                        edge("l2", "cites", "b", "c"), edge("l1", "cites", "a", "b"),
                        edge("l5", "authored_by", "a", "K-1"), edge("l6", "authored_by", "b", "K-1"))
    assert kept(by, "a", "b", "c") == [None] * 3 and not held                   # whatever the order of the items


def test_21_a_retype_is_held_as_an_enriched_item_and_the_object_keeps_its_type():
    by, held, counts = judge(book("a", "retyped", object_id="prod"), edge("l1", "authored_by", "a", "K-0000"),
                             book("z", "retyped", object_id="ann"), edge("l2", "authored_by", "z", "K-1"), edge("l3", "published_by", "z", "K-2"))
    assert (by["a"]["decision"], by["a"]["retype_held"], "retyped_from" in by["a"]) == ("enriched", "unsupported", False)
    assert by["z"]["decision"] == "retyped" and by["a"]["type"] == "publication"      # the item says what the model said
    assert [(h.kind, h.type) for h in held] == [("retype", "product")] and counts == {"publications_held": 1, "links_held": 1}
    assert (by["a"]["held_type"], by["a"]["held_as"]) == ("publication", "product")


def test_21_an_item_that_enriches_a_publication_is_not_judged_and_a_store_whose_publication_narrows_nothing_judges_nothing():
    by, held, _ = judge(book("a", "enriched", object_id="old"))
    assert not held and by["a"]["decision"] == "enriched"
    by, held, counts = judge(book("a"), registry=Reg(narrows=()))
    assert not held and counts == {"publications_held": 0, "links_held": 0} and by["a"]["type"] == "publication"
    by, held, _ = judge(book("a"), book("c", type_="concept"))
    assert [h.item["id"] for h in held] == ["a"]                                 # Concept is not judged


def test_21_a_citation_of_an_object_the_run_holds_is_no_citation_of_a_publication():
    # the object is `old` in the store's index only while the run's own item is not about it: here an item decided on it stands for it
    by, held, _ = judge(book("a", "retyped", object_id="prod"), book("b"), edge("l1", "cites", "b", "a"))
    assert kept(by, "a", "b") == ["unsupported"] * 2


# ---- the in-memory index of a `types apply` --------------------------------------------------------------------------------------


def mem_of(objects, retypes=None, owner="own"):
    from kos_graph.extraction.index import WordMap
    from kos_graph.extraction.normalize import keys_of, stems
    from kos_graph.inbox.memindex import MemIndex
    mem = MemIndex.__new__(MemIndex)
    mem.registry = Reg()
    mem.objs, mem.words, mem.retypes, mem.retyped_before, mem.owner_id = {}, WordMap(), dict(retypes or {}), {}, owner
    for object_id, type_key, name in objects:
        mem.add_object(type_key, name, object_id)
    return mem


def test_21_the_in_memory_index_gets_a_held_object_back_as_what_it_was_written_as():
    mem = mem_of([("own", "person", OWNER), ("prod", "product", "Field Notes")])
    mem.add_object("publication", PLAN, "o-new")                                  # what `fillpolicy.decide` leaves for a new item
    mem.retype("prod", "publication", ("product", "publication", False))          # and for a retype
    by, held, _ = judge(book("n", object_id="o-new"), book("r", "retyped", object_id="prod"), mem=mem)
    assert [h.kind for h in held] == ["new", "retype"]
    assert (mem.objs["o-new"]["type"], mem.objs["prod"]["type"]) == ("product", "product")
    assert "prod" not in mem.retypes and not mem.retyped_before                   # its ledger entry is what it was before the note
    assert {oid: t for word in mem.words.by_word.values() for oid, t in word.items()} == {"own": "person", "prod": "product", "o-new": "product"}


def test_21_a_retype_entry_that_existed_before_the_note_is_restored():
    mem = mem_of([("own", "person", OWNER), ("prod", "product", "Field Notes")], retypes={"prod": ("product", "publication", True)})
    mem.retype("prod", "publication", ("product", "publication", False))
    judge(book("r", "retyped", object_id="prod"), mem=mem)
    assert mem.retypes["prod"] == ("product", "publication", True)


def test_21_a_second_note_of_the_apply_finds_the_held_object_as_a_product_and_holds_it_again():
    mem = mem_of([("own", "person", OWNER)])
    mem.add_object("publication", PLAN, "o-new")
    judge(book("n", object_id="o-new"), mem=mem)                                  # the first note
    assert mem.type_of("o-new") == "product"
    # a second note names it again: the policy retypes it (Publication narrows Product), the judgement holds it again; a citation of it
    # by a label of that object is no citation of a publication
    mem.retype("o-new", "publication", ("product", "publication", False))
    labels_ = {**LABELS, "K-9": "o-new"}
    from kos_graph.extraction import batch
    rows_ = [book("m", "retyped", object_id="o-new"), book("c", object_id="o-c"), edge("l1", "cites", "c", "K-9")]
    held, _ = batch.hold_publications(rows_, Index(), Reg(), mem=mem, labels=labels_)
    assert sorted(h.item["id"] for h in held) == ["c", "m"] and mem.type_of("o-new") == "product"


# ---- the note run ---------------------------------------------------------------------------------------------------------------


def full_run(lake, data, tmp, capsys, *items_):
    """A full staged run of the stand's note again, with the roots and links the test gives (the stand's pack is released first)."""
    (tmp / "r3.json").write_text(roots(*[i for i in items_ if i["kind"] == "object"]))
    (tmp / "l3.json").write_text(links(*[i for i in items_ if i["kind"] == "link"]))
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--again", "--answer-file", f"roots:{tmp}/r3.json",
                             "--answer-file", f"links:{tmp}/l3.json", "--today", TODAY)
    assert code == 0, (out, err[-2000:])
    return err


def test_21_a_full_run_holds_an_unsupported_retype_and_a_new_planned_work_and_keeps_the_supported_ones(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    lid = lake_id_of(data, TITLE)
    err = full_run(lake, data, tmp, capsys,
                   obj("o1", "publication", TITLE, TITLE), obj("o3", "person", AUTHOR, f"By {AUTHOR}"),
                   obj("o5", "publication", PLAN, f"By {AUTHOR}"), obj("o6", "publication", "The Salt Road Almanac", f"By {AUTHOR}"),
                   obj("o7", "organization", ORG, ORG),
                   link("l1", "authored_by", "o1", "K-0000", f"By {AUTHOR}"), link("l2", "authored_by", "o5", "K-0000", f"By {AUTHOR}"),
                   link("l3", "authored_by", "o6", "o3", f"By {AUTHOR}"), link("l4", "published_by", "o6", "o7", ORG))
    assert lake_types(lake, lid) == ["Product"] and not set_type_writes(lake) and not rows(data, "SELECT * FROM asrt_retypes")
    assert type_of(data, PLAN) == "product" and type_of(data, "The Salt Road Almanac") == "publication"
    assert rows(data, "SELECT lake_id FROM idx_objects WHERE name=?", (PLAN,))[0]["lake_id"]
    assert lake_types(lake, lake_id_of(data, PLAN)) == ["Product"]
    assert sorted(("kind=retype" in line, "kind=new" in line) for line in held_lines(err)) == [(False, True), (True, False)]
    assert all("reason=publication_unsupported" in line and "links_held=1" in line for line in held_lines(err))
    line = finished(err)[-1]
    assert "publications_held=2" in line and "retyped=0" in line
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    by = {i["id"]: i for i in draft["items"]}
    assert (by["o1"]["decision"], by["o1"]["retype_held"]) == ("enriched", "unsupported")
    assert (by["o5"]["type"], by["o5"]["type_held"]) == ("product", "unsupported")
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='authored_by' AND status='current'")[0]["n"] == 1


def test_21_a_full_run_retypes_a_book_with_an_author_and_a_publisher_and_counts_only_the_retypes_it_wrote(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    err = full_run(lake, data, tmp, capsys, obj("o1", "publication", TITLE, TITLE), obj("o3", "person", AUTHOR, f"By {AUTHOR}"),
                   obj("o4", "organization", ORG, ORG),
                   link("l1", "authored_by", "o1", "o3", f"By {AUTHOR}"), link("l2", "published_by", "o1", "o4", ORG))
    assert type_of(data, TITLE) == "publication" and not held_lines(err) and "OBJECT_RETYPED" in err
    assert "publications_held=0" in finished(err)[-1] and "retyped=1" in finished(err)[-1]


# ---- the fill, and the in-memory index a `types apply` shares between its fills -----------------------------------------------------

from pathlib import Path

from extraction_support import StubReader, make_note
from helpers import Env
from staged_support import hand_off, proposal, staged_note
from types_support import apply as types_apply, cid, last, preview as types_preview, rows as store_rows, run as types_run

from kos_graph.extraction.index import ObjectIndex

PACK = Path(__file__).resolve().parents[1] / "registry" / "proposals" / "concept-and-publication.toml"
ALMANAC, FIELD = "The Salt Road Almanac", "Field Notes for Beginners"
Q_ALMANAC = f"{ALMANAC} is a book by Ines Harrow, published by Saltmarsh Press."      # B9.1: an author and a publisher
Q_PLAN = f"{PLAN} is a club I plan to start."
Q_FIELD = f"{FIELD} is my own outline."


def pub_stand(tmp_path, *, plan_again=True):
    """Staged notes handed off before the pack: the note 1 proposes Publication with an almanac its author names and a planned club; the note 2 a
    Product the owner outlines; the note 3 (and the note 4) name the outline and the club again, with no link."""
    env = Env(tmp_path, level=4)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", OWNER, ["I"], run=None, owner=True)
    reader = StubReader()
    notes = [
        (f"# One\n\n{Q_ALMANAC}\n\n{Q_PLAN}",
         {"roots": roots(proposal("tp", "root", "Publication", "A work that exists apart from the note.", Q_ALMANAC),
                         obj("c1", "tp", ALMANAC, Q_ALMANAC), obj("c2", "tp", PLAN, Q_PLAN), obj("p1", "person", "Ines Harrow", Q_ALMANAC),
                         obj("p2", "organization", "Saltmarsh Press", Q_ALMANAC)),
          "links": links(proposal("lp", "link", "Authored by", "Who wrote it.", Q_ALMANAC), link("l1", "lp", "c1", "p1", Q_ALMANAC),
                         proposal("lq", "link", "Published by", "Who published it.", Q_ALMANAC), link("l2", "lq", "c1", "p2", Q_ALMANAC))}),
        (f"# Two\n\n{Q_FIELD}", {"roots": roots(obj("o1", "product", FIELD, Q_FIELD)), "links": links()}),
        (f"# Three\n\n{Q_FIELD}\n\n{Q_PLAN}",
         {"roots": roots(proposal("tp", "root", "Publication", "A work that exists apart from the note.", Q_FIELD),
                         obj("c1", "tp", FIELD, Q_FIELD), *([obj("c2", "tp", PLAN, Q_PLAN)] if plan_again else [])), "links": links()}),
    ]
    if plan_again:
        notes.append((f"# Four\n\n{Q_PLAN}", {"roots": roots(proposal("tp", "root", "Publication", "A work that exists apart from the note.", Q_PLAN),
                                                          obj("c1", "tp", PLAN, Q_PLAN)), "links": links()}))
    for n, (body, answers) in enumerate(notes, 1):
        raw = make_note(reader, f"n{n}", body, doc_type="note", title=f"Note {n}")
        p, outcome = staged_note(env, reader, raw, cid(n), answers, file=f"F{n}", modified=f"2026-11-0{n}T12:00:00.000Z")
        assert outcome.result == "handoff", outcome
        hand_off(env, p, outcome)
    path = str(tmp_path / "store")
    env.store.close()
    return env, path


def accept_pack(data, lake, capsys):
    code, out, err = types_run(["inbox", "add", "--data", data, "--from", str(PACK), "--by", "tester", "--basis", "invented"], lake, capsys)
    assert code == 0, out
    added = json.loads(out.strip().splitlines()[-1])["added"]
    return {e["place"]: e["entry"] for e in added}


def accept_all_pack(data, lake, capsys, ids):
    for place_no in (2, 1, 3, 4, 5, 6, 7, 8):             # the types first, then the classes that name them
        code, out, err = types_run(["inbox", "accept", "--data", data, "--entry", ids[place_no], "--by", "tester", "--basis", "invented"], lake, capsys)
        assert code == 0, (place_no, out, err[-600:])


def test_21_the_fill_holds_what_the_backfill_and_the_note_run_hold_and_a_second_fill_finds_the_held_object_as_a_product(tmp_path, capsys):
    env, data = pub_stand(tmp_path)
    lake = env.lake
    ids = accept_pack(data, lake, capsys)
    accept_all_pack(data, lake, capsys, ids)
    p = types_preview(data, lake, capsys)
    out, err = types_apply(data, lake, capsys, p["digest"], "--no-backfill")
    fills = out["fills"]
    names = {r["name"]: r["type_key"] for r in store_rows(data, "SELECT name, type_key FROM idx_objects")}
    assert names[ALMANAC] == "publication" and names[PLAN] == "product" and names[FIELD] == "product"
    assert rows_count(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE name=?", PLAN) == 1       # one object, held three times
    held = held_lines(err)
    assert sorted(line.split("kind=")[1].split()[0] for line in held) == ["new", "retype", "retype", "retype"]
    assert all("type=product" in line and "reason=publication_unsupported" in line for line in held)
    assert fills["retyped"] == 0 and not store_rows(data, "SELECT * FROM asrt_retypes")
    assert sum(int(line.split("publications_held=")[1].split()[0]) for line in err.splitlines() if "FILL_DECIDED" in line) == 4
    # the held items are in the drafts as held; the supported one is a Publication
    drafts = [json.loads(r["draft_json"]) for r in store_rows(data, "SELECT draft_json FROM draft_drafts d JOIN run_runs r ON r.run=d.run WHERE r.mode='fill'")]
    items_ = [i for d in drafts for i in d["items"] if i["kind"] == "object"]
    assert sum(1 for i in items_ if i.get("type_held") == "unsupported") == 1
    assert sum(1 for i in items_ if i.get("retype_held") == "unsupported") == 3
    assert [i["type"] for i in items_ if i["name"] == ALMANAC] == ["publication"]


def rows_count(data, sql, *args):
    return store_rows(data, sql, args)[0]["n"]


def test_21_the_preview_counts_what_the_apply_counts_for_a_held_retype_and_a_held_new_item(tmp_path, capsys):
    """N-36: `types preview` runs the same fill policy and does not hold; for one held retype and one held new item its counts are the apply's."""
    env, data = pub_stand(tmp_path, plan_again=False)
    lake = env.lake
    ids = accept_pack(data, lake, capsys)
    accept_all_pack(data, lake, capsys, ids)
    p = types_preview(data, lake, capsys)
    out, err = types_apply(data, lake, capsys, p["digest"], "--no-backfill")
    fills, f = out["fills"], p["from_draft"]
    assert (fills["new"], fills["unsure"], fills["enriched"]) == (f["objects_new"], f["objects_unsure"], f["objects_matched"])
    assert fills["new"] + fills["unsure"] == 2 and fills["retyped"] == 0 and p["narrows"] == 3      # the club names the almanac's words: `unsure`
    assert len(held_lines(err)) == 2            # the club (new) and the outline (retype) are held; the almanac, which its author supports, is not


# ---- two backfilled notes of one apply share one in-memory index (N-34) -----------------------------------------------------------

CID2 = "sha256:" + "c" * 64
HEX2 = CID2.split(":")[1]


class TwoNotes(NoteLake):
    """The module's invented note, served under two content IDs (two files)."""

    def __init__(self):
        super().__init__()
        self.files["F2"] = (CID2, "2027-01-16T09:30:00.000Z")

    def call_raw(self, tool, args):
        if tool == "read_note" and args["contentId"] == CID2:
            return super().call_raw(tool, {**args, "contentId": CID})
        return super().call_raw(tool, args)


def two_notes_stand(tmp_path, capsys):
    from test_amendment6_retype import PACK, URL
    from test_types_backfill import BY
    lake, data, tmp = TwoNotes(), str(tmp_path / "two"), tmp_path / "two"
    tmp.mkdir()
    assert cli_run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert cli_run(["owner", "--data", data, "--name", OWNER, "--alias", "I"], lake, capsys)[0] == 0
    first_run(lake, data, tmp, capsys)
    (tmp / "r2.json").write_text(roots(obj("o3", "person", AUTHOR, f"By {AUTHOR}")))
    (tmp / "l2.json").write_text(links())
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID2, "--answer-file", f"roots:{tmp}/r2.json",
                             "--answer-file", f"links:{tmp}/l2.json", "--today", TODAY)
    assert code == 0, (out, err[-1500:])
    assert cli_run(["inbox", "add", "--data", data, "--from", str(PACK), *BY], lake, capsys)[0] == 0
    for n in range(1, 9):
        assert cli_run(["inbox", "accept", "--data", data, "--entry", f"P-000{n}", *BY], lake, capsys)[0] == 0
    return lake, data, tmp


def test_21_two_backfilled_notes_of_one_apply_hold_the_same_planned_work_both_times(tmp_path, capsys):
    lake, data, tmp = two_notes_stand(tmp_path, capsys)
    ans = tmp / "ans"
    ans.mkdir()
    plan_item = obj("b1", "publication", PLAN, f"By {AUTHOR}")
    own = link("b2", "authored_by", "b1", "K-0000", f"By {AUTHOR}")
    (ans / f"{CID.split(':')[1]}.backfill.1.json").write_text(answer(plan_item, own))
    (ans / f"{HEX2}.backfill.1.json").write_text(answer(
        plan_item, own, obj("b3", "publication", "Companion Pamphlet", f"By {AUTHOR}"), link("b4", "cites", "b3", "b1", f"By {AUTHOR}")))
    out, err = apply(lake, data, capsys, "--answer-dir", str(ans))
    assert json.loads(out.strip().splitlines()[-1])["backfills"]["done"] == 2
    held = held_lines(err)
    assert [line.split("kind=")[1].split()[0] for line in held] == ["new", "retype", "new"]        # the second note finds the club as a Product
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE name=?", (PLAN,))[0]["n"] == 1
    assert type_of(data, PLAN) == "product" and type_of(data, "Companion Pamphlet") == "product"      # nor does its citation of the club support the pamphlet
    assert not rows(data, "SELECT * FROM asrt_retypes") and not set_type_writes(lake)
    ended = [line for line in finished(err) if "result=done" in line]
    assert sum("publications_held=" in line and "publications_held=0" not in line for line in ended) == 2
    assert all("retyped=0" in line for line in ended)


# ---- review of T-117 ----------------------------------------------------------------------------------------------------------


def by_label(ident, type_, a, b):
    """A link the range check judged by the label's type (a known Product) before the run's item retyped the object."""
    return {**edge(ident, type_, a, b), "range": "out_of_range"}


def test_21_a_chain_where_all_three_have_an_author_and_none_has_a_publisher_is_held_and_one_publisher_for_the_last_supports_all():
    chain = (book("a"), book("b"), book("c"), edge("l1", "cites", "a", "b"), edge("l2", "cites", "b", "c"),
             edge("l5", "authored_by", "a", "K-1"), edge("l6", "authored_by", "b", "K-1"), edge("l7", "authored_by", "c", "K-1"))
    import copy
    by, held, counts = judge(*copy.deepcopy(chain))
    assert kept(by, "a", "b", "c") == ["unsupported"] * 3 and counts["publications_held"] == 3          # no publisher for C: none is supported
    by, held, counts = judge(*copy.deepcopy(chain), edge("l4", "published_by", "c", "K-2"))
    assert kept(by, "a", "b", "c") == [None] * 3 and not held


def test_21_a_link_that_names_a_known_book_by_its_label_counts_as_support_when_an_item_of_the_run_retypes_it():
    by, held, counts = judge(book("a", "retyped", object_id="prod"), by_label("l1", "authored_by", "K-5", "K-1"),
                             by_label("l2", "published_by", "K-5", "K-2"))
    assert not held and by["a"]["decision"] == "retyped" and counts["publications_held"] == 0
    assert by["l1"]["range"] == by["l2"]["range"] == "ok"                 # judged by the candidate's type: written with the retype


def test_21_a_label_link_the_class_does_not_admit_with_the_candidate_is_no_support_and_a_held_book_leaves_it_as_the_check_judged_it():
    by, held, _ = judge(book("a", "retyped", object_id="prod"), by_label("l1", "authored_by", "K-5", "K-1"),
                        by_label("l2", "authored_by", "K-5", "K-4"))          # a Concept is no author, and no publisher or citation anyway
    assert kept(by, "a") == ["unsupported"] and by["l1"]["range"] == by["l2"]["range"] == "out_of_range" and "dropped" not in by["l1"]
    by, held, _ = judge(book("a", "retyped", object_id="prod"), by_label("l1", "authored_by", "K-5", "K-1"),
                        by_label("l2", "published_by", "K-5", "K-1"))         # a person is no publisher: the second link does not fit
    assert kept(by, "a") == ["unsupported"] and by["l2"]["range"] == "out_of_range"


def test_21_a_link_the_range_check_took_out_for_another_reason_is_still_no_support():
    by, held, _ = judge(book("a", "retyped", object_id="prod"), by_label("l1", "authored_by", "K-5", "K-1"),
                        {**edge("l2", "published_by", "K-5", "K-2"), "range": "endpoint_unknown"})
    assert kept(by, "a") == ["unsupported"]


def test_21_an_author_the_owners_undo_keeps_as_a_product_is_no_support_because_the_later_check_takes_that_link_out_of_range():
    kept_as_product = book("p", "enriched", type_="person", object_id="prod", retype_held="undone")      # `keep_links` judges it by its kept type
    by, held, _ = judge(book("a"), kept_as_product, edge("l1", "authored_by", "a", "p"), edge("l2", "cites", "a", "K-3"))      # (b): the author and a citation
    assert kept(by, "a") == ["unsupported"]
    by, held, _ = judge(book("a"), book("p", "enriched", type_="person", object_id="ann", retype_held="undone"),
                        edge("l1", "authored_by", "a", "p"), edge("l2", "cites", "a", "K-3"))          # kept as a person: the link stands
    assert kept(by, "a") == [None]


def test_21_the_logged_link_check_agrees_with_the_stored_draft_when_the_hold_judges_label_links_by_the_retyped_books_type(tmp_path, capsys):
    from test_amendment6_retype import again, latest_draft
    from staged_support import links as links_, roots as roots_
    lake, data, tmp = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    again(lake, data, tmp, capsys, roots_(obj("o1", "product", TITLE, TITLE)), links_(), name="a")
    label = next(k for k, v in latest_draft(data)["given"]["labels"].items() if v == lake_id_of(data, TITLE) or type_of_id(data, v) == TITLE)
    out, err = again(lake, data, tmp, capsys,
                     roots_(obj("o1", "publication", TITLE, TITLE, match=label), obj("o3", "person", AUTHOR, f"By {AUTHOR}"),
                            obj("o5", "organization", ORG, ORG)),
                     links_(link("l2", "authored_by", label, "o3", f"By {AUTHOR}"), link("l3", "published_by", label, "o5", ORG)), name="b")
    draft = latest_draft(data)
    ranges = [i["range"] for i in draft["items"] if i["kind"] == "link" and not i.get("dropped")]
    checked = next(line for line in err.splitlines() if "LINKS_CHECKED" in line)
    assert ranges.count("ok") == 2 and "ok=2 out_of_range=0" in checked.replace("links=2 ", "")       # as stored: the hold judged both links by the book's new type
    assert type_of(data, TITLE) == "publication"


def type_of_id(data, object_id):
    row = rows(data, "SELECT name FROM idx_objects WHERE object_id=?", (object_id,))
    return row[0]["name"] if row else None


def test_21_the_backfills_logged_link_check_agrees_with_the_stored_draft_for_links_that_name_the_retyped_book_by_its_label(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        link("b2", "authored_by", names[TITLE], names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", names[TITLE], names[ORG], ORG))
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    stored = [i["range"] for i in draft["items"] if i["kind"] == "link" and not i.get("dropped")]
    line = next(l for l in err.splitlines() if "LINKS_CHECKED" in l)
    assert f"ok={stored.count('ok')} out_of_range={stored.count('out_of_range')}" in line and type_of(data, TITLE) == "publication"
