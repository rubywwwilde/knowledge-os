import { subscribe, unsubscribe } from "node:diagnostics_channel"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { FormatHint } from "./FolderWatch.ts"
import type { ClientResult, PipelineClientContext, Prepared } from "./PipelineClient.ts"
import { intakeLimit, limits, makePipelineQueue, noStatusReads, REPROCESS_ACK_MS, type PipelineClientLike, type Registration } from "./PipelineQueue.ts"
import type { Snapshot } from "./PipelineResult.ts"

// A clock and timers the test moves by hand, so that minutes pass in no time.
class Time {
  now = 0
  #timers: Array<{ at: number; run: () => void; live: boolean }> = []
  readonly clock = () => this.now
  readonly timer = (run: () => void, ms: number) => {
    const entry = { at: this.now + ms, run, live: true }
    this.#timers.push(entry)
    return () => { entry.live = false }
  }
  sleep(ms: number) {
    return new Promise<void>((resolve) => { this.timer(resolve, ms) })
  }
  async settle() {
    for (let turn = 0; turn < 30; turn++) await Promise.resolve()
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
const registration = (n: number, extra: Partial<Registration> = {}): Registration => ({
  fileId: `file-${n}`, run: "run", contentId: contentOf(n), textCandidate: true, ...extra
})

const ok = (digest: string): ClientResult => ({
  ok: true, digest, itemId: "item", epoch: 0, unit: "unit", markdownSha256: "m", bodySha256: "b",
  describe: { state: "skipped", reason: "model_not_configured" }, convert: { state: "done" }, markdown: "x"
} as unknown as ClientResult)

// The trace lines as written; a test parses only the blocks it asks for (a hundred thousand lines are written by one).
let lines: Array<string> = []
let spy: ReturnType<typeof vi.spyOn>
const blocks = (block: string) =>
  lines.filter((line) => line.includes(`"block":"${block}"`)).map((line) => JSON.parse(line) as Record<string, unknown>)

beforeEach(() => {
  lines = []
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line !== "") lines.push(line)
    return true
  })
})
afterEach(() => spy.mockRestore())

/** A service stand-in: what it answers to a submission, and how an observation of it goes. */
const fakeClient = (time: Time, script: {
  submit?: (path: string, ctx: PipelineClientContext, calls: number) => Prepared | Promise<Prepared>
  observation?: (ctx: PipelineClientContext) => Promise<ClientResult>
}) => {
  const submits: Array<{ digest: string; at: number; text: boolean; media: boolean; format: FormatHint | undefined }> = []
  let inFlight = 0
  let peak = 0
  const calls = new Map<string, number>()
  const client: { -readonly [K in keyof PipelineClientLike]: PipelineClientLike[K] } = {
    submit: async (_path, ctx, text = false, media = false, format) => {
      submits.push({ digest: ctx.digest, at: time.now, text, media, format })
      const count = (calls.get(ctx.digest) ?? 0) + 1
      calls.set(ctx.digest, count)
      inFlight += 1
      peak = Math.max(peak, inFlight)
      try {
        await time.sleep(10)
        if (script.submit) return await script.submit(_path, ctx, count)
        return Object.assign(() => (script.observation ?? (async () => ok(ctx.digest)))(ctx), {})
      } finally {
        inFlight -= 1
      }
    },
    again: async () => { throw new Error("not used") },
    recover: async () => { throw new Error("not used") },
    lookup: async () => undefined,
    observeFrom: async (ctx) => Object.assign(() => (script.observation ?? (async () => ok(ctx.digest)))(ctx), {}),
    ...noStatusReads
  }
  return { client, submits, peak: () => peak }
}

const outcomesOf = () => {
  const seen: Array<{ operationId: string; result: ClientResult }> = []
  const listener = (message: unknown) => seen.push(message as { operationId: string; result: ClientResult })
  subscribe("knowledge-os.pipeline.result", listener)
  return { seen, stop: () => unsubscribe("knowledge-os.pipeline.result", listener) }
}

const connect = { origin: "http://127.0.0.1:1", token: "t" }

