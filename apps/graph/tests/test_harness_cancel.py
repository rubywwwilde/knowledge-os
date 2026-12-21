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
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness_support import good, items, process, stand  # noqa: F401  (the stand fixture of the route tests)
from test_extraction_cli import CID, URL, run
from test_extraction_cli import stand as cli_stand  # noqa: F401  (the 4-tuple stand of the types tests)
from test_harness_backfill import models  # noqa: F401

from kos_graph.extraction import commands
from kos_graph.store import Store
from kos_graph.harness import pins, route as route_mod, runner

SRC = str(Path(__file__).resolve().parents[1] / "src")
# What a loaded machine may add to a wait the code bounds. The bounds the code sets (`REMOVE_SECONDS`, `VOLUME_SECONDS`) are asserted as they are;
# the clock is only given this much room above them, so that a slow run does not fail a test that proves the cleanup is bounded: the cleanup it
# replaced took 49 s at worst, far beyond any figure here (SPEC-104 C8).
SLACK = 5.0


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
    assert result.reason == "harness_cancelled" and result.outcome == "failed" and time.monotonic() - began < 15 + SLACK
    calls = fake_docker()
    assert ["volume", "rm"] == calls[-1][:2] and len([c for c in calls if c[:2] == ["volume", "create"]]) >= 1
    if phase == "setup":      # SPEC-104 C8: a single `rm --force` (no `kill`), which stops a running container itself
        assert any(c[:2] == ["rm", "--force"] and c[-1].endswith("-setup") for c in calls)
    if phase == "broker":
        assert any(c[:2] == ["rm", "--force"] and c[-1].endswith("-broker") for c in calls)
    assert all(c[0] not in ("start", "kill") for c in calls)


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
    route = route_mod.HarnessRoute(setup=None, cap=.5, terminate=lambda number: ended.append(number))
    route.on_sigterm()
    assert ended == [signal.SIGTERM] and not route.cancel_requested
    seen = []

    def attempt_runner(spec):
        seen.append((route.attempt_in_hand, spec.cancelled()))
        route.on_sigterm(signal.SIGTERM, None)
        seen.append((route.attempt_in_hand, spec.cancelled()))
        return runner.Result(reason="harness_cancelled")
    route.attempt_runner = attempt_runner
    result = route.attempt(runner.Spec(files={}, prompt="", key="k"))
    assert result.reason == "harness_cancelled" and seen == [(True, False), (True, True)]
    assert ended == [signal.SIGTERM] and not route.attempt_in_hand and route.cancel_requested


def test_a_cancelled_pass_is_logged_ended_and_then_the_process_ends_with_no_further_write(stand, capsys, monkeypatch):   # noqa: F811
    lake, data, tmp = stand
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    ended = []

    class Ended(BaseException):
        pass

    def terminate(number):
        ended.append(number)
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
    assert ended == [signal.SIGTERM] and "HARNESS_PASS_ENDED" in err and "NOTE_RUN_FINISHED" not in err and "reason=harness_cancelled" in err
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
    """Docker answers and the pinned image is here, by the runner's own check (T-389: a refused connection is asked again, so a momentary
    refusal does not skip the live tests)."""
    if not shutil.which("docker"):
        return False
    try:
        runner.check_runtime()
    except runner.InfraError:
        return False
    return True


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
    spec.instance = spec.start = sys.argv[3]
    result = route.attempt(spec)
    open(out + ".result", "w").write(json.dumps({"reason": result.reason, "t": time.time()}))
    if route.cancel_requested:
        route.end()                                           # as `obtain` ends the process after the attempt's cleanup: by the signal it got
    sys.exit(4)
