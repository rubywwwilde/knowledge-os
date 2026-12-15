import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { afterEach, describe, expect, it, vi } from "vitest"
import { makePipelineClient, type PipelineClientContext } from "./PipelineClient.ts"
import { Feed, ItemHistory, Snapshot, verifyNote } from "./PipelineResult.ts"
import { Schema } from "effect"

// A describe-only reprocess (SPEC-011): its epoch opens with `started_again` carrying `step: "describe"`, keeps the
// earlier note and runs the description alone. Notes are the saved invented notes and the golden version-2 notes.
const sha256 = (value: string) => createHash("sha256").update(value).digest("hex")
const saved = (name: string) => readFileSync(new URL("./fixtures/" + name, import.meta.url), "utf8")
const golden = (name: string) =>
  readFileSync(new URL("../../mdfy-pipeline/tests/fixtures/speech_v2/" + name + ".md", import.meta.url), "utf8")
const noteOf = (markdown: string) => ({markdown, sha256: sha256(markdown)})
const item = "00000000-0000-7000-8000-000000000001"
const operation = "00000000-0000-7000-8000-000000000005"
const token = "a".repeat(32)

type Case = {
  digest: string; kept: string; kind?: string; model?: string | undefined; next?: string
  outcome: "described" | "failed" | "skipped"; reason?: string
}

const stageOf = (value: Case) => ({
  state: value.outcome === "described" ? "done" : value.outcome,
  reason: value.outcome === "described" ? "described" : value.reason!,
  ...(value.model === undefined ? {} : {model: value.model})
})

const result = (value: Case, epoch: number, final: boolean, source?: string) => ({
  sha256: value.digest, item_id: item, kind: value.kind ?? "media", epoch, final,
  state: value.outcome === "failed" ? "failed" : "done", stage: "describe",
  reason: value.outcome === "described" ? "described" : value.reason!,
  stages: {convert: {state: "done"}, describe: stageOf(value)},
  note: noteOf(value.outcome === "described" ? value.next! : value.kept),
  ...(source ? {source} : {})
})

const unit = (n: number) => "00000000-0000-7000-8000-" + String(n).padStart(12, "0")

/** Events without sequence numbers: the first epoch, then a restart's events. */
const firstEpoch = (value: Case) => [
  {change: "received"},
  {change: "step_started", step: "convert", unit: unit(20), epoch: 0},
  {change: "converted", epoch: 0},
  {change: "note_written", epoch: 0, note_sha256: sha256(value.kept)},
  {change: "step_finished", step: "convert", unit: unit(20), epoch: 0, outcome: "done"}
]

/** One restart's events; `epoch` is the sequence number its `started_again` will have. */
const restartEpoch = (value: Case, epoch: number, marker: "describe" | undefined, base: number) => {
  const tail = value.outcome === "described" ? [
    {change: "described", step: "describe", unit: unit(base + 1), epoch, reason: "described"},
    {change: "note_written", step: "describe", unit: unit(base + 1), epoch, note_sha256: sha256(value.next!)},
    {change: "step_finished", step: "describe", unit: unit(base + 1), epoch, outcome: "done", reason: "described"}
  ] : [
    {change: value.outcome === "failed" ? "description_failed" : "description_skipped", step: "describe",
      unit: unit(base + 1), epoch, reason: value.reason},
    {change: "step_finished", step: "describe", unit: unit(base + 1), epoch, outcome: value.outcome, reason: value.reason}
  ]
  return [
    {change: "started_again", ...(marker ? {step: marker} : {})},
    {change: "step_started", step: "convert", unit: unit(base), epoch},
    {change: "converted", epoch},
    {change: "note_written", epoch, note_sha256: sha256(value.kept)},
    {change: "step_finished", step: "convert", unit: unit(base), epoch, outcome: "done", ...(marker ? {route: "reused"} : {})},
    {change: "step_started", step: "describe", unit: unit(base + 1), epoch},
    ...tail
  ]
}

