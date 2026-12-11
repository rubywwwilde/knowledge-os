"""SPEC-069 amendment 38, AC-32 (injected): a given name alone joins the one known person whose full name holds it, and two people who
could share it stay apart. `matching.decide` on the staged route (`compat`), the same function the Harness route and, through
`fillpolicy`, the fill use. Invented names only."""

import pytest

from kos_graph.extraction import givenname, matching, prompt as prompt_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import normalise
from kos_graph.harness import passes
from kos_graph.store import Store

from extraction_support import obj, registry_base

REG = registry_base()


@pytest.fixture
def index(tmp_path):
    s = Store.open(tmp_path / "d")
    yield ObjectIndex(s)
    s.close()


def person(index, name, given=None, aliases=(), owner=False, type_="person"):
    known = index.add_object(type_, name, list(aliases), run="r0", owner=owner)
    if given:                                     # as the run sets it: the key of the item's `given`
        index.set_given(known.object_id, givenname.given_key_of({"name": name, "given": given}))
    return known.object_id


def item(name, given=None, type_="person", ident="o1", match="new"):
    out = {**obj(ident, type_, name, name, match=match), "quote_found": True}
    if given is not None:
        out["given"] = given
    return out


def decide(index, items, text=None):
    if text is None:
        text = " ".join(i["name"] for i in items)
    block = matching.build_candidates(index, [], normalise(text), None)
    return matching.decide(items, block, index, has_meeting=False, registry=REG, compat=True, text=text)


def one(index, it, text=None):
    return decide(index, [it], text)["o1"]


def test_i_a_given_name_alone_joins_the_one_full_name_holding_it(index):
    aliya = person(index, "Алия Нурланова", "Алия")
    d = one(index, item("Алия", "Алия"))
    assert (d.decision, d.layer, d.object_id, d.pairs) == ("enriched", "given_name", aliya, [])


def test_ii_a_full_name_joins_the_bare_given_name(index):
    bare = person(index, "Айгерим", "Айгерим")
    d = one(index, item("Айгерим Жумабаева", "Айгерим"))
    assert (d.decision, d.layer, d.object_id, d.unquoted) == ("enriched", "given_name", bare, False)


def test_iv_v_an_inflected_or_longer_word_makes_no_given_name_hit(index):
    person(index, "Алия Нурланова", "Алия")
    person(index, "Александр Петров", "Александр")
    assert one(index, item("Алию", "Алию")).layer != "given_name"
    d = one(index, item("Александра", "Александра"))
    assert d.layer != "given_name" and d.decision != "enriched"


@pytest.mark.parametrize("others", [[("Алия Сапарова", "Алия")], [("Сапарова Алия", "Алия")]])
def test_vi_a_second_full_name_in_the_store_refuses_the_pair(index, others):
    person(index, "Алия Нурланова", "Алия")
    for name, given in others:
        person(index, name, given)
    d = one(index, item("Алия", "Алия"))
    assert d.decision != "enriched" and d.given_refused == "second_full_name_in_store"


@pytest.mark.parametrize("text", ["Алия Сапарова прислала договор. Алия", "Сапарова Алия прислала договор. Алия"])
def test_vii_a_second_full_name_in_the_note_refuses_the_pair(index, text):
    person(index, "Алия Нурланова", "Алия")
    d = one(index, item("Алия", "Алия"), text=text)
    assert d.decision != "enriched" and d.given_refused == "second_full_name_in_note"


def test_vii_a_lower_case_word_before_the_name_is_no_second_full_name(index):
    aliya = person(index, "Алия Нурланова", "Алия")
    d = one(index, item("Алия", "Алия"), text="вчера мы виделись. Вчера Алия написала")
    assert (d.decision, d.object_id) == ("enriched", aliya)


def test_viii_two_bare_forms_refuse(index):
    person(index, "Алия Нурланова", "Алия")
    person(index, "Алия", "Алия")
    person(index, "Алия", "Алия")
    d = one(index, item("Алия", "Алия"))
    assert d.given_refused in ("bare_forms", "second_full_name_in_store") and d.layer != "given_name"


def test_x_a_bare_surname_never_joins(index):
    person(index, "Алия Нурланова", "Алия")
    d = one(index, item("Нурланова", "Нурланова"))
    assert d.layer != "given_name"


