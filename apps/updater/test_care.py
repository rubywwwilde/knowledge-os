"""The daily copy (SPEC-357, Part 1). launchctl, osascript, diskutil, codesign, the clock, the app and the home folder are stand-ins."""

import argparse
import errno
import fcntl
import io
import json
import logging
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout, suppress
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import care
import discovery
import store_copy
import updater
from test_store_copy import Install, tree_digest

HOUR = 3600
NOW = 1_780_000_000.0       # any moment
INSTALL = "0123456789abcdef0123456789abcdef"
DISK = 'Архив "новый" \\ 1'
UUID, OTHER = "E861EC5C-4FD9-3DEE-9026-7177A9364D88", "71432869-F82B-45CF-B0AD-9AC1FD076534"
AT_WORK, VOLUMES, TOUCH, PAUSE = care.at_work, care._volumes, care.touch, time.sleep       # the real ones: `Case` has stand-ins for them


class Killed(BaseException):
    pass


def volume(uuid, mount):
    return {"uuid": uuid, "mount": mount, "format": "apfs", "writable": True, "encrypted": False, "roles": [], "disks": {"disk4"}, "physical": True}


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "дом"
        self.state, self.data = self.home / "state", self.home / "data"
        for path in (self.state / "commands", self.data, self.home / "Library/LaunchAgents"):
            path.mkdir(parents=True)
        self.plist = self.home / "Library/LaunchAgents/kw.test.plist"
        self.plist.write_bytes(plistlib.dumps({"Label": "kw.test", "ProgramArguments": ["node", "main.ts"], "EnvironmentVariables": {"PORT": "8177"}}))
        self.config = updater.Config(clone=self.home / "clone", state=self.state, plist=self.plist)
        self.write("generation.json", {"generation": 1, "kind": "ordinary", "install": INSTALL, "previous": None,
                                       "roots": {role: str(self.data / role) for role in ("data", "blob", "graph")}})
        self.write("setup.json", {"install": INSTALL, "backups": str(self.home / "own copies"), "plist": str(self.plist), "port": 8177,
                                  "commands": str(self.state / "commands")})
        shutil.copy(updater.__file__, self.state / "commands")
        self.folder = Path("/Volumes") / DISK / care.TOP / ("копии-" + INSTALL[:8])
        self.ran, self.said, self.answers = [], [], {}
        self.probes, self.work, self.ended = [{"cause": None, "free": 10 ** 12}], {"clients": 0, "graph": False}, []
        self.agent, self.passed, self.takes = "pid = 7\n", 0, 240       # seconds: since this look began, and what a copy takes
        self.volumes = {"disk5s1": volume(UUID, "/Volumes/" + DISK)}
        log = self.home / "updater.log"
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.home), "KWIZ_UPDATER_LOG": str(log)}),
                      mock.patch.object(care, "run", self.run_program), mock.patch.object(care, "probe", self.probe),
                      mock.patch.object(care, "_volumes", lambda: self.volumes),
                      mock.patch.object(care, "at_work", lambda config, roots, wait=0: self.work), mock.patch.object(care, "command", self.command),
                      mock.patch.object(updater, "MacPlatform", lambda config: self), mock.patch.object(care.time, "sleep", lambda seconds: None),
                      mock.patch.object(care.time, "time", lambda: NOW + self.passed)):
            patch.start()
            self.addCleanup(patch.stop)
        updater.configure_log()
        self.addCleanup(lambda: [handler.close() for handler in updater.logger.handlers] and setattr(updater.logger, "handlers", [logging.NullHandler()]))
        self.log = log

    # the stand-ins
    def _label(self):
        return "kw.test"

    def _agent(self):
        return self.agent

    def bootstrap(self):
        self.agent = "pid = 8\n"
        return True

    def run_program(self, command, limit=0):
        command = [str(part) for part in command]
        self.ran.append(command)
        code, out = next((answer for words, answer in self.answers.items() if words in " ".join(command)), (0, b""))
        return subprocess.CompletedProcess(command, code, out, b"")

    def probe(self, folder, make=False):
        self.probed = (str(folder), make)
        return self.probes.pop(0) if len(self.probes) > 1 else self.probes[0]

    def command(self, config, *words, program=None, builds=False):
        """`store backup`, `setup`, `update` and `recover` as the updater ends them; a copy that begins has closed the app."""
        self.said.append([str(word) for word in (*words, *([program] if program else []))])
        if words[0] == "update":
            return self.updates(program.parent, builds)
        if words[0] == "recover":
            self.agent = None
            return self.recovers()
        if words[0] == "setup":
            self.write("setup.json", {**self.read("setup.json"), "backups": str(words[2])})
            return 0, None, False
        code, reason, stuck = self.ended.pop(0) if self.ended else (0, None, False)
        if code != 2:
            self.agent = None
            self.passed += self.takes
        if code in (0, 3):
            self.copied(self.clock + self.passed, missing=1 if code == 3 else 0)
        return code, reason, stuck

    def write(self, name, value):
        (self.state / name).write_text(json.dumps(value))

    def read(self, name):
        return json.loads((self.state / name).read_text())

    def copied(self, moment, missing=0):
        self.write("last-copy.json", {"format": 1, "id": "copy-" + care.stamp(moment), "finished": care.stamp(moment), "complete": not missing,
                                      "originals_missing": missing, "originals_damaged": 0, "bytes": 10 ** 9})

    def disk(self, name=DISK, uuid=UUID):
        """A choice as the window writes it."""
        return {"uuid": uuid, "name": name, "folder": str(Path("/Volumes") / name / self.folder.relative_to(f"/Volumes/{DISK}")), "format": "apfs",
                "encrypted": False, "free": 10 ** 12}

    def ask(self, hours, disk=None):
        self.write("care-request.json", {"id": "a", "at": care.stamp(NOW + hours * HOUR), **({"disk": disk} if disk else {})})

    def chosen(self, ready=True, **more):
        self.write("care-own.json", {"disk": {**self.disk(), "at": care.stamp(NOW), "ready": ready}, **more})
        if ready:
            self.write("setup.json", {**self.read("setup.json"), "backups": str(self.folder)})

    def look(self, hours):
        self.clock, self.passed = NOW + hours * HOUR, 0
        return care.look(self.config, self.clock)

    def says(self, hours=0):
        return " ".join(care.words(self.config, self.clock + self.passed + hours * HOUR))

    def notices(self):
        return [command[-1] for command in self.ran if "display notification" in " ".join(command)]

    def copies(self):
        return sum(words[:2] == ["store", "backup"] for words in self.said)


