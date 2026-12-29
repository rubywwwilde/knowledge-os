"""Synthetic LaunchAgents and checkout metadata. Never query the host's services."""
import contextlib
import io
import json
import os
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import discovery


def result(out="", code=0):
    return subprocess.CompletedProcess([], code, out, "private-marker")


class Inventory(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.dict(os.environ, HOME=str(self.home)))
        self.agents = self.home / "Library/LaunchAgents"
        self.agents.mkdir(parents=True)
        self.path = self.agents / "independent filename.plist"
        self.root = self.home / "another folder"
        entry = self.root / "apps/server/src/main.ts"
        entry.parent.mkdir(parents=True)
        entry.touch()
        (self.root / "package.json").write_text('{"name":"knowledge-os"}')
        (self.root / "apps/server/package.json").write_text('{"name":"@knowledge-os/server"}')
        self.config = dict(Label="custom.application", WorkingDirectory=str(self.root),
                           ProgramArguments=["/bin/node", "apps/server/src/main.ts"],
                           EnvironmentVariables={"PORT": "12523", "DATA_DIR": "/private-marker"})
        self.log = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        self.run = stack.enter_context(patch.object(discovery, "_run"))
        self.run.return_value = result(code=113)

    def write(self):
        self.path.write_bytes(plistlib.dumps(self.config, fmt=plistlib.FMT_BINARY))

    def job(self):
        args = "".join(f"\t\t{arg}\n" for arg in self.config["ProgramArguments"])
        env = "".join(f"\t\t{k} => {v}\n" for k, v in self.config["EnvironmentVariables"].items())
        return (f"\tpath = {self.path}\n\targuments = {{\n{args}\t}}\n"
                f"\tworking directory = {self.config['WorkingDirectory']}\n"
                f"\tenvironment = {{\n{env}\t}}\n\tstate = running\n\tpid = 67\n")

    def row(self):
        self.write()
        data = discovery.inventory()
        self.assertNotIn("private-marker", json.dumps(data) + self.log.getvalue())
        self.assertEqual(data["skippedErrors"], 0)
        self.assertEqual(len(data["installations"]), 1)
        return data["installations"][0]

    def test_a_mac_without_git_is_not_asked_for_a_revision(self):
        """The stand-in `/usr/bin/git` would open a window for each installation in the list."""
        (self.root / ".git").mkdir()
        tools = self.home / "xcode-select"
        tools.write_text("#!/bin/sh\nexit 2\n")
        tools.chmod(0o755)
        with patch.object(discovery.bridge.store_copy, "XCODE_SELECT", str(tools), create=True):
            self.assertIsNone(discovery._revision(self.root))
            self.run.assert_not_called()

    def test_protected_direct_job_rechecked_not_offered_for_upgrade(self):
        self.config["EnvironmentVariables"]["KWIZ_PROFILE"] = "/private-marker"
        self.config["ProgramArguments"][-1] = str(self.root / "apps/server/src/main.ts")
        self.config["WorkingDirectory"] = str(self.home)
        self.write()
        original = self.path.read_bytes()
        self.run.side_effect = [result(self.job()), result("67\n"), result(code=113)]
        data = discovery.inventory()
        row = data["installations"][0]
        self.assertEqual(row, dict(plist=str(self.path), label="custom.application", checkout=str(self.root),
                                   port=12523, launchForm="direct", revision=None, pilotPatch=None,
                                   status="running", reason=None, pid=67, listenerPid=67))
        self.assertEqual(data["skippedErrors"], 0)
        for event in ("DISCOVERY_STARTED", "INSTALLATION_FOUND", "SERVICE_CHECKED", "DISCOVERY_FINISHED"):
            self.assertIn(f"[{event}] operation_id={data['operationId']}", self.log.getvalue())
        other = discovery.inventory()
        self.assertNotEqual(other["operationId"], data["operationId"])
        self.assertEqual(other["installations"][0]["status"], "inactive")
        self.assertNotIn("private-marker", json.dumps(data) + self.log.getvalue())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.run.call_count, 3)

    def test_managed_requires_the_direct_server_child(self):
        self.config["ProgramArguments"][:0] = ["/bin/python3.9", "/state/launcher.py", "--state", "/state", "--"]
        job = result(self.job())
        for command, status in [("67 /bin/node apps/server/src/main.ts", "running"),
                                ("32 /bin/node apps/server/src/main.ts", "unconfirmed"),
                                ("67 /bin/node private-marker", "unconfirmed")]:
            with self.subTest(command=command):
                self.run.side_effect = [job, result("88\n"), result("  " + command + "\n")]
                row = self.row()
                self.assertEqual(row["launchForm"], "managed")
                self.assertEqual(row["pid"], 67)
                self.assertEqual(row["status"], status)
                self.assertEqual(row["listenerPid"], 88 if status == "running" else None)
        self.run.side_effect = [job, result("67\n")]           # the launcher itself, with the page that says what it waits for
        row = self.row()
        self.assertEqual((row["status"], row["reason"], row["listenerPid"]), ("unconfirmed", "launcher_waits", None))

    def test_bad_or_missing_evidence_never_confirms_a_process(self):
        job = self.job()
        for outputs, status, reason in (
            ([result(code=113)], "inactive", "not_loaded"),
            ([result(job.replace("running", "not running").replace("\tpid = 67\n", ""))], "inactive", "idle"),
            ([result(code=1)], "unconfirmed", "service_query_failed"),
            ([subprocess.TimeoutExpired("private-marker", 5)], "unconfirmed", "service_query_failed"),
            ([result(job.replace(str(self.path), "/other"))], "unconfirmed", "service_mismatch"),
            ([result("\tprogram = /other\n" + job)], "unconfirmed", "service_mismatch"),
            ([result(job.replace(str(self.root), "/other"))], "unconfirmed", "service_mismatch"),
            ([result(job.replace("/bin/node", "/other/node"))], "unconfirmed", "service_mismatch"),
            ([result(job.replace("12523", "12524"))], "unconfirmed", "service_mismatch"),
            ([result(job.replace("private-marker", "other"))], "unconfirmed", "service_mismatch"),
            ([result(job.replace("running", "starting"))], "unconfirmed", "service_state_unknown"),
            ([result(job), result("32\n")], "unconfirmed", "listener_mismatch"),
            ([result(job), result("67\n32\n")], "unconfirmed", "listener_unconfirmed"),
            ([result(job), OSError("private-marker")], "unconfirmed", "listener_query_failed"),
        ):
            with self.subTest(reason=reason):
                self.run.side_effect = outputs
                row = self.row()
                self.assertEqual((row["status"], row["reason"], row["listenerPid"]), (status, reason, None))

    def test_only_the_server_and_both_package_identities_count(self):
        self.write()
        for file in ("package.json", "apps/server/package.json"):
            manifest = self.root / file
            original = manifest.read_bytes()
            manifest.write_text('{"name":"private-marker"}')
            self.assertEqual(discovery.inventory()["installations"], [])
            manifest.write_bytes(original)
        for args in (["/bin/node", "other.js"], ["/bin/bash", "apps/server/src/main.ts"],
                     ["/bin/python3", "/state/other.py", "--state", "/state", "--", *self.config["ProgramArguments"]]):
            self.config["ProgramArguments"] = args
            self.write()
            self.assertEqual(discovery.inventory()["installations"], [])
        self.run.assert_not_called()

    def test_bad_neighbors_are_isolated(self):
        self.write()
        (self.agents / "private-marker.plist").write_bytes(b"private-marker")
        (self.agents / "empty.plist").write_bytes(plistlib.dumps({}))
        (self.agents / "link.plist").symlink_to(self.path)
        os.mkfifo(self.agents / "pipe.plist")
        (self.agents / "large.plist").write_bytes(b"x" * (discovery.MAX_BYTES + 1))
        (self.agents / "ignored.txt").write_bytes(self.path.read_bytes())
        (self.agents / "invalid.plist").write_bytes(plistlib.dumps(dict(self.config, EnvironmentVariables={"PORT": "0"})))
        data = discovery.inventory()
        self.assertEqual([row["plist"] for row in data["installations"]], [str(self.path)])
        self.assertEqual(data["skippedErrors"], 6)
        self.assertNotIn("private-marker", json.dumps(data) + self.log.getvalue())

    def test_unowned_plist_and_redirected_directory(self):
        self.write()
        with patch.object(os, "getuid", return_value=-1):
            self.assertEqual(discovery.inventory()["skippedErrors"], 1)
        outside = self.home / "private-marker"
        self.agents.rename(outside)
        self.agents.symlink_to(outside)
        with self.assertRaisesRegex(discovery.DiscoveryError, "launch_agents_unreadable") as caught:
            discovery.inventory()
        self.assertIn(caught.exception.operation_id, self.log.getvalue())
        self.assertNotIn("private-marker", self.log.getvalue())
        self.run.assert_not_called()

    def test_own_head_only_without_inspecting_the_worktree_or_inheriting_git_overrides(self):
        # Minimal local HEAD and reference directories, with no commits, hooks or external repository.
        def git_dir(root, sha):
            git = root / ".git"
            (git / "refs/heads").mkdir(parents=True)
            (git / "objects").mkdir()
            (git / "HEAD").write_text("ref: refs/heads/main\n")
            (git / "refs/heads/main").write_text(sha + "\n")
            return git

        outside = git_dir(self.home, "a" * 40)
        trace = self.home / "git-trace"
        self.write()
        with patch.dict(os.environ, GIT_DIR=str(outside), GIT_TRACE=str(trace)), \
                patch.object(discovery, "_run", self.run_original):
            self.assertIsNone(discovery._revision(self.root))
            git_dir(self.root, "b" * 40)
            self.assertEqual(discovery._revision(self.root), "b" * 40)
        self.assertFalse(trace.exists())

    run_original = staticmethod(discovery._run)

    def test_pilot_requires_both_broker_digests(self):
        brokers = {name: discovery.bridge.digest(b"corrected") for name in discovery.bridge.BROKERS}
        for name in brokers:
            file = self.root / name
            file.parent.mkdir(parents=True)
            file.write_bytes(b"corrected")
        with patch.object(discovery.bridge, "BROKERS", brokers), \
                patch.object(discovery, "_revision", return_value=discovery.bridge.PILOT) as revision:
            self.assertTrue(self.row()["pilotPatch"])
            file.write_bytes(b"changed")
            self.assertFalse(self.row()["pilotPatch"])
            file.unlink()
            self.assertIsNone(self.row()["pilotPatch"])
            outside = self.home / "private-marker"
            file.parent.rename(outside)
            file.parent.symlink_to(outside)
            (outside / file.name).write_bytes(b"corrected")
            self.assertIsNone(self.row()["pilotPatch"])
            revision.return_value = "a" * 40
            self.assertIsNone(self.row()["pilotPatch"])
