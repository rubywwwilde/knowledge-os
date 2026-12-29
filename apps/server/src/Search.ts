// The search module's side of the server (SPEC-063, DEC-063): the second child of the pipeline's supervisor, the
// client of its interface (`apps/search/docs/child-interface.md`), and what keeps the child's index equal to the
// pipeline's notes and the Lake's files.
//
// - The child (`kos-search`, Python, under `apps/search`) is started by `startPipelineProcess` with the options of
//   `searchChild` and `searchLaunch`. It reads nothing of the pipeline or the Lake: everything it indexes is sent here.
// - Reconciliation, at every start of the child and of the pipeline's worker, makes the index hold exactly the notes
//   the pipeline holds. Between reconciliations the follower reads the pipeline's feed (`PipelineView.changes`) and
//   sends each note the feed says was written.
// - Holders: the files that have a content as their current version and are neither gone nor in the trash, from the
//   server's copy of the Lake, are sent when they change.
// - `Search` is what other server code reads: the child's state, how far its index is, and a query. The MCP tool
//   `search` (McpSearch.ts) is its one reader. A composition that does not provide it gets a search that is down.
//
// Every event is in the server's log under function `Search`; a line holds identifiers, counts, digests, sizes and
// reason codes, never a query, note text, a file name, a path or an error's message.
import { retrySettingsFrom } from "./FailureClasses.ts"
import { registerService } from "./ServiceControl.ts"
import { updatePaused } from "./UpdatePause.ts"
import { recordDiagnostic, releaseCommit } from "./OperationsDiagnostics.ts"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Config, Context, DateTime, Effect, Layer, Option, Schema, Semaphore, type Scope } from "effect"
import { randomUUID } from "node:crypto"
import { dirname, isAbsolute, join } from "node:path"
import { fileURLToPath } from "node:url"
import { BlobStore } from "./BlobStore.ts"
import * as DataDir from "./DataDir.ts"
import {
  type Backoff, type ChildKind, type FieldClassifier, type ChildLaunch, type PipelineProcess, type Phase, rejected,
  startPipelineProcess, traceFor, type TraceFields
} from "./PipelineProcess.ts"
import { baseEnvironment, localModelsOnlyName, localModelsOnlyOf, stepEnvironment } from "./PipelineEnvironment.ts"
import { contentIdForm, holdersByContent } from "./FileTrash.ts"
import { buckets, type QueueGroup } from "./PipelineHealth.ts"
import { PipelineView } from "./PipelineView.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { CurrentWorkspace } from "./Workspace.ts"

export const contract = "kos-search/1"

// ---- What other server code reads --------------------------------------------------------------------------------

/** Whether the child can be asked: the supervisor's phase, in the words of `search.state` in the tool's answer. */
export const SearchState = Schema.Union([
  Schema.Struct({ state: Schema.Literal("ready") }),
  Schema.Struct({ state: Schema.Literal("starting") }),
  Schema.Struct({ state: Schema.Literal("down"), reason: Schema.String }),
  Schema.Struct({ state: Schema.Literal("stopping") })
])
export type SearchState = typeof SearchState.Type

/** The index as the server last knew it: the child's counts, and what only the server knows. */
export interface IndexProgress {
  readonly notes: number
  readonly units: number
  readonly pendingVectors: number
  /** Notes the pipeline holds that the child does not index yet. */
  readonly pendingNotes: number
  /** The first reconciliation of this child and this pipeline worker finished and nothing is pending. */
  readonly complete: boolean
}

/** A question for the child, as the tool validated it (the child's own keys are snake case, as in the interface). */
export interface SearchRequest {
  readonly query: string
  readonly limit: number
  readonly unitsPerNote: number
  readonly versions: "current" | "all"
  readonly filters: {
    readonly kinds?: ReadonlyArray<string> | undefined
    readonly docTypes?: ReadonlyArray<string> | undefined
    readonly people?: ReadonlyArray<string> | undefined
    readonly organizations?: ReadonlyArray<string> | undefined
    readonly places?: ReadonlyArray<string> | undefined
    readonly tags?: ReadonlyArray<string> | undefined
    readonly fileIds?: ReadonlyArray<string> | undefined
    readonly contentIds?: ReadonlyArray<string> | undefined
  }
}

export const Engines = Schema.Struct({
  words: Schema.Literals(["used", "no_terms"]),
  exact: Schema.Literals(["used", "no_terms"]),
  vectors: Schema.Literals(["used", "pending", "loading", "not_configured", "timed_out", "unavailable", "failed"]),
  reranker: Schema.Literals(["used", "not_needed", "loading", "not_configured", "timed_out", "unavailable", "failed"]),
  // SPEC-120: only with a cloud embed job. A child that does not say it still decodes.
  vectorsUpstream: Schema.optionalKey(Schema.Literals(["pinned", "unpinned", "mismatch"]))
})

const ChildAnswer = Schema.Struct({
  engines: Engines,
  index: Schema.Struct({ notes: Schema.Int, units: Schema.Int, pendingVectors: Schema.Int }),
  notes: Schema.Array(Schema.Unknown)
})
export type ChildAnswer = typeof ChildAnswer.Type

/** A question for the child's answer: a search request and, when the page shows one, the search it came from (SPEC-091). */
export interface AnswerRequest extends SearchRequest {
  readonly searchOperationId?: string | undefined
  /** SPEC-105: true reads the graph's links for the answer; false or absent writes it from the passages alone (SPEC-326 Amendment 2). */
  readonly graph?: boolean | undefined
}

/** What the child answers to `POST /v1/answer`, whatever the answer's state; `answer` is shaped by McpAnswer.ts. */
const ChildAnswerBody = Schema.Struct({
  operationId: Schema.String,
  searchOperationId: Schema.String,
  searchReused: Schema.Boolean,
  engines: Schema.optionalKey(Engines),
  index: Schema.optionalKey(Schema.Struct({ notes: Schema.Int, units: Schema.Int, pendingVectors: Schema.Int })),
  answer: Schema.Unknown
})
export type ChildAnswerBody = typeof ChildAnswerBody.Type

/** Whether an answer can be asked on this instance, for the page: `starting` when the child is not up. */
export interface AnswerStatus {
  readonly state: "configured" | "not_configured" | "refused" | "starting"
  readonly reason?: string | undefined
}

const ChildAnswerStatus = Schema.Struct({
  answer: Schema.optionalKey(Schema.Struct({
    state: Schema.Literals(["configured", "not_configured", "refused"]),
    reason: Schema.optionalKey(Schema.String)
  }))
})

export class SearchUnavailable extends Schema.TaggedError<SearchUnavailable>()("Search/Unavailable", {
  state: SearchState
}) {}

export class SearchQueryFailed extends Schema.TaggedError<SearchQueryFailed>()("Search/QueryFailed", {
  reason: Schema.String,
  errorClass: Schema.String
}) {}

export interface SearchObservation {
  readonly supervisor: ReturnType<PipelineProcess["health"]>
  readonly generation: number
  readonly active: number
  readonly groups: ReadonlyArray<QueueGroup> | null
  readonly queueReason: string | null
  readonly latestError: { at: string; reason: string } | null
  readonly vectors: { state: string; pending: number; retryInMs: number | null; reason: string | null } | null
  readonly reason: string | null
}

/** A file's index or graph state as the history shows it. */
export interface IndexStage { readonly state: string; readonly reason?: string }

export interface SearchApi {
  readonly healthGeneration?: () => number
  readonly health?: (operationId: string) => Effect.Effect<SearchObservation>
  readonly state: Effect.Effect<SearchState>
  readonly progress: Effect.Effect<IndexProgress>
  /** One question to the child under the call's operation ID. */
  readonly query: (operationId: string, request: SearchRequest) => Effect.Effect<ChildAnswer, SearchUnavailable | SearchQueryFailed>
  /** One answer written from the found passages (SPEC-091). A search that has none says it is down. */
  readonly answer?: (operationId: string, request: AnswerRequest) => Effect.Effect<ChildAnswerBody, SearchUnavailable | SearchQueryFailed>
  /** Whether the child has an answer job: from its status. */
  readonly answerStatus?: Effect.Effect<AnswerStatus>
  /** One file's index state for the history of its versions: the note the pipeline holds now, by its content ID. */
  readonly noteState?: (operationId: string, contentId: string, noteContentId: string) => Effect.Effect<IndexStage>
  /** SPEC-324, A5 `index` retry: the vector job's next probe is now, and the notes whose sending failed are sent again now. */
  readonly retryIndex?: (operationId: string) => Effect.Effect<{ readonly probing: boolean; readonly resent: number }, SearchUnavailable>
}

const nothing: IndexProgress = { notes: 0, units: 0, pendingVectors: 0, pendingNotes: 0, complete: false }

/** The search a composition without `Search.layer` has: down, and says so. */
const notProvided: SearchApi = {
  state: Effect.succeed({ state: "down", reason: "not_provided" }),
  progress: Effect.succeed(nothing),
  query: () => Effect.fail(new SearchUnavailable({ state: { state: "down", reason: "not_provided" } }))
}

export const Search = Context.Reference<SearchApi>("knowledge-os/server/Search", { defaultValue: () => notProvided })

// ---- The child's own options for the supervisor ------------------------------------------------------------------

const statusBody = Schema.decodeUnknownSync(Schema.Struct({
  contract: Schema.Literal(contract),
  started_at: Schema.optionalKey(Schema.String),
  index_version: Schema.Int,
  cut_version: Schema.Int,
  capabilities: Schema.optionalKey(Schema.Unknown),
  index: Schema.Struct({ notes: Schema.Int, units: Schema.Int, cards: Schema.Int, pending_vectors: Schema.Int }),
  vectors: Schema.Struct({
    state: Schema.Literals(["not_configured", "loading", "ready", "unavailable", "failed"]),
    reason: Schema.optionalKey(Schema.String),
    provider: Schema.optionalKey(Schema.String),
    model: Schema.optionalKey(Schema.String),
    locality: Schema.optionalKey(Schema.String),
    retry_after_ms: Schema.optionalKey(Schema.Int),
    model_id: Schema.optionalKey(Schema.String),
    dims: Schema.optionalKey(Schema.Int),
    device: Schema.optionalKey(Schema.String)
  }),
  reranker: Schema.optionalKey(Schema.Struct({
    state: Schema.Literals(["not_configured", "loading", "ready", "unavailable", "failed"]),
    reason: Schema.optionalKey(Schema.String),
    provider: Schema.optionalKey(Schema.String),
    model: Schema.optionalKey(Schema.String),
    locality: Schema.optionalKey(Schema.String),
    retry_after_ms: Schema.optionalKey(Schema.Int)
  }))
}))

