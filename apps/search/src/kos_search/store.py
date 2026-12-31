"""The index: one SQLite file (WAL) under the index directory, derived from the notes the server sends (SPEC-063, "The index").

Tables a Verifier reads: `meta`, `notes`, `holders`, `note_files`, `note_terms`, `units`, `cards`. The words, exact and vector
data live in `docs` (one row per unit and per card that points at a unit, plus the note card), `words` (FTS5 over stems, rowid
= `docs.doc`) and `vectors`.
"""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from kos_search.cut import Card, Cut, Unit
from kos_search.textproc import fold, stems_of

INDEX_VERSION = 2
CUT_VERSION = 16   # 16: a unit's context holds every heading above it; 15: a unit holds at most `semantic.UNIT_BYTES` bytes, so it reaches the answer writer whole
DB_NAME = "index.sqlite3"
LOCK_NAME = "index.lock"
KEEP_PUBLISHER = object()

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE notes(nid INTEGER PRIMARY KEY AUTOINCREMENT, content_id TEXT NOT NULL UNIQUE, note_content_id TEXT NOT NULL,
  epoch INTEGER NOT NULL, kind TEXT, doc_type TEXT, topic TEXT, reader TEXT NOT NULL, reader_refusal TEXT,
  units INTEGER NOT NULL, cards INTEGER NOT NULL, indexed_at TEXT NOT NULL, bytes INTEGER NOT NULL,
  publication_seq INTEGER, metadata_sha256 TEXT, metadata_json TEXT, metadata_refused_sha256 TEXT, metadata_refusal TEXT);
