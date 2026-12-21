"""SPEC-096 amendment (m), T-127, the two criteria that need Docker and the pinned image (skipped without): AC-45 (d), one note run on the real
runner, broker and `dsh` worker against a loopback stub that answers 401, and AC-50 (b), the server's death as `GraphRun.ts` starts the command.

No request leaves the machine and nothing is spent: the provider is replaced by a stub on loopback (the recipient is `free`, so the broker reserves
0), the key is an invented value in an invented variable. Every container and volume is counted by the label the graph itself puts on it,
`knowledge-os.harness.instance`, whose value is the digest of this test's own store folder, so nothing of anyone else is listed, touched or
counted; what a test leaves is removed by that label at its end."""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from harness_support import stand  # noqa: F401  (the stand fixture of the route tests)
from test_extraction_cli import CID, URL, last, run

from kos_graph.harness import pins, runner as runner_mod

REPO = Path(__file__).resolve().parents[3]
SRC = str(Path(__file__).resolve().parents[1] / "src")
TESTS = str(Path(__file__).resolve().parent)
PIPELINE = REPO / "apps" / "mdfy-pipeline"
INSTANCE_LABEL = "knowledge-os.harness.instance"
INVENTED_KEY = "sk-t127-invented-" + "0123456789abcdef" * 2
BODY = b'{"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}'


def docker_ready():
    """Docker answers and the pinned image is here, by the runner's own check (T-389: a refused connection is asked again, so a momentary
    refusal does not skip the live tests)."""
    if not shutil.which("docker"):
        return False
    try:
        runner_mod.check_runtime()
    except runner_mod.InfraError:
        return False
    return True


needs_docker = pytest.mark.skipif(not docker_ready(), reason="no Docker or the pinned image is absent")


def instance_of(folder):
    return hashlib.sha256(str(Path(folder).resolve()).encode()).hexdigest()[:16]


def listing(instance):
    """`(containers, volumes)` carrying this test's own instance label: names, and a container's state."""
    label = f"label={INSTANCE_LABEL}={instance}"
    c = subprocess.run(["docker", "ps", "-a", "--filter", label, "--format", "{{.Names}}|{{.State}}"], capture_output=True, text=True, timeout=30).stdout.split()
    v = subprocess.run(["docker", "volume", "ls", "-q", "--filter", label], capture_output=True, text=True, timeout=30).stdout.split()
    return c, v


def remove_own(instance):
    """The end of a test: removes what carries its own label and nothing else."""
    containers, volumes = listing(instance)
    for entry in containers:
        subprocess.run(["docker", "rm", "--force", entry.split("|")[0]], capture_output=True, timeout=30)
    for name in volumes:
        subprocess.run(["docker", "volume", "rm", "--force", name], capture_output=True, timeout=30)


def stub(status, delay=0, times=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.server.times.append(time.time())
            if times is not None:
                with open(times, "a") as handle:
                    handle.write(f"{time.time():.3f}\n")
            time.sleep(delay)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.times = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def recipient_of(server):
    return {"provider": "refusing_stub", "scheme": "http", "host": "127.0.0.1", "port": server.server_address[1], "path": "/v1/messages",
            "model": pins.MODEL, "upstream_pin": False, "session_header": None, "settled_cost": ["cost"], "drawn_allowance": None, "free": True}


# ---- AC-45 (d): one note run, the real runner, broker and worker, the stub answering 401

@needs_docker
def test_45_d_a_refused_key_ends_a_real_note_run_after_one_request_and_leaves_no_container_or_volume(stand, capsys, monkeypatch):  # noqa: F811
    from conftest import REAL_SWEEPER
    from kos_graph.store import Store
    lake, data, tmp = stand
    instance = instance_of(data)
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    monkeypatch.setenv("INVENTED_KEY_VAR", INVENTED_KEY)
    monkeypatch.setattr(runner_mod, "sweep_leftovers", REAL_SWEEPER)
    upstream = stub(401)
    recipient = recipient_of(upstream)
    real = runner_mod.run_attempt

    def attempt(spec):
        spec.recipient = recipient
        return real(spec)
    monkeypatch.setattr(runner_mod, "run_attempt", attempt)
    try:
        code, out, err = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.30", "--content-id", CID,
                              "--today", "2027-02-01"], lake, capsys)
        assert len(upstream.times) == 1                                                  # one request, not 18
        rows = Store.open(data, write=False).q("SELECT stage, attempt, outcome, reason FROM run_harness_attempts")
        assert [(r["attempt"], r["outcome"], r["reason"]) for r in rows] == [(1, "no_output", "harness_key_refused")]
        assert err.count("[HARNESS_BROKER_REFUSED]") == 1 and "reason=key_refused status=401 permanent=true" in err
        outcomes = [row for row in err.splitlines() if "[HARNESS_MODEL_OUTCOME]" in row]
        assert len(outcomes) == 1 and " status=401 " in outcomes[0]
        assert "NOTE_RUN_FINISHED" in err and "result=not_done reason=harness_key_refused" in err
        assert code == 7 and last(out)["harness_cost_usd"] == 0
        for secret in (INVENTED_KEY, INVENTED_KEY[:4], INVENTED_KEY[:6], INVENTED_KEY[:8]):
            assert secret not in err and secret not in out                                # the key and its first 4, 6 and 8 characters are in no line
        assert listing(instance) == ([], [])                                              # no container or volume of the run is left
    finally:
        upstream.shutdown()
        remove_own(instance)


