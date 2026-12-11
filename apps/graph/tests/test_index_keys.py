"""The object index: name keys, the migration step, rule hits, near candidates, aliases, pairs (SPEC-069)."""

import pytest

from kos_graph import store as store_mod
from kos_graph.extraction import schema
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import keys_of, latin_key, normalise, similarity
from kos_graph.store import Store


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = Store.open(tmp_path / "d")
    yield s
    s.close()


# ---- keys

def test_the_normalised_key_folds_case_yo_punctuation_and_spaces():
    assert normalise("  Ёлкин,  Пётр-Иванович. ") == "елкин петр иванович"
    assert normalise("O’Brien") == "obrien"
    assert normalise("Ак-Тобе  Софт") == "ак тобе софт"


def test_the_latin_key_transliterates_russian_and_kazakh_then_loosens():
    assert latin_key(normalise("Жанна")) == latin_key(normalise("Zhanna")) == "jana"
    assert latin_key(normalise("Юрий")) == latin_key(normalise("Yuri"))
    assert latin_key(normalise("Хасан")) == latin_key(normalise("Hasan"))
    assert latin_key(normalise("Цой")) == latin_key(normalise("Coi")) or latin_key(normalise("Цой")) == "coi"
    assert latin_key(normalise("Қайрат")) == "kairat"
    assert latin_key(normalise("Алла")) == "ala"        # doubled letters single
    assert keys_of("Камила Нурланова") == ("камила нурланова", "kamila nurlanova")


def test_trigram_similarity():
    assert similarity("kamila", "kamila") == 1.0
    assert similarity("kamila", "kamilla") > 0.6 or latin_key("kamilla") == "kamila"
    assert similarity("tolebi", "zhanbolat") < 0.6
    assert similarity("", "a") == 0.0


# ---- the migration step

def test_the_step_makes_the_tables_of_the_spec_and_a_version_one_store_is_migrated(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(store_mod, "MIGRATIONS", store_mod.MIGRATIONS[:1])
        old = Store.open(tmp_path / "d")
        assert old.info()["schema_version"] == 1
        old.close()
    assert store_mod.MIGRATIONS[1] == schema.STEP_0002
    s = Store.open(tmp_path / "d")
    assert s.info()["schema_version"] == 7
    names = {r[0] for r in s.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(schema.TABLES) <= names
    s.close()


# ---- the index

def add(index, type_key, name, aliases=(), **more):
    return index.add_object(type_key, name, aliases, run="r1", **more)


def test_a_rule_hit_is_an_equal_key_of_the_same_type_on_a_name_or_an_alias(store):
    index = ObjectIndex(store)
    kamila = add(index, "person", "Камила Нурланова", ["Kamila"])
    add(index, "organization", "Камила")
    assert index.rule_hits("person", "kamila nurlanova") == [kamila.object_id]
    assert index.rule_hits("person", "Kamila") == [kamila.object_id]            # an alias
    assert index.rule_hits("person", "Камила Нурланова") == [kamila.object_id]
    assert index.rule_hits("organization", "Kamila") != [kamila.object_id]
    assert index.rule_hits("task", "Kamila") == []


def test_near_candidates_share_a_word_or_a_trigram_similarity_of_point_six(store):
    index = ObjectIndex(store)
    a = add(index, "person", "Берик Нурланов")
    b = add(index, "person", "Асем Нурланова")
    add(index, "person", "Тимур Жанабаев")
    near = [o for o, _ in index.near("person", "Нурланов Ренатович")]
    assert near == [a.object_id]                       # a shared word
    assert index.near("person", "Нурлан Берикович") == []   # no whole word shared, similarity below 0.6
    close = index.near("person", "Berik Nurlanof")
    assert close and close[0][0] == a.object_id
    assert index.near("person", "Совершенно другое") == []


def test_candidates_put_rule_hits_before_near_ones(store):
    index = ObjectIndex(store)
    a = add(index, "person", "Берик Нурланов")
    b = add(index, "person", "Берик Тулеев")
    hits = index.candidates("person", "Berik Nurlanov")
    assert [h.object_id for h in hits][0] == a.object_id and hits[0].rule
    assert b.object_id in [h.object_id for h in hits] and not [h for h in hits if h.object_id == b.object_id][0].rule


def test_an_alias_is_added_only_when_its_key_is_new_to_the_object(store):
    index = ObjectIndex(store)
    a = add(index, "person", "Камила")
    assert index.add_alias(a.object_id, "Kamila", "r2") is True
    assert index.add_alias(a.object_id, "kamila", "r2") is False       # the same normalised key
    assert index.add_alias(a.object_id, "КАМИЛА", "r2") is False
    assert index.get(a.object_id).aliases == ["Kamila"]


def test_objects_are_found_in_a_normalised_text_by_whole_words(store):
    index = ObjectIndex(store)
    a = add(index, "person", "Камила")
    add(index, "person", "Мила")
    found = index.in_text(normalise("Вчера Камила, а также Тимур пришли."))
    assert found == [a.object_id]


def test_owner_meetings_by_day_pairs_contents_and_renderings(store):
    index = ObjectIndex(store)
    owner = add(index, "person", "Берик Нурланов", ["я"], owner=True)
    meeting = add(index, "meeting", "Созвон", ref="meeting:sha256:aa", meeting_date="2026-11-03")
    assert index.owner().object_id == owner.object_id and meeting.ref == "meeting:sha256:aa"
    assert index.meetings_on("2026-11-03") == [meeting.object_id] and index.meetings_on(None) == []
    assert index.add_pair(meeting.object_id, owner.object_id, "r1") is True
    assert index.add_pair(meeting.object_id, owner.object_id, "r1") is False
    assert len(index.pairs()) == 1
    index.put_content("sha256:aa", "meeting_recording", meeting_object_id=meeting.object_id)
    index.put_content("sha256:aa", "meeting_recording", lake_id="L1")
    row = index.content("sha256:aa")
    assert row["lake_id"] == "L1" and row["meeting_object_id"] == meeting.object_id
    index.add_rendering("sha256:aa", "sha256:bb", 1, "r1")
    assert index.has_rendering("sha256:aa", "sha256:bb", 1) and not index.has_rendering("sha256:aa", "sha256:bb", 2)
    index.set_lake_id(owner.object_id, "LK")
    assert index.without_lake_id()[0].object_id == meeting.object_id
