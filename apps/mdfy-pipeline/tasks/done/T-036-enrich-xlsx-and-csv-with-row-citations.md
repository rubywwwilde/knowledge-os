---
id: T-036
title: Enrich XLSX and CSV with row citations
status: done
roadmap: R-06
spec: SPEC-025
created: 2026-11-26
updated: 2026-11-26
---

## Goal

A reader can open a watched workbook or CSV in Knowledge OS, understand its source-stated shipment exception, and jump from Contents to the exact observation and requirement rows.

## Acceptance criteria

See [SPEC-025](../../docs/specs/SPEC-025-enrich-xlsx-and-csv-with-row-citations.md).

- [x] AC-1. Both original conversions survive publication and the guide explains each shipment exception.
- [x] AC-2. Contents focuses the right sheet rows and CSV records.
- [x] AC-3. Only authorized, verified conversion material reaches the text role.
- [x] AC-4. A source or provenance change prevents enriched publication for the wrong version.
- [x] AC-5. Model failure and historical terminal rows preserve a readable base note.

## Evidence

The clean local baseline is `bedca9dc4200605ad5b88a04227ee3523f03b903`. The published baseline examined is `0a9bb655a7289630eff3916fbb2fcb357eefc38d`. Both still skip XLSX and CSV description with a configured text role. All five criteria passed on the assembled source based on `f858498545d093abb02f5ce4b4b05414b1c685db`. The real-model run confirmed both source bodies, the labeled amount evidence and four row jumps. The final UI reopened both stored notes and retained valid controls beside rejected spans. Independent restricted, timing, failure and history cases agreed with the service traces and SQLite. [Recorded scenario](../../scenarios/T-036-enrich-xlsx-and-csv-with-row-citations.md)

Both code re-reviews passed. `pnpm check` and `pnpm test` passed, with 753 workspace unit tests and 69 browser tests. The final Python run passed 2,672 tests, with two skipped and one benchmark deselected. The runtime Python files were identical between the two final snapshots. An earlier 1 ms transport stress failure passed on targeted reruns and in the full repeat.

## Work log

- 2026-11-26 · Orchestrator. Reserved this slice for direct XLSX and CSV enrichment. Coordinated the shared paths and the dependency on the raw workbook scan change. The wider qualification in SPEC-019 AC-12 and AC-13 remains open.
- 2026-11-26 · Orchestrator. The implementation reused compact v4 and the existing Note panel view. The source-review model now sees the same numbered lines as discovery. For XLSX, quantitative assertions use the multi-quote guide statements so the observation value and its role can each be cited. CSV continues to publish its supported structured quantities. A converted table whose protected row exceeds the shared discovery window still keeps its base note with `section_map_limit`. The shared cap applies to both formats.
- 2026-11-26 · Implementation record. Deviations: none within SPEC-025's accepted scope. The shared discovery cap and wider SPEC-019 matrix remain as recorded in the scenario.
- 2026-11-26 · Verifier. Accepted the small XLSX and CSV shipment scenario after running the actual app with the real text role and verifying the final UI against saved notes. Retained evidence for the restricted transport, source-switch timings, original note fallback and older terminal rows. The oversized protected-row limit and wider SPEC-019 qualification remain open.
- 2026-11-26 · Orchestrator. Closed after independent acceptance and two code re-reviews. The checked patch is retained in the formats worktree pending approval for integration and publication.
- 2026-11-26 · Publication. XLSX and CSV row-linked enrichment was published in `origin/main` as [`0c56327`](https://github.com/rubywwwilde/knowledge-os/commit/0c56327cebe12b643b3cfb45d17c9ea62aecaa98). That revision passed [GitHub Actions CI](https://github.com/rubywwwilde/knowledge-os/actions/runs/45857627435) on its first attempt.
