"""Durable description scheduling, results and restart against the real Door store."""

import sqlite3
from contextlib import closing, contextmanager

from memory_os.door import Door
from memory_os.door_store import SCHEMA_VERSION
from test_door import make_source


@contextmanager
def running(instance, role=None, hooks=None):
    door = Door(instance, hooks, roles=role)
    door.start()
    try:
        yield door
    finally:
        door.close()


def test_upgrade_schema_one_preserves_final_no_model_note(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    with running(instance) as door:
        legacy = door.submit(str(source), 3, "submit")
        events = door.changes(0, 200, digest, "feed")["items"]
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        for index in ("due_convert", "due_describe", "failed_convert", "failed_describe"):
            db.execute(f"DROP INDEX {index}")  # the status indexes of this version, which an old file lacks
        for column in ("note_sha256", "note_bytes", "previous_note_sha256", "convert_pages", "convert_model", "describe",
                       "describe_reason", "describe_at", "describe_model", "provenance", "legacy_description"):
            db.execute(f"ALTER TABLE items DROP COLUMN {column}")
        db.execute("PRAGMA user_version = 1")

    with running(instance) as door:
        upgraded = door.get(digest, 0, "legacy")
        assert upgraded["final"] and upgraded["reason"] == "not_described"
        assert upgraded["note"] == legacy["note"]
        assert door.changes(0, 200, digest, "feed")["items"] == events
        # SPEC-031: the chain 1 -> ... -> SCHEMA_VERSION runs on an old instance. The layer's own step (7 -> 8)
        # adds the publication sequence and the fragment-metadata table (9: the kept base of SPEC-114), so the version is the store's current one.
        assert SCHEMA_VERSION == 10 and door.status("status")["schema_version"] == SCHEMA_VERSION
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        assert "publication_seq" in {row[1] for row in db.execute("PRAGMA table_info(items)")}
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name = 'fragment_metadata'").fetchone()


