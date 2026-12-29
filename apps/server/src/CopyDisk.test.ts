import { NodeServices } from "@effect/platform-node"
import { ConfigProvider, Layer } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { execFileSync, spawn } from "node:child_process"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { CopyDiskRoutes, readCopies } from "./CopyDisk.ts"
import { CurrentWorkspace } from "./Workspace.ts"

// The program's side is another agent's. This stand-in keeps the contract of SPEC-359 in a folder like the real one: `setup.json` names it,
// `update.conf` is shell-quoted as `write_command_folder` writes it, and `updater.py` holds the text that says it knows the disk commands.
const standIn = `# care.disk_list(
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
# updater.py disk <command> [words] --clone C --state S --plist P: the words are what the page asked, the rest is update.conf's
assert sys.argv[1] == "disk"
rest = sys.argv[2:]
cut = rest.index("--clone")
args, options = rest[:cut], rest[cut:]
with open(os.path.join(here, "calls.log"), "a") as log:
    log.write(json.dumps(args, ensure_ascii=False) + "\\n")
    log.write(json.dumps(options, ensure_ascii=False) + "\\n")
if os.path.exists(os.path.join(here, "slow")):
    time.sleep(0.6)
if args[0] == "list":
    print(os.environ.get("LIST_LINE") or open(os.path.join(here, "list.json")).read())
elif os.path.exists(os.path.join(here, "refuse")):
    print(json.dumps({"format": 1, "refused": open(os.path.join(here, "refuse")).read().strip()}))
    sys.exit(1)
elif os.path.exists(os.path.join(here, "garbage")):
    print("not json")
else:
    print(json.dumps({"format": 1, "id": "0123456789abcdef0123456789abcdef"}), flush=True)
    time.sleep(1.0)
    open(os.path.join(here, "finished"), "w").write("yes")
`

const disk = { uuid: "5D2B1E7A-0C4F-4C57-9F3A-6B1C2D3E4F50", name: "Резерв", free: 500_000_000_000, encrypted: true }
let root: string
let state: string
let commands: string
const conf = (key: string) => join(root, "диск it's " + key)      // spaces, an apostrophe and Cyrillic letters, as update.conf has to quote them
let dispose: (() => Promise<void>) | undefined
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "copy-disk-"))
  state = join(root, "state")
  commands = join(root, "папка команд with spaces", "commands")     // the quoting in update.conf has to hold spaces and Cyrillic letters
  mkdirSync(state, { recursive: true })
  mkdirSync(commands, { recursive: true })
  writeFileSync(join(commands, "updater.py"), standIn)
  writeFileSync(join(commands, "list.json"), JSON.stringify({ format: 1, disks: [disk] }))
  const quote = (value: string) => `'${value.replaceAll("'", "'\\''")}'`
  writeFileSync(join(commands, "update.conf"), ["KWIZ_CLONE", "KWIZ_STATE", "KWIZ_PLIST", "KWIZ_PACKAGE"].map((key) => `${key}=${quote(conf(key))}\n`).join("") + "KWIZ_PYTHON=/usr/bin/python3\n")
  writeFileSync(join(state, "setup.json"), JSON.stringify({ commands }))
})
afterEach(async () => {
  await dispose?.()
  dispose = undefined
  rmSync(root, { recursive: true, force: true })
})

const routes = (stateDir = state) => {
  const web = HttpRouter.toWebHandler(CopyDiskRoutes.pipe(Layer.provide([
    Layer.succeed(CurrentWorkspace, { id: "ws-copies", env: {}, dataDir: root } as any),
    ConfigProvider.layer(ConfigProvider.fromUnknown({ KWIZ_UPDATER_STATE: stateDir })),
    HttpServer.layerServices, NodeServices.layer
  ])), { disableLogger: true })
  dispose = async () => { await web.dispose() }
  return (method: string, path: string, body?: unknown, type = "application/json", more: Record<string, string> = {}) => web.handler(new Request("http://127.0.0.1" + path, {
    method, headers: { host: "127.0.0.1:8100", ...(body === undefined ? {} : { "content-type": type }), ...more },
    ...(body === undefined ? {} : { body: typeof body === "string" ? body : JSON.stringify(body) })
  }))
}
const logged = () => existsSync(join(commands, "calls.log")) ? readFileSync(join(commands, "calls.log"), "utf8").trim().split("\n").map((line) => JSON.parse(line) as Array<string>) : []
const calls = () => logged().filter((_, index) => index % 2 === 0)
const options = () => logged().filter((_, index) => index % 2 === 1)
const put = (name: string, value: unknown) => writeFileSync(join(state, name), typeof value === "string" ? value : JSON.stringify(value))
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))
/** Holds a lock of the state folder in a program of its own, as a look and a copy do. Gives what kills that program. */
const holds = async (name: string) => {
  const program = spawn("/usr/bin/python3", ["-c", "import fcntl, sys\nlock = open(sys.argv[1], 'a')\nfcntl.flock(lock, fcntl.LOCK_EX)\nprint(flush=True)\nsys.stdin.read()", join(state, name)])
  await new Promise((resolve) => program.stdout.once("data", resolve))
  return () => new Promise((resolve) => { program.once("close", resolve); program.kill("SIGKILL") })
}

