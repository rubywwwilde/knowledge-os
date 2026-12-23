import { assert, describe, it } from "@effect/vitest"
import { Schema } from "effect"
import { countLines, lastLine, runningLine } from "./graphRunWords.ts"
import {
  acceptedWords,
  settledWords,
  showsBuiltinAdvice,
  builtinAdvice,
  earlierQuotesLine,
  mergedWords,
  quotesEarlier,
  applyButtonWords,
  chooseWayHint,
  applyOutcomeWords,
  applyPhaseWords,
  applyResultLines,
  backfillLines,
  endpointsLine,
  type Entry,
  groupEntries,
  DecisionDone,
  InboxAnswer,
  kindWords,
  mergeOptions,
  noBackfillLines,
  originWords,
  PreviewAnswer,
  capTooSmall,
  refusalWords,
  releaseLines,
  seenLine,
  unavailableLine
} from "./inboxWords.ts"

const entry = (over: Record<string, unknown>): Entry =>
  ({ entry: "P-0001", kind: "object_type", level: "root", parent: null, name: "Cooperative", definition: "A shared business.", forms: [],
    origin: "model", status: "pending", notes: 1, instances: 2, mergedInto: null, quotes: [], similar: [], ...over }) as Entry

// The shapes of the server's Contract (BUILD-NOTES-server.md), decoded with every field the page reads.
const view = {
  available: true,
  counts: { pending: 2, deferred: 1, accepted: 1, mergedIntoType: 0 },
  entries: [
    { entry: "P-0001", kind: "object_type", level: "root", parent: null, name: "Cooperative", definition: "A shared business.",
      forms: ["cooperative"], origin: "model", status: "pending", notes: 3, instances: 5, mergedInto: null,
      quotes: [{ text: "The cooperative met on Monday." }], similar: [{ key: "organization", name: "Organization", similarity: 0.8, ruleHits: [] }] },
    { entry: "P-0002", kind: "link_type", level: "link", parent: null, name: "supplies", definition: null, forms: [], origin: "code",
      status: "pending", notes: 1, instances: 1, mergedInto: null,
      quotes: [{ text: "Anna supplies the shop.", name: "supplies", endpoints: { from: { name: "Anna", type: "person" }, to: { name: "Shop", type: null } } }],
      similar: null }
  ],
  registry: {
    version: "1.2",
    objectTypes: [{ key: "organization", name: "Organization", parent: null }, { key: "person", name: "Person", parent: null }],
    linkClasses: [{ key: "works_at", name: "works at", domain: ["person"], range: ["organization"] }]
  },
  running: null
}

