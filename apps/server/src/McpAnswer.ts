import { CurrentWorkspace } from "./Workspace.ts"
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
import { ClaimDetails, type ClaimEvidence, EvidenceStatus, ReviewDetails } from "./ClaimEvidence.ts"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Cause, Clock, Context, Effect, Schema } from "effect"
import { Tool, Toolkit } from "effect/ai"
import { randomUUID } from "node:crypto"
import { type Channel, SearchParameters, SourceLocation, trimQuery, searchTraceFields } from "./McpSearch.ts"
import { citationTrace, sha256, statementId } from "./CitationTrace.ts"
import { issueCitation } from "./CitationPreview.ts"
import { Destination, resolver, Row } from "./Citation.ts"
import { type Heard, opensWithName, ownLines } from "./RecordingLines.ts"
import { PipelineView } from "./PipelineView.ts"
import { contentIdForm, reduceFileIds } from "./FileTrash.ts"
import { pipelineTrace, type TraceFields } from "./PipelineProcess.ts"
import { Engines, Search, type SearchApi, SearchState, type AnswerRequest } from "./Search.ts"
import { updatePaused, updatingMessage } from "./UpdatePause.ts"

const trace = (block: string, fields: TraceFields, importance: number) =>
  Effect.sync(() => pipelineTrace("McpAnswer", block, searchTraceFields(fields), importance))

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
 * `search`'s input and the switch of the graph (SPEC-105, SPEC-326): the graph's links are read only when `graph` is true.
 */
export const AnswerParameters = Schema.Struct({
  ...SearchParameters.fields,
  graph: Schema.optionalKey(Schema.Boolean.annotate({
    description: "true: also use the graph's links of the people, tasks, projects, organisations and meetings the question names, " +
      "each read from a passage the answer returns; false or absent: the passages alone, and the graph is not read."
  }))
})
export type AnswerInput = typeof AnswerParameters.Type

const operationForm = /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/u

