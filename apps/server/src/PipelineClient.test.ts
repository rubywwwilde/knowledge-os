import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { afterEach, describe, expect, it, vi } from "vitest"
import { Schema } from "effect"
import { ItemRow } from "./PipelineResult.ts"
import { makePipelineClient, type PipelineClientContext } from "./PipelineClient.ts"

const sha256 = (value: string) => createHash("sha256").update(value).digest("hex")
const digest = sha256("fictional PDF bytes")
const item = "00000000-0000-7000-8000-000000000001"
const oldUnit = "00000000-0000-7000-8000-000000000002"
const newUnit = "00000000-0000-7000-8000-000000000003"
const interrupted = "00000000-0000-7000-8000-000000000004"
const operation = "00000000-0000-7000-8000-000000000005"
const body = "Fictional first line\n\n---\nLast line.\n"
const markdown = "---\nkind: 'pdf'\nsha256: \"" + digest + "\"\n---\n\n" + body
const note = {markdown, sha256: sha256(markdown)}
const ok = {
  sha256: digest,
  item_id: item,
  kind: "pdf",
  epoch: 0,
  final: true,
  state: "waiting",
  stage: "describe",
  reason: "not_described",
  stages: {
    convert: {state: "done"},
    describe: {state: "waiting", reason: "not_described"}
  },
  note
}
const pending = {
  ...ok,
  item_id: null,
  kind: null,
  final: false,
  stage: "convert",
  reason: "queued",
  stages: {
    convert: {state: "waiting", reason: "queued"},
    describe: {state: "skipped", reason: "not_converted"}
  },
  note: null
}
const receipt = {seq: 1, change: "received", item_id: item}
const completed = (epoch: number, seq: number, unit: string) => [
  {seq, change: "step_started", item_id: item, epoch, unit, step: "convert"},
  {seq: seq + 1, change: "converted", item_id: item, epoch},
  {seq: seq + 2, change: "note_written", item_id: item, epoch, note_sha256: note.sha256},
  {seq: seq + 3, change: "step_finished", item_id: item, epoch, unit, step: "convert", outcome: "done"}
]
const first = completed(0, 2, oldUnit)
const token = "a".repeat(32)
const source = "/fictional-archive"
const setup = () => {
  const markBaseline = vi.fn()
  const trace = vi.fn()
  const abort = new AbortController()
  const ctx: PipelineClientContext = {
    digest, operationId: operation, markBaseline, deadline: Date.now() + 3_000, signal: abort.signal
  }
  const fetch = vi.fn<typeof globalThis.fetch>()
  vi.stubGlobal("fetch", fetch)
  const client = makePipelineClient({origin: "http://127.0.0.1:12345", token, trace})
  return {client, ctx, fetch, markBaseline, abort, trace}
}

const response = (value: unknown, status = 200) => new Response(JSON.stringify({operation, ...Object(value)}), {
  status,
  headers: {"X-Operation-Id": operation}
})

const documentRequest = (format?: string) => JSON.stringify({path: source, wait_seconds: 0, expected_sha256: digest,
  submission_id: operation, ...(format === undefined ? {} : {format})})

const acknowledged = () => response({...pending, submission: {id: operation, sha256: digest, outcome: "queued"}})
const receipted = <T extends {kind: string; epoch: number}>(snapshot: T, outcome = "accepted", event = 1) => response({
  source, ...snapshot, submission: {id: operation, sha256: digest, outcome,
    receipt: {item_id: item, kind: snapshot.kind, epoch: snapshot.epoch, event}}
})

const page = (items: readonly unknown[], next_event: number, more_items = false) =>
  response({items, next_event, more_items})

afterEach(() => vi.unstubAllGlobals())

describe("reconciliation lookup", () => {
  it("rejects an otherwise readable item whose digest differs from the lookup", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response({...ok, sha256: sha256("different bytes")}))
    await expect(client.lookup(ctx)).rejects.toMatchObject({reason: "source_digest_mismatch"})
  })

  it.each([
    {refused: "changed_since_submitted"}, {refused: "media_timeout"}, null
  ])("treats a retained take-in refusal as missing with lookup row %j", async (row) => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "changed_since_submitted"}]}, 409))
    fetch.mockResolvedValueOnce(response({rows: [row]}))
    expect(await client.lookup(ctx, true)).toBeUndefined()
    expect(new URL(String(fetch.mock.calls[1]![0])).pathname).toBe("/v1/items/lookup")
    expect(fetch.mock.calls[1]![1]?.body).toBe(JSON.stringify({sha256: [digest]}))
  })

  it("does not hide a take-in refusal when reading the note or when the lookup finds an item", async () => {
    const {client, ctx, fetch} = setup()
    const refused = () => response({result: null, errors: [{code: "changed_since_submitted"}]}, 409)
    fetch.mockResolvedValueOnce(refused())
    await expect(client.lookup(ctx)).rejects.toMatchObject({reason: "changed_since_submitted"})
    expect(fetch).toHaveBeenCalledTimes(1)
    fetch.mockResolvedValueOnce(refused())
    fetch.mockResolvedValueOnce(response({rows: [{sha256: digest, refused: "changed_since_submitted"}]}))
    await expect(client.lookup(ctx, true)).rejects.toMatchObject({reason: "changed_since_submitted"})
  })
})

