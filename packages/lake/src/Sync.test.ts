// Devices syncing through LiveStore's mock sync backend, which runs in this
// process. When a device that changed things offline reconnects, LiveStore
// rebases its changes onto the events it missed and applies them again. Vitest
// runs outside production, so LiveStore also checks that every materializer
// returns the same statements the second time (docs/events.md, "The clock").
import { assert, describe, it } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { IsOfflineError, type SyncBackend } from "@livestore/common"
import { makeMockSyncBackend, type MockSyncBackend } from "@livestore/common/sync"
import { Duration, Effect, Layer, Schedule, Stream, SubscriptionRef } from "effect"
import { Lake } from "./Lake.ts"
import { allRows, lakeOn, type Provided } from "./testing.ts"

// A device on `backend` that can go offline by itself. While it is offline,
// its pushes fail as a real connection's would, and the events it would pull
// wait until it is back.
const device = Effect.fnUntraced(function*(backend: MockSyncBackend, clientId: string) {
  const online = yield* SubscriptionRef.make(true)
  const untilOnline = SubscriptionRef.changes(online).pipe(Stream.filter((up) => up), Stream.runHead)
  const connection = (sync: SyncBackend.SyncBackend): SyncBackend.SyncBackend => ({
    ...sync,
    isConnected: online,
    connect: Effect.void,
    push: (batch) =>
      Effect.flatMap(
        SubscriptionRef.get(online),
        (up) => up ? sync.push(batch) : Effect.fail(new IsOfflineError({ cause: "offline" }))
      ),
    pull: (cursor, options) => sync.pull(cursor, options).pipe(Stream.tap(() => untilOnline))
  })
  const adapter = makeAdapter({
    storage: { type: "in-memory" },
    clientId,
    sync: { backend: () => Effect.map(backend.makeSyncBackend, connection), onSyncError: "shutdown" }
  })
  const context = yield* Layer.build(lakeOn(adapter))
  return {
    run: <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.provideContext(effect, context),
    online: (up: boolean) => SubscriptionRef.set(online, up)
  }
})

// Waits until `check` holds, for at most ten seconds.
const eventually = <E, R>(check: Effect.Effect<boolean, E, R>) =>
  check.pipe(
    Effect.repeat({ until: (holds) => holds, schedule: Schedule.spaced(Duration.millis(10)) }),
    Effect.timeout(Duration.seconds(10))
  )

describe("Sync", () => {
  // The laptop renames Dune offline, then the phone renames it. The laptop's
  // rename reaches the backend last, after a rebase, and loses.
  it.live("ends with the later rename on every device, whatever reached the backend last", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      // Each device creates the system objects when it boots, so the second one
      // rebases its own onto the first one's.
      const laptop = yield* device(backend, "laptop")
      const phone = yield* device(backend, "phone")
      const nameOn = (on: typeof laptop, id: string) => on.run(Lake.use((lake) => lake.get(id)).pipe(Effect.map((object) => object.name)))

      const dune = yield* laptop.run(Lake.use((lake) => lake.createObject({ name: "Dune" })))
      yield* eventually(phone.run(Lake.use((lake) => lake.get(dune.id))).pipe(Effect.as(true), Effect.orElseSucceed(() => false)))

      yield* laptop.online(false)
      yield* laptop.run(Lake.use((lake) => lake.rename({ id: dune.id, name: "Dune (laptop)" })))
      // A later millisecond, so the phone's clock is ahead of the laptop's.
      yield* Effect.sleep(Duration.millis(5))
      yield* phone.run(Lake.use((lake) => lake.rename({ id: dune.id, name: "Dune (phone)" })))
      assert.strictEqual(yield* nameOn(laptop, dune.id), "Dune (laptop)")

      yield* laptop.online(true)
      yield* eventually(Effect.gen(function*() {
        const [a, b] = [yield* laptop.run(allRows), yield* phone.run(allRows)]
        return JSON.stringify(a) === JSON.stringify(b) && (yield* nameOn(laptop, dune.id)) === "Dune (phone)"
      }))
      assert.strictEqual(yield* nameOn(phone, dune.id), "Dune (phone)")
      assert.deepStrictEqual(yield* laptop.run(allRows), yield* phone.run(allRows))
    }).pipe(Effect.scoped), 30_000)
})
