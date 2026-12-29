"""The updater must never replace a store after that store reopened for intake (SPEC-348)."""

import contextlib
import io
import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import launcher
import ops
import store_copy
import updater
from test_store_copy import Install, shapes, tree_digest
from test_updater import Base, Fake, git


class ActiveHistory(unittest.TestCase):
    """A missing catalogue on a set-up install cannot be initialized by starting the server."""

    def setUp(self):
        self.install = Install(self)
        self.config = updater.Config(self.install.clone, self.install.state)
        self.history = Path(self.install.roots["data"]) / "sync.sqlite"
        self.saved = self.install.base / "saved.sqlite"
        self.platform = Fake(self.install.clone)

    def update(self):
        manifest = dict(commit="new", migrations=[], downloads=[], schemas_before={}, schemas_after={},
                        risks=[], space_bytes=0, lock_changes=[], image_changes=[], rebuild_minutes=0)
        with mock.patch.object(updater, "verify_package", return_value=manifest), mock.patch.object(updater.Git, "head", return_value="old"):
            return updater.run_update(self.install.base, self.config, self.platform)

    def launch(self, trial=False):
        proof = self.install.base / "started"
        proof.unlink(missing_ok=True)
        command = [sys.executable, "-c", f"import pathlib; pathlib.Path({str(proof)!r}).touch()"]
        result = subprocess.run([sys.executable, "-B", launcher.__file__, "--state", str(self.install.state),
                                 *(["--trial"] if trial else []), "--", *command], timeout=10, capture_output=True)
        self.assertEqual(result.returncode, int(trial), result.stderr)
        return proof.exists()

    def test_a_lost_history_stops_update_and_restart_until_the_file_returns(self):
        self.history.rename(self.saved)
        with self.assertRaises(updater.Refused) as refusal:
            self.update()
        self.assertEqual(refusal.exception.reason, "history_missing")
        self.assertEqual(self.platform.calls, [])
        self.assertFalse(self.launch())
        self.assertFalse(self.launch(trial=True))
        self.assertEqual(json.loads((self.install.state / "status.json").read_text())["path"], str(self.history))
        self.assertFalse(self.history.exists())
        self.saved.rename(self.history)
        self.assertTrue(self.launch())
        self.assertIsNone(updater.status(self.config)["start_failure"])

    def test_no_restart_when_history_is_lost_after_shutdown(self):
        self.platform.bootout = lambda: self.history.rename(self.saved)
        self.assertEqual(self.update(), "snapshot")
        status = updater.status(self.config)
        self.assertEqual(status["reason"], "history_missing")
        self.assertEqual(status["start_failure"]["path"], str(self.history))
        self.assertFalse(status["incomplete"])
        self.assertNotIn("install", self.platform.calls)
        self.assertNotIn("bootstrap", self.platform.calls)

    def test_recovery_status_and_bootstrap_do_not_start_an_older_launcher(self):
        self.history.rename(self.saved)
        journal = updater.Journal(self.config, "missing")
        journal.move("quiescing")
        self.assertEqual(updater.recover(self.config, self.platform), "abandoned")
        self.assertNotIn("bootstrap", self.platform.calls)
        platform = updater.MacPlatform(self.config)
        output = io.StringIO()
        with mock.patch.object(platform, "_agent") as agent, mock.patch.object(updater, "MacPlatform", return_value=platform):
            self.assertFalse(platform.bootstrap())
            with contextlib.redirect_stdout(output):
                updater.main(["status", "--state", str(self.install.state), "--clone", str(self.install.clone)])
            agent.assert_not_called()
        self.assertIn("history_missing", output.getvalue())
        self.assertFalse(self.history.exists())

    def test_registry_requires_each_named_workspace_but_originals_do_not_block_launch(self):
        registry = self.history.parent / "workspaces.json"
        registry.write_text(json.dumps({"workspaces": [{"id": "other"}]}))
        self.assertFalse(self.launch())
        self.assertIn("workspaces/other/sync.sqlite", updater.status(self.config)["start_failure"]["path"])
        registry.write_text("not-json")
        self.assertFalse(self.launch())
        registry.unlink()
        next(path for path in Path(self.install.roots["blob"]).iterdir() if path.name != store_copy.STORE_FILE).unlink()
        self.assertTrue(self.launch())

    def test_only_the_explicit_new_store_can_start_with_no_history(self):
        install = self.install
        created = []

        def first_start():
            target = Path(install.ctx().roots["data"]) / "sync.sqlite"
            self.assertFalse(target.exists())
            self.assertTrue(self.launch())
            target.write_bytes(self.history.read_bytes())  # stand-in for initialization by the server
            created.append(target)

        install.platform.on_start = first_start
        lock = updater.UpdaterLock(install.state)
        self.assertTrue(lock.acquire("store"))
        try:
            code, lines = store_copy.run_new_store(install.ctx(), install.platform, install.hooks, install.emit)
        finally:
            lock.release()
        self.assertEqual(code, 0, lines)
        self.assertTrue(self.launch())
        created[0].unlink()
        self.assertFalse(self.launch())


