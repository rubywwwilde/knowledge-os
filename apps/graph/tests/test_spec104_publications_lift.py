"""SPEC-104 B11 (AC-36) and B12 (AC-37), and B9.8's decoy of AC-21: a held object and the merged model link that supports it no longer wait
on each other; a narrowing type a fill covered is still offered by the backfill to the known objects it narrows. The lantern case of AC-26 in
miniature, on the invented agreement of `test_amendment6_retype.py`: three Products (the agreement and "The fee" stand for the two books,
"The council" for the owner's planned guide) whose names stand in the note. Invented data only."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from extraction_support import answer, link, obj
from kos_graph.inbox import fill
from staged_support import links, proposal, roots
from test_amendment6_retype import AUTHOR, CID, ORG, PACK, TITLE, TODAY, apply, labels, lake_id_of, lake_types, preview, rows, run, \
    set_type_writes, type_of
from test_extraction_cli import NOTE, NoteLake, URL, process
from test_types_backfill import BY, HEX

ONE, TWO, GUIDE, TIMEOUT, LEDGER = TITLE, "The fee", "The council", "The default timeout", "ledger"      # names the note holds, so a pick passes the merge guard
Q_ONE, Q_TWO = TITLE, "The fee is EUR 14,200.50"
Q_GUIDE = "The council voted on 18 March."
Q_TIMEOUT = "The default timeout is 30 s, set in section 4."
Q_LEDGER = "read-only access to the ledger"
Q_THIRD = "Requests are limited to 500 requests per minute."
Q_TERM = "The harbour keeps quay 1 open for visiting boats."
OWNER = "Owner Invented"


@pytest.fixture(autouse=True)
def checking(monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")


def held_lines(err):
    return [line for line in err.splitlines() if "PUBLICATION_HELD" in line]


def finished(err):
    return [line for line in err.splitlines() if "NOTE_RUN_FINISHED" in line]


def lantern(tmp_path, capsys, name="lt", *, publication=True, concept=True, products=True, pack=None, link_proposals=()):
    """The note's full run before the release: the Products, the author and the publisher, model proposals of Publication (with a third
    book) and Concept (with a term) the fill will enter, and the model's link proposals `link_proposals` (`(name, from, to, quote)`).
    The pack is added and accepted. Returns the Lake, the store path and the working folder."""
    lake, data, tmp = NoteLake(), str(tmp_path / name), tmp_path / name
    tmp.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", OWNER, "--alias", "I"], lake, capsys)[0] == 0
    items_ = [obj("o4", "person", AUTHOR, f"By {AUTHOR}"), obj("o5", "organization", ORG, ORG)]
    if products == "one":                                       # only the first book is a known Product: a fill that retypes it leaves nothing to offer the backfill
        items_ += [obj("o1", "product", ONE, Q_ONE)]
    elif products:
        items_ += [obj("o1", "product", ONE, Q_ONE), obj("o2", "product", TWO, Q_TWO), obj("o3", "product", GUIDE, Q_GUIDE),
                   obj("o6", "product", TIMEOUT, Q_TIMEOUT), obj("o7", "product", LEDGER, Q_LEDGER)]
    if concept:
        items_ += [proposal("tc", "root", "Concept", "A term the text explains.", Q_TERM), obj("c2", "tc", "The harbour", Q_TERM)]
    if publication == "one":                                    # the model also names the first book as a Publication: the fill matches it to the Product
        items_ += [proposal("tp", "root", "Publication", "A book that exists.", Q_ONE), obj("c1", "tp", ONE, Q_ONE)]
    elif publication:
        items_ += [proposal("tp", "root", "Publication", "A book that exists.", Q_THIRD), obj("c1", "tp", "Third Notebook", Q_THIRD)]
    link_items = []
    for n, (lname, a, b, quote) in enumerate(link_proposals, 1):
        link_items += [proposal(f"lp{n}", "link", lname, f"{lname}.", quote), link(f"l{n}", f"lp{n}", a, b, quote)]
    (tmp / "r.json").write_text(roots(*items_))
    (tmp / "l.json").write_text(links(*link_items))
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                             "--answer-file", f"links:{tmp}/l.json", "--today", TODAY)
    assert code == 0, (out, err[-2000:])
    code, out, err = run(["inbox", "add", "--data", data, "--from", str(pack or PACK), *BY], lake, capsys)
    assert code == 0, out
    added = {e["place"]: e["entry"] for e in json.loads(out.strip().splitlines()[-1])["added"]}
    for place in sorted(added):                                # the pack's own order: Concept first, as the owner's release has it
        assert run(["inbox", "accept", "--data", data, "--entry", added[place], *BY], lake, capsys)[0] == 0
    return lake, data, tmp


CONCEPT_PACK = ('format = "kos-graph.inbox-pack/1"\n\n[[entry]]\nkind = "object_type"\nlevel = "root"\nkey = "concept"\nnarrows = ["product"]\n'
                'name = "Concept"\ndefinition = "A term the text explains."\n')


def kinds(p):
    """The object types (not the link classes) the preview's first backfill note is read for."""
    return [t for t in p["backfill"]["contents"][0]["types"] if t in ("concept", "publication", "initiative")] if p["backfill"]["contents"] else []


def coverage(data):
    return {r["type_key"]: r["how"] for r in rows(data, "SELECT type_key, how FROM reg_coverage")}


def known_marks(known):
    return {r.split("\t")[2]: r.split("\t")[4] for r in known[1:] if len(r.split("\t")) > 4}


def put_answer(tmp, *items_):
    ans = tmp / "ans"
    ans.mkdir(exist_ok=True)
    (ans / f"{HEX}.backfill.1.json").write_text(answer(*items_))
    return ans


