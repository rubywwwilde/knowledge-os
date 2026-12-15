---
id: T-135
title: Search erases a forgotten content with every row that names it and cleans its index
status: backlog
roadmap: R-05
spec: SPEC-112
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Part A4 of [SPEC-112](../../docs/specs/SPEC-112-forget-a-file.md): the search child gains `POST /v1/forget` and `POST
/v1/clean`, erases a content's passages, words and vectors and the forgotten file's rows of a kept content, empties the
answer cache, and cleans its index with FTS5 secure-delete and `optimize`. A4 touches `Search.ts`, which the parallel
lines also change. The build is held by the owner's freeze of new functions of 2026-12-15 until the volume run (one run
of the pipeline over hundreds of files), which starts now that T-117 is on `main`; the owner lifts the hold; before the
build starts, the files this part touches (SPEC-112, "Scope of change") are named to the other lines.

## Acceptance criteria

- [ ] AC-7 · The search child erases a content with every row that names it, and the forgotten file's rows of a kept
  content, and cleans its index

## Evidence

## Work log

- 2026-12-15, Orchestrator: cut from SPEC-112 (ready after three Verifier readings) at the product session's word.