class ReturnedIdentity(unittest.TestCase):
    """A browser that synced with the store before the update goes on with the returned copy only when the copy is the same history
    (apps/server/src/SyncHistory.ts, `layerChecked`: the file's own number in `history_file` keeps the backend IDs, another file's changes them)."""

    def setUp(self):
        self.install = Install(self)
        (self.install.state / "ops.json").write_text(json.dumps({"clone": str(self.install.clone), "profile": ""}))
        self.data = Path(self.install.roots["data"])
        (self.data / "workspaces" / "other").mkdir(parents=True)
        (self.data / "workspaces.json").write_text(json.dumps({"workspaces": [{"id": "other"}]}))
        for workspace in ("-", "other"):
            path = self.history(self.data, workspace)
            path.unlink(missing_ok=True)
            with contextlib.closing(sqlite3.connect(path)) as db:       # the tables of SyncHistory.ts
                db.executescript("""
                    CREATE TABLE stores (store_id TEXT PRIMARY KEY, backend_id TEXT NOT NULL);
                    CREATE TABLE events (store_id TEXT NOT NULL, seq_num INTEGER NOT NULL, parent_seq_num INTEGER NOT NULL, name TEXT NOT NULL,
                      args TEXT NOT NULL, client_id TEXT NOT NULL, session_id TEXT NOT NULL, received_at TEXT NOT NULL, PRIMARY KEY (store_id, seq_num));
                    CREATE TABLE history_file (id INTEGER PRIMARY KEY CHECK (id = 1), inode INTEGER NOT NULL);
                    INSERT INTO stores VALUES ('lake', 'backend-1');""")
                db.execute("INSERT INTO history_file VALUES (1, ?)", (path.stat().st_ino,))
                for number in (1, 2):
                    self.add(db, number)
                db.commit()
        store_copy.named_schemas(None).update(shapes(self.install.roots))
        with mock.patch.object(store_copy, "Hooks", return_value=self.install.hooks):
            self.snapshot = ops.Ops(self.install.state).snapshot()

    @staticmethod
    def history(data, workspace="-"):
        return data / "sync.sqlite" if workspace == "-" else data / "workspaces" / workspace / "sync.sqlite"

    @staticmethod
    def add(db, number, args="{}"):
        db.execute("INSERT INTO events VALUES ('lake', ?, ?, 'v1.ObjectRenamed', ?, 'tab', 's', '2026-01-02T03:04:05Z')", (number, number - 1, args))

    def change(self, statement, workspace="-", data=None):
        """What the failed version did to a history."""
        with contextlib.closing(sqlite3.connect(self.history(data or self.data, workspace))) as db:
            db.executescript(statement)

    def returned(self):
        """Returns the copy as the updater does; gives its data folder."""
        backup = self.install.backups / self.snapshot["id"]
        before = tree_digest(backup)
        ops.Ops(self.install.state).restore(self.snapshot["id"], self.snapshot["digest"], True)
        self.assertEqual(tree_digest(backup), before)                   # the backup is only read
        return Path(self.install.ctx().roots["data"])

    def named(self, data, workspace="-"):
        with contextlib.closing(sqlite3.connect(self.history(data, workspace))) as db:
            self.assertEqual(db.execute("SELECT backend_id FROM stores").fetchall(), [("backend-1",)])
            return db.execute("SELECT inode FROM history_file").fetchall()

    def another_file(self, data, workspace="-"):
        return self.named(data, workspace) == [(self.history(self.data, workspace).stat().st_ino,)]

    def own_file(self, data, workspace="-"):
        return self.named(data, workspace) == [(self.history(data, workspace).stat().st_ino,)]

    ADDED = "INSERT INTO events VALUES ('lake', 3, 2, 'v1.ObjectCreated', '{}', 'server', 's', '2026-01-02T03:05:05Z')"

    def test_each_workspace_keeps_its_identity_only_when_the_failed_version_added_nothing_to_it(self):
        self.change(self.ADDED, "other")
        data = self.returned()
        self.assertTrue(self.own_file(data))                            # the server takes it for the same history
        self.assertTrue(self.another_file(data, "other"))               # and this one for another

    def test_a_copy_of_a_returned_store_no_server_has_opened_is_another_file(self):
        # The next update copies that store, adds to it and passes. When that copy is restored later, a browser may be ahead of it.
        data, later = self.returned(), self.install.base / "later.sqlite"
        store_copy.copy_one(self.history(data), later)
        with contextlib.closing(sqlite3.connect(later)) as db:
            named = db.execute("SELECT inode FROM history_file").fetchall()
        self.assertEqual(named, [(self.history(data).stat().st_ino,)])
        self.assertNotEqual(named, [(later.stat().st_ino,)])

    def test_a_history_that_is_not_the_copys_or_cannot_be_read_leaves_a_new_identity(self):
        for name, statement in (("rewritten", "UPDATE events SET args = '{\"name\": \"x\"}' WHERE seq_num = 1"),
                                ("another store", "UPDATE stores SET backend_id = 'backend-2'"),
                                ("no table", "DROP TABLE history_file"),
                                ("shorter", "DELETE FROM events WHERE seq_num = 2")):
            with self.subTest(name):
                kept = self.history(self.data).read_bytes()
                self.change(statement)
                self.assertTrue(self.another_file(self.returned()))
                store_copy.write_pointer(self.install.state, {**self.install.ctx().pointer, "roots": self.install.roots})
                self.history(self.data).write_bytes(kept)
        self.history(self.data).write_bytes(b"not a database")
        self.assertTrue(self.another_file(self.returned()))

    def test_a_recovery_that_returns_the_copy_once_more_decides_the_same(self):
        # Killed after the pointer names the returned copy and before the journal says so: the store that is compared now is that copy.
        self.change(self.ADDED, "other")
        self.returned()
        data = self.returned()
        self.assertEqual(self.install.ctx().pointer["generation"], 3)
        self.assertTrue(self.own_file(data))
        self.assertTrue(self.another_file(data, "other"))               # equal to that copy, but a browser may hold what the failed version added


