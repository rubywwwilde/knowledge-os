// The MCP tool `search` (SPEC-063, DEC-063; docs/mcp-schema.md): an agent finds notes by words and by meaning and gets
// the best passages of each, grouped by note, every passage with its place in the note, which `read_note` reads from
// that offset. A toolkit tool, whose answer is JSON in `structuredContent`, beside `processing` (McpPipeline.ts).
//
// The tool holds no search logic: it validates the input, checks the file IDs against the server's copy of the Lake,
// asks the search module through `Search` (Search.ts) and shapes the answer. A module that is not ready is an answer
// (`search.state`), not an error. Each call is one operation (a new UUID) in the server's log, function `McpSearch`.
// A call the schema refuses (`-32602`) never reaches the tool and writes nothing. A log line holds identifiers, counts,
// states and reason codes, never the query, a passage, a file name or an error's message: the query is counted.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Cause, Clock, Context, Effect, Schema } from "effect"
import { Tool, Toolkit } from "effect/ai"
import { randomUUID } from "node:crypto"
import { Readback } from "./KwizReadback.ts"
import { buildWords, Reference, WordDiagnostics } from "./KwizWords.ts"
import { reduceFileIds } from "./FileTrash.ts"
import { pipelineTrace, type TraceFields } from "./PipelineProcess.ts"
import { Engines, Search, type SearchApi, SearchState, type SearchRequest } from "./Search.ts"

/** The note header's kinds a search may be limited to. */
export const kinds = ["text", "pdf", "media", "image", "docx", "pptx", "xlsx", "csv", "html", "epub"] as const

/**
 * A copy of `DOC_TYPES` in `apps/mdfy-pipeline/src/memory_os/description.py`, the note header's `doc_type` values. A
 * test reads that file and requires the two to be equal, so a change there fails here.
 */
export const docTypes = [
  "chat", "meeting_notes", "contract", "report", "plan", "letter", "note", "table", "calendar", "article", "other"
] as const

// Worker reasons and error class names can arrive as unconstrained strings.
// Keep the response unchanged, but never copy unfamiliar values to stderr.
const reasons = new Set(`
  unknown_file not_a_file unexpected invalid_answer disabled not_provided unreachable waiting starting stopping down
  startup_timeout spawn_failed child_exited status_failed invalid_readiness instance_setup_failed overlapping_storage
  worker_binding invalid_model_config model_config_check_failed instance_in_use search_not_ready no_passages
  all_statements_removed wrong_language no_statements timeout timed_out rate_limited server_error unauthorized
  job_held answer_cut bad_answer daily_cap_reached unavailable failed refused not_configured answer_not_configured
  malformed_job model_config_unloadable model_not_configured key_not_referenced transcripts_not_allowed
  config_file_unsafe config_unreadable config_file_too_large config_file_missing config_unparsable unknown_key field_missing
  field_type_invalid config_version_unsupported layer_invalid provider_name_invalid protocol_unsupported locality_invalid
  field_not_for_protocol endpoint_invalid key_literal_refused key_reference_invalid job_unknown job_not_built use_entry_invalid
  language_invalid request_param_reserved request_param_unknown request_param_invalid egress_rule_invalid local_provider_not_loopback
  proxy_without_forwards_to forwards_to_invalid key_on_local_provider customer_layer_cloud job_provider_unknown job_protocol_mismatch
  job_must_be_local fallback_crosses_locality fallback_not_built same_as_invalid job_without_egress legacy_variable_with_file
  override_invalid override_provider_unknown override_provider_mismatch job_layer_not_allowed search_rule_invalid key_missing
  key_file_unsafe answer_cap_invalid job_retired cloud_forbidden
  verified content_limit worker_unavailable missing_receipt conversion_pending byte_limit note_changed invalid_note empty
  index_failed receipt_changed history_changed update_in_progress
`.trim().split(/\s+/))
const errorClasses = new Set(["ChildStatus", "ChildAnswer", "RangeError", "TypeError", "Error", "SyntaxError", "SchemaError"])
export function searchTraceFields(fields: TraceFields): TraceFields {
  const { reason, error_class } = fields
  return {
    ...fields,
    reason: reason === undefined || typeof reason === "string" && (reasons.has(reason) || /^child_status_[1-5]\d{2}$/.test(reason))
      ? reason : "unknown",
    error_class: error_class === undefined || typeof error_class === "string" && errorClasses.has(error_class) ? error_class : "unknown"
  }
}

