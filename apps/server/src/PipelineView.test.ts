import { createHash } from "node:crypto"
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { inMemory } from "@knowledge-os/lake/testing"
import { ConfigProvider, Effect, Layer, Schema } from "effect"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { WatchedFolders } from "./WatchedFolders.ts"
import { handOffRules, registrationFor, type HandOffRules } from "./FolderWatch.ts"
import * as Pipeline from "./Pipeline.ts"
import { disabledPipelineProcess } from "./PipelineProcess.ts"
import type { ClientResult } from "./PipelineClient.ts"
import { PipelineFailure, Snapshot as SnapshotSchema, type Snapshot } from "./PipelineResult.ts"
import { makePipelineQueue, noStatusReads, type PipelineClientLike, type Registration } from "./PipelineQueue.ts"
import { InvalidRequest, NoteUnavailable, PipelineView, type Availability } from "./PipelineView.ts"
import { jobsNotRunOf, makeLimiter, makePipelineViewService } from "./PipelineViewLive.ts"
import { processingOf } from "./ProcessingState.ts"

// ---- AC-1: the service is exported, and a composition without it does not compile -------------------------------

const needsView = Effect.gen(function*() {
  return yield* PipelineView
})
// The service has no default: a program that needs it, with no provider, cannot be run (its requirements are not `never`).
const cannotRunWithoutIt: typeof needsView extends Effect.Effect<unknown, unknown, never> ? false : true = true
const provided = needsView.pipe(Effect.provide(Pipeline.layer))
const layerProvidesIt: Extract<Effect.Services<typeof provided>, PipelineView> extends never ? true : false = true

// ---- the harness -------------------------------------------------------------------------------------------------

class Time {
  now = 0
  #timers: Array<{ at: number; run: () => void; live: boolean }> = []
  readonly clock = () => this.now
  readonly timer = (run: () => void, ms: number) => {
    const entry = { at: this.now + ms, run, live: true }
    this.#timers.push(entry)
    return () => { entry.live = false }
  }
  async settle() {
    for (let turn = 0; turn < 40; turn++) await Promise.resolve()
  }
  async advance(ms: number) {
    const end = this.now + ms
    await this.settle()
    while (true) {
      const next = this.#timers.filter((entry) => entry.live && entry.at <= end).sort((a, b) => a.at - b.at)[0]
      if (next === undefined) break
      next.live = false
      this.now = Math.max(this.now, next.at)
      next.run()
      await this.settle()
    }
    this.now = end
    await this.settle()
  }
}

const hex = (n: number) => n.toString(16).padStart(64, "0")
const contentOf = (n: number) => `sha256:${hex(n)}`
const sha = (text: string) => createHash("sha256").update(text).digest("hex")
const item = "00000000-0000-7000-8000-000000000001"
const connect = { origin: "http://127.0.0.1:1", token: "t" }

// The result of an effect as a plain value: `{ _tag: "Right", right }` or `{ _tag: "Left", left }`.
const settle = <A, E>(effect: Effect.Effect<A, E>) =>
  Effect.runPromise(effect.pipe(
    Effect.map((right) => ({ _tag: "Right" as const, right })),
    Effect.catch((left) => Effect.succeed({ _tag: "Left" as const, left }))
  ))

let lines: Array<string> = []
let spy: ReturnType<typeof vi.spyOn>
beforeEach(() => {
  lines = []
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line.startsWith("{")) lines.push(line)
    return true
  })
})
afterEach(() => spy.mockRestore())
const blocks = (block: string) => lines.filter((line) => line.includes(`"block":"${block}"`)).map((line) => JSON.parse(line) as Record<string, unknown>)

const markdown = "---\nkind: 'pdf'\n---\n\nA fictional note.\n"
const finalSnapshot = (digest: string, over: Record<string, unknown> = {}): Snapshot => ({
  sha256: digest, item_id: item, epoch: 0, kind: "pdf", final: true, state: "done", stage: "describe", reason: "described",
  workers: [{ state: "idle" }],
  stages: {
    convert: { state: "done", at: "2026-11-24T10:00:00.000000+00:00", pages: { text: 1, mixed: 0, scan: 0, blank: 0, unread: 0, model_read: 0, visual_unread: 0 } },
    describe: { state: "done", reason: "described", model: "fictional.text", at: "2026-11-24T10:00:01.000000+00:00" }
  },
  note: { markdown, sha256: sha(markdown) }, ...over
} as unknown as Snapshot)
const workingSnapshot = (digest: string, over: Record<string, unknown> = {}) => finalSnapshot(digest, {
  final: false, state: "waiting", stage: "describe", reason: "not_described",
  stages: { convert: { state: "done" }, describe: { state: "waiting", reason: "not_described" } }, ...over
})

interface FileSpec {
  readonly id: string
  readonly contentId: string
  readonly path: string | null
  readonly folderId?: string | null
  readonly gone?: boolean
  /** The object's current name: what an upload with no row is judged by. */
  readonly name?: string
}

const failure = (reason: string, status?: number) => PipelineFailure.withReason(reason, status)

const build = (rules?: HandOffRules, limits: { tracked?: number; verdicts?: number } = {}) => {
  const time = new Time()
  const dir = mkdtempSync(join(tmpdir(), "pipeline-view-"))
  const files = new Map<string, FileSpec>()
  const blobs = new Map<string, string>()
  const script = new Map<string, Snapshot | undefined | Error | (() => Promise<Snapshot | undefined>)>()
  const takeInRefusals = new Map<string, { readonly reason: string; readonly hint: string; readonly submission_id: string }>()
  const requests: Array<string> = []
  let inFlight = 0
  let peak = 0
  let delay: Promise<void> | undefined
  let availability: Availability = { state: "ready" }
  const folders = { list: ["f1"] as Array<string> }
  // The folder watch's pass counters, which a test moves by hand.
  const passes = { started: 0, handedOff: 0 }
  // The record of the uploads' names (UploadNames.ts), which a test fills by hand; `read.ended` says the first read has ended.
  const rows = new Map<string, string | null>()
  const read = { ended: true }

  let calls = 0
  // What the service answers to the status reads of a test.
  const replies: { -readonly [K in "listItems" | "serviceQueue" | "itemLog" | "feed"]?: PipelineClientLike[K] } = {}
  // The service's row for what a test scripted: a snapshot of an item, or `undefined` for no item.
  const toRow = (snapshot: Snapshot | undefined, digest: string) => {
    if (snapshot === undefined) return null
    const worker = snapshot.workers?.[0]
    const running = snapshot.item_id !== null && worker?.item === snapshot.item_id && worker.step !== undefined ? worker.step : null
    return {
      item_id: snapshot.item_id, sha256: snapshot.sha256, kind: snapshot.kind, epoch: snapshot.epoch, received_at: snapshot.item_id === null ? null : "2026-11-24T10:00:00.000000+00:00",
      final: snapshot.final, state: snapshot.state, stage: snapshot.stage, reason: snapshot.reason, stages: snapshot.stages,
      activity: snapshot.item_id === null ? "queued" : running !== null ? "running" : snapshot.final ? "idle" : "waiting",
      running, position: null, attempts: { convert: 0, describe: 0 }, lost: 0,
      note: snapshot.note === null ? null : { sha256: snapshot.note.sha256, bytes: Buffer.byteLength(snapshot.note.markdown) },
      previous_note: snapshot.previous_note === undefined ? null : { epoch: snapshot.previous_note.epoch, sha256: snapshot.previous_note.note.sha256 },
      ...(snapshot.renewing === undefined ? {} : { renewing: snapshot.renewing }), refusal: takeInRefusals.get(digest) ?? null
    }
  }
  const lookupMany = async (digests: ReadonlyArray<string>) => {
    calls += 1
    inFlight += 1
    peak = Math.max(peak, inFlight)
    try {
      if (delay !== undefined) await delay
      const rows = []
      for (const digest of digests) {
        requests.push(digest)
        const answer = script.get(digest)
        if (answer instanceof PipelineFailure && !["transport_failed", "request_timeout", "stopping", "door_busy", "queue_full"].includes(answer.reason)) {
          rows.push({ refused: answer.reason })
        } else if (answer instanceof Error) throw answer
        else rows.push(toRow(typeof answer === "function" ? await answer() : answer, digest))
      }
      return { rows } as never
    } finally {
      inFlight -= 1
    }
  }
  const lookupSpec = async (digest: string) => {
    requests.push(digest)
    calls += 1
    inFlight += 1
    peak = Math.max(peak, inFlight)
    try {
      if (delay !== undefined) await delay
      const answer = script.get(digest)
      if (answer instanceof Error) throw answer
      if (typeof answer === "function") return await answer()
      return answer
    } finally {
      inFlight -= 1
    }
  }
  const client: { -readonly [K in keyof PipelineClientLike]: PipelineClientLike[K] } = {
    submit: async () => Object.assign(async () => { throw new Error("unused") }, {}),
    again: async () => Object.assign(async () => { throw new Error("unused") }, {}),
    recover: async () => Object.assign(async () => { throw new Error("unused") }, {}),
    lookup: (ctx) => lookupSpec(ctx.digest),
    observeFrom: async () => Object.assign(() => new Promise<never>(() => {}), {}),
    ...noStatusReads,
    lookupMany: (_ctx, digests) => lookupMany(digests),
    listItems: async (...args) => { calls += 1; return await (replies.listItems ?? noStatusReads.listItems)(...args) },
    serviceQueue: async (...args) => { calls += 1; return await (replies.serviceQueue ?? noStatusReads.serviceQueue)(...args) },
    itemLog: async (...args) => { calls += 1; return await (replies.itemLog ?? noStatusReads.itemLog)(...args) },
    feed: async (...args) => { calls += 1; return await (replies.feed ?? noStatusReads.feed)(...args) }
  }
  const holder = { forget: (_digest: string) => {} }
  const queue = makePipelineQueue((id) => blobs.get(id), false, {
    clock: time.clock, timer: time.timer, makeClient: () => client, admitted: (digest) => holder.forget(digest),
    ...(limits.tracked === undefined ? {} : { trackedLimit: limits.tracked })
  })
  const view = makePipelineViewService({
    availability: () => availability,
    passes: () => ({ started: passes.started, handedOff: passes.handedOff }),
    queue,
    uploads: {
      nameFor: (id) => { const row = rows.get(id); return row === undefined ? files.get(id)?.name ?? "" : row ?? "" },
      hasRow: (id) => rows.has(id),
      read: () => read.ended
    },
    fileOf: (id) => {
      const spec = files.get(id)
      return spec === undefined ? undefined : {
        id, version: { contentId: spec.contentId, size: 1, modifiedAt: "2026-11-24T00:00:00Z" },
        folderId: spec.folderId === undefined ? "f1" : spec.folderId, path: spec.path, gone: spec.gone ?? false, mediaType: "x"
      } as never
    },
    watchedFolders: async () => folders.list,
    hasBlob: async (id) => blobs.has(id),
    clock: time.clock,
    health: () => ({ serverStartedAt: "2026-11-24T00:00:00.000Z", workerStartedAt: null, starts: 1, events: [] }),
    holdings: () => queue.holdings(),
    drops: () => queue.drops(),
    reprocess: (contentId, step) => queue.reprocess(contentId, step),
    reoffer: (registration) => queue.reconcile([registration], new AbortController().signal, { complete: false }),
    ...(rules === undefined ? {} : { rules }),
    ...(limits.verdicts === undefined ? {} : { verdictLimit: limits.verdicts })
  })
  holder.forget = view.forget

  const blob = (n: number, content: string | Buffer, ...[name]: [string?]) => {
    const path = join(dir, name ?? `blob-${n}`)
    writeFileSync(path, content)
    blobs.set(contentOf(n), path)
  }
  const file = (spec: FileSpec) => files.set(spec.id, spec)
  const states = (...refs: Array<[string, number]>) =>
    Effect.runPromise(view.service.states(refs.map(([fileId, n]) => ({ fileId, contentId: contentOf(n) }))))
  const registration = (n: number, path: string): Registration => registrationFor(`file-${n}`, "run", contentOf(n), path)
  return {
    time, files, blobs, script, takeInRefusals, passes, rows, read, calls: () => calls, replies, requests, queue, view, blob, file, states,
    registration, folders,
    peak: () => peak,
    setDelay: (promise: Promise<void> | undefined) => { delay = promise },
    setAvailability: (value: Availability) => { availability = value },
    client,
    cleanup: () => rmSync(dir, { recursive: true, force: true })
  }
}

