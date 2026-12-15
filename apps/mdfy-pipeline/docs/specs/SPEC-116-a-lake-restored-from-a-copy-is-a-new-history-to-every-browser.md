---
id: SPEC-116
title: A Lake restored from a copy is a new history to every browser, and a device ahead of the server's history is refused
roadmap: R-05
status: ready
created: 2026-12-15
updated: 2026-12-15
---

Task [T-152](../../tasks/done/T-152-a-lake-restored-from-a-copy-is-a-new-history-to-every-browser.md). Found by
another line on an invented stand: a Lake's data folder was replaced by a copy taken earlier (stop the server, move the
folder away, `cp -a` the earlier copy into place, start). An open browser tab, even reloaded, kept showing object types
the restored server does not have. The product session approved on 2026-12-15 parts A and B below, both on the server.
The same day it asked that a long catch-up of the server's copy be visible, and then decided to build this step without
that: it is the last section, "Pending measurement", which nothing else depends on. No roadmap item names the Lake's
sync; R-05 is the task's item and the closest one: the app must show the state the server holds.

## The current state

- The browser keeps its own copy of the Lake (LiveStore, in the browser's private file system) and syncs it through
  the server's sync endpoint (`apps/web/src/lake/worker.ts:21-29`). The server keeps the history of each store in
  `sync.sqlite` in the workspace's data directory (`apps/server/src/SyncHistory.ts:224-234`; each workspace has its own,
  SPEC-102).
- Each store has one `backend_id`, made at its first use (`SyncHistory.ts:127-132`). A device's pull carries
  `cursor {backendId, eventSequenceNumber}`; a push carries `backendId` and a batch whose first event has
  `parentSeqNum`. The server refuses only a different `backendId` (`apps/server/src/SyncServer.ts:74-76` for a pull,
  `:87` for a push), with `BackendIdMismatchError`.
- On that error the browser's leader stops (`onBackendIdMismatch: "shutdown"`, `worker.ts:27`; LiveStore's
  `LeaderSyncProcessor.ts:1225-1236`) and keeps its copy, and the page says that the server's history was replaced and
  the site's data must be cleared to sync again (`apps/web/src/lake/runtime.ts:110-114`). So a deleted `sync.sqlite`,
  which makes a new `backend_id`, is handled.
- A restored copy of `sync.sqlite` keeps its `backend_id`. The browser's cursor N is beyond the restored head M:
  - a pull returns the events after N, which are none, and the browser keeps its events M+1…N as if the server had
    them;
  - a push is refused `ServerAheadError` by `SyncHistory.append` (`SyncHistory.ts:147-152`, parent ≠ head), and the
    leader then waits for a pull chunk that never comes (LiveStore's `LeaderSyncProcessor.ts:698-701`,
    `Effect.never`): the tab's writes hang with no word;
  - if the server writes past N after the restore (its own copy: the folder watch at start, an agent over MCP), the
    browser takes events of a different history as the continuation of its own.
- The server's own copy of the Lake lives in `lake/<backend ID>/<store ID>/` (the node adapter puts the store's files
  under `baseDirectory/<store ID>`, `@livestore/adapter-node` `src/leader-thread-shared.ts:86`). It is rebuilt from the
  history when the backend ID changes, and the directories of other IDs are deleted (`apps/server/src/ServerLake.ts:72-89`,
  the ID read at `:83`). The copy is built on the history: `Workspaces.ts:62-65` provides `SyncHistory.layerConfig` to
  `ServerLake.layerConfig`, so the history's layer is complete before the copy asks for the ID; every later part of the
  workspace's stack (the folder watch, the routes) is built after the copy, and the server listens only once every
  workspace's stack is built (`Workspaces.ts:399-404`).
- The copy boots with `initialSyncOptions: { _tag: "Blocking", timeout: 30 s }` (`ServerLake.ts:61`). In LiveStore the
  blocking wait ends either when the page with no more events after it has been applied (`make-leader-thread-layer.ts:372-373`,
  called after the chunk is applied, `LeaderSyncProcessor.ts:633-645`) or when the timeout fires
  (`make-leader-thread-layer.ts:349-353`); after a timeout the boot goes on with a partial copy. Today a new ID only
  follows a deleted history, which is empty, so the replay costs nothing; any copy whose replay takes more than 30 s
  (a deleted `lake/`, a large Lake) already serves MCP and the folder watch's first pass from a partial copy.

### What a legitimate device's cursor is (checked in LiveStore 0.5's source and the repository's patch)

