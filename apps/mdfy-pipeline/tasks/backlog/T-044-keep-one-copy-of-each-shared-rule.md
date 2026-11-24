---
id: T-044
title: Keep one copy of each shared rule
status: backlog
roadmap: R-03
created: 2026-11-24
updated: 2026-11-24
---

## Goal

Each rule that the module and the host both apply lives once with one generated or checked mirror: the literal-value rule (today in the module, a scenario reader and the host) and the speech guide reader (module and host). Diagnostics-only paths with no production caller are either given one or removed.

## Acceptance criteria

Provisional until a short specification is written.

- [ ] One source per shared rule, the other side checked against it by a shared case file.
- [ ] No code path reachable only from a private driver.

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the pre-push reviews (finding M7), declared a follow-up of SPEC-021.