let current: ReturnType<typeof build>
beforeEach(() => {
  current = build()
  // The worker is ready unless a test says it is not.
  current.queue.ready(connect)
})
afterEach(() => current.cleanup())
const handOffOf = async (h: ReturnType<typeof build>, id: string, n: number) => (await h.states([id, n])).versions[0]!

describe("AC-1 the exports", () => {
  it("exports the contract and a composition without the layer does not compile", () => {
    expect(layerProvidesIt).toBe(true)
    expect(cannotRunWithoutIt).toBe(true)
    expect(PipelineView.key).toBe("knowledge-os/server/PipelineView")
  })
})

describe("AC-3 the hand-off view", () => {
  it("shows a receipt's refusal to its hinted version while other versions retain the durable item", async () => {
    const h = current
    const digest = hex(1)
    const contentId = contentOf(1)
    h.blob(1, "fictional unsupported bytes")
    h.file({ id: "file-1", contentId, path: "source.docx" })
    h.file({ id: "plain", contentId, path: "source.bin" })
    h.script.set(digest, finalSnapshot(digest, {
      kind: "unknown", state: "done", stage: "convert", reason: "unsupported_source", note: null,
      stages: { convert: { state: "skipped", reason: "unsupported_source" }, describe: { state: "skipped", reason: "not_converted" } }
    }))
    h.client.submit = async () => async () => ({ ok: false, digest, reason: "changed_since_submitted" })
    await h.queue.reconcile([], new AbortController().signal)
    h.queue.enqueue(h.registration(1, "source.docx"))
    await h.time.advance(20)
    const submissionId = h.queue.submissionId(digest, "docx")!
    const refusal = { reason: "changed_since_submitted", hint: "docx" }
    h.takeInRefusals.set(digest, { ...refusal, submission_id: "00000000-0000-7000-8000-000000000099" })
    expect((await handOffOf(h, "file-1", 1)).failure).toBeUndefined()
    h.takeInRefusals.set(digest, { ...refusal, submission_id: submissionId })
    const refused = await h.states(["file-1", 1], ["plain", 1])
    expect(refused.versions[0]!.failure).toEqual({ reason: refusal.reason, retryable: false })
    expect(refused.versions[1]).toMatchObject({ service: { kind: "unknown", final: true } })
    h.script.set(digest, finalSnapshot(digest, { kind: "docx" }))
    expect((await handOffOf(h, "file-1", 1))).toMatchObject({ service: { kind: "docx", final: true } })
  })

  it("keeps the old final unknown item pollable for a hinted current name while the worker reconciles", async () => {
    const h = current
    h.file({ id: "audio", contentId: contentOf(1), path: "bell.wav" })
    h.file({ id: "plain", contentId: contentOf(1), path: "bell.bin" })
    h.script.set(hex(1), finalSnapshot(hex(1), {
      kind: "unknown", state: "done", stage: "convert", reason: "unsupported_source", note: null,
      stages: { convert: { state: "skipped", reason: "unsupported_source" }, describe: { state: "skipped", reason: "not_converted" } }
    }))
    const early = await h.states(["audio", 1], ["plain", 1])
    expect(early.versions[0]).toMatchObject({ handOff: { kind: "given" }, awaitingHandoff: true, service: { kind: "unknown", final: true } })
    expect(early.versions[1]).toMatchObject({ handOff: { kind: "given" }, service: { kind: "unknown", final: true } })
    expect(early.versions[1]!.awaitingHandoff).toBeUndefined()
    await h.queue.reconcile([], new AbortController().signal)
    const after = (await h.states(["audio", 1])).versions[0]!
    expect(after).toMatchObject({ handOff: { kind: "given" }, service: { kind: "unknown", final: true } })
    expect(after.awaitingHandoff).toBeUndefined()
  })

  it("keeps both copies pollable behind one deferred submission after reconciliation", async () => {
    const h = current
    const digest = hex(1)
    const contentId = contentOf(1)
    h.blob(1, "the same fictional text")
    h.file({ id: "file-1", contentId, path: "source.bin" })
    for (const id of ["A", "B"]) {
      h.file({ id, contentId, path: null, folderId: null })
      h.rows.set(id, `${id}.txt`)
    }
    h.script.set(digest, finalSnapshot(digest, {
      kind: "unknown", state: "done", stage: "convert", reason: "unsupported_source", note: null,
      stages: { convert: { state: "skipped", reason: "unsupported_source" }, describe: { state: "skipped", reason: "not_converted" } }
    }))
    let startObservation!: () => void
    const observing = new Promise<void>((resolve) => { startObservation = resolve })
    let finish!: (result: ClientResult) => void
    const oldObservation = new Promise<ClientResult>((resolve) => { finish = resolve })
    const submissions: Array<boolean> = []
    h.client.submit = async (_path, _ctx, text = false) => {
      submissions.push(text)
      if (text) {
        h.script.set(digest, finalSnapshot(digest, { kind: "text", epoch: 5 }))
        return () => new Promise<never>(() => {})
      }
      return () => { startObservation(); return oldObservation }
    }
    const oldRefusal = { ok: false, digest, reason: "unsupported_source" } as const
    try {
      h.queue.enqueue(h.registration(1, "source.bin"))
      await observing
      const copies = ["A", "B"].map((id) => registrationFor(id, "run", contentId, `${id}.txt`))
      const reconciliation = await h.queue.reconcile(copies, new AbortController().signal)
      expect(reconciliation).toMatchObject({ versions: 1, observed: 1, submitted: 0 })
      expect(h.queue.reconciledThisWorker()).toBe(true)
      const read = async () => {
        const { availability, versions } = await h.states(["A", 1], ["B", 1], ["file-1", 1])
        return versions.map((version) => processingOf(version, availability, undefined, h.time.clock()))
      }
      const waiting = await read()
      expect(waiting.map(({ state, final }) => [state, final])).toEqual([
        ["queued", false], ["queued", false], ["not_supported", true]
      ])
      expect(submissions).toEqual([false])
      finish(oldRefusal)
      await h.time.settle()
      const ready = await read()
      expect(submissions).toEqual([false, true])
      expect(ready.slice(0, 2)).toEqual(Array.from({ length: 2 }, () => ({
        contentId, state: "ready", final: true, note: true, noteSha256: sha(markdown), descriptionAttempts: { epoch: 5, count: 0 }
      })))
    } finally {
      h.queue.close("host_shutdown")
      finish(oldRefusal)
    }
  })

  it("offers every placement of a watched folder, whatever its name or bytes, and reads no blob (SPEC-022)", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "a", contentId: contentOf(1), path: "notes/a.txt" })
    h.blob(2, "text"); h.file({ id: "b", contentId: contentOf(2), path: "b.MD" })
    h.blob(3, "sound"); h.file({ id: "c", contentId: contentOf(3), path: "c.mp3" })
    h.blob(4, "%PDF-1.7 fictional"); h.file({ id: "d", contentId: contentOf(4), path: "d" })
    h.blob(5, "\u0089PNG fictional"); h.file({ id: "e", contentId: contentOf(5), path: "e.png" })
    h.blob(7, "bytes of no kind"); h.file({ id: "g", contentId: contentOf(7), path: "g.bin" })
    h.blobs.set(contentOf(6), join(tmpdir(), "does-not-exist-" + Math.random()))
    h.file({ id: "f", contentId: contentOf(6), path: "f" })
    const answer = await h.states(["a", 1], ["b", 2], ["c", 3], ["d", 4], ["e", 5], ["f", 6], ["g", 7])
    expect(answer.versions.map((v) => v.handOff.kind)).toEqual(Array(7).fill("given"))
  })

  it("knows a gone file and an unwatched folder as not watched, with no service part", async () => {
    const h = current
    for (const n of [2, 3]) h.blob(n, "text")
    h.file({ id: "gone", contentId: contentOf(2), path: "g.txt", gone: true })
    h.file({ id: "far", contentId: contentOf(3), path: "h.txt", folderId: "other" })
    const answer = await h.states(["gone", 2], ["far", 3])
    for (const version of answer.versions) {
      expect(version.handOff).toEqual({ kind: "not_handed_over", reason: "not_watched" })
      expect(version.service).toBeUndefined()
    }
    expect(h.requests).toEqual([])
  })

  it("never knows an upload as not watched: it is decided like a watched file, by its recorded name", async () => {
    const h = current
    h.blob(1, "text")
    h.file({ id: "up", contentId: contentOf(1), path: null, folderId: null })
    h.rows.set("up", "up.txt")
    h.script.set(hex(1), finalSnapshot(hex(1)))
    const version = (await h.states(["up", 1])).versions[0]!
    expect(version.handOff).toEqual({ kind: "given" })
    expect(version.service).toMatchObject({ known: true })
  })

  it("carries askedAgain on a known version only while a describe-only restart of it is admitted and unacknowledged (SPEC-114)", async () => {
    const h = current
    h.blob(1, "text")
    h.file({ id: "up", contentId: contentOf(1), path: null, folderId: null })
    h.rows.set("up", "up.txt")
    h.script.set(hex(1), finalSnapshot(hex(1)))
    expect((await h.states(["up", 1])).versions[0]).not.toHaveProperty("askedAgain")
    let acknowledge: ((info: { baseline: number; epoch: number | undefined }) => void) | undefined
    h.client.again = async (ctx) => {
      acknowledge = ctx.acknowledged
      return Object.assign(() => new Promise<never>(() => {}), {})
    }
    void Effect.runPromise(h.view.service.reprocess(contentOf(1), "describe"))
    await h.time.settle()
    expect((await h.states(["up", 1])).versions[0]).toMatchObject({ askedAgain: "describe", service: { known: true } })
    acknowledge?.({ baseline: 0, epoch: 2 })
    await h.time.settle()
    expect((await h.states(["up", 1])).versions[0]).not.toHaveProperty("askedAgain")
  })

  it("knows an unknown file ID, and a content with no bytes that is not the file's current version", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "a", contentId: contentOf(1), path: "a.txt" })
    const answer = await h.states(["nobody", 1], ["a", 9])
    expect(answer.versions.map((v) => v.handOff)).toEqual([{ kind: "unknown_version" }, { kind: "unknown_version" }])
    // Another content of the file the blob store does have is a version of it.
    h.blob(7, "older text")
    expect((await handOffOf(h, "a", 7)).handOff.kind).toBe("given")
  })

  it("tells a queued job, a delayed job with its refusal and a submitting job, and calls observed ones given", async () => {
    const h = current
    for (const n of [1, 2, 3, 4]) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    h.queue.exited("fictional")
    h.queue.enqueue(h.registration(1, "f1.txt"))
    expect((await handOffOf(h, "f1", 1)).handOff).toEqual({ kind: "held", where: "intake" })
    expect(h.requests).toEqual([])
    h.client.submit = async (_path, ctx) => ctx.digest === hex(2)
      ? Object.assign(async () => { throw new Error("unused") }, { refused: { ok: false as const, digest: ctx.digest, reason: "queue_full", retryable: true } })
      : ctx.digest === hex(3) ? await new Promise<never>(() => {})
      : Object.assign(() => new Promise<never>(() => {}), {})
    h.queue.ready(connect)
    h.queue.enqueue(h.registration(2, "f2.txt"))
    h.queue.enqueue(h.registration(3, "f3.txt"))
    h.queue.enqueue(h.registration(4, "f4.txt"))
    await h.time.advance(100)
    expect((await handOffOf(h, "f2", 2)).handOff).toEqual({ kind: "held", where: "retry_wait", refusal: "queue_full" })
    expect((await handOffOf(h, "f3", 3)).handOff).toEqual({ kind: "held", where: "submitting" })
    expect((await handOffOf(h, "f4", 4)).handOff).toEqual({ kind: "given" })
    expect((await handOffOf(h, "f1", 1)).handOff).toEqual({ kind: "given" })
  })

  it("says a version the host let go of was dropped, for each of the three recorded reasons", async () => {
    const h = current
    for (const n of [1, 2, 3]) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    // dispatch_failed: a submission threw.
    h.client.submit = async () => { throw new TypeError("fictional") }
    h.queue.ready(connect)
    h.queue.enqueue(h.registration(1, "f1.txt"))
    await h.time.advance(100)
    expect((await handOffOf(h, "f1", 1)).handOff).toEqual({ kind: "dropped", reason: "dispatch_failed" })
    // lookup_failed: a reconciliation lookup gave up.
    h.script.set(hex(2), Object.assign(new Error("undecodable"), { reason: "invalid_response" }))
    const done = h.queue.reconcile([h.registration(2, "f2.txt")], new AbortController().signal)
    await h.time.advance(10_000)
    await done
    expect((await handOffOf(h, "f2", 2)).handOff).toEqual({ kind: "dropped", reason: "lookup_failed" })
    // A later admission of a dropped digest makes it held or given again.
    h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
    h.queue.enqueue(h.registration(1, "f1.txt"))
    await h.time.advance(100)
    expect((await handOffOf(h, "f1", 1)).handOff).toEqual({ kind: "given" })
  })

  it("says an overflowed version was dropped", async () => {
    const time = new Time()
    const queue = makePipelineQueue(() => "/fictional", false, { clock: time.clock, timer: time.timer, intakeLimit: 1, makeClient: () => current.client })
    queue.enqueue(registrationFor("a", "r", contentOf(1), "a.txt"))
    queue.enqueue(registrationFor("b", "r", contentOf(2), "b.txt"))
    expect(queue.dropRecord(hex(2))).toBe("overflow")
    expect(queue.dropRecord(hex(1))).toBeUndefined()
    // The record clears when the digest is admitted again.
    queue.close("host_shutdown")
  })

  it("calls a version found final by reconciliation, and one a new queue finds in the service, given and final", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "a", contentId: contentOf(1), path: "a.txt" })
    h.script.set(hex(1), finalSnapshot(hex(1)))
    h.queue.ready(connect)
    await h.queue.reconcile([h.registration(1, "a.txt")], new AbortController().signal)
    const first = await handOffOf(h, "a", 1)
    expect(first.handOff).toEqual({ kind: "given" })
    expect(first.service).toMatchObject({ known: true, final: true })
    // A queue that never saw the version, over a service that holds it (an earlier process converted it).
    const fresh = build()
    try {
      fresh.blob(1, "text"); fresh.file({ id: "a", contentId: contentOf(1), path: "a.txt" })
      fresh.script.set(hex(1), finalSnapshot(hex(1)))
      fresh.queue.ready(connect)
      const answer = (await fresh.states(["a", 1])).versions[0]!
      expect(answer.handOff).toEqual({ kind: "given" })
      expect(answer.service).toMatchObject({ known: true, final: true })
    } finally {
      fresh.cleanup()
    }
  })

  it("answers a candidate nobody offered not_offered after the worker's reconciliation, once, and forgets it on a later admission or a new worker", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "a", contentId: contentOf(1), path: "x.txt" })
    h.queue.ready(connect)
    // Before the reconciliation has finished: given, and not known.
    const before = (await h.states(["a", 1])).versions[0]!
    expect(before.handOff).toEqual({ kind: "given" })
    expect(before.service).toEqual({ known: false })
    await h.queue.reconcile([], new AbortController().signal)
    const first = (await h.states(["a", 1])).versions[0]!
    expect(first.handOff).toEqual({ kind: "dropped", reason: "not_offered" })
    expect(first.service).toBeUndefined()
    const spent = h.requests.length
    for (let call = 0; call < 10; call++) expect((await handOffOf(h, "a", 1)).handOff).toEqual({ kind: "dropped", reason: "not_offered" })
    expect(h.requests.length).toBe(spent)
    // A later admission of the digest: given again, and read again.
    h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
    h.queue.enqueue(h.registration(1, "x.txt"))
    await h.time.advance(100)
    const again = (await handOffOf(h, "a", 1))
    expect(again.handOff).toEqual({ kind: "given" })
    expect(h.requests.length).toBeGreaterThan(spent)
    // A new worker does the same for a verdict reached under the old one.
    const fresh = build()
    try {
      fresh.blob(2, "text"); fresh.file({ id: "b", contentId: contentOf(2), path: "y.txt" })
      fresh.queue.ready(connect)
      await fresh.queue.reconcile([], new AbortController().signal)
      expect((await fresh.states(["b", 2])).versions[0]!.handOff).toEqual({ kind: "dropped", reason: "not_offered" })
      fresh.queue.exited("child_exited")
      fresh.queue.ready(connect)
      expect((await fresh.states(["b", 2])).versions[0]!.handOff).toEqual({ kind: "given" })
    } finally {
      fresh.cleanup()
    }
  })

  it("does not call a version not_offered when it was admitted while its read was out", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "a", contentId: contentOf(1), path: "x.txt" })
    h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
    h.queue.ready(connect)
    await h.queue.reconcile([], new AbortController().signal)
    let release!: () => void
    h.setDelay(new Promise<void>((resolve) => { release = resolve }))
    const pending = h.states(["a", 1])
    await h.time.advance(10)
    h.queue.enqueue(h.registration(1, "x.txt"))
    release()
    const answer = (await pending).versions[0]!
    expect(answer.handOff.kind).toBe("given")
    expect(answer.service).toEqual({ known: false })
  })

  it("asks one function for the hint of a name, and the registrations the watch and the reconciliation build follow it", () => {
    const rules: HandOffRules = { text: [".xyz"], media: handOffRules.media, formats: [{ hint: "csv", suffixes: [".tbl"] }] }
    expect(registrationFor("a", "r", contentOf(1), "note.xyz", rules)).toMatchObject({ textCandidate: true })
    expect(registrationFor("a", "r", contentOf(1), "note.txt", rules)).toMatchObject({ textCandidate: false })
    expect(registrationFor("a", "r", contentOf(1), "note.TBL", rules)).toMatchObject({ textCandidate: false, format: "csv" })
    expect(registrationFor("a", "r", contentOf(1), "note.csv", rules)).not.toHaveProperty("format")
    expect(registrationFor("a", "r", contentOf(1), "note.txt")).toMatchObject({ textCandidate: true })
    for (const [name, hint] of [["a.JPG", "image"], ["a.heic", "image"], ["a.docx", "docx"], ["a.pptx", "pptx"],
      ["a.xlsm", "xlsx"], ["a.xls", "xlsx"], ["a.tsv", "csv"], ["a.csv", "csv"],
      ["a.html", "html"], ["a.HTM", "html"], ["a.EPUB", "epub"]] as const) {
      expect(registrationFor("a", "r", contentOf(1), name)).toMatchObject({ textCandidate: false, mediaCandidate: false, format: hint })
    }
    for (const name of ["a.docm", "a.pptm", "a.doc", "a.ppt", "a.bin", "a", "a.txt", "a.mp3"]) {
      expect(registrationFor("a", "r", contentOf(1), name)).not.toHaveProperty("format")
    }
  })
})

