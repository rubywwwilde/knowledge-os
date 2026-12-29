import { setTimeout as delay } from "node:timers/promises"
import { isDeepStrictEqual } from "node:util"
import { Schema } from "effect"
import { WorkerHealth } from "./PipelineHealth.ts"
import { WaitingKeysReply } from "./PipelineKeys.ts"
import {
  checkedSnapshot, Feed, isKnownKind, isLookupRefusal, ItemRow, ItemsReply, LogReply, LookupReply, QueueReply, ItemHistory,
  OlderReply, PublisherStatus, SearchFeed,
  Operation, PipelineFailure, serviceReason, Snapshot, verifyNote,
  type Receipt, type VerifiedNote
} from "./PipelineResult.ts"
import type { FormatHint } from "./FolderWatch.ts"
import type { NamesOfContent } from "./FileNames.ts"

type TraceFields = Record<string, string | number | boolean | null | undefined>
type Trace = (fn: string, block: string, fields: TraceFields, importance?: number) => void

export type PipelineClientContext = {
  readonly holdMedia?: boolean
  readonly digest: string
  readonly operationId: string
  readonly deadline: number
  readonly signal: AbortSignal
  readonly markBaseline: (baseline: number) => void
  readonly markKind?: (kind: Snapshot["kind"]) => void
  readonly clock?: () => number
  /** The service acknowledged an `again` (the baseline, and the epoch once it restarted). */
  readonly acknowledged?: (info: {readonly baseline: number; readonly epoch: number | undefined}) => void
  /** Whether the observation limit has started (the service began the first unit of the version's epoch). */
  readonly workStarted?: () => boolean
  /** The observer saw, in the item's feed, the start of the target epoch's first unit: the limit starts now. */
  readonly markWorkStarted?: () => void
  /**
   * The names under which the person keeps the file (SPEC-113), computed when a request that submits or restarts the content
   * is sent, so a retry, a replay and an `again` each carry the list of their own dispatch. Left out: no `names` key is sent.
   */
  readonly names?: () => NamesOfContent
  /** The restart belongs to a renewal and may take nothing from the note (Renewal.ts). Every request that sends it says so. */
  readonly renewal?: boolean
}

export type ClientResult =
  | ({
      readonly ok: true
      readonly digest: string
      readonly itemId: string
      readonly epoch: number
      readonly unit: string
      readonly describeUnit?: string
      readonly describe: Snapshot["stages"]["describe"]
      readonly convert: Snapshot["stages"]["convert"]
      readonly baseline?: number | undefined
    } & VerifiedNote)
  | {
      readonly waiting?: true
      readonly ok: false; readonly digest: string; readonly reason: string; readonly baseline?: number | undefined
      readonly retryable?: boolean
      /** The epoch an observation judged when it failed (known only to an observation, never to a refusal of a request). */
      readonly epoch?: number | undefined
    }

type Observation = () => Promise<ClientResult>
/** Whether a converted file's description runs `now` or waits for `later`; undefined where the service does not say, or for any other file. */
const describes = (snapshot: Snapshot, itemId: string | undefined): "now" | "later" | undefined => {
  const {convert, describe} = snapshot.stages
  if (snapshot.final || itemId === undefined || snapshot.workers === undefined || convert.state !== "done" || describe.state !== "waiting") return undefined
  return snapshot.workers.some((worker) => worker.item === itemId && worker.step === "describe") ? "now" : "later"
}

/** What a submission gives back: the observation, or, for a refused submission, the refusal that ended it. */
export type Prepared = Observation & {readonly refused?: Extract<ClientResult, {ok: false}>}
type ClientOptions = {readonly origin: string; readonly token: string; readonly trace: Trace; readonly quiet?: boolean}
type Begin = (ctx: PipelineClientContext) => Promise<Observation>
type DocumentHint = "text" | FormatHint
type RequestData =
  | {readonly path: string; readonly wait_seconds: 0; readonly format: "media"; readonly expected_sha256: string;
    readonly names?: ReadonlyArray<string>}
  | {readonly path: string; readonly wait_seconds: 0; readonly format?: DocumentHint; readonly expected_sha256: string;
    readonly submission_id: string; readonly names?: ReadonlyArray<string>}
  | {readonly wait_seconds: number; readonly step?: "describe"; readonly names?: ReadonlyArray<string>; readonly renewal?: true}
  | {readonly sha256: ReadonlyArray<string>; readonly wait_seconds?: undefined}

