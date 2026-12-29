"""The store: one SQLite file with versioned migration steps, a lock for one writer, and the `asrt_` tables."""

from __future__ import annotations

import datetime as dt
import fcntl
import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from kos_graph import log
from kos_graph.errors import StoreRefused
from kos_graph.extraction.schema import STEP_0002, STEP_0006
from kos_graph.types_schema import STEP_0003

STEP_0001 = """
CREATE TABLE asrt_registry_ids (
  lake_marker TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL, lake_id TEXT NOT NULL, partner_id TEXT,
  registry_version TEXT NOT NULL, mapped TEXT NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY (lake_marker, kind, key));
CREATE TABLE asrt_refs (
  lake_marker TEXT NOT NULL, ref TEXT NOT NULL, lake_id TEXT NOT NULL, type_key TEXT NOT NULL, run_id TEXT NOT NULL,
  at TEXT NOT NULL, PRIMARY KEY (lake_marker, ref));
CREATE TABLE asrt_batches (
  batch_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, lake_marker TEXT NOT NULL, file TEXT NOT NULL,
  content_id TEXT NOT NULL, note_epoch INTEGER NOT NULL, note_content_id TEXT, reference_rule TEXT NOT NULL,
  reference_date TEXT, complete INTEGER NOT NULL, claims INTEGER NOT NULL, refused INTEGER NOT NULL DEFAULT 0,
  digest TEXT NOT NULL, received_at TEXT NOT NULL);
CREATE TABLE asrt_assertions (
  key TEXT PRIMARY KEY, core TEXT NOT NULL, lake_marker TEXT NOT NULL, lake_id TEXT,
  state TEXT NOT NULL CHECK (state IN ('pending','written')), subject_id TEXT NOT NULL, relation_key TEXT NOT NULL,
  relation_kind TEXT NOT NULL, value_kind TEXT NOT NULL, value TEXT NOT NULL, valid_from TEXT, valid_to TEXT,
  time_kind TEXT NOT NULL, precision TEXT NOT NULL, as_written TEXT, reference_date TEXT, reference_rule TEXT NOT NULL,
  origin TEXT NOT NULL, rule TEXT, file TEXT NOT NULL, content_id TEXT NOT NULL, note_epoch INTEGER NOT NULL,
  unit TEXT, byte_range TEXT, quote TEXT, run TEXT NOT NULL, recorded_on TEXT NOT NULL, status TEXT NOT NULL,
  entry_order INTEGER NOT NULL);
CREATE INDEX asrt_assertions_group ON asrt_assertions (lake_marker, subject_id, relation_key);
CREATE INDEX asrt_assertions_core ON asrt_assertions (lake_marker, core);
CREATE TABLE asrt_made_by (key TEXT NOT NULL REFERENCES asrt_assertions(key), batch_id INTEGER NOT NULL
  REFERENCES asrt_batches(batch_id), PRIMARY KEY (key, batch_id));
CREATE TABLE asrt_status_changes (key TEXT NOT NULL, old TEXT, new TEXT NOT NULL, run_id TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE asrt_contradictions (key_a TEXT NOT NULL, key_b TEXT NOT NULL, run_id TEXT NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY (key_a, key_b), CHECK (key_a < key_b));
CREATE TABLE asrt_runs (run_id TEXT PRIMARY KEY, command TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT,
  outcome TEXT, summary TEXT);
"""

# One ordered, append-only list of named steps; a committed step is never edited. SPEC-069 appends its own after this.
def _step_0004(conn) -> None:
    """SPEC-074 Amendment 1, item 2: recompute `stem_key` (and no other column) of `inbox_entries` and `inbox_forms` from the stored
    names and forms by the proposal stem key. Nothing is merged: entries that now share a key stay separate."""
    from kos_graph.inbox.keys import proposal_keys
    for table, id_cols, text_col in (("inbox_entries", "entry_id", "name"), ("inbox_forms", "entry_id, normalised", "form")):
        for row in conn.execute(f"SELECT {id_cols}, {text_col} FROM {table}").fetchall():
            *ids, text = row
            stem = proposal_keys(text)[2]
            where = " AND ".join(f"{c.strip()}=?" for c in id_cols.split(","))
            conn.execute(f"UPDATE {table} SET stem_key=? WHERE {where}", (stem, *ids))


