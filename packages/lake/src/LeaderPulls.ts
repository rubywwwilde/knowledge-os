// Pulls from the leader of a Lake's store, as a session makes them, and what the patched LiveStore
// says about them (patches/@livestore__common@0.5.0.patch, `makePullQueueSet`: the leader keeps a
// window of the newest payloads and reads older ones from its eventlog). Exported for tests only,
// like testing.ts: PullWindow.test.ts and PullWindowRebase.test.ts use it.
import { assert, vi } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { IsOfflineError, type MakeSqliteDb, type SqliteDb, type SyncBackend, SyncState } from "@livestore/common"
import { configureConnection, Eventlog } from "@livestore/common/leader-thread"
import { EventSequenceNumber, LiveStoreEvent } from "@livestore/common/schema"
import type { MockSyncBackend } from "@livestore/common/sync"
import { StoreInternalsSymbol } from "@livestore/livestore"
import { Deferred, Effect, Fiber, Layer, Stream, SubscriptionRef } from "effect"
import { Objects } from "./operations/index.ts"
import { Store } from "./Store.ts"
import { eventually, lakeOn, type Provided } from "./testing.ts"

export type Seq = EventSequenceNumber.Client.Composite
export type Databases = { readonly dbEventlog: SqliteDb; readonly dbState: SqliteDb }

export const root: Seq = EventSequenceNumber.Client.ROOT
export const show = (seq: Seq) => EventSequenceNumber.Client.toString(seq)
export const isAfter = EventSequenceNumber.Client.isGreaterThan
export const later = (a: Seq, b: Seq) => EventSequenceNumber.Client.isGreaterThanOrEqual(a, b) ? a : b

// The leader of the store's one session: `events.pull` is the leader's own `pull`.
export const leaderThread = Store.use((store) =>
  Effect.sync(() => store[StoreInternalsSymbol].clientSession.leaderThread)
)

export const leaderHead = Effect.flatMap(leaderThread, (leader) => leader.syncState.get).pipe(
  Effect.map((state) => state.localHead)
)

// Writes until the leader has taken at least `events` more events.
export const writeEvents = (events: number) =>
  Effect.gen(function*() {
    const start = (yield* leaderHead).global
    for (let i = 0; (yield* leaderHead).global - start < events; i++) {
      yield* Objects.create({ name: `written after ${start}, number ${i}` })
    }
  })

// A pull from the leader with `cursor`, kept running in the background. It collects what it receives.
export const startPull = (cursor: Seq) =>
  Effect.gen(function*() {
    const leader = yield* leaderThread
    const payloads: Array<typeof SyncState.PayloadUpstream.Type> = []
    const exit = yield* Effect.forkChild(Effect.exit(
      Stream.runForEach(leader.events.pull({ cursor }), (item) => Effect.sync(() => void payloads.push(item.payload)))
    ))
    const received = () => payloads.flatMap((payload) => payload.newEvents)
    return { payloads, received, exit }
  })

export type Pull = Effect.Success<ReturnType<typeof startPull>>

// Waits until the pull has received up to the leader's head, `head`, or has failed.
export const receivedUp = (pull: Pull, cursor: Seq, head: Seq) =>
  eventually(Effect.sync(() => {
    const last = pull.received().at(-1)?.seqNum ?? cursor
    // The leader's head can carry another rebase generation than its last event does: compare without it.
    return !isAfter(last, head) && !isAfter(head, last)
  })).pipe(Effect.tap((reached) => Effect.sync(() => assert.isTrue(reached, `the pull reached ${show(head)}`))))

// Runs `effect` and returns its result with the lines the patch wrote meanwhile.
export const sayingOfPulls = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.scoped(Effect.gen(function*() {
    const quiet = (method: "info" | "error") =>
      Effect.acquireRelease(
        Effect.sync(() => vi.spyOn(console, method).mockImplementation(() => {})),
        (spy) => Effect.sync(() => spy.mockRestore())
      )
    const info = yield* quiet("info")
    const error = yield* quiet("error")
    const result = yield* effect
    const lines = (spy: typeof info) =>
      spy.mock.calls.map((call) => String(call[0])).filter((line) => line.startsWith("[@livestore/common] PULL_"))
    return { result, fromEventlog: lines(info), refused: lines(error) }
  }))

export const fromEventlogLine = (line: string) => {
  const match = /^\[@livestore\/common\] PULL_FROM_EVENTLOG cursor=(\S+) floor=(\S+) events=(\d+)$/.exec(line)
  assert.isNotNull(match, `a PULL_FROM_EVENTLOG line: ${line}`)
  return { cursor: match![1]!, floor: match![2]!, events: Number(match![3]) }
}

export const refusedLine = (line: string) => {
  const match = /^\[@livestore\/common\] PULL_REFUSED reason=(\S+) cursor=(\S+) floor=(\S+) rebase=(\S+) last=(\S+)$/
    .exec(line)
  assert.isNotNull(match, `a PULL_REFUSED line: ${line}`)
  return { reason: match![1]!, cursor: match![2]!, floor: match![3]!, rebase: match![4]!, last: match![5]! }
}

// The floor of the leader's window, learned as the tests learn it: a probe pull with the root cursor is
// served from the eventlog, and the patch says the floor in its line. `undefined` while nothing was dropped.
export const learnFloor = Effect.gen(function*() {
  const head = yield* leaderHead
  const { fromEventlog } = yield* sayingOfPulls(Effect.gen(function*() {
    const probe = yield* startPull(root)
    yield* receivedUp(probe, root, head)
    yield* Fiber.interrupt(probe.exit)
  }))
  const line = fromEventlog.at(-1)
  return line === undefined ? undefined : EventSequenceNumber.Client.fromString(fromEventlogLine(line).floor)
})

