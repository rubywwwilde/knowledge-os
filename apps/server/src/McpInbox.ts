// The MCP tools of the owner's inbox of proposed types (SPEC-101, DEC-076): the app's `/mcp` relays the graph module's inbox tools under the
// module's names and the module's input properties, and answers the module's `structuredContent` as it is, its `run_id` included.
//
// - A tool holds no inbox logic: it checks its input by the schema below, asks `GraphInbox` (one short-lived child of the module's own MCP
//   server, GraphInbox.ts) and returns the answer. A refusal is the tool's failure with `{reason, entry?, field?}`: the module's reason as it
//   gives it, `graph_busy` while a graph run is in hand, `update_in_progress` while an update can still be undone, or the reason the
//   module could not be asked.
// - `by`, who decides, is the server's and is never the agent's: `owner's agent (MCP: <client>)`, the name of the agent's access key, or
//   without one the client's name as it gave it in `initialize`. `basis`, the reason in the agent's words, is required on every writing
//   tool. `price_in`, `price_out` and `route` of the
//   module's `types_preview` are not offered: the server's route is the one `GraphRun` reports (`auto` when it reports none: the module then
//   takes the route of the store's latest done full run), and the price comes from the store's own runs.
// - `inbox_add` (a type of the owner's own) is not relayed; rejecting an entry of origin `code` needs the command line and is answered `lake_needed`.
// - `types_apply` is the only tool that can spend money, and only with `way: backfill`. The owner's word (2026-12-11): an agent may apply a
//   release, but only with the price shown and a question to the person first. So the server asks the person itself, by MCP elicitation, for
//   both ways: it reads a fresh preview (its digest must be the `preview` argument, else `preview_stale`), puts the way, the notes to re-read
//   and the estimated dollars into the question, and starts only on an explicit accept. A client that did not declare the elicitation
//   capability, or whose request fails, is refused `person_not_asked`; a decline or a cancel is `person_declined`. Nothing starts in any of
//   those. The tool is marked destructive and open world too. It starts the run through the same checks as `POST /graph/types/apply` and
//   answers at once; the run's end is read with `graph_run_status`.
//
// docs/mcp-schema.md describes the tools. A log line holds identifiers, counts and reason codes (GraphInbox.ts), never a name, a quote, `by`, a
// `basis` or the client's name.
import { Cause, Context, Effect, Exit, Option, Schema } from "effect"
import { McpSchema, McpServer, Tool, Toolkit } from "effect/ai"
import { randomUUID } from "node:crypto"
import { callerName } from "./Access.ts"
import { agentBy, type AskPerson, GraphInbox, GraphInboxFailed, GraphInboxRefused, type PersonAnswer, type PriceView, refusalOf } from "./GraphInbox.ts"
import { GraphRun } from "./GraphRun.ts"

export class InboxRefused extends Schema.TaggedError<InboxRefused>()("InboxRefused", {
  reason: Schema.String,
  entry: Schema.optionalKey(Schema.String),
  field: Schema.optionalKey(Schema.String),
  usedBy: Schema.optionalKey(Schema.Unknown),
  operationId: Schema.optionalKey(Schema.String)
}) {}

// What the module answers is its own: the answer is passed on whole.
const Answer = Schema.Record(Schema.String, Schema.Unknown)

const dependencies = [McpSchema.McpRequestContext]

// Strict tools refuse unknown input fields, so an agent can't believe it set something a tool ignores. The inbox is the owner's graph store, not the world.
const closed = Context.make(Tool.Strict, true).pipe(Context.add(Tool.OpenWorld, false))
const reads = closed.pipe(Context.add(Tool.Readonly, true), Context.add(Tool.Destructive, false), Context.add(Tool.Idempotent, true))
// A decision changes the inbox, adds nothing to the Lake, and `inbox_reopen` takes it back.
const decides = closed.pipe(Context.add(Tool.Destructive, false))
// The apply writes the Lake and may call the model, which costs money: a client asks the person before it.
const spends = Context.make(Tool.Strict, true).pipe(
  Context.add(Tool.OpenWorld, true), Context.add(Tool.Readonly, false), Context.add(Tool.Destructive, true), Context.add(Tool.Idempotent, false)
)

