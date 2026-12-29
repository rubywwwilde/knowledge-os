"""The backup, the check after an update and a restore know `door.sqlite3` by its whole shape, indexes included (KwizBackup.py). An index
that this code adds makes every one of them refuse the store. The server's KwizStoreShapes.test.ts asks the same of every named store."""

import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from memory_os.door_store import DATABASE_NAME, DoorStore

SERVER = Path(__file__).resolve().parents[2] / "server/src"


@pytest.mark.parametrize("made_by", ["this code", "the published build"])
def test_the_store_has_the_shape_the_backup_names(tmp_path, made_by):
    spec = importlib.util.spec_from_file_location("kwiz_backup", SERVER / "KwizBackup.py")
    backup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup)
    if made_by == "the published build":
        published = json.loads((SERVER / "fixtures/published-stores.json").read_text())["stores"][DATABASE_NAME]
        with closing(sqlite3.connect(tmp_path / DATABASE_NAME)) as db:
            for statement in published["statements"]:
                db.execute(statement)
            db.execute(f"PRAGMA user_version = {published['version']}")
            db.commit()
            assert backup.shape(db) == published["shape"] == backup.EARLIER[DATABASE_NAME]
    DoorStore(tmp_path).close()
    with closing(sqlite3.connect(tmp_path / DATABASE_NAME)) as db:
        assert backup.shape(db) == backup.SCHEMAS[DATABASE_NAME]
