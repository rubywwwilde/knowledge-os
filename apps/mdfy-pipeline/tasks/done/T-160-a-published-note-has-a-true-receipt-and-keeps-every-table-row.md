---
id: T-160
title: A published note has a true receipt and keeps every table row in its chunks
status: done
roadmap: R-05
created: 2026-12-15
updated: 2026-12-16
---

# T-160 · A published note has a true receipt and keeps every table row in its chunks

## Goal

Two defects of the Docling route's receipt, found by T-154's live check and T-159's build; the product session took
both as one task after T-159, on 2026-12-15. They differ in kind:

- **The status is false.** A page or a picture whose only item is a heading (A3 or A4 alike), or a picture with no
  text, gets a published note, but its receipt ends `failed / comparison_chunks_missing` with no chunk. A note with
  no chunks because it has little text is not a failure: the receipt must say so truthfully, and search and the web
  app must take a note with 0 chunks without error.
- **The status is true, and content is lost.** On a screenshot in which the layout model finds a table, the worker's
  chunks leave out one OCR text (seen at the OCR's scale 3 as at a lower one), so the receipt ends `failed /
  comparison_chunk_coverage_invalid` while the note is published: that row cannot be found by search. The fix is to
  stop losing the row, not to soften the status; once the row is kept, the coverage check passes on its own.
  T-159's build found the same on an invented 4032 × 3024 phone photo: its chunks leave out its first text, the title
  line. It does not happen every time: on T-159's live stand the same kind of invented photo and screenshot got a
  `ready` receipt. Phone photos and screenshots are the customer's everyday input, so this cause weighs more than it
  first seemed. T-159's route test allows this receipt for the screenshot and the photo only, by this task's name.

## Acceptance criteria

- [x] Each cause has its own failing-first test with invented data.
- [x] A title-only page and a blank picture give a receipt whose status is not a failure, with 0 chunks; search and
  the web app take such a note without error.
- [x] A screenshot with a table and a phone photo keep every OCR text in the worker's chunks, and their receipts pass
  the coverage check; T-159's route test then allows no failed receipt.
- [x] Two reviewers on different models, and a live check on the door at no cost (the product session, 2026-12-16).

## Evidence

- 2026-12-16 · Architect's investigation for SPEC-121 (no spend; pinned Docling 2.99.0 worker and tokenizer, Granite
  off unless named; invented pictures of `tests/spec118_pictures.py`, PDFs of `tests/test_spec117_copy.py`; scratch
  probes `capture.py`, `cases.py`, `pdf_cases.py`, `worker_probe.py`, `ocr_vs_doc.py`, `table_loss.py`,
  `rule_check.py`, `prototype.py`, `prototype_pdf.py`, `search_cut.py`, kept outside the repository).
  - The two causes the task named are three faults. (1) Lines lost before the note: with `do_cell_matching=True` the
    table model leaves out OCR lines of its own layout cluster that fall between its predicted cells, and Docling
    drops them. Screenshots of seeds 2, 3, 4, 5: 2, 2, 8, 5 of 90 OCR lines absent from the document; seed 2's two lost
    lines lie at y 1,680–1,722 px, in a gap between predicted cells (1,619–1,679 and 1,723–1,783). Seed 5 loses 5 lines
    with no coverage failure; screenshots of seeds 4 and 5 saved as a one-page scanned PDF lose 4 and 10 lines with a
    `ready` receipt. Photos (seeds 3, 5, 6, 7) and scans (seeds 1, 2, 3) lose none. (2) The receipt's
    `comparison_chunk_coverage_invalid` on the seed-2 screenshot and the seed-3 photo is the title line, labelled
    `section_header`: `HybridChunker` carries it only as the chunks' heading, and the image route lacks the PDF route's
    supplement rule (`chunk_document`). The line is in the note and in a search unit (search's `cut_note`: screenshot 4
    units, photo 3, each with its title). Also on the 2-page TIFF and every photo seed; with Granite on, Granite's items
    replace the OCR's, which is why T-159's stand saw `ready`. (3) `project` ends 0 chunks `comparison_chunks_missing`
    even when every record is a supplement: blank photo, blank 2-frame TIFF, a heading-only picture, A4 and A3 PDFs of
    one heading line, the A3 page with a heading and a filled square, a blank A4 scan.
  - The rule of SPEC-121 part 1 (a cluster cell sharing no area with any table cell and whose text no table cell holds)
    picks exactly the lost lines on seeds 2, 3, 4, 5, 8 (17 of 17, no false pick). A prototype inserting them after the
    table before chunking left 0 lines out on those screenshots and the two scanned PDFs, with no line twice and every
    item in a chunk.
  - Readers of the receipt's status: `harness_structured.load_receipt` (accepts `ready` and the three chunk reasons
    alike); the passes route passes no chunks to `harness_validation.prepare`; search, the server, the web app and
    `GET /v1/notes` do not read it. So `ready` with `chunks: []` changes nothing for them.
- 2026-12-16 · Architect, after reading 1 of SPEC-121 (same runtime, no spend). Lost words by multiset (the OCR's
  words minus the document's): screenshots of seeds 2, 4, 5 lose 23, 96, 52 words (seed 3: 42, seed 9: 65, the
  Verifier's), and the rule picks exactly those words; the scanned-PDF screenshots of seeds 4 and 5 lose 66 and 152
  words, and a new invented page (seed 5's screenshot with three lines drawn below it, as a scanned PDF) loses 51; the
  prototype recovery leaves 0 on all three, and on the page with text below the other items keep today's order (heading,
  full-page scan, paragraph above, table, paragraph below). Probes `prototype_pdf.py` (word count added) and the
  Verifier's `v1/rule_v1.py`, outside the repository.
- 2026-12-16 · Architect, for reading 2 of SPEC-121: the invented page with text below (seed 5's screenshot with three
  invented lines under it, a one-page scanned PDF) is kept as `tests/fixtures/spec121/page-with-text-below.pdf`, SHA-256
  `72ad4094a38247cb971c8864e11933028232b1d8a82de24c58b01ab62218c006`; the Verifier's rebuild of it from a description
  found no table, so the test reads the fixture.
- 2026-12-16 · Architect, for reading 3 of SPEC-121: the PDF figures above (66, 152, 51 words) were the worker's on the
  original PDFs; AC-2's route (`prepare_office`, `PDF_PAGES_SCALED`: SPEC-117's scaled copy of these tall pages) gives,
  with today's code, 7, 7 and 4 lost lines (105, 122, 61 words), receipts `ready`, and the fixture's items are the
  full-page scan, the table and the paragraph below. Re-measured on the route (scratch `route_pdf_words.py`), matching
  the Verifier's reading 3; the spec now uses these.
- 2026-12-16 · Implementer (Sonnet) built SPEC-121; failing first: each criterion's tests fail on the code before the
  change (the Implementer's report, column "before"), and each fix round's new test fails on a copy without its fix
  (kept outside the repository). After: the SPEC-121, SPEC-117 and SPEC-118 files pass; AC-1 recovers every lost line
  of the seed 2–5 screenshots (0 words lost), AC-2 the scanned PDFs' 7, 7 and 4 lines with the other items' order and
  ids unchanged, AC-3 leaves the notes where nothing was lost byte-identical, AC-4 makes the screenshot, the photo and
  the 2-page TIFF `ready`, AC-6 gives `ready` with `chunks: []`, AC-9 counts words not recovered.
- 2026-12-16 · Search on a note with no chunk (AC-7): `tests/test_spec121_picture_consumers.py` runs search's own
  `cut_note`, index and word match in search's environment; a word the page model read from a photo the OCR read
  nothing of is found, a word not in the note is not; it also cuts the blank and the heading-only pictures' notes.
  Run here after the rebase on `main`, with `-v -rs`: its cases PASSED, none skipped (figure below).
- 2026-12-16 · Review, two reviewers (Opus and Sonnet), each given the request in the product session's words.
  Round 1: Opus 0 blocking, 2 should-fix (a PDF-order test that a mutant passed; the module AGENTS.md line wrong in
  four places), 6 nits; Sonnet 0 blocking, 3 should-fix, 3 nits. All answered (round 2 checked them). Round 2: Sonnet passes; Opus 1 blocking
  (the host's new check refused the supplement mark on a text inside a picture labelled footnote, formula or code,
  failing the picture), fixed with the worker's `in_picture` mark. Round 3: both pass, one should-fix (no test ran the
  worker's side of the mark), answered by a test on the pinned interpreter that fails without the mark; Opus accepts it
  in its round-4 note, Sonnet in its reply. Mutation checks ran only in copies outside the working tree.
- 2026-12-16 · Suites on the final change, before the rebase: the module's `uv run --locked pytest` 4152 passed,
  1 skipped (the opt-in DOCX worst case), 0 failed. After the rebase on `main` (which changed no module code): the SPEC-117, SPEC-118
  and SPEC-121 files, the image trial's and the host vocabulary's, 181 passed (the search test's 5 cases among them, none
  skipped); server vitest 1137 passed, web 381 passed, `pnpm check` exit 0.
- 2026-12-16 · Live check (AC-8, a Verifier on Sonnet) on a copy of the app with Granite off and a models file with no
  jobs, then with
  Granite on, invented files of the persona in a watched folder: PASS. Every row converted, none "Failed"; 11 receipts
  `ready`, the blank photo, the heading-only picture and the one-heading A4 PDF with `chunks: []`; four
  `DOCLING_TABLE_TEXT_RECOVERED` lines (both screenshots, the scanned screenshot PDF, the page with text below), each
  `dropped=0`; no `outcome=failed`. The seed-2 screenshot's Note panel shows the label after the table, then "Night
  shift tray 253", and the Search page finds that screenshot first for that phrase; the page with text below keeps its
  paragraph last. With Granite on, the screenshot and photo receipts are `ready` and no label stands without its
  lines. The Orchestrator re-read the store and the log and found the same counts.

## Work log

- 2026-12-15 · Orchestrator (line 5) · Opened at the product session's word, with its two causes. Stopping point: it
  starts after T-159 is committed.
- 2026-12-16 · Architect (Opus) · Investigated both causes with the pinned worker on invented files and wrote
  SPEC-121 (`draft`): part 1 recovers the lines the table model leaves out, part 2 gives the image route the PDF
  route's heading-supplement rule, part 3 makes a note with nothing to chunk `ready` with 0 chunks. The product
  session's premise that keeping the row makes the coverage check pass does not hold: the lost lines and the coverage
  failure are separate faults (Evidence). Stopping point: SPEC-121 awaits its reading by a Verifier.
- 2026-12-16 · Architect (Opus) · Revised SPEC-121 for reading 1 (2 blocking, 6 should-fix, 4 nits) and the product
  session's word: the limit named (recovered lines never go into a cell), one generated label before each table's
  recovered lines, the PDF page ordered as today with the lines after their table, a count of words still lost, AC-9;
  the reading and the changes are in the spec's Review. The task's own criteria (one reviewer) need the Orchestrator's
  correction to two reviewers and a live check. Stopping point: SPEC-121 (`draft`) awaits the Verifier's second reading.
- 2026-12-16 · Architect (Opus) · Revised SPEC-121 for reading 2 (1 blocking, 3 should-fix, 4 nits): the fixture for
  AC-2, the PDF label's page and mark, the dropped-word count limited to words in no item, AC-10 on the worker's own
  rules; recorded in the spec's Review. Stopping point: SPEC-121 (`draft`) awaits the Verifier's check of the corrected
  lines.
- 2026-12-16 · Architect (Opus) · Revised SPEC-121 for reading 3 (1 blocking, 1 nit): AC-2 and the "Measured" rows use
  the route's figures on the scaled reading copy; the recipe's date difference is named. Stopping point: SPEC-121
  (`draft`) awaits the Verifier's check of the corrected lines.
- 2026-12-16 · Implementer (Sonnet) · Built SPEC-121 parts 1 to 3 with failing-first tests, then three fix rounds
  for the reviews. Stopping point: reviewed.
- 2026-12-16 · Orchestrator (line 5) · Two reviews in three rounds, the suites, the live check and the records; the
  module AGENTS.md says what the route now does. Stopping point: done.
