// The Lake on this device: the LiveStore store that holds it, opened by `layer`, and what apps may
// do with it besides the operations (operations/): run and subscribe to queries (queries/), keep
// their own client documents, and learn when the store has stopped.
//
// Exported because every app opens its Lake here: the web app (apps/web/src/lake/), the server
// (apps/server/src/ServerLake.ts) and the tests. Nothing here that apps can call commits a Lake
// event: that is the operations' alone, so the rules they check can't be skipped. The one commit
// here is the built-in objects', when a device that creates them boots (`builtIns`).
// The package index of @effect/opentelemetry pulls in the Node SDK and its
// optional peers. Only the tracer service is needed here.
import * as OtelTracer from "@effect/opentelemetry/OtelTracer"
import {
  type Adapter,
  computed,
  createStore,
  EventSequenceNumber,
  type LiveQueryDef,
  type LiveStoreSchema,
  makeShutdownDeferred,
  type ShutdownDeferred,
  queryDb,
  signal,
  StoreInternalsSymbol
} from "@livestore/livestore"
import { trace } from "@opentelemetry/api"
import { Context, Deferred, Effect, Exit, Layer, Option, Schema, Scope } from "effect"
import { key, zero } from "./Hlc.ts"
import { ChangeRefused } from "./Errors.ts"
import { type Durability, Lake } from "./Lake.ts"
import type { Argument, Query } from "./queries/query.ts"
import { makeRead } from "./Read.ts"
import { events, type Meta, objects, schema as lakeSchema, tables } from "./Schema.ts"
import { Store, StoreStopped } from "./Store.ts"
import { movedSystemTypes, systemRelationClasses, systemRelations, systemTypes, SystemTypeId } from "./SystemObjects.ts"

export type { Durability } from "./Lake.ts"

// The ID of the first space. There are no spaces yet, so the whole Lake is one
// store, and so one history, under this ID; later each space gets a store of
// its own. The ID names the store's files on every device, and will name its
// history on the sync server.
export const firstSpaceId = "01a16e58-66ad-76ae-9f6c-e03101e3b24b"

// The store ID of a workspace other than a server's default one (apps/server/src/Workspace.ts):
// each workspace on a server is a Lake of its own, and the store ID names its files, its shared
// worker and its locks on every device, so two workspaces opened in one browser never share
// them. The default workspace keeps `firstSpaceId`, so a copy a browser already has stays its
// own. LiveStore accepts store IDs of letters, digits, `_` and `-`; a workspace's ID is
// lowercase letters, digits and `-`.
export const workspaceStoreId = (workspaceId: string): string => `workspace-${workspaceId}`

// Why the store stopped. A store stops on purpose when its app closes it; any other way means
// this device can no longer save, such as a materializer failing or the server's history being
// replaced (docs/architecture.md, "Saving: local or disk").
export type Stopped = ShutdownDeferred extends Deferred.Deferred<infer A, infer E> ? A | E : never

// The store shut down on purpose before its boot returned, so there is no store to give.
export class StoreShutdownDuringBoot extends Schema.TaggedError<StoreShutdownDuringBoot>()("StoreShutdownDuringBoot", {}) {}

// The last event, by its global sequence number, that the leader of `store` has applied from its sync backend: the
// leader sets it after each pulled page is applied. It is the store's internal state, not its public API, which has no
// word for how far a copy has caught up (the server reads it to give its copy out only once it holds the history).
export const appliedHead = Effect.gen(function*() {
  const store = yield* Store
  const state = yield* store[StoreInternalsSymbol].clientSession.leaderThread.syncState.get
  return state.upstreamHead.global
})

// The store's own last event, by its global sequence number, pushed to the history or not yet: a reader of the history
// notes it once and waits until the history holds that much. Nothing when the store has no session.
export const localHead = Effect.gen(function*() {
  const session = yield* Effect.serviceOption(Store)
  return Effect.sync((): number | undefined =>
    Option.isNone(session) ? undefined : EventSequenceNumber.Client.fromString(session.value.syncStatus().localHead).global)
})