def test_xvi_a_surname_first_name_carries_its_given_name(index):
    aliya = person(index, "Сапарова Алия", "Алия")
    assert index.get(aliya).given_key == givenname.given_key_of({"given": "Алия", "name": "Сапарова Алия"})
    assert one(index, item("Сапарова", "Сапарова")).layer != "given_name"
    d = one(index, item("Алия", "Алия"))
    assert (d.decision, d.layer, d.object_id) == ("enriched", "given_name", aliya)


def test_xvii_a_bare_surname_without_a_given_name_is_not_joined(index):
    person(index, "Жумабаева")
    d = one(index, item("Жумабаева Айгерим", "Айгерим"))
    assert d.layer != "given_name"


def test_xviii_a_given_that_is_no_word_of_the_name_is_dropped():
    it = item("Алия Нурланова", "Алина")
    givenname.check_given(it, True)
    assert "given" not in it and it["given_invalid"] is True and givenname.given_key_of(it) is None


def test_xix_no_given_key_then_set_by_an_enriching_item(index):
    aliya = person(index, "Алия Нурланова")
    d = one(index, item("Алия", "Алия"))
    assert d.layer != "given_name" and d.given_refused == "no_given"
    assert index.set_given(aliya, givenname.given_key_of(item("Алия Нурланова", "Алия"))) == "set"
    d = one(index, item("Алия", "Алия"))
    assert (d.decision, d.layer, d.object_id) == ("enriched", "given_name", aliya)


def test_xix_round_4_a_later_different_given_sets_the_key_back_to_null_for_good(index):
    """The reader's round 4 (2026-12-10): a later item with another `given` makes the key null and `given_differs`; the first value is
    not kept, and no pair is made from then on, the first given name included."""
    aliya = person(index, "Алия Нурланова", "Алия")
    assert index.set_given(aliya, givenname.given_key_of(item("Алия Нурланова", "Нурланова"))) == "differs"
    row = index.conn.execute("SELECT given_key, given_differs FROM idx_objects WHERE object_id=?", (aliya,)).fetchone()
    assert row == (None, 1)
    assert index.set_given(aliya, givenname.given_key_of(item("Алия Нурланова", "Алия"))) is None      # for good
    assert index.get(aliya).given_key is None
    d = one(index, item("Алия", "Алия"))
    assert d.layer != "given_name" and d.decision != "enriched"


def test_xx_the_given_sentence_is_in_the_object_lines_and_not_in_the_backfill():
    sentence = 'For a person, give "given"'
    assert sentence in prompt_mod.PROMPT and sentence in prompt_mod.ROOTS_PROMPT and sentence in passes.OBJECT_LINE
    assert sentence not in prompt_mod.BACKFILL_PROMPT and sentence not in passes.BACKFILL_OBJECT_LINE


def test_xi_xii_the_owner_is_joined_only_by_an_alias(index):
    owner = person(index, "Dauren Alzhanov", None, ["Даурен Альжанов"], owner=True)
    assert one(index, item("Даурен", "Даурен")).layer != "given_name"
    index.add_alias(owner, "Даурен", "r1")
    d = one(index, item("Даурен", "Даурен"))
    assert (d.decision, d.object_id) == ("enriched", owner) and d.layer != "given_name"


def test_xiii_xiv_as_today(index):
    index.add_object("product", "Qadam", [], run="r0")
    d = one(index, item("Qadam AI", type_="product"))
    assert d.layer != "given_name"
    person(index, "Алия", "Алия")
    person(index, "Алия Нурланова", "Алия")
    assert one(index, item("Алия", "Алия")).decision == "unsure"


def test_xv_the_counts_name_no_one(index):
    person(index, "Алия Нурланова", "Алия")
    decisions = decide(index, [item("Алия", "Алия")])
    counts = matching.counts(decisions, [item("Алия", "Алия")])
    assert counts["by_given_name"] == 1 and counts["given_name_refused"] == 0


def test_iii_a_latin_given_name_joins_through_the_script_guard(index):
    aliya = person(index, "Алия Нурланова", "Алия")
    d = one(index, item("Aliya", "Aliya"))
    assert (d.decision, d.layer, d.object_id) == ("enriched", "given_name", aliya)


