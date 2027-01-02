// The search console (SPEC-066, DEC-066): a person asks the notes a question from a terminal.
//
//   pnpm --silent run search [options] "question"
//   node apps/server/src/SearchCommand.ts [options] "question"        (from the repository root)
//
// Never `pnpm search`: pnpm's own command of that name searches its package registry and wins over a script.
//
// The console is an MCP client of the tool `search` (docs/mcp-schema.md, "Searching the notes"), as an agent is: it
// initializes a session on `<url>/mcp`, calls the tool, reads each note's file name with `get_object` (human output
// only), and ends the session with `DELETE /mcp` whatever the outcome after `initialize`. It holds no search logic and
// checks nothing the tool checks. It imports nothing of the server, so it starts at once under Node.
//
// Once access keys are on (SPEC-362), it needs one: the owner's, or an agent's of that workspace. It takes the file that holds it, never the key
// itself, which the shell's history would keep. The key is in no output and in no event.
//
// Its output is stdout; a failure is one line on stderr and an exit code (2 usage, 3 refused, 4 no server, 1 the module
// is not ready). With `--log` its events go to stderr as JSON lines in the server's trace form, function
// `SearchCommand`: counts, states and reason codes, never the query, a passage, a name or the URL's path.
//
// The words of the state line are the web window's too (apps/web/src/search.ts): each keeps its own copy, and a unit test
// of each checks that every code of the module's engines and states has its words (SPEC-066, "Words for the states").
import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"
import { resolve } from "node:path"
import { env } from "node:process"

// ---- The words ---------------------------------------------------------------------------------------------------

/** A state's words: `undefined` shows nothing. A copy of the table in SPEC-066, kept beside `apps/web/src/search.ts`. */
export const stateWords = {
  starting: "Search is starting; try again in a few seconds.",
  disabled: "Search is turned off on this server.",
  stopping: "Search is stopping."
} as const
export const downWords = (reason: string) => reason === "disabled" ? stateWords.disabled : `Search is down (${reason}).`

export const engineWords = {
  words: { used: "words used", no_terms: "no words to match" },
  exact: { used: "exact terms used", no_terms: undefined },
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
    not_needed: undefined,
    loading: "no reranking: starting",
    not_configured: "no reranking: not set up",
    timed_out: "no reranking: didn't answer in time",
    unavailable: "no reranking: unavailable just now",
    failed: "no reranking: failed"
  }
} as const satisfies Record<string, Record<string, string | undefined>>
export const meaningOnlyWords = "the question has no words to match: meaning only"

// ---- Reading what the tool answered ---------------------------------------------------------------------------------

type Json = Record<string, any>

interface Passage {
  rank: number
  score: number
  relevance?: number
  text: string
  truncated: boolean
  range: { offset: number; bytes: number }
  page?: { first: number; last: number }
  time?: { startMs: number; endMs: number }
  segments?: { first: number; last: number }
  slide?: number
  sheet?: { number: number; name: string | null }
  rows?: { first: number; last: number }
  matched: ReadonlyArray<string>
  via: ReadonlyArray<string>
}

interface NoteHit {
  contentId: string
  note: { contentId: string }
  current: boolean
  fileIds: ReadonlyArray<string>
  kind: string
  docType: string | null
  topic: string | null
  units: ReadonlyArray<Passage>
}

export interface Answer {
  operationId: string
  search: { state: string; reason?: string }
  index: { notes: number; units: number; pendingNotes: number; pendingVectors: number; complete: boolean }
  engines?: { words: string; exact: string; vectors: string; reranker: string }
  notes: ReadonlyArray<NoteHit>
}

/**
 * Text from the notes, the Lake or the server, made safe for a terminal: escape sequences (CSI, OSC, any other ESC),
 * C0 controls except newline and tab, DEL and C1 controls are removed. `--json` is JSON and is not cleaned: its
 * encoding escapes them.
 */
export const clean = (text: string): string =>
  text
    .replace(/\u001b\[[0-?]*[ -/]*[@-~]/gu, "")
    .replace(/\u001b\][^\u0007\u001b]*(?:\u0007|\u001b\\)?/gu, "")
    .replace(/\u001b[\s\S]?/gu, "")
    .replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/gu, "")

