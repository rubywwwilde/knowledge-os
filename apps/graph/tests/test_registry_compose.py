"""The registry of a store: the base file, the recorded file set and the applied releases, in two levels, with one rising
version; the recorded file set; `registry show` (SPEC-074 slice 1; AC-1, AC-2, AC-17)."""

import hashlib
import json

import pytest
from fakelake import FakeLake

from kos_graph import log, registry
from kos_graph.errors import RegistryRefused, UsageError
from kos_graph.store import Store

from helpers import Env
from test_cli import run

HEAD = 'format = "kos-graph.registry/1"\nversion = "0.1"\n'


@pytest.fixture(autouse=True)
def _log():
    log.setup("00000000-0000-7000-8000-000000000003", 4, "test")


def make_release(store, number, entries, version=None, files_version="0.1"):
    """Write a release the way an apply would (the entries as canonical JSON)."""
    with store.tx():
        store.conn.execute("INSERT INTO reg_releases VALUES (?,?,?,?,?,?)",
                           (number, version or f"{files_version}.{number}", files_version, "2026-12-03T00:00:00.000Z", "test", "d"))
        for ord_, (kind, key, entry, decision) in enumerate(entries, 1):
            store.conn.execute("INSERT INTO reg_entries VALUES (?,?,?,?,?,?)",
                               (number, ord_, kind, key, json.dumps(entry, sort_keys=True), decision))


CONCEPT = ("object_type", "concept", {"key": "concept", "name": "Concept", "parent": "thing", "aliases": ["Idea"],
                                       "definition": "An idea that the text names."}, "1")
DEVELOPED = ("link_class", "developed_by", {"key": "developed_by", "name": "Developed by", "subject_types": ["concept"],
                                             "object_types": ["person", "organization"], "single_valued": False, "aliases": [],
                                             "definition": "Who developed it."}, "2")


def code_widens(root):
    return [("widen", c, {"key": c, "subject_types": [root], "object_types": []}, "by_code")
            for c in ("mentioned_in", "same_as", "possibly_same_as")]


@pytest.fixture
def store(tmp_path):
    s = Store.open(tmp_path / "s")
    yield s
    s.close()


def compose(store, *more, **kw):
    return registry.compose_for_store(store, *more, **kw)


def refused(store, *more, **kw):
    with pytest.raises(RegistryRefused) as caught:
        compose(store, *more, **kw)
    return caught.value


# ---- versions, levels, since, definitions

def test_with_no_release_the_version_is_the_files_and_the_registry_is_the_base(store):
    reg = compose(store).registry
    assert reg.version == "0.1" and reg.files_version == "0.1" and reg.release_count == 0 and reg.releases == []
    assert [t.key for t in reg.roots()] == ["person", "organization", "product", "work"]
    assert reg.subtree("work") == ["work", "project", "task", "meeting", "system_work"] and reg.subtree("person") == ["person"]
    assert reg.root_of("task") == "work" and reg.root_of("work") == "work" and reg.root_of("content") is None


def test_a_release_adds_its_entries_with_the_releases_version_as_their_since_and_the_version_rises_once_per_release(store, capsys):
    make_release(store, 1, [CONCEPT, DEVELOPED, ("type_alias", "task", {"key": "task", "alias": "Duty"}, "3"),
                            ("widen", "about", {"key": "about", "subject_types": ["concept"], "object_types": ["concept"],
                                                "definition": "A work concerns a concept."}, "4"), *code_widens("concept")])
    reg = compose(store).registry
    assert reg.version == "0.1.1" and reg.release_count == 1
    assert [t.key for t in reg.roots()] == ["person", "organization", "product", "work", "concept"]
    assert reg.object_types["concept"].since == "0.1.1" and reg.classes["developed_by"].since == "0.1.1"
    assert reg.object_types["person"].since == "0.1"
    assert reg.object_types["task"].aliases == ["Duty"] and reg.classes["about"].object_types == ["product", "concept"]
    assert reg.classes["about"].subject_types == ["work", "concept"] and reg.classes["mentioned_in"].subject_types[-1] == "concept"
    assert reg.definitions["concept"] == "An idea that the text names." and reg.definitions["about"].startswith("A work concerns")
    assert reg.classes["developed_by"].single_valued is False
    make_release(store, 2, [("object_type", "place", {"key": "place", "name": "Place", "parent": "thing", "aliases": [],
                                                      "definition": "A named place."}, "5")])
    reg = compose(store).registry
    assert reg.version == "0.1.2" and reg.object_types["place"].since == "0.1.2" and reg.object_types["concept"].since == "0.1.1"
    assert "REGISTRY_COMPOSED" in capsys.readouterr().err
    assert registry._version("0.1.2") > registry._version("0.1.1") > registry._version("0.1")


