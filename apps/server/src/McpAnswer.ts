// The MCP tool `answer` (SPEC-091, DEC-367): a short answer written by one model call from the best passages the search
// found, every statement citing numbered passages with their place in the note, readable with `read_note`. The tool takes
// `search`'s input and runs the same search; `search` itself is unchanged.
//
// The module that writes the answer is the search child (Search.ts): it holds the key, the check and the day's spend. This file
// validates the call, checks the file IDs against the server's copy of the Lake, asks the child and shapes what it says. An
// answer that is not available on this instance (`not_configured`, `refused`) is a tool error that starts with its code, so an
// agent knows to use `search`; every other state is an answer, and a rejected, timed out, unavailable or failed one still carries
// the passages. Each call is one operation in the server's log, function `McpAnswer`; a line holds identifiers, counts, states
// and reason codes, never the query, a passage, a statement, a file name or an error's message.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Cause, Clock, Context, Effect, Schema } from "effect"
import { Tool, Toolkit } from "effect/ai"
import { randomUUID } from "node:crypto"
import { type Channel, SearchParameters, trimQuery } from "./McpSearch.ts"
import { reduceFileIds } from "./FileTrash.ts"
import { pipelineTrace, type TraceFields } from "./PipelineProcess.ts"
import { Engines, Search, type SearchApi, SearchState, type AnswerRequest } from "./Search.ts"

const trace = (block: string, fields: TraceFields, importance: number) =>
  Effect.sync(() => pipelineTrace("McpAnswer", block, fields, importance))

const errorClassOf = (cause: Cause.Cause<unknown>) => {
  const error = Cause.squash(cause)
  return error instanceof Error ? error.constructor.name : typeof error
}

// Read-only and not destructive; not idempotent (each call writes anew and spends); open world (the passages may go to a cloud model).
const writes = Context.make(Tool.Strict, true).pipe(
  Context.add(Tool.OpenWorld, true),
  Context.add(Tool.Readonly, true),
  Context.add(Tool.Destructive, false),
  Context.add(Tool.Idempotent, false)
)

// ---- Input -------------------------------------------------------------------------------------------------------

/**
 * `search`'s input and the switch of the graph (SPEC-105, SPEC-106): true also uses the graph's links; false and absent use the
 * passages alone, unless the instance has a router, which decides per question when `graph` is absent.
 */
export const AnswerParameters = Schema.Struct({
  ...SearchParameters.fields,
  graph: Schema.optionalKey(Schema.Boolean.annotate({
    description: "true: also use the graph's links of the people, tasks, projects, organisations and meetings the question names, " +
      "each read from a passage the answer returns; false: the passages alone; absent: the passages alone, unless this instance " +
      "has a router, which decides per question."
  }))
})
export type AnswerInput = typeof AnswerParameters.Type

/** The route's body: the tool's input and, when the page shows a search, the operation of that search (the child reuses its passages). */
export const AnswerRequestBody = Schema.Struct({
  ...AnswerParameters.fields,
  searchOperationId: Schema.optionalKey(
    Schema.String.check(Schema.isPattern(/^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/u))
  )
})

// ---- Output ------------------------------------------------------------------------------------------------------

const Count = Schema.Int
const ByteRange = Schema.Struct({ offset: Count, bytes: Count })

const reserved = "reserved: always null in this version"

/** The graph's object as the answer names it: its Lake ID, its name and its type's key. */
const ObjectRef = Schema.Struct({ objectId: Schema.String, name: Schema.String, type: Schema.String })

/** Reserved (SPEC-105): who wrote a source. Filled by a later version; `null` now. */
const Author = Schema.Struct({
  kind: Schema.Literals(["owner", "person", "agent"]),
  objectId: Schema.NullOr(Schema.String),
  name: Schema.NullOr(Schema.String)
})
const ReservedAuthor = Schema.NullOr(Author).annotate({ description: reserved })

