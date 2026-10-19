// The MCP endpoint, spoken to the way an MCP client such as Claude Code does:
// JSON-RPC over HTTP POST with a session header.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { GetSchema, operations } from "@knowledge-os/domain/Operations"
import { AttachmentResult, PropertyResult, ReorderResult, SelectOption } from "@knowledge-os/domain/Property"
import { Type } from "@knowledge-os/domain/Type"
import { Effect, FileSystem, Layer, Path, Schema } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { ApiRoutes } from "./Http.ts"
import { McpRoutes } from "./Mcp.ts"
import { changeLog, lakeAt } from "./testing.ts"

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
    inputSchema: Schema.Struct({
      type: Schema.Literals(["object"]),
      additionalProperties: Schema.Boolean
    }),
    outputSchema: Schema.Unknown,
    annotations: Schema.Struct({
      readOnlyHint: Schema.Boolean,
      destructiveHint: Schema.Boolean,
      idempotentHint: Schema.Boolean,
      openWorldHint: Schema.Boolean
    })
  }))
})

// Starts the MCP endpoint on the database in `file` and returns a client function.
const connect = Effect.fnUntraced(function*(file: string, clientName = "test-agent") {
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        Layer.mergeAll(McpRoutes, ApiRoutes).pipe(Layer.provide([lakeAt(file), HttpServer.layerServices])),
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
  yield* post({ method: "notifications/initialized" })

  const callTool = Effect.fnUntraced(function*(name: string, args: object) {
    const response = yield* request("tools/call", { name, arguments: args })
    return yield* Schema.decodeUnknownEffect(ToolResult)(response.result)
  })
  const listTools = request("tools/list", {}).pipe(
    Effect.flatMap((response) => Schema.decodeUnknownEffect(ToolList)(response.result))
  )
  const sendHttp = (name: string, body: object) =>
    Effect.promise(() =>
      handler(new Request(`http://127.0.0.1/api/${name}`, {
        method: "POST",
        headers: { host: "127.0.0.1:8100", "content-type": "application/json" },
        body: JSON.stringify(body)
      }))
    )
  return { post, request, callTool, listTools, sendHttp }
})

const withTempDatabase = <A, E, R>(test: (file: string) => Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const path = yield* Path.Path
    return yield* test(path.join(yield* fs.makeTempDirectoryScoped(), "knowledge-os.sqlite"))
  }).pipe(Effect.scoped, Effect.provide(NodeServices.layer))

