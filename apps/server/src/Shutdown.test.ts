import { type ChildProcess, execFileSync, spawn } from "node:child_process"
import { EventEmitter } from "node:events"
import { closeSync, constants, mkdtempSync, openSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs"
import { createServer, request, type Server } from "node:http"
import type { AddressInfo } from "node:net"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { afterEach, describe, expect, it } from "vitest"
import { attachShutdown, beginAgain, beginAgainCode, connections } from "./Shutdown.ts"

const servers: Array<Server> = []
afterEach(() => { for (const server of servers.splice(0)) server.closeAllConnections() })

const listen = async (handler: Parameters<typeof createServer>[1]) => {
  const server = createServer(handler)
  servers.push(server)
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve))
  return { server, port: (server.address() as AddressInfo).port }
}

describe("the server's end (SPEC-324, B6)", () => {
  it("ends an event stream at once, closes a stuck connection after the grace and leaves no listener", async () => {
    const { server, port } = await listen((req, res) => {
      if (req.url === "/events") {
        res.writeHead(200, { "content-type": "text/event-stream" })
        res.write("data: x\n\n")
      } else if (req.url === "/stuck") {
        res.writeHead(200)
        res.write("partial")
      } else res.end("ok")
    })
    const signals = new EventEmitter()
    const exits: Array<number> = []
    const detach = attachShutdown(server, { graceMs: 300, backstopMs: 2_000, exit: (code) => exits.push(code), processLike: signals as never })
    const closed = (path: string) => new Promise<number>((resolve) => {
      const began = Date.now()
      const call = request({ port, path, host: "127.0.0.1" }, (res) => {
        res.on("data", () => {})
        res.on("close", () => resolve(Date.now() - began))
        res.on("error", () => {})
      })
      call.on("error", () => resolve(Date.now() - began))
      call.end()
    })
    const stream = closed("/events")
    const stuck = closed("/stuck")
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(connections().clients()).toBe(1)
    const began = Date.now()
    signals.emit("SIGTERM")
    const streamEnded = await stream
    expect(streamEnded).toBeLessThan(250)
    await stuck
    const stuckEnded = Date.now() - began
    expect(stuckEnded).toBeGreaterThanOrEqual(250)
    await new Promise<void>((resolve) => server.listening ? server.once("close", () => resolve()) : resolve())
    expect(server.listening).toBe(false)
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(connections().sockets()).toBe(0)
    detach()
    expect(signals.listenerCount("SIGTERM")).toBe(0)
    expect(exits).toEqual([])
  })

  it("ends the process itself when something still holds it after the grace and the backstop", async () => {
    const { server } = await listen((_req, res) => res.end("ok"))
    const signals = new EventEmitter()
    const exits: Array<number> = []
    attachShutdown(server, { graceMs: 50, backstopMs: 100, exit: (code) => exits.push(code), processLike: signals as never })
    signals.emit("SIGTERM")
    signals.emit("SIGTERM")
    await new Promise((resolve) => setTimeout(resolve, 400))
    expect(exits).toEqual([0])
  })

  it("stops the child workers before the backstop exits", async () => {
    const { server } = await listen((_req, res) => res.end("ok"))
    const signals = new EventEmitter()
    const order: Array<string> = []
    attachShutdown(server, {
      graceMs: 50, backstopMs: 100, processLike: signals as never,
      beforeForcedExit: () => { order.push("children") }, exit: () => { order.push("exit") }
    })
    signals.emit("SIGTERM")
    await new Promise((resolve) => setTimeout(resolve, 400))
    expect(order).toEqual(["children", "exit"])
  })

  it("counts Web event streams as clients and leaves MCP streams out", async () => {
    const { server, port } = await listen((req, res) => { res.writeHead(200, { "content-type": "text/event-stream" }); res.write(": open\n\n"); void req })
    const signals = new EventEmitter()
    const detach = attachShutdown(server, { graceMs: 50, exit: () => {}, processLike: signals as never })
    const open = async (path: string) => { const answer = await fetch(`http://127.0.0.1:${port}${path}`); return answer }
    const [web, agent] = await Promise.all([open("/processing/events"), open("/mcp")])
    expect(connections().clients()).toBe(1)
    void web.body?.cancel(); void agent.body?.cancel()
    detach()
  })
})

