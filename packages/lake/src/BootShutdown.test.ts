// A store that shuts down while it boots (LakeStore.ts, `failBootOnShutdown`): LiveStore goes on waiting for the
// first sync until its timeout, which is right for the web app, and wrong for the server's copy.
import { NodeCrypto } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { BackendIdMismatchError } from "@livestore/common"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { Duration, Effect, Exit, Fiber, Layer } from "effect"
import * as LakeStore from "./LakeStore.ts"
import { webApp } from "./testing.ts"

// Builds a Lake on a device whose first pull is refused as another history, which stops it for good, and whose boot
// waits for that pull for up to 30 s. Gives the fiber that builds it.
const building = (options: Partial<LakeStore.Options>) =>
  Effect.gen(function*() {
    const backend = yield* makeMockSyncBackend({ startConnected: true })
    yield* backend.failNextPulls(1, () => Effect.fail(new BackendIdMismatchError({ expected: "a", received: "b" })))
    const adapter = makeAdapter({
      storage: { type: "in-memory" },
      sync: {
        backend: () => backend.makeSyncBackend,
        initialSyncOptions: { _tag: "Blocking", timeout: Duration.toMillis(Duration.seconds(30)) },
        onBackendIdMismatch: "shutdown"
      }
    })
    return yield* Effect.forkChild(Effect.exit(
      Layer.build(
        LakeStore.layer(adapter, { durability: "disk", ...options }).pipe(Layer.provide(NodeCrypto.layer), Layer.merge(webApp))
      )
    ))
  })

describe("A store that shuts down during its boot", () => {
  it.live("is not given up by construction unless the caller asks for it", () =>
    Effect.gen(function*() {
      const fiber = yield* building({})
      yield* Effect.sleep(Duration.seconds(2))
      assert.isUndefined(fiber.pollUnsafe())
      yield* Fiber.interrupt(fiber)
    }).pipe(Effect.scoped), 30_000)

  it.live("fails its construction at once when the caller asks for it", () =>
    Effect.gen(function*() {
      const fiber = yield* building({ failBootOnShutdown: true })
      const exit = yield* Fiber.join(fiber).pipe(Effect.timeout(Duration.seconds(5)))
      assert.isTrue(Exit.isFailure(exit))
      assert.include(Exit.isFailure(exit) ? JSON.stringify(exit.cause) : "", "BackendIdMismatchError")
    }).pipe(Effect.scoped), 30_000)
})
