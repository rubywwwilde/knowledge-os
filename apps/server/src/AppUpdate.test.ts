import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { ConfigProvider, Effect, Layer } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { TestClock } from "effect/testing"
import { execFileSync } from "node:child_process"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, utimesSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, expect } from "vitest"
import { AppUpdateRoutes, lookIsDue, readUpdate, UpdateSchedule } from "./AppUpdate.ts"

// The program's side is `apps/updater/release.py`. This stand-in keeps the contract of SPEC-360 in a folder like the real one: `setup.json` names
// it, `update.conf` is shell-quoted, and `updater.py` holds the text that says it knows the release commands.
const standIn = `# release.install(
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
assert sys.argv[1] == "release"
rest = sys.argv[2:]
cut = rest.index("--clone")
with open(os.path.join(here, "calls.log"), "a") as log:
    log.write(json.dumps([rest[:cut], rest[cut:]], ensure_ascii=False) + "\\n")
def held(name):
    try:
        return open(os.path.join(here, name)).read().strip()
    except OSError:
        return None
time.sleep(float(held("seconds") or 0))
default = {"format": 1, "checked": "2026-12-29T10:00:00.000Z", "ready": None} if rest[0] == "look" else {"format": 1, "id": "5f0c"}
open(os.path.join(here, "finished"), "w").write("yes")
print(held("line") or json.dumps(default), flush=True)
`

const a = "a".repeat(40)
const b = "b".repeat(40)
const c = "c".repeat(40)
const now = Date.parse("2026-12-29T12:00:00.000Z")
const minutesAgo = (minutes: number) => new Date(now - minutes * 60_000).toISOString()
const look = {
  format: 1, checkedAt: "2026-12-29T09:00:00.000Z", failed: null, installed: { commit: a, tag: "v1.0.2" },
  ready: { tag: "v1.0.3", commit: b, prerequisite: a, notes: "https://github.com/example/app/releases/tag/v1.0.3", minutes: 5, byHand: false }
}
const nothing = { pending: null, answer: null }

let root: string
let state: string
let commands: string
let dispose: (() => Promise<void>) | undefined
let lines: Array<Record<string, unknown>>
let write: typeof process.stderr.write
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "app-update-"))
  state = join(root, "state")
  commands = join(root, "папка it's with spaces", "commands")      // the quoting in update.conf has to hold spaces, an apostrophe and Cyrillic letters
  mkdirSync(join(state, "release"), { recursive: true })
  mkdirSync(commands, { recursive: true })
  tell("updater.py", standIn)
  const quote = (value: string) => `'${value.replaceAll("'", "'\\''")}'`
  tell("update.conf", ["KWIZ_CLONE", "KWIZ_STATE", "KWIZ_PLIST"].map((key) => `${key}=${quote(join(root, "диск it's " + key))}\n`).join("") + "KWIZ_PYTHON=/usr/bin/python3\n")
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
const journal = (id: string, value: unknown, at?: string) => {
  mkdirSync(join(state, "updates", id), { recursive: true })
  if (value !== undefined) put(join("updates", id, "journal.json"), value)
  if (at !== undefined) utimesSync(join(state, "updates", id, "journal.json"), new Date(at), new Date(at))
}
const steps = (...all: ReadonlyArray<readonly [string, string, string]>) => ({ state: all.at(-1)![1], history: all, checkout: b })
const calls = () => existsSync(join(commands, "calls.log")) ? readFileSync(join(commands, "calls.log"), "utf8").trim().split("\n").map((line) => JSON.parse(line) as [Array<string>, Array<string>]) : []
const logged = (block: string) => lines.filter((line) => line.block === block).map(({ cause, outcome, reason }) => ({ cause, outcome, reason }))
const until = async (holds: () => boolean) => { for (let turn = 0; turn < 500 && !holds(); turn++) await new Promise((resolve) => setTimeout(resolve, 10)) }

