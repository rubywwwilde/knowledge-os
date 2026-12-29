// The server's door to the graph module's inbox of proposed types (SPEC-101, DEC-076): the inbox lives in the module's store, and the module
// serves it over its own MCP server on standard input and output (`kos_graph mcp`). `GraphInbox` starts that server as a short-lived child
// for one session, sends `initialize` and the session's calls, closes standard input and reads one answer per call, so the page and the app's
// MCP use one input shape, one answer shape and one refusal shape, the module's.
//
// - **One session at a time** (a semaphore of one), so two clicks never race for the store's lock. A session is limited to 20 s: then the
//   child's group gets `SIGTERM` and, 2 s later, `SIGKILL`, and the answer is `graph_timeout`. A child that cannot start, exits before it has
//   answered every call, writes a line that is not a protocol message, or answers a shape the views cannot read is `graph_failed`; its standard
//   output is read to 4 MiB. The child is a scoped resource: a request that is interrupted (the caller went away) kills it and the end of the
//   session is logged all the same. The wait for the one slot is bounded (5 s): past it the call is refused `graph_busy`, so a caller with a
//   limit of its own (the page's 25 s) is answered in words rather than left to time out. The wait (5 s) and a session at its limit (20 s)
//   add up to the page's 25 s: a session that times out after a full wait ends at that limit, not under it. Only the wait is bounded here.
//   The wait is a poll of 25 ms, not a queue: the slot goes to whoever tries first after it is free, not to who asked first. Under a burst a
//   caller can lose to later ones until its wait runs out (`graph_busy`); do not rely on first-come-first-served order.
// - **Availability** is judged without spawning: `module_missing`, `graph_data_dir_not_absolute`, `graph_not_set_up`. No model and no
//   pipeline state is needed to read or decide.
// - **While a graph run is in hand** a writing call is refused `graph_busy` before any child starts; a writing call the module answers
//   `in_use` (a command typed in a shell holds the store's lock) is `graph_busy` too. Reading calls go on: they take no lock.
// - **While an update can still be undone** (UpdatePause.ts) a writing call is refused `update_in_progress`, before anything else.
// - **`by` is the server's**: the page's decisions are `owner (Inbox page)`, the app's MCP's `owner's agent (MCP: <client>)` (the name cleaned and cut to 60 characters). A request never
//   carries it.
// - The child's own log is relayed into the server's log through `pipelineStderr` with `graphFields`, as a run's is. Nothing here logs a name,
//   a form, a definition, a quote, `by`, `basis`, a client's name or a path: only codes, counts, times and identifiers.
import { Cause, Clock, Config, Context, Effect, Exit, Layer, Option, Schema, Semaphore, type Scope } from "effect"
import { spawn, type ChildProcess } from "node:child_process"
import { randomBytes } from "node:crypto"
import { realpath, stat } from "node:fs/promises"
import { isAbsolute, join } from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import * as DataDir from "./DataDir.ts"
import { type ApplyWay, defaultGraphLaunch, graphFields, GraphRun, type GraphStatus, type StartJob } from "./GraphRun.ts"
import { graphEnvironment } from "./PipelineEnvironment.ts"
import { pipelineStderr, traceFor, type TraceFields } from "./PipelineProcess.ts"
import { updatePaused } from "./UpdatePause.ts"
import { CurrentWorkspace } from "./Workspace.ts"

// ---- What the callers read ---------------------------------------------------------------------------------------------

/** The child could not give its answers: `graph_failed`, or `graph_timeout` when the session's limit passed. */
export class GraphInboxFailed extends Schema.TaggedError<GraphInboxFailed>()("GraphInboxFailed", {
  reason: Schema.Literals(["graph_failed", "graph_timeout"])
}) {}

/** The call was not made: the module could not be asked (an availability reason) or a graph run is in hand (`graph_busy`). */
export class GraphInboxRefused extends Schema.TaggedError<GraphInboxRefused>()("GraphInboxRefused", {
  reason: Schema.String,
  /** The operation ID of the run in hand, for `already_running`. */
  operationId: Schema.optionalKey(Schema.String)
}) {}

/** The entry ID as the module has it (`inbox/service.py`): the routes and the log accept nothing else. */
export const entryIdPattern = /^P-\d{4,}$/
const reasonCode = /^[a-z_]{1,40}$/
const loggedEntry = (value: unknown): string => typeof value === "string" && entryIdPattern.test(value) ? value : "-"
const loggedReason = (value: unknown): string => typeof value === "string" && reasonCode.test(value) ? value : "-"

export type Channel = "web" | "mcp"

/** One call's answer as the module gives it: `isError` and the `structuredContent`, with `run_id` among its fields. */
export interface ToolAnswer {
  readonly isError: boolean
  readonly structured: Record<string, unknown>
}

export interface Ask {
  (tool: string, args: Record<string, unknown>): Effect.Effect<ToolAnswer, GraphInboxFailed>
  /** What the module answered must be the contract's shape; one that is not is a failure of the child (`graph_failed`), logged as such. */
  readonly read: <T>(tool: string, decoded: Option.Option<T>) => Effect.Effect<T, GraphInboxFailed>
}

export interface SessionOptions {
  readonly channel: Channel
  readonly operationId: string
  /** The session may write the store: refused `graph_busy` while a run is in hand. */
  readonly writes: boolean
  /** How many calls the caller means to make, when it knows before the first answer. */
  readonly calls?: number
}

/** The tools that decide one entry. */
const decisionTools: ReadonlySet<string> = new Set(["inbox_accept", "inbox_merge", "inbox_defer", "inbox_reject", "inbox_reopen"])
/** The tools of the module that change the store. */
export const writingTools: ReadonlySet<string> = new Set(["inbox_accept", "inbox_merge", "inbox_defer", "inbox_reject", "inbox_reopen", "inbox_add"])

export const pageBy = "owner (Inbox page)"
/**
 * `owner's agent (MCP: <client name>)`: the owner's label for an agent's decision (2026-12-11). The client's name is the client's own text, so
 * control, invisible format (zero-width, bidirectional) and line-separator characters are turned to spaces, whitespace is collapsed and the name is cut to 60 characters (whole characters); `unnamed client` when empty.
 */
export const agentBy = (client: string | undefined | null) => {
  const clean = (client ?? "").replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, " ").replace(/\s+/gu, " ").trim()
  const name = [...clean].slice(0, 60).join("").trim()
  return `owner's agent (MCP: ${name === "" ? "unnamed client" : name})`
}

