"""SPEC-096 amendment (m), T-127: what the runner makes of a refused key (AC-44's host side, AC-45 (a)), the held stdin of the broker's client
(AC-47), the worker's own clock (AC-48) and the labels (AC-49's runner half). `AttemptState` fed rows, and the runner against the fake `docker`
of `fake_docker_py` (a Python script: no real container). No network, no key."""

import base64
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from fake_docker_py import install

from kos_graph.harness import pins, runner
from kos_graph.harness.runner import AttemptState

DIGEST = "d" * 64
PINNED = pins.OPENROUTER_RECIPIENT


def of(calls, *head):
    return [c for c in calls() if c["argv"][:len(head)] == list(head)]


# ---- AC-44, the host: a 401 is booked at 0 on both forms and latches the pass

def rows_of_a_refusal(reservation=0.025, status=401, charged=0.0):
    return [{"event": "request", "request": 1, "request_bytes": 100, "charged_upper_usd": reservation},
            {"event": "denied", "reason": "key_refused", "status": 401, "permanent": True, "cause": "authentication_error"},
            {"event": "outcome", "request": 1, "status": status, "provider": None, "cost_usd": 0.0, "charged_upper_usd": charged, "reserved_usd": reservation}]


@pytest.mark.parametrize("pinned", [True, False], ids=["pinned_recipient", "declared_recipient"])
def test_44_the_host_books_a_401_at_zero_and_latches_the_pass_on_both_forms(pinned):
    state = AttemptState(DIGEST, pinned=pinned)
    for row in rows_of_a_refusal():
        state.receive_broker(row)
    assert state.requests[1]["charged"] == 0 and state.requests[1]["status"] == 401
    assert state.latched == "key_refused" and state.latched_cause == "authentication_error" and not state.quota and not state.provider_denied
    result = state.result(returncode=1, seconds=3.0)
    assert result.reason == "harness_key_refused" and result.charged == 0 and result.outcome == "failed"


def test_44_a_non_401_failure_on_the_pinned_recipient_still_keeps_its_reservation():
    state = AttemptState(DIGEST, pinned=True)
    for row in rows_of_a_refusal(status=502, charged=0.0)[:1] + [{"event": "outcome", "request": 1, "status": 502, "cost_usd": None, "charged_upper_usd": 0.0}]:
        state.receive_broker(row)
    assert state.requests[1]["charged"] == 0.025        # the rule of today (a missing or zero figure keeps the reservation) is unchanged but for a 401


def test_44_the_first_latch_of_the_pass_wins_and_a_key_refused_pass_is_judged_whatever_the_worker_did():
    for returncode, exit_row in ((0, True), (1, True), (1, False)):
        state = AttemptState(DIGEST)
        for row in rows_of_a_refusal():
            state.receive_broker(row)
        state.receive_broker({"event": "denied", "reason": "provider_refused", "status": 403, "permanent": True, "cause": "x"})
        assert state.latched == "key_refused"
        if exit_row:
            state.receive_worker({"carrier_exit": {"status": returncode, "stage": "dsh", "cause": "provider_http"}})
        assert state.result(returncode=returncode).reason == "harness_key_refused"
    state = AttemptState(DIGEST)
    for row in rows_of_a_refusal():
        state.receive_broker(row)
    assert state.result(returncode=1, cancelled=True).reason == "harness_cancelled"      # only a cancel wins


# ---- AC-45 (a): the loop ends at the refused key's row; the cleanup runs; the outcome row is in the result

@pytest.mark.parametrize("worker", ["chatty", "chatty0", "chatty1"], ids=["never_ends", "exits_0_later", "exits_1_later"])
def test_45_a_the_pass_ends_at_the_key_refused_row_judges_no_worker_line_and_removes_both_containers(tmp_path, monkeypatch, worker):
    calls = install(tmp_path, monkeypatch, FAKE_BROKER="refused", FAKE_WORKER=worker)
    began = time.monotonic()
    result = runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60))
    assert result.reason == "harness_key_refused" and result.outcome == "failed" and result.answer is None
    assert result.steps == 0                                       # no worker line after the key_refused row is judged (the double writes its first a second after it starts)
    assert time.monotonic() - began < 8
    assert [r["status"] for r in result.requests] == [401] and result.requests[0]["charged"] == 0 and result.charged == 0      # the `outcome` row is in the result
    removed = {c["name"].rsplit("-", 1)[-1] for c in of(calls, "rm")}
    assert any(n.endswith("-broker") for n in {c["name"] for c in of(calls, "rm")}) and len(of(calls, "rm")) == 2 and removed
    assert len(of(calls, "volume", "rm")) == 1


