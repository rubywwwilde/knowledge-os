// The MCP endpoint on the server's copy of the Lake, spoken to the way an MCP
// client such as Claude Code does: JSON-RPC over HTTP POST with a session
// header. A browser syncs through the same history.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it, vi } from "@effect/vitest"
import { owner } from "@knowledge-os/lake/Caller"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Clock, Context, Effect, Exit, FileSystem, Layer, Predicate, Schema, Scope } from "effect"
import { MaterializeError, SqliteError, UnknownError } from "@livestore/common"
import { StoreInternalsSymbol } from "@livestore/livestore"
import { HttpRouter, HttpServer } from "effect/http"
import { lstat } from "node:fs/promises"
import { BlobStore } from "./BlobStore.ts"
import { idleGraph } from "./GraphInboxFake.ts"
import * as Look from "./Look.ts"
import { instructions, McpRoutes } from "./Mcp.ts"
import { PipelineView } from "./PipelineView.ts"
import { Search } from "./Search.ts"
import { idleSearch } from "./SearchFake.ts"
import { largest, pictureAtMost } from "./ReadFile.ts"
import * as ServerLake from "./ServerLake.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { browser, eventually, freshHistory, serverCopy, syncEndpoint, updater } from "./testing.ts"
import { Files, Folders, type Lake, Objects as ObjectOperations } from "@knowledge-os/lake/operations"
import { Reads } from "@knowledge-os/lake/queries"

// The pipeline as MCP's reading tools see it when nothing is going on: ready, and knowing nothing. They are
// tested on a pipeline of their own in McpPipeline.test.ts, and `search` in McpSearch.test.ts.
const idlePipeline = Layer.mock(PipelineView)({
  availability: Effect.succeed({ state: "ready" }),
  health: Effect.succeed({ availability: { state: "ready" }, serverStartedAt: "2026-01-01T00:00:00Z",
    workerStartedAt: null, starts: 1, events: [] }),
  states: (versions) => Effect.succeed({
    availability: { state: "ready" },
    versions: versions.map((version) => ({ contentId: version.contentId, handOff: { kind: "unknown_version" } }))
  }),
  note: () => Effect.succeed({ found: false })
})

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

