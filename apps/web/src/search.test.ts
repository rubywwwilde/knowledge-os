import { assert, describe, it } from "@effect/vitest"
import { Option, Schema } from "effect"
import { readFileSync } from "node:fs"
import { vi } from "vitest"
import {
  announcementOf,
  type Answer,
  askAnswer,
  writtenLimit,
  askStatus,
  checkFailed,
  checkFailedWords,
  missingWords,
  moreWords,
  overflowStatements,
  rejectedWordsOf,
  numberWords,
  yearWords,
  basisWords,
  scopeWords,
  shownStatements,
  showsCheckFailed,
  endsWithQuestion,
  graphOnIn,
  jobHeldWords,
  noStatementShownWords,
  noStatementsWords,
  showsRemovedMeaning,
  wrongLanguageWords,
  linksOf,
  marksOf,
  speakerUnmarked,
  ownLinesWords,
  noLinesWords,
  linesWords,
  showsLines,
  passageKey,
  readWritten,
  removedByCitations,
  removedMeaningWords,
  missingRemovedWords,
  showsMissingRemoved,
  removedWords,
  documentsOf,
  sameContentWords,
  sourcesWords,
  recallWritten,
  rememberWritten,
  retryable,
  indexWords,
  showsBlock,
  stateWordsOf,
  type Written,
  ask,
  answerLimit,
  clock,
  counted,
  downWords,
  engineWords,
  incompleteLine,
  isTooLong,
  keptAnswers,
  lineOf,
  matchedWords,
  meaningOnly,
  placeOf,
  pythonSpace,
  readAnswer,
  recall,
  remember,
  SearchAnswer,
  stateLine,
  stateWords,
  trimQuery,
  type Unit
} from "./search.ts"

const read = (path: string): string => readFileSync(new URL(path, import.meta.url), "utf8")

describe("the question", () => {
  it("is trimmed with the module's whitespace, not JavaScript's", () => {
    assert.strictEqual(trimQuery(" \u0085\u001ca b 　"), "a b")
    // U+FEFF is whitespace to JavaScript's trim and not to the module.
    assert.strictEqual(trimQuery("﻿a"), "﻿a")
    assert.strictEqual(trimQuery("   "), "")
  })

  it("is trimmed by the set the server holds", () => {
    const server = read("../../server/src/McpSearch.ts")
    const own = (text: string) => /const pythonSpace = ("(?:[^"\\]|\\.)*")/u.exec(text)?.[1]
    assert.isDefined(own(server))
    assert.strictEqual(own(server), JSON.stringify(pythonSpace))
  })

  it("is too long over 1,000 code points", () => {
    assert.isFalse(isTooLong("😀".repeat(1000)))
    assert.isTrue(isTooLong("😀".repeat(1001)))
  })
})

// The codes of `Engines` and `SearchState` as the server writes them.
const serverCodes = () => {
  const text = read("../../server/src/Search.ts")
  const engines = text.slice(text.indexOf("export const Engines"), text.indexOf("const ChildAnswer"))
  const codes: Record<string, Array<string>> = {}
  for (const match of engines.matchAll(/(\w+): Schema\.Literals\(\[([^\]]*)\]/gu)) {
    codes[match[1]!] = [...match[2]!.matchAll(/"(\w+)"/gu)].map((each) => each[1]!)
  }
  const state = text.slice(text.indexOf("export const SearchState"), text.indexOf("export type SearchState"))
  const states = [...state.matchAll(/state: Schema\.Literal\("(\w+)"\)/gu)].map((each) => each[1]!)
  return { codes, states }
}

describe("the words of the state line", () => {
  it("have an entry for every code of Engines and SearchState", () => {
    const { codes, states } = serverCodes()
    assert.deepStrictEqual(Object.keys(codes).sort(), Object.keys(engineWords).sort())
    for (const [engine, list] of Object.entries(codes)) {
      const own = engineWords[engine as keyof typeof engineWords] as Record<string, string>
      assert.deepStrictEqual(Object.keys(own).sort(), [...list].sort(), engine)
    }
    assert.deepStrictEqual([...states].sort(), ["down", "ready", "starting", "stopping"])
    for (const state of states.filter((each) => each !== "down")) assert.property(stateWords, state)
  })
})

const unit = (more: Partial<Unit> = {}): Unit => ({
  unitId: "f12",
  family: "fragment",
  anchor: null,
  range: { offset: 10, bytes: 20 },
  context: "Topic · Heading",
  text: "The text\n  of a passage",
  truncated: false,
  rank: 1,
  score: 3.412,
  matched: ["words"],
  via: ["unit"],
  ...more
})

const answer = (more: Partial<Answer> = {}): Answer => ({
  operationId: "op",
  search: { state: "ready" },
  index: { notes: 42, units: 1311, pendingNotes: 0, pendingVectors: 0, complete: true },
  engines: { words: "used", exact: "no_terms", vectors: "used", reranker: "used" },
  notes: [],
  ...more
})

