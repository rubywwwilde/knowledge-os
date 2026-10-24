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
import { Effect, Layer, Option, Ref, Schema, Stream } from "effect"
import { Rpc, RpcGroup, RpcSerialization, RpcServer } from "effect/rpc"
import * as LocalOnly from "./LocalOnly.ts"
import { type Received, SyncHistory } from "./SyncHistory.ts"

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

// Events per pull response, as in @livestore/sync-cf.
const pageSize = 100

export const SyncHandlers = SyncRpcs.toLayer(Effect.gen(function*() {
  const history = yield* SyncHistory

  const mismatch = (expected: string, received: string) => new BackendIdMismatchError({ expected, received })

  const response = (backendId: string, events: ReadonlyArray<Received>, remaining: number) =>
    SyncMessage.PullResponse.make({
      batch: events.map(({ event, receivedAt }) => ({
        eventEncoded: event,
        metadata: Option.some(SyncMessage.SyncMetadata.make({ createdAt: receivedAt }))
      })),
      pageInfo: remaining > 0 ? SyncBackend.pageInfoMoreKnown(remaining) : SyncBackend.pageInfoNoMore,
      backendId
    })

  return SyncRpcs.of({
    // The stored events after the device's cursor, a page at a time, then, for
    // a live pull, every event pushed from then on. The first page is sent
    // even when it is empty: it tells the device it has caught up.
    "SyncWsRpc.Pull": ({ cursor, live, storeId }) =>
      Stream.unwrap(Effect.gen(function*() {
        const backendId = yield* history.backendId(storeId)
        if (Option.isSome(cursor) && cursor.value.backendId !== backendId) {
          return yield* mismatch(backendId, cursor.value.backendId)
        }
        // Subscribed before reading, so an event pushed while the pages are
        // read is sent too. `sent` drops the ones the pages already held.
        const pushed = live ? yield* history.subscribe(storeId) : Stream.empty
        const sent = yield* Ref.make<number>(
          Option.match(cursor, {
            onNone: () => EventSequenceNumber.Client.ROOT.global,
            onSome: (at) => at.eventSequenceNumber
          })
        )
        const newer = (events: ReadonlyArray<Received>) =>
          Ref.modify(sent, (last): [ReadonlyArray<Received>, number] => {
            const fresh = events.filter(({ event }) => event.seqNum > last)
            return [fresh, fresh.at(-1)?.event.seqNum ?? last]
          })
        const stored = Stream.paginate(undefined, () =>
          Effect.gen(function*() {
            const { events, remaining } = yield* history.read(storeId, yield* Ref.get(sent), pageSize)
            yield* newer(events)
            return [[response(backendId, events, remaining)], remaining > 0 ? Option.some(undefined) : Option.none()] as const
          }))
        const later = pushed.pipe(
          Stream.mapEffect(newer),
          Stream.filter((events) => events.length > 0),
          Stream.map((events) => response(backendId, events, 0))
        )
        return Stream.concat(stored, later)
      })),
    "SyncWsRpc.Push": ({ backendId: known, batch, storeId }) =>
      Effect.gen(function*() {
        const backendId = yield* history.backendId(storeId)
        if (Option.isSome(known) && known.value !== backendId) return yield* mismatch(backendId, known.value)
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
