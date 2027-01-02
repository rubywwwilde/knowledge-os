"""Synthetic installer checks with the ordinary adoption backup and the graph's in-memory Lake."""
from __future__ import annotations

import io
import json
import os
import plistlib
import sqlite3
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing, redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

import graph_setup as setup
import test_legacy_launch
import upgrade_picker


class Installer(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.out = stack.enter_context(redirect_stdout(io.StringIO()))
        self.err = stack.enter_context(redirect_stderr(io.StringIO()))
        prior = test_legacy_launch.AdoptionLauncher()
        self.addCleanup(prior.doCleanups)
        prior.setUp()
        ctx, info = prior.ctx, prior.info
        self.ctx = ctx
        self.graph = Path(info["roots"]["graph"])
        with closing(sqlite3.connect(self.graph / "graph.sqlite")) as db:
            db.executescript("CREATE TABLE meta(key, value); INSERT INTO meta VALUES('store_id','first');")
        raw = plistlib.dumps(test_legacy_launch.launch.prepare(ctx, info))
        ctx["plist"].write_bytes(raw)
        record = dict(phase="done", target=ctx["target"], info=info, proposal=setup.bridge.digest(raw))
        ctx.update(operation_id="run", record=record, home=ctx["run"].parent, graph_locks=(0,))
        (ctx["home"] / "bridge.json").write_text(json.dumps(record))
        (ctx["run"] / "prepared.plist").write_bytes(raw)
        manifest = (ctx["state"] / "adoption.json").read_bytes()
        self.status = dict(release=dict(commit=ctx["target"], manifestDigest=setup.bridge.digest(manifest)),
                           services={k: dict(state="disabled") for k in ("graph", "pipeline", "search")})
        stack.enter_context(patch.multiple(setup.bridge, APP=ctx["clone"], revision=lambda _: ctx["target"],
                                           verify_launcher=lambda *args: None))
        self.verify_checkout = setup._verify_checkout
        self.checkout = stack.enter_context(patch.object(setup, "_verify_checkout"))
        stack.enter_context(patch.object(upgrade_picker, "_verify_commit"))
        stack.enter_context(patch.object(setup.bridge.legacy_launch, "_status", return_value=self.status))

    def test_child_gets_identity_only_on_stdin(self):
        def child(command, **options):
            self.assertNotIn("Example", str(command) + str(options["env"]))
            self.assertEqual(json.loads(options["input"])["forms"], ["Alex Example", "Alex"])
            self.assertTrue(options["pass_fds"])
            return setup.subprocess.CompletedProcess(command, 0, b'{"state":"done"}')

        with patch.object(setup.subprocess, "run", side_effect=child) as spawned:
            setup.setup(self.ctx, " Alex Example ", ["Alex"])
        spawned.assert_called_once()
        self.assertNotIn("Alex", self.out.getvalue() + self.err.getvalue())

    def test_run_key_is_in_the_childs_environment_and_only_its_hash_on_disk_and_leaves_every_way(self):
        import hashlib
        seen = {}

        def child(command, **options):
            key = options["env"]["KOS_GRAPH_MCP_KEY"]
            path = self.ctx["state"] / setup.KEY_FILE
            seen.update(mode=path.stat().st_mode & 0o777, held=path.read_text().strip(), key=key)
            self.assertEqual(seen["held"], hashlib.sha256(key.encode()).hexdigest())
            self.assertNotIn(key, str(command) + options["input"].decode())
            if self.fails:
                raise setup.subprocess.TimeoutExpired(command, 180)
            return setup.subprocess.CompletedProcess(command, 0, b'{"state":"done"}')

        for self.fails in (False, True):
            (self.ctx["state"] / setup.KEY_FILE).write_text("left by a cut run")
            with patch.object(setup.subprocess, "run", side_effect=child):
                if self.fails:
                    with self.assertRaises(RuntimeError):
                        setup.setup(self.ctx, "Alex Example", [])
                else:
                    setup.setup(self.ctx, "Alex Example", [])
            self.assertEqual(seen["mode"], 0o600)
            self.assertFalse((self.ctx["state"] / setup.KEY_FILE).exists())
            self.assertNotIn(seen["key"], self.out.getvalue() + self.err.getvalue())

    def test_invalid_identity_never_reaches_the_writer(self):
        with patch.object(setup, "_run") as run:
            for name, aliases in (("  ", []), ("123", []), ("A", ["\x00x"]), ("A", ["a\nb"]), ("A", "one")):
                with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "owner_invalid"):
                    setup.setup(self.ctx, name, aliases)
            run.assert_not_called()

    def test_changed_release_plist_or_listener(self):
        status = self.status["release"]
        with patch.dict(status, manifestDigest="other"), self.assertRaisesRegex(RuntimeError, "graph_target_changed"):
            setup.setup(self.ctx, "A", [])
        with patch.object(setup.bridge, "verify_launcher", side_effect=RuntimeError("listener_mismatch")), \
                self.assertRaisesRegex(RuntimeError, "graph_target_changed"):
            setup.setup(self.ctx, "A", [])
        self.ctx["plist"].write_bytes(b"changed")
        self.assertEqual(setup.eligibility(self.ctx), "blocked")
        self.assertEqual(self.ctx["graph_reason"], "graph_target_changed")

    def installed_checkout(self):
        """Replace the launch fixture's simulated revision with a local synthetic release."""
        ctx = self.ctx
        root = ctx["clone"]

        def git(*args):
            return setup.bridge.git(root, "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                                    "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", *args)

        writer = root / "apps/graph/src/guard.py"
        writer.parent.mkdir(parents=True)
        writer.write_text("# released\n")
        git("init", "-q")
        git("add", "--force", ".")
        git("commit", "-qm", "Synthetic installed version")
        target = git("rev-parse", "HEAD").decode().strip()
        ctx["target"] = ctx["record"]["target"] = target
        (ctx["home"] / "bridge.json").write_text(json.dumps(ctx["record"]))
        manifest = setup.bridge.legacy_launch._manifest(ctx, ctx["record"]["info"])
        self.status["release"] = dict(commit=target, manifestDigest=setup.bridge.digest(manifest))
        self.checkout.side_effect = self.verify_checkout
        setup._active(ctx)  # The checkout was clean when the installer offered the dialog.
        return writer, git

    def test_a_graph_that_its_settings_hold_is_active_and_one_without_its_file_is_not(self):
        ready = dict(state="idle", phase="ready", starts=1, reason=None, latestError=None, stopped=False)
        graph = dict(state="unavailable", phase=None, latestError=None, stopped=False)
        with patch.dict(self.status["services"], pipeline=ready, search=ready, graph=dict(graph, reason="key_by_variable")):
            setup._active(self.ctx)
        with patch.dict(self.status["services"], pipeline=ready, search=ready, graph=dict(graph, reason="graph_not_set_up")), \
                self.assertRaisesRegex(RuntimeError, "graph_target_changed"):
            setup._active(self.ctx)

    def test_same_head_writer_edit_during_dialog(self):
        writer, git = self.installed_checkout()
        writer.write_text("# edited during the dialog\n")
        with patch.object(setup, "_backup") as backup, self.assertRaisesRegex(RuntimeError, "graph_target_changed"):
            setup.setup(self.ctx, "Alex", [])
        backup.assert_not_called()
        git("add", "apps/graph/src/guard.py")
        writer.write_text("# released\n")  # A staged edit can be hidden by the working copy.
        with self.assertRaisesRegex(RuntimeError, "graph_target_changed"):
            setup._active(self.ctx)
        self.assertEqual(git("rev-parse", "HEAD").decode().strip(), self.ctx["target"])

    def test_same_head_untracked_module_during_copy_check(self):
        writer, git = self.installed_checkout()

        def checking(*args, **kwargs):
            (writer.parent / "another.py").write_text("# added while verifying the backup\n")
            return "first", 2

        with patch.object(setup, "_backup", side_effect=checking) as backup, self.assertRaisesRegex(
                RuntimeError, "graph_target_changed"):
            setup.setup(self.ctx, "Alex", [])
        backup.assert_called_once()
        self.assertEqual(git("rev-parse", "HEAD").decode().strip(), self.ctx["target"])
        self.assertEqual(setup.eligibility(self.ctx), "blocked")
        self.assertEqual(self.ctx["graph_reason"], "graph_target_changed")

    def test_copy_payload_and_receipt_are_rechecked(self):
        key = self.ctx["record"]["info"]["whole_store_copy"]["id"]
        folder = self.ctx["backups"] / key
        for entry in ("blob", "receipt"):
            if entry == "blob":
                next((folder / "blob").iterdir()).write_bytes(b"damaged")
            else:
                (folder / setup.store_copy.COPY_FILE).write_bytes(b"changed")
            with self.subTest(entry), self.assertRaisesRegex(RuntimeError, "incomplete_backup"):
                setup.setup(self.ctx, "A", [])

    def test_updater_lock_refuses_concurrent_setup(self):
        lock = setup.updater.UpdaterLock(self.ctx["state"])
        self.assertTrue(lock.acquire("update"))
        self.addCleanup(lock.release)
        with self.assertRaisesRegex(RuntimeError, "graph_busy"):
            setup.setup(self.ctx, "A", [])


@unittest.skipUnless(sys.version_info >= (3, 14), "use the pipeline Python for the graph store")
class FirstGraph(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.log = stack.enter_context(redirect_stderr(io.StringIO()))
        graph = Path(__file__).resolve().parents[1] / "graph"
        stack.enter_context(patch.object(sys, "path", [str(graph / "src"), str(graph / "tests"), *sys.path]))
        from fakelake import FakeLake
        from kos_graph.store import Store
        from kos_graph.extraction.index import ObjectIndex
        self.index, self.store, self.lake = ObjectIndex, Store, FakeLake()
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "graph"
        self.export = self.path / setup.MENTIONS
        with closing(Store.open(self.path)) as store:
            self.request = dict(graph=str(self.path), data=str(self.root), port=8123, head=0, store_id=store.meta("store_id"),
                                operation="pick", run="setup", forms=None, interval=None, mentions=str(self.export))
        with closing(sqlite3.connect(self.root / "sync.sqlite")) as db:
            db.execute("CREATE TABLE events(seq_num INTEGER PRIMARY KEY, name TEXT, args TEXT)")
        self.dispatch = self.lake.call
        self.lake.call = self.sync

    def sync(self, tool, args):
        if tool not in ("create_type", "create_object"):
            return self.dispatch(tool, args)
        expected = args.pop("expectedHistoryHead")
        with closing(sqlite3.connect(self.root / "sync.sqlite")) as db, db:
            head, = db.execute("SELECT COUNT(*) FROM events").fetchone()
            if head != expected:
                raise RuntimeError("stale history")
            result = self.dispatch(tool, args)
            record = dict(id=result["id"], name=args["name"], channel="mcp", client="kos-graph/setup",
                          typeId=args.get("typeId", "system:type"))
            db.execute("INSERT INTO events VALUES(?, 'v1.ObjectCreated', ?)", (head + 1, json.dumps(record)))
            return result

    def test_intervening_change_blocks_setup_and_never_replays(self):
        def intervene(tool, args):
            if tool == "create_object":
                with closing(sqlite3.connect(self.root / "sync.sqlite")) as db, db:
                    db.execute("INSERT INTO events(seq_num) VALUES (2)")
            return self.sync(tool, args)
        self.lake.call = intervene
        for _ in range(2):
            with self.assertRaisesRegex(Exception, "setup_incomplete"):
                self.graph()
        self.assertEqual(self.lake.events, 1)
        self.assertFalse(self.export.exists())

    def test_mismatched_persisted_write_is_not_success(self):
        def mismatch(tool, args):
            result = self.sync(tool, args)
            if tool == "create_type":
                return {**result, "id": "other"}
            return result
        self.lake.call = mismatch
        with self.assertRaisesRegex(Exception, "setup_incomplete"):
            self.graph()
        self.assertEqual(self.lake.events, 1)
        self.assertFalse(self.export.exists())

    def graph(self, write=True):
        forms = ["Айгүл O’Neil", "Айгүл", "A. — Example", "айгүл"] if write else None
        return setup._graph(dict(self.request, forms=forms), transport=self.lake)

    def test_manual_person_stays_separate_and_repeat_is_read_only(self):
        manual = self.lake.t_create_type("Person")
        self.assertEqual(self.graph(False)["state"], "fresh")
        self.assertEqual(self.lake.events, 1)
        result = self.graph()
        self.assertEqual(result["mode"], "separate_user_types")
        self.assertEqual(self.lake.events, 3)
        self.assertEqual(self.lake.objs[manual["id"]]["name"], "Person")
        self.assertTrue(json.loads(self.export.read_bytes())["roots"])
        with closing(self.store.open(self.path, write=False)) as store:
            self.assertEqual(self.index(store).owner().forms(), ["Айгүл O’Neil", "Айгүл", "A. — Example"])
            self.assertEqual(store.meta("separate_user_types"), result["marker"])
            self.assertEqual(store.meta("separate_marker_type_id"), result["marker_type"])
        original = self.export.read_bytes()
        self.assertEqual(self.graph(False)["state"], "existing")
        with self.assertRaisesRegex(RuntimeError, "graph_existing"):
            self.graph()
        self.assertEqual(self.export.read_bytes(), original)
        self.assertEqual(self.lake.events, 3)
        self.assertNotIn("Айгүл", self.log.getvalue())

    def test_empty_library_and_late_competing_export(self):
        publish = setup._publish

        def competing(path, document):
            path.write_bytes(b"belongs to someone else")
            publish(path, document)

        with patch.object(setup, "_publish", side_effect=competing), self.assertRaisesRegex(RuntimeError, "graph_export_failed"):
            self.graph()
        self.assertEqual(self.export.read_bytes(), b"belongs to someone else")
        self.assertEqual(self.lake.events, 2)

    def test_stale_history_blocks_both_paths(self):
        with closing(sqlite3.connect(self.root / "sync.sqlite")) as db:
            db.executescript("INSERT INTO events(seq_num) VALUES(1)")
        for write in (False, True):
            with self.assertRaisesRegex(RuntimeError, "incomplete_backup"):
                self.graph(write)
        self.assertEqual(self.lake.events, 0)

    def test_foreign_mark_or_assertion(self):
        for kind, refusal in (("Assertion", "assertion_conflict"), ("kos-graph test lake", "other_graph")):
            self.lake.t_create_type(kind)
            with self.assertRaisesRegex(RuntimeError, refusal):
                self.graph()
        self.assertFalse(self.lake.writes())
        self.assertFalse(self.export.exists())

    def test_ambiguous_write_is_never_replayed(self):
        from fakelake import Crash
        self.lake.crash_after_event = 1
        with self.assertRaises(Crash):
            self.graph()
        with self.assertRaisesRegex(Exception, "setup_incomplete"):
            self.graph()
        self.assertEqual(self.lake.events, 1)
        with closing(self.store.open(self.path, write=False)) as store:
            self.assertTrue(store.meta("separate_setup_pending"))
            self.assertIsNone(self.index(store).owner())

    def test_lost_object_response_on_the_mcp_transport(self):
        # Keep the real client and guard. Lose the HTTP reply after the fake
        # server committed its second write, before the client sees its ID.
        def reply(request, timeout):
            self.assertEqual(request.full_url, "http://127.0.0.1:8123/mcp")
            body = json.loads(request.data)
            data = {}
            if body["method"] == "tools/call":
                tool = body["params"]["name"]
                data["structuredContent"] = self.lake.call(tool, body["params"]["arguments"])
                if tool == "create_object":
                    raise TimeoutError()
            response = io.BytesIO(json.dumps({"result": data}).encode())
            response.headers = {}
            return response

        with patch("kos_graph.lake._OPENER.open", side_effect=reply), self.assertRaisesRegex(RuntimeError, "setup_incomplete"):
            setup._graph(dict(self.request, forms=["Alex"]))
        with self.assertRaisesRegex(Exception, "setup_incomplete"):
            self.graph()
        self.assertEqual(self.lake.events, 2)
        self.assertFalse(self.export.exists())

    def test_store_does_not_migrate_or_replace_a_changed_schema(self):
        with closing(sqlite3.connect(self.path / "graph.sqlite")) as db:
            db.executescript("UPDATE meta SET value='1' WHERE key='schema_version'")
        with self.assertRaisesRegex(RuntimeError, "graph_target_changed"):
            self.graph()
        self.assertEqual(self.lake.events, 0)

    def test_bound_without_owner_or_export_cannot_resume(self):
        with patch.object(self.index, "add_object", side_effect=RuntimeError("cut")), self.assertRaisesRegex(
                RuntimeError, "setup_incomplete"):
            self.graph()
        for write in (False, True):
            with self.assertRaisesRegex(RuntimeError, "setup_incomplete"):
                self.graph(write)
        self.assertEqual(self.lake.events, 2)

    def test_existing_owner_is_never_extended(self):
        with closing(self.store.open(self.path)) as store:
            self.index(store).add_object("person", "Original", [], owner=True, run="before")
        with self.assertRaisesRegex(RuntimeError, "setup_incomplete"):
            self.graph()
        with closing(self.store.open(self.path, write=False)) as store:
            self.assertEqual(self.index(store).owner().forms(), ["Original"])
        self.assertEqual(self.lake.events, 0)

    def test_graph_with_previous_history(self):
        with closing(self.store.open(self.path)) as store:
            store.start_run("before", "process")
        with self.assertRaisesRegex(RuntimeError, "setup_incomplete"):
            self.graph()
        self.assertEqual(self.lake.events, 0)

    def test_conflicting_config_files_and_links(self):
        for key, value, reason in (("store_id", "other", "graph_target_changed"), ("interval", "5", "graph_scheduled"),
                                   ("mentions", "other", "mention_conflict")):
            with patch.dict(self.request, {key: value}), self.assertRaisesRegex(RuntimeError, reason):
                self.graph()
        self.export.write_bytes(b"keep")
        with self.assertRaisesRegex(RuntimeError, "mention_conflict"):
            self.graph()
        self.assertEqual(self.export.read_bytes(), b"keep")
        self.export.unlink()
        self.export.symlink_to(self.root / "missing")
        with self.assertRaisesRegex(RuntimeError, "graph_target_changed"):
            self.graph()
        self.assertEqual(self.lake.events, 0)
