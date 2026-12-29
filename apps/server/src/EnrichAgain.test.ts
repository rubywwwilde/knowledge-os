// The request behind "Enrich again" (SPEC-114, S2 and S3): its checks in order, the answers of the view, the agents' setting and the
// ledger of their daily limit (AC-11). The pipeline view is a fake that counts what is asked of it; the Lake is a copy with invented
// files; the clock is the test clock; the data directory is a temporary one.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Clock, ConfigProvider, Context, Effect, FileSystem, Layer, type Scope } from "effect"
import { TestClock } from "effect/testing"
import { mkdirSync } from "node:fs"
import { DatabaseSync } from "node:sqlite"
import { join } from "node:path"
import { vi } from "vitest"
import { EnrichAgain, ledgerFile, loggedFileId, type Origin } from "./EnrichAgain.ts"
import { decodePage } from "./ModelConfigCheck.ts"
import { type ModelsPageState, ModelsPageCheck } from "./Pipeline.ts"
import {
  type Availability, PipelineView, ReprocessRefused, type ServiceView, type VersionView
} from "./PipelineView.ts"
import { makePipelineQueue, noStatusReads } from "./PipelineQueue.ts"
import { freshHistory, serverCopy, updater } from "./testing.ts"

// When the models check was read: a fixed time, made outside Effect code.
const readAt = new Date(0)
const idOf = (letter: string) => `sha256:${letter.repeat(64)}`
const note = { sha256: "b".repeat(64), bytes: 12 }

type Known = Extract<ServiceView, { known: true }>
const known = (over: Partial<Known> = {}): Known => ({
  known: true, itemId: "item-1", epoch: 1, kind: "docx", final: true, state: "done", stage: "describe", reason: "",
  convert: { state: "done" }, describe: { state: "waiting" }, note, running: null, ...over
})
// The states the service can say of a version, by name.
const failed = (reason = "model_unreachable"): VersionView["service"] => known({ describe: { state: "failed", reason } })
const capped = (): VersionView["service"] => known({ describe: { state: "done", reason: "described_capped" } })
const described = (): VersionView["service"] => known({ describe: { state: "done", reason: "described" } })
const enriching = (): VersionView["service"] => known({ final: false, describe: { state: "waiting" } })

type Line = Record<string, any>

// What the fake pipeline says and what was asked of it; a test changes it between calls.
type Fake = {
  availability: Availability
  service: VersionView["service"]
  handOff: VersionView["handOff"]
  awaitingHandoff?: true
  reprocess: (contentId: string, step: string) => ReturnType<PipelineView["Service"]["reprocess"]>
  asked: { availability: number; states: number; reprocess: Array<[string, string]> }
}
const fake = (): Fake => ({
  availability: { state: "ready" },
  service: failed(),
  handOff: { kind: "given" },
  reprocess: (contentId) => Effect.succeed({ contentId, step: "describe", baseline: 4, epoch: 9 }),
  asked: { availability: 0, states: 0, reprocess: [] }
})

const checkWith = (jobs: ReadonlyArray<object>): ModelsPageState =>
  ({ kind: "read", check: decodePage({ jobs }), at: readAt })
const enabled = (limit?: number) =>
  checkWith([{ job: "harness_generate", mcp_enrich_again: true, mcp_spend_per_day: limit ?? 2 }])
const off = checkWith([{ job: "harness_generate", mcp_enrich_again: false, mcp_spend_per_day: null }])

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

// EnrichAgain log lines captured for the length of the test.
const capture = Effect.acquireRelease(
  Effect.sync(() => {
    const lines: Array<Line> = []
    const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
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
    return { lines, spy }
  }),
  ({ spy }) => Effect.sync(() => spy.mockRestore())
)