describe("PipelineClient", () => {
  it("uses zero-wait submission and verifies exact Markdown, body and a paged recovery unit", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(ok))
    fetch.mockResolvedValueOnce(page([receipt, {seq: 2, change: "step_started", item_id: item, epoch: 0, step: "convert", unit: interrupted}], 2, true))
    fetch.mockResolvedValueOnce(page(completed(0, 3, newUnit), 6))
    fetch.mockResolvedValueOnce(response({...ok, source}))

    const observe = await client.submit(source, ctx)
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch.mock.calls[0]?.[1]).toMatchObject({
      method: "POST", redirect: "error",
      headers: {Authorization: "Bearer " + token},
      body: documentRequest()
    })
    expect(await observe()).toEqual({
      ok: true, digest, itemId: item, epoch: 0, unit: newUnit, markdown,
      markdownSha256: note.sha256, bodySha256: sha256(body), ...ok.stages
    })
    expect(String(fetch.mock.calls[3]?.[0])).toContain("&after_event=2")
  })

  it("rejects a replacement digest before requesting the item feed", async () => {
    const {client, ctx, fetch, trace} = setup()
    fetch.mockResolvedValueOnce(response({...pending, submission: {sha256: "a".repeat(64), outcome: "queued"}}))
    const refused = await (await client.submit(source, ctx))()
    expect(refused).toMatchObject({ok: false, reason: "source_digest_mismatch"})
    // A refusal judged no epoch.
    expect(refused).not.toHaveProperty("epoch")
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(JSON.stringify(trace.mock.calls)).not.toContain(source)
    expect(JSON.stringify(trace.mock.calls)).not.toContain(token)
  })

  it("uses the first restart after the acknowledged baseline and never the old same-digest unit", async () => {
    const {client, ctx, fetch, markBaseline} = setup()
    const restart = {seq: 6, change: "started_again", item_id: item}
    fetch.mockResolvedValueOnce(response(ok))
    fetch.mockResolvedValueOnce(response({...ok, final: false, again: {from: 0, outcome: "queued"}}))
    fetch.mockResolvedValueOnce(response({...ok, epoch: 6}))
    fetch.mockResolvedValueOnce(page([receipt, ...first, restart, ...completed(6, 7, newUnit)], 10))
    fetch.mockResolvedValueOnce(response({...ok, epoch: 6}))

    expect(await (await client.again(ctx))()).toMatchObject({ok: true, baseline: 0, epoch: 6, unit: newUnit})
    expect(markBaseline).toHaveBeenLastCalledWith(0)
  })

  it("reports supersession if another restart was recorded before verification", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(ok))
    fetch.mockResolvedValueOnce(page([receipt, ...first, {seq: 6, change: "started_again", item_id: item}], 6))
    expect(await (await client.submit(source, ctx))()).toMatchObject({ok: false, reason: "superseded", epoch: 0})
  })

  it("retries a missing submission and propagates its terminal failure without a note", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "item_not_found"}]}, 404))
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted({
      ...ok, state: "failed", stage: "convert", reason: "malformed_pdf", note: null,
      stages: {
        convert: {state: "failed", reason: "malformed_pdf"},
        describe: {state: "skipped", reason: "not_converted"}
      }
    }))
    fetch.mockResolvedValueOnce(page([receipt], 1))
    const observe = await client.recover(source, ctx)
    expect(fetch.mock.calls[1]?.[1]?.body).toBe(documentRequest())
    expect(await observe()).toEqual({ok: false, digest, reason: "malformed_pdf", epoch: 0})
  })

  it("does not retry a restart while the item is behind its baseline", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response({...ok, final: false}))
    expect(await (await client.recover(source, ctx, 1))()).toEqual({
      ok: false, digest, reason: "restart_unresolved", baseline: 1
    })
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it("rejects a parsed YAML header for different PDF bytes even when the Markdown hash matches", async () => {
    const {client, ctx, fetch} = setup()
    const changed = markdown.replace(digest, "0".repeat(64))
    const wrong = {...ok, note: {markdown: changed, sha256: sha256(changed)}}
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(wrong))
    fetch.mockResolvedValueOnce(page([receipt, ...first], 5))
    expect(await (await client.submit(source, ctx))()).toMatchObject({ok: false, reason: "source_digest_mismatch"})
  })

  it("retains retryable transport failure and the baseline when the connection drops before an exit notice", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response(ok))
    fetch.mockResolvedValueOnce(response({...ok, final: false, again: {from: 0, outcome: "queued"}}))
    fetch.mockRejectedValueOnce(new TypeError("socket closed"))

    expect(await (await client.again(ctx))()).toEqual({
      ok: false, digest, baseline: 0, reason: "transport_failed", retryable: true
    })
  })

  it("aborts polling at shutdown", async () => {
    const {client, ctx, fetch, abort} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockImplementationOnce(async (_url, init) => {
      abort.abort()
      init!.signal!.throwIfAborted()
      throw new Error("unreachable")
    })
    expect(await (await client.submit(source, ctx))()).toEqual({ok: false, digest, reason: "cancelled"})
  })
})

describe("PipelineClient description", () => {
  const enrichedMarkdown = markdown.replace("\n---\n\n", "\nenriched_by: synthetic-text\n---\n\n")
  const enrichedNote = {markdown: enrichedMarkdown, sha256: sha256(enrichedMarkdown)}
  const convert = {
    state: "done", model: "synthetic-page",
    pages: {text: 1, mixed: 1, scan: 0, blank: 0, unread: 0, model_read: 1, visual_unread: 0}
  }
  const snapshot = (state: "done" | "failed" | "skipped", reason: string) => ({
    ...ok, state: state === "failed" ? "failed" : "done", reason,
    stages: {convert, describe: {state, reason, ...(state !== "skipped" ? {model: "synthetic-text"} : {})}},
    note: state === "done" ? enrichedNote : note
  })
  const describeFeed = (
    change: "described" | "description_failed" | "description_skipped",
    outcome: "done" | "failed" | "skipped", reason: string
  ) => [
    {seq: 6, change: "step_started", item_id: item, unit: interrupted, epoch: 0, step: "describe"},
    {seq: 7, change: "step_started", item_id: item, unit: newUnit, epoch: 0, step: "describe"},
    {seq: 8, change, item_id: item, epoch: 0, step: "describe", reason},
    ...(outcome === "done" ? [{seq: 9, change: "note_written", item_id: item, epoch: 0, step: "describe",
      note_sha256: enrichedNote.sha256}] : []),
    {seq: 10, change: "step_finished", item_id: item, unit: newUnit, epoch: 0, step: "describe", outcome, reason}
  ]
  it("validates both units and the enriched note after an interrupted describe start", async () => {
    const {client, ctx, fetch} = setup()
    const final = snapshot("done", "described")
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(final))
    fetch.mockResolvedValueOnce(page([receipt, ...first, ...describeFeed("described", "done", "described")], 10))
    fetch.mockResolvedValueOnce(response({...final, source}))
    expect(await (await client.submit(source, ctx))()).toMatchObject({
      ok: true, unit: oldUnit, describeUnit: newUnit, markdownSha256: enrichedNote.sha256,
      bodySha256: sha256(body), ...final.stages
    })
  })

  it.each(["described_capped", "described_unreviewed", "described_language_remark"] as const)(
    "accepts a description the spend cap cut short or whose language may be wrong (%s), in the snapshot and the feed", async (reason) => {
    const {client, ctx, fetch} = setup()
    const final = snapshot("done", reason)
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(final))
    fetch.mockResolvedValueOnce(page([receipt, ...first, ...describeFeed("described", "done", reason)], 10))
    fetch.mockResolvedValueOnce(response({...final, source}))
    expect(await (await client.submit(source, ctx))()).toMatchObject({
      ok: true, unit: oldUnit, describeUnit: newUnit, markdownSha256: enrichedNote.sha256, ...final.stages
    })
  })

  it.each([
    ["failed", "description_failed", "model_timeout"],
    ["failed", "description_failed", "description_cap"],
    ["failed", "description_failed", "section_map_invalid"],
    ["failed", "description_failed", "section_map_limit"],
    ["failed", "description_failed", "model_answer_truncated"],
    ["skipped", "description_skipped", "section_map_unavailable"],
    ["skipped", "description_skipped", "model_not_configured"],
    ["skipped", "description_skipped", "no_eligible_text"]
  ] as const)("keeps the base note after a %s description (%s)", async (outcome, change, reason) => {
    const {client, ctx, fetch} = setup()
    const final = snapshot(outcome, reason)
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(final))
    fetch.mockResolvedValueOnce(page([receipt, ...first, ...describeFeed(change, outcome, reason)], 10))
    fetch.mockResolvedValueOnce(response({...final, source}))
    expect(await (await client.submit(source, ctx))()).toMatchObject({
      ok: true, unit: oldUnit, describeUnit: newUnit, markdownSha256: note.sha256, ...final.stages
    })
  })

  it("returns a page read that ended with model_answer_truncated with its reason", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted({
      ...ok, state: "failed", stage: "convert", reason: "model_answer_truncated", note: null,
      stages: {
        convert: {state: "failed", reason: "model_answer_truncated"},
        describe: {state: "skipped", reason: "not_converted"}
      }
    }))
    fetch.mockResolvedValueOnce(page([receipt], 1))
    expect(await (await client.submit(source, ctx))()).toEqual({ok: false, digest, reason: "model_answer_truncated", epoch: 0})
  })

  it("rejects an enriched note supported only by a stale description unit", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(snapshot("done", "described")))
    const events = describeFeed("described", "done", "described").map((event) =>
      event.change === "step_finished" ? {...event, unit: interrupted} : event
    )
    fetch.mockResolvedValueOnce(page([receipt, ...first, ...events], 10))
    expect(await (await client.submit(source, ctx))()).toMatchObject({ok: false, reason: "invalid_feed"})
  })

  it("rejects a terminal stage change on the final reread even with the same note hash", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(snapshot("failed", "model_timeout")))
    fetch.mockResolvedValueOnce(page([receipt, ...first, ...describeFeed("description_failed", "failed", "model_timeout")], 10))
    fetch.mockResolvedValueOnce(response({...snapshot("failed", "model_refused"), source}))
    expect(await (await client.submit(source, ctx))()).toMatchObject({ok: false, reason: "event_result_mismatch"})
  })
})

