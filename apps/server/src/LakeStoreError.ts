// The server's log of a Lake read or commit that SQLite failed (SPEC-100). Such a failure is a
// defect: the MCP framework answers the client only "Tool execution failed due to an internal
// server error." and writes the cause to stdout through its own logger. The server's stderr,
// which a deployment keeps as its log, then carried nothing. So every Lake tool reports a store
// error here, as one trace line on stderr in the pipeline's envelope (PipelineProcess.ts):
//
//   LAKE_STORE_ERROR  function lake, importance 10, `via` mcp: tool, operation, error_class,
//                     sqlite_code, sqlite_message, heap_mib, rss_mib
//
// `via` is mcp for an MCP tool, route for an HTTP route (`tool` names it, as `POST /files`),
// and watch for the folder watch (`tool` folder_watch).
//
// The line never holds SQL text, bound values, names or texts: `sqlite_message` is SQLite's own
// message only when it is plain words, such as "out of memory", and otherwise the standard
// message of its result code.
//
// A commit whose materializer fails doesn't fail where it is called: LiveStore stops the store
// with the cause, whether the session's materializer failed or the leader's, and the Lake's
// commit raises CommitNotApplied (packages/lake/src/Lake.ts). The SQLite error is then read from
// why the store stopped (LakeStore's `stopped`).
import type { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Cause, Duration, Effect, Option } from "effect"
import { randomUUID } from "node:crypto"
import { pipelineTrace } from "./PipelineProcess.ts"

// SQLite's standard message for each primary result code (sqlite3_errstr), for an error whose own
// message is not plain words. None holds anything from the query.
const standardMessages: Record<number, string> = {
  1: "SQL logic error",
  2: "internal logic error",
  3: "access permission denied",
  4: "query aborted",
  5: "database is locked",
  6: "database table is locked",
  7: "out of memory",
  8: "attempt to write a readonly database",
  9: "interrupted",
  10: "disk I/O error",
  11: "database disk image is malformed",
  12: "unknown operation",
  13: "database or disk is full",
  14: "unable to open database file",
  15: "locking protocol",
  17: "database schema has changed",
  18: "string or blob too big",
  19: "constraint failed",
  20: "datatype mismatch",
  21: "bad parameter or other API misuse",
  23: "authorization denied",
  25: "column index out of range",
  26: "file is not a database"
}

export interface StoreError {
  // The class of the error as it reached the server, such as SqliteError, or UnknownError around one.
  readonly errorClass: string
  readonly code: number | string | undefined
  readonly message: string
}

const tagOf = (value: unknown): string | undefined => {
  if (typeof value !== "object" || value === null) return undefined
  const tag = (value as { readonly _tag?: unknown })._tag
  if (typeof tag === "string") return tag
  const name = (value as { readonly name?: unknown }).name
  return typeof name === "string" ? name : undefined
}

// What an error holds inside it: its `cause`, and the reasons of an Effect Cause, whether a
// Cause itself or the plain object one becomes when it crosses LiveStore's leader boundary:
// `{ _id: "Cause", failures: [{ _tag: "Die", defect }, { _tag: "Fail", error }] }`, as the
// store's reason to stop is when the leader's materializer failed.
const inside = (value: unknown): ReadonlyArray<unknown> => {
  if (typeof value !== "object" || value === null) return []
  if (Cause.isCause(value)) return value.reasons.map((reason) => reason._tag === "Fail" ? reason.error : reason._tag === "Die" ? reason.defect : undefined)
  const failures = (value as { readonly _id?: unknown; readonly failures?: unknown }).failures
  if ((value as { readonly _id?: unknown })._id === "Cause" && Array.isArray(failures)) {
    return failures.flatMap((failure: unknown) => {
      if (typeof failure !== "object" || failure === null) return []
      const { defect, error } = failure as { readonly defect?: unknown; readonly error?: unknown }
      return [defect, error].filter((each) => each !== undefined)
    })
  }
  const cause = (value as { readonly cause?: unknown }).cause
  return cause === undefined ? [] : [cause]
}

