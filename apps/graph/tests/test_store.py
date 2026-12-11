import hashlib
import sqlite3

import pytest

from kos_graph import store as store_mod
from kos_graph.errors import StoreRefused
from kos_graph.store import Store


def test_a_new_store_is_at_the_last_version_with_the_asrt_tables_and_those_of_the_extraction(tmp_path):
    s = Store.open(tmp_path / "d")
    info = s.info()
    assert info["schema_version"] == len(store_mod.MIGRATIONS) == 7 and info["store_id"] and info["created_at"]
    assert [t for t in sorted(info["counts"]) if t.startswith("asrt_")] == [
        "asrt_assertions", "asrt_batches", "asrt_contradictions", "asrt_emptied", "asrt_made_by", "asrt_refs", "asrt_registry_ids",
        "asrt_retypes", "asrt_runs", "asrt_status_changes"]
    assert {"draft_drafts", "idx_objects", "run_runs"} <= set(info["counts"])
    assert s.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    s.close()


def test_migration_steps_are_applied_in_order_and_once(tmp_path, monkeypatch):
    s = Store.open(tmp_path / "d")
    store_id = s.meta("store_id")
    s.close()
    monkeypatch.setattr(store_mod, "MIGRATIONS", store_mod.MIGRATIONS + [("0008_later", "CREATE TABLE draft_x (a TEXT)")])
    s = Store.open(tmp_path / "d")
    assert s.info()["schema_version"] == 8 and s.meta("store_id") == store_id
    assert s.conn.execute("SELECT COUNT(*) FROM draft_x").fetchone()[0] == 0
    s.close()
    s = Store.open(tmp_path / "d")
    assert s.info()["schema_version"] == 8
    s.close()


def test_a_newer_store_is_refused_and_left_untouched(tmp_path):
    s = Store.open(tmp_path / "d")
    s.set_meta("schema_version", "999")
    s.close()
    path = tmp_path / "d" / "graph.sqlite"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(StoreRefused) as e:
        Store.open(tmp_path / "d")
    assert e.value.reason == "too_new" and e.value.exit_code == 5
    with pytest.raises(StoreRefused):
        Store.open(tmp_path / "d", write=False)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_a_second_writer_is_refused_and_a_reader_is_not(tmp_path):
    s = Store.open(tmp_path / "d")
    with pytest.raises(StoreRefused) as e:
        Store.open(tmp_path / "d")
    assert e.value.reason == "in_use" and e.value.exit_code == 3
    reader = Store.open(tmp_path / "d", write=False)
    assert reader.info()["schema_version"] == 7
    with pytest.raises(sqlite3.OperationalError):
        reader.conn.execute("INSERT INTO meta VALUES ('x','y')")
    reader.close()
    s.close()
    Store.open(tmp_path / "d").close()


def test_a_missing_store_cannot_be_read(tmp_path):
    with pytest.raises(StoreRefused) as e:
        Store.open(tmp_path / "none", write=False)
    assert e.value.reason == "unreadable"
