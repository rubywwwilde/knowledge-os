"""First-transition boundaries. Use real SQLite and the ordinary capture and restore code."""
import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import legacy_store as legacy


class LegacyStore(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.data = root / "data"
        blob = self.data / "blobs"
        blob.mkdir(parents=True)
        home = root / "home"
        run = home / "run"
        roots = dict(data=str(self.data), blob=str(blob), graph=str(self.data / "graph"))
        self.ctx = dict(home=home, run=run, roots=roots, source=root / "old", clone=root / "new",
                        backups=run / "backups", generation=run / "generation", id="attempt",
                        plist=root / "agents/app.plist", emit=lambda *a, **kw: None, env={}, release="d01c2d5")
        self.history = self.data / "sync.sqlite"
        with closing(sqlite3.connect(self.history)) as db:
            db.executescript("""
                CREATE TABLE stores (store_id TEXT PRIMARY KEY, backend_id TEXT NOT NULL);
                INSERT INTO stores VALUES ('library', 'backend');
                CREATE TABLE events (store_id TEXT REFERENCES stores(store_id), seq_num INTEGER PRIMARY KEY,
                                     parent_seq_num INTEGER, name TEXT, args TEXT);
            """)
            for n, body in enumerate([b"early", b"current"], start=1):
                digest = hashlib.sha256(body).hexdigest()
                (blob / digest).write_bytes(body)
                args = json.dumps({"id": "one", "contentId": "sha256:" + digest})
                db.execute("INSERT INTO events VALUES ('library', ?, ?, 'v1.FileVersionStarted', ?)", (n, n-1, args))
            db.commit()
        self.early = blob / hashlib.sha256(b"early").hexdigest()

    def pilot(self):
        self.ctx["release"] = "edc0298"
        self.current = self.early.parent / hashlib.sha256(b"current").hexdigest()
        self.earlier = self.data.parent / "long gone" / "blobs" / self.early.name
        self.door = self.data / "mdfy-pipeline" / "door.sqlite3"
        self.door.parent.mkdir()
        with closing(sqlite3.connect(self.door)) as db:
            db.executescript("""
                CREATE TABLE items (item_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE,
                    source TEXT NOT NULL, note TEXT, previous_note TEXT, epoch INTEGER, convert TEXT, describe TEXT);
                CREATE TABLE publication_stream (publisher_id TEXT);
                INSERT INTO publication_stream VALUES ('publisher');
            """)
            for item, path in enumerate([self.earlier, self.current]):
                db.execute("INSERT INTO items VALUES (?, ?, ?, 'note', 'prior', 7, 'done', 'skipped')",
                           (str(item), path.name, str(path)))
            db.commit()

    def items(self, door=None):
        with legacy._read(door or self.door) as db:
            return db.execute("SELECT * FROM items ORDER BY item_id").fetchall()

    def test_first_migration_rebinds_both_previous_roots_only_on_the_copy(self):
        self.pilot()
        settings = self.data / "models.toml"
        settings.write_text('# archived model settings\n')
        self.ctx["run"].mkdir(parents=True)
        original = self.items()
        events = []
        self.ctx["emit"] = lambda event, **fields: events.append((event, fields))

        def prepare_schema(ctx, component, args):
            if component == "search":
                index = Path(args[-1]) / "index.sqlite3"
                index.parent.mkdir()
                with closing(sqlite3.connect(index)) as db:
                    db.executescript("CREATE TABLE meta(key,value); INSERT INTO meta VALUES ('publisher_id','publisher');")

        with patch.object(legacy, "_idle"), patch.object(legacy, "_step", prepare_schema), \
                patch.object(legacy.sc, "named_schemas", return_value={}):
            info = legacy.stage(self.ctx)
        self.assertIn(("LEGACY_BLOB_SOURCES_VERIFIED", {"checked": 2, "changed": 2}), events)
        self.assertEqual(self.items(), original)
        migrated = Path(info["roots"]["data"])
        self.assertEqual((migrated / settings.name).read_bytes(), settings.read_bytes())
        for before, after in zip(original, self.items(migrated / "mdfy-pipeline/door.sqlite3")):
            self.assertEqual(after, (*before[:2], str(Path(info["roots"]["blob"]) / before[1]), *before[3:]))
        self.assertEqual(legacy.rebind_blob_sources(info["roots"], apply=True), {"checked": 2, "changed": 0})

    def test_offline_repair_is_previewable_and_never_probes_the_obsolete_path(self):
        self.pilot()
        before = self.items()
        original_stat = legacy.os.stat

        def checked_stat(path, *args, **kwargs):
            self.assertNotEqual(str(path), str(self.earlier))
            return original_stat(path, *args, **kwargs)

        expected = {"checked": 2, "changed": 1}
        with patch.object(legacy.os, "stat", checked_stat):
            self.assertEqual(legacy.rebind_blob_sources(self.ctx["roots"]), expected)
            self.assertEqual(self.items(), before)
            self.assertEqual(legacy.rebind_blob_sources(self.ctx["roots"], apply=True), expected)
        self.assertEqual(self.items(), [(*before[0][:2], str(self.early), *before[0][3:]), before[1]])
        self.assertEqual(legacy.rebind_blob_sources(self.ctx["roots"])["changed"], 0)

    def test_unsafe_or_missing_blob_refuses_the_entire_repair(self):
        self.pilot()
        before = self.items()
        self.current.unlink()
        for case in ("missing", "corrupt", "symlink", "directory"):
            with self.subTest(case=case):
                if case == "corrupt":
                    self.current.write_bytes(b"damaged")
                elif case == "symlink":
                    other = self.data.parent / "external"
                    other.write_bytes(b"current")
                    self.current.symlink_to(other)
                elif case == "directory":
                    self.current.mkdir()
                with self.assertRaisesRegex(RuntimeError, "source_blob"):
                    legacy.rebind_blob_sources(self.ctx["roots"], apply=True)
                self.assertEqual(self.items(), before)
                if case != "directory":
                    self.current.unlink(missing_ok=True)

    def test_unrecognized_source_is_never_followed_or_replaced(self):
        self.pilot()
        for value in ("relative/" + self.current.name, "/old/../unknown/" + self.current.name,
                      str(self.earlier), "/other/report.pdf"):
            with self.subTest(value=value):
                with closing(sqlite3.connect(self.door)) as db:
                    db.execute("UPDATE items SET source = ? WHERE item_id='1'", (value,))
                    db.commit()
                before = self.items()
                with self.assertRaisesRegex(RuntimeError, "invalid_blob_source"):
                    legacy.rebind_blob_sources(self.ctx["roots"], apply=True)
                self.assertEqual(self.items(), before)

    def test_restored_wal_without_sidecars_or_with_pending_frames(self):
        generation = self.ctx["generation"]
        generation.mkdir(parents=True)
        pending = generation / "pending.sqlite"
        clean = generation / "clean.sqlite"
        with closing(sqlite3.connect(self.history)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            db.execute("PRAGMA wal_autocheckpoint=0")
            db.execute("UPDATE stores SET backend_id='fresh'")
            db.commit()
            shutil.copyfile(self.history, pending)
            shutil.copyfile(str(self.history) + "-wal", str(pending) + "-wal")
        shutil.copyfile(self.history, clean)
        for path in (clean, pending):
            with self.subTest(path=path), legacy._read(path) as db:
                self.assertEqual(db.execute("SELECT backend_id FROM stores").fetchone(), ("fresh",))
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("DELETE FROM stores")
        missing = generation / "missing.sqlite"
        with self.assertRaisesRegex(RuntimeError, "database_missing"), legacy._read(missing):
            self.fail("Missing database should not be created")
        self.assertFalse(missing.exists())

    def test_absent_graph_and_nested_blobs(self):
        legacy._validate(self.ctx)
        self.assertFalse(self.ctx["home"].exists())
        self.ctx["run"].mkdir(parents=True)
        with patch.object(legacy, "_idle"), patch.object(legacy, "_migrate", return_value={}):
            info = legacy.stage(self.ctx)
            legacy.unchanged(self.ctx, info)
            self.assertEqual(info["counts"]["originals_checked"], 2)
            self.assertEqual(legacy._inventory(info["roots"])["uncovered"], 1)
            self.assertEqual((Path(info["roots"]["blob"]) / self.early.name).read_bytes(), b"early")
            self.assertFalse((self.data / "graph").exists())
            self.early.write_bytes(b"modified")
            with self.assertRaisesRegex(RuntimeError, "store_changed"):
                legacy.unchanged(self.ctx, info)

    def test_corrupt_old_version_refused_before_migration(self):
        self.early.write_bytes(b"damaged")
        self.ctx["run"].mkdir(parents=True)
        with patch.object(legacy, "_idle"), patch.object(legacy, "_migrate") as migrate:
            with self.assertRaisesRegex(RuntimeError, "incomplete_backup"):
                legacy.stage(self.ctx)
            migrate.assert_not_called()
        self.assertFalse(self.ctx["generation"].exists())

    def test_a_lost_original_is_named_for_the_person(self):
        with closing(sqlite3.connect(self.history)) as db:
            db.execute("INSERT INTO events VALUES ('library', 3, 2, 'v1.ObjectCreated', ?)", (json.dumps({"id": "one", "name": "план.md"}),))
            db.commit()
        self.early.unlink()
        self.ctx["run"].mkdir(parents=True)
        with patch.object(legacy, "_idle"), self.assertRaisesRegex(RuntimeError, "incomplete_backup"):
            legacy.stage(self.ctx)
        (lost,) = self.ctx["losses"]
        self.assertEqual((lost["state"], lost["name"], lost["earlier"], lost["original"]), ("missing", "план.md", True, "blob/" + self.early.name))

    def test_missing_or_empty_history(self):
        self.history.unlink()
        with self.assertRaisesRegex(RuntimeError, "history_missing"):
            legacy.preflight(self.ctx)
        self.history.touch()
        with self.assertRaisesRegex(RuntimeError, "empty_database"):
            legacy.preflight(self.ctx)

    def test_inconsistent_event_chain(self):
        with closing(sqlite3.connect(self.history)) as db:
            db.execute("DELETE FROM events WHERE seq_num=1")
            db.commit()
        with self.assertRaisesRegex(RuntimeError, "invalid_history"):
            legacy._inventory(self.ctx["roots"])

    def test_additional_workspaces_refused(self):
        (self.data / "workspaces.json").write_text('{"workspaces":[{"id":"extra"}]}')
        with self.assertRaisesRegex(RuntimeError, "unsupported_workspaces"):
            legacy.preflight(self.ctx)

    def test_watch_overlap_checked_before_destination_creation(self):
        registry = self.data / "watched-folders.json"
        for folder in (self.ctx["plist"].parent, self.ctx["home"], self.data / "blobs"):
            entry = {"folderId": "watch", "directory": None, "path": str(folder)}
            registry.write_text(json.dumps({"folders": [entry]}))
            with self.assertRaisesRegex(RuntimeError, "watched_overlap"):
                legacy.preflight(self.ctx)
        self.assertFalse(self.ctx["home"].exists())

    def test_malformed_watch_registry_refused_before_stop(self):
        registry = self.data / "watched-folders.json"
        entry = dict(folderId="watch", path=str(self.data.parent / "outside"), directory=None)
        for bad in ({"path": entry["path"]}, dict(path=entry["path"], folderId="watch"),
                    dict(entry, folderId=3), dict(entry, directory=[]),
                    dict(entry, asked=1), dict(entry, asked=None)):
            with self.subTest(bad=bad):
                registry.write_text(json.dumps({"folders": [entry, bad]}))
                with self.assertRaisesRegex(RuntimeError, "watched_registry_unreadable"):
                    legacy.preflight(self.ctx)
        self.assertFalse(self.ctx["home"].exists())

    def test_missing_local_watch_detected_in_restored_cache(self):
        registry = self.data / "watched-folders.json"
        with closing(sqlite3.connect(self.data / "watched-files.sqlite")) as db:
            db.execute("CREATE TABLE files (folder_id TEXT, path TEXT, PRIMARY KEY (folder_id, path))")
            db.execute("INSERT INTO files VALUES ('watch', 'note.txt')")
            db.commit()
        with self.assertRaisesRegex(RuntimeError, "watched_registry_incomplete"):
            legacy._inventory(self.ctx["roots"])
        entry = dict(folderId="other", path=str(self.data.parent / "outside"), directory="33@44", asked=False)
        registry.write_text(json.dumps({"folders": [entry]}))
        with self.assertRaisesRegex(RuntimeError, "watched_registry_incomplete"):
            legacy._inventory(self.ctx["roots"])
        registry.write_text(json.dumps({"folders": [dict(entry, folderId="watch")]}))
        self.assertEqual(legacy._inventory(self.ctx["roots"])["versions"], 2)

    def test_plist_inside_source_data(self):
        self.ctx["plist"] = self.data / "service.plist"
        with self.assertRaisesRegex(RuntimeError, "store_overlap"):
            legacy.preflight(self.ctx)

    def test_space_refusal(self):
        with patch.object(legacy.shutil, "disk_usage") as usage:
            # Enough for the old two copies plus scratch, but not the new recovery point.
            usage.return_value.free = 3 * legacy.sc.total_bytes(legacy.sc.scan(self.ctx["roots"])) + (64 << 20)
            with self.assertRaisesRegex(RuntimeError, "insufficient_space"):
                legacy.preflight(self.ctx)
        self.assertFalse(self.ctx["home"].exists())