const count = (value: number) => value.toLocaleString("en-US")
const plural = (n: number, one: string, many: string) => `${count(n)} ${n === 1 ? one : many}`

/** The words of a module that is not ready, or `undefined` when it is. */
export const notReady = (answer: Answer): string | undefined => {
  const { state, reason } = answer.search
  if (state === "ready") return undefined
  if (state === "starting") return stateWords.starting
  if (state === "stopping") return stateWords.stopping
  return downWords(clean(reason ?? "unknown"))
}

/** The line that opens the output: what took part, and whether the index is complete. */
export const stateLine = (answer: Answer): string => {
  const unready = notReady(answer)
  if (unready !== undefined) return `Search: ${unready}`
  const entries: Array<string> = []
  const engines = answer.engines
  if (engines !== undefined) {
    const table = engineWords as Record<string, Record<string, string | undefined>>
    if (engines.words === "no_terms" && engines.exact === "no_terms") entries.push(meaningOnlyWords)
    else {
      for (const key of ["words", "exact"] as const) {
        const words = table[key]![engines[key]]
        if (words !== undefined) entries.push(words)
      }
    }
    for (const key of ["vectors", "reranker"] as const) {
      const words = table[key]![engines[key]]
      if (words === undefined) continue
      entries.push(key === "vectors" && engines.vectors === "pending"
        ? `${words} (${plural(answer.index.pendingVectors, "passage", "passages")} to go)`
        : words)
    }
  }
  const { index } = answer
  entries.push(index.complete
    ? `index complete (${plural(index.notes, "note", "notes")}, ${plural(index.units, "passage", "passages")})`
    : `Indexing isn't finished (${plural(index.pendingNotes, "note", "notes")}, ${plural(index.pendingVectors, "passage", "passages")} waiting): results may be incomplete.`)
  return `Search: ${entries.join(" · ")}`
}

const clock = (ms: number) => {
  const seconds = Math.floor(ms / 1000)
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = String(seconds % 60).padStart(2, "0")
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`
}
const span = (first: number, last: number) => first === last ? `${first}` : `${first}–${last}`

/** Where a passage sits in its note: a page, a time, a slide, a sheet and rows, or segments; nothing when it has none. */
export const placeOf = (passage: Pick<Passage, "page" | "time" | "segments" | "slide" | "sheet" | "rows">): string => {
  const parts: Array<string> = []
  if (passage.page !== undefined) parts.push(`${passage.page.first === passage.page.last ? "page" : "pages"} ${span(passage.page.first, passage.page.last)}`)
  if (passage.time !== undefined) parts.push(`${clock(passage.time.startMs)}–${clock(passage.time.endMs)}`)
  if (passage.slide !== undefined) parts.push(`slide ${passage.slide}`)
  if (passage.sheet !== undefined) {
    parts.push(passage.sheet.name === null ? `sheet ${passage.sheet.number}` : `sheet ${passage.sheet.number} "${passage.sheet.name}"`)
  }
  if (passage.rows !== undefined) parts.push(`${passage.rows.first === passage.rows.last ? "row" : "rows"} ${span(passage.rows.first, passage.rows.last)}`)
  if (passage.segments !== undefined && passage.time === undefined) {
    parts.push(`segments ${span(passage.segments.first, passage.segments.last)}`)
  }
  return parts.join(", ")
}

const matchedWords = { words: "words", exact: "exact terms", vector: "meaning" } as const

const collapse = (text: string, truncated: boolean) => {
  const flat = clean(text).replace(/\s+/gu, " ").trim()
  return truncated && !flat.endsWith("…") ? `${flat}…` : flat
}

const shortId = (contentId: string) => {
  const digest = contentId.slice("sha256:".length)
  return `sha256:${digest.slice(0, 4)}…${digest.slice(-4)}`
}

/** The human output. `names` maps a file ID to the file's name where it could be read. */
export const render = (answer: Answer, names: ReadonlyMap<string, string>): string => {
  const lines: Array<string> = [stateLine(answer)]
  const units = answer.notes.reduce((total, note) => total + note.units.length, 0)
  lines.push(`${plural(answer.notes.length, "note", "notes")}, ${plural(units, "passage", "passages")} · operation ${answer.operationId}`)
  if (answer.notes.length === 0 && notReady(answer) === undefined) lines.push("", "Nothing found.")
  for (const [index, note] of answer.notes.entries()) {
    lines.push("")
    const first = note.fileIds[0]
    const given = first === undefined ? undefined : names.get(first)
    const name = given === undefined ? undefined : collapse(given, false)
    const topic = note.topic === null ? undefined : collapse(note.topic, false)
    let heading: string
    if (name !== undefined) heading = topic === undefined ? name : `${name} — ${topic}`
    else heading = `${topic ?? "(no topic)"} ${clean(shortId(note.contentId))}`
    const kind = clean(note.docType === null ? note.kind : `${note.kind} · ${note.docType}`)
    heading += `  [${kind}]`
    if (note.fileIds.length > 1) heading += ` (+${note.fileIds.length - 1} more files)`
    if (!note.current) heading += " [earlier version]"
    lines.push(`${index + 1}. ${heading}`)
    for (const passage of [...note.units].sort((a, b) => a.rank - b.rank)) {
      const facts = [`#${passage.rank}`]
      const place = placeOf(passage)
      if (place !== "") facts.push(place)
      facts.push(`score ${passage.score.toFixed(2)}`)
      if (passage.relevance !== undefined) facts.push(`relevance ${passage.relevance.toFixed(2)}`)
      const matched = passage.matched.map((engine) => matchedWords[engine as keyof typeof matchedWords] ?? clean(engine)).join(", ")
      if (matched !== "") facts.push(matched)
      const guides = passage.via.filter((row) => row !== "unit")
      const heads = facts.join(" · ")
      lines.push(`   ${heads}${guides.length === 0 ? "" : ` · via ${clean(guides.join(", "))}`}`)
      lines.push(`       ${collapse(passage.text, passage.truncated)}`)
      lines.push(`       read_note contentId=${clean(note.contentId)} offset=${passage.range.offset} maxBytes=${Math.max(passage.range.bytes, 1024)}`)
    }
  }
  return lines.join("\n") + "\n"
}

