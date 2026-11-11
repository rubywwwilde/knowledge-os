// The MCP endpoint on the server's copy of the Lake, spoken to the way an MCP
// client such as Claude Code does: JSON-RPC over HTTP POST with a session
// header. A browser syncs through the same history.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { owner } from "@knowledge-os/lake/Caller"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { type Context, Effect, FileSystem, Layer, Predicate, Schema, type Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { instructions, McpRoutes } from "./Mcp.ts"
import * as ServerLake from "./ServerLake.ts"
import type { SyncHistory } from "./SyncHistory.ts"
import { browser, eventually, freshHistory, serverCopy, syncEndpoint } from "./testing.ts"
import { type Lake, Objects as ObjectOperations } from "@knowledge-os/lake/operations"
import { Reads } from "@knowledge-os/lake/queries"

const JsonRpcResponse = Schema.Struct({
  result: Schema.optional(Schema.Unknown),
  error: Schema.optional(Schema.Unknown)
})
const ToolResult = Schema.Struct({
  isError: Schema.Boolean,
  content: Schema.Array(Schema.Struct({ type: Schema.String, text: Schema.optional(Schema.String) })),
  structuredContent: Schema.optional(Schema.Unknown)
})
const ToolList = Schema.Struct({
  tools: Schema.Array(Schema.Struct({
    name: Schema.String,
    inputSchema: Schema.Struct({ type: Schema.Literals(["object"]), additionalProperties: Schema.Boolean }),
    annotations: Schema.Struct({
      readOnlyHint: Schema.Boolean,
      destructiveHint: Schema.Boolean,
      idempotentHint: Schema.Boolean,
      openWorldHint: Schema.Boolean
    })
  }))
})
const InvalidParams = Schema.Struct({ code: Schema.Literals([-32602]), message: Schema.String })
const Initialized = Schema.Struct({ result: Schema.Struct({ instructions: Schema.optional(Schema.String) }) })

const ObjectView = Schema.Struct({
  id: Schema.String,
  name: Schema.String,
  typeIds: Schema.Array(Schema.String),
  supertypeId: Schema.NullOr(Schema.String),
  text: Schema.NullOr(Schema.String),
  trashed: Schema.Boolean
})
const Property = Schema.Struct({ propertyId: Schema.String, name: Schema.String, expectedTypeIds: Schema.Array(Schema.String) })
const PropertyWithValues = Schema.Struct({
  ...Property.fields,
  values: Schema.Array(Schema.Struct({ relationId: Schema.String, object: ObjectView }))
})
const ObjectDetails = Schema.Struct({
  object: ObjectView,
  properties: Schema.Array(PropertyWithValues),
  extraProperties: Schema.Array(PropertyWithValues)
})
const CreatedProperty = Schema.Struct({ property: Property, partnerPropertyId: Schema.String })
const AddedValue = Schema.Struct({ relationId: Schema.String, value: ObjectView })
const Objects = Schema.Struct({ objects: Schema.Array(ObjectView) })
const Types = Schema.Struct({ types: Schema.Array(ObjectView) })
const Properties = Schema.Struct({ properties: Schema.Array(Property) })

// The server as main.ts runs it, on a fresh history: its copy of the Lake on
// disk, MCP on that copy, and the sync endpoint on a free port for browsers.
const server = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const port = yield* syncEndpoint(history)
  return { history, copy, port }
})

