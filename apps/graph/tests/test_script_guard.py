"""SPEC-069 amendment 25 (and SPEC-074's AC-19): the cross-script alias guard, a pick of a Person that fails it, `index check`, and the
order of `--all` by day (AC-18). Invented names and notes only."""

import hashlib
import json
import shutil
from types import SimpleNamespace

import pytest

from kos_graph import cli, log, registry
from kos_graph.extraction import commands as commands_mod, matching, model as model_mod, run as run_mod, scriptguard
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import normalise
from kos_graph.inbox import fill as fill_mod, fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

from extraction_support import StubReader, answer, make_note, obj, params, registry_base
from fakelake import FakeLake
from helpers import Env
from staged_support import hand_off as staged_hand_off, links, roots, staged_note

# ---- the guard's rule -------------------------------------------------------------------------------------------------------

KEPT = [("Asel Kenjebaeva", "Асель Кенжебаева"), ("Asel Kenzhebaeva", "Асель Кенжебаева"), ("Asel Kenzhebayeva", "Асель Кенжебаева"),
        ("Yerlan Satbaev", "Ерлан Сатбаев"), ("Yerlan Satbayev", "Ерлан Сатбаев"), ("Satbayev", "Ерлан Сатбаев"),
        ("E. Satbaev", "Ерлан Сатбаев"), ("Kenjebayev", "Кенжебаев"), ("Sanjar Temirov", "Санжар Темиров"), ("Zhanna", "Жанна"),
        ("Janna", "Жанна"), ("Qasym", "Қасым"), ("Ilyas", "Ильяс"), ("Yulia", "Юлия"), ("Xenia", "Ксения"), ("Şynar", "Шынар"),
        ("Sh. Temirov", "Шынар Темиров"), ("Ch. Temirov", "Чингиз Темиров"), ("Moiseyev", "Моисеев"), ("Sergeyev", "Сергеев"),
        ("Andreyev", "Андреев"), ("Nazarbayev", "Назарбаев"), ("Aliyeva", "Алиева"), ("Erlan", "Ерлан Сатбаев")]
REFUSED = [("Erlan Satpaev", "Ерлан Сатбаев"), ("Erlan Satpayev", "Ерлан Сатбаев"), ("Satpaev", "Сатбаев"), ("Satbayev", "Сатпаев"),
           ("Berik Satbaev", "Ерлан Сатбаев")]


@pytest.mark.parametrize("form,name", KEPT)
def test_a_real_transliteration_passes(form, name):
    assert scriptguard.scripts_differ(form, name) and scriptguard.passes(form, name, [name])


@pytest.mark.parametrize("form,name", REFUSED)
def test_a_name_of_another_person_is_refused_with_no_edit_distance(form, name):
    assert scriptguard.scripts_differ(form, name) and not scriptguard.passes(form, name, [name])


def test_the_script_of_a_form_and_when_two_scripts_differ():
    assert [scriptguard.script_of(f) for f in ("Ерлан", "Erlan", "Ерлан Erlan", "42", "Ерлан 42", "ひらがな")] == [
        "cyrillic", "latin", "mixed", None, "cyrillic", "mixed"]
    assert scriptguard.scripts_differ("Erlan", "Ерлан") and not scriptguard.scripts_differ("Эрлан", "Ерлан")
    assert not scriptguard.scripts_differ("Erlan", "Ernar") and not scriptguard.scripts_differ("42", "Ерлан")   # a form with no letter
    assert scriptguard.scripts_differ("Ерлан Erlan", "Ерлан") and scriptguard.scripts_differ("Erlan", "Ерлан Erlan")   # mixed differs
    assert scriptguard.passes("42", "Ерлан", ["Ерлан"])


def test_variant_words_write_the_latin_key_plainly():
    assert scriptguard.variant_words("Şynar Qasym") == ["shinar", "kasim"]
    assert scriptguard.variant_words("Xenia Wolf") == ["ksenia", "volf"]
    assert scriptguard.variant_words("Yerlan Yuri") == ["erlan", "uri"]
    assert scriptguard.variant_words("Satbayev") == scriptguard.variant_words("Сатбаев") == ["satbaev"]
    assert scriptguard.variant_words("Café") == ["cafe"]       # any other diacritic is removed


