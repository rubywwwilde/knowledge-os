// A leader whose window has moved past a rebase serves a cursor from before it, and one from after it
// (patches/@livestore__common@0.5.0.patch, `makePullQueueSet` and `makeRebases`; SPEC-119 of
// apps/mdfy-pipeline, AC-3). The eventlog holds one line of history: the rows a rebase rolled back are
// gone, and a session that saw them needs them to roll back too, so the leader keeps them beside the eventlog.
import { assert, describe, it } from "@effect/vitest"
import { EventSequenceNumber } from "@livestore/common/schema"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { Cause, Duration, Effect, Exit, Fiber, Option } from "effect"
import {
  isAfter,
  leaderHead,
  learnFloor,
  mergeAll,
  receivedUp,
  fromEventlogLine,
  refusedLine,
  rowsAfter,
  sayingOfPulls,
  type Seq,
  show,
  startPull,
  syncedDeviceWithDatabases,
  writeEvents
} from "./LeaderPulls.ts"
import { Objects } from "./operations/index.ts"
import { allRows, eventually, has, settled, syncedDevice } from "./testing.ts"

describe("A pull after a rebase", () => {
  it.live("is served from the eventlog with a cursor from after it, and with one from before it gets the rebase too", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const a = yield* syncedDeviceWithDatabases(backend, "laptop")
      const b = yield* syncedDevice(backend, "phone")
      yield* settled(a.run)
      const h1 = yield* a.run(leaderHead)
      yield* a.run(writeEvents(1_100))
      yield* settled(a.run)
      // The phone has what the laptop wrote, so that its change is the next one the backend has.
      yield* eventually(Effect.gen(function*() {
        return JSON.stringify(yield* a.run(allRows)) === JSON.stringify(yield* b.run(allRows))
      }))

      // The laptop changes something offline while the phone changes something else: coming back, the
      // laptop pulls the phone's event, and its own is rebased onto it.
      yield* a.online(false)
      const offline = yield* a.run(Objects.create({ name: "made on the laptop, offline" }))
      const online = yield* b.run(Objects.create({ name: "made on the phone" }))
      yield* settled(b.run)
      yield* a.online(true)
      yield* eventually(Effect.gen(function*() {
        const both = yield* Effect.all([has(a.run, online.id), has(b.run, offline.id)])
        return both[0] && both[1]
      }))
      yield* settled(a.run)
      // The head after the rebase is read once it is done: a head read earlier would be refused.
      const h2 = yield* a.run(leaderHead)

      yield* a.run(writeEvents(1_100))
      yield* settled(a.run)
      const head = yield* a.run(leaderHead)
      const inside: Seq = { ...head, global: (head.global - 100) as Seq["global"], client: head.client }

      const pullWith = (cursor: Seq) =>
        a.run(sayingOfPulls(Effect.gen(function*() {
          const pull = yield* startPull(cursor)
          const exit = yield* Fiber.join(pull.exit).pipe(Effect.timeoutOption(Duration.seconds(2)))
          if (Option.isNone(exit)) {
            yield* receivedUp(pull, cursor, yield* leaderHead)
            yield* Fiber.interrupt(pull.exit)
          }
          return { exit, pull }
        })))

      // H2: after the rebase, below the floor. The eventlog serves it, exactly.
      const fromRebase = yield* pullWith(h2)
      assert.isTrue(Option.isNone(fromRebase.result.exit), "is served")
      assert.deepStrictEqual(fromRebase.refused, [])
      assert.strictEqual(fromRebase.fromEventlog.length, 1)
      assert.strictEqual(fromEventlogLine(fromRebase.fromEventlog[0]!).cursor, show(h2))
      assert.deepStrictEqual(
        fromRebase.result.pull.received().map((event) => show(event.seqNum)),
        rowsAfter(a.databases, h2).map(show)
      )
      yield* mergeAll(h2, fromRebase.result.pull.payloads)

      // H1: a rebase came after it. The pull gets the rebase too, with the event it replaced, which the eventlog no longer
      // has: a session that has it under its old number, applied or waiting, is put right. This pull used to be refused, and
      // that stopped a tab which had only been told late.
      const before = yield* pullWith(h1)
      assert.isTrue(Option.isNone(before.result.exit), "is served")
      assert.deepStrictEqual(before.refused, [])
      assert.strictEqual(before.fromEventlog.length, 1)
      const line = fromEventlogLine(before.fromEventlog[0]!)
      assert.strictEqual(line.cursor, show(h1))
      assert.isAtLeast(line.replaced, 1)
      const { payloads } = before.result.pull
      assert.deepStrictEqual(payloads.map((payload) => payload._tag), ["upstream-advance", "upstream-rebase"])
      // What a session that takes both has then: the eventlog's rows, each once.
      const applied: Array<string> = []
      for (const payload of payloads) {
        if (payload._tag === "upstream-rebase") {
          assert.deepStrictEqual(applied.splice(-payload.rollbackEvents.length), payload.rollbackEvents.map((event) => show(event.seqNum)))
        }
        applied.push(...payload.newEvents.map((event) => show(event.seqNum)))
      }
      assert.deepStrictEqual(applied, rowsAfter(a.databases, h1).map(show))
      yield* mergeAll(h1, payloads)

      // The replaced events weren't kept, as when they are too many: the pull is refused, and says which rebase it lacks.
      a.databases.dbEventlog.execute("UPDATE kos_rebases SET events = NULL")
      const refused = yield* pullWith(h1)
      assert.isTrue(Option.isSome(refused.result.exit) && Exit.isFailure(refused.result.exit.value) && Cause.hasDies(refused.result.exit.value.cause), "fails with a defect")
      assert.deepStrictEqual(refused.result.pull.received(), [], "no payload is received")
      assert.deepStrictEqual(refused.fromEventlog, [])
      assert.strictEqual(refused.refused.length, 1)
      const refusal = refusedLine(refused.refused[0]!)
      assert.strictEqual(refusal.reason, "rebased")
      assert.strictEqual(refusal.cursor, show(h1))
      const rebaseHead = EventSequenceNumber.Client.fromString(refusal.rebase)
      assert.isTrue(isAfter(rebaseHead, h1) && !isAfter(rebaseHead, h2), "the rebase is after H1 and not after H2")

      // A cursor inside the window is served from the cache, as before.
      const cached = yield* pullWith(inside)
      assert.isTrue(Option.isNone(cached.result.exit), "is served")
      assert.deepStrictEqual(cached.fromEventlog, [])
      assert.deepStrictEqual(cached.refused, [])
      assert.deepStrictEqual(
        cached.result.pull.received().map((event) => show(event.seqNum)),
        rowsAfter(a.databases, inside).map(show)
      )

      // The laptop's own session keeps committing and receiving.
      const after = yield* a.run(Objects.create({ name: "made on the laptop, afterwards" }))
      yield* eventually(has(b.run, after.id))
      const fromPhone = yield* b.run(Objects.create({ name: "made on the phone, afterwards" }))
      yield* eventually(has(a.run, fromPhone.id))
      yield* settled(a.run)
    }).pipe(Effect.scoped), 180_000)

  // The newest payload is never dropped by its own offer, whatever its size: its events may not be committed
  // yet, and a pull must find it in the cache. The phone writes more than the window holds while the laptop is
  // offline, and the laptop pulls it back in one payload. A cursor at the laptop's head before it is served
  // from the cache. Were the payload dropped, it would be the floor, and that cursor would be below it.
  it.live("keeps one payload that is larger than the window, and serves a cursor just below it from the cache", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const a = yield* syncedDeviceWithDatabases(backend, "laptop")
      const b = yield* syncedDevice(backend, "phone")
      yield* settled(a.run)
      yield* settled(b.run)
      yield* eventually(Effect.gen(function*() {
        return JSON.stringify(yield* a.run(allRows)) === JSON.stringify(yield* b.run(allRows))
      }))
      const before = yield* a.run(leaderHead)
      yield* a.online(false)
      yield* b.run(writeEvents(1_200))
      yield* settled(b.run)
      yield* a.online(true)
      yield* eventually(Effect.gen(function*() {
        const [mine, theirs] = [yield* a.run(leaderHead), yield* b.run(leaderHead)]
        return !isAfter(theirs, mine)
      }))
      yield* settled(a.run)
      const head = yield* a.run(leaderHead)
      assert.isAtLeast(head.global - before.global, 1_200)
      // Everything before the large payload was dropped for it, so the window's floor is the cursor just below its first event.
      const cursor = (yield* a.run(learnFloor))!
      assert.isTrue(isAfter(head, cursor) && !isAfter(before, cursor), "the floor is where the laptop was, or a small payload later")
      const { result, fromEventlog, refused } = yield* a.run(sayingOfPulls(Effect.gen(function*() {
        const pull = yield* startPull(cursor)
        yield* receivedUp(pull, cursor, head)
        yield* Fiber.interrupt(pull.exit)
        return pull
      })))
      assert.deepStrictEqual(refused, [])
      assert.deepStrictEqual(fromEventlog, [], "served from the cache, not the eventlog")
      assert.deepStrictEqual(
        result.received().map((event) => show(event.seqNum)),
        rowsAfter(a.databases, cursor).map(show)
      )
      assert.isTrue(result.payloads.some((payload) => payload.newEvents.length > 1_000), "the large payload came from the cache")
    }).pipe(Effect.scoped), 180_000)
})
