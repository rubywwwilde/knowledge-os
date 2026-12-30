"""SPEC-329, step 2: the update of an ordinary install. One small case for each rule; the whole update runs in `e2e/e2e_ordinary_update.py`.
Run with the updater's own Python: `python3 -B -m unittest test_store_update`."""
from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import care  # noqa: E402
import ops  # noqa: E402
import store_copy as sc  # noqa: E402
import updater  # noqa: E402
from test_store_copy import Install, stub_osascript, tree_digest, two_commits, wait_for, without_git  # noqa: E402

WRITE_AGENT = care.write_agent        # the real one: `DailyCopies` has a stand-in for it


class Room(unittest.TestCase):
    def test_the_plan_needs_room_for_a_copy_and_a_second_store(self):
        install = Install(self)
        self.assertIsNone(sc.update_room(install.state))
        with mock.patch.object(shutil, "disk_usage", return_value=shutil._ntuple_diskusage(10, 10, 0)):
            self.assertEqual(sc.update_room(install.state), "insufficient_space")


class Disks(unittest.TestCase):
    def test_the_stores_disk_and_the_copys_disk_are_both_named_when_away(self):
        install = Install(self)
        self.assertEqual(sc.disks_missing(install.state), [])
        (Path(install.roots["data"]) / sc.STORE_FILE).unlink()
        (install.backups / sc.STORE_FILE).unlink()
        away = sc.disks_missing(install.state)
        self.assertEqual(len(away), 2)
        self.assertTrue(any(path.startswith(str(install.backups)) for path in away))

    def test_a_recovery_touches_nothing_while_a_disk_is_away(self):
        install = Install(self)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist, reload_agent=False)
        journal = updater.Journal(config, "u1")
        journal.move("quiescing")
        journal.move("snapshot"); journal.move("installing"); journal.move("starting"); journal.move("checking")
        (Path(install.roots["blob"]) / sc.STORE_FILE).unlink()
        before = (tree_digest(install.state), (install.state / "update-incomplete").read_text())
        platform = mock.Mock()
        self.assertEqual(updater.recover(config, platform), "waiting")
        self.assertEqual((tree_digest(install.state), (install.state / "update-incomplete").read_text()), before)
        platform.bootstrap.assert_not_called()
        platform.bootout.assert_not_called()

    def test_a_rollback_that_finds_a_disk_away_ends_rollback_failed_and_keeps_the_marker(self):
        install = Install(self)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist, reload_agent=False)
        journal = updater.Journal(config, "u2")
        for name in ("quiescing", "snapshot", "installing", "starting", "checking"):
            journal.move(name)
        (install.backups / sc.STORE_FILE).unlink()
        config.reload_agent = True
        platform = mock.Mock()
        self.assertEqual(updater.rollback(config, platform, journal, "check_failed"), "rollback_failed")
        self.assertTrue((install.state / "update-incomplete").exists())
        # the new version does not go on taking in work: it is closed, and the launcher that starts waits for the disk without a server
        self.assertEqual([call[0] for call in platform.method_calls if call[0] in ("bootout", "bootstrap")], ["bootout", "bootstrap"])

    def test_a_restore_to_another_place_settles_a_failed_update_whose_store_is_gone(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        folder = install.state / "updates" / "u4"
        folder.mkdir(parents=True)
        (folder / "journal.json").write_text(json.dumps({"update_id": "u4", "state": "rollback_failed", "previous_commit": "c0", "snapshot": None, "history": []}))
        (install.state / "update-incomplete").write_text("u4")
        shutil.rmtree(install.roots["data"])
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        place = install.base / "new-disk"; place.mkdir()
        done = []
        with mock.patch.object(updater, "return_code", lambda config, journal: done.append(journal.update_id)):
            closing = updater.closing_update(config, install.platform)
            code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, place, closing=closing)
        self.assertEqual((code, done), (0, ["u4"]), lines)
        self.assertFalse((install.state / "update-incomplete").exists())
        self.assertTrue(install.ctx().roots["data"].startswith(str(place)))


class WithoutGit(unittest.TestCase):
    """Update puts the new code in place with git. Without it the package is not "for another version"."""

    def test_an_update_names_git_and_what_to_do(self):
        install = Install(self)
        first, head = two_commits(install.clone)
        package = install.base / "package"
        package.mkdir()
        (package / "code.bundle").write_bytes(b"invented")
        manifest = dict(commit="2" * 40, prerequisite=head, bundle="code.bundle", bundle_sha256=updater.sha256_file(package / "code.bundle"),
                        schemas_before={}, schemas_after={}, migrations=[], risks=[], downloads=[], lock_changes=[], image_changes=[], rebuild_minutes=1,
                        space_bytes=0)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        window = without_git(self, install.base)
        for commit, prerequisite, reason in (("2" * 40, head, "git_missing"), ("2" * 40, first, "git_missing"), (head, first, "already_installed")):
            (package / "manifest.json").write_text(json.dumps({**manifest, "commit": commit, "prerequisite": prerequisite}))
            with self.assertRaises(updater.Refused) as caught:
                updater.run_update(package, config, mock.Mock())
            self.assertEqual(caught.exception.reason, reason)
        self.assertIn("xcode-select --install", updater.plain("git_missing"))
        self.assertFalse(window.exists())

    def test_a_way_back_that_finds_no_git_says_so(self):
        install = Install(self)
        two_commits(install.clone)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist, reload_agent=False)
        journal = updater.Journal(config, "u9")
        for name in ("quiescing", "snapshot", "installing"):
            journal.move(name)
        journal.save(previous_commit="1" * 40, snapshot=None)
        without_git(self, install.base)
        self.assertEqual(updater.rollback(config, mock.Mock(), journal, "interrupted"), "rollback_failed")
        self.assertIn("xcode-select --install", updater.next_step(config) or "")