const trace = (block: string, fields: TraceFields, importance: number) =>
  Effect.sync(() => pipelineTrace("McpSearch", block, searchTraceFields(fields), importance))

const errorClassOf = (cause: Cause.Cause<unknown>) => {
  const error = Cause.squash(cause)
  return error instanceof Error ? error.constructor.name : typeof error
}

// MCP hints: a read, and nothing outside the Lake, the pipeline's notes and the search module. Strict, so an unknown
// field is a malformed call, not a setting ignored.
const reads = Context.make(Tool.Strict, true).pipe(
  Context.add(Tool.OpenWorld, false),
  Context.add(Tool.Readonly, true),
  Context.add(Tool.Destructive, false),
  Context.add(Tool.Idempotent, true)
)

// ---- Input -------------------------------------------------------------------------------------------------------

const ContentIdParameter = Schema.String.check(Schema.isPattern(/^sha256:[0-9a-f]{64}$/u)).annotate({
  description: "sha256: and 64 lowercase hexadecimal digits."
})
const Value = Schema.String.check(Schema.isMinLength(1), Schema.isMaxLength(200))
const Values = (description: string) =>
  Schema.Array(Value).check(Schema.isMinLength(1), Schema.isMaxLength(20)).annotate({ description })

const Filters = Schema.Struct({
  kinds: Schema.optionalKey(Schema.Array(Schema.Literals(kinds)).check(Schema.isMinLength(1), Schema.isMaxLength(kinds.length)).annotate({
    description: "Only notes of these kinds (the note header's kind). Any one of them matches."
  })),
  docTypes: Schema.optionalKey(Schema.Array(Schema.Literals(docTypes)).check(Schema.isMinLength(1), Schema.isMaxLength(docTypes.length)).annotate({
    description: "Only notes of these document types (the note header's doc_type). Notes the pipeline did not enrich have none."
  })),
  people: Schema.optionalKey(Values("Only notes that name one of these people in their header. Case and extra spaces do not matter.")),
  organizations: Schema.optionalKey(Values("Only notes that name one of these organizations in their header.")),
  places: Schema.optionalKey(Values("Only notes that name one of these places in their header.")),
  tags: Schema.optionalKey(Values("Only notes with one of these tags in their header.")),
  fileIds: Schema.optionalKey(
    Schema.Array(Value).check(Schema.isMinLength(1), Schema.isMaxLength(200)).annotate({
      description: "Only notes of these files, from list_objects: the content each holds now and, with versions all, every content it ever held."
    })
  ),
  contentIds: Schema.optionalKey(
    Schema.Array(ContentIdParameter).check(Schema.isMinLength(1), Schema.isMaxLength(200)).annotate({
      description: "Only notes of these contents."
    })
  )
}).annotate({
  description: "Limits, all applied before any ranking so that they never empty an answer that has matches: " +
    "within one field any value matches; fields combine, all must hold."
})

// The module trims with Python's `str.strip`, whose whitespace is not JavaScript's `trim`'s (`\x1c`-`\x1f` and U+0085 are
// in it; U+FEFF is not), so the server trims by the module's set: no query it accepts is one the module calls empty.
const pythonSpace = "\\t\\n\\v\\f\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000"
const isSpace = new RegExp(`^[${pythonSpace}]$`, "u")
// Two loops from the ends: linear however much whitespace the query holds inside.
export const trimQuery = (text: string) => {
  let start = 0
  let end = text.length
  while (start < end && isSpace.test(text[start]!)) start++
  while (end > start && isSpace.test(text[end - 1]!)) end--
  return text.slice(start, end)
}

