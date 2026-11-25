// The implementation of `PipelineView` (SPEC-030, DEC-030): it reads what the host holds in memory, asks the service
// about a version only when the host's own state says the service is the authority, keeps only final answers (no
// bodies), and changes nothing the hand-off owns. It is built from plain dependencies so that a test can give it fakes;
// `Pipeline.layer` gives it the real queue, supervisor, Lake copy and blob store.
import { contentHash } from "@knowledge-os/lake/File"
import type { FileFacts } from "@knowledge-os/lake/queries"
import { Effect, Schema } from "effect"
import { createHash, randomUUID } from "node:crypto"
import { placementOf, registrationFor, type HandOffRules } from "./FolderWatch.ts"
import { errorClassOf, type PipelineClientContext } from "./PipelineClient.ts"
import { pipelineTrace, type SupervisorEvent } from "./PipelineProcess.ts"
import type { Acknowledgement, Held, PipelineClientLike } from "./PipelineQueue.ts"
import type { Registration } from "./PipelineQueue.ts"
import { ItemRow as ItemRowSchema, type ItemRow, type Snapshot } from "./PipelineResult.ts"
import {
  type Availability, ContentId, type Health, InvalidRequest, type ItemLog, type ItemsPage, NoteUnavailable, type NoteRead,
  PipelineReadError, type PipelineView, type QueueEntry, type QueueView, ReprocessRefused, type ReprocessAccepted,
  type ServiceRow, type ServiceView, type StatesAnswer, type VersionRef, type VersionView
} from "./PipelineView.ts"

const maxVersions = 200
const maxRequests = 8
const folderListEveryMs = 2_000
// The view's per-digest memory (prefix verdicts, `not_offered` verdicts) is bounded like the kept finals: the oldest
// entry goes first, and a forgotten verdict is only judged again.
const maxVerdicts = 100_000
const remember = <K, V>(map: Map<K, V>, key: K, value: V, limit: number) => {
  map.delete(key)
  map.set(key, value)
  while (map.size > limit) map.delete(map.keys().next().value as K)
}
const retryable = new Set(["transport_failed", "request_timeout", "door_busy", "queue_full", "stopping"])
const isContentId = Schema.is(ContentId)

/** What the view reads of the host's queue. */
export interface ViewQueue {
  readonly held: (key: string) => Held | undefined
  readonly admissions: (digest: string) => number
  readonly dropRecord: (key: string) => "dispatch_failed" | "lookup_failed" | "overflow" | undefined
  readonly generation: () => number
  readonly reconciledThisWorker: () => boolean
  readonly reader: () => { readonly client: PipelineClientLike; readonly generation: number } | undefined
}

export interface ViewDeps {
  readonly availability: () => Availability
  readonly queue: ViewQueue
  /** The server's copy of the Lake: the file's current version and placement. */
  readonly fileOf: (fileId: string) => FileFacts | undefined
  /** The IDs of the folders the server watches now. */
  readonly watchedFolders: () => Promise<ReadonlyArray<string>>
  readonly blobPath: (contentId: string) => string | undefined
  readonly hasBlob: (contentId: string) => Promise<boolean>
  /** Whether the blob at the path starts like a PDF; throws when it cannot be read. */
  readonly hasPdfPrefix: (path: string) => Promise<boolean>
  /** The folder watch's two pass counters: passes that began their hand-off step, and passes that ended it. */
  readonly passes: () => { readonly started: number; readonly handedOff: number }
  readonly clock?: () => number
  /** The supervisor's own history, for `health` (the view adds the availability). */
  readonly health: () => { readonly serverStartedAt: string; readonly workerStartedAt: string | null; readonly starts: number; readonly events: ReadonlyArray<SupervisorEvent> }
  /** What the host holds before the service has the version, in the host's order. */
  readonly holdings: () => ReadonlyArray<{ readonly digest: string; readonly phase: "intake" | "retry_wait" | "submitting"; readonly reason?: string }>
  readonly drops: () => ReadonlyArray<{ readonly key: string; readonly reason: "dispatch_failed" | "lookup_failed" | "overflow" }>
  /** An `again` through the queue: answers when the service acknowledged or refused it. */
  readonly reprocess: (contentId: string, step: "full" | "describe") => Promise<Acknowledgement>
  /** Offers one version as reconciliation does: lookup, then submit or observe. */
  readonly reoffer: (registration: Registration) => Promise<unknown>
  /** What the host keeps of the files uploaded in the app (UploadNames.ts): the name the rule is asked about, and the record's state. */
  readonly uploads: {
    readonly nameFor: (fileId: string) => string
    readonly hasRow: (fileId: string) => boolean
    /** Whether the first read of the record has ended. */
    readonly read: () => boolean
  }
  /** The hand-off rules the predicate uses; the host's own unless a test gives others. */
  readonly rules?: HandOffRules
  /** The most prefix and `not_offered` verdicts the view keeps; a test lowers it. */
  readonly verdictLimit?: number
}