The cursor a device sends is its **upstream head**: the global sequence number of the last event it received from
this backend in a pull.
- The leader builds the cursor from `syncState.upstreamHead.global` (`@livestore/common`
  `src/leader-thread/LeaderSyncProcessor.ts:617-619`, `src/leader-thread/eventlog.ts:287-307`), and the sync-cf client
  sends only that number and the stored backend ID (`@livestore/sync-cf` `src/client/transport/ws-rpc-client.ts:142-146`;
  the event's metadata is dropped there, so the server cannot compare the event at the cursor).
- The upstream head is written only when pulled events are applied (`LeaderSyncProcessor.ts:533-535`,
  `eventlog.ts:200-201`) and read back at boot (`make-leader-thread-layer.ts:299-316`). A push does not move it. The
  runtime is the dist patched by `patches/@livestore__common@0.5.0.patch`, whose `repairBackendHead` only ever moves a
  stored head down, to the last event known to be on the backend.
- The history never removes an event (`SyncHistory.ts`, no `DELETE`). So on one history a device's cursor is a number
  the server once sent it, and it is never beyond the head.
- A push's first parent is either the upstream head (after a pull, pending events are rebased on it) or the last event
  of a batch the server already appended and acknowledged (`LeaderSyncProcessor.ts:680-718`; sync-cf sends a batch's
  chunks one after another, each after the previous one succeeded, `ws-rpc-client.ts:176-198`). A push whose answer was
  lost is sent again with a parent below the head and gets `ServerAheadError`, as today. So on one history a first
  parent is never beyond the head either.

A cursor or a first parent beyond the head therefore means the device holds events this history does not have: another
history, or events the server lost (see "Known limits", power loss).

## What we build

### A · A copied history file gets new backend IDs

1. **The record.** A new migration `0002_history_file` (`SyncHistory.ts`, after `0001_stores_and_events`) adds a table
   of one row that holds the **inode** of the file the history was last opened from, as an `INTEGER`. The migration
   only creates the table; it changes no row. It runs wherever the migrations run, so `SyncHistory.layer` gets the
   table too.
2. **Where the check lives.** `SyncHistory.layer(filename)` keeps its current requirements and does no check; every
   existing caller (`testing.ts:15`, `Workspaces.test.ts:508`, `SyncServer.test.ts:32`, `SyncHistory.test.ts:18`) is
   unchanged. A new layer, `SyncHistory.layerChecked(filename)`, is the same history plus the check below and needs
   `FileSystem`. `layerConfig` uses `layerChecked`; so do the new tests of part A.
3. **The check at start.** `layerChecked` stats `filename`, the file its SQLite client opened, after the migrations and
   before the service is given to anyone:
   - no row (the first start of an install made before this version, or a new file): the inode is written; nothing
     else changes;
   - the row holds this inode: nothing changes;
   - the row holds another inode: the file is a copy. In one transaction every row of `stores` gets a fresh UUIDv7 as
     its `backend_id` (each store its own) and the row takes the new inode. A start that stops halfway leaves either
     the old IDs with the old inode or the new IDs with the new one.
   - a stat whose `ino` is `None` (no inode on the platform, or one past 2^53, which NodeFileSystem gives as `None`):
     nothing is written or rotated. A stat that fails fails the start, as a history that cannot be opened does today.
     `SyncHistory.layer` (`":memory:"` in the tests) has no check at all.
4. **What the service tells the copy.** The service gains `rotatedFrom(storeId)`: the backend ID the store had before
   this start's rotation, or none (always none from `SyncHistory.layer`).
5. **The order.** The check is part of building the history's layer, so it is done before `ServerLake.layerConfig` asks
   for the backend ID (`ServerLake.ts:83`) and before the sync endpoint answers anyone.
6. **What every browser sees.** Its next pull or push carries the old ID and is refused `BackendIdMismatchError`, as
   for a deleted history: the tab stops syncing, keeps its unsent changes, and says the server's history was replaced.
   A browser that never received an event (no cursor) simply receives the history.

Why the inode alone, not the device number with it: SQLite writes the file in place and never replaces it, so its
inode stays the same across every start, and a copy made as a new file (`cp`, `cp -a`, `cp -c` clones on APFS, a
restore from a backup into an empty place, a move to another disk) gets a new inode, while `mv` within one filesystem
keeps it (the same history, rightly not rotated). The device number is given at mount time and can change between boots
for the same file (external disks on macOS, some Linux filesystems), which would stop every browser after a reboot for
nothing. It would only add a copy on another filesystem that happens to get the same inode number.

### B · A device ahead of the history is refused as a different history

`SyncHistory` gains `head(storeId)`: the last sequence number stored for the store (the existing private `head`,
`SyncHistory.ts:134-137`), 0 when it has none. The sync endpoint (`SyncServer.ts`) checks, after its backend-ID check:
- **Pull:** a cursor whose `eventSequenceNumber` is greater than the store's head is answered
  `BackendIdMismatchError` (both `expected` and `received` carry the store's backend ID) instead of an empty stream.
  A cursor equal to or below the head is served as today.
- **Push:** a non-empty batch whose first event's `parentSeqNum` is greater than the store's head is answered
  `BackendIdMismatchError` before `append` is called, instead of `ServerAheadError`. A parent below the head still gets
  `ServerAheadError` from `append`, and a parent equal to the head is appended, as today. An empty batch is not checked
  and is answered as today.

The check reads the head outside `append`'s lock. That is safe: the head only grows, so a head read lower than the
parent can only make the server refuse a device that, by the finding above, does not belong to this history; a head
that grows before `append` leaves today's `append` decision unchanged. The server's own copy calls `SyncHistory`
directly and gets no such check (Open questions).

### C · The server's copy is carried over, and is given out only once it holds the history

1. **Carried over on a rotation.** In `layerConfig`, when `rotatedFrom(storeId)` gives an old ID, `lake/<new ID>` does
   not exist and `lake/<old ID>` is a directory, `lake/<old ID>` is renamed to `lake/<new ID>` (one `rename` within
   `lake/`) before the clean-up of other directories runs as today. Otherwise nothing is renamed: an absent
   `lake/<old ID>` leaves the copy to be built afresh, as today.

   Why this is correct: LiveStore accepts the directory under its new name, because nothing in it depends on the name.
   The node adapter only joins the store ID to `baseDirectory` (`leader-thread-shared.ts:86`), and the eventlog's
   `backendId` column is written only through the key-value store (`make-leader-thread-layer.ts:143-160`), which only
   sync-cf's helper uses; the in-process backend (`ServerLake.ts:24-46`) never touches it. And it matches the restored
   history: the directory was named after the old ID, so it is a device of that one history, and part A rotates only a
   `sync.sqlite` that came with it in one copy of the data directory, taken while no server used it, as
   `docs/development.md:194` and `docs/deployment.md:274` already require. The carried copy is then exactly what a plain
   restart of that copy would boot from: its confirmed events are a prefix of the history, it pulls what follows, and
   its own unsent events are rebased and pushed. A data directory whose `lake/` is newer than its `sync.sqlite` (the
   history file restored alone, or a folder copied while the server ran) breaks a plain restart in the same way today;
   that case stays an open question, not new to the carry-over.

   What it saves: a restore, a move to another disk, every check copy of `docs/development.md` and every perf clone
   (`apps/web/e2e/perf/graphView.perf.ts`) rename one directory instead of replaying the whole history.

2. **The copy is given out only once it holds the history.** The initial sync stays `Blocking`, with a timeout of 24
   hours instead of 30 s. The timeout is a guard against a wait that cannot end, not an expected duration: AC-6
   measures the real one. `ServerLake.layer` takes the timeout as an optional argument (the tests pass a short one).
   - The in-process backend notes, for the copy's first pull, whether it has handed over the stored page with
     `remaining` 0 (the last one; events pushed later come through the live pull, as for any device) and the last
     sequence number L of the stored pages it handed over.
   - When the store's boot returns, `ServerLake.layer` reads the copy's **applied head** N once: the leader's sync
     state, `store[StoreInternalsSymbol].clientSession.leaderThread.syncState` (an internal of the store, not its
     public API; `@livestore/common` `src/ClientSessionLeaderThreadProxy.ts:38`), its `upstreamHead.global`, which the
     leader sets after each page is applied (`LeaderSyncProcessor.ts:600-603`). `LakeStore.layer` already gives the
     `Store` (`LakeStore.ts:193-213`), and `LakeStore.ts` already reads `StoreInternalsSymbol`.
   - The last page was handed over **and** N ≥ L: the copy holds every event the history had when its pull began; the
     layer completes and the copy is given out.
   - Otherwise (the timeout fired before the last page went out, or while a page was being applied): the layer fails,
     and the workspace does not start, rather than giving MCP and the folder watch a partial copy. The line says which
     condition failed. Before failing, the layer removes `lake/<ID>`, so the next start never boots the partial copy and
     adds built-in objects it has not received yet (`LakeStore.ts:219`, `builtIns`); it builds afresh from the history.
     Removed, not renamed aside: the next start's clean-up deletes every other directory of `lake/` anyway
     (`ServerLake.ts:191-192`), and the history holds every event the server acknowledged. Events of the copy's own that
     it never pushed are lost with it (see Known limits).
   - The routes, the folder watch and the pipeline are built after the copy (`Workspaces.ts:62-65` and `:109-120`), and
     the server listens only once every workspace's stack is built (`Workspaces.ts:399-404`), so nothing is answered,
     passed or handed over before the copy is ready.

3. **Progress in the log.** Every 10 s while the copy's first pull runs, one line gives the events handed over so far
   (C + the events of the pages handed, where C is the cursor of that pull, the copy's head before it, 0 for a new
   copy) and M, `history.head(storeId)` (one indexed `max()` query). The leader's sync state cannot be read here: it is
   reachable only through the store, which `createStore` returns after the boot. So the figure is what was handed to
   the copy, which may run ahead of what it applied by the pages in flight; it is never used to decide readiness.

4. **What ends the wait on a failure.** As read in LiveStore 0.5: a pull or materializer failure during the boot goes
   to the shutdown channel (`LeaderSyncProcessor.ts:779-795`); the node adapter's listener calls the store's `shutdown`
   (`@livestore/adapter-node` `src/client-session/adapter.ts:234-243`), which completes the store's shutdown deferred
   (`create-store.ts:356-392`); but nothing interrupts the boot, which goes on waiting for the blocking signal
   (`make-leader-thread-layer.ts:403-412`) until the timeout. So `LakeStore`'s store construction
   (`LakeStore.ts:193-213`, `opened`, which owns that deferred) races `createStore` against the deferred with
   `Effect.raceFirst`, inside the layer's scope, when its new option `failBootOnShutdown` is true (default false; only
   `ServerLake.layer` sets it). In the browser nothing changes: its store keeps today's boot, so a `BackendIdMismatch`
   during its boot still shows the "history was replaced" message. With the option set: when the store's shutdown
   deferred completes before its boot returns, the construction fails at once, whichever way the deferred completed:
   with a failure (its cause is kept), or with a success value, which LiveStore gives an intentional shutdown
   (`create-store.ts:386-389`; the failure then says the store shut down during its boot). `ServerLake.layer` fails with
   it. The loser, `createStore`, is interrupted, which closes the scope that holds the adapter's databases
   (`@livestore/adapter-node` `src/leader-thread-shared.ts:83-95`, `acquireRelease`), so nothing is left open.

### D · The log

Through `pipelineTrace` (`apps/server/src/PipelineProcess.ts:33-41`), so each line carries the workspace's ID from the
fiber (the stack is built with `CurrentWorkspace`). Each line carries an `operation_id`, as the other start lines do
(`PipelineProcess.ts:707`): one per start of a history (shared by `SYNC_HISTORY_OPENED` and its `SYNC_BACKEND_ID_NEW`
lines), one per boot of the server's copy (shared by its `SERVER_LAKE_*` lines), one per refused request. No line
carries a path or anything of an event.

- `SYNC_HISTORY_OPENED identity=recorded|unchanged|copied|none stores=<count>`, importance 7, once per start of each
  workspace's history under `layerChecked` (`recorded`: the row was written; `none`: no inode).
- `SYNC_BACKEND_ID_NEW store=<store ID> backend=<new ID> reason=file_copied from=<old ID>`, importance 9, once per store
  whose ID part A rotated.
- `SYNC_BACKEND_ID_NEW store=<store ID> backend=<new ID> reason=new_store`, importance 8, when `backendId` adds a
  store's row (a new install, a new workspace, a deleted `sync.sqlite`), once per store. These two are the lines the
  customer's agent reads to learn that every browser of the workspace will stop. `backend=` ties a line to `lake/<ID>`.
- `SERVER_LAKE_SYNCING store=<store ID> backend=<ID> handed=<C + handed> head=<M> elapsed_ms=<ms>`, importance 7,
  every 10 s while the copy's first pull runs (C3).
- `SERVER_LAKE_READY store=<store ID> backend=<ID> from=kept|carried|new start=<C> applied=<N> duration_ms=<ms>`,
  importance 8, once per boot (`kept`: the directory existed under this ID; `carried`: renamed by C1; `new`: built
  afresh).
- `SERVER_LAKE_NOT_CAUGHT_UP store=<store ID> backend=<ID> failed=last_page_not_handed|not_applied applied=<N>
  last=<L>`, importance 10, before the failure
  of C2.
- `SERVER_LAKE_FAILED store=<store ID> backend=<ID> reason=shutdown_during_boot error=<class>`, importance 10, before
  the failure of C4 (the error's class only, never its message).
- `SYNC_REFUSED store=<store ID> rpc=pull|push reason=beyond_head at=<cursor or parent> head=<head>`, importance 9,
  once per refusal of part B.
- `SYNC_REFUSED store=<store ID> rpc=pull|push reason=backend_id`, importance 9, once per refusal of the existing
  backend-ID check, so a stopped browser leaves a trace on the server too.

A stopped browser does not retry, so a tab load gives at most one refused pull and one refused push (both fibers can be
refused before the shutdown), not a loop.

### E · What a person and an agent see

- After a restore, every open or reloaded tab of the workspace shows the existing message that the server's history
  was replaced, its changes are kept, and the site's data must be cleared to sync again (`worker.ts` and `runtime.ts`
  are unchanged). Its wording was made true by [T-156](../../tasks/done/T-156-a-stopped-tab-says-truly-what-it-keeps.md) on
  2026-12-15: what the tab holds stays readable but cannot reach the server, and changes made after it stopped are lost
  on reload. The tab's own copy stays readable under the message, as after a deleted history. After the site's
  data is cleared, the tab receives the restored Lake. MCP answers from the server's copy, which holds the restored
  history before the server takes its first request.
- While the server's copy catches up (at most once per restore, move or lost `lake/`; a restore with `lake/` is a
  carry-over and pulls only what it lacks), the server does not answer, as today while it starts; only
  `SERVER_LAKE_SYNCING` says why. Making this visible is the pending part at the end.

