import { describe, expect, it } from "vitest"
import { pipelineStderr } from "./PipelineProcess.ts"

// T-144, SPEC-113: the relay passes a line only when it knows every key on it. `names` and `name_quotes` are counters and
// `summary_from` is a code, so the four lines that carry them (the door's two commits, a pass's check and a format-2 note header)
// reach the host's log whole, and a name never does (the pipeline writes counts and codes only).
describe("the relay of the file's names (SPEC-113)", () => {
  const token = "a".repeat(64)
  const operation = "0192f5a47a2b7c3d8e9f0a1b2c3d4e5f"
  const relay = (fn: string, block: string, facts: string) => {
    const relayed: Array<Record<string, unknown>> = []
    const dropped: Array<Record<string, unknown>> = []
    pipelineStderr(token, (_fn, name, fields) => {
      if (name === "RELAY_DROPPED") dropped.push(fields)
      else relayed.push(fields)
    }, new Set())(Buffer.from(`2026-12-15 00:00:00,000 [IMP:8][${fn}][${block}] operation_id=${operation} ${facts}\n`))
    return { relayed, dropped }
  }

  it("keeps RECEIPT_COMMITTED and RESTART_COMMITTED with the count of names kept", () => {
    const receipt = relay("take", "RECEIPT_COMMITTED",
      `sha256=${"b".repeat(64)} item_id=${operation} epoch=0 event=3 outcome=seen_again kind=text promoted=False previous_epoch=0 submission_id=- names=2`)
    expect(receipt.dropped).toEqual([])
    expect(receipt.relayed[0]).toMatchObject({ names: 2, outcome: "seen_again" })
    const restart = relay("take", "RESTART_COMMITTED", `item_id=${operation} baseline=4 epoch=9 names=0`)
    expect(restart.dropped).toEqual([])
    expect(restart.relayed[0]).toMatchObject({ names: 0, baseline: 4, epoch: 9 })
  })

  it("keeps HARNESS_PASS_CHECKED with names, name_quotes and summary_from, and NOTE_HEADER_WRITTEN with summary_from", () => {
    const checked = relay("harness", "HARNESS_PASS_CHECKED",
      "harness_attempt=1 proposed=8 kept=7 dropped=1 quotes=8 quotes_found=7 quotes_normalized=0 quotes_repeated=0 " +
      "evidence_not_quote=0 doc_type_defaulted=0 source_language=- description_language=- names=2 name_quotes=1 summary_from=name")
    expect(checked.dropped).toEqual([])
    expect(checked.relayed[0]).toMatchObject({ names: 2, name_quotes: 1, summary_from: "name" })
    for (const mark of ["text", "name", "none"]) {
      const header = relay("harness", "NOTE_HEADER_WRITTEN",
        `family=harness version=2 summary_points=1 topics=1 outcomes=0 mentions=0 sections=2 anchors=2 gists=0 ranges=3 mentions_typed=0 header_bytes=900 header_lines=40 note_bytes=2000 summary_from=${mark}`)
      expect(header.dropped).toEqual([])
      expect(header.relayed[0]).toMatchObject({ summary_from: mark })
    }
  })

  it("still drops a line whose summary_from is not a code", () => {
    const bad = relay("harness", "NOTE_HEADER_WRITTEN", "family=harness version=2 summary_from=invest/qadam/x.csv")
    expect(bad.relayed).toEqual([])
    expect(bad.dropped).toHaveLength(1)
  })
})