const numbered = (events: ReadonlyArray<Record<string, unknown>>, from = 1) =>
  events.map((entry, index) => ({item_id: item, seq: from + index, ...entry}))
const feedOf = (value: Case, marker: "describe" | undefined) =>
  numbered([...firstEpoch(value), ...restartEpoch(value, 6, marker, 30)])

const response = (value: unknown) => new Response(JSON.stringify({operation, ...Object(value)}), {
  status: 200, headers: {"X-Operation-Id": operation}
})
const page = (items: readonly unknown[], next: number) => response({items, next_event: next, more_items: false})

const setup = (digest: string) => {
  const fetch = vi.fn<typeof globalThis.fetch>()
  vi.stubGlobal("fetch", fetch)
  const client = makePipelineClient({origin: "http://127.0.0.1:12345", token, trace: vi.fn()})
  const ctx: PipelineClientContext = {
    digest, operationId: operation, markBaseline: vi.fn(), deadline: Date.now() + 3_000,
    signal: new AbortController().signal
  }
  return {fetch, client, ctx}
}

const previous = (value: Case, epoch: number) =>
  result({...value, model: value.model ?? "fictional-text-model", outcome: "described", next: value.kept}, epoch, true)

/** An `again` from epoch `from` whose result is the epoch `target` of the given events. */
const run = async (value: Case, marker: "describe" | undefined) => {
  const {fetch, client, ctx} = setup(value.digest)
  const events = feedOf(value, marker)
  const final = result(value, 6, true)
  fetch.mockResolvedValueOnce(response(previous(value, 0)))
  fetch.mockResolvedValueOnce(response({
    ...previous(value, 0), final: false, again: {from: 0, outcome: "queued", ...(marker ? {step: marker} : {})}
  }))
  fetch.mockResolvedValueOnce(response(final))
  fetch.mockResolvedValueOnce(page(events, events.length))
  fetch.mockResolvedValueOnce(response(final))
  return client.again(ctx).then((observe) => observe())
}

afterEach(() => vi.unstubAllGlobals())

const keptV1 = saved("speech-meeting-v1.md")
const savedDigest = "ae349ed76c07b65385d3ae1336db7628ae4c1affacb650bacc71853762f053b5"
const kept: Case = {
  digest: savedDigest, kept: keptV1, model: "gpt-6.1-terra", outcome: "failed", reason: "model_unreachable"
}

