// The server's own copy of the Knowledge Lake: one more device, with its copy on
// disk in the data directory, which MCP reads and changes through the same
// operations as the web app (packages/lake). It runs in the server process but
// syncs like any device. It reaches the history through SyncHistory directly
// instead of a WebSocket, because a LiveStore store can't itself serve other
// devices, so the history and this copy stay two things.
import { NodeCrypto } from "@effect/platform-node"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { makeAdapter } from "@livestore/adapter-node"
import { SyncBackend } from "@livestore/common"
import { Cause, Clock, Duration, Effect, FileSystem, Layer, Option, Path, Predicate, Schema, Stream, SubscriptionRef } from "effect"
import { randomUUID } from "node:crypto"
import { rmSync } from "node:fs"
import * as DataDir from "./DataDir.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { type Page, SyncHistory } from "./SyncHistory.ts"
import { CurrentWorkspace } from "./Workspace.ts"

// The copy's client ID in the history, so its events say they came from the
// server.
export const clientId = "server"

// How far the copy's first pull has gone, noted by the backend as it hands pages over. A page handed over is not yet
// applied: this is the figure for the log and for the check that the last page went out, never the copy's own head.
interface Progress {
  started: boolean
  // The cursor of the first pull: the copy's head before it, 0 for a new copy.
  cursor: number
  // The events of the stored pages handed over so far.
  handed: number
  // Whether the stored page with nothing after it (the last) has been handed over.
  lastPage: boolean
  // The last sequence number of the stored pages handed over.
  last: number
}

// The errors of a store that shut down during its boot (LakeStore.ts).
const shutdownTags = new Set(["StoreShutdownDuringBoot", "BackendIdMismatchError", "MaterializeError", "UnknownError"])

// The wait for the copy to hold the history is a guard against a wait that cannot end, not an expected duration.
const defaultTimeout = Duration.hours(24)

// The copy booted, but does not hold the history: the timeout fired before the last page went out, or while a page was
// being applied. Nothing is given out from such a copy.
export class ServerLakeNotCaughtUp extends Schema.TaggedError<ServerLakeNotCaughtUp>()("ServerLakeNotCaughtUp", {
  failed: Schema.Literals(["last_page_not_handed", "not_applied"])
}) {}

// A SyncBackend on the history in this process. It is connected from the start:
// LiveStore applies pulled events only while the backend says it is connected,
// so the copy catches up with what the browsers did while the server was down
// as soon as it boots.
const inProcess = (history: SyncHistory["Service"], progress: Progress): SyncBackend.SyncBackendConstructor => ({ storeId }) =>
  Effect.gen(function*() {
    const isConnected = yield* SubscriptionRef.make(true)
    // As the sync endpoint answers a pull, so a cursor means the same here.
    const item = ({ events, remaining }: Page): SyncBackend.PullResItem => ({
      batch: events.map(({ event, receivedAt }) => ({ eventEncoded: event, metadata: Option.some({ createdAt: receivedAt }) })),
      pageInfo: remaining > 0 ? SyncBackend.pageInfoMoreKnown(remaining) : SyncBackend.pageInfoNoMore
    })
    return SyncBackend.of({
      connect: Effect.void,
      ping: Effect.void,
      isConnected,
      pull: (cursor, options) => {
        const after = Option.match(cursor, { onNone: () => 0, onSome: (at) => at.eventSequenceNumber })
        // Only the first pull is noted. Later pulls are reconnects of a copy that has booted.
        const noted = !progress.started
        if (noted) {
          progress.started = true
          progress.cursor = after
          progress.last = after
        }
        return history.pull(storeId, after, options?.live ?? false).pipe(
          Stream.tap((page) =>
            Effect.sync(() => {
              if (!noted || progress.lastPage) return
              progress.handed += page.events.length
              progress.last = page.events.at(-1)?.event.seqNum ?? progress.last
              // Pages pushed later come through the live pull with nothing after them too, but the stored
              // pages end with the first page that has nothing after it.
              if (page.remaining === 0) progress.lastPage = true
            })
          ),
          Stream.map(item)
        )
      },
      push: (batch) => Effect.asVoid((history.appendLocal ?? history.append)(storeId, batch)),
      metadata: { name: "in-process", description: "The sync history in the server process" },
      supports: { pullPageInfoKnown: true, pullLive: true }
    })
  })