describe("PipelineClient text candidates", () => {
  const textMarkdown = `---
kind: 'text'
media_type: 'text/plain'
sha256: "${digest}"
size_bytes: 80
converter: utf8
---

${body}`
  const textNote = {markdown: textMarkdown, sha256: sha256(textMarkdown)}
  const text = {...ok, kind: "text", note: textNote}
  const unknown = {
    ...ok, kind: "unknown", final: false, state: "failed", stage: "convert",
    reason: "unsupported_format", note: null,
    stages: {
      convert: {state: "unsupported", reason: "unsupported_format"},
      describe: {state: "skipped", reason: "not_converted"}
    }
  }
  it("follows a queued text promotion into its first new epoch", async () => {
    const {client, ctx, fetch} = setup()
    const promoted = {...text, epoch: 6}
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(promoted, "seen_again", 7))
    const oldUnsupported = [
      {seq: 2, change: "step_started", item_id: item, epoch: 0, unit: oldUnit, step: "convert"},
      {seq: 3, change: "unsupported", item_id: item, epoch: 0, reason: "unsupported_format"},
      {seq: 4, change: "step_finished", item_id: item, epoch: 0, unit: oldUnit, step: "convert",
        outcome: "unsupported", reason: "unsupported_format"}
    ]
    const events = [
      receipt, ...oldUnsupported, {seq: 6, change: "started_again", item_id: item},
      {seq: 7, change: "submitted_again", item_id: item},
      ...completed(6, 8, newUnit).map((entry) => entry.change === "note_written" ? {...entry, note_sha256: textNote.sha256} : entry)
    ]
    fetch.mockImplementation(async (target) => new URL(String(target)).pathname === "/v1/changes"
      ? page(new URL(String(target)).searchParams.get("after_event") === "0" ? events : [], 11)
      : response({...promoted, source}))

    const observe = await client.submit(source, ctx, true)
    expect(fetch.mock.calls[0]?.[1]?.body).toBe(documentRequest("text"))
    const result = await observe()
    expect(result, JSON.stringify(result)).toMatchObject({
      ok: true, epoch: 6, unit: newUnit, markdown: textMarkdown, bodySha256: sha256(body)
    })
  })

  it("keeps the exact hint and expected digest when recovering a lost typed submission", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "item_not_found"}]}, 404))
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "changed_since_submitted"}]}, 409))
    expect(await (await client.recover(source, ctx, undefined, true))()).toMatchObject({ok: false, reason: "changed_since_submitted"})
    expect(fetch.mock.calls[1]?.[1]?.body).toBe(documentRequest("text"))
  })

  it.each([
    {reason: "changed_since_submitted", hint: "text", submission_id: operation},
    {reason: "media_timeout", hint: "media"}
  ])("reads the old unknown by item ID to reoffer a repaired blob after $reason in the status row", async (refusal) => {
    const {client, ctx, fetch} = setup()
    const prior = {...unknown, final: true}
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "changed_since_submitted"}]}, 409))
    fetch.mockResolvedValueOnce(response({rows: [{...prior, received_at: null, activity: "idle", running: null, position: null,
      attempts: {convert: 1, describe: 0}, lost: 0, previous_note: null, refusal}]}))
    fetch.mockResolvedValueOnce(response(prior))
    fetch.mockResolvedValueOnce(acknowledged())
    const prepared = await client.recover(source, ctx, undefined, true)
    expect(prepared.refused).toBeUndefined()
    expect(new URL(String(fetch.mock.calls[2]?.[0])).pathname).toBe(`/v1/notes/${item}`)
    expect(fetch.mock.calls[3]?.[1]?.body).toBe(documentRequest("text"))
  })

  it("returns a take-in refusal while polling the original digest", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "changed_since_submitted"}]}, 409))
    expect(await (await client.submit(source, ctx, true))()).toMatchObject({ok: false, reason: "changed_since_submitted"})
    expect(String(fetch.mock.calls[1]?.[0])).toContain("submission_id=" + operation)
  })

  it("ends a seen-again text submission of unrecognized bytes without posting it again", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted({...unknown, final: true}, "seen_again", 5))
    fetch.mockResolvedValueOnce(page([receipt,
      {seq: 2, change: "step_started", item_id: item, epoch: 0, unit: oldUnit, step: "convert"},
      {seq: 3, change: "unsupported", item_id: item, epoch: 0, reason: "unsupported_format"},
      {seq: 4, change: "step_finished", item_id: item, epoch: 0, unit: oldUnit, step: "convert", outcome: "unsupported", reason: "unsupported_format"},
      {seq: 5, change: "submitted_again", item_id: item}
    ], 5))
    expect(await (await client.submit(source, ctx, true))()).toMatchObject({ok: false, reason: "unsupported_format"})
    expect(fetch.mock.calls.filter(([, config]) => config?.method === "POST")).toHaveLength(1)
  })

  it("rejects page fields attached to a text conversion", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted({
      ...text,
      stages: {...text.stages, convert: {
        state: "done", pages: {text: 1, mixed: 0, scan: 0, blank: 0, unread: 0, model_read: 0, visual_unread: 0}
      }}
    }))
    expect(await (await client.submit(source, ctx, true))()).toMatchObject({ok: false, reason: "invalid_response"})
  })
})