def test_45_a_a_draft_stopped_by_a_refused_key_collects_nothing(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch, FAKE_BROKER="refused", FAKE_WORKER="chatty")
    result = runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60, keep_parts=True))
    assert result.reason == "harness_key_refused" and result.collect == "-" and not of(calls, "exec")


@pytest.mark.parametrize("mode", ["refused_late", "refused_stop"], ids=["refused_key_after_the_deadline", "cap_stop_row_and_refused_key"])
def test_45_a_a_draft_that_timed_out_or_met_a_cap_stop_with_a_refused_key_still_collects_nothing(tmp_path, monkeypatch, mode):
    """The collect guard (m1.2): a draft's export is collected after a timeout or a cap's `stop` row, and a refused key's pass collects nothing
    in either case. The deadline passes once the worker has started; the refused key's rows are read only by the drain after the loop (`refused_late`), or
    in the same batch as a cap's `stop` row (`refused_stop`)."""
    calls = install(tmp_path, monkeypatch, FAKE_BROKER=mode, FAKE_WORKER="chatty")
    real = runner._guard

    def guard(deadline, cancelled):
        if any(c["argv"][:1] == ["run"] and not c["name"].endswith(("-broker", "-setup")) for c in calls()):
            time.sleep(1.0)                                       # the late rows are in the broker's pipe now, still unread by the loop
            return "timeout"
        return real(deadline, cancelled)
    monkeypatch.setattr(runner, "_guard", guard)
    result = runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60, keep_parts=True))
    assert result.reason == "harness_key_refused" and result.collect == "-" and not of(calls, "exec")


def test_44_a_refused_key_outranks_a_cap_stop_row_and_a_timeout_in_the_pass_s_reason():
    state = AttemptState(DIGEST)
    for row in (rows_of_a_refusal()[0], {"event": "stop", "reason": "budget"}, *rows_of_a_refusal()[1:]):
        state.receive_broker(row)
    assert state.stop == "budget" and state.latched == "key_refused"
    assert state.result(returncode=1).reason == "harness_key_refused"                # a cap's reason does not win over the key's
    assert state.result(returncode=1, timed_out=True).reason == "harness_key_refused"


# ---- AC-47: the broker client's stdin stays open until the cleanup ends it

def test_47_a_held_pipe_keeps_its_stdin_open_and_the_loop_waits_in_select(tmp_path, monkeypatch):
    install(tmp_path, monkeypatch)
    docker = runner.docker_command()
    pipe = runner._Pipe(docker, ["run", "--name", "graph-harness-x-broker"], b'{"a":1}\n', hold_stdin=True)
    try:
        began, rows = time.monotonic(), []
        while (pipe.payload or not rows) and time.monotonic() - began < 5:
            rows += pipe.rows(wait=.05)
        assert rows == [{"event": "ready"}] and not pipe.payload and not pipe.process.stdin.closed          # the payload is sent and the pipe is still open
        began = time.monotonic()
        pipe.rows(wait=.4)
        assert time.monotonic() - began >= .3                              # a held pipe whose payload is sent is not selected on: the loop waits, it does not spin
    finally:
        pipe.close()
    assert pipe.process.stdin.closed
    plain = runner._Pipe(docker, ["run", "--name", "graph-harness-x-setup"], b"x")
    try:
        plain.rows(wait=.2)
        assert plain.process.stdin.closed                                  # the other pipes close their stdin when the payload is sent, as before
    finally:
        plain.close()