CREATE TABLE IF NOT EXISTS holders(content_id TEXT NOT NULL, file_id TEXT NOT NULL, PRIMARY KEY(content_id, file_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS holders_file ON holders(file_id);
CREATE TABLE IF NOT EXISTS note_files(content_id TEXT NOT NULL, file_id TEXT NOT NULL, PRIMARY KEY(content_id, file_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS note_files_file ON note_files(file_id);
CREATE TABLE IF NOT EXISTS in_trash(content_id TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE note_terms(content_id TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL,
  PRIMARY KEY(content_id, field, value)) WITHOUT ROWID;
CREATE INDEX note_terms_value ON note_terms(field, value);
CREATE TABLE units(content_id TEXT NOT NULL, unit_id TEXT NOT NULL, ordinal INTEGER NOT NULL, family TEXT NOT NULL, anchor TEXT,
  note_start INTEGER NOT NULL, note_end INTEGER NOT NULL, source_start INTEGER, source_end INTEGER, decoding TEXT NOT NULL,
  page_first INTEGER, page_last INTEGER, start_ms INTEGER, end_ms INTEGER, segment_first INTEGER, segment_last INTEGER,
  slide INTEGER, sheet INTEGER, sheet_name TEXT, columns TEXT, row_first INTEGER, row_last INTEGER, context TEXT NOT NULL,
  text TEXT NOT NULL, lead_in TEXT NOT NULL, semantic TEXT, PRIMARY KEY(content_id, unit_id)) WITHOUT ROWID;
CREATE TABLE cards(content_id TEXT NOT NULL, card_id TEXT NOT NULL, type TEXT NOT NULL, text TEXT NOT NULL, unit_id TEXT,
  PRIMARY KEY(content_id, card_id)) WITHOUT ROWID;
CREATE TABLE docs(doc INTEGER PRIMARY KEY AUTOINCREMENT, nid INTEGER NOT NULL, content_id TEXT NOT NULL, kind TEXT NOT NULL,
  ref TEXT NOT NULL, unit_id TEXT, via TEXT NOT NULL, folded TEXT NOT NULL, vec INTEGER NOT NULL DEFAULT 0);
CREATE INDEX docs_nid ON docs(nid);
CREATE INDEX docs_pending ON docs(vec) WHERE vec = 0;
CREATE VIRTUAL TABLE words USING fts5(stems, tokenize = "unicode61 remove_diacritics 0");
CREATE TABLE vectors(doc INTEGER PRIMARY KEY, vector BLOB NOT NULL);
"""

TABLES = ("vectors", "words", "docs", "cards", "units", "note_terms", "notes", "meta")
UNIT_COLUMNS = ("unit_id", "ordinal", "family", "anchor", "note_start", "note_end", "source_start", "source_end", "decoding",
                "page_first", "page_last", "start_ms", "end_ms", "segment_first", "segment_last", "slide", "sheet",
                "sheet_name", "columns", "row_first", "row_last", "context", "text", "lead_in", "semantic")


class IndexBusy(Exception):
    """Another process holds the index lock."""


def indexed_text(unit: Unit) -> str:
    return "\n".join(part for part in (unit.context, unit.lead_in, unit.text) if part)


class Index:
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self.path = self.directory / DB_NAME
        self.wlock = threading.RLock()
        self.local = threading.local()
        self.lock_fd: int | None = None
        self.generation = 0          # bumped whenever docs or vectors are removed (the vector cache is rebuilt)
        self.vector_adds: list[tuple[int, int, bytes]] = []
        self.cache_built = False        # the vector cache exists, so new vectors are queued for it
        self.action = "opened"
        self.reason: str | None = None
        self.publisher_id: str | None = None
        self.w: sqlite3.Connection

    # -- opening -----------------------------------------------------------------------------------------------

    def open(self, *, publisher_id=KEEP_PUBLISHER) -> "Index":
        """Create or open the index; empty it when its index or cutting version differs. Takes the index lock."""
        self.directory.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.directory / LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise IndexBusy() from None
        self.lock_fd = fd
        try:
            self.w = self._connect()
            self._prepare(publisher_id)
        except BaseException:
            self.close()
            raise
        return self

    def _prepare(self, publisher_id) -> None:
        try:
            self.w.execute("PRAGMA journal_mode = WAL")
            self.w.execute("PRAGMA synchronous = NORMAL")
            tables = {row[0] for row in self.w.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            meta = dict(self.w.execute("SELECT key, value FROM meta")) if "meta" in tables else {}
        except sqlite3.DatabaseError as error:
            # Only an unreadable SQLite file requires replacement. A busy disk, I/O failure or full
            # volume must leave the original for a retry, just as a failed migration does.
            if getattr(error, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT):
                raise
            self.w.close()
            for suffix in ("", "-wal", "-shm"):
                Path(str(self.path) + suffix).unlink(missing_ok=True)
            self.w = self._connect()
            self.w.execute("PRAGMA journal_mode = WAL")
            self.w.execute("PRAGMA synchronous = NORMAL")
            tables, meta = set(), {}
            self.action, self.reason = "emptied", "damaged"

        self.publisher_id = meta.get("publisher_id") if publisher_id is KEEP_PUBLISHER else publisher_id
        changed = self.publisher_id != meta.get("publisher_id")
        if not tables:
            self._create()
            if self.reason is None:
                self.action = "created"
            return
        if meta.get("index_version") != str(INDEX_VERSION):
            self.reason = "index_version"
        elif meta.get("cut_version") != str(CUT_VERSION):
            self.reason = "cut_version"
        elif changed:
            self.reason = "publisher_changed"
        elif not {"meta", "notes", "units", "cards", "docs", "vectors", "holders", "note_files", "note_terms"} <= tables:
            self.reason = "damaged"
        else:
            # An index made before the trash mark opens as it is. The next full send fills the table.
            self.w.execute("CREATE TABLE IF NOT EXISTS in_trash(content_id TEXT PRIMARY KEY) WITHOUT ROWID")
            return
        self._empty(changed)
        self.action = "emptied"

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        return connection

    def _create(self, drop: tuple[str, ...] = (), model: dict[str, str | None] | None = None) -> None:
        # executescript commits any prior transaction. Begin *inside* it, so DDL, the FTS tables
        # and all version markers are committed together or SQLite restores the old index.
        with self.wlock, self.w:
            reset = "".join(f"DROP TABLE IF EXISTS {table};" for table in drop)
            self.w.executescript("BEGIN IMMEDIATE;" + reset + SCHEMA)
            self.set_meta("index_version", str(INDEX_VERSION))
            self.set_meta("cut_version", str(CUT_VERSION))
            self.set_meta("publisher_id", self.publisher_id)
            for key, value in (model or {}).items():
                self.set_meta(key, value)

    def _empty(self, publisher_changed: bool = False) -> None:
        """Keep file history and trash on disk throughout a rebuild of this publisher's notes."""
        with self.wlock:
            if publisher_changed:
                self._create(TABLES + ("holders", "note_files", "in_trash"))
            else:
                has_meta = self.w.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
                model = {key: self.meta(key) for key in ("model_id", "dims")} if has_meta else {}
                self._create(TABLES, model)
            self.generation += 1

    def close(self) -> None:
        try:
            if hasattr(self, "w"):
                self.w.close()
        finally:
            if self.lock_fd is not None:
                os.close(self.lock_fd)
                self.lock_fd = None

    def reader(self) -> sqlite3.Connection:
        connection = getattr(self.local, "connection", None)
        if connection is None:
            connection = self._connect()
            connection.execute("PRAGMA query_only = ON")
            self.local.connection = connection
        return connection

    # -- meta --------------------------------------------------------------------------------------------------

    def meta(self, key: str) -> str | None:
        with self.wlock:
            row = self.w.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str | None) -> None:
        with self.wlock:
            if value is None:
                self.w.execute("DELETE FROM meta WHERE key = ?", (key,))
            else:
                self.w.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                               (key, value))

    # -- counts ------------------------------------------------------------------------------------------------

    def counts(self, pending: bool) -> dict:
        db = self.reader()
        notes = db.execute("SELECT count(*) FROM notes").fetchone()[0]
        units = db.execute("SELECT coalesce(sum(units), 0) FROM notes").fetchone()[0]
        cards = db.execute("SELECT coalesce(sum(cards), 0) FROM notes").fetchone()[0]
        waiting = db.execute("SELECT count(*) FROM docs WHERE vec = 0").fetchone()[0] if pending else 0
        return {"notes": notes, "units": units, "cards": cards, "pending_vectors": waiting}

    # -- notes -------------------------------------------------------------------------------------------------

    def list_notes(self, after: str | None, limit: int, content_id: str | None = None) -> tuple[list[dict], str | None]:
        # One content's row also says how many of its passages have no vector; the index is named, or SQLite takes `docs_pending`.
        where, args = ("content_id = ?", (content_id,)) if content_id else ("content_id > ?", (after or "",))
        rows = self.reader().execute(
            "SELECT nid, content_id, note_content_id, epoch, publication_seq, metadata_sha256, "
            "metadata_refused_sha256, metadata_refusal FROM notes WHERE " + where + " ORDER BY content_id LIMIT ?",
            (*args, limit + 1)).fetchall()
        notes = []
        for row in rows[:limit]:
            result = {key: row[key] for key in ("content_id", "note_content_id", "epoch")}
            if content_id:
                result["without_vector"] = self.reader().execute(
                    "SELECT count(*) FROM docs INDEXED BY docs_nid WHERE nid = ? AND vec = 0", (row["nid"],)).fetchone()[0]
            if row["publication_seq"] is not None:
                result["publication"] = {"publisher_id": self.publisher_id, "seq": row["publication_seq"]}
            if row["metadata_sha256"] is not None:
                result["fragment_metadata_sha256"] = row["metadata_sha256"]
            if row["metadata_refused_sha256"] is not None:
                result["fragment_metadata_refusal"] = {
                    "offered_sha256": row["metadata_refused_sha256"], "reason": row["metadata_refusal"],
                    "reader_version": CUT_VERSION,
                }
            notes.append(result)
        return notes, (notes[-1]["content_id"] if len(rows) > limit else None)

    def note_row(self, content_id: str) -> sqlite3.Row | None:
        with self.wlock:
            return self.w.execute("SELECT * FROM notes WHERE content_id = ?", (content_id,)).fetchone()

    def _drop(self, content_id: str, nid: int) -> int:
        removed = self.w.execute("SELECT units FROM notes WHERE nid = ?", (nid,)).fetchone()
        self.w.execute("DELETE FROM words WHERE rowid IN (SELECT doc FROM docs WHERE nid = ?)", (nid,))
        self.w.execute("DELETE FROM vectors WHERE doc IN (SELECT doc FROM docs WHERE nid = ?)", (nid,))
        self.w.execute("DELETE FROM docs WHERE nid = ?", (nid,))
        for table in ("units", "cards", "note_terms"):
            self.w.execute(f"DELETE FROM {table} WHERE content_id = ?", (content_id,))
        self.w.execute("DELETE FROM notes WHERE nid = ?", (nid,))
        self.generation += 1
        return removed[0] if removed else 0

    @contextmanager
    def note_transaction(self):
        with self.wlock:
            self.w.execute("BEGIN IMMEDIATE")
            try:
                yield
                self.w.execute("COMMIT")
            except BaseException:
                self.w.execute("ROLLBACK")
                raise

    def _index_document(self, nid, content_id, kind, ref, unit_id, via, text) -> None:
        doc = self.w.execute(
            "INSERT INTO docs(nid, content_id, kind, ref, unit_id, via, folded) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (nid, content_id, kind, ref, unit_id, via, fold(text))).lastrowid
        self.w.execute("INSERT INTO words(rowid, stems) VALUES (?, ?)", (doc, " ".join(stems_of(text))))

    def write_note(self, old, content_id, note_content_id, epoch, size, cut, publication_seq=None) -> None:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if old:
            self._drop(content_id, old["nid"])
        nid = self.w.execute(
            "INSERT INTO notes(content_id, note_content_id, epoch, kind, doc_type, topic, reader, reader_refusal, units, "
            "cards, indexed_at, bytes, publication_seq) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (content_id, note_content_id, epoch, cut.meta.kind, cut.meta.doc_type, cut.meta.topic, cut.reader,
             cut.refusal, len(cut.units), len(cut.cards), stamp, size, publication_seq)).lastrowid
        for field, value in cut.meta.terms:
            self.w.execute("INSERT OR IGNORE INTO note_terms VALUES (?, ?, ?)", (content_id, field, value))
        for unit in cut.units:
            self.w.execute(f"INSERT INTO units(content_id, {', '.join(UNIT_COLUMNS)}) VALUES (?{', ?' * len(UNIT_COLUMNS)})",
                           (content_id, *(getattr(unit, column) for column in UNIT_COLUMNS)))
            self._index_document(nid, content_id, "unit", unit.unit_id, unit.unit_id, "unit", indexed_text(unit))
        units_by_id = {unit.unit_id for unit in cut.units}
        for card in cut.cards:
            self.w.execute("INSERT OR REPLACE INTO cards VALUES (?, ?, ?, ?, ?)",
                           (content_id, card.card_id, card.type, card.text, card.unit_id))
            if card.type == "note" or card.unit_id in units_by_id:
                self._index_document(nid, content_id, "card", card.card_id, card.unit_id, card.type, card.text)

    def replace_note(self, content_id: str, note_content_id: str, epoch: int, size: int, cut: Cut) -> bool:
        with self.note_transaction():
            old = self.note_row(content_id)
            self.write_note(old, content_id, note_content_id, epoch, size, cut)
        return old is not None

    def update_delivery(self, content_id, epoch, publication_seq, *, clear_refusal=False) -> None:
        self.w.execute("UPDATE notes SET epoch = ?, publication_seq = ? WHERE content_id = ?",
                       (epoch, publication_seq, content_id))
        if clear_refusal:
            self.record_metadata_refusal(content_id, None, None)

    def record_metadata_refusal(self, content_id, digest, reason) -> None:
        self.w.execute("UPDATE notes SET metadata_refused_sha256 = ?, metadata_refusal = ? WHERE content_id = ?",
                       (digest, reason, content_id))

    def accept_metadata(self, content_id, digest, encoded) -> None:
        self.w.execute("UPDATE notes SET metadata_sha256 = ?, metadata_json = ? WHERE content_id = ?",
                       (digest, encoded, content_id))
        self.record_metadata_refusal(content_id, None, None)

    def _remove_document(self, nid, kind, ref) -> None:
        row = self.w.execute("SELECT doc FROM docs WHERE nid = ? AND kind = ? AND ref = ?", (nid, kind, ref)).fetchone()
        if row:
            doc = row["doc"]
            self.w.execute("DELETE FROM words WHERE rowid = ?", (doc,))
            self.w.execute("DELETE FROM vectors WHERE doc = ?", (doc,))
            self.w.execute("DELETE FROM docs WHERE doc = ?", (doc,))

    def refresh_metadata(self, old, cut: Cut) -> bool:
        """Apply a same-version fill inside the intake transaction, keeping unaffected postings and vectors."""
        nid, content_id = old["nid"], old["content_id"]
        saved_units = {row["unit_id"]: row for row in self.w.execute("SELECT * FROM units WHERE content_id = ?", (content_id,))}
        if set(saved_units) != {unit.unit_id for unit in cut.units}:
            raise ValueError("metadata changed unit identity")
        changed_text = False
        stable_ranges = ("ordinal", "anchor", "note_start", "note_end", "source_start", "source_end")
        fields = UNIT_COLUMNS[1:]
        assignment = ", ".join(f"{name} = ?" for name in fields)
        for unit in cut.units:
            previous = saved_units[unit.unit_id]
            if any(previous[name] != getattr(unit, name) for name in stable_ranges):
                raise ValueError("metadata changed unit range")
            self.w.execute(f"UPDATE units SET {assignment} WHERE content_id = ? AND unit_id = ?",
                           (*(getattr(unit, name) for name in fields), content_id, unit.unit_id))
            previous_text = "\n".join(previous[key] for key in ("context", "lead_in", "text") if previous[key])
            if previous_text != indexed_text(unit):
                self._remove_document(nid, "unit", unit.unit_id)
                self._index_document(nid, content_id, "unit", unit.unit_id, unit.unit_id, "unit", indexed_text(unit))
                changed_text = True

        previous_cards = {row["card_id"]: (row["type"], row["text"], row["unit_id"]) for row in self.w.execute(
            "SELECT card_id, type, text, unit_id FROM cards WHERE content_id = ?", (content_id,))}
        current_cards = {card.card_id: (card.type, card.text, card.unit_id) for card in cut.cards}
        for card_id in sorted(previous_cards.keys() | current_cards.keys()):
            card = current_cards.get(card_id)
            if card == previous_cards.get(card_id):
                continue
            self._remove_document(nid, "card", card_id)
            self.w.execute("DELETE FROM cards WHERE content_id = ? AND card_id = ?", (content_id, card_id))
            if card is not None:
                kind, text, unit_id = card
                self.w.execute("INSERT INTO cards VALUES (?, ?, ?, ?, ?)", (content_id, card_id, kind, text, unit_id))
                if kind == "note" or unit_id in saved_units:
                    self._index_document(nid, content_id, "card", card_id, unit_id, kind, text)
            changed_text = True
        self.w.execute("UPDATE notes SET cards = ? WHERE content_id = ?", (len(current_cards), content_id))
        if changed_text:
            self.generation += 1
        return changed_text

    def set_epoch(self, content_id: str, epoch: int) -> None:
        with self.wlock:
            self.w.execute("UPDATE notes SET epoch = ? WHERE content_id = ?", (epoch, content_id))

    def remove_note(self, content_id: str) -> int | None:
        with self.wlock:
            self.w.execute("BEGIN IMMEDIATE")
            try:
                row = self.note_row(content_id)
                units = None if row is None else self._drop(content_id, row["nid"])
                self.w.execute("COMMIT")
            except BaseException:
                self.w.execute("ROLLBACK")
                raise
        return units

    def put_holders(self, items: list[tuple]) -> None:
        """Each item holds content ID, current file IDs, optional trash mark and optional historical file IDs.
        A content in the trash is left out of
        every search; the mark is kept beside the holders, and a send without it clears it."""
        with self.wlock:
            self.w.execute("BEGIN IMMEDIATE")
            try:
                for item in items:
                    content_id, file_ids = item[0], item[1]
                    if len(item) > 2 and item[2]:
                        self.w.execute("INSERT OR IGNORE INTO in_trash VALUES (?)", (content_id,))
                    else:
                        self.w.execute("DELETE FROM in_trash WHERE content_id = ?", (content_id,))
                    self.w.execute("DELETE FROM holders WHERE content_id = ?", (content_id,))
                    for file_id in dict.fromkeys(file_ids):
                        self.w.execute("INSERT OR IGNORE INTO holders VALUES (?, ?)", (content_id, file_id))
                        self.w.execute("INSERT OR IGNORE INTO note_files VALUES (?, ?)", (content_id, file_id))
                    if len(item) > 3:
                        self.w.executemany("INSERT OR IGNORE INTO note_files VALUES (?, ?)",
                                           ((content_id, file_id) for file_id in item[3]))
                self.w.execute("COMMIT")
            except BaseException:
                self.w.execute("ROLLBACK")
                raise

    # -- the allowed set of contents ----------------------------------------------------------------------------

    def _allowed_where(self, versions: str, filters: dict) -> tuple[list[str], list]:
        where, args = [], []
        if versions == "current":
            where.append("EXISTS (SELECT 1 FROM holders h WHERE h.content_id = n.content_id)")
        # A content in the trash is searched under neither value of `versions`. Tested only when the table has a row, so
        # that `all` with no filter still means no narrowing.
        if self.reader().execute("SELECT 1 FROM in_trash LIMIT 1").fetchone() is not None:
            where.append("NOT EXISTS (SELECT 1 FROM in_trash x WHERE x.content_id = n.content_id)")
        for column, key in (("kind", "kinds"), ("doc_type", "doc_types")):
            if filters.get(key):
                where.append(f"n.{column} IN (SELECT value FROM json_each(?))")
                args.append(json.dumps(filters[key]))
        for field in ("people", "organizations", "places", "tags"):
            if filters.get(field):
                where.append("EXISTS (SELECT 1 FROM note_terms t WHERE t.content_id = n.content_id AND t.field = ? "
                             "AND t.value IN (SELECT value FROM json_each(?)))")
                args += [field, json.dumps(filters[field])]
        if filters.get("file_ids"):
            table = "holders" if versions == "current" else "note_files"
            where.append(f"EXISTS (SELECT 1 FROM {table} f WHERE f.content_id = n.content_id "
                         "AND f.file_id IN (SELECT value FROM json_each(?)))")
            args.append(json.dumps(filters["file_ids"]))
        if filters.get("content_ids"):
            where.append("n.content_id IN (SELECT value FROM json_each(?))")
            args.append(json.dumps(filters["content_ids"]))
        return where, args

    def allowed(self, versions: str, filters: dict) -> list[int] | None:
        """The notes (their `nid`) every filter and `versions` let through; None when nothing narrows the set."""
        where, args = self._allowed_where(versions, filters)
        if not where:
            return None
        sql = "SELECT n.nid FROM notes n WHERE " + " AND ".join(where)
        return [row[0] for row in self.reader().execute(sql, args)]

    def allowed_contents(self, versions: str, filters: dict) -> set[str] | None:
        """The same set as `allowed`, by content ID (SPEC-105: a graph fact's note must be in it); None when nothing narrows it."""
        where, args = self._allowed_where(versions, filters)
        if not where:
            return None
        sql = "SELECT n.content_id FROM notes n WHERE " + " AND ".join(where)
        return {row[0] for row in self.reader().execute(sql, args)}

    def note_units(self, content_id: str) -> list[sqlite3.Row]:
        """Every unit row of a note, by ordinal (SPEC-105's join reads a note's units by their labels and ranges)."""
        return self.reader().execute("SELECT * FROM units WHERE content_id = ? ORDER BY ordinal", (content_id,)).fetchall()

    def recording_contents(self) -> set[str]:
        """The content ID of every note of the index that is a recording (`reader = 'speech'` or `kind = 'media'`), whatever the
        trash, `versions` or filters (SPEC-105, "Names read from a recording": those decide which notes an answer may cite, not
        where a name was read). One query of `notes` alone."""
        return {row[0] for row in self.reader().execute("SELECT content_id FROM notes WHERE reader = 'speech' OR kind = 'media'")}

    # -- engines ------------------------------------------------------------------------------------------------

    def by_words(self, stems: list[str], nids: list[int] | None, depth: int) -> list[tuple[int, float]]:
        match = " OR ".join(f'"{value}"' for value in stems)
        sql = "SELECT words.rowid AS doc, bm25(words) AS bm FROM words JOIN docs d ON d.doc = words.rowid WHERE words MATCH ?"
        args: list = [match]
        if nids is not None:
            sql += " AND d.nid IN (SELECT value FROM json_each(?))"
            args.append(json.dumps(nids))
        # Ties are broken by the document's own name, not its row number, which a rebuild changes (AC-7).
        sql += " ORDER BY bm, d.content_id, d.kind, d.ref LIMIT ?"
        args.append(depth)
        return [(row["doc"], -row["bm"]) for row in self.reader().execute(sql, args)]

    def exact_candidates(self, terms: list[str], nids: list[int] | None) -> tuple[list[tuple[int, str, tuple[str, str, str]]], int]:
        """(doc, folded text, stable key) of the allowed documents that hold any term as a substring, and the count of allowed
        documents. The stable key (content ID, kind, reference) breaks ties the same way after a rebuild."""
        db = self.reader()
        scope = "" if nids is None else " AND nid IN (SELECT value FROM json_each(?))"
        args = [] if nids is None else [json.dumps(nids)]
        total = db.execute(f"SELECT count(*) FROM docs WHERE 1 = 1{scope}", args).fetchone()[0]
        clause = " OR ".join("instr(folded, ?) > 0" for _ in terms)
        rows = db.execute(f"SELECT doc, folded, content_id, kind, ref FROM docs WHERE ({clause}){scope}", [*terms, *args]).fetchall()
        return [(row[0], row[1], (row[2], row[3], row[4])) for row in rows], total

    def stable_keys(self, docs: list[int]) -> dict[int, tuple[str, str, str]]:
        """(content ID, kind, reference) of documents: the same document has the same key after a rebuild."""
        if not docs:
            return {}
        rows = self.reader().execute("SELECT doc, content_id, kind, ref FROM docs WHERE doc IN (SELECT value FROM json_each(?))",
                                     (json.dumps(list(docs)),))
        return {row[0]: (row[1], row[2], row[3]) for row in rows}

    def doc_rows(self, docs: list[int]) -> dict[int, sqlite3.Row]:
        if not docs:
            return {}
        rows = self.reader().execute(
            "SELECT doc, nid, content_id, kind, ref, unit_id, via FROM docs WHERE doc IN (SELECT value FROM json_each(?))",
            (json.dumps(list(docs)),))
        return {row["doc"]: row for row in rows}

    def unit_rows(self, keys: list[tuple[str, str]]) -> dict[tuple[str, str], sqlite3.Row]:
        found: dict[tuple[str, str], sqlite3.Row] = {}
        db = self.reader()
        for content_id, unit_id in keys:
            row = db.execute("SELECT * FROM units WHERE content_id = ? AND unit_id = ?", (content_id, unit_id)).fetchone()
            if row:
                found[(content_id, unit_id)] = row
        return found

    def any_in_trash(self, content_ids: list[str]) -> bool:
        """Whether any of these contents is marked in the trash, in one query."""
        if not content_ids:
            return False
        row = self.reader().execute(
            "SELECT 1 FROM in_trash WHERE content_id IN (SELECT value FROM json_each(?)) LIMIT 1", (json.dumps(content_ids),)).fetchone()
        return row is not None

    def note_rows(self, content_ids: list[str]) -> dict[str, dict]:
        db = self.reader()
        out: dict[str, dict] = {}
        for content_id in content_ids:
            row = db.execute("SELECT * FROM notes WHERE content_id = ?", (content_id,)).fetchone()
            if row:
                files = [r[0] for r in db.execute("SELECT file_id FROM holders WHERE content_id = ? ORDER BY file_id", (content_id,))]
                out[content_id] = {"row": row, "file_ids": files}
        return out

    def first_unit(self, content_id: str) -> str | None:
        row = self.reader().execute("SELECT unit_id FROM units WHERE content_id = ? ORDER BY ordinal LIMIT 1", (content_id,)).fetchone()
        return row[0] if row else None

    # -- vectors ------------------------------------------------------------------------------------------------

    def adopt_model(self, model_id: str, dims: int, upstream: str | None = None) -> None:
        """Name a new model and width and empty the vectors in one transaction, so a child that dies half way never leaves
        vectors of one width under the name of another. `upstream` is the configured upstream word of a cloud embed job
        (SPEC-120), recorded in the same transaction; None (a local job) removes the key: its vectors have no upstream."""
        with self.wlock:
            self.w.execute("BEGIN IMMEDIATE")
            try:
                for key, value in (("model_id", model_id), ("dims", str(dims))):
                    self.w.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                                   (key, value))
                if upstream is None:
                    self.w.execute("DELETE FROM meta WHERE key = 'embed_upstream'")
                else:
                    self.w.execute("INSERT INTO meta(key, value) VALUES ('embed_upstream', ?) "
                                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (upstream,))
                self.w.execute("DELETE FROM vectors")
                self.w.execute("UPDATE docs SET vec = 0")
                self.w.execute("COMMIT")
            except BaseException:
                self.w.execute("ROLLBACK")      # the writer stays usable: later writes are not refused
                raise
            self.generation += 1

    def reset_vectors(self) -> None:
        with self.wlock:
            self.w.execute("BEGIN IMMEDIATE")
            try:
                self.w.execute("DELETE FROM vectors")
                self.w.execute("UPDATE docs SET vec = 0")
                self.w.execute("COMMIT")
            except BaseException:
                self.w.execute("ROLLBACK")
                raise
            self.generation += 1

    def pending_batch(self, size: int) -> list[tuple[int, str]]:
        """Up to `size` (doc, text to embed) without a vector yet."""
        db = self.reader()
        out: list[tuple[int, str]] = []
        for row in db.execute("SELECT doc, content_id, kind, ref FROM docs WHERE vec = 0 ORDER BY doc LIMIT ?", (size,)).fetchall():
            if row["kind"] == "unit":
                unit = db.execute("SELECT context, lead_in, text FROM units WHERE content_id = ? AND unit_id = ?",
                                  (row["content_id"], row["ref"])).fetchone()
                text = "\n".join(part for part in (unit[0], unit[1], unit[2]) if part) if unit else ""
            else:
                card = db.execute("SELECT text FROM cards WHERE content_id = ? AND card_id = ?", (row["content_id"], row["ref"])).fetchone()
                text = card[0] if card else ""
            out.append((row["doc"], text))
        return out

    def pending_vector_batch(self, size: int) -> tuple[int, list[tuple[int, str]]]:
        with self.wlock:
            return self.generation, self.pending_batch(size)

    def store_vectors(self, items: list[tuple[int, bytes]], *, generation: int | None = None) -> int:
        """Store vectors of documents that still exist (a note may have been replaced while the model worked)."""
        stored = 0
        with self.wlock:
            if generation is not None and self.generation != generation:
                return 0
            self.w.execute("BEGIN IMMEDIATE")
            try:
                # A batch that finished after the index changed width must not mix widths: its vectors are dropped.
                found = self.w.execute("SELECT value FROM meta WHERE key = 'dims'").fetchone()
                width = int(found[0]) if found and found[0] and found[0].isdigit() else None
                for doc, blob in items:
                    if width is not None and len(blob) != width * 4:
                        continue
                    row = self.w.execute("SELECT nid FROM docs WHERE doc = ? AND vec = 0", (doc,)).fetchone()
                    if row:
                        self.w.execute("INSERT OR REPLACE INTO vectors VALUES (?, ?)", (doc, blob))
                        self.w.execute("UPDATE docs SET vec = 1 WHERE doc = ?", (doc,))
                        if self.cache_built:
                            self.vector_adds.append((doc, row[0], blob))
                        stored += 1
                self.w.execute("COMMIT")
            except BaseException:
                self.w.execute("ROLLBACK")
                raise
        return stored