describe("PipelineClient formats, SPEC-022", () => {
  const formatNote = (kind: string) => {
    const text = `---\nkind: '${kind}'\nsha256: "${digest}"\n---\n\n${body}`
    return {markdown: text, sha256: sha256(text)}
  }
  const converted = (kind: string, describe: Record<string, unknown> = {state: "skipped", reason: "description_not_built"}) => ({
    ...ok, kind, note: formatNote(kind), state: "done", reason: describe.reason,
    stages: {convert: {state: "done"}, describe}
  })
  const skipped = {
    ...ok, kind: "unknown", final: true, state: "done", stage: "convert", reason: "unsupported_source", note: null,
    stages: {
      convert: {state: "skipped", reason: "unsupported_source"},
      describe: {state: "skipped", reason: "not_converted"}
    }
  }
  const refused = async (value: unknown) => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response(value))
    return client.lookup(ctx).then(() => undefined, (error: unknown) => error as {reason: string})
  }

  it("sends the format and the expected digest, and follows a queued promotion of an unsupported item into its kind", async () => {
    const {client, ctx, fetch} = setup()
    const promoted = {...converted("docx", {state: "waiting", reason: "not_described"}), state: "waiting", epoch: 7}
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(promoted, "seen_again", 8))
    const old = [
      {seq: 2, change: "step_started", item_id: item, epoch: 0, unit: oldUnit, step: "convert"},
      {seq: 3, change: "skipped", item_id: item, epoch: 0, reason: "unsupported_source"},
      {seq: 4, change: "step_finished", item_id: item, epoch: 0, unit: oldUnit, step: "convert",
        outcome: "skipped", reason: "unsupported_source"}
    ]
    const converting = completed(7, 9, newUnit).map((entry) => entry.change === "note_written" ? {...entry, note_sha256: promoted.note.sha256} : entry)
    const events = [receipt, ...old, {seq: 7, change: "started_again", item_id: item}, {seq: 8, change: "submitted_again", item_id: item},
      ...converting]
    fetch.mockImplementation(async (target) => new URL(String(target)).pathname === "/v1/changes"
      ? page(new URL(String(target)).searchParams.get("after_event") === "0" ? events : [], 13)
      : response({...promoted, source}))
    const observe = await client.submit(source, ctx, false, false, "docx")
    expect(fetch.mock.calls[0]?.[1]?.body).toBe(documentRequest("docx"))
    expect(await observe()).toMatchObject({ok: true, epoch: 7, unit: newUnit, describe: {state: "waiting", reason: "not_described"}})
  })

  it("sends no hint for a name no format registers, and ends a skipped item with its reason", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(skipped))
    fetch.mockResolvedValueOnce(page([receipt], 1))
    const observe = await client.submit(source, ctx)
    expect(fetch.mock.calls[0]?.[1]?.body).toBe(documentRequest())
    expect(await observe()).toMatchObject({ok: false, reason: "unsupported_source"})
  })

  it("resubmits a hinted recovery whose item is unknown, with its hint", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response(skipped))
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "changed_since_submitted"}]}, 409))
    expect(await (await client.recover(source, ctx, undefined, false, false, "pptx"))()).toMatchObject({ok: false, reason: "changed_since_submitted"})
    expect(fetch.mock.calls[1]?.[1]?.body).toBe(documentRequest("pptx"))
  })

  it("accepts registered kinds in snapshots and a skipped item, final or not, and every reason of the formats", async () => {
    for (const kind of ["image", "docx", "pptx", "xlsx", "csv", "html", "epub"]) {
      const reason = ["image", "html", "epub"].includes(kind) ? "no_eligible_text" : "description_not_built"
      expect(await refused(converted(kind, {state: "skipped", reason})), kind).toBeUndefined()
    }
    for (const final of [true, false]) expect(await refused({...skipped, final}), String(final)).toBeUndefined()
    expect(await refused({...ok, state: "failed", kind: "csv", note: null, stage: "convert", reason: "csv_encoding_unsupported",
      stages: {convert: {state: "unsupported", reason: "csv_encoding_unsupported"}, describe: {state: "skipped", reason: "not_converted"}}}))
      .toBeUndefined()
  })

  it("refuses an unregistered kind, a skipped conversion of any other shape, and a reason that is not listed", async () => {
    const bad = (over: Record<string, unknown>, convert: Record<string, unknown> = {}, describe: Record<string, unknown> = {}) => ({
      ...skipped, ...over,
      stages: {convert: {...skipped.stages.convert, ...convert}, describe: {...skipped.stages.describe, ...describe}}
    })
    const cases: Array<[string, unknown]> = [
      ["kind", {...converted("docx"), kind: "rtf"}],
      ["skipped with another reason", bad({reason: "empty_source"}, {reason: "empty_source"})],
      ["skipped on a known kind", bad({kind: "docx"})],
      ["skipped with a note", bad({note: formatNote("docx")})],
      ["skipped, failed state", bad({state: "failed"})],
      ["skipped at the describe stage", bad({stage: "describe"})],
      ["skipped with a described stage", bad({}, {}, {state: "waiting", reason: "not_described"})],
      ["skipped with a model", bad({}, {model: "fictional.page"})],
      ["an unlisted reason of a description", converted("docx", {state: "skipped", reason: "description_made_up"})],
      ["description_not_built on an image", converted("image")],
      ["description_not_built on HTML", converted("html")],
      ["description_not_built on EPUB", converted("epub")],
      ["description_not_built on a pdf", converted("pdf")],
      ["description_not_built on a text", {...converted("text")}],
      ["description_not_built on media", converted("media")]
    ]
    for (const [label, value] of cases) expect((await refused(value))?.reason, label).toBe("invalid_response")
  })

  it("refuses a note whose header kind differs from the item's, and an unlisted failure reason", async () => {
    const {client, ctx, fetch} = setup()
    const wrong = {...converted("docx"), note: formatNote("pptx")}
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(wrong))
    fetch.mockResolvedValueOnce(page([receipt], 1))
    expect(await (await client.submit(source, ctx, false, false, "docx"))()).toMatchObject({ok: false, reason: "invalid_note_header"})
    const other = setup()
    other.fetch.mockResolvedValueOnce(acknowledged())
    other.fetch.mockResolvedValueOnce(receipted({...ok, kind: "docx", state: "failed", note: null, stage: "convert", reason: "made_up",
      stages: {convert: {state: "failed", reason: "made_up"}, describe: {state: "skipped", reason: "not_converted"}}}))
    other.fetch.mockResolvedValueOnce(page([receipt], 1))
    expect(await (await other.client.submit(source, other.ctx, false, false, "docx"))()).toMatchObject({ok: false, reason: "invalid_response"})
  })
})

describe("PipelineClient media receipts", () => {
  const ticket = "00000000-0000-7000-8000-000000000006"
  const renewed = "00000000-0000-7000-8000-000000000007"
  const provisional = (id: string) => ({...pending, source: null, submission: {id, sha256: digest, outcome: "queued"}})
  const confirmed = (id: string, event: number, outcome = "seen_again") => ({
    ...ok,
    source,
    submission: {id, sha256: digest, outcome, receipt: {item_id: item, epoch: 0, kind: "pdf", event}}
  })

  it("reposts the same immutable blob when a provisional receipt has been lost", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response(provisional(ticket)))
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "submission_not_found"}]}, 404))
    fetch.mockResolvedValueOnce(response(provisional(renewed)))
    fetch.mockResolvedValueOnce(response(confirmed(renewed, 6)))
    fetch.mockResolvedValueOnce(page([receipt, ...first, {seq: 6, item_id: item, change: "submitted_again"}], 6))
    fetch.mockResolvedValueOnce(response({...ok, source}))

    expect(await (await client.submit(source, ctx, false, true))()).toMatchObject({
      ok: true, epoch: 0, itemId: item, unit: oldUnit, markdownSha256: note.sha256
    })
    const posts = fetch.mock.calls.filter(([, config]) => config?.method === "POST")
    expect(posts.map(([, config]) => JSON.parse(String(config?.body)))).toEqual(
      Array(2).fill({path: source, wait_seconds: 0, format: "media", expected_sha256: digest})
    )
    expect(String(fetch.mock.calls[1]?.[0])).toContain("submission_id=" + ticket)
    expect(String(fetch.mock.calls[3]?.[0])).toContain("submission_id=" + renewed)
  })

  it("rejects a full snapshot on POST and an unrecorded receipt event", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response({...ok, submission: {id: ticket, sha256: digest, outcome: "queued"}}))
    expect(await (await client.submit(source, ctx, false, true))()).toMatchObject({ok: false, reason: "invalid_response"})
    fetch.mockResolvedValueOnce(response(provisional(ticket)))
    fetch.mockResolvedValueOnce(response(confirmed(ticket, 99)))
    fetch.mockResolvedValueOnce(page([receipt, ...first], 5))
    expect(await (await client.submit(source, ctx, false, true))()).toMatchObject({ok: false, reason: "event_result_mismatch"})
  })
})