describe("the Inbox words", () => {
  it("reads the server's view with the fields the page needs", () => {
    const decoded = Schema.decodeUnknownSync(InboxAnswer)(view)
    assert.strictEqual(decoded.entries?.length, 2)
    assert.strictEqual(decoded.running, null)
    assert.strictEqual(endpointsLine(decoded.entries![1]!.quotes![0]!), "Anna → Shop")
  })

  it("reads the unavailable view and ignores a field it doesn't know", () => {
    const decoded = Schema.decodeUnknownSync(InboxAnswer)({ available: false, reason: "graph_not_set_up", later: 1 })
    assert.strictEqual(decoded.available, false)
  })

  it("puts pending entries most notes first, and leaves an entry merged into another entry out", () => {
    const groups = groupEntries([
      entry({ entry: "P-0001", notes: 1 }),
      entry({ entry: "P-0002", notes: 4 }),
      entry({ entry: "P-0003", notes: 4 }),
      entry({ entry: "P-0004", status: "accepted" }),
      entry({ entry: "P-0005", status: "merged", mergedInto: "organization" }),
      entry({ entry: "P-0006", status: "merged", mergedInto: "P-0002" }),
      entry({ entry: "P-0007", status: "deferred" })
    ])
    assert.deepStrictEqual(groups.decide.map((e) => e.entry), ["P-0002", "P-0003", "P-0001"])
    assert.deepStrictEqual(groups.ready.map((e) => e.entry), ["P-0004", "P-0005"])
    assert.deepStrictEqual(groups.later.map((e) => e.entry), ["P-0007"])
  })

  it("puts the entries at zero after the others in each section, the others by notes and these by notes ever", () => {
    const zero = { instances: 0, notes: 0 }
    const groups = groupEntries([
      entry({ entry: "P-0001", ...zero, notesEver: 1, instancesEver: 4 }),
      entry({ entry: "P-0002", ...zero, notesEver: 3, instancesEver: 3 }),
      entry({ entry: "P-0003", ...zero }),
      entry({ entry: "P-0004", notes: 1, instances: 1 }),
      entry({ entry: "P-0005", notes: 2, instances: 2 }),
      entry({ entry: "P-0006", status: "accepted", ...zero, notesEver: 1 }),
      entry({ entry: "P-0007", status: "accepted", notes: 1, instances: 1 }),
      entry({ entry: "P-0008", status: "deferred", ...zero }),
      entry({ entry: "P-0009", status: "deferred", notes: 1, instances: 1 })
    ])
    assert.deepStrictEqual(groups.decide.map((e) => e.entry), ["P-0005", "P-0004", "P-0002", "P-0001", "P-0003"])
    assert.deepStrictEqual(groups.ready.map((e) => e.entry), ["P-0007", "P-0006"])
    assert.deepStrictEqual(groups.later.map((e) => e.entry), ["P-0009", "P-0008"])
  })

  it("says what an entry at zero was seen in earlier, marks its earlier quotes, and says an accepted entry waits for Apply", () => {
    assert.strictEqual(
      seenLine({ instances: 0, notes: 0, notesEver: 2, instancesEver: 5 }),
      "Not seen in the latest reading of any note. Earlier readings saw it 5 times in 2 notes."
    )
    assert.strictEqual(
      seenLine({ instances: 0, notes: 0, notesEver: 1, instancesEver: 1 }),
      "Not seen in the latest reading of any note. Earlier readings saw it 1 time in 1 note."
    )
    assert.strictEqual(seenLine({ instances: 0, notes: 0, notesEver: 0, instancesEver: 0 }), "Not seen in any note so far.")
    assert.strictEqual(seenLine({ instances: 0, notes: 0 }), "Not seen in any note so far.")
    assert.strictEqual(seenLine({ instances: 3, notes: 2, notesEver: 4, instancesEver: 9 }), "Seen 3 times in 2 notes")
    assert.strictEqual(earlierQuotesLine, "From earlier readings; the notes may have changed since:")
    assert.isTrue(quotesEarlier([{ text: "a", earlier: true }]))
    assert.isFalse(quotesEarlier([{ text: "a" }]))
    assert.isFalse(quotesEarlier([]))
    assert.strictEqual(acceptedWords, "Accepted. It appears in your types after Apply.")
    assert.strictEqual(mergedWords("Organization"), "Merged into Organization. Its names are added to that type after Apply.")
    assert.strictEqual(
      builtinAdvice("file"),
      "The app already has the built-in type “file”. Things of this type come from the app itself, not from your notes, so we suggest Reject."
    )
  })

  it("says a settled card's status once, and shows the built-in advice on a pending card only", () => {
    const seen = { instances: 2, notes: 1 }
    assert.deepStrictEqual(settledWords({ status: "accepted", ...seen }, ""), { line: "Seen 2 times in 1 note", after: acceptedWords })
    assert.deepStrictEqual(settledWords({ status: "merged", ...seen }, "Organization"), {
      line: "Seen 2 times in 1 note", after: mergedWords("Organization")
    })
    assert.deepStrictEqual(settledWords({ status: "deferred", ...seen }, ""), { line: "for later · Seen 2 times in 1 note", after: undefined })
    const zero = settledWords({ status: "accepted", instances: 0, notes: 0, notesEver: 1, instancesEver: 2 }, "")
    assert.strictEqual(zero.line, "Not seen in the latest reading of any note. Earlier readings saw it 2 times in 1 note.")
    for (const status of ["accepted", "merged", "deferred"]) {
      assert.isFalse(settledWords({ status, ...seen }, "x").line.toLowerCase().includes(status === "merged" ? "merged into" : "accepted"))
      assert.isFalse(showsBuiltinAdvice({ status, builtin: "file" }))
    }
    assert.isTrue(showsBuiltinAdvice({ status: "pending", builtin: "file" }))
    assert.isFalse(showsBuiltinAdvice({ status: "pending", builtin: null }))
    assert.isFalse(showsBuiltinAdvice({ status: "pending" }))
  })

  it("reads the earlier counts, the built-in name and the earlier mark from the server's view", () => {
    const decoded = Schema.decodeUnknownSync(InboxAnswer)({
      ...view,
      entries: [{ ...view.entries[0], instances: 0, notes: 0, notesEver: 2, instancesEver: 5, builtin: "file", quotes: [{ text: "q", earlier: true }] }]
    })
    const first = decoded.entries![0]!
    assert.deepStrictEqual([first.notesEver, first.instancesEver, first.builtin, first.quotes![0]!.earlier], [2, 5, "file", true])
  })

  it("offers similar types first, then the registry of the entry's kind, then other open entries", () => {
    const decoded = Schema.decodeUnknownSync(InboxAnswer)(view)
    const mine = entry({ entry: "P-0001", similar: [{ key: "person", name: "Person" }, { key: "gone", name: "Gone" }] })
    const others = [mine, entry({ entry: "P-0009", name: "Guild" }), entry({ entry: "P-0010", name: "Verb", kind: "link_type" }),
      entry({ entry: "P-0011", name: "Merged", status: "merged", mergedInto: "person" })]
    const options = mergeOptions(mine, decoded.registry, others, "")
    assert.deepStrictEqual(options.map((o) => [o.target, o.note]), [
      ["person", "similar"], ["organization", undefined], ["P-0009", "in the inbox"]
    ])
    assert.deepStrictEqual(mergeOptions(mine, decoded.registry, others, "org").map((o) => o.target), ["organization"])
    // A link entry takes link classes, not types of things.
    const link = mergeOptions(entry({ entry: "P-0010", kind: "link_type" }), decoded.registry, others, "")
    assert.deepStrictEqual(link.map((o) => o.target), ["works_at"])
  })

  it("leaves out a registry type that comes marked as a system type", () => {
    const registry = { objectTypes: [{ key: "s", name: "System thing", system: true }, { key: "t", name: "Thing" }], linkClasses: [] }
    assert.deepStrictEqual(mergeOptions(entry({}), registry, [], "").map((o) => o.target), ["t"])
  })

  it("says kind, origin and how often an entry was seen", () => {
    assert.strictEqual(kindWords({ kind: "object_type", level: "root", parent: null }), "type of thing")
    assert.strictEqual(kindWords({ kind: "object_type", level: "subtype", parent: "organization" }, "Organization"), "subtype of Organization")
    assert.strictEqual(kindWords({ kind: "link_type", level: "link", parent: null }), "link between things")
    assert.strictEqual(originWords("model"), undefined)
    assert.strictEqual(originWords("pack"), "from a pack")
    assert.strictEqual(originWords("owner"), "added by you")
    assert.strictEqual(originWords("code"), "suggested by the graph itself: an existing link type that no longer fits")
    assert.strictEqual(seenLine({ instances: 1, notes: 1 }), "Seen 1 time in 1 note")
    assert.strictEqual(seenLine({ instances: 5, notes: 3 }), "Seen 5 times in 3 notes")
  })

  it("gives the words of a refusal and the code itself when it has none", () => {
    assert.strictEqual(refusalWords("name_taken"), "A type with this name exists: rename it, or say it is the same as that type.")
    assert.strictEqual(refusalWords("definition_missing"), "Give it a definition.")
    assert.strictEqual(refusalWords("domain_unknown"),
      "The examples don't say yet what this link connects. Decide later, or accept the types it connects first.")
    // A code the decision table lacks goes to the graph run's words, then to one general sentence; the raw code never shows.
    assert.strictEqual(refusalWords("pipeline_not_ready"), "The pipeline isn't ready yet, and the graph reads every note through it.")
    assert.include(refusalWords("no_marker"), "the graph's mark was not found here")
    assert.notInclude(refusalWords("no_marker"), "test Lake")
    assert.strictEqual(refusalWords("something_new"), "The graph did not accept this. Nothing was changed.")
    assert.notInclude(refusalWords("person_declined"), "person_declined")
  })

  it("reads a decision's success that says the count of the open release is stale", () => {
    const done = Schema.decodeUnknownSync(DecisionDone)({ entry: "P-0001", status: "rejected", openRelease: null, summaryStale: true })
    assert.strictEqual(done.summaryStale, true)
    assert.strictEqual(Schema.decodeUnknownSync(DecisionDone)({ entry: "P-0001", status: "accepted", openRelease: 2 }).summaryStale, undefined)
  })

  it("lists each link type the graph made wider once", () => {
    const wide = preview({ release: { number: 1, version: "1.3", widens: 3, entries: [
      { kind: "widen", key: "mentioned_in" }, { kind: "widen", key: "same_as" }, { kind: "widen", key: "mentioned_in" }, { kind: "widen", key: "same_as" }] } })
    assert.deepStrictEqual(releaseLines(wide.release!), ["Link types the graph made wider: mentioned_in, same_as"])
  })

  it("names the other names from a merge by the module's kind, type_alias", () => {
    assert.include(releaseLines(preview().release!).join("|"), "company (for organization)")
    assert.strictEqual(applyOutcomeWords("done_with_refusals"), "Done, some links were not accepted")
    assert.strictEqual(applyPhaseWords("checking"), "Checking what is to be applied")
    assert.strictEqual(unavailableLine("something_new"), "The inbox can't be shown right now.")
    assert.deepStrictEqual(applyResultLines({ costUsd: 0, claimsRefused: 2 }), ["2 links the graph did not accept", "Cost $0.00"])
  })
})

