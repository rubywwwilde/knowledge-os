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
import { type Channel, SearchParameters, type SearchInput, trimQuery } from "./McpSearch.ts"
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

export const AnswerParameters = SearchParameters
export type AnswerInput = SearchInput

/** The route's body: the tool's input and, when the page shows a search, the operation of that search (the child reuses its passages). */
export const AnswerRequestBody = Schema.Struct({
  ...SearchParameters.fields,
  searchOperationId: Schema.optionalKey(
    Schema.String.check(Schema.isPattern(/^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/u))
  )
})

// ---- Output ------------------------------------------------------------------------------------------------------

const Count = Schema.Int
const ByteRange = Schema.Struct({ offset: Count, bytes: Count })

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
  sentWhole: Schema.Boolean.annotate({ description: "True when the model was given the whole text of the passage's unit." })
})

export const AnswerStates = Schema.Literals([
  "answered", "not_found", "rejected", "no_passages", "search_not_ready", "not_configured", "refused", "timed_out", "unavailable",
  "failed"
])

export const AnswerBody = Schema.Struct({
  state: AnswerStates.annotate({
    description: "answered: statements follow. not_found: the passages do not answer; missing says so. rejected: the model's statements " +
      "failed the check against the passages, so none is shown. timed_out, unavailable, failed: the model gave no answer, the passages " +
      "are still here. no_passages and search_not_ready: there was nothing to write from."
  }),
  reason: Schema.optionalKey(Schema.String),
  statements: Schema.Array(Schema.Struct({ text: Schema.String, cites: Schema.Array(Count) })).annotate({
    description: "Kept statements only, plain text. Each cites the numbers of the passages that support it."
  }),
  missing: Schema.NullOr(Schema.String).annotate({ description: "One sentence naming what the passages do not say, when there is one." }),
  removed: Count.annotate({ description: "How many statements the check removed because the passages did not support them." }),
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
    complete: Schema.Boolean.annotate({ description: "True when nothing waits to be indexed; until then the passages may be incomplete." })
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
    "not_found and missing says so. A model writes the answer, so check the cited passages. The answer needs a model " +
    "configured on this instance: when there is none, the call is refused with answer_not_configured, and search still works. " +
    "A file in the trash gives no passage, and its ID in filters.fileIds matches nothing. " +
    "For the passages themselves, or many of them, use search. Each call spends money, and the day's spend has a cap " +
    "(daily_cap_reached). It changes nothing in the notes.",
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

const noPassages: AnswerBody = {
  state: "search_not_ready", statements: [], missing: null, removed: 0, passages: [], passagesWithheld: 0, model: null
}

/**
 * The answer function: the one place an answer is made, called by the MCP tool and by `POST /notes/answer` (SearchRoutes.ts).
 * It takes the call's operation ID, the decoded request and the channel, and returns the answer or an `AnswerFailed`.
 * The call ends in exactly one event of function `McpAnswer`, with the channel.
 */
const answerNotes = (store: LakeStore["Service"], clock: Clock.Clock, search: SearchApi) =>
(operationId: string, input: SearchInput, channel: Channel, searchOperationId?: string):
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
    versions: input.versions ?? "current", filters: reduced.filters, searchOperationId
  }
  const queryChars = [...trimQuery(input.query)].length
  if (reduced.allTrashed && search.answer !== undefined) {
    // Every ID given is in the trash: nothing can be written from, and the child is not asked. An instance that cannot answer
    // at all keeps today's refusal, so the answer job's state is read first.
    const status = search.answerStatus === undefined ? undefined : yield* search.answerStatus
    if (status === undefined || status.state === "configured") {
      const progress = yield* search.progress
      yield* trace("MCP_ANSWER_READ", {
        operation_id: operationId, channel, query_chars: queryChars, in_trash: reduced.dropped, state: "no_passages",
        passages: 0, kept: 0, removed: 0, search_reused: false, elapsed_ms: (yield* clock.currentTimeMillis) - started
      }, 9)
      return {
        operationId, searchOperationId: operationId, searchReused: false, search: yield* search.state,
        index: { notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes, pendingVectors: progress.pendingVectors, complete: progress.complete },
        answer: { ...noPassages, state: "no_passages" }
      } satisfies typeof AnswerAnswer.Type
    }
    if (status.state !== "starting") {
      const reason = status.state === "not_configured" ? "answer_not_configured" : (status.reason ?? "refused")
      yield* trace("MCP_ANSWER_READ", {
        operation_id: operationId, channel, query_chars: queryChars, in_trash: reduced.dropped, state: status.state, reason,
        passages: 0, kept: 0, removed: 0, search_reused: false, elapsed_ms: (yield* clock.currentTimeMillis) - started
      }, 9)
      yield* trace("MCP_ANSWER_REFUSED", { operation_id: operationId, channel, reason }, 9)
      const progress = yield* search.progress
      return {
        operationId, searchOperationId: operationId, searchReused: false, search: yield* search.state,
        index: { notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes, pendingVectors: progress.pendingVectors, complete: progress.complete },
        answer: { ...noPassages, state: status.state, reason }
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
        passages: 0, kept: 0, removed: 0, search_reused: false, elapsed_ms: (yield* clock.currentTimeMillis) - started
      }, 9)
      return {
        operationId, searchOperationId: operationId, searchReused: false, search: error.state,
        index: { notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes, pendingVectors: progress.pendingVectors, complete: false },
        answer: noPassages
      } satisfies typeof AnswerAnswer.Type
    }
    yield* trace("MCP_ANSWER_FAILED", { operation_id: operationId, channel, reason: error.reason, error_class: error.errorClass }, 10)
    return yield* new AnswerFailed({ message: `The search module couldn't answer. Operation ${operationId}.`, kind: "module" })
  }
  const child = answered.success
  const body = yield* Schema.decodeUnknownEffect(AnswerBody)(child.answer).pipe(Effect.orDie)
  const complete = progress.complete && (child.index?.pendingVectors ?? 0) === 0
  yield* trace("MCP_ANSWER_READ", {
    operation_id: operationId, channel, query_chars: queryChars, in_trash: reduced.dropped, state: body.state, reason: body.reason, passages: body.passages.length,
    kept: body.statements.length, removed: body.removed, search_reused: child.searchReused,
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