def lantern_backfill(tmp_path, capsys, monkeypatch, name="lt"):
    """AC-26's order: the release's fill covers Publication and Concept for the note, a first backfill that gets no answer ends `not_done`
    (and gives the known rows), then the answers."""
    lake, data, tmp = lantern(tmp_path, capsys, name)
    apply(lake, data, capsys, "--no-backfill")
    assert coverage(data)["publication"] == "draft" and coverage(data)["concept"] == "draft"
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    return lake, data, tmp, names, known


# ---- AC-37: the lantern case in miniature ----------------------------------------------------------------------------------------


def test_37_a_fill_that_covered_publication_and_concept_still_has_the_backfill_offer_them_to_the_books(tmp_path, capsys, monkeypatch):
    lake, data, tmp = lantern(tmp_path, capsys)
    p = preview(lake, data, capsys)
    assert p["backfill"]["notes"] == 1 and p["backfill"]["calls"] == 1 and kinds(p) == ["concept", "publication"]
    apply(lake, data, capsys, "--no-backfill")
    assert coverage(data)["publication"] == "draft"          # the fill's rows
    p = preview(lake, data, capsys)
    assert p["backfill"]["notes"] == 1 and kinds(p) == ["concept", "publication"]      # the preview counts it as the apply will
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    marks = known_marks(known)
    for title in (ONE, TWO, GUIDE, TIMEOUT, LEDGER):
        assert marks[title] == "may be: Concept, Publication"        # the registry's order
    assert not marks.get(AUTHOR) and not marks.get(OWNER)
    assert coverage(data)["publication"] == "draft"                  # the backfill that was not done is retried like any missing type


def test_37_an_author_and_a_publisher_or_a_citation_retype_both_books_and_keep_their_links_and_the_guide_stays_a_product(
        tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, known = lantern_backfill(tmp_path, capsys, monkeypatch)
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]), obj("b2", "publication", TWO, Q_TWO, match=names[TWO]),
                     link("b3", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b4", "authored_by", "b2", names[AUTHOR], f"By {AUTHOR}"),
                     link("b5", "published_by", "b1", names[ORG], ORG), link("b6", "cites", "b2", "b1", Q_TWO))
    out, err = apply(lake, data, capsys, "--answer-dir", str(ans))
    assert type_of(data, ONE) == "publication" and type_of(data, TWO) == "publication" and type_of(data, GUIDE) == "product"
    assert lake_types(lake, lake_id_of(data, ONE)) == ["Publication"] and lake_types(lake, lake_id_of(data, TWO)) == ["Publication"]
    assert not held_lines(err) and err.count("OBJECT_RETYPED") == 2
    done = {r["relation_key"]: r["n"] for r in rows(data, "SELECT relation_key, COUNT(*) AS n FROM asrt_assertions WHERE status='current' "
                                                    "AND relation_key IN ('authored_by','published_by','cites') GROUP BY relation_key")}
    assert done == {"authored_by": 2, "published_by": 1, "cites": 1}        # in range, none dropped
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    assert not [i for i in draft["items"] if i["kind"] == "link" and i.get("dropped")]       # none dropped `out_of_range`
    assert coverage(data)["publication"] == "backfill" and coverage(data)["concept"] == "backfill"      # offered once
    assert preview(lake, data, capsys)["backfill"]["notes"] == 0


def test_37_an_author_alone_holds_both_books_and_a_guide_with_only_the_owner_as_author_is_held(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, known = lantern_backfill(tmp_path, capsys, monkeypatch)
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]), obj("b2", "publication", TWO, Q_TWO, match=names[TWO]),
                     obj("b7", "publication", GUIDE, Q_GUIDE, match=names[GUIDE]),
                     link("b3", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b4", "authored_by", "b2", names[AUTHOR], f"By {AUTHOR}"),
                     link("b8", "authored_by", "b7", names[OWNER], f"By {AUTHOR}"))
    out, err = apply(lake, data, capsys, "--answer-dir", str(ans))
    assert [type_of(data, t) for t in (ONE, TWO, GUIDE)] == ["product"] * 3 and not set_type_writes(lake)
    assert len(held_lines(err)) == 3 and all("kind=retype" in line for line in held_lines(err)) and "OBJECT_RETYPED" not in err
    assert not rows(data, "SELECT * FROM asrt_retypes")


def test_37_a_guide_the_answer_keeps_a_product_is_not_retyped_and_a_concept_is_judged_by_the_bar_alone(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, known = lantern_backfill(tmp_path, capsys, monkeypatch)
    ans = put_answer(tmp, obj("b1", "concept", TIMEOUT, Q_TIMEOUT, match=names[TIMEOUT]), obj("b2", "concept", LEDGER, Q_LEDGER, match=names[LEDGER]))
    out, err = apply(lake, data, capsys, "--answer-dir", str(ans))
    assert type_of(data, TIMEOUT) == "concept" and type_of(data, LEDGER) == "product" and type_of(data, GUIDE) == "product"
    assert "CONCEPT_BAR_CHECKED" in err and not held_lines(err)          # B9 is not consulted for Concept
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    assert next(i for i in draft["items"] if i["id"] == "b2")["dropped"] == "concept_bar"


def test_37_only_concept_fill_covered_reads_may_be_concept_and_a_non_narrowing_type_is_not_offered_again(tmp_path, capsys, monkeypatch):
    pack = tmp_path / "concept-only.toml"
    pack.write_text(CONCEPT_PACK)
    lake, data, tmp = lantern(tmp_path, capsys, "co", publication=False, pack=pack)
    apply(lake, data, capsys, "--no-backfill")
    assert coverage(data) == {"concept": "draft"}
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    assert known_marks(known)[ONE] == "may be: Concept"
    other = tmp_path / "initiative.toml"
    other.write_text('format = "kos-graph.inbox-pack/1"\n\n[[entry]]\nkind = "object_type"\nlevel = "root"\nkey = "initiative"\nname = "Initiative"\n'
                     'definition = "A named effort."\n')
    lake2, data2, tmp2 = NoteLake(), str(tmp_path / "ini"), tmp_path / "ini"
    tmp2.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data2, "--new-empty-lake"], lake2, capsys)[0] == 0
    assert run(["owner", "--data", data2, "--name", OWNER, "--alias", "I"], lake2, capsys)[0] == 0
    (tmp2 / "r.json").write_text(roots(obj("o1", "product", ONE, Q_ONE), proposal("ti", "root", "Initiative", "A named effort.", Q_THIRD),
                                       obj("c1", "ti", "Third Effort", Q_THIRD)))
    (tmp2 / "l.json").write_text(links())
    code, out, err = process(lake2, data2, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp2}/r.json",
                             "--answer-file", f"links:{tmp2}/l.json", "--today", TODAY)
    assert code == 0, (out, err[-1500:])
    code, out, _ = run(["inbox", "add", "--data", data2, "--from", str(other), *BY], lake2, capsys)
    assert code == 0, out
    for entry in {e["entry"] for e in json.loads(out.strip().splitlines()[-1])["added"]}:
        assert run(["inbox", "accept", "--data", data2, "--entry", entry, *BY], lake2, capsys)[0] == 0
    assert preview(lake2, data2, capsys)["backfill"]["notes"] == 0        # the fill covers it, and it narrows nothing
    apply(lake2, data2, capsys, "--no-backfill")
    assert coverage(data2) == {"initiative": "draft"} and preview(lake2, data2, capsys)["backfill"]["notes"] == 0


