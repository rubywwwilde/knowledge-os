"""SPEC-074 Amendment 6, AC-25 and AC-26: a release that narrows Product retypes, in place, the known Product a claim of its new type names;
links the new type does not fit are kept and offered as widenings; a retype is listed, undone and read in history. Checking runs
(`process`, `types apply --answer-dir`) with injected answers on invented data and a stub Lake that answers `set_type` as the app's tool.

The fixture's note is the module's invented agreement. Its full run, before the release, makes the Products "Harbour Works Agreement" (the
book-like object) and "ledger" (the decoy), the Person "Wen Okafor" and a Work "period Q1 2027" that is `about` the agreement."""

import json
from pathlib import Path

import pytest

from conftest import write_stand_models
from extraction_support import answer, link, obj
from harness_support import HARNESS_MODELS
from staged_support import links, roots
from test_extraction_cli import CID, URL, NoteLake, process, run
from test_types_backfill import BY, HEX, rows

from kos_graph.store import Store

PACK = Path(__file__).resolve().parents[1] / "registry" / "proposals" / "concept-and-publication.toml"
TITLE, LEDGER, AUTHOR, WORK = "Harbour Works Agreement", "ledger", "Wen Okafor", "period Q1 2027"
ORG = "Kestrel Shelving Ltd"      # SPEC-104 B9.1 (the middle rule): a Publication needs a publisher, or an author and a citation, so the note's supplier publishes it
PERIOD = "It covers the period Q1 2027."
TODAY = "2027-02-01"


@pytest.fixture(autouse=True)
def checking(monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")


def first_run(lake, data, tmp, capsys, title=TITLE):
    (tmp / "r.json").write_text(roots(obj("o1", "product", title, TITLE), obj("o2", "product", LEDGER, "read-only access to the ledger"),
                                      obj("o3", "person", AUTHOR, f"By {AUTHOR}"), obj("o4", "work", WORK, PERIOD), obj("o5", "organization", ORG, ORG)))
    (tmp / "l.json").write_text(links(link("l1", "about", "o4", "o1", PERIOD)))
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                             "--answer-file", f"links:{tmp}/l.json", "--today", TODAY)
    assert code == 0, (out, err[-2000:])


def stand(tmp_path, capsys, name="s", accept=True, title=TITLE):
    lake, data, tmp = NoteLake(), str(tmp_path / name), tmp_path / name
    tmp.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    first_run(lake, data, tmp, capsys, title)
    if accept:
        code, out, _ = run(["inbox", "add", "--data", data, "--from", str(PACK), *BY], lake, capsys)
        assert code == 0, out
        for n in range(1, 9):
            assert run(["inbox", "accept", "--data", data, "--entry", f"P-000{n}", *BY], lake, capsys)[0] == 0
    return lake, data, tmp


def preview(lake, data, capsys):
    code, out, _ = run(["types", "preview", "--data", data, "--json"], lake, capsys)
    assert code == 0, out
    return json.loads(out)


def apply(lake, data, capsys, *more, expected=0):
    digest = preview(lake, data, capsys)["digest"]
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", TODAY, *more],
                         lake, capsys)
    assert code == expected, (code, out, err[-2500:])
    return out, err


def lake_id_of(data, name):
    return rows(data, "SELECT lake_id FROM idx_objects WHERE name=?", (name,))[0]["lake_id"]


def type_of(data, name):
    return rows(data, "SELECT type_key FROM idx_objects WHERE name=?", (name,))[0]["type_key"]


def lake_types(lake, lake_id):
    return [lake.objs[t]["name"] for t in lake.objs[lake_id]["typeIds"]]


def labels(tmp, lake, data, capsys, monkeypatch):
    """Name -> label (and the KNOWN.tsv rows) as the Harness route's bundle gives them; its base labels are the direct block's."""
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp, HARNESS_MODELS, "harness-models.toml"))
    probe, empty = tmp / "probe", tmp / "empty"
    empty.mkdir()
    apply(lake, data, capsys, "--route", "harness", "--spend-cap", "0.5", "--answer-dir", str(empty), "--bundle-dir", str(probe),
          expected=7)
    known = (next(probe.iterdir()) / "backfill" / "1" / "KNOWN.tsv").read_text().splitlines()
    return {row.split("\t")[2]: row.split("\t")[0] for row in known[1:]}, known