// A version decision needs the session, its leader and durable sync to agree.
// A disk acknowledgment alone does not prove that the push has arrived.
export const historyPosition = Effect.gen(function*() {
  const session = yield* Effect.serviceOption(Store)
  const stopped = yield* Effect.serviceOption(StoreStopped)
  return Effect.gen(function*() {
    if (Option.isNone(session) || Option.isNone(stopped) || stopped.value.isStopped()) return
    const store = session.value
    const leader = yield* store[StoreInternalsSymbol].clientSession.leaderThread.syncState.get
    const local = EventSequenceNumber.Client.fromString(store.syncStatus().localHead).global
    if (leader.upstreamHead.global === local) return local
  })
})

// The caller has fenced pushes. Also exclude local operations, including a write
// already on this device that has not reached the shared history yet.
export const atHistoryPosition = Effect.fnUntraced(function*<A, E, R>(
  storeId: string, expected: number, change: Effect.Effect<A, E, R>
) {
  const lake = yield* Lake
  const session = yield* Effect.serviceOption(Store)
  const position = yield* historyPosition
  return yield* lake.exclusive(Effect.gen(function*() {
    if (Option.isNone(session) || session.value.storeId !== storeId ||
      (yield* position.pipe(Effect.catchDefect(() => Effect.void))) !== expected) {
      return yield* new ChangeRefused({ id: storeId, message: "The local Lake is not at the expected history head." })
    }
    // This one operation already owns the non-reentrant write permit.
    return yield* change.pipe(Effect.provideService(Lake, { ...lake, exclusive: (effect) => effect }))
  }))
})

export class LakeStore extends Context.Service<LakeStore, {
  readonly clientId: string
  // This session's ID: a browser tab's, kept across reloads (apps/web/src/lake/session.ts).
  readonly sessionId: string
  // False when the store keeps everything in memory, as in a browser's private window.
  readonly persisted: boolean
  // Runs a query once.
  readonly run: <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args) => A
  // A query to subscribe to (`subscribe`). It runs again whenever a table of the Lake changes,
  // whether this tab, another tab or sync changed it, unless the app has it keep its result for
  // now (`Options.keepResults`); one live query serves every subscriber to the same query and
  // arguments.
  readonly live: <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args) => LiveQueryDef<A>
  // Runs again every live query that kept its last result (`Options.keepResults`), and tells
  // the subscribers of every live query; does nothing when none kept one. A live query whose
  // result is current doesn't run.
  readonly refresh: () => void
  // Reads any live query or client document once.
  readonly read: <A>(query: LiveQueryDef<A>) => A
  // Calls `onUpdate` with the query's result now and every time it runs again, even when the
  // result didn't change (LiveStore 0.5 doesn't compare); the caller compares. Returns the
  // function that ends the subscription.
  readonly subscribe: <A>(query: LiveQueryDef<A>, onUpdate: (value: A) => void) => () => void
  // Commits client documents' `set` events, all in one commit (tables made with
  // State.SQLite.clientDocument, which the app adds with Schema.makeLakeSchema). Any other event
  // is refused as a defect.
  readonly setDocument: (...events: ReadonlyArray<{ readonly name: string; readonly args: unknown }>) => void
  // Completes when the store stops, with why.
  readonly stopped: Effect.Effect<Stopped>
  // Whether the store has stopped or begun to, without waiting: `stopped` then completes soon.
  readonly isStopped: () => boolean
  // How many changes made in this session this device has not saved yet, as far as the session was told. Once the store
  // stopped they never are: they are lost with the session.
  readonly unsaved: () => number
  // The same changes, the oldest first: a value for each that stays the same for as long as it is not saved.
  readonly unsavedChanges: () => ReadonlySet<unknown>
  // The length of the WebAssembly heap this session's SQLite runs in, in bytes, or undefined where
  // the store doesn't expose it. The heap is capped at 2 GiB and never shrinks; the server logs it
  // with a store error (SPEC-100).
  readonly sqliteHeapBytes: () => number | undefined
}>()("knowledge-os/lake/LakeStore") {}

// Every device stamps the built-in objects the same way, so their creation
// events are the same everywhere and lose to any real change. They come from no
// channel a person or an agent uses, so the channel says "system", and no
// person made them.
const systemMeta: Meta = { at: zero, channel: "system", client: null, person: null }

