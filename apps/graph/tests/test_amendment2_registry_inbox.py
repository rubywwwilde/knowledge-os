"""SPEC-074 Amendments 1 and 2 and the code defects against the text: `REGISTRY_REFUSED` for a key born in a release, `registry show`,
similar types, `inbox add` by options joining an open entry, and the recorded file set of a refused writing command (AC-2, AC-7, AC-17)."""

import hashlib
import json

import pytest
from fakelake import FakeLake

from kos_graph import log, registry
from kos_graph.errors import RegistryRefused
from kos_graph.store import Store

from staged_support import add_decision, add_entry, add_instances
from test_cli import URL, run
from test_inbox_commands import BY, cmd, data, seed  # noqa: F401  (the data fixture)
from test_registry_compose import CONCEPT, DEVELOPED, code_widens, ext_file, make_release


@pytest.fixture(autouse=True)
def _log():
    log.setup("00000000-0000-7000-8000-000000000003", 4, "test")


@pytest.fixture
def store(tmp_path):
    s = Store.open(tmp_path / "s")
    yield s
    s.close()


def decided(store, entry_id, action="accept"):
    """An entry and a decision row, so that a release entry made on it names it (`decision_id` 1 is the first decision)."""
    add_entry(store, entry_id, "Идея", "root", status="applied")
    add_decision(store, entry_id, action)


def refusal(store, capsys):
    capsys.readouterr()
    with pytest.raises(RegistryRefused) as caught:
        registry.compose_for_store(store)
    return caught.value, capsys.readouterr().err


def test_a_refusal_for_a_key_born_in_a_release_carries_the_release_and_the_decided_entry_and_never_the_key(store, capsys):
    decided(store, "P-0007")
    make_release(store, 1, [("object_type", "deep", {"key": "deep", "name": "Deep", "parent": "project", "aliases": []}, "1")])
    error, err = refusal(store, capsys)
    assert error.reason == "too_deep" and error.fields == {"release": 1, "entry": "P-0007"} and error.key == "-"
    line = next(l for l in err.splitlines() if "REGISTRY_REFUSED" in l)
    assert "reason=too_deep" in line and "release=1" in line and "entry=P-0007" in line and " key=" not in line and "key=deep" not in line
    store.conn.execute("DELETE FROM reg_entries")
    store.conn.execute("DELETE FROM reg_releases")
    make_release(store, 1, [("type_alias", "task", {"key": "task", "alias": "Project"}, "1")])        # the same, in an entry's own check
    error, err = refusal(store, capsys)
    assert error.reason == "alias_taken" and error.fields == {"release": 1, "entry": "P-0007"}


def test_a_refusal_for_a_key_of_a_file_keeps_its_key_and_a_widening_code_made_names_the_new_roots_entry_and_by_code(store, tmp_path, capsys):
    bad = tmp_path / "bad.toml"
    bad.write_text('format = "kos-graph.registry/1"\nversion = "0.2"\n[[object_type]]\nkey = "Bad Key"\nname = "B"\nparent = "thing"\nsince = "0.2"\n')
    capsys.readouterr()
    with pytest.raises(RegistryRefused) as caught:
        registry.compose_for_store(store, [str(bad)], writing=True)
    assert caught.value.key != "-" and "key=" in capsys.readouterr().err
    decided(store, "P-0003")
    make_release(store, 1, [CONCEPT, ("widen", "ghost_class", {"key": "ghost_class", "subject_types": ["concept"], "object_types": []},
                                      "by_code")])
    error, err = refusal(store, capsys)
    assert error.reason == "widen_unknown" and error.fields == {"release": 1, "entry": "P-0003", "by_code": 1}
    line = next(l for l in err.splitlines() if "REGISTRY_REFUSED" in l)
    assert "by_code=1" in line and "entry=P-0003" in line and "ghost_class" not in line and " key=" not in line