def test_37_a_note_whose_fill_covered_publication_but_holds_no_product_that_could_be_retyped_gets_no_backfill(tmp_path, capsys):
    pack = tmp_path / "concept-only-2.toml"
    pack.write_text(CONCEPT_PACK)
    lake, data, tmp = lantern(tmp_path, capsys, "np", publication=False, products=False, pack=pack)
    assert kinds(preview(lake, data, capsys)) == []         # (its link classes are read as ever)
    apply(lake, data, capsys, "--no-backfill")
    assert kinds(preview(lake, data, capsys)) == []


def test_37_max_calls_counts_the_reoffered_notes_and_an_older_preview_is_refused(tmp_path, capsys):
    lake, data, tmp = lantern(tmp_path, capsys, "mc")
    apply(lake, data, capsys, "--no-backfill")
    digest = preview(lake, data, capsys)["digest"]
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", TODAY,
                          "--max-calls", "0"], lake, capsys)
    assert code == 6 and "reason=backfill_over_limit" in err, (code, err[-800:])
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", "0" * 64, *BY, "--today", TODAY],
                         lake, capsys)
    assert code == 6 and "reason=preview_stale" in err


# ---- AC-36: a held object and the merged model link that supports it -----------------------------------------------------------

VARIANTS = {
    "inverse": dict(author=("Author of", True), publisher=("Publisher of", True)),
    "plain": dict(author=("Written by", False), publisher=("Issued by", False)),
}


def entry_of(data, lake, capsys, name):
    code, out, _ = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    return next(e["entry"] for e in json.loads(out)["entries"] if e["name"] == name)


def held_stand(tmp_path, capsys, monkeypatch, variant, concept=False):
    """The note's phase 1 holds the model's link proposals about the books and the guide; the release is applied without a backfill; a backfill
    answers the owner as the only author of both and a book with no second link: both are held as Products."""
    v = VARIANTS[variant]
    (aname, ainv), (pname, pinv) = v["author"], v["publisher"]
    swap = (lambda a, b: (a, b)) if ainv else (lambda a, b: (b, a))
    pairs = [(aname, *swap("o4", "o1"), f"By {AUTHOR}"), (aname, *swap("K-0000", "o3"), f"By {AUTHOR}"), (pname, *swap("o5", "o1"), ORG)]
    lake, data, tmp = lantern(tmp_path, capsys, variant, publication=False, concept=concept, link_proposals=pairs)
    apply(lake, data, capsys, "--no-backfill")
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    entries = {aname: entry_of(data, lake, capsys, aname), pname: entry_of(data, lake, capsys, pname)}
    merge = lambda name, into: run(["inbox", "merge", "--data", data, "--entry", entries[name], "--into", into, *BY,
                                    *(["--inverse"] if (ainv if name == aname else pinv) else [])], lake, capsys)      # noqa: E731
    return lake, data, tmp, names, entries, merge, (aname, pname)


def hold_both(lake, data, tmp, names, capsys):
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]), obj("b2", "publication", GUIDE, Q_GUIDE, match=names[GUIDE]),
                     link("b3", "authored_by", "b1", names[OWNER], f"By {AUTHOR}"), link("b4", "authored_by", "b2", names[OWNER], f"By {AUTHOR}"))
    return apply(lake, data, capsys, "--answer-dir", str(ans))


@pytest.mark.parametrize("variant", ["inverse", "plain"])
def test_36_a_held_book_lets_its_model_link_be_merged_and_the_release_fill_retypes_it_but_not_the_guide(tmp_path, capsys, monkeypatch, variant):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, variant)
    if variant == "inverse":
        code, out, err = merge(aname, "authored_by")                      # the books are still Products: refused
        assert code == 6 and "reason=inverse_does_not_fit" in err, (code, err[-600:])
    out, err = hold_both(lake, data, tmp, names, capsys)
    assert type_of(data, ONE) == "product" and type_of(data, GUIDE) == "product" and len(held_lines(err)) == 2
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    held = {i["name"]: i for i in draft["items"] if i["kind"] == "object" and i.get("held_type")}
    assert set(held) == {ONE, GUIDE} and all(i["held_type"] == "publication" and i["retype_held"] == "unsupported" for i in held.values())
    for name, into in ((aname, "authored_by"), (pname, "published_by")):
        code, out_, err = merge(name, into)
        assert code == 0, (name, err[-800:])                             # accepted now: the hold's candidate fits
        assert not set_type_writes(lake) and type_of(data, ONE) == "product"      # a merge writes nothing to the Lake
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "publication" and lake_types(lake, lake_id_of(data, ONE)) == ["Publication"]
    assert err.count("OBJECT_RETYPED") == 1
    assert type_of(data, GUIDE) == "product" and len(held_lines(err)) == 1 and "kind=retype" in held_lines(err)[0]
    kinds = {(r["relation_key"], r["status"]) for r in rows(data, "SELECT relation_key, status FROM asrt_assertions "
                                                              "WHERE relation_key IN ('authored_by','published_by')")}
    assert kinds == {("authored_by", "current"), ("published_by", "current")}
    owned = rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions a JOIN idx_objects o ON o.lake_id = a.subject_id WHERE o.name=? "
                       "AND a.relation_key='authored_by'", (GUIDE,))[0]["n"]
    assert owned == 0                                                     # the guide's link to the owner is left out
    assert json.loads(out.strip().splitlines()[-1])["fills"]["retyped"] == 1


