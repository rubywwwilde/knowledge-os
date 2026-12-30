// The server's side of the search module (Search.ts) against a fake child that speaks `kos-search/1` (SearchFake.ts):
// the child's start under the supervisor, its environment, the reconciliation and the follower that feed it notes, the
// holders from the Lake, and the failures that must be told and tried again. The pipeline is a fake view; the Lake is
// the server's own copy, changed by the file operations.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { events } from "@knowledge-os/lake/Schema"
import { commit, remote } from "@knowledge-os/lake/testing"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Config, Context, Effect, Exit, FileSystem, type Scope } from "effect"
import { createHash } from "node:crypto"
import { chmodSync, readdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs"
import { execFileSync } from "node:child_process"
import { createServer, type Server } from "node:http"
import { DatabaseSync } from "node:sqlite"
import { dirname, join } from "node:path"
import { vi } from "vitest"
import { NoteUnavailable, PipelineReadError, type Availability } from "./PipelineView.ts"
import { defaultLaunch, pipelineStderr } from "./PipelineProcess.ts"
import { stepEnvironment } from "./PipelineEnvironment.ts"
import { defaultGraphLaunch } from "./GraphRun.ts"
import { searchStateOf } from "./Operations.ts"
import { make, searchChild, searchEnvironment, searchFields, searchLaunch, type SearchDeps } from "./Search.ts"
import { startFakeChild, writeStub } from "./SearchFake.ts"
import type { FragmentMetadata } from "./PipelineResult.ts"
import { eventually, freshHistory, serverCopy } from "./testing.ts"

const sha = (text: string) => createHash("sha256").update(text, "utf8").digest("hex")
const idOf = (letter: string) => `sha256:${letter.repeat(64)}`
const hexOf = (contentId: string) => contentId.slice("sha256:".length)

type Line = Record<string, any>

// What the fake pipeline holds: items by receipt, a note for some, and the feed of what happened.
interface PipelineFake {
  availability: Availability
  starts: number
  workerStartedAt: string | null
  rows: Array<{ itemId: string; contentId: string; epoch: number; note: { sha256: string; bytes: number } | null;
    publicationSeq?: number; fragmentMetadataSha256?: string }>
  events: Array<{ seq: number; item_id: string; change: string; epoch?: number }>
  notes: Map<string, { markdown: string; epoch: number; sha256?: string; publicationSeq?: number; fragmentMetadata?: FragmentMetadata }>
  publisherId?: string
  searchFeedReads?: number
  itemsFail: boolean
  noteFail: NoteUnavailable | undefined
  /** Added to the feed's positions: a smaller number than before is a new store. */
  feedOffset: number
  /** How many of the next requests for the stream's ID fail while the pipeline is ready. */
  publisherFailsLeft?: number
}

const pipeline = (): PipelineFake => ({
  availability: { state: "ready" }, starts: 1, workerStartedAt: "2026-11-30T09:00:00Z",
  rows: [], events: [], notes: new Map(), itemsFail: false, noteFail: undefined, feedOffset: 0
})

let itemCounter = 0
// A content whose note the pipeline wrote: its item, its note, and the event that says so.
const writeNote = (fake: PipelineFake, contentId: string, markdown: string, epoch = 1, announce = true) => {
  let row = fake.rows.find((candidate) => candidate.contentId === contentId)
  if (row === undefined) {
    row = { itemId: `00000000-0000-4000-8000-${String(++itemCounter).padStart(12, "0")}`, contentId, epoch, note: null }
    fake.rows.push(row)
  }
  row.epoch = epoch
  row.note = { sha256: sha(markdown), bytes: Buffer.byteLength(markdown) }
  if (fake.publisherId !== undefined) row.publicationSeq = fake.events.length + 1
  fake.notes.set(contentId, { markdown, epoch, ...(row.publicationSeq === undefined ? {} : { publicationSeq: row.publicationSeq }) })
  if (announce) fake.events.push({ seq: fake.events.length + 1, item_id: row.itemId, change: "note_written", epoch })
}

const fillMetadata = (fake: PipelineFake, contentId: string, json: string) => {
  const row = fake.rows.find((entry) => entry.contentId === contentId)!
  const note = fake.notes.get(contentId)!
  const envelope = { version: 1, sha256: `sha256:${sha(json)}`, json } as const
  row.fragmentMetadataSha256 = envelope.sha256
  note.fragmentMetadata = envelope
  fake.events.push({ seq: fake.events.length + 1, item_id: row.itemId, change: "fragment_metadata_written" })
  return envelope
}

const fakeFeed = (fake: PipelineFake, after: number, limit: number, search: boolean) => {
  const items = fake.events.filter((event) => event.seq + fake.feedOffset > after && (search || event.change !== "fragment_metadata_written"))
    .slice(0, limit).map((event) => ({ ...event, seq: event.seq + fake.feedOffset }))
  return { items, next_event: Math.max(fake.events.length + fake.feedOffset, 0), more_items: false } as any
}

const viewOf = (fake: PipelineFake) => ({
  availability: Effect.sync(() => fake.availability),
  health: Effect.sync(() => ({
    availability: fake.availability, serverStartedAt: "2026-11-30T08:00:00Z", workerStartedAt: fake.workerStartedAt,
    starts: fake.starts, events: []
  })),
  items: (page: { readonly after?: number; readonly limit?: number; readonly includeFragmentMetadata?: boolean }) =>
    fake.itemsFail
      ? Effect.fail(new PipelineReadError({ reason: "pipeline_unavailable", retryable: true }))
      : Effect.sync(() => {
        const after = page.after ?? 0
        const limit = page.limit ?? 200
        const rows = fake.rows.slice(after, after + limit)
        const next = after + rows.length
        return {
          availability: fake.availability, rows, queued: [], unreadable: [], refused: [], refusedMore: false,
          ...(page.includeFragmentMetadata ? { publisherId: fake.publisherId } : {}),
          next, more: next < fake.rows.length, head: fake.events.length + fake.feedOffset,
          counts: { items: fake.rows.length, queued: 0, waiting: 0, running: 0, idle: 0, failed: 0, final: 0, refused: 0 }
        } as any
      }),
  changes: (after: number, limit = 200) => Effect.sync(() => fakeFeed(fake, after, limit, false)),
  searchChanges: (after: number, limit = 200) => Effect.sync(() => {
    fake.searchFeedReads = (fake.searchFeedReads ?? 0) + 1
    return fakeFeed(fake, after, limit, true)
  }),
  // As the pipeline view answers: only a ready pipeline names its stream.
  searchPublisher: Effect.suspend(() => {
    if (fake.availability.state !== "ready") return Effect.fail(new PipelineReadError({ reason: "pipeline_unavailable", retryable: true }))
    if ((fake.publisherFailsLeft ?? 0) > 0) {
      fake.publisherFailsLeft = (fake.publisherFailsLeft ?? 0) - 1
      return Effect.fail(new PipelineReadError({ reason: "pipeline_unavailable", retryable: true }))
    }
    return Effect.succeed(fake.publisherId ?? null)
  }),
  note: (contentId: string, includeFragmentMetadata = false) =>
    fake.noteFail !== undefined
      ? Effect.fail(fake.noteFail)
      : Effect.sync(() => {
        const note = fake.notes.get(contentId)
        return note === undefined
          ? { found: false } as const
          : {
            found: true, epoch: note.epoch, final: true, sha256: note.sha256 ?? sha(note.markdown), markdown: note.markdown,
            describe: { state: "skipped" },
            ...(includeFragmentMetadata ? { publisherId: fake.publisherId, publicationSeq: note.publicationSeq,
              fragmentMetadata: note.fragmentMetadata } : {})
          } as any
      })
})

const harness = Effect.fnUntraced(function*(over: {
  readonly versionFiles?: SearchDeps["versionFiles"]
  readonly fake?: PipelineFake
  readonly disabled?: boolean
  readonly env?: NodeJS.ProcessEnv
  readonly retryMs?: number
  readonly holdersMs?: number
  readonly maxNoteRequestBytes?: number
  readonly refuseFullMetadata?: boolean
  readonly workspace?: string
  readonly pipelineWaitMs?: number
  /** SPEC-324, C3a, test 25: the real `kos-search` (`prepare`, `serve`) on a temporary index, its embedder a loopback double at this URL. */
  readonly real?: { readonly embedUrl: string; readonly capabilitiesFail?: boolean }
  /** The folder of an earlier run: the same data directory and index, started again. */
  readonly root?: string
} = {}) {
  const fs = yield* FileSystem.FileSystem
  const hostPath = yield* Config.String("PATH")
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const store = Context.get(copy.context, LakeStore)
  const child = yield* Effect.acquireRelease(Effect.promise(() => startFakeChild(over.maxNoteRequestBytes)), (fake) => Effect.promise(() => fake.close()))
  child.refuseFullMetadata = over.refuseFullMetadata ?? false
  const root = over.root ?? (yield* fs.makeTempDirectoryScoped())
  const data = join(root, "data")
  const blobs = join(root, "blobs")
  yield* fs.makeDirectory(data, { recursive: true })
  yield* fs.makeDirectory(blobs, { recursive: true })
  const stub = writeStub(join(root, "stub"))
  if (over.real !== undefined) writeModels(realpathSync(data), over.real.embedUrl)
  const prepared = join(root, "prepared.jsonl")
  const pipe = over.fake ?? pipeline()

  const lines: Array<Line> = []
  yield* Effect.acquireRelease(
    Effect.sync(() =>
      vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const text of String(chunk).split("\n")) {
          if (!text.startsWith("{")) continue
          try {
            const record = JSON.parse(text)
            if (record.function === "Search" || record.child === "search" || /INDEX|RELAY|DROPP/.test(record.block ?? "")) lines.push(record)
          } catch {
            // Not one of ours.
          }
        }
        return true
      })
    ),
    (spy) => Effect.sync(() => spy.mockRestore())
  )

  const search = yield* make({
    view: viewOf(pipe) as any,
    store,
    dataDir: data,
    blobDir: blobs,
    disabled: over.disabled === true,
    launch: over.real !== undefined ? {
      cwd: root,
      sync: ["node", "-e", "0"],
      capabilities: over.real.capabilitiesFail === true ? ["node", "-e", "process.exit(1)"] : [realSearch, "capabilities"],
      migrate: (index: string) => [realSearch, "prepare", "--index", index],
      serve: (index: string) => [realSearch, "serve", "--index", index, "--port", "0"],
      syncLimitMs: 20_000, migrateLimitMs: 60_000, startupMs: 60_000
    } : {
      cwd: root,
      sync: ["node", "-e", "0"],
      ...(over.maxNoteRequestBytes === undefined ? {} : { capabilities: ["node", "-e", `console.log(${JSON.stringify(JSON.stringify({
        ordered_publication: true, fragment_metadata_versions: [1], max_note_request_bytes: over.maxNoteRequestBytes
      }))})`] as const }),
      migrate: () => ["node", "-e", "require('node:fs').appendFileSync(process.argv[1], JSON.stringify(process.argv.slice(2)) + '\\n')", "--", prepared],
      serve: () => ["node", stub, child.origin],
      syncLimitMs: 20_000, migrateLimitMs: 20_000, startupMs: 20_000
    },
    backoff: { firstMs: 20, maxMs: 100, stableMs: 600_000 },
    env: { PATH: hostPath, HOME: "/home/test", ...over.env },
    followMs: 40, holdersMs: over.holdersMs ?? 150, tickMs: 15, retryMs: over.retryMs ?? 60,
    ...(over.versionFiles === undefined ? {} : { versionFiles: over.versionFiles }),
    ...(over.workspace === undefined ? {} : { workspace: over.workspace }),
    ...(over.pipelineWaitMs === undefined ? {} : { pipelineWaitMs: over.pipelineWaitMs })
  })

  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string, path?: string) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path: path ?? `file-${++made}.md` },
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  const blocks = (block: string) => lines.filter((line) => line.block === block)
  const wait = (check: () => boolean) => eventually(Effect.sync(check))
  const ready = wait(() => child.hellos.length >= 1).pipe(
    Effect.andThen(eventually(search.state.pipe(Effect.map((state) => state.state === "ready"))))
  )
  const complete = eventually(search.progress.pipe(Effect.map((progress) => progress.complete)))
  return { search, child, pipe, copy, file, lines, blocks, wait, ready, complete, root, data, prepared: fs.readFileString(prepared) }
})

// ---- the real search module (SPEC-324, C3a) -----------------------------------------------------------------------

const realSearch = join(import.meta.dirname, "..", "..", "search", ".venv", "bin", "kos-search")

// An invented models file for the embedder double on loopback, declared as a forwarding proxy of an invented provider.
const writeModels = (directory: string, embedUrl: string) => {
  const key = join(directory, "keys.env")
  writeFileSync(key, 'EMBED_KEY="invented-key-0001"\n')
  chmodSync(key, 0o600)
  const models = join(directory, "models.toml")
  writeFileSync(models, [
    "version = 1", "[instance]", 'layer = "synthetic"',
    "[providers.upstream]", 'protocol = ["embeddings"]', 'locality = "cloud"', 'base_url = "https://upstream.invalid/api/v1"',
    "[providers.stub]", 'protocol = ["embeddings"]', 'locality = "cloud"', `base_url = ${JSON.stringify(embedUrl)}`, 'forwards_to = "upstream"',
    `key = { file = ${JSON.stringify(key)}, var = "EMBED_KEY" }`,
    "[jobs.embed]", 'use = ["stub:invented/embedder"]',
    "[[egress]]", 'to = "upstream"', 'layers = ["synthetic"]', 'material = ["text", "transcripts", "queries"]', 'sources = "all"', ""
  ].join("\n"))
  chmodSync(models, 0o600)
}

/** A loopback embedder: OpenAI's `/embeddings` shape, an invented vector from each text, every text asked for kept. */
const startEmbedder = () => Effect.acquireRelease(
  Effect.promise(() => new Promise<{ server: Server; url: string; asked: Array<string> }>((resolve) => {
    const asked: Array<string> = []
    const server = createServer((request, response) => {
      const chunks: Array<Buffer> = []
      request.on("data", (chunk: Buffer) => chunks.push(chunk))
      request.on("end", () => {
        const input = (JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}").input ?? []) as Array<string>
        for (const text of input) if (text !== "probe") asked.push(text)
        const data = input.map((text, index) => {
          const digest = createHash("sha256").update(text).digest()
          return { index, embedding: Array.from({ length: 8 }, (_, k) => digest[k]! / 255 + 0.01) }
        })
        response.setHeader("Content-Type", "application/json")
        response.end(JSON.stringify({ data, provider: "Invented", usage: { prompt_tokens: 5 * input.length, cost: 1e-7 } }))
      })
    })
    server.listen(0, "127.0.0.1", () => resolve({ server, url: `http://127.0.0.1:${(server.address() as { port: number }).port}`, asked }))
  })),
  (embedder) => Effect.promise(() => new Promise<void>((done) => { embedder.server.close(() => done()) }))
)

/** What the index holds, read from its file: the notes by content with their note, run and sequence number, and the number of vectors. */
const readIndex = (data: string) => {
  const file = readdirSync(data, { recursive: true, withFileTypes: true })
    .find((entry) => entry.isFile() && entry.name === "index.sqlite3")
  if (file === undefined) return undefined
  const db = new DatabaseSync(join(file.parentPath, file.name), { readOnly: true })
  try {
    const notes = db.prepare("SELECT content_id, note_content_id, publication_seq FROM notes ORDER BY content_id").all() as Array<
      { content_id: string; note_content_id: string; publication_seq: number | null }>
    const publisher = (db.prepare("SELECT value FROM meta WHERE key = 'publisher_id'").get() as { value: string | null } | undefined)?.value
    const vectors = (db.prepare("SELECT count(*) AS n FROM vectors").get() as { n: number }).n
    const docs = (db.prepare("SELECT count(*) AS n FROM docs").get() as { n: number }).n
    const trashed = (db.prepare("SELECT content_id FROM in_trash ORDER BY content_id").all() as Array<{ content_id: string }>).map((row) => row.content_id)
    return { notes, publisher, vectors, docs, trashed }
  } catch {
    return undefined
  } finally {
    db.close()
  }
}

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const publishers = ["00000000-0000-4000-8000-000000000011", "00000000-0000-4000-8000-000000000022"] as const