export type Action = "accept" | "merge" | "defer" | "reject" | "reopen"
export interface Decision {
  readonly entry: string
  readonly action: Action
  readonly basis?: string | undefined
  readonly name?: string | undefined
  readonly definition?: string | undefined
  readonly into?: string | undefined
}

/** The sentence a decision records when the person gave none. */
export const fixedBasis = (decision: Decision): string => {
  switch (decision.action) {
    case "accept": return "Accepted on the Inbox page"
    case "merge": return `Merged into ${decision.into ?? "a type"} on the Inbox page`.slice(0, 200)
    case "defer": return "Deferred on the Inbox page"
    case "reject": return "Rejected on the Inbox page"
    case "reopen": return "Reopened on the Inbox page"
  }
}

export interface Quote {
  readonly text: string
  readonly name: string | null
  /** The quote comes from an earlier reading of its note: the entry has none in the latest readings, and the note may have changed since. */
  readonly earlier?: true
  readonly endpoints?: { readonly from: { readonly name: string | null; readonly type: string | null }; readonly to: { readonly name: string | null; readonly type: string | null } }
}
export interface Similar { readonly key: string; readonly name: string; readonly similarity: number; readonly ruleHits: number }
export interface EntryView {
  readonly entry: string
  readonly kind: string
  readonly level: string
  readonly parent: string | null
  readonly name: string
  readonly definition: string | null
  readonly forms: ReadonlyArray<string>
  readonly origin: string
  readonly status: string
  readonly notes: number
  readonly instances: number
  /** The notes and instances of any earlier reading too (each note by the latest reading that saw the entry); at least `notes` and `instances`. */
  readonly notesEver: number
  readonly instancesEver: number
  /** The app's built-in type the entry's own name meets (`thing`, `file`, `folder`, `text`), else null: the card advises Reject. */
  readonly builtin: string | null
  readonly mergedInto: string | null
  readonly quotes: ReadonlyArray<Quote> | null
  readonly similar: ReadonlyArray<Similar> | null
}
export interface RegistryView {
  readonly version: string
  readonly objectTypes: ReadonlyArray<{ readonly key: string; readonly name: string; readonly parent: string }>
  readonly linkClasses: ReadonlyArray<{ readonly key: string; readonly name: string; readonly domain: ReadonlyArray<string>; readonly range: ReadonlyArray<string> }>
}
export interface InboxView {
  readonly available: true
  readonly counts: { readonly pending: number; readonly deferred: number; readonly accepted: number; readonly mergedIntoType: number }
  readonly entries: ReadonlyArray<EntryView>
  readonly registry: RegistryView
  readonly running: "process" | "apply" | null
}
export type Unavailable = { readonly available: false; readonly reason: string }

export interface PriceView {
  readonly available: true
  readonly digest: string
  readonly route: "direct" | "harness"
  readonly spendCap?: number
  /** With `spendCap`: the least that must be left of the cap for one Harness pass to start. Below it no note is read again. */
  readonly minLeftUsd?: number
  readonly release: null | {
    readonly number: number; readonly version: string; readonly objectTypes: number; readonly linkClasses: number; readonly widens: number
    readonly aliases: number; readonly byCode: number
    readonly entries: ReadonlyArray<{ readonly kind: string; readonly key: string; readonly name?: string; readonly alias?: string }>
  }
  readonly fill: { readonly contents: number; readonly objectsNew: number; readonly objectsUnsure: number; readonly objectsMatched: number; readonly links: number; readonly dates: number }
  readonly backfill: { readonly notes: number; readonly calls: number; readonly minutes: number; readonly costUsd: number | null; readonly costFrom: string }
  readonly press: { readonly notes: number; readonly covers: number; readonly minutes: number; readonly costUsd: number | null; readonly costFrom: string }
  readonly retypePool: number
  readonly nothingToApply: boolean
}

export interface ApplyInput {
  readonly preview: string
  readonly way: ApplyWay
  readonly maxCalls?: number | undefined
  readonly basis?: string | undefined
}

/** A refusal as the page reads it: the module's own reason and fields, camel-cased, without the module's run. */
export const refusalOf = (structured: Record<string, unknown>): Record<string, unknown> => {
  const { run_id: _run, used_by: usedBy, ...rest } = structured
  return { ...rest, ...(usedBy === undefined ? {} : { usedBy }) }
}

export type DecisionResult =
  /** `openRelease` is null and `summaryStale` true when the decision was written but the follow-up read of the open release failed. */
  | { readonly ok: true; readonly entry: string; readonly status: string; readonly openRelease: number | null; readonly summaryStale?: true }
  | { readonly ok: false; readonly refusal: Record<string, unknown> }

/** What the person said when the server asked: `not_asked` when the question could not be put or the answer could not be read. */
export type PersonAnswer = "accepted" | "declined" | "not_asked"
/** Asks the person, with the fresh price in hand, whether to start the apply; the app's MCP puts it to the client (McpInbox.ts). */
export type AskPerson = (fresh: PriceView) => Effect.Effect<PersonAnswer>

