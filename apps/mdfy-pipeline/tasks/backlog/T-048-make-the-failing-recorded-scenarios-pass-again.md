---
id: T-048
title: Make the failing recorded scenarios pass again
status: backlog
roadmap: R-05
created: 2026-11-24
updated: 2026-11-24
---

## Goal

Five recorded scenarios of this module fail on the published base, independently of the format converters' work: a recovery of watched text versions, two cases of the standalone HTTP service, an interrupted long recording and a failure case of the text acceptance. Each is diagnosed to its root cause and fixed in the product or, where the product is right and the scenario is stale, in the scenario, with the reason recorded.

## Acceptance criteria

- [ ] `scenarios/check_text_host_versions.py --only recovery` passes (it times out at "watched version outcome").
- [ ] `scenarios/check_http_service.py` case `one` passes (its SQL-write audit lists `unexpected` twice).
- [ ] `scenarios/check_http_service.py` case `three` passes (the restart `again` assertion, about line 501).
- [ ] `scenarios/check_watched_speech.py <recording> interrupt --after-core 72` passes (it times out at "owned child ready").
- [ ] `scenarios/check_text_acceptance.py --only failure` passes (index 5: description `model_unreachable`).
- [ ] For each: the cause is written in the Work log, and a change of a scenario says why the product is right.

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the format converters' session, whose Verifier found these five failures on the published base and confirmed they fail identically without its change. Not started: these sessions were wound down by the owner the same day. Which base they ran on is not recorded here; rerun each on the current `main` first, since T-040 since changed the store's statements and the host's start steps.
