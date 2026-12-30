"""SPEC-329, step 1: copy and restore of an ordinary install, run on invented stores in temporary folders. One small case per rule.
The machine is a stand-in only where it must be (launchd, the port, the server); the files, the databases, `lsof`, the checksums and
the SQLite checks are the real ones. Run with the updater's own Python: `python3 -B -m unittest test_store_copy`."""
from __future__ import annotations

import contextlib
import errno
import hashlib
import io
import json
import os
import plistlib
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The programs under test log to a file of the test, never to the user's own updater log.
os.environ["KWIZ_UPDATER_LOG"] = os.path.join(tempfile.mkdtemp(prefix="kwiz-test-log-"), "updater.log")
import care  # noqa: E402
import launcher  # noqa: E402
import ops  # noqa: E402
import store_copy as sc  # noqa: E402
import updater  # noqa: E402


class Platform:
    """Records what the commands do to the agent; `on_start` is what happens once the app runs."""
    on_start = None

    def __init__(self):
        self.calls = []

    def bootout(self): self.calls.append("bootout")

    def bootstrap(self):
        self.calls.append("bootstrap")
        if self.on_start:
            self.on_start()
        return True


class TestHooks(sc.Hooks):
    """The parts that need launchd, a port and a server; the open-file list is the real `lsof`."""
    answers = True

    def agent_unloaded(self): return True
    def port_closed(self): return True
    def server_answers(self, wait=0, workspaces=None): return self.answers
    def serves(self, roots, wait=0): return True
    def contained(self, commit, within="HEAD"): return commit != "newer"
    def known(self, commit): return commit == "newer"
    def release(self): return "r1"


def stub_osascript(folder: Path) -> str:
    """A folder for PATH whose `osascript` shows nothing: a test never puts a notice on the screen."""
    stub = Path(folder) / "stub-bin" / "osascript"
    stub.parent.mkdir(exist_ok=True)
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    return str(stub.parent)


def wait_for(check, seconds=20.0):
    end = time.time() + seconds
    while not check():
        if time.time() > end:
            raise AssertionError("not reached")
        time.sleep(0.05)


def blob_bytes(text: str) -> bytes:
    return ("invented " + text).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_store(base: Path, name: str, blobs=("alpha", "beta")) -> dict:
    """An invented store: a history and a pipeline database (the real column names this code reads), blobs named by their SHA-256."""
    data = base / name / "data"
    roots = {"data": data, "blob": data / "blobs", "graph": data / "graph"}
    for root in roots.values():
        root.mkdir(parents=True)
    (data / "mdfy-pipeline").mkdir()
    history = sqlite3.connect(data / "sync.sqlite")
    history.execute("CREATE TABLE events (seq_num INTEGER PRIMARY KEY, name TEXT, args TEXT)")
    pipeline = sqlite3.connect(data / "mdfy-pipeline" / "door.sqlite3")
    pipeline.execute("CREATE TABLE items (sha256 TEXT, source TEXT)")
    for text in blobs:
        digest = sha(blob_bytes(text))
        (roots["blob"] / digest).write_bytes(blob_bytes(text))
        history.execute("INSERT INTO events (name, args) VALUES ('v1.FileVersionStarted', ?)", (json.dumps({"contentId": "sha256:" + digest}),))
        pipeline.execute("INSERT INTO items VALUES (?, ?)", (digest, str(roots["blob"] / digest)))
    history.commit(); history.close(); pipeline.commit(); pipeline.close()
    sqlite3.connect(roots["graph"] / "graph.sqlite").close()
    (data / "models.toml").write_text("# invented\n")
    return {role: str(path) for role, path in roots.items()}


def shapes(roots: dict) -> dict:
    found = {}
    for name, path in (("sync.sqlite", Path(roots["data"]) / "sync.sqlite"), ("door.sqlite3", Path(roots["data"]) / "mdfy-pipeline" / "door.sqlite3")):
        db = sqlite3.connect(path)
        found[name] = sc.shape_of(db)
        db.close()
    return found


def tree_digest(root: Path) -> dict:
    return {str(p.relative_to(root)): sha(p.read_bytes()) for p in sorted(Path(root).rglob("*")) if p.is_file()}


class Install:
    """One set-up invented install: roots, a plist, a state folder, a backup folder."""

    def __init__(self, test: unittest.TestCase, name: str = "one", **store):
        self.base = Path(tempfile.mkdtemp(prefix="kwiz-store-test-"))
        test.addCleanup(shutil.rmtree, self.base, True)
        (self.base / "home").mkdir()        # a run of the updater leaves files there for the person
        test.addCleanup(os.environ.__setitem__, "HOME", os.environ["HOME"])
        os.environ["HOME"] = str(self.base / "home")
        self.roots = make_store(self.base, name, **store)
        self.state, self.backups, self.clone = self.base / name / "state", self.base / name / "backups", self.base / name / "clone"
        for folder in (self.state, self.backups, self.clone):
            folder.mkdir(parents=True)
        self.plist = self.base / name / "agent.plist"
        self.plist.write_bytes(plistlib.dumps({"Label": "com.example.kwiz-test", "EnvironmentVariables": {
            "DATA_DIR": self.roots["data"], "BLOB_DIR": self.roots["blob"], "GRAPH_DATA_DIR": self.roots["graph"], "PORT": "8905"}}))
        self.events = []
        named = shapes(self.roots)
        self.patch = mock.patch.object(sc, "named_schemas", lambda clone: named)
        self.patch.start()
        test.addCleanup(self.patch.stop)
        sc.setup_store(self.clone, self.state, self.plist, self.backups, self.emit)
        self.platform = Platform()
        self.hooks = TestHooks(self.state, self.clone, None, None)

    def emit(self, importance, block, **facts):
        self.events.append((importance, block, facts))

    def ctx(self) -> sc.Context:
        return sc.Context(self.state, self.clone)

    def backup(self):
        return sc.run_backup(self.ctx(), self.platform, self.hooks, self.emit)

    def copy_folder(self) -> Path:
        return Path(sc.list_copies(self.backups)[-1]["path"])


class BackupTests(unittest.TestCase):
    def test_a_whole_copy_leaves_the_store_unchanged_and_the_app_running(self):
        install = Install(self)
        before = {role: tree_digest(Path(root)) for role, root in install.roots.items() if role == "data"}
        code, lines = install.backup()
        self.assertEqual(code, 0, lines)
        self.assertEqual(install.platform.calls, ["bootout", "bootstrap"])   # closed, then opened again
        self.assertEqual({role: tree_digest(Path(root)) for role, root in install.roots.items() if role == "data"}, before)
        record = sc.read_copy(install.copy_folder())
        self.assertEqual((record["counts"]["originals_missing"], record["counts"]["originals_damaged"], record["counts"]["originals_checked"]), (0, 0, 2))
        self.assertEqual(sc.verify_copy(install.copy_folder(), record), [])
        last = json.loads((install.state / "last-copy.json").read_text())
        self.assertTrue(last["complete"])
        self.assertIn("COPY_FINISHED", [e[1] for e in install.events])
        self.assertFalse(list(install.backups.glob("*.partial")))

    def test_a_missing_original_makes_a_copy_that_is_named_incomplete(self):
        install = Install(self)
        victim = sha(blob_bytes("alpha"))
        (Path(install.roots["blob"]) / victim).unlink()
        code, lines = install.backup()
        self.assertEqual(code, 3, lines)
        self.assertTrue(any(victim in line for line in lines))
        self.assertFalse(json.loads((install.state / "last-copy.json").read_text())["complete"])
        self.assertEqual(sc.list_copies(install.backups)[0]["originals_missing"], 1)

    def test_an_original_whose_bytes_do_not_match_its_name_is_damaged(self):
        install = Install(self)
        (Path(install.roots["blob"]) / sha(blob_bytes("beta"))).write_bytes(b"other bytes")
        code, _ = install.backup()
        self.assertEqual(code, 3)
        self.assertEqual(sc.read_copy(install.copy_folder())["counts"]["originals_damaged"], 1)

    def test_a_symbolic_link_ends_the_copy_and_the_app_still_starts(self):
        install = Install(self)
        os.symlink("/nonexistent", Path(install.roots["data"]) / "link")
        code, lines = install.backup()
        self.assertEqual(code, 1)
        self.assertIn("symbolic_link", "\n".join(lines))
        self.assertEqual(install.platform.calls, ["bootout", "bootstrap"])
        self.assertEqual(sc.list_copies(install.backups), [])
        self.assertFalse(list(install.backups.glob("*.partial")))

    def test_refusals_before_closing_the_app(self):
        install = Install(self)
        (Path(install.roots["data"]) / sc.STORE_FILE).unlink()
        code, lines = install.backup()
        self.assertEqual((code, install.platform.calls), (2, []))
        self.assertIn("store_missing", lines[0])
        other = Install(self, "two")
        (other.state / "setup.json").unlink()
        self.assertIn("not_set_up", other.backup()[1][0])
        third = Install(self, "three")
        with mock.patch.object(shutil, "disk_usage", return_value=shutil._ntuple_diskusage(10, 10, 0)):
            code, lines = third.backup()
        self.assertEqual((code, third.platform.calls), (2, []))
        self.assertIn("insufficient_space", lines[0])

    def test_a_no_right_before_the_closing_closes_nothing(self):
        install = Install(self)
        for cause in ("graph_running", "tab_open", "app_not_running"):
            install.hooks.last_look = lambda: cause
            code, lines = install.backup()
            self.assertEqual((code, install.platform.calls, sc.list_copies(install.backups)), (2, [], []))
            self.assertTrue(lines[-1].endswith(f"({cause})"), lines)
            self.assertNotIn("did not expect", lines[-1])
        self.assertFalse((install.state / "last-copy.json").exists())
        install.hooks.last_look = lambda: install.platform.calls.append("asked")
        self.assertEqual(install.backup()[0], 0)
        self.assertEqual(install.platform.calls, ["asked", "bootout", "bootstrap"])

    def test_what_another_mac_needs_is_in_the_record_and_no_key_is(self):
        install, planted = Install(self), "invented-key-0f3a"
        document = plistlib.loads(install.plist.read_bytes())
        document["ProgramArguments"] = ["/bin/node", "main.ts", "--token", planted]
        document["EnvironmentVariables"].update(OPENROUTER_API_KEY=planted, INVENTED="x" + planted, KOS_LOCAL_MODELS_ONLY="0", MEMORY_OS_WHISPER_GPU="1",
                                                WHISPER_GPU="2", ALLOWED_HOST="mac.invalid")
        install.plist.write_bytes(plistlib.dumps(document))
        self.assertEqual(install.backup()[0], 0)
        folder = install.copy_folder()
        record = sc.read_copy(folder)
        self.assertEqual(record["home"], str(Path.home()))
        self.assertEqual(record["agent"], {
            "label": "com.example.kwiz-test", "port": 8905,
            "settings": {"ALLOWED_HOST": "mac.invalid", "KOS_LOCAL_MODELS_ONLY": "0", "MEMORY_OS_WHISPER_GPU": "1"},
            "others": ["BLOB_DIR", "DATA_DIR", "GRAPH_DATA_DIR", "INVENTED", "OPENROUTER_API_KEY", "PORT", "WHISPER_GPU"]})
        for path in folder.rglob("*"):
            self.assertFalse(path.is_file() and planted.encode() in path.read_bytes(), path)
        install.plist.write_bytes(b"<plist")                    # a LaunchAgent that cannot be read keeps no copy from being made
        self.assertEqual(install.backup()[0], 0)
        self.assertIsNone(sc.read_copy(install.copy_folder())["agent"])

    def test_a_copy_of_the_earlier_form_is_listed_checked_and_restored(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        folder = install.copy_folder()
        raw = json.dumps({key: value for key, value in sc.read_copy(folder).items() if key not in ("home", "agent")}).encode()
        (folder / sc.COPY_FILE).write_bytes(raw)
        (folder / sc.DIGEST_FILE).write_text(sha(raw))
        self.assertTrue(sc.list_copies(install.backups)[0]["complete"])
        self.assertEqual(sc.verify_copy(folder, sc.read_copy(folder)), [])
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, folder.name, None, None)
        self.assertEqual(code, 0, lines)

    def test_the_log_never_names_the_disk_of_the_copies(self):
        """The person reads the folder in the Terminal; the log is sent to whoever helps him, and has a code."""
        install = Install(self)
        disk = install.base / "Архив дома"
        disk.mkdir()
        self.assertEqual(sc.setup_store(install.clone, install.state, install.plist, disk / "copies", install.emit)["made"], [str(disk / "copies")])
        shutil.rmtree(disk / "copies")
        code, lines = install.backup()
        self.assertEqual((code, str(disk) in lines[0]), (2, True))
        (disk / "copies").mkdir()
        sc.write_atomic(disk / "copies" / sc.STORE_FILE, json.dumps(sc.store_file_content(install.ctx().install, "backup")).encode())
        for number in (5, 28):              # an input or output error, and a full disk
            with mock.patch.object(sc, "copy_one", side_effect=OSError(number, "invented", str(disk / "copies/x.partial/data/a"))):
                self.assertEqual(install.backup()[0], 1)
        with self.assertRaises(sc.Refusal):
            sc.setup_store(install.clone, install.state, install.plist, disk / "away" / "deeper", install.emit)
        shutil.rmtree(disk / "copies")
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, None, None, None)
        self.assertEqual((code, str(disk) in lines[-1]), (2, True))
        said = [facts for _, block, facts in install.events if block in ("COPY_FAILED", "SETUP_REFUSED", "RESTORE_FAILED")]
        self.assertEqual([facts["reason"] for facts in said], ["backup_folder_missing", "io_error", "insufficient_space", "backup_folder_missing", "copies_away"])
        for facts in said:
            self.assertNotIn(str(disk / "copies"), facts["detail"])
            self.assertNotIn(str(disk / "away"), facts["detail"])
            self.assertIn("(the copies)", facts["detail"])
        self.assertEqual(sc.unnamed("x: /Volumes/Архив/a and /Volumes/Архив/copies/b", "/Volumes/Архив/copies"), "x: (the copies)/a and (the copies)/b")

    def test_a_folder_that_goes_away_during_a_look_does_not_end_the_wait(self):
        install, gone = Install(self), FileNotFoundError(2, "No such file or directory")
        hooks = mock.Mock(waits=None, stopped_early=False, gave_up=lambda: False)
        with mock.patch.object(sc.time, "sleep", lambda seconds: None):
            for looks, end in (([gone, [("data/x", "x")], gone, []], None), ([gone, []], None)):
                with self.subTest(looks=len(looks)), mock.patch.object(sc, "schema_differences", side_effect=looks):
                    self.assertEqual(sc.wait_for_schemas(install.ctx().roots, {}, hooks), end)
            with mock.patch.object(sc, "schema_differences", side_effect=gone) as asked, self.assertRaises(FileNotFoundError):
                sc.wait_for_schemas(install.ctx().roots, {}, hooks)     # and a disk that is away is said, and soon
            self.assertEqual(asked.call_count, 10)

    def test_a_program_that_holds_a_store_file_stops_the_copy_by_name(self):
        install = Install(self)
        holder = subprocess.Popen([sys.executable, "-c", "import sys,time; f=open(sys.argv[1],'rb'); time.sleep(60)",
                                   str(Path(install.roots["data"]) / "sync.sqlite")])
        self.addCleanup(lambda: (holder.kill(), holder.wait()))
        time.sleep(0.5)
        try:
            sc.prove_stopped(install.ctx().roots, install.hooks, wait=2.0)
            self.fail("the stop was proved while a program held a file")
        except sc.Refusal as refusal:
            self.assertEqual(refusal.reason, "store_in_use")
            self.assertTrue(refusal.detail)   # the program's name
        # and the whole command: no copy, and the app is started again
        original = sc.prove_stopped
        with mock.patch.object(sc, "prove_stopped", lambda roots, h, wait=60: original(roots, h, wait=1.5)):
            code, lines = install.backup()
        self.assertEqual(code, 1)
        self.assertIn("store_in_use", lines[0])
        self.assertEqual(install.platform.calls[-1], "bootstrap")

    def test_a_list_that_does_not_show_what_the_program_holds_proves_nothing(self):
        install = Install(self)
        install.hooks.open_files = lambda roots: {"ok": False, "others": []}
        code, lines = install.backup()
        self.assertEqual(code, 1)
        self.assertIn("stop_not_proved", lines[0])
        self.assertEqual(install.platform.calls[-1], "bootstrap")

    def test_the_proof_sees_the_store_files_the_updater_holds(self):
        install = Install(self)
        proof = ops.Ops.open_files(None, [r for r in install.roots.values()])
        self.assertTrue(proof["ok"], proof)
        self.assertEqual(proof["others"], [])