// The copy in `directory`. It boots only after it has pulled everything the history holds, and is given out only once
// it does: its applied head must reach the last event of the stored pages, and the last page must have gone out, or
// the layer fails, rather than giving MCP and the folder watch a partial copy (SPEC-116). A first boot then finds the
// built-in objects already there instead of adding its own (LakeStore.ts). The history is in this process, but a copy
// that must replay a large one can take a while: the timeout is a guard, not an expected duration.
// `storeId` is the workspace's (Workspace.ts): `firstSpaceId` for the default. `from` says where the directory came
// from, for the log only.
export const layer = (
  directory: string,
  storeId: string = LakeStore.firstSpaceId,
  options: { readonly setupClient?: string; readonly receiveOnly?: boolean; readonly timeout?: Duration.Duration; readonly from?: "kept" | "carried" | "new" } = {}
) =>
  Layer.effectContext(Effect.gen(function*() {
    const history = yield* SyncHistory
    const operationId = randomUUID()
    const started = yield* Clock.currentTimeMillis
    const elapsed = Effect.map(Clock.currentTimeMillis, (now) => now - started)
    const progress: Progress = { started: false, cursor: 0, handed: 0, lastPage: false, last: 0 }
    const adapter = makeAdapter({
      storage: { type: "fs", baseDirectory: directory },
      clientId: options.setupClient ?? clientId,
      sync: {
        backend: inProcess(history, progress),
        initialSyncOptions: { _tag: "Blocking", timeout: Duration.toMillis(options.timeout ?? defaultTimeout) },
        // A copy that can't sync would let agents work on a Lake that falls
        // ever further behind, so it stops instead.
        onSyncError: "shutdown"
      }
    })
    const backend = yield* history.backendId(storeId)
    // A copy that did not catch up is removed once its store has closed (this finalizer is registered first, so it runs
    // last): it may hold built-in objects it made on a partial copy, and the history holds every acknowledged event, so
    // the next start builds it afresh.
    let incomplete = false
    yield* Effect.addFinalizer(() =>
      Effect.sync(() => {
        if (incomplete && !options.setupClient) rmSync(directory, { recursive: true, force: true })
      })
    )
    // Every 10 s while the first pull runs, how many events were handed to the copy and how many the history holds.
    const reporting = Effect.forever(Effect.gen(function*() {
      yield* Effect.sleep(Duration.seconds(10))
      if (!progress.started) return
      pipelineTrace("ServerLake", "SERVER_LAKE_SYNCING", {
        operation_id: operationId, store: storeId, backend, handed: progress.cursor + progress.handed,
        head: yield* history.head(storeId), elapsed_ms: yield* elapsed
      }, 7)
    }))
    // An agent's change is on disk before its tool answers, so a server that stops right after
    // keeps it.
    const booting = Layer.build(LakeStore.layer(adapter, { durability: "disk", builtIns: options.receiveOnly ? "receive" : "create", storeId, failBootOnShutdown: true }).pipe(Layer.provide(NodeCrypto.layer)))
    const context = yield* Effect.raceFirst(booting, reporting).pipe(
      // A defect is logged too. The reason follows the error's tag: the store's shutdown, in any of the ways it ends, is
      // `shutdown_during_boot`; anything else is `boot_failed`.
      Effect.tapCause((cause) =>
        // A boot that was only interrupted (a sibling workspace failed, the server is stopping) did not fail.
        Cause.hasInterruptsOnly(cause) ? Effect.void : Effect.sync(() => {
          const error = Cause.squash(cause)
          const tag = Predicate.hasProperty(error, "_tag") ? String(error._tag) : "defect"
          pipelineTrace("ServerLake", "SERVER_LAKE_FAILED", {
            operation_id: operationId, store: storeId, backend,
            reason: shutdownTags.has(tag) ? "shutdown_during_boot" : "boot_failed", error: tag
          }, 10)
        })
      )
    )
    // The boot returned: either the copy holds the history the pull began with, or the timeout let it go on.
    const applied = yield* LakeStore.appliedHead.pipe(Effect.provideContext(context))
    if (!progress.lastPage || applied < progress.last) {
      const failed = progress.lastPage ? "not_applied" : "last_page_not_handed"
      pipelineTrace("ServerLake", "SERVER_LAKE_NOT_CAUGHT_UP", {
        operation_id: operationId, store: storeId, backend, failed, applied, last: progress.last
      }, 10)
      incomplete = true
      return yield* new ServerLakeNotCaughtUp({ failed })
    }
    pipelineTrace("ServerLake", "SERVER_LAKE_READY", {
      operation_id: operationId, store: storeId, backend, from: options.from ?? "new", start: progress.cursor, applied,
      duration_ms: yield* elapsed
    }, 8)
    return context
  }))

// The copy in the data directory, under `lake/<backend ID>/`. A new history,
// for example after `sync.sqlite` was deleted, has a new backend ID, so the
// copy starts afresh from it rather than holding events the history never had.
// A history that got new IDs because its file was copied (SyncHistory.layerChecked) brings its copy along, which
// came with it in the same copy of the data directory: the directory is renamed to the new ID instead of being
// rebuilt by replaying the history. LiveStore accepts it under the new name, because nothing in it depends on the name
// (the node adapter only joins the store ID to the base directory, and the in-process backend never touches the
// eventlog's backend ID). The copies of other histories are deleted. The store is the workspace's
// own (SPEC-102): each workspace's data directory holds its own history and copy.
export const layerConfig = Layer.unwrap(Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const history = yield* SyncHistory
  const { storeId } = yield* CurrentWorkspace
  const copies = path.join(yield* DataDir.ensured, "lake")
  const backendId = yield* history.backendId(storeId)
  yield* fs.makeDirectory(copies, { recursive: true })
  let from: "kept" | "carried" | "new" = "new"
  if (yield* fs.exists(path.join(copies, backendId))) {
    from = "kept"
  } else {
    const old = history.rotatedFrom(storeId)
    if (Option.isSome(old)) {
      const kind = yield* fs.stat(path.join(copies, old.value)).pipe(
        Effect.map((info) => info.type),
        Effect.orElseSucceed(() => undefined)
      )
      if (kind === "Directory") {
        yield* fs.rename(path.join(copies, old.value), path.join(copies, backendId))
        from = "carried"
      }
    }
  }
  for (const entry of yield* fs.readDirectory(copies)) {
    if (entry !== backendId) yield* fs.remove(path.join(copies, entry), { recursive: true })
  }
  return layer(path.join(copies, backendId), storeId, { from })
}))
