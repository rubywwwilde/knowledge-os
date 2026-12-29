// The sync server's history of each store: every event a device has pushed, in
// the one order the server gave them (docs/events.md, "How the history works").
// It lives in its own SQLite file in the data directory.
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
  Option,
  Path,
  PubSub,
  Ref,
  Schema,
  type Scope,
  Semaphore,
  Stream
} from "effect"
import { SqlClient, SqlSchema } from "effect/sql"
import { randomUUID } from "node:crypto"
import * as DataDir from "./DataDir.ts"
import { pipelineTrace } from "./PipelineProcess.ts"

// Each migration runs once, in order. A committed migration is never edited.
const migrations = SqliteMigrator.fromRecord({
  "0001_stores_and_events": Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    // `backend_id` is made once per store. A device that synced with another
    // history, for example after this file was deleted or copied (the next
    // migration), sees a different one.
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
  }),
  // The file this history was last opened from, so a start can tell a copy of the file from the file itself
  // (SPEC-116). The migration only makes the table; `layerChecked` writes the row.
  "0002_history_file": Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    yield* sql`
      CREATE TABLE history_file (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        inode INTEGER NOT NULL
      )
    `
  })
})

// An event with the time the server received it.
export interface Received {
  readonly event: LiveStoreEvent.Global.Encoded
  readonly receivedAt: string
}

// Some events of a pull, in order, and how many stored events follow them.
export interface Page {
  readonly events: ReadonlyArray<Received>
  readonly remaining: number
}

// Events per page of a pull, as in @livestore/sync-cf.
const pageSize = 100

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

type Append = (
  storeId: string, batch: ReadonlyArray<LiveStoreEvent.Global.Encoded>
) => Effect.Effect<ReadonlyArray<Received>, ServerAheadError>

