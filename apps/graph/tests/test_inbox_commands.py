"""The inbox's commands and the status table: list, show, accept with a new name, parent and definition, merge, defer, reject, reopen
and add (by options and from a pack file), every refusal, and the pack (SPEC-074 slice 4; AC-7 by command)."""

import hashlib
import json
import tomllib
from pathlib import Path

import pytest
from fakelake import FakeLake

from kos_graph import registry
from kos_graph.store import Store

from staged_support import add_decision, add_entry, add_instances
from test_cli import run
from helpers import forbidden_strings

PACK = Path(__file__).resolve().parents[1] / "registry" / "proposals" / "concept-and-publication.toml"
BY = ["--by", "tester", "--basis", "SPEC-074/AC-7"]


@pytest.fixture
def data(tmp_path, capsys):
    d = str(tmp_path / "d")
    assert run(["prepare", "--data", d], FakeLake(), capsys)[0] == 0
    return d


def cmd(capsys, data, *args, json_out=True):
    code, out, err = run(["inbox", *args[:1], "--data", data, *args[1:]], FakeLake(), capsys)
    return code, (json.loads(out.strip().splitlines()[-1]) if out.strip() and (json_out or code) else out), err


def seed(data, fn):
    s = Store.open(data)
    try:
        fn(s)
    finally:
        s.close()


def sha(data):
    """A digest of the inbox and registry tables (a refused command may leave its run row, nothing of these)."""
    s = Store.open(data, write=False)
    try:
        out = []
        for (name,) in s.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND (name LIKE 'inbox_%' OR name LIKE 'reg_%') "
                                      "ORDER BY name"):
            out.append((name, s.conn.execute(f"SELECT * FROM {name} ORDER BY 1, 2").fetchall()))
        return hashlib.sha256(json.dumps(out, default=str).encode()).hexdigest()
    finally:
        s.close()


def status(data, entry):
    s = Store.open(data, write=False)
    try:
        return s.one("SELECT status FROM inbox_entries WHERE entry_id=?", (entry,))["status"]
    finally:
        s.close()


def rows(data, sql, args=()):
    s = Store.open(data, write=False)
    try:
        return s.q(sql, args)
    finally:
        s.close()


# ---- the pack file

def test_the_pack_file_holds_exactly_the_specifications_eight_entries():
    doc = tomllib.loads(PACK.read_text(encoding="utf-8"))
    assert doc["format"] == "kos-graph.inbox-pack/1"
    by_name = {e["name"]: e for e in doc["entry"]}
    assert list(by_name) == ["Concept", "Publication", "Developed by", "About", "Part of", "Authored by", "Published by", "Cites"]
    assert by_name["Concept"]["aliases"] == ["Понятие", "Концепция", "Идея", "Concepts"] and by_name["Concept"]["key"] == "concept"
    assert by_name["Publication"]["aliases"] == ["Публикация", "Книга", "Статья", "Book", "Article"]
    assert (by_name["Developed by"]["domain"], by_name["Developed by"]["range"]) == (["concept"], ["person", "organization"])
    assert (by_name["About"]["widens"], by_name["About"]["domain"], by_name["About"]["range"]) == ("about", ["publication"], ["concept"])
    assert (by_name["Part of"]["widens"], by_name["Part of"]["domain"], by_name["Part of"]["range"]) == ("part_of", ["concept"], ["concept"])
    assert by_name["Cites"]["domain"] == ["publication", "content"] and by_name["Cites"]["range"] == ["publication"]
    assert by_name["Published by"]["range"] == ["organization"] and by_name["Authored by"]["domain"] == ["publication"]
    assert all(len(e["definition"]) <= 400 for e in doc["entry"])
    text = PACK.read_text(encoding="utf-8").lower()
    for forbidden in forbidden_strings():
        assert forbidden not in text


