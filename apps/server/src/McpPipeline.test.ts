// The two MCP tools that read the pipeline, `processing` and `read_note`, spoken to over the MCP endpoint as
// Mcp.test.ts does: the server's copy of the Lake holds files made by the file operations, the pipeline is a
// fake view as in ProcessingRoutes.test.ts, the clock is a test clock, and the log is captured. The web app's route
// runs on the same fake and clock, so the tools are compared with it line by line.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { events } from "@knowledge-os/lake/Schema"
import { commit, remote } from "@knowledge-os/lake/testing"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Clock, ConfigProvider, Deferred, Effect, FileSystem, Fiber, Layer, type Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { TestClock } from "effect/testing"
import { createHash } from "node:crypto"
import { mkdirSync } from "node:fs"
import { join } from "node:path"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { EnrichAgain, ledgerFile } from "./EnrichAgain.ts"
import { McpRoutes } from "./Mcp.ts"
import { decodePage } from "./ModelConfigCheck.ts"
import { ModelsPageCheck, type ModelsPageState } from "./Pipeline.ts"
import { idleGraph } from "./GraphInboxFake.ts"
import {
  type Availability,
  InvalidRequest,
  NoteUnavailable,
  ReprocessRefused,
  type NoteRead,
  PipelineView,
  type ServiceView,
  type VersionView
} from "./PipelineView.ts"
import { ProcessingRoutes } from "./ProcessingRoutes.ts"
import { states } from "./ProcessingState.ts"
import { freshHistory, serverCopy } from "./testing.ts"

const idOf = (letter: string) => `sha256:${letter.repeat(64)}`
const sha = (text: string) => createHash("sha256").update(text, "utf8").digest("hex")
const missing = "00000000-0000-0000-0000-000000000000"

// What the fake pipeline says; a test changes it between calls.
type Fake = {
  availability: Availability
  views: Record<string, VersionView["handOff"] | Omit<VersionView, "contentId">>
  note: (contentId: string) => Effect.Effect<NoteRead, NoteUnavailable>
  states: ((versions: ReadonlyArray<{ readonly fileId: string; readonly contentId: string }>) => Effect.Effect<any, InvalidRequest>) | undefined
  // The view's `reprocess`, which `enrich_again` reaches through EnrichAgain (SPEC-114); every call is recorded.
  reprocess: (contentId: string, step: "full" | "describe") => ReturnType<PipelineView["Service"]["reprocess"]>
  reprocessed: Array<[string, string]>
}
const fake = (): Fake => ({
  availability: { state: "ready" },
  views: {},
  note: () => Effect.succeed({ found: false }),
  states: undefined,
  reprocess: (contentId) => Effect.succeed({ contentId, step: "describe", baseline: 2, epoch: 5 }),
  reprocessed: []
})

const given: VersionView["handOff"] = { kind: "given" }
const unknownService: ServiceView = { known: false }
const known = (over: Partial<Extract<ServiceView, { known: true }>> = {}): Extract<ServiceView, { known: true }> => ({
  known: true,
  itemId: "item-1",
  epoch: 1,
  kind: "text",
  final: false,
  state: "waiting",
  stage: "convert",
  reason: "",
  convert: { state: "waiting" },
  describe: { state: "waiting" },
  note: null,
  running: null,
  ...over
})

const withService = (service: ServiceView, over: Partial<VersionView> = {}) => ({ handOff: given, service, ...over })

const noteRead = (markdown: string, over: Partial<Extract<NoteRead, { found: true }>> = {}): NoteRead => ({
  found: true,
  epoch: 1,
  final: true,
  sha256: sha(markdown),
  markdown,
  describe: { state: "skipped", reason: "model_not_configured" },
  ...over
})

type Line = Record<string, any>

// One MCP client on a server with the fake pipeline, the route beside it on the same fake and clock, and the
// McpPipeline log lines captured for the length of the test.
// SPEC-114: the endpoint with `enrich_again`, over the agents' setting as the latest models check says it.
type Enrich = { readonly page: ModelsPageState; readonly dataDir?: string }
const enrichOn = (limit = 2): ModelsPageState =>
  ({ kind: "read", check: decodePage({ jobs: [{ job: "harness_generate", mcp_enrich_again: true, mcp_spend_per_day: limit }] }), at: new Date(0) })
const enrichOff: ModelsPageState = { kind: "read", check: decodePage({ jobs: [] }), at: new Date(0) }

const harness = Effect.fnUntraced(function*(pipeline: Fake, enrich?: Enrich) {
  const fs = yield* FileSystem.FileSystem
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const clock = yield* TestClock.make()
  const view = Layer.mock(PipelineView)({
    availability: Effect.sync(() => pipeline.availability),
    states: (versions) =>
      pipeline.states !== undefined
        ? pipeline.states(versions)
        : Effect.sync(() => ({
          availability: pipeline.availability,
          versions: versions.map((version): VersionView => {
            const set = pipeline.views[version.contentId]
            return set === undefined
              ? { contentId: version.contentId, handOff: { kind: "unknown_version" } }
              : "handOff" in set ? { ...set, contentId: version.contentId } : { contentId: version.contentId, handOff: set }
          })
        })),
    note: (contentId) => pipeline.note(contentId),
    reprocess: (contentId, step) => {
      pipeline.reprocessed.push([contentId, step])
      return pipeline.reprocess(contentId, step)
    }
  })
  const dataDir = enrich?.dataDir ?? (yield* fs.makeTempDirectoryScoped())
  const again = enrich === undefined ? [] : [
    EnrichAgain.layer.pipe(Layer.provide([
      Layer.succeedContext(copy.context), view,
      Layer.succeed(ModelsPageCheck, ModelsPageCheck.of({ latest: Effect.succeed(enrich.page) })),
      Layer.succeed(Clock.Clock, clock), ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: dataDir })), NodeServices.layer
    ]))
  ]
  const blobs = BlobStore.layer(yield* fs.makeTempDirectoryScoped()).pipe(Layer.provide(NodeServices.layer))
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        McpRoutes.pipe(Layer.provide([
          Layer.succeedContext(copy.context),
          blobs,
          view,
          Layer.succeed(Clock.Clock, clock),
          idleGraph,
          HttpServer.layerServices,
          NodeServices.layer,
          ...again
        ])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  const route = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        ProcessingRoutes.pipe(Layer.provide([
          Layer.succeedContext(copy.context),
          view,
          Layer.succeed(Clock.Clock, clock),
          ConfigProvider.layer(ConfigProvider.fromUnknown({})),
          NodeHttpServer.layerHttpServices
        ])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )

  // The log, whatever the function: only McpPipeline's lines are kept.
  const lines: Array<Line> = []
  const enrichLines: Array<Line> = []
  yield* Effect.acquireRelease(
    Effect.sync(() =>
      vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const text of String(chunk).split("\n")) {
          if (text === "") continue
          try {
            const record = JSON.parse(text)
            if (record.function === "McpPipeline") lines.push(record)
            if (record.function === "EnrichAgain") enrichLines.push(record)
          } catch {
            // Not one of ours.
          }
        }
        return true
      })
    ),
    (spy) => Effect.sync(() => spy.mockRestore())
  )

  let nextId = 1
  const post = (message: object, session?: string) =>
    Effect.promise(() =>
      handler(
        new Request("http://127.0.0.1/mcp", {
          method: "POST",
          headers: {
            "host": "127.0.0.1:8100",
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-06-18",
            ...(session === undefined ? {} : { "mcp-session-id": session })
          },
          body: JSON.stringify({ jsonrpc: "2.0", ...message })
        })
      )
    )
  // A session of its own.
  const open = Effect.gen(function*() {
    const initialized = yield* post({
      id: nextId++,
      method: "initialize",
      params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test-agent", version: "1" } }
    })
    const session = initialized.headers.get("mcp-session-id") ?? undefined
    yield* post({ method: "notifications/initialized" }, session)
    return session
  })
  const session = yield* open

  // The whole JSON-RPC answer of a tool call.
  const rpc = (name: string, args: object, on = session) =>
    post({ id: nextId++, method: "tools/call", params: { name, arguments: args } }, on).pipe(
      Effect.flatMap((response) => Effect.promise(() => response.json() as Promise<any>))
    )
  // A call that reaches the tool, with its result.
  const call = Effect.fnUntraced(function*(name: string, args: object) {
    const answer = yield* rpc(name, args)
    assert.isUndefined(answer.error, JSON.stringify(answer.error))
    return answer.result as { isError?: boolean; structuredContent?: any; content: Array<{ type: string; text: string }> }
  })
  // A processing call that must answer.
  const processing = Effect.fnUntraced(function*(args: object) {
    const result = yield* call("processing", args)
    assert.isFalse(result.isError, result.content[0]?.text)
    return result.structuredContent as any
  })
  // A processing or read_note call that must be refused: its message.
  const refused = Effect.fnUntraced(function*(name: string, args: object) {
    const result = yield* call(name, args)
    assert.isTrue(result.isError, name)
    assert.isUndefined(result.structuredContent)
    assert.lengthOf(result.content, 1)
    return result.content[0]!.text
  })
  // A read_note call that must answer: the JSON and the page, if any.
  const readNote = Effect.fnUntraced(function*(args: object): Effect.fn.Return<{ json: any; page: string | undefined }> {
    const result = yield* call("read_note", args)
    assert.isFalse(result.isError, result.content[0]?.text)
    assert.isUndefined(result.structuredContent)
    const json = JSON.parse(result.content[0]!.text)
    if (json.found) assert.lengthOf(result.content, 2)
    else assert.lengthOf(result.content, 1)
    return { json, page: result.content[1]?.text }
  })
  // A call whose arguments the schema rejects: nothing reaches the tool and nothing is logged.
  const invalid = Effect.fnUntraced(function*(name: string, args: object) {
    const before = lines.length
    const answer = yield* rpc(name, args)
    assert.isUndefined(answer.result)
    assert.strictEqual(answer.error.code, -32602)
    assert.strictEqual(lines.length, before)
  })
  // The web app's route, asked about the same versions.
  const column = (versions: ReadonlyArray<{ fileId: string; contentId: string }>) =>
    Effect.promise(async () => {
      const response = await route.handler(
        new Request("http://127.0.0.1/processing", {
          method: "POST",
          headers: { host: "127.0.0.1:8100", "content-type": "application/json" },
          body: JSON.stringify({ versions })
        })
      )
      return await response.json() as any
    })
  const notes = (contentId: string) =>
    Effect.promise(async () => {
      const response = await route.handler(
        new Request(`http://127.0.0.1/notes/${contentId}`, { headers: { host: "127.0.0.1:8100" } })
      )
      return { status: response.status, json: await response.json() as any }
    })

  // The Lake's files.
  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string, path?: string | null) =>
    copy.run(Files.record({
      ...(path === null ? {} : { placement: { folderId: folder.id, path: path ?? `file-${++made}.md` } }),
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))

  const since = (mark: number) => lines.slice(mark)
  const tools = post({ id: nextId++, method: "tools/list", params: {} }, session).pipe(
    Effect.flatMap((response) => Effect.promise(() => response.json() as Promise<any>)),
    Effect.map((answer) => answer.result.tools as Array<any>)
  )
  return { copy, clock, lines, enrichLines, dataDir, since, open, tools, rpc, call, processing, refused, readNote, invalid, column, notes, file }
})

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