class Look(Case):
    def test_a_file_of_access_keys_is_named_with_the_way_to_delete_it(self):
        self.clock, self.passed = NOW, 0
        self.assertNotIn("ключей доступа", self.says())
        (self.state / "access.json").write_text("{}")
        said = self.says()
        self.assertIn("http://127.0.0.1:8177", said)
        self.assertIn(str(self.state / "access.json"), said)
        self.assertIn("«Models»", said)            # the page's own name: the program speaks English
        self.assertNotIn("включены", said)         # after a way back to 1.0.4 that would be false

    def test_when_a_copy_is_made(self):
        """AC-2: 19, 21, 35, 37 and 49 hours, with an open page, with a graph and with neither."""
        for work, made in (({"clients": 0, "graph": False}, [False, True, True, True, True]),
                           ({"clients": 2, "graph": False}, [False, False, False, True, True]),
                           ({"clients": 0, "graph": True}, [False] * 5)):
            for hours, copy in zip((19, 21, 35, 37, 49), made):
                with self.subTest(work=work, hours=hours):
                    self.chosen()
                    self.copied(NOW)
                    (self.state / "care.json").unlink(missing_ok=True)
                    self.said, self.ran, self.work = [], [], work
                    after = self.look(hours)
                    self.assertEqual(self.copies(), int(copy))
                    held = None if copy or hours < 20 else "graph_running" if work["graph"] else "tab_open"
                    self.assertEqual(after["cause"], held)
                    self.assertEqual(self.read("care.json"), after)
                    self.assertEqual(set(after), {"format", "lookedAt", "closedAt", "cause", "causeSince", "kit"})
                    self.assertIsNotNone(self.agent)
                    self.assertEqual(len(self.notices()), int(not copy and hours == 49))     # a copy that was made is no news
        self.assertNotIn("Архив", self.log.read_text())

    def test_nothing_is_copied_before_a_disk_is_chosen(self):
        self.assertEqual(self.look(100), {})        # the agent may be there for the updates alone. Nothing is said, and nothing stays by which the
        self.assertEqual([self.notices(), self.said, *self.state.glob("care*.json"), *self.state.glob(care.LOCK)], [[], []])        # server knows a schedule
        self.write("care.json", {"format": 1, "lookedAt": care.stamp(NOW), "cause": None})
        after = self.look(100)
        self.assertEqual((after["cause"], after["reason"]), ("copy_failed", "disk_not_chosen"))       # also when care-own.json was lost
        self.assertEqual((self.said, hasattr(self, "probed")), ([], False))
        self.assertEqual(self.notices(), ["Копии этой библиотеки ещё нет: " + care.REASONS["disk_not_chosen"]])     # there is a schedule, so this is news

    def test_the_schedule_closes_the_app_once_a_day_also_when_the_copy_fails(self):
        self.chosen()
        self.copied(NOW)
        self.ended = [(1, "copy_mismatch", False)] * 9
        for hours in range(20, 45):
            after = self.look(hours)
            self.assertEqual((after["cause"], after["reason"], after["closedAt"][:13]),
                             ("copy_failed", "copy_mismatch", care.stamp(NOW + (20 if hours < 40 else 40) * HOUR)[:13]))
            self.assertIsNotNone(self.agent)        # the app runs again
        self.assertEqual(self.copies(), 2)
        self.assertEqual(after["causeSince"][:13], care.stamp(NOW + 20 * HOUR)[:13])

    def test_a_lost_original_gives_one_copy_a_day_and_is_named(self):
        self.chosen()
        self.copied(NOW)
        self.ended = [(3, None, False)] * 9
        with mock.patch.object(care, "touch", return_value={"lost": ["отчёт.pdf"]}):
            for hours in range(1, 73):
                self.assertIsNone(self.look(hours)["cause"])
        self.assertEqual(self.copies(), 3)
        self.assertEqual(care.words(self.config, self.clock)[-1],
                         "В последней копии нет целых оригиналов 1 файла: «отчёт.pdf». Их текст и история есть.")

    def test_a_bad_disk_leaves_the_app_running(self):
        self.chosen()
        self.copied(NOW)
        for cause in ("disk_away", "disk_refused", "disk_rights", "disk_readonly", "no_room", "disk_silent"):
            self.probes = [{"cause": cause}]
            self.assertEqual(self.look(30)["cause"], cause)
        self.probes, self.work = [{"cause": None}], None
        self.assertEqual(self.look(30)["cause"], "app_not_running")
        self.assertEqual((self.said, self.read("care.json")["closedAt"]), ([], None))

    def test_a_disk_that_goes_during_the_copy(self):
        self.chosen()
        self.copied(NOW)
        self.probes, self.ended = [{"cause": None}, {"cause": "disk_away"}], [(1, "io_error", False), (None, None, True)]
        self.assertEqual(self.look(21)["cause"], "disk_away")
        self.assertIsNotNone(self.agent)
        self.probes = [{"cause": None}]
        self.assertEqual(self.look(42)["cause"], "disk_silent")     # it hung, and was ended
        self.assertEqual(self.look(43)["reason"], "copy_stuck")
        self.assertIsNotNone(self.agent)

    def test_refused_before_closing_does_not_count_as_closed(self):
        self.chosen()
        self.copied(NOW)
        self.ended = [(2, "insufficient_space", False), (2, "busy", False)]
        for hours, cause, reason in ((21, "no_room", "insufficient_space"), (22, "copy_failed", "busy")):
            after = self.look(hours)
            self.assertEqual((after["cause"], after["reason"], after["closedAt"]), (cause, reason, None))
        self.assertNotIn("reason", self.look(23))
        self.assertEqual(self.copies(), 3)

    def test_the_reason_in_care_json_is_a_code_and_nothing_else(self):
        self.chosen()
        self.copied(NOW)
        for given in ("/Volumes/Архив/x", "copy_mismatch\n", "OSError: x", None):
            self.probes = [{"cause": "copy_failed", "reason": given}]
            self.assertEqual(self.look(30)["reason"], "unexpected")
        self.probes = [{"cause": "copy_failed", "reason": "backup_folder_missing"}]
        self.assertEqual(self.look(30)["reason"], "backup_folder_missing")
        self.assertEqual(self.read("care.json")["reason"], "backup_folder_missing")

    def test_a_busy_updater_and_a_second_look_end_quietly(self):
        self.chosen()
        self.copied(NOW)
        with care.alone(self.state):
            self.assertEqual(self.look(30), {})
        lock = updater.UpdaterLock(self.state)
        self.assertTrue(lock.acquire("update"))
        self.assertIsNone(self.look(1)["cause"])
        after = self.look(30)
        self.assertEqual((after["cause"], after["reason"]), ("copy_failed", "busy"))
        lock.release()
        self.probes = [{"cause": "disk_away"}]
        self.look(31)
        self.assertTrue(lock.acquire("update"))
        self.assertEqual(self.look(32)["reason"], "busy")           # nobody knows whether the disk is still away
        lock.release()
        self.assertEqual(self.said, [])

    def test_the_reason_of_a_failed_copy_outlives_what_came_between(self):
        self.chosen()
        self.copied(NOW)
        self.ended = [(1, "store_in_use", False)]
        self.look(21)
        (self.state / updater.MARKER).write_text("an update")
        self.assertEqual(self.look(22)["reason"], "update_incomplete")
        (self.state / updater.MARKER).unlink()
        self.assertEqual(self.look(23)["reason"], "store_in_use")

    def test_an_update_that_was_cut_holds_the_copies_up(self):
        self.chosen()
        self.copied(NOW)
        (self.state / updater.MARKER).write_text("an update")
        self.assertIsNone(self.look(1)["cause"])
        after = self.look(60)
        self.assertEqual((after["cause"], after["reason"], self.said), ("copy_failed", "update_incomplete", []))
        self.assertRegex(care.words(self.config, self.clock)[0], r"^Последней копии этой библиотеки 2 дня: обновление или восстановление Knowledge OS не закончено")
        (self.state / updater.MARKER).unlink()
        self.assertIsNone(self.look(61)["cause"])
        self.assertEqual(self.copies(), 1)

    def cut_update(self, *states, reason="ok"):
        """An update that was cut, with its copy on the chosen disk. `self.recovers`: how its own updater ends the recovery."""
        for role in ("data", "blob", "graph"):
            (self.data / role).mkdir(exist_ok=True)
            (self.data / role / store_copy.STORE_FILE).write_text(json.dumps(store_copy.store_file_content(INSTALL, role)))
        journal = updater.Journal(self.config, "u1")
        for name in ("quiescing", "snapshot", *states):
            journal.move(name, reason if name == states[-1] else "ok")
        (journal.path.parent / "updater.py").touch()
        care._answered().parent.mkdir(parents=True, exist_ok=True)
        care._answered().touch()

        def recovers():
            (self.state / updater.MARKER).unlink()
            self.agent = "pid = 9\n"
            return 0, None, False
        self.recovers = recovers
        return str(journal.path.parent / "updater.py")

    def test_an_update_that_needs_its_copy_is_taken_back_by_the_look(self):
        self.chosen()
        self.copied(NOW)
        program = self.cut_update("installing", "starting")
        after = self.look(30)                                   # a copy is due too, but not in this look
        self.assertEqual((self.said, after["cause"], self.agent), ([["recover", program]], None, "pid = 9\n"))
        self.assertEqual(self.look(31)["cause"], None)
        self.assertEqual((self.copies(), len(self.said)), (1, 2))

    def test_the_way_back_follows_the_disk_to_the_place_it_has_now(self):
        self.chosen()
        self.copied(NOW)
        self.cut_update("installing", "starting")
        self.volumes = {"disk5s1": volume(UUID, "/Volumes/" + DISK + " 1")}
        self.look(1)
        self.assertEqual((self.read("setup.json")["backups"], len(self.said)), (str(Path("/Volumes") / (DISK + " 1") / Path(*self.folder.parts[3:])), 1))

    def test_a_recovery_is_left_alone_where_it_cannot_go_well_or_is_for_a_person(self):
        self.chosen()
        self.copied(NOW)
        self.cut_update("installing", "starting", "checking")
        own, volumes, probes = self.read("care-own.json"), self.volumes, self.probes

        def away(): self.volumes = {}
        def denied(): self.probes = [{"cause": "disk_refused"}]
        def never_asked(): care._answered().unlink()
        def on_another_disk(): self.write("setup.json", {**self.read("setup.json"), "backups": "/Volumes/another/copies"})
        def not_chosen(): self.write("care-own.json", {})
        def failed(): self.cut_update("installing", "starting", "rolling_back", "rollback_failed", reason="restore_failed")
        def never_started(): self.cut_update("installing")
        for there in (away, denied, never_asked, on_another_disk, not_chosen, failed, never_started):
            with self.subTest(there.__name__):
                there()
                self.look(1)
                self.assertEqual(self.said, [])
                self.assertTrue((self.state / updater.MARKER).exists())
            self.volumes, self.probes = volumes, probes
            self.cut_update("installing", "starting", "checking")
            self.write("care-own.json", own)
            self.write("setup.json", {**self.read("setup.json"), "backups": str(self.folder)})
        lock = updater.UpdaterLock(self.state)                  # and beside another program at work on it
        self.assertTrue(lock.acquire("recover"))
        self.look(1)
        lock.release()
        self.assertEqual(self.said, [])
        self.look(1)
        self.assertEqual(len(self.said), 1)

    def test_a_recovery_that_failed_leaves_a_launcher_that_says_so(self):
        self.chosen()
        self.copied(NOW)
        self.cut_update("installing", "starting")

        def recovers():
            updater.Journal.open(self.config).move("rollback_failed", "restore_failed")
            return 0, None, False
        self.recovers = recovers
        self.look(1)
        self.assertEqual((len(self.said), self.agent), (1, "pid = 8\n"))
        self.look(2)
        self.assertEqual(len(self.said), 1)

    def test_a_look_that_was_cut_with_the_app_closed(self):
        self.chosen(closing=care.stamp(NOW + HOUR / 2))
        self.copied(NOW)
        self.agent = None
        self.look(1)
        self.assertIsNotNone(self.agent)

    def test_a_copy_now(self):
        """It skips the 20 hours and the page, not the graph, and counts for ten minutes."""
        self.chosen()
        self.copied(NOW)
        self.work = {"clients": 1, "graph": True}
        ask = lambda: self.write("care-request.json", {"id": "a", "at": care.stamp(NOW + HOUR)})   # noqa: E731
        ask()
        self.assertEqual(self.look(1)["cause"], "graph_running")
        self.assertEqual(self.read("care-own.json")["answer"], {"id": "a", "cause": "graph_running", "reason": None, "since": care.stamp(NOW + HOUR), "copied": False})
        self.work["graph"] = False
        ask()
        self.assertEqual(self.look(2)["cause"], "tab_open")         # an hour later the person may be at work in the page
        self.assertEqual(self.copies(), 0)
        ask()
        self.look(1)
        self.assertEqual((self.copies(), self.read("care-own.json")["answer"]["copied"]), (1, True))
        self.assertFalse((self.state / "care-request.json").exists())

    def test_a_chosen_disk(self):
        """The folders, `setup` and the first copy, once macOS has its answer; until then the disk stays chosen and the former folder in use."""
        self.copied(NOW)
        self.ask(0, {**self.disk(), "encrypted": True, "free": 5})
        with mock.patch.object(care, "ANSWER_WAIT_S", 0):
            self.probes = [{"cause": "disk_silent"}]
            self.assertEqual(self.look(0)["cause"], "disk_silent")
        self.assertEqual((self.said, self.probed), ([], (str(self.folder), True)))
        self.probes = [{"cause": None, "free": 7 * 10 ** 9}]
        self.look(1)
        self.assertEqual(self.said, [["setup", "--backups", str(self.folder), "--folder", str(self.state / "commands")], ["store", "backup", "--auto"]])
        self.assertTrue(self.read("care-own.json")["disk"]["ready"])
        self.assertIn("DISK_CHOSEN] update=- format=apfs encrypted=True free=5 folder=disk_silent", self.log.read_text())
        self.assertNotIn("Архив", self.log.read_text())

    def test_a_person_who_answers_macos_gets_his_copy_at_once(self):
        self.ask(0, self.disk())
        self.probes = [{"cause": "disk_silent"}, {"cause": "disk_silent"}, {"cause": None}]
        with mock.patch.object(care.time, "time", lambda: NOW + 60 * (3 - len(self.probes))):
            self.look(0)
        self.assertEqual(self.read("care.json")["closedAt"], care.stamp(NOW + 120))      # when the app was closed, not when the look began
        self.assertEqual(self.copies(), 1)
        self.assertIn("Копия сделана", self.ran[-1][-1])

    def test_a_look_that_is_killed_before_macos_has_its_answer(self):
        """A shutdown or a logout during the question. The person's choice is not lost with it."""
        self.ask(0, self.disk())
        with mock.patch.object(care, "probe", side_effect=Killed):
            self.assertRaises(Killed, self.look, 0)
        self.assertEqual((self.look(3)["cause"], self.copies()), (None, 1))
        self.assertEqual(self.read("care-own.json")["disk"]["folder"], str(self.folder))

    def test_a_copy_of_hours_is_no_news(self):
        """What it leaves is later than the moment the look began, and is not taken for a wrong clock or a schedule that stands still."""
        self.chosen()
        self.copied(NOW)
        self.takes = 4 * HOUR
        self.assertEqual((self.look(21)["lookedAt"], self.notices()), (care.stamp(NOW + 25 * HOUR), []))

    def test_a_disk_that_is_being_mounted(self):
        """Right after waking or login the disk may take some seconds. That is not a disk that is away."""
        self.chosen()
        self.copied(NOW)
        self.probes = [{"cause": "disk_away"}, {"cause": "disk_away"}, {"cause": None}]
        self.assertEqual((self.look(30)["cause"], self.copies()), (None, 1))

    def killed(self, hours, before=False):
        """A look that dies while its copy is at work, or has come to its end."""
        def command(config, *words):
            if words[0] == "setup" or not before:
                self.command(config, *words)
            if words[0] == "store":
                raise Killed
            return 0, None, False
        with mock.patch.object(care, "command", command):
            self.assertRaises(Killed, self.look, hours)

    def test_a_look_that_is_killed_with_the_app_closed(self):
        """The mark and the moment of the closing are on the disk before the app is closed."""
        self.chosen()
        self.copied(NOW)
        self.killed(21, before=True)
        self.assertEqual((self.read("care-own.json")["closing"], self.read("care.json")["closedAt"]), (care.stamp(NOW + 21 * HOUR),) * 2)
        during, there = [], self.volumes
        self.volumes = {}
        with mock.patch.object(care.time, "sleep", lambda seconds: during.append(self.says())):
            self.look(22)       # waits for the disk, and nothing is copied meanwhile
        self.assertTrue(during)
        self.assertNotIn("Копия делается", " ".join(during))
        self.volumes = there
        for hours in (23, 40):
            after = self.look(hours)
            self.assertEqual((after["cause"], after["reason"], self.copies()), ("copy_failed", "interrupted", 0))
        self.look(41)
        self.assertEqual(self.copies(), 1)

    def test_a_first_copy_that_outlived_its_look(self):
        self.ask(0, self.disk())
        self.killed(0)
        self.assertNotIn("сделается сама", self.says())        # also before the next look has seen it
        self.assertIsNone(self.look(1)["cause"])
        self.assertEqual((self.read("care-own.json")["disk"]["ready"], self.copies()), (True, 1))
        self.assertNotIn("прервалась", self.says())

    def test_a_copy_that_outlived_its_look_is_on_the_former_disk(self):
        """Another disk was chosen meanwhile: it has no copy yet, and nothing names it beside that one."""
        self.chosen()
        self.copied(NOW)
        self.killed(21)
        second = self.disk("Второй", OTHER)
        self.volumes["disk6s1"] = volume(OTHER, "/Volumes/Второй")
        self.ask(21.1, second)
        self.assertIn("Для копий выбран диск «Второй». Копия на него сделается сама", self.says())
        self.said = []
        self.assertIsNone(self.look(21.5)["cause"])
        self.assertEqual(([words[:2] for words in self.said], self.said[0][2]), ([["setup", "--backups"], ["store", "backup"]], second["folder"]))

    def test_a_last_copy_of_tomorrow_is_not_the_copy_just_made(self):
        """The clock of the Mac was put right."""
        self.chosen()
        self.copied(NOW + 24 * HOUR)
        self.work = {"clients": 0, "graph": True}
        self.ask(0)
        self.look(0)
        self.assertEqual((self.read("care-own.json")["answer"]["copied"], self.copies()), (False, 0))
        self.work = {"clients": 0, "graph": False}
        self.killed(1, before=True)
        self.assertEqual(self.look(2)["reason"], "interrupted")

    def test_the_settings_change_the_numbers(self):
        self.chosen()
        self.copied(NOW)
        self.write("ops.json", {"copy_after_hours": 5, "notice_after_days": 10})
        self.look(6)
        self.assertEqual(self.copies(), 1)
        self.probes = [{"cause": "disk_away"}]
        self.look(6 + 9 * 24)
        self.assertNotIn("Последней копии", care.words(self.config, self.clock)[0])


    def test_the_first_copy_to_a_new_disk_does_not_wait_for_the_day(self):
        """The daily copy closed the app three hours ago. The copy to another disk is the person's wish, and nothing has failed."""
        self.chosen()
        self.copied(NOW)
        self.look(21)
        self.ask(24, self.disk("Второй", OTHER))
        self.volumes["disk6s1"] = volume(OTHER, "/Volumes/Второй")
        self.work = {"clients": 0, "graph": True}
        self.assertEqual(self.look(24)["cause"], "graph_running")
        self.work = {"clients": 0, "graph": False}
        self.ended = [(1, "copy_mismatch", False)]
        self.assertEqual((self.look(25)["reason"], self.copies()), ("copy_mismatch", 2))
        for hours in (26, 44):          # it has failed: from here on the app is closed once in 20 hours
            self.assertEqual((self.look(hours)["reason"], self.copies()), ("copy_mismatch", 2))
        self.assertEqual((self.look(45)["cause"], self.copies()), (None, 3))

    def test_the_failure_of_another_disk_does_not_count_for_the_new_one(self):
        self.chosen()
        self.copied(NOW)
        self.ended = [(1, "copy_mismatch", False)]
        self.look(21)
        self.ask(22, self.disk("Второй", OTHER))
        self.volumes["disk6s1"] = volume(OTHER, "/Volumes/Второй")
        self.work = {"clients": 0, "graph": True}
        self.look(22)
        self.assertNotIn("failed", self.read("care-own.json"))
        self.work = {"clients": 0, "graph": False}
        self.assertEqual((self.look(23)["cause"], self.copies()), (None, 2))

    def test_a_graph_that_starts_during_the_setup(self):
        def command(config, *words):
            self.work = {"clients": 0, "graph": True}
            return self.command(config, *words)
        self.ask(0, self.disk())
        with mock.patch.object(care, "command", command):
            after = self.look(0)
        self.assertEqual((after["cause"], after["closedAt"], self.copies()), ("graph_running", None, 0))
        self.assertIn("cause=graph_running", self.log.read_text().splitlines()[-1])

    def test_what_begins_between_the_look_and_the_closing(self):
        """The updater looks once more right before it closes the app. A no is no failure, and the next look tries again."""
        for hours, disk, reason, cause in ((21, None, "graph_running", "graph_running"), (22, None, "tab_open", "tab_open"),
                                           (23, None, "app_not_running", "app_not_running"), (0, "a new one", "graph_running", "graph_running")):
            with self.subTest(reason=reason, disk=disk):
                for name in ("care-own.json", "care.json", "last-copy.json"):
                    (self.state / name).unlink(missing_ok=True)
                if disk:
                    self.ask(hours, self.disk())
                else:
                    self.chosen()
                    self.copied(NOW)
                self.probes, self.said, self.ended = [{"cause": None}, {"cause": "disk_silent"}], [], [(2, reason, False)]
                after = self.look(hours)
                self.assertEqual((after["cause"], after.get("reason"), after["closedAt"]), (cause, None, None))
                self.assertNotIn("failed", self.read("care-own.json"))
                self.assertEqual("wish" in self.read("care-own.json"), bool(disk))
                self.probes = [{"cause": None}]
                self.assertIsNone(self.look(hours + 1)["cause"])
                self.assertEqual(self.copies(), 2)

    def test_the_updater_is_told_what_the_look_has_counted_on(self):
        """A graph always holds a copy up, an open page not for good and not the person at the button."""
        for hours, asked, words in ((21, False, ["--auto"]), (37, False, ["--auto", "--over-pages"]), (1, True, ["--auto", "--over-pages"])):
            with self.subTest(hours=hours):
                (self.state / "care.json").unlink(missing_ok=True)
                self.said = []
                self.chosen()
                self.copied(NOW)
                if asked:
                    self.ask(hours)
                self.look(hours)
                self.assertEqual(self.said, [["store", "backup", *words]])

    def test_an_app_that_launchd_did_not_take_back(self):
        self.chosen()
        self.copied(NOW)
        with mock.patch.object(self, "bootstrap", return_value=False, create=True):
            self.assertIsNone(self.look(21)["cause"])
            for hours in (21, 22):
                self.assertIsNone(self.agent)
                self.assertIn("Knowledge OS после копии не запустилась.", self.says())
                self.look(22)       # launchd refuses again
        self.look(23)
        self.assertIsNotNone(self.agent)
        self.assertNotIn("не запустилась", self.says())

    def test_an_app_whose_copy_hangs_is_started_without_the_lock(self):
        self.agent = None
        lock = updater.UpdaterLock(self.state)
        self.assertTrue(lock.acquire("store"))
        self.addCleanup(lock.release)
        care.app_again(self.config)
        self.assertIsNone(self.agent)       # whoever holds the lock starts the app at its end
        lock.release()
        self.agent = "pid = 7\n"
        self.chosen()
        self.copied(NOW)
        self.ended = [(-15, None, True)]

        def command(config, *words):
            self.assertTrue(lock.acquire("store"))      # and the copy that hangs keeps it
            return self.command(config, *words)
        with mock.patch.object(care, "command", command):
            self.look(21)
        self.assertIsNotNone(self.agent)

    def test_a_launch_agent_that_cannot_be_read(self):
        self.chosen()
        self.copied(NOW)
        self.ended = [(2, "launch_label_unknown", False)]
        with mock.patch.object(self, "_agent", side_effect=updater.StepFailed("launch_label_unknown"), create=True):
            self.assertEqual(self.look(21)["reason"], "launch_label_unknown")
        self.assertIn("не читается файл, которым macOS запускает Knowledge OS", self.says())

    def test_a_wish_that_had_to_wait(self):
        """«Сделать копию сейчас» with a copy one hour old: what the window then promises comes true."""
        self.chosen()
        self.copied(NOW)
        for work, cause in (({"clients": 0, "graph": True}, "graph_running"), ({"clients": 1, "graph": False}, "tab_open")):
            self.work = work
            if cause == "graph_running":
                self.ask(1)
            self.assertEqual(self.look(1 if cause == "graph_running" else 2)["cause"], cause)
        self.work = {"clients": 0, "graph": False}
        self.assertEqual((self.look(3)["cause"], self.copies()), (None, 1))
        self.assertIn("Копия сделана", self.notices()[-1])
        self.look(4)
        self.assertEqual(self.copies(), 1)          # it is fulfilled

    def test_a_wish_ends_with_a_copy_that_failed_and_after_a_day(self):
        self.chosen()
        self.copied(NOW)
        self.ask(1)
        self.ended = [(1, "copy_mismatch", False)]
        for hours in range(1, 21):
            self.look(hours)
        self.assertEqual(self.copies(), 1)          # else the app would be closed every hour
        self.write("ops.json", {"copy_after_hours": 100})
        self.copied(NOW + 21 * HOUR)
        self.work = {"clients": 0, "graph": True}
        self.ask(22)
        self.look(22)
        self.work = {"clients": 0, "graph": False}
        self.assertEqual((self.look(47)["cause"], self.copies()), (None, 1))

    def test_a_wish_that_an_automatic_copy_has_met(self):
        self.chosen()
        self.copied(NOW + 21 * HOUR)
        self.ask(20.9)          # pressed while the schedule's copy was at work
        self.look(21.05)
        self.assertEqual((self.copies(), self.read("care-own.json")["answer"]["copied"]), (0, True))

    def test_a_wish_that_had_to_wait_and_another_command_has_met(self):
        self.chosen()
        self.copied(NOW)
        self.work = {"clients": 0, "graph": True}
        self.ask(1)
        self.look(1)
        self.copied(NOW + 2 * HOUR)
        self.work = {"clients": 0, "graph": False}
        self.assertEqual((self.look(3)["cause"], self.copies()), (None, 0))


    def test_whose_wish_a_look_has_taken(self):
        """`asked` stands while the look is at work and goes with its answer, however it ends."""
        during = []

        def command(config, *words):
            during.append((self.read("care-own.json").get("asked"), (self.state / care.REQUEST).exists()))
            return self.command(config, *words)
        with mock.patch.object(care, "command", command):
            for graph, copied in ((False, True), (True, False)):
                self.chosen()
                self.copied(NOW - HOUR)
                self.work["graph"] = graph
                self.ask(0)
                self.look(0)
                own = self.read("care-own.json")
                self.assertEqual((own["answer"]["id"], own["answer"]["copied"], "asked" in own), ("a", copied, False))
        self.assertEqual(during, [({"id": "a", "at": care.stamp(NOW)}, False)])

    def test_the_next_look_answers_for_one_that_was_killed(self):
        """While macOS waited for its answer: nothing was copied, or the next look makes the copy. Or during the copy, which came to its end."""
        for graph, copied in ((True, False), (False, True)):
            with self.subTest(graph=graph):
                self.ask(0, self.disk())
                with mock.patch.object(care, "probe", side_effect=Killed):
                    self.assertRaises(Killed, self.look, 0)
                self.assertEqual(self.read("care-own.json")["asked"], {"id": "a", "at": care.stamp(NOW)})
                self.work["graph"] = graph
                self.look(1)
                own = self.read("care-own.json")
                self.assertEqual((own["answer"]["id"], own["answer"]["cause"], own["answer"]["reason"], own["answer"]["copied"], "asked" in own),
                                 ("a", None if copied else "copy_failed", None if copied else "interrupted", copied, False))
        self.said = []
        self.ask(5)
        self.killed(5)
        lock = updater.UpdaterLock(self.state)
        self.assertTrue(lock.acquire("store"))          # the copy is a process of its own, and still at work
        self.look(6)
        self.assertEqual(self.read("care-own.json")["asked"]["at"], care.stamp(NOW + 5 * HOUR))
        lock.release()
        self.look(7)
        own = self.read("care-own.json")
        self.assertEqual((own["answer"]["copied"], "asked" in own, self.copies()), (True, False, 1))
        answer = own["answer"]
        self.look(8)
        self.assertEqual(self.read("care-own.json")["answer"], answer)

    def test_the_look_that_ended_a_request_answers_it_once(self):
        """What holds the next copy back now is in `care.json` alone: a second record of it would keep a cause that has gone."""
        self.chosen()
        self.copied(NOW - HOUR)
        self.probes = [{"cause": "disk_away", "reason": "disk_not_mounted"}]
        self.ask(0)
        self.look(0)
        answer = self.read("care-own.json")["answer"]
        self.assertEqual(answer, {"id": "a", "cause": "disk_away", "reason": "disk_not_mounted", "since": care.stamp(NOW), "copied": False})
        self.probes, self.work["graph"] = [{"cause": None, "free": 10 ** 12}], True
        self.assertEqual((self.look(1)["cause"], self.read("care-own.json")["answer"]), ("graph_running", answer))
        self.work["graph"] = False
        self.assertEqual((self.look(2)["cause"], self.copies(), self.read("care-own.json")["answer"]), (None, 1, answer))

    def test_a_copy_on_the_former_disk_does_not_answer_for_the_chosen_one(self):
        self.chosen()
        self.probes = [{"cause": "disk_away"}]
        self.volumes["disk6s1"] = volume(OTHER, "/Volumes/Второй")
        self.ask(0, self.disk("Второй", OTHER))
        self.look(0)
        self.copied(NOW + HOUR)
        self.look(2)
        self.assertEqual((self.read("care-own.json")["answer"]["cause"], self.read("care-own.json")["answer"]["copied"]), ("disk_away", False))

    def test_the_former_disks_copy_does_not_answer_for_a_disk_that_had_no_turn(self):
        self.chosen()
        self.copied(NOW)
        self.volumes["disk6s1"] = volume(OTHER, "/Volumes/Второй")
        self.ask(1, self.disk("Второй", OTHER))
        with mock.patch.object(care, "probe", side_effect=Killed):
            self.assertRaises(Killed, self.look, 1)
        self.copied(NOW + 1.5 * HOUR)
        self.work["graph"] = True
        self.look(2)
        self.assertEqual((self.read("care-own.json")["answer"]["reason"], self.copies()), ("interrupted", 0))

    def test_a_copy_that_lies_elsewhere_does_not_answer_for_a_killed_look(self):
        """The chosen disk had its turn and got no copy. One that was made since by a command or an update lies in the former folder."""
        for closed, copied in ((False, False), (True, True)):       # only the copy of the look itself, which had closed the app, is on that disk
            with self.subTest(closed=closed):
                self.chosen(ready=False, asked={"id": "a", "at": care.stamp(NOW)}, **({"closing": care.stamp(NOW + HOUR / 4)} if closed else {}))
                self.copied(NOW + HOUR / 2)
                self.work["graph"] = True
                self.look(1)
                own = self.read("care-own.json")
                self.assertEqual((own["answer"]["copied"], own["answer"]["reason"], own["disk"]["ready"]), (copied, None if copied else "interrupted", copied))

    def test_a_copy_that_lies_elsewhere_does_not_meet_a_wish(self):
        """Pressed for a disk that has none yet, and before a look came an update made its copy in the former folder."""
        self.chosen(ready=False)
        self.ask(0)
        self.copied(NOW + 60)
        self.work["graph"] = True
        self.look(0.05)
        self.assertFalse(self.read("care-own.json")["answer"]["copied"])
        self.work["graph"] = False
        self.look(1)
        self.assertEqual((self.copies(), self.read("care-own.json")["disk"]["ready"]), (1, True))

    def test_what_the_first_version_left_has_no_name_of_a_wish(self):
        """`care-own.json` of 1.0.0, also one whose look was killed: nothing is answered that nobody waits for."""
        former = {"id": "z", "cause": "disk_away", "reason": None, "since": care.stamp(NOW), "copied": False}
        for more in ({}, {"closing": care.stamp(NOW + HOUR)}, {"wish": care.stamp(NOW + HOUR)}):
            with self.subTest(more=more):
                self.chosen(answer=former, **more)
                self.copied(NOW)
                self.assertNotEqual(self.look(2), {})
                own = self.read("care-own.json")
                self.assertEqual((own["answer"], "asked" in own, own["disk"]["ready"]), (former, False, True))

    def test_a_wish_that_is_written_while_a_look_is_at_work(self):
        """launchd starts no second look beside it, so this one goes on with the wish, and does not leave it for an hour."""
        self.write("launcher-config.json", {"clone": str(self.config.clone), "plist": str(self.plist)})
        self.chosen()
        self.copied(NOW - 30 * HOUR)
        self.volumes["disk6s1"] = volume(OTHER, "/Volumes/Второй")
        self.clock, second = NOW, self.disk("Второй", OTHER)

        def command(config, *words):
            if words[0] == "store" and self.copies() == 0:
                self.write("care-request.json", {"id": "b", "at": care.stamp(NOW), "disk": second})
            return self.command(config, *words)
        with mock.patch.object(care, "command", command):
            self.assertEqual(care.main(["look", "--state", str(self.state)]), 0)
        self.assertEqual([words[:2] for words in self.said], [["store", "backup"], ["setup", "--backups"], ["store", "backup"]])
        self.assertEqual((self.said[1][2], self.read("care-own.json")["answer"]["id"]), (second["folder"], "b"))
        self.assertFalse((self.state / care.REQUEST).exists())
        for incomplete, looks in ((False, 2), (True, 1)):       # after a cut update was taken back the programs may be others
            self.ask(0)
            with mock.patch.object(care, "look", side_effect=[{"cause": None}, {}]) as look, mock.patch.object(updater, "incomplete", return_value=incomplete):
                care.look_on(self.config)
            self.assertEqual(look.call_count, looks)

    def test_a_later_wish_ends_the_wait_for_macos(self):
        self.ask(0, self.disk())
        asked = []

        def probe(folder, make=False):
            asked.append(str(folder))
            self.write("care-request.json", {"id": "b", "at": care.stamp(NOW), "disk": self.disk()})
            return {"cause": "disk_silent"}
        with mock.patch.object(care, "probe", probe), mock.patch.object(care, "ANSWER_WAIT_S", 1):
            self.assertEqual(self.look(0)["cause"], "disk_silent")
        self.assertEqual((len(asked), self.read("care-request.json")["id"]), (1, "b"))

    def test_a_wish_that_was_met_is_not_told_the_next_day(self):
        self.test_a_wish_that_had_to_wait_and_another_command_has_met()
        self.assertNotIn("wish", self.read("care-own.json"))
        self.assertIsNone(self.look(22)["cause"])
        self.assertEqual((self.copies(), self.notices()), (1, []))


