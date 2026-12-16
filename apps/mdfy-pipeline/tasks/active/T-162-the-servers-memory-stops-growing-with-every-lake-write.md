---
id: T-162
title: The server's memory stops growing with every Lake write
status: active
created: 2026-12-15
updated: 2026-12-15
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

## Acceptance criteria

- [x] Step 1 · Test · A test fails while the Lake leaves LiveStore's sync-state queue unread and passes once it reads it.
- [x] Step 1 · Live · On an invented stand, heap growth per 1,000 writes of the server's copy is measured before and
      after step 1.
- [x] Step 2 · Patch · `@livestore/sqlite-wasm` lets a finalized statement go; the lock changes only in its hashes.
- [x] Step 2 · Live · Measured on an install from the regenerated lock, and looked at in a real browser on an invented
      stand, a tab opened late after many writes included.
- [ ] Step 3 · The leader's payload cache is bounded by [SPEC-119](../../docs/specs/SPEC-119-the-leader-keeps-a-window-of-payloads-and-reads-older-ones-from-its-eventlog.md), once it is ready, with its own criteria.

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
- A fourth holder, outside the owner's word: `@livestore/wa-sqlite` 0.5.0 never frees the buffer of a statement's SQL
  text (`sqlite3.statements()`, the freeing code is commented out; the second leak livestorejs/livestore#1712
  describes). About the SQL's length plus 48 bytes per statement, in the WASM memory, which never shrinks: about
  3.6 KiB of RSS per write. Put to the product session for a decision.

## Notice to the app author

Written as a notice; nothing waits for an answer. LiveStore 0.5.0, the version Knowledge OS pins, keeps memory for
every Lake write in three places, and the server's memory grew by about 30 KiB a write until it restarted. This task
patches two of them, in `@livestore/sqlite-wasm` (livestorejs/livestore#1712) and `@livestore/common`'s leader
(livestorejs/livestore#1423), and reads off the third in our own code. The patches change `dist/` and say why beside
each change; when LiveStore is upgraded, check whether each is still needed. A fourth, the SQL buffers of
`@livestore/wa-sqlite`, is described above and is not patched.

## Work log

- 2026-12-15, Orchestrator: investigated at no cost; found the third holder (`cachedPayloads`); reported the options.
  The product session started step 1, the queue read off in `packages/lake/src/LakeStore.ts`, with no lock change.
- 2026-12-15, Implementer (Sonnet) built step 1 and its test; reviewers (Opus, Sonnet) passed it in two rounds;
  Orchestrator fixed the round-1 findings, measured it and looked at it in a browser. Steps 2 and 3 wait for the
  owner's word on the two patches; the task stays active.
- 2026-12-15, Orchestrator: step 2 built in its own worktree with `pnpm patch`; reviewers (Opus, Sonnet) passed it in
  two rounds; tests, measurement and the browser check done. The Architect (Opus) drafted SPEC-119 for step 3; its
  reading is under way.