def test_36_accepting_author_of_as_its_own_class_suggests_the_objects_as_they_are_and_lifts_no_hold(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse")
    hold_both(lake, data, tmp, names, capsys)
    code, out, err = run(["inbox", "accept", "--data", data, "--entry", entries[aname], "--key", "author_of", *BY], lake, capsys)
    assert code == 0, err[-800:]
    answer_ = json.loads(out.strip().splitlines()[-1])
    text = json.dumps(answer_)
    assert "publication" not in text.replace("Publication", "")
    apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "product" and not rows(data, "SELECT * FROM asrt_retypes")


def test_36_an_object_whose_latest_hold_is_followed_by_a_retype_by_other_means_has_no_candidate():
    from kos_graph import retype
    cands = {"o1": {"held_type": "publication", "held_as": "product", "item": {}, "draft": {}}}
    assert retype.candidate_type(cands, "o1", "product") == "publication"
    assert retype.candidate_type(cands, "o1", "publication") is None and retype.candidate_type(cands, "o2", "product") is None


def test_36_an_undone_retype_keeps_a_held_object_held_at_the_fill():
    from kos_graph.inbox import fill

    class Reg:
        def compatible(self, a, b):
            return a == b

        def narrowing_pair(self, a, b):
            return (a, b) == ("publication", "product")

    class Mem:
        owner_id = "own"
        retypes = {"o1": ("product", "publication", True)}              # the owner undid the retype
        objs = {"o1": {"type": "product"}}

        def type_of(self, object_id):
            return "product"

        def retype(self, *args):
            raise AssertionError("an undone object is not retyped")

    class Store:
        schema_version = 8

        def one(self, sql, args=()):
            return None

        def q(self, sql, args=()):
            held = {"items": [{"id": "b1", "key": "b1", "kind": "object", "type": "publication", "name": "One", "quote": "q", "object_id": "o1",
                               "decision": "enriched", "retype_held": "unsupported", "held_type": "publication", "held_as": "product"}],
                    "given": {"labels": {}}, "source": {"content_id": "c1", "note_content_id": "c1"}}
            return [{"draft_json": json.dumps(held)}]
    from types import SimpleNamespace
    from kos_graph import retype
    cands = retype.held_candidates(Store())
    plan = SimpleNamespace(content_id="c1", cands=cands.of_note("c1"))
    link = {"type": "authored_by", "from_key": "b1", "to_key": "L-1"}
    items, lifted_links, _ = fill.lifts(plan, [link], {"b1": "o1"}, Mem(), Reg(), 0)
    assert [(i["decision"], i.get("retype_held")) for i in items] == [("enriched", "undone")] and not lifted_links


# ---- AC-21, B9.8: someone else's planned work ---------------------------------------------------------------------------------

GUEST = (Path(__file__).resolve().parents[1] / "scenarios" / "publications" / "guest-plans.md").read_text(encoding="utf-8")
Q_WINTERS = "she plans a new book, with the working title The Salt Road Winters"


def test_21_guest_plans_note_names_the_work_and_its_author_in_the_quoted_words():
    flat = " ".join(GUEST.split())
    assert "Ines Harrow" in flat and "plans a new book, with the working title The Salt Road Winters" in flat and "not written a page" in flat


class Idx:
    types = {"own": "person", "ines": "person", "press": "organization"}

    def owner(self):
        return type("K", (), {"object_id": "own"})()

    def get(self, object_id):
        return type("K", (), {"type_key": self.types[object_id]})() if object_id in self.types else None


def winters(*extra_links, type_="publication"):
    from test_spec104_publications_hold import Reg, book, edge
    from kos_graph.extraction import batch
    items_ = [book("w", type_=type_, name="x"), *[edge(f"e{n}", t, "w", end) for n, (t, end) in enumerate(extra_links)]]
    items_[0]["name"] = "The Salt Road Winters"
    held, counts = batch.hold_publications(items_, Idx(), Reg(), labels={"K-1": "ines", "K-2": "press"})
    return items_[0], held, counts


def test_21_a_planned_work_of_another_person_the_model_types_product_stays_product_and_typed_publication_with_only_her_authorship_is_held():
    item, held, _ = winters(type_="product")
    assert item["type"] == "product" and not held                         # nothing is judged
    item, held, counts = winters(("authored_by", "K-1"))                  # B9.1: an author alone is no support, the gap B9.8 stated is closed
    assert item["type"] == "product" and item["type_held"] == "unsupported" and counts["publications_held"] == 1
    item, held, _ = winters(("published_by", "K-2"))                      # a publisher alone: supported by (a), the known limit (AC-40)
    assert item["type"] == "publication" and not held
    item, held, _ = winters(("authored_by", "K-1"), ("published_by", "K-2"))     # an author and a publisher: what B9 writes (the note's words are the definition's to guard)
    assert item["type"] == "publication" and not held


# ---- review of T-117: what the first build of B11.3 left open ------------------------------------------------------------------


def authored_in_lake(data, name):
    return rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions a JOIN idx_objects o ON o.lake_id = a.subject_id WHERE o.name=? "
                      "AND a.relation_key='authored_by' AND a.status='current'", (name,))[0]["n"]


