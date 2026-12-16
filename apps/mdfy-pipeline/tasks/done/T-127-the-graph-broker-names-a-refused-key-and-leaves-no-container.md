---
id: T-127
title: The graph module's Harness broker names a refused key and leaves no container behind
status: done
roadmap: R-04
created: 2026-12-14
updated: 2026-12-16
---

## Goal

The graph module (`apps/graph`) has its own Harness broker with the two defects T-123 and T-124 fixed in this module: an
upstream 401 ends as an invalid answer, and a hard stop leaves the broker container running. Waits for the parallel line's change of the same broker to reach
`main`.

## Acceptance criteria

- [x] A 401 ends the graph's Harness pass as a refused key, after one request.
- [x] After a hard stop no broker container of the graph runs, and the next start removes the leftovers.
- [x] When the server that started the graph dies, the graph's paid requests stop within a bounded time, measured live
  (the product session, 2026-12-16; SPEC-096 amendment (m), AC-50 and AC-52).
- [x] Two reviewers on different models, and a live check with invented data and a deliberately refused key, at most
  USD 0.30 (the product session, 2026-12-16).

## Evidence

- 2026-12-16, Architect (Opus), investigation at `be131c1`, invented data, a loopback stub in place of the provider, an
  invented key in an invented variable, no paid call; the scratch scripts and logs are kept outside the repository.
  - Refused key, broker alone: an upstream 401 is answered 502 `upstream` with no `denied` row and no latch, and the next
    request is forwarded, on Go's form and on the OpenRouter form; on OpenRouter each 401 books its reservation.
  - Refused key, one note run (`process --route harness`, real runner, broker and `dsh` worker in the pinned image): 3
    passes of 6 requests (18), each `harness_upstream` with exit status 1, `NOTE_RUN_FINISHED result=not_done
    reason=model_unavailable`, exit 7, no `HARNESS_BROKER_REFUSED` line, the key in no line. The page would show the code
    `model_unavailable`, which has no words. Not an "invalid answer": the cause is unnamed and costs three passes.
  - Hard stop, graph process killed (SIGKILL of its group during pass 1): the Docker clients ended within 2 s, the worker
    container about 17 s after the kill, the broker container ran to its deadline (about 600 s), both volumes stayed,
    and a later Harness command removed nothing (the graph labels and lists nothing).
  - Hard stop, server gone (simulated: the graph detached, its output pipes without a reader): the graph ran its whole
    note run (three passes, 412 s), then cleaned up; nothing in it watches the process that started it.
  - Hard stop, server killed (measured again as `GraphRun.ts` starts the graph: a Node parent, `spawn` detached, stdout and
    stderr piped; the Node parent killed with SIGKILL during pass 1; the stub answering 401 after 20 s): 17 more model
    requests reached the stub in the 387 s after the kill; the graph ended its note run (exit 7) about 409 s after the
    kill and only then removed its containers and volumes.
  - The server's output-line reader (`readOutputLine`, run under vitest on real `process` lines): a line with `stopped` as
    a reason, as `process` writes it on every early stop, and the CLI's exhausted-allowance line, are not decoded; the
    counts then come from the log and an exhausted allowance reads as "no credit". Fixed in amendment (m)'s m3.
  - Written as SPEC-096 amendment (m) (m1 refused key, m2 containers, volumes and the server's death; AC-44 to AC-52),
    status draft. Revision 2 after reading 1, revision 3 after reading 2: AC-44 to AC-53.

- 2026-12-16 · Implementer (Sonnet) built amendment (m) tests first: each criterion's tests (AC-44 to AC-50, AC-53) fail
  on a copy of the code before the change (the Implementer's report, column "Failing first", outputs kept outside the
  repository) and pass after. Files: `harness/{broker,runner,route,stub_broker}.py`, the graph's tests (new
  `test_t127_*.py`), `apps/graph/AGENTS.md` (Harness section), `apps/server/src/GraphRun.ts` and
  `apps/web/src/graphRunWords.ts` with their tests; no file of `kos_graph` outside `harness/`.
