---
id: T-041
title: Give other server code a pipeline service
status: backlog
roadmap: R-05
created: 2026-11-24
updated: 2026-11-24
---

## Goal

Other Knowledge OS server code (a status screen's API, MCP) can read the pipeline's state and feed and ask for a reprocess through one service the host's pipeline layer exports. Today the layer exports only the hand-off, and reprocess and recovery are reachable only on a diagnostics channel.

## Acceptance criteria

Provisional until a short specification is written.

- [ ] The pipeline layer exports a service with state, feed and reprocess, typed with Effect, tested with a fake service.
- [ ] The diagnostics channel is no longer the only way to reprocess.

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the product session's contract review (owner's direction of 2026-11-24 to provide contracts for the app).