const Entry = Schema.String.annotate({ description: "The entry's ID, such as P-0001, from inbox_list." })
const Basis = Schema.String.check(Schema.isMinLength(1), Schema.isMaxLength(200)).annotate({
  description: "Why, in your words: 1 to 200 characters. It is recorded with the decision."
})
const Statuses = ["pending", "deferred", "accepted", "merged", "rejected", "applied"] as const
const Strings = Schema.Array(Schema.String)

const InboxList = Tool.make("inbox_list", {
  description: "List the entries of the owner's inbox of proposed types: the types and link types the graph's reading of the notes found " +
    "that the registry does not have yet. Each entry has its forms, definition, how many notes and instances it was seen in (notes and instances count the latest reading of each note; " +
    "notes_ever and instances_ever count any earlier reading too, each note by the latest reading that saw the entry), its status and, " +
    "when it was merged, into what (merged_into). builtin names the app's built-in type (thing, file, folder or text) that the entry's own name " +
    "meets, else null: things of that type come from the app itself, so such an entry is better rejected. Default: pending and accepted.",
  parameters: Schema.Struct({
    status: Schema.optionalKey(Schema.Array(Schema.Literals(Statuses)).annotate({ description: "Only entries of these statuses." }))
  }),
  success: Answer, failure: InboxRefused
}).annotateMerge(reads)

const InboxShow = Tool.make("inbox_show", {
  description: "One entry with its definitions as proposed, its notes, examples (quotes from the notes where the model saw it, one per note first) " +
    "and up to three similar registry types. An example with earlier: true comes from an earlier reading of its note (the entry has none in the " +
    "latest readings), and the note may have changed since; when instances is 0, notes and the examples come from earlier readings. " +
    "Read it before you decide.",
  parameters: Schema.Struct({
    entry: Entry,
    examples: Schema.optionalKey(Schema.Int.check(Schema.isBetween({ minimum: 1, maximum: 10 })).annotate({ description: "How many examples, 1 to 10. Default 5." }))
  }),
  success: Answer, failure: InboxRefused
}).annotateMerge(reads)

const InboxAccept = Tool.make("inbox_accept", {
  description: "Accept an entry as a type of the open release. Nothing is written to the Lake until types_apply. The fields may rename it " +
    "and give its key, parent, definition, aliases, domain and range; omit them to accept the entry as it was proposed.",
  parameters: Schema.Struct({
    entry: Entry, basis: Basis,
    name: Schema.optionalKey(Schema.String), key: Schema.optionalKey(Schema.String), parent: Schema.optionalKey(Schema.String),
    definition: Schema.optionalKey(Schema.String), aliases: Schema.optionalKey(Strings), domain: Schema.optionalKey(Strings),
    range: Schema.optionalKey(Strings)
  }),
  success: Answer, failure: InboxRefused, dependencies
}).annotateMerge(decides)

const InboxMerge = Tool.make("inbox_merge", {
  description: "Say an entry is the same as a registry type (its forms become that type's aliases; get the keys from registry_show) or as another " +
    "open entry. With inverse, a link entry whose instances run opposite to a registry link class is merged into it.",
  parameters: Schema.Struct({
    entry: Entry, into: Schema.String.annotate({ description: "A registry key, or another entry's ID." }), basis: Basis,
    inverse: Schema.optionalKey(Schema.Boolean)
  }),
  success: Answer, failure: InboxRefused, dependencies
}).annotateMerge(decides)

const decision = <const Name extends string>(name: Name, description: string) => Tool.make(name, {
  description,
  parameters: Schema.Struct({ entry: Entry, basis: Basis }),
  success: Answer, failure: InboxRefused, dependencies
}).annotateMerge(decides)

const InboxDefer = decision("inbox_defer", "Leave an entry out of the default list; it still gathers instances. inbox_reopen brings it back.")
const InboxReject = decision("inbox_reject", "Reject an entry: the model is told not to propose it again. inbox_reopen takes it back. " +
  "An entry the graph itself proposed (origin code) can't be rejected here: it is answered lake_needed.")