describe("AC-4 answers are mapped without bodies, and failures stay per version", () => {
  const setup = () => {
    const h = current
    for (const n of [1, 2, 3, 4, 5, 6]) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    return h
  }

  it("maps a final PDF answer, with the note's length and no markdown", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(1)))
    const version = (await h.states(["f1", 1])).versions[0]!
    expect(version.service).toEqual({
      known: true, itemId: item, epoch: 0, kind: "pdf", final: true, state: "done", stage: "describe", reason: "described",
      convert: { state: "done", at: "2026-11-24T10:00:00.000000+00:00", pages: { text: 1, mixed: 0, scan: 0, blank: 0, unread: 0, model_read: 0, visual_unread: 0 } },
      describe: { state: "done", reason: "described", model: "fictional.text", at: "2026-11-24T10:00:01.000000+00:00" },
      note: { sha256: sha(markdown), bytes: Buffer.byteLength(markdown) },
      running: null, activity: "idle", position: null, attempts: { convert: 0, describe: 0 }, lost: 0, previousNote: null
    })
    expect(JSON.stringify(version)).not.toContain("fictional note")
  })

  it("reads running from the worker only when it names this item", async () => {
    const h = setup()
    h.script.set(hex(1), workingSnapshot(hex(1), { workers: [{ state: "working", item, unit: "u", step: "describe" }] }))
    h.script.set(hex(2), workingSnapshot(hex(2), { workers: [{ state: "working", item: "00000000-0000-7000-8000-000000000009", step: "convert" }] }))
    h.script.set(hex(3), workingSnapshot(hex(3), { workers: [{ state: "working" }] }))
    const answer = await h.states(["f1", 1], ["f2", 2], ["f3", 3])
    expect(answer.versions.map((v) => (v.service as { running: unknown }).running)).toEqual(["describe", null, null])
  })

  it("maps a pending submission, a 404 and a retained refusal", async () => {
    const h = setup()
    h.script.set(hex(1), {
      sha256: hex(1), item_id: null, epoch: 0, kind: null, final: false, state: "waiting", stage: "convert", reason: "queued",
      stages: { convert: { state: "waiting", reason: "queued" }, describe: { state: "skipped", reason: "not_converted" } }, note: null
    } as unknown as Snapshot)
    h.script.set(hex(3), failure("changed_since_submitted", 409))
    const answer = await h.states(["f1", 1], ["f2", 2], ["f3", 3])
    expect(answer.versions[0]!.service).toMatchObject({ known: true, itemId: null, kind: null, epoch: 0, reason: "queued", note: null })
    expect(answer.versions[1]!.service).toEqual({ known: false })
    expect(answer.versions[2]!.failure).toEqual({ reason: "changed_since_submitted", retryable: false })
  })

  it("maps failures: a request that fails by transport fails every version it asked, retryable; a refusal does not", async () => {
    const h = setup()
    h.script.set(hex(1), failure("transport_failed"))
    const together = await h.states(["f1", 1], ["f2", 2])
    expect(h.calls()).toBe(1)
    expect(together.versions.map((v) => v.failure)).toEqual([
      { reason: "transport_failed", retryable: true }, { reason: "transport_failed", retryable: true }
    ])
    h.script.set(hex(3), failure("invalid_response"))
    h.script.delete(hex(1))
    const refused = await h.states(["f3", 3])
    expect(refused.versions[0]!.failure).toEqual({ reason: "invalid_response", retryable: false })
  })

  it("discards the old worker's reply after a replacement", async () => {
    const h = setup()
    h.script.set(hex(1), async () => {
      h.queue.exited("fictional")
      h.queue.ready(connect)
      return finalSnapshot(hex(1))
    })
    const row = (await h.states(["f1", 1])).versions[0]!
    expect(row.failure).toEqual({ reason: "pipeline_unavailable", retryable: true })
    expect(row.service).toBeUndefined()
  })

  it("does not borrow another digest's description status from a displaced lookup row", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(2)))
    const answer = await h.states(["f1", 1])
    expect(answer.versions[0]!.failure).toEqual({ reason: "invalid_response", retryable: false })
    expect(answer.versions[0]!.service).toBeUndefined()
  })

  it("fails one unreadable row of the lookup by itself, as invalid_response, and answers the others", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(1)))
    h.script.set(hex(2), { ...finalSnapshot(hex(2)), kind: 7 } as unknown as Snapshot)
    h.script.set(hex(3), finalSnapshot(hex(3)))
    const answer = await h.states(["f1", 1], ["f2", 2], ["f3", 3])
    expect(h.calls()).toBe(1)
    expect(answer.versions.map((v) => v.service !== undefined)).toEqual([true, false, true])
    expect(answer.versions[1]!.failure).toEqual({ reason: "invalid_response", retryable: false })
  })

  it("answers the other 17 of 20 when 3 reads fail", async () => {
    const h = current
    for (let n = 1; n <= 20; n++) {
      h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` })
      h.script.set(hex(n), [4, 9, 14].includes(n) ? failure("changed_since_submitted", 409) : finalSnapshot(hex(n)))
    }
    const answer = await h.states(...Array.from({ length: 20 }, (_, i): [string, number] => [`f${i + 1}`, i + 1]))
    expect(h.calls()).toBe(1)
    expect(answer.versions.filter((v) => v.failure !== undefined)).toHaveLength(3)
    expect(answer.versions.filter((v) => v.service !== undefined)).toHaveLength(17)
  })

  it("gives no service and sends no request when the availability is not ready", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(1)))
    for (const availability of [{ state: "starting" }, { state: "down", reason: "startup_timeout" }, { state: "stopping" }] as Array<Availability>) {
      h.setAvailability(availability)
      const answer = await h.states(["f1", 1])
      expect(answer.availability).toEqual(availability)
      expect(answer.versions[0]!.handOff).toEqual({ kind: "given" })
      expect(answer.versions[0]!.service).toBeUndefined()
    }
    expect(h.requests).toEqual([])
  })
})

describe("AC-5 a final answer costs no later request until the host asks about that content", () => {
  const setup = () => {
    const h = current
    for (let n = 1; n <= 3; n++) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    return h
  }

  it("sends exactly one request per call, whatever the versions, and keeps no answer of the service", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(1)))
    h.script.set(hex(2), workingSnapshot(hex(2)))
    for (let call = 0; call < 11; call++) await h.states(["f1", 1], ["f2", 2], ["f1", 1])
    // Each call is one request that asks both digests; a final answer is read again, since nothing is kept.
    expect(h.calls()).toBe(11)
    expect(h.requests.filter((digest) => digest === hex(1))).toHaveLength(11)
  })

  it("costs no request for held, dropped, not handed over or unknown versions, in any availability", async () => {
    const h = setup()
    h.blob(9, "\u0089PNG"); h.file({ id: "png", contentId: contentOf(9), path: "p.png" })
    h.queue.exited("fictional")
    h.queue.enqueue(h.registration(1, "f1.txt"))
    for (const availability of [{ state: "ready" }, { state: "starting" }, { state: "down", reason: "x" }] as Array<Availability>) {
      h.setAvailability(availability)
      await h.states(["f1", 1], ["png", 9], ["nobody", 3])
    }
    expect(h.requests).toEqual([])
  })

  it("never has more than 8 requests in flight across two concurrent calls of 200 versions", async () => {
    const h = current
    for (let n = 1; n <= 200; n++) {
      h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` })
      h.script.set(hex(n), async () => { await new Promise((resolve) => setTimeout(resolve, 1)); return workingSnapshot(hex(n)) })
    }
    const refs = Array.from({ length: 200 }, (_, i): [string, number] => [`f${i + 1}`, i + 1])
    await Promise.all([h.states(...refs), h.states(...refs)])
    expect(h.peak()).toBeLessThanOrEqual(8)
    expect(h.calls()).toBe(2)
  })

  it("keeps no markdown in its summaries", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(1)))
    const answer = await h.states(["f1", 1])
    expect(JSON.stringify(answer)).not.toContain("markdown")
  })
})

