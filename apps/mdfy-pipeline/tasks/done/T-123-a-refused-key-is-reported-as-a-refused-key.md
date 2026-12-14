---
id: T-123
title: A model key the provider refuses is reported as a refused key
status: done
roadmap: R-04
spec: SPEC-109
created: 2026-12-14
updated: 2026-12-14
---

## Goal

A Harness description whose key the provider refuses ends at once as `failed / model_key_refused`, with one upstream
request, not as `model_answer_invalid` after 18; three passes of upstream faults end `model_unreachable`
([SPEC-109](../../docs/specs/SPEC-109-a-refused-key-is-named-and-no-harness-container-outlives-the-service.md), part K).

## Acceptance criteria

- [x] AC-1 · A 401 is latched and named
- [x] AC-2 · Three passes of upstream faults are not an invalid answer
- [x] AC-3 · Live: a wrong key on the stand

## Evidence

- AC-1, AC-2: `tests/test_spec109_key_refused.py` (12 tests) and the broker, worker and passes tests; they failed before
  the fix. Accepted by the two reviewers (Opus and Sonnet).
- AC-3: [the live scenario](../../scenarios/SPEC-109-a-refused-key-and-a-hard-kill.md), independent Verifier (Sonnet): one
  request answered 401, one pass, `HARNESS_NOT_PUBLISHED reason=model_key_refused`; the web app's row "Not enriched" with
  the tooltip "the model provider did not accept the key"; the key in no log line.

## Work log

- 2026-12-14, Orchestrator: cause read in the acceptance's log and the code: the broker sends every status other than
  200, 403 and 429 to the worker as a temporary 502 `upstream`, and the passes route ends every run without a
  description as `model_answer_invalid`. Spec drafted.
- 2026-12-14, Orchestrator: the spec Verifier (Opus) found 6 points on SPEC-109; applied (a 401 settles at 0 on every
  route and amends SPEC-099 E4 for 401 only; K4 needs at least one pass and covers `rate_limited`). Code and the AC-1,
  AC-2 tests in place (DEC-098); the broker, worker and passes tests failed before the fix.
- 2026-12-14, Orchestrator: the reviews found that the worker kept an upstream fault the model had answered after (a
  run that did reach the model ended `model_unreachable`), and that a broken stream writes a 200 outcome row after its
  `denied` row. The broker's outcome row now says `complete`; the worker forgets only an upstream fault (`upstream`,
  `upstream_stream`, `rate_limited`) and only after a finished answer; a ceiling survives a request in flight. Tests for
  the three sequences. Left as named: a parallel request's finished answer can clear another request's upstream fault
  (a rare over-report, not a lost cause).
- 2026-12-14, Orchestrator: live check passed (independent Verifier, Sonnet); full suites pass (module 3,413; server
  889; web 299; Playwright 83). Task done.
- 2026-12-14, Orchestrator. Deviations: none from SPEC-109 part K as amended (K4 forgets only an upstream fault, only after a finished answer).
  Named, not changed: a parallel request's finished answer can clear another request's upstream fault.
- 2026-12-14, Orchestrator. Implementation: the Orchestrator (Opus) wrote the code itself, not a Sonnet Implementer.
