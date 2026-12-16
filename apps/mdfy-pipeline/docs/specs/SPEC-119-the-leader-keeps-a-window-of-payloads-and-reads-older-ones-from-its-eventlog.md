---
id: SPEC-119
title: The leader keeps a window of recent payloads and serves an older cursor from its eventlog
roadmap: R-05
status: ready
created: 2026-12-15
updated: 2026-12-15
---

Task [T-162](../../tasks/done/T-162-the-servers-memory-stops-growing-with-every-lake-write.md), step 3. The owner chose
to fix the third holder of memory by a change to the existing `@livestore/common` patch, once this specification passes
one reading. He allowed the lock change for this patch's new hash. The product session asked for proof in a real
browser that a tab opened late, after many writes, misses no event.

## The current state

All references are to `@livestore/common` 0.5.0 `dist/` as installed (already patched by
`patches/@livestore__common@0.5.0.patch`), unless another package is named.

- **The cache.** The leader's `makePullQueueSet` (`leader-thread/LeaderSyncProcessor.js:576-658`) keeps every payload
  it offers to sessions in `cachedPayloads`, a `Map` keyed by the leader head after the payload, and never removes one
  (the source says so at `:578`; upstream livestorejs/livestore#1423, open, unanswered; upstream `main` is unchanged).
  Payloads are offered after a local push (`:189`), a pull that rebased (`:270`) and a pull that advanced (`:283`).
  An empty `upstream-advance` (a pull that only confirmed pending events, which happens after every write the server's
  copy pushes) is cached too, though it is sent to no live session (`:646-649`).
- **Its only reader.** `makeQueue(cursor)` (`:586-635`) is called once per pull: `pull` (`:523-526`) and `pullQueue`
  (`:541`). It seeds the new session's queue with every cached payload whose head is greater than the cursor, trims the
  events at or below the cursor from an `upstream-advance`, then registers the queue for live payloads. A registered
  session gets every later payload directly; the cache serves only the gap between a session's snapshot and its pull.
- **Who pulls, with which cursor.** A session pulls with its upstream head (`sync/ClientSessionSyncProcessor.js:127`),
  which starts as `initialState.leaderHead` (`:35-36`).
  - *Server.* `apps/server/src/ServerLake.ts:112` uses `@livestore/adapter-node`'s single-threaded adapter: the leader
    runs in the server's process, and its one session's `leaderHead` is the eventlog's head read right after the
    leader's layer is built (`adapter-node` `dist/client-session/adapter.js:221,240`). The session pulls once, at boot.
    Its cursor lags the leader by the events applied between that read and the pull, a handful at most. After boot
    nobody reads the cache: on the server it is pure growth.
  - *Browser.* `apps/web/src/lake/runtime.ts:44` uses `adapter-web`'s persisted adapter with a shared worker. The tab
    holding the Web Lock `livestore-tab-lock-<store>` starts the leader in its own dedicated worker and hands it to the
    shared worker; every tab reaches the leader through the shared worker
    (`adapter-web` `dist/web-worker/client-session/persisted-adapter.js:126-171`,
    `dist/web-worker/shared-worker/make-shared-worker.js:80-130`). A tab's snapshot is read straight from the state
    database in OPFS (the fast path, `persisted-adapter.js:103-114`), or else exported by the leader
    (`:203-210`, `leader-worker/make-leader-worker.js:166-174`); its cursor is that snapshot's state head (`:216-218`).
    The tab then loads, connects through the shared worker and pulls (`make-leader-worker.js:175-178`).
- **How far behind a cursor can be.** In the browser, by every event the leader applied between the tab's snapshot and
  its pull reaching the leader. Nothing bounds that by count: it is the tab's boot time times the rate of change. At the
  server copy's measured rate (about 750 events a second), 1,000 events is about 1.3 s, so a tab that boots during a
  fast fill can be further behind than that. No leader-side rule can know about a tab between its snapshot and its pull
  (the fast path does not go through the leader), so any bound on the cache needs a safe answer for a cursor older than
  what is kept.
- **A gap is silent.** A session accepts an `upstream-advance` whose first event is merely greater than its upstream
  head (`sync/syncstate.js:211-214`); it does not check that it follows on. A missing event is never noticed. A
  repeated one is: `Incoming events must be greater than upstream head` (`:213`) shuts the session down
  (`ClientSessionSyncProcessor.js:227`).
- **What the eventlog can stand in for.** Every event the leader materializes goes into its eventlog in the same batch
  as the payload that carries it (`LeaderSyncProcessor.js:184-191`, `:295-302`). The eventlog holds one line of
  history: a rebase deletes the rows it rolls back (`leader-thread/materialize-event.js:115-143`), and those rows are a
  suffix of the eventlog (they are the leader's divergent pending events, `sync/syncstate.js:256-281`, and its pending
  events are the eventlog's last rows). So the events of the advances the leader offered after a point are exactly the
  eventlog's rows after it, *unless a rebase removed some since*: the rows the session saw may have been rolled back and
  replaced, and the session needs the rebase's `rollbackEvents`, which the eventlog no longer has.
  `Eventlog.getEventsSince` (`leader-thread/eventlog.js:30-69`) reads the rows after a sequence number as
  `EncodedWithMeta`, sorted. It has no upper bound: it reads every eventlog row from the lower bound's global number to
  the head, and the `dbState` changeset rows from that number (`:31-32`), and excludes its lower bound with `compare`
  (`:67`).
- **Offers and commits.** A local push materializes and then offers (`:187-189`); a pull offers and then materializes
  (`:283`, `:301`); both hold `localPushBackendPullMutex` (push `:204`, pull from its first non-empty chunk `:229-232`).
  So when a payload is offered, every earlier payload's events are committed. **One exception:** a pull that rebases
  deletes the rolled-back rows (`rollback`, `:260-265`) and moves the state head (`:266-268`) *before* it offers the
  rebase (`:270-273`). The fiber can yield in between (Effect yields every 2,048 operations), and a session's pull can
  run then: the eventlog has lost rows, and the rebase is not yet known to the cache.
- **Ordering.** `isGreaterThan` and `isGreaterThanOrEqual` compare the global and then the client number and ignore the
  rebase generation (`schema/EventSequenceNumber/client.js:100-106`); `compare` breaks ties by the generation
  (`:30-38`), and so do the cache's sort (`LeaderSyncProcessor.js:592`) and `getEventsSince`'s own bound. A non-empty
  payload raises the leader head (`syncstate.js:166-186, 249, 256-281`): the head after the payload is the last event
  it carries. Today's `makeQueue` already relies on that order; this change inherits it.

## What we build

One change to `dist/leader-thread/LeaderSyncProcessor.js`, in `patches/@livestore__common@0.5.0.patch`, with a comment
beside each changed part that says why and cites livestorejs/livestore#1423, as the patch's other hunks do.

1. **What is passed in.** `make` calls `makePullQueueSet({ dbState, dbEventlog, initialHead: initialSyncState.localHead })`
   instead of `makePullQueueSet` (`:55`). Nothing else in `make` changes.
2. **What `offer` keeps.**
   - An empty `upstream-advance` is neither cached nor sent: the existing short-circuit moves before the caching.
     The floor's first check relies on this (amendment 1). An empty advance's leader head can be the backend's
     generation-0 number for a row the eventlog holds as `rN`: `syncstate.js` sets
     `localHead = max(localHead, newUpstreamHead)`, and `max` returns its second argument on a tie that ignores the
     generation (`client.js:108-110`). Cached, such a head could become a floor that no row equals, and a whole read
     would be refused `eventlog_gap`.
   - Any other payload is cached as today. Its size is its `newEvents` plus its `rollbackEvents` (for a rebase),
     counted as at least 1.
   - When the payload is an `upstream-rebase`, `offer` records its leader head as the newest rebase head. That one
     sequence number is kept for the leader's life, even after the payload is dropped.
   - **The window.** A module constant `KEPT_PAYLOAD_EVENTS = 1000`. After caching, while the cached payloads hold more
     than that many events and the oldest cached entry is not the one just written to, the oldest entry is dropped whole,
     and its key becomes the **floor**: everything at or below the floor has been dropped. The newest payload is never
     dropped by its own offer, so a payload whose events a pull has not yet committed is always in the cache. One payload
     larger than the window is kept alone.
   - **Delivery to registered sessions does not yield** (amendment 1). From writing the payload to the cache to
     handing it to the last registered queue, `offer` takes no `yield*`. It hands each queue the payload with
     `Queue.offerUnsafe`: the queues are unbounded, so only a queue that is shutting down can refuse it, and that
     queue's finalizer removes it from the set anyway. Today's `for (const queue of set) yield* Queue.offer(...)`
     (`:650-651`) can give way to another fiber inside the loop. A `makeQueue` run then would seed the payload and
     add its queue to the set, and the loop, which also visits entries added while it runs, would hand that queue the
     payload a second time: the session stops on `Incoming events must be greater than upstream head`.
3. **What `makeQueue(cursor)` gives.** Comparisons with the floor and the rebase head use `isGreaterThan` and
   `isGreaterThanOrEqual`, which ignore the rebase generation, as `makeQueue` already does.
   - **Within the window** (no floor yet, or the cursor at or above the floor): as today, the cached payloads after the
     cursor, trimmed. A cursor above the leader's head gets nothing seeded, as today.
   - **Older than the window, a rebase since the cursor** (the floor above the cursor, and the newest rebase head above
     the cursor): refused with reason `rebased` (point 5).
   - **Older than the window, no rebase recorded since the cursor:** the leader reads the eventlog's rows `e` with
     `isGreaterThan(e, lower)` and `isGreaterThanOrEqual(floor, e)`, where `lower = max(cursor, initialHead)`, using
     `Eventlog.getEventsSince({ dbEventlog, dbState, since: lower })` and filtering. It then **checks what it read**:
     - the last row read has the floor's global number, client number and rebase generation; and
     - the rows with client number 0 have consecutive global numbers, the first being `lower`'s global number plus 1.

     If both hold, the seed is one `upstream-advance` of those rows, then the cached payloads as today, and the leader
     writes the line `PULL_FROM_EVENTLOG` (point 5). If either fails, the pull is refused with reason `eventlog_gap`.
     The lower bound `initialHead` keeps a cursor below the leader's start served as today: today's cache never held
     events from before this leader started.
   - **Seeding and registering are one synchronous step** (amendment 1). From its first read (the floor, the rebase
     head, the eventlog, the cache) to `set.add(queue)`, `makeQueue` takes no `yield*`. It puts the seed into the new
     queue with `Queue.offerAllUnsafe` and adds the queue to the set right after. Creating the queue and registering
     its finalizer stay before the first read. Today's `yield* Queue.offerAll(...)` (`:633`) can give way to another
     fiber after the seed is computed. Effect yields when a fiber has used its budget of operations
     (`effect` `Scheduler.MaxOpsBeforeYield`, default 2,048). An `offer` run then caches its payload after the read
     and hands it to every queue in the set, but not to the new one, which is not in the set yet: a gap no one notices.
   - **Why the two steps make the join exact.** JavaScript runs one of them at a time, and neither yields inside. So
     every payload is either cached before a `makeQueue` reads, and then is in its seed if its head is above the cursor,
     and was handed only to queues registered earlier; or it is offered after `set.add`, and then is handed to the new
     queue live and is not in its seed. Never both, never neither.
4. **Why this is exactly once.**
   - The dropped payloads all had heads in `(initialHead, floor]` and, in order, carried the events the eventlog held in
     that range when they were offered; each was committed before the next offer.
   - Rows in that range can only have gone by a rebase's rollback, and a rollback deletes a suffix of the eventlog. If
     the rebase was offered, its head is above the cursor and the pull is refused `rebased`. If a pull runs between the
     rollback and the offer (the exception above), and the rollback reached at or below the floor, then the floor's own
     row is gone or replaced: the first check fails and the pull is refused `eventlog_gap`. If the rollback deleted only
     rows above the floor, the read is whole; the cached payloads above the floor still carry the rolled-back events, and
     the rebase that follows live rolls them back, as today.
   - The second check guards the same claim without relying on the suffix argument for global events.
   - So a served seed is the events today's unbounded cache would give, in the same order, each once. The seam
     between the seed and the live payloads is exact by point 3's two synchronous steps.
5. **What is observable.** Two lines, each written by the patch with `console` in the leader's context, as the
   existing patch writes its `console.warn`. Sequence numbers are written as LiveStore's `toString` gives them
   (`e12`, `e12.1r1`); nothing else is written.
   - `[@livestore/common] PULL_FROM_EVENTLOG cursor=<seq> floor=<seq> events=<n>`, with `console.info`, when a pull is
     served from the eventlog. It is how the tests learn the floor and how the browser check proves that path ran.
   - `[@livestore/common] PULL_REFUSED reason=<rebased|eventlog_gap> cursor=<seq> floor=<seq> rebase=<seq or -> last=<seq or ->`,
     with `console.error`, when a pull is refused. `last` is the last row read (for `eventlog_gap`). The pull then fails
     as a defect with the same text. No queue is registered and nothing is sent.
   - Keeping and dropping payloads writes nothing: it happens on every write and decides nothing for any session.
   - In the browser the lines appear in the console of the leader's dedicated worker, which belongs to the tab holding
     the Web Lock. On the server they would go to its standard streams, but the server's one session pulls at boot,
     within the window.
6. **Effects on what exists.**
   - *Rebase payloads.* They are cached, counted and dropped like the others. A session within the window gets them as
     today. One older than the window is refused only when a rebase came after its cursor, or is half-done.
   - *The empty-advance short-circuit.* An empty advance is neither cached nor sent. A session's merge of an empty
     advance changes nothing (`syncstate.js:190-202`), so a new session loses nothing.
   - *The existing patch.* `repairBackendHead` (`make-leader-thread-layer.js`) runs at boot, before the processor offers
     anything; `findDivergencePoint` (`sync/syncstate.js`) is not touched. The two changes do not interact.
7. **How the patch is made.** As the T-162 patches of `@livestore/sqlite-wasm` and `@livestore/wa-sqlite` were made
   (commits `421a123`, `3fd5506`): `pnpm patch @livestore/common@0.5.0`, which opens the currently patched files, then
   the edit of `dist/leader-thread/LeaderSyncProcessor.js` there, then `pnpm patch-commit` on that folder, run offline.
   `patch-commit` writes the whole patch file again, so the new file's diff may come before the existing ones (git
   orders them by path), and it rewrites the lock's hash lines, which the owner allowed for this patch. Nothing else in
   the lock changes.

## Acceptance criteria

Tests run on `packages/lake`'s node adapter in memory (`testing.ts`), whose `events.pull` is the leader's own `pull`
(`adapter-node` `client-session/adapter.js:224`). A test learns the floor from the `PULL_FROM_EVENTLOG` line, read by
a spy on `console.info`, of a probe pull with the root cursor.

### AC-1 · The leader no longer keeps a payload once more than 1,000 later events have been offered

- **Verified by:** a Lake test. It pulls from the leader (`clientSession.leaderThread.events.pull` of the store's
  internals) at the current head, so that the first payload it receives is a **live** payload, the cached object
  itself, not a seeded copy (`LeaderSyncProcessor.js:594-600`). It holds a weak reference to that payload and stops the
  pull. It then writes until at least 1,100 events have been offered, collects garbage (as `SyncStateQueue.test.ts`
  does) and checks the reference. The same test is run once against `main` `3fd5506`'s install, without this change.
- **Passes when:** with the change the payload is collected; without it the test fails because the payload is still
  held. Both results are recorded.
- **Trace:** none expected: no pull in this test is older than the window.

### AC-2 · A session whose cursor is older than the window receives every event after it, exactly once, in order

- **Verified by:** Lake tests.
  1. In memory, write at least 1,500 events. Pull from the leader with each of these cursors: the root, a head taken
     before the writes, a head inside the kept window, the floor, and the current head. Each pull is read until the
     session's upstream head reaches the leader's; then 10 more events are written while each pull is open.
  2. On a store on disk (`onDisk`): write 500 events, close the store, open it again (so the leader starts at
     `initialHead` 500), write at least 1,500 more, and pull with the root cursor and with a head taken before the
     restart.
- **Passes when:** for every cursor, the events received are exactly the eventlog's rows after `max(cursor,
  initialHead)` (as `Eventlog.getEventsSince` reads them on the same store), in the same order, each once. In the
  restarted store that means no event at or below 500, as today. The cursor at the current head receives nothing before
  the 10 live events, and each pull then receives the 10 live events once. Feeding the received payloads to
  `SyncState.merge` from a sync state at the cursor raises no error.
- **Trace:** one `PULL_FROM_EVENTLOG` line for each cursor below the floor, with that cursor, the floor and the
  number of events read from the eventlog. None for the floor, the window or the head. No `PULL_REFUSED` line.

### AC-3 · After a rebase, an older cursor is refused, and a later one is served from the eventlog

- **Verified by:** a Lake test with two devices on LiveStore's mock sync backend (`syncedDevice`).
  - Device A records head H1, writes more than 1,000 events, then goes offline and writes one event while device B
    pushes another. Device A comes back online, and its pull rebases.
  - Device A records head H2 after the rebase, then writes more than 1,000 further events.
  - Device A's leader is pulled with H1, with H2, and with a head inside the window.
- **Passes when:**
  - The pull with H1 fails with a defect, and no payload is received.
  - The pull with H2 is served from the eventlog, passes AC-2's exactness check, and includes the rows whose sync
    metadata the backend confirmed.
  - The pull inside the window is served from the cache.
  - Device A's own session keeps receiving and committing afterwards.
- **Trace:** for H1, `PULL_REFUSED reason=rebased` with cursor H1, the floor and the rebase head. For H2, one
  `PULL_FROM_EVENTLOG` line.

### AC-4 · The server's memory per 1,000 Lake writes falls by the payload cache's share

- **Verified by:** T-162's measurement (the server's own copy over its sync history, 500 warm-up writes, then 10,000
  `Files.record` writes, `--expose-gc`, two collections before each reading, plus `process.memoryUsage().arrayBuffers`).
  - The baseline is `main` `3fd5506` with T-162's steps 1, 2 and 2b. T-162 records 3.98 MiB of heap and 4.95 MiB of RSS
    per 1,000 writes for it.
  - The change is measured on an install from the lock `patch-commit` wrote (`pnpm install --frozen-lockfile`),
    checking that the installed `LeaderSyncProcessor.js` carries the patch's comment.
  - Readings are taken at writes 2,000 and 10,000, after the window is full. The baseline is measured again on the same
    machine in the same session.
- **Passes when:**
  - Heap per 1,000 writes is at most 1.0 MiB with the change.
  - `arrayBuffers` per 1,000 writes is lower with the change than in the baseline.
  - RSS per 1,000 writes is no more than the baseline's plus 1.0 MiB.
  - The 10,000 writes take no more than 10 % longer.
  - All readings of both runs are recorded in the task.
- **Trace:** no `PULL_FROM_EVENTLOG` or `PULL_REFUSED` line in the server's output.

### AC-5 · Tabs opened late, during and after many writes, show every change exactly once

- **Verified by:** in a real browser, on an invented stand started by `docs/development.md`, "Checking a change in the
  running app": a new data directory and a watched folder of invented files with numbered names. The browser is
  installed Chrome, driven by the web app's Playwright with a persistent profile, as that section says.
  - The leader's console is the console of tab 1's dedicated worker, read with Playwright's `page.on("worker")` and that
    worker's `console` event.
  - A tab's cursor is the `initialState.leaderHead` of its store, read in the page from
    `globalThis.__debugLiveStore[<store id>]`'s client session (LiveStore puts every store there,
    `@livestore/livestore` `dist/store/create-store.js:158-160`). Each line is matched to a tab by that cursor.
  - No tab makes a change while a fill runs, so that the browser's leader does not rebase during it.

  **Run A, on a check build, forces the eventlog path.**
  1. The check worktree has its own install from the new lock. In that worktree's installed `LeaderSyncProcessor.js`
     only, `KEPT_PAYLOAD_EVENTS` is set to 1. The file is replaced, not edited in place, since pnpm may link it to its
     store. The web app is then built (`vite build`, served with `WEB_DIR`), or the dev server is started with
     `--force` so that Vite bundles its dependencies again. Before tabs open, the built leader worker is checked to
     carry the `PULL_FROM_EVENTLOG` prefix. Nothing of this build is committed, and the worktree is removed afterwards.
  2. Tab 1 is opened first, so its worker holds the leader. A fill of at least 3,000 files starts.
  3. While the fill runs, tab 3 is opened with its CPU throttled by CDP `Emulation.setCPUThrottlingRate` at rate 20 (a
     Playwright CDP session for that page). With a window of one payload, any two payloads that reach the leader while
     tab 3 boots put its cursor below the floor. If tab 1's worker shows no `PULL_FROM_EVENTLOG` line with tab 3's
     cursor, tab 3 is closed and opened again, at most three times in all, and every attempt is recorded.

  **Run B, on the real build, covers the within-window path.** The same install, with the constant at 1,000.
  1. Tab 1 is opened, and a fill of at least 5,000 files runs to its end.
  2. Tab 2 is opened after the server's history head has stopped changing.

  **In both runs**, when the fill has ended and every tab shows it synced, each tab's set of the fill's names is read
  in the page, from its store's tables, and compared with the server's (its MCP endpoint or its own copy). Then a
  change is made in the last tab opened.
- **Passes when:**
  - Every tab holds exactly the server's set, each name once and none missing.
  - Run A: tab 1's worker shows a `PULL_FROM_EVENTLOG` line whose cursor is tab 3's, within the three attempts.
  - Run B: no such line has tab 2's cursor.
  - No tab and no worker shows `PULL_REFUSED`, another LiveStore error or a shutdown.
  - The change made in the last tab reaches the other tabs and the server.
  - Screenshots of each tab are kept with the task's evidence.
- **Trace:** run A, one `PULL_FROM_EVENTLOG` line per tab whose pull crossed the floor, matched by cursor. Run B,
  none for tab 2.

### AC-6 · Nothing else changes

- **Verified by:** `pnpm check` and `pnpm test` from the root (the lake, server and web suites among them),
  `git diff --stat` of the change, and a comparison of the patch file's diffs before and after, file by file.
- **Passes when:**
  - The check and the suites pass.
  - The diff touches only the files listed under "Scope of change".
  - In the patch file, the diffs of `make-leader-thread-layer.js` and `sync/syncstate.js` have the same content as
    before, wherever they now stand in the file. The new diff is of `dist/leader-thread/LeaderSyncProcessor.js` alone.
  - In `pnpm-lock.yaml`, only lines that carry the common patch's hash differ.
- **Trace:** none.

### AC-7 · A pull made while a rebase's rows are gone but its payload is not yet offered is refused, not served with a gap

- **Verified by:** a Lake test on a node adapter whose databases the test makes itself, through the adapter's
  `testing.overrides.makeLeaderThread` (`adapter-node` `dist/leader-thread-shared.js:16-19`), which returns the same two
  in-memory databases for both calls. This gives the test the leader's eventlog. The test writes more than 1,500
  events and learns the floor. It then deletes eventlog rows the way `rollback` does (`materialize-event.js:138-143`),
  with no rebase offered, and pulls with a cursor below the floor, in three cases:
  1. the rows from some point at or below the floor to the end;
  2. the rows above the floor only;
  3. one row of client number 0 between the cursor and the floor, the rows after it kept (not a suffix).
- **Passes when:**
  - Cases 1 and 3 fail with a defect, and no payload is received.
  - Case 2 is served, and the events received are the remaining rows up to the floor and then the cached payloads
    above it, each once.
  - Without the two checks, case 1 would be served with a gap: this is shown once by running case 1 with the checks
    removed, and recorded.
- **Trace:** cases 1 and 3, `PULL_REFUSED reason=eventlog_gap`, with the cursor, the floor, `rebase=-` and the last
  row read. Case 2, one `PULL_FROM_EVENTLOG` line.

### AC-8 · A pull that joins while payloads are being offered misses none and receives none twice, even when fibers give way at every few operations

- **Verified by:** a Lake test in memory whose whole effect, the store's layer included, runs with Effect's
  `Scheduler.MaxOpsBeforeYield` provided at 3, so the leader's and the test's fibers give way every few operations.
  - One fiber writes continuously, at least 1,500 events in all, so that the window fills and the floor rises.
  - Meanwhile the test starts at least 100 pulls while the writes run. Their cursors are the leader's head at the
    moment, a head inside the window and a head below the floor, in turn.
  - Each pull is read until its session's upstream head reaches the leader's final head.
  - The same test is run 5 times with this amendment's two changes, and 5 times against the patch without them (the
    `yield*` forms of `:633` and `:650-651` restored, for example by the T-162 load hook).
- **Passes when:**
  - With the changes, in every run, every pull receives exactly the eventlog's rows after `max(cursor, initialHead)`,
    in order, each once, as AC-2 states it. Feeding them to `SyncState.merge` from a sync state at the cursor raises
    no error.
  - Without them, at least one of the 5 runs shows a gap or a duplicate. This shows that the test reaches the race.
  - Both sets of results are recorded.
- **Trace:** one `PULL_FROM_EVENTLOG` line for each pull whose cursor was below the floor, matched to it by cursor.
  No `PULL_REFUSED` line: the test makes no rebase.

## Scope of change

- **Changes:**
  - `patches/@livestore__common@0.5.0.patch`: a new diff of `dist/leader-thread/LeaderSyncProcessor.js` only, at the
    call (`:55`) and in `makePullQueueSet`, each change with its comment. The existing diffs keep their content.
  - `pnpm-workspace.yaml`: one sentence in the comment's `@livestore/common` item, saying that the leader keeps a
    window of payloads and reads older ones from its eventlog (livestorejs/livestore#1423).
  - `pnpm-lock.yaml`: only the lines that carry the common patch's hash, which `patch-commit` rewrites. Before this
    change there are nine: the `patchedDependencies` line and eight `@livestore/common` references with `patch_hash=`.
  - New test file(s) in `packages/lake/src` for AC-1, AC-2, AC-3, AC-7 and AC-8.
- **Untouched:** every other `dist/` file of `@livestore/common`; the `.d.ts` files (`makePullQueueSet` is internal);
  every other dependency, its version and its patch, including the `@livestore/sqlite-wasm` and `@livestore/wa-sqlite`
  patches of T-162; the server's and the web app's own code.
- **Keeps working:**
  - Sessions within the window get exactly what they get today.
  - Rebases in live sessions.
  - `repairBackendHead` and the client-only divergence fix.
  - SPEC-116's refusal of a device ahead of the history: that happens at the server's sync endpoint, and a session
    cursor above the leader's head gets nothing seeded, as today.

## Known limits

- **A refused tab stops receiving changes, and the person is not told.** A failed pull ends LiveStore's pulling fiber
  without shutting the session down (`ClientSessionSyncProcessor.js:227-228`). The tab keeps its state and shows
  nothing; only the leader's worker console carries `PULL_REFUSED`, and the session's console the defect. It receives
  nothing more until it is reloaded, which takes a fresh snapshot.
  - The 1,000 events do not make this rare: a tab booting during a fast fill crosses the floor routinely, and is then
    served from the eventlog.
  - The refusal needs a rebase in that interval too: a change made in a tab while the server writes, and while
    another tab is booting. The rebase may be either already offered (`rebased`) or half-done (`eventlog_gap`).
  - Follow-up for the module's backlog, to be recorded by the orchestrator: a refused pull shuts the session down so
    that the page says it stopped syncing. That needs a change in `ClientSessionSyncProcessor.js` and the web app.
    Nobody sees a refusal today, so its frequency cannot be learned by waiting for one.
- **The read from the eventlog is unbounded above.** `getEventsSince` reads every row from the lower bound to the head
  and filters them. The cost is the gap plus the window plus anything newer, read once, synchronously, in the leader. A
  tab that opens during a browser's first sync of a large Lake can make that read large.
- **The window is a constant.** It costs about 5 MiB at T-162's figures (about 4 KiB of `ArrayBuffer` and 1.3 KiB of
  heap per event). There is no setting; AC-5's check build changes it in a throwaway install only.
- **Unchanged upstream gaps.**
  - When the browser's leader tab closes, another tab starts a new leader with an empty cache. A session that had not
    yet taken the old leader's last payloads pulls again with its older cursor and misses them
    (`make-shared-worker.js:35-49`). This change keeps that behaviour: its lower bound `initialHead` serves no event from
    before the new leader started.
- **LiveStore's ordering assumption** (the leader head after a non-empty payload is its last event, and never
  decreases) is inherited.

## Open questions

- [non-blocking] The window's size (1,000 events) is chosen from T-162's memory figures, not from tab boot times. The
  eventlog path is the designed answer for a tab further behind, so the number can be revised without changing the
  rule.

Read on 2026-12-15 by one Opus verifier (2 blocking, 6 should, 5 nits). Changed after that reading:
- the eventlog read is checked against the floor and the global sequence, and a gap is refused (B-1, AC-7 added);
- AC-5 forces the eventlog path with a check build whose window is one payload, under Playwright with installed
  Chrome, with lines matched to tabs by cursor (B-2);
- the range is stated generation-blind, the read's cost is stated, and the ordering claim is corrected (S-1);
- AC-2 checks against `max(cursor, initialHead)` on a restarted store and says how the floor is learned (S-2);
- AC-3 adds a cursor after a rebase followed by more than 1,000 events (S-3);
- the refusal is described honestly, the patch writes its own lines, and a follow-up is named (S-4);
- Trace lines and fixed prefixes are added (S-5);
- how the patch is made, and AC-6 comparing diff content, are stated (S-6);
- AC-4 is set on the `3fd5506` baseline; line references, the memory figure, SPEC-116 and AC-1's live payload are
  fixed (nits).

Reading 2 (Opus, 2026-12-15): ready. Its notes bind the build and the checks as written here:
- Point 4: `clearLocalDatabases` also deletes every row; the checks refuse that case too.
- The second check holds "if any": a range with no rows of client number 0 passes it.
- AC-2: `initialHead` is the head at close, not a count of writes, since one write can emit several events.
- AC-3: H2 is read from the leader once the rebase is done; a session head read earlier would be refused.
- AC-5: confirm the lowered constant reached the run-A bundle (both builds carry the prefix); restore and rebuild
  before run B; attach the worker listener and the CPU throttling before navigating; open tab 2 only after tab 1's
  leader head has stopped changing.
- AC-7: say in the test how case 1 runs with the checks removed.
- AC-4: the `arrayBuffers` drop carries the intent; RSS only must not grow past the baseline plus 1.0 MiB.

**Amendment 1, 2026-12-15 (draft, for a Verifier to read).**
- **Why.** The Opus review of the build (finding MED-1) showed the join between `makeQueue` and `offer` is not exact.
  It was inherited from LiveStore 0.5.0 (`:633-634`, `:650-651`), and the specification had accepted it under "Known
  limits". `makeQueue` yields at `Queue.offerAll` after computing its seed and before `set.add`, so a payload offered
  then is missed: a gap. `offer` yields inside its loop over the registered queues, so a queue registered then gets a
  payload twice: a duplicate, and the session stops. The review's probes of the same shape, with
  `MaxOpsBeforeYield` at 3, gave a gap in 20 of 20 runs and a duplicate in 50 of 50. At the default budget of 2,048
  neither appeared in 6,700 runs. It is rare, but it is in the code this patch changes, and the owner's rule is to fix
  a bug at its root.
- **What changed.**
  - Point 2: delivery does not yield.
  - Point 3: seeding and registering are one synchronous step, and a new bullet explains why the join is exact.
  - Point 4 refers to point 3.
  - AC-8 is added, with its scope line.
  - The "Known limits" bullet on the same fiber scheduling as today is removed.
  - One sentence at the empty-advance rule records that the floor check relies on it (the review's LOW-1).
  - AC-1 to AC-7 and their results stand unchanged. Only AC-8 is new acceptance.
- **Status.** This changes what is built, so by `methodology/08-specification.md` ("Changing a ready
  specification") the specification is `draft` again. T-162 step 3 waits until a Verifier has read the amended lines
  and set `ready`.

Reading 3 (Opus, 2026-12-15), of Amendment 1: ready. Its notes bind the build and AC-8 as written here:
- Point 3's exactly-once argument assumes the cursor is a head the leader has already offered. A local push commits,
  sets the leader's sync state, then offers (`LeaderSyncProcessor.js:187-189`); a cursor read from the sync state in
  that gap could get the payload live with events at or below it. This is inherited from 0.5.0, cannot happen on the
  server, and is out of reach in a browser. AC-8 takes its current-head cursor from a head already offered (the last
  payload an observer pull received), and a failure with that signature ("Incoming events must be greater than
  upstream head") is recorded as the inherited push seam, not as a failure of the amendment.
- AC-8's negative bar: when 5 runs without the changes show neither a gap nor a duplicate, rerun them with
  `MaxOpsBeforeYield` at 1, up to 20 runs (corrected by the build's review: Effect 4.0.4 makes no progress at 1 or 2,
  so 3, the test's own setting, is the lowest that runs; the fallback is the shape probe below); if the race is still not reached, AC-8 is recorded as not proven on the real
  store, not as passed, and the reviewer's shape probes are run against the installed file through a load hook and
  recorded instead. Each failing run says which race it showed (gap or duplicate).
- Point 2: finalizers run in reverse order, so `set.delete` runs before `Queue.shutdown`; a queue still in the set is
  open except while the leader's own scope closes (`Queue.js:347, 420-437, 526-536` for the unbounded queue and the
  unsafe offers).
- AC-8's pulls are raw leader pulls with no session: a pull is done when the last payload it received has the
  leader's final head. The suite keeps one run; the 5 + 5 runs are evidence runs.