// ---- The arguments --------------------------------------------------------------------------------------------------

export const usage = "Usage: pnpm --silent run search [--url URL] [--limit N] [--units N] [--all] [--kind K] [--doc-type T] " +
  "[--person P] [--org O] [--place P] [--tag T] [--file ID] [--content ID] [--key-file PATH] [--json] [--log] [--] question"

export interface Options {
  readonly url: string
  readonly json: boolean
  readonly log: boolean
  /** The file that holds the access key. */
  readonly keyFile?: string
  readonly request: Json
}

const listOptions = {
  "--kind": "kinds", "--doc-type": "docTypes", "--person": "people", "--org": "organizations", "--place": "places",
  "--tag": "tags", "--file": "fileIds", "--content": "contentIds"
} as const

/** The options and the request the arguments make, or the usage error. `port` is the server's `PORT`, when set. */
export const parseArguments = (
  argv: ReadonlyArray<string>,
  port: string | undefined
): { readonly ok: true; readonly options: Options } | { readonly ok: false; readonly message: string } => {
  let url = `http://127.0.0.1:${port === undefined || port === "" ? "8100" : port}`
  let json = false
  let log = false
  let keyFile: string | undefined
  let limit: number | undefined
  let units: number | undefined
  let all = false
  const filters: Record<string, Array<string>> = {}
  const words: Array<string> = []
  const fail = (message: string) => ({ ok: false, message: `${message}\n${usage}` }) as const
  const integer = (name: string, value: string) => /^-?\d+$/u.test(value) ? Number(value) : fail(`${name} takes a whole number.`)
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i]!
    if (arg === "--") {
      words.push(...argv.slice(i + 1))
      break
    }
    if (!arg.startsWith("--")) {
      words.push(arg)
      continue
    }
    if (arg === "--json") json = true
    else if (arg === "--log") log = true
    else if (arg === "--all") all = true
    else if (arg === "--url" || arg === "--key-file" || arg === "--limit" || arg === "--units" || arg in listOptions) {
      const value = argv[++i]
      // A value that looks like an option is an option left without its value.
      if (value === undefined || value.startsWith("--")) return fail(`${arg} needs a value.`)
      if (arg === "--url") url = value
      else if (arg === "--key-file") keyFile = value
      else if (arg === "--limit" || arg === "--units") {
        const number = integer(arg, value)
        if (typeof number !== "number") return number
        if (arg === "--limit") limit = number
        else units = number
      } else (filters[listOptions[arg as keyof typeof listOptions]] ??= []).push(value)
    } else return fail(`Unknown option ${arg}.`)
  }
  const query = words.join(" ")
  if (query.trim() === "") return fail("Give a question to search for.")
  const request: Json = { query }
  if (limit !== undefined) request.limit = limit
  if (units !== undefined) request.unitsPerNote = units
  if (all) request.versions = "all"
  if (Object.keys(filters).length > 0) request.filters = filters
  return { ok: true, options: { url, json, log, ...(keyFile === undefined ? {} : { keyFile }), request } }
}