def test_an_initial_is_one_letter_or_sh_or_ch_that_begins_a_word_of_the_form():
    assert scriptguard.passes("E. Satbaev", "Ерлан Сатбаев", ["Ерлан Сатбаев"])
    assert not scriptguard.passes("B. Satbaev", "Ерлан Сатбаев", ["Ерлан Сатбаев"])           # no word of it begins with b
    assert scriptguard.passes("Sh.", "Шынар", ["Шынар"]) and scriptguard.passes("Ch. Temirov", "Чингиз Темиров", ["Чингиз Темиров"])
    assert not scriptguard.passes("Sk. Temirov", "Чингиз Темиров", ["Чингиз Темиров"])       # only sh and ch besides one letter


def test_a_form_passes_when_it_meets_any_form_of_the_person_but_the_script_is_judged_against_the_name():
    forms = ["Ерлан Сатбаев", "Erlan Satbaev"]
    assert scriptguard.passes("Erlan Satbaev", "Ерлан Сатбаев", forms)
    assert not scriptguard.passes("Erlan Satpaev", "Ерлан Сатбаев", forms)
    assert scriptguard.passes("Erlan Satpaev", "Ерлан Сатбаев", [*forms, "Erlan Satpaev"])   # a form it meets: the stored one
    assert scriptguard.passes("Эрлан Сатпаев", "Ерлан Сатбаев", forms)                         # the same script: not judged here


def test_the_guard_covers_person_and_its_subtypes_only(tmp_path):
    ext = tmp_path / "client.toml"
    ext.write_text('format = "kos-graph.registry/1"\nversion = "0.1"\n\n[[object_type]]\nkey = "client"\nname = "Client"\nparent = "person"\n'
                   'aliases = []\nsince = "0.1"\nsystem = false\n')
    reg = registry.load_with_base([ext])
    assert scriptguard.is_person(reg, "person") and scriptguard.is_person(reg, "client") and scriptguard.is_person(None, "person")
    assert not scriptguard.is_person(reg, "organization") and not scriptguard.is_person(reg, "work") and not scriptguard.is_person(None, "client")


# ---- the alias plan and the pick, on an index ---------------------------------------------------------------------------------


@pytest.fixture
def index(tmp_path):
    s = Store.open(tmp_path / "d")
    yield ObjectIndex(s)
    s.close()


def add(index, type_key, name, aliases=(), **more):
    return index.add_object(type_key, name, aliases, run="r0", **more)


def item(ident, type_, name, match="new", aliases=(), quote="q", **more):
    return {**obj(ident, type_, name, quote, match=match, aliases=aliases), "quote_found": True, **more}


def plan(index, it, decision, taken=None, reg=None):
    refused = []
    allowed, kept = matching.alias_plan(index, it, decision, taken, reg or registry_base(), refused)
    return allowed, kept, refused


def test_a_new_persons_declared_aliases_are_judged_against_its_name(index):
    it = item("a", "person", "Ерлан Сатбаев", aliases=["Erlan Satpaev", "Yerlan Satbaev", "Yerlan Satbayev", "E. Satbaev", "Эрлан"])
    d = matching.Decision("a", "new", object_id="o1")
    allowed, kept, refused = plan(index, it, d)
    assert allowed == ["Yerlan Satbaev", "Yerlan Satbayev", "E. Satbaev", "Эрлан"] and kept == []
    assert refused == [{"form": "Erlan Satpaev", "reason": "script_mismatch"}]


def test_a_refused_form_is_counted_apart_from_the_kept_and_the_guard_runs_before_the_other_object_check(index):
    add(index, "person", "Ерлан Сатпаев")                                # holds the Latin key of "Erlan Satpaev"
    it = item("a", "person", "Ерлан Сатбаев", aliases=["Erlan Satpaev", "Yerlan Satbaev"])
    allowed, kept, refused = plan(index, it, matching.Decision("a", "new", object_id="o1"))
    assert allowed == ["Yerlan Satbaev"] and kept == [] and [r["form"] for r in refused] == ["Erlan Satpaev"]
    # a form that passes the guard and belongs to another object stays an amendment 22 refusal, not a script one
    add(index, "person", "Yerlan Satbaev Other")
    other = add(index, "person", "Yerlan Satbaev")
    allowed, kept, refused = plan(index, it, matching.Decision("a", "new", object_id="o2"))
    assert "Yerlan Satbaev" in kept and [r["form"] for r in refused] == ["Erlan Satpaev"]
    assert other.object_id


