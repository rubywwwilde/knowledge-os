---
id: T-096
title: A long text is described by the owner's scheme
status: backlog
roadmap: R-07
spec: SPEC-075
created: 2026-12-03
updated: 2026-12-04
---

## Goal

Build [SPEC-075](../../docs/specs/SPEC-075-the-synthesis-of-a-long-text-converges.md), `ready` since 2026-12-03 after one reading (22 findings answered). Today a native text longer than about 60 fragments fails `section_map_limit` in synthesis, with no guide. After this task, a text of 6 or more discovery windows is described by the owner's scheme:

- **Contents is assembled by code.** Every fragment becomes a topic with its anchor pair, summary and concepts. Topics are grouped in order into parts. Nothing read is dropped.
- **The model writes only what spans sections.** That is part summaries, points and outcomes, then a tree of summaries up to the whole.

The owner, 2026-12-03, in the product session (translation): "Yes, by my scheme". It is recorded at the product level in its decision of 2026-12-03, "Enrich watches a model answer as it streams …", section "Revised: the long text follows the owner's scheme". It replaced his earlier answer for a fixed-size guide, and T-094 merged into this work.

The product level ruled this a task of its own, after T-088. Two things must come first:
- the note-header working copy extends its uncommitted note format (its own note-header specification) with optional `parts`, `part` on topics, Contents as a tree, a topic cap of 2,048, and a part record in the index;
- that change is committed.

This task builds on it, never beside it.

The estimated cost of one description on Terra through OpenRouter, checked by a separate verifier:

| Text | Today | This scheme |
|---|---|---|
| 90k | $1.12, then fails | about $1.15 |
| 300k | $4.61, then fails | about $3.56 |
| 600k | over $12, unfinished | about $7.21 |

Discovery and source review are about three quarters of that cost.

**Open question to measure here, from the product level:** source review of only the cited passages, about a third cheaper.

## Acceptance criteria

From SPEC-075.

- [ ] AC-1 · The long route by construction (module tests, no cost)
- [ ] AC-2 · The 89,869-character text is described once; longer texts by simulation
- [ ] AC-3 · Long-route review runs six windows at once and merges them in window order
- [ ] AC-4 · Short texts are described as before
- [ ] AC-5 · The text budget is the measured rule (module tests, no cost)
- [ ] AC-6 · The readers outside the module take a long-route note (no cost)

## Evidence

## Work log

- 2026-12-03, Orchestrator: opened at the product level's ruling. It is the owner's scheme. The live check is planned for the day after the note-header format extension is committed.
- 2026-12-03, Orchestrator: SPEC-075 set `ready` by its Verifier (Claude Opus 5.5) after 22 findings were answered and its fit with the note-header copy's draft parts specification confirmed. Criteria cut from it. AC-2's live run is about $1.07. The build waits for the note-header change, with its parts extension, to be committed.
- 2026-12-04, Orchestrator: wording made general under the repository's rule on what it holds; no criterion, figure or scope changed.
