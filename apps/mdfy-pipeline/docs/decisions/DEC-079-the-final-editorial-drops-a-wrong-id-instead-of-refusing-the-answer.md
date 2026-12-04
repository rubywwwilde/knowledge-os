---
id: DEC-079
title: The final editorial answer drops a wrong ID and what depends only on it, instead of being refused
status: accepted
date: 2026-12-03
decided_by: architect
---

## Context

[T-098](../../tasks/done/T-098-the-editorial-answer-keeps-what-it-may-and-drops-what-it-may-not.md); the specification is [SPEC-077](../specs/SPEC-077-the-editorial-answer-keeps-what-it-may-and-drops-what-it-may-not.md).

T-088's AC-4 was re-run on 2026-12-03 with the invented English 47k text, on Terra through OpenRouter. It failed `section_map_invalid`: the final editorial request at level 3 named an ID it had not been offered, twice. `text_editorial.restore_choices` refuses a whole answer for one such ID (`unknown_candidate`), and SPEC-065 allows one more request before the description ends.

The path is today's, not T-088's or T-093's. On the bench, 4 of 20 descriptions of the 47k texts reach level 3, and the bench's run 3 of this same text took exactly this path and passed.

The measured basis (bench and stands, checked by a separate verifier):
- Final editorial requests: 28 on today's code (52 across all bench runs), none refused. The T-087 stand's 192 descriptions sent none. This stand sent 2, and one of them was refused twice.
- Editorial-format selections in the bench's long-text variants: 9 slips in 49 first attempts, about 1 in 5. A second request with SPEC-065's hint answered in 2 of 4 cases, the stand's 0 of 1 included.
- The variant that dropped unoffered IDs instead of refusing validated 11 of 11 selections.
- So a slip is rare on the 47k texts' usual plans and common on large ones, and asking again repairs it only about half the time.

## Options

1. **Keep refusing, retry more.** This costs more requests, and the recordings show the retry repairs about half the slips. Not taken: it does not reach the root.
2. **Drop whole items only.** Drop a chapter or overview statement that names any wrong ID. This keeps DEC-017's rule against repair in code, as SPEC-065 recorded it: nothing published over evidence it does not cite. It differs from SPEC-075's rule and loses more of a good answer. Not taken.
3. **Drop the wrong ID and what depends only on it** (SPEC-075's rule for its own requests, worded the same way). Refuse only when the guide's own minimums fail. **Chosen.**

## Decision

In the final editorial answer, for text and speech alike (`restore_choices`), the following are dropped and counted in the log (`TEXT_EDITORIAL_DROPPED`, existing keys only):
- an ID that was not offered;
- an ID repeated within a list;
- a foreign concept label;
- a foreign `concept_support` ID;
- an overview citation of an unreviewed agreement;
- an outcome that needs reviewed quotes and has none.

So is whatever depends only on these: a chapter with no candidate left, an overview statement with no citation left, a grounded concept with no support left.

The answer is refused (`missing_guide`, one SPEC-065 retry, then `section_map_invalid`) only when it has no chapter or no overview statement left. These are the guide's own minimums in today's code: both schemas' `minItems` 1 and `_Guide.validate`. `candidate_reused` still refuses.

## Consequences

- **This departs from DEC-017's reasoning** as SPEC-065 applied it to synthesis, for the editorial request's IDs only. A chapter that loses one of several candidates keeps its title and summary over the candidates it still names.
- **What keeps it safe:**
  - every kept chapter, statement and outcome cites only offered, verified references (`_Guide.validate` as today);
  - an item left with nothing is dropped, never repaired;
  - source review, which follows every text and speech guide, reads each chapter against its passages afterwards and corrects or removes what they do not support;
  - every drop is counted in the log.
- A guide can come out a chapter or a statement short, where today the whole description fails. The counts show how often.
- A valid answer gives exactly today's result.
- The host needs no change.
- SPEC-065 gets a dated line: `unknown_candidate`, `concept_repeated` and `outcome_unreviewed` no longer refuse an editorial answer, and `missing_guide` becomes reachable.

## Extended to source review (2026-12-03, later the same day)

T-088's AC-4 failed a third time, `model_budget` at 1,200 s. All four refusals in its source review were for an `actor` or `due` value not literally in its quotes; each forced a second request, a second refusal subdivided the window, and both runaways came on those follow-ups. The same principle now applies there (SPEC-077, part 2): such a qualifier is dropped from its item and counted (`omitted_optional_fields`), and the window is accepted, as synthesis already does with the same fault and as the review prompt asks. Every other review check keeps refusing. Basis, from recorded windows: these refusals are 67 of the 136 review requests of the bench's runs that log them (49%; 67 of all 242, 28%) and 8 of 78 on the stand; the follow-ups they cause are 81 of 194 recorded review requests, 6,893 of 11,726 review seconds and 3 of the 6 recorded runaways, all on the stand. Nothing is published that its evidence does not support: the dropped qualifier is the unsupported part.