const InboxReopen = decision("inbox_reopen", "Put a deferred, accepted, rejected or type-merged entry back to pending.")

const RegistryShow = Tool.make("registry_show", {
  description: "The composed registry of the graph: its types with their subtypes, link classes with domain and range, and the files and releases " +
    "it comes from. The keys here are the targets of inbox_merge.",
  parameters: Schema.Struct({ format: Schema.optionalKey(Schema.Literal("json")) }),
  success: Answer, failure: InboxRefused
}).annotateMerge(reads)

const TypesPreview = Tool.make("types_preview", {
  description: "What applying the open release would do, with no model call and nothing written: the release (its entries), the fill from what was " +
    "already read, the backfill (the notes that miss the new types), the price (spend: the backfill's and the next graph update's, in dollars, from this " +
    "graph's own earlier runs; cost_usd is null when there is none to go by) and the digest types_apply needs.",
  parameters: Tool.EmptyParams,
  success: Answer, failure: InboxRefused
}).annotateMerge(reads)

const TypesApply = Tool.make("types_apply", {
  description: "Apply the open release: write its types to the registry and fill the graph from what was already read (free), and, with way " +
    "backfill, read again each note that misses the new types, which calls the model and SPENDS MONEY. Call types_preview first and pass its " +
    "digest as preview: the server reads a fresh preview, and one whose digest differs (the release, the fill or the notes to re-read changed) " +
    "is refused (preview_stale). The server then asks the PERSON itself whether to apply, naming the way, the notes to re-read and the " +
    "estimated price, and starts only if the person accepts: a person who declines or cancels gives person_declined, and a client that cannot " +
    "ask (it did not declare elicitation, or the question failed) gives person_not_asked; nothing starts in either. Your own go-ahead does not " +
    "stand for the person's answer. If the price changed while the person was deciding, preview_stale. The call starts the run and answers " +
    "at once with its operationId; graph_run_status shows its end. Decisions wait while it runs.",
  parameters: Schema.Struct({
    preview: Schema.String.check(Schema.isPattern(/^[0-9a-f]{64}$/u)).annotate({ description: "The digest types_preview gave: 64 lowercase hexadecimal digits." }),
    way: Schema.Literals(["no_backfill", "backfill"]).annotate({ description: "no_backfill is free; backfill re-reads notes and spends money." }),
    maxCalls: Schema.optionalKey(Schema.Int.check(Schema.isGreaterThanOrEqualTo(1)).annotate({
      description: "With backfill: the most notes to re-read; at least the preview's backfill calls. Refused with no_backfill."
    })),
    basis: Basis
  }),
  success: Schema.Struct({ operationId: Schema.String }), failure: InboxRefused, dependencies
}).annotateMerge(spends)

const GraphRunStatus = Tool.make("graph_run_status", {
  description: "Whether the graph can be updated or applied now, the run in hand (its job, phase and counts) and the last finished run with its outcome. " +
    "For a process, use last.outcome even if exitCode is zero. counts.notes includes done, unchanged, skipped and notDone. " +
    "skippedReasons explains skips. counts.deferred is the subset awaiting finalization and is absent when unknown. " +
    "notStarted is separate. requestId identifies this read, which never starts a run.",
  parameters: Tool.EmptyParams,
  success: Answer, failure: InboxRefused
}).annotateMerge(reads)

export const InboxTools = Toolkit.make(
  InboxList, InboxShow, InboxAccept, InboxMerge, InboxDefer, InboxReject, InboxReopen, RegistryShow, TypesPreview, TypesApply, GraphRunStatus
)

// ---- Handlers -------------------------------------------------------------------------------------------------------------

const refused = (reason: string, more: Partial<{ entry: string; field: string; usedBy: unknown; operationId: string }> = {}) =>
  new InboxRefused({ reason, ...more })

/** The module's refusal as the tool's failure. */
const failureOf = (structured: Record<string, unknown>) => {
  const { reason, entry, field, usedBy, operationId } = refusalOf(structured)
  return refused(typeof reason === "string" ? reason : "unforeseen", {
    ...(typeof entry === "string" ? { entry } : {}), ...(typeof field === "string" ? { field } : {}),
    ...(usedBy === undefined ? {} : { usedBy }), ...(typeof operationId === "string" ? { operationId } : {})
  })
}