// The eventlog's events after `lower`, from the leader's own databases. `getEventsSince` breaks a tie
// by the rebase generation, as the leader's head can carry another one than its last row does after a
// rebase (a row `e5r1` is after the cursor `e5`); a cursor is compared without it, as `makeQueue` does.
export const eventsAfter = (databases: Databases, lower: Seq) =>
  Eventlog.getEventsSince({ ...databases, since: lower }).filter((event) => isAfter(event.seqNum, lower))

export const rowsAfter = (databases: Databases, lower: Seq) => eventsAfter(databases, lower).map((event) => event.seqNum)

// Feeds payloads to a session's merge, from a sync state at `cursor`; none may be rejected.
export const mergeAll = (cursor: Seq, payloads: ReadonlyArray<typeof SyncState.PayloadUpstream.Type>) =>
  Effect.gen(function*() {
    let syncState = new SyncState.SyncState({ pending: [], upstreamHead: cursor, localHead: cursor })
    for (const payload of payloads) {
      const result = yield* SyncState.merge({
        syncState,
        payload,
        isClientOnlyEvent: () => false,
        isEqualEvent: LiveStoreEvent.Client.isEqualEncoded
      })
      if (result._tag === "reject") return assert.fail("a session's merge rejected a payload")
      syncState = result.newSyncState
    }
  })

// Pulls with `cursor` and checks AC-2 of SPEC-119: the pull gets exactly the eventlog's rows after
// `max(cursor, initialHead)`, each once and in order, then the 10 events written while it is open, each once,
// and a session's merge takes them all. Returns the lines the patch wrote.
export const checkPull = (cursor: Seq, initialHead: Seq, expected: (lower: Seq) => ReadonlyArray<Seq>) =>
  sayingOfPulls(Effect.gen(function*() {
    const lower = later(cursor, initialHead)
    const head = yield* leaderHead
    const pull = yield* startPull(cursor)
    yield* receivedUp(pull, cursor, head)
    assert.deepStrictEqual(
      pull.received().map((event) => show(event.seqNum)),
      later(cursor, head) === cursor ? [] : expected(lower).filter((seq) => !isAfter(seq, head)).map(show),
      `what a pull with ${show(cursor)} gets before the live events`
    )
    yield* writeEvents(10)
    yield* receivedUp(pull, cursor, yield* leaderHead)
    assert.deepStrictEqual(
      pull.received().map((event) => show(event.seqNum)),
      expected(lower).map(show),
      `what a pull with ${show(cursor)} gets`
    )
    yield* mergeAll(cursor, pull.payloads)
    yield* Fiber.interrupt(pull.exit)
  }))

// The Lake in memory with its two databases held by the test, so that it can read the eventlog and change it.
// The adapter asks for the databases twice, once for each kind, and gets the same two
// (adapter-node's `testing.overrides.makeLeaderThread`).
export const databasesOf = Effect.gen(function*() {
  const ready = yield* Deferred.make<Databases>()
  let asked = false
  const overrides = {
    makeLeaderThread: (makeSqliteDb: MakeSqliteDb) => {
      if (asked) return Deferred.await(ready)
      asked = true
      const make = makeSqliteDb({ _tag: "in-memory", configureDb: (db: SqliteDb) => configureConnection(db, { foreignKeys: true }) })
      return Effect.gen(function*() {
        const dbEventlog = yield* make.pipe(Effect.orDie)
        const dbState = yield* make.pipe(Effect.orDie)
        yield* Deferred.succeed(ready, { dbEventlog, dbState })
        return { dbEventlog, dbState }
      })
    }
  }
  return { overrides, databases: Deferred.await(ready) }
})

// A Lake in memory with its databases (`databasesOf`), run as `inMemory` runs one.
export const inMemoryWithDatabases = <A, E>(test: (databases: Databases) => Effect.Effect<A, E, Provided>) =>
  Effect.gen(function*() {
    const { overrides, databases } = yield* databasesOf
    const adapter = makeAdapter({ storage: { type: "in-memory" }, testing: { overrides } })
    return yield* Effect.flatMap(databases, test).pipe(Effect.provide(lakeOn(adapter)))
  })

// A device on `backend` that can go offline, as `syncedDevice` makes one (testing.ts), with the databases of
// its leader held by the test (`databasesOf`).
export const syncedDeviceWithDatabases = Effect.fnUntraced(function*(backend: MockSyncBackend, clientId: string) {
  const { overrides, databases } = yield* databasesOf
  const online = yield* SubscriptionRef.make(true)
  const untilOnline = SubscriptionRef.changes(online).pipe(Stream.filter((up) => up), Stream.runHead)
  const connection = (sync: SyncBackend.SyncBackend): SyncBackend.SyncBackend => ({
    ...sync,
    isConnected: online,
    connect: Effect.void,
    push: (batch) =>
      Effect.flatMap(
        SubscriptionRef.get(online),
        (up) => up ? sync.push(batch) : Effect.fail(new IsOfflineError({ cause: "offline" }))
      ),
    pull: (cursor, options) => sync.pull(cursor, options).pipe(Stream.tap(() => untilOnline))
  })
  const adapter = makeAdapter({
    storage: { type: "in-memory" },
    clientId,
    sync: { backend: () => Effect.map(backend.makeSyncBackend, connection), onSyncError: "shutdown" },
    testing: { overrides }
  })
  const context = yield* Layer.build(lakeOn(adapter))
  return {
    run: <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.provideContext(effect, context),
    online: (up: boolean) => SubscriptionRef.set(online, up),
    databases: yield* databases
  }
})