const Version = Schema.Struct({ contentId: Schema.String, size: Schema.Finite, modifiedAt: Schema.String })
const FileView = Schema.Struct({
  path: Schema.NullOr(Schema.String),
  folderId: Schema.NullOr(Schema.String),
  gone: Schema.Boolean,
  mediaType: Schema.String,
  version: Schema.NullOr(Version),
  sameContent: Schema.optionalKey(Schema.Struct({
    here: Schema.Finite,
    gone: Schema.Finite,
    inTrash: Schema.Finite,
    files: Schema.optionalKey(Schema.Array(Schema.Struct({ id: Schema.String, state: Schema.String })))
  }))
})
const ObjectView = Schema.Struct({
  id: Schema.String,
  name: Schema.String,
  typeIds: Schema.Array(Schema.String),
  supertypeId: Schema.NullOr(Schema.String),
  text: Schema.NullOr(Schema.String),
  file: Schema.NullOr(FileView),
  trashed: Schema.Boolean
})
// What read_file answers: the file as JSON in a text item, then its bytes as text, an image or a
// resource. No structured content, which would hide the text items from Claude Code's model.
const FileRead = Schema.Struct({
  operationId: Schema.String,
  id: Schema.String,
  name: Schema.String,
  path: Schema.NullOr(Schema.String),
  gone: Schema.Boolean,
  mediaType: Schema.String,
  version: Version
})
const ReadFileResult = Schema.Struct({
  isError: Schema.optional(Schema.Boolean),
  structuredContent: Schema.optional(Schema.Undefined),
  content: Schema.Tuple([
    Schema.Struct({ type: Schema.Literal("text"), text: Schema.fromJsonString(FileRead) }),
    Schema.Union([
      Schema.Struct({ type: Schema.Literal("text"), text: Schema.String }),
      Schema.Struct({ type: Schema.Literal("image"), data: Schema.String, mimeType: Schema.String }),
      Schema.Struct({
        type: Schema.Literal("resource"),
        resource: Schema.Struct({ uri: Schema.String, mimeType: Schema.String, blob: Schema.String })
      })
    ])
  ])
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

// An MCP client named `clientName` on the server copy's services, with the blob store in
// `blobs`, or in a directory of its own.
const connect = Effect.fnUntraced(function*(
  context: Context.Context<Lake | LakeStore.LakeStore>,
  clientName = "test-agent",
  blobs?: string
) {
  const store = BlobStore.layer(blobs ?? (yield* (yield* FileSystem.FileSystem).makeTempDirectoryScoped())).pipe(
    Layer.provide(NodeServices.layer)
  )
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        // Node's services last: HttpServer.layerServices has a file system that finds no file, and
        // read_file reads the blobs through the file system.
        McpRoutes.pipe(Layer.provide([
          Layer.succeedContext(context), store, idlePipeline, Layer.succeed(Search, idleSearch), idleGraph, HttpServer.layerServices, NodeServices.layer
        ])),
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
  // A call's result as it came, for a result that isn't JSON alone.
  const raw = (name: string, args: object) =>
    request("tools/call", { name, arguments: args }).pipe(Effect.map((response) => response.result))
  return { initializeResult, post, call, refused, invalid, listTools, raw }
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
const readTools = ["workspace_health", "get_object", "list_objects", "list_types", "get_properties", "read_file", "processing", "read_note", "search", "read_citation", "watched_folders"]
// `answer` (SPEC-091) reads too, but each call writes anew and spends, and the passages may go to a cloud model.
const answerTool = "answer"
const addingTools = ["create_object", "create_type", "create_property", "add_property", "add_value", "restore", "look_in_folder"]
const repeatableTools = [
  ...readTools, "add_property", "rename", "set_type", "remove_value", "set_text", "trash", "restore", "look_in_folder"
]
// The inbox's tools (McpInbox.ts, tested in McpInbox.test.ts): readers, decisions that change the inbox only, and the apply.
const inboxReadTools = ["inbox_list", "inbox_show", "registry_show", "types_preview", "graph_run_status"]
const inboxDecisionTools = ["inbox_accept", "inbox_merge", "inbox_defer", "inbox_reject", "inbox_reopen"]
const applyTool = "types_apply"
// The operations tools (McpOperations.ts, tested in McpOperations.test.ts): three read, two act after the person confirms.
const operationsReadTools = ["operations_status", "diagnostics_export", "update_status"]
const operationsActTools = ["retry_group", "service_resume"]
const allTools = [
  ...readTools, ...operationsReadTools, ...operationsActTools, answerTool, ...addingTools, "rename", "set_type", "replace_value", "remove_value", "set_text", "trash",
  ...inboxReadTools, ...inboxDecisionTools, applyTool
]

describe("MCP endpoint", () => {
  it.live("guards both creations against independent writes before and between them", () =>
    live(Effect.gen(function*() {
      const history = yield* freshHistory
      const copy = yield* serverCopy(history, yield* (yield* FileSystem.FileSystem).makeTempDirectoryScoped(), yield* Effect.scope)
      const head = history.head(LakeStore.firstSpaceId)
      const position = yield* LakeStore.historyPosition.pipe(Effect.provideContext(copy.context))
      const settled = eventually(Effect.gen(function*() {
        const current = yield* head
        return current > 0 && current === (yield* position)
      }))
      yield* settled
      const before = yield* head
      const other = yield* connect(copy.context)
      const mcp = yield* connect(Context.add(copy.context, SyncHistory, history))
      const create = mcp.call(ObjectView)
      const edit = other.call(ObjectView)
      yield* other.refused("create_type", { name: "unavailable", expectedHistoryHead: before })
      yield* mcp.invalid("create_type", { name: "invalid", expectedHistoryHead: 1.5 })
      yield* edit("create_object", { name: "before" })
      yield* settled
      yield* mcp.refused("create_type", { name: "stale", expectedHistoryHead: before })
      const type = yield* create("create_type", { name: "Marker", expectedHistoryHead: before + 1 })
      yield* settled
      yield* edit("create_object", { name: "between" })
      yield* settled
      yield* mcp.refused("create_object", { name: "stale", typeId: type.id, expectedHistoryHead: before + 2 })
      yield* create("create_object", { name: "confirmed", typeId: type.id, expectedHistoryHead: before + 3 })
      yield* settled
      assert.strictEqual(yield* head, before + 4)
      assert.strictEqual((yield* serverEvents(history)).length, 4)
    })), 60_000)

  // SPEC-348, AC-1: while the copy made before an update can still be returned, no change is acknowledged.
  it.live("refuses every change while an update can still be undone, reads as before, and takes changes afterwards", () =>
    live(Effect.gen(function*() {
      const update = yield* updater
      const { copy, history } = yield* server
      const mcp = yield* connect(copy.context)
      const dune = yield* mcp.call(ObjectView)("create_object", { name: "Dune" })
      yield* eventually(Effect.map(serverEvents(history), (events) => events.length === 1))

      yield* Effect.sync(update.pause)
      const calls: ReadonlyArray<readonly [string, object]> = [
        ["create_object", { name: "Dune Messiah" }],
        ["create_type", { name: "Book" }],
        ["create_property", { id: dune.id, name: "Author", valueKind: "texts" }],
        ["rename", { id: dune.id, name: "Dune (paused)" }],
        ["set_text", { id: dune.id, text: "Paused." }],
        ["trash", { id: dune.id }]
      ]
      for (const [name, args] of calls) {
        assert.include(yield* mcp.refused(name, args), "nothing was changed", name)
      }
      assert.deepStrictEqual((yield* mcp.call(Objects)("list_objects", {})).objects.map((object) => object.name), ["Dune"])
      // Longer than the copy takes to send a change to the history.
      yield* Effect.sleep("300 millis")
      assert.lengthOf(yield* serverEvents(history), 1)

      yield* Effect.sync(update.resume)
      yield* mcp.call(ObjectView)("create_object", { name: "Dune Messiah" })
      yield* eventually(Effect.map(serverEvents(history), (events) => events.length === 2))
    })), 60_000)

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
        assert.strictEqual(tool.annotations.openWorldHint, tool.name === answerTool || tool.name === applyTool, tool.name)
        assert.strictEqual(tool.annotations.readOnlyHint, [...readTools, answerTool, ...inboxReadTools, ...operationsReadTools].includes(tool.name), tool.name)
        assert.strictEqual(tool.annotations.destructiveHint, ![...readTools, answerTool, ...addingTools, ...inboxReadTools, ...inboxDecisionTools, ...operationsReadTools, ...operationsActTools].includes(tool.name), tool.name)
        assert.strictEqual(tool.annotations.idempotentHint, [...repeatableTools, ...inboxReadTools, ...operationsReadTools].includes(tool.name), tool.name)
      }
    })), 60_000)

  it.live("reads workspace health without allowing workspace selection", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const mcp = yield* connect(copy.context)
      const read = mcp.call(Schema.Struct({ workspace: Schema.String, operationId: Schema.String,
        backup: Schema.Struct({ freshnessReason: Schema.String }) }))
      const first = yield* read("workspace_health", {})
      assert.equal(first.backup.freshnessReason, "no_policy")
      yield* mcp.invalid("workspace_health", { workspace: "another" })
      const next = yield* read("workspace_health", {})
      assert.notEqual(next.operationId, first.operationId)
      assert.equal(next.workspace, first.workspace)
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

  it.live("says beside a day that an assertion made where its year comes from, and nothing beside a day typed by hand (SPEC-330)", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const mcp = yield* connect(copy.context)
      const object = mcp.call(ObjectView)
      const property = mcp.call(CreatedProperty)
      const add = mcp.call(AddedValue)
      const Dated = Schema.Struct({
        properties: Schema.Array(Schema.Struct({
          name: Schema.String,
          values: Schema.Array(Schema.Struct({
            object: ObjectView,
            dateBasis: Schema.optional(Schema.Array(Schema.Struct({
              written: Schema.optional(Schema.String), rule: Schema.optional(Schema.String), yearComputed: Schema.Literals(["yes", "no", "unknown"])
            })))
          }))
        }))
      })
      const tasks = yield* object("create_type", { name: "Task" })
      const due = yield* property("create_property", { id: tasks.id, name: "Due date", valueKind: "dates" })
      const assertionType = yield* object("create_type", { name: "Assertion" })
      const field = (name: string, valueKind: "objects" | "dates" | "texts") =>
        property("create_property", { id: assertionType.id, name, valueKind }).pipe(Effect.map((made) => made.property.propertyId))
      const fields = {
        subject: yield* field("Subject", "objects"), relation: yield* field("Relation", "objects"), date: yield* field("Date", "dates"),
        written: yield* field("Date as written", "texts"), refDate: yield* field("Reference date", "dates"),
        rule: yield* field("Reference rule", "objects"), kind: yield* field("Time kind", "objects"), from: yield* field("Valid from", "dates")
      }
      const member = (name: string) => object("create_object", { name })
      const day = (id: string, propertyId: string, value: string) => add("add_value", { id, propertyId, value: { date: value } })
      const task = (name: string) => object("create_object", { name, typeId: tasks.id })
      const made = (name: string, written: string, dayValue: string) =>
        Effect.gen(function*() {
          const subject = yield* task(name)
          yield* day(subject.id, due.property.propertyId, dayValue)
          const a = yield* object("create_object", { name: `assertion of ${name}`, typeId: assertionType.id })
          yield* add("add_value", { id: a.id, propertyId: fields.subject, value: { objectId: subject.id } })
          yield* add("add_value", { id: a.id, propertyId: fields.relation, value: { objectId: due.property.propertyId } })
          yield* day(a.id, fields.date, dayValue)
          yield* add("add_value", { id: a.id, propertyId: fields.written, value: { text: written, formatId: SystemTypeId.plaintext } })
          yield* day(a.id, fields.refDate, "2026-05-14")
          yield* day(a.id, fields.from, "2026-05-14")
          yield* add("add_value", { id: a.id, propertyId: fields.rule, value: { objectId: (yield* member("modified time (weak)")).id } })
          yield* add("add_value", { id: a.id, propertyId: fields.kind, value: { objectId: (yield* member("holds at")).id } })
          return subject
        })
      const computed = yield* made("Report", "до 15 февраля", "2027-02-15")
      const stated = yield* made("Budget", "1 марта 2027", "2027-03-01")
      const typed = yield* task("Typed by hand")
      yield* day(typed.id, due.property.propertyId, "2028-01-01")
      const basis = (id: string) =>
        mcp.call(Dated)("get_object", { id }).pipe(Effect.map((got) => got.properties.find((p) => p.name === "Due date")!.values[0]!.dateBasis))
      assert.deepStrictEqual(yield* basis(computed.id), [{ written: "до 15 февраля", rule: "modified_time_weak", yearComputed: "yes" }])
      assert.deepStrictEqual(yield* basis(stated.id), [{ written: "1 марта 2027", rule: "modified_time_weak", yearComputed: "no" }])
      assert.isUndefined(yield* basis(typed.id))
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

  it.live("lists files with their path and version, and reads a file's bytes as text, a picture or a resource", () =>
    live(Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const { copy } = yield* server
      const blobs = `${yield* fs.makeTempDirectoryScoped()}/blobs`
      const sources = yield* fs.makeTempDirectoryScoped()
      // Puts the bytes in the blob store, as the folder watch does, and records the file in the
      // folder at `path`.
      const folder = yield* copy.run(Folders.record({ name: "Library" }))
      const file = Effect.fnUntraced(function*(path: string, bytes: Uint8Array) {
        const source = `${sources}/${path.replaceAll("/", "-")}`
        yield* fs.writeFile(source, bytes)
        const look = Look.of(yield* Effect.promise(() => lstat(source, { bigint: true })))
        const stored = yield* BlobStore.use((store) => store.put(source, look)).pipe(
          Effect.provide(BlobStore.layer(blobs).pipe(Layer.provide(NodeServices.layer)))
        )
        const version = { ...stored, modifiedAt: "2026-11-14T09:00:00Z" }
        return yield* copy.run(Files.record({ placement: { folderId: folder.id, path }, version }))
      })
      const words = "# Дюна\n\nA beginning is the time for taking the most delicate care.\n"
      const note = yield* file("notes/Дюна.md", new TextEncoder().encode(words))
      const picture = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 1, 2])
      const dot = yield* file("pictures/dot.png", picture)
      const pdf = new TextEncoder().encode("%PDF-1.4\n%\u00e2\u00e3\n")
      const book = yield* file("books/Dune.pdf", pdf)
      // Bytes that aren't UTF-8 under a text's name go as a resource.
      const broken = yield* file("notes/broken.md", new Uint8Array([0x23, 0x20, 0xff, 0xfe]))

      const mcp = yield* connect(copy.context, "test-agent", blobs)
      const listed = (yield* mcp.call(Objects)("list_objects", { typeId: SystemTypeId.file })).objects
      assert.sameMembers(listed.map((object) => object.file?.path), ["notes/Дюна.md", "pictures/dot.png", "books/Dune.pdf", "notes/broken.md"])
      const noteView = (yield* mcp.call(ObjectDetails)("get_object", { id: note.id })).object
      assert.deepStrictEqual(noteView.file, {
        path: "notes/Дюна.md",
        folderId: folder.id,
        gone: false,
        mediaType: "text/markdown",
        version: { contentId: noteView.file!.version!.contentId, size: new TextEncoder().encode(words).length, modifiedAt: "2026-11-14T09:00:00Z" }
      })
      // Any other object has no file.
      const solaris = yield* mcp.call(ObjectView)("create_object", { name: "Solaris" })
      assert.isNull(solaris.file)

      const read = (id: string) => mcp.raw("read_file", { id }).pipe(Effect.flatMap(Schema.decodeUnknownEffect(ReadFileResult)))
      const base64 = (bytes: Uint8Array) => Buffer.from(bytes).toString("base64")

      const text = yield* read(note.id)
      assert.notStrictEqual(text.isError, true)
      assert.match(text.content[0].text.operationId, /^[0-9a-f-]{36}$/)
      assert.deepStrictEqual(text.content[0].text, {
        operationId: text.content[0].text.operationId,
        id: note.id,
        name: "Дюна.md",
        path: "notes/Дюна.md",
        gone: false,
        mediaType: "text/markdown",
        version: noteView.file!.version!
      })
      assert.deepStrictEqual(text.content[1], { type: "text", text: words })

      assert.deepStrictEqual((yield* read(dot.id)).content[1], { type: "image", data: base64(picture), mimeType: "image/png" })
      // A picture too large for a model to take as one goes as a resource.
      const photo = new Uint8Array(pictureAtMost + 1)
      photo.set(picture)
      const large = yield* file("pictures/photo.png", photo)
      assert.deepInclude((yield* read(large.id)).content[1], { type: "resource" })

      const bookRead = yield* read(book.id)
      assert.deepStrictEqual(bookRead.content[1], {
        type: "resource",
        resource: {
          uri: `knowledge-os://content/${bookRead.content[0].text.version.contentId}`,
          mimeType: "application/pdf",
          blob: base64(pdf)
        }
      })
      assert.deepInclude((yield* read(broken.id)).content[1], { type: "resource" })

      // A file gone from the folder still has its bytes.
      yield* copy.run(Files.markGone({ id: note.id }))
      const gone = yield* read(note.id)
      assert.notEqual(gone.content[0].text.operationId, text.content[0].text.operationId)
      assert.isTrue(gone.content[0].text.gone)
      assert.deepStrictEqual(gone.content[1], { type: "text", text: words })

      const blob = `${blobs}/${noteView.file!.version!.contentId.slice(7)}`
      const unavailable = Effect.gen(function*() {
        const reason = yield* mcp.refused("read_file", { id: note.id })
        assert.include(reason, "no bytes")
        assert.match(reason, /Operation [0-9a-f-]{36}\.$/)
      })
      yield* fs.rename(blob, `${blob}.good`)
      yield* unavailable
      yield* fs.writeFile(blob, new Uint8Array(new TextEncoder().encode(words).length))
      yield* unavailable
      yield* fs.remove(blob)
      yield* fs.makeDirectory(blob)
      yield* unavailable
      yield* fs.remove(blob, { recursive: true })
      yield* fs.writeFile(blob, new Uint8Array(largest + 1))
      yield* unavailable
      yield* fs.remove(blob)
      yield* fs.symlink(`${blob}.good`, blob)
      yield* unavailable
      yield* fs.remove(blob)
      yield* fs.rename(`${blob}.good`, blob)
      yield* fs.rename(blobs, `${blobs}.original`)
      yield* fs.makeDirectory(`${blobs}/incoming`, { recursive: true })
      yield* fs.writeFileString(blob, words)
      yield* unavailable
      yield* fs.rename(blobs, `${blobs}.other`)
      yield* fs.rename(`${blobs}.original`, blobs)
      assert.deepStrictEqual((yield* read(note.id)).content[1], { type: "text", text: words })

      // A file in the trash gives no bytes until it is restored, and get_object still shows it, marked trashed (SPEC-094).
      yield* copy.run(ObjectOperations.trash({ id: book.id }))
      const inTrash = yield* mcp.refused("read_file", { id: book.id })
      assert.include(inTrash, "in the trash")
      assert.include(inTrash, "restore")
      assert.isTrue((yield* mcp.call(ObjectDetails)("get_object", { id: book.id })).object.trashed)
      assert.match(inTrash, /Operation [0-9a-f-]{36}\./)
      yield* copy.run(ObjectOperations.restore({ id: book.id }))
      assert.deepInclude((yield* read(book.id)).content[1], { type: "resource" })

      // What isn't a file, an unknown ID, a file too large to give and an unknown field.
      assert.include(yield* mcp.refused("read_file", { id: solaris.id }), "isn't a file")
      assert.include(yield* mcp.refused("read_file", { id: "no-such-id" }), "no-such-id")
      const huge = yield* copy.run(Files.record({
        placement: { folderId: folder.id, path: "video/long.mp4" },
        version: { contentId: noteView.file!.version!.contentId.replace(/.$/, "0"), size: largest + 1, modifiedAt: "2026-11-14T09:00:00Z" }
      }))
      assert.include(yield* mcp.refused("read_file", { id: huge.id }), "at most 10.0 MB")
      yield* mcp.invalid("read_file", { id: note.id, version: 1 })
      yield* mcp.invalid("read_file", {})
      // Only the server records files.
      assert.include(yield* mcp.refused("create_object", { name: "x.pdf", typeId: SystemTypeId.file }), "can't be the type of a new object")
    })), 60_000)

  it.live("says which other files have a file's bytes: counts in list_objects, and at most five files, those that are here first, in get_object", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const archive = yield* copy.run(Folders.record({ name: "Archive" }))
      const notes = yield* copy.run(Folders.record({ name: "Notes" }))
      const version = (digit: string, size = 12) => ({ contentId: `sha256:${digit.repeat(64)}`, size, modifiedAt: "2026-11-14T09:00:00Z" })
      const placed = (folderId: string, path: string, digit: string, size?: number) =>
        copy.run(Files.record({ placement: { folderId, path }, version: version(digit, size) }))
      // Three files, an upload among them; a file alone; two empty files.
      const uploaded = yield* copy.run(Files.record({ name: "contract.pdf", version: version("a") }))
      const archived = yield* placed(archive.id, "copy.pdf", "a")
      const noted = yield* placed(notes.id, "copy.pdf", "a")
      const alone = yield* placed(notes.id, "alone.md", "b")
      const empty = yield* placed(notes.id, "empty 1.md", "e", 0)
      yield* placed(notes.id, "empty 2.md", "e", 0)
      // Six files, whose five oldest are gone from their folder.
      const six = [yield* placed(archive.id, "1.md", "c")]
      for (const path of ["2.md", "3.md", "4.md", "5.md", "6.md"]) six.push(yield* placed(archive.id, path, "c"))
      for (const file of six.slice(0, 5)) yield* copy.run(Files.markGone({ id: file.id }))
      // And three hundred.
      const many = [yield* placed(notes.id, "many/0.md", "d")]
      for (let i = 1; i < 300; i++) many.push(yield* placed(notes.id, `many/${i}.md`, "d"))

      const mcp = yield* connect(copy.context)
      const read = (id: string) => mcp.call(ObjectDetails)("get_object", { id }).pipe(Effect.map((details) => details.object.file?.sameContent))
      const files = (state: string, ...ids: ReadonlyArray<string>) => [...ids].sort().map((id) => ({ id, state }))
      const listed = Effect.map(mcp.call(Objects)("list_objects", { typeId: SystemTypeId.file }), ({ objects }) =>
        new Map(objects.map((object) => [object.id, object.file?.sameContent])))

      assert.deepStrictEqual(yield* read(uploaded.id), { here: 2, gone: 0, inTrash: 0, files: files("here", archived.id, noted.id) })
      assert.deepStrictEqual(yield* read(noted.id), { here: 2, gone: 0, inTrash: 0, files: files("here", archived.id, uploaded.id) })
      assert.isUndefined(yield* read(alone.id))
      assert.isUndefined(yield* read(empty.id))
      // The one that is here comes first, though every gone one is older, and a gone one sees it too.
      assert.deepStrictEqual(yield* read(six[0]!.id), {
        here: 1, gone: 4, inTrash: 0, files: [...files("here", six[5]!.id), ...files("gone", ...six.slice(1, 5).map((file) => file.id))]
      })
      const one = yield* read(many[150]!.id)
      assert.deepInclude(one, { here: 299, gone: 0, inTrash: 0 })
      assert.deepStrictEqual(one?.files, files("here", ...many.filter((file) => file !== many[150]).map((file) => file.id)).slice(0, 5))

      const all = yield* listed
      assert.deepStrictEqual(all.get(uploaded.id), { here: 2, gone: 0, inTrash: 0 })
      assert.deepStrictEqual(all.get(six[5]!.id), { here: 0, gone: 5, inTrash: 0 })
      assert.deepStrictEqual(all.get(many[0]!.id), { here: 299, gone: 0, inTrash: 0 })
      assert.isUndefined(all.get(alone.id))
      assert.isUndefined(all.get(empty.id))

      // Changed, the file and the others stop naming each other; in the trash, a file is still counted, and says who is left.
      yield* copy.run(Files.newVersion({ id: archived.id, version: version("f") }))
      assert.isUndefined(yield* read(archived.id))
      assert.deepStrictEqual(yield* read(uploaded.id), { here: 1, gone: 0, inTrash: 0, files: files("here", noted.id) })
      yield* mcp.call(ObjectView)("trash", { id: noted.id })
      assert.deepStrictEqual(yield* read(uploaded.id), { here: 0, gone: 0, inTrash: 1, files: files("inTrash", noted.id) })
      assert.deepStrictEqual(yield* read(noted.id), { here: 1, gone: 0, inTrash: 0, files: files("here", uploaded.id) })
    })), 120_000)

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

