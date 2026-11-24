---
id: DEC-011
title: The speech guide writer drops a later guide row identical to an earlier one
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

The host refuses a speech note with two identical guide rows: the same group, kind, decoded visible values and span IDs in every field. The Python writer published such rows. This happens when the model returns two identical items, and since [SPEC-011](../specs/SPEC-011-readable-timed-speech-guide.md) also when two Brief items differ only by a kind that the kind check drops. The note was then refused by the host after the description had succeeded.

## Options

- **Fail the description with a named reason and keep the base.** Strict, but a whole guide is lost over one repeated sentence.
- **Merge the two rows and unite their spans.** Identical rows already have identical spans, so merging adds nothing and needs a rule for near-identical rows that readers accept anyway.
- **Drop the later row.** The dropped row repeats the kept one exactly, so no evidence and no text is lost, and the timecodes are unchanged.

## Decision

After the kind check and before numbering rows and checking the caps, the writer drops each later row identical to an earlier one and logs the count as `duplicate_rows_dropped`. Every reader refuses a note with identical rows. The writer's read-back applies every rule a version-2 reader applies.

## Consequences

- Row numbers stay consecutive after a drop.
- A note that the host would refuse for a duplicated row is no longer published.
- Rows that differ in any field, kind or visible value remain separate rows.
