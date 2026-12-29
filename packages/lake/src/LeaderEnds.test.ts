// A browser's tabs share one leader, which runs in one of them. When that tab is closed, reloaded or crashes, another starts
// the next leader on what is on disk, and the tabs go on with it (patches/@livestore__common@0.5.0.patch, `makeRebases`,
// `makeQueue` and ClientSessionSyncProcessor.js, `pushAgain`). What the last leader had saved and not told, and what a tab had
// sent it and got no answer to, must reach every tab and the backend, each once. In LiveStore 0.5 the tab lacked those objects
// until it was reloaded, and a change on its way kept that change and every later one in the tab's memory, without a word.
//
// Here the leading tab is a store on disk (`syncedDevice`), and the other tab a store whose leader is the first one's. What
// passes between them can be held back, as a tab does that is busy.
import { NodeCrypto, NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it, vi } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { LiveStoreEvent, State, SystemTables } from "@livestore/common/schema"
import { makeMockSyncBackend, type MockSyncBackend } from "@livestore/common/sync"
import { StoreInternalsSymbol } from "@livestore/livestore"
import { Deferred, Effect, Exit, FileSystem, Layer, Schema, Scope, Stream, SubscriptionRef } from "effect"
import { leaderThread } from "./LeaderPulls.ts"
import * as LakeStore from "./LakeStore.ts"
import { Objects } from "./operations/index.ts"
import { makeLakeSchema } from "./Schema.ts"
import { Store } from "./Store.ts"
import { allRows, eventually, has, type OnDevice, type Provided, settled, storeFile, syncedDevice, timesCreated, webApp } from "./testing.ts"

const services = Layer.merge(NodeFileSystem.layer, NodePath.layer)

// Each tab has a client document, as the web app has the state of its screen: its events stay in the browser, among the others.
const note = State.SQLite.clientDocument({ name: "note", schema: Schema.Struct({ text: Schema.String }), default: { value: { text: "" } } })
const schema = makeLakeSchema({ note })
const click = (on: OnDevice, text: string) => on(LakeStore.LakeStore.use((store) => Effect.sync(() => store.setDocument(note.set({ text }, "a tab")))))
type LeaderThread = Effect.Success<typeof leaderThread>
interface Leader {
  readonly thread: LeaderThread
  readonly ended: Deferred.Deferred<void>
}

// How the tabs' pull ends with its leader: as the web adapter's shared worker ends it, or interrupted.
type Ending = "ends" | "is interrupted"