describe("PipelineClient, SPEC-021", () => {
  const failedSnapshot = (reason: string) => ({
    ...ok, state: "failed", stage: "convert", reason, note: null,
    stages: {convert: {state: "failed", reason}, describe: {state: "skipped", reason: "not_converted"}}
  })

  it.each([
    "invalid_model_config", "invalid_language", "unexpected", "attempts_exhausted", "model_request_invalid",
    "step_not_supported", "epoch_not_final", "base_unavailable"
  ])("keeps the module's failure reason %s in the host's result", async (reason) => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(failedSnapshot(reason)))
    fetch.mockResolvedValueOnce(page([receipt], 1))
    expect(await (await client.submit(source, ctx))()).toMatchObject({ok: false, reason})
  })

  it("turns a reason the host does not know into invalid_response", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(failedSnapshot("a_reason_nobody_listed")))
    fetch.mockResolvedValueOnce(page([receipt], 1))
    expect(await (await client.submit(source, ctx))()).toMatchObject({ok: false, reason: "invalid_response"})
  })

  it("decodes a reply that carries previous_note and does not pass it on", async () => {
    const {client, ctx, fetch} = setup()
    const earlier = {epoch: 0, note: {markdown: "---\nkind: pdf\n---\n\nEarlier.\n", sha256: "c".repeat(64), header: {}}}
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted({...failedSnapshot("source_changed"), previous_note: earlier}))
    fetch.mockResolvedValueOnce(page([receipt], 1))
    const result = await (await client.submit(source, ctx))()
    expect(result).toMatchObject({ok: false, reason: "source_changed"})
    expect(JSON.stringify(result)).not.toContain("Earlier")
  })

  it("sends nothing for a version whose limit has passed", async () => {
    const {client, ctx, fetch} = setup()
    const expired = {...ctx, deadline: Date.now() - 1}
    const observation = await client.submit(source, expired)
    expect(fetch).not.toHaveBeenCalled()
    expect(await observation()).toMatchObject({ok: false, reason: "deadline", retryable: true})
  })

  it("marks a submission it could not make, so that the dispatcher can send it again", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockRejectedValueOnce(new TypeError("fetch failed"))
    const prepared = await client.submit(source, ctx)
    expect(prepared.refused).toMatchObject({ok: false, reason: "transport_failed", retryable: true})
    fetch.mockResolvedValueOnce(acknowledged())
    expect((await client.submit(source, ctx)).refused).toBeUndefined()
    expect(fetch.mock.calls.map(([, config]) => config?.body)).toEqual([documentRequest(), documentRequest()])
  })

  it("logs the class of a foreign error and never its message", async () => {
    const {client, ctx, fetch, trace} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(ok))
    fetch.mockRejectedValueOnce(Object.assign(new RangeError("the secret message"), {}))
    // The feed read throws something that is not a pipeline failure.
    const observation = await client.submit(source, ctx)
    const result = await observation()
    expect(result).toMatchObject({ok: false, reason: "transport_failed"})
    const failed = trace.mock.calls.filter((call) => call[1] === "TRANSPORT_FAILED" || call[1] === "FAILED")
    expect(failed.length).toBeGreaterThan(0)
    expect(JSON.stringify(trace.mock.calls)).not.toContain("secret message")
  })

  it("looks a digest up: its snapshot, or nothing for a digest the service has no item for", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response(ok))
    expect(await client.lookup(ctx)).toMatchObject({item_id: item, final: true})
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "item_not_found"}]}, 404))
    expect(await client.lookup(ctx)).toBeUndefined()
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "stopping"}]}, 503))
    await expect(client.lookup(ctx)).rejects.toMatchObject({reason: "stopping"})
  })

  it("observes an item from a lookup's snapshot, with its epoch as the target and no submission", async () => {
    const {client, ctx, fetch} = setup()
    const waiting = {...ok, final: false, stage: "convert", state: "waiting", reason: "intake_unfinished", note: null,
      stages: {convert: {state: "waiting", reason: "intake_unfinished"}, describe: {state: "skipped", reason: "not_converted"}}}
    fetch.mockResolvedValueOnce(response(waiting))
    fetch.mockResolvedValueOnce(page([receipt, ...first], 5))
    fetch.mockResolvedValueOnce(response(ok))
    fetch.mockResolvedValueOnce(page([], 5))
    fetch.mockResolvedValueOnce(response(ok))
    const started = vi.fn()
    const result = await (await client.observeFrom({...ctx, markWorkStarted: started, workStarted: () => started.mock.calls.length > 0}, waiting as never))()
    expect(result).toMatchObject({ok: true, epoch: 0})
    expect(started).toHaveBeenCalledOnce()
    expect(fetch.mock.calls.every((call) => (call[1] as RequestInit | undefined)?.method !== "POST")).toBe(true)
  })

  describe("a file whose text is there and whose description has not begun (SPEC-327, B2.3)", () => {
    const converted = (worker: Record<string, unknown>, epoch = 0) => ({...ok, epoch, source, final: false, workers: [worker]})
    const idle = {state: "idle"}
    const describing = {state: "working", item, unit: newUnit, step: "describe"}
    const other = {state: "working", item: "00000000-0000-7000-8000-000000000009", unit: newUnit, step: "describe"}
    const readingPictures = {state: "working", item, unit: newUnit, step: "convert"}

    it.each([["nothing runs", idle], ["another file is described", other], ["its pictures are read", readingPictures]])(
      "is let go without a verdict when %s", async (_name, worker) => {
      const {client, ctx, fetch} = setup()
      fetch.mockResolvedValueOnce(acknowledged())
      fetch.mockResolvedValueOnce(receipted(converted(worker)))
      fetch.mockResolvedValueOnce(page([receipt, ...first], 5))
      expect(await (await client.submit(source, ctx))()).toEqual({ok: false, waiting: true, digest, epoch: 0, reason: "description_waiting"})
      expect(await (await client.observeFrom(ctx, converted(worker) as never))()).toMatchObject({waiting: true, epoch: 0})
      expect(fetch).toHaveBeenCalledTimes(3)
    })

    it("is watched while its description runs, and let go when the description goes back to wait", async () => {
      const {client, ctx, fetch} = setup()
      fetch.mockResolvedValueOnce(response(converted(describing)))
      fetch.mockResolvedValueOnce(response(converted(idle)))
      expect(await (await client.observeFrom(ctx, converted(describing) as never))()).toMatchObject({ok: false, waiting: true, epoch: 0})
      expect(fetch).toHaveBeenCalledTimes(2)
    })

    it("is let go after a restart too, at the restart's epoch and not at the earlier one", async () => {
      const {client, ctx, fetch} = setup()
      fetch.mockResolvedValueOnce(response(ok))
      fetch.mockResolvedValueOnce(response({...converted(idle, 6), again: {from: 0, outcome: "restarted", event: 6}}))
      fetch.mockResolvedValueOnce(page([receipt, ...first, {seq: 6, change: "started_again", item_id: item}, ...completed(6, 7, newUnit)], 10))
      expect(await (await client.again(ctx))()).toEqual({ok: false, waiting: true, digest, epoch: 6, baseline: 0, reason: "description_waiting"})
    })
  })

  it("starts the limit only when the feed shows the target epoch's first unit", async () => {
    const {client, ctx, fetch} = setup()
    const waiting = {...ok, source, final: false, stage: "convert", state: "waiting", reason: "intake_unfinished", note: null,
      stages: {convert: {state: "waiting", reason: "intake_unfinished"}, describe: {state: "skipped", reason: "not_converted"}}}
    let begun = false
    const started = vi.fn(() => { begun = true })
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(receipted(waiting))
    fetch.mockResolvedValueOnce(page([receipt], 1))
    // Two polls with only the receipt in the feed: the service has not begun.
    fetch.mockResolvedValueOnce(response(waiting))
    fetch.mockResolvedValueOnce(page([], 1))
    fetch.mockResolvedValueOnce(response(waiting))
    fetch.mockResolvedValueOnce(page([{seq: 2, change: "step_started", item_id: item, epoch: 0, step: "convert", unit: oldUnit}], 2))
    fetch.mockResolvedValueOnce(response({...ok, source}))
    fetch.mockResolvedValueOnce(page(first.slice(1), 5))
    fetch.mockResolvedValueOnce(response({...ok, source}))
    const result = await (await client.submit(source, {...ctx, markWorkStarted: started, workStarted: () => begun}))()
    expect(result).toMatchObject({ok: true})
    expect(started).toHaveBeenCalledTimes(1)
    // It started after the second feed read, not the first.
    const feedReads = fetch.mock.calls.filter((call) => String(call[0]).includes("/v1/changes")).length
    expect(feedReads).toBeGreaterThanOrEqual(3)
  })

  it("keeps a getter deadline live for the whole observation", async () => {
    const {client, fetch} = setup()
    let limit = Infinity
    const live: PipelineClientContext = {
      digest, operationId: operation, markBaseline: vi.fn(), signal: new AbortController().signal,
      get deadline() { return limit }
    }
    fetch.mockResolvedValueOnce(acknowledged())
    const observation = await client.submit(source, live)
    limit = Date.now() - 1
    expect(await observation()).toMatchObject({ok: false, reason: "deadline"})
  })

  it("keeps the time each stage ended, which a reconciliation compares with the worker's start", async () => {
    const {client, ctx, fetch} = setup()
    const at = "2026-11-24T10:00:20.000000+00:00"
    const settled = {...ok, stages: {convert: {state: "done", at}, describe: {state: "waiting", reason: "not_described"}}}
    fetch.mockResolvedValueOnce(response(settled))
    const snapshot = await client.lookup(ctx)
    expect(snapshot?.stages.convert.at).toBe(at)
    // Two reads of a final epoch carry the same time, so the comparison of the snapshots still holds.
    fetch.mockResolvedValueOnce(page([receipt, ...first], 5))
    fetch.mockResolvedValueOnce(response(settled))
    expect(await (await client.observeFrom(ctx, snapshot!))()).toMatchObject({ok: true, convert: {at}})
  })
})

