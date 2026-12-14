---
id: T-127
title: The graph module's Harness broker names a refused key and leaves no container behind
status: backlog
roadmap: R-04
created: 2026-12-14
updated: 2026-12-14
---

## Goal

The graph module (`apps/graph`) has its own Harness broker with the two defects T-123 and T-124 fixed in this module: an
upstream 401 ends as an invalid answer, and a hard stop leaves the broker container running. Waits for the parallel line's change of the same broker to reach
`main`.

## Acceptance criteria

- [ ] A 401 ends the graph's Harness pass as a refused key, after one request.
- [ ] After a hard stop no broker container of the graph runs, and the next start removes the leftovers.

## Evidence

## Work log

- 2026-12-14, Orchestrator: created at the product session's word, after the acceptance of T-122 to T-124.
- 2026-12-14, Orchestrator. Open point: the Harness model id `deepseek/deepseek-v4.1-flash` is fixed in code in both
  modules (the pipeline's broker, worker, Enrich and `model_config.HARNESS_MODELS`; the graph's `harness/pins.py`, broker,
  runner, stub broker and probe), so a dated version such as `-1214` would be refused (`route_refused`). The stands
  stay on OpenCode Go, whose id is the pinned one; a fixed version, if the owner wants one, is a task of its own.
