// Search from the web app (SPEC-066, DEC-066): the one request and answer of the MCP tool `search`
// (docs/mcp-schema.md, "Searching the notes"), sent to `POST /notes/search` from the page's own
// origin, and the words the page says about them.
//
// The reader of the answer names every field the contract has. At run time it ignores a field it
// doesn't know, so a field the server adds later doesn't break the page, and it refuses an answer
// that lacks a field it reads; a test decodes the contract's example with unknown fields refused,
// so the document, the server and this reader fail together when one moves.
//
// The words of the state line are written in the specification's table, "Words for the states".
// The console keeps its own copy (apps/server/src/SearchCommand.ts); a test here requires an entry
// for every code of `Engines` and `SearchState` in apps/server/src (Search.ts).
import { browserFetch } from "./replica.ts"
import { ClaimDetails, EvidenceStatus, ReviewDetails } from "./ClaimEvidence.ts"
import { basisWords, yearWords } from "@knowledge-os/lake/DateBasis"
import { Option, Schema } from "effect"
import { api } from "./workspace.ts"

// ---- The question -----------------------------------------------------------------------------

// The search module trims with Python's `str.strip`, whose whitespace is not JavaScript's `trim`'s.
// This is a copy of `pythonSpace` and `trimQuery` of apps/server/src/McpSearch.ts, which a test
// requires to be equal, so a question the page sends is never one the module calls empty.
export const pythonSpace = "\\t\\n\\v\\f\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000"
const isSpace = new RegExp(`^[${pythonSpace}]$`, "u")

export const trimQuery = (text: string): string => {
  let start = 0
  let end = text.length
  while (start < end && isSpace.test(text[start]!)) start++
  while (end > start && isSpace.test(text[end - 1]!)) end--
  return text.slice(start, end)
}

export const longestQuery = 1000
export const emptyQuestion = "Type a question to search."
export const tooLong = "A question is at most 1,000 characters."
// Code points, as the module counts them.
export const isTooLong = (query: string): boolean => [...query].length > longestQuery

// What the page asks for: the first 20 notes, three passages of each.
export const requestOf = (query: string) => ({ query, limit: 20, unitsPerNote: 3 })

// ---- The answer -------------------------------------------------------------------------------

const Count = Schema.Int
const Range = Schema.Struct({ first: Count, last: Count })

const NoteRange = Schema.Struct({ offset: Schema.Int, bytes: Schema.Int })
const Row = Schema.Struct({ startMs: Schema.Int, endMs: Schema.Int, segment: Schema.Int, noteRange: NoteRange })
export const Box = Schema.Struct({
  origin: Schema.Literal("top_left"), unit: Schema.Literal("pt"),
  left: Schema.Finite, top: Schema.Finite, right: Schema.Finite, bottom: Schema.Finite,
  pageWidth: Schema.Finite, pageHeight: Schema.Finite
})
const Identity = {
  fileId: Schema.optionalKey(Schema.String), contentId: Schema.optionalKey(Schema.String),
  noteContentId: Schema.optionalKey(Schema.String), epoch: Schema.optionalKey(Schema.Int)
}
export const Destination = Schema.Union([
  Schema.Struct({ ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("time"), ...Row.fields }),
  Schema.Struct({ ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("page"), number: Schema.Int, bbox: Schema.optionalKey(Box) }),
  Schema.Struct({ ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("text"), noteRange: NoteRange }),
  Schema.Struct({
    ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("passage"),
    reason: Schema.Literals(["ambiguous", "no_location", "invalid_location", "limit"]),
    choices: Schema.optionalKey(Schema.Array(Row))
  }),
  Schema.Struct({
    ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("unavailable"),
    reason: Schema.Literals(["changed", "no_current_file", "unreadable"])
  })
])
export type Destination = typeof Destination.Type

const Locations = Schema.Union([
  Schema.Struct({ kind: Schema.Literal("page"), number: Count, sourceRange: NoteRange, bbox: Schema.optionalKey(Box) }),
  Schema.Struct({ kind: Schema.Literals(["time", "sheet", "slide"]) })
])

