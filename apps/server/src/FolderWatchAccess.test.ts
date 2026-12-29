// The child that finds out whether a folder opens. What the watches do with its answer is tested where it is used
// (FolderWatches.test.ts, FolderWatch.test.ts).
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Duration, Effect, Fiber, FileSystem } from "effect"
import { EventEmitter } from "node:events"
import { vi } from "vitest"
import { FolderAccess, HeldUp, opens, patiently } from "./FolderWatchAccess.ts"
import { eventually } from "./testing.ts"

// Every child that was started, by its arguments. While `held` is set, one that never ends is started in its place.
const { held, started } = vi.hoisted(() => ({ started: [] as Array<ReadonlyArray<string>>, held: { by: undefined as unknown } }))
vi.mock("node:child_process", async (original) => {
  const real = await original<typeof import("node:child_process")>()
  return {
    ...real,
    spawn: (command: string, args: ReadonlyArray<string>, options: object) => {
      started.push(args)
      return held.by ?? real.spawn(command, args, options)
    }
  }
})

const test = <E>(name: string, body: (root: string) => Effect.Effect<void, E, FileSystem.FileSystem>) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      started.length = 0
      held.by = undefined
      yield* body(yield* fs.realPath(yield* fs.makeTempDirectoryScoped()))
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))

describe("The child that finds out whether a folder opens", () => {
  test("ends for a folder that opens, and as well for one that isn't there or may not be read", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const { ask } = yield* FolderAccess
      yield* fs.makeDirectory(`${root}/shut`)
      yield* fs.chmod(`${root}/shut`, 0)
      for (const path of [root, `${root}/shut`, `${root}/nowhere`, `${root}/nul\0`]) {
        for (const depth of [0, 1, undefined] as const) yield* ask(path, depth)
      }
      yield* fs.chmod(`${root}/shut`, 0o700)
      assert.lengthOf(started, 12)
      assert.deepStrictEqual(started.slice(0, 3), [
        ["-H", root, "-mindepth", "1", "-maxdepth", "0", "-name", ".*", "-prune"],
        ["-H", root, "-mindepth", "1", "-maxdepth", "1", "-name", ".*", "-prune"],
        ["-H", root, "-mindepth", "1", "-name", ".*", "-prune"]
      ])
    }))

  test("is started for a whole path only, because any other could be an option of the program", () =>
    Effect.gen(function*() {
      const { ask } = yield* FolderAccess
      for (const path of ["-delete", "", "folder"]) yield* ask(path, 1)
      assert.isEmpty(started)
    }))

  test("is one for all who ask the same while it waits, and goes on when nobody waits any more", (root) =>
    Effect.gen(function*() {
      const child = Object.assign(new EventEmitter(), { unref: () => undefined })
      held.by = child
      const { ask } = yield* FolderAccess
      const isOpen = opens(root, 1).pipe(Effect.provideService(FolderAccess, { ask, patience: Duration.millis(50) }))
      assert.deepStrictEqual(yield* Effect.all([isOpen, isOpen], { concurrency: "unbounded" }), [false, false])
      // Whoever asks later isn't kept waiting.
      const patient = opens(root, 1).pipe(Effect.provideService(FolderAccess, { ask, patience: Duration.hours(1) }))
      assert.isFalse(yield* patient)
      const told: Array<string> = []
      const waiting = yield* Effect.forkChild(
        patiently(ask(root, 1), Effect.succeed("why")).pipe(
          Effect.provideService(FolderAccess, { ask, patience: Duration.millis(50) }),
          Effect.provideService(HeldUp, (reason) =>
            Effect.ensuring(Effect.andThen(Effect.sync(() => { told.push(reason) }), Effect.never), Effect.sync(() => { told.push("over") })))
        )
      )
      yield* Effect.sleep(Duration.millis(300))
      assert.lengthOf(started, 1)
      assert.deepStrictEqual(told, ["why"])

      // The question is answered: whoever waits goes on, and the next one asks anew.
      child.emit("close", 0)
      yield* Fiber.join(waiting)
      assert.deepStrictEqual(told, ["why", "over"])
      held.by = undefined
      yield* eventually(opens(root, 1))
      assert.lengthOf(started, 2)
    }))
})