// ---- The question to the person -----------------------------------------------------------------------------------------------

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

const dollars = (value: number) => value <= 0 ? "$0.00" : value < 0.01 ? "less than $0.01" : `$${value.toFixed(2)}`

const aboutDollars = (value: number) => value > 0 && value < 0.01 ? dollars(value) : `about ${dollars(value)}`
const atMostDollars = (value: number) => value > 0 && value < 0.01 ? dollars(value) : `at most ${dollars(value)}`

/** What the cap of the whole apply means for the notes: none read (below one pass's least), some left out (below the estimate), or no warning. */
export const capWarning = (fresh: PriceView): string => {
  const cap = fresh.spendCap
  if (cap === undefined) return ""
  const least = fresh.minLeftUsd ?? 0
  if (least > 0 && cap < least) return ` The limit (${dollars(cap)}) is too small to read any note again.`
  const cost = fresh.backfill.costUsd
  if (cost !== null && cost > cap - least) {
    const all = fresh.backfill.notes === 1 ? "the note is" : `all ${fresh.backfill.notes} notes are`
    return ` The limit (${dollars(cap)}) may stop the apply before ${all} read again.`
  }
  return ""
}

/** The question in plain words: the way, what will happen, the notes to re-read and the estimated price with its cap. */
export const questionOf = (fresh: PriceView, way: "no_backfill" | "backfill", maxCalls: number | undefined): string => {
  const types = fresh.release === null
    ? "No new types are added to your library"
    : `Version ${fresh.release.number} of your types is applied: ${plural(fresh.release.objectTypes, "new type", "new types")} and ${plural(fresh.release.linkClasses, "link type", "link types")} are added to your library`
  const filled = `, and the graph is filled from what was already read (${fresh.fill.objectsNew + fresh.fill.objectsUnsure + fresh.fill.objectsMatched} objects, ${fresh.fill.links} links)`
  if (way === "no_backfill") return `An agent asks to apply your inbox. ${types}${filled}. No notes are read again, so it costs nothing. Apply it?`
  const price = fresh.backfill.costUsd === null ? "the price is unknown (the graph has no earlier run to go by)" : aboutDollars(fresh.backfill.costUsd)
  // The cap is the whole apply's, all notes together; `capWarning` says when it is too small or may stop the apply early.
  const cap = fresh.spendCap !== undefined ? `, ${atMostDollars(fresh.spendCap)} for this apply` : ""
  const short = capWarning(fresh)
  const limit = maxCalls === undefined ? "" : ` The agent allows at most ${plural(maxCalls, "note", "notes")}.`
  return `An agent asks to apply your inbox and read ${plural(fresh.backfill.notes, "note", "notes")} again with the model. ${types}${filled}. ` +
    `Re-reading ${plural(fresh.backfill.notes, "note", "notes")} takes about ${plural(Math.round(fresh.backfill.minutes), "minute", "minutes")}; ${price}${cap}.${short} This spends money.${limit} Apply it and re-read the notes?`
}

const Confirm = Schema.Struct({ confirm: Schema.Boolean.annotate({ description: "Yes: apply it at this price." }) })

/**
 * Puts the question to the client by MCP elicitation. Whatever is not a clear yes from a client that was asked is no.
 *
 * `McpServer.elicit` needs `McpServerClient`, which the server gives to a handler of an initialized client at run time (`McpServer.ts`,
 * `provideInvocationContext`) but which the toolkit's types do not strip as they do `McpRequestContext`: declared as a dependency it would leak
 * into every layer that serves the tools. So it is read as an optional service and provided to the question; with none, nobody can be asked.
 */
