---
id: T-154
title: A large PDF page gives a note
status: done
created: 2026-12-15
updated: 2026-12-15
roadmap: R-05
---

# T-154 · A large PDF page gives a note

## Goal

A PDF whose page is larger than the Docling route's raster limit (A3, A2, US Legal, twice US Letter, a long receipt)
gets a note instead of being held with none, as [SPEC-117](../../docs/specs/SPEC-117-a-pdf-page-larger-than-the-raster-limit-is-read-at-a-reduced-size.md)
describes; a scan whose text cannot be read says so in its note. Found by the volume run's pilot on an invented scan;
the product session took it as a fix under the owner's freeze (decision 397: fixes only).

## Acceptance criteria

- [x] Spec · SPEC-117 is read once and ready.
- [x] Tests · SPEC-117's AC-1 to AC-6 as unit tests with invented PDFs; AC-1, AC-2 and AC-5 fail on the code before
  the change.
- [x] Live · On an invented stand without paid models (a cap of USD 0.10 if a model is needed), an invented A3 scan and
  a double-Letter scan each get a note with their invented text.

## Evidence

- 2026-12-15 · Facts, no spend. The hold is `pdf_raster_limit` of `pdf_geometry` (`converters/docling_office_trial.py`):
  a memory bound of Docling's renders at scales 1 to 3, 4096 px on an edge or 12 million pixels, so a page whose long
  side passes 910 pt or whose area passes about 1.18 A4 is held, and one such page holds the whole file. Under the
  product's profile no earlier reader runs after a hold, so the file ends `docling_held` with no note; the person sees
  "the converter held the file back at one of its limits or checks", and the limit's name stays in the log
  (`docling_reason=comparison_office_pdf_raster_limit`). The pilot's file was 1224 × 1584 pt.
- 2026-12-15 · Feasibility, no spend, invented pages, the module's PDFium and the pinned Docling 2.99.0: a page placed
  as a form object scaled into the limit passes `pdf_geometry` (A3 0.764, double Letter 0.552, A2 0.540); Docling's OCR
  read the invented lines of the scaled A3 and double-Letter scans; an A3 text layer reads the same before and after.
  A 227 × 2400 pt receipt shrank to 86 pt wide and its OCR read nothing (SPEC-117, open question 2).
- 2026-12-15 · Tall pages, no spend, at the product session's request (the volume run has none taller than 2.4:1).
  Invented scans, read by the guarded Docling worker (Docling 2.99.0 under `sandbox-exec`, its raster guard from
  `pdf_geometry`) before the change and after an in-place scaling as SPEC-117 part 1 describes; scored as the share of
  invented words returned and of lines returned exactly. Receipts are 80 mm (227 pt) wide with 8.5 pt monospaced text,
  scanned at 300 dpi (and at 200 dpi with blur and noise); phone screenshots are 390 pt wide with 15 pt text. Before the
  change every page over 910 pt is held `pdf_raster_limit`. After it: receipt 1:4 (908 pt, within the limit, not scaled)
  73 of 73 lines; receipt 1:6 (factor 0.668, text 5.7 pt) 111 of 111, also noisy; receipt 1:8 (0.501, 4.3 pt) 149 of
  149, also noisy; phone 1:4 (0.583) 64 of 64; phone 1:7.5 (0.311, 4.7 pt) 120 of 120; receipt 1:12 (0.334, 2.8 pt) 85 %
  of words and 135 of 225 lines (noisy: 94 %, 188 of 225); phone 1:12 (0.194, 2.9 pt) 93 %, 121 of 194; receipt 1:16
  (0.250, 2.1 pt) 51 %, 30 of 300; receipt 1:24 (0.167, 1.4 pt) nothing. So the text survives while it stays at about 4
  pt or more after scaling: a receipt or a screenshot reads whole up to about 1:8, loses some lines from about 1:12,
  half of its words (one line in ten) at 1:16 and all at 1:24. The pages are clean renders of a font; a real thermal
  receipt will fail sooner.