const ChildCapabilities = Schema.Struct({
  ordered_publication: Schema.Literal(true),
  fragment_metadata_versions: Schema.Array(Schema.Int),
  max_note_request_bytes: Schema.Int.check(Schema.isGreaterThan(0)),
  reader_version: Schema.optionalKey(Schema.Int)
})
type ChildCapabilities = typeof ChildCapabilities.Type
const detectCapabilities = (value: unknown): ChildCapabilities | undefined => {
  const decoded = Schema.decodeUnknownOption(ChildCapabilities)(value)
  return decoded._tag === "Some" && decoded.value.fragment_metadata_versions.includes(1) ? decoded.value : undefined
}

const executableCapabilities = (output: string | undefined): ChildCapabilities | undefined => {
  if (output === undefined) return undefined
  try { return detectCapabilities(JSON.parse(output)) } catch { return undefined }
}

const operationForm = /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/
const searchCounters = new Set([
  // SPEC-327: how many recordings a rule lists for the answer job, and the seconds before the embedder tries again.
  "transcripts_listed", "delay_seconds",
  // What the reranker was not given because the recording is not listed: plain counts on QUERY_ANSWERED and GRAPH_READ.
  "rerank_withheld", "facts_rerank_withheld",
  "statement_n", "passage_n", "fact_n",
  "port", "index_notes", "index_units", "index_version", "cut_version", "dims", "load_ms", "count", "pending", "elapsed_ms",
  "units", "cards", "dropped_units", "moved_cards", "epoch", "from_epoch", "query_chars", "query_terms", "allowed_contents", "words", "exact", "vector",
  "notes", "vector_ms", "contents", "files", "tokens", "documents", "attempt", "retry_after_ms", "embed_ms", "rerank_ms",
  "embed_requests", "rerank_requests", "rerank_documents", "rerank_notes", "rerank_reserved", "beyond_cap", "requests", "retries", "reranked", "pending_notes", "sent", "removed", "failed",
  // The answer (SPEC-091): what it was written from, what the check kept and removed by reason, and how long it took.
  "candidate", "writer_attempt", "statements", "kept", "removed_uncited", "removed_passage", "removed_markup", "quotes",
  "quotes_found", "answer_chars", "answer_ms", "passages_sent", "passages_withheld", "passage_chars", "answers",
  // SPEC-091 Amendment 1: the answer call's output tokens, what the model text was (bytes, cut, stale, over the budget) and
  // what the check made of `missing` (counts only).
  "out_tokens", "passage_bytes", "passages_cut", "passages_stale", "passages_over_budget", "missing_parts", "parts_covered",
  "parts_foreign",
  // SPEC-120: how many vectors the index held when its upstream differed from the configured one.
  "index_vectors",
  // SPEC-105: what the graph read found, joined and sent (counts only), and what the meaning check judged. None of these names
  // is a reserved key of the relay, nor was one of these sets before.
  "assertions", "objects", "seeds_named", "seeds_passage", "seeds_prefix", "seeds_owner", "seeds_ambiguous", "facts_marked", "facts_owner", "objects_visited", "depth", "facts_found", "facts_sent",
  "facts_no_source", "facts_not_allowed", "facts_trashed", "facts_kind_other", "facts_duplicate", "facts_beyond_text",
  "facts_capped", "facts_withheld", "facts_stale_epoch", "facts_name_withheld", "facts_value_withheld", "facts_moment_withheld", "objects_name_withheld", "facts_cited", "facts_uncited", "join_unit", "join_quote", "join_none",
  "graph_passages", "graph_passages_cited", "graph_passage_bytes", "graph_ms", "schema_version", "statements_with_facts",
  "removed_fact", "removed_meaning", "checkable", "supported", "overstated", "contradicted", "unsupported", "unchecked",
  "verdicts_ignored", "check_ms",
  // SPEC-325: the meaning check sees every passage the writer saw; counts of what it supported, recited, dropped and withheld.
  "support_ignored", "recited", "cites_dropped", "passages_in_view", "input_bytes", "support_count", "statements_withheld",
  "cites_added", "overflow", "years_apart",
  // SPEC-106: the selection of the facts (what was not selected, was sent in an earlier answer, was scored, scored below the
  // threshold) and the time of the router's and of the selection's calls. None is a reserved key of the relay.
  "facts_not_selected", "facts_earlier_sent", "facts_scored", "facts_below_score", "select_ms", "retry_ms", "reply_bytes", "out_tokens", "cached_tokens", "in_tokens",
  // SPEC-106: the retry of an answer (how many times, 0 or 1).
  "retried",
  // SPEC-106 Amendment 7: the shape of the reply an answer's state was judged from (counts only, never its text).
  "reply_facts_listed", "reply_cites", "reply_statement_chars", "reply_missing_chars",
  // FILL_STOPPED: how many times one batch was refused before the filler stopped.
  "attempts",
  // SPEC-068 Amendment 2: which part of a `QUERY_UNITS` line this is, and how many parts there are.
  "part", "parts", "publication_seq", "metadata_version", "reader_version"
])
/** Why the meaning index failed, as the child names it: a code of lower-case words, never free text (a longer or odd string is dropped). */
export const vectorReasonOf = (value: string | undefined): string | null =>
  value !== undefined && /^[a-z][a-z0-9_]{0,39}$/.test(value) ? value : null

const searchCodes = new Set([
  "evidence_kind", "basis", "date_basis", "disposition",
  "action", "reason", "offline_flags", "reader", "device", "error_class", "state", "outcome", "trigger",
  "publication_outcome", "metadata_outcome", "metadata_reason",
  // The jobs: their states, who serves them and for what (never where the key is, nor its name's value).
  "job", "purpose", "provider", "locality", "vectors", "reranker", "embed", "rerank", "embed_provider", "embed_locality",
  "rerank_provider", "rerank_locality", "embedding_model",
  // Where the jobs came from (SPEC-067): the models file given or absent, each job's origin (`file`, `env`, `none`, `-`), and
  // each key's state (`found`, the refusal's code, `-`). Never the file's path, the key's source or any name of a key.
  "models_config", "embed_origin", "rerank_origin", "embed_key", "rerank_key",
  // The answer job (SPEC-091): its state, where its key stands (`readable`, `missing`, `none`) and the prompt's version.
  "stage", "category", "answer", "answer_key", "prompt_version", "missing_outcome",
  // SPEC-105: the graph's state (`used`, `none_found`, `off`, `absent`, ...), the meaning check's state and its version.
  "graph", "check_state", "check_version",
  // SPEC-106: the question's and the answer's script (a lower-case word, `-` for none), who decided the graph (`request`,
  // `default`, `not_decided`, ...), and what selected the facts (SPEC-326: no router decides any more).
  "question_script", "answer_script", "graph_decided_by", "facts_selected_by",
  // The retry: why it was skipped (a reason or `-`) and what came of it (the retried state or the failed call's kind).
  "retry_skipped", "retry_result",
  // SPEC-106 Amendment 7: the code of the validator's last refusal of the answer's reply (`-` for none).
  "reply_error",
  // Amendment 4: why a held job refused an answer (the job's own reason), and how an answer's reply ended.
  "held_by", "finish_reason",
  // SPEC-120: why an embed job is not pinned (`none`, `several_upstreams`, `fallbacks_allowed`), and the query's upstream check
  // (`pinned`, `unpinned`, `mismatch`, `-`).
  "routing", "vectors_upstream"
])
// `reply_answerable` is SPEC-106 Amendment 7's: the reply's own `answerable`.
const searchFlags = new Set([
  "replaced", "timed_out", "retryable", "search_reused", "transcripts", "owner_seed", "other_script", "answerable_overruled", "reply_answerable",
  // SPEC-325: whether a statement of `CLAIM_EVIDENCE` carries a date qualifier or an inferred-year qualifier.
  "qualifier", "year_qualifier"
])
// A model's name as a provider gives it: `qwen/qwen3-embedding-8b`, one slash at most, no path, no URL.
// A variant after a colon (`qwen/qwen3-embedding-8b:nitro`) is part of the name.
const modelName = /^(?:-|[A-Za-z0-9][A-Za-z0-9._:-]{0,63}(?:\/[A-Za-z0-9][A-Za-z0-9._:-]{0,63})?)$/
// A host name, or the stand's loopback address with its port: never a scheme, a path or a query.
const hostName = /^(?:-|[A-Za-z0-9](?:[A-Za-z0-9.-]{0,98}[A-Za-z0-9])?(?::\d{1,5})?)$/
// A cost as the provider gives it (`4.8e-07`) or a sum of costs at full float width (`0.0036379999999999997`), at most
// 24 characters, or `-` when the answer gave none.
const costForm = /^(?:-|(?=.{1,24}$)\d{1,3}(?:\.\d{1,22})?(?:e[+-]?\d{1,3})?)$/

// One unit or passage as the child names it (SPEC-068 Amendment 2, point 4): the content ID or `-`, a colon, then the unit ID or `~`
// and 16 hex digits of its SHA-256. At most 71 + 1 + 64 = 136 characters, so 24 entries and 14 entries stay under the relay's 4,096.
const identifiedEntry = /^(?:sha256:[a-f0-9]{64}|-):(?:[A-Za-z0-9][A-Za-z0-9._-]{0,63}|~[a-f0-9]{16})$/
const entryList = (value: string, most: number): boolean => {
  const entries = value.split(",")
  return entries.length <= most && entries.every((entry) => identifiedEntry.test(entry))
}