type Failed = { readonly kind: "failure"; readonly reason: string; readonly retryable: boolean; readonly errorClass?: string | undefined }
type Reading = { readonly kind: "answer"; readonly snapshot: Snapshot | undefined } | Failed

type Known = Extract<ServiceView, { known: true }>

/** The host's decision about one version, and what `states` needs to finish it. */
interface Decision {
  readonly handOff: VersionView["handOff"]
  /** A failure of the version itself, which keeps it out of the lookup. */
  readonly failure?: { readonly reason: string; readonly retryable: boolean }
  /** The file is an upload. */
  readonly upload?: boolean
  /** An upload that is no candidate and that nobody holds: the service's `null` makes it `not_a_candidate`. */
  readonly probe?: boolean
}

/**
 * At most `max` tasks at once. A freed slot goes straight to the first waiter, so that a newcomer who arrives in the
 * same instant cannot take it first (which would let a waiter, woken afterwards, make one more than `max`).
 */
export function makeLimiter(max: number) {
  let active = 0
  const waiting: Array<() => void> = []
  return async <A>(task: () => Promise<A>): Promise<A> => {
    if (active >= max) await new Promise<void>((resolve) => waiting.push(resolve))
    else active += 1
    try {
      return await task()
    } finally {
      const next = waiting.shift()
      if (next === undefined) active -= 1
      else next()
    }
  }
}

