---
id: T-165
title: After a cut, the pass keeps the retry's sampling
status: done
roadmap: R-07
spec: SPEC-104
created: 2026-12-16
updated: 2026-12-16
---

## Goal

In the volume run's first press on the graph's Harness route, two passes were cut a second time by a later request sent again at
temperature 0, and stopped with nothing more kept; one of them was its note's only pass. The retry at B's sampling had already come
back short every time. Keep B's sampling for the rest of a pass once it has been cut, so a runaway at temperature 0 does not come
back in the same pass. The orchestrating session's word (2026-12-16): a fix, approved with one Verifier reading, two reviewers and a
live check on three of the cut notes within USD 0.30.

## Acceptance criteria

- [x] AC-1 The facts are recorded before any spend: the provider's real output limit, the replies' lengths, and which notes and passes made the long ones
- [x] AC-2 The fix is written as an amendment of SPEC-104 (C12.11) and marked ready by a Verifier before code
- [x] AC-45 After a pass's first cut, its later requests carry B's sampling; before it, and in a pass with no cut, nothing sent changes
- [x] AC-46 Live, within USD 0.30: on the three notes the volume run's first press cut, no request after a first cut is sent at the pass's temperature

## Evidence

- AC-1: the work log below (2026-12-16), recorded by the Orchestrator (Opus) from the first press's log and Go's public model list,
  before any spend.
- AC-2: SPEC-104 amendment C12.11 (AC-45, AC-46), written by the Orchestrator (Opus) from those facts and read by a Verifier (Opus)
  twice: reading 1 found one blocking finding (the sampling was chosen when the request was rebuilt, not when it was reserved, so a
  request at temperature 0 could follow the cut's log row), applied with the reading's option A and six notes; reading 2 marked it
  ready with three notes, applied.
- AC-45: `apps/graph/tests/test_spec104_c12_after_cut.py`, cases (a) to (h), the no-cut case and one of `after_cut`: 10 pass; on the
  broker at `5601627` (a), (b), (c), (e), (f), (g) and `after_cut`'s fail on their own assertions, (d), (h) and the no-cut case pass.
  Read by two reviewers (Opus, Sonnet) over two rounds, each of whom reran the file and the split. The graph suite and AC-43's pins
  pass.
- AC-46: run 2026-12-16 by a separate agent (Sonnet) that did not write the change, on a clone of the volume run's stand after its
  first press, with this build, on Go `deepseek-v4.1-flash` (version unconfirmed), at the defaults, one pass a note, the plan dated
  with the hashes of the broker, the run script and the check before any spend. Three runs, each `done` with one pass `described`, USD
  0.034 in all. One pass was cut: its request 9 ended `max_tokens` and was withheld for the retry; the retry (`retry_of=9`) and the
  four requests after it read `temperature=100 top_p=95` (the log writes 1.0 and 0.95 as hundredths), the last ended `end_turn`, and
  the pass ended `replies_cut=1 retried=1` with no second cut. The other two passes met no cut and sent every request at
  `temperature=0`. No pass ended `harness_worker_exit`, `harness_failed` or `harness_repeat`. The check's verdict, read again from the
  logs by the Orchestrator: passes with a first cut 1, cut a second time 0, described after a first cut 1. The rule was exercised live
  on one pass only. Beside the first press (each note's whole run then, up to three passes): the cut note had ended `not_done
  harness_reply_cut` with its only pass, and is `done` now; the other two were `done` then and now.

## Work log

- 2026-12-16 · Orchestrator (Opus). The facts, from the first press of the volume run's stage 1b (93 invented notes, 14 note runs,
  Go `deepseek-v4.1-flash`, version unconfirmed, at the defaults: temperature 0, thinking off, cap 16,384):
  - Go's public model list gives the model an output limit of 384,000 tokens and a context of 1,000,000; 16,384 is the broker's
    own cap. The list prices output at USD 0.60 a million tokens, twice that on weekdays 01:00 to 04:00 and 06:00 to 10:00 UTC.
  - 435 replies: half under 201 tokens, 95 % under 2,851; an answer part of up to 40 items took 2,100 to 3,000 tokens.
  - Nine replies were cut at 16,384, each one `bash` call of the extract stage, in 6 of the 14 notes and in passes 1, 2 and 3 alike.
    Seven were first cuts of their pass; each was asked again at B's sampling and came back in 93 to 3,112 tokens; three of those
    passes then wrote their parts. Two were second cuts, by a later request of the same pass, back at temperature 0: those passes
    stopped `harness_reply_cut`, and one was its note's only pass (the note ended `not_done`). Two more replies were long but not
    cut (8,567 and 13,852 tokens, one `bash` call each); neither pass kept parts afterwards.
  - The cuts cost USD 0.187 of the press's USD 0.853 (the press ran in Go's busy hours, at twice the price).
  - 8 of the 37 passes ended `harness_repeat` (the agent repeating whole turns), 2 of them after a cut in the same pass; one more
    ended `harness_no_progress`.
  - The three notes for AC-46: the one that ended `not_done harness_reply_cut`, and the two whose passes were cut and then stopped
    by a second cut or a repeat (named in the live check's plan, outside the repository).
  - Reading: the cut is a runaway at temperature 0, not a step too long to write, so raising the cap only lengthens it and the work
    is already split (40 items a part). Chosen with the orchestrating session: B's sampling for the rest of a pass after its first
    cut (SPEC-104 C12.11). The repeat ends without a cut are not reached; they are recorded in T-163.
- 2026-12-16 · Implementer (Opus). Built C12.11 in the graph's broker: `after_cut` gives B's temperature and top_p with the pass's
  thinking, budget and cap; `do_POST` reads `cuts`, turns the rebuilt body with `retry_payload` and builds the `Call` (which reserves
  and writes the `request` row) in one hold of `LOCK`; the retry takes its sampling from `after_cut` too. The request's JSON encoding
  now runs under the global lock (about a millisecond at 78 KB). Tests in `apps/graph/tests/test_spec104_c12_after_cut.py`, AC-45 (a)
  to (h), the no-cut case and one of `after_cut`: 10 pass; on the broker at `5601627` (a), (b), (c), (e), (f), (g) and `after_cut`'s
  fail, (d), (h) and the no-cut case pass. Graph suite 2,229 passed, 3 skipped; `pnpm check` clean; server tests 1,135 passed (before
  the second round's two cases). Review round 1, Opus and Sonnet: OK, no blocking finding; their notes applied (the two edge cases,
  test (d) hooked on the cut instead of timed, C12.8's broker line, wording). Stopping point: review round 2, then AC-46.
- 2026-12-16 · Orchestrator (Opus). Review round 2 (Opus, Sonnet): OK, no blocking finding; the notes applied (AC-45's wording of
  (d), one wrapped line). AC-46 met as above. Task done.
  Deviations: AC-45 gained two cases after review round 1, (g) and (h), which pin the edges C12.11 states (a cut whose worker was
  gone counts; a `denied_provider` cut does not); test (d) holds the cut by a hook instead of by timing. AC-46 saw one cut pass of
  three, so the rule was exercised live once.
