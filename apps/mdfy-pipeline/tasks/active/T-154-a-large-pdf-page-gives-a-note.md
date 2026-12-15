---
id: T-154
title: A large PDF page gives a note
status: active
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
- [ ] Tests · SPEC-117's AC-1 to AC-6 as unit tests with invented PDFs; AC-1, AC-2 and AC-5 fail on the code before
  the change.
- [ ] Live · On an invented stand without paid models (a cap of USD 0.10 if a model is needed), an invented A3 scan and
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