describe("the two tools", () => {
  it.live("are listed as strict read-only tools, processing with an output schema and read_note without", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const listed = (yield* h.tools).filter((tool) => ["processing", "read_note"].includes(tool.name))
      assert.deepStrictEqual(listed.map((tool) => tool.name).sort(), ["processing", "read_note"])
      for (const tool of listed) {
        assert.strictEqual(tool.inputSchema.type, "object")
        assert.isFalse(tool.inputSchema.additionalProperties)
        assert.deepStrictEqual(tool.annotations, {
          readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false
        })
      }
      // The content ID's form is in the schema, for every input that takes one.
      const pattern = "^sha256:[0-9a-f]{64}$"
      const processingTool = listed.find((tool) => tool.name === "processing")!
      const readNoteTool = listed.find((tool) => tool.name === "read_note")!
      assert.strictEqual(processingTool.inputSchema.properties.contentIds.items.pattern, pattern)
      assert.strictEqual(readNoteTool.inputSchema.properties.contentId.pattern, pattern)
      assert.strictEqual(readNoteTool.inputSchema.properties.noteContentId.pattern, pattern)
      assert.isDefined(listed.find((tool) => tool.name === "processing")!.outputSchema)
      assert.isUndefined(listed.find((tool) => tool.name === "read_note")!.outputSchema)
      // SPEC-097 part 7: the tool says what `at` and `anchors` mean in a format-2 note.
      assert.include(readNoteTool.description, "enrich_format_version 2, an item's at lists the byte ranges of its quotes in the source, and its anchors name the fragments that hold them.")
    })), 60_000)
})