describe("PipelineQueue hand-off", () => {
  it("bounds the submission backlog until an observer is available and still admits an explicit request", async () => {
    const time = new Time()
    let release!: () => void
    const holding = new Promise<void>((resolve) => { release = resolve })
    const fake = fakeClient(time, { observation: async (ctx) => { await holding; return ok(ctx.digest) } })
    fake.client.again = vi.fn(async (ctx) => async () => ok(ctx.digest))
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    for (let n = 1; n <= 100; n++) queue.enqueue(registration(n))
    await time.advance(1_000)
    expect(fake.submits).toHaveLength(68)
    const explicit = queue.again(contentOf(101))
    await time.advance(100)
    expect(fake.client.again).toHaveBeenCalledOnce()
    release()
    await time.advance(1_000)
    expect(fake.submits).toHaveLength(100)
    expect(await explicit).toMatchObject({ ok: true, digest: hex(101) })
  })

  it("takes in every file while no description can start, and reports each once after a start of the service (SPEC-327, B2.3)", async () => {
    const time = new Time()
    const held = (digest: string): ClientResult => ({ ok: false, waiting: true, digest, epoch: 0, reason: "description_waiting" })
    const seen = outcomesOf()
    try {
      const fake = fakeClient(time, { observation: async (ctx) => held(ctx.digest) })
      const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
      queue.ready(connect)
      for (let n = 1; n <= 80; n++) queue.enqueue(registration(n))
      await time.advance(2_000)
      expect(fake.submits).toHaveLength(80)
      queue.enqueue(registration(81))
      await time.advance(100)
      expect(fake.submits).toHaveLength(81)
      expect(blocks("OBSERVATION_HELD")).toHaveLength(81)
      expect(blocks("OUTCOME")).toHaveLength(0)
      expect(seen.seen).toEqual([])
      expect(queue.held(hex(1))).toBeUndefined()

      // The service starts again: a file that still waits is let go again, a finished one is reported, and only once.
      const all = Array.from({ length: 81 }, (_, n) => registration(n + 1))
      const state = (n: number) => ({ sha256: hex(n), epoch: 0, kind: "text", item_id: `item-${n}`, final: n !== 81,
        stages: { convert: { state: "done" }, describe: { state: n === 81 ? "waiting" : "done" } } }) as unknown as Snapshot
      const next = fakeClient(time, { observation: async (ctx) => ctx.digest === hex(81) ? held(ctx.digest) : ok(ctx.digest) })
      next.client.lookup = async (ctx) => state(parseInt(ctx.digest, 16))
      Object.assign(fake.client, next.client)
      for (let turn = 0; turn < 2; turn++) {
        queue.exited("child_exited")
        queue.ready(connect)
        await queue.reconcile(all, new AbortController().signal)
        await time.advance(2_000)
        expect(blocks("OUTCOME")).toHaveLength(80)
        expect(new Set(blocks("OUTCOME").map((line) => line["digest"])).size).toBe(80)
        expect(blocks("OBSERVATION_HELD")).toHaveLength(82 + turn)
      }
      expect(next.submits).toHaveLength(0)
    } finally {
      seen.stop()
    }
  })

  it("tells who asked for a restart that its result comes later, and does not count it as reported (SPEC-327, B2.3)", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const held = (digest: string): ClientResult => ({ ok: false, waiting: true, digest, epoch: 7, baseline: 0, reason: "description_waiting" })
    fake.client.again = async (ctx) => {
      ctx.markBaseline(0)
      ctx.acknowledged?.({ baseline: 0, epoch: 7 })
      return async () => held(ctx.digest)
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const whole = queue.again(contentOf(1))
    await time.advance(100)
    expect(await whole).toEqual(held(hex(1)))
    const alone = queue.reprocess(contentOf(2), "describe")
    await time.advance(100)
    expect(await alone).toEqual({ ok: true, baseline: 0, epoch: 7 })
    expect(queue.askedAgain(hex(2))).toBe(false)
    expect(blocks("OUTCOME")).toHaveLength(0)
    expect(blocks("OBSERVATION_HELD")).toHaveLength(2)
    fake.client.lookup = async (ctx) => ({ sha256: ctx.digest, epoch: 7, kind: "text", item_id: "item", final: true,
      stages: { convert: { state: "done" }, describe: { state: "done" } } }) as unknown as Snapshot
    await queue.reconcile([registration(1)], new AbortController().signal)
    await time.advance(100)
    expect(blocks("OUTCOME")).toMatchObject([{ digest: hex(1), ok: true }])
  })

  it("takes 40 versions in memory at once and submits them with at most 4 in flight, in order", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    for (let n = 1; n <= 40; n++) queue.enqueue(registration(n))
    // Enqueueing is synchronous: all 40 are held, none submitted, no worker yet.
    expect(blocks("HANDOFF_ENQUEUED")).toHaveLength(40)
    expect(fake.submits).toHaveLength(0)
    queue.ready(connect)
    await time.advance(1)
    expect(fake.submits).toHaveLength(4)
    await time.advance(2_000)
    expect(fake.submits).toHaveLength(40)
    expect(fake.peak()).toBeLessThanOrEqual(4)
    expect(fake.submits.map((entry) => entry.digest)).toEqual(Array.from({ length: 40 }, (_, n) => hex(n + 1)))
    expect(blocks("OUTCOME")).toHaveLength(40)
    expect(blocks("ADMISSION_SUSPENDED")).toHaveLength(0)
    expect(lines.join("\n")).not.toMatch(/watch_interrupted|admission_timeout|queue_busy/)
  })

  it("submits every version before the first conversion ends and ends them all ok, with no deadline, when each takes 5 minutes", async () => {
    const time = new Time()
    // The service converts one version at a time, five minutes each; the observation limit runs from the start of its work.
    let serviceFree = 0
    const fake = fakeClient(time, {
      observation: async (ctx) => {
        const start = Math.max(time.now, serviceFree)
        serviceFree = start + 5 * 60_000
        await time.sleep(start - time.now)
        ctx.markWorkStarted?.()
        await time.sleep(5 * 60_000)
        if (time.now >= ctx.deadline) return { ok: false, digest: ctx.digest, reason: "deadline", retryable: true }
        return ok(ctx.digest)
      }
    })
    const queue = makePipelineQueue(() => "/fictional/blob", true, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    for (let n = 1; n <= 20; n++) queue.enqueue(registration(n))
    await time.advance(5_000)
    expect(fake.submits).toHaveLength(20)
    expect(blocks("OUTCOME")).toHaveLength(0)
    expect(fake.peak()).toBeLessThanOrEqual(4)
    await time.advance(21 * 5 * 60_000)
    const done = blocks("OUTCOME")
    expect(done).toHaveLength(20)
    expect(done.every((record) => record.ok === true)).toBe(true)
    expect(blocks("LIMIT_STARTED")).toHaveLength(20)
    expect(blocks("LIMIT_STARTED").every((record) => record.limit_ms === limits.model)).toBe(true)
  })

  it("takes the document limit from the models file's check, whenever it is made before the worker is ready (SPEC-064)", async () => {
    for (const configured of [true, false]) {
      lines = []
      const time = new Time()
      const fake = fakeClient(time, {
        observation: async (ctx) => {
          ctx.markWorkStarted?.()
          return ok(ctx.digest)
        }
      })
      // Built with the opposite answer, as the layer builds it before the first start.
      const queue = makePipelineQueue(() => "/fictional/blob", !configured, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
      queue.setModelsConfigured(configured)
      queue.ready(connect)
      queue.enqueue(registration(1))
      await time.advance(5_000)
      expect(blocks("LIMIT_STARTED").map((record) => record.limit_ms)).toEqual([configured ? limits.model : limits.plain])
    }
  })

  it("gives a watched version handed over before the check the limit the check gives, when its work starts (SPEC-064)", async () => {
    for (const configured of [true, false]) {
      lines = []
      const time = new Time()
      const fake = fakeClient(time, {
        observation: async (ctx) => {
          ctx.markWorkStarted?.()
          return ok(ctx.digest)
        }
      })
      const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
      // Handed over while the pipeline is syncing or down: no check has been read yet.
      queue.enqueue(registration(1))
      queue.setModelsConfigured(configured)
      queue.ready(connect)
      await time.advance(5_000)
      expect(blocks("LIMIT_STARTED").map((record) => record.limit_ms)).toEqual([configured ? limits.model : limits.plain])
    }
  })

  it("ends a version whose work started longer ago than its lane's limit with the reason deadline", async () => {
    const time = new Time()
    const fake = fakeClient(time, {
      observation: async (ctx) => {
        ctx.markWorkStarted?.()
        expect(ctx.deadline).toBe(time.now + limits.plain)
        await time.sleep(limits.plain + 1_000)
        return time.now >= ctx.deadline ? { ok: false, digest: ctx.digest, reason: "deadline", retryable: true } : ok(ctx.digest)
      }
    })
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1))
    await time.advance(limits.plain + 5_000)
    expect(blocks("OUTCOME").map((record) => [record.ok, record.reason])).toEqual([[false, "deadline"]])
  })

  it("has no limit while the version waits in the service, and gives each lane its own", async () => {
    const time = new Time()
    const seen: Array<{ deadline: number }> = []
    const fake = fakeClient(time, {
      observation: async (ctx) => {
        seen.push({ deadline: ctx.deadline })
        ctx.markWorkStarted?.()
        seen.push({ deadline: ctx.deadline - time.now })
        return ok(ctx.digest)
      }
    })
    const queue = makePipelineQueue(() => "/fictional/blob", true, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1))
    queue.enqueue(registration(2, { mediaCandidate: true, textCandidate: false }))
    await time.advance(100)
    expect(seen.map((entry) => entry.deadline)).toEqual([Infinity, limits.model, Infinity, limits.media])
  })

  it("retries a retryable refusal after 1 s and then 2 s, and ends a refusal that is not retryable at once", async () => {
    const time = new Time()
    const refused = (reason: string) => Object.assign(async () => ok("x"), {
      refused: { ok: false, digest: "x", reason, retryable: true } as const
    })
    const fake = fakeClient(time, {
      submit: (_path, ctx, count) => ctx.digest === hex(1)
        ? (count <= 2 ? refused("queue_full") : Object.assign(async () => ok(ctx.digest), {}))
        : Object.assign(async () => ok(ctx.digest), { refused: { ok: false as const, digest: ctx.digest, reason: "source_digest_mismatch" } })
    })
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1))
    queue.enqueue(registration(2))
    await time.advance(210)
    expect(queue.hostHealth()).toEqual([{ stage: "dispatch", state: "retry_wait", count: 1,
      attempts: 1, oldestWaitMs: 200, reason: "queue_full", retryInMs: 800 }])
    await time.advance(9_790)
    expect(queue.hostHealth()).toEqual([])
    const first = fake.submits.filter((entry) => entry.digest === hex(1)).map((entry) => entry.at)
    // Each attempt takes the fake service 10 ms to answer: the waits are 1 s and 2 s after the answers.
    expect(first.map((at) => at - first[0]!)).toEqual([0, 1_010, 3_020])
    expect(blocks("SUBMIT_RETRY_SCHEDULED").map((record) => record.delay_ms)).toEqual([1_000, 2_000])
    const outcomes = blocks("OUTCOME")
    expect(outcomes.map((record) => [record.digest, record.ok, record.reason])).toEqual([
      [hex(2), false, "source_digest_mismatch"], [hex(1), true, undefined]
    ])
    expect(fake.submits.filter((entry) => entry.digest === hex(2))).toHaveLength(1)
  })

  it("doubles the wait up to 30 s", async () => {
    const time = new Time()
    const fake = fakeClient(time, {
      submit: () => Object.assign(async () => ok("x"), { refused: { ok: false as const, digest: "x", reason: "transport_failed", retryable: true } })
    })
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1))
    await time.advance(200_000)
    expect(blocks("SUBMIT_RETRY_SCHEDULED").map((record) => record.delay_ms).slice(0, 8))
      .toEqual([1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000, 30_000])
  })

  it("gives two entries for one digest one submission and two outcomes with the same result", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    const published = outcomesOf()
    try {
      queue.ready(connect)
      queue.enqueue(registration(1))
      queue.enqueue(registration(1, { fileId: "another-file" }))
      await time.advance(1_000)
      expect(fake.submits).toHaveLength(1)
      expect(blocks("LINKED")).toHaveLength(1)
      const outcomes = blocks("OUTCOME")
      expect(outcomes).toHaveLength(2)
      expect(new Set(outcomes.map((record) => record.operation_id)).size).toBe(2)
      expect(published.seen).toHaveLength(2)
      expect(published.seen[0]!.result).toBe(published.seen[1]!.result)
    } finally {
      published.stop()
    }
  })

  it("submits every placement with the hint of its name, and an unhinted one without, reading no blob (SPEC-022)", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1, { textCandidate: false }))
    queue.enqueue(registration(2, { textCandidate: false, format: "docx" }))
    queue.enqueue(registration(3))
    await time.advance(100)
    const byDigest = new Map(fake.submits.map((entry) => [entry.digest, entry]))
    expect(byDigest.get(hex(1))).toMatchObject({ text: false, media: false, format: undefined })
    expect(byDigest.get(hex(2))).toMatchObject({ text: false, media: false, format: "docx" })
    expect(byDigest.get(hex(3))).toMatchObject({ text: true, format: undefined })
    expect(blocks("CANDIDATE_SELECTED").map((record) => [record.digest, record.kind]).sort())
      .toEqual([[hex(1), "-"], [hex(2), "docx"]])
    expect(blocks("TEXT_CANDIDATE_SELECTED")).toHaveLength(1)
    for (const gone of ["PREFIX_SELECTED", "PREFIX_SKIPPED", "PREFIX_UNREADABLE"]) expect(blocks(gone)).toEqual([])
    expect(blocks("OUTCOME").map((record) => record.reason)).not.toContain("not_pdf")
  })

  it("never answers a hinted version by an unhinted submission: it waits and is admitted again when that job ends", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    // The same bytes under a name with no format, then under a name of one (the second file, a copy).
    queue.enqueue(registration(1, { textCandidate: false }))
    queue.enqueue(registration(1, { fileId: "copy", textCandidate: false, format: "docx" }))
    // A third version of the same bytes with the first one's hint is answered with it.
    queue.enqueue(registration(1, { fileId: "other", textCandidate: false }))
    expect(blocks("LINK_DEFERRED")).toHaveLength(1)
    expect(blocks("LINK_DEFERRED")[0]).toMatchObject({ digest: hex(1), hint: "docx", file_id: "copy" })
    expect(blocks("LINKED")).toHaveLength(1)
    await time.advance(1_000)
    expect(fake.submits.map((entry) => entry.format)).toEqual([undefined, "docx"])
    const enqueued = blocks("HANDOFF_ENQUEUED")
    expect(enqueued.map((record) => record.origin)).toEqual(["handoff", "deferred"])
    // Each file's version has its own outcome: the unhinted job's two, the hinted version's one.
    expect(blocks("OUTCOME")).toHaveLength(3)
  })

  it("links a hinted job to an unhinted version of its bytes, and two hints of one digest give the first one's job", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1, { textCandidate: false, format: "csv" }))
    queue.enqueue(registration(1, { fileId: "plain", textCandidate: false }))
    queue.enqueue(registration(1, { fileId: "text" }))
    expect(blocks("LINKED")).toHaveLength(1)
    expect(blocks("LINK_DEFERRED")).toHaveLength(1)
    await time.advance(1_000)
    expect(fake.submits.map((entry) => [entry.format, entry.text])).toEqual([["csv", false], [undefined, true]])
  })

  it("keeps 100,000 entries, drops the rest with a count, and asks for a reconciliation when the intake has drained", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let asked = 0
    const queue = makePipelineQueue(() => "/fictional/blob", false, {
      clock: time.clock, timer: time.timer, makeClient: () => fake.client, reconcile: () => { asked += 1 }
    })
    for (let n = 1; n <= intakeLimit + 3; n++) queue.enqueue(registration(n))
    expect(blocks("OUTCOME")).toHaveLength(0)
    const overflow = blocks("HANDOFF_OVERFLOW")
    expect(overflow).toHaveLength(3)
    expect(overflow[0]).toMatchObject({ intake: intakeLimit, limit: intakeLimit, importance: 10 })
    expect(asked).toBe(0)
    queue.ready(connect)
    await time.advance(1)
    expect(asked).toBe(0)
    await time.advance(500_000)
    expect(asked).toBe(1)
    expect(fake.submits).toHaveLength(intakeLimit)
  }, 240_000)

  it("refuses an explicit request only with digest_busy, never queue_busy", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    fake.client.again = async (ctx) => Object.assign(() => Promise.resolve(ok(ctx.digest)), {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    for (let n = 1; n <= 40; n++) queue.enqueue(registration(n))
    const busy = await queue.again(contentOf(5))
    expect(busy).toMatchObject({ ok: false, reason: "digest_busy", retryable: true })
    const other = queue.again(contentOf(500))
    queue.ready(connect)
    await time.advance(5_000)
    expect(await other).toMatchObject({ ok: true })
  })
})

