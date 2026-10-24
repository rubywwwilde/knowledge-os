// The sync server's history of each store: every event a device has pushed, in
// the one order the server gave them (docs/events.md, "How the history works").
// It lives in its own SQLite file in the data directory, apart from the old
// model's database, which goes once MCP moves to packages/lake.
import { SqliteClient, SqliteMigrator } from "@effect/sql-sqlite-node"
import { ServerAheadError } from "@livestore/common"
import { EventSequenceNumber, LiveStoreEvent } from "@livestore/common/schema"
import {
  Context,
  Crypto,
  DateTime,
  Effect,
  FileSystem,
  Layer,
  Path,
  PubSub,
  Schema,
  type Scope,
  Semaphore,
  Stream
} from "effect"
import { SqlClient, SqlSchema } from "effect/sql"
import * as Database from "./Database.ts"

// Each migration runs once, in order. A committed migration is never edited.
const migrations = SqliteMigrator.fromRecord({
  "0001_stores_and_events": Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    // `backend_id` is made once per store. A device that synced with another
    // history, for example after this file was deleted, sees a different one.
    yield* sql`
      CREATE TABLE stores (
        store_id TEXT PRIMARY KEY,
        backend_id TEXT NOT NULL
      )
    `
    // `args` is the event's payload as JSON, as the device encoded it.
    yield* sql`
      CREATE TABLE events (
        store_id TEXT NOT NULL REFERENCES stores (store_id),
        seq_num INTEGER NOT NULL,
        parent_seq_num INTEGER NOT NULL,
        name TEXT NOT NULL,
        args TEXT NOT NULL,
        client_id TEXT NOT NULL,
        session_id TEXT NOT NULL,
        received_at TEXT NOT NULL,
        PRIMARY KEY (store_id, seq_num)
      )
    `
  })
})

// An event with the time the server received it.
export interface Received {
  readonly event: LiveStoreEvent.Global.Encoded
  readonly receivedAt: string
}

const EventRow = Schema.Struct({
  seq_num: Schema.Number,
  parent_seq_num: Schema.Number,
  name: Schema.String,
  args: Schema.fromJsonString(Schema.Unknown),
  client_id: Schema.String,
  session_id: Schema.String,
  received_at: Schema.String
})

const fromRow = (row: typeof EventRow.Type): Received => ({
  event: {
    seqNum: EventSequenceNumber.Global.make(row.seq_num),
    parentSeqNum: EventSequenceNumber.Global.make(row.parent_seq_num),
    name: row.name,
    args: row.args,
    clientId: row.client_id,
    sessionId: row.session_id
  },
  receivedAt: row.received_at
})