describe("processing", () => {
  it.live("answers file IDs then content IDs, each as asked, a content in several files ordered by file ID, and lists a content no file has", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = { kind: "held", where: "intake" }
      pipeline.views[idOf("b")] = { kind: "not_handed_over", reason: "not_a_candidate" }
      const h = yield* harness(pipeline)
      const one = yield* h.file(idOf("a"), "one.md")
      const other = yield* h.file(idOf("b"), "other.md")
      // The same bytes in a second file, in the trash (left out, SPEC-094), and in an upload, which has no folder.
      const copyInTrash = yield* h.file(idOf("a"), "copy.md")
      yield* h.copy.run(Objects.trash({ id: copyInTrash.id }))
      const upload = yield* h.file(idOf("a"), null)
      const holders = [one.id, upload.id].sort()

      const answer = yield* h.processing({
        fileIds: [other.id, one.id, other.id],
        contentIds: [idOf("a"), idOf("c"), idOf("b")]
      })
      assert.match(answer.operationId, /^[0-9a-f-]{36}$/)
      assert.deepStrictEqual(answer.pipeline, { state: "ready" })
      assert.deepStrictEqual(
        answer.versions.map((version: any) => [version.fileId, version.contentId, version.state]),
        [
          [other.id, idOf("b"), "not_supported"],
          [one.id, idOf("a"), "queued"],
          [other.id, idOf("b"), "not_supported"],
          ...holders.map((id) => [id, idOf("a"), "queued"]),
          [other.id, idOf("b"), "not_supported"]
        ]
      )
      assert.deepStrictEqual(answer.notHeld, [idOf("c")])
      // The upload is a file with no folder; the content has files outside the trash, so nothing is in inTrash.
      assert.include(answer.versions.map((version: any) => version.fileId), upload.id)
      assert.notInclude(answer.versions.map((version: any) => version.fileId), copyInTrash.id)
      assert.deepStrictEqual(answer.inTrash, [])

      // Only content IDs, none of them held: the view is not called, and the pipeline's availability is given.
      pipeline.states = () => Effect.die("the view is asked for nothing")
      const none = yield* h.processing({ contentIds: [idOf("c"), idOf("d")] })
      assert.deepStrictEqual([none.versions, none.notHeld, none.pipeline], [[], [idOf("c"), idOf("d")], { state: "ready" }])
      pipeline.availability = { state: "down", reason: "disabled" }
      assert.deepStrictEqual((yield* h.processing({ contentIds: [idOf("c")] })).pipeline, { state: "down", reason: "disabled" })
    })), 60_000)

  it.live("refuses the whole call for a file ID that names no file, an object that is not a file, a file with no version, or too many versions", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const one = yield* h.file(idOf("a"), "one.md")
      let viewCalls = 0
      pipeline.states = () => {
        viewCalls++
        return Effect.die("the view must not be asked")
      }

      // A file with no version, which only a merge can leave so.
      const bare = "bare-file"
      yield* h.copy.run(commit(
        events.objectCreated({ id: bare, typeId: "system:file", name: "", ...remote(1) }),
        events.filePlacementStarted({ id: bare, folderId: "any-folder", path: "bare.md", ...remote(2) })
      ))

      const mark = h.lines.length
      const unknown = yield* h.refused("processing", { fileIds: [one.id, missing] })
      assert.include(unknown, missing)
      assert.include(unknown, "No object has the ID")
      assert.include(unknown, "fileIds[1]")
      const notFile = yield* h.refused("processing", { fileIds: ["system:thing"] })
      assert.include(notFile, "system:thing")
      assert.include(notFile, "not a file")
      const bareRefused = yield* h.refused("processing", { fileIds: [bare] })
      assert.include(bareRefused, "has no version yet")
      // 3 holders of one content and 198 asks for one file are 201 versions.
      yield* h.file(idOf("a"), "two.md")
      yield* h.file(idOf("a"), "three.md")
      const tooMany = yield* h.refused("processing", {
        fileIds: Array.from({ length: 198 }, () => one.id),
        contentIds: [idOf("a")]
      })
      assert.include(tooMany, "201 versions")
      assert.notInclude(tooMany, "Internal")
      assert.strictEqual(viewCalls, 0)

      const refusals = h.since(mark)
      assert.deepStrictEqual(
        refusals.map((line) => [line.block, line.reason, line.list, line.index, line.versions]),
        [
          ["MCP_PROCESSING_REFUSED", "unknown_file", "fileIds", 1, undefined],
          ["MCP_PROCESSING_REFUSED", "not_a_file", "fileIds", 0, undefined],
          ["MCP_PROCESSING_REFUSED", "no_version", "fileIds", 0, undefined],
          ["MCP_PROCESSING_REFUSED", "too_many_versions", undefined, undefined, 201]
        ]
      )
      // Each message holds its call's operation ID, and no ID of a refused call is logged.
      for (const [index, message] of [unknown, notFile, bareRefused, tooMany].entries()) {
        assert.include(message, refusals[index]!.operation_id)
      }
      assert.notInclude(JSON.stringify(refusals), missing)
      assert.notInclude(JSON.stringify(refusals), "system:thing")
      assert.isTrue(refusals.every((line) => line.importance === 9))
      assert.isFalse(refusals.some((line) => line.block === "MCP_PROCESSING_READ"))
    })), 60_000)

  it.live("carries notRead on a ready version when the conversion did not read something, and on no other (SPEC-111 AC-2)", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const lost = [{ job: "read_pages", reason: "text_incomplete", units: 2 }]
      const note = { sha256: "b".repeat(64), bytes: 12 }
      pipeline.views[idOf("a")] = withService(known({
        final: true, convert: { state: "done", jobsNotRun: lost }, describe: { state: "done" }, note
      }))
      pipeline.views[idOf("b")] = withService(known({
        final: true, convert: { state: "done" }, describe: { state: "done" }, note
      }))
      pipeline.views[idOf("c")] = withService(known({
        convert: { state: "done", jobsNotRun: lost }, describe: { state: "waiting" }, note
      }))
      const h = yield* harness(pipeline)
      const a = yield* h.file(idOf("a"), "a.md")
      const b = yield* h.file(idOf("b"), "b.md")
      const c = yield* h.file(idOf("c"), "c.md")
      const answer = yield* h.processing({ fileIds: [a.id, b.id, c.id] })
      assert.deepStrictEqual(answer.versions.map((version: any) => [version.state, version.notRead]), [
        ["ready", lost], ["ready", undefined], ["enriching", undefined]
      ])
      assert.isFalse("notRead" in answer.versions[1])
    })), 60_000)

  it.live("says readLater only while the service says the pictures will be read by themselves (SPEC-327 B2.6)", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const convert = { state: "done" as const, jobsNotRun: [{ job: "read_pages", reason: "model_unreachable", units: 1 }] }
      const note = { sha256: "b".repeat(64), bytes: 12 }
      const base = { final: true, convert, describe: { state: "done" as const }, note }
      pipeline.views[idOf("a")] = withService(known({ ...base, unreadPages: "due" }))
      pipeline.views[idOf("b")] = withService(known({ ...base, unreadPages: "person" }))
      pipeline.views[idOf("c")] = withService(known({ ...base, final: false, describe: { state: "waiting" }, unreadPages: "first" }))
      const h = yield* harness(pipeline)
      const a = yield* h.file(idOf("a"), "a.md")
      const b = yield* h.file(idOf("b"), "b.md")
      const c = yield* h.file(idOf("c"), "c.md")
      const answer = yield* h.processing({ fileIds: [a.id, b.id, c.id] })
      assert.strictEqual(answer.versions[0].readLater, true)
      assert.isFalse("readLater" in answer.versions[1])
      assert.deepStrictEqual([answer.versions[2].state, answer.versions[2].readLater, answer.versions[2].notRead], ["enriching", true, convert.jobsNotRun])
    })), 60_000)

  it.live("says rereadFailed of a file whose last whole start failed and whose note stands", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const base = { final: true, describe: { state: "done" as const }, note: { sha256: "b".repeat(64), bytes: 12 } }
      pipeline.views[idOf("a")] = withService(known({ ...base, convert: { state: "done", rereadFailed: "docling_timeout" } }))
      pipeline.views[idOf("b")] = withService(known({ ...base, convert: { state: "done" } }))
      pipeline.views[idOf("c")] = withService(known({ ...base, convert: { state: "done" }, describe: { state: "done", rereadFailed: "model_timeout" } }))
      const h = yield* harness(pipeline)
      const files = [yield* h.file(idOf("a"), "a.md"), yield* h.file(idOf("b"), "b.md"), yield* h.file(idOf("c"), "c.md")]
      const answer = yield* h.processing({ fileIds: files.map((file) => file.id) })
      assert.deepStrictEqual([answer.versions[0].state, answer.versions[0].rereadFailed], ["ready", "docling_timeout"])
      assert.deepStrictEqual([answer.versions[2].state, answer.versions[2].newDescriptionFailed], ["ready", "model_timeout"])
      assert.deepStrictEqual(answer.versions.map((version: object) => ["rereadFailed" in version, "newDescriptionFailed" in version]),
        [[true, false], [false, false], [false, true]])
      pipeline.views[idOf("b")] = withService(known({ ...base, convert: { state: "done", renewalFailed: "model_answer_invalid" } }))
      const renewed = (yield* h.processing({ fileIds: [files[1]!.id] })).versions[0]
      assert.deepStrictEqual([renewed.state, renewed.renewalFailed, "rereadFailed" in renewed], ["ready", "model_answer_invalid", false])
    })), 60_000)

  it.live("read_note and GET /notes carry no notRead, though the service's stage has jobs_not_run (SPEC-111 W2)", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const lost = [{ job: "read_pages", reason: "text_incomplete", units: 2 }]
      pipeline.views[idOf("a")] = withService(known({
        final: true, convert: { state: "done", jobsNotRun: lost }, describe: { state: "done" }, note: { sha256: "b".repeat(64), bytes: 12 }
      }))
      pipeline.note = () => Effect.succeed(noteRead("a note", { describe: { state: "done" } }))
      const h = yield* harness(pipeline)
      const file = yield* h.file(idOf("a"), "a.md")
      // The processing tool does carry it, for the same version.
      assert.deepStrictEqual((yield* h.processing({ fileIds: [file.id] })).versions[0].notRead, lost)
      const read = (yield* h.readNote({ fileId: file.id })).json
      assert.strictEqual(read.state, "ready")
      assert.isFalse("notRead" in read)
      assert.isFalse(JSON.stringify(read).includes("notRead"))
      const route = yield* h.notes(idOf("a"))
      assert.strictEqual(route.status, 200)
      assert.strictEqual(route.json.processing.state, "ready")
      assert.isFalse("notRead" in route.json.processing)
      assert.isFalse(JSON.stringify(route.json).includes("notRead"))
    })), 60_000)

  it.live("refuses a malformed call as a parameter error, before the tool and the log", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const one = yield* h.file(idOf("a"), "one.md")
      yield* h.invalid("processing", {})
      yield* h.invalid("processing", { fileIds: [], contentIds: [] })
      yield* h.invalid("processing", { contentIds: ["abc"] })
      yield* h.invalid("processing", { contentIds: [`sha256:${"A".repeat(64)}`] })
      yield* h.invalid("processing", { fileIds: [one.id], unexpected: true })
      yield* h.invalid("processing", { fileIds: [one.id], contentIds: "x" })
      yield* h.invalid("processing", {
        fileIds: Array.from({ length: 100 }, () => one.id),
        contentIds: Array.from({ length: 101 }, () => idOf("a"))
      })
      yield* h.invalid("processing", { fileIds: Array.from({ length: 201 }, () => one.id) })
      // 200 in all are fine.
      const most = yield* h.processing({ fileIds: Array.from({ length: 200 }, () => one.id) })
      assert.lengthOf(most.versions, 200)
    })), 60_000)

  it.live("refuses, naming the operation, when the view answers another number of versions, refuses the list or throws", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const one = yield* h.file(idOf("a"), "one.md")
      const mark = h.lines.length

      pipeline.states = () => Effect.succeed({ availability: { state: "ready" }, versions: [] })
      const mismatch = yield* h.refused("processing", { fileIds: [one.id] })
      assert.include(mismatch, "couldn't tell where these versions stand")

      pipeline.states = () => Effect.fail(new InvalidRequest({ reason: "too_many" }))
      const refusedList = yield* h.refused("processing", { fileIds: [one.id] })
      assert.include(refusedList, "can't take this list")

      pipeline.states = () => Effect.die(new TypeError("a secret detail"))
      const thrown = yield* h.refused("processing", { fileIds: [one.id] })
      assert.include(thrown, "An error inside the server stopped the call")
      assert.notInclude(thrown, "secret")

      const failures = h.since(mark)
      assert.deepStrictEqual(
        failures.map((line) => [line.block, line.reason, line.view_reason, line.error_class, line.importance]),
        [
          ["MCP_PROCESSING_FAILED", "view_mismatch", undefined, undefined, 10],
          ["MCP_PROCESSING_FAILED", "view_refused", "too_many", undefined, 10],
          ["MCP_PROCESSING_FAILED", "unexpected", undefined, "TypeError", 10]
        ]
      )
      for (const [index, message] of [mismatch, refusedList, thrown].entries()) {
        assert.include(message, failures[index]!.operation_id)
      }
      assert.notInclude(JSON.stringify(failures), "secret")
    })), 60_000)

  it.live("answers each line of the Processing column's mapping as POST /processing does, for every state of the pipeline", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const waiting = { state: "waiting" } as const
      const base = known({ itemId: "i", convert: { state: "done" }, describe: { state: "waiting" }, note: { sha256: "b".repeat(64), bytes: 44 } })
      const cases: Array<VersionView["handOff"] | Omit<VersionView, "contentId">> = [
        { kind: "not_handed_over", reason: "not_a_candidate" },
        { kind: "not_handed_over", reason: "blob_unreadable" },
        { kind: "not_handed_over", reason: "not_watched" },
        { kind: "dropped", reason: "overflow" },
        { kind: "held", where: "intake" },
        { kind: "held", where: "retry_wait" },
        { handOff: { kind: "held", where: "submitting" }, service: unknownService },
        { handOff: { kind: "held", where: "submitting" }, failure: { reason: "request_timeout", retryable: true } },
        { kind: "unknown_version" },
        { handOff: { kind: "unknown_version" }, failure: { reason: "unexpected", retryable: true } },
        withService(unknownService),
        { handOff: given },
        { handOff: given, failure: { reason: "request_timeout", retryable: true } },
        { handOff: given, failure: { reason: "invalid_response", retryable: false } },
        withService(known({ itemId: null })),
        withService(known({ final: true, convert: { state: "skipped", reason: "unsupported_source" } })),
        withService(known({ final: false, convert: { state: "skipped", reason: "unsupported_source" } })),
        withService(known({ final: true, convert: { state: "unsupported", reason: "unsupported_format" } })),
        withService(known({ final: true, convert: { state: "failed", reason: "conversion_failed" } })),
        withService(known({ final: true, reason: "service_reason", convert: { state: "unsupported" } })),
        withService(known({ convert: waiting, running: "convert" })),
        withService(known({ convert: waiting })),
        withService(known({ final: true, convert: { state: "done" }, describe: { state: "done", model: "m", at: "2026-11-30T10:00:00Z" }, note: { sha256: "c".repeat(64), bytes: 1200 }, epoch: 3 })),
        withService(known({ final: true, convert: { state: "done" }, describe: { state: "skipped", reason: "model_not_configured" }, note: { sha256: "d".repeat(64), bytes: 80 } })),
        withService(known({ final: true, convert: { state: "done" }, describe: { state: "failed", reason: "request_failed" }, note: { sha256: "e".repeat(64), bytes: 81 } })),
        withService(base),
        withService({ ...base, running: "describe" }),
        withService({ ...base, final: true }),
        withService(known({ convert: { state: "done" }, describe: { state: "unsupported" } })),
        withService(known({ convert: { state: "skipped", reason: "something_else" } })),
        { handOff: given, awaitingHandoff: true, service: known({ final: true, convert: { state: "done" }, describe: { state: "skipped", reason: "model_not_configured" }, note: { sha256: "f".repeat(64), bytes: 9 } }) },
        { handOff: { kind: "dropped", reason: "lookup_failed" }, service: unknownService }
      ]
      const files: Array<{ fileId: string; contentId: string }> = []
      for (const [index, set] of cases.entries()) {
        const contentId = `sha256:${index.toString(16).padStart(64, "0")}`
        const created = yield* h.file(contentId)
        files.push({ fileId: created.id, contentId })
        pipeline.views[contentId] = set
      }
      const availabilities: Array<Availability> = [
        { state: "ready" }, { state: "starting" }, { state: "down", reason: "disabled" },
        { state: "down", reason: "startup_timeout" }, { state: "stopping" }
      ]
      for (const availability of availabilities) {
        pipeline.availability = availability
        const asked = { fileIds: files.map((version) => version.fileId) }
        const answer = yield* h.processing(asked)
        const expected = yield* h.column(files)
        assert.deepStrictEqual(answer.pipeline, expected.pipeline)
        assert.lengthOf(answer.versions, expected.versions.length)
        for (const [index, version] of answer.versions.entries()) {
          const column = expected.versions[index]
          const where = `${availability.state} case ${index}`
          assert.deepStrictEqual(
            [version.fileId, version.contentId, version.state, version.why, version.final, version.running],
            [files[index]!.fileId, column.contentId, column.state, column.why, column.final, column.running === true],
            where
          )
          // A note exactly when the column says the pipeline holds one, with the column's digest.
          assert.strictEqual(version.note !== null, column.note, where)
          if (column.note) assert.strictEqual(version.note.contentId, `sha256:${column.noteSha256}`, where)
          else assert.isNull(version.note)
        }
      }
    })), 120_000)

  it.live("gives the note and the stages as the pipeline has them, and withholds them where it has none", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const finished = known({
        itemId: "i", epoch: 4, final: true, convert: { state: "done", model: "reader", at: "2026-11-30T10:00:00Z" },
        describe: { state: "skipped", reason: "model_not_configured" },
        note: { sha256: "9".repeat(64), bytes: 321 }
      })
      pipeline.views[idOf("a")] = withService(finished)
      pipeline.views[idOf("b")] = { kind: "held", where: "intake" }
      pipeline.views[idOf("c")] = withService(unknownService)
      pipeline.views[idOf("d")] = { handOff: given, failure: { reason: "request_timeout", retryable: true } }
      // A version the host is handing over again: queued, while the stages are the previous run's.
      pipeline.views[idOf("e")] = { handOff: { kind: "held", where: "submitting" }, service: finished }
      const ids: Record<string, string> = {}
      for (const letter of ["a", "b", "c", "d", "e"]) ids[letter] = (yield* h.file(idOf(letter))).id
      const answer = yield* h.processing({ fileIds: ["a", "b", "c", "d", "e"].map((letter) => ids[letter]!) })
      const [a, b, c, d, e] = answer.versions
      assert.deepStrictEqual(a.note, { contentId: `sha256:${"9".repeat(64)}`, bytes: 321, epoch: 4 })
      assert.deepStrictEqual(a.stages, {
        epoch: 4,
        convert: { state: "done", model: "reader", at: "2026-11-30T10:00:00Z" },
        describe: { state: "skipped", reason: "model_not_configured" }
      })
      assert.deepStrictEqual([a.state, a.why, a.final, a.running], ["ready_base", "model_not_configured", true, false])
      for (const withheld of [b, c, d]) assert.deepStrictEqual([withheld.note, withheld.stages], [null, null])
      assert.deepStrictEqual([e.state, e.why, e.note === null, e.stages?.epoch], ["queued", "host_queue", true, 4])
      // The pipeline's item ID and feed never appear.
      assert.notInclude(JSON.stringify(answer), "item-1")
      assert.notInclude(JSON.stringify(answer), "\"i\"")

      // A pipeline that is not ready is an answer, with the pipeline's state, and no stages.
      pipeline.availability = { state: "starting" }
      const starting = yield* h.processing({ fileIds: [ids.b!, ids.c!] })
      assert.deepStrictEqual(starting.pipeline, { state: "starting" })
      assert.deepStrictEqual(
        starting.versions.map((version: any) => [version.state, version.why, version.final, version.stages]),
        [["unavailable", "pipeline_starting", false, null], ["unavailable", "pipeline_starting", false, null]]
      )
    })), 60_000)

  it.live("counts the 60 seconds of a version the service does not know on the clock the tool is built with, apart from the route's", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = withService(unknownService)
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const ask = h.processing({ fileIds: [created.id] }).pipe(Effect.map((answer) => answer.versions[0]))
      const first = yield* ask
      assert.deepStrictEqual([first.state, first.why], ["queued", "not_handed_yet"])
      for (const gap of ["25 seconds", "25 seconds", "9 seconds"] as const) {
        yield* h.clock.adjust(gap)
        assert.strictEqual((yield* ask).state, "queued")
      }
      yield* h.clock.adjust("1 second")
      const late = yield* ask
      assert.deepStrictEqual([late.state, late.why], ["not_handed_over", "not_handed_yet"])
      // The route has seen none of it: it counts its own 60 seconds from its first answer.
      const route = yield* h.column([{ fileId: created.id, contentId: idOf("a") }])
      assert.strictEqual(route.versions[0].state, "queued")
      // Not asked for longer than 30 seconds: the mark says nothing about now.
      yield* h.clock.adjust("31 seconds")
      assert.strictEqual((yield* ask).state, "queued")
      // The service takes it in: the mark is forgotten.
      pipeline.views[idOf("a")] = withService(known({ itemId: "i", convert: { state: "waiting" }, running: "convert" }))
      const running = yield* ask
      assert.deepStrictEqual([running.state, running.running], ["converting", true])
    })), 60_000)

  it.live("answers a version the service does not know yet as POST /processing does, before and after the 60 seconds, both asking from the same moment", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = withService(unknownService)
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const both = Effect.gen(function*() {
        const tool = (yield* h.processing({ fileIds: [created.id] })).versions[0]
        const route = (yield* h.column([{ fileId: created.id, contentId: idOf("a") }])).versions[0]
        assert.deepStrictEqual(
          [tool.state, tool.why, tool.final, tool.running],
          [route.state, route.why, route.final, route.running === true]
        )
        return tool.state as string
      })
      assert.strictEqual(yield* both, "queued")
      const seen: Array<string> = []
      for (const gap of ["25 seconds", "25 seconds", "9 seconds", "1 second"] as const) {
        yield* h.clock.adjust(gap)
        seen.push(yield* both)
      }
      assert.deepStrictEqual(seen, ["queued", "queued", "queued", "not_handed_over"])
    })), 60_000)

  it.live("logs a change of state once per version, a state it does not know once, and every read with its counts", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = { kind: "held", where: "intake" }
      pipeline.views[idOf("b")] = withService(known({
        final: true, convert: { state: "done" }, describe: { state: "unsupported" }, itemId: "i"
      }))
      pipeline.views[idOf("c")] = withService(known({
        final: true, convert: { state: "done" }, describe: { state: "skipped", reason: "model_not_configured" },
        itemId: "i", epoch: 2, note: { sha256: "a".repeat(64), bytes: 5 }
      }))
      const h = yield* harness(pipeline)
      const files = [yield* h.file(idOf("a"), "a.md"), yield* h.file(idOf("b"), "b.md"), yield* h.file(idOf("c"), "c.md")]
      const asked = { fileIds: files.map((created) => created.id), contentIds: [idOf("a"), idOf("d")] }
      const mark = h.lines.length
      const answer = yield* h.processing(asked)
      const first = h.since(mark)
      assert.deepStrictEqual(
        first.map((line) => line.block),
        ["MCP_PROCESSING_CHANGED", "MCP_PROCESSING_CHANGED", "MCP_STATE_UNEXPECTED", "MCP_PROCESSING_CHANGED", "MCP_PROCESSING_READ"]
      )
      assert.isTrue(first.every((line) => line.operation_id === answer.operationId))
      const changed = first.filter((line) => line.block === "MCP_PROCESSING_CHANGED")
      // `a` is asked twice (by file and by content), and its key is the file and the digest: one change, then none.
      assert.deepStrictEqual(
        changed.map((line) => [line.file_id, line.digest, line.from, line.to, line.why, line.final, line.importance]),
        [
          [files[0]!.id, "a".repeat(64), "none", "queued", "host_queue", false, 8],
          [files[1]!.id, "b".repeat(64), "none", "unavailable", "unexpected_state", false, 8],
          [files[2]!.id, "c".repeat(64), "none", "ready_base", "model_not_configured", true, 8]
        ]
      )
      const ready = changed.find((line) => line.to === "ready_base")!
      assert.deepStrictEqual([ready.epoch, ready.note_sha256], [2, "a".repeat(64)])
      const unexpected = first.find((line) => line.block === "MCP_STATE_UNEXPECTED")!
      assert.deepStrictEqual(
        [unexpected.digest, unexpected.hand_off, unexpected.convert_state, unexpected.describe_state, unexpected.importance],
        ["b".repeat(64), "given", "done", "unsupported", 10]
      )
      const read = first.find((line) => line.block === "MCP_PROCESSING_READ")!
      assert.deepStrictEqual(
        [read.file_ids, read.content_ids, read.versions, read.not_held, read.pipeline, read.queued, read.ready_base, read.unavailable, read.importance],
        [3, 2, 4, 1, "ready", 2, 1, 1, 9]
      )
      assert.isNumber(read.elapsed_ms)
      for (const state of states) assert.isNumber(read[state])

      // The same again: only the read is logged.
      const again = yield* h.processing(asked)
      assert.deepStrictEqual(h.since(mark + first.length).map((line) => line.block), ["MCP_PROCESSING_READ"])
      assert.notStrictEqual(again.operationId, answer.operationId)
    })), 60_000)
})

