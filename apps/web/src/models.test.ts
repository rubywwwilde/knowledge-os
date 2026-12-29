import { assert, describe, it } from "@effect/vitest"
import { Option } from "effect"
import {
  changedWords,
  disabledWords,
  egressWords,
  fetchModels,
  headLines,
  jobView,
  keyWords,
  keySourceWords,
  layerWords,
  localityWords,
  materialWords,
  type Models,
  notChecked,
  readModels,
  readHealth,
  reasonWords,
  refusedWords,
  ruleLine,
  stageNote,
  stageWords,
  stateSentence,
  stateWords,
  waitingLines,
  wordsOf
} from "./models.ts"

const job = (over: Record<string, unknown>) => ({
  job: "enrich_text", state: "configured", reason: null, inUse: true, provider: "cloudy", model: "model-one", locality: "cloud",
  protocol: "chat-completions", order: null, key: { source: "env", state: "deferred" }, egress: "all", listed: null,
  material: ["text"], rules: [0], ...over
})
const answer = (over: Record<string, unknown> = {}): Models => {
  const read = readModels({
    operationId: "op", state: "read", checkedAt: "2026-12-08T10:00:00Z",
    file: { origin: "file", sha256: "a".repeat(64), changedSinceCheck: false }, layer: "owner",
    routes: { text: "harness", media: "harness" }, nothingLeaves: false,
    stages: [{ stage: "enrich", jobs: [job({ job: "harness_generate", order: ["A", "B"] }), job({ job: "enrich_text", inUse: false })] }],
    rules: [{ to: "cloudy", layers: ["owner"], material: ["text"], models: ["model-one"], sources: "all", listed: null, recorded: "2026-12-01" }],
    ...over
  })
  assert.ok(Option.isSome(read))
  return read.value
}

