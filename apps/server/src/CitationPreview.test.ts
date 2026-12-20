import { selectedHolder } from "./McpAnswer.ts"
import { assert, describe, it } from "@effect/vitest"
import { Option, Schema } from "effect"
import { CitationInput, references } from "./CitationPreview.ts"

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