def test_vi_a_full_name_against_two_holders_of_its_given_name_is_refused(index):
    person(index, "Айгерим", "Айгерим")
    person(index, "Айгерим Сейтова", "Айгерим")
    d = one(index, item("Айгерим Жумабаева", "Айгерим"))
    assert d.layer != "given_name" and d.given_refused == "second_full_name_in_store"


# ---- review R5-1, B-1: the owner is counted in (b) and in the bare forms, and is never a pair's target

def test_b1_the_owners_given_name_is_not_joined_to_another_person_named_so(index):
    owner = person(index, "Dauren Alzhanov", None, ["Даурен Альжанов"], owner=True)
    other = person(index, "Даурен Касымов", "Даурен")
    text = "Даурен покажет архитектуру."
    d = one(index, item("Даурен", "Даурен"), text=text)
    assert not (d.decision == "enriched" and d.object_id == other) and d.given_refused == "second_full_name_in_store"
    block = matching.build_candidates(index, [], normalise(text), None)
    owner_label = next(label for label, oid in block.labels.items() if oid == owner)
    picked = matching.decide([item("Даурен", "Даурен", match=owner_label)], block, index, has_meeting=False, registry=REG, compat=True,
                             text=text)["o1"]
    assert not (picked.decision == "enriched" and picked.object_id == other) and picked.layer != "given_name"


def test_b1_a_bare_duplicate_of_the_owner_does_not_absorb_another_full_name(index):
    person(index, "Dauren Alzhanov", None, ["Даурен Альжанов"], owner=True)
    dup = person(index, "Даурен", "Даурен")                 # the owner made again as "Даурен"
    d = one(index, item("Даурен Касымов", "Даурен"), text="Даурен Касымов пришёл.")
    assert not (d.decision == "enriched" and d.object_id == dup) and d.given_refused == "second_full_name_in_store"


def test_b1_the_owner_alone_holding_the_word_reaches_no_one(index):
    person(index, "Dauren Alzhanov", None, ["Даурен Альжанов"], owner=True)
    d = one(index, item("Даурен", "Даурен"))
    assert d.layer != "given_name" and d.given_refused is None


def test_b1_a_bare_owner_form_counts_as_a_second_bare_form(index):
    person(index, "Алия Нурланова", "Алия")
    person(index, "Owner Invented", None, ["Алия"], owner=True)          # invented: the owner also known by the bare word
    person(index, "Алия", "Алия")
    d = one(index, item("Алия", "Алия"))
    assert d.layer != "given_name" and d.given_refused == "bare_forms"


# ---- review R5-1, S-1 (the orchestrator's call: base behaviour): a full name known exactly enriches onto it, a bare duplicate beside it

def test_s1_an_exact_full_name_enriches_onto_it_beside_a_bare_duplicate(index):
    person(index, "Айгерим", "Айгерим")
    full = person(index, "Айгерим Жумабаева", "Айгерим")
    d = one(index, item("Айгерим Жумабаева", "Айгерим"), text="Айгерим Жумабаева пришла.")
    assert (d.decision, d.object_id) == ("enriched", full) and d.layer != "given_name"


# ---- AC-32 on the fill: the same rule through the fill's policy, and the joined form becomes K's alias (R5-1 S-6)

def test_the_fill_joins_by_the_given_name_and_adds_the_form_as_an_alias(index):
    from kos_graph.inbox import fillpolicy
    from kos_graph.inbox.memindex import MemIndex
    aliya = person(index, "Алия Нурланова", "Алия")
    index.conn.commit()
    mem = MemIndex(index.store, REG)
    out = fillpolicy.decide([{**item("Алия", "Алия"), "key": "o1"}], mem, text="Алия пришлёт фотографии.")
    d = out.decisions["o1"]
    assert (d.decision, d.layer, d.object_id) == ("enriched", "given_name", aliya) and out.by_given_name == 1
    assert out.alias_forms["o1"] == ["Алия"] and out.aliases_not_added == 0
    refused = fillpolicy.decide([{**item("Алия", "Алия"), "key": "o1"}], MemIndex(index.store, REG),
                                text="Алия Сапарова прислала договор. Алия пришлёт фотографии.")
    assert refused.decisions["o1"].given_refused == "second_full_name_in_note" and refused.given_name_refused == 1


# ---- AC-32 through a run: the staged route and the Harness route write the pair, the alias and the given name (R5-1 S-7)

WEN_Q = "By Wen Okafor"


