---
id: T-126
title: The web app says when a picture's text was left out and when the model key was refused
status: done
roadmap: R-04
spec: SPEC-111
created: 2026-12-14
updated: 2026-12-14
---

## Goal

The web app's Processing column shows "Ready" for a note whose picture text was left out (`text_incomplete` in the
convert stage's `jobs_not_run`), and "Not enriched" for a refused key, with the cause only in a tooltip. After this task
both are visible words of the row.

## Acceptance criteria

- [x] AC-1 · The server keeps the field and never refuses a row for it
- [x] AC-2 · The state and MCP carry it only when the version is ready
- [x] AC-3 · The words
- [x] AC-4 · Live: the person sees it

## Evidence

- AC-1: `apps/server/src/PipelineView.test.ts` (the view's `jobsNotRun`, 16 of 20 and of 5,000, malformed entries
  dropped; fails without W1) and `PipelineClient.test.ts` (the hand-off's lookup, retained refusal and batch rows with
  a string, malformed entries and 5,000 entries end as without the field).
- AC-2: `ProcessingState.test.ts` (lines 15 to 19 with and without the list), `McpPipeline.test.ts` (`processing`
  carries `notRead`; `read_note` and `GET /notes` do not).
- AC-3: `apps/web/src/processingWords.test.ts` (every row of AC-3's list, verbatim; a count that is not a positive whole
  number is dropped) and `noteSource.test.ts` (the panel's line); the earlier tests unchanged.
- AC-4, live on this line's stand, models Go deepseek-v4.1-flash, version unconfirmed, through the OpenCode Go
  subscription for pictures and descriptions (Verifier, Sonnet; scenario `scenarios/SPEC-111-the-row-says-what-was-not-read.md`):
  - (b) the page with its picture beside it reads "Partly read" with its sentence (T-125's evidence).
  - (c) after the wrong key, `7741aa72319c`: `HARNESS_MODEL_REFUSED reason=key_refused status=401`, stored
    `failed / model_key_refused`, the row "Key refused" (tone `warn`) with the tooltip of W3 verbatim, the same line
    under the note.
  - Every other row kept its label; a page whose embedded picture the page model read (`7f69853c8610`) reads "Ready"
    with "Converted and enriched." alone, no line under the note, nothing stored as not run.
  - (a) text left out: not reached on real input in the three tries AC-4 allows (`PAGE_TEXT_INCOMPLETE` 0 times; the
    model wrote the line into its text each time). Checked on a stored value set by hand on `3be134f04424` and reset
    after: the row "Partly read", the tooltip "Converted and enriched. Part of the text of 1 picture or page reading
    could not be kept.", the same line under the note.

## Work log

- 2026-12-14, Orchestrator: created at the product session's word, after the acceptance of T-122 to T-124.
- 2026-12-14, Orchestrator (Opus, as Architect): the service already sends `jobs_not_run`; the server's `Snapshot`
  drops it, so the row never sees it. SPEC-111 drafted.
- 2026-12-14, Orchestrator: SPEC-111 read by a Verifier (Opus, 14 findings, 3 blocking: a strict bound would refuse
  valid rows across the hand-off, the Note panel has no line for `ready`, the live trigger); applied, set ready. It
  also carries T-125's web part (`picture_beside` reads "Partly read").
- 2026-12-14, Orchestrator: built by a Sonnet Implementer from SPEC-111 (server view, state, MCP, words, Note panel,
  e2e label lists, `docs/mcp-schema.md`); the Orchestrator (Opus) wrote the SPEC-050 and SPEC-064 amendments and the
  install guide's row. Reviewed by Opus and Sonnet: no blocking finding; the hand-off decode tests, a test that
  `GET /notes` and `read_note` carry no `notRead`, and the web's drop of a non-whole count were added by a Sonnet
  Implementer. Deviations: the Note panel's line moved from `notePanel.tsx` into `noteSource.noteRemark` to be
  testable. Remains: AC-4 live.
- 2026-12-14, Orchestrator: second review round clean; live check (Sonnet Verifier). Deviations: AC-4 (a) was shown on
  a stored `text_incomplete` set by hand, after three real tries in which the model kept the line in its text; the
  service's emission of `text_incomplete` is covered by SPEC-108's tests, not by this live check.
