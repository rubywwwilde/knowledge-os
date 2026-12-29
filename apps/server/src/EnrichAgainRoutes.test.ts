// `POST /processing/enrich-again` (SPEC-114, S2, AC-6): the door's checks, the answers and their headers, and that a refused request never
// reaches the view's `reprocess`. The service behind is the real `EnrichAgain` over a fake pipeline view and an invented Lake. The wall
// between two workspaces is tested where the server builds them: WorkspacesWiring.test.ts.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Clock, ConfigProvider, Effect, FileSystem, Layer, type Scope } from "effect"
import { HttpRouter } from "effect/http"
import { TestClock } from "effect/testing"
import { vi } from "vitest"
import { EnrichAgain } from "./EnrichAgain.ts"
import { EnrichAgainRoutes, maxBody } from "./EnrichAgainRoutes.ts"
import { decodePage } from "./ModelConfigCheck.ts"
import { ModelsPageCheck } from "./Pipeline.ts"
import { type Availability, PipelineView, ReprocessRefused, type ServiceView, type VersionView } from "./PipelineView.ts"
import { freshHistory, serverCopy } from "./testing.ts"

// When the models check was read: a fixed time, made outside Effect code.
const readAt = new Date(0)
const idOf = (letter: string) => `sha256:${letter.repeat(64)}`
const note = { sha256: "b".repeat(64), bytes: 12 }
type Known = Extract<ServiceView, { known: true }>
const known = (over: Partial<Known> = {}): Known => ({
  known: true, itemId: "item-1", epoch: 1, kind: "text", final: true, state: "done", stage: "describe", reason: "",
  convert: { state: "done" }, describe: { state: "failed", reason: "model_unreachable" }, note, running: null, ...over
})

type Line = Record<string, any>
type Fake = {
  availability: Availability
  service: VersionView["service"]
  handOff: VersionView["handOff"]
  reprocess: (contentId: string) => ReturnType<PipelineView["Service"]["reprocess"]>
  reprocessed: Array<[string, string]>
}
const fake = (): Fake => ({
  availability: { state: "ready" },
  service: known(),
  handOff: { kind: "given" },
  reprocess: (contentId) => Effect.succeed({ contentId, step: "describe", baseline: 3, epoch: 8 }),
  reprocessed: []
})

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const harness = Effect.fnUntraced(function*(pipeline: Fake) {
  const fs = yield* FileSystem.FileSystem
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const clock = yield* TestClock.make()
  const dataDir = yield* fs.makeTempDirectoryScoped()
  const view = Layer.mock(PipelineView)({
    availability: Effect.sync(() => pipeline.availability),
    states: (versions) => Effect.sync(() => ({
      availability: pipeline.availability,
      versions: versions.map((version): VersionView => ({
        contentId: version.contentId, handOff: pipeline.handOff, ...(pipeline.service === undefined ? {} : { service: pipeline.service })
      }))
    })),
    reprocess: (contentId, step) => {
      pipeline.reprocessed.push([contentId, step])
      return pipeline.reprocess(contentId)
    }
  })
  const models = Layer.succeed(ModelsPageCheck, ModelsPageCheck.of({
    latest: Effect.succeed({ kind: "read", check: decodePage({ jobs: [] }), at: readAt })
  }))
  const again = EnrichAgain.layer.pipe(Layer.provide([
    Layer.succeedContext(copy.context), view, models, Layer.succeed(Clock.Clock, clock),
    ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: dataDir })), NodeServices.layer
  ]))
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        EnrichAgainRoutes.pipe(Layer.provide([again, NodeHttpServer.layerHttpServices])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  const lines: Array<Line> = []
  yield* Effect.acquireRelease(
    Effect.sync(() =>
      vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const text of String(chunk).split("\n")) {
          if (text === "") continue
          try {
            const record = JSON.parse(text)
            if (record.function === "EnrichAgain") lines.push(record)
          } catch {
            // Not one of ours.
          }
        }
        return true
      })
    ),
    (spy) => Effect.sync(() => spy.mockRestore())
  )
  const send = (body: unknown, init: { contentType?: string | null; raw?: string; host?: string } = {}) =>
    Effect.promise(async () => {
      const headers: Record<string, string> = { host: init.host ?? "127.0.0.1:8100" }
      if (init.contentType !== null) headers["content-type"] = init.contentType ?? "application/json"
      const response = await handler(new Request("http://127.0.0.1/processing/enrich-again", {
        method: "POST", headers, body: init.raw ?? JSON.stringify(body)
      }))
      const text = await response.text()
      return { status: response.status, json: JSON.parse(text) as any, headers: response.headers, text }
    })
  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path: `file-${++made}.txt` },
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  return { copy, send, file, lines }
})