def test_the_pack_is_added_accepted_in_order_and_gives_the_registry_its_types_when_composed_as_a_release(data, capsys):
    code, out, err = cmd(capsys, data, "add", "--from", str(PACK), *BY)
    assert code == 0 and [(a["place"], a["outcome"]) for a in out["added"]] == [(i, "new") for i in range(1, 9)]
    for n in range(1, 9):
        code, out, err = cmd(capsys, data, "accept", "--entry", f"P-000{n}", *BY)
        assert code == 0, (n, out)
    assert out["open_release"] == [f"P-000{n}" for n in range(1, 9)]
    fields = {r["entry_id"]: json.loads(r["fields_json"]) for r in rows(data, "SELECT entry_id, fields_json FROM inbox_decisions WHERE action='accept'")}
    assert fields["P-0001"] == {"kind": "object_type", "name": "Concept", "key": "concept", "parent": "thing",
                                "definition": fields["P-0001"]["definition"], "aliases": ["Понятие", "Концепция", "Идея", "Concepts"],
                                "narrows": ["product"]}                       # SPEC-074 Amendment 6
    assert fields["P-0004"]["kind"] == "widen" and fields["P-0004"]["key"] == "about" and fields["P-0004"]["domain"] == ["publication"]
    assert fields["P-0008"]["domain"] == ["publication", "content"]
    # a release made of those fields composes to the registry AC-2 describes
    s = Store.open(data)
    try:
        entries = []
        for n, (eid, f) in enumerate(sorted(fields.items()), 1):
            kind = f["kind"]
            body = {k: v for k, v in f.items() if k not in ("kind",)}
            if kind == "link_class":
                body = {"key": f["key"], "name": f["name"], "subject_types": f["domain"], "object_types": f["range"],
                        "aliases": f["aliases"], "definition": f["definition"], "single_valued": False}
            if kind == "widen":
                body = {"key": f["key"], "subject_types": f["domain"], "object_types": f["range"]}
            entries.append((kind, f["key"], body, eid))
        from test_registry_compose import make_release
        make_release(s, 1, entries)
        reg = registry.compose_for_store(s).registry
    finally:
        s.close()
    assert reg.version == "0.1.1" and [t.key for t in reg.roots()][-2:] == ["concept", "publication"]
    assert reg.classes["cites"].subject_types == ["publication", "content"] and reg.classes["about"].object_types == ["product", "concept"]


# ---- add

def test_add_by_options_makes_a_pending_entry_of_the_owners_own_and_its_checks_refuse(data, capsys):
    code, out, _ = cmd(capsys, data, "add", "--kind", "object_type", "--name", "Place", "--definition", "A named place.",
                       "--alias", "Location", "--key", "place", *BY)
    assert code == 0 and out["added"] == [{"place": 1, "outcome": "new", "entry": "P-0001"}]
    [e] = rows(data, "SELECT * FROM inbox_entries")
    assert (e["origin"], e["status"], e["level"], e["kind"]) == ("owner", "pending", "root", "object_type")
    assert json.loads(e["suggested_json"])["key"] == "place" and [f["form"] for f in rows(data, "SELECT form FROM inbox_forms")] == ["Place", "Location"]
    [d] = rows(data, "SELECT * FROM inbox_decisions")
    assert (d["action"], d["decided_by"], d["basis"]) == ("add", "tester", "SPEC-074/AC-7")
    for args, reason in ((["--kind", "object_type", "--name", "Person", "--definition", "d"], "name_taken"),
                         (["--kind", "object_type", "--name", "Tool", "--definition", "d", "--key", "work"], "key_taken"),
                         (["--kind", "object_type", "--name", "Tool", "--definition", "d", "--level", "subtype", "--parent", "nope"], "parent_unknown"),
                         (["--kind", "object_type", "--name", "Tool", "--definition", "d", "--level", "subtype", "--parent", "task"], "parent_not_root"),
                         (["--kind", "link_type", "--name", "Joins", "--definition", "d", "--widens", "ghost"], "widens_unknown"),
                         (["--kind", "object_type", "--name", "Tool"], "definition_missing"),
                         (["--definition", "d", "--kind", "object_type"], "name_missing"),
                         (["--kind", "object_type", "--name", "Tool", "--definition", "x" * 401], "definition_too_long")):
        before = sha(data)
        code, out, _ = cmd(capsys, data, "add", *args, *BY)
        assert (code, out["reason"]) == (6, reason) and sha(data) == before, args