export const SearchParameters = Schema.Struct({
  query: Schema.String.check(Schema.makeFilter((text) => {
    // Code points, as the module counts them, not UTF-16 units.
    const length = [...trimQuery(text)].length
    return length >= 1 && length <= 1000 || "The query is 1 to 1,000 characters after trimming."
  }, {
    // The bounds also go into the tool's input schema, where a client sees them before it calls. JSON Schema counts
    // code points too; the trimming is the filter's alone.
    toJsonSchema: () => ({ minLength: 1, maxLength: 1000 })
  })).annotate({ description: "Words or a question, in any language the notes hold: 1 to 1,000 characters after trimming." }),
  limit: Schema.optionalKey(Schema.Int.check(Schema.isBetween({ minimum: 1, maximum: 50 })).annotate({
    description: "The most notes in the answer, 1 to 50. Default 8."
  })),
  unitsPerNote: Schema.optionalKey(Schema.Int.check(Schema.isBetween({ minimum: 1, maximum: 10 })).annotate({
    description: "The most passages of each note, 1 to 10. Default 3."
  })),
  versions: Schema.optionalKey(Schema.Literals(["current", "all"]).annotate({
    description: "current (the default): only contents some file has as its current version. all: every content ever indexed."
  })),
  filters: Schema.optionalKey(Filters)
})
export type SearchInput = typeof SearchParameters.Type

// ---- Output ------------------------------------------------------------------------------------------------------

const Count = Schema.Int
const ByteRange = Schema.Struct({ offset: Count, bytes: Count })
export const SourceLocation = Schema.Union([
  Schema.Struct({ kind: Schema.Literal("page"), number: Count, sourceRange: ByteRange,
    bbox: Schema.optionalKey(Schema.Struct({
      origin: Schema.Literal("top_left"), unit: Schema.Literal("pt"),
      left: Schema.Finite, top: Schema.Finite, right: Schema.Finite, bottom: Schema.Finite,
      pageWidth: Schema.Finite, pageHeight: Schema.Finite
    })) }),
  Schema.Struct({ kind: Schema.Literal("slide"), number: Count, sourceRange: ByteRange }),
  Schema.Struct({ kind: Schema.Literal("sheet"), number: Count, name: Schema.String, sourceRange: ByteRange,
    fromCell: Schema.optionalKey(Schema.String), toCell: Schema.optionalKey(Schema.String) }),
  Schema.Struct({ kind: Schema.Literal("time"), startMs: Count, endMs: Count, sourceRange: ByteRange })
])
const Fragment = Schema.Struct({
  noteRange: ByteRange, sourceRange: ByteRange, sourceSha256: Schema.String,
  metadata: Schema.Struct({
    title: Schema.optionalKey(Schema.String), headingPath: Schema.optionalKey(Schema.Array(Schema.String)),
    topicIds: Schema.optionalKey(Schema.Array(Schema.String)), mentionIds: Schema.optionalKey(Schema.Array(Schema.String)),
    keywords: Schema.optionalKey(Schema.Array(Schema.String)), locations: Schema.optionalKey(Schema.Array(SourceLocation))
  })
})
const Passage = Schema.Struct({
  unitId: Schema.String.annotate({ description: "The passage's place in its note, stable for the same note." }),
  family: Schema.String.annotate({ description: "What the passage is: a fragment, section, speech window, slide, sheet, rows block or heading section." }),
  anchor: Schema.NullOr(Schema.String).annotate({ description: "The note's own anchor the passage starts under, when it has one." }),
  range: ByteRange.annotate({
    description: "UTF-8 bytes of the note: read_note's offset, and the passage's size. Pass maxBytes at least this, and at least 1024."
  }),
  sourceRange: Schema.optionalKey(ByteRange),
  locations: Schema.optionalKey(Schema.Array(SourceLocation)),
  fragment: Schema.optionalKey(Fragment),
  page: Schema.optionalKey(Schema.Struct({ first: Count, last: Count })),
  time: Schema.optionalKey(Schema.Struct({ startMs: Count, endMs: Count })),
  segments: Schema.optionalKey(Schema.Struct({ first: Count, last: Count })),
  slide: Schema.optionalKey(Count),
  sheet: Schema.optionalKey(Schema.Struct({ number: Count, name: Schema.NullOr(Schema.String) })),
  columns: Schema.optionalKey(Schema.String),
  rows: Schema.optionalKey(Schema.Struct({ first: Count, last: Count })),
  context: Schema.String.annotate({ description: "The note's topic and the heading path or title the passage sits under." }),
  text: Schema.String.annotate({ description: "The passage's text, at most 800 characters." }),
  truncated: Schema.Boolean.annotate({ description: "True when the passage is longer than text shows." }),
  rank: Schema.Int.check(Schema.isGreaterThanOrEqualTo(1)).annotate({
    description: "The passage's place in the answer, 1 to N across all notes: sorting every passage by rank gives one list from best to worst. " +
      "Notes come by their smallest rank, so a note's passages may hold ranks that are not next to each other."
  }),
  score: Schema.Finite.annotate({
    description: "The fused score of words, exact terms and meaning, 0 to 4, comparable within this answer. With the reranker used, " +
      "a passage of lower score may hold a better rank; never compare it with relevance."
  }),
  relevance: Schema.optionalKey(Schema.Finite.annotate({
    description: "The reranker's 0 to 1 score of how well the passage answers the query. Only on the returned passages the reranker scored: " +
      "up to 30 passages of the whole ranking, chosen before each note is cut to unitsPerNote and before the notes are cut to limit: " +
      "the first 20 passages by score, whatever their place in their note, and the best passage of each other note among the first 20 passages once each note is cut to unitsPerNote, at most 10 more; " +
      "so an answer may carry it on fewer passages, and the reranker may bring in a note of lower score or a passage that is not among its note's best by score. " +
      "A smaller limit gives the first notes of a larger answer when the scores are the same."
  })),
  matched: Schema.Array(Schema.Literals(["words", "exact", "vector"])),
  via: Schema.Array(Schema.Literals(["unit", "brief", "contents", "fact", "outcome", "credit", "section", "note"])).annotate({
    description: "What the passage was found by: its own text, or a guide row of the note that cites it."
  })
})

