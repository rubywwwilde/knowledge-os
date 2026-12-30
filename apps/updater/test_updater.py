"""Behaviour of the updater and the launcher (SPEC-324, B3 and B5) on synthetic repositories and a stand-in platform."""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import build_package
import launcher
import updater
from test_upgrade_picker import disks_numbered_anew
from updater import Config, Platform, Refused, run_update

HERE = Path(__file__).parent
TEST_LOG = os.path.join(tempfile.mkdtemp(prefix="kwiz-test-log-"), "updater.log")
os.environ["KWIZ_UPDATER_LOG"] = TEST_LOG   # never the user's own updater log


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


class Fake(Platform):
    def __init__(self, clone: Path):
        self.clone = clone
        self.calls: list[str] = []
        self.answers = True
        self.dialogs: list[str] = []
        self.clients = [0]
        self.free = 10**12
        self.reachable_urls = True
        self.snapshot_ok = True
        self.check_ok = True
        self.paused = False
        self.stores = {"history_head": "h1", "schemas": {"history": "s1"}}
        self.restore_ok = True
        self.age = 10.0
        self.install_raises: BaseException | None = None
        self.agent_args = ["node", "server.js"]
        self.lint = True
        self.trial = True
        self.download_error = False
        self.download_bytes = b"x" * 100
        self.install_seen = None

    def confirm(self, title, text):
        self.dialogs.append(title)
        return self.answers

    def notify(self, title, text): self.calls.append("notify")
    def free_bytes(self, path): return self.free
    def reachable(self, url): return self.reachable_urls
    def lint_plist(self, path): return self.lint
    def bootout(self): self.calls.append("bootout")
    def bootstrap(self): self.calls.append("bootstrap")
    def agent_arguments(self): return self.agent_args
    def launcher_trial(self, launcher_path, command): self.calls.append("trial"); return self.trial

    def client_count(self):
        return self.clients.pop(0) if len(self.clients) > 1 else self.clients[0]

    def pause_work(self): self.paused = True; self.calls.append("pause")
    def resume_work(self): self.paused = False; self.calls.append("resume")
    def processes_gone(self): return True

    def snapshot(self):
        if not self.snapshot_ok:
            raise updater.StepFailed("snapshot_failed")
        return {"id": "snap-1", "digest": "d" * 64, "counts": {"items": 3}, "history_head": "h1",
                "schemas": {"history": "s1"}, "generation": 1}

    def verify_snapshot(self, snapshot): return self.snapshot_ok
    def store_state(self): return self.stores
    def snapshot_age_seconds(self, snapshot): return self.age

    def restore_snapshot(self, snapshot, allow_stale):
        if not self.restore_ok:
            raise updater.StepFailed("restore_failed")
        self.calls.append("restore")
        return 2

    def download(self, url, destination):
        if self.download_error:
            raise OSError("down")
        destination.write_bytes(self.download_bytes)

    def run_install(self, commands, cwd, env=None):
        self.calls.append("install")
        self.install_seen = (commands, env)
        if self.install_raises is not None:
            raise self.install_raises
        (cwd / "node_modules").mkdir(exist_ok=True)
        (cwd / "node_modules" / "new.txt").write_text("new")

    def post_check(self, snapshot): return (self.check_ok, "ok" if self.check_ok else "check_failed")
    def remove_superseded(self): self.calls.append("remove_superseded"); return 2


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.clone = root / "clone"
        self.clone.mkdir()
        git(self.clone, "init", "-q", "-b", "main")
        (self.clone / "app.txt").write_text("one")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "one")
        self.first = git(self.clone, "rev-parse", "HEAD")
        (self.clone / "app.txt").write_text("two")
        git(self.clone, "commit", "-qam", "two")
        self.second = git(self.clone, "rev-parse", "HEAD")
        git(self.clone, "reset", "-q", "--hard", self.first)
        (self.clone / "node_modules").mkdir()
        (self.clone / "node_modules" / "old.txt").write_text("old")
        # node_modules is untracked on purpose, as in the installed clone.
        (self.clone / ".git" / "info" / "exclude").write_text("node_modules\n")
        self.state = root / "state"
        self.state.mkdir()
        self.config = Config(clone=self.clone, state=self.state, client_poll_seconds=0.01)
        self.platform = Fake(self.clone)
        log = root / "updater.log"
        updater.configure_log(str(log))
        self.log = log

    def tearDown(self):
        for handler in updater.logger.handlers:
            handler.close()
        updater.logger.handlers = []
        self.tmp.cleanup()

    def package(self, **over) -> Path:
        out = Path(self.tmp.name) / ("pkg" + str(len(list(Path(self.tmp.name).glob("pkg*")))))
        args = dict(schemas_before={"history": "s1"}, schemas_after={"history": "s1"}, migrations=[], risks=["a risk"],
                    rebuild_minutes=3)
        args.update(over)
        build_package.build(self.clone, over.pop("commit", self.second), over.pop("prerequisite", self.first), out, **args) \
            if False else build_package.build(self.clone, self.second, self.first, out, **args)
        return out

    def head(self) -> str:
        return git(self.clone, "rev-parse", "HEAD")

    def lines(self) -> list[str]:
        for handler in updater.logger.handlers:
            handler.flush()
        return self.log.read_text().splitlines()

    def blocks(self) -> list[str]:
        return [line.split("][")[2].split("]")[0] for line in self.lines() if "][" in line]