// A note of 2-, 3- and 4-byte characters, so that every size of page can end inside a character.
const mixed = `# Title\n${"aé€😀".repeat(3_000)}${"€".repeat(3_000)}${"😀".repeat(500)}\nthe end\n`
const secret = "QUOKKA-LANTERN-7"

describe("read_note", () => {
  it.live("gives a small note whole: the JSON, then the page exactly as the pipeline has it", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const text = `---\nsha256: ${"a".repeat(64)}\n---\nA note about ${secret} with é and 😀.\n`
      pipeline.note = () => Effect.succeed(noteRead(text, { epoch: 2 }))
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const mark = h.lines.length
      const { json, page } = yield* h.readNote({ fileId: created.id })
      assert.strictEqual(page, text)
      assert.deepStrictEqual(json, {
        operationId: json.operationId,
        pipeline: { state: "ready" },
        fileId: created.id,
        contentId: idOf("a"),
        found: true,
        note: { contentId: `sha256:${sha(text)}`, bytes: Buffer.byteLength(text), epoch: 2 },
        state: "ready_base",
        why: "model_not_configured",
        final: true,
        describe: { state: "skipped", reason: "model_not_configured" },
        page: { offset: 0, bytes: Buffer.byteLength(text), next: null }
      })
      const events = h.since(mark)
      assert.deepStrictEqual(events.map((line) => line.block), ["MCP_NOTE_READ"])
      const read = events[0]!
      assert.deepStrictEqual(
        [read.operation_id, read.digest, read.file_id, read.epoch, read.note_sha256, read.note_bytes, read.offset, read.page_bytes, read.next, read.state, read.final, read.importance],
        [json.operationId, "a".repeat(64), created.id, 2, sha(text), Buffer.byteLength(text), 0, Buffer.byteLength(text), null, "ready_base", true, 9]
      )
      // No log line holds the note's text.
      assert.notInclude(JSON.stringify(h.lines), secret)
    })), 60_000)

  it.live("reads a note by content ID, whatever file holds it, and says what GET /notes says of it", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const enriched = noteRead("enriched note", { epoch: 3, describe: { state: "done" } })
      const base = noteRead("base note", { final: false, describe: { state: "waiting" } })
      const ready = noteRead("ready base note")
      pipeline.note = (contentId) => Effect.succeed(contentId === idOf("a") ? enriched : contentId === idOf("b") ? base : ready)
      const h = yield* harness(pipeline)
      for (const letter of ["a", "b", "c"]) {
        const { json, page } = yield* h.readNote({ contentId: idOf(letter) })
        const route = yield* h.notes(idOf(letter))
        assert.strictEqual(route.status, 200)
        assert.isNull(json.fileId)
        assert.strictEqual(json.contentId, idOf(letter))
        assert.deepStrictEqual(
          [json.note.contentId, json.note.epoch, json.state, json.why, json.final, page],
          [`sha256:${route.json.sha256}`, route.json.epoch, route.json.processing.state, route.json.processing.why, route.json.processing.final, route.json.markdown]
        )
      }
      assert.deepStrictEqual(
        (yield* Effect.forEach(["a", "b", "c"], (letter) => h.readNote({ contentId: idOf(letter) }))).map(({ json }) => [json.state, json.final]),
        [["ready", true], ["enriching", false], ["ready_base", true]]
      )
    })), 60_000)

  it.live("says on every page of a described recording's note that no speaker is marked, and on no other note (SPEC-338)", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const note = (header: string) => `---\n${header}\n---\n\n${"Spoken words. ".repeat(120)}\n`
      const bodies: Record<string, string> = {
        a: note("kind: media\nenrich_format_version: 2"), b: note("kind: media"), c: note("kind: pdf\nenrich_format_version: 2")
      }
      pipeline.note = (contentId) => Effect.succeed(noteRead(bodies[contentId.slice(7, 8)]!))
      const h = yield* harness(pipeline)
      const first = (yield* h.readNote({ contentId: idOf("a"), maxBytes: 1_024 })).json
      assert.isNumber(first.page.next)
      const second = (yield* h.readNote({ contentId: idOf("a"), maxBytes: 1_024, offset: first.page.next, noteContentId: first.note.contentId })).json
      assert.deepStrictEqual([first.speakers, second.speakers], ["not_marked", "not_marked"])
      for (const letter of ["b", "c"]) assert.notProperty((yield* h.readNote({ contentId: idOf(letter) })).json, "speakers")
    })), 60_000)

  it.live("reads the note of a file's current version, an upload's included, and of an earlier version by its content ID", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.note = (contentId) => Effect.succeed(noteRead(`note of ${contentId.slice(7, 9)}`))
      const h = yield* harness(pipeline)
      const watched = yield* h.file(idOf("a"), "a.md")
      const upload = yield* h.file(idOf("b"), null)
      assert.strictEqual((yield* h.readNote({ fileId: watched.id })).page, "note of aa")
      const uploaded = yield* h.readNote({ fileId: upload.id })
      assert.deepStrictEqual([uploaded.page, uploaded.json.fileId, uploaded.json.contentId], ["note of bb", upload.id, idOf("b")])
      // A content no file holds any more has its note all the same.
      assert.strictEqual((yield* h.readNote({ contentId: idOf("c") })).page, "note of cc")
    })), 60_000)

  it.live("gives a long note in pages that join into the note, whatever the page size cuts through", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.note = () => Effect.succeed(noteRead(mixed))
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const whole = Buffer.from(mixed, "utf8")
      let shortPages = 0
      for (const maxBytes of [1_024, 1_025, 1_026, 1_027, 4_099, 32_000, 1_000_000]) {
        const chunks: Array<Buffer> = []
        let offset: number | null = 0
        let first: string | undefined
        let pages = 0
        while (offset !== null) {
          const read: { json: any; page: string | undefined } = yield* h.readNote({
            fileId: created.id, offset, maxBytes, ...(first === undefined ? {} : { noteContentId: first })
          })
          const { json, page } = read
          first ??= json.note.contentId
          const bytes = Buffer.from(page!, "utf8")
          assert.strictEqual(json.page.offset, offset)
          assert.strictEqual(json.page.bytes, bytes.length)
          assert.isAbove(bytes.length, 0)
          assert.isAtMost(bytes.length, maxBytes)
          assert.strictEqual(json.note.contentId, first)
          if (json.page.next !== null) {
            assert.isAtLeast(bytes.length, maxBytes - 3, `page at ${offset} of ${maxBytes}`)
            if (bytes.length < maxBytes) shortPages++
          }
          chunks.push(bytes)
          offset = json.page.next
          pages++
        }
        const joined = Buffer.concat(chunks)
        assert.isTrue(joined.equals(whole), `pages of ${maxBytes} join into the note`)
        assert.strictEqual(createHash("sha256").update(joined).digest("hex"), first!.slice(7))
        assert.isAtLeast(pages, Math.ceil(whole.length / maxBytes))
      }
      // Some page ended before maxBytes because the next character did not fit.
      assert.isAbove(shortPages, 0)
    })), 120_000)

  it.live("refuses an offset at or past the end of the note, or inside a character", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const text = "ab€cd"
      pipeline.note = () => Effect.succeed(noteRead(text))
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const size = Buffer.byteLength(text)
      const mark = h.lines.length
      const past = yield* h.refused("read_note", { fileId: created.id, offset: size })
      assert.include(past, `Offset ${size}`)
      assert.include(past, `${size} bytes`)
      assert.include(yield* h.refused("read_note", { fileId: created.id, offset: size + 10 }), `${size} bytes`)
      // The euro sign starts at byte 2: bytes 3 and 4 are inside it.
      const inside = yield* h.refused("read_note", { fileId: created.id, offset: 3 })
      assert.include(inside, "Offset 3")
      assert.include(inside, `${size} bytes`)
      yield* h.refused("read_note", { fileId: created.id, offset: 4 })
      assert.strictEqual((yield* h.readNote({ fileId: created.id, offset: 2 })).page, "€cd")
      assert.deepStrictEqual(
        h.since(mark).filter((line) => line.block !== "MCP_NOTE_READ").map((line) => [line.block, line.reason, line.offset, line.note_bytes]),
        [
          ["MCP_NOTE_REFUSED", "offset_out_of_range", size, size],
          ["MCP_NOTE_REFUSED", "offset_out_of_range", size + 10, size],
          ["MCP_NOTE_REFUSED", "offset_inside_character", 3, size],
          ["MCP_NOTE_REFUSED", "offset_inside_character", 4, size]
        ]
      )
      // Offset 0 always reads, even a note of no bytes.
      pipeline.note = () => Effect.succeed(noteRead(""))
      const empty = yield* h.readNote({ fileId: created.id })
      assert.deepStrictEqual([empty.page, empty.json.page], ["", { offset: 0, bytes: 0, next: null }])
    })), 60_000)

  it.live("refuses a page of a note that changed since the first, never stitching two, and still gives it when the caller does not ask", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const before = mixed
      const after = mixed.replace("# Title", "# Other")
      pipeline.note = () => Effect.succeed(noteRead(before, { epoch: 1 }))
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const page1 = yield* h.readNote({ fileId: created.id, maxBytes: 4_096 })
      const first = page1.json.note.contentId
      const next = page1.json.page.next

      // The content is processed again.
      pipeline.note = () => Effect.succeed(noteRead(after, { epoch: 2 }))
      const mark = h.lines.length
      const changed = yield* h.refused("read_note", { fileId: created.id, offset: next, maxBytes: 4_096, noteContentId: first })
      assert.include(changed, `sha256:${sha(after)}`)
      assert.include(changed, "epoch 2")
      assert.include(changed, idOf("a"))
      assert.include(changed, "again from offset 0")
      // Without the note content ID the page is given, and says by its IDs that it belongs to another note.
      const stitched = yield* h.readNote({ fileId: created.id, offset: next, maxBytes: 4_096 })
      assert.notStrictEqual(stitched.json.note.contentId, first)
      assert.strictEqual(stitched.json.note.contentId, `sha256:${sha(after)}`)
      const events = h.since(mark)
      assert.deepStrictEqual(
        [events[0]!.block, events[0]!.expected_note_sha256, events[0]!.note_sha256, events[0]!.epoch, events[1]!.block],
        ["MCP_NOTE_CHANGED", first.slice(7), sha(after), 2, "MCP_NOTE_READ"]
      )
      assert.include(changed, events[0]!.operation_id)
      // A caller that asks again with the new note content ID reads on.
      const reread = yield* h.readNote({ contentId: idOf("a"), noteContentId: `sha256:${sha(after)}` })
      assert.strictEqual(reread.json.note.contentId, `sha256:${sha(after)}`)
    })), 60_000)

  it.live("answers found false, not an error, when there is no note or the read can be tried again", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const mark = h.lines.length
      const none = yield* h.readNote({ fileId: created.id })
      assert.deepStrictEqual(none.json, {
        operationId: none.json.operationId,
        pipeline: { state: "ready" },
        fileId: created.id,
        contentId: idOf("a"),
        found: false,
        reason: "no_note"
      })
      assert.isUndefined(none.page)
      pipeline.note = () => Effect.fail(new NoteUnavailable({ reason: "pipeline_unavailable", retryable: true, availability: { state: "starting" } }))
      const starting = yield* h.readNote({ contentId: idOf("a") })
      assert.deepStrictEqual(
        [starting.json.found, starting.json.reason, starting.json.pipeline, starting.json.fileId],
        [false, "pipeline_unavailable", { state: "starting" }, null]
      )
      // Whatever the offset and the note content ID say.
      assert.strictEqual((yield* h.readNote({ contentId: idOf("a"), offset: 5_000, noteContentId: idOf("f") })).json.found, false)
      for (const reason of ["transport_failed", "request_timeout", "door_busy", "queue_full", "stopping"]) {
        pipeline.note = () => Effect.fail(new NoteUnavailable({ reason, retryable: true }))
        assert.deepStrictEqual((yield* h.readNote({ fileId: created.id })).json.reason, reason)
      }
      // A pipeline that is down is said so, from the view, when the failure does not.
      pipeline.availability = { state: "down", reason: "disabled" }
      pipeline.note = () => Effect.fail(new NoteUnavailable({ reason: "pipeline_unavailable", retryable: true }))
      assert.deepStrictEqual((yield* h.readNote({ fileId: created.id })).json.pipeline, { state: "down", reason: "disabled" })
      const absent = h.since(mark).filter((line) => line.block === "MCP_NOTE_ABSENT")
      assert.deepStrictEqual(absent.slice(0, 2).map((line) => [line.reason, line.pipeline, line.file_id, line.digest]), [
        ["no_note", "ready", created.id, "a".repeat(64)],
        ["pipeline_unavailable", "starting", undefined, "a".repeat(64)]
      ])
      assert.isTrue(absent.every((line) => line.importance === 9))
    })), 60_000)

  it.live("refuses, naming the code, a read that will not pass by itself, and names the operation for an error nobody foresaw", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const mark = h.lines.length
      const failing: Array<[Effect.Effect<never, NoteUnavailable>, string, boolean]> = [
        [Effect.fail(new NoteUnavailable({ reason: "note_digest_mismatch", retryable: false })), "note_digest_mismatch", false],
        [Effect.fail(new NoteUnavailable({ reason: "note_digest_mismatch", retryable: true })), "note_digest_mismatch", true],
        [Effect.fail(new NoteUnavailable({ reason: "invalid_response", retryable: false })), "invalid_response", false],
        [Effect.fail(new NoteUnavailable({ reason: "refused_by_service", retryable: false })), "refused_by_service", false]
      ]
      for (const [effect, code] of failing) {
        pipeline.note = () => effect
        const message = yield* h.refused("read_note", { fileId: created.id })
        assert.include(message, code)
      }
      pipeline.note = () => Effect.die(new RangeError("a secret detail"))
      const thrown = yield* h.refused("read_note", { fileId: created.id })
      assert.include(thrown, "An error inside the server stopped the call")
      assert.notInclude(thrown, "secret")
      const events = h.since(mark)
      assert.deepStrictEqual(
        events.map((line) => [line.block, line.reason, line.retryable, line.error_class, line.importance]),
        [
          ["MCP_NOTE_FAILED", "note_digest_mismatch", false, undefined, 10],
          ["MCP_NOTE_FAILED", "note_digest_mismatch", true, undefined, 10],
          ["MCP_NOTE_FAILED", "invalid_response", false, undefined, 10],
          ["MCP_NOTE_FAILED", "refused_by_service", false, undefined, 10],
          ["MCP_NOTE_FAILED", "unexpected", undefined, "RangeError", 10]
        ]
      )
      assert.include(thrown, events[4]!.operation_id)
      // The event names what the call was about: the version was resolved before the error.
      assert.deepStrictEqual([events[4]!.digest, events[4]!.file_id], ["a".repeat(64), created.id])
      assert.notInclude(JSON.stringify(events), "secret")
    })), 60_000)

  it.live("refuses a file ID that names no file, a thing that is not a file, or a file with no version, and a malformed call before the tool", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const created = yield* h.file(idOf("a"))
      yield* h.copy.run(commit(
        events.objectCreated({ id: "bare-file", typeId: "system:file", name: "", ...remote(1) }),
        events.filePlacementStarted({ id: "bare-file", folderId: "any-folder", path: "bare.md", ...remote(2) })
      ))
      const mark = h.lines.length
      const unknown = yield* h.refused("read_note", { fileId: missing })
      const notFile = yield* h.refused("read_note", { fileId: "system:thing" })
      const bare = yield* h.refused("read_note", { fileId: "bare-file" })
      assert.deepStrictEqual([unknown.includes(missing), notFile.includes("not a file"), bare.includes("no version yet")], [true, true, true])
      const refusals = h.since(mark)
      assert.deepStrictEqual(refusals.map((line) => [line.block, line.reason]), [
        ["MCP_NOTE_REFUSED", "unknown_file"], ["MCP_NOTE_REFUSED", "not_a_file"], ["MCP_NOTE_REFUSED", "no_version"]
      ])
      assert.include(unknown, refusals[0]!.operation_id)
      assert.notInclude(JSON.stringify(refusals), missing)

      yield* h.invalid("read_note", {})
      yield* h.invalid("read_note", { fileId: created.id, contentId: idOf("a") })
      yield* h.invalid("read_note", { fileId: created.id, offset: -1 })
      yield* h.invalid("read_note", { fileId: created.id, offset: 1.5 })
      yield* h.invalid("read_note", { fileId: created.id, maxBytes: 1_023 })
      yield* h.invalid("read_note", { fileId: created.id, maxBytes: 1_000_001 })
      yield* h.invalid("read_note", { fileId: created.id, noteContentId: "abc" })
      yield* h.invalid("read_note", { contentId: "abc" })
      yield* h.invalid("read_note", { fileId: created.id, unexpected: true })
    })), 60_000)

  it.live("holds at most two notes at once: a third call waits", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const gate = yield* Deferred.make<void>()
      let holding = 0
      let most = 0
      let started = 0
      pipeline.note = () =>
        Effect.gen(function*() {
          started++
          holding++
          most = Math.max(most, holding)
          yield* Deferred.await(gate)
          holding--
          return noteRead("a note")
        })
      const h = yield* harness(pipeline)
      const sessions = [yield* h.open, yield* h.open, yield* h.open]
      // Forked one by one from this fiber, which outlives them.
      const calls = []
      for (const [index, on] of sessions.entries()) {
        calls.push(yield* Effect.forkChild(h.rpc("read_note", { contentId: idOf("abc"[index]!) }, on)))
      }
      const until = (done: () => boolean): Effect.Effect<void> =>
        Effect.suspend(() => done() ? Effect.void : Effect.sleep("10 millis").pipe(Effect.andThen(until(done))))
      yield* until(() => started >= 2)
      // Give the third call time to start, if it could.
      yield* Effect.sleep("100 millis")
      assert.deepStrictEqual([started, holding], [2, 2])
      yield* Deferred.succeed(gate, undefined)
      for (const call of calls) yield* Fiber.join(call)
      assert.deepStrictEqual([started, most], [3, 2])
    })), 60_000)
})