const NoteHit = Schema.Struct({
  occurrences: Schema.optionalKey(Schema.Array(Reference)),
  contentId: Schema.String.annotate({ description: "The content the note was made from; read_note takes it as contentId." }),
  note: Schema.Struct({ contentId: Schema.String, epoch: Count, bytes: Count }).annotate({
    description: "The note searched: its own content ID (read_note's noteContentId), epoch and size."
  }),
  current: Schema.Boolean.annotate({ description: "True when some file has this content as its current version." }),
  fileIds: Schema.Array(Schema.String).annotate({ description: "The files that have this content as their current version." }),
  kind: Schema.String.annotate({ description: "The note header's kind; `unknown` for a note without a header." }),
  docType: Schema.NullOr(Schema.String),
  topic: Schema.NullOr(Schema.String),
  score: Schema.Finite.annotate({ description: "The highest fused score of its passages." }),
  units: Schema.Array(Passage).annotate({ description: "In rank order." })
})
const NoteHits = Schema.Array(NoteHit)

export const SearchAnswer = Schema.Struct({
  words: Schema.optionalKey(WordDiagnostics),
  operationId: Schema.String.annotate({ description: "This call's operation, in the server's log." }),
  search: SearchState.annotate({ description: "Whether the search module is ready. Not ready is an answer: notes is then empty." }),
  index: Schema.Struct({
    notes: Count, units: Count,
    pendingNotes: Count.annotate({ description: "Notes the pipeline holds that are not indexed yet." }),
    pendingVectors: Count.annotate({ description: "Passages whose meaning is not indexed yet." }),
    complete: Schema.Boolean.annotate({ description: "True when the first reconciliation finished, no note is waiting and no passage waits for its meaning to be indexed; until then results may be incomplete." })
  }),
  engines: Schema.optionalKey(Engines.annotate({
    description: "Which engines took part. vectors (meaning) and reranker say used, or why not: not_configured, loading, " +
      "timed_out (this query only), unavailable, failed; reranker also not_needed (fewer than 2 candidate passages in the whole ranking, not when the answer holds fewer than 2), vectors also pending. " +
      "Words and exact terms answer whatever the others say. vectorsUpstream says whether meaning search uses one fixed upstream (pinned), " +
      "lets the provider choose one per call so the same query can rank differently (unpinned), or uses another upstream than the one that " +
      "built the index (mismatch), which the operator fixes by reindexing; the results answer either way. Absent when the module did not answer."
  })),
  notes: Schema.Array(NoteHit).annotate({ description: "Best first." })
})

export class SearchRefused extends Schema.TaggedError<SearchRefused>()("SearchRefused", {
  message: Schema.String
}) {}

/**
 * Why the search function did not answer, for the route (SearchRoutes.ts): `request` is a call the caller got wrong (a
 * file ID that names no file, `400`), `module` anything else (`502`). Internal: the tool maps it to `SearchRefused`, whose
 * shape is the tool's contract and holds the message alone.
 */