def test_by_and_basis_are_optional_to_the_parser_and_refused_by_the_command_with_exit_six(data, capsys):
    seed(data, lambda s: add_entry(s, "P-0001", "Идея", "root"))
    before = sha(data)
    code, out, err = cmd(capsys, data, "accept", "--entry", "P-0001", "--basis", "b")
    assert (code, out["reason"]) == (6, "by_missing") and "INBOX_REFUSED" in err and "entry=P-0001" in err
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", "--by", "tester")
    assert (code, out["reason"]) == (6, "basis_missing")
    code, out, _ = cmd(capsys, data, "reject", "--entry", "P-0001", "--by", " ", "--basis", "b")
    assert (code, out["reason"]) == (6, "by_missing")
    code, out, _ = cmd(capsys, data, "reject", "--entry", "P-0001", "--by", "t" * 201, "--basis", "b")
    assert code == 6 and sha(data) == before


def test_a_pack_entry_joins_an_open_entry_that_has_its_name_or_alias_as_a_form_and_records_its_fields_on_it(data, capsys):
    seed(data, lambda s: add_entry(s, "P-0001", "Понятия", "root", definition="Model's words."))
    code, out, _ = cmd(capsys, data, "add", "--from", str(PACK), *BY)
    assert code == 0 and out["added"][0] == {"place": 1, "outcome": "joined", "entry": "P-0001"} and out["added"][1]["outcome"] == "new"
    e = rows(data, "SELECT * FROM inbox_entries WHERE entry_id='P-0001'")[0]
    assert e["origin"] == "pack" and json.loads(e["suggested_json"])["key"] == "concept"
    assert e["name"] == "Concept" and e["definition"].startswith("An idea, teaching or doctrine")      # SPEC-104 B10.1: the pack's words replace the model's
    assert len(rows(data, "SELECT * FROM inbox_entries")) == 8
    forms = {f["form"] for f in rows(data, "SELECT form FROM inbox_forms WHERE entry_id='P-0001'")}
    assert {"Понятия", "Concept", "Идея"} <= forms
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", *BY)
    assert out["fields"]["definition"].startswith("Model's words") is False or out["fields"]["definition"]      # the suggested one wins
    assert out["fields"]["key"] == "concept" and out["fields"]["definition"].startswith("An idea, teaching or doctrine, principle or term that the text names and explains")


def test_a_bad_pack_is_refused_with_its_place_and_nothing_is_written(data, tmp_path, capsys):
    before = sha(data)
    bad = {"format": 'format = "other"\n', "unknown field": PACK.read_text(encoding="utf-8").replace('key = "concept"', 'color = "red"', 1)}
    for name, text in bad.items():
        path = tmp_path / "p.toml"
        path.write_text(text, encoding="utf-8")
        code, out, _ = cmd(capsys, data, "add", "--from", str(path), *BY)
        assert (code, out["reason"]) == (6, "bad_pack"), name
    path.write_text('format = "kos-graph.inbox-pack/1"\n[[entry]]\nkind = "object_type"\nname = "Fine"\ndefinition = "d"\n'
                    '[[entry]]\nkind = "nonsense"\nname = "X"\ndefinition = "d"\n', encoding="utf-8")
    code, out, err = cmd(capsys, data, "add", "--from", str(path), *BY)
    assert code == 6 and out["reason"] == "bad_pack" and sha(data) == before
    code, out, _ = cmd(capsys, data, "add", "--from", str(tmp_path / "missing.toml"), *BY)
    assert (code, out["reason"]) == (6, "bad_pack")


# ---- list and show

def make_inbox(data):
    def fill(s):
        add_entry(s, "P-0001", "Идея", "root", definition="An idea.", forms=["Идеи"])
        add_entry(s, "P-0002", "Книга", "root", status="deferred")
        add_entry(s, "P-0003", "Тема", "root", status="accepted")
        add_entry(s, "P-0004", "Курс", "root", status="rejected")
        add_entry(s, "P-0005", "Подписан", "link", definition="Who signed.")
        add_instances(s, "P-0001", "sha256:a", "sha256:b")
    seed(data, fill)


def test_list_shows_pending_and_accepted_by_default_and_the_statuses_asked_for(data, capsys):
    make_inbox(data)
    code, out, _ = cmd(capsys, data, "list", "--json")
    assert code == 0 and out["store_version"] == 8 and [e["entry"] for e in out["entries"]] == ["P-0001", "P-0003", "P-0005"]
    first = out["entries"][0]
    assert set(first) == {"entry", "kind", "level", "parent", "name", "forms", "definition", "origin", "status", "notes", "instances",
                          "first_run", "last_run", "release", "merged_into", "notes_ever", "instances_ever", "builtin"}
    assert (first["forms"], first["notes"], first["instances"], first["origin"], first["release"]) == (["Идея", "Идеи"], 2, 2, "model", None)
    code, out, _ = cmd(capsys, data, "list", "--status", "deferred", "--status", "rejected", "--json")
    assert [e["entry"] for e in out["entries"]] == ["P-0002", "P-0004"]
    before = sha(data)
    code, text, _ = cmd(capsys, data, "list", json_out=False)
    assert code == 0 and "P-0001 pending object_type root Идея (2 notes, 2 instances)" in text and sha(data) == before


