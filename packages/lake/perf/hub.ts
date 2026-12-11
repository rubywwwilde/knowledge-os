// Measures whether one object can gather tens of thousands of links with SQLite's memory and the
// time of a link staying flat (SPEC-100, AC-3). Each step links a new object to one object, the
// hub, through Values.add, one commit each, as the graph links every assertion to its status.
// `pnpm -F @knowledge-os/lake perf:hub` runs it, with 50,000 links unless LINKS names another
// number. It isn't part of `pnpm test`: it takes minutes, and timings on a busy machine say little.
//
// Every 1,000 links it prints one JSON line:
// - `sqlite_kib`: what SQLite holds in this session's WASM heap: the page cache, the schema and
//   the prepared statements of the session's database (`sqlite3_db_status`), and the SQL texts
//   wa-sqlite copied into the heap to prepare them and never freed (`leaked_kib`, the upstream
//   defect of SPEC-100 F3). This build keeps no global count (`sqlite3_memory_used` is always 0
//   in it: it is built without memory statistics), so the sum is made here. It doesn't grow in
//   steps;
// - `heap_mib`, the WASM heap's length, for the record only: Emscripten grows it in steps of up
//   to 96 MiB;
// - `rss_mib`, the process's resident memory;
// - `median_ms`, the median time of one link over those 1,000.
// At the end it checks the bounds of AC-3 and exits 1 when one fails or SQLite refused a read.
//
// The Lake is in memory and syncs with LiveStore's mock backend in this process, as
// perf/commits.ts explains.
import { NodeRuntime } from "@effect/platform-node"
import { makeAdapter } from "@livestore/adapter-node"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { StoreInternalsSymbol } from "@livestore/livestore"
import { Config, Console, Effect, Schema } from "effect"
import { Objects, Properties, Values } from "../src/operations/index.ts"
import { Store } from "../src/Store.ts"
import { lakeOn } from "../src/testing.ts"

class OutOfBounds extends Schema.TaggedError<OutOfBounds>()("OutOfBounds", { message: Schema.String }) {}

// The parts of wa-sqlite's Emscripten module this reads.
interface WasmModule {
  HEAPU8: Uint8Array
  HEAP32: Int32Array
  _malloc: (size: number) => number
  _sqlite3_malloc: (size: number) => number
  _sqlite3_db_status: (db: number, op: number, current: number, highwater: number, reset: number) => number
}

// The session's database, through LiveStore's internals, which a measurement may read.
const sessionDb = (store: Store["Service"]) => {
  const db = (store[StoreInternalsSymbol].sqliteDbWrapper as unknown as {
    readonly db: { readonly metadata: { readonly dbPointer: number; readonly vfs: { readonly _module: WasmModule } } }
  }).db
  return { module: db.metadata.vfs._module, pointer: db.metadata.dbPointer }
}

// Counts the bytes wa-sqlite's `statements` takes with `sqlite3_malloc` for the SQL text it
// prepares, from now on. It never frees them (its `finally` is commented out), so each one stays.
// Other blocks taken from JavaScript, such as a bound text, are freed inside SQLite, where no
// wrapper sees it, so only the SQL texts are counted, told apart by the function that asks.
const countingLeakedSql = (module: WasmModule) => {
  let leaked = 0
  const malloc = module._sqlite3_malloc
  module._sqlite3_malloc = (size) => {
    const pointer = malloc(size)
    // `statements` asks for a multiple of 4 (the text, rounded, and two pointers), so the stack,
    // which is slow to take, is read only then.
    if (size % 4 === 0 && new Error().stack?.includes(".statements") === true) leaked += size
    return pointer
  }
  return () => leaked
}

const SQLITE_DBSTATUS_CACHE_USED = 1
const SQLITE_DBSTATUS_SCHEMA_USED = 2
const SQLITE_DBSTATUS_STMT_USED = 3

const now = Effect.sync(() => performance.now())
const median = (values: ReadonlyArray<number>) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)]!

