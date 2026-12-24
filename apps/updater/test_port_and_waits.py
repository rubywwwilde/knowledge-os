"""T-419, SPEC-335 part 1: the port is the one in the plist at each command, a wait says what it waits for, and a refusal names who is in the way."""
from __future__ import annotations

import contextlib
import io
import json
import plistlib
import socket
import threading
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ops  # noqa: E402
import store_copy as sc  # noqa: E402
import updater  # noqa: E402
from test_store_copy import Install, TestHooks  # noqa: E402


def write_plist(install: Install, **env) -> None:
    values = {"DATA_DIR": install.roots["data"], "BLOB_DIR": install.roots["blob"], "GRAPH_DATA_DIR": install.roots["graph"], **env}
    install.plist.write_bytes(plistlib.dumps({"Label": "com.example.kwiz-test", "EnvironmentVariables": values}))


class ThePort(unittest.TestCase):
    def test_the_plist_wins_over_what_setup_recorded_and_the_rest_falls_back(self):
        install = Install(self)                                                    # setup recorded 8905
        self.assertEqual(sc.agent_port(install.plist, 8905), (8905, "plist"))
        write_plist(install, PORT="8911")
        self.assertEqual(sc.agent_port(install.plist, 8905), (8911, "plist"))      # PORT changed after setup
        write_plist(install)
        self.assertEqual(sc.agent_port(install.plist, 8905), (8100, "default"))    # the server's own default
        for bad in ("abc", "0", "70000", ""):
            write_plist(install, PORT=bad)
            self.assertEqual(sc.agent_port(install.plist, 8905), (8905, "setup"), bad)
        self.assertEqual(sc.agent_port(install.base / "nothing.plist", 8906), (8906, "setup"))
        self.assertEqual(sc.agent_port(None, None), (8100, "default"))

    def test_ops_reads_the_same_port_from_the_agents_plist_and_keeps_a_protected_server_url(self):
        install = Install(self)
        (install.state / "agent.json").write_text(json.dumps({"plist": str(install.plist)}))
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": "", "server_url": "http://127.0.0.1:8905"}))
        write_plist(install, PORT="8911")
        engine = ops.Ops(install.state)
        self.assertEqual((engine.port(), engine.server_url()), (8911, "http://127.0.0.1:8911"))   # ops.json still holds the old one
        write_plist(install)
        self.assertEqual(engine.port(), 8100)
        write_plist(install, PORT="x")
        self.assertEqual(engine.port(), 8905)                                      # setup.json's
        engine.kind = "protected"
        self.assertEqual(engine.server_url(), "http://127.0.0.1:8905")             # a protected install keeps its own