def test_47_the_broker_clients_stdin_is_open_until_the_cleanup_and_closed_after_step_1(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch)
    seen = []
    real_close = runner._Pipe.close

    def close(self, *args, **kwargs):
        if any("-broker" in str(a) for a in self.process.args):
            seen.append((time.time(), self.hold_stdin, self.process.stdin.closed))
        return real_close(self, *args, **kwargs)
    monkeypatch.setattr(runner._Pipe, "close", close)
    fired = []

    def cancelled():
        if any(c["argv"][:1] == ["run"] and not c["name"].endswith(("-broker", "-setup")) for c in calls()):
            fired.append(1)
            return True
        return False
    result = runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60, cancelled=cancelled))
    assert result.reason == "harness_cancelled"
    broker_rm = [c for c in of(calls, "rm") if c["name"].endswith("-broker")]
    assert seen and all(hold and not closed for _, hold, closed in seen)            # held, and open when the cleanup ends it
    assert broker_rm and min(t for t, _, _ in seen) >= broker_rm[0]["t"] - 0.01      # ended after step 1's `rm --force` began


# ---- AC-48: the worker ends by its own clock

def test_48_the_worker_script_ends_within_8_seconds_of_a_dsh_that_sleeps_60(tmp_path):
    root = tmp_path / "w"
    rt = root / "work" / "inputs" / ".rt"
    rt.mkdir(parents=True)
    (root / "bin").mkdir()
    (rt / "bridge.py").write_text(f"import time\nopen({str(root / 'work' / 'bridge-ready')!r}, 'x').close()\ntime.sleep(60)\n")
    (rt / "export.py").write_text("")
    (rt / "exit.py").write_text(runner.EXIT.replace("/work/dsh/worker-stderr", str(root / "work" / "dsh" / "worker-stderr")))
    stub = root / "bin" / "dsh"
    stub.write_text("#!/bin/sh\nsleep 60\n")
    stub.chmod(0o755)
    script = re.sub(r"/work(?=[/ ])", str(root / "work"), runner.WORKER)
    began = time.monotonic()
    done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=40,
                          env={"PATH": f"{root / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin", "KOS_WORKER_SECONDS": "2"})
    assert time.monotonic() - began < 8, (done.stdout, done.stderr)
    row = json.loads(done.stdout.strip().splitlines()[-1])["carrier_exit"]
    assert row["stage"] == "dsh" and row["status"] != 0 and done.returncode == row["status"]       # the `dsh` stage's exit row


def test_48_the_worker_is_started_with_its_remaining_seconds_plus_one(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch)

    def workers():
        return [c for c in of(calls, "run") if not c["name"].endswith(("-broker", "-setup"))]
    for seconds, want in ((60, 61), (2000, pins.PASS_SECONDS + 1)):
        before = len(workers())
        runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=seconds,
                                       cancelled=lambda: len(workers()) > before))
        worker = workers()[-1]
        given = [a for a in worker["argv"] if a.startswith("KOS_WORKER_SECONDS=")]
        assert len(given) == 1 and worker["argv"][worker["argv"].index(given[0]) - 1] == "-e"
        value = int(given[0].split("=")[1])
        assert want - 3 <= value <= want and value <= pins.PASS_SECONDS + 1


# ---- AC-49 (runner half): every container and volume of a pass carries both labels, a call without them none

def test_49_every_run_and_volume_create_of_a_pass_carries_both_labels_and_a_spec_without_them_adds_none(tmp_path, monkeypatch):
    calls = install(tmp_path, monkeypatch)
    cancel = lambda: any(c["argv"][:1] == ["run"] and not c["name"].endswith(("-broker", "-setup")) for c in calls())      # noqa: E731
    runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="k", seconds=60, cancelled=cancel, instance="a" * 16, start="b" * 16))
    made = [c for c in calls() if c["argv"][:1] == ["run"] or c["argv"][:2] == ["volume", "create"]]
    assert len(made) == 5          # two volumes, the setup, the broker, the worker
    for call in made:
        argv = call["argv"]
        assert f"{runner.INSTANCE_LABEL}={'a' * 16}" in argv and f"{runner.START_LABEL}={'b' * 16}" in argv, argv
        assert [argv[i - 1] for i, a in enumerate(argv) if a.startswith("knowledge-os.harness.")] == ["--label", "--label"]
    before = len(calls())
    runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="k", seconds=60, cancelled=cancel))
    assert not any("knowledge-os.harness" in " ".join(c["argv"]) for c in calls()[before:])


