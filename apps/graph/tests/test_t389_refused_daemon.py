"""T-389: a Docker command whose connection the daemon refused ran nothing. The runner removes what it may have created, waits until the
daemon answers and runs the step again; any other failure stands as before. A fake `docker` (a shell script, no container) plays the client."""

import os
import signal
import threading
import time

import pytest

from kos_graph.harness import runner

REFUSAL = "cannot connect to the Docker daemon. Is 'docker daemon' running on this host?: dial unix /var/run/docker.sock: connect: connection refused"

FAKE = r'''#!/bin/sh
printf '%s\n' "$*" >> "$FAKE_LOG"
case "$1" in
  version) echo 27.0.0; exit 0 ;;
  rm) exit 0 ;;
esac
n=$(cat "$FAKE_COUNT" 2>/dev/null || echo 0)
n=$((n + 1))
echo "$n" > "$FAKE_COUNT"
if [ "$n" -le "$FAKE_REFUSE" ]; then
  echo "$FAKE_MESSAGE" >&2
  exit 1
fi
cat > /dev/null
printf '%s' "$FAKE_OUT"
exit 0
'''


def fake(tmp_path, monkeypatch, refuse, message=REFUSAL):
    docker = tmp_path / "docker"
    docker.write_text(FAKE)
    docker.chmod(0o755)
    log = tmp_path / "calls"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_COUNT", str(tmp_path / "count"))
    monkeypatch.setenv("FAKE_REFUSE", str(refuse))
    monkeypatch.setenv("FAKE_MESSAGE", message)
    return str(docker), lambda: log.read_text().splitlines() if log.exists() else []


SETUP = ["run", "--rm", "-i", "--name", "graph-harness-0123456789abcdef-setup", "image", "-ec", "tar -xf - -C /input"]


def test_a_refused_setup_is_removed_and_run_again_once_the_daemon_answers(tmp_path, monkeypatch):
    docker, calls = fake(tmp_path, monkeypatch, refuse=1)
    code = runner._run_plain(docker, SETUP, b"payload", time.monotonic() + 30, container="graph-harness-0123456789abcdef-setup")
    seen = calls()
    assert code == 0
    assert [c.split()[0] for c in seen] == ["run", "rm", "version", "run"]
    assert seen[1] == "rm --force graph-harness-0123456789abcdef-setup"           # a refusal after `create` left no container behind


def test_the_step_is_tried_at_most_three_times_and_then_its_failure_stands(tmp_path, monkeypatch):
    docker, calls = fake(tmp_path, monkeypatch, refuse=10)
    assert runner._run_plain(docker, SETUP, b"payload", time.monotonic() + 30, container="graph-harness-0123456789abcdef-setup") == 1
    assert [c.split()[0] for c in calls()].count("run") == runner.START_TRIES
    assert calls()[-1].startswith("rm --force")                                    # the last refused try is removed too


def test_any_other_failure_is_not_run_again(tmp_path, monkeypatch):
    docker, calls = fake(tmp_path, monkeypatch, refuse=1, message="tar: unexpected end of file")
    assert runner._run_plain(docker, SETUP, b"payload", time.monotonic() + 30, container="graph-harness-0123456789abcdef-setup") == 1
    assert [c.split()[0] for c in calls()] == ["run"]


def test_a_refusal_text_on_standard_output_or_after_output_is_not_a_refusal(tmp_path):
    script = tmp_path / "client"
    script.write_text(f"#!/bin/sh\necho '{{\"event\": \"ready\"}}'\necho \"{REFUSAL}\" >&2\nexit 1\n")
    script.chmod(0o755)
    pipe = runner._Pipe(str(script), [], b"")
    while not pipe.done:
        pipe.rows()
    assert not pipe.refused()                                                        # it had started: its output was read
    pipe.close()
    pipe.drain.join(5)
    assert pipe.process.stderr.closed                                                # the drain closes the standard error pipe at its end


