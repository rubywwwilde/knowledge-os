// The hand-off from the folder watch to the pipeline (SPEC-021, DEC-024).
//
// The watch puts a version into the intake with a synchronous, in-memory call and goes on: nothing here
// can delay a commit or fail the pass. The dispatcher submits each intake entry as soon as the worker is
// ready, at most `submissionLimit` at a time, and keeps a refused entry in the intake to submit it again
// after a wait that doubles. Submitted versions are observed by at most `observerLimit` observers; a
// submission never waits for an observation. The limit on an observation starts when the service starts the
// version's first unit (the client tells), and it only ends the host's observation: the service keeps the
// version and converts it.
//
// Nothing here is the record of what is to be converted. The Lake knows the current versions, the service
// knows what it received and where each stands. At every worker start `reconcile` reads the first and asks
// the second, so what a restart or a crash dropped from memory is found again.
import { contentHash } from "@knowledge-os/lake/File"
import { buckets, type WorkerHealth } from "./PipelineHealth.ts"
import type { WaitingKey } from "./PipelineKeys.ts"
import { randomUUID } from "node:crypto"
import { channel } from "node:diagnostics_channel"
import type { NamesOfContent } from "./FileNames.ts"
import { errorClassOf, makePipelineClient, type ClientResult, type PipelineClientContext, type Prepared } from "./PipelineClient.ts"
import type { FormatHint } from "./FolderWatch.ts"
import { type pipelineTrace, traceFor, type TraceFields } from "./PipelineProcess.ts"
import { runningWorkspaceId } from "./Workspace.ts"
import type { Feed, ItemsReply, LogReply, LookupReply, OlderReply, PublisherStatus, QueueReply, SearchFeed, Snapshot } from "./PipelineResult.ts"

/** How many versions the intake keeps. Past it a version is not kept and a reconciliation follows the next drain. */
export const intakeLimit = 100_000
const submissionLimit = 4
const observerLimit = 4
// The worker retains a bounded set of receipts. Keep accepted work near an observer and limit its intake burst.
const pendingObservationLimit = 64
const lookupsAtOnce = 8
const firstRetryMs = 1_000
const longestRetryMs = 30_000
/**
 * Observation limits, one per lane (SPEC-013), counted from the start of the service's work. The model lane covers
 * conversion (1,200 s), the longest description budget (14,400 s, SPEC-072) and slack (120 s).
 */
export const limits = { media: 55 * 60_000, model: (1_200 + 14_400 + 120) * 1_000, plain: 120_000 }
const otherFailureTries = 3
/**
 * The most digests the queue's memory for the view tracks (admission counts, drop records). The oldest goes first:
 * a digest that falls out reads as never admitted and not dropped, which at worst shows a version nobody holds as
 * `dropped not_offered` once, as for any version nobody offered.
 */
const trackedLimit = 100_000
function remember<K, V>(map: Map<K, V>, key: K, value: V, limit = trackedLimit) {
  map.delete(key)
  map.set(key, value)
  while (map.size > limit) map.delete(map.keys().next().value as K)
}
const retryable = new Set(["transport_failed", "request_timeout", "door_busy", "queue_full", "stopping"])

export interface Registration {
  readonly fileId: string
  readonly run: string
  readonly contentId: string
  readonly textCandidate: boolean
  readonly mediaCandidate?: boolean
  /** The format hint of the placement's name (SPEC-022); absent for text, media and a name no format registers. */
  readonly format?: FormatHint
}

/**
 * The hint a registration is submitted with: `text`, a format, or none. A recording is a lane of its own (key
 * `digest:media`) and has no hint here.
 */
const hintOf = (registration: Registration | undefined): string | undefined =>
  registration === undefined || registration.mediaCandidate ? undefined
  : registration.textCandidate ? "text" : registration.format

const hasKind = (registration: Registration): boolean => registration.mediaCandidate === true || hintOf(registration) !== undefined

type Request =
  | { readonly kind: "watch"; readonly registration: Registration; readonly lookup?: Snapshot }
  | {
    readonly kind: "again"
    readonly step?: "full" | "describe"
    readonly renewal?: boolean
    /** Told when the service acknowledged the restart, or refused it (`reprocess` waits for exactly that). */
    readonly acknowledge?: (answer: Acknowledgement) => void
  }
  | { readonly kind: "recover"; readonly baseline?: number; readonly registration?: Registration }

/** What the queue asks of the pipeline client. The tests give it a fake. */
export interface PipelineClientLike {
  readonly submit: (path: string, ctx: PipelineClientContext, textCandidate?: boolean, mediaCandidate?: boolean,
    format?: FormatHint) => Promise<Prepared>
  readonly again: (ctx: PipelineClientContext, step?: "full" | "describe") => Promise<Prepared>
  readonly recover: (path: string, ctx: PipelineClientContext, baseline?: number, textCandidate?: boolean,
    mediaCandidate?: boolean, format?: FormatHint) => Promise<Prepared>
  readonly health?: (ctx: PipelineClientContext) => Promise<WorkerHealth>
  readonly waitingKeys?: (ctx: PipelineClientContext) => Promise<ReadonlyArray<WaitingKey>>
  readonly olderFiles?: (ctx: PipelineClientContext, whenIdle: boolean) => Promise<OlderReply>
  readonly lookup: (ctx: PipelineClientContext, retryRefusedIntake?: boolean, includeFragmentMetadata?: boolean) => Promise<Snapshot | undefined>
  readonly observeFrom: (ctx: PipelineClientContext, snapshot: Snapshot) => Promise<Prepared>
  // The body-less reads of a status screen (SPEC-031), one request each.
  readonly listItems: (ctx: PipelineClientContext, after: number, limit: number, includeFragmentMetadata?: boolean) => Promise<typeof ItemsReply.Type>
  readonly lookupMany: (ctx: PipelineClientContext, digests: ReadonlyArray<string>) => Promise<typeof LookupReply.Type>
  readonly serviceQueue: (ctx: PipelineClientContext, limit: number) => Promise<typeof QueueReply.Type>
  readonly itemLog: (ctx: PipelineClientContext, after: number, limit: number) => Promise<typeof LogReply.Type>
  readonly feed: (ctx: PipelineClientContext, after: number, limit: number) => Promise<typeof Feed.Type>
  readonly searchFeed?: (ctx: PipelineClientContext, after: number, limit: number) => Promise<typeof SearchFeed.Type>
  readonly publisherStatus?: (ctx: PipelineClientContext) => Promise<typeof PublisherStatus.Type>
}

/** The status reads, for a fake client that has none: each fails the way a test notices. */
export const noStatusReads: Pick<PipelineClientLike, "listItems" | "lookupMany" | "serviceQueue" | "itemLog" | "feed"> = {
  listItems: async () => { throw new Error("not used") },
  lookupMany: async () => { throw new Error("not used") },
  serviceQueue: async () => { throw new Error("not used") },
  itemLog: async () => { throw new Error("not used") },
  feed: async () => { throw new Error("not used") }
}

