// Whether a directory is inside a folder, on a real disk (MAR-179). FolderWatch.test.ts covers
// what the folder watch does with the answer, and the spellings that depend on the volume.
//
// Not covered: that the device number is compared too. It takes a second volume to see it.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, FileSystem } from "effect"
import { isInside } from "./Inside.ts"

// A test with an empty directory that holds the folder `Library`.
const withLibrary = <E>(
  name: string,
  body: (parent: string, library: string) => Effect.Effect<void, E, FileSystem.FileSystem | NodeServices.NodeServices>
) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const parent = yield* fs.makeTempDirectoryScoped()
      yield* fs.makeDirectory(`${parent}/Library`)
      yield* body(parent, `${parent}/Library`)
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))

describe("A directory is inside a folder", () => {
  withLibrary("when it is the folder, or is in it at any depth, whether it is there yet or not", (_, library) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* fs.makeDirectory(`${library}/kept/blobs`, { recursive: true })
      assert.isTrue(yield* isInside(library, library))
      assert.isTrue(yield* isInside(`${library}/kept/blobs`, library))
      assert.isTrue(yield* isInside(`${library}/not/made/yet`, library))
    }))

  withLibrary("and not when it is beside the folder, though its path starts with the folder's", (parent, library) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* fs.makeDirectory(`${parent}/Library-data`)
      assert.isFalse(yield* isInside(`${parent}/Library-data`, library))
      assert.isFalse(yield* isInside(`${parent}/Library-not-made-yet/blobs`, library))
      assert.isFalse(yield* isInside(parent, library))
    }))

  withLibrary("when a link from elsewhere leads to it, to the folder or into it", (parent, library) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* fs.makeDirectory(`${library}/kept`)
      yield* fs.symlink(`${library}/kept`, `${parent}/kept-link`)
      yield* fs.symlink(library, `${parent}/library-link`)
      assert.isTrue(yield* isInside(`${parent}/kept-link`, library))
      assert.isTrue(yield* isInside(`${parent}/kept-link/blobs`, library))
      assert.isTrue(yield* isInside(`${library}/kept`, `${parent}/library-link`))
    }))

  withLibrary("and not when a link in the folder leads out of it", (parent, library) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* fs.makeDirectory(`${parent}/elsewhere`)
      yield* fs.symlink(`${parent}/elsewhere`, `${library}/out`)
      assert.isFalse(yield* isInside(`${library}/out`, library))
      assert.isFalse(yield* isInside(`${library}/out/blobs`, library))
    }))

  withLibrary("and nobody can say when the folder isn't there", (parent) =>
    Effect.gen(function*() {
      const error = yield* Effect.flip(isInside(parent, `${parent}/Unplugged`))
      assert.strictEqual(error.code, "ENOENT")
    }))
})
