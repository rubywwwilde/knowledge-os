// The library restored from a copy, from its own page (SPEC-361): `GET /operations/restore` (what the state folder says, no program started),
// `POST /operations/restore/look` with `{}`, `POST /operations/restore/start` with `{copy}` and `POST /operations/restore/back` with `{}`.
// Neither the server nor the page touches the disk. The updater's program (`updater.py disk copies|restore|back`) writes the request down, and
// the agent `<label>.backup` runs it, which closes this server. UpdaterProgram.ts finds the program, starts it and reads its line.
// Under `LocalOnly.ThisMacOnly`, with the body rules of OperationsRoutes.ts. A path, a disk's name or a text of a file that the server does not
// know goes neither to the answer nor to the log: every field is read by its own pattern.
import { Clock, Config, Effect, Layer, Option, Predicate, Schema } from "effect"
import { HttpRouter } from "effect/http"
import { randomUUID } from "node:crypto"
import { readFile } from "node:fs/promises"
import { join } from "node:path"
import { whileNobodyLooks } from "./CopyDisk.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { decodeRefusal, decodeTaken, findCommands, jsonBody, Moment, Nothing, readState, reply, RequestId, runProgram } from "./UpdaterProgram.ts"

/** The text of the updater's `disk` commands that a program must have to answer these routes. */
const programMark = "care.restore_press("
const takeWaitMs = 20_000
/** A request that no look of the agent has taken for this long is not run any more (care.py). */
const takenWithinMs = 10 * 60_000
/** `restore-copies.json` holds up to 200 copies, which the 64 KiB of `readState` may not hold when the file is written with indents. */
const maxCopiesFile = 1024 * 1024

// ---- What the state folder says -------------------------------------------------------------------------------------------------------------

/** The ID of a copy: letters, digits and hyphens (store_copy.py `COPY_ID`), and never a hyphen first, so that it is never taken for an option. */
const CopyId = Schema.String.check(Schema.isPattern(/^[0-9A-Za-z][0-9A-Za-z-]{0,63}$/))
const Code = Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,63}$/))
const Kind = Schema.Literals(["list", "restore", "back"])
const Outcome = Schema.Literals(["done", "refused", "returned", "stuck"])
const Problem = Schema.Literals(["copy_damaged", "copy_not_read", "copy_of_another_form"])
const Size = Schema.Int.check(Schema.isBetween({ minimum: 0, maximum: Number.MAX_SAFE_INTEGER }))

const reads = <A>(schema: Schema.Codec<A>) => {
  const decode = Schema.decodeUnknownOption(schema)
  return (value: unknown): A | null => Option.getOrNull(decode(value))
}
const requestId = reads(RequestId)
const copyId = reads(CopyId)
const code = reads(Code)
const kind = reads(Kind)
const outcome = reads(Outcome)
const moment = reads(Moment)
const problem = reads(Problem)
const size = reads(Size)
const generation = reads(Schema.Int.check(Schema.isGreaterThanOrEqualTo(0)))
const fieldsOf = (value: unknown): Readonly<Record<string, unknown>> => Predicate.isObject(value) && !Array.isArray(value) ? value as Record<string, unknown> : {}

type Kind = Schema.Schema.Type<typeof Kind>
type Outcome = Schema.Schema.Type<typeof Outcome>
interface Copy {
  readonly id: string
  readonly date: string
  /** Null, as `missing`, for a copy whose record cannot be read: it stays in the list, with its `problem`. */
  readonly bytes: number | null
  readonly missing: number | null
  readonly complete: boolean
  readonly problem: Schema.Schema.Type<typeof Problem> | null
}
interface Answer {
  readonly id: string
  readonly kind: Kind
  /** When it was asked for. */
  readonly at: string
  readonly copyDate: string | null
  readonly outcome: Outcome | "cut"
  readonly reason: string | null
}
export interface RestoreState {
  readonly available: boolean
  readonly reason: string | null
  readonly copies: { readonly at: string; readonly total: number; readonly items: ReadonlyArray<Copy> } | null
  readonly pending: { readonly id: string; readonly kind: Kind; readonly at: string; readonly taken: boolean } | null
  /** `holds`: the library in use is still the one with which this request ended. */
  readonly answer: (Answer & { readonly holds: boolean }) | null
  readonly former: { readonly kind: "restore" | "back"; readonly copyDate: string | null; readonly at: string } | null
}

/** The JSON of the file of the copies, which is the one that can pass the limit of `readState`. */
const readCopiesFile = async (path: string): Promise<unknown> => {
  try {
    const text = await readFile(path, "utf8")
    return text.length > maxCopiesFile ? undefined : JSON.parse(text)
  } catch { return undefined }
}