describe("versioned publication and fragment metadata", () => {
  it.live("pins the publisher, forwards a same-version metadata fill, and prepares again on stream change", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      fake.publisherId = publishers[0]
      const contentId = idOf("a")
      writeNote(fake, contentId, "# Inspection\n\nThe bracket holds.\n")
      const h = yield* harness({ fake, maxNoteRequestBytes: 8_000 })
      yield* h.complete
      const put = () => h.child.requests.filter((call) => call.method === "PUT" && call.path.startsWith("/v1/notes/"))
      assert.deepStrictEqual(JSON.parse((yield* h.prepared).trim()), ["--publisher-id", publishers[0]])
      assert.deepStrictEqual(put()[0]?.body.publication, { publisher_id: publishers[0], seq: 1 })
      assert.notProperty(put()[0]?.body, "fragment_metadata")

      const supplied = fillMetadata(fake, contentId, '{"fragments":[]}')
      yield* h.wait(() => h.child.notes.get(contentId)?.metadataSha256 === supplied.sha256)
      assert.deepStrictEqual(put().at(-1)?.body.fragment_metadata, supplied)
      assert.deepStrictEqual(put().at(-1)?.body.publication, { publisher_id: publishers[0], seq: 1 })
      assert.isAbove(fake.searchFeedReads ?? 0, 0)

      fake.rows[0]!.publicationSeq = 3
      fake.notes.get(contentId)!.publicationSeq = 3
      fake.starts += 1
      yield* h.wait(() => h.child.notes.get(contentId)?.publication?.seq === 3)
      assert.deepStrictEqual(put().at(-1)?.body.fragment_metadata, supplied)

      fake.publisherId = publishers[1]
      writeNote(fake, contentId, "# Updated inspection\n\nThe bracket holds.\n", 1)
      yield* h.wait(() => h.child.notes.get(contentId)?.publication?.publisher_id === publishers[1])
      assert.deepStrictEqual((yield* h.prepared).trim().split("\n").map((line) => JSON.parse(line)),
        publishers.map((publisherId) => ["--publisher-id", publisherId]))
      assert.lengthOf(h.child.hellos, 2)
      assert.notEqual(put()[0]?.authorization, put().at(-1)?.authorization)
    })), 60_000)

  it.live("starts the child once when it is quicker than the pipeline: the index waits for the pipeline's stream", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      fake.publisherId = publishers[0]
      fake.availability = { state: "starting" }
      const h = yield* harness({ fake, maxNoteRequestBytes: 8_000 })
      // The child is synced and its capabilities read, then it waits: nothing is prepared while the pipeline starts.
      yield* Effect.sleep("600 millis")
      assert.lengthOf(h.child.hellos, 0)
      assert.isTrue(Exit.isFailure(yield* Effect.exit(h.prepared)))
      fake.availability = { state: "ready" }
      yield* h.ready
      yield* h.complete
      // A while of the step loop's publisher checks later, still the first child, prepared for the pipeline's stream.
      yield* Effect.sleep("400 millis")
      assert.deepStrictEqual((yield* h.prepared).trim().split("\n").map((line) => JSON.parse(line)), [["--publisher-id", publishers[0]]])
      assert.lengthOf(h.child.hellos, 1)
      assert.deepInclude(h.blocks("PREPARE_WAITED_FOR_PIPELINE")[0]!, { pipeline: "ready" })
      assert.lengthOf(h.lines.filter((line) => line.block === "TERMINATE"), 0)
    })), 60_000)

  it.live("uses compact refusal on HTTP 413 and skips that same refused offer after reconciliation", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      fake.publisherId = publishers[0]
      const contentId = idOf("b")
      writeNote(fake, contentId, "# A note\n\nA fictional passage.\n")
      const offered = fillMetadata(fake, contentId, '{"fragments":[]}')
      const h = yield* harness({ fake, maxNoteRequestBytes: 8_000, refuseFullMetadata: true })
      yield* h.complete
      const put = () => h.child.requests.filter((call) => call.method === "PUT" && call.path.startsWith("/v1/notes/"))
      assert.lengthOf(put(), 2)
      assert.deepStrictEqual(put()[0]?.body.fragment_metadata, offered)
      assert.deepStrictEqual(put()[1]?.body.fragment_metadata, { version: 1, sha256: offered.sha256, omitted: "too_large" })
      assert.isUndefined(h.child.notes.get(contentId)?.metadataSha256)
      const reconciliations = h.blocks("RECONCILE_FINISHED").length
      fake.starts += 1
      yield* h.wait(() => h.blocks("RECONCILE_FINISHED").length > reconciliations)
      assert.lengthOf(put(), 2)
    })), 60_000)

  it.live("sends the bare ordered note when even compact metadata exceeds the advertised limit", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      fake.publisherId = publishers[0]
      const contentId = idOf("c")
      writeNote(fake, contentId, "# Inspection\n\nThe bracket holds.\n")
      fillMetadata(fake, contentId, JSON.stringify({ title: "fixture ".repeat(100) }))
      const h = yield* harness({ fake, maxNoteRequestBytes: 320 })
      yield* h.complete
      const put = () => h.child.requests.filter((call) => call.method === "PUT" && call.path.startsWith("/v1/notes/"))
      assert.lengthOf(put(), 1)
      assert.property(put()[0]?.body, "publication")
      assert.notProperty(put()[0]?.body, "fragment_metadata")
      assert.isDefined(h.child.notes.get(contentId))
      const reconciliations = h.blocks("RECONCILE_FINISHED").length
      fake.starts += 1
      yield* h.wait(() => h.blocks("RECONCILE_FINISHED").length > reconciliations)
      assert.lengthOf(put(), 1)
    })), 60_000)

  it.live("keeps the original prepare and note request if either peer is legacy", () =>
    live(Effect.gen(function*() {
      for (const capableChild of [false, true]) {
        yield* Effect.scoped(Effect.gen(function*() {
          const fake = pipeline()
          if (!capableChild) fake.publisherId = publishers[0]
          const contentId = idOf("d")
          writeNote(fake, contentId, "# Inspection\n\nThe bracket holds.\n")
          if (!capableChild) fillMetadata(fake, contentId, '{"fragments":[]}')
          const h = yield* harness({ fake, ...(capableChild ? { maxNoteRequestBytes: 8_000 } : {}) })
          yield* h.complete
          assert.deepStrictEqual(JSON.parse((yield* h.prepared).trim()), [])
          const put = h.child.requests.find((call) => call.method === "PUT" && call.path.startsWith("/v1/notes/"))
          assert.deepStrictEqual(Object.keys(put?.body).sort(), ["epoch", "markdown", "note_content_id"])
          assert.isUndefined(fake.searchFeedReads)
        }))
      }
    })), 60_000)
})

