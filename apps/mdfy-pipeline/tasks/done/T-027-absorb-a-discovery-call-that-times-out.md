---
id: T-027
title: Absorb a discovery call that times out
status: done
roadmap: R-04
spec: SPEC-017
created: 2026-11-23
updated: 2026-11-23
---

## Goal

A long text, recording or PDF keeps its description when one discovery request runs past the 90-second call limit: the window is split once and each part asked once, as a rejected or truncated answer already is ([SPEC-017](../../docs/specs/SPEC-017-absorb-a-rejected-discovery-answer.md)). Today a discovery `model_timeout` ends the whole description. In the measurement of enrichment, discovery calls already took up to 79 s on a report; the header facts of [T-026](../active/T-026-the-header-keeps-events-quantities-requirements-and-targets.md) make answers longer.

## Acceptance criteria

- [x] AC-10

## Evidence

### Live acceptance (Verifier, Sonnet, 2026-11-23)

AC-10 accepted. Module tests `tests/test_discovery_timeout.py`: 8 passed (the task said 9; the file holds 8). Live, request K held 95 s: meeting (K = 1) done with 3 requests (windows 1 + 2), and native text of 12 windows (K = 5) done with 14 requests (12 + 2); each `SECTION_MODEL_FAILED reason=model_timeout child_end=parent_timeout` at about 90,005 ms, then `SECTION_WINDOW_SPLIT reason=model_timeout` with the parts meeting at the cut, no rejection for the timeout, no same-size retry, base digests kept. With the first part held too both end `model_timeout`, base byte-identical, two requests for the window and none for the other part. Record: [scenarios/T-021-absorb-an-invalid-discovery-answer.md](../../scenarios/T-021-absorb-an-invalid-discovery-answer.md).

## Work log

- 2026-11-23 · Orchestrator. Opened from the third reading of SPEC-020 by its Verifier (Opus): SPEC-020 had defined the timeout split itself, which belongs to SPEC-017. SPEC-017 is under live acceptance (T-021), so its amendment is written after T-021 is accepted; T-026 is built after this task is accepted.
- 2026-11-23 · Orchestrator. T-021 is accepted; the amendment of SPEC-017 is commissioned from its Architect (Opus).
- 2026-11-23 · Architect (Opus). Wrote the amendment into SPEC-017 (back to `draft`): a discovery `model_timeout` with at least 90 s left splits the window once without a same-size retry; a part that times out ends `model_timeout`; 90 s or less left stays `model_budget`; no new key or reason. Measured first: T-020's 212 discovery calls, median 29.9 s, 13 above 60 s, longest 79.0 s; in T-021's recordings call time follows completion tokens (about 5 s + 9.5 ms per token), so a part with half the material takes about half the generation time. DEC-017 amended. Provisional criteria replaced by AC-10.
- 2026-11-23 · Architect (Opus). Fixed Finding 27 in SPEC-017 in place (stays `ready`): the 540 s bound with a timed-out retry, "more than 90 s", no rejection event on a timeout, `child_end` possibly `exit_ok`, and the Verifier's fit (4.0 s + 11.0 ms per token).
- 2026-11-23 · Implementer. Built the amendment in `absorb_discovery` (`section_models.py`): a discovery request that ends `model_timeout` (only a request sent with more than 90 s left gets that far; `_ask_once` still turns a later one into `model_budget`) goes to the split at once, with no same-size retry and no `model_unreachable` re-send, and logs no `SECTION_RECORD_REJECTED`; the `SECTION_WINDOW_SPLIT` reason is `model_timeout`; a part that times out, and a window of one candidate that times out, end `model_timeout`; a retry that times out after a rejected first answer splits too (6 requests at most per window, tested over every script of 6 answers drawn from valid, rejected, cut and timed out). `scenarios/speech_controlled_provider.py` gains `--hold-discovery N[,M] --hold-seconds S` (default 95): the answer to those discovery requests, counted from 1, is held after the upstream has answered; it also stops a held request's write from raising once the service has given up. Tests: `tests/test_discovery_timeout.py` (9 tests: more than 90 s left, a part that also times out, 90 s or less left, retry then timeout, a part that times out after its own rejection, a single candidate, a PDF window, the bound). Whole module suite and `gm.py check` as reported to the Orchestrator. MAP.md not touched (concurrent build); the row to add is `tests/test_discovery_timeout.py` — "Verify that a discovery call that times out is split once, the part limits and the budget case (SPEC-017, AC-10)" — pytest — Scripted model role.
  Deviations: none. A live run (AC-10) was not made; the scenario driver is the Verifier's.
- 2026-11-23 · Verifier (Sonnet). AC-10 accepted live on the meeting and on a 12-window native text, with and without the first part held; ticked. No product code changed.
- 2026-11-23 · Orchestrator. Closed: AC-10 accepted live by a Verifier (Sonnet); its figures checked by a separate read-only agent (Sonnet), nine of nine confirmed. The module test file holds 8 tests, not the 9 the build entry said (it listed the same 8 cases). [T-026](../active/T-026-the-header-keeps-events-quantities-requirements-and-targets.md), which depends on this task, may now be built once [T-023](../done/T-023-describe-long-text-without-blank-lines.md) is accepted.