// An MCP client named `clientName` on the server copy's services.
const connect = Effect.fnUntraced(function*(context: Context.Context<Lake | LakeStore.LakeStore>, clientName = "test-agent") {
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        McpRoutes.pipe(Layer.provide([Layer.succeedContext(context), HttpServer.layerServices])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  let sessionId: string | undefined
  let nextId = 1

  const post = (message: object, headers: Record<string, string> = {}) =>
    Effect.promise(() =>
      handler(
        new Request("http://127.0.0.1/mcp", {
          method: "POST",
          headers: {
            "host": "127.0.0.1:8100",
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-06-18",
            ...(sessionId === undefined ? {} : { "mcp-session-id": sessionId }),
            ...headers
          },
          body: JSON.stringify({ jsonrpc: "2.0", ...message })
        })
      )
    )

  const request = Effect.fnUntraced(function*(method: string, params: object) {
    const response = yield* post({ id: nextId++, method, params })
    const body = yield* Effect.promise(() => response.json())
    return yield* Schema.decodeUnknownEffect(JsonRpcResponse)(body)
  })

  const initialized = yield* post({
    id: nextId++,
    method: "initialize",
    params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: clientName, version: "1" } }
  })
  sessionId = initialized.headers.get("mcp-session-id") ?? undefined
  const initializeResult = yield* Effect.promise(() => initialized.json()).pipe(
    Effect.flatMap(Schema.decodeUnknownEffect(Initialized)),
    Effect.map((body) => body.result)
  )
  yield* post({ method: "notifications/initialized" })

  const callTool = Effect.fnUntraced(function*(name: string, args: object) {
    const response = yield* request("tools/call", { name, arguments: args })
    return yield* Schema.decodeUnknownEffect(ToolResult)(response.result)
  })
  // A call that must succeed, with its result decoded.
  const call = <S extends Schema.Top>(result: S) =>
    Effect.fnUntraced(function*(name: string, args: object) {
      const answer = yield* callTool(name, args)
      assert.isFalse(answer.isError, `${name}: ${answer.content[0]?.text}`)
      return yield* Schema.decodeUnknownEffect(result)(answer.structuredContent)
    })
  // A call that must be refused, with its message.
  const refused = Effect.fnUntraced(function*(name: string, args: object) {
    const answer = yield* callTool(name, args)
    assert.isTrue(answer.isError, name)
    assert.isUndefined(answer.structuredContent)
    return answer.content[0]?.text ?? ""
  })
  // A call whose arguments the tool's schema rejects.
  const invalid = Effect.fnUntraced(function*(name: string, args: object) {
    const response = yield* request("tools/call", { name, arguments: args })
    assert.isUndefined(response.result)
    return yield* Schema.decodeUnknownEffect(InvalidParams)(response.error)
  })
  const listTools = request("tools/list", {}).pipe(
    Effect.flatMap((response) => Schema.decodeUnknownEffect(ToolList)(response.result))
  )
  return { initializeResult, post, call, refused, invalid, listTools }
})

// The events the server's copy has pushed for its callers, leaving out the
// built-in objects it created when it booted.
const serverEvents = (history: SyncHistory["Service"]) =>
  history.read(LakeStore.firstSpaceId, 0, 100_000).pipe(
    Effect.map(({ events }) =>
      events.map(({ event }) => event).filter((event) =>
        event.clientId === ServerLake.clientId &&
        !(Predicate.hasProperty(event.args, "channel") && event.args.channel === "system")
      )
    )
  )

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

// Which tools only read, which only add, and which change nothing more when
// repeated. The rest overwrite or remove.
const readTools = ["get_object", "list_objects", "list_types", "get_properties"]
const addingTools = ["create_object", "create_type", "create_property", "add_property", "add_value", "restore"]
const repeatableTools = [
  ...readTools, "add_property", "rename", "set_type", "remove_value", "set_text", "trash", "restore"
]
const allTools = [
  ...readTools, ...addingTools, "rename", "set_type", "replace_value", "remove_value", "set_text", "trash"
]