const routes = (config: Record<string, string> = {}) => {
  const web = HttpRouter.toWebHandler(AppUpdateRoutes.pipe(Layer.provide([
    ConfigProvider.layer(ConfigProvider.fromUnknown({ KWIZ_UPDATER_STATE: state, KWIZ_RELEASE_COMMIT: a, ...config })), HttpServer.layerServices, NodeServices.layer
  ])), { disableLogger: true })
  dispose = web.dispose
  return async (method: string, path: string, body?: unknown, headers: Record<string, string> = {}) => {
    const response = await web.handler(new Request("http://127.0.0.1/operations/update" + path, {
      method, headers: { host: "127.0.0.1:8100", ...(body === undefined ? {} : { "content-type": "application/json" }), ...headers },
      ...(body === undefined ? {} : { body: typeof body === "string" ? body : JSON.stringify(body) })
    }))
    const text = await response.text()
    return { status: response.status, body: text.startsWith("{") ? JSON.parse(text) : text, headers: response.headers }
  }
}

describe("what the page reads of the updates", () => {
  it("is plain without the state folder, without setup and with programs that do not know the release commands", async () => {
    const plain = { available: false, installed: null, checkedAt: null, failed: null, looking: false, ready: null, ...nothing }
    expect(await readUpdate("", a, now)).toEqual({ ...plain, reason: "not_set_up" })
    expect(await readUpdate(join(root, "nowhere"), a, now)).toEqual({ ...plain, reason: "not_set_up" })
    put("release/look.json", look)
    tell("updater.py", "print('older')")
    expect(await readUpdate(state, a, now)).toEqual({ ...plain, reason: "programs_old" })
  })

  it("offers a version only while its prerequisite is the installed commit, and knows the version that was just installed by it", async () => {
    put("release/look.json", look)
    expect(await readUpdate(state, a, now)).toEqual({
      available: true, reason: null, installed: { commit: a, version: "1.0.2" }, checkedAt: look.checkedAt, failed: null, looking: false,
      ready: { version: "1.0.3", commit: b, notes: look.ready.notes, minutes: 5, byHand: false }, ...nothing
    })
    expect(await readUpdate(state, b, now)).toMatchObject({ installed: { commit: b, version: "1.0.3" }, ready: null })
    expect(await readUpdate(state, c, now)).toMatchObject({ installed: { commit: c, version: null }, ready: null })
    // A server that was started without the launcher's word: the release that the last update has written.
    expect(await readUpdate(state, undefined, now)).toMatchObject({ installed: null, ready: null })
    put("release.json", { commit: a, manifest_digest: null })
    expect(await readUpdate(state, undefined, now)).toMatchObject({ installed: { commit: a, version: "1.0.2" }, ready: { version: "1.0.3" } })
  })

  it("reads every field of the look by itself, and none of a file that is missing, cut or strange", async () => {
    const bare = { available: true, installed: { commit: a, version: null }, checkedAt: null, failed: null, ready: null }
    expect(await readUpdate(state, a, now)).toMatchObject(bare)
    for (const text of [JSON.stringify(look).slice(0, 90), "", "[]", "null", "\"text\"", JSON.stringify({ ready: 5, installed: [], checkedAt: {}, failed: "Not a code" })]) {
      put("release/look.json", text)
      expect(await readUpdate(state, a, now)).toMatchObject(bare)
    }
    put("release/look.json", { ...look, checkedAt: 5, failed: "offline", installed: null, ready: { ...look.ready, notes: "javascript:alert(1)", minutes: "5", byHand: undefined } })
    expect(await readUpdate(state, a, now)).toMatchObject({ checkedAt: null, failed: "offline", ready: { version: "1.0.3", commit: b, notes: null, minutes: 15, byHand: true } })
    for (const ready of [{ ...look.ready, tag: "v1.0.3<b>" }, { ...look.ready, commit: "main" }, { ...look.ready, prerequisite: undefined }]) {
      put("release/look.json", { ...look, ready })
      expect(await readUpdate(state, a, now)).toMatchObject({ installed: { version: "1.0.2" }, checkedAt: look.checkedAt, ready: null })
    }
  })

  it("follows a request from the press to its end", async () => {
    const read = async () => { const { pending, answer } = await readUpdate(state, a, now); return { pending, answer } }
    expect(await read()).toEqual(nothing)
    put("update-request.json", { id: "r1", at: minutesAgo(9), commit: b })
    put("update-answer.json", { id: "r0", at: minutesAgo(600), reason: "graph_running" })        // of an earlier press
    expect(await read()).toEqual({ pending: { id: "r1", commit: b, taken: false }, answer: null })
    journal("r1", undefined)                                                                   // the programs are copied, no journal yet
    put("update-request.json", { id: "r1", at: minutesAgo(40), commit: b })
    expect(await read()).toEqual({ pending: { id: "r1", commit: b, taken: true }, answer: null })
    journal("r1", "{ \"state\": \"ins")
    expect(await read()).toMatchObject({ pending: { taken: true }, answer: null })
    journal("r1", steps(["", "verified", ""], ["verified", "installing", ""]))
    expect(await read()).toMatchObject({ pending: { taken: true }, answer: null })
    journal("r1", steps(["installing", "checking", ""], ["checking", "done", ""]))
    const done = { pending: null, answer: { id: "r1", commit: b, outcome: "done", reason: null } }
    expect(await read()).toEqual(done)
    rmSync(join(state, "update-request.json"))                                                 // the look has taken the request away
    expect(await read()).toEqual(done)
  })

  it("tells how each update has ended", async () => {
    put("update-request.json", { id: "r1", at: minutesAgo(3), commit: b })
    const answer = async (value: unknown) => { journal("r1", value); return (await readUpdate(state, a, now)).answer }
    expect(await answer(steps(["checking", "rolling_back", "check_failed"], ["rolling_back", "rolled_back", "check_failed"]))).toEqual({ id: "r1", commit: b, outcome: "returned", reason: "check_failed" })
    // Cut before the new code was put in place, and the request is taken away: the journal still names the version.
    rmSync(join(state, "update-request.json"))
    expect(await answer({ ...steps(["installing", "rolling_back", "interrupted"], ["rolling_back", "rolled_back", "interrupted"]), commit: b, checkout: undefined })).toEqual({ id: "r1", commit: b, outcome: "returned", reason: "interrupted" })
    put("update-request.json", { id: "r1", at: minutesAgo(3), commit: b })
    // The way back was cut and taken up again: the page says why the update was taken back, not that it was tried twice.
    expect(await answer(steps(["checking", "rolling_back", "check_failed"], ["rolling_back", "rolling_back", "retry"], ["rolling_back", "rolled_back", "retry"]))).toMatchObject({ outcome: "returned", reason: "check_failed" })
    expect(await answer(steps(["rolling_back", "rollback_failed", "restore_failed"]))).toMatchObject({ outcome: "stuck", reason: "restore_failed" })
    expect(await answer(steps(["verified", "abandoned", "clients_unknown"]))).toMatchObject({ outcome: "refused", reason: "clients_unknown" })
    expect(await answer({ ...steps(["quiesced", "snapshot", ""]), outcome: "snapshot_failed", snapshot_reason: "insufficient_space" })).toMatchObject({ outcome: "refused", reason: "insufficient_space" })
    expect(await answer({ state: "abandoned", history: "text" })).toMatchObject({ outcome: "refused", reason: null })
    expect(await answer(steps(["verified", "abandoned", "<b>words</b>"]))).toMatchObject({ outcome: "refused", reason: null })
  })

  it("tells of a refusal before the journal, and of a request that nothing has taken", async () => {
    put("update-request.json", { id: "r2", at: minutesAgo(1), commit: b })
    journal("r2", undefined)
    put("update-answer.json", { id: "r2", at: minutesAgo(0), reason: "originals_lost" })
    expect(await readUpdate(state, a, now)).toMatchObject({ pending: null, answer: { id: "r2", commit: b, outcome: "refused", reason: "originals_lost" } })
    put("update-request.json", { id: "r3", at: minutesAgo(11), commit: b })
    expect(await readUpdate(state, a, now)).toMatchObject({ pending: null, answer: { id: "r3", outcome: "refused", reason: "not_taken" } })
  })

  it("without a request gives the newer of the last journal and the last refusal, and makes no path of a strange id", async () => {
    journal("r4", steps(["checking", "done", ""]), minutesAgo(30))
    journal("r5", steps(["verified", "abandoned", "declined"]), minutesAgo(20))
    journal("not an id", steps(["checking", "done", ""]), minutesAgo(1))
    expect((await readUpdate(state, a, now)).answer).toMatchObject({ id: "r5", outcome: "refused", reason: "declined" })
    put("update-answer.json", { id: "r6", at: minutesAgo(10), reason: "graph_running" })
    expect((await readUpdate(state, a, now)).answer).toEqual({ id: "r6", commit: null, outcome: "refused", reason: "graph_running" })
    put("update-answer.json", { id: "r6", at: minutesAgo(25), reason: "graph_running" })
    expect((await readUpdate(state, a, now)).answer).toMatchObject({ id: "r5" })
    // An update started by hand is under way: it is nobody's press on a page.
    journal("r7", steps(["", "verified", ""]), minutesAgo(1))
    expect(await readUpdate(state, a, now)).toMatchObject({ pending: null, answer: { id: "r6" } })
    put("elsewhere.json", steps(["checking", "done", ""]))
    put("update-request.json", { id: "../..", at: minutesAgo(1), commit: b })
    put("update-answer.json", { id: "../../x", at: minutesAgo(0), reason: "busy" })
    expect(await readUpdate(state, a, now)).toMatchObject(nothing)
  })
})