export class SearchFailed extends Schema.TaggedError<SearchFailed>()("SearchFailed", {
  message: Schema.String,
  kind: Schema.Literals(["request", "module"])
}) {}

const SearchTool = Tool.make("search", {
  description: "Find notes by words and by meaning, in what the pipeline made of the owner's files. The answer lists the " +
    "best notes, each with its best passages (units: a fragment, section, speech window, slide, sheet block or heading " +
    "section), the passage's text and its place: range.offset is where read_note starts to read it, with the note's " +
    "content ID as noteContentId. Words, exact terms and meaning are ranked together, and a reranker, when one is " +
    "configured, orders the best passages (engines.reranker says whether it did); every passage has a rank, its place " +
    "across all notes, so sorting by rank gives one list from best to worst; by default only contents that " +
    "some file has as its current version are searched (versions all adds older ones, marked current false). " +
    "filters limit the notes before ranking. When meaning search or the reranker is unavailable, engines says so and words still answer. A search module that is not ready is an answer: search says so and notes " +
    "is empty. index.complete false means notes or their meaning are still being indexed, so the results may be incomplete. " +
    "A file in the trash gives no note: its contents are not searched under either versions value, and its ID in " +
    "filters.fileIds matches nothing; restore it to search it again. " +
    "A file ID that names no file refuses the call. It changes nothing.",
  parameters: SearchParameters,
  success: SearchAnswer,
  failure: SearchRefused
}).annotateMerge(reads)

export const SearchTools = Toolkit.make(SearchTool)

// ---- Handler -----------------------------------------------------------------------------------------------------

const refusalText = (reason: "unknown_file" | "not_a_file", id: string) =>
  reason === "unknown_file"
    ? `No object has the ID ${id}.`
    : `${id} is an object but not a file, so no note was made from it.`

/** Which door a search came in by: the MCP tool or the HTTP route. It is in every event of the search function. */
export type Channel = "mcp" | "http"

const requestOf = (input: SearchInput, filters: SearchRequest["filters"] = input.filters ?? {}): SearchRequest => ({
  query: trimQuery(input.query),
  limit: input.limit ?? 8,
  unitsPerNote: input.unitsPerNote ?? 3,
  versions: input.versions ?? "current",
  filters
})

/**
 * The search function: the one place a search is made, called by the MCP tool and by `POST /notes/search`
 * (SearchRoutes.ts). It takes the call's operation ID, the decoded request and the channel, and returns the answer or a
 * `SearchFailed` whose message says what was wrong and names the operation. A module that is not ready is an answer.
 * Each call ends in exactly one event of function `McpSearch`, with the channel; no event holds the query, a passage,
 * a file name or an error's message.
 */
