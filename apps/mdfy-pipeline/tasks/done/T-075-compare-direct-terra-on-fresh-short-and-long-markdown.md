---
id: T-075
title: Compare direct Terra with the Enrich candidate on fresh short and long Markdown
status: done
roadmap: R-04
created: 2026-11-28
updated: 2026-11-28
---

## Goal

Test the previous one-call Terra prompt on fresh, short and multi-window native
Markdown. Measure whether its summary keeps consequential conditions and
conclusions first stated or confirmed near the end.

## Acceptance criteria

- [x] Freeze invented Markdown and exact source-backed checkpoints before
  dispatch. Use the previous direct request unchanged except for the new source.
  Measure one actual Terra send per source and use the normal Enrich units on
  the same bytes with their existing budget.
- [x] Grade all available summaries blind. Separate the last part of long inputs,
  record qualifiers and conclusions lost or changed, and check exact evidence
  bindings and the separately generated Enrich Contents where available.
- [x] Retain notes, stage timings, requests and the verification record. Explain
  the scope of the sample and distinguish provider or publication failures from
  semantic omissions.

## Evidence

Independent verification matched the frozen source bytes and checkpoints,
and checked that every direct Terra request used the previous payload with
only the source replaced. Each direct run made one actual HTTP send and
received HTTP 200. Both Enrich comparisons used the normal Convert and Describe
units from the unpublished working candidate on the same bytes, with a 1,200-second Describe budget, a 128-call cap,
and per-call limits of 120 seconds for discovery and 90 seconds thereafter.

| Blind grade, full / partial / omitted / unavailable | Direct Terra | Enrich Terra | Enrich Luna |
| --- | ---: | ---: | ---: |
| Main set, all 30 checkpoints | 27 / 3 / 0 / 0 | 15 / 3 / 0 / 12 | 12 / 6 / 0 / 12 |
| Main set, 15 late checkpoints | 15 / 0 / 0 / 0 | 8 / 1 / 0 / 6 | 7 / 2 / 0 / 6 |
| Two-window control, all six checkpoints | 3 / 3 / 0 / 0 | 1 / 4 / 1 / 0 | 0 / 0 / 0 / 6 |
| Two-window control, three late checkpoints | 2 / 1 / 0 / 0 | 1 / 1 / 1 / 0 | 0 / 0 / 0 / 3 |

No checkpoint was graded distorted. Direct Terra preserved all six late
checkpoints on the two dense documents. On the separate exhibit control it
omitted what the documented routes and encounters could establish. Enrich
Terra omitted the lender-approval condition for print release. Its Contents
linked to the full condition in the source, and the visible Contents text
also omitted it. Direct quotes bound uniquely in 53 of 59 cases on the main
set and 7 of 12 on the control. The remaining quotes were verbatim and each
occurred more than once. Every returned Enrich note had its Contents bindings
checked against the original bytes.

Both Enrich models exhausted the Describe budget during intermediate
synthesis on both dense documents, after validating all nine or fourteen
discovery windows. Enrich Terra finished the two-window control in 343.711
seconds with nine sends. Enrich Luna exhausted the budget during source
review after 22 sends, including 19 for review. The failed runs retained
byte-exact converted bodies and had no publishable summary to grade.

This was one run per route and source on invented Markdown. The research
archive outside git retains the frozen sources, checkpoints, and manifests,
as well as requests, responses, HTTP and stage traces, converted and returned
notes, blind grades, and the verification record. The Enrich comparison
exercised the production units and the portable note reader in isolation.

## Work log

- 2026-11-28 · Orchestrator. The owner requested fresh short and long Markdown.
  Compare direct Terra with the working Enrich candidate on Terra to hold
  the model constant and on Luna to retain the previous operational comparator.
  Keep the experiment outside the product path.

- 2026-11-28 · Orchestrator. The initial sources contain three single-window
  examples and two dense long documents with nine and fourteen discovery
  windows. While those runs were in discovery, added a separate low-density
  long control with two windows. Froze its source and questions independently
  before any request on it. Keep the control separate in the comparison.

- 2026-11-28 · Orchestrator. Archived the verified comparisons and added
  their findings to R-04. All product paths were left unchanged. The research
  archive SHA-256 is `e4a5f282f5575dd225f2202a664c7f340657e7267d13af491fa67262ab61ed9b`.
