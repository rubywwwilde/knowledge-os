---
id: T-172
title: Give a looping graph pass one chance to export at sampling B
status: done
roadmap: R-07
created: 2026-12-16
updated: 2026-12-16
---

## Goal

Recover work in a looping graph pass within its existing limits. Follow SPEC-096 amendment (n) once
an independent Verifier marks that amendment ready.

## Acceptance criteria

- [x] One threshold request goes through and the next hit stops (SPEC-096, AC-54).
- [x] Cuts, refusals and limits keep their own outcomes (SPEC-096, AC-55).
- [x] A live pass crosses the threshold and exports work (SPEC-096, AC-56).

## Evidence

AC-54 passed independent review on the same runtime. The repeat, cut and idle
suites include periods one through four, simultaneous requests, write precedence, exhausted
limits and key refusal. The broker admitted a single threshold request, kept B and stopped
the next hit. The full graph run passed 2,339 tests with three optional tests skipped. The
follow-up of 50 passed all three against the sibling Enrich runtime (see T-173).

AC-56 passed independently on local changes over 1af9a4d, with the same graph source diff before
and after. One browser press of Library → Update graph on the isolated stage 1 copy, Go DeepSeek
V4.1 Flash. GET /graph/run was idle with a USD 0.30 cap. Its final operation
`f9dbc2b1-46f1-4058-9f6c-68b06ff57f1a` stopped at harness_budget (3 done, 13 unchanged,
1 unfinished, 76 unstarted). No second press. The browser tab expired during monitoring.
The final GET and GRAPH_RUN_FINISHED agreed.

For note run `01a281b7-a315-779e-9ac7-37c0d026d5ee`, extract passes 2 and 3 reached
six repeats at period 1 on requests 17 and 30 respectively. Both HARNESS_MODEL_REQUEST
rows show B (100/95), no cut retry. Both HARNESS_MODEL_OUTCOME rows show 200 and delivery
ok. Both HARNESS_PASS_ENDED rows show described, no reason or bound, three parts, changed
yes. Charges from the threshold inclusive were USD 0.01366107 of 0.02714556 (26 requests)
and 0.02152671 of 0.04154689 (45 requests).

Independent SQLite readback of draft_calls found 79 items in pass 1, then 91 each in 2
and 3 (30 objects, 36 links, 12 values, 13 dates). Respectively 75 and 68 matched raw
items in the previous export. HARNESS_PASS_CHECKED dropped one date in pass 2 and kept
all 91 in pass 3. Final draft_items confirms those counts. After the second look,
run_runs reports 9 objects created and 12 enriched. Of 49 claims, 6 were already known.
asrt_assertions has 37 written links and 6 written values for this run.

This note previously timed out at a repeat maximum of five. Another note in the same
sample previously stopped at eight repeats. Its pass 2 received B at six and stopped at
seven without output. Its pass 3 switched on a cut and does not count as recovery.
All 140 request/outcome pairs reconciled with seven pass ends and run_harness_attempts.
USD 0.21581845 plus two second looks (USD 0.001836 at log precision) matches the reported
cumulative USD 0.217654 with no unknown cost. This establishes no general savings or quality gain.

## Work log

- 2026-12-16, Architect: traced the cycle and write guards, cut recovery, reservation, pass results
  and logging at 1af9a4d. Drafted amendment (n) for independent review. No implementation or live run.
- 2026-12-16, Implementer, local changes on 1af9a4d. Built (n) in the graph broker and
  pins. The first qualifying reservation switches the pass to B. The next cycle stops it.
  Kept write precedence on the first hit, separate cut retries and the accepted digest.
  Exercised periods 1–4, concurrent callers, writes, cuts, refusals and image collection.
  The first graph suite during development had 2,307 passes, four failures and three skips.
  All four failures passed in the 159-test rerun after preserving status-only diagnostics
  and adapting the provider wait fixture. The final full suite and independent acceptance
  are pending. No paid calls by the Implementer. AC-56 requires the separate live check.
- 2026-12-16, independent Verifier. Checked AC-56 by browser, operation trace, prior
  stage 1 history and read-only SQLite queries. No stage 2 work.
- 2026-12-16, follow-up review. A deadline reached while preparing the threshold body used to
  consume the chance without a POST. A timeout in the handshake could also retain a reservation.
  Check the deadline inside the reservation lock and mark pre-write failures unsent. After a POST
  the opposite rule applies. Reset status before a resend so a lost reply cannot inherit the first
  429 and free its reservation. Regression tests reproduced these failures. Both reviewers then
  verified the fixes. The two later changes to tests isolate the log level and identify cancellation
  containers and volumes by an attempt-specific label.
- Independent browser recheck after the deadline fixes, operation
  `eaa36795-1a09-4f11-99b1-a272046c2693`. At USD 0.01 the action stopped before the first
  model call and reported zero spend. This was a budget check. The recovery evidence above
  is from the earlier paid run. Timeout and resend checks used the controlled upstream.
- 2026-12-16, Orchestrator. AC-55 accepted after the admission, connection and 429 regressions.
  The earlier split suite exposed two test isolation problems. After the fixture fixes the complete
  suite passed in twelve groups. The last four groups repeated some earlier files. Counting each
  test once gives 2,354 tests in 127 files, none skipped. The same checks cover T-173.
