"""SPEC-104 B10 (AC-22 to AC-24): a pack or owner entry that joins a model's proposal, and the refusal that names the type to accept first.
Invented data only."""

import json
import tomllib
from pathlib import Path

import pytest
from fakelake import FakeLake

from kos_graph.store import Store

from staged_support import add_entry
from test_cli import run

PACK = Path(__file__).resolve().parents[1] / "registry" / "proposals" / "concept-and-publication.toml"
BY = ["--by", "tester", "--basis", "SPEC-104/AC-23"]
DEFINITION = ("A written or recorded work that already exists apart from this note and can be cited: a book, article, paper, report, chapter, "
              "thesis, published talk or post, usually with an author, a title, perhaps a publisher or a year; not a planned, unfinished or "
              "unwritten work, not the activity of writing it (that is Work) and not this note itself.")


@pytest.fixture
def data(tmp_path, capsys):
    d = str(tmp_path / "d")
    assert run(["prepare", "--data", d], FakeLake(), capsys)[0] == 0
    return d


def cmd(capsys, data, *args):
    code, out, err = run(["inbox", args[0], "--data", data, *args[1:]], FakeLake(), capsys)
    return code, (json.loads(out.strip().splitlines()[-1]) if out.strip() else out), err


def seed(data, fn):
    s = Store.open(data)
    try:
        fn(s)
    finally:
        s.close()


def rows(data, sql, args=()):
    s = Store.open(data, write=False)
    try:
        return s.q(sql, args)
    finally:
        s.close()


def suggest(data, entry, **values):
    seed(data, lambda s: s.conn.execute("UPDATE inbox_entries SET suggested_json=? WHERE entry_id=?", (json.dumps(values), entry)))
    seed(data, lambda s: s.conn.commit())


def shown(capsys, data, entry):
    code, out, _ = cmd(capsys, data, "show", "--entry", entry, "--json")
    assert code == 0, out
    return out["entry"]


def entry_of(data, entry):
    return rows(data, "SELECT * FROM inbox_entries WHERE entry_id=?", (entry,))[0]


def took_over(err):
    return [line for line in err.splitlines() if "INBOX_DECIDED" in line and "took_over=" in line]


# ---- AC-22: the pack's wording ----------------------------------------------------------------------------------------------------


def test_22_the_packs_publication_is_a_work_that_exists_and_a_fresh_store_gets_that_definition(data, capsys):
    pack = tomllib.loads(PACK.read_text())
    publication = next(e for e in pack["entry"] if e["key"] == "publication")
    assert publication["definition"] == DEFINITION and publication["narrows"] == ["product", "work"]   # option (b): Publication narrows Work too
    code, out, err = cmd(capsys, data, "add", "--from", str(PACK), *BY)
    assert code == 0
    row = next(e for e in rows(data, "SELECT * FROM inbox_entries WHERE name='Publication'"))
    assert row["definition"] == DEFINITION


def test_22_a_store_that_released_the_old_text_keeps_it_and_no_version_constant_changes(data, capsys):
    seed(data, lambda s: add_entry(s, "P-0001", "Book", "root", definition="Old text of the release."))
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", "--key", "book", *BY)
    assert code == 0
    code, out, _ = cmd(capsys, data, "add", "--from", str(PACK), *BY)
    assert code == 0 and out["added"][1] == {"place": 2, "outcome": "joined", "entry": "P-0001"}       # the pack's alias `Book` finds it
    row = entry_of(data, "P-0001")
    assert row["definition"] == "Old text of the release." and row["name"] == "Book"                    # an accepted entry changes only its forms
    assert "Publication" in shown(capsys, data, "P-0001")["forms"]
    assert rows(data, "SELECT COUNT(*) AS n FROM inbox_decisions WHERE entry_id='P-0001' AND action='accept'")[0]["n"] == 1
    from kos_graph.extraction import prompt
    from kos_graph import cli
    assert prompt.staged_digest() == prompt.staged_digest()


# ---- AC-23: the pack's words over the model's -------------------------------------------------------------------------------------


def model_proposals(data):
    def fill(s):
        add_entry(s, "P-0001", "Publication", "root", definition="The model's words.", forms=["Publications"])
        add_entry(s, "P-0002", "Cites", "link", definition="The model's cite.", forms=["cited"])
        add_entry(s, "P-0003", "Published by", "link", definition="The model's publisher.", forms=["published"])
    seed(data, fill)
    suggest(data, "P-0003", domain=["publication"], range=["organization"])


def test_23_a_model_proposal_joined_by_the_pack_gets_the_packs_name_definition_and_origin_and_keeps_its_old_name_as_a_form(data, capsys):
    model_proposals(data)
    code, out, err = cmd(capsys, data, "add", "--from", str(PACK), *BY)
    assert code == 0
    by = {a["entry"] for a in out["added"] if a["outcome"] == "joined"}
    assert {"P-0001", "P-0002", "P-0003"} <= by
    for entry, name in (("P-0001", "Publication"), ("P-0002", "Cites"), ("P-0003", "Published by")):
        row = entry_of(data, entry)
        assert row["name"] == name and row["origin"] == "pack" and row["definition"] != "The model's words."
    assert entry_of(data, "P-0003")["definition"] == "The organization that published or issued the publication."
    assert "published" in shown(capsys, data, "P-0003")["forms"] and "cited" in shown(capsys, data, "P-0002")["forms"]
    assert len(took_over(err)) == len(out["added"]) and sum("took_over=1" in line for line in took_over(err)) >= 3


