---
id: T-170
title: A tab keeps syncing after its connection misses a ping
status: done
roadmap: R-05
created: 2026-12-16
updated: 2026-12-16
---

# T-170 · A tab keeps syncing after its connection misses a ping

## Goal

GitHub CI on `main` has been red since 2026-12-11 on the graph view's end-to-end tests, and the last run was stopped
at the job's 25 minutes. The cause is a defect of the product that CI showed: after the sync socket misses one ping, a
browser tab silently stops syncing until it is reloaded. It no longer receives changes made elsewhere, and its own
changes no longer reach the server. After this task the tab resumes by itself, and CI passes without a test skipped.

The cause, read in the installed sources and shown in logs:

- LiveStore's sync client (`@livestore/sync-cf` 0.5.0) has its socket client (`@livestore/utils` 0.5.0) ping the
  server every 10 seconds and close the socket when no frame has come between two pings. It then marks the backend as
  not connected and opens a new socket, but it takes the timeout for a passing fault and ends none of the requests
  under way: upstream issue livestorejs/livestore#1725, open.
- LiveStore's leader makes a pull or a push again only after it failed, and ignores its sync errors by default. So a
  live pull never ends, a pull that was receiving a page ends with an interruption that the leader takes as final, and
  a push never ends and holds every later push behind it.
- A missed ping is common while a browser takes in a large history: Effect's RPC client keeps at most 16 pages of 100
  events for the leader and stops reading the socket, pongs included, while they wait. On the two-core CI runner the
  graph view's tests, which open a tab on 7,157 stored events, stopped at 927 to 1,237 of the 1,346 things they wait
  for, in most red runs.

The fix is in our own code, with no dependency change: `apps/web/src/lake/resume.ts` ends a pull or a push with
LiveStore's `IsOfflineError` when its socket fails while it is under way (a watch on the backend's `isConnected`),
and a pull also when it ends with interruptions alone; the leader then makes it again on the new socket. The
graph view's tests wait up to 4 minutes for the history, clicking "Refresh" every 5 seconds, and the CI job may run
40 minutes instead of 25, because on the runner the unit tests alone take about 13 minutes and 25 stopped the job at
the 76th of 94 end-to-end tests. The tests' precondition that the Lake opened waits 15 seconds instead of 5: beside
the graph view's tests on the runner it took longer in two red runs.

## Acceptance criteria

- [x] Cause · The stall is reproduced under a CI-like load and its path is shown in the logs of the server, the
      socket client and the leader.
- [x] Failing first · Unit tests through Effect's real RPC client fail without the fix and pass with it: an idle
      live pull, a pull cut while a page arrives, a pull and a push sent between two sockets, and a push under way at
      the timeout that is sent again and lands.
- [x] Review · Two reviewers on different models pass the change.
- [x] Browser · In installed Chrome, during a fill of 5,000 invented notes and when idle, a tab whose server stops
      answering for 35 seconds receives everything afterwards, and a change made in the tab during the pause and one
      after it reach the server; on `main` they do not.
- [x] Suite · The full end-to-end suite passes on the final code, with no test skipped.
- [x] CI · The next CI run on `main` after the owner's push is green (the push is the owner's word).

## Evidence

- 2026-12-16 · Independent CI verification via GitHub CLI. Push run 49951355683 on main
  completed successfully at `1af9a4d70495212fcd45a12409526e04278f1901`. The `check` job reported success
  for `pnpm check`, `pnpm test:ci` and `pnpm build`.

- 2026-12-16 · Cause (Orchestrator, line 3): CI logs of the red runs read with the GitHub CLI (runs 48898316878,
  48966993544, 49110055790, 49123487181, 49140036749, 49766469950) failed two or three graph view tests each, mostly
  with "Received" 927, 976, 1,172 or 1,237 against 1,346; run 49766469950 was cancelled at 25 minutes after the 76th of
  94 end-to-end tests. In runs 48966993544 and 49123487181 a values test and a graph test failed the fixtures' 5-second
  check that the Lake opened; in run 49140036749 a values test timed out starting its server, beside the stalled graph
  tests. Reproduced locally with `CI=1` under background processor
  priority: `main` failed two of the four graph tests, at 961 and 1,237, and in a second run at 976 and 976. Logs added
  for the run (not kept in the code) showed, on the stalled tab, the socket client's "ping timeout", the pull's end
  about 30 seconds later with interruptions alone, and the leader taking it as final (`maybeShutdownOnError`, `ignore`),
  with no pull after it.
