---
id: T-122
title: A picture reading keeps the lines the model listed and quoted, and says when text is still missing
status: done
roadmap: R-03
spec: SPEC-108
created: 2026-12-14
updated: 2026-12-14
---

## Goal

A picture's text no longer disappears without a trace. The lines the page model lists or quotes but leaves out of its
reading reach the note, and lines that still do not fit are said in the item's convert stage and the log ([SPEC-108](../../docs/specs/SPEC-108-a-picture-reading-keeps-the-text-the-model-quoted-and-says-when-text-is-missing.md)).

## Acceptance criteria

- [x] AC-1 · Listed and quoted lines are recovered
- [x] AC-2 · A line left out is said
- [x] AC-3 · Live: the acceptance's pictures keep their code
- [x] AC-4 · Stored readings read back unchanged

## Evidence

- AC-1, AC-2: `tests/test_spec108_picture_text.py` (27 tests); 26 of the first 30 new tests failed before the fix, the
  4 that passed are guards. Accepted by the two reviewers (Opus and Sonnet), fifth round without findings.
- AC-3: [the live scenario](../../scenarios/SPEC-108-a-picture-keeps-its-text.md), independent Verifier (Sonnet): 12 of 12
  notes (DOCX and HTML, three each, Docling route and earlier readers) hold the picture's code; `PAGE_TEXT_RECOVERED` on
  all 12; no line left out, so the loss mark was not seen live.
- AC-4: `tests/test_pdf_routes.py`, `tests/test_image_reader.py`, `tests/test_image_review.py`,
  `tests/test_visual_structure.py` pass unchanged; the module's full suite: 3,413 passed, 23 skipped.

## Work log

- 2026-12-14, Orchestrator: cause measured on the acceptance's two invented pictures (24 readings, DeepSeek V4.1
  Flash): the reading's `text` held all three lines in 9 of 24, the answer's own quotes held the lost line in 21 of
  24; the code drops every claim whose quote is not in `text` and counts nothing. A prompt that asks for every line did
  not change it in 9 more readings. Spec drafted.
- 2026-12-14, Orchestrator: the spec Verifier (Opus) found 10 points; the second reading and the marker line were dropped.
  12 more readings measured the count (`text_lines`) the draft relied on: after the quotes completed the text, the code
  was still lost in 4 of 12 and the count flagged 2 of them plus 2 complete readings. 12 readings with the printed lines
  listed (`lines`): the code reached the completed text in 12 of 12. Spec rewritten on that design and set ready (DEC-097).
  Paid spend of the measurements: 57 picture requests, about USD 0.035 (estimate). Code and AC-1, AC-2 tests in place.
- 2026-12-14, Orchestrator: five rounds of the two pre-commit reviews (Opus and Sonnet) on the whole change. Applied:
  any list of strings is accepted as `lines` and cleaned rather than refused (a bad item had made a picture unread);
  comparisons fold typographic variants and match whole words, short lines only as whole lines; two listed lines merge
  only when equal; the text comes before a claim whose quote a line repeats; quotes split at line breaks; lines past 200
  de-duplicated, at most 1,000 compared, counted only when missing; the marks are said only for an accepted reading; the
  completion is bounded by the conversion's total; a later `describe` sees the completed transcription. The fifth round
  found nothing. One more paid measurement (4 readings of an invented 40-line picture, under USD 0.01): all 40 lines
  reached the text each time, no truncation.
- 2026-12-14, Orchestrator: live check passed (independent Verifier, Sonnet); full suites pass (module 3,413; server
  889; web 299; Playwright 83). Task done.
- 2026-12-14, Orchestrator. Deviations: none from SPEC-108 as amended after the reviews (R1 accepts any list of strings; R2's merge, text-first
  and past-200 rules; D1's conversion bound). Not seen live: the loss mark (no line was left out on the stand).
- 2026-12-14, Orchestrator. Implementation: the Orchestrator (Opus) wrote the code itself, not a Sonnet Implementer.
