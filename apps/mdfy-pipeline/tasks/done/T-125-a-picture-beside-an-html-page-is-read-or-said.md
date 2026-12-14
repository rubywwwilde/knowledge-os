---
id: T-125
title: A picture stored as a file beside a local HTML page is named as such and counted in the file's status
status: done
roadmap: R-03
spec: SPEC-110
created: 2026-12-14
updated: 2026-12-14
---

## Goal

A local HTML page whose `<img>` names a file beside the page is converted without that picture (by design: the reader
opens only the file it is given). The note and the log name it with the wrong words ("the embedded picture is missing"),
and the file's status does not count it. After this task the reason is exact, the status counts such pictures, and the
web app shows them (with T-126). The owner decided on 2026-12-14 not to read neighbouring files.

## Acceptance criteria

- [x] AC-1 · A relative picture is named `picture_beside`
- [x] AC-2 · It is counted once on each route
- [x] AC-3 · Stored items are kept, `again` counts
- [x] AC-4 · Live: the person sees it

## Evidence

- AC-1, AC-2, AC-3: `tests/test_spec110_picture_beside.py` (29 tests: the reasons of six sources on both routes and in
  the log, EPUB's missing member, the count on the earlier reader, the Docling route, its fallback, the profile and a
  non-default trial, a page of only such pictures, a hidden picture, a stored item kept and `again` counting); the
  Docling-route count fails without the `prepare_web` change (2 failed of 21 at that time).
- AC-4, live on this line's stand, models Go deepseek-v4.1-flash, version unconfirmed, through the OpenCode Go
  subscription for pictures and descriptions (Verifier, Sonnet; scenario `scenarios/SPEC-110-a-picture-beside-the-page.md`): page
  `8ffc20740599` with `plate.png` beside it: `PICTURE_FOUND picture=1 bytes=0`, `PICTURE_UNREAD reason=picture_beside`,
  `MODEL_JOB_NOT_RUN reason=picture_beside units=1`; no asset with the PNG's digest; the mark "(Picture 1 · the picture
  is a separate file beside the page and is not read)" with no image link; the store's convert stage
  `[{read_pages, picture_beside, 1}]` (read back by the Orchestrator); the row "Partly read" with the tooltip "Converted
  and enriched. 1 picture was not read: it is a separate file beside the page." and the same sentence under the note.

## Work log

- 2026-12-14, Orchestrator: created at the product session's word, after the acceptance of T-122 to T-124.
- 2026-12-14, Orchestrator. **Correction of the earlier claim.** The live check of T-122 reported that such a picture
  is dropped "silently, with no `PICTURE_FOUND`", and this task was opened on that claim. It is wrong: the stand's log
  has, for each of the three pages (`1d34bc8d2b73`, `3fef1a747cd9`, `5e43c7ce5560`, Docling route),
  `PICTURE_FOUND picture=1 bytes=0` then `PICTURE_UNREAD picture=1 reason=picture_missing`, and the stored note's text
  holds "[Dock plate] (Picture 1 · the embedded picture is missing)". What is wrong: the words (the picture is not
  embedded and missing, it is a separate file beside the page) and the status (`picture_missing` is one of the reasons
  `not_run.NOT_DUE` never counts, so `jobs_not_run` is empty and the row reads "Ready").
- 2026-12-14, Orchestrator: the owner answered "Not yet, say it clearly" (through the product session): no
  neighbouring file is read; the reason is named, counted in the status and shown in the web app. SPEC-110 drafted.
- 2026-12-14, Orchestrator: SPEC-110 read by a Verifier (Opus, 16 findings, 2 blocking: the Docling route counted no
  unread picture of HTML or EPUB at all); applied, set ready.
- 2026-12-14, Orchestrator: built by a Sonnet Implementer from SPEC-110 (`_html_picture`, `note_unread` shared by
  `finish` and `prepare_web`, `NOT_DUE` comment, vocabulary, the scenario's expected statuses); the Orchestrator
  (Opus) wrote the module `AGENTS.md` lines, the SPEC-064 amendment and Q-062. Reviewed by Opus and Sonnet: no
  blocking finding; tests for the Docling route's reasons, EPUB, a page of only such pictures and a hidden picture
  added by a Sonnet Implementer, and a source is stripped before the `data:` check. Remains: AC-4 live.
- 2026-12-14, Orchestrator: second review round clean after the hidden-picture test was split; live check passed
  (Sonnet Verifier). Deviations: none from SPEC-110; lazy pictures stay an open question of the specification.
