---
id: T-043
title: Write the host pipeline adapter in Effect's style
status: backlog
roadmap: R-03
created: 2026-11-24
updated: 2026-11-24
---

## Goal

The host's pipeline adapter follows the repository's Effect conventions throughout: the child process acquired and released in a scope, errors in the error channel rather than thrown, parsing with Schema, logging and time through Effect, and the hand-off reference without a silent default. The pre-push reviews found about 2,000 lines written as plain promise code; the parts SPEC-021 rewrote are already idiomatic.

## Acceptance criteria

Provisional until a short specification is written.

- [ ] No thrown tagged error, no ad hoc signal handlers, no `process.stderr.write` or `new Date()` in the adapter; the child is a scoped resource.
- [ ] Forgetting the pipeline layer is a type error, not a silent no-op.

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the pre-push reviews (finding M6), declared a follow-up of SPEC-021.