describe("the child under the supervisor", () => {
  it.live("names the workspace it serves in its own lines and in the child's relayed ones (SPEC-102, AC-12)", () =>
    live(Effect.gen(function*() {
      const h = yield* harness({ workspace: "a" })
      yield* h.ready
      assert.isAbove(h.lines.filter((line) => line.function === "Search").length, 0)
      assert.isAbove(h.lines.filter((line) => line.child === "search").length, 0)
      assert.isTrue(h.lines.every((line) => line.workspace === "a"), JSON.stringify(h.lines.find((line) => line.workspace !== "a")))
    })), 60_000)

  it.live("passes the models file's path and the weights overrides only when set, names each retired variable and never passes it", () =>
    live(Effect.gen(function*() {
      const h = yield* harness({
        env: {
          SEARCH_EMBED_JOB: "{}", SEARCH_RERANK_JOB: "<job>", SEARCH_KEY_FILE: "<key file>", SEARCH_KEY_NAME: "<KEY_NAME>",
          SEARCH_EMBEDDING_MODEL: "", SEARCH_RERANKER_MODEL: "/old/reranker", SEARCH_DISABLED: "false",
          SEARCH_TEST_KEY: "sk-not-for-the-child", OPENAI_API_KEY: "sk-not-for-the-child", OPENROUTER_API_KEY: "sk-not-for-the-child"
        }
      })
      yield* h.ready
      const hello = h.child.hellos[0]!
      assert.deepStrictEqual(hello.environment.filter((name) => name.startsWith("SEARCH_") || name.startsWith("KOS_")), [
        "KOS_GRAPH_DATA_DIR", "KOS_MODELS_CONFIG", "KOS_SEARCH_EXIT_WITH_HOST", "KOS_SEARCH_TOKEN", "SEARCH_RERANKER_MODEL"
      ])
      assert.strictEqual(hello.values.SEARCH_RERANKER_MODEL, "/old/reranker")
      assert.match(hello.values.KOS_MODELS_CONFIG!, /\/models\.toml$/)
      assert.notInclude(JSON.stringify(hello.values), "sk-not-for-the-child")
      for (const name of ["SEARCH_EMBED_JOB", "SEARCH_RERANK_JOB", "SEARCH_KEY_FILE", "SEARCH_KEY_NAME"]) {
        assert.notProperty(hello.values, name)
      }
      // The log says which override variables were given, never their values, before the child says anything of itself.
      const jobs = h.blocks("SEARCH_JOBS")
      assert.isAbove(jobs.length, 0)
      assert.isBelow(h.lines.findIndex((line) => line.block === "SEARCH_JOBS"), h.lines.findIndex((line) => line.block === "SPAWN"))
      assert.deepInclude(jobs[0]!, { embedding_model: "unset", reranker_model: "set" })
      for (const gone of ["embed_job", "rerank_job", "key_file", "key_name", "models_config"]) assert.notProperty(jobs[0]!, gone)
      // Each retired variable that is set is named once at the spawn, at importance 9, with no value; an empty one is not.
      const retired = h.blocks("SEARCH_VARIABLE_RETIRED")
      assert.deepStrictEqual(retired.map((line) => line.variable).sort(), ["SEARCH_EMBED_JOB", "SEARCH_KEY_FILE", "SEARCH_KEY_NAME", "SEARCH_RERANK_JOB"])
      assert.isTrue(retired.every((line) => line.importance === 9 && line.function === "Search"))
      assert.isBelow(h.lines.findIndex((line) => line.block === "SEARCH_VARIABLE_RETIRED"), h.lines.findIndex((line) => line.block === "SPAWN"))
      const log = JSON.stringify(h.lines)
      for (const value of ["<job>", "<key file>", "<KEY_NAME>", "/old/reranker", hello.values.KOS_MODELS_CONFIG!]) assert.notInclude(log, value)
    })), 60_000)

  it("never lets uv read an env file into the search child: both `uv run` commands carry --no-env-file", () => {
    assert.deepStrictEqual(searchLaunch.migrate("/i"), ["uv", "run", "--locked", "--no-sync", "--no-env-file", "kos-search", "prepare", "--index", "/i"])
    assert.deepStrictEqual(
      searchLaunch.serve("/i"), ["uv", "run", "--locked", "--no-sync", "--no-env-file", "kos-search", "serve", "--index", "/i", "--port", "0"]
    )
  })

  it("lets no `uv run` of the server read an env file: every one, the pipeline's, search's and the graph's, carries --no-env-file", () => {
    // Every argv anywhere in the launches, nested fields and functions included (called with a placeholder).
    const argvs = (value: unknown): Array<ReadonlyArray<string>> =>
      typeof value === "function" ? argvs((value as (x: string) => unknown)("/placeholder"))
        : Array.isArray(value) ? (value.every((part) => typeof part === "string") ? [value as Array<string>] : value.flatMap(argvs))
        : value !== null && typeof value === "object" ? Object.values(value).flatMap(argvs)
        : []
    // The graph's launch takes an object, so it is called by hand, with and without the Harness route's spend cap.
    const graph = { data: "/d", mcp: "/m", operationId: "o" }
    const graphArgvs = [defaultGraphLaunch.command(graph), defaultGraphLaunch.command({ ...graph, spendCap: "1" })]
    // Every command whose program is uv or uvx (`uv tool run`, which reads an env file too), by any path: a new one
    // changes this count of 2 syncs and 8 runs, so it is looked at here.
    const uvs = [...[defaultLaunch, searchLaunch].flatMap(argvs), ...graphArgvs]
      .filter((argv) => ["uv", "uvx"].includes(argv[0]!.split("/").pop()!))
    assert.strictEqual(uvs.length, 10)
    // The first word after `from` that is neither an option nor the separate value of one of the options listed here
    // (`--python 3.14`, `--directory X`); `--` ends the options. An option missing from the list makes this test fail,
    // never pass.
    const takesValue = new Set(["--directory", "--project", "--cache-dir", "--config-file", "--python", "-p", "--package", "--with", "--env-file", "--index-url", "--extra-index-url", "--index"])
    const firstWord = (argv: ReadonlyArray<string>, from: number) => {
      for (let index = from; index < argv.length; index++) {
        const part = argv[index]!
        if (part === "--") return index + 1
        if (!part.startsWith("-")) return index
        if (takesValue.has(part)) index++
      }
      return argv.length
    }
    // Where the command a uv argv runs starts, or -1 for a command that runs nothing (a sync): `uv run X`, `uvx X` and
    // `uv tool run X` all run X, and all read an env file.
    const commandStart = (argv: ReadonlyArray<string>) => {
      if (argv[0]!.split("/").pop() === "uvx") return firstWord(argv, 1)
      const first = firstWord(argv, 1)
      if (argv[first] === "run") return firstWord(argv, first + 1)
      if (argv[first] === "tool" && argv[firstWord(argv, first + 1)] === "run") return firstWord(argv, firstWord(argv, first + 1) + 1)
      return -1
    }
    const runs = uvs.filter((argv) => commandStart(argv) >= 0)
    assert.strictEqual(runs.length, 8)
    for (const argv of runs) {
      const command = commandStart(argv)
      // The flag is uv's only before the command it runs; after it, uv hands it to the child.
      assert.isTrue(argv.indexOf("--no-env-file") > 0 && argv.indexOf("--no-env-file") < command, argv.join(" "))
      assert.isFalse(argv.slice(0, command).some((part) => part === "--env-file" || part.startsWith("--env-file=")), argv.join(" "))
    }
  })

  // DiskImages.ts makes disk images for the tests of this folder, FolderWatchAccess.ts runs find, Shutdown.ts runs sh.
  it("lets only the known files of the server start a child process, and uv only PipelineProcess.ts, GraphRun.ts and GraphInbox.ts", () => {
    const directory = new URL(".", import.meta.url)
    const importers = readdirSync(directory)
      .filter((name) => name.endsWith(".ts") && !name.endsWith(".test.ts"))
      .filter((name) => /from\s+["'](?:node:)?child_process["']|require\(["'](?:node:)?child_process["']\)|import\(["'](?:node:)?child_process["']\)/
        .test(readFileSync(new URL(name, directory), "utf8")))
    const withUv = ["GraphInbox.ts", "GraphRun.ts", "PipelineProcess.ts"]
    assert.deepStrictEqual(importers.sort(), ["DiskImages.ts", "FolderWatchAccess.ts", "Shutdown.ts", "UpdaterProgram.ts", ...withUv].sort())
    for (const name of importers.filter((name) => !withUv.includes(name))) {
      assert.notMatch(readFileSync(new URL(name, directory), "utf8"), /\buvx?\b/, name)
    }
  })

  it("gives search's sync the same uv settings as the pipeline's, and its prepare and serve none (DEC-082)", () => {
    const host = {
      PATH: "/bin", HOME: "/h", UV_CACHE_DIR: "/c", UV_INDEX_URL: "https://user:invented-secret@index.example/simple", UV_PYTHON: "3.14",
      UV_ENV_FILE: "/elsewhere/.env", UV_PROJECT_ENVIRONMENT: "/elsewhere/venv", UV_PUBLISH_USERNAME: "x", UV_INDEX_PASSWORD: "x",
      UV_AUTH_TOKEN: "x"
    }
    const extras = { doorToken: "tok", configPath: "/data/models.toml" }
    const uv = (names: ReadonlyArray<string>) => names.filter((name) => name.startsWith("UV_"))
    assert.deepStrictEqual(uv(searchChild.environment("sync", host, extras).names), ["UV_CACHE_DIR", "UV_INDEX_URL", "UV_PYTHON"])
    assert.deepStrictEqual(uv(searchChild.environment("sync", host, extras).names), uv(stepEnvironment("sync", host).names))
    assert.deepStrictEqual(uv(searchChild.environment("migrate", host, extras).names), [])
    assert.deepStrictEqual(uv(searchChild.environment("serve", host, extras).names), [])
  })

  it("gives the child each override variable only when it is set and not empty", () => {
    const given = searchEnvironment({
      PATH: "/bin", SEARCH_EMBED_JOB: "{}", SEARCH_RERANK_JOB: "{}", SEARCH_KEY_FILE: "/k", SEARCH_KEY_NAME: "N",
      SEARCH_EMBEDDING_MODEL: "", SEARCH_RERANKER_MODEL: "x"
    })
    assert.deepStrictEqual(Object.keys(given).filter((name) => name.startsWith("SEARCH_")).sort(), ["SEARCH_RERANKER_MODEL"])
    assert.strictEqual(given.SEARCH_RERANKER_MODEL, "x")
  })

  it("gives each start step only what it needs, and the models file's path to `serve` alone", () => {
    const host = {
      PATH: "/bin", HOME: "/h", LANG: "C", TMPDIR: "/t", USER: "u", HTTPS_PROXY: "http://p", SSL_CERT_FILE: "/c", UV_CACHE_DIR: "/uv",
      UV_PUBLISH_TOKEN: "t", OPENAI_API_KEY: "sk", SEARCH_EMBED_JOB: "{}", SEARCH_KEY_FILE: "/secret/keys.env", SEARCH_KEY_NAME: "N",
      SEARCH_EMBEDDING_MODEL: "/w", MEMORY_OS_TEXT_MODEL: "m", KOS_MODELS_CONFIG: "/host/own.toml", UNRELATED: "x"
    }
    const extras = { doorToken: "tok", configPath: "/data/models.toml" }
    const names = (step: "sync" | "migrate" | "serve") => searchChild.environment(step, host, extras).names
    // `sync`: what the pipeline's install gets (main's `stepEnvironment`), no `SEARCH_*`, no key, no token.
    assert.deepStrictEqual(names("sync"), [
      "HOME", "HTTPS_PROXY", "LANG", "PATH", "PYTHONDONTWRITEBYTECODE", "SSL_CERT_FILE", "TMPDIR", "USER", "UV_CACHE_DIR"
    ])
    // `prepare`: the base and the offline flags.
    assert.deepStrictEqual(names("migrate"), [
      "HF_HUB_DISABLE_TELEMETRY", "HF_HUB_OFFLINE", "HOME", "LANG", "PATH", "PYTHONDONTWRITEBYTECODE", "TMPDIR", "TRANSFORMERS_OFFLINE", "USER"
    ])
    // `serve`: the models file's path, the graph's folder (SPEC-105), the weights override, the token; none of the four retired variables.
    assert.deepStrictEqual(names("serve"), [
      "HF_HUB_DISABLE_TELEMETRY", "HF_HUB_OFFLINE", "HOME", "KOS_GRAPH_DATA_DIR", "KOS_MODELS_CONFIG", "KOS_SEARCH_TOKEN", "PATH",
      "PYTHONDONTWRITEBYTECODE",
      "SEARCH_EMBEDDING_MODEL", "TRANSFORMERS_OFFLINE"
    ])
    for (const step of ["sync", "migrate"] as const) {
      const given = searchChild.environment(step, host, extras)
      assert.isFalse(Object.values(given.env).some((value) => value === "/secret/keys.env" || value === "tok" || value === "/data/models.toml"), step)
      assert.isFalse(Object.keys(given.env).some((name) => name.startsWith("SEARCH_") || name.startsWith("KOS_")), step)
    }
    // The path is the instance's, passed always: the host's own variable of that name is not the child's source.
    assert.strictEqual(searchChild.environment("serve", host, extras).env.KOS_MODELS_CONFIG, "/data/models.toml")
    assert.isFalse(Object.values(searchChild.environment("serve", host, extras).env).includes("/secret/keys.env"))
  })

  it("gives `serve` the graph's folder where the graph run resolves it, and nothing when the folder is not absolute (SPEC-105 AC-1, AC-14)", () => {
    const extras = { doorToken: "tok", configPath: "/data/models.toml" }
    const serve = (source: NodeJS.ProcessEnv, given: typeof extras | { doorToken: string } = extras) =>
      searchChild.environment("serve", { PATH: "/bin", ...source }, given)
    // Unset or empty: `<DATA_DIR>/graph`, the folder the graph run uses (`configPath` is `<realpath DATA_DIR>/models.toml`).
    assert.strictEqual(serve({}).env.KOS_GRAPH_DATA_DIR, "/data/graph")
    assert.strictEqual(serve({ GRAPH_DATA_DIR: "" }).env.KOS_GRAPH_DATA_DIR, "/data/graph")
    // Set and absolute: passed as it is.
    assert.strictEqual(serve({ GRAPH_DATA_DIR: "/elsewhere/graph-store" }).env.KOS_GRAPH_DATA_DIR, "/elsewhere/graph-store")
    // Set and relative: the graph run refuses it, so the child is told nothing and its graph is `not_configured`.
    for (const relative of ["graph-store", "./graph", "../graph"]) {
      const given = serve({ GRAPH_DATA_DIR: relative })
      assert.notProperty(given.env, "KOS_GRAPH_DATA_DIR")
      assert.notInclude(given.names, "KOS_GRAPH_DATA_DIR")
      assert.notInclude(JSON.stringify(given.env), relative)
    }
    // No models file path, no data directory to derive from: nothing; and never to the steps before `serve`.
    assert.notProperty(serve({}, { doorToken: "tok" }).env, "KOS_GRAPH_DATA_DIR")
    for (const step of ["sync", "migrate"] as const) {
      assert.notProperty(searchChild.environment(step, { PATH: "/bin", GRAPH_DATA_DIR: "/elsewhere" }, extras).env, "KOS_GRAPH_DATA_DIR")
    }
    // The server's variable of that name is not passed under its own name.
    assert.notProperty(serve({ GRAPH_DATA_DIR: "/elsewhere" }).env, "GRAPH_DATA_DIR")
  })

  it.live("hands the child <data>/graph at the spawn when GRAPH_DATA_DIR is unset (SPEC-105 AC-1)", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      yield* h.ready
      const hello = h.child.hellos[0]!
      assert.strictEqual(hello.values.KOS_GRAPH_DATA_DIR, join(dirname(hello.values.KOS_MODELS_CONFIG!), "graph"))
      assert.match(hello.values.KOS_GRAPH_DATA_DIR!, /\/data\/graph$/)
      assert.notInclude(JSON.stringify(h.lines), hello.values.KOS_GRAPH_DATA_DIR!)
    })), 60_000)

  it.live("hands the child an absolute GRAPH_DATA_DIR as it is, and nothing for a relative one (SPEC-105 AC-1)", () =>
    live(Effect.gen(function*() {
      const set = yield* harness({ env: { GRAPH_DATA_DIR: "/an/absolute/graph/folder" } })
      yield* set.ready
      assert.strictEqual(set.child.hellos[0]!.values.KOS_GRAPH_DATA_DIR, "/an/absolute/graph/folder")
      assert.notInclude(JSON.stringify(set.lines), "/an/absolute/graph/folder")
    })).pipe(
      Effect.andThen(live(Effect.gen(function*() {
        const relative = yield* harness({ env: { GRAPH_DATA_DIR: "graph-store" } })
        yield* relative.ready
        const hello = relative.child.hellos[0]!
        assert.notProperty(hello.values, "KOS_GRAPH_DATA_DIR")
        assert.notProperty(hello.values, "GRAPH_DATA_DIR")
        assert.notInclude(JSON.stringify(relative.lines), "graph-store")
      })))
    ), 120_000)

  it.live("starts with its own environment and nothing of the server's keys, and is ready when its status reads", () =>
    live(Effect.gen(function*() {
      const h = yield* harness({
        env: { OPENAI_API_KEY: "sk-not-for-the-child", MEMORY_OS_TEXT_MODEL: "a-model", SEARCH_EMBEDDING_MODEL: "/weights/bge", UNRELATED: "x" }
      })
      assert.deepStrictEqual(yield* h.search.state, { state: "starting" })
      yield* h.ready
      const hello = h.child.hellos[0]!
      // (macOS adds `__CF_USER_TEXT_ENCODING` to every process it starts.)
      assert.deepStrictEqual(hello.environment.filter((name) => !name.startsWith("__CF")), [
        "HF_HUB_DISABLE_TELEMETRY", "HF_HUB_OFFLINE", "HOME", "KOS_GRAPH_DATA_DIR", "KOS_MODELS_CONFIG", "KOS_SEARCH_EXIT_WITH_HOST",
        "KOS_SEARCH_TOKEN", "PATH", "PYTHONDONTWRITEBYTECODE", "SEARCH_EMBEDDING_MODEL", "TRANSFORMERS_OFFLINE"
      ])
      assert.strictEqual(hello.values.HF_HUB_OFFLINE, "1")
      assert.strictEqual(hello.values.TRANSFORMERS_OFFLINE, "1")
      assert.strictEqual(hello.values.HF_HUB_DISABLE_TELEMETRY, "1")
      assert.strictEqual(hello.values.PYTHONDONTWRITEBYTECODE, "1")
      assert.match(hello.values.KOS_SEARCH_TOKEN!, /^[0-9a-f]{64}$/)
      // The supervisor's events say which child they are about, and the log holds neither the token nor the weights' path.
      assert.isAbove(h.blocks("READY_VALIDATED").length, 0)
      assert.isTrue(h.lines.filter((line) => line.function === "PipelineProcess").every((line) => line.child === "search"))
      const log = JSON.stringify(h.lines)
      assert.notInclude(log, hello.values.KOS_SEARCH_TOKEN!)
      assert.notInclude(log, "/weights/bge")
      // Every request carried the token and an operation ID.
      assert.isTrue(h.child.requests.every((request) => request.authorization === `Bearer ${hello.values.KOS_SEARCH_TOKEN}`))
      // The supervisor's own status check carries none: the child makes an operation for it.
      assert.isTrue(h.child.requests.filter((request) => request.path !== "/v1/status")
        .every((request) => /^[0-9a-f-]{36}$/.test(request.operationId ?? "")))
    })), 60_000)

  it.live("starts nothing when disabled, says so once, and answers every question as down", () =>
    live(Effect.gen(function*() {
      const h = yield* harness({ disabled: true })
      yield* Effect.sleep(200)
      assert.deepStrictEqual(yield* h.search.state, { state: "down", reason: "disabled" })
      assert.lengthOf(h.blocks("SEARCH_DISABLED"), 1)
      assert.lengthOf(h.child.hellos, 0)
      assert.lengthOf(h.child.requests, 0)
      const result = yield* h.search.query("00000000-0000-4000-8000-000000000001", {
        query: "x", limit: 8, unitsPerNote: 3, versions: "current", filters: {}
      }).pipe(Effect.result)
      assert.strictEqual(result._tag, "Failure")
      assert.deepStrictEqual((result as any).failure.state, { state: "down", reason: "disabled" })
      assert.isFalse((yield* h.search.progress).complete)
    })), 60_000)

  it.live("starts the child again after it dies, reconciles again, and sends only what is new", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      writeNote(h.pipe, idOf("a"), "first note\n")
      yield* h.ready
      yield* h.complete
      assert.deepStrictEqual([...h.child.notes.keys()], [idOf("a")])
      assert.lengthOf(h.blocks("NOTE_SENT"), 1)
      const generation = h.blocks("RECONCILE_STARTED").length

      // A note is written while the child is down: the supervisor starts it again, and the reconciliation sends it.
      process.kill(h.child.hellos[0]!.pid, "SIGKILL")
      yield* eventually(h.search.state.pipe(Effect.map((state) => state.state !== "ready")))
      writeNote(h.pipe, idOf("b"), "second note\n", 1, false)
      yield* h.wait(() => h.child.hellos.length >= 2)
      yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
      yield* h.wait(() => h.blocks("RECONCILE_FINISHED").length >= generation + 1 && h.child.notes.has(idOf("b")))
      yield* h.complete
      const second = h.blocks("RECONCILE_FINISHED").at(-1)!
      assert.strictEqual(second.trigger, "search_ready")
      assert.deepInclude(second, { pipeline_notes: 2, indexed_before: 1, sent: 1 })
      assert.isTrue(h.blocks("CHILD_EXIT").length >= 1)
    })), 60_000)
})

describe("reconciliation", () => {
  it.live("sends what the index lacks or holds as another note, leaves the rest, and removes after a clean walk only", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      writeNote(fake, idOf("a"), "same note\n", 1, false)
      writeNote(fake, idOf("b"), "changed note\n", 2, false)
      writeNote(fake, idOf("c"), "missing note\n", 1, false)
      const h = yield* harness({ fake })
      // The child already holds: a as the pipeline has it, b as another note, d which the pipeline has no note for.
      h.child.notes.set(idOf("a"), { noteContentId: `sha256:${sha("same note\n")}`, epoch: 1, markdown: "same note\n" })
      h.child.notes.set(idOf("b"), { noteContentId: `sha256:${sha("old note\n")}`, epoch: 1, markdown: "old note\n" })
      h.child.notes.set(idOf("d"), { noteContentId: `sha256:${sha("gone note\n")}`, epoch: 1, markdown: "gone note\n" })
      yield* h.ready
      yield* h.complete
      assert.deepStrictEqual([...h.child.notes.keys()].sort(), [idOf("a"), idOf("b"), idOf("c")])
      assert.strictEqual(h.child.notes.get(idOf("b"))!.markdown, "changed note\n")
      const finished = h.blocks("RECONCILE_FINISHED")[0]!
      assert.deepInclude(finished, {
        trigger: "search_ready", pipeline_notes: 3, indexed_before: 3, sent: 2, epoch_updated: 0, unchanged: 0, removed: 1, failed: 0
      })
      assert.strictEqual(h.blocks("RECONCILE_STARTED")[0]!.trigger, "search_ready")
      // Each send has an operation of its own, the one the child was given.
      const sent = h.blocks("NOTE_SENT")
      assert.lengthOf(sent, 2)
      for (const line of sent) {
        assert.isTrue(h.child.requests.some((request) => request.method === "PUT" && request.operationId === line.operation_id))
        assert.match(line.note_sha256, /^[0-9a-f]{64}$/)
        assert.strictEqual(line.outcome, "indexed")
      }
      assert.sameMembers(sent.map((line) => line.digest), [hexOf(idOf("b")), hexOf(idOf("c"))])
      assert.notInclude(JSON.stringify(h.lines), "changed note")

      // A file that is read again has no note now and one from before: what the index holds of it stays until the new one is there.
      const again = fake.rows.find((row) => row.contentId === idOf("a"))! as any
      again.note = null
      again.convert = { state: "waiting" }
      again.previousNote = { epoch: 1, sha256: sha("same note\n") }
      fake.notes.delete(idOf("a"))
      fake.starts += 1
      fake.workerStartedAt = "2026-11-30T09:15:00Z"
      yield* h.wait(() => h.blocks("RECONCILE_FINISHED").length === 2)
      assert.isTrue(h.child.notes.has(idOf("a")))
      assert.deepInclude(h.blocks("RECONCILE_FINISHED")[1]!, { pipeline_notes: 2, removed: 0 })
      writeNote(fake, idOf("a"), "same note\n", 1, false)
      yield* h.complete

      // A pipeline whose items can't be read: nothing is removed, and the walk is tried again.
      fake.itemsFail = true
      fake.starts += 1
      fake.workerStartedAt = "2026-11-30T09:30:00Z"
      h.child.notes.set(idOf("e"), { noteContentId: `sha256:${sha("kept\n")}`, epoch: 1, markdown: "kept\n" })
      yield* h.wait(() => h.blocks("RECONCILE_FINISHED").some((line) => line.reason === "pipeline_unreadable"))
      assert.isTrue(h.child.notes.has(idOf("e")))
      assert.isFalse((yield* h.search.progress).complete)
      fake.itemsFail = false
      yield* h.wait(() => !h.child.notes.has(idOf("e")))
      yield* h.complete
    })), 60_000)

  it.live("reconciles again when the pipeline's worker starts again, and says epoch-only updates as such", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      writeNote(fake, idOf("a"), "a note\n", 1, false)
      const h = yield* harness({ fake })
      yield* h.ready
      yield* h.complete
      assert.lengthOf(h.blocks("RECONCILE_FINISHED"), 1)
      // The same note, processed again by a new worker: only the epoch moves.
      writeNote(fake, idOf("a"), "a note\n", 2, false)
      fake.starts += 1
      fake.workerStartedAt = "2026-11-30T09:45:00Z"
      yield* h.wait(() => h.blocks("RECONCILE_FINISHED").length >= 2)
      yield* h.complete
      const second = h.blocks("RECONCILE_FINISHED")[1]!
      assert.deepInclude(second, { trigger: "pipeline_ready", sent: 1, epoch_updated: 1, failed: 0 })
      assert.strictEqual(h.child.notes.get(idOf("a"))!.epoch, 2)
      assert.strictEqual(h.blocks("NOTE_SENT").at(-1)!.outcome, "epoch_updated")
    })), 60_000)
})