def test_36_with_author_of_merged_alone_the_book_stays_held_and_its_link_is_left_out(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse")
    hold_both(lake, data, tmp, names, capsys)
    code, out, err = merge(aname, "authored_by")                          # the publisher's entry is not merged: an author alone is no support (B9.1)
    assert code == 0, err[-800:]
    out, err = apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "product" and type_of(data, GUIDE) == "product" and "OBJECT_RETYPED" not in err
    assert len(held_lines(err)) == 2 and not rows(data, "SELECT * FROM asrt_retypes") and not set_type_writes(lake)
    assert authored_in_lake(data, ONE) == 0 and authored_in_lake(data, GUIDE) == 0


def test_36_a_book_lifted_by_the_merged_links_is_written_once_and_so_is_each_link_the_held_draft_dropped(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse")
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]), obj("b2", "publication", GUIDE, Q_GUIDE, match=names[GUIDE]),
                     link("b3", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"),      # the same pair the merged "Author of" entry gives the fill
                     link("b4", "authored_by", "b2", names[OWNER], f"By {AUTHOR}"))
    apply(lake, data, capsys, "--answer-dir", str(ans))
    assert type_of(data, ONE) == "product"                                # an author alone: held, and the link dropped for the hold
    for name, into in ((aname, "authored_by"), (pname, "published_by")):
        assert merge(name, into)[0] == 0
    out, err = apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "publication"
    assert authored_in_lake(data, ONE) == 1                               # the merged link and the dropped copy are one assertion
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    pairs = [(i["type"], i["from_key"], i["to_key"]) for i in draft["items"] if i["kind"] == "link" and i.get("stage") == "fill"
             and not i.get("dropped")]
    assert len(pairs) == len({(t, a, b) for t, a, b in pairs}) == 2       # one authored_by and one published_by: no copy repeats a link the fill writes


class _Reg:
    object_types = {"product": SimpleNamespace(system=False), "publication": SimpleNamespace(system=False)}

    def compatible(self, a, b):
        return a == b

    def narrowing_pair(self, a, b):
        return (a, b) == ("publication", "product")


class _Mem:
    owner_id = "own"
    retypes: dict = {}
    objs = {"o1": {"type": "product"}, "p1": {"type": "person"}}

    def __init__(self):
        self.retyped = []

    def type_of(self, object_id):
        return self.objs[object_id]["type"]

    def retype(self, *args):
        self.retyped.append(args)


def _held_store(content_id, oid="o1", more=(), version=None):
    """A store whose one complete draft, of the note `content_id`, holds the book `oid` as a Product it asked to be a Publication for;
    `more` are the draft's other items (links the hold dropped)."""
    held = {"items": [{"id": "b1", "key": "b1", "kind": "object", "type": "publication", "name": "One", "quote": "q", "object_id": oid,
                       "decision": "enriched", "retype_held": "unsupported", "held_type": "publication", "held_as": "product"}, *more],
            "given": {"labels": {"K-9": "p1"}}, "source": {"content_id": content_id, "note_content_id": version or content_id}}
    return SimpleNamespace(schema_version=8, one=lambda sql, args=(): None, q=lambda sql, args=(): [{"draft_json": json.dumps(held)}])


def _plan(cands, links):
    labels = {"L1": "o1", "L2": "p1"}
    draft = {"given": {"labels": labels}, "items": []}
    plan = fill.FillPlan("c1", "n1", 1, "run", draft, "v", (), cands=cands)
    ctx = (draft, {}, {}, {}, set(), _Mem(), _Reg(), cands)
    a, b = fill._endpoint("L1", None, ctx), fill._endpoint("L2", None, ctx)
    item = {"id": "l1", "key": "k.l1", "kind": "link", "from": "L1", "to": "L2", "quote": "q", "quote_found": True}
    plan.links = [(item, cls, a, b) for cls in links]
    return plan, a


def test_36_a_held_book_a_merged_link_names_by_its_label_is_read_as_its_candidate_and_lifted():
    from kos_graph import retype
    cands = retype.held_candidates(_held_store("c1")).of_note("c1")
    plan, a = _plan(cands, ["authored_by"])
    assert a == {"tok": "L1", "type": "publication", "label": ("L1", "o1")}       # the endpoint carries the object, as an item key's does
    links, _, extra = fill.link_items(plan, [], 0)
    assert extra == {"L1": "o1"}
    mem = _Mem()
    items, lifted_links, _ = fill.lifts(plan, links, extra, mem, _Reg(), len(links))
    assert [(i["object_id"], i["decision"], i["type"]) for i in items] == [("o1", "retyped", "publication")] and mem.retyped


def test_36_a_held_book_of_another_notes_draft_is_not_lifted_by_this_notes_fill_and_its_link_is_out_of_range():
    from kos_graph import retype
    cands = retype.held_candidates(_held_store("c2"))                    # held in the draft of the note c2
    assert set(cands) == {"o1"} and cands["o1"]["content_id"] == "c2" and cands.of_note("c1") == {}
    plan, a = _plan(cands.of_note("c1"), ["authored_by"])               # the fill of the note c1
    assert a == {"tok": "L1", "type": "product"}                         # read as the Product it is: the class does not admit it
    assert fill.lifts(plan, [{"type": "authored_by", "from_key": "L1", "to_key": "L2"}], {"L1": "o1", "L2": "p1"}, _Mem(), _Reg(), 0)[0] == []
    other = _plan(cands.of_note("c2"), ["authored_by"])[0]
    assert len(fill.lifts(other, [{"type": "authored_by", "from_key": "L1", "to_key": "L2"}], {"L1": "o1", "L2": "p1"}, _Mem(), _Reg(), 0)[0]) == 1


