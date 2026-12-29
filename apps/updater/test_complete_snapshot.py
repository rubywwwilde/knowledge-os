"""SPEC-348 AC-2. Ordinary updates need a complete copy before installing and again before restoring."""
from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_store_copy import Install, blob_bytes, sha, tree_digest, two_commits  # noqa: E402
from test_updater import Fake  # noqa: E402
import build_package  # noqa: E402
import ops  # noqa: E402
import store_copy as sc  # noqa: E402
import updater  # noqa: E402


def rewrite(folder, record):
    """A self-consistent receipt, including the companion digest, for testing the receipt's contents."""
    raw = json.dumps(record, indent=1, sort_keys=True).encode()
    (folder / sc.COPY_FILE).write_bytes(raw)
    (folder / sc.DIGEST_FILE).write_text(sha(raw))
    return sha(raw)


class CompleteSnapshot(unittest.TestCase):
    def setUp(self):
        self.install = Install(self)
        self.config = updater.Config(self.install.clone, self.install.state)
        (self.install.state / "ops.json").write_text(json.dumps({"clone": str(self.install.clone), "profile": ""}))
        self.worker = ops.Ops(self.install.state)
        self.original = sha(blob_bytes("alpha"))
        self.path = Path(self.install.roots["blob"]) / self.original

    def capture(self):
        with mock.patch.object(sc, "Hooks", return_value=self.install.hooks):
            return self.worker.snapshot()

    def refused(self, snapshot, reason):
        """Dispatch an update with the actual receipt and a stand-in for package preparation and the agent."""
        platform = Fake(self.install.clone)
        platform.snapshot = lambda: snapshot
        platform.verify_snapshot = mock.Mock(side_effect=lambda s: self.worker.verify(s["id"], s["digest"]))
        manifest = dict(commit="new", migrations=[], downloads=[], schemas_before={}, schemas_after={},
                        risks=[], space_bytes=0, lock_changes=[], image_changes=[], rebuild_minutes=0)
        # Nobody has seen the loss before the copy: what is known by then is asked about earlier (KnownLosses).
        with mock.patch.object(updater, "verify_package", return_value=manifest), mock.patch.object(updater.Git, "head", return_value="old"), \
                mock.patch.object(updater, "_ask_about_losses", return_value=[], create=True):
            self.assertEqual(updater.run_update(self.install.base, self.config, platform), "snapshot")
        journal = updater.Journal.latest(self.config)
        self.assertEqual(journal.data["outcome"], "snapshot_failed")
        self.assertEqual(updater.status(self.config)["reason"], reason)
        self.assertNotIn("installing", [step[1] for step in journal.data["history"]])
        self.assertNotIn("restore", platform.calls)
        self.assertEqual(platform.calls[-2:], ["resume", "bootstrap"])
        self.assertFalse(platform.paused)
        self.assertFalse(journal.marker.exists())
        self.assertEqual(platform.verify_snapshot.called, reason == "snapshot_unverified")

    def no_automatic_restore(self, copy_id, digest):
        before = self.install.ctx().pointer
        self.assertFalse(self.worker.verify(copy_id, digest))
        with self.assertRaises(sc.CopyError):
            self.worker.restore(copy_id, digest, allow_stale=True)
        self.assertEqual(self.install.ctx().pointer, before)

    def incomplete(self, problem):
        before = tree_digest(Path(self.install.roots["data"]))
        snapshot = self.capture()
        folder = self.install.backups / snapshot["id"]
        record = sc.read_copy(folder)
        self.assertIs(snapshot["complete"], False)
        self.assertIs(record["complete"], False)
        self.assertTrue(record["originals"][problem])
        self.assertEqual(sc.verify_copy(folder, record), [])  # the captured bytes alone pass
        self.refused(snapshot, "snapshot_incomplete")
        self.no_automatic_restore(snapshot["id"], snapshot["digest"])
        self.refused(dict(snapshot, complete=True), "snapshot_unverified")
        del record["complete"]  # an incomplete copy from a previous updater
        self.no_automatic_restore(snapshot["id"], rewrite(folder, record))
        record["complete"] = True  # a declaration cannot override the inventory
        self.no_automatic_restore(snapshot["id"], rewrite(folder, record))
        self.assertEqual(tree_digest(Path(self.install.roots["data"])), before)

    def test_missing_original(self):
        self.path.unlink()
        self.incomplete("missing")

    def test_damaged_original(self):
        self.path.write_bytes(b"changed")
        self.incomplete("damaged")

    def test_unreadable_history_entry(self):
        with closing(sqlite3.connect(Path(self.install.roots["data"]) / "sync.sqlite")) as db:
            db.execute("UPDATE events SET args = 'broken' WHERE seq_num = 1")
            db.commit()
        self.incomplete("unreadable")

    def test_history_entry_without_a_content_id(self):
        with closing(sqlite3.connect(Path(self.install.roots["data"]) / "sync.sqlite")) as db:
            db.execute("UPDATE events SET args = '{}' WHERE seq_num = 1")
            db.commit()
        self.incomplete("unreadable")

    def test_invalid_pipeline_reference(self):
        with closing(sqlite3.connect(Path(self.install.roots["data"]) / "mdfy-pipeline" / "door.sqlite3")) as db:
            db.execute("UPDATE items SET sha256 = 'invalid' WHERE sha256 = ?", (self.original,))
            db.commit()
        self.incomplete("unreadable")

    def missing_history(self, relative):
        data = Path(self.install.roots["data"])
        self.assertEqual(sc.missing_histories(data), [str(data / relative)])
        self.assertIsNone(sc.events_in(self.install.roots))
        snapshot = self.capture()
        folder = self.install.backups / snapshot["id"]
        record = sc.read_copy(folder)
        self.assertIs(snapshot["complete"], False)
        self.assertIn("data/" + relative, record["originals"]["unreadable"])
        self.assertFalse(record["complete"])
        self.no_automatic_restore(snapshot["id"], snapshot["digest"])
        # Earlier updaters skipped a missing history and declared no files missing.
        record["originals"]["unreadable"] = []
        del record["complete"]
        self.no_automatic_restore(snapshot["id"], rewrite(folder, record))
        record["complete"] = True
        self.no_automatic_restore(snapshot["id"], rewrite(folder, record))
        self.assertFalse(sc.list_copies(self.install.backups)[0]["complete"])
        self.assertFalse((data / relative).exists())
        return snapshot

    def test_missing_default_history_is_not_an_empty_history(self):
        data = Path(self.install.roots["data"])
        (data / "sync.sqlite").rename(self.install.base / "saved.sqlite")
        snapshot = self.missing_history("sync.sqlite")
        self.assertIsNone(snapshot["history_head"])
        self.assertNotIn(None, sc.history_counts(self.install.roots, [None]))
        code, lines = self.install.backup()
        self.assertEqual(code, 3, lines)
        self.assertIn("data/sync.sqlite", "\n".join(lines))

    def test_registered_workspace_whose_whole_folder_is_missing(self):
        data = Path(self.install.roots["data"])
        (data / "workspaces.json").write_text(json.dumps({"version": 1, "workspaces": [{"id": "second"}]}))
        self.missing_history("workspaces/second/sync.sqlite")

    def test_unreadable_registry_cannot_hide_a_missing_history(self):
        data = Path(self.install.roots["data"])
        registry = data / "workspaces.json"
        for malformed in ("broken", "{}", '{"workspaces":[{"id":"../outside"}]}'):
            registry.write_text(malformed)
            self.assertEqual(sc.missing_histories(data), [str(registry)])
        self.assertFalse(self.capture()["complete"])

    def test_empty_history_and_never_started_pipeline_are_allowed(self):
        data = Path(self.install.roots["data"])
        with closing(sqlite3.connect(data / "sync.sqlite")) as db:
            db.execute("DELETE FROM events")
            db.commit()
        (data / "mdfy-pipeline" / "door.sqlite3").unlink()
        (data / "workspaces" / "unregistered").mkdir(parents=True)
        self.assertEqual(sc.missing_histories(data), [])
        self.assertEqual(sc.events_in(self.install.roots), 0)
        snapshot = self.capture()
        self.assertEqual(snapshot["history_head"], 0)
        self.assertTrue(snapshot["complete"])
        self.assertTrue(self.worker.verify(snapshot["id"], snapshot["digest"]))
        folder = self.install.backups / snapshot["id"]
        record = sc.read_copy(folder)
        del record["history_heads"]["-"]
        self.no_automatic_restore(snapshot["id"], rewrite(folder, record))

    def test_manual_partial_backup_is_visible_with_warning(self):
        self.path.unlink()
        code, lines = self.install.backup()
        self.assertEqual(code, 3, lines)
        self.assertIn("NOT complete", "\n".join(lines))
        copy = sc.list_copies(self.install.backups)[0]
        self.assertFalse(copy["complete"])
        code, lines = sc.run_restore(self.install.ctx(), self.install.platform, self.install.hooks, self.install.emit, None, None, None)
        self.assertEqual(code, 0, lines)
        self.assertIn("NOT complete", "\n".join(lines))
        self.assertIn(copy["id"], "\n".join(lines))
        self.assertIn("NOT complete", "\n".join(sc.describe_copy(sc.read_copy(Path(copy["path"])))))

    def test_missing_or_invalid_flag_on_command_or_receipt(self):
        snapshot = self.capture()
        folder = self.install.backups / snapshot["id"]
        self.refused({key: value for key, value in snapshot.items() if key != "complete"}, "snapshot_incomplete")
        record = sc.read_copy(folder)
        for value in (False, 1, "true", None):
            with self.subTest(value=value):
                self.refused(dict(snapshot, complete=value), "snapshot_incomplete")
                digest = rewrite(folder, dict(record, complete=value))
                self.refused(dict(snapshot, digest=digest), "snapshot_unverified")
                self.no_automatic_restore(snapshot["id"], digest)

    def test_legacy_complete_copy_can_finish_a_prior_rollback_only(self):
        snapshot = self.capture()
        folder = self.install.backups / snapshot["id"]
        record = sc.read_copy(folder)
        self.assertIs(record.pop("complete"), True)
        digest = rewrite(folder, record)
        self.refused(dict(snapshot, digest=digest), "snapshot_unverified")
        self.no_automatic_restore(snapshot["id"], snapshot["digest"])
        self.assertEqual(self.worker.restore(snapshot["id"], digest, allow_stale=True), 2)

    def test_verified_copy_is_checked_again_after_capture(self):
        snapshot = self.capture()
        self.assertIs(snapshot["complete"], True)
        self.assertTrue(self.worker.verify(snapshot["id"], snapshot["digest"]))
        self.no_automatic_restore(snapshot["id"], "0" * 64)
        (self.install.backups / snapshot["id"] / "blob" / self.original).write_bytes(b"changed")
        self.refused(snapshot, "snapshot_unverified")
        self.no_automatic_restore(snapshot["id"], snapshot["digest"])

    def test_protected_receipt_uses_its_own_validator(self):
        self.worker.kind = "protected"
        self.worker.clone = Path(ops.__file__).resolve().parents[2]
        self.worker.profile["backups"] = [str(self.install.backups)]
        folder = self.install.backups / "protected-copy"
        folder.mkdir(mode=0o700)
        library = self.worker._library()
        raw = library.encode(dict(format=1, snapshot_id=folder.name, captured=library.now(),
                                  workspace="test", source={}, files={}, counts={}))
        receipt = folder / library.MANIFEST
        receipt.write_bytes(raw)
        receipt.chmod(0o600)
        stamp = library.now()
        parsed = library.capture_time(stamp)
        self.assertEqual(parsed.isoformat(timespec="milliseconds").replace("+00:00", "Z"), stamp)
        self.assertEqual(library.fingerprint(receipt)[-1], sha(raw))
        with receipt.open("rb") as held:
            held.read(1)
            self.assertEqual(library.fingerprint(receipt, {receipt: held})[-1], sha(raw))
            self.assertFalse(held.closed)
        self.assertTrue(self.worker.verify(folder.name, sha(raw)))
        self.assertFalse(self.worker.verify(folder.name, "0" * 64))