const measured = Effect.gen(function*() {
  const links = yield* Config.Int("LINKS").pipe(Config.withDefault(50_000))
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

  const hub = yield* Objects.create({ name: "Hub" })
  const { property } = yield* Properties.create({ id: hub.id, name: "Assertions" })

  const marks: Array<{ readonly links: number; readonly sqliteBytes: number; readonly medianMs: number }> = []
  let times: Array<number> = []
  let failure: string | null = null
  for (let i = 1; i <= links; i++) {
    const start = yield* now
    const added = yield* Values.add({ id: hub.id, propertyId: property.id, value: { newObject: `Assertion ${i}` } }).pipe(
      Effect.map(() => null),
      Effect.catchDefect((defect) => Effect.succeed(String((defect as { readonly message?: unknown })?.message ?? defect)))
    )
    if (added !== null) {
      failure = `link ${i}: ${added}`
      break
    }
    times.push((yield* now) - start)
    if (i % 1000 === 0) {
      const mark = { links: i, sqliteBytes: sqliteBytes(), medianMs: median(times) }
      marks.push(mark)
      times = []
      yield* Console.log(JSON.stringify({
        links: i,
        sqlite_kib: Math.round(mark.sqliteBytes / 1024),
        leaked_kib: Math.round(leaked() / 1024),
        heap_mib: Math.round(module.HEAPU8.length / 1048576),
        rss_mib: Math.round(process.memoryUsage().rss / 1048576),
        median_ms: Number(mark.medianMs.toFixed(2))
      }))
    }
  }
  if (failure !== null) {
    yield* Console.log(JSON.stringify({
      failed: failure.slice(0, 200),
      heap_mib: Math.round(module.HEAPU8.length / 1048576),
      rss_mib: Math.round(process.memoryUsage().rss / 1048576)
    }))
    return yield* new OutOfBounds({ message: "SQLite refused a link." })
  }

  // The bounds of AC-3, read where the run reached them.
  const at = (n: number) => marks.find((mark) => mark.links === n)
  const problems: Array<string> = []
  const [m10, m20, m40, last] = [at(10_000), at(20_000), at(40_000), marks.at(-1)]
  if (m10 !== undefined && last !== undefined && last.links > 10_000) {
    const perLink = (last.sqliteBytes - m10.sqliteBytes) / (last.links - 10_000)
    yield* Console.log(`SQLite memory from link 10,000 to ${last.links}: ${perLink.toFixed(0)} bytes a link`)
    if (perLink > 4096) problems.push("more than 4 KiB a link")
  }
  if (m10 !== undefined && m20 !== undefined && m40 !== undefined && last !== undefined && last.links === 50_000) {
    const early = m20.sqliteBytes - m10.sqliteBytes
    const late = last.sqliteBytes - m40.sqliteBytes
    yield* Console.log(`Growth over links 10,001-20,000: ${early} bytes; over 40,001-50,000: ${late} bytes`)
    if (late > 1.25 * Math.max(early, 0) && late > 0) problems.push("late growth above 1.25 times the early")
  }
  const second = at(2_000)
  if (second !== undefined && last !== undefined) {
    yield* Console.log(`Median link: ${second.medianMs.toFixed(2)} ms at 1,001-2,000, ${last.medianMs.toFixed(2)} ms at the last 1,000`)
    if (last.medianMs > 1.5 * second.medianMs) problems.push("the last links take above 1.5 times the early ones")
    if (last.medianMs > 25) problems.push("the last links take above 25 ms")
  }
  if (problems.length > 0) return yield* new OutOfBounds({ message: problems.join("; ") })
  yield* Console.log("Within the bounds.")
})

Effect.gen(function*() {
  const backend = yield* makeMockSyncBackend({ startConnected: true })
  const adapter = makeAdapter({
    storage: { type: "in-memory" },
    sync: { backend: () => backend.makeSyncBackend, onSyncError: "shutdown" }
  })
  yield* measured.pipe(Effect.provide(lakeOn(adapter)))
}).pipe(Effect.scoped, NodeRuntime.runMain)