// ---- SPEC-094: a file in the trash gives no note, passage or processing state until it is restored -----------------

describe("the trash (SPEC-094)", () => {
  // The Lake of AC-1: A holds X and is in the trash; B1 (in the trash) and B2 share Y; Z has a file gone from its folder;
  // N has no version and is in the trash.
  const lake = Effect.fnUntraced(function*(pipeline: Fake) {
    const h = yield* harness(pipeline)
    const a = yield* h.file(idOf("a"), "a.md")
    const b1 = yield* h.file(idOf("b"), "b1.md")
    const b2 = yield* h.file(idOf("b"), "b2.md")
    yield* h.copy.run(Objects.trash({ id: a.id }))
    yield* h.copy.run(Objects.trash({ id: b1.id }))
    return { h, a, b1, b2 }
  })

  const withNotes = () => {
    const pipeline = fake()
    pipeline.views[idOf("a")] = { kind: "held", where: "intake" }
    pipeline.views[idOf("b")] = { kind: "held", where: "intake" }
    const asked: Array<string> = []
    pipeline.note = (contentId) => {
      asked.push(contentId)
      return Effect.succeed(noteRead(`# Note of ${contentId.slice(7, 9)}\n`))
    }
    return { pipeline, asked }
  }

  it.live("read_note answers file_trashed for a file or a content in the trash, reads no note for it, and serves the rest (AC-2)", () =>
    live(Effect.gen(function*() {
      const { pipeline, asked } = withNotes()
      const { h, a, b1, b2 } = yield* lake(pipeline)
      const before = h.lines.length
      for (const args of [{ fileId: a.id }, { fileId: b1.id }, { contentId: idOf("a") }]) {
        const { json, page } = yield* h.readNote(args)
        assert.strictEqual(json.found, false)
        assert.strictEqual(json.reason, "file_trashed")
        assert.isUndefined(page)
      }
      assert.deepStrictEqual(asked, [])
      const absent = h.since(before)
      assert.deepStrictEqual(absent.map((line) => [line.block, line.reason, line.importance]), [
        ["MCP_NOTE_ABSENT", "file_trashed", 9], ["MCP_NOTE_ABSENT", "file_trashed", 9], ["MCP_NOTE_ABSENT", "file_trashed", 9]
      ])
      assert.strictEqual(absent[0]!.file_id, a.id)
      assert.strictEqual(absent[2]!.file_id, undefined)
      assert.isFalse(absent.some((line) => line.block === "MCP_NOTE_READ"))
      // A content a file outside the trash holds, and that file, are served; so is a content no file holds.
      assert.isTrue((yield* h.readNote({ contentId: idOf("b") })).json.found)
      assert.isTrue((yield* h.readNote({ fileId: b2.id })).json.found)
      assert.isTrue((yield* h.readNote({ contentId: idOf("e") })).json.found)
      // The same note after a restore.
      const first = yield* h.readNote({ fileId: b2.id })
      yield* h.copy.run(Objects.restore({ id: a.id }))
      const restored = yield* h.readNote({ fileId: a.id })
      assert.isTrue(restored.json.found)
      assert.strictEqual(restored.json.note.contentId, `sha256:${sha(`# Note of aa\n`)}`)
      assert.notStrictEqual(first.json.note.contentId, restored.json.note.contentId)
    })), 60_000)

  it.live("read_note says file_trashed, not no_version, for a file with no version in the trash, and still refuses an unknown ID", () =>
    live(Effect.gen(function*() {
      const { pipeline } = withNotes()
      const { h } = yield* lake(pipeline)
      // A file with no version, which only a merge can leave so.
      const bare = "bare-file"
      yield* h.copy.run(commit(
        events.objectCreated({ id: bare, typeId: "system:file", name: "", ...remote(1) }),
        events.filePlacementStarted({ id: bare, folderId: "any-folder", path: "bare.md", ...remote(2) })
      ))
      assert.include(yield* h.refused("read_note", { fileId: bare }), "no version")
      yield* h.copy.run(Objects.trash({ id: bare }))
      const { json } = yield* h.readNote({ fileId: bare })
      assert.deepStrictEqual([json.found, json.reason, json.contentId], [false, "file_trashed", null])
      assert.include(yield* h.refused("read_note", { fileId: missing }), "No object")
    })), 60_000)

  it.live("processing leaves out files in the trash and a content whose every holder is in it, and names them in inTrash (AC-3)", () =>
    live(Effect.gen(function*() {
      const { pipeline } = withNotes()
      const { h, a, b1, b2 } = yield* lake(pipeline)
      const before = h.lines.length
      const byFiles = yield* h.processing({ fileIds: [a.id, b1.id, b2.id] })
      assert.deepStrictEqual(byFiles.versions.map((version: any) => version.fileId), [b2.id])
      assert.deepStrictEqual(byFiles.inTrash, [a.id, b1.id])
      const byContents = yield* h.processing({ contentIds: [idOf("a"), idOf("b")] })
      assert.deepStrictEqual(byContents.versions.map((version: any) => [version.fileId, version.contentId]), [[b2.id, idOf("b")]])
      assert.deepStrictEqual(byContents.inTrash, [idOf("a")])
      const mixed = yield* h.processing({ fileIds: [b1.id, a.id], contentIds: [idOf("a")] })
      assert.deepStrictEqual(mixed.versions, [])
      assert.deepStrictEqual(mixed.inTrash, [b1.id, a.id, idOf("a")])
      const plain = yield* h.processing({ fileIds: [b2.id] })
      assert.deepStrictEqual(plain.inTrash, [])
      const notHeld = yield* h.processing({ contentIds: [idOf("e")] })
      assert.deepStrictEqual([notHeld.notHeld, notHeld.inTrash], [[idOf("e")], []])
      assert.deepStrictEqual(
        h.since(before).filter((line) => line.block === "MCP_PROCESSING_READ").map((line) => line.in_trash),
        [2, 1, 3, 0, 0]
      )
      // An unknown file ID still refuses the whole call.
      assert.include(yield* h.refused("processing", { fileIds: [b2.id, missing] }), "fileIds[1]")
    })), 60_000)
})


// ---- SPEC-114: enrich_again and the flag of processing -----------------------------------------------------------------

describe("enrich_again (SPEC-114, AC-8)", () => {
  const failedService = (reason = "model_unreachable") =>
    known({ convert: { state: "done" }, describe: { state: "failed", reason }, note: { sha256: "c".repeat(64), bytes: 9 }, final: true, state: "done", stage: "describe" })
  const offered = (): Fake["views"][string] => withService(failedService())
  const parsed = (result: { content: Array<{ text: string }> }) => JSON.parse(result.content[0]!.text)

  it.live("is listed with its hints, its strict inputs and the words an agent needs, and only on an endpoint that has the service", () =>
    live(Effect.gen(function*() {
      const without = yield* harness(fake())
      assert.isUndefined((yield* without.tools).find((tool) => tool.name === "enrich_again"))
      const h = yield* harness(fake(), { page: enrichOn() })
      const read = (yield* h.tools).find((each) => each.name === "processing")!
      assert.include(read.description, "section_map_unavailable")
      assert.include(read.description, "reread the original locally")
      assert.include(read.description, "up to USD 0.50")
      const tool = (yield* h.tools).find((each) => each.name === "enrich_again")!
      assert.deepStrictEqual(tool.annotations, { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true })
      assert.strictEqual(tool.inputSchema.type, "object")
      assert.isFalse(tool.inputSchema.additionalProperties)
      assert.sameMembers(tool.inputSchema.required, ["fileId", "contentId"])
      assert.strictEqual(tool.inputSchema.properties.contentId.pattern, "^sha256:[0-9a-f]{64}$")
      for (const words of [
        "stored base", "reread the original DOCX, PDF or CSV locally", "up to USD 0.50", "daily limit for agents", "off unless the workspace's models file turns it on",
        "enrichAgain: true", "read the outcome with processing"
      ]) assert.include(tool.description, words)
    })), 60_000)

  it.live("is refused while the workspace's setting is off, touching neither the view nor the ledger, and is -32602 for an unknown field", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { page: enrichOff })
      const created = yield* h.file(idOf("a"))
      pipeline.views[idOf("a")] = offered()
      const text = yield* h.refused("enrich_again", { fileId: created.id, contentId: idOf("a") })
      assert.include(text, "mcp_enrich_again_off")
      assert.match(text, /Operation [0-9a-f-]{36}\./)
      assert.deepStrictEqual(pipeline.reprocessed, [])
      assert.isFalse(yield* (yield* FileSystem.FileSystem).exists(join(h.dataDir, ledgerFile)))
      yield* h.invalid("enrich_again", { fileId: created.id, contentId: idOf("a"), step: "full" })
      yield* h.invalid("enrich_again", { fileId: created.id })
      yield* h.invalid("enrich_again", { fileId: created.id, contentId: "sha256:short" })
    })), 60_000)

  it.live("checks the file again when the worker returns an offer after a move to the trash", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { page: enrichOn() })
      const created = yield* h.file(idOf("a"))
      const contentId = idOf("a")
      const liveClock = yield* Clock.Clock
      pipeline.states = () => h.copy.run(Objects.trash({ id: created.id })).pipe(Effect.provideService(Clock.Clock, liveClock), Effect.orDie,
        Effect.as({ availability: { state: "ready" }, versions: [{ contentId, ...offered() }] })
      )
      assert.include(yield* h.refused("enrich_again", { fileId: created.id, contentId }), "file_trashed")
      assert.isEmpty(pipeline.reprocessed)
    })), 60_000)

  it.live("is accepted for an offered version when the setting is on, with the epoch and whether it was acknowledged", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { page: enrichOn() })
      const created = yield* h.file(idOf("a"))
      pipeline.views[idOf("a")] = offered()
      const result = yield* h.call("enrich_again", { fileId: created.id, contentId: idOf("a") })
      assert.isFalse(result.isError)
      assert.lengthOf(result.content, 1)
      const answer = parsed(result as any)
      assert.deepStrictEqual({ ...answer, operationId: undefined }, {
        operationId: undefined, fileId: created.id, contentId: idOf("a"), epoch: 5, acknowledged: true
      })
      assert.match(answer.operationId, /^[0-9a-f-]{36}$/)
      assert.deepStrictEqual(pipeline.reprocessed, [[idOf("a"), "describe"]])
      const accepted = h.enrichLines.filter((line) => line.block === "ENRICH_AGAIN_ACCEPTED")
      assert.deepStrictEqual(accepted.map((line) => [line.origin, line.operation_id, line.counted_usd, line.day_total_usd]), [["mcp", answer.operationId, 0.5, 0.5]])
      // A late acknowledgement is an acceptance with no epoch.
      pipeline.reprocess = () => Effect.fail(new ReprocessRefused({ reason: "not_acknowledged", retryable: true }))
      const late = parsed((yield* h.call("enrich_again", { fileId: created.id, contentId: idOf("a") })) as any)
      assert.deepStrictEqual([late.epoch, late.acknowledged], [null, false])
    })), 60_000)

  it.live("is refused with S2's reasons and the operation ID: an unknown file, an older version, a version at work, one that is not offered, the limit", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { page: enrichOn(0.5) })
      const created = yield* h.file(idOf("a"))
      const refusal = Effect.fnUntraced(function*(fileId: string, contentId: string) {
        const text = yield* h.refused("enrich_again", { fileId, contentId })
        assert.match(text, /Operation [0-9a-f-]{36}\./)
        return text
      })
      assert.include(yield* refusal(missing, idOf("a")), "unknown_file")
      assert.include(yield* refusal(created.id, idOf("b")), "not_current")
      pipeline.views[idOf("a")] = withService(known({ final: false, describe: { state: "waiting" }, running: "describe", convert: { state: "done" }, note: { sha256: "c".repeat(64), bytes: 9 } }))
      assert.include(yield* refusal(created.id, idOf("a")), "digest_busy")
      pipeline.views[idOf("a")] = withService(known({ final: true, convert: { state: "done" }, describe: { state: "done", reason: "described" }, note: { sha256: "c".repeat(64), bytes: 9 } }))
      const notAllowed = yield* refusal(created.id, idOf("a"))
      assert.include(notAllowed, "not_allowed")
      assert.include(notAllowed, "state: ready")
      assert.deepStrictEqual(pipeline.reprocessed, [])
      // A skipped document uses the same limit. Reading its offer never starts the description.
      pipeline.views[idOf("a")] = withService(known({
        kind: "docx", final: true, convert: { state: "done" }, describe: { state: "skipped", reason: "model_not_configured" },
        note: { sha256: "c".repeat(64), bytes: 9 }
      }))
      assert.strictEqual((yield* h.processing({ fileIds: [created.id] })).versions[0].enrichAgain, true)
      assert.isEmpty(pipeline.reprocessed)
      assert.isFalse((yield* h.call("enrich_again", { fileId: created.id, contentId: idOf("a") })).isError)
      pipeline.views[idOf("a")] = withService(known({
        kind: "pdf", final: true, convert: { state: "done" }, describe: { state: "skipped", reason: "section_map_unavailable" },
        note: { sha256: "d".repeat(64), bytes: 9 }
      }))
      assert.strictEqual((yield* h.processing({ fileIds: [created.id] })).versions[0].enrichAgain, true)
      const limit = yield* refusal(created.id, idOf("a"))
      assert.include(limit, "mcp_daily_limit")
      assert.include(limit, "limitUsd: 0.5")
      assert.deepStrictEqual(pipeline.reprocessed, [[idOf("a"), "describe"]])
    })), 60_000)

  it.live("answers an error inside the server as internal_error with the operation ID, logging the file ID of the Lake's shape", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { page: enrichOn() })
      const created = yield* h.file(idOf("a"))
      pipeline.views[idOf("a")] = offered()
      pipeline.reprocess = () => Effect.die(new Error("boom"))
      const text = yield* h.refused("enrich_again", { fileId: created.id, contentId: idOf("a") })
      assert.include(text, "internal_error")
      const line = h.enrichLines.filter((each) => each.reason === "internal_error")
      assert.lengthOf(line, 1)
      assert.deepStrictEqual([line[0]!.file_id, line[0]!.importance, line[0]!.error_class], [created.id, 10, "Error"])
    })), 60_000)

  it.live("is refused ledger_unavailable, and starts nothing, when the ledger cannot be written", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const fs = yield* FileSystem.FileSystem
      const dataDir = yield* fs.makeTempDirectoryScoped()
      mkdirSync(join(dataDir, ledgerFile))
      const h = yield* harness(pipeline, { page: enrichOn(), dataDir })
      const created = yield* h.file(idOf("a"))
      pipeline.views[idOf("a")] = offered()
      const text = yield* h.refused("enrich_again", { fileId: created.id, contentId: idOf("a") })
      assert.include(text, "ledger_unavailable")
      assert.deepStrictEqual(pipeline.reprocessed, [])
    })), 60_000)

  it.live("is refused when no models check has been read, saying so without blaming the models file", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { page: { kind: "not_checked" } })
      const created = yield* h.file(idOf("a"))
      const text = yield* h.refused("enrich_again", { fileId: created.id, contentId: idOf("a") })
      assert.include(text, "mcp_enrich_again_off")
      assert.include(text, "can't be known")
      assert.notInclude(text, "models file")
    })), 60_000)

  it.live("offers the same eligible final versions through processing and the web column", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const rows: Array<[string, Fake["views"][string], boolean]> = [
        ["a", withService(failedService("model_timeout")), true],
        ["b", withService(known({ convert: { state: "done" }, describe: { state: "done", reason: "described_capped" }, note: { sha256: "c".repeat(64), bytes: 9 }, final: true })), true],
        ["c", withService(known({ convert: { state: "done" }, describe: { state: "done", reason: "described" }, note: { sha256: "c".repeat(64), bytes: 9 }, final: true })), false],
        ["d", withService(failedService("section_map_invalid")), false],
        ["e", withService(known({ convert: { state: "done" }, describe: { state: "skipped", reason: "model_not_configured" }, note: { sha256: "c".repeat(64), bytes: 9 }, final: true })), true],
        ["f", withService(known({ ...failedService(), final: false })), false]
      ]
      const files: Array<string> = []
      for (const [letter, view] of rows) {
        files.push((yield* h.file(idOf(letter))).id)
        pipeline.views[idOf(letter)] = view
      }
      const answer = yield* h.processing({ fileIds: files })
      assert.deepStrictEqual(
        answer.versions.map((version: any) => version.enrichAgain),
        rows.map(([, , expected]) => expected ? true : undefined)
      )
      // Present only when true: the other versions have no such field.
      answer.versions.forEach((version: any, index: number) => assert.strictEqual("enrichAgain" in version, rows[index]![2]))
      // The web app's route says the same.
      const column = yield* h.column(files.map((id, index) => ({ fileId: id, contentId: idOf(rows[index]![0]) })))
      assert.deepStrictEqual(column.versions.map((version: any) => version.enrichAgain), answer.versions.map((version: any) => version.enrichAgain))
    })), 60_000)
})

