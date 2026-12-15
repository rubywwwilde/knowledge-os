---
id: T-134
title: The pipeline erases a forgotten item with its work in hand and cleans its store
status: backlog
roadmap: R-05
spec: SPEC-112
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Part A3 of [SPEC-112](../../docs/specs/SPEC-112-forget-a-file.md): the pipeline service gains `POST /v1/items/forget`
and `POST /v1/store/clean`, drops the item's queued and running work, erases everything it keeps for it (schema 9 with
its high-water mark) and cleans `door.sqlite3`. Touches `apps/server/src/PipelineProcess.ts`, which line 3, a parallel
line of work on the pipeline's relay, also changes: agree the order with line 3 before the build. The build waits for
line 1 (the parallel line building the graph broker change) and line 2 (T-128) to reach `main`; before it, the files
this part touches (SPEC-112, "Scope of change") are named to the other lines.

## Acceptance criteria

- [ ] AC-6 · The pipeline erases an item, its work in hand and everything it keeps for it, and cleans its store

## Evidence

## Work log

- 2026-12-15, Orchestrator: cut from SPEC-112 (ready after three Verifier readings) at the product session's word.
