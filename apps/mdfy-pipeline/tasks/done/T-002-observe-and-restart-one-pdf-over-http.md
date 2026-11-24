---
id: T-002
title: Observe and restart one PDF over HTTP
status: done
roadmap: R-01
spec: SPEC-002
created: 2026-11-20
updated: 2026-11-20
---

## Goal

Expose the reader through the agreed loopback HTTP operations. A caller can submit without waiting, follow one worker and its events, read the note and request a fresh conversion of that version.

## Acceptance criteria

- [x] AC-1 — submit a host PDF by path, observe the single worker and retrieve the expected Markdown by digest.
- [x] AC-2 — start a fresh conversion, distinguish source failures and retain earlier events.
- [x] AC-3 — recover committed work after a process interruption and enforce the loopback access checks.

## Plan

Use the [standalone HTTP specification](../../docs/specs/SPEC-002-observe-and-restart-a-pdf-over-http.md). Wrap the accepted reader with one worker and a durable item and event store. Drive a separate service process over HTTP and compare its replies and correlated logs to independently read state. This delivers the service criterion in the [first host PDF milestone](../../docs/specs/SPEC-001-first-pdf-from-the-host.md).

## Evidence

Accepted by independent verification on 2026-11-20 against the working tree based on `197aabd`. The [scenario and results](../../scenarios/T-002-observe-and-restart-a-pdf-over-http.md) give the repeatable CLI, inherited control protocol, correlated traces and direct SQLite readback.

- AC-1 passed. Two zero-wait calls joined one pending digest without a durable receipt, and one unit produced the exact note in epoch 0. Readback by digest and UUID, full and filtered pagination and SQLite agreed. A later repeat recorded a receipt event and reused the completed conversion. Seatbelt and the sanitized SQLite statement trace accounted for writes, and the host fixture was unchanged.
- AC-2 passed. Each restart used its event sequence as the new epoch. The fresh note was reissued in the successful epoch. Missing, changed and unreadable sources yielded distinct terminal reasons and no stale note. Damaged and unsupported data were visible failures. The queued change and removal yielded retained refusals with no durable receipt, and later legitimate work completed. The open failure trace matched HTTP and stored state.
- AC-3 passed. Independent listener inspection and startup locking matched the contract. Foreign Host, foreign Origin and missing token were refused without writes. The interrupted unit remained unmatched and a new unit completed in the same epoch. Both RAM-only requests were lost and could be retried. A committed note remained readable after its source was removed. SIGTERM released the active waiting call with the current non-final result and exit 0 within the bound.

The native loopback run passed `uv run --locked pytest -q` (34 tests) and `python3 methodology/gm.py check .` (zero errors and notes).

## Work log

- 2026-11-20 — Orchestrator: Follows the verified reader. No code or acceptance evidence yet.
- 2026-11-20 — Linked the independently reviewed service specification and its three criteria. Implementation is next.
- 2026-11-20 — Owner authorized development. Implement the service first, then integrate it into the host after independent acceptance.
- 2026-11-20 — Implementer: Added read-only stable hashing on submission and take-in, a FIFO worker, and SQLite receipt, restart, unit and note transactions. The Door regression suite passed with the existing reader suite. Real-process verification remains with the Verifier.

- 2026-11-20 — Verifier: Accepted AC-1 through AC-3 after driving the real loopback service and matching its replies, logs and SQLite state. Preserved the independent scenario and repeatable runner.

Deviations: none