describe("AC-6 a read changes nothing the hand-off owns and logs nothing on success", () => {
  it("leaves the queue's counters and the host trace alone over 50 calls, and logs one failure per call and digest", async () => {
    const h = current
    for (let n = 1; n <= 3; n++) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    h.script.set(hex(1), finalSnapshot(hex(1)))
    h.script.set(hex(2), workingSnapshot(hex(2)))
    h.queue.ready(connect)
    const admissions = [1, 2, 3].map((n) => h.queue.admissions(hex(n)))
    const traced = lines.length
    for (let call = 0; call < 25; call++) {
      await h.states(["f1", 1], ["f2", 2], ["f3", 3])
      await Effect.runPromise(h.view.service.note(contentOf(1)))
    }
    expect([1, 2, 3].map((n) => h.queue.admissions(hex(n)))).toEqual(admissions)
    expect([1, 2, 3].every((n) => h.queue.held(hex(n)) === undefined)).toBe(true)
    expect(lines.length).toBe(traced)
    // One failing read gives exactly one VIEW_READ_FAILED per call and digest, duplicates included.
    h.script.set(hex(3), failure("transport_failed"))
    await h.states(["f3", 3], ["f3", 3])
    expect(blocks("VIEW_READ_FAILED")).toHaveLength(1)
    expect(blocks("VIEW_READ_FAILED")[0]).toMatchObject({ digest: hex(3), reason: "transport_failed", retryable: true, importance: 10 })
    await h.states(["f3", 3])
    expect(blocks("VIEW_READ_FAILED")).toHaveLength(2)
  })
})

describe("AC-7 states refuses only a malformed request", () => {
  it("refuses none, too many and a malformed content ID with its index", async () => {
    const h = current
    const run = (versions: Array<{ fileId: string; contentId: string }>) => Effect.runPromise(Effect.flip(h.view.service.states(versions)))
    expect(await run([])).toMatchObject({ _tag: "PipelineView/InvalidRequest", reason: "empty" })
    expect(await run(Array.from({ length: 201 }, () => ({ fileId: "a", contentId: contentOf(1) })))).toMatchObject({ reason: "too_many" })
    const bad = await run([{ fileId: "a", contentId: contentOf(1) }, { fileId: "a", contentId: "sha256:ABC" + "0".repeat(61) }])
    expect(bad).toBeInstanceOf(InvalidRequest)
    expect(bad).toMatchObject({ reason: "invalid_content_id", index: 1 })
  })

  it("answers 200 valid versions in the asked order, duplicates each time", async () => {
    const h = current
    for (let n = 1; n <= 100; n++) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    const refs = [...Array.from({ length: 100 }, (_, i): [string, number] => [`f${i + 1}`, i + 1]), ...Array.from({ length: 100 }, (_, i): [string, number] => [`f${100 - i}`, 100 - i])]
    const answer = await h.states(...refs)
    expect(answer.versions.map((v) => v.contentId)).toEqual(refs.map(([, n]) => contentOf(n)))
  })
})

