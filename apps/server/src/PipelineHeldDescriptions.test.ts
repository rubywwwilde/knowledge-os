import { type ChildProcess, spawn } from "node:child_process"
import { createHash, randomBytes } from "node:crypto"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs"
import { createServer, type Server } from "node:http"
import type { AddressInfo } from "node:net"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { env as surroundings } from "node:process"
import { createInterface } from "node:readline"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { makePipelineQueue, type Registration } from "./PipelineQueue.ts"

// SPEC-327, test 5e, with the real queue, the real client and the real service of the pipeline in its own process. Invented text files.
// Replaced: Docker's own answer and the description (`tests/held_service_driver.py` of the pipeline), so no container and no model runs.
//
// What this test cannot show and only a run of the whole app shows: a description by the real Harness in its container; the page's "being
// enriched" at the beginning and the end of a description, live; that search holds the described note; and files that wait for pictures
// of a Docling conversion (the pipeline's own tests hold that with a stub of Docling, `test_a2_later_reading.py`).

const module_ = new URL("../../mdfy-pipeline/", import.meta.url).pathname
const python = join(module_, ".venv/bin/python")
const digestOf = (text: string) => createHash("sha256").update(text).digest("hex")

let folder: string
let instance: string
let control: string
let files: Map<string, string>
let model: Server | undefined
let modelPort: number
let child: ChildProcess | undefined
let lines: Array<string>
let spy: ReturnType<typeof vi.spyOn>

const openModel = () => new Promise<void>((resolve) => {
  model = createServer((_request, response) => {
    response.setHeader("Content-Type", "application/json")
    response.end("{\"data\": []}")
  })
  model.listen(modelPort, "127.0.0.1", () => {
    modelPort = (model!.address() as AddressInfo).port
    resolve()
  })
})
const closeModel = () => new Promise<void>((resolve) => {
  model!.closeAllConnections()
  model!.close(() => resolve())
})

beforeEach(async () => {
  folder = realpathSync(mkdtempSync(join(tmpdir(), "held-")))
  ;[instance, control] = [join(folder, "instance"), join(folder, "control")]
  mkdirSync(instance)
  mkdirSync(control)
  files = new Map()
  modelPort = 0
  await openModel()
  writeFileSync(join(folder, "models.toml"), "version = 1\n[instance]\nlayer = \"synthetic\"\n[providers.mac_text]\nprotocol = \"messages\"\n" +
    `locality = "local"\nbase_url = "http://127.0.0.1:${modelPort}/v1"\n[jobs.harness_generate]\nuse = ["mac_text:m-local"]\n` +
    "[jobs.harness_review]\nuse = [\"mac_text:m-local\"]\n", { mode: 0o600 })
  lines = []
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line !== "") lines.push(line)
    return true
  })
})
afterEach(async () => {
  spy.mockRestore()
  await stopService()
  await closeModel()
  rmSync(folder, { recursive: true, force: true })
})

const blocks = (block: string) =>
  lines.filter((line) => line.includes(`"block":"${block}"`)).map((line) => JSON.parse(line) as Record<string, unknown>)
/** The results reported, by file. A line that says the queue lost sight of a file (`retryable`, as at a restart) is none. */
const outcomesByDigest = () => {
  const found = new Map<string, number>()
  for (const line of blocks("OUTCOME").filter((one) => one["retryable"] !== true)) found.set(String(line["digest"]), (found.get(String(line["digest"])) ?? 0) + 1)
  return found
}

/** What the service did, in order: `convert`, `begin`, `described`, `timeout` or `refused`, and the file. */
const log = () => existsSync(join(control, "log")) ? readFileSync(join(control, "log"), "utf8").split("\n").filter((line) => line !== "") : []
const did = (word: string) => log().filter((line) => line.startsWith(word + " ")).map((line) => line.split(" ")[1]!)

async function until(what: string, condition: () => boolean, seconds = 60) {
  const end = performance.now() + seconds * 1_000
  while (!condition()) {
    if (performance.now() > end) throw new Error(`not within ${seconds} s: ${what}`)
    await new Promise((resolve) => setTimeout(resolve, 20))
  }
}
const quietFor = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

async function startService(environment: Record<string, string>) {
  const token = randomBytes(16).toString("hex")
  const kept = Object.fromEntries(["PATH", "HOME", "TMPDIR", "LANG"].flatMap((name) => surroundings[name] === undefined ? [] : [[name, surroundings[name]!]]))
  const started = child = spawn(python, ["-B", "tests/held_service_driver.py", "serve", "--instance", instance], {
    cwd: module_, stdio: ["pipe", "pipe", "ignore"],
    env: {
      ...kept, PYTHONPATH: join(module_, "src"), PYTHONDONTWRITEBYTECODE: "1", KOS_MODELS_CONFIG: join(folder, "models.toml"),
      MEMORY_OS_DOOR_TOKEN: token, MEMORY_OS_EXIT_WITH_HOST: "1", MEMORY_OS_DSH_PROFILE: "synthetic", FICTIONAL_CONTROL: control,
      KWIZ_RETRY_FIRST_MS: "100", KWIZ_RETRY_SECOND_MS: "100", KWIZ_DEPENDENCY_RECHECK_MS: "200", ...environment
    }
  })
  const line = await new Promise<string>((resolve, reject) => {
    createInterface({ input: started.stdout! }).once("line", resolve)
    started.once("exit", (code) => reject(new Error(`the service ended with ${code}`)))
  })
  return { origin: (JSON.parse(line) as { readonly url: string }).url, token }
}

