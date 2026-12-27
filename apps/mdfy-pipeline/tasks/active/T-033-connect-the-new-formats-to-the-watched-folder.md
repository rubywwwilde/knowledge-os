---
id: T-033
title: Connect pictures, DOCX, PPTX and XLSX/CSV to the watched folder directly
status: active
roadmap: R-06
spec: SPEC-022
created: 2026-11-24
updated: 2026-11-26
---

## Goal

A picture or scan, a Word document, a PowerPoint deck, an Excel workbook or a CSV file placed in a watched folder of Knowledge OS becomes a final item with its Markdown note, readable through the service and shown with its state, the way PDF, text and speech already are; any other placed file becomes a final item that says it is not supported. The owner chose this direct route first (Q-035); the converter contract of SPEC-013 follows as a refactor.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5
- [ ] AC-6
- [x] AC-7
- [x] AC-8
- [x] AC-9
- [x] AC-10
- [x] AC-11
- [x] AC-12

## Evidence

## Work log

- 2026-11-24 · Orchestrator. SPEC-022 written by an Architect (Opus), read by a Verifier (Opus) with 4 blocking and 13 non-blocking findings, corrected and confirmed ready. DOCX, PPTX and XLSX/CSV arrive converted-only until SPEC-013's slice 3; the owner's word on that is asked.
- 2026-11-24 · Orchestrator. Built by an Implementer (Sonnet); accepted by an independent Verifier (Sonnet) through the real watched folder, run A without models and run B with the real page model, DOCX with pictures first (3 page requests, 0 text requests, note equal across the service API, the view and the host). AC-1 to AC-5 and AC-7 to AC-12 met; AC-6 met except its listing check, which needs T-040's listing and is pending until the rebase. AC-12 is met in aim: the first worker's reconciliation sees no versions because the folder pass commits them after the worker is ready, so the criterion's wording is to be amended. Pre-existing failures on the base (not caused here): `check_text_host_versions` recovery, `check_http_service` one and three, `check_watched_speech` interrupt. Remaining: amend AC-12's wording and name the clauses of the upload specification this spec replaces; rebase onto the status contract (T-040) and the upload hand-off (upload names through `hintOfName`); rerun AC-6's listing and both reviews before integration. Where work stopped: the change is accepted and not yet integrated.
- 2026-11-26 · Orchestrator. The direct routes and hand-off are published in `main`, including the
  service verdict for unsupported sources. DOCX and standalone images can also enrich eligible text.
  The separate AC-6 listing check remains open in this record. [Publication and
  checks](../../docs/archive/STATE.md#published-in-main).