describe("following the feed", () => {
  it.live("sends a note when the pipeline writes it, a replaced note and an epoch-only run, and nothing for other events", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const h = yield* harness({ fake })
      yield* h.ready
      yield* h.complete
      assert.lengthOf(h.blocks("NOTE_SENT"), 0)

      writeNote(fake, idOf("a"), "# one\nwords\n")
      // The child holds the note before the server logs its answer: wait for the log line itself.
      yield* h.wait(() => h.child.notes.has(idOf("a")) && h.blocks("NOTE_SENT").length >= 1)
      assert.strictEqual(h.blocks("NOTE_SENT").at(-1)!.outcome, "indexed")

      // An event that is not a note written sends nothing.
      fake.events.push({ seq: fake.events.length + 1, item_id: fake.rows[0]!.itemId, change: "step_started" })
      // The enriched note replaces the base one.
      writeNote(fake, idOf("a"), "# one\nwords and more\n", 1)
      yield* h.wait(() => h.child.notes.get(idOf("a"))?.markdown === "# one\nwords and more\n" && h.blocks("NOTE_SENT").length >= 2)
      // The same note again, in a new run.
      writeNote(fake, idOf("a"), "# one\nwords and more\n", 2)
      yield* h.wait(() => h.child.notes.get(idOf("a"))?.epoch === 2 && h.blocks("NOTE_SENT").length >= 3)
      yield* eventually(h.search.progress.pipe(Effect.map((progress) => progress.complete)))
      assert.deepStrictEqual(h.blocks("NOTE_SENT").map((line) => line.outcome), ["indexed", "indexed", "epoch_updated"])
      assert.lengthOf(h.blocks("RECONCILE_STARTED"), 1)
    })), 60_000)

  it.live("learns an item it did not know from the item pages, and reconciles again when the feed's position goes back", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      writeNote(fake, idOf("a"), "old store note\n")
      fake.feedOffset = 100
      const h = yield* harness({ fake })
      yield* h.ready
      yield* h.complete
      assert.lengthOf(h.blocks("RECONCILE_STARTED"), 1)
      // A new item, never listed: the follower reads the item pages after the last one it saw.
      writeNote(fake, idOf("b"), "new item\n")
      yield* h.wait(() => h.child.notes.has(idOf("b")))
      assert.lengthOf(h.blocks("RECONCILE_STARTED"), 1)
      // A new store: the feed starts again from a smaller number.
      fake.feedOffset = 0
      writeNote(fake, idOf("c"), "after reset\n", 1, false)
      yield* h.wait(() => h.blocks("RECONCILE_STARTED").length >= 2 && h.child.notes.has(idOf("c")))
      assert.strictEqual(h.blocks("RECONCILE_STARTED")[1]!.trigger, "feed_reset")
    })), 60_000)
})

describe("holders", () => {
  it.live("repairs missing history for unchanged notes on a full walk, retrying failed reads without claiming complete", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const old = idOf("a")
      const current = idOf("b")
      writeNote(fake, old, "old plan\n", 1, false)
      writeNote(fake, current, "new plan\n", 1, false)
      let reads = 0
      let fileId = ""
      const h = yield* harness({
        fake, holdersMs: 40,
        versionFiles: Effect.suspend(() => ++reads === 1
          ? Effect.fail("history_unreadable" as const)
          : Effect.succeed([{ contentId: old, fileId }, { contentId: current, fileId }]))
      })
      h.child.notes.set(old, { noteContentId: `sha256:${sha("old plan\n")}`, epoch: 1, markdown: "old plan\n" })
      fileId = (yield* h.file(current)).id
      yield* h.wait(() => h.blocks("RECONCILE_FINISHED").some((line) => line.reason === "history_unreadable"))
      assert.isFalse((yield* h.search.progress).complete)
      yield* h.complete
      assert.deepInclude(h.blocks("RECONCILE_FINISHED").at(-1)!, { history_links: 2, sent: 1, failed: 0 })
      const requests = h.child.requests.filter((entry) => entry.path === "/v1/holders")
      assert.isTrue(requests.some(({ body }) => body.contents.some((entry: any) =>
        entry.content_id === old && entry.file_ids.length === 0 && entry.history_file_ids?.[0] === fileId)))
      assert.isFalse(h.child.holders.has(old))
      assert.deepStrictEqual(h.child.holders.get(current), [fileId])
      yield* h.copy.run(Objects.trash({ id: fileId }))
      yield* h.wait(() => h.child.trashMarks.has(current))
      assert.strictEqual(reads, 2)
    })), 60_000)

  it.live("sends the trash mark of a content whose every holder is in the trash, and the same content without it after a restore, with no look at the 10-second fallback and no note sent or removed (SPEC-094 AC-6, AC-7)", () =>
    live(Effect.gen(function*() {
      // The fallback look is an hour away: only the Lake's own change can make the holders move.
      const h = yield* harness({ holdersMs: 3_600_000 })
      const a = yield* h.file(idOf("a"), "a.md")
      const b1 = yield* h.file(idOf("b"), "b1.md")
      const b2 = yield* h.file(idOf("b"), "b2.md")
      yield* h.ready
      yield* h.wait(() => h.child.holders.has(idOf("a")) && h.child.holders.has(idOf("b")))
      const bodies = () => h.child.requests.filter((request) => request.path === "/v1/holders").map((request) => request.body)
      // With no file in the trash no entry carries the field, and the body is as it was.
      assert.isFalse(bodies().some((body) => body.contents.some((entry: any) => "in_trash" in entry)))
      assert.strictEqual(h.child.trashMarks.size, 0)
      const noteRequests = () => h.child.requests.filter((request) => request.path.startsWith("/v1/notes") && request.method !== "GET").length
      const notesBefore = noteRequests()

      yield* h.copy.run(Objects.trash({ id: a.id }))
      yield* h.copy.run(Objects.trash({ id: b1.id }))
      yield* h.wait(() => h.child.trashMarks.has(idOf("a")) && h.child.holders.get(idOf("b"))?.length === 1 && h.blocks("HOLDERS_SENT").some((line) => line.in_trash === 1))
      // The content of A has no open holder and carries the mark; the content of B1 and B2 still has B2 and no mark.
      assert.deepStrictEqual([...h.child.trashMarks], [idOf("a")])
      assert.deepStrictEqual(h.child.holders.get(idOf("b")), [b2.id])
      const marked = bodies().flatMap((body) => body.contents).filter((entry: any) => entry.in_trash !== undefined)
      assert.deepStrictEqual(marked, [{ content_id: idOf("a"), file_ids: [], in_trash: true }])
      const sent = h.blocks("HOLDERS_SENT")
      assert.isTrue(sent.some((line) => line.in_trash === 1))
      assert.isTrue(sent.slice(0, 1).every((line) => line.in_trash === 0))

      // The last open holder goes: the other content is marked too.
      yield* h.copy.run(Objects.trash({ id: b2.id }))
      yield* h.wait(() => h.child.trashMarks.has(idOf("b")))
      // Restored: the mark is cleared, the holders are back.
      yield* h.copy.run(Objects.restore({ id: a.id }))
      yield* h.wait(() => !h.child.trashMarks.has(idOf("a")) && h.child.holders.has(idOf("a")))
      assert.deepStrictEqual(h.child.holders.get(idOf("a")), [a.id])
      yield* h.copy.run(Objects.restore({ id: b1.id }))
      yield* h.copy.run(Objects.restore({ id: b2.id }))
      yield* h.wait(() => h.child.trashMarks.size === 0 && h.child.holders.get(idOf("b"))?.length === 2)
      // The child holds the change before the server logs its answer: the last send, after the restore, carries no mark.
      yield* h.wait(() => h.blocks("HOLDERS_SENT").at(-1)?.in_trash === 0 && h.blocks("HOLDERS_SENT").length > 2)
      // Neither the trash nor the restore sent or removed a note.
      assert.strictEqual(noteRequests(), notesBefore)
    })), 60_000)

  it.live("sends the holders of every content, then every change of them: a trash, a new version, a second file", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      const one = yield* h.file(idOf("a"), "one.md")
      const copyOfOne = yield* h.file(idOf("a"), "copy.md")
      yield* h.ready
      yield* h.wait(() => h.child.holders.has(idOf("a")))
      assert.deepStrictEqual(h.child.holders.get(idOf("a")), [one.id, copyOfOne.id].sort())

      // Moved to the trash: no holder of it any more.
      yield* h.copy.run(Objects.trash({ id: copyOfOne.id }))
      yield* h.wait(() => h.child.holders.get(idOf("a"))?.length === 1)
      assert.deepStrictEqual(h.child.holders.get(idOf("a")), [one.id])
      // A new file with another content.
      const other = yield* h.file(idOf("b"), "other.md")
      yield* h.wait(() => h.child.holders.has(idOf("b")))
      assert.deepStrictEqual(h.child.holders.get(idOf("b")), [other.id])
      // The only holder trashed: the content has none.
      yield* h.copy.run(Objects.trash({ id: other.id }))
      // The child holds the change before the server logs its answer: wait for the log lines too.
      yield* h.wait(() => !h.child.holders.has(idOf("b")) && h.blocks("HOLDERS_SENT").length > 3)
      const sent = h.blocks("HOLDERS_SENT")
      assert.isAbove(sent.length, 3)
      for (const line of sent) {
        assert.isTrue(h.child.requests.some((request) => request.path === "/v1/holders" && request.operationId === line.operation_id))
        assert.isNumber(line.contents)
        assert.isNumber(line.files)
      }
    })), 60_000)

  it.live("sends the holders of a content whose note is not in yet, and all of them again to a child that started again", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      const file = yield* h.file(idOf("a"), "one.md")
      yield* h.ready
      yield* h.wait(() => h.child.holders.has(idOf("a")))
      assert.isFalse(h.child.notes.has(idOf("a")))
      h.child.holders.clear()
      process.kill(h.child.hellos[0]!.pid, "SIGKILL")
      yield* h.wait(() => h.child.hellos.length >= 2)
      yield* h.wait(() => h.child.holders.has(idOf("a")))
      assert.deepStrictEqual(h.child.holders.get(idOf("a")), [file.id])
    })), 60_000)

  it.live("leaves out a content ID that is not the app's form, says how many, and sends the others", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      // The Lake's events take any string as a content ID, as a synced device can send one.
      yield* h.copy.run(commit(
        events.objectCreated({ id: "odd-file", typeId: "system:file", name: "", ...remote(1) }),
        events.fileVersionStarted({ id: "odd-file", contentId: "not-a-content-id", size: 1, modifiedAt: "2026-11-30T09:00:00Z", ...remote(2) })
      ))
      const good = yield* h.file(idOf("a"), "one.md")
      yield* h.ready
      yield* h.wait(() => h.child.holders.has(idOf("a")))
      assert.deepStrictEqual(h.child.holders.get(idOf("a")), [good.id])
      assert.deepStrictEqual([...h.child.holders.keys()], [idOf("a")])
      yield* h.wait(() => h.blocks("HOLDERS_SKIPPED").length >= 1)
      assert.lengthOf(h.blocks("HOLDERS_SKIPPED"), 1)
      assert.strictEqual(h.blocks("HOLDERS_SKIPPED")[0]!.files, 1)
      assert.notInclude(JSON.stringify(h.lines), "not-a-content-id")
    })), 60_000)

  it.live("waits before it sends holders again after a refusal, and then catches up", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      h.child.fail.set("/v1/holders", 400)
      yield* h.file(idOf("a"), "one.md")
      yield* h.ready
      yield* h.wait(() => h.blocks("HOLDERS_SEND_FAILED").length >= 1)
      const before = h.child.requests.filter((request) => request.path === "/v1/holders").length
      yield* Effect.sleep(700)
      const during = h.child.requests.filter((request) => request.path === "/v1/holders").length
      // Ticks are 15 ms here: without a wait there would be dozens.
      assert.isBelow(during - before, 3)
      assert.lengthOf(h.blocks("HOLDERS_SEND_FAILED"), 1)
      assert.isFalse((yield* h.search.progress).complete)
      h.child.fail.clear()
      yield* h.wait(() => h.child.holders.has(idOf("a")))
      yield* h.complete
    })), 60_000)

  it.live("tells the contents that lost their last holder to a child that came back, from what its index holds", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      // The child holds a note and holders from before; no file in the Lake has the content now.
      h.child.notes.set(idOf("z"), { noteContentId: `sha256:${sha("old\n")}`, epoch: 1, markdown: "old\n" })
      h.child.holders.set(idOf("z"), ["a-file-of-an-older-run"])
      yield* h.ready
      yield* h.wait(() => !h.child.holders.has(idOf("z")))
    })), 60_000)
})

describe("sends that fail", () => {
  it.live("tells a refusal and tries a retryable one again, tells a note that is not there, and drops one that can never pass", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      writeNote(fake, idOf("a"), "will be refused once\n", 1, false)
      const h = yield* harness({ fake })
      h.child.fail.set("/v1/notes/" + encodeURIComponent(idOf("a")), 500)
      yield* h.ready
      yield* h.wait(() => h.blocks("NOTE_SEND_FAILED").length >= 1)
      const first = h.blocks("NOTE_SEND_FAILED")[0]!
      assert.deepInclude(first, { reason: "refused", retryable: true, digest: hexOf(idOf("a")) })
      assert.strictEqual(first.importance, 10)
      const progress = yield* h.search.progress
      assert.strictEqual(progress.pendingNotes, 1)
      const observed = yield* h.search.health!("c3c4352f-178d-4474-a71f-165573df1c68")
      assert.strictEqual(observed.latestError?.reason, "note_send_failed")
      assert.strictEqual(observed.groups?.[0]?.attempts, 1)
      assert.strictEqual(observed.groups?.[0]?.reason, "retry")
      assert.isFalse(progress.complete)
      // The child takes it on the next try, and the index is complete then.
      h.child.fail.clear()
      yield* h.wait(() => h.child.notes.has(idOf("a")))
      yield* h.complete

      // The pipeline's note can't be read now: told, retryable as the view says.
      writeNote(fake, idOf("b"), "unreadable\n")
      fake.noteFail = new NoteUnavailable({ reason: "read_failed", retryable: true })
      yield* h.wait(() => h.blocks("NOTE_SEND_FAILED").some((line) => line.reason === "note_unavailable"))
      fake.noteFail = undefined
      yield* h.wait(() => h.child.notes.has(idOf("b")))

      // A note whose bytes do not match its digest: the child says so, and it is never sent again.
      writeNote(fake, idOf("c"), "tampered\n")
      fake.notes.get(idOf("c"))!.sha256 = sha("something else")
      yield* h.wait(() => h.blocks("NOTE_SEND_FAILED").some((line) => line.reason === "note_digest_mismatch"))
      const mismatch = h.blocks("NOTE_SEND_FAILED").find((line) => line.reason === "note_digest_mismatch")!
      assert.isFalse(mismatch.retryable)
      yield* eventually(h.search.progress.pipe(Effect.map((value) => value.pendingNotes === 0)))
      assert.isFalse(h.child.notes.has(idOf("c")))
    })), 60_000)

  it.live("tells a child that cannot be reached as search_unavailable, and indexes the note after it has come back", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const h = yield* harness({ fake })
      yield* h.ready
      yield* h.complete
      h.child.fail.set("/v1/notes/" + encodeURIComponent(idOf("a")), 503)
      writeNote(fake, idOf("a"), "while it is stopping\n")
      yield* h.wait(() => h.blocks("NOTE_SEND_FAILED").some((line) => line.reason === "search_unavailable"))
      assert.isTrue(h.blocks("NOTE_SEND_FAILED").every((line) => line.retryable === true))
      h.child.fail.clear()
      yield* h.wait(() => h.child.notes.has(idOf("a")))
    })), 60_000)
})

