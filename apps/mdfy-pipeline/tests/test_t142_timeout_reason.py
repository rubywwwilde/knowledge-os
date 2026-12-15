"""T-142: a Harness pass that runs out of time is named a timeout, never `source_unreadable`.

The fault seen live: the pass hit its time and stopped (`harness_timeout`). The worker's child had just exited and was not yet
reaped. On macOS `killpg` then refuses the signal (EPERM). That `PermissionError` replaced the timeout. It left the run as an
`OSError`, which the describe step read as a fault of the source. Offline: no container, no model, no network."""

import errno
import os
import time

import pytest

from memory_os import door_steps, harness_enrich, harness_worker
from test_harness_amendment10 import Trace, docx_items, files, harness_roles, stored, stub_page_job  # noqa: F401
from test_harness_spec095 import BASE, HEADER, KEYS
from test_harness_spec095 import clean  # noqa: F401  (autouse: the pilot cap and a clean environment)


def _exited(pipe):
    """Wait until the child has exited, without reaping it: it is left a zombie that leads its own group."""
    os.waitid(os.P_PID, pipe.process.pid, os.WEXITED | os.WNOWAIT)


def _refused(pid, sig):
    raise PermissionError(errno.EPERM, "Operation not permitted")


def test_closing_a_child_that_exited_between_poll_and_killpg_does_not_raise(monkeypatch):
    pipe = harness_worker._Pipe("/bin/sh", ["-c", "exit 0"], b"")
    _exited(pipe)
    real = pipe.process.poll
    first = [True]

    def poll():                     # the race: `poll` saw it running, and it exited before `killpg`
        if first[0]:
            first[0] = False
            return None
        return real()

    monkeypatch.setattr(pipe.process, "poll", poll)
    monkeypatch.setattr(harness_worker.os, "killpg", _refused)     # what macOS answers for that group
    pipe.close()
    assert pipe.process.returncode == 0


def test_closing_a_child_still_exiting_when_the_signal_is_refused_waits_for_it(monkeypatch):
    """The live check's window: macOS refuses the signal while the client is still exiting, so `poll` right after the refusal
    still sees it running. A real Docker client hit it in 3 to 4 of 100 timeouts with a check that polled once."""
    pipe = harness_worker._Pipe("/bin/sh", ["-c", "sleep 0.5"], b"")
    monkeypatch.setattr(harness_worker.os, "killpg", _refused)
    pipe.close()
    assert pipe.process.returncode == 0


def test_a_refused_signal_to_a_child_still_running_is_still_raised(monkeypatch):
    pipe = harness_worker._Pipe("/bin/sh", ["-c", "sleep 30"], b"")
    monkeypatch.setattr(harness_worker.os, "killpg", _refused)
    try:
        with pytest.raises(PermissionError):
            pipe.close()
    finally:
        monkeypatch.undo()
        os.killpg(pipe.process.pid, 9)
        pipe.process.wait(timeout=5)


@pytest.mark.skipif(not hasattr(os, "waitid"), reason="needs waitid to leave the child unreaped")
def test_the_real_signal_to_an_unreaped_child_does_not_raise(monkeypatch):
    """The same race with the real `killpg`: on macOS it refuses (EPERM), elsewhere it may succeed. Either way close is quiet."""
    pipe = harness_worker._Pipe("/bin/sh", ["-c", "exit 0"], b"")
    _exited(pipe)
    real = pipe.process.poll
    first = [True]

    def poll():
        if first[0]:
            first[0] = False
            return None
        return real()

    monkeypatch.setattr(pipe.process, "poll", poll)
    pipe.close()
    assert pipe.process.returncode == 0


def _run_with(monkeypatch, generate):
    monkeypatch.setattr(harness_enrich, "generate", generate)
    events = []
    raw = BASE.encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    trace = lambda importance, name, **facts: events.append((name, facts))  # noqa: E731
    with pytest.raises(harness_enrich.HarnessFailure) as failure:
        harness_enrich.run(BASE, spans, dict(HEADER), KEYS, trace, time.monotonic() + 10**6, None, lambda: None,
                           reader="text")
    return failure.value, events


def test_passes_that_all_run_out_of_time_end_model_timeout(monkeypatch):
    def generate(*, event, **call):
        event("harness_stop", reason="timeout")
        raise RuntimeError("harness_timeout")

    failure, events = _run_with(monkeypatch, generate)
    ended = [f for n, f in events if n == "HARNESS_PASS_ENDED"]
    assert len(ended) == 3 and all(f["reason"] == "harness_timeout" for f in ended)
    assert (failure.reason, failure.detail) == ("model_timeout", "harness_no_description")


def test_a_timeout_beside_another_empty_pass_stays_as_before(monkeypatch):
    codes = iter(["harness_timeout", "harness_worker_failed", "harness_timeout"])

    def generate(*, event, **call):
        raise RuntimeError(next(codes))

    failure, _ = _run_with(monkeypatch, generate)
    assert (failure.reason, failure.detail) == ("model_answer_invalid", "harness_no_description")


def test_an_os_error_from_the_harness_run_is_not_named_a_fault_of_the_source(tmp_path, monkeypatch, stub_page_job,
                                                                             harness_roles):
    row, _, _ = stored(tmp_path, monkeypatch, "docx", files.docx(["First paragraph.", "Second paragraph."], pictures=[files.png(1)]), docx_items())

    def run(*args, **options):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(harness_enrich, "run", run)
    trace = Trace()
    result = door_steps._describe_harness(row, harness_roles, trace, 10**12, None, "synthetic")
    assert (result.outcome, result.reason) == ("failed", "unexpected")
    [line] = trace.of("HARNESS_NOT_PUBLISHED")
    assert line == {"reason": "unexpected", "error_class": "PermissionError"}


def test_a_source_that_changed_during_the_run_is_still_a_fault_of_the_source(tmp_path, monkeypatch, stub_page_job,
                                                                              harness_roles):
    row, _, _ = stored(tmp_path, monkeypatch, "docx", files.docx(["First paragraph.", "Second paragraph."], pictures=[files.png(1)]), docx_items())

    def run(*args, **options):
        raise door_steps.SourceError("source_changed")

    monkeypatch.setattr(harness_enrich, "run", run)
    result = door_steps._describe_harness(row, harness_roles, Trace(), 10**12, None, "synthetic")
    assert (result.outcome, result.reason) == ("failed", "source_changed")