def test_36_a_link_of_a_class_that_cannot_support_a_publication_does_not_lift_a_held_book():
    from kos_graph import retype
    cands = retype.held_candidates(_held_store("c1")).of_note("c1")
    plan, _ = _plan(cands, ["about"])
    for cls, lifted in (("about", 0), ("authored_by", 1), ("published_by", 1), ("cites", 1)):
        link = {"type": cls, "from_key": "L1", "to_key": "L2"}
        assert len(fill.lifts(plan, [link], {"L1": "o1", "L2": "p1"}, _Mem(), _Reg(), 0)[0]) == lifted, cls


def test_36_the_about_link_of_a_held_book_that_the_hold_dropped_is_written_once_the_lift_makes_it_a_publication(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse", concept=True)
    assert "The harbour" in names, sorted(names)
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]), obj("b2", "publication", GUIDE, Q_GUIDE, match=names[GUIDE]),
                     link("b3", "authored_by", "b1", names[OWNER], f"By {AUTHOR}"), link("b4", "authored_by", "b2", names[OWNER], f"By {AUTHOR}"),
                     link("b5", "about", "b1", names["The harbour"], Q_TERM))
    out, err = apply(lake, data, capsys, "--answer-dir", str(ans))
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    assert next(i for i in draft["items"] if i["id"] == "b5")["dropped"] == "publication_held"      # taken out by the hold
    for name, into in ((aname, "authored_by"), (pname, "published_by")):
        assert merge(name, into)[0] == 0
    assert not rows(data, "SELECT * FROM asrt_assertions WHERE relation_key='about' AND status='current'")
    apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "publication"
    about = rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions a JOIN idx_objects o ON o.lake_id = a.subject_id WHERE o.name=? "
                       "AND a.relation_key='about' AND a.status='current'", (ONE,))[0]["n"]
    assert about == 1                                                    # written after the lift, once


def test_37_the_preview_counts_the_backfill_the_apply_will_plan_after_a_fill_that_retypes_the_book(tmp_path, capsys, monkeypatch):
    pairs = [("Written by", "o1", "o4", f"By {AUTHOR}"), ("Issued by", "o1", "o5", ORG)]
    lake, data, tmp = lantern(tmp_path, capsys, "pv", publication="one", concept=False, products="one", link_proposals=pairs)
    apply(lake, data, capsys, "--no-backfill")                          # the release: the fill holds the book, as no link supports it yet
    assert type_of(data, ONE) == "product"
    for name, into in (("Written by", "authored_by"), ("Issued by", "published_by")):
        code, out_, err_ = run(["inbox", "merge", "--data", data, "--entry", entry_of(data, lake, capsys, name), "--into", into, *BY], lake, capsys)
        assert code == 0, out_[-700:]
    before = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "publication" and err.count("OBJECT_RETYPED") == 1       # the fill retypes the book
    after = preview(lake, data, capsys)                                                    # what the apply now plans, on the types the fill wrote
    assert before["backfill"]["notes"] == after["backfill"]["notes"] and before["backfill"]["contents"] == after["backfill"]["contents"]


def test_36_the_drafts_are_scanned_for_held_candidates_once_for_each_plan_and_never_again_by_a_fill(tmp_path, capsys, monkeypatch):
    from kos_graph import retype
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse")
    hold_both(lake, data, tmp, names, capsys)
    for name, into in ((aname, "authored_by"), (pname, "published_by")):
        assert merge(name, into)[0] == 0
    scans, plans = [], []
    original_scan, original_plan = retype.held_candidates, fill.plan_fills
    monkeypatch.setattr(retype, "held_candidates", lambda store: scans.append(1) or original_scan(store))
    monkeypatch.setattr(fill, "plan_fills", lambda *a, **k: plans.append(1) or original_plan(*a, **k))
    out, err = apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "publication" and json.loads(out.strip().splitlines()[-1])["fills"]["runs"] >= 1
    assert plans and len(scans) == len(plans)                            # one scan in each `plan_fills`; the fill that lifts reads the plan's, not the store's


def test_36_a_held_item_read_from_an_older_version_of_the_note_is_not_lifted_by_a_fill_of_a_newer_one():
    from kos_graph import retype
    cands = retype.held_candidates(_held_store("c1", version="c1:v1"))      # the hold was made on the first text of the note
    assert cands.of_note("c1:v1") and cands["o1"]["note_content_id"] == "c1:v1"
    assert cands.of_note("c1:v2") == {}                                       # a fill of the second text lifts nothing: the quote is of the first


# ---- review of T-117, round 2: the preview counts what the apply counts ------------------------------------------------------------


def test_37_the_preview_offers_the_backfill_what_the_apply_will_find_when_the_fill_makes_a_book_the_hold_keeps_a_product(tmp_path, capsys):
    lake, data, tmp = lantern(tmp_path, capsys, "pn", publication=True, concept=False, products=False)      # the note's third book is new, with no author
    before = preview(lake, data, capsys)
    apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, "Third Notebook") == "product"                         # held by the fill
    after = preview(lake, data, capsys)
    assert kinds(before) == kinds(after) and "publication" in kinds(before)     # the held book is a Product the backfill re-offers Publication to
    assert before["backfill"]["notes"] == after["backfill"]["notes"] == 1


def test_37_the_preview_counts_the_links_the_hold_leaves_out_and_the_held_retype_as_the_apply_does(tmp_path, capsys):
    pairs = [("Written by", "o1", "o4", f"By {AUTHOR}")]
    lake, data, tmp = lantern(tmp_path, capsys, "pa", publication="one", concept=False, products="one", link_proposals=pairs)
    apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "product"
    code, out_, err_ = run(["inbox", "merge", "--data", data, "--entry", entry_of(data, lake, capsys, "Written by"), "--into", "authored_by", *BY], lake, capsys)
    assert code == 0, out_[-700:]
    before = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, "--no-backfill")
    fills = json.loads(out.strip().splitlines()[-1])["fills"]
    after = preview(lake, data, capsys)
    assert type_of(data, ONE) == "product" and fills["links"] == 0              # an author alone: the book is held again and the link is left out
    assert before["from_draft"]["links"] == fills["links"] and before["from_draft"]["contents"][0]["links"] == 0
    assert before["backfill"]["contents"] == after["backfill"]["contents"]      # `authored_by` is not covered: the fill wrote no claim of it
    assert "authored_by" in before["backfill"]["contents"][0]["types"]
    assert before["from_draft"]["objects_matched"] == fills["enriched"] >= 1    # B9.5: a held retype counts `enriched`
    assert before["from_draft"]["objects_retyped"] == fills["retyped"] == 0


