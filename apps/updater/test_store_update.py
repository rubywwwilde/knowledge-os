"""SPEC-329, step 2: the update of an ordinary install. One small case for each rule; the whole update runs in `e2e/e2e_ordinary_update.py`.
Run with the updater's own Python: `python3 -B -m unittest test_store_update`."""
from __future__ import annotations

import contextlib
import io
import json
import plistlib
import shutil
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ops  # noqa: E402
import store_copy as sc  # noqa: E402
import updater  # noqa: E402
from test_store_copy import Install, tree_digest  # noqa: E402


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
        journal.move("quiescing")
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

    def test_a_second_setup_keeps_the_place_of_a_new_version(self):
        install = Install(self)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        folder, here = install.state / "commands", Path(updater.__file__).parent
        sc.write_command_folder(here, folder, config)
        conf = folder / "update.conf"
        conf.write_text(conf.read_text().replace(str(folder / "package"), "'/invented/new versions'"))
        self.assertEqual(sc.write_command_folder(here, folder, config), "/invented/new versions")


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
        before = tree_digest(install.base)
        copy_id = sc.list_copies(install.backups)[0]["id"]
        with mock.patch.object(sc, "run_restore") as run:
            code, text = self.run_main(install, "store", "restore", copy_id, "#", "puts", "it")
        run.assert_not_called()
        self.assertEqual((code, tree_digest(install.base)), (2, before))
        self.assertIn("# puts it", text)

    def test_setup_says_that_the_folder_for_the_copies_is_not_there(self):
        install = Install(self)
        absent = install.base / "not-there"
        code, text = self.run_main(install, "setup", "--backups", str(absent))
        self.assertEqual(code, 2)
        self.assertIn(f"The folder for the copies, {absent}, is not there", text)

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
