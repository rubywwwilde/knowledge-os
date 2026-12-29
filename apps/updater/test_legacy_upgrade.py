"""Journal, refusal and cutover invariants for the one-time upgrade."""
import contextlib
import io
import json
import os
import plistlib
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import legacy_upgrade as bridge


class Cut(BaseException):
    """Simulate a dead coordinator (ordinary exception recovery must not run)."""


class Identity(unittest.TestCase):
    def test_service_configuration_matches_in_both_directions(self):
        config = dict(WorkingDirectory="/app", ProgramArguments=["/bin/node", "apps/server/src/main.ts"],
                      EnvironmentVariables={"PORT": "8123", "CUSTOM": "keep"})
        job = ("\targuments = {\n\t\t/bin/node\n\t\tapps/server/src/main.ts\n\t}\n"
               "\tworking directory = /app\n\tinherited environment = {\n\t\tHOME => /benign\n\t}\n"
               "\tenvironment = {\n\t\tPORT => 8123\n\t\tCUSTOM => keep\n\t}\n")
        bridge.matches(job, config)
        for changed in [job.replace("keep", "unexpected"), job.replace("\t\tCUSTOM => keep\n", "")]:
            with self.assertRaisesRegex(RuntimeError, "service_mismatch"):
                bridge.matches(changed, config)
        for name in ["KOS_LOCAL_MODELS_ONLY", "MEMORY_OS_PROVIDER", "KWIZ_PROFILE", "SEARCH_DIR",
                     "PIPELINE_ENABLED", "GRAPH_DATA_DIR", "MDFY_API", "BLOB_DIR"]:
            with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "service_mismatch"):
                bridge.matches(job.replace("keep\n", f"keep\n\t\t{name} => 1\n"), config)


class WithoutGit(unittest.TestCase):
    def test_a_mac_without_git_is_told_so_and_not_that_the_folder_is_no_checkout(self):
        from test_store_copy import without_git
        with tempfile.TemporaryDirectory() as folder:
            without_git(self, Path(folder))
            with self.assertRaisesRegex(RuntimeError, "git_missing"):
                bridge.revision(Path(folder).resolve())
            self.assertFalse((Path(folder) / "window-opened").exists())


