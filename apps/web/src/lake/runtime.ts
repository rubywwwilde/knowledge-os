// The Knowledge Lake in this browser. The browser keeps its own copy of the history and the
// tables (packages/lake on LiveStore) and syncs it through the server (worker.ts). Clearing the
// site's data deletes this copy and the changes it hasn't sent yet.
//
// Operations run synchronously here: in the browser an operation returns once its events are in
// this tab's tables, without waiting for the disk (packages/lake, `Durability`), so a key press
// is handled before the next one. LiveStore warns before the page is left while events are still
// on their way to the disk.
import * as BrowserCrypto from "@effect/platform-browser/BrowserCrypto"
import { Caller, owner } from "@knowledge-os/lake/Caller"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import type { Lake } from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { makePersistedAdapter } from "@livestore/adapter-web"
import LiveStoreSharedWorker from "@livestore/adapter-web/shared-worker?sharedworker"
import { type Crypto, Effect, Layer, ManagedRuntime, Predicate } from "effect"
import { createSignal } from "solid-js"
import { makePace } from "./pace.ts"
import { schema } from "./schema.ts"
import { claimSession } from "./session.ts"
import { workspace } from "../workspace.ts"
import { render, rendering } from "./updates.ts"
import LakeWorker from "./worker.ts?worker"

let opened: LakeStore.LakeStore["Service"] | undefined

// Whatever LiveStore tells the page after a commit is drawn as one render (updates.ts), and the
// page rests between the changes that come by sync (pace.ts).
const pace = makePace({
  now: () => performance.now(),
  later: (go, ms) => void setTimeout(go, ms),
  render,
  rendering,
  refresh: () => opened?.refresh()
})

// The Lake on this tab's own session (session.ts), of this page's workspace: the default's keeps
// the store ID and the sync address a browser has always had, another's has its own, so two
// workspaces open in one browser never share a copy (src/workspace.ts).
const LakeLive = Layer.unwrap(Effect.promise(claimSession).pipe(Effect.map((sessionId) =>
  LakeStore.layer(
    makePersistedAdapter({ storage: { type: "opfs" }, worker: LakeWorker, sharedWorker: LiveStoreSharedWorker, sessionId }),
    {
      durability: "local",
      builtIns: "receive",
      schema,
      batchUpdates: pace.update,
      keepResults: pace.keeping,
      storeId: workspace.storeId,
      syncPayload: workspace.syncPayload
    }
  )
)))

// Every change made here comes from the web app, on the owner's behalf.
const webApp = Layer.succeed(Caller, { channel: "ui", client: null, person: owner, run: null })

// What the command bus runs screen commands with (src/screen/CommandBus.ts); Crypto makes the
// IDs of new rows.
export type Services = Lake | LakeStore.LakeStore | Caller | Crypto.Crypto

const runtime = ManagedRuntime.make(LakeLive.pipe(Layer.provideMerge(BrowserCrypto.layer), Layer.merge(webApp)))

type LakeState =
  | { readonly state: "starting" }
  // Open, but a new browser: it waits for the server's history, which brings the built-in objects.
  | { readonly state: "receiving" }
  // `persisted` is false when the browser offers no private file system, as in a private
  // window: LiveStore then keeps everything in memory, and a reload loses it.
  | { readonly state: "ready"; readonly persisted: boolean }
  | { readonly state: "failed"; readonly message: string }
  // The store stopped after it opened, so changes made from now on aren't saved.
  | { readonly state: "stopped"; readonly message: string }

const [state, setState] = createSignal<LakeState>({ state: "starting" })

export const lakeReady = (): boolean => {
  const current = state().state
  return current === "ready" || current === "stopped"
}

// The reason this browser couldn't open the Lake, otherwise undefined.
export const lakeFailure = (): string | undefined => {
  const current = state()
  return current.state === "failed" ? current.message : undefined
}

// Why this browser stopped saving changes to the Lake, otherwise undefined.
export const lakeStopped = (): string | undefined => {
  const current = state()
  return current.state === "stopped" ? current.message : undefined
}

// Whether this browser is getting the Lake from the server for the first time.
export const lakeReceiving = (): boolean => state().state === "receiving"

export const lakeInMemory = (): boolean => {
  const current = state()
  return current.state === "ready" && !current.persisted
}

// The open Lake. Call it only once the Lake is ready (Layout draws the pages only then).
export const lake = (): LakeStore.LakeStore["Service"] => {
  if (opened === undefined) throw new Error("The Lake isn't open yet")
  return opened
}

// What a stopped store says about why, for people.
const whyStopped = (stopped: LakeStore.Stopped): string => {
  const tag = Predicate.hasProperty(stopped, "_tag") ? String(stopped._tag) : ""
  if (tag.includes("BackendIdMismatch")) {
    return "The server's history was replaced, so this browser stopped syncing. Its changes are kept; clear the site's data to sync again."
  }
  const detail = Predicate.hasProperty(stopped, "message") ? String(stopped.message) : tag
  return `This browser stopped saving the Knowledge Lake${detail === "" ? "" : ` (${detail})`}. Changes made from now on aren't saved; reload the page.`
}

// Opens this browser's copy of the Lake. The page calls it once, when it has decided to show the
// workspace (src/index.tsx): a page of a workspace the server doesn't have opens nothing, so no
// store is made for it in the browser's file system.
export const openLake = (): void => {
  void runtime.runPromise(Effect.gen(function*() {
    return yield* LakeStore.LakeStore
  })).then(
    (store) => {
      opened = store
      // The built-in objects come from the server (packages/lake, LakeStore.ts, `builtIns`). A
      // browser that has them opens at once; a new one waits for its first sync.
      const ready = () => setState({ state: "ready", persisted: store.persisted })
      const builtIn = store.live(Queries.object, SystemTypeId.object)
      if (store.read(builtIn) !== undefined) ready()
      else {
        setState({ state: "receiving" })
        let stop: (() => void) | undefined
        stop = store.subscribe(builtIn, (found) => {
          if (found === undefined || state().state !== "receiving") return
          ready()
          queueMicrotask(() => stop?.())
        })
      }
      void runtime.runPromise(store.stopped).then((stopped) => {
        console.error("The Lake stopped", stopped)
        setState({ state: "stopped", message: whyStopped(stopped) })
      })
    },
    (error: unknown) => {
      console.error(error)
      setState({ state: "failed", message: error instanceof Error ? error.message : String(error) })
    }
  )
}

// Runs `effect` on the Lake at once and returns how it ended. It must not wait for anything: an
// operation in the browser is synchronous, so an effect that would wait ends as a defect.
export const runNow = <A, E>(effect: Effect.Effect<A, E, Services>) =>
  runtime.runSyncExit(effect.pipe(Effect.withSpan("web.runNow")))