describe("the routes of the updates", () => {
  it("answer this Mac alone: neither another site nor the owner's other devices", async () => {
    const ask = routes({ ALLOWED_HOST: "mac.example.ts.net" })
    expect(await ask("GET", "")).toMatchObject({ status: 200, body: { available: true, installed: { commit: a } } })
    expect((await ask("GET", "")).headers.get("cache-control")).toBe("no-store")
    for (const host of ["mac.example.ts.net", "evil.example"]) {
      expect((await ask("GET", "", undefined, { host })).status).toBe(403)
      expect((await ask("POST", "/install", { commit: b }, { host })).status).toBe(403)
    }
    expect((await ask("POST", "/look", {}, { origin: "https://evil.example" })).status).toBe(403)
    expect(calls()).toEqual([])
  })

  it("begin one look for a press and say while it is at work", async () => {
    const ask = routes()
    tell("seconds", "0.5")
    expect((await ask("POST", "/look", {})).status).toBe(202)
    expect((await ask("GET", "")).body.looking).toBe(true)
    expect(await ask("POST", "/look", {})).toMatchObject({ status: 409, body: { reason: "busy" } })
    await until(() => logged("UPDATE_LOOKED").length === 2)
    expect((await ask("GET", "")).body.looking).toBe(false)
    expect(calls()).toEqual([[["look"], ["KWIZ_CLONE", "KWIZ_STATE", "KWIZ_PLIST"].flatMap((key) => [`--${key.slice(5).toLowerCase()}`, join(root, "диск it's " + key)])]])
    expect(logged("UPDATE_LOOKED")).toEqual([{ cause: "press", outcome: "refused", reason: "busy" }, { cause: "press", outcome: "none", reason: undefined }])
  })

  it("log how a look has ended, and never an unknown word of the program", async () => {
    const ask = routes()
    tell("seconds", "0")
    for (const line of [{ format: 1, checked: "x", ready: "v1.0.3" }, { format: 1, refused: "offline" }, { format: 1, refused: "/Users/somebody" }, "not json"]) {
      const before = lines.length
      tell("line", JSON.stringify(line))
      expect((await ask("POST", "/look", {})).status).toBe(202)
      await until(() => lines.length > before)
    }
    expect(logged("UPDATE_LOOKED").map(({ outcome, reason }) => [outcome, reason])).toEqual([["ready", undefined], ["refused", "offline"], ["unavailable", "no_line"], ["unavailable", "no_line"]])
  })

  it("take a press for the version it names and give the program's answer", async () => {
    const ask = routes()
    expect(await ask("POST", "/install", { commit: b })).toMatchObject({ status: 202, body: { id: "5f0c" } })
    expect(calls().map(([words]) => words)).toEqual([["install", b]])
    for (const [line, status, reason] of [
      [{ format: 1, refused: "graph_running" }, 422, "graph_running"], [{ format: 1, refused: "busy" }, 409, "busy"],
      [{ format: 1, refused: "something new" }, 503, "unavailable"], [{ format: 1, id: "../up" }, 503, "unavailable"]
    ] as const) {
      tell("line", JSON.stringify(line))
      expect(await ask("POST", "/install", { commit: b })).toMatchObject({ status, body: { reason } })
    }
    expect(logged("UPDATE_ASKED").map(({ outcome, reason }) => [outcome, reason])).toEqual([
      ["asked", undefined], ["refused", "graph_running"], ["refused", "busy"], ["unavailable", "no_line"], ["unavailable", "no_line"]])
  })

  it("take one press at a time, and none while an update is under way", async () => {
    const ask = routes()
    tell("seconds", "0.3")
    const both = await Promise.all([ask("POST", "/install", { commit: b }), ask("POST", "/install", { commit: b })])
    expect(both.map(({ status }) => status).sort()).toEqual([202, 409])
    put("intake-paused", "")
    expect((await ask("POST", "/install", { commit: b })).status).toBe(409)
    expect((await ask("POST", "/look", {})).status).toBe(409)
    expect(calls()).toHaveLength(1)
  })

  it("refuse a body that is not theirs, and start nothing where there is no updater", async () => {
    const ask = routes()
    for (const body of [{}, { commit: "main" }, { commit: b.toUpperCase() }, { commit: b, more: 1 }, "{", { commit: "b".repeat(2000) }]) {
      expect(await ask("POST", "/install", body)).toMatchObject({ status: 400, body: { reason: "invalid_input" } })
    }
    expect((await ask("POST", "/look", { now: true })).status).toBe(400)
    expect((await ask("POST", "/look", "{}", { "content-type": "text/plain" })).status).toBe(415)
    put("setup.json", "{ half")
    expect(await ask("POST", "/look", {})).toMatchObject({ status: 503, body: { reason: "unavailable" } })
    expect(await ask("POST", "/install", { commit: b })).toMatchObject({ status: 503, body: { reason: "unavailable" } })
    expect((await ask("GET", "")).body).toMatchObject({ available: false, looking: false })
    expect(calls()).toEqual([])
  })
})