export const AnswerPassage = Schema.Struct({
  n: Schema.Int.annotate({ description: "The passage's number, as the statements cite it: 1 to the number of passages." }),
  cited: Schema.Boolean.annotate({ description: "True when a kept statement cites it." }),
  contentId: Schema.String.annotate({ description: "The content the note was made from; read_note takes it as contentId." }),
  note: Schema.Struct({ contentId: Schema.String, epoch: Count }),
  unitId: Schema.String,
  anchor: Schema.NullOr(Schema.String),
  range: ByteRange.annotate({ description: "UTF-8 bytes of the note: read_note's offset, and the passage's size." }),
  fileIds: Schema.Array(Schema.String),
  kind: Schema.String,
  topic: Schema.NullOr(Schema.String),
  page: Schema.optionalKey(Schema.Struct({ first: Count, last: Count })),
  time: Schema.optionalKey(Schema.Struct({ startMs: Count, endMs: Count })),
  slide: Schema.optionalKey(Count),
  sheet: Schema.optionalKey(Schema.Struct({ number: Count, name: Schema.NullOr(Schema.String) })),
  context: Schema.String,
  text: Schema.String.annotate({ description: "The passage's text as search gives it, at most 800 characters." }),
  truncated: Schema.Boolean,
  sentBytes: Count.annotate({
    description: "`text` is only the first 800 characters. The model was given `sentBytes` bytes of the passage from its start, " +
      "all of it when `sentWhole`. A cited fragment may stand beyond `text`, so read the passage with `read_note` at `range`."
  }),
  sentWhole: Schema.Boolean.annotate({ description: "True when the model was given the whole text of the passage's unit." }),
  origin: Schema.Literals(["search", "graph"]).annotate({
    description: "search: a passage the search found. graph: a passage that holds a graph link's quote and was not among the search's; " +
      "it is numbered after the search passages and is not in the search's results."
  }),
  objects: Schema.Array(ObjectRef).annotate({
    description: "The graph's objects (Lake IDs) read from this passage, at most 12; empty when the graph is off or not read."
  }),
  author: ReservedAuthor
})

export const AnswerStates = Schema.Literals([
  "answered", "not_found", "rejected", "no_passages", "search_not_ready", "not_configured", "refused", "timed_out", "unavailable",
  "failed"
])

/** Reserved (SPEC-105): links between statements. Filled by a later version; `null` now. */
const ReservedLinks = Schema.NullOr(Schema.Array(Schema.Struct({
  kind: Schema.Literals(["grounds", "limits", "contradicts"]),
  to: Schema.String
}))).annotate({ description: reserved })

export const AnswerStatement = Schema.Struct({
  id: Schema.String.annotate({ description: "s1 to sN: the kept statements in order." }),
  text: Schema.String,
  cites: Schema.Array(Count),
  facts: Schema.Array(Count).annotate({
    description: "The numbers (graph.facts[].n) of the graph links the statement used; empty when none, or when the graph is off."
  }),
  kinds: Schema.Array(Schema.String).annotate({
    description: "The checked kinds the statement holds: decision, commitment, date, sum, assignee, attribution."
  }),
  check: Schema.Literals(["supported", "not_needed"]).annotate({
    description: "supported: checked against its cited passages by a second model call. not_needed: no checked kind in it."
  }),
  links: ReservedLinks
})

export const MeaningCheck = Schema.Struct({
  state: Schema.Literals([
    "done", "not_needed", "timed_out", "unavailable", "failed", "bad_answer", "daily_cap_reached", "no_time", "not_run"
  ]).annotate({
    description: "done: the check ran. not_needed: no kept statement holds a checked kind. not_run: no statement reached the check. " +
      "timed_out, unavailable, failed, bad_answer, daily_cap_reached, no_time: it could not run, and the statements of a checked kind " +
      "were removed."
  }),
  version: Schema.String,
  checkable: Count, supported: Count, overstated: Count, contradicted: Count, unsupported: Count, unchecked: Count
})

