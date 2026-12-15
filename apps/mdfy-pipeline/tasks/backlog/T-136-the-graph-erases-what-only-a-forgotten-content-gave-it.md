---
id: T-136
title: The graph erases what only a forgotten content gave its store and rewrites what it shares
status: backlog
roadmap: R-05
spec: SPEC-112
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Part A5 of [SPEC-112](../../docs/specs/SPEC-112-forget-a-file.md): `kos-graph forget` and `kos-graph store clean` erase
the graph store's facts, drafts and inbox entries that only the forgotten content gave, rewrite what other contents
share, write nothing to the Lake, and clean `graph.sqlite`; the server's graph slot runs them and maps their exit codes.
The build is held by the owner's freeze of new functions of 2026-12-15 until the volume run (one run of the pipeline
over hundreds of files), which starts now that T-117 is on `main`; the owner lifts the hold; before the build starts,
the files this part touches (SPEC-112, "Scope of change") are named to the other lines.

## Acceptance criteria

- [ ] AC-9 · The graph erases what only a forgotten content gave its store, rewrites what it shares, and writes nothing
  to the Lake

## Evidence

## Work log

- 2026-12-15, Orchestrator: cut from SPEC-112 (ready after three Verifier readings) at the product session's word.
