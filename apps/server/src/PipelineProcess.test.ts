import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  defaultBackoff, disabledPipelineProcess, pipelineStderr, startPipelineProcess, syncReason, type Backoff, type Launch, type ReadyPipeline
} from "./PipelineProcess.ts"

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
// arguments say. No test ends a worker by a timer: a slow machine would make the exit overtake the readiness check.
const stub = `
import { createServer } from "node:http"
const [mode, delay, code] = process.argv.slice(2)
if (mode === "refuse") process.exit(Number(code))
const server = createServer((request, response) => {
  response.setHeader("content-type", "application/json")
  response.end(JSON.stringify({ contract: "memory-os-door/2", started_at: "2026-11-24T10:00:10.000000+00:00", workers: [{ state: "idle" }], models: { text: false, page: false, flag: false } }))
})
server.listen(0, "127.0.0.1", () => {
  const url = "http://127.0.0.1:" + server.address().port
  process.stdout.write(JSON.stringify({ ready: true, url, pid: process.pid, contract: "memory-os-door/2" }) + "\\n")
  // Exits with its status on SIGUSR2, which the test sends once the host has validated the worker as ready.
  if (mode === "exit") process.on("SIGUSR2", () => process.exit(Number(code)))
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

const launch = (over: Partial<Launch> & { serveArgs?: Array<string> } = {}): Launch => ({
  cwd: directory,
  sync: ["node", "-e", "0"],
  serve: () => ["node", script, ...(over.serveArgs ?? ["stay"])],
  syncLimitMs: 10_000,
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
  now?: () => number
}) => {
  const waits = sleeper(over.stopAfter)
  const ready: Array<ReadyPipeline> = []
  const exited: Array<string> = []
  const child = startPipelineProcess({
    dataDir: join(directory, "data"), blobDir: join(directory, "blobs"), modelNames: new Set(),
    ready: (value) => { ready.push(value); over.ready?.(value) },
    exited: (reason) => { exited.push(reason); over.exited?.(reason) },
    launch: over.launch ?? launch(), backoff: over.backoff ?? defaultBackoff, sleep: waits.sleep,
    ...(over.now === undefined ? {} : { now: over.now })
  })
  return { child, ready, exited, ...waits }
}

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
      dataDir: join(directory, "data"), blobDir: join(directory, "blobs"), modelNames: new Set(),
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
    await child.close()
    expect(child.phase()).toEqual({ state: "stopping" })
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