describe("a describe-only reprocess through the client", () => {
  it("returns the earlier enriched note with the failure reason after a failed description", async () => {
    const out = await run(kept, "describe")
    expect(out).toMatchObject({
      ok: true, epoch: 6, markdown: keptV1, markdownSha256: sha256(keptV1), baseline: 0,
      describe: {state: "failed", reason: "model_unreachable", model: "gpt-6.1-terra"}
    })
  })

  it("returns the earlier enriched note with the skip reason after a skipped description", async () => {
    const out = await run({...kept, outcome: "skipped", reason: "model_not_configured"}, "describe")
    expect(out).toMatchObject({ok: true, markdown: keptV1, describe: {state: "skipped", reason: "model_not_configured"}})
  })

  it("returns the new version-2 note after a successful description", async () => {
    const next = golden("brief_typed")
    const out = await run({
      digest: "b".repeat(64), kept: golden("brief_untyped"), model: "speech-fixture", outcome: "described", next
    }, "describe")
    expect(out).toMatchObject({ok: true, epoch: 6, markdown: next, markdownSha256: sha256(next)})
  })

  it("still refuses an ordinary epoch that ends with an enriched note and a failed description", async () => {
    const ordinary = {...kept, model: undefined}
    expect(await run(ordinary, undefined)).toMatchObject({ok: false, reason: "invalid_note_header"})
    expect(await run({...ordinary, outcome: "skipped", reason: "model_not_configured"}, undefined))
      .toMatchObject({ok: false, reason: "invalid_note_header"})
  })

  it("refuses an ordinary epoch whose failed description names a model, as invalid_response", async () => {
    expect(await run(kept, undefined)).toMatchObject({ok: false, reason: "invalid_response"})
  })

  it("refuses a describe-only epoch whose failed description names a model other than the kept note's", async () => {
    expect(await run({...kept, model: "another-model"}, "describe")).toMatchObject({ok: false, reason: "invalid_note_header"})
  })

  it("returns the base note of an ordinary media epoch whose description failed model_answer_truncated", async () => {
    const base = saved("speech-meeting-base.md")
    const out = await run({digest: savedDigest, kept: base, outcome: "failed", reason: "model_answer_truncated"}, undefined)
    expect(out).toMatchObject({
      ok: true, markdown: base, describe: {state: "failed", reason: "model_answer_truncated"}
    })
  })

  it("keeps the ordinary epoch with a successful description as before", async () => {
    const next = golden("brief_typed")
    const out = await run({
      digest: "b".repeat(64), kept: golden("brief_untyped"), model: "speech-fixture", outcome: "described", next
    }, undefined)
    expect(out).toMatchObject({ok: true, markdown: next})
  })

  it("refuses an ordinary restart that follows a describe-only epoch and ends with an enriched note and a failed description", async () => {
    const ordinary = {...kept, model: undefined}
    const {fetch, client, ctx} = setup(kept.digest)
    const earlier = numbered([...firstEpoch(kept), ...restartEpoch(kept, 6, "describe", 30)])
    const second = 6 + restartEpoch(kept, 6, "describe", 30).length
    const events = [...earlier, ...numbered(restartEpoch(ordinary, second, undefined, 40), second)]
    const final = result(ordinary, second, true)
    fetch.mockResolvedValueOnce(response(result(kept, 6, true)))
    fetch.mockResolvedValueOnce(response({...result(kept, 6, true), final: false, again: {from: 6, outcome: "queued"}}))
    fetch.mockResolvedValueOnce(response(final))
    fetch.mockResolvedValueOnce(page(events, events.length))
    fetch.mockResolvedValueOnce(response(final))
    expect(await (await client.again(ctx))()).toMatchObject({ok: false, reason: "invalid_note_header", baseline: 6})
    // The same with a model named on the ordinary epoch's stage: a flag never cleared would let it through.
    const named = setup(kept.digest)
    const finalNamed = result({...ordinary, model: kept.model}, second, true)
    named.fetch.mockResolvedValueOnce(response(result(kept, 6, true)))
    named.fetch.mockResolvedValueOnce(response({...result(kept, 6, true), final: false, again: {from: 6, outcome: "queued"}}))
    named.fetch.mockResolvedValueOnce(response(finalNamed))
    named.fetch.mockResolvedValueOnce(page(events, events.length))
    named.fetch.mockResolvedValueOnce(response(finalNamed))
    expect(await (await named.client.again(named.ctx))()).toMatchObject({ok: false, reason: "invalid_response", baseline: 6})
  })

  it("reads the feed and checks again when the history was unread at the first refusal", async () => {
    // Recovery after a restart of the host: no baseline, an unread history, a describe-only epoch's result.
    const {fetch, client, ctx} = setup(kept.digest)
    const events = feedOf(kept, "describe")
    const final = result(kept, 6, true)
    fetch.mockResolvedValueOnce(response(final))
    fetch.mockResolvedValueOnce(page(events, events.length))
    fetch.mockResolvedValueOnce(response(final))
    expect(await (await client.recover("/fictional-archive", ctx))()).toMatchObject({
      ok: true, epoch: 6, markdown: keptV1, describe: {state: "failed", reason: "model_unreachable"}
    })
    expect(fetch).toHaveBeenCalledTimes(3)
    // The same result of an ordinary epoch stays refused after the same read.
    const ordinary = {...kept, model: undefined}
    const again = setup(kept.digest)
    const plain = feedOf(ordinary, undefined)
    again.fetch.mockResolvedValueOnce(response(result(ordinary, 6, true)))
    again.fetch.mockResolvedValueOnce(page(plain, plain.length))
    expect(await (await again.client.recover("/fictional-archive", again.ctx))())
      .toMatchObject({ok: false, reason: "invalid_note_header"})
    expect(again.fetch).toHaveBeenCalledTimes(2)
  })

  // The history is read at the receipt, before the snapshot: an acceptance under its true flag is confirmed again.
  const receiptRun = async (later: Array<Record<string, unknown>>) => {
    const {fetch, client, ctx} = setup(kept.digest)
    const events = [...feedOf(kept, "describe"), ...numbered([{change: "submitted_again"}], 14)]
    const final = {...result(kept, 6, true, "/fictional-archive"), submission: {
      id: "00000000-0000-7000-8000-000000000099", sha256: kept.digest, outcome: "seen_again",
      receipt: {item_id: item, epoch: 6, kind: "media", event: 14}
    }}
    fetch.mockResolvedValueOnce(response({
      ...result(kept, 0, false), item_id: null, kind: null, epoch: 0, final: false, state: "waiting", stage: "convert",
      reason: "queued", stages: {convert: {state: "waiting", reason: "queued"}, describe: {state: "skipped", reason: "not_converted"}},
      note: null, submission: {id: final.submission.id, sha256: kept.digest, outcome: "queued"}
    }))
    fetch.mockResolvedValueOnce(response(final))
    fetch.mockResolvedValueOnce(page(events, 14))
    fetch.mockResolvedValueOnce(page(numbered(later, 15), 14 + later.length))
    fetch.mockResolvedValueOnce(response(final))
    const out = await (await client.submit("/fictional-archive", ctx, false, true))()
    return {out, fetch}
  }

  it("confirms an acceptance made under a true flag after the feed is read again", async () => {
    const {out, fetch} = await receiptRun([])
    expect(out).toMatchObject({ok: true, epoch: 6, markdown: keptV1})
    expect(fetch).toHaveBeenCalledTimes(5)
    expect(String(fetch.mock.calls[3]?.[0])).toContain("after_event=14")
  })

  it("refuses that acceptance when the second read shows a later restart", async () => {
    const later = restartEpoch({...kept, model: undefined}, 15, undefined, 50)
    const {out} = await receiptRun(later)
    expect(out).toMatchObject({ok: false, reason: "superseded"})
  })
})

