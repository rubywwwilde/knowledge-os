import { fragmentFields, originalOffset } from "./CitationTrace.ts"
import { selectedHolder } from "./McpAnswer.ts"
import { assert, describe, it } from "@effect/vitest"
import { Option, Schema } from "effect"
import { CitationInput, Preview, references } from "./CitationPreview.ts"

describe("temporary citation references", () => {
  it("expires at the monotonic boundary even after reads and never survives a new registry", () => {
    let now = 0n
    const registry = references<string>(() => now)
    const key = registry.issue("a")
    now = 899_999_999_999n
    assert.strictEqual(registry.read(key), "a")
    const other = references<string>(() => now)
    assert.isUndefined(other.read(key))
    assert.notStrictEqual(other.issue("a"), key)
    now++
    assert.isUndefined(registry.read(key))
  })
  it("bounds derived references by the original expiry even with later independent issuances", () => {
    let now = 0n
    const registry = references<string>(() => now)
    const key = registry.issue("exact")
    now += 500_000_000_000n
    const other = registry.issue("other")
    const child = registry.derive(key, "context")!
    assert.strictEqual(registry.read(child), "context")
    now += 400_000_000_000n
    assert.isUndefined(registry.read(child))
    assert.isUndefined(registry.derive(key, "another"))
    assert.strictEqual(registry.read(other), "other")
  })
  it("evicts the oldest at capacity without refreshing read entries", () => {
    const registry = references<number>(() => 0n)
    const keys = Array.from({ length: 1024 }, (_, i) => registry.issue(i))
    assert.strictEqual(registry.read(keys[0]!), 0)
    const last = registry.issue(1024)
    assert.isUndefined(registry.read(keys[0]!))
    assert.strictEqual(registry.read(keys[1]!), 1)
    assert.strictEqual(registry.read(last), 1024)
  })
  it("rejects malformed handles, unknown fields and out-of-bounds choices", () => {
    const decode = Schema.decodeUnknownOption(CitationInput)
    const reference = "b".repeat(64)
    assert.isTrue(Option.isSome(decode({ reference, choice: 1 })))
    for (const input of [{ reference: "x" }, { reference, path: "x" }, { reference, choice: 0 }, { reference, choice: 33 }]) {
      assert.isTrue(Option.isNone(decode(input, { onExcessProperty: "error" })))
    }
  })
})

it("never replaces a missing graph holder with a surviving duplicate", () => {
  const p = { fileIds: ["copy", "selected"], n: 1 }
  const facts = [{ n: 1, passage: 1, evidence: { fileId: "selected" } },
    { n: 2, passage: 1, evidence: { fileId: "copy" } }]
  assert.strictEqual(selectedHolder({ facts: [1] }, p, facts), "selected")
  assert.isUndefined(selectedHolder({ facts: [1] }, { ...p, fileIds: ["copy"] }, facts))
  assert.isUndefined(selectedHolder({ facts: [1, 2] }, p, facts))
})

it("compares byte ranges independently of Markdown offsets and never guesses a repeated position", () => {
  const source = "Title 日本語 — Proof"
  const bytes = Buffer.from("🙂 " + source)
  assert.equal(originalOffset(bytes, source, "Proof"), bytes.indexOf("Proof"))
  assert.isUndefined(originalOffset(Buffer.from("echo echo"), "echo echo", "echo"))
  assert.isUndefined(originalOffset(bytes, source, "missing"))
})

it("keeps the selected page region and hashes only delivered bytes", () => {
  const data = Buffer.from("sample").toString("base64")
  const bbox = { left: 10, top: 15.25, right: 23, bottom: 40, pageWidth: 100, pageHeight: 120,
    origin: "top_left", unit: "pt" } as const
  const page = fragmentFields({ kind: "page", number: 8, bbox, data })
  assert.deepInclude(page, { page: 8, top: 15.25, page_width: 100, fragment_bytes: 6 })
  assert.match(String(page.fragment_sha256), /^[0-9a-f]{64}$/)
  assert.notInclude(JSON.stringify(page), data)
  const text = fragmentFields({ kind: "paragraph", paragraph: 1, text: "sample", before: "private", after: "private" })
  assert.strictEqual(text.fragment_sha256, page.fragment_sha256)
  assert.notInclude(JSON.stringify(text), "private")
  const clip = fragmentFields({ kind: "time", data, segment: 1, startMs: 0, endMs: 100,
    mode: "exact", transcriptStartMs: 0, transcriptEndMs: 100, sampleCount: 1600,
    contextReference: "private", contextUnavailable: "private" })
  assert.equal(clip.context_unavailable, "unknown")
  assert.notInclude(JSON.stringify(clip), "private")
})

describe("where a marking lands (SPEC-325)", () => {
  const decode = Schema.decodeUnknownOption(Schema.fromJsonString(Preview))
  const box = { origin: "top_left", unit: "pt", left: 1, top: 2, right: 30, bottom: 12, pageWidth: 100, pageHeight: 100 }
  it("keeps the precision, the line choice and the number of content lines of a landing", () => {
    for (const precision of ["line", "passage", "page"] as const) {
      const got = decode(JSON.stringify({ kind: "page", number: 2, bbox: box, data: "AA==", precision, lineChoice: "unique", contentLines: 3 }))
      assert.isTrue(Option.isSome(got))
      assert.deepInclude(Option.getOrThrow(got), { precision, lineChoice: "unique", contentLines: 3 })
    }
    const paragraphs = decode(JSON.stringify({ kind: "paragraph", paragraph: 2, last: 4, text: "a", before: "", after: "", precision: "passage" }))
    assert.deepInclude(Option.getOrThrow(paragraphs), { last: 4, precision: "passage" })
  })
  it("refuses a precision or a line choice that is not one of the words", () => {
    assert.isTrue(Option.isNone(decode(JSON.stringify({ kind: "text", text: "a", precision: "exact" }))))
    assert.isTrue(Option.isNone(decode(JSON.stringify({ kind: "text", text: "a", lineChoice: "guess" }))))
  })
  it("offers a passage's pages as choices when no page is unique", () => {
    const got = decode(JSON.stringify({ kind: "passage", reason: "ambiguous", lineChoice: "tie", choices: [
      { kind: "page", number: 1, bbox: box }, { kind: "page", number: 2, bbox: box }] }))
    assert.lengthOf(Option.getOrThrow(got).kind === "passage" ? (Option.getOrThrow(got) as { choices?: ReadonlyArray<unknown> }).choices ?? [] : [], 2)
  })
})
