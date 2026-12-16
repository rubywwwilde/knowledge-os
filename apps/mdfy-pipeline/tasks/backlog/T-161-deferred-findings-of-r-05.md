---
id: T-161
title: Deferred findings of R-05
status: backlog
roadmap: R-05
created: 2026-12-15
updated: 2026-12-16
---

# T-161 · Deferred findings of R-05

## Goal

The module's one standing backlog task for R-05 (the methodology's workflow, step 5): each nonblocking finding of
R-05's work that the product session defers is kept here with its reason and the trigger on which it returns. A finding
leaves this list when its trigger fires and it becomes a task of its own, or when the product session drops it.

## Acceptance criteria

- [ ] Every finding below has a reason and a return trigger, and each one whose trigger has fired is a task of its own
  or dropped by the product session.

## Findings

- **The OCR's 2,000 px input cap** (found by T-159's measurements, deferred by the product session on 2026-12-15).
  RapidOCR, inside the pinned Docling runtime, cuts every input to 2,000 px on its long side. Lifting that cap reads
  the smallest print of a phone photo better (6 pt print: 0.957 of its words, against 0.620 with the cap) and a dense
  screenshot almost whole, but the worker's peak memory rises from about 2.0–2.2 GB to 3.3–4.7 GB. **Reason:** that
  memory, against a gain only on print below about 7 pt. **Returns when:** the volume run's memory figures and the
  sizing of the customer's machine (an item of the product's roadmap) are known.
- **A worker crash on one picture of a multi-picture file** (found while T-159's specification was written, deferred by
  the product session on 2026-12-15). SPEC-118 reads the pictures of a file up to its limits and publishes a note
  naming the pictures not read; a worker that fails on one picture for another cause, such as a crash, still fails the
  whole file with no note. **Reason:** a crash points at a broken runtime, which should stay a visible failure rather
  than become a partial note; it is reported, not silent. **Returns when:** a crash on a single picture is seen in the
  volume run or on real files.
- **A picture file refused whole by its inspection** (found by the third reading of SPEC-118, deferred by the product
  session on 2026-12-15): a file with one unreadable page or otherwise damaged (`picture_malformed`), with more than
  2,000 pages, or whose inspection takes over 30 s or more memory than the decoder may hold (`picture_limit`) gets no
  note; SPEC-118 reads only the pictures a file's inspection admits. **Reason:** these are rare or point at a bad file,
  and they are visible: T-159 makes the app's row say the picture's own reason ("the picture file is damaged", "the
  picture is too large to decode") instead of "the converter could not read the file". **Returns when:** one is seen
  in the volume run or on real files.
- **A flaky test of the Harness broker** (found by T-159's full module suite, deferred by the product session on
  2026-12-15): `tests/test_harness_spec095_size.py::test_the_broker_forwards_1_mib_under_the_passes_bound_and_refuses_it_by_default`
  failed once in one full run (the reply's headers were read without its body, so `b'size'` was not in it) and passed
  in the other full run and 3 of 3 times alone. **Reason:** it lies outside T-159, which touches neither the broker
  nor this test, and the owner has paused new work. **Returns when:** it fails again, or when the pause lifts.
- **Tests that depend on their order around `memory_os.visual_input`** (found while T-159's tests were rerun after a
  rebase, 2026-12-15). `tests/test_pptx_pictures.py` and `tests/test_sheet_pictures.py` drop `memory_os.visual_input`
  from `sys.modules`, while `converters/docling_comparison.py` and `docling_office_trial.py` keep the copy they imported
  first; a test run after those two that patches `visual_input` then misses the copy the code reads.
  `test_docling_default.py::test_pdf_crops_that_the_rules_refused_reach_the_ledger_of_the_default_route` and
  `test_harness_amendment10_kinds.py::test_an_image_base_reaches_run_with_the_text_it_read_and_both_readings` fail
  when run after them, on the code before T-159 as after it; in the suite's own order they run first and pass. T-159's
  own file `test_spec118_limits.py` patches the module the route imports now. **Reason:** the order of the full suite
  hides it, it lies outside T-159, and the owner has paused new work. **Returns when:** the suite's order changes, a
  test runner randomises it, or the pause lifts.
- **A cause that is a whole Effect `Cause` gives the generic text** (found by T-164's review, left as is by the
  product session on 2026-12-16). When a tab can't open the Lake, `whyFailed` (`apps/web/src/lake/stopped.ts`) follows
  the error's `cause` chain to name a refused read of the saved copy or the first message. One LiveStore path stores a
  whole Effect `Cause` as `cause`, which keeps its errors under `reasons`, not `cause`; the text then names only the
  error's tag ("Can't open the Knowledge Lake in this browser (UnknownError). Reload the page to try again.") instead
  of the exact reason. It is never empty. **Reason:** the measured failure (a refused read during a fill) doesn't take
  that path, and T-164's patch to `@livestore/adapter-web` stops that failure. **Returns when:** the first report of a
  generic text where the exact reason was known, or of an "(UnknownError)" alert.
- **LiveStore's `note` below the top error is not read** (found by T-164's review, left as is by the product session
  on 2026-12-16). `whyFailed` uses LiveStore's own hint, `note`, only from the top error; an `UnknownError` deeper in
  the cause chain keeps its note unread, and the text names a message or the tag instead. **Reason:** no measured
  failure carries a note at all, and the text is never empty. **Returns when:** the first report of a generic text in
  place of the exact one where a deeper error carried a note.

## Evidence

## Work log

- 2026-12-15 · Orchestrator (line 5) · Opened at the product session's word, with the first deferred finding.
  Stopping point: none; it stays open.
- 2026-12-16 · Orchestrator (line 3) · At the product session's word, added the two paths T-164 left as is. Stopping
  point: none; it stays open.