class Upgrade(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "demo.plist"
        app = self.root / "app"
        entry = app / "apps/server/src/main.ts"
        entry.parent.mkdir(parents=True)
        entry.touch()
        self.data = self.root / "data"
        self.data.mkdir()
        (self.data / "sync.sqlite").touch()
        self.old = dict(Label="demo", WorkingDirectory=str(app), ProgramArguments=["/bin/node", "apps/server/src/main.ts"],
                        RunAtLoad=True, KeepAlive=True, EnvironmentVariables={"DATA_DIR": str(self.data)})
        self.original = plistlib.dumps(self.old)
        self.path.write_bytes(self.original)
        self.new = {**self.old, "WorkingDirectory": str(bridge.APP)}
        self.service = self.old
        self.stages = []
        self.cut = ""
        self.log = []
        self.start_failure = False
        stack.enter_context(patch.dict(os.environ, HOME=str(self.root)))
        stack.enter_context(patch.multiple(
            bridge, identify=lambda root: "d01c2d5", revision=lambda root: "1" * 40,
            verify_running=lambda ctx, out: self.assertEqual(out, self.old),
            loaded=lambda ctx: self.service, stop=lambda ctx, out: setattr(self, "service", None),
            field=lambda out, key: "10" if key == "pid" and out else "",
            matches=lambda out, expected: self.assertEqual(out, expected),
            ensure_running=self.start, listening=lambda port: bool(self.service),
            verify_launcher=lambda ctx, document: self.assertEqual(self.service, self.new), emit=self.observe))
        stack.enter_context(patch.multiple(
            bridge.legacy_store, preflight=lambda ctx: None, stage=self.stage, unchanged=lambda ctx, info: None,
            _idle=lambda roots: self.assertIsNone(self.service)))
        stack.enter_context(patch.multiple(
            bridge.legacy_launch, preflight=lambda ctx: None, prepare=lambda ctx, info: self.new,
            check=lambda ctx, info, running: self.assertEqual((info["backup"], running()), (self.stages[-1], True))))

    def observe(self, ctx, event, **fields):
        self.log.append(event)
        if self.cut == event:
            raise Cut()

    def start(self, ctx, doc):
        self.assertEqual(plistlib.loads(self.path.read_bytes()), doc)
        self.assertIn(self.service, (None, doc))
        if self.start_failure:
            raise RuntimeError("start_failed")
        self.service = doc

    def stage(self, ctx):
        self.assertIsNone(self.service)
        self.assertEqual(plistlib.loads(self.path.read_bytes()), bridge.idle("demo"))
        self.stages.append(str(ctx["backups"]))
        return {"backup": self.stages[-1]}

    def repeat(self):
        bridge.upgrade({"lock_fd": 1}, self.path)

    def interrupted(self, at):
        self.cut = at
        with self.assertRaises(Cut):
            self.repeat()
        self.cut = ""

    def test_kill_at_the_first_journal_rename_leaves_a_retryable_home(self):
        key = bridge.digest(os.fsencode(self.path))
        home = self.root / "Library" / "Application Support" / "KWIZ Upgrades" / key
        run = home / ("a" * 32)
        run.mkdir(parents=True)
        home.chmod(0o700)
        child = """
import os, signal, sys
from pathlib import Path
import legacy_upgrade as bridge
run = Path(sys.argv[1])
def cut(source, target):
    assert target == run.parent / "bridge.json"
    os.kill(os.getpid(), signal.SIGKILL)
os.replace = cut
bridge.save(dict(run=run, home=run.parent, record={"id": run.name}), "preparing")
"""
        trial = subprocess.run([sys.executable, "-B", "-c", child, str(run)],
                               cwd=Path(bridge.__file__).parent, capture_output=True)
        self.assertEqual(trial.returncode, -signal.SIGKILL, trial.stderr)
        self.assertEqual(list(home.iterdir()), [run])
        self.assertEqual(len(list(run.glob(".kwiz-*"))), 1)
        self.repeat()
        self.assertEqual(self.service, self.new)
        self.assertTrue((home / "bridge.json").is_file())

    def test_an_unowned_partial_file_in_the_operation_home_still_refuses(self):
        key = bridge.digest(os.fsencode(self.path))
        home = self.root / "Library" / "Application Support" / "KWIZ Upgrades" / key
        home.mkdir(parents=True, mode=0o700)
        unknown = home / ".kwiz-unknown"
        unknown.write_bytes(b"keep")
        with self.assertRaisesRegex(RuntimeError, "unknown_destination"):
            self.repeat()
        self.assertEqual(unknown.read_bytes(), b"keep")
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_rejects_ambiguous_arguments_before_service_selection(self):
        for args in (["--pl", str(self.path)],
                     ["--plist", str(self.path), "--plist", "/other.plist"],
                     ["--plist=" + str(self.path), "--plist", str(self.path)]):
            with self.subTest(args=args), patch.object(sys, "argv", ["Upgrade.command", *args]), \
                    patch.object(bridge, "upgrade") as upgrade, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    bridge.main()
                self.assertEqual(caught.exception.code, 2)
                upgrade.assert_not_called()

    @unittest.skipUnless(sys.platform == "darwin", "macOS command line tools")
    def test_command_uses_a_stable_interpreter_unless_explicitly_selected(self):
        interpreter = self.root / "python3"
        interpreter.write_text("#!/bin/sh\nexit 45\n")
        interpreter.chmod(0o700)
        env = {"HOME": str(self.root), "PATH": str(self.root) + ":/usr/bin:/bin"}
        command = [str(Path(bridge.__file__).with_name("Upgrade.command")), "--help"]
        default = subprocess.run(command, env=env, capture_output=True)
        self.assertEqual(default.returncode, 0, default.stderr)
        override = subprocess.run(command, env={**env, "KWIZ_PYTHON": str(interpreter)}, capture_output=True)
        self.assertEqual(override.returncode, 45)

    def test_retry_before_commit_returns_to_known_good_service_before_new_attempt(self):
        self.interrupted("READY_TO_COMMIT")
        self.assertIsNone(self.service)
        self.repeat()
        self.assertNotEqual(self.stages[0], self.stages[1])
        self.assertEqual(self.log.count("SOURCE_RESTORED"), 1)
        self.assertEqual(self.service, self.new)

    def test_backup_failure_interruption_and_retry_commit_only_the_final_receipt(self):
        journal = bridge.operation_home(self.path) / "bridge.json"
        with patch.object(bridge.legacy_launch, "prepare", side_effect=RuntimeError("incomplete_backup")), \
                self.assertRaisesRegex(RuntimeError, "incomplete_backup"):
            self.repeat()
        self.assertEqual(json.loads(journal.read_text())["phase"], "returned")
        self.assertEqual(self.service, self.old)
        self.assertEqual(self.path.read_bytes(), self.original)

        def launcher(ctx, info):
            self.assertIsNone(self.service)
            info["whole_store_copy"] = {"id": ctx["id"], "digest": "b" * 64}
            ctx["emit"]("WHOLE_STORE_COPY_VERIFIED")
            return self.new

        with patch.object(bridge.legacy_launch, "prepare", launcher):
            self.interrupted("WHOLE_STORE_COPY_VERIFIED")
            interrupted = json.loads(journal.read_text())
            self.assertEqual(interrupted["phase"], "preparing")
            self.assertNotIn("ACTIVATION_COMMITTED", self.log)
            self.interrupted("ACTIVATION_COMMITTED")
            chosen = json.loads(journal.read_text())
            self.assertNotEqual(interrupted["id"], chosen["id"])
            self.assertEqual(chosen["info"]["whole_store_copy"]["id"], chosen["id"])
            self.repeat()
            self.repeat()
        self.assertEqual(json.loads(journal.read_text())["info"], chosen["info"])
        self.assertEqual(self.service, self.new)
        self.assertEqual(self.log.count("SOURCE_RESTORED"), 2)
        self.assertEqual(self.log.count("WHOLE_STORE_COPY_VERIFIED"), 2)

    def test_unused_november_models_are_refused_before_service_stop(self):
        (self.data / "models.toml").touch()
        with self.assertRaisesRegex(RuntimeError, "unrecognized_model_policy"):
            self.repeat()
        self.assertEqual(self.service, self.old)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertFalse(self.stages)
        self.assertFalse(self.log)

    def test_a_returned_attempt_binds_no_other_target_and_an_unfinished_one_does(self):
        journal = bridge.operation_home(self.path) / "bridge.json"
        with patch.object(bridge.legacy_store, "stage", side_effect=RuntimeError("bad_copy")), \
                self.assertRaisesRegex(RuntimeError, "bad_copy"):
            self.repeat()
        first = json.loads(journal.read_bytes())
        self.assertEqual(first["phase"], "returned")
        with patch.object(bridge, "revision", return_value="2" * 40):
            # A first upgrade again: the current definition counts, not the one saved by the failed attempt.
            self.old["EnvironmentVariables"]["CUSTOM"] = "changed"
            self.original = plistlib.dumps(self.old)
            self.path.write_bytes(self.original)
            self.service = self.old
            self.interrupted("SOURCE_STOPPED")
        for phase in ("preparing", "committed"):
            record = json.loads(journal.read_text())
            self.assertEqual((record["phase"], record["target"]), (phase, "2" * 40))
            self.assertNotEqual(record["id"], first["id"])
            self.assertEqual(record["original"], bridge.digest(self.original))
            with self.subTest(phase=phase), self.assertRaisesRegex(RuntimeError, "target_changed"):
                self.repeat()
            self.assertEqual(json.loads(journal.read_text()), record)
            if phase == "preparing":
                with patch.object(bridge, "revision", return_value="2" * 40):
                    self.interrupted("ACTIVATION_COMMITTED")
        self.assertTrue((journal.parent / first["id"] / "original.plist").is_file())

    def test_restore_never_rearms_a_busy_store_even_after_retry(self):
        with patch.object(bridge.legacy_store, "stage", side_effect=RuntimeError("store_in_use")), \
                patch.object(bridge.legacy_store, "_idle", side_effect=RuntimeError("store_in_use")):
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "store_in_use"):
                    self.repeat()
                self.assertIsNone(self.service)
                self.assertEqual(plistlib.loads(self.path.read_bytes()), bridge.idle("demo"))
        self.repeat()
        self.assertEqual(self.service, self.new)

    def test_retry_after_kill_cannot_restart_without_proving_idleness(self):
        self.interrupted("SOURCE_STOPPED")
        with patch.object(bridge.legacy_store, "_idle", side_effect=RuntimeError("stop_not_proved")):
            with self.assertRaisesRegex(RuntimeError, "stop_not_proved"):
                self.repeat()
        self.assertIsNone(self.service)
        self.assertEqual(plistlib.loads(self.path.read_bytes()), bridge.idle("demo"))

    def test_still_running_original_is_verified_without_bootstrap(self):
        self.interrupted("RESTART_DISARMED")
        self.cut = "SOURCE_RESTORED"
        with patch.object(bridge, "ensure_running") as start, self.assertRaises(Cut):
            self.repeat()
        start.assert_not_called()
        self.assertEqual(self.service, self.old)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_retry_after_commit_cannot_reseed_or_replace_an_accepted_upload(self):
        self.interrupted("SERVICE_STARTED")
        active = Path(self.stages[0]).parent / "accepted"
        active.write_bytes(b"accepted")
        self.repeat()
        self.repeat()
        self.assertEqual(len(self.stages), 1)
        self.assertNotIn("SOURCE_RESTORED", self.log)
        self.assertEqual(active.read_bytes(), b"accepted")

    def test_committed_start_failure_keeps_choice_and_retries(self):
        self.interrupted("ACTIVATION_COMMITTED")
        self.start_failure = True
        with self.assertRaisesRegex(RuntimeError, "start_failed"):
            self.repeat()
        self.start_failure = False
        self.repeat()
        self.assertEqual(self.service, self.new)
        self.assertEqual(len(self.stages), 1)

    def test_refused_snapshot_restores_the_exact_source_configuration(self):
        with patch.object(bridge.legacy_store, "stage", side_effect=RuntimeError("bad_copy")):
            with self.assertRaisesRegex(RuntimeError, "bad_copy"):
                self.repeat()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.service, self.old)

    def test_missing_history_is_not_replaced_on_recovery(self):
        self.interrupted("SOURCE_STOPPED")
        (self.data / "sync.sqlite").unlink()
        with self.assertRaisesRegex(RuntimeError, "history_missing"):
            self.repeat()
        self.assertIsNone(self.service)
        self.assertFalse((self.data / "sync.sqlite").exists())

    def test_external_plist_edit_prevents_both_switch_and_restore(self):
        self.interrupted("RESTART_DISARMED")
        self.path.write_bytes(b"external")
        with self.assertRaisesRegex(RuntimeError, "plist_changed"):
            self.repeat()
        self.assertEqual(self.path.read_bytes(), b"external")

    def test_refusal_before_disruption_does_not_write_a_journal(self):
        with patch.object(bridge.legacy_store, "preflight", side_effect=RuntimeError("insufficient_space")):
            with self.assertRaisesRegex(RuntimeError, "insufficient_space"):
                self.repeat()
        self.assertFalse(list(self.root.rglob("bridge.json")))
        self.assertEqual(self.service, self.old)
        self.assertEqual(self.path.read_bytes(), self.original)
