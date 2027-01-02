// Access keys (SPEC-362, Access.ts) on a whole server: the real app with two workspaces, `default` and `team`, over HTTP, MCP and the sync
// WebSocket. The pipeline and the search are disabled: no child, no model. The routes are taken from the routers as the app adds them, so one
// that is added later is asked here too.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { workspaceStoreId } from "@knowledge-os/lake/LakeStore"
import { Objects } from "@knowledge-os/lake/operations"
import { lakeOn } from "@knowledge-os/lake/testing"
import { makeAdapter } from "@livestore/adapter-node"
import { makeWsSync } from "@livestore/sync-cf/client"
import { ConfigProvider, Context, Effect, Exit, Layer, Logger, References, Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { createHash } from "node:crypto"
import { EventEmitter } from "node:events"
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs"
import { createServer, request as httpRequest } from "node:http"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { openRun } from "./Access.ts"
import { attachShutdown, connections } from "./Shutdown.ts"
import { updaterState } from "./testing.ts"
import * as Workspaces from "./Workspaces.ts"

vi.setConfig({ testTimeout: 60_000 })

// ---- The server ----------------------------------------------------------------------------------------------------------

// Every route the app adds to a router, as its code names it.
const routes = new Map<string, { readonly method: string; readonly path: string }>()
const recording = (router: HttpRouter.HttpRouter, prefix = ""): HttpRouter.HttpRouter => {
  const note = (method: string, path: string) => routes.set(`${method} ${prefix}${path}`, { method, path: prefix + path })
  return {
    ...router,
    add: (method, path, handler, options) => {
      note(method, path)
      return router.add(method, path, handler, options)
    },
    addAll: (all) => {
      for (const { method, path } of all) note(method, path)
      return router.addAll(all)
    },
    prefixed: (more) => recording(router.prefixed(more), prefix + more)
  }
}
const app = Workspaces.app.pipe(Layer.provide(Layer.effect(HttpRouter.HttpRouter, Effect.map(HttpRouter.HttpRouter, (router) => recording(router)))))

// What the server writes: its own lines, and the request log's.
const records: Array<Record<string, unknown>> = []
const requests = Logger.layer([Logger.make(({ fiber, message }) => {
  records.push({ message: String(message), ...fiber.getRef(References.CurrentLogAnnotations) })
})])
let root: string
let state: string
let port: number
let update: ReturnType<typeof updaterState>
let close: () => Promise<void> = async () => {}

const start = async (more: Record<string, string> = {}) => {
  const server = createServer()
  const detach = attachShutdown(server, { graceMs: 100, exit: () => {}, processLike: new EventEmitter() as never })
  const scope = await Effect.runPromise(Scope.make())
  const settings = ConfigProvider.layer(ConfigProvider.fromUnknown({
    DATA_DIR: join(root, "data"), WEB_DIR: join(root, "web"), KWIZ_UPDATER_STATE: state, PIPELINE_DISABLED: "true", SEARCH_DISABLED: "true", ...more
  }))
  const context = await Effect.runPromise(Layer.buildWithScope(
    Workspaces.serve(app, NodeHttpServer.layer(() => server, { host: "127.0.0.1", port: 0 })).pipe(Layer.provide(Layer.mergeAll(NodeServices.layer, settings, requests))), scope
  ))
  port = Number(new URL(HttpServer.formatAddress(Context.get(context, HttpServer.HttpServer).address)).port)
  close = async () => {
    server.closeAllConnections()
    await Effect.runPromise(Scope.close(scope, Exit.void))
    detach()
  }
}

beforeEach(async () => {
  records.length = 0
  vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line.startsWith("{")) records.push(JSON.parse(line) as Record<string, unknown>)
    return true
  })
  root = mkdtempSync(join(tmpdir(), "access-"))
  mkdirSync(join(root, "data", "workspaces", "team"), { recursive: true })
  writeFileSync(join(root, "data", "workspaces.json"), JSON.stringify({ version: 1, workspaces: [{ id: "team", name: "Team", created: "2026-12-14T00:00:00.000Z" }] }))
  mkdirSync(join(root, "web", "assets"), { recursive: true })
  writeFileSync(join(root, "web", "index.html"), "<!doctype html><title>Knowledge OS</title>")
  writeFileSync(join(root, "web", "assets", "app.js"), "console.log(1)")
  update = updaterState()
  // @effect-diagnostics-next-line processEnv:off
  state = process.env["KWIZ_UPDATER_STATE"]!
  const install = "a".repeat(32)
  writeFileSync(join(root, "data", "knowledge-os-store.json"), JSON.stringify({ format: 1, role: "data", install }))
  writeFileSync(join(state, "setup.json"), JSON.stringify({ format: 1, install }))
  await start()
})
afterEach(async () => {
  await close()
  update.remove()
  rmSync(root, { recursive: true, force: true })
  vi.restoreAllMocks()
})