const harness = Effect.fnUntraced(function*(pipeline: Fake, page: { current: ModelsPageState } = { current: enabled() }) {
  const fs = yield* FileSystem.FileSystem
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const clock = yield* TestClock.make()
  const dataDir = yield* fs.makeTempDirectoryScoped()
  const { lines } = yield* capture
  const view = Layer.mock(PipelineView)({
    availability: Effect.sync(() => { pipeline.asked.availability++; return pipeline.availability }),
    states: (versions) => Effect.sync(() => {
      pipeline.asked.states++
      return {
        availability: pipeline.availability,
        versions: versions.map((version): VersionView => ({
          contentId: version.contentId, handOff: pipeline.handOff, ...(pipeline.awaitingHandoff === true ? { awaitingHandoff: true as const } : {}), ...(pipeline.service === undefined ? {} : { service: pipeline.service })
        }))
      }
    }),
    reprocess: (contentId, step) => {
      pipeline.asked.reprocess.push([contentId, step])
      return pipeline.reprocess(contentId, step)
    }
  })
  const models = Layer.succeed(ModelsPageCheck, ModelsPageCheck.of({ latest: Effect.sync(() => page.current) }))
  // The service over a data directory: built again over the same one, it finds the ledger as it was left.
  const build = (directory: string) =>
    Layer.build(EnrichAgain.layer.pipe(Layer.provide([
      Layer.succeedContext(copy.context), view, models, Layer.succeed(Clock.Clock, clock),
      ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: directory })), NodeServices.layer
    ]))).pipe(Effect.map((context) => Context.get(context, EnrichAgain)))
  const service = yield* build(dataDir)
  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path: `file-${++made}.docx` },
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  const ask = (origin: Origin, fileId: string, contentId: string) => service.ask(origin, fileId, contentId).pipe(Effect.flip)
  const accepted = (origin: Origin, fileId: string, contentId: string) => service.ask(origin, fileId, contentId)
  // The ledger as the file holds it, read apart.
  const ledger = (directory = dataDir) => {
    const database = new DatabaseSync(join(directory, ledgerFile), { readOnly: true })
    try {
      return database.prepare("SELECT day, usd, at, operation_id FROM reservations").all() as Array<{ day: string; usd: number; at: string; operation_id: string }>
    } finally {
      database.close()
    }
  }
  return { copy, clock, dataDir, lines, service, build, ask, accepted, file, ledger, pipeline, page }
})