// SPEC-111 AC-1: a hand-off lookup of a row ends as it does without `jobs_not_run`, whatever the field holds.
describe("a lookup of a row that carries jobs_not_run", () => {
  const entry = {job: "read_pages", reason: "text_incomplete", units: 1}
  const values: ReadonlyArray<readonly [string, unknown]> = [
    ["a string", "text_incomplete"],
    ["entries with units 0 and a capital reason", [{...entry, units: 0}, {...entry, reason: "Text_Incomplete"}]],
    ["5,000 well-formed entries", Array.from({length: 5000}, () => entry)]
  ]
  const withField = (value: unknown) => ({...ok, stages: {...ok.stages, convert: {...ok.stages.convert, jobs_not_run: value}}})
  const withoutField = (snapshot: {stages: {convert: Record<string, unknown>}}) => {
    const {jobs_not_run: _, ...convert} = snapshot.stages.convert
    return {...snapshot, stages: {...snapshot.stages, convert}}
  }

  it.each(values)("ends the digest lookup as without the field: %s", async (_name, value) => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response(ok))
    const plain = await client.lookup(ctx)
    fetch.mockResolvedValueOnce(response(withField(value)))
    const got = await client.lookup(ctx)
    expect(got).toBeDefined()
    expect(withoutField(got as never)).toEqual(withoutField(plain as never))
  })

  const row = (value?: unknown) => ({
    item_id: item, sha256: digest, kind: "unknown", epoch: 0, received_at: "2026-11-24T10:00:00.000000+00:00", final: false,
    state: "waiting", stage: "convert", reason: "queued", activity: "waiting", running: null, position: null,
    attempts: {convert: 0, describe: 0}, lost: 0, note: null, previous_note: null, refusal: null,
    stages: {convert: {state: "waiting", reason: "queued", ...(value === undefined ? {} : {jobs_not_run: value})},
      describe: {state: "skipped", reason: "not_converted"}}
  })

  it("decodes the row whatever the field holds", () => {
    for (const [name, value] of values) {
      expect(() => Schema.decodeUnknownSync(ItemRow)(row(value)), name).not.toThrow()
    }
  })

  it.each<readonly [string, unknown]>([["without the field", undefined], ...values])("ends the retained-refusal lookup row the same: %s", async (_name, value) => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "changed_since_submitted"}]}, 409))
    fetch.mockResolvedValueOnce(response({rows: [row(value)]}))
    fetch.mockResolvedValueOnce(response(ok))
    expect(await client.lookup(ctx, true)).toMatchObject({item_id: item, final: true})
    expect(fetch).toHaveBeenCalledTimes(3)
    expect(new URL(String(fetch.mock.calls[2]![0])).pathname).toContain(item)
  })

  it.each(values)("hands the batch lookup's row on whole: %s", async (_name, value) => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response({rows: [row(value)]}))
    const {rows} = await client.lookupMany(ctx, [digest])
    expect(rows).toHaveLength(1)
    expect(Schema.decodeUnknownSync(ItemRow)(rows[0])).toMatchObject({item_id: item, state: "waiting", final: false})
  })
})