### Known limits

- **A backup made before this version** holds no record. Restored, its first start records its inode and rotates
  nothing: only part B catches it, and only while the server has not written past the browser's cursor. A server that
  writes at start (a folder watch pass) before an open tab reconnects can still hand that tab events of another
  history. The same holds for a whole-volume snapshot revert, which keeps inodes.
- **Copying a backup over the existing files** (`cp backup/sync.sqlite data/`, `cp -R backup/. data/`, `rsync
  --inplace`) writes into the existing file, which keeps its inode; the backup's row holds that same inode, so part A
  sees `unchanged` and only part B catches the restore. The docs say to move the current folder aside and copy the
  backup into an empty place.
- **Moving the data folder to another disk or machine** makes a new inode, so it counts as a copy: every browser stops
  and needs its site data cleared once. `mv` within one filesystem does not.
- **Network filesystems, File Provider and iCloud-synced folders** (such as Desktop and Documents in iCloud): inodes
  may change across mounts, or when an evicted file is downloaded again, which would rotate the IDs on a plain start and
  stop every browser. The product's data is on a local disk; this is said in the docs, not detected.
- **A filesystem that reuses freed inodes** (Linux ext4): deleting the data folder and then copying a backup into place
  can give the copy the old inode, and part A misses it. Moving the current folder aside first keeps its inode taken.
