"""Local picker with isolated metadata and scripted dialogs and service observations."""
import contextlib
import fcntl
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import care
import discovery
import legacy_upgrade as bridge
import picker_ui
import store_copy
import upgrade_picker as picker


observe_status, compare_job, job_field = discovery._status, bridge.matches, bridge.field


@contextlib.contextmanager
def disks_numbered_anew():
    """What a program sees after a restart in which macOS gave the disks other numbers."""
    class Seen:
        def __init__(self, found):
            self.found = found

        def __getattr__(self, name):
            return self.found.st_dev + 1 if name == "st_dev" else getattr(self.found, name)

    stat, lstat = Path.stat, Path.lstat
    with patch.object(Path, "stat", lambda path, **options: Seen(stat(path, **options))), \
            patch.object(Path, "lstat", lambda path: Seen(lstat(path))):
        yield


class Cut(BaseException):
    pass


class Picker(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.dict(os.environ, HOME=str(self.home)))
        self.agents = self.home / "Library/LaunchAgents"
        self.agents.mkdir(parents=True)
        self.out = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.log = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        self.choose = stack.enter_context(patch.object(picker_ui, "choose", return_value=0))
        self.confirm = stack.enter_context(patch.object(picker_ui, "confirm", return_value=True))
        self.notify = stack.enter_context(patch.object(picker_ui, "notify"))
        self.revisions = {}
        self.app = self.checkout("Новая версия", "1" * 40)
        self.pid, self.status, self.corrected = 17, "running", True
        self.jobs = {}
        self.path = self.install("a", bridge.NOVEMBER, 12341)
        self.original = self.path.read_bytes()
        self.cut = None
        self.stages = []
        self.stops = []
        stack.enter_context(patch.multiple(
            discovery, _revision=self.revisions.get, _status=self.observe,
            _pilot_patch=lambda root, rev: self.corrected if rev == bridge.PILOT else None,
            _run=lambda *args: subprocess.CompletedProcess(args, 113, "", "")))
        stack.enter_context(patch.multiple(
            bridge, APP=self.app, revision=self.revisions.get, identify=lambda root: self.revisions[root][:7],
            verify_running=lambda ctx, out: self.assertEqual(out, ctx["old"]),
            loaded=lambda ctx: self.jobs.get(ctx["label"]), stop=self.stop, matches=self.assertEqual,
            ensure_running=self.start, listening=lambda port: any(
                int(doc["EnvironmentVariables"]["PORT"]) == port for doc in self.jobs.values()),
            field=lambda out, key: str(self.pid) if key == "pid" and out else "",
            verify_launcher=lambda ctx, doc: self.assertEqual(self.jobs[ctx["label"]], doc)))
        stack.enter_context(patch.multiple(
            bridge.legacy_store, preflight=lambda ctx: None, stage=self.stage, unchanged=lambda ctx, info: None,
            _idle=lambda roots: None))
        stack.enter_context(patch.multiple(
            bridge.legacy_launch, preflight=lambda ctx: None, prepare=self.launcher, check=lambda ctx, info, running: None))
        self.opened = stack.enter_context(patch("updater.MacPlatform.open_folder"))       # never a window of Finder
        emit = bridge.emit

        def cut(ctx, event, **fields):
            emit(ctx, event, **fields)
            if self.cut == event:
                raise Cut()

        stack.enter_context(patch.object(bridge, "emit", cut))

    def checkout(self, name, revision):
        root = self.home / name
        server = root / "apps/server"
        (server / "src").mkdir(parents=True)
        (server / "src/main.ts").touch()
        (server / "package.json").write_text('{"name":"@knowledge-os/server"}')
        (root / "package.json").write_text('{"name":"knowledge-os"}')
        self.revisions[root] = revision
        return root

    def install(self, name, revision, port, *, managed=None, **settings):
        root = managed or self.checkout("source " + name, revision)
        data = self.home / ("data " + name)
        data.mkdir()
        (data / "sync.sqlite").touch()
        args = ["/bin/node", "apps/server/src/main.ts"]
        if managed:
            args[:0] = ["/bin/python3", "/state/launcher.py", "--state", "/state", "--"]
        config = dict(Label="service." + name, RunAtLoad=True, WorkingDirectory=str(root), ProgramArguments=args,
                      EnvironmentVariables=dict(PORT=str(port), DATA_DIR=str(data), CUSTOM="private-marker", **settings))
        path = self.agents / (name + " unrelated.plist")
        path.write_bytes(plistlib.dumps(config))
        self.jobs[config["Label"]] = config
        return path

    def observe(self, row, config):
        if row["label"] not in self.jobs:
            return "inactive", "not_loaded"
        row.update(pid=self.pid, listenerPid=self.pid + int(row["launchForm"] == "managed"))
        return self.status, None

    def stop(self, ctx, out):
        self.stops.append(ctx["label"])
        self.jobs.pop(ctx["label"], None)

    def start(self, ctx, doc):
        self.jobs[ctx["label"]] = doc

    def stage(self, ctx):
        self.stages.append(ctx["id"])
        folder = ctx["run"] / "legacy" / "copy"
        folder.mkdir(parents=True)
        receipt = dict(install=ctx["id"], release=ctx["release"], roots=ctx["roots"], format=1, files={},
                       complete=True, originals=dict(missing=[], damaged=[], unreadable=[]),
                       counts=dict(originals_missing=0, originals_damaged=0), history_heads={"-": 1})
        raw = json.dumps(receipt).encode()
        (folder / store_copy.COPY_FILE).write_bytes(raw)
        (folder / store_copy.DIGEST_FILE).write_text(bridge.digest(raw))
        roots = {role: str(ctx["generation"] / role) for role in store_copy.ROLES}
        for role, root in roots.items():
            Path(root).mkdir(parents=True)
            marker = store_copy.store_file_content(ctx["id"], role)
            (Path(root) / store_copy.STORE_FILE).write_text(json.dumps(marker))
        (Path(roots["data"]) / "sync.sqlite").touch()
        return dict(roots=roots, backup=str(folder), digest=bridge.digest(raw), counts={"history_head": 1},
                    release=ctx["release"])

    def launcher(self, ctx, info):
        state = ctx["state"]
        (state / "commands").mkdir(parents=True)
        shutil.copy(bridge.updater.__file__, state / "commands")
        setup = dict(install=ctx["id"], backups=str(ctx["backups"]), plist=str(ctx["plist"]))
        (state / store_copy.SETUP).write_text(json.dumps(setup))
        store_copy.write_pointer(state, dict(kind="ordinary", roots=info["roots"], install=ctx["id"], generation=1))
        (state / "adoption.json").write_bytes(bridge.legacy_launch._manifest(ctx, info))
        with patch.object(bridge.legacy_launch, "_path", return_value="/bin"):
            return bridge.legacy_launch._document(ctx, info["roots"])

    def invoke(self, *args):
        with patch.object(sys, "argv", ["Upgrade.command", *map(str, args)]):
            status = bridge.main()
        for result in (self.out.getvalue(), self.log.getvalue(), self.choose.call_args, self.confirm.call_args,
                       self.notify.call_args):
            self.assertNotIn("private-marker", str(result))
        return status

    def untouched(self):
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertFalse(self.stops)
        self.assertFalse(bridge.upgrade_root().exists())

    def interrupt(self, event):
        self.cut = event
        with self.assertRaises(Cut):
            self.invoke()
        self.cut = None
        self.choose.reset_mock()
        self.confirm.reset_mock()
        return bridge.operation_home(self.path) / "bridge.json"

    def test_no_args_lists_one_or_many_without_a_default_or_a_lock(self):
        self.choose.return_value = None
        with patch.object(bridge.fcntl, "flock", side_effect=AssertionError("not confirmed")):
            self.assertEqual(self.invoke(), 0)
            self.assertEqual(len(self.choose.call_args.args[0]), 1)
            self.install("b", bridge.PILOT, 12342)
            self.install("c", None, 12343, managed=self.checkout("managed", "2" * 40))
            self.install("d", bridge.NOVEMBER, 12344, KWIZ_PROFILE="private-marker")
            self.install("e", None, 12345)
            self.assertEqual(self.invoke(), 0)
            rows = self.choose.call_args.args[0]
            self.assertEqual(self.choose.call_args.kwargs["disabled"], {2, 3, 4})
            self.assertIn("Ноябрь d01c2d5 · 12341 · service.a · работает", rows[0])
            self.assertIn("Пилот edc0298", rows[1])
            self.assertIn("Update", rows[2])
            self.confirm.assert_not_called()
        self.untouched()

    def test_invalid_disabled_and_missing_responses_never_start(self):
        self.install("b", bridge.PILOT, 12342)
        self.corrected = False
        for selection in [-1, 1, True, "0", 2]:
            self.choose.return_value = selection
            self.assertEqual(self.invoke(), 1)
            self.confirm.assert_not_called()
        self.choose.return_value = 0
        for confirmation in [False, None, 1, "True"]:
            self.confirm.return_value = confirmation
            self.assertEqual(self.invoke(), 0)
        for token in ("d01c2d5", "service.a", "127.0.0.1:12341", str(self.app), "1" * 12,
                      "остановится", "резервную копию", "синхронизации", "MCP", "папках"):
            self.assertIn(token, self.confirm.call_args.args[0])
        self.untouched()

    def test_empty_unreadable_and_broken_dialog(self):
        self.path.unlink()
        self.assertEqual(self.invoke(), 0)
        self.assertIn("LaunchAgents", str(self.notify.call_args))
        self.agents.rmdir()
        self.assertEqual(self.invoke(), 1)
        self.assertIn("launch_agents_unreadable", self.log.getvalue())
        self.agents.mkdir()
        self.path.write_bytes(self.original)
        self.choose.side_effect = RuntimeError("private-marker")
        self.notify.side_effect = OSError("private-marker")
        self.assertEqual(self.invoke(), 1)
        self.assertIn("Finder", self.out.getvalue())
        self.untouched()

    def test_inactive_unconfirmed_duplicate_and_busy(self):
        for self.status in ("inactive", "unconfirmed"):
            self.assertEqual(self.invoke(), 1)
            self.assertEqual(self.choose.call_args.kwargs["disabled"], {0})
        self.status = "running"
        second = self.install("b", bridge.PILOT, 12341)
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.choose.call_args.kwargs["disabled"], {0, 1})
        second.unlink()
        fd = os.open(self.agents, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.invoke(), 1)
            self.assertIn("busy", self.out.getvalue())
        finally:
            os.close(fd)
        self.untouched()

    def test_same_path_plist_pid_source_and_destination_replacements(self):
        def replace():
            temporary = self.home / "new"
            temporary.write_bytes(self.original)
            temporary.replace(self.path)

        def swap_data():
            data = self.home / "data a"
            data.rename(self.home / "moved")
            data.mkdir()
            (data / "sync.sqlite").touch()

        for change in (replace, swap_data, lambda: setattr(self, "pid", 18),
                       lambda: self.revisions.update({self.app: "2" * 40}),
                       lambda: self.revisions.update({self.home / "source a": bridge.PILOT})):
            with self.subTest(change=change):
                self.confirm.side_effect = lambda text: (change(), True)[1]
                self.assertEqual(self.invoke(), 1)
                self.untouched()

    def test_explicit_and_picker_refuse_occupied_target(self):
        self.install("managed", None, 12343, managed=self.app)
        self.assertEqual(self.invoke("--plist", self.path), 1)
        self.assertIn("target_busy", self.out.getvalue())
        self.choose.assert_not_called()
        self.assertEqual(self.invoke(), 1)
        self.confirm.assert_not_called()
        self.untouched()

    def test_occupied_target_detected_after_confirmation_or_during_preflight(self):
        def occupy(_):
            self.install("neighbor", None, 12344, managed=self.app)
            return True

        self.confirm.side_effect = occupy
        self.assertEqual(self.invoke(), 1)
        self.untouched()
        (self.agents / "neighbor unrelated.plist").unlink()
        self.confirm.side_effect = None
        with patch.object(bridge.legacy_store, "preflight", side_effect=lambda ctx: setattr(self, "pid", 22)):
            self.assertEqual(self.invoke(), 1)
        self.untouched()

    def test_protected_store_marker_is_not_an_ordinary_candidate(self):
        (self.home / "data a" / ".kwiz-stamp").touch()
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.choose.call_args.kwargs["disabled"], {0})
        self.confirm.assert_not_called()
        self.untouched()

    def test_selected_path_survives_reordering_and_completes_only_once(self):
        self.confirm.side_effect = lambda message: bool(self.install("0", bridge.PILOT, 12342))
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.stops, ["service.a"])
        self.assertEqual(len(self.stages), 1)
        self.assertIn("Status", str(self.notify.call_args))
        self.assertIn("UPGRADE_COMPLETED", self.out.getvalue())
        self.confirm.reset_mock()
        self.assertEqual(self.invoke(), 1)
        self.confirm.assert_not_called()
        self.assertEqual(self.invoke("--plist", self.path), 0)
        self.assertEqual(len(self.stages), 1)

    def test_disarmed_journal_reserves_checkout_until_retry(self):
        journal = self.interrupt("SOURCE_STOPPED")
        before = journal.read_bytes()
        second = self.install("b", bridge.PILOT, 12342)
        self.assertEqual(self.invoke("--plist", second), 1)
        self.assertIn("target_busy", self.out.getvalue())
        self.choose.return_value = None
        self.assertEqual(self.invoke(), 0)
        self.assertIn("Продолжить", self.choose.call_args.args[0][1])
        self.assertEqual(self.choose.call_args.kwargs["disabled"], {0})
        self.assertEqual(journal.read_bytes(), before)
        self.choose.return_value = 1
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.stops, ["service.a", "service.a"])
        self.assertEqual(json.loads(journal.read_bytes())["phase"], "done")

    def test_committed_inert_or_switched_retry_keeps_generation(self):
        for event in ["ACTIVATION_COMMITTED", "SERVICE_STARTED"]:
            with self.subTest(event=event):
                journal = self.interrupt(event)
                record = json.loads(journal.read_bytes())
                upload = Path(record["info"]["roots"]["data"]) / "accepted"
                upload.write_bytes(b"accepted")
                self.confirm.return_value = False
                self.assertEqual(self.invoke(), 0)
                self.assertIn(record["id"][:8], self.confirm.call_args.args[0])
                self.assertEqual(json.loads(journal.read_bytes()), record)
                self.confirm.return_value = True
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.stages, [record["id"]])
        self.assertEqual(upload.read_bytes(), b"accepted")
        self.assertEqual(self.stops, ["service.a"])

    def test_a_committed_attempt_that_is_held_up_never_sends_to_the_old_version(self):
        journal = self.interrupt("SERVICE_STARTED")
        second = self.install("b", bridge.PILOT, 12342)
        self.choose.return_value = None
        for reason, issue, row, said in (
                ("server_child_mismatch", "port_in_use", "порт занят другой программой", "Порт 12341 занят другой программой"),
                ("launcher_waits", "launcher_waits", "новая версия ждёт, причину назовёт её страница", "Откройте http://127.0.0.1:12341"),
                ("service_state_unknown", "unconfirmed", "не удалось проверить службу", "Причина названа в списке")):
            def held(found, config):
                usual = self.observe(found, config)
                return ("unconfirmed", reason) if found["launchForm"] == "managed" else usual
            with self.subTest(reason=reason), patch.object(discovery, "_status", held):
                self.assertEqual(self.invoke(), 0)
                rows, prompt = self.choose.call_args.args
                self.assertEqual(self.choose.call_args.kwargs["disabled"], {0, 1})
                self.assertTrue(rows[0].endswith("не подтверждена — " + row), rows)
                self.assertIn("отдельная новая папка", rows[1])
                self.assertIn("уже подтверждено", prompt)
                self.assertIn(said, prompt)
                self.assertEqual("другой программой" in prompt, issue == "port_in_use")
                self.assertIn("снова откройте этот же Upgrade.command", prompt)
                self.assertNotIn("запустите ноябрьскую", prompt)
                self.assertEqual(self.invoke("--plist", self.path), 1)
                self.assertIn(f'"reason": "{issue}"', self.out.getvalue())
        second.unlink()
        self.choose.return_value = 0
        self.assertEqual(self.invoke(), 0)          # once the port is free the same command ends it
        self.assertEqual((json.loads(journal.read_bytes())["phase"], self.stops), ("done", ["service.a"]))

    def test_changed_journal_or_original_cannot_resume(self):
        journal = self.interrupt("SOURCE_STOPPED")
        before = journal.read_bytes()

        def swap(_):
            journal.write_bytes(before + b" ")
            return True

        self.confirm.side_effect = swap
        self.assertEqual(self.invoke(), 1)
        self.assertNotIn("service.a", self.jobs)
        saved = journal.parent / json.loads(before)["id"] / "original.plist"
        saved.write_bytes(b"private-marker")
        self.assertEqual(self.invoke(), 1)
        self.assertNotIn("service.a", self.jobs)
        self.assertFalse(self.stages)

    def test_damaged_commit_cannot_start_or_return_to_the_old_writer(self):
        journal = self.interrupt("ACTIVATION_COMMITTED")
        record = json.loads(journal.read_bytes())
        journal.write_text(json.dumps(dict(record, phase="preparing")))
        self.assertEqual(self.invoke(), 1)
        self.assertNotIn("service.a", self.jobs)
        journal.write_text(json.dumps(record))
        (Path(record["info"]["backup"]) / store_copy.COPY_FILE).write_bytes(b"damaged")
        self.assertEqual(self.invoke(), 1)
        self.assertIn("incomplete_backup", self.out.getvalue())
        self.assertNotIn("service.a", self.jobs)
        self.assertEqual(json.loads(journal.read_bytes()), record)

    @staticmethod
    def lost(name, **more):
        return dict(dict(original="blob/" + "a" * 64, state="missing", name=name, place=None, earlier=False, trashed=False, workspace=""), **more)

    def test_lost_originals_are_named_with_the_way_back(self):
        lost = self.lost

        def stage(ctx):
            ctx["losses"] = losses
            raise RuntimeError("incomplete_backup")
        losses = [lost("Договор.txt"), lost("план\n.md", place="/Users/USER/Заметки/план.md", state="damaged", earlier=True, trashed=True), lost(None, original="blob/" + "b" * 64)]
        with patch.object(bridge.legacy_store, "stage", stage):
            self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.jobs["service.a"]["WorkingDirectory"], str(self.home / "source a"))        # the former service runs, as the words say
        for said in (self.notify.call_args.args[1], self.out.getvalue()):
            for words in ("(incomplete_backup)", "пропал: «Договор.txt», загружен в программе", "повреждён: более ранняя версия файла «план .md», /Users/USER/Заметки/план.md, в корзине",
                          "blob/" + "b" * 64, "http://127.0.0.1:12341", "«Upload file»", "снова откройте этот же Upgrade.command"):
                self.assertIn(words, said)
        self.assertNotIn("Договор", self.log.getvalue())                    # the log keeps no names
        losses[:] = [lost(f"файл {number}.txt") for number in range(3000)]
        with patch.object(bridge.legacy_store, "stage", stage):
            self.assertEqual(self.invoke(), 1)
            shown = self.notify.call_args.args[1]
            self.assertLess(len(shown.splitlines()), 45)
            self.assertIn("и ещё 2995", shown)
            self.assertIn("файл 2999.txt", self.out.getvalue())
            self.assertEqual(self.invoke("--plist", self.path), 1)          # an agent's route has no dialog
        self.assertIn("файл 2999.txt", self.log.getvalue())

    def test_lost_files_never_hide_that_the_former_service_did_not_come_back(self):
        def stage(ctx):
            ctx["losses"] = [self.lost("Договор.txt")]
            raise RuntimeError("incomplete_backup")
        for failing, reason in (((bridge, "ensure_running"), "bootstrap_failed"), ((bridge.legacy_store, "_idle"), "stop_not_proved")):
            for route in ((), ("--plist", self.path)):
                with self.subTest(reason=reason, route=route[:1]):
                    self.returned()
                    for stream in (self.out, self.log):
                        stream.truncate(stream.seek(0))
                    with patch.object(bridge.legacy_store, "stage", stage), patch.object(*failing, side_effect=RuntimeError(reason)):
                        self.assertEqual(self.invoke(*route), 1)
                    self.assertNotIn("service.a", self.jobs)
                    for said in (self.log.getvalue(),) if route else (self.notify.call_args.args[1], self.out.getvalue()):
                        self.assertNotIn("снова работает", said)
                        for words in (f"({reason})", "Не запускайте старую версию вручную", "пропал: «Договор.txt»"):
                            self.assertIn(words, said)

    def test_a_library_still_in_preparation_is_not_called_a_fault(self):
        with patch.object(bridge.legacy_launch, "check", side_effect=RuntimeError("service_preparing")):
            self.assertEqual(self.invoke(), 1)
            for said in (self.notify.call_args.args[1], self.out.getvalue()):
                for words in ("ещё готовит библиотеку (service_preparing)", "откройте этот же Upgrade.command ещё раз", "Не запускайте старую версию вручную"):
                    self.assertIn(words, said)
                self.assertNotIn("Проверьте указанную причину", said)
            self.assertEqual(self.invoke("--plist", self.path), 1)
        self.assertIn("is still preparing the library", self.out.getvalue())
        self.assertEqual(self.invoke(), 0)

    @contextlib.contextmanager
    def closed_port(self, listener=None):
        """The real look at the service, as `launchctl` prints it while the server behind its living launcher does not listen yet.
        Gives the calls of the last check. `listener`: a process that is not the launcher's has the port."""
        def printed(ctx=None):
            job = self.jobs["service.a"]
            lines = lambda items: "".join(f"\t\t{item}\n" for item in items)     # noqa: E731
            return (f"\tpath = {self.path}\n\tstate = running\n\tprogram = {job['ProgramArguments'][0]}\n\targuments = {{\n{lines(job['ProgramArguments'])}\t}}\n"
                    f"\tworking directory = {job['WorkingDirectory']}\n\tenvironment = {{\n"
                    + lines(f"{key} => {value}" for key, value in job["EnvironmentVariables"].items()) + f"\t}}\n\tpid = {self.pid}\n")

        def run(*command):
            if command[0].endswith("launchctl"):
                return subprocess.CompletedProcess(command, 0, printed(), "")
            if command[0].endswith("lsof") and listener:
                return subprocess.CompletedProcess(command, 0, f"{listener}\n", "")
            return subprocess.CompletedProcess(command, 1, "", "")
        with patch.multiple(discovery, _status=observe_status, _run=run), \
                patch.multiple(bridge, matches=compare_job, field=job_field, loaded=printed), \
                patch.object(bridge.legacy_launch, "check") as check:
            yield check

    def test_the_command_opened_again_during_the_preparation_waits_again(self):
        with patch.object(bridge.legacy_launch, "check", side_effect=RuntimeError("service_preparing")):
            self.assertEqual(self.invoke(), 1)
        journal = bridge.operation_home(self.path) / "bridge.json"
        committed = journal.read_bytes()
        for route in ((), ("--plist", self.path)):
            with self.subTest(route=route[:1]), self.closed_port() as check:
                check.side_effect = RuntimeError("service_preparing")
                self.assertEqual(self.invoke(*route), 1)
                check.assert_called_once()
                self.assertIn("service_preparing", self.log.getvalue() if not route else self.out.getvalue())
            with self.subTest(route=route[:1], listener="another"), self.closed_port(listener=99) as check:
                self.choose.return_value = None              # nothing can be chosen
                self.assertEqual(self.invoke(*route), int(bool(route)))
                check.assert_not_called()
                self.choose.return_value = 0
        self.assertEqual(self.choose.call_args.kwargs["disabled"], {0})
        self.assertEqual(journal.read_bytes(), committed)
        with self.closed_port():
            self.assertEqual(self.invoke(), 0)
        self.assertEqual(json.loads(journal.read_bytes())["phase"], "done")

    def returned(self):
        """This build cannot migrate the library, so the old service is back on its own store."""
        with patch.object(bridge.legacy_store, "stage", side_effect=RuntimeError("migration_failed")):
            self.assertEqual(self.invoke("--plist", self.path), 1)
        journal = bridge.operation_home(self.path) / "bridge.json"
        record = json.loads(journal.read_bytes())
        self.assertEqual(record["phase"], "returned")
        self.assertEqual(self.path.read_bytes(), self.original)
        return journal, record

    def another_checkout(self):
        bridge.APP = self.checkout("Другая сборка", "2" * 40)

    def updated_in_place(self):
        self.revisions[self.app] = "2" * 40

    def check_new_attempt(self, change, *args):
        journal, first = self.returned()
        change()
        self.assertEqual(self.invoke(*args), 0)
        record = json.loads(journal.read_bytes())
        self.assertEqual((record["phase"], record["target"], record["clone"]), ("done", "2" * 40, str(bridge.APP)))
        self.assertNotEqual(record["id"], first["id"])
        self.assertTrue((journal.parent / first["id"] / "original.plist").is_file())

    def test_returned_service_can_be_upgraded_from_another_checkout(self):
        self.check_new_attempt(self.another_checkout, "--plist", self.path)

    def test_returned_service_can_be_upgraded_from_the_same_checkout_at_a_new_release(self):
        self.check_new_attempt(self.updated_in_place, "--plist", self.path)

    def test_returned_service_is_an_ordinary_choice_for_another_build(self):
        self.check_new_attempt(self.another_checkout)
        self.assertNotIn("Продолжить", self.choose.call_args.args[0][0])
        self.assertNotIn("Продолжить", self.confirm.call_args.args[0])

    def edit(self, change):
        """The owner changes the old service's settings and loads them."""
        config = plistlib.loads(self.path.read_bytes())
        change(config["EnvironmentVariables"])
        self.path.write_bytes(plistlib.dumps(config))
        self.jobs["service.a"] = config

    def test_returned_service_with_new_settings_is_a_first_upgrade_for_another_build(self):
        journal, first = self.returned()
        self.another_checkout()
        self.edit(lambda env: env.update(PORT="12399"))
        self.revisions[self.home / "source a"] = bridge.PILOT
        shutil.rmtree(journal.parent / first["id"])
        current = self.path.read_bytes()
        self.assertEqual(self.invoke(), 0)
        self.assertIn("12399", self.choose.call_args.args[0][0])
        record = json.loads(journal.read_bytes())
        self.assertEqual((record["phase"], record["original"], record["source"]),
                         ("done", bridge.digest(current), bridge.PILOT[:7]))
        self.assertEqual((journal.parent / record["id"] / "original.plist").read_bytes(), current)

    def test_only_the_old_services_own_store_can_be_upgraded_after_a_return(self):
        journal, first = self.returned()
        self.another_checkout()
        before = journal.read_bytes()
        marker = self.home / "data a/.kwiz-stamp"
        leftover = journal.parent / first["id"] / "generation/data"
        leftover.mkdir(parents=True)
        (leftover / "sync.sqlite").touch()
        for name, change, undo in (
                ("protected", marker.touch, marker.unlink),
                ("stopped", lambda: setattr(self, "status", "inactive"), lambda: setattr(self, "status", "running")),
                ("failed copy", lambda: self.edit(lambda env: env.update(DATA_DIR=str(leftover))), lambda: None)):
            with self.subTest(name=name):
                change()
                self.assertEqual(self.invoke("--plist", self.path), 1)
                self.assertEqual(self.invoke(), 1)
                self.assertEqual(self.choose.call_args.kwargs["disabled"], {0})
                self.assertEqual(journal.read_bytes(), before)
                undo()
        self.path.write_bytes(self.original)
        self.jobs["service.a"] = plistlib.loads(self.original)
        self.confirm.side_effect = lambda message: bool(journal.write_bytes(before + b" "))
        self.assertEqual(self.invoke(), 1)
        self.assertIn("selection_changed", self.out.getvalue())
        self.assertEqual(self.stops, ["service.a"])

    def test_retry_in_the_same_build_keeps_its_strict_proofs(self):
        journal, first = self.returned()
        before = journal.read_bytes()
        saved = journal.parent / first["id"] / "original.plist"
        for reason, change, undo in (
                ("plist_changed", lambda: self.edit(lambda env: env.update(CUSTOM="changed")),
                 lambda: self.edit(lambda env: env.update(CUSTOM="private-marker"))),
                ("saved_plist_changed", lambda: saved.write_bytes(b"other"), lambda: saved.write_bytes(self.original)),
                ("source_changed", lambda: self.revisions.update({self.home / "source a": bridge.PILOT}),
                 lambda: self.revisions.update({self.home / "source a": bridge.NOVEMBER}))):
            with self.subTest(reason=reason):
                change()
                self.assertEqual(self.invoke("--plist", self.path), 1)
                self.assertEqual(json.loads(self.out.getvalue().splitlines()[-1])["reason"], reason)
                self.assertEqual(journal.read_bytes(), before)
                undo()

    def test_unfinished_attempt_still_binds_its_own_build(self):
        for event in ("SOURCE_STOPPED", "ACTIVATION_COMMITTED"):
            journal = self.interrupt(event)
            before = journal.read_bytes(), self.path.read_bytes()
            for change, reason in ((self.another_checkout, "unsupported_source"),
                                   (self.updated_in_place, "target_changed")):
                with self.subTest(event=event, reason=reason):
                    change()
                    self.assertEqual(self.invoke("--plist", self.path), 1)
                    self.assertEqual(json.loads(self.out.getvalue().splitlines()[-1])["reason"], reason)
                    self.assertEqual((journal.read_bytes(), self.path.read_bytes()), before)
                    self.assertNotIn("service.a", self.jobs)
                    bridge.APP = self.app
                    self.revisions[self.app] = "1" * 40
                    self.revisions.pop(self.home / "Другая сборка", None)
                    shutil.rmtree(self.home / "Другая сборка", ignore_errors=True)

    def move_external(self):
        folder = self.home / "custom agents"
        folder.mkdir()
        self.path = self.path.rename(folder / "external.plist")
        self.agents.rmdir()

    def test_external_plist_can_upgrade_and_retry_without_a_default_folder(self):
        self.move_external()
        self.agents.parent.rmdir()
        self.assertEqual(self.invoke("--plist", self.path), 0)
        self.assertFalse(self.agents.exists())
        self.assertEqual(self.invoke("--plist", self.path), 0)
        self.assertEqual(len(self.stages), 1)
        self.choose.assert_not_called()
        self.confirm.assert_not_called()
        self.notify.assert_not_called()
        self.assertEqual(self.invoke("--list"), 1)
        self.assertEqual(self.invoke(), 1)
        self.assertIn("launch_agents_unreadable", self.log.getvalue())

    def test_external_plist_still_refuses_redirected_or_unreadable_inventory(self):
        self.move_external()
        self.agents.symlink_to(self.home / "not there")
        self.assertEqual(self.invoke("--plist", self.path), 1)
        self.agents.unlink()
        self.agents.symlink_to(self.path.parent)
        self.assertEqual(self.invoke("--plist", self.path), 1)
        self.agents.unlink()
        self.agents.mkdir()
        with patch.object(os, "listdir", side_effect=PermissionError("private-marker")):
            self.assertEqual(self.invoke("--plist", self.path), 1)
        self.assertEqual(self.out.getvalue().count("launch_agents_unreadable"), 3)
        self.untouched()

    def test_explicit_upgrade_and_interrupted_retry_never_show_dialogs(self):
        self.cut = "SERVICE_STARTED"
        with self.assertRaises(Cut):
            self.invoke("--plist", self.path)
        self.cut = None
        self.assertEqual(self.invoke("--plist", self.path), 0)
        self.assertEqual(len(self.stages), 1)
        self.choose.assert_not_called()
        self.confirm.assert_not_called()
        self.notify.assert_not_called()
        events = [json.loads(line) for line in self.out.getvalue().splitlines()]
        self.assertEqual(len({event["id"] for event in events}), 1)
        self.assertEqual(len({event["operation_id"] for event in events}), 2)
        for event in events:
            self.assertIn(event["operation_id"], self.log.getvalue())

    def test_the_condition_stands_before_anything_is_agreed_to(self):
        self.confirm.return_value = False
        self.assertEqual(self.invoke(), 0)
        said = self.confirm.call_args.args[0]
        condition = ("Ставьте Knowledge OS только на Mac, которым пользуетесь вы один. Пароля у программы нет: любой, кто войдёт в этот Mac под любой "
                     "учётной записью, сможет прочитать и изменить всю библиотеку.")
        self.assertIn(condition + "\n\nАдрес останется прежним.", said)
        self.untouched()

    def test_the_last_window_names_the_next_step_and_opens_the_folder(self):
        folder = self.home / "Knowledge OS"
        self.assertEqual(self.invoke(), 0)
        step = "Чтобы библиотека копировалась сама, подключите внешний диск и откройте «Копия на диск» в папке Knowledge OS."
        self.assertIn(step, self.notify.call_args.args[1])
        self.opened.assert_called_once_with(folder)
        self.assertEqual({path.name for path in folder.iterdir() if not path.name.startswith(".")}, set(care.VISIBLE))
        state = next(bridge.operation_home(self.path).glob("*/state"))
        for name in care.VISIBLE:
            self.assertIn(str(state / "commands"), (folder / name).read_text())

    def test_the_last_window_names_the_folder_that_is_ours(self):
        own = self.home / "Knowledge OS"
        own.mkdir()
        (own / "моё.txt").touch()
        self.assertEqual(self.invoke(), 0)
        self.assertIn("в папке Knowledge OS (12341).", self.notify.call_args.args[1])
        self.opened.assert_called_once_with(self.home / "Knowledge OS (12341)")
        self.assertEqual(os.listdir(own), ["моё.txt"])

    def test_the_last_window_without_a_folder_says_how_to_get_it(self):
        for name in ("Knowledge OS", "Knowledge OS (12341)"):
            (self.home / name).touch()
        self.assertEqual(self.invoke(), 0)
        said = self.notify.call_args.args[1]
        self.assertNotIn("откройте «Копия на диск»", said)
        self.assertIn("Папка Knowledge OS с файлом «Копия на диск» не создана", said)
        self.assertIn("откройте Status", said)
        self.opened.assert_not_called()

    def test_the_explicit_command_makes_the_files_and_opens_nothing(self):
        self.assertEqual(self.invoke("--plist", self.path), 0)
        self.assertTrue((self.home / "Knowledge OS/Копия на диск.command").is_file())
        self.opened.assert_not_called()

    def graph_ready(self):
        """The bridge fixture replaces the graph writer, never the selection or its locks."""
        def stage(ctx):
            info = self.stage(ctx)
            (Path(info["roots"]["graph"]) / "graph.sqlite").touch()
            info["whole_store_copy"] = dict(id="initial", digest="a" * 64)
            return info

        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(bridge.legacy_store, "stage", stage))
        self.owner = stack.enter_context(patch.object(picker_ui, "graph_owner", return_value=("Example Name", ["Example Alias"])))
        self.check_graph = stack.enter_context(patch("graph_setup.eligibility", return_value="fresh"))
        self.write_graph = stack.enter_context(patch("graph_setup.setup"))

    def test_graph_after_activation_compares_the_same_live_installation(self):
        self.graph_ready()

        def setup(ctx, name, aliases):
            self.assertEqual(ctx["record"]["phase"], "done")
            self.assertEqual(ctx["plist"], self.path)
            self.assertEqual((name, aliases), ("Example Name", ["Example Alias"]))
            for fd in ctx["graph_locks"]:
                os.fstat(fd)
            with self.assertRaisesRegex(RuntimeError, "^busy$"), bridge.upgrade_locks(self.path):
                self.fail("setup did not hold both upgrade locks")

        self.write_graph.side_effect = setup
        self.assertEqual(self.invoke(), 0)
        self.owner.assert_called_once_with("service.a", "http://127.0.0.1:12341")
        self.write_graph.assert_called_once()
        self.assertIn("Граф настроен", self.notify.call_args.args[1])
        self.assertIn("/backups/initial", self.notify.call_args.args[1])
        self.assertIn("GRAPH_SETUP_ACCEPTED", self.log.getvalue())
        for output in (self.out.getvalue(), self.log.getvalue(), str(self.notify.call_args)):
            self.assertNotIn("Example", output)

    def test_deferred_graph_returns_to_its_own_installation_without_migration(self):
        self.graph_ready()
        self.owner.side_effect = [None, ("A B", [])]
        self.assertEqual(self.invoke(), 0)
        self.assertIn(str(self.app / "apps/updater/Upgrade.command"), self.notify.call_args.args[1])
        self.write_graph.assert_not_called()
        self.assertEqual(self.invoke(), 0)
        self.write_graph.assert_called_once()
        self.assertNotIn("данные сайта", self.notify.call_args.args[1])
        self.assertIn("«Копия на диск»", self.notify.call_args.args[1])
        care.write(next(bridge.operation_home(self.path).glob("*/state")), care.OWN, {"disk": {"uuid": "A", "name": "x", "ready": True}})
        self.opened.reset_mock()
        self.check_graph.return_value = "existing"
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.owner.call_count, 2)
        self.write_graph.assert_called_once()
        self.assertNotIn("«Копия на диск»", self.notify.call_args.args[1])       # a disk is chosen: nothing is left to do
        self.opened.assert_not_called()
        self.assertEqual(len(self.stages), 1)
        self.confirm.assert_called_once()
        self.choose.assert_called_once()

    def test_changed_listener_after_graph_consent_stops_setup_only(self):
        self.graph_ready()

        def changed(*unused):
            self.pid += 5
            return ("Example Name", [])

        self.owner.side_effect = changed
        self.assertEqual(self.invoke(), 0)
        self.owner.assert_called_once()
        self.write_graph.assert_not_called()
        self.assertIn("graph_target_changed", self.log.getvalue())
        self.assertIn("обновлена", self.notify.call_args.args[0])
        self.assertIn("данные сайта", self.notify.call_args.args[1])

    def test_failed_dialog_and_partial_write_never_undo_installation(self):
        self.graph_ready()
        self.owner.side_effect = RuntimeError("private-marker")
        self.assertEqual(self.invoke(), 0)
        self.write_graph.assert_not_called()
        self.assertIn("dialog_failed", self.log.getvalue())
        self.owner.side_effect = None
        self.write_graph.side_effect = RuntimeError("private-marker")
        self.assertEqual(self.invoke(), 0)
        self.assertIn("setup_incomplete", self.log.getvalue())
        self.assertIn("вместе", self.notify.call_args.args[1])
        self.assertEqual(self.stops, ["service.a"])

    def test_explicit_cli_and_protected_candidates_never_ask_for_graph_setup(self):
        self.graph_ready()
        self.assertEqual(self.invoke("--plist", self.path), 0)
        self.owner.assert_not_called()
        self.check_graph.assert_not_called()
        self.write_graph.assert_not_called()