describe("AC-8 the note, with its digests checked or a typed absence", () => {
  const note = (h: ReturnType<typeof build>, n: number) => settle(h.view.service.note(contentOf(n)))

  it("returns a final note, and a base note while the description runs", async () => {
    const h = current
    h.script.set(hex(1), finalSnapshot(hex(1)))
    h.script.set(hex(2), workingSnapshot(hex(2)))
    const first = await note(h, 1)
    expect(first).toMatchObject({ _tag: "Right", right: { found: true, final: true, sha256: sha(markdown), markdown, describe: { state: "done" } } })
    expect(await note(h, 2)).toMatchObject({ right: { found: true, final: false, markdown, describe: { state: "waiting" } } })
    expect(h.requests).toEqual([hex(1), hex(2)])
  })

  it("answers found false for a 404 and for an answer without a note", async () => {
    const h = current
    h.script.set(hex(2), finalSnapshot(hex(2), { note: null }))
    expect(await note(h, 1)).toMatchObject({ right: { found: false } })
    expect(await note(h, 2)).toMatchObject({ right: { found: false } })
  })

  it("refuses a markdown that does not match its digest and an answer for another digest", async () => {
    const h = current
    h.script.set(hex(1), finalSnapshot(hex(1), { note: { markdown, sha256: "0".repeat(64) } }))
    h.script.set(hex(2), failure("source_digest_mismatch"))
    for (const n of [1, 2]) {
      const result = await note(h, n)
      expect(result).toMatchObject({ _tag: "Left" })
      expect((result as { left: NoteUnavailable }).left).toMatchObject({ reason: "note_digest_mismatch", retryable: false })
    }
  })

  it("is unavailable when the pipeline is not ready, with the availability, and for a malformed content ID", async () => {
    const h = current
    h.setAvailability({ state: "down", reason: "environment_sync_failed" })
    const result = await note(h, 1)
    expect((result as { left: NoteUnavailable }).left).toMatchObject({
      reason: "pipeline_unavailable", retryable: true, availability: { state: "down", reason: "environment_sync_failed" }
    })
    const bad = await settle(h.view.service.note("sha256:xyz"))
    expect((bad as { left: NoteUnavailable }).left).toMatchObject({ reason: "invalid_content_id", retryable: false })
    expect(h.requests).toEqual([])
  })

  it("maps failures as the states do, and sends exactly one request per call", async () => {
    const h = current
    h.script.set(hex(1), failure("transport_failed"))
    const result = await note(h, 1)
    expect((result as { left: NoteUnavailable }).left).toMatchObject({ reason: "transport_failed", retryable: true })
    expect(h.requests).toEqual([hex(1)])
  })
})