def test_23_an_owner_entry_that_joins_a_model_proposal_takes_it_over_too(data, capsys):
    seed(data, lambda s: add_entry(s, "P-0001", "Publication", "root", definition="The model's words."))
    code, out, err = cmd(capsys, data, "add", "--kind", "object_type", "--name", "Publication", "--definition", "The owner's words.", *BY)
    assert code == 0 and out["added"][0] == {"place": 1, "outcome": "joined", "entry": "P-0001"}
    row = entry_of(data, "P-0001")
    assert row["definition"] == "The owner's words." and row["origin"] == "owner" and "took_over=1" in took_over(err)[-1]


def test_23_an_owner_entry_that_exists_is_not_overwritten_by_the_pack(data, capsys):
    code, out, err = cmd(capsys, data, "add", "--kind", "object_type", "--name", "Publication", "--definition", "The owner's words.", "--key",
                         "publication", *BY)
    assert code == 0
    code, out, err = cmd(capsys, data, "add", "--from", str(PACK), *BY)
    assert code == 0 and out["added"][1]["outcome"] == "joined"
    row = entry_of(data, "P-0001")
    assert row["definition"] == "The owner's words." and row["origin"] == "owner" and row["name"] == "Publication"
    assert "took_over=0" in [line for line in took_over(err)][0]
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", *BY)
    assert code == 0 and out["fields"]["definition"] == "The owner's words." and out["fields"]["key"] == "publication"


def test_23_the_accepted_taken_over_entries_record_the_packs_fields(data, capsys):
    model_proposals(data)
    cmd(capsys, data, "add", "--from", str(PACK), *BY)
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", *BY)
    assert code == 0 and out["fields"]["name"] == "Publication" and out["fields"]["definition"] == DEFINITION
    assert out["fields"]["key"] == "publication"
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0003", *BY)
    assert code == 0 and out["fields"]["name"] == "Published by" and out["fields"]["key"] == "published_by"
    assert "published" in out["fields"]["aliases"]


# ---- AC-24: accept the type first -----------------------------------------------------------------------------------------------


def link_stand(data, domain=("publication",), range_=("person",), unknown_entry=True):
    def fill(s):
        if unknown_entry:
            add_entry(s, "P-0001", "Publication", "root", definition="A work.")
        add_entry(s, "P-0002", "Made by", "link", definition="Who made it.")
    seed(data, fill)
    suggest(data, "P-0002", domain=list(domain), range=list(range_), key="made_by")


def test_24_a_link_whose_domain_is_a_type_not_yet_accepted_is_refused_naming_the_entry_to_accept_first(data, capsys):
    link_stand(data)
    code, out, err = cmd(capsys, data, "accept", "--entry", "P-0002", *BY)
    assert (code, out["reason"]) == (6, "domain_unknown")
    assert out["unknown_types"] == ["publication"] and out["accept_first"] == ["P-0001"]
    assert entry_of(data, "P-0001")["status"] == "pending"                                   # nothing was accepted for the owner
    assert "unknown_types=1" in err and "publication" not in [line for line in err.splitlines() if "INBOX_REFUSED" in line][-1]
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", *BY)
    assert code == 0
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0002", *BY)
    assert code == 0 and out["fields"]["domain"] == ["publication"]


def test_24_the_range_is_checked_the_same_way_and_an_unknown_type_with_no_open_entry_names_none(data, capsys):
    link_stand(data, domain=("person",), range_=("publication",))
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0002", *BY)
    assert (code, out["reason"], out["unknown_types"], out["accept_first"]) == (6, "range_unknown", ["publication"], ["P-0001"])
    code, out, _ = cmd(capsys, data, "reject", "--entry", "P-0001", *BY)
    assert code == 0
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0002", *BY)
    assert (code, out["reason"], out["unknown_types"], out["accept_first"]) == (6, "range_unknown", ["publication"], [])


def test_24_an_entry_with_no_suggested_key_is_named_by_the_key_its_name_derives_and_the_lower_id_wins(data, capsys):
    def fill(s):
        add_entry(s, "P-0001", "Book Club", "root", definition="A club.")
        add_entry(s, "P-0003", "Book Club", "root", definition="Another.")
        add_entry(s, "P-0004", "Made by", "link", definition="Who made it.")
    seed(data, fill)
    suggest(data, "P-0004", domain=["book_club"], range=["person"], key="made_by")
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0004", *BY)
    assert (code, out["reason"], out["unknown_types"], out["accept_first"]) == (6, "domain_unknown", ["book_club"], ["P-0001"])