describe("the state line", () => {
  it("reads as the table says when the cloud jobs run", () => {
    assert.strictEqual(stateLine(answer()), "words used · meaning used · reranker used")
  })

  it("says what is not set up when the module has words only", () => {
    const words = answer({ engines: { words: "used", exact: "used", vectors: "not_configured", reranker: "not_configured" } })
    assert.strictEqual(
      stateLine(words),
      "words used · exact terms used · meaning search isn't set up: words only · no reranking: not set up"
    )
  })

  it("says meaning only when the question has no words to match", () => {
    const meaning = answer({ engines: { words: "no_terms", exact: "no_terms", vectors: "used", reranker: "not_needed" } })
    assert.strictEqual(stateLine(meaning), `${meaningOnly} · meaning used`)
    const some = answer({ engines: { words: "no_terms", exact: "used", vectors: "used", reranker: "used" } })
    assert.strictEqual(stateLine(some), "no words to match · exact terms used · meaning used · reranker used")
  })

  it("counts the passages still to index", () => {
    const pending = answer({
      index: { notes: 3, units: 9, pendingNotes: 0, pendingVectors: 1200, complete: false },
      engines: { words: "used", exact: "no_terms", vectors: "pending", reranker: "not_needed" }
    })
    assert.strictEqual(stateLine(pending), "words used · meaning used, still indexing (1,200 passages to go)")
  })

  it("says what the module is doing when it isn't ready", () => {
    assert.strictEqual(stateLine(answer({ search: { state: "starting" } })), "Search is starting; try again in a few seconds.")
    assert.strictEqual(stateLine(answer({ search: { state: "stopping" } })), "Search is stopping.")
    assert.strictEqual(stateLine(answer({ search: { state: "down", reason: "disabled" } })), "Search is turned off on this server.")
    assert.strictEqual(downWords("crashed"), "Search is down (crashed).")
  })

  it("has a line for an index that isn't finished", () => {
    assert.isUndefined(incompleteLine(answer().index))
    assert.strictEqual(
      incompleteLine({ notes: 1, units: 2, pendingNotes: 4, pendingVectors: 70, complete: false }),
      "Indexing isn't finished (4 notes, 70 passages waiting): results may be incomplete."
    )
  })
})

describe("the place of a passage", () => {
  it("is a page or pages", () => {
    assert.strictEqual(placeOf(unit({ page: { first: 3, last: 3 } })), "page 3")
    assert.strictEqual(placeOf(unit({ page: { first: 3, last: 4 } })), "pages 3–4")
  })

  it("is a time, with hours from one hour", () => {
    assert.strictEqual(clock(42_000), "0:42")
    assert.strictEqual(clock(3_725_000), "1:02:05")
    assert.strictEqual(placeOf(unit({ time: { startMs: 42_000, endMs: 90_000 }, segments: { first: 3, last: 5 } })), "0:42–1:30")
  })

  it("is a slide, a sheet with its rows, or segments when there is no time", () => {
    assert.strictEqual(placeOf(unit({ slide: 5 })), "slide 5")
    assert.strictEqual(
      placeOf(unit({ sheet: { number: 2, name: "Budget" }, rows: { first: 10, last: 40 } })),
      'sheet 2 "Budget", rows 10–40'
    )
    assert.strictEqual(placeOf(unit({ segments: { first: 3, last: 5 } })), "segments 3–5")
  })

  it("is nothing when the answer gives no place", () => {
    assert.strictEqual(placeOf(unit()), "")
  })

  it("has its text on one line, with the ellipsis when cut", () => {
    assert.strictEqual(lineOf(unit()), "The text of a passage")
    assert.strictEqual(lineOf(unit({ truncated: true })), "The text of a passage…")
    assert.strictEqual(lineOf(unit({ text: "Cut…", truncated: true })), "Cut…")
  })
})

describe("the answer", () => {
  it("is read, and a field the reader doesn't know is ignored", () => {
    assert.isTrue(Option.isSome(readAnswer({ ...answer(), later: 1 })))
  })

  it("is refused when a field the reader reads is missing", () => {
    const { index: _index, ...without } = answer()
    assert.isTrue(Option.isNone(readAnswer(without)))
    assert.isTrue(Option.isNone(readAnswer({ ...answer(), notes: "none" })))
  })

  it("is the contract's example, read with unknown fields refused", () => {
    const text = read("../../../docs/mcp-schema.md")
    const open = "<!-- search-example-answer -->"
    const close = "<!-- /search-example-answer -->"
    const from = text.indexOf(open)
    const to = text.indexOf(close)
    assert.isTrue(from >= 0 && to > from, "docs/mcp-schema.md holds no example answer between its markers")
    const block = /```json\n([\s\S]*?)\n```/u.exec(text.slice(from + open.length, to))?.[1]
    assert.isDefined(block)
    const example: unknown = JSON.parse(block!)
    const strict = Schema.decodeUnknownOption(SearchAnswer, { onExcessProperty: "error" })
    assert.isTrue(Option.isSome(strict(example)))
    // The strict reader fails on a field the contract doesn't have, and the runtime reader doesn't.
    const extra = { ...(example as Record<string, unknown>), added: true }
    assert.isTrue(Option.isNone(strict(extra)))
    assert.isTrue(Option.isSome(readAnswer(extra)))
  })
})

const json = (body: unknown, status = 200, headers: Record<string, string> = {}) => async () =>
  Response.json(body, { status, headers })