export const GraphFact = Schema.Struct({
  n: Count.annotate({ description: "The number the model saw (G1, G2, ...)." }),
  subject: ObjectRef,
  relation: Schema.String.annotate({ description: "The registry key, such as assigned_to." }),
  object: Schema.NullOr(ObjectRef).annotate({ description: "A link, or a value that is an object; null otherwise." }),
  value: Schema.NullOr(Schema.String).annotate({ description: "A member's key after the dot, a date, a number or a text; null when object is set." }),
  valueKind: Schema.Literals(["object", "member", "date", "number", "text"]),
  validFrom: Schema.NullOr(Schema.String),
  validTo: Schema.NullOr(Schema.String),
  timeKind: Schema.String,
  current: Schema.Boolean.annotate({
    description: "False when the link or value ended or was replaced: it is no longer the present state, and the answer says so."
  }),
  passage: Count.annotate({ description: "The number of the passage that holds the fact's quote." }),
  quote: Schema.String,
  assertion: Schema.String.annotate({ description: "The assertion's key in the graph store." }),
  origin: Schema.Literals(["model", "code"]),
  cited: Schema.Boolean.annotate({ description: "True when a kept statement lists it." }),
  author: ReservedAuthor
})

export const GraphState = Schema.Literals([
  "used", "none_found", "off", "not_read", "not_configured", "absent", "unreadable", "schema_mismatch", "empty", "timed_out", "too_large"
])

export const AnswerGraph = Schema.Struct({
  state: GraphState.annotate({
    description: "used: at least one link was sent. off: the graph was not used: the request, the router or the default said so. " +
      "not_read: the request asked for the graph and the answer stopped before the read. " +
      "The others: the graph could not be used this time and the answer is written from the passages alone."
  }),
  seeds: Schema.Struct({ named: Count, owner: Schema.Boolean, passages: Count }),
  objectsVisited: Count,
  facts: Schema.Array(GraphFact)
})

export const AnswerBody = Schema.Struct({
  state: AnswerStates.annotate({
    description: "answered: statements follow. not_found: the passages do not answer; missing says so. rejected: no statement could be shown: " +
      "see reason (all_statements_removed, wrong_language, no_statements). timed_out, unavailable, failed: the model gave no answer, the passages " +
      "are still here. no_passages and search_not_ready: there was nothing to write from."
  }),
  reason: Schema.optionalKey(Schema.String.annotate({
    description: "Why, when the state needs a word: for rejected, all_statements_removed, wrong_language or no_statements; for unavailable, " +
      "job_held (the model failed on an answer a moment ago, so this one was not asked); for failed, answer_cut (the model's reply was " +
      "cut short) or job_held; for refused, daily_cap_reached or the settings' own reason."
  })),
  statements: Schema.Array(AnswerStatement).annotate({
    description: "Kept statements only, plain text. Each cites the numbers of the passages that support it."
  }),
  missing: Schema.NullOr(Schema.String).annotate({ description: "One sentence naming what the passages do not say, when there is one." }),
  removed: Count.annotate({ description: "How many statements the checks removed because the passages did not support them (both checks)." }),
  removedMeaning: Count.annotate({
    description: "How many of `removed` the meaning check removed: their passages say otherwise or less (a decision, a date, a sum or a person)."
  }),
  meaningCheck: MeaningCheck,
  graph: AnswerGraph,
  passages: Schema.Array(AnswerPassage).annotate({ description: "The passages the answer was written from, numbered as the model saw them." }),
  passagesWithheld: Count,
  model: Schema.NullOr(Schema.Struct({
    provider: Schema.String, model: Schema.String, locality: Schema.Literals(["cloud", "local"])
  }))
})
type AnswerBody = typeof AnswerBody.Type

export const AnswerAnswer = Schema.Struct({
  operationId: Schema.String.annotate({ description: "This call's operation, in the server's log." }),
  searchOperationId: Schema.String.annotate({ description: "The search the passages came from." }),
  searchReused: Schema.Boolean,
  search: SearchState.annotate({ description: "Whether the search module is ready." }),
  index: Schema.Struct({
    notes: Count, units: Count,
    pendingNotes: Count.annotate({ description: "Notes the pipeline holds that are not indexed yet." }),
    pendingVectors: Count.annotate({ description: "Passages whose meaning is not indexed yet." }),
    complete: Schema.Boolean.annotate({ description: "True when nothing waits to be indexed. False means notes or their meaning were still being indexed when the passages were found, so the answer may miss what they hold; say so with the answer." })
  }),
  engines: Schema.optionalKey(Engines),
  answer: AnswerBody
})

