---
id: T-160
title: A published note has a true receipt and keeps every table row in its chunks
status: backlog
roadmap: R-05
created: 2026-12-15
updated: 2026-12-15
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

- [ ] Each cause has its own failing-first test with invented data.
- [ ] A title-only page and a blank picture give a receipt whose status is not a failure, with 0 chunks; search and
  the web app take such a note without error.
- [ ] A screenshot with a table and a phone photo keep every OCR text in the worker's chunks, and their receipts pass
  the coverage check; T-159's route test then allows no failed receipt.
- [ ] One reviewer; a look on the door at no cost.

## Evidence

## Work log

- 2026-12-15 · Orchestrator (line 5) · Opened at the product session's word, with its two causes. Stopping point: it
  starts after T-159 is committed.
