---
id: T-162
title: The server's memory stops growing with every Lake write
status: done
created: 2026-12-15
updated: 2026-12-16
roadmap: R-05
---

# T-162 · The server's memory stops growing with every Lake write

## Goal

The volume run (line 1, stage 1a) found that the server keeps about 32 KiB of memory for every Lake write until it
restarts: after a fill the heap was 906 MiB and RSS 2,960 MiB, against 66 MiB and 339 MiB after a restart on the same
data. A long fill must not take the server's memory with it. The work removes what holds that memory, in our code where
it can and by patches to LiveStore where only a patch can, one step at a time.

What holds it, measured on an invented stand (the server's own copy over its sync history, 10,000 writes, 2026-12-15):

| Holder | Where | Per write | Fixed by |
|---|---|---|---|
| Finalized statements kept | `@livestore/sqlite-wasm` 0.5.0, `make-sqlite-db.js` (`preparedStmts`) | about 23 KiB | a patch only (upstream livestorejs/livestore#1712) |
| Sync states queued for observers nobody runs | `@livestore/common` 0.5.0, `ClientSessionSyncProcessor.js` (`syncStateUpdateQueue`) | about 3 KiB | our code: the Lake reads the queue off (step 1) |
| Every payload the leader handed to sessions | `@livestore/common` 0.5.0, `LeaderSyncProcessor.js` (`cachedPayloads`) | about 4 KiB, and as much again outside the heap | a patch, after a short specification (upstream #1423) |

No LiveStore release (0.5.1, the snapshot of 2026-11-25, upstream `main`) fixes any of the three. The two patches change
`pnpm-workspace.yaml` and `pnpm-lock.yaml` and wait for the owner's word; the product session put them to him on
2026-12-15. Writing to the app's author is a notice only (decision 304 of the product level).

The owner's word, relayed by the product session on 2026-12-15: both patches, the one to `@livestore/common` only once
its short specification passes one Opus reading; each may add its entry to `pnpm-workspace.yaml`, and `pnpm-lock.yaml`
changes only through pnpm and only in that patch's hash lines; no other dependency change. Later the same day he added
the patch to `@livestore/wa-sqlite` on the same terms, as a commit of its own.

## Acceptance criteria

- [x] Step 1 · Test · A test fails while the Lake leaves LiveStore's sync-state queue unread and passes once it reads it.
- [x] Step 1 · Live · On an invented stand, heap growth per 1,000 writes of the server's copy is measured before and
      after step 1.
- [x] Step 2 · Patch · `@livestore/sqlite-wasm` lets a finalized statement go; the lock changes only in its hashes.
- [x] Step 2 · Live · Measured on an install from the regenerated lock, and looked at in a real browser on an invented
      stand, a tab opened late after many writes included.
- [x] Step 2b · Patch · `@livestore/wa-sqlite` frees the buffer of a statement's SQL text once it is prepared; the lock
      changes only in its hashes. A commit of its own, so either patch can be reverted alone.
- [x] Step 2b · Live · Measured on an install from the regenerated lock, and looked at in a real browser on an invented
      stand, a tab opened late after many writes included.
- [x] Step 3 · The leader's payload cache is bounded by [SPEC-119](../../docs/specs/SPEC-119-the-leader-keeps-a-window-of-payloads-and-reads-older-ones-from-its-eventlog.md), with its amendment 1, and meets its criteria AC-1 to AC-8.

## Evidence

- Investigation, 2026-12-15: the measurement script, the draft patch and the table above are in the product level's
  shared notes, `t162-server-memory-findings.md`. As now 30.3 KiB of heap per write; with the queue read 27.4; with
  the statements patch 7.0; with both 4.1; with the payload cache not kept as well 0.4.

- Step 1, 2026-12-15. `packages/lake/src/LakeStore.ts` subscribes once to the store's sync status, so LiveStore's
  sync-state queue is read off for the store's whole life; a store that stopped during its boot is not subscribed to.
  - Test: `packages/lake/src/SyncStateQueue.test.ts` holds a weak reference to an early sync state and checks it is
    collected after 20 later writes. Against the earlier `LakeStore.ts` it fails ("expected SyncState{…} to equal
    undefined"); with the change it passes (3 of 3 here, 5 of 5 and 23 of 23 in the reviewers' runs). Lake suite 16
    files, 144 passed; `pnpm check` clean.
  - Review: two reviewers (Opus, Sonnet), two rounds. Round 1 passed with findings: a finalizer that did nothing, a
    comment that left out that readers of the queue split its updates, no guard for a store that stopped while it
    booted, and the test's style. All fixed; round 2 passed both with no blocking finding.
  - Live, the server's own copy over its sync history, 10,000 invented writes, on the final code: heap per 1,000
    writes 29.57 MiB before, 26.84 MiB after (30.28 → 27.48 KiB per write); RSS per 1,000 writes 47.55 → 41.69 MiB;
    10,000 writes took 45.9 s before and 44.7 s after.
  - Live, in a real browser on an invented stand with the web app built from the change: a tab with an empty copy
    synced from the server; an object created in it reached the server's history (its event is the history's last);
    no console error. A tab whose copy belonged to a replaced history still opened and said why it stopped.

- Step 2, 2026-12-15. `patches/@livestore__sqlite-wasm@0.5.0.patch` (made with `pnpm patch`), one entry in
  `pnpm-workspace.yaml`, and four lines of `pnpm-lock.yaml`: the `patchedDependencies` hash and the `patch_hash` of the
  three `@livestore/sqlite-wasm` lines. Done in a worktree of its own, with its own `node_modules`.
  - Review: two reviewers (Opus, Sonnet), PASS. Each finalize removes its statement once, `close()` still finalizes
    every statement left open (it would fail with SQLITE_BUSY otherwise), and both adapters link the patched copy. In
    their own scripts 200,000 one-shot queries grew the heap by 96.8 MiB before and by 0.2 MiB after. Round 1's one
    remark, the repository's prefix on the patch's comments, was made and passed a second round by both.
  - Tests on the patched install: lake 16 files, 144 passed; server 53 files, 1,134 passed; web 25 files, 373 passed;
    `pnpm check` clean; `pnpm install --frozen-lockfile --offline` exits 0.
  - Live, the server's own copy over its sync history, 10,000 invented writes, on the regenerated lock with step 1:
    heap per 1,000 writes 3.98 MiB (4.08 KiB per write, against 30.3 before step 1), RSS 12.81 MiB.
  - Live, in a real browser on an invented stand: a watched folder of 1,500 invented files made 4,527 events; a tab
    open during the fill and a tab opened afterwards on a fresh copy both showed all 1,500 files, with no console error.
- Step 2b, 2026-12-15, the fourth holder, on the owner's word: `@livestore/wa-sqlite` 0.5.0 never freed the buffer of
  a statement's SQL text (`sqlite3.statements()` in `src/sqlite-api.js`, which the package runs unbuilt; the freeing
  code is commented out upstream; the second leak livestorejs/livestore#1712 describes). WASM memory never shrinks, so
  every prepare kept the SQL's length. `patches/@livestore__wa-sqlite@0.5.0.patch` (made with `pnpm patch`) frees the
  buffer in a `finally` around the prepare loop, so on the error path too; one entry in `pnpm-workspace.yaml`, whose
  comment now says this patch changes `src/`; four lines of `pnpm-lock.yaml`.
  - Review: two reviewers (Opus, Sonnet), PASS. One free on each path and no reader of the buffer after it; every
    build in `dist/` exports `_sqlite3_free`; a statement kept across 5,000 later prepares and a schema change still
    steps and returns its SQL; `close()` succeeds. Per prepare, before and after: 40 and 0 bytes for SQL of 13 bytes,
    1,040 and 0 for 1,013 bytes, 248 and 0 for a failing prepare; 200,000 one-shot queries through
    `@livestore/sqlite-wasm` with SQL of 1.5 KiB grew WASM memory by 292.8 MiB before and by 0 after. Round 1's
    remarks (the shared comment said every patch changes `dist/`; two long lines) were made and passed a second round.
  - Tests on the patched install: lake 144 passed; server 1,134 passed; web 373 passed; `pnpm check` clean.
  - Live, the server's copy over its sync history, 10,000 invented writes, with steps 1 and 2: RSS per 1,000 writes
    4.95 MiB, against 12.81 without this patch; heap unchanged, 3.98 MiB.
  - Live, in a real browser on an invented stand: the same 1,500 files made 4,527 events; the tab open during the fill
    and a tab opened afterwards both showed all 1,500 files, with no console error.

- Step 3, 2026-12-16, the leader's payload cache, by SPEC-119 (ready after reading 2; amendment 1 after the build's
  review, ready after reading 3). The `@livestore/common` patch gains a hunk in `LeaderSyncProcessor.js`: the leader
  keeps the last 1,000 events of payloads; a pull whose cursor is older reads the rest from the eventlog, only when no
  row up to the floor is missing, and is refused with its own log line when a rebase or a hole is in the way. A
  joining pull is seeded and registered in one step, and a payload is handed to every live pull without a yield, so
  a pull that joins at any moment gets each payload exactly once (an interleaving upstream 0.5.0 already had). Made
  with `pnpm patch`; the earlier two hunks are unchanged; the lock changes in the nine lines of the patch's hash.
  - Tests: 9 new in the lake package (AC-1, AC-2 in memory and on disk, AC-3, AC-7's three cases, a payload larger
    than the window, and AC-8's race). Each fails on the earlier patch. AC-8, under a scheduler budget of 3 with 1,600
    writes and over 100 pulls joining: 5 of 5 runs pass with the change, 5 of 5 fail without it, each with a
    duplicate; it does not reach the other half of that race (a gap), which the review's probe on the installed file
    shows instead: 0 of 2,970 joining queues wrong as built, 1,380 of 2,760 with a gap when that half is undone.
  - Review: two reviewers (Opus, Sonnet), two rounds. Round 1 passed with one finding, the join race above, fixed at
    its root; round 2 passed both. Left as written: one comment says "or neither" where only "both" happens.
  - Suites on the patched install: lake 19 files, 153 passed, three times; server 1,134 passed; web 373 passed;
    `pnpm check` clean.
  - Live, 10,000 invented writes, against the same install without step 3, two rounds each: heap per 1,000 writes
    0.35 MiB against 3.98; ArrayBuffers 0.00 against 0.66; RSS -0.38 and -0.71 against 4.67 to 5.80. Time 51.7 and
    53.5 s against 47.3 and 49.1 s on a quiet machine (and 62.3 s in a third, loaded round): within 10 %.
  - Live, in Chrome driven by Playwright, an invented stand of 5,000 files (15,027 events). Run A, a check build with
    a window of one payload: a tab opened during the fill under CPU throttling booted with cursor e12177 and the
    leader wrote `PULL_FROM_EVENTLOG cursor=e12177 floor=e12180 events=3`; it, the first tab and a tab opened after
    the fill each held exactly the server's 5,000 names, once each; no refusal, no console error from the Lake. Run
    B, the real build: the first tab, a late tab and a late tab in a fresh profile each held exactly the 5,000 names;
    no refusal.
- Found by the browser check, older than this task: a second tab opened while a large fill runs often fails to open
  with LiveStore's `UnknownError` ("the requested file could not be read"), reading OPFS before any pull; the same
  probe on the build without step 3 failed the same way 2 of 2 times. Opened when the fill is idle, a tab opens. Put to
  the product session for its own task.

## Notice to the app author

Written as a notice; nothing waits for an answer. LiveStore 0.5.0, the version Knowledge OS pins, keeps memory for
every Lake write in four places, and the server's memory grew by about 30 KiB a write until it restarted; now it grows
by about 0.4 KiB of heap and no RSS. This task patches two of them, in `@livestore/sqlite-wasm`
(livestorejs/livestore#1712) and `@livestore/common`'s leader (livestorejs/livestore#1423; the leader keeps a window of
payloads and serves an older cursor from its eventlog, SPEC-119), and reads off the third in our own code. A fourth, the SQL text buffers of
`@livestore/wa-sqlite` (the second leak #1712 describes), is patched too, in that package's `src/sqlite-api.js`, which
it runs unbuilt. Each patch says why beside each change; when LiveStore is upgraded, check whether each is still
needed.

## Work log

- 2026-12-15, Orchestrator: investigated at no cost; found the third holder (`cachedPayloads`); reported the options.
  The product session started step 1, the queue read off in `packages/lake/src/LakeStore.ts`, with no lock change.
- 2026-12-15, Implementer (Sonnet) built step 1 and its test; reviewers (Opus, Sonnet) passed it in two rounds;
  Orchestrator fixed the round-1 findings, measured it and looked at it in a browser. Steps 2 and 3 wait for the
  owner's word on the two patches; the task stays active.
- 2026-12-15, Orchestrator: step 2 built in its own worktree with `pnpm patch`; reviewers (Opus, Sonnet) passed it in
  two rounds; tests, measurement and the browser check done. The Architect (Opus) drafted SPEC-119 for step 3; its
  reading is under way.
- 2026-12-15, Orchestrator: step 2b (the wa-sqlite patch) built in its own worktree on the owner's word; reviewers
  (Opus, Sonnet) passed it in two rounds; tests, measurement and the browser check done.
- 2026-12-15, Orchestrator: SPEC-119 revised after reading 1 (not ready: a gap while a rebase deletes rows, and a
  browser check that could not be forced); reading 2 (Opus) set it ready. Step 3 is built next.
- 2026-12-16, Orchestrator: step 3 built (Implementer Sonnet), reviewed in two rounds (Opus, Sonnet), its race fixed
  with SPEC-119's amendment 1 read by Opus, measured, and checked in Chrome. Every criterion is met; the task is done.