describe("what the page reads of the copies", () => {
  it("is plain without the state folder, without setup, and with programs that do not know the disk commands", async () => {
    expect(await readCopies(undefined)).toEqual({ available: false, reason: "not_set_up", chosen: null, pending: null, answer: null })
    expect(await readCopies(join(root, "nowhere"))).toMatchObject({ available: false, reason: "not_set_up" })
    writeFileSync(join(commands, "updater.py"), "print('older')")
    expect(await readCopies(state)).toMatchObject({ available: false, reason: "programs_old" })
    put("setup.json", "{ half")
    expect(await readCopies(state)).toMatchObject({ available: false, reason: "not_set_up" })
  })

  it("tells a chosen disk, a wish that nothing has taken, one that is taken and an answer; a missing, half-old or unreadable file says nothing", async () => {
    expect(await readCopies(state)).toEqual({ available: true, reason: null, chosen: null, pending: null, answer: null })
    put("care-own.json", { disk: { uuid: disk.uuid, name: "Резерв", ready: true }, answer: { id: "a1", cause: "disk_away", reason: null, copied: false, since: "x" } })
    put("care-request.json", { id: "r1", at: "2026-12-29T10:00:00.000Z", disk: { uuid: "never shown" } })
    const first = await readCopies(state)
    expect(first).toMatchObject({ chosen: { name: "Резерв", ready: true }, pending: { id: "r1", at: "2026-12-29T10:00:00.000Z", taken: false },
      answer: { id: "a1", copied: false, interrupted: false } })
    expect(first.answer).not.toHaveProperty("cause")              // why there is no copy is in the health, and in one place only
    expect(JSON.stringify(first)).not.toContain(disk.uuid)
    put("care-request.json", "")                                  // taken: only `asked` is left
    put("care-own.json", { disk: { uuid: disk.uuid, name: "Резерв", ready: false }, asked: { id: "r2", at: "2026-12-29T10:01:00.000Z" } })
    const end = await holds("care.lock")
    expect(await readCopies(state)).toMatchObject({ chosen: { ready: false }, pending: { id: "r2", taken: true }, answer: null })
    await end()
    put("care-own.json", "{ \"disk\": { \"uuid\": \"x\", \"na")      // cut in the middle
    expect(await readCopies(state)).toMatchObject({ available: true, chosen: null, pending: null, answer: null })
    put("care-own.json", { disk: { name: "no uuid" }, asked: "text", answer: { id: 5 } })
    expect(await readCopies(state)).toMatchObject({ chosen: null, pending: null, answer: null })
  })

  it("tells of an interrupted copy that a look has answered for while the health has no cause and no copy was made since", async () => {
    const answered = { id: "r1", cause: "copy_failed", reason: "interrupted", since: "2026-12-29T10:41:03.000Z", copied: false }
    put("care-own.json", { disk: { uuid: disk.uuid, name: "Резерв", ready: true }, answer: answered })
    put("last-copy.json", { finished: "2026-12-29T10:38:00.000Z" })
    put("care.json", { cause: null })                             // the last copy is new, so none is due
    expect((await readCopies(state)).answer).toEqual({ id: "r1", copied: false, interrupted: true })
    put("care.json", { cause: "disk_away" })                      // a later look has found what holds the next copy back
    expect((await readCopies(state)).answer).toEqual({ id: "r1", copied: false, interrupted: false })
    put("care.json", { cause: null })
    put("last-copy.json", { finished: "2026-12-29T11:41:00.000Z" })
    expect((await readCopies(state)).answer).toEqual({ id: "r1", copied: false, interrupted: false })
  })

  // Only macOS gives a lock with open(2), and only there is an updater.
  it.skipIf(process.platform !== "darwin")("answers for a look that was killed, and not while its copy is still at work", async () => {
    const at = "2026-12-29T10:01:00.000Z"
    const own = { disk: { uuid: disk.uuid, name: "Резерв", ready: false }, asked: { id: "r2", at }, answer: { id: "r1", cause: "disk_away", reason: null, copied: false } }
    const interrupted = { id: "r2", copied: false, interrupted: true }
    put("care-own.json", own)
    put("last-copy.json", { finished: "2026-12-29T09:00:00.000Z" })
    const look = await holds("care.lock")
    const copy = await holds("updater.lock")
    expect(await readCopies(state)).toMatchObject({ pending: { id: "r2", taken: true }, answer: { id: "r1" } })
    await look()
    expect(await readCopies(state)).toMatchObject({ pending: { id: "r2", taken: true }, answer: { id: "r1" } })
    await copy()
    expect(await readCopies(state)).toMatchObject({ chosen: { ready: false }, pending: null, answer: interrupted })
    put("last-copy.json", { finished: "2026-12-29T10:30:00.000Z" })                 // its copy came to its end
    put("care-own.json", { ...own, closing: "2026-12-29T10:02:00.000Z" })
    expect(await readCopies(state)).toMatchObject({ chosen: { ready: true }, pending: null, answer: { id: "r2", copied: true, interrupted: false } })
    put("care-own.json", { ...own, disk: { ...own.disk, new: true } })              // that was a copy on the former disk
    expect(await readCopies(state)).toMatchObject({ chosen: { ready: false }, answer: interrupted })
    put("care-own.json", own)                                                       // that look had not closed the app: it is an update's copy in the former folder
    expect(await readCopies(state)).toMatchObject({ chosen: { ready: false }, answer: interrupted })
    put("care-own.json", { ...own, disk: { ...own.disk, ready: true } })            // and here the former folder is on the chosen disk
    expect(await readCopies(state)).toMatchObject({ chosen: { ready: true }, answer: { id: "r2", copied: true } })
    put("care-request.json", { id: "r3", at: "2026-12-29T11:00:00.000Z" })
    expect(await readCopies(state)).toMatchObject({ pending: { id: "r3", taken: false } })
    await (await holds("care.lock"))()                                              // the server has let go of both locks
    await (await holds("updater.lock"))()
  })

  it("never misses a wish that a look takes between the two files", async () => {
    execFileSync("mkfifo", [join(state, "care-request.json")])                      // it is read when this test writes into it, and not before
    put("care-own.json", { answer: { id: "r1", cause: null, reason: null, copied: true } })
    const end = await holds("care.lock")
    const reading = readCopies(state)
    await wait(300)
    put("care-own.json", { asked: { id: "r2", at: "2026-12-29T10:01:00.000Z" }, answer: { id: "r1", cause: null, reason: null, copied: true } })
    await writeFile(join(state, "care-request.json"), "")
    expect(await reading).toMatchObject({ pending: { id: "r2", taken: true } })
    await end()
  })

  it("answers GET /operations/copies at once and starts no program", async () => {
    const call = routes()
    const response = await call("GET", "/operations/copies")
    expect(response.status).toBe(200)
    expect(response.headers.get("cache-control")).toBe("no-store")
    expect(await response.json()).toMatchObject({ available: true })
    expect(calls()).toEqual([])
  })
})