def test_an_enriching_persons_name_and_aliases_are_judged_against_the_known_persons_forms(index):
    known = add(index, "person", "Ерлан Сатбаев", ["Yerlan Satbaev"])
    it = item("a", "person", "Erlan Satpaev", match="K-0001", aliases=["Yerlan Satbayev"])
    allowed, kept, refused = plan(index, it, matching.Decision("a", "enriched", "model", known.object_id))
    assert allowed == ["Yerlan Satbayev"] and [r["form"] for r in refused] == ["Erlan Satpaev"]
    again = item("b", "person", "Yerlan Satbaev", aliases=[])                    # a form the object has: neither written nor counted
    assert plan(index, again, matching.Decision("b", "enriched", "rule", known.object_id)) == ([], [], [])


def test_an_alias_of_an_organization_is_judged_as_before_a_translated_name_is_legitimate(index):
    known = add(index, "organization", "Народный банк")
    it = item("a", "organization", "Halyk Bank", aliases=["Halyk"])
    allowed, kept, refused = plan(index, it, matching.Decision("a", "enriched", "model", known.object_id))
    assert allowed == ["Halyk Bank", "Halyk"] and refused == []
    new = item("b", "organization", "Народный банк Казахстана", aliases=["Halyk Bank of Kazakhstan"])
    assert plan(index, new, matching.Decision("b", "new", object_id="o9"))[0] == ["Halyk Bank of Kazakhstan"]


def test_a_person_subtype_and_the_owner(tmp_path):
    ext = tmp_path / "client.toml"
    ext.write_text('format = "kos-graph.registry/1"\nversion = "0.1"\n\n[[object_type]]\nkey = "client"\nname = "Client"\nparent = "person"\n'
                   'aliases = []\nsince = "0.1"\nsystem = false\n')
    reg = registry.load_with_base([ext])
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    it = item("a", "client", "Ерлан Сатбаев", aliases=["Erlan Satpaev"])
    allowed, kept, refused = plan(ix, it, matching.Decision("a", "new", object_id="o1"), reg=reg)
    assert allowed == [] and len(refused) == 1                                          # judged by the item's final type
    owner = add(ix, "person", "Даурен", ["я"], owner=True)
    mine = item("b", "person", "Я", match="K-0000")
    assert plan(ix, mine, matching.Decision("b", "enriched", "model", owner.object_id))[2] == []   # the owner's guard governs the owner
    s.close()


def block_of(index, mentions=(), text="", day=None):
    return matching.build_candidates(index, list(mentions), normalise(text), day)


def label_of(block, known):
    return next(k for k, v in block.labels.items() if v == known.object_id)


def two_satpaevs(index):
    satbaev = add(index, "person", "Ерлан Сатбаев", ["Yerlan Satbaev", "Yerlan Satbayev", "E. Satbaev"])
    satpaev = add(index, "person", "Ерлан Сатпаев")
    return satbaev, satpaev


def test_b14_b15_a_pick_of_the_other_person_is_not_taken_and_the_rule_hit_enriches(index):
    satbaev, satpaev = two_satpaevs(index)
    block = block_of(index, [("Erlan Satpaev", "person")])
    it = item("a", "person", "Erlan Satpaev", match=label_of(block, satbaev))
    d = matching.decide([it], block, index, has_meeting=False, registry=registry_base())["a"]
    assert (d.decision, d.layer, d.object_id, d.pairs) == ("enriched", "rule", satpaev.object_id, [])
    allowed, kept, refused = plan(index, it, d)
    assert allowed == ["Erlan Satpaev"] and kept == [] and refused == []                # the form Сатпаев gains; Сатбаев gets nothing


def test_a_refused_pick_with_no_rule_hit_is_unsure_with_a_pair_to_the_refused_pick(index):
    satbaev, _ = two_satpaevs(index)
    block = block_of(index, [("Erlan Satpaevich", "person")])
    it = item("a", "person", "Erlan Satpaevich", match=label_of(block, satbaev))
    d = matching.decide([it], block, index, has_meeting=False, registry=registry_base())["a"]
    assert d.decision == "unsure" and d.pairs == [satbaev.object_id] and d.object_id != satbaev.object_id


