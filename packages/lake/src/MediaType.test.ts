// What a file's name says of its bytes, and which of those a page shows itself.
import { assert, describe, it } from "@effect/vitest"
import * as MediaType from "./MediaType.ts"

describe("MediaType", () => {
  it("comes from the extension of the last name in a path, whatever its case", () => {
    assert.strictEqual(MediaType.of("archive/2026/Дюна.PDF"), "application/pdf")
    assert.strictEqual(MediaType.of("notes.v2/readme"), MediaType.unknown)
    assert.strictEqual(MediaType.of(".gitignore"), MediaType.unknown)
    assert.strictEqual(MediaType.of("data.unheard-of"), MediaType.unknown)
    // An extension that is a name every object has is unknown like any other.
    assert.strictEqual(MediaType.of("notes.constructor"), MediaType.unknown)
    assert.strictEqual(MediaType.of("notes.__proto__"), MediaType.unknown)
  })

  it("says how a page shows a file, and shows nothing that can run a script as the app", () => {
    assert.strictEqual(MediaType.shown("image/png"), "image")
    assert.strictEqual(MediaType.shown("application/pdf"), "pdf")
    assert.strictEqual(MediaType.shown("audio/mpeg"), "audio")
    assert.strictEqual(MediaType.shown("video/mp4"), "video")
    assert.strictEqual(MediaType.shown("text/markdown"), "text")
    // A page is shown as its source, and a picture that can carry scripts not at all.
    assert.strictEqual(MediaType.shown("text/html"), "text")
    assert.strictEqual(MediaType.shown("image/svg+xml"), undefined)
    assert.strictEqual(MediaType.shown(MediaType.of("contract.docx")), undefined)
    assert.strictEqual(MediaType.shown(MediaType.unknown), undefined)
    // A name of the table's own, such as `constructor`, is no media type.
    assert.strictEqual(MediaType.shown("constructor"), undefined)
  })
})