// ---- Asking --------------------------------------------------------------------------------------------------------------

interface Asked {
  readonly status: number
  readonly headers: Record<string, string | Array<string> | undefined>
  readonly text: string
  readonly json: any
}
type Given = { readonly key?: string | undefined; readonly headers?: Record<string, string>; readonly body?: string }

// A request as sent: `fetch` would put the path right. An answer that goes on, an event stream, is read to its first piece.
const send = (method: string, path: string, { body, headers = {}, key }: Given = {}) =>
  new Promise<Asked>((resolve, reject) => {
    const outgoing = httpRequest({
      host: "127.0.0.1", port, method, path, headers: { ...(key === undefined ? {} : { authorization: `Bearer ${key}` }), ...headers }
    }, (response) => {
      let text = ""
      const done = () => {
        let json: unknown
        try { json = JSON.parse(text) } catch { json = undefined }
        resolve({ status: response.statusCode ?? 0, headers: response.headers, text, json })
      }
      if (String(response.headers["content-type"]).includes("text/event-stream")) {
        done()
        return outgoing.destroy()
      }
      response.setEncoding("utf8")
      response.on("data", (chunk: string) => { text += chunk })
      response.on("end", done)
    })
    outgoing.on("error", reject)
    outgoing.end(method === "POST" || method === "PUT" ? body : undefined)
  })
const post = (path: string, body: unknown, key?: string) =>
  send("POST", path, { key, headers: { "content-type": "application/json" }, body: JSON.stringify(body) })

const turnOn = async (): Promise<string> => {
  const answer = await post("/access/on", {})
  expect(answer.status).toBe(201)
  return answer.json.key
}
const keyFor = async (owner: string, workspace: string, name: string): Promise<{ id: string; key: string }> => {
  const answer = await post("/access/keys", { name, workspace }, owner)
  expect(answer.status).toBe(201)
  return answer.json
}
const keysFile = () => join(state, "access.json")
// What is in the state folder beside the installation's own record.
const written = () => readdirSync(state).filter((name) => name !== "setup.json")
const sha256 = (text: string) => createHash("sha256").update(text).digest("hex")
const page = { accept: "text/html,application/xhtml+xml" }
const contentId = `sha256:${"a".repeat(64)}`

