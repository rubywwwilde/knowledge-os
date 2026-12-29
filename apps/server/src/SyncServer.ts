// The sync server: the WebSocket endpoint through which every device's
// LiveStore exchanges events (docs/events.md, "How the history works"). The
// browser connects with LiveStore's ready-made client, `makeWsSync` from
// @livestore/sync-cf, so this endpoint speaks that client's protocol: two Effect
// RPCs over one WebSocket, a pull that streams events and a push.
//
// Effect marks its RPC modules unstable. That protocol is what LiveStore's
// client speaks, and the catalog pins Effect to the version LiveStore is built
// on, so a breaking change arrives only with an upgrade of both.
// @effect-diagnostics unstableApiUsage:off
import { schema as lakeSchema } from "@knowledge-os/lake/Schema"
import { BackendIdMismatchError, ServerAheadError, SyncBackend, UnknownError } from "@livestore/common"
import { EventSequenceNumber, type LiveStoreEvent } from "@livestore/common/schema"
import { SyncMessage } from "@livestore/sync-cf/common"
import { Effect, Layer, Option, Predicate, Schema, Stream } from "effect"
import { randomUUID } from "node:crypto"
import { Rpc, RpcGroup, RpcSerialization, RpcServer } from "effect/rpc"
import * as LocalOnly from "./LocalOnly.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { type Page, SyncHistory } from "./SyncHistory.ts"
import { updateEnded, updatePaused } from "./UpdatePause.ts"
import { CurrentWorkspace } from "./Workspace.ts"

// The protocol of `makeWsSync`. @livestore/sync-cf exports the messages but not
// the RPC group, so the group is repeated here: the tags, payloads and errors
// must stay exactly those of `SyncWsRpc` in @livestore/sync-cf's
// src/common/ws-rpc-schema.ts. Check them when LiveStore is upgraded.
export class SyncRpcs extends RpcGroup.make(
  Rpc.make("SyncWsRpc.Pull", {
    payload: Schema.Struct({
      storeId: Schema.String,
      payload: Schema.optional(Schema.Json),
      // Whether the pull stays open and sends events as they are pushed.
      live: Schema.Boolean,
      ...SyncMessage.PullRequest.fields
    }),
    success: SyncMessage.PullResponse,
    error: Schema.Union([UnknownError, BackendIdMismatchError]),
    stream: true
  }),
  Rpc.make("SyncWsRpc.Push", {
    payload: Schema.Struct({
      storeId: Schema.String,
      payload: Schema.optional(Schema.Json),
      ...SyncMessage.PushRequest.fields
    }),
    success: SyncMessage.PushAck,
    error: Schema.Union([UnknownError, ServerAheadError, BackendIdMismatchError])
  })
) {}

// How the server's own copy of the Lake reads each event's args when it loads the history: by the definition under the event's
// name, as LiveStore does (@livestore/common, src/materializer-helper.ts). An optional field this version doesn't know is no
// obstacle (docs/events.md, "Rules for every event").
const readers = new Map([...lakeSchema.eventsDefsMap].map(([name, definition]) => [name, Schema.decodeUnknownOption(definition.schema)]))
const isReadable = ({ name, args }: LiveStoreEvent.Global.Encoded) => Option.isSome(readers.get(name)?.(args) ?? Option.none())