class Serving(Fake):
    """A stand-in with a server and its store. At every step the running server is sent a change, and it takes none while the pause
    stands. That the real server does so is what apps/server/src/SyncServer.test.ts and its neighbours show."""

    def __init__(self, clone):
        super().__init__(clone)
        self.running, self.store, self.copy, self.acknowledged, self.killed = True, [], [], [], False

    def send(self):
        if self.running and not self.paused:
            self.acknowledged.append(len(self.acknowledged))
            self.store.append(self.acknowledged[-1])

    def pause_work(self): self.send(); super().pause_work()
    def bootout(self): self.send(); super().bootout(); self.running = False
    def snapshot(self): self.send(); self.copy = list(self.store); return super().snapshot()
    def bootstrap(self): super().bootstrap(); self.running = True; self.send()
    def remove_superseded(self): self.send(); return super().remove_superseded()
    def restore_snapshot(self, snapshot, allow_stale): self.store = list(self.copy); return super().restore_snapshot(snapshot, allow_stale)
    def resume_work(self): self.send(); super().resume_work(); self.send()

    def post_check(self, snapshot):
        self.send()
        if self.killed:
            raise KeyboardInterrupt()
        return super().post_check(snapshot)


class IntakeBoundary(Base):
    def prepare(self, outcome):
        self.platform.check_ok = outcome != "rolled_back"
        self.platform.snapshot_ok = outcome != "snapshot"
        if outcome == "rolled_back":
            self.platform.stores["history_head"] = "changed"
        return self.package()

    def assert_pending(self, outcome):
        state = updater.status(self.config)
        self.assertEqual(state["state"], outcome)
        self.assertTrue(state["incomplete"])
        self.assertTrue(state["resume_pending"])
        self.assertIn("resume_pending", state["next_step"])
        self.assertIsNone(updater.closing_update(self.config, self.platform))

    def finish(self, outcome):
        self.config.reload_agent = False  # the launcher already owns the next start
        self.assert_pending(outcome)
        self.assertEqual(updater.recover(self.config, self.platform), outcome)
        self.assertFalse(self.platform.paused)
        self.assertFalse(updater.incomplete(self.config))
        self.assertFalse(updater.status(self.config)["resume_pending"])
        self.assertEqual(updater.recover(self.config, self.platform), "none")
        self.assertEqual(self.head(), self.second if outcome == "done" else self.first)
        self.assertEqual(self.platform.calls.count("restore"), int(outcome == "rolled_back"))

    def cut(self, outcome, after_open):
        package = self.prepare(outcome)
        resume = self.platform.resume_work

        def interrupted():
            # Read the journal back from disk at the first point that could accept a write.
            self.assertTrue(self.platform.paused)
            self.assert_pending(outcome)
            if after_open:
                resume()
                self.platform.stores["history_head"] = "acknowledged"
            raise KeyboardInterrupt()

        with mock.patch.object(self.platform, "resume_work", interrupted), self.assertRaises(KeyboardInterrupt):
            updater.run_update(package, self.config, self.platform, "cut")
        self.assertEqual(self.platform.paused, not after_open)
        self.finish(outcome)

    def test_the_pause_covers_every_step_from_the_copy_to_the_decision(self):
        # The updater's part of it: a server that takes nothing while the pause stands loses nothing it took, whichever way the update ends.
        for outcome, killed in (("done", False), ("rolled_back", False), ("rolled_back", True)):
            with self.subTest(outcome=outcome, killed=killed):
                git(self.clone, "checkout", "-q", "--detach", self.first)
                self.platform = Serving(self.clone)
                self.platform.killed = killed
                package = self.prepare(outcome)
                if killed:
                    with self.assertRaises(KeyboardInterrupt):
                        updater.run_update(package, self.config, self.platform, "killed")
                    self.assertTrue(self.platform.paused)
                    updater.recover(self.config, self.platform)
                else:
                    updater.run_update(package, self.config, self.platform, outcome)
                self.platform.send()
                self.assertEqual(updater.status(self.config)["state"], outcome)
                self.assertEqual(self.platform.calls.count("restore"), int(outcome == "rolled_back"))
                self.assertEqual(self.platform.store, self.platform.acknowledged)
                self.assertGreaterEqual(len(self.platform.acknowledged), 3)  # before the pause and after the decision

    def test_cut_before_opening_the_new_store(self):
        self.cut("done", False)

    def test_cut_after_accepting_a_write_on_the_new_store(self):
        self.cut("done", True)

    def test_cut_before_reopening_the_restored_store(self):
        self.cut("rolled_back", False)

    def test_cut_after_accepting_a_write_on_the_restored_store(self):
        self.cut("rolled_back", True)

    def test_failed_resume_command_is_visible_and_retryable(self):
        package = self.prepare("done")
        with mock.patch.object(self.platform, "resume_work", side_effect=subprocess.SubprocessError()):
            self.assertEqual(updater.run_update(package, self.config, self.platform, "error"), "done")
            self.assert_pending("done")
            self.assertEqual(updater.recover(self.config, self.platform), "done")
        self.assertTrue(self.platform.paused)
        self.assertEqual(self.blocks().count("RESUME_FAILED"), 2)
        self.finish("done")

    def test_failed_resume_after_refused_copy_preserves_the_refusal(self):
        package = self.prepare("snapshot")
        with mock.patch.object(self.platform, "resume_work", side_effect=updater.StepFailed("resume_failed")):
            self.assertEqual(updater.run_update(package, self.config, self.platform, "copy"), "snapshot")
            self.assert_pending("snapshot")
            self.assertEqual(updater.recover(self.config, self.platform), "snapshot")
        self.assertTrue(self.platform.paused)
        self.finish("snapshot")
        self.assertEqual(updater.status(self.config)["reason"], "snapshot_failed")
        self.assertNotIn("install", self.platform.calls)

    def test_failed_journal_save_after_rollback_cannot_undo_a_write(self):
        package = self.prepare("rolled_back")
        save = updater.Journal.save

        def fail_after_open(journal, **fields):
            if fields.get("resume_pending") is False:
                self.assertFalse(self.platform.paused)
                self.platform.stores["history_head"] = "acknowledged"
                raise OSError("disk full")
            save(journal, **fields)

        with mock.patch.object(updater.Journal, "save", fail_after_open):
            self.assertEqual(updater.run_update(package, self.config, self.platform, "disk"), "rolled_back")
        self.finish("rolled_back")

    def test_unrelated_pause_survives_a_stale_terminal_marker_and_a_new_update(self):
        legacy = updater.Journal(self.config, "legacy")
        legacy.move("done")
        legacy.marker.write_text("legacy")
        pause = self.state / "intake-paused"
        pause.write_text("other operation")
        self.assertEqual(updater.recover(self.config, self.platform), "done")
        self.assertFalse(updater.incomplete(self.config))
        with self.assertRaises(updater.Refused) as refusal:
            updater.run_update(self.package(), self.config, self.platform)
        self.assertEqual(refusal.exception.reason, "intake_paused")
        self.assertNotIn("resume", self.platform.calls)
        self.assertEqual(pause.read_text(), "other operation")

    def test_cut_after_resume_was_saved_only_clears_the_marker(self):
        package = self.prepare("rolled_back")
        save = updater.Journal.save

        def cut_after_save(journal, **fields):
            save(journal, **fields)
            if fields.get("resume_pending") is False:
                self.platform.stores["history_head"] = "acknowledged"
                raise KeyboardInterrupt()

        with mock.patch.object(updater.Journal, "save", cut_after_save), self.assertRaises(KeyboardInterrupt):
            updater.run_update(package, self.config, self.platform, "cut")
        self.assertTrue(updater.incomplete(self.config))
        self.assertFalse(updater.status(self.config)["resume_pending"])
        self.platform.paused = True  # a separate pause after the previous one ended
        with mock.patch.object(updater, "unfinished_keep", return_value=["apps/web/dist"]):
            self.assertEqual(updater.recover(self.config, self.platform), "rolled_back")
        self.assertTrue(self.platform.paused)
        self.assertEqual(self.platform.calls.count("restore"), 1)
        self.assertEqual(updater.recover(self.config, self.platform), "none")

    def test_explicit_incomplete_journal_cannot_automatically_restore(self):
        journal = updater.Journal(self.config, "old")
        journal.move("quiescing")
        journal.move("starting", snapshot={**self.platform.snapshot(), "complete": False}, previous_commit=self.first)
        with mock.patch.object(updater, "_ordinary", return_value=True), mock.patch.object(updater, "_disks_missing", return_value=[]):
            self.assertEqual(updater.recover(self.config, self.platform), "rollback_failed")
            self.assertNotIn("restore", self.platform.calls)
            self.assertNotIn("resume", self.platform.calls)
            self.assertTrue(updater.incomplete(self.config))
            # A legacy receipt without this flag may still be checked against its copy by the restore command.
            journal = updater.Journal.open(self.config)
            journal.data["snapshot"].pop("complete")
            journal.save()
            self.assertEqual(updater.recover(self.config, self.platform), "rolled_back")
            self.assertEqual(self.platform.calls.count("restore"), 1)