def test_composition_logs_its_counts_and_no_name(store, capsys):
    make_release(store, 1, [CONCEPT])
    compose(store)
    line = next(l for l in capsys.readouterr().err.splitlines() if "REGISTRY_COMPOSED" in l)
    for part in ("files_version=0.1", "releases=1", "version=0.1.1", "roots=5", "subtypes=4", "shadowed=0"):
        assert part in line
    assert "concept" not in line.lower().replace("registry_composed", "")


def test_a_release_entry_with_a_missing_parent_type_or_an_unknown_field_is_refused(store):
    make_release(store, 1, [("object_type", "x", {"key": "x", "name": "X", "parent": "nowhere", "aliases": []}, "1")])
    assert refused(store).reason == "unknown_parent"
    store.conn.execute("DELETE FROM reg_entries")
    make_release(store, 2, [("link_class", "l", {"key": "l", "name": "L", "subject_types": ["ghost"], "object_types": []}, "1")])
    assert refused(store).reason == "unknown_type"


def test_the_refusals_of_a_composed_registry(store):
    def only(entries):
        store.conn.execute("DELETE FROM reg_entries")
        store.conn.execute("DELETE FROM reg_releases")
        make_release(store, 1, entries)
        return refused(store).reason
    deep = ("object_type", "deep", {"key": "deep", "name": "Deep", "parent": "project", "aliases": []}, "1")
    assert only([deep]) == "too_deep"
    assert only([("widen", "no_such", {"key": "no_such", "subject_types": ["person"], "object_types": []}, "1")]) == "widen_unknown"
    assert only([("widen", "person", {"key": "person", "subject_types": ["person"], "object_types": []}, "1")]) == "widen_unknown"
    assert only([("widen", "member_of", {"key": "member_of", "subject_types": ["person"], "object_types": ["organization"]}, "1")]) \
        == "widen_adds_nothing"
    assert only([("type_alias", "task", {"key": "task", "alias": "Project"}, "1")]) == "alias_taken"
    assert only([("type_alias", "person", {"key": "person", "alias": "Organizations"}, "1")]) == "alias_taken"
    assert only([("type_alias", "ghost", {"key": "ghost", "alias": "Boo"}, "1")]) == "unknown_type"
    assert only([("object_type", "person", {"key": "person", "name": "Person", "parent": "work", "aliases": []}, "1")]) == "release_conflict"
    assert only([("object_type", "member_of", {"key": "member_of", "name": "M", "parent": "thing", "aliases": []}, "1")]) == "release_conflict"
    assert only([CONCEPT, ("object_type", "concept", {"key": "concept", "name": "C2", "parent": "thing", "aliases": []}, "2")]) \
        == "duplicate_key"
    assert only([("object_type", "bad key!", {"key": "bad key!", "name": "X", "parent": "thing", "aliases": []}, "1")]) == "bad_format"
    assert only([("object_type", "x", {"key": "x", "name": "X", "parent": 7, "aliases": []}, "1")]) == "bad_format"


