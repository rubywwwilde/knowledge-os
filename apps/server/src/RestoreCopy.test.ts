import { NodeServices } from "@effect/platform-node"
import { describe, it } from "@effect/vitest"
import { ConfigProvider, Layer } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { spawn } from "node:child_process"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, expect } from "vitest"
import { readRestore, RestoreCopyRoutes } from "./RestoreCopy.ts"

// The program's side is `apps/updater/care.py`. This stand-in keeps the contract of SPEC-361 in a folder like the real one: `setup.json` names
// it, `update.conf` is shell-quoted, and `updater.py` holds the text that says it knows the restore commands.
const standIn = `# care.restore_press(
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
assert sys.argv[1] == "disk"
rest = sys.argv[2:]
cut = rest.index("--clone")
with open(os.path.join(here, "calls.log"), "a") as log:
    log.write(json.dumps(rest[:cut], ensure_ascii=False) + "\\n")
def held(name):
    try:
        return open(os.path.join(here, name)).read().strip()
    except OSError:
        return None
time.sleep(float(held("seconds") or 0))
if held("silent") is not None:
    sys.exit(0)
print(held("line") or json.dumps({"format": 1, "id": "r1"}), flush=True)
`

const now = Date.parse("2026-12-30T12:00:00.000Z")
const minutesAgo = (minutes: number) => new Date(now - minutes * 60_000).toISOString()
const copy = { id: "20261229T020000-0a1b2c", date: "2026-12-29T02:00:00.000Z", bytes: 123456, missing: 0, complete: true, problem: null }
const listed = { format: 1, id: "r0", at: minutesAgo(30), total: 1, copies: [copy] }
const plain = { copies: null, pending: null, answer: null, former: null }

let root: string
let state: string
let commands: string
let dispose: (() => Promise<void>) | undefined
let lines: Array<Record<string, unknown>>
let write: typeof process.stderr.write
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "restore-copy-"))
  state = join(root, "state")
  commands = join(root, "folder it's with spaces", "commands")
  mkdirSync(state, { recursive: true })
  mkdirSync(commands, { recursive: true })
  tell("updater.py", standIn)
  const quote = (value: string) => `'${value.replaceAll("'", "'\\''")}'`
  tell("update.conf", ["KWIZ_CLONE", "KWIZ_STATE", "KWIZ_PLIST"].map((key) => `${key}=${quote(join(root, "x " + key))}\n`).join("") + "KWIZ_PYTHON=/usr/bin/python3\n")
  put("setup.json", { commands })
  lines = []
  write = process.stderr.write
  process.stderr.write = ((text: string) => { lines.push(JSON.parse(text)); return true }) as typeof process.stderr.write
})
afterEach(async () => {
  process.stderr.write = write
  await dispose?.()
  dispose = undefined
  rmSync(root, { recursive: true, force: true })
})

const tell = (name: string, text: string) => writeFileSync(join(commands, name), text)
const put = (name: string, value: unknown) => writeFileSync(join(state, name), typeof value === "string" ? value : JSON.stringify(value))
const calls = () => existsSync(join(commands, "calls.log")) ? readFileSync(join(commands, "calls.log"), "utf8").trim().split("\n").map((line) => JSON.parse(line) as Array<string>) : []
const logged = () => lines.filter((line) => line.block === "RESTORE_ASKED").map(({ action, outcome, reason }) => ({ action, outcome, reason }))
/** Holds a lock of the state folder in a program of its own, as a look does. Gives what kills that program. */
const holds = async (name: string) => {
  const program = spawn("/usr/bin/python3", ["-c", "import fcntl, sys\nlock = open(sys.argv[1], 'a')\nfcntl.flock(lock, fcntl.LOCK_EX)\nprint(flush=True)\nsys.stdin.read()", join(state, name)])
  await new Promise((resolve) => program.stdout.once("data", resolve))
  return () => new Promise((resolve) => { program.once("close", resolve); program.kill("SIGKILL") })
}
const request = (id: string, kind: string, at = minutesAgo(1)) => ({ id, at, kind, ...(kind === "restore" ? { copy: copy.id } : {}) })
const taken = (id: string, kind: string) => ({ format: 1, id, kind, copy: copy.id, copyDate: copy.date, at: minutesAgo(2), ended: null, outcome: null, reason: null, switched: null })
const ended = (id: string, kind: string, outcome: string, reason: string | null = null) => ({ ...taken(id, kind), ended: minutesAgo(1), outcome, reason })

