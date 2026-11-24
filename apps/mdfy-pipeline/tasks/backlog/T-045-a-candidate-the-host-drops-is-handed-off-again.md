---
id: T-045
title: A candidate the host drops is handed off again
status: backlog
roadmap: R-03
created: 2026-11-24
updated: 2026-11-24
---

## Goal

No candidate version of a watched file stays unconverted until the next worker start. The reading of SPEC-030 found, in the pushed hand-off (SPEC-021), versions the host drops for the rest of a worker's life: a submission that throws ends `dispatch_failed`, marked retryable but never retried; a lookup that gives up is never admitted; an intake overflow keeps nothing until the next drain; renaming a file from a non-candidate name to a candidate name (`x.bin` → `x.txt`) starts no new version, so nothing is handed off; a refusal at admission when no path is found. SPEC-030 only shows these honestly (`dropped` with its reason); this task removes the causes.

## Acceptance criteria

Provisional until SPEC-021 is amended.

- [ ] A retryable dispatch failure and a given-up lookup are tried again with backoff within the worker's life; an overflowed version is admitted when room frees, not only at the next drain.
- [ ] A rename that turns a file into a candidate hands its current version off.
- [ ] Each case has a test with a fake service; the live acceptance of SPEC-021 still passes.

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the Verifier's reading of SPEC-030 (finding 2, first raised by the application): causes in SPEC-021's built behaviour, fixed under the owner's root-cause rule after T-041's read part, which the app's screen needs on 2026-11-26.