def backfill(lake, data, tmp, capsys, *items_):
    ans = tmp / "ans"
    ans.mkdir(exist_ok=True)
    (ans / f"{HEX}.backfill.1.json").write_text(answer(*items_))
    return apply(lake, data, capsys, "--answer-dir", str(ans))


def set_type_writes(lake):
    return [c for c in lake.calls if c[0] == "set_type"]


@pytest.fixture
def retyped(tmp_path, capsys, monkeypatch):
    """AC-25 (ii): the backfill's Publication item whose `match` is the agreement's label retypes it, and its `authored_by` is written."""
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys)
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
                        link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", "b1", names[ORG], ORG))
    return dict(lake=lake, data=data, tmp=tmp, names=names, known=known, err=err)


def test_ac25_i_the_pack_narrows_product_and_the_preview_counts_it(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys)
    code, out, _ = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    entries = {e["name"]: e for e in json.loads(out)["entries"]}
    assert entries["Concept"]["narrows"] == ["product"] and entries["Publication"]["narrows"] == ["product", "work"]
    p = preview(lake, data, capsys)
    # SPEC-104 B2 (changed by design): Publication also narrows the bare Work, so the pairs are 3 and the pool holds the fixture's Work
    # object "period Q1 2027" with its two Products
    assert (p["narrows"], p["retype_pool"]) == (3, 3)
    assert {e["key"]: e.get("narrows") for e in p["release"]["entries"] if e["kind"] == "object_type"} == {
        "concept": ["product"], "publication": ["product", "work"]}


@pytest.mark.parametrize("narrows, reason", [('["nothing_here"]', "narrows_invalid"), ('["task"]', "narrows_invalid"),
                                             ('["thesis"]', "narrows_invalid"), ('["content"]', "narrows_invalid")])
def test_ac25_i_a_narrowing_of_an_unknown_key_a_subtype_its_own_key_or_a_type_made_by_code_is_refused(tmp_path, capsys, narrows, reason):
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    pack = tmp / "pack.toml"
    pack.write_text('format = "kos-graph.inbox-pack/1"\n\n[[entry]]\nkind = "object_type"\nlevel = "root"\nkey = "thesis"\nname = "Thesis"\n'
                    f'definition = "A long written argument."\nnarrows = {narrows}\n')
    code, out, err = run(["inbox", "add", "--data", data, "--from", str(pack), *BY], lake, capsys)
    assert code == 6 and f"reason={reason}" in err, (code, out, err[-800:])
    assert rows(data, "SELECT COUNT(*) AS n FROM inbox_entries")[0]["n"] == 0


def test_ac25_ii_a_backfill_item_retypes_the_product_in_place(retyped):
    data, lake, err = retyped["data"], retyped["lake"], retyped["err"]
    lid = lake_id_of(data, TITLE)
    assert lake_types(lake, lid) == ["Publication"] and len(set_type_writes(lake)) == 1
    assert type_of(data, TITLE) == "publication" and type_of(data, LEDGER) == "product"          # the decoy stays Product
    assert rows(data, "SELECT type_key FROM asrt_refs WHERE lake_id=?", (lid,))[0]["type_key"] == "publication"
    ledger = rows(data, "SELECT * FROM asrt_retypes")
    assert len(ledger) == 1
    r = ledger[0]
    assert (r["lake_id"], r["from_type"], r["to_type"], r["decided_by"], r["content_id"]) == (lid, "product", "publication", "rule", CID)
    assert r["release"] == 1 and r["entry"] and r["assertion_key"] and r["undone_at"] is None
    member = rows(data, "SELECT * FROM asrt_assertions WHERE key=?", (r["assertion_key"],))[0]
    assert (member["relation_key"], member["subject_id"], member["quote"], member["status"]) == ("publication", lid, TITLE, "current")
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='authored_by' AND status='current'")[0]["n"] == 1
    assert err.count("OBJECT_RETYPED") == 1 and "retyped=1" in err
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    b1 = next(i for i in draft["items"] if i["id"] == "b1")
    assert (b1["decision"], b1["retyped_from"]) == ("retyped", "product")


def test_ac25_iii_a_match_new_item_retypes_by_its_bare_form_hit(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys, title=f"The {TITLE}")          # the known Product has the article; the item does not
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE), link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", "b1", names[ORG], ORG))      # SPEC-104 B9: an item with no link is held, so it names its author
    assert "type_conflict=0" in err and type_of(data, f"The {TITLE}") == "publication" and len(set_type_writes(lake)) == 1
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE type_key='publication'")[0]["n"] == 1     # no new object