def git(folder, *words) -> str:
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com", *words],
                          check=True, capture_output=True, text=True).stdout.strip()


def two_commits(folder) -> tuple:
    git(folder, "init", "-q", "-b", "main")
    git(folder, "commit", "-q", "--allow-empty", "-m", "one")
    first = git(folder, "rev-parse", "HEAD")
    git(folder, "commit", "-q", "--allow-empty", "-m", "two")
    return first, git(folder, "rev-parse", "HEAD")


def without_git(test, folder: Path) -> Path:
    """A Mac without Apple's command line tools, until the test ends: its `git` opens a window that offers them and ends with 1. Gives the
    file that says the window was opened."""
    tools, window = Path(folder) / "clean-mac", Path(folder) / "window-opened"
    tools.mkdir()
    for name, text in (("git", f"touch '{window}'; echo 'xcode-select: note: No developer tools were found, requesting install.' >&2; exit 1"),
                       ("xcode-select", "exit 2"), ("osascript", "exit 0")):
        (tools / name).write_text("#!/bin/sh\n" + text + "\n")
        (tools / name).chmod(0o755)
    for patch in (mock.patch.dict(os.environ, {"PATH": f"{tools}:/bin:/usr/sbin:/sbin"}),
                  mock.patch.object(sc, "APPLE_GIT", str(tools / "git"), create=True),
                  mock.patch.object(sc, "XCODE_SELECT", str(tools / "xcode-select"), create=True),
                  mock.patch.object(sc, "GIT_FOLDERS", (), create=True)):
        patch.start()
        test.addCleanup(patch.stop)
    return window


class GitHooks(TestHooks):
    """The installed code is a real clone, asked with the real git or without one."""
    contained, known, release = sc.Hooks.contained, sc.Hooks.known, sc.Hooks.release


class WithoutGit(unittest.TestCase):
    """A clean Mac: "git did not run" is not "the copy is newer"."""

    def setUp(self):
        self.install = Install(self)
        self.first, self.head = two_commits(self.install.clone)
        self.install.hooks = GitHooks(self.install.state, self.install.clone, None, None)

    def restore(self, folder):
        self.install.platform.calls.clear()
        return sc.run_restore(self.install.ctx(), self.install.platform, self.install.hooks, self.install.emit, None, folder, None)

    def copy_of(self, release) -> Path:
        """The copy with another release in its record."""
        folder = self.install.copy_folder()
        raw = json.dumps({**sc.read_copy(folder), "release": release}).encode()
        (folder / sc.COPY_FILE).write_bytes(raw)
        (folder / sc.DIGEST_FILE).write_text(sha(raw))
        return folder

    def test_a_copy_names_its_release_and_comes_back_when_the_same_version_is_installed(self):
        window = without_git(self, self.install.base)
        self.assertEqual(self.install.backup()[0], 0)
        self.assertEqual(sc.read_copy(self.install.copy_folder())["release"], self.head)
        code, lines = self.restore(self.install.copy_folder())
        self.assertEqual(code, 0, lines)
        self.assertFalse(window.exists())

    def test_a_copy_of_another_version_waits_for_git_and_is_not_called_newer(self):
        self.assertEqual(self.install.backup()[0], 0)
        folder = self.copy_of(self.first)
        window = without_git(self, self.install.base)
        code, lines = self.restore(folder)
        said = "\n".join(lines)
        self.assertEqual((code, self.install.platform.calls), (2, []), said)
        self.assertIn("xcode-select --install", said)
        self.assertIn("(git_missing)", said)
        self.assertNotIn("newer version", said)
        self.assertFalse(window.exists())

    def test_with_git_an_older_copy_comes_back_and_a_broken_clone_is_named(self):
        self.assertEqual(self.install.backup()[0], 0)
        self.assertEqual(self.restore(self.copy_of(self.first))[0], 0)
        folder = self.copy_of(self.first)
        shutil.rmtree(self.install.clone / ".git" / "objects")
        code, lines = self.restore(folder)
        self.assertEqual((code, self.install.platform.calls), (2, []))
        self.assertIn("git_failed", lines[-1])
        self.assertIn(str(self.install.clone), lines[-1])

    def test_a_version_the_clone_does_not_hold_is_not_called_newer(self):
        install, unknown = self.install, "1" * 40
        self.assertEqual(install.backup()[0], 0)
        folder = self.copy_of(unknown)
        by_id = lambda: sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, folder.name, None, None)    # noqa: E731
        self.assertEqual(sc.run_new_store(install.ctx(), install.platform, install.hooks, install.emit)[0], 0)
        pointer = install.ctx().pointer
        sc.write_pointer(install.state, {**pointer, "previous": {**pointer["previous"], "release": unknown}})
        back = lambda: sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)    # noqa: E731
        for command, known, newer in ((by_id, "The version of the app that made this copy is not known here", "copy_newer_than_app"),
                                      (lambda: self.restore(folder), "The version of the app that made this copy is not known here", "copy_newer_than_app"),
                                      (back, "The version of the app that last used the former data is not known here", "former_store_newer")):
            code, lines = command()
            self.assertEqual(code, 2)
            for words in (known, "Put its package back first", unknown):
                self.assertIn(words, lines[-1])
            self.assertNotIn("newer", lines[-1])
        updater_git = lambda commit: git(install.clone, "checkout", "-q", "--detach", commit)    # noqa: E731
        folder = self.copy_of(self.head)
        sc.write_pointer(install.state, {**pointer, "previous": {**pointer["previous"], "release": self.head}})
        updater_git(self.first)                                          # a version that is there and came later is newer
        self.assertIn("(copy_newer_than_app", by_id()[1][-1])
        self.assertIn("(former_store_newer", back()[1][-1])

    def test_a_release_the_clone_does_not_hold_keeps_no_way_out_of_a_store_shut(self):
        # The app's folder was lost and downloaded again; its last update had come as a package whose commit is nowhere else.
        (self.install.state / sc.RELEASE).write_text(json.dumps({"commit": "2" * 40}))
        self.assertEqual(self.install.backup()[0], 0)
        code, lines = sc.run_new_store(self.install.ctx(), self.install.platform, self.install.hooks, self.install.emit)
        self.assertEqual(code, 0, lines)
        code, lines = sc.run_back(self.install.ctx(), self.install.platform, self.install.hooks, self.install.emit)
        self.assertEqual(code, 0, lines)
        code, lines = self.restore(self.install.copy_folder())
        self.assertEqual(code, 0, lines)
        self.assertFalse(sc.contains_commit(self.install.clone, self.first, "2" * 40))

    def test_a_git_that_does_not_run_gives_way_to_the_next_one_and_a_hanging_one_is_no_answer(self):
        # Apple's with broken tools behind it ends with 1 for every question, though `xcode-select -p` is content.
        tools, brew = self.install.base / "broken", self.install.base / "brew"
        for folder, text in ((tools, "echo 'xcrun: error: invalid active developer path' >&2; exit 1"), (brew, f'exec {sc.git_program()} "$@"')):
            folder.mkdir()
            (folder / "git").write_text("#!/bin/sh\n" + text + "\n")
            (folder / "git").chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{tools}:/bin"}), mock.patch.object(sc, "GIT_FOLDERS", (str(brew),)):
            self.assertEqual(sc.git_program(), str(brew / "git"))
            self.assertTrue(sc.contains_commit(self.install.clone, self.first))
            (brew / "git").unlink()
            with self.assertRaises(sc.Refusal) as caught:
                sc.contains_commit(self.install.clone, self.first)
            self.assertEqual(caught.exception.reason, "git_missing")
            (brew / "git").write_text('#!/bin/sh\n[ "$1" = --version ] || exec sleep 20\n')
            (brew / "git").chmod(0o755)
            began = time.monotonic()
            with mock.patch.object(sc, "GIT_WAIT_S", 1, create=True), self.assertRaises(sc.Refusal) as caught:
                sc.contains_commit(self.install.clone, self.first)
            self.assertEqual(caught.exception.reason, "git_failed")
            self.assertLess(time.monotonic() - began, 10)

    def test_the_commit_is_read_from_packed_references_and_from_a_linked_worktree(self):
        git(self.install.clone, "pack-refs", "--all")
        linked = self.install.base / "linked"
        git(self.install.clone, "worktree", "add", "-q", "-b", "other", str(linked), self.first)
        without_git(self, self.install.base)
        self.assertEqual((sc.installed_commit(self.install.clone), sc.installed_commit(linked), sc.installed_commit(self.install.base)),
                         (self.head, self.first, None))

    def test_the_launcher_names_the_release_that_runs_and_opens_no_window(self):
        window = without_git(self, self.install.base)
        (self.install.state / "launcher-config.json").write_text(json.dumps({"clone": str(self.install.clone)}))
        (self.install.state / "release.json").write_text(json.dumps({"commit": self.first, "manifest_digest": "d"}))
        self.assertEqual(launcher.read_release(self.install.state), {"commit": self.head})
        self.assertFalse(window.exists())


