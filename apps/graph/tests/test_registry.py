import pytest

from kos_graph import registry
from kos_graph.errors import RegistryRefused

from helpers import Env

HEAD = 'format = "kos-graph.registry/1"\nversion = "0.2"\n'
TYPE = '[[object_type]]\nkey = "{key}"\nname = "{name}"\nparent = "{parent}"\nsince = "0.2"\n'


def write(tmp_path, text, name="ext.toml"):
    p = tmp_path / name
    p.write_text(text)
    return p


def test_base_registry_has_the_keys_of_the_table():
    reg = registry.load([registry.BASE_PATH])
    assert reg.version == "0.1"
    assert set(reg.object_types) == {"person", "organization", "product", "work", "project", "task", "meeting",
                                     "system_work", "content", "meeting_recording", "assertion", "state_vocabulary",
                                     "assertion_status", "time_kind", "date_precision", "reference_rule"}
    assert {k for k, t in reg.object_types.items() if t.system} == {"assertion", "state_vocabulary", "assertion_status",
                                                                    "time_kind", "date_precision", "reference_rule"}
    assert {k for k, c in reg.classes.items() if c.kind == "link"} == {
        "participant_of", "part_of", "assigned_to", "member_of", "about", "records", "mentioned_in", "same_as",
        "possibly_same_as"}
    assert all(not c.single_valued for c in reg.classes.values() if c.kind == "link")
    assert {k for k, c in reg.classes.items() if c.kind == "value"} == {"state", "due_date", "role", "date"}
    assert all(c.single_valued for c in reg.classes.values() if c.kind == "value")
    assert len(reg.members) == 21 and "reference_rule.modified_time_weak" in reg.members
    assert len(registry.ASSERTION_PROPERTIES) == 19


def test_ensure_maps_everything_once_and_writes_nothing_the_second_time(tmp_path):
    env = Env(tmp_path)
    ids = env.store.registry_ids(env.store.marker)
    kinds = {}
    for (kind, _), _row in ids.items():
        kinds[kind] = kinds.get(kind, 0) + 1
    assert kinds == {"object_type": 16, "link_class": 9, "value_class": 5, "member": 21, "assertion_property": 19}
    before = env.lake.events
    counts = registry.ensure(env.reg, env.client, env.writer, env.store)
    assert env.lake.events == before and counts["created"] == 0 and counts["known"] == 70


def test_assertion_records_19_properties_and_no_aliases(tmp_path):
    env = Env(tmp_path)
    tid = env.store.registry_ids(env.store.marker)[("object_type", "assertion")]["lake_id"]
    names = [p["name"] for p in env.lake.t_get_properties(tid)["properties"]]
    assert len(names) == 19 and "Aliases" not in names
    person = env.store.registry_ids(env.store.marker)[("object_type", "person")]["lake_id"]
    assert "Aliases" in [p["name"] for p in env.lake.t_get_properties(person)["properties"]]


def test_a_type_of_the_same_name_is_found_not_created(tmp_path):
    env = Env(tmp_path, ensure=False)
    env.lake.t_create_type("people")
    registry.ensure(env.reg, env.client, env.writer, env.store)
    row = env.store.registry_ids(env.store.marker)[("object_type", "person")]
    assert row["mapped"] == "found"


def test_two_types_of_one_name_are_ambiguous(tmp_path):
    env = Env(tmp_path, ensure=False)
    env.lake.t_create_type("Person")
    env.lake.t_create_type("person")
    with pytest.raises(RegistryRefused) as e:
        registry.ensure(env.reg, env.client, env.writer, env.store)
    assert e.value.reason == "ambiguous_type"


def test_a_missing_mapped_id_is_refused(tmp_path):
    env = Env(tmp_path)
    pid = env.store.registry_ids(env.store.marker)[("object_type", "person")]["lake_id"]
    env.lake.objs[pid]["trashed"] = True
    with pytest.raises(RegistryRefused) as e:
        registry.ensure(env.reg, env.client, env.writer, env.store)
    assert e.value.reason == "registry_id_missing" and e.value.exit_code == 5


