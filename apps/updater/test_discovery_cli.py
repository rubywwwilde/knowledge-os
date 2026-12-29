"""The local discovery command and its stdio protocol, in disposable homes only."""
import contextlib
import io
import json
import os
import select
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import discovery
import discovery_mcp
import legacy_upgrade


COMMAND = Path(__file__).resolve().with_name("Upgrade.command")
START = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize",
     "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "fixture", "version": "1"},
                "capabilities": {}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
]


def call(identifier, name="list_installations", **params):
    return {"jsonrpc": "2.0", "id": identifier, "method": "tools/call", "params": {"name": name, **params}}


class DiscoveryCommand(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.agents = self.home / "Library" / "LaunchAgents"
        self.agents.mkdir(parents=True)
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "KWIZ_PYTHON": sys.executable}

    def invoke(self, *args, stdin=""):
        return subprocess.run([str(COMMAND), *args], input=stdin, capture_output=True, env=self.env,
                              encoding="utf-8", timeout=20)

    def mcp(self, *frames):
        lines = [frame if isinstance(frame, str) else json.dumps(frame) for frame in frames]
        process = self.invoke("--mcp", stdin="\n".join(lines) + "\n")
        self.assertEqual(process.returncode, 0, process.stderr)
        return [json.loads(line) for line in process.stdout.splitlines()], process.stderr

    def test_selection_is_explicit_and_modes_do_not_mix(self):
        path = str(self.agents / "choice.plist")
        for args in (["--li"], ["--mc"], ["--list", "--list"], ["--mcp", "--mcp"],
                     ["--list", "--mcp"], ["--list", "--plist", path], ["--plist=" + path, "--mcp"],
                     ["--plist", path, "--plist=" + path]):
            with self.subTest(args=args), patch.object(sys, "argv", [str(COMMAND), *args]), \
                    contextlib.redirect_stderr(io.StringIO()), patch.object(discovery, "inventory") as reader, \
                    patch.object(legacy_upgrade, "upgrade") as upgrade, patch.object(discovery_mcp, "serve") as serve:
                with self.assertRaises(SystemExit) as caught:
                    legacy_upgrade.main()
                self.assertEqual(caught.exception.code, 2)
                upgrade.assert_not_called()
                reader.assert_not_called()
                serve.assert_not_called()

    def test_even_one_result_is_only_printed_and_never_locked(self):
        inventory = {"operationId": "one", "installations": [{"plist": "Моя копия.plist"}]}
        output = io.StringIO()
        with patch.object(sys, "argv", [str(COMMAND), "--list"]), contextlib.redirect_stdout(output), \
                patch.object(discovery, "inventory", return_value=inventory), \
                patch.object(legacy_upgrade.fcntl, "flock") as lock, patch.object(legacy_upgrade, "upgrade") as upgrade:
            self.assertEqual(legacy_upgrade.main(), 0)
        self.assertIn("Моя копия", output.getvalue())
        self.assertIn('\n  "installations"', output.getvalue())
        self.assertEqual(json.loads(output.getvalue()), inventory)
        lock.assert_not_called()
        upgrade.assert_not_called()

    def test_empty_home_matches_stdio_with_fresh_operation_ids(self):
        cli = self.invoke("--list")
        self.assertEqual(cli.returncode, 0, cli.stderr)
        expected = json.loads(cli.stdout)
        self.assertEqual(expected["installations"], [])
        self.assertTrue(expected["scope"])
        self.assertEqual(expected["skippedErrors"], 0)
        cli_id = expected.pop("operationId")
        self.assertIn(cli_id, cli.stderr)
        responses, log = self.mcp(*START, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                                  call(3, arguments={}), call(4))
        self.assertEqual([r["id"] for r in responses], [1, 2, 3, 4])
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-06-18")
        tools = responses[1]["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["list_installations"])
        self.assertIn("LaunchAgents", tools[0]["description"])
        self.assertTrue(tools[0]["annotations"]["readOnlyHint"])
        self.assertFalse(tools[0]["inputSchema"]["additionalProperties"])
        seen = {cli_id}
        for response in responses[2:]:
            result = response["result"]
            self.assertFalse(result["isError"])
            data = result["structuredContent"]
            self.assertEqual(json.loads(result["content"][0]["text"]), data)
            identifier = data.pop("operationId")
            self.assertNotIn(identifier, seen)
            self.assertIn(identifier, log)
            seen.add(identifier)
            self.assertEqual(data, expected)
        self.assertEqual(list(self.home.rglob("*")), [self.agents.parent, self.agents])

    def test_same_stdio_session_reads_again_before_eof(self):
        with subprocess.Popen([str(COMMAND), "--mcp"], env=self.env, encoding="utf-8",
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            def send(frame):
                print(json.dumps(frame), file=process.stdin, flush=True)
                if "id" in frame:
                    self.assertTrue(select.select([process.stdout], [], [], 10)[0], "missing MCP reply")
                    reply = json.loads(process.stdout.readline())
                    self.assertEqual(reply["id"], frame["id"])
                    return reply["result"]

            try:
                for frame in START:
                    send(frame)
                first = send(call(2, arguments={}))["structuredContent"]
                (self.agents / "private-marker.plist").write_bytes(b"private-marker")
                second = send(call(3, arguments={}))["structuredContent"]
                tail, log = process.communicate(timeout=10)
            finally:
                if process.poll() is None:
                    process.kill()
        self.assertEqual(process.returncode, 0)
        self.assertEqual(tail, "")
        self.assertEqual((first["skippedErrors"], second["skippedErrors"]), (0, 1))
        self.assertNotIn("private-marker", log + json.dumps(second))
        for identifier, data in [(2, first), (3, second)]:
            self.assertIn(f"operation_id={data['operationId']} request_id={identifier} outcome=ok", log)

    def test_rejections_do_not_echo_input_or_call_discovery(self):
        sentinel = "private-marker"
        responses, log = self.mcp(call(0), *START, "{", "null", call(2, arguments={"path": sentinel}),
                                  call(3, "upgrade", arguments={"plist": sentinel}), call(4, arguments=None),
                                  call(5, path=sentinel), call(6, arguments=[]),
                                  {"jsonrpc": "2.0", "id": 7, "method": "upgrade"},
                                  {"jsonrpc": "2.0", "id": 8, "method": "ping"})
        self.assertEqual([r["error"]["code"] for r in responses if "error" in r],
                         [-32002, -32700, -32600, -32602, -32602, -32602, -32602, -32602, -32601])
        for response in responses:
            if "error" in response:
                self.assertIn(response["error"]["data"]["operationId"], log)
        self.assertEqual(responses[-1]["result"], {})
        self.assertNotIn(sentinel, log + json.dumps(responses))
        self.assertNotIn("DISCOVERY_STARTED", log)

    def test_ambiguous_json_cannot_override_parameters(self):
        duplicate = ('{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_installations",'
                     '"arguments":{"path":"private-marker"},"arguments":{}}}')
        responses, log = self.mcp(*START, duplicate, "NaN")
        self.assertEqual([r["error"]["code"] for r in responses[1:]], [-32700, -32700])
        self.assertNotIn("private-marker", log + json.dumps(responses))
        self.assertNotIn("DISCOVERY_STARTED", log)

    def test_unreadable_directory_is_an_error_on_both_interfaces(self):
        self.agents.rmdir()
        self.agents.write_bytes(b"private-marker")
        cli = self.invoke("--list")
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(cli.stdout, "")
        self.assertIn("launch_agents_unreadable", cli.stderr)
        responses, log = self.mcp(*START, call("list", arguments={}))
        self.assertEqual(responses[-1]["id"], "list")
        result = responses[-1]["result"]
        self.assertTrue(result["isError"])
        data = result["structuredContent"]
        self.assertEqual(data["error"], "launch_agents_unreadable")
        self.assertIn(data["operationId"], log)
        self.assertNotIn("private-marker", log + cli.stderr + json.dumps(responses))
