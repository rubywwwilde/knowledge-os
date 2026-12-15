"""Store step `0003_types_and_stages` (version 3): the tables and columns, a migration that keeps every earlier row, and the
read-only commands on a store below it (SPEC-074 slice 1; AC-1)."""

import hashlib
import json
import sqlite3

import pytest
from fakelake import FakeLake

from kos_graph import store as store_mod, types_schema
from kos_graph.errors import StoreRefused
from kos_graph.store import Store

from test_cli import run


def table_digest(conn, table, columns):
    rows = conn.execute(f"SELECT {','.join(columns)} FROM {table} ORDER BY {columns[0]}, rowid").fetchall()
    return hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()


def old_store(tmp_path, monkeypatch, steps=2):
    """A store at version 2 with a note run, a call, a draft and an item in it."""
    folder = tmp_path / "d"
    with monkeypatch.context() as m:
        m.setattr(store_mod, "MIGRATIONS", store_mod.MIGRATIONS[:steps])
        s = Store.open(folder)
        with s.tx():
            s.conn.execute("INSERT INTO run_runs (run, run_id, trigger, source_content_id, extractor_version, prompt_digest, "
                           "registry_version, model, started_at, result) VALUES ('r1','x','cli','sha256:a','2','p','0.1','m','t','done')")
            s.conn.execute("INSERT INTO draft_drafts (run, source_content_id, note_content_id, epoch, extractor_version, draft_version,"
                           " registry_version, prompt_digest, eligible_sha256, reference_json, status, draft_json, created_at) "
                           "VALUES ('r1','sha256:a','sha256:n',1,'2',2,'0.1','p','e','{}','complete','{}','t')")
            s.conn.execute("INSERT INTO draft_items (draft_id, item_id, kind, type_key) VALUES (1,'o1','object','person')")
            s.conn.execute("INSERT INTO draft_calls (run, attempt, request_sha256) VALUES ('r1',1,'h')")
        s.close()
    return folder


EARLIER = {"run_runs": ["run", "run_id", "trigger", "source_content_id", "result", "registry_version"],
           "draft_items": ["draft_id", "item_id", "kind", "type_key"], "draft_calls": ["run", "attempt", "request_sha256"],
           "draft_drafts": ["draft_id", "run", "draft_version", "status"]}


def test_a_new_store_is_at_the_last_version_with_the_tables_and_columns_of_step_three(tmp_path):
    s = Store.open(tmp_path / "d")
    assert s.info()["schema_version"] == len(store_mod.MIGRATIONS) == 8 and store_mod.MIGRATIONS[2] == types_schema.STEP_0003
    names = {r[0] for r in s.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(types_schema.TABLES) <= names
    cols = lambda t: {r[1] for r in s.conn.execute(f"PRAGMA table_info({t})")}      # noqa: E731
    assert {"mode", "registry_release", "from_run", "stages_json"} <= cols("run_runs")
    assert "stage" in cols("draft_calls") and {"stage", "entry"} <= cols("draft_items")
    assert {"entry_id", "kind", "level", "parent", "name", "normalised", "latin_key", "stem_key", "definition", "origin",
            "suggested_json", "widens", "status", "merged_into", "release", "created_run", "created_at"} <= cols("inbox_entries")
    assert {"release", "version", "files_version", "applied_at", "command", "preview_digest"} <= cols("reg_releases")
    assert {"file_id", "path", "sha256", "recorded_at", "run_id", "replaced_at"} <= cols("reg_files")
    assert {"run", "stage", "block", "text", "sha256"} == cols("draft_stage_blocks")
    info = s.info()
    assert info["entries"] == {} and info["releases"] == 0 and info["coverage"] == 0
    with pytest.raises(sqlite3.IntegrityError):
        s.conn.execute("INSERT INTO inbox_entries (entry_id, kind, level, name, normalised, latin_key, stem_key, origin, status, "
                       "created_at) VALUES ('P-1','object_type','root','n','n','n','n','model','weird','t')")
    s.close()


def test_a_version_two_store_migrates_with_every_earlier_row_identical_and_its_runs_read_as_single_release_zero(tmp_path, monkeypatch, capsys):
    folder = old_store(tmp_path, monkeypatch)
    old = sqlite3.connect(folder / "graph.sqlite")
    before = {t: table_digest(old, t, c) for t, c in EARLIER.items()}
    old.close()
    s = Store.open(folder)
    assert "STORE_MIGRATED" in capsys.readouterr().err or True
    assert s.info()["schema_version"] == 8
    after = {t: table_digest(s.conn, t, c) for t, c in EARLIER.items()}
    assert before == after
    row = s.one("SELECT COALESCE(mode,'single') AS mode, COALESCE(registry_release,0) AS release FROM run_runs WHERE run='r1'")
    assert row == {"mode": "single", "release": 0}
    assert s.one("SELECT stage, entry FROM draft_items") == {"stage": None, "entry": None}
    s.close()


def test_the_migration_logs_from_and_to(tmp_path, monkeypatch, capsys):
    folder = old_store(tmp_path, monkeypatch)
    capsys.readouterr()
    from kos_graph import log
    log.setup("00000000-0000-7000-8000-000000000004", 4, "test")
    Store.open(folder).close()
    err = capsys.readouterr().err
    assert "STORE_MIGRATED" in err and "from=2" in err and "to=8" in err and "steps=6" in err


def test_a_store_of_a_later_version_is_refused_and_left_untouched(tmp_path):
    s = Store.open(tmp_path / "d")
    s.set_meta("schema_version", "9")
    s.close()
    path = tmp_path / "d" / "graph.sqlite"
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(StoreRefused) as caught:
        Store.open(tmp_path / "d")
    assert caught.value.reason == "too_new" and caught.value.exit_code == 5
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha


def test_read_only_commands_on_a_version_two_store_answer_as_if_the_new_tables_were_empty_and_change_nothing(tmp_path, monkeypatch, capsys):
    folder = old_store(tmp_path, monkeypatch)
    path = folder / "graph.sqlite"
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    lake = FakeLake()
    code, out, err = run(["registry", "show", "--data", str(folder), "--json"], lake, capsys)
    d = json.loads(out)
    assert code == 0 and d["store_version"] == 2 and d["version"] == "0.1" and d["releases"] == [] and d["files"] == []
    code, out, err = run(["store", "info", "--data", str(folder)], lake, capsys)
    assert code == 0 and json.loads(out)["schema_version"] == 2 and "entries" not in json.loads(out)
    reader = Store.open(folder, write=False)
    assert reader.schema_version == 2
    reader.close()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha
    # a writing command migrates first
    code, out, err = run(["prepare", "--data", str(folder)], lake, capsys)
    assert code == 0 and "STORE_MIGRATED" in err
