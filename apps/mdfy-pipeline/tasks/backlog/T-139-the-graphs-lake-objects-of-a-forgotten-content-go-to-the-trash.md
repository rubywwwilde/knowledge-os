---
id: T-139
title: The graph's Lake objects made only from a forgotten content go to the trash
status: backlog
roadmap: R-05
created: 2026-12-15
updated: 2026-12-15
---

## Goal

After a forget, the graph's objects in the Lake made only from the erased content, their source node and Assertion
objects with quotes included, still show in `get_object` and the app. The owner decided on 2026-12-15
([Q-068](../../docs/archive/OWNER.md#q-068--decision--closed--what-a-forget-leaves-in-the-lake-and-who-confirms-it), "Move to trash")
that they go to the trash with the Lake operations that exist, without a new sync event and without rewriting the Lake's
history. A short specification of its own is written after part A of
[SPEC-112](../../docs/specs/SPEC-112-forget-a-file.md) (T-130, T-133 to T-137); it can come before or after T-138: built
first, it changes SPEC-112's confirm step words before T-138 builds them; built after, it changes them in the spec and
in the built page. The build is held by the owner's freeze of new functions of 2026-12-15 until the volume run (one run
of the pipeline over hundreds of files), which starts now that T-117 is on `main`; the owner lifts the hold.

## Acceptance criteria

- [ ] Its specification is written and marked `ready` by a Verifier; its criteria are listed here then.

## Evidence

## Work log

- 2026-12-15, Orchestrator: created at the product session's word after the owner's answer recorded as Q-068.