describe("S2: the checks, in order", () => {
  it.live("accepts an offered version from the web, asks the view once for a describe, and logs it without a name or path", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const answer = yield* h.accepted("web", created.id, idOf("a"))
      assert.deepStrictEqual({ ...answer, operationId: undefined }, { operationId: undefined, contentId: idOf("a"), epoch: 9, acknowledged: true })
      assert.deepStrictEqual(pipeline.asked.reprocess, [[idOf("a"), "describe"]])
      const [line] = h.lines.filter((each) => each.block === "ENRICH_AGAIN_ACCEPTED")
      assert.deepStrictEqual(
        [line!.operation_id, line!.origin, line!.file_id, line!.digest, line!.baseline, line!.epoch, line!.acknowledged, line!.importance],
        [answer.operationId, "web", created.id, "a".repeat(64), 4, 9, true, 9]
      )
      assert.notProperty(line!, "counted_usd")
      assert.isFalse(JSON.stringify(h.lines).includes("file-1.docx"))
    })))

  it.live("offers a capped note too, and refuses in S2's order without ever asking the view to reprocess", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.service = capped()
      const h = yield* harness(pipeline)
      const current = yield* h.file(idOf("a"))
      const trashed = yield* h.file(idOf("b"))
      yield* h.copy.run(Objects.trash({ id: trashed.id }))
      const notFile = yield* h.copy.run(Objects.create({ name: "not a file" }))
      const refusal = Effect.fnUntraced(function*(fileId: string, contentId: string) {
        const error = yield* h.ask("web", fileId, contentId)
        return { reason: error.reason, status: error.status, details: error.details }
      })
      // 3
      assert.deepStrictEqual(yield* refusal("nothing", idOf("a")), { reason: "unknown_file", status: 404, details: undefined })
      assert.strictEqual((yield* refusal(notFile.id, idOf("a"))).reason, "unknown_file")
      // 4
      assert.strictEqual((yield* refusal(trashed.id, idOf("b"))).reason, "file_trashed")
      // 5
      assert.deepStrictEqual(yield* refusal(current.id, idOf("c")), { reason: "not_current", status: 409, details: undefined })
      assert.strictEqual(pipeline.asked.availability, 0)
      // 6
      pipeline.availability = { state: "starting" }
      assert.deepStrictEqual(yield* refusal(current.id, idOf("a")), { reason: "pipeline_unavailable", status: 503, details: undefined })
      assert.strictEqual(pipeline.asked.states, 0)
      pipeline.availability = { state: "ready" }
      // 7: a version in progress, and one the worker is on
      pipeline.service = enriching()
      assert.strictEqual((yield* refusal(current.id, idOf("a"))).reason, "digest_busy")
      pipeline.service = known({ final: false, running: "describe", describe: { state: "waiting" } })
      assert.strictEqual((yield* refusal(current.id, idOf("a"))).reason, "digest_busy")
      pipeline.service = known({ convert: { state: "waiting" }, final: false })
      assert.strictEqual((yield* refusal(current.id, idOf("a"))).reason, "digest_busy")
      // 8: a final version nothing failed in, and a version that is not final and not in progress
      pipeline.service = described()
      assert.deepStrictEqual(yield* refusal(current.id, idOf("a")), {
        reason: "not_allowed", status: 409, details: { state: "ready" }
      })
      pipeline.service = failed("section_map_invalid")
      assert.deepStrictEqual((yield* refusal(current.id, idOf("a"))).details, { state: "ready_base", why: "section_map_invalid" })
      pipeline.service = known({ kind: "media", describe: { state: "skipped", reason: "model_not_configured" } })
      assert.strictEqual((yield* refusal(current.id, idOf("a"))).reason, "not_allowed")
      pipeline.service = undefined
      pipeline.handOff = { kind: "not_handed_over", reason: "not_watched" }
      assert.deepStrictEqual(yield* refusal(current.id, idOf("a")), {
        reason: "not_allowed", status: 409, details: { state: "not_watched", why: "not_watched" }
      })
      assert.deepStrictEqual(pipeline.asked.reprocess, [])
      // Each refusal is one line, with no path or text, importance 9.
      const refusals = h.lines.filter((each) => each.block === "ENRICH_AGAIN_REFUSED")
      assert.deepStrictEqual(refusals.map((each) => each.reason), [
        "unknown_file", "unknown_file", "file_trashed", "not_current", "pipeline_unavailable", "digest_busy", "digest_busy", "digest_busy",
        "not_allowed", "not_allowed", "not_allowed", "not_allowed"
      ])
      assert.isTrue(refusals.every((each) => each.importance === 9 && each.origin === "web"))
      assert.deepStrictEqual(
        refusals.filter((each) => each.reason === "not_allowed").map((each) => [each.state, each.why]),
        [["ready", undefined], ["ready_base", "section_map_invalid"], ["ready_base", "model_not_configured"], ["not_watched", "not_watched"]]
      )
      // A capped, final, idle version is accepted.
      pipeline.service = capped()
      pipeline.handOff = { kind: "given" }
      assert.isTrue((yield* h.accepted("web", current.id, idOf("a"))).acknowledged)
      assert.lengthOf(h.lines.filter((each) => each.block === "ENRICH_AGAIN_ACCEPTED"), 1)
    })))

  it.live("answers what the view answers: its refusals as 409, 503 and 502, and a late acknowledgement as an acceptance", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      const refuse = (reason: string, retryable = false) => () => Effect.fail(new ReprocessRefused({ reason, retryable }))
      const table: Array<[string, number]> = [
        ["digest_busy", 409], ["epoch_not_final", 409], ["base_unavailable", 409], ["model_not_configured", 409],
        ["egress_not_allowed", 409], ["speech_text_not_authorized", 409], ["key_missing", 409], ["key_file_unsafe", 409], ["model_key_refused", 409],
        ["pipeline_unavailable", 503], ["something_new", 502]
      ]
      for (const [reason, status] of table) {
        pipeline.reprocess = refuse(reason)
        const error = yield* h.ask("web", created.id, idOf("a"))
        assert.deepStrictEqual([error.reason, error.status], [reason, status], reason)
        if (reason === "model_key_refused") assert.match(error.message, /says where it is kept and what to do after you replace it\. Then ask again\.$/u)
      }
      assert.lengthOf(pipeline.asked.reprocess, table.length)
      // An unknown code is the server's: importance 10 with the class; the known refusals are 9.
      const lines = h.lines.filter((each) => each.block === "ENRICH_AGAIN_REFUSED")
      assert.deepStrictEqual(lines.map((each) => each.importance), [9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 10])
      assert.strictEqual(lines[10]!.error_class, "ReprocessRefused")
      // The queue's late answer: asked, not acknowledged, no epoch.
      pipeline.reprocess = refuse("not_acknowledged", true)
      const late = yield* h.accepted("web", created.id, idOf("a"))
      assert.deepStrictEqual({ ...late, operationId: undefined }, { operationId: undefined, contentId: idOf("a"), epoch: null, acknowledged: false })
      const accepted = h.lines.filter((each) => each.block === "ENRICH_AGAIN_ACCEPTED")
      assert.deepStrictEqual(accepted.map((each) => [each.acknowledged, each.epoch, each.baseline]), [[false, "-", "-"]])
      // The service has it queued: an acceptance with no epoch yet.
      pipeline.reprocess = (contentId) => Effect.succeed({ contentId, step: "describe", baseline: 5, epoch: null })
      assert.strictEqual((yield* h.accepted("web", created.id, idOf("a"))).epoch, null)
    })))

  it.live("gives not_allowed, with its state and why, to a version the service does not know after a minute, and busy only to one at work", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      pipeline.service = { known: false } as VersionView["service"]
      // The clock of production reads milliseconds since 1970; the test clock starts at 0, so it is moved on a minute.
      yield* h.clock.adjust("2 minutes")
      const error = yield* h.ask("web", created.id, idOf("a"))
      assert.deepStrictEqual([error.reason, error.status, error.details], ["not_allowed", 409, { state: "not_handed_over", why: "not_handed_yet" }])
      assert.deepStrictEqual(pipeline.asked.reprocess, [])
    })))

  it.live("calls a version being handed over busy, and one not handed over for a minute not_allowed", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      yield* h.clock.adjust("2 minutes")
      pipeline.service = { known: false } as VersionView["service"]
      pipeline.handOff = { kind: "held", where: "submitting" } as VersionView["handOff"]
      assert.strictEqual((yield* h.ask("web", created.id, idOf("a"))).reason, "digest_busy")
      pipeline.handOff = { kind: "given" }
      pipeline.awaitingHandoff = true
      assert.strictEqual((yield* h.ask("web", created.id, idOf("a"))).reason, "digest_busy")
      delete pipeline.awaitingHandoff
      assert.strictEqual((yield* h.ask("web", created.id, idOf("a"))).reason, "not_allowed")
    })))

  it("logs a file ID only in the Lake's shape", () => {
    assert.strictEqual(loggedFileId("01a27a80-84ee-7288-86d0-0b994649266c"), "01a27a80-84ee-7288-86d0-0b994649266c")
    for (const text of ["my private words", "", "x".repeat(64), "01A27A80-84EE-7288-86D0-0B994649266C"]) assert.strictEqual(loggedFileId(text), "-")
    assert.strictEqual(loggedFileId(undefined), "-")
  })

  it.live("logs a file ID only in the Lake's shape: the client's own text is never in a line", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      yield* h.ask("web", "my private words", idOf("a"))
      const real = "01a27a80-84ee-7288-86d0-0b994649266c"
      yield* h.ask("web", real, idOf("a"))
      const refused = h.lines.filter((each) => each.block === "ENRICH_AGAIN_REFUSED")
      assert.deepStrictEqual(refused.map((each) => each.file_id), ["-", real])
      assert.isFalse(JSON.stringify(h.lines).includes("private"))
    })))

  it.live("says a reservation it could not give back, keeps the refusal as it was, and the line names the operation", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { current: enabled(2) })
      const created = yield* h.file(idOf("a"))
      pipeline.reprocess = () => Effect.sync(() => {
        // The ledger goes away between the reservation and its release.
        const database = new DatabaseSync(join(h.dataDir, ledgerFile))
        database.exec("DROP TABLE reservations")
        database.close()
      }).pipe(Effect.andThen(Effect.fail(new ReprocessRefused({ reason: "base_unavailable", retryable: false }))))
      const error = yield* h.ask("mcp", created.id, idOf("a"))
      assert.strictEqual(error.reason, "base_unavailable")
      const failed = h.lines.filter((each) => each.block === "ENRICH_AGAIN_RELEASE_FAILED")
      assert.lengthOf(failed, 1)
      assert.deepStrictEqual([failed[0]!.operation_id, failed[0]!.importance], [error.operationId, 10])
      assert.isString(failed[0]!.error_class)
    })))

  it.live("asks the view's states once per request, for the one version", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      yield* h.accepted("web", created.id, idOf("a"))
      assert.strictEqual(pipeline.asked.states, 1)
    })))
})

