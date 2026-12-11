// Measures what one assertion of the graph costs SQLite's heap (SPEC-100, the leak of F3): the
// graph writes each one as an object of the type Assertion and then its values, one MCP call and
// so one commit each (apps/graph's `write_assertion`). Here the same operations run in the same
// order on the Lake, without MCP:
// - the assertion object, with its name;
// - links to six objects every assertion shares: its relation, its kind of time, its precision,
//   its reference rule and its status, members of the graph's vocabularies, and the day it was
//   recorded on;
// - its subject and its object, each one of a pool of invented objects;
// - its values of its own: the date it holds from, and five texts (as written, source, quote,
//   run, key).
// That is 16 commits, the shape of a claim with an object, one date and a quote.
//
// `pnpm -F @knowledge-os/lake perf:assertion` runs it, with 2,000 assertions unless ASSERTIONS
// names another number. It isn't part of `pnpm test`. Every 250 assertions it prints one JSON
// line with the same figures as perf/hub.ts, which explains them, and the events so far; at the
// end the bytes an assertion adds from the first 500 on. It checks no bound: its figures are
// for the record.
//
// The Lake is in memory and syncs with LiveStore's mock backend in this process, as
// perf/commits.ts explains.
import { NodeRuntime } from "@effect/platform-node"
import { makeAdapter } from "@livestore/adapter-node"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { EventSequenceNumber, StoreInternalsSymbol } from "@livestore/livestore"
import { Config, Console, Effect } from "effect"
import { Objects, Properties, Types, Values } from "../src/operations/index.ts"
import { Store } from "../src/Store.ts"
import { SystemTypeId } from "../src/SystemObjects.ts"
import { lakeOn } from "../src/testing.ts"

// The parts of wa-sqlite's Emscripten module this reads.
interface WasmModule {
  HEAPU8: Uint8Array
  HEAP32: Int32Array
  _malloc: (size: number) => number
  _sqlite3_malloc: (size: number) => number
  _sqlite3_db_status: (db: number, op: number, current: number, highwater: number, reset: number) => number
}

// As in perf/hub.ts: the session's database, and the SQL texts wa-sqlite's `statements` copies
// into the heap and never frees, the session's and the leader's (one module serves both).
const sessionDb = (store: Store["Service"]) => {
  const db = (store[StoreInternalsSymbol].sqliteDbWrapper as unknown as {
    readonly db: { readonly metadata: { readonly dbPointer: number; readonly vfs: { readonly _module: WasmModule } } }
  }).db
  return { module: db.metadata.vfs._module, pointer: db.metadata.dbPointer }
}

const countingLeakedSql = (module: WasmModule) => {
  let leaked = 0
  const malloc = module._sqlite3_malloc
  module._sqlite3_malloc = (size) => {
    const pointer = malloc(size)
    if (size % 4 === 0 && new Error().stack?.includes(".statements") === true) leaked += size
    return pointer
  }
  return () => leaked
}

const SQLITE_DBSTATUS_CACHE_USED = 1
const SQLITE_DBSTATUS_SCHEMA_USED = 2
const SQLITE_DBSTATUS_STMT_USED = 3

const plaintext = (text: string) => ({ text, formatId: SystemTypeId.plaintext })

