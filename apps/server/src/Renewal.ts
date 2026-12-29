// The files an older method made: how many wait, and their renewal, which only a person starts because it costs model time.
//
// The worker says which files are older (`GET /v1/older`, memory_os/older_methods.py); here they are narrowed to the files that are in the
// library now. A press writes a marker with the worker's event number of that moment, and one file after another is started through the same
// request as "Retry now" and "Enrich again", each only when the worker and the hand-off have nothing else to do: a new file waits for one
// file at the most. A file started after the press stands under a higher epoch, whether it was renewed or got its old note back, so what is
// left is known from the worker alone, and a new server goes on where the last one ended.
//
// A renewal takes nothing from a file: its note goes only when the new one has the text of its pages and pictures, its transcript and its
// description too. The worker sees to that. It says of a file which of these could not be made now (`refused`), and such a file is not
// started; it keeps a note that the new reading would make poorer, and lists the file last from then on, with the reason (`failed`).
import { Context, Effect, Predicate, Schema, type Scope } from "effect"
import * as fs from "node:fs/promises"
import { classOf } from "./FailureClasses.ts"
import type { OlderReply } from "./PipelineResult.ts"
import { attempt } from "./Unreadable.ts"

export const olderMethod = "older_method"
/** So many failures in a row that would meet any file end a renewal: the next ones would only meet the same. */
const failuresInARow = 3

type Older = OlderReply["files"][number]
type Counts = Readonly<Record<string, number>>

export interface RenewalState {
  readonly running: boolean
  /** The files a press starts; while it runs, those that are left. The numbers under it count these. */
  readonly files: number
  readonly read: number            // their reading is older
  readonly described: number       // only their description is
  readonly describedOnly: number   // described again from the text that is there; the others are read again too
  readonly recordings: number      // transcribed again
  readonly pages: number           // a page model read pictures or pages of them
  /** Files that are older and that no press starts now, by what a renewal could not make again of them, or their original, and why. */
  readonly notNow: ReadonlyArray<{ readonly part: NonNullable<Older["refused_part"]>; readonly reason: string; readonly count: number }>
  /** Files that were tried and are older still, by the reason: they have the text they had. */
  readonly notRenewed: Counts
  readonly waiting: "update" | "pipeline" | "other_work" | null
  /** Why the last renewal ended before its last file. */
  readonly ended: string | null
}

export class RenewalRefused extends Schema.TaggedError<RenewalRefused>()("RenewalRefused", {
  reason: Schema.Literals(["busy", "not_available"])
}) {}

export class Renewal extends Context.Service<Renewal, {
  /** Undefined while the pipeline is not ready: nothing is known of its files then. */
  readonly state: Effect.Effect<RenewalState | undefined, RenewalRefused>
  /** Starts the renewal of every file that is older now and answers how many they are. */
  readonly start: (operationId: string) => Effect.Effect<number, RenewalRefused>
  /** Starts no further file. False when no renewal runs. */
  readonly stop: (operationId: string) => Effect.Effect<boolean>
}>()("knowledge-os/server/Renewal") {}

export interface RenewalDeps {
  readonly older: (whenIdle: boolean) => Effect.Effect<OlderReply, RenewalRefused>
  /** The content is the current version of a file that is in the library: not in the trash and not gone from its folder. */
  readonly here: (contentId: string) => boolean
  readonly ready: () => boolean
  /** The host still holds files for the worker. */
  readonly held: () => boolean
  readonly paused: () => boolean
  readonly reprocess: (contentId: string, step: "full" | "describe") => Effect.Effect<unknown, { readonly reason: string; readonly retryable?: boolean }>
  /** Why the last description of a file failed; undefined when it did not. Its text stays, and the failed files of that reason offer it. */
  readonly notDescribed: (contentId: string) => Effect.Effect<string | undefined>
  readonly marker: string
  readonly pollMs?: number
  readonly trace: (block: string, facts: Record<string, string | number | boolean | undefined>, importance?: number) => void
}

