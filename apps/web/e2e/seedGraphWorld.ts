// Seeds an invented world (src/graphView/inventedWorld.ts) into a Lake over MCP, as an agent would
// (SPEC-098). Run as `node e2e/seedGraphWorld.ts --mcp <url> --nodes <n> --seed <s>`, or imported by
// the graph view's e2e and speed checks. At most 16 calls run at a time. It refuses, with exit code 2
// and before any write, a URL that is not plain http to this machine, and a Lake that holds any
// individual object or any type people made.
import { inventedWorld, type World, type WorldOp } from "../src/graphView/inventedWorld.ts"

const CONCURRENCY = 16
const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"])

// A refusal is an Error that says so, so the command can tell it from a failure.
export const refuse = (message: string) => Object.assign(new Error(message), { refused: true as const })
export const isRefused = (error: unknown): error is Error & { refused: true } => error instanceof Error && "refused" in error

export const checkUrl = (value: string): URL => {
  let url: URL
  try {
    url = new URL(value)
  } catch {
    throw refuse("The MCP address is not a URL")
  }
  if (url.protocol !== "http:") throw refuse("The MCP address must be plain http")
  if (!LOOPBACK.has(url.hostname)) throw refuse("The MCP address must be this machine: 127.0.0.1, localhost or [::1]")
  return url
}

export const mcpClient = (url: string) => {
  let session: Promise<string> | undefined
  let id = 0
  const post = async (body: unknown, sessionId?: string) => {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        accept: "application/json, text/event-stream",
        "mcp-protocol-version": "2025-06-18",
        ...(sessionId === undefined ? {} : { "mcp-session-id": sessionId })
      },
      body: JSON.stringify(body)
    })
    return { response, json: response.status === 202 ? undefined : await response.json() }
  }
  const start = async () => {
    const { response } = await post({
      jsonrpc: "2.0",
      id: ++id,
      method: "initialize",
      params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "graph-seed", version: "1" } }
    })
    const sessionId = response.headers.get("mcp-session-id")
    if (sessionId === null) throw new Error("The MCP server gave no session")
    await post({ jsonrpc: "2.0", method: "notifications/initialized" }, sessionId)
    return sessionId
  }
  return async (tool: string, args: Record<string, unknown> = {}): Promise<any> => {
    session ??= start()
    const { json } = await post({ jsonrpc: "2.0", id: ++id, method: "tools/call", params: { name: tool, arguments: args } }, await session)
    if (json.error !== undefined) throw new Error(`MCP ${tool}: ${JSON.stringify(json.error)}`)
    const result = json.result as { isError?: boolean; structuredContent?: unknown; content: Array<{ text: string }> }
    if (result.isError === true) throw new Error(`MCP ${tool} refused: ${result.content.map((part) => part.text).join("")}`)
    return result.structuredContent ?? JSON.parse(result.content[0]?.text ?? "null")
  }
}

export type Call = ReturnType<typeof mcpClient>

// Refuses a Lake that is not empty of people's work: any individual or any type people made.
export const checkEmpty = async (call: Call) => {
  const individuals = await call("list_objects", {})
  if ((individuals.objects as Array<unknown>).length > 0) throw refuse("The Lake already holds objects")
  const types = await call("list_types", {})
  if ((types.types as Array<{ id: string }>).some((type) => !type.id.startsWith("system:"))) {
    throw refuse("The Lake already holds types people made")
  }
}

const parallel = async <A>(items: ReadonlyArray<A>, run: (item: A) => Promise<void>) => {
  let next = 0
  const worker = async () => {
    while (next < items.length) {
      const item = items[next++]!
      await run(item)
    }
  }
  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, items.length) }, worker))
}

export interface Seeded {
  readonly ids: ReadonlyMap<string, string>
  readonly calls: number
  readonly ms: number
}

export const writeWorldOverMcp = async (call: Call, world: World, progress?: (done: number, total: number) => void): Promise<Seeded> => {
  const ids = new Map<string, string>()
  const started = Date.now()
  let calls = 0
  const total = world.stages.reduce((sum, stage) => sum + stage.length, 0)
  const id = (key: string) => {
    const found = ids.get(key)
    if (found === undefined) throw new Error(`The world has no ${key} yet`)
    return found
  }
  const apply = async (op: WorldOp) => {
    calls++
    if (op.op === "type") {
      const made = await call("create_type", { name: op.name, ...(op.parent === null ? {} : { supertypeId: id(op.parent) }) })
      ids.set(op.key, made.id)
    } else if (op.op === "property") {
      const made = await call("create_property", {
        id: id(op.holder),
        name: op.name,
        valueKind: op.kind,
        ...(op.kind === "objects" && op.expected !== null ? { expectedTypeId: id(op.expected) } : {})
      })
      ids.set(op.key, made.property.propertyId ?? made.property.id)
      ids.set(`${op.key}~`, made.partnerPropertyId)
    } else if (op.op === "object") {
      const made = await call("create_object", { name: op.name, typeId: id(op.type) })
      ids.set(op.key, made.id)
    } else {
      const value = op.value
      await call("add_value", {
        id: id(op.holder),
        propertyId: id(op.property),
        value: "ref" in value
          ? { objectId: id(value.ref) }
          : "date" in value
          ? { date: value.date }
          : "number" in value
          ? { number: value.number }
          : { text: value.text, formatId: "system:plaintext" }
      })
    }
  }
  let done = 0
  for (const stage of world.stages) {
    await parallel(stage, async (op) => {
      await apply(op)
      done++
      if (progress !== undefined && done % 500 === 0) progress(done, total)
    })
  }
  return { ids, calls, ms: Date.now() - started }
}

export const seedGraphWorld = async (mcp: string, nodes: number, seed: number): Promise<{ world: World; seeded: Seeded }> => {
  checkUrl(mcp)
  const call = mcpClient(mcp)
  await checkEmpty(call)
  const world = inventedWorld({ nodes, seed })
  return { world, seeded: await writeWorldOverMcp(call, world) }
}

if (import.meta.main) {
  const args = process.argv.slice(2)
  const option = (name: string) => {
    const at = args.indexOf(name)
    return at < 0 ? undefined : args[at + 1]
  }
  const mcp = option("--mcp")
  const nodes = Number(option("--nodes") ?? "60")
  const seed = Number(option("--seed") ?? "1")
  if (mcp === undefined || !Number.isInteger(nodes) || nodes < 30 || !Number.isInteger(seed)) {
    console.error("usage: node e2e/seedGraphWorld.ts --mcp <url> --nodes <n >= 30> --seed <s>")
    process.exit(2)
  }
  try {
    const { seeded } = await seedGraphWorld(mcp, nodes, seed)
    console.log(JSON.stringify({ nodes, seed, calls: seeded.calls, ms: seeded.ms }))
  } catch (error) {
    if (isRefused(error)) {
      console.error(`refused: ${error.message}`)
      process.exit(2)
    }
    throw error
  }
}