- **A power loss or kernel panic** that loses commits the server had acknowledged (`sync.sqlite` runs in WAL mode, and
  on macOS `fsync` does not reach the drive's cache without `PRAGMA fullfsync`) leaves devices beyond the head: part B
  refuses each of them with the "history was replaced" message. That is the right outcome for a history that lost
  events; the server's own copy may then be ahead of the history (Open questions).
- **A long catch-up is a silent wait** until the pending part lands: when the server's copy has much to replay (no
  `lake/` to carry over), the server does not answer until it holds the history, as today while it starts, and only
  `SERVER_LAKE_SYNCING` in the log says so. AC-6 measures how long.
- **A stop between part A's rotation and part C's rename** of `lake/<old ID>` leaves the old directory, which the next
  start deletes: it replays the whole history. Correct, only slower.
- **A copy that fails `SERVER_LAKE_NOT_CAUGHT_UP`** (C2, only after the 24 h guard) is removed; events an agent made in
  it that it had not yet pushed before the previous stop are lost with it.

### Out of scope

- A "reset this browser's copy" control beside the message, so a person need not clear the site's data by hand. A
  later candidate (recorded in T-152).
- Any change of the browser's `onBackendIdMismatch` or its message; any change of LiveStore or its patch.
- Checking the server's own copy against the history (Open questions).
- The pending part at the end, until AC-6's figure decides it.

