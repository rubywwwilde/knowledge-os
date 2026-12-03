import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  defaultBackoff, defaultLaunch, disabledPipelineProcess, exitReading, pipelineChild, pipelineStderr, startPipelineProcess, syncReason, type Backoff, type Launch, type ReadyPipeline
} from "./PipelineProcess.ts"

// Every start now spawns four processes (sync, check, migrate, service); a loaded machine needs more than the default 5 s for three starts.
vi.setConfig({ testTimeout: 30_000 })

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

// A stand-in for `memory-os serve`: it reports readiness as the service does, answers `/v1/status`, and then
// stays until a test ends it (`endWorker`), or exits with a status when the test signals it, as its
// arguments say. No test ends a worker by a timer, with one exception: the `die` stub (see "records the exit of a worker
// that died as its status read failed") exits 200 ms after its failing answer, and that test accepts either order.
const stub = `
import { createServer } from "node:http"
import { writeFileSync } from "node:fs"
// The second argument is a delay in ms after the failing answer for "die", the one timer-ended worker; "exit" and "term"
// end on SIGUSR2 and ignore it.
const [mode, delay, code] = process.argv.slice(2)
if (mode === "refuse") process.exit(Number(code))
// What the service was given, by name only: the tests compare it with what the host said it gave.
writeFileSync("serve-env.json", JSON.stringify(Object.keys(process.env).filter((name) => !name.startsWith("__CF")).sort()))
const server = createServer((request, response) => {
  response.setHeader("content-type", "application/json")
  if (mode === "unready" || mode === "die") response.statusCode = 500
  response.end(JSON.stringify({ contract: "memory-os-door/2", started_at: "2026-11-24T10:00:10.000000+00:00", workers: [{ state: "idle" }], models: { text: false, page: false, flag: false } }))
  if (mode === "die") setTimeout(() => process.exit(Number(code)), Number(delay))
})
server.listen(0, "127.0.0.1", () => {
  const url = "http://127.0.0.1:" + server.address().port
  process.stdout.write(JSON.stringify({ ready: true, url, pid: process.pid, contract: "memory-os-door/2" }) + "\\n")
  // Ends on SIGUSR2, which the test sends once the host has validated the worker as ready: "exit" with its status,
  // "term" by its own SIGTERM. No test ends a worker by a timer.
  if (mode === "exit") process.on("SIGUSR2", () => process.exit(Number(code)))
  if (mode === "term") process.on("SIGUSR2", () => process.kill(process.pid, "SIGTERM"))
})
`

let directory: string
let script: string
beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), "pipeline-process-"))
  script = join(directory, "serve.mjs")
  writeFileSync(script, stub)
  mkdirSync(join(directory, "data"))
  mkdirSync(join(directory, "blobs"))
})
afterEach(() => rmSync(directory, { recursive: true, force: true }))

/** What `config check --json` prints: the shape of the specification, with the fields the host does not use left out. */
const checkJson = (over: Record<string, unknown> = {}) => JSON.stringify({
  version: 1, valid: true, models_configured: false, models: [], env_names: [], errors: [], ...over
})
const printing = (text: string) => ["node", "-e", `process.stdout.write(${JSON.stringify(text)})`] as const

const launch = (over: Partial<Launch> & { serveArgs?: Array<string> } = {}): Launch => ({
  cwd: directory,
  sync: ["node", "-e", "0"],
  serve: () => ["node", script, ...(over.serveArgs ?? ["stay"])],
  // The migration of a real start is `memory-os migrate`; the stub writes a file in the instance and ends.
  migrate: (instance) => ["node", "-e", "require('node:fs').writeFileSync(process.argv[1] + '/migrated', '')", instance],
  check: printing(checkJson()),
  syncLimitMs: 10_000,
  checkLimitMs: 10_000,
  migrateLimitMs: 10_000,
  startupMs: 10_000,
  ...over
})

const wait = async (check: () => boolean, label: string, ms = 20_000) => {
  const until = Date.now() + ms
  while (Date.now() < until) {
    if (check()) return
    await new Promise((resolve) => setTimeout(resolve, 10))
  }
  throw new Error("timed out: " + label)
}

/** Records the waits and lets the supervisor go on at once, until it has recorded `stopAfter` of them. */
const sleeper = (stopAfter: number) => {
  const delays: Array<number> = []
  const sleep = (ms: number, signal: AbortSignal) => {
    delays.push(ms)
    if (delays.length < stopAfter) return Promise.resolve()
    return new Promise<void>((_, reject) => signal.addEventListener("abort", () => reject(new Error("stopped")), { once: true }))
  }
  return { delays, sleep }
}

/** Ends a worker that has just been validated as ready, the way a crash would: its launcher is killed. */
const endWorker = (ready: ReadyPipeline) => { process.kill(ready.launcherPid, "SIGKILL") }
/** Asks a worker of the `exit` stub to exit with its status, from the `ready` callback. */
const exitWorker = (ready: ReadyPipeline) => { process.kill(ready.launcherPid, "SIGUSR2") }

/** A clock a test moves by hand: how long a worker has stayed ready is whatever the test says. */
const handClock = () => {
  const clock = { time: 0, now: () => clock.time }
  return clock
}

const begin = (over: {
  launch?: Launch; backoff?: Backoff; stopAfter: number; ready?: (ready: ReadyPipeline) => void; exited?: (reason: string) => void
  now?: () => number; configured?: (modelsConfigured: boolean) => void; env?: NodeJS.ProcessEnv
}) => {
  const waits = sleeper(over.stopAfter)
  const ready: Array<ReadyPipeline> = []
  const exited: Array<string> = []
  const child = startPipelineProcess({
    dataDir: join(directory, "data"), blobDir: join(directory, "blobs"),
    ...(over.configured === undefined ? {} : { configured: over.configured }),
    ...(over.env === undefined ? {} : { env: over.env }),
    ready: (value) => { ready.push(value); over.ready?.(value) },
    exited: (reason) => { exited.push(reason); over.exited?.(reason) },
    launch: over.launch ?? launch(), backoff: over.backoff ?? defaultBackoff, sleep: waits.sleep,
    ...(over.now === undefined ? {} : { now: over.now })
  })
  return { child, ready, exited, ...waits }
}

