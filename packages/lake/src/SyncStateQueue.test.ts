import { assert, describe, it } from "@effect/vitest"
import { StoreInternalsSymbol } from "@livestore/livestore"
import { Duration, Effect } from "effect"
import { setFlagsFromString } from "node:v8"
import { runInNewContext } from "node:vm"
import { Objects } from "./operations/index.ts"
import { Store } from "./Store.ts"
import { inMemory } from "./testing.ts"

// `gc` for this test only: the flag adds it to contexts made from now on, not to the worker's own.
setFlagsFromString("--expose-gc")
const collect = runInNewContext("gc") as () => void

describe("The sync state of a write", () => {
  // LiveStore 0.5 also offers each sync state to a queue that only the sync status stream reads (LakeStore.ts).
  it.live("isn't kept once later writes replaced it", () =>
    Effect.gen(function*() {
      const store = yield* Store
      const current = store[StoreInternalsSymbol].syncProcessor.syncState.get
      yield* Objects.create({ name: "first" })
      const early = new WeakRef(yield* current)
      for (let i = 0; i < 20; i++) yield* Objects.create({ name: `later ${i}` })
      for (let i = 0; i < 20 && early.deref() !== undefined; i++) {
        yield* Effect.sleep(Duration.millis(10))
        collect()
      }
      assert.isUndefined(early.deref())
    }).pipe(inMemory))
})