export class AnswerRefused extends Schema.TaggedError<AnswerRefused>()("AnswerRefused", {
  message: Schema.String
}) {}

/** Why the answer function did not answer, for the route: `request` is a call the caller got wrong (`400`), `module` anything else (`502`). */
export class AnswerFailed extends Schema.TaggedError<AnswerFailed>()("AnswerFailed", {
  message: Schema.String,
  kind: Schema.Literals(["request", "module"])
}) {}

const AnswerTool = Tool.make("answer", {
  description: "Write a short answer to a question from the best passages the search finds, in the question's language, every " +
    "statement citing numbered passages. Each passage has its place in its note (range.offset, with the note's content ID as " +
    "noteContentId), which read_note reads in full. Nothing beyond the passages is said: when they do not answer, state is " +
    "not_found and missing says so. By default it uses the passages alone; graph: true also uses the graph's links of the people, tasks, " +
    "projects, organisations and meetings the question names, each read from a passage the answer returns, and a link that is no " +
    "longer current says so; with graph absent an instance that has a router decides per question. Decisions, commitments, dates, sums, " +
    "assignees and who said what are checked against the cited passages by a second model call, and a statement that fails " +
    "is removed (removedMeaning counts them). A model writes the answer, so check the cited passages. The answer needs a model " +
    "configured on this instance: when there is none, the call is refused with answer_not_configured, and search still works. " +
    "A file in the trash gives no passage, and its ID in filters.fileIds matches nothing. " +
    "For the passages themselves, or many of them, use search. Each call spends money, and the day's spend has a cap " +
    "(daily_cap_reached). index.complete false means notes or their meaning were still being indexed when the passages were found, " +
    "so the answer may miss what they hold; say so with the answer. It changes nothing in the notes.",
  parameters: AnswerParameters,
  success: AnswerAnswer,
  failure: AnswerRefused
}).annotateMerge(writes)

export const AnswerTools = Toolkit.make(AnswerTool)

// ---- Handler -----------------------------------------------------------------------------------------------------

const refusalText = (reason: "unknown_file" | "not_a_file", id: string) =>
  reason === "unknown_file"
    ? `No object has the ID ${id}.`
    : `${id} is an object but not a file, so no note was made from it.`

/** A state that says this instance has no answer to give: the tool reports it as an error, so an agent turns to `search`. */
const unavailableReasons = new Set(["not_configured", "refused"])

/** What the answers this file builds itself carry (SPEC-105, "Every new field is always there"): no graph read, no check. */
const noPassages = (graph: boolean | undefined): AnswerBody => ({
  state: "search_not_ready", statements: [], missing: null, removed: 0, removedMeaning: 0,
  meaningCheck: {
    state: "not_run", version: "c1", checkable: 0, supported: 0, overstated: 0, contradicted: 0, unsupported: 0, unchecked: 0
  },
  graph: { state: graph === true ? "not_read" : "off", seeds: { named: 0, owner: false, passages: 0 }, objectsVisited: 0, facts: [] },
  passages: [], passagesWithheld: 0, model: null
})

/**
 * The answer function: the one place an answer is made, called by the MCP tool and by `POST /notes/answer` (SearchRoutes.ts).
 * It takes the call's operation ID, the decoded request and the channel, and returns the answer or an `AnswerFailed`.
 * The call ends in exactly one event of function `McpAnswer`, with the channel.
 */
