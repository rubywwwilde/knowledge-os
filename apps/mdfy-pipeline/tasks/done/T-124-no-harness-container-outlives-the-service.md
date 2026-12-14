---
id: T-124
title: No Harness container or volume outlives the service that made it
status: done
roadmap: R-04
spec: SPEC-109
created: 2026-12-14
updated: 2026-12-14
---

## Goal

A service process that dies without its cleanup (a hard kill) leaves no Harness broker running, and the next start
removes whatever containers and volumes an earlier process of the same instance left
([SPEC-109](../../docs/specs/SPEC-109-a-refused-key-is-named-and-no-harness-container-outlives-the-service.md), part C).

## Acceptance criteria

- [x] AC-4 · The broker exits when its host's pipe closes
- [x] AC-5 · The start removes this instance's leftovers and nothing else
- [x] AC-6 · Live: a hard kill leaves nothing behind

## Evidence

- AC-4, AC-5: `tests/test_spec109_containers.py` (8 tests) and the Harness suite (643 passed). Accepted by the two
  reviewers (Opus and Sonnet).
- AC-6: [the live scenario](../../scenarios/SPEC-109-a-refused-key-and-a-hard-kill.md), independent Verifier (Sonnet):
  after `kill -9` of the stand during a pass, the broker container was gone within 3 s and the worker's within 19 s; the
  next start logged `HARNESS_LEFTOVERS_SWEPT containers=0 volumes=2 failed=0` and the file was described.

## Work log

- 2026-12-14, Orchestrator: cause read in the code: the Docker clients run in their own session with stdin closed
  after the payload, so nothing ties the broker to the service, and no start looks for leftovers. Measured: a `docker run -i` container whose client is killed gets end of file on its stdin. Spec drafted.
- 2026-12-14, Orchestrator: the spec Verifier (Opus) found that the worker gets no end of file (its stdin carries the
  prompt) and that the sweep must verify the sandbox first. The worker now runs `dsh` under `timeout` with the call's
  seconds; the sweep runs `sandbox_checked` and logs its code. Code and the AC-4, AC-5 tests in place (DEC-099).
- 2026-12-14, Orchestrator: the reviews added the sandbox codes to the vocabulary, a `sweep_failed` line when the sweep
  raises, and a test stub so a door started under the profile in a test runs no sweep against a real Docker. The Docker
  version was removed from the records; DEC-099 says the call's `-input` volume stays until the next start.
- 2026-12-14, Orchestrator: live check passed (independent Verifier, Sonnet); full suites pass (module 3,413; server
  889; web 299; Playwright 83). Task done.
- 2026-12-14, Orchestrator. Deviations: none from SPEC-109 part C. Not isolated live: that the broker stopped because its stdin closed (the
  timing matches; AC-4's test covers the cause).
- 2026-12-14, Orchestrator. Implementation: the Orchestrator (Opus) wrote the code itself, not a Sonnet Implementer.
