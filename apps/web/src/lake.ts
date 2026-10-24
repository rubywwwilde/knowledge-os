// The Knowledge Lake in this browser. The browser keeps its own copy of the history and the
// tables (packages/lake on LiveStore), and the server will join later as one more device
// (MAR-117). Until sync exists, this browser's copy is the only one: clearing the site's data
// deletes it.
//
// The pages read the Lake synchronously through `read` and change it through `change`. Both
// go through the Lake service, the same operations MCP will call, so the rules are checked in
// one place.
import * as BrowserCrypto from "@effect/platform-browser/BrowserCrypto"
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { Lake } from "@knowledge-os/lake/Lake"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { tables } from "@knowledge-os/lake/Schema"
import { makePersistedAdapter } from "@livestore/adapter-web"
import LiveStoreSharedWorker from "@livestore/adapter-web/shared-worker?sharedworker"
import { queryDb } from "@livestore/livestore"
import { Cause, Effect, Exit, Layer, ManagedRuntime, Result, Schema } from "effect"
import { batch, createSignal } from "solid-js"
import LakeWorker from "./lake.worker.ts?worker"

const adapter = makePersistedAdapter({
  storage: { type: "opfs" },
  worker: LakeWorker,
  sharedWorker: LiveStoreSharedWorker
})

// Every change made here comes from the web app, on the owner's behalf.
const webApp = Layer.succeed(Caller, { channel: "ui", client: null, person: owner })

const runtime = ManagedRuntime.make(
  Lake.layer.pipe(
    Layer.provideMerge(LakeStore.layer(adapter, { batchUpdates: batch })),
    Layer.provide(BrowserCrypto.layer),
    Layer.merge(webApp)
  )
)

type LakeState =
  | { readonly state: "starting" }
  // `persisted` is false when the browser offers no private file system, as in a private
  // window: LiveStore then keeps everything in memory, and a reload loses it.
  | { readonly state: "ready"; readonly persisted: boolean }
  | { readonly state: "failed"; readonly message: string }

const [state, setState] = createSignal<LakeState>({ state: "starting" })

export const lakeReady = (): boolean => state().state === "ready"

// The reason this browser couldn't open the Lake, otherwise undefined.
export const lakeFailure = (): string | undefined => {
  const current = state()
  return current.state === "failed" ? current.message : undefined
}

export const lakeInMemory = (): boolean => {
  const current = state()
  return current.state === "ready" && !current.persisted
}

// Moves whenever a row of the Lake's tables changes, whether this tab, another tab or, later,
// sync changed it. `read` depends on it, so everything drawn from the Lake is drawn again.
//
// LiveStore re-runs a query when a table it reads is written, and tells subscribers only when
// the result differs. `total_changes()` counts the rows this tab's database has written, so it
// differs after every write; the subqueries are there only so that LiveStore knows which tables
// the query depends on.
const [changes, setChanges] = createSignal(0)

const changeCount = queryDb({
  query: `SELECT total_changes() AS rows, ${
    Object.values(tables).map((table) => `(SELECT count(*) FROM "${table.sqliteDef.name}")`).join(" + ")
  } AS total`,
  schema: Schema.Array(Schema.Struct({ rows: Schema.Int, total: Schema.Int }))
})

void runtime.runPromise(Effect.gen(function*() {
  const { store } = yield* LakeStore.LakeStore
  store.subscribe(changeCount, (result) => setChanges(result[0]?.rows ?? 0))
  return store.storageMode
})).then(
  (mode) => setState({ state: "ready", persisted: mode === "persisted" }),
  (error: unknown) => {
    console.error(error)
    setState({ state: "failed", message: error instanceof Error ? error.message : String(error) })
  }
)

type LakeService = Lake["Service"]

// A read of the Lake, drawn again whenever the Lake changes. Undefined when the read is
// refused, for example for an ID no object has. Call it only once the Lake is ready (Layout
// draws the pages only then).
export const read = <A, E>(f: (lake: LakeService) => Effect.Effect<A, E>): A | undefined => {
  changes()
  const exit = runtime.runSyncExit(Lake.use(f))
  if (Exit.isSuccess(exit)) return exit.value
  if (Result.isSuccess(Cause.findError(exit.cause))) return undefined
  throw Cause.squash(exit.cause)
}

// The outcome of a change: its result, or the refusal's message, which every Lake error writes
// for people, so the page shows it as it is.
export type Outcome<A> =
  | { readonly ok: true; readonly value: A }
  | { readonly ok: false; readonly message: string }

export const change = async <A, E extends { readonly message: string }>(
  f: (lake: LakeService) => Effect.Effect<A, E, Caller>
): Promise<Outcome<A>> => {
  const exit = await runtime.runPromiseExit(Lake.use(f))
  if (Exit.isSuccess(exit)) return { ok: true, value: exit.value }
  const refusal = Cause.findError(exit.cause)
  if (Result.isSuccess(refusal)) return { ok: false, message: refusal.success.message }
  console.error(Cause.squash(exit.cause))
  return { ok: false, message: "Something went wrong. The details are in the browser's console." }
}