export class GraphInbox extends Context.Service<GraphInbox, {
  /** One session: the child is started, `script` asks, the child is ended. Fails with the refusal or the failure. */
  readonly session: <A, E>(options: SessionOptions, script: (ask: Ask) => Effect.Effect<A, E>) =>
    Effect.Effect<A, E | GraphInboxFailed | GraphInboxRefused>
  /** One tool call in a session of its own: the app's MCP relays through this. */
  readonly call: (tool: string, args: Record<string, unknown>, options: Omit<SessionOptions, "writes" | "calls">) =>
    Effect.Effect<ToolAnswer, GraphInboxFailed | GraphInboxRefused>
  readonly view: (operationId: string) => Effect.Effect<InboxView | Unavailable, GraphInboxFailed | GraphInboxRefused>
  readonly entry: (operationId: string, entry: string) =>
    Effect.Effect<{ readonly available: true; readonly entry: EntryView } | Unavailable | { readonly missing: true }, GraphInboxFailed | GraphInboxRefused>
  readonly summary: (operationId: string) => Effect.Effect<{ readonly available: true; readonly pending: number } | Unavailable, GraphInboxFailed | GraphInboxRefused>
  readonly decide: (operationId: string, decision: Decision, by: string, channel: Channel) =>
    Effect.Effect<DecisionResult, GraphInboxFailed | GraphInboxRefused>
  readonly preview: (operationId: string, channel: Channel) => Effect.Effect<PriceView | Unavailable, GraphInboxFailed | GraphInboxRefused>
  /**
   * Apply the open release: the checks (a fresh preview whose digest is the input's), then, when `person` is given, the question to the
   * person with that fresh price (`person_declined` / `person_not_asked` refuse, and nothing starts) and the checks again (the digest and the
   * price must be what the person was shown), then the run (`GraphRun`'s job `apply`). The page's button is the person's own press, so it
   * asks nobody; the app's MCP always does. The only call that may spend money.
   */
  readonly apply: (operationId: string, input: ApplyInput, by: string, channel: Channel, person?: AskPerson) =>
    Effect.Effect<void, GraphInboxFailed | GraphInboxRefused>
}>()("knowledge-os/server/GraphInbox") {
  static readonly layer = Layer.effect(GraphInbox, Effect.gen(function*() {
    const dataDir = yield* DataDir.ensured
    const real = yield* Effect.promise(() => realpath(dataDir))
    const graph = yield* GraphRun
    // `GRAPH_DATA_DIR` through `Config`: a workspace's stack reads its own (Workspaces.ts). The session's child is built from the
    // workspace's environment, and its lines name the workspace (SPEC-102).
    const graphDataDir = yield* Config.String("GRAPH_DATA_DIR").pipe(Config.withDefault(""))
    const workspace = yield* CurrentWorkspace
    return yield* make({
      disabled: workspace.checkInput !== undefined, dataDir: real, graphDataDir, status: graph.status, start: graph.start, env: workspace.env, workspace: workspace.id
    })
  }))
}

// ---- The launch: what the tests replace with a stub --------------------------------------------------------------------

export interface InboxLaunch {
  readonly cwd: string
  readonly mainPath: string
  readonly pythonPath: string
  /** The module's MCP server; the graph data directory and the operation ID are the caller's. */
  readonly command: (run: { readonly data: string; readonly operationId: string }) => readonly [string, ...Array<string>]
  /** A session is stopped after this long. */
  readonly limitMs: number
  /** How long a session waits for the one slot before it is refused `graph_busy` (default `permitWaitMs`). */
  readonly waitMs?: number
  /** After `SIGTERM`, the wait before `SIGKILL`. */
  readonly graceMs: number
}

export const defaultInboxLaunch: InboxLaunch = {
  cwd: defaultGraphLaunch.cwd,
  mainPath: defaultGraphLaunch.mainPath,
  pythonPath: defaultGraphLaunch.pythonPath,
  command: ({ data, operationId }) => [
    "uv", "run", "--locked", "--no-sync", "--no-env-file", "python", "-B", "-m", "kos_graph", "mcp",
    "--data", data, "--log-level", "6", "--operation-id", operationId
  ],
  limitMs: 20_000,
  graceMs: 2_000
}

/** The longest a session waits for the one slot: a quarter of the page's 25 s, so a caller that finds the slot busy is answered in words. */
export const permitWaitMs = 5_000
/** The most standard output a session may write. */
export const outputLimit = 4 * 1024 * 1024
/** How long the kept count of pending entries stays fresh. */
export const countFreshMs = 30_000
/** Entries of the view that get their quotes; the page asks for the rest one by one. */
export const quotedEntries = 30
export const quotesPerEntry = 3
export const quoteLength = 400
/** The least a body of a tool's result may be called a protocol message by. */
const protocolVersion = "2025-06-18"

class ChildFailure {
  readonly reason: "spawn_failed" | "graph_timeout" | "protocol" | "exited" | "output_too_large" | "interrupted"
  readonly errorClass: string
  constructor(reason: ChildFailure["reason"], errorClass = "-") {
    this.reason = reason
    this.errorClass = errorClass
  }
}

const isFile = (path: string) => stat(path).then((entry) => entry.isFile(), () => false)

// ---- The child ----------------------------------------------------------------------------------------------------------

interface Conversation {
  readonly pid: number | undefined
  readonly ask: (tool: string, args: Record<string, unknown>) => Promise<ToolAnswer>
  readonly answered: () => number
  /** Stops the child's group now (`SIGTERM`, then `SIGKILL` after the grace): the request that asked is gone. */
  readonly abort: () => void
  /** Ends standard input, waits for the child (stopping it at the limit), and gives its exit status. */
  readonly close: () => Promise<number | null>
  readonly failure: () => ChildFailure | undefined
}