// An MCP client that calls itself `test-agent`.
const mcpAt = async (path: string, key?: string) => {
  let session: string | undefined
  const rpc = async (message: object) => {
    const answer = await send("POST", path, {
      key, body: JSON.stringify({ jsonrpc: "2.0", ...message }),
      headers: {
        "content-type": "application/json", accept: "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18",
        ...(session === undefined ? {} : { "mcp-session-id": session })
      }
    })
    session ??= answer.headers["mcp-session-id"] as string | undefined
    return answer
  }
  await rpc({ id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test-agent", version: "1" } } })
  await rpc({ method: "notifications/initialized" })
  return (name: string, args: object) => rpc({ id: 2, method: "tools/call", params: { name, arguments: args } })
}

// ---- Who may have which address ---------------------------------------------------------------------------------------

// The addresses the dispatcher answers itself, as the code names them.
const source = (name: string) => readFileSync(new URL(name, import.meta.url), "utf8")
const ownAddresses = () => [
  ...[...source("./Access.ts").matchAll(/case "(\/access[^"]*)"/g)].map(([, path]) => ({ method: path === "/access" ? "GET" : "POST", path: path! })),
  ...[...source("./Workspaces.ts").matchAll(/url === "(\/[^"]+)"/g)].flatMap(([, path]) => [{ method: "GET", path: path! }, { method: "POST", path: path! }])
]
// Every address of the code, the built page's own `/*` aside, with an example in the place of each part.
const everyRoute = () =>
  [...routes.values(), ...ownAddresses()].filter(({ path }) => path !== "/*")
    .flatMap(({ method, path }) => (method === "*" ? ["GET", "POST", "DELETE"] : [method]).map((each) => ({ method: each, path: path.replaceAll(/:\w+/g, contentId) })))

// What of an answer doesn't change from one request to the next.
const lasting = ({ headers, status, text }: Asked) => ({
  status,
  text: text.replaceAll(/[0-9a-f]{8}-[0-9a-f-]{27}/g, "<id>").replaceAll(/\d{4}-\d\d-\d\dT[\d:.]+Z/g, "<moment>").replaceAll(/":\d+/g, "\":<n>"),
  ...Object.fromEntries(["content-type", "cache-control", "www-authenticate", "x-frame-options", "x-kwiz-replica", "allow", "location"].map((name) => [name, headers[name]]))
})

describe("every address of the server", () => {
  const prefixes = ["", "/w/default", "/w/team", "/w/none"]
  const asJson = { headers: { "content-type": "application/json" }, body: "{}" }

  it("is as ever with keys off, and asks for the right key with keys on", async () => {
    const all = everyRoute()
    for (const known of ["/mcp", "/sync", `/content/${contentId}`, "/operations/status", "/operations/restore/start", "/access/on", "/workspaces"]) {
      expect(all.map(({ path }) => path)).toContain(known)
    }
    expect(all.length).toBeGreaterThan(45)
    // Keys off. A key that is shown all the same changes nothing, and `/access` isn't asked here, since it would turn them on.
    const asEver = new Map<string, unknown>()
    for (const prefix of prefixes) {
      for (const { method, path } of all.filter((each) => !each.path.startsWith("/access"))) {
        await send(method, prefix + path, asJson)   // the first upload of these bytes is taken, and each later one is told that it is there
        const answer = await send(method, prefix + path, asJson)
        expect([401, 403], `${method} ${prefix}${path}`).not.toContain(answer.status)
        expect(answer.headers["set-cookie"]).toBeUndefined()
        asEver.set(`${method} ${prefix}${path}`, lasting(answer))
        const shown = await send(method, prefix + path, { ...asJson, key: "kos_owner_wrong", headers: { ...asJson.headers, cookie: "kos_files_00000000=x" } })
        expect(lasting(shown), `${method} ${prefix}${path}`).toEqual(asEver.get(`${method} ${prefix}${path}`))
      }
    }

    const owner = await turnOn()
    const { key: agent } = await keyFor(owner, "team", "Claude Code")
    for (const prefix of prefixes) {
      for (const { method, path } of all) {
        const address = `${method} ${prefix}${path}`
        const isStatus = path === "/operations/status" && method === "GET"
        // No key and a wrong one, with the methods the code doesn't name too.
        for (const [key, reason] of [[undefined, "key_needed"], ["kos_owner_wrong", "key_unknown"]] as const) {
          for (const each of new Set([method, "GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS"])) {
            if (path === "/operations/status" && each === "GET") continue
            const refused = await send(each, prefix + path, { ...asJson, key })
            expect([refused.status, refused.headers["www-authenticate"]], `${each} ${prefix}${path}`).toEqual([401, "Bearer"])
            if (each !== "HEAD") expect(refused.json.reason).toBe(reason)
          }
          if (!isStatus) continue
          const short = await send("GET", prefix + path, { key })
          expect(short.status).toBe(prefix === "/w/none" ? 404 : 200)
          if (short.status === 200) expect(Object.keys(short.json).sort()).toEqual(["clients", "operationId", "release", "services", "workspace"])
        }
        // The team's key.
        const own = prefix === "/w/team" && (path === "/mcp" || path.startsWith("/content/") && method === "GET")
        const byAgent = await send(method, prefix + path, { ...asJson, key: agent })
        if (own) expect(lasting(byAgent), address).toEqual(asEver.get(address))
        else if (!isStatus) expect([byAgent.status, byAgent.json], address).toEqual([403, { reason: "other_key", message: expect.any(String) }])
        else expect(Object.keys(byAgent.json)).toHaveLength(prefix === "/w/none" ? 1 : 5)
        // The owner's.
        if (!path.startsWith("/access")) expect(lasting(await send(method, prefix + path, { ...asJson, key: owner })), address).toEqual(asEver.get(address))
      }
    }
  })

  it("is compared as it was sent, never decoded", async () => {
    const owner = await turnOn()
    const { key: agent } = await keyFor(owner, "team", "Claude Code")
    for (const path of ["/%6dcp", "//mcp", "/MCP", "/mcp/", "/mcp/x", "/w/team/%6dcp", "/w/team//mcp", "/w/%74eam/mcp", "/w/team/../default/mcp", "/w//mcp", "/w/team/content/../mcp"]) {
      expect((await post(path, {})).status, path).toBe(401)
      expect((await post(path, {}, agent)).status, path).toBe(403)
    }
    for (const path of ["/operations%2fstatus", "/operations/status/", "//operations/status"]) expect((await send("GET", path)).status, path).toBe(401)
  })

  it("keeps a file's bytes to the workspace that has them", async () => {
    const owner = await turnOn()
    const { key: agent } = await keyFor(owner, "team", "Claude Code")
    const upload = async (prefix: string, text: string) => {
      const added = await send("POST", `${prefix}/files?name=note.txt`, { key: owner, body: text })
      expect(added.status).toBe(200)
      return `/content/sha256:${sha256(text)}`
    }
    const personal = await upload("", "a personal file")
    const shared = await upload("/w/team", "a file of the team")
    expect(await send("GET", `/w/team${shared}`, { key: agent })).toMatchObject({ status: 200, text: "a file of the team" })
    expect((await send("GET", `/w/team${shared.replace(":", "%3A")}?download`, { key: agent })).status).toBe(200)
    expect((await send("GET", personal, { key: agent })).status).toBe(403)
    expect((await send("GET", `/w/team${personal}`, { key: agent })).status).toBe(404)
  })

  it("gives the built page alone to who has no key, and never in place of a file", async () => {
    expect((await send("GET", "/", { headers: page })).headers["x-frame-options"]).toBeUndefined()
    await turnOn()
    for (const path of ["/", "/library", "/w/team/", "/w/none/library", "/w/team", "/workspaces"]) {
      const answer = await send("GET", path, { headers: page })
      expect([answer.status, answer.text, answer.headers["x-frame-options"]], path).toEqual([200, "<!doctype html><title>Knowledge OS</title>", "SAMEORIGIN"])
    }
    expect((await send("GET", "/assets/app.js")).text).toBe("console.log(1)")
    for (const path of ["/assets/none.js", "/../data/workspaces.json", `/content/${contentId}`, `/w/team/content/${contentId}`]) {
      expect((await send("GET", path, { headers: page })).status, path).toBe(401)
    }
    expect((await send("POST", "/", { headers: page })).status).toBe(401)
  })
})

// ---- The keys' file -----------------------------------------------------------------------------------------------------

describe("the file of the keys", () => {
  it("is for its owner alone, holds no key, and is made only by a turning on that is allowed", async () => {
    update.pause()
    expect(await post("/access/on", {})).toMatchObject({ status: 503, json: { reason: "update_in_progress" } })
    update.resume()
    expect((await post("/access/keys", { name: "A", workspace: "team" })).status).toBe(409)
    expect((await post("/access/owner", {})).status).toBe(409)
    expect((await send("GET", "/access")).json).toEqual({ state: "off", ready: true, made: null, keys: [] })
    expect(written()).toEqual([])
    const owner = await turnOn()
    const { id, key } = await keyFor(owner, "team", "Claude Code")
    expect(statSync(keysFile()).mode & 0o777).toBe(0o600)
    expect((await post("/access/on", {}, owner)).status).toBe(409)
    expect(written()).toEqual(["access.json"])
    const listed = (await send("GET", "/access", { key: owner })).json
    expect(listed).toMatchObject({ state: "on", ready: true, keys: [{ id, name: "Claude Code", workspace: "team" }] })
    expect(Object.keys(listed.keys[0])).toEqual(["id", "name", "workspace", "made"])
    for (const secret of [owner, key]) {
      expect(readFileSync(keysFile(), "utf8")).not.toContain(secret)
      expect(JSON.stringify(records)).not.toContain(secret)
    }
    // Names and workspaces, and a key taken away, which stops at once.
    for (const [body, reason] of [
      [{ name: " Claude Code ", workspace: "team" }, "name_taken"], [{ name: "x".repeat(61), workspace: "team" }, "name_invalid"],
      [{ name: "a\u202eb", workspace: "team" }, "name_invalid"], [{ name: "B", workspace: "none" }, "no_such_workspace"]
    ] as const) expect(await post("/access/keys", body, owner)).toMatchObject({ status: 422, json: { reason } })
    expect((await send("POST", "/access/keys", { key: owner, body: JSON.stringify({ name: "B", workspace: "team" }) })).status).toBe(400)
    expect((await post("/w/team/mcp", {}, key)).status).not.toBe(401)
    for (const _ of [1, 2]) expect((await post("/access/keys/remove", { id }, owner)).status).toBe(200)
    expect((await post("/w/team/mcp", {}, key)).status).toBe(401)
    // A new owner's key: the agents' keys stay. Off: the file goes, and every key with it.
    const other = await keyFor(owner, "default", "Another")
    const renewed: string = (await post("/access/owner", {}, owner)).json.key
    expect((await send("GET", "/workspaces", { key: owner })).status).toBe(401)
    expect((await send("GET", "/workspaces", { key: renewed })).status).toBe(200)
    expect((await post("/mcp", {}, other.key)).status).not.toBe(401)
    expect((await post("/access/off", {}, renewed)).status).toBe(200)
    expect(written()).toEqual([])
    expect((await send("GET", "/workspaces")).status).toBe(200)
    expect(records.filter(({ block }) => block === "ACCESS_CHANGED").map(({ keys, state: now }) => [now, keys])).toEqual([
      ["on", 0], ["on", 1], ["on", 0], ["on", 1], ["on", 1], ["off", undefined]
    ])
  })

  it("closes everything when it can't be read, and never means off", async () => {
    const owner = await turnOn()
    const whole = readFileSync(keysFile(), "utf8")
    const run = openRun("default")
    writeFileSync(join(state, "access-setup"), sha256("the setup's key"))
    const elsewhere = join(state, "elsewhere.json")
    for (const damage of [
      () => writeFileSync(keysFile(), whole.slice(0, whole.length / 2)),
      () => writeFileSync(keysFile(), ""),
      () => writeFileSync(keysFile(), whole.replace("\"version\": 1", "\"version\": 2")),
      () => { renameSync(keysFile(), elsewhere); mkdirSync(keysFile()) },
      () => { rmSync(keysFile(), { recursive: true }); symlinkSync(join(state, "nowhere"), keysFile()) }
    ]) {
      damage()
      for (const key of [undefined, owner, run.key, "the setup's key"]) {
        expect(await post("/mcp", {}, key)).toMatchObject({ status: 401, json: { reason: "keys_unreadable" } })
      }
      expect((await post("/access/on", {})).status).toBe(401)
      expect((await send("GET", "/operations/status")).status).toBe(200)
      expect((await send("GET", "/", { headers: page })).status).toBe(200)
    }
    run.forget()
    rmSync(keysFile())
    renameSync(elsewhere, keysFile())
    writeFileSync(keysFile(), whole)
    expect((await send("GET", "/workspaces", { key: owner })).status).toBe(200)
  })

  it("is followed at once when a hand changes it or takes it away", async () => {
    const owner = await turnOn()
    const { key } = await keyFor(owner, "team", "Claude Code")
    const file = JSON.parse(readFileSync(keysFile(), "utf8"))
    writeFileSync(keysFile(), JSON.stringify({ ...file, agents: [] }))
    expect((await post("/w/team/mcp", {}, key)).status).toBe(401)
    writeFileSync(keysFile(), JSON.stringify({ ...file, agents: [{ ...file.agents[0], workspace: "default" }] }))
    expect((await post("/w/team/mcp", {}, key)).status).toBe(403)
    expect((await post("/mcp", {}, key)).status).not.toBe(403)
    rmSync(keysFile())
    expect((await send("GET", "/workspaces")).status).toBe(200)
    // A change that comes after it writes nothing.
    expect((await post("/access/keys", { name: "B", workspace: "team" }, owner)).status).toBe(409)
    expect((await post("/access/owner", {}, owner)).status).toBe(409)
    for (const path of ["/access/off", "/access/keys/remove"]) expect((await post(path, path.endsWith("off") ? {} : { id: "x" }, owner)).status).toBe(200)
    expect(written()).toEqual([])
    expect(records.filter(({ block }) => block === "ACCESS_CHANGED").map(({ keys, state: now }) => [now, keys])).toEqual([
      ["on", 0], ["on", 1], ["on", 0], ["on", 1], ["off", undefined]
    ])
  })

  it("can't be made without a state folder, and answers this Mac alone", async () => {
    const away = { host: "knowledge.example.com" }
    await close()
    await start({ ALLOWED_HOST: "knowledge.example.com" })
    expect((await send("GET", "/workspaces", { headers: away })).status).toBe(200)
    expect((await send("GET", "/access", { headers: away })).status).toBe(403)
    expect((await send("POST", "/access/on", { headers: { ...away, "content-type": "application/json" }, body: "{}" })).status).toBe(403)
    const owner = await turnOn()
    expect((await send("GET", "/workspaces", { headers: away, key: owner })).status).toBe(200)
    expect((await send("GET", "/access", { headers: away, key: owner })).status).toBe(403)
    await close()
    await start({ KWIZ_UPDATER_STATE: "" })
    expect((await send("GET", "/access")).json).toEqual({ state: "off", ready: false, made: null, keys: [] })
    expect(await post("/access/on", {})).toMatchObject({ status: 409, json: { reason: "not_ready" } })
  })
})

// ---- The sync ------------------------------------------------------------------------------------------------------------

describe("the key of a sync", () => {
  const query = (payload: unknown) => new URLSearchParams({ storeId: "x", transport: "ws", payload: encodeURIComponent(JSON.stringify(payload)) }).toString()
  // The status of the answer to a handshake: 101 when it is taken. `cut` ends when the socket does. Each has a connection of its own, as in a
  // browser: the server ends that of a refused one, and Node's shared agent could still take it for the next.
  const handshake = (path: string, headers: Record<string, string> = {}) => new Promise<{ status: number; cut: Promise<void> }>((resolve, reject) => {
    const outgoing = httpRequest({
      host: "127.0.0.1", port, path, agent: false,
      headers: { connection: "Upgrade", upgrade: "websocket", "sec-websocket-version": "13", "sec-websocket-key": "AAAAAAAAAAAAAAAAAAAAAA==", ...headers }
    })
    outgoing.on("upgrade", (response, socket) => {
      socket.on("error", () => {}).resume()
      resolve({ status: response.statusCode!, cut: new Promise((ended) => socket.once("close", () => ended())) })
    })
    outgoing.on("response", (response) => {
      response.resume()
      resolve({ status: response.statusCode!, cut: Promise.resolve() })
    })
    outgoing.on("error", reject)
    outgoing.end()
  })

  it("is taken from the query of /sync alone, and every open socket is cut once when keys are turned on or the owner's is replaced", async () => {
    const before = await handshake(`/sync?${query({})}`)
    expect(before.status).toBe(101)
    const owner = await turnOn()
    await before.cut
    const { key: agent } = await keyFor(owner, "team", "Claude Code")
    expect((await handshake(`/sync?${query({})}`)).status).toBe(401)
    expect((await handshake(`/w/team/sync?${query({ key: "kos_owner_wrong" })}`)).status).toBe(401)
    expect((await handshake(`/w/team/sync?${query({ key: agent })}`)).status).toBe(403)
    expect((await handshake(`/w/team/sync?${query({})}`, { authorization: `Bearer ${owner}` })).status).toBe(101)
    const open = await handshake(`/w/team/sync?${query({ key: owner })}`)
    expect(open.status).toBe(101)
    for (const path of ["/workspaces", "/mcp", "/folders", `/content/${contentId}`, "/syncs", "/%73ync"]) {
      expect((await send("GET", `${path}?${query({ key: owner })}`)).status, path).toBe(401)
    }
    await post("/access/owner", {}, owner)
    await open.cut
    for (const secret of [owner, agent]) expect(JSON.stringify(records)).not.toContain(secret)
  })

  it("lets LiveStore's own client through, where the page's worker puts it", async () => {
    const owner = await turnOn()
    const replica = String((await send("GET", "/workspaces", { key: owner })).headers["x-kwiz-replica"])
    const adapter = makeAdapter({
      storage: { type: "in-memory" }, clientId: "browser",
      sync: { backend: (args) => makeWsSync({ url: `ws://127.0.0.1:${port}/w/team/sync` })({ ...args, storeId: workspaceStoreId("team"), payload: { replica, key: owner } }), onBackendIdMismatch: "shutdown" }
    })
    const call = await mcpAt("/w/team/mcp", owner)
    await Effect.runPromise(Effect.scoped(Effect.gen(function*() {
      const lake = yield* Layer.build(lakeOn(adapter))
      yield* Objects.create({ name: "made in the browser" }).pipe(Effect.provideContext(lake))
      yield* Effect.promise(() => vi.waitFor(async () => expect((await call("list_objects", {})).text).toContain("made in the browser"), { timeout: 20_000, interval: 50 }))
    })))
  })
})

// ---- A request on its way ------------------------------------------------------------------------------------------------

describe("a request that was let in before the keys changed and has not come whole", () => {
  // A call of MCP whose last byte waits for `finish`, which gives the status of its answer, "no body" when MCP got none, or "cut".
  const held = async (path: string, key?: string, more: Record<string, string> = {}) => {
    const body = JSON.stringify({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test-agent", version: "1" } } })
    const outgoing = httpRequest({
      host: "127.0.0.1", port, method: "POST", path,
      headers: { ...(key === undefined ? {} : { authorization: `Bearer ${key}` }), "content-type": "application/json", accept: "application/json, text/event-stream", "content-length": body.length, ...more }
    })
    let answered = false
    const answer = new Promise<number | "no body" | "cut">((resolve) => {
      outgoing.on("response", (response) => {
        let text = ""
        response.on("data", (chunk) => { text += chunk })
        response.on("end", () => { answered = true; resolve(text.includes("Parse error") ? "no body" : response.statusCode!) })
        response.on("error", () => resolve("cut"))
      })
      outgoing.on("error", () => resolve("cut"))
    })
    const open = () => connections().writes() + connections().clients()
    const before = open()
    outgoing.write(body.slice(0, -1))
    await vi.waitFor(() => expect(answered || open() === before + 1).toBe(true))
    return { finish: () => { outgoing.end(body.slice(-1)); return answer } }
  }

  it("is cut when the new keys don't let it in, and else goes on", async () => {
    const run = openRun("default")
    const [stranger, graph] = [await held("/mcp"), await held("/mcp", run.key)]
    const owner = await turnOn()
    expect([await stranger.finish(), await graph.finish()]).toEqual(["cut", 200])
    run.forget()
    const { id, key } = await keyFor(owner, "team", "Claude Code")
    const [former, agent] = [await held("/mcp", owner), await held("/w/team/mcp", key)]
    const next: string = (await post("/access/owner", {}, owner)).json.key
    expect([await former.finish(), await agent.finish()]).toEqual(["cut", 200])
    const [plain, upgraded] = [await held("/w/team/mcp", key), await held("/w/team/mcp", key, { connection: "Upgrade", upgrade: "invented" })]
    await post("/access/keys/remove", { id }, next)
    expect(await plain.finish()).toBe("cut")
    // Node 24 gives a request that asks for an upgrade no body: it's answered at once and does nothing. In Node 26 it waits for its last byte.
    expect(["cut", "no body"]).toContain(await upgraded.finish())
  })
})

// ---- The other keys, the cookie and the history ------------------------------------------------------------------------

describe("the keys that are not in the list", () => {
  const statusOf = async (path: string, key: string) => (await post(path, {}, key)).status

  it("open one workspace's MCP: a graph run's until it ends, a graph setup's while its file is there", async () => {
    const owner = await turnOn()
    const open = await statusOf("/w/team/mcp", owner)
    const run = openRun("team")
    expect([await statusOf("/w/team/mcp", run.key), await statusOf("/mcp", run.key), await statusOf("/w/team/folders", run.key)]).toEqual([open, 403, 403])
    expect((await send("GET", `/w/team/content/${contentId}`, { key: run.key })).status).toBe(403)
    run.forget()
    expect(await statusOf("/w/team/mcp", run.key)).toBe(401)

    const setup = "kos_agent_of-a-setup"
    expect(await statusOf("/mcp", setup)).toBe(401)
    writeFileSync(join(state, "access-setup"), sha256(setup) + "\n", { mode: 0o600 })
    expect([await statusOf("/mcp", setup), await statusOf("/w/default/mcp", setup), await statusOf("/w/team/mcp", setup), await statusOf("/folders", setup)]).toEqual([open, open, 403, 403])
    expect((await send("GET", `/content/${contentId}`, { key: setup })).status).toBe(403)
    rmSync(join(state, "access-setup"))
    expect(await statusOf("/mcp", setup)).toBe(401)
  })
})

describe("the cookie of the files", () => {
  it("opens files alone, comes with the list of workspaces and goes with its 401 to a key that doesn't open", async () => {
    const owner = await turnOn()
    const given = String((await send("GET", "/workspaces", { key: owner })).headers["set-cookie"])
    const id = JSON.parse(readFileSync(keysFile(), "utf8")).id
    expect(given).toMatch(new RegExp(`^kos_files_${id}=[0-9a-f]{64}; HttpOnly; SameSite=Strict; Path=/$`))
    const headers = { cookie: `other=1; ${given.split(";", 1)[0]}` }
    for (const prefix of ["", "/w/team"]) expect((await send("GET", `${prefix}/content/${contentId}`, { headers })).status).toBe(404)
    for (const path of ["/mcp", "/sync", "/folders", "/operations/diagnostics", "/access"]) expect((await send("GET", path, { headers })).status, path).toBe(401)
    expect((await send("GET", `/content/${contentId}`, { headers, key: "kos_owner_wrong" })).status).toBe(401)
    // As a key it opens nothing.
    expect((await send("GET", `/content/${contentId}`, { key: given.split(/[=;]/)[1] })).status).toBe(401)
    const refused = await send("GET", "/workspaces", { headers, key: "kos_owner_wrong" })
    expect([refused.status, String(refused.headers["set-cookie"])]).toEqual([401, `kos_files_${id}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0`])
    // A page of another local server can ask from the same browser, with the cookie and without a key.
    const asked = await send("GET", "/workspaces", { headers })
    expect([asked.status, asked.headers["set-cookie"]]).toEqual([401, undefined])
    await post("/access/owner", {}, owner)
    expect((await send("GET", `/content/${contentId}`, { headers })).status).toBe(401)
  })
})

describe("an agent's change", () => {
  it("is in the history under the name of its key, and under the client's own with the owner's key", async () => {
    const owner = await turnOn()
    const { key } = await keyFor(owner, "team", "Claude Code")
    await (await mcpAt("/w/team/mcp", key))("create_object", { name: "by the agent" })
    await (await mcpAt("/w/team/mcp", owner))("create_object", { name: "by the owner" })
    const database = new DatabaseSync(join(root, "data", "workspaces", "team", "sync.sqlite"), { readOnly: true })
    const clientOf = (name: string) => {
      const row = database.prepare("SELECT args FROM events WHERE args LIKE ?").get(`%${name}%`) as { args: string }
      return /"client":"([^"]*)"/.exec(row.args)?.[1]
    }
    await vi.waitFor(() => expect([clientOf("by the agent"), clientOf("by the owner")]).toEqual(["Claude Code", "test-agent"]))
    database.close()
  })
})

describe("a new workspace", () => {
  it("is not open to a key that was made for an earlier one of its ID", async () => {
    const owner = await turnOn()
    const { key } = await keyFor(owner, "team", "Claude Code")
    const file = JSON.parse(readFileSync(keysFile(), "utf8"))
    writeFileSync(keysFile(), JSON.stringify({ ...file, agents: [...file.agents, { ...file.agents[0], id: "y", name: "Earlier", workspace: "late", hash: sha256("earlier") }] }))
    expect((await post("/w/late/mcp", {}, "earlier")).status).toBe(404)
    expect((await post("/workspaces", { id: "late", name: "Late" }, owner)).status).toBe(201)
    expect((await post("/w/late/mcp", {}, "earlier")).status).toBe(401)
    expect((await post("/w/team/mcp", {}, key)).status).not.toBe(401)
  })
})
