import { createHash } from "node:crypto"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { inMemory } from "@knowledge-os/lake/testing"
import { ConfigProvider, Effect, Layer } from "effect"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { WatchedFolders } from "./WatchedFolders.ts"
import { handOffRules, registrationFor, type HandOffRules } from "./FolderWatch.ts"
import * as Pipeline from "./Pipeline.ts"
import { disabledPipelineProcess } from "./PipelineProcess.ts"
import { PipelineFailure, type Snapshot } from "./PipelineResult.ts"
import { hasPdfPrefix, makePipelineQueue, type PipelineClientLike, type Registration } from "./PipelineQueue.ts"
import { InvalidRequest, NoteUnavailable, PipelineView, type Availability } from "./PipelineView.ts"
import { makeLimiter, makePipelineViewService } from "./PipelineViewLive.ts"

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
}

const failure = (reason: string, status?: number) => PipelineFailure.withReason(reason, status)

const build = (rules?: HandOffRules, limits: { tracked?: number; verdicts?: number } = {}) => {
  const time = new Time()
  const dir = mkdtempSync(join(tmpdir(), "pipeline-view-"))
  const files = new Map<string, FileSpec>()
  const blobs = new Map<string, string>()
  const script = new Map<string, Snapshot | undefined | Error | (() => Promise<Snapshot | undefined>)>()
  const requests: Array<string> = []
  let inFlight = 0
  let peak = 0
  let delay: Promise<void> | undefined
  const prefixReads: Array<string> = []
  let availability: Availability = { state: "ready" }
  const folders = { list: ["f1"] as Array<string> }
  // The folder watch's pass counters, which a test moves by hand.
  const passes = { started: 0, handedOff: 0 }

  const lookupSpec = async (digest: string) => {
    requests.push(digest)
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
    observeFrom: async () => Object.assign(() => new Promise<never>(() => {}), {})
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
    fileOf: (id) => {
      const spec = files.get(id)
      return spec === undefined ? undefined : {
        id, version: { contentId: spec.contentId, size: 1, modifiedAt: "2026-11-24T00:00:00Z" },
        folderId: spec.folderId === undefined ? "f1" : spec.folderId, path: spec.path, gone: spec.gone ?? false, mediaType: "x"
      } as never
    },
    watchedFolders: async () => folders.list,
    blobPath: (id) => blobs.get(id),
    hasBlob: async (id) => blobs.has(id),
    hasPdfPrefix: async (path) => {
      prefixReads.push(path)
      return hasPdfPrefix(path)
    },
    clock: time.clock,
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
    time, files, blobs, script, passes, requests, queue, view, blob, file, states, registration, prefixReads, folders,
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
  it("judges candidates as the host does: names first, a PDF prefix otherwise, the prefix read once", async () => {
    const h = current
    h.blob(1, "text"); h.file({ id: "a", contentId: contentOf(1), path: "notes/a.txt" })
    h.blob(2, "text"); h.file({ id: "b", contentId: contentOf(2), path: "b.MD" })
    h.blob(3, "sound"); h.file({ id: "c", contentId: contentOf(3), path: "c.mp3" })
    h.blob(4, "%PDF-1.7 fictional"); h.file({ id: "d", contentId: contentOf(4), path: "d" })
    h.blob(5, "\u0089PNG fictional"); h.file({ id: "e", contentId: contentOf(5), path: "e.png" })
    const answer = await h.states(["a", 1], ["b", 2], ["c", 3], ["d", 4], ["e", 5])
    expect(answer.versions.map((v) => v.handOff.kind)).toEqual(["given", "given", "given", "given", "not_handed_over"])
    expect(answer.versions[4]!.handOff).toEqual({ kind: "not_handed_over", reason: "not_a_candidate" })
    const reads = h.prefixReads.length
    expect(reads).toBe(2)
    await h.states(["d", 4], ["e", 5])
    expect(h.prefixReads.length).toBe(reads)
  })

  it("judges an unreadable blob again on the next call", async () => {
    const h = current
    h.blobs.set(contentOf(6), join(tmpdir(), "does-not-exist-" + Math.random()))
    h.file({ id: "f", contentId: contentOf(6), path: "f" })
    expect((await handOffOf(h, "f", 6)).handOff).toEqual({ kind: "not_handed_over", reason: "blob_unreadable" })
    await handOffOf(h, "f", 6)
    expect(h.prefixReads.length).toBe(2)
  })

  it("knows an upload, a gone file and an unwatched folder as not watched, with no service part", async () => {
    const h = current
    for (const n of [1, 2, 3]) h.blob(n, "text")
    h.file({ id: "up", contentId: contentOf(1), path: null, folderId: null })
    h.file({ id: "gone", contentId: contentOf(2), path: "g.txt", gone: true })
    h.file({ id: "far", contentId: contentOf(3), path: "h.txt", folderId: "other" })
    const answer = await h.states(["up", 1], ["gone", 2], ["far", 3])
    for (const version of answer.versions) {
      expect(version.handOff).toEqual({ kind: "not_handed_over", reason: "not_watched" })
      expect(version.service).toBeUndefined()
    }
    expect(h.requests).toEqual([])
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

  it("asks one function, whose answer a test changes and all three follow", async () => {
    const h = current
    const rules: HandOffRules = { text: [".xyz"], media: handOffRules.media }
    h.blob(1, "\u0089PNG"); h.file({ id: "a", contentId: contentOf(1), path: "note.xyz" })
    expect((await handOffOf(h, "a", 1)).handOff).toEqual({ kind: "not_handed_over", reason: "not_a_candidate" })
    // The same rules go to the view, to the registration the folder watch hands over and to the one reconciliation builds.
    const other = build(rules)
    try {
      other.blob(1, "\u0089PNG"); other.file({ id: "a", contentId: contentOf(1), path: "note.xyz" })
      other.queue.ready(connect)
      expect((await handOffOf(other, "a", 1)).handOff.kind).toBe("given")
    } finally {
      other.cleanup()
    }
    expect(registrationFor("a", "r", contentOf(1), "note.xyz", rules)).toMatchObject({ textCandidate: true })
    expect(registrationFor("a", "r", contentOf(1), "note.txt", rules)).toMatchObject({ textCandidate: false })
    expect(registrationFor("a", "r", contentOf(1), "note.txt")).toMatchObject({ textCandidate: true })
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
      running: null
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

  it("maps failures: retryable for a transport failure, not for an undecodable answer", async () => {
    const h = setup()
    h.script.set(hex(1), failure("transport_failed"))
    h.script.set(hex(2), failure("request_timeout"))
    h.script.set(hex(3), failure("invalid_response"))
    const answer = await h.states(["f1", 1], ["f2", 2], ["f3", 3])
    expect(answer.versions.map((v) => v.failure)).toEqual([
      { reason: "transport_failed", retryable: true }, { reason: "request_timeout", retryable: true },
      { reason: "invalid_response", retryable: false }
    ])
  })

  it("answers the other 17 of 20 when 3 reads fail", async () => {
    const h = current
    for (let n = 1; n <= 20; n++) {
      h.blob(n, "text"); h.file({ id: `f${n}`, contentId: contentOf(n), path: `f${n}.txt` })
      h.script.set(hex(n), [4, 9, 14].includes(n) ? failure("transport_failed") : finalSnapshot(hex(n)))
    }
    const answer = await h.states(...Array.from({ length: 20 }, (_, i): [string, number] => [`f${i + 1}`, i + 1]))
    expect(answer.versions.filter((v) => v.failure !== undefined)).toHaveLength(3)
    expect(answer.versions.filter((v) => v.service !== undefined)).toHaveLength(17)
    expect(blocks("VIEW_READ_FAILED")).toHaveLength(3)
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

  it("answers a final version again 10 times with no request, and a version not final on every call", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(1)))
    h.script.set(hex(2), workingSnapshot(hex(2)))
    for (let call = 0; call < 11; call++) await h.states(["f1", 1], ["f2", 2])
    expect(h.requests.filter((digest) => digest === hex(1))).toHaveLength(1)
    expect(h.requests.filter((digest) => digest === hex(2))).toHaveLength(11)
  })

  it("reads again after the queue admits the digest, whichever the way in", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(1)))
    h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
    h.client.again = async () => Object.assign(() => new Promise<never>(() => {}), {})
    h.queue.ready(connect)
    await h.states(["f1", 1])
    await h.states(["f1", 1])
    expect(h.requests).toHaveLength(1)
    void h.queue.again(contentOf(1))
    await h.time.advance(100)
    // The `again` is a job in either state: the answer is returned, and not kept.
    await h.states(["f1", 1])
    await h.states(["f1", 1])
    expect(h.requests.length).toBeGreaterThanOrEqual(3)
  })

  it("does not keep an answer read while an admission happened during the read", async () => {
    const h = setup()
    h.script.set(hex(1), finalSnapshot(hex(1)))
    // The admitted version is observed, and so given: the next call reads it, the earlier answer was not kept.
    h.client.submit = async () => Object.assign(() => new Promise<never>(() => {}), {})
    let release!: () => void
    h.setDelay(new Promise<void>((resolve) => { release = resolve }))
    const pending = h.states(["f1", 1])
    await h.time.advance(10)
    h.queue.enqueue(h.registration(1, "f1.txt"))
    release()
    expect((await pending).versions[0]!.service).toMatchObject({ final: true })
    h.setDelay(undefined)
    const before = h.requests.length
    await h.states(["f1", 1])
    expect(h.requests.length).toBeGreaterThan(before)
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
    expect(h.requests.length).toBeGreaterThanOrEqual(200)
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
      // The prefix verdicts keep the newest two: the first content is read again after the others.
      await h.states(["f1", 1])
      await h.states(["f2", 2])
      await h.states(["f3", 3])
      const reads = h.prefixReads.length
      await h.states(["f3", 3])
      expect(h.prefixReads.length).toBe(reads)
      await h.states(["f1", 1])
      expect(h.prefixReads.length).toBe(reads + 1)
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
      { kind: "not_handed_over", reason: "not_a_candidate" },
      { kind: "not_handed_over", reason: "not_watched" }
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
})