describe("the Models page's words", () => {
  it("says a configured cloud job with its provider, order, the rule it leaves under and its key", () => {
    const view = jobView(answer().stages[0]!.jobs[0]!, answer())
    assert.strictEqual(view.head, "model-one · cloudy · in the cloud")
    assert.deepStrictEqual(view.lines, [
      "providers in order: A, B",
      "May leave: text of layer owner to cloudy",
      "rule: layers owner, material text, sources all · recorded 2026-12-01",
      "key from the environment: checked at start"
    ])
    assert.strictEqual(view.muted, false)
  })

  it("says where a missing key is expected, which jobs wait and how they go on, and nothing when no key is missing", () => {
    assert.deepStrictEqual(waitingLines(answer()), [])
    const jobs = ["read_pages", "harness_generate", "extract_graph"]
    const place = { source: "file", path: "/invented/keys/c.env", name: "C_KEY" }
    const entry = { source: "keychain", service: "SVC", account: "ACC" }
    const said = waitingLines(answer({ waitingKeys: [
      { provider: "cloudy", reason: "key_missing", jobs, place: { source: "file", path: "/invented/keys/models.env", name: "INVENTED_KEY" } },
      { provider: "other", reason: "key_file_unsafe", jobs: ["answer"], place: { source: "file", path: "/invented/keys/b.env", name: "B_KEY" } },
      { provider: "third", reason: "key_missing", jobs: ["embed"], place: entry },
      { provider: "fourth", reason: "key_missing", jobs: ["rerank"], place: { source: "env", name: "VAR_KEY" } },
      { provider: "fifth", reason: "models_file_changed", jobs: ["read_pages"], place },
      { provider: "sixth", reason: "key_unreadable", jobs: ["harness_generate"], place: entry },
      { provider: "seventh", reason: "key_refused", jobs: ["harness_generate"], place },
      { provider: "eighth", reason: "key_refused", jobs: ["harness_generate"], place: entry },
      { provider: "ninth", reason: "key_missing", jobs: ["extract_graph"], place }
    ] }))
    assert.deepStrictEqual(said, [
      "Some jobs wait for a key. Everything that needs no key goes on: notes, new files and search by words.",
      "Key of cloudy: not there. It is expected in the file /invented/keys/models.env, under the name INVENTED_KEY. Jobs that wait: read_pages, harness_generate, extract_graph. They go on by themselves within a minute after that, but not the graph: start it again yourself. Files already described keep their unread pictures until Retry now.",
      "Key of other: it is in the file /invented/keys/b.env, under the name B_KEY. The key's file is not used: it must be an ordinary file, not a link, that belongs to you and that only you can read (chmod 600). Jobs that wait: answer. They go on by themselves within a minute after that.",
      "Key of third: not there. It is expected in the Keychain entry SVC, account ACC. Jobs that wait: embed. They go on by themselves within a minute after that.",
      "Key of fourth: not there. It is expected in the variable VAR_KEY. Jobs that wait: rerank. Set it for the app, then start the app again.",
      "Key of fifth: not used, because the models file changed after the app started. Jobs that wait: read_pages. Start the app again: they then go by the file as it is now.",
      "Key of sixth: the Keychain entry SVC, account ACC, is there, but the app may not read it. Jobs that wait: harness_generate. Unlock the Keychain or let /usr/bin/security read the entry, then start the app again.",
      "Key of seventh: the provider did not accept it. It is in the file /invented/keys/c.env, under the name C_KEY. Jobs that wait: harness_generate. Put the right key there. They go on by themselves within a minute after that. Files already tried with a refused key may wait for Retry now. If this key is right by now, start the app again.",
      "Key of eighth: the provider did not accept it. It is in the Keychain entry SVC, account ACC. Jobs that wait: harness_generate. Put the right key there, then start the app again. Files already tried with a refused key may wait for Retry now.",
      "Key of ninth: not there. It is expected in the file /invented/keys/c.env, under the name C_KEY. Jobs that wait: extract_graph. Start the graph again after that."
    ])
    // A key that comes now is not taken before the next start, so nothing else is promised.
    const edited = waitingLines({ ...answer({ waitingKeys: [
      { provider: "cloudy", reason: "key_missing", jobs, place },
      { provider: "other", reason: "key_refused", jobs: ["harness_generate"], place },
      // The graph and search take a key by the file as it is at each run: no start of the app is asked for them.
      { provider: "third", reason: "key_missing", jobs: ["extract_graph"], place },
      { provider: "fourth", reason: "key_missing", jobs: ["answer", "extract_graph"], place }
    ] }), file: { origin: "file", sha256: null, changedSinceCheck: true } })
    assert.deepStrictEqual(edited.slice(1), [
      "Key of cloudy: not there. It is expected in the file /invented/keys/c.env, under the name C_KEY. Jobs that wait: read_pages, harness_generate, extract_graph. After that start the app again, because the models file changed after it started. They then go on by themselves, but not the graph: start it again yourself. Files already described keep their unread pictures until Retry now.",
      "Key of other: the provider did not accept it. It is in the file /invented/keys/c.env, under the name C_KEY. Jobs that wait: harness_generate. Put the right key there. After that start the app again, because the models file changed after it started. They then go on by themselves. Files already tried with a refused key may wait for Retry now.",
      "Key of third: not there. It is expected in the file /invented/keys/c.env, under the name C_KEY. Jobs that wait: extract_graph. Start the graph again after that.",
      "Key of fourth: not there. It is expected in the file /invented/keys/c.env, under the name C_KEY. Jobs that wait: answer, extract_graph. They go on by themselves within a minute after that, but not the graph: start it again yourself."
    ])
  })

  it("greys a job that is not in use and says so", () => {
    const view = jobView(answer().stages[0]!.jobs[1]!, answer())
    assert.strictEqual(view.muted, true)
    assert.strictEqual(view.lines.at(-1), "not used now")
  })

  it("says Not set with the reason in words, and an unknown code as itself", () => {
    const set = (over: Record<string, unknown>) => jobView(
      answer({ stages: [{ stage: "x", jobs: [job({ state: "not_configured", inUse: false, ...over })] }] }).stages[0]!.jobs[0]!, answer())
    assert.deepStrictEqual([set({ reason: "model_not_configured" }).head, set({ reason: "model_not_configured" }).lines], ["Not set", ["no model is set"]])
    assert.deepStrictEqual(set({ state: "off", reason: "off" }).lines, ["turned off"])
    assert.deepStrictEqual(set({ reason: "some_new_reason" }).lines, ["some_new_reason"])
  })

  it("says what a local job, an unrestricted job and a job with no rule do", () => {
    const view = (over: Record<string, unknown>) => jobView(job(over) as any, answer())
    assert.deepStrictEqual(view({ locality: "local", egress: "local", material: [], rules: [], key: null }).lines, ["Stays on this machine"])
    assert.strictEqual(view({ locality: "local", egress: "local", rules: [] }).head, "model-one · cloudy · on this machine")
    assert.ok(view({ egress: "unrestricted", rules: [], locality: "undeclared" }).lines.includes("No egress rule: the instance is set from the environment"))
    assert.strictEqual(view({ locality: "undeclared" }).head, "model-one · cloudy · in the cloud (locality not declared)")
    assert.ok(view({ egress: "none", rules: [] }).lines.includes("No rule lets it leave: the job will not send"))
  })

  it("says a listed rule by its count", () => {
    assert.strictEqual(ruleLine({ to: "p", layers: ["synthetic"], material: ["pages", "text"], models: null, sources: "listed", listed: 3, recorded: null }),
      "rule: layers synthetic, material pages, text, sources: 3 listed")
  })

  it("explains an unset search and an unset graph", () => {
    const unset = (code: string) => ({ stage: code, jobs: [job({ state: "not_configured", reason: "model_not_configured" }) as any] })
    assert.strictEqual(stageNote(unset("search")), "Not set: search answers by words only")
    assert.strictEqual(stageNote(unset("graph")), "Not set: the Graph button is unavailable")
  })

  it("heads the page and says the states other than read", () => {
    assert.deepStrictEqual(headLines(answer({ file: { origin: "file", sha256: null, changedSinceCheck: true }, nothingLeaves: true }), () => "then"), [
      "The instance's layer: owner (your own data)", "Read from the models file at the pipeline's start, then.", changedWords, "Nothing leaves this machine."])
    assert.strictEqual(stateSentence(answer({ state: "not_checked" })), notChecked)
    assert.strictEqual(stateSentence(answer({ state: "disabled" })), disabledWords)
    assert.strictEqual(stateSentence(answer({ state: "check_failed", reason: "invalid_model_config" })), refusedWords("invalid_model_config"))
    assert.strictEqual(stateSentence(answer()), undefined)
    // SPEC-327 B1: a refused cloud recipient is named with its provider; another reason by its code.
    const refused = (...refusals: Array<{ reason: string; provider: string | null }>) =>
      stateSentence(answer({ state: "check_failed", reason: "invalid_model_config", refusals }))!
    for (const reason of ["cloud_forbidden", "customer_layer_cloud"]) {
      const said = refused({ reason, provider: "cloudy" }, { reason, provider: "other" }, { reason, provider: "cloudy" })
      assert.include(said, "cloudy, other")
      assert.include(said, "only models on this computer")
      assert.notInclude(said, "invalid_model_config")
    }
    assert.include(refused({ reason: "config_unparsable", provider: null }), "config_unparsable")
    const both = refused({ reason: "cloud_forbidden", provider: "cloudy" }, { reason: "key_missing", provider: null })
    assert.include(both, "cloudy")
    assert.include(both, "key_missing")
  })

  it("has words for every code of the check, and shows any other code as itself", () => {
    const tables: Array<[Readonly<Record<string, string>>, Array<string>]> = [
      [stateWords, ["configured", "not_configured", "off"]],
      [reasonWords, ["model_not_configured", "off", "job_retired"]],
      [localityWords, ["local", "cloud", "undeclared"]],
      [egressWords, ["all", "listed", "local", "none", "unrestricted"]],
      [materialWords, ["pages", "text", "transcripts", "queries"]],
      [keyWords, ["found", "missing", "deferred", "unsafe", "waiting", "none"]],
      [keySourceWords, ["env", "file", "keychain"]],
      [layerWords, ["synthetic", "owner", "customer"]],
      [stageWords, ["page_reading", "speech_recognition", "enrich", "graph", "search", "answer", "other"]]
    ]
    for (const [table, codes] of tables) for (const code of codes) assert.ok(table[code] !== undefined, code)
    assert.strictEqual(wordsOf(reasonWords, "brand_new"), "brand_new")
  })

  it("reads the answer and refuses one that lacks a field", () => {
    assert.ok(Option.isNone(readModels({ state: "read" })))
    assert.ok(Option.isNone(readModels(null)))
  })
})

