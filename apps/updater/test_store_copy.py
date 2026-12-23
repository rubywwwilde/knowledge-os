"""SPEC-329, step 1: copy and restore of an ordinary install, run on invented stores in temporary folders. One small case per rule.
The machine is a stand-in only where it must be (launchd, the port, the server); the files, the databases, `lsof`, the checksums and
the SQLite checks are the real ones. Run with the updater's own Python: `python3 -B -m unittest test_store_copy`."""
from __future__ import annotations

import hashlib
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
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The programs under test log to a file of the test, never to the user's own updater log.
os.environ["KWIZ_UPDATER_LOG"] = os.path.join(tempfile.mkdtemp(prefix="kwiz-test-log-"), "updater.log")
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

    def test_a_database_that_is_not_one_ends_the_copy_with_integrity_failed(self):
        install = Install(self)
        (Path(install.roots["data"]) / "upload-names.sqlite").write_bytes(b"this is not a database" * 100)
        code, lines = install.backup()
        self.assertEqual(code, 1)
        self.assertIn("integrity_failed", "\n".join(lines))
        self.assertEqual(sc.list_copies(install.backups), [])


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