describe("the review's fixes", () => {
  it("never lets a newcomer take the slot a waiter was woken for", async () => {
    const limited = makeLimiter(2)
    let running = 0
    let peak = 0
    const holds: Array<() => void> = []
    const task = () => limited(async () => {
      running += 1
      peak = Math.max(peak, running)
      await new Promise<void>((resolve) => holds.push(resolve))
      running -= 1
    })
    const all = [task(), task(), task()]
    await Promise.resolve()
    // Free a slot, then let a newcomer arrive at every step of the microtask queue that follows.
    holds.shift()!()
    for (let step = 0; step < 12; step++) {
      await Promise.resolve()
      all.push(task())
    }
    for (let i = 0; i < 400 && (holds.length > 0 || running > 0); i++) {
      holds.shift()?.()
      await new Promise((resolve) => setTimeout(resolve, 0))
    }
    await Promise.all(all)
    expect(peak).toBeLessThanOrEqual(2)
  })

  it("answers a version whose Lake or blob read throws as a failure of that version, and the others as usual", async () => {
    const h = current
    for (const n of [1, 2, 3]) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    h.script.set(hex(1), finalSnapshot(hex(1)))
    h.script.set(hex(3), finalSnapshot(hex(3)))
    const original = h.files.get.bind(h.files)
    h.files.get = (id: string) => {
      if (id === "f2") throw new Error("the Lake copy is closed")
      return original(id)
    }
    const answer = await h.states(["f1", 1], ["f2", 2], ["f3", 3])
    // A passing fault: the consumer retries it (a non-retryable failure would freeze its row).
    expect(answer.versions[1]!.failure).toEqual({ reason: "unexpected", retryable: true })
    expect(answer.versions[0]!.service).toMatchObject({ final: true })
    expect(answer.versions[2]!.service).toMatchObject({ final: true })
    expect(blocks("VIEW_READ_FAILED")).toHaveLength(1)
    expect(JSON.stringify(blocks("VIEW_READ_FAILED"))).not.toContain("closed")
  })

  it("does not log the shutdown window's expected state", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "f1", contentId: contentOf(1), path: "f1.txt" })
    h.queue.close("host_shutdown")
    const answer = await h.states(["f1", 1])
    expect(answer.versions[0]!.failure).toEqual({ reason: "pipeline_unavailable", retryable: true })
    expect(blocks("VIEW_READ_FAILED")).toHaveLength(0)
  })

  it("records a drop only for a hand-off, not for a failed again or recover", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "f1", contentId: contentOf(1), path: "f1.txt" })
    h.client.again = async () => { throw new TypeError("fictional") }
    expect(await h.queue.again(contentOf(1))).toMatchObject({ ok: false, reason: "dispatch_failed" })
    expect(h.queue.dropRecord(hex(1))).toBeUndefined()
    expect((await handOffOf(h, "f1", 1)).handOff.kind).toBe("given")
  })

  it("bounds the per-digest memory of the queue and of the view, the oldest first", async () => {
    const h = build(undefined, { tracked: 3, verdicts: 2 })
    try {
      h.queue.ready(connect)
      h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
      for (let n = 1; n <= 5; n++) { h.blob(n, "%PDF-1.4 fictional"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}` }) }
      for (let n = 1; n <= 5; n++) h.queue.enqueue(h.registration(n, `f${n}.txt`))
      // The newest three are counted; the two oldest read as never admitted.
      expect([1, 2, 3, 4, 5].map((n) => h.queue.admissions(hex(n)))).toEqual([0, 0, 1, 1, 1])
    } finally {
      h.cleanup()
    }
  })

  describe("not_offered and the folder watch's passes", () => {
    const renamed = async (h: ReturnType<typeof build>) => {
      h.blob(1, "text"); h.file({ id: "a", contentId: contentOf(1), path: "x.txt" })
      await h.queue.reconcile([], new AbortController().signal)
    }

    it("answers given, never dropped, while a pass has committed a version and not handed it off", async () => {
      const h = current
      await renamed(h)
      h.passes.started += 1
      const during = (await h.states(["a", 1])).versions[0]!
      expect(during.handOff).toEqual({ kind: "given" })
      expect(during.service).toEqual({ known: false })
      // The pass ends (also by failing): the version reads dropped, as it would have without the pass.
      h.passes.handedOff += 1
      expect((await handOffOf(h, "a", 1)).handOff).toEqual({ kind: "dropped", reason: "not_offered" })
    })

    it("leaves given a version when a pass starts between the first reading and the 404", async () => {
      const h = current
      await renamed(h)
      let release!: () => void
      h.setDelay(new Promise<void>((resolve) => { release = resolve }))
      const pending = h.states(["a", 1])
      await h.time.advance(10)
      h.passes.started += 1
      release()
      const answer = (await pending).versions[0]!
      expect(answer.handOff).toEqual({ kind: "given" })
      expect(answer.service).toEqual({ known: false })
    })

    it("leaves given a version when an admission or a job appears while the 404 is out", async () => {
      const h = current
      await renamed(h)
      h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
      let release!: () => void
      h.setDelay(new Promise<void>((resolve) => { release = resolve }))
      const pending = h.states(["a", 1])
      await h.time.advance(10)
      h.queue.enqueue(h.registration(1, "x.txt"))
      release()
      expect((await pending).versions[0]!.handOff.kind).toBe("given")
    })
  })
})

describe("SPEC-031 the view of a status screen", () => {
  const row = (n: number, over: Record<string, unknown> = {}) => ({
    item_id: item, sha256: hex(n), kind: "text", epoch: 0, received_at: "2026-11-24T10:00:00.000000+00:00", final: true,
    state: "done", stage: "describe", reason: "model_not_configured",
    stages: { convert: { state: "done" }, describe: { state: "skipped", reason: "model_not_configured" } },
    activity: "idle", running: null, position: null, attempts: { convert: 1, describe: 1 }, lost: 0,
    note: { sha256: sha(markdown), bytes: 40 }, previous_note: null, refusal: null, ...over
  })

  it("passes the items through in one request, in the view's own names", async () => {
    const h = current
    h.replies.listItems = async () => ({
      rows: [row(1), row(2, { activity: "waiting", position: 4, final: false, state: "waiting", lost: 1 })], queued: [row(3, {
        item_id: null, kind: null, activity: "queued", position: 1, final: false, note: null })],
      next: 7, more: false, head: 20, worker: { state: "idle" },
      counts: { items: 2, queued: 1, waiting: 1, running: 0, idle: 1, failed: 0, final: 1, refused: 2 },
      refused: [{ sha256: hex(8), refused: "media_timeout" }, { sha256: hex(9), refused: "not_text", hint: "text" }], refused_more: true
    }) as never
    const before = lines.length
    const page = await Effect.runPromise(h.view.service.items({ limit: 50 }))
    expect(h.calls()).toBe(1)
    expect(page.rows.map((r) => [r.contentId, r.activity, r.position, r.lost])).toEqual([[contentOf(1), "idle", null, 0], [contentOf(2), "waiting", 4, 1]])
    expect(page.queued[0]).toMatchObject({ itemId: null, activity: "queued", position: 1 })
    expect(page).toMatchObject({ next: 7, more: false, head: 20, counts: { items: 2, queued: 1 }, availability: { state: "ready" } })
    expect(page.refused).toEqual([{ sha256: hex(8), refused: "media_timeout" }, { sha256: hex(9), refused: "not_text", hint: "text" }])
    expect(page).toMatchObject({ refusedMore: true, counts: { refused: 2 }, unreadable: [] })
    expect(lines.length).toBe(before)
    expect((await Effect.runPromise(Effect.flip(h.view.service.items({ limit: 0 }))))).toMatchObject({ reason: "empty" })
    expect((await Effect.runPromise(Effect.flip(h.view.service.items({ limit: 1001 }))))).toMatchObject({ reason: "too_many" })
  })

  it("fails one unexpected row by itself, and lets every registered kind through", async () => {
    const h = current
    h.replies.listItems = async () => ({
      rows: [row(1, { kind: "image" }), row(2, { activity: "sleeping" }), row(3, { kind: "docx" }), "not a row", { sha256: hex(5), item_id: item, kind: 7 }],
      queued: [], next: 3, more: false, head: 3, worker: { state: "idle" },
      counts: { items: 5, queued: 0, waiting: 0, running: 0, idle: 5, failed: 0, final: 5, refused: 0 }
    }) as never
    const page = await Effect.runPromise(h.view.service.items({ limit: 50 }))
    expect(page.rows.map((r) => [r.contentId, r.kind])).toEqual([[contentOf(1), "image"], [contentOf(3), "docx"]])
    expect(page.unreadable).toEqual([{ sha256: hex(2), itemId: item, reason: "invalid_row" }, { reason: "invalid_row" }, { sha256: hex(5), itemId: item, reason: "invalid_row" }])
    expect(page.next).toBe(3)
  })

  it("limits the whole queue list, reports the totals and lists the host's holdings in the order they will be sent", async () => {
    const h = current
    for (const n of [1, 2, 3, 4, 5, 6]) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    h.client.submit = async () => await new Promise<never>(() => {})
    h.queue.ready(connect)
    for (const n of [1, 2, 3, 4, 5, 6]) h.queue.enqueue(h.registration(n, `f${n}.txt`))
    await h.time.advance(100)
    h.replies.serviceQueue = async () => ({
      running: null, taking_in: null, total: 4,
      entries: [1, 2, 3, 4].map((position) => ({ position, kind: "submission", sha256: hex(10 + position) }))
    }) as never
    const all = await Effect.runPromise(h.view.service.queue(50))
    const held = all.entries.filter((entry) => entry.where === "host") as Array<{ contentId: string; phase: string }>
    // In flight first (four at most), then the intake in its order.
    expect(held.map((entry) => entry.phase)).toEqual(["submitting", "submitting", "submitting", "submitting", "intake", "intake"])
    expect(held.slice(4).map((entry) => entry.contentId)).toEqual([contentOf(5), contentOf(6)])
    expect(all).toMatchObject({ hostTotal: 6, serviceTotal: 4, total: 10 })
    const some = await Effect.runPromise(h.view.service.queue(4))
    expect(some.entries).toHaveLength(4)
    expect(some.entries.every((entry) => entry.where === "host")).toBe(true)
    expect(some).toMatchObject({ hostTotal: 6, serviceTotal: 4, total: 10 })
  })

  it("lists what the host holds before what the service holds, with the reasons, in one request", async () => {
    const h = current
    for (const n of [1, 2, 3, 4]) { h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` }) }
    h.queue.exited("fictional")
    h.queue.enqueue(h.registration(1, "f1.txt"))
    h.client.submit = async (_path, ctx) => ctx.digest === hex(2)
      ? Object.assign(async () => { throw new Error("unused") }, { refused: { ok: false as const, digest: ctx.digest, reason: "queue_full", retryable: true } })
      : ctx.digest === hex(3) ? await new Promise<never>(() => {})
      : ctx.digest === hex(1) ? Object.assign(() => new Promise<never>(() => {}), {}) : await Promise.reject(new TypeError("fictional"))
    h.queue.ready(connect)
    h.queue.enqueue(h.registration(2, "f2.txt"))
    h.queue.enqueue(h.registration(3, "f3.txt"))
    h.queue.enqueue(h.registration(4, "f4.txt"))
    await h.time.advance(100)
    h.replies.serviceQueue = async () => ({
      running: null, taking_in: null, total: 2,
      entries: [{ position: 1, kind: "submission", sha256: hex(9) }, { position: 2, kind: "due", sha256: hex(8), item_id: item, step: "convert" }]
    }) as never
    const before = h.calls()
    const view = await Effect.runPromise(h.view.service.queue(50))
    expect(h.calls() - before).toBe(1)
    const host = view.entries.filter((entry) => entry.where === "host")
    expect(host.map((entry) => (entry as { phase: string }).phase).sort()).toEqual(["dropped", "retry_wait", "submitting"])
    expect(host.find((entry) => (entry as { phase: string }).phase === "retry_wait")).toMatchObject({ reason: "queue_full" })
    expect(host.find((entry) => (entry as { phase: string }).phase === "dropped")).toMatchObject({ reason: "dispatch_failed" })
    expect(view.entries.slice(-2).every((entry) => entry.where === "service")).toBe(true)
    expect(view.serviceTotal).toBe(2)
  })

  it("passes one item's log and the feed through, one request each; an unknown item is item_not_found", async () => {
    const h = current
    const event = { seq: 1, change: "received", item_id: item }
    h.replies.itemLog = async () => ({
      item_id: item, sha256: hex(1), row: row(1), events: [event], next: 1, more: false,
      units: [{ unit: "u1", epoch: 0, step: "convert", started_at: "2026-11-24T10:00:00.000000+00:00", ended: "lost" },
        { unit: "u2", epoch: 0, step: "convert", started_at: "2026-11-24T10:00:01.000000+00:00", ended: "finished", outcome: "done", ms: 5 }]
    }) as never
    h.replies.feed = async () => ({ items: [event], next_event: 1, more_items: false }) as never
    const before = lines.length
    const log = await Effect.runPromise(h.view.service.log(contentOf(1)))
    expect(h.calls()).toBe(1)
    expect(log.units.map((unit) => [unit.unit, unit.ended, unit.startedAt, unit.ms])).toEqual([
      ["u1", "lost", "2026-11-24T10:00:00.000000+00:00", undefined], ["u2", "finished", "2026-11-24T10:00:01.000000+00:00", 5]])
    expect(log).toMatchObject({ contentId: contentOf(1), itemId: item, events: [event], next: 1 })
    expect((await Effect.runPromise(h.view.service.changes(0))).items).toEqual([event])
    expect(h.calls()).toBe(2)
    expect(lines.length).toBe(before)
    // A pending digest answers with its row and nothing else; a refused one with `{refused}`; a kept refusal rides on the row.
    h.replies.itemLog = async () => ({ item_id: null, sha256: hex(5), row: row(5, { item_id: null, activity: "queued", position: 2, final: false, note: null }),
      events: [], units: [], next: 0, more: false }) as never
    const pending = await Effect.runPromise(h.view.service.log(contentOf(5)))
    expect(pending).toMatchObject({ itemId: null, events: [], units: [], next: 0, more: false, row: { activity: "queued", position: 2, itemId: null } })
    h.replies.itemLog = async () => ({ item_id: null, sha256: hex(6), row: { refused: "media_timeout" }, events: [], units: [], next: 0, more: false }) as never
    expect((await Effect.runPromise(h.view.service.log(contentOf(6)))).row).toEqual({ refused: "media_timeout" })
    h.replies.itemLog = async () => ({ item_id: item, sha256: hex(7), row: row(7, { refusal: { reason: "not_text", hint: "text" } }),
      events: [], units: [], next: 0, more: false }) as never
    expect((await Effect.runPromise(h.view.service.log(contentOf(7)))).row).toMatchObject({ refusal: { reason: "not_text", hint: "text" } })
    h.replies.itemLog = async () => { throw failure("item_not_found", 404) }
    const missing = await Effect.runPromise(Effect.flip(h.view.service.log(contentOf(2))))
    expect(missing).toMatchObject({ _tag: "PipelineView/ReadError", reason: "item_not_found", retryable: false })
    expect((await Effect.runPromise(Effect.flip(h.view.service.log("sha256:zz"))))).toMatchObject({ reason: "invalid_content_id" })
  })

  it("answers health from memory and refuses the reads when the pipeline is not ready", async () => {
    const h = current
    const health = await Effect.runPromise(h.view.service.health)
    expect(h.calls()).toBe(0)
    expect(health).toMatchObject({ availability: { state: "ready" }, serverStartedAt: "2026-11-24T00:00:00.000Z", starts: 1, events: [] })
    h.setAvailability({ state: "starting" })
    const reads = [h.view.service.items({}), h.view.service.queue(), h.view.service.log(contentOf(1)), h.view.service.changes(0)] as unknown as Array<Effect.Effect<never, { readonly reason: string }>>
    for (const read of reads) {
      expect(await Effect.runPromise(Effect.flip(read))).toMatchObject({ reason: "pipeline_unavailable", retryable: true, availability: { state: "starting" } })
    }
    expect(h.calls()).toBe(0)
  })

  it("reprocesses through the queue: the baseline and the epoch once restarted, a refusal, and a request already in flight", async () => {
    const h = current
    for (const n of [1, 2, 3]) h.blob(n, "text")
    let acknowledge: ((info: { baseline: number; epoch: number | undefined }) => void) | undefined
    h.client.again = async (ctx, step) => {
      if (step === "describe") {
        return Object.assign(async () => { throw new Error("unused") }, { refused: { ok: false as const, digest: ctx.digest, reason: "step_not_supported" } })
      }
      acknowledge = ctx.acknowledged
      ctx.acknowledged?.({ baseline: 0, epoch: 6 })
      return Object.assign(() => new Promise<never>(() => {}), {})
    }
    const accepted = await Effect.runPromise(h.view.service.reprocess(contentOf(1), "full"))
    expect(accepted).toEqual({ contentId: contentOf(1), step: "full", baseline: 0, epoch: 6 })
    expect(acknowledge).toBeDefined()
    // The same content is already in another request.
    const busy = await Effect.runPromise(Effect.flip(h.view.service.reprocess(contentOf(1), "full")))
    expect(busy).toMatchObject({ _tag: "PipelineView/ReprocessRefused", reason: "digest_busy", retryable: true })
    const refused = await Effect.runPromise(Effect.flip(h.view.service.reprocess(contentOf(2), "describe")))
    expect(refused).toMatchObject({ reason: "step_not_supported" })
    h.setAvailability({ state: "down", reason: "startup_timeout" })
    expect(await Effect.runPromise(Effect.flip(h.view.service.reprocess(contentOf(3), "full")))).toMatchObject({ reason: "pipeline_unavailable", retryable: true })
  })

  it("recovers a dropped version: the queue offers it again and the answer is its hand-off", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "f1", contentId: contentOf(1), path: "f1.txt" })
    h.client.submit = async () => { throw new TypeError("fictional") }
    h.queue.enqueue(h.registration(1, "f1.txt"))
    await h.time.advance(100)
    expect((await handOffOf(h, "f1", 1)).handOff).toEqual({ kind: "dropped", reason: "dispatch_failed" })
    h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
    const answer = await Effect.runPromise(h.view.service.recover("f1"))
    expect(["held", "given"]).toContain(answer.handOff.kind)
    expect(h.queue.dropRecord(hex(1))).toBeUndefined()
    expect(await Effect.runPromise(h.view.service.recover("nobody"))).toEqual({ handOff: { kind: "unknown_version" } })
  })
})

