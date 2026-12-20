import { assert, describe, it } from "@effect/vitest"
import { EventSequenceNumber } from "@livestore/common/schema"
import { Schema } from "effect"
import { occurrences } from "./KwizHistory.ts"
import { VersionInput } from "./KwizReadback.ts"
import { wordHits } from "./KwizWords.ts"
import type { Received } from "./SyncHistory.ts"
import type { SearchRequest } from "./Search.ts"

const a = "sha256:" + "a".repeat(64), b = "sha256:" + "b".repeat(64)
const event = (n: number, name: string, fields: object, time = n): Received => ({
  receivedAt: "2026-01-01T00:00:00Z",
  event: {
    seqNum: EventSequenceNumber.Global.make(n), parentSeqNum: EventSequenceNumber.Global.make(n - 1),
    name: "v1." + name, clientId: "server", sessionId: "test",
    args: { id: "file", at: { device: "server", time, counter: 0 }, client: null, channel: "folder", person: null, ...fields }
  }
})

describe("Reading one saved occurrence", () => {
  it("distinguishes repeated content, observes initial placement and uses the Lake clock", () => {
    const file = { size: 4, modifiedAt: "2026-01-01T00:00:00Z" }
    const result = occurrences([
      event(1, "ObjectCreated", { name: "first" }),
      event(2, "FileVersionStarted", { ...file, contentId: a, operation: "same" }),
      event(3, "FilePlacementStarted", { path: "notes/first", folderId: "folder", operation: "same" }),
      event(4, "FileVersionStarted", { ...file, contentId: b }),
      event(5, "FileVersionStarted", { ...file, contentId: a }, 10),
      event(6, "FileVersionStarted", { ...file, contentId: b }, 6),
      event(7, "FilePlacementStarted", { path: "last", folderId: "folder" })
    ])
    assert.strictEqual(result?.current.version, 5)
    assert.deepEqual(result?.versions.map(v => v.version), [2, 4, 5, 6])
    assert.deepEqual(result?.versions.map(v => v.path), Array(4).fill("notes/first"))
    assert.strictEqual(result?.placement?.path, "last")
  })

  it("does not turn a renamed upload into a path or use the label for later intake", () => {
    const file = { channel: "ui", size: 1, modifiedAt: "2026-01-01T00:00:00Z" }
    const result = occurrences([
      event(1, "ObjectCreated", { name: "source.txt" }),
      event(2, "FileVersionStarted", { ...file, contentId: a }),
      event(3, "ObjectRenamed", { name: "display.txt" }),
      event(4, "FileVersionStarted", { ...file, contentId: b })
    ])
    assert.strictEqual(result?.name, "display.txt")
    assert.strictEqual(result?.current.name, "source.txt")
    assert.strictEqual(result?.current.path, null)
    const accepts = Schema.is(VersionInput)
    for (const version of [0, -1, null, 1.5, "1", 1e20]) assert.isFalse(accepts({ fileId: "a", version }))
    assert.throws(() => Schema.decodeUnknownSync(VersionInput, { onExcessProperty: "error" })({ fileId: "a", contentId: a }))
  })
})

describe("In-memory word search", () => {
  const body = "Мир 🦆 ".repeat(60) + "РяБиНа дерево\n"
  const entries = [{
    contentId: a, sha256: "b".repeat(64), epoch: 2, bytes: Buffer.byteLength(body), bodyStart: 0, body,
    refs: [{ fileId: "prior", current: false, version: 1 }, { fileId: "now", current: true, version: 2 }]
  }]
  const search = (over: Partial<SearchRequest>) => wordHits(entries, {
    query: "рябина", unitsPerNote: 1, versions: "current", limit: 2, filters: {}, ...over
  })
  it("returns UTF-8 slices and separates current holders from historical references", () => {
    const note = search({})[0]!
    assert.deepEqual(note.fileIds, ["now"])
    const unit = note.units[0]!
    const { offset, bytes } = unit.range
    assert.isAbove(offset, 0)
    assert.strictEqual(Buffer.from(body).subarray(offset, offset + bytes).toString(), unit.text)
    assert.include(unit.text, "РяБиНа")
    assert.lengthOf(search({ filters: { fileIds: ["prior"] } }), 0)
    const old = search({ versions: "all", filters: { fileIds: ["prior"] } })[0]!
    assert.deepEqual(old.occurrences, [entries[0]!.refs[0]!])
    assert.deepEqual(old.fileIds, ["now"])
  })
  it("uses literal query words, never FTS syntax or unearned metadata filters", () => {
    for (const query of ['" OR "рябина', 'дерево OR нет', '*', '""', 'body:дерево', 'дер*', 'нет']) {
      assert.lengthOf(search({ query }), 0)
    }
    assert.lengthOf(search({ filters: { contentIds: [b] } }), 0)
    assert.lengthOf(search({ filters: { people: ["Рябина"] } }), 0)
    assert.lengthOf(search({ filters: { kinds: ["media"] } }), 0)
    assert.lengthOf(search({ filters: { kinds: ["text"], contentIds: [a] } }), 1)
  })
})