// ---- Asking ---------------------------------------------------------------------------------------------------------

/** What the console writes and reads: the network, the two streams, and the signal that stops it. */
export interface Io {
  readonly fetch: typeof fetch
  readonly out: (text: string) => void
  readonly err: (text: string) => void
  readonly signal?: AbortSignal | undefined
  /** The access key, from the file of `--key-file`. */
  readonly key?: string | undefined
  /** How long each request waits for its answer; 45 s unless a test says less. */
  readonly timeoutMs?: number | undefined
}

const callTimeoutMs = 45_000
const closeTimeoutMs = 5_000
const protocolVersion = "2025-06-18"

class Failure {
  readonly message: string
  readonly exit: number
  readonly stage: "connect" | "initialize" | "call"
  readonly reason: string
  constructor(exit: number, stage: Failure["stage"], reason: string, message: string) {
    this.message = message
    this.exit = exit
    this.stage = stage
    this.reason = reason
  }
}

const noServer = (url: string, cause: string) => `No Knowledge OS server answered at ${url}: ${cause}.`

const causeOf = (error: unknown): { reason: string; words: string } => {
  const name = error instanceof Error ? error.name : ""
  if (name === "TimeoutError") return { reason: "timed_out", words: "it timed out" }
  if (name === "AbortError") return { reason: "interrupted", words: "interrupted" }
  const inner = error instanceof Error ? error.cause as { code?: string; errors?: ReadonlyArray<{ code?: string }> } | undefined : undefined
  // A name that resolves to several addresses fails with one error per address.
  const code = inner?.code ?? inner?.errors?.[0]?.code ?? ""
  if (code === "ECONNREFUSED") return { reason: "not_running", words: "it is not running" }
  if (code === "ECONNRESET" || code === "UND_ERR_SOCKET") return { reason: "reset", words: "the connection was reset" }
  return { reason: "unreachable", words: "it could not be reached" }
}