const otherRules: HandOffRules = { text: [".zzz"], media: /\.qqq$/, formats: [] }
const reconciled = (h: ReturnType<typeof build>) => h.queue.reconcile([], new AbortController().signal)

describe("SPEC-032 AC-7 an upload's decision", () => {
  it("never reads dropped before its hand-off, reads dropped not_offered with its row, and given known:false with none", async () => {
    const h = current
    h.blob(1, "text"); h.blob(2, "text")
    h.file({ id: "withrow", contentId: contentOf(1), path: null, folderId: null, name: "withrow.txt" })
    h.file({ id: "norow", contentId: contentOf(2), path: null, folderId: null, name: "norow.txt" })
    await reconciled(h)
    // The Lake has the upload and its hand-off has not run: no row yet.
    const before = await h.states(["withrow", 1])
    expect(before.versions[0]).toMatchObject({ handOff: { kind: "given" }, service: { known: false } })
    h.rows.set("withrow", "withrow.txt")
    const row = await h.states(["withrow", 1], ["norow", 2])
    expect(row.versions[0]!.handOff).toEqual({ kind: "dropped", reason: "not_offered" })
    expect(row.versions[1]).toMatchObject({ handOff: { kind: "given" }, service: { known: false } })
  })

  it("reads given with upload_names_unread, no service part and no request, while the first read of the record has not ended", async () => {
    const h = current
    h.blob(1, "text")
    h.file({ id: "up", contentId: contentOf(1), path: null, folderId: null })
    h.read.ended = false
    const answer = await h.states(["up", 1])
    expect(answer.versions[0]).toEqual({ contentId: contentOf(1), handOff: { kind: "given" }, failure: { reason: "upload_names_unread", retryable: true } })
    expect(h.requests).toEqual([])
    h.rows.set("up", "up.txt")
    expect((await h.states(["up", 1])).versions[0]!.failure).toBeUndefined()
  })

  it("offers an upload of a name no rule takes as a watched file is offered, and lets the service's answer decide (SPEC-022)", async () => {
    const h = current
    for (const n of [1, 2, 3, 4]) { h.blob(n, "not a pdf"); h.file({ id: `u${n}`, contentId: contentOf(n), path: null, folderId: null }); h.rows.set(`u${n}`, "u.bin") }
    h.script.set(hex(2), finalSnapshot(hex(2)))
    h.script.set(hex(4), failure("digest_refused", 422))
    const answer = await h.states(["u1", 1], ["u2", 2], ["u4", 4])
    expect(h.calls()).toBe(1)
    // The service has no item for the first one yet: an upload is never told it is no candidate, it waits for its item.
    expect(answer.versions[0]).toEqual({ contentId: contentOf(1), handOff: { kind: "given" }, service: { known: false } })
    expect(answer.versions[1]).toMatchObject({ handOff: { kind: "given" }, service: { known: true } })
    expect(answer.versions[2]).toMatchObject({ handOff: { kind: "given" }, failure: { reason: "digest_refused", retryable: false } })
  })

  it("says given with the per-version failure when the read fails", async () => {
    const h = current
    h.blob(1, "not a pdf"); h.file({ id: "u", contentId: contentOf(1), path: null, folderId: null }); h.rows.set("u", "u.bin")
    h.script.set(hex(1), failure("transport_failed"))
    const answer = await h.states(["u", 1])
    expect(answer.versions[0]).toMatchObject({ handOff: { kind: "given" }, failure: { retryable: true } })
    expect(answer.versions[0]!.service).toBeUndefined()
  })

  it("asks nothing and says given when the worker is not ready", async () => {
    const h = current
    h.blob(1, "not a pdf"); h.file({ id: "u", contentId: contentOf(1), path: null, folderId: null }); h.rows.set("u", "u.bin")
    h.setAvailability({ state: "starting" })
    const answer = await h.states(["u", 1])
    expect(answer.versions[0]).toEqual({ contentId: contentOf(1), handOff: { kind: "given" } })
    expect(h.calls()).toBe(0)
  })

  it("answers as a held job says for an upload of a name no rule takes, and asks the service only once for several", async () => {
    const h = current
    h.blob(1, "not a pdf"); h.blob(2, "not a pdf")
    h.file({ id: "held", contentId: contentOf(1), path: null, folderId: null }); h.rows.set("held", "held.bin")
    h.file({ id: "free", contentId: contentOf(2), path: null, folderId: null }); h.rows.set("free", "free.bin")
    // A duplicate's job: the same bytes were handed over under a text name, and the service has not answered yet.
    h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
    h.queue.enqueue(h.registration(1, "dup.txt"))
    await h.time.advance(10)
    const answer = await h.states(["held", 1], ["free", 2])
    expect(answer.versions[0]!.handOff).toEqual({ kind: "given" })
    expect(h.calls()).toBe(0 + 1)
    expect(answer.versions[1]).toMatchObject({ handOff: { kind: "given" }, service: { known: false } })
  })
})

describe("SPEC-032 AC-9 the view follows the rules it is given for an upload", () => {
  it("judges an upload by the recorded name under the rules it is given: the lane is theirs, not the default one", async () => {
    const h = build(otherRules)
    h.blob(1, "text"); h.blob(2, "text")
    h.file({ id: "media", contentId: contentOf(1), path: null, folderId: null }); h.rows.set("media", "y.qqq")
    h.file({ id: "plain", contentId: contentOf(2), path: null, folderId: null }); h.rows.set("plain", "x.txt")
    // These rules take .qqq as media, so a job for those bytes in the media lane answers the upload as its own job.
    h.queue.enqueue(registrationFor("file-1", "run", contentOf(1), "y.qqq", otherRules))
    const answer = await h.states(["media", 1], ["plain", 2])
    expect(answer.versions[0]!.handOff).toEqual({ kind: "held", where: "intake" })
    // A name these rules do not take is offered all the same: given, and the service's answer is all that is said of it.
    expect(answer.versions[1]!.handOff).toEqual({ kind: "given" })
    h.cleanup()
  })
})

describe("SPEC-032 AC-10 recover re-offers an upload", () => {
  it("looks up and submits an upload dropped as not offered, with its recorded name, and then reads held or given", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "up", contentId: contentOf(1), path: null, folderId: null, name: "renamed.png" }); h.rows.set("up", "up.txt")
    await reconciled(h)
    expect((await handOffOf(h, "up", 1)).handOff).toEqual({ kind: "dropped", reason: "not_offered" })
    const submitted: Array<string> = []
    h.client.submit = async (_path, ctx) => { submitted.push(ctx.digest); return Object.assign(() => new Promise<never>(() => {}), {}) }
    const answer = await Effect.runPromise(h.view.service.recover("up"))
    expect(["held", "given"]).toContain(answer.handOff.kind)
    await h.time.advance(100)
    expect(submitted).toEqual([hex(1)])
  })

  it("does not re-offer an upload while its record is unread", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "up", contentId: contentOf(1), path: null, folderId: null })
    h.read.ended = false
    const answer = await Effect.runPromise(h.view.service.recover("up"))
    expect(answer.handOff).toEqual({ kind: "given" })
    expect(h.queue.holdings()).toEqual([])
  })
})

describe("a pipeline that is disabled (PIPELINE_DISABLED)", () => {
  it("is down with the reason disabled, holds what the watch gives it, sends nothing and has no note", async () => {
    // A queue that never gets a worker, as in the disabled server: no `ready`, no `exited`.
    const h = build()
    const pipeline = disabledPipelineProcess()
    expect(blocks("PIPELINE_DISABLED")).toEqual([expect.objectContaining({ reason: "disabled", function: "PipelineProcess" })])
    // The disabled supervisor's phase is the availability; the queue never gets a worker, so it is not ready.
    h.setAvailability(pipeline.phase())
    for (const n of [1, 2]) h.blob(n, "text")
    h.blob(3, "not a pdf", "plain.bin")
    h.file({ id: "f1", contentId: contentOf(1), path: "f1.txt" })
    h.file({ id: "f3", contentId: contentOf(3), path: "f3.bin" })
    h.file({ id: "up", contentId: contentOf(2), path: null, folderId: null })
    h.queue.enqueue(h.registration(1, "f1.txt"))
    const answer = await h.states(["f1", 1], ["f3", 3], ["up", 2])
    expect(answer.availability).toEqual({ state: "down", reason: "disabled" })
    expect(answer.versions.map((version) => version.handOff)).toEqual([
      { kind: "held", where: "intake" },
      // Every placement of a watched folder is offered (SPEC-022), and an upload of a no-candidate name is told so
      // only by the service, which cannot be asked here: both read given, with no service part.
      { kind: "given" },
      { kind: "given" }
    ])
    expect(answer.versions.every((version) => version.service === undefined && version.failure === undefined)).toBe(true)
    expect(await Effect.runPromise(h.view.service.availability)).toEqual({ state: "down", reason: "disabled" })
    const note = await settle(h.view.service.note(contentOf(1)))
    expect((note as { left: NoteUnavailable }).left).toMatchObject({
      reason: "pipeline_unavailable", retryable: true, availability: { state: "down", reason: "disabled" }
    })
    expect(h.requests).toEqual([])
    // It stays down while the host runs, and closes without a process to stop.
    expect(pipeline.phase()).toEqual({ state: "down", reason: "disabled" })
    await pipeline.close()
    expect(pipeline.phase()).toEqual({ state: "stopping" })
    expect(blocks("PIPELINE_DISABLED")).toHaveLength(1)
    h.cleanup()
  })
})