const Passage = Schema.Struct({
  sourceRange: Schema.optionalKey(NoteRange),
  locations: Schema.optionalKey(Schema.Array(Locations)),
  unitId: Schema.String,
  family: Schema.String,
  anchor: Schema.NullOr(Schema.String),
  range: Schema.Struct({ offset: Count, bytes: Count }),
  page: Schema.optionalKey(Range),
  time: Schema.optionalKey(Schema.Struct({ startMs: Count, endMs: Count })),
  segments: Schema.optionalKey(Range),
  slide: Schema.optionalKey(Count),
  sheet: Schema.optionalKey(Schema.Struct({ number: Count, name: Schema.NullOr(Schema.String) })),
  columns: Schema.optionalKey(Schema.String),
  rows: Schema.optionalKey(Range),
  context: Schema.String,
  text: Schema.String,
  truncated: Schema.Boolean,
  rank: Schema.Int,
  score: Schema.Finite,
  relevance: Schema.optionalKey(Schema.Finite),
  // Display-only, so a value the server adds later is shown as it is, not refused: the codes are
  // listed in docs/mcp-schema.md.
  matched: Schema.Array(Schema.String),
  via: Schema.Array(Schema.String)
})

const NoteHit = Schema.Struct({
  contentId: Schema.String,
  note: Schema.Struct({ contentId: Schema.String, epoch: Count, bytes: Count }),
  current: Schema.Boolean,
  fileIds: Schema.Array(Schema.String),
  kind: Schema.String,
  docType: Schema.NullOr(Schema.String),
  topic: Schema.NullOr(Schema.String),
  score: Schema.Finite,
  units: Schema.Array(Passage)
})

const SearchStateAnswer = Schema.Union([
  Schema.Struct({ state: Schema.Literal("ready") }),
  Schema.Struct({ state: Schema.Literal("starting") }),
  Schema.Struct({ state: Schema.Literal("down"), reason: Schema.String }),
  Schema.Struct({ state: Schema.Literal("stopping") })
])

export const SearchAnswer = Schema.Struct({
  words: Schema.optionalKey(Schema.Struct({
    mode: Schema.Literal("words"), reason: Schema.String, eligible: Count, indexed: Count, excluded: Count,
    limits: Schema.Struct({ contents: Count, bytes: Count })
  })),
  operationId: Schema.String,
  search: SearchStateAnswer,
  index: Schema.Struct({
    notes: Count,
    units: Count,
    pendingNotes: Count,
    pendingVectors: Count,
    complete: Schema.Boolean
  }),
  engines: Schema.optionalKey(Schema.Struct({
    // Codes the state line puts in words; one it has no words for is shown as the code itself.
    words: Schema.String,
    exact: Schema.String,
    vectors: Schema.String,
    reranker: Schema.String
  })),
  notes: Schema.Array(NoteHit)
})

export type Answer = typeof SearchAnswer["Type"]
export type Hit = typeof NoteHit["Type"]
export type Unit = typeof Passage["Type"]

export const readAnswer = Schema.decodeUnknownOption(SearchAnswer)

// ---- Asking -----------------------------------------------------------------------------------

export type Outcome =
  | { readonly kind: "answer"; readonly answer: Answer }
  // The server refused the question (400): its own words.
  | { readonly kind: "refused"; readonly message: string }
  // The server couldn't answer (anything else it answers).
  | { readonly kind: "failed"; readonly operationId: string | undefined }
  // No answer in time, or none at all.
  | { readonly kind: "silent" }

export const answerLimit = 45_000

const ErrorBody = Schema.Struct({ message: Schema.String, operationId: Schema.optionalKey(Schema.String) })
const readError = Schema.decodeUnknownOption(ErrorBody)

// Asks `POST /notes/search`. `cancel` aborts the request: the caller no longer wants its answer, and
// it gets "silent" back, which it ignores.
export const ask = async (
  query: string,
  cancel: AbortSignal,
  fetcher: (input: string, init: RequestInit) => Promise<Response> = (input, init) => browserFetch(api(input), init),
  limit: number = answerLimit
): Promise<Outcome> => {
  try {
    const response = await fetcher("/notes/search", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(requestOf(query)),
      signal: AbortSignal.any([cancel, AbortSignal.timeout(limit)])
    })
    const operationId = response.headers.get("x-operation-id") ?? undefined
    let body: unknown
    try {
      body = await response.json()
    } catch {
      return { kind: "failed", operationId }
    }
    if (response.status === 200) {
      const answer = readAnswer(body)
      return Option.isSome(answer) ? { kind: "answer", answer: answer.value } : { kind: "failed", operationId }
    }
    const error = readError(body)
    if (response.status === 400 && Option.isSome(error)) return { kind: "refused", message: error.value.message }
    return { kind: "failed", operationId: operationId ?? (Option.isSome(error) ? error.value.operationId : undefined) }
  } catch {
    return { kind: "silent" }
  }
}

