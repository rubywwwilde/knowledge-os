---
id: T-030
title: Log the kept note when a describe-only run fails
status: backlog
roadmap: R-03
created: 2026-11-23
updated: 2026-11-23
---

## Goal

When a describe-only reprocess of a recording fails, the log names the note that stays published, so a reader of the log alone can tell which note the user still sees. Today the commit of such a run logs `RESULT_COMMITTED note_sha256=-`, although the kept note is unchanged and known.

## Acceptance criteria

Provisional until a short specification is written.

- [ ] A failed describe-only run logs the kept note's digest on its commit; an ordinary failed epoch keeps logging none.
- [ ] The host relays the field, and a test drives both cases.

## Evidence

## Work log

- 2026-11-23 · Orchestrator. Opened from the drift audit of 2026-11-23: a non-blocking note left by the acceptance of [T-013](../done/T-013-describe-a-stored-recording-again.md) that had no task.
