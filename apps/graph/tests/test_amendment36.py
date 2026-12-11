"""SPEC-074 Amendment 5 (product decision 384, "Concept decided after the research"): the pack's Concept takes the owner's wording and
its bar; Product leaves out ideas, teachings and terms; a Concept is written only when the text names it as a term and either explains
it in its quoted sentence or uses it in two or more units of the note, checked by code on every route, in the fill and in the backfill;
an item below the bar stays in the draft as a candidate. Invented data only."""

import datetime as dt
import json
import tomllib
from pathlib import Path

import pytest

from kos_graph import log, registry as registry_mod
from kos_graph.extraction import conceptbar, stage_blocks
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.registry_view import DEFINITIONS, ModelView
from kos_graph.harness import inputs as harness_inputs
from kos_graph.store import Store

from extraction_support import StubReader, make_note, obj, registry_base
from helpers import Env, forbidden_strings
from harness_support import events, items, process as harness_process, stand  # noqa: F401
from staged_support import hand_off, links, proposal, roots, staged_note
from test_extraction_cli import QUOTE, last, run

PACK = Path(__file__).resolve().parents[1] / "registry" / "proposals" / "concept-and-publication.toml"
BY = ["--by", "tester", "--basis", "invented"]
CID = "sha256:" + "6" * 64
CONCEPT_EXT = '''format = "kos-graph.registry/1"
version = "0.1"

[[object_type]]
key = "concept"
name = "Concept"
parent = "thing"
aliases = []
since = "0.1"
system = false

[[object_type]]
key = "term"
name = "Term"
parent = "concept"
aliases = []
since = "0.1"
system = false
'''

# an invented teaching: one term explained, one used in two paragraphs, one section theme named once
EXPLAINED = "Quietwork is the practice of doing one task in silence until it is done."
USED_1 = "The students keep the Double Ledger every evening."
USED_2 = "On the facing page of the Double Ledger they write what they did."
THEME = "Steady Attention"
CALL = "Rest before you answer."
BODY = f"# Lantern notes\n\n{EXPLAINED}\n\n{USED_1}\n\n{USED_2}\n\n{THEME}\n\n{CALL}"


@pytest.fixture(autouse=True)
def _log():
    log.setup("00000000-0000-7000-8000-000000000036", 4, "test")


def concept_ext(tmp_path):
    path = tmp_path / "concept_ext.toml"
    path.write_text(CONCEPT_EXT)
    return path


def rows(data, sql, args=()):
    s = Store.open(data, write=False)
    try:
        return s.q(sql, args)
    finally:
        s.close()


# ---- the definitions --------------------------------------------------------------------------------------------------------

def test_the_packs_concept_takes_the_owners_wording_and_the_bar_in_one_sentence():
    doc = tomllib.loads(PACK.read_text(encoding="utf-8"))
    concept = next(e for e in doc["entry"] if e["key"] == "concept")
    text = concept["definition"]
    assert text.startswith("An idea, teaching or doctrine, principle or term that the text names and explains")
    assert "explains it in the quoted sentence or uses it as a term in two or more places" in text
    assert "not a common word, a call to the reader, a section's theme" in text
    assert len(text) <= 400
    assert concept["level"] == "root"                                         # one Concept root (the owner's first answer)
    assert not {"Term", "Teaching", "Термин", "Учение"} & set(concept["aliases"])    # left free for the owner's later subtypes


def test_product_leaves_out_ideas_teachings_principles_and_terms_on_every_route(tmp_path):
    line = DEFINITIONS["product"]
    assert line.endswith("; not an idea, teaching, principle or term that a text names or explains, nor a written work such as a book, "
                         "article or essay.")                       # SPEC-069 amendment 37 adds the written work
    view = ModelView(registry_base())
    assert f"- Product: {line}" in view.render()                              # the single run
    assert f"- Product: {line}" in stage_blocks.roots_registry(view)          # the staged roots pass
    env = Env(tmp_path)
    assert f"- Product: {line}" in harness_inputs.registry_text(ModelView(env.reg), env.store, None, False)     # the Harness


# ---- the bar in code --------------------------------------------------------------------------------------------------------

def test_a_term_is_held_by_its_key_its_latin_key_or_its_stems_in_one_sentence():
    assert conceptbar.holds("Мы говорили о кольце доверия вчера.", ["Кольцо доверия"])        # an inflected Cyrillic form
    assert conceptbar.holds("Its tessaren page.", ["Тессарен", "tessaren"])                     # an alias in another script
    assert not conceptbar.holds("The quietworkers left.", ["Quietwork"])                        # a whole word, not a part of one
    assert not conceptbar.holds("Кольца у нас нет. Доверия тоже.", ["Кольцо доверия"])         # the stems split over two sentences