describe("MCP endpoint", () => {
  it.live("tells an agent how the tools fit together when it connects", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const mcp = yield* connect(copy.context)
      assert.strictEqual(mcp.initializeResult.instructions, instructions)
      // Every tool the instructions name exists.
      const { tools } = yield* mcp.listTools
      const named = instructions.match(/\b[a-z]+_[a-z_]+\b/g) ?? []
      assert.includeMembers(tools.map((tool) => tool.name), [...new Set(named)])
    })), 60_000)

  it.live("lists the tools with strict inputs and hints that say what each one does", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const mcp = yield* connect(copy.context)
      const { tools } = yield* mcp.listTools
      assert.deepStrictEqual(tools.map((tool) => tool.name).sort(), [...allTools].sort())
      for (const tool of tools) {
        assert.isFalse(tool.inputSchema.additionalProperties, tool.name)
        assert.isFalse(tool.annotations.openWorldHint, tool.name)
        assert.strictEqual(tool.annotations.readOnlyHint, readTools.includes(tool.name), tool.name)
        assert.strictEqual(tool.annotations.destructiveHint, ![...readTools, ...addingTools].includes(tool.name), tool.name)
        assert.strictEqual(tool.annotations.idempotentHint, repeatableTools.includes(tool.name), tool.name)
      }
    })), 60_000)

  it.live("shows an agent's changes in the browser and the browser's in MCP reads, recording the agent", () =>
    live(Effect.gen(function*() {
      const { copy, history, port } = yield* server
      const mcp = yield* connect(copy.context)
      const web = yield* browser(port)
      const nameInBrowser = (id: string) =>
        web(Reads.get(id)).pipe(Effect.map((object) => object.name), Effect.orElseSucceed(() => ""))

      const dune = yield* mcp.call(ObjectView)("create_object", { name: "Dune" })
      assert.deepStrictEqual(dune.typeIds, [SystemTypeId.thing])
      yield* eventually(Effect.map(nameInBrowser(dune.id), (name) => name === "Dune"))
      yield* mcp.call(ObjectView)("rename", { id: dune.id, name: "Dune Messiah" })
      yield* eventually(Effect.map(nameInBrowser(dune.id), (name) => name === "Dune Messiah"))

      const solaris = yield* web(ObjectOperations.create({ name: "Solaris" }))
      yield* eventually(Effect.map(
        mcp.call(Objects)("list_objects", {}),
        ({ objects }) => objects.some((object) => object.id === solaris.id)
      ))
      assert.strictEqual((yield* mcp.call(ObjectDetails)("get_object", { id: solaris.id })).object.name, "Solaris")

      const events = yield* serverEvents(history)
      assert.deepStrictEqual(events.map((event) => event.name), ["v1.ObjectCreated", "v1.ObjectRenamed"])
      for (const event of events) {
        assert.deepInclude(event.args as object, { channel: "mcp", client: "test-agent", person: owner })
      }
    })), 60_000)

  it.live("builds types, properties and values, and changes and removes them", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const mcp = yield* connect(copy.context)
      const object = mcp.call(ObjectView)
      const details = (id: string) => mcp.call(ObjectDetails)("get_object", { id })

      const books = yield* object("create_type", { name: "books" })
      assert.strictEqual(books.supertypeId, SystemTypeId.thing)
      const people = yield* object("create_type", { name: "people" })
      const novels = yield* object("create_type", { name: "novels", supertypeId: books.id })
      const types = (yield* mcp.call(Types)("list_types", {})).types
      assert.includeMembers(types.map((type) => type.id), [SystemTypeId.thing, books.id, people.id, novels.id])

      const author = yield* mcp.call(CreatedProperty)("create_property", {
        id: books.id, name: "Author", valueKind: "objects", expectedTypeId: people.id
      })
      assert.deepStrictEqual(author.property.expectedTypeIds, [people.id])
      const published = yield* mcp.call(CreatedProperty)("create_property", { id: books.id, name: "Published", valueKind: "dates" })
      const pages = yield* mcp.call(CreatedProperty)("create_property", { id: novels.id, name: "Pages", valueKind: "numbers" })
      assert.deepStrictEqual(pages.property.expectedTypeIds, [SystemTypeId.number])
      // A novel shows the properties books record, then its own.
      assert.deepStrictEqual((yield* mcp.call(Properties)("get_properties", { typeId: novels.id })).properties.map((property) => property.name), [
        "Author", "Published", "Pages"
      ])

      const dune = yield* object("create_object", { name: "Dune", typeId: novels.id })
      const frank = yield* object("create_object", { name: "Frank Herbert", typeId: people.id })
      const byFrank = yield* mcp.call(AddedValue)("add_value", {
        id: dune.id, propertyId: author.property.propertyId, value: { objectId: frank.id }
      })
      // Adding the same value again changes nothing.
      const again = yield* mcp.call(AddedValue)("add_value", {
        id: dune.id, propertyId: author.property.propertyId, value: { objectId: frank.id }
      })
      assert.strictEqual(again.relationId, byFrank.relationId)
      yield* mcp.call(AddedValue)("add_value", { id: dune.id, propertyId: published.property.propertyId, value: { date: "1965-08-01" } })
      const pagesValue = yield* mcp.call(AddedValue)("add_value", { id: dune.id, propertyId: pages.property.propertyId, value: { number: "412" } })
      // A number never changes: an edit replaces it with another.
      const replaced = yield* mcp.call(AddedValue)("replace_value", {
        id: dune.id, relationId: pagesValue.relationId, value: { number: "896" }
      })
      assert.strictEqual(replaced.value.name, "896")
      assert.include(
        yield* mcp.refused("replace_value", { id: dune.id, relationId: pagesValue.relationId, value: { number: "900" } }),
        "trash"
      )
      // `after` puts a value right after another, or first with null.
      yield* mcp.call(AddedValue)("add_value", { id: dune.id, propertyId: pages.property.propertyId, value: { number: "1" }, after: null })
      yield* mcp.call(AddedValue)("add_value", {
        id: dune.id, propertyId: pages.property.propertyId, value: { number: "2" }, after: replaced.relationId
      })

      const values = (yield* details(dune.id)).properties.map((property) => [property.name, property.values.map((value) => value.object.name)])
      assert.deepStrictEqual(values, [["Author", ["Frank Herbert"]], ["Published", ["1965-08-01"]], ["Pages", ["1", "896", "2"]]])
      // Frank Herbert shows the partner, which no type of his records.
      const partner = (yield* details(frank.id)).extraProperties
      assert.deepStrictEqual(partner.map((property) => [property.propertyId, property.name, property.values.map((value) => value.object.id)]), [
        [author.partnerPropertyId, "Author of", [dune.id]]
      ])

      // An existing property recorded on another type.
      const added = yield* mcp.call(Property)("add_property", { id: people.id, propertyId: published.property.propertyId })
      assert.strictEqual(added.name, "Published")
      assert.deepStrictEqual((yield* mcp.call(Properties)("get_properties", { typeId: people.id })).properties.map((property) => property.name), ["Published"])

      const removed = yield* mcp.call(ObjectDetails)("remove_value", { id: dune.id, relationId: byFrank.relationId })
      assert.deepStrictEqual(removed.properties[0]?.values, [])

      assert.deepStrictEqual((yield* object("set_type", { id: dune.id, typeId: books.id })).typeIds, [books.id])
      assert.isTrue((yield* object("trash", { id: frank.id })).trashed)
      assert.isFalse((yield* mcp.call(Objects)("list_objects", { typeId: people.id })).objects.some((o) => o.id === frank.id))
      assert.isFalse((yield* object("restore", { id: frank.id })).trashed)
      assert.strictEqual((yield* object("rename", { id: author.property.propertyId, name: "Written by" })).name, "Written by")
    })), 60_000)

  it.live("adds a text as a value, with the format the agent names, and changes its words and its format", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const mcp = yield* connect(copy.context)
      const dune = yield* mcp.call(ObjectView)("create_object", { name: "Dune" })
      const description = yield* mcp.call(CreatedProperty)("create_property", { id: dune.id, name: "Description", valueKind: "texts" })
      assert.deepStrictEqual(description.property.expectedTypeIds, [SystemTypeId.text])
      const added = yield* mcp.call(AddedValue)("add_value", {
        id: dune.id, propertyId: description.property.propertyId, value: { text: "A novel", formatId: SystemTypeId.plaintext }
      })
      assert.deepInclude(added.value, { name: "", text: "A novel", typeIds: [SystemTypeId.text, SystemTypeId.plaintext] })
      // The same words again make a second text.
      const second = yield* mcp.call(AddedValue)("add_value", {
        id: dune.id, propertyId: description.property.propertyId, value: { text: "A novel", formatId: SystemTypeId.plaintext }
      })
      assert.notStrictEqual(second.value.id, added.value.id)

      const edited = yield* mcp.call(ObjectView)("set_text", { id: added.value.id, text: "A novel about the desert" })
      assert.strictEqual(edited.text, "A novel about the desert")
      // A text's format is a type of it: set_type with a format replaces only the format.
      const markdown = yield* mcp.call(ObjectView)("set_type", { id: added.value.id, typeId: SystemTypeId.markdown })
      assert.deepStrictEqual(markdown.typeIds, [SystemTypeId.text, SystemTypeId.markdown])
      const shown = (yield* mcp.call(ObjectDetails)("get_object", { id: dune.id })).extraProperties[0]?.values
      assert.deepStrictEqual(shown?.map((value) => value.object.text), ["A novel about the desert", "A novel"])

      assert.include(yield* mcp.refused("set_text", { id: dune.id, text: "x" }), "isn't a text")

      // A note on its own is an object of a type under #text, with a format and empty words.
      const notes = yield* mcp.call(ObjectView)("create_type", { name: "notes", supertypeId: SystemTypeId.text })
      const note = yield* mcp.call(ObjectView)("create_object", {
        name: "Thoughts on Dune", typeId: notes.id, formatId: SystemTypeId.markdown
      })
      assert.deepStrictEqual(note.typeIds, [SystemTypeId.text, SystemTypeId.markdown, notes.id])
      assert.deepInclude(note, { name: "Thoughts on Dune", text: "" })
      const written = yield* mcp.call(ObjectView)("set_text", { id: note.id, text: "The desert planet." })
      assert.strictEqual(written.text, "The desert planet.")
      // set_type keeps #text and its format.
      const untyped = yield* mcp.call(ObjectView)("set_type", { id: note.id, typeId: SystemTypeId.text })
      assert.deepStrictEqual(untyped.typeIds, [SystemTypeId.text, SystemTypeId.markdown])
      assert.strictEqual((yield* mcp.call(ObjectView)("rename", { id: added.value.id, name: "Blurb" })).name, "Blurb")
      // A text needs a format, no other object takes one, and a type under #text is only for texts.
      assert.include(yield* mcp.refused("create_object", { typeId: notes.id }), "needs a format")
      assert.include(
        yield* mcp.refused("create_object", { name: "Solaris", formatId: SystemTypeId.plaintext }),
        "Only a text has a format"
      )
      yield* mcp.invalid("create_object", { typeId: notes.id, formatId: SystemTypeId.thing })
      assert.include(yield* mcp.refused("set_type", { id: dune.id, typeId: notes.id }), "only for texts")
      // A text's words may be empty.
      const empty = yield* mcp.call(AddedValue)("add_value", {
        id: dune.id, propertyId: description.property.propertyId, value: { text: "", formatId: SystemTypeId.plaintext }
      })
      assert.strictEqual(empty.value.text, "")
      // A text as a value needs a format too, and only a format will do.
      yield* mcp.invalid("add_value", { id: dune.id, propertyId: description.property.propertyId, value: { text: "x" } })
      yield* mcp.invalid("add_value", {
        id: dune.id, propertyId: description.property.propertyId, value: { text: "x", formatId: SystemTypeId.thing }
      })
    })), 60_000)

  it.live("refuses invalid changes and malformed inputs, and commits nothing for them", () =>
    live(Effect.gen(function*() {
      const { copy, history } = yield* server
      const mcp = yield* connect(copy.context)
      const books = yield* mcp.call(ObjectView)("create_type", { name: "books" })
      const dune = yield* mcp.call(ObjectView)("create_object", { name: "Dune", typeId: books.id })
      const pages = yield* mcp.call(CreatedProperty)("create_property", { id: books.id, name: "Pages", valueKind: "numbers" })
      const before = (yield* serverEvents(history)).length

      assert.include(yield* mcp.refused("rename", { id: "no-such-id", name: "x" }), "no-such-id")
      assert.include(yield* mcp.refused("set_type", { id: dune.id, typeId: dune.id }), "isn't a type")
      assert.include(yield* mcp.refused("rename", { id: SystemTypeId.thing, name: "stuff" }), "built in")
      assert.include(
        yield* mcp.refused("add_value", { id: dune.id, propertyId: pages.property.propertyId, value: { number: "many" } }),
        "isn't a number"
      )
      assert.include(
        yield* mcp.refused("create_property", { id: books.id, name: "Year", valueKind: "numbers", expectedTypeId: books.id }),
        "only for a property of objects"
      )
      yield* mcp.call(ObjectView)("trash", { id: books.id })
      assert.include(yield* mcp.refused("create_property", { id: books.id, name: "Author", valueKind: "objects" }), "trash")
      const trashed = (yield* serverEvents(history)).length
      assert.strictEqual(trashed, before + 1, "only the trashing committed")

      yield* mcp.invalid("rename", { id: dune.id, name: "Dune", typeId: books.id })
      yield* mcp.invalid("create_property", { id: books.id, name: "Year", valueKind: "text" })
      yield* mcp.invalid("add_value", { id: dune.id, propertyId: pages.property.propertyId, value: { number: "1", date: "1965-08-01" } })
      yield* mcp.invalid("replace_value", { id: dune.id, relationId: "x", value: { newObject: "Paul" } })
      yield* mcp.invalid("list_types", { unexpected: true })
      assert.strictEqual((yield* serverEvents(history)).length, trashed)
    })), 60_000)

  it.live("rejects requests from a browser page", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const mcp = yield* connect(copy.context)
      const response = yield* mcp.post({ id: 99, method: "tools/list", params: {} }, { origin: "http://localhost:5173" })
      assert.strictEqual(response.status, 403)
    })), 60_000)

  // A page whose domain points at 127.0.0.1 (DNS rebinding); see LocalOnly.ts.
  it.live("rejects requests addressed to another domain", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const mcp = yield* connect(copy.context)
      const response = yield* mcp.post({ id: 99, method: "tools/list", params: {} }, { host: "evil.example:8100" })
      assert.strictEqual(response.status, 403)
    })), 60_000)
})