const searchNotes = (store: LakeStore["Service"], clock: Clock.Clock, search: SearchApi, readback: typeof Readback.Service) =>
(operationId: string, input: SearchInput, channel: Channel): Effect.Effect<typeof SearchAnswer.Type, SearchFailed> => Effect.gen(function*() {
  const started = yield* clock.currentTimeMillis
  const filters = input.filters ?? {}
  for (const [index, id] of (filters.fileIds ?? []).entries()) {
    // A file with no version yet is a file: it matches nothing.
    const reason = store.run(Queries.object, id) === undefined
      ? "unknown_file" as const
      : store.run(Queries.file, id) === undefined ? "not_a_file" as const : undefined
    if (reason !== undefined) {
      yield* trace("MCP_SEARCH_REFUSED", { operation_id: operationId, channel, reason, index }, 9)
      return yield* new SearchFailed({
        message: `${refusalText(reason, id)} It is filters.fileIds[${index}]. Nothing was answered. Operation ${operationId}.`,
        kind: "request"
      })
    }
  }
  // The files in the trash are dropped from `filters.fileIds` before the child sees the request (SPEC-094).
  const reduced = reduceFileIds(store, filters)
  if (readback?.words) {
    const { answer } = yield* buildWords(readback.catalog, readback.view, operationId, channel, requestOf(input, reduced.filters))
    yield* trace(answer.index.complete ? "MCP_SEARCH_READ" : "MCP_SEARCH_UNAVAILABLE", {
      operation_id: operationId, channel, mode: "words", notes: answer.notes.length, complete: answer.index.complete,
      reason: answer.words?.reason, build_id: answer.words?.buildId, elapsed_ms: (yield* clock.currentTimeMillis) - started
    }, 9)
    return answer
  }
  if (reduced.allTrashed) {
    // Every ID given is in the trash: nothing can match, and the child is not asked (it would read an empty list as no filter).
    const progress = yield* search.progress
    const finished = yield* clock.currentTimeMillis
    yield* trace("MCP_SEARCH_READ", {
      operation_id: operationId,
      channel,
      query_chars: [...trimQuery(input.query)].length,
      filters: Object.keys(filters).length,
      versions: input.versions ?? "current",
      in_trash: reduced.dropped,
      notes: 0,
      units: 0,
      vectors: "-",
      reranker: "-",
      complete: progress.complete,
      elapsed_ms: finished - started
    }, 9)
    return {
      operationId,
      search: yield* search.state,
      index: {
        notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes,
        pendingVectors: progress.pendingVectors, complete: progress.complete
      },
      notes: []
    } satisfies typeof SearchAnswer.Type
  }
  const answered = yield* search.query(operationId, requestOf(input, reduced.filters)).pipe(Effect.result)
  const progress = yield* search.progress
  if (answered._tag === "Failure") {
    const error = answered.failure
    if (error._tag === "Search/Unavailable") {
      yield* trace("MCP_SEARCH_UNAVAILABLE", {
        operation_id: operationId, channel, state: error.state.state, reason: error.state.state === "down" ? error.state.reason : undefined
      }, 9)
      return {
        operationId,
        search: error.state,
        index: {
          notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes,
          pendingVectors: progress.pendingVectors, complete: false
        },
        notes: []
      } satisfies typeof SearchAnswer.Type
    }
    yield* trace("MCP_SEARCH_FAILED", { operation_id: operationId, channel, reason: error.reason, error_class: error.errorClass }, 10)
    return yield* new SearchFailed({ message: `The search module couldn't answer. Operation ${operationId}.`, kind: "module" })
  }
  const answer = answered.success
  // What the module answered must be the contract's shape; one that is not is a defect, told as such.
  const notes = yield* Schema.decodeUnknownEffect(NoteHits)(answer.notes).pipe(Effect.orDie)
  // Complete means nothing waits: no note to be sent, and no passage whose meaning is not indexed yet.
  const complete = progress.complete && answer.index.pendingVectors === 0
  const finished = yield* clock.currentTimeMillis
  yield* trace("MCP_SEARCH_READ", {
    operation_id: operationId,
    channel,
    query_chars: [...trimQuery(input.query)].length,
    filters: Object.keys(filters).length,
    versions: input.versions ?? "current",
    in_trash: reduced.dropped,
    notes: notes.length,
    units: notes.reduce((total, note) => total + note.units.length, 0),
    vectors: answer.engines.vectors,
    reranker: answer.engines.reranker,
    complete: complete,
    elapsed_ms: finished - started
  }, 9)
  return {
    operationId,
    search: { state: "ready" },
    index: {
      notes: answer.index.notes, units: answer.index.units, pendingNotes: progress.pendingNotes,
      pendingVectors: answer.index.pendingVectors, complete
    },
    engines: answer.engines,
    notes
  } satisfies typeof SearchAnswer.Type
}).pipe(
  // A defect, or a module that throws: the caller is told, with the operation, not given Effect's generic text.
  Effect.catchCauseIf(Cause.hasDies, (cause) =>
    trace("MCP_SEARCH_FAILED", { operation_id: operationId, channel, reason: "unexpected", error_class: errorClassOf(cause) }, 10).pipe(
      Effect.andThen(Effect.fail(new SearchFailed({
        message: `An error inside the server stopped the call. Operation ${operationId}.`, kind: "module"
      })))
    ))
)

/**
 * The search function bound to the services it reads, built once by a layer (the tool's, the route's) from the server's
 * Lake copy, the clock and the search module.
 */
export const makeSearch = Effect.gen(function*() {
  return searchNotes(yield* LakeStore, yield* Clock.Clock, yield* Search, yield* Readback)
})

export const SearchToolHandlers = SearchTools.toLayer(Effect.gen(function*() {
  const searchFor = yield* makeSearch
  return SearchTools.of({
    search: (input) => searchFor(randomUUID(), input, "mcp").pipe(
      Effect.mapError((failure) => new SearchRefused({ message: failure.message }))
    )
  })
}))
