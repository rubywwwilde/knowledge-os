"""Every file carries the method that read it and the one that described it, on every way a note is made, kept, given back or made again, so
that a later release can tell which files its better method should renew. Invented files; Docling and the description are doubles."""

import hashlib
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from memory_os import harness_passes, methods
from memory_os.door_store import DATABASE_NAME, SCHEMA_VERSION, DoorStore
from memory_os.routes import FORMATS
from test_a2_later_reading import (OPERATION, described, page, partly_read, rows_of, stand, wait_for)  # noqa: F401
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_failed_reread import FAILED, breaks, finished, press, recording
from test_kept_note import four_read

FIXTURES = Path(__file__).parent / "fixtures"
MARKS = ("convert_method", "describe_method", "describe_rules")
PINNED = {name: digest for name, (_, digest) in methods.DESCRIPTION.items()}      # both read before a test replaces them
digest_of = harness_passes.rules_sha256.__wrapped__      # without its cache
RULES = {name: harness_passes.rules_sha256(name == "media") for name in methods.DESCRIPTION}
FIRST, SECOND = "1" * 64, "2" * 64


def marks(row):
    return tuple(row[name] for name in MARKS)


def next_release(monkeypatch):
    """The methods of a later release: another number for every kind and other prompts."""
    for kind in methods.READING:
        monkeypatch.setitem(methods.READING, kind, 2)
    for name in methods.DESCRIPTION:
        monkeypatch.setitem(methods.DESCRIPTION, name, (2, SECOND))
    monkeypatch.setattr(harness_passes, "rules_sha256", lambda media: SECOND)


@pytest.fixture(autouse=True)
def first_release(monkeypatch):
    for kind in methods.READING:
        monkeypatch.setitem(methods.READING, kind, 1)
    for name in methods.DESCRIPTION:
        monkeypatch.setitem(methods.DESCRIPTION, name, (1, FIRST))
    monkeypatch.setattr(harness_passes, "rules_sha256", lambda media: FIRST)


# --- the decision about the number ---------------------------------------------------------------------------------------------------

def test_a_change_of_the_prompts_or_class_rules_asks_for_a_decision_about_the_number():
    assert RULES == PINNED, (
        "The prompts or class rules of a description have changed. Decide in memory_os/methods.py, DESCRIPTION: should the files described "
        "until now be described again? If so, raise the number of each entry that differs and pin its new digest; if the change is no "
        f"reason to renew them, only pin the new digest. The digests now: {RULES}")


@pytest.mark.parametrize("figure", ["points_limit", "mentions_limit"])
@pytest.mark.parametrize("above, to", [(0, 2_000), (2_000, 8_000), (8_000, 30_000), (30_000, 10**9)])
def test_the_digest_knows_the_figures_that_a_text_of_any_size_gets(monkeypatch, figure, above, to):
    real = getattr(harness_passes, figure)
    monkeypatch.setattr(harness_passes, figure, lambda chars: real(chars) + (above < chars <= to))
    assert digest_of(False) != RULES["text"] and digest_of(True) != RULES["media"]


def test_every_kind_that_can_be_read_has_a_number_of_its_own():
    assert set(methods.READING) == FORMATS | {"text", "pdf", "media"}


# --- a store of the release before ---------------------------------------------------------------------------------------------------

def schema_10(folder):
    """A store that the code of schema 10 made (fixtures/door-schema-10.sql is its dump)."""
    with closing(sqlite3.connect(folder / DATABASE_NAME)) as db:
        db.executescript((FIXTURES / "door-schema-10.sql").read_text())
        return contents(db)