def test_a_row_read_in_the_same_block_as_ready_reaches_on_broker_row(tmp_path, monkeypatch):
    """The ready loop hands every row on, not only the state: a request row that arrives with `ready` is not lost to `on_broker_row`."""
    from fake_docker_py import install
    install(tmp_path, monkeypatch, FAKE_BROKER="ready_row", FAKE_WORKER="exit")
    rows = []
    spec = runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=30, on_broker_row=rows.append)
    runner.run_attempt(spec)
    assert [r["event"] for r in rows][:2] == ["ready", "request"]


def test_the_stop_probes_clock_runs_from_the_workers_first_row(tmp_path, monkeypatch):
    """`stop_after_ready`: the deadline is the first worker row plus these seconds (the worker here writes its first line after 1 s), so a
    slow start cannot use up the probe's time; the start itself stays bounded by `seconds`."""
    from fake_docker_py import install
    install(tmp_path, monkeypatch, FAKE_WORKER="chatty")
    rows, seen = [], []

    def on_row(row):
        rows.append(row)
        seen.append(time.monotonic())

    spec = runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60, on_row=on_row, stop_after_ready=1.0)
    begun = time.monotonic()
    result = runner.run_attempt(spec)
    assert result.reason == "harness_timeout" and seen
    assert seen[0] - begun >= 1.0                                    # the worker's first line came after the start
    assert result.seconds < 15                                       # stopped about a second after it, not at the 60 s bound


def test_the_clients_short_wording_of_a_refused_dial_is_a_refusal_too(tmp_path, monkeypatch):
    """The client words a failed dial in two ways; the short one has no `dial` detail. Seen once on `volume create` under load."""
    short = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"
    docker, calls = fake(tmp_path, monkeypatch, refuse=1, message=short)
    assert runner._run_plain(docker, ["volume", "create", "graph-harness-0123456789abcdef-input"], b"", time.monotonic() + 30) == 0
    assert [c.split()[0] for c in calls()] == ["volume", "version", "volume"]


def test_a_refused_answer_state_check_is_asked_again_and_counts(tmp_path, monkeypatch):
    """A refused `docker exec` ran no check. Read as a failed check it let the idle stop wait for a row that never came, and the broker's
    repeat stop won instead (seen once under load); asked again, the check stands."""
    docker, calls = fake(tmp_path, monkeypatch, refuse=1, message="Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?")
    monkeypatch.setenv("FAKE_OUT", '{"files":0,"bytes":0,"digest":"' + "b" * 64 + '"}\n')
    assert runner.answer_state(docker, "graph-harness-0123456789abcdef", 10) == (0, 0, "")
    verbs = [c.split()[0] for c in calls() if c.split() and c.split()[0] in ("exec", "version", "rm")]   # the check's code spans lines
    assert verbs == ["exec", "version", "exec"]


def test_the_runtime_check_asks_again_after_a_refusal(tmp_path, monkeypatch):
    """A refused `image inspect` is not a missing image: the runtime check (and the live tests' guard, which uses it) asks again."""
    docker, calls = fake(tmp_path, monkeypatch, refuse=1, message="Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?")
    monkeypatch.setattr(runner, "docker_command", lambda: docker)
    runner.check_runtime()
    assert [c.split()[0] for c in calls()] == ["image", "version", "image"]


SHORT = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"


@pytest.mark.parametrize("text, kind", [
    (REFUSAL, "dial"),
    (SHORT, "short"),
    ("docker: " + SHORT + "\n", "short"),                       # `docker run` puts its name before the message
    (SHORT + "\r\n", "short"),                                  # a line that ends in CR LF
    ("docker: " + SHORT + "\r\nSee 'docker run --help'.\r\n", "short"),
    ("tar: unexpected end of file", None),
    ("Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is it on fire?", None),
])
def test_the_refusal_is_matched_by_its_phrase_with_a_prefix_or_crlf(text, kind):
    assert runner._refusal_kind(text.encode()) == kind


def refusals(err):
    return [line for line in err.splitlines() if "[HARNESS_DOCKER_REFUSED]" in line]