// The new trace blocks have per-block vocabularies. A field allowed elsewhere
// (e.g. a model name) cannot smuggle arbitrary text into a candidate or send.
const requestKeys = "request_id provider_stage job purpose writer_round ledger_row repair_of retry_of fill_batch"
const candidateKeys = "request_id writer_round attempt_id candidate"
const outcomeKeys = "provider_outcome provider_reason"
const diagnosticBlocks = new Map(Object.entries({
  PROVIDER_REQUESTED: requestKeys,
  PROVIDER_DISPATCHED: requestKeys + " attempt_id attempt_kind parent_attempt_id",
  PROVIDER_FINISHED: requestKeys + " attempt_id http_status local_cancel body_complete cost " + outcomeKeys,
  PROVIDER_CANCELLED: requestKeys + " attempt_id dispatched",
  PROVIDER_CLOSED: requestKeys + " dispatch_count winner_id " + outcomeKeys,
  ANSWER_SPEND: "ledger_row spend_state booked_cost",
  INDEX_RESULT: "digest note_sha256 epoch outcome publication_seq",
  INDEX_REFUSED: "reason http_status",
  QUERY_RANKED: "fused_rank rerank_ordinal rank rank_result digest unit_sha256 note_sha256 epoch",
  ANSWER_SEARCH: "search_operation_id search_reused units",
  ANSWER_SELECTION: "rank passage selection_result",
  ANSWER_GRAPH_SELECTION: "graph_ordinal assertion_sha256 selected fact",
  ANSWER_HOLDER: "passage holder_ordinal file_sha256",
  ANSWER_PASSAGE: "passage passage_origin digest unit_sha256 note_sha256 epoch note_offset note_bytes source_offset source_bytes sent_bytes context_chars sent_whole stale",
  ANSWER_FACT: "fact passage assertion_sha256 verified current",
  ANSWER_ROUND: "request_id writer_round attempt_id parse_state statements reply_answerable reply_error",
  ANSWER_CANDIDATE: candidateKeys + " reply_cites reply_facts_listed",
  ANSWER_REFERENCE: candidateKeys + " ref_kind ref_ordinal ref_number ref_state",
  ANSWER_QUOTE: candidateKeys + " quote_ordinal quote_state passage",
  ANSWER_CHECKPOINT: candidateKeys + " check_step",
  ANSWER_VERDICT: candidateKeys + " check_ordinal check_state verdict check_request_id check_attempt_id item reason_code absence support_count passages_in_view",
  ANSWER_MARKED: candidateKeys + " marks years_apart",
  ANSWER_RECITED: candidateKeys + " via cites_added cites_dropped",
  ANSWER_RETAINED: candidateKeys + " statement_id",
  ANSWER_REMOVAL: candidateKeys + " stage category writer_attempt",
  SEARCH_TRACE_GAP: "trace_boundary"
}).map(([block, keys]) => [block, new Set(keys.split(" "))] as const))

const diagnosticWords = new Map(Object.entries({
  provider_stage: "embed rerank route select answer check",
  provider_outcome: "ok refused failed timeout cancelled cut unknown",
  provider_reason: "key interrupted length incomplete local_cancel timeout unauthorized rate_limited server_error bad_answer unreachable other held cap",
  attempt_kind: "initial hedge retry",
  spend_state: "reserved settled",
  rank_result: "returned limit note_cap",
  selection_result: "chosen transcripts limit budget",
  passage_origin: "search graph",
  parse_state: "parsed invalid unavailable",
  ref_kind: "passage fact",
  ref_state: "ignored supplied missing",
  quote_state: "ignored text context miss",
  check_step: "reference quote fact evidence number format length language",
  reason_code: "matches different_date different_sum different_person different_status different_speaker stronger_than_source " +
    "not_in_passages not_exact_words absence_refuted missing_given other -",
  verdict: "supported unsupported overstated contradicted unchecked not_needed",
  trace_boundary: "holders ranking graph input selection writer transport"
}).map(([key, words]) => [key, new Set(words.split(" "))] as const))

const diagnosticCodes = new Map(Object.entries({
  job: "answer route embed rerank",
  purpose: "probe fill query check select retry",
  outcome: "indexed unchanged epoch_updated",
  reason: "malformed too_large note_digest_mismatch source_content_mismatch publisher_mismatch publication_conflict",
  reply_error: "envelope content json shape missing missing_parts statement kinds integers other",
  check_state: "not_needed done no_time daily_cap_reached failed unavailable bad_answer timed_out",
  stage: "citation language meaning answer",
  category: "uncited passage quote fact markup long wrong_language meaning not_found"
}).map(([key, words]) => [key, new Set(words.split(" "))] as const))

const traceNumbers = new Set([
  "ledger_row", "fill_batch", "fused_rank", "rank", "rerank_ordinal", "passage", "fact", "graph_ordinal", "holder_ordinal",
  "note_offset", "note_bytes", "source_offset", "source_bytes", "sent_bytes", "context_chars", "ref_ordinal", "ref_number", "quote_ordinal", "check_ordinal"
])
const traceFlags = new Set(["absence", "missing_checked", "missing_withheld", "local_cancel", "body_complete", "dispatched", "selected", "sent_whole", "stale", "verified", "current"])
const traceIds = new Set(["request_id", "attempt_id", "parent_attempt_id", "winner_id", "check_request_id", "check_attempt_id", "repair_of", "retry_of"])
const traceMarks = new Set(["quote_not_verbatim", "number_not_in_cited", "year_inferred", "recited", "fact_dropped", "scope_passages_found", "speaker_not_marked"])
const traceUuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/

/**
 * The fields the search child's lines may carry: identifiers (the operation), digests, counts, codes, flags and the
 * model's identity. A line with any other key, or a value of another form, is dropped whole.
 */
export const searchFields: FieldClassifier = (key, value, block?: string) => {
  const allowed = block === undefined ? undefined : diagnosticBlocks.get(block)
  if (allowed !== undefined && key !== "operation_id") {
    if (!allowed.has(key)) return rejected
    const codes = diagnosticCodes.get(key)
    if (codes !== undefined) return codes.has(value) ? value : rejected
  }
  const words = diagnosticWords.get(key)
  if (words !== undefined) return words.has(value) ? value : rejected
  if (traceIds.has(key)) return traceUuid.test(value) ? value : rejected
  if (traceNumbers.has(key)) return /^\d{1,15}$/.test(value) ? Number(value) : rejected
  if (traceFlags.has(key)) return /^(true|false)$/.test(value) ? value === "true" : rejected
  if (key === "writer_round") return /^[12]$/.test(value) ? Number(value) : rejected
  if (key === "dispatch_count") return /^[012]$/.test(value) ? Number(value) : rejected
  if (key === "http_status") return /^[1-5]\d\d$/.test(value) ? Number(value) : rejected
  if (key === "booked_cost") return value !== "-" && costForm.test(value) ? value : rejected
  if (key === "item") return /^(?:statement|missing)$/.test(value) ? value : rejected
  if (key === "marks") return value.split(",").every((mark) => traceMarks.has(mark)) ? value : rejected
  if (key === "via") return value === "fact" || value === "support" ? value : rejected
  if (key === "statement_id") return /^s[1-9]\d{0,2}$/.test(value) ? value : rejected
  if (key === "unit_sha256" || key === "file_sha256" || key === "assertion_sha256") return /^[a-f0-9]{64}$/.test(value) ? value : rejected
  if (key === "operation_id" || key === "search_operation_id") return operationForm.test(value) ? value : rejected
  if (key === "semantic_units" && value.length <= 16_384 &&
      value.split(",").every((id) => /^mdfy-v3-\d{1,12}-f[1-9]\d{0,8}(?:\.\d{1,8})?$/.test(id))) return value
  if (key === "result_units" && entryList(value, 24)) return value
  if (key === "sent_passages" && entryList(value, 14)) return value
  if (["digest", "note_sha256", "offered_sha256", "accepted_sha256", "source_sha256", "metadata_sha256"].includes(key) &&
      /^(?:(?:sha256:)?[a-f0-9]{64}|-)$/.test(value)) return value
  if (searchCounters.has(key) && /^\d{1,15}$/.test(value)) return Number(value)
  // The tokens of a call that got no usage in its answer (a failure, a timeout, a hedge's loser) are `-`.
  if ((key === "tokens" || key === "out_tokens" || key === "reply_bytes" || key === "cached_tokens" || key === "in_tokens") && value === "-") return value
  if (key === "per_second" && /^\d{1,12}(?:\.\d{1,6})?$/.test(value)) return Number(value)
  // What the query's rerank call held (SPEC-068): the SHA-256 of the candidates' identifiers and of their scores, or `-`.
  if ((key === "rerank_digest" || key === "rerank_score_digest") && /^(?:[a-f0-9]{64}|-)$/.test(value)) return value
  if (key === "model_id" && /^(?:[a-f0-9]{16}|-)$/.test(value)) return value
  // Codes and class names up to 64 characters: the child clamps a reader's refusal code to 40, and a class name is shorter.
  if (searchCodes.has(key) && /^(?:[A-Za-z][A-Za-z0-9_-]{0,63}|-)$/.test(value)) return value
  if ((key === "model" || key === "embed_model" || key === "rerank_model") && modelName.test(value)) return value
  if (key === "host" && hostName.test(value)) return value
  if ((key === "upstream" || key === "configured_upstream" || key === "index_upstream") && /^(?:[A-Za-z0-9_]{1,32}|-)$/.test(value)) return value
  if ((key === "cost" || key === "select_cost" || key === "day_cost" || key === "cap_answer" || key === "cap_day" || key === "allowance") && costForm.test(value)) return value
  // The HTTP status of a provider call, or what stands for none (`timeout`, `unreachable`, `abandoned`).
  if (key === "status" && /^(?:\d{3}|[a-z_]{1,32}|-)$/.test(value)) return value
  if (searchFlags.has(key) && /^(?:True|False|true|false)$/.test(value)) return value === "True" || value === "true"
  return rejected
}

/**
 * The variables of the host the child is given, each only when set and not empty and passed unchanged: the local weights'
 * folder of each of the two jobs (SPEC-063, "Jobs"; SPEC-067). The jobs and the key come from the instance's models file,
 * which the child reads through `model_config.py`; the server reads neither the file nor a key.
 */
export const searchVariables = ["SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL"] as const

/**
 * The names of the first way of giving search its jobs and its key (SPEC-063): the two job descriptions, the key file's place
 * and the name of the variable that holds the key. They are retired (DEC-067): never passed to any step and never read by the
 * child; each one still set in the server's environment is named, never its value, at each spawn.
 */
export const retiredSearchVariables = ["SEARCH_EMBED_JOB", "SEARCH_RERANK_JOB", "SEARCH_KEY_FILE", "SEARCH_KEY_NAME"] as const

const isSet = (value: string | undefined): value is string => value !== undefined && value !== ""

/**
 * The child's environment, and nothing else of the server's: where it finds programs and its home, the variables of
 * `searchVariables` that are set, and the three flags that keep a model library from the network. No key of any
 * service, no `MEMORY_OS_*`. The token is added for the service alone.
 */
const offlineFlags = {
  HF_HUB_OFFLINE: "1",
  TRANSFORMERS_OFFLINE: "1",
  HF_HUB_DISABLE_TELEMETRY: "1",
  PYTHONDONTWRITEBYTECODE: "1"
} as const

/**
 * The server's wait for the search process to answer a question (SPEC-327 B0): a local answer model gets up to 75 seconds for the
 * answer and 75 for its check, 160 together, and the search before them takes about 25. The process keeps its own limits; this is the outer one.
 */
export const answerWaitMs = 195_000

export const searchEnvironment = (source: NodeJS.ProcessEnv): NodeJS.ProcessEnv => ({
  ...(source.PATH === undefined ? {} : { PATH: source.PATH }),
  ...(source.HOME === undefined ? {} : { HOME: source.HOME }),
  ...Object.fromEntries(searchVariables.flatMap((name) => {
    const value = source[name]
    return isSet(value) ? [[name, value]] : []
  })),
  ...offlineFlags,
  // SPEC-327 B1: as typed; the loader refuses a value other than `1`.
  ...(localModelsOnlyOf(source) === undefined ? {} : { [localModelsOnlyName]: localModelsOnlyOf(source) })
})

