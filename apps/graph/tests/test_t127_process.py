"""SPEC-096 amendment (m), T-127, AC-50 (a): `process --route harness` started as a process whose standard input is a pipe and whose environment has
`KOS_GRAPH_HOST_PIPE=1`, run against the fake `docker` (a Python script; no real container, no model, no key). While a pass runs, the pipe is
closed, as when the server that holds it dies: the process logs `HARNESS_HOST_GONE`, the pass ends `harness_cancelled`, its containers are removed
and the process ends by SIGTERM. Without the variable, closing standard input changes nothing."""

import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from fake_docker_py import SCRIPT

TESTS = str(Path(__file__).resolve().parent)
SRC = str(Path(__file__).resolve().parents[1] / "src")

PROCESS_SCRIPT = textwrap.dedent('''
    import os, sys
    sys.path.insert(0, %(tests)r)
    sys.path.append(%(src)r)       # after PYTHONPATH, which the tests set, so that a check against another tree's code is not overridden
    from conftest import write_stand_models
    from harness_support import HARNESS_MODELS
    from test_extraction_cli import URL, CID, NoteLake
    from kos_graph import cli
    from pathlib import Path

    work = Path(sys.argv[1])
    os.environ["KOS_MODELS_CONFIG"] = write_stand_models(work, HARNESS_MODELS, "harness-models.toml")
    os.environ["KOS_GRAPH_CHECKING"] = "1"
    lake, data = NoteLake(), str(work / "s")
    assert cli.main(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], transport=lake) == 0
    assert cli.main(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], transport=lake) == 0
    del os.environ["KOS_GRAPH_CHECKING"]
    os.environ["INVENTED_KEY_VAR"] = "sk-invented-t127-" + "0" * 24
    code = cli.main(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.5", "--content-id", CID,
                     "--today", "2027-02-01"], transport=lake)
    sys.exit(code)
''') % {"tests": TESTS, "src": SRC}


def start(tmp_path, host_pipe):
    folder = tmp_path / "bin"
    folder.mkdir()
    docker = folder / "docker"
    docker.write_text(SCRIPT.format(python=sys.executable))
    docker.chmod(0o755)
    log, pids, work = tmp_path / "docker.jsonl", tmp_path / "pids", tmp_path / "work"
    log.write_text("")
    pids.mkdir()
    work.mkdir()
    script = tmp_path / "process_script.py"
    script.write_text(PROCESS_SCRIPT)
    env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}", "FAKE_DOCKER_LOG": str(log), "FAKE_DOCKER_PIDS": str(pids),
           "FAKE_BROKER": "sleep", "FAKE_WORKER": "sleep", "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("KOS_GRAPH_HOST_PIPE", None)
    if host_pipe:
        env["KOS_GRAPH_HOST_PIPE"] = "1"
    out, err = open(tmp_path / "out.txt", "w"), open(tmp_path / "err.txt", "w")
    child = subprocess.Popen([sys.executable, "-B", str(script), str(work)], stdin=subprocess.PIPE, stdout=out, stderr=err, env=env, text=True)
    child.err_path = tmp_path / "err.txt"

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()]
    return child, calls


def wait_for(condition, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(.1)
    return False


def pass_in_hand(calls):
    return any(c["argv"][:1] == ["run"] and not c["name"].endswith(("-broker", "-setup")) for c in calls())


def test_50_a_with_the_variable_closing_the_pipe_ends_the_pass_cancelled_removes_its_containers_and_ends_the_process_by_sigterm(tmp_path):
    child, calls = start(tmp_path, True)
    try:
        assert wait_for(lambda: pass_in_hand(calls), 60), "the pass never started"
        time.sleep(1.0)
        assert child.poll() is None                                       # the pipe is open: the pass goes on
        closed = time.monotonic()
        child.stdin.close()                                               # the server is gone
        child.wait(timeout=30)
        assert time.monotonic() - closed < 30 and child.returncode == -signal.SIGTERM
        err = child.err_path.read_text()
        assert "HARNESS_HOST_GONE" in err and "reason=harness_cancelled" in err
        removed = {c["name"] for c in calls() if c["argv"][:1] == ["rm"]}
        assert len(removed) == 2 and any(n.endswith("-broker") for n in removed)
        assert any(c["argv"][:2] == ["volume", "rm"] for c in calls())
        assert "NOTE_RUN_FINISHED" not in err                             # as at the server's own stop: no further write
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()


def test_50_a_without_the_variable_closing_standard_input_changes_nothing(tmp_path):
    child, calls = start(tmp_path, False)
    try:
        assert wait_for(lambda: pass_in_hand(calls), 60), "the pass never started"
        child.stdin.close()
        time.sleep(4)
        assert child.poll() is None                                       # still running its pass
        child.send_signal(signal.SIGTERM)                                 # this test's own end of it
        child.wait(timeout=30)
        assert "HARNESS_HOST_GONE" not in child.err_path.read_text()
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()