const converse = (launch: InboxLaunch, env: Record<string, string>, data: string, operationId: string,
  relay: (chunk: Buffer) => void): Conversation => {
  const [command, ...args] = launch.command({ data, operationId })
  let failure: ChildFailure | undefined
  const waiting = new Map<number, { resolve: (answer: ToolAnswer) => void; reject: (failure: ChildFailure) => void }>()
  let next = 1
  let answered = 0
  let bytes = 0
  let buffer = ""
  let exitCode: number | null = null
  let finished = false
  let child: ChildProcess | undefined
  const closed = new Promise<void>((resolve) => {
    try {
      child = spawn(command, args, { cwd: launch.cwd, detached: true, env, stdio: ["pipe", "pipe", "pipe"] })
    } catch {
      failure = new ChildFailure("spawn_failed", "SpawnError")
      finished = true
      resolve()
      return
    }
    child.once("error", (error) => {
      failure ??= new ChildFailure("spawn_failed", error.constructor.name)
      if (!finished) {
        finished = true
        resolve()
      }
    })
    child.once("close", (code) => {
      exitCode = code
      finished = true
      resolve()
    })
  })
  const fail = (reason: ChildFailure) => {
    failure ??= reason
    for (const each of waiting.values()) each.reject(failure)
    waiting.clear()
  }
  const killGroup = () => {
    if (child?.pid === undefined || finished) return
    try { process.kill(-child.pid, "SIGTERM") } catch { /* the group is gone */ }
    setTimeout(() => {
      if (child?.pid === undefined) return
      try { process.kill(-child.pid, "SIGKILL") } catch { /* the group is gone */ }
    }, launch.graceMs).unref()
  }
  const limit = setTimeout(() => {
    fail(new ChildFailure("graph_timeout"))
    killGroup()
  }, launch.limitMs)
  void closed.then(() => {
    clearTimeout(limit)
    // A child that ended with an ask unanswered is a failure; one that answered everything is not.
    if (waiting.size > 0) fail(new ChildFailure("exited"))
  })
  child?.stderr?.on("data", (chunk: Buffer) => relay(chunk))
  child?.stdin?.on("error", () => undefined)
  child?.stdout?.on("data", (chunk: Buffer) => {
    bytes += chunk.length
    if (bytes > outputLimit) {
      fail(new ChildFailure("output_too_large"))
      killGroup()
      return
    }
    buffer += chunk.toString("utf8")
    const lines = buffer.split("\n")
    buffer = lines.pop() ?? ""
    for (const line of lines) {
      if (line.trim() === "") continue
      let message: unknown
      try { message = JSON.parse(line) } catch { fail(new ChildFailure("protocol")); killGroup(); return }
      if (message === null || typeof message !== "object" || (message as { jsonrpc?: unknown }).jsonrpc !== "2.0") {
        fail(new ChildFailure("protocol")); killGroup(); return
      }
      const reply = message as { id?: unknown; result?: { structuredContent?: unknown; isError?: unknown }; error?: unknown }
      if (reply.id === 0) continue
      const pending = typeof reply.id === "number" ? waiting.get(reply.id) : undefined
      if (pending === undefined) { fail(new ChildFailure("protocol")); killGroup(); return }
      waiting.delete(reply.id as number)
      const structured = reply.result?.structuredContent
      if (reply.error !== undefined || structured === null || typeof structured !== "object" || Array.isArray(structured)) {
        pending.reject(new ChildFailure("protocol"))
        failure ??= new ChildFailure("protocol")
        killGroup()
        return
      }
      answered += 1
      pending.resolve({ isError: reply.result?.isError === true, structured: structured as Record<string, unknown> })
    }
  })
  const send = (message: unknown) => { if (child?.stdin?.writable === true) child.stdin.write(JSON.stringify(message) + "\n") }
  send({ jsonrpc: "2.0", id: 0, method: "initialize", params: { protocolVersion, capabilities: {}, clientInfo: { name: "knowledge-os-server", version: "0" } } })
  send({ jsonrpc: "2.0", method: "notifications/initialized" })
  return {
    pid: child?.pid,
    abort: () => { fail(new ChildFailure("interrupted")); killGroup() },
    answered: () => answered,
    failure: () => failure,
    ask: (tool, toolArguments) => new Promise<ToolAnswer>((resolve, reject) => {
      if (failure !== undefined) return reject(failure)
      const id = next++
      waiting.set(id, { resolve, reject })
      send({ jsonrpc: "2.0", id, method: "tools/call", params: { name: tool, arguments: toolArguments } })
    }),
    close: async () => {
      if (child?.stdin?.writable === true) child.stdin.end()
      // The module ends at the end of its input; one that does not is stopped when the session's limit passes.
      await Promise.race([closed, delay(launch.graceMs).then(() => { killGroup() })])
      await closed
      return exitCode
    }
  }
}

// ---- What the module answers: the parts the views read ------------------------------------------------------------------

const ModuleEntry = Schema.Struct({
  entry: Schema.String, kind: Schema.String, level: Schema.String, parent: Schema.NullOr(Schema.String), name: Schema.String,
  forms: Schema.Array(Schema.String), definition: Schema.NullOr(Schema.String), origin: Schema.String, status: Schema.String,
  notes: Schema.Finite, instances: Schema.Finite, notes_ever: Schema.Finite, instances_ever: Schema.Finite, builtin: Schema.NullOr(Schema.String),
  merged_into: Schema.NullOr(Schema.String), release: Schema.NullOr(Schema.Unknown)
})
type ModuleEntry = typeof ModuleEntry.Type
const ModuleList = Schema.Struct({ entries: Schema.Array(ModuleEntry) })
const Endpoint = Schema.Struct({ name: Schema.NullOr(Schema.String), type: Schema.NullOr(Schema.String) })
const ModuleShow = Schema.Struct({
  entry: ModuleEntry,
  examples: Schema.Array(Schema.Struct({
    name: Schema.NullOr(Schema.String), quote: Schema.NullOr(Schema.String), earlier: Schema.Boolean,
    endpoints: Schema.optionalKey(Schema.Struct({ from: Endpoint, to: Endpoint }))
  })),
  similar: Schema.Array(Schema.Struct({ key: Schema.String, rule_hits: Schema.Finite, similarity: Schema.Finite }))
})
const TypeRow = Schema.Struct({ key: Schema.String, name: Schema.String, parent: Schema.String })
const ModuleRegistry = Schema.Struct({
  version: Schema.String,
  roots: Schema.Array(Schema.Struct({ ...TypeRow.fields, subtypes: Schema.Array(TypeRow) })),
  made_by_code: Schema.Array(Schema.String),
  link_classes: Schema.Array(Schema.Struct({
    key: Schema.String, name: Schema.String, domain: Schema.Array(Schema.String), range: Schema.Array(Schema.String)
  }))
})
const Count = Schema.Finite
const Spend = Schema.Struct({
  notes: Count, minutes: Schema.Finite, cost_usd: Schema.NullOr(Schema.Finite), from: Schema.String
})
const ModulePreview = Schema.Struct({
  digest: Schema.String,
  release: Schema.NullOr(Schema.Struct({
    number: Count, version: Schema.String, object_types: Count, link_classes: Count, widens: Count, aliases: Count, by_code: Count,
    entries: Schema.Array(Schema.Struct({
      kind: Schema.String, key: Schema.String, name: Schema.optionalKey(Schema.String), alias: Schema.optionalKey(Schema.String)
    }))
  })),
  from_draft: Schema.Struct({
    contents: Schema.Array(Schema.Unknown), objects_new: Count, objects_unsure: Count, objects_matched: Count, links: Count, dates: Count
  }),
  backfill: Schema.Struct({ notes: Count, calls: Count, minutes: Schema.Finite }),
  retype_pool: Count,
  spend: Schema.Struct({
    route: Schema.Literals(["direct", "harness"]),
    // The least that must be left of the apply's cap for a Harness pass to start (the module's pins); null on the direct route.
    min_left_usd: Schema.NullOr(Schema.Finite),
    backfill: Schema.Struct({ ...Spend.fields, calls: Count }),
    press: Schema.Struct({ ...Spend.fields, covers: Count })
  })
})
const decodeList = Schema.decodeUnknownOption(ModuleList)
const decodeShow = Schema.decodeUnknownOption(ModuleShow)
const decodeRegistry = Schema.decodeUnknownOption(ModuleRegistry)
const decodePreview = Schema.decodeUnknownOption(ModulePreview)