const preview = (over: Record<string, unknown> = {}) => Schema.decodeUnknownSync(PreviewAnswer)({
  available: true, digest: "a".repeat(64), route: "direct",
  release: { number: 1, version: "1.3", objectTypes: 1, linkClasses: 1, widens: 0, aliases: 1, byCode: 0, entries: [
    { kind: "object_type", key: "cooperative", name: "Cooperative" }, { kind: "link_class", key: "supplies", name: "supplies" },
    { kind: "type_alias", key: "organization", alias: "company" }] },
  fill: { contents: 2, objectsNew: 4, objectsUnsure: 0, objectsMatched: 3, links: 6, dates: 0 },
  backfill: { notes: 10, calls: 10, minutes: 3.4, costUsd: 0.42, costFrom: "last_backfill_runs" },
  press: { notes: 4, covers: 3, minutes: 1.2, costUsd: 0.17, costFrom: "last_full_runs" },
  retypePool: 0, nothingToApply: false, ...over
})

describe("the Apply words", () => {
  it("lists what the release adds by name", () => {
    assert.deepStrictEqual(releaseLines(preview().release!), [
      "New types: Cooperative", "New link types: supplies", "Other names from merges: company (for organization)"
    ])
  })

  it("shows way (a) as free, with what the next press reads anyway and what keeps its old reading", () => {
    assert.deepStrictEqual(noBackfillLines(preview()), [
      "Free now.",
      "The next Update graph reads 4 notes again anyway (about $0.17, about 1 minute). Of the 10 notes that need the new types, 3 will be read again then.",
      "7 notes keep their old reading until they change."
    ])
  })

  it("shows way (b) with its calls, price and time, and the cap on the Harness route", () => {
    assert.deepStrictEqual(backfillLines(preview()), [
      "About 10 model calls (more with retries), about $0.42, estimated from this graph's earlier runs, about 3 minutes.",
      "3 of them will be read again by the next Update graph anyway."
    ])
    const harness = backfillLines(preview({ route: "harness", spendCap: 0.5, minLeftUsd: 0.05 }))
    assert.include(harness, "At most $0.50 for this apply.")
    assert.notInclude(harness.join(" "), "The limit")
    // An estimate just under the cap, but above what is left once one pass must still fit, may stop the apply early.
    const near = backfillLines(preview({ route: "harness", spendCap: 0.5, minLeftUsd: 0.1 }))
    assert.include(near, "The limit ($0.50) may stop the apply before all 10 notes are read again.")
    // A cap below the estimate says so too.
    const short = backfillLines(preview({ route: "harness", spendCap: 0.2, minLeftUsd: 0.1 }))
    assert.include(short, "At most $0.20 for this apply.")
    assert.include(short, "The limit ($0.20) may stop the apply before all 10 notes are read again.")
    // A cap below one pass's least reads no note again.
    const none = backfillLines(preview({ route: "harness", spendCap: 0.08, minLeftUsd: 0.1 }))
    assert.include(none, "At most $0.08 for this apply.")
    assert.include(none, "The limit ($0.08) is too small to read any note again.")
    assert.notInclude(none.join(" "), "may stop")
    // A cap under a cent reads plainly.
    const cent = backfillLines(preview({ route: "harness", spendCap: 0.005, minLeftUsd: 0.1 })).join(" ")
    assert.include(cent, "Less than $0.01 for this apply.")
    assert.notInclude(cent, "At most less")
    assert.include(cent, "The limit (less than $0.01) is too small")
  })

  it("tells that no note can be read again when the cap is below the least, and only then", () => {
    assert.isTrue(capTooSmall(preview({ route: "harness", spendCap: 0.08, minLeftUsd: 0.1 })))
    assert.isFalse(capTooSmall(preview({ route: "harness", spendCap: 0.1, minLeftUsd: 0.1 })))
    assert.isFalse(capTooSmall(preview({ route: "harness", spendCap: 0.5, minLeftUsd: 0.1 })))
    assert.isFalse(capTooSmall(preview({ route: "direct", spendCap: 0.08, minLeftUsd: 0.1 })))
    assert.isFalse(capTooSmall(preview({ route: "harness", spendCap: 0.08 })))
    // Estimates of $0.05 and $0.39 under a cap of $0.08: the button names no spend either way.
    assert.strictEqual(applyButtonWords("backfill", preview({ route: "harness", spendCap: 0.08, minLeftUsd: 0.1, backfill: { notes: 5, calls: 5, minutes: 1, costUsd: 0.05 } })), "Apply")
    assert.strictEqual(applyButtonWords("backfill", preview({ route: "harness", spendCap: 0.08, minLeftUsd: 0.1, backfill: { notes: 5, calls: 5, minutes: 1, costUsd: 0.39 } })), "Apply")
    assert.include(refusalWords("cap_too_small"), "too small")
  })

  it("names the cap, not the estimate, on the button when the cap is below the estimate", () => {
    assert.strictEqual(applyButtonWords("backfill", preview({ route: "harness", spendCap: 0.08 })), "Apply and spend at most $0.08")
    assert.strictEqual(applyButtonWords("backfill", preview({ route: "harness", spendCap: 0.5 })), "Apply and spend about $0.42")
    assert.strictEqual(applyButtonWords("backfill", preview({ route: "harness", spendCap: 0.005 })), "Apply and spend less than $0.01")
  })

  it("says the price is unknown when the graph has no earlier run, and still shows calls and minutes", () => {
    const unknown = preview({ backfill: { notes: 2, calls: 2, minutes: 1, costUsd: null, costFrom: "none" } })
    assert.include(backfillLines(unknown)[0], "price unknown: this graph has no earlier run to estimate from")
    assert.include(backfillLines(unknown)[0], "2 model calls")
    assert.strictEqual(applyButtonWords("backfill", unknown), "Apply and spend (price unknown)")
  })

  it("names the price on the confirming button, and has none to press before a way is chosen", () => {
    assert.strictEqual(applyButtonWords(undefined, preview()), "Choose how to apply")
    assert.strictEqual(chooseWayHint, "Choose one of the ways above. Nothing is spent until you confirm.")
    assert.strictEqual(applyButtonWords("no_backfill", preview()), "Apply (free)")
    assert.strictEqual(applyButtonWords("backfill", preview()), "Apply and spend about $0.42")
  })

  it("reads an apply's run as the Contract gives it: the job, the phase, the counts", () => {
    assert.strictEqual(runningLine({ job: "apply", phase: "backfilling", notes: { done: 0, unchanged: 0, skipped: 0, notDone: 0 } }), "Reading notes again")
    const last = { operationId: "x", job: "apply", startedAt: "", finishedAt: "", outcome: "done", exitCode: 0, way: "backfill",
      counts: { release: 2, fillsNew: 4, fillsLinks: 6, backfillsDone: 9, backfillsNotDone: 1, backfillRequests: 11, costUsd: 0.3 } }
    assert.strictEqual(lastLine(last), "Done")
    assert.deepStrictEqual(countLines(last), [
      "Version 2 of your types applied", "Filled from what was read: 4 new objects, 6 links", "9 notes read again, 1 not done", "11 model calls", "Cost $0.30"
    ])
    assert.strictEqual(lastLine({ ...last, outcome: "refused", reason: "preview_stale" }), "Refused: something changed since the prices were shown")
    assert.deepStrictEqual(applyResultLines(undefined, "quota_exhausted"), ["Stopped: the model's account has no credit"])
    assert.deepStrictEqual(applyResultLines(undefined, "allowance_exhausted"),
      ["Stopped: the subscription's allowance for this period is used up; it resets later"])
    assert.deepStrictEqual(applyResultLines(undefined, "provider_refused"), ["Stopped: the model's provider refused"])
    // A code no table has is never shown raw.
    assert.deepStrictEqual(applyResultLines(undefined, "some_new_stop"), ["Stopped: the graph gave a reason this page has no words for"])
  })
})