describe("PipelineClient names, SPEC-113", () => {
  const namesCtx = (ctx: PipelineClientContext, names: ReadonlyArray<string>, leftOut = 0): PipelineClientContext =>
    ({...ctx, names: () => ({names, leftOut})})
  const sent = (fetch: ReturnType<typeof setup>["fetch"], index: number) => JSON.parse(String(fetch.mock.calls[index]?.[1]?.body))
  const traced = (trace: ReturnType<typeof setup>["trace"]) =>
    trace.mock.calls.filter((call) => call[1] === "REQUEST_SENT").map((call) => call[2])

  it("sends the list with a submission, a typed submission and a recording, and counts it in REQUEST_SENT", async () => {
    for (const [hint, textCandidate, mediaCandidate] of [[undefined, false, false], ["text", true, false], ["media", false, true]] as const) {
      const {client, ctx, fetch, trace} = setup()
      fetch.mockResolvedValueOnce(acknowledged())
      await client.submit(source, namesCtx(ctx, ["a/x.csv", "b/y.csv"], 3), textCandidate, mediaCandidate)
      const body = sent(fetch, 0)
      expect(body.names).toEqual(["a/x.csv", "b/y.csv"])
      expect(body.format).toBe(hint)
      expect(traced(trace)).toEqual([expect.objectContaining({route: "submit", names: 2, namesLeftOut: 3})])
      // A count and never a name.
      expect(JSON.stringify(trace.mock.calls)).not.toContain("x.csv")
    }
  })

  it("sends an empty list as []", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    await client.submit(source, namesCtx(ctx, []))
    expect(sent(fetch, 0).names).toEqual([])
  })

  it("sends no key when the host gives no names", async () => {
    const {client, ctx, fetch, trace} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    await client.submit(source, ctx)
    expect(Object.keys(sent(fetch, 0))).not.toContain("names")
    expect(traced(trace)[0]).not.toHaveProperty("names")
  })

  it("sends the list of the dispatch with a restart, a description repeat included", async () => {
    for (const step of ["full", "describe"] as const) {
      const {client, ctx, fetch, trace} = setup()
      fetch.mockResolvedValueOnce(response(ok))
      fetch.mockResolvedValueOnce(response({...ok, final: false, again: {from: 0, outcome: "queued"}}))
      await client.again(namesCtx(ctx, ["a/x.csv"], 1), step)
      const body = sent(fetch, 1)
      expect(body).toEqual({wait_seconds: 0, names: ["a/x.csv"], ...(step === "describe" ? {step} : {})})
      expect(traced(trace).at(-1)).toMatchObject({route: "again", names: 1, namesLeftOut: 1})
    }
  })

  it("says of each request of a renewal that it is one, also of the one sent again", async () => {
    const {client, ctx, fetch} = setup()
    fetch.mockResolvedValueOnce(response(ok))
    fetch.mockResolvedValueOnce(response({...ok, final: false, again: {from: 0, outcome: "queued"}}))
    await client.again({...ctx, renewal: true}, "full")
    expect(sent(fetch, 1)).toEqual({wait_seconds: 0, renewal: true})
    fetch.mockResolvedValueOnce(response(ok))      // the first one was lost: the item is final at the baseline
    fetch.mockResolvedValueOnce(response({...ok, final: false, again: {from: 0, outcome: "queued"}}))
    await client.recover(source, {...ctx, renewal: true}, 0)
    expect(sent(fetch, 3)).toEqual({wait_seconds: 0, renewal: true})
  })

  it("sends without the key and logs the error class once when computing the names throws", async () => {
    const boom = () => { throw new RangeError("secret/folder/name.csv") }
    const {client, ctx, fetch, trace} = setup()
    fetch.mockResolvedValueOnce(acknowledged())
    await client.submit(source, {...ctx, names: boom})
    expect(Object.keys(sent(fetch, 0))).not.toContain("names")
    const lines = trace.mock.calls.filter((call) => call[1] === "NAMES_UNAVAILABLE")
    expect(lines).toHaveLength(1)
    expect(lines[0]?.[2]).toMatchObject({errorClass: "RangeError"})
    expect(JSON.stringify(trace.mock.calls)).not.toContain("secret")
    const again = setup()
    again.fetch.mockResolvedValueOnce(response(ok))
    again.fetch.mockResolvedValueOnce(response({...ok, final: false, again: {from: 0, outcome: "queued"}}))
    await again.client.again({...again.ctx, names: boom}, "full")
    expect(Object.keys(sent(again.fetch, 1))).not.toContain("names")
  })

  it("asks for the list again for a replay of a lost submission", async () => {
    const {client, ctx, fetch} = setup()
    const names = vi.fn()
      .mockReturnValueOnce({names: ["first.csv"], leftOut: 0})
      .mockReturnValueOnce({names: ["second.csv"], leftOut: 0})
    fetch.mockResolvedValueOnce(acknowledged())
    fetch.mockResolvedValueOnce(response({result: null, errors: [{code: "submission_not_found"}]}, 404))
    fetch.mockResolvedValueOnce(acknowledged())
    const prepared = await client.submit(source, {...ctx, names})
    void prepared().catch(() => undefined)
    await vi.waitFor(() => expect(fetch.mock.calls.length).toBeGreaterThanOrEqual(3))
    expect(sent(fetch, 0).names).toEqual(["first.csv"])
    expect(sent(fetch, 2).names).toEqual(["second.csv"])
    ctx.signal.dispatchEvent(new Event("abort"))
  })
})