describe("S3 and AC-11: the agents' setting and daily limit", () => {
  it.live("refuses an agent while no check has been read, and while the setting is off, without touching the view or the ledger", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const page = { current: { kind: "not_checked" } as ModelsPageState }
      const h = yield* harness(pipeline, page)
      const created = yield* h.file(idOf("a"))
      const notChecked = yield* h.ask("mcp", created.id, idOf("a"))
      assert.deepStrictEqual([notChecked.reason, notChecked.status], ["mcp_enrich_again_off", 409])
      // The wording says the setting can't be known now, and does not blame the models file.
      assert.include(notChecked.message, "can't be known")
      assert.notInclude(notChecked.message, "models file")
      for (const other of [{ kind: "disabled" }, { kind: "check_failed", reason: "model_config_check_failed", at: readAt }] as const) {
        page.current = other
        assert.strictEqual((yield* h.ask("mcp", created.id, idOf("a"))).reason, "mcp_enrich_again_off")
      }
      page.current = off
      const refused = yield* h.ask("mcp", created.id, idOf("a"))
      assert.strictEqual(refused.reason, "mcp_enrich_again_off")
      assert.include(refused.message, "models file")
      // An unknown file is not looked up before the setting: nothing is said of it.
      assert.strictEqual((yield* h.ask("mcp", "nothing", idOf("a"))).reason, "mcp_enrich_again_off")
      assert.deepStrictEqual(pipeline.asked, { availability: 0, states: 0, reprocess: [] })
      // No ledger was made: only an agent that passed the setting opens it.
      assert.isFalse(yield* (yield* FileSystem.FileSystem).exists(join(h.dataDir, ledgerFile)))
      // The web is not held by the setting.
      assert.isTrue((yield* h.accepted("web", created.id, idOf("a"))).acknowledged)
    })))

  it.live("counts each accepted agent call at USD 0.50 in the ledger, refuses the one past the limit, and the web writes none", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { current: enabled(2) })
      const created = yield* h.file(idOf("a"))
      yield* h.accepted("web", created.id, idOf("a"))
      assert.isFalse(yield* (yield* FileSystem.FileSystem).exists(join(h.dataDir, ledgerFile)))
      const totals: Array<number> = []
      for (let call = 0; call < 4; call++) {
        const answer = yield* h.accepted("mcp", created.id, idOf("a"))
        assert.isTrue(answer.acknowledged)
        totals.push(h.ledger().reduce((sum, row) => sum + row.usd, 0))
      }
      assert.deepStrictEqual(totals, [0.5, 1, 1.5, 2])
      const rows = h.ledger()
      assert.deepStrictEqual(Object.keys(rows[0]!).sort(), ["at", "day", "operation_id", "usd"])
      const accepted = h.lines.filter((each) => each.block === "ENRICH_AGAIN_ACCEPTED" && each.origin === "mcp")
      assert.deepStrictEqual(accepted.map((each) => [each.counted_usd, each.day_total_usd]), [[0.5, 0.5], [0.5, 1], [0.5, 1.5], [0.5, 2]])
      assert.deepStrictEqual(accepted.map((each) => each.operation_id), rows.map((row) => row.operation_id))
      const fifth = yield* h.ask("mcp", created.id, idOf("a"))
      assert.deepStrictEqual([fifth.reason, fifth.status, fifth.details], ["mcp_daily_limit", 409, { limitUsd: 2, spentUsd: 2 }])
      assert.lengthOf(h.ledger(), 4)
      assert.lengthOf(pipeline.asked.reprocess, 5)
      const line = h.lines.filter((each) => each.block === "ENRICH_AGAIN_REFUSED").at(-1)!
      assert.deepStrictEqual([line.reason, line.limit_usd, line.day_total_usd, line.status], ["mcp_daily_limit", 2, 2, 409])
    })))

  it.live("keeps the count across a rebuilt service over the same directory, and starts a new day's count tomorrow", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { current: enabled(1) })
      const created = yield* h.file(idOf("a"))
      yield* h.accepted("mcp", created.id, idOf("a"))
      yield* h.accepted("mcp", created.id, idOf("a"))
      assert.strictEqual((yield* h.ask("mcp", created.id, idOf("a"))).reason, "mcp_daily_limit")
      // The service rebuilt over the same directory still refuses.
      const rebuilt = yield* h.build(h.dataDir)
      const again = yield* rebuilt.ask("mcp", created.id, idOf("a")).pipe(Effect.flip)
      assert.strictEqual(again.reason, "mcp_daily_limit")
      // Tomorrow, by the test clock.
      yield* h.clock.adjust("24 hours")
      assert.isTrue((yield* rebuilt.ask("mcp", created.id, idOf("a"))).acknowledged)
      const days = new Set(h.ledger().map((row) => row.day))
      assert.strictEqual(days.size, 2)
    })))

  it.live("gives back the reservation when the view refuses, and keeps it when the service has not answered yet", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { current: enabled(2) })
      const created = yield* h.file(idOf("a"))
      pipeline.reprocess = () => Effect.fail(new ReprocessRefused({ reason: "base_unavailable", retryable: false }))
      assert.strictEqual((yield* h.ask("mcp", created.id, idOf("a"))).reason, "base_unavailable")
      assert.deepStrictEqual(h.ledger(), [])
      const refusal = h.lines.filter((each) => each.block === "ENRICH_AGAIN_REFUSED").at(-1)!
      assert.strictEqual(refusal.released_usd, 0.5)
      pipeline.reprocess = () => Effect.fail(new ReprocessRefused({ reason: "not_acknowledged", retryable: true }))
      assert.isFalse((yield* h.accepted("mcp", created.id, idOf("a"))).acknowledged)
      assert.lengthOf(h.ledger(), 1)
      // A refusal before step 9 reserves nothing.
      pipeline.service = described()
      assert.strictEqual((yield* h.ask("mcp", created.id, idOf("a"))).reason, "not_allowed")
      assert.lengthOf(h.ledger(), 1)
    })))

  it.live("is refused while an update can still be undone: the view is not asked and nothing is counted", () =>
    live(Effect.gen(function*() {
      const update = yield* updater
      const pipeline = fake()
      const h = yield* harness(pipeline)
      const created = yield* h.file(idOf("a"))
      yield* Effect.sync(update.pause)
      for (const origin of ["web", "mcp"] as const) {
        const refused = yield* h.ask(origin, created.id, idOf("a"))
        assert.deepStrictEqual([refused.reason, refused.status], ["update_in_progress", 503])
      }
      assert.deepStrictEqual(pipeline.asked, { availability: 0, states: 0, reprocess: [] })
      assert.isFalse(yield* (yield* FileSystem.FileSystem).exists(join(h.dataDir, ledgerFile)))
      yield* Effect.sync(update.resume)
      assert.isTrue((yield* h.accepted("mcp", created.id, idOf("a"))).acknowledged)
      assert.lengthOf(h.ledger(), 1)
    })))

  it.live("answers 500 ledger_unavailable and asks the view nothing when the ledger cannot be written", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const h = yield* harness(pipeline, { current: enabled() })
      const created = yield* h.file(idOf("a"))
      // A directory where the ledger's file should be: it cannot be opened as a database.
      mkdirSync(join(h.dataDir, ledgerFile))
      const error = yield* h.ask("mcp", created.id, idOf("a"))
      assert.deepStrictEqual([error.reason, error.status], ["ledger_unavailable", 500])
      assert.deepStrictEqual(pipeline.asked.reprocess, [])
      const line = h.lines.filter((each) => each.block === "ENRICH_AGAIN_REFUSED").at(-1)!
      assert.deepStrictEqual([line.reason, line.status, line.importance], ["ledger_unavailable", 500, 10])
      assert.isString(line.error_class)
      // The web needs no ledger.
      assert.isTrue((yield* h.accepted("web", created.id, idOf("a"))).acknowledged)
    })))
})

