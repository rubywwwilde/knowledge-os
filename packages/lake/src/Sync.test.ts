// Devices syncing through LiveStore's mock sync backend, which runs in this
// process. When a device that changed things offline reconnects, LiveStore
// rebases its changes onto the events it missed and applies them again. Vitest
// runs outside production, so LiveStore also checks that every materializer
// returns the same statements the second time (docs/events.md, "The clock").
import { assert, describe, it } from "@effect/vitest"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { Duration, Effect } from "effect"
import { fromKey, isLater } from "./Hlc.ts"
import { allRows, eventually, reading, syncedDevice as device } from "./testing.ts"
import { Objects } from "./operations/index.ts"
import { Reads } from "./queries/index.ts"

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
      const nameOn = (on: typeof laptop, id: string) => on.run(Reads.get(id).pipe(Effect.map((object) => object.name)))

      const dune = yield* laptop.run(Objects.create({ name: "Dune" }))
      yield* eventually(phone.run(Reads.get(dune.id)).pipe(Effect.as(true), Effect.orElseSucceed(() => false)))

      yield* laptop.online(false)
      yield* laptop.run(Objects.rename({ id: dune.id, name: "Dune (laptop)" }))
      // A later millisecond, so the phone's clock is ahead of the laptop's.
      yield* Effect.sleep(Duration.millis(5))
      yield* phone.run(Objects.rename({ id: dune.id, name: "Dune (phone)" }))
      assert.strictEqual(yield* nameOn(laptop, dune.id), "Dune (laptop)")

      yield* laptop.online(true)
      yield* eventually(Effect.gen(function*() {
        const [a, b] = [yield* laptop.run(allRows), yield* phone.run(allRows)]
        return JSON.stringify(a) === JSON.stringify(b) && (yield* nameOn(laptop, dune.id)) === "Dune (phone)"
      }))
      assert.strictEqual(yield* nameOn(phone, dune.id), "Dune (phone)")
      assert.deepStrictEqual(yield* laptop.run(allRows), yield* phone.run(allRows))
    }).pipe(Effect.scoped), 30_000)

  // The laptop renames Dune offline. Meanwhile the phone, whose clock runs ahead, renames it too.
  // Back online, the laptop pulls the phone's rename, and LiveStore applies the laptop's own a
  // second time, after it. The laptop's next change must still be the latest of all.
  it.live("stamps a change later than what an offline device pulled, after its own events were applied again", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const laptop = yield* device(backend, "laptop")
      const phone = yield* device(backend, "phone")
      const on = (on: typeof laptop, id: string) => on.run(Reads.get(id))
      const same = Effect.gen(function*() {
        return JSON.stringify(yield* laptop.run(allRows)) === JSON.stringify(yield* phone.run(allRows))
      })

      const dune = yield* laptop.run(Objects.create({ name: "Dune" }))
      yield* eventually(on(phone, dune.id).pipe(Effect.as(true), Effect.orElseSucceed(() => false)))

      yield* laptop.online(false)
      const offline = yield* laptop.run(Objects.rename({ id: dune.id, name: "Dune (laptop)" }))
      const ahead = 5_000_000_000_000
      const fromPhone = yield* phone.run(Objects.rename({ id: dune.id, name: "Dune (phone)" }).pipe(reading(ahead)))
      assert.strictEqual(fromKey(fromPhone.nameAt).time, ahead)
      assert.isTrue(isLater(fromPhone.nameAt, offline.nameAt))

      yield* laptop.online(true)
      yield* eventually(Effect.gen(function*() {
        return (yield* same) && (yield* on(laptop, dune.id)).name === "Dune (phone)"
      }))

      const next = yield* laptop.run(Objects.rename({ id: dune.id, name: "Dune (laptop again)" }))
      assert.isTrue(isLater(next.nameAt, fromPhone.nameAt))
      yield* eventually(Effect.gen(function*() {
        return (yield* same) && (yield* on(phone, dune.id)).name === "Dune (laptop again)"
      }))
    }).pipe(Effect.scoped), 30_000)
})