/** What the service said to an `again`: the baseline (and the epoch once restarted), or why it refused. */
export type Acknowledgement =
  | { readonly ok: true; readonly baseline: number; readonly epoch: number | undefined }
  | { readonly ok: false; readonly reason: string; readonly retryable: boolean }

export interface QueueDeps {
  readonly holdMedia?: boolean
  readonly clock?: () => number
  /** Runs `run` after `ms`; the returned function cancels it. */
  readonly timer?: (run: () => void, ms: number) => () => void
  readonly makeClient?: (connection: { readonly origin: string; readonly token: string }, quiet: boolean) => PipelineClientLike
  /** Called when an intake that overflowed has drained: the versions it did not keep are found by a reconciliation. */
  readonly reconcile?: () => void
  /** The most digests the admission counts and drop records track; a test lowers it. */
  readonly trackedLimit?: number
  /** The most entries the intake keeps; a test lowers it. */
  readonly intakeLimit?: number
  /** Called by every admission, for either lane, before `admit` returns: the view drops what it kept for the digest. */
  readonly admitted?: (digest: string) => void
  /** The workspace this queue serves: every line it writes and every message it publishes names it (SPEC-102). */
  readonly workspace?: string
  /**
   * The names under which the person keeps a content's file (SPEC-113, part 1), read when a request that submits or restarts
   * the content is sent. Left out: the queue sends no names.
   */
  readonly namesOf?: (contentId: string) => NamesOfContent
}

/** Why the host let a candidate go before the service had it (kept in memory, per key; nothing here acts on it). */
export type DropReason = "dispatch_failed" | "lookup_failed" | "overflow"

/** What the queue holds for a key now, as the view of the pipeline reads it. */
export interface Held {
  readonly where: "intake" | "retry_wait" | "submitting" | "given"
  readonly refusal?: string
}

interface Entry {
  readonly request: Request
  readonly operationId: string
  readonly finish: (result: ClientResult) => void
}

interface Job {
  readonly key: string
  readonly digest: string
  readonly path: string
  /** The first entry is the one whose request is submitted; the others share its outcome. */
  readonly entries: Array<Entry>
  readonly controller: AbortController
  readonly limitMs: number
  documentLimit: boolean
  state: "intake" | "delayed" | "submitting" | "submitted" | "observing" | "ended"
  entered: number
  retryAt?: number
  attempt: number
  generation: number
  prepared?: Prepared
  baseline?: number | undefined
  workStartedAt?: number
  cancelRetry?: (() => void) | undefined
  /** The reason of the last refusal that put the job into its wait. */
  lastRefusal?: string
  /** Hinted versions of the same bytes that waited for this job to end (SPEC-022): admitted again when it does. */
  readonly deferred: Array<Extract<Request, { readonly kind: "watch" }>>
}

/** A describe-only restart asked for through `reprocess`: the job that carries it, and what the service has said of it. */
interface DescribeAsk {
  /** While this job is held the ask is the host's to re-send to any child; once it has ended, the child it last went to decides. */
  readonly job: Job
  acknowledged: boolean
  /** The epoch the version had when asked: the acknowledgement's baseline, or until it comes the first epoch a read saw. */
  epoch: number | undefined
  /** The count of answers (see `answers`) at the acknowledgement: only a read that started after it may call the row dropped. */
  answeredAt: number
}

/** How long `reprocess` waits for the service to acknowledge a restart before it answers a retryable refusal. */
export const REPROCESS_ACK_MS = 20_000
const beforeSubmit = channel("knowledge-os.pipeline.before-submit")
const outcomes = channel("knowledge-os.pipeline.result")
// A lookup is made for every current version at each worker start: only its failures are logged.
const quietOf = (log: typeof pipelineTrace) => (fn: string, block: string, fields: TraceFields, importance = 8) => {
  if (importance >= 10) log(fn, block, fields, importance)
}

function abortable<A>(task: Promise<A>, signal: AbortSignal): Promise<A> {
  return new Promise<A>((resolve, reject) => {
    const cancel = () => reject(signal.reason)
    signal.addEventListener("abort", cancel, { once: true })
    task.then(resolve, reject).finally(() => signal.removeEventListener("abort", cancel))
    if (signal.aborted) cancel()
  })
}

