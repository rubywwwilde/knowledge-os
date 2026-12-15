"""No Harness container or volume outlives the service that made it (SPEC-109, part C; AC-4 and AC-5). No Docker is used: the
broker runs as a local process on a temporary socket, and `docker` is a scripted stand-in."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from memory_os import harness_broker, harness_worker
from conftest import REAL_SWEEP_LEFTOVERS
from harness_support import FakePipe, fake_generate, good_worker_rows
from test_harness_broker_recipient import GO, SESSION



def control(seconds=30):
    return {"key": "k" * 8, "seconds": seconds, "session_id": SESSION, "tools": [], "limit": 1.0, "recipient": GO}


def start_broker(directory):
    """`harness_broker.py generation` as its own process, its socket in `directory`; the control line is written, stdin stays open."""
    code = ("from memory_os import harness_broker as broker; "
            f"broker.SOCKET = {os.path.join(directory, 'g.sock')!r}; "
            "broker._bootstrap(['generation'])")
    process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    process.stdin.write(json.dumps(control()).encode() + b"\n")
    process.stdin.flush()
    return process


def ready(process, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        line = process.stdout.readline()
        if line and json.loads(line).get("event") == "ready":
            return True
    return False


# AC-4 · C1 ------------------------------------------------------------------------------------------------------------------

def test_the_broker_serves_while_its_stdin_is_open_and_exits_at_its_end_of_file():
    with tempfile.TemporaryDirectory(prefix="hb") as directory:
        process = start_broker(directory)
        try:
            assert ready(process)
            time.sleep(1.0)
            assert process.poll() is None                      # still serving: the host's pipe is open
            closed = time.monotonic()
            process.stdin.close()                              # the host is gone
            process.wait(timeout=5)
            assert time.monotonic() - closed < 2.0             # long before its 30 s deadline
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def test_the_broker_ends_at_its_deadline_with_stdin_open_without_aborting():
    # T-153: the watch of stdin must not hold the interpreter's stdin lock when the broker ends on its own (its deadline)
    # while the host still keeps the pipe open, or Python aborts at shutdown (status -6, a crash report).
    with tempfile.TemporaryDirectory(prefix="hb") as directory:
        code = ("from memory_os import harness_broker as broker; "
                f"broker.SOCKET = {os.path.join(directory, 'g.sock')!r}; "
                "broker._bootstrap(['generation'])")
        process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE)
        try:
            process.stdin.write(json.dumps(control(seconds=2)).encode() + b"\n")
            process.stdin.flush()
            assert ready(process)
            assert process.wait(timeout=15) == 0
            assert b"Fatal Python error" not in process.stderr.read()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdin.close(), process.stdout.close(), process.stderr.close()


def test_the_host_keeps_the_brokers_stdin_open_and_closes_the_workers():
    with tempfile.TemporaryDirectory() as directory:
        script = Path(directory) / "child.sh"
        script.write_text("#!/bin/sh\ncat > /dev/null\necho '{\"event\":\"eof\"}'\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        held = harness_worker._Pipe(str(script), [], b"control\n", hold_stdin=True)
        plain = harness_worker._Pipe(str(script), [], b"prompt")
        try:
            deadline = time.monotonic() + 3
            seen = []
            while time.monotonic() < deadline and not seen:
                held.rows(wait=.05)
                seen = plain.rows(wait=.05)
            assert seen == [{"event": "eof"}]                  # the worker's stdin was closed after its payload
            assert not held.process.stdin.closed and held.rows(wait=.3) == []   # the broker's was not
        finally:
            held.close()
            plain.close()


def test_generate_starts_the_broker_on_a_held_pipe(monkeypatch):
    call = fake_generate(monkeypatch, good_worker_rows(), [])
    monkeypatch.setenv("MEMORY_OS_DSH_PILOT_CAP_USD", "1")
    call()
    broker = [pipe for pipe in FakePipe.made if pipe.broker]
    workers = [pipe for pipe in FakePipe.made if not pipe.broker]
    assert broker and broker[0].hold_stdin is True and workers and workers[0].hold_stdin is False


def test_the_worker_ends_by_its_own_clock(monkeypatch):
    """C1: with the service gone nothing closes the worker's pipe, so dsh runs under `timeout` with the call's seconds."""
    call = fake_generate(monkeypatch, good_worker_rows(), [])
    monkeypatch.setenv("MEMORY_OS_DSH_PILOT_CAP_USD", "1")
    call()
    [worker] = [pipe for pipe in FakePipe.made if not pipe.broker]
    [clock] = [arg for arg in worker.args if arg.startswith("KOS_WORKER_SECONDS=")]
    assert 1 <= int(clock.split("=")[1]) <= harness_worker.MAX_ATTEMPT_SECONDS + 1
    assert 'timeout -k 5 "$KOS_WORKER_SECONDS" dsh ' in harness_worker.WORKER


# AC-5 · C2 and C3 -----------------------------------------------------------------------------------------------------------

FAKE_DOCKER = """#!/bin/sh
echo "$*" >> "$CALLS"
case "$1 $2" in
  "ps --all") printf '%s\\n' "$CONTAINERS" ;;
  "volume ls") printf '%s\\n' "$VOLUMES" ;;