it.live("retains one reservation for an ambiguous description POST, only after dispatch", () =>
  live(Effect.gen(function*() {
    const pipeline = fake()
    const h = yield* harness(pipeline, { current: enabled(0.5) })
    const created = yield* h.file(idOf("a"))
    const unused = async (): Promise<never> => { throw new Error("unexpected dispatch") }
    let reads = 0
    let posts = 0
    const queue = makePipelineQueue(() => "/fictional/blob", false, { makeClient: () => ({
      ...noStatusReads, submit: unused, recover: unused, lookup: unused, observeFrom: unused,
      again: async (ctx, step) => {
        assert.strictEqual(step, "describe")
        // Lose the read first. Next time lose the acknowledgement after the POST.
        if (++reads > 1) {
          ctx.markBaseline(0)
          posts++
        }
        const refused = { ok: false as const, reason: "transport_failed", digest: ctx.digest, retryable: true }
        return Object.assign(async () => refused, { refused })
      }
    }) })
    queue.ready({ origin: "https://pipeline.invalid", token: "fictional" })
    pipeline.reprocess = (contentId) => Effect.gen(function*() {
      const reply = yield* Effect.promise(() => queue.reprocess(contentId, "describe"))
      if (!reply.ok) return yield* new ReprocessRefused({ reason: reply.reason, retryable: reply.retryable })
      return { contentId, step: "describe" as const, baseline: reply.baseline, epoch: reply.epoch ?? null }
    })
    const first = yield* h.ask("mcp", created.id, idOf("a"))
    assert.strictEqual(first.reason, "transport_failed")
    assert.deepStrictEqual(h.ledger(), [])
    const second = yield* h.service.ask("mcp", created.id, idOf("a")).pipe(Effect.result)
    const observed = {
      posts, usd: h.ledger().map((entry) => entry.usd),
      blocks: h.lines.filter((line) => ["ENRICH_AGAIN_ACCEPTED", "ENRICH_AGAIN_REFUSED"].includes(line.block))
        .map((line) => line.block)
    }
    assert.deepStrictEqual(observed, { posts: 1, usd: [0.5], blocks: ["ENRICH_AGAIN_REFUSED", "ENRICH_AGAIN_ACCEPTED"] })
    if (second._tag !== "Success") return assert.fail("the service refused a lost reply")
    assert.strictEqual(second.success.acknowledged, false)
    assert.isNull(second.success.epoch)
    assert.strictEqual(h.ledger()[0]?.operation_id, second.success.operationId)
    assert.strictEqual((yield* h.ask("mcp", created.id, idOf("a"))).reason, "mcp_daily_limit")
    assert.strictEqual(posts, 1)
    assert.strictEqual(reads, 2)
  })))
