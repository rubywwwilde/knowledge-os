// `GET /configuration/models` (SPEC-092): each state, the stages in the table's order and what is in use, the change flag against the
// models file's bytes, the owner's-devices rule, and that nothing secret reaches the answer or the log. Invented checks and files only.
import { assert, describe, it } from "@effect/vitest"
import { ConfigProvider, DateTime, Effect, Layer } from "effect"
import { HttpRouter } from "effect/http"
import { NodeHttpServer } from "@effect/platform-node"
import { createHash } from "node:crypto"
import { mkdtempSync, writeFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { vi } from "vitest"
import { decodeModelConfigCheck } from "./ModelConfigCheck.ts"
import { ModelsPageCheck, type ModelsPageState } from "./Pipeline.ts"
import { ModelsRoutes, withKeys, type ModelsAnswer } from "./ModelsRoutes.ts"
import { keyNow, waitingKeysNow, type WaitingKey } from "./PipelineKeys.ts"

const FILE = "layer = 'invented'\n"
const SHA = createHash("sha256").update(FILE).digest("hex")
const SECRETS = ["sk-invented-key-value", "/Users/invented/keys/openai.env", "INVENTED_KEY_VAR", "https://user:pass@cloud.invented.example/v1",
  "cloud.invented.example", "/Users/invented/weights/w.bin", "chat_template_kwargs", "enable_thinking"]

const row = (over: Record<string, unknown>) => ({
  job: "enrich_text", state: "configured", provider: "cloudy", model: "model-one", protocol: "chat-completions", locality: "cloud",
  key_source: "env", key: "deferred", weights: null, request: null, request_sha256: null, egress: "all", listed: null,
  same_as: null, origin: "file", reason: null, material: ["text"], rules: [0], ...over
})

const checkJson = (over: Record<string, unknown> = {}) => JSON.stringify({
  version: 1, valid: true, origin: "file", config_sha256: SHA, layer: "owner",
  routes: { text: "harness", media: "harness" },
  jobs: [
    row({ job: "read_pages" }),
    row({ job: "recognize_speech", provider: "whisper", model: null, protocol: "whisper-cpp", locality: "local", egress: "local", material: [], rules: [], key_source: null, key: null, weights: "found" }),
    row({ job: "harness_generate", request: { reasoning: { enabled: true }, chat_template_kwargs: { enable_thinking: false }, provider: { order: ["Wafer", "DeepInfra"], allow_fallbacks: true } } }),
    row({ job: "harness_review" }),
    row({ job: "enrich_text" }),
    row({ job: "extract_graph", state: "not_configured", reason: "model_not_configured", provider: null, model: null, locality: null, protocol: null, egress: null, rules: [] }),
    row({ job: "extract_graph_harness", app_spend_cap: 1.5 }),
    row({ job: "answer" }),
    row({ job: "foo_bar" }),
    row({ job: "Bad Job" })
  ],
  leaves: [{ to: "cloudy", layers: ["owner"], material: ["text"], models: ["model-one"], sources: "all", listed: null, recorded: "2026-12-01", base_url: "https://user:pass@cloud.invented.example/v1" }],
  consents: [], nothing_leaves: false, env_overrides: [], env_names: ["INVENTED_KEY_VAR"], models: ["model-one"], models_configured: true,
  errors: [{ reason: "x", config_path: "/Users/invented/keys/openai.env" }], extra: "/Users/invented/weights/w.bin", ...over
})

const read = (over: Record<string, unknown> = {}): ModelsPageState =>
  ({ kind: "read", check: decodeModelConfigCheck(checkJson(over))!.page, at: new Date("2026-12-08T10:00:00Z") })

const served = (state: () => ModelsPageState, dataDir: string, waitingKeys?: () => Promise<ReadonlyArray<WaitingKey>>) => Effect.acquireRelease(
  Effect.sync(() => HttpRouter.toWebHandler(
    ModelsRoutes.pipe(Layer.provide([
      Layer.succeed(ModelsPageCheck, ModelsPageCheck.of({ latest: Effect.sync(state), ...(waitingKeys === undefined ? {} : { waitingKeys }) })),
      ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: dataDir })),
      NodeHttpServer.layerHttpServices
    ])), { disableLogger: true })),
  (web) => Effect.promise(() => web.dispose())
).pipe(Effect.map(({ handler }) => async (headers: Record<string, string> = {}) => {
  const lines: Array<Record<string, any>> = []
  const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) {
      try { const record = JSON.parse(line); if (record.function === "ModelsRoutes") lines.push(record) } catch { /* not ours */ }
    }
    return true
  })
  try {
    const response = await handler(new Request("http://127.0.0.1/configuration/models", { headers: { host: "127.0.0.1:8100", ...headers } }))
    const text = await response.text()
    return { status: response.status, text, json: (() => { try { return JSON.parse(text) } catch { return undefined } })(), headers: response.headers, lines }
  } finally { spy.mockRestore() }
}))

