// The disk for the daily copies, chosen on the Models page (SPEC-359): `GET /operations/copies` (what the state folder says, no program started),
// `GET /operations/copies/disks`, `POST /operations/copies/disk` with `{uuid, unencrypted}` and `POST /operations/copies/now` with `{}`.
// Neither the server nor the page touches the disk. The updater's program (`updater.py disk list|choose|copy`) lists the disks and writes the
// wish down, and the agent `<label>.backup` does the rest. The program is found through `setup.json` → `commands` and that folder's `update.conf`.
// Under `LocalOnly.layer`, with the body rules of OperationsRoutes.ts. Disk names go only to these routes: never to the status, a diagnostic or the log.
import { Config, Effect, Layer, Schema, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { spawn } from "node:child_process"
import { randomUUID } from "node:crypto"
import { constants } from "node:fs"
import { type FileHandle, open, readFile } from "node:fs/promises"
import { isAbsolute, join } from "node:path"
import * as LocalOnly from "./LocalOnly.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { CurrentWorkspace } from "./Workspace.ts"

const maxBody = 1024
const maxState = 64 * 1024
const listWaitMs = 20_000
const takeWaitMs = 20_000
const maxLine = 64 * 1024
/** The text of the updater's `disk` commands that a program must have to answer these routes: an update that was cut can have gone back to a version that has not. */
const programMark = "care.disk_list("

const DiskUuid = Schema.String.check(Schema.isPattern(/^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$/))
const Choose = Schema.Struct({ uuid: DiskUuid, unencrypted: Schema.Boolean })
const Nothing = Schema.Record(Schema.String, Schema.Never)
const decodeJson = Schema.decodeUnknownEffect(Schema.fromJsonString(Schema.Unknown))

// What the program may refuse with: the codes of SPEC-359.
const refusals = ["disk_not_found", "disk_not_encrypted", "disk_not_chosen", "not_set_up", "pointer_unreadable", "launch_label_unknown", "app_failed"] as const
const Refusal = Schema.Literals(refusals)

// ---- What the state folder says -------------------------------------------------------------------------------------------------------------
// The files are written by another program, each replaced as a whole. One that is missing, half old or unreadable says nothing, and every
// field is read by itself, so that the rest of the answer stays.
const RequestId = Schema.String.check(Schema.isPattern(/^[0-9A-Za-z-]{1,64}$/))
const Moment = Schema.String.check(Schema.isPattern(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?Z$/))
const Asked = Schema.Struct({ id: RequestId, at: Moment })
const Answer = Schema.Struct({ id: RequestId, copied: Schema.Boolean, reason: Schema.optionalKey(Schema.Unknown), since: Schema.optionalKey(Schema.Unknown) })
const Untroubled = Schema.Struct({ cause: Schema.Null })
const Chosen = Schema.Struct({ name: Schema.optionalKey(Schema.String), ready: Schema.optionalKey(Schema.Boolean), new: Schema.optionalKey(Schema.Boolean) })
const LastCopy = Schema.Struct({ finished: Moment })
const Setup = Schema.Struct({ commands: Schema.String })
const decodeAsked = Schema.decodeUnknownOption(Asked)
const decodeAnswer = Schema.decodeUnknownOption(Answer)
const decodeChosen = Schema.decodeUnknownOption(Chosen)
const decodeSetup = Schema.decodeUnknownOption(Setup)
const decodeLastCopy = Schema.decodeUnknownOption(LastCopy)
const decodeMoment = Schema.decodeUnknownOption(Moment)
const Fields = Schema.Struct({ disk: Schema.optionalKey(Schema.Unknown), asked: Schema.optionalKey(Schema.Unknown), answer: Schema.optionalKey(Schema.Unknown),
  closing: Schema.optionalKey(Schema.Unknown) })
const decodeFields = Schema.decodeUnknownOption(Fields)
const Held = Schema.Struct({ uuid: Schema.String.check(Schema.isNonEmpty()) })
const decodeHeld = Schema.decodeUnknownOption(Held, { onExcessProperty: "ignore" })

/** The JSON of a small file, or undefined for one that is missing, too big or not JSON. */
const readState = async (path: string): Promise<unknown> => {
  try {
    const text = await readFile(path, "utf8")
    return text.length > maxState ? undefined : JSON.parse(text)
  } catch { return undefined }
}

/** The small folder of the commands when this install has a program that knows the disk commands; else why not. */
const findCommands = async (stateDir: string): Promise<{ readonly folder: string } | { readonly reason: "not_set_up" | "programs_old" }> => {
  const setup = decodeSetup(await readState(join(stateDir, "setup.json")))
  if (setup._tag === "None" || !isAbsolute(setup.value.commands)) return { reason: "not_set_up" }
  const folder = setup.value.commands
  const [conf, program] = await Promise.all([readFile(join(folder, "update.conf")).then(() => true, () => false), readFile(join(folder, "updater.py"), "utf8").catch(() => undefined)])
  if (!conf || program === undefined) return { reason: "not_set_up" }
  return program.includes(programMark) ? { folder } : { reason: "programs_old" }
}

/** What `care-own.json` holds of the copies. */
const partsOf = (own: unknown) => {
  const fields = decodeFields(own)
  const part = fields._tag === "Some" ? fields.value : {}
  // A disk without a UUID could be any disk of that name: it counts as not chosen, as the program counts it.
  const held = part.disk === undefined ? undefined : decodeHeld(part.disk)
  const chosen = held?._tag === "Some" ? decodeChosen(part.disk) : undefined
  const asked = part.asked === undefined ? undefined : decodeAsked(part.asked)
  const answer = part.answer === undefined ? undefined : decodeAnswer(part.answer)
  const closing = decodeMoment(part.closing)
  return { chosen: chosen?._tag === "Some" ? chosen.value : undefined, asked: asked?._tag === "Some" ? asked.value : undefined,
    answer: answer?._tag === "Some" ? answer.value : undefined, closing: closing._tag === "Some" ? closing.value : undefined }
}

// macOS takes a lock with open(2) itself, the same as flock(2), for which Node has no call: O_SHLOCK, and with O_NONBLOCK an error at once
// when a program holds it. Elsewhere there is no such flag, and no updater either.
const openLocked = process.platform === "darwin" ? constants.O_RDONLY | constants.O_NONBLOCK | 0x10 : undefined

/** What `read` gives while no look and no copy is at work, and undefined when one is or when that can't be told. The system drops their locks
 * when they end, also when they are killed. Both programs try again for half a second, so this instant stops neither. The look's lock is taken
 * first and let go last: a look reads the other one without a second try. */
const whileNobodyLooks = async <A>(stateDir: string, read: () => Promise<A>): Promise<A | undefined> => {
  if (openLocked === undefined) return undefined
  const handles: Array<FileHandle> = []
  try {
    for (const name of ["care.lock", "updater.lock"]) {
      const handle = await open(join(stateDir, name), openLocked).catch((error: { code?: unknown }) => {
        if (error.code !== "ENOENT") throw error        // a lock that nobody has ever taken is free
      })
      if (handle) handles.unshift(handle)
    }
    return await read()
  } catch { return undefined } finally {
    for (const handle of handles) await handle.close().catch(() => undefined)
  }
}

export interface CopiesState {
  readonly available: boolean
  readonly reason: string | null
  readonly chosen: { readonly name: string; readonly ready: boolean } | null
  readonly pending: { readonly id: string; readonly at: string; readonly taken: boolean } | null
  readonly answer: { readonly id: string; readonly copied: boolean; readonly interrupted: boolean } | null
}

/** What the page shows of the copies, from the state folder alone. A wish that still lies in `care-request.json` is not taken. One in `asked` is,
 * while its look or its copy is at work. When neither is, the look was killed, and the page gets at once what the next look will answer: that the
 * attempt was interrupted, or that its copy, a process of its own, came to its end. That look may be an hour away, or never come. Why a request
 * has no copy is in the health (StorageHealth.ts) and not here, except `interrupted`: of a killed look the health learns only with the next one,
 * and not even then while the last copy is new enough, because no copy is due. */
export const readCopies = async (stateDir: string | undefined): Promise<CopiesState> => {
  const nothing = (reason: string): CopiesState => ({ available: false, reason, chosen: null, pending: null, answer: null })
  if (stateDir === undefined || stateDir === "") return nothing("not_set_up")
  const found = await findCommands(stateDir)
  if ("reason" in found) return nothing(found.reason)
  // One after the other: a look writes `asked` before it takes the wish away, so in this order the wish is always in one of the two.
  const waiting = decodeAsked(await readState(join(stateDir, "care-request.json")))
  const read = async () => ({ own: partsOf(await readState(join(stateDir, "care-own.json"))), last: decodeLastCopy(await readState(join(stateDir, "last-copy.json"))) })
  const first = await read()
  const quiet = first.own.asked === undefined ? undefined : await whileNobodyLooks(stateDir, read)
  const { own, last } = quiet ?? first
  const left = quiet === undefined ? undefined : own.asked
  const madeSince = (at: string | undefined) => at !== undefined && last._tag === "Some" && Date.parse(last.value.finished) >= Date.parse(at)
  // The chosen disk has a copy also when a look was cut and its copy came to its end, but not when it was chosen since (`has_copy` in care.py).
  const ready = own.chosen !== undefined && (own.chosen.ready === true || own.chosen.new !== true && madeSince(own.closing))
  const made = left !== undefined && ready && madeSince(left.at)
  const { answer } = own
  const since = decodeMoment(answer?.since)
  const untold = answer?.reason === "interrupted" && !madeSince(since._tag === "Some" ? since.value : undefined) &&
    Schema.is(Untroubled)(await readState(join(stateDir, "care.json")))
  return {
    available: true, reason: null,
    chosen: own.chosen === undefined ? null : { name: (own.chosen.name ?? "").slice(0, 200), ready },
    pending: waiting._tag === "Some" ? { ...waiting.value, taken: false } : own.asked !== undefined && left === undefined ? { ...own.asked, taken: true } : null,
    answer: left !== undefined ? { id: left.id, copied: made, interrupted: !made } : answer === undefined ? null : { id: answer.id, copied: answer.copied, interrupted: !answer.copied && untold }
  }
}

// ---- The program ----------------------------------------------------------------------------------------------------------------------------
// A fixed text of the shell: the paths come out of `update.conf` (shell-quoted, with spaces and any letters) and only the words after the
// commands folder are passed on, as arguments and never as a part of the text.
const script = '. "$1/update.conf" && p="$1" && shift && exec "$KWIZ_PYTHON" "$p/updater.py" disk "$@" --clone "$KWIZ_CLONE" --state "$KWIZ_STATE" --plist "$KWIZ_PLIST"'

const programEnvironment = () => ({
  // @effect-diagnostics-next-line processEnv:off
  HOME: process.env.HOME ?? "", PATH: "/usr/bin:/bin:/usr/sbin:/sbin", PYTHONUTF8: "1", LC_ALL: "en_US.UTF-8"
})

type Line = { readonly kind: "line"; readonly value: unknown } | { readonly kind: "none" }

/** Starts `updater.py disk <args>` and reads its first line of stdout within `limitMs`. `leave`: the program goes on by itself after the line, in a
 * group of its own, and neither this server's end nor its shutdown waits for it or ends it. Else it is ended with the line or at the limit. */
const runProgram = (folder: string, args: ReadonlyArray<string>, limitMs: number, leave: boolean): Promise<Line> => new Promise((resolve) => {
  let done = false
  let text = ""
  const finish = (line: Line) => {
    if (done) return
    done = true
    clearTimeout(timer)
    child.stdout?.removeAllListeners()
    child.stdout?.destroy()
    if (leave && line.kind === "line") child.unref()
    else child.kill("SIGKILL")
    resolve(line)
  }
  let child: ReturnType<typeof spawn>
  try {
    child = spawn("/bin/sh", ["-c", script, "sh", folder, ...args], { detached: leave, env: programEnvironment(), stdio: ["ignore", "pipe", "ignore"] })
  } catch { resolve({ kind: "none" }); return }
  const timer = setTimeout(() => finish({ kind: "none" }), limitMs)
  child.on("error", () => finish({ kind: "none" }))
  child.on("close", () => {
    const first = text.split("\n")[0]
    finish(first !== undefined && first !== "" ? parseLine(first) : { kind: "none" })
  })
  child.stdout?.setEncoding("utf8")
  child.stdout?.on("data", (chunk: string) => {
    text += chunk
    const end = text.indexOf("\n")
    if (end >= 0) finish(parseLine(text.slice(0, end)))
    else if (text.length > maxLine) finish({ kind: "none" })
  })
})

const parseLine = (text: string): Line => {
  try { return { kind: "line", value: JSON.parse(text) } } catch { return { kind: "none" } }
}

const Disks = Schema.Struct({
  format: Schema.Literal(1),
  disks: Schema.Array(Schema.Struct({ uuid: DiskUuid, name: Schema.String, free: Schema.Number, encrypted: Schema.Boolean })).check(Schema.isMaxLength(64))
})
const Taken = Schema.Struct({ format: Schema.Literal(1), id: RequestId })
const Refused = Schema.Struct({ format: Schema.Literal(1), refused: Refusal })
const decodeDisks = Schema.decodeUnknownOption(Disks, { onExcessProperty: "ignore" })
const decodeTaken = Schema.decodeUnknownOption(Taken, { onExcessProperty: "ignore" })
const decodeRefused = Schema.decodeUnknownOption(Refused, { onExcessProperty: "ignore" })

export const CopyDiskRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const workspace = yield* CurrentWorkspace
  const stateDir = yield* Config.String("KWIZ_UPDATER_STATE").pipe(Config.withDefault(""))
  let pressing = false      // one press at a time: a second one while one is being taken is refused
  const trace = (action: string, outcome: string, reason?: string) =>
    pipelineTrace("CopyDisk", "COPY_ASKED", { workspace: workspace.id, action, outcome, ...(reason === undefined ? {} : { reason }) }, 9)
  const reply = (operationId: string, body: unknown, status = 200) =>
    HttpServerResponse.jsonUnsafe(body, { status, headers: { "cache-control": "no-store", "x-operation-id": operationId } })

  const body = Effect.gen(function*() {
    const request = yield* HttpServerRequest.HttpServerRequest
    const type = request.headers["content-type"]
    if (type === undefined || type.split(";")[0]!.trim().toLowerCase() !== "application/json") return { status: 415 as const }
    const chunks: Array<Uint8Array> = []
    let size = 0
    yield* Stream.runForEachWhile(request.stream, (chunk) => Effect.sync(() => {
      size += chunk.length
      if (size <= maxBody) chunks.push(chunk)
      return true
    })).pipe(Effect.orElseSucceed(() => undefined))
    if (size > maxBody) return { status: 400 as const }
    const json = yield* decodeJson(new TextDecoder().decode(Buffer.concat(chunks))).pipe(Effect.option)
    return json._tag === "Some" ? { status: 200 as const, json: json.value } : { status: 400 as const }
  })

  /** The program for a press: its one line becomes the answer. */
  const press = (operationId: string, action: string, args: ReadonlyArray<string>) => Effect.suspend(() => {
    if (pressing) { trace(action, "refused", "busy"); return Effect.succeed(reply(operationId, { reason: "busy" }, 409)) }
    pressing = true         // before the first wait: two presses may arrive together
    return start(operationId, action, args).pipe(Effect.ensuring(Effect.sync(() => { pressing = false })))
  })
  const start = (operationId: string, action: string, args: ReadonlyArray<string>) => Effect.gen(function*() {
    const found = yield* Effect.promise(() => findCommands(stateDir === "" ? "/nonexistent" : stateDir))
    if ("reason" in found) { trace(action, "unavailable", found.reason); return reply(operationId, { reason: "unavailable" }, 503) }
    const line = yield* Effect.promise(() => runProgram(found.folder, args, takeWaitMs, true))
    const value = line.kind === "line" ? line.value : undefined
    const refused = decodeRefused(value)
    if (refused._tag === "Some") { trace(action, "refused", refused.value.refused); return reply(operationId, { reason: refused.value.refused }, 422) }
    const taken = decodeTaken(value)
    if (taken._tag === "Some") { trace(action, "asked"); return reply(operationId, { id: taken.value.id }, 202) }
    trace(action, "unavailable", "no_line")
    return reply(operationId, { reason: "unavailable" }, 503)
  })

  yield* router.add("GET", "/operations/copies", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.promise(() => readCopies(stateDir)).pipe(Effect.map((state) => reply(operationId, state)))
  }))
  yield* router.add("GET", "/operations/copies/disks", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const found = yield* Effect.promise(() => findCommands(stateDir === "" ? "/nonexistent" : stateDir))
      if ("reason" in found) return reply(operationId, { reason: "unavailable" }, 503)
      const line = yield* Effect.promise(() => runProgram(found.folder, ["list"], listWaitMs, false))
      const disks = decodeDisks(line.kind === "line" ? line.value : undefined)
      return disks._tag === "Some" ? reply(operationId, { disks: disks.value.disks }) : reply(operationId, { reason: "unavailable" }, 503)
    })
  }))
  yield* router.add("POST", "/operations/copies/disk", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const read = yield* body
      if (read.status !== 200) return reply(operationId, { reason: "invalid_input" }, read.status)
      const input = yield* Schema.decodeUnknownEffect(Choose)(read.json, { onExcessProperty: "error" }).pipe(Effect.option)
      if (input._tag === "None") return reply(operationId, { reason: "invalid_input" }, 400)
      return yield* press(operationId, "choose", ["choose", input.value.uuid, ...(input.value.unencrypted ? ["--unencrypted"] : [])])
    })
  }))
  yield* router.add("POST", "/operations/copies/now", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const read = yield* body
      if (read.status !== 200) return reply(operationId, { reason: "invalid_input" }, read.status)
      const input = yield* Schema.decodeUnknownEffect(Nothing)(read.json).pipe(Effect.option)
      if (input._tag === "None") return reply(operationId, { reason: "invalid_input" }, 400)
      return yield* press(operationId, "copy", ["copy"])
    })
  }))
})).pipe(Layer.provide(LocalOnly.layer))