class Refusals(unittest.TestCase):
    def hooks(self, install, **parts):
        hooks = TestHooks(install.state, install.clone, 8911, None)
        for name, value in parts.items():
            setattr(hooks, name, value)
        return hooks

    def test_the_agent_still_loaded_is_the_app_and_a_port_that_answers_is_another_program(self):
        install = Install(self)
        roots = install.ctx().roots
        loaded = self.hooks(install, agent_unloaded=lambda: False, port_closed=lambda: False)
        with self.assertRaises(sc.Refusal) as caught:
            sc.prove_stopped(roots, loaded, wait=0.2)
        self.assertEqual((caught.exception.reason, caught.exception.detail), ("store_in_use", "The app itself"))
        other = self.hooks(install, port_closed=lambda: False)
        with self.assertRaises(sc.Refusal) as caught:
            sc.prove_stopped(roots, other, wait=0.2)
        error = caught.exception
        self.assertEqual((error.reason, error.port), ("port_in_use", 8911))
        text = sc.sentence(error.reason, error.detail, error.port)
        self.assertIn("Another program answers on port 8911", text)
        self.assertNotIn("The app itself", text)

    def test_a_backup_names_the_port_in_the_line_and_in_the_log(self):
        install = Install(self)
        install.hooks = self.hooks(install, port_closed=lambda: False)
        original = sc.prove_stopped
        with mock.patch.object(sc, "prove_stopped", lambda roots, hooks, wait=60: original(roots, hooks, wait=0.2)):
            code, lines = install.backup()
        self.assertEqual(code, 1)
        self.assertTrue(any("port 8911" in line and "port_in_use" in line for line in lines), lines)
        failed = [facts for _, block, facts in install.events if block == "COPY_FAILED"]
        self.assertEqual((failed[0]["reason"], failed[0]["port"]), ("port_in_use", 8911))

    def test_after_the_start_the_check_tells_another_program_from_the_app(self):
        install = Install(self)
        roots = install.ctx().roots
        for closed, serves, expected in ((True, False, "server_not_answering"),      # nothing answered
                                         (False, False, "port_in_use"),              # something answers and holds no history of these folders
                                         (False, True, "server_not_answering")):     # the app itself answers with an error
            hooks = self.hooks(install, answers=False, port_closed=lambda c=closed: c, serves=lambda r, wait=0, s=serves: s)
            self.assertEqual(sc.check_store(install.ctx(), hooks, roots, None), (False, expected))
        again = self.hooks(install, serves=lambda r, wait=0: False)
        self.assertEqual(sc.check_store(install.ctx(), again, roots, None), (False, "app_on_another_store"))
        for detail, words in (("server_not_answering", "did not answer on port 8911 within 10 minutes"), ("port_in_use", "Another program answers on port 8911")):
            self.assertIn(words, sc.sentence("restore_check_failed", detail, 8911))
        self.assertIn("on port 8911", sc.sentence("clients_unknown", None, 8911))
        self.assertIn("load the agent again", sc.sentence("clients_unknown", None, 8911))
        self.assertNotIn("{", sc.sentence("clients_unknown"))

    def test_a_failed_restore_check_carries_the_port_into_its_line_and_its_log(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        copy_id = sc.list_copies(install.backups)[0]["id"]
        started = [False]
        install.platform.on_start = lambda: started.__setitem__(0, True)           # another program takes the port once the app starts
        install.hooks = self.hooks(install, answers=False, port_closed=lambda: not started[0], serves=lambda r, wait=0: False)
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None)
        self.assertEqual(code, 1)
        self.assertTrue(any("Another program answers on port 8911" in line for line in lines), lines)
        failed = [facts for _, block, facts in install.events if block == "RESTORE_FAILED"][-1]
        self.assertEqual((failed["reason"], failed["detail"], failed["port"]), ("restore_check_failed", "port_in_use", 8911))
        self.assertEqual(install.ctx().pointer["generation"], 1)                    # the former store is in use again


