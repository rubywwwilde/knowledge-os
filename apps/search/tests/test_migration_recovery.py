"""A search migration must never commit only part of its replacement schema (SPEC-348)."""

import signal
import sqlite3
import subprocess
import sys

import pytest

from kos_search.cut import cut_note
from kos_search.store import CUT_VERSION, DB_NAME, Index
from support import content_id, note_id, plain_note


def seed(path):
    index = Index(path).open(publisher_id="first")
    try:
        old, new, hidden = (content_id(name) for name in ("old", "new", "hidden"))
        raw = plain_note("text", "# Crane\n\nA grey crane in the reeds.\n")
        index.replace_note(old, note_id(raw), 1, len(raw), cut_note(raw))
        index.put_holders([(old, ["plan"]), (hidden, ["aside"])])
        index.put_holders([(old, []), (new, ["plan"]), (hidden, [], True)])
        index.set_meta("cut_version", "0")
        index.set_meta("model_id", "test")
        index.set_meta("dims", "4")
    finally:
        index.close()
    return old, new, hidden


def assert_links(db, old, new, hidden):
    assert [tuple(r) for r in db.execute("SELECT * FROM holders")] == [(new, "plan")]
    assert {tuple(r) for r in db.execute("SELECT * FROM note_files")} == {(old, "plan"), (new, "plan"), (hidden, "aside")}
    assert [tuple(r) for r in db.execute("SELECT * FROM in_trash")] == [(hidden,)]
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("stop", ["CREATE TABLE notes", "COMMIT"])
def test_interrupted_rebuild_leaves_the_old_index_then_retries_twice(tmp_path, stop):
    links = seed(tmp_path)
    crash = """
import os, signal, sqlite3, sys
from kos_search.store import Index
connect = sqlite3.connect
started = False
def trace(sql):
    global started
    if sql.strip().startswith("CREATE TABLE meta"):
        started = True
    if started and sql.strip().startswith(sys.argv[2]):
        os.kill(os.getpid(), signal.SIGKILL)
def traced(*args, **kwargs):
    db = connect(*args, **kwargs)
    db.set_trace_callback(trace)
    return db
sqlite3.connect = traced
Index(sys.argv[1]).open()
"""
    proc = subprocess.run([sys.executable, "-B", "-c", crash, str(tmp_path), stop], timeout=30)
    assert proc.returncode == -signal.SIGKILL
    db = sqlite3.connect(tmp_path / DB_NAME)
    try:
        assert_links(db, *links)
        assert db.execute("SELECT value FROM meta WHERE key='cut_version'").fetchone() == ("0",)
        assert db.execute("SELECT content_id FROM notes").fetchall() == [(links[0],)]
        assert db.execute("SELECT count(*) FROM words").fetchone()[0] > 0
    finally:
        db.close()
    for action in ("emptied", "opened"):
        index = Index(tmp_path).open()
        try:
            assert index.action == action
            assert_links(index.w, *links)
            assert index.meta("cut_version") == str(CUT_VERSION)
            assert index.meta("publisher_id") == "first"
            assert index.meta("model_id") == "test" and index.meta("dims") == "4"
            assert index.w.execute("SELECT count(*) FROM notes").fetchone()[0] == 0
        finally:
            index.close()


def test_failure_before_commit_releases_the_lock_and_publisher_change_starts_clean(tmp_path, monkeypatch):
    seed(tmp_path)
    with monkeypatch.context() as patch:
        def fail(*args):
            raise sqlite3.OperationalError("disk full")

        patch.setattr(Index, "set_meta", fail)
        with pytest.raises(sqlite3.OperationalError, match="disk full"):
            Index(tmp_path).open(publisher_id="second")

    index = Index(tmp_path).open(publisher_id="second")
    try:
        assert index.action == "emptied"
        assert index.meta("publisher_id") == "second"
        for table in ("holders", "note_files", "in_trash"):
            assert index.w.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    finally:
        index.close()