// SPEC-100: a Lake read or commit that SQLite fails is a server fault. The client gets the
// framework's generic text, as before, and the server's stderr one LAKE_STORE_ERROR line with the
// tool, the operation and SQLite's message, and never the SQL, its bound values or any name.
describe("MCP endpoint on a failing store", () => {
  const generic = "Tool execution failed due to an internal server error."
  const secretSql = "SELECT secret_column FROM objects WHERE id IN (SELECT value FROM json_each($ids))"
  const secretName = "Invented Secret Person"
  const sqliteError = (code: number, message: string) =>
    new SqliteError({ query: { sql: secretSql, bindValues: { ids: JSON.stringify([secretName]) } }, code, cause: new Error(message) })

  // The context with one service replaced, found by its key: the Lake service is internal to its package.
  const replacing = <S>(context: Context.Context<Lake | LakeStore.LakeStore>, key: string, change: (service: S) => S) =>
    Context.makeUnsafe(new Map([...context.mapUnsafe].map(([k, service]) => [k, k === key ? change(service as S) : service]))) as
      Context.Context<Lake | LakeStore.LakeStore>

  // The LAKE_STORE_ERROR lines `effect` writes to stderr.
  const storeErrorLines = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
    Effect.gen(function*() {
      const written: Array<string> = []
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        written.push(String(chunk))
        return true
      })
      const result = yield* effect.pipe(Effect.ensuring(Effect.sync(() => spy.mockRestore())))
      const lines = written.join("").split("\n").filter((line) => line.includes("LAKE_STORE_ERROR"))
      return { result, lines, all: written.join("") }
    })

  it.live("logs a read that SQLite failed and answers with the generic text", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const healthy = yield* connect(copy.context)
      const dune = yield* healthy.call(ObjectView)("create_object", { name: "Dune" })
      const failing = replacing<LakeStore.LakeStore["Service"]>(copy.context, LakeStore.LakeStore.key, (store) => ({
        ...store,
        run: () => {
          throw sqliteError(7, "out of memory")
        }
      }))
      const mcp = yield* connect(failing)
      const { all, lines, result } = yield* storeErrorLines(mcp.refused("get_object", { id: dune.id }))
      assert.strictEqual(result, generic)
      assert.lengthOf(lines, 1)
      const line = JSON.parse(lines[0]!)
      assert.deepInclude(line, {
        function: "lake",
        block: "LAKE_STORE_ERROR",
        importance: 10,
        via: "mcp",
        tool: "get_object",
        operation: "Reads.valuesOf",
        error_class: "SqliteError",
        sqlite_code: "7",
        sqlite_message: "out of memory"
      })
      assert.isNumber(line.rss_mib)
      for (const secret of ["secret_column", "json_each", secretName, dune.id, "Dune"]) assert.notInclude(lines[0]!, secret)
      // Nothing about it on stderr beyond that line.
      assert.notInclude(all, secretName)

      // A refusal is no store error.
      const refusedLines = yield* storeErrorLines(healthy.refused("rename", { id: "no-such-object", name: "Dune" }))
      assert.lengthOf(refusedLines.lines, 0)
    })), 60_000)

  it.live("logs a commit whose materializer SQLite failed, from why the store stopped", () =>
    live(Effect.gen(function*() {
      const { copy } = yield* server
      const healthy = yield* connect(copy.context)
      const dune = yield* healthy.call(ObjectView)("create_object", { name: "Dune" })
      const { property } = yield* healthy.call(CreatedProperty)("create_property", { id: dune.id, name: "Author", valueKind: "objects" })
      const author = yield* healthy.call(ObjectView)("create_object", { name: secretName })
      // As LiveStore stops a store whose materializer failed: the commit returns, the head stays,
      // and the store stops with the SQLite error inside.
      const stopped = new UnknownError({
        cause: new MaterializeError({ cause: sqliteError(19, `UNIQUE constraint failed: objects.id ${secretName}`) })
      })
      const withStore = replacing<LakeStore.LakeStore["Service"]>(copy.context, LakeStore.LakeStore.key, (store) => ({
        ...store,
        stopped: Effect.succeed(stopped as never)
      }))
      const failing = replacing<Lake["Service"]>(withStore, "knowledge-os/lake/Lake", (lake) => ({
        ...lake,
        commit: () => Effect.die({ _tag: "CommitNotApplied", message: "The commit did not advance the local head." })
      }))
      const mcp = yield* connect(failing)
      const { lines, result } = yield* storeErrorLines(
        mcp.refused("add_value", { id: dune.id, propertyId: property.propertyId, value: { objectId: author.id } })
      )
      assert.strictEqual(result, generic)
      assert.lengthOf(lines, 1)
      assert.deepInclude(JSON.parse(lines[0]!), {
        tool: "add_value",
        operation: "Values.add",
        error_class: "UnknownError",
        sqlite_code: "19",
        // SQLite's own message names a column and a value here, so the line has the standard one.
        sqlite_message: "constraint failed"
      })
      for (const secret of ["objects.id", secretName, "secret_column"]) assert.notInclude(lines[0]!, secret)
    })), 60_000)

  // SQLite on the server's real store failing to prepare its writes with SQLITE_NOMEM, as a full
  // heap makes it: in this session's database, where the session's materializers write, or in the
  // leader's (its state and event log), which share this process's wa-sqlite module. Reads still
  // work, so the failure is a commit's.
  const failingWrites = (context: Context.Context<Lake | LakeStore.LakeStore>, where: "session" | "leader") => {
    type Module = {
      _sqlite3_prepare_v3: (...args: Array<number>) => number
      readonly HEAPU8: Uint8Array
    }
    const store = context.mapUnsafe.get("knowledge-os/lake/Store") as {
      readonly [StoreInternalsSymbol]: { readonly sqliteDbWrapper: unknown }
    }
    const db = (store[StoreInternalsSymbol].sqliteDbWrapper as {
      readonly db: { readonly metadata: { readonly dbPointer: number; readonly vfs: { readonly _module: Module } } }
    }).db
    const module = db.metadata.vfs._module
    const prepare = module._sqlite3_prepare_v3
    let failing = false
    module._sqlite3_prepare_v3 = (...args: Array<number>) => {
      const [pointer, sql] = args as [number, number]
      const start = new TextDecoder().decode(module.HEAPU8.subarray(sql, sql + 8)).trimStart().toUpperCase()
      const write = module.HEAPU8[sql] !== 0 && !start.startsWith("SELECT") && !start.startsWith("WITH") && !start.startsWith("PRAGMA")
      if (failing && write && (pointer === db.metadata.dbPointer) === (where === "session")) return 7
      return prepare(...args)
    }
    return {
      start: Effect.sync(() => { failing = true }),
      restore: Effect.sync(() => { module._sqlite3_prepare_v3 = prepare })
    }
  }

  for (const where of ["session", "leader"] as const) {
    it.live(`logs a commit that SQLite failed in the ${where}'s materializer on the real store, and answers at once`, () =>
      live(Effect.gen(function*() {
        // LiveStore 0.5 never finishes closing a store whose leader failed: its drain gives up
        // after 30 s and the close still waits. So the server's copy is closed in the background.
        const serverScope = yield* Scope.make()
        yield* Effect.addFinalizer(() => Effect.forkDetach(Scope.close(serverScope, Exit.void)))
        const { copy } = yield* Scope.provide(server, serverScope)
        const mcp = yield* connect(copy.context)
        const dune = yield* mcp.call(ObjectView)("create_object", { name: "Dune" })
        const sqlite = failingWrites(copy.context, where)
        yield* Effect.addFinalizer(() => sqlite.restore)
        yield* sqlite.start
        const started = yield* Clock.currentTimeMillis
        const { lines, result } = yield* storeErrorLines(mcp.refused("rename", { id: dune.id, name: secretName }))
        const took = (yield* Clock.currentTimeMillis) - started
        yield* sqlite.restore
        assert.strictEqual(result, generic)
        // Within the five seconds the server waits for the store's reason, not the commit's ten.
        assert.isBelow(took, 5_000)
        assert.lengthOf(lines, 1)
        const line = JSON.parse(lines[0]!)
        assert.deepInclude(line, {
          block: "LAKE_STORE_ERROR",
          via: "mcp",
          tool: "rename",
          operation: "Objects.rename",
          sqlite_code: "7",
          sqlite_message: "out of memory"
        })
        for (const secret of [secretName, dune.id, "Dune"]) assert.notInclude(lines[0]!, secret)
      })), 60_000)
  }
})
