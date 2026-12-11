"""The fault variable in a real process: the command exits at the chosen write, and the next run completes the entry."""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from fakelake import FakeLake
from helpers import batch, person, role_claim

SRC = Path(__file__).resolve().parents[1] / "src"


def serve(lake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_DELETE(self):
            self.send_response(204)
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if "id" not in body:
                self.send_response(202)
                self.end_headers()
                return
            if body["method"] == "initialize":
                result = {"protocolVersion": "2025-06-18", "capabilities": {}}
            else:
                p = body["params"]
                try:
                    out = lake.call(p["name"], p["arguments"])
                    result = {"content": [{"type": "text", "text": json.dumps(out)}], "structuredContent": out}
                except Exception as e:
                    result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
            raw = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("mcp-session-id", "S")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def kg(args, fault=None):
    env = {k: v for k, v in os.environ.items() if k != "KOS_GRAPH_FAULT"}
    env["PYTHONPATH"] = str(SRC)
    if fault:
        env["KOS_GRAPH_FAULT"] = fault
    return subprocess.run([sys.executable, "-B", "-m", "kos_graph", *args], capture_output=True, text=True, env=env)


@pytest.mark.parametrize("fault,found", [("exit:after_object:2", "by_name"), ("exit:after_value:30", "by_id")])
def test_a_process_that_dies_is_completed_by_the_next_run(tmp_path, fault, found):
    lake = FakeLake()
    srv = serve(lake)
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/mcp"
        data = str(tmp_path / "s")
        assert kg(["lake", "mark-test", "--url", url, "--data", data, "--new-empty-lake"]).returncode == 0
        claims = tmp_path / "c.jsonl"
        claims.write_text("".join(json.dumps(batch(f"f{i}", f"t{i}", [role_claim("p1", f"role{i}", f"Ann is role{i}.")],
                                                   [person()], document_date=f"2026-0{i + 1}-01")) + "\n" for i in range(3)))
        common = ["enter", "--url", url, "--data", data, "--test-lake", "--claims", str(claims), "--today", "2026-11-09"]
        died = kg(common, fault)
        assert died.returncode == 70 and "[FAULT_ARMED]" in died.stderr and "[FAULT_FIRED]" in died.stderr
        assert "reason=test_setting" in died.stderr and "error_class=-" in died.stderr
        done = kg(common)
        assert done.returncode == 0, done.stderr[-500:]
        assert "[ASSERTION_RESUMED]" in done.stderr and f"found={found}" in done.stderr
        summary = json.loads(done.stdout.strip().splitlines()[-1])
        again = kg(common)
        assert json.loads(again.stdout.strip().splitlines()[-1])["assertions_known"] == 3
        names = [o["name"] for o in lake.objs.values() if " · Role:" in o["name"]]
        assert len(names) == 3 and len({n[:16] for n in names}) == 3
        for o in lake.objs.values():
            if " · Role:" in o["name"]:
                values = lake.t_get_object(o["id"])["properties"]
                assert all(len(p["values"]) <= 1 for p in values)
        assert summary["resumed"] == 1
    finally:
        srv.shutdown()