const messageOf = async (response: Response): Promise<Json | undefined> => {
  const text = await response.text()
  if (text === "") return undefined
  try {
    if ((response.headers.get("content-type") ?? "").includes("text/event-stream")) {
      const data = text.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).pop()
      return data === undefined ? undefined : JSON.parse(data)
    }
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

const eventsOf = (enabled: boolean, io: Io) => (block: string, importance: number, fields: Record<string, string | number | boolean | undefined>) => {
  if (!enabled) return
  io.err(JSON.stringify({ ...fields, timestamp: new Date().toISOString(), importance, function: "SearchCommand", block }) + "\n")
}

/** One search, start to end. Returns the exit code. */
export const run = async (options: Options, io: Io): Promise<number> => {
  const event = eventsOf(options.log, io)
  const endpoint = `${options.url.replace(/\/+$/u, "")}/mcp`
  const host = URL.canParse(options.url) ? new URL(options.url).host : "invalid"
  const query = String(options.request.query)
  event("COMMAND_STARTED", 5, {
    query_chars: [...query.trim()].length,
    filters: Object.keys(options.request.filters ?? {}).length,
    url_host: host
  })
  let session: string | undefined
  let protocol = protocolVersion
  let nextId = 1
  const authorization = io.key === undefined ? {} : { authorization: `Bearer ${io.key}` }

  // A failure of the network, at any point of a request: an interrupt is the person's, the rest is the server's.
  const networkFailure = (stage: Failure["stage"], error: unknown) => {
    const cause = causeOf(error)
    if (cause.reason === "interrupted") return new Failure(130, stage, cause.reason, "Interrupted.")
    return new Failure(4, stage === "initialize" ? "connect" : stage, cause.reason, noServer(options.url, cause.words))
  }

  const send = async (stage: Failure["stage"], message: object, deadline?: AbortSignal) => {
    const signal = AbortSignal.any([
      AbortSignal.timeout(io.timeoutMs ?? callTimeoutMs), ...(io.signal === undefined ? [] : [io.signal]), ...(deadline === undefined ? [] : [deadline])
    ])
    let response: Response
    try {
      response = await io.fetch(endpoint, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "accept": "application/json, text/event-stream",
          "mcp-protocol-version": protocol,
          ...authorization,
          ...(session === undefined ? {} : { "mcp-session-id": session })
        },
        body: JSON.stringify({ jsonrpc: "2.0", ...message }),
        signal
      })
    } catch (error) {
      throw networkFailure(stage, error)
    }
    if (response.status === 401 || response.status === 403) {
      const refusal = await messageOf(response).catch(() => undefined)
      if (io.signal?.aborted === true) throw new Failure(130, stage, "interrupted", "Interrupted.")
      if (response.status === 401) {
        throw new Failure(3, stage, "key_refused", io.key === undefined
          ? `Knowledge OS at ${options.url} asks for an access key. Give the file that holds yours with --key-file.`
          : `Knowledge OS at ${options.url} does not take the key in the file of --key-file.`)
      }
      if (refusal?.reason === "other_key") {
        throw new Failure(3, stage, "other_key", `The key in the file of --key-file does not open ${options.url}: it is another workspace's.`)
      }
      throw new Failure(4, stage, "forbidden", noServer(options.url, "it refused this address"))
    }
    let body: Json | undefined
    try {
      body = await messageOf(response)
    } catch (error) {
      throw networkFailure(stage, error)
    }
    return { response, body }
  }
  const notKnowledgeOs = (stage: Failure["stage"]) => new Failure(4, stage, "not_knowledge_os", noServer(options.url, "it is not Knowledge OS"))

  const callTool = async (name: string, args: object, deadline?: AbortSignal) => {
    const { response, body } = await send("call", { id: nextId++, method: "tools/call", params: { name, arguments: args } }, deadline)
    // A server that answered, but not with a call's answer: its words, not "not Knowledge OS".
    if (response.status === 404) {
      throw new Failure(4, "call", "session_lost", noServer(options.url, "it no longer knows this session"))
    }
    const jsonRpc = body !== undefined && body.jsonrpc === "2.0" && (body.result !== undefined || body.error !== undefined)
    if (!jsonRpc) {
      if (response.status >= 400) {
        throw new Failure(4, "call", "http_status", noServer(options.url, `it answered with HTTP status ${response.status}`))
      }
      throw notKnowledgeOs("call")
    }
    return body as Json
  }

  const close = async () => {
    if (session === undefined) return
    try {
      await io.fetch(endpoint, {
        method: "DELETE",
        headers: { "mcp-session-id": session, "mcp-protocol-version": protocol, ...authorization },
        signal: AbortSignal.timeout(closeTimeoutMs)
      }).then((response) => response.text())
    } catch {
      // The end of a session changes neither the output nor the exit code.
    }
  }

  const fail = (failure: Failure) => {
    event("SEARCH_FAILED", 10, { stage: failure.stage, reason: failure.reason, exit: failure.exit })
    io.err(`${clean(failure.message)}\n`)
    return failure.exit
  }

  try {
    const initialized = await send("initialize", {
      id: nextId++, method: "initialize",
      params: { protocolVersion, capabilities: {}, clientInfo: { name: "knowledge-os-search-console", version: "1" } }
    })
    const result = initialized.body?.result
    session = initialized.response.headers.get("mcp-session-id") ?? undefined
    if (session === undefined || result === undefined || result.serverInfo?.name !== "knowledge-os") throw notKnowledgeOs("initialize")
    if (typeof result.protocolVersion === "string") protocol = result.protocolVersion
    event("SESSION_OPENED", 8, {})
    await send("initialize", { method: "notifications/initialized" })

    const answered = await callTool("search", options.request)
    if (answered.error !== undefined) {
      // -32602 is the tool refusing its arguments: its message is the person's to read. Any other protocol error is the
      // server not answering the call.
      if (answered.error.code !== -32602) {
        throw new Failure(4, "call", "protocol_error", noServer(options.url, `it answered with a protocol error (code ${String(answered.error.code)})`))
      }
      throw new Failure(3, "call", "invalid_arguments", String(answered.error.message ?? "The search was refused."))
    }
    const result2 = answered.result
    const text = (result2?.content?.[0]?.text as string | undefined) ?? ""
    if (result2?.isError === true) {
      // The tool's message names the operation once, in its last sentence.
      throw new Failure(3, "call", "refused", text)
    }
    let structured: Json | undefined = result2?.structuredContent
    if (structured === undefined) {
      try {
        structured = JSON.parse(text)
      } catch {
        throw notKnowledgeOs("call")
      }
    }
    const answer = structured as Answer
    if (typeof answer?.operationId !== "string" || !Array.isArray(answer.notes)) throw notKnowledgeOs("call")

    const unready = notReady(answer)
    const shown = answer.notes.reduce((total, note) => total + note.units.length, 0)
    if (options.json) io.out(JSON.stringify(answer, null, 2) + "\n")
    else {
      // One file name per note shown; a name that cannot be read is left to the note's topic.
      const names = new Map<string, string>()
      // One deadline for all the names, not one per note: past it the rest fall back to their short content ID.
      const deadline = AbortSignal.timeout(io.timeoutMs ?? callTimeoutMs)
      if (unready === undefined) {
        for (const note of answer.notes) {
          if (deadline.aborted) break
          const id = note.fileIds[0]
          if (id === undefined || names.has(id)) continue
          try {
            const object = (await callTool("get_object", { id }, deadline)).result
            if (object?.isError === true) continue
            const detail = object?.structuredContent?.object
            const name = (detail?.name as string | undefined) || (detail?.file?.path as string | undefined)
            if (name !== undefined && name !== "") names.set(id, name)
          } catch (error) {
            if (error instanceof Failure && error.exit === 130) throw error
          }
        }
      }
      io.out(render(answer, names))
    }
    const exit = unready === undefined ? 0 : 1
    event("SEARCH_ANSWERED", 9, { operation_id: answer.operationId, state: answer.search.state, notes: answer.notes.length, units: shown, exit })
    if (unready !== undefined) io.err(`${clean(unready)}\n`)
    return exit
  } catch (error) {
    if (error instanceof Failure) return fail(error)
    return fail(new Failure(4, "call", "unexpected", noServer(options.url, "it answered in a way this console does not know")))
  } finally {
    await close()
  }
}

// ---- The command ----------------------------------------------------------------------------------------------------

// The key in `path`, or undefined when the file has none: a key is one word, without spaces or line ends inside.
const readKey = (path: string): string | undefined => {
  try {
    const key = readFileSync(path, "utf8").trim()
    return /^[!-~]+$/u.test(key) ? key : undefined
  } catch {
    return undefined
  }
}

export const main = async (argv: ReadonlyArray<string>): Promise<number> => {
  const parsed = parseArguments(argv, env["PORT"])
  if (!parsed.ok) {
    process.stderr.write(`${parsed.message}\n`)
    return 2
  }
  const { keyFile } = parsed.options
  const key = keyFile === undefined ? undefined : readKey(keyFile)
  if (keyFile !== undefined && key === undefined) {
    process.stderr.write("The file of --key-file can't be read or holds no access key.\n")
    return 2
  }
  const controller = new AbortController()
  process.once("SIGINT", () => controller.abort())
  return run(parsed.options, {
    fetch,
    out: (text) => void process.stdout.write(text),
    err: (text) => void process.stderr.write(text),
    signal: controller.signal,
    key
  })
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = await main(process.argv.slice(2))
}
