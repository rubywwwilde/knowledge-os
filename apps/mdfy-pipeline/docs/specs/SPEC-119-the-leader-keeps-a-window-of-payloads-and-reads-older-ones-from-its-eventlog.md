---
id: SPEC-119
title: The leader keeps a window of recent payloads and serves an older cursor from its eventlog
roadmap: R-05
status: draft
created: 2026-12-15
updated: 2026-12-15
---

Task [T-162](../../tasks/active/T-162-the-servers-memory-stops-growing-with-every-lake-write.md), step 3. The owner chose
to fix the third holder of memory by a patch to `@livestore/common`, appended to the existing patch, once this
specification passes one reading. The product session asked for proof in a real browser that a tab opened late, after
many writes, misses no event.

## The current state

All references are to `@livestore/common` 0.5.0 `dist/` as installed (already patched by
`patches/@livestore__common@0.5.0.patch`), unless another package is named.

- **The cache.** The leader's `makePullQueueSet` (`leader-thread/LeaderSyncProcessor.js:576-658`) keeps every payload
  it offers to sessions in `cachedPayloads`, a `Map` keyed by the leader head after the payload, and never removes one
  (the source says so at `:578`; upstream livestorejs/livestore#1423, open, unanswered; upstream `main` is unchanged).
  Payloads are offered after a local push (`:189`), a pull that rebased (`:270`) and a pull that advanced (`:283`).
  An empty `upstream-advance` (a pull that only confirmed pending events, which happens after every write the server's
  copy pushes) is cached too, though it is sent to no live session (`:646-648`).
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
    nobody reads the cache: on the server it is pure growth (about 4 KiB of heap and as much outside it per write,
    T-162's measurement).
  - *Browser.* `apps/web/src/lake/runtime.ts:44` uses `adapter-web`'s persisted adapter with a shared worker. The tab
    holding the Web Lock `livestore-tab-lock-<store>` starts the leader in its own dedicated worker and hands it to the
    shared worker; every tab reaches the leader through the shared worker
    (`adapter-web` `dist/web-worker/client-session/persisted-adapter.js:126-171`,
    `dist/web-worker/shared-worker/make-shared-worker.js:80-130`). A tab's snapshot is read straight from the state
    database in OPFS (the fast path, `persisted-adapter.js:102-112`), or else exported by the leader
    (`:203-210`, `leader-worker/make-leader-worker.js:166-174`); its cursor is that snapshot's state head (`:216-218`).
    The tab then loads, connects through the shared worker and pulls (`make-leader-worker.js:175-178`).
- **How far behind a cursor can be.** In the browser, by every event the leader applied between the tab's snapshot and
  its pull reaching the leader. Nothing bounds that by count: it is the tab's boot time times the rate of change, and a
  throttled background tab boots slowly. A tab opened *late* takes a recent snapshot; the gap is only what arrives while
  it boots. No leader-side rule can know about a tab between its snapshot and its pull (the fast path does not go
  through the leader), so any bound on the cache needs a safe answer for a cursor older than what is kept.
- **A gap is silent.** A session accepts an `upstream-advance` whose first event is merely greater than its upstream
  head (`sync/syncstate.js:211-214`); it does not check that it follows on. A missing event is never noticed. A
  repeated one is: `Incoming events must be greater than upstream head` (`:213`) shuts the session down
  (`ClientSessionSyncProcessor.js:227`).
- **What the eventlog can stand in for.** Every event the leader materializes goes into its eventlog in the same batch
  as the payload that carries it (`LeaderSyncProcessor.js:184-191`, `:295-302`), and the eventlog holds one line of
  history: a rebase deletes the rows it rolls back (`leader-thread/materialize-event.js:115-142`). So the events of the
  advances the leader offered after a point are exactly the eventlog's rows after it, *unless a rebase came after that
  point*: the rows the session saw may have been rolled back and replaced, and the session needs the rebase's
  `rollbackEvents`, which the eventlog no longer has. `Eventlog.getEventsSince` (`leader-thread/eventlog.js:30-69`)
  already reads the rows after a sequence number as `EncodedWithMeta`, sorted.
- **Offers and commits are serialised.** A local push materializes and then offers; a pull offers and then
  materializes (`:283`, `:301`); both hold `localPushBackendPullMutex`. So when a payload is offered, every earlier
  payload's events are committed to the eventlog.
- Sequence numbers compare by global then client number, ignoring the rebase generation
  (`schema/EventSequenceNumber/client.js:100-106`); the leader head after each payload does not decrease. Today's
  `makeQueue` already relies on that order; this change inherits it.

## What we build

One change to `dist/leader-thread/LeaderSyncProcessor.js`, appended to `patches/@livestore__common@0.5.0.patch`,
with a comment beside it that says why and cites livestorejs/livestore#1423, as the patch's other hunks do.

1. **What is passed in.** `make` calls `makePullQueueSet({ dbState, dbEventlog, initialHead: initialSyncState.localHead })`
   instead of `makePullQueueSet` (`:55`). Nothing else in `make` changes.
2. **What `offer` keeps.**
   - An empty `upstream-advance` is not cached. It is still not sent to live sessions, as today.
   - Any other payload is cached as today. Its size is its `newEvents` plus its `rollbackEvents` (for a rebase),
     counted as at least 1.
   - When the payload is an `upstream-rebase`, `offer` records its leader head as the newest rebase head. That one
     sequence number is kept for the leader's life, even after the payload is dropped.
   - **The window.** After caching, while the cached payloads hold more than **1,000 events** and the oldest cached entry is
     not the one just written to, the oldest entry is dropped whole, and its key becomes the **floor**: everything at or
     below the floor has been dropped. The newest payload is never dropped by its own offer, so a payload whose events
     a pull has not yet committed is always in the cache. One payload larger than the window is kept alone.
   - Delivery to registered sessions is unchanged.
3. **What `makeQueue(cursor)` gives.**
   - **Within the window** (no floor yet, or the cursor at or above the floor): as today, the cached payloads after the
     cursor, trimmed.
   - **Older than the window, no rebase since the cursor** (the floor above the cursor, and no rebase head above it): first
     one `upstream-advance` of the eventlog's events after `max(cursor, initialHead)` and at or below the floor, read by
     `Eventlog.getEventsSince` and filtered to that range (left out when empty), then the cached payloads as today.
     The lower bound keeps a cursor below the leader's start served as today: today's cache never held events from
     before this leader started.
   - **Older than the window, a rebase since the cursor** (the floor above the cursor and the newest rebase head above
     it): the pull fails as a defect whose message says that the session's cursor is older than the payloads the leader
     keeps and the history was rebased since, with the cursor, the floor and the rebase head. No queue is registered and
     nothing is sent: the eventlog cannot stand in for the rebase.
   - `makeQueue` stays free of asynchronous steps between reading the cache or the eventlog and registering the queue,
     as today.
4. **Why this is exactly once.** The dropped payloads all had heads in `(initialHead, floor]` and carried, in order,
   the events the eventlog now holds in that range, because no rebase removed any since the cursor. They are committed
   (point "Offers and commits are serialised"). The kept payloads begin after the floor. So the seed is the same events
   today's unbounded cache would give, in the same order, each once.
5. **What is observable.**
   - Keeping and dropping payloads logs nothing: it happens on every write and decides nothing for any session.
   - A pull served from the eventlog writes one `console.info` line in the leader's context, the way the existing patch
     uses `console.warn`, with counts and sequence numbers only: the cursor, the floor and the number of events read.
     It is rare, and it is how the browser check proves that path ran. In the browser it appears in the console of the
     tab whose worker holds the leader.
   - A refused pull is a defect with the message of point 3. LiveStore logs it in the leader and in the session.
   - Nothing reaches the server's own log: the server's one session pulls at boot, within the window.
6. **Effects on what exists.**
   - *Rebase payloads.* They are cached, counted and dropped like the others. A session within the window gets them as
     today. One older than the window is refused only when a rebase came after its cursor.
   - *The empty-advance short-circuit.* It moves before the caching, so an empty advance is neither cached nor sent.
     A session's merge of an empty advance changes nothing (`syncstate.js:190-202`), so a new session loses nothing.
   - *The existing patch.* `repairBackendHead` (`make-leader-thread-layer.js`) runs at boot, before the processor offers
     anything; `findDivergencePoint` (`sync/syncstate.js`) is not touched. The new hunks are in another file. The two
     changes do not interact.

## Acceptance criteria

### AC-1 · The leader no longer keeps a payload once more than 1,000 later events have been offered

- **Verified by:** a Lake test on the node adapter in memory (`packages/lake`'s `inMemory`). It pulls from the leader
  (`clientSession.leaderThread.events.pull` of the store's internals) at the current head, holds a weak reference to the
  first payload it receives, and stops that pull. It then writes until at least 1,100 events have been offered, collects
  garbage (as `SyncStateQueue.test.ts` does) and checks the reference. The same test is run once against the installed
  `@livestore/common` without this change.
- **Passes when:** with the change the payload is collected; without it the test fails because the payload is still
  held. Both results are recorded.

### AC-2 · A session whose cursor is older than the window receives every event after it, exactly once, in order

- **Verified by:** Lake tests on the node adapter in memory: write at least 1,500 events; pull from the leader with each
  of these cursors: the root, a head taken before the writes, a head inside the kept window, a head at the floor, and the
  current head. A pull is read until the session's upstream head reaches the leader's. A test then writes 10 more
  events while each pull is open.
- **Passes when:** for every cursor, the events received are exactly the eventlog's rows after the cursor (as
  `Eventlog.getEventsSince` reads them on the same store), in the same order, each once; the cursor at the current head
  receives nothing before the 10 live events; each pull then receives the 10 live events once. Feeding the received
  payloads to `SyncState.merge` from a sync state at the cursor raises no error.

### AC-3 · A cursor older than the window is refused, not served, when the leader rebased since

- **Verified by:** a Lake test with two devices on LiveStore's mock sync backend (`syncedDevice`). Device A records its
  head, writes more than 1,000 events, then goes offline and writes one event while device B pushes another. Device A
  comes back online and its pull rebases. Device A's leader is then pulled with the recorded head, and, separately, with
  a head taken after the rebase.
- **Passes when:** the first pull fails with a defect whose message names the cursor, the floor and the rebase head,
  and no payload is received; the second is served and passes AC-2's exactness check; device A's own session keeps
  receiving and committing afterwards.

### AC-4 · The server's memory per 1,000 Lake writes falls by the payload cache's share

- **Verified by:** T-162's measurement (the server's own copy over its sync history, 500 warm-up writes, then 10,000
  `Files.record` writes, `--expose-gc`, two collections before each reading). It runs once on an install from the
  regenerated lock (`pnpm install --frozen-lockfile`, checking that the installed `LeaderSyncProcessor.js` carries the
  patch's comment), and once on the same install with only this hunk reverted, which the T-162 hook can load. Readings
  are taken at writes 2,000 and 10,000, after the window is full.
- **Passes when:** heap per 1,000 writes is at least 3.0 MiB lower with the change than without it (T-162 measured
  4.0 → 0.4 MiB with the other two fixes); RSS per 1,000 writes is at least 4 MiB lower; the 10,000 writes take no more
  than 10 % longer. All readings and both installs are recorded in the task.

### AC-5 · A tab opened late, during and after many writes, shows every change exactly once

- **Verified by:** in a real browser, on an invented stand started by `docs/development.md`, "Checking a change in the
  running app", with the web app built from the change:
  1. Tab 1 is opened first (its worker holds the leader). The server makes at least 5,000 Lake writes of invented
     objects or files with numbered names, for example files placed in a watched folder, as the volume run does.
  2. Tab 2 is opened after the writes end. Tab 3 is opened while a second fill of at least 3,000 writes is running,
     with its CPU throttled (DevTools, or CDP `Emulation.setCPUThrottlingRate`, rate 20 or more), so that its boot spans
     more than 1,000 events. If tab 1's console shows no eventlog line for tab 3's pull, the step is repeated with a
     higher rate, and every attempt is recorded.
  3. When the fill ends and every tab shows it synced, each tab's set of the fill's names is read in the tab (the app's
     list, or the store's tables from the page's console) and compared with the server's (its MCP endpoint or its own
     copy).
- **Passes when:** every tab holds exactly the server's set, each name once and none missing; tab 1's console shows
  one eventlog line for tab 3's pull and none for tab 2's; no tab's console shows a LiveStore error or a shutdown;
  a change made in tab 3 afterwards reaches tabs 1 and 2 and the server.

### AC-6 · Nothing else changes

- **Verified by:** `pnpm check` and `pnpm test` from the root (the lake, server and web suites among them), and
  `git diff --stat` of the change.
- **Passes when:** the check and the suites pass. The diff touches only the files listed under "Scope of change". The
  patch's new hunks are in `dist/leader-thread/LeaderSyncProcessor.js` alone. The existing hunks are byte for byte
  the same.

## Scope of change

- **Changes:**
  - `patches/@livestore__common@0.5.0.patch`: new hunks in `dist/leader-thread/LeaderSyncProcessor.js` only, at the
    call (`:55`) and in `makePullQueueSet`, each with its comment.
  - `pnpm-workspace.yaml`: one sentence in the comment's `@livestore/common` item, saying that the leader keeps a
    window of payloads and reads older ones from its eventlog (livestorejs/livestore#1423).
  - `pnpm-lock.yaml`: only the lines that carry the common patch's hash: its `patchedDependencies` line and the eight
    `@livestore/common` references with `patch_hash=`, nine lines today. The lock is regenerated by the owner's step
    (`apps/mdfy-pipeline/AGENTS.md`, Q-042); agents then install with `--frozen-lockfile`.
  - New test file(s) in `packages/lake/src` for AC-1 to AC-3.
- **Untouched:** every other `dist/` file of `@livestore/common` and the patch's existing hunks; the `.d.ts` files
  (`makePullQueueSet` is internal); every other dependency, its version and any other patch, including the separate
  `@livestore/sqlite-wasm` patch of T-162 step 2; the server's and the web app's own code.
- **Keeps working:** sessions within the window get exactly what they get today; rebases in live sessions;
  `repairBackendHead` and the client-only divergence fix; SPEC-116's refusal of a device ahead of the history.

## Known limits

- **A refused tab stops receiving changes.** A failed pull ends LiveStore's pulling fiber without shutting the session
  down (`ClientSessionSyncProcessor.js:227`). So a tab refused by AC-3's rule keeps its state, says so only in the
  console, and receives nothing more until it is reloaded, which takes a fresh snapshot. It needs more than 1,000 events
  to arrive while a tab boots *and* a rebase in that time. Making the session shut down instead would need a second
  change, in the session; it is left out.
- **The window is a constant.** 1,000 events is about 8 MiB at T-162's figures; there is no setting.
- **Unchanged upstream gaps.** When the browser's leader tab closes, another tab starts a new leader with an empty
  cache; a session that had not yet taken the old leader's last payloads pulls again with its older cursor and misses
  them (`make-shared-worker.js:35-49`). This change keeps that behaviour: its lower bound `initialHead` serves no event
  from before the new leader started. `makeQueue` reads and registers without an asynchronous step, as today, but in
  the same fiber-scheduling conditions as today.
- The ordering assumption above (the leader head never decreases) is LiveStore's own.

## Open questions

- [non-blocking] Should the refusal of AC-3 also shut the session down, so that the page says it stopped syncing?
  That is a change in `ClientSessionSyncProcessor.js` and the web app's message. It is left to a later step, if the
  refusal is ever seen.
- [non-blocking] The window's size (1,000 events) is chosen from T-162's figures, not measured for the browser. AC-5
  shows whether a throttled boot reaches past it; the number can be revised without changing the rule.