def test_ac25_iv_a_pick_of_the_person_is_still_a_type_conflict(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", AUTHOR, f"By {AUTHOR}", match=names[AUTHOR]))
    assert "type_conflict=1" in err and not set_type_writes(lake) and not rows(data, "SELECT * FROM asrt_retypes")


def test_ac25_xi_the_known_rows_say_may_be_and_the_backfill_sentence_ends_with_the_exception(retyped):
    from kos_graph.extraction import prompt as prompt_mod
    from kos_graph.harness import passes
    row = next(r for r in retyped["known"] if r.split("\t")[2] == TITLE)
    assert row.split("\t")[4] == "may be: Concept, Publication"
    assert not any("may be" in r for r in retyped["known"] if r.split("\t")[2] in (AUTHOR, "Owner Invented"))
    # SPEC-104 B2 (changed by design): the bare Work object the note names is marked for Publication only (Concept narrows Product alone)
    work_row = next(r for r in retyped["known"] if r.split("\t")[2] == WORK)
    assert work_row.split("\t")[4] == "may be: Publication"
    exception = 'The one exception is a known object whose line says "may be" a new type'
    assert exception in prompt_mod.BACKFILL_PROMPT and all(exception in passes.template(review=r, backfill=True) for r in (False, True))


def test_ac26_i_the_about_link_is_kept_and_offered_as_a_widening(retyped):
    data, err = retyped["data"], retyped["err"]
    about = rows(data, "SELECT * FROM asrt_assertions WHERE relation_key='about'")
    assert [a["status"] for a in about] == ["current"]
    assert "RETYPE_LINK_OUT_OF_RANGE" in err and "links=1" in err.split("RETYPE_LINK_OUT_OF_RANGE", 1)[1].splitlines()[0]
    entry = rows(data, "SELECT * FROM inbox_entries WHERE origin='code'")
    assert len(entry) == 1 and entry[0]["widens"] == "about" and json.loads(entry[0]["suggested_json"])["range"] == ["publication"]
    inst = rows(data, "SELECT * FROM inbox_instances WHERE entry_id=?", (entry[0]["entry_id"],))
    assert len(inst) == 1 and inst[0]["quote"] == PERIOD
    lake = retyped["lake"]
    work = lake_id_of(data, WORK)
    assert lake.objs[work]["props"] if "props" in lake.objs[work] else True       # the projected value stays (the Lake checks no range)


def test_ac26_i_a_reject_needs_the_lake_and_then_withdraws_with_history(retyped, capsys):
    data, lake = retyped["data"], retyped["lake"]
    entry = rows(data, "SELECT entry_id FROM inbox_entries WHERE origin='code'")[0]["entry_id"]
    code, out, err = run(["inbox", "reject", "--data", data, "--entry", entry, *BY], lake, capsys)
    assert code == 6 and "reason=lake_needed" in err
    assert rows(data, "SELECT status FROM inbox_entries WHERE entry_id=?", (entry,))[0]["status"] == "pending"
    from kos_graph.inbox import tools
    with pytest.raises(Exception) as caught:
        tools.call("inbox_reject", {"entry": entry, "by": "tester", "basis": "invented"}, data, "00000000-0000-7000-8000-000000000009")
    refusal = tools.refusal(caught.value)
    assert refusal["reason"] == "lake_needed" and "--mcp URL --test-lake" in refusal["command"]
    code, out, err = run(["inbox", "reject", "--data", data, "--entry", entry, "--mcp", URL, "--test-lake", *BY], lake, capsys)
    assert code == 0, (out, err[-1500:])
    about = rows(data, "SELECT * FROM asrt_assertions WHERE relation_key='about'")[0]
    assert about["status"] == "withdrawn"
    change = rows(data, "SELECT * FROM asrt_status_changes WHERE key=? AND new='withdrawn'", (about["key"],))[0]
    assert (change["reason"], change["entry"], change["basis"]) == ("widening_rejected", entry, "invented")
    code, out, _ = run(["history", "--url", URL, "--data", data, "--object", lake_id_of(data, WORK), "--as-of", TODAY, "--json"], lake, capsys)
    assert any(c["reason"] == "widening_rejected" for c in json.loads(out)["status_changes"])


def test_ac26_ii_iv_the_retype_is_listed_and_read_in_history(retyped, capsys):
    data, lake = retyped["data"], retyped["lake"]
    code, out, err = run(["retype", "list", "--data", data, "--json"], lake, capsys)
    row = json.loads(out)["retypes"][0]
    assert (row["name"], row["quote"], row["from"], row["to"]) == (TITLE, TITLE, "product", "publication")
    assert TITLE not in err
    lid = lake_id_of(data, TITLE)
    code, out, _ = run(["history", "--url", URL, "--data", data, "--object", lid, "--as-of", TODAY, "--json"], lake, capsys)
    h = json.loads(out)
    change = h["type_changes"][0]
    assert (change["from"], change["to"], change["content_id"], change["decided_by"]) == ("product", "publication", CID, "rule")
    assert change["assertion"] and change["run"]


def test_ac26_iii_an_undo_sets_the_type_back_withdraws_its_own_links_and_fixes_the_type(retyped, capsys):
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    lid = lake_id_of(data, TITLE)
    code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid], lake, capsys)
    assert code == 6 and "reason=by_missing" in err
    writes = len(set_type_writes(lake))
    code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, *BY, "--json"], lake, capsys)
    assert code == 0, (out, err[-1500:])
    answer_ = json.loads(out.strip().splitlines()[-1])
    assert answer_["links_withdrawn"] == 2 and sorted(answer_["links"], key=lambda x: x["class"]) == [
        {"class": "authored_by", "other": AUTHOR}, {"class": "published_by", "other": ORG}]      # SPEC-104 B9.1: the retype's two supporting links
    assert "RETYPE_UNDONE" in err and "links_withdrawn=2" in err and AUTHOR not in err
    assert len(set_type_writes(lake)) == writes + 1 and lake_types(lake, lid) == ["Product"]
    assert type_of(data, TITLE) == "product"
    r = rows(data, "SELECT * FROM asrt_retypes")[0]
    assert r["undone_at"] and r["undone_by"] == "tester" and r["undone_basis"] == "invented"
    member = rows(data, "SELECT status FROM asrt_assertions WHERE relation_key='publication'")[0]
    authored = rows(data, "SELECT key, status FROM asrt_assertions WHERE relation_key='authored_by'")[0]
    assert member["status"] == "withdrawn" and authored["status"] == "withdrawn"
    assert rows(data, "SELECT reason FROM asrt_status_changes WHERE key=? AND new='withdrawn'", (authored["key"],))[0]["reason"] == "retype_undone"
    code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, *BY], lake, capsys)
    assert code == 6 and "reason=already_undone" in err and len(set_type_writes(lake)) == writes + 1
    # a later claim of Publication attaches to the object the owner returned to Product, and its type stays
    (tmp / "ans2").mkdir()
    from kos_graph.inbox import fillpolicy  # noqa: F401
    from kos_graph.extraction.matching import Decision
    from kos_graph import retype
    from kos_graph.registry import compose_for_store
    store = Store.open(data, write=False)
    try:
        reg = compose_for_store(store, [], False, writing=False).registry
        st = retype.states_by_object(store)
        oid = rows(data, "SELECT object_id FROM idx_objects WHERE name=?", (TITLE,))[0]["object_id"]
        d = retype.settle(Decision("x", "enriched", "rule", oid), reg, "publication", "product", st[oid], False)
        assert (d.decision, d.retype_held) == ("enriched", "undone")
    finally:
        store.close()


