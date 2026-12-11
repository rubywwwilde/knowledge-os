"""SPEC-089 Amendment 1 (AC-13): a stopped Harness run leaves no container, no volume and no forwarded request behind.

Offline: the runner's phases ended by the cancel hook against a fake `docker` script, the route's SIGTERM handler, and the one function of
`extraction/commands.py` that installs it, on the Harness route only. With Docker and the pinned image (skipped without): one real attempt
with the stub broker (no network, no key), stopped by a real SIGTERM. Invented data only.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness_support import good, items, process, stand  # noqa: F401  (the stand fixture of the route tests)
from test_extraction_cli import CID, URL, run

from kos_graph.extraction import commands
from kos_graph.store import Store
from kos_graph.harness import pins, route as route_mod, runner

SRC = str(Path(__file__).resolve().parents[1] / "src")


# ---- the runner's phases, against a fake docker ------------------------------------------------------------------

FAKE_DOCKER = """\
#!/bin/sh
echo "$@" >> "$FAKE_DOCKER_LOG"
case "$1" in
  volume) [ "$2" = create ] && [ "$FAKE_BLOCK" = volume ] && exec sleep 30 ;;
  run)
    case "$*" in
      *-setup*) [ "$FAKE_BLOCK" = setup ] && exec sleep 30 ;;
      *-broker*) [ "$FAKE_BLOCK" = broker ] && exec sleep 30 ;;
    esac ;;