esac
exit 0
"""


@pytest.fixture
def docker(monkeypatch, tmp_path):
    fake = tmp_path / "docker"
    fake.write_text(FAKE_DOCKER)
    fake.chmod(0o755)
    calls = tmp_path / "calls"
    monkeypatch.setenv("CALLS", str(calls))
    monkeypatch.setattr(harness_worker, "sandbox_checked", lambda trace, layer="-": "unix:///fake.sock")
    monkeypatch.setattr(harness_worker, "_docker", lambda: str(fake))
    monkeypatch.setattr(harness_worker, "LABELS", None)
    return calls


def test_the_sweep_removes_this_instances_leftovers_of_another_start_and_nothing_else(docker, monkeypatch, tmp_path):
    instance, start = harness_worker.configure_labels(tmp_path)
    assert len(instance) == 16 and str(tmp_path) not in instance
    old, mine = "0123456789abcdef", start
    monkeypatch.setenv("CONTAINERS", "\n".join([
        f"mdfy-harness-{old}-broker\t{old}",          # left by an earlier start: removed
        f"mdfy-harness-{old}\t{old}",                 # its worker: removed
        f"mdfy-harness-{'1' * 16}-broker\t{mine}",    # this start's own call: kept
        f"someone-else\t{old}",                       # not a Harness name: kept
    ]))
    monkeypatch.setenv("VOLUMES", f"mdfy-harness-{old}-input\t{old}\nmdfy-harness-{old}-socket\t{old}")
    events = []
    counts = REAL_SWEEP_LEFTOVERS(lambda importance, block, **facts: events.append((block, facts)))
    calls = docker.read_text().splitlines()
    assert calls[0].startswith("ps --all --filter label=knowledge-os.harness.instance=" + instance)
    assert calls[1:3] == [f"rm --force mdfy-harness-{old}-broker", f"rm --force mdfy-harness-{old}"]
    assert calls[3].startswith("volume ls --filter label=knowledge-os.harness.instance=" + instance)
    assert calls[4:] == [f"volume rm --force mdfy-harness-{old}-input", f"volume rm --force mdfy-harness-{old}-socket"]
    assert counts == {"containers": 2, "volumes": 2, "failed": 0}
    assert events == [("HARNESS_LEFTOVERS_SWEPT", {"containers": 2, "volumes": 2, "failed": 0, "reason": "-"})]


def test_without_docker_the_sweep_says_so_and_returns(monkeypatch, tmp_path):
    monkeypatch.setattr(harness_worker, "LABELS", None)
    harness_worker.configure_labels(tmp_path)

    def refused(trace, layer="-"):
        raise harness_worker.SandboxRefused("docker_missing")

    monkeypatch.setattr(harness_worker, "sandbox_checked", refused)
    events = []
    REAL_SWEEP_LEFTOVERS(lambda importance, block, **facts: events.append((block, facts)))
    assert events == [("HARNESS_LEFTOVERS_SWEPT", {"containers": 0, "volumes": 0, "failed": 0, "reason": "docker_missing"})]


def test_every_container_and_volume_of_a_call_carries_the_labels(monkeypatch, tmp_path):
    monkeypatch.setattr(harness_worker, "LABELS", None)
    assert "--label" not in harness_worker._container("n")          # no labels configured: today's arguments
    instance, start = harness_worker.configure_labels(tmp_path)
    args = harness_worker._container("n")
    assert f"knowledge-os.harness.instance={instance}" in args and f"knowledge-os.harness.start={start}" in args
    created = []
    call = fake_generate(monkeypatch, good_worker_rows(), [])
    monkeypatch.setattr(harness_worker, "_run", lambda docker, args, *a, **k: created.append(args) or 0)
    monkeypatch.setenv("MEMORY_OS_DSH_PILOT_CAP_USD", "1")
    call()
    volumes = [args for args in created if args[:2] == ["volume", "create"]]
    assert len(volumes) == 2 and all(f"knowledge-os.harness.start={start}" in args for args in volumes)
    assert all(f"knowledge-os.harness.instance={instance}" in pipe.args for pipe in FakePipe.made)


def test_the_service_start_sweeps_only_with_the_profile(monkeypatch, tmp_path):
    from memory_os import door

    calls = []
    monkeypatch.setattr(harness_worker, "sweep_leftovers", lambda trace, layer="-": calls.append(layer))
    monkeypatch.setattr(harness_worker, "LABELS", None)
    fake = type("D", (), {"instance": tmp_path, "roles": None, "service_operation": "op"})()
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE", raising=False)
    door.Door._start_leftovers_sweep(fake)
    time.sleep(.2)
    assert calls == [] and harness_worker.LABELS is None
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    door.Door._start_leftovers_sweep(fake)
    deadline = time.monotonic() + 2
    while not calls and time.monotonic() < deadline:
        time.sleep(.05)
    assert calls == ["-"] and harness_worker.LABELS is not None
