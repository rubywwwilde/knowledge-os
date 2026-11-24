---
id: T-004
title: Read and enrich mixed PDFs
status: done
roadmap: R-02
spec: SPEC-004
created: 2026-11-20
updated: 2026-11-20
---

## Goal

Return a verified host note for PDFs containing native text, figures and scans. Expose the route, partial results, and the separate description outcome.

## Acceptance criteria

- [x] AC-1 — Verify page selection and preservation through the service.
- [x] AC-2 — Verify eligible text and validated metadata through the host.
- [x] AC-3 — Verify recovery, time bounds and persisted stage evidence.
- [x] AC-4 — Check a real provider and privately deliver the authorized example.

## Evidence

The [independent verification scenario](../../scenarios/T-004-read-and-enrich-mixed-pdfs.md) records the real HTTP and watched-folder probes, time-bounded failure, durable recovery, and separate checks of real-model output and persisted evidence.

## Work log

- 2026-11-20 · Orchestrator. Owner authorized implementation and a scoped real-material acceptance. The Architect and independent Verifier calibrated visual selection against local measurements and agreed on preserving native text while appending labeled visual descriptions. Implementation is in progress.
- 2026-11-20 · Verifier. Accepted AC-1 through AC-4. Verified successful and failed caller results against the route trace and persisted state. The private real-model output and its verified trace remain local.
- 2026-11-20 · Implementation. Registered format-owned readers, added PDF page inspection and bounded visual calls, and independently scheduled durable header description. A provider fault retains the verified base note. The host validates both unit histories against the final response. The first private run exposed mixed versions of the subprocess request during a live edit. The transport now accepts both envelopes. A fresh host run delivered the verified note. Deviations: none.
- 2026-11-20 · Orchestrator. Final regression and scope check: 55 Python tests and all host suites passed; the legacy standalone HTTP scenario and model-free watched-version scenario also passed. Besides assigned source, test, scenario and project records, two ignored pytest cache entries changed (`.pytest_cache/v/cache/lastfailed` and `nodeids`). The private export and a filtered copy of its route log are outside the repository.