describe("fetchModels", () => {
  const body = {
    operationId: "op", state: "not_checked", checkedAt: null, file: { origin: null, sha256: null, changedSinceCheck: null },
    layer: null, routes: null, nothingLeaves: null, stages: [], rules: []
  }
  const never = new AbortController().signal
  it("answers, fails on a refusal or a malformed body, and is silent when the server does not answer", async () => {
    const asked: Array<string> = []
    const ok = await fetchModels(never, async (url) => { asked.push(url); return Response.json(body) })
    assert.strictEqual(ok.kind, "answer")
    assert.deepStrictEqual(asked, ["/configuration/models"])
    assert.strictEqual((await fetchModels(never, async () => Response.json(body, { status: 403 }))).kind, "failed")
    assert.strictEqual((await fetchModels(never, async () => new Response("nope"))).kind, "failed")
    assert.strictEqual((await fetchModels(never, async () => { throw new Error("down") })).kind, "silent")
  })
})

describe("workspace health", () => {
  it("matches both workspace and read ID and rejects unknown diagnostic fields", () => {
    const operationId = "aacccf4a-1dce-4e9b-a410-91676c2b3650"
    const service = { phase: "down", reason: "disabled", state: "disabled", latestError: null }
    const health = {
      operationId, workspace: "default", observedAt: "2026-01-01T00:00:00.000Z", completeness: "partial",
      reason: "disabled", latestError: null, errorReason: "none_observed", attemptLimit: null,
      services: { pipeline: { ...service, starts: 0 }, graph: service,
        search: { ...service, starts: 0, activeRequests: 0, vectors: null } },
      queues: [], storage: [],
      backup: { source: "snapshot_receipt", capturedAt: null, verifiedAt: null, ageMs: null, freshness: "unknown",
        freshnessReason: "no_policy", restorability: "unknown", restoreReason: "not_checked", reason: "no_profile" },
      models: { checkedAt: null, freshness: "unknown", reason: "disabled", roles: [] }
    }
    assert.deepEqual(readHealth(answer({ operationId, health })), health)
    assert.isUndefined(readHealth(answer({ operationId, health: { ...health, workspace: "other" } })))
    assert.isUndefined(readHealth(answer({ health })))
    assert.isUndefined(readHealth(answer({ operationId, health: { ...health, marker: "private" } })))
  })
})

describe("the instance that forbids cloud models (SPEC-327 B1)", () => {
  it("says so in the page's head, and says nothing when the setting is off", () => {
    assert.ok(headLines(answer({ localOnly: true })).includes("Cloud models: forbidden on this instance"))
    assert.ok(!headLines(answer()).includes("Cloud models: forbidden on this instance"))
  })
})
