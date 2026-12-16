---
id: T-167
title: A stalled graph pass keeps its bound of 120, and what stalls cost is recorded
status: done
roadmap: R-07
spec: SPEC-104
created: 2026-12-16
updated: 2026-12-16
---

## Goal

In the volume run's second press, one Harness pass on a note over 2,000 characters made 119 replies, 117 of them `bash` and none a
write, before the no-progress bound stopped it at 120 requests. Find why the bound allows that many, and fix the root cause if a fix
does not cost more than it saves. The orchestrating session's word (2026-12-16): a defect, allowed under the freeze, with two
reviewers and a rerun of the stalled notes if code changes.

## Acceptance criteria

- [x] AC-1 The root cause and what a lower bound would save are recorded before any code
- [x] AC-2 The proposed fix is read by a Verifier before any code, and the decision on it is recorded
- [x] AC-3 What stalled passes and cut-off requests cost in stage 1b so far is recorded, and a better stall signal waits in the
      backlog with its reason and return trigger

## Evidence

- AC-1: the work log below (2026-12-16), by the Orchestrator (Opus), from the logs of stage 1b's presses 1 to 3 and of the earlier
  stands.
- AC-2: a SPEC-104 amendment (C9.7: `IDLE_MIN` from 120 to 65 by open question 2's rule, with AC-47 and AC-48) was drafted and read
  by a Verifier (Opus): not ready, three blocking findings (below). The orchestrating session decided on 2026-12-16 to keep 120 and
  close this task with no code change; the draft was withdrawn and SPEC-104 is as it was at `53f4bfa`.
- Verdict: closed with no code change at the orchestrating session's word; the records were reviewed once (Sonnet), with every
  figure checked against the presses' logs.
- AC-3: the work log's costs, from `HARNESS_PASS_ENDED cost`, `HARNESS_MODEL_REQUEST` rows with no `HARNESS_MODEL_OUTCOME`, and
  `NOTE_RUN_FINISHED harness_cost`; the backlog entry is the fourth finding of
  [T-163](../backlog/T-163-the-graphs-output-cap-and-enrichs-cut-replies-wait-for-the-volume-run.md).

## Work log

- 2026-12-16 · Orchestrator (Opus). The root cause:
  - The stalled pass (a review on a note of 2,721 characters): 120 requests, 119 replies (117 `bash`, 2 `read`, no write), its idle
    count rising by one on every request to 120, where C3 stopped it (`harness_no_progress`). A request whose turn changes no answer
    file is not progress, whatever its tool, so `bash` is not counted as progress; a `bash` call that writes an answer file is.
  - The bound for a note over 2,000 characters is `max(120, ceil(chars / 500))`. It is loose on purpose: slow readers exist.
- 2026-12-16 · Verifier (Opus), reading of the draft C9.7. Not ready:
  - Two passes in older logs (before the idle count was logged; read by C3's proxy, output tokens per reply) worked and would have
    been stopped at 65: a draft on a 2,269-character note that made 81 small replies, whose first large reply came at request 82, and
    that ended described with 2 parts (C3's reason for 120), and a review on a 4,489-character note that first wrote at about request 63. Counting requests
    cannot tell a long read before a late write from a stall.
  - The sample was misdescribed: of the 122 passes counted, 50 were on notes of at most 2,000 characters and 7 were stopped by other
    rules; the right sample is 65 passes on larger notes, largest idle run 43, measured only on notes of 2,221 to 4,746 characters and
    one of 62,632. Over all the evidence the rule gives about 122, no change.
  - The ready criteria AC-7, AC-8 and AC-35 state 120 and would contradict a lower bound.
- 2026-12-16 · Orchestrator (Opus). What stalls and cut-off requests cost in stage 1b so far (presses 1 to 3, at the defaults):
  - Passes that ended with no write (`harness_no_progress`, or money or time with no new answer state): press 1, one stall on a note
    under 2,000 characters (bound 60), USD 0.100 of the press's 0.906 (11 %; 5 % without its booked request below); press 2, three:
    the stall above, USD 0.095, one pass that idled 53 requests and ended on money, USD 0.027, and one that ended on time after 15
    requests with no answer state, USD 0.145, together 0.267 of 0.916 (29 %; 14 % without their booked requests); press 3, none (it
    was stopped after one graphed note by design). A bound of 65 would have saved USD 0.018 and about 150 s on press 2's stall.
  - Cut-off requests: a request in flight when the host stops a pass (a stall, a timeout) has no outcome and is booked at its full
    reservation. Press 1: one, USD 0.053 (6 % of the press); press 2: three, USD 0.206 (22 %); together USD 0.259 of 1.822 (14 %).
    Press 3 was stopped by a restart in the middle of a note; the run's ledger books that note at its cap of USD 0.50, an upper bound
    of our own, not the provider's.
  - Finding, for the orchestrating session and the owner: what the provider charged for cut-off requests cannot be read per request;
    Go has no per-request usage endpoint. The true charge is seen only in the owner's Console daily export, to be compared with the
    day's booked total. Changing the booking is a question of the budget's safety margin, not of this task.
- 2026-12-16 · Orchestrator (Opus). Closed at the orchestrating session's word: `IDLE_MIN` stays 120 (a note that ends empty costs
  more than USD 0.018 a stall); a better stall signal waits in T-163 with its trigger; stage 1b's report counts the passes that end
  with no write.
- 2026-12-16 · Orchestrator (Opus). The trigger of T-163's fourth finding is met by presses 1 and 2; at the orchestrating session's
  word the better stall signal goes on the list of decisions after stage 1b, with both shares and a rough design sketch, and nothing
  is built before then.
  Deviations: the plan was to lower the bound; the Verifier's reading showed that a lower bound would also stop slow passes that
  write late, so no code and no specification changed.
