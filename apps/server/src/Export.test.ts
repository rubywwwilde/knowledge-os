import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import { assignKeys, exportLake } from "./Export.ts"
import { Lake } from "./Lake.ts"
import { asWebApp, lakeAt } from "./testing.ts"

describe("demo export", () => {
  it.effect("gives the same text for the same schema built in another order", () =>
    Effect.gen(function*() {
      const first = yield* Effect.gen(function*() {
        const lake = yield* Lake
        const resources = yield* lake.createType({ name: "resources" })
        yield* lake.createType({ name: "books", parentId: resources.id })
        yield* lake.createType({ name: "genres" })
        return yield* exportLake
      }).pipe(asWebApp, Effect.provide(lakeAt(":memory:")))

      const second = yield* Effect.gen(function*() {
        const lake = yield* Lake
        yield* lake.createType({ name: "genres" })
        const resources = yield* lake.createType({ name: "Resources" })
        yield* lake.createType({ name: "books", parentId: resources.id })
        yield* lake.renameType({ id: resources.id, name: "resources" })
        return yield* exportLake
      }).pipe(asWebApp, Effect.provide(lakeAt(":memory:")))

      assert.strictEqual(first, second)
      assert.deepStrictEqual(JSON.parse(first), {
        types: [
          { key: "type:books", name: "books", parent: "type:resources" },
          { key: "type:genres", name: "genres", parent: null },
          { key: "type:resources", name: "resources", parent: null }
        ]
      })
    }))

  it.effect("fails when two items would get the same key", () =>
    Effect.gen(function*() {
      const error = yield* assignKeys([
        { id: "a", kind: "type", name: "books" },
        { id: "b", kind: "type", name: "books" }
      ]).pipe(Effect.flip)
      assert.strictEqual(error._tag, "ExportKeyCollision")
      assert.deepStrictEqual(error.ids, ["a", "b"])
    }))
})