def test_show_gives_definitions_notes_examples_one_per_note_first_and_up_to_three_similar_types(data, capsys):
    make_inbox(data)
    code, out, _ = cmd(capsys, data, "show", "--entry", "P-0001", "--examples", "1", "--json")
    assert code == 0 and out["entry"]["entry"] == "P-0001" and out["definitions"] == ["An idea."] and out["notes"] == ["sha256:a", "sha256:b"]
    assert len(out["examples"]) == 1 and out["examples"][0]["content_id"] == "sha256:a"
    assert set(out["examples"][0]) >= {"name", "quote", "content_id", "note_content_id", "unit", "byte_range", "anchor"}
    code, out, _ = cmd(capsys, data, "show", "--entry", "P-0001", "--examples", "99", "--json")
    assert [e["content_id"] for e in out["examples"]] == ["sha256:a", "sha256:b"]
    assert len(out["similar"]) <= 3 and all(set(s) == {"key", "rule_hits", "similarity"} for s in out["similar"])
    code, text, _ = cmd(capsys, data, "show", "--entry", "P-0001", json_out=False)
    assert "Forms: Идея; Идеи" in text
    code, out, _ = cmd(capsys, data, "show", "--entry", "P-0099", "--json")
    assert (code, out["reason"]) == (6, "entry_unknown")


def test_read_only_inbox_commands_take_no_lock_and_answer_empty_on_a_store_below_version_three(data, capsys, tmp_path, monkeypatch):
    make_inbox(data)
    held = Store.open(data)                          # a writer holds the store
    try:
        code, out, _ = cmd(capsys, data, "list", "--json")
        assert code == 0 and len(out["entries"]) == 3
        code, out, _ = cmd(capsys, data, "defer", "--entry", "P-0001", *BY)
        assert (code, out["reason"]) == (3, "in_use")
    finally:
        held.close()
    from kos_graph import store as store_mod
    with monkeypatch.context() as m:
        m.setattr(store_mod, "MIGRATIONS", store_mod.MIGRATIONS[:2])
        Store.open(str(tmp_path / "old")).close()
    before = sha(str(tmp_path / "old"))
    code, out, _ = cmd(capsys, str(tmp_path / "old"), "list", "--json")
    assert code == 0 and out["entries"] == [] and out["store_version"] == 2 and sha(str(tmp_path / "old")) == before


# ---- accept

def test_accept_takes_a_new_name_parent_and_definition_and_records_them_with_who_and_why(data, capsys):
    seed(data, lambda s: add_entry(s, "P-0001", "Идея", "root", forms=["Идеи"]))
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", "--name", "Notion", "--parent", "work", "--definition",
                       "A thought.", "--key", "notion", "--alias", "Thought", *BY)
    assert code == 0 and out["status"] == "accepted" and out["open_release"] == ["P-0001"]
    assert out["fields"] == {"kind": "object_type", "name": "Notion", "key": "notion", "parent": "work", "definition": "A thought.",
                             "aliases": ["Thought"]}
    assert status(data, "P-0001") == "accepted"
    [d] = rows(data, "SELECT * FROM inbox_decisions")
    assert (d["action"], d["decided_by"], d["basis"]) == ("accept", "tester", "SPEC-074/AC-7") and json.loads(d["fields_json"]) == out["fields"]


def test_accept_defaults_come_from_the_entry_its_latin_key_its_other_forms_and_its_root(data, capsys):
    def fill(s):
        add_entry(s, "P-0001", "Тихий совет", "root", definition="A council.", forms=["Совет", "Person"])
        add_entry(s, "P-0002", "Площадка", "subtype", parent="work", definition="A venue.")
    seed(data, fill)
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", *BY)
    assert out["fields"] == {"kind": "object_type", "name": "Тихий совет", "key": "tikhiy_sovet", "parent": "thing",
                             "definition": "A council.", "aliases": ["Совет"]}        # `Person` is another type's name: left out
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0002", *BY)
    assert out["fields"]["parent"] == "work" and out["fields"]["key"] == "ploshchadka"