class RestoreTests(unittest.TestCase):
    def prepared(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        return install

    def test_restore_by_id_writes_new_folders_and_keeps_the_old_ones(self):
        install = self.prepared()
        old = {role: tree_digest(Path(root)) for role, root in install.roots.items() if role == "data"}
        copy_id = sc.list_copies(install.backups)[0]["id"]
        before_copy = tree_digest(install.copy_folder())
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None)
        self.assertEqual(code, 0, lines)
        pointer = json.loads((install.state / "generation.json").read_text())
        self.assertEqual(pointer["generation"], 2)
        new = pointer["roots"]
        self.assertTrue(new["data"].endswith("knowledge-os-g2"))
        self.assertEqual(Path(new["blob"]), Path(new["data"]) / "blobs")       # a root inside another keeps its place
        self.assertEqual({role: tree_digest(Path(root)) for role, root in install.roots.items() if role == "data"}, old)   # nothing deleted
        self.assertEqual(tree_digest(install.copy_folder()), before_copy)       # the copy is only read
        store = json.loads((Path(new["data"]) / sc.STORE_FILE).read_text())
        self.assertEqual(store, sc.store_file_content(install.ctx().install, "data"))
        db = sqlite3.connect(Path(new["data"]) / "mdfy-pipeline" / "door.sqlite3")
        sources = [row[0] for row in db.execute("SELECT source FROM items")]
        self.assertTrue(all(s.startswith(new["blob"] + "/") for s in sources), sources)
        self.assertFalse((install.state / "intake-paused").exists())            # the pause of the check has ended
        self.assertFalse((install.state / "update-incomplete").exists())

    def test_back_returns_to_the_former_store_and_a_second_back_returns_again(self):
        install = self.prepared()
        first = install.roots["data"]
        sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        second = install.ctx().roots["data"]
        self.assertEqual(sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)[0], 0)
        self.assertEqual(install.ctx().roots["data"], first)
        self.assertEqual(sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)[0], 0)
        self.assertEqual(install.ctx().roots["data"], second)

    def test_from_a_copy_of_another_install_reads_it_only_and_skips_the_id_lookup(self):
        first = Install(self, "one")
        self.assertEqual(first.backup()[0], 0)
        folder = first.copy_folder()
        before = tree_digest(folder)
        second = Install(self, "two", blobs=("gamma",))
        self.assertEqual(sc.list_copies(second.backups), [])   # the ID is not in this install's folder
        code, lines = sc.run_restore(second.ctx(), second.platform, second.hooks, second.emit, None, folder, None)
        self.assertEqual(code, 0, lines)
        self.assertTrue(any("originals missing 0" in line for line in lines))   # printed before, since no list was shown
        self.assertEqual(tree_digest(folder), before)
        new = second.ctx().roots
        self.assertIn(str(second.base), new["data"])             # beside the second install's roots
        self.assertEqual(json.loads((Path(new["data"]) / sc.STORE_FILE).read_text())["install"], second.ctx().install)   # this install's own file
        self.assertTrue((Path(new["blob"]) / sha(blob_bytes("alpha"))).is_file())

    def test_a_damaged_copy_is_refused_with_its_first_path_and_nothing_is_written(self):
        install = self.prepared()
        folder = install.copy_folder()
        victim = folder / "blob" / sha(blob_bytes("alpha"))
        victim.write_bytes(b"rotten")
        (folder / "data" / ".DS_Store").write_bytes(b"x")
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, install.ctx().roots and sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual(code, 2, lines)
        self.assertIn("copy_damaged", lines[-1])
        self.assertIn("blob/" + victim.name, lines[-1])
        self.assertFalse(list(install.base.rglob("knowledge-os-g2")))
        self.assertEqual(install.platform.calls.count("bootout"), 1)   # only the backup's

    def test_a_file_the_copy_does_not_name_is_named_and_left_out(self):
        install = self.prepared()
        (install.copy_folder() / "data" / ".DS_Store").write_bytes(b"x")
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual(code, 0, lines)
        self.assertTrue(any(".DS_Store" in line for line in lines))
        self.assertFalse((Path(install.ctx().roots["data"]) / ".DS_Store").exists())

    def test_a_copy_of_a_newer_release_is_refused(self):
        install = self.prepared()
        folder = install.copy_folder()
        record_path = folder / "copy.json"
        record = json.loads(record_path.read_text()); record["release"] = "newer"
        raw = json.dumps(record, indent=1, sort_keys=True).encode()
        record_path.write_bytes(raw)
        (folder / "copy.json.sha256").write_text(hashlib.sha256(raw).hexdigest())
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual(code, 2)
        self.assertIn("copy_newer_than_app", lines[-1])

    def test_a_failed_check_puts_the_pointer_back_and_the_app_starts_on_the_former_store(self):
        install = self.prepared()
        install.hooks.answers = False
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual(code, 1)
        self.assertIn("restore_check_failed", lines[-1])
        self.assertTrue(any("on the former store again" in line for line in lines))
        self.assertEqual(install.ctx().pointer["generation"], 1)
        self.assertEqual(install.platform.calls[-1], "bootstrap")
        self.assertFalse((install.state / "update-incomplete").exists())

    def test_recovery_before_the_switch_drops_it_and_after_the_switch_puts_the_pointer_back(self):
        install = self.prepared()
        former = install.ctx().pointer
        text = (install.state / "generation.json").read_text()
        other = dict(former, generation=5, roots=make_store(install.base, "moved"))
        cut = {"kind": "restore", "command": "restore", "former": text, "pointer": other, "events": 2, "closes_update": None}
        for name, stage, expected in (("x", "prepared", "dropped"), ("y", "switched", "reverted")):
            sc._write_entry(install.state, name, dict(cut, stage=stage))
            (install.state / "update-incomplete").write_text("restore-" + name)
            if stage == "switched":
                sc.write_pointer(install.state, other)
            self.assertEqual(sc.recover_restore(install.state, name, install.platform, install.emit), {"stage": expected, "left": None})
            self.assertEqual(install.ctx().pointer, former)
            self.assertFalse((install.state / "update-incomplete").exists())

    def test_a_restore_that_did_not_close_a_failed_update_leaves_it_open_and_the_app_paused(self):
        install = self.prepared()
        marker, pause = install.state / "update-incomplete", install.state / "intake-paused"
        for stage, open_again in (("switched", True), ("prepared", True), ("done", False)):
            with self.subTest(stage):
                sc._write_entry(install.state, "x", {"kind": "restore", "command": "restore", "stage": stage, "closes_update": "u1", "events": 2,
                                                     "former": (install.state / "generation.json").read_text(), "pointer": install.ctx().pointer})
                marker.write_text("restore-x")
                pause.touch() if stage != "prepared" else pause.unlink(missing_ok=True)    # it is set just before the switch
                sc.settle(install.state, "x", install.emit)
                # While the update is open its copy can still be returned: nothing a server took in now would stay (UpdatePause.ts).
                self.assertEqual((marker.exists() and marker.read_text(), pause.exists()), ("u1", True) if open_again else (False, False))

    def test_a_new_store_is_empty_beside_the_old_one_and_deletes_nothing(self):
        install = self.prepared()
        before = tree_digest(Path(install.roots["data"]))
        code, lines = sc.run_new_store(install.ctx(), install.platform, install.hooks, install.emit)
        self.assertEqual(code, 0, lines)
        new = install.ctx().roots
        self.assertEqual(sorted(p.name for p in Path(new["data"]).iterdir()), sorted(["models.toml", sc.STORE_FILE, "blobs", "graph"]))
        self.assertEqual(tree_digest(Path(install.roots["data"])), before)
        self.assertFalse((install.state / "last-copy.json").exists())

    def test_the_list_names_each_copy_and_never_a_partial_one(self):
        install = self.prepared()
        (install.backups / "20200101T000000-aaaaaa.partial").mkdir()
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, None, None, None)
        self.assertEqual((code, len(lines)), (0, 1), lines)
        self.assertNotIn("partial", lines[0])


