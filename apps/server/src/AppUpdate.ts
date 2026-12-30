// The updates of Knowledge OS from its own page (SPEC-360): `GET /operations/update` (what the state folder says, no program started),
// `POST /operations/update/look` with `{}` and `POST /operations/update/install` with `{commit}`, and the one look a day of this server.
// The server neither asks GitHub nor installs anything. The updater's program (`updater.py release look`) finds the latest release and gets it
// ready in the state folder, `release install` writes the request down, and the agent `<label>.backup` runs the update, which closes this server.
// UpdaterProgram.ts finds the program, starts it and reads its line.
import { Clock, Config, Effect, Layer, Option, Predicate, Schema } from "effect"
import { HttpRouter, HttpServerRequest } from "effect/http"
import { randomUUID } from "node:crypto"
import { access, readdir, stat } from "node:fs/promises"
import { join } from "node:path"
import * as LocalOnly from "./LocalOnly.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { pausedIn } from "./UpdatePause.ts"
import { decodeRefusal, decodeTaken, findCommands, jsonBody, Moment, Nothing, readState, reply, RequestId, runProgram } from "./UpdaterProgram.ts"

/** The text of the updater's `release` commands that a program must have to answer these routes. */
const programMark = "release.install("
const hour = 3_600_000
const day = 24 * hour
/** A look gets the new version over the network. One that has not ended by then hangs, and is ended. */
const lookLimitMs = 30 * 60_000
const takeWaitMs = 60_000
/** A request that no look of the agent has taken for this long is not run any more (care.py). */
const takenWithinMs = 10 * 60_000

// ---- What the state folder says -------------------------------------------------------------------------------------------------------------

const Sha = Schema.String.check(Schema.isPattern(/^[0-9a-f]{40}$/))
const Tag = Schema.String.check(Schema.isPattern(/^v\d{1,6}\.\d{1,6}\.\d{1,6}$/))
const Code = Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,63}$/))
/** The page makes a link of it, so it is an address on GitHub and nothing else. */
const Notes = Schema.String.check(Schema.isPattern(/^https:\/\/github\.com\/[0-9A-Za-z._/-]{1,300}$/))

const reads = <A>(schema: Schema.Codec<A>) => {
  const decode = Schema.decodeUnknownOption(schema)
  return (value: unknown): A | null => Option.getOrNull(decode(value))
}
const sha = reads(Sha)
const code = reads(Code)
const moment = reads(Moment)
const requestId = reads(RequestId)
const notes = reads(Notes)
const minutes = reads(Schema.Int.check(Schema.isBetween({ minimum: 1, maximum: 600 })))
const versionOf = (tag: unknown) => reads(Tag)(tag)?.slice(1) ?? null
const fieldsOf = (value: unknown): Readonly<Record<string, unknown>> => Predicate.isObject(value) ? value as Record<string, unknown> : {}

export interface UpdateState {
  readonly available: boolean
  readonly reason: string | null
  readonly installed: { readonly commit: string; readonly version: string | null } | null
  readonly checkedAt: string | null
  readonly failed: string | null
  /** A look that this server has begun is at work. */
  readonly looking: boolean
  readonly ready: { readonly version: string; readonly commit: string; readonly notes: string | null; readonly minutes: number; readonly byHand: boolean } | null
  readonly pending: { readonly id: string; readonly commit: string | null; readonly taken: boolean } | null
  readonly answer: { readonly id: string; readonly commit: string | null; readonly outcome: "done" | "returned" | "refused" | "stuck"; readonly reason: string | null } | null
}
type Answer = NonNullable<UpdateState["answer"]>

const journalOf = (stateDir: string, id: string) => join(stateDir, "updates", id, "journal.json")