class Refusals(Base):
    def assertUntouched(self):
        self.assertEqual(self.head(), self.first)
        self.assertFalse((self.state / "update-incomplete").exists())
        self.assertFalse((self.state / "updates").exists())
        self.assertEqual(self.platform.calls, [])

    def test_bad_checksum(self):
        pkg = self.package()
        (pkg / "code.bundle").write_bytes((pkg / "code.bundle").read_bytes() + b"x")
        with self.assertRaises(Refused) as caught:
            run_update(pkg, self.config, self.platform)
        self.assertEqual(caught.exception.reason, "checksum_mismatch")
        self.assertUntouched()
        self.assertIn("PACKAGE_REFUSED", self.blocks())

    def test_missing_prerequisite(self):
        pkg = self.package()
        manifest = json.loads((pkg / "manifest.json").read_text())
        manifest["prerequisite"] = "0" * 40
        (pkg / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(Refused) as caught:
            run_update(pkg, self.config, self.platform)
        self.assertEqual(caught.exception.reason, "prerequisite_missing")
        self.assertUntouched()

    def test_the_same_package_is_refused_once_it_is_installed_and_accepted_after_a_failure_or_the_way_back(self):
        pkg = self.package()
        self.platform.check_ok = False
        self.assertEqual(run_update(pkg, self.config, self.platform, "u1"), "rolled_back")
        self.platform.check_ok = True
        self.assertEqual(run_update(pkg, self.config, self.platform, "u2"), "done")          # accepted again after the failure
        calls = list(self.platform.calls)
        with self.assertRaises(Refused) as caught:
            run_update(pkg, self.config, self.platform, "u3")
        self.assertEqual((caught.exception.reason, self.head(), self.platform.calls), ("already_installed", self.second, calls))
        git(self.clone, "checkout", "-q", "--detach", self.first)                            # the way back by hand
        self.assertEqual(run_update(pkg, self.config, self.platform, "u4"), "done")

    def test_unreachable_download_and_too_little_space(self):
        pkg = self.package(downloads=["https://mirror.example.com/image|100|09ecb6ebc8bcefc733f6f2ec44f791abeed6a99edf0cc31519637898aebd52d8"], space_bytes=50)
        self.platform.reachable_urls = False
        with self.assertRaises(Refused) as caught:
            run_update(pkg, self.config, self.platform)
        self.assertEqual(caught.exception.reason, "download_unreachable")
        self.assertUntouched()
        self.platform.reachable_urls = True
        self.platform.free = 120
        with self.assertRaises(Refused) as caught:
            run_update(pkg, self.config, self.platform)
        self.assertEqual(caught.exception.reason, "insufficient_space")
        self.assertUntouched()

    def test_nothing_proceeds_without_the_dialog(self):
        pkg = self.package()
        self.platform.answers = False
        with self.assertRaises(Refused) as caught:
            run_update(pkg, self.config, self.platform)
        self.assertEqual(caught.exception.reason, "declined")
        self.assertUntouched()
        self.assertEqual(self.platform.dialogs, ["Update plan"])


class Planning(Base):
    def test_plan_matches_the_manifest(self):
        pkg = self.package(migrations=["door 10 to 11"], schemas_after={"history": "s2"}, image_changes=["harness image"],
                           downloads=["https://mirror.example.com/image|2048|09ecb6ebc8bcefc733f6f2ec44f791abeed6a99edf0cc31519637898aebd52d8"], space_bytes=1000, rebuild_minutes=7)
        manifest = updater.read_manifest(pkg)
        text = updater.plan_text(manifest, 5000)
        for expected in ("door 10 to 11", "history", "harness image", "https://mirror.example.com/image", "3048", "5000", "7 minutes", "a risk"):
            self.assertIn(expected, text)


class Applying(Base):
    def test_success_walks_the_states_and_keeps_the_previous_environment(self):
        pkg = self.package()
        self.platform.clients = [2, 1, 0]
        self.assertEqual(run_update(pkg, self.config, self.platform, "u1"), "done")
        self.assertEqual(self.head(), self.second)
        journal = json.loads((self.state / "updates" / "u1" / "journal.json").read_text())
        path = [item[1] for item in journal["history"]]
        self.assertEqual(path, ["verified", "planned", "confirmed", "quiescing", "snapshot", "installing", "starting", "checking", "done"])
        self.assertFalse((self.state / "update-incomplete").exists())
        self.assertTrue((self.state / "previous-env" / "u1" / "node_modules" / "old.txt").exists())
        self.assertEqual((self.clone / "node_modules" / "new.txt").read_text(), "new")
        self.assertLess(self.platform.calls.index("pause"), self.platform.calls.index("bootout"))
        self.assertGreater(self.platform.calls.index("remove_superseded"), self.platform.calls.index("install"))
        self.assertGreaterEqual(self.platform.calls.count("notify"), 2)  # told to close the tabs while two, then one were open
        for block in ("PACKAGE_VERIFIED", "PLAN_READY", "UPDATE_CONFIRMED", "CLIENTS_CLOSED", "SNAPSHOT_FINISHED", "INSTALL_FINISHED", "UPDATE_CHECK_FINISHED"):
            self.assertIn(block, self.blocks())
        self.assertEqual(self.blocks().count("UPDATE_STATE_CHANGED"), 9)

    def test_a_snapshot_that_fails_stops_in_snapshot_with_the_old_code(self):
        pkg = self.package()
        self.platform.snapshot_ok = False
        self.assertEqual(run_update(pkg, self.config, self.platform, "u2"), "snapshot")
        self.assertEqual(self.head(), self.first)
        self.assertFalse((self.state / "previous-env" / "u2").exists())
        self.assertFalse((self.state / "update-incomplete").exists())
        self.assertEqual(self.platform.calls[-2:], ["resume", "bootstrap"])
        self.assertIn("SNAPSHOT_FAILED", self.blocks())

    def test_a_failed_check_rolls_back_code_only_when_no_schema_changed(self):
        pkg = self.package()
        self.platform.check_ok = False
        self.assertEqual(run_update(pkg, self.config, self.platform, "u3"), "rolled_back")
        self.assertEqual(self.head(), self.first)
        self.assertEqual((self.clone / "node_modules" / "old.txt").read_text(), "old")
        self.assertNotIn("restore", self.platform.calls)
        journal = json.loads((self.state / "updates" / "u3" / "journal.json").read_text())
        self.assertEqual(journal["data_source"], "kept_roots")
        self.assertFalse((self.state / "update-incomplete").exists())
        self.assertNotIn("remove_superseded", self.platform.calls)

    def test_the_failed_starts_of_the_new_version_do_not_count_against_the_one_that_is_back(self):
        pkg, left, start = self.package(), [self.state / name for name in ("start-failures.json", "status.json")], self.platform.bootstrap

        def bootstrap():
            if self.head() == self.first:
                self.assertEqual([path.name for path in left if path.exists()], [])
            else:
                left[0].write_text("[]")
                left[1].write_text('{"stopped": true, "reason": "repeating_failure"}')
            start()
        self.platform.check_ok, self.platform.bootstrap = False, bootstrap
        self.assertEqual(run_update(pkg, self.config, self.platform, "u3"), "rolled_back")
        self.assertIsNone(updater.status(self.config)["start_failure"])

    def test_a_changed_schema_restores_the_snapshot_into_the_next_generation(self):
        pkg = self.package()
        self.platform.check_ok = False
        self.platform.stores = {"history_head": "h1", "schemas": {"history": "s2"}}
        self.assertEqual(run_update(pkg, self.config, self.platform, "u4"), "rolled_back")
        self.assertIn("restore", self.platform.calls)
        journal = json.loads((self.state / "updates" / "u4" / "journal.json").read_text())
        self.assertEqual((journal["data_source"], journal["generation"]), ("snapshot", 2))

    def test_a_stale_snapshot_asks_before_it_is_restored(self):
        pkg = self.package()
        self.platform.check_ok = False
        self.platform.stores = {"history_head": "h9", "schemas": {"history": "s1"}}
        self.platform.age = 10**6
        self.platform.answers = True
        self.assertEqual(run_update(pkg, self.config, self.platform, "u5"), "rolled_back")
        self.assertEqual(self.platform.dialogs.count("Rollback"), 1)

    def test_a_failing_rollback_ends_rollback_failed(self):
        pkg = self.package()
        self.platform.check_ok = False
        self.platform.stores = {"history_head": "h9", "schemas": {"history": "s1"}}
        self.platform.restore_ok = False
        self.assertEqual(run_update(pkg, self.config, self.platform, "u6"), "rollback_failed")
        self.assertIn("ROLLBACK_FAILED", self.blocks())
        self.assertTrue((self.state / "update-incomplete").exists())   # a failed rollback keeps the marker: no server on half-returned data (D6)


class Interrupted(Base):
    def test_a_kill_during_checkout_is_rolled_back_by_recovery(self):
        pkg = self.package()
        self.platform.install_raises = KeyboardInterrupt()  # the updater is gone from here on; nothing after it runs
        with self.assertRaises(KeyboardInterrupt):
            run_update(pkg, self.config, self.platform, "u7")
        self.assertEqual(self.head(), self.second)  # half installed
        self.assertTrue((self.state / "update-incomplete").exists())
        self.config.reload_agent = False
        fresh = Fake(self.clone)
        self.assertEqual(updater.recover(self.config, fresh), "rolled_back")
        self.assertEqual(self.head(), self.first)
        self.assertEqual((self.clone / "node_modules" / "old.txt").read_text(), "old")
        self.assertNotIn("bootstrap", fresh.calls)
        self.assertNotIn("bootout", fresh.calls)
        self.assertIn("UPDATE_RECOVERY_STARTED", self.blocks())

    def test_a_kill_during_quiescing_is_abandoned_and_unpaused(self):
        pkg = self.package()

        class Dies(Fake):
            def pause_work(self):
                raise KeyboardInterrupt()

        platform = Dies(self.clone)
        with self.assertRaises(KeyboardInterrupt):
            run_update(pkg, self.config, platform, "u8")
        self.assertTrue((self.state / "update-incomplete").exists())
        again = Fake(self.clone)
        self.assertEqual(updater.recover(self.config, again), "abandoned")
        self.assertEqual(self.head(), self.first)
        self.assertIn("resume", again.calls)
        self.assertIn("bootstrap", again.calls)  # reload from "Status": the agent was booted out
        self.assertFalse((self.state / "update-incomplete").exists())
        self.assertEqual(updater.status(self.config)["state"], "abandoned")

    def test_status_shows_the_interrupted_update_until_recovery_ends(self):
        pkg = self.package()
        self.platform.install_raises = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            run_update(pkg, self.config, self.platform, "u9")
        shown = updater.status(self.config)
        self.assertEqual((shown["incomplete"], shown["state"]), (True, "installing"))
        updater.recover(self.config, Fake(self.clone))
        self.assertEqual(updater.status(self.config)["incomplete"], False)


PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.example.server</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/local/bin/node</string>
    <string>server.js</string>
  </array>
  <key>KeepAlive</key>
  <true/>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PORT</key>
    <string>8100</string>
  </dict>
  <key>StandardErrorPath</key>
  <string>/tmp/x.log</string>
</dict>
</plist>
"""


class LaunchConfig(Base):
    def test_only_keepalive_and_arguments_change(self):
        new = updater.edit_plist(PLIST, ["/usr/bin/python3", "/state/launcher.py", "--", "/usr/local/bin/node", "server.js"])
        import plistlib
        old_data, new_data = plistlib.loads(PLIST.encode()), plistlib.loads(new.encode())
        changed = {key for key in set(old_data) | set(new_data) if old_data.get(key) != new_data.get(key)}
        self.assertEqual(changed, {"KeepAlive", "ProgramArguments"})
        self.assertEqual(new_data["KeepAlive"], {"SuccessfulExit": False})
        # Everything outside the two keys is byte-identical.
        for fragment in ("<string>com.example.server</string>", "<key>EnvironmentVariables</key>", "<string>/tmp/x.log</string>"):
            self.assertIn(fragment, new)
        self.assertEqual(new.split("<key>ProgramArguments</key>")[0], PLIST.split("<key>ProgramArguments</key>")[0])
        self.assertEqual(new.split("<key>EnvironmentVariables</key>")[1], PLIST.split("<key>EnvironmentVariables</key>")[1])

    def test_install_step_confirms_applies_once_and_restores_on_failure(self):
        plist = Path(self.tmp.name) / "agent.plist"
        plist.write_text(PLIST)
        self.config.plist = plist
        self.platform.trial = False
        with self.assertRaises(Refused):
            updater.install_launcher(self.config, self.platform, "x")
        self.assertEqual(plist.read_text(), PLIST)
        self.assertFalse((self.state / "launcher-installed").exists())
        self.platform.trial = True
        # The fake reports the old arguments, so the loaded-arguments check refuses: the old plist is restored again.
        with self.assertRaises(Refused):
            updater.install_launcher(self.config, self.platform, "x")
        self.assertEqual(plist.read_text(), PLIST)
        class Loaded(Fake):
            def agent_arguments(inner): return ["python3", str(self.state / "launcher.py")]
        platform = Loaded(self.clone)
        self.assertTrue(updater.install_launcher(self.config, platform, "x"))
        self.assertIn("<false/>", plist.read_text())
        self.assertTrue(plist.with_name("agent.plist.before-launcher").exists())
        self.assertFalse(updater.install_launcher(self.config, platform, "y"))  # later packages do not touch it


    def test_a_fresh_install_shows_the_commit_of_its_code_from_the_first_start(self):
        plist = Path(self.tmp.name) / "agent.plist"
        plist.write_text(PLIST)
        self.config.plist = plist
        shown = []

        class Loaded(Fake):
            def agent_arguments(inner): return ["python3", str(self.state / "launcher.py")]
            def bootstrap(inner): shown.append(launcher.generation_environment(self.state).get("KWIZ_RELEASE_COMMIT"))
        updater.install_launcher(self.config, Loaded(self.clone), "setup", confirmed=True)
        self.assertEqual(shown, [self.first])
        self.assertFalse((self.state / "release.json").exists())

    def test_after_an_update_by_git_the_release_is_the_commit_in_the_clone_and_release_json_stays(self):
        (self.state / "launcher-config.json").write_text(json.dumps({"clone": str(self.clone), "plist": None}))
        written = json.dumps({"commit": self.first, "manifest_digest": "d" * 64})
        (self.state / "release.json").write_text(written)
        self.assertEqual(launcher.generation_environment(self.state)["KWIZ_RELEASE_MANIFEST_DIGEST"], "d" * 64)
        git(self.clone, "checkout", "-q", "--detach", self.second)
        env = launcher.generation_environment(self.state)
        self.assertEqual((env["KWIZ_RELEASE_COMMIT"], "KWIZ_RELEASE_MANIFEST_DIGEST" in env), (self.second, False))
        self.assertEqual((self.state / "release.json").read_text(), written)


class Guides(unittest.TestCase):
    def test_every_setting_the_guides_name_stands_in_the_code(self):
        root, form = HERE.parents[1], re.compile(r"\b(?:KOS|KWIZ|MEMORY_OS)_[A-Z0-9_]*[A-Z0-9]\b")
        named = {name for guide in ("install", "operations", "deployment") for name in form.findall((root / "docs" / (guide + ".md")).read_text())}
        self.assertGreater(len(named), 20)
        found = set()
        for folder, names, files in os.walk(root / "apps"):
            names[:] = [n for n in names if n not in ("node_modules", "dist", "tests", "e2e", "__pycache__") and not n.startswith(".")]
            for name in files:
                if name.endswith((".py", ".ts", ".tsx", ".mjs", ".js", ".sh", ".command")) and not name.startswith("test_") and ".test." not in name:
                    found |= named & set(form.findall((Path(folder) / name).read_text(errors="replace")))
        self.assertEqual(sorted(named - found), [])


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        os.environ["KWIZ_UPDATER_LOG"] = str(self.state / "updater.log")

    def tearDown(self):
        os.environ["KWIZ_UPDATER_LOG"] = TEST_LOG
        self.tmp.cleanup()

    def run_launcher(self, *command: str, bound=3):
        return subprocess.run([sys.executable, str(HERE / "launcher.py"), "--state", str(self.state), "--bound", str(bound), "--",
                               *command], capture_output=True, timeout=60).returncode

    def test_a_server_failing_before_listen_stops_the_restarter_at_the_bound_and_resume_gives_one_start(self):
        fail = [sys.executable, "-c", "import sys; sys.exit(3)"]
        self.assertEqual(self.run_launcher(*fail), 3)
        self.assertEqual(self.run_launcher(*fail), 3)
        self.assertEqual(self.run_launcher(*fail), 0)  # the bound: exit 0, launchd stops restarting
        status = json.loads((self.state / "status.json").read_text())
        self.assertEqual((status["reason"], "offer" in status, bool(status["next_step"])), ("repeating_failure", False, True))
        # The next start is the resume: one start, and it stops again at once.
        self.assertEqual(self.run_launcher(*fail), 0)
        self.assertEqual(json.loads((self.state / "status.json").read_text())["reason"], "repeating_failure")
        text = (self.state / "updater.log").read_text()
        self.assertEqual(text.count("SERVER_FAILED_BEFORE_LISTEN"), 4)
        self.assertIn("SERVICE_RESUMED", text)

    def test_a_different_reason_starts_the_count_again(self):
        self.assertEqual(self.run_launcher(sys.executable, "-c", "import sys; sys.exit(3)"), 3)
        self.assertEqual(self.run_launcher(sys.executable, "-c", "import sys; sys.exit(4)"), 4)
        self.assertEqual(self.run_launcher(sys.executable, "-c", "import sys; sys.exit(3)"), 3)
        self.assertFalse((self.state / "status.json").exists())

    def test_the_marker_refuses_the_server_until_recovery_has_run(self):
        update = "u1"
        (self.state / "update-incomplete").write_text(update)
        copy = self.state / "updates" / update
        copy.mkdir(parents=True)
        # A kept updater copy that recovers by removing the marker.
        (copy / "updater.py").write_text("import pathlib,sys\npathlib.Path(sys.argv[sys.argv.index('--state')+1], 'update-incomplete').unlink()\n")
        (self.state / "launcher-config.json").write_text(json.dumps({"clone": str(self.state), "plist": None}))
        proof = self.state / "server-ran"
        self.assertEqual(self.run_launcher(sys.executable, "-c", f"import pathlib; pathlib.Path({str(proof)!r}).write_text('x')"), 0)
        text = (self.state / "updater.log").read_text()
        self.assertIn("START_REFUSED", text)
        self.assertIn("reason=update_incomplete", text)
        self.assertTrue(proof.exists())
        self.assertLess(text.index("START_REFUSED"), 10**9)

    def test_a_failed_recovery_never_starts_the_server(self):
        (self.state / "update-incomplete").write_text("u1")
        (self.state / "launcher-config.json").write_text("{}")
        proof = self.state / "server-ran"
        self.assertEqual(self.run_launcher(sys.executable, "-c", f"import pathlib; pathlib.Path({str(proof)!r}).write_text('x')"), 0)
        self.assertFalse(proof.exists())
        self.assertEqual(json.loads((self.state / "status.json").read_text())["reason"], "update_incomplete")


class Downloads(Base):
    def test_the_manifest_downloads_are_fetched_and_checked_before_any_change(self):
        import hashlib
        good = hashlib.sha256(b"x" * 100).hexdigest()
        pkg = self.package(downloads=[f"https://mirror.example.com/image|100|{good}"], space_bytes=10)
        self.assertEqual(run_update(pkg, self.config, self.platform, "d1"), "done")
        commands, env = self.platform.install_seen
        self.assertTrue(Path(env["KWIZ_DOWNLOADS"]).is_dir())
        self.assertEqual(len(list(Path(env["KWIZ_DOWNLOADS"]).iterdir())), 1)

    def test_a_wrong_checksum_a_wrong_size_and_a_failed_fetch_refuse_and_change_nothing(self):
        wrong = "0" * 64
        for downloads, expected, setup in (
            ([f"https://mirror.example.com/image|100|{wrong}"], "download_checksum_mismatch", lambda p: None),
            (["https://mirror.example.com/image|99|" + __import__("hashlib").sha256(b"x" * 100).hexdigest()], "download_size_mismatch", lambda p: None),
            ([f"https://mirror.example.com/image|100|{wrong}"], "download_failed", lambda p: setattr(p, "download_error", True)),
        ):
            platform = Fake(self.clone)
            setup(platform)
            with self.assertRaises(Refused) as caught:
                run_update(self.package(downloads=downloads), self.config, platform)
            self.assertEqual(caught.exception.reason, expected)
            self.assertEqual(self.head(), self.first)
            self.assertNotIn("install", platform.calls)
            self.assertFalse((self.state / "update-incomplete").exists())

    def test_a_download_without_a_checksum_is_not_a_package(self):
        pkg = self.package()
        manifest = json.loads((pkg / "manifest.json").read_text())
        manifest["downloads"] = [{"url": "https://mirror.example.com/x", "bytes": 1}]
        (pkg / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaises(Refused) as caught:
            run_update(pkg, self.config, self.platform)
        self.assertEqual(caught.exception.reason, "manifest_download_invalid")


class InstallSteps(Base):
    def test_the_default_install_is_the_documented_steps_with_every_locked_module(self):
        (self.clone / "apps" / "alpha").mkdir(parents=True)
        (self.clone / "apps" / "alpha" / "uv.lock").write_text("")
        (self.clone / "apps" / "beta").mkdir()
        commands = updater.default_install_commands(self.clone)
        self.assertEqual(commands[:2], (("pnpm", "install", "--frozen-lockfile"), ("pnpm", "build")))
        self.assertEqual(commands[2:], (("uv", "sync", "--locked", "--project", str(self.clone / "apps" / "alpha")),))
        self.assertIsNone(Config(clone=self.clone, state=self.state).install_commands)

    def test_the_update_runs_the_default_steps_after_checkout(self):
        self.assertEqual(run_update(self.package(), self.config, self.platform), "done")
        self.assertEqual(self.platform.install_seen[0][:2], (("pnpm", "install", "--frozen-lockfile"), ("pnpm", "build")))

    def test_a_stale_git_lock_is_cleared_and_a_fresh_one_is_left(self):
        lock = self.clone / ".git" / "index.lock"
        lock.write_text("")
        self.assertFalse(updater.Git(self.clone).clear_stale_lock())
        os.utime(lock, (time.time() - 120, time.time() - 120))
        self.assertTrue(updater.Git(self.clone).clear_stale_lock())
        self.assertFalse(lock.exists())

    def test_the_release_the_launcher_passes_is_written_and_goes_back_on_rollback(self):
        updater.write_release(self.config, "a" * 40, "b" * 64)
        self.platform.check_ok = False
        self.assertEqual(run_update(self.package(), self.config, self.platform, "r1"), "rolled_back")
        self.assertEqual(json.loads((self.state / "release.json").read_text()), {"commit": "a" * 40, "manifest_digest": "b" * 64})
        self.platform.check_ok = True
        self.assertEqual(run_update(self.package(), self.config, self.platform, "r2"), "done")
        self.assertEqual(json.loads((self.state / "release.json").read_text())["commit"], self.second)

    def test_quiescing_stops_on_a_pause_that_fails_and_on_an_unreadable_client_count(self):
        class NoPause(Fake):
            def pause_work(self): raise updater.StepFailed("pause_failed")
        platform = NoPause(self.clone)
        self.assertEqual(run_update(self.package(), self.config, platform, "p1"), "abandoned")
        self.assertEqual(self.head(), self.first)

        class Unknown(Fake):
            def client_count(self): raise updater.StepFailed("clients_unknown")
        self.assertEqual(run_update(self.package(), self.config, Unknown(self.clone), "p2"), "abandoned")
        self.assertNotIn("pause", Unknown(self.clone).calls)

    def test_a_resume_that_fails_after_the_data_is_back_does_not_undo_the_rollback(self):
        class NoResume(Fake):
            def resume_work(self):
                if self.calls.count("resume") >= 0 and self.in_rollback:
                    raise updater.StepFailed("resume_failed")
        platform = NoResume(self.clone)
        platform.in_rollback = False
        platform.check_ok = False
        original = platform.post_check
        def check(snapshot):
            platform.in_rollback = True
            return original(snapshot)
        platform.post_check = check
        self.assertEqual(run_update(self.package(), self.config, platform, "z1"), "rolled_back")

    def test_a_key_error_in_rollback_still_ends_rollback_failed(self):
        platform = self.platform
        platform.check_ok = False
        def broken():
            raise KeyError("schemas")
        platform.store_state = broken
        self.assertEqual(run_update(self.package(), self.config, platform, "k1"), "rollback_failed")

    def test_a_hung_install_or_command_fails_its_step(self):
        config = Config(clone=self.clone, state=self.state, install_timeout_seconds=0.5, command_timeout_seconds=0.5)
        mac = updater.MacPlatform(config)
        mac.commands = {"snapshot": [sys.executable, "-c", "import time; time.sleep(30)"]}
        with self.assertRaises(updater.StepFailed) as caught:
            mac.run_install(((sys.executable, "-c", "import time; time.sleep(30)"),), self.clone)
        self.assertEqual(caught.exception.reason, "install_timeout")
        with self.assertRaises(updater.StepFailed) as caught:
            mac.snapshot()
        self.assertEqual(caught.exception.reason, "snapshot_timeout")

    def test_an_unreadable_store_state_ends_rollback_failed_and_not_in_a_traceback(self):
        platform = self.platform
        platform.check_ok = False
        def broken():
            raise ValueError("not json")
        platform.store_state = broken
        self.assertEqual(run_update(self.package(), self.config, platform, "s1"), "rollback_failed")


class Tooled(Fake):
    """The machine of `Fake` with the real search for node, pnpm and uv, and the real start of them."""

    def __init__(self, config):
        super().__init__(config.clone)
        self.mac = updater.MacPlatform(config)

    def missing_tools(self): return self.mac.missing_tools()
    def check_tools(self, *package): self.mac.check_tools(*package)

    def run_install(self, commands, cwd, env=None):
        super().run_install(commands, cwd, env)
        self.mac.run_install(commands, cwd, env)


class BuildTools(Base):
    """The installed Update builds with the programs its installation has, though neither its own PATH nor a usual place has them."""

    def setUp(self):
        super().setUp()
        self.root = Path(os.path.realpath(self.tmp.name))
        self.seen = self.root / "seen"
        self.private = self.tools("KWIZ Releases/one/tools/bin")
        self.plist = self.root / "agent.plist"
        self.agent(f"{self.private}:/usr/bin:/bin")
        self.config = Config(clone=self.clone, state=self.state, plist=self.plist, client_poll_seconds=0.01)
        (self.state / "launcher-installed").write_text("x")
        self.platform = Tooled(self.config)
        for patch in (mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin", "HOME": str(self.root / "home"), "SEEN": str(self.seen)}),
                      mock.patch.object(updater, "USUAL_TOOL_FOLDERS", (), create=True),
                      mock.patch.object(updater, "_ordinary", return_value=False)):   # `setup.json` is here for the tools only
            patch.start()
            self.addCleanup(patch.stop)

    def tools(self, folder, names=("node", "pnpm", "uv"), refuses=""):
        """Stand-ins that write down who was called with what, and by which Node. `refuses` is a word of the arguments they fail on."""
        path = self.root / folder
        path.mkdir(parents=True)
        for name in names:
            (path / name).write_text(f"""#!/bin/sh
[ "$1" = --version ] && ! [ -f package.json ] && exit 0      # only whether it starts
printf '%s %s node=%s\\n' "$0" "$*" "$(readlink "$(command -v node)")" >> "$SEEN"
case " $* " in *" {refuses or 'nothing-at-all'} "*) echo "the tool's own words"; exit 1;; esac
case " $* " in *" --engine-strict "*) ! grep -q "^# too-old" "$(command -v node)" || exit 1;; esac
[ "$1 $2" != "python list" ] || [ "$3" = ">=99" ] || echo cpython
[ "$1" != --version ] || ! [ -f package.json ] || ! grep -q refused package.json || exit 1
""")
            (path / name).chmod(0o755)
        return path

    def agent(self, path, node="/usr/bin/true"):
        import plistlib
        self.plist.write_bytes(plistlib.dumps({"Label": "com.example.t", "EnvironmentVariables": {"PATH": path},
                                               "ProgramArguments": ["/usr/bin/python3", "launcher.py", "--state", "s", "--", str(node), "main.ts"]}))

    def next(self, python="", **package):
        """A new version with its tools' settings and one locked module."""
        (self.clone / "package.json").write_text(json.dumps({"name": "x", "dependencies": {"y": "1"}, "scripts": {"prepare": "exit 9"}, **package}))
        module = self.clone / "apps" / "alpha"
        module.mkdir(parents=True)
        (module / "pyproject.toml").write_text(f'[project]\nrequires-python = "{python}"\n' if python else "[project]\n")
        (module / "uv.lock").write_text("version = 1\n")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "next")
        commit = git(self.clone, "rev-parse", "HEAD")
        git(self.clone, "reset", "-q", "--hard", self.first)
        out = self.root / "next"
        return build_package.build(self.clone, commit, self.first, out, schemas_before={"history": "s1"}, schemas_after={"history": "s1"})

    def used(self):
        return self.seen.read_text().splitlines() if self.seen.exists() else []

    def refused(self, package):
        before = {path: path.read_bytes() for path in (self.clone / ".git").rglob("*") if path.is_file()}
        with self.assertRaises(Refused) as caught:
            run_update(package, self.config, self.platform)
        self.assertEqual({path: path.read_bytes() for path in (self.clone / ".git").rglob("*") if path.is_file()}, before)
        self.assertFalse((self.state / "updates").exists())
        self.assertEqual(self.platform.calls, [])             # nothing was paused, stopped, copied or installed
        return caught.exception.reason, caught.exception.detail, updater.plain(caught.exception.reason, caught.exception.detail)

    def test_the_private_tools_of_the_installation_build_the_next_version(self):
        self.assertEqual(run_update(self.next(), self.config, self.platform), "done")
        built = [line for line in self.used() if "frozen-lockfile" in line or " build " in line or " sync " in line]
        self.assertEqual([line.split(" node=")[0].replace(str(self.private), "") for line in built],
                         ["/pnpm install --frozen-lockfile", "/pnpm build", f"/uv sync --locked --project {self.clone}/apps/alpha"])
        self.assertEqual({line.split(" node=")[1] for line in built}, {str(self.private / "node")})

    def recorded(self, **tools):
        (self.state / "setup.json").write_text(json.dumps({"tools": {name: str(place / name) for name, place in tools.items()}}))

    def test_another_set_on_the_mac_is_not_taken_for_the_recorded_one_and_serves_where_that_is_gone(self):
        others = self.tools("homebrew")
        self.recorded(node=self.private, pnpm=self.private, uv=self.private)
        self.agent("/usr/bin:/bin", others / "node")
        with mock.patch.dict(os.environ, {"PATH": f"{others}:/usr/bin:/bin"}):
            self.assertEqual(run_update(self.next(), self.config, self.platform), "done")
            self.assertFalse([line for line in self.used() if line.startswith(str(others))])
            shutil.rmtree(self.private)
            self.assertEqual(updater.find_tools(self.config), {name: str(others / name) for name in updater.TOOLS})

    def test_a_missing_tool_is_named_before_anything_stops(self):
        (self.private / "pnpm").unlink()
        reason, detail, text = self.refused(self.next())
        self.assertEqual((reason, detail, self.platform.dialogs), ("tool_missing", "pnpm", []))
        self.assertIn("Not found: pnpm.", text)
        self.assertNotIn("network", text)

    def test_the_tools_judge_what_the_next_version_asks_of_them_before_anything_stops(self):
        reason, detail, text = self.refused(self.next(packageManager="pnpm@99.0.0-refused"))
        self.assertEqual((reason, detail), ("tool_download", "pnpm@99.0.0-refused"))
        self.assertIn("pnpm@99.0.0-refused", text)

    def test_a_node_or_uv_that_the_next_version_cannot_use_is_named_before_anything_stops(self):
        package = self.next(packageManager="pnpm@11.10.0", engines={"node": ">=30"})
        for word, name in (("--engine-strict", "Node"), ("export", "uv")):
            with self.subTest(name):
                self.agent(f"{self.tools('refuses ' + name, refuses=word)}:/usr/bin:/bin")
                self.platform = Tooled(self.config)
                reason, detail, text = self.refused(package)
                self.assertEqual((reason, detail), ("tool_unsuitable", name))
                self.assertIn(f"another {name} than", text)

    def test_a_build_without_private_tools_runs_by_the_apps_own_node(self):
        own, default, pnpm = self.tools("own node"), self.tools("homebrew", names=("node", "uv")), self.tools("pnpm only", names=("pnpm",))
        self.recorded(pnpm=pnpm, uv=default)
        self.agent(f"{default}:/usr/bin:/bin", own / "node")
        with mock.patch.dict(os.environ, {"PATH": f"{default}:/usr/bin:/bin"}):
            self.assertEqual(run_update(self.next(engines={"node": ">=24"}), self.config, self.platform), "done")
        self.assertEqual({line.rsplit(" node=", 1)[1] for line in self.used()}, {str(own / "node")})
        self.assertFalse([line for line in self.used() if line.startswith(str(own))])          # the pnpm and uv beside that Node are others
        self.assertEqual(sum("--engine-strict" in line for line in self.used()), 1)

    def test_the_apps_own_node_that_is_gone_is_named_with_its_path_though_another_would_build(self):
        gone = self.root / "versions/node/v1/bin/node"
        self.recorded(node=self.private, pnpm=self.private, uv=self.private)
        self.agent(f"{self.private}:/usr/bin:/bin", gone)
        with self.assertLogs(updater.logger) as log:
            reason, detail, text = self.refused(self.next(engines={"node": ">=24"}))
        self.assertEqual(reason, "tool_missing")
        self.assertIn(f"Not found: the app's own node, {gone}.", text)
        self.assertNotIn(str(gone), "".join(log.output))
        self.assertIn("reason=tool_missing tool=node", "".join(log.output))
        self.assertEqual(self.used(), [])

    def test_the_apps_own_node_builds_a_version_that_the_recorded_one_does_not_suit(self):
        own = self.tools("own node", names=("node",))
        with (self.private / "node").open("a") as node:
            node.write("# too-old\n")
        self.recorded(node=self.private, pnpm=self.private, uv=self.private)
        self.agent("/usr/bin:/bin", own / "node")
        self.assertEqual(run_update(self.next(engines={"node": ">=30"}), self.config, self.platform), "done")
        built = [line for line in self.used() if "frozen-lockfile" in line or " build " in line or " sync " in line]
        self.assertEqual((len(built), {line.rsplit(" node=", 1)[1] for line in built}), (3, {str(own / "node")}))

    def test_a_tool_that_cannot_start_gives_way_to_the_next_one(self):
        others = self.tools("homebrew")
        self.recorded(node=self.private, pnpm=self.private, uv=self.private)
        self.agent("/usr/bin:/bin", others / "node")
        (self.private / "uv").write_bytes(b"\xcf\xfa\xed\xfe damaged")
        (self.private / "pnpm").write_text("#!/bin/sh\nexit 1\n")                             # its own files are gone
        with mock.patch.dict(os.environ, {"PATH": f"{others}:/usr/bin:/bin"}):
            self.assertEqual(run_update(self.next(), self.config, self.platform), "done")
        built = [line.split(" ")[0] for line in self.used() if "frozen-lockfile" in line or " sync " in line]
        self.assertEqual(built, [str(others / "pnpm"), str(others / "uv")])

    def test_a_tool_that_cannot_start_and_has_no_other_is_named_with_its_path(self):
        package = self.next(engines={"node": ">=24"})
        for name in updater.TOOLS + ("the app's own node",):
            with self.subTest(name):
                folder = self.tools("damaged " + name)
                broken = folder / name.split(" ")[-1]
                broken.write_bytes(b"\xcf\xfa\xed\xfe damaged")
                self.agent(f"{folder if name in updater.TOOLS else self.private}:/usr/bin:/bin", broken if " " in name else "/usr/bin/true")
                self.platform = Tooled(self.config)
                with self.assertLogs(updater.logger) as log:
                    reason, detail, text = self.refused(package)
                self.assertEqual((reason, detail), ("tool_broken", str(broken)))
                self.assertIn(f"{broken} did not start", text)
                self.assertNotIn("network", text)
                self.assertNotIn("needs another", text)
                self.assertNotIn(str(broken), "".join(log.output))
                self.assertIn(f"reason=OSError tool={broken.name}", "".join(log.output))

    def test_a_pnpm_that_has_to_be_fetched_first_is_not_called_damaged_without_a_network(self):
        # Corepack's: where nothing names a version it asks the registry for one, before it is a pnpm at all.
        package = self.next()
        (self.private / "pnpm").write_text("#!/bin/sh\necho 'Error: Error when performing the request to https://registry.npmjs.org/pnpm/latest' >&2\n"
                                           "echo '    [cause]: Error: getaddrinfo ENOTFOUND registry.npmjs.org' >&2\nexit 1\n")
        reason, detail, text = self.refused(package)
        self.assertEqual((reason, detail), ("tool_download", str(self.private / "pnpm")))
        self.assertIn("Check the network", text)
        self.assertNotIn("damaged", text)

    def test_a_python_that_the_uv_does_not_know_is_told_before_anything_stops(self):
        self.assertEqual(self.refused(self.next(python=">=99"))[:2], ("tool_unsuitable", "uv"))
        shutil.rmtree(self.clone / "apps", ignore_errors=True)
        self.assertEqual(run_update(self.next(python=">=3.14,<3.15"), self.config, self.platform), "done")

    def test_the_window_says_what_it_does_before_the_first_tool_runs(self):
        said = []
        with mock.patch.object(updater, "say", side_effect=lambda text: said.append((text, len(self.used())))):
            self.assertEqual(run_update(self.next(), self.config, self.platform), "done")
        self.assertEqual(said[0][1], 0)
        self.assertIn("Checking that this Mac can build the new version", said[0][0])

    def test_the_node_of_the_app_is_judged_beside_the_one_that_builds(self):
        own = self.tools("own node", names=("node",))
        self.recorded(node=self.private, pnpm=self.private, uv=self.private)
        self.agent("/usr/bin:/bin", own / "node")
        self.assertEqual(run_update(self.next(engines={"node": ">=24"}), self.config, self.platform), "done")
        self.assertEqual([line.rsplit(" node=", 1)[1] for line in self.used() if "--engine-strict" in line], [str(self.private / "node"), str(own / "node")])