const askPerson = (request: McpSchema.McpRequestContext["Service"], input: { readonly way: "no_backfill" | "backfill"; readonly maxCalls?: number | undefined }): AskPerson =>
  Effect.fnUntraced(function*(fresh: PriceView) {
    // A client that declared no form-mode elicitation can't be asked; one that declared it as `{}` supports forms (the first revision's way).
    const capability = request.clientCapabilities.elicitation
    if (capability === undefined || (capability.form === undefined && capability.url !== undefined)) return "not_asked" as PersonAnswer
    const client = yield* Effect.serviceOption(McpSchema.McpServerClient)
    if (Option.isNone(client)) return "not_asked" as PersonAnswer
    const asked = McpServer.elicit({ message: questionOf(fresh, input.way, input.maxCalls), schema: Confirm }).pipe(
      Effect.provideService(McpSchema.McpServerClient, client.value)
    )
    const exit = yield* Effect.exit(asked)
    if (Exit.isSuccess(exit)) return (exit.value.confirm ? "accepted" : "declined") as PersonAnswer
    // A cancel interrupts the effect; a decline is a failure with no cause; a request that failed carries its cause.
    if (Cause.hasInterruptsOnly(exit.cause)) return "declined" as PersonAnswer
    const error = Cause.findErrorOption(exit.cause)
    return (Option.isSome(error) && error.value.cause === undefined ? "declined" : "not_asked") as PersonAnswer
  })

export const InboxToolHandlers = InboxTools.toLayer(Effect.gen(function*() {
  const inbox = yield* GraphInbox
  const graph = yield* GraphRun

  // The call through a session of its own; a refusal or a failure is the tool's failure.
  const relay = (tool: string, args: Record<string, unknown>) => Effect.suspend(() => {
    const operationId = randomUUID()
    return inbox.call(tool, args, { channel: "mcp", operationId }).pipe(
      Effect.catchIf((error): error is GraphInboxRefused => error instanceof GraphInboxRefused, (error) => Effect.fail(refused(error.reason))),
      Effect.catchIf((error): error is GraphInboxFailed => error instanceof GraphInboxFailed, (error) => Effect.fail(refused(error.reason))),
      Effect.flatMap((answer) => answer.isError ? Effect.fail(failureOf(answer.structured)) : Effect.succeed(answer.structured))
    )
  })
  const reading = (tool: string) => (args: Record<string, unknown>) => relay(tool, args)
  const writing = (tool: string) => (args: Record<string, unknown>) => Effect.gen(function*() {
    const request = yield* McpSchema.McpRequestContext
    return yield* relay(tool, { ...args, by: agentBy(yield* callerName(request.clientInfo?.name)) })
  })

  return InboxTools.of({
    inbox_list: reading("inbox_list"),
    inbox_show: reading("inbox_show"),
    inbox_accept: writing("inbox_accept"),
    inbox_merge: writing("inbox_merge"),
    inbox_defer: writing("inbox_defer"),
    inbox_reject: writing("inbox_reject"),
    inbox_reopen: writing("inbox_reopen"),
    registry_show: reading("registry_show"),
    types_preview: () => Effect.gen(function*() {
      // No route judged (the pipeline is off or not ready) is not `direct`: the module takes the route of the latest done full run.
      const route = (yield* graph.status).route ?? "auto"
      return yield* relay("types_preview", { route })
    }),
    types_apply: (input) => Effect.gen(function*() {
      const request = yield* McpSchema.McpRequestContext
      if (input.way === "no_backfill" && input.maxCalls !== undefined) return yield* refused("invalid_arguments", { field: "maxCalls" })
      if (input.way === "backfill" && input.maxCalls === undefined) return yield* refused("invalid_arguments", { field: "maxCalls" })
      const operationId = randomUUID()
      const by = agentBy(yield* callerName(request.clientInfo?.name))
      yield* inbox.apply(operationId, input, by, "mcp", askPerson(request, input)).pipe(
        Effect.catchIf((error): error is GraphInboxRefused => error instanceof GraphInboxRefused, (error) =>
          Effect.fail(refused(error.reason, error.operationId === undefined ? {} : { operationId: error.operationId }))),
        Effect.catchIf((error): error is GraphInboxFailed => error instanceof GraphInboxFailed, (error) => Effect.fail(refused(error.reason)))
      )
      return { operationId }
    }),
    graph_run_status: () => {
      const requestId = randomUUID()
      return graph.readStatus("mcp", requestId).pipe(Effect.map((status) => ({ ...status, requestId })))
    }
  })
}))
