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
  type LiveQueryDef,
  type LiveStoreSchema,
  makeShutdownDeferred,
  type ShutdownDeferred,
  queryDb
} from "@livestore/livestore"
import { trace } from "@opentelemetry/api"
import { Context, Deferred, Effect, Layer, Schema } from "effect"
import { key, zero } from "./Hlc.ts"
import { type Durability, Lake } from "./Lake.ts"
import type { Argument, Query } from "./queries/query.ts"
import { makeRead } from "./Read.ts"
import { events, type Meta, objects, schema as lakeSchema, tables } from "./Schema.ts"
import { Store } from "./Store.ts"
import { movedSystemTypes, systemRelationClasses, systemRelations, systemTypes, SystemTypeId } from "./SystemObjects.ts"

export type { Durability } from "./Lake.ts"

// The ID of the first space. There are no spaces yet, so the whole Lake is one
// store, and so one history, under this ID; later each space gets a store of
// its own. The ID names the store's files on every device, and will name its
// history on the sync server.
export const firstSpaceId = "01a16e58-66ad-76ae-9f6c-e03101e3b24b"

// Why the store stopped. A store stops on purpose when its app closes it; any other way means
// this device can no longer save, such as a materializer failing or the server's history being
// replaced (docs/architecture.md, "Saving: local or disk").
export type Stopped = ShutdownDeferred extends Deferred.Deferred<infer A, infer E> ? A | E : never

export class LakeStore extends Context.Service<LakeStore, {
  readonly clientId: string
  // This session's ID: a browser tab's, kept across reloads (apps/web/src/lake/session.ts).
  readonly sessionId: string
  // False when the store keeps everything in memory, as in a browser's private window.
  readonly persisted: boolean
  // Runs a query once.
  readonly run: <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args) => A
  // A query to subscribe to (`subscribe`). It runs again whenever a table of the Lake changes,
  // whether this tab, another tab or sync changed it; one live query serves every subscriber to
  // the same query and arguments.
  readonly live: <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args) => LiveQueryDef<A>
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
  // first pull, and in LiveStore 0.5 a push the leader refused during that race could stay
  // unsent until another device changed something.
  readonly builtIns?: "create" | "receive" | undefined
  // The Lake's schema with the app's client documents (Schema.ts, `makeLakeSchema`); the Lake's
  // own by default.
  readonly schema?: LiveStoreSchema | undefined
  // Runs the updates LiveStore sends its subscribers after a commit, so a UI
  // framework can coalesce them into one render. Solid passes its `batch`.
  readonly batchUpdates?: ((run: () => void) => void) | undefined
}

// The store and its view for apps, built together, so the store's shutdown is the one apps see.
const opened = (adapter: Adapter, options: Options) =>
  Layer.effectContext(Effect.gen(function*() {
    const shutdown = yield* makeShutdownDeferred
    const schema = options.schema ?? lakeSchema
    const store = yield* createStore({
      schema,
      storeId: firstSpaceId,
      adapter,
      boot: (store) => options.builtIns === "receive" ? Effect.void : createSystemObjects(store),
      // Devtools would start a Vite server.
      disableDevtools: true,
      batchUpdates: options.batchUpdates ?? ((run) => run()),
      shutdownDeferred: shutdown
    })
    // Each run reads afresh (Read.ts keeps what it reads for the length of one run).
    const run = <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args): A =>
      query.run(makeRead(store), ...args)
    const live = <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args): LiveQueryDef<A> =>
      computed((get) => {
        get(lakeChanged)
        return run(query, ...args)
      }, { label: query.name, deps: [query.key, ...args] })
    const lakeStore = LakeStore.of({
      clientId: store.clientId,
      sessionId: store.sessionId,
      persisted: store.storageMode === "persisted",
      run,
      live,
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
      stopped: Deferred.await(shutdown).pipe(Effect.match({ onFailure: (cause) => cause, onSuccess: (cause) => cause }))
    })
    return Context.make(Store, store as Store["Service"]).pipe(Context.add(LakeStore, lakeStore))
  })).pipe(Layer.provide(NoTracer))

// The Lake on `adapter`: the server passes a file system adapter, the web app a browser one,
// tests an in-memory one. Gives the operations their Lake and apps their LakeStore.
export const layer = (adapter: Adapter, options: Options) =>
  Lake.layer(options.durability).pipe(Layer.provideMerge(opened(adapter, options)))