async function stopService() {
  const running = child
  child = undefined
  if (running === undefined || running.exitCode !== null) return
  const gone = new Promise((resolve) => running.once("exit", resolve))
  running.kill("SIGTERM")
  await gone
}

function file(n: number): Registration {
  const text = `Fictional note ${n}. The depot of the north hall opens on day ${n}.\n`
  const contentId = `sha256:${digestOf(text)}`
  const path = join(folder, `file-${n}.txt`)
  writeFileSync(path, text)
  files.set(contentId, path)
  return { fileId: `file-${n}`, run: "run", contentId, textCandidate: true }
}
const many = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, index) => file(from + index))
const digests = (list: ReadonlyArray<Registration>) => list.map((one) => one.contentId.slice("sha256:".length)).sort()

const makeQueue = () => makePipelineQueue((contentId) => files.get(contentId), false, {})

/** The app starts its service again and offers every version it knows, as it does after each start. */
async function again(queue: ReturnType<typeof makeQueue>, all: ReadonlyArray<Registration>, environment: Record<string, string>) {
  queue.exited("child_exited")
  await stopService()
  queue.ready(await startService(environment))
  await queue.reconcile(all, new AbortController().signal)
}

describe.skipIf(!existsSync(python))("files whose descriptions cannot start (SPEC-327, 5e)", () => {
  it.each([{ away: "docker", failing: false }, { away: "model", failing: true }])("takes in 80 files and a later one with the $away away, first starts failing: $failing, and describes each once", async ({ away, failing }) => {
    const settings: Record<string, string> = failing ? { FICTIONAL_FIRST_STARTS_FAIL: "1" } : {}
    if (away === "docker") writeFileSync(join(control, "docker_down"), "")
    else await closeModel()
    const queue = makeQueue()
    queue.ready(await startService(settings))
    const all = many(1, 80)
    for (const one of all) queue.enqueue(one)
    await until("80 converted", () => did("convert").length === 80)
    const late = file(81)
    all.push(late)
    queue.enqueue(late)
    await until("the later file converted", () => did("convert").length === 81)
    await until("every observation let go", () => blocks("OBSERVATION_HELD").length >= 81)
    expect(blocks("OUTCOME")).toEqual([])
    expect(did("begin")).toEqual([])

    // A restart while it is still away changes nothing and reports nothing.
    await again(queue, all, settings)
    await quietFor(600)
    expect([did("convert").length, did("begin").length, blocks("OUTCOME").length]).toEqual([81, 0, 0])

    if (away === "docker") rmSync(join(control, "docker_down"))
    else await openModel()
    await until("all described", () => did("described").length === 81)
    expect(did("described").sort()).toEqual(digests(all))
    expect(did("convert").sort()).toEqual(digests(all))
    expect(did("timeout").sort()).toEqual(failing ? digests(all) : [])

    // After a start of the service alone each result is reported once, and never again.
    await again(queue, all, settings)
    await until("every result reported", () => outcomesByDigest().size === 81)
    await again(queue, all, settings)
    await quietFor(600)
    expect([...outcomesByDigest().keys()].sort()).toEqual(digests(all))
    expect(new Set(outcomesByDigest().values())).toEqual(new Set([1]))
    expect(blocks("OUTCOME").every((line) => line["ok"] === true)).toBe(true)
    expect(did("described")).toHaveLength(81)
    queue.close("test_over")
  }, 180_000)

  it("converts a new file after the description that runs, goes on after a restart in the middle and describes by \"Retry now\" what was refused", async () => {
    const settings = { FICTIONAL_SECONDS: "0.15", FICTIONAL_REFUSED: "2" }
    writeFileSync(join(control, "docker_down"), "")
    const queue = makeQueue()
    queue.ready(await startService(settings))
    const all = many(1, 80)
    for (const one of all) queue.enqueue(one)
    await until("80 converted", () => did("convert").length === 80)
    rmSync(join(control, "docker_down"))
    await until("the slow model works", () => did("begin").length >= 5)

    const fresh = file(81)
    all.push(fresh)
    const before = did("begin").length
    queue.enqueue(fresh)
    await until("the new file converted", () => did("convert").length === 81)
    const seen = log()
    const meanwhile = seen.slice(0, seen.indexOf(`convert ${digests([fresh])[0]}`)).filter((line) => line.startsWith("begin ")).length - before
    expect(meanwhile).toBeLessThanOrEqual(2)          // the one that ran, and one more when it ended before the file was handed over
    expect(did("described").length).toBeLessThan(40)

    await again(queue, all, settings)                 // in the middle of the 80
    await until("all but the refused described", () => did("described").length === 79)
    const refused = did("refused")
    expect(new Set(refused).size).toBe(2)
    for (const digest of refused) expect(await queue.reprocess(`sha256:${digest}`, "describe")).toMatchObject({ ok: true })
    await until("the refused described", () => did("described").length === 81)

    expect(did("described").sort()).toEqual(digests(all))       // once each: the stop in the middle gave its start back
    expect(did("convert").sort()).toEqual(digests(all))
    await again(queue, all, settings)
    await until("every result reported", () => outcomesByDigest().size === 81)
    const counts = outcomesByDigest()
    // A refused file has two results, the refusal and the description after "Retry now"; every other file has one.
    for (const [digest, count] of counts) expect(count).toBeLessThanOrEqual(refused.includes(digest) ? 2 : 1)
    expect(did("described")).toHaveLength(81)
    queue.close("test_over")
  }, 180_000)
})