def test_ac26_iii_an_undo_after_the_app_changed_the_type_is_refused(retyped, capsys):
    data, lake = retyped["data"], retyped["lake"]
    lid = lake_id_of(data, TITLE)
    org = next(k for k, o in lake.objs.items() if o.get("name") == "Organization" and "system:type" in o["typeIds"])
    lake.objs[lid]["typeIds"] = [org]
    writes = len(set_type_writes(lake))
    code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, *BY], lake, capsys)
    assert code == 6 and "reason=type_changed" in err and len(set_type_writes(lake)) == writes


def test_ac25_viii_an_object_the_app_retyped_is_read_back_as_the_owners_and_the_publication_item_does_not_join_it(tmp_path, capsys, monkeypatch):
    """SPEC-122 (AC-11): the app's type is read back as an owner row (Product to Organization) by the first apply, so the Publication item no longer
    reaches the entry's retype check (`RETYPE_SKIPPED`): it does not join the Organization and is dropped as a type conflict; nothing sets a type."""
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys)
    lid = lake_id_of(data, TITLE)
    org = next(k for k, o in lake.objs.items() if o.get("name") == "Organization" and "system:type" in o["typeIds"])
    lake.objs[lid]["typeIds"] = [org]
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE), link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", "b1", names[ORG], ORG))      # SPEC-104 B9: supported, so it would retype
    assert not set_type_writes(lake) and "RETYPE_SKIPPED" not in err and "type_conflict=1" in err
    (row,) = rows(data, "SELECT * FROM asrt_retypes")
    assert (row["lake_id"], row["decided_by"], row["from_type"], row["to_type"]) == (lid, "owner", "product", "organization")
    assert type_of(data, TITLE) == "organization" and lake_types(lake, lid) == ["Organization"]


