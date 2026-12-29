"""An update the power has cut: what has reached the disk before each step, what the recovery needs and does when the journal is behind, and
the launcher that waits for a disk it may not read. Files, databases, git, the programs of the updater and the launcher are the real ones;
launchd, macOS's windows and the power are stand-ins. Run with `python3 -B -m unittest test_power_cut`."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import legacy_upgrade
import ops
import store_copy as sc
import updater
from test_store_copy import Install, stub_osascript, two_commits, wait_for
from test_updater import Base, Fake

HERE = Path(updater.__file__).parent
PROGRAMS = ("updater.py", "launcher.py", "ops.py", "store_copy.py", "care.py")


@contextlib.contextmanager
def the_disk():
    """What macOS has been told, in order: `("renamed", path)`, and `("flushed", path)` for a flush the device has acknowledged. `os.fsync` is
    none: after a power loss the former file can stand again where a rename had put the new one."""
    told, real = [], {"replace": os.replace, "rename": os.rename, "fcntl": fcntl.fcntl}

    def moved(how):
        def move(source, target, *more, **named):
            real[how](source, target, *more, **named)
            told.append(("renamed", os.path.realpath(target)))
        return move

    def control(fd, command, *more):
        if command == fcntl.F_FULLFSYNC:
            told.append(("flushed", os.path.realpath(real["fcntl"](fd, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0").decode())))
        return real["fcntl"](fd, command, *more)
    with mock.patch.object(os, "replace", moved("replace")), mock.patch.object(os, "rename", moved("rename")), mock.patch.object(fcntl, "fcntl", control):
        yield told


def unsure(told: list) -> list:
    """The renames a power loss could still take back: no flush of their folder came after them."""
    return [path for number, (what, path) in enumerate(told) if what == "renamed" and ("flushed", os.path.dirname(path)) not in told[number:]]


class OnTheDisk(Base):
    def test_every_writer_returns_only_when_its_file_is_on_the_disk(self):
        install = Install(self)
        with the_disk() as told:
            updater.atomic_write(install.base / "a", b"journal")
            sc.write_atomic(install.base / "b", b"pointer")
            legacy_upgrade.atomic(install.base / "c", b"bridge")
            self.assertEqual(install.backup()[0], 0)            # the folder of a copy too: the journal names it
        self.assertEqual(unsure(told), [])
        self.assertIn(("renamed", os.path.realpath(install.copy_folder())), told)

    def test_the_store_is_on_its_disk_before_the_pointer_names_it(self):
        install = Install(self)
        with the_disk() as told:
            sc.write_pointer(install.state, install.ctx().pointer)
        before = told[:told.index(("renamed", os.path.realpath(install.state / sc.POINTER)))]
        for root in install.roots.values():
            self.assertIn(("flushed", os.path.realpath(root)), before)

    def test_what_the_journal_says_is_on_the_disk_before_the_next_step(self):
        test = self

        class Watched(Fake):
            def step(self, name):
                journal = updater.Journal.open(test.config)
                test.assertEqual([path for path in unsure(told) if os.path.basename(path) in (updater.JOURNAL, updater.MARKER)], [], name)
                steps.append((name, journal.state))

            def bootout(self): self.step("bootout"); super().bootout()
            def snapshot(self): self.step("snapshot"); return super().snapshot()
            def run_install(self, *given): self.step("install"); super().run_install(*given)
            def bootstrap(self): self.step("bootstrap"); super().bootstrap()
            def restore_snapshot(self, *given): self.step("restore"); return super().restore_snapshot(*given)
            def resume_work(self): self.step("resume"); super().resume_work()

        package = self.package()
        for ends, wanted in (("done", [("bootout", "quiescing"), ("snapshot", "snapshot"), ("install", "installing"), ("bootstrap", "starting"), ("resume", "done")]),
                             ("rolled_back", [("bootout", "quiescing"), ("snapshot", "snapshot"), ("install", "installing"), ("bootstrap", "starting"),
                                              ("bootout", "rolling_back"), ("restore", "rolling_back"), ("bootstrap", "rolling_back"), ("resume", "rolled_back")])):
            with self.subTest(ends=ends), the_disk() as told:
                steps, self.platform = [], Watched(self.clone)
                if ends != "done":
                    self.platform.check_ok = False
                    self.platform.stores = {"history_head": "h1", "schemas": {"history": "s2"}}
                    subprocess.run(["git", "-C", str(self.clone), "checkout", "-q", "--detach", self.first], check=True)
                self.assertEqual(updater.run_update(package, self.config, self.platform, ends), ends)
                self.assertEqual(steps, wanted)

    def test_the_programs_of_the_recovery_are_on_the_disk_before_the_mark(self):
        kept = self.state / "updates" / "u1"
        kept.mkdir(parents=True)
        for name in PROGRAMS:
            shutil.copyfile(HERE / name, kept / name)           # as Update.command does
        with the_disk() as told:
            self.assertEqual(updater.run_update(self.package(), self.config, self.platform, "u1"), "done")
        mark = told.index(("renamed", os.path.realpath(self.state / updater.MARKER)))
        self.assertEqual({name for name in PROGRAMS if ("flushed", os.path.realpath(kept / name)) not in told[:mark]}, set())


class Checkout(Base):
    """The power goes while git puts the new version's files in place."""

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "-C", str(self.clone), "checkout", "-q", "--detach", self.second], check=True)
        (self.clone / "new.txt").write_text("a file of the new version only")
        for words in (["add", "new.txt"], ["commit", "-qm", "three"]):
            subprocess.run(["git", "-C", str(self.clone), *words], check=True)
        self.second = self.head()
        subprocess.run(["git", "-C", str(self.clone), "checkout", "-q", "--detach", self.first], check=True)
        self.packed = self.package()

    def cut(self):
        """What the disk then holds: files of the new version beside the index and the HEAD of the former one."""
        real = updater.Git.run

        def run(git, *words):
            if words[0] != "checkout" or words[-1] != self.second:
                return real(git, *words)
            (self.clone / "app.txt").write_text("two")
            (self.clone / "new.txt").write_text("a file of the new version only")
            raise KeyboardInterrupt
        with mock.patch.object(updater.Git, "run", run), self.assertRaises(KeyboardInterrupt):
            updater.run_update(self.packed, self.config, self.platform, "u1")

    def code(self):
        return self.head(), (self.clone / "app.txt").read_text(), (self.clone / "new.txt").exists(), updater.Git(self.clone).run("status", "--porcelain")

    def test_the_former_version_comes_back_with_its_own_files_and_the_next_update_passes(self):
        self.cut()
        self.assertEqual(updater.recover(self.config, self.platform), "rolled_back")
        self.assertEqual(self.code(), (self.first, "one", False, ""))
        self.assertEqual(updater.run_update(self.packed, self.config, self.platform, "u2"), "done")
        self.assertEqual(self.code(), (self.second, "two", True, ""))

    def test_what_a_person_has_changed_in_the_code_or_put_beside_it_is_never_deleted(self):
        (self.clone / "new.txt").write_text("of the person")        # git refuses to write over it
        self.assertEqual(updater.run_update(self.packed, self.config, self.platform, "u1"), "rolled_back")
        self.assertEqual((self.head(), (self.clone / "new.txt").read_text()), (self.first, "of the person"))
        (self.clone / "new.txt").unlink()
        (self.clone / "app.txt").write_text("one, corrected here")
        self.assertEqual(updater.run_update(self.packed, self.config, self.platform, "u2"), "rolled_back")
        self.assertEqual((self.head(), (self.clone / "app.txt").read_text()), (self.first, "one, corrected here"))