## Acceptance criteria

### AC-1 · A copied history file gets new backend IDs; the original keeps its own

- **Verified by:** unit tests of `SyncHistory.layerChecked` on files in a temporary directory: open a file, append
  events to two stores, read both IDs, close; copy the file to a second path (`FileSystem.copyFile`) and open the copy;
  then open the original again. Trace lines captured as `Workspaces.test.ts` captures them.
- **Passes when:** the copy's two stores each have a new ID, different from the original's and from each other, and
  `rotatedFrom` gives each store's old ID; the copy keeps every event (`read` returns the same sequence numbers); the
  original reopened has its two old IDs and `rotatedFrom` gives none; a second opening of the copy keeps the copy's new
  IDs. Each test fails on the code before the change.
- **Trace:** for the copy, `SYNC_HISTORY_OPENED identity=copied stores=2` and two `SYNC_BACKEND_ID_NEW
  reason=file_copied`, one per store, with `backend` and `from`; for the original reopened, `identity=unchanged` and no
  `SYNC_BACKEND_ID_NEW`.

### AC-2 · An existing history without a record rotates nothing

- **Verified by:** a unit test that makes a file as a build before this version leaves it: open it with
  `SyncHistory.layer` (which runs `0001` and `0002`), append a store's events, then with plain SQL drop the new table and
  delete the `0002` row from the migrator's table (`effect_sql_migrations`). Copy that file to a new path and open the
  copy twice with `layerChecked`.
- **Passes when:** both openings give the store's original ID and every event; after the first opening the new table
  holds the copy's inode. The test fails on the code before the change (no table).
- **Trace:** `SYNC_HISTORY_OPENED identity=recorded`, then `identity=unchanged`; no `SYNC_BACKEND_ID_NEW`.

### AC-3 · A device ahead of the history is refused as a different history

- **Verified by:** tests that serve the endpoint as `SyncServer.test.ts` does, on a history of 3 events, and call it
  with an Effect `RpcClient` of `SyncRpcs` over the WebSocket protocol on the served port (LiveStore devices cannot send
  an arbitrary cursor): a pull with the store's backend ID and cursor 5; a push with the store's backend ID and a first
  parent of 5; and, as controls, a pull with cursor 3, a push with parent 3, a push with parent 1 and a push with an
  empty batch.
- **Passes when:** the pull with cursor 5 and the push with parent 5 fail with `BackendIdMismatchError` and the history
  still holds 3 events; the pull with cursor 3 gives an empty first page; the push with parent 3 is appended (4
  events); the push with parent 1 fails `ServerAheadError`; the empty push is acknowledged and changes nothing. The
  first two fail on the code before the change (an empty page and `ServerAheadError`).
- **Trace:** `SYNC_REFUSED rpc=pull reason=beyond_head at=5 head=3` and `SYNC_REFUSED rpc=push reason=beyond_head at=5
  head=3`, one each; none for the controls.

### AC-4 · The server's copy is carried over, and given out only once it holds the history

- **Verified by:** unit tests of `ServerLake`:
  1. `ServerLake.layer` over a history of 300 events (3 pages), with a short initial-sync timeout and a test double of
     the history that hands the first page at once and the others only after the timeout; the evidence records that
     the `not_applied` branch has no test;
  2. the same with the default timeout;
  3. the same history with a double whose pull fails after its first page; afterwards the store's files are opened with
     SQLite and then deleted;
  4. `ServerLake.layerConfig` on a data directory whose history was opened, given a copy under `lake/<ID>`, closed, and
     then copied as a whole to a new directory (`sync.sqlite` and `lake/`), opened through `layerChecked`;
  5. the same copy with its `lake/` removed before the opening.
- **Passes when:**
  1. the layer fails and gives no `LakeStore`, and `lake/<ID>` is gone (on the code before the change it succeeds
     with a partial copy);
  2. as soon as the layer is built, the copy holds all 300 events (the objects they made can be read at once) and its
     applied head is 300;
  3. the layer fails within 5 s of the pull's failure, not at the timeout (on the code before the change it waits 30 s
     and then succeeds with a stopped store); the files open and delete without an error;
  4. the new directory's `lake/` holds only `lake/<new ID>`, its store's files are the ones copied (same inodes as
     before the rename), and the copy reads the same objects as the original;
  5. `lake/` holds only `lake/<new ID>`, built afresh, with the same objects.
- **Trace:** 1: `SERVER_LAKE_NOT_CAUGHT_UP failed=last_page_not_handed`; 2: `SERVER_LAKE_READY from=new start=0 applied=300`; 3:
  `SERVER_LAKE_FAILED reason=shutdown_during_boot`; 4: `SYNC_BACKEND_ID_NEW reason=file_copied` then
  `SERVER_LAKE_READY from=carried`; 5: `SERVER_LAKE_READY from=new`.

### AC-5 · Live: a restored copy stops the open tab, and MCP shows the restored state