def test_ac25_ix_the_owner_is_never_retyped(tmp_path, capsys, monkeypatch):
    from kos_graph import retype
    from kos_graph.extraction.matching import Decision
    from kos_graph.registry import compose_for_store
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    store = Store.open(data, write=False)
    try:
        reg = compose_for_store(store, [], False, writing=False).registry
        assert reg.narrows("publication") == ["product", "work"] and reg.narrowing_pair("publication", "product")        # SPEC-104 B2: and Work
        assert not reg.match_compatible("publication", "product", None, retypable=False)
        assert not retype.retypable(reg, "content", False) and not retype.retypable(reg, "product", True)
        d = retype.settle(Decision("x", "enriched", "rule", "o"), reg, "publication", "product", None, True)
        assert d.decision == "enriched"
    finally:
        store.close()


def test_ac25_vi_a_full_run_retypes_a_known_product_named_exactly_and_the_next_run_withdraws_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    lid = lake_id_of(data, TITLE)
    (tmp / "r2.json").write_text(roots(obj("o1", "publication", TITLE, TITLE), obj("o2", "product", LEDGER, "read-only access to the ledger"),
                                       obj("o3", "person", AUTHOR, f"By {AUTHOR}"), obj("o4", "work", WORK, PERIOD), obj("o5", "organization", ORG, ORG)))
    (tmp / "l2.json").write_text(links(link("l1", "about", "o4", "o1", PERIOD), link("l2", "authored_by", "o1", "o3", f"By {AUTHOR}"), link("l3", "published_by", "o1", "o5", ORG)))
    for n in range(2):
        code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--again", "--answer-file",
                                 f"roots:{tmp}/r2.json", "--answer-file", f"links:{tmp}/l2.json", "--today", TODAY)
        assert code == 0, (out, err[-2000:])
        assert lake_types(lake, lid) == ["Publication"] and rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE name=?", (TITLE,))[0]["n"] == 1
        about = rows(data, "SELECT status FROM asrt_assertions WHERE relation_key='about'")
        assert [a["status"] for a in about] == ["current"]                           # B-1: the press keeps the link, and so does the next run
        assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='publication' AND status='current'")[0]["n"] == 1
    assert len(set_type_writes(lake)) == 1 and len(rows(data, "SELECT * FROM asrt_retypes")) == 1
    assert rows(data, "SELECT COUNT(*) AS n FROM inbox_instances i JOIN inbox_entries e ON e.entry_id=i.entry_id WHERE e.origin='code'")[0]["n"] >= 1


# ---- round 6: the reviews of round 5

def lake_link(lake, subject, target):
    """The Lake's live values of `subject` that point at `target` (the projected link)."""
    return [r for r in lake.rels.get(subject, []) if r["value"] == target and not r["trashed"]]


def again(lake, data, tmp, capsys, roots_, links_, name="2"):
    (tmp / f"r{name}.json").write_text(roots_)
    (tmp / f"l{name}.json").write_text(links_)
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--again", "--answer-file",
                             f"roots:{tmp}/r{name}.json", "--answer-file", f"links:{tmp}/l{name}.json", "--today", TODAY)
    assert code == 0, (out, err[-2000:])
    return out, err


def latest_draft(data):
    return json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])


def full_roots(title_type="publication"):
    return roots(obj("o1", title_type, TITLE, TITLE), obj("o2", "product", LEDGER, "read-only access to the ledger"),
                 obj("o3", "person", AUTHOR, f"By {AUTHOR}"), obj("o4", "work", WORK, PERIOD), obj("o5", "organization", ORG, ORG))


