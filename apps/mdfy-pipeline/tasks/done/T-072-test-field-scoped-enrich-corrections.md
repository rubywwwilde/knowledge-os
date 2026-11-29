---
id: T-072
title: Test field-scoped Enrich corrections and draft retention
status: done
roadmap: R-04
created: 2026-11-28
updated: 2026-11-28
---

## Goal

Test whether source-backed, field-specific corrections improve a Luna-generated
guide while preserving correct material and retaining the valid draft on failure.

## Acceptance criteria

- [x] Freeze Gateway, fresh omissions and a complete control. Run Luna on each and
  independently verify semantic changes, exact source links and untouched fields.
- [x] Reject an invalid correction without applying any of it. Exercise an editor
  timeout after a live audit and verify byte-identical retention of the valid draft.
- [x] Record calls, timing, restored facts, remaining omissions and any false
  findings or regressions. Distinguish the experiment from a change to Enrich.

## Evidence

An isolated Python replay used frozen synthetic sources and drafts with Luna. The
independent verifier checked the frozen digests before and after, compared the
source and fields, and read every resulting note with the compact reader. All ten
notes were structurally valid and retained the source bytes. This was a research
experiment, not a change to Enrich or a browser test.

| Case | Comparable result | Calls sent | Review time |
| --- | --- | ---: | ---: |
| Gateway | Fallback; 0 of 3 seeded gaps fixed | 2 | 48.346 s |
| Technical omission | Fixed; other visible facts preserved | 2 | 11.294 s |
| Fresh experiment | Summary fixed; Contents lost supporting evidence | 2 | 17.082 s |
| Fresh meeting | Fallback; omission remains | 2 | 24.631 s |
| Complete compound control | Unnecessary edit removed a true indexed fact | 2 | 8.704 s |
| Chat control | Summary and Contents refined; Contents lost supporting evidence | 2 | 19.824 s |
| Additional atomic control | Empty audit; no editor call; bytes unchanged | 1 | 2.223 s |
| Simulated editor timeout after live audit | Fallback; bytes unchanged | 1 | 28.162 s |

Two of six intentionally seeded gaps were restored: the technical omission and
the experiment restriction. Gateway's audit identified two gaps but missed the
log destination; the invalid editor response rejected the entire patch. Its
proposed Summary also omitted the results recipient. The meeting audit incorrectly
flagged an equivalent conditional; its proposed patch would have contradicted the
unchanged claim relation, but validation rejected the transaction. The compound
control's removed fact remained in the visible Summary, but disappeared from its
machine claim. The atomic control was added afterwards and does not replace that
failed control.

The eight comparable trials include the simulated timeout and the additional
control. Two earlier attempts on the same chat and technical drafts used a
transiently different editor language payload and are retained as diagnostics,
not counted as the comparable results. Both fell back unchanged. Across all ten
attempts there were 19 dispatches and 18 actual provider sends; five attempts
returned byte-identical fallback drafts. The simulated timeout made no editor HTTP
send and does not demonstrate a real provider outage. Times include review work in
this experimental harness and are not end-to-end upload latency.

Offline controls rejected an off-scope target, nonexistent source quote, changed
editor citation and missing requested edit; simulated timeout, publisher failure
and reader failure also returned the baseline. The checks enforce field and exact
citation selectors, but do not prove that a citation supports the finding or all
claims left in an edited field. The accepted evidence regressions and false
findings demonstrate that limit. Raw fixtures, traces, outputs, independent digest
checks and the verifier's detailed comparison were retained with the experiment.

## Work log

- 2026-11-28 · Orchestrator. The owner requested an autonomous replay on Luna. Use
  short invented notes and exact source references. Run the experiment outside the
  product path and retain its accepted inputs and outputs for independent checking.

- 2026-11-28 · Orchestrator. Recorded the experiment result and the model-review
  follow-up in R-04. The archive remains outside git. Its SHA-256 is
  `273110e7d1e15556ae89436288cca5f16070c074d9dbd7b04499500ff830b206`.