def test_the_quote_explains_only_with_the_term_in_a_defining_position_and_more_words():
    assert conceptbar.explains(EXPLAINED, ["Quietwork"])                                       # at the start
    assert conceptbar.explains("The Lantern School is a school of thought.", ["Lantern School"])   # after one article
    assert conceptbar.explains("Valdis called it the tessaren, a word of his dialect.", ["tessaren"])   # an apposition
    assert conceptbar.explains("They named it **Quietwork** after the old custom.", ["Quietwork"])     # set off by emphasis
    assert conceptbar.explains("Кольцо доверия — это круг людей, которым доверяют.", ["Кольцо доверия"])    # Russian, a dash
    assert conceptbar.explains("Жол кодексі — ережелер жиынтығы, оны бәрі біледі.", ["Жол кодексі"])        # Kazakh, a dash
    assert not conceptbar.explains(THEME, ["Steady Attention"])               # only the term
    assert not conceptbar.explains(USED_1, ["Quietwork"])                     # a sentence without the term
    assert not conceptbar.explains("It holds that attention is trained like a hand.", ["attention"])   # a common word in prose
    assert not conceptbar.explains("# Quietwork is the practice of silence", ["Quietwork"])   # a heading line explains nothing


def test_a_unit_counts_only_where_the_term_is_used_as_a_term():
    assert conceptbar.used_in("Members renewed the Ember Accord in spring.", ["Ember Accord"])        # capitalised mid-sentence
    assert conceptbar.used_in("They spoke of the \u00abtessaren\u00bb at dawn.", ["tessaren"])           # in quotation marks
    assert conceptbar.used_in("Мы обсуждали sadvipra вчера.", ["sadvipra"])                           # another script
    assert conceptbar.used_in("The idea of saṃskāra returns here.", ["saṃskāra"])                     # diacritics
    assert not conceptbar.used_in("They say that patience grows slowly.", ["patience"])               # ordinary prose
    assert not conceptbar.used_in("Мы обсуждали доверие вчера.", ["доверие"])
    assert not conceptbar.used_in("# Steady Attention", ["Steady Attention"])                         # a heading is no unit


def test_the_bar_applies_to_concept_and_the_types_under_it_and_to_nothing_without_it(tmp_path):
    with_concept = registry_mod.load_with_base([concept_ext(tmp_path)])
    assert conceptbar.applies(with_concept, "concept") and conceptbar.applies(with_concept, "term")
    assert not conceptbar.applies(with_concept, "product") and not conceptbar.applies(registry_base(), "concept")
    item = {"kind": "object", "type": "product", "name": "Steady Attention", "aliases": [], "quote": THEME, "quote_found": True}
    assert conceptbar.apply([item], [THEME], registry_base()) == {"concepts": 0, "explained": 0, "used": 0, "candidates": 0}
    assert "bar" not in item and "dropped" not in item


def test_an_item_below_the_bar_becomes_a_candidate_and_one_above_keeps_its_basis(tmp_path):
    reg = registry_mod.load_with_base([concept_ext(tmp_path)])
    units = [EXPLAINED, USED_1, USED_2, THEME, CALL]
    a = {"kind": "object", "type": "concept", "name": "Quietwork", "aliases": [], "quote": EXPLAINED, "quote_found": True}
    b = {"kind": "object", "type": "term", "name": "Double Ledger", "aliases": [], "quote": "the Double Ledger", "quote_found": True}
    c = {"kind": "object", "type": "concept", "name": THEME, "aliases": [], "quote": THEME, "quote_found": True}
    d = {"kind": "object", "type": "concept", "name": "Lantern Rule", "aliases": [], "quote": "x", "quote_found": False}
    assert conceptbar.apply([a, b, c, d], units, reg) == {"concepts": 3, "explained": 1, "used": 1, "candidates": 1}
    assert a["bar"] == {"basis": "explained", "units": 1} and "dropped" not in a
    assert b["bar"] == {"basis": "used", "units": 2} and "dropped" not in b
    assert c["bar"] == {"basis": None, "units": 1}
    assert (c["dropped"], c["decision"], c["layer"]) == ("concept_bar", "candidate", "none")
    assert "bar" not in d                                     # a quote not found is the quote check's, not the bar's


def test_the_units_are_the_readers_fragments_inside_the_eligible_text():
    reader = StubReader()
    raw = make_note(reader, "units", BODY, title="Lantern notes")
    from kos_graph.extraction import note as note_mod
    read = note_mod.read_note_bytes(raw, reader)
    texts = conceptbar.unit_texts(read.eligible, read.fragments)
    assert sum(1 for t in texts if conceptbar.holds(t, ["double ledger"])) == 2
    assert conceptbar.paragraph_units(f"{USED_1}\n\n{USED_2}\n \n{THEME}") == [USED_1, USED_2, THEME]