const MAX_REQUEST_MS = 10_000
const FEED_LIMIT = 200
const recoverableReasons = new Set(["transport_failed", "request_timeout", "deadline", "door_busy", "queue_full", "stopping"])

const responseEnvelope = Schema.decodeUnknownSync(Schema.Struct({operation: Operation}))
const errorEnvelope = Schema.decodeUnknownSync(Schema.Struct({
  result: Schema.Null,
  errors: Schema.Array(Schema.Struct({code: Schema.String}))
}))
const decodeSnapshot = Schema.decodeUnknownSync(Snapshot)
const decodeFeed = Schema.decodeUnknownSync(Feed)
const decodeItemRow = Schema.decodeUnknownOption(ItemRow)

/** A failure of an observation that judged an epoch: the failure, and the epoch it is about. */
class JudgedFailure extends Schema.TaggedError<JudgedFailure, {readonly brand: unique symbol}>()("JudgedFailure", {
  failure: Schema.Unknown,
  epoch: Schema.Int
}) {}

function reasonOf(error: unknown): string {
  if (error instanceof JudgedFailure) return reasonOf(error.failure)
  return error instanceof PipelineFailure ? error.reason : "unexpected"
}

/** The class of an error that is none of ours, never its message; undefined for a failure with a code. */
export function errorClassOf(error: unknown): string | undefined {
  if (error instanceof JudgedFailure) return errorClassOf(error.failure)
  if (error instanceof PipelineFailure) return undefined
  const name = error instanceof Error ? error.constructor.name : typeof error
  return /^[A-Za-z][A-Za-z0-9_]{0,29}$/.test(name) ? name : "Error"
}

function remaining(ctx: PipelineClientContext) {
  if (ctx.signal.aborted) throw PipelineFailure.withReason("cancelled")
  const ms = Math.floor(ctx.deadline - (ctx.clock ?? Date.now)())
  if (ms <= 0) throw PipelineFailure.withReason("deadline")
  return ms
}