def test_36_an_edited_note_lifts_nothing_the_hold_sits_on_version_one_and_the_fill_reads_version_two():
    from kos_graph import retype
    cands = retype.held_candidates(_held_store("c1", version="c1:v1"))
    link = {"type": "authored_by", "from_key": "L1", "to_key": "L2"}
    extra = {"L1": "o1", "L2": "p1"}
    for version, lifted in (("c1:v1", 1), ("c1:v2", 0)):
        plan, a = _plan(cands.of_note(version), ["authored_by"])
        assert a["type"] == ("publication" if lifted else "product")             # version two reads the book as the Product it is
        assert len(fill.lifts(plan, [link], extra, _Mem(), _Reg(), 0)[0]) == lifted, version


def test_37_the_preview_and_the_apply_count_the_same_links_when_a_fill_lifts_a_held_book(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse", concept=True)
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]), obj("b2", "publication", GUIDE, Q_GUIDE, match=names[GUIDE]),
                     link("b3", "authored_by", "b1", names[OWNER], f"By {AUTHOR}"), link("b4", "authored_by", "b2", names[OWNER], f"By {AUTHOR}"),
                     link("b5", "about", "b1", names["The harbour"], Q_TERM))
    apply(lake, data, capsys, "--answer-dir", str(ans))
    for name, into in ((aname, "authored_by"), (pname, "published_by")):
        assert merge(name, into)[0] == 0
    before = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, "--no-backfill")
    fills = json.loads(out.strip().splitlines()[-1])["fills"]
    assert type_of(data, ONE) == "publication" and fills["links"] >= 3         # the merged links and the lifted copies of the ones the hold dropped
    f = before["from_draft"]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    written = [i for i in draft["items"] if i["kind"] == "link" and i.get("stage") == "fill" and not i.get("dropped")]
    assert f["links"] == fills["links"] == len(written) == sum(c["links"] for c in f["contents"])
    assert f["links_inverse"] == sum(1 for i in written if i.get("inverse"))
    assert (f["objects_matched"], f["objects_retyped"]) == (fills["enriched"], fills["retyped"])


def reversion(data, backfill_drafts):
    """Makes the drafts of the backfill (`backfill_drafts`) or the other complete drafts read as made on another text of the note."""
    from kos_graph.store import Store
    store = Store.open(data)
    try:
        with store.tx():
            for row in store.q("SELECT draft_id, draft_json FROM draft_drafts WHERE status='complete'"):
                draft = json.loads(row["draft_json"])
                if (draft.get("mode") == "backfill") == backfill_drafts:
                    draft["source"]["note_content_id"] += ":other"
                    store.conn.execute("UPDATE draft_drafts SET draft_json=? WHERE draft_id=?", (json.dumps(draft), row["draft_id"]))
    finally:
        store.close()


def merge_both(merge, aname, pname):
    for name, into in ((aname, "authored_by"), (pname, "published_by")):
        code, out_, err = merge(name, into)
        assert code == 0, (name, err[-600:])