def test_accept_refusals(data, capsys):
    def fill(s):
        add_entry(s, "P-0001", "Идея", "root", definition="An idea.")
        add_entry(s, "P-0002", "Person", "root", definition="x")
        add_entry(s, "P-0003", "Новинка", "root", definition=None)
        add_entry(s, "P-0004", "Подписан", "link", definition="d")
        add_entry(s, "P-0005", "Расширение", "link", definition="d")
        s.conn.execute("UPDATE inbox_entries SET widens='member_of' WHERE entry_id='P-0005'")
        add_entry(s, "P-0006", "Призрак", "link", definition="d")
        s.conn.execute("UPDATE inbox_entries SET widens='ghost' WHERE entry_id='P-0006'")
        add_entry(s, "P-0007", "Отвергнут", "root", status="rejected")
    seed(data, fill)
    before = sha(data)
    cases = [(["P-0001", "--key", "work"], "key_taken"), (["P-0001", "--key", "Bad Key"], "bad_key"),
             (["P-0002", "--key", "person_two"], "name_taken"), (["P-0001", "--parent", "nope"], "parent_unknown"), (["P-0001", "--parent", "task"], "parent_not_root"),
             (["P-0003"], "definition_missing"), (["P-0003", "--definition", "x" * 401], "definition_too_long"),
             (["P-0004", "--domain", "ghost", "--range", "person"], "domain_unknown"),
             (["P-0004", "--domain", "person", "--range", "ghost"], "range_unknown"), (["P-0004"], "domain_unknown"),
             (["P-0005", "--domain", "person", "--range", "organization"], "widen_adds_nothing"),
             (["P-0006", "--domain", "person"], "widens_unknown"), (["P-0007"], "entry_not_open"), (["P-0099"], "entry_unknown"),
             (["P-0001", "--name", " "], "name_missing")]
    for args, reason in cases:
        code, out, err = cmd(capsys, data, "accept", "--entry", *args, *BY)
        assert (code, out["reason"]) == (6, reason), args
        assert f"reason={reason}" in err and sha(data) == before
    # a name that another accepted entry of the release holds
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", *BY)
    assert code == 0
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0003", "--name", "Идея", "--key", "z_key", "--definition", "d", *BY)
    assert (code, out["reason"]) == (6, "name_taken")
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0003", "--key", "ideya", "--definition", "d", *BY)
    assert (code, out["reason"]) == (6, "key_taken")


def test_a_link_entrys_domain_and_range_may_name_an_accepted_entry_and_default_to_its_instances_endpoints(data, capsys):
    import json as j
    from kos_graph.extraction import persist

    def fill(s):
        add_entry(s, "P-0001", "Идея", "root", definition="An idea.")
        add_entry(s, "P-0002", "Описывает", "link", definition="Describes.")
        draft = {"items": [{"id": "p", "key": "r.p", "stage": "roots", "kind": "object", "type": "person", "name": "A"},
                           {"id": "i", "key": "r.i", "stage": "roots", "kind": "object", "type": None, "name": "I",
                            "instance": {"level": "root", "entry": "P-0001"}},
                           {"id": "l", "key": "l.l", "stage": "links", "kind": "link", "from": "p", "to": "i"}],
                 "given": {"labels": {}}}
        with s.tx():
            persist.start_run(s, run="rr", run_id="r", trigger="cli", content_id="sha256:a", note_content_id="sha256:n", epoch=1,
                              extractor_version="3", prompt_digest="d", registry_version="0.1", model="m", injected=False, mode="staged")
            persist.finish_run(s, "rr", "done", None, {})
            s.conn.execute("INSERT INTO draft_drafts (run, source_content_id, note_content_id, epoch, extractor_version, draft_version, "
                           "registry_version, prompt_digest, eligible_sha256, reference_json, status, draft_json, created_at) "
                           "VALUES ('rr','sha256:a','sha256:n',1,'3',3,'0.1','d','e','{}','complete',?,'t')", (j.dumps(draft),))
            s.conn.execute("INSERT INTO inbox_instances (entry_id, run, draft_id, item_key, content_id, note_content_id, kind, level, "
                           "quote_found) VALUES ('P-0002','rr',1,'l.l','sha256:a','sha256:n','link','link',1)")
    seed(data, fill)
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0002", *BY)       # the endpoint entry is not accepted yet
    assert code == 0 and out["fields"]["domain"] == ["person"] and out["fields"]["range"] == []
    cmd(capsys, data, "reopen", "--entry", "P-0002", *BY)
    cmd(capsys, data, "accept", "--entry", "P-0001", "--key", "idea", *BY)
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0002", *BY)
    assert out["fields"]["domain"] == ["person"] and out["fields"]["range"] == ["idea"]
    code, out, err = cmd(capsys, data, "reopen", "--entry", "P-0001", *BY)       # an accepted link entry names it
    assert (code, out["reason"]) == (6, "entry_in_use") and "entry=P-0001" in err
    assert out["entry"] == "P-0001" and out["used_by"] == "P-0002"            # the command's line names the entry that uses it (D-1)
    cmd(capsys, data, "reopen", "--entry", "P-0002", *BY)
    assert cmd(capsys, data, "reopen", "--entry", "P-0001", *BY)[0] == 0


