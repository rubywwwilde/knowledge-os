import { assert, describe, it } from "@effect/vitest"
import { contentAddress, downloadName, exactSize, Repeat, repeatLead, roundSize } from "./files.ts"
import { Schema } from "effect"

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

describe("the question about a repeated upload", () => {
  const candidate = {
    id: "a", name: "a.txt", path: null, gone: false, trashed: false, contentId: "sha256:x", size: 1,
    modifiedAt: "2026-01-01T00:00:00Z", sameContent: true, earlierMatch: false
  }
  const question = (extra: object) => Schema.decodeUnknownSync(Repeat)({
    code: "choice_required", expectedContentId: "sha256:x", more: 0, candidates: [candidate], ...extra
  })
  it("keeps its words when nothing was lost", () => {
    assert.strictEqual(repeatLead(question({})), "The same content is already here.")
    assert.strictEqual(repeatLead(question({ candidates: [{ ...candidate, sameContent: false }] })), "A file of this name has other content.")
  })
  const hint = " If the file still shows that its original could not be found, or that it changed while it was read, press Retry now in Operations."
  it("names the lost original and what to choose, by case", () => {
    assert.strictEqual(repeatLead(question({ originalRestored: true })),
      "The stored original of a.txt was lost. This upload put it back. Choose Keep existing to leave the file as it is." + hint)
    assert.strictEqual(repeatLead(question({ originalRestored: true, candidates: [{ ...candidate, sameContent: false, earlierMatch: true }] })),
      "The stored original of an earlier version of a.txt was lost. This upload put that version back. Choose Keep existing to leave the file as it is.")
    assert.notInclude(repeatLead(question({ originalRestored: true })), "nothing more is needed")
  })
  it("does not offer Keep existing for a file in the trash", () => {
    assert.strictEqual(repeatLead(question({ originalRestored: true, candidates: [{ ...candidate, trashed: true }] })),
      "The stored original of a.txt, which is in the trash, was lost. This upload put it back. The file is in the trash: press Cancel to leave it there." + hint)
    assert.strictEqual(repeatLead(question({ originalRestored: true, candidates: [{ ...candidate, trashed: true, sameContent: false, earlierMatch: true }] })),
      "The stored original of an earlier version of a.txt, which is in the trash, was lost. This upload put that version back. The file is in the trash: press Cancel to leave it there.")
  })
  it("says both when the file in the trash is not what the list shows", () => {
    assert.strictEqual(repeatLead(question({ originalRestored: true, candidates: [{ ...candidate, sameContent: false }] })),
      "These bytes are the current or an earlier version of a file in the trash. Their stored original was lost, and this upload put it back. A file of this name has other content.")
  })
})
