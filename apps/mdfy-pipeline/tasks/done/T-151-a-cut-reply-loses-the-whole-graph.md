---
id: T-151
title: A cut reply loses the whole graph
status: done
roadmap: R-07
spec: SPEC-104
created: 2026-12-15
updated: 2026-12-16
---

## Goal

On the graph's Harness route a pass whose model reply is cut at the output cap keeps nothing, and the note ends `not_done
harness_failed`: in T-147 two of sixteen short notes lost their whole graph this way. Fix the cause before the volume run on
today's settings, so that a note never loses its whole graph without a reason in the log. The product session's word: a defect,
not a new function.

## Acceptance criteria

- [x] AC-1 The facts are recorded before any spend: the notes' size, what filled the output, and the largest output the model allows
- [x] AC-2 The fix is chosen by those facts and written as an amendment of SPEC-104, marked ready by a Verifier before code
- [x] AC-41 A reply cut at the cap is never handed to the worker; the request is asked again once with B's sampling, the retry's reply is written whole, and the worker is kept awake
- [x] AC-42 A second cut stops the pass at once with `reply_cut`; the retry's refusals reach dsh as named error events; a draft's written parts are collected; the note names the reason
- [x] AC-43 With no cut, nothing sent or fingerprinted changes, and the worker reads the same data lines
- [x] AC-44 Live, within USD 0.30: on the two notes T-147 lost, no pass keeps nothing without a named reason, and dsh is never timed out by a hold

## Evidence

- AC-1: the facts are in the work log below (2026-12-15), recorded by the Orchestrator (Opus) from T-147's and T-140's
  logs, before any spend.
- AC-2: SPEC-104 amendment C12 (AC-41 to AC-44), drafted by an Opus agent from those facts and read by a Verifier (Opus) in
  three rounds; round 3 marked it ready, with one correction carried in (`held_seconds` in `FORMS`). At the product session's
  word a cut reply from a denied provider got its own value, `withheld=denied_provider`, instead of a second meaning of `stop`.
- AC-41 to AC-43 (SPEC-104): a test fails before the fix and passes after it. A Sonnet agent wrote the code failing-first
  and reported 41 new tests failing on `5e231a3`; the Sonnet reviewer found 48 of the 49 C12 tests fail on the old sources,
  and the new denied-provider test fails on the old code. Reviews: Opus OK at round 6, Sonnet OK at round 4. On the final
  tree (`5e231a3` plus this change), run again on 2026-12-16 before the commit:
  the graph suite 2,221 passed and 3 skipped, `pnpm check` exit 0, the server's vitest 1,122 passed in 53 files.
- AC-44 (SPEC-104), live on 2026-12-16 on a fresh copy of T-147's stand, with `5e231a3` plus this change, on Go's
  `deepseek-v4.1-flash` (version unconfirmed), at the defaults, `process --again --route harness --spend-cap 0.10`; the
  scripts written, run and judged by the Orchestrator (Opus), read by a Sonnet verifier (ready at round 2) and dated before
  the first paid call:
  - six runs, alternating the two notes T-147 lost, each on the store the earlier runs left; the stop came after six runs,
    since replies had been held over 45 s (92.5 s and its retry's 49.3 s). Spend USD 0.09778 (the sum of the six
    `harness_cost`), within 0.30;
  - every run `done`, every pass `described`; no `harness_worker_exit` and no `harness_failed` in any run;
  - one cut: in the second run on the plan note (run 4), pass 1 request 6 ended `finish=max_tokens` at 16,384 tokens,
    `withheld=retry`, held 92.5 s; the same request (same `sig`) was sent again at temperature 1.0 and top_p 0.95, held
    49.3 s, ended `tool_use` with 8,172 tokens, `delivered=ok`, and the pass went on and described: **recovered 1 of 1**;
  - the dated judge script passes all four of AC-44's bars on the six runs' logs;
  - each note's result, in percent of the reachable items the persona scorer found (T-147's "F1 per note"), beside T-147's
    A and B: grok-homelab 100, 100, 100 (A 0, B 75); potok-4-plan 82.4, 100, 100 (A 0, B 100).

## Work log

- 2026-12-15, Orchestrator: opened at the product session's word after T-147. Facts from T-147's and T-140's logs, no spend:
  the two notes are short (input files of 3,702 and 2,795 characters; the eligible text the graph reads, `eligible_chars` of
  `NOTE_READ`, 3,575 and 2,537); in each, the fifth reply is one `bash` tool call of exactly 16,384
  tokens, cut at the cap, after which the worker exits and the pass ends `no_output / harness_worker_exit`; a draft-writing reply
  is 1,500 to 3,500 tokens on every other note and on these notes under B's sampling, and in T-140 the same grok note was cut at
  16,384 under A (1 run of 3) and at 32,768 under thinking with a doubled cap (2 of 2). The reply's text is not kept anywhere.
  So the cut is a runaway, not too much to say: raising the cap or splitting the note does not reach it. The module allows a cap
  of up to 32,768, which Go accepted in T-140; listings outside OpenCode's own pages give the model 384,000 output tokens.
- 2026-12-16, Orchestrator: AC-44's live check passed (Evidence). The change is committed with this record.
  The task's AC-3 and AC-4 became SPEC-104's AC-41 to AC-43 and AC-44, which the task must cover; the old AC-3's suites,
  check and reviews stay in Evidence.
  Deviations: none from SPEC-104 C12. The live-check script exits 1 after its last run (its closing test of the run ceiling
  is false when the ceiling was not reached), with no effect on the runs or the judge. The scoring exports were first
  written beside the run logs, where a later run of the judge read their logs as runs and printed "not met" with no bar
  failing; they were moved apart, and the judge passes again.