# ---- AC-50 (b): the server killed, as `GraphRun.ts` starts the command

GRAPH_SCRIPT = textwrap.dedent('''
    import os, sys, threading, time
    sys.path.insert(0, %(tests)r)
    sys.path.append(%(src)r)
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from pathlib import Path
    from conftest import write_stand_models
    from harness_support import HARNESS_MODELS
    from test_extraction_cli import URL, CID, NoteLake
    from kos_graph import cli
    from kos_graph.harness import pins, runner

    work, times = Path(sys.argv[1]), sys.argv[2]
    os.environ["KOS_MODELS_CONFIG"] = write_stand_models(work, HARNESS_MODELS, "harness-models.toml")
    os.environ["KOS_GRAPH_CHECKING"] = "1"
    lake, data = NoteLake(), str(work / "s")
    assert cli.main(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], transport=lake) == 0
    assert cli.main(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], transport=lake) == 0
    del os.environ["KOS_GRAPH_CHECKING"]
    os.environ["INVENTED_KEY_VAR"] = %(key)r


    class Failing(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            with open(times, "a") as handle:
                handle.write(f"{time.time():.3f}\\n")
            time.sleep(3)
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            body = b'{"type":"error","error":{"type":"api_error","message":"stub"}}'
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Failing)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    recipient = {"provider": "failing_stub", "scheme": "http", "host": "127.0.0.1", "port": upstream.server_address[1], "path": "/v1/messages",
                 "model": pins.MODEL, "upstream_pin": False, "session_header": None, "settled_cost": ["cost"], "drawn_allowance": None, "free": True}
    real = runner.run_attempt


    def attempt(spec):
        spec.recipient = recipient
        return real(spec)


    runner.run_attempt = attempt
    code = cli.main(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.15", "--content-id", CID,
                     "--today", "2027-02-01"], transport=lake)
    sys.exit(code)
''') % {"tests": TESTS, "src": SRC, "key": INVENTED_KEY}

# The server's way of starting the graph (`GraphRun.ts`): a Node parent, `spawn`, detached, stdin a pipe the parent holds, stdout and stderr piped and read.
PARENT_JS = textwrap.dedent('''
    import { spawn } from "node:child_process"
    import { createWriteStream } from "node:fs"
    const [out, cwd, hostPipe, ...cmd] = process.argv.slice(2)
    const sink = createWriteStream(out)
    const env = { ...process.env }
    if (hostPipe === "1") env.KOS_GRAPH_HOST_PIPE = "1"
    else delete env.KOS_GRAPH_HOST_PIPE
    const child = spawn(cmd[0], cmd.slice(1), { cwd, detached: true, env, stdio: ["pipe", "pipe", "pipe"] })
    child.stdout.on("data", (d) => sink.write(d))
    child.stderr.on("data", (d) => sink.write(d))
    console.log(`child ${child.pid}`)
''')


def node_binary():
    found = shutil.which("node")
    if found:
        return found
    versions = Path.home() / ".nvm" / "versions" / "node"
    candidates = sorted(versions.glob("*/bin/node")) if versions.exists() else []
    return str(candidates[-1]) if candidates else None