describe("PipelineQueue of one workspace (SPEC-102, AC-12)", () => {
  it("names its workspace in every line it writes and every message on its channels", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const before: Array<Record<string, unknown>> = []
    const onBefore = (message: unknown) => before.push(message as Record<string, unknown>)
    subscribe("knowledge-os.pipeline.before-submit", onBefore)
    const outcomes = outcomesOf()
    try {
      const queue = makePipelineQueue(() => "/fictional/blob", false, {
        clock: time.clock, timer: time.timer, makeClient: () => fake.client, workspace: "a"
      })
      queue.ready(connect)
      queue.enqueue(registration(1))
      await time.advance(1_000)
      expect(fake.submits).toHaveLength(1)
      expect(before.map((message) => message["workspace"])).toEqual(["a"])
      expect(outcomes.seen.map((message) => (message as unknown as Record<string, unknown>)["workspace"])).toEqual(["a"])
      const written = lines.map((line) => JSON.parse(line) as Record<string, unknown>)
      expect(written.length).toBeGreaterThan(0)
      expect(written.every((record) => record["workspace"] === "a")).toBe(true)
    } finally {
      unsubscribe("knowledge-os.pipeline.before-submit", onBefore)
      outcomes.stop()
    }
  })
})

describe("PipelineQueue worker lifecycle", () => {
  it("reconciles the durable item on a replacement worker when the original acknowledgement was lost", async () => {
    const time = new Time()
    const placed = registration(1)
    const old = fakeClient(time, { submit: (_path, { digest }) => Object.assign(async () => ok(digest), {
      refused: { ok: false as const, digest, reason: "request_timeout", retryable: true }
    }) })
    const current = fakeClient(time, {})
    current.client.lookup = vi.fn(async () => ({
      sha256: hex(1), epoch: 0, kind: "text", item_id: "item", final: true,
      stages: { convert: { state: "done" }, describe: { state: "waiting" } }
    }) as Snapshot)
    const queue = makePipelineQueue(() => "/fictional/blob", false, {
      clock: time.clock, timer: time.timer, makeClient: ({ token }) => token === connect.token ? old.client : current.client,
      reconcile: () => { void queue.reconcile([placed], new AbortController().signal) }
    })
    queue.ready(connect)
    queue.enqueue(placed)
    await time.advance(200)
    expect(queue.held(hex(1))?.where).toBe("retry_wait")
    queue.exited("child_exited")
    queue.ready({ ...connect, token: "next" })
    await queue.reconcile([placed], new AbortController().signal)
    await time.advance(1_000)
    expect(old.submits).toHaveLength(1)
    expect(current.client.lookup).toHaveBeenCalledOnce()
    expect(current.submits).toHaveLength(0)
    expect(blocks("OUTCOME")).toMatchObject([{ ok: true, digest: hex(1) }])
  })

  it("suspends observations when the worker exits, keeps the intake, and submits it to the next worker", async () => {
    const time = new Time()
    const generations: Array<number> = []
    let current = 0
    const waiters: Array<() => void> = []
    const fake = fakeClient(time, {
      observation: async (ctx) => {
        generations.push(current)
        // Never ends by itself: the worker is killed.
        await new Promise<void>((_, reject) => ctx.signal.addEventListener("abort", () => reject(new Error("aborted")), { once: true }))
        waiters.push(() => undefined)
        return ok(ctx.digest)
      }
    })
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    for (let n = 1; n <= 8; n++) queue.enqueue(registration(n))
    await time.advance(1_000)
    expect(blocks("OBSERVATION_STARTED")).toHaveLength(4)
    expect(fake.submits).toHaveLength(8)
    current = 1
    queue.exited("child_exited")
    await time.advance(1)
    expect(blocks("OBSERVATION_SUSPENDED")).toHaveLength(8)
    expect(blocks("OBSERVATION_SUSPENDED")[0]).toMatchObject({ reason: "child_exited" })
    expect(blocks("OUTCOME")).toHaveLength(0)
    // New entries added while no worker runs stay in the intake.
    queue.enqueue(registration(9))
    queue.enqueue(registration(10))
    await time.advance(5_000)
    expect(fake.submits).toHaveLength(8)
    queue.ready(connect)
    await time.advance(1_000)
    expect(fake.submits.slice(8).map((entry) => entry.digest)).toEqual([hex(9), hex(10)])
    expect(blocks("CHILD_UNAVAILABLE")).toHaveLength(1)
  })

  it("keeps entries across three exits and submits them each time the worker is ready", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.enqueue(registration(1))
    for (let round = 0; round < 3; round++) {
      queue.exited("child_exited")
      queue.enqueue(registration(10 + round))
    }
    expect(fake.submits).toHaveLength(0)
    queue.ready(connect)
    await time.advance(1_000)
    expect(fake.submits.map((entry) => entry.digest)).toEqual([hex(1), hex(10), hex(11), hex(12)])
    expect(blocks("OUTCOME")).toHaveLength(4)
  })

  it("resubmits a submission that was in flight when the worker went away", async () => {
    const time = new Time()
    let release!: () => void
    const held = new Promise<void>((resolve) => { release = resolve })
    let first = true
    const fake = fakeClient(time, {
      submit: async (_path, ctx) => {
        if (first) {
          first = false
          await held
          return Object.assign(async () => ok(ctx.digest), { refused: { ok: false as const, digest: ctx.digest, reason: "transport_failed", retryable: true } })
        }
        return Object.assign(async () => ok(ctx.digest), {})
      }
    })
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1))
    await time.advance(100)
    queue.exited("child_exited")
    release()
    await time.advance(100)
    expect(blocks("OUTCOME")).toHaveLength(0)
    queue.ready(connect)
    await time.advance(1_000)
    expect(fake.submits).toHaveLength(2)
    expect(blocks("OUTCOME")).toHaveLength(1)
  })

  it("stops on host shutdown without an outcome for the versions it held, and answers an explicit request", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.enqueue(registration(1))
    const waiting = queue.again(contentOf(2))
    queue.close("host_shutdown")
    expect(await waiting).toMatchObject({ ok: false, reason: "host_shutdown", retryable: true })
    expect(blocks("INTAKE_STOPPED")).toHaveLength(1)
    queue.enqueue(registration(3))
    expect(blocks("HANDOFF_ENQUEUED")).toHaveLength(1)
    expect(blocks("OFFER_REJECTED").map((record) => record.reason)).toEqual(["host_shutdown"])
    expect(fake.submits).toHaveLength(0)
  })
})