// The stamp of a system type's move to its new supertype (SystemObjects.ts, `movedSystemTypes`).
// The same on every device, so every device that moves the type commits the same event. Later
// than `zero`, so it wins over the type's creation under its old supertype, which another
// device's history may still bring, and earlier than any change a person makes.
const movedMeta: Meta = { ...systemMeta, at: { ...zero, counter: 1 } }

// Every device creates the built-in objects it doesn't have yet when its store
// boots, before it has synced: the system types, then the relation classes
// *fields* and *expected types* with their properties, then the built-in
// relations between them. Two devices that both create one end up with one
// object, because creating an object that exists changes nothing. Checking each
// one, not only `#object`, also brings a built-in object added in a later
// version into a store made before it.
const createSystemObjects = (store: Store["Service"]) =>
  Effect.sync(() => {
    const missing = (id: string) => store.query(objects.where({ id }).first()) === undefined
    const created = [
      ...systemTypes.filter((type) => missing(type.id))
        .map((type) => events.objectCreated({ ...type, typeId: SystemTypeId.type, ...systemMeta })),
      ...systemRelationClasses.filter((relationClass) => missing(relationClass.id))
        .map((relationClass) => events.objectCreated({ ...relationClass, typeId: SystemTypeId.relationClass, ...systemMeta })),
      ...systemRelations.filter((relation) => missing(relation.id))
        .map((relation) => events.objectCreated({ ...relation, ...systemMeta })),
      // Every device commits the move until its own tables have it, a device that creates the
      // type now included: its creation under the new supertype carries the same stamp as an old
      // creation under the old one, so only the move decides between them in every order.
      ...movedSystemTypes.flatMap(({ id, supertypeId }) => {
        const row = store.query(objects.where({ id }).first())
        return supertypeId === null || (row !== undefined && row.supertypeAt >= key(movedMeta.at))
          ? []
          : [events.typeSupertypeChanged({ id, supertypeId, ...movedMeta })]
      })
    ]
    if (created.length > 0) store.commit(...created)
  })

// Moves whenever a row of the Lake's tables changes. Every live query depends on it, so it runs
// again after every change to the Lake, and only then: a client document's change doesn't touch
// these tables. LiveStore runs a query again when a table it reads is written; `total_changes()`
// counts the rows this database has written, so the result differs after every write, and the
// subqueries are there only so that LiveStore knows which tables the query reads.
const lakeChanged = queryDb({
  query: `SELECT total_changes() AS rows, ${
    Object.values(tables).map((table) => `(SELECT count(*) FROM "${table.sqliteDef.name}")`).join(" + ")
  } AS total`,
  schema: Schema.Array(Schema.Struct({ rows: Schema.Int, total: Schema.Int }))
}, { label: "lakeChanged" })

type LakeChange = ReadonlyArray<{ readonly rows: number; readonly total: number }>

// Whether two results of `lakeChanged` are the same state of the Lake.
const sameChange = (a: LakeChange, b: LakeChange): boolean =>
  a.length === b.length && a.every((row, i) => row.rows === b[i]?.rows && row.total === b[i]?.total)

// Moves when the app asks for current results (`LakeStore.refresh`). Every live query depends on
// it too, so those that kept their last result run again then, and the others see that the Lake
// hasn't changed since they last ran.
const refreshed = signal(0, { label: "refreshed" })

// LiveStore hangs its spans on an OpenTelemetry tracer. None is registered, so
// this is the API's no-op tracer until Knowledge OS exports traces.
const NoTracer = Layer.succeed(OtelTracer.OtelTracer, trace.getTracer("knowledge-os"))