def test_an_alias_of_a_type_is_taken_when_it_is_a_name_or_alias_of_another_type_of_the_same_kind_only(store):
    make_release(store, 1, [("type_alias", "task", {"key": "task", "alias": "Задача"}, "1"),
                            ("type_alias", "member_of", {"key": "member_of", "alias": "Person"}, "2")])
    reg = compose(store).registry             # `Person` is a type's name, not a link class's: not taken
    assert "Задача" in reg.object_types["task"].aliases and "Person" in reg.classes["member_of"].aliases


def test_a_key_a_file_holds_with_the_same_kind_and_parent_shadows_the_release_and_keeps_its_since(store, tmp_path):
    make_release(store, 1, [CONCEPT, DEVELOPED])
    ext = tmp_path / "ext.toml"
    ext.write_text(HEAD.replace("0.1", "0.2") + '[[object_type]]\nkey = "concept"\nname = "Concept"\nparent = "thing"\n'
                   'since = "0.2"\n\n[[link_class]]\nkey = "developed_by"\nname = "Developed by"\nsubject_types = ["concept"]\nsince = "0.2"\n')
    c = compose(store, [str(ext)], writing=True)
    reg = c.registry
    assert reg.shadowed == 2 and reg.version == "0.2.1" and reg.object_types["concept"].since == "0.1.1"
    assert reg.classes["developed_by"].since == "0.1.1" and reg.object_types["concept"].aliases == []   # the file's entry wins


def test_a_file_key_with_another_parent_or_kind_conflicts_with_the_release(store, tmp_path):
    make_release(store, 1, [CONCEPT])
    ext = tmp_path / "ext.toml"
    ext.write_text(HEAD.replace("0.1", "0.2") + '[[object_type]]\nkey = "concept"\nname = "Concept"\nparent = "work"\nsince = "0.2"\n')
    assert refused(store, [str(ext)], writing=True).reason == "release_conflict"


def test_above_fifteen_roots_the_composition_only_gives_a_notice(store, capsys):
    entries = [("object_type", f"r{i}", {"key": f"r{i}", "name": f"R{i}", "parent": "thing", "aliases": []}, str(i)) for i in range(12)]
    make_release(store, 1, entries)
    capsys.readouterr()
    reg = compose(store).registry
    assert reg.roots_over is True and "roots_over=1" in capsys.readouterr().err
    store.conn.execute("DELETE FROM reg_entries WHERE ord > 11")
    assert compose(store).registry.roots_over is False


# ---- the recorded file set

def ext_file(tmp_path, name="ext.toml", version="0.2", key="badge"):
    p = tmp_path / name
    p.write_text(f'format = "kos-graph.registry/1"\nversion = "{version}"\n[[object_type]]\nkey = "{key}"\nname = "{key.title()}"\n'
                 f'parent = "thing"\nsince = "{version}"\n')
    return p


def test_a_writing_command_sets_the_recorded_file_set_after_the_composition_passes_and_other_commands_use_it(store, tmp_path, capsys):
    ext = ext_file(tmp_path)
    c = compose(store, [str(ext)], writing=True)
    assert c.pending and [f["file_id"] for f in c.files] == ["F-1"] and "badge" in c.registry.object_types
    assert registry.recorded_files(store) == []                      # composed in memory first: nothing recorded yet
    registry.record_files(store, c, "run1")
    rows = registry.recorded_files(store)
    assert [(r["file_id"], r["sha256"]) for r in rows] == [("F-1", hashlib.sha256(ext.read_bytes()).hexdigest())]
    err = capsys.readouterr().err
    line = next(l for l in err.splitlines() if "REGISTRY_FILES_RECORDED" in l)
    assert "files=F-1" in line and hashlib.sha256(ext.read_bytes()).hexdigest()[:16] in line and str(tmp_path) not in err
    again = compose(store)                                            # no option: the recorded set
    assert "badge" in again.registry.object_types and not again.pending and again.registry.version == "0.2"
    assert [f["file_id"] for f in again.registry.file_set] == ["F-1"]
    same = compose(store, [str(ext)], writing=True)
    assert not same.pending                                            # the same set again records nothing
    registry.record_files(store, same, "run2")
    assert len(store.q("SELECT * FROM reg_files")) == 1
    other = ext_file(tmp_path, "other.toml", key="medal")
    c = compose(store, [str(other)], writing=True)
    registry.record_files(store, c, "run3")
    rows = store.q("SELECT file_id, replaced_at FROM reg_files ORDER BY file_id")
    assert [(r["file_id"], r["replaced_at"] is not None) for r in rows] == [("F-1", True), ("F-2", False)]
    assert [r["file_id"] for r in registry.recorded_files(store)] == ["F-2"]