describe("PipelineQueue reconciliation", () => {
  const snapshot = (over: Partial<Snapshot>): Snapshot => ({
    sha256: hex(0), item_id: "00000000-0000-7000-8000-000000000001", epoch: 0, kind: "text", final: true, state: "done",
    stage: "describe", reason: "described", stages: { convert: { state: "done" }, describe: { state: "done" } }, note: null, ...over
  } as unknown as Snapshot)

  it("looks every current version up first and submits, observes or counts it", async () => {
    const time = new Time()
    const looked: Array<string> = []
    const states: Record<string, Snapshot | undefined> = {
      [hex(1)]: undefined,
      [hex(2)]: snapshot({ kind: "unknown", final: true }),
      [hex(3)]: snapshot({ final: false }),
      [hex(4)]: snapshot({ final: true }),
      [hex(5)]: undefined
    }
    const fake = fakeClient(time, {})
    fake.client.lookup = async (ctx) => {
      looked.push(ctx.digest)
      return states[ctx.digest]
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const observedFrom: Array<string> = []
    const original = fake.client.observeFrom
    fake.client.observeFrom = (ctx, from) => { observedFrom.push(ctx.digest); return original(ctx, from) }
    const regs = [
      registration(1), registration(2), registration(3), registration(4), registration(4, { fileId: "copy" }),
      registration(5, { mediaCandidate: true, textCandidate: false })
    ]
    const summary = await queue.reconcile([...regs, { ...registration(6), textCandidate: false, mediaCandidate: false }], new AbortController().signal)
    // The sixth is a placement with no hint: every placement is offered, so it is looked up and submitted too.
    expect(summary).toEqual({ versions: 6, final: 1, observed: 1, submitted: 4, lookup_failed: 0, reported: 0, skipped: 0 })
    expect(looked.sort()).toEqual([hex(1), hex(2), hex(3), hex(4), hex(5), hex(6)])
    await time.advance(2_000)
    // Observed from its lookup, not submitted; the other four were submitted (media with its own lane).
    expect(observedFrom).toEqual([hex(3)])
    expect(fake.submits.map((entry) => entry.digest).sort()).toEqual([hex(1), hex(2), hex(5), hex(6)])
    const line = blocks("RECONCILED")[0]!
    expect(line).toMatchObject({ versions: 6, final: 1, observed: 1, submitted: 4, lookup_failed: 0, skipped: 0 })
    expect(line.versions).toBe((line.final as number) + (line.observed as number) + (line.submitted as number) + (line.lookup_failed as number))
    expect(typeof line.elapsed_ms).toBe("number")
  })

  it("keeps a hinted registration over an unhinted one for a digest, and submits a hinted version whose item is unknown", async () => {
    const time = new Time()
    const states: Record<string, Snapshot | undefined> = {
      [hex(1)]: undefined,
      [hex(2)]: snapshot({ kind: "unknown", final: true }),
      [hex(3)]: snapshot({ kind: "unknown", final: true })
    }
    const fake = fakeClient(time, {})
    fake.client.lookup = async (ctx) => states[ctx.digest]
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const plain = (n: number, extra: Partial<Registration> = {}) => registration(n, { textCandidate: false, ...extra })
    const summary = await queue.reconcile([
      plain(1), plain(1, { fileId: "named", format: "xlsx" }),
      plain(2, { format: "image" }), plain(3)
    ], new AbortController().signal)
    // The unknown item under an unhinted name is final and counted; under a format's name it is converted by it.
    expect(summary).toMatchObject({ versions: 3, final: 1, submitted: 2, skipped: 0 })
    await time.advance(2_000)
    expect(fake.submits.map((entry) => [entry.digest, entry.format]).sort()).toEqual([[hex(1), "xlsx"], [hex(2), "image"]])
  })

  it("submits a recording whose bytes the service holds as an item of no kind, so its lane promotes it", async () => {
    const time = new Time()
    const states: Record<string, Snapshot | undefined> = { [hex(1)]: snapshot({ kind: "unknown", final: true }) }
    const fake = fakeClient(time, {})
    fake.client.lookup = async (ctx) => states[ctx.digest]
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    // A file renamed from a name of no kind to a recording's name: the item the service holds is still of no kind.
    const summary = await queue.reconcile([{ ...registration(1, { textCandidate: false }), mediaCandidate: true }],
      new AbortController().signal)
    expect(summary).toMatchObject({ versions: 1, submitted: 1, final: 0 })
    await time.advance(2_000)
    expect(fake.submits.map((entry) => [entry.digest, entry.media])).toEqual([[hex(1), true]])
  })

  it("submits a recording whose bytes the service is still taking in under a name of no kind", async () => {
    const time = new Time()
    const states: Record<string, Snapshot | undefined> = {
      [hex(1)]: snapshot({ item_id: null, epoch: 0, kind: null, final: false, state: "waiting", stage: "convert", reason: "queued" })
    }
    const fake = fakeClient(time, {})
    fake.client.lookup = async (ctx) => states[ctx.digest]
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    // A recording renamed from a name of no kind while the worker was off: the old submission is still being taken
    // in, and its item will be of no kind unless the recording's own lane is submitted too.
    const summary = await queue.reconcile([{ ...registration(1, { textCandidate: false }), mediaCandidate: true }],
      new AbortController().signal)
    expect(summary).toMatchObject({ versions: 1, submitted: 1, final: 0 })
    await time.advance(2_000)
    expect(fake.submits.map((entry) => [entry.digest, entry.media])).toEqual([[hex(1), true]])
  })

  it("keeps the current name's version behind a job submitted under an older name, and converts it when that job ends", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    // The pass handed the file off under the name it had then; a rename since then gave it a registered name, and a
    // rename starts no version, so only this reconciliation's registration carries the hint.
    queue.enqueue(registration(1, { textCandidate: false }))
    const summary = await queue.reconcile([registration(1, { textCandidate: false, format: "docx" })],
      new AbortController().signal)
    expect(summary).toMatchObject({ versions: 1, observed: 1, submitted: 0 })
    expect(blocks("LINK_DEFERRED")[0]).toMatchObject({ digest: hex(1), hint: "docx" })
    await time.advance(1_000)
    expect(fake.submits.map((entry) => entry.format)).toEqual([undefined, "docx"])
    expect(blocks("HANDOFF_ENQUEUED").map((record) => record.origin)).toEqual(["handoff", "deferred"])
  })

  it("reports a deferred upload as waiting while the original file's result is observed", async () => {
    const time = new Time()
    let finish!: (result: ClientResult) => void
    const original = new Promise<ClientResult>((resolve) => { finish = resolve })
    const fake = fakeClient(time, { observation: () => original })
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1, { textCandidate: false }))
    await time.advance(20)
    queue.enqueue(registration(1, { fileId: "upload" }), "upload")
    expect(queue.held(hex(1), "file-1")).toEqual({ where: "given" })
    expect(queue.held(hex(1), "upload")).toEqual({ where: "intake" })
    finish({ ok: false, digest: hex(1), reason: "unsupported_source" })
    await time.settle()
    expect(queue.held(hex(1), "upload")).toEqual({ where: "submitting" })
    expect(fake.submits.map((entry) => entry.text)).toEqual([false, true])
  })

  it("defers a renamed DOCX behind an explicit reprocess of the old item", async () => {
    const time = new Time()
    let finish!: (result: ClientResult) => void
    const original = new Promise<ClientResult>((resolve) => { finish = resolve })
    const fake = fakeClient(time, {})
    fake.client.again = async () => () => original
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const reprocess = queue.again(contentOf(1))
    await time.settle()
    const summary = await queue.reconcile([registration(1, { textCandidate: false, format: "docx" })],
      new AbortController().signal)
    expect(summary).toMatchObject({ versions: 1, observed: 1 })
    expect(queue.held(hex(1), "file-1")).toEqual({ where: "intake" })
    expect(blocks("LINK_DEFERRED")[0]).toMatchObject({ digest: hex(1), hint: "docx", origin: "reconcile" })
    finish({ ok: false, digest: hex(1), reason: "unsupported_source" })
    await reprocess
    await time.advance(1_000)
    expect(fake.submits.map((entry) => entry.format)).toEqual(["docx"])
  })

  it("keeps the deferred upload in intake when the worker exits before the original observation ends", async () => {
    const time = new Time()
    const fake = fakeClient(time, { observation: () => new Promise<never>(() => {}) })
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1, { textCandidate: false }))
    await time.advance(20)
    queue.enqueue(registration(1, { fileId: "upload" }), "upload")
    queue.exited("child_exited")
    expect(queue.held(hex(1), "upload")).toEqual({ where: "intake" })
    expect(fake.submits.map((entry) => entry.text)).toEqual([false])
    queue.ready(connect)
    await time.advance(20)
    expect(fake.submits.map((entry) => entry.text)).toEqual([false, true])
    queue.close("host_shutdown")
  })

  it("retries a lookup that fails while the worker is ready", async () => {
    const time = new Time()
    let calls = 0
    const fake = fakeClient(time, {})
    fake.client.lookup = async () => {
      calls += 1
      if (calls < 3) throw new Error("down")
      return snapshot({})
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const done = queue.reconcile([registration(1)], new AbortController().signal)
    await time.advance(10_000)
    expect(await done).toMatchObject({ versions: 1, final: 1, lookup_failed: 0 })
    expect(calls).toBe(3)
    expect(blocks("LOOKUP_RETRY_SCHEDULED").map((record) => record.delay_ms)).toEqual([1_000, 2_000])
  })

  it("counts the lookups it could not finish when the worker goes away", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    fake.client.lookup = async () => { throw new Error("down") }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const done = queue.reconcile([registration(1), registration(2)], new AbortController().signal)
    await time.advance(500)
    queue.exited("child_exited")
    await time.advance(1)
    expect(await done).toMatchObject({ versions: 2, final: 0, observed: 0, submitted: 0, lookup_failed: 2 })
  })

  it("does not look up a version the host is already handling", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let looked = 0
    fake.client.lookup = async () => { looked += 1; return undefined }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.enqueue(registration(1))
    queue.ready(connect)
    const summary = await queue.reconcile([registration(1)], new AbortController().signal)
    expect(looked).toBe(0)
    expect(summary).toMatchObject({ versions: 1, observed: 1 })
  })
  it("gives a lookup that fails for another reason than transport three tries, then counts it as failed and goes on", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let tries = 0
    fake.client.lookup = async (ctx) => {
      if (ctx.digest === hex(1)) {
        tries += 1
        throw Object.assign(new Error("undecodable"), { reason: "invalid_response" })
      }
      return snapshot({})
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const done = queue.reconcile([registration(1), registration(2)], new AbortController().signal)
    await time.advance(10_000)
    expect(await done).toMatchObject({ versions: 2, final: 1, lookup_failed: 1 })
    expect(tries).toBe(3)
    expect(blocks("RECONCILED")).toHaveLength(1)
  })

  it("retries a lookup that fails by transport for as long as the worker is ready", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let tries = 0
    fake.client.lookup = async () => {
      tries += 1
      if (tries < 6) throw Object.assign(new Error("down"), { reason: "transport_failed" })
      return snapshot({})
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const done = queue.reconcile([registration(1)], new AbortController().signal)
    await time.advance(120_000)
    expect(await done).toMatchObject({ final: 1, lookup_failed: 0 })
    expect(tries).toBe(6)
  })

  it("reports a version again when it became final after its observation ended by a transport failure", async () => {
    const time = new Time()
    const fake = fakeClient(time, { observation: async (ctx) => ({ ok: false, digest: ctx.digest, reason: "transport_failed", retryable: true }) })
    fake.client.lookup = async () => snapshot({})
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(1))
    await time.advance(2_000)
    expect(blocks("OUTCOME").map((record) => record.ok)).toEqual([false])
    fake.client.observeFrom = async (ctx) => Object.assign(() => Promise.resolve(ok(ctx.digest)), {})
    await queue.reconcile([registration(1)], new AbortController().signal)
    await time.advance(1_000)
    expect(blocks("OUTCOME").map((record) => record.ok)).toEqual([false, true])
    await queue.reconcile([registration(1)], new AbortController().signal)
    await time.advance(1_000)
    expect(blocks("OUTCOME")).toHaveLength(2)
  })

  it("gives a version taken by the hand-off while its lookup was out no second outcome", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let release!: () => void
    const held = new Promise<void>((resolve) => { release = resolve })
    fake.client.lookup = async () => { await held; return undefined }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const done = queue.reconcile([registration(1)], new AbortController().signal)
    await time.advance(10)
    queue.enqueue(registration(1))
    release()
    await time.advance(1_000)
    expect(await done).toMatchObject({ versions: 1, observed: 1, submitted: 0 })
    expect(blocks("OUTCOME")).toHaveLength(1)
    expect(blocks("LINKED")).toHaveLength(0)
    expect(fake.submits).toHaveLength(1)
  })

  it("does not observe a stale snapshot of an epoch the hand-off has already reported", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let release!: () => void
    const held = new Promise<void>((resolve) => { release = resolve })
    fake.client.lookup = async () => { await held; return snapshot({ final: false }) }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const done = queue.reconcile([registration(1)], new AbortController().signal)
    await time.advance(10)
    // The hand-off takes the digest and reports it while the lookup is out.
    queue.enqueue(registration(1))
    await time.advance(1_000)
    expect(blocks("OUTCOME")).toHaveLength(1)
    release()
    await time.advance(1_000)
    expect(await done).toMatchObject({ versions: 1 })
    expect(blocks("OUTCOME")).toHaveLength(1)
    expect(blocks("OBSERVATION_STARTED").map((record) => record.via)).toEqual(["submit"])
  })

  it("logs a lookup cancelled by the worker's exit as a cancellation, not as giving up", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let tries = 0
    fake.client.lookup = async () => {
      tries += 1
      if (tries === 3) queue.exited("child_exited")
      throw Object.assign(new Error("undecodable"), { reason: "invalid_response" })
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const done = queue.reconcile([registration(1)], new AbortController().signal)
    await time.advance(10_000)
    expect(await done).toMatchObject({ versions: 1, lookup_failed: 1 })
    expect(blocks("LOOKUP_GAVE_UP")).toHaveLength(0)
    expect(blocks("LOOKUP_CANCELLED")).toHaveLength(1)
  })

  it("lets a settled version's report go ahead of observations that wait for the service", async () => {
    const time = new Time()
    const finish: Array<() => void> = []
    const fake = fakeClient(time, {
      observation: (ctx) => new Promise<ClientResult>((resolve) => { finish.push(() => resolve(ok(ctx.digest))) })
    })
    const waiting = snapshot({ final: false })
    const settledLate = snapshot({
      stages: { convert: { state: "done", at: "2026-11-24T10:00:20.000000+00:00" }, describe: { state: "skipped", at: "2026-11-24T10:00:20.000000+00:00" } }
    } as unknown as Partial<Snapshot>)
    fake.client.lookup = async (ctx) => (ctx.digest === hex(10) ? waiting : ctx.digest === hex(11) ? settledLate : undefined)
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready({ ...connect, startedAt: "2026-11-24T10:00:10.000000+00:00" })
    for (let n = 1; n <= 4; n++) queue.enqueue(registration(n))
    await time.advance(1_000)
    expect(blocks("OBSERVATION_STARTED")).toHaveLength(4)
    await queue.reconcile([registration(10), registration(11)], new AbortController().signal)
    await time.advance(1_000)
    expect(blocks("OBSERVATION_STARTED")).toHaveLength(4)
    finish[0]!()
    await time.advance(1_000)
    // One slot freed: the settled version's report takes it, though its lookup came second.
    expect(blocks("OBSERVATION_STARTED").at(-1)).toMatchObject({ digest: hex(11), via: "reconcile" })
  })

  describe("the report a final version is owed", () => {
    const settled = (end: string): Snapshot => snapshot({
      stages: { convert: { state: "done", at: end }, describe: { state: "skipped", reason: "model_not_configured", at: end } }
    } as unknown as Partial<Snapshot>)
    const started = "2026-11-24T10:00:10.000000+00:00"
    const after = "2026-11-24T10:00:20.000000+00:00"
    const before = "2026-11-24T10:00:05.000000+00:00"

    const setup = (states: Record<string, Snapshot | undefined>) => {
      const time = new Time()
      const fake = fakeClient(time, {})
      fake.client.lookup = async (ctx) => states[ctx.digest]
      const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
      queue.ready({ ...connect, startedAt: started })
      return { time, fake, queue }
    }
    const reportsOf = (digest: string) => blocks("OUTCOME").filter((record) => record.digest === digest)

    it("writes one OUTCOME for a version that became final after the worker started, and says how it found it", async () => {
      const { time, fake, queue } = setup({ [hex(1)]: settled(after) })
      const summary = await queue.reconcile([registration(1)], new AbortController().signal)
      await time.advance(1_000)
      expect(summary).toMatchObject({ versions: 1, final: 1, reported: 1, submitted: 0, observed: 0 })
      expect(reportsOf(hex(1))).toHaveLength(1)
      expect(blocks("RECONCILE_FOUND")[0]).toMatchObject({ digest: hex(1), epoch: 0, final: true, owed: true })
      expect(blocks("OBSERVATION_STARTED")[0]).toMatchObject({ via: "reconcile" })
      expect(blocks("SUBMITTED")).toHaveLength(0)
      expect(fake.submits).toHaveLength(0)
      expect(blocks("RECONCILED")[0]).toMatchObject({ reported: 1 })
    })

    it("writes none for a version that was final before the worker started and that this process never handled", async () => {
      const { time, queue } = setup({ [hex(2)]: settled(before) })
      const summary = await queue.reconcile([registration(2)], new AbortController().signal)
      await time.advance(1_000)
      expect(summary).toMatchObject({ final: 1, reported: 0 })
      expect(reportsOf(hex(2))).toHaveLength(0)
      expect(blocks("RECONCILE_FOUND")[0]).toMatchObject({ final: true, owed: false })
      expect(blocks("OBSERVATION_STARTED")).toHaveLength(0)
    })

    it("writes one for a version this process handled and has not reported, even if it was final before the start", async () => {
      const { time, fake, queue } = setup({ [hex(3)]: settled(before) })
      // The observation of the first run never ends by itself: the worker goes away under it.
      const original = fake.client.submit
      fake.client.submit = async (path, ctx, text, media) => {
        await original(path, ctx, text, media)
        return Object.assign(() => new Promise<ClientResult>((_, reject) => ctx.signal.addEventListener("abort", () => reject(new Error("aborted")))), {})
      }
      queue.enqueue(registration(3))
      await time.advance(100)
      queue.exited("child_exited")
      queue.ready({ ...connect, startedAt: started })
      // The first observation was suspended without an OUTCOME; the service has settled the version meanwhile.
      expect(reportsOf(hex(3))).toHaveLength(0)
      await queue.reconcile([registration(3)], new AbortController().signal)
      await time.advance(1_000)
      expect(blocks("RECONCILE_FOUND").at(-1)).toMatchObject({ digest: hex(3), owed: true })
      expect(reportsOf(hex(3))).toHaveLength(1)
    })

    it("writes no second OUTCOME for the same digest and epoch when it reconciles again", async () => {
      const { time, queue } = setup({ [hex(1)]: settled(after) })
      await queue.reconcile([registration(1)], new AbortController().signal)
      await time.advance(1_000)
      await queue.reconcile([registration(1)], new AbortController().signal)
      await time.advance(1_000)
      expect(reportsOf(hex(1))).toHaveLength(1)
      expect(blocks("RECONCILE_FOUND").map((record) => record.owed)).toEqual([true, false])
    })

    const later = snapshot({
      epoch: 1,
      stages: { convert: { state: "done", at: after }, describe: { state: "done", at: after } }
    } as unknown as Partial<Snapshot>)
    const refusal = (digest: string, reason: string, retryable: boolean) => {
      const refused = { ok: false as const, digest, reason, retryable }
      return Object.assign(async () => refused, { refused }) as never
    }

    it("reports a later epoch of a content whose earlier request was refused for good", async () => {
      const { time, fake, queue } = setup({ [hex(5)]: later })
      let asks = 0
      fake.client.again = async (ctx) => {
        asks += 1
        // The first repeat is refused for good; the second is taken, and its watch ends at the limit.
        if (asks === 1) return refusal(ctx.digest, "base_unavailable", false)
        ctx.acknowledged?.({ baseline: 0, epoch: 1 })
        return Object.assign(async () => ({ ok: false as const, digest: ctx.digest, reason: "deadline", retryable: true }), {}) as never
      }
      await queue.reprocess(contentOf(5), "describe")
      await time.settle()
      void queue.reprocess(contentOf(5), "describe")
      await time.advance(1_000)
      expect(reportsOf(hex(5)).map((record) => record.reason)).toEqual(["base_unavailable", "deadline"])
      // The service has finished the second repeat's epoch since: the host owes its report.
      await queue.reconcile([registration(5)], new AbortController().signal)
      await time.advance(1_000)
      expect(blocks("RECONCILE_FOUND").at(-1)).toMatchObject({ digest: hex(5), epoch: 1, final: true, owed: true })
      expect(reportsOf(hex(5)).map((record) => record.ok)).toEqual([false, false, true])
    })

    it("reports an epoch a repeat opened when a second repeat, sent after its watch ended, was refused for good", async () => {
      const { time, fake, queue } = setup({ [hex(7)]: later })
      let asks = 0
      fake.client.again = async (ctx) => {
        asks += 1
        // The first repeat opens epoch 1 and its watch ends at the limit; the second is refused while epoch 1 runs.
        if (asks === 2) return refusal(ctx.digest, "epoch_not_final", false)
        ctx.acknowledged?.({ baseline: 0, epoch: 1 })
        return Object.assign(async () => ({ ok: false as const, digest: ctx.digest, reason: "deadline", retryable: true }), {}) as never
      }
      await queue.reprocess(contentOf(7), "describe")
      await time.settle()
      await queue.reprocess(contentOf(7), "describe")
      await time.settle()
      expect(reportsOf(hex(7)).map((record) => record.reason)).toEqual(["deadline", "epoch_not_final"])
      await queue.reconcile([registration(7)], new AbortController().signal)
      await time.advance(1_000)
      expect(blocks("RECONCILE_FOUND").at(-1)).toMatchObject({ digest: hex(7), epoch: 1, final: true, owed: true })
      expect(reportsOf(hex(7)).map((record) => record.ok)).toEqual([false, false, true])
    })

    it("does not report again an epoch whose conversion failed when a later request is refused as busy", async () => {
      const { time, fake, queue } = setup({ [hex(6)]: settled(after) })
      fake.client.submit = async (_path, ctx) =>
        Object.assign(async () => ({ ok: false as const, digest: ctx.digest, reason: "malformed_pdf", epoch: 0 }), {})
      fake.client.again = async (ctx) => refusal(ctx.digest, "door_busy", true)
      queue.enqueue(registration(6))
      await time.advance(1_000)
      expect(blocks("OUTCOME")).toMatchObject([{ digest: hex(6), ok: false, reason: "malformed_pdf", epoch: 0 }])
      await queue.reprocess(contentOf(6), "describe")
      await time.settle()
      await queue.reconcile([registration(6)], new AbortController().signal)
      await time.advance(1_000)
      expect(blocks("RECONCILE_FOUND").at(-1)).toMatchObject({ digest: hex(6), epoch: 0, final: true, owed: false })
      expect(reportsOf(hex(6)).map((record) => record.reason)).toEqual(["malformed_pdf", "door_busy"])
    })

    it("owes the report of an epoch a repeat may have opened when the reply to the repeat was lost", async () => {
      // The item was final before the worker started; the service queued the restart whose reply timed out, and opened and finished the next epoch.
      const { time, fake, queue } = setup({ [hex(8)]: settled(before) })
      fake.client.again = async (ctx) => refusal(ctx.digest, "request_timeout", true)
      void queue.reprocess(contentOf(8), "describe")
      await time.advance(1_000)
      expect(reportsOf(hex(8)).map((record) => record.reason)).toEqual(["request_timeout"])
      await queue.reconcile([registration(8)], new AbortController().signal)
      await time.advance(1_000)
      expect(blocks("RECONCILE_FOUND").at(-1)).toMatchObject({ digest: hex(8), final: true, owed: true })
      expect(reportsOf(hex(8)).map((record) => record.ok)).toEqual([false, true])
    })

    it("owes the report of an epoch an accepted repeat opened, whose watch ended at the limit, though it ended before the worker started", async () => {
      const { time, fake, queue } = setup({ [hex(9)]: settled(before) })
      fake.client.again = async (ctx) => {
        ctx.acknowledged?.({ baseline: 0, epoch: 1 })
        return Object.assign(async () => ({ ok: false as const, digest: ctx.digest, reason: "deadline", retryable: true }), {}) as never
      }
      void queue.reprocess(contentOf(9), "describe")
      await time.advance(1_000)
      await queue.reconcile([registration(9)], new AbortController().signal)
      await time.advance(1_000)
      expect(blocks("RECONCILE_FOUND").at(-1)).toMatchObject({ digest: hex(9), final: true, owed: true })
      expect(reportsOf(hex(9)).map((record) => record.ok)).toEqual([false, true])
    })

    it("owes the report of the baseline epoch whose watch ended retryably when a repeat from it is dropped by the service", async () => {
      const { time, fake, queue } = setup({ [hex(10)]: settled(after) })
      // The hand-off's watch of epoch 0 ends at the limit, so epoch 0 is handled and not reported.
      fake.client.submit = async (_path, ctx) =>
        Object.assign(async () => ({ ok: false as const, digest: ctx.digest, reason: "deadline", retryable: true }), {})
      // The repeat from baseline 0 is dropped (`base_unavailable`): the failure judges no epoch.
      fake.client.again = async (ctx) => {
        ctx.acknowledged?.({ baseline: 0, epoch: undefined })
        return Object.assign(async () => ({ ok: false as const, digest: ctx.digest, reason: "base_unavailable", baseline: 0 }), {}) as never
      }
      queue.enqueue(registration(10))
      await time.advance(1_000)
      void queue.reprocess(contentOf(10), "describe")
      await time.advance(1_000)
      expect(reportsOf(hex(10)).map((record) => record.reason)).toEqual(["deadline", "base_unavailable"])
      await queue.reconcile([registration(10)], new AbortController().signal)
      await time.advance(1_000)
      expect(blocks("RECONCILE_FOUND").at(-1)).toMatchObject({ digest: hex(10), epoch: 0, final: true, owed: true })
      expect(reportsOf(hex(10)).map((record) => record.ok)).toEqual([false, false, true])
    })

    it("compares the later of the two stages' times", async () => {
      const mixed = snapshot({
        stages: { convert: { state: "done", at: before }, describe: { state: "done", at: after } }
      } as unknown as Partial<Snapshot>)
      const { time, queue } = setup({ [hex(4)]: mixed })
      await queue.reconcile([registration(4)], new AbortController().signal)
      await time.advance(1_000)
      expect(reportsOf(hex(4))).toHaveLength(1)
    })
  })
})