STEP_0004 = ("0004_proposal_stem_keys", _step_0004)

# SPEC-069 amendment 34: the material a note run read (`text`, `transcripts`); an earlier row, and a fill run, reads as `text`.
STEP_0005 = ("0005_run_material", "ALTER TABLE run_runs ADD COLUMN material TEXT;")


# SPEC-069 amendments 37 and 38 and SPEC-074 Amendment 6: the empty-object trash (`asrt_emptied`), the retype ledger (`asrt_retypes`),
# a person's given name in the index, a requested type's `narrows`, why a status changed (a widening rejected, a retype undone), and
# the inbox's `origin: code` (a widening code proposes). The origin check is loosened in place: a CHECK that admits one more value
# leaves every stored row valid, so the table is not rebuilt (its children's foreign keys stay as they are).
STEP_0007_SQL = """
CREATE TABLE asrt_emptied (
  emptied_id INTEGER PRIMARY KEY AUTOINCREMENT, lake_marker TEXT NOT NULL, lake_id TEXT NOT NULL, run TEXT, batch_id INTEGER,
  file TEXT, content_id TEXT, assertions INTEGER NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT 'no_current_assertion',
  held_at TEXT, released_at TEXT, released_by TEXT, trashed_at TEXT, restored_at TEXT, restored_by TEXT
  CHECK (restored_by IS NULL OR restored_by IN ('command','claim','app')), restored_who TEXT, restored_basis TEXT, restore_run TEXT,
  restore_content_id TEXT);
CREATE INDEX asrt_emptied_object ON asrt_emptied (lake_marker, lake_id);
CREATE TABLE asrt_retypes (
  retype_id INTEGER PRIMARY KEY AUTOINCREMENT, lake_marker TEXT NOT NULL, lake_id TEXT NOT NULL, from_type TEXT NOT NULL,
  to_type TEXT NOT NULL, release INTEGER, entry TEXT, run TEXT, content_id TEXT, assertion_key TEXT, decided_by TEXT NOT NULL DEFAULT 'rule',
  at TEXT NOT NULL, undone_at TEXT, undone_by TEXT, undone_basis TEXT, undo_run TEXT);
CREATE INDEX asrt_retypes_object ON asrt_retypes (lake_marker, lake_id);
ALTER TABLE idx_objects ADD COLUMN given_key TEXT;
ALTER TABLE idx_objects ADD COLUMN given_differs INTEGER NOT NULL DEFAULT 0;
ALTER TABLE inbox_entries ADD COLUMN narrows TEXT;
ALTER TABLE asrt_status_changes ADD COLUMN reason TEXT;
ALTER TABLE asrt_status_changes ADD COLUMN entry TEXT;
ALTER TABLE asrt_status_changes ADD COLUMN basis TEXT
"""

ORIGIN_OLD = "origin IN ('model','owner','pack')"
ORIGIN_NEW = "origin IN ('model','owner','pack','code')"