/** Connect to the validated origin of the host-owned process. */
export function makePipelineClient({origin, token, trace, quiet = false}: ClientOptions) {
  const issuer = new URL(origin)
  if (issuer.protocol !== "http:" || issuer.hostname !== "127.0.0.1" || !issuer.port ||
      issuer.origin !== origin) {
    throw PipelineFailure.withReason("invalid_origin")
  }

  function log(ctx: PipelineClientContext, fn: string, block: string, fields: TraceFields = {}, importance = 8) {
    trace(fn, block, {operation_id: ctx.operationId, digest: ctx.digest, ...fields}, importance)
  }

  /** The names of this dispatch (SPEC-113). A failure to compute them never blocks the request: it goes without the key, and the log
   * says so once with the error's class and no name. */
  function namesOf(ctx: PipelineClientContext) {
    try {
      return ctx.names?.()
    } catch (error) {
      log(ctx, "pipelineRequest", "NAMES_UNAVAILABLE", {errorClass: errorClassOf(error) ?? "Error"}, 9)
      return undefined
    }
  }

  async function request(ctx: PipelineClientContext, url: string, route: string, body?: RequestData,
    left?: number): Promise<unknown> {
    const requestTimeout = AbortSignal.timeout(Math.min(MAX_REQUEST_MS, remaining(ctx)))
    const signal = AbortSignal.any([ctx.signal, requestTimeout])
    // The counts of the names, never a name (SPEC-113).
    const counts = body !== undefined && "names" in body && body.names !== undefined && left !== undefined
      ? {names: body.names.length, namesLeftOut: left} : {}
    log(ctx, "pipelineRequest", "REQUEST_SENT", {route, waitSeconds: body?.wait_seconds ?? Number(new URL(url, issuer).searchParams.get("wait_seconds") ?? 0), ...counts})
    let result: Response
    let value: unknown
    try {
      result = await fetch(new URL(url, issuer), {
        method: body ? "POST" : "GET",
        headers: {
          Authorization: "Bearer " + token,
          // A read of a status screen leaves no line in the service's log unless it fails (SPEC-031).
          ...(quiet ? {"X-Log": "failures"} : {}),
          ...(body ? {"Content-Type": "application/json; charset=utf-8"} : {})
        },
        ...(body ? {body: JSON.stringify(body)} : {}),
        redirect: "error",
        signal
      })
      if (route === "health" && (!result.headers.has("content-length") || result.headers.has("content-encoding") ||
          !(Number(result.headers.get("content-length")) <= 32_768))) {
        await result.body?.cancel()
        throw PipelineFailure.withReason("invalid_response")
      }
      const bytes = await result.arrayBuffer()
      try {
        value = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes))
      } catch {
        throw PipelineFailure.withReason("invalid_response")
      }
    } catch (error) {
      remaining(ctx)
      if (requestTimeout.aborted) throw PipelineFailure.withReason("request_timeout")
      if (error instanceof PipelineFailure) throw error
      log(ctx, "pipelineRequest", "TRANSPORT_FAILED", {route, errorClass: error instanceof TypeError ? "TypeError" : "Error"}, 10)
      throw PipelineFailure.withReason("transport_failed")
    }
    remaining(ctx)

    try {
      const {operation} = responseEnvelope(value)
      if (result.headers.get("X-Operation-Id") !== operation) throw PipelineFailure.withReason("invalid_response")
      log(ctx, "pipelineRequest", "RESPONSE_READ", {route, status: result.status, responseOperation: operation})
      if (result.status === 200) return value

      const {errors} = errorEnvelope(value)
      if (errors.length !== 1) throw PipelineFailure.withReason("invalid_response")
      throw PipelineFailure.withReason(serviceReason(errors[0]?.code), result.status)
    } catch (error) {
      if (error instanceof PipelineFailure) throw error
      throw PipelineFailure.withReason("invalid_response")
    }
  }

  function validateSnapshot(value: unknown, ctx: PipelineClientContext, itemId?: string) {
    try {
      return checkedSnapshot(decodeSnapshot(value), ctx.digest, itemId)
    } catch (error) {
      if (error instanceof PipelineFailure) throw error
      throw PipelineFailure.withReason("invalid_response")
    }
  }

  async function read(ctx: PipelineClientContext, wait: boolean, itemId?: string, submissionId?: string, ref = ctx.digest,
    includeFragmentMetadata = false) {
    const waitSeconds = wait && remaining(ctx) >= 2_000 ? 1 : 0
    const reply = validateSnapshot(
      await request(ctx, "/v1/notes/" + ref + "?wait_seconds=" + waitSeconds +
        (submissionId === undefined ? "" : "&submission_id=" + submissionId) +
        (includeFragmentMetadata ? "&include_fragment_metadata=1" : ""), submissionId === undefined ? "read" : "receipt"),
      ctx, itemId
    )
    log(ctx, "pipelineObserve", "ITEM_READ", {itemId: reply.item_id, epoch: reply.epoch, final: reply.final, submissionId})
    return reply
  }

  async function updateHistory(ctx: PipelineClientContext, history: ItemHistory) {
    while (true) {
      const value = await request(
        ctx, "/v1/changes?item=" + history.itemId + "&after_event=" + history.cursor + "&limit=" + FEED_LIMIT, "changes"
      )
      let page
      try {
        page = decodeFeed(value)
      } catch {
        throw PipelineFailure.withReason("invalid_feed")
      }
      history.append(page)
      log(ctx, "pipelineObserve", "FEED_READ", {
        itemId: history.itemId, cursor: history.cursor, count: page.items.length, more: page.more_items, epoch: history.epoch
      })
      if (!page.more_items) return
    }
  }

  async function waitToPoll(ctx: PipelineClientContext) {
    try {
      await delay(Math.min(100, remaining(ctx)), undefined, {signal: ctx.signal})
    } catch {
      remaining(ctx)
      throw PipelineFailure.withReason("cancelled")
    }
  }

  /** Observes the item; a failure that judges an epoch (the target's) carries it; one at the baseline, where the restart did not open, carries none. */
  async function observe(ctx: PipelineClientContext, initial: Snapshot, baseline?: number, announcedEpoch?: number,
    receipt?: Receipt, restartConfirmed = true): Promise<ClientResult> {
    const judged: {epoch: number | undefined} = {epoch: undefined}
    try {
      return await observeEpoch(judged, ctx, initial, baseline, announcedEpoch, receipt, restartConfirmed)
    } catch (error) {
      if (judged.epoch !== undefined && !(error instanceof JudgedFailure)) throw new JudgedFailure({failure: error, epoch: judged.epoch})
      throw error
    }
  }

  async function observeEpoch(judged: {epoch: number | undefined}, ctx: PipelineClientContext, initial: Snapshot, baseline?: number,
    announcedEpoch?: number, receipt?: Receipt, restartConfirmed = true): Promise<ClientResult> {
    // `restartConfirmed`: the service acknowledged the restart this observation follows (`restart` knows; `recover` does not).
    const expectedEpoch = baseline === undefined ? receipt?.epoch ?? initial.epoch : undefined
    let snapshot = initial
    let itemId = initial.item_id ?? undefined
    let history = itemId ? new ItemHistory(itemId, baseline, receipt) : undefined
    // Once a receipt binds the digest to an item, read that item directly. A later, different
    // submission of the same digest can leave a take-in refusal without changing this item's state.
    const readItem = (wait: boolean) => read(ctx, wait, itemId, undefined, receipt?.item_id)
    if (receipt && history) {
      await updateHistory(ctx, history)
      history.verifyReceipt()
    }

    if (ctx.holdMedia && baseline === undefined && itemId && history && initial.kind === "media" &&
        !initial.final && initial.stages.convert.state === "waiting") {
      // A fresh submission came via observeSubmission with a checked receipt.
      // A reconciliation came via the item lookup, without a submission ID.
      if (!receipt) await updateHistory(ctx, history)
      history.verifyWaiting(initial.epoch)
      log(ctx, "pipelineObserve", "MEDIA_WAIT_VERIFIED", {
        item_id: itemId, epoch: initial.epoch, via: receipt ? "receipt" : "lookup"
      }, 9)
      return { ok: false, waiting: true, digest: ctx.digest, epoch: initial.epoch, reason: "media_waiting" }
    }
    while (true) {
      judged.epoch = undefined
      let target = expectedEpoch
      if (baseline !== undefined) {
        if (snapshot.epoch < baseline) throw PipelineFailure.withReason("event_result_mismatch")
        if (snapshot.epoch > baseline) {
          await updateHistory(ctx, history!)
          target = history!.firstRestart
          judged.epoch = target
          if (target === undefined || (announcedEpoch !== undefined && announcedEpoch !== target)) {
            throw PipelineFailure.withReason("event_result_mismatch")
          }
          log(ctx, "pipelineObserve", "RESTART_MATCHED", {baseline, epoch: target, itemId}, 9)
        }
      }

      if (target !== undefined) judged.epoch = target
      if (target !== undefined && (snapshot.epoch > target || (history && history.epoch > target))) {
        throw PipelineFailure.withReason("superseded")
      }
      if (target !== undefined && snapshot.final) {
        if (snapshot.epoch !== target || !history || !itemId) throw PipelineFailure.withReason("event_result_mismatch")
        const {convert} = snapshot.stages
        if (convert.state !== "done") throw PipelineFailure.withReason(serviceReason(convert.reason))

        // A converted item is of a kind the host verifies; `unknown` has no converted note.
        if (snapshot.kind === null || snapshot.kind === "unknown") {
          throw PipelineFailure.withReason("event_result_mismatch")
        }
        // A converted note belongs to a kind this host reads: any other name is an item the host cannot verify.
        if (!isKnownKind(snapshot.kind)) throw PipelineFailure.withReason("invalid_response")
        // Whether the epoch was opened describe-only decides whether an enriched note may carry a failed or skipped
        // description. A refusal of that kind of result, and an acceptance that relied on the flag being true, are
        // judged again once the epoch's feed has been read, by the flag of the epoch the history confirms as the target.
        const {kind, note, stages} = snapshot
        const undecided = kind === "media" && stages.describe.state !== "done"
        const check = () => verifyNote(note!, ctx.digest, kind, stages.describe, history!.describeOnly)
        const confirmed = async () => {
          await updateHistory(ctx, history!)
          history!.verify(snapshot, target!)
          return check()
        }
        let fed = baseline !== undefined || (receipt !== undefined && snapshot === initial && !undecided)
        let verified: ReturnType<typeof check>
        try {
          verified = check()
        } catch (error) {
          if (fed || !undecided || !(error instanceof PipelineFailure) ||
              (error.reason !== "invalid_note_header" && error.reason !== "invalid_response")) throw error
          fed = true
          verified = await confirmed()
        }
        if (!fed && undecided && history.describeOnly) {
          fed = true
          verified = await confirmed()
        }
        if (!fed) await updateHistory(ctx, history)
        const units = history.verify(snapshot, target)

        // Catch a restart recorded between the result snapshot and feed verification.
        const current = await readItem(false)
        if (current.epoch > target) throw PipelineFailure.withReason("superseded")
        if (current.epoch !== target || current.note?.sha256 !== verified.markdownSha256 ||
            current.note?.markdown !== verified.markdown || current.kind !== snapshot.kind || current.source !== snapshot.source ||
            current.stage !== snapshot.stage || current.state !== snapshot.state || current.reason !== snapshot.reason ||
            !isDeepStrictEqual(current.stages, snapshot.stages)) {
          throw PipelineFailure.withReason("event_result_mismatch")
        }
        if (!current.final) {
          // A repeat submission may make a completed item temporarily non-final.
          snapshot = current
          continue
        }
        log(ctx, "pipelineObserve", snapshot.kind === "media" ? "RESULT_ACCEPTED" : "RESULT_VERIFIED", {
          itemId, baseline, epoch: target, ...units, markdownSha256: verified.markdownSha256, bodySha256: verified.bodySha256,
          describeState: snapshot.stages.describe.state, describeReason: snapshot.stages.describe.reason,
          describeModel: snapshot.stages.describe.model
        }, 9)
        return {ok: true, digest: ctx.digest, itemId, epoch: target, ...units, ...snapshot.stages, ...verified, ...(baseline !== undefined ? {baseline} : {})}
      }

      if (target !== undefined && snapshot.epoch === target && describes(snapshot, itemId) === "later") {
        // SPEC-327, B2.3: the text is there, and nobody knows when the description starts. The few observations are for files being
        // converted or described; the result is checked at a later start of the service.
        log(ctx, "pipelineObserve", "DESCRIPTION_WAIT_SEEN", {item_id: itemId, epoch: target}, 8)
        return {ok: false, waiting: true, digest: ctx.digest, epoch: target, reason: "description_waiting",
          ...(baseline === undefined ? {} : {baseline})}
      }

      judged.epoch = undefined
      const past = snapshot
      try {
        snapshot = await readItem(true)
      } catch (error) {
        if (error instanceof PipelineFailure && error.status === 404) {
          throw PipelineFailure.withReason("acknowledged_item_missing")
        }
        throw error
      }
      if (itemId === undefined && snapshot.item_id !== null) {
        itemId = snapshot.item_id
        history = new ItemHistory(itemId, baseline)
      }
      // The door reports an item not final while a restart is queued, and this check relies on it: an item final at
      // exactly the baseline epoch means the epoch will not open. When the service acknowledged the restart, it dropped
      // it (it does so only when no stored base remains). When it did not (a `recover` after a failure), the restart may
      // never have arrived, or a service exit lost it: send it again, as `recover` does for a final item, except a
      // recording, which the host never restarts again.
      if (baseline !== undefined && snapshot.final && snapshot.epoch === baseline) {
        // The restart did not open an epoch, and nothing in these two failures judges the baseline epoch: its own
        // result is still owed a report, so they carry no epoch. The resend below is a request: its refusal judges none.
        if (restartConfirmed) {
          log(ctx, "pipelineObserve", "RESTART_DROPPED", {baseline, itemId}, 9)
          throw PipelineFailure.withReason("base_unavailable")
        }
        if (snapshot.kind === "media") throw PipelineFailure.withReason("restart_unresolved")
        log(ctx, "pipelineRecover", "RETRY_RESTART", {baseline}, 9)
        return (await restart(ctx, snapshot))()
      }
      // The limit on the observation starts when the service starts the epoch's first unit, not before:
      // until then the feed is read on each poll (about once a second) to see it.
      if (ctx.markWorkStarted && !ctx.workStarted?.() && !snapshot.final && history && itemId) {
        const watched = target ?? expectedEpoch ?? snapshot.epoch
        // After a baseline (an acknowledged `queued` again, a restart retry) the request may still wait
        // in the service's queue: the baseline epoch's units started long ago and are not this request's work.
        // Only an epoch after the baseline can start the limit.
        if (baseline === undefined || watched > baseline) {
          await updateHistory(ctx, history)
          if (history.hasStarted(watched)) ctx.markWorkStarted()
        }
      }
      if (snapshot.epoch === past.epoch && snapshot.final === past.final) await waitToPoll(ctx)
    }
  }

  async function requestSubmission(path: string, ctx: PipelineClientContext, hint?: "media" | DocumentHint) {
    const media = hint === "media"
    // The list of this dispatch (SPEC-113, part 1): `[]` when no file holds the content open, no key when the host gives none.
    const named = namesOf(ctx)
    const body = {path, wait_seconds: 0 as const, expected_sha256: ctx.digest,
      ...(named === undefined ? {} : {names: named.names})}
    const reply = validateSnapshot(await request(ctx, "/v1/notes", "submit", media
      ? {...body, format: hint}
      : {...body, submission_id: ctx.operationId, ...(hint === undefined ? {} : {format: hint})}, named?.leftOut), ctx)
    const submission = reply.submission
    if (submission?.sha256 !== undefined && submission.sha256 !== ctx.digest) throw PipelineFailure.withReason("source_digest_mismatch")
    if (!submission?.id || (!media && submission.id !== ctx.operationId) || submission.outcome !== "queued" ||
        submission.receipt !== undefined || reply.item_id !== null) {
      throw PipelineFailure.withReason("invalid_response")
    }
    log(ctx, "pipelineSubmit", "SUBMISSION_ACKNOWLEDGED", {submissionId: submission.id, outcome: "queued"}, 9)
    return submission.id
  }

  async function observeSubmission(path: string, ctx: PipelineClientContext, submissionId: string,
    hint?: "media" | DocumentHint): Promise<ClientResult> {
    let replayed = false
    while (true) {
      let reply: Snapshot
      try {
        reply = await read(ctx, !(ctx.holdMedia && hint === "media"), undefined, submissionId)
      } catch (error) {
        if (!(error instanceof PipelineFailure) || error.status !== 404 || error.reason !== "submission_not_found") throw error
        if (hint !== "media" && replayed) throw error
        log(ctx, "pipelineRecover", "RECEIPT_LOST", {submissionId}, 9)
        await waitToPoll(ctx)
        submissionId = await requestSubmission(path, ctx, hint)
        replayed = true
        continue
      }
      const submission = reply.submission
      if (submission?.id !== submissionId || submission.sha256 !== ctx.digest) {
        throw PipelineFailure.withReason("invalid_response")
      }
      if (submission.outcome === "queued") {
        if (submission.receipt || reply.item_id !== null) throw PipelineFailure.withReason("invalid_response")
        await waitToPoll(ctx)
        continue
      }
      const receipt = submission.receipt
      if (!receipt || receipt.item_id !== reply.item_id ||
          (receipt.epoch === reply.epoch && receipt.kind !== reply.kind) ||
          (hint === "media" && (receipt.kind === "unknown" || (receipt.kind === "media" && reply.source !== path))) ||
          (hint !== "media" && submission.outcome === "accepted" && receipt.epoch === reply.epoch && reply.source !== path) ||
          (submission.outcome === "accepted" && receipt.epoch !== 0) ||
          (receipt.epoch > 0 && receipt.event <= receipt.epoch) || reply.epoch < receipt.epoch) {
        throw PipelineFailure.withReason("invalid_response")
      }
      log(ctx, "pipelineSubmit", "RECEIPT_VERIFIED", {submissionId, itemId: receipt.item_id,
        epoch: receipt.epoch, event: receipt.event, kind: receipt.kind, outcome: submission.outcome}, 9)
      return observe(ctx, reply, undefined, undefined, receipt)
    }
  }

  async function submit(path: string, ctx: PipelineClientContext, textCandidate = false, mediaCandidate = false,
    format?: FormatHint): Promise<Observation> {
    const hint = mediaCandidate ? "media" : textCandidate ? "text" : format
    const submissionId = await requestSubmission(path, ctx, hint)
    return () => observeSubmission(path, ctx, submissionId, hint)
  }

  async function restart(ctx: PipelineClientContext, known: Snapshot, step: "full" | "describe" = "full"): Promise<Observation> {
    if (!known.item_id) throw PipelineFailure.withReason("item_not_found")
    ctx.markKind?.(known.kind)
    ctx.markBaseline(known.epoch)
    log(ctx, "pipelineAgain", "BASELINE_CAPTURED", {baseline: known.epoch, itemId: known.item_id})
    const named = namesOf(ctx)
    const reply = validateSnapshot(
      await request(ctx, "/v1/notes/" + ctx.digest + "/again", "again",
        {wait_seconds: 0, ...(step === "describe" ? {step} : {}), ...(named === undefined ? {} : {names: named.names}),
          ...(ctx.renewal === true ? {renewal: true} : {})},
        named?.leftOut), ctx, known.item_id
    )
    const again = reply.again
    if (!again || again.from < known.epoch ||
        (again.outcome === "queued" && (again.event !== undefined || reply.epoch !== again.from || reply.final)) ||
        (again.outcome === "restarted" && (again.event === undefined || again.event <= again.from || reply.epoch < again.event))) {
      throw PipelineFailure.withReason("invalid_response")
    }
    ctx.markBaseline(again.from)
    log(ctx, "pipelineAgain", "RESTART_ACKNOWLEDGED", {baseline: again.from, epoch: again.event, itemId: reply.item_id, outcome: again.outcome}, 9)
    ctx.acknowledged?.({baseline: again.from, epoch: again.event})
    return () => observe(ctx, reply, again.from, again.event)
  }

  /** The item's state now, or undefined when the service has no item for the digest. */
  async function lookup(ctx: PipelineClientContext, retryRefusedIntake: boolean, includeFragmentMetadata = false): Promise<Snapshot | undefined> {
    try {
      return await read(ctx, false, undefined, undefined, ctx.digest, includeFragmentMetadata)
    } catch (error) {
      if (error instanceof PipelineFailure) {
        if (error.status === 404 && error.reason === "item_not_found") return undefined
        // The digest route can return a retained take-in refusal. Reconciliation must distinguish a missing
        // item from an old unknown one, which the current version's hint can still promote.
        // The lookup row can name a newer refusal from another lane for the same bytes.
        if (retryRefusedIntake && (error.status === 409 || error.status === 422 || error.status === 500)) {
          const { rows } = await statusRead(ctx, "/v1/items/lookup", "lookup", LookupReply, {sha256: [ctx.digest]})
          if (rows.length === 1) {
            const [row] = rows
            if (row === null || isLookupRefusal(row)) return undefined
            const decoded = decodeItemRow(row)
            if (decoded._tag === "Some") {
              const {item_id, kind, sha256} = decoded.value
              if (item_id !== null && kind === "unknown" && sha256 === ctx.digest) {
                return read(ctx, false, item_id, undefined, item_id)
              }
            }
          }
        }
      }
      throw error
    }
  }

  async function recover(path: string, ctx: PipelineClientContext, baseline?: number, textCandidate = false,
    mediaCandidate = false, format?: FormatHint): Promise<Observation> {
    if (baseline === undefined && mediaCandidate) {
      log(ctx, "pipelineRecover", "RETRY_SUBMIT", {mediaCandidate}, 9)
      return submit(path, ctx, false, true)
    }
    const known = await lookup(ctx, baseline === undefined)
    log(ctx, "pipelineRecover", "LOOKUP_RESOLVED", {baseline, found: known !== undefined, itemId: known?.item_id, epoch: known?.epoch}, 9)
    if (known) ctx.markKind?.(known.kind)
    if (baseline === undefined) {
      if (!known || (textCandidate || format !== undefined) && (known.kind === "unknown" || known.item_id === null)) {
        log(ctx, "pipelineRecover", "RETRY_SUBMIT", {textCandidate, format}, 9)
        return submit(path, ctx, textCandidate, false, format)
      }
      return () => observe(ctx, known)
    }
    if (known?.item_id && known.epoch > baseline) return () => observe(ctx, known, baseline)
    if (known?.item_id && known.epoch === baseline && known.final && known.kind !== "media") {
      log(ctx, "pipelineRecover", "RETRY_RESTART", {baseline}, 9)
      return restart(ctx, known)
    }
    // Not final at the baseline: the restart may still wait in the service's queue (the door reports an item not final
    // while one is queued), but this does not know whether it reached the service. The observation goes on from the
    // baseline, unconfirmed: if the item ends final at the baseline, the restart is sent again.
    if (known?.item_id && known.epoch === baseline && !known.final) {
      return () => observe(ctx, known, baseline, undefined, undefined, false)
    }
    throw PipelineFailure.withReason(known?.item_id ? "restart_unresolved" : "item_not_found")
  }

  /** One request, its answer decoded; an answer that does not fit is `invalid_response`. */
  async function statusRead<S extends Schema.Top>(ctx: PipelineClientContext, url: string, route: string, schema: S,
    body?: RequestData): Promise<S["Type"]> {
    const value = await request(ctx, url, route, body)
    try {
      return Schema.decodeUnknownSync(schema as never)(value) as S["Type"]
    } catch {
      throw PipelineFailure.withReason("invalid_response")
    }
  }

  async function prepare(ctx: PipelineClientContext, begin: Begin, initialBaseline?: number): Promise<Prepared> {
    let baseline = initialBaseline
    // Not a spread: the caller's `deadline` may be a getter, which a copy would freeze.
    const tracked: PipelineClientContext = Object.create(ctx, {
      markBaseline: {value: (epoch: number) => {
        baseline = epoch
        ctx.markBaseline(epoch)
      }}
    })
    const failed = (error: unknown): Extract<ClientResult, {ok: false}> => {
      const reason = reasonOf(error)
      const retryable = recoverableReasons.has(reason)
      const epoch = error instanceof JudgedFailure ? error.epoch : undefined
      log(ctx, "pipelineObserve", reason === "deadline" ? "OBSERVATION_EXPIRED" : "FAILED",
        {reason, baseline, epoch, retryable, error_class: errorClassOf(error)}, reason === "deadline" ? 8 : 10)
      return {
        ok: false, digest: ctx.digest, reason,
        ...(baseline !== undefined ? {baseline} : {}),
        ...(epoch !== undefined ? {epoch} : {}),
        ...(retryable ? {retryable: true} : {})
      }
    }
    let observation: Observation
    try {
      observation = await begin(tracked)
    } catch (error) {
      const failure = failed(error)
      return Object.assign(async () => failure, {refused: failure})
    }
    return () => observation().catch(failed)
  }

  return {
    submit: (path: string, ctx: PipelineClientContext, textCandidate = false, mediaCandidate = false,
      format?: FormatHint) =>
      prepare(ctx, (tracked) => submit(path, tracked, textCandidate, mediaCandidate, format)),
    again: (ctx: PipelineClientContext, step: "full" | "describe" = "full") =>
      prepare(ctx, async (tracked) => restart(tracked, await read(tracked, false), step)),
    // ---- The body-less reads of a status screen (SPEC-031): one request each, decoded or a failure with a code.
    listItems: (ctx: PipelineClientContext, after: number, limit: number, includeFragmentMetadata = false) =>
      statusRead(ctx, `/v1/items?after=${after}&limit=${limit}${includeFragmentMetadata ? "&include_fragment_metadata=1" : ""}`, "items", ItemsReply),
    lookupMany: (ctx: PipelineClientContext, digests: ReadonlyArray<string>) =>
      statusRead(ctx, "/v1/items/lookup", "lookup", LookupReply, {sha256: digests}),
    serviceQueue: (ctx: PipelineClientContext, limit: number) => statusRead(ctx, `/v1/queue?limit=${limit}`, "queue", QueueReply),
    itemLog: (ctx: PipelineClientContext, after: number, limit: number) =>
      statusRead(ctx, `/v1/notes/${ctx.digest}/log?after_event=${after}&limit=${limit}`, "log", LogReply),
    feed: (ctx: PipelineClientContext, after: number, limit: number) =>
      statusRead(ctx, `/v1/changes?after_event=${after}&limit=${limit}`, "feed", Feed),
    searchFeed: (ctx: PipelineClientContext, after: number, limit: number) =>
      statusRead(ctx, `/v1/changes?after_event=${after}&limit=${limit}&include_fragment_metadata=1`, "feed", SearchFeed),
    health: async (ctx: PipelineClientContext) => {
      const reply = await request(ctx, "/v1/health", "health")
      try {
        return Schema.decodeUnknownSync(WorkerHealth, {onExcessProperty: "error"})(reply)
      } catch {
        throw PipelineFailure.withReason("invalid_response")
      }
    },
    /** The keys the worker waits for, with their places: for the Models page alone (`PipelineKeys.ts`). */
    waitingKeys: async (ctx: PipelineClientContext) => (await statusRead(ctx, "/v1/keys", "keys", WaitingKeysReply)).keys,
    /** The files an older method made; with `whenIdle` they are listed only while the worker has nothing else to do. */
    olderFiles: (ctx: PipelineClientContext, whenIdle: boolean) => statusRead(ctx, `/v1/older${whenIdle ? "?when_idle=1" : ""}`, "older", OlderReply),
    publisherStatus: (ctx: PipelineClientContext) => statusRead(ctx, "/v1/status", "status", PublisherStatus),
    /** Look the digest up: its snapshot, or undefined for a digest the service has no item for. Throws a failure with a code. */
    lookup: async (ctx: PipelineClientContext, retryRefusedIntake = false, includeFragmentMetadata = false): Promise<Snapshot | undefined> => {
      try {
        return await lookup(ctx, retryRefusedIntake, includeFragmentMetadata)
      } catch (error) {
        throw error instanceof PipelineFailure ? error : PipelineFailure.withReason("unexpected")
      }
    },
    /** Observe an item from a snapshot a lookup returned, with its epoch as the target and no submission. */
    observeFrom: (ctx: PipelineClientContext, snapshot: Snapshot) =>
      prepare(ctx, async (tracked) => () => observe(tracked, snapshot)),
    recover: (path: string, ctx: PipelineClientContext, baseline?: number, textCandidate = false, mediaCandidate = false,
      format?: FormatHint) =>
      prepare(ctx, (tracked) => recover(path, tracked, baseline, textCandidate, mediaCandidate, format), baseline)
  }
}