const copiesOf = (value: unknown): RestoreState["copies"] => {
  const file = fieldsOf(value)
  const at = moment(file.at)
  if (file.format !== 1 || at === null || !Array.isArray(file.copies)) return null
  const items = (file.copies as ReadonlyArray<unknown>).slice(0, 200).flatMap((entry): Array<Copy> => {
    const item = fieldsOf(entry)
    const id = copyId(item.id)
    const date = moment(item.date)
    const [bytes, missing] = [item.bytes, item.missing].map((value) => value === null ? null : size(value) ?? undefined)
    if (id === null || date === null || bytes === undefined || missing === undefined || typeof item.complete !== "boolean") return []
    // A text that this server does not know is not shown: the copy cannot be restored, which is the safe reading.
    return [{ id, date, bytes, missing, complete: item.complete, problem: item.problem === null ? null : problem(item.problem) ?? "copy_not_read" }]
  })
  return { at, total: Math.max(size(file.total) ?? 0, items.length), items }
}

interface Asked { readonly id: string; readonly kind: Kind; readonly at: string }
interface Taken extends Asked { readonly copyDate: string | null; readonly end: Answer | null }

const askedOf = (value: unknown): Asked | null => {
  const file = fieldsOf(value)
  const id = requestId(file.id)
  const how = kind(file.kind)
  const at = moment(file.at)
  return id === null || how === null || at === null ? null : { id, kind: how, at }
}

const takenOf = (value: unknown): Taken | null => {
  const file = fieldsOf(value)
  const asked = askedOf(file)
  if (asked === null || file.format !== 1) return null
  const copyDate = moment(file.copyDate)
  const done = outcome(file.outcome)
  const ended = moment(file.ended)
  // An end is an outcome and a time together: one without the other is a state that was written half.
  const end = done !== null && ended !== null ? { ...asked, copyDate, outcome: done, reason: code(file.reason) } : null
  return { ...asked, copyDate, end }
}

/** The request that goes on, or how the last one has ended. The request file is read first: the agent takes it away only when the end is
 * written, so in this order a request is always in one of the two. */
const snapshot = async (stateDir: string) => ({
  request: askedOf(await readState(join(stateDir, "restore-request.json"))),
  state: takenOf(await readState(join(stateDir, "restore-state.json")))
})

const settle = (
  { request, state }: Awaited<ReturnType<typeof snapshot>>, nobodyLooks: boolean, now: number
): { readonly pending: RestoreState["pending"]; readonly answer: Answer | null } => {
  const none = { pending: null, answer: null }
  // The state of this request, or the last one that the agent has answered when no request goes on.
  if (state !== null && (request === null || request.id === state.id)) {
    if (state.end !== null) return { pending: null, answer: state.end }
    // The look has taken the request and has not written the end. If no look is at work any more, it was killed: the next look says what became of it.
    return nobodyLooks
      ? { pending: null, answer: { id: state.id, kind: state.kind, at: state.at, copyDate: state.copyDate, outcome: "cut", reason: null } }
      : { pending: { id: state.id, kind: state.kind, at: state.at, taken: true }, answer: null }
  }
  if (request === null) return none
  // No look has taken it: after ten minutes none that comes now runs it, and the agent may be switched off.
  return now - Date.parse(request.at) > takenWithinMs
    ? { pending: null, answer: { ...request, copyDate: null, outcome: "refused", reason: "not_taken" } }
    : { pending: { ...request, taken: false }, answer: null }
}

/** The way back is offered only while the pointer still names the generation that the last switch made, and as its `previous` the one that switch
 * came from: the library that the page names. Another one may have its place, from a switch that was undone. care.py asks the same (`_way_back`). */
const formerOf = (pointer: unknown, switched: unknown): RestoreState["former"] => {
  const now = fieldsOf(pointer)
  const last = fieldsOf(switched)
  const at = moment(last.at)
  const how = last.kind === "restore" || last.kind === "back" ? last.kind : null
  const number = generation(now.generation)
  const previous = generation(fieldsOf(now.previous).generation)
  const from: ReadonlyArray<unknown> = Array.isArray(last.from) ? last.from : []
  return how === null || at === null || number === null || generation(last.generation) !== number || previous === null || !from.includes(previous)
    ? null : { kind: how, copyDate: moment(last.copyDate), at }
}