const Marker = Schema.fromJsonString(Schema.Struct({ head: Schema.Int }))
/** Reasons of the other classes that are about one file: the answer to its text or picture, its length, or what its material may go to. */
const ofOneFile: ReadonlySet<string> = new Set([
  "model_answer_invalid", "section_map_invalid", "docling_timeout", "pandoc_timeout", "model_budget", "deadline", "description_cap",
  "egress_not_allowed", "source_refused", "source_not_authorized", "speech_text_not_authorized", "harness_material_refused"
])
/** A failure that says nothing of the next file. What used up its starts was no such failure: each of them might have gone well. */
const ofTheFile = (reason: string) => reason !== "attempts_exhausted" && (classOf(reason) === "permanent" || ofOneFile.has(reason))
const contentIdOf = (file: Older) => `sha256:${file.sha256}`
const tally = (codes: ReadonlyArray<string>): Counts => {
  const counts: Record<string, number> = {}
  for (const code of codes) counts[code] = (counts[code] ?? 0) + 1
  return counts
}

const notNowOf = (files: ReadonlyArray<Older>): RenewalState["notNow"] => {
  const groups = new Map<string, { part: NonNullable<Older["refused_part"]>; reason: string; count: number }>()
  for (const { refused: reason, refused_part: part = "original" } of files) {
    if (reason === undefined) continue
    const group = groups.get(`${part} ${reason}`) ?? { part, reason, count: 0 }
    group.count += 1
    groups.set(`${part} ${reason}`, group)
  }
  return [...groups.values()]
}

export const makeRenewal = Effect.fnUntraced(function*(deps: RenewalDeps): Effect.fn.Return<Renewal["Service"], never, Scope.Scope> {
  const pollMs = deps.pollMs ?? 2000
  let run: { readonly head: number; last: string | undefined; failures: number } | undefined
  let waiting: RenewalState["waiting"] = null
  let ended: string | null = null
  // The files this process tried and why each is older still. The worker keeps the reason of a failed one; a refusal leaves no mark there.
  const tried = new Map<string, string>()

  const begin = (head: number) => {
    run = { head, last: undefined, failures: 0 }
    ended = null
    tried.clear()
  }
  const end = Effect.fnUntraced(function*(reason: string | null, cause: "finished" | "failures" | "stopped") {
    run = undefined
    waiting = null
    ended = reason
    yield* attempt(() => fs.rm(deps.marker, { force: true })).pipe(Effect.ignore)
    deps.trace("RENEWAL_ENDED", { cause, reason: reason ?? undefined, not_renewed: tried.size })
  })

  const mine = (reply: OlderReply) => reply.files.filter((file) => deps.here(contentIdOf(file)))
  const done = (file: Older) => run !== undefined && (tried.has(file.sha256) || file.epoch > run.head)
  const toStart = (files: ReadonlyArray<Older>) => files.filter((file) => file.refused === undefined && !done(file))

  const state = Effect.gen(function*() {
    if (!deps.ready()) return undefined
    const files = mine(yield* deps.older(false))
    const left = toStart(files)
    const count = (which: (file: Older) => boolean) => left.filter(which).length
    return {
      running: run !== undefined, files: left.length, read: count((file) => file.older === "convert"), described: count((file) => file.older === "describe"),
      describedOnly: count((file) => file.step === "describe"), recordings: count((file) => file.recording === true && file.step === "full"),
      pages: count((file) => file.pages === true),
      notNow: notNowOf(files),
      notRenewed: tally(files.filter((file) => file.refused === undefined && (run === undefined || done(file)))
        .map((file) => file.failed ?? tried.get(file.sha256)).filter(Predicate.isNotUndefined)),
      waiting, ended
    }
  })

  const start = Effect.fnUntraced(function*(operationId: string) {
    if (run !== undefined) return yield* new RenewalRefused({ reason: "busy" })
    const reply = yield* deps.older(false)
    if (run !== undefined) return yield* new RenewalRefused({ reason: "busy" })      // another press came while the list was read
    const files = toStart(mine(reply)).length
    if (files === 0) return 0
    begin(reply.head)
    const kept = yield* attempt(async () => {
      await fs.writeFile(`${deps.marker}.tmp`, JSON.stringify({ head: reply.head }), { mode: 0o600 })
      await fs.rename(`${deps.marker}.tmp`, deps.marker)
    }).pipe(Effect.option)
    // Without the marker it runs all the same, and a new server does not go on with it: the files that are left are offered again.
    deps.trace("RENEWAL_STARTED", { operation_id: operationId, units: files, head: reply.head, kept: kept._tag === "Some" })
    return files
  })

  const stop = Effect.fnUntraced(function*(operationId: string) {
    if (run === undefined) return false
    deps.trace("RENEWAL_STOP_ASKED", { operation_id: operationId })
    yield* end(null, "stopped")
    return true
  })

  /** Starts the next file, when the last one has ended and nothing else is to be done. */
  const step = Effect.gen(function*() {
    if (run === undefined) return
    const now = run
    if (deps.paused()) { waiting = "update"; return }
    if (!deps.ready()) { waiting = "pipeline"; return }
    if (deps.held()) { waiting = "other_work"; return }
    const reply = yield* deps.older(true).pipe(Effect.option)
    if (run !== now) return      // it was stopped meanwhile
    if (reply._tag === "None") { waiting = "pipeline"; return }
    if (!reply.value.idle) { waiting = now.last === undefined ? "other_work" : null; return }
    waiting = null
    const files = mine(reply.value)
    const last = now.last === undefined ? undefined : reply.value.files.find((file) => file.sha256 === now.last)
    if (now.last !== undefined) {
      const reason = last !== undefined ? last.refused ?? last.failed ?? "unexpected" : yield* deps.notDescribed(`sha256:${now.last}`)
      if (run !== now) return
      if (reason !== undefined) tried.set(now.last, reason)
      // What the list itself refuses now does not meet the next file: that one is refused before a start, or has nothing to lose by it.
      now.failures = reason === undefined || last?.refused !== undefined || ofTheFile(reason) ? 0 : now.failures + 1
      now.last = undefined
      if (reason !== undefined && now.failures >= failuresInARow) return yield* end(reason, "failures")
    }
    for (const file of toStart(files)) {
      const refused = yield* deps.reprocess(contentIdOf(file), file.step).pipe(Effect.as(undefined), Effect.catch((error) => Effect.succeed(error)))
      if (run !== now) return
      if (refused === undefined) { now.last = file.sha256; return }
      if (refused.retryable === true) { waiting = "pipeline"; return }
      tried.set(file.sha256, refused.reason)
    }
    return yield* end(null, "finished")
  })

  const kept = yield* attempt(() => fs.readFile(deps.marker, "utf8")).pipe(Effect.flatMap(Schema.decodeUnknownEffect(Marker)), Effect.option)
  if (kept._tag === "Some") {
    begin(kept.value.head)
    deps.trace("RENEWAL_RESUMED", { head: kept.value.head })
  }
  yield* step.pipe(Effect.andThen(Effect.sleep(pollMs)), Effect.forever, Effect.forkScoped)

  return { state, start, stop }
})