- **Verified by:** a real browser and MCP on an invented stand at no cost, its server started from `.claude/launch.json`
  (the orchestrator adds the entry), on a copy of AC-6's Lake (the stage-1a copy or its fallback) with its watched
  folder emptied from `watched-folders.json`, `PIPELINE_DISABLED=1` and `SEARCH_DISABLED=1`, so the reload of step 5
  boots a Lake of realistic size. Steps:
  1. Open the app; make an object type `Alpha` in the web app; wait until MCP `list_types` shows it.
  2. Stop the server; copy the data directory with `cp -a` to a backup; start again.
  3. In the same open tab make a type `Beta`; wait until MCP `list_types` shows both, so `Beta` is on the server and
     not pending in the tab.
  4. Stop; move the data directory aside (`mv`); `cp -a` the backup into its place; start.
  5. Look at the open tab without reloading, then reload it.
  6. Run 2, on a new data directory and a new web port (a new origin, so the browser holds no copy of run 1): repeat
     steps 1–5, but before step 4 remove the record from the backup (`sqlite3 <backup>/sync.sqlite "DELETE FROM <the new
     table>"`), so it stands for a backup made before this version.
- **Passes when:** in run 1, after step 5, the tab shows the "history was replaced" message, before and after the
  reload (its own copy, `Beta` included, stays readable under it, and nothing made there reaches the server); MCP
  `list_types` shows `Alpha` and not `Beta`; `lake/` holds one directory, named after an ID other than the one before
  the restore. In run 2 the tab shows the same message, `list_types` shows `Alpha` and not `Beta`, and `lake/` keeps its
  one directory with the old name.
- **Trace:** run 1: at the restored start `SYNC_HISTORY_OPENED identity=copied`, one `SYNC_BACKEND_ID_NEW
  reason=file_copied`, `SERVER_LAKE_READY from=carried`, then `SYNC_REFUSED reason=backend_id` for the tab; run 2:
  `identity=recorded`, no `SYNC_BACKEND_ID_NEW`, `SERVER_LAKE_READY from=kept`, then `SYNC_REFUSED reason=beyond_head`
  with `head` below `at`.

### AC-6 · Live: the catch-up is measured

Done before the build is accepted, at no cost. Its figure decides the pending part (below).

- **Verified by:** a copy of the data directory of the stage-1a stand after its 100 files, taken by the line that runs
  that stand while its server is stopped, and only read here (it is copied again for each run). If that copy is not
  available, an invented stand of the same shape instead: a new data directory, a watched folder of 100 invented
  Markdown files, the server run until its folder watch has recorded them all, then stopped. The evidence says which
  was used. Count its events (`sqlite3 sync.sqlite "SELECT count(*) FROM events"`). Start a server from
  `.claude/launch.json` on it, with `PIPELINE_DISABLED=1` and `SEARCH_DISABLED=1`, three times: as copied (a
  carry-over), with `lake/` removed (a full replay), and a plain restart after that.
- **Passes when:** each start ends with `SERVER_LAKE_READY` (`from=carried`, `from=new`, `from=kept`) whose `applied` is
  the counted events; the folder watch's first pass after each start records no file and no new version; MCP shows
  the same files and types each time. The three `duration_ms`, the event count and the events per second of the full
  replay are written in the task's evidence and in `docs/development.md`.
- **Trace:** `SERVER_LAKE_SYNCING` every 10 s during a replay that lasts that long; `SERVER_LAKE_READY` before the folder
  watch's first line and before `WORKSPACE_STARTED`.

### AC-7 · A plain restart and an unchanged history behave as today

- **Verified by:** the existing tests of `SyncHistory`, `SyncServer`, `ServerLake` and `Workspaces` unchanged; and, on
  the stand of AC-5 before step 4, a stop and start of the server with the tab open, then a type `Gamma` made in that
  tab.
- **Passes when:** every existing test passes as written (the backend ID kept across restarts, two devices syncing, an
  offline rename, the server's copy kept across a restart and current at once, the workspaces' starts and routes);
  after the plain restart the tab shows no message, `Gamma` reaches MCP `list_types`, and `lake/` keeps the same
  directory name.
- **Trace:** `SYNC_HISTORY_OPENED identity=unchanged` and `SERVER_LAKE_READY from=kept` at the restart; no
  `SYNC_BACKEND_ID_NEW`, no `SYNC_REFUSED`.

## Scope of change

May change:
- `apps/server/src/SyncHistory.ts`: the migration `0002_history_file`, `layerChecked` with the check at start (it needs
  `FileSystem`), `head` and `rotatedFrom` in the service, the `new_store` line in `backendId`, `layerConfig` on
  `layerChecked`, the comment on `backend_id` (a copy of the file also gets new IDs).
- `apps/server/src/SyncServer.ts`: the beyond-head checks and the `SYNC_REFUSED` lines.
- `apps/server/src/ServerLake.ts`: the carry-over in `layerConfig`, the timeout argument and the applied-head check in
  `layer`, the cursor, last-page and handed notes of the in-process backend, the `SERVER_LAKE_*` lines, its comments at
  `:48-51` and `:72-76`.
- `packages/lake/src/LakeStore.ts`: the option `failBootOnShutdown` and the race it turns on (C4).
- New tests in the test files of these modules. `testing.ts`, `Workspaces.test.ts` and every existing test stay as
  they are.
