---
id: T-153
title: The service stops without aborting Python
status: done
created: 2026-12-15
updated: 2026-12-15
roadmap: R-05
---

# T-153 · The services stop without aborting Python

## Goal

An orderly stop of the server ends the pipeline service and the search service with status 0, every time: no abort, no
crash report, no status hidden by an abort. Found by a parallel line on its stands and on a reference stand without its
change; the product session took it as a fix under the owner's freeze (decision 397: fixes only).

## Acceptance criteria

- [x] Tests · A `serve` with `MEMORY_OS_EXIT_WITH_HOST=1` stopped by SIGTERM while its host keeps stdin open exits 0
  three times in a row, and so does search's `kos-search serve` with `KOS_SEARCH_EXIT_WITH_HOST=1`; a Harness broker
  that ends at its deadline with stdin open exits 0; all three fail on the code before the change (status -6).
- [x] Live · On an invented stand with no models, three orderly stops of the server (SIGTERM to the server, which stops
  its children while their pipes are open) log `CHILD_EXIT` with `exit_code` 0 for the pipeline and for search, and
  leave no new crash report of their Python; with the code before the change the same stop logs 134.

## Evidence

- 2026-12-15 · Facts, no spend. Every crash report of the service's Python today (macOS; the earliest, at 07:58, before
  the parallel line's change) is the same: the main thread aborts in `_enter_buffered_busy` while closing a buffered
  stream at interpreter shutdown (`textiowrapper_dealloc`, `_io__Buffered_close`), and the daemon thread `host-watch` is
  blocked in `_io__Buffered_read`. That thread is `cli.py`'s `_watch_host`, which with `MEMORY_OS_EXIT_WITH_HOST=1`
  reads `sys.stdin.buffer` to stop when the host's pipe closes; the read holds the buffered stdin's lock while it
  blocks. When the service exits while the host's pipe is still open, the close of stdin at shutdown waits about 1 s for
  that lock and then Python aborts ("could not acquire lock ... at interpreter shutdown, possibly due to daemon
  threads"), status 134. It is stdin, not stdout, and it is not a race: the thread holds the lock for its whole blocked
  read. It reached every exit of `serve` after the watch started while the pipe was open, not only a stop: a refusal
  such as `invalid_instance` or `bind_failed` and an abort of the worker (status 4, `WORK_ABORTED`) also ended as 134,
  so the host never saw their own status. One report shows the thread already past its read (end of file during
  shutdown) and still holding the lock. `harness_broker.py`'s `_watch_host` reads the same way and aborts when the
  broker ends at its deadline with stdin open; the broker runs in the Harness container on that image's Python and
  nobody reads its status, so its part of the fix is for runs on this machine, such as the tests.
- 2026-12-15 · Counter-check on the stand, code before the change, no spend. Stopping the stand through the preview
  tools gave no abort: the server's own end closes the services' stdin at the same moment, the watch reads end of file
  and leaves the read, and nothing holds the lock. An orderly stop does abort: SIGTERM to the server made it log
  `INTAKE_STOPPED reason=host_shutdown`, SIGTERM to each service, the pipeline's `STOPPED status=0`, and then
  `CHILD_EXIT exit_code=134` for the pipeline and for search, with a crash report for each service's pid. That is how a
  service manager stops the server, and how the server restarts a service. Search (`apps/search`, `cli.py`) has the same
  watch with the same buffered read; it is fixed here the same way.
- 2026-12-15 · Tests before and after the change. From this module, `uv run --locked pytest -q -p no:cacheprovider
  tests/test_host_gone.py` on the code before the change fails the new test with status -6 after the service's own
  `STOPPED status=0` and a "Fatal Python error" on stderr; after it, 3 passed. `tests/test_spec109_containers.py` with
  `harness_broker.py` as before the change fails the new test with `assert -6 == 0`; after it, 9 passed. From
  `apps/search`, `tests/test_host_gone.py` before the change fails the new test with `assert -6 == 0` and "Fatal Python
  error: _enter_buffered_busy: could not acquire lock for <_io.BufferedReader name='<stdin>'>"; after it, 3 passed.
  Reviewers confirmed each on copies of the earlier files; one stopped the old service directly with SIGTERM eight
  times, eight aborts, and the descriptor read three of three clean.
- 2026-12-15 · Live check by a separate agent (Sonnet), invented stand, no models, USD 0. Three orderly stops (SIGTERM
  to the server; the third while an invented 2 MB text was just handed over, `SUBMITTED`): each logged `INTAKE_STOPPED`,
  `TERMINATE` for both services, the pipeline's `STOPPED`, and `CHILD_EXIT` with `exit_code` 0 and no signal for the
  pipeline and for search; no crash report carries any of the stand's pids (new reports in that time belonged to other
  stands' processes).
- 2026-12-15 · The full suites on the final code. After round 2, search's suite passed (854 passed, 5 skipped) and the
  module's failed 5 Harness broker tests (`test_harness_spec095.py`, `test_harness_spec095_size.py`): their stand-in for
  the host's pipe, `HeldStdin`, kept the broker's watch waiting by overriding `read1`, which the new watch no longer
  calls, so the watch ended at once and the broker stopped before serving. The broker now takes the descriptor from
  `sys.stdin.buffer` (the same fd 0 for a real broker), and `HeldStdin` gives the read end of a pipe whose write end
  stays open, as the host's pipe does; the five tests pass. The module's full suite on the final code: 3675 passed, 23
  skipped, none failed (29 benchmark tests deselected by the module's default options).
- 2026-12-15 · Reviews, as blocking/should-fix/nit counts. Round 1, the pipeline's two watches: Opus 0/3/3, Sonnet
  0/1/3. Round 2, after search's fix and the records: Opus 0/4/4, Sonnet 0/1/3. Round 3, the broker's descriptor and
  `HeldStdin`: Opus 0/1/2, Sonnet 0/0/2. Every should-fix was in the records and is settled here, and round 3's comment
  nits are taken in the broker's comment; the code was approved in every round. The live check ran on the code of round
  2; round 3 changed only the broker, which runs in a Harness call (a paid model) and not on a stand without models, and
  its tests. A last check of the broker's comment and these records: Sonnet 0/1/2, settled.

## Findings

- Not fixed here, a smaller risk of the same kind. Daemon threads that write log lines to stderr and are joined only for
  a while at a stop can be frozen mid-write at exit; then stderr's lock is held and the close of stderr aborts the same
  way. In the pipeline: the door's worker (joined for 0.2 s) and the Harness leftovers sweep. In search: `vectors`
  (joined for 10 s) and the job supervisors (5 s) with their workers. None of today's crash reports shows it; a stop
  during a running unit or job is where it would appear. Hardening it (longer joins, or a flush and an exit that skips
  the interpreter's close of the streams) is a change of the stop's design, left for a task of its own if a crash report
  shows it.
- Seen in the live check, not a defect: after SIGTERM the server itself exits with status 130. The server runs under
  Effect's `NodeRuntime.runMain`, whose teardown gives 130 to an exit made only of an interruption (a signal) and 1 to
  a failure that sets no exit code of its own (`Runtime.defaultTeardown` in `effect`; the server sets none), so 130
  marks the requested stop and hides no other status. The product session decided it needs no task unless it is shown
  to hide one.

## Work log

- 2026-12-15 · Orchestrator (line 5) · Opened at the product session's request. The three watches of stdin (the
  pipeline's `serve`, the Harness broker, search's `serve`) now read stdin's descriptor with `os.read`, which holds no
  lock of the interpreter's streams; the three new tests fail before the change and pass after it. Reviewed in three
  rounds and checked live on the stand; done.