/** How the update of a journal has ended (`TERMINAL` in updater.py), or undefined while it goes on. */
const endOf = (journal: Readonly<Record<string, unknown>>): Pick<Answer, "outcome" | "reason"> | undefined => {
  const steps = (Array.isArray(journal.history) ? journal.history : []).map((step: unknown) => Array.isArray(step) ? step as ReadonlyArray<unknown> : [])
  const last = code(steps.at(-1)?.[2])
  switch (journal.state) {
    case "done": return { outcome: "done", reason: null }
    // A return that had to be tried again ends with `retry`: why the update was taken back stands where it began.
    case "rolled_back": return { outcome: "returned", reason: code(steps.find((step) => step[1] === "rolling_back" && step[2] !== "retry" && step[2] !== "retry_restore")?.[2]) }
    case "rollback_failed": return { outcome: "stuck", reason: last }
    case "abandoned": return { outcome: "refused", reason: last }
  }
  // The copy before the update was not made: the journal stays at that step, and the app was started again as it was.
  return journal.outcome === "snapshot_failed" ? { outcome: "refused", reason: code(journal.snapshot_reason) } : undefined
}

const there = (path: string) => access(path).then(() => true, () => false)

/** The journal that was written last, also of an update that was started by hand. */
const newestJournal = async (stateDir: string): Promise<{ readonly id: string; readonly at: number } | undefined> => {
  const ids = (await readdir(join(stateDir, "updates")).catch(() => [])).filter((name) => requestId(name) !== null)
  const found = await Promise.all(ids.map((id) => stat(journalOf(stateDir, id)).then(({ mtimeMs }) => [{ id, at: mtimeMs }], () => [])))
  return found.flat().sort((a, b) => b.at - a.at)[0]
}

/** The request that goes on, or how the last one has ended. The request is read first: the agent takes it away only when the end is written, so
 * in this order one of the two is always there. */
const requestOf = async (stateDir: string, installed: string | null, now: number): Promise<Pick<UpdateState, "pending" | "answer">> => {
  const request = fieldsOf(await readState(join(stateDir, "update-request.json")))
  const asked = requestId(request.id)
  const told = fieldsOf(await readState(join(stateDir, "update-answer.json")))
  const refused = { id: requestId(told.id), at: Date.parse(moment(told.at) ?? ""), reason: code(told.reason) }
  const newest = asked === null ? await newestJournal(stateDir) : undefined
  const id = asked ?? newest?.id
  const journal = id === undefined ? undefined : await readState(journalOf(stateDir, id))
  const end = endOf(fieldsOf(journal))
  const wanted = sha(request.commit)
  if (id !== undefined && end !== undefined && !(asked === null && refused.id !== null && refused.at > newest!.at)) {
    return { pending: null, answer: { id, commit: wanted ?? sha(fieldsOf(journal).commit) ?? sha(fieldsOf(journal).checkout) ?? (end.outcome === "done" ? installed : null), ...end } }
  }
  if (refused.id !== null && (asked === null || refused.id === asked)) {
    return { pending: null, answer: { id: refused.id, commit: wanted, outcome: "refused", reason: refused.reason } }
  }
  if (asked === null) return { pending: null, answer: null }
  // The folder and not the journal says that the agent has taken the request: it is made first, and the checks before the journal take a while.
  // Without a folder after ten minutes no look has come, and one that comes now refuses the request. An agent that is switched off never says so.
  const taken = await there(join(stateDir, "updates", asked))
  return !taken && now - Date.parse(moment(request.at) ?? "") > takenWithinMs
    ? { pending: null, answer: { id: asked, commit: wanted, outcome: "refused", reason: "not_taken" } }
    : { pending: { id: asked, commit: wanted, taken }, answer: null }
}

/** What the page shows of the updates, from the state folder alone. `release`: the commit that this server was started from (launcher.py). */
export const readUpdate = async (stateDir: string, release: string | undefined, now: number): Promise<UpdateState> => {
  const nothing: UpdateState = { available: false, reason: null, installed: null, checkedAt: null, failed: null, looking: false, ready: null, pending: null, answer: null }
  const found = await findCommands(stateDir, programMark)
  if ("reason" in found) return { ...nothing, reason: found.reason }
  const look = fieldsOf(await readState(join(stateDir, "release", "look.json")))
  const commit = sha(release) ?? sha(fieldsOf(await readState(join(stateDir, "release.json"))).commit)
  const former = fieldsOf(look.installed)
  const next = fieldsOf(look.ready)
  const version = versionOf(next.tag)
  const nextCommit = sha(next.commit)
  return {
    available: true, reason: null,
    // Right after an update the last look still names the version that was installed by it as the one that is ready.
    installed: commit === null ? null : { commit, version: commit === former.commit ? versionOf(former.tag) : commit === nextCommit ? version : null },
    checkedAt: moment(look.checkedAt), failed: code(look.failed), looking: looks.has(stateDir),
    ready: version === null || nextCommit === null || commit === null || next.prerequisite !== commit ? null
      : { version, commit: nextCommit, notes: notes(next.notes), minutes: minutes(next.minutes) ?? 15, byHand: next.byHand !== false },
    ...await requestOf(stateDir, commit, now)
  }
}

