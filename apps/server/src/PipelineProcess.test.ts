import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { fileURLToPath } from "node:url"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  defaultBackoff, defaultLaunch, disabledPipelineProcess, failureCounter, exitReading, maxRelayedLine, pipelineChild, pipelineStderr, startPipelineProcess, syncReason, type Backoff, type Launch, type ReadyPipeline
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
  now?: () => number; stopBound?: { failedStarts: number; windowMs: number }; configured?: (modelsConfigured: boolean, graph?: any) => void; env?: NodeJS.ProcessEnv
  checkFailed?: (reason: "invalid_model_config" | "model_config_check_failed", at: Date, refusals?: ReadonlyArray<{ reason: string; provider: string | null }>) => void
}) => {
  const waits = sleeper(over.stopAfter)
  const ready: Array<ReadyPipeline> = []
  const exited: Array<string> = []
  const child = startPipelineProcess({
    dataDir: join(directory, "data"), blobDir: join(directory, "blobs"),
    ...(over.configured === undefined ? {} : { configured: over.configured }),
    ...(over.env === undefined ? {} : { env: over.env }),
    ...(over.checkFailed === undefined ? {} : { checkFailed: over.checkFailed }),
    ready: (value) => { ready.push(value); over.ready?.(value) },
    exited: (reason) => { exited.push(reason); over.exited?.(reason) },
    launch: over.launch ?? launch(), backoff: over.backoff ?? defaultBackoff, sleep: waits.sleep,
    ...(over.now === undefined ? {} : { now: over.now }),
    ...(over.stopBound === undefined ? {} : { stopBound: over.stopBound })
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

describe("a supervisor that stops for a repeating failure (SPEC-324, B3)", () => {
  it("counts only consecutive failed starts with one reason inside the window", () => {
    const counter = failureCounter({ failedStarts: 3, windowMs: 1_000 })
    expect(counter.failed("a", 0)).toBe(false)
    expect(counter.failed("a", 100)).toBe(false)
    expect(counter.failed("b", 200)).toBe(false)
    expect(counter.failed("b", 300)).toBe(false)
    expect(counter.failed("b", 2_000)).toBe(false)
    expect(counter.failed("b", 2_100)).toBe(false)
    expect(counter.failed("b", 2_200)).toBe(true)
  })

  it("stops at the bound with no later start until resumed, then makes exactly one new start", async () => {
    const waits = sleeper(100)
    const recorded: Array<string> = []
    const child = startPipelineProcess({
      dataDir: join(directory, "data"), blobDir: join(directory, "blobs"),
      ready: () => {}, exited: () => {},
      launch: launch({ serve: () => ["node", "-e", "process.exit(1)"] }), backoff: defaultBackoff, sleep: waits.sleep,
      stopBound: { failedStarts: 2, windowMs: 60_000 },
      stoppedRepeating: (stopped) => { recorded.push(stopped.code) }
    })
    await wait(() => child.stopped?.() !== null && child.stopped?.() !== undefined, "the stop")
    expect(child.phase()).toEqual({ state: "down", reason: "repeating_failure" })
    const begun = blocks("START_BEGUN").length
    expect(begun).toBe(2)
    expect(recorded).toHaveLength(1)
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(blocks("START_BEGUN")).toHaveLength(begun)
    expect(child.resume?.()).toBe(true)
    await wait(() => blocks("START_BEGUN").length === begun + 1 && child.stopped?.() !== null, "the one start and the second stop")
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(blocks("START_BEGUN")).toHaveLength(begun + 1)
    expect(blocks("SERVICE_STOPPED_REPEATING")).toHaveLength(2)
    await child.close()
    expect(child.resume?.()).toBe(false)
  })
})

describe("the protected profile stops and resumes like any install (SPEC-324, Amendment 1, C4)", () => {
  // A start that fails the way an ordinary one can, before any worker runs: the blob store sits where the instance would be.
  const failing = (over: { verify?: () => void; stopBound?: { failedStarts: number; windowMs: number } } = {}) => {
    const recorded: Array<string> = []
    const child = startPipelineProcess({
      dataDir: join(directory, "data"), blobDir: join(directory, "data"),
      ready: () => {}, exited: () => {},
      conversion: { config: join(directory, "missing.toml"), hash: "0".repeat(64), verify: over.verify ?? (() => {}) },
      launch: launch({}), backoff: defaultBackoff, sleep: sleeper(100).sleep,
      stopBound: over.stopBound ?? { failedStarts: 2, windowMs: 60_000 },
      stoppedRepeating: (stopped) => { recorded.push(stopped.code) }
    })
    return { child, recorded }
  }

  it("stops at the bound as `repeating_failure`, with no private limit of three, and makes one start for each resume", async () => {
    const { child, recorded } = failing({ stopBound: { failedStarts: 5, windowMs: 60_000 } })
    await wait(() => child.stopped?.() !== null && child.stopped?.() !== undefined, "the stop")
    expect(blocks("START_BEGUN")).toHaveLength(5)
    expect(child.phase()).toEqual({ state: "down", reason: "repeating_failure" })
    expect(child.stopped?.()).toMatchObject({ code: "overlapping_storage", failedStarts: 5 })
    expect(blocks("SERVICE_STOPPED_REPEATING")).toHaveLength(1)
    expect(blocks("CONVERSION_STOPPED")).toHaveLength(0)
    expect(recorded).toEqual(["overlapping_storage"])
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(blocks("START_BEGUN")).toHaveLength(5)
    expect(child.resume?.()).toBe(true)
    await wait(() => blocks("SERVICE_STOPPED_REPEATING").length === 2, "the second stop")
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(blocks("START_BEGUN")).toHaveLength(6)
    expect(blocks("SERVICE_RESUMED")).toHaveLength(1)
    await child.close()
  }, 60_000)

  it("stops a refusal of the binding or policy at once, shows it as stopped with that code, and lets a resume verify again", async () => {
    let refuse = true
    const { child, recorded } = failing({ verify: () => { if (refuse) throw new Error("binding") }, stopBound: { failedStarts: 5, windowMs: 60_000 } })
    await wait(() => child.stopped?.() !== null && child.stopped?.() !== undefined, "the refusal stop")
    expect(blocks("START_BEGUN")).toHaveLength(1)
    expect(child.stopped?.()).toMatchObject({ code: "worker_binding", failedStarts: 1 })
    expect(child.phase()).toEqual({ state: "down", reason: "conversion_restart_required_worker_binding" })
    expect(blocks("CONVERSION_STOPPED")).toHaveLength(1)
    expect(blocks("SERVICE_STOPPED_REPEATING")).toHaveLength(0)
    expect(recorded).toEqual(["worker_binding"])
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(blocks("START_BEGUN")).toHaveLength(1)
    // The resume starts once and verifies again: a refusal that is still there stops it at once, with no second start.
    expect(child.resume?.()).toBe(true)
    await wait(() => blocks("CONVERSION_STOPPED").length === 2, "the second refusal")
    expect(blocks("START_BEGUN")).toHaveLength(2)
    expect(child.stopped?.()).toMatchObject({ code: "worker_binding" })
    // Put right, the next resume passes the check; a failed start after a resume stops the service again at once.
    refuse = false
    expect(child.resume?.()).toBe(true)
    await wait(() => blocks("SERVICE_STOPPED_REPEATING").length === 1, "the stop after the passed check")
    expect(blocks("START_BEGUN")).toHaveLength(3)
    expect(child.stopped?.()).toMatchObject({ code: "overlapping_storage" })
    expect(child.phase()).toEqual({ state: "down", reason: "repeating_failure" })
    await child.close()
  }, 60_000)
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
    const run = begin({ launch: launch({ sync: ["node", "-e", "process.exit(1)"] }), stopAfter: 8, stopBound: { failedStarts: 100, windowMs: 1e9 } })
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

  // An update is judged by the shape of every store, and with the pipeline switched off no service brings this one to it.
  const module = fileURLToPath(new URL("../../mdfy-pipeline/", import.meta.url))
  const earlier = () => {
    const file = join(directory, "data", "mdfy-pipeline", "door.sqlite3")
    mkdirSync(dirname(file))
    const db = new DatabaseSync(file, { enableForeignKeyConstraints: false })   // the dump names a table before it makes it
    db.exec(readFileSync(join(module, "tests/fixtures/door-schema-10.sql"), "utf8"))
    db.close()
    return file
  }
  const version = (file: string) => {
    const db = new DatabaseSync(file, { readOnly: true })
    const row = db.prepare("PRAGMA user_version").get()
    db.close()
    return row?.user_version
  }
  const off = (over: Partial<Launch> = {}) =>
    disabledPipelineProcess("one", { dataDir: join(directory, "data"), launch: { ...launch(over) } })

  it.skipIf(!existsSync(join(module, ".venv/bin/python")))("brings the store of an earlier release to this one's schema, once, and starts no service", async () => {
    const file = earlier()
    expect(version(file)).toBe(10)
    const pipeline = disabledPipelineProcess("one", { dataDir: join(directory, "data") })
    await wait(() => blocks("MIGRATED").length === 1, "the migration")
    expect(version(file)).toBe(11)
    expect(blocks("MIGRATE_STARTED")).toEqual([expect.objectContaining({ workspace: "one" })])
    expect(pipeline.phase()).toEqual({ state: "down", reason: "disabled" })
    for (const block of ["ENVIRONMENT_SYNC_STARTED", "CONFIG_CHECK_STARTED", "SPAWN", "CHILD_RESTART_SCHEDULED"]) expect(blocks(block), block).toEqual([])
    await pipeline.close()
  })

  it("makes no store where there is none", async () => {
    const pipeline = off()
    await pipeline.close()
    expect(blocks("MIGRATE_STARTED")).toEqual([])
    expect(existsSync(join(directory, "data", "mdfy-pipeline"))).toBe(false)
  })

  it("logs a migration that failed, does not try again and goes on", async () => {
    earlier()
    const pipeline = off({ migrate: () => ["node", "-e", "process.exit(5)"] })
    await wait(() => blocks("MIGRATE_EXIT").length === 1, "the failure")
    expect(blocks("MIGRATE_EXIT")).toEqual([expect.objectContaining({ exit_code: 5, reason: "migration_failed", importance: 10 })])
    const missing = off({ migrate: () => [join(directory, "no-such-python")] })
    await wait(() => blocks("MIGRATE_EXIT").length === 2, "the missing interpreter")
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(blocks("MIGRATE_STARTED")).toHaveLength(2)
    expect([pipeline.phase(), missing.phase()]).toEqual([{ state: "down", reason: "disabled" }, { state: "down", reason: "disabled" }])
    await Promise.all([pipeline.close(), missing.close()])
  })

  it("ends a migration that still runs when the host closes, or that reaches its limit", async () => {
    earlier()
    const hang: Partial<Launch> = { migrate: () => ["node", "-e", "process.stderr.write(String(process.pid)); setTimeout(() => {}, 30000)"] }
    const pipeline = off(hang)
    await wait(() => blocks("MIGRATE_STARTED").length === 1, "the start")
    await pipeline.close()
    const pid = blocks("MIGRATE_STARTED")[0]!.launcher_pid as number
    expect(() => process.kill(pid, 0)).toThrow()
    const slow = off({ ...hang, migrateLimitMs: 100 })
    await wait(() => blocks("MIGRATE_EXIT").some((record) => record.reason === "migration_timeout"), "the limit")
    await slow.close()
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

// T-121: a line of a child's stderr longer than the limit was emptied from the buffer and vanished whole, uncounted.
describe("relayed lines that are too long", () => {
  const token = "a".repeat(64)
  const stamp = "2026-11-20 00:00:00,000"
  const operation = "b".repeat(32)
  // Invented words a field might carry; none may reach the log.
  const words = "Dauren-Alzhanov-wrote-this-"
  const long = (head: string, total: number) => {
    const line = `${stamp} [IMP:8][convert][ENRICH_DONE] ${head} note_words=`
    return line + words.repeat(Math.ceil((total - line.length) / words.length)).slice(0, total - line.length)
  }

  const relay = (everyMs = 60_000) => {
    const records: Array<{ fn: string; block: string; fields: Record<string, unknown> }> = []
    const clock = { now: 1_000_000 }
    const timers: Array<{ run: () => void; ms: number }> = []
    const write = pipelineStderr(token, (fn, block, fields) => { records.push({ fn, block, fields }) }, new Set(), {
      operationId: "host-operation", everyMs, now: () => clock.now, later: (run, ms) => timers.push({ run, ms })
    })
    const blocks = (block: string) => records.filter((record) => record.block === block).map((record) => record.fields)
    return { write, records, blocks, clock, timers }
  }

  it("relays scan counts and drops an attempted transcription in a count", () => {
    const { write, records, blocks } = relay()
    const line = `${stamp} [IMP:8][convert][SCAN_RECONCILED] operation=${operation} picture=2 reader=ocr local_lines=2 scan_lines=2 paired=1 retained=3 uncertain=2 alignment_limited=0\n`
    write(Buffer.from(line + line.replace("paired=1", "paired=private")))
    expect(blocks("SCAN_RECONCILED")).toEqual([expect.objectContaining({ operation, picture: 2, paired: 1, retained: 3 })])
    expect(JSON.stringify(records)).not.toContain("private")
  })

  it("relays both counts of a joined scan and refuses text in either", () => {
    const { write, records, blocks } = relay()
    const line = `${stamp} [IMP:8][convert][SCAN_RECONCILED] operation=${operation} page=1 reader=ocr local_lines=6 scan_lines=1 paired=1 paired_local=6 paired_scan=1 retained=1 uncertain=0 alignment_limited=0\n`
    write(Buffer.from(line + line.replace("paired_local=6", "paired_local=private") + line.replace("paired_scan=1", "paired_scan=private")))
    expect(blocks("SCAN_RECONCILED")).toEqual([expect.objectContaining({ operation, page: 1, paired: 1, paired_local: 6, paired_scan: 1, retained: 1 })])
    expect(JSON.stringify(records)).not.toContain("private")
  })

  it("reports a line over the limit with its length, function, block and operation, and no field's text", () => {
    const { write, records, blocks } = relay()
    const line = long(`operation=${operation} files=3`, 5_000)
    expect(line.length).toBe(5_000)
    write(Buffer.from(line + "\n"))
    expect(blocks("RELAY_LINE_TOO_LONG")).toEqual([{
      operation_id: "host-operation", long_lines: 1, length: 5_000, limit: maxRelayedLine,
      long_function: "convert", long_block: "ENRICH_DONE", long_operation: operation
    }])
    expect(JSON.stringify(records)).not.toContain("Dauren")
    // The next line is read as usual.
    write(Buffer.from(`${stamp} [IMP:8][convert][ENRICH_DONE] operation=${operation} files=3\n`))
    expect(blocks("ENRICH_DONE")).toEqual([expect.objectContaining({ operation })])
  })

  it("counts one line that arrives in many chunks once, with its whole length", () => {
    const { write, blocks } = relay()
    const line = long(`operation_id=${operation}`, 12_345)
    for (let at = 0; at < line.length; at += 1_000) write(Buffer.from(line.slice(at, at + 1_000)))
    expect(blocks("RELAY_LINE_TOO_LONG")).toEqual([])
    write(Buffer.from("\n"))
    expect(blocks("RELAY_LINE_TOO_LONG")).toEqual([expect.objectContaining({ long_lines: 1, length: 12_345, long_operation: operation })])
  })

  it("decodes a line of exactly the limit, and reports one of a character more", () => {
    const { write, blocks } = relay(0)
    const head = `${stamp} [IMP:8][convert][ENRICH_DONE] operation=${operation} files=`
    write(Buffer.from(head + "1".repeat(maxRelayedLine - head.length) + "\n"))
    expect(blocks("RELAY_LINE_TOO_LONG")).toEqual([])
    expect(blocks("RELAY_DROPPED")).toHaveLength(1)
    write(Buffer.from(head + "1".repeat(maxRelayedLine + 1 - head.length) + "\n"))
    expect(blocks("RELAY_LINE_TOO_LONG")).toEqual([expect.objectContaining({ length: maxRelayedLine + 1, long_operation: operation })])
    expect(blocks("RELAY_DROPPED")).toHaveLength(1)
  })

  it("reads no operation that the limit cuts, that the token marks, or of another form", () => {
    const { write, blocks } = relay(0)
    const head = `${stamp} [IMP:8][convert][ENRICH_DONE] `
    // The limit falls inside a longer value and leaves exactly 32 hex characters, the form of an operation.
    const cut = "c".repeat(40)
    write(Buffer.from(head + "x".repeat(maxRelayedLine - head.length - " operation=".length - 32) + ` operation=${cut}\n`))
    write(Buffer.from(long(`operation=${operation} secret=${token}`, 5_000) + "\n"))
    write(Buffer.from(long("operation=not-an-operation", 5_000) + "\n"))
    const reports = blocks("RELAY_LINE_TOO_LONG")
    expect(reports).toHaveLength(3)
    for (const report of reports) {
      expect(report).toMatchObject({ long_block: "ENRICH_DONE" })
      expect(report).not.toHaveProperty("long_operation")
    }
  })

  it("ignores a long line that is not in the trace format, as a short one is", () => {
    const { write, records } = relay()
    write(Buffer.from("warning: " + words.repeat(400) + "\n"))
    expect(records).toEqual([])
  })

  it("holds later long lines to one report a minute, with the count, the longest length and the last line's block", () => {
    const { write, blocks, clock, timers } = relay()
    write(Buffer.from(long(`operation=${operation}`, 5_000) + "\n"))
    clock.now += 10_000
    write(Buffer.from(long(`operation=${operation}`, 9_000) + "\n"))
    write(Buffer.from(long(`operation=${operation}`, 6_000).replace("ENRICH_DONE", "ENRICH_SECOND") + "\n"))
    expect(blocks("RELAY_LINE_TOO_LONG")).toHaveLength(1)
    expect(timers).toHaveLength(1)
    timers[0]!.run()
    expect(blocks("RELAY_LINE_TOO_LONG")[1]).toMatchObject({ long_lines: 2, length: 9_000, long_block: "ENRICH_SECOND" })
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
    expect(logged).toEqual([{ operation_id: "host-operation", dropped_lines: 1, dropped_block: "NEW_EVENT" }])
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
    expect(logged.map((fields) => [fields.dropped_lines, fields.dropped_block])).toEqual([[1, "NEW_EVENT"], [2, "THIRD_EVENT"]])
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
    expect(defaultLaunch.check).toEqual(["uv", "run", "--locked", "--no-sync", "--no-env-file", "memory-os", "config", "check", "--json", "--defer-env-keys"])
    const run = begin({ launch: launch(), stopAfter: 99 })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    const order = records.map((record) => record.block).filter((block) =>
      ["ENVIRONMENT_SYNCED", "CONFIG_CHECK_STARTED", "CONFIG_CHECKED", "MIGRATED", "SPAWN"].includes(block as string))
    expect(order.slice(0, 5)).toEqual(["ENVIRONMENT_SYNCED", "CONFIG_CHECK_STARTED", "CONFIG_CHECKED", "MIGRATED", "SPAWN"])
  }, 30_000)

  it("runs the service and the migration with --no-env-file, so uv reads no env file into them", () => {
    expect(defaultLaunch.serve("/i")).toEqual(["uv", "run", "--locked", "--no-sync", "--no-env-file", "memory-os", "serve", "--instance", "/i"])
    expect(defaultLaunch.migrate("/i")).toEqual(["uv", "run", "--locked", "--no-sync", "--no-env-file", "memory-os", "migrate", "--instance", "/i"])
  })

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

  it("gives the callback the extract_graph row and the model names of the same check (SPEC-069 amendment 32)", async () => {
    const seen: Array<{ row: unknown; models: ReadonlyArray<string> }> = []
    const jobs = [{ job: "extract_graph", state: "configured", key_source: "file", key: "found", egress: "all" }]
    const run = begin({
      launch: launch({ check: printing(checkJson({ models_configured: true, models: ["gpt-test-1"], jobs })) }), stopAfter: 99,
      configured: (_value, graph) => seen.push({ row: graph?.row, models: [...(graph?.models ?? [])] })
    })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    expect(seen).toEqual([{ row: { state: "configured", reason: undefined, keySource: "file", key: "found", egress: "all" }, models: ["gpt-test-1"] }])
  }, 30_000)

  it("gives the callback the whole decoded check and the time it was read (SPEC-092)", async () => {
    const seen: Array<{ layer: unknown; jobs: unknown; at: unknown }> = []
    const jobs = [{ job: "enrich_text", state: "configured", provider: "cloudy", model: "gpt-test-1", egress: "all", material: ["text"], rules: [0] }]
    const run = begin({
      launch: launch({ check: printing(checkJson({ models_configured: true, models: ["gpt-test-1"], jobs, layer: "owner" })) }), stopAfter: 99,
      configured: (_value, graph) => seen.push({ layer: graph?.page.layer, jobs: graph?.page.jobs.map((job: any) => job.job), at: graph?.at })
    })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    expect(seen).toEqual([{ layer: "owner", jobs: ["enrich_text"], at: expect.any(Date) }])
  }, 30_000)

  it("tells the page a check failed: a refusal, and a check that is not the one JSON object (SPEC-092)", async () => {
    const failed: Array<string> = []
    const refusal = begin({ launch: launch({ check: ["node", "-e", "process.exit(2)"] }), stopAfter: 1, checkFailed: (reason) => failed.push(reason) })
    await wait(() => refusal.delays.length >= 1, "a refusal")
    await refusal.child.close()
    records = []
    const garbled = begin({ launch: launch({ check: printing("not json") }), stopAfter: 1, checkFailed: (reason) => failed.push(reason) })
    await wait(() => garbled.delays.length >= 1, "a garbled check")
    await garbled.child.close()
    expect(failed).toEqual(["invalid_model_config", "model_config_check_failed"])
  }, 30_000)

  it("tells the page why the file was refused: each code with its provider, and nothing that is not a code or a name (SPEC-327 B1)", async () => {
    const errors = [
      { reason: "cloud_forbidden", path: "providers.cloudy", variable: null, line: null, provider: "cloudy" },
      { reason: "config_unparsable", path: null, variable: null, line: 3 },
      { reason: "An invented sentence", provider: "/an/invented/path" }, "x"
    ]
    const program = `process.stdout.write(${JSON.stringify(JSON.stringify({ version: 1, valid: false, errors }))}); process.exitCode = 2`
    const seen: Array<unknown> = []
    const run = begin({ launch: launch({ check: ["node", "-e", program] }), stopAfter: 1, checkFailed: (reason, _at, refusals) => seen.push([reason, refusals]) })
    await wait(() => run.delays.length >= 1, "a refusal")
    await run.child.close()
    expect(seen).toEqual([["invalid_model_config", [{ reason: "cloud_forbidden", provider: "cloudy" }, { reason: "config_unparsable", provider: null }]]])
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

  it("starts the service when a variable the models file refers to is not set: only the jobs that need that key wait", async () => {
    const env = { PATH: nodePath, NAME_B: "an-invented-secret-value", NAME_A: "" }
    const run = begin({
      launch: launch({ check: printing(checkJson({ origin: "file", models_configured: true, env_names: ["NAME_B", "NAME_A"] })) }), stopAfter: 1, env
    })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    expect(blocks("MODEL_CONFIG_REFUSED")).toEqual([])
    expect(JSON.stringify(records)).not.toContain("an-invented-secret-value")
  }, 30_000)

  it("without a models file refuses to spawn the service when the variable of the page model's key is not set, naming it and never a value", async () => {
    const env = { PATH: nodePath, NAME_B: "an-invented-secret-value", NAME_A: "" }
    const refused: Array<string> = []
    const run = begin({
      launch: launch({ check: printing(checkJson({ origin: "env", models_configured: true, env_names: ["NAME_B", "NAME_A"] })) }), stopAfter: 1, env,
      checkFailed: (reason) => refused.push(reason)
    })
    await wait(() => run.delays.length >= 1, "a refused start")
    await run.child.close()
    expect(blocks("MODEL_CONFIG_REFUSED")).toEqual([expect.objectContaining({ reason: "key_missing", variable: "NAME_A", importance: 10 })])
    expect(blocks("STARTUP_FAILED").map((record) => record.reason)).toEqual(["invalid_model_config"])
    expect(blocks("SPAWN")).toHaveLength(0)
    expect(JSON.stringify(records)).not.toContain("an-invented-secret-value")
    expect(refused).toEqual(["invalid_model_config"])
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

  it("gives sync the base and its install settings, migrate the base only, the check the file's path and MEMORY_OS_*, and the service exactly its own, and logs each set by name", async () => {
    const run = begin({
      stopAfter: 99, env: hostEnv,
      launch: launch({
        sync: dumpStep("sync-env.json"), migrate: () => dumpStep("migrate-env.json"),
        check: ["node", "-e", `require("node:fs").writeFileSync(${JSON.stringify(join(directory, "check-env.json"))}, JSON.stringify(Object.keys(process.env).filter((name) => !name.startsWith("__CF")).sort())); process.stdout.write(${JSON.stringify(checkJson({ models_configured: true, models: ["gpt-test-1"], env_names: ["OPENAI_API_KEY"] }))})`]
      })
    })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    // uv's settings go to the sync alone (DEC-082).
    const base = ["HOME", "LANG", "PATH", "PYTHONDONTWRITEBYTECODE", "USER"]
    const files = { sync: dumped("sync-env.json"), migrate: dumped("migrate-env.json"), check: dumped("check-env.json"), serve: JSON.parse(readFileSync(join(directory, "serve-env.json"), "utf8")) as Array<string> }
    expect(files.sync).toEqual([...base, "HTTPS_PROXY", "SSL_CERT_FILE", "UV_CACHE_DIR"].sort())
    expect(files.migrate).toEqual(base)
    expect(files.check).toEqual([...base, "KOS_MODELS_CONFIG", "MEMORY_OS_TEXT_MODEL"].sort())
    expect(files.serve).toEqual([...base, "HF_HUB_CACHE", "KOS_MODELS_CONFIG", "MEMORY_OS_DOOR_TOKEN", "MEMORY_OS_EXIT_WITH_HOST", "MEMORY_OS_TEXT_MODEL", "OPENAI_API_KEY"].sort())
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

  it("spawns the service with a stdin pipe and the exit-with-host variable, and the short steps without", async () => {
    const probe = `require("node:fs").writeFileSync(process.argv[1], JSON.stringify({ stdin: require("node:fs").fstatSync(0).isFIFO() || require("node:fs").fstatSync(0).isSocket(), variable: process.env.MEMORY_OS_EXIT_WITH_HOST ?? null }))`
    const serveProbe = join(directory, "serve-probe.mjs")
    writeFileSync(serveProbe, `${stub.replace('writeFileSync("serve-env.json"', `writeFileSync("serve-stdin.json", JSON.stringify({ stdin: (await import("node:fs")).fstatSync(0).isFIFO() || (await import("node:fs")).fstatSync(0).isSocket(), variable: process.env.MEMORY_OS_EXIT_WITH_HOST ?? null }));\nwriteFileSync("serve-env.json"`)}`)
    const run = begin({
      stopAfter: 99,
      launch: launch({
        sync: ["node", "-e", probe, join(directory, "sync-stdin.json")],
        serve: () => ["node", serveProbe, "stay"]
      })
    })
    await wait(() => run.ready.length === 1, "a ready worker")
    await run.child.close()
    expect(JSON.parse(readFileSync(join(directory, "serve-stdin.json"), "utf8"))).toEqual({ stdin: true, variable: "1" })
    expect(JSON.parse(readFileSync(join(directory, "sync-stdin.json"), "utf8"))).toEqual({ stdin: false, variable: null })
  })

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

  it("relays the Docling default route's lines and its longer `docling_reason` (SPEC-090)", () => {
    const fallback = relay("stage=convert reason=docling_held docling_reason=comparison_office_word_table_ownership duration_ms=12")
    expect(fallback.dropped).toEqual([])
    expect(fallback.relayed[0]).toMatchObject({
      stage: "convert", reason: "docling_held", docling_reason: "comparison_office_word_table_ownership", duration_ms: 12
    })
    expect(relay("route=docling reason=qualified mode=office").dropped).toEqual([])
    expect(relay("route=earlier fallback=unavailable outcome=done reason=- duration_ms=5").dropped).toEqual([])
    expect(relay("outcome=unavailable reason=runtime_unavailable").dropped).toEqual([])
    expect(relay("variable=MEMORY_OS_DOCLING_ALLOWED_SHA256").dropped).toEqual([])
    for (const bad of ["docling_reason=Has_Upper", "docling_reason=has space", `docling_reason=${"a".repeat(73)}`, "docling_reason="]) {
      const { relayed, dropped } = relay(bad)
      expect(relayed, bad).toEqual([])
      expect(dropped, bad).toEqual([{ dropped_lines: 1, dropped_block: "SOME_BLOCK" }])
    }
  })

  it("drops a line whole for a value outside the form of its key", () => {
    for (const facts of [
      "origin=somewhere", "origin=/tmp/models.toml", `config_sha256=not-a-digest`, "config_path=/etc/models.toml", "config_path=Providers.x",
      `config_path=${"a".repeat(101)}`, "variable=has space", "variable=1BAD", "line=abc", "jobs=many", "key_source=a.b", "layer=has space"
    ]) {
      const { relayed, dropped } = relay(facts)
      expect(relayed, facts).toEqual([])
      expect(dropped, facts).toEqual([{ dropped_lines: 1, dropped_block: "SOME_BLOCK" }])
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

describe("the calendar reading relay", () => {
  const relay = (facts: string) => {
    const lines: Array<Record<string, unknown>> = []
    const head = `${stampOf} [IMP:9][read_host_text][CALENDAR_READING] operation_id=${operationOf} sha256=${"b".repeat(64)} reader=utf8`
    pipelineStderr("a".repeat(64), (_fn, block, fields) => {
      lines.push({ block, ...fields })
    })(Buffer.from(`${head} ${facts}\n`))
    return lines
  }

  it("passes the event count and reading outcome without source fields", () => {
    for (const outcome of ["rendered", "no_events", "omitted_limit", "malformed"]) {
      expect(relay(`outcome=${outcome} events=2`)[0]).toMatchObject({ block: "CALENDAR_READING", events: 2, outcome })
    }
    for (const facts of ["outcome=rendered events=title", "outcome=title events=1", "events=1",
      "outcome=rendered events=1 kind=title", "outcome=rendered events=1 location=address"]) {
      expect(relay(facts)[0]).toMatchObject({ block: "RELAY_DROPPED" })
    }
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

// SPEC-081 amendment 3, part 6 (AC-22): every block the Harness route writes reaches the host. One line of each block,
// with the keys the module writes for it and, for each key, the sample of its form in the module's vocabulary.
describe("the relay of the Harness route's blocks (SPEC-081 amendment 3)", () => {
  const vocabulary = JSON.parse(readFileSync(
    new URL("../../mdfy-pipeline/tests/fixtures/host_vocabulary.json", import.meta.url), "utf8"
  )) as { forms: Record<string, { sample: string }>; keys: Record<string, string> }
  const token = "a".repeat(64)
  const operation = "0192f5a47a2b7c3d8e9f0a1b2c3d4e5f"
  const measured = [
    "requests_lead", "requests_child", "requests_compaction", "tool_calls_lead", "tool_calls_child", "read_calls",
    "read_result_bytes", "read_result_largest", "reads_capped", "results_spilled", "spill_detected_by", "tool_errors",
    "fanout_subagent", "fanout_subagent_fork", "fanout_workflow_agents", "workflow_result_bytes", "compactions_done",
    "compactions_failed", "prunes", "retries", "failed_attempts", "largest_request_bytes", "requests_refused_permanent",
    "requests_refused_transient", "settled_usd", "reserved_usd", "cached_share"
  ]
  const table: Record<string, ReadonlyArray<string>> = {
    HARNESS_ATTEMPT_MEASURED: ["harness_attempt", ...measured],
    HARNESS_ATTEMPT_REJECTED: ["harness_attempt", "findings", "reason", "field", "lead_output_capped", "rejected_value"],
    HARNESS_ATTEMPT_STARTED: ["harness_attempt", "class_contract_sha256", "attempt_limit_usd", "settled_usd"],
    // SPEC-081 amendment 6: the drops of optional items, the note's loss, the re-check and the unexplained code.
    HARNESS_ITEM_DROPPED: ["harness_attempt", "candidate_sha256", "field", "item", "reason", "decided_by", "window", "recheck",
      "claims"],
    HARNESS_DROPS_APPLIED: ["harness_attempt", "items", "dropped_claims", "claims", "windows_emptied", "old_candidate_sha256",
      "new_candidate_sha256"],
    HARNESS_NOTE_LOSS: ["harness_attempt", "items", "dropped_claims", "earlier_dropped", "repair_deleted", "claims"],
    HARNESS_RECHECK: ["harness_attempt", "review_call", "claims", "overturned", "confirmed", "reason"],
    HARNESS_REASON_UNEXPLAINED: ["harness_attempt", "reason"],
    HARNESS_BROKER_READY: ["role"],
    HARNESS_CLASS_RELABELED: ["harness_attempt", "old_candidate_sha256", "new_candidate_sha256", "old_class", "new_class"],
    HARNESS_CLASS_VERDICT: ["harness_attempt", "candidate_sha256", "proposed_class", "listed_classes", "verdict"],
    HARNESS_CLEANUP: ["reason"],
    HARNESS_FORMAT_ACCEPTED: ["harness_attempt", "candidate_sha256", "source_sha256", "claim_fields"],
    HARNESS_HANDOFF_VERIFIED: ["source_bytes", "eligible_bytes", "namespace", "conversion_sha256", "reading_windows"],
    HARNESS_LEAD_INPUT: ["provider", "files", "overlay_sha256", "session_id", "long_source"],
    HARNESS_LISTED_PRICES_REFUSED: ["role"],
    HARNESS_FRAGMENT_STARTS: ["harness_attempt", "proposed", "added", "fragments"],
    HARNESS_LONG_SOURCE_PREPARED: ["blocks", "block_bytes", "view_sha256", "required_starts", "heading_starts",
      "headings_skipped"],
    HARNESS_MODEL_OUTCOME: ["role", "request", "charged_upper_usd", "reserved_usd", "status", "cost_usd", "provider",
      "allowance_usd", "input_tokens", "cached_tokens", "total_input_tokens", "output_tokens", "max_tokens", "output_capped"],
    HARNESS_MODEL_REFUSED: ["role", "reason", "permanent", "status", "settled_usd", "inflight_usd", "cause"],
    HARNESS_MODEL_REQUEST: ["role", "request", "charged_upper_usd", "request_bytes", "max_tokens", "basis"],
    HARNESS_PROGRESS: ["session_id", "steps", "tool_calls", "tool_results", "delegations", "phase", "call_id", "child_id",
      "parent_session_id", "turn", "step", "status"],
    HARNESS_PROPOSAL_INVALID: ["check", "proposal_bytes", "steps", "final_status"],
    HARNESS_PROPOSAL_SHAPE: ["harness_attempt", "keys", "recognized"],
    HARNESS_RESERVATION_SHORT: ["role", "request", "cost_usd", "reserved_usd"],
    HARNESS_REVIEW_CHECKED: ["harness_attempt", "review_call", "refs_outside_anchors"],
    HARNESS_REVIEW_PROTOCOL_FAILED: ["harness_attempt", "review_call", "first_reason", "second_reason", "third_reason", "tries",
      "refs_e", "refs_l", "refs_r", "refs_quote", "refs_other", "generation_attempts"],
    HARNESS_REVIEW_REASKED: ["harness_attempt", "review_call", "reason", "field", "try"],
    HARNESS_REVIEW_REF_RESOLVED: ["harness_attempt", "review_call", "field", "form", "normalized_by", "matched"],
    HARNESS_REVIEW_STARTED: ["harness_attempt", "candidate_sha256", "class_contract_sha256", "windows"],
    HARNESS_REVIEW_UNREACHABLE: ["harness_attempt", "review_call", "first_reason", "second_reason", "generation_attempts"],
    HARNESS_REVIEW_WINDOW_RESULT: ["harness_attempt", "window", "support", "conflict", "silent", "batches"],
    HARNESS_SOURCE_ACCEPTED: ["harness_attempt", "candidate_sha256", "source_sha256"],
    HARNESS_SUMMARY_DETAIL: ["harness_attempt", "kinds", "sent"],
    HARNESS_STOP: ["reason"],
    // T-419: a worker that gave no row and no request within 180 seconds of its start.
    HARNESS_WORKER_SILENT: ["elapsed_ms"],
    HARNESS_WINDOW_APPLIED: ["harness_attempt", "source_sha256", "window_edges"],
    HARNESS_WINDOW_OBSERVED: ["harness_attempt", "harness_phase", "window_start", "window_end", "block_id", "source_sha256",
      "view_sha256", "window_bytes"],
    HARNESS_WINDOW_STARTED: ["harness_attempt", "harness_phase", "window_start", "window_end", "block_id", "source_sha256",
      "view_sha256"],
    HARNESS_WORKER_VIEW_VERIFIED: ["view_bytes", "view_sha256"],
    // SPEC-095: the passes route's lines, and the diagnostics mode line with its owner-days reasons.
    HARNESS_ROUTE_SELECTED: ["mode", "reason"],
    HARNESS_PASS_STARTED: ["harness_attempt", "mode", "ceiling_left_usd", "cap_left_usd", "seconds_left", "class_contract_sha256"],
    HARNESS_PASS_CHECKED: ["harness_attempt", "proposed", "kept", "dropped", "quotes", "quotes_found", "quotes_normalized",
      "quotes_repeated", "evidence_not_quote", "doc_type_defaulted", "source_language", "description_language", "names",
      "name_quotes", "summary_from"],
    HARNESS_CLAIM_REMARK: ["harness_attempt", "field", "reason", "kept"],
    HARNESS_PASS_ENDED: ["harness_attempt", "outcome", "reason", "changed", "uncertain", "budget_permanent", "settled_usd"],
    HARNESS_SECTIONS_CHECKED: ["harness_attempt", "proposed", "kept", "map", "fragments", "map_refused"],
    HARNESS_PASSES_DECIDED: ["passes", "harness_attempt", "kept", "reason", "settled_usd", "parse_skipped", "parse_skip", "peak_rss_mib",
      "language_remark"],
    HARNESS_DIAGNOSTICS_MODE: ["mode", "reason", "layer"]
  }

  it("relays one line of every Harness block with its keys and none gives RELAY_DROPPED", () => {
    expect(Object.keys(table).length).toBeGreaterThanOrEqual(39)
    for (const [block, keys] of Object.entries(table)) {
      const relayed: Array<Record<string, unknown>> = []
      const dropped: Array<Record<string, unknown>> = []
      const facts = keys.map((key) => {
        const form = vocabulary.keys[key]
        expect(form, `${block} ${key}`).toBeDefined()
        return `${key}=${vocabulary.forms[form!]!.sample}`
      })
      pipelineStderr(token, (_fn, name, fields) => {
        if (name === "RELAY_DROPPED") dropped.push(fields)
        else relayed.push(fields)
      }, new Set())(Buffer.from(`2026-12-07 00:00:00,000 [IMP:8][harness][${block}] operation_id=${operation} ${facts.join(" ")}\n`))
      expect(dropped, block).toEqual([])
      expect(relayed, block).toHaveLength(1)
      for (const key of keys) expect(Object.hasOwn(relayed[0]!, key), `${block} ${key}`).toBe(true)
    }
  })

  it("relays the progress values the module writes: a status word, an unset turn and step, a child and a call", () => {
    const relayed: Array<Record<string, unknown>> = []
    pipelineStderr(token, (_fn, name, fields) => { if (name !== "RELAY_DROPPED") relayed.push(fields) }, new Set())(Buffer.from(
      `2026-12-07 00:00:00,000 [IMP:8][harness][HARNESS_PROGRESS] operation_id=${operation} phase=child_tool_call ` +
      "call_id=call-0192f5a4-7b7c-4d8e-9f0a-1b2c3d4e5f60 child_id=session-0192f5a4-7b7c-4d8e-9f0a-1b2c3d4e5f60 " +
      "parent_session_id=session-0192f5a4-7b7c-4d8e-9f0a-1b2c3d4e5f61 turn=None step=3 status=None\n"
    ))
    expect(relayed).toHaveLength(1)
    expect(relayed[0]).toMatchObject({ turn: null, step: 3, status: null, phase: "child_tool_call" })
  })

  it("keeps the dropped block's name beside the report's own block name in the record the host writes", () => {
    const lines: Array<Record<string, unknown>> = []
    const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
      for (const line of String(chunk).split("\n")) if (line.startsWith("{")) lines.push(JSON.parse(line) as Record<string, unknown>)
      return true
    })
    try {
      pipelineStderr(token, undefined, new Set(), { operationId: "host-operation" })(Buffer.from(
        `2026-12-07 00:00:00,000 [IMP:8][harness][HARNESS_FICTIONAL_BLOCK] operation_id=${operation} unlisted_key=1\n`
      ))
    } finally {
      spy.mockRestore()
    }
    expect(lines).toHaveLength(1)
    expect(lines[0]).toMatchObject({ block: "RELAY_DROPPED", dropped_lines: 1, dropped_block: "HARNESS_FICTIONAL_BLOCK" })
  })
})

// SPEC-010 amendment 1 (AC-12): a seam cut by time is logged with its counts, and the host relays both lines whole.
describe("the relay of a seam cut by time (SPEC-010 amendment 1)", () => {
  it("keeps the cut event and the completed event that carries seam_cuts, with numeric values", () => {
    const records: Array<{ block: string; fields: Record<string, unknown> }> = []
    const write = pipelineStderr("a".repeat(64), (_fn, block, fields) => records.push({ block, fields }))
    const timestamp = "2026-12-09 00:00:00,000"
    const operation = "b".repeat(32)
    write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_SEAM_CUT] operation=${operation} core=29 end_ms=738630 segments=12 cut_split=2 cut_kept_whole=1 suppressed=3 recovered=False\n`))
    write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_RECOGNITION_COMPLETED] operation=${operation} cores=60 segments=900 seam_rereads=10 seam_cuts=1\n`))
    write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_CHECKPOINT_RESTORED] operation=${operation} cores=2 segments=20 end_ms=50000 seam_cuts=1\n`))
    write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_TIMELINE_VALIDATED] operation=${operation} segments=900 seam_cuts=1\n`))
    expect(records.map((record) => record.block)).toEqual([
      "SPEECH_SEAM_CUT", "SPEECH_RECOGNITION_COMPLETED", "SPEECH_CHECKPOINT_RESTORED", "SPEECH_TIMELINE_VALIDATED"])
    expect(records[0]!.fields).toMatchObject({ core: 29, end_ms: 738630, segments: 12, cut_split: 2, cut_kept_whole: 1, suppressed: 3, recovered: false })
    expect(records[1]!.fields).toMatchObject({ seam_rereads: 10, seam_cuts: 1 })
    expect(records[2]!.fields).toMatchObject({ seam_cuts: 1 })
    expect(records[3]!.fields).toMatchObject({ seam_cuts: 1 })
  })
})

// SPEC-010 amendments 2 and 3 (AC-12, AC-16): the cut's lost and repeated figures, the reply rule's counts, the view
// ordering's counts and a failure's `check` are relayed whole.
describe("the relay of the seam figures, the reply counts and a failure's check (SPEC-010 amendments 2 and 3)", () => {
  it("keeps the lines that carry the new keys, with numeric values and the check as a code", () => {
    const records: Array<{ block: string; fields: Record<string, unknown> }> = []
    const write = pipelineStderr("a".repeat(64), (_fn, block, fields) => records.push({ block, fields }))
    const timestamp = "2026-12-09 00:00:00,000"
    const operation = "b".repeat(32)
    write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_SEAM_CUT] operation=${operation} core=29 end_ms=738630 segments=12 cut_split=2 cut_kept_whole=1 suppressed=3 suppressed_ms=1800 repeated_ms=600 recovered=False\n`))
    write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_RECOGNITION_COMPLETED] operation=${operation} cores=60 segments=900 clipped_ends=1 dropped_after_end=0 alignments_dropped=2 degenerate_dropped=3 dropped_before_start=1 clipped_starts=1 dropped_chars=42 self_overlap_trimmed=4 self_overlap_ms=2500 subms_dropped=1 subms_chars=7 floor_trimmed=1 floor_ms=300 floor_handed=0 floor_dropped=1 floor_chars=5\n`))
    write(Buffer.from(`${timestamp} [IMP:10][convert][MEDIA_BOUNDARY_FAILED] operation=${operation} stage=recognizer reason=media_recognition_failed error_class=native_segment check=start_type\n`))
    write(Buffer.from(`${timestamp} [IMP:10][convert][MEDIA_BOUNDARY_FAILED] operation=${operation} stage=assembly reason=media_recognition_failed error_class=segment_order check=overlap\n`))
    expect(records.map((record) => record.block)).toEqual([
      "SPEECH_SEAM_CUT", "SPEECH_RECOGNITION_COMPLETED", "MEDIA_BOUNDARY_FAILED", "MEDIA_BOUNDARY_FAILED"])
    expect(records[0]!.fields).toMatchObject({ suppressed_ms: 1800, repeated_ms: 600, recovered: false })
    expect(records[1]!.fields).toMatchObject({
      degenerate_dropped: 3, dropped_before_start: 1, clipped_starts: 1, dropped_chars: 42,
      self_overlap_trimmed: 4, self_overlap_ms: 2500, subms_dropped: 1, subms_chars: 7,
      floor_trimmed: 1, floor_ms: 300, floor_handed: 0, floor_dropped: 1, floor_chars: 5 })
    expect(records[2]!.fields).toMatchObject({ error_class: "native_segment", check: "start_type" })
    expect(records[3]!.fields).toMatchObject({ error_class: "segment_order", check: "overlap" })
  })
})

describe("the pipeline provider relay", () => {
  const id = "7ef0728a-a7cb-4ee0-8d68-d4b3169ee018"
  const send = (block: string, facts: string) => {
    const write = pipelineStderr("blocked-token", undefined, new Set(), { operationId: "launcher" })
    write(Buffer.from(`${stampOf} [IMP:8][describe][${block}] operation=${operationOf} ${facts}\n`))
  }

  it("preserves the action, its receipt and its reservation link without borrowing the launcher ID", () => {
    send("PROVIDER_FINISHED", `request_id=${id} provider_stage=enrich pass_role=review role=generation harness_attempt=3 ` +
      `attempt_id=${operationOf.slice(0, 8)}-43f5-44ca-91ab-9f69a2fec8d2 http_status=200 provider_outcome=cut provider_reason=stream_cut`)
    send("HARNESS_MODEL_OUTCOME", `request_id=${id} request=1 cost_usd=- charged_upper_usd=0.005000`)
    expect(records).toMatchObject([
      { operation: operationOf, request_id: id, provider_outcome: "cut", http_status: 200, harness_attempt: 3 },
      { operation: operationOf, request_id: id, request: 1, cost_usd: "-" }
    ])
  })

  it.each(["key_missing", "key_file_unsafe", "model_key_refused"])("keeps the end of a page reading that waits for its key (%s)", (reason) => {
    send("PROVIDER_CLOSED", `vision_call=1 vision_unit=page ordinal=1 vision_mode=scan diagram_retry=False request_id=${id} provider_stage=vision ` +
      `job=read_pages dispatch_count=0 provider_outcome=refused provider_reason=${reason}`)
    expect(records).toMatchObject([{ block: "PROVIDER_CLOSED", request_id: id, provider_outcome: "refused", provider_reason: reason }])
  })

  it("drops a wrongly scoped field, malformed identity or untrusted value with the whole event", () => {
    for (const facts of [
      "provider_stage=private", "provider_reason=private", "role=private", "job=private", "pass_role=private",
      "provider_outcome=private", "request_id=private", "request_id=" + id.toUpperCase(), "request_id=" + operationOf,
      "http_status=600", "diagram_retry=1", "worker=private", "reason=private", "unknown=private", "dispatch_count=1"
    ]) send("PROVIDER_FINISHED", facts)
    expect(records.length).toBeGreaterThan(0)
    expect(records.every((row) => row.block === "RELAY_DROPPED")).toBe(true)
    expect(JSON.stringify(records)).not.toContain("private")
  })
})