class ByThePage(unittest.TestCase):
    """`store restore <ID> --auto --over-pages` and `store back --auto --over-pages`, as the agent's look runs them (care.py, SPEC-361)."""

    def setUp(self):
        self.install = install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        self.copy = sc.list_copies(install.backups)[0]["id"]
        install.platform.calls.clear()
        self.work = {"clients": 3, "graph": False}
        install.platform._label = lambda: "com.example.kwiz-test"
        install.platform._agent = lambda: "pid = 7"
        install.platform.client_count = mock.Mock(return_value=3)
        for patch in (mock.patch.object(updater, "MacPlatform", lambda config: install.platform), mock.patch.object(sc, "Hooks", TestHooks),
                      mock.patch.object(care, "at_work", self.asked)):
            patch.start()
            self.addCleanup(patch.stop)

    def asked(self, config, roots):
        self.install.platform.calls.append("asked")
        self.assertFalse((self.install.state / sc.MARKER).exists())
        return self.work

    def store(self, *words):
        """`(exit code, what was said)`"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = updater.main(["store", *words, "--clone", str(self.install.clone), "--state", str(self.install.state), "--plist", str(self.install.plist)])
        return code, out.getvalue()

    def entries(self):
        found = [json.loads(path.read_text()) for path in (self.install.state / sc.RESTORES).glob("*.json")]
        return sorted((entry["command"], entry["copy"], entry["stage"], entry["pointer"]["generation"]) for entry in found)

    def test_a_restore_and_the_way_back_over_open_pages(self):
        install, first = self.install, self.install.roots["data"]
        history = sqlite3.connect(Path(first) / "sync.sqlite")
        history.execute("INSERT INTO events (name, args) VALUES ('invented', '{}')")        # after the copy
        history.commit(); history.close()
        before = tree_digest(Path(first))
        code, said = self.store("restore", self.copy, "--auto", "--over-pages")
        self.assertEqual((code, install.platform.calls), (0, ["asked", "bootout", "bootstrap"]), said)
        second = install.ctx().roots["data"]
        self.assertEqual((sc.events_in(install.ctx().roots), tree_digest(Path(first))), (2, before))        # the former folders are untouched
        self.assertEqual(self.entries(), [("restore", self.copy, "done", 2)])
        self.assertFalse((install.state / sc.MARKER).exists())
        install.platform.calls.clear()
        code, said = self.store("back", "--auto", "--over-pages")
        self.assertEqual((code, install.platform.calls), (0, ["asked", "bootout", "bootstrap"]), said)
        self.assertEqual((install.ctx().roots["data"], sc.events_in(install.ctx().roots)), (first, 3))
        self.assertTrue(Path(second).is_dir())
        self.assertEqual(self.entries(), [("back", None, "done", 3), ("restore", self.copy, "done", 2)])
        install.platform.client_count.assert_not_called()           # nobody waits for closed tabs

    def test_what_has_begun_meanwhile_closes_nothing(self):
        self.assertEqual(self.store("restore", self.copy, "--auto", "--over-pages")[0], 0)      # so that there is a way back
        pointer, folders = sc.pointer_text(self.install.state), sorted(path.name for path in self.install.base.rglob("knowledge-os-g*"))
        for work, over, reason in (({"clients": 0, "graph": True}, True, "graph_running"), (None, True, "app_not_running"), ({"clients": 1, "graph": False}, False, "tab_open")):
            for words in (("restore", self.copy), ("back",)):
                with self.subTest(reason=reason, words=words):
                    self.work = work
                    self.install.platform.calls.clear()
                    code, said = self.store(*words, "--auto", *(["--over-pages"] if over else []))
                    self.assertEqual((code, self.install.platform.calls), (2, ["asked"]), said)
                    self.assertTrue(said.strip().endswith(f"({reason})"), said)
        self.assertEqual((sc.pointer_text(self.install.state), sorted(path.name for path in self.install.base.rglob("knowledge-os-g*"))), (pointer, folders))
        self.assertEqual(len(self.entries()), 1)
        self.assertFalse((self.install.state / sc.MARKER).exists())

    def test_without_the_word_a_person_is_waited_for_as_before(self):
        with mock.patch.object(updater, "wait_for_clients") as waits:
            code, said = self.store("restore", self.copy)
        self.assertEqual((code, waits.call_count, self.install.platform.calls), (0, 1, ["bootout", "bootstrap"]), said)
        self.assertIn("close every Knowledge OS tab", said)

    def test_a_damaged_copy_is_found_before_anything_is_asked(self):
        next(path for path in (self.install.copy_folder() / "blob").iterdir()).write_bytes(b"rotten")
        code, said = self.store("restore", self.copy, "--auto", "--over-pages")
        self.assertEqual((code, self.install.platform.calls), (2, []))
        self.assertTrue(said.strip().endswith("(copy_damaged)"), said)         # the code that care.py reads

    def test_the_words_of_the_status_when_a_switch_cannot_be_settled(self):
        """The page sends the person there. A full disk ends in a sentence and not in a traceback."""
        with mock.patch.object(sc, "settle", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.store("restore", self.copy, "--auto", "--over-pages")[0], 1)
            self.assertTrue((self.install.state / sc.MARKER).exists())
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(updater.main(["status", "--words", "--clone", str(self.install.clone), "--state", str(self.install.state), "--plist", str(self.install.plist)]), 0)
        self.assertEqual(out.getvalue().splitlines()[-1], care.NOT_RESTORED)


class ReviewFixTests(unittest.TestCase):
    def cut_after_the_switch(self, install, work=0) -> dict:
        """What a kill during the check leaves: marker, entry, the pointer on the new store, and `work` events entered there since."""
        former, text = install.ctx().pointer, (install.state / "generation.json").read_text()
        new = dict(former, generation=2, roots=make_store(install.base, "new"), previous={"generation": 1, "roots": former["roots"], "release": "r1"}, release="r1")
        for role, root in new["roots"].items():
            (Path(root) / sc.STORE_FILE).write_text(json.dumps(sc.store_file_content(former["install"], role)))
        sc._write_entry(install.state, "x", {"kind": "restore", "command": "restore", "stage": "switched", "former": text, "pointer": new,
                                             "events": sc.events_in(new["roots"]), "closes_update": None})
        (install.state / "update-incomplete").write_text("restore-x")
        sc.write_pointer(install.state, new)
        db = sqlite3.connect(Path(new["roots"]["data"]) / "sync.sqlite")
        db.executemany("INSERT INTO events (name, args) VALUES (?, ?)", [("note", "{}")] * work)
        db.commit(); db.close()
        return new

    def launch(self, install, port="8907"):
        """One start of the launcher, as at a login; true when it started the server."""
        started = install.base / "started"
        started.unlink(missing_ok=True)
        subprocess.run([sys.executable, str(Path(launcher.__file__)), "--state", str(install.state), "--port", port, "--",
                        sys.executable, "-c", f"import pathlib; pathlib.Path({str(started)!r}).write_text('started')"],
                       env=dict(os.environ, KWIZ_STORE_LOOK_S="0.2", PATH=stub_osascript(install.base) + ":" + os.environ["PATH"]), capture_output=True, timeout=30)
        return started.exists()

    def test_a_restore_cut_by_a_kill_is_recovered_by_the_launcher_at_login(self):
        install = Install(self)
        former = install.ctx().pointer
        self.cut_after_the_switch(install)
        self.assertTrue(self.launch(install))
        self.assertEqual(install.ctx().pointer, former)
        self.assertFalse((install.state / "update-incomplete").exists())

    def test_work_entered_in_a_store_whose_switch_is_undone_is_named_and_back_opens_it(self):
        install = Install(self)
        first = install.ctx().roots
        new = self.cut_after_the_switch(install, work=1)
        self.assertTrue(self.launch(install))
        self.assertEqual(install.ctx().roots, first)                       # the former store serves, as the specification says
        said = " ".join(sc.notices(install.state))
        self.assertIn(new["roots"]["data"], said)
        self.assertIn("store back", said)
        code, lines = sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)
        self.assertEqual((code, install.ctx().roots), (0, new["roots"]), lines)

    def undone(self, install, cut: bool, command=sc.run_restore):
        """A second switch, undone after the app has written its own first events into the store: by a check that fails, or by a kill during it."""
        class Cut(BaseException):
            pass

        def answers(wait=0, workspaces=None):
            db = sqlite3.connect(Path(install.ctx().roots["data"]) / "sync.sqlite")
            db.execute("INSERT INTO events (name, args) VALUES ('own', '{}')")
            db.commit(); db.close()
            if cut:
                raise Cut
            return False
        words = (sc.list_copies(install.backups)[0]["id"], None, None) if command is sc.run_restore else ()
        with mock.patch.object(install.hooks, "server_answers", answers):
            if not cut:
                code, lines = command(install.ctx(), install.platform, install.hooks, install.emit, *words)
                self.assertEqual(code, 1, lines)
                return "\n".join(lines)
            self.assertRaises(Cut, command, install.ctx(), install.platform, install.hooks, install.emit, *words)
        self.assertTrue(self.launch(install))
        return ""

    def test_a_restore_that_is_undone_leaves_the_way_back_to_the_library_from_before_the_last_one(self):
        for cut in (False, True):
            with self.subTest(cut=cut):
                install = Install(self)
                self.assertEqual(install.backup()[0], 0)
                own = install.ctx().roots               # what the person has worked in
                sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
                former = install.ctx().pointer
                said = self.undone(install, cut)
                pointer = install.ctx().pointer
                self.assertEqual((pointer["generation"], pointer["roots"], pointer["previous"]), (2, former["roots"], former["previous"]))
                failed = str(install.base / "one" / "knowledge-os-g3")
                self.assertEqual(pointer["left"], {"roots": mock.ANY, "changes": 1, "why": "failed_restore", "at": mock.ANY, "earlier": own})
                self.assertEqual(pointer["left"]["roots"]["data"], failed)
                named = "\n".join(sc.notices(install.state))
                for text in (named, *([] if cut else [said])):
                    self.assertIn("only in " + failed, text)
                    self.assertIn("`store back` does not open that store: it opens the one in " + own["data"], text)
                    self.assertNotIn("`store back` opens that store", text)
                self.assertEqual(sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)[0], 0)
                self.assertEqual(install.ctx().roots, own)

    def test_the_other_switches_that_are_undone_keep_their_store_as_the_former_one(self):
        """A way back, a new store, and the restore that settles a failed update: that one runs the code from before it, which may not know the pause."""
        for command in (sc.run_back, sc.run_new_store):
            with self.subTest(command=command.__name__):
                install = Install(self)
                self.assertEqual(install.backup()[0], 0)
                sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
                self.undone(install, False, command)
                pointer = install.ctx().pointer
                self.assertEqual((pointer["generation"], pointer["previous"]["generation"], pointer["previous"]["roots"], pointer["left"]["why"]),
                                 (2, 3, pointer["left"]["roots"], "undone"))
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        new, text = make_store(install.base, "new"), sc.pointer_text(install.state)
        sc._write_entry(install.state, "x", {"kind": "restore", "command": "restore", "stage": "switched", "former": text, "events": 0, "closes_update": "u1",
                                             "pointer": {**install.ctx().pointer, "generation": 3, "roots": new, "previous": None}})
        sc.settle(install.state, "x", install.emit)
        self.assertEqual((install.ctx().pointer["previous"]["roots"], install.ctx().pointer["left"]["why"]), (new, "undone"))

    def test_a_recovery_acts_on_the_entry_the_marker_names_and_on_no_older_one(self):
        install = Install(self)
        self.cut_after_the_switch(install)                                 # an old entry that was never closed
        now = install.ctx().pointer
        folder = install.state / "updates" / "u1"
        folder.mkdir(parents=True)
        (folder / "journal.json").write_text(json.dumps({"update_id": "u1", "state": "snapshot", "previous_commit": None, "snapshot": None, "history": []}))
        (install.state / "update-incomplete").write_text("u1")
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        self.assertEqual(updater.recover(config, mock.Mock()), "abandoned")
        self.assertEqual(install.ctx().pointer, now)

    def test_ctrl_c_in_the_check_puts_the_former_store_back_at_once(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        former = install.ctx().pointer
        install.hooks.server_answers = lambda *a, **k: os.kill(os.getpid(), signal.SIGINT) or time.sleep(5)
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual((code, lines[-1]), (1, sc.sentence("interrupted")))
        self.assertEqual(install.ctx().pointer, former)
        self.assertEqual(install.platform.calls[-2:], ["bootout", "bootstrap"])
        self.assertFalse((install.state / "update-incomplete").exists())

    def test_a_passed_check_whose_record_cannot_be_written_closes_the_app_before_the_former_store_is_back(self):
        """Else the app would go on writing into folders that nothing names any more. The disk is full for one write alone."""
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        former, whole, failed = install.ctx().pointer, sc._write_entry, []
        install.platform.calls.clear()

        def full_once(state, name, entry):
            if entry["stage"] == "done" and not failed:
                failed.append(name)
                raise OSError(errno.ENOSPC, "No space left on device")
            whole(state, name, entry)
        with mock.patch.object(sc, "_write_entry", full_once):
            code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual((code, len(failed)), (1, 1))
        self.assertEqual(install.platform.calls, ["bootout", "bootstrap", "bootout", "bootstrap"])
        self.assertEqual(install.ctx().pointer, former)
        self.assertTrue(any("on the former store again" in line for line in lines), lines)
        self.assertFalse((install.state / "update-incomplete").exists())

    def test_a_switch_that_has_ended_is_not_called_undone_when_its_last_steps_need_a_second_try(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        whole, tried = sc.settle, []

        def second_time(state, name, emit):
            tried.append(name)
            if len(tried) == 1:
                raise OSError(errno.EIO, "Input/output error")
            return whole(state, name, emit)
        with mock.patch.object(sc, "settle", second_time):
            code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual((code, len(tried), install.ctx().pointer["generation"]), (0, 2, 2), lines)
        self.assertEqual(install.platform.calls[-1], "bootstrap")
        self.assertFalse((install.state / "update-incomplete").exists() or (install.state / "intake-paused").exists())

    def test_a_ctrl_c_while_the_app_is_closing_counts_only_once_it_is_closed_so_that_it_can_be_started_again(self):
        """launchd still names an agent that is on its way out: a start at that moment would find it there and do nothing."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / "loaded").touch()
        (folder / "launchctl").write_text("""#!/bin/sh
cd "$(dirname "$0")"
case "$1" in
  print) [ -f loaded ] && echo "	pid = 1";;
  bootout) echo out >> asked; (sleep 1; rm -f loaded) >/dev/null 2>&1 & ;;
  bootstrap) echo in >> asked; touch loaded;;
esac
""")
        (folder / "launchctl").chmod(0o755)
        mac = updater.MacPlatform(updater.Config(clone=folder, state=folder, plist=folder / "agent.plist"))
        with mock.patch.dict(os.environ, {"PATH": f"{folder}:/usr/bin:/bin"}), mock.patch.object(mac, "_label", return_value="com.example.t"), \
             mock.patch.object(updater, "_missing_histories", return_value=[]), sc.Interrupts():
            timer = threading.Timer(0.4, os.kill, (os.getpid(), signal.SIGINT))
            timer.start()
            with self.assertRaises(KeyboardInterrupt):
                mac.bootout()
            self.assertFalse((folder / "loaded").exists())
            self.assertTrue(mac.bootstrap())
        self.assertEqual(((folder / "asked").read_text().split(), (folder / "loaded").exists()), (["out", "in"], True))

    def test_what_cannot_be_ended_now_is_said_as_it_is(self):
        """The disk stays full: the marker stays, and which library is in use depends on what the entry on the disk says."""
        whole, full = sc.settle, OSError(errno.ENOSPC, "No space left on device")

        def back_but_not_ended(state, name, emit):
            whole(state, name, emit)
            (state / "update-incomplete").touch()          # its removal is what failed
            raise full
        for passes, settle, words, generation in ((True, full, "the switch has ended and the new store is in use", 2),
                                                  (False, full, "the former store could not be put back now", 2),
                                                  (False, back_but_not_ended, "the former store is in use, but this command could not be ended", 1)):
            with self.subTest(words=words):
                install = Install(self)
                self.assertEqual(install.backup()[0], 0)
                install.hooks.answers = passes
                with mock.patch.object(sc, "settle", side_effect=settle):
                    code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
                self.assertEqual((code, install.ctx().pointer["generation"], (install.state / "update-incomplete").exists()), (1, generation, True))
                self.assertEqual(len([line for line in lines if words in line]), 1, lines)
                self.assertEqual(install.platform.calls[-1], "bootstrap")
        install = Install(self)         # and with a record of the folders that could not be read before either
        self.assertEqual(install.backup()[0], 0)
        copy = sc.list_copies(install.backups)[0]["id"]
        (install.state / "generation.json").write_text("{")
        install.hooks.answers = False
        with mock.patch.object(sc, "settle", side_effect=back_but_not_ended):
            code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy, None, None)
        self.assertEqual((code, (install.state / "generation.json").read_text()), (1, "{"), lines)
        self.assertEqual([line for line in lines if "the former store is in use" in line], [], lines)
        self.assertEqual(len([line for line in lines if "as it was before, unreadable, and this command could not be ended" in line]), 1, lines)

    def test_a_switch_whose_record_cannot_be_written_leaves_the_version_of_the_last_update_as_it_was(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        installed, whole = json.dumps({"commit": "newer", "manifest_digest": "d"}), sc._write_entry
        (install.state / "release.json").write_text(installed)
        install.hooks.contained = lambda commit, within="HEAD": commit != "newer" or within == "newer"

        def full(state, name, entry):
            if entry["stage"] == "switched":
                raise OSError(errno.ENOSPC, "No space left on device")
            whole(state, name, entry)
        with mock.patch.object(sc, "_write_entry", full):
            code, _ = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual((code, install.ctx().pointer["generation"], (install.state / "release.json").read_text()), (1, 1, installed))

    def test_back_cut_after_the_switch_began_ends_1_as_a_restore_does(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        with mock.patch.object(sc, "_write_entry", side_effect=KeyboardInterrupt):
            code, _ = sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)
        self.assertEqual(code, 1)

    def test_every_code_has_a_plain_sentence_with_the_code_in_brackets(self):
        self.assertEqual(sc.sentence("copy_newer_than_app", "abc"),
                         "This copy was made by a newer version of the app. Update the app first, then restore it. (copy_newer_than_app: abc)")
        self.assertEqual(sc.sentence("place_missing", "/Volumes/Disk"),
                         "/Volumes/Disk is not there. Connect its disk, or name another place with --to and a folder. (place_missing)")
        source = "".join((Path(sc.__file__).parent / name).read_text() for name in ("store_copy.py", "updater.py", "launcher.py"))
        codes = set(re.findall(r'(?:Refusal|CopyError|Refused|refuse|sentence|plain)\("([a-z_]+)"', source))
        self.assertGreater(len(codes), 30)
        self.assertEqual([code for code in sorted(codes) if code not in sc.MESSAGES and code.split("_")[0] not in sc.MESSAGES], [])

    def test_after_the_code_was_put_back_by_hand_the_newer_store_is_not_opened_by_it(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        (install.state / "release.json").write_text(json.dumps({"commit": "newer", "manifest_digest": "d"}))       # the last update's
        install.hooks.contained = lambda commit, within="HEAD": commit != "newer" or within == "newer"
        copy_id = sc.list_copies(install.backups)[0]["id"]
        install.hooks.answers = False
        self.assertEqual(sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None)[0], 1)
        self.assertEqual(json.loads((install.state / "release.json").read_text())["commit"], "newer")               # undone, for the next try
        install.hooks.answers = True
        self.assertEqual(sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None)[0], 0)
        self.assertEqual(json.loads((install.state / "release.json").read_text())["commit"], "r1")                  # what the page shows
        code, lines = sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)
        self.assertEqual((code, lines), (2, [sc.sentence("former_store_newer", "newer")]))

    def test_the_launcher_beside_a_command_that_died_undoes_the_switch_at_once(self):
        install = Install(self)
        former = install.ctx().pointer
        self.cut_after_the_switch(install)
        lock = updater.UpdaterLock(install.state)
        self.assertTrue(lock.acquire("store"))                             # the command, still alive, has started the app
        seen = install.base / "seen"
        server = f"import os, time\nopen({str(seen)!r}, 'a').write(os.environ['DATA_DIR'] + chr(10))\ntime.sleep(60)"
        child = subprocess.Popen([sys.executable, str(Path(launcher.__file__)), "--state", str(install.state), "--port", "8907", "--",
                                  sys.executable, "-c", server], env=dict(os.environ, PATH=stub_osascript(install.base) + ":" + os.environ["PATH"]))
        self.addCleanup(lambda: (child.terminate(), child.wait()))
        wait_for(lambda: seen.exists() and len(seen.read_text().splitlines()) == 1)
        time.sleep(2.5)
        self.assertEqual(len(seen.read_text().splitlines()), 1)            # beside a live command nothing is undone
        lock.release()
        wait_for(lambda: len(seen.read_text().splitlines()) == 2)
        self.assertEqual(seen.read_text().splitlines()[1], former["roots"]["data"])
        self.assertEqual(install.ctx().pointer, former)

    def test_a_restore_repairs_a_pointer_that_cannot_be_read(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        first = install.ctx().roots
        (install.state / "generation.json").write_text('{"generation": 1, "ki')
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual(code, 0, lines)
        pointer = install.ctx().pointer
        self.assertEqual((pointer["generation"], pointer["previous"]["roots"]), (2, first))     # the store used last is still reachable
        self.assertTrue(pointer["roots"]["data"].endswith("knowledge-os-g2"))

    def test_an_undone_repair_leaves_the_pointer_unreadable_and_starts_no_older_store(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        (install.state / "generation.json").write_text('{"generation": 1, "ki')
        install.hooks.answers = False
        code, _ = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual((code, (install.state / "generation.json").read_text()), (1, '{"generation": 1, "ki'))

    def test_setup_run_again_changes_the_backup_folder_and_not_the_store_in_use(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        moved = install.ctx().pointer
        disk = install.base / "another-disk"; disk.mkdir()
        done = sc.setup_store(install.clone, install.state, install.plist, disk, install.emit)
        self.assertEqual((done["roots"], install.ctx().pointer, install.ctx().backups), (moved["roots"], moved, disk))
        self.assertEqual(install.backup()[0], 0)

    def test_the_folder_of_another_install_a_persons_folder_and_a_watched_folder_are_left_alone(self):
        install, other = Install(self), Install(self, "two")
        mark = (install.backups / sc.STORE_FILE).read_text()
        fresh = other.base / "fresh"; fresh.mkdir()
        with self.assertRaises(sc.Refusal) as caught:
            sc.setup_store(other.clone, fresh, other.plist, install.backups, other.emit)
        self.assertEqual((caught.exception.reason, caught.exception.detail), ("backup_folder_unsuitable", "other_install"))
        self.assertEqual((install.backups / sc.STORE_FILE).read_text(), mark)
        (install.backups / "Film.partial").mkdir()
        (install.backups / "Film.partial" / "mine.txt").write_text("a person's file")
        (install.backups / "20200101T000000-aaaaaa.partial").mkdir()
        self.assertEqual(install.backup()[0], 0)
        self.assertEqual([p.name for p in install.backups.glob("*.partial")], ["Film.partial"])
        (Path(install.roots["data"]) / "watched-folders.json").write_text(json.dumps({"folders": [
            {"folderId": "f", "path": str(install.base / "watched"), "directory": None, "asked": True}]}))
        inside = install.base / "watched" / "copies"; inside.mkdir(parents=True)
        with self.assertRaises(sc.Refusal) as caught:
            sc.setup_store(install.clone, install.state, install.plist, inside, install.emit)
        self.assertEqual(caught.exception.detail, "backup_overlap")

    def test_a_restore_says_what_comes_back_before_the_app_is_closed(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        install.platform.calls.clear()
        said = []
        sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None,
                       talk=sc.Talk(lambda line: said.append((line, bool(install.platform.calls)))))
        before = " ".join(line for line, closed in said if not closed)
        for words in ("originals missing 0", "uploads", "consents withdrawn", "deleted", "watched folders"):
            self.assertIn(words, before)

    def test_a_folder_that_cannot_be_listed_and_a_full_disk_end_in_a_sentence_with_the_app_started(self):
        install = Install(self)
        locked = Path(install.roots["data"]) / "workspaces" / "w1"
        locked.mkdir(parents=True)
        (locked / "note.md").write_text("x")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)
        code, lines = install.backup()
        self.assertEqual((code, sc.sentence("folder_unreadable", str(locked)) in lines), (1, True))
        os.chmod(locked, 0o755)
        with mock.patch.object(sc, "copy_one", side_effect=OSError(28, "No space left on device")):
            code, lines = install.backup()
        self.assertEqual((code, sc.sentence("insufficient_space", "the disk filled up") in lines, install.platform.calls[-1]), (1, True, "bootstrap"))
        self.assertEqual(sc.list_copies(install.backups), [])

    def test_two_workspaces_are_copied_restored_and_both_are_asked(self):
        install = Install(self)
        data = Path(install.roots["data"])
        second = data / "workspaces" / "w2"
        shutil.copytree(data / "mdfy-pipeline", second / "mdfy-pipeline")
        shutil.copy(data / "sync.sqlite", second / "sync.sqlite")
        shutil.copytree(install.roots["blob"], second / "blobs", ignore=lambda *_: [sc.STORE_FILE])
        (data / "workspaces.json").write_text(json.dumps({"workspaces": [{"id": "w2", "name": "second", "settings": {"X": str(second / "graph")}}]}))
        self.assertEqual(install.backup()[0], 0)
        self.assertEqual(sc.read_copy(install.copy_folder())["history_heads"], {"-": 2, "w2": 2})
        asked = []
        install.hooks.server_answers = lambda wait=0, workspaces=None: asked.append(workspaces) or True
        self.assertEqual(sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)[0], 0)
        self.assertEqual(asked, [["w2"]])
        new = Path(install.ctx().roots["data"])
        self.assertEqual(json.loads((new / "workspaces.json").read_text())["workspaces"][0]["settings"]["X"], str(new / "workspaces" / "w2" / "graph"))

    def test_a_restore_can_be_run_again_after_a_failed_or_cut_one(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        copy_id = sc.list_copies(install.backups)[0]["id"]
        install.hooks.answers = False
        self.assertEqual(sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None)[0], 1)
        install.hooks.answers = True
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None)
        self.assertEqual(code, 0, lines)
        self.assertTrue(install.ctx().roots["data"].endswith("knowledge-os-g3"))      # g2 is the failed attempt's: kept, not used

    def test_the_check_never_passes_by_asking_nothing_and_a_history_behind_the_copy_fails_it(self):
        self.assertFalse(sc.Hooks(Path("."), Path("."), None, None).server_answers(1))
        install = Install(self)
        record = {"history_heads": {"-": 99}}
        self.assertEqual(sc.check_store(install.ctx(), install.hooks, install.ctx().roots, record), (False, "history_behind"))
        self.assertEqual(sc.check_store(install.ctx(), install.hooks, install.ctx().roots, {"history_heads": {"-": 2}}), (True, None))

    def later_schema(self):
        """An install whose code names a later shape for the pipeline's database than its store and its copy have, and the app that writes it
        two seconds after it has answered, when the test lets it."""
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        sc.named_schemas(None)["door.sqlite3"] = sc.shape_of(self.migrated(sqlite3.connect(":memory:"), "CREATE TABLE items (sha256 TEXT, source TEXT)"))
        return install, sc.list_copies(install.backups)[0]["id"]

    def migrated(self, db, *first):
        for statement in (*first, "ALTER TABLE items ADD COLUMN reading INTEGER"):
            db.execute(statement)
        db.commit()
        return db

    def test_the_check_waits_for_the_app_to_bring_the_data_to_its_version(self):
        install, copy_id = self.later_schema()
        lines, begun = [], []

        def migrate():
            self.migrated(sqlite3.connect(Path(install.ctx().roots["data"]) / "mdfy-pipeline/door.sqlite3")).close()

        def start():
            begun.append(threading.Timer(2, migrate))
            begun[-1].start()
        install.platform.on_start = start
        install.hooks.waits = sc.Waits(lines.append)
        code, said = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None)
        begun[-1].join()
        self.assertEqual((code, install.ctx().pointer["generation"]), (0, 2), said)
        self.assertEqual(len([line for line in lines if "waiting for the app to bring the data to its version" in line]), 1, lines)
        code, said = sc.run_back(install.ctx(), install.platform, install.hooks, install.emit)          # the store from before has the earlier shape too
        begun[-1].join()
        self.assertEqual((code, install.ctx().roots["data"]), (0, install.roots["data"]), said)

    def test_data_that_never_reaches_the_version_fail_the_check_and_the_former_store_comes_back(self):
        install, copy_id = self.later_schema()
        for stopped in (False, True):       # the time is over; the launcher has given up long before
            install.platform.on_start = (lambda: (install.state / "status.json").write_text(json.dumps({"stopped": True}))) if stopped else None
            install.events.clear()
            began = time.monotonic()
            with self.subTest(stopped=stopped), mock.patch.object(sc, "CHECK_WAIT_S", 600.0 if stopped else 2.0):
                code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None)
                failed = [facts for _, block, facts in install.events if block == "RESTORE_FAILED"][-1]
                self.assertEqual((code, failed["reason"], failed["detail"]), (1, "restore_check_failed", "schema:data/mdfy-pipeline/door.sqlite3"))
                self.assertEqual((install.ctx().pointer or {"generation": 1})["generation"], 1)
                self.assertTrue(any("the app is on the former store again" in line for line in lines), lines)
                self.assertGreater(time.monotonic() - began, 0 if stopped else 2)
                self.assertLess(time.monotonic() - began, 60)

    def test_a_database_that_is_not_one_ends_the_copy_with_integrity_failed(self):
        install = Install(self)
        (Path(install.roots["data"]) / "upload-names.sqlite").write_bytes(b"this is not a database" * 100)
        code, lines = install.backup()
        self.assertEqual(code, 1)
        self.assertIn("integrity_failed", "\n".join(lines))
        self.assertEqual(sc.list_copies(install.backups), [])