export const searchChild: ChildKind = {
  label: "search",
  directory: "search",
  contract,
  tokenVariable: "KOS_SEARCH_TOKEN",
  exitWithHostVariable: "KOS_SEARCH_EXIT_WITH_HOST",
  status: (body) => {
    const status = statusBody(body)
    const capabilities = detectCapabilities(status.capabilities)
    return {
      startedAt: status.started_at,
      capabilities: capabilities === undefined ? undefined : { ...capabilities, reader_version: capabilities.reader_version ?? status.cut_version },
      // The child has no model roles of the pipeline's kind.
      models: { text: false, page: false, flag: false },
      trace: {
        index_notes: status.index.notes, index_units: status.index.units, index_version: status.index_version,
        cut_version: status.cut_version, vectors: status.vectors.state,
        ...(status.reranker === undefined ? {} : { reranker: status.reranker.state })
      }
    }
  },
  classify: searchFields,
  // Each step holds what it needs. `sync` takes what the pipeline's install takes (main's `stepEnvironment`: the base, the
  // proxy and certificate names, uv's settings); `prepare` the base and the offline flags; neither holds a `SEARCH_*` name
  // or the models file's path, which reach `serve` alone, with the token.
  steps: ["sync", "migrate", "serve"],
  environment: (step, source, extras) => {
    if (step === "sync") return stepEnvironment("sync", source)
    const env: Record<string, string> = step === "serve" ? {} : { ...baseEnvironment(source), ...offlineFlags }
    if (step === "serve") {
      for (const [name, value] of Object.entries(searchEnvironment(source))) if (value !== undefined) env[name] = value
      // The instance's models file, the same path the pipeline's check and `serve` get; a path where nothing exists is the
      // child's no-file mode.
      if (extras?.configPath !== undefined) {
        env.KOS_MODELS_CONFIG = extras.configPath
        // SPEC-105: the folder of the graph's store, the one the graph run resolves (`GRAPH_DATA_DIR`, else `<DATA_DIR>/graph`;
        // `configPath` is `<realpath DATA_DIR>/models.toml`). A `GRAPH_DATA_DIR` that is not absolute is refused by the graph run,
        // so the child gets nothing and its graph is `not_configured`.
        const graphDirectory = source.GRAPH_DATA_DIR
        if (isSet(graphDirectory)) {
          if (isAbsolute(graphDirectory)) env.KOS_GRAPH_DATA_DIR = graphDirectory
        } else env.KOS_GRAPH_DATA_DIR = join(dirname(extras.configPath), "graph")
      }
      if (extras?.doorToken !== undefined) env[searchChild.tokenVariable] = extras.doorToken
    }
    return { env, names: Object.keys(env).sort() }
  },
  // At each spawn, whether it reaches ready or not: which of the override variables this start was given, never their values;
  // and the retired variables still set, by name.
  onSpawn: (source, trace) => {
    const given = (name: string) => isSet(source[name]) ? "set" : "unset"
    trace("Search", "SEARCH_JOBS", {
      operation_id: randomUUID(), embedding_model: given("SEARCH_EMBEDDING_MODEL"), reranker_model: given("SEARCH_RERANKER_MODEL")
    })
    for (const variable of retiredSearchVariables) {
      if (isSet(source[variable])) trace("Search", "SEARCH_VARIABLE_RETIRED", { operation_id: randomUUID(), variable }, 9)
    }
  }
}

const moduleDir = fileURLToPath(new URL("../../search/", import.meta.url))

export const searchLaunch: ChildLaunch = {
  cwd: moduleDir,
  sync: ["uv", "sync", "--locked"],
  capabilities: ["uv", "run", "--locked", "--no-sync", "--no-env-file", "kos-search", "capabilities"],
  // `prepare` takes the place of the pipeline's migration: it creates or opens the index (exit 3: in use).
  // No `uv run` reads an env file (`--no-env-file`), and no run step gets a `UV_*` (DEC-082): the child gets its step
  // environment plus what uv itself adds (`UV`, `VIRTUAL_ENV`, `UV_RUN_RECURSION_DEPTH`); uv still reads its own config files.
  migrate: (index) => ["uv", "run", "--locked", "--no-sync", "--no-env-file", "kos-search", "prepare", "--index", index],
  serve: (index) => ["uv", "run", "--locked", "--no-sync", "--no-env-file", "kos-search", "serve", "--index", index, "--port", "0"],
  // The first sync of this environment downloads torch.
  syncLimitMs: 30 * 60_000,
  migrateLimitMs: 5 * 60_000,
  startupMs: 30_000
}

/** The supervisor of a search the host was told not to run (`SEARCH_DISABLED`): nothing is spawned. */
export function disabledSearchProcess(workspace?: string): PipelineProcess {
  traceFor(workspace)("Search", "SEARCH_DISABLED", { operation_id: randomUUID(), reason: "disabled" })
  let phase: Phase = { state: "down", reason: "disabled" }
  const serverStartedAt = new Date().toISOString()
  return {
    phase: () => phase,
    health: () => ({ serverStartedAt, workerStartedAt: null, starts: 0, events: [] }),
    close: async () => { phase = { state: "stopping" } }
  }
}

// ---- The client of the child's interface --------------------------------------------------------------------------

class ChildUnreachable extends Schema.TaggedError<ChildUnreachable>()("Search/ChildUnreachable", {
  errorClass: Schema.String
}) {}

interface Child {
  readonly origin: string
  readonly token: string
  readonly generation: number
  readonly publisherId: string | undefined
  /** The pipeline's stream ID could not be read when this child was prepared: its index was kept (`--keep-publisher`), and nothing is sent
   * or removed until the ID is read and the index prepared again with the answer (SPEC-324, C3a). */
  readonly publisherUnknown: boolean
  readonly capabilities: ChildCapabilities | undefined
}

const Outcome = Schema.Literals(["indexed", "unchanged", "epoch_updated"])
const Publication = Schema.Struct({ publisher_id: Schema.String, seq: Schema.Int })
const Put = Schema.Struct({
  outcome: Outcome,
  publication_outcome: Schema.optionalKey(Schema.Literals(["applied", "unchanged", "stale"])),
  metadata: Schema.optionalKey(Schema.Struct({
    outcome: Schema.Literals(["accepted", "unchanged", "refused", "conflict"]),
    accepted_sha256: Schema.optionalKey(Schema.String), offered_sha256: Schema.optionalKey(Schema.String),
    reason: Schema.optionalKey(Schema.String)
  }))
})
const MetadataRefusal = Schema.Struct({ offered_sha256: Schema.String, reason: Schema.String, reader_version: Schema.Int })
const Listed = Schema.Struct({
  notes: Schema.Array(Schema.Struct({
    content_id: Schema.String, note_content_id: Schema.String, epoch: Schema.Int,
    publication: Schema.optionalKey(Publication),
    fragment_metadata_sha256: Schema.optionalKey(Schema.String),
    fragment_metadata_refusal: Schema.optionalKey(MetadataRefusal),
    without_vector: Schema.optionalKey(Schema.Int)
  })),
  next: Schema.NullOr(Schema.String),
  vectors: Schema.optionalKey(Schema.Struct({ state: Schema.String }))
})
type IndexedNote = typeof Listed.Type.notes[number]
const systemNow = () => Date.now()

// One request to the child, loopback and bearer token, the operation in its header. The body, when there is one, is JSON.
async function fetchChild(on: Child, method: string, path: string, operationId: string, body: unknown, signal: AbortSignal, bounded = false) {
  const response = await fetch(new URL(path, on.origin), {
    method,
    redirect: "error",
    signal,
    headers: {
      "Authorization": `Bearer ${on.token}`,
      "X-Operation-Id": operationId,
      ...(body === undefined ? {} : { "Content-Type": "application/json" })
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) })
  })
  if (bounded && (!response.headers.has("content-length") || response.headers.has("content-encoding") ||
      !(Number(response.headers.get("content-length")) <= 32_768))) {
    await response.body?.cancel()
    throw new Error("invalid_status")
  }
  const text = await response.text()
  let json: unknown
  try {
    json = JSON.parse(text)
  } catch {
    json = undefined
  }
  return { status: response.status, json }
}

const hexOf = (contentId: string) => contentId.slice("sha256:".length)
/** What the child is told of a content: the files outside the trash that hold it, and whether every holder is in the trash. */
interface Held {
  readonly files: ReadonlyArray<string>
  readonly inTrash: boolean
}
const noHolders: Held = { files: [], inTrash: false }

const sameList = (a: ReadonlyArray<string>, b: ReadonlyArray<string>) => a.length === b.length && a.every((value, index) => value === b[index])

const childFilters = (filters: SearchRequest["filters"]) => ({
  ...(filters.kinds === undefined ? {} : { kinds: filters.kinds }),
  ...(filters.docTypes === undefined ? {} : { doc_types: filters.docTypes }),
  ...(filters.people === undefined ? {} : { people: filters.people }),
  ...(filters.organizations === undefined ? {} : { organizations: filters.organizations }),
  ...(filters.places === undefined ? {} : { places: filters.places }),
  ...(filters.tags === undefined ? {} : { tags: filters.tags }),
  ...(filters.fileIds === undefined ? {} : { file_ids: filters.fileIds }),
  ...(filters.contentIds === undefined ? {} : { content_ids: filters.contentIds })
})

/** What the search layer needs, so that a test can give it a fake pipeline and its own child. */
export interface SearchDeps {
  readonly versionFiles?: ReturnType<SyncHistory["Service"]["versionFiles"]>
  readonly view: Pick<PipelineView["Service"], "availability" | "health" | "items" | "changes" | "note" | "searchPublisher" | "searchChanges">
  readonly store: LakeStore["Service"]
  readonly dataDir: string
  readonly blobDir: string
  readonly disabled: boolean
  readonly launch?: ChildLaunch
  readonly backoff?: Backoff
  readonly sleep?: (ms: number, signal: AbortSignal) => Promise<void>
  readonly env?: NodeJS.ProcessEnv
  /** The workspace this search serves: every line of its loops, its supervisor and its child's relay names it (SPEC-102). */
  readonly workspace?: string
  /** How often the pipeline's feed is read: at most 2 s (SPEC-063). */
  readonly followMs?: number
  /** How often the Lake's holders are looked at again, apart from a change the Lake reports. */
  readonly holdersMs?: number
  /** How often the loops look at what changed. */
  readonly tickMs?: number
  readonly now?: () => number
  /** The wait before a note whose sending failed is sent again; it doubles up to a minute. */
  readonly retryMs?: number
  /** How long a start of the child waits for a pipeline that is still starting before it prepares the index without it. */
  readonly pipelineWaitMs?: number
}