needs_node = pytest.mark.skipif(node_binary() is None or shutil.which("uv") is None, reason="no node or no uv")


def processes_of(marker):
    """The pids of the processes whose command line holds `marker` (the test's own folder)."""
    found = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True).stdout.split()
    return [int(p) for p in found if int(p) != os.getpid()]


def server_death(tmp_path, host_pipe):
    """Starts the command as the server does, kills the Node parent once pass 1's containers run and the stub has seen a request, and records what
    happens: `{"kill": t, "requests": [seconds after the kill], "process_gone": s, "containers_gone": s, "volumes_gone": s}` (None: not within the watch)."""
    work, times = tmp_path / "work", tmp_path / "requests"
    work.mkdir()
    times.write_text("")
    script, parent = tmp_path / "graph_script.py", tmp_path / "parent.mjs"
    script.write_text(GRAPH_SCRIPT)
    parent.write_text(PARENT_JS)
    instance = instance_of(work / "s")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([os.environ.get("PYTHONPATH") or SRC, TESTS]), "PYTHONDONTWRITEBYTECODE": "1"}
    command = [node_binary(), str(parent), str(tmp_path / "child.log"), str(PIPELINE), "1" if host_pipe else "0",
               "uv", "run", "--locked", "--no-sync", "--no-env-file", "python", "-B", str(script), str(work), str(times)]
    holder = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, text=True, start_new_session=True)
    marker = str(script)
    result = {}
    try:
        child = int(holder.stdout.readline().split()[1])
        began = time.monotonic()
        while time.monotonic() - began < 240:
            if times.read_text().split():                                             # a request at the stub: pass 1's broker and worker run
                break
            time.sleep(1)
        else:
            pytest.fail("pass 1 never reached the stub")
        time.sleep(1)
        killed = time.time()
        os.kill(holder.pid, signal.SIGKILL)                                           # the server dies without a word
        holder.wait()
        watch_end = time.monotonic() + (45 if host_pipe else 22)
        gone = {"process": None, "containers": None, "volumes": None}
        while time.monotonic() < watch_end:
            now = time.time() - killed
            containers, volumes = listing(instance)
            if gone["process"] is None and not processes_of(marker):
                gone["process"] = now
            if gone["containers"] is None and not [c for c in containers if c.endswith("|running")]:
                gone["containers"] = now
            if gone["volumes"] is None and not volumes and gone["containers"] is not None:
                gone["volumes"] = now
            if host_pipe and all(v is not None for v in gone.values()):
                break
            time.sleep(1)
        requests = [round(float(t) - killed, 1) for t in times.read_text().split() if float(t) > killed]
        result = {"requests_after_kill": requests, "last_request": max(requests, default=0), **{f"{k}_gone": v for k, v in gone.items()}}
        (tmp_path / "measured.json").write_text(json.dumps(result))
        print("T127 measured (seconds after the kill):", json.dumps(result), file=sys.stderr)
    finally:
        for pid in processes_of(marker):                                              # this test's own graph process, when it is still there
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        end = time.monotonic() + 40
        while time.monotonic() < end and processes_of(marker):
            time.sleep(1)
        for pid in processes_of(marker):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        remove_own(instance)
        if holder.poll() is None:
            holder.kill()
    return result


@needs_docker
@needs_node
def test_50_b_the_servers_death_stops_the_paid_requests_within_15_seconds_and_the_graph_within_30(tmp_path):
    measured = server_death(tmp_path, host_pipe=True)
    assert measured["last_request"] <= 15, measured                                   # no request reaches the stub later than 15 s after the kill
    assert measured["containers_gone"] is not None and measured["containers_gone"] <= 30, measured
    assert measured["process_gone"] is not None and measured["process_gone"] <= 30, measured
    assert measured["volumes_gone"] is not None and measured["volumes_gone"] <= 30, measured


@needs_docker
@needs_node
def test_50_b_without_the_variable_the_requests_go_on_after_the_servers_death(tmp_path):
    measured = server_death(tmp_path, host_pipe=False)
    assert measured["last_request"] > 15, measured                                    # the failing-first case: nothing ends the run