MODELS = """
version = 1
[providers.cloud]                         # the forms of docs/deployment.md
base_url = "https://models.example.com/v1#part"
key = { file = "%(file)s", var = "CLOUD_KEY" }
[providers.proxy]
key = { keychain = { service = "KWIZ models", account = "proxy, \\"second\\"" } }
[providers.agent]
key = { env = "AGENT_KEY" }
[providers.nobody]
key = { file = "%(unused)s", var = "UNUSED" }
[providers.speech]
weights = "%(weights)s"
[jobs.read_pages]
use = ["cloud:vendor/model"]
[jobs.answer]
use = [
  "proxy:small",   # a comment between
  "cloud:vendor/model",
]
[jobs.harness_generate]
use = ["agent:big"]
[jobs.recognize_speech]
use = ["speech"]
"""


def security_stub(test, folder: Path, found: str) -> Path:
    """`security` that finds only the item of the service `found`, and keeps what it was asked: never the user's own Keychain."""
    program, asked = Path(folder) / "security", Path(folder) / "security-asked"
    program.write_text(f"#!/bin/sh\necho \"$@\" >> '{asked}'\n[ \"$3\" = '{found}' ]\n")
    program.chmod(0o755)
    patch = mock.patch.object(sc, "SECURITY", str(program), create=True)
    patch.start()
    test.addCleanup(patch.stop)
    return asked