class Update(Case):
    """The button "Update now" of the page (SPEC-360): `update-request.json`, run by the agent's look."""

    def setUp(self):
        super().setUp()
        for name in care.UPDATE_PROGRAMS:
            (self.state / "commands" / name).write_text("of the installed version")
        self.write("launcher-config.json", {"clone": str(self.config.clone), "plist": str(self.plist)})
        self.runs, self.end = [], ("done", 0, None)

    def press(self, hours=0, name="u1"):
        self.write(care.UPDATE, {"id": name, "at": care.stamp(NOW + hours * HOUR), "commit": "c" * 40})

    def forget(self):
        shutil.rmtree(self.state / "updates", ignore_errors=True)
        (self.state / care.UPDATE_ANSWER).unlink(missing_ok=True)

    def journal(self, kept, state, reason="ok", marked=False, **more):
        kept.mkdir(parents=True, exist_ok=True)
        (kept / updater.JOURNAL).write_text(json.dumps({"update_id": kept.name, "state": state, "history": [["", state, reason]], **more}))
        (self.state / updater.MARKER).write_text(kept.name) if marked else (self.state / updater.MARKER).unlink(missing_ok=True)

    def updates(self, kept, builds):
        """What `updater.py update` leaves: `self.end` is the last state of its journal, its exit code and the code of its sentence."""
        self.runs.append({"id": kept.name, "programs": sorted(path.name for path in kept.iterdir()), "builds": builds, "pressed": (self.state / care.UPDATE).exists(),
                          "schedule": (self.state / care.LOCK).exists()})
        state, code, reason = self.end
        if state:
            self.agent = None
            self.journal(kept, state, reason or "ok", marked=state not in updater.TERMINAL)
        return code, reason, False

    def recovers(self):
        self.journal(self.state / "updates" / "u1", "rolled_back", "interrupted")
        return 0, None, False

    def answer(self):
        return self.read(care.UPDATE_ANSWER)["reason"] if (self.state / care.UPDATE_ANSWER).exists() else None

    def left(self):
        """`(is the press still there, its answer, the state of its journal)`"""
        journal = store_copy.read_json(self.state / "updates" / "u1" / updater.JOURNAL)
        return (self.state / care.UPDATE).exists(), self.answer(), journal and journal["state"]

    def test_a_press_is_run_before_anything_else_and_once(self):
        """Also where no disk was chosen, where a copy is due, and beside a wish for a copy, which waits for the next look."""
        for disk in (False, True):
            with self.subTest(disk=disk):
                self.runs, self.said, self.agent = [], [], "pid = 7\n"
                if disk:
                    self.chosen()
                    self.copied(NOW - 30 * HOUR)
                    self.ask(0)
                self.forget()
                self.press()
                with mock.patch.object(care.time, "time", lambda: NOW):
                    self.assertEqual(care.main(["look", "--state", str(self.state)]), 0)
                # While it runs too, the page's server knows of a schedule of copies only where there is one (StorageHealth.ts).
                self.assertEqual(self.runs, [{"id": "u1", "programs": sorted(care.UPDATE_PROGRAMS), "builds": True, "pressed": True, "schedule": disk}])
                self.assertEqual(self.said, [["update", "--package", str(self.state / "release/package"), "--update-id", "u1", "--auto", "--over-pages",
                                              str(self.state / "updates/u1/updater.py")]])
                self.assertEqual((self.left(), self.agent), ((False, None, "done"), "pid = 8\n"))
                self.assertEqual(((self.state / care.LOCK).exists(), (self.state / care.REQUEST).exists(), (self.state / "care.json").exists()), (disk, disk, False))
        self.press()        # a second press with the name of the first
        self.look(0)
        self.assertEqual((len(self.runs), self.left()), (1, (False, None, "done")))
        self.assertEqual(self.copies(), 1)

    def test_a_refusal_before_the_journal_is_the_answer(self):
        for (code, reason), told in (((2, "originals_lost"), "originals_lost"), ((4, "store_running"), "busy"), ((-9, None), "interrupted"), ((1, None), "unexpected")):
            with self.subTest(told=told):
                self.forget()
                self.end = None, code, reason
                self.press()
                self.assertEqual(self.look(0), {})
                self.assertEqual((self.left(), self.read(care.UPDATE_ANSWER)["id"], self.agent), ((False, told, None), "u1", "pid = 7\n"))
        (self.state / "commands" / "store_copy.py").unlink()
        self.runs = []
        self.press(name="u2")
        self.look(0)
        self.assertEqual((self.left(), self.runs), ((False, "io_error", None), []))

    def test_a_press_that_nobody_took_in_time_is_refused(self):
        for hours in (0.17, 30, -3):        # and one from a time still to come: the clock was set
            with self.subTest(hours=hours):
                self.press()
                self.look(hours)
                self.assertEqual((self.left(), self.runs), ((False, "not_taken", None), []))
                (self.state / care.UPDATE_ANSWER).unlink()
        self.press()
        self.look(0.16)
        self.assertEqual(len(self.runs), 1)

    def test_a_press_that_another_one_replaces_before_it_is_taken(self):
        """The next look runs the later one, and the earlier is never run beside it."""
        real = care._run_update

        def replaced(config, kept, disk):
            self.press(name="u2")
            return real(config, kept, disk)
        self.press()
        with mock.patch.object(care, "_run_update", replaced):
            self.assertEqual(self.look(0), {})
        self.assertEqual((self.runs, (self.state / "updates").exists(), self.read(care.UPDATE)["id"], self.answer()), ([], False, "u2", None))
        self.look(0)
        self.assertEqual(([run["id"] for run in self.runs], (self.state / care.UPDATE).exists()), (["u2"], False))

    def test_what_a_killed_look_has_left_is_only_answered(self):
        updates = self.state / "updates"
        self.press()
        with mock.patch.object(care.shutil, "copyfile", side_effect=Killed):
            self.assertRaises(Killed, self.look, 0)
        self.look(0.1)
        self.assertEqual((self.left(), self.runs), ((False, "interrupted", None), []))
        for state, marked, after in (("verified", False, "abandoned"), ("abandoned", False, "abandoned"), ("done", False, "done"), ("rollback_failed", True, "rollback_failed")):
            with self.subTest(state=state):
                self.forget()
                self.agent = None
                self.journal(updates / "u1", state, marked=marked)
                self.press()
                self.look(0.1)
                self.assertEqual((self.left(), self.agent, self.runs), ((False, None, after), "pid = 8\n", []))
        self.forget()
        self.journal(updates / "u1", "installing", marked=True)     # the launcher takes that one back when it is started
        self.press()
        self.agent = None
        self.look(0.1)
        self.assertEqual((self.left(), self.agent), ((True, None, "installing"), "pid = 8\n"))
        self.recovers()
        self.look(30)
        self.assertEqual((self.left(), self.runs), ((False, None, "rolled_back"), []))

    def test_an_update_whose_look_was_killed_goes_on(self):
        """It is a process of its own. The next look leaves it alone, and the app too."""
        self.press()
        (self.state / "updates" / "u1").mkdir(parents=True)
        self.agent, lock = None, updater.UpdaterLock(self.state)
        self.assertTrue(lock.acquire("update"))
        self.assertEqual(self.look(1), {})
        self.assertEqual((self.left(), self.agent, self.said), ((True, None, None), None, []))
        lock.release()
        self.journal(self.state / "updates" / "u1", "done")
        self.look(2)
        self.assertEqual((self.left(), self.agent), ((False, None, "done"), "pid = 8\n"))

    def test_an_updater_that_was_killed_is_settled_at_once(self):
        """Nobody else would while the app runs: its launcher looks at the start alone."""
        self.end = "checking", -9, None
        self.press()
        self.look(0)
        self.assertEqual([words[0] for words in self.said], ["update", "recover"])
        self.assertEqual((self.left(), self.agent), ((False, None, "rolled_back"), "pid = 8\n"))
        self.forget()
        self.said, self.end = [], ("rollback_failed", 1, None)
        self.press()
        self.look(0)
        self.assertEqual([words[0] for words in self.said], ["update"])         # that one waits for a person

    def test_the_press_stays_until_the_app_runs(self):
        self.press()
        with mock.patch.object(self, "bootstrap", lambda: False):
            self.look(0)
            self.assertEqual((self.left(), self.agent), ((True, None, "done"), None))
            care.look_on(self.config)           # and this does not go round in a circle
        self.look(1)
        self.assertEqual((self.left(), self.agent, len(self.runs)), ((False, None, "done"), "pid = 8\n", 1))

    def test_a_disk_of_the_copies_that_takes_none(self):
        """The updater's own words where it has them: the page explains those."""
        self.chosen()
        for found, told in (({"cause": "disk_away"}, "backup_folder_missing"), ({"cause": "no_room"}, "insufficient_space"), ({"cause": "disk_refused"}, "disk_refused"),
                            ({"cause": "copy_failed", "reason": "backup_folder_unsuitable"}, "backup_folder_unsuitable")):
            with self.subTest(told=told):
                self.forget()
                self.probes = [found]
                self.press()
                self.look(0)
                self.assertEqual((self.left(), self.runs), ((False, told, None), []))
        self.forget()
        self.probes, self.volumes = [{"cause": None}], {"disk5s1": volume(UUID, "/Volumes/Архив 1")}
        self.press()
        self.look(0)
        self.assertEqual((self.read("setup.json")["backups"], len(self.runs)), (str(self.folder).replace(DISK, "Архив 1"), 1))
        self.chosen(ready=False)            # that disk has no copy yet: the updater writes to the former folder
        self.write("setup.json", {**self.read("setup.json"), "backups": str(self.home / "own copies")})
        self.press(name="u2")
        self.look(0)
        self.assertEqual((self.probed, len(self.runs)), ((str(self.home / "own copies"), False), 2))

    def test_a_name_that_is_no_name_of_a_folder(self):
        for name in ("../../x", "", None, 5):
            self.write(care.UPDATE, {"id": name, "at": care.stamp(NOW)})
            care.look_on(self.config)
            self.assertEqual((self.left()[0], self.runs, self.answer()), (False, [], None))

    def test_a_press_while_a_look_is_at_work(self):
        """That look goes on with it. One that waits for macOS's answer stops waiting."""
        self.chosen()
        self.copied(NOW - 30 * HOUR)
        self.clock = NOW

        def command(config, *words, **more):
            if words[0] == "store":
                self.press()
            return self.command(config, *words, **more)
        with mock.patch.object(care, "command", command):
            care.look_on(self.config)
        self.assertEqual([words[0] for words in self.said], ["store", "update"])
        self.forget()
        self.ask(0, self.disk())
        self.said, asked = [], []

        def probe(folder, make=False):
            asked.append(folder)
            self.press()
            return {"cause": "disk_silent"}
        with mock.patch.object(care, "probe", probe), mock.patch.object(care, "ANSWER_WAIT_S", 1):
            self.assertEqual(self.look(0)["cause"], "disk_silent")
        self.assertEqual((len(asked), care.update_waits(self.state)), (1, True))

    def test_one_look_at_a_time_with_a_disk_and_without(self):
        """By these locks the page's server sees that a look is at work (CopyDisk.ts). `care.lock` is held where copies are made; elsewhere it is not even there."""
        (self.state / care.LOCK).touch()        # the window of an earlier version left it
        for disk in (False, True):
            with self.subTest(disk=disk):
                if disk:
                    self.chosen()
                with care.alone(self.state) as mine, care.alone(self.state) as second:
                    self.assertEqual((mine, second, (self.state / care.LOCK).exists()), (True, False, disk))
                    for name in (care.LOOK_LOCK, *([care.LOCK] if disk else [])):
                        with open(self.state / name) as server:
                            self.assertRaises(OSError, fcntl.flock, server, fcntl.LOCK_SH | fcntl.LOCK_NB)
                with care.alone(self.state) as later:
                    self.assertTrue(later)

    def test_a_first_wish_that_comes_when_the_look_has_begun(self):
        """That look has not taken `care.lock`, so it leaves the wish to the next one, which has."""
        def take_update(*given):
            self.ask(0, self.disk())
            return False
        with mock.patch.object(care, "take_update", take_update):
            self.assertEqual(self.look(0), {})
        self.assertEqual(((self.state / care.REQUEST).exists(), self.said), (True, []))
        self.look(0)
        self.assertEqual(((self.state / care.REQUEST).exists(), self.copies()), (False, 1))