describe("POST /processing/enrich-again", () => {
  it.live("refuses a body that is not JSON-typed, malformed, too large or too wide, before the view is asked", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const good = { fileId: created.id, contentId: idOf("a") }
      const plain = yield* h.send(good, { contentType: "text/plain" })
      assert.strictEqual(plain.status, 415)
      assert.deepStrictEqual(
        (yield* h.send(good, { contentType: null })).status, 415
      )
      for (
        const body of [
          {}, { fileId: created.id }, { contentId: idOf("a") }, { ...good, extra: 1 }, [], null, 3,
          { fileId: "x".repeat(65), contentId: idOf("a") }, { fileId: 5, contentId: idOf("a") }
        ]
      ) {
        const answer = yield* h.send(body)
        assert.deepStrictEqual([answer.status, answer.json.reason], [400, "malformed_body"], JSON.stringify(body))
      }
      assert.strictEqual((yield* h.send(undefined, { raw: "{not json" })).json.reason, "malformed_body")
      const big = yield* h.send(undefined, { raw: JSON.stringify({ ...good, pad: "p".repeat(maxBody) }) })
      assert.deepStrictEqual([big.status, big.json.reason], [400, "malformed_body"])
      for (const contentId of ["sha256:ABC", `sha256:${"A".repeat(64)}`, "a".repeat(64), `sha256:${"a".repeat(63)}`]) {
        const answer = yield* h.send({ fileId: created.id, contentId })
        assert.deepStrictEqual([answer.status, answer.json.reason], [400, "invalid_content_id"], contentId)
      }
      assert.deepStrictEqual(pipeline.reprocessed, [])
    })))

  it.live("answers 404, 409 and 503 for what S2 refuses, without calling reprocess, every answer with no-store and an operation ID", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const current = yield* h.file(idOf("a"))
      const trashed = yield* h.file(idOf("b"))
      yield* h.copy.run(Objects.trash({ id: trashed.id }))
      const answers: Array<[string, any]> = []
      const ask = Effect.fnUntraced(function*(fileId: string, contentId: string) {
        const answer = yield* h.send({ fileId, contentId })
        assert.strictEqual(answer.headers.get("cache-control"), "no-store")
        assert.match(answer.headers.get("x-operation-id") ?? "", /^[0-9a-f-]{36}$/)
        answers.push([String(answer.status), answer.json])
        return answer
      })
      assert.deepStrictEqual((yield* ask("nothing", idOf("a"))).json.reason, "unknown_file")
      assert.strictEqual((yield* ask("nothing", idOf("a"))).status, 404)
      assert.deepStrictEqual([(yield* ask(trashed.id, idOf("b"))).status, answers.at(-1)![1].reason], [409, "file_trashed"])
      assert.deepStrictEqual([(yield* ask(current.id, idOf("c"))).status, answers.at(-1)![1].reason], [409, "not_current"])
      pipeline.availability = { state: "down", reason: "startup_timeout" }
      assert.strictEqual((yield* ask(current.id, idOf("a"))).status, 503)
      pipeline.availability = { state: "ready" }
      pipeline.service = known({ final: false, describe: { state: "waiting" }, running: "describe" })
      const busy = yield* ask(current.id, idOf("a"))
      assert.deepStrictEqual([busy.status, busy.json.reason], [409, "digest_busy"])
      // A final version nothing failed in, and one that is not watched (not final): `not_allowed`, with where it stands.
      pipeline.service = known({ describe: { state: "done", reason: "described" } })
      const ready = yield* ask(current.id, idOf("a"))
      assert.deepStrictEqual([ready.status, ready.json.reason, ready.json.state, ready.json.why], [409, "not_allowed", "ready", undefined])
      pipeline.service = undefined
      pipeline.handOff = { kind: "not_handed_over", reason: "not_watched" }
      const unwatched = yield* ask(current.id, idOf("a"))
      assert.deepStrictEqual([unwatched.status, unwatched.json.reason, unwatched.json.state, unwatched.json.why], [409, "not_allowed", "not_watched", "not_watched"])
      for (const [, body] of answers) assert.isString(body.message)
      assert.deepStrictEqual(pipeline.reprocessed, [])
      const refusals = h.lines.filter((each) => each.block === "ENRICH_AGAIN_REFUSED")
      assert.lengthOf(refusals, answers.length)
      assert.lengthOf(h.lines.filter((each) => each.block === "ENRICH_AGAIN_ACCEPTED"), 0)
    })))

  it.live("calls reprocess once for an offered version and answers 202 with the epoch; a late acknowledgement is 202 too", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const answer = yield* h.send({ fileId: created.id, contentId: idOf("a") })
      assert.strictEqual(answer.status, 202)
      assert.deepStrictEqual(answer.json, { contentId: idOf("a"), epoch: 8, acknowledged: true })
      assert.strictEqual(answer.headers.get("cache-control"), "no-store")
      assert.deepStrictEqual(pipeline.reprocessed, [[idOf("a"), "describe"]])
      pipeline.reprocess = () => Effect.fail(new ReprocessRefused({ reason: "not_acknowledged", retryable: true }))
      const late = yield* h.send({ fileId: created.id, contentId: idOf("a") })
      assert.strictEqual(late.status, 202)
      assert.deepStrictEqual([late.json.contentId, late.json.epoch, late.json.acknowledged], [idOf("a"), null, false])
      assert.isString(late.json.message)
      pipeline.reprocess = (contentId) => Effect.succeed({ contentId, step: "describe", baseline: 3, epoch: null })
      assert.deepStrictEqual((yield* h.send({ fileId: created.id, contentId: idOf("a") })).json.epoch, null)
      // A capped note is offered as a failed one is.
      pipeline.service = known({ describe: { state: "done", reason: "described_capped" } })
      assert.strictEqual((yield* h.send({ fileId: created.id, contentId: idOf("a") })).status, 202)
      // One line per request, none with a path or a file's name.
      const lines = h.lines.filter((each) => each.block.startsWith("ENRICH_AGAIN_"))
      assert.lengthOf(lines, 4)
      assert.isFalse(JSON.stringify(lines).includes("file-1.txt"))
    })))

  it.live("asks for one description for a document missing sections and never orders an unconditional conversion", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const contentId = idOf("a")
      const request = { fileId: (yield* h.file(contentId)).id, contentId }
      const describe = { state: "skipped", reason: "section_map_unavailable" } as const
      pipeline.service = known({ kind: "media", describe })
      assert.strictEqual((yield* h.send(request)).json.reason, "not_allowed")
      pipeline.service = known({ kind: "csv", describe })
      assert.strictEqual((yield* h.send(request)).status, 202)
      assert.deepStrictEqual(pipeline.reprocessed, [[contentId, "describe"]])
    })))

  it.live("only describes a skipped text on request and respects the pipeline's current authorization", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.service = known({ describe: { state: "skipped", reason: "model_not_configured" } })
      const h = yield* harness(pipeline)
      const contentId = idOf("a")
      const request = { fileId: (yield* h.file(contentId)).id, contentId }
      assert.isEmpty(pipeline.reprocessed)
      const accept = pipeline.reprocess
      for (const reason of ["model_not_configured", "egress_not_allowed", "base_unavailable"]) {
        pipeline.reprocess = () => Effect.fail(new ReprocessRefused({ reason, retryable: false }))
        const answer = yield* h.send(request)
        assert.deepStrictEqual([answer.status, answer.json.reason], [409, reason])
      }
      pipeline.reprocess = accept
      assert.strictEqual((yield* h.send(request)).status, 202)
      assert.deepStrictEqual(pipeline.reprocessed, Array(4).fill([contentId, "describe"]))
      pipeline.service = known({ final: false, describe: { state: "waiting" }, running: "describe" })
      assert.strictEqual((yield* h.send(request)).json.reason, "digest_busy")
      assert.lengthOf(pipeline.reprocessed, 4)
    })))

  it.live("maps the view's other answers: 409 for its refusals, 503 for an availability that changed, 502 for a code it does not know", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const refuse = (reason: string) => () => Effect.fail(new ReprocessRefused({ reason, retryable: false }))
      const table: Array<[string, number]> = [
        ["digest_busy", 409], ["epoch_not_final", 409], ["base_unavailable", 409], ["model_not_configured", 409],
        ["egress_not_allowed", 409], ["speech_text_not_authorized", 409], ["pipeline_unavailable", 503], ["unheard_of", 502]
      ]
      for (const [reason, status] of table) {
        pipeline.reprocess = refuse(reason)
        const answer = yield* h.send({ fileId: created.id, contentId: idOf("a") })
        assert.deepStrictEqual([answer.status, answer.json.reason], [status, reason], reason)
        assert.isString(answer.json.message)
      }
      const lines = h.lines.filter((each) => each.block === "ENRICH_AGAIN_REFUSED")
      assert.deepStrictEqual(lines.map((each) => each.status), table.map(([, status]) => status))
      assert.strictEqual(lines.at(-1)!.importance, 10)
    })))
})
