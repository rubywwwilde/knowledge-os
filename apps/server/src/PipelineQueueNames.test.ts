// The queue gives each dispatch the names of its content (SPEC-113, part 1): `ctx.names()` computes them at the call, from the
// content's own ID, and the queue sends none when it was given no `namesOf`.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ClientResult, PipelineClientContext } from "./PipelineClient.ts"
import { makePipelineQueue, noStatusReads, type PipelineClientLike, type Registration } from "./PipelineQueue.ts"

const hex = (n: number) => n.toString(16).padStart(64, "0")
const contentOf = (n: number) => `sha256:${hex(n)}`
const registration = (n: number): Registration => ({ fileId: `file-${n}`, run: "run", contentId: contentOf(n), textCandidate: true })
const done = (digest: string) => ({
  ok: true, digest, itemId: "item", epoch: 0, unit: "unit", markdownSha256: "m", bodySha256: "b",
  describe: { state: "skipped", reason: "model_not_configured" }, convert: { state: "done" }, markdown: "x"
} as unknown as ClientResult)

let spy: ReturnType<typeof vi.spyOn>
beforeEach(() => { spy = vi.spyOn(process.stderr, "write").mockImplementation(() => true) })
afterEach(() => spy.mockRestore())

const fakeClient = () => {
  const seen: Array<{ route: "submit" | "again"; names: ReturnType<NonNullable<PipelineClientContext["names"]>> | undefined }> = []
  const client: { -readonly [K in keyof PipelineClientLike]: PipelineClientLike[K] } = {
    submit: async (_path, ctx) => {
      seen.push({ route: "submit", names: ctx.names?.() })
      return Object.assign(async () => done(ctx.digest), {})
    },
    again: async (ctx) => {
      seen.push({ route: "again", names: ctx.names?.() })
      return Object.assign(async () => done(ctx.digest), {})
    },
    recover: async () => { throw new Error("not used") },
    lookup: async () => undefined,
    observeFrom: async (ctx) => Object.assign(async () => done(ctx.digest), {}),
    ...noStatusReads
  }
  return { client, seen }
}

const connect = { origin: "http://127.0.0.1:1", token: "t" }

describe("PipelineQueue names, SPEC-113", () => {
  it("computes the names of the content at each submission and each restart", async () => {
    const fake = fakeClient()
    const asked: Array<string> = []
    const queue = makePipelineQueue(() => "/fictional/blob", false, {
      makeClient: () => fake.client,
      namesOf: (contentId) => { asked.push(contentId); return { names: [`${asked.length}/x.csv`], leftOut: asked.length } }
    })
    queue.ready(connect)
    queue.enqueue(registration(1))
    await vi.waitFor(() => expect(fake.seen).toHaveLength(1))
    expect(fake.seen[0]).toEqual({ route: "submit", names: { names: ["1/x.csv"], leftOut: 1 } })
    void queue.again(contentOf(2))
    await vi.waitFor(() => expect(fake.seen).toHaveLength(2))
    expect(fake.seen[1]).toEqual({ route: "again", names: { names: ["2/x.csv"], leftOut: 2 } })
    expect(asked).toEqual([contentOf(1), contentOf(2)])
    queue.close("test")
  })

  it("gives no names when it was given no namesOf", async () => {
    const fake = fakeClient()
    const queue = makePipelineQueue(() => "/fictional/blob", false, { makeClient: () => fake.client })
    queue.ready(connect)
    queue.enqueue(registration(3))
    await vi.waitFor(() => expect(fake.seen).toHaveLength(1))
    expect(fake.seen[0]).toEqual({ route: "submit", names: undefined })
    queue.close("test")
  })
})