def test_a_refused_pick_with_two_rule_hits_is_unsure_with_a_pair_to_the_pick_and_each_hit(index):
    satbaev, satpaev = two_satpaevs(index)
    second = add(index, "person", "Другой человек", ["Erlan Satpaev"])
    block = block_of(index, [("Erlan Satpaev", "person")])
    it = item("a", "person", "Erlan Satpaev", match=label_of(block, satbaev))
    d = matching.decide([it], block, index, has_meeting=False, registry=registry_base())["a"]
    assert d.decision == "unsure" and set(d.pairs) == {satbaev.object_id, satpaev.object_id, second.object_id}


def test_a_pick_that_passes_the_guard_or_has_no_other_script_is_taken_as_before(index):
    satbaev, _ = two_satpaevs(index)
    block = block_of(index, [("Yerlan Satbayev", "person")])
    d = matching.decide([item("a", "person", "Yerlan Satbayev", match=label_of(block, satbaev), quote="Ерлан Сатбаев пришёл")], block, index,
                        has_meeting=False, registry=registry_base())["a"]          # amendment 28: the quote names the picked person
    assert (d.decision, d.layer, d.object_id) == ("enriched", "model", satbaev.object_id)
    d = matching.decide([item("b", "person", "Ерлан С.", match=label_of(block, satbaev), quote="Ерлан Сатбаев пришёл")], block, index,
                        has_meeting=False, registry=registry_base())["b"]
    assert d.decision == "enriched" and d.object_id == satbaev.object_id                  # the same script: not judged


def test_a_pick_of_an_organization_in_another_script_is_not_guarded(index):
    bank = add(index, "organization", "Народный банк")
    block = block_of(index, [("Halyk Bank", "organization")])
    d = matching.decide([item("a", "organization", "Halyk Bank", match=label_of(block, bank), quote="Народный банк одобрил")], block, index,
                        has_meeting=False, registry=registry_base())["a"]          # amendment 28: the quote names the picked organization
    assert (d.decision, d.layer, d.object_id) == ("enriched", "model", bank.object_id)


def test_the_picked_objects_type_decides_so_a_person_subtype_is_guarded(tmp_path):
    ext = tmp_path / "client.toml"
    ext.write_text('format = "kos-graph.registry/1"\nversion = "0.1"\n\n[[object_type]]\nkey = "client"\nname = "Client"\nparent = "person"\n'
                   'aliases = []\nsince = "0.1"\nsystem = false\n')
    reg = registry.load_with_base([ext])
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    satbaev = add(ix, "client", "Ерлан Сатбаев")
    block = block_of(ix, [("Erlan Satpaev", "client")])
    d = matching.decide([item("a", "person", "Erlan Satpaev", match=label_of(block, satbaev))], block, ix, has_meeting=False, registry=reg,
                        compat=True)["a"]
    assert d.decision == "unsure" and d.pairs == [satbaev.object_id]
    s.close()


# ---- the note runs ------------------------------------------------------------------------------------------------------------

BODY_B = ("Встреча.\n\nКлиент Erlan Satpaev пришёл.\n\nБухгалтер Ерлан Сатбаев и Асель Кенжебаева были тут.\n\n"
          "Yerlan Satbaev, Yerlan Satbayev, E. Satbaev, Asel Kenjebaeva, Asel Kenzhebayeva — так их пишут в письмах.")
Q_SAT, Q_ASEL = "Ерлан Сатбаев", "Асель Кенжебаева"
B_ITEMS = [obj("a", "person", "Ерлан Сатбаев", Q_SAT, aliases=["Erlan Satpaev", "Yerlan Satbaev", "Yerlan Satbayev", "E. Satbaev"]),
           obj("b", "person", "Асель Кенжебаева", Q_ASEL, aliases=["Asel Kenjebaeva", "Asel Kenzhebayeva"])]


def aliases_of(store, name):
    return [r["form"] for r in store.q("SELECT k.form FROM idx_keys k JOIN idx_objects o ON o.object_id=k.object_id "
                                       "WHERE o.name=? AND k.form_kind='alias' ORDER BY k.rowid", (name,))]


def line(err, block):
    return err.split(block)[1].split("\n")[0]


