"""SQLite persistence for the local Door. Calls are serialized by the Door condition."""

import json
import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from hashlib import sha256
from time import monotonic
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid7


from . import later_reading, methods, older_methods
from .door_checkpoints import Checkpoints
from .fragment_metadata import FragmentMetadata, prepare_accepted_harness_description
from .routes import PROMOTABLE

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 11
MAX_ATTEMPTS = 3
LEGACY_DOCUMENTS = frozenset({"docx", "pdf", "csv"})
DATABASE_NAME = "door.sqlite3"
DUE = "(convert = 'waiting' OR describe = 'waiting')"
DESCRIBED = {"done": "described", "skipped": "description_skipped", "failed": "description_failed"}      # how a description ended, in the feed


def _trace(importance: int, function: str, block: str, operation: str, /, **facts) -> None:
    details = " ".join(f"{key}={value}" for key, value in facts.items())
    logger.log(logging.ERROR if importance == 10 else logging.INFO,
               "[IMP:%d][%s][%s] operation=%s %s", importance, function, block, operation, details)


def pending(item: sqlite3.Row) -> bool:
    return item["convert"] == "waiting" or item["describe"] == "waiting"


def timestamp() -> str:
    """Return the UTC timestamp used for receipts, stage changes and events."""
    return datetime.now(UTC).isoformat(timespec="microseconds")


