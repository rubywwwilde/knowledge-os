// The schema operations, called through the HTTP API the web app uses.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Api } from "@knowledge-os/domain/Api"
import { TypeId } from "@knowledge-os/domain/Type"
import { CreateType } from "@knowledge-os/domain/Operations"
import { Effect, FileSystem, Layer, Path, Schema } from "effect"
import { HttpServer } from "effect/http"
import { HttpApiTest } from "effect/http-api"
import { SchemaHandlers } from "./Http.ts"
import { Lake } from "./Lake.ts"
import { asWebApp, changeLog, lakeAt } from "./testing.ts"

// A fresh in-memory database for every test that provides it.
const HttpTest = Layer.mergeAll(SchemaHandlers, HttpServer.layerServices).pipe(
  Layer.provideMerge(lakeAt(":memory:"))
)

const makeClient = HttpApiTest.groups(Api, ["schema"])

describe("schema operations over HTTP", () => {
  it.effect("creates a type and a subtype, and get_schema lists them with their parents", () =>
    Effect.gen(function*() {
      const client = yield* makeClient
      const resources = yield* client.schema.create_type({ payload: { name: "resources" } })
      const books = yield* client.schema.create_type({ payload: { name: "books", parentId: resources.id } })
      assert.strictEqual(resources.parentId, null)
      assert.strictEqual(books.parentId, resources.id)

      const { types } = yield* client.schema.get_schema()
      assert.deepStrictEqual(types, [books, resources])
    }).pipe(Effect.provide(HttpTest)))

  // Trimming happens when the server decodes the input, over HTTP and MCP alike.
  // The typed client can't send an untrimmed name (encoding checks it), so this
  // decodes the operation's input schema directly, as both channels do.
  it.effect("trims names, and refuses an empty one, a leading # and more than 100 characters", () =>
    Effect.gen(function*() {
      const decode = Schema.decodeUnknownEffect(CreateType.input)
      const trimmed = yield* decode({ name: "  books " })
      assert.strictEqual(trimmed.name, "books")
      const longest = yield* decode({ name: "x".repeat(100) })
      assert.strictEqual(longest.name.length, 100)
      // Characters, not UTF-16 units: each emoji here is two units but one character.
      const emoji = yield* decode({ name: "📚".repeat(100) })
      assert.strictEqual(Array.from(emoji.name).length, 100)

      const refused = (name: string) => decode({ name }).pipe(Effect.flip, Effect.map((error) => error.message))
      assert.include(yield* refused("   "), "Enter a name.")
      assert.include(yield* refused(" #books"), "Leave out the leading")
      assert.include(yield* refused("x".repeat(101)), "at most 100 characters")
      assert.include(yield* refused("📚".repeat(101)), "at most 100 characters")
    }))

  it.effect("refuses a name that is taken ignoring case, in any script", () =>
    Effect.gen(function*() {
      const client = yield* makeClient
      const books = yield* client.schema.create_type({ payload: { name: "books" } })
      yield* client.schema.create_type({ payload: { name: "Книги" } })

      const latin = yield* client.schema.create_type({ payload: { name: "BOOKS" } }).pipe(Effect.flip)
      assert.strictEqual(latin._tag, "TypeNameTaken")
      if (latin._tag === "TypeNameTaken") {
        assert.deepStrictEqual(latin.existing, books)
        assert.include(latin.message, books.id)
      }

      const cyrillic = yield* client.schema.create_type({ payload: { name: "книги" } }).pipe(Effect.flip)
      assert.strictEqual(cyrillic._tag, "TypeNameTaken")

      // Greek has two lower-case sigmas, σ and the final ς; both are Σ in capitals.
      yield* client.schema.create_type({ payload: { name: "ΟΣ" } })
      const finalSigma = yield* client.schema.create_type({ payload: { name: "οσ" } }).pipe(Effect.flip)
      assert.strictEqual(finalSigma._tag, "TypeNameTaken")
      yield* client.schema.create_type({ payload: { name: "ς" } })
      const sigma = yield* client.schema.create_type({ payload: { name: "σ" } }).pipe(Effect.flip)
      assert.strictEqual(sigma._tag, "TypeNameTaken")
    }).pipe(Effect.provide(HttpTest)))

  it.effect("refuses an unknown parent and lists the types that exist", () =>
    Effect.gen(function*() {
      const client = yield* makeClient
      const resources = yield* client.schema.create_type({ payload: { name: "resources" } })
      const error = yield* client.schema.create_type({
        payload: { name: "books", parentId: TypeId.make("no-such-id") }
      }).pipe(Effect.flip)
      assert.strictEqual(error._tag, "TypeNotFound")
      if (error._tag === "TypeNotFound") {
        assert.deepStrictEqual(error.existing, [resources])
        assert.include(error.message, "#resources")
      }
    }).pipe(Effect.provide(HttpTest)))

  it.effect("renames a type and keeps its ID and parent", () =>
    Effect.gen(function*() {
      const client = yield* makeClient
      const resources = yield* client.schema.create_type({ payload: { name: "resources" } })
      const books = yield* client.schema.create_type({ payload: { name: "books", parentId: resources.id } })

      const renamed = yield* client.schema.rename_type({ payload: { id: books.id, name: "library" } })
      assert.deepStrictEqual(renamed, { ...books, name: "library" })

      // Changing only the case of a type's own name is not a collision.
      const recased = yield* client.schema.rename_type({ payload: { id: books.id, name: "Library" } })
      assert.strictEqual(recased.name, "Library")

      const taken = yield* client.schema.rename_type({ payload: { id: books.id, name: "RESOURCES" } })
        .pipe(Effect.flip)
      assert.strictEqual(taken._tag, "TypeNameTaken")

      const unknown = yield* client.schema.rename_type({ payload: { id: TypeId.make("no-such-id"), name: "x" } })
        .pipe(Effect.flip)
      assert.strictEqual(unknown._tag, "TypeNotFound")
    }).pipe(Effect.provide(HttpTest)))

  it.effect("logs one ui row per change and nothing for refused writes, reads or a rename to the same name", () =>
    Effect.gen(function*() {
      const client = yield* makeClient
      const resources = yield* client.schema.create_type({ payload: { name: "resources" } })
      yield* client.schema.rename_type({ payload: { id: resources.id, name: "Resources" } })
      const unchanged = yield* client.schema.rename_type({ payload: { id: resources.id, name: "Resources" } })
      assert.strictEqual(unchanged.name, "Resources")
      yield* client.schema.create_type({ payload: { name: "RESOURCES" } }).pipe(Effect.flip)
      yield* client.schema.get_schema()

      const rows = yield* changeLog
      assert.deepStrictEqual(rows, [
        { operation: "create_type", channel: "ui", clientName: null, affectedIds: JSON.stringify([resources.id]) },
        { operation: "rename_type", channel: "ui", clientName: null, affectedIds: JSON.stringify([resources.id]) }
      ])
    }).pipe(Effect.provide(HttpTest)))
})

describe("the database file", () => {
  it.effect("keeps the types when it is opened again", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const file = path.join(yield* fs.makeTempDirectoryScoped(), "knowledge-os.sqlite")

      // Each `Effect.provide` opens the database and closes it when done, like a
      // server start and stop.
      const created = yield* Effect.gen(function*() {
        const lake = yield* Lake
        const resources = yield* lake.createType({ name: "resources" })
        yield* lake.createType({ name: "books", parentId: resources.id })
        return yield* lake.getSchema
      }).pipe(asWebApp, Effect.provide(lakeAt(file)))

      const reopened = yield* Effect.gen(function*() {
        const lake = yield* Lake
        return yield* lake.getSchema
      }).pipe(Effect.provide(lakeAt(file)))

      assert.strictEqual(reopened.types.length, 2)
      assert.deepStrictEqual(reopened, created)
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))
})