describe("the look of the day", () => {
  it("is due when the last one is a day old, also for a server that is started again and again", async () => {
    const lookedAt = (value: unknown, made: string) => { put("release/look.json", value); utimesSync(join(state, "release", "look.json"), new Date(made), new Date(made)) }
    expect(await lookIsDue(state, now)).toBe(true)                                               // never looked
    lookedAt({ ...look, checkedAt: minutesAgo(23 * 60) }, minutesAgo(23 * 60))
    expect(await lookIsDue(state, now)).toBe(false)
    lookedAt({ ...look, checkedAt: minutesAgo(24 * 60) }, minutesAgo(24 * 60))
    expect(await lookIsDue(state, now)).toBe(true)
    lookedAt({ ...look, checkedAt: minutesAgo(3000), failed: "offline" }, minutesAgo(20))         // it did not reach GitHub
    expect(await lookIsDue(state, now)).toBe(false)
    lookedAt({ ...look, checkedAt: minutesAgo(3000), failed: "offline" }, minutesAgo(60))
    expect(await lookIsDue(state, now)).toBe(true)
    lookedAt({ ...look, checkedAt: minutesAgo(3000), failed: "github" }, minutesAgo(60))          // it did
    expect(await lookIsDue(state, now)).toBe(false)
    lookedAt({ ...look, checkedAt: "2031-01-01T00:00:00.000Z" }, "2031-01-01T00:00:00.000Z")      // the clock was wrong
    expect(await lookIsDue(state, now)).toBe(true)
    lookedAt("{ half", minutesAgo(3000))
    expect(await lookIsDue(state, now)).toBe(true)
  })

  it("is not made where it was switched off, during an update and without an updater", async () => {
    put("ops.json", { look_for_updates: false })
    expect(await lookIsDue(state, now)).toBe(false)
    put("ops.json", { look_for_updates: true })
    expect(await lookIsDue(state, now)).toBe(true)
    put("intake-paused", "")
    expect(await lookIsDue(state, now)).toBe(false)
    rmSync(join(state, "intake-paused"))
    tell("updater.py", "print('older')")
    expect(await lookIsDue(state, now)).toBe(false)
  })

  const schedule = (stateDir: string) => UpdateSchedule.pipe(Layer.provide(ConfigProvider.layer(ConfigProvider.fromUnknown({ KWIZ_UPDATER_STATE: stateDir }))))
  const real = (ms: number) => Effect.promise(() => new Promise((resolve) => setTimeout(resolve, ms)))
  it.effect("comes two minutes after the start and then once a day", () => Effect.gen(function*() {
    yield* TestClock.setTime(now)
    yield* Effect.gen(function*() {
      yield* TestClock.adjust("119 seconds")
      yield* real(50)
      assert.deepStrictEqual(calls(), [])
      yield* TestClock.adjust("1 second")
      yield* Effect.promise(() => until(() => logged("UPDATE_LOOKED").length === 1))
      assert.deepStrictEqual(logged("UPDATE_LOOKED"), [{ cause: "schedule", outcome: "none", reason: undefined }])
      put("release/look.json", { ...look, checkedAt: minutesAgo(-2) })
      utimesSync(join(state, "release", "look.json"), now / 1000, now / 1000)
      for (let hour = 0; hour < 23; hour++) { yield* TestClock.adjust("1 hour"); yield* real(5) }
      assert.strictEqual(calls().length, 1)
      yield* TestClock.adjust("1 hour")
      yield* Effect.promise(() => until(() => logged("UPDATE_LOOKED").length === 2))
      assert.strictEqual(calls().length, 2)
    }).pipe(Effect.provide(schedule(state)))
  }))
  it.effect("never comes for a server without an updater", () => Effect.gen(function*() {
    yield* TestClock.adjust("3 days")
    yield* real(50)
    assert.deepStrictEqual([calls(), lines], [[], []])
  }).pipe(Effect.provide(schedule(""))))

  it("goes on by itself when the server ends, which does not wait for it", async () => {
    tell("seconds", "1.5")
    const program = `import { runProgram } from ${JSON.stringify(new URL("./UpdaterProgram.ts", import.meta.url).href)}
      void runProgram(${JSON.stringify(commands)}, ["release", "look"], 60_000, true)`
    execFileSync(process.execPath, ["--input-type=module", "-e", program], { stdio: "pipe" })
    expect(existsSync(join(commands, "finished"))).toBe(false)
    await until(() => existsSync(join(commands, "finished")))
    expect(existsSync(join(commands, "finished"))).toBe(true)
  })
})
