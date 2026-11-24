---
id: T-031
title: Tell a refusal from a server error, and retry the error
status: backlog
roadmap: R-03
created: 2026-11-24
updated: 2026-11-24
---

## Goal

A description that a text-model request ends does not fail on one passing server error. Today the stable reason `model_refused` covers any non-200 status, an unusual finish reason and a real refusal alike, and one such answer to a source-review request ends the description with no retry. In T-026's second acceptance run one description of an invented material (1 of 1,489 requests) ended so; its request was the same size as in the 14 runs that passed.

## Acceptance criteria

Provisional until a short specification (an amendment of SPEC-017's request layer) is written.

- [ ] The log names which of the three it was by a closed sub-code beside `model_refused`; the host relays it.
- [ ] A server error (5xx) is retried once within the description's budget; a refusal and an unusual finish reason are not retried; a test drives each case with a scripted provider.

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the SPEC-020 Architect's diagnosis of T-026's second run (kept outside the repository with the measurement): the cause lies in the shared request layer, outside SPEC-020.