export const SyncHandlers = SyncRpcs.toLayer(Effect.gen(function*() {
  const history = yield* SyncHistory
  // Each workspace's endpoint serves its own store alone (SPEC-102): a pull or push that names another store is refused
  // before the history is asked for that store's backend ID, which would add a row for it.
  const { storeId: ownStore, replica } = yield* CurrentWorkspace
  const foreign = (storeId: string) =>
    storeId === ownStore ? Effect.void : Effect.fail(new UnknownError({ cause: "another workspace's store", note: "store_not_served" }))

  const mismatch = (expected: string, received: string) => new BackendIdMismatchError({ expected, received })

  // A refused request leaves a trace on the server too, since a stopped browser does not retry (SPEC-116). For the same reason
  // none is refused while an update or a change of the store can still be undone (UpdatePause.ts): this may be the store that
  // is about to be left, and the browser may belong to the one that comes back.
  const refused = (storeId: string, rpc: "pull" | "push", fields: Record<string, string | number>) =>
    Effect.andThen(
      updateEnded,
      Effect.sync(() => pipelineTrace("SyncServer", "SYNC_REFUSED", { operation_id: randomUUID(), store: storeId, rpc, ...fields }, 9))
    )

  const checkReplica = Effect.fnUntraced(function*(rpc: "pull" | "push", payload: unknown) {
    const claimed = Predicate.hasProperty(payload, "replica") ? payload.replica : undefined
    if (claimed === replica) return
    yield* refused(ownStore, rpc, { reason: "installation_changed" })
    return yield* mismatch("current installation", "another installation")
  })

  // A device whose position is past the store's last event holds events this history does not have: another history
  // (a restored copy of the file), or events the server lost. On one history a cursor is a number the server once sent,
  // and a first parent is the upstream head or the last event of a batch the server acknowledged, so neither is beyond
  // the head. The head is read outside `append`'s lock: it only grows, so a head read too low can only refuse a device
  // that does not belong to this history anyway.
  const beyondHead = (storeId: string, rpc: "pull" | "push", backendId: string, at: number) =>
    Effect.gen(function*() {
      const head = yield* history.head(storeId)
      if (at <= head) return
      yield* refused(storeId, rpc, { reason: "beyond_head", at, head })
      return yield* mismatch(backendId, backendId)
    })

  // A page of a later version can still be open after an update was undone, on the same history. The server's own copy of the
  // Lake stops at an event it can't decode, and then the server doesn't start again, so a batch with one is not stored.
  // LiveStore passes over an event whose name it doesn't know, but that one is refused too: acknowledged, the change would
  // be nowhere in the version that runs. The answer stops the page, once, and `received` says why. The page keeps its changes
  // and sends them when a version that reads them serves this history. The server's own changes don't come this way.
  const unreadable = Effect.fnUntraced(function*(storeId: string, backendId: string, batch: ReadonlyArray<LiveStoreEvent.Global.Encoded>) {
    const event = batch.find((event) => !isReadable(event))
    if (event === undefined) return
    yield* refused(storeId, "push", { reason: "event_unreadable", event: readers.has(event.name) ? event.name : "unknown" })
    return yield* mismatch(backendId, "event_unreadable")
  })

  // While an update can still be undone (UpdatePause.ts), a push waits: acknowledged, its events would be lost with the
  // copy's return, and refused, it would stop that browser for good. The browser keeps the changes and, when the server
  // stops meanwhile, sends them again to the next one. That one takes them if it serves the same history. An undone update of
  // an ordinary install returns a copy, which is the same history when the failed version had added nothing to it
  // (apps/updater/ops.py, `keep_identity`; SyncHistory.ts, `layerChecked`). One of a protected install leaves the store itself
  // in place when neither the history nor a schema had changed. In every other case the returned history has a new backend
  // ID: it refuses the changes, and they stay in the browser. The wait is the request's own fiber and comes before the
  // history is asked for anything, so other requests, pulls on the same socket and a stop go on.
  const afterUpdate = Effect.fnUntraced(function*(events: number) {
    if (!updatePaused()) return
    yield* Effect.sync(() =>
      pipelineTrace("SyncServer", "SYNC_PUSH_HELD", { operation_id: randomUUID(), store: ownStore, events }, 8))
    yield* updateEnded
  })

  const response = (backendId: string, { events, remaining }: Page) =>
    SyncMessage.PullResponse.make({
      batch: events.map(({ event, receivedAt }) => ({
        eventEncoded: event,
        metadata: Option.some(SyncMessage.SyncMetadata.make({ createdAt: receivedAt }))
      })),
      pageInfo: remaining > 0 ? SyncBackend.pageInfoMoreKnown(remaining) : SyncBackend.pageInfoNoMore,
      backendId
    })

  return SyncRpcs.of({
    // The device's pull from its cursor (SyncHistory.pull).
    "SyncWsRpc.Pull": ({ cursor, live, storeId, payload }) =>
      Stream.unwrap(Effect.gen(function*() {
        yield* foreign(storeId)
        yield* checkReplica("pull", payload)
        const backendId = yield* history.backendId(storeId)
        if (Option.isSome(cursor) && cursor.value.backendId !== backendId) {
          yield* refused(storeId, "pull", { reason: "backend_id" })
          return yield* mismatch(backendId, cursor.value.backendId)
        }
        if (Option.isSome(cursor)) yield* beyondHead(storeId, "pull", backendId, cursor.value.eventSequenceNumber)
        const after = Option.match(cursor, {
          onNone: () => EventSequenceNumber.Client.ROOT.global,
          onSome: (at) => at.eventSequenceNumber
        })
        return history.pull(storeId, after, live).pipe(Stream.map((page) => response(backendId, page)))
      })),
    "SyncWsRpc.Push": ({ backendId: known, batch, storeId, payload }) =>
      Effect.gen(function*() {
        yield* afterUpdate(batch.length)
        yield* foreign(storeId)
        yield* checkReplica("push", payload)
        const backendId = yield* history.backendId(storeId)
        if (Option.isSome(known) && known.value !== backendId) {
          yield* refused(storeId, "push", { reason: "backend_id" })
          return yield* mismatch(backendId, known.value)
        }
        if (batch[0] !== undefined) yield* beyondHead(storeId, "push", backendId, batch[0].parentSeqNum)
        yield* unreadable(storeId, backendId, batch)
        yield* history.append(storeId, batch)
        return SyncMessage.PushAck.make({})
      })
  })
}))

// The endpoint at `/sync`, without the history, so tests and main.ts can
// provide it. Only pages and programs on this machine reach it (LocalOnly.ts):
// a browser opening a WebSocket sends its page's origin like any request.
export const SyncRoutes = RpcServer.layerHttp({ group: SyncRpcs, path: "/sync", protocol: "websocket" }).pipe(
  Layer.provide([SyncHandlers, RpcSerialization.layerJson, LocalOnly.layer])
)
