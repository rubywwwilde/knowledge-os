// The MCP endpoint, spoken to the way an MCP client such as Claude Code does:
// JSON-RPC over HTTP POST with a session header.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, FileSystem, Layer, Path, Schema } from "effect"
import { HttpRouter } from "effect/http"
import { McpRoutes } from "./Mcp.ts"
import { changeLog, lakeAt } from "./testing.ts"

const JsonRpcResponse = Schema.Struct({
  result: Schema.optional(Schema.Unknown),
  error: Schema.optional(Schema.Unknown)
})
const ToolResult = Schema.Struct({
  isError: Schema.optional(Schema.Boolean),
  content: Schema.Array(Schema.Struct({ type: Schema.String, text: Schema.optional(Schema.String) })),
  structuredContent: Schema.optional(Schema.Unknown)
})
const ToolList = Schema.Struct({
  tools: Schema.Array(Schema.Struct({ name: Schema.String }))
})

// Starts the MCP endpoint on the database in `file` and returns a client function.
const connect = Effect.fnUntraced(function*(file: string) {
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(McpRoutes.pipe(Layer.provide(lakeAt(file))), { disableLogger: true })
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
    params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test-agent", version: "1" } }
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
  return { post, callTool, listTools }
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
        assert.deepStrictEqual(tools.tools.map((tool) => tool.name).sort(), ["create_type", "get_schema", "rename_type"])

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