const browser = (backend: MockSyncBackend, ending: Ending = "ends") =>
  Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-leader-ends-" })
    const leader = yield* SubscriptionRef.make<Leader | undefined>(undefined)
    // While they are false, what the leader tells the tab and what the tab sends it waits, and is lost with the leader.
    const told = yield* SubscriptionRef.make(true)
    const sent = yield* SubscriptionRef.make(true)
    // While it is false, the tab gets no answer to what it sent.
    const answered = yield* SubscriptionRef.make(true)
    // While it is true, the tab can't take in what it is told.
    let spoiled = false
    const until = <A>(ref: SubscriptionRef.SubscriptionRef<A>, holds: (value: A) => boolean) =>
      SubscriptionRef.changes(ref).pipe(Stream.filter(holds), Stream.runHead, Effect.asVoid)
    const now = Effect.andThen(until(leader, (value) => value !== undefined), Effect.map(SubscriptionRef.get(leader), (value) => value!))

    const leadFrom = Effect.fnUntraced(function*(online: boolean) {
      const scope = yield* Scope.make()
      const device = yield* syncedDevice(backend, "laptop", { dir, online, schema }).pipe(Scope.provide(scope))
      const ended = yield* Deferred.make<void>()
      yield* SubscriptionRef.set(leader, { thread: yield* device.run(leaderThread), ended })
      const end = Effect.gen(function*() {
        yield* SubscriptionRef.set(leader, undefined)
        yield* Deferred.succeed(ended, undefined)
        yield* Scope.close(scope, Exit.void)
        yield* SubscriptionRef.set(told, true)
        yield* SubscriptionRef.set(sent, true)
      })
      yield* Effect.addFinalizer(() => Scope.close(scope, Exit.void))
      return { ...device, end }
    })

    const pull: LeaderThread["events"]["pull"] = ({ cursor }) =>
      Stream.unwrap(Effect.map(now, ({ ended, thread }) => {
        const items = thread.events.pull({ cursor }).pipe(
          Stream.tap(() => until(told, (value) => value)),
          Stream.map((item) => {
            if (!spoiled || item.payload._tag !== "upstream-advance") return item
            return { payload: { ...item.payload, newEvents: item.payload.newEvents.map((event) => new LiveStoreEvent.Client.EncodedWithMeta({ ...event, args: {} })) } }
          })
        )
        return ending === "is interrupted"
          ? items.pipe(Stream.interruptWhen(Deferred.await(ended)))
          : Stream.merge(items, Stream.unwrap(Effect.as(Deferred.await(ended), Stream.empty)), { haltStrategy: "either" })
      }))
    const pushes: Array<{ readonly size: number; answer?: string }> = []
    // A push that was posted goes its own way: its sender can only stop waiting for the answer.
    const push: LeaderThread["events"]["push"] = (batch) =>
      Effect.gen(function*() {
        const { ended, thread } = yield* now
        const asked: (typeof pushes)[number] = { size: batch.length }
        const answer = yield* Deferred.make<Effect.Success<ReturnType<typeof thread.events.push>>, Effect.Error<ReturnType<typeof thread.events.push>>>()
        pushes.push(asked)
        yield* Effect.forkDetach(Effect.gen(function*() {
          yield* until(sent, (value) => value)
          if (Deferred.isDoneUnsafe(ended)) return
          const exit = yield* Effect.exit(thread.events.push(batch))
          asked.answer = Exit.isSuccess(exit) ? "taken" : String(exit.cause)
          yield* until(answered, (value) => value)
          yield* Deferred.done(answer, exit)
        }))
        return yield* Deferred.await(answer)
      })
    const adapter = makeAdapter({
      storage: { type: "in-memory" },
      clientId: "laptop",
      sessionId: "second",
      testing: { overrides: { clientSession: { leaderThreadProxy: (own) => ({ ...own, events: { ...own.events, pull, push } }) } } }
    })
    const tab = LakeStore.layer(adapter, { durability: "local", builtIns: "receive", schema }).pipe(
      Layer.provideMerge(NodeCrypto.layer),
      Layer.merge(webApp)
    )
    const open = Effect.map(Layer.build(tab), (context) => <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.provideContext(effect, context))
    return {
      dir,
      lead: leadFrom(true),
      leadOffline: leadFrom(false),
      open,
      tell: (on: boolean) => SubscriptionRef.set(told, on),
      send: (on: boolean) => SubscriptionRef.set(sent, on),
      answer: (on: boolean) => SubscriptionRef.set(answered, on),
      spoil: () => { spoiled = true },
      pushes
    }
  })

const pendingOf = (on: OnDevice) =>
  on(Store.use((store) => Effect.map(store[StoreInternalsSymbol].syncProcessor.syncState, (state) => state.pending)))
// The tab was told everything its leader has.
const toldAll = (tab: OnDevice, leader: OnDevice) =>
  eventually(Effect.map(
    Effect.all([
      tab(Store.use((store) => store[StoreInternalsSymbol].syncProcessor.syncState)),
      leader(Effect.flatMap(leaderThread, (thread) => thread.syncState.get))
    ]),
    ([mine, theirs]) => mine.pending.length === 0 && mine.upstreamHead.global === theirs.localHead.global && mine.upstreamHead.client === theirs.localHead.client
  ))
const headOf = (on: OnDevice) => on(Effect.flatMap(leaderThread, (leader) => Effect.map(leader.syncState.get, (state) => state.localHead.global)))
const rows = (on: OnDevice) => Effect.map(on(allRows), (all) => JSON.stringify(all))
const same = (a: OnDevice, b: OnDevice) => eventually(Effect.map(Effect.all([rows(a), rows(b)]), ([mine, theirs]) => mine === theirs))
const create = (on: OnDevice, name: string) => on(Objects.create({ name }))
const isStopped = (on: OnDevice) => on(Effect.map(LakeStore.LakeStore, (lake) => lake.isStopped()))

