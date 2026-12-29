import { assert, describe, it } from "@effect/vitest"
import { triggerLine, countLines, endedWords, harnessLines, lastLine, outcomeWords, phaseWords, routeLine, runningLine, unavailableWords } from "./graphRunWords.ts"

const finished = (over: Record<string, unknown> = {}) => ({
  operationId: "run-1", startedAt: "2027-02-01T10:00:00.000Z", finishedAt: "2027-02-01T10:01:00.000Z", outcome: "done", exitCode: 0, ...over
}) as Parameters<typeof lastLine>[0]

describe("the words of the graph run", () => {
  it("identifies the source of process updates without labelling an apply or old server", () => {
    assert.strictEqual(triggerLine(finished()), undefined)
    assert.strictEqual(triggerLine(finished({ job: "apply" })), undefined)
    assert.strictEqual(triggerLine(finished({ job: "process", trigger: "manual" })), "Last update: manual")
    assert.strictEqual(triggerLine(finished({ job: "process", phase: "listing", trigger: "scheduled" })), "Current update: scheduled")
    assert.include(endedWords("scheduled_local_required"), "direct local model")
  })

  it("says every reason the button is not offered in words, and an unknown code as itself", () => {
    for (const code of [
      "module_missing", "graph_data_dir_not_absolute", "pipeline_disabled", "pipeline_not_ready", "model_not_configured", "off",
      "key_by_variable", "key_missing", "egress_none", "graph_not_set_up", "already_running", "host_shutdown", "update_in_progress"
    ]) {
      assert.notStrictEqual(unavailableWords(code), code, code)
    }
    assert.strictEqual(unavailableWords("some_new_reason"), "some_new_reason")
    assert.strictEqual(endedWords("some_new_reason"), "some_new_reason")
    assert.strictEqual(phaseWords("another_phase"), "another_phase")
    assert.strictEqual(outcomeWords("another_outcome"), "another_outcome")
  })

  it("sends the set-up states to the same step of the guide, with no word of a test Lake", () => {
    for (const code of ["graph_not_set_up", "no_marker", "store_not_bound", "marker_mismatch"]) {
      const words = code === "graph_not_set_up" ? unavailableWords(code) : endedWords(code)
      assert.include(words, "\"First start\", step 2", code)
      assert.notInclude(words, "test Lake", code)
    }
    assert.include(unavailableWords("graph_not_set_up"), "files already here stay as they are")
    assert.include(endedWords("store_not_bound"), "again")
    assert.include(endedWords("setup_incomplete"), "\"When a stage does not run\"")
  })

  it("says why a run ended, the module's reasons included", () => {
    assert.strictEqual(lastLine(finished({ outcome: "refused", reason: "owner_missing" })), "Refused: no owner is recorded for this graph yet")
    assert.strictEqual(lastLine(finished({ outcome: "refused", reason: "store_in_use", exitCode: 3 })), "Refused: another graph run is using the store")
    assert.include(lastLine(finished({ outcome: "failed", reason: "time_limit" })), "the run took longer than two hours and was stopped; you can press the button to start it again")
    assert.strictEqual(lastLine(finished()), "Done")
  })

  it("separates empty, unchanged and incomplete updates", () => {
    const empty = finished({ counts: { notes: 0, unchanged: 0 } })
    assert.include(countLines(empty), "0 notes considered")
    assert.strictEqual(lastLine(empty), "No notes to update")
    assert.strictEqual(lastLine(finished({ counts: { notes: 3, unchanged: 3 } })), "All notes already up to date")
    assert.strictEqual(lastLine(finished({ counts: { notes: 3, unchanged: 3 }, outcome: "not_done" })), "Graph update incomplete")
    assert.strictEqual(unavailableWords("pipeline_disabled"), "Graph extraction is disabled for this pipeline configuration.")
    const mixed = finished({
      outcome: "not_done", counts: { notes: 5, skipped: 3, deferred: 1, notDone: 1, done: 1, unchanged: 0, claimsRefused: 2 },
      skippedReasons: { not_final: 1, no_note: 1, not_enriched: 1 }, notDoneReasons: { model_not_configured: 1 }
    })
    assert.deepStrictEqual(countLines(mixed), [
      "5 notes considered", "1 note processed", "0 already up to date", "2 skipped", "Of the skipped notes, 1 awaits finalization",
      "1 final note lacks a description", "1 file has no note, so the graph has nothing to read from it; each file's mark in the Library says why",
      "1 failed attempt (no model is set: 1)", "2 claims refused"
    ])
    const missing = finished({ counts: { skipped: 3 }, skippedReasons: { unknown: 3 } })
    assert.include(countLines(missing), "The number of skipped notes awaiting finalization is unknown")
    assert.include(countLines(missing), "Reason unknown for 3 skipped notes")
  })

  it("does not give a run that skipped every note the headline of a run in which a note failed", () => {
    const skipped = (over: Record<string, unknown> = {}) => finished({
      outcome: "not_done", counts: { notes: 3, done: 0, unchanged: 0, skipped: 3, deferred: 2, notDone: 0 }, skippedReasons: { not_final: 2, not_enriched: 1 }, ...over
    })
    assert.strictEqual(lastLine(skipped()), "No note was read: every one was skipped")
    assert.include(countLines(skipped()), "Of the skipped notes, 2 await finalization")
    // A file without a note is skipped as well; a failed note, a note that was read and a stop are each another end.
    assert.strictEqual(lastLine(skipped({ skippedReasons: { not_final: 2, no_note: 1 } })), "No note was read: every one was skipped")
    assert.strictEqual(lastLine(skipped({ counts: { notes: 4, done: 0, unchanged: 0, skipped: 3, notDone: 1 } })), "Graph update incomplete")
    assert.strictEqual(lastLine(skipped({ counts: { notes: 4, done: 1, unchanged: 0, skipped: 3, notDone: 0 } })), "Graph update incomplete")
    assert.strictEqual(lastLine(skipped({ stopped: "model_endpoint_unavailable" })), "Graph update incomplete")
    assert.strictEqual(lastLine(finished({ outcome: "not_done", counts: { notes: 0, skipped: 0 }, stopped: "provider_refused" })), "Graph update incomplete")
  })

  it("does not call a run incomplete for files that have no note, and says how many (T-419)", () => {
    const two = finished({ counts: { notes: 5, done: 1, unchanged: 2, skipped: 2, deferred: 0 }, skippedReasons: { no_note: 2 } })
    assert.strictEqual(lastLine(two), "Done")
    assert.deepStrictEqual(countLines(two), [
      "5 notes considered", "1 note processed", "2 already up to date",
      "2 files have no note, so the graph has nothing to read from them; each file's mark in the Library says why"
    ])   // no "N skipped" and no line on finalization when nothing else was skipped
    assert.strictEqual(lastLine(finished({ counts: { notes: 4, done: 0, unchanged: 2, skipped: 2 }, skippedReasons: { no_note: 2 } })), "All notes already up to date")
    assert.strictEqual(lastLine(finished({ counts: { notes: 1, done: 0, unchanged: 0, skipped: 1 }, skippedReasons: { no_note: 1 } })), "No notes to update")
    assert.strictEqual(lastLine(finished({ counts: { notes: 3, done: 0, unchanged: 1, skipped: 2 }, skippedReasons: { no_note: 1, not_final: 1 } })), "Done")
  })

  it("says how many files are not in a watched folder and what to do, without calling the run incomplete", () => {
    const one = finished({ counts: { notes: 4, done: 1, unchanged: 1, skipped: 2, deferred: 0 }, skippedReasons: { not_watched: 1, no_note: 1 } })
    assert.strictEqual(lastLine(one), "Done")
    assert.deepStrictEqual(countLines(one), [
      "4 notes considered", "1 note processed", "1 already up to date",
      "1 file has no note, so the graph has nothing to read from it; each file's mark in the Library says why",
      "1 file isn't in a watched folder now, so its note was left out; what the graph already has from it stays. " +
        "To have it read again, put the file back or watch its folder"
    ])
    const two = finished({ counts: { notes: 3, done: 0, unchanged: 1, skipped: 2, deferred: 0 }, skippedReasons: { not_watched: 2 } })
    assert.strictEqual(lastLine(two), "All notes already up to date")
    assert.include(countLines(two), "2 files aren't in a watched folder now, so their notes were left out; what the graph already has from them stays. " +
      "To have them read again, put the files back or watch their folders")
    assert.strictEqual(lastLine(finished({ counts: { notes: 1, done: 0, unchanged: 0, skipped: 1 }, skippedReasons: { not_watched: 1 } })), "No notes to update")
    // beside a note that does wait, each is said once
    const mixed = finished({ outcome: "not_done", counts: { notes: 2, done: 0, unchanged: 0, skipped: 2, deferred: 1 }, skippedReasons: { not_watched: 1, not_final: 1 } })
    assert.include(countLines(mixed), "1 skipped")
    assert.notInclude(countLines(mixed).join(" "), "Reason unknown")
  })

  it("reports changed versions separately from notes awaiting finalization", () => {
    const last = finished({
      outcome: "not_done", counts: { notes: 3, skipped: 2, deferred: 1, notDone: 1 },
      skippedReasons: { not_final: 1, version_changed: 1 }, notDoneReasons: { version_changed: 1 }
    })
    assert.deepStrictEqual(countLines(last), [
      "3 notes considered", "2 skipped", "Of the skipped notes, 1 awaits finalization",
      "The file or note version changed before extraction for 1 item",
      "1 failed attempt (the file or note changed during extraction, so its result was withheld: 1)"
    ])
  })

  it("never shows an apply's reason as a raw code", () => {
    assert.strictEqual(lastLine(finished({ job: "apply", outcome: "stopped", reason: "provider_refused" })), "Stopped: the model's provider refused")
    assert.strictEqual(lastLine(finished({ job: "apply", outcome: "stopped", reason: "some_new_reason" })),
      "Stopped: the graph gave a reason this page has no words for")
  })

  it("counts the notes so far, never a total", () => {
    assert.strictEqual(runningLine({ phase: "listing", notes: { done: 0, unchanged: 0, skipped: 0, notDone: 0 } }), "Listing the notes")
    assert.strictEqual(runningLine({ phase: "processing", notes: { done: 5, unchanged: 3, skipped: 1, notDone: 3 } }), "Reading notes: 12 notes so far")
    assert.strictEqual(runningLine({ phase: "processing", notes: { done: 1, unchanged: 0, skipped: 0, notDone: 0 } }), "Reading notes: 1 note so far")
  })

  it("shows the counts of a run, a count it didn't give left out, and the cost unknown when it is", () => {
    const lines = countLines(finished({
      counts: {
        done: 3, unchanged: 2, skipped: 1, notDone: 2, objectsCreated: 5, enriched: 1, claims: 9, refused: 2, assertionsWritten: 7,
        proposals: 2, proposalsNew: 1, costUsd: 0.0123, costUnknown: 1
      },
      countsFrom: "line",
      notDoneReasons: { egress_not_allowed: 2 }
    }))
    assert.deepStrictEqual(lines, [
      "3 notes processed", "2 already up to date", "1 skipped", "2 not done (no rule lets the note go to the model: 2)",
      "5 objects created", "1 known object enriched", "7 links and values accepted, new or already known", "2 refused",
      "7 new assertions", "2 type proposals touched, 1 new", "Cost $0.0123, unknown for 1 call"
    ])
    assert.deepStrictEqual(countLines(finished({ counts: { done: 1 }, countsFrom: "log" })), ["1 note processed", "Cost unknown"])
    assert.deepStrictEqual(countLines(finished()), [])
  })

  describe("the Harness route (SPEC-089, Amendment 1; SPEC-096)", () => {
    const figures = (over: Record<string, unknown> = {}) => ({
      notes: 3, published: 3, passes: 9, drafts: 3, described: 7, unchanged: 2, noOutput: 0, costUsd: 0.00674959, costFrom: "line", refused: {}, ...over
    }) as Parameters<typeof harnessLines>[0]

    it("says the route under the button: direct, or the Harness with its cap", () => {
      assert.strictEqual(routeLine({ route: "direct" }), "Route: direct")
      assert.strictEqual(routeLine({ route: "harness", spendCap: 0.08 }), "Route: Harness, spend cap $0.08")
      assert.strictEqual(routeLine({ route: "harness", spendCap: 1 }), "Route: Harness, spend cap $1.00")
      assert.strictEqual(routeLine({ route: "harness" }), "Route: Harness")
      assert.strictEqual(routeLine({}), undefined)
    })

    it("says the passes over the notes, the cost and where it came from", () => {
      assert.deepStrictEqual(harnessLines(figures()), [
        "9 passes over 3 notes: 3 drafts, 4 reviews changed, 2 unchanged, 0 without output; 3 notes published",
        "Harness cost $0.0067"
      ])
      assert.deepStrictEqual(harnessLines(figures({ notes: 1, published: 1, passes: 1, drafts: 1, described: 1, unchanged: 0, costFrom: "log" })), [
        "1 pass over 1 note: 1 draft, 0 reviews changed, 0 unchanged, 0 without output; 1 note published",
        "Harness cost $0.0067 (from the log)"
      ])
    })

    it("says the Harness refusals in words, and adds the figures to a Harness run's lines only", () => {
      const refused = figures({ notes: 0, published: 0, passes: 0, drafts: 0, described: 0, unchanged: 0, costUsd: 0, refused: { harness_runtime_unavailable: 1 } })
      assert.deepStrictEqual(harnessLines(refused), ["Harness cost $0.0000", "Harness refused: Docker isn't running or doesn't answer: 1"])
      const lines = countLines(finished({ route: "harness", counts: { done: 1 }, countsFrom: "line", harness: figures() }))
      assert.strictEqual(lines.at(-1), "Harness cost $0.0067")
      assert.deepStrictEqual(countLines(finished({ route: "direct", counts: { done: 1 }, countsFrom: "line" })), ["1 note processed"])
    })

    it("has words for every Harness reason, in both tables, and an unknown code as itself", () => {
      for (const code of [
        "harness_not_configured", "harness_key_by_variable", "harness_key_missing", "harness_egress_none", "harness_profile_refused", "spend_cap_invalid",
        "harness_runtime_unavailable", "harness_budget", "harness_route_refused", "harness_material_refused", "harness_sandbox_setup",
        "harness_broker_unavailable", "harness_failed", "schema_failed", "harness_cancelled", "harness_request_limit", "harness_repeat", "harness_input_limit",
        "harness_no_progress", "harness_reply_cut",
        "harness_staged_only", "check_failed", "none_kept", "nothing_kept", "answer_cut", "part_invalid", "harness_key_refused", "model_unavailable"
      ]) {
        assert.notStrictEqual(unavailableWords(code), code, code)
        assert.notStrictEqual(endedWords(code), code, code)
      }
      assert.include(endedWords("harness_repeat"), "repeated the same step, or the same few steps, over and over")
      assert.include(endedWords("harness_no_progress"), "wrote nothing new")
      assert.include(endedWords("harness_reply_cut"), "cut off at their limit")
      assert.strictEqual(endedWords("harness_new_reason"), "harness_new_reason")
    })

    it("names the limit of the run's route in the time-limit words", () => {
      assert.include(endedWords("time_limit"), "two hours")
      assert.include(endedWords("time_limit", "direct"), "two hours")
      assert.include(endedWords("time_limit", "harness"), "four hours")
      assert.include(lastLine(finished({ outcome: "failed", reason: "time_limit", route: "harness" })), "four hours")
      assert.include(lastLine(finished({ outcome: "failed", reason: "time_limit", route: "direct" })), "two hours")
    })

    it("says in words that a refused key stopped the run, and how many notes were not started (SPEC-096 amendment (m), AC-53)", () => {
      const last = finished({
        route: "harness", outcome: "not_done", reason: undefined, stopped: "harness_key_refused",
        counts: { notDone: 1, notStarted: 2 }, notDoneReasons: { harness_key_refused: 1 }
      })
      assert.deepStrictEqual(countLines(last), [
        "1 not done (the model provider did not accept the key: 1)",
        "Stopped early: the model provider did not accept the key; 2 notes not started"
      ])
      assert.deepStrictEqual(countLines(finished({ counts: { notStarted: 1 }, stopped: "allowance_exhausted" })).slice(-1),
        ["Stopped early: the subscription's allowance for this period is used up; it resets later; 1 note not started"])
      assert.deepStrictEqual(countLines(finished({ route: "harness", counts: { done: 1 } })), ["1 note processed"])   // no `stopped`: no line
    })

    it("shows the not-done reasons of a Harness run in words", () => {
      const lines = countLines(finished({ route: "harness", counts: { notDone: 1 }, notDoneReasons: { harness_budget: 1 } }))
      assert.strictEqual(lines[0], "1 not done (the run's spend cap was reached: 1)")
    })
  })

  const stop = (over: Record<string, unknown>) => finished({ job: "process", outcome: "not_done", stopped: "model_endpoint_unavailable", ...over })
  const next = { scheduled: "the schedule tries again unless Operations shows it as stopped", manual: "you can press the button to start it again" }

  it("says a stop at the model server as it was: what happened, the number once, what next (SPEC-324 C3)", () => {
    for (const trigger of ["scheduled", "manual"] as const) {
      const words = (counts: Record<string, number> | undefined) => endedWords("model_endpoint_unavailable", undefined, stop({ trigger, counts }))
      assert.strictEqual(words({ notes: 0, notStarted: 30 }), `the model server did not answer before the first note; 30 notes wait; ${next[trigger]}`)
      assert.strictEqual(words({ notes: 0, notStarted: 1 }), `the model server did not answer before the first note; 1 note waits; ${next[trigger]}`)
      assert.strictEqual(words({ notes: 0, notStarted: 0 }), `the model server did not answer before the first note; no note waits; ${next[trigger]}`)
      assert.strictEqual(words({ notes: 2, notStarted: 30 }), `the model server stopped answering after 2 notes were taken; 30 other notes wait; ${next[trigger]}`)
      assert.strictEqual(words({ notes: 1, notStarted: 1 }), `the model server stopped answering after 1 note was taken; 1 other note waits; ${next[trigger]}`)
      assert.strictEqual(words({ notes: 2, notStarted: 0 }), `the model server stopped answering after 2 notes were taken; no other note waits; ${next[trigger]}`)
      assert.strictEqual(words({ notes: 2 }), `the model server stopped answering after 2 notes were taken; ${next[trigger]}`)   // no number: nothing said of it
      assert.strictEqual(words(undefined), `the model server did not answer before the first note; ${next[trigger]}`)
      // The number is said once: the "not started" line does not say it again, and no sentence promises "by itself" or a time.
      const lines = countLines(stop({ trigger, counts: { notes: 0, notStarted: 30 } })).join(" | ")
      assert.strictEqual(lines.match(/30/g)?.length, 1)
      assert.notInclude(lines, "not started")
      assert.notInclude(lines, "by itself")
      assert.notInclude(lines, "next scheduled time")
    }
    assert.strictEqual(endedWords("model_endpoint_unavailable"), "the model server did not answer")
    // Another stop keeps its "not started".
    assert.include(countLines(finished({ counts: { notStarted: 1 }, stopped: "allowance_exhausted" })).slice(-1)[0]!, "1 note not started")
  })

  it("says the time limit of a graph run on both routes with what next, and keeps an apply's words", () => {
    for (const trigger of ["scheduled", "manual"] as const) {
      for (const [route, hours] of [["direct", "two"], ["harness", "four"]] as const) {
        const line = lastLine(finished({ job: "process", outcome: "failed", reason: "time_limit", trigger, route }))
        assert.strictEqual(line, `Failed: the run took longer than ${hours} hours and was stopped; ${next[trigger]}`)
        assert.notInclude(line, "press again")
      }
    }
    assert.include(lastLine(finished({ job: "apply", outcome: "failed", reason: "time_limit" })), "press again to go on where it stopped")
  })
})