class PlistFidelity(unittest.TestCase):
    """The trial and the label come from the plist the agent is loaded with, not from this process."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        (self.tmp / "app").mkdir()
        (self.tmp / "app" / "server.py").write_text(
            "import os, sys, socket, signal, time\n"
            "assert os.environ['MARK'] == 'plist' and 'HOME' not in os.environ\n"
            "s = socket.socket(); s.bind(('127.0.0.1', int(os.environ['PORT']))); s.listen()\n"
            "signal.signal(signal.SIGTERM, lambda *a: sys.exit(0)); time.sleep(60)\n")
        sock = __import__("socket").socket(); sock.bind(("127.0.0.1", 0)); self.port = sock.getsockname()[1]; sock.close()
        self.plist = self.tmp / "agent.plist"
        import plistlib
        self.plist.write_bytes(plistlib.dumps({"Label": "org.example.temp-label", "WorkingDirectory": str(self.tmp / "app"),
                                               "EnvironmentVariables": {"MARK": "plist", "PORT": str(self.port), "KWIZ_UPDATER_LOG": TEST_LOG},
                                               "ProgramArguments": [sys.executable, "server.py"]}))
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.platform = updater.MacPlatform(Config(clone=self.tmp, state=self.state, plist=self.plist))

    def test_the_trial_runs_in_the_plists_directory_and_environment_with_relative_paths(self):
        self.assertTrue(self.platform.launcher_trial(HERE / "launcher.py", [sys.executable, "server.py"]))

    def test_the_label_is_read_from_the_plist_unless_overridden(self):
        self.assertEqual(self.platform._label(), "org.example.temp-label")
        self.platform.config.label = "org.example.other"
        self.assertEqual(self.platform._label(), "org.example.other")


def identity(path: Path):
    """What the protected profile records of a directory: device, inode and birth time."""
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, getattr(stat, "st_birthtime", 0))


class Running(Fake):
    """A platform whose install steps really run."""

    def run_install(self, commands, cwd, env=None):
        for command in commands:
            if subprocess.run(list(command), cwd=cwd, check=False).returncode != 0:
                raise updater.StepFailed("install_failed")


class BoundDirectory(Base):
    """D6: the protected profile binds the Web root by directory identity; the build recreates it."""

    def setUp(self):
        super().setUp()
        self.platform = Running(self.clone)

    def build_config(self):
        dist = self.clone / "apps" / "web" / "dist"
        dist.mkdir(parents=True)
        (dist / "index.html").write_text("old build")
        recreate = ("import pathlib, shutil; d = pathlib.Path('apps/web/dist'); shutil.rmtree(d, ignore_errors=True); "
                    "d.mkdir(parents=True); (d / 'index.html').write_text('new build')")
        self.config.install_commands = ((sys.executable, "-c", recreate),)
        return dist

    def test_a_rebuilt_web_root_stays_the_same_directory_with_the_new_entries(self):
        dist = self.build_config()
        before = identity(dist)
        self.assertEqual(run_update(self.package(), self.config, self.platform, "b1"), "done")
        after = self.clone / "apps" / "web" / "dist"
        self.assertEqual(identity(after), before)
        self.assertEqual((after / "index.html").read_text(), "new build")

    def test_a_rollback_gives_back_the_old_entries_in_the_same_directory(self):
        dist = self.build_config()
        before = identity(dist)
        self.platform.check_ok = False
        self.assertEqual(run_update(self.package(), self.config, self.platform, "b2"), "rolled_back")
        after = self.clone / "apps" / "web" / "dist"
        self.assertEqual(identity(after), before)
        self.assertEqual((after / "index.html").read_text(), "old build")

    def test_a_build_that_fails_gives_the_recorded_directory_back_by_rename(self):
        dist = self.build_config()
        before = identity(dist)
        self.config.install_commands = ((sys.executable, "-c", "import sys; sys.exit(1)"),)
        self.assertEqual(run_update(self.package(), self.config, self.platform, "b3"), "rolled_back")
        after = self.clone / "apps" / "web" / "dist"
        self.assertEqual(identity(after), before)
        self.assertEqual((after / "index.html").read_text(), "old build")


    def test_a_rollback_that_fails_half_way_keeps_the_start_blocked_until_a_recovery_finishes_it(self):
        dist = self.build_config()
        before = identity(dist)
        self.platform.check_ok = False
        real = os.replace
        marker = self.state / "update-incomplete"

        def failing(source, destination):
            keep = list((self.state / "previous-env").glob("*/apps/web/dist.keep.json"))
            if keep and json.loads(keep[0].read_text())["phase"] == "refilling" and Path(source).parent.name == "dist.old":
                raise OSError("injected rename failure")
            return real(source, destination)
        os.replace = failing
        try:
            self.assertEqual(run_update(self.package(), self.config, self.platform, "r1"), "rollback_failed")
        finally:
            os.replace = real
        self.assertTrue(marker.exists())                       # the start stays blocked: the folder is only part filled
        status = updater.status(self.config)
        self.assertTrue(status["incomplete"] and status["next_step"])
        self.assertEqual(updater.recover(self.config, self.platform), "rolled_back")
        self.assertFalse(marker.exists())
        after = self.clone / "apps" / "web" / "dist"
        self.assertEqual(identity(after), before)
        self.assertEqual({p.name: p.read_text() for p in after.iterdir()}, {"index.html": "old build"})

    def failed_rollback(self, update_id):
        """A rollback that fails mid-refill (an injected rename error); returns a context to keep the error in force."""
        dist = self.build_config()
        self.platform.check_ok = False
        real = os.replace

        def failing(source, destination):
            keep = list((self.state / "previous-env").glob("*/apps/web/dist.keep.json"))
            if keep and json.loads(keep[0].read_text())["phase"] == "refilling" and Path(source).parent.name == "dist.old":
                raise OSError("injected rename failure")
            return real(source, destination)
        os.replace = failing
        self.addCleanup(lambda: setattr(os, "replace", real))
        self.assertEqual(run_update(self.package(), self.config, self.platform, update_id), "rollback_failed")
        return real

    def test_an_update_is_refused_while_the_earlier_one_is_unsettled(self):
        import contextlib, io
        from unittest import mock
        self.failed_rollback("q1")
        package = self.package()
        out = io.StringIO()
        with mock.patch.object(updater.MacPlatform, "notify"), contextlib.redirect_stdout(out):
            code = updater.main(["update", "--clone", str(self.clone), "--state", str(self.state), "--package", str(package), "--no-reload"])
        self.assertEqual(code, 5)
        self.assertIn("(update_incomplete)", out.getvalue())
        self.assertIn("next_step", out.getvalue())
        self.assertEqual(self.head(), self.first)            # nothing was fetched or checked out

    def test_the_restore_command_exits_non_zero_while_the_folder_is_not_restored(self):
        import contextlib, io
        self.failed_rollback("q2")
        with contextlib.redirect_stdout(io.StringIO()):
            code = updater.main(["restore", "--clone", str(self.clone), "--state", str(self.state), "--no-reload"])
        self.assertEqual(code, 1)

    def test_entries_the_old_build_did_not_have_are_quarantined_not_ignored(self):
        probe = BoundDirectoryKills()
        for n in range(1, 40):
            config, live = probe.scene_for(self)
            updater.keep_bound_directories(config, "u")
            with KillCounter(n):
                updater.restore_environment(config, "u")
            keep = json.loads((updater.previous_env_dir(config, "u") / "apps" / "web" / "dist.keep.json").read_text())
            if keep["phase"] == "refilling":                 # a restore killed half-way through the refill
                break
        else:
            self.fail("no kill point inside the refill")
        (live / ".DS_Store").write_text("finder")            # written by the Finder meanwhile
        (live / "leftover").mkdir()
        (live / "leftover" / "x.js").write_text("new leftover")
        updater.restore_environment(config, "u")
        self.assertEqual({p.name: p.read_text() for p in live.iterdir()}, probe.OLD)
        quarantine = updater.previous_env_dir(config, "u") / "apps" / "web" / "dist.quarantine"
        runs = sorted(quarantine.iterdir())
        self.assertEqual(len(runs), 1)
        self.assertTrue((runs[0] / ".DS_Store").exists() and (runs[0] / "leftover" / "x.js").exists())
        # A repeated restore with the same extra names meets no earlier quarantine: its own folder, nothing overwritten.
        keep = updater.previous_env_dir(config, "u") / "apps" / "web" / "dist.keep.json"
        state = json.loads(keep.read_text())
        state["phase"] = "refilling"
        keep.write_text(json.dumps(state))
        (live / ".DS_Store").write_text("finder again")
        (live / "leftover").mkdir()
        (live / "leftover" / "x.js").write_text("second leftover")
        updater.restore_environment(config, "u")
        runs = sorted(quarantine.iterdir())
        self.assertEqual(len(runs), 2)
        self.assertEqual((runs[0] / ".DS_Store").read_text() + "|" + (runs[1] / ".DS_Store").read_text(), "finder|finder again"
                         if (runs[0] / ".DS_Store").read_text() == "finder" else "finder again|finder")

    def test_a_stash_on_another_device_is_refused_before_anything_moves(self):
        dist = self.build_config()
        real = os.stat

        def other_device(path, *args, **keywords):
            result = real(path, *args, **keywords)
            if Path(path) == self.state:
                values = list(result)
                values[2] = result.st_dev + 1
                return os.stat_result(values)
            return result
        os.stat = other_device
        try:
            with self.assertRaises(Refused) as caught:
                run_update(self.package(), self.config, self.platform, "d1")
        finally:
            os.stat = real
        self.assertEqual(caught.exception.reason, "stash_on_another_device")
        self.assertEqual((dist / "index.html").read_text(), "old build")
        self.assertEqual(self.head(), self.first)


class KillCounter:
    """Ends the run at the n-th rename or tree removal (the file operations of the bound-directory steps), as a kill would."""

    class Killed(BaseException):
        pass

    def __init__(self, after):
        self.after, self.count = after, 0

    def __enter__(self):
        self.replace, self.rmtree = os.replace, shutil.rmtree

        def tick(real):
            def wrapped(*arguments, **keywords):
                self.count += 1
                if self.after is not None and self.count > self.after:
                    raise KillCounter.Killed()
                return real(*arguments, **keywords)
            return wrapped
        os.replace, shutil.rmtree = tick(self.replace), tick(self.rmtree)
        return self

    def __exit__(self, *exc):
        os.replace, shutil.rmtree = self.replace, self.rmtree
        return exc[0] is not None and issubclass(exc[0], KillCounter.Killed)


class BoundDirectoryKills(unittest.TestCase):
    """The old server must be accepted after a kill at every step of the keep and of the rollback, and after a repeated recovery."""

    OLD = {"index.html": "old", "a.js": "old a", "b.css": "old b"}

    def scene(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        config = Config(clone=root / "clone", state=root / "state")
        config.kept_paths = ("apps/web/dist",)
        live = config.clone / "apps" / "web" / "dist"
        live.mkdir(parents=True)
        for name, text in self.OLD.items():
            (live / name).write_text(text)
        self.recorded = identity(live)
        updater.stash_environment(config, "u")
        live.mkdir(parents=True)                        # the build recreates it
        for name in ("index.html", "n.js", "m.css"):
            (live / name).write_text("new " + name)
        return config, live

    def scene_for(self, case):
        """The same scene for another test case's clean-up."""
        self.addCleanup = case.addCleanup
        return self.scene()

    def settled(self, live, config):
        self.assertEqual(identity(live), self.recorded)
        self.assertEqual({p.name: p.read_text() for p in live.iterdir()}, self.OLD)

    def operations(self, step):
        config, live = self.scene()
        with KillCounter(None) as counter:
            step(config)
        return counter.count

    def test_a_kill_at_every_step_of_the_keep_then_a_recovery_gives_the_old_build_in_the_old_directory(self):
        total = self.operations(lambda config: updater.keep_bound_directories(config, "u"))
        self.assertGreater(total, 4)
        for n in range(total + 1):
            config, live = self.scene()
            with KillCounter(n):
                updater.keep_bound_directories(config, "u")
            updater.restore_environment(config, "u")
            self.settled(live, config)

    def test_a_restart_that_numbers_the_disks_anew_does_not_stop_the_way_back(self):
        """The Mac lost power inside the keep, and macOS gave the disk another number at the next start."""
        for n in range(self.operations(lambda config: updater.keep_bound_directories(config, "u")) + 1):
            config, live = self.scene()
            with KillCounter(n):
                updater.keep_bound_directories(config, "u")
            with disks_numbered_anew():
                updater.restore_environment(config, "u")
            self.settled(live, config)

    def test_the_note_of_an_earlier_updater_with_the_number_of_the_disk_is_read(self):
        here = os.stat(tempfile.gettempdir()).st_dev
        for number in (here, here + 1):
            config, live = self.scene()
            updater.keep_bound_directories(config, "u")
            path = updater._keep_state(updater.previous_env_dir(config, "u"), "apps/web/dist")
            note = json.loads(path.read_text())
            path.write_text(json.dumps({**note, "id": [number, *note["id"]]}))
            updater.restore_environment(config, "u")
            self.settled(live, config)

    def test_a_kill_at_every_step_of_the_rollback_then_repeated_recoveries_converge_to_the_old_build(self):
        def keep_and_restore(config):
            updater.keep_bound_directories(config, "u")
            updater.restore_environment(config, "u")
        total = self.operations(keep_and_restore)
        for n in range(total + 1):
            for second in (None, 0, 2, 5):                  # a second recovery that is itself killed, then a third that is not
                config, live = self.scene()
                with KillCounter(None):
                    updater.keep_bound_directories(config, "u")
                with KillCounter(n):
                    updater.restore_environment(config, "u")
                if second is not None:
                    with KillCounter(second):
                        updater.restore_environment(config, "u")
                updater.restore_environment(config, "u")
                self.settled(live, config)

    def lose(self, config, live, keep_phase_at=None, remove="one"):
        """Entries of the old build lost wherever they are now (moved by hand, deleted): all of them, or one."""
        target = updater.previous_env_dir(config, "u")
        places = [target / "apps" / "web" / "dist.old", target / "apps" / "web" / "dist", live]
        victims = [p for place in places if place.is_dir() for p in sorted(place.iterdir()) if p.is_file() and p.read_text() == self.OLD.get(p.name)]
        if not victims:
            return False
        for victim in (victims if remove == "all" else victims[:1]):
            victim.unlink()
        return True

    def test_an_old_build_that_is_empty_or_partial_is_never_accepted_as_restored(self):
        total = self.operations(lambda config: updater.keep_bound_directories(config, "u"))
        for remove in ("one", "all"):
            for n in range(total + 1):                       # every phase the keep can stop in, "aside" included
                config, live = self.scene()
                with KillCounter(n):
                    updater.keep_bound_directories(config, "u")
                if not updater.unfinished_keep(config, "u") or not self.lose(config, live, remove=remove):
                    continue                                  # no keep was recorded yet: the plain rename restore applies
                with self.assertRaises(updater.StepFailed):
                    updater.restore_environment(config, "u")
                self.assertEqual(updater.unfinished_keep(config, "u"), ["apps/web/dist"])   # the start stays blocked
                with self.assertRaises(updater.StepFailed):  # and a repeated restore does not talk itself into restored
                    updater.restore_environment(config, "u")

    def test_a_completed_keep_whose_old_build_is_lost_is_not_restored_by_a_rollback(self):
        config, live = self.scene()
        updater.keep_bound_directories(config, "u")
        self.assertTrue(self.lose(config, live, remove="all"))
        with self.assertRaises(updater.StepFailed) as caught:
            updater.restore_environment(config, "u")
        self.assertEqual(caught.exception.reason, "bound_directory_incomplete")

    def test_the_restore_command_runs_the_recovery_and_prints_the_status(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        (root / "state").mkdir()
        self.assertEqual(updater.main(["restore", "--clone", str(root), "--state", str(root / "state")]), 0)

    def test_a_completed_keep_holds_the_new_build_in_the_old_directory(self):
        config, live = self.scene()
        updater.keep_bound_directories(config, "u")
        self.assertEqual(identity(live), self.recorded)
        self.assertEqual(sorted(p.name for p in live.iterdir()), ["index.html", "m.css", "n.js"])


class Unwatched(Base):
    """`update --auto`: the button of the page has asked for it, and nobody sits before this run (SPEC-360)."""

    def test_it_waits_for_no_page_and_looks_once_more_before_it_closes_the_app(self):
        self.platform.clients, seen = [3], []

        def last_look():
            seen.append(list(self.platform.calls))
            return begun
        for begun, end in (("graph_running", "abandoned"), (None, "done")):
            self.platform.calls = []
            self.assertEqual(run_update(self.package(), self.config, self.platform, f"u-{end}", last_look), end)
            self.assertEqual((seen.pop(), "notify" in self.platform.calls, self.platform.paused), (["pause"], False, False))       # nothing can begin after it
            self.assertEqual("bootout" in self.platform.calls, end == "done")
            self.assertFalse((self.state / updater.MARKER).exists())
        journal = json.loads((self.state / "updates/u-abandoned/journal.json").read_text())
        self.assertEqual((journal["history"][-1][1:], self.head()), (["abandoned", "graph_running"], self.second))

    def test_no_window_and_no_notice(self):
        """Each case that a window decides is a refusal with its code, before anything has changed."""
        plist = Path(self.tmp.name) / "agent.plist"
        plist.write_text("<plist/>")
        platform = updater.QuietPlatform(Config(clone=self.clone, state=self.state, plist=plist))
        shown = []
        with mock.patch.object(updater.MacPlatform, "_osascript", lambda *given: shown.append(given)), mock.patch.object(updater.subprocess, "run", lambda *given, **more: shown.append(given)):
            self.assertTrue(platform.confirm(updater.PLAN, "text"))
            self.assertFalse(platform.accept_losses("Lost files", "text") or platform.confirm("Rollback", "text"))
            platform.notify("Update refused", "text")
            platform.open_folder(self.state)
            with self.assertRaises(Refused) as caught:          # the one-time step of an installation without a launcher
                updater.confirm_launcher(platform.config, platform)
        self.assertEqual((caught.exception.reason, shown), ("launch_change_declined", []))

    def test_the_build_asks_nothing(self):
        """pnpm has no Terminal to ask in, and then ends in place of renewing its folder, unless it is told that nobody is there."""
        platform = updater.QuietPlatform(self.config)
        platform.run_install((("/bin/sh", "-c", 'echo "$CI $KWIZ_DOWNLOADS" > said'),), self.clone, {"KWIZ_DOWNLOADS": "there"})
        self.assertEqual((self.clone / "said").read_text(), "1 there\n")


class LauncherStepAfterTheGate(Base):
    """F7: the one-time launcher step never restarts the app before the tab gate."""

    def test_the_step_runs_after_the_tabs_are_closed_and_does_not_load_the_agent(self):
        plist = Path(self.tmp.name) / "agent.plist"
        plist.write_text(PLIST)
        self.config.plist = plist
        self.platform.clients = [1, 0]
        self.assertEqual(run_update(self.package(), self.config, self.platform, "f1"), "done")
        calls = self.platform.calls
        self.assertLess(calls.index("pause"), calls.index("trial"))
        # Between the trial and the update's own start the agent is never loaded.
        self.assertEqual(calls[calls.index("trial"):].count("bootstrap"), 1)

    def test_a_trial_that_fails_ends_the_update_and_gives_the_old_agent_back(self):
        plist = Path(self.tmp.name) / "agent.plist"
        plist.write_text(PLIST)
        self.config.plist = plist
        self.platform.trial = False
        self.assertEqual(run_update(self.package(), self.config, self.platform, "f2"), "abandoned")
        self.assertEqual(plist.read_text(), PLIST)
        self.assertEqual(self.head(), self.first)


class AgentEnvironment(unittest.TestCase):
    """D5: a maintenance run starts from the plist's whole environment, so a bound root can never be missing."""

    def test_the_run_has_every_plist_variable_but_the_server_modes_and_the_profile_roots(self):
        import plistlib
        tmp = Path(tempfile.mkdtemp())
        state = tmp / "state"
        state.mkdir()
        plist = tmp / "agent.plist"
        plist.write_bytes(plistlib.dumps({"EnvironmentVariables": {"WEB_DIR": "/web/root", "KWIZ_CONVERSION": "text", "PORT": "1", "OTHER": "x"}}))
        profile = tmp / "profile.json"
        profile.write_text(json.dumps({"data": "/d", "blob": "/b", "graph": "/g", "backups": ["/c"]}))
        (state / "ops.json").write_text(json.dumps({"clone": str(tmp), "profile": str(profile), "python": sys.executable}))
        (state / "agent.json").write_text(json.dumps({"plist": str(plist)}))
        import ops
        env = ops.Ops(state).env()
        self.assertEqual((env["WEB_DIR"], env["OTHER"], env["DATA_DIR"], env["PIPELINE_DISABLED"]), ("/web/root", "x", "/d", "true"))
        self.assertTrue("KWIZ_CONVERSION" not in env and "PORT" not in env)


class OneAtATime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        os.environ["KWIZ_UPDATER_LOG"] = str(self.state / "updater.log")

    def tearDown(self):
        os.environ["KWIZ_UPDATER_LOG"] = TEST_LOG
        self.tmp.cleanup()

    def test_a_second_run_cannot_take_the_lock_and_the_lock_goes_with_its_process(self):
        first, second = updater.UpdaterLock(self.state), updater.UpdaterLock(self.state)
        self.assertTrue(first.acquire("update"))
        self.assertFalse(second.acquire("recover"))
        self.assertEqual(updater.lock_info(self.state)["kind"], "update")
        first.release()
        self.assertIsNone(updater.lock_info(self.state))
        self.assertTrue(second.acquire("recover"))
        second.release()

    def run_launcher(self, *command: str):
        return subprocess.run([sys.executable, str(HERE / "launcher.py"), "--state", str(self.state), "--", *command],
                              capture_output=True, timeout=60).returncode

    def test_the_launcher_starts_the_server_beside_a_live_update_and_does_not_recover(self):
        (self.state / "update-incomplete").write_text("u1")
        (self.state / "launcher-config.json").write_text("{}")
        holder = updater.UpdaterLock(self.state)
        self.assertTrue(holder.acquire("update"))
        proof = self.state / "server-ran"
        try:
            self.assertEqual(self.run_launcher(sys.executable, "-c", f"import pathlib; pathlib.Path({str(proof)!r}).write_text('x')"), 0)
        finally:
            holder.release()
        text = (self.state / "updater.log").read_text()
        self.assertIn("START_DEFERRED", text)
        self.assertNotIn("START_REFUSED", text)
        self.assertTrue(proof.exists())
        self.assertTrue((self.state / "update-incomplete").exists())   # the updater's own to remove

    def test_an_updater_that_dies_beside_the_server_is_recovered_at_once_also_without_a_setup_record(self):
        # A protected install has no setup.json. Until the update is undone the server takes in nothing (UpdatePause.ts).
        (self.state / "update-incomplete").write_text("u1")
        (self.state / "launcher-config.json").write_text(json.dumps({"clone": str(self.state), "plist": None}))
        copy = self.state / "updates" / "u1"
        copy.mkdir(parents=True)
        # A kept updater copy that recovers by removing the marker.
        (copy / "updater.py").write_text("import pathlib,sys\npathlib.Path(sys.argv[sys.argv.index('--state')+1], 'update-incomplete').unlink()\n")
        live, seen = updater.UpdaterLock(self.state), self.state / "seen"
        self.assertTrue(live.acquire("update"))
        server = f"import os, time\nopen({str(seen)!r}, 'a').write(str(os.path.exists({str(self.state / 'update-incomplete')!r})) + chr(10))\ntime.sleep(60)"
        child = subprocess.Popen([sys.executable, str(HERE / "launcher.py"), "--state", str(self.state), "--port", "8907", "--", sys.executable, "-c", server])
        self.addCleanup(lambda: (child.terminate(), child.wait()))
        starts = lambda: seen.read_text().split() if seen.exists() else []      # noqa: E731

        def wait_for(number):
            end = time.time() + 20
            while len(starts()) < number:
                self.assertLess(time.time(), end, starts())
                time.sleep(0.05)
        wait_for(1)
        time.sleep(2.5)
        self.assertEqual(starts(), ["True"])        # beside a live updater nothing is undone
        live.release()
        wait_for(2)
        self.assertEqual(starts(), ["True", "False"])
        self.assertIn("COMMAND_DIED", (self.state / "updater.log").read_text())

    def test_a_dead_updater_leaves_no_lock_and_the_launcher_recovers(self):
        update = "u2"
        (self.state / "update-incomplete").write_text(update)
        copy = self.state / "updates" / update
        copy.mkdir(parents=True)
        (copy / "updater.py").write_text("import pathlib,sys\npathlib.Path(sys.argv[sys.argv.index('--state')+1], 'update-incomplete').unlink()\n")
        (self.state / "launcher-config.json").write_text(json.dumps({"clone": str(self.state), "plist": None}))
        (self.state / "updater.lock").write_text('{"pid": 1, "kind": "update"}')   # a file nobody holds
        proof = self.state / "server-ran"
        self.assertEqual(self.run_launcher(sys.executable, "-c", f"import pathlib; pathlib.Path({str(proof)!r}).write_text('x')"), 0)
        self.assertIn("START_REFUSED", (self.state / "updater.log").read_text())
        self.assertTrue(proof.exists())

    def test_the_server_gets_the_release_and_a_stop_before_listen_leaves_a_diagnostic_record(self):
        (self.state / "release.json").write_text(json.dumps({"commit": "c" * 40, "manifest_digest": "d" * 64}))
        env = launcher.generation_environment(self.state)
        self.assertEqual((env["KWIZ_RELEASE_COMMIT"], env["KWIZ_RELEASE_MANIFEST_DIGEST"]), ("c" * 40, "d" * 64))
        data = self.state / "data"
        launcher.record_stop(self.state, {"DATA_DIR": str(data)}, "exit_3", 5)
        record = json.loads((self.state / "launcher-diagnostics.jsonl").read_text().splitlines()[0])
        self.assertEqual((record["stage"], record["code"], record["release"], record["counts"]), ("launcher", "exit_3", "c" * 40, {"failed_starts": 5}))
        (self.state / "release.json").write_text(json.dumps({"commit": "/Users/someone/x"}))
        launcher.record_stop(self.state, {}, "exit_3", 5)
        last = json.loads((self.state / "launcher-diagnostics.jsonl").read_text().splitlines()[-1])
        self.assertIsNone(last["release"])   # a release string that is not a commit id is dropped
        for _ in range(250):
            launcher.record_stop(self.state, {"DATA_DIR": str(data)}, "exit_3", 5)
        self.assertLessEqual(len((self.state / "launcher-diagnostics.jsonl").read_text().splitlines()), 200)
        self.assertEqual((self.state / "launcher-diagnostics.jsonl").stat().st_mode & 0o777, 0o600)

    def test_the_trial_starts_the_command_waits_for_it_to_listen_and_stops_it(self):
        import socket
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = ("import socket,signal,sys\ns=socket.socket();s.bind(('127.0.0.1',%d));s.listen(1)\n"
                  "signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))\nsignal.pause()\n" % port)
        done = subprocess.run([sys.executable, str(HERE / "launcher.py"), "--state", str(self.state), "--trial", "--port", str(port),
                               "--listen-wait", "20", "--", sys.executable, "-c", server], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0)
        crash = subprocess.run([sys.executable, str(HERE / "launcher.py"), "--state", str(self.state), "--trial", "--port", str(port),
                                "--listen-wait", "3", "--", sys.executable, "-c", "import sys; sys.exit(2)"], capture_output=True, timeout=60)
        self.assertEqual(crash.returncode, 1)


class OpsCommands(unittest.TestCase):
    """SPEC-324, B5: the commands `MacPlatform` runs. The snapshot and restore themselves are KwizBackup's own, checked on
    a protected synthetic store outside this suite; here the parts that need no store."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.state = self.dir / "state"
        self.state.mkdir()
        clone = Path(__file__).resolve().parents[2]
        profile = self.dir / "profile.json"
        data = self.dir / "data"
        (data / "lake" / "current").mkdir(parents=True)
        (data / "lake" / "old").mkdir()
        (self.dir / "outside").mkdir()
        os.symlink(self.dir / "outside", data / "lake" / "link")
        import sqlite3
        db = sqlite3.connect(data / "sync.sqlite")
        db.execute("CREATE TABLE stores (store_id TEXT, backend_id TEXT)")
        db.execute("INSERT INTO stores VALUES ('s', 'current')")
        db.commit()
        db.close()
        profile.write_text(json.dumps({"data": str(data), "blob": str(self.dir / "b"), "graph": str(self.dir / "g"), "backups": [str(self.dir / "c")]}))
        (self.state / "ops.json").write_text(json.dumps({"clone": str(clone), "profile": str(profile), "python": sys.executable}))
        self.data = data

    def test_install_writes_the_commands_the_platform_runs(self):
        updater.write_commands(Config(clone=self.dir, state=self.state))
        commands = json.loads((self.state / "commands.json").read_text())
        self.assertEqual(set(commands), set(updater.OPS_COMMANDS))
        self.assertTrue((self.state / "ops.py").exists())
        self.assertEqual(commands["snapshot"][-1], "snapshot")

    def test_only_the_older_table_files_of_a_store_are_superseded_with_their_wal_files(self):
        import ops
        folder = self.data / "lake" / "current" / "store"
        folder.mkdir(parents=True)
        older, newer = folder / "stateaaaa@6.db", folder / "statebbbb@6.db"
        for path, age in ((older, 100), (newer, 0)):
            path.write_text("x")
            os.utime(path, (time.time() - age, time.time() - age))
        (folder / "stateaaaa@6.db-wal").write_text("w")
        (folder / "eventlog@6.db").write_text("log")
        self.assertEqual(ops.Ops(self.state).remove_superseded(), 1)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["eventlog@6.db", "statebbbb@6.db"])
        # a store with one table file keeps it, and a link is never followed
        self.assertEqual(ops.Ops(self.state).remove_superseded(), 0)
        self.assertTrue((self.dir / "outside").exists() and (self.data / "lake" / "link").is_symlink())

    def test_the_check_fails_when_the_web_build_or_a_python_environment_is_missing(self):
        import ops
        clone = self.dir / "built"
        (clone / "apps" / "mdfy-pipeline").mkdir(parents=True)
        (clone / "apps" / "search").mkdir()
        (clone / "apps" / "search" / "uv.lock").write_text("")
        settings = json.loads((self.state / "ops.json").read_text())
        (self.state / "ops.json").write_text(json.dumps({**settings, "clone": str(clone)}))
        engine = ops.Ops(self.state)
        self.assertFalse(engine.built())
        (clone / "apps" / "web" / "dist").mkdir(parents=True)
        (clone / "apps" / "web" / "dist" / "index.html").write_text("<html>")
        self.assertFalse(engine.built())
        for module in ("mdfy-pipeline", "search"):
            (clone / "apps" / module / ".venv" / "bin").mkdir(parents=True)
            (clone / "apps" / module / ".venv" / "bin" / "python").write_text("")
        self.assertTrue(engine.built())
        (clone / "apps" / "web" / "dist" / "index.html").unlink()
        self.assertFalse(engine.built())

    def test_complete_health_is_every_service_reporting_with_its_start_count(self):
        import ops
        engine = ops.Ops(self.state)
        engine.store_state = lambda: {"history_head": 5, "schemas": {}}
        engine._library = lambda: type("L", (), {"SCHEMAS": {}})
        ready = {"phase": "ready", "starts": 1, "reason": None}
        off = {"phase": "down", "starts": 0, "reason": "disabled"}
        unconfigured = {"phase": None, "starts": None, "reason": "model_not_configured"}
        self.assertTrue(engine.healthy({"services": {"pipeline": ready, "search": off, "graph": unconfigured}}, 5))
        self.assertFalse(engine.healthy({"services": {"pipeline": {**ready, "phase": "starting"}, "search": off}}, 5))
        self.assertFalse(engine.healthy({"services": {"pipeline": {**ready, "starts": None}}}, 5))
        self.assertFalse(engine.healthy({"services": {"pipeline": ready, "search": {"phase": "down", "starts": 3, "reason": "spawn_failed"}}}, 5))
        self.assertFalse(engine.healthy({"services": {"pipeline": ready, "graph": {"phase": None, "reason": None}}}, 5))
        self.assertFalse(engine.healthy({"services": {"pipeline": ready}}, 6))   # the history lacks what the snapshot held
        self.assertFalse(engine.healthy({"services": {}}, 0))

    def test_an_unreadable_client_count_is_an_error_not_zero(self):
        import ops
        engine = ops.Ops(self.state)
        engine.settings["server_url"] = "http://127.0.0.1:1"   # nothing listens
        engine.processes = lambda: 3                            # but the server's processes are there
        with self.assertRaises(SystemExit) as caught:
            engine.clients()
        self.assertEqual(caught.exception.code, "clients_unknown")
        engine.processes = lambda: 0                            # no server at all: no client
        self.assertEqual(engine.clients(), 0)

    def test_a_restore_takes_the_next_generation_after_a_failed_attempt_and_leaves_the_failed_roots(self):
        import ops
        (self.state / "generations" / "g2").mkdir(parents=True)
        engine = ops.Ops(self.state)
        engine._backup = lambda *a, **k: {}
        engine.settings["backup_index"] = 0
        self.assertEqual(engine.restore("id", "d" * 64, False), 3)
        self.assertEqual(json.loads((self.state / "generation.json").read_text())["generation"], 3)
        self.assertTrue((self.state / "generations" / "g2").exists())
        profile = json.loads((self.state / "generations" / "g3" / "profile.json").read_text())
        self.assertEqual({k: v for k, v in profile.items() if k not in ("data", "blob", "graph")}, {"backups": [str(self.dir / "c")]})

    def test_the_launcher_starts_the_server_on_the_switched_generation_only(self):
        (self.state / "generation.json").write_text(json.dumps({"generation": 2, "profile": str(self.dir / "profile.json")}))
        env = launcher.generation_environment(self.state)
        self.assertEqual(env["DATA_DIR"], str(self.data))
        self.assertEqual(env["KWIZ_PROFILE"], str(self.dir / "profile.json"))
        (self.state / "generation.json").unlink()
        self.assertNotEqual(launcher.generation_environment(self.state).get("DATA_DIR"), str(self.data))


if __name__ == "__main__":
    unittest.main()
