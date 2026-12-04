---
id: T-090
title: A long description does not hold short files in the queue
status: backlog
roadmap: R-07
created: 2026-12-03
updated: 2026-12-03
---

## Goal

Today the Door runs one unit at a time. Under [SPEC-072](../../docs/specs/SPEC-072-a-text-model-call-is-judged-by-its-progress-and-a-large-note-is-described-or-refused-in-time.md) a description's budget grows with its windows, up to 4 hours. A file placed behind such a description would wait hours for its own conversion and description of a few minutes.

After this task, short work keeps moving while a long description runs, for example through a second lane for short files. The total model load stays bounded: a description's six requests in flight plus what the other lane sends. The design, including what counts as short, is an Architect's specification written after T-088 is accepted.

The owner asked for this task on 2026-12-03 in the product session, answering a structured question (translation): "Yes, create it". It is recorded at the product level in its decision of 2026-12-03, "Enrich watches a model answer as it streams instead of capping the call, reads six windows at once, and its budget grows with the document instead of refusing long ones", in its section on the owner's answers of later that day.

## Acceptance criteria

To be cut from the specification. They will include at least the following.

- [ ] While an invented book's description of more than 1,200 s runs on the stand, an invented short text placed after it is converted and described, and its note is published, before the book's description ends. The book's description ends as it would alone.
- [ ] A service restart, an `again` and a host reconciliation keep every item's attempts, outcome and order of the receipt as today, with two units running.
- [ ] `GET /v1/queue`, `GET /v1/items` and the host's "Processing" column show both running units and the order of the rest correctly.
- [ ] No more model requests are ever in flight at once than the specification's bound, read from the logs alone.
- [ ] The module's suite and the host's pipeline tests pass. The gold set of SPEC-071 is described as before.

## Evidence

## Work log

- 2026-12-03, Orchestrator: opened at the owner's word, passed on by the product level. It is to be built after T-088. It is not folded into T-088 because a second running unit changes the Door's scheduling, its attempt accounting, the queue routes and what the host shows: a change with its own specification and stand check.
- 2026-12-03, Orchestrator: from the review of T-088 (opus, nit 5): the host's watch starts at a version's first unit (`apps/server/src/PipelineQueue.ts`), so a small file queued behind a 4 h description can pass the watch's 15,720 s and get `OBSERVATION_EXPIRED` before its own work starts. The design should either start the watch when the item's own unit starts or make the second lane remove the wait.
- 2026-12-04, Orchestrator: wording made general under the repository's rule on what it holds; no criterion, figure or scope changed.