- 2026-12-16 · Review, two reviewers (Opus and Sonnet), each given the request in the product session's words; mutation
  checks only in copies outside the working tree. Round 1: Opus 0 blocking, 2 should-fix (AC-51 could not pass on one
  note; two rules whose tests a mutant passed), 7 nits; Sonnet 0 blocking, 1 should-fix (the same AC-51 wording), 2 nits.
  AC-51 now presses on two invented notes (the Orchestrator's correction in the amendment); the two rules got tests that
  fail on the mutants. Round 2: both pass. The Orchestrator's full graph run then found a regression the change caused
  (`test_harness_repeat.py::test_37`: the stub broker read a standard input with no descriptor as a host that is gone);
  the stub and the broker now take the descriptor first and watch nothing without one, with tests; the pipeline's twin of
  that reading is T-168. Round 3: Sonnet passes; Opus one should-fix (the agreement test with the pipeline's copy checked
  fragments only), answered by a whole-body comparison, which Opus accepts in its round-3b note and Sonnet in its
  reply.
- 2026-12-16 · Live check (AC-51, AC-52; a Verifier on Sonnet) on a fresh synthetic stand of this line, the Harness route
  on OpenCode Go, two invented notes: PASS. AC-51: one request, `HARNESS_MODEL_OUTCOME status=401`,
  `HARNESS_BROKER_REFUSED reason=key_refused status=401 permanent=true`, one pass, `NOTE_RUN_FINISHED result=not_done
  reason=harness_key_refused`, Harness cost 0; the page says the provider did not accept the key and one note was not
  started; the invented key in no log line. AC-52 (a), the graph's process killed during pass 1: the broker stopped by
  1.6 s, the worker ended by its own clock at 17.2 s, the two volumes were removed by the next press
  (`HARNESS_LEFTOVERS_SWEPT volumes=2`). AC-52 (b), the server killed during pass 1: at the first poll after the kill
  (1.8 s) the broker, the worker, the graph's process and the volumes were gone, so no model request left later than
  1.8 s after the server's death (bound 15 s); the press after the restart was not refused `store_in_use`. Spend: USD
  0.0108 measured (the two notes' Enrich); each kill press ran with `app_spend_cap = 0.144` instead of the spec's 0.15, so
  the whole check is bounded by USD 0.299. The Orchestrator re-read the stand's log: three refused presses, one sweep of
  two volumes, every press at cap 0.144, no container of the stand left. Two needs of the stand's setup, not defects of
  this task: the button needs the `extract_graph` job configured beside `extract_graph_harness`, and `process` needs the
  instance's owner recorded (`owner_missing`).
- 2026-12-16 · Live check rerun on the final tree (AC-52 (a) and (b), the same Verifier, at the product session's word: the
  host-watch fix came after the first run). The graph needs a pass budget of at least USD 0.09 (`MIN_PASS_USD`), so each
  kill press ran with `app_spend_cap = 0.10`. (a) The graph's process killed 0.9 s after pass 1's first request: the
  process gone at the first poll (0.6 s), the broker and worker by 1.6 s, the two volumes removed by the next press
  (`HARNESS_LEFTOVERS_SWEPT volumes=2 containers=0`). (b) The server killed 0.8 s after the first request: at 1.45 s the
  broker, the worker, the graph's process and its volumes were gone (bound 15 s and 30 s); the press after the restart was
  not refused `store_in_use`. PASS both. No model outcome was relayed before either kill and the refused presses cost 0,
  and every kill came within 1 s of its pass's first request, before any reply, so the whole live check, both runs,
  measured USD 0.0108 (the Enrich setup). The Orchestrator re-read the stand's log (two sweeps of two volumes, four starts at cap 0.10)
  and found no container or volume of the graph's Harness label left.
- 2026-12-16 · Suites on the final change: the graph's tests (`PYTHONPATH=apps/graph/src
  apps/mdfy-pipeline/.venv/bin/python -B -m pytest apps/graph/tests`, the real-Docker file included) 2277 passed,
  3 skipped (no Enrich runtime named); server vitest 1141 passed, web 382 passed, `pnpm check` exit 0; afterwards no
  container with the Harness label. After the rebase on `main` with T-131 (two conflicts kept both sides: a list of known
  log fields and STATE's lines): the graph's tests 2310 passed, 3 skipped; `GraphRun.test.ts` 88 passed.

## Work log

- 2026-12-14, Orchestrator: created at the product session's word, after the acceptance of T-122 to T-124.
- 2026-12-14, Orchestrator. Open point: the Harness model id `deepseek/deepseek-v4.1-flash` is fixed in code in both
  modules (the pipeline's broker, worker, Enrich and `model_config.HARNESS_MODELS`; the graph's `harness/pins.py`, broker,
  runner, stub broker and probe), so a dated version such as `-1214` would be refused (`route_refused`). The stands
  stay on OpenCode Go, whose id is the pinned one; a fixed version, if the owner wants one, is a task of its own.
- 2026-12-16, Architect (Opus): investigated both defects by measurement (Evidence) and wrote SPEC-096 amendment (m),
  draft, for a Verifier's reading. The graph imports the standard library only, so SPEC-109's code is copied into
  `harness/` and kept equal by the agreement test; the change stays in `harness/` but for the page's words
  (`graphRunWords.ts`) and, for the server's death only, `GraphRun.ts`. SPEC-096's header still says `ready`: restoring
  `draft` is the Orchestrator's act.
- 2026-12-16, Architect (Opus): reading 1 of amendment (m) (Verifier, Opus): not ready, 2 blocking, 9 to fix, 10 notes;
  all applied in revision 2, recorded in the amendment's corrections. B1: the host books a 401 at 0 on the OpenRouter form
  too (`AttemptState._charged`). B2: the sweep's failure is a failed listing (`listing_failed`). Open question m-3 measured,
  real, and fixed in the amendment (m3, AC-53). The server's death measured as the server starts the graph, and its bound
  named (no model request later than 10 s after it, the graph gone within 30 s; AC-50, AC-52). The amendment stays draft.
- 2026-12-16, Architect (Opus): reading 2 of amendment (m) (Verifier, Opus): not ready, 1 blocking, 3 to fix, 4 notes;
  all applied in revision 3, recorded in the amendment's corrections. Blocking: AC-50 (b)'s stub now answers 500 (retried,
  not latched) and the command starts through `uv run` as the server starts it, so the test fails without m2.6. The
  server-death bound is the one the code can keep in the worst case: no model request later than 15 s after the server's
  death (a few seconds usually), the graph gone within 30 s. AC-52 (b)'s spend is an upper bound from the relayed lines;
  its polls are every second for 30 s. The amendment stays draft.
- 2026-12-16, Architect (Opus): reading 3 of amendment (m) (Verifier, Opus): 1 blocking, 1 note; applied in revision 4.
  Each live kill press runs with `app_spend_cap = 0.15`, so the live checks spend at most USD 0.30 by construction.
  Checked in the code: the cap is enforced by the graph itself (the route's per-pass budget and the broker's `limit`), not
  by the server, so it holds after either is killed; a refused-key press books 0. The note on AC-50 (b)'s in-process Lake
  is applied. The amendment stays draft.
- 2026-12-16, Orchestrator (line 5): amendment (m) marked ready after the Verifier's reading 4; built by the Implementer
  (Sonnet) tests first, three review rounds, the regression of the stub's host watch fixed, the live check passed, and
  the pipeline's twin of that reading recorded as T-168. Stopping point: done.
