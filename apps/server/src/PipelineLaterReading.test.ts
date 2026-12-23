// SPEC-327 B2.3 (test 8): the pipeline reads a file's pictures later under a number that is older than events the host has already
// seen. The published reading reaches the feed as `started_again` with that number as its `epoch`. The host must take the new note,
// never go back to the earlier one, and answer the same after it reads the feed in parts or again from the beginning. The feed here has
// the shape the module's own test asserts (`test_a2_later_reading.py`, the feed's test). The files are invented.
import { createHash } from "node:crypto"
import { Schema } from "effect"
import { afterEach, describe, expect, it, vi } from "vitest"
import { makePipelineClient, type PipelineClientContext } from "./PipelineClient.ts"
import { Feed, ItemHistory, Snapshot } from "./PipelineResult.ts"

const sha256 = (value: string) => createHash("sha256").update(value).digest("hex")
const digest = sha256("fictional document")
const item = "00000000-0000-7000-8000-000000000001"
const operation = "00000000-0000-7000-8000-000000000005"
const unit = (n: number) => "00000000-0000-7000-8000-" + String(n).padStart(12, "0")
const noteOf = (words: string) => {
  const markdown = `---\nkind: 'pdf'\nsha256: "${digest}"\n---\n\n${words}\n`
  return { markdown, sha256: sha256(markdown) }
}
const without = noteOf("Picture 1 not read.")
const withPictures = noteOf("Picture 1: visible words.")
const skipped = "model_not_configured"

const conversion = (epoch: number, note: { sha256: string }, id: number) => [
  { change: "step_started", step: "convert", unit: unit(id), epoch }, { change: "converted", epoch },
  { change: "note_written", epoch, note_sha256: note.sha256 },
  { change: "step_finished", step: "convert", unit: unit(id), epoch, outcome: "done" }
]
const description = (epoch: number, id: number) => [
  { change: "step_started", step: "describe", unit: unit(id), epoch }, { change: "description_skipped", epoch, reason: skipped, step: "describe", unit: unit(id) },
  { change: "step_finished", step: "describe", unit: unit(id), epoch, outcome: "skipped", reason: skipped }
]
// The reading's hidden start had the number 9; the events of other files stand between it and its publication at 15.
const reading = 9
const events = (parts: ReadonlyArray<readonly [number, ReadonlyArray<Record<string, unknown>>]>) =>
  parts.flatMap(([from, entries]) => entries.map((entry, index) => ({ item_id: item, seq: from + index, ...entry })))
const before = events([[1, [{ change: "received" }, ...conversion(0, without, 10), ...description(0, 11)]]])
const published = [...before, ...events([[15, [{ change: "started_again", epoch: reading }, ...conversion(reading, withPictures, 12), ...description(reading, 13)]]])]
/** A person's start after the reading, at 40: the whole file, or its description alone. */
const personStart = (step?: "describe") => [...published, ...events([[40, [
  { change: "started_again", ...(step ? { step } : {}) }, ...conversion(40, withPictures, 14), ...description(40, 15)]]])]

const page = (items: ReadonlyArray<unknown>, next_event: number, more_items = false) => Schema.decodeUnknownSync(Feed)({ items, next_event, more_items })
const read = (feed: ReadonlyArray<{ seq: number }>, size: number, baseline?: number) => {
  const history = new ItemHistory(item, baseline)
  for (let at = 0; at < feed.length; at += size) {
    const part = feed.slice(at, at + size)
    history.append(page(part, part.at(-1)!.seq, at + size < feed.length))
  }
  return history
}
const snapshot = (epoch: number, note: { markdown: string; sha256: string }) => ({
  sha256: digest, item_id: item, kind: "pdf", epoch, final: true, state: "done", stage: "describe", reason: skipped,
  stages: { convert: { state: "done" }, describe: { state: "skipped", reason: skipped } }, note
})
const decoded = (epoch: number, note: { markdown: string; sha256: string }) => Schema.decodeUnknownSync(Snapshot)(snapshot(epoch, note))

