---
id: T-144
title: The describing model reads the file's names beside its text, and a summary that rests on a name says so
status: backlog
roadmap: R-03
created: 2026-12-15
updated: 2026-12-15
---

## Goal

A spreadsheet whose cells never name its subject gets a summary that names it from the path where the person keeps it,
such as `invest/qadam/dataroom-metrics.csv`, and the note says the summary rests, at least in part, on the file's name
(`summary_from: name`). The host gives the pipeline the file's names, the describing model reads them as data beside
`SOURCE`, and the check finds the summary's quote among them; every other value still needs a quote from the text
([SPEC-113](../../docs/specs/SPEC-113-the-describing-model-reads-the-files-names-beside-its-text.md)). Whether the names
may go to the model at all is the owner's
([Q-070](../../OWNER.md#q-070--decision--open--may-a-files-names-go-to-the-describing-model-with-its-text)); nothing is
built before the answer and a Verifier's `ready`.

## Acceptance criteria

- [ ] SPEC-113 is marked `ready` by a Verifier after the owner's answer. Its criteria AC-1 to AC-10 are listed here
  then, and the header gains `spec: SPEC-113` (the project's check refuses a task naming a specification not yet
  `ready`).

## Evidence

- 2026-12-15 · Recon, no spend. The prompt gives only "/work/inputs/SOURCE, a Markdown text of N characters"
  (`harness_passes.py`, `DRAFT`); the host submits the blob copy named by its digest with no name
  (`apps/server/src/PipelineClient.ts`, `requestSubmission`); the door refuses unknown keys (`door_http.py`, `_body`)
  and keeps only the blob path; search's `topic` is the header's `title` (`apps/search/src/kos_search/cut.py`,
  `_semantic_meta`) and indexes no file name. On the months stand (invented data) both spreadsheet notes have no
  `title`; the data-room one's header names neither Qadam nor the data room.

## Work log

- 2026-12-15 · Orchestrator (line 5) · Opened at the product session's request from the finding of the parallel line on
  search. Recon of the host, the door, the Harness prompts and check, and search (Sonnet recon of the host and search,
  read-only); SPEC-113 drafted; Q-070 asked. The first Verifier reading (Opus) found 4 blocking, 9 should-fix and 5
  nits: a value resting on a name has no anchors, and search, the web app's Contents and both note formats refuse such
  rows. The spec was rewritten so a name supports the summary only. The second reading (Opus) found 3 blocking, 7
  should-fix and 8 nits (the mark across passes, a forget of one of two holders, a summary quoting both the text and a
  name), all corrected in the text. The records' review (Opus and Sonnet) asked for wording fixes in this task and in
  Q-070, made. Stopping point: the owner's answer to Q-070; then a Verifier checks the corrected lines and marks the
  spec `ready`. The build also waits for the door's schema changes of the parallel lines and of SPEC-112's part A3,
  since this one takes the next schema version after them.