esac
exit 0
"""


@pytest.fixture
def fake_docker(tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "docker"
    script.write_text(FAKE_DOCKER)
    script.chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))
    return lambda: [line.split() for line in log.read_text().splitlines()]


def spec_cancelled_in(calls, phase):
    """A spec whose cancel hook fires once the fake docker has been asked for the phase's command (not by the clock, which a loaded
    machine can overtake before the first command)."""
    marker = {"volume": lambda c: c[:2] == ["volume", "create"], "setup": lambda c: c[0] == "run" and any("-setup" in w for w in c),
              "broker": lambda c: c[0] == "run" and any("-broker" in w for w in c)}[phase]
    return runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60,
                       cancelled=lambda: any(marker(c) for c in calls()))


@pytest.mark.parametrize("phase", ["volume", "setup", "broker"])
def test_a_cancel_while_the_volumes_the_setup_or_the_broker_start_ends_the_attempt_cancelled_and_removes_what_exists(
        phase, fake_docker, monkeypatch):
    monkeypatch.setenv("FAKE_BLOCK", phase)
    began = time.monotonic()
    result = runner.run_attempt(spec_cancelled_in(fake_docker, phase))
    assert result.reason == "harness_cancelled" and result.outcome == "failed" and time.monotonic() - began < 15
    calls = fake_docker()
    assert ["volume", "rm"] == calls[-1][:2] and len([c for c in calls if c[:2] == ["volume", "create"]]) >= 1
    assert any(c[:2] == ["rm", "--force"] for c in calls)
    if phase == "setup":
        assert any(c[0] == "kill" and any(w.endswith("-setup") for w in c) for c in calls)
    if phase == "broker":
        assert any(c[0] == "kill" and any(w.endswith("-broker") for w in c) for c in calls)
    assert all(c[0] != "start" for c in calls)


def test_a_cancel_before_the_first_container_starts_none(fake_docker):
    result = runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", cancelled=lambda: True))
    assert result.reason == "harness_cancelled"
    assert not any(c[0] == "run" for c in fake_docker())


def test_an_uncancelled_start_that_fails_is_still_an_infrastructure_error(fake_docker, monkeypatch):
    monkeypatch.setenv("FAKE_BLOCK", "broker")
    with pytest.raises(runner.InfraError) as raised:
        runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=1.5))
    assert raised.value.reason == "harness_broker_unavailable"


# ---- the route's handler -----------------------------------------------------------------------------------------

def test_sigterm_outside_an_attempt_ends_the_process_as_today_and_inside_it_only_sets_the_hook():
    ended = []
    route = route_mod.HarnessRoute(setup=None, cap=.5, terminate=lambda: ended.append(1))
    route.on_sigterm()
    assert ended == [1] and not route.cancel_requested
    seen = []

    def attempt_runner(spec):
        seen.append((route.attempt_in_hand, spec.cancelled()))
        route.on_sigterm(signal.SIGTERM, None)
        seen.append((route.attempt_in_hand, spec.cancelled()))
        return runner.Result(reason="harness_cancelled")
    route.attempt_runner = attempt_runner
    result = route.attempt(runner.Spec(files={}, prompt="", key="k"))
    assert result.reason == "harness_cancelled" and seen == [(True, False), (True, True)]
    assert ended == [1] and not route.attempt_in_hand and route.cancel_requested


def test_a_cancelled_pass_is_logged_ended_and_then_the_process_ends_with_no_further_write(stand, capsys, monkeypatch):   # noqa: F811
    lake, data, tmp = stand
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    ended = []

    class Ended(BaseException):
        pass

    def terminate():
        ended.append(1)
        raise Ended()
    original = commands._harness_route

    def stood_in(*args):
        harness, refusal = original(*args)
        harness.runtime_check = lambda: None
        harness.terminate = terminate

        def attempt_runner(spec):
            harness.on_sigterm(signal.SIGTERM, None)
            return runner.Result(reason="harness_cancelled")
        harness.attempt_runner = attempt_runner
        return harness, refusal
    monkeypatch.setattr(commands, "_harness_route", stood_in)
    with pytest.raises(Ended):
        run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.5", "--content-id", CID,
             "--today", "2027-02-01"], lake, capsys)
    err = capsys.readouterr().err
    assert ended == [1] and "HARNESS_PASS_ENDED" in err and "NOTE_RUN_FINISHED" not in err and "reason=harness_cancelled" in err
    assert not Store.open(data, write=False).q("SELECT * FROM run_harness_attempts")


# ---- the handler is installed on the Harness route only ----------------------------------------------------------

def test_process_installs_the_handler_on_the_harness_route_and_not_on_the_direct_route(stand, capsys, monkeypatch):   # noqa: F811
    installed = []
    real = commands.install_term_handler
    monkeypatch.setattr(commands, "install_term_handler",
                        lambda route, handler=None: (installed.append(route), real(route, handler))[1] if route is not None
                        else real(route, handler))
    before = signal.getsignal(signal.SIGTERM)
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    assert code == 0 and len(installed) == 1 and isinstance(installed[0], route_mod.HarnessRoute)
    assert signal.getsignal(signal.SIGTERM) == before          # an in-process caller gets its own handler back
    installed.clear()
    code, out, err = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--passes", "single",
                          "--content-id", CID, "--answer-file", str(tmp / "a1-0.json"), "--today", "2027-02-02", "--again"], lake, capsys)
    assert installed == [] and signal.getsignal(signal.SIGTERM) == before


# ---- real containers, the stub broker, a real SIGTERM (skips without Docker and the pinned image) ----------------------

def docker_ready():
    docker = shutil.which("docker")
    if not docker:
        return False
    try:
        return subprocess.run([docker, "image", "inspect", pins.IMAGE], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


needs_docker = pytest.mark.skipif(not docker_ready(), reason="no Docker or the pinned image is absent")

ATTEMPT_SCRIPT = textwrap.dedent('''
    import json, os, sys, time
    from kos_graph.extraction import commands
    from kos_graph.harness import pins, route as route_mod, runner

    out = sys.argv[1]
    route = route_mod.HarnessRoute(setup=None, cap=1.0)
    commands.install_term_handler(route)                      # the function `process` calls on the Harness route
    if sys.argv[2] == "idle":                                 # no attempt in hand: the handler ends the process at once
        open(out + ".ready", "w").write("1")
        time.sleep(60)
        sys.exit(3)
    busy = "const end = Date.now() + 4500; while (Date.now() < end) {} return { ok: 1 };"
    turn = {"tool_use": {"name": "workflow", "input": {"meta": {"name": "busy", "description": "wait"}, "script": busy}}}
    seen = {"tool": False, "outcome": False}

    def mark():
        if all(seen.values()) and not os.path.exists(out + ".running"):
            open(out + ".running", "w").write("1")

    def on_row(row):
        seen["tool"] = seen["tool"] or row.get("type") == "tool_call"
        mark()

    def on_broker_row(row):
        with open(out + ".broker", "a") as handle:           # the broker's rows with the time the runner relayed them
            handle.write(json.dumps({"t": time.time(), **row}) + "\\n")
        seen["outcome"] = seen["outcome"] or row.get("event") == "outcome"
        mark()

    spec = runner.Spec(files={"REQUEST.md": b"x\\n"}, prompt="PROBE\\n", key="stub-key", seconds=120, broker_path=pins.STUB_BROKER_PATH,
                       broker_extra={"script": [turn] * 6 + [{"text": "done"}]}, on_row=on_row, on_broker_row=on_broker_row)
    result = route.attempt(spec)
    open(out + ".result", "w").write(json.dumps({"reason": result.reason, "t": time.time()}))
    if route.cancel_requested:
        route_mod._end_as_sigterm()                           # as `obtain` ends the process after the attempt's cleanup
    sys.exit(4)
''')


def names(*command):
    return {line for line in subprocess.run(command, capture_output=True, text=True, timeout=30).stdout.split() if line.startswith("graph-harness-")}


def start(tmp_path, mode):
    return subprocess.Popen([sys.executable, "-B", "-c", ATTEMPT_SCRIPT, str(tmp_path / "t"), mode], env={**os.environ, "PYTHONPATH": SRC},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_for(path, seconds, process=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists():
            return True
        if process is not None and process.poll() is not None:
            return False
        time.sleep(.1)
    return False


@needs_docker
def test_a_sigterm_during_an_attempt_leaves_no_container_no_volume_and_no_forwarded_request(tmp_path):
    ps, volumes = ("docker", "ps", "-a", "--format", "{{.Names}}"), ("docker", "volume", "ls", "--format", "{{.Name}}")
    before = names(*ps) | names(*volumes)
    process = start(tmp_path, "attempt")
    try:
        assert wait_for(tmp_path / "t.running", 90, process), "the worker never ran"
        mine = (names(*ps) | names(*volumes)) - before
        assert mine, "the attempt's containers were not seen"
        signalled = time.time()
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=30) == -signal.SIGTERM            # gone within 30 seconds, ended as SIGTERM ends it
    finally:
        if process.poll() is None:
            process.kill()
    assert json.loads((tmp_path / "t.result").read_text())["reason"] == "harness_cancelled"
    stems = {name.rsplit("-", 1)[0] for name in mine if name.count("-") >= 3}
    left = names(*ps) | names(*volumes)
    assert not [name for name in left if any(name.startswith(stem) for stem in stems)], left
    rows = [json.loads(line) for line in (tmp_path / "t.broker").read_text().splitlines()]
    assert not [r for r in rows if r.get("event") in ("request", "outcome") and r["t"] > signalled], rows


def test_the_stem_of_an_attempts_names_is_its_identity():
    assert "graph-harness-0123456789abcdef-broker".rsplit("-", 1)[0] == "graph-harness-0123456789abcdef"


@needs_docker
def test_a_sigterm_before_any_attempt_ends_the_process_at_once(tmp_path):
    process = start(tmp_path, "idle")
    try:
        assert wait_for(tmp_path / "t.ready", 30, process)
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == -signal.SIGTERM
    finally:
        if process.poll() is None:
            process.kill()