class KnownLosses(unittest.TestCase):
    """A lost original is named as the person knows it. Once they have said to go on without it, it no longer stops an update; one they have
    not been told of always does."""

    def setUp(self):
        self.install = Install(self, blobs=("alpha", "beta", "gamma"))
        self.data, self.blobs = Path(self.install.roots["data"]), Path(self.install.roots["blob"])
        self.alpha, self.beta, self.gamma = (sha(blob_bytes(text)) for text in ("alpha", "beta", "gamma"))
        (self.data / "watched-folders.json").write_text(json.dumps({"folders": [{"folderId": "f1", "path": "/Users/USER/Заметки", "asked": True}]}))
        with closing(sqlite3.connect(self.data / "sync.sqlite")) as db:
            db.execute("DELETE FROM events")
            for name, args in (
                    ("v1.ObjectCreated", {"id": "o1", "typeId": "t", "name": "old name.txt"}), ("v1.FileVersionStarted", {"id": "o1", "contentId": "sha256:" + self.alpha}),
                    ("v1.ObjectRenamed", {"id": "o1", "name": "Договор.txt"}),
                    ("v1.ObjectCreated", {"id": "o2", "typeId": "t", "name": "план.md"}), ("v1.FileVersionStarted", {"id": "o2", "contentId": "sha256:" + self.beta}),
                    ("v1.FilePlacementStarted", {"id": "o2", "folderId": "f1", "path": "работа/план.md"}),
                    ("v1.FileVersionStarted", {"id": "o2", "contentId": "sha256:" + self.gamma}), ("v1.ObjectTrashed", {"id": "o2"})):
                db.execute("INSERT INTO events (name, args) VALUES (?, ?)", (name, json.dumps(args)))
            db.commit()
        self.first, self.second = two_commits(self.install.clone)
        self.reset(self.first)
        self.config = updater.Config(self.install.clone, self.install.state, client_poll_seconds=0.01, install_commands=())
        (self.install.state / "ops.json").write_text(json.dumps({"clone": str(self.install.clone), "profile": ""}))
        self.package = self.install.base / "package"
        build_package.build(self.install.clone, self.second, self.first, self.package, schemas_before={}, schemas_after={}, migrations=[], risks=[], rebuild_minutes=1)
        hooks = mock.patch.object(sc, "Hooks", return_value=self.install.hooks)
        hooks.start()
        self.addCleanup(hooks.stop)

    def reset(self, commit):
        updater.Git(self.install.clone).run("checkout", "-q", "--detach", commit)

    def update(self, go_on, check=True) -> tuple:
        """`(outcome or the refusal, the platform)`; `go_on` is the answer about lost files, None when nothing may be asked."""
        platform, worker = Fake(self.install.clone), ops.Ops(self.install.state)
        platform.check_ok, platform.asked, platform.plans = check, [], []
        platform.accept_losses = lambda title, text: platform.asked.append(text) or (go_on(title, text) if callable(go_on) else go_on)
        platform.confirm = lambda title, text: platform.plans.append(text) or True
        platform.snapshot, platform.verify_snapshot = worker.snapshot, lambda s: worker.verify(s["id"], s["digest"])
        platform.restore_snapshot = lambda s, stale: worker.restore(s["id"], s["digest"], stale)
        try:
            return updater.run_update(self.package, self.config, platform), platform
        except updater.Refused as refusal:
            return refusal, platform

    def test_a_backup_and_the_list_name_a_lost_file_its_place_and_the_way_back(self):
        for digest in (self.alpha, self.beta):
            (self.blobs / digest).unlink()
        (self.blobs / self.gamma).write_bytes(b"changed")
        code, lines = self.install.backup()
        said = "\n".join(lines)
        self.assertEqual(code, 3)
        line = lambda digest: next(text for text in lines if digest in text)   # noqa: E731
        self.assertIn('missing: "Договор.txt", uploaded, in the main workspace ("Knowledge OS")', line(self.alpha))
        self.assertIn('missing: an earlier version of "план.md", /Users/USER/Заметки/работа/план.md, in the main workspace ("Knowledge OS"), in the trash', line(self.beta))
        self.assertIn('damaged: "план.md"', line(self.gamma))
        for words in ("upload the same file again", "read its first line", '"Keep existing" (or Cancel when the file is in the trash)', "each lost version"):
            self.assertIn(words, said)
        self.assertIn('"Договор.txt"', "\n".join(sc.describe_copy(sc.read_copy(self.install.copy_folder()))))

    def test_a_new_loss_stops_the_update_before_anything_and_names_the_file(self):
        (self.blobs / self.alpha).unlink()
        refusal, platform = self.update(False)
        self.assertEqual((refusal.reason, platform.calls, updater.Journal.latest(self.config)), ("originals_lost", [], None))
        said = updater.plain(refusal.reason, refusal.detail)
        for words in ('"Договор.txt"', "upload the same file again", "Nothing was changed"):
            self.assertIn(words, said)
        self.assertIn('"Договор.txt"', platform.asked[0])
        self.assertEqual(sc.accepted_losses(self.install.state), {})

    def twins(self):
        """The lost original of the trashed file's earlier version is held by two live files of the watched folder as well."""
        with closing(sqlite3.connect(self.data / "sync.sqlite")) as db:
            for file, path in (("o3", "акты/Акт.pdf"), ("o4", "копии/Акт (1).pdf")):
                for name, args in (("v1.ObjectCreated", {"id": file, "typeId": "t", "name": path.rpartition("/")[2]}),
                                   ("v1.FileVersionStarted", {"id": file, "contentId": "sha256:" + self.beta}),
                                   ("v1.FilePlacementStarted", {"id": file, "folderId": "f1", "path": path})):
                    db.execute("INSERT INTO events (name, args) VALUES (?, ?)", (name, json.dumps(args)))
            db.commit()
        (self.blobs / self.beta).unlink()

    def test_every_file_of_one_lost_original_is_named_before_the_question_the_live_ones_first(self):
        self.twins()
        listing, printed, seen = self.install.state / "Lost files.txt", io.StringIO(), []
        named = ('missing: "Акт.pdf", /Users/USER/Заметки/акты/Акт.pdf', 'missing: "Акт (1).pdf", /Users/USER/Заметки/копии/Акт (1).pdf',
                 'missing: an earlier version of "план.md", /Users/USER/Заметки/работа/план.md, in the main workspace ("Knowledge OS"), in the trash')

        def answer(title, text):
            for said in (printed.getvalue(), listing.read_text(), text):
                places = [said.find(words) for words in named]
                self.assertNotIn(-1, places, said)
                self.assertEqual(places, sorted(places))
            self.assertIn("of 3 files are lost", text)
            seen.append(listing.read_text())
            return True
        with contextlib.redirect_stdout(printed):
            outcome, platform = self.update(answer)
        self.assertEqual((outcome, len(seen)), ("done", 1))
        self.assertIn("Nobody has said to go on without these: 3", seen[0])
        self.assertIn("You have said to go on without these: 3", listing.read_text())
        self.assertNotIn("Nobody", listing.read_text())
        self.assertIn("3 in all", platform.plans[0])

    def test_a_copy_names_every_lost_file_however_many_there_are(self):
        lost = self.many(1100)
        code, lines = self.install.backup()
        self.assertEqual((code, len(sc.read_copy(self.install.copy_folder())["originals"]["files"])), (3, 1100))
        self.assertEqual({digest for digest in lost if digest in "\n".join(lines)}, lost)

    def many(self, number: int) -> set:
        """So many uploads more whose originals are lost. Gives their digests."""
        with closing(sqlite3.connect(self.data / "sync.sqlite")) as db:
            digests = {sha(blob_bytes(f"lost {index}")): f"lost {index}" + ", a name as long as a person's own can be" * 4 + ".txt" for index in range(number)}
            for digest, name in digests.items():
                for event, args in (("v1.ObjectCreated", {"id": digest, "typeId": "t", "name": name}), ("v1.FileVersionStarted", {"id": digest, "contentId": "sha256:" + digest})):
                    db.execute("INSERT INTO events (name, args) VALUES (?, ?)", (event, json.dumps(args)))
            db.commit()
        return set(digests)

    def test_every_lost_file_is_named_before_the_question_and_only_named_ones_are_accepted(self):
        folder = self.install.state / "commands"
        folder.mkdir()                                              # where the person has double-clicked Update
        lost, listing, printed = self.many(300), folder / "Lost files.txt", io.StringIO()

        def answer(title, text):
            self.assertEqual({digest for digest in lost if digest in printed.getvalue()}, lost)
            self.assertEqual({digest for digest in lost if digest in listing.read_text()}, lost)
            (self.blobs / self.gamma).unlink()                       # lost after the list was made: nobody has been told
            return True
        with contextlib.redirect_stdout(printed):
            refusal, platform = self.update(False)
            text = platform.asked[0]
            for words in ("300 files", '"lost ', "and 295 more", "Lost files.txt"):
                self.assertIn(words, text)
            self.assertLess(sum(1 + len(line) // 60 for line in text.splitlines()), 45)       # a window has no scroll bar
            self.assertIn("300", refusal.detail)
            self.assertIn(str(listing), refusal.detail)
            self.assertLess(len(refusal.detail), 1500)
            self.assertEqual(sc.accepted_losses(self.install.state), {})
            printed.truncate(0)
            outcome, platform = self.update(answer)
        self.assertEqual((outcome, updater.status(self.config)["reason"]), ("snapshot", "snapshot_incomplete"))
        self.assertEqual(set(sc.accepted_losses(self.install.state)), {"blob/" + digest for digest in lost})

    def test_a_list_that_cannot_be_written_accepts_nothing(self):
        (self.blobs / self.alpha).unlink()
        (self.install.state / "Lost files.txt").mkdir()
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            refusal, platform = self.update(True)
        self.assertEqual((refusal.reason, platform.asked, sc.accepted_losses(self.install.state)), ("io_error", [], {}))
        self.assertIn('"Договор.txt"', printed.getvalue())                                # the person learns of the loss all the same

    def test_a_list_that_cannot_be_removed_stops_nobody_who_has_lost_nothing(self):
        (self.install.state / "Lost files.txt").mkdir()
        self.assertEqual(self.update(None)[0], "done")

    def test_a_name_no_window_can_show_is_shown_all_the_same_on_one_line(self):
        (self.blobs / self.alpha).unlink()
        with closing(sqlite3.connect(self.data / "sync.sqlite")) as db:
            db.execute("INSERT INTO events (name, args) VALUES ('v1.ObjectRenamed', ?)", (json.dumps({"id": "o1", "name": "one\ud83d\ntwo\u2028three\u202egpj.txt"}),))
            db.commit()
        platform, printed = updater.MacPlatform(self.config), io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        platform._osascript = lambda script: script.encode() and mock.Mock(returncode=1)
        with contextlib.redirect_stdout(printed), self.assertRaises(updater.Refused) as caught:
            updater._ask_about_losses(self.config, platform, "u1")
        self.assertIn('"one? two three?gpj.txt"', updater.plain(caught.exception.reason, caught.exception.detail))

    def test_an_accepted_loss_lets_updates_through_and_a_later_one_is_asked_about(self):
        (self.blobs / self.alpha).unlink()
        outcome, platform = self.update(True)
        self.assertEqual((outcome, len(platform.asked)), ("done", 1))
        self.assertIs(sc.read_copy(self.install.copy_folder())["complete"], False)       # never called complete
        self.assertFalse(sc.list_copies(self.install.backups)[-1]["complete"])
        self.reset(self.first)
        outcome, platform = self.update(False)
        self.assertEqual((outcome, platform.asked), ("done", []))
        self.assertIn('"Договор.txt"', platform.plans[0])                                # not passed over in silence
        self.reset(self.first)
        (self.blobs / self.gamma).unlink()
        refusal, platform = self.update(False)
        self.assertEqual(refusal.reason, "originals_lost")
        self.assertIn('"план.md"', refusal.detail)
        self.assertNotIn("Договор", refusal.detail)

    def test_a_failed_update_puts_back_the_copy_that_is_short_of_the_accepted_file_only(self):
        (self.blobs / self.alpha).unlink()
        self.assertEqual(self.update(True, check=False)[0], "rolled_back")
        blobs = Path(self.install.ctx().roots["blob"])
        self.assertEqual((self.install.ctx().pointer["generation"], (blobs / self.alpha).exists(), (blobs / self.gamma).read_bytes()), (2, False, blob_bytes("gamma")))

    def test_damage_that_only_the_copy_finds_stops_the_update_and_the_next_one_asks(self):
        (self.blobs / self.gamma).write_bytes(b"changed")
        outcome, platform = self.update(True)
        self.assertEqual((outcome, platform.asked, updater.status(self.config)["reason"]), ("snapshot", [], "snapshot_incomplete"))
        self.assertNotIn("install", platform.calls)
        self.assertIn('damaged: "план.md"', "\n".join(sc.last_copy_losses(self.install.state)))
        outcome, platform = self.update(True)
        self.assertEqual(outcome, "done")
        self.assertIn('damaged: "план.md"', platform.asked[0])

    def test_a_file_that_came_back_and_is_lost_again_is_a_new_loss(self):
        (self.blobs / self.alpha).unlink()
        self.assertEqual(self.update(True)[0], "done")
        self.reset(self.first)
        (self.blobs / self.alpha).write_bytes(blob_bytes("alpha"))
        self.assertEqual(self.install.backup()[0], 0)
        (self.blobs / self.alpha).unlink()
        self.assertEqual(self.update(False)[0].reason, "originals_lost")

    def test_an_accepted_file_that_is_there_at_an_update_is_no_longer_accepted(self):
        # No copy is made between: the update that finds it there is not confirmed.
        (self.blobs / self.alpha).unlink()
        (self.blobs / self.gamma).write_bytes(b"changed")
        self.assertEqual((self.update(True)[0], self.update(True)[0]), ("snapshot", "done"))
        self.reset(self.first)
        (self.blobs / self.alpha).write_bytes(blob_bytes("alpha"))
        (self.install.state / "last-copy.json").unlink()             # the damage is remembered without the copy that found it
        with mock.patch.object(Fake, "confirm", return_value=False):
            platform = Fake(self.install.clone)
            with self.assertRaises(updater.Refused) as caught:
                updater.run_update(self.package, self.config, platform)
        self.assertEqual(caught.exception.reason, "declined")
        self.assertEqual(set(sc.accepted_losses(self.install.state)), {"blob/" + self.gamma})
        self.assertFalse((self.blobs / self.alpha).unlink())
        self.assertEqual(self.update(False)[0].reason, "originals_lost")

    def test_after_a_finished_update_the_programs_beside_the_launcher_answer_and_not_the_former_kept_ones(self):
        programs, state = self.install.clone / "apps" / "updater", self.install.state
        programs.mkdir(parents=True)
        (programs / "ops.py").write_text("# of the new version\n")
        (state / "commands.json").write_text(json.dumps({"resume": ["python3", str(state / "updates" / "u1" / "ops.py")]}))
        self.assertEqual(self.update(None)[0], "done")
        self.assertEqual(json.loads((state / "commands.json").read_text())["resume"][1], str(state / "ops.py"))
        self.assertEqual((state / "ops.py").read_text(), "# of the new version\n")

    def test_the_dialog_is_a_script_macos_can_read_and_stops_unless_the_person_goes_on(self):
        platform, scripts = updater.MacPlatform(self.config), []
        platform._osascript = lambda script: scripts.append(script) or mock.Mock(returncode=1, stdout="")
        self.assertFalse(platform.accept_losses("Lost files", 'missing: "Договор \\ аренды.txt"\nsecond line'))
        platform.confirm("Update plan", 'Goes on without "Договор.txt"')
        platform.notify("Update refused", 'Lost: "Договор.txt"')
        self.assertIn('default button "Stop"', scripts[0])
        for number, script in enumerate(scripts):
            done = ops.subprocess.run(["osacompile", "-o", str(self.install.base / f"{number}.scpt"), "-e", script], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
