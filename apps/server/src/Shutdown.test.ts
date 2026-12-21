import { EventEmitter } from "node:events"
import { createServer, request, type Server } from "node:http"
import type { AddressInfo } from "node:net"
import { afterEach, describe, expect, it } from "vitest"
import { attachShutdown, connections } from "./Shutdown.ts"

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