describe("a file's index state", () => {
  it.live("tells ready, words only by the vector job, a note on its way, a refused one and a child that does not answer", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      writeNote(fake, idOf("a"), "in the index\n", 1, false)
      const h = yield* harness({ fake })
      yield* h.ready
      yield* h.complete
      const ask = (letter: string, markdown: string) => h.search.noteState!("0a1b2c3d-0000-4000-8000-000000000001", idOf(letter), `sha256:${sha(markdown)}`)
      assert.deepStrictEqual(yield* ask("a", "in the index\n"), { state: "ready" })
      h.child.without.set(idOf("a"), 2)
      for (const [job, reason] of [["ready", "vectors_pending"], ["loading", "vectors_pending"], ["not_configured", "vectors_not_configured"],
        ["unavailable", "vectors_unavailable"], ["failed", "vectors_failed"]] as const) {
        h.child.vectorState = job
        assert.deepStrictEqual(yield* ask("a", "in the index\n"), { state: "words_only", reason })
      }
      // The pipeline holds a newer note the child does not: another note is there. A content it never held waits.
      writeNote(fake, idOf("a"), "newer\n", 2, false)
      assert.deepStrictEqual(yield* ask("a", "newer\n"), { state: "waiting", reason: "earlier_note" })
      assert.deepStrictEqual(yield* ask("z", "never sent\n"), { state: "waiting" })
      // A sending that failed and is tried again; a note the child refuses for good.
      h.child.fail.set("/v1/notes/" + encodeURIComponent(idOf("b")), 500)
      writeNote(fake, idOf("b"), "will fail\n")
      yield* h.wait(() => h.blocks("NOTE_SEND_FAILED").some((line) => line.digest === hexOf(idOf("b"))))
      assert.deepStrictEqual(yield* ask("b", "will fail\n"), { state: "waiting", reason: "retry" })
      writeNote(fake, idOf("c"), "tampered\n")
      fake.notes.get(idOf("c"))!.sha256 = sha("something else")
      yield* h.wait(() => h.blocks("NOTE_SEND_FAILED").some((line) => line.reason === "note_digest_mismatch"))
      yield* eventually(h.search.progress.pipe(Effect.map((value) => value.pendingNotes === 1)))
      assert.deepStrictEqual(yield* ask("c", "something else"), { state: "failed", reason: "note_digest_mismatch" })
      // A child that gives no answer is told as such, within the limit.
      h.child.fail.set("/v1/notes", 503)
      const started = performance.now()
      assert.deepStrictEqual(yield* ask("a", "newer\n"), { state: "unknown", reason: "search_unavailable" })
      assert.isBelow(performance.now() - started, 2_500)
      // A child that holds the asking open is given up at the limit, not waited for.
      h.child.fail.delete("/v1/notes")
      h.child.oneDelay = 6_000
      const held = performance.now()
      assert.deepStrictEqual(yield* ask("a", "newer\n"), { state: "unknown", reason: "search_unavailable" })
      assert.isBelow(performance.now() - held, 2_500)
      h.child.oneDelay = 0
    })), 60_000)

  it.live("keeps a refusal to the note it was about: a later note of that content is not shown as refused, and a good send clears it", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const h = yield* harness({ fake })
      yield* h.ready
      yield* h.complete
      const user = "0a1b2c3d-0000-4000-8000-000000000001"
      const ask = (markdown: string) => h.search.noteState!(user, idOf("d"), `sha256:${sha(markdown)}`)
      h.child.fail.set("/v1/notes/" + encodeURIComponent(idOf("d")), 409)
      writeNote(fake, idOf("d"), "first\n")
      yield* h.wait(() => h.blocks("NOTE_SEND_FAILED").some((line) => line.digest === hexOf(idOf("d"))))
      assert.deepStrictEqual(yield* ask("first\n"), { state: "failed", reason: "note_digest_mismatch" })
      // Another note of the same content has not been tried: it is not told as refused.
      assert.deepStrictEqual(yield* ask("second\n"), { state: "waiting" })
      h.child.fail.delete("/v1/notes/" + encodeURIComponent(idOf("d")))
      writeNote(fake, idOf("d"), "second\n", 2)
      yield* eventually(ask("second\n").pipe(Effect.map((value) => value.state === "ready")))
      assert.deepStrictEqual(yield* ask("first\n"), { state: "waiting", reason: "earlier_note" })
    })), 60_000)
})

describe("the question", () => {
  it.live("goes to the child with its keys in the child's form, and its counts are kept", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      yield* h.ready
      h.child.search = () => ({
        status: 200,
        json: {
          engines: { words: "used", exact: "used", vectors: "pending", reranker: "not_configured" },
          index: { notes: 4, units: 9, pendingVectors: 3 },
          notes: [{ contentId: idOf("a") }]
        }
      })
      const operationId = "00000000-0000-4000-8000-0000000000aa"
      const answer = yield* h.search.query(operationId, {
        query: "words", limit: 5, unitsPerNote: 2, versions: "all",
        filters: { kinds: ["pdf"], docTypes: ["note"], people: ["Ann"], fileIds: ["f1"], contentIds: [idOf("a")] }
      })
      assert.deepStrictEqual(answer.engines, { words: "used", exact: "used", vectors: "pending", reranker: "not_configured" })
      const request = h.child.requests.find((candidate) => candidate.path === "/v1/search")!
      assert.strictEqual(request.operationId, operationId)
      assert.deepStrictEqual(request.body, {
        query: "words", limit: 5, units_per_note: 2, versions: "all",
        filters: { kinds: ["pdf"], doc_types: ["note"], people: ["Ann"], file_ids: ["f1"], content_ids: [idOf("a")] }
      })
      assert.deepInclude(yield* h.search.progress, { notes: 4, units: 9, pendingVectors: 3 })
    })), 60_000)

  it.live("calls the child's /v1/search with a 40 s limit, above its longest answer of 26 s and below the web app's and console's 45 s (AC-20)", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      yield* h.ready
      h.child.search = () => ({ status: 200, json: { engines: { words: "used", exact: "used", vectors: "used", reranker: "used" }, index: { notes: 1, units: 1, pendingVectors: 0 }, notes: [] } })
      const timeout = vi.spyOn(AbortSignal, "timeout")
      try {
        yield* h.search.query("00000000-0000-4000-8000-0000000000bb", { query: "x", limit: 8, unitsPerNote: 3, versions: "current", filters: {} })
        const asked = timeout.mock.calls.map((call) => call[0])
        assert.include(asked, 40_000)
        assert.notInclude(asked, 60_000)
      } finally {
        timeout.mockRestore()
      }
    })), 60_000)

  it.live("sends `graph` to the child's /v1/answer only when the request has it, and nothing else of the graph (SPEC-105)", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      yield* h.ready
      h.child.answer = (body) => ({
        status: 200,
        json: { operationId: "x", searchOperationId: body.search_operation_id ?? "y", searchReused: false, answer: { state: "answered" } }
      })
      const base = { query: "who", limit: 8, unitsPerNote: 3, versions: "current" as const, filters: {} }
      const bodies = () => h.child.requests.filter((request) => request.path === "/v1/answer").map((request) => request.body)
      yield* h.search.answer!("00000000-0000-4000-8000-0000000000c1", base)
      yield* h.search.answer!("00000000-0000-4000-8000-0000000000c2", { ...base, graph: false })
      yield* h.search.answer!("00000000-0000-4000-8000-0000000000c3", { ...base, graph: true, searchOperationId: "00000000-0000-4000-8000-0000000000c1" })
      const [absent, off, on] = bodies()
      assert.notProperty(absent, "graph")
      assert.strictEqual(off.graph, false)
      assert.strictEqual(on.graph, true)
      assert.strictEqual(on.search_operation_id, "00000000-0000-4000-8000-0000000000c1")
      assert.deepStrictEqual(Object.keys(absent).sort(), ["filters", "limit", "query", "units_per_note", "versions"])
    })), 60_000)

  it.live("says the child is stopping, down or starting, and fails on an answer that is not the contract's", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      const ask = (id: string) =>
        h.search.query(`00000000-0000-4000-8000-${id}`, { query: "x", limit: 8, unitsPerNote: 3, versions: "current", filters: {} }).pipe(Effect.result)
      const early = yield* ask("000000000001")
      assert.strictEqual(early._tag, "Failure")
      assert.strictEqual((early as any).failure._tag, "Search/Unavailable")
      yield* h.ready
      h.child.search = () => ({ status: 503, json: { error: "stopping" } })
      assert.deepStrictEqual(((yield* ask("000000000002")) as any).failure.state, { state: "stopping" })
      h.child.search = () => ({ status: 500, json: { error: "unexpected" } })
      const failed = (yield* ask("000000000003")) as any
      assert.strictEqual(failed.failure._tag, "Search/QueryFailed")
      assert.strictEqual(failed.failure.reason, "child_status_500")
      h.child.search = () => ({ status: 200, json: { engines: { words: "maybe" } } })
      assert.strictEqual(((yield* ask("000000000004")) as any).failure.reason, "invalid_answer")
    })), 60_000)
})