class ModelKeys(unittest.TestCase):
    """A copy names where every key is, and a restore says which of them this Mac does not have. A value is never shown."""

    def setUp(self):
        self.install = Install(self)
        self.data, self.base = Path(self.install.roots["data"]), self.install.base
        self.second = self.data / "workspaces" / "w2"
        shutil.copytree(self.data / "mdfy-pipeline", self.second / "mdfy-pipeline")
        shutil.copy(self.data / "sync.sqlite", self.second / "sync.sqlite")
        shutil.copytree(self.install.roots["blob"], self.second / "blobs", ignore=lambda *_: [sc.STORE_FILE])
        (self.data / "workspaces.json").write_text(json.dumps({"workspaces": [{"id": "w2", "name": "Second"}]}))
        self.key, self.own = self.base / "keys.env", self.base / "own keys.env"
        self.names = {"file": self.key, "unused": self.base / "unused.env", "weights": self.base / "speech.bin"}
        (self.data / "models.toml").write_text(MODELS % self.names)
        (self.second / "models.toml").write_text(f"[providers.own.key]\nfile = '{self.own}'\nvar = \"OWN\"\n[jobs.embed]\nuse = [\"own:e\"]\n")
        self.asked = security_stub(self, self.base, "none")

    def test_a_copy_names_the_keys_of_every_workspace_in_every_documented_form(self):
        self.assertEqual(self.install.backup()[0], 0)
        kept = [item for item in sc.read_copy(self.install.copy_folder())["kept_apart"] if "workspace" in item]
        self.assertEqual(kept, [
            {"kind": "key_file", "workspace": "-", "provider": "cloud", "path": str(self.key), "name": "CLOUD_KEY", "jobs": ["answer", "read_pages"]},
            {"kind": "keychain_item", "workspace": "-", "provider": "proxy", "jobs": ["answer"]},
            {"kind": "environment", "workspace": "-", "provider": "agent", "name": "AGENT_KEY", "jobs": ["harness_generate"]},
            {"kind": "key_file", "workspace": "-", "provider": "nobody", "path": str(self.base / "unused.env"), "name": "UNUSED", "jobs": []},
            {"kind": "weights_file", "workspace": "-", "provider": "speech", "path": str(self.base / "speech.bin"), "jobs": ["recognize_speech"]},
            {"kind": "key_file", "workspace": "w2", "provider": "own", "path": str(self.own), "name": "OWN", "jobs": ["embed"]}])

    def test_a_key_typed_where_a_name_belongs_is_neither_stored_nor_said(self):
        # Each value is an invented key at the place of a name, in the forms such keys have: with hyphens, or of letters, digits and underscores.
        for key in ("sk-invented-0a1B2c3D4e5F", "gsk_invented0a1B2c3D4e5F"):
            for number, provider in enumerate((f'key = {{ env = "{key}" }}', f'key = {{ file = "{self.key}", var = "{key}" }}', f'key = {{ file = "{key}", var = "ONE" }}',
                                               f'key = {{ keychain = {{ service = "{key}", account = "one" }} }}', f'key = {{ keychain = {{ service = "one", account = "{key}" }} }}',
                                               f'key = "{key}"', f'weights = "{key}"', None)):
                name = "one" if provider else f'"{key}"'
                with self.subTest(key=key, provider=provider):
                    (self.data / "models.toml").write_text(f'[providers.{name}]\n{provider or "key = 7"}\n[jobs.embed]\nuse = ["{name.strip(chr(34))}:m"]\n[jobs."{key}"]\nuse = ["one:m"]\n')
                    self.assertNotIn(key, json.dumps(sc.kept_apart(self.install.roots, None)))
                    said = "\n".join(sc.absent_lines(self.data, {}))
                    self.assertNotIn(key, said)
                    self.assertEqual(len([line for line in said.splitlines() if "main workspace" in line and "embed" in line and "models.toml" in line]), 1, said)
                    if number in (2, 5, 7) or number < 2 and "-" in key:
                        self.assertIn("the key reference of " + ("the provider one" if provider else "a provider whose name is not valid either") + " is not valid", said)

    def test_a_backup_says_where_a_key_may_stand_in_plain_text_and_never_repeats_it(self):
        key = "sk-invented-0a1B2c3D4e5F"
        self.assertNotIn("plain text", "\n".join(self.install.backup()[1]))
        for path, provider in ((self.data / "models.toml", "cloud"), (self.second / "models.toml", "own")):
            path.write_text(f'[providers.{provider}]\nkey = "{key}"\n[providers.good]\nkey = {{ env = "ONE" }}\n[jobs.embed]\nuse = ["{provider}:m"]\n')
        code, lines = self.install.backup()
        said, copy = [line for line in lines if "plain text" in line], self.install.copy_folder()
        self.assertEqual((code, len(said)), (0, 2), lines)
        for line, path, provider in zip(said, (self.data / "models.toml", self.second / "models.toml"), ("cloud", "own")):
            for words in (f"the key reference of the provider {provider} in {path} is not valid", f"the copy {copy.name}", "make a new copy"):
                self.assertIn(words, line)
        self.assertNotIn(key, "\n".join(lines))
        self.assertEqual((copy / "data" / "models.toml").read_bytes(), (self.data / "models.toml").read_bytes())      # copied as it is
        self.assertEqual(sc.last_copy_keys(self.install.state), said)                                                # Update says it too

    def restored(self) -> str:
        self.assertEqual(self.install.backup()[0], 0)
        code, lines = sc.run_restore(self.install.ctx(), self.install.platform, self.install.hooks, self.install.emit, sc.list_copies(self.install.backups)[-1]["id"], None, None)
        self.assertEqual(code, 0, lines)
        said = "\n".join(lines)
        return said[said.index("restored into generation"):]

    def test_after_a_restore_each_missing_key_is_named_with_its_place_and_its_jobs(self):
        self.key.write_text("OTHER=secret-value\n")
        self.key.chmod(0o600)
        said = self.restored().splitlines()
        self.assertNotIn("secret-value", "\n".join(said))
        line = lambda *words: [text for text in said if all(word in text for word in words)]   # noqa: E731
        self.assertEqual(len(line("main workspace", str(self.key), "CLOUD_KEY", "answer, read_pages")), 1, said)
        self.assertEqual(len(line("main workspace", "Keychain", "the provider proxy", "answer", "/models.toml")), 1, said)
        self.assertEqual(len(line("main workspace", "AGENT_KEY", "harness_generate")), 1, said)
        self.assertEqual(len(line("Second", str(self.own), "embed")), 1, said)
        self.assertEqual(len(line("main workspace", str(self.base / "speech.bin"))), 1, said)
        self.assertEqual(line("unused.env"), [])         # no job waits for it
        self.assertNotIn("-w", self.asked.read_text().split())     # the Keychain is never asked for a value

    def test_after_a_restore_with_every_key_in_its_place_nothing_is_said(self):
        for path, name in ((self.key, "CLOUD_KEY"), (self.own, "OWN")):
            path.write_text(f"{name}=secret-value\n")
            path.chmod(0o600)
        self.names["weights"].write_bytes(b"w")
        document = plistlib.loads(self.install.plist.read_bytes())
        document["EnvironmentVariables"]["AGENT_KEY"] = "secret-value"
        self.install.plist.write_bytes(plistlib.dumps(document))
        security_stub(self, self.base, "KWIZ models")
        self.assertNotIn("models.toml", self.restored())
        self.own.chmod(0o644)
        said = self.restored()
        self.assertIn(str(self.own), said)
        self.assertIn("600", said)
        self.own.chmod(0o600)
        self.own.write_text("OWN=\nOWN=late\n")        # the pipeline takes the first line of the name
        said = self.restored()
        self.assertIn(f"{self.own} has no line OWN=...", said)
        self.assertIn("the jobs then go on by themselves", said)

    def test_a_path_inside_the_old_folders_is_named_for_every_workspace(self):
        inside = self.second / "own.env"
        (self.second / "models.toml").write_text(f"[providers.own]\nkey = {{ file = \"{inside}\", var = \"OWN\" }}\n")
        self.assertIn(f"a path inside the old folders in {self.install_new('w2')}: {inside}", self.restored())

    def install_new(self, workspace) -> str:
        generation = self.install.ctx().next_generation()
        return str(Path(sc.new_roots_for(self.install.roots, generation, None)[1]["data"]) / "workspaces" / workspace / "models.toml")

    def test_the_reader_for_an_older_python_reads_what_the_newer_one_reads(self):
        example = (Path(sc.__file__).resolve().parents[2] / "docs" / "models.example.toml").read_text()
        for text in (example, MODELS % self.names, "a.b = 'c'\n[[x]]\ny = [1, [true, -0.5], {z = \"\\u0416\\n\"}]\n[[x]]\n[x.\"q r\"]\nk = 1_000\n"):
            own = sc.read_plain_toml(text)
            try:
                import tomllib
            except ImportError:
                continue
            self.assertEqual(own, tomllib.loads(text))
        self.assertEqual(sc.read_plain_toml(example)["providers"]["openrouter"]["key"]["var"], "OPENROUTER_API_KEY")
        for broken in ("a = ", "a = \"b", "[a", "a = 1 2", "a = [1", "a = {b = 1", "a = 1\na = 2"):
            with self.assertRaises(ValueError):
                sc.read_plain_toml(broken)


class DamagedCopies(unittest.TestCase):
    def test_a_copy_with_a_damaged_record_is_listed_as_damaged_and_never_restored(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        folder = install.copy_folder()
        (folder / sc.COPY_FILE).write_text((folder / sc.COPY_FILE).read_text().replace('"complete": true', '"complete": false'))
        (install.backups / "Films").mkdir()                                         # a person's folder is not a copy
        gone = install.backups / "20200101T000000-aaaaaa"; gone.mkdir()              # a copy whose record is gone
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, None, None, None)
        self.assertEqual((code, len(lines)), (0, 2), lines)
        self.assertTrue(all("DAMAGED" in line for line in lines), lines)
        self.assertEqual([copy["reason"] for copy in sc.list_copies(install.backups)], ["copy_damaged"] * 2)
        self.assertIn(folder.name, lines[1])
        calls = list(install.platform.calls)
        for name, reason in ((folder.name, "(copy_damaged)"), (gone.name, "(copy_unreadable: copy.json)")):
            code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, name, None, None)
            self.assertEqual((code, install.platform.calls), (2, calls))
            self.assertIn(reason, lines[-1])

    def test_a_folder_of_copies_that_is_away_is_not_an_empty_one(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        folder = install.copy_folder()
        marker = (install.backups / sc.STORE_FILE).read_bytes()

        def refused():
            calls = list(install.platform.calls)
            for name in (None, folder.name):
                code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, name, None, None)
                self.assertEqual((code, install.platform.calls), (2, calls), lines)
                self.assertIn(f"The folder for the copies, {install.backups}, is not there", lines[-1])
        (install.backups / sc.STORE_FILE).write_bytes(marker.replace(install.ctx().install.encode(), b"another"))        # another disk of the same name
        refused()
        away = install.backups.rename(install.base / "away")
        refused()
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, None, away / folder.name, None)
        self.assertEqual(code, 0, lines)

    def test_copies_whose_folder_has_lost_its_store_file_are_still_there(self):
        for spoil in (Path.unlink, lambda mark: mark.write_text("{")):
            install = Install(self)
            ask = lambda name: sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, name, None, None)     # noqa: E731
            self.assertEqual(install.backup()[0], 0)
            name = install.copy_folder().name
            spoil(install.backups / sc.STORE_FILE)
            code, lines = ask(None)
            self.assertEqual((code, len(lines), lines[0].split()[0]), (0, 1, name), lines)
            code, lines = ask(name)
            self.assertEqual(code, 0, lines)
        install = Install(self)
        (install.backups / sc.STORE_FILE).unlink()                               # an empty folder where the disk should be
        said = ask(None)[1][-1]
        self.assertIn(f"{install.backups}, is not there", said)
        self.assertNotIn("setup", said)             # another folder for the copies would only hide the ones there are
        self.assertIn("`store restore --from`", said)

    def closed(self, folder: Path) -> Path:
        """A folder that this user may not enter, as a disk's own `.Spotlight-V100`. Before Python 3.14 `Path.exists` raises inside one."""
        folder.mkdir(exist_ok=True)
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        return folder

    def test_a_folder_of_the_disk_that_nobody_may_enter_is_passed_over(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        self.closed(install.backups / ".Spotlight-V100")
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, None, None, None)
        self.assertEqual((code, len(lines)), (0, 1), lines)
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, lines[0].split()[0], None, None)
        self.assertEqual(code, 0, lines)

    def test_a_former_store_or_a_new_place_that_nobody_may_enter_breaks_no_command(self):
        install = Install(self)
        shut = self.closed(install.base / "shut")
        away = {"data": str(shut / "data"), "blob": str(shut / "data/blobs"), "graph": str(shut / "data/graph")}
        (install.state / "restores").mkdir()
        (install.state / "restores" / "r1.json").write_text(json.dumps({"stage": "dropped", "command": "restore", "changes": None, "pointer": {"roots": away}}))
        self.assertEqual(sc.notices(install.state), [])
        self.assertEqual(sc.backup_folder_problem(shut / "copies", install.roots, install.state, install.clone), "backup_folder_missing")
        self.assertEqual(sc.backup_folder_problem(shut, install.roots, install.state, install.clone), "backup_folder_missing")
        self.assertEqual(install.backup()[0], 0)
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, install.copy_folder().name, None, shut / "there")
        self.assertEqual(code, 2)
        self.assertIn(f"{shut}/there is not there.", lines[-1])
        sc.write_atomic(install.state / sc.STORES, json.dumps({"format": 1, "stores": [{"generation": 1, "roots": away}, {"generation": 2, "roots": install.roots}]}).encode())
        code, lines = sc.run_new_store(install.ctx(), install.platform, install.hooks, install.emit)
        self.assertEqual(code, 0, lines)

    def test_a_copy_that_cannot_be_read_now_is_not_called_damaged(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        folder = install.copy_folder()
        listed = lambda *which: sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, *(which or (None,)), None, None)[1][-1]     # noqa: E731
        folder.chmod(0)
        try:
            self.assertEqual(sc.list_copies(install.backups)[0]["reason"], "copy_not_read")
            for said in (listed(), listed(folder.name)):
                self.assertIn("Permission denied", said)
                self.assertNotIn("damaged", said.lower())
        finally:
            folder.chmod(0o700)
        self.assertIn("originals missing 0", listed())
        self.assertIsNone(sc.list_copies(install.backups)[0]["reason"])
        raw = json.dumps({**sc.read_copy(folder), "format": 2}).encode()       # written whole, by a version that is not here yet
        (folder / sc.COPY_FILE).write_bytes(raw)
        (folder / sc.DIGEST_FILE).write_text(sha(raw))
        self.assertEqual(sc.list_copies(install.backups)[0]["reason"], "copy_of_another_form")
        for said in (listed(), listed(folder.name)):
            self.assertIn("another version of the app", said)
            self.assertNotIn("damaged", said.lower())