describe("the layer with PIPELINE_DISABLED=true", () => {
  it("starts no pipeline: it reads down with the reason disabled, logs that once, and starts and spawns nothing", async () => {
    const dir = mkdtempSync(join(tmpdir(), "pipeline-layer-"))
    try {
      const layers = Layer.mergeAll(BlobStore.layer(join(dir, "blobs")), WatchedFolders.layer(join(dir, "folders.json"))).pipe(
        Layer.provideMerge(Layer.mergeAll(NodeServices.layer, NodeCrypto.layer))
      )
      const config = ConfigProvider.layer(ConfigProvider.fromUnknown({ PIPELINE_DISABLED: "true", DATA_DIR: join(dir, "data") }))
      const seen = await Effect.runPromise(inMemory(Effect.gen(function*() {
        const view = yield* PipelineView
        // Long enough for a supervisor that did start to have begun its first start.
        yield* Effect.sleep("100 millis")
        return yield* view.availability
      }).pipe(Effect.provide(Pipeline.layer.pipe(Layer.provide(Layer.mergeAll(layers, config)))), Effect.scoped)))
      expect(seen).toEqual({ state: "down", reason: "disabled" })
      expect(blocks("PIPELINE_DISABLED")).toHaveLength(1)
      for (const block of ["START_BEGUN", "ENVIRONMENT_SYNC_STARTED", "SPAWN", "STARTUP_FAILED"]) expect(blocks(block), block).toEqual([])
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
  })

  it("still has the workspace's store brought to this release's schema", async () => {
    const dir = mkdtempSync(join(tmpdir(), "pipeline-layer-"))
    try {
      mkdirSync(join(dir, "data", "mdfy-pipeline"), { recursive: true })
      writeFileSync(join(dir, "data", "mdfy-pipeline", "door.sqlite3"), "")
      const layers = Layer.mergeAll(BlobStore.layer(join(dir, "blobs")), WatchedFolders.layer(join(dir, "folders.json"))).pipe(
        Layer.provideMerge(Layer.mergeAll(NodeServices.layer, NodeCrypto.layer))
      )
      const config = ConfigProvider.layer(ConfigProvider.fromUnknown({ PIPELINE_DISABLED: "true", DATA_DIR: join(dir, "data") }))
      await Effect.runPromise(inMemory(PipelineView.pipe(
        Effect.provide(Pipeline.layer.pipe(Layer.provide(Layer.mergeAll(layers, config)))), Effect.scoped)))
      expect(blocks("MIGRATE_STARTED")).toHaveLength(1)
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
  })
})

describe("a file whose last whole start failed and whose note stands", () => {
  it("keeps the reason beside the done conversion, and takes the marks of the methods without showing them", async () => {
    const h = current
    const base = finalSnapshot(hex(1))
    h.blob(1, "text"); h.file({ id: "f1", contentId: contentOf(1), path: "f1.txt" })
    h.script.set(hex(1), finalSnapshot(hex(1), { stages: {
      convert: { ...base.stages.convert, method: 1, reread_failed: "docling_timeout" }, describe: { ...base.stages.describe, method: 1, rules: "a".repeat(64), reread_failed: "model_timeout" }
    } }))
    const version = (await h.states(["f1", 1])).versions[0]!
    expect(version.failure).toBeUndefined()
    const { convert, describe } = version.service as unknown as { convert: Record<string, unknown>; describe: Record<string, unknown> }
    expect([convert.state, convert.rereadFailed, describe.rereadFailed]).toEqual(["done", "docling_timeout", "model_timeout"])
    expect(["method" in convert, "method" in describe, "rules" in describe]).toEqual([false, false, false])
    h.script.set(hex(1), finalSnapshot(hex(1), { stages: { ...base.stages, convert: { ...base.stages.convert, renewal_failed: "model_answer_invalid" } } }))
    const kept = (await h.states(["f1", 1])).versions[0]!.service as unknown as { convert: Record<string, unknown> }
    expect([kept.convert.renewalFailed, kept.convert.rereadFailed]).toEqual(["model_answer_invalid", undefined])
  })
})

describe("SPEC-111 AC-1 the view keeps jobs_not_run and never refuses a row for it", () => {
  const entry = { job: "read_pages", reason: "text_incomplete", units: 1 }
  const withJobs = (digest: string, value: unknown) => {
    const base = finalSnapshot(digest)
    return finalSnapshot(digest, { stages: { ...base.stages, convert: { ...base.stages.convert, ...(value === undefined ? {} : { jobs_not_run: value }) } } })
  }
  const jobsOf = async (value: unknown) => {
    const h = current
    h.blob(1, "text"); h.file({ id: "f1", contentId: contentOf(1), path: "f1.txt" })
    h.script.set(hex(1), withJobs(hex(1), value))
    const version = (await h.states(["f1", 1])).versions[0]!
    expect(version.failure).toBeUndefined()
    expect(version.service).toMatchObject({ known: true, final: true })
    return (version.service as { convert: { jobsNotRun?: unknown } }).convert.jobsNotRun
  }

  it("carries one well-formed entry", async () => {
    expect(await jobsOf([entry])).toEqual([entry])
  })

  it("is absent when the service sent none", async () => {
    expect(await jobsOf(undefined)).toBeUndefined()
  })

  it("gives the first 16 of 20 well-formed entries, in order", async () => {
    const twenty = Array.from({ length: 20 }, (_, i) => ({ job: "read_pages", reason: `r${i}`, units: i + 1 }))
    expect(await jobsOf(twenty)).toEqual(twenty.slice(0, 16))
  })

  it("drops malformed entries, and is absent when none is left", async () => {
    expect(await jobsOf("text_incomplete")).toBeUndefined()
    expect(await jobsOf({ job: "read_pages" })).toBeUndefined()
    expect(await jobsOf([{ ...entry, units: 0 }])).toBeUndefined()
    expect(await jobsOf([{ ...entry, units: 1.5 }, { ...entry, units: 1_000_001 }])).toBeUndefined()
    expect(await jobsOf([{ ...entry, reason: "Text" }])).toBeUndefined()
    expect(await jobsOf([{ reason: "text_incomplete", units: 1 }])).toBeUndefined()
    expect(await jobsOf([null, 3, entry, { ...entry, reason: "BAD" }, { ...entry, job: "x".repeat(65) }])).toEqual([entry])
  })

  it("keeps the first 16 of 5,000 entries, and drops the malformed ones among them", () => {
    const many = Array.from({ length: 5000 }, (_, i) => ({ job: "read_pages", reason: `r${i}`, units: i + 1 }))
    expect(jobsNotRunOf(many)).toEqual(many.slice(0, 16))
    const mixed = Array.from({ length: 5000 }, (_, i) => i % 2 === 0 ? { ...entry, units: 0 } : { job: "read_pages", reason: `r${i}`, units: i })
    expect(jobsNotRunOf(mixed)).toEqual(mixed.filter((_, i) => i % 2 === 1).slice(0, 16))
    expect(jobsNotRunOf(Array.from({ length: 5000 }, () => ({ ...entry, units: 0 })))).toBeUndefined()
  })

  it("decodes the service's snapshot and a lookup row whatever jobs_not_run holds", () => {
    for (const value of [[entry], "x", 7, null, { a: 1 }, Array.from({ length: 5000 }, () => entry)]) {
      const snapshot = withJobs(hex(1), value)
      expect(() => Schema.decodeUnknownSync(SnapshotSchema)(snapshot)).not.toThrow()
    }
  })

  it("gives the note from before while the file is read again, and none once that reading has failed", async () => {
    const h = current
    const before = "# Before\n"
    const sha256 = createHash("sha256").update(before).digest("hex")
    const again = (convert: object) => ({ ...withJobs(hex(1), undefined), note: null, final: false, stages: { convert, describe: { state: "skipped" } },
      previous_note: { epoch: 1, note: { markdown: before, sha256, header: {} } } }) as any
    h.script.set(hex(1), again({ state: "waiting" }))
    expect(await settle(h.view.service.note(contentOf(1)))).toMatchObject({ _tag: "Right", right: { found: false, previous: { epoch: 1, sha256, markdown: before } } })
    h.script.set(hex(1), again({ state: "failed", reason: "model_error" }))
    expect(await settle(h.view.service.note(contentOf(1)))).toEqual({ _tag: "Right", right: { found: false } })
  })

  it("shows a file whose new text waits for its description in a renewal as one that is still being read, with the note from before", async () => {
    const h = current
    const before = "# Before, described\n"
    const sha256 = createHash("sha256").update(before).digest("hex")
    const base = withJobs(hex(1), [entry]) as any
    const renewed = (renewing: boolean) => ({ ...base, final: false, state: "waiting", reason: "not_described", publication_seq: 7,
      stages: { convert: { ...base.stages.convert, state: "done", model: "m-page" }, describe: { state: "waiting", reason: "not_described" } },
      previous_note: { epoch: 1, note: { markdown: before, sha256, header: {} } }, ...(renewing ? { renewing: true } : {}) })
    h.blob(1, "text"); h.file({ id: "f1", contentId: contentOf(1), path: "f1.txt" })
    h.script.set(hex(1), renewed(true))
    expect(await settle(h.view.service.note(contentOf(1)))).toMatchObject({ _tag: "Right", right: { found: false, previous: { epoch: 1, sha256, markdown: before } } })
    const service = (await h.states(["f1", 1])).versions[0]!.service as any
    expect([service.convert, service.describe, service.note, service.previousNote, service.final]).toEqual([
      { state: "waiting", reason: "intake_unfinished" }, { state: "skipped", reason: "not_converted" }, null, { epoch: 1, sha256 }, false])
    // A start that a person chose for the file shows the new text at once, as before.
    h.script.set(hex(1), renewed(false))
    expect(await settle(h.view.service.note(contentOf(1)))).toMatchObject({ _tag: "Right", right: { found: true } })
    expect(((await h.states(["f1", 1])).versions[0]!.service as any).convert.state).toBe("done")
  })

  it("reads the note whatever jobs_not_run holds", async () => {
    const h = current
    h.script.set(hex(1), withJobs(hex(1), "bad"))
    expect(await settle(h.view.service.note(contentOf(1)))).toMatchObject({ _tag: "Right", right: { found: true, final: true } })
  })
})