def test_a_refused_composition_leaves_the_recorded_set_as_it_was(store, tmp_path):
    ext = ext_file(tmp_path)
    registry.record_files(store, compose(store, [str(ext)], writing=True), "r")
    bad = tmp_path / "bad.toml"
    bad.write_text('format = "kos-graph.registry/1"\nversion = "0.2"\nbogus = 1\n')
    assert refused(store, [str(bad)], writing=True).reason == "unknown_field"
    assert [r["file_id"] for r in registry.recorded_files(store)] == ["F-1"]


def test_none_empties_the_set_and_both_options_together_are_misuse(store, tmp_path):
    ext = ext_file(tmp_path)
    registry.record_files(store, compose(store, [str(ext)], writing=True), "r")
    c = compose(store, [], True, writing=True)
    assert c.pending and c.files == [] and "badge" not in c.registry.object_types
    registry.record_files(store, c, "r2")
    assert registry.recorded_files(store) == [] and compose(store).registry.version == "0.1"
    with pytest.raises(UsageError) as caught:
        compose(store, [str(ext)], True, writing=True)
    assert caught.value.reason == "registry_options_conflict"


def test_a_recorded_file_that_changed_or_is_gone_is_refused_with_its_file_id(store, tmp_path, capsys):
    ext = ext_file(tmp_path)
    registry.record_files(store, compose(store, [str(ext)], writing=True), "r")
    ext.write_text(ext.read_text() + "# changed\n")
    err = refused(store)
    assert (err.reason, err.fields["file"], err.exit_code) == ("registry_file_changed", "F-1", 6)
    assert "reason=registry_file_changed" in capsys.readouterr().err and str(tmp_path) not in capsys.readouterr().err
    c = compose(store, [str(ext)], writing=True)                 # a person who changed it on purpose gives it again
    registry.record_files(store, c, "r2")
    assert [r["file_id"] for r in registry.recorded_files(store)] == ["F-2"] and compose(store).registry.version == "0.2"
    ext.unlink()
    err = refused(store)
    assert (err.reason, err.fields["file"]) == ("registry_file_missing", "F-2")


def test_a_read_only_command_given_files_must_give_the_recorded_set(store, tmp_path):
    ext, other = ext_file(tmp_path), ext_file(tmp_path, "other.toml", key="medal")
    registry.record_files(store, compose(store, [str(ext)], writing=True), "r")
    assert "badge" in compose(store, [str(ext)], writing=False).registry.object_types
    assert refused(store, [str(other)], writing=False).reason == "registry_files_differ"
    assert refused(store, [str(ext), str(other)], writing=False).reason == "registry_files_differ"
    ext.write_text(ext.read_text() + "# changed\n")
    err = refused(store, [str(ext)], writing=False)
    assert err.reason == "registry_files_differ" and err.fields.get("file") == "F-1"


def test_the_composed_registry_is_the_same_for_every_command_that_reads_it(store, tmp_path):
    make_release(store, 1, [CONCEPT])
    ext = ext_file(tmp_path, version="0.1", key="badge")
    registry.record_files(store, compose(store, [str(ext)], writing=True), "r")
    a, b = compose(store).registry, compose(store, [str(ext)], writing=False).registry
    assert a.version == b.version == "0.1.1" and set(a.object_types) == set(b.object_types) and "concept" in a.object_types


# ---- a release on the Lake is ensured like a registry