describe("asking the server", () => {
  const never = new AbortController().signal

  it("waits 45 s by default, so a child's 26 s answer and its slowest 27 s one are not cut (AC-20)", async () => {
    assert.strictEqual(answerLimit, 45_000)
    const timeout = vi.spyOn(AbortSignal, "timeout")
    try {
      await ask("when", never, json(answer()))
      assert.deepStrictEqual(timeout.mock.calls.map((call) => call[0]), [45_000])
    } finally {
      timeout.mockRestore()
    }
  })

  it("shows the server's own answer that search is down, not silence, when the server answers before the limit (AC-20)", async () => {
    const down = { message: "Search is down (unreachable)", operationId: "o9" }
    const outcome = await ask("x", never, json(down, 502, { "x-operation-id": "o9" }))
    assert.deepStrictEqual(outcome, { kind: "failed", operationId: "o9" })
  })

  it("gets the answer", async () => {
    const outcome = await ask("when", never, json(answer()))
    assert.strictEqual(outcome.kind, "answer")
  })

  it("sends the question with the page's limits to its own origin", async () => {
    let seen: { input: string; body: unknown; method: string | undefined } | undefined
    await ask("when", never, async (input, init) => {
      seen = { input, body: JSON.parse(init.body as string), method: init.method }
      return Response.json(answer())
    })
    assert.deepStrictEqual(seen, {
      input: "/notes/search",
      method: "POST",
      body: { query: "when", limit: 20, unitsPerNote: 3 }
    })
  })

  it("shows the server's words for a refused question", async () => {
    const outcome = await ask("x", never, json({ message: "limit is out of range", operationId: "o" }, 400))
    assert.deepStrictEqual(outcome, { kind: "refused", message: "limit is out of range" })
  })

  it("fails with the operation when the search couldn't be answered", async () => {
    const outcome = await ask("x", never, json({ message: "m", operationId: "o1" }, 502, { "x-operation-id": "o1" }))
    assert.deepStrictEqual(outcome, { kind: "failed", operationId: "o1" })
    // 403 cannot come from the app's own origin and is a failure like any other.
    assert.strictEqual((await ask("x", never, json({ message: "no" }, 403))).kind, "failed")
    assert.strictEqual((await ask("x", never, json({ nothing: true }, 200))).kind, "failed")
  })

  it("is silent when the server doesn't answer or the search is cancelled", async () => {
    const down = await ask("x", never, async () => {
      throw new Error("down")
    })
    assert.strictEqual(down.kind, "silent")
    const slow = await ask("x", never, (_input, init) =>
      new Promise<Response>((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(new Error("aborted")))
      }), 20)
    assert.strictEqual(slow.kind, "silent")
  })
})

describe("the answers a tab keeps", () => {
  it("are those of a ready module only, and the last few", () => {
    remember("starting", answer({ search: { state: "starting" } }))
    remember("down", answer({ search: { state: "down", reason: "disabled" } }))
    assert.isUndefined(recall("starting"))
    assert.isUndefined(recall("down"))
    for (let index = 0; index <= keptAnswers; index++) remember(`q${index}`, answer())
    assert.isUndefined(recall("q0"))
    assert.isDefined(recall("q1"))
    assert.isDefined(recall(`q${keptAnswers}`))
  })
})

describe("a value the server adds later", () => {
  it("is shown as it is in the display-only fields, and doesn't refuse the answer", () => {
    const later = {
      ...answer({ engines: { words: "used", exact: "no_terms", vectors: "warming", reranker: "used" } }),
      notes: [{
        contentId: "c", note: { contentId: "n", epoch: 1, bytes: 3 }, current: true, fileIds: [], kind: "text",
        docType: null, topic: null, score: 1,
        units: [{ ...unit(), matched: ["words", "graph"], via: ["unit", "table"] }]
      }]
    }
    const read = readAnswer(later)
    assert.isTrue(Option.isSome(read))
    if (Option.isSome(read)) {
      assert.strictEqual(stateLine(read.value), "words used · warming · reranker used")
      assert.strictEqual(matchedWords(read.value.notes[0]!.units[0]!), "words, graph")
    }
  })
})

describe("singular and plural", () => {
  it("counts 0, 1, 2 and 21", () => {
    const words = [0, 1, 2, 21].map((count) => counted(count, "note", "notes"))
    assert.deepStrictEqual(words, ["0 notes", "1 note", "2 notes", "21 notes"])
  })

  it("is right in the announcement and in the lines about indexing", () => {
    const hit = (units: number) => ({
      contentId: "c", note: { contentId: "n", epoch: 1, bytes: 3 }, current: true, fileIds: [], kind: "text",
      docType: null, topic: null, score: 1, units: Array.from({ length: units }, () => unit())
    })
    assert.strictEqual(announcementOf("q", answer({ notes: [hit(1)] })), "1 note, 1 passage. words used · meaning used · reranker used")
    assert.strictEqual(announcementOf("q", answer({ notes: [hit(2), hit(1)] })), "2 notes, 3 passages. words used · meaning used · reranker used")
    assert.strictEqual(
      incompleteLine({ notes: 1, units: 2, pendingNotes: 1, pendingVectors: 1, complete: false }),
      "Indexing isn't finished (1 note, 1 passage waiting): results may be incomplete."
    )
    const pending = answer({
      index: { notes: 3, units: 9, pendingNotes: 0, pendingVectors: 1, complete: false },
      engines: { words: "used", exact: "no_terms", vectors: "pending", reranker: "not_needed" }
    })
    assert.strictEqual(stateLine(pending), "words used · meaning used, still indexing (1 passage to go)")
  })
})

