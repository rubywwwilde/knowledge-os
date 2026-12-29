// A whole start of a file that brings no note, or no new description for a described one, gives the earlier note back. The feed then shows the
// failed start as it ended, and after it a start of the description alone that carries the earlier note. The host must read both as one consistent history: the failed start as a
// failure, the returned note as the current one. The feed has the shape the module's own test asserts (`test_failed_reread.py`). The files
// are invented.
import { createHash } from "node:crypto"
import { Schema } from "effect"
import { describe, expect, it } from "vitest"
import { Feed, ItemHistory, Snapshot } from "./PipelineResult.ts"

const sha256 = (value: string) => createHash("sha256").update(value).digest("hex")
const digest = sha256("fictional document")
const item = "00000000-0000-7000-8000-000000000001"
const unit = (n: number) => "00000000-0000-7000-8000-" + String(n).padStart(12, "0")
const markdown = `---\nkind: 'pdf'\nsha256: "${digest}"\n---\n\nThe earlier reading.\n`
const note = { markdown, sha256: sha256(markdown) }
const skipped = "model_not_configured"

const carried = (epoch: number, id: number) => [
  { change: "step_started", step: "convert", unit: unit(id), epoch }, { change: "converted", epoch },
  { change: "note_written", epoch, note_sha256: note.sha256 },
  { change: "step_finished", step: "convert", unit: unit(id), epoch, outcome: "done" },
  { change: "step_started", step: "describe", unit: unit(id + 1), epoch },
  { change: "description_skipped", epoch, reason: skipped, step: "describe", unit: unit(id + 1) },
  { change: "step_finished", step: "describe", unit: unit(id + 1), epoch, outcome: "skipped", reason: skipped }
]
const feed = [
  { change: "received" }, ...carried(0, 10),
  { change: "started_again" },                                                           // 9: a person's start
  { change: "step_started", step: "convert", unit: unit(20), epoch: 9 }, { change: "failed", epoch: 9, reason: "docling_timeout" },
  { change: "step_finished", step: "convert", unit: unit(20), epoch: 9, outcome: "failed", reason: "docling_timeout" },
  { change: "started_again", step: "describe", given_back: true }, ...carried(13, 30)    // 13: the note's return
].map((entry, index) => ({ item_id: item, seq: index + 1, ...entry }))
const snapshot = (epoch: number, stages: object, over: object = {}) => Schema.decodeUnknownSync(Snapshot)({
  sha256: digest, item_id: item, kind: "pdf", epoch, final: true, state: "done", stage: "describe", reason: skipped, stages, note, ...over
})
const stands = { convert: { state: "done", method: 1, reread_failed: "docling_timeout" }, describe: { state: "skipped", reason: skipped } }

describe("a note that a failed whole start gave back, in the history of an item", () => {
  it.each([1, 4, 100])("is the current note, in pages of %d", (size) => {
    const history = new ItemHistory(item)
    for (let at = 0; at < feed.length; at += size) {
      const part = feed.slice(at, at + size)
      history.append(Schema.decodeUnknownSync(Feed)({ items: part, next_event: part.at(-1)!.seq, more_items: at + size < feed.length }))
    }
    expect(history.epoch).toBe(13)
    expect(history.verify(snapshot(13, stands), 13)).toEqual({ unit: unit(30), describeUnit: unit(31) })
    // The failed start is not the answer any more, and never had this note.
    expect(() => history.verify(snapshot(9, stands), 9)).toThrow(expect.objectContaining({ reason: "superseded" }))
  })

  it("is the current note too when the new text was read and its description failed", () => {
    const base = sha256("the earlier text"), again = sha256("the new text")
    const read = (epoch: number, id: number, note_sha256: string) => [
      { change: "step_started", step: "convert", unit: unit(id), epoch }, { change: "converted", epoch }, { change: "note_written", epoch, note_sha256 },
      { change: "step_finished", step: "convert", unit: unit(id), epoch, outcome: "done" }, { change: "step_started", step: "describe", unit: unit(id + 1), epoch }
    ]
    const described = (epoch: number, id: number) => [
      ...read(epoch, id, base), { change: "described", epoch, reason: "described", step: "describe" },
      { change: "note_written", epoch, note_sha256: note.sha256, step: "describe" },
      { change: "step_finished", step: "describe", unit: unit(id + 1), epoch, outcome: "done", reason: "described" }
    ]
    const events = [
      { change: "received" }, ...described(0, 10),
      { change: "started_again" }, ...read(10, 20, again), { change: "description_failed", epoch: 10, reason: "model_timeout", step: "describe" },
      { change: "step_finished", step: "describe", unit: unit(21), epoch: 10, outcome: "failed", reason: "model_timeout" },
      { change: "started_again", step: "describe", given_back: true }, ...described(18, 30)
    ].map((entry, index) => ({ item_id: item, seq: index + 1, ...entry }))
    const history = new ItemHistory(item)
    history.append(Schema.decodeUnknownSync(Feed)({ items: events, next_event: events.length, more_items: false }))
    const stages = { convert: { state: "done" }, describe: { state: "done", reason: "described", reread_failed: "model_timeout" } }
    expect(history.verify(snapshot(18, stages, { reason: "described" }), 18)).toEqual({ unit: unit(30), describeUnit: unit(31) })
  })
})