const measured = Effect.gen(function*() {
  const assertions = yield* Config.Int("ASSERTIONS").pipe(Config.withDefault(2_000))
  const store = yield* Store
  const { module, pointer } = sessionDb(store)
  const leaked = countingLeakedSql(module)
  const out = module._malloc(8)
  const status = (op: number) => {
    module._sqlite3_db_status(pointer, op, out, out + 4, 0)
    return module.HEAP32[out >> 2]!
  }
  const sqliteBytes = () =>
    status(SQLITE_DBSTATUS_CACHE_USED) + status(SQLITE_DBSTATUS_SCHEMA_USED) + status(SQLITE_DBSTATUS_STMT_USED) + leaked()
  const events = () => EventSequenceNumber.Client.fromString(store.syncStatus().localHead).global

  // The graph's vocabulary, invented: the type Assertion and its properties.
  const assertion = yield* Types.create({ name: "Assertion" })
  const property = (name: string) =>
    Properties.create({ id: assertion.id, name }).pipe(Effect.map(({ property }) => property.id))
  const props = {
    subject: yield* property("subject"),
    relation: yield* property("relation"),
    object: yield* property("object"),
    validFrom: yield* property("valid from"),
    timeKind: yield* property("time kind"),
    precision: yield* property("precision"),
    asWritten: yield* property("as written"),
    referenceRule: yield* property("reference rule"),
    source: yield* property("source"),
    quote: yield* property("quote"),
    run: yield* property("run"),
    recordedOn: yield* property("recorded on"),
    key: yield* property("key"),
    status: yield* property("status")
  }
  const shared = {
    relation: (yield* Objects.create({ name: "works for" })).id,
    timeKind: (yield* Objects.create({ name: "time_kind.state" })).id,
    precision: (yield* Objects.create({ name: "date_precision.day" })).id,
    referenceRule: (yield* Objects.create({ name: "reference_rule.document_date" })).id,
    status: (yield* Objects.create({ name: "assertion_status.active" })).id
  }
  const pool = (name: string, size: number) =>
    Effect.forEach(Array.from({ length: size }, (_, i) => `${name} ${i}`), (each) =>
      Objects.create({ name: each }).pipe(Effect.map((made) => made.id)))
  const subjects = yield* pool("Person", 50)
  const objects = yield* pool("Organisation", 200)

  const write = (i: number) =>
    Effect.gen(function*() {
      const key = (i * 2654435761 % 2 ** 32).toString(16).padStart(16, "0")
      const day = `2025-${String(1 + i % 12).padStart(2, "0")}-${String(1 + i % 28).padStart(2, "0")}`
      const made = yield* Objects.create({
        name: `${key} · works for: Organisation ${i % 200} (${day}–)`,
        typeId: assertion.id
      })
      const add = (propertyId: string, value: Values.ValueInput) => Values.add({ id: made.id, propertyId, value })
      yield* add(props.subject, { objectId: subjects[i % subjects.length]! })
      yield* add(props.relation, { objectId: shared.relation })
      yield* add(props.object, { objectId: objects[i % objects.length]! })
      yield* add(props.validFrom, { date: day })
      yield* add(props.timeKind, { objectId: shared.timeKind })
      yield* add(props.precision, { objectId: shared.precision })
      yield* add(props.asWritten, plaintext(`since ${day}`))
      yield* add(props.referenceRule, { objectId: shared.referenceRule })
      yield* add(props.source, plaintext(`notes/invented-${i % 40}.md#${100 * i}-${100 * i + 240}`))
      yield* add(props.quote, plaintext(`Person ${i % 50} has worked for Organisation ${i % 200} since ${day}, the note says.`))
      yield* add(props.run, plaintext("run-0001"))
      yield* add(props.recordedOn, { date: "2026-12-10" })
      yield* add(props.key, plaintext(key))
      yield* add(props.status, { objectId: shared.status })
    })

  const marks: Array<{ readonly assertions: number; readonly sqlite: number; readonly leaked: number; readonly events: number }> = []
  for (let i = 1; i <= assertions; i++) {
    yield* write(i)
    if (i % 250 === 0) {
      const mark = { assertions: i, sqlite: sqliteBytes(), leaked: leaked(), events: events() }
      marks.push(mark)
      yield* Console.log(JSON.stringify({
        assertions: i,
        events: mark.events,
        sqlite_kib: Math.round(mark.sqlite / 1024),
        leaked_kib: Math.round(mark.leaked / 1024),
        heap_mib: Math.round(module.HEAPU8.length / 1048576),
        rss_mib: Math.round(process.memoryUsage().rss / 1048576)
      }))
    }
  }
  const first = marks.find((mark) => mark.assertions === 500)
  const last = marks.at(-1)
  if (first !== undefined && last !== undefined && last.assertions > first.assertions) {
    const n = last.assertions - first.assertions
    yield* Console.log(JSON.stringify({
      from: first.assertions,
      to: last.assertions,
      events_per_assertion: Number(((last.events - first.events) / n).toFixed(2)),
      leaked_bytes_per_assertion: Math.round((last.leaked - first.leaked) / n),
      sqlite_bytes_per_assertion: Math.round((last.sqlite - first.sqlite) / n),
      leaked_bytes_per_event: Math.round((last.leaked - first.leaked) / (last.events - first.events))
    }))
  }
})

const program = Effect.gen(function*() {
  const backend = yield* makeMockSyncBackend({ startConnected: true })
  const adapter = makeAdapter({
    storage: { type: "in-memory" },
    sync: { backend: () => backend.makeSyncBackend, onSyncError: "shutdown" }
  })
  yield* measured.pipe(Effect.provide(lakeOn(adapter)))
}).pipe(Effect.scoped)

NodeRuntime.runMain(program)