def test_every_refused_try_and_the_final_refusal_are_logged_without_text(tmp_path, monkeypatch, capsys):
    """Each refused try is a `HARNESS_DOCKER_REFUSED` line: `next=retry` while the step runs again, `next=stop why=tries_spent` at the end.
    The line carries the step, the try and the wording's kind; never the message or a path."""
    docker, calls = fake(tmp_path, monkeypatch, refuse=10, message="docker: " + SHORT)
    capsys.readouterr()
    assert runner._run_plain(docker, SETUP, b"payload", time.monotonic() + 30, container="graph-harness-0123456789abcdef-setup",
                             step="setup") == 1
    lines = refusals(capsys.readouterr().err)
    assert len(lines) == runner.START_TRIES
    assert all("step=setup" in l and "kind=short" in l for l in lines)
    assert [("try=%d" % n) in l for n, l in enumerate(lines, 1)] == [True] * runner.START_TRIES
    assert all("next=retry" in l and "[IMP:7]" in l for l in lines[:-1])
    assert "next=stop" in lines[-1] and "why=tries_spent" in lines[-1] and "[IMP:9]" in lines[-1]
    assert not any("docker.sock" in l or "Cannot" in l or str(tmp_path) in l for l in lines)


def test_a_refusal_the_daemon_does_not_recover_from_is_logged_as_daemon_down(tmp_path, monkeypatch, capsys):
    docker, calls = fake(tmp_path, monkeypatch, refuse=10, message=SHORT)
    monkeypatch.setattr(runner, "_daemon_ready", lambda *a, **k: False)
    capsys.readouterr()
    result = runner._run_refusable(docker, ["image", "inspect", "image"], 5, step="runtime")
    assert result.returncode == 1
    line, = refusals(capsys.readouterr().err)
    assert "step=runtime" in line and "next=stop" in line and "why=daemon_down" in line


def test_a_try_after_a_refusal_never_passes_the_deadline(tmp_path, monkeypatch):
    docker, calls = fake(tmp_path, monkeypatch, refuse=10, message=SHORT)
    timeouts = []
    run = runner.subprocess.run

    def timed(*a, **k):
        timeouts.append(k["timeout"])
        return run(*a, **k)
    now = time.monotonic()
    monkeypatch.setattr(runner.subprocess, "run", timed)
    monkeypatch.setattr(runner, "_daemon_ready", lambda *a, **k: time.sleep(.3) or True)
    runner._run_refusable(docker, ["image", "inspect", "image"], 20, deadline=now + .2)
    assert timeouts == [20]                                     # the deadline passed while the daemon was awaited: no second try


def test_the_drained_standard_error_is_capped(tmp_path):
    script = tmp_path / "client"
    script.write_text("#!/bin/sh\nhead -c 1000000 /dev/zero | tr '\\0' x >&2\nexit 1\n")
    script.chmod(0o755)
    pipe = runner._Pipe(str(script), [], b"")
    while not pipe.done:
        pipe.rows()
    assert pipe.refusal() is None and len(pipe.errors) == runner.ERRORS_KEPT
    pipe.close()


def test_close_returns_while_a_writer_outside_the_group_holds_standard_error_open(tmp_path):
    """A writer that left the client's process group keeps standard error open, so the drain's `read1` waits on it; `close` must not wait
    for that read's lock."""
    held = tmp_path / "held.pid"
    script = tmp_path / "client"
    script.write_text("#!/bin/sh\n"
                      f"python3 -c 'import os, time; os.setsid(); open(\"{held}\", \"w\").write(str(os.getpid())); time.sleep(30)' >/dev/null &\n"
                      "echo started >&2\nsleep 30\n")
    script.chmod(0o755)
    pipe = runner._Pipe(str(script), [], b"")
    try:
        end = time.monotonic() + 10
        while not held.exists() or not pipe.errors:
            assert time.monotonic() < end
            pipe.rows(wait=.05)
        closer = threading.Thread(target=pipe.close, kwargs={"wait": 1}, daemon=True)
        begun = time.monotonic()
        closer.start()
        closer.join(5)
        assert not closer.is_alive() and time.monotonic() - begun < 5
        assert pipe.drain.is_alive()                                                 # the writer still holds the pipe: the read goes on
    finally:
        if held.exists():
            os.kill(int(held.read_text()), signal.SIGKILL)
    pipe.drain.join(5)
    assert pipe.process.stderr.closed