/** The route's body: the tool's input and, when the page shows a search, the operation of that search (the child reuses its passages). */
export const AnswerRequestBody = Schema.Struct({
  ...AnswerParameters.fields,
  searchOperationId: Schema.optionalKey(
    Schema.String.check(Schema.isPattern(operationForm))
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
  sourceReference: Schema.optionalKey(Schema.String.annotate({
    description: "After all statements are removed, inspect this retrieved passage via read_citation. This is not a citation or a checked statement. Use read_note with its pinned note and range."
  })),
  sourceUnavailable: Schema.optionalKey(Schema.String),
  n: Schema.Int.annotate({ description: "The passage's number, as the statements cite it: 1 to the number of passages." }),
  cited: Schema.Boolean.annotate({ description: "True when a kept statement cites it." }),
  contentId: Schema.String.annotate({ description: "The content the note was made from; read_note takes it as contentId." }),
  note: Schema.Struct({ contentId: Schema.String, epoch: Count }),
  sourceRange: Schema.optionalKey(ByteRange),
  locations: Schema.optionalKey(Schema.Array(SourceLocation)),
  sentText: Schema.optionalKey(Schema.String),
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
  lines: Schema.optionalKey(Schema.Array(Schema.Struct({ passage: Count, ...Row.fields, text: Schema.String })).annotate({
    description: "Present only when a sentence made from a recording was withheld because it might name the wrong person. The items are the recording's own words with their times: " +
      "quote them, do not say who spoke. A jump in `segment` (a row `…` in `text`) means something was said between. Empty: no line could be matched and `text` is only `…`; open the citation."
  })),
  cites: Schema.Array(Count),
  facts: Schema.Array(Count).annotate({
    description: "The numbers (graph.facts[].n) of the graph links the statement used; empty when none, or when the graph is off."
  }),
  kinds: Schema.Array(Schema.String).annotate({
    description: "The kinds the writer tagged the statement with: decision, commitment, date, sum, assignee, attribution. The writer's own words, shown for the reader; no check depends on them."
  }),
  marks: Schema.Array(Schema.Literals([
    "quote_not_verbatim", "number_not_in_cited", "year_inferred", "recited", "fact_dropped", "scope_passages_found",
    "speaker_not_marked"
  ])).annotate({
    description: "What code noticed and the meaning check judged: quote_not_verbatim (a quoted span is not in the cited passages), number_not_in_cited (a figure is not in them in this notation, or a year stands beside a day that no cited line puts together), year_inferred (see yearQualifier), recited (a passage was added to cites because a graph fact used by the statement or the checker's support named it), fact_dropped (a fact number was not sent or repeated), scope_passages_found (the statement says something is not given: it holds in the passages found, not beyond them), speaker_not_marked (a cited passage is the transcript of a recording, which does not show who is speaking: a name given to a speaker may be inferred, so do not report it as established)."
  }),
  overflow: Schema.Boolean.annotate({
    description: "True for a statement past the eighth or past 1,200 characters of shown text. It is supported like the others; Web collapses it under 'more in the sources'."
  }),
  yearQualifier: Schema.optionalKey(Schema.Struct({ written: Schema.String, year: Count, basis: Schema.String }).annotate({
    description: "The statement holds a year that no cited line writes: the date is written as `written`, the year was inferred from `basis` (modified_time_weak, document_date, meeting_date or time_mention). Do not present the year as the author's."
  })),
  yearQualifiers: Schema.optionalKey(Schema.Array(Schema.Struct({ written: Schema.String, year: Count, basis: Schema.String })).annotate({
    description: "Every year a statement holds that no cited line writes, each with the date as written and the basis it was inferred from; `yearQualifier` is the first of them."
  })),
  qualifier: Schema.optionalKey(Schema.Struct({
    reason: Schema.Literal("date_conflict"), alternatives: Schema.Array(Schema.String), passages: Schema.Array(Count)
  })),
  evidenceStatus: EvidenceStatus,
  check: Schema.Literals(["supported", "not_needed", "unresolved", "unavailable"]).annotate({
    description: "supported: checked against all the passages by a second model call. not_needed: unused since check version c3, or a sentence was withheld, see `lines`. unresolved: report the disputed date with all qualifier alternatives. unavailable: the source changed or could not be rechecked. Do not present this statement as verified."
  }),
  destinations: Schema.optionalKey(Schema.Array(Destination).annotate({
    description: "In cites order. A time identifies one transcript row. Read its noteRange with read_note pinned to the passage note. A page is one-based. Pass reference to read_citation for the original fragment and verified location. If choices are returned, pass the one-based choice too."
  })),
  links: ReservedLinks
})

export const MeaningCheck = Schema.Struct({
  state: Schema.Literals([
    "done", "not_needed", "timed_out", "unavailable", "failed", "bad_answer", "daily_cap_reached", "no_time", "not_run"
  ]).annotate({
    description: "done: the check ran. not_needed: nothing reached the check. not_run: no statement reached the check. " +
      "timed_out, unavailable, failed, bad_answer, daily_cap_reached, no_time: it could not run, so no statement and no `missing` is shown " +
      "(reason check_unavailable)."
  }),
  version: Schema.String,
  checkable: Count, supported: Count, overstated: Count, contradicted: Count, unsupported: Count, unchecked: Count,
  missingVerdict: Schema.NullOr(Schema.String).annotate({ description: "The verdict on `missing` (supported, overstated, contradicted, unsupported), or null when there was none or none came back." }),
  recited: Count.annotate({ description: "How many statements gained a citation from the checker's `support` or from a graph fact's passage." }),
  citesDropped: Count.annotate({ description: "How many writer citations the checker's `support` did not name and were dropped." }),
  missingScope: Schema.optionalKey(Schema.Boolean)
})

export const GraphFact = Schema.Struct({
  ...ClaimDetails,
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
    description: "False when evidenceStatus indicates missing current proof, or the link or value ended or was replaced: it is no longer the present state, and the answer says so."
  }),
  passage: Count.annotate({ description: "The number of the passage that holds the fact's quote." }),
  quote: Schema.String,
  assertion: Schema.String.annotate({ description: "The assertion's key in the graph store." }),
  origin: Schema.Literals(["model", "code"]),
  cited: Schema.Boolean.annotate({ description: "True when a kept statement lists it." }),
  author: ReservedAuthor,
  // SPEC-326 B7: what a fact shows beside its text. Null or empty when the writer gave nothing; `alternatives` only on a date conflict,
  // `candidates` only on an unresolved identity.
  kind: Schema.optionalKey(Schema.NullOr(Schema.String)),
  basis: Schema.optionalKey(Schema.NullOr(Schema.String)),
  modality: Schema.optionalKey(Schema.NullOr(Schema.String).annotate({
    description: "How the note puts it, as the model read it: asserted, decided, proposed, reported, hypothesis, conditional, negated, completed."
  })),
  speaker: Schema.optionalKey(Schema.NullOr(Schema.String)),
  marks: Schema.optionalKey(Schema.Array(Schema.String).annotate({
    description: "What code doubts about the fact: doer_not_named, end_not_named, number_unmatched, speaker_unconfirmed, identity_unresolved, " +
      "year_inferred, date_unresolved, date_conflict, link_look_disagrees. The fact is kept; the answer says so."
  })),
  asWritten: Schema.optionalKey(Schema.NullOr(Schema.String)),
  reading: Schema.optionalKey(Schema.NullOr(Schema.Struct({
    year: Schema.optionalKey(Schema.NullOr(Schema.Int)), month: Schema.optionalKey(Schema.NullOr(Schema.Int)),
    day: Schema.optionalKey(Schema.NullOr(Schema.Int))
  }))),
  yearQualifier: Schema.optionalKey(Schema.NullOr(Schema.Struct({
    written: Schema.String, year: Schema.NullOr(Schema.Int), basis: Schema.String
  }))),
  alternatives: Schema.optionalKey(Schema.Array(Schema.Unknown)),
  candidates: Schema.optionalKey(Schema.Array(Schema.String))
})