export const make = Effect.fnUntraced(function*(deps: SearchDeps): Effect.fn.Return<SearchApi, never, Scope.Scope> {
  const followMs = deps.followMs ?? 2_000
  // The Lake's own changes, trash included, reach the loop through the subscription; this look is a fallback.
  const holdersMs = deps.holdersMs ?? 10_000
  const tickMs = deps.tickMs ?? 100
  const clock = deps.now ?? systemNow
  const retryMs = deps.retryMs ?? 2_000
  const log = traceFor(deps.workspace)
  const trace = (block: string, fields: TraceFields, importance = 8) => log("Search", block, fields, importance)

  let child: Child | undefined
  let generation = 0
  let lastCounts = { notes: 0, units: 0, pendingVectors: 0 }

  // What the server wants indexed and has not sent yet, with when the retry loop may try it (a send in hand removes it).
  const pending = new Map<string, { attempts: number; due: number; since: number }>()
  // Why the child refused a content's note for good; kept in memory only, set and cleared in `deliver`. After a restart the comparison sends it again.
  const refusals = new Map<string, { readonly note: string | undefined; readonly reason: string }>()
  let latestError: SearchObservation["latestError"] = null
  let active = 0
  // The Lake's holders as the child last had them from this server: the files and the trash mark of each content.
  const sentHolders = new Map<string, Held>()
  const holdersLock = Semaphore.makeUnsafe(1)
  let baselined = 0
  let holdersFailing = false
  // After a failed send of holders: when to try again, and how long the next wait is.
  let holdersRetryAt = 0
  let holdersDelay = 2_000
  let skippedHolders = 0
  // What the first reconciliation saw: the generation of the child and the pipeline worker's stamp.
  let reconciledKey: string | undefined
  let currentKey: string | undefined
  let attemptDelay = 2_000
  let retryAt = 0
  let feedPosition = 0
  let feedReset = false
  const itemContents = new Map<string, string>()
  let itemsCursor = 0
  let nextFollow = 0
  let nextPublisherCheck = 0
  let holdersDirty = true
  let holdersAt = 0

  const launch = deps.launch ?? searchLaunch
  const publisher = deps.view.searchPublisher?.pipe(Effect.option)
  const runPromise = Effect.runPromiseWith(yield* Effect.context<never>())
  let executableSupportsOrdered = false
  let closing = false
  const pipelineWaitMs = deps.pipelineWaitMs ?? 120_000
  // The index is prepared for the pipeline's own stream of publications, which only a ready pipeline names. The pipeline
  // and this child start together, and when this one is quicker (warm environments, a workspace created on a running
  // server) a prepare without the stream's ID would be closed again as soon as the pipeline is ready, its index emptied
  // (`publisher_changed`). So a start waits, at most `pipelineWaitMs`, while the pipeline is still starting; a pipeline that
  // is down or stopping is not waited for, and the step loop still corrects a stream that changes later.
  const pipelineStarted = Effect.gen(function*() {
    const began = clock()
    let state = (yield* deps.view.availability).state
    if (state !== "starting") return
    while (state === "starting" && !closing && clock() - began < pipelineWaitMs) {
      yield* Effect.sleep(tickMs)
      state = (yield* deps.view.availability).state
    }
    trace("PREPARE_WAITED_FOR_PIPELINE", { pipeline: state, elapsed_ms: clock() - began })
  })
  const start = () => {
    let preparedPublisherId: string | undefined
    let preparedUnknown = false
    return startPipelineProcess({
      dataDir: deps.dataDir,
      blobDir: deps.blobDir,
      child: searchChild,
      launch,
      ...(deps.backoff === undefined ? {} : { backoff: deps.backoff }),
      ...(deps.sleep === undefined ? {} : { sleep: deps.sleep }),
      ...(deps.env === undefined ? {} : { env: deps.env }),
      ...(deps.workspace === undefined ? {} : { workspace: deps.workspace }),
      stopBound: {
        failedStarts: retrySettingsFrom(deps.env ?? process.env).supervisorFailedStarts,
        windowMs: retrySettingsFrom(deps.env ?? process.env).supervisorWindowMs
      },
      stoppedRepeating: (stopped) => {
        const settings = retrySettingsFrom(deps.env ?? process.env)
        try {
          recordDiagnostic(deps.dataDir, { stage: "search", code: stopped.code, counts: { failed_starts: stopped.failedStarts }, release: releaseCommit() },
            { maxRecords: settings.diagnosticsMaxRecords, maxBytes: settings.diagnosticsMaxBytes })
        } catch {
          trace("DIAGNOSTIC_FAILED", { reason: "unwritable" }, 10)   // the supervisor goes on
        }
      },
      migration: async (instance, capabilities) => {
        executableSupportsOrdered = capabilities !== null && executableCapabilities(capabilities) !== undefined
        preparedPublisherId = undefined
        preparedUnknown = false
        // A question about the program's capabilities that failed is not known, not "none": the index is kept like for an unread ID.
        if (capabilities === null && publisher !== undefined) preparedUnknown = true
        else if (executableSupportsOrdered && publisher !== undefined) {
          await runPromise(pipelineStarted)
          const observed = await runPromise(publisher)
          if (observed._tag === "Some") preparedPublisherId = observed.value ?? undefined
          else preparedUnknown = true       // not known is not "none": the index is kept (C3a)
        }
        const command = launch.migrate(instance)
        trace("PREPARE_PUBLISHER", { publisher: preparedUnknown ? "unknown" : preparedPublisherId === undefined ? "none" : "known" })
        return preparedUnknown ? [...command, "--keep-publisher"]
          : preparedPublisherId === undefined ? command : [...command, "--publisher-id", preparedPublisherId]
      },
      ready: (ready) => {
        if (closing) return
        generation += 1
        active = 0
        child = { origin: ready.origin, token: ready.token, generation, publisherId: preparedPublisherId, publisherUnknown: preparedUnknown,
          capabilities: detectCapabilities(ready.capabilities) }
        // The running program answers for itself what the failed question could not: the step loop then asks for the ID.
        if (preparedUnknown && !executableSupportsOrdered) executableSupportsOrdered = child.capabilities !== undefined
      },
      exited: () => { child = undefined }
    })
  }
  let supervisor = deps.disabled ? disabledSearchProcess(deps.workspace) : start()
  const unregisterControl = registerService(deps.workspace ?? "-", "search", {
    stopped: () => {
      const stopped = supervisor.stopped?.()
      return stopped ? { code: stopped.code, at: stopped.at, count: stopped.failedStarts } : null
    },
    resume: () => supervisor.resume?.() ?? false
  })
  const stop = () => {
    closing = true
    child = undefined
    return supervisor.close()
  }
  const onSignal = () => { void stop() }
  globalThis.process.once("SIGINT", onSignal)
  globalThis.process.once("SIGTERM", onSignal)
  yield* Effect.addFinalizer(() => Effect.promise(() => {
    unregisterControl()
    globalThis.process.removeListener("SIGINT", onSignal)
    globalThis.process.removeListener("SIGTERM", onSignal)
    return stop()
  }))

  const stateNow = (): SearchState => {
    const phase = supervisor.phase()
    if (phase.state === "ready") return child === undefined ? { state: "starting" } : { state: "ready" }
    return phase
  }

  // ---- calls ----------------------------------------------------------------------------------------------------

  const call = (on: Child, method: string, path: string, operationId: string, body?: unknown, timeoutMs = 120_000) =>
    Effect.tryPromise({
      try: (signal) => fetchChild(on, method, path, operationId, body, AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)])),
      catch: (error) => new ChildUnreachable({ errorClass: error instanceof Error ? error.name : typeof error })
    })

  // The notes the child indexes, by content ID.
  const listIndexed = Effect.fnUntraced(function*(on: Child) {
    const held = new Map<string, IndexedNote>()
    let after: string | null = null
    while (true) {
      const path: string = after === null ? "/v1/notes?limit=1000" : `/v1/notes?limit=1000&after=${encodeURIComponent(after)}`
      const answer = yield* call(on, "GET", path, randomUUID())
      if (answer.status !== 200) return yield* new ChildUnreachable({ errorClass: `status_${answer.status}` })
      const page = yield* Schema.decodeUnknownEffect(Listed)(answer.json).pipe(
        Effect.mapError(() => new ChildUnreachable({ errorClass: "invalid_answer" }))
      )
      for (const entry of page.notes) held.set(entry.content_id, entry)
      if (page.next === null || page.next === after) return held
      after = page.next
    }
  })

  // ---- the Lake's holders ----------------------------------------------------------------------------------------

  // Every content that has a holder or is in the trash, with its holders' file IDs sorted: files that have it as their
  // current version and are neither gone nor in the trash. A content whose every holding file is in the trash has no
  // holder and carries the mark. The split is FileTrash.ts's, the one every path asks (SPEC-094).
  const desiredHolders = () => {
    const found = new Map<string, Held>()
    for (const [contentId, holders] of holdersByContent(deps.store)) {
      const files = holders.open.filter((file) => !file.gone).map((file) => file.id)
      const inTrash = holders.open.length === 0 && holders.trashed.length > 0
      if (files.length > 0 || inTrash) found.set(contentId, { files, inTrash })
    }
    // The Lake takes any string as a content ID; the child refuses a whole batch for one that is not the app's form.
    let skipped = 0
    for (const file of deps.store.run(Queries.allFiles)) {
      if (file.version !== null && !file.gone && !contentIdForm.test(file.version.contentId)) skipped += 1
    }
    if (skipped !== skippedHolders) {
      skippedHolders = skipped
      if (skipped > 0) trace("HOLDERS_SKIPPED", { operation_id: randomUUID(), files: skipped, reason: "invalid_content_id" }, 10)
    }
    return found
  }

  // Sends the holders of these contents, a thousand at a time. Gives whether every batch was taken.
  const putHolders = Effect.fnUntraced(function*(
    on: Child, contents: ReadonlyArray<readonly [string, Held]>, history?: ReadonlyMap<string, ReadonlyArray<string>>
  ) {
    for (let from = 0; from < contents.length; from += 1000) {
      const batch = contents.slice(from, from + 1000)
      const operationId = randomUUID()
      const started = performance.now()
      const answer = yield* call(on, "PUT", "/v1/holders", operationId, {
        contents: batch.map(([contentId, held]) => ({
          content_id: contentId, file_ids: held.files, ...(held.inTrash ? { in_trash: true } : {}),
          ...(history?.has(contentId) ? { history_file_ids: history.get(contentId) } : {})
        }))
      }).pipe(Effect.result)
      if (answer._tag === "Failure" || answer.success.status !== 200 ||
        (answer.success.json as { updated?: number } | undefined)?.updated !== batch.length) {
        if (!holdersFailing) {
          trace("HOLDERS_SEND_FAILED", {
            operation_id: operationId, contents: batch.length,
            reason: answer._tag === "Failure" ? "search_unavailable" : "refused",
            ...(answer._tag === "Failure" ? {} : { status: answer.success.status })
          }, 10)
        }
        holdersFailing = true
        holdersRetryAt = clock() + holdersDelay
        holdersDelay = Math.min(holdersDelay * 2, 30_000)
        return false
      }
      holdersFailing = false
      holdersDelay = 2_000
      for (const [contentId, held] of batch) {
        // A content in the trash stays remembered with its mark, so that a restore sends it again without it.
        if (held.files.length === 0 && !held.inTrash) sentHolders.delete(contentId)
        else sentHolders.set(contentId, held)
      }
      trace("HOLDERS_SENT", {
        operation_id: operationId, contents: batch.length,
        files: batch.reduce((total, [, held]) => total + held.files.length, 0),
        in_trash: batch.reduce((total, [, held]) => total + (held.inTrash ? 1 : 0), 0),
        elapsed_ms: Math.round(performance.now() - started)
      })
    }
    return true
  })

  // The holders of every content the Lake or the index knows: an empty list for a content that has none now.
  const sendAllHolders = Effect.fnUntraced(function*(
    on: Child, indexed?: Iterable<string>, history?: ReadonlyMap<string, ReadonlyArray<string>>
  ) {
    return yield* holdersLock.withPermit(Effect.gen(function*() {
      const known = indexed === undefined ? (yield* listIndexed(on).pipe(Effect.result)) : undefined
      if (known !== undefined && known._tag === "Failure") {
        holdersRetryAt = clock() + holdersDelay
        holdersDelay = Math.min(holdersDelay * 2, 30_000)
        return { ok: false, sent: 0 }
      }
      // Cleared before the Lake is read, not after the send: a trash or a change that lands while the batches go out
      // marks the holders dirty again and is sent at the next look, instead of being forgotten until the fallback.
      holdersDirty = false
      const desired = desiredHolders()
      const targets = new Set<string>([...desired.keys(), ...sentHolders.keys()])
      if (history !== undefined) for (const contentId of history.keys()) targets.add(contentId)
      for (const contentId of indexed ?? (known !== undefined && known._tag === "Success" ? known.success.keys() : [])) targets.add(contentId)
      const all = [...targets].sort().map((contentId) => [contentId, desired.get(contentId) ?? noHolders] as const)
      const ok = yield* putHolders(on, all, history)
      if (ok && child !== undefined && child.generation === on.generation) baselined = on.generation
      holdersAt = clock()
      return { ok, sent: ok ? all.length : 0 }
    }))
  })

  // What changed in the Lake since the holders were last sent.
  const sendChangedHolders = Effect.fnUntraced(function*(on: Child) {
    yield* holdersLock.withPermit(Effect.gen(function*() {
      if (baselined !== on.generation) return
      const now = clock()
      if (!holdersDirty && now - holdersAt < holdersMs) return
      holdersDirty = false
      holdersAt = now
      const desired = desiredHolders()
      const changed: Array<readonly [string, Held]> = []
      for (const [contentId, held] of desired) {
        const before = sentHolders.get(contentId)
        if (before === undefined || before.inTrash !== held.inTrash || !sameList(before.files, held.files)) changed.push([contentId, held])
      }
      for (const contentId of sentHolders.keys()) if (!desired.has(contentId)) changed.push([contentId, noHolders])
      if (changed.length === 0) return
      const ok = yield* putHolders(on, changed)
      // A failed send is seen again at the next look.
      if (!ok) holdersDirty = true
    }))
  })

  const unsubscribe = deps.store.subscribe(deps.store.live(Queries.allFiles), () => { holdersDirty = true })
  yield* Effect.addFinalizer(() => Effect.sync(unsubscribe))

  // ---- notes ----------------------------------------------------------------------------------------------------

  type Sent =
    | { readonly kind: "sent"; readonly outcome: typeof Outcome.Type }
    | { readonly kind: "failed"; readonly retryable: boolean; readonly unreachable: boolean; readonly reason: string; readonly note?: string }
    | { readonly kind: "none" }

  // One content's note, read from the pipeline and put to the child under an operation of its own.
  const sendNote = Effect.fnUntraced(function*(on: Child, contentId: string, indexedHeld?: IndexedNote): Effect.fn.Return<Sent> {
    let indexed = indexedHeld
    const operationId = randomUUID()
    const digest = hexOf(contentId)
    const started = performance.now()
    // The note the refusal is about, once the pipeline has given it.
    let refusedNote: string | undefined
    const failed = (reason: string, retryable: boolean, unreachable = false): Sent => {
      latestError = { at: DateTime.formatIso(DateTime.makeUnsafe(clock())), reason: "note_send_failed" }
      trace("NOTE_SEND_FAILED", { operation_id: operationId, digest, reason, retryable }, 10)
      return { kind: "failed", retryable, unreachable, reason, ...(refusedNote === undefined ? {} : { note: refusedNote }) }
    }
    const ordered = on.publisherId !== undefined
    const read = yield* deps.view.note(contentId, ordered).pipe(Effect.result)
    if (read._tag === "Failure") {
      const error = read.failure
      return error.reason === "note_digest_mismatch" ? failed("note_digest_mismatch", false) : failed("note_unavailable", error.retryable)
    }
    const note = read.success
    // The pipeline has no note for it now: nothing to index.
    if (!note.found) return { kind: "none" }
    const noteContentId = `sha256:${note.sha256}`
    refusedNote = noteContentId
    if (ordered && (note.publisherId !== on.publisherId || note.publicationSeq === undefined || on.capabilities === undefined)) {
      return failed("publication_unavailable", true)
    }
    // C3a: an index that holds this note from a later stream position, or from the same one with another text, belongs to a store that was put
    // back from a copy. Compared with the number of the note just fetched, not of the listed row. The note goes out first and is then sent;
    // when the removal fails the note stays in the queue. A note without a number does not meet the condition.
    if (ordered && indexed?.publication?.publisher_id === on.publisherId && note.publicationSeq !== undefined &&
        (indexed.publication.seq > note.publicationSeq ||
         (indexed.publication.seq === note.publicationSeq && indexed.note_content_id !== noteContentId))) {
      const removal = yield* call(on, "DELETE", `/v1/notes/${encodeURIComponent(contentId)}`, operationId).pipe(Effect.result)
      if (removal._tag === "Failure" || removal.success.status !== 200 && removal.success.status !== 404) return failed("search_unavailable", true, removal._tag === "Failure")
      trace("NOTE_REMOVED_FOR_RESEND", { operation_id: operationId, digest, indexed_seq: indexed.publication.seq, seq: note.publicationSeq })
      indexed = undefined
    }
    const body = {
      note_content_id: noteContentId, epoch: note.epoch, markdown: note.markdown,
      ...(ordered ? { publication: { publisher_id: on.publisherId, seq: note.publicationSeq } } : {})
    }
    const offer = ordered ? note.fragmentMetadata : undefined
    const sizeLimit = on.capabilities?.max_note_request_bytes ?? 0
    const fits = (value: unknown) => Buffer.byteLength(JSON.stringify(value)) <= sizeLimit
    const full = offer === undefined ? undefined : { ...body, fragment_metadata: offer }
    const compact = offer === undefined ? undefined : {
      ...body, fragment_metadata: { version: offer.version, sha256: offer.sha256, omitted: "too_large" }
    }
    const fallback = compact !== undefined && fits(compact) ? compact : body
    const target = `/v1/notes/${encodeURIComponent(contentId)}`
    const putNote = (payload: unknown) => call(on, "PUT", target, operationId, payload).pipe(Effect.result)
    let payload = full !== undefined && fits(full) ? full : fallback
    if (offer !== undefined && payload === body && indexed?.note_content_id === noteContentId &&
        indexed.epoch === note.epoch && indexed.publication?.publisher_id === note.publisherId &&
        indexed.publication?.seq === note.publicationSeq) {
      trace("NOTE_METADATA_OMITTED", { operation_id: operationId, digest, epoch: note.epoch, reason: "metadata_request_too_large",
        offered_sha256: offer.sha256 })
      return { kind: "sent", outcome: "unchanged" }
    }
    let answer = yield* putNote(payload)
    if (answer._tag === "Success" && answer.success.status === 413 && payload === full) {
      payload = fallback
      answer = yield* putNote(payload)
    }
    if (answer._tag === "Success" && answer.success.status === 413 && payload === compact) {
      answer = yield* putNote(body)
    }
    if (answer._tag === "Failure") return failed("search_unavailable", true, true)
    const { status, json } = answer.success
    if (status === 503) return failed("search_unavailable", true, true)
    if (status === 409) {
      const reason = (json as { error?: string } | undefined)?.error
      return failed(reason === "source_content_mismatch" || reason === "publication_conflict" || reason === "publisher_mismatch"
        ? reason : "note_digest_mismatch", false)
    }
    if (status !== 200) return failed("refused", status >= 500)
    const put = yield* Schema.decodeUnknownEffect(Put)(json).pipe(Effect.result)
    if (put._tag === "Failure") return failed("refused", false)
    trace("NOTE_SENT", {
      operation_id: operationId, digest, epoch: note.epoch, note_sha256: note.sha256, outcome: put.success.outcome,
      publication_outcome: put.success.publication_outcome, metadata_outcome: put.success.metadata?.outcome,
      accepted_sha256: put.success.metadata?.accepted_sha256, offered_sha256: put.success.metadata?.offered_sha256,
      metadata_reason: put.success.metadata?.reason,
      elapsed_ms: Math.round(performance.now() - started)
    })
    return { kind: "sent", outcome: put.success.outcome }
  })

  const later = (attempts: number) => clock() + Math.min(retryMs * 2 ** (attempts - 1), 60_000)

  // A send and what it means for the pending set. Gives the result.
  // What the index held for a content at the last comparison, kept for a note whose sending was tried again: the stale check of C3a needs it
  // there too. It goes when the note is sent or when there is none to send.
  const heldAtComparison = new Map<string, IndexedNote>()
  const deliver = Effect.fnUntraced(function*(on: Child, contentId: string, indexed?: IndexedNote) {
    const result = yield* sendNote(on, contentId, indexed ?? heldAtComparison.get(contentId))
    if (result.kind !== "failed") heldAtComparison.delete(contentId)
    if (result.kind === "failed" && !result.retryable) refusals.set(contentId, { note: result.note, reason: result.reason })
    else refusals.delete(contentId)
    if (result.kind === "failed" && result.retryable) {
      const before = pending.get(contentId)
      const attempts = (before?.attempts ?? 0) + 1
      pending.set(contentId, { attempts, due: later(attempts), since: before?.since ?? clock() })
    } else {
      pending.delete(contentId)
    }
    return result
  })

  // ---- reconciliation ---------------------------------------------------------------------------------------------

  // Every item the pipeline has, by receipt: the contents with a note, and the item IDs of all.
  const walkItems = Effect.fnUntraced(function*(on: Child) {
    const notes = new Map<string, { readonly epoch: number; readonly noteContentId: string;
      readonly publicationSeq: number | undefined; readonly fragmentMetadataSha256: string | undefined }>()
    const items = new Map<string, string>()
    // Files that are read again: they have no note now, and what the index holds is of the one from before.
    const again = new Set<string>()
    let after = 0
    let head: number | undefined
    while (true) {
      const page = yield* deps.view.items({ after, limit: 1000,
        ...(on.publisherId === undefined ? {} : { includeFragmentMetadata: true }) })
      if (on.publisherId !== undefined && page.publisherId !== on.publisherId) {
        return yield* new ChildUnreachable({ errorClass: "publisher_changed" })
      }
      head ??= page.head
      for (const row of page.rows) {
        if (row.itemId !== null) items.set(row.itemId, row.contentId)
        if (row.note === null && row.previousNote && row.convert.state === "waiting") again.add(row.contentId)
        if (row.note !== null) notes.set(row.contentId, { epoch: row.epoch, noteContentId: `sha256:${row.note.sha256}`,
          publicationSeq: row.publicationSeq, fragmentMetadataSha256: row.fragmentMetadataSha256 })
      }
      if (!page.more) return { notes, items, again, head, cursor: page.next }
      if (page.next <= after) return yield* new ChildUnreachable({ errorClass: "items_not_advancing" })
      after = page.next
    }
  })

  const reconcile = Effect.fnUntraced(function*(on: Child, trigger: string): Effect.fn.Return<boolean> {
    const operationId = randomUUID()
    const started = performance.now()
    trace("RECONCILE_STARTED", { operation_id: operationId, trigger })
    const stats = { pipeline_notes: 0, indexed_before: 0, sent: 0, epoch_updated: 0, unchanged: 0, removed: 0, failed: 0, holders_sent: 0, history_links: 0 }
    const finish = (reason?: string) => {
      trace("RECONCILE_FINISHED", {
        operation_id: operationId, trigger, ...stats, ...(reason === undefined ? {} : { reason }),
        elapsed_ms: Math.round(performance.now() - started)
      }, reason === undefined ? 9 : 10)
      return reason === undefined
    }

    const walk = yield* walkItems(on).pipe(Effect.result)
    const indexed = yield* listIndexed(on).pipe(Effect.result)
    if (indexed._tag === "Failure") {
      stats.failed += 1
      return finish("search_unavailable")
    }
    const held = indexed.success
    stats.indexed_before = held.size
    heldAtComparison.clear()
    for (const [contentId, entry] of held) heldAtComparison.set(contentId, entry)
    // Older rebuilds could lose note_files even when every note is up to date. Repair those links
    // from this workspace's events. Only the live Lake determines current holders and trash.
    const history = new Map<string, string[]>()
    if (walk._tag === "Success" && deps.versionFiles !== undefined) {
      const versions = yield* deps.versionFiles.pipe(Effect.result)
      if (versions._tag === "Failure") {
        stats.failed += 1
        return finish(versions.failure)
      }
      for (const { contentId, fileId } of versions.success) {
        if (!walk.success.notes.has(contentId) && !walk.success.again.has(contentId)) continue
        if (typeof fileId !== "string" || fileId.length === 0 || fileId.length > 200) {
          stats.failed += 1
          return finish("history_unreadable")
        }
        const files = history.get(contentId) ?? []
        files.push(fileId)
        history.set(contentId, files)
      }
    }
    const holders = yield* sendAllHolders(on, held.keys(), history)
    stats.holders_sent = holders.sent
    if (!holders.ok) {
      stats.failed += 1
      return finish("holders_failed")
    }
    for (const files of history.values()) stats.history_links += files.length
    if (walk._tag === "Failure") {
      // No complete view of the pipeline: nothing is removed, and the walk is tried again later.
      stats.failed += 1
      return finish("pipeline_unreadable")
    }
    const { notes, items, again, head, cursor } = walk.success
    stats.pipeline_notes = notes.size
    itemContents.clear()
    for (const [itemId, contentId] of items) itemContents.set(itemId, contentId)
    itemsCursor = cursor
    // The feed from the head the first page saw: what happened since is read again, which is harmless.
    feedPosition = head ?? feedPosition
    feedReset = false

    // What the index lacks, or holds as another note or run.
    const wanted: Array<string> = []
    pending.clear()
    for (const [contentId, note] of [...notes].sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0)) {
      const have = held.get(contentId)
      // A fill is tied to the held version. Replaying the same bytes without an offer cannot erase accepted metadata.
      if (have === undefined || have.epoch !== note.epoch || have.note_content_id !== note.noteContentId) {
        wanted.push(contentId)
      } else if (on.publisherId !== undefined) {
        const samePublication = have.publication?.publisher_id === on.publisherId && have.publication.seq === note.publicationSeq
        const sha = note.fragmentMetadataSha256
        const seenOffer = sha === undefined || have.fragment_metadata_sha256 === sha ||
          (have.fragment_metadata_refusal?.offered_sha256 === sha &&
            have.fragment_metadata_refusal.reader_version === on.capabilities?.reader_version)
        if (!samePublication || !seenOffer) wanted.push(contentId)
      }
    }
    for (const contentId of wanted) pending.set(contentId, { attempts: 0, due: clock(), since: pending.get(contentId)?.since ?? clock() })
    let aborted = false
    for (const contentId of wanted) {
      if (aborted) break
      const result = yield* deliver(on, contentId, held.get(contentId))
      if (result.kind === "sent") {
        stats.sent += 1
        if (result.outcome === "epoch_updated") stats.epoch_updated += 1
        if (result.outcome === "unchanged") stats.unchanged += 1
      } else if (result.kind === "failed") {
        stats.failed += 1
        if (result.unreachable) aborted = true
      }
    }
    // A content the pipeline has no note for, after a walk that read everything: removed from the index.
    if (!aborted) {
      for (const contentId of held.keys()) {
        if (notes.has(contentId) || again.has(contentId)) continue
        const operationOfRemoval = randomUUID()
        const removal = yield* call(on, "DELETE", `/v1/notes/${encodeURIComponent(contentId)}`, operationOfRemoval).pipe(Effect.result)
        if (removal._tag === "Failure") {
          stats.failed += 1
          aborted = true
          break
        }
        if (removal.success.status === 200) stats.removed += 1
        else stats.failed += 1
      }
    }
    if (aborted) return finish("search_unavailable")
    return finish()
  })

  // ---- following the feed ---------------------------------------------------------------------------------------

  // Reads the item pages after the last one seen, for an item the map does not know.
  const refreshItems = Effect.fnUntraced(function*(on: Child) {
    while (true) {
      const page = yield* deps.view.items({ after: itemsCursor, limit: 1000,
        ...(on.publisherId === undefined ? {} : { includeFragmentMetadata: true }) })
      if (on.publisherId !== undefined && page.publisherId !== on.publisherId) return
      for (const row of page.rows) if (row.itemId !== null) itemContents.set(row.itemId, row.contentId)
      if (page.next <= itemsCursor) return
      itemsCursor = page.next
      if (!page.more) return
    }
  })

  const follow = Effect.fnUntraced(function*(on: Child) {
    while (true) {
      const changes = on.publisherId !== undefined && deps.view.searchChanges !== undefined ? deps.view.searchChanges : deps.view.changes
      const feed = yield* changes(feedPosition, 200).pipe(Effect.result)
      if (feed._tag === "Failure") return
      const page = feed.success
      // A position that went back is a new store: everything is looked at again.
      if (page.next_event < feedPosition) {
        feedReset = true
        return
      }
      const written = new Set<string>()
      for (const event of page.items) if (event.change === "note_written" || event.change === "fragment_metadata_written") written.add(event.item_id)
      if ([...written].some((itemId) => !itemContents.has(itemId))) yield* refreshItems(on).pipe(Effect.ignore)
      const contents = new Set<string>()
      for (const itemId of written) {
        const contentId = itemContents.get(itemId)
        if (contentId !== undefined) contents.add(contentId)
      }
      for (const contentId of contents) pending.set(contentId, { attempts: 0, due: clock(), since: pending.get(contentId)?.since ?? clock() })
      for (const contentId of contents) {
        const result = yield* deliver(on, contentId)
        if (result.kind === "failed" && result.unreachable) break
      }
      feedPosition = page.next_event
      if (!page.more_items) return
    }
  })

  // The notes whose sending failed, tried again when their time comes.
  const retryDue = Effect.fnUntraced(function*(on: Child) {
    const now = clock()
    for (const [contentId, entry] of [...pending]) {
      if (entry.due > now) continue
      const result = yield* deliver(on, contentId)
      if (result.kind === "failed" && result.unreachable) return
    }
  })

  // ---- the loops --------------------------------------------------------------------------------------------------

  // The index retry of the Operations view: the child's vector job probes now, and every pending delivery is due now.
  const retryIndex = Effect.fnUntraced(function*(operationId: string) {
    const on = child
    if (on === undefined) return yield* new SearchUnavailable({ state: { state: "down", reason: "worker_unavailable" } })
    const answer = yield* call(on, "POST", "/v1/vectors/retry", operationId, undefined, 10_000).pipe(Effect.result)
    const probing = answer._tag === "Success" && answer.success.status === 200 &&
      (answer.success.json as { outcome?: string } | undefined)?.outcome === "probing"
    const now = clock()
    for (const [contentId, entry] of [...pending]) pending.set(contentId, { ...entry, due: now })
    const before = pending.size
    yield* retryDue(on).pipe(Effect.ignore)
    return { probing, resent: Math.max(before - pending.size, 0) }
  })

  const step = Effect.fnUntraced(function*() {
    const on = child
    if (on === undefined) return
    // SPEC-324, B5: while an update closes the app, no index delivery is sent (the updater's marker).
    if (updatePaused()) return
    const [availability, health] = yield* Effect.all([deps.view.availability, deps.view.health])
    const key = `${on.generation}:${health.starts}:${health.workerStartedAt ?? ""}`
    currentKey = key
    if (availability.state !== "ready") return
    const now = clock()
    if (executableSupportsOrdered && publisher !== undefined && now >= nextPublisherCheck) {
      nextPublisherCheck = now + followMs
      const observed = yield* publisher
      if (observed._tag === "Some" && (on.publisherUnknown || (observed.value ?? undefined) !== on.publisherId)) {
        // The index belongs to the prepared SQLite stream. Close its child before preparing a different stream.
        child = undefined
        currentKey = undefined
        yield* Effect.promise(async () => {
          await supervisor.close()
          if (!closing) supervisor = start()
        })
        return
      }
    }
    // The ID is still not known: the index is kept as it is, and nothing is sent or removed until it is read (C3a).
    if (on.publisherUnknown) return
    if (reconciledKey !== key || feedReset) {
      if (now < retryAt) return
      const trigger = feedReset ? "feed_reset" : reconciledKey === undefined || !reconciledKey.startsWith(`${on.generation}:`)
        ? "search_ready"
        : "pipeline_ready"
      const done = yield* reconcile(on, trigger)
      if (done) {
        reconciledKey = key
        attemptDelay = 2_000
        retryAt = 0
        nextFollow = clock() + followMs
      } else {
        retryAt = clock() + attemptDelay
        attemptDelay = Math.min(attemptDelay * 2, 30_000)
      }
      return
    }
    yield* retryDue(on)
    if (now >= nextFollow) {
      nextFollow = now + followMs
      yield* follow(on)
    }
  })

  const unexpected = (where: string) => (cause: unknown) =>
    Effect.sync(() => trace("SEARCH_LOOP_FAILED", {
      operation_id: randomUUID(), reason: where, error_class: String(cause instanceof Error ? cause.constructor.name : typeof cause)
    }, 10))

  const forever = (where: string, work: () => Effect.Effect<void>) =>
    Effect.forever(Effect.sleep(tickMs).pipe(
      Effect.andThen(Effect.suspend(work)),
      Effect.catchCause((cause) => unexpected(where)(cause))
    ))

  yield* Effect.forkScoped(forever("sync", () => step()))
  yield* Effect.forkScoped(forever("holders", () => {
    const on = child
    // After a failed send the loop waits before it asks the child again.
    if (clock() < holdersRetryAt) return Effect.void
    return on === undefined ? Effect.void : baselined !== on.generation ? sendAllHolders(on).pipe(Effect.asVoid) : sendChangedHolders(on)
  }))

  // ---- what is read ----------------------------------------------------------------------------------------------

  const progress = Effect.sync((): IndexProgress => ({
    ...lastCounts,
    pendingNotes: pending.size,
    complete: child !== undefined && baselined === child.generation && !feedReset && !holdersFailing &&
      reconciledKey !== undefined && reconciledKey === currentKey && pending.size === 0
  }))

  // The answer (SPEC-091): the child searches itself when it holds no search of the one the page shows, then writes the answer;
  // the limit is the child's own 30 s for the model and its search of about 25 s, with margin.
  const answer: NonNullable<SearchApi["answer"]> = Effect.fnUntraced(function*(operationId, request) {
    const on = child
    if (on === undefined) return yield* new SearchUnavailable({ state: stateNow() })
    const reply = yield* call(on, "POST", "/v1/answer", operationId, {
      ...(request.searchOperationId === undefined ? {} : { search_operation_id: request.searchOperationId }),
      query: request.query, limit: request.limit, units_per_note: request.unitsPerNote, versions: request.versions,
      filters: childFilters(request.filters),
      ...(request.graph === undefined ? {} : { graph: request.graph })
    }, answerWaitMs).pipe(Effect.result)
    if (reply._tag === "Failure") {
      return yield* new SearchUnavailable({ state: { state: "down", reason: "unreachable" } })
    }
    const { status, json } = reply.success
    if (status === 503) return yield* new SearchUnavailable({ state: { state: "stopping" } })
    if (status !== 200) return yield* new SearchQueryFailed({ reason: `child_status_${status}`, errorClass: "ChildStatus" })
    const decoded = yield* Schema.decodeUnknownEffect(ChildAnswerBody)(json).pipe(
      Effect.mapError(() => new SearchQueryFailed({ reason: "invalid_answer", errorClass: "ChildAnswer" }))
    )
    if (decoded.index !== undefined) lastCounts = decoded.index
    return decoded
  })

  const answerStatus: Effect.Effect<AnswerStatus> = Effect.gen(function*() {
    const on = child
    if (on === undefined) return { state: "starting" } as const
    const reply = yield* call(on, "GET", "/v1/status", randomUUID(), undefined, 10_000).pipe(Effect.result)
    if (reply._tag === "Failure" || reply.success.status !== 200) return { state: "starting" } as const
    const decoded = Schema.decodeUnknownOption(ChildAnswerStatus)(reply.success.json)
    if (decoded._tag === "None" || decoded.value.answer === undefined) return { state: "not_configured" } as const
    const { state, reason } = decoded.value.answer
    return reason === undefined ? { state } : { state, reason }
  })

  const query: SearchApi["query"] = Effect.fnUntraced(function*(operationId, request) {
    const on = child
    if (on === undefined) return yield* new SearchUnavailable({ state: stateNow() })
    const answer = yield* call(on, "POST", "/v1/search", operationId, {
      query: request.query, limit: request.limit, units_per_note: request.unitsPerNote, versions: request.versions,
      filters: childFilters(request.filters)
    }, 40_000).pipe(Effect.result)
    if (answer._tag === "Failure") {
      return yield* new SearchUnavailable({ state: { state: "down", reason: "unreachable" } })
    }
    const { status, json } = answer.success
    if (status === 503) return yield* new SearchUnavailable({ state: { state: "stopping" } })
    if (status !== 200) return yield* new SearchQueryFailed({ reason: `child_status_${status}`, errorClass: "ChildStatus" })
    const decoded = yield* Schema.decodeUnknownEffect(ChildAnswer)(json).pipe(
      Effect.mapError(() => new SearchQueryFailed({ reason: "invalid_answer", errorClass: "ChildAnswer" }))
    )
    lastCounts = decoded.index
    return decoded
  })

  const health = (operationId: string) => Effect.promise(async (signal): Promise<SearchObservation> => {
    const on = child
    let vectors: SearchObservation["vectors"] = null
    let reason = null
    if (on) {
      const timeout = AbortSignal.timeout(1500)
      try {
        const result = await fetchChild(on, "GET", "/v1/status", operationId, undefined, AbortSignal.any([timeout, signal]), true)
        if (result.status !== 200) throw new Error("status_failed")
        const status = statusBody(result.json)
        if (status.index.pending_vectors < 0) throw new Error("invalid_count")
        vectors = {
          state: status.vectors.state, pending: status.index.pending_vectors, retryInMs: status.vectors.retry_after_ms ?? null,
          reason: vectorReasonOf(status.vectors.reason)
        }
      } catch {
        reason = timeout.aborted ? "status_timeout" : "status_unavailable"
      }
    } else reason = "worker_unavailable"
    if (child !== on) {
      reason = "generation_changed"
      vectors = null
    }
    const grouped = buckets()
    const now = clock()
    const queueReason = !child ? "worker_unavailable"
      : !reconciledKey || reconciledKey !== currentKey || !reconciledKey.startsWith(`${generation}:`) || feedReset
        ? "reconciling" : pending.size > 100000 ? "observation_limit" : null
    if (queueReason === null) for (const entry of pending.values()) {
      const wait = entry.due - now
      grouped.add("index", wait > 0 ? "retry_wait" : "eligible", entry.attempts ? "retry" : "queued",
        entry.attempts, now - entry.since, wait > 0 ? wait : undefined)
    }
    return { supervisor: supervisor.health(), generation, active, groups: queueReason ? null : grouped.read(),
      queueReason, latestError, vectors, reason }
  })
  // What the index says of one file's note (`noteContentId`, the receipt's): one asking of the child, answered in 2 s or `unknown`.
  const noteState = (operationId: string, contentId: string, noteContentId: string) => Effect.gen(function*() {
    const unknown: IndexStage = { state: "unknown", reason: "search_unavailable" }
    const on = child
    if (on === undefined) return unknown
    const answer = yield* call(on, "GET", `/v1/notes?content_id=${encodeURIComponent(contentId)}`, operationId, undefined, 2_000).pipe(Effect.result)
    const page = answer._tag === "Success" && answer.success.status === 200
      ? Schema.decodeUnknownOption(Listed)(answer.success.json) : Option.none()
    if (Option.isNone(page)) return unknown
    const held = page.value.notes[0]
    if (held?.note_content_id === noteContentId) {
      if ((held.without_vector ?? 0) === 0) return { state: "ready" }
      const job = page.value.vectors?.state
      return { state: "words_only", reason: job === "ready" || job === "loading" ? "vectors_pending"
        : job === "failed" ? "vectors_failed" : job === "unavailable" ? "vectors_unavailable" : "vectors_not_configured" }
    }
    const waiting = pending.get(contentId)
    const refused = refusals.get(contentId)
    if (refused !== undefined && waiting === undefined && (refused.note === undefined || refused.note === noteContentId)) {
      return { state: "failed", reason: refused.reason }
    }
    if (waiting !== undefined && waiting.attempts > 0) return { state: "waiting", reason: "retry" }
    return held === undefined ? { state: "waiting" } : { state: "waiting", reason: "earlier_note" }
  })
  const observe = <A, E>(effect: Effect.Effect<A, E>) => Effect.suspend(() => {
    const initial = generation
    active++
    return effect.pipe(
      Effect.tapError(() => Effect.sync(() => { latestError = { at: DateTime.formatIso(DateTime.makeUnsafe(clock())), reason: "request_failed" } })),
      Effect.ensuring(Effect.sync(() => { if (generation === initial) active-- }))
    )
  })
  return { state: Effect.sync(stateNow), progress, query: (id, request) => observe(query(id, request)),
    answer: (id, request) => observe(answer(id, request)), answerStatus, health, healthGeneration: () => generation,
    retryIndex: (id) => retryIndex(id), noteState }
})

/**
 * The search of this server: the child under its supervisor, fed from the pipeline and the Lake. `SEARCH_DISABLED=true`
 * starts no child; the weights variables of `searchVariables` pass to the child unchanged when set, and its models file's path with them.
 */
export const layer = Layer.effect(Search, Effect.gen(function*() {
  const view = yield* PipelineView
  const store = yield* LakeStore
  const blobs = yield* BlobStore
  // Every setting of the search is read here, through `Config`, inside the layer: a workspace's stack is built under its
  // own data directories (Workspaces.ts), so what is read here is that workspace's. The child's environment is the
  // workspace's (`CurrentWorkspace.env`), never the process's.
  const dataDir = yield* DataDir.ensured
  const disabled = yield* Config.Boolean("SEARCH_DISABLED").pipe(Config.withDefault(false))
  const workspace = yield* CurrentWorkspace
  const history = yield* SyncHistory
  return yield* make({
    view, store, dataDir, blobDir: blobs.directory, disabled, env: workspace.env, workspace: workspace.id,
    versionFiles: history.versionFiles(workspace.storeId)
  })
}))
