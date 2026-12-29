import { describe, expect, it } from "vitest"
import { noteEvent, scheduleVerdict } from "./GraphProcessResult.ts"

const facts = { failedReversible: undefined, stopped: undefined, notes: 0, done: 0, notDone: 0, notDoneReasons: {} }

describe("what a scheduled graph run does to the count of failed runs (SPEC-324, Amendment 1, C2)", () => {
  it("resets the count for a run that finished a note, whatever ended it, the time limit included", () => {
    expect(scheduleVerdict({ ...facts, failedReversible: "time_limit", notes: 60, done: 40, notDone: 20 })).toEqual({ kind: "reset" })
    expect(scheduleVerdict({ ...facts, notes: 5, done: 2, notDone: 3, notDoneReasons: { model_unavailable: 3 } })).toEqual({ kind: "reset" })
  })

  it("counts a run that failed with a reversible code and finished nothing, and a run whose started notes all ended model_unavailable", () => {
    expect(scheduleVerdict({ ...facts, failedReversible: "time_limit" })).toEqual({ kind: "count", code: "time_limit" })
    expect(scheduleVerdict({ ...facts, notes: 3, notDone: 3, notDoneReasons: { model_unavailable: 3 } })).toEqual({ kind: "count", code: "model_unavailable" })
  })

  it("leaves the count for a run stopped by the endpoint check before its first note", () => {
    expect(scheduleVerdict({ ...facts, stopped: "model_endpoint_unavailable" })).toEqual({ kind: "leave" })
  })
})

describe("why the graph did not read a note", () => {
  it("keeps the two stops of the Harness that were given as no reason at all: no progress, and replies cut at their limit", () => {
    for (const reason of ["harness_no_progress", "harness_reply_cut"]) {
      expect(noteEvent("NOTE_RUN_FINISHED", { result: "not_done", reason })).toEqual({ result: "not_done", reason })
    }
    expect(noteEvent("NOTE_RUN_FINISHED", { result: "not_done", reason: "some text of a note" })).toEqual({ result: "not_done", reason: "unknown" })
  })
})