COPY = "20260528T201500-0a1b2c"
COPIED = "2026-05-28T20:15:30.000Z"


class Restore(Case):
    """The list of the copies, a restore and the way back, as the page asks for them (SPEC-361): `restore-request.json`, run by the agent's look."""

    def setUp(self):
        super().setUp()
        self.clock, self.outcome, self.settles, self.kept = NOW, "done", True, {}
        self.found = {"total": 1, "copies": [{"id": COPY, "date": COPIED, "bytes": 5, "missing": 0, "complete": True, "problem": None}]}
        patch = mock.patch.object(care, "touch", self.touch)
        patch.start()
        self.addCleanup(patch.stop)
        self.list()

    def touch(self, what, folder, limit=0):
        self.assertEqual((what, Path(folder)), ("copies", self.state))
        return dict(self.found)

    def list(self):
        self.write(care.RESTORE_COPIES, {"format": 1, "id": "l0", "at": care.stamp(NOW - HOUR), **self.found})

    def press(self, kind="restore", hours=0.0, name="r1"):
        self.write(care.RESTORE, {"id": name, "at": care.stamp(NOW + hours * HOUR), "kind": kind, **({"copy": COPY} if kind == "restore" else {})})

    def entry(self, stage, command="restore", copy=COPY, moment=NOW, name="e1", generation=2, former=1):
        (self.state / "restores").mkdir(exist_ok=True)
        self.write(f"restores/{name}.json", {"kind": "restore", "command": command, "copy": copy, "stage": stage, "at": care.stamp(moment),
                                             "pointer": {"generation": generation, "previous": {"generation": former}}})

    def command(self, config, *words, program=None, builds=False):
        """`store restore` and `store back` as the updater ends them (`self.outcome`), and `recover`, which settles a switch that was left open."""
        if words[:2] not in (("store", "restore"), ("store", "back")) and words[0] != "recover":
            return super().command(config, *words, program=program, builds=builds)
        self.said.append([str(word) for word in words])
        marker = self.state / updater.MARKER
        if words[0] == "recover":
            if not self.settles:
                return 1, None, False
            self.agent = "pid = 9\n"
            entry = self.read("restores/e1.json")
            self.write("restores/e1.json", {**entry, "stage": {"switched": "reverted", "prepared": "dropped"}.get(entry["stage"], entry["stage"])})
            marker.unlink()
            return 0, None, False
        self.assertFalse(builds)            # so that one that hangs on its disk is ended
        self.kept = {"state": self.read(care.RESTORE_STATE), "pressed": (self.state / care.RESTORE).exists()}
        if isinstance(self.outcome, tuple):         # refused before the app was closed
            return self.outcome
        self.agent = None
        copy = words[2] if words[1] == "restore" else None
        if self.outcome in ("done", "returned"):
            self.entry("done" if self.outcome == "done" else "reverted", words[1], copy)
            return (0, None, False) if self.outcome == "done" else (1, "restore_check_failed", False)
        self.entry("switched", words[1], copy)
        marker.write_text("restore-e1")
        if self.outcome == "killed":
            raise Killed
        return {"stuck": (1, "insufficient_space", False), "ended": (-9, None, True)}[self.outcome]

    def left(self):
        """`(is the request still there, the outcome, its reason)`, and that nothing of it names a path."""
        state = store_copy.read_json(self.state / care.RESTORE_STATE) or {}
        self.assertNotIn("/", json.dumps(state))
        return (self.state / care.RESTORE).exists(), state.get("outcome"), state.get("reason")

    def restores(self):
        return [words for words in self.said if words[0] == "store" and words[1] != "backup"]

    def test_the_list(self):
        for disk in (False, True):
            with self.subTest(disk=disk):
                if disk:
                    self.chosen()
                (self.state / care.RESTORE_COPIES).unlink()
                self.press("list")
                self.assertEqual(self.look(0), {"restore": "done"})
                self.assertEqual(self.left(), (False, "done", None))
                self.assertEqual(self.read(care.RESTORE_COPIES), {"format": 1, "id": "r1", "at": care.stamp(NOW), **self.found})
                self.assertEqual(self.read(care.RESTORE_STATE), {"format": 1, "id": "r1", "kind": "list", "copy": None, "copyDate": None, "at": care.stamp(NOW),
                                                                "ended": care.stamp(NOW), "outcome": "done", "reason": None, "switched": None, "generation": 1})
                self.assertEqual((self.said, self.agent, (self.state / care.LOCK).exists()), ([], "pid = 7\n", disk))
                (self.state / care.RESTORE_STATE).unlink()
        self.assertNotIn(DISK, self.log.read_text())

    def test_the_real_list(self):
        """The child process itself, on the copies of an invented store: the newest first, and never a name that a person has given."""
        install = Install(self)
        for _ in range(2):
            self.assertEqual(install.backup()[0], 0)
        good = [copy["id"] for copy in store_copy.list_copies(install.backups)]
        (install.backups / "20200101T000000-aaaaaa").mkdir()
        named = install.backups / "Моя копия"
        named.mkdir()
        (named / store_copy.COPY_FILE).write_text("{")
        with mock.patch.object(care, "touch", TOUCH):
            listed = care.touch("copies", install.state)
            self.assertEqual((listed["total"], [copy["id"] for copy in listed["copies"]]), (3, [*reversed(good), "20200101T000000-aaaaaa"]))
            self.assertEqual(listed["copies"][2], {"id": "20200101T000000-aaaaaa", "date": "2020-01-01T00:00:00.000Z", "bytes": None, "missing": None,
                                                   "complete": False, "problem": "copy_damaged"})
            self.assertEqual({key: value for key, value in listed["copies"][0].items() if key not in ("id", "date")},
                             {"bytes": mock.ANY, "missing": 0, "complete": True, "problem": None})
            with mock.patch.object(care, "LISTED", 1), redirect_stdout(io.StringIO()) as said:
                care.main(["touch", "copies", str(install.state)])
            self.assertEqual((json.loads(said.getvalue())["total"], len(json.loads(said.getvalue())["copies"])), (3, 1))
            install.backups.rename(install.base / "away")
            install.backups.mkdir()                                 # the place of a disk that is away
            self.assertEqual(care.touch("copies", install.state), {"cause": "copy_failed", "reason": "copies_away"})

    def test_a_disk_that_gives_no_copy(self):
        self.chosen()
        former = self.read(care.RESTORE_COPIES)
        for kind in ("list", "restore"):
            for found, told in (({"cause": "disk_away"}, "disk_away"), ({"cause": "disk_silent"}, "disk_silent"),
                                ({"cause": "copy_failed", "reason": "backup_folder_missing"}, "backup_folder_missing")):
                with self.subTest(kind=kind, told=told):
                    self.probes = [found]
                    self.press(kind, name=f"{kind}-{told}".replace("_", "-"))
                    self.look(0)
                    self.assertEqual((self.left(), self.said, self.agent), ((False, "refused", told), [], "pid = 7\n"))
        self.assertEqual(self.read(care.RESTORE_COPIES), former)        # and not an empty one
        self.probes = [{"cause": "disk_away"}]
        self.press("back")                  # that needs no copy
        self.look(0)
        self.assertEqual(self.left(), (False, "done", None))

    def test_a_full_disk_and_one_that_is_read_only_still_give_their_copies(self):
        self.chosen()
        self.volumes = {"disk5s1": volume(UUID, "/Volumes/Архив 1")}        # and at another place
        for cause in ("no_room", "disk_readonly"):
            self.probes = [{"cause": cause}]
            self.press(name=cause.replace("_", "-"))
            self.look(0)
            self.assertEqual(self.left(), (False, "done", None))
            self.assertEqual(self.read("setup.json")["backups"], str(self.folder).replace(DISK, "Архив 1"))

    def test_a_disk_that_is_pulled_out_meanwhile_is_not_a_damaged_copy(self):
        for reason, after, told in (("copy_damaged", "disk_away", "disk_away"), ("copy_damaged", None, "copy_damaged"), ("copy_damaged", "no_room", "copy_damaged"),
                                    ("graph_running", "disk_away", "graph_running")):
            with self.subTest(reason=reason, after=after):
                self.outcome, self.probes = (2, reason, False), [{"cause": None}, {"cause": after}]
                self.press(name=f"{reason}-{after}".replace("_", "-"))
                self.look(0)
                self.assertEqual(self.left(), (False, "refused", told))

    def test_a_restore(self):
        self.chosen()
        self.press()
        self.assertEqual(self.look(0), {"restore": "done"})
        self.assertEqual(self.said, [["store", "restore", COPY, "--auto", "--over-pages"]])
        taken = {"format": 1, "id": "r1", "kind": "restore", "copy": COPY, "copyDate": COPIED, "at": care.stamp(NOW), "ended": None, "outcome": None, "reason": None,
                 "switched": None}
        self.assertEqual(self.kept, {"state": taken, "pressed": True})          # written down before it ran
        switched = {"kind": "restore", "copyDate": COPIED, "at": care.stamp(NOW), "generation": 2, "from": [1]}
        self.assertEqual(self.read(care.RESTORE_STATE), {**taken, "ended": care.stamp(NOW), "outcome": "done", "switched": switched, "generation": 1})      # no real command
        self.assertEqual((self.left(), self.agent), ((False, "done", None), "pid = 8\n"))
        self.assertEqual(self.read("care-own.json")["disk"]["uuid"], UUID)      # the chosen disk stays chosen
        self.assertRegex(self.log.read_text(), r"RESTORE_TAKEN\] update=r1 kind=restore\n(.*\n)*.*RESTORE_ANSWERED\] update=r1 kind=restore outcome=done\n")
        self.press("list", name="r2")       # the last switch goes from file to file
        self.look(0)
        self.assertEqual((self.read(care.RESTORE_STATE)["id"], self.read(care.RESTORE_STATE)["switched"]), ("r2", switched))

    def test_the_way_back(self):
        self.press("back")
        self.look(0)
        self.assertEqual((self.said, self.left()), ([["store", "back", "--auto", "--over-pages"]], (False, "done", None)))
        self.assertEqual(self.read(care.RESTORE_STATE)["switched"], {"kind": "back", "copyDate": None, "at": care.stamp(NOW), "generation": 2, "from": [1]})

    def test_a_way_back_that_is_undone_stays_open(self):
        """The updater then calls the same former library by the number of the switch that was undone (`settle` in store_copy.py)."""
        for outcome, ends in (("returned", "returned"), ("stuck", "stuck")):
            with self.subTest(outcome=outcome):
                switched = {"kind": "restore", "copyDate": COPIED, "at": care.stamp(NOW - HOUR), "generation": 2, "from": [1]}
                self.write(care.RESTORE_STATE, {"format": 1, "id": "r0", "kind": "restore", "ended": care.stamp(NOW - HOUR), "switched": switched})
                self.outcome, self.settles = outcome, False
                self.press("back", name="b-" + outcome)
                with mock.patch.object(self, "entry", lambda stage, command, copy: Restore.entry(self, stage, command, copy, generation=3, former=2)):
                    self.look(0)
                self.assertEqual((self.left()[1], self.read(care.RESTORE_STATE)["switched"]), (ends, {**switched, "from": [1, 3]}))
                pointer = {**self.read("generation.json"), "generation": 2}
                for former, open_ in ((1, True), (3, True), (4, False)):
                    self.write("generation.json", {**pointer, "previous": {"generation": former, "roots": pointer["roots"]}})
                    self.assertEqual(care._way_back(store_copy.Context(self.state, self.config.clone)), open_)

    def test_a_refusal_before_the_closing(self):
        for code, reason, told in ((2, "graph_running", "graph_running"), (2, "copy_damaged", "copy_damaged"), (2, "busy", "busy"), (2, None, "unexpected"), (-9, None, "interrupted")):
            with self.subTest(told=told):
                self.outcome = code, reason, False
                self.press(name="r-" + told.replace("_", "-"))
                self.look(0)
                self.assertEqual((self.left(), self.agent), ((False, "refused", told), "pid = 7\n"))
        self.outcome = -15, None, True          # it hung on its disk and was ended
        self.press()
        self.look(0)
        self.assertEqual(self.left(), (False, "refused", "disk_silent"))
        self.assertIsNone(self.read(care.RESTORE_STATE)["switched"])

    def test_an_operation_that_is_open_is_not_touched(self):
        (self.state / updater.MARKER).write_text("u1")
        self.press()
        self.look(0)
        self.assertEqual((self.left(), self.said, self.agent), ((False, "refused", "update_incomplete"), [], "pid = 7\n"))

    def test_a_restore_that_did_not_pass_its_check(self):
        self.outcome = "returned"
        self.press()
        self.look(0)
        self.assertEqual((self.left(), self.agent, len(self.said)), ((False, "returned", "restore_check_failed"), "pid = 8\n", 1))
        self.assertIsNone(self.read(care.RESTORE_STATE)["switched"])        # the last switch that ended well

    def test_a_switch_that_is_left_open_is_settled_and_else_the_restore_is_stuck(self):
        self.outcome = "ended"
        self.press()
        self.look(0)
        self.assertEqual((self.left(), [words[0] for words in self.said]), ((False, "returned", "disk_silent"), ["store", "recover"]))
        self.settles, self.outcome, self.said = False, "stuck", []
        self.press(name="r2")
        self.look(0)
        self.assertEqual((self.left(), [words[0] for words in self.said]), ((False, "stuck", "insufficient_space"), ["store", "recover"]))
        self.assertIsNotNone(self.agent)
        self.assertEqual(care.waits(self.config), care.NOT_RESTORED)
        lock = updater.UpdaterLock(self.state)
        self.assertTrue(lock.acquire("store"))
        self.assertEqual(care.waits(self.config), care.RESTORING)
        lock.release()

    def test_the_launcher_that_settles_it_is_waited_for(self):
        self.outcome, answers = "ended", [3, 3]
        command = self.command

        def busy(config, *words, **more):
            return (answers.pop(), None, False) if words[0] == "recover" and answers else command(config, *words, **more)
        self.press()
        with mock.patch.object(care, "command", busy):
            self.look(0)
        self.assertEqual((self.left(), answers), ((False, "returned", "disk_silent"), []))

    def test_what_a_killed_look_has_left_is_only_answered(self):
        """At each point it can be cut at: never by running the request again."""
        self.press("list")
        with mock.patch.object(care, "touch", side_effect=Killed):
            self.assertRaises(Killed, self.look, 0)
        self.look(1)
        self.assertEqual((self.left(), self.agent), ((False, "refused", "interrupted"), "pid = 7\n"))
        for kind in ("restore", "back"):
            copy = COPY if kind == "restore" else None
            for stage, outcome, reason in ((None, "refused", "interrupted"), ("dropped", "refused", "interrupted"), ("reverted", "returned", "interrupted"), ("done", "done", None)):
                with self.subTest(kind=kind, stage=stage):
                    shutil.rmtree(self.state / "restores", ignore_errors=True)
                    self.entry("done", kind, copy, NOW - 1, "before")               # none of these is the one of this request
                    self.entry("done", "new-store", None, NOW + 9, "another")
                    self.entry("done", "restore", COPY[:-1] + "d", NOW + 9, "other copy")
                    self.said, self.agent = [], None
                    self.press(kind, name=f"{kind}-{stage}")
                    with mock.patch.object(care, "command", side_effect=Killed):
                        self.assertRaises(Killed, self.look, 0)
                    self.assertEqual(self.left(), (True, None, None))
                    if stage:
                        self.entry(stage, kind, copy, NOW + 5, generation=7)
                    self.look(1)
                    self.assertEqual((self.left(), self.said, self.agent), ((False, outcome, reason), [], "pid = 8\n"))
                    self.assertEqual(self.read(care.RESTORE_STATE)["generation"], self.read("generation.json")["generation"])    # the page tells it only so long
                    switched = self.read(care.RESTORE_STATE)["switched"]
                    self.assertEqual(switched and switched["generation"], 7 if stage == "done" or kind == "back" else None)
        self.outcome = "killed"             # its command too, with the switch open
        self.press(name="r9")
        self.assertRaises(Killed, self.look, 0)
        self.look(1)
        self.assertEqual((self.left(), [words[0] for words in self.said]), ((False, "returned", "interrupted"), ["store", "recover"]))

    def test_a_command_whose_look_was_killed_goes_on(self):
        """It is a process of its own. The next look leaves it alone, and the app and a wish too."""
        self.chosen()
        self.press()
        with mock.patch.object(care, "command", side_effect=Killed):
            self.assertRaises(Killed, self.look, 0)
        self.agent, lock = None, updater.UpdaterLock(self.state)
        self.ask(0)
        self.assertTrue(lock.acquire("store"))
        self.entry("switched")
        (self.state / updater.MARKER).write_text("restore-e1")
        care.look_on(self.config)           # and does not go round in a circle
        self.assertEqual((self.left(), self.agent, self.said, (self.state / care.REQUEST).exists()), ((True, None, None), None, [], True))
        lock.release()
        self.entry("done")
        (self.state / updater.MARKER).unlink()
        self.look(1)
        self.assertEqual((self.left(), self.agent, self.restores()), ((False, "done", None), "pid = 8\n", []))

    def test_a_look_that_is_killed_after_the_end_changes_nothing_of_it(self):
        self.press()
        with mock.patch.object(care, "_forget_restore", side_effect=Killed):
            self.assertRaises(Killed, self.look, 0)
        ended = self.read(care.RESTORE_STATE)
        self.look(1)
        self.assertEqual((self.left(), self.read(care.RESTORE_STATE), len(self.said)), ((False, "done", None), ended, 1))

    def test_a_request_that_nobody_took_in_time_is_refused(self):
        for hours in (0.17, 30, -3):        # and one from a time still to come: the clock was set
            with self.subTest(hours=hours):
                self.press(name=f"r{hours}".replace(".", "-"))
                self.assertEqual(self.look(hours), {})
                self.assertEqual((self.left(), self.said, self.agent), ((False, "refused", "not_taken"), [], "pid = 7\n"))
        self.press()
        self.look(0.16)
        self.assertEqual(self.left(), (False, "done", None))

    def test_the_request_stays_until_the_app_runs(self):
        self.press()
        with mock.patch.object(self, "bootstrap", lambda: False):
            care.look_on(self.config)           # and this does not go round in a circle
            self.assertEqual((self.left(), self.agent), ((True, "done", None), None))
        self.look(1)
        self.assertEqual((self.left(), self.agent, len(self.said)), ((False, "done", None), "pid = 8\n", 1))

    def test_a_request_that_is_none(self):
        for asked in ({"id": "../x", "kind": "list"}, {"kind": "list"}, {"id": "r1", "kind": "delete"}, {"id": "r1", "kind": "restore", "copy": "../x"}, {"id": "r1", "kind": "restore"}):
            self.write(care.RESTORE, {"at": care.stamp(NOW), **asked})
            care.look_on(self.config)
            self.assertEqual((self.left(), self.said), ((False, None, None), []))

    def test_what_waits_beside_a_restore_is_done_at_once(self):
        """An update comes first and a copy last. A wish is not lost, also the first one of an install."""
        for disk in (None, self.disk()):
            with self.subTest(first=bool(disk)):
                self.said = []
                if not disk:
                    self.chosen()
                self.ask(0, disk)
                self.press(name="r-first" if disk else "r1")
                care.look_on(self.config)
                self.assertEqual([words[:2] for words in self.said if words[0] == "store"], [["store", "restore"], ["store", "backup"]])
                self.assertEqual((self.left()[0], (self.state / care.REQUEST).exists(), self.read("care-own.json")["answer"]["copied"]), (False, False, True))
        self.said = []

        def command(config, *words, **more):            # both come while a copy is made
            if words[:2] == ("store", "backup"):
                self.press(name="r3")
                self.write(care.UPDATE, {"id": "u1", "at": care.stamp(NOW), "commit": "c" * 40})
            return self.command(config, *words, **more)
        self.passed = 0
        self.copied(NOW - 30 * HOUR)
        self.ask(0)
        with mock.patch.object(care, "command", command), mock.patch.object(care, "_run_update", lambda config, kept, disk: self.said.append(["update"]) or "not_ready"):
            care.look_on(self.config)
            self.assertEqual([words[0] for words in self.said], ["store", "update"])        # the programs may be others now: a later look goes on
            care.look_on(self.config)
        self.assertEqual((self.said[2][:2], self.left()), (["store", "restore"], (False, "done", None)))

    def test_a_restore_ends_the_wait_for_macos(self):
        self.ask(0, self.disk())
        asked = []

        def probe(folder, make=False):
            asked.append(folder)
            self.press()
            return {"cause": "disk_silent"}
        with mock.patch.object(care, "probe", probe), mock.patch.object(care, "ANSWER_WAIT_S", 1):
            self.assertEqual(self.look(0)["cause"], "disk_silent")
        self.assertEqual((len(asked), care.restore_waits(self.state)), (1, True))


