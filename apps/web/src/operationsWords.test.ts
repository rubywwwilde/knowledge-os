import { assert, describe, it } from "@effect/vitest"
import { readFileSync } from "node:fs"
import { beforePress, couldNotBeRead, noPressHelps, operationsShapeOk, pressAnswer, readOperationsAnswer, toChange, unavailableForThisRead, unreadLines, unreadWords, updateWords } from "./operationsWords.ts"

// The owner's class is a list in the server's table; every code in it must tell the person what to change.
const ownerCodes = (): ReadonlyArray<string> => {
  const text = readFileSync(new URL("../../server/src/FailureClasses.ts", import.meta.url), "utf8")
  const body = /const owner = \[([\s\S]*?)\] as const/u.exec(text)?.[1] ?? ""
  return [...body.matchAll(/"([a-z_]+)"/gu)].map((match) => match[1]!)
}

describe("what to change", () => {
  it("is said for every code of the owner's class", () => {
    const codes = ownerCodes()
    assert.isAbove(codes.length, 40)
    for (const code of codes) assert.isString(toChange[code], `no words for ${code}`)
  })

  it("sends the person whose spending limit is used up to the server's setting of it, not to Models", () => {
    for (const code of ["model_budget", "harness_budget"]) {
      assert.include(toChange[code], "MEMORY_OS_DSH_PILOT_CAP_USD", code)
      assert.notInclude(toChange[code], "in Models", code)
    }
  })

  it("says why a local reread was refused, by the check of the group, and offers no press that would only start other files", () => {
    const page = readFileSync(new URL("./workspaceHealth.tsx", import.meta.url), "utf8")
    assert.include(page, 'group.state === "skipped" || noPressHelps.has(group.check ?? "") ? toChange[group.check ?? ""]')
    assert.match(page, /<Show when=\{!noPressHelps\.has\(group\.check \?\? ""\)\}><Button [^\n]*>Retry now<\/Button><\/Show>/u)
    assert.deepEqual([...noPressHelps].sort(), ["page_model_text_would_be_lost", "text_would_be_lost"])
    assert.include(toChange["page_model_text_would_be_lost"], "would lose the text a page model read from its pictures or pages")
    assert.include(toChange["text_would_be_lost"], "would leave out some of its text")
    for (const code of noPressHelps) {
      assert.match(toChange[code] ?? "", /^Not enriched: .* The note is unchanged\.$/u)
      assert.notInclude(toChange[code], "Retry now")
    }
  })

  it("names only controls and places that exist in the page", () => {
    const page = readFileSync(new URL("./workspaceHealth.tsx", import.meta.url), "utf8")
    const models = readFileSync(new URL("./modelsPage.tsx", import.meta.url), "utf8")
    const buttons = new Set([...page.matchAll(/>([A-Z][A-Za-z ]+)<\/[Bb]utton>/gu)].map((match) => match[1]!.trim()))
    assert.include([...buttons], "Retry now")
    for (const [code, words] of Object.entries(toChange)) {
      if (code.includes("_")) assert.notInclude(words, code, code)         // a sentence, never only the code
      for (const press of words.matchAll(/press ([A-Z][a-z]+(?: [a-z]+)?)/gu)) {
        if (press[1] === "the button") continue
        assert.isTrue(buttons.has(press[1]!), `${code} says to press ${press[1]}, which is no button of the page`)
      }
      if (/in Models|open Models/u.test(words)) assert.include(models, "<h1 class=\"kos-title\">Models</h1>", code)
    }
  })

  // SPEC-339, AC-3
  it("says the price of a press for the group of unread pictures and for no other", () => {
    assert.deepEqual(Object.keys(beforePress), ["pages_unread"])
    for (const part of ["at most 500 files", "up to 16 pictures of each", "describes the file again", "A cloud model bills for both; no figure is known before", "A PDF, web page or e-book with more pictures, or any file with one the model could not read, stays here",
      "What a cloud model reads or describes counts toward the spending limit, when one is set", "counts as USD 0.02", "A model on this computer costs nothing"]) {
      assert.include(beforePress["pages_unread"], part)
    }
    const page = readFileSync(new URL("./workspaceHealth.tsx", import.meta.url), "utf8")
    assert.include(page, "beforePress[group.reason]")
  })

  it("reads the operations answer tolerantly: a changed shape is not drawn", () => {
    const good = { groups: [{ stage: "describe", state: "held", reason: "docker_unavailable", class: "dependency", count: 2 }],
      services: { pipeline: { stopped: false }, search: { stopped: true, code: "child_exited" } }, dependencies: [{ dependency: "container_runtime", state: "down" }],
      unread: [] }
    assert.isTrue(operationsShapeOk(good))
    // A group whose number is not known is `null`; a missing number is refused (SPEC-324 C3, test 24).
    assert.isTrue(operationsShapeOk({ ...good, groups: [{ ...good.groups[0], count: null }] }))
    assert.isFalse(operationsShapeOk({ ...good, groups: [{ stage: "graph", state: "failed", reason: "time_limit", class: "dependency" }] }))
    // `unread` must be there and well formed: an answer without it cannot be told from one where everything was read.
    assert.isFalse(operationsShapeOk({ ...good, unread: undefined }))
    assert.isFalse(operationsShapeOk({ ...good, unread: [{ part: "search" }] }))
    assert.isFalse(operationsShapeOk({ ...good, unread: [{ part: "nothing_known", reason: "x" }] }))
    assert.isTrue(operationsShapeOk({ ...good, unread: [{ part: "search", reason: "status_timeout" }] }))
    assert.isTrue(operationsShapeOk({ ...good, dependencies: undefined }))
    assert.isFalse(operationsShapeOk({ ...good, groups: [{ stage: "describe" }] }))
    assert.isFalse(operationsShapeOk({ ...good, services: { pipeline: { stopped: "no" } } }))
    assert.isFalse(operationsShapeOk(null))
    assert.isFalse(operationsShapeOk({ groups: {}, services: {} }))
  })

  it("says why there is no status, so that the panel can show it outside the status", () => {
    assert.deepEqual(readOperationsAnswer(200, { groups: {}, services: {} }), { problem: unavailableForThisRead })
    assert.deepEqual(readOperationsAnswer(200, { groups: [], services: {} }), { problem: unavailableForThisRead })   // no `unread`: a refused shape on the first load
    assert.deepEqual(readOperationsAnswer(undefined, undefined), { problem: couldNotBeRead })                       // no answer from the server
    assert.deepEqual(readOperationsAnswer(503, {}), { problem: couldNotBeRead })
    const good = { groups: [], services: {}, unread: [] }
    assert.deepEqual(readOperationsAnswer(200, good), { ops: good })
  })

  it("keeps the answer to a press, refused or accepted, in words", () => {
    const say = (code: string) => code.replace(/_/g, " ")
    assert.strictEqual(pressAnswer(false, { reason: "busy" }, say), "Refused \u00b7 busy")
    assert.strictEqual(pressAnswer(true, { outcome: "nothing_to_retry", units: 0 }, say), "nothing to retry \u00b7 0 unit(s)")
    assert.strictEqual(pressAnswer(true, { outcome: "queued", units: 2 }, say), "queued \u00b7 2 unit(s)")
    // The files that the press found and that could not be started are said too: "nothing to retry" alone would be untrue.
    assert.strictEqual(pressAnswer(true, { outcome: "nothing_to_retry", units: 0, refused: 3 }, say),
      "Nothing was started. 3 file(s) were not started: a model or its key is not there or cannot be used now (Models says which), the spending limit is reached, or one press takes no more.")
    assert.strictEqual(pressAnswer(true, { outcome: "queued", units: 2, refused: 1 }, say),
      "queued \u00b7 2 unit(s) \u00b7 1 file(s) were not started: a model or its key is not there or cannot be used now (Models says which), the spending limit is reached, or one press takes no more.")
  })

  it("sends the person whose key was refused to Models and promises no time: a key outside a file needs a restart", () => {
    for (const code of ["model_key_refused", "harness_key_refused"]) {
      assert.match(toChange[code]!, /Models says where it is kept and what to do after you replace it\. Then press Retry now\.$/u, code)
    }
  })

  it("says one true sentence for a key file that is not used, whatever is wrong with it", () => {
    const rule = "it must be an ordinary file, not a link, that belongs to you and that only you can read (chmod 600)."
    assert.include(toChange["key_file_unsafe"]!, rule)
    for (const [file, code] of [["graphRunWords.ts", "key_file_unsafe"], ["../../server/src/EnrichAgain.ts", "The key's file is not used"], ["models.ts", "unusableKeyFile"]]) {
      const text = readFileSync(new URL(file!.startsWith(".") ? file! : `./${file}`, import.meta.url), "utf8")
      assert.include(text, code!)
      assert.notMatch(text, /[Oo]thers can(?: read)?/u)
    }
  })

  it("says what a list that could not be read started: nothing, or what was found (SPEC-324 C3, test 23)", () => {
    const say = (code: string) => code.replace(/_/g, " ")
    const files = [{ part: "files" }]
    assert.strictEqual(pressAnswer(true, { outcome: "not_read", units: null, unread: files }, say),
      "Nothing was started. The list of files could not be read to its end.")
    assert.strictEqual(pressAnswer(true, { outcome: "queued", units: 3, unread: files }, say),
      "queued \u00b7 3 unit(s) \u00b7 The list of files could not be read to its end.")
  })

  it("has a sentence for every part, each one line", () => {
    assert.deepEqual(Object.keys(unreadWords).sort(), ["files", "pipeline_groups", "search", "update"])
    assert.deepEqual(unreadLines([{ part: "search" }, { part: "update" }]), [
      "The state of search could not be read.", "What the updater recorded could not be read in full."])
    assert.deepEqual(unreadLines([]), [])
  })

  it("says the update is not known only when the journal could not be read", () => {
    const say = (code: string | null) => code === null ? "" : code.replace(/_/g, " ")
    assert.strictEqual(updateWords({ known: false, state: null }, say), "not set up")
    assert.strictEqual(updateWords({ known: true, state: null, journalUnreadable: true }, say), "not known")
    assert.strictEqual(updateWords({ known: true, state: null, journalUnreadable: false }, say), "none yet")   // no journal, a damaged status file
    assert.strictEqual(updateWords({ known: true, state: "applied", journalUnreadable: false }, say), "applied")
  })
})
