"""Exercise the standalone command in a disposable home, with no network or dialogs."""
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import legacy_upgrade as bridge
import store_copy
import test_upgrade_picker as picker_fixture


COMMAND = Path(__file__).resolve().with_name("KWIZ.command")
PUBLISHED = dict(tag_name="v1.2.3", published_at="2026-12-25T12:00:00Z", draft=False, prerelease=False)
TAG = PUBLISHED["tag_name"]
NEXT = "v1.2.4"
COMMITS = {TAG: "1" * 40, NEXT: "2" * 40}


class Home(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.enter = stack.enter_context
        self.home = Path(self.enter(tempfile.TemporaryDirectory())).resolve()
        self.addCleanup(os.umask, os.umask(0o077))
        self.enter(patch.object(sys, "path", sys.path.copy()))
        self.enter(patch.dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                              GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file", LANG="en_US.UTF-8",
                              TMPDIR=tempfile.gettempdir(), PATH="/usr/bin:/bin:/usr/sbin:/sbin", clear=True))
        self.out = self.enter(redirect_stdout(io.StringIO()))
        self.log = self.enter(redirect_stderr(io.StringIO()))
        directory = self.home / "Один файл"
        directory.mkdir()
        script = shutil.copy2(COMMAND, directory / COMMAND.name)
        loader = importlib.machinery.SourceFileLoader("one_file", str(script))
        self.cmd = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        self.enter(patch.dict(sys.modules, {loader.name: self.cmd}))
        self.enter(patch.object(sys, "argv", [str(script)]))
        loader.exec_module(self.cmd)
        self.root = self.home / "Library/Application Support/KWIZ Releases"
        self.app = self.home / "Сборка приложения"


class Release(Home):
    def test_latest_checks_http_status_and_rejects_malformed_responses(self):
        data = json.dumps(PUBLISHED).encode("utf-8")
        with patch.object(self.cmd, "command", return_value=data + b"200") as request:
            self.assertEqual(self.cmd.latest(), TAG)
            args = request.call_args.args
            self.assertIn("https://api.github.com/repos/rubywwwilde/knowledge-os/releases/latest", args)
            self.assertIn("=https", args)
            for response, reason in ((data + b"404", "no_release"), (data + b"503", "github"),
                                     (b"private-marker200", "metadata"), (b"[]200", "metadata")):
                with self.subTest(response=response), self.assertRaisesRegex(RuntimeError, reason):
                    request.return_value = response
                    self.cmd.latest()
        self.assertNotIn("private-marker", self.out.getvalue() + self.log.getvalue())

    def test_only_published_numeric_stable_versions(self):
        self.assertEqual(self.cmd.release_tag(PUBLISHED), TAG)
        for tag in ("v0.0.0", "v10.25.300"):
            self.assertEqual(self.cmd.release_tag(dict(PUBLISHED, tag_name=tag)), tag)
        invalid = [None, [], "v1.2.3", {}, dict(PUBLISHED, draft=True), dict(PUBLISHED, prerelease=True),
                   dict(PUBLISHED, published_at=None), dict(PUBLISHED, published_at="yesterday"),
                   dict(PUBLISHED, draft=0), dict(PUBLISHED, prerelease="false")]
        invalid += [{key: value for key, value in PUBLISHED.items() if key != missing} for missing in PUBLISHED]
        invalid += [dict(PUBLISHED, tag_name=tag) for tag in
                    ("main", "1.2.3", "v1.2", "v1.2.3.4", "v1.2.3-rc1", "v1.2.3+build", "v01.2.3",
                     "v1.02.3", "v1.2.03", "v1.٢.3", TAG + "\n", TAG + " ", "", 123, None)]
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(RuntimeError):
                self.cmd.release_tag(payload)

    def test_no_cli_source_or_selection_override(self):
        with patch.object(self.cmd, "run") as run:
            for arg in ("--tag=v1.2.3", "--source=private-marker", "--plist=other.plist", "--mcp", "--list"):
                with self.subTest(arg=arg), patch.object(sys, "argv", [sys.argv[0], arg]):
                    self.assertNotEqual(self.cmd.main(), 0)
            run.assert_not_called()
        self.assertNotIn("private-marker", self.out.getvalue() + self.log.getvalue())

    def test_no_release_is_actionable_and_does_not_open_a_dialog(self):
        def reply(stage, *args, **options):
            if stage == "prerequisites":
                return b"git version 2.49.0"
            self.assertEqual(stage, "github")
            return b"private-marker404"

        with patch.object(sys, "platform", "darwin"), patch.object(os, "getuid", return_value=123), \
                patch.object(shutil, "which", return_value="/bin/tool"), \
                patch.object(self.cmd, "identity", return_value=[1, 2]), \
                patch.object(self.cmd, "command", side_effect=reply), patch.object(self.cmd, "handoff") as handoff:
            self.assertEqual(self.cmd.main(), 1)
        handoff.assert_not_called()
        self.assertIn("no_release", self.log.getvalue())
        self.assertIn(self.cmd.OPERATION, self.log.getvalue())
        self.assertIn("Дождитесь публикации", self.out.getvalue())
        self.assertNotIn("private-marker", self.out.getvalue() + self.log.getvalue())

    def test_missing_network_never_falls_back_to_a_checkout(self):
        with patch.object(self.cmd, "latest", side_effect=RuntimeError("offline")), \
                patch.object(self.cmd, "checkout") as checkout, patch.object(self.cmd, "handoff") as handoff:
            with self.assertRaises(RuntimeError):
                self.cmd.run(self.root)
            checkout.assert_not_called()
            handoff.assert_not_called()


class GitRelease(Home):
    """The transport is a local Git repository. No test substitution exists in the shipped command."""
    def git(self, *args, cwd=None):
        return subprocess.check_output(
            ["git", "-C", str(cwd or self.source), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com",
             *args], stderr=subprocess.PIPE, text=True, timeout=15).strip()

    def setUp(self):
        super().setUp()
        self.source = self.home / "local upstream"
        self.source.mkdir()
        self.git("init", "-b", "main")
        self.git("commit", "--allow-empty", "-m", "before bridge")
        self.git("tag", "v1.2.2")
        (self.source / "version").write_text("release")
        self.git("add", "version")
        self.git("commit", "-m", "stable")
        self.commit = self.git("rev-parse", "HEAD")
        self.git("tag", "-a", TAG, "-m", "stable release")
        (self.source / "version").write_text("after release")
        self.git("commit", "-am", "development")
        self.git("checkout", "-b", "preview")
        self.git("commit", "--allow-empty", "-m", "outside main")
        self.git("tag", "v2.0.0")
        self.git("checkout", "main")
        self.enter(patch.object(self.cmd, "REMOTE", str(self.source)))

    def test_pin_tag_commit_behind_main_and_verify_again(self):
        self.assertEqual(self.cmd.checkout(self.app, TAG), self.commit)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.app), self.commit)
        self.assertEqual((self.app / "version").read_text(), "release")
        self.cmd.verify(self.app, TAG, self.commit)
        with self.assertRaises(RuntimeError):
            self.cmd.verify(self.app, TAG, self.git("rev-parse", "main"))
        (self.app / "version").write_text("changed")
        with self.assertRaises(RuntimeError):
            self.cmd.verify(self.app, TAG, self.commit)

    def test_missing_or_unmerged_tag_cannot_fall_back_to_main(self):
        for tag in ("v9.9.9", "v2.0.0"):
            with self.subTest(tag=tag), self.assertRaises(RuntimeError):
                self.cmd.checkout(self.home / tag, tag)

    def test_release_without_bridge_never_builds(self):
        with patch.object(self.cmd, "latest", return_value="v1.2.2"), patch.object(self.cmd, "build") as build, \
                patch.object(self.cmd, "handoff") as handoff, self.assertRaises(RuntimeError):
            self.cmd.run(self.root)
        build.assert_not_called()
        handoff.assert_not_called()

    def test_occupied_checkout_is_preserved(self):
        self.app.mkdir()
        first = self.app / "existing"
        first.write_bytes(b"unchanged")
        with self.assertRaises(RuntimeError):
            self.cmd.checkout(self.app, TAG)
        self.assertEqual(list(self.app.iterdir()), [first])
        self.assertEqual(first.read_bytes(), b"unchanged")


