---
id: T-155
title: The suite ignores the developer's settings
status: done
created: 2026-12-15
updated: 2026-12-15
roadmap: R-05
---

# T-155 · The module's tests ignore the developer's own settings

## Goal

The module's test suite gives the same result whatever `MEMORY_OS_*` settings the shell that runs it carries. An
acceptance run sets the Docling route's variables, and with them the suite failed exactly where it matters. Found by
the scans line on a clean `main`; the product session took it as a test-isolation fix under the owner's freeze
(decision 397: fixes only).

## Acceptance criteria

- [x] Tests · The full module suite passes with `MEMORY_OS_DOCLING_PYTHON` and `MEMORY_OS_DOCLING_TOKENIZER` set to the
  pinned runtime and without them; on the code before the change, with them set, `test_door_formats`,
  `test_door_models` and the trace sample fail.
- [x] Vocabulary · The module's collector accepts `route=docling-comparison`, the Docling route's own name, as the host
  relays it, and nothing else outside the code form; a test fails on the vocabulary before the change.

## Evidence

- 2026-12-15 · Facts, no spend. With the two variables set, on `a6f4d5f` and again on `ed25c69` (Granite in `main`),
  `test_door_formats.py`, `test_door_models.py` and `test_zz_trace_sample.py` give 3 failures. The service reads its
  settings from the process environment when a door starts, and in-process doors are started by the tests themselves:
  with the variables set they take the Docling route, so a format's four events and the upgraded store's
  `final` note differ from what the tests expect. The services a test starts as processes were already clean
  (`scenarios/service_env.py`, `clean_environment`); the in-process doors were not.
- 2026-12-15 · The trace sample's error is the session collector of `tests/conftest.py`: an in-process door on the
  Docling route logs `UNIT_FAILED route=docling-comparison`, and the module's vocabulary gave `route` the code form,
  which has no hyphen. `docling-comparison` is the route's real name (`docling_comparison.READER`, used by
  `door_steps.py` on every `UNIT_FAILED` and `CONVERT_ROUTE_*` line of the route), and the host relays it by an
  exception of its own (`apps/server/src/PipelineProcess.ts`). So it is not an unknown value the host would reject: the
  module's copy of the vocabulary lacked the host's exception.
- 2026-12-15 · The change, tests only. An autouse fixture `clean_settings` in `tests/conftest.py` removes from each
  test's environment every name that `clean_environment` (`scenarios/service_env.py`) does not keep, so the rule lives
  in one place: every `MEMORY_OS_*` variable (the Granite variables of SPEC-115 included), the three model keys and
  `KOS_MODELS_CONFIG`. A test that needs a setting sets it
  with `monkeypatch.setenv`, as they already do; the tests of the pinned Docling runtime read `MEMORY_OS_T325_*` when
  their module is imported, before the fixture runs. The vocabulary gains the form `route` (the code form or
  `docling-comparison`, like the `stage` form beside it, which mirrors the host's other exception), and `route` takes
  it. A new test `test_the_docling_route_s_name_passes_the_route_form_as_the_host_relays_it` fails on the vocabulary
  before the change (`bad_value route docling-comparison`) and passes after. The host's `PipelineVocabulary.test.ts`
  and `PipelineProcess.test.ts`, which read the same fixture, pass (82).
- 2026-12-15 · On `a6f4d5f`, full module suite: with the variables 3676 passed, 23 skipped; without them 3675 passed
  and 1 failed, `test_replay_provider.py::test_a_client_that_disconnects_mid_stream_records_nothing_stops_reading_and_leaves_a_partial_line`,
  which passed 5 times of 5 alone (see Findings).

- 2026-12-15 · On `ed25c69` (Granite and T-152 in `main`), the three named files with the variables set: 3 failed on the
  code before the change, as on `a6f4d5f`; with the change `test_door_formats.py` and `test_door_models.py` pass
  (`test_zz_trace_sample.py` checks blocks the whole suite emits, so it is judged only in a full run). Full module suite
  with the variables set: 3834 passed, 42 skipped, 29 deselected, run again on the final `conftest.py`: 3834 passed, 42 skipped, 29 deselected.
  Without them: 3834 passed, 42 skipped, 29 deselected.
- 2026-12-15 · Review (Sonnet, test-only change, one reviewer at the product session's word): round 1 approve, 0
  blocking, 0 should-fix, 3 nits (module-scoped fixtures run before the cleaning one; the prefix rule copied from
  `clean_environment`; the records' boxes). The first two were fixed (the fixture now removes what `clean_environment()`
  does not keep, and says what runs before it), the third with these lines. Round 2 approve, 0 findings: the set removed
  is the same as before for every environment.

## Findings

- `test_replay_provider.py::test_a_client_that_disconnects_mid_stream_records_nothing_stops_reading_and_leaves_a_partial_line`
  (the SPEC-077 replay recorder, `scenarios/replay_provider.py`, a test tool of this module, not the service) failed
  once: in the full module suite on `a6f4d5f` with this task's change, run without the Docling variables on 2026-12-15
  on a loaded machine (`1 failed, 3675 passed`), at `tests/test_replay_provider.py:195`, `partial["reasoning"]` was
  empty instead of `"thinking"`. It passed 5 times of 5 alone and in the three later full runs. It reads no setting this
  task touches; it looks like a timing race between the client's disconnect and the recorder's write of the partial
  line. Not fixed here: outside the task, and a fix needs its cause; the product session routes it.

## Work log

- 2026-12-15 · Orchestrator (line 5) · Opened at the product session's word; reproduced, the fixture and the route form
  written, the failing-first runs done; moved onto `ed25c69` (Granite and T-152 in `main`). Stopping point: the full
  suites on `ed25c69` and one review.
- 2026-12-15 · Orchestrator (line 5) · Full suites on `ed25c69` with and without the variables, two review rounds.
  Done.