# ---- the sweep itself (m2.4): what it lists, what it removes

SWEEP_FAKE = r'''#!/bin/sh
echo "$@" >> "$FAKE_SWEEP_LOG"
case "$1" in
  ps)     [ "$FAKE_PS" = fail ] && exit 1
          cat "$FAKE_PS_ROWS" ;;
  volume) case "$2" in
            ls) [ "$FAKE_VOLS" = fail ] && exit 1
                cat "$FAKE_VOL_ROWS" ;;
            rm) [ "$FAKE_RM" = fail ] && exit 1 ;;
          esac ;;
  rm)     [ "$FAKE_RM" = fail ] && exit 1 ;;
  image)  exit 0 ;;
esac
exit 0
'''


@pytest.fixture
def sweep_docker(tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "docker"
    script.write_text(SWEEP_FAKE)
    script.chmod(0o755)
    log = tmp_path / "sweep.log"
    log.write_text("")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SWEEP_LOG", str(log))
    containers, volumes = tmp_path / "c.rows", tmp_path / "v.rows"
    monkeypatch.setenv("FAKE_PS_ROWS", str(containers))
    monkeypatch.setenv("FAKE_VOL_ROWS", str(volumes))

    def feed(c, v):
        containers.write_text("".join(f"{n}\t{s}\n" for n, s in c))
        volumes.write_text("".join(f"{n}\t{s}\n" for n, s in v))
    return feed, lambda: [line.split() for line in log.read_text().splitlines()]


def test_49_the_sweep_removes_only_this_stores_items_of_another_start_with_the_graphs_names_containers_before_volumes(sweep_docker):
    feed, calls = sweep_docker
    gone, mine, alien = "graph-harness-" + "1" * 16, "graph-harness-" + "2" * 16, "mdfy-harness-" + "3" * 16
    feed([(gone + "-broker", "old"), (gone, "old"), (mine + "-broker", "now"), (alien + "-broker", "old"), ("graph-harness-zz", "old"),
          (gone + "-broker-extra", "old")],
         [(gone + "-input", "old"), (gone + "-socket", "old"), (mine + "-input", "now"), (alien + "-input", "old")])
    from conftest import REAL_SWEEPER
    counts = REAL_SWEEPER("a" * 16, "now")
    assert counts == {"containers": 2, "volumes": 2, "failed": 0, "reason": "-"}
    removed = [c for c in calls() if c[0] == "rm" or c[:2] == ["volume", "rm"]]
    assert [c[-1] for c in removed] == [gone + "-broker", gone, gone + "-input", gone + "-socket"]
    assert all(any(f"label={runner.INSTANCE_LABEL}={'a' * 16}" in part for part in c) for c in calls() if c[0] == "ps" or c[:2] == ["volume", "ls"])


@pytest.mark.parametrize("fail, failed, reason", [("ps", 1, "-"), ("vols", 1, "-"), ("both", 2, "listing_failed")])
def test_49_a_failed_listing_is_counted_and_the_sweep_goes_on(sweep_docker, monkeypatch, fail, failed, reason):
    feed, calls = sweep_docker
    gone = "graph-harness-" + "1" * 16
    feed([(gone + "-broker", "old")], [(gone + "-input", "old")])
    monkeypatch.setenv("FAKE_PS", "fail" if fail in ("ps", "both") else "ok")
    monkeypatch.setenv("FAKE_VOLS", "fail" if fail in ("vols", "both") else "ok")
    from conftest import REAL_SWEEPER
    counts = REAL_SWEEPER("a" * 16, "now")
    assert (counts["failed"], counts["reason"]) == (failed, reason)
    assert counts["containers"] + counts["volumes"] == 2 - (2 if fail == "both" else 1 if fail in ("ps", "vols") else 0)


def test_49_a_removal_that_fails_is_counted_and_never_raises(sweep_docker, monkeypatch):
    feed, calls = sweep_docker
    feed([("graph-harness-" + "1" * 16 + "-broker", "old")], [])
    monkeypatch.setenv("FAKE_RM", "fail")
    from conftest import REAL_SWEEPER
    assert REAL_SWEEPER("a" * 16, "now") == {"containers": 0, "volumes": 0, "failed": 1, "reason": "-"}