class Which(Case):
    """The disk is known by the UUID of its volume, and never by its name or place."""

    def test_another_disk_of_the_same_name(self):
        image = {**volume(UUID, "/Volumes/An image of it"), "physical": False}
        self.volumes = {"disk6s1": volume(OTHER, "/Volumes/" + DISK), "disk7s1": image}
        self.ask(0, self.disk())
        self.assertEqual(self.look(0)["cause"], "disk_away")
        self.assertEqual((self.said, hasattr(self, "probed")), ([], False))         # nothing was written, nor read
        self.volumes["disk5s1"] = volume(UUID, f"/Volumes/{DISK} 1")
        self.assertIsNone(self.look(1)["cause"])
        self.assertEqual(self.said[0][2], f"/Volumes/{DISK} 1/" + str(self.folder.relative_to(f"/Volumes/{DISK}")))

    def test_the_disk_under_another_name(self):
        self.chosen()
        self.copied(NOW)
        self.volumes = {"disk5s1": volume(UUID, "/Volumes/Архив 1")}
        self.assertIsNone(self.look(21)["cause"])
        folder = str(self.folder).replace(DISK, "Архив 1")
        self.assertEqual((self.said, self.read("setup.json")["backups"]), ([["setup", "--backups", folder, "--folder", str(self.state / "commands")], ["store", "backup", "--auto"]], folder))
        self.assertIn("Диск «Архив 1»", self.says())
        self.look(42)
        self.assertEqual(self.said[2:], [["store", "backup", "--auto"]])

    def test_a_choice_that_does_not_name_its_volume(self):
        """Written by hand, or by a care.py from before the first release: it cannot be told from another disk."""
        self.chosen()
        own = self.read("care-own.json")
        del own["disk"]["uuid"]
        self.write("care-own.json", own)
        self.copied(NOW)
        self.assertEqual((self.look(21)["reason"], self.said), ("disk_not_chosen", []))
        self.assertIn(care.NOT_CHOSEN, self.says())

    def test_a_disk_that_is_there_and_not_open(self):
        self.chosen()
        self.copied(NOW)
        self.volumes = {"disk5s1": volume(UUID, None)}
        after = self.look(21)
        self.assertEqual((after["cause"], after["reason"]), ("disk_away", "disk_not_mounted"))
        self.assertIn("диск для копий подключён, но не открыт", self.says())
        self.volumes = None         # diskutil does not answer
        self.assertEqual(self.look(22)["cause"], "disk_silent")


class AtWork(Case):
    """The real question to the app, against a small server."""

    def setUp(self):
        super().setUp()
        answers = self.libraries = {"": {}, "/w/a": {}, "/w/b": {}}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                library = answers.get(self.path[:-len("/operations/status")])
                body = b"" if library is None else json.dumps({"clients": 0, "services": {"graph": {"state": "idle", "phase": None, **library}}, **library}).encode()
                self.send_response(404 if library is None else 200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *words):
                pass
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_port
        for patch in (mock.patch.object(store_copy, "agent_port", lambda *given: (self.port, "plist")), mock.patch.object(store_copy, "workspace_ids", lambda data: ["a", "b"])):
            patch.start()
            self.addCleanup(patch.stop)

    def asked(self):
        return AT_WORK(self.config, {"data": str(self.data)})

    def test_what_it_says(self):
        self.libraries["/w/a"]["clients"] = 2
        self.assertEqual(self.asked(), {"clients": 2, "graph": False})
        for graph in ({"state": "busy", "phase": "extracting"}, {"state": "stopped", "phase": "extracting"}):       # the second: a run by hand, the schedule stopped
            self.libraries["/w/b"] = graph
            self.assertEqual(self.asked(), {"clients": 2, "graph": True})
        self.libraries["/w/b"] = {"state": "stopped"}
        self.assertFalse(self.asked()["graph"])
        self.libraries["/w/b"] = None               # registered, and not served any more
        self.assertEqual(self.asked(), {"clients": 2, "graph": False})
        self.libraries[""] = None
        self.agent = None
        self.assertIsNone(self.asked())

    def test_no_answer(self):
        self.libraries[""] = None
        self.agent = None
        self.assertIsNone(self.asked())
        with mock.patch.object(self, "_agent", side_effect=updater.StepFailed("launch_label_unknown"), create=True):
            self.assertIsNone(self.asked())
        self.agent = "pid = 7\n"           # it is starting: asked again, for two minutes
        with mock.patch.object(care.time, "sleep", lambda seconds: self.libraries.update({"": {}})):
            self.assertEqual(self.asked(), {"clients": 0, "graph": False})
        self.port, now = 1, iter(range(0, 1000, 50))        # nobody listens there
        with mock.patch.object(care.time, "monotonic", lambda: next(now)):
            self.assertIsNone(self.asked())


