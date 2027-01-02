// The server's side of the graph button (SPEC-069 amendment 32, AC-24 (i)): the command and its environment, one run at a time and the
// stop, each reason the button is not offered, the relay of the child's log, the end of a run by its exit status and output line, and
// the limit. A stub command (fixtures/graph-stub.mjs) stands in for `uv run …`; no Python, no model, no network. The log and output
// lines of the "relay" and "end" cases are the module's own, written by its tests (apps/graph/tests/test_graph_run_lines.py) and
// kept in fixtures/graph-runs.jsonl.
import { NodeServices } from "@effect/platform-node"
import { ConfigProvider, Effect, Exit, Layer, Scope } from "effect"
import { HttpServerRequest } from "effect/http"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as Access from "./Access.ts"
import {
  defaultApplyCommand, defaultGraphLaunch, graphFields, harnessTiming, spendCapText, GraphRun, type ApplyJob, type GraphLaunch, type GraphRunDeps, type GraphStatus, make, readOutputLine,
  settings
} from "./GraphRun.ts"
import { rejected } from "./PipelineProcess.ts"
import { workspaceStoreId } from "@knowledge-os/lake/LakeStore"
import { workspaceLayer } from "./Workspaces.ts"

vi.setConfig({ testTimeout: 30_000 })

const stub = new URL("./fixtures/graph-stub.mjs", import.meta.url).pathname
const samples: ReadonlyArray<{ exit: number; line: Record<string, unknown> | null; stderr: ReadonlyArray<string> }> =
  readFileSync(new URL("./fixtures/graph-runs.jsonl", import.meta.url), "utf8").trim().split("\n").map((row) => JSON.parse(row))
const sample = (exit: number, reason?: string) => samples.find((each) => each.exit === exit && (reason === undefined || each.line?.["reason"] === reason))!
const MODEL = "gpt-6.1-terra"
const FLASH = "deepseek/deepseek-v4.1-flash"
const sampleOperation = "00000000-0000-4000-8000-000000000032"
// The stub is a `node` program: the child needs the PATH the tests run with.
// @effect-diagnostics-next-line processEnv:off
const hostPath = process.env["PATH"] ?? ""

let records: Array<Record<string, unknown>> = []
let spy: ReturnType<typeof vi.spyOn>
const blocks = (block: string) => records.filter((record) => record.block === block)

beforeEach(() => {
  records = []
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line.startsWith("{")) records.push(JSON.parse(line) as Record<string, unknown>)
    return true
  })
})
afterEach(() => spy.mockRestore())

let directory: string
let dataDir: string
let graphDir: string
let mainPath: string
const opened: Array<Scope.Closeable> = []
beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), "graph-run-"))
  dataDir = join(directory, "data")
  graphDir = join(dataDir, "graph")
  mkdirSync(graphDir, { recursive: true })
  writeFileSync(join(graphDir, "graph.sqlite"), "")
  mainPath = join(directory, "__main__.py")
  writeFileSync(mainPath, "")
})
afterEach(async () => {
  for (const scope of opened.splice(0)) await Effect.runPromise(Scope.close(scope, Exit.void))
  rmSync(directory, { recursive: true, force: true })
})

type Scenario = Record<string, unknown>
const configured = { row: { state: "configured", keySource: "file", key: "found", egress: "all" }, models: new Set([MODEL, FLASH]) }

interface Setup extends Partial<GraphRunDeps> {
  /** What each run's stub is told; a function gets the number of the run, from 1. */
  readonly scenario?: Scenario | ((n: number) => Scenario)
  readonly limitMs?: number
  readonly graceMs?: number
  readonly harnessTiming?: { readonly limitMs: number; readonly graceMs: number }
  readonly noMain?: boolean
  /** A program in place of the stub (its `node -e` source), for what the stub cannot show. */
  readonly inline?: string
}

// The scenario goes to the stub in a file: one argument of a process may hold at most 128 KiB on Linux, and the recorded
// lines of a whole run are larger.
let scenarioFiles = 0
const scenarioArgument = (scenario: Scenario): string => {
  const file = join(directory, `scenario-${++scenarioFiles}.json`)
  writeFileSync(file, JSON.stringify(scenario))
  return `@${file}`
}

const open = async (setup: Setup = {}) => {
  const asked: Array<{ data: string; mcp: string; operationId: string }> = []
  const applied: Array<Parameters<NonNullable<GraphLaunch["apply"]>>[0]> = []
  const launch: GraphLaunch = {
    cwd: directory,
    mainPath: setup.noMain === true ? join(directory, "missing.py") : mainPath,
    pythonPath: join(directory, "graph-src"),
    command: (run) => {
      asked.push(run)
      const scenario = typeof setup.scenario === "function" ? setup.scenario(asked.length) : setup.scenario ?? {}
      return setup.inline === undefined ? ["node", stub, scenarioArgument(scenario)] : ["node", "-e", setup.inline]
    },
    apply: (run) => {
      applied.push(run)
      return ["node", stub, scenarioArgument(typeof setup.scenario === "function" ? setup.scenario(applied.length) : setup.scenario ?? {})]
    },
    limitMs: setup.limitMs ?? 60_000,
    graceMs: setup.graceMs ?? 500,
    ...(setup.harnessTiming === undefined ? {} : { harness: setup.harnessTiming })
  }
  const scope = await Effect.runPromise(Scope.make())
  opened.push(scope)
  const { scenario: _scenario, limitMs: _limit, graceMs: _grace, harnessTiming: _harness, noMain: _noMain, inline: _inline, ...rest } = setup
  const deps: GraphRunDeps = {
    dataDir, graphDataDir: "", port: 8123, pipelineDisabled: false,
    availability: Effect.succeed({ state: "ready" }), check: Effect.succeed(configured), launch,
    env: { PATH: hostPath, HOME: "/home/x" },
    ...rest
  }
  const api = await Effect.runPromise(make(deps).pipe(Scope.provide(scope)))
  const status = () => Effect.runPromise(api.status)
  const start = (id: string) => Effect.runPromise(api.start(id).pipe(Effect.result))
  const close = () => Effect.runPromise(Scope.close(scope, Exit.void))
  return { api, asked, applied, status, start, close }
}

const until = async (condition: () => boolean | Promise<boolean>, what = "the condition", ms = 10_000) => {
  const started = Date.now()
  while (!(await condition())) {
    if (Date.now() - started > ms) throw new Error(`timed out waiting for ${what}`)
    await new Promise((resolve) => setTimeout(resolve, 10))
  }
}
const ended = async (world: Awaited<ReturnType<typeof open>>) => {
  await until(async () => (await world.status()).running === undefined && (await world.status()).last !== undefined, "the run to end")
  return (await world.status()).last!
}

