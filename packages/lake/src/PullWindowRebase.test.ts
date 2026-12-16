// A leader whose window has moved past a rebase refuses a cursor from before it, and serves one from
// after it (patches/@livestore__common@0.5.0.patch, `makePullQueueSet`; SPEC-119 of
// apps/mdfy-pipeline, AC-3). The eventlog holds one line of history: the rows a rebase rolled back are
// gone, and a session that saw them needs the rebase's payload, which the leader no longer has.
import { assert, describe, it } from "@effect/vitest"
import { EventSequenceNumber } from "@livestore/common/schema"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { Cause, Duration, Effect, Exit, Fiber, Option } from "effect"
import {
  isAfter,
  leaderHead,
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
  it.live("is refused with a cursor from before it and served from the eventlog with one from after it", () =>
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

      // H1: a rebase came after it.
      const refused = yield* pullWith(h1)
      assert.isTrue(Option.isSome(refused.result.exit) && Exit.isFailure(refused.result.exit.value) && Cause.hasDies(refused.result.exit.value.cause), "fails with a defect")
      assert.deepStrictEqual(refused.result.pull.received(), [], "no payload is received")
      assert.deepStrictEqual(refused.fromEventlog, [])
      assert.strictEqual(refused.refused.length, 1)
      const line = refusedLine(refused.refused[0]!)
      assert.strictEqual(line.reason, "rebased")
      assert.strictEqual(line.cursor, show(h1))
      // The floor the eventlog path reported for H2 is the floor of this refusal too.
      assert.strictEqual(line.floor, fromEventlogLine(fromRebase.fromEventlog[0]!).floor)
      // The rebase's head is the head the laptop had once its own event was rebased: h2 (which reads without
      // the rebase generation, as the leader's head does).
      const rebaseHead = EventSequenceNumber.Client.fromString(line.rebase)
      assert.isTrue(isAfter(rebaseHead, h1), "the rebase is after H1")
      assert.deepStrictEqual([rebaseHead.global, rebaseHead.client], [h2.global, h2.client])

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
      // The payloads reached the laptop in chunks, whatever their sizes: find the large one, and take the cursor
      // just below its first event.
      const probe = yield* a.run(sayingOfPulls(Effect.gen(function*() {
        const pull = yield* startPull(before)
        yield* receivedUp(pull, before, head)
        yield* Fiber.interrupt(pull.exit)
        return pull
      })))
      const large = probe.result.payloads.find((payload) => payload.newEvents.length > 1_000)
      assert.isDefined(large, "one payload of more than 1,000 events")
      const first = large!.newEvents[0]!.seqNum
      const cursor: Seq = { ...first, global: (first.global - 1) as Seq["global"], client: 0 as Seq["client"] }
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
