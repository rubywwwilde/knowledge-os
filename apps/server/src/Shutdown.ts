// The server's end (SPEC-324, B6). On SIGTERM or SIGINT it stops accepting, ends the sync and event streams, closes
// the remaining connections after a grace and lets the runtime stop the children and exit. A process that has not
// ended five seconds after the grace is ended here, so an open browser connection never keeps it alive. Neither does a
// file call that hangs (`limitExit`).
import { spawn } from "node:child_process"
import type { IncomingMessage, Server, ServerResponse } from "node:http"
import type { Duplex } from "node:stream"
import { pipelineTrace } from "./PipelineProcess.ts"

export interface ConnectionTracker {
  /** Web clients now connected: open sync sockets and event streams. */
  readonly clients: () => number
  /** All sockets still open. */
  readonly sockets: () => number
  /** Requests that may store something and have no whole answer yet. */
  readonly writes: () => number
  /** Ends every open sync socket once: who may still come connects again (Access.ts). */
  readonly cutSync: () => void
  /** Ends every request that has not come whole, and every upgraded socket, but those that `stays` keeps: it was let in by its head, and would be answered later (Access.ts). */
  readonly cutHeld: (stays: (request: IncomingMessage) => boolean) => void
}

let tracker: ConnectionTracker = { clients: () => 0, sockets: () => 0, writes: () => 0, cutSync: () => {}, cutHeld: () => {} }
/** The connection count of the running server; zero before one is attached. */
export const connections = (): ConnectionTracker => tracker

// The exit code that asks the launcher for a new server at once: this one cannot store any more, though its disk takes writes again
// (StorageWatch.ts). Only a launcher that says it knows the code is asked; without one an exit would leave the app closed.
export const beginAgainCode = 75
// @effect-diagnostics-next-line processEnv:off
export const mayBeginAgain = (): boolean => process.env.KWIZ_LAUNCHER_BEGINS_AGAIN === "1"
let endCode = 0
/** Ends this server as a signal does, with the code for a new start. */
export const beginAgain = (host: Pick<NodeJS.Process, "kill" | "pid"> = process) => {
  endCode = beginAgainCode
  host.kill(host.pid, "SIGTERM")
}
/** The exit code of a graceful end. */
export const gracefulCode = (): number => endCode

export interface ShutdownOptions {
  readonly graceMs: number
  /** Added to the grace as the last wait before the process is ended. */
  readonly backstopMs?: number
  readonly exit?: (code: number) => void
  /** Run by the backstop before it exits: stops the child workers that the graceful path has not stopped. */
  readonly beforeForcedExit?: () => void
  readonly signals?: ReadonlyArray<NodeJS.Signals>
  readonly processLike?: Pick<NodeJS.Process, "on" | "removeListener">
}

// When the stop that a signal began must be over.
let overBy = Infinity

// Ends the process $1 when it is still there after $2 looks, which take about a quarter of a second each. While it is this
// program's parent, no other process has its number. $3 is the code it was to end with. The line for the log comes last,
// because this program ends on it when nobody reads the log any more.
const endParent = `looks=0
while [ $(ps -o ppid= -p $$) -eq $1 ]; do
  if [ $looks -ge $2 ]; then
    kill -9 $1
    printf '{"operation_id":"-","exit_code":%s,"workspace":"-","timestamp":"%s","importance":10,"function":"Shutdown","block":"EXIT_CUT"}\\n' $3 $(date -u +%Y-%m-%dT%H:%M:%SZ)
    exit
  fi
  looks=$((looks + 1))
  sleep 0.2
done`

/**
 * Gives every exit of this process three seconds, also one after a failure, and less when a stop has taken long already.
 * Node's exit waits until each call it gave to its file threads has come back. One on a disk that stopped answering never
 * does, and the process would stay for good, deaf to SIGTERM, with whatever it still has open. No JavaScript runs any more
 * then, and Node doesn't list all such calls (`process.getActiveResourcesInfo` has no `readFile` and `writeFile` in Node 26),
 * so a small program looks after the exit from outside. An exit that ends in time is Node's own: with its code, and with
 * every call under way finished. One that's cut leaves what a crash leaves, which the next start puts right: whatever is
 * written in the file threads is written beside its place and renamed, and SQLite is written by the main thread.
 */
export function limitExit() {
  process.on("exit", (code) => {
    const looks = Math.ceil(Math.max(1_000, Math.min(3_000, overBy - Date.now())) / 250)
    try {
      // In a session of its own, because launchd ends the group of its agent, and without the server's environment, which
      // holds keys. What it prints goes to the server's log.
      spawn("/bin/sh", ["-c", endParent, "sh", String(process.pid), String(looks), String(code)], {
        cwd: "/", detached: true, env: { PATH: "/usr/bin:/bin" }, stdio: ["ignore", 2, "ignore"]
      })
    } catch { /* the exit goes on without a limit */ }
  })
}