describe("the routes", () => {
  it("lists the disks through the program, a path with spaces and Cyrillic letters included", async () => {
    const call = routes()
    const response = await call("GET", "/operations/copies/disks")
    expect(response.status).toBe(200)
    expect(await response.json()).toEqual({ disks: [disk] })
    expect(calls()).toEqual([["list"]])
    // the paths of update.conf came through whole, spaces and Cyrillic letters included
    expect(options()).toEqual([["--clone", conf("KWIZ_CLONE"), "--state", conf("KWIZ_STATE"), "--plist", conf("KWIZ_PLIST")]])
  })

  it("says unavailable when the program prints no good line or the install has no programs for it", async () => {
    writeFileSync(join(commands, "list.json"), "not json")
    const call = routes()
    expect((await call("GET", "/operations/copies/disks")).status).toBe(503)
    writeFileSync(join(commands, "list.json"), JSON.stringify({ format: 1, disks: [{ uuid: "x" }] }))
    const answer = await call("GET", "/operations/copies/disks")
    expect(answer.status).toBe(503)
    expect(await answer.json()).toEqual({ reason: "unavailable" })
    rmSync(join(state, "setup.json"))
    expect((await call("GET", "/operations/copies/disks")).status).toBe(503)
    expect((await call("POST", "/operations/copies/now", {})).status).toBe(503)
  })

  it("passes the UUID of a disk as an argument and answers 202 with the request, while the program goes on by itself", async () => {
    const call = routes()
    const response = await call("POST", "/operations/copies/disk", { uuid: disk.uuid, unencrypted: true })
    expect(response.status).toBe(202)
    expect(await response.json()).toEqual({ id: "0123456789abcdef0123456789abcdef" })
    expect(calls()).toEqual([["choose", disk.uuid, "--unencrypted"]])
    expect(existsSync(join(commands, "finished"))).toBe(false)     // the server did not wait for the program's end
    await wait(1800)
    expect(existsSync(join(commands, "finished"))).toBe(true)      // and did not end it
  })

  it("starts a copy with `copy` and without the flag for an encrypted disk", async () => {
    const call = routes()
    expect((await call("POST", "/operations/copies/now", {})).status).toBe(202)
    expect((await call("POST", "/operations/copies/disk", { uuid: disk.uuid, unencrypted: false })).status).toBe(202)
    expect(calls()).toEqual([["copy"], ["choose", disk.uuid]])
  })

  it("refuses with the program's code, and a code it does not know is no answer", async () => {
    const call = routes()
    writeFileSync(join(commands, "refuse"), "disk_not_encrypted")
    const refused = await call("POST", "/operations/copies/disk", { uuid: disk.uuid, unencrypted: false })
    expect(refused.status).toBe(422)
    expect(await refused.json()).toEqual({ reason: "disk_not_encrypted" })
    writeFileSync(join(commands, "refuse"), "see /Users/someone/secret")
    const odd = await call("POST", "/operations/copies/now", {})
    expect(odd.status).toBe(503)
    expect(JSON.stringify(await odd.json())).not.toContain("secret")
    writeFileSync(join(commands, "refuse"), "disk_not_found")
    rmSync(join(commands, "refuse"))
    writeFileSync(join(commands, "garbage"), "")
    expect((await call("POST", "/operations/copies/now", {})).status).toBe(503)
  })

  it("never lets a value of the request into the shell: a UUID is checked first, and anything else changes nothing", async () => {
    const call = routes()
    const mark = join(root, "injected")
    for (const uuid of [`${disk.uuid}; touch ${mark}`, "$(touch " + mark + ")", "../../x", disk.uuid.slice(1), "--unencrypted", ""]) {
      expect((await call("POST", "/operations/copies/disk", { uuid, unencrypted: false })).status).toBe(400)
    }
    expect((await call("POST", "/operations/copies/disk", { uuid: disk.uuid })).status).toBe(400)
    expect((await call("POST", "/operations/copies/disk", { uuid: disk.uuid, unencrypted: false, path: "/x" })).status).toBe(400)
    expect((await call("POST", "/operations/copies/disk", { uuid: disk.uuid, unencrypted: "yes" })).status).toBe(400)
    expect((await call("POST", "/operations/copies/now", { extra: 1 })).status).toBe(400)
    expect((await call("POST", "/operations/copies/now", "{ no")).status).toBe(400)
    expect((await call("POST", "/operations/copies/now", { pad: "x".repeat(2000) })).status).toBe(400)
    expect((await call("POST", "/operations/copies/now", {}, "text/plain")).status).toBe(415)
    expect(existsSync(mark)).toBe(false)
    expect(calls()).toEqual([])
  })

  it("takes one of two presses that arrive together", async () => {
    writeFileSync(join(commands, "slow"), "")
    const call = routes()
    const both = await Promise.all([call("POST", "/operations/copies/now", {}), call("POST", "/operations/copies/now", {})])
    expect(both.map((answer) => answer.status).sort()).toEqual([202, 409])
  })
  it("answers 409 busy to a second press while one is being taken", async () => {
    writeFileSync(join(commands, "slow"), "")
    const call = routes()
    const first = call("POST", "/operations/copies/now", {})
    await wait(150)
    const second = await call("POST", "/operations/copies/now", {})
    expect(second.status).toBe(409)
    expect(await second.json()).toEqual({ reason: "busy" })
    expect((await first).status).toBe(202)
    expect(calls()).toHaveLength(1)
    await wait(1800)
    expect((await call("POST", "/operations/copies/now", {})).status).toBe(202)      // free again
  })

  it("refuses a page of another origin and logs neither the name nor the UUID of a disk", async () => {
    const call = routes()
    const other = await call("POST", "/operations/copies/now", {}, "application/json", { origin: "https://example.com" })
    expect(other.status).toBe(403)
    expect(calls()).toEqual([])
    const lines: Array<string> = []
    const write = process.stderr.write.bind(process.stderr)
    process.stderr.write = ((chunk: string | Uint8Array) => { lines.push(String(chunk)); return true }) as typeof process.stderr.write
    try {
      await call("GET", "/operations/copies/disks")
      expect((await call("POST", "/operations/copies/disk", { uuid: disk.uuid, unencrypted: false })).status).toBe(202)
    } finally {
      process.stderr.write = write
    }
    const asked = lines.flatMap((line) => line.split("\n")).filter((line) => line.includes("COPY_ASKED")).map((line) => JSON.parse(line))
    expect(asked).toHaveLength(1)
    expect(asked[0]).toMatchObject({ action: "choose", outcome: "asked" })
    expect(lines.join("")).not.toContain(disk.uuid)
    expect(lines.join("")).not.toContain("Резерв")
  })
})
