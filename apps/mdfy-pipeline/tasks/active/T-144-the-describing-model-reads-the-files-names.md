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
([Q-070](../../docs/archive/OWNER.md#q-070--decision--closed--may-a-files-names-go-to-the-describing-model-with-its-text)). The
door's schema is version 10, after a parallel line's 9. Parts 1 to 5 are built on top of that line's change,
which is on `main`.
AC-1's forget clause and AC-10 need the forget itself, built in T-133 and T-134 (which list them); this task stays
active until those two are ticked here with their evidence, and its own work is done when the rest of AC-1 to AC-9
pass.

## Acceptance criteria

- [ ] AC-1 · The host sends every open holder's names, and only names that pass the door's rules (its forget clause is
  checked in T-133)
- [x] AC-2 · The door refuses a malformed `names`, and keeps a good one when its entry commits
- [x] AC-3 · Without names, nothing changes
- [x] AC-4 · With names, the model reads them as data, and only the sentences of part 3 change
- [x] AC-5 · A name goes where the text goes, and only there
- [x] AC-6 · A name quote marks the summary and supports nothing else
- [x] AC-7 · The note readers accept the mark and refuse a false one
- [x] AC-8 · On the stand, the data-room spreadsheet is described with its names, and its mark is right
- [x] AC-9 · A rename spends nothing, and `again` takes the new name
- [ ] AC-10 · A forget removes the names it can (checked in T-134, once part A3 of SPEC-112 is built)

## Evidence

- 2026-12-15 · Recon, no spend. The prompt gives only "/work/inputs/SOURCE, a Markdown text of N characters"
  (`harness_passes.py`, `DRAFT`); the host submits the blob copy named by its digest with no name
  (`apps/server/src/PipelineClient.ts`, `requestSubmission`); the door refuses unknown keys (`door_http.py`, `_body`)
  and keeps only the blob path; search's `topic` is the header's `title` (`apps/search/src/kos_search/cut.py`,
  `_semantic_meta`) and indexes no file name. On the months stand (invented data) both spreadsheet notes have no
  `title`; the data-room one's header names neither Qadam nor the data room.

- 2026-12-15 · Tests, no spend. `tests/test_t144_door.py`, `test_t144_passes.py`, `test_t144_names_check.py` and
  `test_t144_summary_from.py` (AC-1's host-side rules through the shared `tests/fixtures/name_rules.json`, AC-2 to
  AC-7, AC-9's door half), `apps/server/src/FileNames.test.ts`, `PipelineQueueNames.test.ts`,
  `PipelineProcessNames.test.ts` and the names block of `PipelineClient.test.ts` (AC-1 apart from its forget clause).
  Without names both prompts' SHA-256 equal `main`'s in 16 variants (AC-3). Full suites: `pnpm check`, the server's,
  the lake's and the web app's vitest, the web app's Playwright (94) and the graph's pytest (2,171) pass; the pipeline's
  pytest had 3,632 passed and 2 failed, the format-1 golden's log lines and the host's vocabulary lacking the new keys
  and reason, and search's had 798 passed and 3 failed, its graph tests expecting the graph store's schema 7 (it is 8
  since the parallel line's graph change); after those fixes the failing files pass when run again (AC-7).
- 2026-12-15 · Verifier (Sonnet), on this line's invented stand with its own models file, USD 0.023 in all. The store
  migrated 8 to 10. The data-room spreadsheet's first description, with a refused key, sent `names:1` and committed
  `names=1`; a rename in its folder started nothing and left the note's bytes (AC-9); "Enrich again" in the Note panel
  opened a describe-only epoch whose `RESTART_COMMITTED` and `HARNESS_PASS_CHECKED` lines carry their new keys, the
  door's list and the pass's `NAMES` hold the new name (AC-9), and the observation's `LIMIT_STARTED` came after the new
  epoch's describe step started, never at the reused conversion (SPEC-021's amendment). Every changed pass
  checked `summary_from: text` and no note carries the key, as the summaries quote only the text; MCP `read_note`
  agrees. The file named with a steering sentence was described as the table it is, `doc_type: document` (AC-8). No log
  line holds a word of the three names. Recorded for open question 4: the data-room summary names neither Qadam nor the
  data room; the model received the names and quoted none.
- 2026-12-15 · Reviews, as blocking/should-fix/nit counts by reviewer (O Opus, S Sonnet), summarised from the reports.
  - SPEC-113 records. Readings before the build (Opus): 4/9/5, then 3/7/8, corrected; a third marked it `ready`.
    Records: round 1 O 0/4/4, S 0/4/4; round 2 O 0/0/4, S 0/0/5. After the owner's answer (schema order 9, 10, 11), four
    rounds: O 0/3/4, 0/2/2, 0/0/2, 0/0/2 and S 0/3/4, 0/1/4, 0/1/2, 0/0/0. Settled: an edit of a committed decision
    reverted; this task stays active until T-133 and T-134 tick AC-1's forget clause and AC-10; the resubmission after a
    forget placed in T-133.
  - T-144 code. Round 1: O 0/4/8, S 0/4/9. Should-fix: a name kept decomposed (NFD) never matched a composed quote (both
    are now compared after NFC); AGENTS.md said schema 9 and `names_left_out`; no AC-5 tests for the `customer` layer or
    a recording; the door's and the host's name rules had no shared fixture (now `tests/fixtures/name_rules.json`);
    stale records. Round 2: O 0/1/6, S 0/0/3: the host's `NAMES_UNAVAILABLE` fallback was unrecorded, now in SPEC-113
    and SPEC-022. Records and fixtures round (S): 0/2/4, both should-fix (a work-log tense, a test count mixing runs
    before and after two fixes) settled before the commit.
  - Repeat's limit fix (SPEC-021). Round 1: O 0/1/3, S 0/0/3 (a describe-only repeat started its limit at the reused
    convert unit; a dropped repeat waited forever). Round 2: O 0/1/4 (the SPEC-021 note written), S 0/0/3. Round 3: O
    0/2/4, S 0/0/4 (a recovery cannot know a restart is queued: it now retries or ends `restart_unresolved`; the note
    overclaimed, rewritten).
  - Queue fix of reported epochs. Round 1: O 1/2/2, S 0/2/2 against the first design (clearing `digest:?`), replaced by
    a failure that carries the epoch it judged. Round 2: O 1/2/3, S 0/1/3 (blocking: an `again` whose reply was lost was
    no longer owed, so `handled` counts from admission again; a resend's refusal carried the baseline epoch). Round 3: O
    0/0/6, S 0/0/4. Its baseline follow-up (a dropped restart recorded its baseline epoch as reported): O 0/1/3, S
    0/1/1, the one should-fix a stale comment, fixed.
  - Live checks: SPEC-113 AC-8 and AC-9 passed (USD 0.023) with the repeat's limit; the queue fix passed at USD 0, its
    no-epoch case rests on tests. Recorded in [the names
    scenario](../../scenarios/SPEC-113-T-144-names-beside-the-text.md) and [the repeat's
    scenario](../../scenarios/SPEC-021-a-repeat-and-the-reports-it-owes.md).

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
- 2026-12-15 · Orchestrator · Slice 1 built (host names, the door's check of `names`, the note's `summary_from`),
  uncommitted until slice 2. A parallel line's review found that the observation limit of a repeat started before
  its epoch opened; fixed here in `PipelineClient.ts` and `PipelineResult.ts` (SPEC-021's amendment of 2026-12-15),
  reviewed in three rounds, its live check joined to this task's, since the app gains its repeat control with that
  line's change. On the invented stand of this line, under about 1,800 invented text files placed at once, one
  watched file's observation ended `transport_failed` (retryable) at 2026-12-15T17:33:53Z, operation
  `f9026b06-bafa-48cf-a4e7-5020566684c0`; handed to the volume run. Stopping point: slice 2 waits for the parallel
  line's change to reach `main`.
- 2026-12-15 · Orchestrator · Rebased onto the parallel line's change on `main`; slice 2 built (the door's store,
  schema 10 and its migration, joins, the describe unit's hand-off, the egress decision, the input archive, the
  prompts, the summary's check and mark, the relay's keys, the docs and the dated notes at the top of SPEC-002, 022,
  064, 081, 095, 097 and 099). Reviewed by Opus and Sonnet: nothing blocking; their should-fix items are being fixed.
  Stopping point: the fix round, then the full suites and the live check (AC-8, AC-9 and the repeat's limit).
- 2026-12-15 · Orchestrator · Review fixes (names in decomposed Unicode, the shared names fixture, a host that cannot
  compute the names, AC-5's tests), a second review by Opus and Sonnet with nothing blocking, the live check passed,
  the full suites ran and their five failing tests are fixed. Committed with the repeat's limit fix as its own defect
  fix. Stopping point: AC-1's forget clause and AC-10 wait for T-133 and T-134; open question 4 (the summary does not
  use the names) goes to the owner.
- 2026-12-15 · Orchestrator · Open question 4 of SPEC-113 is not put to the owner yet: the product session ruled on
  2026-12-15 (recorded here) to measure first. The first stage of the volume run, which describes 100 files with their
  names, counts the summaries marked `summary_from: name` and their kinds; the question goes to the owner only if that
  count shows a real gap. This replaces the earlier entry's "goes to the owner".