const cut = (text: string): string => {
  const points = [...text]
  return points.length <= quoteLength ? text : points.slice(0, quoteLength - 1).join("") + "…"
}

const entryView = (
  entry: ModuleEntry, shown: typeof ModuleShow.Type | undefined, names: ReadonlyMap<string, string>
): EntryView => ({
  entry: entry.entry, kind: entry.kind, level: entry.level, parent: entry.parent, name: entry.name, definition: entry.definition,
  forms: entry.forms, origin: entry.origin, status: entry.status, notes: entry.notes, instances: entry.instances,
  notesEver: entry.notes_ever, instancesEver: entry.instances_ever, builtin: entry.builtin, mergedInto: entry.merged_into,
  quotes: shown === undefined ? null : shown.examples
    .filter((example) => example.quote !== null && example.quote !== "")
    .slice(0, quotesPerEntry)
    .map((example): Quote => ({
      text: cut(example.quote!), name: example.name, ...(example.earlier ? { earlier: true as const } : {}),
      ...(example.endpoints === undefined ? {} : { endpoints: example.endpoints })
    })),
  similar: shown === undefined ? null : shown.similar.map((each): Similar => ({
    key: each.key, name: names.get(each.key) ?? each.key, similarity: each.similarity, ruleHits: each.rule_hits
  }))
})

const registryView = (registry: typeof ModuleRegistry.Type): RegistryView => {
  const code = new Set(registry.made_by_code)
  return {
    version: registry.version,
    objectTypes: registry.roots.flatMap((root) => [root, ...root.subtypes]).filter((type) => !code.has(type.key))
      .map((type) => ({ key: type.key, name: type.name, parent: type.parent })),
    linkClasses: registry.link_classes.map((link) => ({ key: link.key, name: link.name, domain: link.domain, range: link.range }))
  }
}

/** The names a similar type may be given: every registry type and link class. */
const namesOf = (registry: typeof ModuleRegistry.Type): ReadonlyMap<string, string> => new Map([
  ...registry.roots.flatMap((root) => [root, ...root.subtypes]).map((type) => [type.key, type.name] as const),
  ...registry.link_classes.map((link) => [link.key, link.name] as const)
])

/** The open release: accepted, or merged into a registry type, and not yet applied. */
const openRelease = (entries: ReadonlyArray<ModuleEntry>) =>
  entries.filter((entry) => entry.release === null)
    .filter((entry) => entry.status === "accepted" || entry.status === "merged" && !String(entry.merged_into).startsWith("P-")).length

export interface GraphInboxDeps {
  readonly disabled?: boolean
  /** The data directory, as a real path. */
  readonly dataDir: string
  /** `GRAPH_DATA_DIR` as set, or "" for the default `<DATA_DIR>/graph`. */
  readonly graphDataDir: string
  /** The graph run's status, for `graph_busy` and the route. */
  readonly status: Effect.Effect<GraphStatus>
  /** Starts the graph run (`GraphRun.start`), for the apply. */
  readonly start: (operationId: string, job: StartJob) => Effect.Effect<void, { readonly reason: string; readonly running?: string }>
  readonly launch?: InboxLaunch
  readonly env?: NodeJS.ProcessEnv
  /** The workspace the inbox belongs to: every line of a session and of its child's relay names it (SPEC-102). */
  readonly workspace?: string
}

