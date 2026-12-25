import { assert, describe, it } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { Effect, Fiber, Layer } from "effect"
import { databasesOf } from "./LeaderPulls.ts"
import { Objects } from "./operations/index.ts"
import { eventually, has, lakeOn, type Provided, settled, syncedDevice } from "./testing.ts"

describe("Saving to disk", () => {
  // The laptop's leader gets its events 200 ms late, and meanwhile the phone's edit takes their number.
  it.live("returns once its own events are in the eventlog, not when another device's edit has their number", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const { databases, overrides } = yield* databasesOf
      let late = false
      const adapter = makeAdapter({
        storage: { type: "in-memory" },
        clientId: "laptop",
        sync: { backend: () => backend.makeSyncBackend, onSyncError: "shutdown" },
        testing: {
          overrides: {
            ...overrides,
            clientSession: {
              leaderThreadProxy: (leader) => ({
                events: {
                  ...leader.events,
                  push: (batch) => Effect.suspend(() => late ? Effect.sleep("200 millis") : Effect.void).pipe(Effect.andThen(leader.events.push(batch)))
                }
              })
            }
          }
        }
      })
      const context = yield* Layer.build(lakeOn(adapter))
      const laptop = <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.provideContext(effect, context)
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      yield* eventually(has(laptop, dune.id))
      yield* settled(laptop)
      late = true
      const making = yield* Effect.forkChild(laptop(Objects.create({ name: "Notes on Dune" })))
      yield* Effect.sleep("20 millis")
      yield* phone.run(Objects.rename({ id: dune.id, name: "Dune Messiah" }))
      const made = yield* Fiber.join(making)
      const [row] = (yield* databases).dbEventlog.select<{ readonly count: number }>(
        `SELECT count(*) AS count FROM eventlog WHERE json_extract(argsJson, '$.id') = '${made.id}'`
      )
      assert.strictEqual(row?.count, 1)
    }).pipe(Effect.scoped), 30_000)
})
