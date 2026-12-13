---
id: T-114
title: Local OCR reads Cyrillic scans, and a scanned page the page model read keeps one reading
status: done
roadmap: R-03
created: 2026-12-13
updated: 2026-12-13
---

## Goal

A Russian or Kazakh scan converted on the Docling route gives readable text without any cloud model, and a scanned
page the page model read holds one reading in its note, without the tail of digits and punctuation the local OCR left
there before ([DEC-086](../../docs/decisions/DEC-086-local-ocr-reads-cyrillic-and-a-scanned-page-keeps-one-reading.md),
[SPEC-090 amendment 2](../../docs/specs/SPEC-090-docling-is-the-default-route-for-qualified-formats.md)).

## Acceptance criteria

- [x] Reproduced on an invented Cyrillic scan (persona Dauren Alzhanov), never on the owner's data.
- [x] A measured list of options for the owner, with cost and effect on the local layer.
- [x] The owner's choice recorded before any build (DEC-086).
- [x] A2-1 · The models
- [x] A2-2 · A Russian scan without a page model
- [x] A2-3 · The same scan with a page model
- [x] A2-4 · Unit tests of B
- [x] A2-5 · English is not worse
- [x] A2-6 · The install

## Evidence

### Reproduction (2026-12-13, Orchestrator)

The worker `docling_structured_child.py pdf` run with the route's environment (outside the sandbox, for the
measurement only) on an invented one-page Russian scan: PIL text in Arial at 200 dpi, rotated 0.6°, speckle noise and
blur, saved as an image-only PDF. Docling's OCR regions came out as `': 14 202.  ,.'`, `': . .'`, `'85 000. : — 12, —0.'`
and so on: 10 regions, no Cyrillic letter. The clean-install rehearsal's note of its invented scan shows the same tail
after the page model's reading, and its `eligible_runs` show the Harness already masks it.

### Measurements (2026-12-13, Orchestrator)

Character error rate (CER) over the joined OCR regions against the printed text; "words" counts the distinct words
of the printed text found in the OCR text. Invented scans: Russian (ru), Kazakh (kk), English (en), Russian with Latin
names and numbers (mix), and the Russian page turned 180° (ru upside down).

| scan | variant | CER % | Cyrillic letters | words |
|---|---|---|---|---|
| ru | pinned (`PP-OCRv6_rec_small`, classifier on) | 88.0 | 0/446 | 7/74 |
| ru | `cyrillic_PP-OCRv5_rec_mobile`, classifier on | 10.5 | 403/446 | 70/74 |
| ru | `cyrillic_PP-OCRv5_rec_mobile`, classifier off | 0.2 | 446/446 | 74/74 |
| ru | `eslav_PP-OCRv5_rec_mobile`, classifier on | 10.0 | 403/446 | 70/74 |
| kk | pinned | 85.8 | 0/294 | 3/50 |
| kk | cyrillic, classifier on or off | 0.5 | 294/294 | 48/50 |
| kk | eslav | 7.6 | 292/294 | 29/50 |
| en | pinned | 1.9 | – | 53/58 |
| en | cyrillic, classifier on or off | 0.5 | – | 58/58 |
| mix | pinned | 78.3 | 0/123 | 5/40 |
| mix | cyrillic | 7.0 | 140/123 | 34/40 |
| mix | eslav | 14.3 | 153/123 | 29/40 |
| ru upside down | cyrillic, classifier on | 74.8 | 185/446 | 40/74 |
| ru upside down | cyrillic, classifier off | 100 (no text) | 0/446 | 0/74 |

- With the classifier on, one ordinary line ("Ответственный: …") was turned 180° and lost; RapidOCR alone, outside
  Docling, gives the same, and reads it at score 0.99 with the classifier off.
- Every variant took about 5 s for a one-page worker run, start-up included.
- On the mixed page, Latin words partly come out with Cyrillic look-alike letters (`ехатрle.org`, `МАRC21`).
- The recognizers were downloaded on the owner's word of 2026-12-13 from the source the pinned `rapidocr` 3.10.0 names
  (`modelscope.cn`, RapidAI/RapidOCR v3.10.0); both digests equal its `default_models.yaml`:
  `cyrillic_PP-OCRv5_rec_mobile.onnx` 8,074,092 bytes `90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711`,
  `eslav_PP-OCRv5_rec_mobile.onnx` 7,911,802 bytes `08705d6721849b1347d26187f15a5e362c431963a2a62bfff4feac578c489aab`.
  Licence: Apache-2.0 (PaddleOCR models, distributed by RapidOCR).

### The owner's choice

2026-12-13, a structured question with three options (Cyrillic and one reading; Cyrillic only; only remove the tail).
The owner chose "Cyrillic + one reading (recommended)" (translated). Recorded as DEC-086 before any code.