const answerNotes = (store: LakeStore["Service"], clock: Clock.Clock, search: SearchApi) =>
(operationId: string, input: AnswerInput, channel: Channel, searchOperationId?: string):
  Effect.Effect<typeof AnswerAnswer.Type, AnswerFailed> => Effect.gen(function*() {
  const started = yield* clock.currentTimeMillis
  const filters = input.filters ?? {}
  for (const [index, id] of (filters.fileIds ?? []).entries()) {
    const reason = store.run(Queries.object, id) === undefined
      ? "unknown_file" as const
      : store.run(Queries.file, id) === undefined ? "not_a_file" as const : undefined
    if (reason !== undefined) {
      yield* trace("MCP_ANSWER_REFUSED", { operation_id: operationId, channel, reason }, 9)
      return yield* new AnswerFailed({
        message: `${refusalText(reason, id)} It is filters.fileIds[${index}]. Nothing was answered. Operation ${operationId}.`,
        kind: "request"
      })
    }
  }
  // The files in the trash are dropped from `filters.fileIds` as `search` drops them, so a repeated request still equals the cached one.
  const reduced = reduceFileIds(store, filters)
  const request: AnswerRequest = {
    query: trimQuery(input.query), limit: input.limit ?? 8, unitsPerNote: input.unitsPerNote ?? 3,
    versions: input.versions ?? "current", filters: reduced.filters, searchOperationId,
    ...(input.graph === undefined ? {} : { graph: input.graph })
  }
  const graphState = input.graph === true ? "not_read" : "off"
  const queryChars = [...trimQuery(input.query)].length
  if (reduced.allTrashed && search.answer !== undefined) {
    // Every ID given is in the trash: nothing can be written from, and the child is not asked. An instance that cannot answer
    // at all keeps today's refusal, so the answer job's state is read first.
    const status = search.answerStatus === undefined ? undefined : yield* search.answerStatus
    if (status === undefined || status.state === "configured") {
      const progress = yield* search.progress
      yield* trace("MCP_ANSWER_READ", {
        operation_id: operationId, channel, query_chars: queryChars, in_trash: reduced.dropped, state: "no_passages",
        complete: progress.complete,
        passages: 0, kept: 0, removed: 0, graph: graphState, facts: 0, removed_meaning: 0, search_reused: false, elapsed_ms: (yield* clock.currentTimeMillis) - started
      }, 9)
      return {
        operationId, searchOperationId: operationId, searchReused: false, search: yield* search.state,
        index: { notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes, pendingVectors: progress.pendingVectors, complete: progress.complete },
        answer: { ...noPassages(input.graph), state: "no_passages" }
      } satisfies typeof AnswerAnswer.Type
    }
    if (status.state !== "starting") {
      const reason = status.state === "not_configured" ? "answer_not_configured" : (status.reason ?? "refused")
      const progress = yield* search.progress
      yield* trace("MCP_ANSWER_READ", {
        operation_id: operationId, channel, query_chars: queryChars, in_trash: reduced.dropped, state: status.state, reason,
        complete: progress.complete,
        passages: 0, kept: 0, removed: 0, graph: graphState, facts: 0, removed_meaning: 0, search_reused: false, elapsed_ms: (yield* clock.currentTimeMillis) - started
      }, 9)
      yield* trace("MCP_ANSWER_REFUSED", { operation_id: operationId, channel, reason }, 9)
      return {
        operationId, searchOperationId: operationId, searchReused: false, search: yield* search.state,
        index: { notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes, pendingVectors: progress.pendingVectors, complete: progress.complete },
        answer: { ...noPassages(input.graph), state: status.state, reason }
      } satisfies typeof AnswerAnswer.Type
    }
    // `starting`: the child is not up, and asking it gives today's answer.
  }
  const answered = search.answer === undefined
    ? { _tag: "Failure" as const, failure: { _tag: "Search/Unavailable" as const, state: { state: "down", reason: "not_provided" } as const } }
    : yield* search.answer(operationId, request).pipe(Effect.result)
  const progress = yield* search.progress
  if (answered._tag === "Failure") {
    const error = answered.failure
    if (error._tag === "Search/Unavailable") {
      yield* trace("MCP_ANSWER_READ", {
        operation_id: operationId, channel, query_chars: queryChars, in_trash: reduced.dropped, state: "search_not_ready", reason: error.state.state,
        complete: false,
        passages: 0, kept: 0, removed: 0, graph: graphState, facts: 0, removed_meaning: 0, search_reused: false, elapsed_ms: (yield* clock.currentTimeMillis) - started
      }, 9)
      return {
        operationId, searchOperationId: operationId, searchReused: false, search: error.state,
        index: { notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes, pendingVectors: progress.pendingVectors, complete: false },
        answer: noPassages(input.graph)
      } satisfies typeof AnswerAnswer.Type
    }
    yield* trace("MCP_ANSWER_FAILED", { operation_id: operationId, channel, reason: error.reason, error_class: error.errorClass }, 10)
    return yield* new AnswerFailed({ message: `The search module couldn't answer. Operation ${operationId}.`, kind: "module" })
  }
  const child = answered.success
  const body = yield* Schema.decodeUnknownEffect(AnswerBody)(child.answer).pipe(Effect.orDie)
  // The returned `index` and the log line agree: the server's progress, and the child's own pending passages, decide.
  const complete = progress.complete && (child.index?.pendingVectors ?? 0) === 0
  yield* trace("MCP_ANSWER_READ", {
    operation_id: operationId, channel, query_chars: queryChars, in_trash: reduced.dropped, state: body.state, reason: body.reason, complete, passages: body.passages.length,
    kept: body.statements.length, removed: body.removed, graph: body.graph.state, facts: body.graph.facts.length,
    removed_meaning: body.removedMeaning, search_reused: child.searchReused,
    elapsed_ms: (yield* clock.currentTimeMillis) - started
  }, 9)
  if (unavailableReasons.has(body.state)) {
    yield* trace("MCP_ANSWER_REFUSED", { operation_id: operationId, channel, reason: body.reason ?? body.state }, 9)
  }
  return {
    operationId,
    searchOperationId: child.searchOperationId,
    searchReused: child.searchReused,
    search: { state: "ready" },
    index: {
      notes: child.index?.notes ?? progress.notes, units: child.index?.units ?? progress.units, pendingNotes: progress.pendingNotes,
      pendingVectors: child.index?.pendingVectors ?? progress.pendingVectors, complete
    },
    ...(child.engines === undefined ? {} : { engines: child.engines }),
    answer: body
  } satisfies typeof AnswerAnswer.Type
}).pipe(
  Effect.catchCauseIf(Cause.hasDies, (cause) =>
    trace("MCP_ANSWER_FAILED", { operation_id: operationId, channel, reason: "unexpected", error_class: errorClassOf(cause) }, 10).pipe(
      Effect.andThen(Effect.fail(new AnswerFailed({
        message: `An error inside the server stopped the call. Operation ${operationId}.`, kind: "module"
      })))
    ))
)

