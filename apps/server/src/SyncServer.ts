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
import { BackendIdMismatchError, ServerAheadError, SyncBackend, UnknownError } from "@livestore/common"
import { EventSequenceNumber } from "@livestore/common/schema"
import { SyncMessage } from "@livestore/sync-cf/common"
import { Effect, Layer, Option, Schema, Stream } from "effect"
import { randomUUID } from "node:crypto"
import { Rpc, RpcGroup, RpcSerialization, RpcServer } from "effect/rpc"
import * as LocalOnly from "./LocalOnly.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { type Page, SyncHistory } from "./SyncHistory.ts"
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

export const SyncHandlers = SyncRpcs.toLayer(Effect.gen(function*() {
  const history = yield* SyncHistory
  // Each workspace's endpoint serves its own store alone (SPEC-102): a pull or push that names another store is refused
  // before the history is asked for that store's backend ID, which would add a row for it.
  const { storeId: ownStore } = yield* CurrentWorkspace
  const foreign = (storeId: string) =>
    storeId === ownStore ? Effect.void : Effect.fail(new UnknownError({ cause: "another workspace's store", note: "store_not_served" }))

  const mismatch = (expected: string, received: string) => new BackendIdMismatchError({ expected, received })

  // A refused request leaves a trace on the server too, since a stopped browser does not retry (SPEC-116).
  const refused = (storeId: string, rpc: "pull" | "push", fields: Record<string, string | number>) =>
    Effect.sync(() => pipelineTrace("SyncServer", "SYNC_REFUSED", { operation_id: randomUUID(), store: storeId, rpc, ...fields }, 9))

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
    "SyncWsRpc.Pull": ({ cursor, live, storeId }) =>
      Stream.unwrap(Effect.gen(function*() {
        yield* foreign(storeId)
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
    "SyncWsRpc.Push": ({ backendId: known, batch, storeId }) =>
      Effect.gen(function*() {
        yield* foreign(storeId)
        const backendId = yield* history.backendId(storeId)
        if (Option.isSome(known) && known.value !== backendId) {
          yield* refused(storeId, "push", { reason: "backend_id" })
          return yield* mismatch(backendId, known.value)
        }
        if (batch[0] !== undefined) yield* beyondHead(storeId, "push", backendId, batch[0].parentSeqNum)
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