- Docs:
  - `docs/development.md`: "Sync" (`:78`): a copied `sync.sqlite` (the data folder restored from a backup, or moved to
    another disk) is a new history like a deleted one, and the log says so; "The server's copy" (`:80`): the copy is
    carried over on a copy of the data folder; without `lake/` it is rebuilt by replaying the history at the rate AC-6
    measured, and until then the server does not answer and the log shows `SERVER_LAKE_SYNCING`; the check copy of
    "Checking a change in the running app" (`:194-199`): the copy's first start gives new IDs and carries the server's
    copy over, and the original keeps its IDs.
  - `docs/deployment.md`: the copy of `DATA_DIR` before an update (`:274`) and the backup of all workspaces (`:360`):
    after a restore every browser stops syncing until its site data is cleared; move the current folder aside and
    copy the backup into an empty place, never over the existing files; keep the data directory on a local disk, not
    a network, File Provider or iCloud folder.
  - `docs/events.md`, "How the history works" (`:13`): one sentence that the server refuses, as a different history, a
    device whose position is past the server's last event.
  - `docs/architecture.md`, the perf protocol behind `graphView.perf.ts`: each clone gets new backend IDs at its first
    start and carries `lake/` over.

Must not change: `apps/web` (the worker's `onBackendIdMismatch: "shutdown"`, the page's message, everything else) and
the browser's boot of `LakeStore` (`failBootOnShutdown` stays false there),
`Workspaces.ts` and `main.ts`, the RPC group in `SyncServer.ts:24-46` (both error unions already hold
`BackendIdMismatchError`), LiveStore and its patch, `append`'s answers, `SyncHistory.layer`'s requirements,
`ServerLake`'s behaviour for an unchanged ID other than the wait, the other files of the data directory.

Must keep working: a plain restart keeps every backend ID and the copy's directory, so no browser is stopped by it; a
device on the same history pulls, pushes and rebases as today; each workspace's history is checked on its own
(SPEC-102); a workspace created at runtime is served only once built.

## Open questions

- [non-blocking] The server's own copy (`ServerLake.ts`, the in-process backend) gets no check of part B. Its copy is in
  the same data directory and is restored with the history, and part C carries it over only when it came with the
  history; it can be ahead of the history only when `sync.sqlite` alone is restored from a backup, when the folder was
  copied while the server ran, or after a power loss. It then pulls nothing and its pushes wait as a browser's did. A
  check there would need LiveStore's `reset` for that copy during boot; left for a later task if it is ever seen.
- [non-blocking] Part B cannot see a device whose cursor is at or below the head of a different history (a server that
  wrote past the cursor after a restore of a pre-version backup): the cursor carries only a number, and the sync-cf
  client drops the event's metadata that could tell the two apart (`ws-rpc-client.ts:142-146`).

## Pending measurement: the server listens and says "catching up" (not built in this step)

The product session's word of 2026-12-15 (translated) asks that while the copy catches up, MCP calls and the web app's
status say so, "N of M", without hanging and without answering from an incomplete copy. Its decision of the same day:
this step is built without it. This section is not built now, and none of its checks is needed to accept this step;
nothing above depends on it. AC-6's figure decides its fate:
- the full replay of the stage-1a copy (or its fallback) takes **seconds**: this section becomes a task of its own;
- it takes **minutes**: it becomes T-152's second step.

**Decided 2026-12-15 (product session):** the full replay of the fallback stand (327 events) took 155 ms, about
2,100 events a second, so a million events would take about 8 minutes, and only when `lake/` is lost. This section is
a candidate after the volume run, in the backlog under the owner's freeze (decision 397); it has no task number. The
repeat on the stage-1a copy is not needed.

When it is taken up, a Verifier reads this section again before it is built. As drafted:

1. **Two parts of one stack.** A workspace's stack is built in two parts, in its one memo map, so the history is one
   service:
   - the **history part**: `SyncHistory.layerConfig`, a small progress service `LakeCatchUp` (written by `ServerLake`
     with C3's figures), `SyncRoutes` and `WebApp.layerConfig`, with the HTTP services, on the workspace's own router;
   - the **rest**: everything else of today's `app` (the server's copy first, then the blob store, the pipeline and
     search children, the graph, the folder watch, MCP and the other routes), on the same router.

   Both parts use the same layer values (one constant each, such as `SyncHistory.layerConfig`), because memoization is
   by reference. `Workspaces.start` and `serve` take the history part as an optional argument; `main.ts` passes it, and
   a call without it (every existing test) builds one part as today. The server listens once every workspace's history
   part is built; the rest of each is built in a fiber forked into the server's scope, so stopping the server
   interrupts it, all at once as today. A rest that fails to build ends the server's start as a failed build does today
   (`WORKSPACES_INVALID reason=build_failed`, the process exits).
