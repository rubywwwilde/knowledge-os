// The browser's exchange with the sync server resumes after the connection it runs on is lost (resume.ts): a pull or
// a push that LiveStore's socket client leaves hanging, or a pull it ends with an interruption, reaches LiveStore's
// leader as offline, and every other end, and an interruption of the leader itself, as before. The requests here run
// through Effect's own RPC client, over a socket that a test drives by hand. Effect marks its RPC modules unstable;
// LiveStore's sync client is built on them.
// @effect-diagnostics unstableApiUsage:off
import { assert, describe, it } from "@effect/vitest"
import { Cause, Effect, Exit, Fiber, Option, Schedule, Schema, Stream, SubscriptionRef } from "effect"
import { Rpc, RpcClient, RpcGroup, RpcSerialization } from "effect/rpc"
import {
  Offline,
  offlineWhenInterrupted,
  pullOfflineWhenLost,
  pushOfflineWhenLost,
  resumingBackend
} from "./resume.ts"

class Pull extends Rpc.make("Pull", { success: Schema.Number, stream: true }) {}
class Push extends Rpc.make("Push", { success: Schema.String }) {}

// Effect's RPC client over a socket the test drives: `deliver` hands the client a page of the first request, as the
// socket's reader does when a frame arrives, and `answer` the server's reply to a request.
const client = Effect.gen(function*() {
  const serialization = yield* RpcSerialization.RpcSerialization
  let writeResponse: ((clientId: number, message: unknown) => Effect.Effect<void>) | undefined
  let clientId = 0
  const requests: Array<string> = []
  const protocol = yield* RpcClient.Protocol.make((write) => {
    writeResponse = write as never
    return Effect.succeed({
      send: (id: number, request: { readonly _tag: string; readonly id?: string }) =>
        Effect.sync(() => {
          clientId = id
          if (request._tag === "Request" && request.id !== undefined) requests.push(request.id)
        }),
      supportsAck: true,
      supportsTransferables: false,
      codecFor: serialization.codecFor
    } as never)
  })
  const rpc = yield* RpcClient.make(RpcGroup.make(Pull, Push), { disableTracing: true }).pipe(
    Effect.provideService(RpcClient.Protocol, protocol)
  )
  const deliver = (values: ReadonlyArray<number>) =>
    writeResponse!(clientId, { _tag: "Chunk", requestId: requests[0], values })
  const answer = (request: number, value: string) =>
    writeResponse!(clientId, { _tag: "Exit", requestId: requests[request], exit: { _tag: "Success", value } })
  return { pull: () => rpc.Pull(), push: () => rpc.Push(), deliver, answer, requests }
}).pipe(Effect.provide(RpcSerialization.layerJson))

// Runs a pull to its end, or for at most 2 seconds, with the leader taking a page every 2 ms.
const drain = <A, E>(pull: Stream.Stream<A, E>) =>
  Effect.gen(function*() {
    const pages: Array<A> = []
    const fiber = yield* pull.pipe(
      Stream.tap((page) => Effect.sync(() => pages.push(page)).pipe(Effect.andThen(Effect.sleep(2)))),
      Stream.runDrain,
      Effect.exit,
      Effect.forkChild
    )
    return { pages, end: Fiber.join(fiber).pipe(Effect.timeoutOption(2_000)) }
  })

// A request under way, and its end, or none after 2 seconds.
const start = <A, E>(request: Effect.Effect<A, E>) =>
  Effect.gen(function*() {
    const fiber = yield* request.pipe(Effect.exit, Effect.forkChild)
    return Fiber.join(fiber).pipe(Effect.timeoutOption(2_000))
  })

const offlineEnd = (end: Option.Option<Exit.Exit<unknown, unknown>>) => {
  assert.isTrue(Option.isSome(end), "the request did not end")
  const exit = Option.getOrThrow(end)
  assert.isTrue(Exit.isFailure(exit))
  const error = Exit.isFailure(exit) ? Cause.findErrorOption(exit.cause) : Option.none()
  assert.isTrue(Option.isSome(error) && error.value instanceof Offline, String(exit))
  // The leader makes a request again after this tag alone.
  assert.strictEqual((Option.getOrThrow(error) as { _tag: string })._tag, "IsOfflineError")
}

const failure = (exit: Exit.Exit<unknown, unknown>) => {
  assert.isTrue(Exit.isFailure(exit))
  return Exit.isFailure(exit) ? exit.cause : Cause.empty
}

const run = <A, E>(pull: Stream.Stream<A, E>) => Stream.runCollect(offlineWhenInterrupted(pull)).pipe(Effect.exit)