class SameDisk(unittest.TestCase):
    """The folder of the copies was deleted, and the person chooses its disk again. The real `setup` and `store backup` on an invented store."""

    def setUp(self):
        self.install = Install(self)
        self.config = updater.Config(clone=self.install.clone, state=self.install.state, plist=self.install.plist)
        self.assertEqual(self.install.backup()[0], 0)
        self.disk = {"uuid": UUID, "name": "Архив", "folder": str(self.install.backups)}
        volumes = {"disk5s1": volume(UUID, str(self.install.backups.parents[1]))}
        care.write(self.install.state, care.OWN, {"disk": {**self.disk, "at": care.stamp(NOW), "ready": True}})
        for patch in (mock.patch.object(care, "_volume", return_value=self.install.base), mock.patch.object(care, "touch", self.touch),
                      mock.patch.dict(os.environ, {"HOME": str(self.install.base)}), mock.patch.object(care, "_volumes", lambda: volumes),
                      mock.patch.object(care, "command", self.command), mock.patch.object(care, "at_work", lambda config, roots: {"clients": 0, "graph": False}),
                      mock.patch.object(care, "app_again"), mock.patch.object(care, "notify"), mock.patch.object(care.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def touch(self, what, folder):
        return care._touch(what, Path(folder))

    def command(self, config, *words):
        if words[0] == "setup":
            try:
                store_copy.setup_store(config.clone, config.state, config.plist, Path(words[2]), self.install.emit)
            except store_copy.Refusal as refusal:
                return 2, refusal.reason, False
            return 0, None, False
        code, lines = self.install.backup()
        return code, (re.findall(r"\(([a-z_]+)", lines[-1]) or [None])[-1] if code else None, False

    def look(self, **request):
        if request:
            care.write(self.install.state, care.REQUEST, {"id": "a", "at": care.stamp(NOW + 30 * HOUR), **request})
        return care.look(self.config, NOW + 30 * HOUR)

    def test_the_schedule_makes_no_folder_and_the_choice_does(self):
        shutil.rmtree(self.install.backups)
        self.assertEqual(self.look()["reason"], "backup_folder_missing")
        self.assertFalse(self.install.backups.exists())
        self.assertIsNone(self.look(disk=self.disk)["cause"])
        self.assertEqual(len(store_copy.list_copies(self.install.backups)), 1)

    def test_a_folder_of_another_library_stays_as_it_is(self):
        mark = self.install.backups / store_copy.STORE_FILE
        mark.write_text(json.dumps(store_copy.store_file_content("f" * 32, "backup")))
        former = tree_digest(self.install.backups)
        after = self.look(disk=self.disk)
        self.assertEqual((after["cause"], after["reason"], after["closedAt"]), ("copy_failed", "backup_folder_unsuitable", None))
        self.assertEqual(tree_digest(self.install.backups), former)


class Touch(unittest.TestCase):
    """The real child process, on a folder of this Mac."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve() / "Диск"
        self.top.mkdir()

    def test_a_good_folder_and_two_that_are_made(self):
        self.assertGreater(care.probe(self.top)["free"], 0)
        self.assertEqual(os.listdir(self.top), [])
        with mock.patch.object(care, "_volume", return_value=self.top):
            for _ in range(2):
                self.assertGreater(care._touch("make", self.top / "Knowledge OS — копии" / "копии-1")["free"], 0)
        self.assertEqual((self.top / "Knowledge OS — копии" / "копии-1").stat().st_mode & 0o777, 0o700)

    def test_the_causes(self):
        self.assertEqual(care.probe(self.top / "нет")["cause"], "disk_away")
        self.assertEqual(care.touch("probe", self.top, limit=0), {"cause": "disk_silent", "reason": None})
        self.top.chmod(0o500)
        self.assertEqual(care.probe(self.top)["cause"], "disk_rights")
        self.top.chmod(0o700)
        for number, cause in ((errno.ENXIO, "disk_away"), (errno.EPERM, "disk_refused"), (errno.EROFS, "disk_readonly"), (errno.ENOSPC, "no_room"),
                              (errno.EIO, "copy_failed")):
            with mock.patch.object(care, "_touch", side_effect=OSError(number, "x", "/Volumes/Архив")), redirect_stdout(io.StringIO()) as said:
                care.main(["touch", "probe", "/x"])
            self.assertEqual(json.loads(said.getvalue()), {"cause": cause, "reason": "eio" if number == errno.EIO else None})

    def test_a_folder_that_is_gone_from_a_disk_that_is_there(self):
        listed = {"/Volumes/Архив": []}

        def listdir(path):
            if str(path) in listed:
                return listed[str(path)]
            raise FileNotFoundError(errno.ENOENT, "x", str(path))
        with mock.patch.object(care.os, "listdir", listdir), mock.patch.object(care, "_volume", return_value=Path("/Volumes/Архив")):
            self.assertEqual(care._touch("probe", Path("/Volumes/Архив/а/б"))["reason"], "backup_folder_missing")
            listed.clear()
            self.assertRaises(FileNotFoundError, care._touch, "probe", Path("/Volumes/Архив/а/б"))
        same = mock.Mock(st_dev=1)
        with mock.patch.object(care.os, "stat", return_value=same), mock.patch.object(Path, "mkdir") as made:
            for what in ("probe", "make"):          # an empty folder that a disk left behind
                self.assertRaises(FileNotFoundError, care._touch, what, Path("/Volumes/Архив/а/б"))
        made.assert_not_called()


    def test_a_link_to_another_disk(self):
        folder, beyond = self.top / "Knowledge OS — копии", self.top.with_name("Другой")
        beyond.mkdir()
        folder.symlink_to(beyond)
        real = os.stat
        with mock.patch.object(care, "_volume", return_value=self.top), \
                mock.patch.object(care.os, "stat", lambda path, **more: mock.Mock(st_dev=9) if str(path).startswith(str(folder)) else real(path, **more)):
            refused = {"cause": "copy_failed", "reason": "backup_folder_unsuitable"}
            self.assertEqual((care._touch("make", folder / "копии-1"), os.listdir(beyond)), (refused, []))
            (beyond / "копии-1").mkdir()        # the link was put there after the choice
            self.assertEqual((care._touch("probe", folder / "копии-1"), os.listdir(beyond / "копии-1")), (refused, []))


class Command(unittest.TestCase):
    """`command` with a real process in place of the updater."""

    def test_the_code_the_reason_and_a_program_that_hangs(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            (state / "commands").mkdir()
            config = updater.Config(clone=state, state=state, plist=state / "x.plist")
            program = state / "commands/updater.py"
            program.write_text("print('The folder (a) is not there. (backup_folder_missing: /Volumes/Архив/x (1))')\nprint('no copy was made')\nraise SystemExit(1)\n")
            self.assertEqual(care.command(config, "store", "backup"), (1, "backup_folder_missing", False))
            program.write_text("import time\ntime.sleep(60)\n")
            with mock.patch.multiple(care, STUCK_S=0.6, WATCH_S=0.2):
                self.assertEqual(care.command(config, "store", "backup"), (-15, None, True))
                program.write_text("import time\ntime.sleep(2)\n")       # an update waits like this while pnpm and uv build
                self.assertEqual(care.command(config, "update", builds=True), (0, None, False))


class Words(Case):
    def test_what_is_said_holds_in_every_case_it_covers(self):
        self.chosen()
        self.copied(NOW)
        self.work = None
        self.look(30)
        self.assertIn("Knowledge OS не ответила, когда пришло время копии.", care.words(self.config, self.clock)[-1])        # closed, or only busy
        self.assertIn("расписание копий не срабатывало с ", care.words(self.config, self.clock + 4 * HOUR)[-1])
        self.assertIn("Если этот Mac спал или был выключен, оно сработает в течение часа.", care.words(self.config, self.clock + 4 * HOUR)[-1])
        self.work, self.ended = {"clients": 0, "graph": False}, [(1, "store_in_use", False), (1, "an_unknown_code", False)]
        self.look(31)
        self.assertIn("данные библиотеки были ещё открыты в какой-то программе", care.words(self.config, self.clock)[-1])      # perhaps in the app itself
        self.look(52)
        self.assertIn("последняя попытка не удалась, код an_unknown_code. Проверьте, подключён ли диск", care.words(self.config, self.clock)[0])

    def test_an_app_that_did_not_start_is_told_only_while_it_is_not_loaded(self):
        """«Состояние» has just started it, and only the next look takes the note back."""
        self.chosen(down=True)
        self.copied(NOW)
        self.clock = NOW + HOUR
        self.assertNotIn("не запустилась", self.says())
        self.agent = None
        self.assertIn("Knowledge OS после копии не запустилась.", self.says())
        with mock.patch.object(self, "_agent", side_effect=updater.StepFailed("plist_unreadable")):
            self.assertIn("Knowledge OS после копии не запустилась.", self.says())

    def test_without_the_setup(self):
        self.chosen()
        self.copied(NOW)
        (self.state / "setup.json").unlink()
        self.assertEqual(self.look(60)["reason"], "not_set_up")
        self.assertIn("эта установка Knowledge OS не настроена для копий", care.words(self.config, self.clock)[0])

    def test_the_last_copy(self):
        self.chosen(copy="copy-" + care.stamp(NOW), took=240, free=96 * 10 ** 9)
        self.copied(NOW)
        self.look(1)
        line, = care.words(self.config, self.clock)
        self.assertRegex(line, r'^Последняя копия: \d+ [а-я]+, \d\d:\d\d, заняла 4 мин\. Диск «Архив "новый" \\ 1», хватит ещё примерно на 91 копию\.$')

    def test_each_cause_has_its_sentence_and_only_one_says_to_connect_the_disk(self):
        self.chosen()
        self.copied(NOW)
        seen = set()
        for cause in care.WHY:
            self.write("care.json", {"format": 1, "lookedAt": care.stamp(NOW + (50 if cause == "schedule_silent" else 73) * HOUR), "cause": cause,
                                     "causeSince": care.stamp(NOW)})
            line = care.words(self.config, NOW + 73 * HOUR)[0]
            self.assertTrue(line.startswith("Последней копии этой библиотеки 3 дня: "), line)
            self.assertEqual("Подключите его" in line, cause == "disk_away")
            self.assertEqual("стёрли или заменили, выберите диск заново" in line, cause == "disk_away")      # it is connected then, and is another one
            self.assertNotIn("{", line)
            seen.add(line)
        self.assertEqual(len(seen), len(care.WHY))

    def test_a_copy_at_work(self):
        """The app is closed then, and this is all the person has."""
        self.chosen()
        self.copied(NOW)
        self.probes = [{"cause": "disk_away"}]
        self.look(60)
        self.probes, said = [{"cause": None}], []

        def command(config, *words):
            said.extend(self.says(hours) for hours in (0.2, 3.5))
            said.append(self.read("care.json")["cause"])
            return self.command(config, *words)
        with mock.patch.object(care, "command", command):
            self.look(61)
        self.assertEqual((said[0], said[2]), (said[1], None))
        self.assertRegex(said[0], r"Копия делается с \d+ [а-я]+, \d\d:\d\d\. Knowledge OS на это время закрыта и потом откроется сама\.$")
        self.assertNotRegex(said[0], "не подключён|расписание|Последней копии")
        with mock.patch.object(care, "command", mock.Mock(side_effect=Killed)):
            self.assertRaises(Killed, self.look, 90)
        lock = updater.UpdaterLock(self.state)
        for kind, at_work in (("store", True), ("update", False)):      # the copy outlives its look; an update is something else
            self.assertTrue(lock.acquire(kind))
            self.assertEqual("Копия делается с" in self.says(), at_work)
            lock.release()

    def test_a_copy_at_work_when_another_disk_is_chosen(self):
        self.chosen()
        self.copied(NOW)
        said = []

        def command(config, *words):
            self.ask(21.1, self.disk("Второй", OTHER))
            said.append(self.says(0.2))
            return self.command(config, *words)
        with mock.patch.object(care, "command", command):
            self.look(21)
        self.assertRegex(said[0], r"Для копий выбран диск «Второй»\. Копия делается с [^.]+\. [^.]+\. Эта копия ещё идёт на прежний диск, следующая сделается на выбранный\.$")

    def test_the_age_is_that_of_the_last_copy(self):
        """As the page counts it (StorageHealth.ts), whichever disk is chosen and whenever."""
        self.chosen()
        self.copied(NOW)
        self.probes = [{"cause": "disk_rights"}]
        self.ask(47, self.disk("Второй", OTHER))
        self.volumes["disk6s1"] = volume(OTHER, "/Volumes/Второй")
        self.look(47)
        self.assertEqual(self.notices(), [])
        self.assertNotIn("ещё нет", self.says())
        self.look(48)
        self.assertRegex(self.notices()[0], "^Последней копии этой библиотеки 2 дня: этот пользователь")

    def test_no_copy_yet(self):
        self.ask(0, self.disk())
        self.probes = [{"cause": "disk_refused"}]
        for hours in range(50):
            self.look(hours)
        self.assertRegex(self.notices()[0], "^Копии этой библиотеки ещё нет: macOS не разрешает")
        self.assertNotIn("Архив", " ".join(self.notices()))         # a notification may be read by others

    def test_a_copy_a_week(self):
        """Set by hand against the notice after two days. The notice comes, and promises nothing within the hour."""
        self.chosen()
        self.copied(NOW)
        self.write("ops.json", {"copy_after_hours": 168})
        self.look(50)
        self.assertEqual(self.notices(), ["Последней копии этой библиотеки 2 дня. Следующая сделается сама."])

    def test_a_record_of_the_last_look_that_says_nothing(self):
        """As the page has it: its time still tells whether anything looks, and for three hours nobody knows more."""
        self.chosen()
        self.copied(NOW)
        for text in ("{cut", json.dumps({"format": 1, "lookedAt": care.stamp(NOW + 90 * HOUR), "cause": None}), json.dumps({"lookedAt": "x"})):
            (self.state / "care.json").write_text(text)
            os.utime(self.state / "care.json", (NOW + 60 * HOUR,) * 2)
            for hours, cause in ((61, "причина неизвестна"), (64, "расписание копий не срабатывало с ")):
                self.assertRegex(care.words(self.config, NOW + hours * HOUR)[0], f"^Последней копии этой библиотеки 2 дня: {cause}")
        (self.state / "care.json").unlink()         # the first look is still to come
        os.utime(self.state / "care-own.json", (NOW + 60 * HOUR,) * 2)
        self.assertEqual(care.words(self.config, NOW + 61 * HOUR)[0], "Последней копии этой библиотеки 2 дня. Следующая сделается сама в течение часа.")
        self.assertIn("расписание копий не срабатывало с ", care.words(self.config, NOW + 64 * HOUR)[0])

    def test_a_record_of_the_last_copy_that_cannot_be_read(self):
        self.chosen()
        (self.state / "last-copy.json").write_text("{cut")
        self.assertIn("Запись о последней копии не читается, поэтому её возраст неизвестен", care.words(self.config, NOW)[0])
        (self.state / "last-copy.json").unlink()        # a store that was put in the place of another has no copy yet
        os.utime(self.state / "care-own.json", (NOW,) * 2)
        self.assertEqual(care.words(self.config, NOW), [f"Для копий выбран диск «{DISK}».", "Копия на него сделается сама."])

    def test_no_disk_is_chosen(self):
        self.copied(NOW)
        self.assertEqual(care.words(self.config, NOW + HOUR)[-1], care.NOT_CHOSEN)

    def test_one_notification_a_day_from_the_second_day_on(self):
        self.chosen()
        self.copied(NOW)
        self.probes = [{"cause": "disk_away"}]
        for hours in range(1, 97):
            self.look(hours)
        sent = [command[-1] for command in self.ran if "display notification" in " ".join(command)]
        self.assertEqual([text[:39] for text in sent], ["Последней копии этой библиотеки 2 дня: ", "Последней копии этой библиотеки 3 дня: ", "Последней копии этой библиотеки 4 дня: "])

    def test_no_text_promises_another_mac(self):
        texts = " ".join([*care.WHY.values(), care.CHOOSE, care.NO_DISK, care.NOT_ENCRYPTED, care.BEFORE_FIRST, care.NOT_CHOSEN]).lower()
        for word in ("другом mac", "другой mac", "восстанов"):
            self.assertNotIn(word, texts)


class Agent(Case):
    def test_it_is_loaded_and_is_no_installation(self):
        self.answers = {"launchctl print": (113, b"")}
        self.assertTrue(care.write_agent(self.config))
        place = self.home / "Library/LaunchAgents/kw.test.backup.plist"
        about = plistlib.loads(place.read_bytes())
        self.assertEqual(about["ProgramArguments"], [str(self.home / care.APP_PLACE / "Contents/MacOS/Knowledge OS"), sys.executable,
                                                     str(self.state / "commands/care.py"), str(self.state)])
        self.assertEqual((about["RunAtLoad"], list(about["StartCalendarInterval"]), "EnvironmentVariables" in about), (True, ["Minute"], False))
        self.assertNotIn("StartInterval", about)            # launchd never makes up for one that was slept through
        self.assertIsNone(discovery._recognize(about))
        self.answers, before = {"launchctl print": (0, f"\tpath = {place}\n".encode())}, len(self.ran)
        self.assertTrue(care.write_agent(self.config))
        self.assertEqual(len(self.ran), before + 1)         # the same agent is only looked at

    @unittest.skipUnless(sys.platform == "darwin", "the open files are read with macOS's lsof")
    def test_the_app_holds_no_library_that_lies_where_the_guide_puts_it(self):
        guide = (Path(care.__file__).parents[2] / "docs/deployment.md").read_text(encoding="utf-8")
        place = re.search(r"<key>DATA_DIR</key>\s*<string>/Users/USER/([^<]+)</string>", guide).group(1)
        library, program = self.home / place, self.home / care.APP_PLACE / "Contents/MacOS" / care.APP_NAME
        self.assertNotIn(library, program.parents)
        for folder in (library, program.parent):
            folder.mkdir(parents=True, exist_ok=True)
        (library / store_copy.STORE_FILE).write_text("{}")
        program.write_text("")
        # macOS lists the file of a running program as one that it holds open; here another program holds it.
        app = subprocess.Popen([sys.executable, "-c", "import sys; held = open(sys.argv[1]); print(1, flush=True); sys.stdin.read()", str(program)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(app.communicate)
        app.stdout.readline()
        with (library / store_copy.STORE_FILE).open():      # the look counts only when it shows what this program holds itself
            seen = store_copy.Hooks.open_files(None, [str(library)])
        self.assertEqual((seen["ok"], seen["others"]), (True, []))

    def test_one_written_by_hand_is_kept(self):
        place = self.home / "Library/LaunchAgents/kw.test.backup.plist"
        hand = plistlib.dumps({"Label": "kw.test.backup", "ProgramArguments": ["/state/commands/store", "backup"]})
        place.write_bytes(hand)
        self.answers = {"launchctl print": (0, f"\tpath = {place}\n".encode())}
        self.assertTrue(care.write_agent(self.config))
        self.assertIn("bootout", self.ran[1])
        self.assertEqual(place.with_name(place.name + ".former").read_bytes(), hand)

    def test_a_look_at_work_is_not_cut_and_a_refusal_is_said(self):
        with care.alone(self.state):
            self.assertFalse(care.write_agent(self.config))
        self.assertEqual(self.ran, [])
        self.answers = {"launchctl print": (113, b""), "bootstrap": (5, b"")}
        self.assertFalse(care.write_agent(self.config))

    def test_an_agent_the_person_has_switched_off(self):
        """It is not loaded and its file is there. An update brings the file up to date and leaves it so; the person's own button loads it."""
        self.answers = {"launchctl print": (113, b"")}
        self.assertTrue(care.write_agent(self.config))
        place, self.ran = self.home / "Library/LaunchAgents/kw.test.backup.plist", []
        with mock.patch.object(care.sys, "executable", "/new/python"):
            self.assertFalse(care.write_agent(self.config))
        self.assertNotIn("bootstrap", " ".join(sum(self.ran, [])))
        self.assertEqual(plistlib.loads(place.read_bytes())["ProgramArguments"][1], "/new/python")
        self.assertTrue(care.write_agent(self.config, asked=True))
        self.assertIn("bootstrap", self.ran[-1])

    def test_the_app_is_made_once(self):
        def osacompile(command, limit=0):
            self.ran.append([str(part) for part in command])
            if "osacompile" in str(command[0]):
                (Path(command[4]) / "Contents/MacOS").mkdir(parents=True)
                (Path(command[4]) / "Contents/MacOS/applet").write_text("x")
                (Path(command[4]) / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "applet"}))
            return subprocess.CompletedProcess(command, 0, b"", b"")
        with mock.patch.object(care, "run", osacompile):
            app = care.make_app()
            self.assertEqual(os.listdir(app / "Contents/MacOS"), ["Knowledge OS"])
            count = sum("osacompile" in command[0] for command in self.ran)
            self.assertEqual((care.make_app(), sum("osacompile" in command[0] for command in self.ran)), (app, count))
            (app / "Contents/Info.plist").write_text("cut")
            self.assertEqual((care.make_app(), care.app_whole(app)), (app, True))
        self.assertEqual(os.listdir(app.parent), [app.name])


class Visible(Case):
    def test_the_folder(self):
        folder = care.refresh_visible(self.config)
        self.assertEqual(folder, self.home / "Knowledge OS")
        self.assertEqual({name for name in os.listdir(folder) if not name.startswith(".")}, set(care.VISIBLE))
        (folder / "Состояние.command").unlink()
        (folder / "Обновление.command").write_text("mine")
        (folder / "заметка.txt").write_text("mine")
        self.assertEqual(care.refresh_visible(self.config), folder)
        self.assertEqual((folder / "Обновление.command").read_text(), "mine")
        self.assertTrue(os.access(folder / "Состояние.command", os.X_OK))
        for name in ("Копия на диск.command", "Состояние.command"):
            self.assertEqual(subprocess.run(["/bin/sh", "-n", str(folder / name)], check=False).returncode, 0)

    def test_a_mark_that_was_cut(self):
        """The power went, or another run is writing it: the folder is ours all the same, and there is no second one."""
        own = self.home / "Knowledge OS"
        own.mkdir()
        (own / (care.MARK + ".tmp")).write_text("{")
        self.assertEqual(care.refresh_visible(self.config), own)
        self.assertEqual([path.name for path in self.home.glob("Knowledge OS*")], ["Knowledge OS"])

    def test_the_command_that_the_launcher_gives(self):
        self.write("launcher-config.json", {"clone": str(self.config.clone), "plist": str(self.plist)})
        self.assertEqual(care.main(["refresh", "--state", str(self.state)]), 0)
        self.assertEqual({name for name in os.listdir(self.home / "Knowledge OS") if not name.startswith(".")}, set(care.VISIBLE))
        self.assertEqual((self.said, (self.state / "care.json").exists()), ([], False))

    def test_a_folder_of_the_person_is_left_alone(self):
        own = self.home / "Knowledge OS"
        own.mkdir()
        (own / "моё.txt").write_text("x")
        self.assertEqual(care.refresh_visible(self.config), self.home / "Knowledge OS (8177)")
        self.assertEqual(os.listdir(own), ["моё.txt"])
        self.assertEqual(care.refresh_visible(self.config), self.home / "Knowledge OS (8177)")

    def test_a_second_installation_has_its_own(self):
        care.refresh_visible(self.config)
        self.write("setup.json", {**self.read("setup.json"), "install": "f" * 32})
        self.assertEqual(care.refresh_visible(self.config), self.home / "Knowledge OS (8177)")

    def other(self, port):
        """A second installation in the same home, with its own port."""
        state = self.home / f"state {port}"
        shutil.copytree(self.state, state)
        plist = self.home / f"Library/LaunchAgents/kw.{port}.plist"
        plist.write_bytes(plistlib.dumps({"Label": f"kw.{port}", "ProgramArguments": ["node", "main.ts"], "EnvironmentVariables": {"PORT": str(port)}}))
        (state / "setup.json").write_text(json.dumps({**self.read("setup.json"), "install": f"{port:032}", "port": port, "commands": str(state / "commands")}))
        return updater.Config(clone=self.home / "clone", state=state, plist=plist)

    def test_a_folder_that_has_only_the_mark_of_another_installation_is_left_alone(self):
        own, other = care.refresh_visible(self.config), self.other(8178)
        for name in care.VISIBLE:
            (own / name).unlink()
        self.assertEqual(care.refresh_visible(other), self.home / "Knowledge OS (8178)")
        self.assertEqual(os.listdir(own), [care.MARK])
        self.assertEqual(care.refresh_visible(self.config), own)

    def test_two_installations_that_begin_together(self):
        """Both launchers start at login. Each has seen the empty folder before either has written its mark, unless they take turns."""
        configs, real, both, went = [self.config, self.other(8178)], os.listdir, threading.Barrier(2), []

        def listdir(path):
            names = real(path)
            if Path(path) == self.home / "Knowledge OS":
                with suppress(threading.BrokenBarrierError):
                    both.wait(1)
            return names

        def refresh(config):
            went.append((care.refresh_visible(config), config))
        with mock.patch.object(care.os, "listdir", listdir):
            runs = [threading.Thread(target=refresh, args=(config,)) for config in configs]
            for run in runs:
                run.start()
            for run in runs:
                run.join(20)
        self.assertEqual(len({folder for folder, _ in went}), 2, went)
        for folder, config in went:
            self.assertEqual(json.loads((folder / care.MARK).read_text())["install"], json.loads((config.state / "setup.json").read_text())["install"])
            for name in care.VISIBLE:
                self.assertIn(str(config.state / "commands"), (folder / name).read_text())


