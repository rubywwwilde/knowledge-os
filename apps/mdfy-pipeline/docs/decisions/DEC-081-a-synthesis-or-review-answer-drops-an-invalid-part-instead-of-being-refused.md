---
id: DEC-081
title: A synthesis or source-review answer is asked again first, and drops an invalid part only where the description would fail
status: accepted
date: 2026-12-04
decided_by: architect
amended_by: DEC-083
---

> **Frozen (product decision 351, 2026-12-07).** The code it describes (the pruning of the earlier Enrich on Flash) was not merged into this branch. Harness Enrich ([SPEC-081](../specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md)) carries Enrich forward, so no further work is done on this record. It is kept as history; do not build from it.

## Context

With the window guards of [DEC-080](DEC-080-a-window-answer-is-stopped-by-a-cap-from-its-window-and-a-repetition-measure-and-keeps-its-valid-items.md), the next failures on Flash, and on a local Qwen-class model, sit in synthesis and source review. The checks are:

- `shape`;
- `required_evidence`;
- review's `invalid_replacement`, `quote_not_found` and `unknown_row`.

The owner extended [T-099](../../tasks/done/T-099-enrich-works-on-a-flash-class-model.md) to them on 2026-12-04 (translation): "Yes, include synthesis". He asked for the rule of SPEC-077 and DEC-079: drop what is invalid, count each drop, and refuse only when nothing usable is left. His condition stands: Terra's notes stay byte-identical.

[SPEC-078](../specs/SPEC-078-a-reading-window-answer-is-guarded-by-its-size-and-coverage-and-keeps-its-valid-items.md) parts 4 and 5 state the rule. Every recorded rejection was placed on today's path, from the module's own events in offline replays, and judged under the rule. The recordings are the 2026-12-04 measurement, the window bench and Terra's AC-4 runs. The Architect's scripts named in SPEC-078 did this, and they are kept outside this repository.

## Options

**0. When the drop rule acts.**

- **On the first rejected answer.** Lost. Today that answer is asked again, and the retry often passes: 10 Flash, 3 local-model and 1 Terra synthesis or review answers on record did. Pruning the first answer instead would change the note wherever the retry would have passed, Terra's included.
- **Retry first, then drop, only where today's description fails.** Chosen.
  - Synthesis: `_answered` asks again once, as today, for every check. The rule acts on the second answer, when it is rejected too. Today the description fails there.
  - Source review: today a second rejection subdivides the unit, then leaves a single passage unreviewed, up to `unreviewed_limit`. The rule acts only on the passage past that limit, which today fails the description. Its second answer is kept with drops.
  - Wherever a description finishes today, its synthesis and review are unchanged. That holds for Terra and for any model.
  - Nothing is added to the cost: the retries are today's.

**1. `shape`.** Every recorded rejection was over-long prose: chapter summaries, overview statements and the catalog summary.

- **Drop the item.** Lost: it would drop every chapter of most of these answers, and then the whole answer.
- **Cut at the limit.** Lost: it leaves an unfinished sentence that the model did not write.
- **Cut back to the last sentence end within the limit, else drop the item.** Chosen.
  - Of the 10 second answers on record, 9 are accepted. The tenth, `text-en-12k` under the bench's variant (b), is refused on `chapter_references`: a chapter with no reference dropped lists `fragment_ids` its evidence does not cover, and today's check holds there.
  - Any other fault of an item drops that item.
  - A fault of the answer object, or of a catalog value that cannot be cut, still fails.

**2. `required_evidence`.**

- **Repair a near-miss ID,** such as `:1` or a bare fragment ID. Lost: it guesses what the model meant, and the hint already says never to alter an ID.
- **Drop the reference not offered.** Chosen.
  - An item left with no reference is dropped.
  - A chapter's `fragment_ids` become those of the references it keeps.
  - Of the 3 second answers on record, 1 is accepted and 2 have nothing usable left and fail as today.

**3. `invalid_replacement`.** The rejected change is a `replace` or `extend` with no row.

- **Withhold the named item.** Lost: 17 of the 20 recorded answers with this check would be left with no chapter or no overview statement.
- **Drop the change, so the item stays as drafted.** Chosen. Today an item the answer does not name is kept as drafted, and a change that cannot be applied is treated the same way.
  - The 3 passages on record past `unreviewed_limit` are all accepted.
  - The risk: an item the reviewer meant to correct stays as drafted. The drop is counted, and SPEC-078's live check reads a sample of such notes.

**4. Links of review rows** (`quote_not_found`, `quote_ambiguous`, `row_quote_invalid`, `unknown_row`). The bad link is dropped. A row left with no link drops its change.

**5. Review faults kept as refusals:**

- an addition with a wrong ID or out of range;
- an unknown identifier;
- a removal with a row;
- a local concept across fragments;
- prose cut by the provider;
- the answer's shape.

These say that the answer misread its batch, so past the limit they still fail.

**6. `unreviewed_limit`.** It stays, and the passages under it are withheld as today. It now marks the one point where the review's drop rule acts.

**7. Nothing usable left.**

- A final or editorial answer with no chapter or no overview statement fails as today (`missing_guide`).
- An intermediate answer that the drops leave empty fails, so that drops never silently lose a range.

## Decision

Options 0 (retry first), 1, 2, 3, 4, 5, 6 and 7, as SPEC-078 parts 4 and 5 state them. The rule applies to every route that uses `synthesize_text` and `review_guide`.

## Consequences

- A description that today fails on its second over-long text or stray reference, or on the passage past the review limit, now publishes what was kept. The drops are counted in the log (`TEXT_SYNTHESIS_DROPPED`, `TEXT_SOURCE_REVIEW_DROPPED`).
- On the recordings, 10 Flash synthesis answers and 3 review passages (2 Flash, 1 local) pass where their description failed. The steps after them were never recorded, so whether those descriptions finish is measured live.
- Terra's notes are unchanged wherever Terra finishes today.
  - Terra's 23 `required_evidence` rejections on the T-088 bench came from a schema emulation that was never built, `capschema`.
  - With today's schema, no Terra synthesis answer on record meets the rule.
- Prose may be shorter than the model wrote, and a drafted item may stay where the reviewer named it without a row.
- Tests that asserted a failure after a second rejection now assert the drops. Tests of a first rejection and its retry are unchanged.