export const make = Effect.fnUntraced(function*(deps: GraphInboxDeps): Effect.fn.Return<GraphInbox["Service"], never, Scope.Scope> {
  const launch = deps.launch ?? defaultInboxLaunch
  const graphDir = deps.graphDataDir === "" ? join(deps.dataDir, "graph") : deps.graphDataDir
  const lock = Semaphore.makeUnsafe(1)
  let counted: { readonly pending: number; readonly at: number; readonly marker: string } | undefined
  const log = traceFor(deps.workspace)
  const trace = (block: string, fields: TraceFields, importance: number) => Effect.sync(() => log("GraphInbox", block, fields, importance))
  const markerOf = (status: GraphStatus) => `${status.last?.operationId ?? "-"}|${status.running?.operationId ?? "-"}`

  // Judged without spawning, the first that fails.
  const unavailable = Effect.promise(async (): Promise<string | undefined> => {
    if (deps.disabled) return "pipeline_disabled"
    if (!(await isFile(launch.mainPath))) return "module_missing"
    if (!isAbsolute(graphDir)) return "graph_data_dir_not_absolute"
    if (!(await isFile(join(graphDir, "graph.sqlite")))) return "graph_not_set_up"
    return undefined
  })

  // The one slot. The wait for it is bounded: a caller with a limit of its own is told `graph_busy` rather than left to time out. The slot is
  // taken only by `withPermitsIfAvailable`, which takes it and registers its release in one uninterruptible step, so an interruption
  // (the client went away) can never leave it taken; the wait itself is a poll, which is safe to interrupt at any point.
  const permitPollMs = 25
  const refuseBusy = (options: SessionOptions) =>
    trace("GRAPH_INBOX_REFUSED", {
      operation_id: options.operationId, channel: options.channel, tool: "-", reason: "graph_busy", entry: "-"
    }, 9).pipe(Effect.andThen(Effect.fail(new GraphInboxRefused({ reason: "graph_busy" }))))

  const inSlot = <A, E>(options: SessionOptions, script: (ask: Ask) => Effect.Effect<A, E>) =>
    Effect.gen(function*() {
      const why = options.writes && updatePaused() ? "update_in_progress" : yield* unavailable
      if (why !== undefined) {
        yield* trace("GRAPH_INBOX_REFUSED", { operation_id: options.operationId, channel: options.channel, tool: "-", reason: why, entry: "-" }, 9)
        return yield* new GraphInboxRefused({ reason: why })
      }
      if (options.writes && (yield* deps.status).running !== undefined) {
        yield* trace("GRAPH_INBOX_REFUSED", { operation_id: options.operationId, channel: options.channel, tool: "-", reason: "graph_busy", entry: "-" }, 9)
        return yield* new GraphInboxRefused({ reason: "graph_busy" })
      }
      const started = yield* Clock.currentTimeMillis
      const real = { ...(deps.env ?? process.env) }
      const { env } = graphEnvironment(real, { pythonPath: launch.pythonPath, configPath: join(deps.dataDir, "models.toml"), harness: false })
      const relay = pipelineStderr(randomBytes(32).toString("hex"), (fn, block, fields, importance) => log(fn, block, fields, importance),
        new Set(), { operationId: options.operationId, classify: graphFields(new Set()) })
      let failed: GraphInboxFailed | undefined
      let shaped = false
      let lastTool = "-"
      // The child is a scoped resource: whatever ends the session (the script's end, a failure, the caller's interruption) releases it, kills
      // it when it is the caller that went away, and logs the end of the session.
      return yield* Effect.acquireUseRelease(
        Effect.sync(() => converse(launch, env, graphDir, options.operationId, relay)),
        (child) => Effect.gen(function*() {
          yield* trace("GRAPH_INBOX_SESSION_STARTED", {
            operation_id: options.operationId, channel: options.channel, calls: options.calls ?? "-", launcher_pid: child.pid
          }, 6)
          const asking = (tool: string, args: Record<string, unknown>) => Effect.gen(function*() {
            lastTool = tool
            const at = yield* Clock.currentTimeMillis
            const answer = yield* Effect.tryPromise({ try: () => child.ask(tool, args), catch: (error) => error as ChildFailure }).pipe(
              Effect.catch((failure) => {
                failed = new GraphInboxFailed({ reason: failure.reason === "graph_timeout" ? "graph_timeout" : "graph_failed" })
                return Effect.fail(failed)
              })
            )
            // A writing call that lost the store's lock to a command typed in a shell: the run's own words.
            const busy = answer.isError && writingTools.has(tool) && answer.structured["reason"] === "in_use"
            const given: ToolAnswer = busy ? { isError: true, structured: { reason: "graph_busy" } } : answer
            // Only identifiers and codes reach the log: an agent's free text in `entry` (a name, a quote) is `-`.
            const reason = loggedReason(given.structured["reason"])
            const entry = loggedEntry(typeof given.structured["entry"] === "string" ? given.structured["entry"] : args["entry"])
            const ms = (yield* Clock.currentTimeMillis) - at
            yield* trace("GRAPH_INBOX_CALLED", {
              operation_id: options.operationId, channel: options.channel, tool, outcome: given.isError ? "refused" : "done", reason, entry, ms
            }, 7)
            if (given.isError) yield* trace("GRAPH_INBOX_REFUSED", { operation_id: options.operationId, channel: options.channel, tool, reason, entry }, 9)
            return given
          })
          const ask: Ask = Object.assign(asking, {
            read: <T>(tool: string, decoded: Option.Option<T>) => Option.isSome(decoded)
              ? Effect.succeed(decoded.value)
              : Effect.suspend(() => {
                shaped = true
                lastTool = tool
                failed = new GraphInboxFailed({ reason: "graph_failed" })
                return Effect.fail(failed)
              })
          })
          return yield* script(ask)
        }),
        (child, exit) => Effect.gen(function*() {
          const interrupted = Exit.isFailure(exit) && Cause.hasInterrupts(exit.cause)
          if (interrupted) child.abort()
          const code = yield* Effect.promise(() => child.close())
          const ms = (yield* Clock.currentTimeMillis) - started
          const failure = child.failure()
          const harmed = failed !== undefined || interrupted || failure !== undefined && Exit.isFailure(exit)
          yield* trace("GRAPH_INBOX_SESSION_FINISHED", {
            operation_id: options.operationId, channel: options.channel, outcome: harmed ? "failed" : "done",
            calls_answered: child.answered(), exit_code: code, ms
          }, 8)
          if (harmed) {
            yield* trace("GRAPH_INBOX_FAILED", {
              operation_id: options.operationId, channel: options.channel, tool: lastTool,
              reason: interrupted ? "interrupted" : shaped ? "answer_shape" : failure?.reason ?? "exited",
              exit_code: code, error_class: failure?.errorClass ?? "-"
            }, 10)
          }
          // Whatever a writing session did, the kept count is no longer to be trusted.
          if (options.writes) counted = undefined
        })
      )
    })

  const session = <A, E>(options: SessionOptions, script: (ask: Ask) => Effect.Effect<A, E>) =>
    Effect.gen(function*() {
      const deadline = (yield* Clock.currentTimeMillis) + (launch.waitMs ?? permitWaitMs)
      const attempt = lock.withPermitsIfAvailable(1)(inSlot(options, script))
      while (true) {
        const taken = yield* attempt
        if (Option.isSome(taken)) return taken.value
        if ((yield* Clock.currentTimeMillis) >= deadline) return yield* refuseBusy(options)
        yield* Effect.sleep(permitPollMs)
      }
    })

  const call: GraphInbox["Service"]["call"] = (tool, args, options) =>
    session({ ...options, writes: writingTools.has(tool), calls: 1 }, (ask) => ask(tool, args)).pipe(
      // A decision of the app's MCP is logged as the page's is (identifiers and codes only).
      Effect.tap((answer) => !answer.isError && decisionTools.has(tool)
        ? trace("GRAPH_INBOX_DECIDED", {
          operation_id: options.operationId, channel: options.channel, entry: loggedEntry(args["entry"]), action: tool.slice("inbox_".length),
          status: loggedReason(answer.structured["status"]), open_release: "-"
        }, 9)
        : Effect.void)
    )

  // ---- the views ------------------------------------------------------------------------------------------------------

  const readable = <A, E>(operationId: string, script: (ask: Ask) => Effect.Effect<A, E>, options: Partial<SessionOptions> = {}) =>
    session({ channel: "web", operationId, writes: false, ...options }, script).pipe(
      Effect.map((value) => ({ ok: true as const, value })),
      // The module could not be asked: the reading is unavailable. `graph_busy` here is the wait for the one slot running out; it is told as such.
      // A plain predicate, not a type guard: a guard would drop `GraphInboxRefused` from the error type although `graph_busy` still passes,
      // and `catchIf` keeps the original cause of what it does not handle.
      Effect.catchIf(
        (error) => error instanceof GraphInboxRefused && error.reason !== "graph_busy",
        (error) => Effect.succeed({ ok: false as const, reason: (error as GraphInboxRefused).reason })
      )
    )

  const view = Effect.fn("GraphInbox.view")(function*(operationId: string) {
    const answered = yield* readable(operationId, (ask) => Effect.gen(function*() {
      const listed = yield* ask("inbox_list", { status: ["pending", "deferred", "accepted", "merged"] })
      const registry = yield* ask("registry_show", {})
      const list = yield* ask.read("inbox_list", decodeList(listed.structured))
      const reg = yield* ask.read("registry_show", decodeRegistry(registry.structured))
      const names = namesOf(reg)
      const open = list.entries.filter((entry) => entry.status !== "merged" || !entry.merged_into?.startsWith("P-"))
      const firstPending = list.entries.filter((entry) => entry.status === "pending")
        .sort((a, b) => b.notes - a.notes || b.notes_ever - a.notes_ever || (a.entry < b.entry ? -1 : 1)).slice(0, quotedEntries)
      const shown = new Map<string, typeof ModuleShow.Type>()
      for (const entry of firstPending) {
        const answer = yield* ask("inbox_show", { entry: entry.entry, examples: quotesPerEntry })
        shown.set(entry.entry, yield* ask.read("inbox_show", decodeShow(answer.structured)))
      }
      return { list, open, reg, names, shown }
    }))
    if (!answered.ok) return { available: false as const, reason: answered.reason }
    const { list, open, reg, names, shown } = answered.value
    const status = yield* deps.status
    const pending = list.entries.filter((entry) => entry.status === "pending").length
    const now = yield* Clock.currentTimeMillis
    counted = { pending, at: now, marker: markerOf(status) }
    const count = (name: string) => list.entries.filter((entry) => entry.status === name).length
    return {
      available: true as const,
      counts: {
        pending, deferred: count("deferred"), accepted: count("accepted"),
        mergedIntoType: list.entries.filter((entry) => entry.status === "merged" && !entry.merged_into?.startsWith("P-")).length
      },
      entries: open.map((entry) => entryView(entry, shown.get(entry.entry), names)),
      registry: registryView(reg),
      running: status.running?.job ?? null
    } satisfies InboxView
  })

  const entry = Effect.fn("GraphInbox.entry")(function*(operationId: string, id: string) {
    const answered = yield* readable(operationId, (ask) => Effect.gen(function*() {
      const shown = yield* ask("inbox_show", { entry: id, examples: quotesPerEntry })
      if (shown.isError) return undefined
      const registry = yield* ask("registry_show", {})
      return { shown: yield* ask.read("inbox_show", decodeShow(shown.structured)), reg: yield* ask.read("registry_show", decodeRegistry(registry.structured)) }
    }))
    if (!answered.ok) return { available: false as const, reason: answered.reason }
    if (answered.value === undefined) return { missing: true as const }
    return { available: true as const, entry: entryView(answered.value.shown.entry, answered.value.shown, namesOf(answered.value.reg)) }
  })

  const summary = Effect.fn("GraphInbox.summary")(function*(operationId: string) {
    const why = yield* unavailable
    if (why !== undefined) return { available: false as const, reason: why }
    const status = yield* deps.status
    const now = yield* Clock.currentTimeMillis
    if (counted !== undefined && now - counted.at < countFreshMs && counted.marker === markerOf(status)) {
      return { available: true as const, pending: counted.pending }
    }
    const answered = yield* readable(operationId, (ask) => Effect.gen(function*() {
      const listed = yield* ask("inbox_list", { status: ["pending"] })
      return (yield* ask.read("inbox_list", decodeList(listed.structured))).entries.length
    }))
    if (!answered.ok) return { available: false as const, reason: answered.reason }
    counted = { pending: answered.value, at: yield* Clock.currentTimeMillis, marker: markerOf(status) }
    return { available: true as const, pending: answered.value }
  })

  const decide = Effect.fn("GraphInbox.decide")(function*(operationId: string, decision: Decision, by: string, channel: Channel) {
    const tool = `inbox_${decision.action}`
    const args: Record<string, unknown> = {
      entry: decision.entry, by,
      basis: decision.basis !== undefined && decision.basis !== "" ? decision.basis : fixedBasis(decision),
      ...(decision.name === undefined ? {} : { name: decision.name }),
      ...(decision.definition === undefined ? {} : { definition: decision.definition }),
      ...(decision.into === undefined ? {} : { into: decision.into })
    }
    const result = yield* session({ channel, operationId, writes: true, calls: 2 }, (ask) => Effect.gen(function*() {
      const answer = yield* ask(tool, args)
      if (answer.isError) return { ok: false as const, refusal: refusalOf(answer.structured) } satisfies DecisionResult
      const status = typeof answer.structured["status"] === "string" ? answer.structured["status"] : "-"
      // `open_release` is only in accept's and merge's answers: the same session reads the open release's size. The decision is written by now,
      // so a read that fails is not the decision's failure: the answer says the size is stale (and the session's end is logged as failed).
      const size = yield* ask("inbox_list", { status: ["accepted", "merged"] }).pipe(
        Effect.flatMap((listed) => ask.read("inbox_list", decodeList(listed.structured))),
        Effect.map((list) => openRelease(list.entries)),
        Effect.catchIf((error): error is GraphInboxFailed => error instanceof GraphInboxFailed, () => Effect.succeed(null))
      )
      return size === null
        ? { ok: true as const, entry: decision.entry, status, openRelease: null, summaryStale: true as const } satisfies DecisionResult
        : { ok: true as const, entry: decision.entry, status, openRelease: size } satisfies DecisionResult
    }))
    if (result.ok) {
      yield* trace("GRAPH_INBOX_DECIDED", {
        operation_id: operationId, channel, entry: loggedEntry(result.entry), action: decision.action, status: loggedReason(result.status),
        open_release: result.openRelease ?? "-"
      }, 9)
    }
    return result
  })

  const preview = Effect.fn("GraphInbox.preview")(function*(operationId: string, channel: Channel) {
    const status = yield* deps.status
    // A route the server does not know yet (the pipeline is off or not ready) is not guessed: the module takes the route of the latest done full run.
    const route = status.route ?? "auto"
    const answered = yield* readable(operationId, (ask) => Effect.gen(function*() {
      const answer = yield* ask("types_preview", { route })
      return yield* ask.read("types_preview", decodePreview(answer.structured))
    }), { channel, calls: 1 })
    if (!answered.ok) return { available: false as const, reason: answered.reason }
    const p = answered.value
    const price = (spend: { readonly cost_usd: number | null; readonly from: string }) => ({ costUsd: spend.cost_usd, costFrom: spend.from })
    const result: PriceView = {
      available: true,
      digest: p.digest,
      route: p.spend.route,
      ...(status.spendCap === undefined || route !== "harness" ? {} : {
        spendCap: status.spendCap, ...(p.spend.min_left_usd === null ? {} : { minLeftUsd: p.spend.min_left_usd })
      }),
      release: p.release === null ? null : {
        number: p.release.number, version: p.release.version, objectTypes: p.release.object_types, linkClasses: p.release.link_classes,
        widens: p.release.widens, aliases: p.release.aliases, byCode: p.release.by_code,
        entries: p.release.entries.map((each) => ({
          kind: each.kind, key: each.key, ...(each.name === undefined ? {} : { name: each.name }), ...(each.alias === undefined ? {} : { alias: each.alias })
        }))
      },
      fill: {
        contents: p.from_draft.contents.length, objectsNew: p.from_draft.objects_new, objectsUnsure: p.from_draft.objects_unsure,
        objectsMatched: p.from_draft.objects_matched, links: p.from_draft.links, dates: p.from_draft.dates
      },
      backfill: {
        notes: p.backfill.notes, calls: p.backfill.calls, minutes: p.backfill.minutes, ...price(p.spend.backfill)
      },
      press: { notes: p.spend.press.notes, covers: p.spend.press.covers, minutes: p.spend.press.minutes, ...price(p.spend.press) },
      retypePool: p.retype_pool,
      nothingToApply: p.release === null && p.from_draft.contents.length === 0 && p.backfill.notes === 0
    }
    yield* trace("GRAPH_TYPES_PREVIEWED", {
      operation_id: operationId, channel, release: p.release?.number ?? "-", backfill_notes: p.backfill.notes, calls: p.backfill.calls,
      press_notes: p.spend.press.notes, digest: p.digest.slice(0, 16)
    }, 8)
    return result
  })

  const refusedApply = (operationId: string, reason: string, way: ApplyWay, running?: string) =>
    Effect.gen(function*() {
      yield* trace("GRAPH_TYPES_APPLY_REFUSED", { operation_id: operationId, reason, way }, 9)
      return yield* new GraphInboxRefused({ reason, ...(running === undefined ? {} : { operationId: running }) })
    })

  // The checks that stand before the run: a run in hand is answered first, as the button's press is (neither the preview nor the digest
  // matters then); then the price is read again, because the digest the person saw must be what the module would apply now.
  const check = (operationId: string, input: ApplyInput, channel: Channel) => Effect.gen(function*() {
    const running = (yield* deps.status).running
    if (running !== undefined) return yield* refusedApply(operationId, "already_running", input.way, running.operationId)
    // The wait for the graph's one slot ran out on the apply's own preview: the apply's refusal is logged on its own event.
    const fresh = yield* preview(operationId, channel).pipe(
      Effect.catchIf((error): error is GraphInboxRefused => error instanceof GraphInboxRefused && error.reason === "graph_busy",
        () => refusedApply(operationId, "graph_busy", input.way))
    )
    if (!fresh.available) return yield* refusedApply(operationId, fresh.reason, input.way)
    if (fresh.digest !== input.preview) return yield* refusedApply(operationId, "preview_stale", input.way)
    if (fresh.nothingToApply) return yield* refusedApply(operationId, "nothing_to_apply", input.way)
    if (input.way === "backfill" && (input.maxCalls ?? 0) < fresh.backfill.calls) return yield* refusedApply(operationId, "backfill_over_limit", input.way)
    return fresh
  })

  /** What the person is shown and agrees to: the way's calls and price and the cap. A different one after the answer is not what was agreed. */
  const priceOf = (fresh: PriceView, way: ApplyWay) =>
    way === "backfill" ? `${fresh.backfill.calls}|${fresh.backfill.costUsd ?? "-"}|${fresh.spendCap ?? "-"}` : "free"

  const apply = Effect.fn("GraphInbox.apply")(function*(operationId: string, input: ApplyInput, by: string, channel: Channel, person?: AskPerson) {
    const fresh = yield* check(operationId, input, channel)
    if (person !== undefined) {
      // The cap is below what one pass needs: no note would be read, so the person is not asked to agree to a re-read.
      if (input.way === "backfill" && fresh.spendCap !== undefined && (fresh.minLeftUsd ?? 0) > 0 && fresh.spendCap < (fresh.minLeftUsd ?? 0)) {
        return yield* refusedApply(operationId, "cap_too_small", input.way)
      }
      yield* trace("GRAPH_TYPES_APPLY_ASKED", {
        operation_id: operationId, channel, way: input.way, release: fresh.release?.number ?? "-", backfill_notes: fresh.backfill.notes,
        calls: fresh.backfill.calls, cost_usd: fresh.backfill.costUsd ?? "-"
      }, 8)
      const answer = yield* person(fresh)
      yield* trace("GRAPH_TYPES_APPLY_ANSWERED", { operation_id: operationId, channel, way: input.way, answer }, 8)
      if (answer === "declined") return yield* refusedApply(operationId, "person_declined", input.way)
      if (answer === "not_asked") return yield* refusedApply(operationId, "person_not_asked", input.way)
      // The person took their time: what they agreed to must still be what would run.
      const again = yield* check(operationId, input, channel)
      if (priceOf(again, input.way) !== priceOf(fresh, input.way)) return yield* refusedApply(operationId, "preview_stale", input.way)
    }
    const basis = input.basis !== undefined && input.basis !== ""
      ? input.basis
      : input.way === "backfill" ? "Applied on the Inbox page with re-reading" : "Applied on the Inbox page without re-reading"
    yield* deps.start(operationId, {
      kind: "apply", preview: input.preview, way: input.way, by, basis, ...(input.maxCalls === undefined ? {} : { maxCalls: input.maxCalls })
    }).pipe(Effect.catch((refused) => refusedApply(operationId, refused.reason, input.way, refused.running)))
  })

  return GraphInbox.of({ session, call, view, entry, summary, decide, preview, apply })
})
