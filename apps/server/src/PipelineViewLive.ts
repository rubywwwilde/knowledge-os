// The implementation of `PipelineView` (SPEC-030, DEC-030): it reads what the host holds in memory, asks the service
// about a version only when the host's own state says the service is the authority, keeps only final answers (no
// bodies), and changes nothing the hand-off owns. It is built from plain dependencies so that a test can give it fakes;
// `Pipeline.layer` gives it the real queue, supervisor, Lake copy and blob store.
import { contentHash } from "@knowledge-os/lake/File"
import type { FileFacts } from "@knowledge-os/lake/queries"
import { Effect, Schema } from "effect"
import { createHash, randomUUID } from "node:crypto"
import { placementOf, type HandOffRules } from "./FolderWatch.ts"
import { errorClassOf, type PipelineClientContext } from "./PipelineClient.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import type { Held, PipelineClientLike } from "./PipelineQueue.ts"
import type { Snapshot } from "./PipelineResult.ts"
import {
  type Availability, ContentId, InvalidRequest, NoteUnavailable, type NoteRead, type PipelineView,
  type ServiceView, type StatesAnswer, type VersionRef, type VersionView
} from "./PipelineView.ts"

const maxVersions = 200
const maxRequests = 8
const maxKept = 100_000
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
  /** The hand-off rules the predicate uses; the host's own unless a test gives others. */
  readonly rules?: HandOffRules
  /** The most prefix and `not_offered` verdicts the view keeps; a test lowers it. */
  readonly verdictLimit?: number
}

type Failed = { readonly kind: "failure"; readonly reason: string; readonly retryable: boolean; readonly errorClass?: string | undefined }
type Reading =
  | ({ readonly kind: "answer"; readonly snapshot: Snapshot | undefined } & { readonly keep: boolean })
  | (Failed & { readonly keep: boolean })

