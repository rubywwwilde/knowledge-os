---
id: DEC-017
title: A rejected discovery answer is asked again once, then its window is split once; nothing is dropped
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

One model answer rejected for one discovery window ended a whole description `section_map_invalid` ([T-021](../../tasks/done/T-021-absorb-an-invalid-discovery-answer.md)). Windows of the same shape passed 17 times out of 18, so the chance of losing a long description grows with its number of windows. The specification is [SPEC-017](../specs/SPEC-017-absorb-a-rejected-discovery-answer.md).

## Options

Criteria: every published statement stays tied to exact spans; nothing invented; nothing lost silently; bounded by the existing 128 calls, 1,200 s and 90 s per call; descriptions whose answers are all valid unchanged.

1. **Drop the failing records, keep the rest.** No extra call. Lost: a discovery record carries a fragment boundary, so dropping it leaves the previous title and summary over text they were not written for; dropping only a failing sub-row needs one rule per field and per schema.
2. **Retry the same window once.** One extra call; answers vary, so a second answer usually passes (17 of 18 measured). Alone it does not help when the window's size causes the failure.
3. **Retry once, then split the window once by candidates and retry each part once.** At most 6 answers per window; a split adds a fragment boundary at the cut, as every window start already does. Chosen.
4. **Split recursively down to single candidates.** Up to about 2n answers for n candidates; the 128-call budget would be the only bound. Lost on cost and on readability of the log.

## Decision

Option 3 for discovery of native text, speech and PDF, built once in the request layer so that other request types can opt in by their own specification. The parts of a split window are `Window(start, positions[m], positions[:m])` and `Window(positions[m], end, positions[m:])`, `m = n // 2`. An answer cut at the output limit gets its own reason, `model_answer_truncated`, instead of `model_refused`; in discovery it is split at once, since a same-size retry would be cut again. The existing single re-dispatch on `model_unreachable` applies to every kind: its restriction to native text had no ground in SPEC-010 or elsewhere.

## Consequences

A run with a rejected answer makes more requests and, after a split, has one more fragment boundary than a clean run. Recovery shares the budgets, so a long book can still end `model_budget`. Synthesis and reduction still end on a rejected answer until a specification opts them in. The host's reason list gains `model_answer_truncated`. The log gains `field`, `rule` and `part` and the event `SECTION_WINDOW_SPLIT`, all on the host's allowlist. SPEC-013's sentence that only `fragments` re-sends on `model_unreachable` is superseded by this rule; T-021 lands before SPEC-013's slice 1 freezes its goldens.

## Amendment 2026-11-23 (T-027)

A discovery request that times out with more than 90 s of the describe budget left (a first request or a retry) is treated like a truncated answer: the window is split once without a same-size retry, and a part that times out ends the description `model_timeout`. Considered and not taken: retrying the same window (a call's time follows its answer's size, which a retry keeps), and raising the 90 s call limit (it bounds every request kind, not discovery alone). Measured: discovery calls take about 4.0 s plus about 11.0 ms per completion token (r = 0.88); T-020's longest was 79.0 s. Details: SPEC-017, "A discovery call that times out".