describe("reprocess is bounded in time", () => {
  it("answers a retryable refusal when the service has not acknowledged in time, and the acknowledgement still wins when it comes", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let answer: (() => void) | undefined
    fake.client.again = async (ctx) => {
      await new Promise<void>((resolve) => { answer = resolve })
      ctx.acknowledged?.({ baseline: 3, epoch: undefined })
      return Object.assign(async () => ok(ctx.digest), {}) as never
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const late = queue.reprocess(contentOf(1), "full")
    await time.advance(REPROCESS_ACK_MS - 1)
    let settled = false
    void late.then(() => { settled = true })
    await time.settle()
    expect(settled).toBe(false)
    await time.advance(2)
    expect(await late).toEqual({ ok: false, reason: "not_acknowledged", retryable: true })
    answer?.()
    // Quick: the acknowledgement comes at once and is the answer, without waiting for the deadline.
    const quick = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => ({
      ...fake.client, again: async (ctx) => { ctx.acknowledged?.({ baseline: 4, epoch: 1 }); return Object.assign(async () => ok(ctx.digest), {}) as never } }) })
    quick.ready(connect)
    expect(await quick.reprocess(contentOf(2), "full")).toEqual({ ok: true, baseline: 4, epoch: 1 })
  })

  it("tells the client which restart belongs to a renewal", async () => {
    const time = new Time()
    const asked: Array<unknown> = []
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => ({
      ...fakeClient(time, {}).client, again: async (ctx, step) => {
        asked.push([step, ctx.renewal])
        ctx.acknowledged?.({ baseline: 4, epoch: 1 })
        return Object.assign(async () => ok(ctx.digest), {}) as never
      } }) })
    queue.ready(connect)
    await queue.reprocess(contentOf(1), "full")
    await queue.reprocess(contentOf(2), "full", true)
    await queue.reprocess(contentOf(3), "describe", true)
    expect(asked).toEqual([["full", undefined], ["full", true], ["describe", true]])
  })

  it("remembers a describe-only ask until the service acknowledges it, and not for a full restart or a refusal (SPEC-114)", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let answer: (() => void) | undefined
    fake.client.again = async (ctx, step) => {
      if (ctx.digest === hex(3)) {
        return Object.assign(async () => { throw new Error("unused") }, { refused: { ok: false as const, digest: ctx.digest, reason: "step_not_supported" } }) as never
      }
      await new Promise<void>((resolve) => { answer = resolve })
      ctx.acknowledged?.({ baseline: 3, epoch: step === "describe" ? 7 : undefined })
      return Object.assign(async () => ok(ctx.digest), {}) as never
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    expect(queue.askedAgain(hex(1))).toBe(false)
    const asked = queue.reprocess(contentOf(1), "describe")
    await time.settle()
    expect(queue.askedAgain(hex(1))).toBe(true)
    // Not acknowledged in time: the request stays admitted, and so does the ask.
    await time.advance(REPROCESS_ACK_MS + 1)
    expect(await asked).toEqual({ ok: false, reason: "not_acknowledged", retryable: true })
    expect(queue.askedAgain(hex(1))).toBe(true)
    // The service takes it and opens the epoch: the ask is over.
    answer?.()
    await time.settle()
    expect(queue.askedAgain(hex(1))).toBe(false)
    // A full restart is not an ask for a description; a refused request ends at once.
    void queue.reprocess(contentOf(2), "full")
    await time.settle()
    expect(queue.askedAgain(hex(2))).toBe(false)
    await queue.reprocess(contentOf(3), "describe")
    await time.settle()
    expect(queue.askedAgain(hex(3))).toBe(false)
  })

  it("keeps a describe-only ask the service acknowledged without an epoch, until the request ends (SPEC-114)", async () => {
    const time = new Time()
    const fake = fakeClient(time, {})
    let finish: (() => void) | undefined
    fake.client.again = async (ctx) => {
      // The service queued the request behind other work: acknowledged, no epoch yet.
      ctx.acknowledged?.({ baseline: 3, epoch: undefined })
      return Object.assign(async () => { await new Promise<void>((resolve) => { finish = resolve }); return ok(ctx.digest) }, {}) as never
    }
    const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
    queue.ready(connect)
    const asked = queue.reprocess(contentOf(1), "describe")
    await time.settle()
    expect((await asked).ok).toBe(true)
    expect(queue.askedAgain(hex(1))).toBe(true)
    finish?.()
    await time.settle()
    expect(queue.askedAgain(hex(1))).toBe(false)
  })

  describe("the ask is kept by the service's facts (SPEC-114)", () => {
    // A queue whose service takes the describe-only request without an epoch (baseline 4), and whose watch then ends as the test says.
    const asking = (ending: () => Promise<unknown>, acknowledge: (ctx: { acknowledged?: (info: { baseline: number; epoch: number | undefined }) => void }) => void =
      (ctx) => ctx.acknowledged?.({ baseline: 4, epoch: undefined })) => {
      const time = new Time()
      const fake = fakeClient(time, {})
      fake.client.again = async (ctx) => {
        acknowledge(ctx)
        return Object.assign(ending, {}) as never
      }
      const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
      queue.ready(connect)
      return { time, queue, fake }
    }
    const seen = (epoch: number, over: Partial<{ final: boolean; running: boolean; started: number }> = {}) => ({ epoch, final: false, running: false, ...over })
    const deadline = async () => ({ ok: false, digest: hex(1), reason: "deadline", retryable: true })

    it("keeps the ask when the watch ends at a passed limit while the service still holds the request", async () => {
      const { time, queue } = asking(deadline)
      await queue.reprocess(contentOf(1), "describe")
      await time.settle()
      expect(queue.askedAgain(hex(1), seen(4))).toBe(true)
    })

    it("ends the ask on a refusal that is final, and on a result", async () => {
      const { time, queue } = asking(async () => ({ ok: false, digest: hex(1), reason: "step_not_supported", retryable: false }))
      await queue.reprocess(contentOf(1), "describe")
      await time.settle()
      expect(queue.askedAgain(hex(1))).toBe(false)
    })

    it("ends the ask when the row's epoch passes the one asked about, and while something runs it is not waiting", async () => {
      const { time, queue } = asking(() => new Promise(() => {}))
      await queue.reprocess(contentOf(1), "describe")
      await time.settle()
      expect(queue.askedAgain(hex(1), seen(4))).toBe(true)
      expect(queue.askedAgain(hex(1), seen(4, { running: true }))).toBe(false)
      expect(queue.askedAgain(hex(1), seen(4))).toBe(true)
      expect(queue.askedAgain(hex(1), seen(5))).toBe(false)
      expect(queue.askedAgain(hex(1), seen(4))).toBe(false)
    })

    it("ends the ask when the service dropped the request it acknowledged: the row is final at the same epoch", async () => {
      const { time, queue } = asking(() => new Promise(() => {}))
      await queue.reprocess(contentOf(1), "describe")
      await time.settle()
      expect(queue.askedAgain(hex(1), seen(4))).toBe(true)
      expect(queue.askedAgain(hex(1), seen(4, { final: true }))).toBe(false)
      expect(queue.askedAgain(hex(1))).toBe(false)
    })

    it("N1: a refusal in the acknowledgement ends the ask even when retryable, and a final row ends a watch that ended retryably", async () => {
      // The service refused with queue_full: the request is not held.
      const time = new Time()
      const fake = fakeClient(time, {})
      fake.client.again = async (ctx) => Object.assign(async () => ok(ctx.digest), {
        refused: { ok: false as const, digest: ctx.digest, reason: "queue_full", retryable: true }
      }) as never
      const refusing = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
      refusing.ready(connect)
      expect(await refusing.reprocess(contentOf(1), "describe")).toMatchObject({ ok: false, reason: "queue_full" })
      await time.settle()
      expect(refusing.askedAgain(hex(1))).toBe(false)
      // A watch that ended at its limit, never acknowledged: a read that sees the row final ends the ask.
      const { time: time2, queue } = asking(deadline, () => {})
      void queue.reprocess(contentOf(1), "describe")
      await time2.settle()
      expect(queue.askedAgain(hex(1), seen(4))).toBe(true)
      expect(queue.askedAgain(hex(1), seen(4, { final: true }))).toBe(false)
      // And it does not come back as a false wait when a later row at the same epoch is not final.
      expect(queue.askedAgain(hex(1), seen(4))).toBe(false)
    })

    it("N2: a request still held by the host survives a child exit and its re-sending, and once ended a child change clears the ask", async () => {
      const time = new Time()
      const fake = fakeClient(time, {})
      let sent = 0
      // The submission never gets its reply: the job is held in `submitting` across the child's exit.
      fake.client.again = () => { sent += 1; return new Promise<never>(() => {}) }
      const held = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
      held.ready(connect)
      void held.reprocess(contentOf(1), "describe")
      await time.settle()
      expect(sent).toBe(1)
      held.exited("fictional")
      held.ready(connect)
      await time.settle()
      expect(held.askedAgain(hex(1), seen(4))).toBe(true)
      // The watch ended at its limit and the job is over: the child it last went to is gone, so the ask is too.
      const ended = asking(deadline)
      await ended.queue.reprocess(contentOf(1), "describe")
      await ended.time.settle()
      expect(ended.queue.askedAgain(hex(1), seen(4))).toBe(true)
      ended.queue.exited("fictional")
      ended.queue.ready(connect)
      expect(ended.queue.askedAgain(hex(1), seen(4))).toBe(false)
    })

    it("N3: the epoch asked about is the acknowledgement's baseline, so a first read after the epoch opened does not wait", async () => {
      const { time, queue } = asking(() => new Promise(() => {}))
      await queue.reprocess(contentOf(1), "describe")
      await time.settle()
      // The first read the view makes already sees epoch 5, past the baseline 4.
      expect(queue.askedAgain(hex(1), seen(5))).toBe(false)
    })

    it("N3: a read that started before the answer cannot end the ask by seeing the old row final", async () => {
      const { time, queue } = asking(() => new Promise(() => {}))
      const before = queue.answers()
      await queue.reprocess(contentOf(1), "describe")
      await time.settle()
      expect(queue.answers()).toBeGreaterThan(before)
      expect(queue.askedAgain(hex(1), seen(4, { final: true, started: before }))).toBe(true)
      expect(queue.askedAgain(hex(1), seen(4, { final: true, started: queue.answers() }))).toBe(false)
    })

    it("is not overwritten or ended by a second describe-only request the queue refuses as busy", async () => {
      const { time, queue } = asking(() => new Promise(() => {}))
      await queue.reprocess(contentOf(1), "describe")
      await time.settle()
      const second = await queue.reprocess(contentOf(1), "describe")
      await time.settle()
      expect(second).toMatchObject({ ok: false, reason: "digest_busy" })
      expect(queue.askedAgain(hex(1), seen(4))).toBe(true)
    })
  })
})

