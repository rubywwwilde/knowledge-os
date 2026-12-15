---
id: T-158
title: The recorder keeps what it received when the client has gone
status: done
created: 2026-12-15
updated: 2026-12-15
roadmap: R-05
---

# T-158 · The recorder keeps what it received when the client has gone

## Goal

`test_replay_provider.py::test_a_client_that_disconnects_mid_stream_records_nothing_stops_reading_and_leaves_a_partial_line`
passes every time, and the SPEC-077 recorder (`scenarios/replay_provider.py`, a test tool of this module) keeps in an
abandoned stream's partial line everything it received, as its own description says. Found in T-155's full run; the
product session routed it here as a fix under the owner's freeze (decision 397: fixes only).

## Acceptance criteria

- [x] Tests · A test that forces the client's going on the very line that carries the reasoning fails on the code
  before the change (the reasoning is lost) and passes after; the existing test no longer depends on whether the
  reasoning reached the recorder before the client hung up; `tests/test_replay_provider.py` passes repeatedly.

## Evidence

- 2026-12-15 · Facts, no spend. The failed run is in T-155's Findings: `partial["reasoning"]` was empty instead of
  `"thinking"`. The test hangs up after reading the first line of the stream; the upstream writes the content chunk
  and then the reasoning chunk at once. Each event is two lines (`data: …` and an empty line), and the recorder passes
  the upstream's lines on one by one. Both causes the product session asked about are real:
  - **The recorder** parsed a line only after writing it to the client: a line whose write failed was dropped before
    its content and reasoning were taken, though the partial line is described as "the content and reasoning
    received". On a loaded machine the client can hang up before the recorder writes the empty line after the content
    chunk; that write most likely still succeeds (a loopback peer answers it with a reset, not measured here), and the
    write of the reasoning line then fails and the reasoning is lost. The new test forces that last step directly.
  - **The test** hung up after the first line, so whether the reasoning chunk had even reached the recorder (rather
    than the recorder's 0.2 s poll finding the client gone first) was left to thread scheduling.
- 2026-12-15 · The change. The recorder takes a line's content, reasoning, refusal and identity into what it received
  before it writes the line on; recording the whole answer still happens only after the finish line was written to
  the client, and an error event is handled as before. The existing test now hangs up only after the reasoning line has
  reached the client. A new test, `test_a_line_received_when_the_client_has_gone_is_kept_in_the_partial_line`, calls
  `record_stream` with a handler whose writes fail from the reasoning line on: before the change it fails
  (`('abandoned', 'part', '') == ('abandoned', 'part', 'thinking')`), after it passes. `tests/test_replay_provider.py`:
  11 passed, three runs in a row.

- 2026-12-15 · Review (Sonnet, one reviewer at the product session's word): round 1 approve with changes, 0 blocking, 1
  should-fix (the test's wait for the reasoning line looped forever at the end of the stream, so a regression would hang
  the suite), 3 nits; the should-fix and two nits fixed (a bounded read that asserts the line was seen; the reset named
  as the likely mechanism, not measured). Round 2 approve, 0 findings. `tests/test_replay_provider.py`: 11 passed, three
  runs in a row. The full module suite runs with T-154's.

## Work log

- 2026-12-15 · Orchestrator (line 5) · Opened at the product session's word; both causes found, the failing-first test
  and the fix written. Stopping point: one review, then the full suite with T-154.
- 2026-12-15 · Orchestrator (line 5) · Two review rounds; done.