/** What an agent's request asks the person: how many files, what is done with them and what it costs, as the page says beside its button. */
export const renewalQuestion = (state: RenewalState) => {
  const read = state.files - state.describedOnly
  return `An agent asks to renew ${state.files} file(s) of this workspace that an earlier version of the app made: ${read} are read and described again` +
    `${state.describedOnly === 0 ? "" : ` and ${state.describedOnly} only described again`}, one at a time, after all other work. ` +
    `${state.recordings === 0 ? "" : `${state.recordings} recording(s) are transcribed again. `}` +
    `${read === 0 ? "" : "A model that reads pictures reads up to 16 pictures or pages of a file again. "}` +
    "It uses the models and takes time. A cloud model bills for pictures and descriptions; no figure is known before. " +
    "The present text of a file stays until the new one is ready, and for good if the new one fails or would have less. Renew them?"
}

/** The group of the Operations view. It is no failure, and the page has words of its own for it (operationsWords.ts). */
export const renewalGroupOf = (state: RenewalState | undefined) => {
  if (state === undefined || !state.running && state.files === 0 && state.notNow.length === 0) return []
  return [{ stage: "convert", state: state.running ? "renewing" : "older", reason: olderMethod, check: null, class: "not_a_failure" as const, count: state.files,
    oldestWaitMs: null, retryInMs: null, startsUsed: null, startsLimit: null, renewal: state }]
}