def test_ac18_i_the_single_run_refuses_the_cross_script_alias_keeps_the_others_and_counts_it(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    reader = StubReader()
    raw = make_note(reader, "b1", BODY_B, doc_type="note", people=["Ерлан Сатбаев"])
    capsys.readouterr()
    p = params(env.store, model_mod.InjectedSource([answer(*B_ITEMS)]), reader)
    outcome = run_mod.process_note(p, content_id="sha256:" + "b" * 64, note=raw, epoch=0, file="F", modified_at="2026-12-01T10:00:00Z")
    err = capsys.readouterr().err
    by = {i["id"]: i for i in outcome.draft["items"] if i["kind"] == "object"}
    assert by["a"]["alias_refused"] == [{"form": "Erlan Satpaev", "reason": "script_mismatch"}] and "aliases_kept" not in by["a"]
    assert by["a"]["alias_forms"] == ["Yerlan Satbaev", "Yerlan Satbayev", "E. Satbaev"]
    assert aliases_of(env.store, "Ерлан Сатбаев") == ["Yerlan Satbaev", "Yerlan Satbayev", "E. Satbaev"]
    assert aliases_of(env.store, "Асель Кенжебаева") == ["Asel Kenjebaeva", "Asel Kenzhebayeva"]
    assert "aliases_script_refused=1" in line(err, "MATCHES_DECIDED") and "aliases_kept=0" in line(err, "MATCHES_DECIDED")
    assert outcome.counts["aliases_script_refused"] == 1 and outcome.counts["aliases_kept"] == 0
    assert "aliases_script_refused=0" not in line(err, "MATCHES_DECIDED")
    run_mod.complete_handoff(p, outcome, env.enter([outcome.batch], run=outcome.run))
    assert "aliases_script_refused=1" in line(err + capsys.readouterr().err, "NOTE_RUN_FINISHED")
    assert outcome.draft["extractor_version"] == "2.14"


def test_ac19_the_staged_run_gives_the_same_decisions(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    reader = StubReader()
    raw = make_note(reader, "b2", BODY_B, doc_type="note", people=["Ерлан Сатбаев"])
    capsys.readouterr()
    p, outcome = staged_note(env, reader, raw, "sha256:" + "c" * 64, {"roots": roots(*B_ITEMS), "links": links()})
    err = capsys.readouterr().err
    by = {i["id"]: i for i in outcome.draft["items"] if i["kind"] == "object"}
    assert by["a"]["alias_refused"] == [{"form": "Erlan Satpaev", "reason": "script_mismatch"}]
    assert aliases_of(env.store, "Ерлан Сатбаев") == ["Yerlan Satbaev", "Yerlan Satbayev", "E. Satbaev"]
    assert "aliases_script_refused=1" in line(err, "MATCHES_DECIDED") and outcome.draft["extractor_version"] == "3.14"
    staged_hand_off(env, p, outcome)


def test_ac18_ii_after_a_and_b_the_pick_of_satbaev_for_erlan_satpaev_enriches_satpaev(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    reader = StubReader()
    q_a = "Ерлан Сатпаев"
    raw_b = make_note(reader, "b3", BODY_B, doc_type="note", people=["Ерлан Сатбаев"])
    raw_a = make_note(reader, "a3", "Встреча.\n\nКлиент Ерлан Сатпаев пришёл.", doc_type="note", people=[q_a])
    for raw, items, cid in ((raw_b, B_ITEMS, "b" * 64), (raw_a, [obj("a", "person", "Ерлан Сатпаев", q_a)], "a" * 64)):
        p = params(env.store, model_mod.InjectedSource([answer(*items)]), reader)
        o = run_mod.process_note(p, content_id="sha256:" + cid, note=raw, epoch=0, file="F", modified_at="2026-12-01T10:00:00Z")
        run_mod.complete_handoff(p, o, env.enter([o.batch], run=o.run))
    ix = ObjectIndex(env.store)
    satbaev = ix.all("person")[0]
    persons = len(ix.all("person"))
    block = block_of(ix, [("Erlan Satpaev", "person")])
    it = item("d", "person", "Erlan Satpaev", match=label_of(block, satbaev))
    d = matching.decide([it], block, ix, has_meeting=False, registry=env.reg)["d"]
    assert d.decision == "enriched" and d.layer == "rule" and ix.get(d.object_id).name == "Ерлан Сатпаев" and d.pairs == []
    allowed, _, refused = plan(ix, it, d, reg=env.reg)
    assert allowed == ["Erlan Satpaev"] and refused == [] and len(ix.all("person")) == persons


# ---- fill and backfill ---------------------------------------------------------------------------------------------------------


def mem_of(tmp_path, *people):
    s = Store.open(tmp_path / "m")
    ix = ObjectIndex(s)
    with s.tx():
        made = [ix.add_object("person", name, aliases, run="r0") for name, aliases in people]
    return s, MemIndex(s, registry.compose([registry.BASE_PATH], [])), made


def fitem(ident, name, aliases=(), match="new", type_="person", quote="q"):
    return {"id": ident, "key": f"b.{ident}", "kind": "object", "type": type_, "name": name, "aliases": list(aliases), "match": match,
            "quote": quote, "quote_found": True}


def test_a_fill_makes_a_new_person_with_the_passing_aliases_and_keeps_the_refused_one(tmp_path):
    s, mem, _ = mem_of(tmp_path)
    out = fillpolicy.decide([fitem("a", "Асель Кенжебаева", ["Asel Kenzhebaeva", "Erlan Satpaev"])], mem)
    assert out.alias_forms["b.a"] == ["Asel Kenzhebaeva"] and out.kept.get("b.a") == []
    assert out.refused["b.a"] == [{"form": "Erlan Satpaev", "reason": "script_mismatch"}] and out.aliases_script_refused == 1
    assert out.aliases_kept == 0
    s.close()


def test_a_fill_keeps_the_refused_form_of_an_enriched_person_in_the_draft_and_adds_nothing(tmp_path):
    s, mem, (satbaev,) = mem_of(tmp_path, ("Ерлан Сатбаев", ["Yerlan Satbaev"]))
    out = fillpolicy.decide([fitem("a", "Ерлан Сатбаев", ["Erlan Satpaev", "Yerlan Satbayev"])], mem)
    assert out.decisions["b.a"].object_id == satbaev.object_id and out.alias_forms["b.a"] == []
    assert out.refused["b.a"] == [{"form": "Erlan Satpaev", "reason": "script_mismatch"}]
    assert out.aliases_not_added == 1 and out.aliases_script_refused == 1                 # the passing form is the one not added
    s.close()


def test_a_backfill_pick_that_fails_the_guard_is_unsure_with_a_pair_and_no_form_is_added(tmp_path):
    s, mem, (satbaev,) = mem_of(tmp_path, ("Ерлан Сатбаев", ["Yerlan Satbaev"]))
    out = fillpolicy.decide([fitem("a", "Erlan Satpaev", ["Erlan"], match="K-0001")], mem, labels={"K-0001": satbaev.object_id},
                            shown=frozenset({satbaev.object_id}), model=True)
    d = out.decisions["b.a"]
    assert d.decision == "unsure" and d.pairs == [satbaev.object_id] and d.object_id != satbaev.object_id
    assert [f[0] for f in mem.objs[satbaev.object_id]["forms"]] == ["Ерлан Сатбаев", "Yerlan Satbaev"]
    taken = fillpolicy.decide([fitem("b", "Yerlan Satbayev", [], match="K-0001", quote="Yerlan Satbaev")], mem, labels={"K-0001": satbaev.object_id},
                              shown=frozenset({satbaev.object_id}), model=True)
    assert taken.decisions["b.b"].decision == "enriched" and taken.decisions["b.b"].layer == "model"
    s.close()


def test_a_backfill_pick_of_an_organization_is_not_guarded(tmp_path):
    s = Store.open(tmp_path / "m")
    ix = ObjectIndex(s)
    with s.tx():
        bank = ix.add_object("organization", "Народный банк", (), run="r0")
    mem = MemIndex(s, registry.compose([registry.BASE_PATH], []))
    out = fillpolicy.decide([fitem("a", "Halyk Bank", [], match="K-0001", type_="organization", quote="Народный банк")], mem, labels={"K-0001": bank.object_id},
                            shown=frozenset({bank.object_id}), model=True)
    assert out.decisions["b.a"].decision == "enriched" and out.decisions["b.a"].object_id == bank.object_id
    s.close()


# ---- index check ----------------------------------------------------------------------------------------------------------------


def run_cli(args, capsys):
    capsys.readouterr()
    code = cli.main(args, transport=FakeLake())
    out = capsys.readouterr()
    return code, out.out, out.err


def test_ac18_iv_index_check_lists_the_failing_alias_reads_only_and_changes_nothing(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    reader = StubReader()
    raw = make_note(reader, "b4", BODY_B, doc_type="note", people=["Ерлан Сатбаев"])
    p = params(env.store, model_mod.InjectedSource([answer(*B_ITEMS)]), reader)
    o = run_mod.process_note(p, content_id="sha256:" + "b" * 64, note=raw, epoch=0, file="F", modified_at="2026-12-01T10:00:00Z")
    run_mod.complete_handoff(p, o, env.enter([o.batch], run=o.run))
    satbaev = env.store.one("SELECT object_id, lake_id FROM idx_objects WHERE name='Ерлан Сатбаев'")
    env.store.close()
    copy = tmp_path / "copy"
    shutil.copytree(tmp_path / "store", copy)
    code, out, err = run_cli(["index", "check", "--data", str(copy)], capsys)
    clean = json.loads(out)
    assert code == 0 and clean["aliases_checked"] == 5 and clean["aliases_failing"] == 0 and clean["failing"] == []   # B's five cross-script aliases
    store = Store.open(copy)
    with store.tx():
        store.conn.execute("INSERT INTO idx_keys (object_id, form_kind, form, norm_key, latin_key, run) VALUES (?,?,?,?,?,?)",
                           (satbaev["object_id"], "alias", "Erlan Satpaev", "erlan satpaev", "erlan satpaev", "r0"))
    store.close()
    digest = hashlib.sha256((copy / "graph.sqlite").read_bytes()).hexdigest()
    code, out, err = run_cli(["index", "check", "--data", str(copy)], capsys)
    found = json.loads(out)
    assert code == 0 and found["aliases_checked"] == 6 and found["aliases_failing"] == 1 and out.count("\n") == 1
    assert found["failing"] == [{"object_id": satbaev["object_id"], "lake_id": satbaev["lake_id"], "form": "Erlan Satpaev"}]
    assert set(found) == {"run_id", "store_version", "aliases_checked", "aliases_failing", "failing"} and found["store_version"] >= 2
    assert "INDEX_CHECKED" in err and "aliases_checked=6" in err and "aliases_failing=1" in err and "Erlan" not in err
    assert hashlib.sha256((copy / "graph.sqlite").read_bytes()).hexdigest() == digest        # reads only


def test_index_check_without_a_store_is_refused_and_a_store_below_version_two_answers_zero(tmp_path, capsys):
    code, out, err = run_cli(["index", "check", "--data", str(tmp_path / "none")], capsys)
    assert code == 5 and "unreadable" in err
    from kos_graph.extraction import index_check
    assert index_check.check(SimpleNamespace(schema_version=1), None) == {"aliases_checked": 0, "aliases_failing": 0, "failing": []}


# ---- the order of --all -------------------------------------------------------------------------------------------------------------


class NotesClient:
    """A stand-in for the Lake client holding enriched notes: `{content ID: (note bytes, modifiedAt)}`."""

    def __init__(self, notes):
        self.notes = notes
        self.files = {f"F{n}": cid for n, cid in enumerate(notes, 1)}

    def list_objects(self, type_id):
        return [{"id": f, "trashed": False} for f in self.files]

    def processing(self, file_ids=None, content_ids=None):
        return {"versions": [{"fileId": f, "contentId": c, "state": "ready", "final": True} for f, c in self.files.items()
                             if (file_ids and f in file_ids) or (content_ids and c in content_ids)]}

    def read_note_page(self, content_id, offset, max_bytes, note_content_id=None):
        raw = self.notes[content_id][0]
        return {"found": True, "note": {"contentId": "sha256:" + hashlib.sha256(raw).hexdigest(), "epoch": 1}, "state": "ready",
                "final": True, "page": {"next": None}}, raw.decode()

    def get_object(self, object_id):
        return {"file": {"version": {"modifiedAt": self.notes[self.files[object_id]][1]}}}


def cid(letter):
    return "sha256:" + letter * 64


def test_ac18_iii_all_orders_by_day_with_the_files_date_when_a_note_has_no_document_date(tmp_path):
    env = Env(tmp_path, level=4)
    reader = StubReader()
    notes = {
        cid("d"): (make_note(reader, "nd", "Позже.\n\nТекст D."), "2026-12-05T09:00:00Z"),            # no date, its file's day is later
        cid("c"): (make_note(reader, "nc", "Дата.\n\nТекст C.", date="2026-12-02"), "2026-12-02T09:00:00Z"),
        cid("b"): (make_note(reader, "nb", "Дата.\n\nТекст B.", date="2026-12-01"), "2026-11-30T09:00:00Z"),
        cid("e"): (make_note(reader, "ne", "Без даты.\n\nТекст E."), "2026-12-01T23:59:00Z"),           # the same day as B, only a weak date
        cid("a"): (make_note(reader, "na", "Без даты.\n\nТекст A."), "2026-11-24T08:00:00Z"),           # no date anywhere: its file's date
    }
    p = params(env.store, None, reader, passes="staged")
    plan_ = commands_mod._plan(NotesClient(notes), SimpleNamespace(content_id=[], all=True), p, env.reg)
    assert [i.content_id for i in plan_] == [cid("a"), cid("b"), cid("e"), cid("c"), cid("d")]


def test_a_content_with_neither_date_comes_last_and_ties_end_by_content_id():
    from kos_graph.extraction.reference import day_order
    keys = [day_order(None, None, "z"), day_order("2026-12-01", None, "b"), day_order(None, "2026-12-01T00:00:00Z", "a"),
            day_order("2026-12-01", "2027-01-01T00:00:00Z", "a"), day_order(None, None, "c")]
    assert [k[2] for k in sorted(keys)] == ["a", "b", "a", "c", "z"] and sorted(keys)[0][1] == 0 and sorted(keys)[2][1] == 1


def test_the_fill_and_backfill_use_the_same_order():
    d = lambda doc, weak: {"reference": {"document_date": {"as_written": doc, "resolved": doc}, "modified_at": {"resolved": weak}}}  # noqa: E731
    keys = {"no_doc": fill_mod.sort_key(d(None, "2026-11-24T08:00:00Z"), "n"), "doc": fill_mod.sort_key(d("2026-12-01", None), "m"),
            "weak_same_day": fill_mod.sort_key(d(None, "2026-12-01T20:00:00Z"), "a"), "none": fill_mod.sort_key(d(None, None), "z")}
    assert sorted(keys, key=keys.get) == ["no_doc", "doc", "weak_same_day", "none"]


# ---- the owner and the script guard (defect D-1) ---------------------------------------------------------------------------------


def test_d1_a_pick_of_a_cyrillic_owner_admitted_only_through_an_alias_is_judged_by_the_script_guard(index):
    owner = add(index, "person", "Ержан Тестов", ["я"], owner=True)
    block = block_of(index)
    it = item("a", "person", "Bolat Nurov", match="K-0000", aliases=["Ержан Тестов"])
    d = matching.decide([it], block, index, has_meeting=False, registry=registry_base())["a"]
    assert d.decision == "unsure" and d.object_id != owner.object_id and d.pairs == [owner.object_id]     # refused, never enriches the owner
    allowed, kept, refused = plan(index, it, matching.Decision("a", "enriched", "model", owner.object_id))
    assert "Bolat Nurov" not in allowed and [r["form"] for r in refused][:1] == ["Bolat Nurov"]


def test_d1_a_first_person_word_or_an_owner_form_by_name_still_admits_the_pick_for_a_cyrillic_owner(index):
    owner = add(index, "person", "Ержан Тестов", ["я"], owner=True)
    block = block_of(index)
    for n, name in enumerate(["Me", "I", "Erzhan Testov", "Ержан Тестов"]):
        d = matching.decide([item(f"a{n}", "person", name, match="K-0000")], block, index, has_meeting=False,
                            registry=registry_base())[f"a{n}"]
        assert (d.decision, d.object_id) == ("enriched", owner.object_id), name
    allowed, _, refused = plan(index, item("m", "person", "Me", match="K-0000"), matching.Decision("m", "enriched", "model", owner.object_id))
    assert allowed == ["Me"] and refused == []


def test_d1_the_fill_and_backfill_policy_judges_an_alias_admitted_pick_too(tmp_path):
    s, mem, _ = mem_of(tmp_path, ("Ержан Тестов", ["я"]))
    ix = ObjectIndex(s)
    owner_id = next(iter(mem.objs))
    with s.tx():
        s.conn.execute("UPDATE idx_objects SET owner=1 WHERE object_id=?", (owner_id,))
    owner = ix.owner()
    out = fillpolicy.decide([fitem("a", "Bolat Nurov", ["Ержан Тестов"], match="K-0000"), fitem("b", "Me", match="K-0000")], mem,
                            labels={"K-0000": owner_id}, shown=frozenset({owner_id}), model=True, owner=owner)
    assert out.decisions["b.a"].decision == "unsure" and out.decisions["b.a"].object_id != owner_id
    assert out.decisions["b.b"].decision == "enriched" and out.decisions["b.b"].object_id == owner_id
    s.close()