- 2026-12-15 · Implementation (Implementer, Sonnet, from the ready SPEC-117, after the Granite route reached `main`).
  `docling_office_trial.py`: the first pass `pdf_oversized`, `reading_factor` (from the analytic bound, three decimals,
  stepping down against `pdf_geometry` with the page size as PDFium stores it), `reading_copy` (content, annotations and
  QuadPoints scaled in place; MediaBox and CropBox from the effective box), `pdf_reading` (a PDF that `pdf_geometry`
  admits is sent as it is, so it stays byte for byte the same), `to_original_points` (each box object mapped once), the
  unread-scan label and `scans_without_text`. `docling_comparison.py`: `note_unread_crops` moved after the last
  `keep_one_reading`, the receipt's `preflight.scaled`, `PDF_PAGES_SCALED` and the hold's `copy` fact. The vocabulary
  and `PipelineProcess.ts` relay `smallest_factor`, `largest_side_pt` and `copy`. Three new test files
  (`tests/test_spec117_copy.py`, `test_spec117_mapping.py`, `test_spec117_route.py`) and the flipped A3 half of
  `test_docling_holds_a10.py`: 61 failures on the code before the change; after it, 420 passed and 12 skipped over the
  12 touched test files with the pinned runtime; the server's `PipelineVocabulary` and `PipelineProcess`
  tests 84 passed, `tsc` clean.
  Decisions the specification did not make: a page with no content objects is not transformed (PDFium refuses it; its
  boxes and annotations are), a BleedBox, TrimBox or ArtBox is set to the scaled box (PDFium cannot remove one; SPEC-117
  part 1.3 corrected to say so, a wording change to match what is built), the square 950 pt fixture scales at 0.810 (its
  area binds, not its side). A blank scan's receipt still ends `comparison_chunks_missing`, as today; that is a
  chunk-projection reason the describe step accepts (`harness_structured.CHUNK_FAILURES`), so the note exists.
