---
id: T-173
title: Keep the graph idle bound and settle the final request
status: done
roadmap: R-07
created: 2026-12-16
updated: 2026-12-16
---

## Goal

Keep the existing answer-state detector and give in-flight requests bounded time to report
their charges under SPEC-096 amendment (o). Independent review precedes implementation.

## Acceptance criteria

- [x] The existing stop settles outstanding requests without buying another (SPEC-096, AC-57).
- [x] An interrupted settlement neither extends the pass nor frees unconfirmed money (SPEC-096, AC-58).

## Evidence

Independent verification on the working changes based on `1af9a4d`, 2026-12-16.

- AC-57. In `test_graph_idle_loopback.py`, with and without spare budget, a local recording
  upstream received exactly 120 POSTs. Replies 120 and 119 arrived in that order. Call 121 stayed
  out. Both ledgers gave USD 0.0123. In the spare-budget case the next pass received USD 0.4777. The ordinary cutoff,
  a cut, an already settled charge, changed state, failed checks and length boundaries are covered
  in the idle, cut and bound suites.
- AC-58. A confirmed 401 left USD 0.0119 in the same test setup. Cancellation and a deadline
  with 250 ms left retained the outstanding reservation. The separate settlement tests cover
  malformed, duplicate and late outcomes, a missing admission acknowledgement, closed pipes,
  grace expiry and cancellation. A real worker container with delayed stub status checked cleanup.
  The server relay preserved the decision, counts and final cost. Nine selected relay tests passed.
- The full graph suite passed 2,339 tests. Three optional checks were skipped because the path to
  Enrich was unset. Naming the sibling tree exposed a stale comparison against a non-streaming
  bound. The tests now discover the sibling and compare the live streaming bound, retaining the
  older check where defined. The final targeted run passed all 50 tests, including those three
  checks and the five new loopback cases. No savings claim follows from these controlled runs.

## Work log

- 2026-12-16, Architect: traced request accounting and teardown at 1af9a4d. Drafted (o)
  separately from T-172. No runtime change or paid run.
- 2026-12-16, Implementer, local changes on 1af9a4d. Built (o). The host requests closure
  over the lifetime pipe. The broker acknowledges after POST writes and keeps reading replies.
  The host fences the shared grace at the pass deadline, reports its exit as the relay's
  `outcome` and keeps the full limit if closure is still unconfirmed after cleanup.
  Review fixes require consistent price, charge and reservation even before idle and ignore late
  cap rows. The last targeted run passed 159 tests across graph idle settlement, cut handling,
  the idle bound, provider wire and the cleanup outcome. This includes a 120-request loopback
  ledger, a real container with delayed stub status and direct replay through the server relay.
  Server GraphRun tests filtered by `relays` passed nine cases. See T-172 for the initial suite.
  Independent acceptance and the final full suite are pending. No paid measurement.
- 2026-12-16, independent Verifier and Orchestrator. Both criteria passed after adding the
  concurrent loopback cases. The detector and its length-dependent limits have not changed.
