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
import { Duration, Effect, FileSystem, Layer, Option, Path, Stream, SubscriptionRef } from "effect"
import * as DataDir from "./DataDir.ts"
import { type Page, SyncHistory } from "./SyncHistory.ts"
import { CurrentWorkspace } from "./Workspace.ts"

// The copy's client ID in the history, so its events say they came from the
// server.
export const clientId = "server"

// A SyncBackend on the history in this process. It is connected from the start:
// LiveStore applies pulled events only while the backend says it is connected,
// so the copy catches up with what the browsers did while the server was down
// as soon as it boots.
const inProcess = (history: SyncHistory["Service"]): SyncBackend.SyncBackendConstructor => ({ storeId }) =>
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
      pull: (cursor, options) =>
        history.pull(
          storeId,
          Option.match(cursor, { onNone: () => 0, onSome: (at) => at.eventSequenceNumber }),
          options?.live ?? false
        ).pipe(Stream.map(item)),
      push: (batch) => Effect.asVoid(history.append(storeId, batch)),
      metadata: { name: "in-process", description: "The sync history in the server process" },
      supports: { pullPageInfoKnown: true, pullLive: true }
    })
  })

// The copy in `directory`. It boots only after it has pulled everything the
// history holds, so MCP never answers from a copy that is behind, and a first
// boot finds the built-in objects already there instead of adding its own
// (LakeStore.ts). The history is in this process, so the wait is short.
// `storeId` is the workspace's (Workspace.ts): `firstSpaceId` for the default.
export const layer = (directory: string, storeId: string = LakeStore.firstSpaceId) =>
  Layer.unwrap(Effect.gen(function*() {
    const history = yield* SyncHistory
    const adapter = makeAdapter({
      storage: { type: "fs", baseDirectory: directory },
      clientId,
      sync: {
        backend: inProcess(history),
        initialSyncOptions: { _tag: "Blocking", timeout: Duration.toMillis(Duration.seconds(30)) },
        // A copy that can't sync would let agents work on a Lake that falls
        // ever further behind, so it stops instead.
        onSyncError: "shutdown"
      }
    })
    // An agent's change is on disk before its tool answers, so a server that stops right after
    // keeps it.
    return LakeStore.layer(adapter, { durability: "disk", storeId }).pipe(Layer.provide(NodeCrypto.layer))
  }))

// The copy in the data directory, under `lake/<backend ID>/`. A new history,
// for example after `sync.sqlite` was deleted, has a new backend ID, so the
// copy starts afresh from it rather than holding events the history never had.
// The copies of earlier histories are deleted. The store is the workspace's
// own (SPEC-102): each workspace's data directory holds its own history and copy.
export const layerConfig = Layer.unwrap(Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const history = yield* SyncHistory
  const { storeId } = yield* CurrentWorkspace
  const copies = path.join(yield* DataDir.ensured, "lake")
  const backendId = yield* history.backendId(storeId)
  yield* fs.makeDirectory(copies, { recursive: true })
  for (const entry of yield* fs.readDirectory(copies)) {
    if (entry !== backendId) yield* fs.remove(path.join(copies, entry), { recursive: true })
  }
  return layer(path.join(copies, backendId), storeId)
}))