describe("a published reading in the history of an item", () => {
  it.each([1, 3, 100])("opens the reading's own number and gives the same answer in pages of %d", (size) => {
    const history = read(published, size)
    expect(history.epoch).toBe(reading)
    expect(history.verify(decoded(reading, withPictures), reading)).toEqual({ unit: unit(12), describeUnit: unit(13) })
    // The earlier note is no longer the answer for either number.
    expect(() => history.verify(decoded(reading, without), reading)).toThrow(expect.objectContaining({ reason: "event_result_mismatch" }))
    expect(() => history.verify(decoded(0, without), 0)).toThrow(expect.objectContaining({ reason: "superseded" }))
  })

  it("continues from an old cursor: a host that had read the feed past the number takes the reading and cannot be led back", () => {
    const history = new ItemHistory(item)
    history.append(page(before, 14))               // it has seen event 14, which is newer than the number 9
    expect(history.epoch).toBe(0)
    history.append(page(published.slice(before.length), 23))
    expect(history.epoch).toBe(reading)
    expect(() => history.append(page(before, 23))).toThrow(expect.objectContaining({ reason: "invalid_feed" }))
    expect(history.epoch).toBe(reading)
  })

  it("is not a person's start, and the start a person makes after it is the first one", () => {
    for (const size of [1, 4, 100]) {
      expect(read(published, size, reading).firstRestart, String(size)).toBeUndefined()
      expect(read(personStart(), size, reading).firstRestart, String(size)).toBe(40)
      expect(read(personStart("describe"), size, reading).firstRestart, String(size)).toBe(40)
    }
  })

  it("refuses a number that is not older than its own event, not newer than the epoch, or that comes with a step", () => {
    for (const entry of [{ epoch: 15 }, { epoch: 16 }, { epoch: 0 }, { epoch: reading, step: "describe" }]) {
      const history = read(before, 100)
      expect(() => history.append(page(events([[15, [{ change: "started_again", ...entry }]]]), 15)), JSON.stringify(entry))
        .toThrow(expect.objectContaining({ reason: "invalid_feed" }))
    }
  })
})

describe("a published reading through the client", () => {
  afterEach(() => vi.unstubAllGlobals())
  const answer = (value: unknown) => new Response(JSON.stringify({ operation, ...Object(value) }), { status: 200, headers: { "X-Operation-Id": operation } })
  /** The service: `feed` in pages of `size`, and the item's answers in turn. */
  const setup = (feed: ReadonlyArray<{ seq: number }>, size: number, answers: ReadonlyArray<unknown>) => {
    const left = [...answers]
    const cursors: Array<number> = []
    vi.stubGlobal("fetch", vi.fn(async (url: string | URL | Request) => {
      const address = new URL(String(url))
      if (!address.pathname.endsWith("/changes")) return answer(left.length > 1 ? left.shift() : left[0])
      const after = Number(address.searchParams.get("after_event"))
      cursors.push(after)
      const rest = feed.filter((entry) => entry.seq > after)
      const part = rest.slice(0, size)
      return answer({ items: part, next_event: part.at(-1)?.seq ?? after, more_items: rest.length > size })
    }))
    const client = makePipelineClient({ origin: "http://127.0.0.1:12345", token: "a".repeat(32), trace: vi.fn() })
    const ctx: PipelineClientContext = { digest, operationId: operation, markBaseline: vi.fn(), deadline: Date.now() + 3_000, signal: new AbortController().signal }
    return { client, ctx, cursors }
  }

  it.each([1, 5, 100])("takes the new note when a new host reads the feed from the beginning in pages of %d", async (size) => {
    const { client, ctx, cursors } = setup(published, size, [snapshot(reading, withPictures)])
    const found = await (await client.recover("/fictional", ctx))()
    expect(found).toMatchObject({ ok: true, epoch: reading, unit: unit(12), markdown: withPictures.markdown })
    expect(cursors[0]).toBe(0)
  })

  it.each([
    ["Retry now", "full", 1], ["Retry now", "full", 100], ["Enrich again", "describe", 1], ["Enrich again", "describe", 100]
  ] as const)("matches a person's %s (%s) after it, in pages of %d", async (_name, step, size) => {
    const feed = personStart(step === "describe" ? "describe" : undefined)
    const known = snapshot(reading, withPictures)
    const { client, ctx } = setup(feed, size, [known, { ...known, final: false, again: { from: reading, outcome: "queued", ...(step === "describe" ? { step } : {}) } }, snapshot(40, withPictures)])
    const found = await (await client.again(ctx, step))()
    expect(found).toMatchObject({ ok: true, baseline: reading, epoch: 40, unit: unit(14), markdown: withPictures.markdown })
  })
})
