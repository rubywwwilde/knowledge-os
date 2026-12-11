import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { describe, expect, it } from "vitest"
import { verifyNote } from "./PipelineResult.ts"

// SPEC-097 part 7 (AC-8): a note whose header says `enrich_format_version: 2` is a Harness note, as version 1 is. The saved note
// is an invented one made by the module's base generator (`scenarios/spec097_base_generator.py`), not by the writer.
const markdown = readFileSync(new URL("./fixtures/harness-format2.md", import.meta.url), "utf8")
const noteOf = (text: string) => ({markdown: text, sha256: createHash("sha256").update(text).digest("hex")})
const digest = "a".repeat(64)
const done = {state: "done", reason: "described", model: "invented-model"} as const

describe("a format-2 Harness note", () => {
  it("passes verifyNote with the kind and digest checks of format 1", () => {
    const verified = verifyNote(noteOf(markdown), digest, "text", done)
    expect(verified.markdown).toBe(markdown)
    expect(verified.bodySha256).toBe(createHash("sha256").update(markdown.slice(markdown.indexOf("\n---\n\n") + 6)).digest("hex"))
  })

  it("is still refused for the wrong kind, the wrong source digest, an undone description and an unknown version", () => {
    expect(() => verifyNote(noteOf(markdown), digest, "pdf", done)).toThrow(expect.objectContaining({reason: "invalid_note_header"}))
    expect(() => verifyNote(noteOf(markdown), "b".repeat(64), "text", done)).toThrow(expect.objectContaining({reason: "source_digest_mismatch"}))
    expect(() => verifyNote(noteOf(markdown), digest, "text", {state: "failed", reason: "model_unreachable"}))
      .toThrow(expect.objectContaining({reason: "invalid_note_header"}))
    const three = markdown.replace("enrich_format_version: 2", "enrich_format_version: 3")
    expect(() => verifyNote(noteOf(three), digest, "text", done)).toThrow(expect.objectContaining({reason: "invalid_note_header"}))
  })
})