def _staged(lake, data, capsys, tmp, *items_, again=False):
    import json as _json
    from test_extraction_cli import CID, process
    (tmp / "r.json").write_text(_json.dumps({"items": list(items_)}, ensure_ascii=False))
    (tmp / "l.json").write_text('{"items": []}')
    return process(lake, data, capsys, "--passes", "staged", "--content-id", CID, *(["--again"] if again else []), "--answer-file",
                   f"roots:{tmp}/r.json", "--answer-file", f"links:{tmp}/l.json", "--today", "2027-02-01")


def _given_rows(data):
    from kos_graph.store import Store as _Store
    s = _Store.open(data, write=False)
    try:
        persons = s.q("SELECT object_id, name, given_key, given_differs, lake_id FROM idx_objects WHERE type_key='person' AND owner=0")
        forms = {p["name"]: sorted(r["form"] for r in s.q("SELECT form FROM idx_keys WHERE object_id=?", (p["object_id"],))) for p in persons}
        return persons, forms
    finally:
        s.close()


def test_a_staged_run_joins_by_the_given_name_and_writes_the_alias_and_the_key(tmp_path, capsys, monkeypatch):
    from test_extraction_cli import URL as _URL, NoteLake, run as cli_run
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = NoteLake(), str(tmp_path / "s"), tmp_path
    assert cli_run(["lake", "mark-test", "--url", _URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert cli_run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    code, out, err = _staged(lake, data, capsys, tmp, {**obj("o1", "person", "Wen Okafor", WEN_Q), "given": "Wen"})
    assert code == 0, err[-1500:]
    (p,), _ = _given_rows(data)
    assert p["given_key"] == "wen"
    code, out, err = _staged(lake, data, capsys, tmp, {**obj("o1", "person", "Wen", WEN_Q), "given": "Wen"}, again=True)
    assert code == 0, err[-1500:]
    persons, forms = _given_rows(data)
    assert len(persons) == 1 and "Wen" in forms["Wen Okafor"] and "by_given_name=1" in err
    assert "Wen" in [v["object"]["text"] for v in lake.t_get_object(persons[0]["lake_id"])["properties"] +
                     lake.t_get_object(persons[0]["lake_id"])["extraProperties"] for v in v_values(v)]


def v_values(prop):
    return prop["values"] if prop.get("name") == "Aliases" else []


def test_a_later_different_given_clears_the_key_through_a_run(tmp_path, capsys, monkeypatch):
    from test_extraction_cli import URL as _URL, NoteLake, run as cli_run
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = NoteLake(), str(tmp_path / "s"), tmp_path
    assert cli_run(["lake", "mark-test", "--url", _URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert cli_run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    assert _staged(lake, data, capsys, tmp, {**obj("o1", "person", "Wen Okafor", WEN_Q), "given": "Wen"})[0] == 0
    code, out, err = _staged(lake, data, capsys, tmp, {**obj("o1", "person", "Wen Okafor", WEN_Q), "given": "Okafor"}, again=True)
    assert code == 0 and "GIVEN_DIFFERS" in err and "Wen Okafor" not in err.split("GIVEN_DIFFERS", 1)[1].splitlines()[0]
    (p,), _ = _given_rows(data)
    assert (p["given_key"], p["given_differs"]) == (None, 1)


def test_the_harness_route_joins_by_the_given_name(tmp_path, capsys, monkeypatch):
    from harness_support import HARNESS_MODELS, items, process as harness_process
    from conftest import write_stand_models
    from test_extraction_cli import URL as _URL, NoteLake, run as cli_run
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, data = NoteLake(), str(tmp_path / "s")
    assert cli_run(["lake", "mark-test", "--url", _URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert cli_run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    code, out, err = harness_process(lake, data, capsys, tmp_path, {1: items({**obj("o1", "person", "Wen Okafor", WEN_Q), "given": "Wen"}),
                                                                   2: items(changed=False)})
    assert code == 0, err[-1500:]
    code, out, err = harness_process(lake, data, capsys, tmp_path, {1: items({**obj("o1", "person", "Wen", WEN_Q), "given": "Wen"}),
                                                                   2: items(changed=False)}, "--again")
    assert code == 0, err[-1500:]
    persons, forms = _given_rows(data)
    assert len(persons) == 1 and persons[0]["given_key"] == "wen" and "Wen" in forms["Wen Okafor"] and "by_given_name=1" in err