export class SyncHistory extends Context.Service<SyncHistory, {
  // The store's backend ID, made the first time the store is used.
  readonly backendId: (storeId: string) => Effect.Effect<string>
  // Appends the events after the store's last one. Refused when the first
  // event's parent isn't the last one: the device then pulls what it missed,
  // rebases and pushes again.
  readonly append: (
    storeId: string,
    batch: ReadonlyArray<LiveStoreEvent.Global.Encoded>
  ) => Effect.Effect<ReadonlyArray<Received>, ServerAheadError>
  // Up to `limit` events after `after`, in order, and how many more follow.
  readonly read: (
    storeId: string,
    after: number,
    limit: number
  ) => Effect.Effect<{ readonly events: ReadonlyArray<Received>; readonly remaining: number }>
  // The events appended to the store from now on, a batch at a time. The
  // subscription starts at once, so reading after it misses nothing.
  readonly subscribe: (storeId: string) => Effect.Effect<Stream.Stream<ReadonlyArray<Received>>, never, Scope.Scope>
}>()("knowledge-os/server/SyncHistory") {
  // The history on the SQL client the caller provides, migrated by the caller.
  static readonly layerNoDeps = Layer.effect(
    SyncHistory,
    Effect.gen(function*() {
      const sql = yield* SqlClient.SqlClient
      const crypto = yield* Crypto.Crypto
      // One append at a time, so every store's events get one order.
      const appending = yield* Semaphore.make(1)
      const appended = yield* PubSub.unbounded<{ readonly storeId: string; readonly events: ReadonlyArray<Received> }>()

      const backendId = Effect.fn("SyncHistory.backendId")(function*(storeId: string) {
        const fresh = yield* crypto.randomUUIDv7()
        yield* sql`INSERT INTO stores (store_id, backend_id) VALUES (${storeId}, ${fresh}) ON CONFLICT DO NOTHING`
        const rows = yield* sql<{ backend_id: string }>`SELECT backend_id FROM stores WHERE store_id = ${storeId}`
        return rows[0]!.backend_id
      }, Effect.orDie)

      const head = (storeId: string) =>
        sql<{ head: number | null }>`SELECT max(seq_num) AS head FROM events WHERE store_id = ${storeId}`.pipe(
          Effect.map((rows) => rows[0]?.head ?? EventSequenceNumber.Client.ROOT.global)
        )

      const append = Effect.fn("SyncHistory.append")(function*(
        storeId: string,
        batch: ReadonlyArray<LiveStoreEvent.Global.Encoded>
      ) {
        const first = batch[0]
        if (first === undefined) return []
        yield* backendId(storeId)
        const last = yield* head(storeId).pipe(Effect.orDie)
        if (first.parentSeqNum !== last) {
          return yield* new ServerAheadError({
            minimumExpectedNum: EventSequenceNumber.Global.make(last),
            providedNum: first.parentSeqNum
          })
        }
        const receivedAt = DateTime.formatIso(yield* DateTime.now)
        yield* sql.withTransaction(Effect.forEach(batch, (event) =>
          sql`
            INSERT INTO events (store_id, seq_num, parent_seq_num, name, args, client_id, session_id, received_at)
            VALUES (${storeId}, ${event.seqNum}, ${event.parentSeqNum}, ${event.name}, ${
            JSON.stringify(event.args)
          }, ${event.clientId}, ${event.sessionId}, ${receivedAt})
          `, { discard: true })).pipe(Effect.orDie)
        const events = batch.map((event) => ({ event, receivedAt }))
        // Published before the push is answered, so a device that sees the
        // answer can already pull the events.
        yield* PubSub.publish(appended, { storeId, events })
        return events
      }, (effect) => appending.withPermit(effect))

      const readRows = SqlSchema.findAll({
        Request: Schema.Struct({ storeId: Schema.String, after: Schema.Number, limit: Schema.Number }),
        Result: EventRow,
        execute: ({ after, limit, storeId }) =>
          sql`
            SELECT seq_num, parent_seq_num, name, args, client_id, session_id, received_at FROM events
            WHERE store_id = ${storeId} AND seq_num > ${after} ORDER BY seq_num LIMIT ${limit}
          `
      })

      const read = Effect.fn("SyncHistory.read")(function*(storeId: string, after: number, limit: number) {
        const rows = yield* readRows({ storeId, after, limit })
        const counted = yield* sql<{ count: number }>`
          SELECT count(*) AS count FROM events WHERE store_id = ${storeId} AND seq_num > ${after}
        `
        return { events: rows.map(fromRow), remaining: (counted[0]?.count ?? 0) - rows.length }
      }, Effect.orDie)

      const subscribe = Effect.fn("SyncHistory.subscribe")(function*(storeId: string) {
        const subscription = yield* PubSub.subscribe(appended)
        return Stream.fromSubscription(subscription).pipe(
          Stream.filter((batch) => batch.storeId === storeId),
          Stream.map((batch) => batch.events)
        )
      })

      return SyncHistory.of({ backendId, append, read, subscribe })
    })
  )

  // The history in a SQLite file. Tests pass ":memory:".
  static readonly layer = (filename: string) =>
    SyncHistory.layerNoDeps.pipe(
      Layer.provide(SqliteMigrator.layer({ loader: migrations })),
      Layer.provide(SqliteClient.layer({ filename }))
    )

  // The history in the configured data directory, created on first start.
  static readonly layerConfig = Layer.unwrap(Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const path = yield* Path.Path
    const dir = yield* Database.dataDir
    yield* fs.makeDirectory(dir, { recursive: true })
    return SyncHistory.layer(path.join(dir, "sync.sqlite"))
  }))
}