def contents(db):
    """Every row of every table, by the columns of schema 10, with the text as bytes."""
    db.text_factory = bytes
    db.row_factory = sqlite3.Row
    tables = [row[0].decode() for row in db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")]
    return {table: [{name: row[name] for name in row.keys() if name not in (*MARKS, "reread_failed", "reread_step")}
                    for row in db.execute(f"SELECT * FROM {table} ORDER BY 1")] for table in tables}


def test_a_store_of_schema_10_opens_with_every_byte_as_it_was_and_its_files_older_unknown(tmp_path):
    before = schema_10(tmp_path)
    assert len(before["items"]) == 7 and sum(row["note"] is not None for row in before["items"]) == 4
    with closing(DoorStore(tmp_path)) as store:
        assert store.migrated and store.db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 11
    with closing(sqlite3.connect(tmp_path / DATABASE_NAME)) as db:
        spec = importlib.util.spec_from_file_location("kwiz_backup", Path(__file__).resolve().parents[2] / "server/src/KwizBackup.py")
        backup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(backup)
        assert backup.shape(db) == backup.SCHEMAS[DATABASE_NAME]
        assert db.execute(f"SELECT DISTINCT {', '.join(MARKS)}, reread_failed, reread_step FROM items").fetchall() == [(None,) * 5]
        assert contents(db) == before


def test_a_note_kept_beside_by_schema_10_comes_back_as_older_unknown(tmp_path):
    schema_10(tmp_path)
    with closing(DoorStore(tmp_path)) as store:
        item = next(item for item in store.db.execute("SELECT * FROM items WHERE convert = 'waiting' AND previous_note IS NOT NULL"))
        store.started(item, "u")
        store.give_back(item, "u", "failed", "docling_failed", None, store.replaced(item), 1)
        row = store.item(item["item_id"])
        assert marks(row) == (None, None, None) and row["describe"] == "done" and row["reread_failed"] == "docling_failed"


# --- the ways a result is made, kept and given back ----------------------------------------------------------------------------------

def test_the_answers_show_the_marks_beside_the_model(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        _, digest, row = finished(stand, service)
        assert marks(row) == (1, 1, FIRST)
        for answer in (service.get(digest, 0, OPERATION), rows_of(service, digest)):
            assert answer["stages"]["convert"]["method"] == 1
            assert {name: answer["stages"]["describe"][name] for name in ("model", "method", "rules")} == {"model": "m-local", "method": 1,
                                                                                                          "rules": FIRST}
        stand.write("UPDATE items SET convert_method = NULL, describe_method = NULL, describe_rules = NULL")
        stages = service.get(digest, 0, OPERATION)["stages"]
        assert "method" not in stages["convert"] and not {"method", "rules"} & set(stages["describe"])


def test_a_whole_start_takes_the_marks_of_now_and_a_failed_one_keeps_those_of_then(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        _, digest, _ = finished(stand, service)
        next_release(monkeypatch)
        breaks(monkeypatch, FAILED)
        press(service, stand, digest)
        assert marks(stand.row(digest)) == (1, 1, FIRST)
        press(service, stand, digest)
        assert marks(stand.row(digest)) == (2, 2, SECOND)


def test_a_note_that_stays_because_its_text_would_be_lost_keeps_its_marks(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    digest, before = four_read(stand, monkeypatch)
    next_release(monkeypatch)
    stand.page.down()
    with stand.door() as service:
        press(service, stand, digest)
        after = stand.row(digest)
        assert after["note"] == before["note"] and marks(after) == marks(before) == (1, 1, FIRST)


def test_enrich_again_gives_the_description_a_new_mark_and_leaves_the_texts(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand, failing=1)
    with stand.door() as service:
        path, digest = stand.source()
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "failed")
        assert marks(stand.row(digest)) == (1, None, None)      # no description, no mark
        next_release(monkeypatch)
        service.again(digest, 0, OPERATION, step="describe")
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert marks(stand.row(digest)) == (1, 2, SECOND)


def test_pictures_read_later_give_the_file_the_marks_of_that_reading(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        digest = partly_read(stand, service)
        assert marks(stand.row(digest)) == (1, None, None)
        next_release(monkeypatch)
        stand.page.up()
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert stand.outcomes() == ["published"] and marks(stand.row(digest)) == (2, 2, SECOND)


def test_a_recordings_description_keeps_its_mark_until_another_one_is_finished(tmp_path, monkeypatch):
    with closing(DoorStore(tmp_path)) as store:
        item_id = recording(store)      # its second description failed: the note still has the first one
        assert marks(store.item(item_id)) == (1, 1, FIRST)
        next_release(monkeypatch)
        store.reopen_for_description(item_id)
        assert marks(store.item(item_id)) == (1, 1, FIRST)
        item = store.item(item_id)
        store.started(item, "u4", "describe")
        store.finish_description(item, "u4", "done", "described", "m-local", {"markdown": "x", "sha256": hashlib.sha256(b"x").hexdigest()}, 1)
        assert marks(store.item(item_id)) == (1, 2, SECOND)
