---
id: T-047
title: Hand uploaded files to the pipeline
status: active
roadmap: R-05
spec: SPEC-032
created: 2026-11-24
updated: 2026-11-26
---

## Goal

A file added with the app's "Upload file" button is processed like a file of a watched folder when its kind is one the pipeline reads: it is handed over, shows the same stages, gets its note, and is picked up again after a server restart (owner, [Q-061](../../docs/archive/OWNER.md#q-061--decision--closed--process-files-uploaded-in-the-app)). Before this change, reconciliation looked only at folders and the view answered `not_watched` for uploads.

## Acceptance criteria

The criteria are those of [SPEC-032](../../docs/specs/SPEC-032-uploaded-files-are-handed-to-the-pipeline.md). The app side's acceptance from the upload button (its own task) is checked together with them. [SPEC-022](../../docs/specs/SPEC-022-connect-the-new-formats-to-the-watched-folder-directly.md) supersedes AC-2's host-side filtering rule in the published integration.

- [ ] AC-1 · An upload of a kind the pipeline reads is handed over at once and converted
- [ ] AC-2 · An upload of a kind it does not read stays `not_a_candidate` and is never submitted
- [ ] AC-3 · After a restart every upload's current version is found, and nothing is converted twice
- [ ] AC-4 · A rename in the app before take-in changes nothing
- [ ] AC-5 · A rename after take-in changes nothing
- [ ] AC-6 · Duplicates of a watched file's bytes share one item
- [ ] AC-7 · `not_watched` is never an upload's answer; an upload not yet handed over is never `dropped`; only the service's `null` makes `not_a_candidate`
- [ ] AC-8 · The name record is kept as the truth
- [ ] AC-9 · The hand-off rule stays one value for all its upload callers
- [ ] AC-10 · `recover` re-offers an upload
- [ ] AC-11 · The watched path behaves as before
- [ ] AC-12 · An upload interrupted after its record is still handed over

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the owner's answer relayed by the product and app sides. The app builds the call from its upload path, its labels and the live acceptance; this module's side is the reconciliation, the view's decision and the rule. Ordered after T-046 and T-040; the format converters' work also changes the hand-off rule.
- 2026-11-24 · Architect (Claude Opus 5.5). Drafted [SPEC-032](../../docs/specs/SPEC-032-uploaded-files-are-handed-to-the-pipeline.md) (draft, 11 criteria): an upload's kind is fixed by the name it was uploaded with, kept by the host per file ID (`upload-names.sqlite`), the object's current name only when no row exists; reconciliation and the view take uploads; `Upload.ts` makes one call, `UploadHandoff`; P1–P4 of the app's draft specification 051 answered. Next: one Verifier reading.
- 2026-11-24 · Architect (Claude Opus 5.5). Answered the Verifier's reading of SPEC-032 in its text (4 blocking, 11 non-blocking): the name record is the truth (kept, migrated, set aside, never deleted; pending rows retried); a row with no name means bytes only; `Files.record` and the hand-off are one uninterruptible step in `Upload.ts`, `UploadHandoff` read once when the route is built (new AC-12); `not_a_candidate` only on the service's `null`, otherwise `given`; what the formats session's change of the rule replaces. The name rule is [DEC-032](../../docs/decisions/DEC-032-an-uploads-kind-is-fixed-by-its-name-at-upload.md); one-line banners added to SPEC-030 and SPEC-031. Status stays draft until the Verifier confirms.
- 2026-11-24 · Orchestrator. SPEC-032 read once (4 blocking and 11 non-blocking findings answered) and set ready; its AC-1 to AC-12 replace the provisional criteria. Built right after T-040 (Q-046).
- 2026-11-24 · Orchestrator. For the Implementer: the app side carries a stand-in `apps/server/src/UploadNames.ts` holding only the Reference keyed `knowledge-os/server/UploadHandoff`; the real file must use that exact key. The app side re-applies its own rows in `ProcessingRoutes.test.ts` on top of T-040's `Layer.mock` fakes after T-040 lands.
- 2026-11-24 · Orchestrator. Started after T-040 was pushed (`34e3deb`), as the owner ordered (Q-046).
- 2026-11-24 · Implementer (Claude Sonnet 5.5). Built SPEC-032 on `34e3deb`; nothing committed. Files: new `apps/server/src/UploadNames.ts` (the `UploadHandoff` Reference keyed `knowledge-os/server/UploadHandoff`; `makeUploadNames` = the record `upload-names.sqlite`, shape 1 in `user_version`, memory first and file second, first read retried 1, 2, 4 … 60 s with the file never touched, non-record renamed aside to `.unreadable`, shape 0 migrated, newer shape memory-only, pending rows written with the next write or within 60 s, a lost file rewritten with every row; `makeUploadHandoff`; `uploadRegistrations`) and `UploadNames.test.ts`; `Pipeline.ts` (builds the record, provides `UploadHandoff`, reconciliation walks every folderless file with a version via `Queries.allFiles`, waiting for the first read only for uploads, in a second `complete:false`-first call; also publishes the view once on channel `knowledge-os.pipeline.driver.early` so a live check can read it with no worker); `PipelineQueue.ts` (`enqueue(registration, origin)`, origin `upload`; `RECONCILED` gains `uploads` and `by_current_name`, only in the trace); `PipelineViewLive.ts` (new required dep `uploads: {nameFor, hasRow, read}`; `decide` returns a `Decision`; uploads never `not_watched`; `upload_names_unread`; non-candidate upload with no job is `given` and joins the one lookup, `not_a_candidate` only on `null`; `not_offered` needs the row; `recover` for uploads); `PipelineView.test.ts` (harness gets `rows`/`read`; the AC-11 upload test replaced; new AC-7, AC-9, AC-10 blocks); `scenarios/check_uploads.mjs` (new), `check_pipeline_view.mjs` (upload expected given or held); `AGENTS.md`, `MAP.md` (still 120 lines), `docs/development.md`, `docs/deployment.md`.
  Coverage: AC-8 record rules in `UploadNames.test.ts` (reread rows, `""` for no-name row, first read failing twice with a lock, one-minute cap, set aside, migration, newer shape, one NOT_WRITTEN across 3 failing writes then CAUGHT_UP written=3, lost file rewritten) and live; AC-9 in `UploadNames.test.ts` (hand-off and walk under other rules, recorded name vs no-name row vs current name) and `PipelineView.test.ts` (view); AC-7 and AC-10 in `PipelineView.test.ts`; AC-11 by the existing suites passing plus the changed upload test and driver clause; AC-1 to AC-8 live in `check_uploads.mjs`. AC-12 is the app session's (its `Upload.ts` change and test): not written here.
  Results: `pnpm check` clean; `apps/server` vitest all green (UploadNames + PipelineView 73 tests, 3 runs under 6 busy loops); `CI=1 pnpm test:ci` 67 e2e passed; module `uv run --locked pytest -q` 1017 passed, 1 skipped. Live `check_uploads.mjs`: all 17 verdicts PASS (phases: no `uv`, with `uv`, restart, and a second data directory with the record deleted).
  Could not do / caveats: the repository `Upload.ts` does not yet call `UploadHandoff` (the app session's change), so run on the real tree the driver fails at once (uploads get no rows). The live run used a throwaway copy of `apps/server/src` with the exact `Upload.ts` change of the spec applied to the copy (driver env `KOS_UP_ENTRY=.live-src/main.ts`, copy deleted afterwards). Rerun without it once the app side has landed. The two reviewers and the browser check of AGENTS.md are not done. The "older shape" migrated is shape 0 (same table, no `user_version`): no real older shape exists. By-name checks for the formats session's change of the rule (the non-candidate lookup branch) are to be removed when it lands, as the spec says. Where work stopped: build and checks done; next is the app side's `Upload.ts`, a rerun of `check_uploads.mjs` on the real tree, then review and acceptance by a separate agent; criteria are not ticked.

- 2026-11-25 · Orchestrator (merge session). Merged with the formats' direct connection (SPEC-022) into one local branch, `dev`: the service now decides which files it reads, so an upload is offered like a placed file and the host's non-candidate branch is gone; the recorded name still decides the hint (`registrationFor` with `nameFor`). Suites green on that branch; live pass in Chrome on a new data directory: an uploaded text shows its stage in the "Processing" column and its converted note in the "Note" panel (server log: HANDOFF_ENQUEUED origin=upload, SUBMITTED, OUTCOME). Still open: both reviews, the check as the person uses it, live acceptance of the other criteria, the owner's word.
- 2026-11-26 · Orchestrator. The upload hand-off and its app-side call are published together in
  `main`. The service decides the route; reconciliation uses the recorded upload name when present.
  Live results from the integration include the deferred copy and the renamed WAV at worker start.
  The original criteria and their amendments remain the acceptance record. [Publication and
  checks](../../docs/archive/STATE.md#published-in-main).