describe("MCP endpoint", () => {
  it.effect("creates types, refuses a taken name, and logs mcp rows with the client name", () =>
    withTempDatabase((file) =>
      Effect.gen(function*() {
        const mcp = yield* connect(file)

        const tools = yield* mcp.listTools
        assert.deepStrictEqual(tools.tools.map((tool) => tool.name).sort(), operations.map((operation) => operation.name).sort())
        for (const tool of tools.tools) {
          const operation = operations.find((operation) => operation.name === tool.name)
          if (operation === undefined) return yield* Effect.die(`Unexpected MCP tool ${tool.name}`)
          const output = Schema.toJsonSchemaDocument(operation.success)
          const expectedOutput = Object.keys(output.definitions).length === 0
            ? output.schema
            : { ...output.schema, $defs: output.definitions }
          assert.deepStrictEqual(tool.outputSchema, expectedOutput, `${tool.name} output schema`)
          assert.isFalse(tool.inputSchema.additionalProperties, tool.name)
          assert.isFalse(tool.annotations.openWorldHint, tool.name)
          assert.strictEqual(tool.annotations.readOnlyHint, tool.name === "get_schema", tool.name)
          assert.strictEqual(tool.annotations.idempotentHint, !["create_type", "create_property", "add_option"].includes(tool.name), tool.name)
          assert.strictEqual(tool.annotations.destructiveHint, ![
            "get_schema", "create_type", "create_property", "add_option", "attach_property"
          ].includes(tool.name), tool.name)
        }

        const created = yield* mcp.callTool("create_type", { name: "resources" })
        assert.notStrictEqual(created.isError, true)
        const resources = yield* Schema.decodeUnknownEffect(Schema.Struct({ id: Schema.String }))(
          created.structuredContent
        )
        const books = yield* mcp.callTool("create_type", { name: "books", parentId: resources.id })
        assert.notStrictEqual(books.isError, true)

        // The agent sees what exists, so it can correct itself.
        const taken = yield* mcp.callTool("create_type", { name: "Books" })
        assert.strictEqual(taken.isError, true)
        assert.include(taken.content[0]?.text ?? "", "#books")

        const unknown = yield* mcp.callTool("rename_type", { id: "no-such-id", name: "x" })
        assert.strictEqual(unknown.isError, true)
        assert.include(unknown.content[0]?.text ?? "", "#resources")

        const rows = yield* changeLog.pipe(Effect.provide(lakeAt(file)))
        assert.deepStrictEqual(rows.map((row) => [row.operation, row.channel, row.clientName]), [
          ["create_type", "mcp", "test-agent"],
          ["create_type", "mcp", "test-agent"]
        ])
      })
    ))

  it.effect("runs the property workflow with stable IDs, warnings, provenance, ordering and no-op logging", () =>
    withTempDatabase((file) =>
      Effect.gen(function*() {
        const mcp = yield* connect(file)
        const type = Effect.fnUntraced(function*(name: string, parentId?: string) {
          const result = yield* mcp.callTool("create_type", { name, ...(parentId === undefined ? {} : { parentId }) })
          assert.notStrictEqual(result.isError, true)
          return yield* Schema.decodeUnknownEffect(Type)(result.structuredContent)
        })
        const property = Effect.fnUntraced(function*(args: object) {
          const result = yield* mcp.callTool("create_property", args)
          assert.notStrictEqual(result.isError, true)
          return yield* Schema.decodeUnknownEffect(PropertyResult)(result.structuredContent)
        })
        const resources = yield* type("resources")
        const books = yield* type("books", resources.id)
        const genresType = yield* type("genres")
        const { property: published } = yield* property({ name: "Published", valueKind: "date", cardinality: "one" })
        const { property: status } = yield* property({ name: "Status", valueKind: "select", cardinality: "one" })
        const { property: genres } = yield* property({
          name: "Genres", valueKind: "reference", cardinality: "many", targetTypeId: genresType.id
        })

        const options: Array<SelectOption> = []
        for (const name of ["To read", "Reading", "Done"]) {
          const added = yield* mcp.callTool("add_option", { propertyId: status.id, name })
          assert.notStrictEqual(added.isError, true)
          options.push(yield* Schema.decodeUnknownEffect(SelectOption)(added.structuredContent))
        }
        const reading = options.find((option) => option.name === "Reading")
        assert.isDefined(reading)
        if (reading === undefined) return
        const renamedOption = yield* mcp.callTool("rename_option", { id: reading.id, name: "In progress" })
        const option = yield* Schema.decodeUnknownEffect(SelectOption)(renamedOption.structuredContent)
        assert.deepStrictEqual(option, { ...reading, name: "In progress" })

        const renamed = yield* mcp.callTool("rename_property", { id: status.id, name: "Reading status" })
        assert.strictEqual((yield* Schema.decodeUnknownEffect(PropertyResult)(renamed.structuredContent)).property.id, status.id)
        const many = yield* mcp.callTool("set_property_cardinality", { id: status.id, cardinality: "many" })
        assert.strictEqual((yield* Schema.decodeUnknownEffect(PropertyResult)(many.structuredContent)).property.cardinality, "many")
        yield* mcp.callTool("set_property_cardinality", { id: status.id, cardinality: "many" })
        yield* mcp.callTool("set_reference_target_type", { id: genres.id, targetTypeId: resources.id })
        const cleared = yield* mcp.callTool("set_reference_target_type", { id: genres.id, targetTypeId: null })
        assert.isNull((yield* Schema.decodeUnknownEffect(PropertyResult)(cleared.structuredContent)).property.targetTypeId)

        yield* mcp.callTool("attach_property", { typeId: resources.id, propertyId: published.id })
        for (const propertyId of [published.id, status.id, genres.id]) {
          yield* mcp.callTool("attach_property", { typeId: books.id, propertyId })
        }
        const repeated = yield* mcp.callTool("attach_property", { typeId: books.id, propertyId: published.id })
        assert.isFalse((yield* Schema.decodeUnknownEffect(AttachmentResult)(repeated.structuredContent)).changed)
        const reordered = yield* mcp.callTool("reorder_type_properties", {
          typeId: books.id, propertyIds: [genres.id, status.id, published.id]
        })
        assert.isTrue((yield* Schema.decodeUnknownEffect(ReorderResult)(reordered.structuredContent)).changed)
        const detached = yield* mcp.callTool("detach_property", { typeId: books.id, propertyId: published.id })
        assert.deepStrictEqual(yield* Schema.decodeUnknownEffect(AttachmentResult)(detached.structuredContent), {
          typeId: books.id, propertyId: published.id, direct: false, changed: true, sources: [resources.id]
        })
        yield* mcp.callTool("detach_property", { typeId: books.id, propertyId: published.id })

        const duplicate = yield* property({ name: "READING STATUS", valueKind: "text", cardinality: "one" })
        assert.notStrictEqual(duplicate.property.id, status.id)
        assert.deepStrictEqual(duplicate.warnings[0]?.duplicates, [status.id])
        const read = yield* mcp.callTool("get_schema", {})
        const schema = yield* Schema.decodeUnknownEffect(GetSchema.success)(read.structuredContent)
        assert.deepStrictEqual(schema.effectiveProperties.filter((field) => field.typeId === books.id).map((field) => field.propertyId), [
          published.id, genres.id, status.id
        ])
        assert.deepStrictEqual(schema.options.map((entry) => entry.name), ["To read", "In progress", "Done"])
        const rows = yield* changeLog.pipe(Effect.provide(lakeAt(file)))
        assert.strictEqual(rows.length, 21)
        assert.isTrue(rows.every((row) => row.channel === "mcp" && row.clientName === "test-agent"))
      })
    ))

  it.effect("rejects malformed inputs and invalid operations without growing or changing the schema", () =>
    withTempDatabase((file) =>
      Effect.gen(function*() {
        const mcp = yield* connect(file)
        const created = yield* mcp.callTool("create_property", { name: "Status", valueKind: "select", cardinality: "one" })
        const { property } = yield* Schema.decodeUnknownEffect(PropertyResult)(created.structuredContent)
        yield* mcp.callTool("add_option", { propertyId: property.id, name: "Reading" })
        for (const [name, args] of [
          ["add_option", { propertyId: "Status", name: "Done" }],
          ["add_option", { propertyId: property.id, name: "READING" }],
          ["set_reference_target_type", { id: property.id, targetTypeId: null }],
          ["rename_property", { id: "missing", name: "x" }]
        ] as const) {
          const result = yield* mcp.callTool(name, args)
          assert.strictEqual(result.isError, true)
          assert.isUndefined(result.structuredContent)
          assert.isNotEmpty(result.content[0]?.text)
        }
        for (const args of [
          { id: property.id, name: "New", valueKind: "date" },
          { id: property.id, name: "  " }
        ]) {
          const response = yield* mcp.request("tools/call", { name: "rename_property", arguments: args })
          const error = yield* Schema.decodeUnknownEffect(Schema.Struct({ code: Schema.Int, message: Schema.String }))(response.error)
          assert.strictEqual(error.code, -32602)
          assert.isUndefined(response.result)
        }
        const badKind = yield* mcp.request("tools/call", {
          name: "create_property", arguments: { name: "Nope", valueKind: "markdown", cardinality: "one" }
        })
        assert.isDefined(badKind.error)
        const unknownReadArgument = yield* mcp.request("tools/call", {
          name: "get_schema", arguments: { unexpected: true }
        })
        const readError = yield* Schema.decodeUnknownEffect(Schema.Struct({ code: Schema.Int }))(unknownReadArgument.error)
        assert.strictEqual(readError.code, -32602)
        const read = yield* mcp.callTool("get_schema", {})
        const schema = yield* Schema.decodeUnknownEffect(GetSchema.success)(read.structuredContent)
        assert.deepStrictEqual(schema.properties, [property])
        assert.strictEqual(schema.options.length, 1)
        assert.strictEqual((yield* changeLog.pipe(Effect.provide(lakeAt(file)))).length, 2)
      })
    ))

  it.effect("uses the same IDs across HTTP and MCP and records the actual caller for each write", () =>
    withTempDatabase((file) =>
      Effect.gen(function*() {
        const mcp = yield* connect(file, "schema-agent")
        const created = yield* mcp.callTool("create_property", { name: "Published", valueKind: "date", cardinality: "one" })
        const { property } = yield* Schema.decodeUnknownEffect(PropertyResult)(created.structuredContent)
        const renamed = yield* mcp.sendHttp("rename_property", { id: property.id, name: "Publication date" })
        assert.strictEqual(renamed.status, 200)
        const fromHttp = yield* Schema.decodeUnknownEffect(PropertyResult)(yield* Effect.promise(() => renamed.json()))
        assert.strictEqual(fromHttp.property.id, property.id)
        const unknownField = yield* mcp.sendHttp("rename_property", { id: property.id, name: "Ignored", valueKind: "text" })
        assert.strictEqual(unknownField.status, 400)
        const read = yield* mcp.callTool("get_schema", {})
        assert.strictEqual((yield* Schema.decodeUnknownEffect(GetSchema.success)(read.structuredContent)).properties[0]?.name, "Publication date")
        assert.deepStrictEqual((yield* changeLog.pipe(Effect.provide(lakeAt(file)))).map((row) => [row.operation, row.channel, row.clientName]), [
          ["create_property", "mcp", "schema-agent"],
          ["rename_property", "ui", null]
        ])
      })
    ))

  it.effect("rejects requests from a browser page", () =>
    withTempDatabase((file) =>
      Effect.gen(function*() {
        const mcp = yield* connect(file)
        const response = yield* mcp.post(
          { id: 99, method: "tools/list", params: {} },
          { origin: "http://localhost:5173" }
        )
        assert.strictEqual(response.status, 403)
      })
    ))

  // A page whose domain points at 127.0.0.1 (DNS rebinding); see LocalOnly.ts.
  it.effect("rejects requests addressed to another domain", () =>
    withTempDatabase((file) =>
      Effect.gen(function*() {
        const mcp = yield* connect(file)
        const response = yield* mcp.post(
          { id: 99, method: "tools/list", params: {} },
          { host: "evil.example:8100" }
        )
        assert.strictEqual(response.status, 403)
      })
    ))
})
