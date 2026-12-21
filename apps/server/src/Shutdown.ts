// The server's end (SPEC-324, B6). On SIGTERM or SIGINT it stops accepting, ends the sync and event streams, closes
// the remaining connections after a grace and lets the runtime stop the children and exit. A process that has not
// ended five seconds after the grace is ended here, so an open browser connection never keeps it alive.
import type { IncomingMessage, Server, ServerResponse } from "node:http"
import type { Duplex } from "node:stream"
import { pipelineTrace } from "./PipelineProcess.ts"

export interface ConnectionTracker {
  /** Web clients now connected: open sync sockets and event streams. */
  readonly clients: () => number
  /** All sockets still open. */
  readonly sockets: () => number
}

let tracker: ConnectionTracker = { clients: () => 0, sockets: () => 0 }
/** The connection count of the running server; zero before one is attached. */
export const connections = (): ConnectionTracker => tracker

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

/**
 * Tracks the server's connections and, on a signal, runs the shutdown. Returns a function that detaches it (tests).
 */
export function attachShutdown(server: Server, options: ShutdownOptions) {
  const sockets = new Set<Duplex>()
  const streams = new Set<Duplex>()
  const responses = new Set<ServerResponse>()
  const agentStreams = new WeakSet<ServerResponse>()
  server.on("connection", (socket) => {
    sockets.add(socket)
    socket.once("close", () => { sockets.delete(socket); streams.delete(socket) })
  })
  server.on("upgrade", (_request: IncomingMessage, socket: Duplex) => { streams.add(socket) })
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
  tracker = {
    clients: () => streams.size + eventStreams().filter((response) => !agentStreams.has(response)).length,
    sockets: () => sockets.size
  }
  const exit = options.exit ?? ((code: number) => process.exit(code))
  const host = options.processLike ?? process
  let started = false
  const onSignal = (signal: NodeJS.Signals) => {
    if (started) return
    started = true
    const operationId = crypto.randomUUID()
    const begun = Date.now()
    const clients = tracker.clients()
    pipelineTrace("Shutdown", "SHUTDOWN_STARTED", { operation_id: operationId, signal, clients, sockets: sockets.size, grace_ms: options.graceMs }, 8)
    server.close()
    for (const socket of streams) socket.destroy()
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
      exit(0)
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