// ---- A look ----------------------------------------------------------------------------------------------------------------------------------

const decodeFound = Schema.decodeUnknownOption(Schema.Struct({ format: Schema.Literal(1), ready: Schema.NullOr(Tag) }), { onExcessProperty: "ignore" })
const decodeLookRefused = decodeRefusal(["not_set_up", "offline", "github", "metadata", "git_missing", "prepare_failed", "busy"])

/** The state folders for which a look of this server is at work: one for the whole server, whichever workspace or schedule has begun it. */
const looks = new Set<string>()

/** Begins a look and does not wait for its end, which only the log is told: the page reads what it has found out of the state folder. */
const beginLook = async (stateDir: string, cause: "schedule" | "press"): Promise<"begun" | "busy" | "unavailable"> => {
  const trace = (outcome: string, reason?: string) =>
    pipelineTrace("AppUpdate", "UPDATE_LOOKED", { cause, outcome, ...(reason === undefined ? {} : { reason }) }, outcome === "ready" || outcome === "none" ? 8 : 9)
  if (looks.has(stateDir) || pausedIn(stateDir)) { trace("refused", "busy"); return "busy" }
  looks.add(stateDir)         // before the first wait: two presses may arrive together
  const found = await findCommands(stateDir, programMark)
  if ("reason" in found) { looks.delete(stateDir); trace("unavailable", found.reason); return "unavailable" }
  void runProgram(found.folder, ["release", "look"], lookLimitMs, true).then((line) => {
    looks.delete(stateDir)
    const value = line.kind === "line" ? line.value : undefined
    const refused = decodeLookRefused(value)
    const ended = decodeFound(value)
    if (refused._tag === "Some") trace("refused", refused.value.refused)
    else if (ended._tag === "Some") trace(ended.value.ready === null ? "none" : "ready")
    else trace("unavailable", "no_line")
  })
  return "begun"
}

/** Whether the look of the day is due. A look that failed has not moved `checkedAt`: the time of the file says when it was made, so that a server
 * that is started again and again does not look more often than one that runs. Only a look that did not reach GitHub is made again within the day. */
export const lookIsDue = async (stateDir: string, now: number): Promise<boolean> => {
  if (pausedIn(stateDir) || fieldsOf(await readState(join(stateDir, "ops.json"))).look_for_updates === false) return false
  if ("reason" in await findCommands(stateDir, programMark)) return false
  const path = join(stateDir, "release", "look.json")
  // A time ahead of the clock is no time: the clock was wrong then.
  const within = (at: number, ms: number) => at <= now && now - at < ms
  const look = fieldsOf(await readState(path))
  const made = await stat(path).then(({ mtimeMs }) => mtimeMs, () => Number.NaN)
  return !within(Date.parse(moment(look.checkedAt) ?? ""), day) && !within(made, look.failed === "offline" ? hour - 5 * 60_000 : day)
}

const updaterState = Config.String("KWIZ_UPDATER_STATE").pipe(Config.withDefault(""))

/** The one schedule of the server, for all its workspaces (main.ts). It only begins a look, so the end of the server waits for none. */
export const UpdateSchedule = Layer.effectDiscard(Effect.gen(function*() {
  const stateDir = yield* updaterState
  if (stateDir === "") return
  yield* Effect.gen(function*() {
    yield* Effect.sleep("2 minutes")
    while (true) {
      const now = yield* Clock.currentTimeMillis
      if (yield* Effect.promise(() => lookIsDue(stateDir, now))) yield* Effect.promise(() => beginLook(stateDir, "schedule"))
      yield* Effect.sleep("1 hour")
    }
  }).pipe(Effect.forkScoped)
}))