describe("the child's lines", () => {
  const classify = (key: string, value: string) => String(searchFields(key, value) as unknown)
  it("accepts the contract's identifiers, counts, codes and flags and drops anything else", () => {
    const op = "00000000-0000-4000-8000-000000000001"
    const accepted = (key: string, value: string) => assert.notStrictEqual(typeof searchFields(key, value), "symbol", `${key}=${value}`)
    const dropped = (key: string, value: string) => assert.strictEqual(typeof searchFields(key, value), "symbol", `${key}=${value}`)
    accepted("operation_id", op)
    accepted("operation_id", "a".repeat(32))
    accepted("digest", "a".repeat(64))
    accepted("note_sha256", "b".repeat(64))
    accepted("port", "8123")
    accepted("per_second", "33.5")
    accepted("reader", "compact")
    accepted("reason", "missing_or_malformed_references")
    accepted("offline_flags", "given")
    dropped("key_present", "false")
    accepted("replaced", "True")
    accepted("model_id", "0123456789abcdef")
    accepted("device", "mps")
    accepted("error_class", "OSError")
    assert.strictEqual(classify("units", "12"), "12")
    assert.strictEqual(classify("replaced", "false"), "false")
    // The jobs' events: states, provider, model, host, upstream, cost as given, timings and counts.
    accepted("job", "rerank")
    accepted("purpose", "query")
    accepted("provider", "openrouter")
    accepted("model", "qwen/qwen3-embedding-8b")
    accepted("embed_model", "qwen/qwen3-embedding-8b")
    accepted("host", "openrouter.ai")
    accepted("host", "127.0.0.1:8123")
    accepted("upstream", "DeepInfra")
    accepted("status", "429")
    accepted("status", "abandoned")
    accepted("tokens", "123")
    accepted("attempts", "6")
    accepted("embed_ms", "1450")
    accepted("rerank_ms", "0")
    accepted("retry_after_ms", "30000")
    accepted("timed_out", "true")
    accepted("vectors", "timed_out")
    accepted("reranker", "not_needed")
    accepted("models_config", "given")
    accepted("embed_origin", "file")
    accepted("rerank_origin", "none")
    accepted("embed_key", "key_file_unsafe")
    accepted("rerank_key", "found")
    accepted("embed", "model_config_unloadable")
    dropped("embed_key", "has space")
    dropped("embed_origin", "/data/models.toml")
    accepted("embed_locality", "cloud")
    assert.strictEqual(classify("cost", "4.8e-07"), "4.8e-07")
    assert.strictEqual(classify("cost", "0.0051366"), "0.0051366")
    accepted("cost", "-")
    // Never a URL, a path, a key, a key file's place or text.
    dropped("host", "https://openrouter.ai/api/v1")
    dropped("host", "openrouter.ai/api")
    dropped("model", "/weights/bge")
    dropped("model", "https://x.example/m")
    dropped("model", "a/b/c")
    dropped("upstream", "a b")
    dropped("cost", "12 dollars")
    dropped("status", "has space")
    dropped("key_file", "/home/x/key.env")
    dropped("key_name", "SOME_KEY")
    dropped("key_readable", "false")
    dropped("key_reason", "key_file_unsafe")
    dropped("key", "sk-123")
    dropped("origin", "env")
    dropped("base_url", "https://x.example")
    dropped("operation_id", "not-an-operation")
    dropped("query", "words of a user")
    dropped("path", "/home/x")
    dropped("units", "twelve")
    dropped("reader", "has space")
    dropped("model_id", "/weights/bge")
    dropped("digest", "xyz")
  })

  // The child's own lines, as the child writes them (apps/search/src/kos_search/log.py), through the relay.
  const relay = (...texts: Array<string>) => {
    const kept: Array<{ block: string; fields: Record<string, unknown> }> = []
    const dropped: Array<string> = []
    const write = pipelineStderr("0123456789abcdefsecret", ((_fn: string, block: string, fields: Record<string, unknown>) => {
      if (block === "RELAY_DROPPED") dropped.push(String(fields.block))
      else kept.push({ block, fields })
    }) as any, new Set(), { classify: searchFields, everyMs: 0 })
    for (const text of texts) write(Buffer.from(`2026-11-30 10:00:00,123 [IMP:8]${text}\n`))
    return { kept, dropped }
  }
  const op = "operation_id=00000000-0000-4000-8000-000000000001"
  it("relays search attempt and writer IDs, dropping untyped or misplaced diagnostic fields", () => {
    const req = "request_id=00000000-0000-4000-8000-000000000002"
    const attempt = "attempt_id=00000000-0000-4000-8000-000000000003"
    const core = `${op} ${req} ${attempt} writer_round=1`
    const sent = `[search_trace][PROVIDER_DISPATCHED] ${core} job=answer purpose=query provider_stage=answer ledger_row=43 attempt_kind=initial`
    const candidate = `[search_trace][ANSWER_RETAINED] ${core} candidate=2 statement_id=s1`
    const { kept, dropped } = relay(
      sent, candidate,
      `[search_trace][PROVIDER_FINISHED] ${core} job=answer purpose=query provider_stage=answer http_status=200 local_cancel=false body_complete=true provider_outcome=ok cost=-`,
      `[search_trace][ANSWER_QUOTE] ${core} candidate=2 quote_ordinal=1 passage=3 quote_state=context`,
      sent + " model=marker", sent + " unknown=marker", sent.replace("initial", "marker"),
      sent.replace(attempt, "attempt_id=marker"), candidate.replace("s1", "s1200"), candidate + " text=marker"
    )
    assert.lengthOf(kept, 4)
    assert.lengthOf(dropped, 6)
    assert.strictEqual(kept[1]?.fields.candidate, 2)
    assert.strictEqual(kept[1]?.fields.statement_id, "s1")
    assert.strictEqual(kept[2]?.fields.local_cancel, false)
    assert.strictEqual(kept[2]?.fields.http_status, 200)
    assert.notInclude(JSON.stringify(kept), "marker")
  })

  const call = (fields: string) =>
    `[provider_call][PROVIDER_CALL] ${op} job=embed purpose=query provider=open-router model=qwen/qwen3-embedding-8b:nitro host=openrouter.ai ${fields}`

  // SPEC-068 Amendment 2 (AC-24): the longest QUERY_UNITS and ANSWER_PASSAGES lines, written as the child writes them (timestamp,
  // `[IMP:9][function][BLOCK]`, a 36-character operation ID), pass the relay whole; a malformed value drops the line and is counted.
  describe("the unit and passage lists of Amendment 2", () => {
    const longOp = "operation_id=00000000-0000-4000-8000-0000000000aa"
    const hex = (seed: string) => createHash("sha256").update(seed).digest("hex")
    const longest = (count: number) => Array.from({ length: count }, (_, i) => `sha256:${hex(`note${i}`)}:u${i}`.padEnd(136, "x").slice(0, 136))
    const through = (lines: ReadonlyArray<string>) => {
      const kept: Array<{ block: string; fields: Record<string, unknown> }> = []
      const dropped: Array<Record<string, unknown>> = []
      const write = pipelineStderr("0123456789abcdefsecret", ((_fn: string, block: string, fields: Record<string, unknown>) => {
        if (block === "RELAY_DROPPED") dropped.push(fields)
        else kept.push({ block, fields })
      }) as any, new Set(), { classify: searchFields, everyMs: 0 })
      for (const line of lines) write(Buffer.from(`${line}\n`))
      return { kept, dropped }
    }
    const unitsLine = (list: string, part = "part=1 parts=3") =>
      `2026-11-30 10:00:00,123 [IMP:9][search][QUERY_UNITS] ${longOp} ${part} result_units=${list}`
    const passagesLine = (list: string) =>
      `2026-11-30 10:00:00,123 [IMP:9][answer][ANSWER_PASSAGES] ${longOp} sent_passages=${list}`

    it("relays 24 and 14 entries of the longest form whole, and the two other forms of an entry", () => {
      const units = longest(24).join(",")
      const passages = longest(14).join(",")
      const lines = [unitsLine(units), passagesLine(passages)]
      assert.isAtMost(lines[0]!.length, 3_500)
      assert.isAtMost(lines[1]!.length, 2_100)
      assert.isAtLeast(lines[0]!.length, 3_400)
      assert.isAtLeast(lines[1]!.length, 2_030)
      const { kept, dropped } = through(lines)
      assert.deepStrictEqual(dropped, [])
      assert.deepStrictEqual(kept.map((line) => line.block), ["QUERY_UNITS", "ANSWER_PASSAGES"])
      assert.strictEqual(kept[0]!.fields.result_units, units)
      assert.strictEqual(kept[0]!.fields.part, 1)
      assert.strictEqual(kept[0]!.fields.parts, 3)
      assert.strictEqual(kept[1]!.fields.sent_passages, passages)
      const other = `-:${"a".repeat(64)},sha256:${hex("n")}:~${hex("u").slice(0, 16)},-:~0123456789abcdef`
      const second = through([unitsLine(other), passagesLine(other)])
      assert.deepStrictEqual(second.dropped, [])
      assert.deepStrictEqual(second.kept.map((line) => line.fields.result_units ?? line.fields.sent_passages), [other, other])
    })

    it("drops a line whole, and counts it, for a value of another form", () => {
      const good = `sha256:${hex("n")}:mdfy-v3-0-f3`
      const bad: Array<[string, string]> = [
        ["24 and one more entries", longest(25).join(",")],
        ["an entry with 63 hex digits", `sha256:${hex("n").slice(1)}:u`],
        ["an entry with upper-case hex", `sha256:${hex("n").toUpperCase()}:u`],
        ["a unit ID with a space", `sha256:${hex("n")}:a b`],
        ["a unit ID over 64 characters", `sha256:${hex("n")}:${"u".repeat(65)}`],
        ["an empty list", ""],
        ["a list with an empty entry", `${good},`]
      ]
      for (const [name, value] of bad) {
        const { kept, dropped } = through([unitsLine(value)])
        assert.deepStrictEqual(kept, [], name)
        assert.lengthOf(dropped, 1, name)
      }
      for (const [name, value] of bad.filter(([name]) => name !== "24 and one more entries")) {
        const { kept, dropped } = through([passagesLine(value)])
        assert.deepStrictEqual(kept, [], name)
        assert.lengthOf(dropped, 1, name)
      }
      const fifteen = through([passagesLine(longest(15).join(","))])
      assert.deepStrictEqual(fifteen.kept, [])
      assert.lengthOf(fifteen.dropped, 1)
      assert.deepStrictEqual(through([unitsLine(good), passagesLine(good)]).dropped, [])
    })
  })

  it("keeps a NOTE_INDEXED line with the cut's two counters (SPEC-097 S0-6)", () => {
    const { kept, dropped } = relay(
      `[put_note][NOTE_INDEXED] ${op} digest=${"a".repeat(64)} note_sha256=${"b".repeat(64)} epoch=3 reader=semantic units=70 cards=84 dropped_units=4 moved_cards=1 replaced=false elapsed_ms=12`
    )
    assert.deepStrictEqual(dropped, [])
    assert.deepInclude(kept[0]!.fields, { units: 70, cards: 84, dropped_units: 4, moved_cards: 1 })
  })

  it("keeps the child's failed, timed-out, hedged and abandoned provider calls with their fields", () => {
    const { kept, dropped } = relay(
      call("upstream=- status=429 attempt=1 documents=16 tokens=- cost=- elapsed_ms=312"),
      call("upstream=- status=timeout attempt=1 documents=16 tokens=- cost=- elapsed_ms=6500"),
      call("upstream=- status=unreachable attempt=1 documents=1 tokens=- cost=- elapsed_ms=2"),
      call("upstream=DeepInfra status=200 attempt=2 documents=1 tokens=57 cost=4.8e-07 elapsed_ms=900"),
      call("upstream=- status=abandoned attempt=1 documents=1 tokens=- cost=- elapsed_ms=900"),
      call("upstream=Fireworks status=500 attempt=1 documents=20 tokens=- cost=0.0036379999999999997 elapsed_ms=40")
    )
    assert.deepStrictEqual(dropped, [])
    assert.deepStrictEqual(kept.map((line) => line.fields.status), ["429", "timeout", "unreachable", "200", "abandoned", "500"])
    assert.deepInclude(kept[3]!.fields, {
      attempt: 2, tokens: 57, cost: "4.8e-07", provider: "open-router", model: "qwen/qwen3-embedding-8b:nitro", upstream: "DeepInfra"
    })
    assert.deepInclude(kept[4]!.fields, { tokens: "-", cost: "-", status: "abandoned" })
    assert.strictEqual(kept[5]!.fields.cost, "0.0036379999999999997")
  })

  // SPEC-091 Amendment 1 (AC-A4): every line of the answer's own events, as the child writes them, passes the relay.
  const answerOp = "operation_id=00000000-0000-4000-8000-000000000002"
  const answerModel = "provider=openrouter model=deepseek/deepseek-v4.1-flash locality=cloud"
  const written = (missing: string, state = "answered", extra = "") =>
    `[answer][ANSWER_WRITTEN] ${answerOp} search_operation_id=00000000-0000-4000-8000-000000000002 search_reused=false ` +
    `query_chars=37 passages_sent=2 passages_withheld=0 passage_chars=100 passage_bytes=100 passages_cut=1 passages_stale=0 ` +
    `passages_over_budget=0 ${missing} state=${state} reason=- statements=1 kept=1 removed_uncited=0 removed_passage=0 ` +
    `removed_markup=0 quotes=0 quotes_found=0 answer_chars=37 answer_ms=1 requests=1 cost=0.0008 ` +
    `day_cost=0.0008 prompt_version=a2 elapsed_ms=2${extra}`

  it("keeps every line of the answer's events with its fields", () => {
    const { kept, dropped } = relay(
      `[answer][ANSWER_JOB_CONFIGURED] ${answerOp} answer=configured reason=- ${answerModel} answer_key=readable transcripts=true cap_answer=0.02 cap_day=1`,
      `[answer_state][ANSWER_JOB_READY] ${answerOp} ${answerModel} load_ms=1`,
      `[answer_state][ANSWER_JOB_UNAVAILABLE] ${answerOp} ${answerModel} reason=server_error retry_after_ms=599 purpose=query`,
      written("missing_outcome=covered missing_parts=1 parts_covered=1 parts_foreign=0"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "unavailable"),
      `[answer][ANSWER_REFUSED] ${answerOp} reason=daily_cap_reached`,
      `[answer][ANSWER_OVER_CAP] ${answerOp} cost=0.06 cap_answer=0.05`,
      `[answer][ANSWER_DAY_CAP_REACHED] ${answerOp} day_cost=1.002 cap_day=1 answers=2`,
      `[answer][ANSWER_FAILED] ${answerOp} reason=unexpected error_class=ValueError`,
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=query ${answerModel.replace("locality=cloud ", "")} host=openrouter.ai ` +
        "upstream=DeepInfra status=200 attempt=1 documents=2 tokens=120 cost=0.0008 elapsed_ms=900 out_tokens=150 allowance=0.0005",
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=query ${answerModel.replace("locality=cloud ", "")} host=openrouter.ai ` +
        "upstream=- status=500 attempt=1 documents=2 tokens=- cost=- elapsed_ms=40 out_tokens=- allowance=-"
    )
    assert.deepStrictEqual(dropped, [])
    assert.deepStrictEqual(kept.map((line) => line.block), [
      "ANSWER_JOB_CONFIGURED", "ANSWER_JOB_READY", "ANSWER_JOB_UNAVAILABLE", "ANSWER_WRITTEN", "ANSWER_WRITTEN", "ANSWER_REFUSED",
      "ANSWER_OVER_CAP", "ANSWER_DAY_CAP_REACHED", "ANSWER_FAILED", "PROVIDER_CALL", "PROVIDER_CALL"
    ])
    assert.deepInclude(kept[3]!.fields, {
      passage_bytes: 100, passages_cut: 1, passages_stale: 0, passages_over_budget: 0, missing_outcome: "covered", missing_parts: 1,
      parts_covered: 1, parts_foreign: 0, prompt_version: "a2"
    })
    assert.deepInclude(kept[4]!.fields, { missing_outcome: "-", missing_parts: 0, state: "unavailable" })
    assert.deepInclude(kept[2]!.fields, { reason: "server_error", retry_after_ms: 599, purpose: "query" })
    assert.strictEqual(kept[9]!.fields.out_tokens, 150)
    assert.strictEqual(kept[10]!.fields.out_tokens, "-")
    assert.strictEqual(kept[9]!.fields.allowance, "0.0005")
    assert.strictEqual(kept[10]!.fields.allowance, "-")
  })

  // SPEC-105 (AC-10): every line of the graph's and the meaning check's events, as the child writes them, passes the relay with
  // each field, and the new keys clash with no key the sets already held and with none the relay reserves.
  const graphCounters = [
    "assertions", "objects", "seeds_named", "seeds_passage", "objects_visited", "depth", "facts_found", "facts_sent", "facts_no_source",
    "facts_not_allowed", "facts_trashed", "facts_kind_other", "facts_duplicate", "facts_beyond_text", "facts_capped", "facts_withheld",
    "facts_stale_epoch", "facts_name_withheld", "facts_value_withheld", "facts_moment_withheld", "objects_name_withheld", "join_unit", "join_quote", "join_none", "graph_passages",
    "graph_passage_bytes", "graph_ms"
  ]
  const countersLine = (names: ReadonlyArray<string>) => names.map((name, index) => `${name}=${index + 1}`).join(" ")

  it("keeps the graph's and the meaning check's lines with every field (SPEC-105 AC-10)", () => {
    const { kept, dropped } = relay(
      `[graph][GRAPH_CONFIGURED] ${answerOp} graph=configured reason=- schema_version=7`,
      `[graph][GRAPH_CONFIGURED] ${answerOp} graph=schema_mismatch reason=asrt_assertions-quote schema_version=0`,
      `[graph][GRAPH_READ] ${answerOp} graph=used reason=- schema_version=7 ${countersLine(graphCounters.slice(0, 5))} owner_seed=True ` +
        countersLine(graphCounters.slice(5)),
      `[graph][GRAPH_READ] ${answerOp} graph=unreadable reason=normalizer_unloadable schema_version=7 owner_seed=False`,
      `[answer][ANSWER_CHECKED] ${answerOp} check_state=done check_version=c3 checkable=3 missing_checked=true recited=1 cites_dropped=0 passages_in_view=4 input_bytes=900 supported=1 overstated=1 contradicted=0 ` +
        "unsupported=0 unchecked=1 verdicts_ignored=3 check_ms=812 requests=1 cost=0.0004 day_cost=0.0012",
      `[answer][ANSWER_CHECKED] ${answerOp} check_state=daily_cap_reached check_version=c3 checkable=1 supported=0 overstated=0 ` +
        "contradicted=0 unsupported=0 unchecked=1 verdicts_ignored=0 check_ms=0 requests=0 cost=- day_cost=0.003",
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=check ${answerModel.replace("locality=cloud ", "")} host=openrouter.ai ` +
        "upstream=DeepInfra status=200 attempt=1 documents=2 tokens=120 cost=0.0004 elapsed_ms=800 out_tokens=40 allowance=-",
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered",
        ` graph=used facts_sent=3 facts_cited=2 facts_uncited=1 graph_passages=1 graph_passages_cited=1 statements_with_facts=2 ` +
        "removed_fact=1 removed_meaning=2 check_state=done")
    )
    assert.deepStrictEqual(dropped, [])
    assert.deepStrictEqual(kept.map((line) => line.block), [
      "GRAPH_CONFIGURED", "GRAPH_CONFIGURED", "GRAPH_READ", "GRAPH_READ", "ANSWER_CHECKED", "ANSWER_CHECKED", "PROVIDER_CALL", "ANSWER_WRITTEN"
    ])
    assert.deepInclude(kept[0]!.fields, { graph: "configured", reason: "-", schema_version: 7 })
    assert.deepInclude(kept[1]!.fields, { graph: "schema_mismatch", reason: "asrt_assertions-quote", schema_version: 0 })
    for (const [index, name] of graphCounters.entries()) {
      const at = index < 5 ? index + 1 : index - 4
      assert.strictEqual(kept[2]!.fields[name], at, name)
    }
    assert.deepInclude(kept[2]!.fields, { graph: "used", owner_seed: true })
    assert.deepInclude(kept[3]!.fields, { graph: "unreadable", reason: "normalizer_unloadable", owner_seed: false })
    assert.deepInclude(kept[4]!.fields, {
      check_state: "done", check_version: "c3", checkable: 3, missing_checked: true, recited: 1, cites_dropped: 0, passages_in_view: 4, input_bytes: 900, supported: 1, overstated: 1, contradicted: 0, unsupported: 0, unchecked: 1,
      verdicts_ignored: 3, check_ms: 812, requests: 1, cost: "0.0004", day_cost: "0.0012"
    })
    assert.deepInclude(kept[5]!.fields, { check_state: "daily_cap_reached", requests: 0, cost: "-" })
    assert.deepInclude(kept[6]!.fields, { job: "answer", purpose: "check", attempt: 1, status: "200" })
    assert.deepInclude(kept[7]!.fields, {
      graph: "used", facts_sent: 3, facts_cited: 2, facts_uncited: 1, graph_passages: 1, graph_passages_cited: 1, statements_with_facts: 2,
      removed_fact: 1, removed_meaning: 2, check_state: "done"
    })
  })

  it("keeps the marks, the recitation and the per-item verdict lines of the meaning check and only their vocabulary (SPEC-325)", () => {
    const core = `${op} request_id=00000000-0000-4000-8000-000000000002 attempt_id=00000000-0000-4000-8000-000000000003 writer_round=1`
    const { kept, dropped } = relay(
      `[search_trace][ANSWER_MARKED] ${core} candidate=1 marks=quote_not_verbatim,year_inferred,number_not_in_cited,speaker_not_marked years_apart=2`,
      `[search_trace][ANSWER_RECITED] ${core} candidate=1 via=support cites_added=1 cites_dropped=0`,
      `[search_trace][ANSWER_VERDICT] ${core} candidate=1 check_ordinal=1 item=statement verdict=supported reason_code=matches absence=false support_count=2 passages_in_view=5 check_state=done`,
      `[search_trace][ANSWER_VERDICT] ${core} candidate=0 check_ordinal=0 item=missing verdict=supported reason_code=missing_given absence=true support_count=0 passages_in_view=5 check_state=done`,
      `[search_trace][ANSWER_MARKED] ${core} candidate=1 marks=free text here`,
      `[search_trace][ANSWER_VERDICT] ${core} candidate=1 check_ordinal=1 item=statement verdict=supported reason_code=because_I_said_so`,
      `[answer][ANSWER_CHECK_UNAVAILABLE] ${op} purpose=check check_state=timed_out statements_withheld=3 missing_withheld=true`
    )
    assert.deepStrictEqual([kept.map((line) => line.block), dropped],
      [["ANSWER_MARKED", "ANSWER_RECITED", "ANSWER_VERDICT", "ANSWER_VERDICT", "ANSWER_CHECK_UNAVAILABLE"], ["undefined", "undefined"]])
    assert.deepInclude(kept[0]!.fields, { years_apart: 2 })      // SPEC-330: how many years stand beside a day that no cited line puts together
    assert.deepInclude(kept[2]!.fields, { item: "statement", reason_code: "matches", absence: false, support_count: 2, passages_in_view: 5 })
    assert.deepInclude(kept[4]!.fields, { statements_withheld: 3, missing_withheld: true })
  })

  it("relays the lines the module really writes: a verdict, a claim's evidence with its qualifiers, and a statement past s8 (SPEC-325)", () => {
    // Copied from the output of the module's own logger, so a name or form changed on one side only is caught here.
    const { kept, dropped } = relay(
      "[search_trace][ANSWER_VERDICT] operation_id=00000000-0000-4000-8000-000000000001 writer_round=1 request_id=0b1633e8-83fa-48c0-8ba3-4c811d3a052f attempt_id=06091515-09e7-4f84-9bd4-b2264d59abbe candidate=1 check_ordinal=1 item=statement verdict=supported reason_code=matches absence=false support_count=1 passages_in_view=1 check_state=done check_request_id=bbe6c2bc-d5a0-4151-9b8e-9e215a86a500 check_attempt_id=133a6b7a-eaf8-4178-af7e-be87502810e9",
      "[search_trace][ANSWER_VERDICT] operation_id=00000000-0000-4000-8000-000000000001 writer_round=1 request_id=c428d579-e268-4083-8e0a-9d5dcd064771 attempt_id=e1aaf574-d5e3-460b-b523-952a4ed753c5 candidate=1 check_ordinal=1 item=statement verdict=unchecked reason_code=- absence=false support_count=0 passages_in_view=2 check_state=no_time",
      "[answer][CLAIM_EVIDENCE] operation_id=00000000-0000-4000-8000-000000000001 statement_n=1 passage_n=2 fact_n=0 digest=- note_sha256=sha256:" + "a".repeat(64) + " epoch=1 reason=- evidence_kind=note basis=- disposition=review date_basis=- qualifier=false year_qualifier=true",
      "[search_trace][ANSWER_RETAINED] operation_id=00000000-0000-4000-8000-000000000001 writer_round=1 candidate=9 statement_id=s9"
    )
    assert.deepStrictEqual(dropped, [])
    assert.deepStrictEqual(kept.map((line) => line.block), ["ANSWER_VERDICT", "ANSWER_VERDICT", "CLAIM_EVIDENCE", "ANSWER_RETAINED"])
    assert.deepInclude(kept[0]!.fields, { item: "statement", reason_code: "matches", absence: false })
    assert.deepInclude(kept[2]!.fields, { qualifier: false, year_qualifier: true })
    assert.deepInclude(kept[3]!.fields, { statement_id: "s9" })
  })

  it("drops a graph or check line whose field is not of the form (SPEC-105 AC-10)", () => {
    const { kept, dropped } = relay(
      `[graph][GRAPH_READ] ${answerOp} graph=used reason=- schema_version=7 facts_sent=many`,
      `[graph][GRAPH_READ] ${answerOp} graph=Timur_Bekov_has_these_tasks reason=- schema_version=7 facts_sent=1 owner_seed=maybe`,
      `[graph][GRAPH_READ] ${answerOp} graph=used reason=/home/x/graph.sqlite schema_version=7`,
      `[answer][ANSWER_CHECKED] ${answerOp} check_state=has space check_version=c1 checkable=1`,
      `[answer][ANSWER_CHECKED] ${answerOp} check_state=done check_version=c1 checkable=-1`
    )
    assert.lengthOf(kept, 0)
    assert.lengthOf(dropped, 5)
  })

  it("accepts every new key and none of the relay's reserved keys (SPEC-105)", () => {
    const keys = [
      ...graphCounters, "facts_cited", "facts_uncited", "graph_passages_cited", "schema_version", "statements_with_facts", "removed_fact",
      "removed_meaning", "checkable", "supported", "overstated", "contradicted", "unsupported", "unchecked", "verdicts_ignored", "check_ms",
      "graph", "check_state", "check_version", "owner_seed"
    ]
    for (const key of ["timestamp", "importance", "function", "block", "source", "child_timestamp"]) assert.notInclude(keys, key)
    for (const key of keys) {
      const value = key === "owner_seed" ? "True" : key === "graph" || key === "check_state" || key === "check_version" ? "used" : "1"
      assert.notStrictEqual(typeof searchFields(key, value), "symbol", key)
    }
  })

  // SPEC-106 Amendment 7 (AC-26): the shape of the reply an answer's state was judged from passes the relay, field by field, and a
  // value of another form drops the whole line.
  it("keeps the shape of the reply and drops a line whose shape field is not of the form (Amendment 7, AC-26)", () => {
    const none = "missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0"
    const shape = " reply_answerable=true reply_facts_listed=3 reply_cites=4 reply_statement_chars=83 reply_missing_chars=0 reply_error=-"
    const { kept, dropped } = relay(
      written(none, "rejected", shape),
      written(none, "answered", shape.replace("reply_answerable=true", "reply_answerable=False")),
      written(none, "failed", " reply_error=json"),
      written(none, "rejected", shape.replace("reply_cites=4", "reply_cites=-1")),
      written(none, "rejected", shape.replace("reply_answerable=true", "reply_answerable=maybe")),
      written(none, "rejected", shape.replace("reply_error=-", `reply_error=${"e".repeat(65)}`)),
      written(none, "rejected", shape.replace("reply_error=-", "reply_error=")),
      written(none, "rejected", shape.replace("reply_missing_chars=0", "reply_missing_chars=many"))
    )
    assert.deepStrictEqual(kept.map((line) => line.block), ["ANSWER_WRITTEN", "ANSWER_WRITTEN", "ANSWER_WRITTEN"])
    assert.lengthOf(dropped, 5)
    assert.deepInclude(kept[0]!.fields, {
      reply_answerable: true, reply_facts_listed: 3, reply_cites: 4, reply_statement_chars: 83, reply_missing_chars: 0, reply_error: "-"
    })
    assert.strictEqual(kept[1]!.fields.reply_answerable, false)
    assert.deepInclude(kept[2]!.fields, { state: "failed", reply_error: "json" })
    assert.notProperty(kept[2]!.fields, "reply_answerable")
    for (const key of ["reply_answerable", "reply_facts_listed", "reply_cites", "reply_statement_chars", "reply_missing_chars", "reply_error"]) {
      for (const reserved of ["timestamp", "importance", "function", "block", "source", "child_timestamp"]) assert.notStrictEqual(key, reserved)
    }
  })

  // SPEC-106 (AC-15): every new field of the answer's, the graph's and the provider's lines passes the relay, and none of the
  // new keys is one the relay reserves.
  it("keeps every new field of SPEC-106 and drops a text where a code or a count stands (AC-15)", () => {
    const { kept, dropped } = relay(
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "rejected",
        " question_script=latin answer_script=cyrillic graph_decided_by=default"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " question_script=- answer_script=- graph_decided_by=request"),
      `[answer][ANSWER_REFUSED] ${answerOp} reason=daily_cap_reached graph_decided_by=not_decided`,
      `[graph][GRAPH_READ] ${answerOp} graph=used reason=- schema_version=7 facts_found=30 facts_sent=12 facts_not_selected=6 ` +
        "facts_earlier_sent=2 facts_scored=30 facts_below_score=15 select_ms=210 select_cost=0.0001 facts_selected_by=code_timeout seeds_passage=0 depth=1",
      `[graph][GRAPH_READ] ${answerOp} graph=none_found reason=none_selected schema_version=7 facts_selected_by=rerank select_cost=-`,
      `[provider_call][PROVIDER_CALL] ${answerOp} job=rerank purpose=select provider=openrouter model=qwen/qwen3-reranker-8b host=openrouter.ai ` +
        "upstream=- status=timeout attempt=1 documents=30 tokens=- cost=- elapsed_ms=5000"
    )
    assert.deepStrictEqual(dropped, [])
    assert.lengthOf(kept, 6)
    assert.deepInclude(kept[0]!.fields, {
      state: "rejected", question_script: "latin", answer_script: "cyrillic", graph_decided_by: "default", prompt_version: "a2"
    })
    assert.deepInclude(kept[1]!.fields, { question_script: "-", answer_script: "-", graph_decided_by: "request" })
    assert.deepInclude(kept[2]!.fields, { graph_decided_by: "not_decided" })
    assert.deepInclude(kept[3]!.fields, {
      facts_not_selected: 6, facts_earlier_sent: 2, facts_scored: 30, facts_below_score: 15, select_ms: 210, select_cost: "0.0001",
      facts_selected_by: "code_timeout", seeds_passage: 0, depth: 1
    })
    assert.deepInclude(kept[4]!.fields, { reason: "none_selected", facts_selected_by: "rerank", select_cost: "-" })
    assert.deepInclude(kept[5]!.fields, { job: "rerank", purpose: "select", status: "timeout" })
    // The retry's fields on the answer's lines and its provider call.
    const retry = relay(
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " retried=1 retry_skipped=- retry_result=answered retry_ms=830"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "rejected", " retried=0 retry_skipped=no_time retry_result=-"),
      `[answer][ANSWER_REFUSED] ${answerOp} reason=daily_cap_reached retried=0 retry_skipped=daily_cap retry_result=-`,
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=retry ${answerModel.replace("locality=cloud ", "")} host=openrouter.ai ` +
        "upstream=- status=200 attempt=1 documents=2 tokens=120 cost=0.0008 elapsed_ms=900 out_tokens=150 allowance=-"
    )
    assert.deepStrictEqual(retry.dropped, [])
    assert.lengthOf(retry.kept, 4)
    assert.deepInclude(retry.kept[0]!.fields, { retried: 1, retry_skipped: "-", retry_result: "answered", retry_ms: 830 })
    assert.deepInclude(retry.kept[1]!.fields, { retried: 0, retry_skipped: "no_time", retry_result: "-" })
    assert.deepInclude(retry.kept[2]!.fields, { retried: 0, retry_skipped: "daily_cap" })
    assert.deepInclude(retry.kept[3]!.fields, { purpose: "retry", job: "answer" })
    // Amendment 3 and 4: the flags, the held job's reason and the reply's size and end.
    const more = relay(
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " other_script=True answerable_overruled=False"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "unavailable", " held_by=bad_answer").replace("reason=-", "reason=job_held"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "failed").replace("reason=-", "reason=answer_cut"),
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=query ${answerModel.replace("locality=cloud ", "")} host=openrouter.ai ` +
        "upstream=- status=200 attempt=1 documents=2 tokens=120 cost=0.0008 elapsed_ms=900 out_tokens=1200 allowance=- finish_reason=length reply_bytes=4096"
    )
    assert.deepStrictEqual(more.dropped, [])
    assert.lengthOf(more.kept, 4)
    assert.deepInclude(more.kept[0]!.fields, { other_script: true, answerable_overruled: false })
    assert.deepInclude(more.kept[1]!.fields, { reason: "job_held", held_by: "bad_answer", state: "unavailable" })
    assert.deepInclude(more.kept[2]!.fields, { reason: "answer_cut", state: "failed" })
    assert.deepInclude(more.kept[3]!.fields, { finish_reason: "length", reply_bytes: 4096, out_tokens: 1200 })
    // A call with no 200 body (a timeout, an unreachable provider, a 401, a 429, a 5xx, a hedge's loser) has `-` for these.
    const failedCalls = relay(
      ...["timeout", "unreachable", "401", "429", "500", "abandoned"].map((status) =>
        `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=query ${answerModel.replace("locality=cloud ", "")} host=openrouter.ai ` +
        `upstream=- status=${status} attempt=1 documents=2 tokens=- cost=- elapsed_ms=900 out_tokens=- allowance=- finish_reason=- reply_bytes=-`),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "unavailable", " held_by=- finish_reason=-").replace("reason=-", "reason=job_held")
    )
    assert.deepStrictEqual(failedCalls.dropped, [])
    assert.lengthOf(failedCalls.kept, 7)
    assert.deepInclude(failedCalls.kept[0]!.fields, { status: "timeout", reply_bytes: "-", finish_reason: "-", out_tokens: "-" })
    // The prompt's size and the part of it the provider's cache held: digits, or `-` where the call had no figure.
    const cached = relay(
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=query ${answerModel.replace("locality=cloud ", "")} host=openrouter.ai ` +
        "upstream=- status=200 attempt=1 documents=2 tokens=120 cost=0.0008 elapsed_ms=900 out_tokens=150 allowance=- cached_tokens=900 in_tokens=1500",
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=query ${answerModel.replace("locality=cloud ", "")} host=openrouter.ai ` +
        "upstream=- status=timeout attempt=1 documents=2 tokens=- cost=- elapsed_ms=900 out_tokens=- allowance=- cached_tokens=- in_tokens=-",
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=query provider=p model=m cached_tokens=many in_tokens=-3`
    )
    assert.lengthOf(cached.kept, 2)
    assert.lengthOf(cached.dropped, 1)
    assert.deepInclude(cached.kept[0]!.fields, { cached_tokens: 900, in_tokens: 1500 })
    assert.deepInclude(cached.kept[1]!.fields, { cached_tokens: "-", in_tokens: "-" })
    const moreText = relay(
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " other_script=maybe"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " held_by=the model failed"),
      `[provider_call][PROVIDER_CALL] ${answerOp} job=answer purpose=query provider=p model=m finish_reason=cut off reply_bytes=big`
    )
    assert.lengthOf(moreText.kept, 0)
    assert.lengthOf(moreText.dropped, 3)
    const retryText = relay(
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " retried=once"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " retry_skipped=the question had these words"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " retry_result=a/b"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " retry_ms=slow")
    )
    assert.lengthOf(retryText.kept, 0)
    assert.lengthOf(retryText.dropped, 4)
    const text = relay(
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " question_script=Latin_with_words_of_the_question_x_y_z_1_2_3_4_5_6_7_8_9_0_a_b_c_d_e_f_g"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " select_cost=twelve_dollars"),
      written("missing_outcome=- missing_parts=0 parts_covered=0 parts_foreign=0", "answered", " select_ms=slow"),
      `[graph][GRAPH_READ] ${answerOp} graph=used reason=- facts_not_selected=-1`,
      `[graph][GRAPH_READ] ${answerOp} graph=used reason=- facts_selected_by=has space`
    )
    assert.lengthOf(text.kept, 0)
    assert.lengthOf(text.dropped, 5)
    const keys = [
      "question_script", "answer_script", "graph_decided_by", "facts_selected_by", "retried", "retry_skipped", "retry_result", "retry_ms", "facts_not_selected", "facts_earlier_sent",
      "facts_scored", "facts_below_score", "select_ms", "select_cost"
    ]
    for (const key of ["timestamp", "importance", "function", "block", "source", "child_timestamp"]) assert.notInclude(keys, key)
    for (const key of keys) {
      const value = /_(?:ms|selected|scored|score|sent)$|^retried$/.test(key) ? "1" : key.endsWith("_cost") ? "0.0001" : "latin"
      assert.notStrictEqual(typeof searchFields(key, value), "symbol", key)
    }
  })

  it("drops an answer line whose missing outcome or count is not of the form", () => {
    const { kept, dropped } = relay(
      written("missing_outcome=a_missing_sentence_of_words_that_is_not_a_code_at_all_and_much_too_long_to_be_one_of_the_outcomes_x_y_z_1 missing_parts=0 parts_covered=0 parts_foreign=0"),
      written("missing_outcome=none missing_parts=many parts_covered=0 parts_foreign=0")
    )
    assert.lengthOf(kept, 0)
    assert.lengthOf(dropped, 2)
  })

  it("keeps a query's answer with the rerank call's count and digests, and drops a malformed digest", () => {
    const answered = (fields: string) =>
      `[search][QUERY_ANSWERED] ${op} query_chars=21 query_terms=3 allowed_contents=3 words=4 exact=0 vector=0 notes=2 units=2 ` +
      `elapsed_ms=15 vectors=used vector_ms=4 embed_ms=7 embed_requests=1 reranker=used reranked=1 rerank_ms=8 rerank_requests=1 ${fields} cost=-`
    const digest = "0123456789abcdef".repeat(4)
    const { kept, dropped } = relay(
      answered(`rerank_documents=20 rerank_digest=${digest} rerank_score_digest=${digest}`),
      answered("rerank_documents=0 rerank_digest=- rerank_score_digest=-"),
      answered(`rerank_documents=2 rerank_digest=sha256:${digest} rerank_score_digest=-`),
      answered(`rerank_documents=2 rerank_digest=${digest.toUpperCase()} rerank_score_digest=-`),
      answered(`rerank_documents=-1 rerank_digest=${digest} rerank_score_digest=-`)
    )
    assert.strictEqual(kept.length, 2)
    assert.strictEqual(dropped.length, 3)
    assert.deepInclude(kept[0]!.fields, { rerank_documents: 20, rerank_digest: digest, rerank_score_digest: digest })
    assert.deepInclude(kept[1]!.fields, { rerank_documents: 0, rerank_digest: "-", rerank_score_digest: "-" })
  })

  it("keeps a query's answer with the rerank candidates' notes, the reserved units and the units beyond the per-note cap", () => {
    const answered = (fields: string) =>
      `[search][QUERY_ANSWERED] ${op} query_chars=21 query_terms=3 allowed_contents=3 words=4 exact=0 vector=0 notes=2 units=2 ` +
      `elapsed_ms=15 vectors=used vector_ms=4 embed_ms=7 embed_requests=1 reranker=used reranked=1 rerank_ms=8 rerank_requests=1 ${fields} cost=-`
    const { kept, dropped } = relay(
      answered("rerank_documents=20 rerank_notes=7 rerank_reserved=3 beyond_cap=2"),
      answered("rerank_documents=0 rerank_notes=0 rerank_reserved=0 beyond_cap=0"),
      answered("rerank_documents=20 rerank_notes=-1 rerank_reserved=3 beyond_cap=2"),
      answered("rerank_documents=20 rerank_notes=7 rerank_reserved=3 beyond_cap=two"),
      answered("rerank_documents=20 rerank_notes=7 rerank_reserved=three beyond_cap=2")
    )
    assert.strictEqual(kept.length, 2)
    assert.strictEqual(dropped.length, 3)
    assert.deepInclude(kept[0]!.fields, { rerank_notes: 7, rerank_reserved: 3, beyond_cap: 2 })
    assert.deepInclude(kept[1]!.fields, { rerank_notes: 0, rerank_reserved: 0, beyond_cap: 0 })
  })

  it("relays the embed job's pin check and the query's upstream (SPEC-120), and drops a malformed field of them", () => {
    const answered = (fields: string) =>
      `[search][QUERY_ANSWERED] ${op} query_chars=21 query_terms=3 allowed_contents=3 words=4 exact=0 vector=0 notes=2 units=2 ` +
      `elapsed_ms=15 vectors=used vectors_upstream=${fields} vector_ms=4 embed_ms=7 embed_requests=1 reranker=used reranked=1 rerank_ms=8 rerank_requests=1 cost=-`
    const { kept, dropped } = relay(
      `[embed_upstream][EMBED_UNPINNED] ${op} provider=openrouter model=qwen/qwen3-embedding-8b routing=several_upstreams`,
      `[embed_upstream][EMBED_UPSTREAM_MISMATCH] ${op} provider=openrouter model=qwen/qwen3-embedding-8b configured_upstream=deepinfra_us index_upstream=unknown index_vectors=1311`,
      `[embed_upstream][EMBED_UPSTREAM_MISMATCH] ${op} provider=openrouter model=qwen/qwen3-embedding-8b configured_upstream=unpinned index_upstream=deepinfra index_vectors=2`,
      answered("mismatch"),
      answered("-"),
      `[embed_upstream][EMBED_UPSTREAM_MISMATCH] ${op} provider=openrouter model=qwen/qwen3-embedding-8b configured_upstream=deepinfra/us index_upstream=unknown index_vectors=1`,
      `[embed_upstream][EMBED_UPSTREAM_MISMATCH] ${op} provider=openrouter model=qwen/qwen3-embedding-8b configured_upstream=deepinfra index_upstream=unknown index_vectors=many`,
      `[embed_upstream][EMBED_UNPINNED] ${op} provider=openrouter model=qwen/qwen3-embedding-8b routing=a_reason_that_is_much_too_long_to_be_one_of_the_three_words_of_the_pin_check_x_y_z`
    )
    assert.strictEqual(kept.length, 5)
    assert.strictEqual(dropped.length, 3)
    assert.deepInclude(kept[0]!.fields, { routing: "several_upstreams", provider: "openrouter" })
    assert.deepInclude(kept[1]!.fields, { configured_upstream: "deepinfra_us", index_upstream: "unknown", index_vectors: 1311 })
    assert.deepInclude(kept[2]!.fields, { configured_upstream: "unpinned", index_upstream: "deepinfra", index_vectors: 2 })
    assert.deepInclude(kept[3]!.fields, { vectors_upstream: "mismatch" })
    assert.deepInclude(kept[4]!.fields, { vectors_upstream: "-" })
  })

  it("keeps a query's answer with a long summed cost, and a vectors fill with its cost", () => {
    const { kept, dropped } = relay(
      `[search][QUERY_ANSWERED] ${op} query_chars=21 query_terms=3 allowed_contents=0 words=4 exact=0 vector=20 notes=5 units=9 ` +
        "elapsed_ms=1500 vectors=used vector_ms=40 embed_ms=700 embed_requests=2 reranker=used reranked=20 rerank_ms=800 " +
        "rerank_requests=1 cost=0.0032004800000000003",
      `[fill_vectors][VECTORS_FILLED] ${op} count=16 pending=0 elapsed_ms=2100 per_second=7.619 requests=1 retries=0 cost=1e-06`,
      `[fill_vectors][VECTORS_FILLED] ${op} count=16 pending=0 elapsed_ms=2100 per_second=7.619 requests=1 retries=0 cost=-`
    )
    assert.deepStrictEqual(dropped, [])
    assert.strictEqual(kept[0]!.fields.cost, "0.0032004800000000003")
    assert.deepInclude(kept[0]!.fields, { embed_requests: 2, rerank_requests: 1, reranked: 20, vectors: "used" })
    assert.deepInclude(kept[1]!.fields, { count: 16, requests: 1, cost: "1e-06" })
    assert.strictEqual(kept[2]!.fields.cost, "-")
  })

  it("still drops a cost or a model that is not what the child writes", () => {
    const { kept, dropped } = relay(
      call("upstream=- status=200 attempt=1 documents=1 tokens=1 cost=0.00000000000000000000000001 elapsed_ms=1"),
      call("upstream=- status=200 attempt=1 documents=1 tokens=abc cost=- elapsed_ms=1"),
      call("upstream=- status=200 attempt=1 documents=1 tokens=1 cost=- elapsed_ms=1").replace("qwen/qwen3-embedding-8b:nitro", "https://x.example/m")
    )
    assert.deepStrictEqual(kept, [])
    assert.lengthOf(dropped, 3)
  })
})

