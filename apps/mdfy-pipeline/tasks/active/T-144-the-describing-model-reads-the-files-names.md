---
id: T-144
title: The describing model reads the file's names beside its text, and a summary that rests on a name says so
status: active
roadmap: R-03
spec: SPEC-113
created: 2026-12-15
updated: 2026-12-15
---

## Goal

A spreadsheet whose cells never name its subject gets a summary that names it from the path where the person keeps it,
such as `invest/qadam/dataroom-metrics.csv`, and the note says the summary rests, at least in part, on the file's name
(`summary_from: name`). The host gives the pipeline the file's names, the describing model reads them as data beside
`SOURCE`, and the check finds the summary's quote among them; every other value still needs a quote from the text
([SPEC-113](../../docs/specs/SPEC-113-the-describing-model-reads-the-files-names-beside-its-text.md), ready). The owner
chose on 2026-12-15 that the names go wherever the file's text already goes
([Q-070](../../OWNER.md#q-070--decision--closed--may-a-files-names-go-to-the-describing-model-with-its-text)). The
door's schema is version 10, after a parallel line's 9. The code in `door.py`, `door_store.py`, `door_steps.py`,
`harness_passes.py` and `PipelineProcess.ts` waits until that line releases them; the other files are built first.
AC-1's forget clause and AC-10 need the forget itself, built in T-133 and T-134 (which list them); this task stays
active until those two are ticked here with their evidence, and its own work is done when the rest of AC-1 to AC-9
pass.

## Acceptance criteria

- [ ] AC-1 · The host sends every open holder's names, and only names that pass the door's rules (its forget clause is
  checked in T-133)
- [ ] AC-2 · The door refuses a malformed `names`, and keeps a good one when its entry commits
- [ ] AC-3 · Without names, nothing changes
- [ ] AC-4 · With names, the model reads them as data, and only the sentences of part 3 change
- [ ] AC-5 · A name goes where the text goes, and only there
- [ ] AC-6 · A name quote marks the summary and supports nothing else
- [ ] AC-7 · The note readers accept the mark and refuse a false one
- [ ] AC-8 · On the stand, the data-room spreadsheet is described with its names, and its mark is right
- [ ] AC-9 · A rename spends nothing, and `again` takes the new name
- [ ] AC-10 · A forget removes the names it can (checked in T-134, once part A3 of SPEC-112 is built)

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
- 2026-12-15 · Orchestrator (line 5) · The owner answered Q-070, "Yes, with the text"; SPEC-113 was edited for it and a
  third Verifier reading (Opus) marked it `ready`, correcting 3 of its 4 findings in place (the log relay drops a whole
  line with an unknown key, so AC-8 checks it). Schema 10 recorded in SPEC-113 and SPEC-112. Task active; file list
  sent to the product session and to the parallel line holding the shared files. Stopping point: the build of the
  files not shared with that line.