class Waiting(unittest.TestCase):
    def test_a_wait_begins_with_a_line_and_goes_on_every_thirty_seconds_and_ends_in_the_log(self):
        clock, lines, events = [0.0], [], []
        waits = sc.Waits(lines.append, lambda importance, block, **facts: events.append((block, facts)), 8911, clock=lambda: clock[0])
        with waits.wait("the app to answer after its start", 600, port=True) as note:
            self.assertIn("on port 8911", lines[0])
            self.assertIn("at most 10 min", lines[0])
            for _ in range(100):               # a loop that ticks every second for 100 s
                clock[0] += 1
                note.tick()
        self.assertEqual(len(lines), 1 + 3)    # at 30, 60 and 90 s
        self.assertTrue(all("still waiting" in line for line in lines[1:]))
        self.assertEqual([block for block, _ in events], ["WAIT_STARTED", "WAIT_ENDED"])
        self.assertEqual((events[0][1]["port"], events[0][1]["limit_s"]), (8911, 600))
        self.assertEqual((events[1][1]["waited_s"], events[1][1]["outcome"]), (100, "ok"))

    def test_a_stop_that_is_slow_says_what_it_waits_for_and_a_quick_one_says_nothing(self):
        install = Install(self)
        lines, events = [], []
        install.hooks = TestHooks(install.state, install.clone, 8911, None)
        install.hooks.waits = sc.Waits(lines.append, lambda i, b, **f: events.append((b, f)), 8911)
        sc.prove_stopped(install.ctx().roots, install.hooks, wait=1)
        self.assertEqual(lines, [])
        answers = iter([False, True])
        install.hooks.port_closed = lambda: next(answers)
        sc.prove_stopped(install.ctx().roots, install.hooks, wait=5)
        self.assertEqual(len(lines), 1)
        self.assertIn("the app to close", lines[0])
        self.assertEqual([facts["outcome"] for block, facts in events if block == "WAIT_ENDED"], ["ok"])

    def test_a_restore_says_that_it_checks_and_that_it_writes_before_it_does(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        copy_id = sc.list_copies(install.backups)[0]["id"]
        seen = []
        talk = sc.Talk(seen.append)
        code, lines = sc.run_restore(install.ctx(), install.platform, install.hooks, install.emit, copy_id, None, None, talk=talk)
        self.assertEqual(code, 0, lines)
        self.assertLess(next(i for i, l in enumerate(seen) if l.startswith("checking the copy")), next(i for i, l in enumerate(seen) if l.startswith("writing the files")))

    def test_the_wait_for_tabs_names_what_it_waits_for_and_the_port(self):
        config = updater.Config(clone=Path("."), state=Path("."), client_poll_seconds=0.0)
        counts = iter([updater.StepFailed("clients_unknown"), 2, 0])

        class Platform:
            def client_count(self):
                value = next(counts)
                if isinstance(value, Exception):
                    raise value
                return value

            def notify(self, *args):
                pass

        lines = []
        with mock.patch.object(updater, "_ordinary", lambda c: True), mock.patch.object(updater.time, "sleep", lambda s: None):
            updater.wait_for_clients(config, Platform(), "-", sc.Waits(lines.append, None, 8911))
        self.assertEqual(len(lines), 2)
        self.assertIn("say how many browser tabs are open on port 8911", lines[0])
        self.assertIn("every browser tab of the app to be closed on port 8911", lines[1])

    def test_an_open_tab_is_notified_at_once_when_the_number_changes_and_every_thirty_seconds(self):
        config = updater.Config(clone=Path("."), state=Path("."))                  # the real poll, once a second
        for name, modules in (("the store's file beside it", {}), ("without that file", {"store_copy": None})):
            now, notes = [0.0], []

            class Platform:
                def client_count(self):
                    return 1 if now[0] < 65 else 2 if now[0] < 70 else 0

                def notify(self, _title, text):
                    notes.append((now[0], text.rsplit(" ", 1)[1]))

            with self.subTest(name), mock.patch.dict(sys.modules, modules), mock.patch.object(updater.time, "monotonic", lambda: now[0]), \
                    mock.patch.object(updater.time, "sleep", lambda s: now.__setitem__(0, now[0] + s)):
                updater.wait_for_clients(config, Platform(), "-")
                self.assertEqual(notes, [(0, "1"), (30, "1"), (60, "1"), (65, "2")])
                self.assertEqual(now[0], 70)                                       # the wait itself still looks every second


class Corrections(unittest.TestCase):
    """The review's corrections to part 1."""

    def truncated(self, install):
        install.plist.write_bytes(plistlib.dumps({"Label": "com.example.kwiz-test", "EnvironmentVariables": {"PORT": "8911"}})[:120])

    def test_a_truncated_plist_is_an_unreadable_plist_everywhere(self):
        install = Install(self)
        (install.state / "agent.json").write_text(json.dumps({"plist": str(install.plist)}))
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
        self.truncated(install)
        self.assertEqual(sc.agent_port(install.plist, 8905), (8905, "setup"))
        self.assertEqual(ops.Ops(install.state).port(), 8905)
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        self.assertEqual(sc.reason_of(ValueError("plist_unreadable")), ("launch_label_unknown", None))
        with self.assertRaises(updater.StepFailed):
            updater.MacPlatform(config)._label()
        self.assertFalse(updater._protected(config))

    def test_a_readable_plist_without_variables_means_8100_in_both_places(self):
        install = Install(self)
        (install.state / "agent.json").write_text(json.dumps({"plist": str(install.plist)}))
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
        install.plist.write_bytes(plistlib.dumps({"Label": "com.example.kwiz-test"}))
        self.assertEqual((sc.agent_port(install.plist, 8905)[0], ops.Ops(install.state).port()), (8100, 8100))

    def listener(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(5)
        self.addCleanup(server.close)

        def serve():
            while True:
                try:
                    client, _ = server.accept()
                except OSError:
                    return
                client.sendall(b"this is not http\r\n\r\n")
                client.close()
        threading.Thread(target=serve, daemon=True).start()
        return server.getsockname()[1]

    def test_a_program_that_does_not_speak_http_is_a_failed_answer_not_a_crash(self):
        install = Install(self)
        port = self.listener()
        self.assertFalse(sc.Hooks(install.state, install.clone, port, None).server_answers(2))
        (install.state / "agent.json").write_text(json.dumps({"plist": str(install.plist)}))
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
        write_plist(install, PORT=str(port))
        engine = ops.Ops(install.state)
        engine.processes = lambda: 3
        with self.assertRaises(SystemExit) as caught:
            engine.clients()
        self.assertEqual(caught.exception.code, "clients_unknown")

    def test_a_port_taken_while_the_copy_is_written_is_told_as_it_is(self):
        install = Install(self)
        refusal = sc.Refusal("port_in_use", "8911", 1, port=8911)
        def prove(roots, hooks, wait=60):
            raise refusal                                             # the look after the copy: capture calls it once
        with mock.patch.object(sc, "prove_stopped", prove):
            with self.assertRaises(sc.Refusal) as caught:
                sc.capture(install.ctx(), install.hooks)
        self.assertEqual((caught.exception.reason, caught.exception.port), ("port_in_use", 8911))   # not store_changed

    def test_a_check_that_ended_because_the_launcher_gave_up_does_not_say_ten_minutes(self):
        self.assertIn("within 10 minutes", sc.sentence("restore_check_failed", "server_not_answering", 8911))
        early = sc.sentence("restore_check_failed", "server_not_answering", 8911, early=True)
        self.assertNotIn("10 minutes", early)
        self.assertIn("gave up", early)
        install = Install(self)
        (install.state / "status.json").write_text(json.dumps({"stopped": True}))
        hooks = sc.Hooks(install.state, install.clone, self.listener(), None)
        self.assertFalse(hooks.server_answers(5))
        self.assertTrue(hooks.stopped_early)

    def test_an_update_names_the_port_in_clients_unknown(self):
        install = Install(self)
        write_plist(install, PORT="8911")
        config = updater.Config(clone=install.clone, state=install.state, plist=install.plist)
        self.assertEqual(updater.update_port(config), 8911)
        self.assertIn("on port 8911", updater.plain("clients_unknown", None, 8911))

    def test_a_store_command_uses_the_plists_port_not_the_recorded_one(self):
        install = Install(self)                                   # setup recorded 8905
        write_plist(install, PORT="8911")
        seen = []
        platform = mock.Mock()
        platform._agent.return_value = None
        with mock.patch.object(updater, "MacPlatform", lambda config: platform), \
                mock.patch.object(sc, "run_backup", lambda ctx, platform, hooks, emit, talk=None: (seen.append(hooks.port), (0, []))[1]), \
                contextlib.redirect_stdout(io.StringIO()):
            code = updater.main(["store", "backup", "--clone", str(install.clone), "--state", str(install.state), "--plist", str(install.plist), "--no-reload"])
        self.assertEqual((code, seen), (0, [8911]))
        self.assertEqual(json.loads((install.state / "setup.json").read_text())["port"], 8905)   # the file keeps its form and its port

    def test_the_updates_copy_proves_the_stop_on_the_plists_port(self):
        install = Install(self)
        (install.state / "agent.json").write_text(json.dumps({"plist": str(install.plist)}))
        (install.state / "ops.json").write_text(json.dumps({"clone": str(install.clone), "profile": ""}))
        write_plist(install, PORT="8911")
        seen = []
        with mock.patch.object(sc, "prove_stopped", lambda roots, hooks, wait=60: seen.append(hooks.port) or (_ for _ in ()).throw(sc.Refusal("stop_not_proved"))):
            with self.assertRaises(SystemExit):
                ops.Ops(install.state).snapshot()
        self.assertEqual(seen, [8911])


class Refusing(unittest.TestCase):
    """The last round: a plist that cannot be read ends a command in a sentence, and Update's refusal names the port."""

    def main(self, install, *words, platform=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = updater.main([*words, "--clone", str(install.clone), "--state", str(install.state), "--plist", str(install.plist), "--no-reload"])
        return code, out.getvalue()

    def test_update_names_the_port_when_the_tabs_could_not_be_counted(self):
        install = Install(self)
        write_plist(install, PORT="8911")
        package = install.base / "package"
        package.mkdir()
        (package / "file").write_text("x")
        journal = mock.Mock(data={"history": [["checking", "rolled_back", "clients_unknown"]]})
        with mock.patch.object(updater, "run_update", lambda *a, **k: "rolled_back"), mock.patch.object(updater.Journal, "open", lambda c: journal), \
                mock.patch.object(updater, "next_step", lambda c: None), mock.patch.object(updater, "incomplete", lambda c: False), \
                mock.patch.object(updater, "status", lambda c: {}), mock.patch.object(updater, "MacPlatform", lambda c: mock.Mock()):
            code, text = self.main(install, "update", "--package", str(package))
        self.assertEqual(code, 1)
        self.assertIn("on port 8911", text)

    def test_every_store_command_refuses_a_plist_that_cannot_be_read_before_it_does_anything(self):
        install = Install(self)
        self.assertEqual(install.backup()[0], 0)
        copy_id = sc.list_copies(install.backups)[0]["id"]
        install.plist.write_bytes(plistlib.dumps({"Label": "com.example.kwiz-test", "EnvironmentVariables": {"PORT": "8911"}})[:120])
        before = {name: (install.state / name).read_bytes() for name in ("setup.json", "generation.json")}
        roots = {role: sorted(str(p) for p in Path(root).rglob("*")) for role, root in install.roots.items()}
        copies = sc.list_copies(install.backups)
        for words in (("store", "backup"), ("store", "restore", copy_id), ("store", "back"), ("store", "new-store")):
            code, text = self.main(install, *words)
            self.assertEqual(code, 2, words)
            self.assertIn("LaunchAgent file cannot be read", text)
            self.assertIn("launch_label_unknown", text)
            self.assertNotIn("Traceback", text)
        self.assertEqual({name: (install.state / name).read_bytes() for name in before}, before)
        self.assertEqual({role: sorted(str(p) for p in Path(root).rglob("*")) for role, root in install.roots.items()}, roots)
        self.assertEqual(sc.list_copies(install.backups), copies)
        self.assertFalse((install.state / "update-incomplete").exists())

    def test_setup_and_update_end_in_a_sentence_on_a_plist_that_cannot_be_read(self):
        install = Install(self)
        install.plist.write_bytes(plistlib.dumps({"Label": "com.example.kwiz-test", "EnvironmentVariables": {"PORT": "8911"}})[:120])
        code, text = self.main(install, "setup", "--backups", str(install.backups))
        self.assertEqual(code, 1)
        self.assertIn("launch_label_unknown", text)
        self.assertNotIn("Traceback", text)
        self.assertIn("names no Label", sc.sentence("launch_label_unknown"))


if __name__ == "__main__":
    unittest.main()