const routes = (config: Record<string, string> = {}) => {
  const web = HttpRouter.toWebHandler(RestoreCopyRoutes.pipe(Layer.provide([
    ConfigProvider.layer(ConfigProvider.fromUnknown({ KWIZ_UPDATER_STATE: state, ...config })), HttpServer.layerServices, NodeServices.layer
  ])), { disableLogger: true })
  dispose = web.dispose
  return async (method: string, path: string, body?: unknown, headers: Record<string, string> = {}) => {
    const response = await web.handler(new Request("http://127.0.0.1/operations/restore" + path, {
      method, headers: { host: "127.0.0.1:8100", ...(body === undefined ? {} : { "content-type": "application/json" }), ...headers },
      ...(body === undefined ? {} : { body: typeof body === "string" ? body : JSON.stringify(body) })
    }))
    const text = await response.text()
    return { status: response.status, body: text.startsWith("{") ? JSON.parse(text) : text, headers: response.headers }
  }
}

describe("what the page reads of the restore", () => {
  it("is plain without the state folder, without setup and with programs that do not know the restore commands", async () => {
    expect(await readRestore(undefined, now)).toEqual({ available: false, reason: "not_set_up", ...plain })
    expect(await readRestore(join(root, "nowhere"), now)).toMatchObject({ available: false, reason: "not_set_up" })
    tell("updater.py", "# care.disk_list(\nprint('older')")
    expect(await readRestore(state, now)).toEqual({ available: false, reason: "programs_old", ...plain })
    put("setup.json", "{ half")
    expect(await readRestore(state, now)).toMatchObject({ available: false, reason: "not_set_up" })
  })

  it("is available without any file of the restore", async () => {
    expect(await readRestore(state, now)).toEqual({ available: true, reason: null, ...plain })
  })

  it("lists the copies, also the 200 that a file with indents holds, and reads each by itself", async () => {
    put("restore-copies.json", listed)
    expect((await readRestore(state, now)).copies).toEqual({ at: listed.at, total: 1, items: [copy] })
    const many = Array.from({ length: 200 }, (_, index) => ({ ...copy, id: `20261001T0200${String(index % 100).padStart(2, "0")}-${index.toString(16).padStart(6, "0")}` }))
    writeFileSync(join(state, "restore-copies.json"), JSON.stringify({ ...listed, total: 250, copies: [...many, copy] }, null, 12))
    expect(readFileSync(join(state, "restore-copies.json")).length).toBeGreaterThan(64 * 1024)
    const result = (await readRestore(state, now)).copies!
    expect(result.items).toHaveLength(200)
    expect(result.total).toBe(250)
    put("restore-copies.json", { ...listed, total: 7, copies: [
      { ...copy, problem: "/Volumes/Private/x" }, { ...copy, id: "../up" }, { ...copy, id: "--from" }, { ...copy, date: "yesterday" }, { ...copy, bytes: "5" },
      { ...copy, bytes: -1 }, { ...copy, complete: "yes" }, "text", { ...copy, id: "20261228T020000-ffffff", problem: "copy_damaged", missing: 3, complete: false },
      // As care.py lists a copy whose record cannot be read: nobody knows its size, and it stands in the list with its reason.
      { id: "20200101T000000-aaaaaa", date: "2020-01-01T00:00:00.000Z", bytes: null, missing: null, complete: false, problem: "copy_damaged" }
    ] })
    expect((await readRestore(state, now)).copies).toEqual({ at: listed.at, total: 7, items: [
      { ...copy, problem: "copy_not_read" }, { ...copy, id: "20261228T020000-ffffff", problem: "copy_damaged", missing: 3, complete: false },
      { id: "20200101T000000-aaaaaa", date: "2020-01-01T00:00:00.000Z", bytes: null, missing: null, complete: false, problem: "copy_damaged" }
    ] })
    for (const text of [JSON.stringify(listed).slice(0, 60), "", "[]", "null", JSON.stringify({ ...listed, format: 2 }), JSON.stringify({ ...listed, at: 5 }), JSON.stringify({ ...listed, copies: {} })]) {
      put("restore-copies.json", text)
      expect((await readRestore(state, now)).copies).toBeNull()
    }
  })

  it("follows a request from the press to its end, the request file read before the state", async () => {
    const read = async () => { const { pending, answer } = await readRestore(state, now); return { pending, answer } }
    put("restore-request.json", request("r1", "restore"))
    expect(await read()).toEqual({ pending: { id: "r1", kind: "restore", at: minutesAgo(1), taken: false }, answer: null })
    put("restore-state.json", ended("r0", "list", "done"))                                       // of an earlier request: not an answer to this one
    expect(await read()).toMatchObject({ pending: { id: "r1", taken: false }, answer: null })
    put("restore-state.json", taken("r1", "restore"))
    const end = await holds("care.lock")
    expect(await read()).toEqual({ pending: { id: "r1", kind: "restore", at: minutesAgo(2), taken: true }, answer: null })
    await end()
    put("restore-state.json", ended("r1", "restore", "done"))
    const done = { pending: null, answer: { id: "r1", kind: "restore", at: minutesAgo(2), copyDate: copy.date, outcome: "done", reason: null, holds: false } }
    expect(await read()).toEqual(done)
    rmSync(join(state, "restore-request.json"))                                                  // the agent has taken the request away last
    expect(await read()).toEqual(done)
  })

  it("tells how each request has ended, and no word of a file that it does not know", async () => {
    const answer = async (value: unknown) => { put("restore-state.json", value); return (await readRestore(state, now)).answer }
    expect(await answer(ended("r1", "restore", "refused", "graph_running"))).toEqual({ id: "r1", kind: "restore", at: minutesAgo(2), copyDate: copy.date, outcome: "refused", reason: "graph_running", holds: false })
    expect(await answer(ended("r1", "restore", "returned", "restore_check_failed"))).toMatchObject({ outcome: "returned", reason: "restore_check_failed" })
    expect(await answer(ended("r1", "back", "stuck", "waiting_for_disk"))).toMatchObject({ kind: "back", outcome: "stuck" })
    expect(await answer(ended("r1", "restore", "refused", "/Users/somebody/disk"))).toMatchObject({ outcome: "refused", reason: null })
    expect(await answer({ ...ended("r1", "restore", "done"), copyDate: "<b>x</b>" })).toMatchObject({ copyDate: null })
    // Another kind, another format and an ID that is a path say nothing.
    for (const strange of [{ ...ended("r1", "restore", "done"), kind: "format" }, { ...ended("r1", "restore", "done"), format: 2 }, { ...ended("r1", "restore", "done"), id: "../x" }]) {
      expect(await answer(strange)).toBeNull()
    }
    put("restore-state.json", "{ \"id\": \"r1\", \"ki")
    expect(await readRestore(state, now)).toMatchObject({ available: true, pending: null, answer: null })
  })

  it("says whether the library with which a request ended is still the one in use", async () => {
    const holds = async (value: object, inUse: unknown) => {
      put("restore-state.json", value)
      put("generation.json", { generation: inUse })
      return (await readRestore(state, now)).answer?.holds
    }
    const end = ended("r1", "restore", "returned", "interrupted")
    expect(await holds({ ...end, generation: 3 }, 3)).toBe(true)
    expect(await holds({ ...end, generation: 3 }, 4)).toBe(false)               // a restore in Terminal has come after
    expect(await holds(end, undefined)).toBe(false)                             // neither file says
    put("restore-request.json", request("r2", "back", minutesAgo(11)))
    expect(await holds({ ...end, generation: 3 }, 3)).toBe(false)               // the answer is of a request that this file does not know
    rmSync(join(state, "restore-request.json"))
  })

  // Only macOS gives a lock with open(2), and only there is an updater.
  it.skipIf(process.platform !== "darwin")("calls a request that was taken and has no look at work cut, and a request that nobody has taken refused after ten minutes", async () => {
    // An outcome without its time, a time without an outcome and an outcome of another kind are no end.
    for (const half of [{ ...ended("r1", "restore", "done"), ended: null }, { ...ended("r1", "restore", "done"), outcome: null }, ended("r1", "restore", "mended")]) {
      put("restore-state.json", half)
      expect((await readRestore(state, now)).answer).toMatchObject({ outcome: "cut" })
    }
    put("restore-request.json", request("r1", "restore"))
    put("restore-state.json", taken("r1", "restore"))
    expect(await readRestore(state, now)).toMatchObject({ pending: null, answer: { id: "r1", kind: "restore", at: minutesAgo(2), copyDate: copy.date, outcome: "cut", reason: null } })
    // The restore's own process is at work, or a look: where no disk was ever chosen a look holds care-look.lock alone (`alone` in care.py).
    for (const lock of ["updater.lock", "care-look.lock"]) {
      const end = await holds(lock)
      expect(await readRestore(state, now)).toMatchObject({ pending: { id: "r1", taken: true }, answer: null })
      await end()
    }
    put("restore-request.json", request("r2", "back", minutesAgo(9)))
    expect(await readRestore(state, now)).toMatchObject({ pending: { id: "r2", kind: "back", taken: false }, answer: null })
    put("restore-request.json", request("r2", "back", minutesAgo(11)))
    expect(await readRestore(state, now)).toMatchObject({ pending: null, answer: { id: "r2", kind: "back", at: minutesAgo(11), copyDate: null, outcome: "refused", reason: "not_taken" } })
    put("restore-request.json", { ...request("r3", "restore"), id: "../.." })
    rmSync(join(state, "restore-state.json"))
    expect(await readRestore(state, now)).toMatchObject({ pending: null, answer: null })
    put("restore-request.json", { ...request("r3", "unknown") })
    expect(await readRestore(state, now)).toMatchObject({ pending: null, answer: null })
  })

  it("offers the way back only while the generation in use is the one of the last switch and a former one is there", async () => {
    const switched = { kind: "restore", copyDate: copy.date, at: minutesAgo(5), generation: 4, from: [3] }
    const former = async (pointer: unknown, last: unknown = switched) => {
      put("generation.json", pointer)
      put("restore-state.json", { ...ended("r1", "restore", "done"), switched: last })
      return (await readRestore(state, now)).former
    }
    const pointer = { generation: 4, kind: "ordinary", roots: { a: "/Volumes/Private/x" }, previous: { generation: 3, roots: { a: "/Volumes/Private/y" } } }
    expect(await former(pointer)).toEqual({ kind: "restore", copyDate: copy.date, at: minutesAgo(5) })
    expect(await former(pointer, { ...switched, kind: "back", copyDate: null })).toEqual({ kind: "back", copyDate: null, at: minutesAgo(5) })
    expect(await former({ ...pointer, generation: 5 })).toBeNull()                                // another switch, or an update's own, came after
    expect(await former({ ...pointer, previous: { ...pointer.previous, generation: 5 } })).toBeNull()       // the store of a switch that was undone
    expect(await former({ ...pointer, previous: { ...pointer.previous, generation: 5 } }, { ...switched, from: [3, 5] })).not.toBeNull()    // the same library
    for (const from of [undefined, null, 3, ["3"], []]) expect(await former(pointer, { ...switched, from })).toBeNull()
    expect(await former({ ...pointer, previous: null })).toBeNull()
    expect(await former({ ...pointer, previous: [] })).toBeNull()
    expect(await former({ ...pointer, after_failed_update: true, previous: null })).toBeNull()
    expect(await former("{ half")).toBeNull()
    expect(await former(pointer, null)).toBeNull()
    expect(await former(pointer, { ...switched, kind: "update" })).toBeNull()
    expect(await former(pointer, { ...switched, generation: "4" })).toBeNull()
    expect(JSON.stringify(await readRestore(state, now))).not.toContain("/Volumes")
  })
})