/** What the page shows of the restore, from the state folder alone. */
export const readRestore = async (stateDir: string | undefined, now: number): Promise<RestoreState> => {
  const nothing = (reason: string): RestoreState => ({ available: false, reason, copies: null, pending: null, answer: null, former: null })
  if (stateDir === undefined) return nothing("not_set_up")
  const found = await findCommands(stateDir, programMark)
  if ("reason" in found) return nothing(found.reason)
  const first = await snapshot(stateDir)
  const taken = first.state !== null && first.state.end === null && (first.request === null || first.request.id === first.state.id)
  // With no look and no copy at work a request that was taken has no end to come; the lock is held while the snapshot is read again.
  const quiet = taken ? await whileNobodyLooks(stateDir, () => snapshot(stateDir)) : undefined
  const state = fieldsOf(await readState(join(stateDir, "restore-state.json")))
  const pointer = await readState(join(stateDir, "generation.json"))
  const inUse = generation(fieldsOf(pointer).generation)
  const { answer, pending } = settle(quiet ?? first, quiet !== undefined, now)
  return {
    available: true, reason: null,
    copies: copiesOf(await readCopiesFile(join(stateDir, "restore-copies.json"))),
    pending, answer: answer && { ...answer, holds: state.id === answer.id && inUse !== null && generation(state.generation) === inUse },
    former: formerOf(pointer, state.switched)
  }
}

// ---- The routes ------------------------------------------------------------------------------------------------------------------------------

const common = ["not_set_up", "pointer_unreadable", "launch_label_unknown", "app_failed", "busy", "insufficient_space", "io_error"] as const
const refusals = {
  look: decodeRefusal(common),
  start: decodeRefusal([...common, "copy_not_found", "graph_running", "update_incomplete"]),
  back: decodeRefusal([...common, "graph_running", "update_incomplete", "no_former_store"])
}
const Start = Schema.Struct({ copy: CopyId })
const updaterState = Config.String("KWIZ_UPDATER_STATE").pipe(Config.withDefault(""))
let pressing = false      // one press at a time, whichever workspace it comes from

export const RestoreCopyRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const stateDir = yield* updaterState
  const trace = (action: string, outcome: string, reason?: string) =>
    pipelineTrace("RestoreCopy", "RESTORE_ASKED", { action, outcome, ...(reason === undefined ? {} : { reason }) }, 9)

  /** The program for a press: its one line becomes the answer. */
  const press = (operationId: string, action: keyof typeof refusals, words: ReadonlyArray<string>) => Effect.suspend(() => {
    if (pressing) { trace(action, "refused", "busy"); return Effect.succeed(reply(operationId, { reason: "busy" }, 409)) }
    pressing = true         // before the first wait: two presses may arrive together
    return begin(operationId, action, words).pipe(Effect.ensuring(Effect.sync(() => { pressing = false })))
  })
  const begin = (operationId: string, action: keyof typeof refusals, words: ReadonlyArray<string>) => Effect.gen(function*() {
    const found = yield* Effect.promise(() => findCommands(stateDir, programMark))
    if ("reason" in found) { trace(action, "unavailable", found.reason); return reply(operationId, { reason: "unavailable" }, 503) }
    const line = yield* Effect.promise(() => runProgram(found.folder, ["disk", ...words], takeWaitMs, true))
    const value = line.kind === "line" ? line.value : undefined
    const refused = refusals[action](value)
    if (refused._tag === "Some") {
      const reason = refused.value.refused
      trace(action, "refused", reason)
      return reply(operationId, { reason }, reason === "busy" ? 409 : 422)
    }
    const taken = decodeTaken(value)
    if (taken._tag === "Some") { trace(action, "asked"); return reply(operationId, { id: taken.value.id }, 202) }
    trace(action, "unavailable", "no_line")
    return reply(operationId, { reason: "unavailable" }, 503)
  })
  /** A press whose body must be `{}`, or `Start`'s. */
  const withBody = <A, I>(path: `/${string}`, action: keyof typeof refusals, schema: Schema.Codec<A, I>, words: (input: A) => ReadonlyArray<string>) =>
    router.add("POST", path, Effect.suspend(() => {
      const operationId = randomUUID()
      return Effect.gen(function*() {
        const read = yield* jsonBody
        if (read.status !== 200) return reply(operationId, { reason: "invalid_input" }, read.status)
        const input = yield* Schema.decodeUnknownEffect(schema)(read.json, { onExcessProperty: "error" }).pipe(Effect.option)
        if (input._tag === "None") return reply(operationId, { reason: "invalid_input" }, 400)
        return yield* press(operationId, action, words(input.value))
      })
    }))

  yield* router.add("GET", "/operations/restore", Effect.suspend(() => {
    const operationId = randomUUID()
    return Clock.currentTimeMillis.pipe(
      Effect.flatMap((now) => Effect.promise(() => readRestore(stateDir, now))),
      Effect.map((state) => reply(operationId, state))
    )
  }))
  yield* withBody("/operations/restore/look", "look", Nothing, () => ["copies"])
  yield* withBody("/operations/restore/start", "start", Start, ({ copy }) => ["restore", copy])
  yield* withBody("/operations/restore/back", "back", Nothing, () => ["back"])
})).pipe(Layer.provide(LocalOnly.ThisMacOnly))