export const GraphState = Schema.Literals([
  "used", "none_found", "off", "not_read", "not_configured", "absent", "unreadable", "schema_mismatch", "empty", "timed_out", "too_large"
])

export const AnswerGraph = Schema.Struct({
  ...ReviewDetails,
  state: GraphState.annotate({
    description: "used: at least one link was sent. off: the request did not ask for the graph (graph absent or false); the graph was not read. " +
      "not_read: graph was true and the answer stopped before the read. " +
      "The others: the graph could not be used this time and the answer is written from the passages alone."
  }),
  seeds: Schema.Struct({ named: Count, owner: Schema.Boolean, passages: Count }),
  objectsVisited: Count,
  facts: Schema.Array(GraphFact)
})

export const AnswerBody = Schema.Struct({
  state: AnswerStates.annotate({
    description: "answered: statements follow. not_found: the passages do not answer; missing says so. rejected: no statement could be shown: " +
      "see reason (all_statements_removed, wrong_language, no_statements, check_unavailable: the check could not run, see meaningCheck.state, and nothing unchecked is shown). timed_out, unavailable, failed: the model gave no answer, the passages " +
      "are still here. no_passages and search_not_ready: there was nothing to write from."
  }),
  reason: Schema.optionalKey(Schema.String.annotate({
    description: "Why, when the state needs a word: for rejected, all_statements_removed, wrong_language, no_statements or check_unavailable; for unavailable, " +
      "job_held (the model failed on an answer a moment ago, so this one was not asked); for failed, answer_cut (the model's reply was " +
      "cut short) or job_held; for refused, daily_cap_reached, update_in_progress (the app is being updated, ask again in a few minutes) or the settings' own reason."
  })),
  statements: Schema.Array(AnswerStatement).annotate({
    description: "Kept statements only, plain text. Each cites the numbers of the passages that support it."
  }),
  missing: Schema.NullOr(Schema.String).annotate({ description: "One sentence naming what the passages do not say, when there is one and the check supported it: it holds in the passages found, not beyond them." }),
  missingOutcome: Schema.String.annotate({
    description: "What became of `missing`: none, supported (shown), withheld_verdict (the check did not support it), unchecked (the check could not run), form, not_shown."
  }),
  missingScope: Schema.Boolean.annotate({ description: "True when the check judged `missing` an absence over all the passages: say 'in the passages found'." }),
  removed: Count.annotate({ description: "How many statements were removed (both checks): not validly cited or holding markup, or not confirmed by the meaning check." }),
  removedMeaning: Count.annotate({
    description: "How many of `removed` the meaning check did not confirm in the passages. It can also drop a true statement, so do not say that the passages say otherwise; read the passages."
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
// What the search child sends: the published body and, for the server only, what the check removed for doubt about the speaker.
// Never returned, never logged.
const ChildBody = Schema.Struct({
  ...AnswerBody.fields,
  doubted: Schema.optionalKey(Schema.Array(Schema.Struct({ text: Schema.String, cites: Schema.Array(Count) })))
})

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
    "not_found and missing says so. The graph is read only with graph: true, and then the answer also uses its links of the people, tasks, " +
    "projects, organisations and meetings the question names, each read from a passage the answer returns, " +
    "and a link that is no longer current says so; a link the reader doubts carries marks, and the answer says so. Every statement and `missing` is checked by a second model call against all the passages (not only the ones it cites), and only a supported one is shown (removedMeaning counts the removed), except that a sentence made from a recording that names a person is withheld and the recording's own lines with their times stand in its place (`lines`: quote them, do not say who spoke); citations follow the passages the check names (marks has recited), and a statement that says something is not given holds in the passages found, not beyond them (scope_passages_found). When the check cannot run nothing unchecked is shown: state rejected, reason check_unavailable, with meaningCheck.state. With graph: true, a year inferred for a graph fact the answer used is shown with yearQualifier, never as the author's; any other figure that the cited passages do not hold in this notation, or a year that no cited line puts beside its day, carries the mark number_not_in_cited, so check it in the passage. Statements past the eighth or 1,200 characters carry overflow: true. A model writes the answer, so check the cited passages. The answer needs a model " +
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
    state: "not_run", version: "c6", checkable: 0, supported: 0, overstated: 0, contradicted: 0, unsupported: 0, unchecked: 0,
    missingVerdict: null, recited: 0, citesDropped: 0
  },
  missingOutcome: "none", missingScope: false,
  graph: { state: graph === true ? "not_read" : "off", seeds: { named: 0, owner: false, passages: 0 }, objectsVisited: 0, facts: [] },
  passages: [], passagesWithheld: 0, model: null
})

// A graph statement identifies a specific holder. Never replace that
// holder with a surviving duplicate, even when the original bytes match.
export function selectedHolder(statement: Pick<typeof AnswerStatement.Type, "facts">,
  p: Pick<typeof AnswerPassage.Type, "fileIds" | "n">,
  facts: ReadonlyArray<{ n: number; passage: number; evidence?: { fileId: string } | null }>) {
  const holders = new Set(facts.flatMap(f => f.passage === p.n && statement.facts.includes(f.n) && f.evidence
    ? [f.evidence.fileId] : []))
  if (holders.size === 0) return p.fileIds[0]
  return holders.size === 1 ? p.fileIds.find(id => holders.has(id)) : undefined
}

// The child can have an older holder list, or list copies outside the requested scope.
// Intersect at both ends of the bounded reads, retaining only the original candidate IDs.
const withDestinations = Effect.fnUntraced(function*(
  store: LakeStore["Service"], view: PipelineView["Service"], clock: Clock.Clock, body: typeof ChildBody.Type,
  filters: NonNullable<AnswerInput["filters"]>, operationId: string, channel: Channel, workspaceId: string
) {
  const current = (p: typeof AnswerPassage.Type) => ({
    ...p,
    fileIds: p.fileIds.filter((id) =>
      (filters.fileIds === undefined || filters.fileIds.includes(id)) &&
      (filters.contentIds === undefined || filters.contentIds.includes(p.contentId)) &&
      contentIdForm.test(p.contentId) && store.run(Queries.object, id)?.trashed === false &&
      store.run(Queries.file, id)?.version?.contentId === p.contentId)
  })
  const candidates = body.passages.map(current)
  const kept = body.statements.length
  const judged = [...body.statements, ...(body.doubted ?? []).map((item, i) => ({ ...item, id: `s${kept + i + 1}`, facts: [], kinds: [],
    marks: [], overflow: false, check: "not_needed" as const, links: null }))]
  const cited = new Set(judged.flatMap((statement) => statement.cites))
  const heard = new Map<number, Heard>()
  const contents = new Set(candidates.filter((p) => cited.has(p.n) && p.fileIds.length).map((p) => p.contentId))
  // The index can still describe a previous publication while the note
  // reader already has a new epoch. Recheck uncited proofs too. Preserve
  // citation priority and share the same time budget and one read per note.
  const proofs = [...body.graph.facts, ...(body.graph.review ?? [])]
    .flatMap(item => item.evidence ? [{ passage: item.passage, data: item.evidence }] : [])
  const inspect = body.state === "rejected" && (body.reason === "all_statements_removed" || body.reason === "check_unavailable") &&
    body.statements.length === 0
  const retrieved = new Map<number, Destination>()
  const needed = new Set(cited)
  if (inspect) for (const p of candidates) needed.add(p.n)
  const versions = new Map<string, string | undefined>()
  for (const { passage, data } of proofs) {
    needed.add(passage)
    versions.set(data.fileId, store.run(Queries.fileVersionAt, data.fileId, data.contentId))
  }
  for (const p of candidates) if (needed.has(p.n) && p.fileIds.length) contents.add(p.contentId)
  const observations = new Map<number, "matched" | "changed" | "unavailable">()
  const resolved = new Map(judged.map((statement) => [statement.id, new Map<number, Destination>()]))
  const deadline = (yield* clock.currentTimeMillis) + 2000
  for (const contentId of contents) {
    const matching = candidates.filter((p) => p.contentId === contentId && needed.has(p.n) && current(p).fileIds.length)
    if (!matching.length) continue
    const remaining = deadline - (yield* clock.currentTimeMillis)
    const read = remaining <= 0 ? undefined : yield* view.note(contentId).pipe(
      Effect.timeout(remaining), Effect.result
    )
    const note = read?._tag === "Success" && read.success.found ? read.success : undefined
    const locate = note ? resolver(contentId, note) : undefined
    const limited = !read || (read._tag === "Failure" && read.failure._tag === "TimeoutError")
    for (const p of matching) {
      observations.set(p.n, !locate ? "unavailable" : !locate.matches(p) ? "changed" : note?.final ? "matched" : "unavailable")
      if (inspect && locate && note?.final) retrieved.set(p.n, locate(p, undefined, []))
      const spoken = p.kind === "media" && locate?.matches(p) ? locate.heard(p) : undefined
      if (spoken) heard.set(p.n, spoken)
      for (const statement of judged) {
        if (!statement.cites.includes(p.n)) continue
        resolved.get(statement.id)!.set(p.n, locate ? locate(p, statement, body.graph.facts) : limited
          ? { passage: p.n, kind: "passage", reason: "limit" }
          : { passage: p.n, kind: "unavailable", reason: "unreadable" })
      }
    }
  }
  const passages = candidates.map(current)
  type Status = "unavailable" | "changed"
  const statusOf = (passage: number, data: typeof ClaimEvidence.Type): Status | undefined => {
    const p = passages.find(each => each.n === passage)
    const stamp = versions.get(data.fileId)
    if (!p?.fileIds.includes(data.fileId) || !stamp || p.contentId !== data.contentId ||
      p.note.epoch !== data.epoch || p.note.contentId !== data.noteContentId ||
      store.run(Queries.fileVersionAt, data.fileId, data.contentId) !== stamp) return "changed"
    const observed = observations.get(passage) ?? "unavailable"
    return observed === "matched" ? undefined : observed
  }
  const blocked = new Map<number, Status>()
  const checkProof = (passage: number, data: typeof ClaimEvidence.Type, kind: "fact" | "review", ordinal: number) => {
    const issue = statusOf(passage, data)
    if (issue) {
      if (blocked.get(passage) !== "changed") blocked.set(passage, issue)
      citationTrace("CLAIM_PROOF_UNAVAILABLE", { operation_id: operationId, channel, passage,
        epoch: data.epoch, reason: issue, fallback: true, proof_kind: kind, proof_ordinal: ordinal })
    }
    return issue
  }
  const facts = body.graph.facts.map((fact, index) => {
    const evidenceStatus = fact.evidence && checkProof(fact.passage, fact.evidence, "fact", index + 1)
    return evidenceStatus ? { ...fact, verified: false, current: false, evidenceStatus } : fact
  })
  const review = body.graph.review?.map((item, index) => {
    const evidenceStatus = checkProof(item.passage, item.evidence, "review", index + 1)
    return evidenceStatus ? { ...item, evidenceStatus } : item
  })
  const graph = { ...body.graph, facts, ...(review ? { review } : {}) }
  const issueFor = (s: typeof AnswerStatement.Type, n: number) => {
    // A reused search can predate publication even when the current
    // graph read already excludes the earlier facts. Only a confirmed
    // version mismatch disqualifies a text-only citation here.
    if (observations.get(n) === "changed") return "changed" as const
    const direct = facts.filter(f => f.passage === n && s.facts.includes(f.n) && f.evidence)
    if (!direct.length) return blocked.get(n)
    return direct.find(f => f.evidenceStatus === "changed")?.evidenceStatus ??
      direct.find(f => f.evidenceStatus)?.evidenceStatus
  }
  const qualification = (s: typeof AnswerStatement.Type) => {
    // Keep the text and the original model verdict counts. Only the
    // affected claims lose their present source confirmation.
    const issues = s.cites.map(n => issueFor(s, n))
    const evidenceStatus = issues.includes("changed") ? "changed" : issues.includes("unavailable") ? "unavailable" : undefined
    return evidenceStatus ? { check: "unavailable", evidenceStatus } as const : {}
  }
  const shown = ownLines(judged, kept, passages, heard, (id, reason, lines) => citationTrace("RECORDING_LINES", { operation_id: operationId,
    channel, statement: statementId(id), reason, lines: lines.length, first: lines[0]?.segment, last: lines.at(-1)?.segment }))
  // A fact is cited by what is shown: a sentence that gave way lists none.
  const listed = new Set(shown.flatMap((statement) => statement.facts))
  const statements = shown.map((statement) => ({
    ...statement, ...qualification(statement),
    destinations: statement.cites.map((passage): Destination => {
      const p = passages.find((each) => each.n === passage)
      const holder = p && selectedHolder(statement, p, body.graph.facts)
      const choices = statement.lines?.filter((line) => line.passage === passage).map(({ passage: _p, text: _t, ...row }) => row) ?? []
      const target = !holder ? undefined : choices.length === 1 ? { passage, kind: "time", ...choices[0]! } as const
        : choices.length ? { passage, kind: "passage", reason: "ambiguous", choices: choices.slice(0, 32) } as const
        : resolved.get(statement.id)?.get(passage) ?? judged.flatMap(({ id }) => resolved.get(id)?.get(passage) ?? [])[0]
      const issue = issueFor(statement, passage)
      const result: Destination = target && issue && target.kind !== "unavailable" &&
        !(target.kind === "passage" && target.reason === "limit")
        ? { passage, kind: "unavailable", reason: issue === "changed" ? "changed" : "unreadable" }
        : target ?? { passage, kind: "unavailable", reason: "no_current_file" }
      const destination = p && holder ? issueCitation(store, clock, channel, operationId,
        // The lines are no claim to check a document against, and the withheld sentence is never one.
        statement.lines && p.kind !== "media" ? { ...statement, text: "" } : statement, p, result, workspaceId, holder) : result
      citationTrace("CITATION_RESOLVED", {
        operation_id: operationId, channel, purpose: "citation", statement: statementId(statement.id), passage,
        file_sha256: holder && sha256(holder), issued: destination.reference !== undefined,
        digest: p && contentIdForm.test(p.contentId) ? p.contentId.slice(7) : undefined,
        note_sha256: p && contentIdForm.test(p.note.contentId) ? p.note.contentId.slice(7) : undefined,
        epoch: p?.note.epoch, kind: result.kind, reason: "reason" in result ? result.reason : undefined,
        segment: result.kind === "time" ? result.segment : undefined
      })
      return destination
    })
  }))
  // Extended rendered prefixes stay server-side. Keep the public passage excerpt bounded.
  const published = passages.map(p => {
    const { sentText: _private, sourceReference: _untrusted, sourceUnavailable: _reason, ...article } = p
    if (!inspect || shown.length) return { ...article, cited: article.cited || shown.some(({ cites }) => cites.includes(p.n)) }
    const file = p.fileIds[0]
    const target = retrieved.get(p.n)
    const destination = file && target && !blocked.has(p.n)
      ? issueCitation(store, clock, channel, operationId, undefined, p, target, workspaceId, file)
      : undefined
    const reference = destination?.reference
    const reason = !file ? "no_current_file" : blocked.get(p.n) ??
      (target && "reason" in target ? target.reason : observations.get(p.n) === "changed" ? "changed" : "unreadable")
    if (!reference) citationTrace("SOURCE_UNAVAILABLE", { operation_id: operationId, channel, purpose: "passage", passage: p.n, reason,
      file_sha256: file && sha256(file), epoch: p.note.epoch,
      digest: contentIdForm.test(p.contentId) ? p.contentId.slice(7) : undefined,
      note_sha256: contentIdForm.test(p.note.contentId) ? p.note.contentId.slice(7) : undefined })
    return reference ? { ...article, sourceReference: reference } : { ...article, sourceUnavailable: reason }
  })
  const { doubted: _doubted, reason, ...answer } = body
  // Lines found for a removed statement are something to show: the answer is no longer empty.
  // A sentence about what is not said may name a person too: it goes when a recording of this answer gave way to its lines.
  const unsaid = shown.some(({ lines }) => lines) && answer.missing && [...heard.values()].some(({ names }) => names && opensWithName(answer.missing!, names))
    ? { missing: null, missingOutcome: "not_shown", missingScope: false } : {}
  const found = !kept && shown.length > 0
  return { ...answer, ...unsaid, ...(reason === undefined || found ? {} : { reason }), ...(found ? { state: "answered" as const } : {}),
    graph: shown.some(({ lines }) => lines) ? { ...graph, facts: facts.map((fact) => ({ ...fact, cited: listed.has(fact.n) })) } : graph, passages: published, statements }
})

/**
 * The answer function: the one place an answer is made, called by the MCP tool and by `POST /notes/answer` (SearchRoutes.ts).
 * It takes the call's operation ID, the decoded request and the channel, and returns the answer or an `AnswerFailed`.
 * The call ends in exactly one event of function `McpAnswer`, with the channel.
 */
const answerNotes = (store: LakeStore["Service"], clock: Clock.Clock, search: SearchApi, view: PipelineView["Service"], workspaceId: string) =>
(operationId: string, input: AnswerInput, channel: Channel, searchOperationId?: string):
  Effect.Effect<typeof AnswerAnswer.Type, AnswerFailed> => Effect.gen(function*() {
  const started = yield* clock.currentTimeMillis
  if (updatePaused()) {
    // The child writes the day's spend into the store, and an update that is undone would take that back (UpdatePause.ts). `search` stays.
    const reason = "update_in_progress"
    const progress = yield* search.progress
    yield* trace("MCP_ANSWER_REFUSED", { operation_id: operationId, channel, reason }, 9)
    return {
      operationId, searchOperationId: operationId, searchReused: false, search: yield* search.state,
      index: { notes: progress.notes, units: progress.units, pendingNotes: progress.pendingNotes, pendingVectors: progress.pendingVectors, complete: progress.complete },
      answer: { ...noPassages(input.graph), state: "refused", reason }
    } satisfies typeof AnswerAnswer.Type
  }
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
  const decoded = yield* Schema.decodeUnknownEffect(ChildBody)(child.answer).pipe(Effect.orDie)
  const body = yield* withDestinations(store, view, clock, decoded, reduced.filters, operationId, channel, workspaceId)
  // The returned `index` and the log line agree: the server's progress, and the child's own pending passages, decide.
  const changed = [...body.statements, ...body.graph.facts, ...(body.graph.review ?? [])]
    .some(item => item.evidenceStatus === "changed")
  const complete = !changed && progress.complete && (child.index?.pendingVectors ?? 0) === 0
  yield* trace("MCP_ANSWER_READ", {
    operation_id: operationId, channel, query_chars: queryChars, in_trash: reduced.dropped, state: body.state, reason: body.reason, complete, passages: body.passages.length,
    kept: body.statements.length, removed: body.removed, graph: body.graph.state, facts: body.graph.facts.length,
    removed_meaning: body.removedMeaning, search_reused: child.searchReused,
    search_operation_id: operationForm.test(child.searchOperationId) ? child.searchOperationId : undefined,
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
  const workspace = yield* CurrentWorkspace
  return answerNotes(yield* LakeStore, yield* Clock.Clock, yield* Search, yield* PipelineView,
    workspace.id)
})

/** The message of a tool error for an answer this instance cannot give: its code first, then one plain sentence. */
export const unavailableMessage = (answer: AnswerBody, operationId: string) => {
  const code = answer.state === "not_configured" ? "answer_not_configured" : (answer.reason ?? "refused")
  const sentence = code === "daily_cap_reached"
    ? "The day's spend on answers is used up."
    : code === "update_in_progress" ? updatingMessage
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
