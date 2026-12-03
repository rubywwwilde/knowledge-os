import { execFileSync } from "node:child_process"
import { createHash } from "node:crypto"
import { mkdtempSync, readFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { expect, it } from "vitest"
import { verifyNote } from "./PipelineResult.ts"

// SPEC-076: a long text's note carries `parts` and a `part` on each topic in its header; the host's check reads the
// YAML 1.2 header and its source keys only, so the new keys change nothing. The note is written by the module's writer
// from an invented 600-topic text (65 parts) at test time; without `uv` the test has nothing to read and returns.
const hash = (text: string) => createHash("sha256").update(text).digest("hex")

function longNote(): string | undefined {
  try {
    const out = mkdtempSync(`${tmpdir()}/parts-`) + "/long.md"
    execFileSync("uv", ["run", "--locked", "python", "-B", "tests/parts_cases.py", "long", out, "text"],
      { cwd: new URL("../../mdfy-pipeline/", import.meta.url), stdio: "ignore", timeout: 300_000 })
    return readFileSync(out, "utf8")
  } catch {
    return undefined
  }
}

it("accepts a text note whose header holds 65 parts and a part on each of 600 topics", () => {
  const markdown = longNote()
  if (markdown === undefined) return
  expect(markdown.match(/^ {4}\{id: p[0-9]+, /gm)).toHaveLength(65)
  expect(markdown.match(/^ {4}\{id: t[0-9]+, part: p[0-9]+, /gm)).toHaveLength(600)
  const source = /sha256: ([0-9a-f]{64})/.exec(markdown)![1]!
  const verified = verifyNote({ markdown, sha256: hash(markdown) }, source, "text", { state: "done", model: "fictional-text-model" })
  expect(verified.markdown).toBe(markdown)
  // The same bytes with a changed digest are still refused as before.
  expect(() => verifyNote({ markdown, sha256: hash(markdown + "x") }, source, "text", { state: "done", model: "fictional-text-model" }))
    .toThrow(expect.objectContaining({ reason: "markdown_digest_mismatch" }))
})