# ---- a note run, staged and Harness -------------------------------------------------------------------------------------------

def test_a_staged_run_writes_the_concepts_that_meet_the_bar_and_keeps_the_rest_as_candidates(tmp_path, capsys):
    env = Env(tmp_path, extra_registry=[concept_ext(tmp_path)], level=4)
    reader = StubReader()
    raw = make_note(reader, "lantern", BODY, title="Lantern notes")
    answers = {"roots": roots(obj("c1", "concept", "Quietwork", EXPLAINED), obj("c2", "concept", "Double Ledger", "the Double Ledger"),
                              obj("c3", "concept", THEME, THEME)),
               "subtypes:concept": links(), "links": links()}          # Term under Concept brings the subtypes pass for Concept
    p, outcome = staged_note(env, reader, raw, CID, answers, file="F1")
    hand_off(env, p, outcome, today=dt.date(2026, 11, 12))
    made = {r["name"]: r["type_key"] for r in env.store.q("SELECT name, type_key FROM idx_objects WHERE type_key IN ('concept','term')")}
    assert made == {"Quietwork": "concept", "Double Ledger": "concept"}
    draft = json.loads(env.store.q("SELECT draft_json FROM draft_drafts")[0]["draft_json"])
    by_name = {i["name"]: i for i in draft["items"] if i["kind"] == "object"}
    assert by_name[THEME]["decision"] == "candidate" and by_name[THEME]["dropped"] == "concept_bar"
    assert by_name["Quietwork"]["bar"]["basis"] == "explained" and by_name["Double Ledger"]["bar"]["basis"] == "used"
    assert not any(o["name"] == THEME for o in env.lake.objs.values())       # nothing of the candidate reaches the Lake
    err = capsys.readouterr().err
    assert "[CONCEPT_BAR_CHECKED]" in err and "concepts=3 explained=1 used=1 candidates=1" in err


def test_the_harness_route_holds_its_concepts_to_the_same_bar(stand, capsys):  # noqa: F811
    lake, data, tmp = stand
    ext = concept_ext(tmp)
    answer = items(obj("c1", "concept", "Supplier", QUOTE), obj("c2", "concept", "Lantern Rule", QUOTE))
    code, out, err = harness_process(lake, data, capsys, tmp, {1: answer, 2: items(changed=False)}, "--registry", str(ext))
    assert code == 0 and last(out)["done"] == 1, err[-1500:]
    made = [r["name"] for r in rows(data, "SELECT name FROM idx_objects WHERE type_key='concept'")]
    assert made == ["Supplier"]
    [checked] = events(err, "CONCEPT_BAR_CHECKED")
    assert (checked["concepts"], checked["explained"], checked["candidates"]) == ("2", "1", "1")
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts")[0]["draft_json"])
    [rule] = [i for i in draft["items"] if i.get("name") == "Lantern Rule"]
    assert rule["decision"] == "candidate" and rule["bar"] == {"basis": None, "units": 0}


# ---- the release: the fill and the backfill --------------------------------------------------------------------------------

def test_the_fill_of_the_released_pack_writes_only_the_concepts_that_meet_the_bar(tmp_path, capsys):
    from types_support import cid
    from test_types_fill import apply, preview
    env = Env(tmp_path, level=4)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, "lantern", BODY, title="Lantern notes")
    r = roots(proposal("tc", "root", "Concept", "An idea.", EXPLAINED), obj("c1", "tc", "Quietwork", EXPLAINED),
              obj("c2", "tc", "Double Ledger", "the Double Ledger"), obj("c3", "tc", THEME, THEME))
    p, outcome = staged_note(env, reader, raw, cid(1), {"roots": r, "links": links()}, file="F1")
    hand_off(env, p, outcome)
    data = str(tmp_path / "store")
    env.store.close()
    lake = env.lake
    code, out, _ = run(["inbox", "add", "--data", data, "--from", str(PACK), *BY], lake, capsys)
    assert code == 0
    code, out, _ = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    for e in json.loads(out)["entries"]:
        c, o, _ = run(["inbox", "accept", "--data", data, "--entry", e["entry"], *BY], lake, capsys)
        assert c == 0, o
    pv = preview(data, lake, capsys)
    assert pv["from_draft"]["objects_new"] == 2                               # the preview counts what the fill will write
    out, err = apply(data, lake, capsys, pv["digest"], "--no-backfill")
    assert out["fills"]["new"] == 2 and out["claims_refused"] == 0
    assert sorted(r["name"] for r in rows(data, "SELECT name FROM idx_objects WHERE type_key='concept'")) == ["Double Ledger", "Quietwork"]
    fill = json.loads(rows(data, "SELECT d.draft_json FROM draft_drafts d JOIN run_runs r ON r.run = d.run WHERE r.mode='fill'")[0]["draft_json"])
    [theme] = [i for i in fill["items"] if i["kind"] == "object" and i["name"] == THEME]
    assert (theme["decision"], theme["dropped"], theme["bar"]) == ("candidate", "concept_bar", {"basis": None, "units": 1})
    assert "concepts=3 explained=1 used=1 candidates=1" in err