class Disks(Case):
    def test_the_list(self):
        patch = mock.patch.object(care, "_volumes", VOLUMES)
        patch.start()
        self.addCleanup(patch.stop)
        def box(store, *volumes):
            return {"PhysicalStores": [{"DeviceIdentifier": store}],
                    "Volumes": [{"DeviceIdentifier": name, "APFSVolumeUUID": UUID if name == "disk5s1" else "5", "FileVault": locked, "Roles": roles}
                                for name, locked, roles in volumes]}
        self.answers = {
            "list -plist physical": (0, plistlib.dumps({"WholeDisks": ["disk0", "disk4", "disk8", "disk9"], "AllDisksAndPartitions": [      # disk6 is a disk image
                {"DeviceIdentifier": "disk4", "Partitions": [{"DeviceIdentifier": "disk4s2"}]},
                {"DeviceIdentifier": "disk8", "Partitions": [{"DeviceIdentifier": "disk8s2", "VolumeUUID": OTHER}, {"DeviceIdentifier": "disk8s3", "VolumeUUID": "3"},
                                                             {"DeviceIdentifier": "disk8s4"}]},
                {"DeviceIdentifier": "disk9", "Partitions": [{"DeviceIdentifier": "disk9s1", "VolumeUUID": "4"}]}]})),
            "apfs list": (0, plistlib.dumps({"Containers": [box("disk0s2", ("disk3s5", True, ["Data"]), ("disk3s9", False, [])), box("disk6s1", ("disk7s1", False, [])),
                                                            box("disk4s2", ("disk5s1", True, []), ("disk5s2", False, []), ("disk5s3", False, ["Backup"]))]})),
            **{"/bin/df -P " + place: (0, f"Filesystem 512-blocks Used Available Capacity Mounted on\n/dev/{device} 9 1 8 1% {place}\n".encode())
               for place, device in ((str(self.data), "disk3s5"), ('/Volumes/Архив "1" on \\ (мой)', "disk5s1"), ("/Volumes/Old", "disk8s2"), ("/Volumes/No UUID", "disk8s4"), ("/Volumes/Time Machine", "disk5s3"))},
            "/sbin/mount": (0, """/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)
/dev/disk3s5 on /System/Volumes/Data (apfs, local, journaled, nobrowse)
/dev/disk3s9 on /Volumes/The same disk (apfs, local, journaled)
/dev/disk7s1 on /Volumes/An image (apfs, local, nodev, nosuid, read-only, noowners)
/dev/disk5s1 on /Volumes/Архив "1" on \\ (мой) (apfs, local, nodev, nosuid, journaled, noowners)
/dev/disk5s2 on /Volumes/Read only (apfs, local, nodev, nosuid, read-only, journaled, noowners)
/dev/disk5s3 on /Volumes/Time Machine (apfs, local, nodev, nosuid, journaled)
/dev/disk8s2 on /Volumes/Old (hfs, local, nodev, nosuid, journaled, noowners)
/dev/disk8s3 on /Volumes/Silent (hfs, local, nodev, nosuid, journaled, noowners)
/dev/disk8s4 on /Volumes/No UUID (hfs, local, nodev, nosuid, journaled, noowners)
/dev/disk9s1 on /Volumes/FLASH (exfat, local, nodev, nosuid, noowners)
//user@server/share on /Volumes/share (smbfs, nodev, nosuid)
""".encode())}
        found = care.disks([self.data])
        self.assertEqual([(disk["name"], disk["format"], disk["encrypted"], disk["free"]) for disk in found],
                         [("Old", "hfs", False, 4096), ('Архив "1" on \\ (мой)', "apfs", True, 4096)])
        self.assertEqual([disk["uuid"] for disk in found], [OTHER, UUID])
        self.assertFalse([command for command in self.ran if "info" in command])        # it would make macOS ask in the name of the Terminal
        del self.answers["/bin/df -P " + str(self.data)]
        self.assertEqual(care.disks([self.data]), [])       # where the library lies is not known


STAND_IN = """
import os, subprocess, sys
real, told = subprocess.run, open(os.environ["HOME"] + "/ran", "a", buffering=1)
told.write(f"{os.getpid()}\\n")

def program(command, **given):          # in place of every program of macOS. Each of them prints something
    told.write(" ".join(map(str, command)) + "\\n")
    if "kickstart" in command and "TAKES" in os.environ:
        os.unlink(os.environ["TAKES"])
    return real(["/bin/sh", "-c", "echo noise; echo noise >&2"], **given)

subprocess.run = program
import care, updater
care.app_whole, care.KICK_S = (lambda app: "NO_APP" not in os.environ), 0.2
sys.exit(updater.main(sys.argv[1:]))
"""