class Dependencies(Home):
    def setUp(self):
        super().setUp()
        self.tools = self.home / "tools"
        self.enter(patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected external command")))

    def test_every_program_of_the_small_folder_is_required(self):
        import store_copy
        here = Path(store_copy.__file__).parent
        self.assertEqual({"apps/updater/" + name for name in store_copy.command_files(here)} - set(self.cmd.REQUIRED), set())

    def test_required_upgrade_code_lockfiles_and_declared_manager(self):
        for name in self.cmd.REQUIRED:
            file = self.app / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch(mode=0o700 if file.suffix == ".command" or file.name == "store" else 0o600)
        manifest = self.app / "package.json"
        manifest.write_text('{"packageManager":"pnpm@1.0.0"}')
        with self.assertRaisesRegex(RuntimeError, "manager"):
            self.cmd.check_source(self.app)
        manifest.write_text(json.dumps(dict(packageManager=f"pnpm@{self.cmd.PNPM}")))
        self.cmd.check_source(self.app)
        for name in ("apps/updater/graph_setup.py", "apps/updater/upgrade_picker.py", "apps/updater/legacy_upgrade.py", "apps/updater/discovery_mcp.py",
                     "pnpm-lock.yaml", "apps/mdfy-pipeline/uv.lock", "apps/search/uv.lock"):
            with self.subTest(name=name):
                path = self.app / name
                path.unlink(missing_ok=True)
                with self.assertRaisesRegex(RuntimeError, "incomplete"):
                    self.cmd.check_source(self.app)
                path.touch()
        for name in ("Upgrade.command", "Update.command", "Status.command", "store"):
            with self.subTest(name=name):
                path = self.app / "apps/updater" / name
                path.chmod(0o600)
                with self.assertRaisesRegex(RuntimeError, "incomplete"):
                    self.cmd.check_source(self.app)
                path.chmod(0o700)

    def test_each_build_of_one_invocation_runs_its_own_modules(self):
        seen, before = [], (list(sys.path), dict(os.environ))
        for build in ("saved", "latest"):
            folder = self.home / build / "apps/updater"
            folder.mkdir(parents=True)
            (folder / "kwiz_probe.py").write_text(f"BUILD = {build!r}")
            with self.cmd.own_modules(self.home / build, self.tools):
                import kwiz_probe
                seen.append(kwiz_probe.BUILD)
            self.assertEqual((sys.path, dict(os.environ)), before)
        self.assertEqual(seen, ["saved", "latest"])

    def test_corrupt_download_stops_before_unpacking_or_running_tools(self):
        def incomplete(stage, *args, **kwargs):
            self.assertEqual(stage, "download")
            self.assertTrue(args[-1].startswith("https://"))
            Path(args[args.index("--output") + 1]).write_bytes(b"bad archive")

        with patch.object(self.cmd, "command", side_effect=incomplete), \
                patch.object(self.cmd.platform, "machine", return_value="arm64"), \
                self.assertRaisesRegex(RuntimeError, "integrity"):
            self.cmd.install_tools(self.tools)
        self.assertFalse(list((self.tools / "bin").iterdir()))

    def test_frozen_install_build_and_two_locked_syncs(self):
        with patch.object(self.cmd, "install_tools") as install, patch.object(self.cmd, "command") as run:
            self.cmd.build(self.app, self.tools)
        install.assert_called_once_with(self.tools)
        steps = [(c.args[1:], c.kwargs["cwd"]) for c in run.call_args_list]
        self.assertEqual([args for args, directory in steps if directory == self.app],
                         [("pnpm", "install", "--frozen-lockfile"), ("pnpm", "build")])
        self.assertCountEqual([step for step in steps if step[1] != self.app],
                              [(("uv", "sync", "--locked", "--python", "3.14"), self.app / "apps" / module)
                               for module in ("mdfy-pipeline", "search")])
        self.assertTrue(all(call.kwargs["tools"] == self.tools for call in run.call_args_list))

    def test_python_packages_are_compiled_by_the_install_and_not_by_the_first_start(self):
        self.assertEqual(self.cmd.environment(self.tools)["UV_COMPILE_BYTECODE"], "1")

    def test_failed_install_never_runs_the_web_build(self):
        def fail_install(stage, *args, **kwargs):
            if stage == "install":
                raise RuntimeError("install")

        with patch.object(self.cmd, "install_tools"), patch.object(self.cmd, "command", side_effect=fail_install) as run:
            with self.assertRaisesRegex(RuntimeError, "install"):
                self.cmd.build(self.app, self.tools)
            self.assertNotIn("build", [call.args[0] for call in run.call_args_list])

    def test_web_entry_and_compatible_python_are_required_before_handoff(self):
        uv = self.tools / "bin/uv"
        uv.parent.mkdir(parents=True)
        uv.touch(mode=0o700)
        page = self.app / "apps/web/dist/index.html"
        page.parent.mkdir(parents=True)
        page.touch()
        with patch.object(self.cmd, "command", return_value=b"3.14.0\n") as probe:
            with self.assertRaisesRegex(RuntimeError, "build"):
                self.cmd.check_build(self.app, self.tools)
            page.write_text("<html></html>")
            self.cmd.check_build(self.app, self.tools)
            self.assertCountEqual([call.args[1] for call in probe.call_args_list],
                                  [self.app / "apps" / name / ".venv/bin/python" for name in ("mdfy-pipeline", "search")])
            probe.side_effect = [b"3.14.0", b"3.15.0"]
            with self.assertRaisesRegex(RuntimeError, "search"):
                self.cmd.check_build(self.app, self.tools)
            uv.unlink()
            with self.assertRaisesRegex(RuntimeError, "build"):
                self.cmd.check_build(self.app, self.tools)


class Stand(Home):
    """Use the actual picker and bridge with their synthetic jobs, data and scripted dialogs."""
    def setUp(self):
        super().setUp()
        self.trial = t = picker_fixture.Picker()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.root = t.home / "Library/Application Support/KWIZ Releases"
        self.pending = self.root / "pending.json"
        self.journal = bridge.operation_home(t.path) / "bridge.json"
        self.enter(patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected external command")))
        self.check_source = self.enter(patch.object(self.cmd, "check_source"))
        self.check_build = self.enter(patch.object(self.cmd, "check_build"))
        self.latest = self.enter(patch.object(self.cmd, "latest", return_value=TAG))
        self.verify = self.enter(patch.object(self.cmd, "verify"))
        self.checkout = self.enter(patch.object(self.cmd, "checkout", side_effect=self.clone))
        self.build = self.enter(patch.object(self.cmd, "build", side_effect=self.prepare))

    def clone(self, app, tag):
        bridge.APP = self.trial.checkout(str(app), COMMITS[tag])
        return COMMITS[tag]

    @staticmethod
    def prepare(app, tools):
        (tools / "bin").mkdir(parents=True, exist_ok=True)
        (tools / "bin/uv").touch(mode=0o700)

    def launch(self):
        if self.pending.exists():
            # The shared fixture stands in for the modules of the saved checkout.
            bridge.APP = self.root / json.loads(self.pending.read_bytes())["id"] / "app"
        return self.cmd.run(self.root)

    def builds(self):
        return {path.name for path in self.root.iterdir() if path.is_dir()}

    def revision(self, label):
        return self.trial.revisions[Path(self.trial.jobs[label]["WorkingDirectory"])]

    def edit_service(self, fmt=plistlib.FMT_XML, **settings):
        """The owner changes or only re-saves the old service's definition, and loads it."""
        t = self.trial
        doc = plistlib.loads(t.path.read_bytes())
        doc["EnvironmentVariables"].update(settings)
        t.path.write_bytes(plistlib.dumps(doc, fmt=fmt))
        t.jobs["service.a"] = doc

    def refuse(self, reason="insufficient_space"):
        return patch.object(bridge.legacy_store, "preflight", side_effect=RuntimeError(reason))

    def die_before_the_first_journal(self):
        with patch.object(bridge.legacy_store, "preflight", side_effect=picker_fixture.Cut), \
                self.assertRaises(picker_fixture.Cut):
            self.launch()

    def break_saved_build(self, check, reason):
        """The saved build fails this check from now on. A build prepared later passes it."""
        saved = json.loads(self.pending.read_bytes())["id"]

        def run(app, *unused):
            if saved in app.parts:
                raise RuntimeError(reason)

        getattr(self, check).side_effect = run


class SingleFile(Stand):
    def interrupt(self, event):
        self.trial.cut = event
        with self.assertRaises(picker_fixture.Cut):
            self.launch()
        self.trial.cut = ""
        self.latest.side_effect = AssertionError("must recover before a fresh release lookup")
        self.assertTrue(self.pending.is_file())
        return json.loads(self.journal.read_bytes())

    def test_cancellation_at_either_prompt_does_not_adopt_or_leave_a_ticket(self):
        t = self.trial
        for step in ("selection", "confirmation"):
            with self.subTest(step=step):
                t.choose.return_value = None if step == "selection" else 0
                t.confirm.return_value = False
                self.assertEqual(self.launch(), 0)
                t.untouched()
                self.assertFalse(self.pending.exists())
                self.assertFalse(self.checkout.call_args.args[0].exists())

    def test_changes_after_selection_do_not_stop_a_service(self):
        t = self.trial
        t.confirm.side_effect = lambda message: setattr(t, "pid", 123) or True
        self.assertNotEqual(self.launch(), 0)
        t.untouched()
        self.assertFalse(self.pending.exists())

    def test_cancel_never_removes_a_checkout_taken_by_another_service(self):
        t = self.trial

        def occupied(_):
            t.install("other", None, 12344, managed=bridge.APP)
            return False

        t.confirm.side_effect = occupied
        self.assertEqual(self.launch(), 0)
        self.assertTrue(bridge.APP.is_dir())
        t.untouched()

    def check_restart_path(self):
        t = self.trial

        def launcher(ctx, info):
            # Use the fixture only to stage state. Generate the actual plist without its PATH stub.
            t.launcher(ctx, info)
            return bridge.legacy_launch._document(ctx, info["roots"])

        with patch.object(bridge.legacy_launch, "prepare", launcher):
            self.assertEqual(self.launch(), 0)
        new = plistlib.loads(t.path.read_bytes())
        self.assertEqual(new["ProgramArguments"][-2:], ["/bin/node", "apps/server/src/main.ts"])
        path = new["EnvironmentVariables"]["PATH"]
        uv = bridge.APP.parent / "tools/bin/uv"
        self.assertTrue(os.access(uv, os.X_OK))
        self.assertEqual(shutil.which("uv", path=path), str(uv))
        return path

    def test_local_uv_stays_available_to_an_installation_without_it(self):
        self.check_restart_path()

    def test_local_uv_takes_precedence_over_existing_tools_but_keeps_their_path(self):
        t = self.trial
        old = t.home / "old tools"
        old.mkdir()
        (old / "uv").touch(mode=0o700)
        doc = t.jobs["service.a"]
        doc["EnvironmentVariables"]["PATH"] = str(old) + ":/usr/bin:/bin"
        t.path.write_bytes(plistlib.dumps(doc))
        path = self.check_restart_path()
        self.assertTrue(path.endswith(":" + str(old) + ":/usr/bin:/bin"))

    def test_separate_checkouts_for_two_services_and_no_second_adoption(self):
        t = self.trial
        other = t.install("b", bridge.PILOT, 12342)
        second = other.read_bytes()
        self.assertEqual(self.launch(), 0)
        self.assertEqual(other.read_bytes(), second)
        self.assertEqual(t.stops, ["service.a"])
        first_checkout = Path(t.jobs["service.a"]["WorkingDirectory"])
        self.assertTrue(first_checkout.is_dir())
        self.assertFalse(self.pending.exists())
        t.choose.return_value = 1
        self.assertEqual(self.launch(), 0)
        self.assertEqual(t.stops, ["service.a", "service.b"])
        second_checkout = Path(t.jobs["service.b"]["WorkingDirectory"])
        self.assertTrue(second_checkout.is_dir())
        self.assertNotEqual(first_checkout, second_checkout)
        self.assertNotEqual(self.launch(), 0)
        self.assertEqual(t.stops, ["service.a", "service.b"])
        self.assertTrue(first_checkout.is_dir() and second_checkout.is_dir())
        self.assertNotIn("private-marker", t.out.getvalue() + t.log.getvalue())

    def test_disarmed_service_offline_recovery_and_cancellation(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        record = self.interrupt("SOURCE_STOPPED")
        self.assertEqual(record["phase"], "preparing")
        ticket = self.pending.read_bytes()
        t.confirm.return_value = False
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.pending.read_bytes(), ticket)
        self.assertEqual(json.loads(self.journal.read_bytes()), record)
        rows = t.choose.call_args.args[0]
        self.assertEqual(len(rows), 1)
        self.assertIn("service.a", rows[0])
        self.assertIn(record["id"][:8], t.confirm.call_args.args[0])
        self.assertNotIn("service.a", t.jobs)
        t.confirm.return_value = True
        self.assertEqual(self.launch(), 0)
        self.assertEqual(t.stops, ["service.a", "service.a"])
        self.assertEqual(json.loads(self.journal.read_bytes())["phase"], "done")
        self.assertFalse(self.pending.exists())
        self.latest.assert_called_once()
        self.build.assert_called_once()

    def test_committed_recovery_keeps_the_same_generation_and_acknowledged_write(self):
        record = self.interrupt("ACTIVATION_COMMITTED")
        self.assertEqual(record["phase"], "committed")
        self.trial.cut = "SERVICE_STARTED"
        with self.assertRaises(picker_fixture.Cut):
            self.launch()
        upload = Path(record["info"]["roots"]["data"]) / "accepted"
        upload.write_bytes(b"accepted")
        self.trial.cut = ""
        self.assertEqual(self.launch(), 0)
        self.assertEqual(upload.read_bytes(), b"accepted")
        self.assertEqual(self.trial.stages, [record["id"]])
        self.assertEqual(self.trial.stops, ["service.a"])
        self.assertFalse(self.pending.exists())
        self.checkout.assert_called_once()
        self.build.assert_called_once()

    def test_the_file_opened_again_during_the_preparation_waits_again(self):
        with patch.object(bridge.legacy_launch, "check", side_effect=RuntimeError("service_preparing")):
            self.assertEqual(self.launch(), 1)
        self.assertIn("откройте этот же KWIZ.command ещё раз", self.trial.notify.call_args.args[1])
        with self.trial.closed_port() as check:
            self.assertEqual(self.launch(), 0)
        check.assert_called_once()
        self.assertEqual(json.loads(self.journal.read_bytes())["phase"], "done")
        self.assertFalse(self.pending.exists())

    def test_missing_local_checkout_does_not_redirect_a_retry(self):
        record = self.interrupt("SOURCE_STOPPED")
        app = Path(record["clone"])
        app.rename(app.with_name("moved"))
        self.trial.choose.reset_mock()
        with self.assertRaises(RuntimeError):
            self.launch()
        self.trial.choose.assert_not_called()
        self.assertNotIn("service.a", self.trial.jobs)
        self.assertTrue(self.pending.exists())
        self.assertEqual(json.loads(self.journal.read_bytes()), record)

    def test_interruption_before_first_journal_keeps_only_the_confirmed_service(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        t.choose.return_value = 1
        self.die_before_the_first_journal()
        t.untouched()
        self.assertTrue(self.pending.exists())
        self.latest.return_value = NEXT
        t.choose.side_effect = [0, 0]
        self.assertEqual(self.launch(), 0)
        self.assertEqual([len(call.args[0]) for call in t.choose.call_args_list], [2, 2, 1])
        self.assertEqual(t.stops, ["service.b"])
        self.assertEqual(self.build.call_count, 1)
        self.assertFalse(self.pending.exists())

    def test_an_attempt_that_never_started_can_be_left_for_the_latest_release(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        self.die_before_the_first_journal()
        t.untouched()
        ticket = self.pending.read_bytes()
        self.latest.return_value = NEXT
        # Cancel in either window keeps the confirmed service, too.
        for answers in ([None], [0, None]):
            t.choose.side_effect = answers
            self.assertEqual(self.launch(), 0)
            self.assertEqual(self.pending.read_bytes(), ticket)
        t.choose.side_effect = [1, 1]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(t.stops, ["service.b"])
        self.assertEqual(self.revision("service.b"), COMMITS[NEXT])
        self.assertFalse(self.pending.exists())

    def test_refusals_keep_one_finished_build_that_works_offline_after_a_settings_change(self):
        t = self.trial
        with self.refuse("invalid_local_models_policy"):
            self.assertEqual(self.launch(), 1)
            t.untouched()
            kept = self.builds()
            self.assertEqual(len(kept), 1)
            t.choose.side_effect = [0, 0]
            self.assertEqual(self.launch(), 1)
        self.assertEqual(self.builds(), kept)
        # The message asks for this change. It must not turn into an unexplained difference.
        self.edit_service(CUSTOM="corrected")
        t.choose.side_effect = [None]
        before = self.pending.read_bytes()
        self.latest.side_effect = RuntimeError("github")
        self.assertEqual(self.launch(), 0)
        self.assertEqual((self.pending.read_bytes(), self.builds()), (before, kept))
        t.choose.side_effect = [0]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.revision("service.a"), COMMITS[TAG])
        self.build.assert_called_once()
        self.assertFalse(self.pending.exists())

    def test_a_kept_build_never_hides_an_unfinished_attempt_started_by_hand(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        with self.refuse():
            self.assertEqual(self.launch(), 1)
        ticket = self.pending.read_bytes()
        t.cut = "SOURCE_STOPPED"
        with self.assertRaises(picker_fixture.Cut):
            t.invoke("--plist", t.path)
        t.cut = ""
        before = self.journal.read_bytes()
        self.latest.side_effect = AssertionError("must refuse before a release lookup")
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            self.launch()
        self.assertEqual((self.pending.read_bytes(), self.journal.read_bytes()), (ticket, before))
        self.assertEqual(t.invoke("--plist", t.path), 0)
        self.latest.side_effect = None
        t.choose.side_effect = [1, 1]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(t.stops, ["service.a", "service.a", "service.b"])

    def test_a_kept_build_can_continue_its_attempt_that_was_started_by_hand_and_returned(self):
        t = self.trial
        with self.refuse():
            self.assertEqual(self.launch(), 1)
        ticket = self.pending.read_bytes()
        with patch.object(bridge.legacy_store, "stage", side_effect=RuntimeError("migration_failed")):
            self.assertEqual(t.invoke("--plist", t.path), 1)
        self.latest.side_effect = RuntimeError("github")
        t.choose.side_effect = [None]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.pending.read_bytes(), ticket)
        self.assertIn("Продолжить", t.choose.call_args.args[0][0])
        t.choose.side_effect = [0]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.revision("service.a"), COMMITS[TAG])
        self.assertFalse(self.pending.exists())

    def test_an_attempt_started_by_hand_during_the_question_is_not_taken_over(self):
        t = self.trial
        with self.refuse():
            self.assertEqual(self.launch(), 1)
        ticket = self.pending.read_bytes()

        def meanwhile():
            t.cut = "SOURCE_STOPPED"
            with self.assertRaises(picker_fixture.Cut):
                t.invoke("--plist", t.path)
            t.cut = ""
            return TAG

        self.latest.side_effect = meanwhile
        t.choose.side_effect = [0, 0]
        self.assertEqual(self.launch(), 1)
        self.assertIn("unknown_journal", t.notify.call_args.args[1])
        self.assertEqual(json.loads(self.journal.read_bytes())["phase"], "preparing")
        self.assertEqual(self.pending.read_bytes(), ticket)

    def test_a_refused_build_started_by_hand_meanwhile_keeps_its_service(self):
        t = self.trial
        taken = []

        def started(*unused):
            """The kept build's own Upgrade.command saves its journal while this file is still open."""
            self.journal.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.journal.write_text(json.dumps(dict(
                id="b" * 32, phase="preparing", target=COMMITS[TAG], source=bridge.NOVEMBER[:7],
                original=bridge.digest(t.original), clone=str(bridge.APP), plist=str(t.path))))

        def busy(*unused):
            fd = os.open(bridge.APP, os.O_RDONLY)
            self.addCleanup(os.close, fd)
            taken.append(fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB))

        locked = self.cmd.locked

        def late(directory):
            if directory == bridge.APP and t.notify.called:
                started()
            return locked(directory)

        for name, window, lock, error in (("before the check", started, locked, None),
                                          ("after the check", None, late, "recovery"),
                                          ("still in preflight", busy, locked, "busy")):
            with self.subTest(name=name):
                self.journal.unlink(missing_ok=True)
                self.pending.unlink(missing_ok=True)
                t.notify.reset_mock()
                t.notify.side_effect = window
                with self.refuse(), patch.object(self.cmd, "locked", lock):
                    if error:
                        with self.assertRaisesRegex(RuntimeError, error):
                            self.launch()
                    else:
                        self.assertEqual(self.launch(), 1)
                self.assertEqual(json.loads(self.pending.read_bytes())["plist"], str(t.path))
        self.assertEqual(taken, [None])

    def finish_unseen(self):
        """The upgrade is complete with its recorded first backup, but Terminal closes before the result."""
        stage = self.trial.stage
        receipt = dict(whole_store_copy=dict(id="first", digest="a" * 64))
        with patch.object(bridge.legacy_store, "stage", side_effect=lambda ctx: dict(stage(ctx), **receipt)):
            return self.interrupt("UPGRADE_COMPLETED")

    def check_changed_after_success(self, change):
        """A finished upgrade whose last window was closed. The installation changes before the next opening."""
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        record = self.finish_unseen()
        done = self.journal.read_bytes()
        change(record)
        self.latest.side_effect, self.latest.return_value = None, NEXT
        t.notify.reset_mock()
        t.choose.side_effect = [1]
        self.assertEqual(self.launch(), 0)
        self.assertIn("не удалось подтвердить", t.out.getvalue())
        self.assertIn(str(self.journal.parent / record["id"] / "state/commands"), t.out.getvalue())
        # Only the second library is reported as upgraded.
        t.notify.assert_called_once()
        self.assertIn("service.b", t.notify.call_args.args[1])
        self.assertEqual(t.stops, ["service.a", "service.b"])
        self.assertEqual(self.journal.read_bytes(), done)
        self.assertFalse(self.pending.exists())

    def test_settings_edited_after_a_finished_upgrade_do_not_hold_the_file(self):
        self.check_changed_after_success(lambda record: self.edit_service(CUSTOM="changed"))
        # Upgrade.command would refuse these settings, and the address may be another one now.
        said = self.trial.out.getvalue().split("не удалось подтвердить")[1]
        self.assertNotIn("Upgrade.command", said)
        self.assertNotIn("http://127.0.0.1:12341", said)

    def test_a_backup_removed_after_a_finished_upgrade_does_not_hold_the_file(self):
        self.check_changed_after_success(lambda record: shutil.rmtree(record["info"]["backup"]))
        said = self.trial.out.getvalue().split("не удалось подтвердить")[1].split("Готовим")[0]
        self.assertNotIn("Резервная копия", said)

    def test_a_store_moved_after_a_finished_upgrade_does_not_hold_the_file(self):
        def moved(record):
            roots = {role: root + " restored" for role, root in record["info"]["roots"].items()}
            store_copy.write_pointer(self.journal.parent / record["id"] / "state", dict(
                kind="ordinary", roots=roots, install=record["id"], generation=2))

        self.check_changed_after_success(moved)

    def test_a_removed_attempt_file_after_a_finished_upgrade_does_not_hold_the_file(self):
        self.check_changed_after_success(
            lambda record: (self.journal.parent / record["id"] / "prepared.plist").unlink())

    def test_the_result_of_a_finished_upgrade_is_named_while_its_service_is_not_running(self):
        t = self.trial
        record = self.finish_unseen()
        ticket, app = self.pending.read_bytes(), Path(record["clone"])
        command = str(app / "apps/updater/Upgrade.command")
        self.latest.side_effect, self.latest.return_value = None, NEXT
        t.choose.side_effect = lambda *unused, **options: None
        job = t.jobs["service.a"]
        for status in ("unconfirmed", "inactive"):
            with self.subTest(status=status):
                self.pending.write_bytes(ticket)
                t.status = status
                if status == "inactive":
                    del t.jobs["service.a"]
                t.out.seek(0)
                t.out.truncate()
                self.assertEqual(self.launch(), 0)
                self.assertFalse(self.pending.exists())
                for text in ("могла остановиться", "http://127.0.0.1:12341", record["info"]["backup"],
                             str(self.journal.parent / record["id"] / "state/commands"), command):
                    self.assertIn(text, t.out.getvalue())
        # The named command keeps its promise once the service runs.
        t.status, t.jobs["service.a"], bridge.APP = "running", job, app
        t.notify.reset_mock()
        self.assertEqual(t.invoke(), 0)
        for text in ("http://127.0.0.1:12341", record["info"]["backup"]):
            self.assertIn(text, t.notify.call_args.args[1])

    def test_an_incomplete_record_of_a_finished_upgrade_does_not_hold_the_file(self):
        t = self.trial
        record = self.interrupt("UPGRADE_COMPLETED")
        ticket = self.pending.read_bytes()
        self.latest.side_effect, self.latest.return_value = None, NEXT
        t.choose.side_effect = lambda *unused, **options: None
        for info in ({key: value for key, value in record["info"].items() if key != "backup"}, {}, None):
            with self.subTest(info=info):
                self.pending.write_bytes(ticket)
                self.journal.write_text(json.dumps(dict(record, info=info)))
                self.assertEqual(self.launch(), 0)
                self.assertIn("не удалось подтвердить", t.out.getvalue())
                self.assertFalse(self.pending.exists())

    def test_a_failure_after_a_finished_upgrade_does_not_call_it_unfinished(self):
        t = self.trial
        record = self.interrupt("UPGRADE_COMPLETED")
        ticket, app = self.pending.read_bytes(), Path(record["clone"])
        self.enter(patch.object(self.cmd, "command"))
        self.enter(patch.object(sys, "argv", ["KWIZ.command"]))
        self.addCleanup(os.umask, os.umask(0o077))
        t.status = "unconfirmed"
        offline = dict(latest=RuntimeError("github"), checkout=self.clone)
        clone = dict(latest=lambda: NEXT, checkout=RuntimeError("clone"))
        for name, fails, build in (("offline", offline, None), ("download", clone, None),
                                   ("offline after Update", offline, RuntimeError("checkout"))):
            with self.subTest(name=name):
                self.pending.write_bytes(ticket)
                bridge.APP = app
                self.latest.side_effect, self.checkout.side_effect = fails["latest"], fails["checkout"]
                self.verify.side_effect = build
                t.out.seek(0)
                t.out.truncate()
                self.assertEqual(self.cmd.main(), 1)
                self.assertIn("Прошлое обновление завершено", t.out.getvalue())
                self.assertIn("Новое обновление не начато. ", t.out.getvalue())
                self.assertNotIn("Обновление не завершено", t.out.getvalue())
                # Without a recorded first backup that command would not show the result.
                self.assertNotIn("Upgrade.command", t.out.getvalue())
        # Once the next upgrade has started, or without a finished one, the closing text stays as it was.
        self.pending.write_bytes(ticket)
        bridge.APP = app
        self.latest.side_effect, self.checkout.side_effect, self.verify.side_effect = lambda: NEXT, self.clone, None
        t.out.seek(0)
        t.out.truncate()
        with patch("upgrade_picker.run", side_effect=KeyboardInterrupt):
            self.assertEqual(self.cmd.main(), 1)
        self.assertIn("Обновление не завершено. Обновление прервано", t.out.getvalue())
        self.latest.side_effect = RuntimeError("github")
        t.out.seek(0)
        t.out.truncate()
        self.assertEqual(self.cmd.main(), 1)
        self.assertIn("Обновление не завершено. GitHub недоступен", t.out.getvalue())

    def test_a_finished_upgrade_in_a_replaced_folder_stays_strict(self):
        record = self.interrupt("UPGRADE_COMPLETED")
        app = Path(record["clone"])
        app.rename(app.with_name("moved"))
        app.mkdir()
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            self.launch()
        self.assertTrue(self.pending.exists())

    def goes_on_after_a_restart(self, event):
        """macOS gives a disk its number at the start of the Mac: after a power cut the saved build lies on another one."""
        self.interrupt(event)
        with picker_fixture.disks_numbered_anew():
            self.assertEqual(self.launch(), 0)
        self.assertEqual(self.revision("service.a"), COMMITS[TAG])
        self.build.assert_called_once()
        self.assertFalse(self.pending.exists())

    def test_new_disk_numbers_after_a_cut_in_the_copy_do_not_hold_the_file(self):
        self.goes_on_after_a_restart("SOURCE_STOPPED")

    def test_new_disk_numbers_after_a_cut_at_the_first_start_do_not_hold_the_file(self):
        self.goes_on_after_a_restart("SERVICE_STARTED")

    def test_another_folder_in_the_place_of_the_saved_build_is_still_refused(self):
        self.interrupt("SOURCE_STOPPED")
        app = self.root / json.loads(self.pending.read_bytes())["id"] / "app"
        shutil.copytree(app, app.with_name("copy"), symlinks=True)
        app.rename(app.with_name("first"))
        app.with_name("copy").rename(app)
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            self.launch()

    def test_settings_changed_after_a_kill_do_not_hold_the_latest_release_back(self):
        self.die_before_the_first_journal()
        self.edit_service(CUSTOM="changed")
        ticket = self.pending.read_bytes()
        self.latest.return_value = NEXT
        self.trial.choose.side_effect = [1, None]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.pending.read_bytes(), ticket)
        self.trial.choose.side_effect = [1, 0]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.revision("service.a"), COMMITS[NEXT])
        self.assertEqual(self.trial.jobs["service.a"]["EnvironmentVariables"]["CUSTOM"], "changed")

    def test_a_resaved_definition_after_a_kill_can_use_the_saved_build_offline(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        self.die_before_the_first_journal()
        self.edit_service(fmt=plistlib.FMT_BINARY)
        ticket = self.pending.read_bytes()
        self.latest.side_effect = RuntimeError("github")
        t.choose.side_effect = [None]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.pending.read_bytes(), ticket)
        # The confirmed definition is gone, so the service is chosen again among all of them.
        self.assertEqual(len(t.choose.call_args.args[0]), 2)
        t.choose.side_effect = [0]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.revision("service.a"), COMMITS[TAG])
        self.build.assert_called_once()

    def test_a_service_removed_after_a_kill_frees_the_saved_build_for_another(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        self.die_before_the_first_journal()
        t.path.unlink()
        del t.jobs["service.a"]
        t.choose.side_effect = [0, 0]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(t.stops, ["service.b"])
        self.assertFalse(self.pending.exists())

    def test_terminal_closed_at_the_refusal_after_the_named_setting_was_corrected(self):
        t = self.trial

        def closed(title, message):
            self.edit_service(CUSTOM="corrected")
            raise picker_fixture.Cut()

        t.notify.side_effect = closed
        with self.refuse("invalid_local_models_policy"), self.assertRaises(picker_fixture.Cut):
            self.launch()
        t.notify.side_effect = None
        self.latest.side_effect = RuntimeError("github")
        t.choose.side_effect = [0]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.revision("service.a"), COMMITS[TAG])
        self.build.assert_called_once()

    def test_a_definition_edited_during_the_new_build_does_not_hold_another_library(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        self.die_before_the_first_journal()

        def slow(app, tools):
            self.edit_service(CUSTOM="changed")
            self.prepare(app, tools)

        self.build.side_effect = slow
        self.latest.return_value = NEXT
        t.choose.side_effect = [1, 1]
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.revision("service.b"), COMMITS[NEXT])

    def test_an_unusual_definition_after_a_kill_does_not_hold_the_file(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        self.die_before_the_first_journal()
        ticket = self.pending.read_bytes()
        self.latest.side_effect = RuntimeError("github")
        old = plistlib.loads(t.original)
        program = {key: value for key, value in old.items() if key != "ProgramArguments"}
        launcher = [sys.executable, "/state/launcher.py", "--state", "/state", "--", *old["ProgramArguments"]]
        for name, doc in (("number", dict(old, EnvironmentVariables=dict(old["EnvironmentVariables"], PORT=12341))),
                          ("switch", dict(old, EnvironmentVariables=dict(old["EnvironmentVariables"], CUSTOM=True))),
                          ("program", dict(program, Program="/bin/node")),
                          ("other launcher", dict(old, ProgramArguments=launcher))):
            with self.subTest(name=name):
                t.path.write_bytes(plistlib.dumps(doc))
                t.choose.side_effect = [None]
                self.assertEqual(self.launch(), 0)
                self.assertEqual(self.pending.read_bytes(), ticket)
        t.choose.side_effect = lambda rows, *unused, **options: next(
            index for index, row in enumerate(rows) if "service.b" in row)
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.revision("service.b"), COMMITS[TAG])

    def test_a_missing_journal_with_a_definition_of_the_bridge_stays_strict(self):
        t = self.trial
        self.die_before_the_first_journal()
        ticket = self.pending.read_bytes()
        self.latest.side_effect = AssertionError("must refuse before a release lookup")
        copy = t.home / "copy.plist"
        copy.write_bytes(t.original)
        old = plistlib.loads(t.original)
        state = str(self.root.with_name("KWIZ Upgrades") / "x/state")
        managed = [sys.executable, state + "/launcher.py", "--state", state, "--", *old["ProgramArguments"]]
        generation = self.root.with_name("KWIZ Upgrades") / "x/generation/data"

        def define(**changes):
            return lambda: t.path.write_bytes(plistlib.dumps(dict(old, **changes)))

        for name, change in (("inert", lambda: t.path.write_bytes(plistlib.dumps(bridge.idle("service.a")))),
                             ("inert program", lambda: t.path.write_bytes(plistlib.dumps(
                                 dict(Label="service.a", Program="/usr/bin/false")))),
                             ("managed", define(ProgramArguments=managed)),
                             ("our checkout", define(WorkingDirectory=str(self.root / "x/app"))),
                             ("our store", define(EnvironmentVariables=dict(DATA_DIR=str(generation)))),
                             ("unreadable", lambda: t.path.write_bytes(b"not a definition")),
                             ("link", lambda: (t.path.unlink(), t.path.symlink_to(copy)))):
            with self.subTest(name=name):
                change()
                with self.assertRaisesRegex(RuntimeError, "recovery"):
                    self.launch()
                self.assertEqual(self.pending.read_bytes(), ticket)

    def test_an_unusable_build_of_a_finished_upgrade_frees_the_file_for_another_library(self):
        t = self.trial
        t.install("b", bridge.PILOT, 12342)
        self.interrupt("UPGRADE_COMPLETED")
        done, serving = self.journal.read_bytes(), t.path.read_bytes()
        self.latest.side_effect, self.latest.return_value = None, NEXT
        # Update moved the checkout to a later release.
        self.break_saved_build("verify", "checkout")
        t.path.write_bytes(t.original)
        with self.assertRaisesRegex(RuntimeError, "checkout"):
            self.launch()
        self.assertTrue(self.pending.exists())
        t.path.write_bytes(serving)
        t.choose.side_effect = [1]
        self.assertEqual(self.launch(), 0)
        self.assertIn("Прошлое обновление завершено", t.out.getvalue())
        self.assertEqual(t.stops, ["service.a", "service.b"])
        self.assertEqual(self.journal.read_bytes(), done)
        self.assertFalse(self.pending.exists())

    def test_missing_ticket_with_an_unfinished_journal_stops_before_network(self):
        record = self.interrupt("SOURCE_STOPPED")
        self.pending.unlink()
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            self.launch()
        self.assertNotIn("service.a", self.trial.jobs)
        self.assertEqual(json.loads(self.journal.read_bytes()), record)

    def test_interruption_after_success_never_repeats_adoption(self):
        record = self.interrupt("UPGRADE_COMPLETED")
        self.assertEqual(record["phase"], "done")
        self.trial.choose.reset_mock()
        self.trial.notify.reset_mock()
        # Only the reopened command's output is visible after the original Terminal closed.
        with redirect_stdout(io.StringIO()) as reopened:
            self.assertEqual(self.launch(), 0)
        self.trial.notify.assert_called_once()
        message = self.trial.notify.call_args.args[1]
        commands = self.journal.parent / record["id"] / "state/commands"
        for detail in ("service.a", record["target"][:12], "http://127.0.0.1:12341",
                       record["info"]["backup"], str(commands)):
            self.assertIn(detail, reopened.getvalue())
            self.assertIn(detail, message)
        self.trial.choose.assert_not_called()
        self.assertEqual(self.trial.stages, [record["id"]])
        self.assertEqual(self.trial.stops, ["service.a"])
        self.assertFalse(self.pending.exists())

    def test_completed_journal_and_changed_service_cannot_report_success(self):
        record = self.interrupt("UPGRADE_COMPLETED")
        self.trial.path.write_bytes(self.trial.original)
        with self.assertRaises(RuntimeError):
            self.launch()
        self.assertTrue(self.pending.is_file())
        self.assertEqual(self.trial.stages, [record["id"]])
        self.assertEqual(self.trial.stops, ["service.a"])

    def test_corrupt_or_redirected_journal_cannot_start_a_writer(self):
        record = self.interrupt("ACTIVATION_COMMITTED")
        for changed in (dict(record, target="2" * 40), dict(record, clone=str(self.app)), {}):
            with self.subTest(changed=changed):
                self.journal.write_text(json.dumps(changed))
                with self.assertRaises(RuntimeError):
                    self.launch()
                self.assertTrue(self.pending.is_file())
                self.assertNotIn("service.a", self.trial.jobs)

    def test_failed_or_interrupted_preparation_never_reuses_a_partial_tree(self):
        prior = self.root / ("a" * 32)
        prior.mkdir(parents=True, mode=0o700)
        for error in (RuntimeError("build"), KeyboardInterrupt(), picker_fixture.Cut()):
            self.build.side_effect = error
            with self.assertRaises(type(error)):
                self.launch()
            self.trial.untouched()
            self.assertFalse(self.pending.exists())
            self.assertTrue(prior.is_dir())
            partial = self.checkout.call_args.args[0].parent
            self.assertEqual(partial.exists(), isinstance(error, picker_fixture.Cut))
        self.build.side_effect = self.prepare
        self.assertEqual(self.launch(), 0)
        self.assertEqual(len({call.args[0] for call in self.checkout.call_args_list}), 4)
        self.assertEqual(self.trial.stops, ["service.a"])

    def test_failed_build_cleanup_leaves_a_replaced_checkout_untouched(self):
        def replaced(app, tools):
            app.rename(app.with_name("moved"))
            app.mkdir()
            (app / "other").write_text("retained")
            raise RuntimeError("build")

        self.build.side_effect = replaced
        with self.assertRaises(RuntimeError):
            self.launch()
        self.trial.untouched()
        self.assertEqual((self.checkout.call_args.args[0] / "other").read_text(), "retained")

    def test_unsafe_root_never_opens_the_picker(self):
        self.root.parent.mkdir(parents=True)
        self.root.symlink_to(self.trial.home)
        with self.assertRaises(RuntimeError):
            self.launch()
        self.trial.untouched()
        self.trial.choose.assert_not_called()
        self.checkout.assert_not_called()

    def test_resume_completed_ticket_offers_only_first_graph_on_confirmed_target(self):
        t = self.trial
        t.graph_ready()
        original = self.interrupt("UPGRADE_COMPLETED")
        t.owner.assert_not_called()
        t.choose.reset_mock()
        self.assertEqual(self.launch(), 0)
        t.choose.assert_not_called()
        t.owner.assert_called_once_with("service.a", "http://127.0.0.1:12341")
        t.write_graph.assert_called_once()
        self.assertFalse(self.pending.exists())
        self.assertEqual(t.stages, [original["id"]])

    def test_termination_in_graph_dialog_keeps_download_until_a_fresh_decision(self):
        t = self.trial
        t.graph_ready()
        t.owner.side_effect = [picker_fixture.Cut(), None]
        with self.assertRaises(picker_fixture.Cut):
            self.launch()
        self.assertTrue(self.pending.is_file())
        self.assertEqual(json.loads(self.journal.read_bytes())["phase"], "done")
        self.assertEqual(self.launch(), 0)
        self.assertEqual(t.owner.call_count, 2)
        t.write_graph.assert_not_called()
        self.assertFalse(self.pending.exists())
        self.assertEqual(len(t.stages), 1)
        self.latest.assert_called_once()