def test_registry_show_gives_the_pass_roots_each_classs_since_and_each_widenings_own_since(tmp_path, capsys):
    lake = FakeLake()
    data = str(tmp_path / "d")
    assert run(["prepare", "--data", data], lake, capsys)[0] == 0
    s = Store.open(data)
    make_release(s, 1, [CONCEPT, DEVELOPED, *code_widens("concept")])
    make_release(s, 2, [("widen", "developed_by", {"key": "developed_by", "subject_types": ["work"], "object_types": ["product"]}, "5")])
    s.close()
    code, out, err = run(["registry", "show", "--data", data, "--json"], lake, capsys)
    d = json.loads(out)
    assert code == 0 and d["version"] == "0.1.2" and d["pass_roots"] == ["person", "organization", "product", "work", "project", "task",
                                                                           "meeting", "concept"]
    assert "system_work" in d["made_by_code"]
    assert {c["key"]: c["since"] for c in d["link_classes"]}["developed_by"] == "0.1.1" and {c["key"]: c["since"] for c in d["link_classes"]}["member_of"] == "0.1"
    wide = {(w["class"], w["release"]): w for w in d["widenings"]}
    assert wide[("developed_by", 2)]["since"] == "0.1.2" and wide[("developed_by", 2)]["subject_types"] == ["work"]
    assert wide[("mentioned_in", 1)]["since"] == "0.1.1" and wide[("mentioned_in", 1)]["by_code"] is True
    assert wide[("developed_by", 2)]["by_code"] is False
    code, out, err = run(["registry", "show", "--data", data], lake, capsys)
    assert "Pass roots: person, organization" in out and "Widening of developed_by since 0.1.2" in out


def test_the_similar_types_of_an_entry_leave_out_system_and_made_by_code_types(data, capsys):
    def fill(s):
        add_entry(s, "P-0001", "System work", "root", definition="x", forms=["Content", "Assertion", "Meeting recording", "Work"])
        add_instances(s, "P-0001", "sha256:a")
    seed(data, fill)
    code, out, _ = cmd(capsys, data, "show", "--entry", "P-0001", "--json")
    keys = [s["key"] for s in out["similar"]]
    assert code == 0 and keys and not {"system_work", "content", "assertion", "meeting_recording"} & set(keys)
    assert "work" in keys


def test_inbox_add_by_options_joins_an_open_entry_with_the_same_name_or_form_and_never_a_closed_one(data, capsys):
    def fill(s):
        add_entry(s, "P-0001", "Идея", "root", definition="An idea.", forms=["Идеи"])
        add_entry(s, "P-0002", "Курс", "root", status="rejected")
    seed(data, fill)
    code, out, _ = cmd(capsys, data, "add", "--kind", "object_type", "--name", "идеи", "--definition", "A notion.", "--key", "idea",
                       "--alias", "Notion", *BY)
    assert code == 0 and out["added"] == [{"place": 1, "outcome": "joined", "entry": "P-0001"}]
    s = Store.open(data, write=False)
    entries = s.q("SELECT entry_id, origin, suggested_json FROM inbox_entries ORDER BY entry_id")
    assert [(e["entry_id"], e["origin"]) for e in entries] == [("P-0001", "owner"), ("P-0002", "model")]       # no second open entry
    assert json.loads(entries[0]["suggested_json"])["key"] == "idea" and "Notion" in [r["form"] for r in s.q(
        "SELECT form FROM inbox_forms WHERE entry_id='P-0001'")]
    assert s.one("SELECT action, fields_json FROM inbox_decisions ORDER BY decision_id DESC")["action"] == "add"
    s.close()
    code, out, _ = cmd(capsys, data, "add", "--kind", "object_type", "--name", "Курс", "--definition", "A course.", *BY)
    assert code == 0 and out["added"][0]["outcome"] == "new" and out["added"][0]["entry"] == "P-0003"          # a rejected entry is not open


# ---- a refused writing command leaves the recorded set as it was (D-3, injected)

def test_a_writing_command_refused_after_its_composition_leaves_the_recorded_file_set_as_it_was(tmp_path, capsys):
    lake = FakeLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    ext = ext_file(tmp_path, version="0.2")
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", str(ext)], lake, capsys)
    assert code == 0 and "REGISTRY_FILES_RECORDED" in err
    path = tmp_path / "s" / "graph.sqlite"
    events = lake.events
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry-none"], lake, capsys)
    assert code == 6 and "reason=registry_older_than_lake" in err and "REGISTRY_FILES_RECORDED" not in err
    assert lake.events == events
    s = Store.open(data, write=False)
    assert [(r["file_id"], r["replaced_at"]) for r in s.q("SELECT file_id, replaced_at FROM reg_files")] == [("F-1", None)]
    s.close()
    code, out, err = run(["registry", "show", "--data", data, "--json"], lake, capsys)
    assert code == 0 and json.loads(out)["version"] == "0.2"                  # the recorded set still stands
    for command in (["enter", "--claims", str(tmp_path / "none.jsonl")], ["project"]):         # the other writing commands record after the same check
        code, out, err = run([*command[:1], "--url", URL, "--data", data, "--test-lake", *command[1:], "--registry-none"], lake, capsys)
        assert "REGISTRY_FILES_RECORDED" not in err
        s = Store.open(data, write=False)
        assert [r["file_id"] for r in s.q("SELECT file_id FROM reg_files WHERE replaced_at IS NULL")] == ["F-1"]
        s.close()