// A named pipe that nobody writes to stands for a disk that stopped answering: opening it never comes back.
describe("the end of the process while file calls are under way", () => {
  const dirs: Array<string> = []
  afterEach(() => { for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true }) })
  const directory = () => {
    const dir = mkdtempSync(join(tmpdir(), "shutdown-"))
    dirs.push(dir)
    return dir
  }

  // Runs Node on `args` until it has ended, by itself or not: `stays` is one that this test had to end.
  const run = (args: ReadonlyArray<string>, env: NodeJS.ProcessEnv, heard: (said: string, child: ChildProcess) => void = () => {}, read = true) =>
    new Promise<{ readonly end: number | string | null; readonly said: string }>((resolve) => {
      const child = spawn(process.execPath, args, {
        cwd: fileURLToPath(new URL("..", import.meta.url)), env, stdio: ["ignore", "pipe", "pipe"]
      })
      let said = ""
      let stays = false
      const limit = setTimeout(() => { stays = true; child.kill("SIGKILL") }, 40_000)
      for (const stream of [child.stdout, child.stderr]) {
        stream.on("data", (part: Buffer) => { said += part; heard(said, child) })
      }
      if (!read) child.stderr.destroy()
      child.once("close", (code, signal) => { clearTimeout(limit); resolve({ end: stays ? "stays" : signal ?? code, said }) })
    })
  const script = (dir: string, body: string, heard?: (said: string) => void, read?: boolean) => run(["--input-type=module", "-e", `
    import { open, readFile } from "node:fs/promises"
    import { createServer } from "node:http"
    import { attachShutdown, limitExit } from ${JSON.stringify(new URL("./Shutdown.ts", import.meta.url).href)}
    limitExit()
    const dir = ${JSON.stringify(dir)}
    ${body}`], {}, heard, read)

  it("ends the server when a page it was reading never comes", async () => {
    const dir = directory()
    const page = join(dir, "index.html")
    writeFileSync(page, "made up")
    const { port } = (await listen(() => {})).server.address() as AddressInfo
    servers.pop()?.close()
    let asked = false
    const { end, said } = await run(["src/main.ts"], {
      HOME: dir, DATA_DIR: join(dir, "data"), WEB_DIR: dir, PORT: String(port), PIPELINE_DISABLED: "true", SEARCH_DISABLED: "true",
      KWIZ_SHUTDOWN_GRACE_MS: "300"
    }, (so, child) => {
      if (asked || !so.includes("Listening")) return
      asked = true
      rmSync(page)
      execFileSync("mkfifo", [page])
      const ask = (path: string) => fetch(`http://127.0.0.1:${port}${path}`, { headers: { accept: "text/html" } }).catch(() => {})
      void ask("/w/unknown/")
      void ask("/workspaces").then(() => setTimeout(() => child.kill("SIGTERM"), 500))
    })
    expect(said).toContain("SHUTDOWN_FINISHED")
    expect(end).toBe("SIGKILL")
    const cut = said.split("\n").find((line) => line.includes("EXIT_CUT")) ?? "{}"
    expect(JSON.parse(cut)).toMatchObject({ block: "EXIT_CUT", exit_code: 0 })
  }, 90_000)

  it("ends after the backstop and after a failure too", async () => {
    const dir = directory()
    execFileSync("mkfifo", [join(dir, "pipe")])
    const [forced, failed] = await Promise.all([
      script(dir, `void readFile(dir + "/pipe")
        attachShutdown(createServer(), { graceMs: 50, backstopMs: 50, beforeForcedExit: () => { console.log("children stopped") } })
        setInterval(() => {}, 1_000)
        setTimeout(() => { process.kill(process.pid, "SIGTERM") }, 100)`),
      script(dir, `void open(dir + "/pipe")
        setTimeout(() => { throw new Error("made up") }, 100)`)
    ])
    expect(forced.said).toContain("children stopped")
    expect([forced.end, failed.end]).toEqual(["SIGKILL", "SIGKILL"])
    expect(failed.said).toContain('"exit_code":1')
  }, 90_000)

  it("ends when nobody reads its log any more", async () => {
    const dir = directory()
    execFileSync("mkfifo", [join(dir, "pipe")])
    const { end } = await script(dir, `void open(dir + "/pipe")
      setTimeout(() => { process.exit(0) }, 100)`, undefined, false)
    expect(end).toBe("SIGKILL")
  }, 90_000)

  it("waits for a call that answers late", async () => {
    const dir = directory()
    const pipe = join(dir, "pipe")
    execFileSync("mkfifo", [pipe])
    let leaving = false
    const ended = await script(dir, `void readFile(dir + "/pipe")
      setTimeout(() => { console.log("leaving"); process.exit(5) }, 100)`, () => {
      if (leaving) return
      leaving = true
      // Without a reader, because the process was cut too early, this open fails at once instead of waiting for one.
      setTimeout(() => { try { closeSync(openSync(pipe, constants.O_WRONLY | constants.O_NONBLOCK)) } catch { /* the end says it */ } }, 1_000)
    })
    expect(ended).toEqual({ end: 5, said: "leaving\n" })
  }, 90_000)

  it("lets every call finish that answers, also one that waits for a thread, and keeps the code", async () => {
    const [well, beside] = [directory(), directory()]
    execFileSync("mkfifo", [join(beside, "pipe")])
    const writes = `const files = await Promise.all(Array.from({ length: 24 }, (_, at) => open(dir + "/file-" + at, "w")))
      for (const file of files) void file.write(Buffer.alloc(1_000_000, 7))`
    const ends = await Promise.all([
      script(well, `${writes}
        process.exit(5)`),
      script(beside, `void readFile(dir + "/pipe")
        ${writes}
        process.exit(5)`)
    ])
    expect(ends).toEqual([{ end: 5, said: "" }, { end: "SIGKILL", said: expect.stringContaining("EXIT_CUT") }])
    for (const dir of [well, beside]) {
      const sizes = readdirSync(dir).filter((name) => name !== "pipe").map((name) => statSync(join(dir, name)).size)
      expect(sizes).toEqual(Array.from({ length: 24 }, () => 1_000_000))
    }
  }, 90_000)

  // Last: the code stays for the rest of the process, as it does in the server.
  it("ends with the code that asks the launcher for a new server, and counts what is still being stored (T-436)", async () => {
    const { server, port } = await listen(() => {})
    const signals = new EventEmitter()
    const exits: Array<number> = []
    attachShutdown(server, { graceMs: 50, backstopMs: 100, exit: (code) => exits.push(code), processLike: signals as never })
    const calls = (["GET", "POST"] as const).map((method) => {
      const call = request({ port, method, path: "/files", host: "127.0.0.1" })
      call.on("error", () => {})
      call.end()
      return call
    })
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(connections().writes()).toBe(1)
    beginAgain({ pid: 0, kill: (_pid, signal) => { signals.emit(String(signal)); return true } })
    await new Promise((resolve) => setTimeout(resolve, 400))
    expect(exits).toEqual([beginAgainCode])
    for (const call of calls) call.destroy()
  })
})