def _step_0007(conn) -> None:
    for statement in _statements(STEP_0007_SQL):
        conn.execute(statement)
    (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='inbox_entries'").fetchone()
    if ORIGIN_OLD in sql:
        (version,) = conn.execute("PRAGMA schema_version").fetchone()
        conn.execute("PRAGMA writable_schema=ON")
        conn.execute("UPDATE sqlite_master SET sql=? WHERE type='table' AND name='inbox_entries'", (sql.replace(ORIGIN_OLD, ORIGIN_NEW),))
        conn.execute(f"PRAGMA schema_version={version + 1}")
        conn.execute("PRAGMA writable_schema=OFF")


STEP_0007 = ("0007_trash_retype_given", _step_0007)

# SPEC-104 part A4: the relabel of the material of runs already stored. `run_material_changes` holds one row per run whose material changed;
# `run_material_checks` one row per source whose note was read (by the relabel, or by a note run), so no command reads it again.
STEP_0008_SQL = """
CREATE TABLE run_material_changes (
  change_id INTEGER PRIMARY KEY AUTOINCREMENT, run TEXT NOT NULL, source_content_id TEXT NOT NULL, from_material TEXT,
  to_material TEXT NOT NULL, at TEXT NOT NULL, operation_id TEXT);
CREATE INDEX run_material_changes_source ON run_material_changes (source_content_id);
CREATE TABLE run_material_checks (
  source_content_id TEXT PRIMARY KEY, outcome TEXT NOT NULL CHECK (outcome IN ('read','refused','gone')), material TEXT,
  checked_at TEXT NOT NULL, operation_id TEXT)
"""
STEP_0008 = ("0008_run_material", STEP_0008_SQL)

MIGRATIONS: list[tuple] = [("0001_store_and_assertions", STEP_0001), STEP_0002, STEP_0003, STEP_0004, STEP_0005, STEP_0006, STEP_0007,
                           STEP_0008]

ASSERTION_COLUMNS = ("key", "core", "lake_marker", "lake_id", "state", "subject_id", "relation_key", "relation_kind",
                     "value_kind", "value", "valid_from", "valid_to", "time_kind", "precision", "as_written",
                     "reference_date", "reference_rule", "origin", "rule", "file", "content_id", "note_epoch", "unit",
                     "byte_range", "quote", "run", "recorded_on", "status", "entry_order")


def now_iso() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class Store:
    def __init__(self, conn: sqlite3.Connection, path: Path, lock_fd: int | None):
        self.conn = conn
        self.path = path
        self._lock_fd = lock_fd
        self.schema_version = len(MIGRATIONS)   # the version the file is at (a read-only open may find an older one)
        self._changes: dict = {}
        self._read_to = 0

    # --- opening
    @classmethod
    def open(cls, folder: str | os.PathLike, *, write: bool = True, lock: bool = True) -> "Store":
        """Open (and for a writer, create and migrate) the store in `folder`. A reader opens read-only, takes no lock."""
        folder = Path(folder)
        path = folder / "graph.sqlite"
        if not write:
            if not path.is_file():
                log.event(9, "store", "STORE_REFUSED", reason="unreadable")
                raise StoreRefused("unreadable")
            try:
                conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30, isolation_level=None)
                version = _version(conn)
            except sqlite3.Error:
                log.event(9, "store", "STORE_REFUSED", reason="unreadable")
                raise StoreRefused("unreadable") from None
            if version > len(MIGRATIONS):
                conn.close()
                log.event(9, "store", "STORE_REFUSED", reason="too_new")
                raise StoreRefused("too_new")
            log.event(7, "store", "STORE_OPENED", schema_version=version, action="opened")
            reader = cls(conn, path, None)
            reader.schema_version = version
            return reader
        lock_fd = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.event(9, "store", "STORE_REFUSED", reason="unreadable")
            raise StoreRefused("unreadable") from None
        if lock:
            lock_fd = os.open(folder / "graph.lock", os.O_RDWR | os.O_CREAT, 0o644)
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(lock_fd)
                log.event(9, "store", "STORE_REFUSED", reason="in_use")
                raise StoreRefused("in_use") from None
        existed = path.exists()
        try:
            conn = sqlite3.connect(path, timeout=30, isolation_level=None)
            version = _version(conn)  # read first: a refusal must change nothing in the file
        except sqlite3.Error:
            _release(lock_fd)
            log.event(9, "store", "STORE_REFUSED", reason="unreadable")
            raise StoreRefused("unreadable") from None
        if version > len(MIGRATIONS):
            conn.close()
            _release(lock_fd)
            log.event(9, "store", "STORE_REFUSED", reason="too_new")
            raise StoreRefused("too_new")
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            conn.close()
            _release(lock_fd)
            log.event(9, "store", "STORE_REFUSED", reason="unreadable")
            raise StoreRefused("unreadable") from None
        store = cls(conn, path, lock_fd)
        store.migrate(version)
        log.event(7, "store", "STORE_OPENED", schema_version=len(MIGRATIONS), action="opened" if existed and version else "created")
        return store

    def migrate(self, version: int) -> None:
        if version >= len(MIGRATIONS):
            return
        steps = MIGRATIONS[version:]
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            for _name, sql in steps:
                if callable(sql):
                    sql(self.conn)
                    continue
                for statement in _statements(sql):
                    self.conn.execute(statement)
            self.conn.execute("INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)", (str(len(MIGRATIONS)),))
            if version == 0:
                self.conn.execute("INSERT OR IGNORE INTO meta VALUES ('store_id', ?)", (str(uuid.uuid7()),))
                self.conn.execute("INSERT OR IGNORE INTO meta VALUES ('created_at', ?)", (now_iso(),))
            self.conn.execute("COMMIT")
        except sqlite3.Error:
            self.conn.execute("ROLLBACK")
            raise
        log.event(8, "store", "STORE_MIGRATED", **{"from": version, "to": len(MIGRATIONS), "steps": len(steps)})

    def close(self) -> None:
        try:
            self.conn.close()
        finally:
            _release(self._lock_fd)
            self._lock_fd = None

    @contextmanager
    def tx(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    # --- helpers
    def q(self, sql: str, args=()) -> list[sqlite3.Row]:
        cur = self.conn.execute(sql, args)
        cols = [c[0] for c in cur.description] if cur.description else []
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def one(self, sql: str, args=()):
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))

    @property
    def marker(self) -> str | None:
        return self.meta("test_lake_marker")

    def info(self) -> dict:
        counts = {}
        for (name,) in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND (name LIKE 'asrt_%' OR name LIKE 'draft_%' OR name LIKE 'idx_%' OR name LIKE 'run_%' OR name LIKE 'reg_%' OR name LIKE 'inbox_%') ORDER BY name"):
            counts[name] = self.conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        info = {"schema_version": int(self.meta("schema_version") or 0), "store_id": self.meta("store_id"),
                "created_at": self.meta("created_at"), "test_lake_marker": self.marker,
                "test_lake_marked_at": self.meta("test_lake_marked_at"), "counts": counts}
        if "inbox_entries" in counts:            # SPEC-074: entries by status, releases and coverage rows
            info["entries"] = {r["status"]: r["n"] for r in self.q(
                "SELECT status, COUNT(*) AS n FROM inbox_entries GROUP BY status ORDER BY status")}
            info["releases"] = counts["reg_releases"]
            info["coverage"] = counts["reg_coverage"]
        return info

    # --- registry ids
    def registry_ids(self, marker: str) -> dict:
        return {(r["kind"], r["key"]): r for r in self.q("SELECT * FROM asrt_registry_ids WHERE lake_marker=?", (marker,))}

    def put_registry_id(self, marker, kind, key, lake_id, partner_id, version, mapped) -> None:
        self.conn.execute("INSERT OR REPLACE INTO asrt_registry_ids VALUES (?,?,?,?,?,?,?,?)",
                          (marker, kind, key, lake_id, partner_id, version, mapped, now_iso()))

    # --- refs
    def get_ref(self, marker, ref):
        return self.one("SELECT * FROM asrt_refs WHERE lake_marker=? AND ref=?", (marker, ref))

    def put_ref(self, marker, ref, lake_id, type_key, run_id) -> None:
        self.conn.execute("INSERT INTO asrt_refs VALUES (?,?,?,?,?,?)", (marker, ref, lake_id, type_key, run_id, now_iso()))

    # --- batches
    def add_batch(self, **f) -> int:
        cur = self.conn.execute(
            "INSERT INTO asrt_batches (run_id, lake_marker, file, content_id, note_epoch, note_content_id, reference_rule,"
            " reference_date, complete, claims, refused, digest, received_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f["run_id"], f["lake_marker"], f["file"], f["content_id"], f["note_epoch"], f["note_content_id"],
             f["reference_rule"], f["reference_date"], int(f["complete"]), f["claims"], 0, f["digest"], now_iso()))
        return cur.lastrowid

    def set_batch_refused(self, batch_id: int, refused: int) -> None:
        self.conn.execute("UPDATE asrt_batches SET refused=? WHERE batch_id=?", (refused, batch_id))

    # --- assertions
    def get_assertion(self, key):
        return self.one("SELECT * FROM asrt_assertions WHERE key=?", (key,))

    def insert_assertion(self, row: dict) -> None:
        cols = ",".join(ASSERTION_COLUMNS)
        self.conn.execute(f"INSERT INTO asrt_assertions ({cols}) VALUES ({','.join('?' * len(ASSERTION_COLUMNS))})",
                          [row.get(c) for c in ASSERTION_COLUMNS])

    def next_entry(self) -> int:
        return (self.conn.execute("SELECT COALESCE(MAX(entry_order),0) FROM asrt_assertions").fetchone()[0]) + 1

    def set_lake_id(self, key, lake_id) -> None:
        self.conn.execute("UPDATE asrt_assertions SET lake_id=? WHERE key=?", (lake_id, key))

    def set_written(self, key) -> None:
        self.conn.execute("UPDATE asrt_assertions SET state='written' WHERE key=?", (key,))

    def last_change(self) -> int:
        """The number of the last status change: what an entry finds, before it makes its own (the rows are only ever added)."""
        return self.conn.execute("SELECT COALESCE(MAX(rowid),0) FROM asrt_status_changes").fetchone()[0]

    def changes(self, keys) -> list:
        """The rows of `asrt_status_changes` about these facts, in order, each with its number `n`. The table has no index by fact, so it is read
        once, and then only what was added."""
        for r in self.q("SELECT rowid AS n, * FROM asrt_status_changes WHERE rowid>? ORDER BY rowid", (self._read_to,)):
            self._changes.setdefault(r["key"], []).append(r)
            self._read_to = r["n"]
        return sorted((r for key in keys for r in self._changes.get(key, ())), key=lambda r: r["n"])

    def add_note(self, key, run_id, reason) -> str:
        """A row that changes no status and keeps what an entry saw of the fact's value on the page (`byhand`). Returns its time."""
        at = now_iso()
        self.conn.execute("INSERT INTO asrt_status_changes (key, old, new, run_id, at, reason) "
                          "SELECT key, status, status, ?, ?, ? FROM asrt_assertions WHERE key=?", (run_id, at, reason, key))
        return at

    def set_status(self, key, old, new, run_id, reason=None, entry=None, basis=None) -> None:
        with self.tx():
            self.conn.execute("UPDATE asrt_assertions SET status=? WHERE key=?", (new, key))
            self.conn.execute("INSERT INTO asrt_status_changes (key, old, new, run_id, at, reason, entry, basis) VALUES (?,?,?,?,?,?,?,?)",
                              (key, old, new, run_id, now_iso(), reason, entry, basis))

    def made_by(self, key, batch_id) -> None:
        self.conn.execute("INSERT OR IGNORE INTO asrt_made_by VALUES (?,?)", (key, batch_id))

    def group_rows(self, marker, subject, relation):
        return self.q("SELECT * FROM asrt_assertions WHERE lake_marker=? AND subject_id=? AND relation_key=? AND state='written'",
                      (marker, subject, relation))

    def all_groups(self, marker):
        return [(r["subject_id"], r["relation_key"]) for r in self.q(
            "SELECT DISTINCT subject_id, relation_key FROM asrt_assertions WHERE lake_marker=? AND state='written' "
            "ORDER BY subject_id, relation_key", (marker,))]

    def add_contradiction(self, a, b, run_id) -> bool:
        a, b = sorted((a, b))
        cur = self.conn.execute("INSERT OR IGNORE INTO asrt_contradictions VALUES (?,?,?,?)", (a, b, run_id, now_iso()))
        return cur.rowcount == 1

    # --- runs
    def start_run(self, run_id, command) -> None:
        self.conn.execute("INSERT OR IGNORE INTO asrt_runs (run_id, command, started_at) VALUES (?,?,?)",
                          (run_id, command, now_iso()))

    def end_run(self, run_id, outcome, summary_json) -> None:
        self.conn.execute("UPDATE asrt_runs SET ended_at=?, outcome=?, summary=? WHERE run_id=?",
                          (now_iso(), outcome, summary_json, run_id))


def _version(conn) -> int:
    try:
        row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(row[0]) if row else 0


def _statements(sql: str):
    # One statement per `;` is enough: the step text holds no `;` inside a literal.
    return [s.strip() for s in sql.split(";") if s.strip()]


def _release(fd) -> None:
    if fd is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