def test_accept_of_a_widen_entry_checks_its_class_and_types_and_puts_a_widen_in_the_open_release(data, capsys):
    seed(data, lambda s: (add_entry(s, "P-0001", "About", "link", definition="Concerns."),
                          s.conn.execute("UPDATE inbox_entries SET widens='about', suggested_json=? WHERE entry_id='P-0001'",
                                         (json.dumps({"domain": ["person"], "range": ["person"]}),))))
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", *BY)
    assert code == 0 and out["fields"]["kind"] == "widen" and out["fields"]["key"] == "about" and out["open_release"] == ["P-0001"]
    code, out, _ = cmd(capsys, data, "reopen", "--entry", "P-0001", *BY)
    code, out, _ = cmd(capsys, data, "accept", "--entry", "P-0001", "--domain", "ghost", *BY)
    assert (code, out["reason"]) == (6, "domain_unknown")


# ---- the status table

TABLE = {   # (status, action) -> the status after, or None for entry_not_open
    ("pending", "accept"): "accepted", ("pending", "merge"): "merged", ("pending", "defer"): "deferred",
    ("pending", "reject"): "rejected", ("pending", "reopen"): None,
    ("deferred", "accept"): "accepted", ("deferred", "merge"): "merged", ("deferred", "defer"): None,
    ("deferred", "reject"): "rejected", ("deferred", "reopen"): "pending",
    ("accepted", "accept"): None, ("accepted", "merge"): None, ("accepted", "defer"): None, ("accepted", "reject"): None,
    ("accepted", "reopen"): "pending",
    ("rejected", "accept"): None, ("rejected", "merge"): None, ("rejected", "defer"): None, ("rejected", "reject"): None,
    ("rejected", "reopen"): "pending",
    ("applied", "accept"): None, ("applied", "merge"): None, ("applied", "defer"): None, ("applied", "reject"): None,
    ("applied", "reopen"): None,
    ("merged-type", "accept"): None, ("merged-type", "merge"): None, ("merged-type", "defer"): None, ("merged-type", "reject"): None,
    ("merged-type", "reopen"): "pending",
    ("merged-entry", "accept"): None, ("merged-entry", "merge"): None, ("merged-entry", "defer"): None, ("merged-entry", "reject"): None,
    ("merged-entry", "reopen"): None,
}


@pytest.mark.parametrize("cell", sorted(TABLE))
def test_every_cell_of_the_status_table(data, capsys, cell):
    state, action = cell
    def fill(s):
        s_name = {"merged-type": "merged", "merged-entry": "merged"}.get(state, state)
        add_entry(s, "P-0001", "Идея", "root", status=s_name, definition="An idea.",
                  merged_into={"merged-type": "work", "merged-entry": "P-0002"}.get(state))
        add_entry(s, "P-0002", "Другая", "root", definition="Other.")
    seed(data, fill)
    extra = {"accept": [], "merge": ["--into", "P-0002" if state != "merged-entry" else "work"]}.get(action, [])
    code, out, _ = cmd(capsys, data, action, "--entry", "P-0001", *extra, *BY)
    after = TABLE[cell]
    if after is None:
        assert (code, out["reason"]) == (6, "entry_not_open")
    else:
        assert code == 0 and out["status"] == after and status(data, "P-0001") == after
        assert len(rows(data, "SELECT * FROM inbox_decisions WHERE entry_id='P-0001'")) == 1