export interface Options {
  // When an operation returns (Lake.ts, `Durability`).
  readonly durability: Durability
  // Whether this device creates the built-in objects it doesn't have when it boots (the default),
  // or leaves that to the server and receives them by sync, as the web app does: a browser
  // always opens the app from its server, whose copy of the Lake creates them first
  // (apps/server/src/ServerLake.ts). Creating them in a browser that hasn't synced yet raced its
  // first pull: its own would be renumbered with every page of the pull, and sent after the server's.
  readonly builtIns?: "create" | "receive" | undefined
  // The Lake's schema with the app's client documents (Schema.ts, `makeLakeSchema`); the Lake's
  // own by default.
  readonly schema?: LiveStoreSchema | undefined
  // Runs the updates LiveStore sends its subscribers after a commit, so a UI
  // framework can coalesce them into one render. Solid passes its `batch`.
  readonly batchUpdates?: ((run: () => void) => void) | undefined
  // Whether a live query may keep its last result for now instead of running again. Asked each
  // time the Lake changed and a live query that has a result is about to run; never, by default.
  // An app whose page reads long lists says yes while changes arrive faster than it can read
  // them all again (the web app: apps/web/src/lake/pace.ts), and calls `LakeStore.refresh` once
  // the results should be current. Until then a result that was kept is older than the Lake:
  // `run`, and a live query that starts meanwhile, read the Lake as it is.
  readonly keepResults?: (() => boolean) | undefined
  // The store's ID: `firstSpaceId` by default, a workspace's own otherwise (`workspaceStoreId`).
  readonly storeId?: string | undefined
  // What the store hands its sync backend when it connects; LiveStore's sync client puts it in
  // the sync address's query. The web app names a workspace's sync address with it
  // (apps/web/src/lake/worker.ts). None by default.
  readonly syncPayload?: Schema.Json | undefined
  // Whether construction fails at once when the store shuts down before its boot returns, instead of waiting for the
  // boot as LiveStore does (until its initial sync's timeout). The server's copy asks for it, so a pull that fails
  // stops its start. The web app doesn't: its boot doesn't wait for the first sync, and a tab whose server's history was
  // replaced must still open its own copy and say why it stopped (apps/web/src/lake/runtime.ts).
  readonly failBootOnShutdown?: boolean | undefined
}