class ReturnedAttempt(Stand):
    """Release 1 cannot migrate the library. The bridge puts the old service back and keeps the ticket."""
    def setUp(self):
        super().setUp()
        t = self.trial
        self.other = t.install("b", bridge.PILOT, 12342)
        with patch.object(bridge.legacy_store, "stage", side_effect=RuntimeError("migration_failed")):
            self.assertEqual(self.launch(), 1)
        self.first = json.loads(self.journal.read_bytes())
        self.assertEqual((self.first["phase"], self.first["target"]), ("returned", COMMITS[TAG]))
        self.assertEqual(t.path.read_bytes(), t.original)
        self.assertIn("service.a", t.jobs)
        self.before = self.state()
        self.latest.return_value = NEXT
        for mock in (t.choose, t.confirm, self.latest, self.checkout, self.build):
            mock.reset_mock()

    def state(self):
        return [path.read_bytes() for path in (self.trial.path, self.pending, self.journal)]

    def answer(self, *choices):
        self.trial.choose.side_effect = choices

    def finished(self, tag):
        """The library is on this release and the earlier attempt's own folder is still there."""
        record = json.loads(self.journal.read_bytes())
        self.assertEqual((record["phase"], record["target"]), ("done", COMMITS[tag]))
        self.assertNotEqual(record["id"], self.first["id"])
        self.assertTrue((self.journal.parent / self.first["id"] / "original.plist").is_file())
        self.assertEqual(self.trial.jobs["service.a"]["WorkingDirectory"], record["clone"])
        self.assertFalse(self.pending.exists())
        return record

    def test_the_person_can_leave_the_saved_release_for_the_latest(self):
        self.answer(1, 0)
        self.assertEqual(self.launch(), 0)
        rows, prompt = self.trial.choose.call_args_list[0].args
        self.assertEqual(len(rows), 2)
        self.assertIn(TAG, rows[0])
        self.assertIn(NEXT, rows[1])
        for text in (TAG, "осталась в прежней версии", "в следующем окне"):
            self.assertIn(text, prompt)
        # The second dialog is the picker of a first run, with every service.
        self.assertEqual(len(self.trial.choose.call_args_list[1].args[0]), 2)
        self.assertNotEqual(self.finished(NEXT)["clone"], self.first["clone"])
        self.assertTrue(Path(self.first["clone"]).is_dir())

    def test_the_person_can_repeat_the_saved_release(self):
        self.answer(0, 0)
        self.assertEqual(self.launch(), 0)
        self.assertIn("Продолжить", self.trial.choose.call_args.args[0][0])
        self.assertEqual(self.finished(TAG)["clone"], self.first["clone"])
        self.checkout.assert_not_called()

    def test_cancel_in_any_dialog_changes_nothing(self):
        for answers, confirmed, downloads in (([None], True, 0), ([1, None], True, 1), ([1, 0], False, 2),
                                              ([0, None], True, 2), ([0, 0], False, 2)):
            with self.subTest(answers=answers, confirmed=confirmed):
                self.answer(*answers)
                self.trial.confirm.return_value = confirmed
                self.assertEqual(self.launch(), 0)
                self.assertEqual(self.state(), self.before)
                self.assertEqual(self.checkout.call_count, downloads)
                self.assertEqual({path.name for path in self.root.iterdir()},
                                 {"pending.json", json.loads(self.before[1])["id"]})
        self.assertEqual(self.trial.stops, ["service.a"])

    def test_without_a_published_release_the_saved_build_is_offered_as_before(self):
        for told, reason in enumerate(("github", "no_release", "metadata"), 1):
            with self.subTest(reason=reason):
                self.latest.side_effect = RuntimeError(reason)
                self.answer(None)
                self.assertEqual(self.launch(), 0)
                self.assertEqual(self.trial.out.getvalue().count("Продолжаем с сохранённой версией " + TAG), told)
                self.assertEqual(len(self.trial.choose.call_args.args[0]), 1)
                self.assertEqual(self.state(), self.before)
        self.answer(0)
        self.assertEqual(self.launch(), 0)
        self.finished(TAG)
        self.checkout.assert_not_called()

    def test_a_dialog_that_cannot_open_chooses_nothing(self):
        self.answer(RuntimeError("dialog_unavailable"))
        with self.assertRaisesRegex(RuntimeError, "dialog_failed"):
            self.launch()
        self.assertEqual(self.state(), self.before)
        self.checkout.assert_not_called()

    def test_a_new_build_that_fails_leaves_the_saved_one_working(self):
        for error in (RuntimeError("build"), KeyboardInterrupt(), picker_fixture.Cut()):
            with self.subTest(error=error):
                self.build.side_effect = error
                self.answer(1)
                with self.assertRaises(type(error)):
                    self.launch()
                self.assertEqual(self.state(), self.before)
                partial = self.checkout.call_args.args[0].parent
                self.assertEqual(partial.exists(), isinstance(error, picker_fixture.Cut))
        self.answer(0, 0)
        self.assertEqual(self.launch(), 0)
        self.finished(TAG)

    def test_settings_changed_after_such_a_death_do_not_hold_the_new_build(self):
        self.answer(1, 0)
        self.die_before_the_first_journal()
        self.edit_service(CUSTOM="changed")
        self.latest.side_effect = RuntimeError("github")
        self.answer(0)
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.finished(NEXT)["target"], COMMITS[NEXT])

    def test_death_between_the_new_ticket_and_the_new_journal_keeps_the_new_choice(self):
        self.answer(1, 0)
        self.die_before_the_first_journal()
        plist, ticket, journal = self.state()
        self.assertEqual((plist, journal), (self.before[0], self.before[2]))
        self.assertEqual(json.loads(ticket)["tag"], NEXT)
        self.latest.side_effect = RuntimeError("github")
        self.answer(0)
        self.assertEqual(self.launch(), 0)
        self.finished(NEXT)
        self.checkout.assert_called_once()

    def test_refusals_after_the_new_choice_keep_its_finished_build(self):
        self.answer(1, 0, 0, 0)
        with self.refuse():
            self.assertEqual(self.launch(), 1)
            kept = self.builds()
            self.assertEqual(len(kept), 2)
            self.assertEqual(self.launch(), 1)
        self.assertEqual(self.builds(), kept)
        self.assertEqual(json.loads(self.pending.read_bytes())["tag"], NEXT)
        self.assertEqual([self.trial.path.read_bytes(), self.journal.read_bytes()], self.before[::2])
        self.latest.side_effect = RuntimeError("github")
        self.answer(0)
        self.assertEqual(self.launch(), 0)
        self.finished(NEXT)
        self.checkout.assert_called_once()

    def test_an_unusable_saved_build_leaves_only_the_latest_release(self):
        saved = self.root / json.loads(self.before[1])["id"]
        moved = saved.with_name("moved")
        for check, reason in (("verify", "checkout"), ("check_source", "manager"), ("check_build", "search"),
                              ("folder", "recovery")):
            with self.subTest(check=check):
                if check == "folder":
                    saved.rename(moved)
                else:
                    self.break_saved_build(check, reason)
                # An unfinished attempt still needs exactly this build.
                for phase in ("preparing", "committed"):
                    self.journal.write_text(json.dumps(dict(self.first, phase=phase)))
                    self.latest.reset_mock()
                    with self.assertRaisesRegex(RuntimeError, reason):
                        self.launch()
                    self.latest.assert_not_called()
                    self.assertEqual(self.pending.read_bytes(), self.before[1])
                self.journal.write_bytes(self.before[2])
                before = self.builds()
                self.answer(None)
                self.assertEqual(self.launch(), 0)
                self.assertIn("нельзя использовать", self.trial.out.getvalue())
                # The only dialog is the picker of the new build. Cancel keeps the saved attempt.
                self.trial.choose.assert_called_once()
                self.trial.choose.reset_mock()
                self.assertEqual((self.state(), self.builds()), (self.before, before))
                if check != "folder":
                    getattr(self, check).side_effect = None
        self.answer(0)
        self.assertEqual(self.launch(), 0)
        self.finished(NEXT)

    def test_a_new_build_of_the_same_release_is_named_for_what_it_does(self):
        self.latest.return_value = TAG
        self.answer(None)
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.trial.choose.call_args.args[0],
                         [f"Повторить обновление на сохранённую версию {TAG}",
                          f"Собрать {TAG} заново и выбрать библиотеку"])

    def test_leaving_the_saved_release_never_passes_over_another_unfinished_attempt(self):
        orphan = bridge.operation_home(self.other) / "bridge.json"
        orphan.parent.mkdir(mode=0o700)
        orphan.write_text(json.dumps(dict(phase="preparing", clone=str(self.root / "x/app"), plist=str(self.other))))
        self.answer(1)
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            self.launch()
        self.checkout.assert_not_called()
        self.assertEqual(self.state(), self.before)

    def test_a_journal_that_names_another_service_releases_nothing(self):
        self.journal.write_text(json.dumps(dict(self.first, plist=str(self.other))))
        with self.assertRaisesRegex(RuntimeError, "recovery"):
            self.launch()
        self.latest.assert_not_called()
        self.assertEqual(self.pending.read_bytes(), self.before[1])

    def test_the_release_question_has_its_own_title_where_the_saved_build_supports_it(self):
        asked = []

        def earlier(rows, prompt, *, disabled=None):
            asked.append(None)

        def current(rows, prompt, *, disabled=None, title="library"):
            asked.append(title)

        for choose in (earlier, current):
            with patch.object(picker_fixture.picker_ui, "choose", choose):
                self.assertEqual(self.launch(), 0)
        self.assertEqual(asked, [None, "Какой выпуск установить?"])
        self.assertEqual(self.state(), self.before)

    def test_a_second_library_leaves_the_first_one_upgradable(self):
        self.answer(1, 1)
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.trial.stops, ["service.a", "service.b"])
        self.assertFalse(self.pending.exists())
        self.assertEqual([self.trial.path.read_bytes(), self.journal.read_bytes()], self.before[::2])
        self.answer(0)
        self.assertEqual(self.launch(), 0)
        self.finished(NEXT)
        self.assertNotEqual(self.trial.jobs["service.a"]["WorkingDirectory"],
                            self.trial.jobs["service.b"]["WorkingDirectory"])

    def test_only_a_returned_journal_may_lose_its_ticket(self):
        for phase in ("preparing", "committed"):
            with self.subTest(phase=phase):
                self.pending.unlink(missing_ok=True)
                self.journal.write_text(json.dumps(dict(self.first, phase=phase)))
                with self.assertRaisesRegex(RuntimeError, "recovery"):
                    self.launch()
                self.latest.assert_not_called()
        self.journal.write_bytes(self.before[2])
        self.answer(0)
        self.assertEqual(self.launch(), 0)
        self.finished(NEXT)

    def test_a_saved_attempt_that_moved_on_during_the_dialogs_keeps_its_ticket(self):
        def unfinished(_):
            self.journal.write_text(json.dumps(dict(self.first, phase="preparing")))
            return True

        # The other library is chosen, so only the ticket itself can stop the replacement.
        self.answer(1, 1)
        self.trial.confirm.side_effect = unfinished
        self.assertEqual(self.launch(), 1)
        self.assertEqual(self.state()[:2], self.before[:2])
        self.assertEqual(self.trial.stops, ["service.a"])

    def test_a_service_upgraded_from_another_checkout_no_longer_holds_the_file(self):
        t = self.trial
        ticket = self.before[1]
        bridge.APP = t.checkout("prepared", "3" * 40)
        self.assertEqual(t.invoke("--plist", t.path), 0)
        self.assertEqual(json.loads(self.journal.read_bytes())["phase"], "done")
        self.assertEqual(self.pending.read_bytes(), ticket)
        done = self.journal.read_bytes()
        self.answer(1)
        self.assertEqual(self.launch(), 0)
        self.assertEqual(self.trial.stops, ["service.a", "service.a", "service.b"])
        self.assertEqual(self.journal.read_bytes(), done)
        self.assertFalse(self.pending.exists())