type Known = Extract<ServiceView, { known: true }>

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
  // Final answers by digest, no bodies; the oldest goes first.
  const finals = new Map<string, Known>()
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

  const forget = (digest: string) => {
    finals.delete(digest)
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

  /** Where the host's hand-off of the version stands, decided in the order of the specification. */
  async function decide(ref: VersionRef, digest: string): Promise<VersionView["handOff"]> {
    const file = deps.fileOf(ref.fileId)
    if (file === undefined) return { kind: "unknown_version" }
    if (file.version?.contentId !== ref.contentId && !(await deps.hasBlob(ref.contentId))) return { kind: "unknown_version" }
    if (file.folderId === null || file.gone || file.path === null || !(await watched()).includes(file.folderId)) {
      return { kind: "not_handed_over", reason: "not_watched" }
    }
    const verdict = await candidate(file.path, ref.contentId)
    if (verdict !== "candidate") return { kind: "not_handed_over", reason: verdict }
    const key = placementOf(file.path, deps.rules).mediaCandidate ? digest + ":media" : digest
    const job = queue.held(key)
    if (job !== undefined) {
      return job.where === "given" ? { kind: "given" }
        : { kind: "held", where: job.where, ...(job.refusal === undefined ? {} : { refusal: job.refusal }) }
    }
    const dropped = queue.dropRecord(key)
    if (dropped !== undefined) return { kind: "dropped", reason: dropped }
    if (verdictValid(digest)) return { kind: "dropped", reason: "not_offered" }
    return { kind: "given" }
  }

  const failureOf = (error: unknown): Failed => {
    const reason = error instanceof Error && "reason" in error ? String((error as { reason: unknown }).reason) : "unexpected"
    return { kind: "failure", reason, retryable: retryable.has(reason), errorClass: errorClassOf(error) }
  }

  /** One read of the service for the digest; the answer may be kept only if the host had nothing in flight for it. */
  async function read(digest: string): Promise<Reading> {
    const reader = queue.reader()
    if (reader === undefined) return { kind: "failure", reason: "pipeline_unavailable", retryable: true, keep: false }
    const before = queue.admissions(digest)
    const free = (): boolean => heldAny(digest) === undefined && queue.admissions(digest) === before
    const clear = free()
    const ctx: PipelineClientContext = {
      digest, operationId: randomUUID(), deadline: Infinity, signal: new AbortController().signal,
      clock: () => performance.now(), markBaseline: () => {}
    }
    try {
      const snapshot = await limited(() => reader.client.lookup(ctx))
      return { kind: "answer", snapshot, keep: clear && free() }
    } catch (error) {
      return { ...failureOf(error), keep: false }
    }
  }

  const stage = (value: Snapshot["stages"]["describe"]) => ({
    state: value.state,
    ...(value.reason === undefined ? {} : { reason: value.reason }),
    ...(value.model === undefined ? {} : { model: value.model }),
    ...(value.at === undefined ? {} : { at: value.at })
  })

  const summary = (snapshot: Snapshot): Known => {
    const worker = snapshot.workers?.[0]
    const convert = snapshot.stages.convert
    return {
      known: true,
      itemId: snapshot.item_id,
      epoch: snapshot.epoch,
      kind: snapshot.kind,
      final: snapshot.final,
      state: snapshot.state,
      stage: snapshot.stage,
      reason: snapshot.reason,
      convert: { ...stage(convert), ...(convert.pages === undefined ? {} : { pages: convert.pages }) },
      describe: stage(snapshot.stages.describe),
      note: snapshot.note === null ? null : { sha256: snapshot.note.sha256, bytes: Buffer.byteLength(snapshot.note.markdown) },
      running: snapshot.item_id !== null && worker?.item === snapshot.item_id && worker.step !== undefined ? worker.step : null
    }
  }

  const keep = (digest: string, view: Known) => {
    if (!view.final) return
    finals.delete(digest)
    finals.set(digest, view)
    while (finals.size > maxKept) finals.delete(finals.keys().next().value!)
  }

  const logFailure = (digest: string, failure: Failed) =>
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
    const reads = new Map<string, Promise<Reading>>()
    const logged = new Set<string>()
    // Whatever goes wrong with one version (the Lake copy, the blob store) is that version's failure, never the call's.
    const one = async (ref: VersionRef): Promise<VersionView> => {
      try {
        return await answerOne(ref)
      } catch (error) {
        const digest = contentHash(ref.contentId)!
        const failed = failureOf(error)
        if (!logged.has(digest)) {
          logged.add(digest)
          logFailure(digest, { ...failed, reason: "unexpected", retryable: true })
        }
        return { contentId: ref.contentId, handOff: { kind: "unknown_version" }, failure: { reason: "unexpected", retryable: true } }
      }
    }
    const answerOne = async (ref: VersionRef): Promise<VersionView> => {
      const digest = contentHash(ref.contentId)!
      const handOff = await decide(ref, digest)
      const costs = handOff.kind === "given" || (handOff.kind === "held" && handOff.where === "submitting")
      if (!costs || answer.state !== "ready") return { contentId: ref.contentId, handOff }
      const kept = finals.get(digest)
      if (kept !== undefined) return { contentId: ref.contentId, handOff, service: kept }
      const offeredNever = handOff.kind === "given" && neverOffered(digest) && passesBefore.started === passesBefore.handedOff
      let reading = reads.get(digest)
      if (reading === undefined) {
        reading = read(digest)
        reads.set(digest, reading)
      }
      const result = await reading
      if (result.kind === "failure") {
        // The shutdown window is an expected state (the reader is gone), as it is for `note`: nothing to log.
        if (!logged.has(digest) && result.reason !== "pipeline_unavailable") {
          logged.add(digest)
          logFailure(digest, result)
        }
        return { contentId: ref.contentId, handOff, failure: { reason: result.reason, retryable: result.retryable } }
      }
      if (result.snapshot === undefined) {
        // 404. A candidate nobody holds and the service does not know, once the worker's reconciliation has passed it
        // by, was never offered: the three conditions are checked again now that the answer is in.
        const passesAfter = deps.passes()
        if (offeredNever && neverOffered(digest) && passesAfter.started === passesBefore.started
          && passesAfter.handedOff === passesBefore.handedOff) {
          remember(notOffered, digest, { admissions: queue.admissions(digest), generation: queue.generation() }, deps.verdictLimit ?? maxVerdicts)
          return { contentId: ref.contentId, handOff: { kind: "dropped", reason: "not_offered" } }
        }
        return { contentId: ref.contentId, handOff, service: { known: false } }
      }
      const view = summary(result.snapshot)
      if (result.keep) keep(digest, view)
      return { contentId: ref.contentId, handOff, service: view }
    }
    const answered = yield* Effect.promise(() => Promise.all(versions.map(one)))
    const out: StatesAnswer = { availability: answer, versions: answered }
    return out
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

  return { service: { availability, states, note } satisfies PipelineView["Service"], forget }
}