it.live("projects description starts by file and content exactly as the HTTP reader does", () =>
  live(Effect.gen(function*() {
    const pipeline = fake()
    const h = yield* harness(pipeline)
    const file = yield* h.file(idOf("a"))
    for (const [epoch, count] of [[0, 3], [12, 0], [18, 1]] as const) {
      pipeline.views[idOf("a")] = withService(known({
        convert: { state: "done" }, final: true, note: { sha256: "c".repeat(64), bytes: 9 }, epoch, attempts: { convert: 2, describe: count },
        describe: count === 0 ? { state: "skipped", reason: "egress_not_allowed" } :
          count === 1 ? { state: "done", reason: "described_capped" } : { state: "failed", reason: "attempts_exhausted" }
      }))
      for (const response of [
        yield* h.processing({ fileIds: [file.id] }),
        yield* h.processing({ contentIds: [idOf("a")] }),
        yield* h.column([{ fileId: file.id, contentId: idOf("a") }])
      ]) {
        const version = response.versions[0]
        assert.deepStrictEqual(version.descriptionAttempts, { epoch, count })
        assert.strictEqual(version.enrichAgain, count === 0 ? undefined : true)
        assert.strictEqual(version.state, count === 1 ? "ready" : "ready_base")
      }
    }
    assert.isEmpty(pipeline.reprocessed)
  })), 60_000)