/** A first-in first-out list that does not move its entries when one leaves. */
class Fifo<A> {
  #items: Array<A | undefined> = []
  #head = 0
  get length() {
    return this.#items.length - this.#head
  }
  push(item: A) {
    this.#items.push(item)
  }
  shift(): A | undefined {
    if (this.#head >= this.#items.length) return undefined
    const item = this.#items[this.#head]
    this.#items[this.#head++] = undefined
    if (this.#head > 1024 && this.#head * 2 > this.#items.length) {
      this.#items = this.#items.slice(this.#head)
      this.#head = 0
    }
    return item
  }
  clear() {
    this.#items = []
    this.#head = 0
  }
  /** What is held, in the order it will be taken. */
  *[Symbol.iterator](): Generator<A> {
    for (let index = this.#head; index < this.#items.length; index++) {
      const item = this.#items[index]
      if (item !== undefined) yield item
    }
  }
}

export interface ReconcileSummary {
  readonly versions: number
  readonly final: number
  readonly observed: number
  readonly submitted: number
  readonly lookup_failed: number
  readonly skipped: number
}

export function makePipelineQueue(pathOf: (contentId: string) => string | undefined, modelsConfigured = false,
  deps: QueueDeps = {}) {
  const clock = deps.clock ?? (() => performance.now())
  const timer = deps.timer ?? ((run: () => void, ms: number) => {
    const handle = setTimeout(run, ms)
    handle.unref()
    return () => clearTimeout(handle)
  })
  // The lines of this queue run in promise callbacks and timers, outside any fiber: each names the queue's workspace.
  const log = traceFor(deps.workspace)
  const quiet = quietOf(log)
  // What the diagnostics channels' subscribers filter by (SPEC-102): the queue's workspace, else the fiber's, else `-`.
  const workspace = deps.workspace ?? runningWorkspaceId() ?? "-"
  const makeClient = deps.makeClient ?? ((connection, isQuiet) => makePipelineClient({
    origin: connection.origin, token: connection.token, trace: isQuiet ? quiet : log, quiet: isQuiet
  }))
  // Fixed by the models file's check of each start (SPEC-064), before the worker that can use it is ready.
  let documentLimit = modelsConfigured ? limits.model : limits.plain

  let client: PipelineClientLike | undefined
  let lookupClient: PipelineClientLike | undefined
  let closed: string | undefined
  // Counts the workers this queue has seen ready; a submission started under an earlier one is stale.
  let generation = 0
  let generationEnded = new AbortController()
  // One short question to the worker about itself, not about a digest: it ends with the caller, with this worker or after 1.5 seconds.
  const ofTheWorker = (operationId: string, signal: AbortSignal): PipelineClientContext => ({
    digest: "0".repeat(64), operationId, signal: AbortSignal.any([signal, generationEnded.signal]),
    deadline: Date.now() + 1500, markBaseline: () => {}
  })
  let overflowed = false
  let lastError: { at: string; reason: string } | null = null
  function rememberFailure(reason: string) {
    const safe = retryable.has(reason) || ["dispatch_failed", "lookup_failed", "overflow", "deadline", "invalid_response"].includes(reason)
    lastError = { at: new Date().toISOString(), reason: safe ? reason : "handoff_failed" }
  }
  // For the view of the pipeline (SPEC-030): read-only to it, and nothing the queue does depends on them.
  const admissionCount = new Map<string, number>()
  // Digests with an admitted describe-only restart whose request has not ended (SPEC-114); the token tells a newer ask from an older one.
  const askedDescribe = new Map<string, DescribeAsk>()
  // Counts the service's answers to describe-only asks, so a status read can say whether it began before or after one.
  let answerCount = 0
  const drops = new Map<string, DropReason>()
  const submissionIds = new Map<string, { readonly id: string; readonly generation: number }>()
  const submissionKey = (digest: string, hint: string | undefined) => `${digest}:${hint ?? ""}`
  let reconciledGeneration = -1
  let submitting = 0
  // What this server process has handled by digest (a request for it was admitted, hand-off or explicit: a lost reply
  // to an `again` may still have queued its restart, and a missed report is worse than a repeated one), and what it has
  // reported by digest and epoch. A refusal of a request settles no epoch, and a failure that judged none (a dropped
  // restart at its baseline included) records none.
  // The cost: a refused or dropped explicit request on a digest this process never otherwise handled can make one
  // later reconcile report that digest's already-final epoch once more. Nothing is kept on disk: see DEC-024.
  const handled = new Set<string>()
  const reported = new Set<string>()
  let workerStartedAt: string | undefined
  const jobs = new Map<string, Job>()
  const intake = new Fifo<Job>()
  // Final reports and explicit operations do not wait behind the background admission window.
  const priorityIntake = new Fifo<Job>()
  const delayed = new Set<Job>()
  const toObserve = new Fifo<Job>()
  // Versions the service has settled already: their reports do not wait behind versions still to be converted.
  const toReport = new Fifo<Job>()
  const observing = new Set<Job>()

  const identityOf = (job: Pick<Job, "digest" | "baseline">, entry: Entry) => ({
    operationId: entry.operationId, digest: job.digest, request: entry.request, baseline: job.baseline
  })

  const trace = (block: string, identity: { operationId: string; digest: string; request: Request; baseline?: number | undefined },
    fields: TraceFields = {}, importance = 8) =>
    log("PipelineQueue", block, {
      operation_id: identity.operationId,
      digest: identity.digest,
      mode: identity.request.kind,
      baseline: identity.baseline,
      ...(identity.request.kind !== "again" && identity.request.registration !== undefined
        ? { file_id: identity.request.registration.fileId, pass_run: identity.request.registration.run,
          text_candidate: identity.request.registration.textCandidate, media_candidate: identity.request.registration.mediaCandidate,
          format: identity.request.registration.format }
        : {}),
      ...fields
    }, importance)

  const jobTrace = (block: string, job: Job, fields: TraceFields = {}, importance = 8) =>
    trace(block, identityOf(job, job.entries[0]!), fields, importance)

  const failure = (job: Pick<Job, "digest" | "baseline">, reason: string, retry = false): Extract<ClientResult, { ok: false }> =>
    ({ ok: false, digest: job.digest, ...(job.baseline === undefined ? {} : { baseline: job.baseline }), reason, retryable: retry })

  const outcomeFields = (result: ClientResult): TraceFields => result.ok
    ? { ok: true, epoch: result.epoch, unit: result.unit, item_id: result.itemId,
      markdown_sha256: result.markdownSha256, body_sha256: result.bodySha256,
      describe_unit: result.describeUnit, describe_state: result.describe.state, describe_reason: result.describe.reason,
      describe_model: result.describe.model }
    : { ok: false, reason: result.reason, retryable: "retryable" in result ? result.retryable : undefined,
      epoch: result.epoch }

  function makeEntry(request: Request, digest: string, baseline: number | undefined) {
    let complete!: (result: ClientResult) => void
    const outcome = new Promise<ClientResult>((resolve) => { complete = resolve })
    const operationId = randomUUID()
    let finished = false
    const entry: Entry = {
      request, operationId,
      finish(result) {
        if (finished) return
        finished = true
        if (!result.ok && result.waiting) {
          // Release only the observation slot. Nothing is reported as a
          // terminal outcome, so a later reconciliation can verify it again.
          trace("OBSERVATION_HELD", { operationId, digest, request, baseline }, { epoch: result.epoch, reason: result.reason })
          // Who asked for a restart is told that it was taken and that its result comes later; a watch has nobody to tell.
          if (request.kind !== "watch") complete(result)
          return
        }
        // A failure that is only the host's loss of sight (a transport failure, a passed limit) leaves the version
        // owed a report: the service goes on with it, and a later reconciliation finds its result.
        // A failure settles the epoch it judged; a refusal of a request, which judged none, settles nothing.
        if (!result.ok && result.epoch === undefined) rememberFailure(result.reason)
        if (result.ok) reported.add(`${digest}:${result.epoch}`)
        else if (!result.retryable && result.epoch !== undefined) reported.add(`${digest}:${result.epoch}`)
        trace("OUTCOME", { operationId, digest, request, baseline }, outcomeFields(result))
        if (outcomes.hasSubscribers) outcomes.publish({
          workspace, operationId, result, ...(request.kind === "watch" ? { registration: request.registration } : {})
        })
        complete(result)
      }
    }
    return { entry, outcome }
  }

  // The state of a job as it is now: it changes while a call is awaited.
  const stateOf = (job: Job): Job["state"] => job.state

  const waiting = () => intake.length + priorityIntake.length + delayed.size

  function endJob(job: Job, result: ClientResult) {
    if (job.state === "ended") return
    job.state = "ended"
    job.cancelRetry?.()
    if (jobs.get(job.key) === job) jobs.delete(job.key)
    delayed.delete(job)
    observing.delete(job)
    for (const entry of job.entries) entry.finish(result)
    // A hinted version that waited for this job is offered again, now as a request of its own.
    for (const waiting of job.deferred) admit(waiting.registration.contentId, waiting, "deferred")
    pump()
  }

  /** The service is gone: the observation leaves host memory, and reconciliation finds its version again. */
  function suspend(job: Job) {
    if (job.state === "ended") return
    jobTrace("OBSERVATION_SUSPENDED", job, { reason: "child_exited", observed: job.state === "observing" })
    job.controller.abort()
    job.cancelRetry?.()
    job.state = "ended"
    if (jobs.get(job.key) === job) jobs.delete(job.key)
    observing.delete(job)
    delayed.delete(job)
    for (const entry of job.entries) {
      if (entry.request.kind !== "watch") entry.finish(failure(job, "child_exited", true))
    }
    // The primary job had reached the service. The deferred versions had not, so keep them in intake across exit.
    for (const waiting of job.deferred) admit(waiting.registration.contentId, waiting, "deferred")
  }

  const limitOf = (job: Job) => job.documentLimit ? documentLimit : job.limitMs

  function context(job: Job): PipelineClientContext {
    const primary = job.entries[0]!
    return {
      holdMedia: deps.holdMedia === true && primary.request.kind === "watch",
      digest: job.digest,
      operationId: primary.operationId,
      signal: job.controller.signal,
      clock,
      // The limit runs from the start of the service's work, not before: until then there is none.
      get deadline() {
        return job.workStartedAt === undefined ? Infinity : job.workStartedAt + limitOf(job)
      },
      markBaseline: (baseline: number) => { job.baseline = baseline },
      ...(deps.namesOf === undefined ? {} : { names: () => deps.namesOf!(`sha256:${job.digest}`) }),
      ...(primary.request.kind === "again" && primary.request.renewal === true ? { renewal: true } : {}),
      acknowledged: (info) => {
        const asked = primary.request
        if (asked.kind === "again") asked.acknowledge?.({ ok: true, baseline: info.baseline, epoch: info.epoch })
      },
      markKind: (kind: string | null) => {
        if (kind !== null && kind !== "media" && primary.request.kind !== "watch" &&
            !("registration" in primary.request && primary.request.registration?.mediaCandidate)) {
          job.documentLimit = true
        }
      },
      workStarted: () => job.workStartedAt !== undefined,
      markWorkStarted: () => {
        if (job.workStartedAt !== undefined) return
        job.workStartedAt = clock()
        jobTrace("LIMIT_STARTED", job, { limit_ms: limitOf(job) })
      }
    }
  }

  function retryAfter(job: Job, reason: string) {
    job.attempt += 1
    rememberFailure(reason)
    job.lastRefusal = reason
    const delayMs = Math.min(firstRetryMs * 2 ** (job.attempt - 1), longestRetryMs)
    job.state = "delayed"
    job.entered = clock()
    job.retryAt = job.entered + delayMs
    delayed.add(job)
    jobTrace("SUBMIT_RETRY_SCHEDULED", job, { delay_ms: delayMs, attempt: job.attempt, reason })
    job.cancelRetry = timer(() => {
      job.cancelRetry = undefined
      if (job.state !== "delayed") return
      delayed.delete(job)
      requeue(job)
      pump()
    }, delayMs)
  }

  function requeue(job: Job) {
    job.state = "intake"
    job.entered = clock()
    const request = job.entries[0]!.request
    const lane = request.kind !== "watch" || request.lookup?.final ? priorityIntake : intake
    lane.push(job)
  }

  async function submitJob(job: Job, active: PipelineClientLike) {
    submitting += 1
    job.state = "submitting"
    job.generation = generation
    const primary = job.entries[0]!
    const request = primary.request
    const ctx = context(job)
    let prepared: Prepared | undefined
    try {
      const signal = job.controller.signal
      if (request.kind === "watch" && request.lookup !== undefined) {
        prepared = await abortable(active.observeFrom(ctx, request.lookup), signal)
      } else if (request.kind === "watch") {
        const { registration } = request
        if (registration.mediaCandidate) {
          jobTrace("MEDIA_CANDIDATE_SELECTED", job)
        } else if (registration.textCandidate) {
          jobTrace("TEXT_CANDIDATE_SELECTED", job)
        } else {
          // A format by its name, or no hint at all: the service decides the file by its bytes.
          jobTrace("CANDIDATE_SELECTED", job, { kind: registration.format ?? "-" })
        }
        const pauses: Array<Promise<unknown>> = []
        if (beforeSubmit.hasSubscribers) {
          beforeSubmit.publish({ workspace, digest: job.digest, waitUntil: (pause: Promise<unknown>) => pauses.push(pause) })
        }
        if (pauses.length > 0) await abortable(Promise.all(pauses), signal)
        signal.throwIfAborted()
        if (job.generation === generation && !registration.mediaCandidate) {
          remember(submissionIds, submissionKey(job.digest, hintOf(registration)), { id: ctx.operationId, generation }, deps.trackedLimit)
        }
        prepared = await abortable(active.submit(job.path, ctx, registration.textCandidate, registration.mediaCandidate,
          registration.format), signal)
      } else if (request.kind === "again") {
        prepared = await abortable(active.again(ctx, request.step), signal)
      } else {
        prepared = await abortable(active.recover(job.path, ctx, request.baseline, request.registration?.textCandidate,
          request.registration?.mediaCandidate, request.registration?.format), signal)
      }
    } catch (error) {
      if (stateOf(job) === "ended" || job.controller.signal.aborted) return
      jobTrace("DISPATCH_FAILED", job, { error_class: errorClassOf(error) }, 10)
      // Only a hand-off the host let go of is a drop; a failed `again` or `recover` is answered to its caller.
      if (job.entries[0]!.request.kind === "watch") remember(drops, job.key, "dispatch_failed", deps.trackedLimit)
      return endJob(job, failure(job, "dispatch_failed", true))
    } finally {
      submitting -= 1
      // A suspended description can free the last slot after a new child became ready.
      if (stateOf(job) === "ended" && request.kind === "again" && request.step === "describe") pump()
    }
    if (stateOf(job) === "ended") return
    // A worker that has come and gone since the submission started took it with it.
    if (job.generation !== generation || client !== active) {
      // The client captured the baseline immediately before the non-idempotent POST.
      // The old child may have opened an epoch. Only observe it on recovery.
      if (request.kind === "again" && request.step === "describe" && job.baseline !== undefined) {
        suspend(job)
        return pump()
      }
      if (request.kind === "watch" && deps.reconcile !== undefined) {
        // The worker may have committed the receipt before the host got its reply. Reconcile the durable item
        // on the new worker before sending a fresh request. Deferred registrations are still held by the host.
        suspend(job)
        if (client !== undefined) deps.reconcile()
        return pump()
      }
      requeue(job)
      return pump()
    }
    const refused = prepared.refused
    if (refused !== undefined && request.kind === "again") {
      request.acknowledge?.({ ok: false, reason: refused.reason, retryable: refused.retryable === true })
    }
    if (refused !== undefined) {
      if (request.kind === "watch" && retryable.has(refused.reason)) {
        retryAfter(job, refused.reason)
        return pump()
      }
      return endJob(job, refused)
    }
    job.prepared = prepared
    job.state = "submitted"
    // Only a submission the service acknowledged is a SUBMITTED: a version looked up and observed was not submitted.
    if (!(request.kind === "watch" && request.lookup !== undefined)) jobTrace("SUBMITTED", job, { attempt: job.attempt + 1 })
    const settled = request.kind === "watch" && request.lookup?.final === true
    ;(settled ? toReport : toObserve).push(job)
    pump()
  }

  function observe(job: Job) {
    job.state = "observing"
    observing.add(job)
    const via = job.entries[0]!.request.kind === "watch" && job.entries[0]!.request.lookup !== undefined ? "reconcile" : "submit"
    jobTrace("OBSERVATION_STARTED", job, { observing: observing.size, via })
    const generationOfJob = job.generation
    const settle = (result: ClientResult) => {
      if (job.state === "ended") return
      // The worker died under the observation: the exit is about to be noticed, and the observation with it.
      if (!result.ok && result.reason === "transport_failed" && generationOfJob === generation && closed === undefined) {
        timer(() => {
          if (job.state === "ended") return
          if (generationOfJob === generation) endJob(job, result)
        }, 500)
        return
      }
      endJob(job, result)
    }
    job.prepared!().then(settle, () => {
      if (!job.controller.signal.aborted) settle(failure(job, "observer_failed", true))
    })
  }

  function pump() {
    const active = client
    if (active === undefined || closed !== undefined) return
    while (observing.size < observerLimit) {
      const job = toReport.shift() ?? toObserve.shift()
      if (job === undefined) break
      if (job.state !== "submitted") continue
      observe(job)
    }
    while (submitting < submissionLimit) {
      const job = priorityIntake.shift() ?? (toObserve.length + submitting < pendingObservationLimit ? intake.shift() : undefined)
      if (job === undefined) break
      if (job.state !== "intake") continue
      void submitJob(job, active)
    }
    if (overflowed && waiting() === 0 && submitting === 0) {
      overflowed = false
      log("PipelineQueue", "HANDOFF_DRAINED", { reason: "after_overflow" })
      deps.reconcile?.()
    }
  }

  const otherLane = (key: string) => key.endsWith(":media") ? key.slice(0, -":media".length) : key + ":media"
  const explicit = (job: Job) => job.entries[0]!.request.kind !== "watch"
  const blockingWatch = (key: string) => {
    const other = jobs.get(otherLane(key))
    return other !== undefined && explicit(other) ? other : jobs.get(key)
  }
  const needsOwnSubmission = (job: Job, key: string, registration: Registration) => {
    const primary = job.entries[0]!.request
    return hasKind(registration) && (job.key !== key || primary.kind !== "watch" || hintOf(registration) !== hintOf(primary.registration))
  }

  /** Puts a request into the intake. A watch gets no answer; another request gets its outcome. */
  function admit(contentId: string, request: Request, origin: "handoff" | "reconcile" | "explicit" | "upload" | "deferred"): Promise<ClientResult> | undefined {
    const digest = contentHash(contentId)
    const path = pathOf(contentId)
    const baseline = request.kind === "recover" ? request.baseline : undefined
    const { entry, outcome } = makeEntry(request, digest ?? "-", baseline)
    const identity = { operationId: entry.operationId, digest: digest ?? "-", request, baseline }
    const rejected = (reason: string, retry: boolean) => {
      trace("OFFER_REJECTED", identity, { reason, retryable: retry })
      entry.finish({ ok: false, digest: digest ?? "-", ...(baseline === undefined ? {} : { baseline }), reason, retryable: retry })
      return request.kind === "watch" ? undefined : outcome
    }
    if (closed !== undefined) return rejected(closed, true)
    if (digest === undefined || path === undefined) return rejected("invalid_content_id", false)
    // Every admission, in either lane: the digest counts it, forgets that it was let go, and the view forgets what it
    // kept for it, all before this call returns.
    remember(admissionCount, digest, (admissionCount.get(digest) ?? 0) + 1, deps.trackedLimit)
    drops.delete(digest)
    drops.delete(digest + ":media")
    deps.admitted?.(digest)
    const mediaCandidate = "registration" in request && request.registration?.mediaCandidate === true
    const key = mediaCandidate ? digest + ":media" : digest
    if (request.kind === "watch") {
      const blocker = blockingWatch(key)
      if (blocker !== undefined) {
        // A new hint needs a submission of its own. An explicit restart works on the old item and cannot give it
        // the new name's kind. When the blocker finishes, the host submits the waiting version.
        const shared_operation_id = blocker.entries[0]!.operationId
        if (needsOwnSubmission(blocker, key, request.registration)) {
          const hint = mediaCandidate ? "media" : hintOf(request.registration)
          trace("LINK_DEFERRED", identity, { shared_operation_id, hint, origin })
          blocker.deferred.push(request)
          return undefined
        }
        if (explicit(blocker)) return rejected("digest_busy", true)
        trace("LINKED", identity, { shared_operation_id, origin })
        blocker.entries.push(entry)
        return undefined
      }
    } else if (jobs.has(key) || jobs.has(otherLane(key))) return rejected("digest_busy", true)
    if (request.kind === "watch" && waiting() >= (deps.intakeLimit ?? intakeLimit)) {
      // The version is not kept; the next drain of the intake runs a reconciliation, which finds it from the Lake.
      overflowed = true
      remember(drops, key, "overflow", deps.trackedLimit)
      trace("HANDOFF_OVERFLOW", identity, { intake: waiting(), limit: intakeLimit, origin }, 10)
      return undefined
    }
    // A watched document's limit is read when its work starts (`limitOf`), not copied now: the models file's check of
    // a start may come after this version is handed over, and the limit it gives must apply (SPEC-064).
    const documentJob = !mediaCandidate && request.kind === "watch"
    const limitMs = documentJob ? limits.plain : limits.media
    const job: Job = {
      key, digest, path, entries: [entry], controller: new AbortController(), limitMs, documentLimit: documentJob,
      state: "intake", entered: 0, attempt: 0, generation, baseline, deferred: []
    }
    jobs.set(key, job)
    handled.add(digest)
    requeue(job)
    trace(request.kind === "watch" ? "HANDOFF_ENQUEUED" : "OFFER", identity,
      { intake: waiting(), limit_ms: documentJob ? undefined : limitMs, origin, observe_only: request.kind === "watch" && request.lookup !== undefined })
    pump()
    return request.kind === "watch" ? undefined : outcome
  }

  const sleep = (ms: number, signal: AbortSignal) => new Promise<void>((resolve) => {
    const cancel = timer(resolve, ms)
    const done = () => { cancel(); resolve() }
    if (signal.aborted) return done()
    signal.addEventListener("abort", done, { once: true })
  })

  /** The service's state for the digest, retried with the submission's waits while the worker stays ready. */
  async function lookupOnce(registration: Registration, signal: AbortSignal): Promise<{ readonly snapshot: Snapshot | undefined } | undefined> {
    const digest = contentHash(registration.contentId)
    const active = lookupClient
    if (digest === undefined || active === undefined) return undefined
    for (let attempt = 0; !signal.aborted && closed === undefined && lookupClient === active; attempt++) {
      try {
        const ctx: PipelineClientContext = {
          digest, operationId: randomUUID(), deadline: Infinity, signal, clock, markBaseline: () => {}
        }
        return { snapshot: await active.lookup(ctx, true) }
      } catch (error) {
        const reason = error instanceof Error && "reason" in error ? String(error.reason) : "unexpected"
        if (signal.aborted || closed !== undefined || lookupClient !== active) {
          // The worker went away, or the host is stopping, under the lookup: it is cancelled, not given up.
          log("PipelineQueue", "LOOKUP_CANCELLED", { digest, attempt: attempt + 1, reason }, 8)
          return undefined
        }
        // A transport failure is retried while the worker is ready. Any other failure, such as a reply the host
        // cannot decode, is no sign that waiting helps: it gets a few tries, then counts as a lookup that failed.
        if (!retryable.has(reason) && attempt + 1 >= otherFailureTries) {
          log("PipelineQueue", "LOOKUP_GAVE_UP", { digest, attempt: attempt + 1, reason }, 10)
          remember(drops, registration.mediaCandidate ? digest + ":media" : digest, "lookup_failed", deps.trackedLimit)
          return undefined
        }
        const delayMs = Math.min(firstRetryMs * 2 ** attempt, longestRetryMs)
        log("PipelineQueue", "LOOKUP_RETRY_SCHEDULED", { digest, delay_ms: delayMs, attempt: attempt + 1, reason }, 9)
        await sleep(delayMs, signal)
      }
    }
    return undefined
  }

  /**
   * Whether the host owes the log a report of a final version the service has settled: this server process
   * handled the digest and has not reported that epoch, or the epoch became final after the worker started.
   * A version final before this worker started that this process never handled was reported by an earlier run.
   */
  function owesReport(digest: string, snapshot: Snapshot) {
    if (reported.has(`${digest}:${snapshot.epoch}`)) return false
    if (handled.has(digest)) return true
    const ended = [snapshot.stages.convert.at, snapshot.stages.describe.at].filter((at): at is string => at !== undefined).sort().at(-1)
    return workerStartedAt !== undefined && ended !== undefined && ended >= workerStartedAt
  }

  /**
   * Asks the service about every current version of the watched folders, and puts what it lacks into the
   * intake: no lookup for the same digest and lane twice. A digest the service has no item for is
   * submitted, an item of an unknown kind under a hinted placement is submitted with its hint, an item
   * that is not final is observed from the lookup, a final one is only counted.
   */
  async function reconcile(registrations: ReadonlyArray<Registration>, outer: AbortSignal,
    options: { readonly complete?: boolean; readonly uploads?: number; readonly byCurrentName?: number } = {}): Promise<ReconcileSummary> {
    const started = performance.now()
    const startedGeneration = generation
    const signal = AbortSignal.any([outer, generationEnded.signal])
    const lanes = new Map<string, Registration>()
    let skipped = 0
    for (const registration of registrations) {
      const digest = contentHash(registration.contentId)
      const path = pathOf(registration.contentId)
      if (digest === undefined || path === undefined) {
        skipped += 1
        continue
      }
      const key = registration.mediaCandidate ? digest + ":media" : digest
      // Every current version is offered; for one key a hinted registration is kept over an unhinted one.
      const kept = lanes.get(key)
      if (kept === undefined || (hintOf(kept) === undefined && hintOf(registration) !== undefined)) {
        lanes.set(key, registration)
      }
    }
    const counts = { final: 0, observed: 0, submitted: 0, lookup_failed: 0, reported: 0 }
    // What the host already holds for a key. `answered`: the job in hand was submitted with this
    // registration's hint (or the registration needs none). `other`: the job in hand carries another hint or is an
    // explicit request on the old item, so the current name's registration needs a submission of its own.
    const heldFor = (key: string, registration: Registration): "none" | "answered" | "other" => {
      const held = blockingWatch(key)
      if (held === undefined) return "none"
      return needsOwnSubmission(held, key, registration) ? "other" : "answered"
    }
    // Keeps a registration with the current name behind a job carrying an older one: admit logs LINK_DEFERRED and
    // submits it as origin=deferred once that job ends.
    const deferBehind = (contentId: string, registration: Registration, held: "answered" | "other") => {
      if (held === "other") admit(contentId, { kind: "watch", registration }, "reconcile")
      counts.observed += 1
    }
    const todo = [...lanes.entries()]
    let next = 0
    const one = async () => {
      while (next < todo.length) {
        const [key, registration] = todo[next++]!
        const held = heldFor(key, registration)
        if (held !== "none") {
          deferBehind(registration.contentId, registration, held)
          continue
        }
        const found = await lookupOnce(registration, signal)
        if (found === undefined) {
          counts.lookup_failed += 1
          continue
        }
        drops.delete(key)
        const taken = heldFor(key, registration)
        if (taken !== "none") {
          // The hand-off, or another reconciliation, took the digest while it was being looked up: no second report.
          deferBehind(registration.contentId, registration, taken)
          continue
        }
        const { snapshot } = found
        // A version whose name tells its kind — a format's suffix, or a recording's own lane — is never left on an
        // item of no kind, nor behind a submission of its bytes made under a name that tells nothing. Such a
        // submission answers with no item yet while the service takes its bytes in, and the item it creates is of no
        // kind; the service promotes it at take-in, so the file renamed to a registered name is converted at the
        // first worker start (SPEC-022, AC-7). A recording's lane is its own, but the item it lands on is the same.
        const beingTakenIn = snapshot !== undefined && snapshot.item_id === null
        if (snapshot === undefined || (hasKind(registration) && (beingTakenIn || snapshot.kind === "unknown"))) {
          counts.submitted += 1
          if (snapshot !== undefined) {
            // An item the service holds as unsupported, under a name that now has a hint: it is converted by its kind.
            log("PipelineQueue", "RECONCILE_FOUND", {
              digest: contentHash(registration.contentId), epoch: snapshot.epoch, final: snapshot.final, owed: true,
              resubmitted: true
            })
          }
          admit(registration.contentId, { kind: "watch", registration }, "reconcile")
        } else if (snapshot.final) {
          counts.final += 1
          const digest = contentHash(registration.contentId)!
          const owed = owesReport(digest, snapshot)
          log("PipelineQueue", "RECONCILE_FOUND", { digest, epoch: snapshot.epoch, final: true, owed })
          if (owed) {
            counts.reported += 1
            admit(registration.contentId, { kind: "watch", registration, lookup: snapshot }, "reconcile")
          }
        } else if (reported.has(`${contentHash(registration.contentId)}:${snapshot.epoch}`)) {
          // The hand-off's own observation reported this epoch while the lookup was out: the snapshot is stale.
          counts.observed += 1
        } else {
          counts.observed += 1
          log("PipelineQueue", "RECONCILE_FOUND", {
            digest: contentHash(registration.contentId), epoch: snapshot.epoch, final: false, owed: true
          })
          admit(registration.contentId, { kind: "watch", registration, lookup: snapshot }, "reconcile")
        }
      }
    }
    await Promise.all(Array.from({ length: Math.min(lookupsAtOnce, todo.length) }, one))
    // Reconciliation offers every current candidate: once it has passed them all under this worker, a candidate that
    // nobody holds and the service does not know was never offered.
    // Only a reconciliation of every current candidate says that none was passed by.
    if (options.complete !== false && !signal.aborted && startedGeneration === generation && client !== undefined) {
      reconciledGeneration = generation
    }
    const summary: ReconcileSummary = { versions: todo.length, ...counts, skipped }
    log("PipelineQueue", "RECONCILED", {
      ...summary, uploads: options.uploads ?? 0, by_current_name: options.byCurrentName ?? 0, aborted: signal.aborted, elapsed_ms: Math.round(performance.now() - started)
    }, 9)
    return summary
  }

  return {
    /** The hand-off: in memory, at once, with no wait and no way to fail the pass. */
    enqueue(registration: Registration, origin: "handoff" | "upload" = "handoff") {
      admit(registration.contentId, { kind: "watch", registration }, origin)
    },
    async again(contentId: string) {
      return await admit(contentId, { kind: "again" }, "explicit")
    },
    /**
     * An `again` for a status screen: answers when the service has acknowledged the restart (its baseline, and its
     * epoch once restarted) or refused it. The outcome is observed and reported by the queue as for any `again`.
     */
    async reprocess(contentId: string, step: "full" | "describe", renewal = false): Promise<Acknowledgement> {
      let acknowledge!: (answer: Acknowledgement) => void
      const acknowledged = new Promise<Acknowledgement>((resolve) => { acknowledge = resolve })
      const request: Request = { kind: "again", step, renewal, acknowledge }
      const outcome = admit(contentId, request, "explicit")
      // SPEC-114: a describe-only restart this call put into the queue is an ask the view can show as waiting. It is kept by the
      // service's own facts (see `askedAgain`), not by the host's watch: a watch that ends in a retryable way (a passed limit,
      // a transport fault) leaves it, since the service still holds the request. A call the queue refused as busy owns no ask.
      const askedDigest = contentHash(contentId)
      const job = askedDigest === undefined ? undefined : jobs.get(askedDigest)
      if (step === "describe" && outcome !== undefined && askedDigest !== undefined && job?.entries[0]?.request === request) {
        const ask: DescribeAsk = { job, acknowledged: false, epoch: undefined, answeredAt: 0 }
        askedDescribe.set(askedDigest, ask)
        const end = () => { if (askedDescribe.get(askedDigest) === ask) askedDescribe.delete(askedDigest) }
        // Over with a result, or refused for good. A retryable end is only the host losing sight of a request the service holds:
        // it counts as answered, so the first read that sees the row final at the same epoch ends the ask.
        void outcome.then((result) => {
          if (result.ok || result.retryable !== true) return end()
          // A read that started before this point may still see the row as it was: only a later read may end the ask.
          if (!ask.acknowledged) ask.answeredAt = ++answerCount
          ask.acknowledged = true
        }, end)
        void acknowledged.then((answer) => {
          // A refusal ends the ask, except a lost reply: the service may hold a request whose answer did not arrive.
          if (!answer.ok) {
            if (answer.reason !== "transport_failed" && answer.reason !== "request_timeout") end()
            return
          }
          // An acknowledgement that carries the new epoch opens it: the version is no longer only asked for. One without an
          // epoch means the service queued the request behind other work: the baseline is the epoch asked about.
          if (typeof answer.epoch === "number") return end()
          ask.acknowledged = true
          ask.epoch = answer.baseline
          ask.answeredAt = ++answerCount
        })
      }
      // A request the queue refuses at once, or that fails before the service answers, ends here as a refusal.
      const ended = outcome?.then((result): Acknowledgement => result.ok
        ? { ok: true, baseline: result.baseline ?? 0, epoch: result.epoch }
        : { ok: false, reason: result.reason, retryable: result.retryable === true })
      // A request still held in the host (intake, retry wait) when the time runs out answers a retryable refusal; it stays
      // admitted and is delivered when the worker can take it, as every admitted `again` is.
      let cancel: (() => void) | undefined
      const late = new Promise<Acknowledgement>((resolve) => {
        cancel = timer(() => resolve({ ok: false, reason: "not_acknowledged", retryable: true }), REPROCESS_ACK_MS)
      })
      try {
        const reply = await Promise.race([acknowledged, ...(ended === undefined ? [] : [ended]), late])
        // A failed preliminary read sends nothing. A lost reply after that read may conceal
        // a committed restart. Use the same uncertain outcome as an acknowledgement timeout
        // so an agent's reservation stays in the ledger. A definite refusal still releases it.
        if (!reply.ok && step === "describe" && job?.entries[0]?.request === request && job.baseline !== undefined &&
            (["request_timeout", "transport_failed", "invalid_response", "child_exited", "dispatch_failed"].includes(reply.reason) ||
              reply.reason === closed)) {
          jobTrace("DESCRIPTION_ACK_UNCERTAIN", job, { reason: reply.reason, baseline: job.baseline }, 9)
          return { ok: false, reason: "not_acknowledged", retryable: true }
        }
        return reply
      } finally {
        cancel?.()
      }
    },
    /** What the host itself holds before the service has the version, in the host's order, without changing anything. */
    hostError: () => lastError,
    hostHealth() {
      const now = clock()
      const groups = buckets()
      for (const job of jobs.values()) {
        if (job.state === "delayed") {
          const reason = job.lastRefusal && retryable.has(job.lastRefusal) ? job.lastRefusal : "retry"
          groups.add("dispatch", "retry_wait", reason, job.attempt, now - job.entered, (job.retryAt ?? now) - now)
        } else if (job.state === "submitting") {
          groups.add("dispatch", "running", "submitting", job.attempt + 1, 0)
        } else if (job.state === "intake") {
          groups.add("dispatch", client ? "eligible" : "held", !client ? "worker_unavailable" : job.attempt ? "retry" : "queued",
            job.attempt, now - job.entered)
        }
      }
      return groups.read()
    },
    workerHealth: (operationId: string, signal: AbortSignal) => lookupClient?.health?.(ofTheWorker(operationId, signal)),
    waitingKeys: (operationId: string, signal: AbortSignal) => lookupClient?.waitingKeys?.(ofTheWorker(operationId, signal)),
    olderFiles: (operationId: string, signal: AbortSignal, whenIdle: boolean) => lookupClient?.olderFiles?.(ofTheWorker(operationId, signal), whenIdle),
    holdings(): Array<{ readonly digest: string; readonly phase: "intake" | "retry_wait" | "submitting"; readonly reason?: string }> {
      // In the order they will be sent: what is in flight, then the intake in its order, then the retry waits.
      const found: Array<{ readonly digest: string; readonly phase: "intake" | "retry_wait" | "submitting"; readonly reason?: string }> = []
      for (const job of jobs.values()) if (job.state === "submitting") found.push({ digest: job.digest, phase: "submitting" })
      const seen = new Set<Job>()
      for (const lane of [priorityIntake, intake]) {
        for (const job of lane) {
          if (job.state !== "intake" || seen.has(job)) continue
          seen.add(job)
          found.push({ digest: job.digest, phase: "intake" })
        }
      }
      for (const job of delayed) {
        if (job.state === "delayed") found.push({ digest: job.digest, phase: "retry_wait", ...(job.lastRefusal === undefined ? {} : { reason: job.lastRefusal }) })
      }
      return found
    },
    /** The host's drop records: the keys it let go of, with the reason. */
    drops: (): Array<{ readonly key: string; readonly reason: DropReason }> => [...drops].map(([key, reason]) => ({ key, reason })),
    async recover(contentId: string, baseline?: number) {
      return await admit(contentId, { kind: "recover", ...(baseline === undefined ? {} : { baseline }) }, "explicit")
    },
    async recoverWatch(registration: Registration) {
      return await admit(registration.contentId, { kind: "recover", registration }, "explicit")
    },
    reconcile,
    /** What the queue holds for the key, including the submission a version with a hint shares. */
    held(key: string, fileId?: string, hasHint = false): Held | undefined {
      const job = jobs.get(key)
      // Reconciliation keeps one representative per key. Other current names with a hint in the same lane
      // receive its result too, so they are also waiting while its submission is deferred.
      const media = key.endsWith(":media")
      if (fileId !== undefined && blockingWatch(key)?.deferred.some(({ registration }) =>
        (registration.mediaCandidate === true) === media && (registration.fileId === fileId || hasHint))) {
        return { where: "intake" }
      }
      if (job === undefined || job.state === "ended") return undefined
      switch (job.state) {
        case "intake": return { where: "intake" }
        case "delayed": return { where: "retry_wait", ...(job.lastRefusal === undefined ? {} : { refusal: job.lastRefusal }) }
        case "submitting": return { where: "submitting" }
        default: return { where: "given" }
      }
    },
    /** The number of answers the service has given to describe-only asks; a status read takes it before it starts. */
    answers: (): number => answerCount,
    /** Whether a describe-only restart of the digest was admitted by `reprocess` and its request has not ended (SPEC-114). */
    askedAgain(
      digest: string,
      seen?: { readonly epoch: number; readonly final: boolean; readonly running: boolean; readonly started?: number }
    ): boolean {
      const ask = askedDescribe.get(digest)
      if (ask === undefined) return false
      // An unsent job stays in intake. A sent request belongs to its original child.
      if (jobs.get(digest) !== ask.job || ask.job.state === "ended") {
        if (ask.job.generation !== generation) { askedDescribe.delete(digest); return false }
      }
      if (seen === undefined) return true
      ask.epoch ??= seen.epoch
      // The epoch opened (the row moved past the one asked about), or the service dropped the request it acknowledged (a row
      // final at the epoch asked about, read after the acknowledgement): the ask is over.
      if (seen.epoch > ask.epoch || ask.acknowledged && seen.final && (seen.started ?? Infinity) >= ask.answeredAt) {
        askedDescribe.delete(digest)
        return false
      }
      return seen.epoch === ask.epoch && !seen.running
    },
    /** How many times the digest has been admitted by this process, in either lane. */
    admissions: (digest: string) => admissionCount.get(digest) ?? 0,
    submissionId(digest: string, hint: string | undefined) {
      const sent = submissionIds.get(submissionKey(digest, hint))
      return sent?.generation === generation ? sent.id : undefined
    },
    dropRecord: (key: string): DropReason | undefined => drops.get(key),
    generation: () => generation,
    /** The current worker's reconciliation has finished. */
    reconciledThisWorker: () => client !== undefined && reconciledGeneration === generation,
    /** The quiet client of the current worker, with its generation; none while there is no ready worker. */
    reader: (): { readonly client: PipelineClientLike; readonly generation: number } | undefined =>
      lookupClient === undefined || closed !== undefined ? undefined : { client: lookupClient, generation },
    /** Whether a page or text job is configured, as the check of the start now under way says. */
    setModelsConfigured(configured: boolean) {
      documentLimit = configured ? limits.model : limits.plain
    },
    ready(connection: { readonly origin: string; readonly token: string; readonly startedAt?: string | undefined }) {
      if (closed !== undefined) return
      workerStartedAt = connection.startedAt
      generation += 1
      generationEnded = new AbortController()
      client = makeClient(connection, false)
      lookupClient = makeClient(connection, true)
      // A new worker: refusals so far were its predecessor's, so every wait starts again.
      for (const job of delayed) {
        job.cancelRetry?.()
        job.cancelRetry = undefined
        job.attempt = 0
        requeue(job)
      }
      delayed.clear()
      pump()
    },
    /** The worker exited or failed to start. Observations leave host memory; the intake stays. */
    exited(reason: string) {
      if (closed !== undefined) return
      const wasReady = client !== undefined
      client = undefined
      lookupClient = undefined
      generation += 1
      generationEnded.abort()
      let suspended = 0
      for (const job of [...jobs.values()]) {
        const watch = job.entries[0]!.request.kind === "watch"
        const lostReply = job.lastRefusal === "request_timeout" || job.lastRefusal === "transport_failed"
        const request = job.entries[0]!.request
        const sentDescription = job.state === "submitting" && request.kind === "again" &&
          request.step === "describe" && job.baseline !== undefined
        if (sentDescription || job.state === "submitted" || job.state === "observing" ||
            (watch && lostReply && deps.reconcile !== undefined && job.state !== "submitting")) {
          suspend(job)
          suspended += 1
        }
      }
      log("PipelineQueue", "CHILD_UNAVAILABLE", {
        reason, was_ready: wasReady, suspended, intake: waiting(), submitting
      }, 9)
    },
    close(reason: string) {
      if (closed !== undefined) return
      closed = reason
      log("PipelineQueue", "INTAKE_STOPPED", {
        reason, intake: waiting(), observing: observing.size, submitting
      }, 9)
      generationEnded.abort()
      for (const job of jobs.values()) {
        job.cancelRetry?.()
        job.controller.abort()
        if (job.state === "observing" || job.state === "submitted") jobTrace("CANCELLED", job, { reason })
        for (const entry of job.entries) {
          if (entry.request.kind !== "watch") entry.finish(failure(job, reason, true))
        }
        job.state = "ended"
      }
      jobs.clear()
      intake.clear()
      priorityIntake.clear()
      toObserve.clear()
      toReport.clear()
      delayed.clear()
      observing.clear()
    }
  }
}