// ---- SPEC-324, C3a, test 25: search keeps its index while the pipeline is away ------------------------------------------
// The real `kos-search prepare` and `serve` on a temporary index; only the pipeline's view and the embedder are doubles.

const A = "00000000-0000-4000-8000-0000000000a1"
const B = "00000000-0000-4000-8000-0000000000b2"
const textOf = (word: string) => `# Inspection ${word}\n\nThe ${word} bracket on the north quay holds under load.\n`

const settled = (embedder: { asked: Array<string> }, data: string) => Effect.gen(function*() {
  let last = -1
  let still = 0
  yield* eventually(Effect.gen(function*() {
    yield* Effect.sleep("250 millis")
    still = embedder.asked.length === last ? still + 1 : 0
    last = embedder.asked.length
    return still >= 3 && (readIndex(data)?.vectors ?? 0) > 0
  }))
})

/** Fills the index under `fake` (two notes) through a first start, waits for the vectors, stops. Gives the folder, the embedder and the index. */
const firstStart = Effect.fnUntraced(function*(fake: PipelineFake) {
  const fs = yield* FileSystem.FileSystem
  const embedder = yield* startEmbedder()
  const root = yield* fs.makeTempDirectoryScoped()
  fake.publisherId = A
  writeNote(fake, idOf("a"), textOf("first"))
  writeNote(fake, idOf("b"), textOf("draft"))
  writeNote(fake, idOf("d"), textOf("fourth"))
  writeNote(fake, idOf("b"), textOf("second"))             // `b` is written again: its number is 4, `a`'s is 1, `d`'s is 3
  yield* Effect.scoped(Effect.gen(function*() {
    const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
    yield* h.complete
    yield* settled(embedder, h.root + "/data")
  }))
  const index = readIndex(root + "/data")!
  assert.deepStrictEqual(index.notes.map((note) => [note.content_id, note.publication_seq]), [[idOf("a"), 1], [idOf("b"), 4], [idOf("d"), 3]])
  assert.strictEqual(index.publisher, A)
  return { root, embedder, index }
})