/** The answer function bound to the services it reads, built once by a layer (the tool's, the route's). */
export const makeAnswer = Effect.gen(function*() {
  return answerNotes(yield* LakeStore, yield* Clock.Clock, yield* Search)
})

/** The message of a tool error for an answer this instance cannot give: its code first, then one plain sentence. */
export const unavailableMessage = (answer: AnswerBody, operationId: string) => {
  const code = answer.state === "not_configured" ? "answer_not_configured" : (answer.reason ?? "refused")
  const sentence = code === "daily_cap_reached"
    ? "The day's spend on answers is used up."
    : code === "answer_not_configured" ? "No model is set to write answers on this instance." : "The answer model is refused by this instance's settings."
  return `${code}. ${sentence} Use search for the passages. Operation ${operationId}.`
}

export const AnswerToolHandlers = AnswerTools.toLayer(Effect.gen(function*() {
  const answerFor = yield* makeAnswer
  return AnswerTools.of({
    answer: (input) => {
      const operationId = randomUUID()
      return answerFor(operationId, input, "mcp").pipe(
        Effect.mapError((failure) => new AnswerRefused({ message: failure.message })),
        Effect.filterOrFail(
          (answer) => !unavailableReasons.has(answer.answer.state),
          (answer) => new AnswerRefused({ message: unavailableMessage(answer.answer, operationId) })
        )
      )
    }
  })
}))
