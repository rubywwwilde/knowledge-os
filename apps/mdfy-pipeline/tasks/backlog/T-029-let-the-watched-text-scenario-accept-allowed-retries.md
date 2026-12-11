---
id: T-029
title: Let the watched-text scenario accept the retries the route is allowed to make
status: backlog
roadmap: R-03
created: 2026-11-23
updated: 2026-11-23
---

## Goal

The end-to-end example that `AGENTS.md` gives for watched TXT and Markdown, `scenarios/check_watched_text.py`, passes whenever the route behaves as specified. Today it fails on any model-driven retry, although the route is specified to retry.

## Acceptance criteria

- [ ] The driver's egress check accepts the request counts the specifications allow for each fictional source — a retried or split discovery window ([SPEC-017](../../docs/specs/SPEC-017-absorb-a-rejected-discovery-answer.md)) and the source review's retry and halving — and still fails on a request type or a count outside those bounds.
- [ ] A run with the real text model in which at least one retry happens ends with both notes verified against the host, the event feed and SQLite.

## Evidence

Found by the drift audit of 2026-11-23 by reading: `scenarios/check_watched_text.py` line 224 asserts `{"discovery": 1, "synthesis": 1, "review": 1}` for each note. The live acceptance of [T-012](../active/T-012-improve-timed-note-reading.md) (AC-5) recorded that the driver "stops at its own `review == 1` assertion on a model-driven retry, identically on the unchanged engine". Since [T-021](../done/T-021-absorb-an-invalid-discovery-answer.md) and [T-027](../done/T-027-absorb-a-discovery-call-that-times-out.md) discovery can also retry and split.

## Work log

- 2026-11-23 · Orchestrator (drift audit). Created from the audit: a recorded scenario named in `AGENTS.md` fails on behaviour its specification allows. The driver is acceptance tooling, so the change goes to a Verifier or an Implementer with the reading of the two specifications. Not started.
- 2026-12-10 · SPEC-099 build. The driver `scenarios/check_watched_text.py` is deleted: it verified the described note of the removed text route (versions 3, 4 and 6, retries of discovery and review), which no longer exists, so this task has nothing left to fix and is obsolete. Watched TXT and Markdown base notes are covered by `tests/test_door_formats.py` and the base-note reader `scenarios/read_host_text.py`; the host-side watch checks (aliases, versions, digest mismatch, recovery) by the restored `scenarios/check_text_host_versions.py` (base note only). `check_mixed_pdf_host.py` is deleted for the same reason: its note checks are the described note's contents table.