const reasons = (lines: Array<Line>) => lines.filter((line) => line.block === "INDEX_PREPARED").map((line) => `${line.action}:${line.reason ?? "-"}`)
const wrote = (lines: Array<Line>) => lines.filter((line) => ["NOTE_INDEXED", "NOTE_EPOCH_UPDATED", "NOTE_PUBLICATION", "NOTE_REMOVED"].includes(line.block))

describe("search keeps its index while the pipeline is away (C3a)", () => {
  it.live("25a: a start with the pipeline down keeps the index, sends and removes nothing, and finds the note", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder, index } = yield* firstStart(fake)
      const asked = embedder.asked.length
      fake.availability = { state: "down", reason: "repeating_failure" }
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        yield* h.file(idOf("a"))
        yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
        yield* Effect.sleep("1500 millis")           // the step loop has had its turns
        assert.deepStrictEqual(readIndex(root + "/data"), index)
        assert.deepStrictEqual(reasons(h.lines), ["opened:-"])
        assert.strictEqual(embedder.asked.length, asked)
        assert.lengthOf(wrote(h.lines), 0)
        // The note is found by a real search request, from the index it has.
        const found = yield* eventually(Effect.gen(function*() {
          const answer = yield* h.search.query("op-found", { query: "first bracket quay", limit: 10, unitsPerNote: 3, versions: "current", filters: {} }).pipe(Effect.result)
          return answer._tag === "Success" && JSON.stringify(answer.success).includes(idOf("a"))
        }))
        assert.isDefined(found)
        // What the page says meanwhile: waiting for the pipeline (the function of the status, over what is observed here).
        const observed = (pipelinePhase: string, pipelineDisabled = false) => searchStateOf({
          stopped: false, pipelineDisabled, pipelinePhase, searchState: "ready", indexQueue: { reason: null, count: 0 }, vectorsWaiting: false
        }).state
        assert.strictEqual(observed(fake.availability.state), "waiting_for_pipeline")
        assert.strictEqual(observed(fake.availability.state, true), "pipeline_disabled")
      }))
    })), 120_000)

  it.live("25b: the pipeline comes back with the same ID: nothing is computed again, and only the note that changed is sent", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder, index } = yield* firstStart(fake)
      const asked = embedder.asked.length
      fake.availability = { state: "down", reason: "repeating_failure" }
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
        yield* Effect.sleep("500 millis")
        writeNote(fake, idOf("b"), textOf("changed"), 1)                   // meanwhile
        fake.availability = { state: "ready" }
        yield* h.complete
        yield* settled(embedder, root + "/data")
        const after = readIndex(root + "/data")!
        assert.strictEqual(after.publisher, A)
        assert.strictEqual(after.notes.find((note) => note.content_id === idOf("a"))!.note_content_id,
          index.notes.find((note) => note.content_id === idOf("a"))!.note_content_id)
        assert.notStrictEqual(after.notes.find((note) => note.content_id === idOf("b"))!.note_content_id,
          index.notes.find((note) => note.content_id === idOf("b"))!.note_content_id)
        const again = embedder.asked.slice(asked)
        assert.isAbove(again.length, 0)
        assert.isTrue(again.every((text) => !text.includes("first")), "no vector of the unchanged note is computed again")
        assert.isTrue(again.some((text) => text.includes("changed")))
        assert.deepStrictEqual(reasons(h.lines).filter((reason) => reason.startsWith("emptied")), [])
      }))
    })), 120_000)

  it.live("25c: ready with another ID: emptied, and only its notes are found; ready with none: as on the present code", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder } = yield* firstStart(fake)
      fake.publisherId = B
      fake.rows.length = 0
      fake.notes.clear()
      fake.events.length = 0
      writeNote(fake, idOf("c"), textOf("third"))
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        yield* h.complete
        yield* settled(embedder, root + "/data")
        const after = readIndex(root + "/data")!
        assert.strictEqual(after.publisher, B)
        assert.deepStrictEqual(after.notes.map((note) => note.content_id), [idOf("c")])
      }))
    })), 120_000)

  it.live("25d: one failed request for the ID with a ready pipeline keeps the index; so does a pipeline still starting beyond the wait", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder, index } = yield* firstStart(fake)
      const asked = embedder.asked.length
      fake.publisherFailsLeft = 1
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        yield* h.complete                                              // the next request for the ID answers: prepared again with it
        yield* settled(embedder, root + "/data")
        assert.deepStrictEqual(readIndex(root + "/data")!.notes, index.notes)
        assert.strictEqual(embedder.asked.length, asked)
        assert.deepStrictEqual(reasons(h.lines).filter((reason) => reason.startsWith("emptied")), [])
      }))
      fake.availability = { state: "starting" }
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url }, pipelineWaitMs: 300 })
        yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
        yield* Effect.sleep("1000 millis")
        assert.deepStrictEqual(readIndex(root + "/data")!.notes, index.notes)
        assert.strictEqual(embedder.asked.length, asked)
      }))
    })), 180_000)

  it.live("25e: the same ID with older numbers (a store put back alone): only the store's texts are found after the comparison", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder } = yield* firstStart(fake)
      // The store put back from a copy: the same ID. `a` has the number the index holds, with another text; `b` a lower number (2, the index
      // holds 4) and an older text; `d` is not in it any more.
      fake.rows.length = 0
      fake.notes.clear()
      fake.events.length = 0
      writeNote(fake, idOf("a"), textOf("older-a"))
      writeNote(fake, idOf("b"), textOf("older-b"))
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        yield* h.complete
        yield* settled(embedder, root + "/data")
        const after = readIndex(root + "/data")!
        assert.strictEqual(after.publisher, A)
        assert.deepStrictEqual(after.notes.map((note) => [note.content_id, note.note_content_id, note.publication_seq]), [
          [idOf("a"), `sha256:${sha(textOf("older-a"))}`, 1], [idOf("b"), `sha256:${sha(textOf("older-b"))}`, 2]
        ])
        assert.isTrue(embedder.asked.some((text) => text.includes("older-b")))
      }))
    })), 120_000)

  it.live("25f: a file in the trash during the outage stays hidden; an index of another version is emptied also with an unknown ID", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder, index } = yield* firstStart(fake)
      fake.availability = { state: "down", reason: "repeating_failure" }
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        const a = yield* h.file(idOf("a"))
        yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
        yield* h.copy.run(Objects.trash({ id: a.id }))
        yield* eventually(Effect.sync(() => readIndex(root + "/data")?.trashed.includes(idOf("a")) === true))
        assert.deepStrictEqual(readIndex(root + "/data")!.notes, index.notes)           // kept, and marked as in the trash
        const found = yield* h.search.query("op-trash", { query: "first bracket quay", limit: 10, unitsPerNote: 3, versions: "current", filters: {} })
        assert.notInclude(JSON.stringify(found), idOf("a"))
      }))
      // Another version of the index: emptied whatever the pipeline's ID.
      const db = new DatabaseSync(readdirSync(root + "/data", { recursive: true, withFileTypes: true })
        .filter((entry) => entry.isFile() && entry.name === "index.sqlite3").map((entry) => join(entry.parentPath, entry.name))[0]!)
      db.prepare("UPDATE meta SET value = '0' WHERE key = 'index_version'").run()
      db.close()
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
        yield* Effect.sleep("500 millis")
        assert.deepStrictEqual(readIndex(root + "/data")!.notes, [])
      }))
    })), 180_000)

  it.live("a removal that fails keeps the note in the queue and is tried again: the note is removed, then sent", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      fake.publisherId = A
      const h = yield* harness({ fake, maxNoteRequestBytes: 8_000, retryMs: 60 })
      const target = `/v1/notes/${encodeURIComponent(idOf("a"))}`
      // The index holds this note from a later position (a store put back from a copy); the removal is refused once.
      h.child.notes.set(idOf("a"), { noteContentId: `sha256:${sha(textOf("later"))}`, epoch: 1, markdown: textOf("later"),
        publication: { publisher_id: A, seq: 9 } } as any)
      h.child.fail.set(target, 503)
      writeNote(fake, idOf("a"), textOf("older"))
      yield* h.wait(() => h.child.requests.some((call) => call.method === "DELETE" && call.path === target))
      yield* Effect.sleep("300 millis")
      assert.strictEqual(h.child.notes.get(idOf("a"))!.markdown, textOf("later"))      // neither removed nor sent while it fails
      h.child.fail.delete(target)
      yield* h.wait(() => h.child.notes.get(idOf("a"))?.markdown === textOf("older"))
      assert.strictEqual(h.child.notes.get(idOf("a"))!.publication?.seq, 1)
    })), 60_000)

  it.live("25c: ready with none: the index is emptied of another stream's notes, as on the present code", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder } = yield* firstStart(fake)
      delete fake.publisherId
      fake.rows.length = 0
      fake.notes.clear()
      fake.events.length = 0
      writeNote(fake, idOf("c"), textOf("third"))
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        yield* h.complete
        assert.include(reasons(h.lines), "emptied:publisher_changed")
        assert.deepStrictEqual(readIndex(root + "/data")!.notes.map((note) => note.content_id), [idOf("c")])
      }))
    })), 120_000)

  it.live("25d: search killed during the outage starts again and keeps the index; the pipeline switched off keeps it too", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder, index } = yield* firstStart(fake)
      const asked = embedder.asked.length
      fake.availability = { state: "down", reason: "repeating_failure" }
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url } })
        yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
        const serving = execFileSync("pgrep", ["-f", `kos-search serve --index .*${root.split("/").at(-1)}`]).toString().trim().split("\n").map(Number)
        for (const pid of serving) process.kill(pid, "SIGKILL")             // only the children of this test: their command line names its folder
        yield* eventually(Effect.sync(() => reasons(h.lines).length >= 2))
        yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
        assert.deepStrictEqual(reasons(h.lines), ["opened:-", "opened:-"])
        assert.deepStrictEqual(readIndex(root + "/data"), index)
        assert.strictEqual(embedder.asked.length, asked)
      }))
      fake.availability = { state: "down", reason: "disabled" }
      yield* Effect.scoped(Effect.gen(function*() {
        const h = yield* harness({ fake, root, real: { embedUrl: embedder.url }, env: { PIPELINE_DISABLED: "true" } })
        yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
        yield* Effect.sleep("800 millis")
        assert.deepStrictEqual(reasons(h.lines), ["opened:-"])
        assert.deepStrictEqual(readIndex(root + "/data"), index)
      }))
    })), 180_000)

  it.live("a failed capabilities call is not known, not none: the index is kept, with the pipeline down or ready (review M1)", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      const { root, embedder, index } = yield* firstStart(fake)
      const asked = embedder.asked.length
      for (const availability of [{ state: "down", reason: "repeating_failure" }, { state: "ready" }] as const) {
        fake.availability = availability
        yield* Effect.scoped(Effect.gen(function*() {
          const h = yield* harness({ fake, root, real: { embedUrl: embedder.url, capabilitiesFail: true } })
          yield* eventually(h.search.state.pipe(Effect.map((state) => state.state === "ready")))
          yield* Effect.sleep("1500 millis")
          assert.notInclude(reasons(h.lines), "emptied:publisher_changed")
          assert.deepStrictEqual(readIndex(root + "/data"), index)
          assert.strictEqual(embedder.asked.length, asked)
        }))
      }
    })), 180_000)

  it.live("a note whose read failed during the comparison is checked again when it is retried (review M2)", () =>
    live(Effect.gen(function*() {
      const fake = pipeline()
      fake.publisherId = A
      writeNote(fake, idOf("a"), textOf("older"))
      fake.noteFail = new NoteUnavailable({ reason: "pipeline_unavailable", retryable: true } as any)
      const h = yield* harness({ fake, maxNoteRequestBytes: 8_000, retryMs: 60 })
      h.child.notes.set(idOf("a"), { noteContentId: `sha256:${sha(textOf("later"))}`, epoch: 1, markdown: textOf("later"),
        publication: { publisher_id: A, seq: 9 } } as any)
      yield* Effect.sleep("500 millis")
      assert.strictEqual(h.child.notes.get(idOf("a"))!.markdown, textOf("later"))
      fake.noteFail = undefined
      yield* h.wait(() => h.child.notes.get(idOf("a"))?.markdown === textOf("older"))
    })), 60_000)
})