describe("what a child kind is given", () => {
  it("keeps the search module's variables out of the pipeline's environment", () => {
    const source = {
      PATH: "/bin", MEMORY_OS_MODE: "x", SEARCH_KEY_FILE: "<key file>", SEARCH_KEY_NAME: "<NAME>", SEARCH_EMBED_JOB: "{}",
      SEARCH_RERANK_JOB: "{}", SEARCH_EMBEDDING_MODEL: "<folder>", SEARCH_DISABLED: "false", SEARCHER: "kept"
    }
    for (const step of pipelineChild.steps) {
      const { env, names } = pipelineChild.environment(step, source, { configPath: "/c", doorToken: "t", envNames: [] })
      expect(Object.keys(env).filter((name) => name.startsWith("SEARCH_"))).toEqual([])
      expect(names).toEqual(Object.keys(env).sort())
      expect(env).not.toHaveProperty("SEARCHER")
      expect(env).toMatchObject({ PATH: "/bin", PYTHONDONTWRITEBYTECODE: "1" })
    }
  })

  it("calls onSpawn once for each spawn, also when the child ends before it is ready, with the host's environment", async () => {
    const seen: Array<string | undefined> = []
    vi.stubEnv("SEARCH_KEY_FILE", "<key file>")
    const waits = sleeper(2)
    const child = startPipelineProcess({
      dataDir: join(directory, "data"), blobDir: join(directory, "blobs"),
      ready: () => {}, exited: () => {},
      launch: launch({ serve: () => ["node", "-e", "process.exit(1)"] }), backoff: defaultBackoff, sleep: waits.sleep,
      child: { ...pipelineChild, onSpawn: (source) => { seen.push(source.SEARCH_KEY_FILE) } }
    })
    await wait(() => waits.delays.length >= 2, "two failed starts")
    await child.close()
    vi.unstubAllEnvs()
    expect(blocks("SPAWN")).toHaveLength(seen.length)
    expect(seen.length).toBeGreaterThanOrEqual(2)
    expect(seen.every((value) => value === "<key file>")).toBe(true)
    expect(blocks("READY_VALIDATED")).toHaveLength(0)
  })
})