describe("pullOfflineWhenLost", () => {
  it.live("ends a live pull that waits for news as offline when the connection is lost", () =>
    Effect.gen(function*() {
      const { pull, deliver } = yield* client
      const isConnected = yield* SubscriptionRef.make(true)
      const { pages, end } = yield* drain(pullOfflineWhenLost(pull(), isConnected))
      yield* Effect.sleep(5)
      yield* deliver([1, 2])
      yield* Effect.sleep(50)
      // The ping goes unanswered: LiveStore's client marks the backend as not connected and leaves the pull as it is.
      yield* SubscriptionRef.set(isConnected, false)
      offlineEnd(yield* end)
      assert.deepStrictEqual(pages, [1, 2])
    }).pipe(Effect.scoped))

  it.live("without the watch, the same pull never ends", () =>
    Effect.gen(function*() {
      const { pull, deliver } = yield* client
      const isConnected = yield* SubscriptionRef.make(true)
      const { end } = yield* drain(offlineWhenInterrupted(pull()))
      yield* Effect.sleep(5)
      yield* deliver([1, 2])
      yield* Effect.sleep(50)
      yield* SubscriptionRef.set(isConnected, false)
      assert.isTrue(Option.isNone(yield* end))
    }).pipe(Effect.scoped))

  it.live("does not end a pull begun before the connection was up", () =>
    Effect.gen(function*() {
      const { pull, deliver } = yield* client
      const isConnected = yield* SubscriptionRef.make(false)
      const { pages, end } = yield* drain(pullOfflineWhenLost(pull(), isConnected).pipe(Stream.take(2)))
      yield* Effect.sleep(5)
      yield* SubscriptionRef.set(isConnected, true)
      yield* deliver([1, 2])
      const exit = yield* end
      assert.isTrue(Option.isSome(exit) && Exit.isSuccess(exit.value))
      assert.deepStrictEqual(pages, [1, 2])
    }).pipe(Effect.scoped))

  // The leader makes a pull again a moment after a failure, often before the new socket is open.
  it.live("ends a pull sent between two sockets as offline when the next socket fails too", () =>
    Effect.gen(function*() {
      const { pull } = yield* client
      const isConnected = yield* SubscriptionRef.make(false)
      const { end } = yield* drain(pullOfflineWhenLost(pull(), isConnected))
      yield* Effect.sleep(5)
      // The socket fails before any frame comes: LiveStore's client marks the backend as not connected again.
      yield* SubscriptionRef.set(isConnected, false)
      offlineEnd(yield* end)
    }).pipe(Effect.scoped))
})

describe("pushOfflineWhenLost", () => {
  it.live("a push under way when the connection is lost is sent again and lands", () =>
    Effect.gen(function*() {
      const { push, answer, requests } = yield* client
      const isConnected = yield* SubscriptionRef.make(true)
      // As LiveStore's leader does: the same push again after IsOfflineError, once the backend is connected.
      const end = yield* start(
        pushOfflineWhenLost(push(), isConnected).pipe(
          Effect.retry({
            while: (error) => error._tag === "IsOfflineError",
            schedule: Schedule.spaced(10)
          })
        )
      )
      yield* Effect.sleep(5)
      // The server doesn't answer before the ping times out.
      yield* SubscriptionRef.set(isConnected, false)
      yield* Effect.sleep(5)
      yield* SubscriptionRef.set(isConnected, true)
      yield* Effect.sleep(30)
      assert.strictEqual(requests.length, 2)
      yield* answer(1, "taken")
      const exit = yield* end
      assert.isTrue(Option.isSome(exit) && Exit.isSuccess(exit.value), String(exit))
      assert.strictEqual(Option.isSome(exit) && Exit.isSuccess(exit.value) ? exit.value.value : undefined, "taken")
    }).pipe(Effect.scoped))

  // The leader sends a push again after a pause, whether or not a socket is open.
  it.live("ends a push sent between two sockets as offline when the next socket fails too", () =>
    Effect.gen(function*() {
      const { push } = yield* client
      const isConnected = yield* SubscriptionRef.make(false)
      const end = yield* start(pushOfflineWhenLost(push(), isConnected))
      yield* Effect.sleep(5)
      yield* SubscriptionRef.set(isConnected, false)
      offlineEnd(yield* end)
    }).pipe(Effect.scoped))

  it.live("without the watch, the same push never ends", () =>
    Effect.gen(function*() {
      const { push } = yield* client
      const isConnected = yield* SubscriptionRef.make(true)
      const end = yield* start(push())
      yield* Effect.sleep(5)
      yield* SubscriptionRef.set(isConnected, false)
      assert.isTrue(Option.isNone(yield* end))
    }).pipe(Effect.scoped))

  it.live("leaves a push the server answers as it was", () =>
    Effect.gen(function*() {
      const { push, answer } = yield* client
      const isConnected = yield* SubscriptionRef.make(true)
      const end = yield* start(pushOfflineWhenLost(push(), isConnected))
      yield* Effect.sleep(5)
      yield* answer(0, "taken")
      const exit = yield* end
      assert.isTrue(Option.isSome(exit) && Exit.isSuccess(exit.value))
      // A loss after the answer changes nothing.
      yield* SubscriptionRef.set(isConnected, false)
    }).pipe(Effect.scoped))
})