class Launcher(unittest.TestCase):
    def test_setup_puts_the_present_launcher_in_place_of_an_older_updaters(self):
        install = Install(self)
        (install.state / "launcher.py").write_text("old launcher\n")
        (install.state / "launcher-installed").write_text("earlier")
        install.plist.write_bytes(plistlib.dumps({"Label": "com.example.t", "ProgramArguments": ["python3", str(install.state / "launcher.py"), "--", "node"]}))
        updater.set_up_launcher(updater.Config(clone=install.clone, state=install.state, plist=install.plist), mock.Mock())
        self.assertEqual((install.state / "launcher.py").read_bytes(), (Path(updater.__file__).parent / "launcher.py").read_bytes())
        self.assertTrue((install.state / "store_copy.py").is_file())

    def test_an_agent_that_is_loaded_and_has_ended_is_started_and_one_that_does_not_load_is_said(self):
        platform = updater.MacPlatform(updater.Config(clone=Path("/invented"), state=Path("/invented"), plist=Path("/invented.plist")))
        with mock.patch.object(platform, "_label", return_value="com.example.t"), mock.patch.object(updater.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="state = not running\n")
            self.assertTrue(platform.bootstrap())
            self.assertIn("kickstart", run.call_args[0][0])
            run.return_value = mock.Mock(returncode=113, stdout="")
            with mock.patch.object(updater.time, "sleep"), mock.patch.object(updater.time, "monotonic", side_effect=[0, 100, 200]):
                self.assertFalse(platform.bootstrap())

    def test_an_accepted_package_swaps_in_the_new_launcher_and_a_rollback_puts_the_old_one_back(self):
        install = Install(self)
        (install.clone / "apps" / "updater").mkdir(parents=True)
        (install.state / "launcher.py").write_text("old launcher\n")
        (install.clone / "apps" / "updater" / "launcher.py").write_text("new launcher\n")
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        self.assertTrue(updater.refresh_launcher(config, "u3"))
        self.assertEqual((install.state / "launcher.py").read_text(), "new launcher\n")
        self.assertFalse(list(install.state.glob("launcher.py.tmp*")))
        updater.restore_launcher(config, "u3")
        self.assertEqual((install.state / "launcher.py").read_text(), "old launcher\n")

    def test_the_commands_change_with_the_launcher_and_return_with_it_and_the_settings_stay(self):
        install = Install(self)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        here, new, folder = Path(updater.__file__).parent, install.clone / "apps" / "updater", install.state / "commands"
        package = sc.write_command_folder(here, folder, config)
        self.assertEqual((package, Path(package).is_dir()), (str(folder / "package"), True))
        new.mkdir(parents=True)
        for name in sc.command_files(here):
            (new / name).write_bytes((here / name).read_bytes() + b"\n# newer\n")
        (Path(package) / "manifest.json").write_text("{}")
        before = tree_digest(folder)
        self.assertTrue(updater.refresh_launcher(config, "u5"))
        after = tree_digest(folder)
        self.assertEqual({name for name in before if before[name] != after[name]}, set(sc.command_files(here)))
        self.assertTrue((folder / "store").stat().st_mode & 0o100)
        updater.restore_launcher(config, "u5")
        self.assertEqual(tree_digest(folder), before)

    def test_wherever_a_swap_is_cut_no_new_program_stands_beside_the_former_store_code(self):
        # The new `store_copy.py` still serves the former programs. The new programs ask for what the former one does not have.
        install = Install(self)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        here, new, folder = Path(updater.__file__).parent, install.clone / "apps" / "updater", install.state / "commands"
        sc.write_command_folder(here, folder, config)
        for name in updater.LAUNCHER_FILES:
            shutil.copyfile(here / name, install.state / name)
        new.mkdir(parents=True)
        for name in sc.command_files(here):
            (new / name).write_bytes((here / name).read_bytes() + b"\n# newer\n")
        newer = lambda path: path.read_bytes().endswith(b"# newer\n")      # noqa: E731
        real, seen = os.replace, []

        def replace(source, target):
            real(source, target)
            for place, names in ((install.state, updater.LAUNCHER_FILES), (folder, sc.command_files(here))):
                ahead = [name for name in names if name != "store_copy.py" and newer(place / name)]
                seen.append((Path(target).name, ahead if ahead and not newer(place / "store_copy.py") else []))
        with mock.patch.object(os, "replace", replace):
            updater.refresh_launcher(config, "u6")
            self.assertTrue(newer(folder / "updater.py") and newer(install.state / "launcher.py"))
            updater.restore_launcher(config, "u6")
        self.assertFalse(newer(folder / "store_copy.py") or newer(install.state / "store_copy.py"))
        self.assertEqual([at for at in seen if at[1]], [])

    def test_the_recovery_of_a_finished_update_does_not_put_the_former_programs_back(self):
        install, here = Install(self), Path(updater.__file__).parent
        kept = install.state / "updates" / "u7"
        kept.mkdir(parents=True)
        for name in ("updater.py", "launcher.py", "ops.py", "store_copy.py"):
            (kept / name).write_bytes((here / name).read_bytes() + b"\n# former\n")
            shutil.copyfile(here / name, install.state / name)
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
        (kept / "journal.json").write_text(json.dumps({"update_id": "u7", "state": "done", "history": [["checking", "done", None]]}))
        (install.state / "update-incomplete").write_text("u7")
        done = subprocess.run([sys.executable, "-B", str(kept / "updater.py"), "recover", "--clone", str(install.clone), "--state", str(install.state),
                               "--plist", str(install.plist), "--no-reload"], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, (install.state / "update-incomplete").exists()), (0, False), done.stdout + done.stderr)
        for name in ("ops.py", "store_copy.py"):
            self.assertEqual((install.state / name).read_bytes(), (here / name).read_bytes(), name)
        # The same after a power loss that left `commands.json` empty: intake is still to be resumed.
        (kept / "journal.json").write_text(json.dumps({"update_id": "u7", "state": "done", "resume_pending": True, "history": [["checking", "done", None]]}))
        (install.state / "update-incomplete").write_text("u7")
        (install.state / "commands.json").write_text("")
        done = subprocess.run(done.args, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, (install.state / "update-incomplete").exists()), (0, False), done.stdout + done.stderr)
        self.assertEqual(json.loads((install.state / "commands.json").read_text())["resume"][1], str(install.state / "ops.py"))
        for name in ("ops.py", "store_copy.py"):
            self.assertEqual((install.state / name).read_bytes(), (here / name).read_bytes(), name)

    def test_the_trial_of_the_one_time_step_finds_the_launcher_with_its_own_store_code(self):
        install, here = Install(self), Path(updater.__file__).parent
        (install.state / "store_copy.py").write_text("# of an earlier version\n")
        install.plist.write_bytes(plistlib.dumps({"Label": "com.example.t", "ProgramArguments": ["node", "server.js"], "KeepAlive": True}))
        found = {}

        def trial(launcher_file, command):
            found.update({name: (install.state / name).read_bytes() == (here / name).read_bytes() for name in updater.LAUNCHER_FILES})
            return True
        platform = mock.Mock(launcher_trial=trial)
        platform.agent_arguments.return_value = ["python3", str(install.state / "launcher.py")]
        updater.install_launcher(updater.Config(clone=install.clone, state=install.state, plist=install.plist), platform, "setup", confirmed=True)
        self.assertEqual(found, {"launcher.py": True, "store_copy.py": True})

    def test_a_setup_after_a_cut_trial_calls_the_launcher_once_and_keeps_the_first_agent(self):
        install, launchers = Install(self), []
        first = plistlib.dumps({"Label": "com.example.t", "ProgramArguments": ["node", "server.js", "--", "one"], "KeepAlive": True})
        install.plist.write_bytes(first)
        kept = install.plist.with_name(install.plist.name + ".before-launcher")
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        arguments = lambda: plistlib.loads(install.plist.read_bytes())["ProgramArguments"]    # noqa: E731
        platform = mock.Mock(agent_arguments=arguments, launcher_trial=mock.Mock(side_effect=[KeyboardInterrupt, KeyboardInterrupt, False, True]))
        # First cut while the agent is still loaded as it was: only its file calls the launcher.
        with self.assertRaises(KeyboardInterrupt), mock.patch.multiple(platform, agent_arguments=lambda: ["node", "server.js", "--", "one"], create=True), \
                mock.patch.object(platform, "lint_plist", side_effect=KeyboardInterrupt):
            updater.set_up_launcher(config, platform)
        with self.assertRaises(KeyboardInterrupt), mock.patch.multiple(platform, agent_arguments=lambda: ["node", "server.js", "--", "one"], create=True):
            updater.set_up_launcher(config, platform)
        self.assertEqual(kept.read_bytes(), first)
        for ends in (KeyboardInterrupt, updater.Refused):
            with self.assertRaises(ends):
                updater.set_up_launcher(config, platform)
            self.assertEqual(kept.read_bytes(), first)
        self.assertEqual(install.plist.read_bytes(), first)                 # a trial that fails puts the first one back
        with contextlib.suppress(KeyboardInterrupt):
            platform.launcher_trial.side_effect = [KeyboardInterrupt, True]
            updater.set_up_launcher(config, platform)
        updater.set_up_launcher(config, platform)
        self.assertEqual(arguments(), [sys.executable, str(install.state / "launcher.py"), "--state", str(install.state), "--", "node", "server.js", "--", "one"])
        self.assertEqual([call.args[1] for call in platform.launcher_trial.call_args_list], [["node", "server.js", "--", "one"]] * 5)
        self.assertEqual(kept.read_bytes(), first)

    def test_a_second_setup_that_fails_keeps_what_the_person_has_changed_since(self):
        for first in ({"KeepAlive": True}, {"KeepAlive": {"NetworkState": True}}, {}):
            with self.subTest(first=first):
                install = Install(self)
                first = plistlib.dumps({"Label": "com.example.t", "ProgramArguments": ["node", "server.js"], "EnvironmentVariables": {"PORT": "8905"}, **first})
                install.plist.write_bytes(first)
                kept, now = install.plist.with_name(install.plist.name + ".before-launcher"), lambda: plistlib.loads(install.plist.read_bytes())
                config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
                platform = mock.Mock(agent_arguments=lambda: now()["ProgramArguments"], launcher_trial=mock.Mock(side_effect=[KeyboardInterrupt, False]))
                with self.assertRaises(KeyboardInterrupt):
                    updater.set_up_launcher(config, platform)
                changed = install.plist.read_text().replace("<string>8905</string>", "<string>8906</string><!-- mine -->\n<key>ADDED</key><string>a</string>")
                install.plist.write_text(changed)
                with self.assertRaises(updater.Refused):
                    updater.set_up_launcher(config, platform)
                self.assertEqual(now(), {**plistlib.loads(first), "EnvironmentVariables": {"PORT": "8906", "ADDED": "a"}})
                self.assertIn("<!-- mine -->", install.plist.read_text())
                self.assertEqual(kept.read_bytes(), first)

    def test_a_second_setup_keeps_the_place_of_a_new_version(self):
        install = Install(self)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        folder, here = install.state / "commands", Path(updater.__file__).parent
        sc.write_command_folder(here, folder, config)
        conf = folder / "update.conf"
        conf.write_text(conf.read_text().replace(str(folder / "package"), "'/invented/new versions'"))
        self.assertEqual(sc.write_command_folder(here, folder, config), "/invented/new versions")