''')


def names(*command):
    return {line for line in subprocess.run(command, capture_output=True, text=True, timeout=30, check=True).stdout.split() if line.startswith("graph-harness-")}


def start(tmp_path, mode, instance=""):
    return subprocess.Popen([sys.executable, "-B", "-c", ATTEMPT_SCRIPT, str(tmp_path / "t"), mode, instance], env={**os.environ, "PYTHONPATH": SRC},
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
@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
def test_a_sigterm_or_sigint_during_an_attempt_leaves_no_container_no_volume_and_no_forwarded_request(tmp_path, number):
    instance = uuid.uuid4().hex
    label = f"label={runner.INSTANCE_LABEL}={instance}"
    ps = ("docker", "ps", "-a", "--filter", label, "--format", "{{.Names}}")
    volumes = ("docker", "volume", "ls", "--filter", label, "--format", "{{.Name}}")
    process = start(tmp_path, "attempt", instance)
    try:
        assert wait_for(tmp_path / "t.running", 90, process), "the worker never ran"
        assert names(*ps) and names(*volumes), "the attempt's containers or volumes were not seen"
        signalled = time.time()
        process.send_signal(number)
        assert process.wait(timeout=30) == -number                    # gone within 30 seconds, ended by the signal it got (SPEC-104 C8)
    finally:
        if process.poll() is None:
            process.kill()
    assert json.loads((tmp_path / "t.result").read_text())["reason"] == "harness_cancelled"
    assert not (names(*ps) | names(*volumes))
    rows = [json.loads(line) for line in (tmp_path / "t.broker").read_text().splitlines()]
    assert not [r for r in rows if r.get("event") in ("request", "outcome") and r["t"] > signalled], rows


def test_the_stem_of_an_attempts_names_is_its_identity():
    assert "graph-harness-0123456789abcdef-broker".rsplit("-", 1)[0] == "graph-harness-0123456789abcdef"


@needs_docker
@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
def test_a_sigterm_or_sigint_before_any_attempt_ends_the_process_at_once(tmp_path, number):
    process = start(tmp_path, "idle")
    try:
        assert wait_for(tmp_path / "t.ready", 30, process)
        process.send_signal(number)
        assert process.wait(timeout=5) == -number
    finally:
        if process.poll() is None:
            process.kill()


# ---- SPEC-104 C8 (AC-33): SIGINT as SIGTERM, the two-step cleanup, a cancel in the collect -----------------------------------
# A fake `docker` that is a script logs each call with its time and whether the call leads its own session; nothing is a real container.

import threading

from fake_docker_py import exec_started, install, worker_started

STOPS = [signal.SIGTERM, signal.SIGINT]


def pass_spec(calls, **more):
    """A pass whose cancel hook fires once the fake has been asked to start the worker."""
    fired = []

    def hook():
        if worker_started(calls):
            fired.append(time.monotonic()) if not fired else None
            return True
        return False
    return runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60, cancelled=hook, **more), fired


def of(calls, *head):
    return [c for c in calls() if c["argv"][:len(head)] == list(head)]


@pytest.mark.parametrize("number", STOPS)
def test_33_a_signal_during_a_pass_ends_it_cancelled_and_the_process_then_ends_by_that_signal(number, stand, capsys, monkeypatch):   # noqa: F811
    lake, data, tmp = stand
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    ended = []

    class Ended(BaseException):
        pass

    def terminate(got):
        ended.append(got)
        raise Ended()
    original = commands._harness_route

    def stood_in(*args):
        harness, refusal = original(*args)
        harness.runtime_check = lambda: None
        harness.terminate = terminate

        def attempt_runner(spec):
            harness.on_signal(number, None)
            return runner.Result(reason="harness_cancelled")
        harness.attempt_runner = attempt_runner
        return harness, refusal
    monkeypatch.setattr(commands, "_harness_route", stood_in)
    with pytest.raises(Ended):
        run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.5", "--content-id", CID,
             "--today", "2027-02-01"], lake, capsys)
    err = capsys.readouterr().err
    assert ended == [number] and "HARNESS_PASS_ENDED" in err and "NOTE_RUN_FINISHED" not in err and "reason=harness_cancelled" in err
    assert not Store.open(data, write=False).q("SELECT * FROM run_harness_attempts")


@pytest.mark.parametrize("number", STOPS)
def test_33_a_signal_outside_a_pass_ends_the_process_at_once_by_that_signal_and_the_second_one_changes_nothing(number):
    ended = []
    route = route_mod.HarnessRoute(setup=None, cap=.5, terminate=ended.append)
    route.on_signal(number, None)
    assert ended == [number] and not route.cancel_requested
    inside = route_mod.HarnessRoute(setup=None, cap=.5, terminate=ended.append)
    seen = []

    def attempt_runner(spec):
        inside.on_signal(number, None)
        inside.on_signal(signal.SIGINT, None)                  # a second Ctrl-C (or the server's stop) only sets the hook again
        inside.on_signal(signal.SIGTERM, None)
        seen.append((spec.cancelled(), inside.signal_caught))
        return runner.Result(reason="harness_cancelled")
    inside.attempt_runner = attempt_runner
    assert inside.attempt(runner.Spec(files={}, prompt="", key="k")).reason == "harness_cancelled"
    assert seen == [(True, number)] and ended == [number] and inside.cancel_requested     # nothing ended it inside the pass; the first signal is kept
    inside.end()
    assert ended == [number, number]


@pytest.mark.parametrize("number", STOPS)
def test_33_the_process_ends_by_the_signal_with_its_default_action(number, tmp_path):
    code = textwrap.dedent(f"""
        import signal, sys, time
        from kos_graph.harness import route
        route._end_by(signal.Signals({int(number)}))
        time.sleep(30)
        sys.exit(3)
    """)
    where = str(Path(route_mod.__file__).resolve().parents[2])           # the tree under test
    done = subprocess.run([sys.executable, "-B", "-c", code], env={**os.environ, "PYTHONPATH": where}, timeout=20, capture_output=True)
    assert done.returncode == -number


@pytest.mark.parametrize("number", STOPS)
def test_33_process_installs_the_handler_for_both_signals_on_the_harness_route_only_and_gives_them_back(number, stand, capsys, monkeypatch):   # noqa: F811
    seen = []
    real = commands.install_term_handler

    def spy(route, handler=None):
        real(route, handler)
        seen.append((route, signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)))
    monkeypatch.setattr(commands, "install_term_handler", spy)
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    assert code == 0 and len(seen) == 1 and isinstance(seen[0][0], route_mod.HarnessRoute)
    assert seen[0][1] == seen[0][2] == seen[0][0].on_signal                    # the same handler, for SIGTERM and for SIGINT
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before       # an in-process caller gets both back
    seen.clear()
    code, out, err = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--passes", "single", "--content-id", CID,
                          "--answer-file", str(tmp / "a1-0.json"), "--today", "2027-02-02", "--again"], lake, capsys)
    assert seen == [] and (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before     # the direct route installs neither


@pytest.mark.parametrize("number", STOPS)
def test_33_types_apply_has_the_handler_from_its_start_and_a_signal_during_its_release_ends_it_by_that_signal(number, cli_stand, capsys, models, monkeypatch):
    from test_harness_backfill import DRAFT, answers
    from test_types_backfill import BY, preview, prepared
    from kos_graph.inbox import release as release_mod
    lake, data, tmp = prepared(cli_stand, capsys)
    digest = preview(lake, data, capsys)["digest"]
    ended = []

    class Ended(BaseException):
        pass

    def end_by(got):
        ended.append(got)
        raise Ended()
    monkeypatch.setattr(route_mod, "_end_by", end_by)
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    during = []

    def release(*args, **kwargs):
        during.append(signal.getsignal(number))
        signal.getsignal(number)(number, None)                  # the signal arrives in the middle of the release
    monkeypatch.setattr(release_mod, "write_release", release)
    command = ["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", "2027-02-01"]
    with pytest.raises(Ended):
        run([*command, "--route", "harness", "--spend-cap", "0.5", "--answer-dir", answers(tmp, p1=DRAFT)], lake, capsys)
    assert ended == [number] and during[0] is not before[0 if number == signal.SIGTERM else 1]       # a handler of the command, not Python's
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before                # and the caller's back after the command
    ended.clear()
    during.clear()
    monkeypatch.setattr(release_mod, "write_release", lambda *a, **k: during.append(signal.getsignal(number)) or (_ for _ in ()).throw(Ended()))
    with pytest.raises(Ended):
        run(command, lake, capsys)                                # the direct route installs none: Python's own handler stays
    assert during == [before[0 if number == signal.SIGTERM else 1]]


def test_33_types_apply_installs_the_routes_handler_for_both_signals_before_its_backfill_and_gives_them_back(cli_stand, capsys, models, monkeypatch):
    from test_harness_backfill import DRAFT, answers
    from test_types_backfill import BY, preview, prepared
    lake, data, tmp = prepared(cli_stand, capsys)
    digest = preview(lake, data, capsys)["digest"]
    seen = []
    real = commands.install_term_handler

    def spy(route, handler=None):
        real(route, handler)
        seen.append((route, signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)))
    monkeypatch.setattr(commands, "install_term_handler", spy)
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", "2027-02-01",
                          "--route", "harness", "--spend-cap", "0.5", "--answer-dir", answers(tmp, p1=DRAFT, p2=items(changed=False))], lake, capsys)
    assert [route is None for route, _, _ in seen] == [True, False]            # first with no route, then the route's own
    assert seen[0][1] == seen[0][2] == route_mod.end_at_once and seen[1][1] == seen[1][2] == seen[1][0].on_signal
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before


# ---- the cleanup: two steps, every call in its own session -------------------------------------------------------------------

def test_33_with_every_call_sleeping_to_its_bound_the_cleanup_ends_within_12_seconds_in_two_steps(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch, FAKE_SLEEP_ALL="1")
    launched = []                                                                # T-389: when the runner started each `rm` (step 1's own clock)
    start_removal = runner._start_removal

    def timed_removal(docker, name):
        launched.append(time.time())
        return start_removal(docker, name)
    monkeypatch.setattr(runner, "_start_removal", timed_removal)
    spec, fired = pass_spec(calls)
    result = runner.run_attempt(spec)
    ended = time.monotonic()
    assert result.reason == "harness_cancelled" and ended - fired[0] < 2 + runner.REMOVE_SECONDS + runner.VOLUME_SECONDS + SLACK      # two client closes of 1 s, step 1 and step 2
    rm = of(calls, "rm")
    volume = of(calls, "volume", "rm")
    assert len(rm) == 2 and len([c for c in rm if c["name"].endswith("-broker")]) == 1       # the worker's and the broker's
    assert abs(rm[0]["t"] - rm[1]["t"]) < runner.REMOVE_SECONDS                 # the two removals overlap: the second starts while the first still runs (one after the other it would be 6 s later)
    # `volume rm` starts after step 1's bound, so after both ended. The bound runs from the runner's start of the removals, not from the
    # fake's own log line, which a loaded machine delays by its interpreter's start (T-389: 30 ms short once under load).
    assert len(volume) == 1 and volume[0]["t"] >= min(launched) + runner.REMOVE_SECONDS
    assert ended - volume[0]["t"] < runner.VOLUME_SECONDS + SLACK
    assert not of(calls, "kill")                                                 # the separate `kill --signal=TERM` is dropped
    assert len([c for c in rm if not c["name"].endswith("-broker")]) == 1       # the worker is removed once
    assert all(c["leader"] for c in [*rm, *volume])                              # every cleanup call is started in its own session


def test_33_the_workers_client_is_ended_before_its_container_is_removed_and_the_brokers_stays_for_the_drain(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch)
    spec, fired = pass_spec(calls)
    result = runner.run_attempt(spec)
    assert result.reason == "harness_cancelled"
    rm = of(calls, "rm")
    assert len(rm) == 2 and not [c for c in rm if not c["name"].endswith("-broker") and c["client_alive"]]      # no container is still being created when its removal runs
    assert [c["client_alive"] for c in rm if c["name"].endswith("-broker")] == [True]      # the broker is running: its client relays its last rows until the drain has them
    assert [c["argv"] for c in of(calls, "volume", "rm")] and of(calls, "volume", "rm")[0]["t"] >= max(c["t"] for c in rm)
    assert all(c["leader"] for c in of(calls, "run"))                            # the clients were in their own sessions already


def test_33_a_container_whose_client_has_already_ended_is_still_removed_by_name_before_the_volumes(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch, FAKE_WORKER="exit", FAKE_BROKER="exit")
    runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=20))
    rm, volume = of(calls, "rm"), of(calls, "volume", "rm")
    names = [c["name"] for c in rm]
    assert sorted(n.rsplit("-", 1)[-1] for n in names if n.endswith("-broker")) == ["broker"]       # the broker's too
    assert len(names) == 2 and len(volume) == 1 and all(c["t"] <= volume[0]["t"] for c in rm)


def test_33_a_row_the_broker_wrote_just_before_its_removal_is_read_and_the_drain_goes_on_to_its_pipes_end(tmp_path, monkeypatch):
    for mode, seconds in (("row", 0), ("late", 3)):
        calls = install(tmp_path, monkeypatch, FAKE_BROKER=mode)
        docker = runner.docker_command()
        broker = runner._Pipe(docker, ["run", "--name", "graph-harness-x-broker"], b"")
        time.sleep(.6 if mode == "row" else 0.2)                  # `row`: the client has written it; `late`: a detached child will write it in a second
        broker.close(keep_output=True)                            # the client is ended first (N-59); what it had already written stays to be read
        state = runner.AttemptState("d" * 64)
        began = time.monotonic()
        runner._remove_containers(docker, ["graph-harness-x-broker"], broker, state, runner.Spec(files={}, prompt="", key="k"))
        took = time.monotonic() - began
        broker.close()
        assert state.forwarded == 1 and not state.rows_lost, mode
        assert took < runner.REMOVE_SECONDS, (mode, took)          # ended by the pipe's end, not by the 6 s bound, and not before the late row


def test_33_a_broker_row_that_raises_in_the_drain_still_lets_volume_rm_run_and_marks_the_rows_lost(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch)
    spec, fired = pass_spec(calls)
    original = runner._Pipe.rows
    reads = {"n": 0}

    def rows(self, wait=.15):
        if fired and "-broker" in " ".join(map(str, self.process.args)):
            reads["n"] += 1
            if reads["n"] >= 2:                                     # the read after the loop, then the drain's: a line over MAX_LINE
                raise runner.InfraError("harness_runtime_unavailable")
        return original(self, wait)
    monkeypatch.setattr(runner._Pipe, "rows", rows)
    result = runner.run_attempt(spec)
    assert result.reason == "harness_cancelled" and result.rows_lost
    assert len(of(calls, "volume", "rm")) == 1 and len(of(calls, "rm")) == 2


def test_33_the_drain_ends_6_seconds_after_the_step_starts_at_the_latest(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch)
    docker = runner.docker_command()
    stuck = runner._Pipe(docker, ["run", "--name", "graph-harness-x-broker"], b"")
    time.sleep(.3)

    class Holding:
        eof = False
        dropped = 0

        def rows(self, wait=.15):
            time.sleep(wait)
            return []
    began = time.monotonic()
    runner._remove_containers(docker, ["graph-harness-x-broker"], Holding(), runner.AttemptState("d" * 64), runner.Spec(files={}, prompt="", key="k"))
    assert runner.REMOVE_SECONDS - .2 <= time.monotonic() - began < runner.REMOVE_SECONDS + SLACK
    stuck.close()


# ---- a signal during a draft's collect is seen at once ------------------------------------------------------------------------

def signalled_collect(tmp_path, monkeypatch, number, when, **env):
    """A draft stopped by its time, its collect under way; `number` arrives once `when(calls)` holds. Returns what the pass came to."""
    calls = install(tmp_path, monkeypatch, **env)
    route = route_mod.HarnessRoute(setup=None, cap=.5, terminate=lambda got: None)
    spec = runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=2, keep_parts=True)
    at = []

    def sender():
        end = time.monotonic() + 60
        while time.monotonic() < end and not when(calls):
            time.sleep(.02)
        at.append(time.monotonic())
        route.on_signal(number, None)
    threading.Thread(target=sender, daemon=True).start()
    result = route.attempt(spec)
    return result, route, calls, time.monotonic() - at[0]


def test_33_a_sigint_while_the_stop_exec_is_in_flight_ends_the_collect_after_it_and_the_run_within_18_seconds(tmp_path, monkeypatch):
    result, route, calls, after = signalled_collect(tmp_path, monkeypatch, signal.SIGINT, exec_started, FAKE_EXEC_SLEEP="30")
    assert after < 20 + SLACK and route.signal_caught == signal.SIGINT          # the exec in flight (8 s) and the cleanup (at most 12 s: two client closes of 1 s, then 6 s and 4 s)
    assert result.reason == "harness_cancelled" and result.collect == "cancelled" and result.stop_kind == "time"     # the stop is kept as `bound`
    assert result.answer is None and result.parts is None and result.outcome == "failed"      # nothing is stored
    assert len(of(calls, "exec")) == 1                                   # no second exec (the sweep), no reading to its end


def test_33_a_sigterm_in_the_collects_reading_loop_ends_it_at_once(tmp_path, monkeypatch):
    result, route, calls, after = signalled_collect(tmp_path, monkeypatch, signal.SIGTERM, lambda c: len(of(c, "exec")) >= 2, FAKE_EXEC_SLEEP="0")
    assert after < pins.COLLECT_SECONDS and result.reason == "harness_cancelled" and result.collect == "cancelled" and result.stop_kind == "time"
    assert route.signal_caught == signal.SIGTERM and result.answer is None and result.parts is None


def test_33_a_cancel_wins_over_the_stop_that_began_the_collect_in_the_reason():
    state = runner.AttemptState("d" * 64)
    out = state.result(returncode=1, timed_out=True, cancelled=True, exited=False, keep_parts=True, collect="cancelled")
    assert out.reason == "harness_cancelled" and out.stop_kind == "time" and out.collect == "cancelled" and out.outcome == "failed"
    out = state.result(returncode=1, timed_out=True, cancelled=False, exited=False, keep_parts=True, collect="failed")
    assert out.reason == "harness_timeout"                               # without a cancel it is as before


# ---- review of T-117: the cleanup loses no row and no call keeps the next from running --------------------------------------------


def test_33_the_last_outcome_the_broker_writes_when_its_container_is_removed_is_read_and_the_request_is_settled(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch, FAKE_BROKER="rmrow", FAKE_RM_SIGNAL="1")
    rows = []
    spec, fired = pass_spec(calls, on_broker_row=rows.append)
    result = runner.run_attempt(spec)
    assert result.reason == "harness_cancelled" and not result.rows_lost
    assert [r["event"] for r in rows if r.get("event") in ("request", "outcome")] == ["request", "outcome"]      # the row the client relays after the removal began
    assert result.requests[0]["status"] == 200 and result.requests[0]["tokens_out"] == 7       # settled by its outcome, not left at its reservation
    assert len(of(calls, "volume", "rm")) == 1


def test_33_a_broker_whose_start_was_cut_has_its_client_ended_before_its_removal(fake_docker, monkeypatch):
    monkeypatch.setenv("FAKE_BLOCK", "broker")
    result = runner.run_attempt(spec_cancelled_in(fake_docker, "broker"))
    assert result.reason == "harness_cancelled"
    assert any(c[:2] == ["rm", "--force"] and c[-1].endswith("-broker") for c in fake_docker())


@pytest.mark.parametrize("failing", ["worker", "broker"])
def test_33_a_client_that_will_not_end_does_not_keep_the_removals_and_volume_rm_from_running(tmp_path, monkeypatch, failing):
    calls = install(tmp_path, monkeypatch)
    spec, fired = pass_spec(calls)
    original = runner._Pipe.close

    def close(self, keep_output=False, wait=3):
        original(self, keep_output=keep_output, wait=wait)
        text = " ".join(map(str, self.process.args))
        if " run " in f" {text} " and "-setup" not in text and ("-broker" in text) == (failing == "broker"):
            raise subprocess.TimeoutExpired("docker", wait)
    monkeypatch.setattr(runner._Pipe, "close", close)
    result = runner.run_attempt(spec)
    assert result.reason == "harness_cancelled"
    assert len(of(calls, "rm")) == 2 and len(of(calls, "volume", "rm")) == 1