describe("the written answer", () => {
  const written = (state: string, over: Record<string, unknown> = {}): Written => ({
    operationId: "o", searchOperationId: "s", searchReused: true,
    answer: {
      state, statements: [], missing: null, removed: 0, removedMeaning: 0, meaningCheck: { state: "not_run" },
      graph: { state: "not_read", facts: [] }, passages: [], ...over
    }
  } as Written)
  const statement = (over: Record<string, unknown> = {}) => ({
    id: "s1", text: "A.", cites: [1], facts: [], kinds: [], check: "not_needed", links: null, ...over
  })
  const passage = (over: Record<string, unknown> = {}) => ({
    n: 1, cited: true, contentId: "sha256:a", note: { contentId: "sha256:b", epoch: 1 }, range: { offset: 0, bytes: 10 }, fileIds: ["f"],
    origin: "search", objects: [], author: null, ...over
  })
  const reply = (status: number, body: unknown) =>
    () => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "x-operation-id": "op" } }))

  it("asks by itself only for a question mark of any script at the end", () => {
    assert.isTrue(endsWithQuestion("What is due?  "))
    assert.isTrue(endsWithQuestion("Что это？"))
    assert.isTrue(endsWithQuestion("ما هذا؟"))
    assert.isFalse(endsWithQuestion("camp schedule"))
    assert.isFalse(endsWithQuestion("what? is it"))
  })

  it("reads an answer, sends the search operation, and fails on a body it cannot read", async () => {
    const seen: Array<any> = []
    const good = written("answered", { statements: [statement()] })
    const fetcher = (input: string, init: RequestInit) => {
      seen.push({ input, body: JSON.parse(String(init.body)) })
      return reply(200, good)()
    }
    const outcome = await askAnswer("q?", "search-op", new AbortController().signal, fetcher)
    assert.strictEqual(outcome.kind, "written")
    assert.strictEqual(seen[0].input, "/notes/answer")
    assert.strictEqual(seen[0].body.searchOperationId, "search-op")
    // No `graph` unless the address asked for it: without it the server does not read the graph (SPEC-326 Amendment 2).
    assert.notProperty(seen[0].body, "graph")
    await askAnswer("q?", "search-op", new AbortController().signal, fetcher, undefined, false)
    await askAnswer("q?", "search-op", new AbortController().signal, fetcher, undefined, true)
    assert.notProperty(seen[1].body, "graph")
    assert.strictEqual(seen[2].body.graph, true)
    assert.deepStrictEqual(Object.keys(seen[2].body).sort(), ["graph", "limit", "query", "searchOperationId", "unitsPerNote"])
    assert.deepStrictEqual((await askAnswer("q?", "s", new AbortController().signal, reply(200, { nope: 1 }))), { kind: "failed", operationId: "op" })
    assert.deepStrictEqual((await askAnswer("q?", "s", new AbortController().signal, reply(502, { message: "x" }))), { kind: "failed", operationId: "op" })
    const dead = () => Promise.reject(new Error("down"))
    assert.deepStrictEqual(await askAnswer("q?", "s", new AbortController().signal, dead), { kind: "silent" })
    assert.isTrue(Option.isNone(readWritten({})))
  })

  it("waits for a written answer longer than the server does, so a late local answer is not lost (SPEC-327 AC-7)", () => {
    const source = readFileSync(new URL("../../server/src/Search.ts", import.meta.url), "utf8")
    const found = /export const answerWaitMs = ([0-9_]+)/.exec(source)
    assert.isNotNull(found)
    const serverWait = Number((found as RegExpExecArray)[1]!.replaceAll("_", ""))
    assert.isAbove(writtenLimit, serverWait)
    assert.strictEqual(writtenLimit, 210_000)
  })

  it("stops the old request when the person cancels, even with the longer wait", async () => {
    const cancel = new AbortController()
    let seenSignal: AbortSignal | undefined
    const hanging = (_input: string, init: RequestInit) => new Promise<Response>((_resolve, reject) => {
      seenSignal = init.signal as AbortSignal
      seenSignal.addEventListener("abort", () => reject(new Error("aborted")))
    })
    const pending = askAnswer("q?", "s", cancel.signal, hanging)
    assert.isFalse(seenSignal!.aborted)
    cancel.abort()
    assert.deepStrictEqual(await pending, { kind: "silent" })
    assert.isTrue(seenSignal!.aborted)
  })

  it("reads the status and says unknown for anything else", async () => {
    assert.strictEqual(await askStatus(new AbortController().signal, reply(200, { state: "configured" })), "configured")
    assert.strictEqual(await askStatus(new AbortController().signal, reply(500, {})), "unknown")
    assert.strictEqual(await askStatus(new AbortController().signal, () => Promise.reject(new Error("x"))), "unknown")
  })

  it("has words for each state and shows nothing where the table says nothing", () => {
    assert.strictEqual(stateWordsOf(written("not_found", { missing: "No dates." })), "No dates.")
    assert.include(stateWordsOf(written("not_found"))!, "do not answer")
    assert.strictEqual(stateWordsOf(written("rejected"))!, "No statement of the answer could be shown.")
    assert.include(stateWordsOf(written("refused", { reason: "daily_cap_reached" }))!, "limit")
    assert.include(stateWordsOf(written("refused", { reason: "update_in_progress" }))!, "being updated")
    assert.isTrue(retryable(written("refused", { reason: "update_in_progress" })))
    assert.isFalse(retryable(written("refused", { reason: "daily_cap_reached" })))
    assert.isTrue(retryable(written("timed_out")))
    assert.isFalse(retryable(written("answered")))
    for (const state of ["no_passages", "search_not_ready", "not_configured"]) assert.isFalse(showsBlock(written(state)))
    assert.isTrue(showsBlock(written("answered")))
  })

  it("says when the index was still being built, in the words of each state, and nowhere else (SPEC-068 Amendment 1, AC-18)", () => {
    const waiting = (state: string, over: Record<string, unknown> = {}) =>
      ({ ...written(state, over), index: { pendingNotes: 2, pendingVectors: 1, complete: false } }) as Written
    const finished = (state: string) => ({ ...written(state), index: { pendingNotes: 0, pendingVectors: 0, complete: true } }) as Written
    for (const state of ["answered", "not_found", "rejected"]) {
      assert.strictEqual(indexWords(waiting(state)), "Indexing wasn't finished (2 notes, 1 passage waiting): this answer may miss something.", state)
      assert.isUndefined(indexWords(finished(state)), state)
      assert.isUndefined(indexWords(written(state)), state)
      assert.isTrue(showsBlock(waiting(state)), state)
    }
    assert.strictEqual(
      indexWords({ ...waiting("answered"), index: { pendingNotes: 1, pendingVectors: 3, complete: false } } as Written),
      "Indexing wasn't finished (1 note, 3 passages waiting): this answer may miss something."
    )
    // No answer was written: the words speak of the search, and the block shows them alone, only while the index is incomplete.
    assert.strictEqual(
      indexWords(waiting("no_passages")), "Indexing wasn't finished (2 notes, 1 passage waiting): the search may have missed what isn't indexed yet."
    )
    assert.isTrue(showsBlock(waiting("no_passages")))
    assert.isFalse(showsBlock(finished("no_passages")))
    assert.isFalse(showsBlock(written("no_passages")))
    for (const state of ["refused", "not_configured", "search_not_ready", "timed_out", "unavailable", "failed"]) {
      assert.isUndefined(indexWords(waiting(state)), state)
    }
    assert.isFalse(showsBlock(waiting("not_configured")))
    assert.isFalse(showsBlock(waiting("search_not_ready")))
  })

  it("decodes a written answer with its index, and one without", () => {
    const full = { ...written("answered", { statements: [statement()], passages: [passage()] }) }
    const withIndex = readWritten({ ...full, index: { notes: 3, units: 9, pendingNotes: 2, pendingVectors: 1, complete: false } })
    assert.isTrue(Option.isSome(withIndex))
    assert.deepStrictEqual(Option.getOrThrow(withIndex).index, { pendingNotes: 2, pendingVectors: 1, complete: false })
    const without = readWritten(full)
    assert.isTrue(Option.isSome(without))
    assert.isUndefined(indexWords(Option.getOrThrow(without)))
  })

  it("shows a written answer whose index it cannot read, with no index line (SPEC-068 Amendment 2, AC-25)", () => {
    const full = { ...written("answered", { statements: [statement()], passages: [passage()] }) }
    const unreadable: Record<string, unknown> = {
      "lacks pendingVectors": { pendingNotes: 2, complete: false },
      "has complete as a string": { pendingNotes: 2, pendingVectors: 1, complete: "false" },
      "is null": null
    }
    for (const [name, index] of Object.entries(unreadable)) {
      const read = readWritten({ ...full, index })
      assert.isTrue(Option.isSome(read), `an index that ${name} still decodes`)
      const answer = Option.getOrThrow(read)
      assert.strictEqual(answer.answer.statements.length, 1, name)
      assert.isUndefined(answer.index, name)
      assert.isUndefined(indexWords(answer), name)
      assert.isTrue(showsBlock(answer), name)
    }
    const absent = readWritten(full)
    assert.isTrue(Option.isSome(absent))
    assert.isUndefined(indexWords(Option.getOrThrow(absent)))
    const readable = Option.getOrThrow(readWritten({ ...full, index: { pendingNotes: 2, pendingVectors: 1, complete: false } }))
    assert.strictEqual(indexWords(readable), "Indexing wasn't finished (2 notes, 1 passage waiting): this answer may miss something.")
  })

  it("says why an answer was rejected, and asks to try again only where a new answer may differ (SPEC-106 AC-3)", () => {
    const wrong = written("rejected", { reason: "wrong_language" })
    const none = written("rejected", { reason: "no_statements" })
    assert.strictEqual(stateWordsOf(wrong), "The answer came back in another language than the question, so it is not shown.")
    assert.strictEqual(stateWordsOf(wrong), wrongLanguageWords)
    assert.strictEqual(stateWordsOf(none), "The model wrote no statement from the passages.")
    assert.strictEqual(stateWordsOf(none), noStatementsWords)
    for (const reason of ["all_statements_removed", undefined, "something_later"]) {
      const other = written("rejected", reason === undefined ? {} : { reason })
      assert.strictEqual(stateWordsOf(other), noStatementShownWords, String(reason))
      assert.isFalse(retryable(other), String(reason))
    }
    assert.isTrue(retryable(wrong))
    assert.isTrue(retryable(none))
    // Neither is kept for Back and Forward; the answer with every statement removed is.
    rememberWritten("lang?", wrong)
    rememberWritten("none?", none)
    rememberWritten("removed?", written("rejected", { reason: "all_statements_removed", removed: 2 }))
    assert.isUndefined(recallWritten("lang?"))
    assert.isUndefined(recallWritten("none?"))
    assert.isDefined(recallWritten("removed?"))
    // No page says the answer "could not be checked against the passages".
    for (const each of [wrong, none, written("rejected")]) assert.notInclude(stateWordsOf(each)!, "could not be checked")
  })

  it("says a held job's refusal in its own words, and keeps the other failures as No answer this time (Amendment 4)", () => {
    assert.strictEqual(jobHeldWords, "The model failed on an answer a moment ago, so this one was not asked. Try again shortly.")
    for (const state of ["unavailable", "failed"]) {
      const held = written(state, { reason: "job_held" })
      assert.strictEqual(stateWordsOf(held), jobHeldWords, state)
      assert.isTrue(retryable(held), state)
      rememberWritten(`held-${state}?`, held)
      assert.isUndefined(recallWritten(`held-${state}?`))
    }
    assert.strictEqual(stateWordsOf(written("failed", { reason: "answer_cut" })), "No answer this time")
    assert.strictEqual(stateWordsOf(written("unavailable")), "No answer this time")
    assert.strictEqual(stateWordsOf(written("timed_out")), "No answer this time")
    assert.isTrue(retryable(written("failed", { reason: "answer_cut" })))
  })

  it("shows the meaning check's removal line only when the check ran (SPEC-106 AC-3)", () => {
    const ran = written("rejected", { reason: "all_statements_removed", removed: 2, removedMeaning: 2, meaningCheck: { state: "done" } })
    const failed = written("rejected", { reason: "all_statements_removed", removed: 2, removedMeaning: 2, meaningCheck: { state: "failed" } })
    assert.isTrue(showsRemovedMeaning(ran))
    assert.isFalse(checkFailed(ran))
    assert.isFalse(showsRemovedMeaning(failed))
    assert.isTrue(checkFailed(failed))
    assert.isFalse(showsRemovedMeaning(written("answered", { removedMeaning: 0, meaningCheck: { state: "done" } })))
  })

  it("shows the line for a dropped `missing` only for a refusal or no verdict, in answered and not_found, never when the check could not run (SPEC-325 AC-12)", () => {
    const dropped = { missingOutcome: "withheld_verdict", meaningCheck: { state: "done" } }
    assert.isTrue(showsMissingRemoved(written("answered", dropped)))
    assert.isTrue(showsMissingRemoved(written("not_found", dropped)))
    assert.strictEqual(missingRemovedWords, "A sentence about what the passages do not say was removed: the check did not confirm it.")
    for (const outcome of ["supported", "none", "form", "not_shown", "unchecked"]) {
      assert.isFalse(showsMissingRemoved(written("answered", { missingOutcome: outcome, meaningCheck: { state: "done" } })), outcome)
    }
    assert.isFalse(showsMissingRemoved(written("answered", { ...dropped, meaningCheck: { state: "failed" } })))
    assert.isFalse(showsMissingRemoved(written("answered", { meaningCheck: { state: "done" } })))
  })

  it("keeps an answer for Back but not a timeout", () => {
    rememberWritten("kept?", written("answered"))
    rememberWritten("slow?", written("timed_out"))
    assert.isDefined(recallWritten("kept?"))
    assert.isUndefined(recallWritten("slow?"))
  })

  it("reads the graph's answer with every new field, the reserved ones null, and ignores a key it does not know (SPEC-105 AC-9)", () => {
    const full = written("answered", {
      statements: [statement({ facts: [1], kinds: ["assignee"], check: "supported" })], removed: 3, removedMeaning: 2,
      meaningCheck: { state: "done", version: "c1", checkable: 1, supported: 1 },
      graph: { state: "used", seeds: { named: 1 }, facts: [{ n: 1, quote: "q" }], later: true },
      passages: [passage(), passage({ n: 2, origin: "graph", objects: [{ objectId: "o", name: "N", type: "person" }] })]
    })
    const read = readWritten({ ...full, later: 1 })
    assert.isTrue(Option.isSome(read))
    const answer = Option.getOrThrow(read).answer
    assert.deepStrictEqual(answer.passages.map((each) => each.origin), ["search", "graph"])
    assert.isNull(answer.passages[0]!.author)
    assert.isNull(answer.statements[0]!.links)
    // A filled reserved field is accepted, so filling it later breaks no page.
    assert.isTrue(Option.isSome(readWritten(written("answered", { statements: [statement({ links: [{ kind: "grounds", to: "s2" }] })], passages: [passage({ author: { kind: "owner", objectId: null, name: null } })] }))))
    // A field it reads, absent, makes the body unreadable.
    for (const gone of ["removedMeaning", "meaningCheck", "graph"]) {
      const { [gone]: _x, ...rest } = full.answer as Record<string, unknown>
      assert.isTrue(Option.isNone(readWritten({ ...full, answer: rest })), gone)
    }
    const { facts: _f, ...bareStatement } = statement()
    assert.isTrue(Option.isNone(readWritten(written("answered", { statements: [bareStatement] }))))
    const { origin: _o, ...bareFrom } = passage()
    assert.isTrue(Option.isNone(readWritten(written("answered", { passages: [bareFrom] }))))
    assert.isTrue(Option.isNone(readWritten(written("answered", { statements: [statement({ check: "unchecked" })] }))))
  })

  it("names the recording's own lines beside a statement that holds them, and says why once under the answer", () => {
    const line = { passage: 1, segment: 1, startMs: 0, endMs: 900, noteRange: { offset: 0, bytes: 9 }, text: "A line." }
    const held = statement({ check: "not_needed", marks: ["speaker_not_marked"], lines: [line], text: "[0:00:00.000] A line." })
    assert.notInclude(marksOf(held as any), ownLinesWords)
    assert.include(ownLinesWords, "in place of a sentence that may name the wrong person")
    assert.include(noLinesWords, "Listen to the place")
    assert.isTrue(showsLines(written("answered", { statements: [held] })))
    assert.isFalse(showsLines(written("answered", { statements: [statement()] })))
    assert.include(linesWords, "the recording's own lines are shown instead")
  })

  it("says \"checked against the transcript\" for a recording's mark, and warns once when any statement has it (SPEC-338)", () => {
    const marked = statement({ check: "supported", marks: ["speaker_not_marked"] })
    assert.deepStrictEqual(marksOf(marked as any), ["checked against the transcript"])
    assert.deepStrictEqual(marksOf(statement({ check: "supported", marks: ["recited"] }) as any), ["checked against the source"])
    assert.isTrue(speakerUnmarked(written("answered", { statements: [statement(), marked] })))
    assert.isFalse(speakerUnmarked(written("answered", { statements: [statement()] })))
  })

  it("marks a statement joined through the graph and one checked against its source, in plain text (SPEC-105 AC-5)", () => {
    assert.deepStrictEqual(marksOf(statement() as any), [])
    assert.deepStrictEqual(marksOf(statement({ facts: [1, 2] }) as any), ["joined through the graph"])
    assert.deepStrictEqual(marksOf(statement({ check: "supported" }) as any), ["checked against the source"])
    assert.deepStrictEqual(marksOf(statement({ facts: [3], check: "supported" }) as any), ["joined through the graph", "checked against the source"])
  })

  it("counts the documents by their content, so copies of one count once", () => {
    const from = (...contents: ReadonlyArray<string>) =>
      written("answered", { passages: contents.map((contentId, i) => passage({ n: i + 1, contentId })) })
    assert.strictEqual(documentsOf(from("sha256:a", "sha256:a", "sha256:b", "sha256:a")), 2)
    assert.strictEqual(sourcesWords(6, 2), "Written by a model from 6 passages of 2 documents; check the sources.")
  })

  it("says how many other files have a result's content", () => {
    assert.strictEqual(sameContentWords(1), "Same content in 1 more file")
    assert.strictEqual(sameContentWords(299), "Same content in 299 more files")
  })

  it("says how many links of the graph the answer used only when the graph gave some, and splits the two removals", () => {
    assert.strictEqual(sourcesWords(3, 3), "Written by a model from 3 passages of 3 documents; check the sources.")
    assert.strictEqual(sourcesWords(1, 1, 1), "Written by a model from 1 passage of 1 document and 1 link of the graph; check the sources.")
    assert.strictEqual(sourcesWords(4, 1, 2), "Written by a model from 4 passages of 1 document and 2 links of the graph; check the sources.")
    const states = ["off", "not_read", "none_found", "absent", "unreadable", "timed_out"]
    for (const state of states) assert.isUndefined(linksOf(written("answered", { graph: { state, facts: [] } })), state)
    assert.strictEqual(linksOf(written("answered", { graph: { state: "used", facts: [{ n: 1 }, { n: 2 }] } })), 2)
    // `removed` counts both checks; the page names the citation check's share and the meaning check's share apart.
    const both = written("answered", { removed: 3, removedMeaning: 2 })
    assert.strictEqual(removedByCitations(both), 1)
    assert.strictEqual(removedByCitations(written("answered", { removed: 2, removedMeaning: 2 })), 0)
    assert.strictEqual(removedWords(removedByCitations(both)), "1 statement removed: not supported by the passages")
    assert.strictEqual(removedMeaningWords(1), "The answer may be incomplete: 1 statement was removed, because the check did not confirm it in the sources. The passages found are below.")
    assert.strictEqual(removedMeaningWords(2), "The answer may be incomplete: 2 statements were removed, because the check did not confirm them in the sources. The passages found are below.")
    assert.notInclude(removedMeaningWords(2), "say otherwise")
  })

  it("says that the answer could not be checked, for each state in which the check could not run", () => {
    for (const state of ["timed_out", "unavailable", "failed", "bad_answer", "daily_cap_reached", "no_time"]) {
      assert.isTrue(checkFailed(written("answered", { meaningCheck: { state } })), state)
    }
    for (const state of ["done", "not_needed", "not_run"]) assert.isFalse(checkFailed(written("answered", { meaningCheck: { state } })), state)
    assert.include(checkFailedWords, "could not be checked")
    assert.include(checkFailedWords, "nothing unchecked is shown")
    assert.strictEqual(rejectedWordsOf("check_unavailable"), checkFailedWords)
    // a rejected answer whose check could not run says so once, as its reason; an answered one says so beside the answer
    assert.isFalse(showsCheckFailed(written("rejected", { reason: "check_unavailable", meaningCheck: { state: "timed_out" } })))
    assert.isTrue(showsCheckFailed(written("answered", { meaningCheck: { state: "timed_out" } })))
  })

  it("collapses the statements past the limit under 'more in the sources' and removes none (SPEC-325)", () => {
    const answer = written("answered", { statements: [statement({ id: "s1" }), statement({ id: "s2", overflow: true }), statement({ id: "s3", overflow: true })] })
    assert.deepStrictEqual(shownStatements(answer).map((s) => s.id), ["s1"])
    assert.deepStrictEqual(overflowStatements(answer).map((s) => s.id), ["s2", "s3"])
    assert.strictEqual(moreWords(2), "more in the sources (2)")
  })

  it("words number_not_in_cited plainly, never as an error, and shows it beside recited too (SPEC-330, point 2)", () => {
    const words = marksOf(statement({ marks: ["number_not_in_cited"] }) as never)
    assert.include(words, numberWords)
    assert.strictEqual(numberWords, "a number or a year here was not matched in the cited passages; check it")
    assert.notMatch(numberWords, /wrong|error|incorrect|false|absent|not written/i)
    assert.include(marksOf(statement({ marks: ["number_not_in_cited", "recited"] }) as never), numberWords)
    assert.notInclude(marksOf(statement({ marks: ["scope_passages_found"] }) as never), numberWords)
    assert.notInclude(marksOf(statement({}) as never), numberWords)
  })

  it("keeps the words of a year inferred where the shared function holds them (SPEC-330, point 1)", () => {
    assert.strictEqual(yearWords({ written: "до 15 февраля", year: 2027, basis: "modified_time_weak" }),
      "до 15 февраля · year 2027 inferred from the file's last-change date, which is a weak guide")
    assert.strictEqual(basisWords("explicit"), "from the text")
  })

  it("marks a statement judged against the passages found, an inferred year and `missing` with its scope", () => {
    const marked = statement({ marks: ["scope_passages_found"], yearQualifier: { written: "15 February", year: 2027, basis: "modified_time_weak" } })
    assert.include(marksOf(marked as never), scopeWords)
    assert.include(marksOf(marked as never), "15 February · year 2027 inferred from the file's last-change date, which is a weak guide")
    const two = statement({ yearQualifiers: [{ written: "15 February", year: 2027, basis: "modified_time_weak" }, { written: "3 March", year: 2027, basis: "document_date" }] })
    assert.lengthOf(marksOf(two as never).filter((m) => m.includes("inferred")), 2)
    assert.strictEqual(missingWords(written("not_found", { missing: "No date is given.", missingScope: true })), `No date is given. (${scopeWords})`)
    assert.strictEqual(missingWords(written("not_found", { missing: "No date is given." })), "No date is given.")
    assert.isUndefined(missingWords(written("not_found", { missing: null })))
  })

  it("asks for the graph only when the address holds graph=1, reads graph=0 as the default, and keeps the two answers apart (SPEC-106 AC-7)", () => {
    assert.isTrue(graphOnIn("?q=who%3F&graph=1"))
    assert.isTrue(graphOnIn("?graph=1"))
    for (const search of ["", "?q=who%3F", "?graph=0", "?graph=", "?graph=11", "?graph=true", "?xgraph=1"]) assert.isFalse(graphOnIn(search), search)
    rememberWritten("who?", written("answered", { removed: 0 }), false)
    assert.isDefined(recallWritten("who?"))
    assert.isUndefined(recallWritten("who?", true))
    rememberWritten("who?", written("not_found", { missing: "Nothing." }), true)
    assert.strictEqual(recallWritten("who?", true)!.answer.state, "not_found")
    assert.strictEqual(recallWritten("who?")!.answer.state, "answered")
    rememberWritten("slow?", written("timed_out"), true)
    assert.isUndefined(recallWritten("slow?", true))
  })

  it("keys a passage by its note and offset", () => {
    assert.strictEqual(passageKey("sha256:a", 12), "sha256:a@12")
  })
})
