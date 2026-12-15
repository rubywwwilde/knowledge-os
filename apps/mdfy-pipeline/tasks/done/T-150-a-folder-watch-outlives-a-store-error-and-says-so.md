---
id: T-150
title: A folder watch outlives a store error and says so
status: done
created: 2026-12-15
updated: 2026-12-15
roadmap: R-05
---

# T-150 · A folder watch outlives a store error and says so

## Goal

A folder watch keeps watching, and says why its passes fail, when the Lake store stops; a watch that ends is logged and
can be started again by adding its folder. Found by the free trial for the volume run on an invented stand; the
product session called it a root defect of honest statuses, taken under the owner's freeze (decision 397: fixes only).

## Acceptance criteria

- [x] Tests · The unit tests of the [SPEC-100 amendment of 2026-12-15](../../docs/specs/SPEC-100-the-lake-keeps-its-memory-flat-as-one-object-gathers-links.md)
  pass; (a), (c) and (d) fail on the code before the change, and (b) is a guard.
- [x] Live · Live on the invented stand with no models: the watch survives a stopped store, logs a failed pass each
  minute, and after a restart every file dropped meanwhile is handed over.

## Findings

- An upload answered 500 while the store is stopped leaves an orphan blob (no file names it). Not fixed here.
- While a store is stopped the pipeline still reads `ready` beside rows `unavailable` / `unexpected`: part of the
  deferred work on the server's exit on a stopped store (the owner's decision of 2026-12-11). Not fixed here.

- The watch's sentences ("Folder watch made no pass …") are lines of the Effect logger on standard output, while the
  trace lines go to standard error; a stand that keeps only standard error (the `lake-stop` stand's `server.log`) loses
  them. Not changed here: which stream the server's words belong to is a question for the logging rules.

- Fixed here (part 4 of the amendment, on the product session's word of 2026-12-15): a version can miss its hand-off when `Lake.commit` applies a commit and then its 10 s wait for the disk ends as a
  defect while the store keeps running: the pass dies before the hand-off, and the retry pass finds the version in the
  Lake and plans no change, so the version waits for the next worker-start reconciliation. The code before this task
  lost the version and the watch too; the amendment does not change the pass. What the person sees: within about 60 s the row reads "Not handed over"
  (`dropped / not_offered`, the tooltip says the server tries again when the pipeline next starts), asked again every
  10 s; nothing earlier offers it again, since `PipelineView.recover` has no route or tool. The first successful pass after a pass that died with a defect now asks for a partial reconciliation of its folder
  (Opus review of 2026-12-15).

- Each cycle of a pass that died and a pass that succeeded forks a new offer of the folder, even while an earlier one
  still waits on a stalled lookup: bounded (one per retry interval, all ended at a stop or a new worker), and the
  reconciliation never reports a version twice, so they only repeat lookups. Keeping one offer per folder is left as is
  (Opus review, round 3).

## Evidence

- Tests: `apps/server/src/FolderWatches.test.ts` ("A folder watch that fails": (a) a pass dying of a store error, the
  stopped-store and general reasons, the retry recording the file; (b) a stop is no failure; an inner interruption is a
  failed pass and the watch records a later file; (c) a watch ending on its own is logged `FOLDER_WATCH_ENDED`, recorded
  `ended`, restarted by `add`, removed by `stop`; a free-text error name gives class `unknown`; (d) one offer of the
  folder after the first pass that succeeds after a defect, none after a typed failure, and an offer that never ends
  delays no pass) and `apps/server/src/PipelineReoffer.test.ts` (the real folder offer: only that folder's current
  versions; a failed offer writes `FOLDER_REOFFER_FAILED` with no path or text). (a), (c) and (d) fail on the code
  before the change (implementer's run on the earlier files; reviewers' mutants for each later fix). Server suite: 50
  files, 1088 passed; `pnpm check` clean.
- Reviews: three rounds of two reviewers (Opus, Sonnet). Fixed at their root: test (b) could never fail (the watch's
  sentence goes to standard output), the privacy assertions saw standard error only, a free-text error name reached the
  problem; an inner interruption killed the watch silently; the watch waited on the folder's offer; a failed offer left
  no trace; the real offer and the typed-failure case were untested. Both passed round 3.
- Live, on the invented stand with no models, twice ([the recorded scenario](../../scenarios/SPEC-100-T-150-folder-watch-outlives-a-stopped-store.md)):
  after `chmod a-w` on one workspace's store folder the watch logged `LAKE_STORE_ERROR` (`via` `watch`, SQLite code 14)
  and its sentence with the stopped-store reason, then one sentence a minute (gaps 69 s, then 62 s) for six minutes;
  no `FOLDER_WATCH_ENDED`, no `FOLDER_REOFFER_FAILED`; the other workspace kept working; after restoring the folder and
  a restart every file dropped meanwhile was handed over (4 `HANDOFF_ENQUEUED`) and the counts matched the disk. No
  model call in either run. Part 4 (a commit that lands, then a pass that dies before its hand-off, store running)
  could not be produced on the stand without editing code: the hand-off is an in-memory step right after the commit;
  the unit tests cover it.

## Work log

- 2026-12-15, Orchestrator (line 3): opened from the Lake-stop trial (`chmod a-w`, three files dropped, the watch
  silent until a restart); amendment of SPEC-100 written.
- 2026-12-15, Verifier (Opus): amendment read twice; NOT READY (5 blocking), then READY; its last notes applied.
- 2026-12-15, Implementer (Sonnet) built it in three rounds, part 4 added on the product session's word; reviewers
  (Opus, Sonnet) passed round 3; Verifier (Sonnet) checked it live twice on the `lake-stop` stand. Done.
- Deviations: part 4 not shown live (see Evidence); the amendment gained, after the reviews, the inner interruption as
  a failed pass, the offer forked beside the watch and its failure trace.