- 2026-12-15 · Review (two reviewers on different models, neither wrote the change). Round 1: Opus 0 blocking, 4
  should-fix, 5 nits; Sonnet 0 blocking, 1 should-fix (the same as Opus's fourth), 4 nits. Fixed in one round by the
  Implementer with failing-first tests: a region or list member on a scaled page inside an item that starts on an
  unscaled page is mapped by its own page; the "mapped once" test made able to fail; the copy's `except` narrowed to
  PDFium's, value and OS errors, with `error_class` on `DOCLING_OFFICE_HELD` and in the receipt; a copy that saves but
  cannot be reopened is `copy=unbuilt`; the label's percent capped at 99; `largest_side_pt` rounded half up; an
  owner-password-only PDF tested; the annotation route test tightened. Pattern fills are a known limit (Findings).
  After it, 413 passed and 3 skipped over the touched test files with the pinned runtime, the server's 84 passed.
  Round 2: both approve the code; the remaining points were SPEC-117's wording (the pattern limit's cause and a measured
  way around it, AC-3's exception), fixed; round 3 (Opus, docs only): approve, nothing left.
- 2026-12-15 · Live check (Verifier, Sonnet, did not write the change) on an invented stand of this tree: a fresh data
  folder, Docling and Granite `available`, a models file with no jobs (no model call was made, USD 0), the product's
  profile on (the start logged `HARNESS_LEFTOVERS_SWEPT`, which only a start with the profile does, and each of the 13
  descriptions ended `HARNESS_NOT_PUBLISHED harness_reason=harness_generate`, never `profile_missing`); files placed
  in a watched folder registered in the web app (the full report stays with the stand). All 13 invented files ended
  `CONVERT_ROUTE_FINISHED route=docling fallback=none outcome=done`, no `UNIT_FAILED`. An A3 scan: `PDF_PAGES_SCALED`
  factor 0.764, Granite read it (`scaled=1`), the note has all five lines; a double-Letter scan: 0.743, the note has its
  price lines; a blank A3 scan: the label "No text could be read from the scan on page 1. The page was read at 76 % of
  its size.", `no_ocr` once, the line under the note "1 picture or page was not read (no text was recognised)"; a native
  A3 page and an A4 + A3 file: only the A3 page in `preflight.scaled`, its boxes in the original's points (a box at
  1086 to 1108 pt, past A4's 842); a Kazakh A3 scan: `kept_ocr=1`, the note has the OCR's text; a rotated native A4
  page: receipt ready (the Implementer's `comparison_reply_invalid` claim does not reproduce); an A4 scan: no
  `PDF_PAGES_SCALED`, no `scaled` key. No document text, name or path in the log lines of these files.
- 2026-12-15 · Full suites on the final tree: the module 3940 passed, 13 skipped, 29 deselected (with the pinned runtime,
  so the worker's tests ran); the server 1134 passed in 53 files; `pnpm check` clean (suggestions only, in files this
  change does not touch).

## Findings

- The Implementer reported that a native-text PDF with `/Rotate 90` gives `comparison_reply_invalid` even at A4, on the
  code before this change. Not reproduced, by a script or by the live check through the door (receipt ready): closed.
- Found by the live check, not caused by this change: a page whose only item is a heading (A3 or A4 alike) ends its
  receipt `failed / comparison_chunks_missing` with no chunk, though the note is published. Reported to the product
  session with this task.
- Left as nits of the review: `pdf_oversized` repeats `pdf_geometry`'s page checks (a test holds them in agreement),
  and the server has no test line for `copy=unbuilt` with an `error_class` (the key and its form are already tested).
- From the live check, as designed: for the blank scan the app's row reads "Not enriched" (no model is configured) and
  the not-read count is in the line under the note; Granite's reply for that blank page was `invalid`, and the page
  was counted `no_ocr`.
- A known limit, found in the code review: a pattern fill (hatching on a drawing) whose resources a scaled page shares
  with another page, or inherits from the page tree, is drawn wrongly on the copy, because PDFium changes the patterns
  of the page's resources with the page. The text reads; a test pins it. SPEC-117 part 1.3 records the figures and a
  measured way around it (the page's drawing as a scaled form object), left to the product session as a follow-up.

## Work log

- 2026-12-15 · Orchestrator (line 5) · Opened at the product session's request; SPEC-117 written as a draft. Code waits
  until the Granite route (the scans line's branch) is in `main`, as the product session asked. Stopping point: the
  spec's reading.
- 2026-12-15 · Orchestrator (line 5) · Reading 1 of SPEC-117 (Opus): 3 blocking, 8 should-fix, 8 nits; the spec is
  revised for all of them (in-place scaling, one mapping of every box after `keep_one_reading`, the method's criteria).
  Stopping point: reading 2.
- 2026-12-15 · Orchestrator (line 5) · The product session answered both open questions (the unread-text label on every
  unread scan; a very tall page stays a known limit) and asked for the tall-page measurement, recorded in Evidence.
  Reading 2 (Opus): 2 blocking (page boxes inherited from the page tree; the `no_ocr` count against the slot's existing
  count), 3 should-fix, 7 nits; all answered. Reading 3 (Opus): 0 blocking, 1 should-fix (where `note_unread_crops`
  counts), 3 nits; all answered, and SPEC-117 is `ready`. Stopping point: code waits until the Granite route is in
  `main`, at the product session's word.
- 2026-12-15 · Orchestrator (line 5) · Built from the ready SPEC-117 by the Implementer (Sonnet) once Granite was in
  `main`; two reviewers (Opus, Sonnet) in three rounds, every finding fixed, recorded in SPEC-117 or
  these Findings, or left as a nit; the live check (Sonnet) passed
  every case. Every criterion is ticked; done. Stopping point: commit.