// ---- The answers this tab has had -------------------------------------------------------------

// Kept in memory, per question, so Back and Forward to a results page show its answer without asking
// again; a reload asks again, and so does asking the question again with Enter or the button. Only
// the answers of a ready module are kept (a module that is starting or down would be shown stale),
// and only the last `keptAnswers` of them.
const had = new Map<string, Answer>()
export const keptAnswers = 20

export const remember = (query: string, answer: Answer): void => {
  if (answer.words || answer.search.state !== "ready") return
  had.delete(query)
  had.set(query, answer)
  while (had.size > keptAnswers) had.delete(had.keys().next().value!)
}
export const recall = (query: string): Answer | undefined => had.get(query)

// The place of a passage of a note the last answers hold, for the Note panel's line, which the
// passage's address doesn't carry.
export const placeFor = (noteContentId: string, offset: number): string | undefined => {
  for (const answer of had.values()) {
    for (const hit of answer.notes) {
      if (hit.note.contentId !== noteContentId) continue
      const unit = hit.units.find((each) => each.range.offset === offset)
      if (unit !== undefined) return placeOf(unit) || undefined
    }
  }
  return undefined
}

// ---- Words ------------------------------------------------------------------------------------

// An entry of "" shows no words.
export const stateWords = {
  starting: "Search is starting; try again in a few seconds.",
  stopping: "Search is stopping.",
  ready: ""
} as const

export const downWords = (reason: string): string =>
  reason === "disabled" ? "Search is turned off on this server." : `Search is down (${reason}).`

// The words for an engine's code, or the code itself when the table has none.
export const wordFor = (table: Readonly<Record<string, string>>, code: string): string => table[code] ?? code

export const engineWords = {
  words: { used: "words used", no_terms: "no words to match" },
  exact: { used: "exact terms used", no_terms: "" },
  vectors: {
    used: "meaning used",
    pending: "meaning used, still indexing",
    loading: "meaning search is starting: words only",
    not_configured: "meaning search isn't set up: words only",
    timed_out: "meaning search didn't answer in time: words only for this search",
    unavailable: "meaning search is unavailable just now: words only",
    failed: "meaning search failed: words only"
  },
  reranker: {
    used: "reranker used",
    not_needed: "",
    loading: "no reranking: starting",
    not_configured: "no reranking: not set up",
    timed_out: "no reranking: didn't answer in time",
    unavailable: "no reranking: unavailable just now",
    failed: "no reranking: failed"
  }
} as const

export const meaningOnly = "the question has no words to match: meaning only"

const whole = new Intl.NumberFormat("en")

// "1 note", "2 notes", "21 notes".
export const counted = (count: number, one: string, many: string): string =>
  `${whole.format(count)} ${count === 1 ? one : many}`

// The state line above the results: what the module could do, in the table's words, joined by " · ".
export const stateLine = (answer: Answer): string => {
  const { search } = answer
  if (answer.words) {
    const { eligible, indexed, excluded, reason, limits } = answer.words
    const status = answer.index.complete ? "Verified" : "Incomplete · " + reason.replaceAll("_", " ")
    return `Local word search · ${status} · ${indexed}/${eligible} indexed · ${excluded} excluded · Limit ${limits.contents} contents, ${limits.bytes / 1048576} MiB`
  }
  if (search.state === "down") return downWords(search.reason)
  if (search.state !== "ready") return stateWords[search.state]
  const engines = answer.engines
  if (engines === undefined) return ""
  const entries: Array<string> = []
  if (engines.words === "no_terms" && engines.exact === "no_terms") entries.push(meaningOnly)
  else entries.push(wordFor(engineWords.words, engines.words), wordFor(engineWords.exact, engines.exact))
  entries.push(
    engines.vectors === "pending"
      ? `${engineWords.vectors.pending} (${counted(answer.index.pendingVectors, "passage", "passages")} to go)`
      : wordFor(engineWords.vectors, engines.vectors),
    wordFor(engineWords.reranker, engines.reranker)
  )
  return entries.filter((entry) => entry !== "").join(" · ")
}

// The line about an index that isn't finished, or undefined when it is.
export const incompleteLine = (index: Answer["index"]): string | undefined =>
  index.complete
    ? undefined
    : `Indexing isn't finished (${counted(index.pendingNotes, "note", "notes")}, ${
      counted(index.pendingVectors, "passage", "passages")
    } waiting): results may be incomplete.`