def full_links():
    return links(link("l1", "about", "o4", "o1", PERIOD), link("l2", "authored_by", "o1", "o3", f"By {AUTHOR}"), link("l3", "published_by", "o1", "o5", ORG))


def test_ac26_i_the_lake_value_of_the_kept_link_stays(retyped):
    data, lake = retyped["data"], retyped["lake"]
    assert len(lake_link(lake, lake_id_of(data, WORK), lake_id_of(data, TITLE))) == 1


def test_ac26_iii_b2_the_next_full_run_after_an_undo_keeps_the_in_range_about_link(retyped, capsys):
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    lid, work = lake_id_of(data, TITLE), lake_id_of(data, WORK)
    code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, *BY], lake, capsys)
    assert code == 0, err[-1500:]
    writes = len(set_type_writes(lake))
    out, err = again(lake, data, tmp, capsys, full_roots(), full_links())
    items_ = {i["id"]: i for i in latest_draft(data)["items"]}
    assert (items_["o1"]["decision"], items_["o1"]["retype_held"]) == ("enriched", "undone")
    assert items_["l1"]["range"] == "ok" and items_["l2"]["range"] == "out_of_range"
    assert [a["status"] for a in rows(data, "SELECT status FROM asrt_assertions WHERE relation_key='about'")] == ["current"]
    assert len(lake_link(lake, work, lid)) == 1
    assert len(set_type_writes(lake)) == writes and lake_types(lake, lid) == ["Product"]
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE name=?", (TITLE,))[0]["n"] == 1
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='authored_by' AND status='current'")[0]["n"] == 0


def test_ac26_iii_the_fill_and_backfill_policy_attaches_a_held_item(retyped, capsys):
    data, lake, tmp, names = retyped["data"], retyped["lake"], retyped["tmp"], retyped["names"]
    lid = lake_id_of(data, TITLE)
    assert run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, *BY], lake, capsys)[0] == 0
    writes = len(set_type_writes(lake))
    # a backfill reads the note again only for a type missing for it, and none is after the release: the backfill's and the fill's policy
    # (`fillpolicy.decide`) is called directly on the store the undo left
    from kos_graph import retype
    from kos_graph.inbox.memindex import MemIndex
    from kos_graph.inbox import fillpolicy
    from kos_graph.registry import compose_for_store
    store = Store.open(data, write=False)
    try:
        reg = compose_for_store(store, [], False, writing=False).registry
        mem = MemIndex(store, reg)
        oid = rows(data, "SELECT object_id FROM idx_objects WHERE name=?", (TITLE,))[0]["object_id"]
        out = fillpolicy.decide([{**obj("b1", "publication", TITLE, TITLE), "quote_found": True, "key": "b1"}], mem, text=TITLE)
        d = out.decisions["b1"]
        assert (d.decision, d.object_id, d.retype_held) == ("enriched", oid, "undone") and not d.pairs
        assert retype.states_by_object(store)[oid][2]
    finally:
        store.close()
    assert len(set_type_writes(lake)) == writes


@pytest.mark.parametrize("command", ["retype", "undo"])
def test_b3_a_type_the_owner_added_in_the_app_is_never_overwritten(tmp_path, capsys, monkeypatch, command):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys)
    lid = lake_id_of(data, TITLE)
    app_type = "apptype1"
    lake.objs[app_type] = dict(next(o for o in lake.objs.values() if o.get("name") == "Organization" and "system:type" in o["typeIds"]),
                               name="Reading list")
    if command == "retype":
        lake.objs[lid]["typeIds"] = list(lake.objs[lid]["typeIds"]) + [app_type]
        before = list(lake.objs[lid]["typeIds"])
        names, _ = labels(tmp, lake, data, capsys, monkeypatch)
        out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE), link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", "b1", names[ORG], ORG))      # SPEC-104 B9: supported, so it would retype
        assert lake.objs[lid]["typeIds"] == before and not set_type_writes(lake)
        assert "RETYPE_SKIPPED" in err and "reason=type_changed" in err and not rows(data, "SELECT * FROM asrt_retypes")
    else:
        names, _ = labels(tmp, lake, data, capsys, monkeypatch)
        backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]), link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", "b1", names[ORG], ORG))      # SPEC-104 B9
        lake.objs[lid]["typeIds"] = list(lake.objs[lid]["typeIds"]) + [app_type]
        before, writes = list(lake.objs[lid]["typeIds"]), len(set_type_writes(lake))
        code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, *BY], lake, capsys)
        assert code == 6 and "reason=type_changed" in err
        assert lake.objs[lid]["typeIds"] == before and len(set_type_writes(lake)) == writes