describe("delivery of describe-only requests", () => {
  for (const reason of ["request_timeout", "transport_failed", "invalid_response", "child_exited"]) {
    it(`keeps a lost acknowledgement uncertain without a second dispatch (${reason})`, async () => {
      const time = new Time()
      const fake = fakeClient(time, {})
      let sent = 0
      let release!: () => void
      const reply = new Promise<void>((resolve) => { release = resolve })
      fake.client.again = async (ctx) => {
        ctx.markBaseline(0)
        sent++
        await reply
        const refused = { ok: false as const, digest: ctx.digest, reason, retryable: true, baseline: 0 }
        return Object.assign(async () => refused, { refused })
      }
      const queue = makePipelineQueue(() => "/fictional/blob", false, { clock: time.clock, timer: time.timer, makeClient: () => fake.client })
      queue.ready(connect)
      const result = queue.reprocess(contentOf(1), "describe")
      await time.settle()
      expect(await queue.reprocess(contentOf(1), "describe")).toMatchObject({ ok: false, reason: "digest_busy" })
      if (reason === "child_exited") {
        queue.exited("fictional")
        queue.ready(connect)
      }
      release()
      await time.settle()
      expect(sent).toBe(1)
      expect(await result).toEqual({ ok: false, reason: "not_acknowledged", retryable: true })
    })
  }
})