export class SyncHistory extends Context.Service<SyncHistory, {
  // The store's backend ID, made the first time the store is used.
  readonly backendId: (storeId: string) => Effect.Effect<string>
  // The last sequence number stored for the store, 0 when it has none.
  readonly head: (storeId: string) => Effect.Effect<number>
  // Admit a local write at a particular shared history head. A stale or unreadable head admits nothing.
  readonly withHead?: <A, E, R>(
    storeId: string, expected: number, change: Effect.Effect<A, E, R>
  ) => Effect.Effect<Option.Option<A>, E, R>
  // The backend ID the store had before this start gave its history a new one because the file was a copy, or none.
  // Always none for a history that does not check its file.
  readonly rotatedFrom: (storeId: string) => Option.Option<string>
  // Appends the events after the store's last one. Refused when the first
  // event's parent isn't the last one: the device then pulls what it missed,
  // rebases and pushes again.
  readonly append: Append
  // Only the in-process sync backend can use this path. Never select it from a caller-supplied client ID.
  readonly appendLocal?: Append
  // Up to `limit` events after `after`, in order, and how many more follow.
  readonly read: (
    storeId: string,
    after: number,
    limit: number
  ) => Effect.Effect<{ readonly events: ReadonlyArray<Received>; readonly remaining: number }>
  // Every event whose payload names the object `id`, in order: one file's own history, read in one step.
  readonly about: (storeId: string, id: string) => Effect.Effect<ReadonlyArray<Received>>
  // The IDs of the files that have had the content as a version, now or before.
  readonly holding: (storeId: string, contentId: string) => Effect.Effect<ReadonlyArray<string>>
  // One workspace scan for a full search reconciliation, including superseded versions.
  readonly versionFiles: (storeId: string) => Effect.Effect<
    ReadonlyArray<{ readonly contentId: string; readonly fileId: string }>, "history_unreadable"
  >
  // The events appended to the store from now on, a batch at a time. The
  // subscription starts at once, so reading after it misses nothing.
  readonly subscribe: (storeId: string) => Effect.Effect<Stream.Stream<ReadonlyArray<Received>>, never, Scope.Scope>
  // What a device pulls: the stored events after `after`, a page at a time,
  // then, when `live`, every batch appended from then on. The first page comes
  // even when it is empty: it tells the device it has caught up. The sync
  // endpoint serves this to the browsers, and the server's own copy of the Lake
  // pulls it directly (ServerLake.ts).
  readonly pull: (storeId: string, after: number, live: boolean) => Stream.Stream<Page>
}>()("knowledge-os/server/SyncHistory") {
  // The history on the SQL client the caller provides, migrated by the caller. `rotated` holds the stores whose
  // backend ID the start replaced, with the ID each had.
  static readonly make = (rotated: ReadonlyMap<string, string>) =>
    Effect.gen(function*() {
      const sql = yield* SqlClient.SqlClient
      const crypto = yield* Crypto.Crypto
      // One append at a time, so every store's events get one order.
      const appending = yield* Semaphore.make(1)
      const admitting = yield* Semaphore.make(1)
      const appended = yield* PubSub.unbounded<{ readonly storeId: string; readonly events: ReadonlyArray<Received> }>()

      const backendId = Effect.fn("SyncHistory.backendId")(function*(storeId: string) {
        const fresh = yield* crypto.randomUUIDv7()
        yield* sql`INSERT INTO stores (store_id, backend_id) VALUES (${storeId}, ${fresh}) ON CONFLICT DO NOTHING`
        const rows = yield* sql<{ backend_id: string }>`SELECT backend_id FROM stores WHERE store_id = ${storeId}`
        const id = rows[0]!.backend_id
        // The row this call added: every browser that has events from another history of this store will stop.
        if (id === fresh) {
          pipelineTrace("SyncHistory", "SYNC_BACKEND_ID_NEW", {
            operation_id: randomUUID(), store: storeId, backend: id, reason: "new_store"
          }, 8)
        }
        return id
      }, Effect.orDie)

      const head = (storeId: string) =>
        sql<{ head: number | null }>`SELECT max(seq_num) AS head FROM events WHERE store_id = ${storeId}`.pipe(
          Effect.map((rows) => rows[0]?.head ?? EventSequenceNumber.Client.ROOT.global),
          Effect.orDie
        )

      // Fence browser pushes until the server's own async push has committed. Release the
      // inner permit after the local disk commit so that push can run. The subscription
      // starts before either commit and receives only events published after the SQL commit.
      const withHead = <A, E, R>(storeId: string, expected: number, change: Effect.Effect<A, E, R>) =>
        admitting.withPermit(Effect.scoped(Effect.gen(function*() {
          const pushed = yield* subscribe(storeId)
          const result = yield* appending.withPermit(Effect.gen(function*() {
            const current = yield* head(storeId).pipe(
              Effect.catchDefect(() => Effect.void),
              Effect.timeoutOption(3000)
            )
            if (Option.isNone(current) || current.value !== expected) return Option.none<A>()
            return Option.some(yield* change)
          }))
          if (Option.isSome(result)) {
            yield* pushed.pipe(
              Stream.filter((batch) => batch.some(({ event }) => event.seqNum > expected)),
              Stream.runHead,
              Effect.flatMap(Effect.fromOption),
              Effect.orDie
            )
          }
          return result
        }))).pipe(Effect.timeoutOrElse({
          duration: 15000,
          orElse: () => Effect.die(new Error("Timed out waiting for a guarded Lake write. Check the history."))
        }))

      const append = Effect.fn("SyncHistory.append")(function*(
        storeId: string,
        batch: ReadonlyArray<LiveStoreEvent.Global.Encoded>
      ) {
        const first = batch[0]
        if (first === undefined) return []
        yield* backendId(storeId)
        const last = yield* head(storeId)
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

      const aboutRows = SqlSchema.findAll({
        Request: Schema.Struct({ storeId: Schema.String, id: Schema.String }),
        Result: EventRow,
        execute: ({ id, storeId }) =>
          sql`
            SELECT seq_num, parent_seq_num, name, args, client_id, session_id, received_at FROM events
            WHERE store_id = ${storeId} AND json_extract(args, '$.id') = ${id} ORDER BY seq_num
          `
      })
      const about = Effect.fn("SyncHistory.about")(function*(storeId: string, id: string) {
        return (yield* aboutRows({ storeId, id })).map(fromRow)
      }, Effect.orDie)

      const holding = Effect.fn("SyncHistory.holding")(function*(storeId: string, contentId: string) {
        const rows = yield* sql<{ id: string }>`
          SELECT DISTINCT json_extract(args, '$.id') AS id FROM events
          WHERE store_id = ${storeId} AND name = 'v1.FileVersionStarted' AND json_extract(args, '$.contentId') = ${contentId}
        `
        return rows.map((row) => row.id)
      }, Effect.orDie)

      const versionFiles = Effect.fn("SyncHistory.versionFiles")(function*(storeId: string) {
        return yield* sql<{ contentId: string; fileId: string }>`
          SELECT DISTINCT json_extract(args, '$.contentId') AS contentId, json_extract(args, '$.id') AS fileId
          FROM events WHERE store_id = ${storeId} AND name = 'v1.FileVersionStarted'
        `
      }, Effect.mapError(() => "history_unreadable" as const))

      const subscribe = Effect.fn("SyncHistory.subscribe")(function*(storeId: string) {
        const subscription = yield* PubSub.subscribe(appended)
        return Stream.fromSubscription(subscription).pipe(
          Stream.filter((batch) => batch.storeId === storeId),
          Stream.map((batch) => batch.events)
        )
      })

      const pull = (storeId: string, after: number, live: boolean) =>
        Stream.unwrap(Effect.gen(function*() {
          // Subscribed before reading, so an event appended while the pages
          // are read comes too. `sent` drops the ones the pages already held.
          const appendedLater = live ? yield* subscribe(storeId) : Stream.empty
          const sent = yield* Ref.make(after)
          const newer = (events: ReadonlyArray<Received>) =>
            Ref.modify(sent, (last): [ReadonlyArray<Received>, number] => {
              const fresh = events.filter(({ event }) => event.seqNum > last)
              return [fresh, fresh.at(-1)?.event.seqNum ?? last]
            })
          const stored = Stream.paginate(undefined, () =>
            Effect.gen(function*() {
              const page = yield* read(storeId, yield* Ref.get(sent), pageSize)
              yield* newer(page.events)
              return [[page], page.remaining > 0 ? Option.some(undefined) : Option.none()] as const
            }))
          const later = appendedLater.pipe(
            Stream.mapEffect(newer),
            Stream.filter((events) => events.length > 0),
            Stream.map((events): Page => ({ events, remaining: 0 }))
          )
          return Stream.concat(stored, later)
        }))

      return SyncHistory.of({
        backendId,
        head,
        withHead,
        rotatedFrom: (storeId) => Option.fromNullishOr(rotated.get(storeId)),
        append: (storeId, batch) => admitting.withPermit(append(storeId, batch)),
        appendLocal: append,
        read,
        about,
        holding,
        versionFiles,
        subscribe,
        pull
      })
    })

  static readonly layerNoDeps = Layer.effect(SyncHistory, SyncHistory.make(new Map()))

  // The history in a SQLite file. Tests pass ":memory:". It does not look at the file itself: `layerChecked` does.
  static readonly layer = (filename: string) =>
    SyncHistory.layerNoDeps.pipe(
      Layer.provide(SqliteMigrator.layer({ loader: migrations })),
      Layer.provide(SqliteClient.layer({ filename }))
    )

  // The history in a SQLite file, and a check that the file is the one the history was last opened from. A copy of the
  // file (a restore, a move to another disk) is another history to every device that synced with the original, so each
  // of its stores gets a new backend ID and a device that holds events of the original is refused as such (SPEC-116).
  // Only the file's inode is compared: SQLite writes the file in place, so the inode stays through every start, and a
  // copy made as a new file gets another. `mv` within one filesystem keeps it, rightly: it is the same history.
  static readonly layerChecked = (filename: string) =>
    Layer.effect(
      SyncHistory,
      Effect.gen(function*() {
        const sql = yield* SqlClient.SqlClient
        const fs = yield* FileSystem.FileSystem
        const crypto = yield* Crypto.Crypto
        const operationId = randomUUID()
        const info = yield* fs.stat(filename).pipe(Effect.orDie)
        const stores = yield* sql<{ store_id: string; backend_id: string }>`SELECT store_id, backend_id FROM stores`.pipe(
          Effect.orDie
        )
        const rotated = new Map<string, string>()
        const renewed = new Map<string, string>()
        let identity: "recorded" | "unchanged" | "copied" | "none" = "none"
        if (Option.isSome(info.ino)) {
          const inode = info.ino.value
          const recorded = yield* sql<{ inode: number }>`SELECT inode FROM history_file WHERE id = 1`.pipe(Effect.orDie)
          const record = sql`
            INSERT INTO history_file (id, inode) VALUES (1, ${inode}) ON CONFLICT (id) DO UPDATE SET inode = excluded.inode
          `
          if (recorded[0] === undefined) {
            yield* record.pipe(Effect.orDie)
            identity = "recorded"
          } else if (Number(recorded[0].inode) === inode) {
            identity = "unchanged"
          } else {
            identity = "copied"
            // One transaction: a start that stops halfway leaves the old IDs with the old inode, or the new with the new.
            const fresh = yield* Effect.forEach(stores, (row) => Effect.map(crypto.randomUUIDv7(), (id) => [row, id] as const))
            yield* sql.withTransaction(Effect.gen(function*() {
              for (const [row, id] of fresh) {
                yield* sql`UPDATE stores SET backend_id = ${id} WHERE store_id = ${row.store_id}`
              }
              yield* record
            })).pipe(Effect.orDie)
            for (const [row, id] of fresh) {
              rotated.set(row.store_id, row.backend_id)
              renewed.set(row.store_id, id)
            }
          }
        }
        pipelineTrace("SyncHistory", "SYNC_HISTORY_OPENED", {
          operation_id: operationId, identity, stores: stores.length
        }, 7)
        for (const [storeId, from] of rotated) {
          pipelineTrace("SyncHistory", "SYNC_BACKEND_ID_NEW", {
            operation_id: operationId, store: storeId, backend: renewed.get(storeId), reason: "file_copied", from
          }, 9)
        }
        return yield* SyncHistory.make(rotated)
      })
    ).pipe(
      Layer.provide(SqliteMigrator.layer({ loader: migrations })),
      Layer.provide(SqliteClient.layer({ filename }))
    )

  // The history in the configured data directory, created on first start.
  static readonly layerConfig = Layer.unwrap(Effect.gen(function*() {
    const path = yield* Path.Path
    return SyncHistory.layerChecked(path.join(yield* DataDir.ensured, "sync.sqlite"))
  }))
}