def test_ac26_iii_an_undo_needs_its_basis_and_is_refused_in_the_trash(retyped, capsys):
    data, lake = retyped["data"], retyped["lake"]
    lid = lake_id_of(data, TITLE)
    writes = len(set_type_writes(lake))
    code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, "--by", "tester"], lake, capsys)
    assert code == 6 and "reason=basis_missing" in err
    lake.objs[lid]["trashed"] = True
    code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, *BY], lake, capsys)
    assert code == 6 and "reason=in_trash" in err and len(set_type_writes(lake)) == writes
    assert rows(data, "SELECT undone_at FROM asrt_retypes")[0]["undone_at"] is None


def test_ac26_i_defer_changes_nothing_and_accept_widens_with_no_new_assertion(retyped, capsys):
    data, lake = retyped["data"], retyped["lake"]
    entry = rows(data, "SELECT entry_id FROM inbox_entries WHERE origin='code'")[0]["entry_id"]
    before = rows(data, "SELECT key, status FROM asrt_assertions ORDER BY key")
    assert run(["inbox", "defer", "--data", data, "--entry", entry, *BY], lake, capsys)[0] == 0
    assert rows(data, "SELECT key, status FROM asrt_assertions ORDER BY key") == before
    assert run(["inbox", "reopen", "--data", data, "--entry", entry, *BY], lake, capsys)[0] == 0
    assert run(["inbox", "accept", "--data", data, "--entry", entry, *BY], lake, capsys)[0] == 0
    apply(lake, data, capsys, "--no-backfill")
    from kos_graph.registry import compose_for_store
    store = Store.open(data, write=False)
    try:
        reg = compose_for_store(store, [], False, writing=False).registry
        assert any(reg.compatible("publication", t) for t in reg.classes["about"].object_types)
    finally:
        store.close()
    assert rows(data, "SELECT key, status FROM asrt_assertions WHERE relation_key='about'") == \
        [r for r in before if r["key"] in {a["key"] for a in rows(data, "SELECT key FROM asrt_assertions WHERE relation_key='about'")}]


def test_ac26_i_after_a_reject_the_next_run_claims_nothing_and_a_later_retype_makes_no_entry(retyped, capsys):
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    entry = rows(data, "SELECT entry_id FROM inbox_entries WHERE origin='code'")[0]["entry_id"]
    assert run(["inbox", "reject", "--data", data, "--entry", entry, "--mcp", URL, "--test-lake", *BY], lake, capsys)[0] == 0
    out, err = again(lake, data, tmp, capsys, full_roots(), full_links())
    items_ = {i["id"]: i for i in latest_draft(data)["items"]}
    assert items_["l1"]["range"] == "out_of_range" and "widen" not in items_["l1"]
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='about' AND status='current'")[0]["n"] == 0
    assert rows(data, "SELECT COUNT(*) AS n FROM inbox_entries WHERE origin='code'")[0]["n"] == 1
    from kos_graph import widening
    store = Store.open(data)
    try:
        assert widening.propose(store, "r", None, "about", "range", "publication", []) is None      # rejected: never proposed again
    finally:
        store.close()


def test_ac26_i_code_widened_classes_never_make_an_entry(retyped):
    data = retyped["data"]
    assert not rows(data, "SELECT * FROM inbox_entries WHERE origin='code' AND widens IN ('mentioned_in','same_as','possibly_same_as')")
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='mentioned_in' AND status='current'")[0]["n"] >= 1


def test_ac25_x_the_same_note_again_commits_no_lake_event_and_a_later_product_item_joins_the_publication(retyped, capsys):
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    lid = lake_id_of(data, TITLE)
    out, err = again(lake, data, tmp, capsys, full_roots(), full_links(), name="x1")
    events = len(lake.event_log)
    out, err = again(lake, data, tmp, capsys, full_roots(), full_links(), name="x2")
    assert len(lake.event_log) == events
    out, err = again(lake, data, tmp, capsys, full_roots("product"), full_links(), name="x3")
    items_ = {i["id"]: i for i in latest_draft(data)["items"]}
    assert (items_["o1"]["decision"], items_["o1"]["object_id"]) == ("enriched", rows(data, "SELECT object_id FROM idx_objects WHERE lake_id=?", (lid,))[0]["object_id"])
    assert lake_types(lake, lid) == ["Publication"] and type_of(data, TITLE) == "publication"


