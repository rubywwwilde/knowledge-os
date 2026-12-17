---
id: T-176
title: Consistent identity and time evidence with bounded graph work
status: done
roadmap: R-07
spec: SPEC-124
created: 2026-12-17
updated: 2026-12-17
---

## Goal

Keep distinct people separate, preserve replacements and avoid wasted work on the same evidence.

## Acceptance criteria

- [x] AC-1 · An explicit nickname carries roles across notes without guessing identity.
- [x] AC-2 · A dated correction retains the old date and projects its replacement.
- [x] AC-3 · Equal values do not incur quadratic conflict work.
- [x] Unrelated inputs, limits and access controls retain their contracts.

## Evidence

2026-12-17 · Independent Verifier. 15 independent synthetic checks passed through the CLI entry point with injected single-pass answers, stub note reader and in-memory test Lake, plus isolated rules checks. Reopened the store, replayed unchanged notes, exported drafts, checked history --all --json, index, assertions, projections and stdio MCP tools/list and inbox_list via in-memory streams.

- AC-1. Run 01a283cd-b0ad-76b2-a897-9c2a057577d9 recorded one explicit introduction. Both orders yielded one identity and two independently sourced role claims. Same-day competing roles still conflict. Ambiguous introductions and handles in either order stayed separate. The archived split has proximity alone, which cannot establish identity.
- AC-2. Run 01a283cd-c0a1-757e-b12c-b815838dbae0 recorded one transition for the archived Russian construction with Markdown emphasis. Reversed item order and earlier and later moves passed. History had no effective value before the change and only the new day on and after it. Lake agreed. Uncertainty, clipped uncertainty, negation absorbed into a title and a deadline retained ordinary conflicts.
- AC-3. For 500 and 1,000 identical values, 499 and 999 equality checks and zero conflict calls. Three alternating values yielded 83,333 and 333,333 conflict calls with exact ordered agreement against exhaustive enumeration including boundary dates. CLI enter preserved three supporting sources under one projected role. A fourth, different value produced three conflicts and held projection.
- 320 focused regression tests passed during review before final quote-boundary changes. No live app UI, app agent, real model or historical repair checked. No inference about answer gains.

2026-12-17 · Independent Verifier, follow-up. 347 focused tests passed after numeric boundary changes, including owner, egress, script, hints, trash, guard and second-look checks. In 12 additional quote checks, plain and Markdown-emphasised dotted dates correctly distinguished the complete year from cuts before or after the last separator.

A freshly marked empty local app Lake received synthetic meeting claims via CLI enter. An initial malformed claim was refused because its quoted passage lacked the asserted day. Corrected run 01a283d7-963b-73c6-87fc-762502d267a7 emitted DATE_TRANSITIONS=1 and PROJECTION_WRITTEN. Replay 01a283d7-97d0-7112-bbec-b970e8b8011b recognised both assertions and emitted PROJECTION_UNCHANGED. CLI history had no effective value on 2026-10-10 and 2032-08-12 on both 2026-10-11 and the following day. App MCP tools/list and get_object returned the object with one projected date, 2032-08-12. Headless Chrome opened its object page and followed Open in graph. History showed 2032-08-17 superseded and 2032-08-12 current. The isolated service was stopped. This app check used direct claims. Nickname extraction used the controlled CLI fixture above.

2026-12-17 · Independent Verifier. Complete graph regression after boundary fixes and with local mock sockets permitted, 2,411 passed in 572.40 seconds. No skips or failed tests. Covers unrelated inputs, limits and access controls.

## Work log

- 2026-12-17 · Orchestrator. Investigate the cause and test general behaviour on independent examples.
- 2026-12-17 · Implementer. Added quote-backed nickname binding, bounded meeting replacements and equal-value run skipping. Controlled extraction with fake Lake and mixed-pair comparisons passed locally. Independent CLI, inbox, history and interface verification pending. No historical repair or live model run.
- 2026-12-17 · Implementer. Followed independent objections on modality, ambiguous introductions, titles and handles. Checked complete clauses, original nickname evidence, clipped quotes and marked appointment dates. Targeted tests pass, independent recheck pending.
- 2026-12-17 · Independent Verifier. Rechecked the reported ambiguity, date and handle defects after fixes. Local deterministic criteria passed. Integration and final regression scope remain with the orchestrator.
- 2026-12-17 · Implementer. Reproduced false sentence boundaries on both sides of numeric separators. Required separation after a sentence stop, including a stop outside the quote. Both truncated years retain ordinary conflicts. The full date still replaces the prior day. Targeted quote, entry and extraction checks passed.
- 2026-12-17 · Independent Verifier. Confirmed numeric boundaries, CLI, Chrome graph history and app MCP on the isolated Lake. Full suite rerunning with loopback permission after the sandbox denied mock server binding.
- 2026-12-17 · Independent Verifier. Full regression passed. All deterministic acceptance criteria checked.
- 2026-12-17 · Orchestrator. Closed after independent review, app checks and 2,411 graph tests. No historical rebuild or model result is claimed.
- Deviations: none.