// A repeat's limit starts when the epoch it opens starts its first unit, never from the baseline epoch's own units.
describe("PipelineClient limit of an observation after a baseline", () => {
  const restart = {seq: 6, change: "started_again", item_id: item}
  const waiting = (epoch: number) => ({...ok, source, epoch, final: false, stage: "convert", state: "waiting", reason: "intake_unfinished",
    note: null, stages: {convert: {state: "waiting", reason: "intake_unfinished"}, describe: {state: "skipped", reason: "not_converted"}}})
  // The service's item: it stays at epoch 0 for three polls (a queue), opens epoch 6 on the fourth and finishes it.
  // The feed always holds the old epoch's finished units, so a read of it before epoch 6 opens shows a started unit of epoch 0.
  const service = () => {
    const seen = {itemReads: 0, feedReads: 0, posts: 0}
    const started = vi.fn(() => ({itemReads: seen.itemReads, feedReads: seen.feedReads}))
    const feedAt = (reads: number) => reads < 5 ? [receipt, ...first]
      : reads === 5 ? [receipt, ...first, restart, {seq: 7, change: "step_started", item_id: item, epoch: 6, unit: newUnit, step: "convert"}]
      : [receipt, ...first, restart, ...completed(6, 7, newUnit)]
    const implementation = async (url: string | URL | Request, init?: RequestInit) => {
      const address = String(url)
      if (address.includes("/v1/changes")) {
        seen.feedReads += 1
        const after = Number(new URL(address).searchParams.get("after_event"))
        const items = feedAt(seen.itemReads).filter((entry) => entry.seq > after)
        return page(items, Math.max(after, ...items.map((entry) => entry.seq)))
      }
      if (init?.method === "POST") {
        seen.posts += 1
        return response({...ok, final: false, again: {from: 0, outcome: "queued"}})
      }
      seen.itemReads += 1
      // Read 1 is the lookup of the repeat; 2 to 4 find the item still at the baseline epoch.
      if (seen.itemReads === 1) return response(ok)
      if (seen.itemReads <= 4) return response(waiting(0))
      if (seen.itemReads === 5) return response(waiting(6))
      return response({...ok, source, epoch: 6})
    }
    return {seen, started, implementation}
  }

  it.each([
    ["an again acknowledged queued", (client: ReturnType<typeof setup>["client"], ctx: PipelineClientContext) => client.again(ctx)],
    ["a recover with a baseline that retries the restart", (client: ReturnType<typeof setup>["client"], ctx: PipelineClientContext) =>
      client.recover(source, ctx, 0)]
  ])("%s marks no work started while the item stays at the baseline epoch", async (_name, run) => {
    const {client, ctx, fetch} = setup()
    const {seen, started, implementation} = service()
    fetch.mockImplementation(implementation as typeof globalThis.fetch)
    const result = await (await run(client, {...ctx, markWorkStarted: started, workStarted: () => started.mock.calls.length > 0}))()
    expect(result).toMatchObject({ok: true, baseline: 0, epoch: 6, unit: newUnit})
    expect(seen.posts).toBe(1)
    expect(started).toHaveBeenCalledOnce()
    // It marked on the poll that found epoch 6 (the fifth read of the item), and no read of the feed came before it.
    expect(started.mock.results[0]!.value).toEqual({itemReads: 5, feedReads: 1})
  })

  // A media item whose earlier description failed (the saved invented note): the service refuses a describe-only repeat
  // for a pdf, and only a media item keeps its note across one.
  const mediaMarkdown = readFileSync(new URL("./fixtures/speech-meeting-v1.md", import.meta.url), "utf8")
  const mediaNote = {markdown: mediaMarkdown, sha256: sha256(mediaMarkdown)}
  const mediaDigest = "ae349ed76c07b65385d3ae1336db7628ae4c1affacb650bacc71853762f053b5"
  const skipReason = "model_unreachable"
  const mediaOk = {...ok, sha256: mediaDigest, kind: "media", note: mediaNote, state: "failed", stage: "describe", reason: skipReason,
    stages: {convert: {state: "done"}, describe: {state: "failed", reason: skipReason, model: "gpt-6.1-terra"}}}
  const mediaWaiting = (epoch: number) => ({...waiting(epoch), sha256: mediaDigest, kind: "media"})
  const mediaCtx = (ctx: PipelineClientContext): PipelineClientContext => ({...ctx, digest: mediaDigest})

  // The door reports an item not final while a restart is queued. A queued restart that is dropped (no base remains)
  // leaves the item final at the baseline epoch.
  it("ends with base_unavailable when a queued describe-only restart is dropped, after polls that found it still queued", async () => {
    const {client, ctx, fetch, trace} = setup()
    const started = vi.fn()
    let reads = 0
    fetch.mockImplementation((async (_url: string | URL | Request, init?: RequestInit) => {
      if (init?.method === "POST") return response({...mediaWaiting(0), again: {from: 0, outcome: "queued"}})
      reads += 1
      return response(reads === 1 ? mediaOk : reads <= 3 ? mediaWaiting(0) : {...mediaOk, source})
    }) as typeof globalThis.fetch)
    const result = await (await client.again({...mediaCtx(ctx), deadline: Date.now() + 1_000, markWorkStarted: started, workStarted: () => false}, "describe"))()
    expect(result).toEqual({ok: false, digest: mediaDigest, reason: "base_unavailable", baseline: 0})
    expect(reads).toBe(4)
    expect(trace.mock.calls.some((call) => call[1] === "RESTART_DROPPED")).toBe(true)
    expect(started).not.toHaveBeenCalled()
  })

  // `recover` does not know whether the restart reached the service: a restart refused or lost leaves the item's own
  // work, which ends final at the baseline.
  it("observes an item at the baseline and not final; a recording that then reads final at the baseline is unresolved", async () => {
    const {client, ctx, fetch, trace} = setup()
    let reads = 0
    let posts = 0
    fetch.mockImplementation((async (_url: string | URL | Request, init?: RequestInit) => {
      if (init?.method === "POST") { posts += 1; return response(mediaWaiting(0)) }
      reads += 1
      return response(reads <= 2 ? mediaWaiting(0) : {...mediaOk, source})
    }) as typeof globalThis.fetch)
    const result = await (await client.recover(source, {...mediaCtx(ctx), deadline: Date.now() + 1_000}, 0))()
    expect(result).toEqual({ok: false, digest: mediaDigest, reason: "restart_unresolved", baseline: 0})
    expect(posts).toBe(0)
    expect(reads).toBe(3)
    expect(trace.mock.calls.some((call) => call[1] === "RESTART_DROPPED")).toBe(false)
  })

  it("sends the restart again when an unconfirmed observation of a document reads final at the baseline", async () => {
    const {client, ctx, fetch, trace} = setup()
    let reads = 0
    let posts = 0
    const feed = [receipt, ...first, restart, ...completed(6, 7, newUnit)]
    fetch.mockImplementation((async (url: string | URL | Request, init?: RequestInit) => {
      const address = String(url)
      if (address.includes("/v1/changes")) {
        const after = Number(new URL(address).searchParams.get("after_event"))
        const items = feed.filter((entry) => entry.seq > after)
        return page(items, Math.max(after, ...items.map((entry) => entry.seq)))
      }
      if (init?.method === "POST") {
        posts += 1
        return response({...waiting(6), again: {from: 0, event: 6, outcome: "restarted"}})
      }
      reads += 1
      return response(reads === 1 ? waiting(0) : reads === 2 ? {...ok, source} : {...ok, source, epoch: 6})
    }) as typeof globalThis.fetch)
    const result = await (await client.recover(source, {...ctx, deadline: Date.now() + 1_000}, 0))()
    expect(result).toMatchObject({ok: true, baseline: 0, epoch: 6, unit: newUnit})
    expect(posts).toBe(1)
    expect(trace.mock.calls.some((call) => call[1] === "RETRY_RESTART")).toBe(true)
    expect(trace.mock.calls.some((call) => call[1] === "RESTART_DROPPED")).toBe(false)
  })

  it("judges no epoch when the restart sent again is refused for good", async () => {
    const {client, ctx, fetch} = setup()
    let reads = 0
    fetch.mockImplementation((async (_url: string | URL | Request, init?: RequestInit) => {
      if (init?.method === "POST") return response({result: null, errors: [{code: "item_not_found"}]}, 404)
      reads += 1
      return response(reads === 1 ? waiting(0) : {...ok, source})
    }) as typeof globalThis.fetch)
    const result = await (await client.recover(source, {...ctx, deadline: Date.now() + 1_000}, 0))()
    expect(result).toMatchObject({ok: false, reason: "item_not_found"})
    expect(result).not.toHaveProperty("epoch")
  })

  // An again acknowledged `restarted` knows its epoch (6). The limit starts when that epoch's first unit starts: for a
  // describe-only epoch that is the describe step, not the convert unit the epoch reuses without doing work.
  const describing = {seq: 6, change: "started_again", item_id: item, step: "describe"}
  const reusedConvert = [
    {seq: 7, change: "step_started", item_id: item, epoch: 6, unit: newUnit, step: "convert"},
    {seq: 8, change: "converted", item_id: item, epoch: 6},
    {seq: 9, change: "note_written", item_id: item, epoch: 6, note_sha256: mediaNote.sha256},
    {seq: 10, change: "step_finished", item_id: item, epoch: 6, unit: newUnit, step: "convert", outcome: "done"}
  ]
  const describeStart = {seq: 11, change: "step_started", item_id: item, epoch: 6, unit: interrupted, step: "describe"}
  const describeEnd = [
    {seq: 12, change: "description_failed", item_id: item, epoch: 6, step: "describe", reason: skipReason},
    {seq: 13, change: "step_finished", item_id: item, epoch: 6, unit: interrupted, step: "describe", outcome: "failed", reason: skipReason}
  ]
  const restarted = (describeOnly: boolean) => {
    const seen = {itemReads: 0}
    const started = vi.fn(() => ({itemReads: seen.itemReads}))
    const feedAt = (reads: number) => {
      const base = [receipt, ...first]
      if (describeOnly) {
        return reads < 4 ? [...base, describing, ...reusedConvert] : reads < 5 ? [...base, describing, ...reusedConvert, describeStart]
          : [...base, describing, ...reusedConvert, describeStart, ...describeEnd]
      }
      const opened = [...base, restart]
      return reads < 4 ? opened : [...opened, ...completed(6, 7, newUnit)]
    }
    const final = describeOnly ? {...mediaOk, source, epoch: 6} : {...ok, source, epoch: 6}
    const implementation = async (url: string | URL | Request, init?: RequestInit) => {
      const address = String(url)
      if (address.includes("/v1/changes")) {
        const after = Number(new URL(address).searchParams.get("after_event"))
        const items = feedAt(seen.itemReads).filter((entry) => entry.seq > after)
        return page(items, Math.max(after, ...items.map((entry) => entry.seq)))
      }
      const open = describeOnly ? mediaWaiting(6) : waiting(6)
      if (init?.method === "POST") return response({...open, again: {from: 0, event: 6, outcome: "restarted"}})
      seen.itemReads += 1
      if (seen.itemReads === 1) return response(describeOnly ? mediaOk : ok)
      return response(seen.itemReads <= 4 ? open : final)
    }
    return {started, implementation}
  }

  it.each([[false, "convert"], [true, "describe"]] as const)(
    "starts the limit of a restarted again (describe-only %s) at its epoch's first %s unit, not at a reused one", async (describeOnly, _step) => {
    const {client, ctx, fetch} = setup()
    const {started, implementation} = restarted(describeOnly)
    fetch.mockImplementation(implementation as typeof globalThis.fetch)
    const result = await (await client.again({...(describeOnly ? mediaCtx(ctx) : ctx), markWorkStarted: started,
      workStarted: () => started.mock.calls.length > 0}, describeOnly ? "describe" : "full"))()
    expect(result).toMatchObject({ok: true, baseline: 0, epoch: 6})
    expect(started).toHaveBeenCalledOnce()
    // The fourth read of the item is the first poll after the feed holds the start (the describe start, when describe-only).
    expect(started.mock.results[0]!.value).toEqual({itemReads: 4})
  })
})