export function makePipelineViewService(deps: ViewDeps) {
  const clock = deps.clock ?? (() => Date.now())
  const { queue } = deps
  const prefixVerdicts = new Map<string, boolean>()
  // Candidates nobody offered, by digest: stamped with the admission count and the worker's generation.
  const notOffered = new Map<string, { readonly admissions: number; readonly generation: number }>()
  let folders: { readonly at: number; readonly list: Promise<ReadonlyArray<string>> } | undefined
  let lastFolders: ReadonlyArray<string> = []

  const limited = makeLimiter(maxRequests)

  // The watched folders, read at most once in two seconds and shared by concurrent calls.
  const watched = () => {
    const now = clock()
    if (folders === undefined || now - folders.at >= folderListEveryMs) {
      const list = deps.watchedFolders().then((value) => (lastFolders = value), () => lastFolders)
      folders = { at: now, list }
    }
    return folders.list
  }

  // What the view remembers by digest is the `not_offered` verdict only: nothing of the service's answers is kept.
  const forget = (digest: string) => {
    notOffered.delete(digest)
  }

  const heldAny = (digest: string) => queue.held(digest) ?? queue.held(digest + ":media")
  const verdictValid = (digest: string) => {
    const verdict = notOffered.get(digest)
    return verdict !== undefined && verdict.admissions === queue.admissions(digest) && verdict.generation === queue.generation()
  }
  // The three things that make a candidate "never offered": no admission, no job, the worker's reconciliation done.
  const neverOffered = (digest: string) =>
    queue.admissions(digest) === 0 && heldAny(digest) === undefined && queue.reconciledThisWorker()

  /** Whether the pipeline would be offered this content: the host's own predicate, the blob read once per content. */
  async function candidate(path: string, contentId: string): Promise<"candidate" | "not_a_candidate" | "blob_unreadable"> {
    const placement = placementOf(path, deps.rules)
    if (placement.textCandidate || placement.mediaCandidate) return "candidate"
    const known = prefixVerdicts.get(contentId)
    if (known !== undefined) return known ? "candidate" : "not_a_candidate"
    const blob = deps.blobPath(contentId)
    if (blob === undefined) return "blob_unreadable"
    try {
      const pdf = await deps.hasPdfPrefix(blob)
      remember(prefixVerdicts, contentId, pdf, deps.verdictLimit ?? maxVerdicts)
      return pdf ? "candidate" : "not_a_candidate"
    } catch {
      return "blob_unreadable"
    }
  }

  /** What a held job says of its version. */
  const saidBy = (job: Held): VersionView["handOff"] =>
    job.where === "given" ? { kind: "given" }
      : { kind: "held", where: job.where, ...(job.refusal === undefined ? {} : { refusal: job.refusal }) }

  /**
   * Where the host's hand-off of the version stands, decided in the order of the specification. An upload (a file in
   * no folder) is decided like a watched file, by the name it was uploaded with (`uploads.nameFor`) and its bytes;
   * it is never `not_watched`. `probe` marks an upload that is no candidate by name or bytes and that nobody holds:
   * only the service's `null` makes it `not_a_candidate`, so it is `given` here and joins the call's one lookup.
   */
  async function decide(ref: VersionRef, digest: string): Promise<Decision> {
    const file = deps.fileOf(ref.fileId)
    if (file === undefined) return { handOff: { kind: "unknown_version" } }
    if (file.version?.contentId !== ref.contentId && !(await deps.hasBlob(ref.contentId))) return { handOff: { kind: "unknown_version" } }
    const upload = file.folderId === null
    if (!upload && (file.gone || file.path === null || !(await watched()).includes(file.folderId!))) {
      return { handOff: { kind: "not_handed_over", reason: "not_watched" } }
    }
    if (upload && !deps.uploads.read() && !deps.uploads.hasRow(ref.fileId)) {
      return { handOff: { kind: "given" }, failure: { reason: "upload_names_unread", retryable: true } }
    }
    const name = upload ? deps.uploads.nameFor(ref.fileId) : file.path!
    const verdict = await candidate(name, ref.contentId)
    if (verdict === "blob_unreadable") return { handOff: { kind: "not_handed_over", reason: verdict }, upload }
    if (verdict !== "candidate") {
      if (!upload) return { handOff: { kind: "not_handed_over", reason: verdict } }
      // A job held for either key answers as that job says: its own, waiting for the dispatcher's prefix check, or a duplicate's.
      const job = heldAny(digest)
      if (job !== undefined) return { handOff: saidBy(job), upload }
      return { handOff: { kind: "given" }, upload, probe: true }
    }
    const key = placementOf(name, deps.rules).mediaCandidate ? digest + ":media" : digest
    const job = queue.held(key)
    if (job !== undefined) return { handOff: saidBy(job), upload }
    const dropped = queue.dropRecord(key)
    if (dropped !== undefined) return { handOff: { kind: "dropped", reason: dropped }, upload }
    if (verdictValid(digest)) return { handOff: { kind: "dropped", reason: "not_offered" }, upload }
    return { handOff: { kind: "given" }, upload }
  }

  const failureOf = (error: unknown): Failed => {
    const reason = error instanceof Error && "reason" in error ? String((error as { reason: unknown }).reason) : "unexpected"
    return { kind: "failure", reason, retryable: retryable.has(reason), errorClass: errorClassOf(error) }
  }

  const contextFor = (digest: string): PipelineClientContext => ({
    digest, operationId: randomUUID(), deadline: Infinity, signal: new AbortController().signal,
    clock: () => performance.now(), markBaseline: () => {}
  })

  /** One read of the service for the digest (its whole snapshot, for `note`). */
  async function read(digest: string): Promise<Reading> {
    const reader = queue.reader()
    if (reader === undefined) return { kind: "failure", reason: "pipeline_unavailable", retryable: true }
    try {
      const snapshot = await limited(() => reader.client.lookup(contextFor(digest)))
      return { kind: "answer", snapshot }
    } catch (error) {
      return failureOf(error)
    }
  }

  /** One request for a status read; a failure is the caller's to name. */
  async function statusRead<A>(task: (client: PipelineClientLike) => Promise<A>): Promise<{ readonly ok: true; readonly value: A } | Failed> {
    const reader = queue.reader()
    if (reader === undefined) return { kind: "failure", reason: "pipeline_unavailable", retryable: true }
    try {
      return { ok: true, value: await limited(() => task(reader.client)) }
    } catch (error) {
      return failureOf(error)
    }
  }

  const stage = (value: Snapshot["stages"]["describe"]) => ({
    state: value.state,
    ...(value.reason === undefined ? {} : { reason: value.reason }),
    ...(value.model === undefined ? {} : { model: value.model }),
    ...(value.at === undefined ? {} : { at: value.at })
  })
  const convertStage = (value: Snapshot["stages"]["convert"]) => ({
    ...stage(value), ...(value.pages === undefined ? {} : { pages: value.pages })
  })

  /** The service's row of an item (or of a submission that has none yet), in the view's own naming. */
  const serviceRow = (row: ItemRow): ServiceRow => ({
    itemId: row.item_id,
    sha256: row.sha256,
    contentId: `sha256:${row.sha256}`,
    kind: row.kind,
    epoch: row.epoch,
    receivedAt: row.received_at,
    final: row.final,
    state: row.state,
    stage: row.stage,
    reason: row.reason,
    convert: convertStage(row.stages.convert),
    describe: stage(row.stages.describe),
    activity: row.activity,
    running: row.running,
    position: row.position,
    attempts: row.attempts,
    lost: row.lost,
    note: row.note,
    previousNote: row.previous_note,
    refusal: row.refusal === null ? null : { reason: row.refusal.reason, ...(row.refusal.hint === undefined ? {} : { hint: row.refusal.hint }) }
  })

  /** One row of a service answer, decoded on its own: `undefined` for a row that does not fit the contract. */
  const decodeRow = (raw: unknown): ItemRow | undefined => {
    try {
      return Schema.decodeUnknownSync(ItemRowSchema)(raw)
    } catch {
      return undefined
    }
  }

  const knownOf = (row: ItemRow): Known => ({
    known: true,
    itemId: row.item_id,
    epoch: row.epoch,
    kind: row.kind,
    final: row.final,
    state: row.state,
    stage: row.stage,
    reason: row.reason,
    convert: convertStage(row.stages.convert),
    describe: stage(row.stages.describe),
    note: row.note,
    running: row.running,
    activity: row.activity,
    position: row.position,
    attempts: row.attempts,
    lost: row.lost,
    previousNote: row.previous_note
  })

  const logFailure = (digest: string | undefined, failure: Failed) =>
    pipelineTrace("PipelineView", "VIEW_READ_FAILED", {
      digest, reason: failure.reason, retryable: failure.retryable, error_class: failure.errorClass
    }, 10)

  const availability = Effect.sync(() => deps.availability())

  const states: PipelineView["Service"]["states"] = Effect.fn("PipelineView.states")(function*(versions: ReadonlyArray<VersionRef>) {
    if (versions.length === 0) return yield* new InvalidRequest({ reason: "empty" })
    if (versions.length > maxVersions) return yield* new InvalidRequest({ reason: "too_many" })
    for (const [index, version] of versions.entries()) {
      if (!isContentId(version.contentId)) return yield* new InvalidRequest({ reason: "invalid_content_id", index })
    }
    // Before the Lake copy is read for this call: a version seen there was committed by a pass that had handed it off by
    // now, unless a pass was in that step at this moment or begins one during the call.
    const passesBefore = deps.passes()
    const answer = deps.availability()
    const logged = new Set<string>()
    // Whatever goes wrong with one version (the Lake copy, the blob store) is that version's failure, never the call's.
    const guarded = async (ref: VersionRef): Promise<Decision | { readonly direct: VersionView }> => {
      const digest = contentHash(ref.contentId)!
      try {
        return await decide(ref, digest)
      } catch (error) {
        if (!logged.has(digest)) {
          logged.add(digest)
          logFailure(digest, { ...failureOf(error), reason: "unexpected", retryable: true })
        }
        return { direct: { contentId: ref.contentId, handOff: { kind: "unknown_version" }, failure: { reason: "unexpected", retryable: true } } }
      }
    }
    const decided = yield* Effect.promise(() => Promise.all(versions.map(guarded)))
    const costs = (view: (typeof decided)[number]) => !("direct" in view) && view.failure === undefined &&
      (view.handOff.kind === "given" || (view.handOff.kind === "held" && view.handOff.where === "submitting"))
    // One request for every version the service is the authority for, when it can be asked.
    const asked = answer.state === "ready"
      ? [...new Set(versions.filter((_, index) => costs(decided[index]!)).map((ref) => contentHash(ref.contentId)!))]
      : []
    const eligible = new Map(asked.map((digest) => [digest, neverOffered(digest) && passesBefore.started === passesBefore.handedOff]))
    const reading = asked.length === 0 ? undefined : yield* Effect.promise(() => statusRead((client) => client.lookupMany(contextFor(asked[0]!), asked)))
    const byDigest = new Map<string, ItemRow | null | { readonly refused: string }>()
    const unreadableRows = new Set<string>()
    if (reading !== undefined && "ok" in reading) {
      reading.value.rows.forEach((raw, index) => {
        if (raw === null) return void byDigest.set(asked[index]!, null)
        if (raw !== null && typeof raw === "object" && "refused" in raw && typeof (raw as { refused: unknown }).refused === "string" && !("sha256" in raw)) {
          return void byDigest.set(asked[index]!, { refused: (raw as { refused: string }).refused })
        }
        const decoded = decodeRow(raw)
        if (decoded === undefined) unreadableRows.add(asked[index]!)
        else byDigest.set(asked[index]!, decoded)
      })
    }
    const out = versions.map((ref, index): VersionView => {
      const view = decided[index]!
      if ("direct" in view) return view.direct
      const handOff = view.handOff
      if (view.failure !== undefined) return { contentId: ref.contentId, handOff, failure: view.failure }
      if (!costs(view) || reading === undefined) return { contentId: ref.contentId, handOff }
      const digest = contentHash(ref.contentId)!
      if ("kind" in reading) {
        if (!logged.has(digest) && reading.reason !== "pipeline_unavailable") {
          logged.add(digest)
          logFailure(digest, reading)
        }
        return { contentId: ref.contentId, handOff, failure: { reason: reading.reason, retryable: reading.retryable } }
      }
      if (unreadableRows.has(digest)) {
        return { contentId: ref.contentId, handOff, failure: { reason: "invalid_response", retryable: false } }
      }
      const row = byDigest.get(digest)
      if (row !== null && row !== undefined && "refused" in row) {
        return { contentId: ref.contentId, handOff, failure: { reason: row.refused, retryable: false } }
      }
      if (row === null || row === undefined) {
        // The service has no item. An upload that is no candidate is then not a candidate, and no more is said.
        if (view.probe === true) return { contentId: ref.contentId, handOff: { kind: "not_handed_over", reason: "not_a_candidate" } }
        // A candidate nobody holds, once the worker's reconciliation has passed it by, was never offered. The three
        // conditions are checked again now that the answer is in. An upload counts only with its row: its hand-off puts
        // the row in memory in the step that enqueues it, so an upload not yet handed over is never taken for dropped.
        const passesAfter = deps.passes()
        if (handOff.kind === "given" && eligible.get(digest) === true && neverOffered(digest)
          && (view.upload !== true || deps.uploads.hasRow(ref.fileId))
          && passesAfter.started === passesBefore.started && passesAfter.handedOff === passesBefore.handedOff) {
          remember(notOffered, digest, { admissions: queue.admissions(digest), generation: queue.generation() }, deps.verdictLimit ?? maxVerdicts)
          return { contentId: ref.contentId, handOff: { kind: "dropped", reason: "not_offered" } }
        }
        return { contentId: ref.contentId, handOff, service: { known: false } }
      }
      return { contentId: ref.contentId, handOff, service: knownOf(row) }
    })
    const result: StatesAnswer = { availability: answer, versions: out }
    return result
  })

  const note: PipelineView["Service"]["note"] = Effect.fn("PipelineView.note")(function*(contentId: string) {
    if (!isContentId(contentId)) return yield* new NoteUnavailable({ reason: "invalid_content_id", retryable: false })
    const current = deps.availability()
    if (current.state !== "ready") {
      return yield* new NoteUnavailable({ reason: "pipeline_unavailable", retryable: true, availability: current })
    }
    const digest = contentHash(contentId)!
    const result = yield* Effect.promise(() => read(digest))
    if (result.kind === "failure") {
      if (result.reason !== "pipeline_unavailable") logFailure(digest, result)
      return yield* new NoteUnavailable({
        reason: result.reason === "source_digest_mismatch" ? "note_digest_mismatch" : result.reason, retryable: result.retryable
      })
    }
    const snapshot = result.snapshot
    if (snapshot === undefined || snapshot.note === null) return { found: false } as NoteRead
    const { markdown, sha256 } = snapshot.note
    if (snapshot.sha256 !== digest || createHash("sha256").update(markdown).digest("hex") !== sha256) {
      return yield* new NoteUnavailable({ reason: "note_digest_mismatch", retryable: false })
    }
    return {
      found: true, epoch: snapshot.epoch, final: snapshot.final, sha256, markdown, describe: stage(snapshot.stages.describe)
    } as NoteRead
  })

  // ---- the reads of a status screen: one request each, passed through ------------------------------------------------

  const limitOf = (limit: number | undefined, fallback: number) => limit ?? fallback
  const checkLimit = (limit: number): InvalidRequest | undefined =>
    limit < 1 ? new InvalidRequest({ reason: "empty" }) : limit > 1000 ? new InvalidRequest({ reason: "too_many" }) : undefined

  /** The answer of a status read, or the failure of its call (logged once). */
  const through = <A, B>(digest: string | undefined, task: (client: PipelineClientLike) => Promise<A>, map: (value: A) => B) =>
    Effect.gen(function*() {
      const current = deps.availability()
      if (current.state !== "ready") {
        return yield* new PipelineReadError({ reason: "pipeline_unavailable", retryable: true, availability: current })
      }
      const reading = yield* Effect.promise(() => statusRead(task))
      if ("kind" in reading) {
        if (reading.reason !== "pipeline_unavailable") logFailure(digest, reading)
        return yield* new PipelineReadError({ reason: reading.reason, retryable: reading.retryable })
      }
      return map(reading.value)
    })

  const items: PipelineView["Service"]["items"] = Effect.fn("PipelineView.items")(function*(page) {
    const limit = limitOf(page.limit, 200)
    const invalid = checkLimit(limit)
    if (invalid !== undefined) return yield* invalid
    const after = page.after ?? 0
    return yield* through(undefined, (client) => client.listItems(contextFor("0".repeat(64)), after, limit), (reply): ItemsPage => {
      // One row that does not fit the contract is reported by itself; the page and its other rows stay.
      const unreadable: Array<{ sha256?: string; itemId?: string; reason: "invalid_row" }> = []
      const read = (raw: unknown): ServiceRow | undefined => {
        const decoded = decodeRow(raw)
        if (decoded !== undefined) return serviceRow(decoded)
        const seen = raw !== null && typeof raw === "object" ? raw as Record<string, unknown> : {}
        unreadable.push({
          ...(typeof seen.sha256 === "string" ? { sha256: seen.sha256 } : {}),
          ...(typeof seen.item_id === "string" ? { itemId: seen.item_id } : {}), reason: "invalid_row"
        })
        return undefined
      }
      const rows = reply.rows.map(read).filter((row): row is ServiceRow => row !== undefined)
      const queued = reply.queued.map(read).filter((row): row is ServiceRow => row !== undefined)
      return {
        availability: deps.availability(), rows, queued, unreadable,
        refused: (reply.refused ?? []).map((entry) => ({ sha256: entry.sha256, refused: entry.refused, ...(entry.hint === undefined ? {} : { hint: entry.hint }) })),
        refusedMore: reply.refused_more ?? false,
        next: reply.next, more: reply.more, head: reply.head, counts: reply.counts
      }
    })
  })

  const queueRead: PipelineView["Service"]["queue"] = Effect.fn("PipelineView.queue")(function*(limit) {
    const size = limitOf(limit, 200)
    const invalid = checkLimit(size)
    if (invalid !== undefined) return yield* invalid
    return yield* through(undefined, (client) => client.serviceQueue(contextFor("0".repeat(64)), size), (reply): QueueView => ({
      availability: deps.availability(),
      running: reply.running === null ? null : {
        contentId: `sha256:${reply.running.sha256}`, itemId: reply.running.item_id, step: reply.running.step, epoch: reply.running.epoch
      },
      takingIn: reply.taking_in === null ? null : {
        contentId: `sha256:${reply.taking_in.sha256}`, ...(reply.taking_in.hint === undefined ? {} : { hint: reply.taking_in.hint }),
        ...(reply.taking_in.item_id === undefined ? {} : { itemId: reply.taking_in.item_id })
      },
      // What the host itself holds comes first, in the order it will send it, then its drops, then the service's order;
      // the limit applies to the whole list.
      entries: [
        ...deps.holdings().map((held): QueueEntry => ({
          where: "host", contentId: `sha256:${held.digest}`, phase: held.phase, ...(held.reason === undefined ? {} : { reason: held.reason })
        })),
        ...deps.drops().map(({ key, reason }): QueueEntry => ({
          where: "host", contentId: `sha256:${key.split(":")[0]}`, phase: "dropped", reason
        })),
        ...reply.entries.filter((entry) => entry.sha256 !== null).map((entry): QueueEntry => ({
          where: "service", position: entry.position, contentId: `sha256:${entry.sha256}`, kind: entry.kind,
          ...(entry.item_id === undefined ? {} : { itemId: entry.item_id }), ...(entry.step === undefined ? {} : { step: entry.step })
        }))
      ].slice(0, size),
      hostTotal: deps.holdings().length + deps.drops().length,
      serviceTotal: reply.total,
      total: deps.holdings().length + deps.drops().length + reply.total
    }))
  })

  const log: PipelineView["Service"]["log"] = Effect.fn("PipelineView.log")(function*(contentId, page) {
    if (!isContentId(contentId)) return yield* new InvalidRequest({ reason: "invalid_content_id" })
    const limit = limitOf(page?.limit, 200)
    const invalid = checkLimit(limit)
    if (invalid !== undefined) return yield* invalid
    const digest = contentHash(contentId)!
    return yield* through(digest, (client) => client.itemLog(contextFor(digest), page?.after ?? 0, limit), (reply): ItemLog => ({
      contentId, itemId: reply.item_id, row: "refused" in reply.row ? { refused: reply.row.refused } : serviceRow(reply.row), events: reply.events,
      units: reply.units.map((unit) => ({
        unit: unit.unit, epoch: unit.epoch, step: unit.step, startedAt: unit.started_at, ended: unit.ended,
        ...(unit.outcome === undefined ? {} : { outcome: unit.outcome }), ...(unit.reason === undefined ? {} : { reason: unit.reason }),
        ...(unit.ms === undefined ? {} : { ms: unit.ms })
      })),
      next: reply.next, more: reply.more
    }))
  })

  const changes: PipelineView["Service"]["changes"] = Effect.fn("PipelineView.changes")(function*(after, limit) {
    const size = limitOf(limit, 200)
    const invalid = checkLimit(size)
    if (invalid !== undefined) return yield* invalid
    return yield* through(undefined, (client) => client.feed(contextFor("0".repeat(64)), after, size), (reply) => reply)
  })

  const health = Effect.sync((): Health => ({ availability: deps.availability(), ...deps.health() }))

  const reprocess: PipelineView["Service"]["reprocess"] = Effect.fn("PipelineView.reprocess")(function*(contentId, step) {
    if (!isContentId(contentId)) return yield* new InvalidRequest({ reason: "invalid_content_id" })
    if (deps.availability().state !== "ready") {
      return yield* new ReprocessRefused({ reason: "pipeline_unavailable", retryable: true })
    }
    const answer = yield* Effect.promise(() => deps.reprocess(contentId, step))
    if (!answer.ok) return yield* new ReprocessRefused({ reason: answer.reason, retryable: answer.retryable })
    return { contentId, step, baseline: answer.baseline, epoch: answer.epoch ?? null } as ReprocessAccepted
  })

  const recover: PipelineView["Service"]["recover"] = Effect.fn("PipelineView.recover")(function*(fileId) {
    type Now = { handOff: VersionView["handOff"]; file: FileFacts | undefined; failed: boolean }
    const decideNow = async (): Promise<Now> => {
      const file = deps.fileOf(fileId)
      if (file === undefined || file.version === null) return { handOff: { kind: "unknown_version" }, file, failed: false }
      const digest = contentHash(file.version.contentId)!
      const decision = await decide({ fileId, contentId: file.version.contentId }, digest)
      let handOff = decision.handOff
      // An upload that is no candidate is told so only by the service's `null`: one lookup, as `states` makes it.
      if (decision.probe === true && deps.availability().state === "ready") {
        const reading = await read(digest)
        if (reading.kind === "answer" && reading.snapshot === undefined) handOff = { kind: "not_handed_over", reason: "not_a_candidate" }
      }
      return { handOff, file, failed: decision.failure !== undefined }
    }
    const before = yield* Effect.promise(() => decideNow().catch((): Now => ({ handOff: { kind: "unknown_version" }, file: undefined, failed: false })))
    const { file } = before
    // An upload goes by the name it was uploaded with, as reconciliation registers it.
    const placed = file === undefined ? null : file.folderId === null ? deps.uploads.nameFor(file.id) : file.path
    if (file !== undefined && file.version !== null && placed !== null && !before.failed
      && (before.handOff.kind === "given" || before.handOff.kind === "dropped")) {
      // The same offer reconciliation makes: the hand-off predicate, then lookup and submit.
      yield* Effect.promise(() => deps.reoffer(registrationFor(file.id, "recover", file.version!.contentId, placed, deps.rules)).catch(() => undefined))
    }
    const after = yield* Effect.promise(() => decideNow().then((value) => value.handOff, (): VersionView["handOff"] => ({ kind: "unknown_version" })))
    return { handOff: after }
  })

  return {
    service: { availability, states, note, health, items, queue: queueRead, log, changes, reprocess, recover } satisfies PipelineView["Service"],
    forget
  }
}