def test_a_decision_changes_only_its_entrys_status_and_adds_one_decision_row_and_no_lake_event(data, capsys):
    make_inbox(data)
    before = rows(data, "SELECT entry_id, status FROM inbox_entries ORDER BY entry_id")
    lake = FakeLake()
    from kos_graph import cli
    cli.main(["inbox", "defer", "--data", data, "--entry", "P-0001", *BY], transport=lake)
    capsys.readouterr()
    assert lake.events == 0 and lake.calls == []
    after = rows(data, "SELECT entry_id, status FROM inbox_entries ORDER BY entry_id")
    assert [b for b, a in zip(before, after) if b != a] == [{"entry_id": "P-0001", "status": "pending"}]
    assert status(data, "P-0001") == "deferred" and len(rows(data, "SELECT * FROM inbox_decisions")) == 1
    cmd(capsys, data, "reopen", "--entry", "P-0001", *BY)
    assert status(data, "P-0001") == "pending" and len(rows(data, "SELECT * FROM inbox_decisions")) == 2


# ---- merge

def test_merge_into_a_type_becomes_an_alias_of_the_open_release_and_can_be_reopened(data, capsys):
    seed(data, lambda s: add_entry(s, "P-0001", "Задание", "root"))
    code, out, _ = cmd(capsys, data, "merge", "--entry", "P-0001", "--into", "task", *BY)
    assert code == 0 and out == {**out, "status": "merged", "merged_into": "task", "open_release": ["P-0001"]}
    assert rows(data, "SELECT release FROM inbox_entries")[0]["release"] is None
    code, out, _ = cmd(capsys, data, "reopen", "--entry", "P-0001", *BY)
    assert code == 0 and status(data, "P-0001") == "pending"


def test_merge_into_another_entry_moves_its_forms_and_instances_for_good(data, capsys):
    def fill(s):
        add_entry(s, "P-0001", "Понятие", "root", forms=["Понятия"])
        add_entry(s, "P-0002", "Concept", "root", definition="Pack.")
        add_instances(s, "P-0001", "sha256:a")
    seed(data, fill)
    code, out, _ = cmd(capsys, data, "merge", "--entry", "P-0001", "--into", "P-0002", *BY)
    assert code == 0 and out["merged_into"] == "P-0002" and out["open_release"] == []
    forms = {f["form"] for f in rows(data, "SELECT form FROM inbox_forms WHERE entry_id='P-0002'")}
    assert {"Concept", "Понятие", "Понятия"} == forms
    assert [r["entry_id"] for r in rows(data, "SELECT entry_id FROM inbox_instances")] == ["P-0002"]
    code, out, _ = cmd(capsys, data, "reopen", "--entry", "P-0001", *BY)
    assert (code, out["reason"]) == (6, "entry_not_open")


def test_merge_refusals(data, capsys):
    def fill(s):
        add_entry(s, "P-0001", "Идея", "root")
        add_entry(s, "P-0002", "Подписан", "link")
        add_entry(s, "P-0003", "Закрыта", "root", status="rejected")
        add_entry(s, "P-0004", "Другая", "root")
    seed(data, fill)
    before = sha(data)
    for args, reason in ((["P-0001", "--into", "P-0001"], "merge_into_itself"), (["P-0001", "--into", "ghost"], "merge_target_unknown"),
                         (["P-0001", "--into", "P-0099"], "merge_target_unknown"), (["P-0001", "--into", "P-0003"], "merge_target_unknown"),
                         (["P-0001", "--into", "member_of"], "merge_kind_mismatch"), (["P-0001", "--into", "P-0002"], "merge_kind_mismatch"),
                         (["P-0002", "--into", "person"], "merge_kind_mismatch"), (["P-0001", "--into", "assertion"], "merge_target_unknown")):
        code, out, _ = cmd(capsys, data, "merge", "--entry", *args, *BY)
        assert (code, out["reason"]) == (6, reason), args
    assert sha(data) == before
    code, out, _ = cmd(capsys, data, "merge", "--entry", "P-0002", "--into", "member_of", *BY)
    assert code == 0
