import { assert, describe, it } from "@effect/vitest"
import { contentAddress, downloadName, exactSize, roundSize } from "./files.ts"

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

describe("a file's download", () => {
  it("is at the address of its content", () => {
    assert.strictEqual(contentAddress(`sha256:${"ab".repeat(32)}`), `/content/sha256%3A${"ab".repeat(32)}`)
  })

  it("asks for the bytes under the file's media type to show them in the page", () => {
    assert.strictEqual(contentAddress("sha256:ab", "image/png"), "/content/sha256%3Aab?type=image%2Fpng")
  })

  it("gets the file's own name from its path, exactly, whatever the object is called", () => {
    const finder = "Ёжик в тумане.md".normalize("NFD")
    assert.strictEqual(downloadName(`notes/ideas/${finder}`, "Hedgehog"), finder)
    assert.strictEqual(downloadName("readme.md", ""), "readme.md")
  })

  it("gets the object's name when the file was never in a folder", () => {
    assert.strictEqual(downloadName(null, "scan.pdf"), "scan.pdf")
  })
})
