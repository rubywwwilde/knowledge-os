// What every end-to-end test runs on. Each Playwright worker serves the built app with
// `vite preview` on a port of its own, and each test starts the server (apps/server) with an
// empty data directory on the worker's server port, which `vite preview` passes `/sync` on to.
// Each test also gets a new browser context, so its browser copy of the Lake starts empty too:
// a test sees only what it made. A test file about files turns the folder watch on with
// `test.use({ watch: true })`: its server is then asked, as the web app asks it, to watch an
// empty folder of the test's own. Every test also has a second folder, which its server watches
// only once the test adds it in the app. No test server starts the pipeline unless the test says
// `test.use({ pipeline: true })`: see `pipelineEnv`.
import { expect, type Page, test as base } from "@playwright/test"
import { type ChildProcess, spawn } from "node:child_process"
import { once } from "node:events"
import { mkdir, mkdtemp, rm } from "node:fs/promises"
import { createServer } from "node:net"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { outDir, vite } from "./build.ts"
import { childEnv, pipelineEnv } from "./childEnv.ts"

const webDir = fileURLToPath(new URL("..", import.meta.url))
const serverDir = fileURLToPath(new URL("../../server", import.meta.url))

const freePort = async (): Promise<number> => {
  const server = createServer()
  server.listen(0, "127.0.0.1")
  await once(server, "listening")
  const address = server.address()
  server.close()
  if (address === null || typeof address === "string") throw new Error("No port")
  return address.port
}

// Resolves once `url` answers at all, whatever the status.
const reachable = async (url: string, what: string, child: ChildProcess) => {
  for (let tries = 0; tries < 300; tries++) {
    if (child.exitCode !== null) throw new Error(`${what} exited with code ${child.exitCode}`)
    try {
      await fetch(url)
      return
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 50))
    }
  }
  throw new Error(`${what} didn't start at ${url}`)
}

const stop = async (child: ChildProcess) => {
  if (child.exitCode !== null || child.signalCode !== null) return
  const exited = once(child, "exit")
  child.kill("SIGTERM")
  await exited
}

// The output of a child process, printed only when the test fails.
const capture = (child: ChildProcess) => {
  const lines: Array<string> = []
  child.stdout?.on("data", (chunk: Buffer) => lines.push(chunk.toString()))
  child.stderr?.on("data", (chunk: Buffer) => lines.push(chunk.toString()))
  return lines
}

// The MCP endpoint of the test's server, called as an agent's client calls it: one session,
// JSON-RPC over HTTP.
export interface Mcp {
  // The tool's result, or throws with the tool's error text.
  readonly call: (tool: string, args?: Record<string, unknown>) => Promise<any>
  // The tool's error text; throws if the tool succeeded.
  readonly refusal: (tool: string, args?: Record<string, unknown>) => Promise<string>
}

const mcpClient = (url: string): Mcp => {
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
      params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "e2e", version: "1" } }
    })
    const sessionId = response.headers.get("mcp-session-id")
    if (sessionId === null) throw new Error("The MCP server gave no session")
    await post({ jsonrpc: "2.0", method: "notifications/initialized" }, sessionId)
    return sessionId
  }
  const invoke = async (tool: string, args: Record<string, unknown>) => {
    session ??= start()
    const { json } = await post({ jsonrpc: "2.0", id: ++id, method: "tools/call", params: { name: tool, arguments: args } }, await session)
    if (json.error !== undefined) throw new Error(`MCP ${tool}: ${JSON.stringify(json.error)}`)
    return json.result as { isError?: boolean; structuredContent?: unknown; content: Array<{ text: string }> }
  }
  return {
    call: async (tool, args = {}) => {
      const result = await invoke(tool, args)
      if (result.isError === true) throw new Error(`MCP ${tool} refused: ${result.content.map((part) => part.text).join("")}`)
      return result.structuredContent ?? JSON.parse(result.content[0]?.text ?? "null")
    },
    refusal: async (tool, args = {}) => {
      const result = await invoke(tool, args)
      if (result.isError !== true) throw new Error(`MCP ${tool} succeeded, but a refusal was expected`)
      return result.content.map((part) => part.text).join("")
    }
  }
}