2. **What the dispatcher does with a workspace whose rest is not built:**
   - `/sync` goes to the history part: browsers sync normally, against the complete history in `sync.sqlite` (part B's
     checks included). A browser's changes reach the history, and the copy takes them through its live pull.
   - `/mcp` is answered with HTTP 503, `Retry-After: 5`, and a JSON-RPC 2.0 error, the shape Effect's MCP server gives
     a request it cannot serve (`McpSchema.InternalError`, code -32603, `effect/src/ai/McpSchema.ts:596`, `:730`): `id`
     from the request body when it is one JSON-RPC request, else `null`; `message` "The server is catching up with the
     Lake history: N of M events. Try again shortly." (or "The server is starting. Try again shortly." outside the
     copy's pull); `data` `{ "reason": "catching_up", "done": N, "total": M }`, the numbers only during the pull. N is
     C3's handed figure.
   - Every other server route of the workspace is answered with HTTP 503, `Retry-After: 5` and `{ "message": <the same
     words>, "reason": "catching_up", "done": N, "total": M }`. The list of these prefixes is one constant of the
     server; a test checks that every route the rest registers starts with a listed prefix and every listed prefix is
     served by the rest, and that it agrees with `apps/web/vite.config.ts`'s table.
   - Anything else (the web app's pages and files with `WEB_DIR`) goes to the history part, so the page loads.
   - Once the rest is built, the workspace's handler is its whole router, as today.
3. **The workspace list says it.** `GET /workspaces` (`Workspaces.ts:610-611`) gives each entry `ready` (`true` or
   `false`) and, during the copy's pull, `catchingUp: { done: N, total: M }`.
4. **The web app says it.** While its workspace is listed `ready: false`, the page reads `/workspaces` every 2 s and
   shows one alert in the place and style of the "history was replaced" alert (`apps/web/src/Layout.tsx:310-316`,
   `kos-alert`): "The server is catching up with the Lake history: N of M events. This browser syncs meanwhile;
   processing, notes, folders and search answer when it is done." (or "The server is starting…"). It disappears at
   `ready: true`.
5. **Nothing runs on a partial copy.** The folder watch, the pipeline, search and MCP are in the rest; the dispatcher
   sends nothing to the rest before it is built. A workspace created at runtime is entered in the dispatcher's list
   only once its whole stack is built (`Workspaces.ts:603`), as today, so it never shows this state. The pipeline's
   30-second ready window starts after the copy and is unaffected.
6. **Its log line.** `WORKSPACE_NOT_READY route=mcp|other`, importance 5, once per request answered by point 2.
7. **Its scope.** `Workspaces.ts`, `main.ts`, `ServerLake.ts` (writing `LakeCatchUp`), `apps/web/src/workspaces.ts`,
   `apps/web/src/Layout.tsx`, their tests; `docs/development.md` and `docs/deployment.md` on what is answered during
   a catch-up; `docs/mcp-schema.md` if it lists the endpoint's errors.

Its checks, to become criteria of its own task or step:
- **P-1 · The server answers and says so while a copy catches up.** A test of `Workspaces.start` with a history part
  and a rest whose copy is held after page 1 of 3, on a served port: `POST /mcp` (`initialize`), `GET /processing` and
  `GET /workspaces` answer as point 2 and 3 say, with `done: 100, total: 300`; a LiveStore device syncing through
  `/sync` receives the 300 events and pushes one; after the release `/mcp` initializes and `list_types` answers from a
  copy that holds the device's event, and `/workspaces` says `ready: true`; a workspace created during a held build
  answers 404 on its `/mcp` until built. The existing tests of `Workspaces.ts` pass as written.
- **P-2 · Live: the person and the agent see it.** An invented stand from `.claude/launch.json` whose full replay lasts
  at least 20 s at AC-6's rate, restored with `lake/` removed, with a tab of the app open and an MCP client connected:
  during the replay MCP fails at once with the catching-up words and a rising N of M, the tab loads, shows the alert
  and keeps syncing (a type made there is in `sync.sqlite`), and the folder watch writes nothing; after
  `SERVER_LAKE_READY`, `list_types` answers with that type and the alert is gone within 4 s. The evidence records
  whether the MCP client showed the words of the 503 error or only its status.

## Reading

Read on 2026-12-15 by a Verifier: not ready, 2 blocking findings (the new requirement of `SyncHistory.layer` against the
unchanged tests; the 30-second cap after a rotation) and 9 notes. All applied: the check moved to `layerChecked`; the
server's copy is carried over and waits until it holds the history; the limits of power loss, copying over in place and
File Provider folders added; AC-2's file, AC-3's client and AC-5's stand made precise; the log lines carry `backend` and
`operation_id`; the inode is an `INTEGER`; the patch's `repairBackendHead` cited.

Partial recheck on 2026-12-15 (the letters below are those of that revision), stopped for a revision: W1 (a handed-over
page is not an applied one), W2 (a failed pull left the boot waiting for the whole limit) and W3 (requests during a
start). The product session's word of the same day (translated): while the copy catches up, MCP calls and the web app's
status say so, "N of M", without hanging and without answering from an incomplete copy; reuse an existing response; the
24 h limit is a guard, measured first. Applied: part B, points 2 to 4 (the applied head from LiveStore's boot status,
the race against the store's shutdown), part C (the server listens; MCP and the other routes answer "catching up"; the
page's alert), AC-4 to AC-7.

Third reading on 2026-12-15: not ready, 1 blocking finding (R1: `onBootStatus` reports no progress for the in-process
adapter, so the applied head never moved) and 4 notes. Applied: the applied head is read from the leader's sync state
after the boot (C2); the log's progress is the handed figure, said to be so (C3); the race uses `Effect.raceFirst` in
the layer's scope and AC-4.3 opens and deletes the files after it; AC-6 has an invented fallback; the pending part
carries the notes on shared layer values, the forked build and the route list's test. The product session's decision of
the same day: this step without the catching-up state, which became the pending section; the criteria renumbered AC-1 to
AC-7.

Fourth reading on 2026-12-15: not ready, 1 blocking finding (R2: N ≥ L alone accepted a copy whose last page had
not gone out) and 2 notes. Applied: readiness also needs the last page handed over, and the line names the failed
condition; the applied head's path is the store's internal one; the race fails on either outcome of the shutdown
deferred.

Code review (Opus) on 2026-12-15, after the spec was ready; clarified in place, status kept: the race of C4 is opt-in
(`failBootOnShutdown`, set only by `ServerLake`), since in the browser it turned a `BackendIdMismatch` during boot into
an empty failure (MED-2); a copy that is not caught up is removed before the layer fails (LOW-3); the stop between
rotation and rename moved to Known limits (LOW-2); AC-4.1 hands the first page at once; AC-5 reloads on a Lake of
realistic size.