// The store and its view for apps, built together, so the store's shutdown is the one apps see.
const opened = (adapter: Adapter, options: Options) =>
  Layer.effectContext(Effect.gen(function*() {
    const shutdown = yield* makeShutdownDeferred
    const schema = options.schema ?? lakeSchema
    const create = createStore({
      schema,
      storeId: options.storeId ?? firstSpaceId,
      ...(options.syncPayload === undefined ? {} : { syncPayload: options.syncPayload }),
      adapter,
      boot: (store) => options.builtIns === "receive" ? Effect.void : createSystemObjects(store),
      // Devtools would start a Vite server.
      disableDevtools: true,
      batchUpdates: options.batchUpdates ?? ((run) => run()),
      shutdownDeferred: shutdown
    })
    const store = options.failBootOnShutdown !== true
      ? yield* create
      : yield* Effect.gen(function*() {
        // The boot gets a scope of its own, so that a boot that fails or is given up closes what the adapter opened.
        const outer = yield* Scope.Scope
        const booting = yield* Scope.fork(outer)
        // A pull or a materializer that fails during the boot completes the store's shutdown at once, but nothing
        // interrupts the boot, which waits for its first sync until its timeout. So the boot is raced against the
        // shutdown, and whichever way the shutdown completed, a boot that did not return fails now.
        return yield* Effect.raceFirst(
          create.pipe(Effect.provideService(Scope.Scope, booting)),
          Deferred.await(shutdown).pipe(
            Effect.matchEffect({
              onFailure: (error) => Effect.fail(error),
              onSuccess: () => Effect.fail(new StoreShutdownDuringBoot())
            })
          )
        ).pipe(Effect.onExit((exit) => Exit.isSuccess(exit) ? Effect.void : Scope.close(booting, exit)))
      })
    // A materializer that fails in this session marks the store shut down at once, and completes
    // `shutdown` a moment later; one that fails in the leader completes `shutdown` only.
    const isStopped = () => store[StoreInternalsSymbol].isShutdown === true || Deferred.isDoneUnsafe(shutdown)
    // LiveStore 0.5 offers every sync state, with its pending events, to an unbounded queue that only the sync status
    // stream reads (and devtools, which are off). Unread, a device that runs for long keeps the state of every write.
    // This subscriber reads the queue off for the store's whole life: it runs in the store's own scope and ends with the
    // store, and LiveStore's unsubscribe doesn't stop it. Readers of that queue split its updates (Lake.ts), so another
    // subscriber to the sync status would now see only part of them. A store that stopped while it booted has nothing
    // to read off, and subscribing to it would hide why it stopped.
    if (!isStopped()) store.subscribeSyncStatus(() => {})
    // Each run reads afresh (Read.ts keeps what it reads for the length of one run).
    const run = <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args): A =>
      query.run(makeRead(store), ...args)
    const keepResults = options.keepResults ?? (() => false)
    // The live queries whose result is older than the Lake, because they kept it.
    const kept = new Set<object>()
    const live = <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args): LiveQueryDef<A> => {
      const self = {}
      // The last result, and the state of the Lake it was read from (`lakeChanged`).
      let last: { readonly result: A; readonly change: LakeChange } | undefined
      return computed((get) => {
        const change = get(lakeChanged)
        get(refreshed)
        // A refresh moves `refreshed` for every live query, those whose result is current too:
        // one that ran since the Lake last changed, as for this tab's own commit, doesn't run.
        const current = last !== undefined && sameChange(last.change, change)
        if (last !== undefined && (current || keepResults())) {
          if (!current) kept.add(self)
          return last.result
        }
        kept.delete(self)
        last = { result: run(query, ...args), change }
        return last.result
      }, { label: query.name, deps: [query.key, ...args] })
    }
    const unsavedChanges = (): ReadonlySet<unknown> => {
      const { pending } = Effect.runSync(store[StoreInternalsSymbol].syncProcessor.syncState)
      // The events of one operation are one change, and a client document's event is none.
      return new Set(
        pending.filter(({ name }) => schema.eventsDefsMap.get(name)?.options.clientOnly !== true)
          .map((event) => (event.args as { readonly operation?: string }).operation ?? event)
      )
    }
    const lakeStore = LakeStore.of({
      clientId: store.clientId,
      sessionId: store.sessionId,
      persisted: store.storageMode === "persisted",
      run,
      live,
      // Every live query looks at `refreshed`, and only those whose result is older than the
      // Lake run. A query that ended while it kept its result is still in `kept`, so this can
      // move `refreshed` with none left to run; each live query then only compares two numbers.
      refresh: () => {
        if (kept.size === 0) return
        kept.clear()
        store.setSignal(refreshed, (count) => count + 1)
      },
      read: (query) => store.query(query),
      subscribe: (query, onUpdate) => store.subscribe(query, onUpdate),
      setDocument: (...events) => {
        for (const event of events) {
          if (schema.eventsDefsMap.get(event.name)?.options.clientOnly !== true) {
            throw new Error(`${event.name} isn't a client document's event; the Lake changes only through its operations.`)
          }
        }
        if (events.length > 0) store.commit(...(events as Array<never>))
      },
      // A session that fails at a pulled event, such as one this version of the app can't read, stops its store with a
      // defect: it is a reason like the others, or the page would stop syncing without a word.
      stopped: Deferred.await(shutdown).pipe(
        Effect.match({ onFailure: (cause) => cause, onSuccess: (cause) => cause }),
        Effect.catchDefect((defect) => Effect.succeed(defect as Stopped))
      ),
      isStopped,
      unsaved: () => unsavedChanges().size,
      unsavedChanges,
      sqliteHeapBytes: () => {
        // LiveStore's internals: wa-sqlite's Emscripten module, through the database's file system.
        const db: unknown = (store[StoreInternalsSymbol].sqliteDbWrapper as unknown as { readonly db?: unknown }).db
        const heap = (db as { readonly metadata?: { readonly vfs?: { readonly _module?: { readonly HEAPU8?: Uint8Array } } } })
          ?.metadata?.vfs?._module?.HEAPU8
        return heap instanceof Uint8Array ? heap.length : undefined
      }
    })
    return Context.make(Store, store as Store["Service"]).pipe(
      Context.add(LakeStore, lakeStore),
      Context.add(StoreStopped, { isStopped })
    )
  })).pipe(Layer.provide(NoTracer))

// The Lake on `adapter`: the server passes a file system adapter, the web app a browser one,
// tests an in-memory one. Gives the operations their Lake and apps their LakeStore.
export const layer = (adapter: Adapter, options: Options) =>
  Lake.layer(options.durability).pipe(Layer.provideMerge(opened(adapter, options)))