const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`
const release = (name: string) => {
  const gate = join(directory, name)
  return { gate, open: () => writeFileSync(gate, "") }
}

describe("the command and its environment", () => {
  it("is the specified list, in the pipeline module's folder, with the server's port and the graph data directory", async () => {
    expect(defaultGraphLaunch.command({ data: "/graph", mcp: "http://127.0.0.1:8100/mcp", operationId: "op-1" })).toEqual([
      "uv", "run", "--locked", "--no-sync", "--no-env-file", "python", "-B", "-m", "kos_graph", "process",
      "--data", "/graph", "--mcp", "http://127.0.0.1:8100/mcp", "--test-lake", "--all", "--passes", "staged",
      "--operation-id", "op-1", "--log-level", "6"
    ])
    expect(defaultGraphLaunch.cwd.endsWith("/apps/mdfy-pipeline/")).toBe(true)
    expect(defaultGraphLaunch.mainPath.endsWith("/apps/graph/src/kos_graph/__main__.py")).toBe(true)
    expect(defaultGraphLaunch.pythonPath.endsWith("/apps/graph/src")).toBe(true)
    // The limit and the grace of the specification.
    expect([defaultGraphLaunch.limitMs, defaultGraphLaunch.graceMs]).toEqual([120 * 60_000, 10_000])

    const dump = join(directory, "dump.json")
    const world = await open({ scenario: { dump } })
    expect((await world.start(id(1)))._tag).toBe("Success")
    await ended(world)
    // The default is `<DATA_DIR>/graph`; the port is the server's.
    expect(world.asked[0]).toEqual({ data: graphDir, mcp: "http://127.0.0.1:8123/mcp", operationId: id(1) })
    const seen = JSON.parse(readFileSync(dump, "utf8"))
    expect(seen.cwd).toBe(realpathSync(directory))
    expect(seen.env.KOS_MODELS_CONFIG).toBe(join(dataDir, "models.toml"))
    const other = join(directory, "elsewhere")
    mkdirSync(other)
    writeFileSync(join(other, "graph.sqlite"), "")
    const set = await open({ graphDataDir: other })
    await set.start(id(2))
    await ended(set)
    expect(set.asked[0]!.data).toBe(other)
    expect(blocks("GRAPH_RUN_STARTED").map((record) => record["data"])).toEqual(["default", "set"])
  })

  it("holds exactly the listed names of the server's environment, and none of the others", async () => {
    const dump = join(directory, "dump.json")
    const real = join(directory, "real-data")
    mkdirSync(join(real, "graph"), { recursive: true })
    writeFileSync(join(real, "graph", "graph.sqlite"), "")
    const everything: NodeJS.ProcessEnv = {
      PATH: hostPath, HOME: "/home/x", USER: "u", LOGNAME: "u", TMPDIR: "/tmp", LANG: "en_US.UTF-8", LC_ALL: "C", LC_CTYPE: "C",
      EMPTY_NOT_PASSED: "", LC_MESSAGES: "C",
      // Not passed, even when the server has them: no UV_* name at all.
      UV_CACHE_DIR: "/cache", UV_PYTHON: "3.14", UV_INDEX_URL: "https://index.example/simple",
      OPENAI_API_KEY: "k1", OPENROUTER_API_KEY: "k2", INVENTED_KEY_VAR: "k3", MEMORY_OS_TEXT_MODEL: "m", SEARCH_EMBEDDING_MODEL: "e",
      KOS_GRAPH_MCP_URL: "http://127.0.0.1:1/mcp", KOS_GRAPH_FAULT: "f", KOS_GRAPH_CHECKING: "1", HTTPS_PROXY: "http://p",
      http_proxy: "http://p", SSL_CERT_FILE: "/c", UV_PUBLISH_TOKEN: "t", UV_PUBLISH_USERNAME: "u", UV_INDEX_PASSWORD: "p", UV_ENV_FILE: "/f",
      PYTHONPATH: "/elsewhere", KOS_MODELS_CONFIG: "/elsewhere/models.toml", PYTHONDONTWRITEBYTECODE: "0", MEMORY_OS_DOOR_TOKEN: "x"
    }
    const world = await open({ scenario: { dump }, env: everything, dataDir: real })
    await world.start(id(3))
    await ended(world)
    const seen = JSON.parse(readFileSync(dump, "utf8")).env as Record<string, string>
    const names = Object.keys(seen).filter((name) => !name.startsWith("__CF")).sort()
    const expected = [
      "HOME", "KOS_MODELS_CONFIG", "LANG", "LC_ALL", "LC_CTYPE", "LOGNAME", "PATH", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH", "TMPDIR",
      "USER"
    ]
    expect(names).toEqual([...expected, "KOS_GRAPH_MCP_KEY"].sort())
    expect(seen["KOS_MODELS_CONFIG"]).toBe(join(real, "models.toml"))
    expect(seen["PYTHONPATH"]).toBe(join(directory, "graph-src"))
    expect(seen["PYTHONDONTWRITEBYTECODE"]).toBe("1")
    // The log says the names the launcher was given, never a value.
    const started = blocks("GRAPH_RUN_STARTED")[0]!
    expect(started["names"]).toBe(`[${[...expected, "KOS_GRAPH_MCP_KEY"].join(",")}]`)
    const written = JSON.stringify(records)
    for (const value of ["k1", "k2", "k3", "http://p", "/elsewhere", real, seen["KOS_GRAPH_MCP_KEY"]!]) expect(written).not.toContain(value)
  })

  // SPEC-362: what the key opens is Access.ts's (Access.test.ts). Here, that the run has one and that its end takes it away.
  it("gives each run an access key of its own for its workspace's MCP, until the run ends", async () => {
    const hash = "a".repeat(64)
    writeFileSync(join(directory, "access.json"), JSON.stringify({ version: 1, id: "0".repeat(8), made: "", owner: { hash, files: hash, made: "" }, agents: [] }))
    const access = Access.make(directory)
    const asker = (key: string) =>
      access.ask(HttpServerRequest.fromWeb(new Request("http://127.0.0.1/w/team/mcp", { headers: { authorization: `Bearer ${key}` } })))
    const dump = join(directory, "dump.json")
    const gate = release("go")
    const keyOf = async (world: Awaited<ReturnType<typeof open>>, n: number) => {
      rmSync(dump, { force: true })
      await world.start(id(n))
      await until(() => existsSync(dump), "the run's environment")
      return JSON.parse(readFileSync(dump, "utf8")).env["KOS_GRAPH_MCP_KEY"] as string
    }
    const world = await open({ scenario: { dump, gate: gate.gate, stderr: [] }, workspace: "team" })
    const first = await keyOf(world, 41)
    expect(asker(first)).toEqual({ who: "graph", workspace: "team" })
    gate.open()
    await ended(world)
    expect(asker(first)).toEqual({ who: "nobody", reason: "key_unknown" })
    // A run that is stopped loses it too.
    const stopped = await open({ scenario: { dump, hang: true }, workspace: "team" })
    const second = await keyOf(stopped, 42)
    expect(second).not.toBe(first)
    expect(asker(second)).toMatchObject({ who: "graph" })
    await stopped.close()
    expect(asker(second)).toEqual({ who: "nobody", reason: "key_unknown" })
    expect(JSON.stringify(records)).not.toContain(second)
  })
})

describe("another workspace's run (SPEC-102, AC-8)", () => {
  it("reads that workspace's graph store and speaks to its own MCP address, whatever the server's GRAPH_DATA_DIR says", async () => {
    const own = join(directory, "data", "workspaces", "b")
    mkdirSync(join(own, "graph"), { recursive: true })
    writeFileSync(join(own, "graph", "graph.sqlite"), "")
    const server = ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: dataDir, GRAPH_DATA_DIR: graphDir, PORT: "8123" }))
    const b = { id: "b", name: "B", storeId: workspaceStoreId("b"), dataDir: own, base: "/w/b", env: { PATH: hostPath }, apart: [] }
    const read = await Effect.runPromise(settings.pipe(
      Effect.provide(workspaceLayer(b).pipe(Layer.provideMerge(Layer.mergeAll(server, NodeServices.layer))))
    ))
    expect(read).toMatchObject({ graphDataDir: join(own, "graph"), port: 8123, base: "/w/b", workspace: "b" })
    const dump = join(directory, "dump.json")
    const world = await open({ ...read, scenario: { dump } })
    await world.start(id(1))
    await ended(world)
    expect(world.asked[0]).toEqual({ data: join(own, "graph"), mcp: "http://127.0.0.1:8123/w/b/mcp", operationId: id(1) })
    const started = blocks("GRAPH_RUN_STARTED")[0]!
    expect(started["workspace"]).toBe("b")
    expect(records.filter((record) => record["function"] === "GraphRun").every((record) => record["workspace"] === "b")).toBe(true)
  })
})

describe("one run at a time, and the stop", () => {
  it("starts one run for two presses, also when they come in one tick, and a new one after the first ends", async () => {
    const gate = release("gate-1")
    const world = await open({ scenario: { gate: gate.gate } })
    const first = await world.start(id(1))
    expect(first._tag).toBe("Success")
    const second = await world.start(id(2))
    expect(second._tag === "Failure" && second.failure).toMatchObject({ _tag: "GraphRunRefused", reason: "already_running", running: id(1) })
    expect(world.asked.length).toBe(1)
    const running = (await world.status()).running!
    expect(running.operationId).toBe(id(1))
    gate.open()
    await ended(world)
    expect((await world.start(id(3)))._tag).toBe("Success")
    await ended(world)
    expect(world.asked.length).toBe(2)

    const together = await open({ scenario: { gate: gate.gate } })
    const both = await Promise.all([together.start(id(4)), together.start(id(5))])
    expect(both.filter((each) => each._tag === "Success").length).toBe(1)
    expect(together.asked.length).toBe(1)
    expect(blocks("GRAPH_RUN_REFUSED").map((record) => record["reason"])).toContain("already_running")
  })

  it("answers host_shutdown after closing, and a scope closed during a run stops the group: stopped, whatever the stub then says", async () => {
    const dump = join(directory, "dump.json")
    const world = await open({
      scenario: { hang: true, dump, onTerm: 5, stdout: JSON.stringify({ run_id: "r", command: "process", outcome: "not_done", reason: "unforeseen" }) }
    })
    expect((await world.start(id(1)))._tag).toBe("Success")
    await until(() => existsSync(dump), "the stub to start")
    const pid = (JSON.parse(readFileSync(dump, "utf8")) as { pid: number }).pid
    await world.close()
    const last = (await world.status()).last!
    expect(last).toMatchObject({ outcome: "stopped", reason: "host_shutdown", exitCode: 5 })
    expect(() => process.kill(pid, 0)).toThrow()
    const spawned = world.asked.length
    const refused = await world.start(id(2))
    expect(refused._tag === "Failure" && refused.failure).toMatchObject({ reason: "host_shutdown" })
    expect(world.asked.length).toBe(spawned)
    expect(blocks("GRAPH_RUN_STOPPING").map((record) => record["reason"])).toEqual(["host_shutdown"])
  })
})

describe("availability", () => {
  const row = (over: Record<string, string>) => ({ row: { ...configured.row, ...over }, models: configured.models })
  const cases: ReadonlyArray<readonly [string, Setup]> = [
    ["module_missing", { noMain: true }],
    ["graph_data_dir_not_absolute", { graphDataDir: "relative/graph" }],
    ["pipeline_disabled", { pipelineDisabled: true }],
    ["pipeline_not_ready", { availability: Effect.succeed({ state: "starting" }) }],
    ["pipeline_not_ready", { availability: Effect.succeed({ state: "down", reason: "disabled" }) }],
    ["model_not_configured", { check: Effect.succeed({ row: undefined, models: new Set() }) }],
    ["model_not_configured", { check: Effect.succeed(row({ state: "not_configured" })) }],
    ["job_without_egress", { check: Effect.succeed(row({ state: "not_configured", reason: "job_without_egress" })) }],
    ["off", { check: Effect.succeed(row({ state: "off", reason: "off" })) }],
    ["key_by_variable", { check: Effect.succeed(row({ keySource: "env" })) }],
    ["key_missing", { check: Effect.succeed(row({ key: "missing" })) }],
    ["key_file_unsafe", { check: Effect.succeed(row({ key: "unsafe" })) }],
    ["key_missing", { check: Effect.succeed(row({ key: "waiting" })) }],
    ["egress_none", { check: Effect.succeed(row({ egress: "none" })) }]
  ]
  for (const [reason, setup] of cases) {
    it(`is ${reason}: the status says so, and a press is refused with it and spawns nothing, also after a status that said available`, async () => {
      const world = await open(setup)
      const status: GraphStatus = await world.status()
      expect(status).toMatchObject({ available: false, reason })
      const pressed = await world.start(id(1))
      expect(pressed._tag === "Failure" && pressed.failure).toMatchObject({ _tag: "GraphRunRefused", reason })
      expect(world.asked.length).toBe(0)
    })
  }

  it("is graph_not_set_up without graph.sqlite, and the directory is not created", async () => {
    rmSync(join(graphDir, "graph.sqlite"))
    rmSync(graphDir, { recursive: true })
    const world = await open()
    expect(await world.status()).toMatchObject({ available: false, reason: "graph_not_set_up" })
    const pressed = await world.start(id(1))
    expect(pressed._tag === "Failure" && pressed.failure).toMatchObject({ reason: "graph_not_set_up" })
    expect(existsSync(graphDir)).toBe(false)
    // A directory with no regular file graph.sqlite is the same.
    mkdirSync(join(graphDir, "graph.sqlite"), { recursive: true })
    expect(await world.status()).toMatchObject({ available: false, reason: "graph_not_set_up" })
  })

  it("is judged in the order of the list, and a press that finds a run in hand is already_running, not the reason", async () => {
    const world = await open({ noMain: true, graphDataDir: "relative", pipelineDisabled: true })
    expect((await world.status()).reason).toBe("module_missing")
    const gate = release("gate-order")
    const running = await open({ scenario: { gate: gate.gate } })
    await running.start(id(1))
    rmSync(join(graphDir, "graph.sqlite"))
    const again = await running.start(id(2))
    expect(again._tag === "Failure" && again.failure).toMatchObject({ reason: "already_running", running: id(1) })
    gate.open()
  })

  it("logs the availability once per change, not at every status", async () => {
    const world = await open()
    await world.status()
    await world.status()
    expect(blocks("GRAPH_RUN_AVAILABILITY").map((record) => [record["available"], record["reason"]])).toEqual([[true, "-"]])
    rmSync(join(graphDir, "graph.sqlite"))
    await world.status()
    await world.status()
    expect(blocks("GRAPH_RUN_AVAILABILITY").map((record) => [record["available"], record["reason"]])).toEqual([[true, "-"], [false, "graph_not_set_up"]])
  })
})

describe("the relay of the child's log", () => {
  const models = new Set([MODEL])
  const classify = graphFields(models)
  const accepted = (key: string, value: string) => classify(key, value) !== rejected

  it("relays only typed graph observations with their own request and attempt", async () => {
    const head = (block: string) => `2027-02-01 10:00:00,000 [IMP:7][model][${block}] run_id=${id(2)} operation_id=${id(1)} run=${id(3)}`
    const call = `request_id=${id(4)} provider_stage=graph_direct stage=second_look attempt=4 stage_attempt=1`
    const attempt = `attempt_id=${id(5)}`
    const lines = [
      `${head("PROVIDER_REQUESTED")} ${call}`,
      `${head("PROVIDER_DISPATCHED")} ${call} ${attempt} attempt_kind=initial`,
      `${head("PROVIDER_FINISHED")} ${call} ${attempt} http_status=200 provider_outcome=cut provider_reason=stream_cut`,
      `${head("PROVIDER_CLOSED")} ${call} dispatch_count=1 provider_outcome=cut provider_reason=stream_cut`,
      `${head("GRAPH_ASSERTION_RESULT")} batch=0 claim=1 key=0123456789abcdef outcome=recorded action=written lake_id=${id(6)} assertion_sha256=${"f".repeat(64)}`,
      ...["unexpected=1", "attempt_id=1", "provider_reason=private_marker", "host=private_marker", "provider_outcome=ok,ok"].map(
        (bad) => `${head("PROVIDER_FINISHED")} ${call} ${bad}`
      )
    ]
    const world = await open({ scenario: { stderr: lines }, relayEveryMs: 0 })
    await world.start(id(1))
    await ended(world)
    expect(blocks("RELAY_DROPPED").reduce((sum, record) => sum + (record["dropped_lines"] as number), 0)).toBe(5)
    expect(blocks("PROVIDER_FINISHED")).toMatchObject([{ operation_id: id(1), request_id: id(4), attempt_id: id(5), http_status: 200, provider_outcome: "cut" }])
    expect(blocks("GRAPH_ASSERTION_RESULT")).toMatchObject([{ batch: 0, claim: 1, lake_id: id(6), assertion_sha256: "f".repeat(64) }])
    expect(JSON.stringify(records)).not.toContain("private_marker")
  })

  it("relays the fields and the reasons of a cut pass (SPEC-096 Amendment (b)): counts as numbers, the two reasons as codes, no part's content", () => {
    for (const [key, value] of [["cut", "1"], ["parts", "3"], ["parts_dropped", "1"], ["tokens_out_max", "16384"]] as const) {
      expect(classify(key, value)).toBe(Number(value))
    }
    for (const reason of ["answer_cut", "part_invalid"]) expect(classify("reason", reason)).toBe(reason)
    expect(accepted("reason", "answer part2.json with a name")).toBe(false)
  })

  // The events the specification names; the module writes many more (the Lake's writes, the registry's loading), whose fields
  // the classifier need not accept.
  const listed = new Set([
    "RUN_STARTED", "RUN_FINISHED", "TEST_LAKE_CONFIRMED", "MODEL_CONFIGURED", "EGRESS_DECIDED", "EGRESS_REFUSED", "NOTE_RUN_STARTED",
    "NOTE_READ", "MODEL_CALL_SENT", "MODEL_CALL_ANSWERED", "MODEL_CALL_FAILED", "NOTE_RUN_FINISHED", "NOTE_RUN_SKIPPED"
  ])
  // The module's own lines carry the operation ID its test gave; a run of the server gives its own, which the lines then carry.
  const own = (lines: ReadonlyArray<string>, operationId: string) => lines.map((line) => line.replaceAll(sampleOperation, operationId))
  const blockOf = (line: string) => /\]\[(\w+)\] /.exec(line)![1]!

  it("passes whole the events the specification lists, written by the module's own code, and counts nothing dropped", async () => {
    const lines = own(samples.flatMap((each) => each.stderr).filter((line) => listed.has(blockOf(line))), id(1))
    const world = await open({ scenario: { stderr: lines, stdout: JSON.stringify(sample(0).line), exit: 0 }, relayEveryMs: 0 })
    await world.start(id(1))
    await ended(world)
    expect(blocks("RELAY_DROPPED")).toEqual([])
    const relayed = new Set(records.filter((record) => record.source === "python").map((record) => record.block))
    for (const block of [
      "RUN_STARTED", "RUN_FINISHED", "TEST_LAKE_CONFIRMED", "MODEL_CONFIGURED", "EGRESS_DECIDED", "NOTE_RUN_STARTED", "NOTE_READ",
      "MODEL_CALL_SENT", "MODEL_CALL_ANSWERED", "NOTE_RUN_FINISHED"
    ]) expect(relayed.has(block), block).toBe(true)
    const sent = records.find((record) => record.block === "MODEL_CALL_SENT")!
    expect(sent["host"]).toBe("api.openai.com")
    expect(sent["operation_id"]).toBe(id(1))
    // The run's own and the child's lines are one story: the child's carry the operation ID the server gave it.
  })

  it("relays the lines of a whole run, the listed events among them, and counts what it dropped", async () => {
    for (const exit of [0, 7, 8]) {
      records.length = 0
      const lines = own(samples.filter((each) => each.exit === exit).flatMap((each) => each.stderr), id(10 + exit))
      const world = await open({ scenario: { stderr: lines, exit }, relayEveryMs: 0 })
      await world.start(id(10 + exit))
      await ended(world)
      const relayed = records.filter((record) => record.source === "python")
      for (const block of new Set(lines.map(blockOf))) {
        if (listed.has(block)) expect(relayed.some((record) => record.block === block), `${block} of exit ${exit}`).toBe(true)
      }
      const dropped = blocks("RELAY_DROPPED").reduce((sum, record) => sum + (record["dropped_lines"] as number), 0)
      expect(relayed.length + dropped, `exit ${exit}`).toBe(lines.length)
    }
    // The first four of the quota stop: the model call failed, an egress refusal, a skipped note.
    const failed = samples.flatMap((each) => each.stderr).map(blockOf)
    for (const block of ["MODEL_CALL_FAILED", "EGRESS_REFUSED", "NOTE_RUN_SKIPPED"]) expect(failed).toContain(block)
  })

  it("drops no line the module's own code wrote, of any event, in any of its runs (AC-24 ii.3)", async () => {
    for (const exit of new Set(samples.map((each) => each.exit))) {
      records.length = 0
      const lines = own(samples.filter((each) => each.exit === exit).flatMap((each) => each.stderr), id(40 + exit))
      const world = await open({ scenario: { stderr: lines, exit }, relayEveryMs: 0 })
      await world.start(id(40 + exit))
      await ended(world)
      expect(blocks("RELAY_DROPPED"), `exit ${exit}`).toEqual([])
      expect(records.filter((record) => record.source === "python").length, `exit ${exit}`).toBe(lines.length)
    }
  })

  it("accepts every key's value in each form the module writes, and refuses what is not of the form", () => {
    const fields = readFileSync(new URL("./fixtures/graph-fields.jsonl", import.meta.url), "utf8").trim().split("\n")
      .map((row) => JSON.parse(row) as { key: string; value: string })
    expect(fields.length).toBeGreaterThan(50)
    for (const { key, value } of fields) expect(accepted(key, value), `${key}=${value}`).toBe(true)
    const short = "0123456789abcdef"
    const quota = "The_model_provider_reports_that_this_account_has_no_credit;_no_further_note_was_read."
    // The allowance stop's own sentence and fields (SPEC-096 amendment (j), j6): the sentence only whole, `cause` a code, `allowance` a decimal.
    const allowance = "The_model_provider_reports_that_the_subscription's_allowance_for_this_period_is_used_up;_it_resets_later;_no_further_note_was_read."
    expect(accepted("message", allowance)).toBe(true)
    expect(accepted("message", allowance + "_more")).toBe(false)
    expect(accepted("cause", "insufficient_quota")).toBe(true)
    expect(accepted("cause", "Has Space")).toBe(false)
    expect(classify("allowance", "0.000400")).toBe(0.0004)
    expect(classify("allowance_usd", "0.5")).toBe(0.5)
    for (const [key, value] of [
      ["action", "Opened"], ["class", "a b"], ["class", "/etc/passwd"], ["client", "kos-graph/not-a-uuid"], ["client", "other"],
      ["code", "-abc"], ["code", "Upper"], ["fault", "../x"], ["key", "sk-secret"], ["key", "/tmp/k"],
      ["write_key", "0123456789abcde"], ["write_key", short + "0"], ["winner", "ABCDEF0123456789"], ["keys", short + ",note_text"],
      ["digest", "xyz"], ["sha256", short + "," + "short"], ["entry", "P-"], ["entry", "p-0001"], ["file", "/Users/x/f.toml"],
      ["files", "F-1,notes.md"], ["message", "Some_note_text_here"], ["message", quota + "_more"], ["lake_id", "system:"],
      ["material", "two words"], ["material", "/etc"], ["lake_id", "system:/etc"], ["lake_id", "Alias_Name"], ["subject", "Dauren"], ["object", "system:A b"],
      ["minutes", "12x"], ["minutes", "word"], ["as_of", "2027-2-1"], ["as_of", "yesterday"], ["protocol", "2025-06-18,x"],
      ["new", "A note's sentence"], ["old", "1e20"], ["old", "12-3"], ["tool", "Create"], ["type", "Two Words"], ["role", "x/y"],
      ["time_kind", "A"], ["precision", "1.5.2x"], ["reference_rule", "Upper"],
      // The Harness route's fields (SPEC-089, SPEC-096): only the module's own input names, a place in the answer, a version, codes.
      ["files", "REQUEST.md:3609,notes/Dauren.md:120"], ["files", "note/SOURCE.md"], ["files", "note/windows/w1.md:x"],
      ["files", "../KNOWN.tsv:1"], ["files", "note/BODY.md:12"], ["item", "items[3].quote"], ["item", "Dauren"], ["item", "o1"],
      ["item", "items[x]"], ["item", "items[3]. quote"], ["item", "items[123456]"], ["prompt_sha256", "note_text"],
      ["package", "latest"], ["package", "0.2.2-rc.5;x"], ["image", "34e5d1377d77f8f"],
      ["route", "Harness"], ["tool_calls", "read:4,Bash Tool:1"], ["provider_order", "wafer,/etc"], ["header_from", "Dauren Alzhanov"],
      ["budget_usd", "0.1x"], ["note_left_usd", "much"],
      ["charged", "0.1x"], ["seconds", "ten"], ["spend_cap", "1e3"]
    ] as const) expect(accepted(key, value), `${key}=${value}`).toBe(false)
  })

  it("drops, whole and counted, a line with a code under an unlisted key, a model not in the check, or a host that holds a path", async () => {
    const base = "2027-02-01 10:00:00,000 [IMP:9][extract][NOTE_RUN_FINISHED] run_id=" + id(1) + " operation_id=" + id(1)
    const lines = [
      `${base} result=done unlisted_key=some_code`,
      `${base} result=done model=another-model`,
      `${base} result=done host=localhost/path`,
      `${base} result=done host=host:8080`,
      `${base} result=done key=sk-secret`,
      `${base} result=done reason=Has_Upper`,
      `${base} result=done model=${MODEL} host=api.openai.com key=found`
    ]
    const world = await open({ scenario: { stderr: lines }, relayEveryMs: 0 })
    await world.start(id(1))
    await ended(world)
    expect(blocks("RELAY_DROPPED").reduce((sum, record) => sum + (record["dropped_lines"] as number), 0)).toBe(6)
    expect(blocks("NOTE_RUN_FINISHED").length).toBe(1)
    expect(JSON.stringify(records)).not.toContain("sk-secret")
  })

  it("classifies a field by its key and the form of its value", () => {
    for (const [key, value] of [
      ["ms", "12"], ["cost", "0.001234"], ["cost_usd", "0.5"], ["x", "-"], ["x", "none"], ["x", "true"], ["x", "false"],
      ["content_id", "sha256:" + "a".repeat(64)], ["request_sha256", "b".repeat(64)], ["run_id", id(5)], ["reason", "egress_not_allowed"],
      ["status", "429"], ["status", "ok"], ["error_class", "ConnectionError"], ["key", "found"], ["model", MODEL], ["model", "none"],
      ["host", "api.openai.com"], ["host", "127.0.0.1"], ["host", "::1"], ["reason", "a_b,c_d"], ["layer", "synthetic"]
    ] as const) expect(accepted(key, value), `${key}=${value}`).toBe(true)
    for (const [key, value] of [
      ["cost", "0.0000000001234"], ["other", "0.5"], ["other", "word"], ["key", "sk-1"], ["model", "unknown-model"], ["host", "a/b"],
      ["host", "h:80"], ["reason", "Upper"], ["reason", "a_b,Upper"], ["error_class", "has space"], ["other", "a".repeat(5)]
    ] as const) expect(accepted(key, value), `${key}=${value}`).toBe(false)
  })

  it("moves the phase and the counts as the relayed events say", async () => {
    const world = await open({
      scenario: {
        stderr: [
          "2027-02-01 10:00:00,000 [IMP:6][cli][RUN_STARTED] run_id=" + id(1) + " operation_id=" + id(1) + " command=process",
          "2027-02-01 10:00:00,001 [IMP:9][guard][TEST_LAKE_CONFIRMED] run_id=" + id(1) + " operation_id=" + id(1) + " marker=" + id(9)
        ],
        gate: release("gate-phase").gate
      }
    })
    await world.start(id(1))
    await until(async () => (await world.status()).running?.phase === "listing", "the phase listing")
    expect(blocks("GRAPH_RUN_PHASE").map((record) => record["phase"])).toEqual(["checking", "listing"])

    const note = (extra: string) => "2027-02-01 10:00:01,000 [IMP:9][extract][" + extra
    const gate = release("gate-counts")
    const lines = [
      "2027-02-01 10:00:00,000 [IMP:6][cli][RUN_STARTED] run_id=" + id(2) + " operation_id=" + id(2) + " command=process",
      "2027-02-01 10:00:00,001 [IMP:9][guard][TEST_LAKE_CONFIRMED] run_id=" + id(2) + " operation_id=" + id(2) + " marker=" + id(9),
      note("NOTE_RUN_STARTED] run=" + id(3) + " operation_id=" + id(2)),
      note("NOTE_RUN_FINISHED] run=" + id(3) + " operation_id=" + id(2) + " result=done reason=- enriched=2"),
      note("NOTE_RUN_FINISHED] run=" + id(4) + " operation_id=" + id(2) + " result=done reason=- enriched=1"),
      note("NOTE_RUN_FINISHED] run=" + id(5) + " operation_id=" + id(2) + " result=not_done reason=egress_not_allowed enriched=0"),
      note("NOTE_RUN_FINISHED] run=" + id(6) + " operation_id=" + id(2) + " result=not_done reason=egress_not_allowed enriched=0"),
      note("NOTE_RUN_SKIPPED] run=" + id(7) + " operation_id=" + id(2) + " reason=unchanged"),
      note("NOTE_RUN_SKIPPED] run=" + id(8) + " operation_id=" + id(2) + " reason=epoch_updated"),
      note("NOTE_RUN_SKIPPED] run=" + id(9) + " operation_id=" + id(2) + " reason=not_final"),
      // The same note run's closing line after a skip says `skipped`/`unchanged`: it is not counted a second time.
      note("NOTE_RUN_FINISHED] run=" + id(9) + " operation_id=" + id(2) + " result=skipped reason=not_final enriched=0")
    ]
    const counting = await open({ scenario: { stderr: lines, gate: gate.gate } })
    await counting.start(id(2))
    await until(async () => ((await counting.status()).running?.notes.done ?? 0) === 2 && (await counting.status()).running?.phase === "processing", "the counts")
    expect((await counting.status()).running).toMatchObject({ notes: { done: 2, unchanged: 2, skipped: 1, notDone: 2 } })
    gate.open()
    const last = await ended(counting)
    expect(last.notDoneReasons).toEqual({ egress_not_allowed: 2 })
    expect(last.counts?.["enriched"]).toBe(3)
  })
})

describe("the end of a run", () => {
  const withLine = (exit: number, line: unknown, stderr: ReadonlyArray<string> = []) => ({ exit, stdout: typeof line === "string" ? line : JSON.stringify(line), stderr })

  it("gives the outcome and reason of each exit status from the module's own output lines", async () => {
    const table: ReadonlyArray<readonly [number, string | undefined, string, string | undefined]> = [
      [0, undefined, "done", undefined],
      [7, undefined, "not_done", undefined],
      [8, undefined, "stopped", "quota_exhausted"],
      [2, "owner_missing", "refused", "owner_missing"],
      [3, "in_use", "refused", "store_in_use"],
      [4, "flag_missing", "refused", "flag_missing"],
      [6, undefined, "refused", "bad_format"],
      [5, "too_new", "failed", "too_new"]
    ]
    for (const [exit, reason, outcome, shown] of table) {
      const real = sample(exit, reason)
      const world = await open({ scenario: withLine(exit, real.line, real.stderr) })
      await world.start(id(1))
      const last = await ended(world)
      expect(last, `exit ${exit}`).toMatchObject({ outcome, exitCode: exit })
      expect(last.reason, `exit ${exit}`).toBe(shown)
    }
  })

  it("shapes the other lines of the contract: exit 1, and exit 5 with a not_done line outcome or no reason", async () => {
    const done = sample(0).line!
    const cases: ReadonlyArray<readonly [number, Record<string, unknown>, string, string | undefined]> = [
      [1, { ...done, outcome: "done", claims_refused: 2 }, "done_with_refusals", undefined],
      [5, { ...done, outcome: "not_done", reason: "unforeseen" }, "failed", "unforeseen"],
      [5, { ...done, outcome: "not_done" }, "failed", "unknown"],
      [5, { ...done, outcome: "refused", reason: "Not A Code!" }, "failed", "unknown"],
      [9, { ...done }, "failed", "exited"],
      // SPEC-096 amendment (j), j6: a stop for the subscription's allowance names its own reason; any other exit 8 stays a quota stop.
      [8, { ...done, outcome: "not_done", reason: "allowance_exhausted" }, "stopped", "allowance_exhausted"],
      [8, { ...done, outcome: "not_done", reason: "quota_exhausted" }, "stopped", "quota_exhausted"]
    ]
    for (const [exit, line, outcome, reason] of cases) {
      const world = await open({ scenario: withLine(exit, line) })
      await world.start(id(1))
      const last = await ended(world)
      expect(last, `exit ${exit}`).toMatchObject({ outcome, exitCode: exit })
      expect(last.reason).toBe(reason)
    }
    expect(blocks("GRAPH_RUN_FAILED").map((record) => record["reason"])).toEqual(["exited"])
  })

  it("a refused run's line with no counts is refused, not failed, and has no counts", async () => {
    const real = sample(2, "owner_missing")
    const world = await open({ scenario: withLine(2, real.line) })
    await world.start(id(1))
    const last = await ended(world)
    expect(last.outcome).toBe("refused")
    expect(last.counts).toBeUndefined()
  })

  it("keeps the counts of the line, two proposals (one new) as 2 and 1, and shows neither name anywhere", async () => {
    const done = sample(0).line!
    const line = {
      ...done, cost_usd: 0.0042, cost_unknown: 1, notes: 3, done: 2, unchanged: 1, objects_created: 4, claims: 5, refused: 1,
      contradictions: [{ a: "Invented Contradiction Name" }],
      proposals: [{ name: "Invented Proposal Alpha", new: true, kind: "object_type" }, { name: "Invented Proposal Beta", new: false }],
      proposals_suppressed: 1, proposals_existing_type: 2, note: "Invented Secret Text", extra: { name: "Invented Nested Name" }
    }
    const world = await open({ scenario: withLine(0, line) })
    await world.start(id(1))
    const last = await ended(world)
    expect(last.countsFrom).toBe("line")
    expect(last.counts).toMatchObject({
      notes: 3, done: 2, unchanged: 1, objectsCreated: 4, claims: 5, refused: 1, costUsd: 0.0042, costUnknown: 1, contradictions: 1,
      proposals: 2, proposalsNew: 1, proposalsSuppressed: 1, proposalsExistingType: 2
    })
    const everything = JSON.stringify([last, records, await world.status()])
    for (const name of ["Invented Proposal Alpha", "Invented Proposal Beta", "Invented Secret Text", "Invented Nested Name", "Invented Contradiction Name"]) {
      expect(everything).not.toContain(name)
    }
  })

  it("takes the counts from the relayed RUN_FINISHED when the line is over 256 KiB, not JSON, or absent", async () => {
    const real = samples.find((each) => each.exit === 0)!
    for (const scenario of [
      { exit: 0, bigStdout: 300_000, stderr: real.stderr },
      { exit: 0, stdout: "this is not json", stderr: real.stderr },
      { exit: 0, stderr: real.stderr }
    ]) {
      const world = await open({ scenario })
      await world.start(id(1))
      const last = await ended(world)
      expect(last, JSON.stringify(Object.keys(scenario))).toMatchObject({ outcome: "done", countsFrom: "log" })
      expect(last.counts).toMatchObject({ notes: real.line!["notes"] ?? 1, done: 1 })
      // Cost and proposals are unknown then.
      expect(last.counts?.["costUsd"]).toBeUndefined()
      expect(last.counts?.["proposals"]).toBeUndefined()
    }
    expect(blocks("GRAPH_RUN_FINISHED").map((record) => record["counts_from"])).toEqual(["log", "log", "log"])
  })

  it("a stub that never exits is stopped at the limit as failed time_limit, its group gone", async () => {
    const dump = join(directory, "dump.json")
    const world = await open({ scenario: { hang: true, ignoreTerm: true, dump }, limitMs: 300, graceMs: 200 })
    await world.start(id(1))
    await until(() => existsSync(dump), "the stub to start")
    const pid = (JSON.parse(readFileSync(dump, "utf8")) as { pid: number }).pid
    const last = await ended(world)
    expect(last).toMatchObject({ outcome: "failed", reason: "time_limit" })
    expect(() => process.kill(pid, 0)).toThrow()
    expect(blocks("GRAPH_RUN_STOPPING").map((record) => record["reason"])).toEqual(["time_limit"])
    expect(blocks("GRAPH_RUN_FAILED").map((record) => record["reason"])).toEqual(["time_limit"])
    // The button is offered again.
    expect((await world.status()).available).toBe(true)
  })

  it("a spawn that fails is failed spawn_failed and offers the button again", async () => {
    // A command that is not there.
    const launch: GraphLaunch = {
      cwd: directory, mainPath, pythonPath: directory, limitMs: 5_000, graceMs: 100,
      command: () => [join(directory, "no-such-command")]
    }
    const failing = await open({ launch })
    await failing.start(id(1))
    const last = await ended(failing)
    expect(last).toMatchObject({ outcome: "failed", reason: "spawn_failed" })
    expect((await failing.status()).available).toBe(true)
  })

  it("keeps the refusal and fails a successful child with no summary", async () => {
    const gate = release("gate-no-output")
    const world = await open({ scenario: { gate: gate.gate } })
    await world.start(id(1))
    await world.start(id(2))
    expect(blocks("GRAPH_RUN_REFUSED")[0]).toMatchObject({ reason: "already_running", running: id(1) })
    gate.open()
    expect(await ended(world)).toMatchObject({ outcome: "failed", reason: "totals_unavailable", exitCode: 0 })
    expect(blocks("GRAPH_RUN_FINISHED")[0]).toMatchObject({ outcome: "failed", reason: "totals_unavailable", exit_code: 0 })
  })

  const event = (block: string, n: number, details: string) =>
    `2027-02-01 10:00:01,000 [IMP:9][extract][${block}] operation_id=${id(1)} run=${id(n)} ${details}`
  const skip = (n: number, reason: string) => event("NOTE_RUN_SKIPPED", n, `reason=${reason}`)
  const finishSkip = (n: number, reason: string) => event("NOTE_RUN_FINISHED", n, `result=skipped reason=${reason}`)
  const empty = { notes: 0, done: 0, unchanged: 0, skipped: 0, not_done: 0 }
  const run = async (line: unknown, stderr: ReadonlyArray<string>, exit = 0) => {
    const world = await open({ scenario: withLine(exit, line, stderr) })
    await world.start(id(1))
    return ended(world)
  }

  it("explains each paired skip once and distinguishes a missing note from a missing description", async () => {
    for (const reason of ["not_final", "not_enriched", "no_note"]) {
      const stderr = [1, 2, 3, 4].flatMap((n) => [skip(n, reason), finishSkip(n, reason)])
      const last = await run({ ...empty, notes: 4, skipped: 4 }, stderr)
      const deferred = reason === "not_final" ? 4 : 0
      expect(last).toMatchObject({
        // T-419: a file that has no note waits for nothing a later run adds, so it does not make the run incomplete
        outcome: reason === "no_note" ? "done" : "not_done", countsFrom: "line", exitCode: 0, skippedReasons: { [reason]: 4 },
        counts: { notes: 4, skipped: 4, deferred, done: 0, unchanged: 0, notDone: 0 }
      })
      expect(blocks("GRAPH_RUN_FINISHED").at(-1)).toMatchObject({
        [`skipped_${reason}`]: 4, deferred, counts_from: "line", outcome: reason === "no_note" ? "done" : "not_done"
      })
    }
  })

  it("counts a file without a note but ends the run complete only when nothing else is left (T-419)", async () => {
    const two = [1, 2].flatMap((n) => [skip(n, "no_note"), finishSkip(n, "no_note")])
    const withNoNote = { ...empty, notes: 3, done: 1, skipped: 2 }
    expect(await run(withNoNote, two)).toMatchObject({ outcome: "done", skippedReasons: { no_note: 2 }, counts: { skipped: 2 } })
    expect(await run({ ...withNoNote, claims_refused: 1 }, two)).toMatchObject({ outcome: "done_with_refusals" })
    // another skip beside them, a note not done, an unknown reason, and a stop each still make the run incomplete
    const other = (reason: string) => [...two, skip(3, reason), finishSkip(3, reason)]
    for (const reason of ["not_final", "not_enriched", "version_changed", "attempts_exhausted", "transcripts_not_allowed",
      "reader_not_supported", "source_content_mismatch", "secret_example"]) {
      expect(await run({ ...withNoNote, notes: 4, skipped: 3 }, other(reason)), reason).toMatchObject({ outcome: "not_done" })
    }
    expect(await run({ ...withNoNote, not_done: 1, notes: 4 }, two, 1)).toMatchObject({ outcome: "not_done" })
    expect(await run({ ...withNoNote, stopped: "provider_refused", not_started: 1 }, two, 8)).toMatchObject({ outcome: "stopped" })
    expect(await run(withNoNote, [skip(1, "no_note")])).toMatchObject({ outcome: "not_done" })   // two skips, one explained: the rest is unknown
  })

  it("counts a file that is not in a watched folder by its own reason and does not end the run incomplete for it", async () => {
    const gone = [skip(1, "not_watched"), finishSkip(1, "not_watched")]
    const line = { ...empty, notes: 2, done: 1, skipped: 1 }
    expect(await run(line, gone)).toMatchObject({ outcome: "done", skippedReasons: { not_watched: 1 }, counts: { skipped: 1, deferred: 0 } })
    expect(blocks("GRAPH_RUN_FINISHED").at(-1)).toMatchObject({ skipped_not_watched: 1, outcome: "done" })
    const waits = [...gone, skip(2, "not_final"), finishSkip(2, "not_final")]
    expect(await run({ ...line, done: 0, skipped: 2 }, waits)).toMatchObject({ outcome: "not_done", skippedReasons: { not_watched: 1, not_final: 1 } })
  })

  it("separates failed notes and refused claims from waiting and unstarted notes", async () => {
    const mixed = { notes: 4, done: 1, unchanged: 1, skipped: 1, not_done: 1, claims_refused: 2 }
    const events = [skip(3, "epoch_updated"), skip(4, "not_final"), event("NOTE_RUN_FINISHED", 5, "result=not_done reason=model_not_configured")]
    const last = await run(mixed, events, 1)
    expect(last).toMatchObject({
      outcome: "not_done", exitCode: 1, skippedReasons: { not_final: 1 }, notDoneReasons: { model_not_configured: 1 },
      counts: { notes: 4, done: 1, unchanged: 1, skipped: 1, deferred: 1, notDone: 1, claimsRefused: 2 }
    })
    expect(await run({ ...mixed, stopped: "provider_refused", not_started: 2 }, events, 8)).toMatchObject({
      outcome: "stopped", stopped: "provider_refused", counts: { notes: 4, notStarted: 2 }
    })
    expect(await run({ ...empty, stopped: "provider_refused", not_started: 2 }, [])).toMatchObject({ outcome: "not_done" })
    expect(await run({ ...empty, notes: 1, skipped: 1, claims_refused: 1 }, [skip(1, "no_note")], 1))
      .toMatchObject({ outcome: "done_with_refusals", counts: { claimsRefused: 1, skipped: 1 } })   // T-419: a file without a note is not incomplete
  })

  it("separates version changes before extraction from attempts withheld before publication", async () => {
    const last = await run({ ...empty, notes: 2, skipped: 1, not_done: 1 }, [
      event("NOTE_WAITING", 1, "stage=plan reason=not_final"),
      event("NOTE_REVISITED", 1, "stage=revisit reason=version_changed"),
      skip(1, "version_changed"), finishSkip(1, "version_changed"),
      event("NOTE_IDENTITY", 2, "stage=publish reason=version_changed"),
      event("NOTE_RUN_FINISHED", 2, "result=not_done reason=version_changed")
    ], 7)
    expect(last).toMatchObject({
      outcome: "not_done", skippedReasons: { version_changed: 1 }, notDoneReasons: { version_changed: 1 },
      counts: { notes: 2, skipped: 1, notDone: 1, deferred: 0 }
    })
    expect(blocks("GRAPH_RUN_FINISHED")[0]).toMatchObject({ skipped_version_changed: 1, deferred: 0 })
    expect(blocks("RELAY_DROPPED")).toEqual([])
  })

  it("keeps verified reasons only and withholds an uncertain deferred count", async () => {
    const line = { ...empty, notes: 2, skipped: 2 }
    for (const events of [
      [], [skip(1, "not_final"), finishSkip(1, "not_enriched")],
      [skip(1, "no_note"), skip(2, "no_note"), skip(3, "no_note")], [skip(1, "secret_example")]
    ]) {
      const last = await run(line, events)
      expect(last.skippedReasons).toEqual({ unknown: 2 })
      expect(last.counts?.skipped).toBe(2)
      expect(last.counts).not.toHaveProperty("deferred")
      expect(JSON.stringify([records, last])).not.toContain("secret_example")
    }
    expect((await run(line, [skip(1, "not_final")])).skippedReasons).toEqual({ not_final: 1, unknown: 1 })
  })

  it("rejects impossible, incomplete and conflicting totals even after exit zero", async () => {
    const summary = event("RUN_FINISHED", 2, "command=process notes=1 done=0 unchanged=0 skipped=1 not_done=0")
    for (const [line, events] of [
      [JSON.stringify({ ...empty, notes: 1, skipped: 1 }) + "\n" + JSON.stringify(empty), []],
      [{ notes: 0 }, []], [{ ...empty, notes: 1 }, []], [{ ...empty, done: -1, skipped: 1 }, []],
      [{ ...empty, notes: 0.5, done: 0.5 }, []], [empty, [summary]], [empty, [skip(1, "no_note")]],
      [empty, [finishSkip(1, "not_final")]], [empty, [event("NOTE_RUN_FINISHED", 2, "result=not_done")]],
      ["", [summary, event("RUN_FINISHED", 2, "command=process notes=0 done=0 unchanged=0 skipped=0 not_done=0")]]
    ] as const) expect(await run(line, events)).toMatchObject({ outcome: "failed", exitCode: 0 })
    expect(await run("", [skip(1, "not_final"), summary])).toMatchObject({
      outcome: "not_done", countsFrom: "log", counts: { skipped: 1, deferred: 1 }
    })
    expect(await run(empty, [])).toMatchObject({ outcome: "done", counts: { notes: 0 } })
    expect(await run({ ...empty, notes: 1, unchanged: 1 }, [skip(3, "unchanged")])).toMatchObject({
      outcome: "done", counts: { unchanged: 1, skipped: 0 }
    })
  })

  it("a refused start in the log holds the reason and the run in hand", async () => {
    const gate = release("gate-log")
    const world = await open({ scenario: { gate: gate.gate, stdout: JSON.stringify(sample(0).line) } })
    await world.start(id(1))
    await world.start(id(2))
    expect(blocks("GRAPH_RUN_REFUSED")[0]).toMatchObject({ reason: "already_running", running: id(1) })
    expect(blocks("GRAPH_RUN_REQUESTED").map((record) => record["operation_id"])).toEqual([id(1), id(2)])
    gate.open()
    await ended(world)
    expect(blocks("GRAPH_RUN_FINISHED")[0]).toMatchObject({ outcome: "done", reason: "-", exit_code: 0 })
  })
})

describe("SPEC-096 amendment (m), m3 (AC-53): a stopped run's output line", () => {
  const stoppedLine = {
    outcome: "not_done", reason: "harness_key_refused", stopped: "harness_key_refused", not_started: 1, notes: 2, done: 0, not_done: 1,
    harness_cost_usd: 0, cost_usd: 0, proposals: [{ name: "n", new: true }]
  }
  const allowanceLine = { outcome: "not_done", reason: "allowance_exhausted", stopped: "allowance_exhausted", not_started: 1, notes: 2, done: 1, harness_cost_usd: 0 }

  it("reads `stopped` as a reason and keeps the counts, the cost and the proposals of the line", () => {
    const read = readOutputLine(`${JSON.stringify(stoppedLine)}\n`, false)!
    expect(read).toBeDefined()
    expect(read).toMatchObject({ reason: "harness_key_refused", stopped: "harness_key_refused", harnessCostUsd: 0 })
    expect(read.counts).toMatchObject({ notes: 2, notDone: 1, notStarted: 1, proposals: 1, proposalsNew: 1 })
    expect(read.counts).not.toHaveProperty("stopped")
    const allowance = readOutputLine(`${JSON.stringify(allowanceLine)}\n`, false)!
    expect(allowance).toMatchObject({ reason: "allowance_exhausted", stopped: "allowance_exhausted" })
    expect(readOutputLine(`${JSON.stringify({ ...stoppedLine, stopped: "Not A Code!" })}\n`, false)!.stopped).toBeUndefined()
  })

  it("answers the exit-7 run with its stop and its count, from the line, and the exit-8 run with the allowance's words", async () => {
    const seven = await open({ scenario: { exit: 7, stdout: JSON.stringify(stoppedLine) } })
    await seven.start(id(1))
    const last = await ended(seven)
    expect(last).toMatchObject({ outcome: "not_done", stopped: "harness_key_refused", countsFrom: "line", exitCode: 7 })
    expect(last.counts).toMatchObject({ notStarted: 1, notes: 2, proposals: 1 })
    const eight = await open({ scenario: { exit: 8, stdout: JSON.stringify(allowanceLine) } })
    await eight.start(id(2))
    expect(await ended(eight)).toMatchObject({ outcome: "stopped", reason: "allowance_exhausted", stopped: "allowance_exhausted", countsFrom: "line" })
  })
})

describe("readOutputLine", () => {
  it("reads the last line, keeps only the named counts, and refuses an overflow", () => {
    const line = readOutputLine(`noise\n${JSON.stringify({ done: 1, reason: "x_y", proposals: [{ name: "n", new: true }], secret: "s" })}\n`, false)!
    expect(line).toEqual({ reason: "x_y", counts: { done: 1, proposals: 1, proposalsNew: 1 }, stopped: undefined })
    expect(readOutputLine("{}", true)).toBeUndefined()
    expect(readOutputLine("", false)).toBeUndefined()
    expect(readOutputLine("[1]", false)).toBeUndefined()
  })
})

// ---- The Harness route of the button (SPEC-089, Amendment 1) ------------------------------------------------------------

describe("the Harness route (SPEC-089, Amendment 1)", () => {
  const chosen = {
    chosen: true, appSpendCap: 0.08, decoded: true, state: "configured", keySource: "file", key: "found", egress: "all"
  } as const
  const check = (over: Record<string, unknown> = {}, harness: Record<string, unknown> | undefined = {}, layer = "synthetic") => Effect.succeed({
    row: { ...configured.row, layer, ...(harness === undefined ? {} : { harness: { ...chosen, ...harness } }), ...over },
    models: configured.models
  })
  const availability = () => blocks("GRAPH_RUN_AVAILABILITY").map((record) => record)

  describe("SPEC-096 amendment (m), m2.6 (AC-50): the Harness route's command holds a pipe from the server", () => {
    const probe = `const fs=require("node:fs");const t=fs.fstatSync(0);fs.writeFileSync("probe.part",JSON.stringify({fifo:t.isFIFO()||t.isSocket(),flag:process.env.KOS_GRAPH_HOST_PIPE??null}));fs.renameSync("probe.part","probe.json");process.stdin.resume();process.stdin.on("end",()=>process.exit(0))`
    it("gives a Harness-route run an open stdin pipe and the variable, and a direct run neither", async () => {
      const file = join(directory, "probe.json")
      const env = { PATH: hostPath, HOME: "/home/x" }
      const harness = await open({ check: check(), inline: probe, env, harnessTiming: { limitMs: 60_000, graceMs: 200 } })
      await harness.start(id(1))
      await until(() => existsSync(file), "the probe")
      expect(JSON.parse(readFileSync(file, "utf8"))).toEqual({ fifo: true, flag: "1" })
      expect((await harness.status()).running).toBeDefined()                                  // the pipe is open: the child is still reading
      await harness.close()                                                                // the server's end stops its child
      rmSync(file)
      const direct = await open({ inline: probe, env })
      await direct.start(id(2))
      await until(() => existsSync(file), "the direct probe")
      expect(JSON.parse(readFileSync(file, "utf8"))).toEqual({ fifo: false, flag: null })
      await ended(direct)                                                                    // stdin is ignored (/dev/null): the probe ends at once
    })
  })

  describe("AC-10: the models file chooses the route", () => {
    it("is the direct route without a cap in the row, whatever else the row holds: route direct, no spendCap", async () => {
      for (const setup of [
        { check: Effect.succeed(configured) },                                                                     // no `harness` at all
        { check: check({}, { chosen: false, appSpendCap: undefined }) },                                           // a null cap, the job configured
        { check: check({}, { chosen: false, appSpendCap: undefined, state: "off", reason: "off" }) }
      ]) {
        records.length = 0
        const world = await open(setup)
        const status = await world.status()
        expect(status).toEqual({ available: true, route: "direct" })
        expect(availability().map((record) => [record["route"], record["spend_cap"]])).toEqual([["direct", undefined]])
        await world.start(id(1))
        const last = await ended(world)
        expect(last.route).toBe("direct")
        expect(last).not.toHaveProperty("harness")
        expect(world.asked[0]).not.toHaveProperty("spendCap")
      }
    })

    it("is the Harness route with a cap: route harness, spendCap 0.08, logged with the cap", async () => {
      const world = await open({ check: check() })
      expect(await world.status()).toEqual({ available: true, route: "harness", spendCap: 0.08 })
      expect(availability()).toHaveLength(1)
      expect(availability()[0]).toMatchObject({ available: true, reason: "-", route: "harness", spend_cap: 0.08 })
      await world.status()
      expect(availability()).toHaveLength(1)                       // logged when it changes, not at every status
    })

    it("logs the availability again when the route or the cap changes, with the same reason", async () => {
      let cap: number | undefined = 0.08
      const check$ = Effect.sync(() => ({
        row: { ...configured.row, layer: "synthetic", ...(cap === undefined ? {} : { harness: { ...chosen, appSpendCap: cap } }) },
        models: configured.models
      }))
      const world = await open({ check: check$ })
      await world.status()
      cap = 0.5
      await world.status()
      cap = undefined
      await world.status()
      expect(availability().map((record) => [record["route"], record["spend_cap"]])).toEqual([["harness", 0.08], ["harness", 0.5], ["direct", undefined]])
    })

    it("chooses the Harness when the row's codes do not decode but the cap is there: harness_not_configured, never route direct", async () => {
      const world = await open({ check: check({}, { decoded: false, state: undefined, keySource: undefined, key: undefined, egress: undefined }) })
      expect(await world.status()).toEqual({ available: false, reason: "harness_not_configured", route: "harness", spendCap: 0.08 })
      const pressed = await world.start(id(1))
      expect(pressed._tag === "Failure" && pressed.failure).toMatchObject({ reason: "harness_not_configured" })
      expect(world.asked.length).toBe(0)
    })

    it("chooses the Harness when the cap is not a number: spend_cap_invalid, and no spendCap in the answer", async () => {
      const world = await open({ check: check({}, { appSpendCap: undefined }) })
      expect(await world.status()).toEqual({ available: false, reason: "spend_cap_invalid", route: "harness" })
      expect(world.asked.length).toBe(0)
    })
  })

  describe("AC-11: the command line, the limits and what is refused up front", () => {
    it("adds `--route harness --spend-cap X` at the end of today's arguments, and nothing else, on the Harness route only", () => {
      const run = { data: "/graph", mcp: "http://127.0.0.1:8100/mcp", operationId: "op-1" }
      const direct = defaultGraphLaunch.command(run)
      expect(defaultGraphLaunch.command({ ...run, spendCap: "0.08" })).toEqual([...direct, "--route", "harness", "--spend-cap", "0.08"])
      expect(direct).toEqual([
        "uv", "run", "--locked", "--no-sync", "--no-env-file", "python", "-B", "-m", "kos_graph", "process",
        "--data", "/graph", "--mcp", "http://127.0.0.1:8100/mcp", "--test-lake", "--all", "--passes", "staged",
        "--operation-id", "op-1", "--log-level", "6"
      ])
      // The direct route's limit and grace are today's; the Harness route's are 240 minutes and 30 seconds.
      expect([defaultGraphLaunch.limitMs, defaultGraphLaunch.graceMs]).toEqual([120 * 60_000, 10_000])
      expect([harnessTiming.limitMs, harnessTiming.graceMs]).toEqual([240 * 60_000, 30_000])
      expect(defaultGraphLaunch.harness).toEqual(harnessTiming)
    })

    it("writes the cap with six decimal places and its trailing zeros removed, never as an exponent", () => {
      for (const [cap, text] of [
        [0.08, "0.08"], [1, "1"], [0.5, "0.5"], [0.000001, "0.000001"], [0.1234567, "0.123457"], [0.1 + 0.2, "0.3"], [0.06, "0.06"], [1e-6, "0.000001"]
      ] as const) expect(spendCapText(cap), String(cap)).toBe(text)
    })

    it("starts the Harness run with the cap, DOCKER_HOST and DOCKER_CONTEXT and no key variable, and a direct run with neither", async () => {
      const dump = join(directory, "dump.json")
      const real = join(directory, "real-data")
      mkdirSync(join(real, "graph"), { recursive: true })
      writeFileSync(join(real, "graph", "graph.sqlite"), "")
      const source: NodeJS.ProcessEnv = {
        PATH: hostPath, HOME: "/home/x", DOCKER_HOST: "unix:///nowhere/docker.sock", DOCKER_CONTEXT: "example", OPENROUTER_API_KEY: "k2", INVENTED_KEY_VAR: "k3"
      }
      const harness = await open({ scenario: { dump }, env: source, dataDir: real, check: check() })
      await harness.start(id(1))
      await ended(harness)
      expect(harness.asked[0]).toEqual({ data: join(real, "graph"), mcp: "http://127.0.0.1:8123/mcp", operationId: id(1), spendCap: "0.08" })
      const seen = JSON.parse(readFileSync(dump, "utf8")).env as Record<string, string>
      const names = Object.keys(seen).filter((name) => !name.startsWith("__CF")).sort()
      expect(names).toEqual([
        "DOCKER_CONTEXT", "DOCKER_HOST", "HOME", "KOS_GRAPH_HOST_PIPE", "KOS_GRAPH_MCP_KEY", "KOS_MODELS_CONFIG", "PATH", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH"
      ])
      expect(seen["KOS_GRAPH_HOST_PIPE"]).toBe("1")
      expect(seen["DOCKER_HOST"]).toBe("unix:///nowhere/docker.sock")
      const started = blocks("GRAPH_RUN_STARTED")[0]!
      expect(started).toMatchObject({ route: "harness", spend_cap: 0.08 })
      expect(String(started["names"])).toContain("KOS_GRAPH_HOST_PIPE")                    // the log names it, never a value
      expect(JSON.stringify(records)).not.toContain("k2")
      expect(JSON.stringify(records)).not.toContain("k3")
      expect(JSON.stringify(records)).not.toContain("nowhere")
      records.length = 0
      rmSync(dump)
      const direct = await open({ scenario: { dump }, env: source, dataDir: real })
      await direct.start(id(2))
      await ended(direct)
      const seenDirect = Object.keys(JSON.parse(readFileSync(dump, "utf8")).env as Record<string, string>).filter((name) => !name.startsWith("__CF")).sort()
      expect(seenDirect).toEqual(["HOME", "KOS_GRAPH_MCP_KEY", "KOS_MODELS_CONFIG", "PATH", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH"])
      expect(direct.asked[0]).toEqual({ data: join(real, "graph"), mcp: "http://127.0.0.1:8123/mcp", operationId: id(2) })
      expect(blocks("GRAPH_RUN_STARTED")[0]).toMatchObject({ route: "direct" })
      expect(blocks("GRAPH_RUN_STARTED")[0]).not.toHaveProperty("spend_cap")
    })

    it("stops a Harness run at the Harness limit, and a direct run at the direct one", async () => {
      // The limit and the grace of the route in hand: a stub launch with a short Harness limit and a long direct one.
      const world = await open({ check: check(), scenario: { hang: true }, limitMs: 60_000, graceMs: 60_000, harnessTiming: { limitMs: 300, graceMs: 100 } })
      await world.start(id(1))
      const last = await ended(world)
      expect(last).toMatchObject({ outcome: "failed", reason: "time_limit", route: "harness" })
      const direct = await open({ scenario: { hang: true }, limitMs: 300, graceMs: 100, harnessTiming: { limitMs: 60_000, graceMs: 60_000 } })
      await direct.start(id(2))
      expect(await ended(direct)).toMatchObject({ outcome: "failed", reason: "time_limit", route: "direct" })
    })

    const faults: ReadonlyArray<readonly [string, Record<string, unknown>, Record<string, unknown>]> = [
      ["harness_not_configured", { state: "off", reason: "off" }, {}],
      ["harness_not_configured", { state: "not_configured", reason: "model_not_configured" }, {}],
      ["harness_key_by_variable", { keySource: "env" }, {}],
      ["harness_key_missing", { key: "missing" }, {}],
      ["key_file_unsafe", { key: "unsafe" }, {}],
      ["harness_key_missing", { key: "waiting" }, {}],
      ["harness_egress_none", { egress: "none" }, {}],
      ["harness_profile_refused", {}, { layer: "customer" }],
      ["harness_profile_refused", {}, { layer: undefined }],
      ["spend_cap_invalid", { appSpendCap: 0 }, {}],
      ["spend_cap_invalid", { appSpendCap: 1.5 }, {}],
      ["spend_cap_invalid", { appSpendCap: 0.0000001 }, {}],
      ["spend_cap_invalid", { appSpendCap: -0.1 }, {}]
    ]
    for (const [reason, harness, row] of faults) {
      it(`refuses ${reason} up front (${JSON.stringify({ ...harness, ...row })}): not available, 409 on a press, no spawn`, async () => {
        const world = await open({
          check: Effect.succeed({ row: { ...configured.row, layer: "synthetic", harness: { ...chosen, ...harness }, ...row }, models: configured.models })
        })
        expect(await world.status()).toMatchObject({ available: false, reason, route: "harness" })
        const pressed = await world.start(id(1))
        expect(pressed._tag === "Failure" && pressed.failure).toMatchObject({ _tag: "GraphRunRefused", reason })
        expect(world.asked.length).toBe(0)
        expect(blocks("GRAPH_RUN_REFUSED").map((record) => record["reason"])).toEqual([reason])
      })
    }

    it("accepts the cap's whole range, 0.000001 to 1.00", async () => {
      for (const cap of [0.000001, 0.06, 1]) {
        const world = await open({ check: check({}, { appSpendCap: cap }) })
        expect((await world.status()).available, String(cap)).toBe(true)
      }
    })

    it("gives the direct row's reason first, also when the Harness row is faulty too", async () => {
      const bad = { state: "off", reason: "off", keySource: "env", key: "missing", egress: "none", appSpendCap: 0 }
      for (const [over, reason] of [
        [{ state: "not_configured" }, "model_not_configured"], [{ state: "off", reason: "off" }, "off"], [{ keySource: "env" }, "key_by_variable"],
        [{ key: "missing" }, "key_missing"], [{ egress: "none" }, "egress_none"]
      ] as const) {
        const world = await open({ check: check(over, bad) })
        expect(await world.status(), reason).toMatchObject({ available: false, reason, route: "harness" })
      }
      const none = await open({ check: Effect.succeed({ row: undefined, models: new Set<string>() }) })
      expect(await none.status()).toEqual({ available: false, reason: "model_not_configured" })
    })

    it("checks the Harness row in the order of the table: the first that fails is the reason", async () => {
      const everything = { state: "not_configured", reason: "model_not_configured", keySource: "env", key: "missing", egress: "none", appSpendCap: 0 }
      const row = (harness: Record<string, unknown>, layer: string) => Effect.succeed({
        row: { ...configured.row, layer, harness: { ...chosen, ...harness } }, models: configured.models
      })
      const steps: ReadonlyArray<readonly [Record<string, unknown>, string, string]> = [
        [everything, "owner", "harness_not_configured"],
        [{ ...everything, state: "configured", reason: undefined }, "owner", "harness_key_by_variable"],
        [{ ...everything, state: "configured", keySource: "file" }, "owner", "harness_key_missing"],
        [{ ...everything, state: "configured", keySource: "file", key: "found" }, "owner", "harness_egress_none"],
        [{ ...everything, state: "configured", keySource: "file", key: "found", egress: "all" }, "customer", "harness_profile_refused"],
        [{ ...everything, state: "configured", keySource: "file", key: "found", egress: "all" }, "owner", "spend_cap_invalid"],
        [{ ...everything, state: "configured", keySource: "file", key: "found", egress: "all" }, "synthetic", "spend_cap_invalid"]
      ]
      for (const [harness, layer, reason] of steps) expect((await (await open({ check: row(harness, layer) })).status()).reason).toBe(reason)
    })
  })

  describe("AC-12: what the page is told of a Harness run", () => {
    const harnessRuns = samples.filter((each) => each.stderr.some((line) => line.includes("route=harness")))
    const free = (reason: string) => harnessRuns.find((each) => each.exit === 7 && each.stderr.some((line) => line.includes(`reason=${reason}`)))!
    const checking = harnessRuns.filter((each) => each.exit === 0)
    const replay = async (stderr: ReadonlyArray<string>, stdout: string | undefined, exit: number) => {
      const world = await open({ check: check(), scenario: { stderr: stderr.map((line) => line.replaceAll(sampleOperation, id(1))), ...(stdout === undefined ? {} : { stdout }), exit }, relayEveryMs: 0 })
      await world.start(id(1))
      return { world, last: await ended(world) }
    }

    it("has recorded runs of the kinds the specification lists", () => {
      expect(checking.length).toBe(2)
      expect(free("harness_runtime_unavailable").exit).toBe(7)
      expect(free("harness_budget").exit).toBe(7)
    })

    it("counts notes and passes from the recorded lines: a draft and an unchanged review, then a draft, a changed review and an unchanged one", async () => {
      // Feed both sets of pass events with one command summary for two notes.
      const stderr = checking.flatMap((each) => each.stderr.filter((line) => !line.includes("[RUN_FINISHED]")))
      const { last } = await replay(stderr, JSON.stringify({ ...checking[0]!.line, notes: 2, done: 2 }), 0)
      expect(last).toMatchObject({ outcome: "done", route: "harness" })
      expect(last.harness).toEqual({
        notes: 2, published: 2, passes: 5, drafts: 2, described: 3, unchanged: 2, noOutput: 0, costUsd: 0, costFrom: "line", refused: {}
      })
      expect(blocks("GRAPH_RUN_FINISHED").at(-1)).toMatchObject({ route: "harness", harness_passes: 5, harness_cost: 0 })
    })

    it("preserves the passes but rejects two command summaries for a single run", async () => {
      const stderr = checking.flatMap((each) => each.stderr)
      const { last } = await replay(stderr, JSON.stringify(checking[0]!.line), 0)
      expect(last).toMatchObject({ outcome: "failed", reason: "totals_inconsistent", route: "harness", harness: { notes: 2, passes: 5 } })
    })

    it("takes the cost from the output line, else from the sum of the notes' costs in the log", async () => {
      let note = 0
      const lines = checking.flatMap((each) => each.stderr).map((line) =>
        line.includes("harness_cost=0.00000000") ? line.replace("harness_cost=0.00000000", `harness_cost=0.00${++note}37000`) : line)
      const costs = lines.flatMap((line) => /harness_cost=([0-9.]+)/.exec(line)?.[1] ?? [])
      const total = Math.round(costs.reduce((sum, value) => sum + Number(value), 0) * 1e8) / 1e8
      expect(total).toBeGreaterThan(0)
      const fromLine = await replay(lines, JSON.stringify({ ...checking[0]!.line, harness_cost_usd: 0.0067 }), 0)
      expect(fromLine.last.harness).toMatchObject({ costUsd: 0.0067, costFrom: "line" })
      const fromLog = await replay(lines, "", 0)
      expect(fromLog.last.harness).toMatchObject({ costUsd: total, costFrom: "log" })
      expect(fromLog.last.harness!.passes).toBe(5)
    })

    it("counts a pass that nothing came of as without output, whatever its reason, and a note whose passes kept nothing as not published", async () => {
      const ended = "2027-02-01 10:00:00,000 [IMP:8][harness][HARNESS_PASS_ENDED] run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2) + " stage=extract"
      const lines = [
        `${ended} pass=1 outcome=no_output reason=harness_upstream changed=- requests=1 delegations=0 largest_request_bytes=10 seconds=1.000 cost=0.00000000 uncertain=0`,
        `${ended} pass=2 outcome=no_output reason=harness_answer_invalid changed=- requests=1 delegations=0 largest_request_bytes=10 seconds=1.000 cost=0.00000000 uncertain=0`,
        `${ended} pass=3 outcome=described reason=- changed=- requests=1 delegations=0 largest_request_bytes=10 seconds=1.000 cost=0.00000000 uncertain=0`,
        "2027-02-01 10:00:00,000 [IMP:8][harness][HARNESS_PASSES_DECIDED] run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2) +
          " stage=extract passes=3 published=3 items=1 reason=three_passes cost=0.00000000",
        "2027-02-01 10:00:00,000 [IMP:8][harness][HARNESS_PASSES_DECIDED] run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(3) +
          " stage=extract passes=3 published=0 items=0 reason=none_kept cost=0.00000000"
      ]
      const { last } = await replay(lines, JSON.stringify({ notes: 2, done: 1 }), 0)
      expect(last.harness).toMatchObject({ notes: 2, published: 1, passes: 3, drafts: 1, described: 1, unchanged: 0, noOutput: 2 })
    })

    it("relays the four fields of a worker's exit (SPEC-096 Amendment (c), AC-16 ix): the codes whole, the status as a number, nothing dropped", async () => {
      const ended = "2027-02-01 10:00:00,000 [IMP:8][harness][HARNESS_PASS_ENDED] run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2) + " stage=extract"
      const common = "requests=1 delegations=0 largest_request_bytes=10 seconds=1.000 cost=0.00000000 uncertain=0 cut=0 parts=0 parts_dropped=0 tokens_out_max=0"
      const lines = [
        `${ended} pass=1 outcome=no_output reason=harness_worker_exit changed=- ${common} exit_status=137 exit_stage=dsh final_kind=failed stderr_cause=empty`,
        `${ended} pass=2 outcome=described reason=- changed=- ${common} exit_status=0 exit_stage=- final_kind=none stderr_cause=unread`
      ]
      const { last } = await replay(lines, JSON.stringify({ notes: 1, done: 1 }), 0)
      expect(last.harness).toMatchObject({ passes: 2, noOutput: 1, described: 1 })
      expect(blocks("RELAY_DROPPED").reduce((sum, record) => sum + (record["dropped_lines"] as number), 0)).toBe(0)
      for (const [key, value, kept] of [["exit_status", "137", 137], ["exit_status", "0", 0], ["exit_stage", "dsh", "dsh"], ["exit_stage", "-", "-"],
        ["final_kind", "failed", "failed"], ["final_kind", "max-tokens", "max-tokens"], ["final_kind", "none", "none"], ["stderr_cause", "empty", "empty"], ["stderr_cause", "unread", "unread"]] as const) {
        expect(graphFields(new Set([MODEL]))(key, value)).toBe(kept)
      }
      expect(graphFields(new Set([MODEL]))("stderr_cause", "a sentence of the note")).toBe(rejected)
    })

    it("relays, with no field dropped, the lines of a refused key, of the sweep and of the host's death (SPEC-096 amendment (m), AC-46)", () => {
      const classify = graphFields(new Set([MODEL]))
      for (const [key, value, kept] of [
        ["reason", "key_refused", "key_refused"], ["status", "401", 401], ["permanent", "true", true], ["cause", "authentication_error", "authentication_error"],
        ["error_class", "KeyRefused", "KeyRefused"], ["reason", "harness_key_refused", "harness_key_refused"], ["reason", "model_unavailable", "model_unavailable"],
        ["containers", "2", 2], ["volumes", "3", 3], ["failed", "1", 1], ["reason", "listing_failed", "listing_failed"], ["run", "01a27f98-f4df-7212-a2fe-eaf1600774f0", "01a27f98-f4df-7212-a2fe-eaf1600774f0"]
      ] as const) expect(classify(key, value), `${key}=${value}`).toBe(kept)
    })

    it("relays a slice review's start line (SPEC-096 Amendment (d), AC-17 ix): OTHERS.tsv among the files, the four plan fields as numbers", async () => {
      const head = "2027-02-01 10:00:00,000 [IMP:8][harness][HARNESS_PASS_STARTED] run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2) + " stage=extract"
      const files = "OTHERS.tsv:4120,PREVIOUS.json:9000,REGISTRY.md:1500,REMARKS.json:3,note/SOURCE.md:800"
      const draft = `${head} pass=1 mode=draft planned_bytes=0 answer_items=0 slice_items=0 slice_start=0 files=REGISTRY.md:1500,note/SOURCE.md:800`
      const slice = `${head} pass=2 mode=review planned_bytes=320100 answer_items=309 slice_items=151 slice_start=0 files=${files}`
      const { world } = await replay([draft, slice], JSON.stringify({ notes: 1, done: 1 }), 0)
      void world
      expect(blocks("RELAY_DROPPED")).toEqual([])
      const one = graphFields(new Set([MODEL]))
      for (const [key, value] of [["planned_bytes", "320100"], ["answer_items", "309"], ["slice_items", "151"], ["slice_start", "0"]] as const) {
        expect(one(key, value)).toBe(Number(value))
      }
      expect(one("files", "OTHERS.tsv:4120,PREVIOUS.json:9000")).not.toBe(rejected)
    })

    it("relays the line of a pass the host stopped (SPEC-096 Amendment (e), AC-19 vi): exit_status is a dash, the pass is counted by its outcome", async () => {
      const ended = "2027-02-01 10:00:00,000 [IMP:8][harness][HARNESS_PASS_ENDED] run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2) + " stage=extract"
      const line = `${ended} pass=1 outcome=no_output reason=harness_budget changed=- requests=3 delegations=0 largest_request_bytes=10 seconds=1.000 cost=0.00000000 uncertain=0 cut=0 parts=0 parts_dropped=0 tokens_out_max=0 exit_status=- exit_stage=- final_kind=none stderr_cause=unread`
      const { last } = await replay([line], JSON.stringify({ notes: 1, done: 0 }), 0)
      expect(last.harness).toMatchObject({ passes: 1, noOutput: 1 })
      expect(blocks("RELAY_DROPPED")).toEqual([])
      expect(graphFields(new Set([MODEL]))("exit_status", "-")).toBe("-")
    })

    it("relays whole the line of a pass that time or money bound (SPEC-096 Amendment (g)): bound, kept_parts, collect and ceiling_usd", async () => {
      const ended = "2027-02-01 10:00:00,000 [IMP:8][harness][HARNESS_PASS_ENDED] run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2) + " stage=extract"
      const common = "changed=- requests=3 delegations=0 largest_request_bytes=10 budget_waits=0 seconds=1.000 cost=0.00000000 uncertain=0 cut=0 parts=2 parts_dropped=0 tokens_out_max=0 exit_status=- exit_stage=- final_kind=none stderr_cause=unread"
      const lines = [
        `${ended} pass=1 outcome=described reason=- ${common} bound=pass_usd kept_parts=2 collect=ok ceiling_usd=0.02016000`,
        `${ended} pass=2 outcome=no_output reason=harness_timeout ${common} bound=time kept_parts=0 collect=- ceiling_usd=0.00000000`
      ]
      const { last } = await replay(lines, JSON.stringify({ notes: 1, done: 1 }), 0)
      expect(last.harness).toMatchObject({ passes: 2, described: 1, noOutput: 1 })
      expect(blocks("RELAY_DROPPED")).toEqual([])
      const one = graphFields(new Set([MODEL]))
      for (const [key, value, kept] of [["bound", "-", "-"], ["bound", "time", "time"], ["bound", "pass_usd", "pass_usd"], ["bound", "note_cap", "note_cap"],
        ["bound", "command_cap", "command_cap"], ["bound", "budget_waits", "budget_waits"], ["collect", "ok", "ok"], ["collect", "empty", "empty"],
        ["collect", "failed", "failed"], ["kept_parts", "2", 2], ["ceiling_usd", "0.02016000", 0.02016], ["ceiling_usd", "0.00000000", 0]] as const) {
        expect(one(key, value)).toBe(kept)
      }
      expect(one("collect", "a sentence of the note")).toBe(rejected)
    })

    it("relays whole a pass start that carries share_usd, and a cap reached for the share (SPEC-096 Amendment (h), AC-28)", async () => {
      const head = "2027-02-01 10:00:00,000 [IMP:8][harness]"
      const ids = " run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2) + " stage=extract"
      const lines = [
        `${head}[HARNESS_PASS_STARTED]${ids} pass=1 mode=draft note_left_usd=0.50000000 command_left_usd=1.00000000 budget_usd=0.49000000 share_usd=0.17000000 seconds_left=1770 files=REGISTRY.md:1500,note/SOURCE.md:800`,
        `${head}[HARNESS_CAP_REACHED]${ids} pass=1 reason=share`
      ]
      await replay(lines, JSON.stringify({ notes: 1, done: 0 }), 0)
      expect(blocks("RELAY_DROPPED")).toEqual([])
      const one = graphFields(new Set([MODEL]))
      expect(one("share_usd", "0.17000000")).toBe(0.17)
      expect(one("reason", "share")).toBe("share")
      expect(one("share_usd", "a sentence of the note")).toBe(rejected)
    })

    it("relays whole the lines of a pass stopped for repetition, and writes a value out of range as a dash (SPEC-096 amendments (k) and (l), AC-37 and AC-42)", async () => {
      // The lines are the ones the Python route writes: `apps/graph/tests/test_harness_repeat.py` compares this file with its own output.
      const stamp = "2027-02-01 10:00:00,000"
      const ids = "run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2)
      const lines = readFileSync(new URL("../../graph/tests/fixtures/repeat-lines.txt", import.meta.url), "utf8").trim().split("\n")
        .map((line) => line.replace("TIME", stamp).replace("@IDS@", ids))
      expect(lines).toHaveLength(5)
      const { last } = await replay(lines, JSON.stringify({ notes: 1, done: 1 }), 0)
      expect(last.harness).toMatchObject({ passes: 1, described: 1 })
      expect(blocks("RELAY_DROPPED")).toEqual([])
      const one = graphFields(new Set([MODEL]))
      for (const [key, value, kept] of [["bound", "repeat", "repeat"], ["repeats", "12", 12], ["repeats", "-", "-"], ["calls", "1", 1], ["calls", "-", "-"],
        ["repeat_max", "12", 12], ["period", "4", 4], ["period", "-", "-"], ["repeat_period", "4", 4], ["repeat_period", "-", "-"],
        ["tool", "bash", "bash"], ["tool", "-", "-"]] as const) {
        expect(one(key, value)).toBe(kept)
      }
      expect(one("tool", "Bash")).toBe(rejected)
    })

    it("counts the passes and notes of the extract stage only: a backfill's passes and decision are not the button's notes", async () => {
      const head = "2027-02-01 10:00:00,000 [IMP:8][harness]"
      const ids = " run_id=" + id(1) + " operation_id=" + id(1) + " run=" + id(2)
      const lines = [
        `${head}[HARNESS_PASS_ENDED]${ids} stage=backfill pass=1 outcome=described reason=- changed=- requests=1 delegations=0 largest_request_bytes=10 seconds=1.000 cost=0.00000000 uncertain=0`,
        `${head}[HARNESS_PASSES_DECIDED]${ids} stage=backfill passes=1 published=1 items=1 reason=last_pass_empty cost=0.00000000`,
        `${head}[HARNESS_PASS_ENDED]${ids} stage=extract pass=2 outcome=no_output reason=nothing_kept changed=yes requests=1 delegations=0 largest_request_bytes=10 seconds=1.000 cost=0.00000000 uncertain=0`,
        `${head}[HARNESS_PASSES_DECIDED]${ids} stage=extract passes=2 published=1 items=1 reason=last_pass_empty cost=0.00000000`
      ]
      const { last } = await replay(lines, JSON.stringify({ notes: 1, done: 1 }), 0)
      expect(last.harness).toMatchObject({ notes: 1, published: 1, passes: 1, noOutput: 1, described: 0 })
    })

    it("shows a free run with no Docker as not done, with the refusal of the runtime counted", async () => {
      const run = free("harness_runtime_unavailable")
      const { last } = await replay(run.stderr, JSON.stringify(run.line), 7)
      expect(last).toMatchObject({ outcome: "not_done", route: "harness", notDoneReasons: { harness_runtime_unavailable: 1 } })
      expect(last.harness).toMatchObject({ notes: 0, passes: 0, refused: { harness_runtime_unavailable: 1 }, costUsd: 0, costFrom: "line" })
    })

    it("shows a free run past its cap as not done harness_budget", async () => {
      const run = free("harness_budget")
      const { last } = await replay(run.stderr, JSON.stringify(run.line), 7)
      expect(last).toMatchObject({ outcome: "not_done", notDoneReasons: { harness_budget: 1 } })
      expect(last.harness).toMatchObject({ refused: { harness_budget: 1 }, passes: 0 })
    })

    it("answers a direct run's lines as before this amendment: no harness figures, route direct", async () => {
      const run = sample(0)
      const world = await open({ scenario: { stderr: own(run.stderr, id(1)), stdout: JSON.stringify(run.line), exit: 0 }, relayEveryMs: 0 })
      await world.start(id(1))
      const last = await ended(world)
      expect(last.route).toBe("direct")
      expect(last).not.toHaveProperty("harness")
      expect(last.counts?.["notes"]).toBeDefined()
      expect(blocks("GRAPH_RUN_FINISHED").at(-1)).not.toHaveProperty("harness_passes")
      expect(blocks("GRAPH_RUN_FINISHED").at(-1)).toMatchObject({ route: "direct" })
    })

    it("shows the running run's route", async () => {
      const gate = release("gate-route")
      const world = await open({ check: check(), scenario: { gate: gate.gate } })
      await world.start(id(1))
      expect((await world.status()).running?.route).toBe("harness")
      gate.open()
      await ended(world)
    })

    function own(lines: ReadonlyArray<string>, operationId: string) { return lines.map((line) => line.replaceAll(sampleOperation, operationId)) }
  })

  describe("AC-15: an owner-layer instance with no cap stays on the direct route; with a cap the Harness route is offered (DEC-371); a customer layer is refused", () => {
    it("(a) a check row with no harness field, or a null cap, is the direct route with today's command line, limit and grace", async () => {
      for (const setup of [{ check: Effect.succeed({ row: { ...configured.row, layer: "owner" }, models: configured.models }) },
        { check: check({ layer: "owner" }, { chosen: false, appSpendCap: undefined }) }]) {
        const world = await open(setup)
        expect(await world.status()).toEqual({ available: true, route: "direct" })
        await world.start(id(1))
        await ended(world)
        expect(world.asked[0]).toEqual({ data: graphDir, mcp: "http://127.0.0.1:8123/mcp", operationId: id(1) })
      }
    })

    it("(c) the cap on an owner-layer instance: the Harness route is offered and a press spawns the run", async () => {
      const world = await open({ check: check({}, {}, "owner") })
      expect(await world.status()).toEqual({ available: true, route: "harness", spendCap: 0.08 })
      const pressed = await world.start(id(1))
      expect(pressed._tag).not.toBe("Failure")
      expect(world.asked.length).toBe(1)
    })

    it("(d) the cap on a customer-layer instance: unavailable harness_profile_refused, 409 on a press, nothing spawned, never a direct run", async () => {
      const world = await open({ check: check({}, {}, "customer") })
      expect(await world.status()).toEqual({ available: false, reason: "harness_profile_refused", route: "harness", spendCap: 0.08 })
      expect(availability()[0]).toMatchObject({ available: false, reason: "harness_profile_refused", route: "harness", spend_cap: 0.08 })
      const pressed = await world.start(id(1))
      expect(pressed._tag === "Failure" && pressed.failure).toMatchObject({ _tag: "GraphRunRefused", reason: "harness_profile_refused" })
      expect(world.asked.length).toBe(0)
      expect(blocks("GRAPH_RUN_REFUSED")[0]).toMatchObject({ reason: "harness_profile_refused" })
      expect((await world.status()).last).toBeUndefined()
    })
  })
})

// The tag is used by the layer in main.ts; the class is referenced so that a rename shows here.
it("is a service with a layer", () => {
  expect(typeof GraphRun.layer).toBe("object")
})

describe("the apply job (SPEC-101)", () => {
  const applies = samples.filter((each) => each.line?.["command"] === "types apply")
  const backfilled = applies.find((each) => each.exit === 0 && (each.line as any)?.backfills?.done === 1)!
  const free = applies.find((each) => each.exit === 0 && (each.line as any)?.backfills?.done === 0)!
  const stale = applies.find((each) => each.exit === 6)!
  const digest = "8e4aa3b249b4daa1579baf5c09844bfcc0d55370796979744a3576a8d4240e6b"
  const job = (way: "no_backfill" | "backfill", over: Partial<ApplyJob> = {}): ApplyJob => ({
    kind: "apply", preview: digest, way, by: "owner (Inbox page)", basis: "Applied on the Inbox page without re-reading",
    ...(way === "backfill" ? { maxCalls: 7 } : {}), ...over
  })
  const replay = async (run: { stderr: ReadonlyArray<string>; line?: unknown; exit: number }, applying: ApplyJob) => {
    const world = await open({
      scenario: { stderr: run.stderr.map((line) => line.replaceAll(sampleOperation, id(1))), stdout: JSON.stringify(run.line), exit: run.exit }, relayEveryMs: 0
    })
    expect((await Effect.runPromise(world.api.start(id(1), applying).pipe(Effect.result)))._tag).toBe("Success")
    return { world, last: await ended(world) }
  }

  it("is the module's `types apply` with --by and --basis as one argument each, and the way's flags", () => {
    const run = { data: "/graph", mcp: "http://127.0.0.1:8100/mcp", operationId: "op-1", preview: digest, by: "owner (Inbox page)", basis: "Why, with spaces" }
    expect(defaultApplyCommand({ ...run, way: "no_backfill" })).toEqual([
      "uv", "run", "--locked", "--no-sync", "--no-env-file", "python", "-B", "-m", "kos_graph", "types", "apply",
      "--data", "/graph", "--mcp", "http://127.0.0.1:8100/mcp", "--test-lake", "--preview", digest,
      "--by=owner (Inbox page)", "--basis=Why, with spaces", "--no-backfill", "--operation-id", "op-1", "--log-level", "6"
    ])
    expect(defaultApplyCommand({ ...run, way: "backfill", maxCalls: 12, spendCap: "0.08" }).slice(-11)).toEqual([
      "--basis=Why, with spaces", "--max-calls", "12", "--operation-id", "op-1", "--log-level", "6", "--route", "harness", "--spend-cap", "0.08"
    ].slice(-11))
  })

  it("shows a free apply as the job apply, with what it did", async () => {
    const { world, last } = await replay(free, job("no_backfill"))
    expect(last).toMatchObject({ job: "apply", way: "no_backfill", outcome: "done", counts: { release: 1, backfillsDone: 0, costUsd: 0 } })
    expect(world.asked).toHaveLength(0)
    expect(world.applied).toHaveLength(1)
    expect(blocks("GRAPH_RUN_FINISHED")[0]).toMatchObject({ job: "apply", way: "no_backfill", release: 1 })
  })

  it("shows an apply with re-reading with the notes it re-read and its price", async () => {
    const { last } = await replay(backfilled, job("backfill", { basis: "Applied on the Inbox page with re-reading" }))
    expect(last).toMatchObject({ job: "apply", way: "backfill", outcome: "done", counts: { release: 1, backfillsDone: 1, backfillsNotDone: 0 } })
  })

  it("shows a refused apply with the module's reason", async () => {
    const { last } = await replay(stale, job("no_backfill"))
    expect(last).toMatchObject({ job: "apply", outcome: "refused", reason: "preview_stale" })
  })

  it("holds the one slot: a press while an apply runs is refused, and the other way round", async () => {
    const gate = release("apply-gate")
    const world = await open({ scenario: { gate: gate.gate }, relayEveryMs: 0 })
    expect((await Effect.runPromise(world.api.start(id(2), job("no_backfill")).pipe(Effect.result)))._tag).toBe("Success")
    const second = await Effect.runPromise(world.api.start(id(3)).pipe(Effect.result))
    expect(second._tag).toBe("Failure")
    expect((await world.status()).running).toMatchObject({ job: "apply", way: "no_backfill", operationId: id(2) })
    gate.open()
    await ended(world)
  })
})

describe("workspace graph schedule", () => {
  const local = { ...configured, row: { ...configured.row, locality: "local", egress: "local", layer: "synthetic" } } as const
  // Elapsed time can jump by several intervals before the event loop delivers the one pending timer.
  const clock = () => {
    let elapsed = 0
    let pending: { due: number; fire: () => Promise<void> } | undefined
    const timer = {
      now: () => elapsed,
      after(ms: number, fire: () => Promise<void>) {
        expect(pending).toBeUndefined()
        pending = { due: elapsed + ms, fire }
        return () => { pending = undefined }
      }
    }
    const advance = async (ms: number) => {
      elapsed += ms
      if (pending === undefined || pending.due > elapsed) return
      const tick = pending
      pending = undefined
      await tick.fire()
    }
    return { timer, advance, due: () => pending?.due }
  }
  const setting = (minutes?: string) => ({
    PATH: hostPath, ...(minutes === undefined ? {} : { MEMORY_OS_GRAPH_INTERVAL_MINUTES: minutes })
  })

  it("starts a scheduled run on a local server that takes no key, and still refuses a key given by a variable", async () => {
    // SPEC-327 D7: the check reports `key: none` and `keySource: none` for a local provider with no key named.
    for (const [over, expected] of [
      [{ key: "none", keySource: "none" }, 1], [{ key: "none", keySource: "env" }, 0], [{ key: "missing", keySource: "none" }, 0],
      [{ key: "found", keySource: "env" }, 0]
    ] as const) {
      const t = clock()
      const world = await open({ timer: t.timer, env: setting("01"), workspace: "a",
        check: Effect.sync(() => ({ ...local, row: { ...local.row, ...over } })) })
      await t.advance(60_000)
      expect(world.asked, JSON.stringify(over)).toHaveLength(expected)
    }
  })

  it("waits a full interval, coalesces delays, refreshes the check and cancels on shutdown", async () => {
    const t = clock()
    let row: import("./ModelConfigCheck.ts").ExtractGraphJob = local.row
    const world = await open({ timer: t.timer, env: setting("01"), workspace: "a", check: Effect.sync(() => ({ ...local, row })) })
    await t.advance(59_999)
    await Effect.runPromise(world.api.readStatus("http", id(8)))
    await Effect.runPromise(world.api.readStatus("mcp", id(9)))
    expect(world.asked).toHaveLength(0)
    await t.advance(1)
    expect(world.asked).toHaveLength(1)
    expect(world.asked[0]).toMatchObject({ scheduled: true })
    expect((await ended(world)).trigger).toBe("scheduled")
    await t.advance(8 * 60_000)
    expect(world.asked).toHaveLength(2)
    const prior = await ended(world)
    row = { ...local.row, locality: "cloud" }
    await t.advance(60_000)
    expect(world.asked).toHaveLength(2)
    expect((await world.status()).last).toEqual(prior)
    expect(blocks("GRAPH_RUN_REFUSED").at(-1)).toMatchObject({ reason: "scheduled_local_required", trigger: "scheduled" })
    const ticks = blocks("GRAPH_SCHEDULE_DUE")
    expect(ticks).toHaveLength(3)
    expect(ticks.every(tick => tick.workspace === "a")).toBe(true)
    expect(new Set(ticks.map(tick => tick.operation_id)).size).toBe(3)
    expect(ticks.slice(0, 2).map(tick => tick.operation_id)).toEqual(world.asked.map(request => request.operationId))
    await world.close()
    expect(t.due()).toBeUndefined()
    expect(blocks("GRAPH_SCHEDULE_STOPPED")).toHaveLength(1)
  })

  it("keeps bad settings out of logs and leaves the button alone, except on a disabled profile", async () => {
    const t = clock()
    for (const minutes of [undefined, "0", "00", "-1", "1441", " private ", "1.0", "1e2", "1\n", ""]) {
      const world = await open({ timer: t.timer, env: setting(minutes) })
      expect((await world.status()).available).toBe(true)
      expect(t.due()).toBeUndefined()
      expect(blocks("GRAPH_SCHEDULE_CONFIGURED").at(-1)?.reason).toBe(
        minutes === undefined || minutes === "0" || minutes === "00" ? "off" : "interval_invalid")
      await world.close()
    }
    expect(JSON.stringify(records)).not.toContain("private")
    const protectedWorld = await open({ timer: t.timer, env: setting("1"), pipelineDisabled: true })
    expect(t.due()).toBeUndefined()
    expect((await protectedWorld.start(id(2)))._tag).toBe("Failure")
    await protectedWorld.close()
    const active = await open({ timer: t.timer, env: setting("1440") })
    expect(t.due()).toBe(86_400_000)
    await active.close()
  })

  it("shares the manual slot in both directions and drops occupied ticks", async () => {
    const t = clock()
    const manual = release("manual"), scheduled = release("scheduled")
    const world = await open({ timer: t.timer, env: setting("1"), check: Effect.succeed(local),
      scenario: n => ({ gate: n === 1 ? manual.gate : scheduled.gate }) })
    await world.start(id(1))
    expect((await world.status()).running?.trigger).toBe("manual")
    await t.advance(60_000)
    expect(blocks("GRAPH_RUN_REFUSED").at(-1)).toMatchObject({ reason: "already_running", running: id(1), trigger: "scheduled" })
    manual.open()
    expect((await ended(world)).trigger).toBe("manual")
    expect(world.asked).toHaveLength(1)
    await t.advance(60_000)
    expect((await world.status()).running?.trigger).toBe("scheduled")
    const contention = await world.start(id(2))
    expect(contention).toMatchObject({ _tag: "Failure", failure: { running: world.asked[1]!.operationId } })
    scheduled.open()
    const result = await ended(world)
    expect(result.trigger).toBe("scheduled")
    expect(world.asked).toHaveLength(2)
  })

  it("starts a fresh interval only for the opted-in workspace after each restart", async () => {
    const a = clock(), b = clock()
    const startBoth = async (selected: string) => {
      const launch = (name: string, t: typeof a) => open({ timer: t.timer, env: setting(name === selected ? "1" : undefined),
        base: "/w/" + name, workspace: name, check: Effect.succeed(local) })
      const one = await launch("a", a), two = await launch("b", b)
      await a.advance(59_999)
      await b.advance(59_999)
      expect([...one.asked, ...two.asked]).toHaveLength(0)
      await a.advance(1)
      await b.advance(1)
      const requests = [...one.asked, ...two.asked]
      expect(requests).toHaveLength(1)
      expect(requests[0]?.mcp).toBe("http://127.0.0.1:8123/w/" + selected + "/mcp")
      await ended(selected === "a" ? one : two)
      await one.close()
      await two.close()
      expect([a.due(), b.due()]).toEqual([undefined, undefined])
    }
    await startBoth("a")
    await startBoth("b")
  })

  it("reuses the pipeline and store checks on every scheduled admission", async () => {
    const t = clock()
    let ready = false
    const pending = await open({ timer: t.timer, env: setting("1"), check: Effect.succeed(local),
      availability: Effect.sync(() => ready ? { state: "ready" } as const : { state: "starting" } as const) })
    await t.advance(60_000)
    expect(blocks("GRAPH_RUN_REFUSED").at(-1)).toMatchObject({ reason: "pipeline_not_ready" })
    ready = true
    rmSync(join(graphDir, "graph.sqlite"))
    await t.advance(60_000)
    expect(blocks("GRAPH_RUN_REFUSED").at(-1)).toMatchObject({ reason: "graph_not_set_up" })
    expect(pending.asked).toHaveLength(0)
    writeFileSync(join(graphDir, "graph.sqlite"), "")
    await t.advance(60_000)
    expect(pending.asked).toHaveLength(1)
    await ended(pending)
  })

  it("drops a tick during an Inbox apply and never relabels the apply", async () => {
    const t = clock()
    const gate = release("apply")
    const world = await open({ timer: t.timer, env: setting("1"), check: Effect.succeed(local), scenario: { gate: gate.gate } })
    await Effect.runPromise(world.api.start(id(1), { kind: "apply", way: "no_backfill", preview: "digest", basis: "test", by: "test" }))
    await t.advance(60_000)
    expect(blocks("GRAPH_RUN_REFUSED").at(-1)).toMatchObject({ reason: "already_running", running: id(1), trigger: "scheduled" })
    gate.open()
    expect((await ended(world)).trigger).toBeUndefined()
    expect(world.asked).toHaveLength(0)
  })

  it("rejects missing or cloud locality, invalid keys, forbidden egress, unconfigured jobs and Harness before spawn", async () => {
    for (const change of [
      { locality: undefined }, { locality: "undeclared" }, { locality: "cloud" }, { key: "missing" }, { key: "none" },
      { keySource: "env" }, { egress: "none" }, { state: "off" },
      { harness: { chosen: true, decoded: true, state: "configured", appSpendCap: 0.01 } }
    ] as const) {
      const t = clock()
      const world = await open({ timer: t.timer, env: setting("1"),
        check: Effect.succeed({ ...local, row: { ...local.row, ...change } }) })
      await t.advance(60_000)
      expect(world.asked).toHaveLength(0)
      expect((await world.status()).last).toBeUndefined()
      await world.close()
    }
  })

  it("adds a mandatory recipient guard only to scheduled commands", () => {
    const request = { data: "/graph", mcp: "http://127.0.0.1:8100/mcp", operationId: id(4) }
    expect(defaultGraphLaunch.command({ ...request, scheduled: true })).toEqual([...defaultGraphLaunch.command(request), "--scheduled-local"])
  })

  // SPEC-324, Amendment 1, C2: the bound judges what happened to the notes, not the process outcome alone.
  describe("the bound judges the notes of each scheduled run", () => {
    type Note = readonly ["done" | "not_done" | "unchanged", string]
    /** What the module printed for one run: a log line for each note, and the output line with the totals (the module's own shapes). */
    const ranWith = (notes: ReadonlyArray<Note>, over: { stopped?: string; notStarted?: number } = {}) => {
      const count = (result: string) => notes.filter(([each]) => each === result).length
      const stderr = notes.map(([result, reason], n) => result === "unchanged"
        ? `2027-02-01 10:00:01,000 [IMP:9][extract][NOTE_RUN_SKIPPED] run=${id(100 + n)} operation_id=${id(1)} reason=unchanged`
        : `2027-02-01 10:00:01,000 [IMP:9][extract][NOTE_RUN_FINISHED] run=${id(100 + n)} operation_id=${id(1)} result=${result} reason=${reason} enriched=0`)
      const incomplete = count("not_done") > 0 || over.stopped !== undefined
      return {
        exit: incomplete ? 7 : 0, stderr,
        stdout: JSON.stringify({
          command: "process", outcome: incomplete ? "not_done" : "done", notes: notes.length, done: count("done"), unchanged: count("unchanged"),
          skipped: 0, not_done: count("not_done"), claims_refused: 0,
          ...(over.stopped === undefined ? {} : { stopped: over.stopped, not_started: over.notStarted ?? 0 })
        })
      }
    }
    const gone: Note = ["not_done", "model_unavailable"]
    const world = async (scenarios: ReadonlyArray<Scenario>) => {
      const t = clock()
      const w = await open({ timer: t.timer, env: setting("1"), check: Effect.succeed(local), workspace: "bound", scenario: (n) => scenarios[n - 1] ?? {} })
      // One scheduled tick: the run starts and ends before the next.
      const tick = async () => {
        const before = w.asked.length
        await t.advance(60_000)
        expect(w.asked).toHaveLength(before + 1)
        await until(async () => (await w.status()).last?.operationId === w.asked[before]!.operationId, "the run's end")
      }
      return { ...w, tick, advance: t.advance }
    }
    const stopped = () => blocks("SERVICE_STOPPED_REPEATING").filter((record) => record.service === "graph")

    it("stops at the third run that started notes and left them all `model_unavailable`, also when each ended with the endpoint down", async () => {
      const down = ranWith([gone], { stopped: "model_endpoint_unavailable", notStarted: 2 })
      const w = await world([down, ranWith([gone]), down])
      await w.tick()
      expect((await w.status()).last).toMatchObject({ outcome: "not_done", stopped: "model_endpoint_unavailable" })
      await w.tick()
      expect(stopped()).toHaveLength(0)
      await w.tick()
      expect(stopped()).toHaveLength(1)
      expect(stopped()[0]).toMatchObject({ code: "model_unavailable", failed_runs: 3 })
      expect(blocks("GRAPH_RUN_FINISHED").map((record) => record.counted)).toEqual([true, true, true])
      // The schedule is held: the next tick starts nothing.
      await w.advance(60_000)
      expect(w.asked).toHaveLength(3)
      expect(blocks("GRAPH_SCHEDULE_HELD").at(-1)).toMatchObject({ reason: "repeating_failure", code: "model_unavailable" })
      await w.close()
    })

    it("does not stop for runs ended by the check before their first note, and does not reset the count", async () => {
      const before = ranWith([], { stopped: "model_endpoint_unavailable", notStarted: 4 })
      const w = await world([ranWith([gone]), ranWith([gone]), before, before, before, before, ranWith([gone])])
      await w.tick(); await w.tick()
      for (let n = 0; n < 4; n++) await w.tick()
      expect(stopped()).toHaveLength(0)
      expect(blocks("GRAPH_RUN_FINISHED").slice(2, 6).map((record) => record.counted)).toEqual([false, false, false, false])
      await w.tick()
      expect(stopped()).toHaveLength(1)
      expect(stopped()[0]).toMatchObject({ failed_runs: 3 })
      await w.close()
    })

    it("resets the count when a note is finished, and not when notes only end `unchanged`", async () => {
      const w = await world([
        ranWith([gone]), ranWith([gone]), ranWith([["done", "-"], gone]),
        ranWith([gone]), ranWith([gone]), ranWith([["unchanged", "-"]]), ranWith([gone])
      ])
      for (let n = 0; n < 5; n++) await w.tick()
      expect(stopped()).toHaveLength(0)
      await w.tick()                                  // only `unchanged` notes: the count stays at two
      expect(stopped()).toHaveLength(0)
      await w.tick()
      expect(stopped()).toHaveLength(1)
      await w.close()
    })

    it("leaves the count alone for a run whose notes ended otherwise", async () => {
      const w = await world([ranWith([gone]), ranWith([gone]), ranWith([["not_done", "schema_failed"]]), ranWith([gone])])
      for (let n = 0; n < 3; n++) await w.tick()
      expect(stopped()).toHaveLength(0)
      await w.tick()
      expect(stopped()).toHaveLength(1)
      await w.close()
    })
  })
})
