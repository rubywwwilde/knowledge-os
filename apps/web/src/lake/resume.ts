// The browser's exchange with the sync server, made to resume after the connection it runs on is lost.
// It lives apart from worker.ts, which starts LiveStore's worker on import, so that a test can run it.
//
// LiveStore's sync client (`@livestore/sync-cf` 0.5.0) has its socket client (`@livestore/utils` 0.5.0,
// effect/RpcClient.js) ping the server every 10 seconds, and close the socket when no frame at all has come between two
// pings. The socket client then marks the backend as not connected and opens a new socket, but it does not end the
// requests that were under way on the old one: it takes the timeout for a passing fault of the socket's opening
// (livestorejs/livestore#1725). LiveStore's leader (`@livestore/common` 0.5.0, LeaderSyncProcessor.js) makes a request
// again only after it failed, so after a missed answer:
//
// - a live pull, the browser's standing request for every change made elsewhere, never ends: the tab no longer
//   receives other people's changes;
// - a pull that was receiving a page ends with the interruption of the socket's reader (Effect 4.0.4,
//   rpc/RpcClient.ts, the client's `Chunk` case), which the leader takes as final, because its sync errors are
//   ignored by default;
// - a push under way never ends, and the leader sends nothing after it: the tab's own changes no longer reach the
//   server.
//
// Either way the tab goes on without a word, until it is reloaded. A missed answer is common while a browser takes
// in a large history: the client keeps at most 16 pages of 100 events that the leader hasn't applied, and stops
// reading the socket, pongs included, while they wait. On a CI runner with two cores this stopped the graph view's
// tests at 927 to 1,237 of the 1,346 things they wait for.
//
// So a pull or a push is ended with `IsOfflineError` when the socket fails while it is under way, and a pull also when
// it ends with interruptions alone. The leader then pulls again, a moment later or as soon as the new socket answers,
// from the last event it applied, and sends the same changes again with a growing pause, so nothing is lost or taken
// twice (a change the server had already taken comes back with the pull). An interruption of the leader itself, when
// the tab closes or the Lake stops, ends the request from outside and isn't caught here (resume.test.ts).
import type { makeWsSync } from "@livestore/sync-cf/client"
import { Cause, Effect, Schema, Stream, SubscriptionRef } from "effect"

type SyncBackend = Effect.Success<ReturnType<ReturnType<typeof makeWsSync>>>

// LiveStore's `IsOfflineError` (`@livestore/common`, sync/errors.ts), which the web app doesn't depend on directly:
// the same identifier, tag and field. The leader tells it by its tag.
export class Offline extends Schema.TaggedError<Offline>("~@livestore/common/IsOfflineError")(
  "IsOfflineError",
  { cause: Schema.Defect() }
) {}

const offline = (why: string) =>
  Effect.logWarning(`Sync: ${why}; it starts again once the connection is back`).pipe(
    Effect.andThen(Effect.fail(new Offline({ cause: new Error(why) })))
  )

// Fails at the first sign, after the request began, that its socket is down. LiveStore's client marks the backend as
// not connected at every failure of a socket, even when it was so marked already, as it is when a request is sent
// between two sockets, and as connected at every frame that comes; the first value seen is the current one, so it is
// passed over. The sync client's first check of the connection, when the tab opens, also marks the backend as not
// connected when no answer comes in 10 seconds, with the socket still open: the request is then made again, and only
// the pages that hadn't been applied are fetched twice.
const lost = (isConnected: SubscriptionRef.SubscriptionRef<boolean>, request: string) =>
  SubscriptionRef.changes(isConnected).pipe(
    Stream.drop(1),
    Stream.filter((up) => !up),
    Stream.runHead,
    Effect.andThen(offline(`the sync connection was lost during the ${request}`))
  )

// The pull ended by interruptions alone, as offline; every other end stays as it was.
export const offlineWhenInterrupted = <A, E, R>(pull: Stream.Stream<A, E, R>): Stream.Stream<A, E | Offline, R> =>
  pull.pipe(
    Stream.catchCause((cause): Stream.Stream<never, E | Offline> =>
      Cause.hasInterruptsOnly(cause)
        ? Stream.fromEffect(offline("the sync connection was cut while a page of the pull was arriving"))
        : Stream.failCause(cause)
    )
  )

// The pull ended as offline when the connection is lost, or when it ends by interruptions alone.
export const pullOfflineWhenLost = <A, E, R>(
  pull: Stream.Stream<A, E, R>,
  isConnected: SubscriptionRef.SubscriptionRef<boolean>
): Stream.Stream<A, E | Offline, R> =>
  offlineWhenInterrupted(pull).pipe(Stream.interruptWhen(lost(isConnected, "pull")))

// The push ended as offline when the connection is lost before the server answers.
export const pushOfflineWhenLost = <A, E, R>(
  push: Effect.Effect<A, E, R>,
  isConnected: SubscriptionRef.SubscriptionRef<boolean>
): Effect.Effect<A, E | Offline, R> => push.pipe(Effect.raceFirst(lost(isConnected, "push")))

export const resumingBackend = (backend: SyncBackend): SyncBackend => ({
  ...backend,
  pull: (cursor, options) => pullOfflineWhenLost(backend.pull(cursor, options), backend.isConnected),
  push: (batch) => pushOfflineWhenLost(backend.push(batch), backend.isConnected)
})
