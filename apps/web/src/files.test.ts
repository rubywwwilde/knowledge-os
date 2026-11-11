import { assert, describe, it } from "@effect/vitest"
import { exactSize, roundSize } from "./files.ts"

describe("a file's size", () => {
  it("is written in the largest unit that keeps it at 1 or more, in powers of 1000", () => {
    assert.strictEqual(roundSize(0), "0 bytes")
    assert.strictEqual(roundSize(1), "1 byte")
    assert.strictEqual(roundSize(999), "999 bytes")
    assert.strictEqual(roundSize(1000), "1 kB")
    assert.strictEqual(roundSize(1_234_567), "1.2 MB")
    assert.strictEqual(roundSize(999_999), "1,000 kB")
    assert.strictEqual(roundSize(4_700_000_000), "4.7 GB")
    assert.strictEqual(roundSize(3e15), "3,000 TB")
  })

  it("is written exactly in bytes", () => {
    assert.strictEqual(exactSize(1_234_567), "1,234,567 bytes")
  })
})
