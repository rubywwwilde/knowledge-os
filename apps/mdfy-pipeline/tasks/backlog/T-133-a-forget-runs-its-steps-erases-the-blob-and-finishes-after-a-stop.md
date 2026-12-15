---
id: T-133
title: A forget runs its steps in order, erases the blob and the server's records, and finishes after a stop
status: backlog
roadmap: R-05
spec: SPEC-112
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Part A2 of [SPEC-112](../../docs/specs/SPEC-112-forget-a-file.md): the server runs a started forget's steps in order,
calls the pipeline, search and the graph, removes the blob and its own records of an erased content, resumes a forget
that stopped, and lets a content that a new file holds again leave the forget at once. Needs T-130. A2 touches
`Search.ts`, which the parallel lines also change. The build waits for line 1 (the parallel line building the graph
broker change) and line 2 (T-128) to reach `main`; before it, the files this part touches (SPEC-112, "Scope of change")
are named to the other lines.

## Acceptance criteria

- [ ] AC-3 · A forget writes nothing to the Lake
- [ ] AC-8 · The blob and the server's own records of an erased content go; a kept content keeps its blob
- [ ] AC-10 · A forget that stops or meets a module that is down finishes later, once, and serves nothing meanwhile
- [ ] AC-11 · A content held again leaves the forget at once and is made again for the new file

## Evidence

## Work log

- 2026-12-15, Orchestrator: cut from SPEC-112 (ready after three Verifier readings) at the product session's word.