def test_an_older_registry_than_the_lake_is_refused(tmp_path):
    env = Env(tmp_path)
    ext = write(tmp_path, HEAD + TYPE.format(key="gadget", name="Gadget", parent="thing"))
    registry.ensure(registry.load_with_base([ext]), env.client, env.writer, env.store)
    with pytest.raises(RegistryRefused) as e:
        registry.ensure(env.reg, env.client, env.writer, env.store)
    assert e.value.reason == "registry_older_than_lake"


@pytest.mark.parametrize("text,reason", [
    (HEAD + TYPE.format(key="person", name="P", parent="thing"), "duplicate_key"),
    (HEAD + TYPE.format(key="gadget", name="G", parent="nothing"), "unknown_parent"),
    (HEAD + TYPE.format(key="a", name="A", parent="b") + TYPE.format(key="b", name="B", parent="a"), "cycle"),
    (HEAD + TYPE.format(key="Bad Key", name="G", parent="thing"), "bad_key"),
    (HEAD + TYPE.format(key="name", name="G", parent="thing"), "reserved_key"),
    (HEAD + TYPE.format(key="thing", name="G", parent="thing"), "reserved_key"),
    (HEAD + TYPE.format(key="g", name="G", parent="thing").replace('since = "0.2"', 'since = "0.3"'), "since_after_version"),
    (HEAD + TYPE.format(key="g", name="G", parent="thing") + 'bogus = 1\n', "unknown_field"),
    ('format = "other"\nversion = "0.2"\n', "bad_format"),
    (HEAD + '[[value_class]]\nkey = "w"\nname = "W"\nsubject_types = ["person"]\nvalue_kind = "numbers"\n'
     'object_types = ["person"]\nsince = "0.2"\n', "object_types_not_objects"),
    (HEAD + '[[value_class]]\nkey = "w"\nname = "W"\nsubject_types = ["nothing"]\nvalue_kind = "texts"\nsince = "0.2"\n',
     "unknown_type"),
    (HEAD + '[[value_class]]\nkey = "w"\nname = "role"\nsubject_types = ["person"]\nvalue_kind = "texts"\nsince = "0.2"\n',
     "name_collision"),
    (HEAD + '[[link_class]]\nkey = "role"\nname = "R"\nsubject_types = ["person"]\nsince = "0.2"\n', "duplicate_key"),
    (HEAD + '[[member]]\nkey = "state.open"\ntype = "state_vocabulary"\nname = "o"\nsince = "0.2"\n', "duplicate_key"),
])
def test_refused_registries(tmp_path, text, reason):
    with pytest.raises(RegistryRefused) as e:
        registry.load_with_base([write(tmp_path, text)])
    assert e.value.reason == reason and e.value.exit_code == 6


def test_a_faulty_file_writes_nothing(tmp_path):
    env = Env(tmp_path)
    before = env.lake.events
    with pytest.raises(RegistryRefused):
        registry.load_with_base([write(tmp_path, HEAD + 'bogus = 1\n')])
    assert env.lake.events == before


def test_an_extension_adds_and_ensures(tmp_path):
    env = Env(tmp_path)
    ext = write(tmp_path, HEAD + TYPE.format(key="gadget", name="Gadget", parent="thing")
                + '[[value_class]]\nkey = "weight"\nname = "Weight"\nsubject_types = ["gadget"]\nvalue_kind = "numbers"\n'
                  'single_valued = true\nsince = "0.2"\n')
    reg = registry.load_with_base([ext])
    registry.ensure(reg, env.client, env.writer, env.store)
    ids = env.store.registry_ids(env.store.marker)
    assert ("object_type", "gadget") in ids and ("value_class", "weight") in ids
    assert "Aliases" in [p["name"] for p in env.lake.t_get_properties(ids[("object_type", "gadget")]["lake_id"])["properties"]]
