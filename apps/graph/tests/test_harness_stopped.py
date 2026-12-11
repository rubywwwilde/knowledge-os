"""SPEC-096 Amendment (e), D6 and AC-19: a worker the host stopped, or a pass with no worker, logs no exit status (`-`). Scripted worker rows into
`AttemptState`, `run_attempt` against a fake docker, and the route's `HARNESS_PASS_ENDED` line."""

import pytest

from harness_support import events, good, items, process, stand  # noqa: F401
from test_amendment4 import CIDS  # noqa: F401
from test_harness_cancel import fake_docker  # noqa: F401
from test_harness_cut import DIGEST, broker_rows
from test_harness_slice import answered, company  # noqa: F401

from kos_graph.harness import runner
from kos_graph.harness.runner import AttemptState


def stopped(*, reason=None, **flags):
    state = AttemptState(DIGEST)
    for row in broker_rows(3000):
        state.receive_broker(row)
    if reason is not None:
        state.receive_broker({"event": "stop", "reason": reason})
    if flags.pop("overflow", False):
        state.overflow = True
    return state.result(returncode=1, seconds=1.0, exited=False, **flags)


@pytest.mark.parametrize("kwargs, why", [
    (dict(reason="budget"), "harness_budget"), (dict(reason="requests"), "harness_attempt_requests"),
    (dict(reason="size"), "harness_request_limit"), (dict(timed_out=True), "harness_timeout"),
    (dict(overflow=True), "harness_progress_limit"), (dict(cancelled=True), "harness_cancelled"),
    (dict(broker_unavailable=True), "harness_broker_unavailable")])
def test_i_ii_a_worker_the_host_stopped_logs_no_status_and_keeps_its_reason(kwargs, why):
    result = stopped(**kwargs)
    assert (result.exit_status, result.exit_stage, result.final_kind, result.stderr_cause) == (None, "-", "none", "unread")
    assert result.reason == why                                          # `_reason` still decides by the placeholder, as before


def test_iii_a_cancel_before_the_worker_starts_logs_no_status(fake_docker):
    result = runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", cancelled=lambda: True))
    assert result.reason == "harness_cancelled" and result.exit_status is None


RUNNING_DOCKER = """\
#!/bin/sh
echo "$@" >> "$FAKE_DOCKER_LOG"
case "$1" in
  run)
    case "$*" in
      *-setup*) exit 0 ;;
      *-broker*) echo '{"event":"ready"}'; exec sleep 30 ;;
      *) exec sleep 30 ;;
    esac ;;
esac
exit 0
"""


def test_iii_a_running_worker_the_host_cancels_logs_no_status(tmp_path, monkeypatch):
    """R7-2: through `run_attempt` itself, a ready broker, a worker that is still running and a cancel: `exited` stays false."""
    import os
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "docker").write_text(RUNNING_DOCKER)
    (folder / "docker").chmod(0o755)
    log = tmp_path / "docker.log"
    log.write_text("")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))

    def worker_started():
        return any(c[0] == "run" and not any("-setup" in w or "-broker" in w for w in c) for c in (l.split() for l in log.read_text().splitlines()))
    result = runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60, cancelled=worker_started))
    assert worker_started() and result.reason == "harness_cancelled"
    assert (result.exit_status, result.exit_stage, result.final_kind) == (None, "-", "none")


def test_iv_a_client_that_exited_by_itself_with_137_or_minus_9_logs_137():
    for code in (137, -9):
        state = AttemptState(DIGEST)
        assert state.result(returncode=code, exited=True).exit_status == 137


def test_v_status_zero_and_a_failing_dsh_still_log_their_codes():
    state = AttemptState(DIGEST)
    assert (state.result(returncode=0, exited=True).exit_status, AttemptState(DIGEST).result(returncode=1, exited=True).exit_status) == (0, 1)


def test_iii_a_checking_runs_given_answers_log_a_dash(stand, capsys):  # noqa: F811
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    ends = events(err, "HARNESS_PASS_ENDED")
    assert len(ends) == 2 and all(e["exit_status"] == "-" for e in ends)


def test_iii_a_checking_runs_missing_answer_logs_a_dash(stand, capsys):  # noqa: F811
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {})
    ends = events(err, "HARNESS_PASS_ENDED")
    assert ends and all(e["exit_status"] == "-" and e["reason"] == "no_answer" for e in ends)