describe("offlineWhenInterrupted", () => {
  it.live("ends a pull whose page was arriving when the socket's reader was stopped as offline, after the pages it holds", () =>
    Effect.gen(function*() {
      const { pull, deliver } = yield* client
      const { pages, end } = yield* drain(offlineWhenInterrupted(pull()))
      yield* Effect.sleep(5)
      // 40 pages, more than the client keeps for the leader: the reader waits for room until it is stopped.
      const reader = yield* deliver(Array.from({ length: 40 }, (_, i) => i)).pipe(Effect.forkChild)
      yield* Effect.sleep(10)
      yield* Fiber.interrupt(reader)
      offlineEnd(yield* end)
      assert.isAbove(pages.length, 0)
      assert.isBelow(pages.length, 40)
    }).pipe(Effect.scoped))

  it.effect("leaves an error of the pull as it was", () =>
    Effect.gen(function*() {
      const refused = { _tag: "BackendIdMismatchError" }
      const exit = yield* run(Stream.concat(Stream.make("page 1"), Stream.fail(refused)))
      const error = Cause.findErrorOption(failure(exit))
      assert.isTrue(Option.isSome(error) && error.value === refused)
    }))

  it.effect("leaves a defect, and an interruption that comes with an error, as they were", () =>
    Effect.gen(function*() {
      const defect = failure(yield* run(Stream.die(new Error("broken"))))
      assert.isFalse(Cause.hasFails(defect))
      assert.isTrue(Cause.hasDies(defect))
      const mixed = failure(yield* run(Stream.failCause(Cause.combine(Cause.interrupt(1), Cause.fail("refused")))))
      const error = Cause.findErrorOption(mixed)
      assert.isTrue(Option.isSome(error) && error.value === "refused")
    }))

  it.effect("ends a pull that ends without an error as before", () =>
    Effect.gen(function*() {
      const exit = yield* run(Stream.make("page 1", "page 2"))
      assert.isTrue(Exit.isSuccess(exit))
    }))

  // Effect runs no handler of a stream's end when the fiber that runs it is interrupted; the fix relies on that.
  it.effect("lets an interruption of the leader stop the pull, not turn it into a retry", () =>
    Effect.gen(function*() {
      const isConnected = yield* SubscriptionRef.make(true)
      let ended: Exit.Exit<void, unknown> | undefined
      const fiber = yield* pullOfflineWhenLost(Stream.never, isConnected).pipe(
        Stream.runDrain,
        Effect.onExit((exit) =>
          Effect.sync(() => {
            ended = exit
          })
        ),
        Effect.forkChild
      )
      yield* Effect.yieldNow
      yield* Fiber.interrupt(fiber)
      assert.isDefined(ended)
      assert.isTrue(Cause.hasInterruptsOnly(failure(ended!)))
    }))
})

describe("resumingBackend", () => {
  it.live("wraps the backend's pull and push and keeps the rest of the backend", () =>
    Effect.gen(function*() {
      const isConnected = yield* SubscriptionRef.make(true)
      const backend = {
        isConnected,
        connect: Effect.void,
        pull: () => Stream.never,
        push: () => Effect.never,
        ping: Effect.void,
        metadata: { name: "test" },
        supports: { pullPageInfoKnown: true, pullLive: true }
      } as unknown as Parameters<typeof resumingBackend>[0]
      const resuming = resumingBackend(backend)
      assert.strictEqual(resuming.connect, backend.connect)
      assert.strictEqual(resuming.isConnected, backend.isConnected)
      assert.strictEqual(resuming.metadata, backend.metadata)
      const pulled = yield* drain(resuming.pull(Option.none(), { live: true }))
      const pushed = yield* start(resuming.push([]))
      yield* Effect.sleep(5)
      yield* SubscriptionRef.set(isConnected, false)
      offlineEnd(yield* pulled.end)
      offlineEnd(yield* pushed)
    }))
})