const withDir = <A, E, R>(use: (dir: string) => Effect.Effect<A, E, R>) =>
  Effect.acquireUseRelease(Effect.sync(() => mkdtempSync(join(tmpdir(), "models-routes-"))), use, (dir) => Effect.sync(() => rmSync(dir, { recursive: true, force: true })))

describe("GET /configuration/models", () => {
  it.effect("answers a read check: layer, routes, every row under its stage in the table's order, and what is in use", () =>
    withDir((dir) => Effect.gen(function*() {
      writeFileSync(join(dir, "models.toml"), FILE)
      const call = yield* served(() => read(), dir)
      const { status, json, headers, lines } = yield* Effect.promise(() => call())
      assert.strictEqual(status, 200)
      assert.strictEqual(headers.get("cache-control"), "no-store")
      assert.ok(headers.get("x-operation-id"))
      assert.strictEqual(json.state, "read")
      assert.strictEqual(json.health.operationId, headers.get("x-operation-id"))
      assert.strictEqual(json.health.models.freshness, "current")
      assert.strictEqual(json.health.models.roles[0].versionReason, "not_checked")
      assert.strictEqual(json.health.queues[0].count, null)
      assert.strictEqual(json.health.backup.freshnessReason, "no_policy")
      assert.strictEqual(json.layer, "owner")
      assert.deepStrictEqual(json.routes, { text: "harness", media: "harness" })
      assert.deepStrictEqual(json.stages.map((s: any) => s.stage),
        ["page_reading", "speech_recognition", "enrich", "graph", "search", "answer", "other"])
      const jobs = (stage: string) => json.stages.find((s: any) => s.stage === stage).jobs
      assert.deepStrictEqual(jobs("enrich").map((j: any) => [j.job, j.inUse]),
        [["harness_generate", true], ["harness_review", true]])
      assert.deepStrictEqual(jobs("graph").map((j: any) => [j.job, j.inUse]), [["extract_graph", false], ["extract_graph_harness", true]])
      assert.deepStrictEqual(jobs("other").map((j: any) => j.job), ["enrich_text", "foo_bar"])
      assert.deepStrictEqual(jobs("answer").map((j: any) => j.job), ["answer"])
      assert.deepStrictEqual(jobs("enrich")[0].order, ["Wafer", "DeepInfra"])
      assert.deepStrictEqual(jobs("enrich")[0].key, { source: "env", state: "deferred" })
      assert.strictEqual(json.rules.length, 1)
      assert.strictEqual(json.file.changedSinceCheck, false)
      assert.strictEqual(json.checkedAt, "2026-12-08T10:00:00.000Z")
      assert.strictEqual(lines.length, 1)
      assert.strictEqual(lines[0]!.block, "MODELS_PAGE_ANSWERED")
      assert.deepStrictEqual(
        [lines[0]!.state, lines[0]!.layer, lines[0]!.stages, lines[0]!.rules, lines[0]!.changed, lines[0]!.importance],
        ["read", "owner", 7, 1, false, 8])
    })))

  it.effect("says where a missing key is expected on the owner's page alone, takes each key's state from the worker, and logs no place", () =>
    withDir((dir) => Effect.gen(function*() {
      writeFileSync(join(dir, "models.toml"), FILE)
      const state = () => read({ jobs: [row({ job: "read_pages", key_source: "file", key: "missing" }), row({ job: "answer", provider: "other", key_source: "file", key: "missing" })] })
      const keys: ReadonlyArray<WaitingKey> = [{ provider: "cloudy", reason: "key_file_unsafe", jobs: ["read_pages"],
        place: { source: "file", path: "/invented/keys/models.env", name: "INVENTED_NAME" } }]
      const waited = yield* served(state, dir, async () => keys)
      const asked = yield* Effect.promise(() => waited())
      const stateOf = (json: any, stage: string) => json.stages.find((s: any) => s.stage === stage).jobs[0].key.state
      assert.deepStrictEqual(asked.json.waitingKeys, keys)
      assert.deepStrictEqual([stateOf(asked.json, "page_reading"), stateOf(asked.json, "answer")], ["unsafe", "found"])
      assert.notInclude(JSON.stringify(asked.lines), "/invented/keys")
      assert.notInclude(JSON.stringify(asked.json.health), "/invented/keys")
      // The worker does not answer: what the check saw stands, and no place is said.
      const unanswered = yield* served(state, dir, async () => { throw new Error("invented") })
      const silent = yield* Effect.promise(() => unanswered())
      assert.strictEqual(silent.status, 200)
      assert.isUndefined(silent.json.waitingKeys)
      assert.strictEqual(stateOf(silent.json, "answer"), "missing")
      // An agent's answer has the states and no place.
      const { waitingKeys: _, ...bare } = asked.json as ModelsAnswer
      assert.notInclude(JSON.stringify(withKeys(bare, keys, false)), "/invented/keys")
    })))

  it.effect("judges a key by the worker's answer, and by the check while the worker gives none", () =>
    Effect.gen(function*() {
      const waiting: ReadonlyArray<WaitingKey> = [{ provider: "p", reason: "key_missing", jobs: ["extract_graph"], place: { source: "env", name: "N" } }]
      assert.deepStrictEqual(
        [keyNow("extract_graph", "deferred", waiting), keyNow("extract_graph", "missing", []), keyNow("answer", "deferred", waiting), keyNow("answer", "unsafe", undefined)],
        ["missing", "found", "deferred", "unsafe"])
      // The place holds a key, but it is not used: it is neither missing nor unsafe.
      assert.deepStrictEqual((["models_file_changed", "key_unreadable", "key_refused"] as const).map((reason) =>
        keyNow("extract_graph", "missing", [{ ...waiting[0]!, reason }])), ["waiting", "waiting", "waiting"])
      assert.isUndefined(yield* waitingKeysNow(undefined, "op"))
      assert.isUndefined(yield* waitingKeysNow(() => undefined, "op"))
    }))

  it.effect("lists the answer job alone in the answer stage, the router being retired (SPEC-326)", () =>
    withDir((dir) => Effect.gen(function*() {
      writeFileSync(join(dir, "models.toml"), FILE)
      const call = yield* served(() => read({ jobs: [row({ job: "answer" })] }), dir)
      const { json } = yield* Effect.promise(() => call())
      assert.deepStrictEqual(
        json.stages.find((s: any) => s.stage === "answer").jobs.map((j: any) => [j.job, j.inUse]),
        [["answer", true]]
      )
      assert.notInclude(json.stages.map((s: any) => s.stage), "other")
    })))

  it.effect("keeps the four fixed stages though nothing is configured", () =>
    withDir((dir) => Effect.gen(function*() {
      writeFileSync(join(dir, "models.toml"), FILE)
      const call = yield* served(() => read({
        routes: { text: "none", media: "none" },
        jobs: [row({ job: "harness_generate", state: "not_configured", reason: "model_not_configured" })]
      }), dir)
      const { json } = yield* Effect.promise(() => call())
      assert.deepStrictEqual(json.stages.map((s: any) => s.stage), ["page_reading", "speech_recognition", "enrich", "search"])
      const enrich = json.stages.find((s: any) => s.stage === "enrich").jobs
      assert.deepStrictEqual(enrich.map((j: any) => [j.job, j.inUse]), [["harness_generate", false]])
    })))

  it.effect("says not_checked, check_failed with its reason, and disabled, with nothing else", () =>
    withDir((dir) => Effect.gen(function*() {
      // The check's time, from Effect's clock.
      const checkedAt = DateTime.toDateUtc(yield* DateTime.now)
      for (const [state, expected, reason] of [
        [{ kind: "not_checked" }, "not_checked", undefined],
        [{ kind: "check_failed", reason: "invalid_model_config", at: checkedAt }, "check_failed", "invalid_model_config"],
        [{ kind: "disabled" }, "disabled", undefined]
      ] as const) {
        const call = yield* served(() => state as ModelsPageState, dir)
        const { status, json } = yield* Effect.promise(() => call())
        assert.strictEqual(status, 200)
        assert.strictEqual(json.state, expected)
        assert.strictEqual(json.reason, reason)
        assert.deepStrictEqual(json.stages, [])
        assert.deepStrictEqual(json.file, { origin: null, sha256: null, changedSinceCheck: null })
      }
    })))

  it.effect("passes on why the file was refused (SPEC-327 B1)", () =>
    withDir((dir) => Effect.gen(function*() {
      const refusals = [{ reason: "cloud_forbidden", provider: "cloudy" }]
      const state: ModelsPageState = { kind: "check_failed", reason: "invalid_model_config", at: DateTime.toDateUtc(yield* DateTime.now), refusals }
      const call = yield* served(() => state, dir)
      assert.deepStrictEqual((yield* Effect.promise(() => call())).json.refusals, refusals)
    })))

  it.effect("flags a models file whose bytes changed since the check, and not one only touched", () =>
    withDir((dir) => Effect.gen(function*() {
      const path = join(dir, "models.toml")
      writeFileSync(path, FILE)
      const call = yield* served(() => read(), dir)
      writeFileSync(path, FILE)   // touched, same bytes
      assert.strictEqual((yield* Effect.promise(() => call())).json.file.changedSinceCheck, false)
      writeFileSync(path, FILE + "# edited\n")
      assert.equal((yield* Effect.promise(() => call())).json.health.models.freshness, "stale")
      assert.strictEqual((yield* Effect.promise(() => call())).json.file.changedSinceCheck, true)
      writeFileSync(path, FILE)
      assert.strictEqual((yield* Effect.promise(() => call())).json.file.changedSinceCheck, false)
      rmSync(path)
      assert.strictEqual((yield* Effect.promise(() => call())).json.file.changedSinceCheck, true)
    })))

  it.effect("leaves the flag null when the check was not of a file", () =>
    withDir((dir) => Effect.gen(function*() {
      const call = yield* served(() => read({ origin: "built_in", config_sha256: null }), dir)
      assert.strictEqual((yield* Effect.promise(() => call())).json.file.changedSinceCheck, null)
    })))

  it.effect("refuses a request from outside the owner's devices", () =>
    withDir((dir) => Effect.gen(function*() {
      const call = yield* served(() => read(), dir)
      assert.strictEqual((yield* Effect.promise(() => call({ origin: "https://example.com" }))).status, 403)
      assert.strictEqual((yield* Effect.promise(() => call({ host: "example.com" }))).status, 403)
    })))

  it.effect("puts no key, path, variable, URL, request field or error in the answer or the log, and drops what does not fit its form", () =>
    withDir((dir) => Effect.gen(function*() {
      writeFileSync(join(dir, "models.toml"), FILE)
      const call = yield* served(() => read({
        jobs: [row({ job: "read_pages", model: "bad model name", provider: "Bad-Provider", locality: "/Users/invented", key: "/x", egress: "weird" }),
          row({ job: "harness_generate", request: { provider: { order: ["ok/One", "/Users/invented/path"] } } })]
      }), dir)
      const { text, json, lines } = yield* Effect.promise(() => call())
      for (const secret of SECRETS) {
        assert.ok(!text.includes(secret), `answer holds ${secret}`)
        assert.ok(!JSON.stringify(lines).includes(secret), `log holds ${secret}`)
      }
      const page = json.stages.find((s: any) => s.stage === "page_reading").jobs[0]
      assert.strictEqual(page.model, null)
      assert.strictEqual(page.provider, null)
      assert.strictEqual(page.locality, null)
      assert.strictEqual(page.key, null)
      assert.strictEqual(page.egress, null)
      assert.deepStrictEqual(json.stages.find((s: any) => s.stage === "enrich").jobs[0].order, ["ok/One"])
      // the rows hold only the listed fields
      assert.deepStrictEqual(Object.keys(page).sort(), ["egress", "inUse", "job", "key", "listed", "locality", "material", "model", "order",
        "protocol", "provider", "reason", "rules", "state"])
      assert.ok(!("errors" in json) && !("extra" in json))
    })))
})
