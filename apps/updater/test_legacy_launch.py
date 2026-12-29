"""First-adoption launcher tests with invented roots, a private plist and no system registration."""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import socket
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import legacy_launch as launch
import store_copy


class AdoptionLauncher(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        clone, run = base / "Current app", base / "New generation"
        (clone / "apps/web/dist").mkdir(parents=True)
        (clone / "apps/web/dist/index.html").touch()
        (clone / "apps/mdfy-pipeline/.venv/bin").mkdir(parents=True)
        (clone / "apps/mdfy-pipeline/.venv/bin/python").touch()
        (clone / "apps/updater").symlink_to(Path(__file__).resolve().parent)
        (clone / "apps/server/src").mkdir(parents=True)
        (run / "backups").mkdir(parents=True)
        roots = {role: str(run / "generation" / role) for role in store_copy.ROLES}
        for root in roots.values():
            Path(root).mkdir(parents=True)
        for name in ("mdfy-pipeline/door.sqlite3", "search/index.sqlite3"):
            path = Path(roots["data"]) / name
            path.parent.mkdir()
            path.touch()
        (Path(roots["graph"]) / "graph.sqlite").touch()
        self.originals = {hashlib.sha256(body).hexdigest(): body for body in (b"early", b"current")}
        with closing(sqlite3.connect(Path(roots["data"]) / "sync.sqlite")) as db, \
                closing(sqlite3.connect(Path(roots["data"]) / "mdfy-pipeline/door.sqlite3")) as pipeline:
            db.execute("CREATE TABLE events (seq_num INTEGER PRIMARY KEY, name TEXT, args TEXT)")
            pipeline.execute("CREATE TABLE items (sha256 TEXT, source TEXT)")
            for digest, body in self.originals.items():
                blob = Path(roots["blob"]) / digest
                blob.write_bytes(body)
                args = json.dumps({"id": "file", "contentId": "sha256:" + digest})
                db.execute("INSERT INTO events (name, args) VALUES ('v1.FileVersionStarted', ?)", (args,))
                pipeline.execute("INSERT INTO items VALUES (?, ?)", (digest, str(blob)))
            pipeline.commit()
            db.commit()
            shape = store_copy.shape_of(db)
        (clone / "apps/server/src/KwizBackup.py").write_text(f"HISTORY='sync.sqlite'\nSCHEMAS={{HISTORY:{shape!r}}}\n")
        old = {role: str(base / "Earlier" / role) for role in store_copy.ROLES}
        (base / "uv").touch(mode=0o700)
        env = dict(DATA_DIR=old["data"], PORT="21997", PATH=str(base), ALLOWED_HOST="local.invalid")
        original = dict(Label="local.invented", WorkingDirectory=str(base / "Old app"), KeepAlive=True,
                        RunAtLoad=True, ProgramArguments=[str(base / "node"), "apps/server/src/main.ts"],
                        EnvironmentVariables=env)
        plist = base / "existing.plist"
        plist.write_bytes(plistlib.dumps({"ProgramArguments": ["/usr/bin/false"]}))
        self.info = dict(roots=roots, digest="a" * 64, counts={"history_head": 2, "originals_checked": 2})
        self.ctx = dict(state=run / "state", clone=clone, plist=plist, run=run, backups=run / "backups",
                        id="b" * 32, target="c" * 40, release="d01c2d5", roots=old, old=original, env=env,
                        source=base / "Old app", port=21997, emit=lambda *args, **fields: None)
        # The fixture has no git checkout or system service. Exercise the actual copy and restore tools.
        hooks = patch.multiple(store_copy.Hooks, release=lambda hooks: self.ctx["target"],
                               port_closed=lambda hooks: hooks.port == self.ctx["port"],
                               open_files=lambda hooks, roots: {"ok": len(roots) == 3, "others": []})
        hooks.start()
        self.addCleanup(hooks.stop)

    def test_recovery_point_is_bound_to_the_migrated_store_and_restores_both_versions(self):
        ctx, info = self.ctx, self.info
        launch.prepare(ctx, info)
        state = ctx["state"]
        identity = info["whole_store_copy"]
        self.assertEqual(json.loads((state / "adoption.json").read_bytes())["whole_store_copy"], identity)
        self.assertTrue(launch.ops.Ops(state).verify(identity["id"], identity["digest"]))
        receipt = json.loads((state / store_copy.LAST_COPY).read_bytes())
        self.assertEqual(receipt["id"], identity["id"])
        self.assertTrue(receipt["complete"])
        self.assertEqual(receipt["install"], store_copy.Context(state, ctx["clone"]).install)
        folder = ctx["backups"] / receipt["id"]
        record = store_copy.read_copy(folder, identity["digest"])
        self.assertEqual(record["install"], receipt["install"])
        self.assertEqual(record["roots"], info["roots"])
        self.assertEqual(record["release"], ctx["target"])
        self.assertEqual(record["history_heads"], {"-": 2})
        restored = {role: str(ctx["run"] / "independent" / role) for role in store_copy.ROLES}
        store_copy.restore_files(folder, record, restored, {})
        self.assertEqual(store_copy.rewrite_paths(restored, record["roots"], record)["rewritten"], 2)
        with closing(sqlite3.connect(Path(restored["data"]) / "sync.sqlite")) as db:
            history = db.execute("SELECT seq_num, args FROM events WHERE name='v1.FileVersionStarted' ORDER BY seq_num")
            self.assertEqual([(seq, json.loads(args)["contentId"]) for seq, args in history],
                             [(seq, "sha256:" + digest) for seq, digest in enumerate(self.originals, 1)])
        for digest, body in self.originals.items():
            self.assertEqual((Path(restored["blob"]) / digest).read_bytes(), body)

    def test_the_first_copy_says_what_another_mac_needs(self):
        """The service's own file is inert then: what it will start with is known already."""
        self.ctx["old"]["EnvironmentVariables"]["INVENTED_API_KEY"] = "invented-key-0f3a"
        launch.prepare(self.ctx, self.info)
        raw = next(self.ctx["backups"].glob("*/copy.json")).read_text()
        agent = json.loads(raw)["agent"]
        self.assertEqual((agent["label"], agent["port"], agent["settings"]),
                         ("local.invented", 21997, {"ALLOWED_HOST": "local.invalid", "KOS_LOCAL_MODELS_ONLY": "1",
                                                    "MEMORY_OS_MENTION_TYPES_FILE": self.info["roots"]["graph"] + "/mention-types.json"}))
        self.assertIn("INVENTED_API_KEY", agent["others"])
        self.assertNotIn("invented-key-0f3a", raw)

    def test_failed_capture_does_not_publish_a_receipt(self):
        with patch.object(store_copy, "make_copy", side_effect=store_copy.CopyError("insufficient_space")), \
                self.assertRaisesRegex(RuntimeError, "insufficient_space"):
            launch.prepare(self.ctx, self.info)
        self.assertFalse((self.ctx["state"] / store_copy.LAST_COPY).exists())

    def test_incomplete_generation_does_not_publish_a_receipt(self):
        (Path(self.info["roots"]["blob"]) / next(iter(self.originals))).unlink()
        with self.assertRaisesRegex(RuntimeError, "incomplete_backup"):
            launch.prepare(self.ctx, self.info)
        self.assertFalse((self.ctx["state"] / store_copy.LAST_COPY).exists())

    def test_changed_history_head_is_not_a_recovery_point(self):
        self.info["counts"]["history_head"] += 1
        with self.assertRaisesRegex(RuntimeError, "incomplete_backup"):
            launch.prepare(self.ctx, self.info)
        self.assertFalse((self.ctx["state"] / store_copy.LAST_COPY).exists())

    def test_failed_checksum_readback_does_not_publish_a_receipt(self):
        capture = store_copy.capture_closed

        def damaged(*args):
            record = capture(*args)
            (Path(record["folder"]) / "blob" / next(iter(self.originals))).write_bytes(b"wrong")
            return record

        with patch.object(store_copy, "capture_closed", damaged), self.assertRaisesRegex(RuntimeError, "incomplete_backup"):
            launch.prepare(self.ctx, self.info)
        self.assertFalse((self.ctx["state"] / store_copy.LAST_COPY).exists())
        self.assertFalse((self.ctx["state"] / "adoption.json").exists())

    def test_offline_setup_binds_real_plist_and_current_commands(self):
        ctx, roots = self.ctx, self.info["roots"]
        before = ctx["plist"].read_bytes()
        with patch("subprocess.Popen", side_effect=AssertionError("no trial service")):
            proposed = launch.prepare(ctx, self.info)
        self.assertEqual(before, ctx["plist"].read_bytes())
        self.assertEqual(ctx["env"]["DATA_DIR"], ctx["roots"]["data"])
        self.assertEqual(proposed["Label"], ctx["old"]["Label"])
        self.assertEqual(proposed["KeepAlive"], {"SuccessfulExit": False})
        state = ctx["state"]
        self.assertEqual(proposed["ProgramArguments"],
                         [sys.executable, str(state / "launcher.py"), "--state", str(state), "--", *ctx["old"]["ProgramArguments"]])
        self.assertEqual(proposed["WorkingDirectory"], str(ctx["clone"]))
        env = proposed["EnvironmentVariables"]
        self.assertEqual((env["DATA_DIR"], env["BLOB_DIR"], env["GRAPH_DATA_DIR"]), tuple(roots[r] for r in store_copy.ROLES))
        self.assertEqual(env["KOS_LOCAL_MODELS_ONLY"], "1")
        self.assertEqual(env["MEMORY_OS_MENTION_TYPES_FILE"], str(Path(roots["graph"]) / "mention-types.json"))
        self.assertEqual(env["ALLOWED_HOST"], ctx["env"]["ALLOWED_HOST"])
        self.assertEqual(env["PORT"], ctx["env"]["PORT"])
        self.assertEqual(env["WEB_DIR"], str(ctx["clone"] / "apps/web/dist"))
        for name in ("agent.json", "launcher-config.json", "setup.json"):
            self.assertEqual(json.loads((state / name).read_text())["plist"], str(ctx["plist"]))
        self.assertEqual(store_copy.Context(state, ctx["clone"]).roots, roots)
        self.assertFalse(store_copy.disks_missing(state))
        for name in ("Update.command", "Status.command", "store"):
            self.assertTrue(os.access(state / "commands" / name, os.X_OK))
        self.assertIn(str(ctx["plist"]), (state / "commands/update.conf").read_text())
        self.assertTrue((state / "launcher-installed").is_file())
        with self.assertRaisesRegex(RuntimeError, "state_already_exists"):
            launch.prepare(ctx, self.info)

    def test_the_tools_known_at_the_upgrade_are_found_by_a_later_update_from_finder(self):
        ctx, base = self.ctx, self.ctx["run"].parent

        def tools(name, programs):
            folder = base / name
            folder.mkdir()
            for program in programs:
                (folder / program).touch(mode=0o700)
            return folder

        # The checkout's Upgrade.command: only the person's own PATH names pnpm, and Node is the app's. The one file: its private set.
        (base / "node").touch(mode=0o700)
        own, private = tools("own", ("node", "pnpm", "uv")), tools("private", ("node", "pnpm", "uv"))
        for bin_folder, expected in ((None, dict(node=base, pnpm=own, uv=own)), (private, dict(node=private, pnpm=private, uv=private))):
            with self.subTest(private=bin_folder is not None):
                run = base / f"run {expected['pnpm'].name}"
                ctx.update(state=run / "state", backups=run / "backups", tools_bin=bin_folder)
                ctx["backups"].mkdir(parents=True)
                with patch.dict(os.environ, {"PATH": f"{own}:/usr/bin:/bin"}):
                    ctx["plist"].write_bytes(plistlib.dumps(launch.prepare(ctx, dict(self.info))))
                config = launch.updater.Config(ctx["clone"], ctx["state"], ctx["plist"])
                with patch.dict(os.environ, {"PATH": "/usr/bin:/bin", "HOME": str(base)}), \
                        patch.object(launch.updater, "USUAL_TOOL_FOLDERS", (), create=True):
                    self.assertEqual(launch.updater.find_tools(config), {name: str(folder / name) for name, folder in expected.items()})

    def test_unselected_mention_file_is_not_enabled_by_upgrade(self):
        path = Path(self.info["roots"]["graph"]) / "mention-types.json"
        path.write_text("preserve")
        document = launch.prepare(self.ctx, self.info)
        self.assertNotIn("MEMORY_OS_MENTION_TYPES_FILE", document["EnvironmentVariables"])
        self.assertEqual(path.read_text(), "preserve")

    def test_existing_model_settings_and_moved_mentions(self):
        ctx = self.ctx
        old_graph, graph = Path(ctx["roots"]["graph"]), Path(self.info["roots"]["graph"])
        old_graph.mkdir(parents=True)
        for folder in (graph, old_graph):
            (folder / "types.json").write_text("{}")
        ctx["env"]["MEMORY_OS_MENTION_TYPES_FILE"] = str(old_graph / "types.json")
        (Path(self.info["roots"]["data"]) / "models.toml").write_text("# invented\n")
        env = launch.prepare(ctx, self.info)["EnvironmentVariables"]
        self.assertEqual(env["MEMORY_OS_MENTION_TYPES_FILE"], str(graph / "types.json"))
        self.assertNotIn("KOS_LOCAL_MODELS_ONLY", env)

    def test_a_download_without_the_daily_copy_stops_before_staging(self):
        updater = self.ctx["clone"] / "apps/updater"
        source = updater.resolve()
        updater.unlink()
        updater.mkdir()
        for path in source.iterdir():
            if path.is_file() and path.name != "care.py":
                (updater / path.name).symlink_to(path)
        with self.assertRaisesRegex(RuntimeError, "updater_files_missing"):
            launch.preflight(self.ctx)

    def test_bad_inputs_stop_before_staging(self):
        for key, value, code in (("KWIZ_PROFILE", "other", "protected"),
                                 ("SEARCH_EMBEDDING_MODEL", self.ctx["roots"]["data"] + "/weights", "unsupported_tool"),
                                 ("MEMORY_OS_MENTION_TYPES_FILE", "relative", "unsupported_mention"),
                                 ("KOS_LOCAL_MODELS_ONLY", "0", "invalid_local")):
            with self.subTest(code), patch.dict(self.ctx["env"], {key: value}), self.assertRaisesRegex(RuntimeError, code):
                launch.preflight(self.ctx)
        (self.ctx["clone"] / "apps/web/dist/index.html").unlink()
        with self.assertRaisesRegex(RuntimeError, "web_build_missing"):
            launch.preflight(self.ctx)
        self.assertFalse(self.ctx["state"].exists())

    def startup(self):
        launch.prepare(self.ctx, self.info)
        manifest = (self.ctx["state"] / "adoption.json").read_bytes()
        self.release = {"commit": self.ctx["target"], "manifestDigest": hashlib.sha256(manifest).hexdigest()}
        self.waiting = dict(state="starting", phase="starting", starts=1, reason="worker_unavailable",
                            latestError=None, stopped=False)
        self.graph = dict(state="unavailable", phase=None, reason="pipeline_not_ready", latestError=None, stopped=False)
        self.ready = dict(state="idle", phase="ready", starts=1, reason=None, latestError=None, stopped=False)
        self.events = []
        self.ctx["emit"] = lambda event, **fields: self.events.append(event)

    def timed_check(self, services, running=lambda: True):
        self.elapsed = 0

        def advance(seconds):
            self.elapsed += seconds

        def status(port):
            return dict(release=self.release, services=services(self.elapsed))

        with patch.object(launch, "time") as clock, patch.object(launch, "_status", side_effect=status):
            clock.monotonic.side_effect = lambda: self.elapsed
            clock.sleep.side_effect = advance
            launch.check(self.ctx, self.info, running)

    def test_slow_first_start_waits_for_pipeline_then_search_and_real_store_health(self):
        self.startup()

        def services(seconds):
            if seconds < 82:
                return dict(pipeline=self.waiting, search=self.waiting, graph=self.graph)
            return dict(pipeline=self.ready, search=self.waiting if seconds < 99 else self.ready,
                        graph=dict(state="unavailable", reason="model_not_configured"))

        self.timed_check(services)
        self.assertEqual(self.elapsed, 99)
        self.assertEqual(self.events, ["SERVICE_START_PENDING", "ACTIVE_GENERATION_VERIFIED"])
        self.events.clear()
        with patch.object(launch.ops.Ops, "healthy", return_value=False), self.assertRaisesRegex(RuntimeError, "service_unhealthy"):
            self.timed_check(services)
        self.assertLessEqual(self.elapsed, 100)
        self.assertNotIn("ACTIVE_GENERATION_VERIFIED", self.events)

    def test_startup_extension_is_bounded_and_stops_on_failure(self):
        self.startup()
        pending = dict(pipeline=self.waiting, search=self.waiting, graph=self.graph)
        with self.assertRaisesRegex(RuntimeError, "service_unhealthy"):
            self.timed_check(lambda seconds: pending)
        self.assertEqual(self.elapsed, 180)
        self.assertEqual(self.events, ["SERVICE_START_PENDING"])
        failed = dict(phase="down", state="restarting", starts=1, reason="startup_timeout", stopped=False)
        a_file = {"reason": "media_not_configured", "at": "2026-01-02T03:04:05.000Z"}
        for failure in (dict(pending, pipeline=dict(self.waiting, starts=2)),
                        dict(pending, search=dict(failed, latestError={"reason": "startup_timeout"})),
                        # A newer fault of one file stands in the place of the failed start.
                        dict(pending, pipeline=dict(failed, latestError=a_file)),
                        dict(pending, search=dict(self.waiting, state="restarting")),
                        dict(pending, search=dict(self.ready, state="stopped", stopped=True, reason="repeating_failure")),
                        dict(pending, graph=dict(self.graph, state="stopped", stopped=True, reason="repeating_failure")),
                        dict(pending, graph=dict(self.graph, reason="module_missing")), {}):
            for onset in (0, 75):
                with self.subTest(failure=failure, onset=onset), self.assertRaisesRegex(RuntimeError, "service_unhealthy"):
                    self.timed_check(lambda seconds: pending if seconds < onset else failure)
                self.assertEqual(self.elapsed, 60 if onset == 0 else 75.5)

    def test_a_fault_that_is_not_of_the_start_does_not_cut_the_wait(self):
        """`latestError` is the newest fault of any kind: one file, one note, one graph run, also from before the update."""
        self.startup()
        off = dict(state="unavailable", phase=None, reason="model_not_configured", latestError=None, stopped=False)

        def fault(reason):
            return {"reason": reason, "at": "2026-01-02T03:04:05.000Z"}

        def late(**rows):
            """Search is ready after 99 seconds."""
            rows = dict(dict(pipeline=self.ready, search=self.waiting, graph=off), **rows)
            return lambda seconds: rows if seconds < 99 else dict(rows, search=dict(rows["search"], state="ready", phase="ready", reason=None))

        cases = [late(pipeline=dict(self.ready, latestError=fault(reason)))
                 for reason in ("media_not_configured", "source_unreadable", "pandoc_not_configured", "harness_profile_refused")]
        cases += [late(search=dict(self.waiting, latestError=fault("note_send_failed"))),
                  late(graph=dict(off, latestError=fault("time_limit"))),
                  # What the reading of a ready child's status said is no fault of its start either.
                  late(pipeline=dict(self.ready, state="stalled", reason="status_timeout", latestError=fault("status_timeout"))),
                  late(pipeline=dict(self.ready, state="unknown", reason="generation_changed")),
                  # A key that is not on this Mac keeps the graph waiting, not the start.
                  late(graph=dict(off, reason="key_missing")),
                  # The server itself closes search and starts it anew when it learns the pipeline's stream only after search began.
                  late(search=dict(self.waiting, state="stopping", phase="stopping", reason=None))]
        for number, services in enumerate(cases):
            with self.subTest(number):
                self.events.clear()
                self.timed_check(services)
                self.assertEqual((self.elapsed, self.events), (99, ["SERVICE_START_PENDING", "ACTIVE_GENERATION_VERIFIED"]))

    def test_a_setting_that_keeps_the_graph_from_running_does_not_stop_the_upgrade(self):
        """The earlier build judged the graph by the same settings, and the upgrade changes none of them."""
        self.startup()
        for reason in ("key_by_variable", "egress_none", "harness_egress_none", "harness_not_configured", "harness_key_by_variable",
                       "harness_profile_refused", "spend_cap_invalid"):
            graph = dict(state="unavailable", phase=None, reason=reason, latestError=None, stopped=False)
            for late in (False, True):                  # and the slow first start of search is waited for as with any other graph
                with self.subTest(reason=reason, late=late):
                    self.events.clear()
                    self.timed_check(lambda seconds: dict(pipeline=self.ready, search=self.waiting if late and seconds < 99 else self.ready, graph=graph))
                    self.assertEqual(self.elapsed, 99 if late else 0)
                    self.assertIn("ACTIVE_GENERATION_VERIFIED", self.events)
        # Its file is in the new store: a graph that is called not set up looks for it at a wrong place.
        with self.assertRaisesRegex(RuntimeError, "service_unhealthy"):
            self.timed_check(lambda seconds: dict(pipeline=self.ready, search=self.ready, graph=dict(state="unavailable", reason="graph_not_set_up")))

    def test_a_late_answer_does_not_cut_the_wait_and_a_closed_port_does(self):
        self.startup()
        pending = dict(pipeline=self.waiting, search=self.waiting, graph=self.graph)
        ready = dict(pipeline=self.ready, search=self.ready, graph=dict(self.graph, reason="model_not_configured"))

        def services(error):
            def answer(seconds):
                if 75 <= seconds < 76:
                    raise error
                return pending if seconds < 99 else ready
            return answer

        self.timed_check(services(socket.timeout("timed out")))
        self.assertEqual(self.elapsed, 99)
        with self.assertRaisesRegex(RuntimeError, "service_unhealthy"):
            self.timed_check(services(ConnectionRefusedError()))
        self.assertEqual(self.elapsed, 75.5)

    def closed_until(self, seconds, happens=lambda seconds: None):
        """The answers of a server that opens its port so late, as one that replays a long history does."""
        ready = dict(pipeline=self.ready, search=self.ready, graph=dict(self.graph, reason="model_not_configured"))

        def answer(now):
            happens(now)
            if now < seconds:
                raise ConnectionRefusedError
            return ready
        return answer

    def test_a_port_that_opens_late_is_waited_for_and_one_that_stays_closed_is_a_library_in_preparation(self):
        self.startup()
        self.timed_check(self.closed_until(61))
        self.assertEqual((self.elapsed, self.events), (61, ["SERVICE_START_PENDING", "ACTIVE_GENERATION_VERIFIED"]))
        with self.assertRaisesRegex(RuntimeError, "service_preparing"):
            self.timed_check(self.closed_until(1000))
        self.assertEqual(self.elapsed, 180)
        for ends, elapsed in ((0, 60), (90, 90.5)):
            with self.subTest(ends=ends), self.assertRaisesRegex(RuntimeError, "service_unreachable"):
                self.timed_check(self.closed_until(1000), lambda: self.elapsed < ends)
            self.assertEqual(self.elapsed, elapsed)

    def test_a_server_that_ends_before_it_listens_ends_the_wait_at_once(self):
        self.startup()
        for name in ("start-failures.json", "status.json"):
            record = self.ctx["state"] / name

            def fails(now):
                if now == 70:
                    record.write_text(json.dumps([{"reason": "exit_1", "at": 2}]))
            for earlier in (False, True):                       # the record of an attempt before this one says nothing of this start
                record.write_text(json.dumps([{"reason": "exit_1", "at": 1}])) if earlier else record.unlink(missing_ok=True)
                with self.subTest(name=name, earlier=earlier):
                    with self.assertRaisesRegex(RuntimeError, "service_unreachable"):
                        self.timed_check(self.closed_until(1000, fails))
                    self.assertEqual(self.elapsed, 70)
                    self.timed_check(self.closed_until(61))
                    self.assertEqual(self.elapsed, 61)
            record.unlink()

    def test_post_commit_waits_for_real_binding_and_rejects_wrong_service_or_store(self):
        ctx = self.ctx
        launch.prepare(ctx, self.info)
        manifest = (ctx["state"] / "adoption.json").read_bytes()
        release = {"commit": ctx["target"], "manifestDigest": hashlib.sha256(manifest).hexdigest()}
        services = dict(pipeline=dict(phase="ready", starts=1), search=dict(phase="ready", starts=1),
                        graph=dict(state="unavailable", reason="model_not_configured"))
        status = dict(release=release, services=services)
        with patch.object(launch, "_status", side_effect=[OSError(), dict(status, services={}), status]), patch("time.sleep"):
            launch.check(ctx, self.info, lambda: True)
        with patch.object(launch, "_status", return_value=dict(status, release=dict(release, manifestDigest="wrong"))):
            with self.assertRaisesRegex(RuntimeError, "active_release_mismatch"):
                launch.check(ctx, self.info, lambda: True)
        (Path(self.info["roots"]["graph"]) / "graph.sqlite").unlink()
        with self.assertRaisesRegex(RuntimeError, "active_database_missing"):
            launch.check(ctx, self.info, lambda: True)
        (Path(self.info["roots"]["data"]) / "sync.sqlite").unlink()
        with self.assertRaisesRegex(RuntimeError, "active_store_mismatch"):
            launch.check(ctx, self.info, lambda: True)


if __name__ == "__main__":
    unittest.main()