describe("the routes of the restore", () => {
  it("answer this Mac alone: neither another site nor the owner's other devices", async () => {
    const ask = routes({ ALLOWED_HOST: "mac.example.ts.net" })
    expect(await ask("GET", "")).toMatchObject({ status: 200, body: { available: true, ...plain } })
    expect((await ask("GET", "")).headers.get("cache-control")).toBe("no-store")
    for (const host of ["mac.example.ts.net", "evil.example"]) {
      expect((await ask("GET", "", undefined, { host })).status).toBe(403)
      expect((await ask("POST", "/look", {}, { host })).status).toBe(403)
      expect((await ask("POST", "/start", { copy: copy.id }, { host })).status).toBe(403)
      expect((await ask("POST", "/back", {}, { host })).status).toBe(403)
    }
    expect((await ask("POST", "/start", { copy: copy.id }, { origin: "https://evil.example" })).status).toBe(403)
    expect(calls()).toEqual([])
  })

  it("take each press with its fixed words and give the program's id", async () => {
    const ask = routes()
    expect(await ask("POST", "/look", {})).toMatchObject({ status: 202, body: { id: "r1" } })
    expect(await ask("POST", "/start", { copy: copy.id })).toMatchObject({ status: 202, body: { id: "r1" } })
    expect(await ask("POST", "/back", {})).toMatchObject({ status: 202, body: { id: "r1" } })
    expect(calls()).toEqual([["copies"], ["restore", copy.id], ["back"]])
    expect(logged()).toEqual([{ action: "look", outcome: "asked" }, { action: "start", outcome: "asked" }, { action: "back", outcome: "asked" }]
      .map((line) => ({ ...line, reason: undefined })))
  })

  it("give the refusals of the program, busy as a conflict, and never a word it does not know", async () => {
    const ask = routes()
    for (const [path, body, line, status, reason] of [
      ["/start", { copy: copy.id }, { format: 1, refused: "graph_running" }, 422, "graph_running"],
      ["/start", { copy: copy.id }, { format: 1, refused: "copy_not_found" }, 422, "copy_not_found"],
      ["/start", { copy: copy.id }, { format: 1, refused: "busy" }, 409, "busy"],
      ["/look", {}, { format: 1, refused: "app_failed" }, 422, "app_failed"],
      ["/look", {}, { format: 1, refused: "insufficient_space" }, 422, "insufficient_space"],
      ["/back", {}, { format: 1, refused: "no_former_store" }, 422, "no_former_store"],
      ["/look", {}, { format: 1, refused: "no_former_store" }, 503, "unavailable"],           // not a code of that press
      ["/back", {}, { format: 1, refused: "copy_not_found" }, 503, "unavailable"],
      ["/start", { copy: copy.id }, { format: 1, refused: "/Users/somebody" }, 503, "unavailable"],
      ["/look", {}, { format: 1, id: "../up" }, 503, "unavailable"],
      ["/look", {}, "not json", 503, "unavailable"]
    ] as const) {
      tell("line", typeof line === "string" ? line : JSON.stringify(line))
      expect(await ask("POST", path, body)).toMatchObject({ status, body: { reason } })
    }
    expect(logged().map(({ outcome, reason }) => [outcome, reason]).slice(0, 3)).toEqual([["refused", "graph_running"], ["refused", "copy_not_found"], ["refused", "busy"]])
    expect(JSON.stringify(lines)).not.toContain("somebody")
  })

  it("take one press at a time, whichever of the three it is", async () => {
    const ask = routes()
    tell("seconds", "0.3")
    const both = await Promise.all([ask("POST", "/start", { copy: copy.id }), ask("POST", "/back", {}), ask("POST", "/look", {})])
    expect(both.map(({ status }) => status).sort()).toEqual([202, 409, 409])
    expect(calls()).toHaveLength(1)
    expect(logged()).toContainEqual({ action: "back", outcome: "refused", reason: "busy" })
  })

  it("refuse a body that is not theirs, an ID that is a path or an option, and start nothing where there is no updater", async () => {
    const ask = routes()
    for (const body of [{}, { copy: "" }, { copy: "../x" }, { copy: "--from" }, { copy: "-x" }, { copy: "a/b" }, { copy: "a b" }, { copy: "x".repeat(65) }, { copy: 5 }, { copy: copy.id, more: 1 }, "{", { copy: copy.id + "\n" }]) {
      expect(await ask("POST", "/start", body)).toMatchObject({ status: 400, body: { reason: "invalid_input" } })
    }
    expect((await ask("POST", "/look", { now: true })).status).toBe(400)
    expect((await ask("POST", "/back", { copy: copy.id })).status).toBe(400)
    expect((await ask("POST", "/back", "{}", { "content-type": "text/plain" })).status).toBe(415)
    expect((await ask("POST", "/back", "x".repeat(2000))).status).toBe(400)
    expect(calls()).toEqual([])
    put("setup.json", "{ half")
    for (const [path, body] of [["/look", {}], ["/start", { copy: copy.id }], ["/back", {}]] as const) {
      expect(await ask("POST", path, body)).toMatchObject({ status: 503, body: { reason: "unavailable" } })
    }
    expect((await ask("GET", "")).body).toMatchObject({ available: false })
    expect(calls()).toEqual([])
  })

  it("end the program's wait at no line", async () => {
    const ask = routes()
    tell("silent", "yes")
    expect(await ask("POST", "/look", {})).toMatchObject({ status: 503, body: { reason: "unavailable" } })
    expect(logged()).toEqual([{ action: "look", outcome: "unavailable", reason: "no_line" }])
  })
})