def test_36_a_merge_is_judged_on_the_held_object_whatever_note_holds_the_instance_and_the_note_that_holds_the_hold_lifts_it(tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse")
    hold_both(lake, data, tmp, names, capsys)
    reversion(data, backfill_drafts=False)         # the instances stand in a draft of another text than the one the hold was made on (another note)
    merge_both(merge, aname, pname)                # accepted: the object's latest hold is read store-wide
    apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "publication"     # the fill of the note that holds the hold lifts it


def test_36_after_the_note_is_edited_a_merge_naming_the_held_book_is_accepted_and_the_fill_on_the_new_text_lifts_nothing_until_it_is_run_again(
        tmp_path, capsys, monkeypatch):
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse")
    hold_both(lake, data, tmp, names, capsys)
    reversion(data, backfill_drafts=True)          # the hold was made on the note's earlier text; the fill reads the current one
    merge_both(merge, aname, pname)
    out, err = apply(lake, data, capsys, "--no-backfill")
    assert type_of(data, ONE) == "product" and "OBJECT_RETYPED" not in err and not rows(data, "SELECT * FROM asrt_retypes")


# ---- review of T-117, round 5: two real notes (SPEC-104 B11.1 to B11.4) ----------------------------------------------------------

CID_Z = "sha256:" + "b" * 64
HEX_Z = CID_Z.split(":")[1]
NOTE_Z = NOTE.replace(b"topic: Harbour works,", b"topic: Harbour works, second note,", 1)      # another note text the reader accepts: only the topic of the header differs


class TwoNotesLake(NoteLake):
    """The Lake of `NoteLake` with a second file whose note has another text, so its run, its fill and its backfill are really another note's."""

    def __init__(self):
        super().__init__()
        self.files["F2"] = (CID_Z, "2027-01-16T09:30:00.000Z")

    def call_raw(self, tool, args):
        if args.get("contentId") != CID_Z:
            return super().call_raw(tool, args)
        self.calls.append((tool, dict(args)))
        offset = args.get("offset", 0)
        page = NOTE_Z[offset:offset + args["maxBytes"]]
        nxt = offset + len(page) if offset + len(page) < len(NOTE_Z) else None
        body = {"found": True, "note": {"contentId": "sha256:" + hashlib.sha256(NOTE_Z).hexdigest(), "bytes": len(NOTE_Z), "epoch": self.epoch},
                "state": self.state, "final": self.final, "page": {"offset": offset, "bytes": len(page), "next": nxt}}
        return {"content": [{"type": "text", "text": json.dumps(body)}, {"type": "text", "text": page.decode()}]}


def two_notes_stand(tmp_path, capsys, monkeypatch):
    """X and Z each get a full run before the pack. In both the model proposes "Author of" from the author to the first book (Z matches the
    book to the known Product and makes no Publication item); only X also proposes "Publisher of" from the publisher. The pack is accepted, the
    release is applied without a backfill, and the entries are read."""
    lake, data, tmp = TwoNotesLake(), str(tmp_path / "two"), tmp_path / "two"
    tmp.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", OWNER, "--alias", "I"], lake, capsys)[0] == 0
    base = [obj("o1", "product", ONE, Q_ONE), obj("o4", "person", AUTHOR, f"By {AUTHOR}"), obj("o5", "organization", ORG, ORG)]
    stands = {CID: (base, [("Author of", "o4", "o1", f"By {AUTHOR}"), ("Publisher of", "o5", "o1", ORG)]),
              CID_Z: (base[:2], [("Author of", "o4", "o1", f"By {AUTHOR}")])}
    for n, (cid, (items_, pairs)) in enumerate(stands.items()):
        link_items = []
        for k, (lname, a, b, quote) in enumerate(pairs, 1):
            link_items += [proposal(f"lp{k}", "link", lname, f"{lname}.", quote), link(f"l{k}", f"lp{k}", a, b, quote)]
        (tmp / f"r{n}.json").write_text(roots(*items_))
        (tmp / f"l{n}.json").write_text(links(*link_items))
        code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", cid, "--answer-file", f"roots:{tmp}/r{n}.json",
                                 "--answer-file", f"links:{tmp}/l{n}.json", "--today", TODAY)
        assert code == 0, (cid, out, err[-2000:])
    code, out, err = run(["inbox", "add", "--data", data, "--from", str(PACK), *BY], lake, capsys)
    assert code == 0, out
    added = {e["place"]: e["entry"] for e in json.loads(out.strip().splitlines()[-1])["added"]}
    for place in sorted(added):                                # the pack's own order, as `lantern` has it
        assert run(["inbox", "accept", "--data", data, "--entry", added[place], *BY], lake, capsys)[0] == 0
    apply(lake, data, capsys, "--no-backfill")
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    return lake, data, tmp, names


def assertion_notes(data, name, relation):
    """The contents whose current assertions of `relation` have the object `name` as subject."""
    return sorted({r["content_id"] for r in rows(data, "SELECT a.content_id FROM asrt_assertions a JOIN idx_objects o ON o.lake_id = a.subject_id "
                                                       "WHERE o.name=? AND a.relation_key=? AND a.status='current'", (name, relation))})


def test_36_two_notes_that_name_the_same_author_of_pair_lift_the_book_on_the_note_that_holds_it_and_leave_the_other_notes_link_and_coverage_out(
        tmp_path, capsys, monkeypatch):
    lake, data, tmp, names = two_notes_stand(tmp_path, capsys, monkeypatch)
    code, out, _ = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    named = {e["name"]: e for e in json.loads(out)["entries"]}
    joined = rows(data, "SELECT DISTINCT content_id FROM inbox_instances WHERE entry_id=? AND kind='link'", (named["Author of"]["entry"],))
    assert {r["content_id"] for r in joined} == {CID, CID_Z}                                     # the instances of the two notes join one entry
    ans = put_answer(tmp, obj("b1", "publication", ONE, Q_ONE, match=names[ONE]),                # only X's backfill holds the book: the owner is its only author
                     link("b3", "authored_by", "b1", names[OWNER], f"By {AUTHOR}"))
    out, err = apply(lake, data, capsys, "--answer-dir", str(ans), expected=7)                    # Z's backfill has no answer: it ends not done and covers nothing
    assert type_of(data, ONE) == "product" and len(held_lines(err)) == 1
    for name, into in (("Author of", "authored_by"), ("Publisher of", "published_by")):
        code, out_, err = run(["inbox", "merge", "--data", data, "--entry", entry_of(data, lake, capsys, name), "--into", into, *BY, "--inverse"],
                              lake, capsys)
        assert code == 0, (name, err[-800:])                                                     # accepted whatever note holds the instance
    assert not set_type_writes(lake) and type_of(data, ONE) == "product"
    before = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, "--no-backfill")
    fills = json.loads(out.strip().splitlines()[-1])["fills"]
    assert type_of(data, ONE) == "publication" and lake_types(lake, lake_id_of(data, ONE)) == ["Publication"]
    assert err.count("OBJECT_RETYPED") == 1 and len(rows(data, "SELECT * FROM asrt_retypes WHERE to_type='publication'")) == 1
    made = rows(data, "SELECT a.content_id, a.value FROM asrt_assertions a JOIN idx_objects o ON o.lake_id=a.subject_id WHERE o.name=? "
                      "AND a.relation_key='authored_by' AND a.status='current'", (ONE,))
    assert lake_id_of(data, AUTHOR) in {r["value"] for r in made} and {r["content_id"] for r in made} == {CID}   # the merged author is written, and only from X
    assert CID in assertion_notes(data, ONE, "authored_by") and CID_Z not in assertion_notes(data, ONE, "authored_by")
    covered = {(r["content_id"], r["type_key"]) for r in rows(data, "SELECT content_id, type_key FROM reg_coverage")}
    assert (CID, "authored_by") in covered and (CID_Z, "authored_by") not in covered              # Z's instance was out of range: its class is open for Z
    f = before["from_draft"]
    assert (f["objects_matched"], f["objects_retyped"], f["links"]) == (fills["enriched"], fills["retyped"], fills["links"])
    assert fills["retyped"] == 1 and sum(c["links"] for c in f["contents"]) == f["links"]
