import { assert, describe, it } from "@effect/vitest"
import { describeProcessing, reasonWords, shownOf } from "./processingWords.ts"

const base = { contentId: "sha256:x", final: false, note: false }

describe("the words of a state", () => {
  it("shows an unknown reason code as the code itself", () => {
    assert.strictEqual(reasonWords("something_new"), "something_new")
    assert.strictEqual(reasonWords("malformed_pdf"), "the PDF is damaged")
  })

  it("has words for the four classes under which a file Docling does not take ends without a note", () => {
    assert.strictEqual(reasonWords("docling_held"), "the converter held the file back at one of its limits or checks")
    assert.strictEqual(reasonWords("docling_failed"), "the converter could not read the file")
    assert.strictEqual(reasonWords("docling_timeout"), "the converter took too long")
    assert.strictEqual(reasonWords("docling_unavailable"), "the converter is not available on this server")
  })

  it("labels each way an enrichment ends", () => {
    const row = (why: string) => describeProcessing({ ...base, state: "ready_base", final: true, why })
    assert.strictEqual(row("not_described").title, "Enrichment is not set up on this server, so it isn't enriched.")
    assert.include(row("model_refused").title, "Enrichment failed (the model refused)")
    assert.include(row("model_key_refused").title, "Enrichment failed (the model provider did not accept the key)")
    assert.include(row("model_allowance").title, "the subscription's allowance for this period is used up; it resets later")
    assert.include(row("speech_text_not_authorized").title, "the recording isn't approved for enrichment")
  })

  it("tells an item whose reviews the spend cap cut short Ready, and one the cap stopped before any description Not enriched", () => {
    const capped = describeProcessing({ ...base, state: "ready", final: true, why: "described_capped" })
    assert.strictEqual(capped.label, "Ready")
    assert.strictEqual(capped.title, "Enriched; reviews cut short by the spend cap of USD 0.50.")
    assert.strictEqual(describeProcessing({ ...base, state: "ready", final: true }).title, "Converted and enriched.")
    const failed = describeProcessing({ ...base, state: "ready_base", final: true, why: "description_cap" })
    assert.strictEqual(failed.label, "Not enriched")
    assert.strictEqual(failed.title, "Enrichment failed (the description would pass its spend cap of USD 0.50). The note without enrichment is shown.")
  })

  it("tells an item whose description may not be in the file's language Ready, with that title", () => {
    const marked = describeProcessing({ ...base, state: "ready", final: true, why: "described_language_remark" })
    assert.strictEqual(marked.label, "Ready")
    assert.strictEqual(marked.title, "Enriched; the description may not be in the file's language.")
    assert.strictEqual(marked.tone, "done")
  })

  it("labels a note that isn't enriched in a few words", () => {
    assert.strictEqual(describeProcessing({ ...base, state: "ready_base", final: true, why: "no_eligible_text" }).label, "Not enriched")
  })

  it("names the pipeline's reason when it is down", () => {
    const shown = describeProcessing({ ...base, state: "unavailable", why: "pipeline_down" }, { state: "down", reason: "startup_timeout" })
    assert.strictEqual(shown.label, "Pipeline not running")
    assert.include(shown.title, "startup_timeout")
  })

  it("tells a version that isn't terminal \"Can't tell now\" when requests fail, and leaves a terminal one", () => {
    const failed = { pipeline: undefined, failed: true }
    assert.strictEqual(shownOf({ ...failed, processing: { ...base, state: "queued" } })?.label, "Can't tell now")
    assert.strictEqual(shownOf({ ...failed, processing: { ...base, state: "ready", final: true } })?.label, "Ready")
  })

  it("tells a file the server can't read, and a state it doesn't know, \"Can't tell now\"", () => {
    const unreadable = describeProcessing({ ...base, state: "unavailable", why: "blob_unreadable" })
    assert.strictEqual(unreadable.label, "Can't tell now")
    assert.strictEqual(unreadable.title, "The server can't read this file's bytes now. Asked again shortly.")
    const unknown = describeProcessing({ ...base, state: "unavailable", why: "unexpected_state" })
    assert.strictEqual(unknown.label, "Can't tell now")
    assert.strictEqual(unknown.title, "The pipeline gave a state Knowledge OS doesn't know. Asked again shortly.")
  })

  it("keeps a final answer through failed requests, by its `final`", () => {
    const failed = { pipeline: undefined, failed: true }
    assert.strictEqual(shownOf({ ...failed, processing: { ...base, state: "not_watched", why: "not_watched" } })?.label, "Can't tell now")
  })

  it("gives every version not read because of its kind one label and one sentence", () => {
    const sentence = "Knowledge OS doesn't read this kind of file, or can't tell its kind: it goes by the extension of the file's name, and by the content for a PDF. If it is a kind Knowledge OS reads, give the file a name with its extension (an uploaded file: upload it again under that name)."
    for (const why of ["not_a_candidate", "unsupported_source", "unsupported_format"]) {
      const shown = describeProcessing({ ...base, state: "not_supported", final: true, why })
      assert.strictEqual(shown.label, "Not supported")
      assert.strictEqual(shown.title, sentence)
    }
  })

  it("says \"Not watched\" for a file that isn't in a watched folder now", () => {
    const shown = describeProcessing({ ...base, state: "not_watched", why: "not_watched" })
    assert.strictEqual(shown.label, "Not watched")
    assert.strictEqual(shown.title, "This file isn't in a watched folder now, so it isn't processed.")
  })

  it("says the pipeline is switched off, not that the server starts it again, when it is disabled", () => {
    const shown = describeProcessing({ ...base, state: "unavailable", why: "pipeline_down" }, { state: "down", reason: "disabled" })
    assert.strictEqual(shown.label, "Pipeline not running")
    assert.strictEqual(shown.title, "The pipeline is switched off on this server.")
  })

  it("gives a retryable failure's reason in words, and an unknown reason as the code", () => {
    const known = describeProcessing({ ...base, state: "unavailable", why: "upload_names_unread" })
    assert.strictEqual(known.label, "Can't tell now")
    assert.strictEqual(
      known.title,
      "The pipeline didn't answer (the server is still reading its list of uploads). Asked again shortly."
    )
    assert.include(describeProcessing({ ...base, state: "unavailable", why: "something_new" }).title, "(something_new)")
  })
})