// The first value inside `value`, itself included, that `matches`, at most ten levels down.
const find = (value: unknown, matches: (value: unknown) => boolean): unknown => {
  const seen = new Set<unknown>()
  let level: ReadonlyArray<unknown> = [value]
  for (let depth = 0; depth < 10 && level.length > 0; depth++) {
    for (const each of level) if (matches(each)) return each
    level = level.filter((each) => !seen.has(each)).flatMap((each) => {
      seen.add(each)
      return inside(each)
    })
  }
  return undefined
}

const plainWords = /^[A-Za-z][A-Za-z ,'/-]{0,79}$/

// The SQLite error in a failure, a defect or a store's reason to stop, if there is one.
export const storeErrorIn = (value: unknown): StoreError | undefined => {
  const sqlite = find(value, (each) => tagOf(each) === "SqliteError") as
    | { readonly code?: unknown; readonly cause?: unknown }
    | undefined
  if (sqlite === undefined) return undefined
  const outer = Cause.isCause(value)
    ? find(value, (each) => !Cause.isCause(each) && tagOf(each) !== undefined)
    : value
  const original = sqlite.cause as { readonly code?: unknown; readonly message?: unknown } | undefined
  const code = typeof sqlite.code === "number" || typeof sqlite.code === "string"
    ? sqlite.code
    : typeof original?.code === "number"
    ? original.code
    : undefined
  const own = typeof original?.message === "string" ? original.message.trim() : ""
  const standard = typeof code === "number" ? standardMessages[code & 0xff] : undefined
  // wa-sqlite takes the message from sqlite3_errmsg, which can belong to another call than the
  // one that failed: "not an error" beside a failing code says nothing.
  const ownUsable = plainWords.test(own) && own !== "not an error"
  return {
    errorClass: tagOf(outer) ?? "SqliteError",
    code,
    message: ownUsable ? own : standard ?? "-"
  }
}

const mib = (bytes: number) => Math.round(bytes / 1048576)

// Where a store error happened: which door of the server, which of its tools or routes, and
// which Lake operation or query.
export interface StoreErrorWhere {
  readonly via: "mcp" | "route" | "watch"
  readonly tool: string
  readonly operation: string
}

export const traceStoreError = (
  where: StoreErrorWhere,
  error: StoreError,
  heapBytes: number | undefined
) =>
  pipelineTrace("lake", "LAKE_STORE_ERROR", {
    operation_id: randomUUID(),
    via: where.via,
    tool: where.tool,
    operation: where.operation,
    error_class: error.errorClass,
    sqlite_code: error.code === undefined ? "-" : String(error.code),
    sqlite_message: error.message,
    heap_mib: heapBytes === undefined ? "-" : mib(heapBytes),
    rss_mib: mib(process.memoryUsage.rss())
  }, 10)

// How long a tool waits for the store to say why a commit was not applied.
const stoppingTime = Duration.seconds(5)

// Logs the SQLite error that failed `effect`, the work of one MCP tool, route or folder watch
// change on the Lake, and fails as it did. Its answer to the client doesn't change.
//
// An SQLite error in the cause is logged as it is. Otherwise, on a defect, the store may have
// stopped with one: after CommitNotApplied it is stopping, and its reason is waited for; after
// any other defect, such as a timeout, it is read only if the store has already stopped.
export const reportingStoreErrors = (
  store: LakeStore["Service"],
  where: StoreErrorWhere
) =>
<A, E, R>(effect: Effect.Effect<A, E, R>): Effect.Effect<A, E, R> =>
  effect.pipe(Effect.tapCause((cause) =>
    Effect.gen(function*() {
      const found = storeErrorIn(cause)
      if (found !== undefined) return traceStoreError(where, found, store.sqliteHeapBytes())
      if (!cause.reasons.some((reason) => reason._tag === "Die")) return
      const notApplied = find(cause, (each) => tagOf(each) === "CommitNotApplied") !== undefined
      if (!notApplied && !store.isStopped()) return
      const stopped = yield* store.stopped.pipe(Effect.timeoutOption(stoppingTime))
      const why = Option.isSome(stopped) ? storeErrorIn(stopped.value) : undefined
      if (why !== undefined) traceStoreError(where, why, store.sqliteHeapBytes())
    })
  ))