def test_ac25_xii_the_index_follows_the_ledger_before_the_first_match(retyped, capsys):
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    store = Store.open(data)
    try:
        store.conn.execute("UPDATE idx_objects SET type_key='product' WHERE name=?", (TITLE,))        # as a stopped hand-off leaves it
        store.conn.commit()
    finally:
        store.close()
    assert type_of(data, TITLE) == "product"
    again(lake, data, tmp, capsys, full_roots(), full_links())
    assert type_of(data, TITLE) == "publication" and len(set_type_writes(lake)) == 1


def test_ac25_xiii_a_trashed_product_is_restored_and_then_retyped(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys)
    lid = lake_id_of(data, TITLE)
    lake.objs[lid]["trashed"] = True
    store = Store.open(data)
    try:
        store.conn.execute("INSERT INTO asrt_emptied (lake_marker, lake_id, run, batch_id, file, content_id, assertions, trashed_at) "
                           "VALUES (?,?,?,?,?,?,?,?)", (store.marker, lid, "r0", 1, "f", CID, 1, "2027-01-01T00:00:00Z"))
        store.conn.commit()
    finally:
        store.close()
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    calls = len(lake.calls)
    backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]), link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", "b1", names[ORG], ORG))      # SPEC-104 B9
    tools = [c[0] for c in lake.calls[calls:] if c[0] in ("restore", "set_type")]
    assert tools[:2] == ["restore", "set_type"] and not lake.objs[lid]["trashed"] and lake_types(lake, lid) == ["Publication"]


def released(tmp_path, capsys):
    """The stand after the pack's release with no backfill: its store and composed registry."""
    from kos_graph.registry import compose_for_store
    lake, data, tmp = stand(tmp_path, capsys)
    apply(lake, data, capsys, "--no-backfill")
    store = Store.open(data)
    return store, compose_for_store(store, [], False, writing=False).registry


def test_ac25_v_two_products_make_it_unsure_and_an_unquoted_pick_is_refused(tmp_path, capsys, monkeypatch):
    from kos_graph.extraction import matching
    from kos_graph.extraction.index import ObjectIndex
    from kos_graph.extraction.normalize import normalise
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    store, reg = released(tmp_path, capsys)
    try:
        index = ObjectIndex(store)
        a = index.add_object("product", "Quiet Ledger", [], run="r0")
        b = index.add_object("product", "Quiet Ledger", [], run="r0")
        text = "Quiet Ledger is a budgeting app."
        block = matching.build_candidates(index, [], normalise(text), None)
        it = {**obj("q1", "publication", "Quiet Ledger", text), "quote_found": True}
        d = matching.decide([it], block, index, has_meeting=False, registry=reg, compat=True, text=text)["q1"]
        assert d.decision == "unsure" and sorted(d.pairs) == sorted([a.object_id, b.object_id])
        label = next(lbl for lbl, oid in block.labels.items() if oid == a.object_id)
        other = "A budgeting app sells well."
        picked = {**obj("q2", "publication", "Quiet Ledger", other, match=label), "quote_found": True}
        d2 = matching.decide([picked], block, index, has_meeting=False, registry=reg, compat=True, text=other)["q2"]
        assert d2.decision != "retyped"
    finally:
        store.close()


def test_ac25_vii_a_fill_instance_with_one_strong_hit_on_a_product_is_retyped(tmp_path, capsys, monkeypatch):
    from kos_graph.inbox import fillpolicy
    from kos_graph.inbox.memindex import MemIndex
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    store, reg = released(tmp_path, capsys)
    try:
        oid = store.one("SELECT object_id FROM idx_objects WHERE name=?", (TITLE,))["object_id"]
        out = fillpolicy.decide([{**obj("f1", "publication", TITLE, TITLE), "quote_found": True, "key": "f1"}], MemIndex(store, reg),
                                text=TITLE)
        d = out.decisions["f1"]
        assert (d.decision, d.object_id, d.retyped_from) == ("retyped", oid, "product") and out.retyped == 1
    finally:
        store.close()
