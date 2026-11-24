---
id: DEC-021
title: A passage the source review cannot settle withholds only the guide items it alone supports
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

In the live acceptance of [SPEC-017](../specs/SPEC-017-absorb-a-rejected-discovery-answer.md) one of three describe-only runs of an invented 112-minute reading failed `section_map_invalid` after discovery and the final synthesis had validated. The source review rejected 22 answers on the same fragments. Halving narrowed its last batch to one new passage, which was rejected twice and could not be halved again. The log names no check, so the cause is not yet known.

## Options

Criteria: published statements stay tied to exact spans; nothing invented; nothing lost silently; no unbounded requests; one mechanism with discovery's retry-then-split.

1. **Fail, as today.** The whole guide is lost for one passage, about one run in three on long recordings.
2. **More retries at the single passage.** The rejections were persistent on the same fragments, so more requests would likely be rejected too, and each one costs budget.
3. **Publish the draft for that passage unreviewed.** No loss, but draft items the review would have corrected (for example an instruction shown as an action) would be published unchecked.
4. **Leave the passage unreviewed and withhold the draft items whose evidence lies wholly inside it, within a limit.** Only checked material is published; the loss is counted and logged; no request is added. Chosen.

## Decision

Option 4. The limit is at most 3 unreviewed passages and at most 10 % of the eligible bytes; beyond it, or when no chapter or no Brief row remains, the description fails `section_map_invalid` as before. The review and synthesis rejection events gain a closed-list `check` code, so the persistent cause can be found and fixed at its root.

## Consequences

A described note can lack a few guide rows that rested only on one passage; the log says which passage and how many rows. Discovery keeps retry-then-split without withholding, because its records are fragment boundaries. Synthesis is unchanged until a rejection there is measured. The limit numbers are the Architect's; they are revisited if acceptance shows them too tight or too loose.

## Amendment 2026-11-23

The limit of 3 passages and 10 % of the eligible bytes is replaced, before any build, by a passage count: at most `min(3, max(1, P // 10))` unreviewed passages, P being the number of review passages. Reason, measured by the Verifier on the invented meeting: its transcript is 2,152 bytes, so 10 % is 215 bytes, while a review passage runs up to 800 characters; a byte share would refuse even one passage on a short recording. A count always allows one passage, and three at most on long material (the 112-minute reading has 196,453 eligible bytes of English text, at most 800 characters per passage, so more than 245 passages). Withholding is judged by each item's own evidence on the guide after the whole review, against the union of unreviewed ranges; qualifiers and concepts wholly inside are removed; the limit ends the description at once. Details: SPEC-017, "The source review at a single passage".