class SetupTests(unittest.TestCase):
    def setup_in(self, install_kwargs=None, plist_env=None, shapes_differ=False):
        base = Path(tempfile.mkdtemp(prefix="kwiz-setup-test-")); self.addCleanup(shutil.rmtree, base, True)
        roots = make_store(base, "x")
        env = {"DATA_DIR": roots["data"], "BLOB_DIR": roots["blob"], "GRAPH_DATA_DIR": roots["graph"], **(plist_env or {})}
        env = {k: v for k, v in env.items() if v is not None}
        plist = base / "a.plist"; plist.write_bytes(plistlib.dumps({"Label": "com.example.t", "EnvironmentVariables": env}))
        (base / "b").mkdir(); (base / "s").mkdir()
        wanted = shapes(roots)
        if shapes_differ:
            wanted["sync.sqlite"] = "0" * 64
        with mock.patch.object(sc, "named_schemas", lambda clone: wanted):
            try:
                return base, sc.setup_store(base / "c", base / "s", plist, base / "b", lambda *a, **k: None), None
            except sc.Refusal as refusal:
                return base, None, refusal

    def test_setup_writes_the_store_files_the_pointer_and_the_copy_folders_file(self):
        base, done, refusal = self.setup_in()
        self.assertIsNone(refusal)
        for role, root in done["roots"].items():
            self.assertEqual(json.loads((Path(root) / sc.STORE_FILE).read_text()), sc.store_file_content(done["install"], role))
        self.assertEqual(json.loads((base / "b" / sc.STORE_FILE).read_text())["install"], done["install"])
        self.assertEqual(json.loads((base / "s" / "generation.json").read_text())["roots"], done["roots"])

    def test_setup_refuses_before_any_change(self):
        for env, reason in (({"KWIZ_PROFILE": "/x"}, "protected_profile"), ({"DATA_DIR": None}, "data_dir_not_set")):
            base, done, refusal = self.setup_in(plist_env=env)
            self.assertEqual(refusal.reason, reason)
            self.assertFalse((base / "s" / "generation.json").exists())
        base, done, refusal = self.setup_in(plist_env={"DATA_DIR": "/nonexistent-invented", "BLOB_DIR": "/nonexistent-invented/b", "GRAPH_DATA_DIR": "/nonexistent-invented/g"})
        self.assertEqual(refusal.reason, "app_never_started")
        base, done, refusal = self.setup_in(shapes_differ=True)
        self.assertEqual(refusal.reason, "store_from_earlier_build")
        self.assertTrue(refusal.detail.startswith("data/sync.sqlite"))
        self.assertFalse((Path(base / "x" / "data") / sc.STORE_FILE).exists())

    def fresh(self, prepare=lambda base, roots: None, backups="b") -> tuple:
        base = Path(tempfile.mkdtemp(prefix="kwiz-setup-test-")); self.addCleanup(shutil.rmtree, base, True)
        roots = make_store(base, "x")
        plist = base / "a.plist"
        plist.write_bytes(plistlib.dumps({"Label": "com.example.t", "EnvironmentVariables": {"DATA_DIR": roots["data"], "BLOB_DIR": roots["blob"], "GRAPH_DATA_DIR": roots["graph"]}}))
        named = shapes(roots)
        prepare(base, roots)
        with mock.patch.object(sc, "named_schemas", lambda clone: named):
            try:
                return base, roots, sc.setup_store(base / "c", base / "s", plist, base / backups, lambda *a, **k: None), None
            except sc.Refusal as refusal:
                return base, roots, None, refusal

    def test_a_graph_that_has_not_run_yet_gets_its_folder_and_a_lost_folder_is_named(self):
        base, roots, done, refusal = self.fresh(lambda base, roots: shutil.rmtree(roots["graph"]) or (base / "b").mkdir())
        self.assertIsNone(refusal)
        self.assertTrue((Path(roots["graph"]) / sc.STORE_FILE).is_file())
        base, roots, done, refusal = self.fresh(lambda base, roots: shutil.rmtree(roots["blob"]) or (base / "b").mkdir())
        self.assertEqual((refusal.reason, refusal.detail), ("store_missing", roots["blob"]))      # the server makes it at every start
        self.assertFalse((base / "s").exists())
        base, roots, done, refusal = self.fresh(lambda base, roots: shutil.rmtree(roots["data"]) or (base / "b").mkdir())
        self.assertIn(roots["data"], sc.sentence(refusal.reason, refusal.detail))

    def test_a_setup_cut_at_any_file_it_writes_ends_well_when_it_is_run_again(self):
        # A graph that has not run yet has no folder. The cut comes before each file in turn, and the last run is not cut.
        for number in range(12):
            written, real = [], sc.write_atomic

            def write(path, *rest, **options):
                if len(written) == number:
                    raise KeyboardInterrupt
                written.append(path)
                return real(path, *rest, **options)
            base = Path(tempfile.mkdtemp(prefix="kwiz-setup-test-")); self.addCleanup(shutil.rmtree, base, True)
            roots = make_store(base, "x")
            named = shapes(roots)
            shutil.rmtree(roots["graph"])
            plist = base / "a.plist"
            plist.write_bytes(plistlib.dumps({"Label": "com.example.t", "EnvironmentVariables": {"DATA_DIR": roots["data"]}}))
            again = lambda: sc.setup_store(base / "c", base / "s", plist, base / "b", lambda *a, **k: None)      # noqa: E731
            with mock.patch.object(sc, "named_schemas", lambda clone: named):
                try:
                    with mock.patch.object(sc, "write_atomic", write):
                        again()
                    break
                except KeyboardInterrupt:
                    pass
                self.assertEqual(again()["roots"]["graph"], roots["graph"], number)
            self.assertTrue((Path(roots["graph"]) / sc.STORE_FILE).is_file() and (base / "s/setup.json").is_file(), number)
        self.assertGreater(number, 5)

    def test_setup_makes_the_backup_folder_and_never_the_place_of_a_disk_that_is_away(self):
        base, roots, done, refusal = self.fresh()
        self.assertIsNone(refusal)
        self.assertEqual((json.loads((base / "b" / sc.STORE_FILE).read_text())["install"], done["made"]), (done["install"], [str(base / "b")]))
        base, roots, done, refusal = self.fresh(backups="disk/copies")
        self.assertEqual((refusal.reason, (base / "disk").exists(), (base / "s").exists()), ("backup_folder_missing", False, False))
        base, roots, done, refusal = self.fresh(backups="x/data/copies")
        self.assertEqual((refusal.reason, (base / "x" / "data" / "copies").exists()), ("backup_folder_unsuitable", False))

    def test_the_products_own_files_are_known(self):
        found = {"data": {"files": ["enrich-again-mcp.sqlite3", "operations/diagnostics.jsonl", "mine.txt"]}, "graph": {"files": ["graph.lock"]}}
        self.assertEqual(sc.unknown_files(found), ["data/mine.txt"])

    def test_a_backup_folder_inside_a_root_is_unsuitable(self):
        base = Path(tempfile.mkdtemp(prefix="kwiz-setup-test-")); self.addCleanup(shutil.rmtree, base, True)
        roots = make_store(base, "x")
        inside = Path(roots["data"]) / "copies"; inside.mkdir()
        self.assertEqual(sc.backup_folder_problem(inside, roots, base / "s", base / "c"), "backup_overlap")
        self.assertEqual(sc.backup_folder_problem(base, roots, base / "s", base / "c"), "backup_overlap")   # a root lies inside it
        self.assertEqual(sc.backup_folder_problem(base / "missing", roots, base / "s", base / "c"), "backup_folder_missing")


class CleanlyClosed(unittest.TestCase):
    def test_a_database_whose_server_closed_it_and_left_no_wal_is_read(self):
        base = Path(tempfile.mkdtemp(prefix="kwiz-store-test-"))
        self.addCleanup(shutil.rmtree, base, True)
        path = base / "sync.sqlite"
        db = sqlite3.connect(path)
        db.execute("PRAGMA journal_mode=WAL"); db.execute("CREATE TABLE events (a)"); db.commit(); db.close()
        for ending in ("-wal", "-shm"):      # the server's own SQLite removes them; that of macOS keeps them
            path.with_name(path.name + ending).unlink(missing_ok=True)
        for open_it in (sc.open_live, ops.connect_ro):
            db = open_it(path)
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
            db.close()


class Names(unittest.TestCase):
    def test_a_folder_typed_in_one_unicode_form_and_kept_in_the_other_is_one_folder(self):
        import unicodedata
        install = Install(self)
        base = install.base.resolve()
        kept, typed = (unicodedata.normalize(form, str(base / "Мой диск")) for form in ("NFD", "NFC"))
        self.assertNotEqual(kept, typed)
        Path(kept, "data", "графй").mkdir(parents=True)
        (Path(kept) / "data" / sc.STORE_FILE).write_text("{}")
        history = Path(kept) / "data" / "sync.sqlite"
        history.write_text("x")
        self.assertIn(unicodedata.normalize("NFD", "Мой диск"), os.listdir(base))
        reader = subprocess.Popen([sys.executable, "-c", f"import sys; f = open({str(history)!r}); print('open', flush=True); sys.stdin.read()"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(lambda: (reader.stdin.close(), reader.stdout.close(), reader.wait()))
        reader.stdout.readline()
        found = ops.Ops.open_files(mock.Mock(), [typed + "/data"])
        self.assertTrue(found["ok"])
        self.assertEqual([item["pid"] for item in found["others"]], [str(reader.pid)])
        self.assertTrue(sc._inside(Path(kept) / "data", Path(typed)))
        self.assertEqual(sc.remap(kept + "/data/blobs/x", {"data": typed + "/data"}, {"data": "/new"}), "/new/blobs/x")


class UpdateNotice(unittest.TestCase):
    def test_writes_after_reopening_go_to_the_active_store(self):
        install = Install(self)
        pointer = install.ctx().pointer
        previous = make_store(install.base, "previous")
        pointer["left"] = {"why": "failed_update", "at": "2026-01-02T03:04:05Z", "roots": previous}
        sc.write_pointer(install.state, pointer)
        notice = " ".join(sc.notices(install.state))
        self.assertIn("2026-01-02", notice)
        self.assertIn("saved after reopening goes into the active store", notice)
        self.assertIn(previous["data"], notice)
        self.assertNotIn("only in", notice)


class TypesFile(unittest.TestCase):
    """`MEMORY_OS_MENTION_TYPES_FILE` goes with the store it lies in (SPEC-329, B3)."""

    def served_with(self, install, types: str, **without) -> dict:
        """What the server is started with by the launcher in the state folder, its environment being the LaunchAgent's."""
        for name in ("launcher.py", "store_copy.py"):
            shutil.copyfile(Path(launcher.__file__).with_name(name), install.state / name)
        shown = install.base / "shown.json"
        agent = {**plistlib.loads(install.plist.read_bytes())["EnvironmentVariables"], "MEMORY_OS_MENTION_TYPES_FILE": types}
        env = {k: v for k, v in {**os.environ, **agent, **without}.items() if v is not None}
        env["PATH"] = stub_osascript(install.base) + ":" + os.environ["PATH"]
        done = subprocess.run([sys.executable, "-B", str(install.state / "launcher.py"), "--state", str(install.state), "--port", "8908", "--", sys.executable, "-c",
                               f"import json, os; json.dump(dict(os.environ), open({str(shown)!r}, 'w'))"], env=env, capture_output=True, text=True, timeout=30)
        self.assertTrue(shown.exists(), done.stderr)
        return json.loads(shown.read_text())

    def with_types(self) -> tuple:
        install = Install(self)
        types = Path(install.roots["graph"]) / "mention-types.json"
        types.write_text('{"types": []}')
        return install, str(types)

    def restored(self, install) -> dict:
        self.assertEqual(install.backup()[0], 0)
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, sc.list_copies(install.backups)[0]["id"], None, None)
        self.assertEqual(code, 0, lines)
        return install.ctx().roots

    def test_after_a_restore_the_server_reads_the_restored_file(self):
        install, types = self.with_types()
        self.assertEqual(self.served_with(install, types)["MEMORY_OS_MENTION_TYPES_FILE"], types)
        new = self.restored(install)
        for without in ({}, {"BLOB_DIR": None, "GRAPH_DATA_DIR": None}):      # the default folders inside DATA_DIR too
            served = self.served_with(install, types, **without)
            self.assertEqual(served["MEMORY_OS_MENTION_TYPES_FILE"], new["graph"] + "/mention-types.json")
            self.assertTrue(Path(served["MEMORY_OS_MENTION_TYPES_FILE"]).is_file())

    def test_after_new_store_the_file_is_the_one_the_graph_set_up_will_write(self):
        install, types = self.with_types()

        def first_start():
            # A real server initializes the empty store during the switch, before the launch tested below.
            path = Path(install.ctx().roots["data"]) / "sync.sqlite"
            with closing(sqlite3.connect(path)) as history:
                history.execute("CREATE TABLE events (seq_num INTEGER PRIMARY KEY, name TEXT, args TEXT)")

        install.platform.on_start = first_start
        code, lines = sc.run_new_store(install.ctx(), install.platform, install.hooks, install.emit)
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.served_with(install, types)["MEMORY_OS_MENTION_TYPES_FILE"], install.ctx().roots["graph"] + "/mention-types.json")

    def test_a_file_outside_the_three_folders_stays(self):
        install, _ = self.with_types()
        outside = str(install.base / "own" / "types.json")
        self.restored(install)
        self.assertEqual(self.served_with(install, outside)["MEMORY_OS_MENTION_TYPES_FILE"], outside)

    def test_the_second_workspaces_file_is_its_own_after_a_restore_and_after_an_updates_recovery(self):
        for recovery in (False, True):
            install, _ = self.with_types()
            data = Path(install.roots["data"])
            second = data / "workspaces" / "w2"
            shutil.copytree(data / "mdfy-pipeline", second / "mdfy-pipeline")
            shutil.copy(data / "sync.sqlite", second / "sync.sqlite")
            shutil.copytree(install.roots["blob"], second / "blobs", ignore=lambda *_: [sc.STORE_FILE])
            (second / "graph").mkdir()
            (second / "graph" / "mention-types.json").write_text('{"types": ["second"]}')
            (data / "workspaces.json").write_text(json.dumps({"version": 1, "workspaces": [{"id": "w2", "name": "second", "created": "2026-01-01T00:00:00Z",
                "settings": {"MEMORY_OS_MENTION_TYPES_FILE": str(second / "graph" / "mention-types.json")}}]}))
            if recovery:
                (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
                worker = ops.Ops(install.state)
                copy = worker.snapshot()
                worker.restore(copy["id"], copy["digest"], True)
                new = Path(install.ctx().roots["data"])
            else:
                new = Path(self.restored(install)["data"])
            self.assertNotEqual(new, data)
            named = json.loads((new / "workspaces.json").read_text())["workspaces"][0]["settings"]["MEMORY_OS_MENTION_TYPES_FILE"]
            self.assertEqual(named, str(new / "workspaces" / "w2" / "graph" / "mention-types.json"))
            self.assertEqual(Path(named).read_text(), '{"types": ["second"]}')


class StoreCodeBesideTheLauncher(unittest.TestCase):
    """An update that was cut, or the updater of an earlier version that ends one, can leave another version's `store_copy.py` there."""

    def setUp(self):
        self.install = Install(self)
        self.head = two_commits(self.install.clone)[1]
        here, state = Path(launcher.__file__).parent, self.install.state
        self.current = (here / "store_copy.py").read_text()
        shutil.copyfile(here / "launcher.py", state / "launcher.py")
        (state / "store_copy.py").write_text(self.current + "\n\ndel installed_commit, missing_active_histories\n")       # the published one has neither
        (state / "launcher-config.json").write_text(json.dumps({"clone": str(self.install.clone), "plist": None}))
        self.shown = self.install.base / "shown.json"

    def in_the_clone(self, text: str) -> None:
        folder = self.install.clone / "apps" / "updater"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "store_copy.py").write_text(text)

    def start(self) -> tuple:
        env = {**os.environ, "PATH": stub_osascript(self.install.base) + ":" + os.environ["PATH"]}
        done = subprocess.run([sys.executable, "-B", str(self.install.state / "launcher.py"), "--state", str(self.install.state), "--port", "8908", "--",
                               sys.executable, "-c", f"import json, os; json.dump(dict(os.environ), open({str(self.shown)!r}, 'w'))"],
                              env=env, capture_output=True, text=True, timeout=60)
        shown = json.loads(self.shown.read_text()) if self.shown.exists() else None
        self.shown.unlink(missing_ok=True)
        return done.returncode, shown, done.stderr

    def test_the_server_starts_with_the_code_of_the_clone(self):
        self.in_the_clone(self.current)
        code, shown, said = self.start()
        self.assertEqual(code, 0, said)
        self.assertEqual((shown["DATA_DIR"], shown["KWIZ_RELEASE_COMMIT"]), (self.install.roots["data"], self.head))
        (Path(self.install.roots["data"]) / "sync.sqlite").unlink()             # and a lost history is still not covered by an empty one
        self.assertEqual(self.start()[:2], (0, None))
        self.assertEqual(json.loads((self.install.state / "status.json").read_text())["reason"], "history_missing")

    def test_the_server_starts_also_where_no_file_is_of_this_version(self):
        for beside, clone in ((None, None), (None, "del nothing_here\n"), ("cut in the mid", None)):
            if beside:
                (self.install.state / "store_copy.py").write_text(beside)
            if clone:
                self.in_the_clone(clone)
            code, shown, said = self.start()
            self.assertEqual((code, shown and shown["DATA_DIR"]), (0, self.install.roots["data"]), said)

    def test_a_recovery_that_returns_the_former_launcher_hands_the_start_to_it(self):
        state = self.install.state
        (state / "update-incomplete").write_text("u1")
        kept = state / "updates" / "u1"
        kept.mkdir(parents=True)
        former = f"open({str(self.shown)!r}, 'w').write('[7]')"
        (kept / "updater.py").write_text(f"import pathlib, sys\nstate = pathlib.Path(sys.argv[sys.argv.index('--state') + 1])\n"
                                         f"(state / 'launcher.py').write_text({former!r})\n(state / 'update-incomplete').unlink()\n")
        code, shown, said = self.start()
        self.assertEqual((code, shown), (0, [7]), said)

    def test_the_launcher_names_everything_it_asks_of_the_store_code(self):
        asked = set(re.findall(r"\bcode\.([A-Za-z_]+)", Path(launcher.__file__).read_text()))
        self.assertEqual(asked, set(launcher.STORE_CODE))