def test_a_release_is_ensured_on_the_lake_with_new_types_properties_and_widened_classes(tmp_path):
    env = Env(tmp_path, ensure=False)
    make_release(env.store, 1, [CONCEPT, DEVELOPED, ("widen", "about", {"key": "about", "subject_types": ["concept"],
                                                                         "object_types": ["concept"]}, "3"), *code_widens("concept")])
    reg = compose(env.store).registry
    counts = registry.ensure(reg, env.client, env.writer, env.store)
    assert counts["created"] > 0
    ids = env.store.registry_ids(env.store.marker)
    assert ("object_type", "concept") in ids and ("link_class", "developed_by") in ids
    again = registry.ensure(reg, env.client, env.writer, env.store)
    assert again["created"] == 0 and again["known"] > 0
    older = compose(env.store).registry
    older.version = "0.1"
    with pytest.raises(RegistryRefused) as caught:
        registry.ensure(older, env.client, env.writer, env.store)
    assert caught.value.reason == "registry_older_than_lake"


# ---- registry show

def test_registry_show_prints_the_composed_registry_with_the_file_set_and_reads_only(tmp_path, capsys):
    lake = FakeLake()
    data = str(tmp_path / "d")
    assert run(["prepare", "--data", data], lake, capsys)[0] == 0
    ext = ext_file(tmp_path)
    s = Store.open(data)
    make_release(s, 1, [CONCEPT, DEVELOPED])
    registry.record_files(s, compose(s, [str(ext)], writing=True), "r")
    s.close()
    before = hashlib.sha256((tmp_path / "d" / "graph.sqlite").read_bytes()).hexdigest()
    code, out, err = run(["registry", "show", "--data", data, "--json"], lake, capsys)
    d = json.loads(out)
    assert code == 0 and d["version"] == "0.2.1" and d["files_version"] == "0.2" and d["store_version"] == 7
    assert d["files"] == [{"file_id": "F-1", "sha256": hashlib.sha256(ext.read_bytes()).hexdigest()}] and str(tmp_path) not in out
    assert [r["key"] for r in d["roots"]] == ["person", "organization", "product", "work", "badge", "concept"]
    assert [s["key"] for s in next(r for r in d["roots"] if r["key"] == "work")["subtypes"]] == ["project", "task", "meeting", "system_work"]
    assert d["releases"][0]["release"] == 1 and d["releases"][0]["version"] == "0.1.1"
    dev = next(c for c in d["link_classes"] if c["key"] == "developed_by")
    assert dev["domain"] == ["concept"] and dev["range"] == ["person", "organization"] and dev["since"] == "0.1.1"
    assert next(r for r in d["roots"] if r["key"] == "concept")["definition"] == "An idea that the text names."
    assert {c["key"] for c in d["value_classes"]} >= {"state", "role", "due_date"}
    code, out, err = run(["registry", "show", "--data", data], lake, capsys)
    assert code == 0 and "Registry 0.2.1" in out and "File F-1" in out and "Release 1" in out and "Root Concept" in out
    code, out, err = run(["registry", "show", "--data", data, "--toml"], lake, capsys)
    assert code == 0 and out.startswith('format = "kos-graph.registry/1"\nversion = "0.2.1"') and "# An idea that the text names." in out
    import tomllib
    parsed = tomllib.loads(out)
    assert {t["key"] for t in parsed["object_type"]} >= {"concept", "badge", "person"}
    assert hashlib.sha256((tmp_path / "d" / "graph.sqlite").read_bytes()).hexdigest() == before


def test_the_toml_of_a_composed_registry_loads_as_a_registry_file(tmp_path, store, capsys):
    from kos_graph import registry_show
    make_release(store, 1, [CONCEPT, DEVELOPED])
    reg = compose(store).registry
    path = tmp_path / "out.toml"
    path.write_text(registry_show.toml(reg))
    again = registry.load([path])
    assert set(again.object_types) == set(reg.object_types) and set(again.classes) == set(reg.classes)
    assert again.classes["developed_by"].object_types == ["person", "organization"]