class CutUpdate(unittest.TestCase):
    """An install whose update has made its copy and was cut, with the journal the disk then has."""

    def cut(self, *states, base=None):
        """`states`: how far the journal has come on the disk."""
        install = self.install = base or Install(self)
        first = two_commits(install.clone)[0]
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
        (install.state / "launcher-config.json").write_text(json.dumps({"clone": str(install.clone), "plist": str(install.plist)}))
        self.config = updater.Config(clone=install.clone, state=install.state, plist=install.plist, reload_agent=False)
        self.journal = updater.Journal(self.config, "u1")
        self.kept = self.journal.path.parent
        self.kept.mkdir(parents=True)
        for name in PROGRAMS:
            shutil.copyfile(HERE / name, self.kept / name)
            shutil.copyfile(HERE / name, install.state / name)
        copy = ops.Ops(install.state).snapshot()
        for name in ("quiescing", "snapshot", *states):
            self.journal.move(name)
        self.journal.save(previous_commit=first, snapshot=copy, generation=copy["generation"])
        self.addCleanup(self.open_the_copies)
        return install

    def close_the_copies(self):
        """As macOS keeps a program from a disk it may not read."""
        (self.install.backups / sc.STORE_FILE).chmod(0)

    def open_the_copies(self):
        with contextlib.suppress(OSError):
            (self.install.backups / sc.STORE_FILE).chmod(0o600)

    def new_version_runs(self):
        """It brings a database to a form the earlier version does not know."""
        db = sqlite3.connect(Path(self.install.roots["data"]) / "sync.sqlite")
        db.execute("CREATE TABLE of_the_new_version (id INTEGER)")
        db.commit()
        db.close()

    def forms(self):
        db = sqlite3.connect(Path(self.install.ctx().roots["data"]) / "sync.sqlite")
        try:
            return {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
        finally:
            db.close()

    def recover(self):
        """As the launcher runs it. -> (what the journal says then, the generation in use)"""
        done = subprocess.run([sys.executable, "-B", str(self.kept / "updater.py"), "recover", "--clone", str(self.install.clone), "--state", str(self.install.state),
                               "--plist", str(self.install.plist), "--no-reload"], capture_output=True, text=True, timeout=300)
        return json.loads(self.journal.path.read_text())["state"], self.install.ctx().pointer["generation"], done.stdout + done.stderr


class Decision(CutUpdate):
    def test_a_store_the_new_version_ran_on_is_replaced_by_the_copy_though_the_journal_is_behind(self):
        self.cut("installing")
        self.new_version_runs()
        self.assertEqual(self.recover()[:2], ("rolled_back", 2))
        self.assertEqual(self.forms(), {"events"})
        self.assertEqual(json.loads(self.journal.path.read_text())["data_source"], "snapshot")

    def test_a_new_file_of_that_version_shows_it_too(self):
        self.cut("installing")
        (Path(self.install.roots["data"]) / "lake").mkdir()
        (Path(self.install.roots["data"]) / "lake" / "state7.db").write_bytes(b"invented")
        self.assertEqual(self.recover()[:2], ("rolled_back", 2))

    def test_a_store_nobody_ran_on_stays_and_the_disk_of_the_copies_is_not_asked_for(self):
        for away in ("missing", "closed"):
            with self.subTest(away=away):
                self.cut("installing")
                (Path(self.install.roots["data"]) / ".DS_Store").write_bytes(b"Finder was here")
                os.utime(self.install.roots["blob"])
                self.close_the_copies() if away == "closed" else (self.install.backups / sc.STORE_FILE).unlink()
                self.assertEqual(self.recover()[:2], ("rolled_back", 1))

    def test_a_recovery_that_needs_the_copy_waits_for_its_disk(self):
        for states, ran in ((("installing", "starting"), False), (("installing",), True)):
            with self.subTest(states=states):
                self.cut(*states)
                ran and self.new_version_runs()
                self.close_the_copies()
                state, generation, said = self.recover()
                self.assertEqual((state, generation, "waiting" in said), (states[-1], 1, True), said)

    def test_an_early_journal_beside_a_begun_installation_brings_the_former_build_back(self):
        self.cut()                                              # on the disk it had come to `snapshot`
        (updater.previous_env_dir(self.config, "u1") / "node_modules").mkdir(parents=True)
        self.assertEqual(self.recover()[0], "rolled_back")
        self.assertTrue((self.install.clone / "node_modules").is_dir())

    def test_a_copy_that_is_back_is_not_written_a_second_time(self):
        self.cut("installing", "starting", "rolling_back")
        before = self.journal.path.read_bytes()
        self.assertEqual(self.recover()[:2], ("rolled_back", 2))
        self.journal.path.write_bytes(before)                   # cut right after the pointer was switched
        (self.install.state / updater.MARKER).write_text("u1")
        self.assertEqual(self.recover()[:2], ("rolled_back", 2))


class Waiting(CutUpdate):
    """The launcher of an install whose copies are on a disk that it may not read."""
    PORT = 8907

    def launch(self) -> Path:
        self.starts, self.asked, self.notices = (self.install.base / name for name in ("starts", "asked", "notices"))
        tools = Path(stub_osascript(self.install.base))
        for name, file in (("launchctl", self.asked), ("osascript", self.notices)):
            (tools / name).write_text(f"#!/bin/sh\necho \"$*\" >> '{file}'\n")
            (tools / name).chmod(0o755)
        server = (f"import socket, time\nopen({str(self.starts)!r}, 'a').write('x')\n"
                  f"with socket.create_server(('127.0.0.1', {self.PORT})):\n    time.sleep(120)")
        child = subprocess.Popen([sys.executable, str(self.install.state / "launcher.py"), "--state", str(self.install.state), "--port", str(self.PORT), "--",
                                  sys.executable, "-c", server], env={**os.environ, "KWIZ_STORE_LOOK_S": "0.1", "PATH": f"{tools}:{os.environ['PATH']}"})
        self.addCleanup(lambda: (child.terminate(), child.wait()))
        return child

    def page(self, path="/"):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{self.PORT}{path}", timeout=5)
        except urllib.error.HTTPError as answer:
            with answer:
                return answer.read().decode()
        except OSError:
            return None

    lines = staticmethod(lambda path: path.read_text().splitlines() if path.exists() else [])

    def test_a_recovery_that_needs_no_copy_is_made_at_once(self):
        self.cut("installing")
        self.close_the_copies()
        self.launch()
        wait_for(self.starts.exists)
        self.assertEqual((json.loads(self.journal.path.read_text())["state"], self.lines(self.asked)), ("rolled_back", []))

    def test_it_says_what_it_waits_for_asks_the_schedule_and_goes_on_when_the_update_is_settled(self):
        self.cut("installing", "starting", "checking")
        self.close_the_copies()
        self.launch()
        wait_for(lambda: self.page() is not None)
        text = self.page()
        self.assertRegex(text, "The last update was cut.*the folder with the copies.*open the file “Состояние” in the folder “Knowledge OS”")
        self.assertNotIn("Allow it again", text)
        self.assertEqual(json.loads(self.page("/configuration/storage")), {"troubles": [], "restart": "by_itself"})     # an open page knows no such role
        wait_for(lambda: self.lines(self.notices))
        time.sleep(1.5)
        # twice, a minute of looks apart, and then no more; one notice
        self.assertEqual(self.lines(self.asked), [f"kickstart gui/{os.getuid()}/com.example.kwiz-test.backup"] * 2)
        self.assertEqual(len(self.lines(self.notices)), 1)
        lock = updater.UpdaterLock(self.install.state)
        self.assertTrue(lock.acquire("recover"))                # another program settles it: it finds the port closed
        wait_for(lambda: self.page() is None, 3)
        self.assertFalse(self.starts.exists())
        self.journal.move("rolling_back")
        time.sleep(1)
        self.assertFalse(self.starts.exists())
        self.journal.move("rolled_back")
        wait_for(self.starts.exists, 5)
        lock.release()
        self.assertFalse((self.install.state / "status.json").exists())

    def test_it_makes_the_recovery_itself_when_it_may_read_the_copies_after_all(self):
        self.cut("installing", "starting")
        self.new_version_runs()
        self.close_the_copies()
        self.launch()
        wait_for(lambda: self.page() is not None)
        self.open_the_copies()
        wait_for(self.starts.exists, 60)
        self.assertEqual((self.install.ctx().pointer["generation"], self.forms()), (2, {"events"}))

    def test_after_a_recovery_that_failed_it_asks_nobody_and_says_who_can(self):
        self.cut("installing", "starting", "rolling_back")
        self.journal.move("rollback_failed", "restore_failed")
        self.close_the_copies()
        self.launch()
        wait_for(lambda: self.page() is not None)
        self.assertRegex(self.page(), "That did not go well. Open the file “Состояние”")
        time.sleep(1.5)
        self.assertEqual((self.lines(self.asked), self.starts.exists()), ([], False))

    def test_the_stores_own_disk_comes_first_and_is_told_at_once(self):
        self.cut("installing", "starting")
        self.close_the_copies()
        mark = Path(self.install.roots["data"]) / sc.STORE_FILE
        content = mark.read_bytes()
        mark.unlink()
        self.launch()
        wait_for(lambda: self.lines(self.notices))
        self.assertIn("is not there", self.page() or "no page")
        self.assertEqual(self.lines(self.asked), [])
        mark.write_bytes(content)
        wait_for(lambda: self.lines(self.asked))


if __name__ == "__main__":
    unittest.main()
