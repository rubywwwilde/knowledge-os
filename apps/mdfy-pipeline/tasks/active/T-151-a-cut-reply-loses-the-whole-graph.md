---
id: T-151
title: A cut reply loses the whole graph
status: active
roadmap: R-07
spec: SPEC-104
created: 2026-12-15
updated: 2026-12-15
---

## Goal

On the graph's Harness route a pass whose model reply is cut at the output cap keeps nothing, and the note ends `not_done
harness_failed`: in T-147 two of sixteen short notes lost their whole graph this way. Fix the cause before the volume run on
today's settings, so that a note never loses its whole graph without a reason in the log. The product session's word: a defect,
not a new function.

## Acceptance criteria

- [ ] AC-1 The facts are recorded before any spend: the notes' size, what filled the output, and the largest output the model allows
- [ ] AC-2 The fix is chosen by those facts and written as an amendment of SPEC-104, marked ready by a Verifier before code
- [ ] AC-3 A test fails before the fix and passes after it; the graph suite, `pnpm check` and the reviews pass
- [ ] AC-4 Live, within USD 0.30: on the two notes T-147 lost, no pass keeps nothing without a named reason in the log

## Evidence

## Work log

- 2026-12-15, Orchestrator: opened at the product session's word after T-147. Facts from T-147's and T-140's logs, no spend:
  the two notes are short (input files of 3,702 and 2,795 characters; the eligible text the graph reads, `eligible_chars` of
  `NOTE_READ`, 3,575 and 2,537); in each, the fifth reply is one `bash` tool call of exactly 16,384
  tokens, cut at the cap, after which the worker exits and the pass ends `no_output / harness_worker_exit`; a draft-writing reply
  is 1,500 to 3,500 tokens on every other note and on these notes under B's sampling, and in T-140 the same grok note was cut at
  16,384 under A (1 run of 3) and at 32,768 under thinking with a doubled cap (2 of 2). The reply's text is not kept anywhere.
  So the cut is a runaway, not too much to say: raising the cap or splitting the note does not reach it. The module allows a cap
  of up to 32,768, which Go accepted in T-140; listings outside OpenCode's own pages give the model 384,000 output tokens.