// `0:42`, or `1:02:07` from one hour.
export const clock = (ms: number): string => {
  const total = Math.floor(ms / 1000)
  const seconds = String(total % 60).padStart(2, "0")
  const minutes = Math.floor(total / 60)
  if (minutes < 60) return `${minutes}:${seconds}`
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}:${seconds}`
}

const span = (one: string, many: string, range: { readonly first: number; readonly last: number }): string =>
  range.first === range.last ? `${one} ${range.first}` : `${many} ${range.first}–${range.last}`

// Where a passage lies in its note, in the words a person uses: a page, a time, a slide, a sheet and
// its rows. Segments only when there is no time. Nothing when the answer says no place, and then the
// passage's `context` stands for it.
export const placeOf = (unit: Unit): string => {
  const parts: Array<string> = []
  if (unit.page !== undefined) parts.push(span("page", "pages", unit.page))
  if (unit.time !== undefined) parts.push(`${clock(unit.time.startMs)}–${clock(unit.time.endMs)}`)
  if (unit.slide !== undefined) parts.push(`slide ${unit.slide}`)
  if (unit.sheet !== undefined) {
    parts.push(unit.sheet.name === null ? `sheet ${unit.sheet.number}` : `sheet ${unit.sheet.number} "${unit.sheet.name}"`)
  }
  if (unit.rows !== undefined) parts.push(span("row", "rows", unit.rows))
  if (unit.time === undefined && unit.segments !== undefined) parts.push(span("segment", "segments", unit.segments))
  return parts.join(", ")
}

// Files with the same content as a file (src/sameContent.tsx): under a search result, and after the last one named.
export const sameContentWords = (others: number): string => `Same content in ${counted(others, "more file", "more files")}`
export const moreFilesWords = (more: number): string => `and ${whole.format(more)} more`

// The passage's text on one line, with the ellipsis when the answer cut it.
export const lineOf = (unit: Unit): string => {
  const text = unit.text.replace(/\s+/gu, " ").trim()
  return unit.truncated && !text.endsWith("…") ? `${text}…` : text
}

export const matchedWords = (unit: Unit): string =>
  unit.matched.map((engine) => engine === "exact" ? "exact terms" : engine === "vector" ? "meaning" : engine).join(", ")

// What the live region says about an answer: the state words and the count, or that nothing was found.
export const announcementOf = (query: string, answer: Answer): string => {
  const words = stateLine(answer)
  if (answer.search.state !== "ready") return words
  const passages = answer.notes.reduce((total, note) => total + note.units.length, 0)
  const count = answer.notes.length === 0
    ? `Nothing found for “${query}”.`
    : `${counted(answer.notes.length, "note", "notes")}, ${counted(passages, "passage", "passages")}.`
  return [count, words].filter((part) => part !== "").join(" ")
}

export const twoDecimals = (value: number): string => value.toFixed(2)

// ---- The written answer (SPEC-091, DEC-367) ----------------------------------------------------

// A query that ends with a question mark asks for its answer by itself; any other waits for the button.
export const endsWithQuestion = (query: string): boolean => /[?？؟]$/u.test(trimQuery(query))

const WrittenPassage = Schema.Struct({
  text: Schema.optionalKey(Schema.String),
  sourceReference: Schema.optionalKey(Schema.String),
  sourceUnavailable: Schema.optionalKey(Schema.String),
  unitId: Schema.optionalKey(Schema.String),
  page: Schema.optionalKey(Range),
  slide: Schema.optionalKey(Count),
  sheet: Schema.optionalKey(Schema.Struct({ number: Count, name: Schema.NullOr(Schema.String) })),
  n: Schema.Int,
  cited: Schema.Boolean,
  contentId: Schema.String,
  note: Schema.Struct({ contentId: Schema.String, epoch: Count }),
  range: Schema.Struct({ offset: Count, bytes: Count }),
  fileIds: Schema.Array(Schema.String),
  // SPEC-105: where the passage came from (a graph passage is not in the results below), the graph's objects read from it, and
  // the author of its source, reserved and always null for now: accepted as it is, so filling it later breaks no page.
  origin: Schema.Literals(["search", "graph"]),
  objects: Schema.Array(Schema.Struct({ objectId: Schema.String, name: Schema.String, type: Schema.String })),
  author: Schema.NullOr(Schema.Unknown)
})

const WrittenStatement = Schema.Struct({
  destinations: Schema.optionalKey(Schema.Array(Destination)),
  id: Schema.String,
  text: Schema.String,
  cites: Schema.Array(Count),
  // The numbers of the graph links the statement used, the kinds the meaning check looked at, whether it was checked, and the
  // links between statements, reserved and always null for now.
  facts: Schema.Array(Count),
  kinds: Schema.Array(Schema.String),
  qualifier: Schema.optionalKey(Schema.Struct({
    reason: Schema.Literal("date_conflict"), alternatives: Schema.Array(Schema.String), passages: Schema.Array(Count)
  })),
  evidenceStatus: EvidenceStatus,
  lines: Schema.optionalKey(Schema.Array(Schema.Struct({ passage: Schema.Number, ...Row.fields, text: Schema.String }))),
  check: Schema.Literals(["supported", "not_needed", "unresolved", "unavailable"]),
  // SPEC-325: the marks code put on the statement (`scope_passages_found` is the one the page words), whether it is past the shown
  // limit, and the year the evidence inferred (the written date, the year and the rule that gave it).
  marks: Schema.optionalKey(Schema.Array(Schema.String)),
  overflow: Schema.optionalKey(Schema.Boolean),
  yearQualifier: Schema.optionalKey(Schema.Struct({ written: Schema.String, year: Count, basis: Schema.String })),
  yearQualifiers: Schema.optionalKey(Schema.Array(Schema.Struct({ written: Schema.String, year: Count, basis: Schema.String }))),
  links: Schema.NullOr(Schema.Unknown)
})

// What was still being indexed when the answer was written (SPEC-068 Amendment 1, Amendment 2 point 7). The page reads it apart from the
// answer: an `index` it cannot read gives no index line, and the answer still decodes and shows.
const WrittenIndex = Schema.Struct({ pendingNotes: Count, pendingVectors: Count, complete: Schema.Boolean })
const readIndex = Schema.decodeUnknownOption(WrittenIndex)

const WrittenAnswerBody = Schema.Struct({
  operationId: Schema.String,
  searchOperationId: Schema.String,
  searchReused: Schema.Boolean,
  // Any value: `readWritten` reads it apart, so one that is `null`, or lacks a field, or has a field of another type costs the answer nothing.
  index: Schema.optionalKey(Schema.Unknown),
  answer: Schema.Struct({
    // A state this page has no words for shows nothing, as the table says for the states that need no words.
    state: Schema.String,
    reason: Schema.optionalKey(Schema.String),
    statements: Schema.Array(WrittenStatement),
    missing: Schema.NullOr(Schema.String),
    // SPEC-325: what became of `missing` (`supported`, `withheld_verdict`, `unchecked`, ...) and whether it says "in the passages found".
    missingOutcome: Schema.optionalKey(Schema.String),
    missingScope: Schema.optionalKey(Schema.Boolean),
    // Every statement a check removed (both checks); `removedMeaning` is the part the meaning check removed.
    removed: Count,
    removedMeaning: Count,
    // Display-only states, so a state a later version adds is shown as the failure line only when it is one of the known ones.
    meaningCheck: Schema.Struct({ state: Schema.String }),
    graph: Schema.Struct({
      ...ReviewDetails,
      state: Schema.String,
      facts: Schema.Array(Schema.Struct({
        ...ClaimDetails,
        n: Count, passage: Schema.optionalKey(Count), current: Schema.optionalKey(Schema.Boolean),
        relation: Schema.optionalKey(Schema.String),
        // SPEC-326 B7: what a fact shows beside its text.
        modality: Schema.optionalKey(Schema.NullOr(Schema.String)),
        marks: Schema.optionalKey(Schema.Array(Schema.String)),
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
      }))
    }),
    passages: Schema.Array(WrittenPassage)
  })
})
export type Written = Omit<typeof WrittenAnswerBody["Type"], "index"> & { readonly index?: typeof WrittenIndex["Type"] }
export type WrittenPassageType = typeof WrittenPassage["Type"]

const decodeWritten = Schema.decodeUnknownOption(WrittenAnswerBody)
export const readWritten = (body: unknown): Option.Option<Written> =>
  Option.map(decodeWritten(body), ({ index, ...rest }): Written => {
    const read = index === undefined ? Option.none() : readIndex(index)
    return Option.isSome(read) ? { ...rest, index: read.value } : rest
  })

// The page waits for a written answer longer than the server does (`answerWaitMs` in apps/server/src/Search.ts, 195 s: a slow local
// model's reply, its check and the search before them, SPEC-327). If the page gave up first, a finished answer would be lost and
// "Try again" would pay for it a second time. The 15 seconds over are for the server's reply to arrive.
export const writtenLimit = 210_000

// The address asks for the graph's links with `graph=1` (SPEC-106); any other address, `graph=0` included (retired), asks for the
// default: no `graph` is sent, and the server does not read the graph without it (SPEC-326 Amendment 2).
export const graphOnIn = (search: string): boolean => new URLSearchParams(search).get("graph") === "1"

export type WrittenOutcome =
  | { readonly kind: "written"; readonly written: Written }
  | { readonly kind: "failed"; readonly operationId: string | undefined }
  | { readonly kind: "silent" }

// Asks `POST /notes/answer`, naming the search the page shows so the module reuses its passages.
export const askAnswer = async (
  query: string,
  searchOperationId: string,
  cancel: AbortSignal,
  fetcher: (input: string, init: RequestInit) => Promise<Response> = (input, init) => browserFetch(api(input), init),
  limit: number = writtenLimit,
  graphOn: boolean = false
): Promise<WrittenOutcome> => {
  try {
    const response = await fetcher("/notes/answer", {
      method: "POST",
      headers: { "content-type": "application/json" },
      // `graph` is sent only to ask for the graph; otherwise the server's default stands.
      body: JSON.stringify({ ...requestOf(query), searchOperationId, ...(graphOn ? { graph: true } : {}) }),
      signal: AbortSignal.any([cancel, AbortSignal.timeout(limit)])
    })
    const operationId = response.headers.get("x-operation-id") ?? undefined
    let body: unknown
    try {
      body = await response.json()
    } catch {
      return { kind: "failed", operationId }
    }
    if (response.status === 200) {
      const written = readWritten(body)
      return Option.isSome(written) ? { kind: "written", written: written.value } : { kind: "failed", operationId }
    }
    return { kind: "failed", operationId }
  } catch {
    return { kind: "silent" }
  }
}

const StatusBody = Schema.Struct({ state: Schema.String })
const readStatus = Schema.decodeUnknownOption(StatusBody)

// Whether an answer can be asked here (`GET /notes/answer`): the block and the button show only for "configured".
export const askStatus = async (
  cancel: AbortSignal,
  fetcher: (input: string, init: RequestInit) => Promise<Response> = (input, init) => browserFetch(api(input), init)
): Promise<string> => {
  try {
    const response = await fetcher("/notes/answer", { method: "GET", signal: AbortSignal.any([cancel, AbortSignal.timeout(10_000)]) })
    if (response.status !== 200) return "unknown"
    const status = readStatus(await response.json())
    return Option.isSome(status) ? status.value.state : "unknown"
  } catch {
    return "unknown"
  }
}

// The answers this tab has had, kept by question as the search answers are, so Back shows one with no request.
const hadWritten = new Map<string, Written>()
// ... and by the graph switch, so an answer written without the graph is never shown for the same question asked with `graph=1`.
const writtenKey = (query: string, graphOn: boolean): string => graphOn ? `graph=1\n${query}` : query
// An answer that asks to be tried again (no answer this time, a wrong language, no statement) is not kept: Back and Forward ask again.
export const rememberWritten = (query: string, written: Written, graphOn: boolean = false): void => {
  if (retryable(written)) return
  const key = writtenKey(query, graphOn)
  hadWritten.delete(key)
  hadWritten.set(key, written)
  while (hadWritten.size > keptAnswers) hadWritten.delete(hadWritten.keys().next().value!)
}
export const recallWritten = (query: string, graphOn: boolean = false): Written | undefined => hadWritten.get(writtenKey(query, graphOn))

export const writingWords = "Writing an answer from the passages below"
export const noAnswerWords = "No answer this time"
export const notFoundWords = "The passages found do not answer this question"
// SPEC-106: a `rejected` answer says why. The first two ask to be tried again; the third is followed by the lines that say what
// was removed and why.
export const wrongLanguageWords = "The answer came back in another language than the question, so it is not shown."
export const noStatementsWords = "The model wrote no statement from the passages."
export const noStatementShownWords = "No statement of the answer could be shown."
// Amendment 4: the model failed on an answer a moment ago, so the job is held and this one was not asked.
export const jobHeldWords = "The model failed on an answer a moment ago, so this one was not asked. Try again shortly."
export const checkFailedWords = "The answer could not be checked this time, so nothing unchecked is shown."
export const rejectedWordsOf = (reason: string | undefined): string =>
  reason === "wrong_language" ? wrongLanguageWords : reason === "no_statements" ? noStatementsWords
    : reason === "check_unavailable" ? checkFailedWords : noStatementShownWords
export const refusedWords = (reason: string | undefined): string =>
  reason === "daily_cap_reached"
    ? "Today's limit on written answers is used up."
    : reason === "update_in_progress"
    ? "The app is being updated. Try again in a few minutes."
    : "Written answers are not allowed for this material on this instance."
export const removedWords = (removed: number): string =>
  `${counted(removed, "statement", "statements")} removed: not supported by the passages`
// SPEC-105: what the meaning check removed, and what it could not do.
// SPEC-325 B1: the check can also drop a true statement, so the words say only that it did not confirm it, never that the sources disagree.
export const removedMeaningWords = (removed: number): string =>
  `The answer may be incomplete: ${counted(removed, "statement", "statements")} ${removed === 1 ? "was" : "were"} removed, because the check did not confirm ${removed === 1 ? "it" : "them"} in the sources. The passages found are below.`
// A `missing` the check refused or gave no verdict for (`withheld_verdict`) would otherwise leave a half answer looking whole.
export const missingRemovedWords = "A sentence about what the passages do not say was removed: the check did not confirm it."
export const meaningCheckFailures: ReadonlyArray<string> = ["timed_out", "unavailable", "failed", "bad_answer", "daily_cap_reached", "no_time"]
export const checkFailed = (written: Written): boolean => meaningCheckFailures.includes(written.answer.meaningCheck.state)
// The could-not-check line under an answer whose words already say it (a rejected `check_unavailable`) is not said twice.
export const showsCheckFailed = (written: Written): boolean =>
  checkFailed(written) && !(written.answer.state === "rejected" && written.answer.reason === "check_unavailable")
export const scopeWords = "in the passages found"
export const moreWords = (count: number): string => `more in the sources (${count})`
// Where the year of a day comes from is said in one place for every page (SPEC-330): the Lake package's `DateBasis`.
export { basisWords, yearWords }
// The statements shown at once, and those Web collapses under "more in the sources" (the child marks them `overflow`; none is removed).
export const shownStatements = (written: Written) => written.answer.statements.filter((s) => s.overflow !== true)
export const overflowStatements = (written: Written) => written.answer.statements.filter((s) => s.overflow === true)
// `missing` is shown whole, with its scope when the check judged it an absence over all the passages.
export const missingWords = (written: Written): string | undefined =>
  written.answer.missing === null ? undefined
    : written.answer.missingScope === true ? `${written.answer.missing} (${scopeWords})` : written.answer.missing
// Statements removed by the citation check alone: `removed` counts both checks, and the meaning check has its own line.
export const removedByCitations = (written: Written): number => Math.max(0, written.answer.removed - written.answer.removedMeaning)
// The documents the passages are from, counted by their content: several files with the same content are one document here.
export const documentsOf = (written: Written): number => new Set(written.answer.passages.map((passage) => passage.contentId)).size
// "and M links of the graph" only when the graph gave links to this answer.
export const sourcesWords = (passages: number, documents: number, links?: number): string =>
  `Written by a model from ${counted(passages, "passage", "passages")} of ${counted(documents, "document", "documents")}${links === undefined ? "" : ` and ${counted(links, "link", "links")} of the graph`}; check the sources.`
export const linksOf = (written: Written): number | undefined =>
  written.answer.graph.state === "used" ? written.answer.graph.facts.length : undefined
// The marks of one statement, plain text: through the graph, and checked against its source.
export const joinedWords = "joined through the graph"
export const checkedWords = "checked against the source"
// SPEC-338: a cited passage is the transcript of a recording, which does not show who is speaking.
export const transcriptWords = "checked against the transcript"
export const speakerWords = "The transcript of a recording does not show who is speaking. A name given to a speaker may be a guess: listen to the place."
// A sentence that named a person gave way to what the recording itself says.
export const ownLinesWords = "The recording's own lines, in place of a sentence that may name the wrong person."
export const noLinesWords = "The sentence written about this place is not shown: it might name the wrong person, and no line of the recording could be matched to it. Listen to the place."
export const linesWords = "The transcript does not show who is speaking. Where a sentence might have named the wrong person, the recording's own lines are shown instead. " +
  "Each line may be another person's, and a name in one line need not belong to the next: listen to the place."
export const showsLines = (written: Written): boolean => written.answer.statements.some((s) => s.lines !== undefined)
export const speakerUnmarked = (written: Written): boolean =>
  written.answer.statements.some((s) => s.marks?.includes("speaker_not_marked") === true)
// SPEC-326 Amendment 2: the mark `number_not_in_cited` says only that a number was not matched in the cited passages (SPEC-325 B1.4
// decides the mark, also for "3" against "03"); it never says that the number is absent or wrong. SPEC-330: it is also set when a year
// stands beside a day that no cited line puts together. The server sets it again from the final citations, so it is shown beside `recited` too.
export const numberWords = "a number or a year here was not matched in the cited passages; check it"
export const proofWords = (status?: "changed" | "unavailable") =>
  status === "changed" ? "Source changed · request a fresh answer" : "Source could not be verified"

export const marksOf = (statement: Written["answer"]["statements"][number]): ReadonlyArray<string> => [
  ...(statement.facts.length > 0 ? [joinedWords] : []),
  ...(statement.marks?.includes("scope_passages_found") ? [scopeWords] : []),
  ...(statement.marks?.includes("number_not_in_cited") ? [numberWords] : []),
  ...(statement.yearQualifiers ?? (statement.yearQualifier ? [statement.yearQualifier] : [])).map(yearWords),
  ...(statement.check === "unavailable" ? [proofWords(statement.evidenceStatus)] : []),
  ...(statement.check === "unresolved" || statement.qualifier
    ? [statement.qualifier ? "Unresolved date · " + statement.qualifier.alternatives.join(" / ") : "Unresolved date"]
    : statement.check === "supported" ? [statement.marks?.includes("speaker_not_marked") ? transcriptWords : checkedWords] : [])
]

// What a state of the answer says in the block, or undefined when it says nothing (and the Try again button, when it shows).
export const stateWordsOf = (written: Written): string | undefined => {
  const { state, reason } = written.answer
  if (state === "not_found") return missingWords(written) ?? notFoundWords
  if (state === "rejected") return rejectedWordsOf(reason)
  if (state === "refused") return refusedWords(reason)
  if ((state === "unavailable" || state === "failed") && reason === "job_held") return jobHeldWords
  if (state === "timed_out" || state === "unavailable" || state === "failed") return noAnswerWords
  return undefined
}
export const retryable = (written: Written): boolean =>
  ["timed_out", "unavailable", "failed"].includes(written.answer.state) ||
  (written.answer.state === "refused" && written.answer.reason === "update_in_progress") ||
  (written.answer.state === "rejected" && ["wrong_language", "no_statements", "check_unavailable"].includes(written.answer.reason ?? ""))
// The line for a dropped `missing` (SPEC-325 B1): only when the check refused it or gave no verdict, in `answered` and `not_found`, and not
// when the check could not run (the could-not-check line covers it).
export const showsMissingRemoved = (written: Written): boolean =>
  written.answer.missingOutcome === "withheld_verdict" && ["answered", "not_found"].includes(written.answer.state) && !checkFailed(written)
// The meaning check's removal line shows only when the check ran: when it could not, its removals are the check's failure, said once.
export const showsRemovedMeaning = (written: Written): boolean => written.answer.removedMeaning > 0 && !checkFailed(written)
// The line under a written answer when the index was still being built (SPEC-068 Amendment 1, Part B), or undefined: the index is
// complete or absent, or the state is one that wrote nothing from passages. `no_passages` has no answer, so its words speak of the search.
export const indexWords = (written: Written): string | undefined => {
  const index = written.index
  if (index === undefined || index.complete) return undefined
  const waiting = `Indexing wasn't finished (${counted(index.pendingNotes, "note", "notes")}, ${counted(index.pendingVectors, "passage", "passages")} waiting)`
  if (written.answer.state === "no_passages") return `${waiting}: the search may have missed what isn't indexed yet.`
  return ["answered", "not_found", "rejected"].includes(written.answer.state) ? `${waiting}: this answer may miss something.` : undefined
}
export const showsBlock = (written: Written): boolean =>
  written.answer.state === "no_passages"
    ? indexWords(written) !== undefined
    : !["search_not_ready", "not_configured"].includes(written.answer.state)

// The id a passage of the results has in the page, from what the answer says of a passage, so a `[n]` finds it.
export const passageKey = (noteContentId: string, offset: number): string => `${noteContentId}@${offset}`
export const passageDomId = (key: string): string => `kos-passage-${key}`