- 2026-12-16 · Unit tests (Orchestrator): `apps/web/src/lake/resume.test.ts`, 14 tests through Effect's real
  `RpcClient.make` over a protocol the test drives. Each part of the fix was removed in turn and at least one test
  failed: the pull's watch (3 tests), the push's watch (3), the interrupt conversion (1), the skip of the current
  value (1); the watch of round 2, which waited for connected then not connected, failed the two tests of a request
  sent between two sockets. `pnpm check` clean; the web unit suite 395 of 395 (Sonnet reviewer, round 3), 396 of
  396 after the rebase onto `main`.
- 2026-12-16 · Review (Verifiers): Opus and Sonnet, four rounds. Round 1, on a fix of the interrupted pull alone: the
  Opus reviewer FAIL, finding that an idle live pull and a push under way hang as well (HIGH, MED) and that the tests
  imitated Effect's internals (MED); the Sonnet reviewer PASS with three MED notes (a test that guards nothing of ours,
  the route of the interruption as the comment told it, the workflow comment's figures) and three LOW. Round 2, with the
  watch on `isConnected` and the push: Opus FAIL on a request sent between two sockets (MED), Sonnet PASS with two MED
  notes on the end-to-end comment (a stale path, an unsourced rate) and LOW notes. Round 3: both PASS. Round 4, comments
  only: both PASS. Round 5, the fixtures' 15-second wait: both found the comment's "three runs" to be two (run
  49140036749 failed elsewhere, starting a server) and nothing else; corrected.
- 2026-12-16 · Browser (Verifier, Sonnet): installed Chrome driven by Playwright, two stands from the same server code,
  one with `main`'s web app and one with the fix; the server process was paused (`SIGSTOP`) for 35 seconds, so its
  pongs stopped and the socket client's ping timed out, then resumed. Tab A watched 5,000 invented notes (15,027
  events) and tab B was open on the files.

  | Case | `main` | Fix (final build) |
  |---|---|---|
  | Pause during the fill (about 2,550 events in) | both tabs stayed at 854 files for good; after the fill 4,146 missing | both tabs followed the server; 5,000 of 5,000, none missing or extra |
  | Idle: 3 notes added after a pause | 0 of 5 in either tab after 121 s | 5 of 5 in both tabs within 6 s |
  | Push: a type made in tab A during the pause, another 20 s after | neither reached the server | both on the server (events 15,044 and 15,045) and in tab B |

  On `main` steps two and three start from tabs already stopped by the first pause. The fix's worker logged "Sync: the
  sync connection was lost during the pull/push" at each pause. The same scenario on the round-2 build (the report's
  first section) gave the same results. Event counts and the pushed types were read again from the stands'
  `sync.sqlite` by the Orchestrator.
- 2026-12-16 · Suites (Orchestrator), `CI=1` under background priority: the graph view's tests 4 of 4 (4.6, 4.7 and
  3.2 minutes, WebGL 10 s) on the fix of the pull; the full suite on the final code 90 of 94, the 4 others failing
  the fixtures' 5-second check that the Lake opened. That check is at its edge here for both builds: over 24 openings
  each, `main` took a median of 5.25 s and the fix 5.07 s, 15 and 14 over 5 s, and no opening logged the fix's
  warning; on CI the same check failed in two red runs (above). With the wait at 15 seconds the six tests that had
  failed it here passed 18 of 18 under the same load. At normal priority with `CI=1` (2 workers) the full suite on
  the final code passed 94 of 94 in 3.4 minutes, none skipped (`retries: 0`).

## Work log

- 2026-12-16 · Orchestrator (line 3): opened on the product session's word for the owner's request to fix the red CI
  at its root. Found the stall and its path; fixed it in our code, first for a pull cut while a page arrives, then, on
  the Opus reviewer's findings, for an idle pull, a push (the product session folded the upstream issue's push hang
  in, as it needs no dependency change) and a request sent between two sockets. No patch, lock or workspace change.
  The graph view's tests wait longer and the CI job may run 40 minutes. Left: the CI run after the owner's push.
- Findings, not fixed here: the web unit test `src/graphView/model.test.ts` takes about 5 minutes on the CI runner,
  the larger part of the web suite's time there; a tab open while the server records a burst of events catches up
  slowly, because each live batch goes as a page of its own (a merge of batches on the server, tried in a throwaway
  copy, made that catch-up immediate).
- 2026-12-16 · Orchestrator closed the task after independent verification of the last criterion on the pushed revision.
