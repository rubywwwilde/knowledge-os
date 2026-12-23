// SPEC-338 part 1: a note describes a recording when its own header says so. Every text is invented.
import { assert, describe, it } from "@effect/vitest"
import { describesRecording } from "./Speakers.ts"

const note = (header: string, body = "## Transcript\n\nHello.\n") => `---\n${header}\n---\n\n${body}`

describe("describesRecording", () => {
  it("is true for a recording that has a description, and for no other note", () => {
    assert.isTrue(describesRecording(note("kind: media\nenrich_format_version: 2")))
    assert.isFalse(describesRecording(note("kind: media\nduration_ms: 1000")))
    assert.isFalse(describesRecording(note("kind: pdf\nenrich_format_version: 2")))
    assert.isFalse(describesRecording(note("kind: pdf", "kind: media\nenrich_format_version: 2\n")))
    assert.isFalse(describesRecording("kind: media\nenrich_format_version: 2\n"))
  })
})