interface WorkerFixtures {
  readonly ports: { readonly web: number; readonly server: number }
  readonly web: string
}

// The test's server, started with an empty Lake before the page opens.
export interface Lake {
  readonly mcp: Mcp
  // The folder the server watches, empty at first. Only with `test.use({ watch: true })`.
  readonly folder: string
  // A folder beside it, named `Archive` and empty at first, which the server doesn't watch until
  // a test adds it in the app.
  readonly archive: string
}

interface TestFixtures {
  // Whether the test's server watches a folder. Off unless the test asks: the other tests'
  // servers then run as before files, with nothing else going on in them.
  readonly watch: boolean
  // Whether the test's server starts the pipeline. Off unless the test asks: the pipeline needs `uv` and the module's
  // environment, which a test of the web app doesn't, and a start without them only fills the server's log.
  readonly pipeline: boolean
  readonly lake: Lake
  // Opens a path of the app and waits until the page has opened the Lake.
  readonly open: (path: string, page?: Page) => Promise<void>
}

export const test = base.extend<TestFixtures, WorkerFixtures>({
  ports: [async ({}, use) => {
    await use({ web: await freePort(), server: await freePort() })
  }, { scope: "worker" }],

  web: [async ({ ports }, use) => {
    const preview = spawn(
      process.execPath,
      [vite, "preview", "--outDir", outDir, "--port", String(ports.web), "--strictPort"],
      { cwd: webDir, env: childEnv({ PORT: String(ports.server) }), stdio: "pipe" }
    )
    capture(preview)
    const url = `http://localhost:${ports.web}`
    try {
      await reachable(url, "vite preview", preview)
      await use(url)
    } finally {
      await stop(preview)
    }
  }, { scope: "worker" }],

  baseURL: async ({ web }, use) => {
    await use(web)
  },

  watch: [false, { option: true }],

  pipeline: [false, { option: true }],

  lake: async ({ ports, watch, pipeline }, use, testInfo) => {
    // The data directory and the watched folder side by side: neither can be inside the other.
    const root = await mkdtemp(join(tmpdir(), "kos-e2e-"))
    const dataDir = join(root, "data")
    const folder = join(root, "folder")
    const archive = join(root, "Archive")
    await mkdir(folder)
    await mkdir(archive)
    const server = spawn("node", ["src/main.ts"], {
      cwd: serverDir,
      env: childEnv({ PORT: String(ports.server), DATA_DIR: dataDir, ...pipelineEnv(pipeline) }),
      stdio: "pipe"
    })
    const output = capture(server)
    try {
      await reachable(`http://127.0.0.1:${ports.server}/`, "the server", server)
      if (watch) {
        const asked = await fetch(`http://127.0.0.1:${ports.server}/folders`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ path: folder })
        })
        if (!asked.ok) throw new Error(`The server didn't take the folder to watch: ${await asked.text()}`)
      }
      await use({
        mcp: mcpClient(`http://127.0.0.1:${ports.server}/mcp`),
        get folder() {
          if (!watch) throw new Error("This test's server watches no folder. Add test.use({ watch: true }).")
          return folder
        },
        archive
      })
    } finally {
      await stop(server)
      if (testInfo.status !== testInfo.expectedStatus) await testInfo.attach("server output", { body: output.join("") })
      await rm(root, { recursive: true, force: true })
    }
  },

  // The browser context opens only once the server runs, so the page syncs from the start, and
  // closes before the server stops: a server stops only once its WebSockets have closed.
  context: async ({ context, lake: _ }, use) => {
    await use(context)
    await context.close()
  },

  open: async ({ page }, use) => {
    await use(async (path, target = page) => {
      await target.goto(path)
      // On the two-core CI runner, beside the graph view's tests, the Lake took more than 5 seconds to open in two
      // runs, as it did in 29 of 48 openings on a machine held to low processor priority; this precondition waits 15.
      await expect(target.getByText("Opening the Knowledge Lake…")).toHaveCount(0, { timeout: 15_000 })
      // A hidden page runs timers about once a second, which would make the app look slow.
      expect(await target.evaluate(() => document.visibilityState)).toBe("visible")
    })
  }
})

export { expect }