class Page(Case):
    """`disk list`, `disk choose` and `disk copy`, as the page's server starts them (SPEC-359)."""

    def setUp(self):
        super().setUp()
        self.found = [{"uuid": UUID, "name": DISK, "mount": "/Volumes/" + DISK, "format": "apfs", "encrypted": False, "free": 410 * 10 ** 9},
                      {"uuid": OTHER, "name": "Второй", "mount": "/Volumes/Второй", "format": "hfs", "encrypted": True, "free": 5}]
        self.agents = []
        for patch in (mock.patch.object(care, "disks", lambda roots: [dict(disk) for disk in self.found]), mock.patch.object(care, "make_app", lambda: Path("app")),
                      mock.patch.object(care.os, "setsid"), mock.patch.object(care, "_let_go"),        # else this test would leave its own output
                      mock.patch.object(updater, "configure_log")):
            patch.start()
            self.addCleanup(patch.stop)

    def look_takes(self, config, asked):
        self.agents.append((asked, self.read(care.REQUEST)))
        os.unlink(self.state / care.REQUEST)
        return True

    def main(self, *words):
        """`(exit code, what was printed)`"""
        out = io.StringIO()
        with redirect_stdout(out):
            code = updater.main(["disk", *words, "--clone", str(self.config.clone), "--state", str(self.state), "--plist", str(self.plist)])
        return code, out.getvalue()

    def files(self):
        return {path.name: path.read_bytes() for path in self.state.iterdir() if path.is_file()}

    def test_the_list(self):
        before = self.files()
        code, printed = self.main("list")
        self.assertEqual((code, printed.count("\n"), printed.isascii()), (0, 1, True))
        self.assertEqual(json.loads(printed), {"format": 1, "disks": [{"uuid": UUID, "name": DISK, "free": 410 * 10 ** 9, "encrypted": False},
                                                                     {"uuid": OTHER, "name": "Второй", "free": 5, "encrypted": True}]})
        self.found = []
        self.assertEqual(json.loads(self.main("list")[1]), {"format": 1, "disks": []})
        self.assertEqual((self.files(), self.ran, (self.home / "Knowledge OS").exists()), (before, [], False))

    def test_a_press_is_the_wish_of_the_window(self):
        with mock.patch.object(care, "write_agent", self.look_takes):
            for words, disk in (("choose", UUID, "--unencrypted"), self.disk()), (("choose", OTHER), {**self.disk("Второй", OTHER), "format": "hfs", "encrypted": True, "free": 5}):
                code, printed = self.main(*words)
                asked, wish = self.agents.pop()
                self.assertEqual((code, json.loads(printed), printed.count("\n"), asked), (0, {"format": 1, "id": wish["id"]}, 1, True))
                self.assertEqual({**wish["disk"], "free": disk["free"]}, disk)
                self.assertEqual((wish["at"], self.read("ops.json")), (care.stamp(NOW), {"notice_after_days": 2}))
            self.chosen()
            code, printed = self.main("copy")
            self.assertEqual((code, json.loads(printed)["id"], "disk" in self.agents[0][1]), (0, self.agents[0][1]["id"], False))
            self.ask(0, self.disk("Второй", OTHER))         # no look has taken that one yet, and the copy is for its disk
            self.main("copy")
            self.assertEqual(self.agents[1][1]["disk"], self.disk("Второй", OTHER))

    def test_a_refusal_changes_nothing(self):
        def refused(code, *words):
            before = self.files()
            self.assertEqual(self.main(*words), (1, json.dumps({"format": 1, "refused": code}) + "\n"))
            self.assertEqual((self.files(), self.agents), (before, []))
        with mock.patch.object(care, "write_agent", self.look_takes):
            for words in ((OTHER[:-1],), (OTHER.lower(),), (DISK, "--unencrypted")):
                refused("disk_not_found", "choose", *words)
            refused("disk_not_encrypted", "choose", UUID)
            refused("disk_not_chosen", "copy")
            with mock.patch.object(care, "make_app", return_value=None):
                refused("app_failed", "choose", OTHER)
            with mock.patch.object(self, "_label", side_effect=updater.StepFailed("launch_label_unknown")):
                refused("launch_label_unknown", "choose", OTHER)
            self.chosen()
            for name, code in (("generation.json", "pointer_unreadable"), ("setup.json", "not_set_up")):
                (self.state / name).unlink()
                for words in (("choose", OTHER), ("copy",), ("list",)):
                    refused(code, *words)

    def asks(self, *words):
        """A press for the copies: what was refused, or the request that was written down."""
        before = self.files()
        code, printed = self.main(*words)
        line = json.loads(printed)
        self.assertEqual((printed.count("\n"), code, line["format"]), (1, int("refused" in line), 1))
        if code == 1:
            self.assertEqual({name: text for name, text in self.files().items() if name != care.REQUEST_LOCK},
                             {name: text for name, text in before.items() if name != care.REQUEST_LOCK})
            return line["refused"]
        asked = self.read(care.RESTORE)
        self.assertEqual((line["id"], asked["at"]), (asked["id"], care.stamp(NOW)))
        return {key: value for key, value in asked.items() if key not in ("id", "at")}

    def test_a_press_for_a_restore(self):
        def taken(config, asked):
            self.write(care.RESTORE_STATE, {"id": self.read(care.RESTORE)["id"], "ended": care.stamp(NOW), "switched": {"generation": 2, "from": [1]}})
            return True
        with mock.patch.object(care, "write_agent", taken):
            self.assertEqual(self.asks("copies"), {"kind": "list"})
            self.assertEqual(self.asks("restore", COPY), "copy_not_found")          # there is no list yet
            self.write(care.RESTORE_COPIES, {"copies": [{"id": COPY}]})
            self.assertEqual(self.asks("restore", COPY[:-1] + "d"), "copy_not_found")
            self.assertEqual(self.asks("restore", COPY), {"kind": "restore", "copy": COPY})
            self.assertEqual(self.asks("back"), "no_former_store")
            pointer = {**self.read("generation.json"), "generation": 2}
            for generation, former, way in ((2, 1, {"kind": "back"}), (2, 3, "no_former_store"), (4, 1, "no_former_store")):    # only as the last switch left it
                self.write("generation.json", {**pointer, "generation": generation, "previous": {"generation": former, "roots": pointer["roots"]}})
                self.assertEqual(self.asks("back"), way)
            self.write("generation.json", {**pointer, "previous": {"generation": 1, "roots": pointer["roots"]}})
            self.work = {"clients": 2, "graph": True}
            self.assertEqual([self.asks("restore", COPY), self.asks("back"), self.asks("copies")], ["graph_running", "graph_running", {"kind": "list"}])
            self.work = None                # it is asked again before it is closed
            self.assertEqual(self.asks("back"), {"kind": "back"})
            (self.state / updater.MARKER).write_text("u1")
            self.assertEqual([self.asks("restore", COPY), self.asks("back"), self.asks("copies")], ["update_incomplete", "update_incomplete", {"kind": "list"}])
            with mock.patch.object(care, "make_app", return_value=None):
                self.assertEqual(self.asks("copies"), "app_failed")
            with mock.patch.object(self, "_label", side_effect=updater.StepFailed("launch_label_unknown")):
                self.assertEqual(self.asks("copies"), "launch_label_unknown")
            for name, code in (("generation.json", "pointer_unreadable"), ("setup.json", "not_set_up")):
                (self.state / name).unlink()
                self.assertEqual([self.asks("copies"), self.asks("restore", COPY), self.asks("back")], [code] * 3)
        self.assertIn("care.restore_press(", Path(updater.__file__).read_text())        # by this the page's server knows such a program

    def test_a_press_on_a_full_disk_is_refused_with_its_cause(self):
        """Not even the request can be written then. Without a line the page would blame the program and send the person to an update."""
        def full(path, data):
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        pointer = self.read("generation.json")
        self.write("generation.json", {**pointer, "generation": 2, "previous": {"generation": 1, "roots": pointer["roots"]}})
        self.write(care.RESTORE_COPIES, {"copies": [{"id": COPY}]})
        self.write(care.RESTORE_STATE, {"switched": {"generation": 2, "from": [1]}})
        self.chosen()
        for words in (("disk", "copies"), ("disk", "restore", COPY), ("disk", "back"), ("disk", "copy")):
            with self.subTest(words=words), mock.patch.object(care.store_copy, "write_atomic", full), mock.patch.object(updater, "say") as said:
                args = argparse.Namespace(command=words[0], rest=list(words[1:]), unencrypted=False)
                self.assertEqual(updater.run_command(args, self.config), 1)
                self.assertEqual([json.loads(call.args[0]) for call in said.call_args_list], [{"format": 1, "refused": "insufficient_space"}])

    def test_one_request_at_a_time(self):
        """Until it has its end. A look that was cut has left one without: the next look gives it, so the agent is started."""
        with mock.patch.object(care, "_see_it_taken"):
            self.write(care.RESTORE, {"id": "r1", "at": care.stamp(NOW), "kind": "list"})
            self.assertEqual(self.asks("copies"), "busy")                   # no look has taken it yet
            self.write(care.RESTORE_STATE, {"id": "r1", "ended": None})
            self.ran = []
            self.assertEqual(self.asks("copies"), "busy")
            self.assertEqual(self.ran, [["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/kw.test.backup"]])
            self.write(care.RESTORE_STATE, {"id": "r1", "ended": care.stamp(NOW)})
            self.assertEqual(self.asks("copies"), {"kind": "list"})
            self.write(care.RESTORE, {"id": "r2", "at": care.stamp(NOW - 601), "kind": "list"})
            self.assertEqual(self.asks("copies"), {"kind": "list"})         # an agent that was switched off: only a press starts it
            (self.state / care.RESTORE).unlink()
            self.write(care.UPDATE, {"id": "u1", "at": care.stamp(NOW), "commit": "c" * 40})
            self.assertEqual(self.asks("copies"), "busy")
            (self.state / "updates/u1").mkdir(parents=True)
            self.write(care.UPDATE, {"id": "u1", "at": care.stamp(NOW - 5 * HOUR), "commit": "c" * 40})
            self.assertEqual(self.asks("copies"), "busy")
            self.write("updates/u1/journal.json", {"state": "done"})
            self.assertEqual(self.asks("copies"), {"kind": "list"})

    def test_a_failure_has_no_line_and_is_in_the_log(self):
        self.chosen()
        with mock.patch.object(care, "write", side_effect=OSError(errno.ENOSPC, "x", "/Volumes/" + DISK)), redirect_stdout(io.StringIO()) as out:
            self.assertRaises(OSError, care.disk_copy, self.config)
        self.assertEqual(out.getvalue(), "")
        self.assertRegex(self.log.read_text(), r"CARE_FAILED\] update=- reason=OSError\n$")

    def test_words_it_does_not_know_open_no_window(self):
        with mock.patch.object(care, "disk_window", side_effect=AssertionError):
            for words in (("lists",), ("choose",), ("choose", UUID, OTHER), ("copy", "now"), ("copies", "now"), ("restore",), ("restore", COPY, COPY), ("back", COPY)):
                code, printed = self.main(*words)
                self.assertEqual((code, printed.startswith("The command does not know the words")), (2, True))
        with mock.patch.object(care, "disk_window", return_value=0) as window:
            self.main()
        window.assert_called_once()
        program = Path(updater.__file__).read_text()
        self.assertTrue(care._window_there(self.state / "commands"))
        self.assertIn("care.disk_list(", program)           # by this the page's server knows such a program

    def test_the_agent_is_started_until_a_look_takes_the_wish(self):
        """Also one that the person has switched off in Login Items: its file is there and it is not loaded."""
        self.answers = {"launchctl print": (113, b"")}
        self.assertTrue(care.write_agent(self.config))
        self.chosen()
        for kicks in (3, 1000):
            with self.subTest(kicks=kicks):
                self.ran, self.waited, left = [], 0, [kicks]

                def sleep(seconds):
                    self.waited += seconds

                def run(command, limit=0):
                    if "kickstart" in str(command):
                        left[0] -= 1
                        if left[0] == 0:
                            os.unlink(self.state / care.REQUEST)
                    return self.run_program(command, limit)
                with mock.patch.object(care, "run", run), mock.patch.object(care.time, "sleep", sleep), mock.patch.object(care.time, "monotonic", lambda: self.waited):
                    self.assertEqual(self.main("copy")[0], 0)
                commands = [command[1] for command in self.ran]
                self.assertEqual(commands[:3], ["print", "bootstrap", "kickstart"])
                self.assertEqual(self.ran[2], ["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/kw.test.backup"])
                self.assertEqual(commands.count("kickstart"), 3 if kicks == 3 else 13)      # once at first, then every five seconds of a minute
                self.assertLess(self.waited, 70)
                self.assertEqual((self.state / care.REQUEST).exists(), kicks != 3)          # it lies there for the next look

    def test_a_later_wish_ends_the_earlier_ones_program(self):
        self.chosen()
        self.waited = 0

        def sleep(seconds):
            self.waited += seconds
            self.ask(0)         # of the window
        with mock.patch.object(care, "write_agent", return_value=True), mock.patch.object(care.time, "sleep", sleep), \
                mock.patch.object(care.time, "monotonic", lambda: self.waited):
            self.assertEqual(self.main("copy")[0], 0)
        self.assertEqual((self.waited, self.read(care.REQUEST)["id"]), (1, "a"))

    def test_wishes_at_the_same_moment(self):
        """Each is written whole, and the last one lies there. One that comes while a look takes the wish before it is left for the next look."""
        ctx, wishes, failed = store_copy.Context(self.state, self.config.clone), [], []

        def presses():
            try:
                for _ in range(4):
                    wishes.append(care._wish(self.config, ctx, None))
            except Exception as error:  # noqa: BLE001
                failed.append(error)
        threads = [threading.Thread(target=presses) for _ in range(6)]
        for thread in threads: thread.start()       # noqa: E701
        for thread in threads: thread.join()        # noqa: E701
        self.assertEqual((failed, len(wishes)), ([], 24))
        self.assertIn(self.read(care.REQUEST), wishes)
        later, write = [], care.write

        def writes(state, name, value):
            if name == care.OWN and not later:
                later.append(threading.Thread(target=presses))
                later[0].start()
                later[0].join(0.3)
            write(state, name, value)
        with mock.patch.object(care, "write", writes):
            care.take_request(self.state, {}, NOW)
        later[0].join()
        self.assertEqual((failed, self.read(care.REQUEST)), ([], wishes[-1]))

    def program(self, *words, **more):
        """The program itself, started by a shell in place of the server and, unlike there, in its group. For `Popen`."""
        environment = {**os.environ, **{name: str(value) for name, value in more.items()}}
        command = [sys.executable, "-B", "-c", STAND_IN, "disk", *words, "--clone", str(self.config.clone), "--state", str(self.state), "--plist", str(self.plist)]
        return {"args": ["/bin/sh", "-c", '"$@" & wait $!', "sh", *command], "env": environment, "cwd": Path(care.__file__).parent, "stdin": subprocess.DEVNULL,
                "stderr": subprocess.PIPE, "start_new_session": True}

    def test_nothing_but_the_line_is_printed(self):
        """launchctl, osacompile and codesign print something, and the program ends well also when nobody reads its line."""
        self.chosen()
        before = self.files()
        with subprocess.Popen(**self.program("copy", NO_APP=1), stdout=subprocess.PIPE) as server:
            self.assertEqual(server.communicate(timeout=120), (b'{"format": 1, "refused": "app_failed"}\n', b""))
        self.assertEqual((server.returncode, self.files()), (1, before))
        self.assertIn("osacompile", (self.home / "ran").read_text())
        with subprocess.Popen(**self.program("copy", TAKES=self.state / care.REQUEST), stdout=subprocess.PIPE) as server:
            printed, errors = server.communicate(timeout=120)
        self.assertEqual((server.wait(), printed.count(b"\n"), set(json.loads(printed)), errors), (0, 1, {"format", "id"}, b""))
        self.assertIn("launchctl kickstart", (self.home / "ran").read_text())
        self.assertIn("AGENT_LOADED", self.log.read_text())
        reads, writes = os.pipe()
        os.close(reads)
        with subprocess.Popen(**self.program("copy", TAKES=self.state / care.REQUEST), stdout=writes) as server:
            os.close(writes)
            self.assertEqual(server.communicate(timeout=120)[1], b"")
        self.assertEqual((server.returncode, (self.state / care.REQUEST).exists()), (0, False))

    def test_the_server_may_end_after_the_line(self):
        """The copy closes it, and launchd then kills what is left in its group. The program goes on until a look has taken the wish."""
        self.chosen()
        ran = self.home / "ran"

        def wait(what):
            end = time.monotonic() + 60
            while not what():
                self.assertLess(time.monotonic(), end, "nothing more came of the program")
                PAUSE(0.05)
        with subprocess.Popen(**self.program("copy"), stdout=subprocess.PIPE) as server:
            asked = json.loads(server.stdout.readline())
            self.assertEqual(asked["id"], self.read(care.REQUEST)["id"])
            pid = int(ran.read_text().split("\n")[0])
            self.addCleanup(lambda: alive(pid) and os.kill(pid, 9))
            os.killpg(server.pid, 9)
            self.assertEqual(server.communicate(timeout=60), (b"", b""))        # the end of the output, although the program goes on
        kicks = ran.read_text().count("kickstart")
        wait(lambda: ran.read_text().count("kickstart") > kicks + 1)
        os.unlink(self.state / care.REQUEST)
        wait(lambda: not alive(pid))


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class Window(Case):
    def setUp(self):
        super().setUp()
        self.found = [{"uuid": UUID, "name": DISK, "mount": "/Volumes/" + DISK, "format": "apfs", "encrypted": False, "free": 410 * 10 ** 9}]
        self.pressed, self.shown = [], []
        for patch in (mock.patch.object(care, "disks", lambda roots: [dict(disk) for disk in self.found]), mock.patch.object(care, "make_app", lambda: Path("app")),
                      mock.patch.object(care, "write_agent", self.agent_looks)):
            patch.start()
            self.addCleanup(patch.stop)

    def agent_looks(self, config, asked):
        self.clock = care.time.time()
        care.look(config, self.clock)
        return True

    def run_program(self, command, limit=0):
        if "osascript" not in str(command[0]) or "display notification" in " ".join(map(str, command)):
            return super().run_program(command, limit)
        script = [word for flag, word in zip(command, command[1:]) if flag == "-e"]
        self.shown.append(command[1 + 2 * len(script):])
        self.assertNotIn(DISK, "".join(script))
        answer = self.pressed.pop(0)
        return subprocess.CompletedProcess(command, 1 if answer is None else 0, (answer or "").encode() + b"\n", b"execution error: User canceled. (-128)")

    def files(self):
        return {path.name: path.read_bytes() for path in self.state.iterdir() if path.is_file()}

    def test_the_first_disk(self):
        self.pressed = [f"{DISK} — свободно 410 ГБ", "Продолжить", "Продолжить"]
        said = []
        self.assertEqual(care.disk_window(self.config, said.append), 0)
        self.assertEqual([given[0] for given in self.shown], [care.CHOOSE, care.NOT_ENCRYPTED.format(DISK), care.BEFORE_FIRST])
        self.assertEqual(self.copies(), 1)
        self.assertEqual(self.read("ops.json")["notice_after_days"], 2)
        self.assertIn("Последняя копия: ", said[-1])

    def test_cancel_at_each_window_changes_nothing(self):
        row, before = f"{DISK} — свободно 410 ГБ", self.files()
        for pressed in ([None], [row, None], [row, "Другой диск", None], [row, "Продолжить", None]):
            self.pressed = pressed
            self.assertEqual(care.disk_window(self.config, print), 0)
            self.assertEqual((self.pressed, self.files()), ([], before))
        self.found, self.pressed = [], ["Повторить", None]
        self.assertEqual(care.disk_window(self.config, print), 0)
        self.assertEqual((self.shown[-1][0], self.files()), (care.NO_DISK, before))

    def test_a_copy_now_and_a_graph_that_runs(self):
        self.chosen()
        self.copied(care.time.time() - HOUR)
        self.work["graph"] = True
        self.pressed = ["Сделать копию сейчас", "Закрыть"]
        self.assertEqual(care.disk_window(self.config, lambda line: None), 1)
        self.assertEqual(self.shown[0][1:], ["Закрыть", "Другой диск…", "Закрыть", "Сделать копию сейчас"])
        self.assertRegex(self.shown[1][0], r"^Копия пока не сделана: с \d+ [а-я]+, \d\d:\d\d работает граф\. Когда он закончит и страница Knowledge OS будет закрыта, копия сделается сама\.$")
        self.work["graph"] = False
        self.look((care.time.time() - NOW) / HOUR + 1)
        self.assertEqual(self.copies(), 1)          # as the window has said, though the last copy was only two hours old
        self.assertNotIn("disk", self.read("care-own.json")["answer"])

    def test_a_look_that_is_killed_ends_the_wait(self):
        for made in (False, True):          # the copy is a process of its own, and may have come to its end
            with self.subTest(made=made):
                self.chosen()
                self.copied(NOW - HOUR)
                self.waited, self.shown, self.pressed = 0, [], ["Сделать копию сейчас", *([] if made else ["Закрыть"])]

                def killed(config, asked):
                    (self.state / care.REQUEST).unlink()
                    if made:
                        self.copied(NOW)

                def sleep(seconds):
                    self.waited += seconds
                    self.assertLess(self.waited, 600, "the window waits for good")
                with mock.patch.object(care, "write_agent", killed), mock.patch.object(care.time, "sleep", sleep), \
                        mock.patch.object(care.time, "monotonic", lambda: self.waited):
                    self.assertEqual(care.disk_window(self.config, lambda line: None), 0 if made else 1)
                self.assertEqual([given[0] for given in self.shown[1:]], [] if made else ["Копия пока не сделана: последняя попытка прервалась. Она повторится сама."])

    def test_a_copy_that_lies_elsewhere_does_not_end_the_wait_as_made(self):
        """The look was killed, the chosen disk has no copy yet, and an update's went into the former folder."""
        self.chosen(ready=False)
        self.waited, self.pressed = 0, ["Сделать копию сейчас", "Закрыть"]

        def killed(config, asked):
            (self.state / care.REQUEST).unlink()
            self.copied(NOW)

        def sleep(seconds):
            self.waited += seconds
        with mock.patch.object(care, "write_agent", killed), mock.patch.object(care.time, "sleep", sleep), mock.patch.object(care.time, "monotonic", lambda: self.waited):
            self.assertEqual(care.disk_window(self.config, lambda line: None), 1)
        self.assertIn("последняя попытка прервалась", self.shown[-1][0])

    def test_a_button_pressed_while_the_schedule_makes_its_copy(self):
        """The look comes half a minute later and holds the lock for five more, and launchd starts no second one until it has ended."""
        row = f"{DISK} — свободно 410 ГБ"
        for pressed, copies in ((["Сделать копию сейчас"], 0), (["Другой диск…", row, "Продолжить"], 1)):
            with self.subTest(pressed=pressed):
                self.chosen()
                self.write("care-own.json", {**self.read("care-own.json"), "disk": {**self.read("care-own.json")["disk"], "uuid": OTHER}})
                self.copied(NOW - 21 * HOUR)
                self.said, self.shown, self.pressed, self.waited, self.passed, self.clock = [], [], list(pressed), 0, 0, NOW
                care._answered().parent.mkdir(parents=True, exist_ok=True)
                care._answered().touch()
                own, at_work = care.alone(self.state), [None, True, False]

                def sleep(seconds):
                    self.waited += seconds
                    self.assertLess(self.waited, 900, "the window waits for good")
                    if self.waited > 30 and at_work[0] is None:
                        at_work.pop(0)
                        self.assertTrue(own.__enter__())
                    if self.waited > 330 and at_work[0]:
                        at_work.pop(0)
                        self.copied(NOW + 330)
                        own.__exit__(None, None, None)

                def run(command, limit=0):
                    if "kickstart" in str(command) and at_work[0] is False:
                        care.look(self.config, NOW + self.waited)
                    return self.run_program(command, limit)
                with mock.patch.object(care, "write_agent", return_value=False), mock.patch.object(care, "run", run), mock.patch.object(care.time, "sleep", sleep), \
                        mock.patch.object(care.time, "monotonic", lambda: self.waited), mock.patch.object(care.time, "time", lambda: NOW + self.waited):
                    self.assertEqual(care.disk_window(self.config, lambda line: None), 0)
                self.assertEqual((self.pressed, self.copies()), ([], copies))

    def test_a_button_pressed_while_a_chosen_disk_still_waits(self):
        """The window has named that disk, so the copy goes there: a former disk's copy was at work, or macOS had not started the look."""
        second = self.disk("Второй", OTHER)
        self.volumes["disk6s1"] = volume(OTHER, "/Volumes/Второй")
        for former in (True, False):
            with self.subTest(former=former):
                for name in ("care-own.json", "care.json", "last-copy.json"):
                    (self.state / name).unlink(missing_ok=True)
                if former:
                    self.chosen()
                    self.copied(NOW - HOUR)
                self.write("care-request.json", {"id": "b", "at": care.stamp(NOW - 60), "disk": second})
                self.said, self.shown, self.pressed = [], [], ["Сделать копию сейчас"]
                self.assertEqual(care.disk_window(self.config, lambda line: None), 0)
                self.assertIn("Второй", self.shown[0][0])
                self.assertEqual([words[:3] for words in self.said], [["setup", "--backups", second["folder"]], ["store", "backup", "--auto"]])
                self.assertEqual(self.read("care-own.json")["disk"]["uuid"], OTHER)

    def test_the_former_disks_copy_is_no_answer_for_the_new_one(self):
        """That copy came to its end after its look was cut, and macOS starts no look for the disk that was chosen since."""
        row = f"{DISK} — свободно 410 ГБ"
        for pressed in (["Другой диск…", row, "Продолжить", "Закрыть"], ["Сделать копию сейчас", "Закрыть"]):
            with self.subTest(pressed=pressed):
                self.chosen(closing=care.stamp(NOW - HOUR))
                own = self.read("care-own.json")
                self.write("care-own.json", {**own, "disk": {**own["disk"], "uuid": OTHER}})
                self.copied(NOW - HOUR / 2)
                if pressed[0] == "Сделать копию сейчас":
                    self.write("care-request.json", {"id": "b", "at": care.stamp(NOW - 60), "disk": self.disk()})
                self.shown, self.pressed, self.waited = [], list(pressed), 0
                care._answered().parent.mkdir(parents=True, exist_ok=True)
                care._answered().touch()

                def sleep(seconds):
                    self.waited += seconds
                    self.assertLess(self.waited, 900, "the window waits for good")
                with mock.patch.object(care, "write_agent", return_value=False), mock.patch.object(care.time, "sleep", sleep), \
                        mock.patch.object(care.time, "monotonic", lambda: self.waited):
                    self.assertEqual(care.disk_window(self.config, lambda line: None), 1)
                self.assertIn(care.NOT_STARTED, self.shown[-1][0])

    def test_the_page_asks_after_the_window(self):
        """Its wish has taken the place of the window's, and what it was answered holds for both. When its look was killed too, that is said."""
        for killed in (False, True):
            with self.subTest(killed=killed):
                self.chosen(answer={"id": "old", "cause": None, "reason": None, "since": None, "copied": True})
                self.copied(NOW - HOUR)
                self.waited, self.passed, self.shown, self.pressed = 0, 0, [], ["Другой диск…", f"{DISK} — свободно 410 ГБ", "Продолжить", "Продолжить", "Закрыть"]
                self.work["graph"] = True

                def page(config, asked):
                    care._wish(self.config, store_copy.Context(self.state, self.config.clone), None)
                    self.assertEqual(self.read(care.REQUEST)["disk"]["uuid"], UUID)
                    with mock.patch.object(care, "probe", side_effect=Killed if killed else self.probe), suppress(Killed):
                        self.look(0)

                def sleep(seconds):
                    self.waited += seconds
                    self.assertLess(self.waited, 600, "the window waits for good")
                with mock.patch.object(care, "write_agent", page), mock.patch.object(care.time, "sleep", sleep), \
                        mock.patch.object(care.time, "monotonic", lambda: self.waited):
                    self.assertEqual(care.disk_window(self.config, lambda line: None), 1)
                self.assertRegex(self.shown[-1][0], "последняя попытка прервалась" if killed else "работает граф")

    def test_macos_is_said_to_ask_only_when_it_will(self):
        """It asks once for the one app, whichever installation is first."""
        self.probes = [{"cause": "no_room"}]
        row = f"{DISK} — свободно 410 ГБ"
        self.pressed = [row, "Продолжить", "Продолжить", "Закрыть"]
        care.disk_window(self.config, lambda line: None)
        self.pressed, self.shown = ["Другой диск…", row, "Продолжить", "Закрыть"], []
        care.disk_window(self.config, lambda line: None)
        self.assertNotIn(care.BEFORE_FIRST, [given[0] for given in self.shown])

    def test_a_window_that_macos_does_not_show(self):
        """That is no person who cancels: it is said, and nothing is changed."""
        before, said = self.files(), []
        with mock.patch.object(care, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"execution error: No user interaction allowed. (-1713)")):
            self.assertEqual(care.disk_window(self.config, said.append), 1)
        self.assertIn("window_failed", said[-1])
        self.assertEqual(self.files(), before)

    def test_a_disk_after_the_first_copy(self):
        """macOS has had its answer and does not ask again, so nothing says that it will."""
        self.look(0)
        self.assertFalse(care._answered().exists())
        self.chosen()
        self.look(21)
        self.said = []
        self.pressed = ["Другой диск…", f"{DISK} — свободно 410 ГБ", "Продолжить"]
        self.assertEqual(care.disk_window(self.config, lambda line: None), 0)
        self.assertEqual((self.pressed, self.copies()), ([], 1))


if __name__ == "__main__":
    unittest.main()