/**
 * Tracks the server's connections and, on a signal, runs the shutdown. Returns a function that detaches it (tests).
 */
export function attachShutdown(server: Server, options: ShutdownOptions) {
  const sockets = new Set<Duplex>()
  const streams = new Map<Duplex, IncomingMessage>()
  const responses = new Set<ServerResponse>()
  const agentStreams = new WeakSet<ServerResponse>()
  server.on("connection", (socket) => {
    sockets.add(socket)
    socket.once("close", () => { sockets.delete(socket); streams.delete(socket) })
  })
  server.on("upgrade", (request: IncomingMessage, socket: Duplex) => { streams.set(socket, request) })
  server.on("request", (request: IncomingMessage, response: ServerResponse) => {
    responses.add(response)
    // An MCP stream is an agent, not a Web tab: it is not counted as a client (SPEC-324, quiescing).
    if (/^(\/w\/[^/]+)?\/mcp(\/|\?|$)/.test(request.url ?? "")) agentStreams.add(response)
    response.once("close", () => { responses.delete(response) })
  })
  // The head as sent (`writeHead` with headers does not register them for `getHeader`); a stream is one that is still open.
  const eventStreams = () => [...responses].filter((response) => !response.writableEnded && (
    String(response.getHeader("content-type") ?? "").startsWith("text/event-stream") ||
    /content-type: text\/event-stream/i.test(String((response as unknown as { _header?: string })._header ?? ""))))
  const cutSync = () => { for (const socket of streams.keys()) socket.destroy() }
  tracker = {
    clients: () => streams.size + eventStreams().filter((response) => !agentStreams.has(response)).length,
    sockets: () => sockets.size,
    writes: () => [...responses].filter((response) => !response.writableEnded &&
      !["GET", "HEAD", "OPTIONS"].includes(response.req.method ?? "")).length,
    cutSync,
    cutHeld: (stays) => {
      for (const { req } of responses) if (!req.complete && !stays(req)) req.destroy()
      // Any request may ask for an upgrade: it is then here and not among the responses, and is answered all the same.
      for (const [socket, request] of streams) if (!stays(request)) socket.destroy()
    }
  }
  const exit = options.exit ?? ((code: number) => process.exit(code))
  const host = options.processLike ?? process
  let started = false
  const onSignal = (signal: NodeJS.Signals) => {
    if (started) return
    started = true
    const operationId = crypto.randomUUID()
    const begun = Date.now()
    overBy = begun + options.graceMs + (options.backstopMs ?? 4_000) + 1_000
    const clients = tracker.clients()
    pipelineTrace("Shutdown", "SHUTDOWN_STARTED", { operation_id: operationId, signal, clients, sockets: sockets.size, grace_ms: options.graceMs }, 8)
    server.close()
    cutSync()
    for (const response of eventStreams()) response.destroy()
    server.closeIdleConnections()
    const closeAll = setTimeout(() => {
      const left = sockets.size
      server.closeAllConnections()
      pipelineTrace("Shutdown", "CONNECTIONS_CLOSED", { operation_id: operationId, forced: left, after_ms: Date.now() - begun }, 8)
    }, options.graceMs)
    closeAll.unref()
    const backstop = setTimeout(() => {
      pipelineTrace("Shutdown", "SHUTDOWN_FINISHED", { operation_id: operationId, forced: true, duration_ms: Date.now() - begun }, 9)
      try { options.beforeForcedExit?.() } catch { /* the exit follows */ }
      exit(endCode)
    }, options.graceMs + (options.backstopMs ?? 4_000))
    backstop.unref()
    server.once("close", () => {
      pipelineTrace("Shutdown", "CONNECTIONS_CLOSED", { operation_id: operationId, forced: 0, after_ms: Date.now() - begun }, 8)
    })
  }
  const signals = options.signals ?? ["SIGTERM", "SIGINT"]
  const handlers = signals.map((signal) => {
    const handler = () => onSignal(signal)
    host.on(signal, handler)
    return [signal, handler] as const
  })
  return () => { for (const [signal, handler] of handlers) host.removeListener(signal, handler) }
}

/** Marks the end of a graceful stop: called from the runtime's teardown with the exit code it chose. */
export function shutdownFinished(code: number) {
  pipelineTrace("Shutdown", "SHUTDOWN_FINISHED", { operation_id: "-", forced: false, exit_code: code }, 9)
}