### The build and its checks (2026-12-13)

Code state checked: the change on top of `d2dc49e`, before its commit (the files of the work log below).

- **A2-1** (Orchestrator, then reviewers): `test_the_worker_names_the_cyrillic_recognizer_and_turns_the_orientation_classifier_off`
  and, in the pinned Docling interpreter, `test_the_options_the_worker_builds_carry_the_cyrillic_recognizer_and_no_classifier`:
  `use_cls` false, recognizer `cyrillic_PP-OCRv5_rec_mobile.onnx`. The worker's receipt names the recognizer's digest
  `90f761b4…`. The image route's pin `LAYOUT_OCR` is `8e8d0528…`, recomputed independently by both reviewers.
- **A2-2** (live check by a separate Verifier, Sonnet): `memory-os serve` on a new instance with the Docling route
  and no models file. Russian scan: `CONVERT_ROUTE_SELECTED route=docling reason=qualified`,
  `DOCLING_SCAN_OCR_DROPPED pages=0 items=0 unread=1`, `CONVERT_ROUTE_FINISHED route=docling fallback=none outcome=done`;
  72 of 75 distinct printed words in the body (96 %), no OCR paragraph without a letter. Kazakh 48/50 (96 %), English
  58/58. The body begins `# Протокол собрания читателей сельской библиотеки … Дата: 14 марта 2026 года. Место: село
  Акжар, библиотека.` The same Russian scan on the earlier code (`03f3510`): 7/75 words, 9 of 11 OCR paragraphs without
  a letter (`: 14 202.  ,.`, `85 000. : — 12, —0.`).
- **A2-3** (the same Verifier): with a `read_pages` job (DeepSeek V4.1 Flash through OpenRouter, synthetic layer, only
  this scan listed): `DOCLING_SCAN_OCR_DROPPED pages=1 items=12 unread=0`, `CONVERT_ROUTE_FINISHED route=docling
  fallback=none outcome=done`; the receipt's items `[full-page-scan:1]`, status `ready`, one chunk,
  `projected_proposals` `[["full-page-scan:1"]]`; the body is the scan's link and the page model's reading only, 74/75
  words. Describe ended `skipped / model_not_configured` (no Harness profile on the stand). The Orchestrator re-read the
  log lines and the receipt.
- **A2-4**: unit tests of `keep_one_reading` (a read scan, scans not read, a figure inside a read scan, two scans with
  one read, other kinds) and worker tests with a stubbed page job (a one-page Russian scan; a three-page PDF with a read
  scan between native pages keeps valid chunks): 11 passed with the worker, 7 passed and 4 skipped without it.
- **A2-5** (the Verifier): English scan, no page job: 53/58 words on the earlier code, 58/58 on the new.
- **A2-6** (Orchestrator): the guide's new step 3 run in the existing runtime fetched the file through RapidOCR's own
  downloader; its digest equals the table.
- The existing Docling test files with the real worker: 210 passed, 0 skipped. The module's full suite with the worker:
  3365 passed, 1 skipped, 29 deselected (13 min 46 s).
- **Reading and reviews.** The amendment was read once by a Verifier (Opus): 2 blocking findings, answered in the text.
  Two reviewers of the change, Opus and Sonnet: no blocking finding; their non-blocking points (the install note on
  pictures, the A2-1 test reading only constants, missing unit cases) were fixed in tests and the guide, and that
  delta was reviewed again (Sonnet): no blocking finding.

## Work log

- 2026-12-13 · Orchestrator (Opus): reproduced, measured, asked the owner (download of the two recognizers allowed,
  then the choice), wrote DEC-086 and SPEC-090 amendment 2. Next: one reading of the amendment by a Verifier, then the
  build. A build copy at `d2dc49e`, nothing committed.

- 2026-12-13 · Orchestrator (Opus): the amendment read once (Verifier, Opus) and corrected; built; reviews by Opus and
  Sonnet, the delta of their fixes reviewed again by Sonnet; live check by a separate Verifier (Sonnet), its key log
  lines and receipt re-read by the Orchestrator; full suite green. Every criterion is accepted with evidence; the task
  moves to done. Committed on top of `d2dc49e` in a build copy under the owner's standing rule
  that an accepted change is committed locally; not pushed. Spending: one page read on DeepSeek V4.1 Flash, under USD 0.01.
  Deviations: none. Left as known limits (DEC-086): an upside-down scan gives no local text; Latin words inside
  Cyrillic lines can carry look-alike letters; a photographed page on the image route keeps both readings; a page
  model answer such as "no readable text" still counts as read and replaces the OCR text.
