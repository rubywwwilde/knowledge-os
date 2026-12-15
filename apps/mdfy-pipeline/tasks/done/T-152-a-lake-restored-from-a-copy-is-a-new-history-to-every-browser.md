---
id: T-152
title: A Lake restored from a copy is a new history to every browser
status: done
created: 2026-12-15
updated: 2026-12-15
roadmap: R-05
---

# T-152 · A Lake restored from a copy is a new history to every browser

## Goal

When a Lake's data folder is restored from an earlier copy while the app is open in a browser, the open page stops
syncing and says the server's history was replaced, instead of showing objects the server no longer has; a page whose
copy is ahead of the server's history never hangs its writes in silence. Found by another line in a graph-quality task on
an invented stand (a restored stand folder; the reloaded tab kept the newer object types). Taken under the owner's
freeze as a fix (decision 397), approved by the product session on 2026-12-15.

## Acceptance criteria

- [x] Tests · The unit tests of [SPEC-116](../../docs/specs/SPEC-116-a-lake-restored-from-a-copy-is-a-new-history-to-every-browser.md)
  pass and fail on the code before the change.
- [x] Live · In a real browser on an invented stand, at no cost: with the page open, the data folder restored from an
  earlier copy and the server started again, the page says the server's history was replaced and the server's state
  (MCP `list_types`) is the restored one.

## Notice to the app's author

To the author of Knowledge OS, as a notice (nothing waits for an answer, decision 304): the Lake's sync now tells a
restored history from the original. `sync.sqlite` records which file it is (its inode); a file that is not the
one recorded is a copy, and every store in it gets a new backend ID at start, so every browser sees the "history was
replaced" case it already handles and the server's own copy is rebuilt. The sync server also answers a pull or push
whose cursor or parent is past the store's head with `BackendIdMismatchError` instead of nothing or `ServerAheadError`,
which left LiveStore waiting for a pull that never came. The browser is unchanged (`onBackendIdMismatch: "shutdown"`).

## Findings

- The "history was replaced" message says the tab's changes are kept, but an edit made in the tab after it stopped shows
  on the page and is gone after a reload (LiveStore's leader no longer writes once it stopped). Not changed here: the web
  app was outside this task. A wording change, or the later reset control below, would make it true.
- Untested branches, accepted by the reviewers: `SERVER_LAKE_NOT_CAUGHT_UP failed=not_applied`, a shutdown that completes
  with success during the boot (`StoreShutdownDuringBoot`), and the skip of an interruption-only cause in
  `SERVER_LAKE_FAILED`; each would need a deterministic interruption or a LiveStore state no test can force cheaply.
- The measurement used the fallback stand: the copy of the stage-1a stand was not available while that run was writing.
  A rerun on that copy, when its server is stopped, would confirm the rate at its size.

## Later candidate

- A "reset this browser's copy" control beside the "history was replaced" message, so a person need not clear the
  site's data by hand. Out of scope here.

## Evidence

- Tests (AC-1 to AC-4, AC-7's suite half): `SyncHistory.test.ts` (a copied file gets new backend IDs and the original
  keeps its own; a history made before the record rotates nothing; `new_store` logged once), `SyncServer.test.ts` (a
  pull and a push past the last event are refused as another history, over a real WebSocket RPC client; the backend-ID
  refusal is logged), `ServerLake.test.ts` (a copy whose last page has not gone out fails and is removed; a copy holds
  every event with the default timeout; a failed pull fails the boot at once; a copied data directory carries its copy
  over; without `lake/` the copy is rebuilt) and `packages/lake/src/BootShutdown.test.ts` (the boot race only when the
  option is on). All new tests fail on the code before the change (the implementer's scratch copy; the Opus reviewer's
  mutations killed every check but the three branches under Findings). Server suite 53 files, 1132 passed; `packages/lake`
  15 files, 143 passed; `pnpm check` clean.
- Reviews: two rounds of two reviewers (Opus, Sonnet), and a third short pass of both on the last code change. Fixed at
  their root: the boot race would also have run in the browser and turned "history was replaced" into an empty failure
  (made opt-in for the server's copy only); the AC-4.1 test never reached the last-page check; the failure reason did not
  follow the error and missed defects; a copy that did not catch up was kept; a fixed wait in a test; an interrupted boot
  logged a false failure. Both passed.
- Live, in a real browser on invented stands at no cost ([the recorded scenario](../../scenarios/SPEC-116-T-152-a-restored-lake.md)):
  AC-6 on the fallback stand (100 invented notes, 327 events): carried 33 ms, full replay 155 ms (about 2,100 events a
  second), kept 32 ms, each `SERVER_LAKE_READY` with all 327 applied, before the workspace started and before the folder
  watch, whose first pass recorded nothing new. AC-5 run 1 (restored by copying): `identity=copied`, one
  `SYNC_BACKEND_ID_NEW reason=file_copied`, `from=carried`, the open tab showed "history was replaced" before and after a
  reload, MCP `list_types` showed `Alpha` and not `Beta`, `lake/` held one directory under the new ID; run 2 (the record
  removed, standing for an older backup): `identity=recorded`, `SYNC_REFUSED reason=beyond_head at=329 head=328`, the
  same message and types. A write in the stopped tab never reached the server and did not hang. A plain restart with the
  tab open stopped nothing.

## Work log

- 2026-12-15, Orchestrator: facts gathered (the backend ID is the only check; a restored copy keeps it; a push past the
  head hangs on `ServerAheadError`); approach approved by the product session; SPEC-116 being drafted by the Architect
  (Opus).
- 2026-12-15, Architect (Opus) wrote SPEC-116; a Verifier (Opus) read it five times before `ready` (a copied file's
  replay, the progress figure, the last-page check); on the product session's word the visible "catching up" part waits
  for the measurement. Implementer (Sonnet) built it in two rounds and a one-line fix; reviewers (Opus, Sonnet) passed;
  Verifier (Sonnet) checked it live. Done.
- Deviations: the measurement used the fallback stand (see Findings); the boot race is opt-in, amended after the code
  review; the part "the server listens and says catching up" is not built (pending section of SPEC-116).