// The tab goes on: nothing of it waits, it shows what its leader shows, a later change arrives, and each change was made once.
const goesOn = Effect.fnUntraced(function*(dir: string, tab: OnDevice, leader: OnDevice, phone: OnDevice, made: ReadonlyArray<string>) {
  assert.isFalse(yield* isStopped(tab), "the tab runs")
  const later = yield* create(tab, "made later")
  yield* eventually(has(phone, later.id))
  yield* eventually(Effect.map(pendingOf(tab), (pending) => pending.length === 0))
  yield* settled(leader)
  yield* same(tab, leader)
  yield* same(phone, leader)
  for (const name of [...made, "made later"]) assert.strictEqual(yield* timesCreated(dir, name), 1, name)
  // The next leader, of whatever version, goes on only from events that are linked under the generation they are saved with.
  const unlinked = yield* Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (file) =>
    file.prepare(`SELECT event.seqNumGlobal, event.seqNumClient FROM eventlog AS event JOIN eventlog AS parent
      ON parent.seqNumGlobal = event.parentSeqNumGlobal AND parent.seqNumClient = event.parentSeqNumClient
      WHERE event.seqNumClient > 0 AND event.parentSeqNumRebaseGeneration <> parent.seqNumRebaseGeneration`).all().length))
  assert.strictEqual(unlinked, 0)
})

const started = Effect.fnUntraced(function*(ending?: Ending) {
  // The library says in the log that it stops, and what it reads for a tab that is behind.
  for (const method of ["info", "error"] as const) {
    yield* Effect.acquireRelease(Effect.sync(() => vi.spyOn(console, method).mockImplementation(() => {})), (spy) => Effect.sync(() => spy.mockRestore()))
  }
  const backend = yield* makeMockSyncBackend({ startConnected: true })
  const phone = yield* syncedDevice(backend, "phone")
  const tabs = yield* browser(backend, ending)
  const first = yield* tabs.lead
  const tab = yield* tabs.open
  // Each made the built-in objects, so one of them puts its own on top of the other's: that is over once both have the same.
  yield* settled(phone.run)
  yield* same(phone.run, first.run)
  yield* settled(first.run)
  yield* toldAll(tab, first.run)
  return { ...tabs, phone, first, tab }
})

const running = { timeout: 60_000 }