describe("the describe-only marker in the history", () => {
  it("is set by started_again with step describe and clear before it", () => {
    const history = new ItemHistory(item)
    const events = feedOf(kept, "describe")
    history.append(Schema.decodeUnknownSync(Feed)({items: events.slice(0, 5), next_event: 5, more_items: false}))
    expect(history.describeOnly).toBe(false)
    history.append(Schema.decodeUnknownSync(Feed)({items: events.slice(5, 6), next_event: 6, more_items: false}))
    expect(history.describeOnly).toBe(true)
  })

  it("is cleared by a later restart without the step, so a stale flag cannot outlive its epoch", () => {
    const history = new ItemHistory(item)
    const second = 6 + restartEpoch(kept, 6, "describe", 30).length
    const events = [...feedOf(kept, "describe"), ...numbered(restartEpoch({...kept, model: undefined}, second, undefined, 40), second)]
    history.append(Schema.decodeUnknownSync(Feed)({items: events.slice(0, second - 1), next_event: second - 1, more_items: false}))
    expect(history.describeOnly).toBe(true)
    history.append(Schema.decodeUnknownSync(Feed)({items: events.slice(second - 1), next_event: events.length, more_items: false}))
    expect(history.describeOnly).toBe(false)
    expect(history.epoch).toBe(second)
  })

  it("lets verifyNote carry an enriched note with a failed stage only when told the epoch is describe-only", () => {
    const stage = {state: "failed", reason: "model_unreachable", model: "gpt-6.1-terra"} as const
    const read = (describeOnly: boolean, described: {state: "failed"; reason: string; model?: string} = stage) =>
      verifyNote(noteOf(keptV1), savedDigest, "media", described, describeOnly)
    expect(read(true).markdown).toBe(keptV1)
    // Ordinary epochs: a model on a failed stage is invalid_response, an enriched note without one invalid_note_header.
    expect(() => read(false)).toThrow(expect.objectContaining({reason: "invalid_response"}))
    expect(() => read(false, {state: "failed", reason: "model_unreachable"}))
      .toThrow(expect.objectContaining({reason: "invalid_note_header"}))
    // A base note is not enriched, so it needs no marker, and then it carries no model.
    const base = saved("speech-meeting-base.md")
    const skipped = {state: "skipped", reason: "model_not_configured"} as const
    expect(verifyNote(noteOf(base), savedDigest, "media", skipped, true).markdown).toBe(base)
    expect(() => verifyNote(noteOf(base), savedDigest, "media", {...skipped, model: "gpt-6.1-terra"}, true))
      .toThrow(expect.objectContaining({reason: "invalid_response"}))
  })

  it("decodes the again reply's step and strips nothing else it knows", () => {
    const decoded = Schema.decodeUnknownSync(Snapshot)({...previous(kept, 0), again: {from: 0, outcome: "queued", step: "describe"}})
    expect(decoded.again).toEqual({from: 0, outcome: "queued", step: "describe"})
  })
})