describe("the worker's lifecycle", () => {
  it("restarts the worker after every exit, with waits of 1, 2 and 4 seconds, and a new token each time", async () => {
    const clock = handClock()
    const run = begin({ stopAfter: 3, now: clock.now, ready: endWorker })
    await wait(() => run.delays.length >= 3, "three exits")
    await run.child.close()
    expect(run.delays.slice(0, 3)).toEqual([1_000, 2_000, 4_000])
    expect(run.ready).toHaveLength(3)
    // The worker's own start time, on the service's clock, for the reconciliation's report rule.
    expect(run.ready.every((ready) => ready.startedAt === "2026-11-24T10:00:10.000000+00:00")).toBe(true)
    expect(new Set(run.ready.map((ready) => ready.token)).size).toBe(3)
    expect(run.exited).toEqual(["child_exited", "child_exited", "child_exited"])
    expect(blocks("CHILD_EXIT")).toHaveLength(3)
    expect(blocks("READY_VALIDATED")).toHaveLength(3)
    expect(blocks("ENVIRONMENT_SYNCED")).toHaveLength(3)
    expect(blocks("CHILD_RESTART_SCHEDULED").map((record) => record.delay_ms)).toEqual([1_000, 2_000, 4_000])
  })

  it("returns to the first wait after the worker has stayed ready long enough", async () => {
    // The clock moves by the stable time while each worker is ready, so each run counts as stable; no real time passes.
    const clock = handClock()
    const run = begin({
      stopAfter: 3, now: clock.now,
      ready: (ready) => { clock.time += defaultBackoff.stableMs; endWorker(ready) }
    })
    await wait(() => run.delays.length >= 3, "three exits")
    await run.child.close()
    expect(run.delays.slice(0, 3)).toEqual([1_000, 1_000, 1_000])
  })

  it("doubles the wait after a run shorter than the stable time, and returns to the first after one of exactly that time", async () => {
    const clock = handClock()
    const lengths = [defaultBackoff.stableMs - 1, defaultBackoff.stableMs - 1, defaultBackoff.stableMs, 1]
    let run = 0
    const worker = begin({
      stopAfter: 4, now: clock.now,
      ready: (ready) => { clock.time += lengths[run++]!; endWorker(ready) }
    })
    await wait(() => worker.delays.length >= 4, "four exits")
    await worker.child.close()
    expect(worker.delays.slice(0, 4)).toEqual([1_000, 2_000, 1_000, 2_000])
  })

  it("names an exit with status 4 as an aborted worker", async () => {
    const run = begin({ launch: launch({ serveArgs: ["exit", "0", "4"] }), stopAfter: 1, ready: exitWorker })
    await wait(() => run.delays.length >= 1, "an exit")
    await run.child.close()
    expect(run.ready).toHaveLength(1)
    expect(run.exited).toEqual(["worker_aborted"])
  })

  it("retries a start that is refused because the instance is in use", async () => {
    const run = begin({ launch: launch({ serveArgs: ["refuse", "0", "3"] }), stopAfter: 3 })
    await wait(() => run.delays.length >= 3, "three refusals")
    await run.child.close()
    expect(run.ready).toHaveLength(0)
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["instance_in_use", "instance_in_use", "instance_in_use"])
    expect(run.exited).toEqual(["instance_in_use", "instance_in_use", "instance_in_use"])
  })

  it("retries a failing environment sync after 1, 2, 4 … seconds up to 60", async () => {
    const run = begin({ launch: launch({ sync: ["node", "-e", "process.exit(1)"] }), stopAfter: 8 })
    await wait(() => run.delays.length >= 8, "eight failures")
    await run.child.close()
    expect(run.delays.slice(0, 8)).toEqual([1_000, 2_000, 4_000, 8_000, 16_000, 32_000, 60_000, 60_000])
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(Array(8).fill("environment_sync_failed"))
    expect(run.ready).toHaveLength(0)
    expect(blocks("ENVIRONMENT_SYNCED")).toHaveLength(0)
  })

  it("logs why a sync failed, from the last line of its output, with no path and no long token", async () => {
    const message = "error: the lock file at /Users/somebody/project/uv.lock needs to be updated, token " + "a".repeat(40)
    const run = begin({
      launch: launch({ sync: ["node", "-e", `console.error("noise first"); console.error(${JSON.stringify(message)}); process.exit(2)`] }),
      stopAfter: 1
    })
    await wait(() => run.delays.length >= 1, "the failed sync")
    await run.child.close()
    const [failed] = blocks("STARTUP_FAILED")
    expect(failed).toMatchObject({ reason: "environment_sync_failed" })
    const detail = String(failed!.detail)
    expect(detail).toContain("needs to be updated")
    expect(detail).not.toMatch(/Users|somebody|aaaa/)
    expect(detail.length).toBeLessThanOrEqual(160)
    expect(blocks("ENVIRONMENT_SYNC_EXIT")[0]).toMatchObject({ exit_code: 2, detail })
  })

  it("keeps no detail when the sync said nothing, and bounds a long line", () => {
    expect(syncReason("")).toBeUndefined()
    expect(syncReason("first\n\n  last line\u0007 with a control\n")).toBe("last line? with a control")
    expect(syncReason("x ".repeat(500))!.length).toBe(160)
  })

  it("gives the sync a limit of its own: a slow sync is followed by a start that gets its whole window", async () => {
    // The sync takes longer than the service's startup window would allow it.
    const run = begin({
      launch: launch({ sync: ["node", "-e", "setTimeout(() => {}, 2500)"], startupMs: 2_000, syncLimitMs: 10_000 }), stopAfter: 99
    })
    await wait(() => run.ready.length === 1, "a start after the slow sync")
    const synced = blocks("ENVIRONMENT_SYNCED")[0]!
    expect(synced.elapsed_ms as number).toBeGreaterThanOrEqual(2_400)
    expect(blocks("STARTUP_FAILED")).toHaveLength(0)
    await run.child.close()
  })

  it("ends a sync that outlasts its limit, with its process group, and retries", async () => {
    const run = begin({ launch: launch({ sync: ["node", "-e", "setTimeout(() => {}, 30000)"], syncLimitMs: 300 }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "the failed sync", 15_000)
    await run.child.close()
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["environment_sync_failed"])
    const [terminated] = blocks("TEARDOWN")
    expect(terminated).toBeDefined()
  })

  it("ends a start that never reports readiness within its window", async () => {
    const hang = join(directory, "hang.mjs")
    writeFileSync(hang, "setTimeout(() => {}, 30000)")
    const run = begin({ launch: launch({ serve: () => ["node", hang], startupMs: 300 }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "the startup timeout", 15_000)
    await run.child.close()
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["startup_timeout"])
  })

  it("stops the running worker's process group when the host closes, and starts no other", async () => {
    const run = begin({ launch: launch(), stopAfter: 99 })
    await wait(() => run.ready.length === 1, "a ready worker")
    const group = run.ready[0]!.launcherPid
    await run.child.close()
    expect(() => process.kill(-group, 0)).toThrow()
    expect(run.exited).toEqual([])
    expect(run.ready).toHaveLength(1)
  })
})

describe("a disabled supervisor", () => {
  it("is down with the reason disabled, logs that once, spawns nothing and closes at once", async () => {
    const pipeline = disabledPipelineProcess()
    expect(pipeline.phase()).toEqual({ state: "down", reason: "disabled" })
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(pipeline.phase()).toEqual({ state: "down", reason: "disabled" })
    expect(blocks("PIPELINE_DISABLED")).toEqual([expect.objectContaining({ reason: "disabled", importance: 8 })])
    for (const block of ["START_BEGUN", "SPAWN", "ENVIRONMENT_SYNC_STARTED", "STARTUP_FAILED", "CHILD_RESTART_SCHEDULED"]) {
      expect(blocks(block), block).toEqual([])
    }
    await pipeline.close()
    expect(pipeline.phase()).toEqual({ state: "stopping" })
  })
})

describe("availability, from memory (SPEC-030, N1)", () => {
  it("follows the supervisor: starting, down with the latest reason through the waits, ready, starting after an exit, stopping", async () => {
    const counter = join(directory, "starts")
    writeFileSync(counter, "0")
    // Start 1: the sync fails. Start 2: the sync passes and the service never says it is ready. Start 3 and later: it runs for a moment.
    const syncScript = `const fs = require("node:fs"); const n = Number(fs.readFileSync(${JSON.stringify(counter)}, "utf8")) + 1; fs.writeFileSync(${JSON.stringify(counter)}, String(n)); process.exit(n === 1 ? 1 : 0)`
    const chooser = join(directory, "choose.mjs")
    writeFileSync(chooser, `
import { readFileSync } from "node:fs"
import { pathToFileURL } from "node:url"
const n = Number(readFileSync(${JSON.stringify(counter)}, "utf8"))
if (n === 2) setTimeout(() => {}, 30000)
else {
  process.argv = [process.argv[0], ${JSON.stringify(script)}, "stay"]
  await import(pathToFileURL(${JSON.stringify(script)}).href)
}`)
    const seen: Array<{ at: string; phase: unknown }> = []
    let child!: ReturnType<typeof startPipelineProcess>
    let waits = 0
    const sleep = (_ms: number, signal: AbortSignal) => {
      waits += 1
      seen.push({ at: `wait ${waits}`, phase: child.phase() })
      if (waits >= 4) return new Promise<void>((_, reject) => signal.addEventListener("abort", () => reject(new Error("stopped")), { once: true }))
      return Promise.resolve()
    }
    child = startPipelineProcess({
      dataDir: join(directory, "data"), blobDir: join(directory, "blobs"),
      ready: (ready) => { seen.push({ at: "ready", phase: child.phase() }); endWorker(ready) },
      exited: () => seen.push({ at: "exited", phase: child.phase() }),
      launch: launch({ sync: ["node", "-e", syncScript], serve: () => ["node", chooser], startupMs: 2_000 }),
      backoff: defaultBackoff, sleep
    })
    // Before the first start completes.
    expect(child.phase()).toEqual({ state: "starting" })
    await wait(() => waits >= 4, "four waits")
    expect(seen[0]).toEqual({ at: "exited", phase: { state: "down", reason: "environment_sync_failed" } })
    expect(seen[1]).toEqual({ at: "wait 1", phase: { state: "down", reason: "environment_sync_failed" } })
    // Still down through the next start; a start that fails another way gives its own reason.
    const second = seen.find((entry) => entry.at === "wait 2")!
    expect(second.phase).toEqual({ state: "down", reason: "startup_timeout" })
    // The third start reaches ready; the worker's exit is `starting`, not `down`, through the wait and the restart.
    const ready = seen.filter((entry) => entry.at === "ready")
    expect(ready.length).toBeGreaterThanOrEqual(2)
    expect(ready.every((entry) => (entry.phase as { state: string }).state === "ready")).toBe(true)
    expect(seen.find((entry) => entry.at === "wait 3")!.phase).toEqual({ state: "starting" })
    const health = child.health()
    expect(health.starts).toBeGreaterThanOrEqual(3)
    expect(health.events.map((entry) => entry.event)).toEqual(expect.arrayContaining(["start_began", "start_failed", "ready", "exited"]))
    expect(health.events.find((entry) => entry.event === "start_failed")).toMatchObject({ reason: "environment_sync_failed" })
    expect(health.events.find((entry) => entry.event === "exited")).toMatchObject({ reason: "child_exited", exitCode: null, signal: "SIGKILL", signalFrom: "process" })
    await child.close()
    expect(child.phase()).toEqual({ state: "stopping" })
    expect(child.health().events.at(-1)).toMatchObject({ event: "stopping" })
  }, 30_000)

  it("tells a killed worker from a failed start in the supervisor's history,", async () => {
    const run = begin({ launch: launch(), stopAfter: 99 })
    await wait(() => run.ready.length === 1, "a ready worker")
    process.kill(run.ready[0]!.pid, "SIGKILL")
    await wait(() => run.exited.length === 1, "the exit")
    const killed = run.child.health().events.find((entry) => entry.event === "exited")
    expect(killed).toMatchObject({ reason: "child_exited", exitCode: null, signal: "SIGKILL", signalFrom: "process" })
    expect(run.child.health().workerStartedAt).toBeNull()
    expect(run.child.health().serverStartedAt).toMatch(/^\d{4}-\d{2}-\d{2}T/)
    await run.child.close()
  })
})

describe("which signal ended a process (SPEC-031)", () => {
  it("takes Node's report first, then a wrapper's status of 128 plus a signal, and otherwise none", () => {
    expect(exitReading(null, "SIGKILL")).toEqual({ exitCode: null, signal: "SIGKILL", signalFrom: "process" })
    expect(exitReading(137, null)).toEqual({ exitCode: 137, signal: "SIGKILL", signalFrom: "exit_code" })
    expect(exitReading(143, null)).toEqual({ exitCode: 143, signal: "SIGTERM", signalFrom: "exit_code" })
    expect(exitReading(129, null)).toMatchObject({ signal: "SIGHUP", signalFrom: "exit_code" })
    // Node's own report wins over a status that also looks like a signal.
    expect(exitReading(137, "SIGTERM")).toMatchObject({ signal: "SIGTERM", signalFrom: "process" })
    for (const code of [0, 1, 2, 3, 4, 70, 128]) expect(exitReading(code, null)).toEqual({ exitCode: code, signal: null, signalFrom: null })
    expect(exitReading(null, null)).toEqual({ exitCode: null, signal: null, signalFrom: null })
    // Above the highest signal the platform defines nothing is read.
    expect(exitReading(128 + 1000, null)).toEqual({ exitCode: 1128, signal: null, signalFrom: null })
  })
})

describe("every exited and start_failed event carries the exit of the process its step started (SPEC-031 C)", () => {
  const none = { exitCode: null, signal: null, signalFrom: null }
  const events = (run: ReturnType<typeof begin>, event: string) => run.child.health().events.filter((entry) => entry.event === event)

  it("reads a worker that ends after it was ready: a status, a status of 128 plus a signal, its own signal", async () => {
    for (const [args, expected] of [
      [["exit", "0", "4"], { exitCode: 4, signal: null, signalFrom: null }],
      [["exit", "0", "137"], { exitCode: 137, signal: "SIGKILL", signalFrom: "exit_code" }],
      [["term", "0", "0"], { exitCode: null, signal: "SIGTERM", signalFrom: "process" }]
    ] as const) {
      const run = begin({ launch: launch({ serveArgs: [...args] }), stopAfter: 1, ready: exitWorker })
      await wait(() => run.delays.length >= 1, "an exit")
      await run.child.close()
      expect(events(run, "exited")).toHaveLength(1)
      expect(events(run, "exited")[0]).toMatchObject(expected)
    }
  }, 30_000)

  it("reads a start that failed because the worker exited before it was ready", async () => {
    const run = begin({ launch: launch({ serveArgs: ["refuse", "0", "3"] }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "a refusal")
    await run.child.close()
    expect(events(run, "start_failed")[0]).toMatchObject({ reason: "instance_in_use", exitCode: 3, signal: null, signalFrom: null })
  })

  // The wait for an exit is a launch option: a test that needs the exit seen gives it a long one, a test whose process
  // stays alive gives it a short one, and none of them measures time.
  const SEEN = 30_000

  it("records the exit of a worker that died as its status read failed, whichever the host saw first, and the wait is not in the backoff", async () => {
    // The status answer is an error and the process exits 200 ms after it, with 137.
    const run = begin({ launch: launch({ serveArgs: ["die", "200", "137"], exitWaitMs: SEEN }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "the failed start")
    await run.child.close()
    const failed = events(run, "start_failed")[0]!
    expect(["status_failed", "child_exited"]).toContain(failed.reason)
    expect(failed).toMatchObject({ exitCode: 137, signal: "SIGKILL", signalFrom: "exit_code" })
    expect(run.delays).toEqual([1_000])
  }, 30_000)

  it("records all three as null when the worker is still running when the wait for its exit ends", async () => {
    const run = begin({ launch: launch({ serveArgs: ["unready"], exitWaitMs: 50 }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "the failed start")
    await run.child.close()
    expect(events(run, "start_failed")[0]).toMatchObject({ reason: "status_failed", ...none })
    expect(run.delays).toEqual([1_000])
  }, 30_000)

  it("records all three as null for a start that never spawned, without waiting for an exit that cannot come", async () => {
    // With a wait of a minute, a supervisor that waited would not report before this test's own limit.
    const run = begin({ launch: launch({ serve: () => [join(directory, "no-such-program")], exitWaitMs: 60_000 }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "the failed spawn", 10_000)
    await run.child.close()
    expect(events(run, "start_failed")[0]).toMatchObject({ reason: "spawn_failed", ...none })
  }, 30_000)

  it("reads a start that timed out while the worker still ran as null, and one whose worker exited as its exit", async () => {
    const hang = join(directory, "hang.mjs")
    writeFileSync(hang, "setTimeout(() => {}, 30000)")
    const run = begin({ launch: launch({ serve: () => ["node", hang], startupMs: 300, exitWaitMs: 50 }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "the startup timeout", 15_000)
    await run.child.close()
    expect(events(run, "start_failed")[0]).toMatchObject({ reason: "startup_timeout", ...none })
    // The worker ends 450 ms after it starts, so only after the 300 ms window of a start that began before it.
    const dies = join(directory, "dies.mjs")
    writeFileSync(dies, "setTimeout(() => process.exit(7), 450)")
    const second = begin({ launch: launch({ serve: () => ["node", dies], startupMs: 300, exitWaitMs: SEEN }), stopAfter: 1 })
    await wait(() => second.delays.length >= 1, "the startup timeout of a dying worker", 15_000)
    await second.child.close()
    expect(events(second, "start_failed")[0]).toMatchObject({ reason: "startup_timeout", exitCode: 7, signal: null, signalFrom: null })
  }, 30_000)

  it("reads the sync process for environment_sync_failed: its status, its signal, nothing when the limit ended it", async () => {
    const failing = begin({ launch: launch({ sync: ["node", "-e", "process.exit(2)"] }), stopAfter: 1 })
    await wait(() => failing.delays.length >= 1, "the failed sync")
    await failing.child.close()
    expect(events(failing, "start_failed")[0]).toMatchObject({ reason: "environment_sync_failed", exitCode: 2, signal: null, signalFrom: null })
    const killed = begin({ launch: launch({ sync: ["node", "-e", "process.kill(process.pid, 'SIGKILL')"] }), stopAfter: 1 })
    await wait(() => killed.delays.length >= 1, "the killed sync")
    await killed.child.close()
    expect(events(killed, "start_failed")[0]).toMatchObject({ reason: "environment_sync_failed", exitCode: null, signal: "SIGKILL", signalFrom: "process" })
    const slow = begin({ launch: launch({ sync: ["node", "-e", "setTimeout(() => {}, 30000)"], syncLimitMs: 300, exitWaitMs: 50 }), stopAfter: 1 })
    await wait(() => slow.delays.length >= 1, "the sync limit", 15_000)
    await slow.child.close()
    expect(events(slow, "start_failed")[0]).toMatchObject({ reason: "environment_sync_failed", ...none })
    expect(slow.delays).toEqual([1_000])
  }, 30_000)
})

describe("the migration step between the sync and the service (SPEC-031)", () => {
  const events = (run: ReturnType<typeof begin>, event: string) => run.child.health().events.filter((entry) => entry.event === event)

  it("runs after the sync and before the service, on the instance, and a start that goes well records no failure", async () => {
    const run = begin({ launch: launch(), stopAfter: 99 })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    const order = records.map((record) => record.block).filter((block) => ["ENVIRONMENT_SYNCED", "MIGRATED", "SPAWN"].includes(block as string))
    expect(order.slice(0, 3)).toEqual(["ENVIRONMENT_SYNCED", "MIGRATED", "SPAWN"])
    expect(existsSync(join(directory, "data", "mdfy-pipeline", "migrated"))).toBe(true)
    expect(events(run, "start_failed")).toHaveLength(0)
  }, 30_000)

  it("does not count the migration against the service's window", async () => {
    // The migration takes 2.5 s and the service's window is 2 s, which the service alone meets by a wide margin.
    const run = begin({
      launch: launch({ migrate: () => ["node", "-e", "setTimeout(() => {}, 2500)"], startupMs: 2_000 }), stopAfter: 99
    })
    await wait(() => run.ready.length === 1, "a ready worker after a long migration", 15_000)
    expect(blocks("STARTUP_FAILED")).toHaveLength(0)
    await run.child.close()
  }, 30_000)

  it("fails the start with migration_timeout and the exit keys when the migration outlasts its limit, then starts again after the backoff", async () => {
    const run = begin({
      launch: launch({ migrate: () => ["node", "-e", "setTimeout(() => {}, 30000)"], migrateLimitMs: 300, exitWaitMs: 50 }), stopAfter: 2
    })
    await wait(() => run.delays.length >= 2, "two failed starts", 20_000)
    await run.child.close()
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["migration_timeout", "migration_timeout"])
    expect(run.delays).toEqual([1_000, 2_000])
    expect(events(run, "start_failed")[0]).toMatchObject({ reason: "migration_timeout", exitCode: null, signal: null, signalFrom: null })
    expect(run.exited).toEqual(["migration_timeout", "migration_timeout"])
    expect(run.ready).toHaveLength(0)
    expect(blocks("SPAWN")).toHaveLength(0)
  }, 30_000)

  it("reads the exit statuses 1, 2 and 5 of the migration as migration_failed, and 3 as instance_in_use, with the status", async () => {
    for (const status of [1, 2, 3, 5]) {
      const reason = status === 3 ? "instance_in_use" : "migration_failed"
      const run = begin({ launch: launch({ migrate: () => ["node", "-e", `process.exit(${status})`] }), stopAfter: 1 })
      await wait(() => run.delays.length >= 1, `the migration's exit ${status}`)
      await run.child.close()
      expect(events(run, "start_failed")[0]).toMatchObject({ reason, exitCode: status, signal: null, signalFrom: null })
      expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual([reason])
      expect(blocks("SPAWN")).toHaveLength(0)
      records = []
    }
  }, 30_000)

  it("retries a migration refused because the instance is in use after the backoff, as it does a refused start", async () => {
    const run = begin({ launch: launch({ migrate: () => ["node", "-e", "process.exit(3)"] }), stopAfter: 2 })
    await wait(() => run.delays.length >= 2, "two refusals")
    await run.child.close()
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["instance_in_use", "instance_in_use"])
    expect(run.delays).toEqual([1_000, 2_000])
    expect(run.exited).toEqual(["instance_in_use", "instance_in_use"])
  }, 30_000)

  it("relays the migration's own events into the log with their keys, and drops a line it does not know", async () => {
    const operation = "0192f5a47a2b7c3d8e9f0a1b2c3d4e5f"
    const lines = [
      `2026-11-24 00:00:00,000 [IMP:9][migrate][MIGRATION_STARTED] operation=${operation} from_version=5 items=3`,
      `2026-11-24 00:00:01,000 [IMP:9][migrate][MIGRATION_FINISHED] operation=${operation} to_version=6 items=3 elapsed_ms=12`,
      `2026-11-24 00:00:02,000 [IMP:9][migrate][MIGRATION_NOT_NEEDED] operation=${operation} version=6`,
      `2026-11-24 00:00:03,000 [IMP:10][migrate][MIGRATION_FAILED] operation=${operation} reason=migration_failed error_class=OperationalError`,
      `2026-11-24 00:00:04,000 [IMP:9][migrate][MIGRATION_ODD] operation=${operation} unlisted_key=1`
    ]
    const program = `process.stderr.write(${JSON.stringify(lines.join("\n") + "\n")})`
    const run = begin({ launch: launch({ migrate: () => ["node", "-e", program] }), stopAfter: 99 })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    expect(blocks("MIGRATION_STARTED")).toEqual([expect.objectContaining({ source: "python", operation, from_version: 5, items: 3, importance: 9 })])
    expect(blocks("MIGRATION_FINISHED")).toEqual([expect.objectContaining({ to_version: 6, items: 3, elapsed_ms: 12 })])
    expect(blocks("MIGRATION_NOT_NEEDED")).toEqual([expect.objectContaining({ version: 6 })])
    expect(blocks("MIGRATION_FAILED")).toEqual([expect.objectContaining({ reason: "migration_failed", error_class: "OperationalError", importance: 10 })])
    expect(blocks("MIGRATION_ODD")).toEqual([])
    expect(blocks("RELAY_DROPPED")).toEqual([expect.objectContaining({ dropped_lines: 1 })])
  }, 30_000)

  it("does not migrate when the sync failed", async () => {
    const run = begin({ launch: launch({ sync: ["node", "-e", "process.exit(1)"] }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "the failed sync")
    await run.child.close()
    expect(blocks("MIGRATE_STARTED")).toHaveLength(0)
    expect(existsSync(join(directory, "data", "mdfy-pipeline", "migrated"))).toBe(false)
  })
})

describe("relayed lines that are dropped", () => {
  const token = "a".repeat(64)
  const stamp = "2026-11-20 00:00:00,000"
  const operation = "b".repeat(32)
  const unlisted = `${stamp} [IMP:8][convert][NEW_EVENT] operation_id=${operation} unregistered_key=1\n`

  const relay = (everyMs = 60_000) => {
    const logged: Array<Record<string, unknown>> = []
    const clock = { now: 1_000_000 }
    const timers: Array<{ run: () => void; ms: number }> = []
    const write = pipelineStderr(token, (_fn, block, fields) => { if (block === "RELAY_DROPPED") logged.push(fields) }, new Set(), {
      operationId: "host-operation", everyMs, now: () => clock.now, later: (run, ms) => timers.push({ run, ms })
    })
    return { write, logged, clock, timers }
  }

  it("counts a line in the trace format with an unregistered key, logs the first at once, and logs no key and no value", () => {
    const { write, logged } = relay()
    write(Buffer.from(unlisted))
    expect(logged).toEqual([{ operation_id: "host-operation", dropped_lines: 1, block: "NEW_EVENT" }])
  })

  it("holds later drops to one report a minute, with the count since the last report and the block of the last line", () => {
    const { write, logged, clock, timers } = relay()
    write(Buffer.from(unlisted))
    clock.now += 10_000
    write(Buffer.from(unlisted.replace("NEW_EVENT", "SECOND_EVENT")))
    clock.now += 10_000
    write(Buffer.from(unlisted.replace("NEW_EVENT", "THIRD_EVENT")))
    expect(logged).toHaveLength(1)
    // What was held is reported when the minute is over, even if nothing more is dropped.
    expect(timers).toHaveLength(1)
    expect(timers[0]!.ms).toBe(50_000)
    clock.now += 40_000
    timers[0]!.run()
    expect(logged.map((fields) => [fields.dropped_lines, fields.block])).toEqual([[1, "NEW_EVENT"], [2, "THIRD_EVENT"]])
    clock.now += 70_000
    write(Buffer.from(unlisted))
    expect(logged.at(-1)).toMatchObject({ dropped_lines: 1 })
  })

  it("counts a line that holds the token and a line without an operation, and ignores output that is not in the format", () => {
    const { write, logged } = relay()
    write(Buffer.from(`uv: warning: something\nTraceback (most recent call last):\n  File "x", line 1\n`))
    write(Buffer.from("x".repeat(5_000) + "\n"))
    expect(logged).toHaveLength(0)
    write(Buffer.from(`${stamp} [IMP:8][convert][LEAK] operation_id=${operation} sha256=${token}\n`))
    expect(logged).toHaveLength(1)
    write(Buffer.from(`${stamp} [IMP:8][convert][NO_OPERATION] count=3\n`))
    expect(logged).toHaveLength(1)
  })

  it("does not count a line that is relayed", () => {
    const { write, logged } = relay()
    write(Buffer.from(`${stamp} [IMP:8][convert][KNOWN] operation_id=${operation} count=3\n`))
    expect(logged).toHaveLength(0)
  })
})

// A PATH that finds the stubs' interpreter and nothing else the host's environment might hold.
const nodePath = `${dirname(process.execPath)}:/usr/bin:/bin`
const operationOf = "0192f5a47a2b7c3d8e9f0a1b2c3d4e5f"
const stampOf = "2026-11-30 00:00:00,000"

describe("the step that reads the models file (SPEC-064)", () => {
  const events = (run: ReturnType<typeof begin>, event: string) => run.child.health().events.filter((entry) => entry.event === event)

  it("runs between the sync and the migration, with a 60-second limit and the pipeline's own command", async () => {
    expect(defaultLaunch.checkLimitMs).toBe(60_000)
    expect(defaultLaunch.check).toEqual(["uv", "run", "--locked", "--no-sync", "memory-os", "config", "check", "--json", "--defer-env-keys"])
    const run = begin({ launch: launch(), stopAfter: 99 })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    const order = records.map((record) => record.block).filter((block) =>
      ["ENVIRONMENT_SYNCED", "CONFIG_CHECK_STARTED", "CONFIG_CHECKED", "MIGRATED", "SPAWN"].includes(block as string))
    expect(order.slice(0, 5)).toEqual(["ENVIRONMENT_SYNCED", "CONFIG_CHECK_STARTED", "CONFIG_CHECKED", "MIGRATED", "SPAWN"])
  }, 30_000)

  it("gives the queue whether a model job is configured, taken from each start's check", async () => {
    for (const configured of [true, false]) {
      const seen: Array<boolean> = []
      const run = begin({
        launch: launch({ check: printing(checkJson({ models_configured: configured })) }), stopAfter: 99,
        configured: (value) => seen.push(value)
      })
      await wait(() => run.ready.length === 1, "a ready worker")
      await run.child.close()
      expect(seen).toEqual([configured])
      records = []
    }
  }, 30_000)

  it("reads exit 2 as invalid_model_config, starts no migration and no service, and tries again after the backoff", async () => {
    const run = begin({ launch: launch({ check: ["node", "-e", "process.exit(2)"] }), stopAfter: 2 })
    await wait(() => run.delays.length >= 2, "two refusals")
    await run.child.close()
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["invalid_model_config", "invalid_model_config"])
    expect(blocks("CONFIG_CHECK_EXIT")).toEqual([
      expect.objectContaining({ exit_code: 2, importance: 10 }), expect.objectContaining({ exit_code: 2 })
    ])
    expect(run.delays).toEqual([1_000, 2_000])
    expect(run.exited).toEqual(["invalid_model_config", "invalid_model_config"])
    expect(run.child.phase()).toEqual({ state: "stopping" })
    expect(events(run, "start_failed")[0]).toMatchObject({ reason: "invalid_model_config", exitCode: 2 })
    expect(blocks("MIGRATE_STARTED")).toHaveLength(0)
    expect(blocks("SPAWN")).toHaveLength(0)
    expect(run.ready).toHaveLength(0)
  }, 30_000)

  it("starts as soon as the file is fixed, without restarting the host", async () => {
    const marker = join(directory, "fixed")
    const program = `const fs = require("node:fs"); if (fs.existsSync(${JSON.stringify(marker)})) process.stdout.write(${JSON.stringify(checkJson())}); else process.exit(2)`
    const run = begin({ launch: launch({ check: ["node", "-e", program] }), stopAfter: 99 })
    await wait(() => run.exited.length >= 1, "a refusal")
    expect(run.child.phase()).toEqual({ state: "down", reason: "invalid_model_config" })
    writeFileSync(marker, "")
    await wait(() => run.ready.length === 1, "a ready worker after the fix")
    await run.child.close()
  }, 30_000)

  it("relays the check's own lines, with the new keys, and drops one it does not know", async () => {
    const lines = [
      `${stampOf} [IMP:10][model_config][MODEL_CONFIG_REFUSED] operation_id=${operationOf} reason=key_literal_refused config_path=providers.openai.key`,
      `${stampOf} [IMP:10][model_config][MODEL_CONFIG_REFUSED] operation_id=${operationOf} reason=legacy_variable_with_file variable=MEMORY_OS_TEXT_MODEL`,
      `${stampOf} [IMP:10][model_config][MODEL_CONFIG_REFUSED] operation_id=${operationOf} reason=config_unparsable line=3`,
      `${stampOf} [IMP:10][model_config][MODEL_CONFIG_REFUSED] operation_id=${operationOf} reason=x key=sk-invented-value`
    ]
    const program = `process.stderr.write(${JSON.stringify(lines.join("\n") + "\n")}); process.exit(2)`
    const run = begin({ launch: launch({ check: ["node", "-e", program] }), stopAfter: 1 })
    await wait(() => run.delays.length >= 1, "a refusal")
    await run.child.close()
    expect(blocks("MODEL_CONFIG_REFUSED")).toEqual([
      expect.objectContaining({ source: "python", reason: "key_literal_refused", config_path: "providers.openai.key", importance: 10 }),
      expect.objectContaining({ reason: "legacy_variable_with_file", variable: "MEMORY_OS_TEXT_MODEL" }),
      expect.objectContaining({ reason: "config_unparsable", line: 3 })
    ])
    expect(blocks("RELAY_DROPPED")).toEqual([expect.objectContaining({ dropped_lines: 1 })])
    expect(JSON.stringify(records)).not.toContain("sk-invented-value")
  }, 30_000)

  it("calls any other failure of the check, a time-out, a status that is not 0 or 2, and an unusable answer model_config_check_failed", async () => {
    const answers: Array<Partial<Launch>> = [
      { check: ["node", "-e", "process.exit(1)"] },
      { check: ["node", "-e", "process.exit(5)"] },
      { check: ["node", "-e", "setTimeout(() => {}, 30000)"], checkLimitMs: 300, exitWaitMs: 50 },
      { check: printing("not json at all") },
      { check: printing("") },
      { check: printing(checkJson({ valid: false })) },
      { check: printing(checkJson({ version: 2 })) },
      { check: printing(checkJson({ models: ["bad name with spaces"] })) },
      { check: printing(checkJson({ env_names: ["1BAD"] })) },
      { check: printing(checkJson({ models_configured: "yes" })) },
      // Oversized: the host stops reading and does not decode what it cut.
      { check: ["node", "-e", `process.stdout.write(" ".repeat(300 * 1024) + ${JSON.stringify(checkJson())})`] }
    ]
    for (const over of answers) {
      const run = begin({ launch: launch(over), stopAfter: 1 })
      await wait(() => run.delays.length >= 1, "a failed start")
      await run.child.close()
      expect(blocks("STARTUP_FAILED").map((record) => record.reason), JSON.stringify(over.check)).toEqual(["model_config_check_failed"])
      expect(run.exited).toEqual(["model_config_check_failed"])
      expect(blocks("MIGRATE_STARTED")).toHaveLength(0)
      expect(blocks("SPAWN")).toHaveLength(0)
      records = []
    }
  }, 60_000)

  it("stops a check that keeps printing at its first overflow: one line in the log, no wait for the process to be seen exiting", async () => {
    const program = `const chunk = " ".repeat(64 * 1024); setInterval(() => process.stdout.write(chunk), 1)`
    const run = begin({ launch: launch({ check: ["node", "-e", program], exitWaitMs: 60_000 }), stopAfter: 1 })
    const began = Date.now()
    await wait(() => run.delays.length >= 1, "a failed start")
    await run.child.close()
    expect(Date.now() - began).toBeLessThan(10_000)
    expect(blocks("CONFIG_CHECK_OUTPUT_TOO_LONG")).toHaveLength(1)
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["model_config_check_failed"])
  }, 30_000)

  it("shows the model names the check lists, and no others, on the service's lines", async () => {
    const program = `process.stdout.write(${JSON.stringify(checkJson({ models_configured: true, models: ["gpt-test-1"] }))})`
    const lines = [
      `${stampOf} [IMP:8][convert][KNOWN] operation_id=${operationOf} model=gpt-test-1`,
      `${stampOf} [IMP:8][convert][OTHER] operation_id=${operationOf} model=gpt-other`
    ]
    const serve = join(directory, "noisy.mjs")
    writeFileSync(serve, `${stub}\nprocess.stderr.write(${JSON.stringify(lines.join("\n") + "\n")})`)
    const run = begin({ launch: launch({ check: ["node", "-e", program], serve: () => ["node", serve, "stay"] }), stopAfter: 99 })
    await wait(() => run.ready.length === 1, "a ready worker")
    await wait(() => blocks("KNOWN").length === 1, "the relayed line")
    await run.child.close()
    expect(blocks("KNOWN")).toEqual([expect.objectContaining({ model: "gpt-test-1" })])
    expect(blocks("OTHER")).toEqual([])
  }, 30_000)

  it("refuses to spawn the service when a variable the file refers to is not set, naming the variable and never a value", async () => {
    const env = { PATH: nodePath, NAME_B: "an-invented-secret-value", NAME_A: "" }
    const run = begin({
      launch: launch({ check: printing(checkJson({ models_configured: true, env_names: ["NAME_B", "NAME_A"] })) }), stopAfter: 1, env
    })
    await wait(() => run.delays.length >= 1, "a refused start")
    await run.child.close()
    expect(blocks("MODEL_CONFIG_REFUSED")).toEqual([expect.objectContaining({ reason: "key_missing", variable: "NAME_A", importance: 10 })])
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["invalid_model_config"])
    expect(blocks("SPAWN")).toHaveLength(0)
    expect(JSON.stringify(records)).not.toContain("an-invented-secret-value")
    expect(run.exited).toEqual(["invalid_model_config"])
  }, 30_000)

  it("reads the service's exit 6 before it is ready as invalid_model_config, with the same backoff", async () => {
    const run = begin({ launch: launch({ serveArgs: ["refuse", "0", "6"] }), stopAfter: 3 })
    await wait(() => run.delays.length >= 3, "three refusals")
    await run.child.close()
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["invalid_model_config", "invalid_model_config", "invalid_model_config"])
    expect(run.delays).toEqual([1_000, 2_000, 4_000])
    expect(run.exited).toEqual(["invalid_model_config", "invalid_model_config", "invalid_model_config"])
  }, 30_000)
})

describe("the named environment of each step (SPEC-064)", () => {
  // Invented values; the tests look at names, and at the log never holding a value.
  const hostEnv: NodeJS.ProcessEnv = {
    PATH: nodePath, HOME: "/home/example", USER: "example", LANG: "C", UV_CACHE_DIR: "/cache/uv", UV_PUBLISH_TOKEN: "uv-token-value",
    UV_INDEX_PASSWORD: "uv-password-value", OPENAI_API_KEY: "sk-invented-openai", STUB_KEY_A: "sk-invented-a", STUB_KEY_B: "sk-invented-b",
    UNRELATED_SECRET: "invented-unrelated", MEMORY_OS_TEXT_MODEL: "gpt-test-1", MEMORY_OS_DOOR_TOKEN: "host-door-token-value",
    KOS_MODELS_CONFIG: "/elsewhere/models.toml", HF_HUB_CACHE: "/cache/hf", HTTPS_PROXY: "http://proxy.example:3128", SSL_CERT_FILE: "/certs/ca.pem"
  }

  const dumpStep = (name: string) => ["node", "-e", `require("node:fs").writeFileSync(${JSON.stringify(join(directory, name))}, JSON.stringify(Object.keys(process.env).filter((name) => !name.startsWith("__CF")).sort()))`] as const
  // macOS adds __CF_USER_TEXT_ENCODING to every process; it is not the host's doing.
  const dumped = (name: string) => JSON.parse(readFileSync(join(directory, name), "utf8")) as Array<string>
  const loggedNames = (step: string) => {
    const lines = blocks("STEP_ENVIRONMENT").filter((record) => record.step === step)
    expect(lines).toHaveLength(1)
    return String(lines[0]!.names).slice(1, -1).split(",")
  }

  it("gives sync and migrate the base only, the check the file's path and MEMORY_OS_*, and the service exactly its own, and logs each set by name", async () => {
    const run = begin({
      stopAfter: 99, env: hostEnv,
      launch: launch({
        sync: dumpStep("sync-env.json"), migrate: () => dumpStep("migrate-env.json"),
        check: ["node", "-e", `require("node:fs").writeFileSync(${JSON.stringify(join(directory, "check-env.json"))}, JSON.stringify(Object.keys(process.env).filter((name) => !name.startsWith("__CF")).sort())); process.stdout.write(${JSON.stringify(checkJson({ models_configured: true, models: ["gpt-test-1"], env_names: ["OPENAI_API_KEY"] }))})`]
      })
    })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    const base = ["HOME", "LANG", "PATH", "PYTHONDONTWRITEBYTECODE", "USER", "UV_CACHE_DIR"]
    const files = { sync: dumped("sync-env.json"), migrate: dumped("migrate-env.json"), check: dumped("check-env.json"), serve: JSON.parse(readFileSync(join(directory, "serve-env.json"), "utf8")) as Array<string> }
    expect(files.sync).toEqual([...base, "HTTPS_PROXY", "SSL_CERT_FILE"].sort())
    expect(files.migrate).toEqual(base)
    expect(files.check).toEqual([...base, "KOS_MODELS_CONFIG", "MEMORY_OS_TEXT_MODEL"].sort())
    expect(files.serve).toEqual([...base, "HF_HUB_CACHE", "KOS_MODELS_CONFIG", "MEMORY_OS_DOOR_TOKEN", "MEMORY_OS_TEXT_MODEL", "OPENAI_API_KEY"].sort())
    // The log says the same, in names.
    expect(loggedNames("sync")).toEqual(files.sync)
    expect(loggedNames("migrate")).toEqual(files.migrate)
    expect(loggedNames("config_check")).toEqual(files.check)
    expect(loggedNames("serve")).toEqual(files.serve)
    expect(blocks("STEP_ENVIRONMENT")).toHaveLength(4)
    // No value ever reaches the log.
    const text = JSON.stringify(records)
    for (const secret of ["sk-invented", "uv-token-value", "uv-password-value", "invented-unrelated", "host-door-token-value", "/elsewhere/models.toml"]) {
      expect(text, secret).not.toContain(secret)
    }
    // The path of the file the host passes is the instance's own, not whatever the host's environment held.
    expect(files.check).toContain("KOS_MODELS_CONFIG")
  }, 30_000)

  it("passes the models file of the data directory as KOS_MODELS_CONFIG, whatever the host's environment holds", async () => {
    const program = `process.stdout.write(${JSON.stringify(checkJson())}); require("node:fs").writeFileSync(${JSON.stringify(join(directory, "path.txt"))}, process.env.KOS_MODELS_CONFIG)`
    const run = begin({ stopAfter: 99, env: hostEnv, launch: launch({ check: ["node", "-e", program] }) })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    const path = readFileSync(join(directory, "path.txt"), "utf8")
    expect(path.endsWith("/data/models.toml")).toBe(true)
    expect(path).not.toBe("/elsewhere/models.toml")
  }, 30_000)
})

describe("the relay of the models file's lines (SPEC-064)", () => {
  const token = "a".repeat(64)
  const relay = (facts: string, models: ReadonlyArray<string> = []) => {
    const relayed: Array<Record<string, unknown>> = []
    const dropped: Array<Record<string, unknown>> = []
    pipelineStderr(token, (_fn, block, fields) => {
      if (block === "RELAY_DROPPED") dropped.push(fields)
      else relayed.push(fields)
    }, new Set(models))(Buffer.from(`${stampOf} [IMP:8][model_config][SOME_BLOCK] operation_id=${operationOf} ${facts}\n`))
    return { relayed, dropped }
  }
  const sha = "0123456789abcdef".repeat(4)

  it("accepts the start lines' keys and values", () => {
    const loaded = relay(`origin=file config_sha256=${sha} config_version=1 layer=synthetic jobs=2 cloud_jobs=1 env_overrides=0`)
    expect(loaded.dropped).toEqual([])
    expect(loaded.relayed[0]).toMatchObject({ origin: "file", config_sha256: sha, config_version: 1, layer: "synthetic", jobs: 2, cloud_jobs: 1, env_overrides: 0 })
    const none = relay(`origin=built_in config_sha256=- layer=- jobs=0 cloud_jobs=0 env_overrides=0`)
    expect(none.dropped).toEqual([])
    expect(none.relayed[0]).toMatchObject({ origin: "built_in", config_sha256: "-", layer: "-" })
    expect(relay("origin=env").dropped).toEqual([])
    const job = relay(
      `job=enrich_text provider=openai model=gpt-test-1 locality=cloud key_source=env egress=all same_as=- request_params=2 request_sha256=${sha} origin=file`, ["gpt-test-1"]
    )
    expect(job.dropped).toEqual([])
    expect(job.relayed[0]).toMatchObject({ job: "enrich_text", provider: "openai", locality: "cloud", key_source: "env", egress: "all", same_as: "-", request_params: 2, request_sha256: sha })
    const refused = relay("reason=key_literal_refused config_path=providers.openai.key")
    expect(refused.dropped).toEqual([])
    expect(refused.relayed[0]).toMatchObject({ config_path: "providers.openai.key" })
    expect(relay("reason=job_without_egress config_path=jobs.enrich_text.use[0]").dropped).toEqual([])
    expect(relay("config_path=providers.?").dropped).toEqual([])
    expect(relay("reason=legacy_variable_with_file variable=MEMORY_OS_TEXT_MODEL").relayed[0]).toMatchObject({ variable: "MEMORY_OS_TEXT_MODEL" })
    expect(relay("reason=config_unparsable line=12").relayed[0]).toMatchObject({ line: 12 })
    expect(relay("job=recognize_speech reason=media_not_configured units=1").dropped).toEqual([])
  })

  it("drops a line whole for a value outside the form of its key", () => {
    for (const facts of [
      "origin=somewhere", "origin=/tmp/models.toml", `config_sha256=not-a-digest`, "config_path=/etc/models.toml", "config_path=Providers.x",
      `config_path=${"a".repeat(101)}`, "variable=has space", "variable=1BAD", "line=abc", "jobs=many", "key_source=a.b", "layer=has space"
    ]) {
      const { relayed, dropped } = relay(facts)
      expect(relayed, facts).toEqual([])
      expect(dropped, facts).toEqual([{ dropped_lines: 1, block: "SOME_BLOCK" }])
    }
  })

  it("still drops a line with an unknown key", () => {
    const { relayed, dropped } = relay("origin=file base_url=https://example.invalid/v1")
    expect(relayed).toEqual([])
    expect(dropped).toHaveLength(1)
  })

  it("still keeps `origin` closed: a value another trace uses for it is accepted, an arbitrary code is not", () => {
    expect(relay("origin=format").dropped).toEqual([])
    expect(relay("origin=filesystem").dropped).toHaveLength(1)
  })
})

describe("the relay of the note header's events (SPEC-073)", () => {
  const relay = (facts: string) => {
    const relayed: Array<Record<string, unknown>> = []
    const dropped: Array<Record<string, unknown>> = []
    pipelineStderr("a".repeat(64), (_fn, block, fields) => {
      if (block === "RELAY_DROPPED") dropped.push(fields)
      else relayed.push(fields)
    }, new Set())(Buffer.from(`${stampOf} [IMP:9][notes][NOTE_HEADER_WRITTEN] operation_id=${operationOf} ${facts}\n`))
    return { relayed, dropped }
  }

  it("relays NOTE_HEADER_WRITTEN with every key of the specification, and summary_line", () => {
    const written = relay("family=compact version=6 summary_points=3 topics=4 facts=7 facts_identity=2 outcomes=1 dates=2 anchors=5 header_bytes=2048 header_lines=40 quoted=2")
    expect(written.dropped).toEqual([])
    expect(written.relayed[0]).toMatchObject({
      family: "compact", version: 6, summary_points: 3, topics: 4, facts: 7, facts_identity: 2, outcomes: 1, dates: 2,
      anchors: 5, header_bytes: 2048, header_lines: 40, quoted: 2
    })
    expect(relay("summary_line=18").relayed[0]).toMatchObject({ summary_line: 18 })
    // Parts (SPEC-076): the count of parts and the part evidence spans dropped as outside their part.
    const parted = relay("family=compact version=6 topics=600 parts=65 part_spans_dropped=1")
    expect(parted.dropped).toEqual([])
    expect(parted.relayed[0]).toMatchObject({ topics: 600, parts: 65, part_spans_dropped: 1 })
    expect(relay("family=not.a.family!").dropped).toHaveLength(1)
  })
})