def test_the_backfill_holds_its_concepts_to_the_bar(stand, capsys):  # noqa: F811
    from extraction_support import answer as single_answer
    from test_types_backfill import answers_dir
    from test_types_fill import apply, preview
    lake, data, tmp = stand
    code, out, err = harness_process(lake, data, capsys, tmp, {1: items(), 2: items(changed=False)})
    assert code == 0, err[-1500:]
    code, out, _ = run(["inbox", "add", "--data", data, "--from", str(PACK), *BY], lake, capsys)
    assert code == 0
    code, out, _ = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    for e in json.loads(out)["entries"]:
        c, o, _ = run(["inbox", "accept", "--data", data, "--entry", e["entry"], *BY], lake, capsys)
        assert c == 0, o
    pv = preview(data, lake, capsys)
    assert "concept" in pv["backfill"]["contents"][0]["types"]
    d = answers_dir(tmp, single_answer(obj("c1", "concept", "Supplier", QUOTE), obj("c2", "concept", "Lantern Rule", QUOTE)))
    out, err = apply(data, lake, capsys, pv["digest"], "--answer-dir", d)
    assert out["backfills"]["done"] == 1
    assert [r["name"] for r in rows(data, "SELECT name FROM idx_objects WHERE type_key='concept'")] == ["Supplier"]
    assert "concepts=2 explained=1 used=0 candidates=1" in err


# ---- the invented gold of the live check -----------------------------------------------------------------------------------

GOLD = Path(__file__).resolve().parents[1] / "scenarios" / "concept-gold"


def _item(name, quote):
    return {"kind": "object", "type": "concept", "name": name, "aliases": [], "quote": quote, "quote_found": True}


def _bar(items, units):
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        return conceptbar.apply(items, units, registry_mod.load_with_base([concept_ext(Path(tmp))]))


def test_the_gold_concepts_meet_the_bar_and_its_common_words_calls_and_themes_do_not():
    text = (GOLD / "lantern-school.md").read_text(encoding="utf-8")
    expected = json.loads((GOLD / "expected.json").read_text(encoding="utf-8"))
    units = conceptbar.paragraph_units(text)
    sentences = [x for u in units for x in conceptbar.sentences(u)]
    gold = []
    for concept in expected["concepts"]["gold"]:
        quote = next(x for x in sentences if conceptbar.explains(x, [concept["name"]]))       # a sentence that explains it exists
        gold.append(_item(concept["name"], quote))
    assert _bar(gold, units)["candidates"] == 0                                               # 6 of 6 pass
    others = []
    for word in expected["not_concepts"]:
        if word["why"] == "a town, not an idea":
            continue                                   # a name, not a word: its exclusion is the definition's, not the bar's
        if word["why"] == "a common word in its common sense":
            quotes = [x for x in sentences if conceptbar.holds(x, [word["name"]])]          # every sentence the model could quote
        else:
            quotes = [word["name"]]                    # a call or a theme, quoted as itself
        others += [_item(word["name"], q) for q in quotes]
    assert len(others) >= 8
    counts = _bar(others, units)
    assert counts["candidates"] == len(others) and counts["explained"] == counts["used"] == 0     # 0 pass
    lowered = (text + json.dumps(expected)).lower()
    assert not [f for f in forbidden_strings() if f in lowered]


# a second invented set: a term used as a term in three paragraphs with no definition, and a common word in five
SECOND = ("# Village notes\n\nMembers renewed the Ember Accord in spring.\n\nThey say that patience grows slowly in the hills.\n\n"
          "Under the Ember Accord each house keeps one lamp lit, and patience is needed for that.\n\n"
          "Nobody remembers who first wrote the Ember Accord, though patience was surely part of it.\n\n"
          "Old people speak of patience at every meal.\n\nChildren learn patience from the lamps.")


def test_a_term_used_as_a_term_in_three_units_passes_and_a_common_word_in_five_does_not():
    units = conceptbar.paragraph_units(SECOND)
    accord = _item("Ember Accord", "Members renewed the Ember Accord in spring.")
    patience = _item("patience", "They say that patience grows slowly in the hills.")
    assert sum(1 for u in units if conceptbar.holds(u, ["patience"])) == 5
    assert _bar([accord, patience], units) == {"concepts": 2, "explained": 0, "used": 1, "candidates": 1}
    assert accord["bar"] == {"basis": "used", "units": 3}
    assert patience["bar"] == {"basis": None, "units": 0} and patience["decision"] == "candidate"
