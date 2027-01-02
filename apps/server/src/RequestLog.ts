// The request log: one line for every request, with its method, the kind of its address and the status of the answer. What a
// person or an agent typed doesn't get into it: of the address only the words of the app's own routes stay, and every other
// part, such as a file's hash, a workspace's ID or a text somebody used as a path, is written as `*`. Of an error it has the
// class and the place in the code, and not its message, which may quote what was sent. `HttpMiddleware.logger` writes both.
import { Cause, Effect, Option } from "effect"
import { HttpMiddleware, HttpServerError, HttpServerRequest } from "effect/http"
import { classOf } from "./FolderWatch.ts"

// Every word of the server's routes (RequestLog.test.ts holds them against the routes themselves), and the web app's folder.
const words = new Set([
  "access", "again", "answer", "apply", "assets", "back", "browse", "citation", "configuration", "content", "copies", "decision", "diagnostics",
  "disk", "disks", "enrich-again", "entries", "files", "folders", "graph", "inbox", "install", "keys", "look", "mcp", "models", "notes", "now",
  "off", "on", "operations", "owner", "preview", "processing", "remove", "renewal", "restore", "resume", "retry", "run", "search", "start", "status", "stop", "storage",
  "summary", "sync", "types", "update", "versions", "w", "workspaces"
])
const mostParts = 8

// The address of a request as the log has it.
export const kindOf = (url: string): string => {
  const parts = (url.split(/[?#]/, 1)[0] ?? "").split("/")
  const said = parts.slice(0, mostParts + 1).map((part) => part === "" || words.has(part) ? part : "*").join("/")
  return parts.length > mostParts + 1 ? `${said}/*` : said
}

// The class of an error, with its reason's where it has one, and the first place in the code that its stack names.
// (The part of the stack that is read is bounded, and the message is cut off it first: both may be anything.)
const classAndPlace = (error: unknown): string => {
  const reason = typeof error === "object" && error !== null && "reason" in error ? classOf(error.reason) : "unknown"
  const [message, stack] = error instanceof Error ? [error.message, String(error.stack)] : ["", ""]
  const said = message === "" ? 0 : stack.indexOf(message)
  const lines = (said < 0 ? "" : stack.slice(said + message.length, said + message.length + 8_000)).split("\n").slice(1)
  // The app's own code before a library's.
  const at = lines.find((line) => !line.includes("node_modules") && !line.includes("node:")) ?? lines[0] ?? ""
  const place = /([\w.-]{1,80}\.[cm]?[jt]sx?:\d{1,7})(?::\d{1,7})?\)?$/.exec(at.slice(-200))?.[1]
  return classOf(error) + (reason === "unknown" ? "" : ` (${reason})`) + (place === undefined ? "" : ` at ${place}`)
}

// What failed; undefined when only the client went away.
const failed = (cause: Cause.Cause<unknown>): string | undefined => {
  for (const reason of cause.reasons) {
    if (reason._tag === "Fail") return classAndPlace(reason.error)
    if (reason._tag === "Die") return classAndPlace(reason.defect)
    if (!reason.annotations.has(HttpServerError.ClientAbort.key)) return "interrupted"
  }
  return undefined
}

export const requestLog = HttpMiddleware.make((app) =>
  Effect.withLogSpan(
    Effect.gen(function*() {
      const request = yield* HttpServerRequest.HttpServerRequest
      const exit = yield* Effect.exit(app)
      const [response, cause] = exit._tag === "Failure"
        ? HttpServerError.causeResponseStripped(exit.cause)
        : [exit.value, Option.none<Cause.Cause<never>>()] as const
      const what = Option.isSome(cause) ? failed(cause.value) : undefined
      yield* Effect.log(what === undefined ? "Sent HTTP response" : `HTTP request failed: ${what}`).pipe(
        Effect.annotateLogs({ "http.method": request.method, "http.url": kindOf(request.url), "http.status": response.status })
      )
      return yield* exit
    }),
    "http.span"
  )
)