class LauncherTests(unittest.TestCase):
    def state_for(self, install: Install) -> Path:
        return install.state

    def run_launcher(self, install, marker: Path, timeout=20, look="0.2"):
        command = [sys.executable, "-c", f"import pathlib; pathlib.Path({str(marker)!r}).write_text('started')"]
        env = dict(os.environ, KWIZ_STORE_LOOK_S=look, PATH=stub_osascript(install.base) + ":" + os.environ["PATH"])
        return subprocess.run([sys.executable, str(Path(launcher.__file__)), "--state", str(install.state), "--port", "8906", "--",
                               *command], env=env, capture_output=True, text=True, timeout=timeout)

    def test_a_pointer_that_cannot_be_read_starts_no_server(self):
        install = Install(self)
        (install.state / "generation.json").write_text("{not json")
        marker = install.base / "started"
        self.run_launcher(install, marker)
        self.assertFalse(marker.exists())
        self.assertEqual(json.loads((install.state / "status.json").read_text())["reason"], "pointer_unreadable")

    def test_a_missing_pointer_on_a_set_up_install_is_unreadable_too(self):
        install = Install(self)
        (install.state / "generation.json").unlink()
        marker = install.base / "started"
        self.run_launcher(install, marker)
        self.assertFalse(marker.exists())

    def test_the_notice_names_what_is_missing(self):
        self.assertEqual(launcher.disk_of("/Volumes/Copies/kos/knowledge-os-store.json"), "The disk Copies")
        self.assertEqual(launcher.disk_of("/invented/data/knowledge-os-store.json"), "The folder /invented/data")

    def test_a_missing_store_file_waits_names_the_path_and_starts_when_it_is_back(self):
        install = Install(self)
        absent = Path(install.roots["data"]) / sc.STORE_FILE
        content = absent.read_text()
        absent.unlink()
        marker = install.base / "started"
        result = {}
        thread = threading.Thread(target=lambda: result.update(done=self.run_launcher(install, marker, look="0.2")))
        thread.start()
        time.sleep(2.0)
        self.assertFalse(marker.exists())                                         # no server while the file is away
        self.assertEqual(json.loads((install.state / "status.json").read_text())["path"], str(absent))
        self.assertFalse(Path(install.roots["data"]).joinpath("created").exists())   # nothing is created
        absent.write_text(content)
        thread.join(30)
        self.assertTrue(marker.exists())
        self.assertFalse((install.state / "status.json").exists())

    # ---- the store's disk while the server runs (T-436): small disk images, so that a disk really leaves, fills up and comes back ----

    PORT = 8909

    def on_a_disk(self) -> tuple:
        """A set-up install whose data folder is a disk of its own, and what takes that disk away and puts one there."""
        install = Install(self)
        data, image = Path(install.roots["data"]), install.base / "disk.sparseimage"
        whole = shutil.move(data, install.base / "whole")
        data.mkdir()

        def disk(*words):
            subprocess.run(["nice", "-n", "15", "hdiutil", *words, "-quiet"], check=True, capture_output=True)

        attach = lambda name="disk": disk("attach", "-nobrowse", "-mountpoint", str(data), str(install.base / (name + ".sparseimage")))     # noqa: E731
        detach = lambda: disk("detach", "-force", str(data))     # noqa: E731
        disk("create", "-size", "12m", "-type", "SPARSE", "-fs", "HFS+", "-volname", "Invented", str(image))
        self.addCleanup(subprocess.run, ["hdiutil", "detach", "-force", "-quiet", str(data)], capture_output=True)
        attach()
        shutil.copytree(whole, data, dirs_exist_ok=True)
        return install, data, attach, detach

    def running(self, install, body: str, **env) -> Path:
        """The launcher as a process, with a server that notes each start and then does `body`. The file of the starts."""
        starts = install.base / "starts"
        server = f"import os, socket, sys, time\nopen({str(starts)!r}, 'a').write('x')\n" + body
        child = subprocess.Popen([sys.executable, str(Path(launcher.__file__)), "--state", str(install.state), "--port", str(self.PORT), "--",
                                  sys.executable, "-c", server],
                                 env={**os.environ, "KWIZ_STORE_LOOK_S": "0.2", "KWIZ_BEGIN_AGAIN_S": "0.1", "KWIZ_STORE_RESERVE_BYTES": "1000000",
                                      "PATH": stub_osascript(install.base) + ":" + os.environ["PATH"], **env})
        self.addCleanup(lambda: (child.terminate(), child.wait()))
        self.launcher = child
        wait_for(starts.exists)
        return starts

    LISTENS = f"with socket.create_server(('127.0.0.1', {PORT})):\n    time.sleep(120)"

    def waits_for(self, install, reason: str) -> None:
        wait_for(lambda: (sc.read_json(install.state / "status.json") or {}).get("reason") == reason)

    def page(self) -> tuple:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{self.PORT}/configuration/storage", timeout=5)
        except urllib.error.HTTPError as answer:
            with answer:
                return answer.code, json.loads(answer.read())

    @unittest.skipUnless(shutil.which("hdiutil"), "a disk that leaves is a disk image here")
    def test_a_disk_that_leaves_while_the_app_runs_is_waited_for_and_the_app_starts_again(self):
        install, data, attach, detach = self.on_a_disk()
        starts = self.running(install, self.LISTENS)
        wait_for(lambda: launcher.listening(self.PORT))
        sc.write_atomic(data / sc.STORE_FILE, (data / sc.STORE_FILE).read_bytes())   # `setup` run again writes the file anew: no loss
        time.sleep(0.5)
        self.assertEqual(starts.read_text(), "x")
        detach()
        self.waits_for(install, "store_missing")
        self.assertEqual((starts.read_text(), list(data.iterdir())), ("x", []))      # no server and nothing created while the disk is away
        code, answer = self.page()
        self.assertEqual((code, {(item["role"], item["reason"]) for item in answer["troubles"]}),
                         (503, {("data", "missing"), ("originals", "missing"), ("graph", "missing")}))
        with open(install.state / "updater.lock", "a+") as updater_at_work:          # it must find the port as closed as without a server
            launcher.fcntl.flock(updater_at_work, launcher.fcntl.LOCK_EX)
            with self.assertRaises(OSError):
                self.page()
            wait_for(lambda: not launcher.listening(self.PORT), 5)
        attach()
        wait_for(lambda: starts.read_text() == "xx" and launcher.listening(self.PORT))
        self.assertFalse((install.state / "status.json").exists())
        detach()                                                                     # back at once: no look at the path would see it
        attach()
        wait_for(lambda: starts.read_text() == "xxx")

    @unittest.skipUnless(shutil.which("hdiutil"), "a disk that leaves is a disk image here")
    def test_an_older_copy_of_the_disk_put_in_its_place_is_not_written_to(self):
        install, data, attach, detach = self.on_a_disk()
        detach()
        shutil.copyfile(install.base / "disk.sparseimage", install.base / "older.sparseimage")
        attach()
        starts = self.running(install, self.LISTENS)
        wait_for((data / "operations" / "last-run.json").exists)
        time.sleep(1)
        detach()
        attach("older")
        self.waits_for(install, "store_older")
        before = tree_digest(data)
        time.sleep(0.5)
        self.assertEqual((starts.read_text(), tree_digest(data)), ("x", before))
        detach()
        attach()
        wait_for(lambda: starts.read_text() == "xx")

    @unittest.skipUnless(shutil.which("hdiutil"), "a full disk is a disk image here")
    def test_a_start_that_fails_on_a_full_or_closed_disk_waits_for_it_and_is_not_given_up(self):
        install, data, _attach, _detach = self.on_a_disk()
        filler = data / "filler"
        with contextlib.suppress(OSError), open(filler, "wb", buffering=0) as handle:
            while handle.write(b"x" * 65536):
                pass
        writes = f"open({str(data / 'written')!r}, 'wb').write(b'x' * 1000000)\n"
        starts = self.running(install, writes + self.LISTENS)
        self.waits_for(install, "store_full")
        time.sleep(1)
        self.assertEqual((starts.read_text(), launcher.read_failures(install.state)), ("x", []))
        self.assertLess(self.page()[1]["troubles"][0]["freeBytes"], 1_000_000)
        filler.unlink()
        wait_for(lambda: launcher.listening(self.PORT) and starts.read_text() == "xx")
        self.launcher.terminate()
        self.launcher.wait()
        starts.unlink()
        (data / "written").unlink()
        data.chmod(0o500)
        self.addCleanup(data.chmod, 0o700)
        starts = self.running(install, writes + self.LISTENS)
        self.waits_for(install, "store_closed")
        time.sleep(1)
        self.assertEqual((starts.read_text(), launcher.read_failures(install.state)), ("x", []))
        data.chmod(0o700)
        wait_for(lambda: launcher.listening(self.PORT) and starts.read_text() == "xx")

    def test_a_server_that_asks_for_a_new_one_gets_it_and_not_without_end(self):
        install = Install(self)
        starts = self.running(install, f"assert os.environ['KWIZ_LAUNCHER_BEGINS_AGAIN'] == '1' and 'KWIZ_LAUNCHER_AGAIN' not in os.environ\n"
                                       "sys.exit(75)", KWIZ_SUPERVISOR_FAILED_STARTS="3")
        self.assertEqual(self.launcher.wait(30), 0)
        self.assertEqual(starts.read_text(), "xxx")
        self.assertEqual(json.loads((install.state / "status.json").read_text())["reason"], "repeating_failure")
        self.assertEqual([launcher.pause_before([0.0] * times, 1800, 0) for times in (0, 1, 2, 3, 4, 20)], [0, 0, 10, 20, 40, 300])


class OpsTests(unittest.TestCase):
    def healthy(self, graph):
        fake = mock.Mock(spec=ops.Ops)
        fake.NOT_RUNNING = ops.Ops.NOT_RUNNING
        fake.kind = "protected"
        fake.store_state.return_value = {"schemas": {}, "history_head": 0}
        fake._library.return_value = mock.Mock(SCHEMAS={})
        ready = {"phase": "ready", "starts": 1}
        return ops.Ops.healthy(fake, {"services": {"pipeline": ready, "search": ready, "graph": graph}}, 0)

    def test_the_graph_is_well_when_idle_or_busy_and_not_when_stopped(self):
        self.assertTrue(self.healthy({"state": "idle"}))
        self.assertTrue(self.healthy({"state": "busy", "phase": "extracting"}))
        self.assertTrue(self.healthy({"state": "unavailable", "reason": "model_not_configured"}))
        self.assertFalse(self.healthy({"state": "stopped", "reason": "repeating_failure"}))

    def test_ops_imports_under_the_python_the_machine_ships(self):
        shipped = "/usr/bin/python3"
        if not os.path.exists(shipped):
            self.skipTest("no system python")
        done = subprocess.run([shipped, "-c", "import sys; sys.path.insert(0, %r); import ops, store_copy, launcher, updater" % str(Path(ops.__file__).parent)],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_servers_own_process_is_counted_and_a_terminal_in_the_clone_is_not(self):
        clone = Path(tempfile.mkdtemp(prefix="kwiz-ops-clone-")); self.addCleanup(shutil.rmtree, clone, True)
        (clone / "apps").mkdir()
        (clone / "main.py").write_text("import time; time.sleep(30)")
        state = clone.parent / (clone.name + "-state"); state.mkdir(); self.addCleanup(shutil.rmtree, state, True)
        (state / "agent.plist").write_bytes(plistlib.dumps({"ProgramArguments": [sys.executable, str(state / "launcher.py"), "--", sys.executable, "main.py", "4711"]}))
        (state / "agent.json").write_text(json.dumps({"plist": str(state / "agent.plist")}))
        (state / "ops.json").write_text(json.dumps({"clone": str(clone), "profile": ""}))
        (state / "setup.json").write_text("{}")

        def count():        # as `MacPlatform` asks: from the clone as the working folder
            return subprocess.run([sys.executable, str(Path(ops.__file__)), "--state", str(state), "processes"], cwd=clone, capture_output=True, text=True).stdout.strip()

        def start(*command):
            child = subprocess.Popen(command, cwd=clone)
            self.addCleanup(lambda: (child.kill(), child.wait()))
            time.sleep(0.3)
        start("sleep", "30")
        self.assertEqual(count(), "0")
        start(sys.executable, "main.py", "4711")
        self.assertEqual(count(), "1")


if __name__ == "__main__":
    unittest.main()
