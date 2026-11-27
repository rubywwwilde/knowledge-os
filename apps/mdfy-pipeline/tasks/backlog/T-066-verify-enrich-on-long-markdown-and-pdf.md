---
id: T-066
title: Verify Enrich on long Markdown and PDF
status: backlog
roadmap: R-04
created: 2026-11-27
updated: 2026-11-27
---

## Goal

Establish how much of a long Markdown note and a many-page text PDF a reader can
understand and check from the current Enrich output. Establish where the current
time budget stops it and what the reader can still open when it stops.

## Acceptance criteria

- [ ] Through the normal running Knowledge OS, run a fictional Markdown and a
  fictional PDF with selectable text, each large enough for multiple discovery
  windows and intermediate synthesis. Freeze their source versions, model,
  settings and questions before dispatch. Include material from the beginning,
  middle and end and a topic or requirement revisited across windows.
- [ ] **Source comparison.** An independent verifier compares each final catalog
  summary and Contents with the original passages, and also checks Brief where
  the route emits it. Score completeness, qualifications, attribution and
  unsupported claims. Follow the links to the passages or pages and verify
  recovery of the complete normalized body. Report window coverage and
  unreviewed portions separately from semantic findings. Record the native
  Markdown source-review coverage and assess the PDF against its original
  independently of its section-card synthesis.
- [ ] **Time limit.** Measure Convert and Enrich separately. Record each Enrich
  phase's elapsed time and number of model calls, retries and splits. Use the
  current Enrich limits of 1,200 seconds (20 minutes) and 128 text dispatches.
  Verify in a controlled budget-exhaustion case that Enrich reports
  `model_budget` and the app still opens the byte-identical conversion note.
  Report any actual over-budget material with the last completed phase.

## Evidence

The [long Markdown scenario](../../scenarios/T-023-describe-long-text-without-blank-lines.md)
recovered a 303,174-character fictional chat from six discovery windows and
reached all six through Contents. The
[whole-book PDF scenario](../../scenarios/T-005-whole-book-section-map.md)
observed 150 sections, two first-level synthesis requests and a final request
in a controlled host run. In an
[earlier measurement](../active/T-020-measure-enrichment-across-kinds-of-content.md),
the book as text used the 1,200-second budget after 46 requests before the
final header. These are prior route and limit checks. The joint long-document
semantic and time comparison is pending.

The current native Markdown route rereads eligible source text after
synthesis. The standard PDF route synthesizes from the section map. It has
no equivalent full source-review pass.

## Work log

- 2026-11-27 · Orchestrator. Opened at the owner's weekly checkpoint. Recorded
  source comparison and the Enrich time budget as separate checks. No new run
  was made and no budget change was approved.