it("accepts the note of the controlled editorial pass as it stands", () => {
  const markdown = saved("speech-meeting-editorial.md")
  expect(sha256(markdown)).toBe("d36557df3331664c0755003d439082970a5bb885eb8623e4769c8791f6e1999b")
  const read = verifyNote(noteOf(markdown), "973c62cad4dc0467d1f98184e203979d4a6e37e47d2b18c799c66ce9d33cd4d3", "media",
    {state: "done", reason: "described", model: "speech-fixture"})
  expect(read.markdown).toBe(markdown)
})


// SPEC-114 AC-7: a describe-only epoch of a kind that is not media. Its convert unit is `reused` with the base as its note, and the
// description ends described, capped or failed. The base of a kind that is not media is a plain note, never an enriched one.
describe("a describe-only epoch of a kind that is not media (SPEC-114)", () => {
  const textDigest = "c".repeat(64)
  const baseOf = (kind: string, digest: string) =>
    kind === "text"
      ? `---\nkind: text\nmedia_type: text/plain\nsha256: ${digest}\nsize_bytes: 12\nconverter: utf8\n---\n\nInvented text\n`
      : `---\nkind: ${kind}\nsha256: ${digest}\n---\n\nInvented words\n`
  const enrichedOf = (kind: string, digest: string) =>
    `---\nenrich_format_version: 1\nkind: ${kind}\nsha256: ${digest}\n---\n\nInvented words, described\n`

  // The run of `run`, with the trace kept so that the host's own line can be read.
  const traced = async (value: Case) => {
    const fetch = vi.fn<typeof globalThis.fetch>()
    vi.stubGlobal("fetch", fetch)
    const trace = vi.fn()
    const client = makePipelineClient({origin: "http://127.0.0.1:12345", token, trace})
    const ctx: PipelineClientContext = {
      digest: value.digest, operationId: operation, markBaseline: vi.fn(), deadline: Date.now() + 3_000,
      signal: new AbortController().signal
    }
    const events = feedOf(value, "describe")
    const final = result(value, 6, true)
    fetch.mockResolvedValueOnce(response(previous(value, 0)))
    fetch.mockResolvedValueOnce(response({...previous(value, 0), final: false, again: {from: 0, outcome: "queued", step: "describe"}}))
    fetch.mockResolvedValueOnce(response(final))
    fetch.mockResolvedValueOnce(page(events, events.length))
    fetch.mockResolvedValueOnce(response(final))
    const out = await client.again(ctx).then((observe) => observe())
    return {out, trace}
  }

  it.each([
    ["text", "described", "described"],
    ["docx", "described", "described"],
    ["text", "described", "described_capped"],
    ["docx", "described", "described_capped"]
  ] as const)("verifies the new note of a %s item that ends %s (%s)", async (kind, _outcome, reason) => {
    const digest = kind === "text" ? textDigest : "d".repeat(64)
    const next = enrichedOf(kind, digest)
    const value: Case = {digest, kind, kept: baseOf(kind, digest), model: "fictional-model", outcome: "described", next}
    const stage = result(value, 6, true)
    expect(stage.stages.describe.reason).toBe("described")
    // The capped reason on the stage and on the feed's `described` event is the one the service gives.
    const fetch = vi.fn<typeof globalThis.fetch>()
    vi.stubGlobal("fetch", fetch)
    const trace = vi.fn()
    const client = makePipelineClient({origin: "http://127.0.0.1:12345", token, trace})
    const ctx: PipelineClientContext = {
      digest, operationId: operation, markBaseline: vi.fn(), deadline: Date.now() + 3_000, signal: new AbortController().signal
    }
    const events = feedOf(value, "describe").map((entry) => "reason" in entry && entry.reason === "described" ? {...entry, reason} : entry)
    const final = {...stage, reason, stages: {...stage.stages, describe: {...stage.stages.describe, reason}}}
    fetch.mockResolvedValueOnce(response(previous(value, 0)))
    fetch.mockResolvedValueOnce(response({...previous(value, 0), final: false, again: {from: 0, outcome: "queued", step: "describe"}}))
    fetch.mockResolvedValueOnce(response(final))
    fetch.mockResolvedValueOnce(page(events, events.length))
    fetch.mockResolvedValueOnce(response(final))
    const out = await client.again(ctx).then((observe) => observe())
    expect(out).toMatchObject({ok: true, epoch: 6, markdown: next, baseline: 0, describe: {state: "done", reason, model: "fictional-model"}})
    expect(trace.mock.calls.map((call) => call[1])).toContain("RESULT_VERIFIED")
  })

  it.each(["text", "docx"] as const)("keeps the base of a %s item whose description failed, and verifies it", async (kind) => {
    const digest = kind === "text" ? textDigest : "d".repeat(64)
    const base = baseOf(kind, digest)
    const {out, trace} = await traced({digest, kind, kept: base, outcome: "failed", reason: "model_unreachable"})
    expect(out).toMatchObject({ok: true, epoch: 6, markdown: base, describe: {state: "failed", reason: "model_unreachable"}})
    expect((out as {describe: {model?: string}}).describe.model).toBeUndefined()
    expect(trace.mock.calls.map((call) => call[1])).toContain("RESULT_VERIFIED")
  })

  it("refuses a failed description of a text item that names a model", async () => {
    const {out} = await traced({digest: textDigest, kind: "text", kept: baseOf("text", textDigest), model: "fictional-model", outcome: "failed", reason: "model_unreachable"})
    expect(out).toMatchObject({ok: false, reason: "invalid_response"})
  })

  it("refuses an epoch whose note_written is not the note the item ends with", async () => {
    const fetch = vi.fn<typeof globalThis.fetch>()
    vi.stubGlobal("fetch", fetch)
    const client = makePipelineClient({origin: "http://127.0.0.1:12345", token, trace: vi.fn()})
    const ctx: PipelineClientContext = {
      digest: textDigest, operationId: operation, markBaseline: vi.fn(), deadline: Date.now() + 3_000, signal: new AbortController().signal
    }
    const base = baseOf("text", textDigest)
    const value: Case = {digest: textDigest, kind: "text", kept: base, outcome: "failed", reason: "model_unreachable"}
    // The feed says another note was written for the convert unit than the one the item holds.
    const events = feedOf({...value, kept: baseOf("text", textDigest) + "more"}, "describe")
    const final = result(value, 6, true)
    fetch.mockResolvedValueOnce(response(previous(value, 0)))
    fetch.mockResolvedValueOnce(response({...previous(value, 0), final: false, again: {from: 0, outcome: "queued", step: "describe"}}))
    fetch.mockResolvedValueOnce(response(final))
    fetch.mockResolvedValueOnce(page(events, events.length))
    fetch.mockResolvedValueOnce(response(final))
    expect(await client.again(ctx).then((observe) => observe())).toMatchObject({ok: false, reason: "event_result_mismatch"})
  })
})
