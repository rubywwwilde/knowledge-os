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
import { type Crypto, Effect, Layer, ManagedRuntime } from "effect"
import { createSignal } from "solid-js"
import { makePace } from "./pace.ts"
import { schema } from "./schema.ts"
import { claimSession } from "./session.ts"
import { isReplacedHistory } from "./restored.ts"
import { whyFailed, whyStopped, whyWaiting } from "./stopped.ts"
import { EVERY, makeWatch } from "./unsaved.ts"
import { browserStore } from "../replica.ts"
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

// A page that is left can be kept whole by the browser, for Back. Its worker then sleeps with the one access handle of the Lake's file, and
// the page opened in its place waits for that file for good: in Safari, whenever another address of the app is opened in the same tab. So the
// worker ends with the page, as when the tab is closed, and a page that is shown again is loaded again (index.html). Until then it starts
// no other one: LiveStore takes the sleep for the end of the shared worker, and the page would lead once more in place of a tab that leads.
const left = new AbortController()
window.addEventListener("pagehide", (event) => { if (event.persisted) left.abort() })
const leaderWorker = (options: { readonly name: string }) => {
  left.signal.throwIfAborted()
  const worker = new LakeWorker(options)
  left.signal.addEventListener("abort", () => worker.terminate())
  return worker
}

// Chrome also keeps such a page's locks, up to ten minutes. So it gives back its place as the leading tab, or as one that waits to lead: no
// open tab would lead, and none would save or receive anything for that long. This stands here and not in the adapter's patch, because another
// patch means another lock file, and then an update asks the registry about every package while the app is closed.
type Hold = (lock: Lock | null) => unknown
const giveUpLead = (locks: LockManager) => {
  const ask = locks.request.bind(locks) as (name: string, ...rest: ReadonlyArray<LockOptions | Hold>) => Promise<unknown>
  const kept = new Promise<void>((resolve) => left.signal.addEventListener("abort", () => resolve()))
  locks.request = ((name: string, options: LockOptions | Hold, hold?: Hold) => {
    if (typeof options === "function" || hold === undefined) return ask(name, options)
    if (!name.startsWith("livestore-tab-lock-")) return ask(name, options, hold)
    const waiting = new AbortController()
    for (const signal of [options.signal, left.signal]) {
      if (signal?.aborted) waiting.abort(signal.reason)
      signal?.addEventListener("abort", () => waiting.abort(signal.reason))
    }
    // A request for a lock that is free at once takes no signal.
    return ask(name, options.ifAvailable === true ? options : { ...options, signal: waiting.signal }, (lock) => Promise.race([hold(lock), kept]))
      .catch((error: unknown) => left.signal.aborted ? new Promise<never>(() => {}) : Promise.reject(error))
  }) as LockManager["request"]
}
// A page at a plain http address of another device has no locks; the library then says that it can't open (stopped.ts, `whyFailed`).
if ((navigator.locks as LockManager | undefined) !== undefined) giveUpLead(navigator.locks)

// The Lake on this tab's own session (session.ts), of this page's workspace: the default's keeps
// the store ID and the sync address a browser has always had, another's has its own, so two
// workspaces open in one browser never share a copy (src/workspace.ts).
const LakeLive = Layer.unwrap(Effect.promise(claimSession).pipe(Effect.map((sessionId) =>
  LakeStore.layer(
    // During a reload the former worker may still hold the OPFS access handle.
    // A speculative local snapshot would advertise a usable Lake even if the
    // new leader then failed to open it. Wait for the leader's snapshot.
    makePersistedAdapter({
      storage: { type: "opfs" }, worker: leaderWorker, sharedWorker: LiveStoreSharedWorker, sessionId,
      experimental: { disableFastPath: true }
    }),
    {
      durability: "local",
      builtIns: "receive",
      schema,
      batchUpdates: pace.update,
      keepResults: pace.keeping,
      ...browserStore(workspace)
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
  // The store stopped after it opened, so the page takes no more changes. `unsaved` made before that weren't saved.
  | { readonly state: "stopped"; readonly message: string; readonly unsaved: number }

const [state, setState] = createSignal<LakeState>({ state: "starting" })
const [replaced, setReplaced] = createSignal(false)
// How many changes made on this page wait to be saved, once one of them has waited too long (unsaved.ts), otherwise 0.
const [waiting, setWaiting] = createSignal(0)

// Whether the tab stopped because the server's history was replaced, as a restore does (restored.ts).
export const lakeReplaced = (): boolean => replaced()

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

// That changes made on this page still wait to be saved, while they do and the store runs; otherwise undefined.
export const lakeWaiting = (): string | undefined => state().state === "ready" && waiting() > 0 ? whyWaiting(waiting()) : undefined

// How many changes made on this page before the stop aren't saved in this browser.
export const lakeUnsaved = (): number => {
  const current = state()
  return current.state === "stopped" ? current.unsaved : 0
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

// Opens this browser's copy of the Lake. The page calls it once, when it has decided to show the
// workspace (src/index.tsx): a page of a workspace the server doesn't have opens nothing, so no
// store is made for it in the browser's file system.
export const openLake = (): void => {
  // Only the page has text that was typed and not taken yet, so the browser asks before the page is left while a field or picker
  // holds some (src/screen/typed.ts), whatever the store does. LiveStore asks while a change isn't saved in this browser, but no
  // longer once it stopped. The page takes no change then, so an unsaved one can only be copied from it: it asks for those too.
  window.addEventListener("beforeunload", (event) => {
    if (lakeUnsaved() > 0 || document.querySelector("[data-typed]") !== null) event.preventDefault()
  })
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
      const watch = makeWatch()
      const watching = store.persisted ? setInterval(() => setWaiting(watch.look(store.unsavedChanges())), EVERY) : undefined
      void runtime.runPromise(store.stopped).then((stopped) => {
        clearInterval(watching)
        console.error("The Lake stopped", stopped)
        setReplaced(isReplacedHistory(stopped))
        const unsaved = store.unsaved()
        setState({ state: "stopped", message: whyStopped(stopped, unsaved), unsaved })
      })
    },
    (error: unknown) => {
      console.error(error)
      setState({ state: "failed", message: whyFailed(error) })
    }
  )
}

// Runs `effect` on the Lake at once and returns how it ended. It must not wait for anything: an
// operation in the browser is synchronous, so an effect that would wait ends as a defect.
export const runNow = <A, E>(effect: Effect.Effect<A, E, Services>) =>
  runtime.runSyncExit(effect.pipe(Effect.withSpan("web.runNow")))