class DoorStore:
    """Keep receipts and unit history with the current result in one database."""

    def __init__(self, instance: Path, operation: str = "-", *, reads_whole=lambda digest: False):
        self.reads_whole = reads_whole      # whether the settings of today let every page of a file go to a page model (SPEC-339)
        self.db = sqlite3.connect(instance / DATABASE_NAME, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        # Whether this open brought the store to `SCHEMA_VERSION` (`memory-os migrate` says so when it did not).
        self.migrated = False
        migrating = False
        started = monotonic()
        version = 0
        try:
            self.db.execute("PRAGMA foreign_keys = ON")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            migrating = version != SCHEMA_VERSION
            if version > SCHEMA_VERSION:
                # A store newer than this code is refused before any migration starts.
                raise ValueError("unsupported schema version")
            if migrating:
                items = self.db.execute("SELECT COUNT(*) FROM items").fetchone()[0] if version > 0 else 0
                _trace(9, "migrate", "MIGRATION_STARTED", operation, from_version=version, items=items)
            if version == 0:
                self.db.executescript("""
                    BEGIN;
                    CREATE TABLE items (
                        item_id TEXT PRIMARY KEY,
                        sha256 TEXT NOT NULL UNIQUE,
                        source TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        receipt INTEGER NOT NULL,
                        epoch INTEGER NOT NULL DEFAULT 0,
                        convert TEXT NOT NULL DEFAULT 'waiting',
                        reason TEXT,
                        stage_at TEXT NOT NULL,
                        note TEXT,
                        convert_pages TEXT,
                        convert_model TEXT,
                        describe TEXT,
                        describe_reason TEXT,
                        describe_at TEXT,
                        describe_model TEXT,
                        provenance TEXT,
                        legacy_description INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE INDEX due_items ON items(convert, receipt);
                    CREATE TABLE events (
                        seq INTEGER PRIMARY KEY,
                        at TEXT NOT NULL,
                        item_id TEXT NOT NULL REFERENCES items(item_id),
                        change TEXT NOT NULL,
                        fields TEXT NOT NULL
                    );
                    CREATE INDEX item_events ON events(item_id, seq);
                    PRAGMA user_version = 3;
                    COMMIT;
                """)
            if version == 1:
                self.db.executescript("""
                    BEGIN;
                    ALTER TABLE items ADD COLUMN convert_pages TEXT;
                    ALTER TABLE items ADD COLUMN convert_model TEXT;
                    ALTER TABLE items ADD COLUMN describe TEXT;
                    ALTER TABLE items ADD COLUMN describe_reason TEXT;
                    ALTER TABLE items ADD COLUMN describe_at TEXT;
                    ALTER TABLE items ADD COLUMN describe_model TEXT;
                    PRAGMA user_version = 2;
                    COMMIT;
                """)
            if version in {1, 2}:
                self.db.executescript("""
                    BEGIN;
                    ALTER TABLE items ADD COLUMN provenance TEXT;
                    ALTER TABLE items ADD COLUMN legacy_description INTEGER NOT NULL DEFAULT 0;
                    UPDATE items SET legacy_description = 1 WHERE describe = 'waiting';
                    PRAGMA user_version = 3;
                    COMMIT;
                """)
            elif version not in {0, 3, 4, 5, 6, 7, 8, 9, 10, SCHEMA_VERSION}:
                raise ValueError("unsupported schema version")
            if version < 4:
                self.db.executescript("""
                    BEGIN;
                    CREATE TABLE IF NOT EXISTS speech_checkpoints (
                        item_id TEXT NOT NULL REFERENCES items(item_id),
                        epoch INTEGER NOT NULL, core INTEGER NOT NULL CHECK(core BETWEEN 0 AND 4095),
                        payload TEXT NOT NULL, PRIMARY KEY(item_id,epoch,core)
                    );
                    PRAGMA user_version = 4;
                    COMMIT;
                """)
            if version < 5:
                # `previous_note` keeps the last good note of an item while a full reprocess has none
                # (with the epoch that wrote it). `attempts` counts the starts of each unit outside the
                # event feed; a start released by a requested stop is not counted.
                columns = {row[1] for row in self.db.execute("PRAGMA table_info(items)")}
                added = "".join(f"ALTER TABLE items ADD COLUMN {name} {kind};\n"
                                for name, kind in (("previous_note", "TEXT"), ("previous_epoch", "INTEGER"))
                                if name not in columns)
                self.db.executescript(f"""
                    BEGIN;
                    {added}
                    CREATE TABLE IF NOT EXISTS attempts (
                        unit TEXT PRIMARY KEY,
                        item_id TEXT NOT NULL REFERENCES items(item_id),
                        epoch INTEGER NOT NULL,
                        step TEXT NOT NULL,
                        released INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE INDEX IF NOT EXISTS item_attempts ON attempts(item_id, epoch, step);
                    PRAGMA user_version = 5;
                    COMMIT;
                """)
            if version < 6:
                self._migrate_to_6()
            if version < 7:
                self._migrate_to_7()
            if version < 8:
                self._migrate_to_8()
            if version < 9:
                self._migrate_to_9()
            if version < 10:
                self._migrate_to_10()
            if version < 11:
                self._migrate_to_11()
            self.publisher_id = self.db.execute("SELECT publisher_id FROM publication_stream WHERE id = 1").fetchone()[0]
            self._status_indexes()
            self.skipped = self._skipped()
            self.unread = later_reading.load(self.db, None, reads_whole)   # SPEC-327 B2: the files with unread pictures, kept in the same way
            self.places = later_reading.places(self.db)                    # and where those that were started again stand in `due`
            self.db.create_function("place", 1, lambda item_id: self.places.get(item_id, 0))
            self.older = older_methods.load(self.db, None, self.base_available)     # and those whose note an older method made
            if migrating:
                self.migrated = True
                _trace(9, "migrate", "MIGRATION_FINISHED", operation, to_version=SCHEMA_VERSION, items=items,
                       elapsed_ms=int((monotonic() - started) * 1000))
        except BaseException as error:
            if migrating and isinstance(error, Exception):
                _trace(10, "migrate", "MIGRATION_FAILED", operation,
                       reason="unsupported_schema" if version > SCHEMA_VERSION else "migration_failed",
                       error_class=type(error).__name__)
            self.db.close()
            raise

    def _migrate_to_6(self) -> None:
        """Schema 6: the note's digest and size are stored beside the note (SPEC-031), in one transaction.

        The columns are added only if absent, then every row is filled again, overwriting what they hold: from the
        stored note (`sha256` of its JSON, the UTF-8 length of its `markdown`), NULL where the row has none. A status
        read thus never parses a note body. Columns of an unreleased build (`note_sha`, `previous_sha`) are not read.
        """
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(items)")}
        added = "".join(f"ALTER TABLE items ADD COLUMN {name} {kind};\n"
                        for name, kind in (("note_sha256", "TEXT"), ("note_bytes", "INTEGER"),
                                           ("previous_note_sha256", "TEXT")) if name not in columns)
        self.db.executescript(f"""
            BEGIN;
            {added}
            UPDATE items SET
                note_sha256 = CASE WHEN note IS NULL THEN NULL ELSE json_extract(note, '$.sha256') END,
                note_bytes = CASE WHEN note IS NULL THEN NULL
                                  ELSE COALESCE(length(CAST(json_extract(note, '$.markdown') AS BLOB)), 0) END,
                previous_note_sha256 = CASE WHEN previous_note IS NULL THEN NULL
                                            ELSE json_extract(previous_note, '$.sha256') END;
            PRAGMA user_version = 6;
            COMMIT;
        """)

    def _migrate_to_7(self) -> None:
        """Schema 7: the units a model job was due to read and did not, kept with the convert stage (SPEC-064)."""
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(items)")}
        added = "" if "convert_jobs_not_run" in columns else "ALTER TABLE items ADD COLUMN convert_jobs_not_run TEXT;\n"
        self.db.executescript(f"""
            BEGIN;
            {added}
            PRAGMA user_version = 7;
            COMMIT;
        """)

    def _migrate_to_8(self) -> None:
        """Record the publication selecting the current note and its stream identity."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(items)")}
            if "publication_seq" not in columns:
                self.db.execute("ALTER TABLE items ADD COLUMN publication_seq INTEGER")
            self.db.execute("""UPDATE items SET publication_seq = (
                SELECT seq FROM events WHERE item_id = items.item_id AND change = 'note_written'
                  AND json_extract(fields, '$.note_sha256') = items.note_sha256 ORDER BY seq DESC LIMIT 1
            ) WHERE note_sha256 IS NOT NULL""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS publication_stream (
                id INTEGER PRIMARY KEY CHECK(id = 1), publisher_id TEXT NOT NULL
            )""")
            self.db.execute("INSERT OR IGNORE INTO publication_stream VALUES (1, ?)", (str(uuid7()),))
            self.db.execute("""CREATE TABLE IF NOT EXISTS fragment_metadata (
                content_id TEXT NOT NULL, note_content_id TEXT NOT NULL,
                sha256 TEXT NOT NULL, json TEXT NOT NULL,
                PRIMARY KEY(content_id, note_content_id)
            ) WITHOUT ROWID""")
            self.db.execute("PRAGMA user_version = 8")

    def _migrate_to_9(self) -> None:
        """Schema 9 (SPEC-114): `base_note` keeps the base of a non-media note whose description was published
        `described_capped`, so that the description can be run again from it. No row changes."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(items)")}
            if "base_note" not in columns:
                self.db.execute("ALTER TABLE items ADD COLUMN base_note TEXT")
            self.db.execute("PRAGMA user_version = 9")

    def _migrate_to_10(self) -> None:
        """Schema 10 (SPEC-113): `item_names` keeps, for an item, the names under which the person keeps the file (at most
        8, as a JSON list), written with the entry that commits them. No row of another table changes."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("""CREATE TABLE IF NOT EXISTS item_names (
                item_id TEXT PRIMARY KEY REFERENCES items(item_id), names TEXT NOT NULL
            )""")
            self.db.execute("PRAGMA user_version = 10")

    def _migrate_to_11(self) -> None:
        """Schema 11: the method that read a file and the one that described it (`methods`), with the digest of the description's prompts and
        class rules; and `reread_failed`, why the last whole start of a file whose note stands brought no other in its place, with
        `reread_step`, the step that failed. No row changes: a result from before has no number, which says "older, unknown"."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(items)")}
            for name, kind in (("convert_method", "INTEGER"), ("describe_method", "INTEGER"), ("describe_rules", "TEXT"),
                               ("reread_failed", "TEXT"), ("reread_step", "TEXT")):
                if name not in columns:
                    self.db.execute(f"ALTER TABLE items ADD COLUMN {name} {kind}")
            self.db.execute("PRAGMA user_version = 11")

    def names(self, item_id: str) -> tuple[str, ...]:
        """The names kept for an item, in the order they were written; empty when none are kept."""
        row = self.db.execute("SELECT names FROM item_names WHERE item_id = ?", (item_id,)).fetchone()
        return tuple(json.loads(row["names"])) if row is not None else ()

    def _keep_names(self, item_id: str, names: tuple[str, ...] | None) -> None:
        """Replace the item's list inside the caller's transaction; None leaves it as it is and [] empties it."""
        if names is None:
            return
        if names:
            self.db.execute("INSERT OR REPLACE INTO item_names(item_id, names) VALUES (?, ?)",
                            (item_id, json.dumps(list(names), ensure_ascii=False)))
        else:
            self.db.execute("DELETE FROM item_names WHERE item_id = ?", (item_id,))

    def _status_indexes(self) -> None:
        with self.db:
            # Covering partial indexes: what is due and what failed is read without touching the rows, whose
            # bodies sit in the middle of them. Created in place, without a schema version change. The backup and the check
            # after an update know a store by its whole shape, indexes included (KwizBackup.py): a new one here is a new shape.
            self.db.execute("CREATE INDEX IF NOT EXISTS attempts_released ON attempts(released)")
            self.db.execute("CREATE INDEX IF NOT EXISTS due_convert ON items(receipt, item_id, sha256) "
                            "WHERE convert = 'waiting'")
            self.db.execute("CREATE INDEX IF NOT EXISTS due_describe ON items(receipt, item_id, sha256, convert) "
                            "WHERE describe = 'waiting'")
            self.db.execute("CREATE INDEX IF NOT EXISTS failed_convert ON items(item_id) "
                            "WHERE convert IN ('failed', 'unsupported')")
            self.db.execute("CREATE INDEX IF NOT EXISTS failed_describe ON items(item_id) WHERE describe = 'failed'")
            self.db.execute("CREATE INDEX IF NOT EXISTS failed_reread ON items(item_id) WHERE reread_failed IS NOT NULL")

    # ---- the skipped steps, kept in memory (SPEC-324, Amendment 1, C3) ----------------------------------------------------------

    # `(item, step) -> (epoch, reason, check, daemon, at)`. Read once when the store opens; each method that changes an item refreshes
    # that item's entries after its transaction has committed, never inside it. A query at each status read would touch the rows.
    _SKIPPED_STEPS = (("convert", "convert", "reason", "stage_at", "skipped"),
                      ("describe", "describe", "describe_reason", "describe_at", "description_skipped"))

    def _skipped(self, item_id: str | None = None) -> dict[tuple[str, str], tuple]:
        found: dict[tuple[str, str], tuple] = {}
        marks = "" if item_id is None else " AND item_id = ?"
        params = () if item_id is None else (item_id,)
        for step, column, reason, at, change in self._SKIPPED_STEPS:
            for row in self.db.execute(f"SELECT item_id, epoch, {reason}, {at} FROM items WHERE {column} = 'skipped'{marks}", params).fetchall():
                found[(row[0], step)] = (row[1], row[2], None, None, row[3])
            events = self.db.execute(
                "SELECT e.item_id, e.fields FROM events e WHERE e.change = ?" + marks.replace("item_id", "e.item_id") +
                " AND e.seq = (SELECT MAX(x.seq) FROM events x WHERE x.item_id = e.item_id AND x.change = e.change)",
                (change, *params)).fetchall()
            for event in events:
                key = (event[0], step)
                if key in found:
                    fields = json.loads(event[1])
                    if fields.get("epoch") == found[key][0]:
                        found[key] = (*found[key][:2], fields.get("check"), fields.get("daemon"), found[key][4])
        return found

    def _refresh_skipped(self, item_id: str) -> None:
        for key in [key for key in self.skipped if key[0] == item_id]:
            del self.skipped[key]
        self.skipped.update(self._skipped(item_id))
        self.unread.pop(item_id, None)
        self.unread.update(later_reading.load(self.db, item_id, self.reads_whole))
        self.places.pop(item_id, None)
        self.places.update(later_reading.places(self.db, item_id))
        self.older.pop(item_id, None)
        self.older.update(older_methods.load(self.db, item_id, self.base_available))

    def recoverable_descriptions(self) -> list[str]:
        """C5: the items whose description ended `skipped / model_not_configured` in the current epoch with the check `image_missing`
        and without the mark that the daemon answered: c3cb007 stored a stopped daemon so."""
        return [item for (item, step), (_epoch, reason, check, daemon, _at) in self.skipped.items()
                if step == "describe" and reason == "model_not_configured" and check == "image_missing" and daemon != "answered"]

    def close(self) -> None:
        self.db.close()

    def item(self, ref: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT * FROM items WHERE sha256 = ? OR item_id = ?", (ref, ref),
        ).fetchone()

    # ---- the body-less reads of a status screen: the note's digest and size without loading its body -------------------

    # Every column but the bodies (`note`, `previous_note`, `provenance`).
    ROW = ("item_id, sha256, source, received_at, kind, receipt, epoch, convert, reason, stage_at, convert_pages, "
           "convert_model, convert_jobs_not_run, describe, describe_reason, describe_at, describe_model, legacy_description, "
           "previous_epoch, note_sha256, note_bytes, previous_note_sha256, publication_seq, convert_method, describe_method, "
           "describe_rules, reread_failed, reread_step")

    def has_item(self, ref: str) -> bool:
        return self.db.execute("SELECT 1 FROM items WHERE sha256 = ? OR item_id = ?", (ref, ref)).fetchone() is not None

    def item_light(self, ref: str) -> sqlite3.Row | None:
        """The item without its bodies."""
        return self.db.execute(f"SELECT {self.ROW} FROM items WHERE sha256 = ? OR item_id = ?", (ref, ref)).fetchone()

    def row_item(self, ref: str) -> sqlite3.Row | None:
        return self.db.execute(f"SELECT {self.ROW} FROM items WHERE sha256 = ? OR item_id = ?", (ref, ref)).fetchone()

    def item_rows(self, after: int, count: int, *, include_fragment_metadata: bool = False) -> list[sqlite3.Row]:
        extra = """, (SELECT sha256 FROM fragment_metadata WHERE content_id = items.sha256
            AND note_content_id = items.note_sha256) AS fragment_metadata_sha256""" if include_fragment_metadata else ""
        return self.db.execute(f"SELECT {self.ROW}{extra} FROM items WHERE receipt > ? ORDER BY receipt LIMIT ?",
                               (after, count)).fetchall()

    def item_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM items").fetchone()[0]

    def due_rows(self) -> list[tuple[int, str, str, str]]:
        """What the worker will take, in the order `due()` takes it: the conversions first, the descriptions after (SPEC-327 B3), each with
        the fewest starts in the epoch's step first, then its place, then the oldest receipt: (receipt, item_id, sha256, convert)."""
        rows = self.db.execute(
            f"SELECT i.receipt, i.item_id, i.sha256, i.convert, ({self._STARTS}) AS starts FROM items i "
            "WHERE i.convert = 'waiting' OR i.describe = 'waiting' ORDER BY i.convert != 'waiting', starts, place(i.item_id), i.receipt").fetchall()
        return [tuple(row)[:4] for row in rows]

    def failed_ids(self) -> set[str]:
        rows = self.db.execute("SELECT item_id FROM items WHERE convert IN ('failed', 'unsupported')").fetchall()
        rows += self.db.execute("SELECT item_id FROM items WHERE describe = 'failed'").fetchall()
        return {row[0] for row in rows}

    @staticmethod
    def _marks(ids: list[str]) -> str:
        return ",".join("?" * len(ids))

    def attempt_counts(self, item_ids: list[str]) -> dict[tuple[str, int, str], int]:
        """Unreleased starts per unit step, for these items only."""
        if not item_ids:
            return {}
        rows = self.db.execute(f"""SELECT item_id, epoch, step, COUNT(*) AS n FROM attempts
                                   WHERE released = 0 AND item_id IN ({self._marks(item_ids)})
                                   GROUP BY item_id, epoch, step""", item_ids).fetchall()
        return {(row["item_id"], row["epoch"], row["step"]): row["n"] for row in rows}

    _UNFINISHED = """released = 0 AND NOT EXISTS (SELECT 1 FROM events e WHERE e.item_id = a.item_id
                     AND e.change = 'step_finished' AND json_extract(e.fields, '$.unit') = a.unit)"""

    def lost_units(self, item_ids: list[str]) -> dict[str, int]:
        """Per item, the units that started, were not released by a requested stop and never finished."""
        if not item_ids:
            return {}
        rows = self.db.execute(f"SELECT a.item_id, COUNT(*) AS n FROM attempts a WHERE a.item_id IN "
                               f"({self._marks(item_ids)}) AND {self._UNFINISHED} GROUP BY a.item_id", item_ids).fetchall()
        return {row["item_id"]: row["n"] for row in rows}

    def unit_is_lost_candidate(self, unit: str) -> bool:
        return self.db.execute(f"SELECT 1 FROM attempts a WHERE a.unit = ? AND {self._UNFINISHED}",
                               (unit,)).fetchone() is not None

    def units(self, item_id: str, running_unit: str | None) -> list[dict]:
        """Every unit ever started for the item, and how each ended."""
        events = self.db.execute("SELECT at, change, fields FROM events WHERE item_id = ? AND change IN "
                                 "('step_started', 'step_finished') ORDER BY seq", (item_id,)).fetchall()
        attempts = {row["unit"]: row["released"] for row in
                    self.db.execute("SELECT unit, released FROM attempts WHERE item_id = ?", (item_id,))}
        finished = {}
        for row in events:
            if row["change"] == "step_finished":
                fields = json.loads(row["fields"])
                finished[fields.get("unit")] = fields
        units = []
        for row in events:
            if row["change"] != "step_started":
                continue
            fields = json.loads(row["fields"])
            unit = fields["unit"]
            entry = {"unit": unit, "epoch": fields["epoch"], "step": fields["step"], "started_at": row["at"]}
            if unit in finished:
                end = finished[unit]
                entry["ended"] = "finished"
                for key in ("outcome", "reason", "ms"):
                    if key in end:
                        entry[key] = end[key]
            elif unit == running_unit:
                entry["ended"] = "running"
            elif unit not in attempts:
                entry["ended"] = "unknown"
            else:
                entry["ended"] = "stopped" if attempts[unit] else "lost"
            units.append(entry)
        return units

    def waiting_media(self) -> dict[str, int]:
        return dict(self.db.execute("SELECT item_id, epoch FROM items WHERE convert = 'waiting' AND kind = 'media'"))

    # The starts of the current epoch's step that count against the unit or were released for an outage (SPEC-324, Amendment 1, C1, rule 6).
    _STARTS = ("SELECT COUNT(*) FROM attempts a WHERE a.item_id = i.item_id AND a.epoch = i.epoch AND a.released IN (0, 2) "
               "AND a.step = CASE WHEN i.convert = 'waiting' THEN 'convert' ELSE 'describe' END")

    def due(self, *, hold_media: bool = False, hold_describe: bool = False,
            skip: frozenset[str] = frozenset()) -> sqlite3.Row | None:
        """The unit to start: the one with the fewest starts in its epoch and step, then the oldest, so that a unit that failed never
        blocks the ones behind it. `hold_describe` leaves out every description by a condition on the step (a dependency they need is
        down), whatever their number; `skip` holds single items (a scheduled retry, a Docling conversion) and is passed as one JSON
        value, never as one variable each."""
        where = "(i.convert = 'waiting' OR i.describe = 'waiting')"
        params: list = []
        if hold_media:
            where += " AND NOT (i.convert = 'waiting' AND i.kind = 'media')"
        if hold_describe:
            where += " AND i.convert = 'waiting'"
        if skip:
            where += " AND i.item_id NOT IN (SELECT value FROM json_each(?))"
            params.append(json.dumps(sorted(skip)))
        # SPEC-327 B3: by kind of work first. A waiting conversion is taken before any description, so a new file waits at most for the
        # one description now running; inside a kind, the fewest starts and then the oldest, as before. Between the two, a file that was
        # started again stands behind those whose pictures nobody has read (`later_reading.places`).
        first = "place(i.item_id), i.receipt" if self.places else "i.receipt"
        for kind in (" AND i.convert = 'waiting'", " AND i.convert != 'waiting'"):
            fresh = self.db.execute(
                f"SELECT * FROM items WHERE item_id = (SELECT i.item_id FROM items i WHERE {where}{kind} "
                f"AND NOT EXISTS ({self._STARTS.replace('COUNT(*)', '1')}) ORDER BY {first} LIMIT 1)", params).fetchone()
            if fresh is not None and kind.endswith("= 'waiting'"):
                return fresh
            found = self.db.execute(
                f"SELECT i.*, ({self._STARTS}) AS starts FROM items i WHERE {where}{kind} ORDER BY starts, {first} LIMIT 1",
                params).fetchone()
            if found is not None:
                return fresh if fresh is not None else found
        return None

    def step_waiting(self, step: str) -> bool:
        """Whether any unit of this step is due (a description is due only when its conversion is not)."""
        if step == "describe":
            return self.db.execute("SELECT 1 FROM items WHERE describe = 'waiting' AND convert != 'waiting' LIMIT 1").fetchone() is not None
        return self.db.execute("SELECT 1 FROM items WHERE convert = 'waiting' LIMIT 1").fetchone() is not None

    def descriptions_waiting(self) -> list[tuple[str, int]]:
        """`(item, epoch)` of every description that is due."""
        return [(row[0], row[1]) for row in self.db.execute(
            "SELECT item_id, epoch FROM items WHERE describe = 'waiting' AND convert != 'waiting'")]

    def step_state(self, item_id: str) -> tuple[int, str, str | None] | None:
        """`(epoch, convert, describe)` of an item without its bodies."""
        row = self.db.execute("SELECT epoch, convert, describe FROM items WHERE item_id = ?", (item_id,)).fetchone()
        return None if row is None else (row[0], row[1], row[2])

    def hold_start(self, step: str, item: sqlite3.Row, unit: str, dependency: str | None = None) -> bool:
        """The unit's start ended because a dependency went down. The first such start of the epoch's step is released (stored as
        `released = 2`, apart from the `1` of a requested stop) and costs the unit nothing; every later one stays counted. True when
        this start stays counted. A dependency of a unit's own (Docling's) is recorded with the release, in the same transaction, as a
        hidden event that names it: a restart reads it and holds the unit before any start (Amendment 1, C1)."""
        with self.db:
            if dependency is not None:
                self._event(item["item_id"], "dependency_held", timestamp(), epoch=item["epoch"], step=step, dependency=dependency)
            first = self.db.execute("SELECT 1 FROM attempts WHERE item_id = ? AND epoch = ? AND step = ? AND released = 2 LIMIT 1",
                                    (item["item_id"], item["epoch"], step)).fetchone() is None
            if first:
                self.db.execute("UPDATE attempts SET released = 2 WHERE unit = ? AND released = 0", (unit,))
            return not first

    def schedule_retry(self, item: sqlite3.Row, step: str, reason: str, due_at: str, used: int) -> int:
        """Record that a reversible failure re-queues the unit in the same epoch at `due_at` (SPEC-324, B2). The event kind
        is kept out of the changes feed, like the fragment metadata's, so no reader of the feed changes."""
        with self.db:
            return self._event(item["item_id"], "retry_scheduled", timestamp(), epoch=item["epoch"], step=step,
                               reason=reason, due=due_at, used=used)

    def scheduled_retries(self) -> dict[str, dict]:
        """Waiting items whose latest event is a scheduled retry of their current epoch: what a restart keeps."""
        rows = self.db.execute(
            """SELECT e.item_id, e.fields FROM events e JOIN items i ON i.item_id = e.item_id
               WHERE e.change = 'retry_scheduled'
                 AND e.seq = (SELECT MAX(x.seq) FROM events x WHERE x.item_id = e.item_id
                                AND x.change NOT IN ('pages_reading_started', 'pages_reading_ended'))
                 AND (i.convert = 'waiting' OR i.describe = 'waiting')""").fetchall()
        found = {}
        for row in rows:
            fields = json.loads(row["fields"])
            item = self.item(row["item_id"])
            if item is not None and fields.get("epoch") == item["epoch"]:
                found[row["item_id"]] = fields
        return found

    def held_dependencies(self) -> dict[str, dict]:
        """Waiting items whose latest event is a hold on a dependency of their own, in their current epoch: what a restart holds again."""
        rows = self.db.execute(
            """SELECT e.item_id, e.fields FROM events e JOIN items i ON i.item_id = e.item_id
               WHERE e.change = 'dependency_held'
                 AND e.seq = (SELECT MAX(x.seq) FROM events x WHERE x.item_id = e.item_id
                                AND x.change NOT IN ('pages_reading_started', 'pages_reading_ended'))
                 AND (i.convert = 'waiting' OR i.describe = 'waiting')""").fetchall()
        found = {}
        for row in rows:
            fields = json.loads(row["fields"])
            item = self.item(row["item_id"])
            if item is not None and fields.get("epoch") == item["epoch"]:
                found[row["item_id"]] = fields
        return found

    def due_count(self) -> int:
        return self.db.execute(f"SELECT COUNT(*) FROM items WHERE {DUE}").fetchone()[0]

    def _event(self, item_id: str, change: str, at: str, **fields: int | str) -> int:
        return self.db.execute(
            "INSERT INTO events(at, item_id, change, fields) VALUES (?, ?, ?, ?)",
            (at, item_id, change, json.dumps(fields)),
        ).lastrowid

    def receive(self, path: str, digest: str, kind: str,
                names: tuple[str, ...] | None = None) -> tuple[str, str, int, int]:
        at = timestamp()
        with self.db:
            existing = self.item(digest)
            if existing is not None:
                epoch = existing["epoch"]
                if existing["kind"] == "unknown" and kind in PROMOTABLE:
                    epoch = self._restart(existing["item_id"], at)
                    self.db.execute(
                        "UPDATE items SET kind = ?, source = ? WHERE item_id = ?",
                        (kind, path, existing["item_id"]),
                    )
                event = self._event(existing["item_id"], "submitted_again", at)
                self._keep_names(existing["item_id"], names)
                answer = "seen_again", existing["item_id"], epoch, event
            else:
                answer = None
        if answer is not None:
            # A repeated submission can promote an `unknown` file and start it again: its skipped steps are gone (after the commit).
            self._refresh_skipped(answer[1])
            return answer
        with self.db:
            item_id = str(uuid7())
            self.db.execute(
                """INSERT INTO items(item_id, sha256, source, received_at, kind, receipt, stage_at)
                   VALUES (?, ?, ?, ?, ?, 0, ?)""",
                (item_id, digest, path, at, kind, at),
            )
            receipt = self._event(item_id, "received", at)
            self.db.execute("UPDATE items SET receipt = ? WHERE item_id = ?", (receipt, item_id))
            self._keep_names(item_id, names)
        return "accepted", item_id, 0, receipt

    def restart(self, item_id: str, names: tuple[str, ...] | None = None, *, renewal: bool = False) -> int:
        with self.db:
            epoch = self._restart(item_id, timestamp(), renewal)
            self._keep_names(item_id, names)
        self._refresh_skipped(item_id)
        return epoch

    # What stands beside a note and goes with it. A whole restart keeps it inside `previous_note`, not in columns of its own: the backup
    # and the check after an update know the store by its shape.
    _BESIDE = ("provenance", "convert_pages", "convert_model", "convert_jobs_not_run", "describe", "describe_reason", "describe_at",
               "describe_model", "legacy_description", "base_note", "convert_method", "describe_method", "describe_rules")
    _BESIDE_KEY = "beside"

    @classmethod
    def previous_note(cls, item: sqlite3.Row) -> dict | None:
        """The last good note of an item that was started again and has none yet."""
        note = json.loads(item["previous_note"]) if item["previous_note"] is not None else None
        return {name: value for name, value in note.items() if name != cls._BESIDE_KEY} if note is not None else None

    @classmethod
    def replaced(cls, item: sqlite3.Row) -> dict | None:
        """`previous_note` with what stood beside it, by the names of the columns; None when an earlier release kept the note alone. A column
        that the release which kept it did not have yet is NULL."""
        beside = json.loads(item["previous_note"]).get(cls._BESIDE_KEY) if item["previous_note"] is not None else None
        return {**dict.fromkeys(cls._BESIDE), **beside, "note": cls.previous_note(item)} if beside is not None else None

    @classmethod
    def described_before(cls, item: sqlite3.Row) -> dict | None:
        """`replaced`, when that note holds a description. It gives way only to another note that holds one: it stays beside the text that
        was read after it until that text is described."""
        kept = cls.replaced(item)
        base = json.loads(kept["provenance"]).get("note_sha256") if kept is not None and kept["provenance"] else None
        # A recording whose last description failed still has the described note: its text is not the one that was converted.
        return kept if kept is not None and (kept["describe"] == "done" or base not in (None, kept["note"]["sha256"])) else None

    @classmethod
    def used_from(cls, item: sqlite3.Row) -> int:
        """The first epoch whose receipt is still in use: that of the kept note, when one may come back, else that of the note that stands."""
        kept = cls.replaced(item)
        saved = json.loads((item if kept is None else kept)["provenance"] or "{}")
        return saved.get("base_epoch", saved.get("epoch", item["epoch"] if kept is None else item["previous_epoch"]))

    @classmethod
    def _set_beside(cls, item: sqlite3.Row) -> str:
        """The note that stands, as `previous_note` keeps it."""
        return json.dumps({**json.loads(item["note"]), cls._BESIDE_KEY: {name: item[name] for name in cls._BESIDE}}, ensure_ascii=False)

    def renewal(self, item: sqlite3.Row) -> bool:
        """Whether the last start of the file belongs to the renewal of what an older method made: such a start takes nothing from the file. A
        reading of its pictures that was published since then (it has an `epoch`) is no start."""
        row = self.db.execute("SELECT json_extract(fields, '$.renewal') FROM events WHERE item_id = ? AND change = 'restarted' "
                              "AND json_extract(fields, '$.epoch') IS NULL ORDER BY seq DESC LIMIT 1", (item["item_id"],)).fetchone()
        return row is not None and bool(row[0])

    def _restart(self, item_id: str, at: str, renewal: bool = False) -> int:
        item, epoch = self.item(item_id), self._event(item_id, "restarted", at, **({"renewal": True} if renewal else {}))
        stays = item["note"] is None or self.described_before(item) is not None
        previous = item["previous_note"] if stays else self._set_beside(item)
        self.db.execute(
            """UPDATE items SET epoch = ?, convert = 'waiting', reason = NULL,
               previous_epoch = CASE WHEN ? THEN previous_epoch ELSE epoch END,
               previous_note = ?, previous_note_sha256 = CASE WHEN ? THEN previous_note_sha256 ELSE note_sha256 END,
               stage_at = ?, note = NULL, note_sha256 = NULL, note_bytes = NULL, publication_seq = NULL,
               convert_pages = NULL, convert_model = NULL, convert_jobs_not_run = NULL,
               describe = NULL, describe_reason = NULL, describe_at = NULL, describe_model = NULL,
               provenance = NULL, legacy_description = 0, base_note = NULL,
               convert_method = NULL, describe_method = NULL, describe_rules = NULL, reread_failed = NULL, reread_step = NULL
               WHERE item_id = ?""",
            (epoch, stays, previous, stays, at, item_id),
        )
        self.db.execute("DELETE FROM speech_checkpoints WHERE item_id=?", (item_id,))
        return epoch

    @staticmethod
    def base_available(item: sqlite3.Row) -> bool:
        """Whether the item has a stored base that a describe-only epoch can reuse (SPEC-011, SPEC-114).

        The conversion ended `done` and the provenance names the base's digest. A media item reuses its current note. For
        any other kind the base is the current note, when its digest is the provenance's, or the kept `base_note`."""
        try:
            provenance = json.loads(item["provenance"]) if item["provenance"] else {}
            digest = provenance.get("note_sha256")
            if item["convert"] != "done" or not item["note"] or not digest:
                return False
            if item["kind"] == "media" or item["note_sha256"] == digest:
                return True
            return item["base_note"] is not None and json.loads(item["base_note"]).get("sha256") == digest
        except (ValueError, TypeError, AttributeError):
            return False

    @staticmethod
    def keeps_base(item: sqlite3.Row, outcome: str, reason: str | None) -> bool:
        """Whether publishing this description keeps the base beside it: a non-media description published capped."""
        return item["kind"] not in ("media", "unknown") and outcome == "done" and reason == "described_capped"

    def reopen_for_description(self, item_id: str, names: tuple[str, ...] | None = None, *,
                               explicit: bool = False, renewal: bool = False) -> dict | None:
        """Open a describe-only epoch that keeps the stored base, in one transaction.

        Media: the current note stays; provenance moves to the new epoch with the same hashes. Any other kind (SPEC-114):
        the base becomes the current note (from `base_note` when one is kept, which is then cleared), and provenance moves
        with `base_epoch`, the epoch of the conversion that wrote the base. In both, the description is left waiting; the
        feed shows a restart marked `step: describe` and a convert unit of its own that ends done with route `reused`.
        Nothing is decoded, recognized, converted or hashed. A renewal keeps the note current before beside it, as a whole restart does,
        until there is a new description. Returns the new epoch, the unit, the reused base digest and
        the note current before, or None when the item no longer has a stored base to reuse.
        """
        started = monotonic()
        with self.db:
            item = self.item(item_id)
            if item is None or item["kind"] == "unknown" or not self.base_available(item):
                return None
            provenance = json.loads(item["provenance"])
            media = item["kind"] == "media"
            before = json.loads(item["note"])
            base_text = item["base_note"] if item["base_note"] is not None and not media else None
            note = json.loads(base_text) if base_text is not None else before
            base_epoch = None
            if not media:
                base_epoch = provenance.get("base_epoch", provenance.get("epoch"))
                if type(base_epoch) is not int:
                    return None
            at = timestamp()
            beside = renewal and self.described_before(item) is None
            marked = item["reread_step"] == "convert" and not self.renewal(item)      # why a person's last whole start brought no note
            epoch = self._event(item_id, "restarted", at, step="describe", **({"renewal": True} if renewal else {}))
            unit = str(uuid7())
            moved = {**provenance, "epoch": epoch, **({} if media else {"base_epoch": base_epoch})}
            # Only an explicit request may reread an older structured document. Scope permission to this
            # durable epoch so a restart resumes it, but background recovery never inherits it.
            moved.pop("reread_epoch", None)
            if (explicit and item["kind"] in LEGACY_DOCUMENTS and item["describe"] in {"skipped", "failed"}
                    and base_text is None and "comparison_receipt_sha256" not in provenance and "unit" not in provenance):
                moved["reread_epoch"] = epoch
            self.db.execute(
                """UPDATE items SET epoch = ?, stage_at = ?, describe = 'waiting', describe_reason = NULL,
                   describe_at = ?, describe_model = NULL, provenance = ?, legacy_description = 0, base_note = NULL,
                   note = COALESCE(?, note), note_sha256 = ?, note_bytes = ?,
                   describe_method = CASE WHEN kind = 'media' THEN describe_method END,
                   describe_rules = CASE WHEN kind = 'media' THEN describe_rules END,
                   reread_failed = CASE WHEN ? THEN reread_failed END, reread_step = CASE WHEN ? THEN reread_step END,
                   previous_note = CASE WHEN ? THEN ? ELSE previous_note END,
                   previous_note_sha256 = CASE WHEN ? THEN ? ELSE previous_note_sha256 END,
                   previous_epoch = CASE WHEN ? THEN ? ELSE previous_epoch END
                   WHERE item_id = ?""",
                (epoch, at, at, json.dumps(moved, ensure_ascii=False), base_text, *self._note_size(note), marked, marked,
                 beside, self._set_beside(item) if beside else None, beside, item["note_sha256"], beside, item["epoch"], item_id),
            )
            self.db.execute("DELETE FROM speech_checkpoints WHERE item_id=?", (item_id,))
            self._keep_names(item_id, names)
            self._event(item_id, "step_started", at, epoch=epoch, unit=unit, step="convert")
            self._finished_events({"item_id": item_id, "epoch": epoch}, unit, "convert", "converted", "done",
                                  None, "reused", note, int((monotonic() - started) * 1000), at)
        self._refresh_skipped(item_id)
        return {"epoch": epoch, "unit": unit, "base_sha256": provenance["note_sha256"],
                "note_sha256": before["sha256"], "base_epoch": base_epoch}

    @staticmethod
    def reread_requested(item: sqlite3.Row) -> bool:
        if item["kind"] not in LEGACY_DOCUMENTS or not item["provenance"]:
            return False
        try:
            return json.loads(item["provenance"]).get("reread_epoch") == item["epoch"]
        except (ValueError, AttributeError, TypeError):
            return False

    def describe_only(self, item: sqlite3.Row) -> bool:
        """Whether the item's current epoch was opened by a describe-only request."""
        row = self.db.execute("SELECT fields FROM events WHERE seq = ? AND change = 'restarted'",
                              (item["epoch"],)).fetchone()
        return row is not None and json.loads(row["fields"]).get("step") == "describe"

    def started(self, item: sqlite3.Row, unit: str, step: str = "convert") -> tuple[int, bool, int]:
        """Commit the start of a unit; the third value is how many starts of this epoch's step
        already counted before it. A start with `MAX_ATTEMPTS` before it is not counted: the
        worker ends that unit `attempts_exhausted` instead of running it."""
        with self.db:
            previous = self.db.execute(
                """SELECT fields FROM events WHERE item_id = ? AND change = 'step_started'
                   ORDER BY seq DESC LIMIT 1""",
                (item["item_id"],),
            ).fetchone()
            prior = json.loads(previous["fields"]) if previous else {}
            recovering = prior.get("epoch") == item["epoch"] and prior.get("step") == step
            counted = self.attempts(item, step)
            seq = self._event(
                item["item_id"], "step_started", timestamp(), epoch=item["epoch"], unit=unit, step=step,
            )
            if counted < MAX_ATTEMPTS:
                self.db.execute(
                    "INSERT INTO attempts(unit, item_id, epoch, step) VALUES (?, ?, ?, ?)",
                    (unit, item["item_id"], item["epoch"], step),
                )
        return seq, recovering, counted

    def attempts(self, item: sqlite3.Row, step: str) -> int:
        """The counted starts of the item's current epoch and step that did not finish it."""
        return self.db.execute(
            "SELECT COUNT(*) FROM attempts WHERE item_id = ? AND epoch = ? AND step = ? AND released = 0",
            (item["item_id"], item["epoch"], step),
        ).fetchone()[0]

    def release_attempt(self, unit: str) -> bool:
        """Record that the service was asked to stop while the unit ran: its start is not counted."""
        with self.db:
            return self.db.execute(
                "UPDATE attempts SET released = 1 WHERE unit = ? AND released = 0", (unit,),
            ).rowcount == 1

    def require_unit(self, item, unit, step):
        current = self.item(item["item_id"])
        row = self.db.execute(
            """SELECT fields FROM events WHERE item_id=? AND change='step_started'
               ORDER BY seq DESC LIMIT 1""", (item["item_id"],),
        ).fetchone()
        last = json.loads(row["fields"]) if row else {}
        if (current is None or current["epoch"] != item["epoch"] or current[step] != "waiting"
                or last != {"epoch": item["epoch"], "unit": unit, "step": step}):
            raise RuntimeError("obsolete processing unit")

    def checkpoint_count(self, item):
        return self.db.execute(
            "SELECT COUNT(*) FROM speech_checkpoints WHERE item_id=? AND epoch=?",
            (item["item_id"], item["epoch"]),
        ).fetchone()[0]

    def fenced_checkpoints(self, item, unit, lock):
        return Checkpoints(self, item, unit, lock)

    def finish(self, item: sqlite3.Row, unit: str, outcome: str, reason: str | None,
               route: str | None, note: dict | None, duration: int, *,
               pages: dict | None = None, model: str | None = None,
               describe_due: bool = False, provenance: dict | None = None,
               jobs_not_run: list | None = None, fragment_metadata: FragmentMetadata | None = None,
               check: str | None = None) -> int:
        at = timestamp()
        replaces = note is not None and not (describe_due and self.described_before(item) is not None)
        with self.db:
            if item["kind"] == "media":
                self.db.execute("BEGIN IMMEDIATE")
                self.require_unit(item, unit, "convert")
                self.db.execute("DELETE FROM speech_checkpoints WHERE item_id=? AND epoch=?",
                                (item["item_id"], item["epoch"]))
            changed = self.db.execute(
                """UPDATE items SET convert = ?, reason = ?, stage_at = ?, note = ?, note_sha256 = ?, note_bytes = ?,
                   convert_pages = ?, convert_model = ?, convert_jobs_not_run = ?, describe = ?, describe_at = ?,
                   provenance = ?, convert_method = ?,
                   previous_note = CASE WHEN ? THEN NULL ELSE previous_note END,
                   previous_note_sha256 = CASE WHEN ? THEN NULL ELSE previous_note_sha256 END,
                   previous_epoch = CASE WHEN ? THEN NULL ELSE previous_epoch END
                   WHERE item_id = ? AND epoch = ? AND convert = 'waiting'""",
                (outcome, reason, at, json.dumps(note, ensure_ascii=False) if note else None,
                 *self._note_size(note),
                 json.dumps(pages) if pages is not None else None, model,
                 json.dumps(list(jobs_not_run)) if jobs_not_run else None,
                 "waiting" if describe_due else None, at if describe_due else None,
                 json.dumps(provenance, ensure_ascii=False) if provenance is not None else None,
                 methods.of_reading(item["kind"]) if note is not None else None,
                 replaces, replaces, replaces,
                 item["item_id"], item["epoch"]),
            )
            if changed.rowcount != 1:
                raise RuntimeError("conversion epoch is no longer due")
            seq = self._finished_events(
                item, unit, "convert", "converted" if outcome == "done" else outcome,
                outcome, reason, route, note, duration, at, fragment_metadata=fragment_metadata, check=check,
            )
        self._refresh_skipped(item["item_id"])
        return seq

    def keep(self, item: sqlite3.Row, unit: str, kept: dict, unread: list, duration: int, *, failed: str | None = None) -> int:
        """End a conversion that a person started without its result: in one transaction the note that stood before (`replaced`) is the
        item's again, under the epoch of this start, with its receipt, its description and what stood beside it. The feed shows the base
        `reused`, as a start of the description alone does, and after it the description as it had ended. A start of a person changes the
        count of what is `unread`; a renewal changes nothing, and `failed` says why it brought no new note, as `give_back` does."""
        now = {"convert_jobs_not_run": json.dumps(unread) if unread else None} if failed is None else {"reread_failed": failed, "reread_step": "convert"}
        with self.db:
            seq = self._put_back(item, item["epoch"], unit, {**kept, **now}, duration, timestamp())
        self._refresh_skipped(item["item_id"])
        return seq

    def give_back(self, item: sqlite3.Row, unit: str, outcome: str, reason: str | None, route: str | None, kept: dict, duration: int, *,
                  step: str = "convert", check: str | None = None) -> int:
        """End a start of a person that did not bring what it was to replace, a conversion with no note (`replaced`) or a description that is
        not there (`described_before`): in one transaction the feed shows how the step ended, and the note that stood before is the item's
        again, exactly as it was. It stands under an epoch of its own, opened as a start of the description alone opens one: the failed epoch
        stays failed, and only such an epoch may hold a recording's described note whose last description failed. `reread_failed` says why,
        until the file is started whole or read again; what it says of a description goes with the next start of one."""
        at = timestamp()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.require_unit(item, unit, step)
            self.db.execute("DELETE FROM speech_checkpoints WHERE item_id = ?", (item["item_id"],))
            self._finished_events(item, unit, step, outcome if step == "convert" else DESCRIBED[outcome], outcome, reason, route, None, duration, at,
                                  check=check)
            # The mark says that nobody asked for this start: a description that waited for its pictures goes on waiting for them.
            epoch, reused = self._event(item["item_id"], "restarted", at, step="describe", given_back=True,
                                        **({"renewal": True} if self.renewal(item) else {})), str(uuid7())
            self._event(item["item_id"], "step_started", at, epoch=epoch, unit=reused, step="convert")
            seq = self._put_back(item, epoch, reused, {**kept, "reread_failed": reason, "reread_step": step}, 0, at)
        self._refresh_skipped(item["item_id"])
        return seq

    def _put_back(self, item: sqlite3.Row, epoch: int, unit: str, kept: dict, duration: int, at: str) -> int:
        """Inside the caller's transaction: the row takes `kept`, a `replaced` note, under `epoch`, and the feed shows its base and its
        description under it."""
        note, media = kept["note"], item["kind"] == "media"
        saved = json.loads(kept["provenance"]) if kept["provenance"] else None      # a note from before the provenance has none
        moved = None if saved is None else {**saved, "epoch": epoch, **({} if media else {"base_epoch": saved.get("base_epoch", saved["epoch"])})}
        if moved is not None:
            moved.pop("reread_epoch", None)
        values = {**{name: kept[name] for name in self._BESIDE}, **{name: kept.get(name) for name in ("reread_failed", "reread_step")},
                  "provenance": None if moved is None else json.dumps(moved, ensure_ascii=False), "note": json.dumps(note, ensure_ascii=False)}
        changed = self.db.execute(
            f"""UPDATE items SET {", ".join(f"{name} = ?" for name in values)}, note_sha256 = ?, note_bytes = ?, convert = 'done',
                epoch = ?, reason = NULL, stage_at = ?, previous_note = NULL, previous_note_sha256 = NULL, previous_epoch = NULL
                WHERE item_id = ? AND epoch = ? AND {DUE}""",
            (*values.values(), *self._note_size(note), epoch, at, item["item_id"], item["epoch"]))
        if changed.rowcount != 1:
            raise RuntimeError("the start is no longer due")
        # The described note of a recording is the base of its next description; any other kind keeps the converted one apart.
        base = saved["note_sha256"] if saved and not media else note["sha256"]
        holder = {"item_id": item["item_id"], "epoch": epoch, "sha256": item["sha256"]}
        seq = self._finished_events(holder, unit, "convert", "converted", "done", None, "reused", {"sha256": base}, duration, at)
        if kept["describe"] in DESCRIBED:
            last = self.db.execute("SELECT fields FROM events WHERE item_id = ? AND change = ? ORDER BY seq DESC LIMIT 1",
                                   (item["item_id"], DESCRIBED[kept["describe"]])).fetchone()
            described = str(uuid7())
            self._event(item["item_id"], "step_started", at, epoch=epoch, unit=described, step="describe")
            seq = self._finished_events(holder, described, "describe", DESCRIBED[kept["describe"]], kept["describe"], kept["describe_reason"],
                                        None, note if kept["describe"] == "done" else None, 0, at,
                                        check=json.loads(last["fields"]).get("check") if last else None)
        return seq

    def finish_description(self, item: sqlite3.Row, unit: str, outcome: str, reason: str | None,
                           model: str | None, note: dict | None, duration: int, *,
                           fragment_metadata: FragmentMetadata | None = None, fence_unit: bool = False,
                           check: str | None = None, reread: tuple[dict, dict, tuple] | None = None) -> int:
        at = timestamp()
        keep = bool(note) and self.keeps_base(item, outcome, reason)
        # The marks go with the description in the note: one that failed leaves the marks of the one that still stands there.
        marks = methods.of_description(item["kind"]) if note and outcome == "done" else (None, None)
        with self.db:
            if item["kind"] == "media" or fence_unit:
                self.db.execute("BEGIN IMMEDIATE")
                self.require_unit(item, unit, "describe")
            if reread is not None:
                # Stage the replacement inside the publication transaction. A capped description must
                # retain this new base and its receipt, while a failed description keeps the old note.
                # No page model took part in it, and the pages were counted by the earlier reader. The count of
                # what is unread comes with the base (`door_steps._left_unread`), in the form of `finish`.
                base, provenance, unread = reread
                if (not fence_unit or outcome != "done" or not note or provenance["epoch"] != item["epoch"]
                        or provenance["unit"] != unit or provenance["note_sha256"] != base["sha256"]):
                    raise ValueError("unbound reread")
                self.db.execute(
                    """UPDATE items SET note = ?, provenance = ?, convert_pages = NULL, convert_model = NULL,
                       convert_jobs_not_run = ?, convert_method = ?, reread_failed = NULL, reread_step = NULL
                       WHERE item_id = ? AND epoch = ?""",
                    (json.dumps(base, ensure_ascii=False), json.dumps(provenance, ensure_ascii=False),
                     json.dumps(list(unread)) if unread else None, methods.of_reading(item["kind"]), item["item_id"], item["epoch"]),
                )
            # SPEC-114: a non-media description published capped keeps the base it replaces (the note as it stood).
            changed = self.db.execute(
                """UPDATE items SET describe = ?, describe_reason = ?, describe_at = ?,
                   describe_model = ?, base_note = CASE WHEN ? THEN note ELSE base_note END,
                   note = COALESCE(?, note), note_sha256 = COALESCE(?, note_sha256),
                   note_bytes = COALESCE(?, note_bytes),
                   describe_method = COALESCE(?, describe_method), describe_rules = COALESCE(?, describe_rules),
                   previous_note = CASE WHEN ? THEN NULL ELSE previous_note END,
                   previous_note_sha256 = CASE WHEN ? THEN NULL ELSE previous_note_sha256 END,
                   previous_epoch = CASE WHEN ? THEN NULL ELSE previous_epoch END
                   WHERE item_id = ? AND epoch = ? AND describe = 'waiting'""",
                (outcome, reason, at, model, keep, json.dumps(note, ensure_ascii=False) if note else None,
                 *self._note_size(note), *marks, *[outcome == "done"] * 3, item["item_id"], item["epoch"]),
            )
            if changed.rowcount != 1:
                raise RuntimeError("description epoch is no longer due")
            transition = DESCRIBED[outcome]
            seq = self._finished_events(item, unit, "describe", transition, outcome,
                                        reason, None, note, duration, at, fragment_metadata=fragment_metadata,
                                        check=check)
        self._refresh_skipped(item["item_id"])
        return seq

    def finish_accepted_harness_description(
        self, item: sqlite3.Row, unit: str, markdown: bytes, model: str, duration: int, *,
        read_note: Callable[[bytes], dict], item_map: Mapping | None = None,
        verified_titles: Mapping[str, str] | None = None, duration_ms: int | None = None,
        reason: str = "described", reread: tuple[dict, dict, tuple] | None = None,
    ) -> int:
        """Commit a Harness result whose independent publication verdict was already accepted. `reason` is the description's own:
        `described`, `described_capped` when the spend cap cut the reviews short (SPEC-095 amendment of 2026-12-09), or
        `described_unreviewed` when it is a draft stopped by its time that no later pass reviewed, or
        `described_language_remark` when the description may not be in the file's language (SPEC-095 part I-3)."""
        if reason not in ("described", "described_capped", "described_unreviewed", "described_language_remark"):
            raise ValueError("accepted Harness publication requires a described reason")
        if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", model):
            raise ValueError("accepted Harness publication requires a valid model name")
        note, metadata = prepare_accepted_harness_description(
            markdown, item["sha256"], read_note=read_note, item_map=item_map,
            verified_titles=verified_titles, duration_ms=duration_ms,
        )
        return self.finish_description(item, unit, "done", reason, model, note, duration,
                                       fragment_metadata=metadata, fence_unit=True, reread=reread)

    def _finished_events(self, item, unit, step, transition, outcome, reason, route,
                         note, duration, at, *, fragment_metadata=None, check=None):
        item_id, epoch = item["item_id"], item["epoch"]
        fields = {"step": step} if step == "describe" else {}
        if reason:
            fields["reason"] = reason
        if check:
            fields["check"] = check   # the failing sandbox check is kept with the outcome (SPEC-324, B2)
            if check == "image_missing":
                # A missing image is only stored after the daemon itself answered (SPEC-324, Amendment 1, C1); the mark tells it from
                # the units that c3cb007 stored when it read a stopped daemon as a missing image (C5).
                fields["daemon"] = "answered"
        self._event(item_id, transition, at, epoch=epoch, **fields)
        if note:
            note_fields = {"step": step} if step == "describe" else {}
            seq = self._event(item_id, "note_written", at, epoch=epoch, note_sha256=note["sha256"], **note_fields)
            self.db.execute("UPDATE items SET publication_seq = ? WHERE item_id = ?", (seq, item_id))
            if outcome == "done" and fragment_metadata is not None:
                self._install_fragment_metadata(item["sha256"], note["sha256"], fragment_metadata)
        fields["step"] = step
        if route:
            fields["route"] = route
        return self._event(
            item_id, "step_finished", at, epoch=epoch, unit=unit, outcome=outcome, ms=duration, **fields,
        )

    @staticmethod
    def _note_size(note: dict | None) -> tuple:
        """The digest and the Markdown's size in bytes that a status row shows, kept beside the note."""
        if not note:
            return None, None
        return note.get("sha256"), len(str(note.get("markdown", "")).encode("utf-8"))

    def fragment_metadata(self, content_id: str, note_content_id: str) -> dict | None:
        row = self.db.execute("SELECT sha256,json FROM fragment_metadata WHERE content_id = ? AND note_content_id = ?",
                              (content_id, note_content_id)).fetchone()
        return {"version": 1, **dict(row)} if row is not None else None

    def _install_fragment_metadata(self, content_id: str, note_content_id: str, metadata: FragmentMetadata) -> str:
        if metadata.content_id != content_id or metadata.note_content_id != note_content_id:
            return "version_mismatch"
        if metadata.sha256 != "sha256:" + sha256(metadata.json.encode("utf-8")).hexdigest():
            return "invalid_digest"
        current = self.fragment_metadata(content_id, note_content_id)
        if current is not None:
            return "unchanged" if (current["sha256"], current["json"]) == (metadata.sha256, metadata.json) else "conflict"
        self.db.execute("INSERT INTO fragment_metadata VALUES (?, ?, ?, ?)",
                        (content_id, note_content_id, metadata.sha256, metadata.json))
        return "accepted"

    def fill_fragment_metadata(self, item_id: str, epoch: int, metadata: FragmentMetadata) -> tuple[str, int | None]:
        """Attach metadata to the current note, without touching its processing state or publication order."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            item = self.item_light(item_id)
            if (item is None or item["epoch"] != epoch or item["note_sha256"] != metadata.note_content_id
                    or item["publication_seq"] is None):
                return "superseded", None
            outcome = self._install_fragment_metadata(item["sha256"], item["note_sha256"], metadata)
            if outcome != "accepted":
                return outcome, None
            seq = self._event(item["item_id"], "fragment_metadata_written", timestamp(), epoch=epoch,
                              note_sha256=item["note_sha256"], fragment_metadata_sha256=metadata.sha256)
            return outcome, seq

    def head(self) -> int:
        return self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]

    def changes(self, after: int, limit: int, item_id: str | None, *, include_fragment_metadata: bool = False) -> dict:
        query = "SELECT * FROM events WHERE seq > ?"
        params = [after]
        if item_id:
            query += " AND item_id = ?"
            params.append(item_id)
        if not include_fragment_metadata or item_id is not None:
            query += " AND change != 'fragment_metadata_written'"
        query += " AND change NOT IN ('retry_scheduled', 'dependency_held', 'pages_reading_started', 'pages_reading_ended')"
        rows = self.db.execute(query + " ORDER BY seq LIMIT ?", (*params, limit + 1)).fetchall()
        more = len(rows) > limit
        items = [
            {
                "seq": row["seq"], "at": row["at"], "item_id": row["item_id"],
                "change": "started_again" if row["change"] == "restarted" else row["change"],
                **json.loads(row["fields"]),
            }
            for row in rows[:limit]
        ]
        # Once matching rows are exhausted, all remaining global sequences have been examined.
        next_event = items[-1]["seq"] if more else self.head()
        return {"items": items, "next_event": next_event, "more_items": more}
