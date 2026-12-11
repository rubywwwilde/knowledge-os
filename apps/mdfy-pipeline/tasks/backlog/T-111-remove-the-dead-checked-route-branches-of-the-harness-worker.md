---
id: T-111
title: Remove the dead checked-route branches of the Harness worker
status: backlog
roadmap: R-03
created: 2026-12-10
updated: 2026-12-10
---

## Goal

After [SPEC-099](../../docs/specs/SPEC-099-harness-enrich-with-review-passes-is-the-only-enrich.md) the passes route is the only Enrich, but `src/memory_os/harness_worker.py` still carries the branches of the earlier checked route: `generate` and `_archive` with `passes_runtime=False` (the default), `overlay(long_overlay)` and the short and long overlays, the `MAX_BYTES` archive bound, and the `boundaries` and `previous` parameters. Production passes `passes_runtime=True`, `boundaries=None` and no `previous`; nothing else reaches those branches.

## Acceptance criteria

- [ ] `generate` and `_archive` take only what the passes route sends; the non-passes branches, `passes_runtime`, `boundaries` and `previous` are gone.
- [ ] Every name the graph worker pins stays with its value: `MAX_BYTES`, `MODEL`, `PROVIDER`, `PASSES_*` and the long overlay (`LONG_OVERLAY`, `overlay`), and the broker's names. Check against the graph suite (`KOS_GRAPH_ENRICH_RUNTIME` set to the built `src/memory_os`) and the search suite, which load `model_config.py` by path.
- [ ] The tests that drive those parameters are rewritten to the passes route's arguments, not deleted: `tests/test_harness_amendment11.py` (lines about 486 and 510), `tests/test_harness_amendment12.py` (189, 213, 241, 271, 281, 282, 290), `tests/test_harness_spec095.py` (180, 187, 189, 426), `tests/test_harness_spec095_size.py` (47, 60, 65, 67, 588, 614), `tests/harness_support.py` (89). The size test at line 67 (`_archive` with the checked bound) goes with the bound.
- [ ] The full pipeline, graph and search suites pass.

## Evidence

REVIEW-1 round 2 of the SPEC-099 build (sandbox `cleanup-2026-12-10/spec099/REVIEW-1-round2.md`, L3); the call sites are listed above.

## Work log

- 2026-12-10 · SPEC-099 fix round. Created from REVIEW-1 (L3 of round 2): deferred because about twenty worker-mechanics tests call these parameters and the graph worker pins the names above.
