---
id: T-142
title: An Enrich pass that runs out of time is named a timeout, not a fault of the source
status: done
roadmap: R-05
created: 2026-12-15
updated: 2026-12-15
---

## Goal

A large text note's Enrich ran out of its pass time on an invented stand (the graph module's live check AC-20 of its Harness runs), and the item was
recorded `failed / source_unreadable`. The source had been read and checked. The cause is the timeout's cleanup. `generate`
stopped the pass with `harness_timeout`, removed the worker's container, and closed the `docker run` client. That client was
exiting or had exited and was not yet reaped. On macOS, `killpg` refuses a signal to such a process group with `PermissionError`. That
`OSError` replaced the timeout, so no further pass ran, and the describe step read any `OSError` as a fault of the source.

Now the timeout stays a timeout: the next pass runs as designed. A description whose every pass ran out of time ends
`model_timeout`. An `OSError` from the Harness machinery is no longer named a fault of the source.

## Acceptance criteria

- [x] Closing a worker or broker client that exited between `poll` and `killpg` raises nothing, and the attempt ends on its
  own stop (`harness_timeout`); a refused signal to a client still running is still raised
- [x] A description whose passes all ended `harness_timeout` ends `failed / model_timeout` (`harness_no_description`);
  a timeout beside another empty pass ends as before
- [x] An `OSError` that leaves `harness_enrich.run` ends the description `failed / unexpected` with its class in
  `HARNESS_NOT_PUBLISHED`, never `source_unreadable`; a `SourceError` during the run keeps its own reason
- [x] Live: the timeout's cleanup on the real Docker client ends with `harness_timeout` on the fixed code

## Evidence

All on invented data; no model was paid.

- The stand's log (line 1's AC-20, the 62,632-character note): `HARNESS_STOP reason=timeout` at 600 s of the draft pass,
  then `HARNESS_PASS_ENDED outcome=no_output reason=-`, with no `HARNESS_ATTEMPT_MEASURED` and no `HARNESS_PASSES_DECIDED`
  (the cleanup raised before both), then `HARNESS_NOT_PUBLISHED reason=source_unreadable`; 1,769 s of the description were
  left when the pass started. The only other pass timeout in the sandboxes' logs (a format-2 stand, 2026-12-10) ended
  `harness_timeout`, and its next passes described the note.
- On this Mac, `os.killpg` on a group whose only member exited unreaped raises `PermissionError` (reproduced).
- Tests: `tests/test_t142_timeout_reason.py`, 8 tests. Four fail on `main`'s code. The test of a child still exiting when
  the signal is refused fails on the first version of the fix. The affected suites (provider door, SPEC-095, its size cases,
  SPEC-099, SPEC-109, amendments 10 and 11) pass: 315 tests.
- The cause of the timeout, measured from the log: no contention. In the pass's ten minutes the stand's only model
  requests were this pass's (85); the worker runs one unit at a time; the graph runs started at 09:30, six minutes after
  the timeout. Request latency was ordinary (median 4.8 s; alone 3.5 to 5.1 s) and output ran at 69 tokens a second
  (alone 56 to 60). 583 of the 600 s were spent waiting on the model, for 84 tool steps and 40,240 output tokens. The same
  note's draft alone took 36 steps and 9,784 tokens. The model kept rebuilding its section anchors and did not finish in time.
- Review (Sonnet): pass; one nit taken (the pipes now close on every path). Second review of the changed `close` (Sonnet): pass.
- Live, Verifier (Sonnet): the timeout's cleanup on the real Docker client (`_Pipe` running a container, `_guard` past a
  2.5 s deadline, `_remove_container`, `close`), as `generate` does it. Before the fix: `PermissionError` in 4 of 100 and
  2 of 100. With the first version of the fix: still 3 and 4 of 100, because macOS refused the signal while the client was
  still exiting and one `poll` came too early. With the final version: `harness_timeout` in 200 of 200; `close` took 0.39 s
  on average, at most 1.2 s. In one iteration the container outlived `_remove_container` under the parallel load. The
  service's start sweeps such leftovers by their labels (SPEC-109, part C). The check's containers carried no labels and
  were removed by hand.

## Finding

The model's own path, not load, used up the pass. On the shared stand the draft took 84 tool steps and 40,240 output tokens
and did not finish in 600 s, rebuilding its section anchors again and again. The same note's draft alone took 36 steps and
9,784 tokens. Recorded at the product session's word of 2026-12-15; not fixed here.

## Work log

- 2026-12-15, line 3 (pipeline and server fixes): recon at no spend on the AC-20 stand's log and diagnostics. Cause found
  and reproduced; fix and tests written. The live check showed the first fix incomplete. The fix now waits for an
  exiting client, and it passed a second review and a second live check. Also, the run's own horizon surfaces as
  `harness_timeout`: a description whose last pass ran into it after earlier timeouts now ends `model_timeout`, where it
  read `model_answer_invalid`. Not done here: an app action to Enrich one file again (a product choice, put to the
  product session), and `docs/STATE.md` (the shared-pipeline session writes it).
- 2026-12-15, line 3: accepted by the product session; the model-path finding recorded above as a finding.