class DailyCopies(unittest.TestCase):
    """What a run of the updater does for the copies that the schedule makes (SPEC-357, Part 1). launchd, the windows and the home are stand-ins."""

    def setUp(self):
        self.install = Install(self)
        self.home = self.install.base / "дом"
        self.home.mkdir()
        self.state, self.commands = self.install.state, self.install.state / "commands"
        self.config = updater.Config(clone=self.install.clone, state=self.state, plist=self.install.plist)
        sc.write_command_folder(Path(updater.__file__).parent, self.commands, self.config)
        self.platform = mock.Mock(**{"_agent.return_value": "pid = 7", "_label.return_value": "com.example.kwiz-test", "bootstrap.return_value": True})
        self.agents = []
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.home)}), mock.patch.object(updater, "MacPlatform", lambda config: self.platform),
                      mock.patch.object(updater, "set_up_launcher"), mock.patch.object(updater, "tools_after_setup", return_value={}),
                      mock.patch.object(care, "write_agent", lambda config: self.agents.append(updater.lock_info(self.state)))):
            patch.start()
            self.addCleanup(patch.stop)

    def main(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = updater.main([*words, "--clone", str(self.install.clone), "--state", str(self.state), "--plist", str(self.install.plist)])
        return code, out.getvalue(), err.getvalue()

    def visible(self):
        folder = self.home / "Knowledge OS"
        return {path.name for path in folder.iterdir() if not path.name.startswith(".")} if folder.is_dir() else set()

    def test_the_window_and_the_words_have_no_log_line(self):
        def window(config, say):
            care.log(9, "DISK_CHOSEN", folder="ok")
            say("окно")
            return 1
        with mock.patch.object(care, "disk_window", window):
            self.assertEqual(self.main("disk"), (1, "окно\n", ""))
        with mock.patch.object(care, "words", lambda config: [care.log(9, "CARE_LOOKED") or "первая", "вторая"]):
            self.assertEqual(self.main("status", "--words"), (0, "первая\nвторая\n", ""))
        self.assertIn("DISK_CHOSEN", Path(os.environ["KWIZ_UPDATER_LOG"]).read_text())
        self.assertIn('"incomplete": false', self.main("status")[1])         # without the word it is as it was

    def test_the_words_end_with_what_an_open_operation_needs(self):
        Words.failed(self, self.install, "restore_failed")
        with mock.patch.object(updater, "recover", return_value="rollback_failed"):
            code, out, err = self.main("status", "--words")
        lines = out.splitlines()
        self.assertEqual((code, lines[0], err), (0, care.NOT_CHOSEN, ""))
        self.assertEqual(lines[1:], [updater.next_step(self.config)])
        self.assertIn("(restore_failed)", lines[1])

    def cut(self, *states):
        journal = updater.Journal(self.config, "u7")
        for state in ("quiescing", *states):
            journal.move(state)

    def test_the_words_say_which_disk_a_cut_update_waits_for_and_why(self):
        self.cut("snapshot", "installing", "starting")
        store_file = self.install.backups / sc.STORE_FILE
        self.addCleanup(store_file.chmod, 0o600)
        store_file.chmod(0)                                     # as macOS keeps the Terminal from a disk
        text = self.main("status", "--words")[1]
        self.assertRegex(text.splitlines()[-1], f"^Последнее обновление не дошло до конца.*копия библиотеки.*{self.install.backups}.*macOS не разрешает Терминалу")
        self.assertIn("may not read", updater.next_step(self.config))
        self.assertNotRegex(text + updater.next_step(self.config), "Allow it again|is not there|нет")
        store_file.chmod(0o600)
        store_file.rename(self.install.base / "away")
        text = self.main("status", "--words")[1]
        self.assertRegex(text.splitlines()[-1], "Сейчас этой папки нет. Верните её, и Knowledge OS откроется сама")
        self.assertNotRegex(text, "[Tt]he disk|not there|macOS не разрешает")
        (self.install.base / "away").rename(store_file)
        (Path(self.install.roots["data"]) / sc.STORE_FILE).unlink()
        self.assertRegex(self.main("status", "--words")[1].splitlines()[-1], "нужна сама библиотека")

    def test_the_words_say_that_a_cut_update_was_taken_back(self):
        self.cut("snapshot")
        (self.state / "status.json").write_text(json.dumps({"stopped": True, "reason": "copy_waited_for", "path": "/invented"}))      # of the launcher
        self.assertEqual(self.main("status", "--words")[1].splitlines(), [care.NOT_CHOSEN, care.TAKEN_BACK])
        self.assertEqual(self.main("status", "--words")[1].splitlines(), [care.NOT_CHOSEN])

    def test_the_words_name_an_app_that_was_stopped(self):
        (self.state / "status.json").write_text(json.dumps({"stopped": True, "reason": "repeating_failure"}))
        self.assertEqual(self.main("status", "--words")[1].splitlines()[1:], [updater.plain("repeating_failure")])

    def test_the_schedule_has_a_last_look_and_a_person_at_the_terminal_has_none(self):
        seen, work = [], {"clients": 1, "graph": False}
        with mock.patch.object(sc, "run_backup", lambda ctx, platform, hooks, emit, talk=None: (seen.append(hooks.last_look and hooks.last_look()), (0, []))[1]), \
                mock.patch.object(care, "at_work", lambda config, roots: work):
            for words in ((), ("--auto",), ("--auto", "--over-pages")):
                self.assertEqual(self.main("store", "backup", *words)[0], 0)
            work["graph"] = True
            self.main("store", "backup", "--auto", "--over-pages")
            work = None
            self.main("store", "backup", "--auto")
        self.assertEqual(seen, [None, "tab_open", None, "graph_running", "app_not_running"])

    def test_the_button_of_the_page_has_a_last_look_and_a_person_at_the_terminal_has_none(self):
        seen, work = [], {"clients": 1, "graph": False}
        package = self.install.base / "package"
        package.mkdir()
        (package / "file").write_text("x")

        def update(package, config, platform, update_id, last_look):
            seen.append((isinstance(platform, mock.Mock), last_look and last_look()))
            return "done"
        with mock.patch.object(updater, "run_update", update), mock.patch.object(updater, "QuietPlatform", lambda config: "quiet"), \
                mock.patch.object(care, "at_work", lambda config, roots: work):
            for words in ((), ("--auto",), ("--auto", "--over-pages")):
                self.assertEqual(self.main("update", "--package", str(package), *words)[0], 0)
            work["graph"] = True
            self.main("update", "--package", str(package), "--auto", "--over-pages")
            work = None
            self.main("update", "--package", str(package), "--auto", "--over-pages")
        self.assertEqual(seen, [(True, None), (False, "tab_open"), (False, None), (False, "graph_running"), (False, "app_not_running")])

    def test_an_agent_whose_look_runs_the_update_is_left_alone(self):
        """The update ends with the files of the daily copy, and the look that has started it holds their lock: nothing waits for it, nothing fails."""
        care.write(self.state, care.OWN, {"disk": {"uuid": "A", "name": "x", "folder": "/Volumes/x/a/b", "ready": True}})
        with mock.patch.object(care, "write_agent", WRITE_AGENT), mock.patch.object(care, "run", side_effect=AssertionError("launchctl")), care.alone(self.state):
            began = time.monotonic()
            updater.daily_copies(self.config, agent=True)
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(self.visible(), set(care.VISIBLE))

    def test_every_run_leaves_the_files_a_person_opens(self):
        for words in (("setup", "--backups", str(self.install.backups)), ("status",), ("store", "back"), ("recover",)):
            with self.subTest(words=words):
                shutil.rmtree(self.home / "Knowledge OS", ignore_errors=True)
                self.main(*words)
                self.assertEqual(self.visible(), set(care.VISIBLE))
        shutil.rmtree(self.home / "Knowledge OS")
        Words.failed(self, self.install, "restore_failed")
        with mock.patch.object(updater, "recover", return_value="rollback_failed"):
            self.main("status")
        self.assertEqual(self.visible(), set())          # it is not known yet which version stays

    def test_what_goes_wrong_with_them_changes_nothing(self):
        for error in (OSError("full"), ImportError("care")):
            with mock.patch.object(care, "refresh_visible", side_effect=error):
                self.assertEqual(self.main("status")[0], 0)

    def test_an_installation_that_is_not_set_up_is_left_alone(self):
        (self.state / "setup.json").unlink()
        with mock.patch.object(care, "refresh_visible") as refresh:
            self.main("status")
        refresh.assert_not_called()

    def test_an_update_that_was_cut_and_goes_back_to_an_earlier_version_leaves_no_files(self):
        """The new Status settles it. The small folder then has programs that know neither the window nor the words."""
        former = ("import argparse\nparser = argparse.ArgumentParser()\n"
                  "parser.add_argument('command', choices=('update', 'status', 'recover', 'restore', 'setup', 'store'))\nparser.parse_args()\n")
        here, new = Path(updater.__file__).parent, self.install.clone / "apps/updater"
        new.mkdir(parents=True)
        for name in {*sc.command_files(here), *updater.LAUNCHER_FILES}:
            shutil.copy(here / name, new / name)
        (self.commands / "updater.py").write_text(former)
        (self.commands / "care.py").unlink()
        for update_id, outcome in (("u1", "rolled_back"), ("u2", "done")):
            (self.state / "update-incomplete").write_text(update_id)
            updater.refresh_launcher(self.config, update_id)

            def settle(*_):
                if outcome == "rolled_back":
                    updater.restore_launcher(self.config, update_id)
                (self.state / "update-incomplete").unlink()
                return outcome
            with self.subTest(outcome=outcome), mock.patch.object(updater, "recover", settle):
                self.assertEqual(self.main("status")[0], 0)
                self.assertEqual((self.commands / "updater.py").read_text() == former, outcome == "rolled_back")
                self.assertTrue((self.commands / "care.py").exists())           # it stays behind, so it is no sign
                self.assertEqual(self.visible(), set() if outcome == "rolled_back" else set(care.VISIBLE))

    def test_the_agent_after_setup_and_update_when_a_disk_is_chosen(self):
        setup, package = ("setup", "--backups", str(self.install.backups)), self.install.base / "package"
        package.mkdir()
        (package / "file").write_text("x")
        self.main(*setup)
        self.assertEqual(self.agents, [])
        care.write(self.state, care.OWN, {"disk": {"uuid": "A", "name": "x", "folder": "/Volumes/x/a/b", "ready": True}})
        self.main("status")
        self.assertEqual(self.agents, [])
        self.main(*setup)
        for outcome in ("done", "rolled_back"):
            with mock.patch.object(updater, "run_update", return_value=outcome), mock.patch.object(updater.Journal, "open", return_value=mock.Mock(
                    data={"history": [["checking", outcome, "check_failed"]]})):
                self.main("update", "--package", str(package))
        self.assertEqual(self.agents, [None, None, None])       # after the lock: a look that begins at once finds nobody at work

    def test_the_command_files_take_the_copies_with_them(self):
        """Update and Status run from a copy, which has all it uses; the words after Status reach the program."""
        python = self.install.base / "python"
        python.write_text(f"#!/bin/sh\n[ \"$1\" = -c ] && exec {sys.executable} \"$@\"\nls \"$(dirname \"$1\")\"\necho \"$@\"\n")
        python.chmod(0o755)
        conf = self.commands / "update.conf"
        conf.write_text(conf.read_text().replace(sys.executable, str(python)))
        shutil.copy(Path(updater.__file__).with_name("Restore.command"), self.commands)         # nothing lays it there: a person has done it by hand
        self.assertTrue({"release.py", "care.py"} <= set(sc.command_files(Path(updater.__file__).parent)))        # what every updater since 1.0.0 lays there
        done = subprocess.run([str(self.commands / "Update.command")], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
        self.assertTrue(set(care.UPDATE_PROGRAMS) <= set(done.stdout.split()), done)            # the button of the page takes the same ones
        for name, words in (("Update.command", []), ("Restore.command", []), ("Status.command", ["--words"])):
            for there in (True, False):          # an update that went back to a version without it can leave it so
                if not there:
                    (self.commands / "care.py").rename(self.commands / "away")
                done = subprocess.run([str(self.commands / name), *words], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
                if not there:
                    (self.commands / "away").rename(self.commands / "care.py")
                self.assertEqual((done.returncode, "care.py" in done.stdout.split(), done.stdout.rstrip().endswith("--words")), (0, there, bool(words)), done)


class AfterAnEarlierUpdater(unittest.TestCase):
    """An updater of a version that does not know the files a person opens puts this launcher in place and starts it."""

    def setUp(self):
        self.install = Install(self)
        self.home, self.state = Path(os.environ["HOME"]), self.install.state
        config = updater.Config(clone=self.install.clone, state=self.state, plist=self.install.plist)
        sc.write_command_folder(Path(updater.__file__).parent, self.state / "commands", config)
        (self.state / "launcher-config.json").write_text(json.dumps({"clone": str(self.install.clone), "plist": str(self.install.plist)}))
        self.env = dict(os.environ, KWIZ_STORE_LOOK_S="0.2", PATH=stub_osascript(self.install.base) + ":" + os.environ["PATH"])
        self.command = [sys.executable, str(Path(updater.__file__).with_name("launcher.py")), "--state", str(self.state), "--port", "8906", "--", sys.executable, "-c"]

    def files(self):
        return {path.name for path in (self.home / "Knowledge OS").glob("*.command")}

    def beside(self, end):
        """The launcher beside a live update that ends well; `end` right after that."""
        started = self.install.base / "started"
        started.unlink(missing_ok=True)
        (self.state / "update-incomplete").write_text("u1")
        lock = updater.UpdaterLock(self.state)
        self.assertTrue(lock.acquire("update"))
        child = subprocess.Popen([*self.command, f"import pathlib, time; pathlib.Path({str(started)!r}).touch(); time.sleep(60)"], env=self.env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            wait_for(started.exists)
            time.sleep(1.5)
            self.assertEqual(self.files(), set())            # it can still go back
            (self.state / "update-incomplete").unlink()
            lock.release()
            end()
        finally:
            child.terminate()
            child.wait()

    def test_the_launcher_makes_them_when_that_update_has_ended_well(self):
        self.beside(lambda: wait_for(lambda: self.files() == set(care.VISIBLE)))

    def test_an_updater_that_knows_them_makes_them_itself(self):
        kept = self.state / "updates" / "u1"
        kept.mkdir(parents=True)
        (kept / "care.py").touch()
        self.beside(lambda: time.sleep(2.5))
        self.assertEqual(self.files(), set())

    def test_the_next_start_makes_them_when_the_power_went_right_after_that_update(self):
        self.assertEqual(subprocess.run([*self.command, "pass"], env=self.env, capture_output=True, timeout=60, check=False).returncode, 0)
        self.assertEqual(self.files(), set(care.VISIBLE))


class Words(unittest.TestCase):
    """What Update and Status say about the state they left (SPEC-329, B4)."""

    def run_main(self, install, command, *more):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(updater, "MacPlatform", lambda config: self.platform):
            code = updater.main([command, *more, "--clone", str(install.clone), "--state", str(install.state), "--plist", str(install.plist), "--no-reload"])
        return code, out.getvalue()

    def setUp(self):
        self.platform = mock.Mock()
        self.platform._agent.return_value = None
        self.platform.bootstrap.return_value = True

    def failed(self, install, reason):
        journal = updater.Journal(updater.Config(clone=install.clone, state=install.state, plist=install.plist), "u6")
        for state in ("quiescing", "snapshot", "installing", "starting", "checking", "rolling_back"):
            journal.move(state)
        journal.move("rollback_failed", reason)

    def test_an_empty_folder_is_named_and_opened_and_nothing_changes(self):
        install = Install(self)
        package = install.state / "package"
        with mock.patch.object(updater, "run_update") as run:
            code, text = self.run_main(install, "update", "--package", str(package))
        self.assertEqual(code, 2)
        self.assertIn(f"Put its files into {package}", text)
        self.platform.open_folder.assert_called_once_with(package)
        run.assert_not_called()

    def test_a_good_update_does_not_repeat_the_notice_of_an_earlier_failed_one(self):
        install = Install(self)
        pointer = json.loads((install.state / "generation.json").read_text())
        pointer["left"] = {"roots": pointer["roots"], "why": "failed_update", "at": "2026-01-02T03:04:05.000Z"}
        (install.state / "generation.json").write_text(json.dumps(pointer))
        package = install.base / "new"; package.mkdir(); (package / "manifest.json").write_text("{}")
        with mock.patch.object(updater, "run_update", return_value="done"):
            code, text = self.run_main(install, "update", "--package", str(package))
        self.assertEqual((code, text.strip()), (0, "done"))
        self.assertIn("(2026-01-02)", self.run_main(install, "status")[1])                  # Status still names the folder with that work

    def test_the_note_about_a_typed_key_is_of_the_copy_this_update_made(self):
        install = Install(self)
        package = install.base / "new"; package.mkdir(); (package / "manifest.json").write_text("{}")
        models = Path(install.roots["data"]) / "models.toml"
        models.write_text('[providers.one]\nkey = "invented"\n[jobs.embed]\nuse = ["one:m"]\n')

        def update(*_):
            self.assertEqual(install.backup()[0], 0)
            return "done"
        with mock.patch.object(updater, "run_update", update):
            self.assertIn("the key reference of the provider one", self.run_main(install, "update", "--package", str(package))[1])
        models.write_text('[providers.one]\nkey = { env = "ONE" }\n[jobs.embed]\nuse = ["one:m"]\n')
        with mock.patch.object(updater, "run_update", return_value="done"):                      # it has made no copy
            self.assertNotIn("key reference", self.run_main(install, "update", "--package", str(package))[1])

    def test_status_and_store_say_the_disk_that_is_away_and_never_that_the_app_runs(self):
        install = Install(self)
        self.failed(install, "store_missing")
        (install.backups / sc.STORE_FILE).unlink()
        _, text = self.run_main(install, "status")
        self.assertIn(f"{install.backups} is not there", text)
        self.assertIn("the app does not run until this is settled", text)
        for wrong in ("the app is start", "Restore", "Free disk space"):
            self.assertNotIn(wrong, text)
        code, text = self.run_main(install, "store", "backup")
        self.assertEqual(code, 2)
        self.assertNotIn("has been settled", text)
        self.assertIn(f"{install.backups} is not there", text)

    def test_store_refuses_words_it_does_not_know_before_any_change(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        before = tree_digest(install.base / "one")
        copy_id = sc.list_copies(install.backups)[0]["id"]
        with mock.patch.object(sc, "run_restore") as run:
            code, text = self.run_main(install, "store", "restore", copy_id, "#", "puts", "it")
        run.assert_not_called()
        self.assertEqual((code, tree_digest(install.base / "one")), (2, before))
        self.assertIn("# puts it", text)

    def test_setup_says_that_the_folder_for_the_copies_is_not_there(self):
        install = Install(self)
        absent = install.base / "disk" / "not-there"     # a folder is made only inside one that is there
        code, text = self.run_main(install, "setup", "--backups", str(absent))
        self.assertEqual(code, 2)
        self.assertIn(f"The folder for the copies, {absent}, is not there", text)

    def test_setup_records_the_tools_of_its_terminal_and_a_second_one_keeps_them(self):
        install = Install(self)
        folder = install.base / "tools"
        folder.mkdir()
        for name in ("node", "pnpm", "uv"):
            (folder / name).touch(mode=0o700)
        install.plist.write_bytes(plistlib.dumps(dict(plistlib.loads(install.plist.read_bytes()), ProgramArguments=[str(folder / "node"), "main.ts"])))
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        with mock.patch.object(updater, "set_up_launcher"), mock.patch.object(updater, "USUAL_TOOL_FOLDERS", (), create=True):
            for path in (f"{folder}:/usr/bin:/bin", "/usr/bin:/bin"):
                with mock.patch.dict(os.environ, {"PATH": path}):
                    self.assertEqual(self.run_main(install, "setup", "--backups", str(install.backups))[0], 0)
                with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
                    self.assertFalse(updater.MacPlatform(config).missing_tools())

    def test_setup_lets_go_of_a_recorded_node_that_is_gone_or_does_not_suit_the_installed_version(self):
        install = Install(self)
        (install.clone / "package.json").write_text('{"engines": {"node": ">=30"}}')
        old, own = install.base / "old", install.base / "own"
        for folder, passes in ((old, 1), (own, 0)):
            folder.mkdir()
            for name in ("node", "pnpm", "uv"):
                (folder / name).write_text(f'#!/bin/sh\n[ "$1" = --version ] || exec grep -q "^# own" "$(command -v node)"\n# {folder.name}\n')
                (folder / name).chmod(0o755)
        install.plist.write_bytes(plistlib.dumps(dict(plistlib.loads(install.plist.read_bytes()), ProgramArguments=[str(own / "node"), "main.ts"])))
        real = updater.MacPlatform(updater.Config(clone=install.clone, state=install.state, plist=install.plist))
        self.platform.starts, self.platform.suits = real.starts, real.suits
        with mock.patch.object(updater, "set_up_launcher"), mock.patch.object(updater, "USUAL_TOOL_FOLDERS", ()), \
                mock.patch.dict(os.environ, {"PATH": f"{own}:/usr/bin:/bin"}):
            def recorded_after(node):
                self.assertEqual(self.run_main(install, "setup", "--backups", str(install.backups))[0], 0)
                file = install.state / "setup.json"
                setup = json.loads(file.read_text())
                if node:
                    setup["tools"]["node"] = str(node)
                    file.write_text(json.dumps(setup))
                    self.assertEqual(self.run_main(install, "setup", "--backups", str(install.backups))[0], 0)
                return json.loads(file.read_text())["tools"].get("node")
            self.assertIsNone(recorded_after(install.base / "gone/node"))
            self.assertIsNone(recorded_after(old / "node"))
            (install.clone / "package.json").write_text("{}")
            self.assertEqual(recorded_after(old / "node"), str(old / "node"))        # it suits: the one-file install's own stays

    def test_update_names_the_disk_with_the_copies_when_that_is_the_one_away(self):
        install = Install(self)
        package = install.base / "new"; package.mkdir(); (package / "manifest.json").write_text("{}")
        def away(*_):
            self.failed(install, "store_missing")
            (install.backups / sc.STORE_FILE).unlink()
            return "rollback_failed"
        with mock.patch.object(updater, "run_update", away):
            _, text = self.run_main(install, "update", "--package", str(package))
        self.assertIn(f"{install.backups} is not there", text)
        self.assertNotIn("Connect the disk with the app's data", text)

    def test_status_names_the_way_out_when_the_copy_cannot_be_returned(self):
        install = Install(self)
        self.failed(install, "restore_failed")
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        self.assertIn("store restore <another ID> --to <folder>", updater.status(config)["next_step"])


class Check(unittest.TestCase):
    def test_a_graph_that_was_not_set_up_before_the_update_does_not_fail_it_and_a_new_reason_does(self):
        fake = mock.Mock(spec=ops.Ops, NOT_RUNNING=ops.Ops.NOT_RUNNING, kind="protected")
        fake._library.return_value = mock.Mock(SCHEMAS={})
        fake.store_state.return_value = {"schemas": {}, "history_head": 0}
        ready = {"phase": "ready", "starts": 1}
        status = {"services": {"pipeline": ready, "search": ready, "graph": {"state": "unavailable", "reason": "graph_not_set_up"}}}
        self.assertTrue(ops.Ops.healthy(fake, status, 0, "graph_not_set_up"))
        self.assertFalse(ops.Ops.healthy(fake, status, 0, None))

    def workspace(self, reason, state="unavailable", **pipeline):
        ready = {"phase": "ready", "starts": 1}
        return {"services": {"pipeline": dict(ready, **pipeline), "search": ready, "graph": {"state": state, "reason": reason}}}

    def installed(self):
        """An install whose graph takes its key from a file that is not there."""
        install = Install(self)
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
        worker, key = ops.Ops(install.state), install.base / "keys/models.env"
        key.parent.mkdir()
        (Path(install.roots["data"]) / "models.toml").write_text(
            f'[providers.one]\nkey = {{ file = "{key}", var = "ONE" }}\n[providers.two]\nkey = {{ file = "{install.base}/never.env", var = "TWO" }}\n'
            '[jobs]\nextract_graph = { use = ["one:m"] }\nread_pages = { use = ["two:m"] }\n')

        def check(before, answer):
            with mock.patch.object(worker, "_statuses", return_value={"-": answer}), mock.patch.object(sc, "schema_differences", return_value=[]), \
                    mock.patch.object(sc, "named_schemas", return_value=worker.store_state()["schemas"]):
                return worker._ordinary_healthy({}, {"-": before})
        return check, key

    def test_a_key_that_is_waited_for_is_no_fault_of_the_new_version(self):
        check, key = self.installed()
        models = key.parent.parent / "one/data/models.toml"
        models.write_text(models.read_text() + 'extract_graph_harness = { use = ["one:m"] }\n')
        (models.parent / "graph/graph.sqlite").unlink()
        for before in ("pipeline_not_ready",       # the version before did not start its pipeline without the key
                       "key_missing", None):       # it waited for it too; the key went away during the update
            for after in ("key_missing", "key_file_unsafe", "harness_key_missing"):
                with self.subTest(before=before, after=after):
                    self.assertTrue(check(before, self.workspace(after)))
        # The key has come meanwhile, and the graph names what stood behind it.
        for before in ("pipeline_not_ready", "key_missing", "key_file_unsafe"):
            for after in ("graph_not_set_up", "egress_none"):
                with self.subTest(before=before, after=after):
                    self.assertTrue(check(before, self.workspace(after)))
        self.assertTrue(check("key_missing", self.workspace(None, state="idle")))

    def test_a_key_that_is_waited_for_hides_no_fault_of_the_new_version(self):
        check, key = self.installed()
        for before in ("pipeline_not_ready", "key_missing"):
            for answer in (self.workspace("module_missing"), self.workspace("unavailable"), self.workspace(None), self.workspace("key_missing", state="stopped"),
                           self.workspace("pipeline_not_ready", phase="down"), self.workspace("key_missing", phase="down")):
                with self.subTest(before=before, answer=answer["services"]):
                    self.assertFalse(check(before, answer))
        self.assertFalse(check("graph_not_set_up", self.workspace("egress_none")))
        key.write_text("ONE=invented\n")
        key.chmod(0o600)
        for before in ("pipeline_not_ready", None):                       # it is there, and the new version does not find it
            self.assertFalse(check(before, self.workspace("key_missing")))

    def test_a_key_reason_counts_only_for_a_key_its_own_job_waits_for(self):
        check, key = self.installed()
        models, away = key.parent.parent / "one/data/models.toml", key.parent / "away.env"
        key.write_text("ONE=invented\n")
        key.chmod(0o600)
        provider = lambda name, file: f'[providers.{name}]\nkey = {{ file = "{file}", var = "ONE" }}\n'     # noqa: E731
        local = "[providers.near]\nbase_url = \"http://127.0.0.1:8000/v1\"\n"
        jobs = lambda direct, harness: f'[jobs]\nextract_graph = {{ use = ["{direct}:m"] }}\nextract_graph_harness = {{ use = ["{harness}:m"] }}\n'     # noqa: E731
        both = provider("here", key) + provider("away", away)
        for text, passes in ((both + jobs("here", "away"), {"harness_key_missing", "key_file_unsafe"}),     # the graph's own key is there
                             (both + jobs("away", "here"), {"key_missing", "key_file_unsafe"}),
                             (local + jobs("near", "near"), set()),                                         # a local model needs none
                             (local + "[jobs]\nembed = { use = [\"near:m\"] }\n", set())):
            models.write_text(text)
            for before in (None, "pipeline_not_ready"):
                for after in ("key_missing", "key_file_unsafe", "harness_key_missing"):
                    with self.subTest(before=before, after=after, jobs=text[text.index("[jobs]"):]):
                        self.assertEqual(check(before, self.workspace(after)), after in passes)
        for spoil in (lambda: models.write_text("[jobs"), models.unlink):           # there is no telling
            spoil()
            self.assertTrue(check(None, self.workspace("key_missing")))

    def test_a_graph_whose_file_is_there_is_not_accepted_as_not_set_up(self):
        check, key = self.installed()
        for before in ("pipeline_not_ready", "key_missing"):
            self.assertFalse(check(before, self.workspace("graph_not_set_up")))
        self.assertTrue(check("graph_not_set_up", self.workspace("graph_not_set_up")))
        (key.parent.parent / "one/data/graph/graph.sqlite").unlink()
        self.assertTrue(check("key_missing", self.workspace("graph_not_set_up")))


class Return(unittest.TestCase):
    def ops_for(self, install):
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
        return ops.Ops(install.state)

    def test_the_update_copy_is_returned_into_new_folders_and_there_is_no_store_to_go_back_to(self):
        install = Install(self)
        worker = self.ops_for(install)
        copy = worker.snapshot()
        self.assertTrue(worker.verify(copy["id"], copy["digest"]))
        self.assertFalse(worker.verify(copy["id"], "0" * 64))
        old = tree_digest(Path(install.roots["data"]))
        # as `rollback` asks for it: through the command line, with the option
        done = subprocess.run([sys.executable, "-B", str(Path(ops.__file__)), "--state", str(install.state), "restore", copy["id"], copy["digest"], "--allow-stale"],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        generation = int(done.stdout)
        pointer = install.ctx().pointer
        self.assertEqual((generation, pointer["generation"], pointer["previous"], pointer["after_failed_update"]), (2, 2, None, True))
        self.assertEqual(tree_digest(Path(install.roots["data"])), old)          # the store the newer code wrote in is left, not deleted
        code, lines = sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)
        self.assertEqual(code, 2)
        self.assertIn("no_former_store_after_failed_update", lines[0])

    def test_a_recovery_returns_the_copy_after_the_former_store_code_has_come_back(self):
        # A rollback puts the former `store_copy.py` beside the launcher before it returns the copy, and that one reads a copy in its own way.
        install, here = Install(self), Path(updater.__file__).parent
        copy = self.ops_for(install).snapshot()
        former = (here / "store_copy.py").read_text() + "\n\n_read = read_copy\n\n\ndef read_copy(folder):\n    return _read(folder)\n"
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist, reload_agent=False)
        journal = updater.Journal(config, "u10")
        for name in ("quiescing", "snapshot", "installing", "starting", "checking"):
            journal.move(name)
        journal.save(previous_commit=two_commits(install.clone)[0], snapshot=copy)
        for name in ("updater.py", "launcher.py", "ops.py", "store_copy.py"):
            for folder in (journal.path.parent, install.state):
                shutil.copyfile(here / name, folder / name)
        (install.state / "store_copy.py.before-u10").write_text(former)
        done = subprocess.run([sys.executable, "-B", str(journal.path.parent / "updater.py"), "recover", "--clone", str(install.clone), "--state", str(install.state),
                               "--plist", str(install.plist), "--no-reload"], capture_output=True, text=True, timeout=300)
        self.assertEqual((done.returncode, json.loads(journal.path.read_text())["state"]), (0, "rolled_back"), done.stdout + done.stderr)
        self.assertEqual(((install.state / "store_copy.py").read_text(), install.ctx().pointer["generation"]), (former, 2))

    def test_a_copy_that_was_damaged_is_not_verified(self):
        install = Install(self)
        worker = self.ops_for(install)
        copy = worker.snapshot()
        victim = next((install.backups / copy["id"] / "blob").iterdir())
        victim.write_bytes(b"rotten")
        self.assertFalse(worker.verify(copy["id"], copy["digest"]))


class Workspaces(unittest.TestCase):
    def test_the_check_after_a_restore_asks_every_workspace_and_fails_on_one_that_does_not_answer(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                self.send_response(404 if self.path.startswith("/w/two/") else 200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args): pass

        server = HTTPServer(("127.0.0.1", 8913), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        hooks = sc.Hooks(Path("."), Path("."), 8913, None)
        self.assertTrue(hooks.server_answers(3, ["one"]))
        self.assertIn("/w/one/operations/status", seen)
        self.assertFalse(hooks.server_answers(2, ["one", "two"]))


if __name__ == "__main__":
    unittest.main()