describe("The next leader of a browser's tabs", () => {
  for (const ending of ["ends", "is interrupted"] as const) {
    it.live(`tells a tab what the last one saved and didn't tell (the pull ${ending})`, () =>
      Effect.gen(function*() {
        const { dir, first, lead, phone, tab, tell } = yield* started(ending)
        yield* tell(false)
        const at = yield* headOf(first.run)
        for (let i = 0; i < 40; i++) yield* create(phone.run, `from the phone ${i}`)
        yield* eventually(Effect.map(headOf(first.run), (head) => head >= at + 40))
        yield* settled(phone.run)
        yield* first.end
        const next = yield* lead
        yield* same(tab, next.run)
        yield* goesOn(dir, tab, next.run, phone.run, [])
      }).pipe(Effect.scoped, Effect.provide(services)), running)
  }

  // Both kinds of the tab's own change: one the tab was told of, and one that the leader took without a word.
  it.live("tells a tab of a rebase too, with the tab's own changes under their new numbers", () =>
    Effect.gen(function*() {
      const { dir, first, lead, phone, tab, tell } = yield* started()
      yield* first.online(false)
      const at = yield* headOf(first.run)
      yield* create(tab, "told")
      yield* eventually(Effect.map(pendingOf(tab), (pending) => pending.length === 0))
      const between = yield* headOf(first.run)
      yield* tell(false)
      yield* create(tab, "taken without a word")
      yield* eventually(Effect.map(headOf(first.run), (head) => head > between && head - between === between - at))
      for (let i = 0; i < 5; i++) yield* create(phone.run, `from the phone ${i}`)
      yield* settled(phone.run)
      yield* first.online(true)
      // The leader puts both on top of the phone's, saves and sends them. The tab knows nothing of it.
      yield* settled(first.run)
      assert.isAbove((yield* pendingOf(tab)).length, 0)
      yield* first.end
      const next = yield* lead
      yield* goesOn(dir, tab, next.run, phone.run, ["told", "taken without a word"])
    }).pipe(Effect.scoped, Effect.provide(services)), running)

  it.live("gets a change that was on its way to the last one, and the later ones", () =>
    Effect.gen(function*() {
      const { dir, first, lead, phone, pushes, send, tab } = yield* started()
      yield* send(false)
      const before = pushes.length
      yield* create(tab, "on its way")
      yield* eventually(Effect.sync(() => pushes.length > before))
      yield* create(tab, "after it")
      yield* first.end
      const next = yield* lead
      yield* goesOn(dir, tab, next.run, phone.run, ["on its way", "after it"])
    }).pipe(Effect.scoped, Effect.provide(services)), running)

  // The first change was saved by the last leader, the second wasn't. The tab sends both, before it is told anything, and is
  // refused because of the first; then it is told of the first alone, and nothing else comes that would renumber the second.
  it.live("gets the rest of a batch of which the last one saved the first part", () =>
    Effect.gen(function*() {
      const { dir, first, lead, phone, pushes, send, tab, tell } = yield* started()
      yield* tell(false)
      const at = yield* headOf(first.run)
      yield* create(tab, "saved")
      yield* eventually(Effect.map(headOf(first.run), (head) => head > at))
      yield* settled(phone.run)
      yield* send(false)
      yield* create(tab, "not saved")
      const before = pushes.length
      yield* first.end
      yield* tell(false)
      const next = yield* lead
      yield* eventually(Effect.sync(() => pushes.slice(before).some(({ answer }) => answer?.includes("LeaderAheadError") === true)))
      yield* tell(true)
      yield* goesOn(dir, tab, next.run, phone.run, ["saved", "not saved"])
    }).pipe(Effect.scoped, Effect.provide(services)), running)

  // A client-only event has no synced number of its own, so the leader takes a tab's change after one that the tab doesn't know of.
  it.live("tells a tab of its own changes that the last one saved among another tab's clicks, and gets each once", () =>
    Effect.gen(function*() {
      const { dir, first, lead, phone, tab, tell } = yield* started()
      yield* tell(false)
      const saved = (count: number) => Effect.andThen(eventually(Effect.map(headOf(first.run), (head) => head === at + count)), settled(first.run))
      const at = yield* headOf(first.run)
      yield* click(first.run, "before the first")
      yield* create(tab, "after a click")
      yield* saved(1)
      yield* click(first.run, "between the two")
      yield* create(tab, "after another")
      yield* saved(2)
      assert.strictEqual((yield* pendingOf(tab)).length, 2)
      yield* first.end
      const next = yield* lead
      yield* goesOn(dir, tab, next.run, phone.run, ["after a click", "after another"])
    }).pipe(Effect.scoped, Effect.provide(services)), running)

  it.live("tells a tab of the first of its two changes, saved after another tab's click, and gets the second", () =>
    Effect.gen(function*() {
      const { dir, first, leadOffline, phone, send, tab, tell } = yield* started()
      yield* first.online(false)
      yield* tell(false)
      const at = yield* headOf(first.run)
      yield* click(first.run, "in the leading tab")
      yield* create(tab, "saved")
      yield* eventually(Effect.map(headOf(first.run), (head) => head === at + 1))
      yield* send(false)
      yield* click(tab, "not saved")
      yield* first.end
      const next = yield* leadOffline
      yield* eventually(Effect.map(pendingOf(tab), (pending) => pending.length === 0))
      yield* next.online(true)
      yield* goesOn(dir, tab, next.run, phone.run, ["saved"])
    }).pipe(Effect.scoped, Effect.provide(services)), running)

  // Each step of a merge puts all of the tab's changes on top again, so many steps would hold the page up for long.
  it.live("tells a tab with many changes of its own of many changes and clicks of another in few steps", () =>
    Effect.gen(function*() {
      const { dir, first, lead, phone, send, tab, tell } = yield* started()
      yield* tell(false)
      yield* send(false)
      const mine = Array.from({ length: 60 }, (_, i) => `mine ${i}`)
      for (const name of mine) yield* create(tab, name)
      for (let i = 0; i < 60; i++) {
        yield* create(first.run, `in the leading tab ${i}`)
        yield* click(first.run, `after ${i}`)
      }
      const processor = yield* tab(Effect.map(Store, (store) => store[StoreInternalsSymbol].syncProcessor))
      const before = processor.debug.debugInfo().rebaseCount
      yield* first.end
      const next = yield* lead
      yield* eventually(Effect.map(pendingOf(tab), (pending) => pending.length === 0))
      assert.isAtMost(processor.debug.debugInfo().rebaseCount - before, 5)
      yield* goesOn(dir, tab, next.run, phone.run, mine)
    }).pipe(Effect.scoped, Effect.provide(services)), running)

  it.live("stops a tab that it can't bring up to date, with the reason and the number of its unsaved changes", () =>
    Effect.gen(function*() {
      const { dir, first, lead, phone, send, tab, tell } = yield* started()
      yield* first.online(false)
      yield* tell(false)
      yield* create(first.run, "made in the leading tab, offline")
      yield* create(phone.run, "made on the phone")
      yield* settled(phone.run)
      yield* first.online(true)
      yield* settled(first.run)
      yield* send(false)
      yield* create(tab, "not saved")
      yield* first.end
      // As when another version of the app wrote here meanwhile, or a rebase replaced more events than are kept.
      yield* Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (file) => file.exec("UPDATE kos_rebases SET events = NULL")))
      yield* send(false)
      yield* lead
      const lake = yield* tab(LakeStore.LakeStore)
      const reason = yield* lake.stopped.pipe(Effect.timeout("10 seconds"))
      assert.include(String((reason as { readonly message?: string }).message), "PULL_REFUSED reason=rebased")
      assert.strictEqual(lake.unsaved(), 1)
    }).pipe(Effect.scoped, Effect.provide(services)), running)

  it.live("stops a tab that can't take in what it is told, with the reason and the number of its unsaved changes", () =>
    Effect.gen(function*() {
      const { phone, send, spoil, tab } = yield* started()
      yield* send(false)
      yield* create(tab, "not saved")
      spoil()
      yield* create(phone.run, "made on the phone")
      const lake = yield* tab(LakeStore.LakeStore)
      const reason = yield* lake.stopped.pipe(Effect.timeout("10 seconds"))
      assert.isDefined(reason)
      assert.strictEqual(lake.unsaved(), 1)
    }).pipe(Effect.scoped, Effect.provide(services)), running)

  // b7c31a4 and every version before it writes to the eventlog without a word to `kos_rebases`.
  it.live("keeps no rebase from before another version of the app wrote to the eventlog", () =>
    Effect.gen(function*() {
      const { dir, first, lead, phone } = yield* started()
      yield* first.online(false)
      yield* create(first.run, "made offline")
      yield* create(phone.run, "made on the phone")
      yield* settled(phone.run)
      yield* first.online(true)
      yield* settled(first.run)
      yield* first.end
      const kept = Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (file) =>
        file.prepare("SELECT id, headGlobal, events IS NOT NULL AS kept FROM kos_rebases ORDER BY id").all().map((row) => ({ ...row }))))
      const last = Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (file) =>
        Number(file.prepare(`SELECT max(seqNumGlobal) AS last FROM ${SystemTables.EVENTLOG_META_TABLE}`).get()?.["last"])))
      const before = yield* kept
      assert.isAtLeast(before.filter((row) => row["kept"] === 1).length, 1, "the rebase is kept")
      assert.strictEqual(before[0]!["headGlobal"], yield* last, "row 0 is where the eventlog ends")
      yield* Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (file) =>
        file.exec(`DELETE FROM ${SystemTables.EVENTLOG_META_TABLE} WHERE seqNumGlobal = (SELECT max(seqNumGlobal) FROM ${SystemTables.EVENTLOG_META_TABLE}); UPDATE __livestore_sync_status SET head = head - 1`)))
      const next = yield* lead
      yield* settled(next.run)
      yield* next.end
      const after = yield* kept
      assert.strictEqual(after.filter((row) => row["kept"] === 1).length, 0, "no rebase from before it is used")
      assert.strictEqual(after[0]!["headGlobal"], yield* last)
    }).pipe(Effect.scoped, Effect.provide(services)), running)
})

describe("One leader of a browser's tabs", () => {
  // The tab renumbers both of its changes when it is told of the click, and sends the second again once it is told that the
  // leader has the first as it was. The leader still waits for the backend, so it has the first among its own unsent events.
  it.live("takes a tab's second change after it told the tab of another's click and of the first", () =>
    Effect.gen(function*() {
      const { answer, dir, first, phone, pushes, tab, tell } = yield* started()
      yield* first.online(false)
      yield* tell(false)
      yield* answer(false)
      const at = yield* headOf(first.run)
      yield* click(first.run, "in the leading tab")
      yield* create(tab, "the first")
      yield* eventually(Effect.map(headOf(first.run), (head) => head === at + 1))
      yield* click(tab, "the second")
      const before = pushes.length
      yield* tell(true)
      yield* eventually(Effect.sync(() => pushes.length > before))
      yield* answer(true)
      yield* eventually(Effect.map(pendingOf(tab), (pending) => pending.length === 0))
      yield* first.online(true)
      yield* goesOn(dir, tab, first.run, phone.run, ["the first"])
    }).pipe(Effect.scoped, Effect.provide(services)), running)
})