// ---- The routes ------------------------------------------------------------------------------------------------------------------------------

const decodeInstallRefused = decodeRefusal(["not_ready", "by_hand", "graph_running", "busy", "update_incomplete", "not_set_up", "launch_label_unknown", "app_failed"])
const Install = Schema.Struct({ commit: Sha })
let pressing = false      // one press at a time, whichever workspace it comes from

/** Narrower than `LocalOnly.layer`: the owner's other devices (ALLOWED_HOST) are refused too. An update asks for somebody at this Mac. */
const ThisMacOnly = HttpRouter.middleware(Effect.succeed((handler) =>
  Effect.flatMap(HttpServerRequest.HttpServerRequest, (request) => LocalOnly.isAllowedRequest(request.headers) ? handler : Effect.succeed(LocalOnly.forbidden))
)).layer

export const AppUpdateRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const stateDir = yield* updaterState
  const release = yield* Config.String("KWIZ_RELEASE_COMMIT").pipe(Config.option, Effect.map(Option.getOrUndefined))
  const trace = (outcome: string, reason?: string) =>
    pipelineTrace("AppUpdate", "UPDATE_ASKED", { outcome, ...(reason === undefined ? {} : { reason }) }, 9)

  /** The program for a press: its one line becomes the answer. */
  const install = Effect.fnUntraced(function*(operationId: string, commit: string) {
    const found = yield* Effect.promise(() => findCommands(stateDir, programMark))
    if ("reason" in found) { trace("unavailable", found.reason); return reply(operationId, { reason: "unavailable" }, 503) }
    const line = yield* Effect.promise(() => runProgram(found.folder, ["release", "install", commit], takeWaitMs, true))
    const value = line.kind === "line" ? line.value : undefined
    const refused = decodeInstallRefused(value)
    if (refused._tag === "Some") {
      const reason = refused.value.refused
      trace("refused", reason)
      return reply(operationId, { reason }, reason === "busy" ? 409 : 422)
    }
    const taken = decodeTaken(value)
    if (taken._tag === "Some") { trace("asked"); return reply(operationId, { id: taken.value.id }, 202) }
    trace("unavailable", "no_line")
    return reply(operationId, { reason: "unavailable" }, 503)
  })

  yield* router.add("GET", "/operations/update", Effect.suspend(() => {
    const operationId = randomUUID()
    return Clock.currentTimeMillis.pipe(
      Effect.flatMap((now) => Effect.promise(() => readUpdate(stateDir, release, now))),
      Effect.map((state) => reply(operationId, state))
    )
  }))
  yield* router.add("POST", "/operations/update/look", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const read = yield* jsonBody
      if (read.status !== 200) return reply(operationId, { reason: "invalid_input" }, read.status)
      const input = yield* Schema.decodeUnknownEffect(Nothing)(read.json).pipe(Effect.option)
      if (input._tag === "None") return reply(operationId, { reason: "invalid_input" }, 400)
      const begun = yield* Effect.promise(() => beginLook(stateDir, "press"))
      return begun === "begun" ? reply(operationId, {}, 202) : reply(operationId, { reason: begun }, begun === "busy" ? 409 : 503)
    })
  }))
  yield* router.add("POST", "/operations/update/install", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const read = yield* jsonBody
      if (read.status !== 200) return reply(operationId, { reason: "invalid_input" }, read.status)
      const input = yield* Schema.decodeUnknownEffect(Install)(read.json, { onExcessProperty: "error" }).pipe(Effect.option)
      if (input._tag === "None") return reply(operationId, { reason: "invalid_input" }, 400)
      if (pressing || pausedIn(stateDir)) { trace("refused", "busy"); return reply(operationId, { reason: "busy" }, 409) }
      pressing = true
      return yield* install(operationId, input.value.commit).pipe(Effect.ensuring(Effect.sync(() => { pressing = false })))
    })
  }))
})).pipe(Layer.provide(ThisMacOnly))
