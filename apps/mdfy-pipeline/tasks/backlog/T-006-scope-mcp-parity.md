---
id: T-006
title: Scope MCP parity with the running HTTP service
status: backlog
roadmap: R-02
created: 2026-11-20
updated: 2026-11-20
---

## Goal

Prepare a specification for an MCP caller to submit a file, follow its progress and retrieve or restart the same item. Use the [target contract](../../docs/architecture/DESIGN.md) and the [verified HTTP behavior](../../scenarios/T-002-observe-and-restart-a-pdf-over-http.md) as the starting point.

## Acceptance criteria

- [ ] Compare each target MCP operation with its current HTTP counterpart. Identify how callers can read item events today and what the proposed dedicated log operation would add.
- [ ] Specify a repeatable parity check using one fictional PDF and one running instance. Cover authentication, the returned note, durable events, reprocessing and failure reasons.
- [ ] Record independent review of the specification and any remaining scope decision before implementation.

## Evidence

Planning is pending. The [implementation map](../../docs/architecture/MAP.md) identifies the current routing and worker entry points.

## Work log

- 2026-11-20 · Orchestrator. Recorded the next planning step for the existing R-02 outcome during the project-record audit.
- 2026-11-20 · Orchestrator. The owner selected watched TXT and Markdown as the next slice. This MCP planning task stays in the backlog.
