import { assert, describe, it } from "@effect/vitest"
import { Schema } from "effect"
import { describeProcessing, enrichAgainTitle, enrichAgainWaiting, enrichAgainWaitingCell, ProcessingAnswer, reasonWords, shownOf } from "./processingWords.ts"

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
    assert.include(row("key_missing").title, "the model's key is not there or cannot be used now; Models says which")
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

  it("tells an item whose draft the time stopped, with no review after it, Ready, with that title", () => {
    const marked = describeProcessing({ ...base, state: "ready", final: true, why: "described_unreviewed" })
    assert.strictEqual(marked.label, "Ready")
    assert.strictEqual(marked.title, "Enriched; the time ran out before the description was reviewed, so it may be incomplete.")
  })

  it("labels a note that isn't enriched in a few words", () => {
    assert.strictEqual(describeProcessing({ ...base, state: "ready_base", final: true, why: "no_eligible_text" }).label, "Not enriched")
  })

  it("distinguishes a stopped conversion worker from automatic retry", () => {
    const unavailable = { ...base, state: "unavailable" as const, why: "pipeline_down" }
    for (const cause of ["model_config_check_failed", "worker_binding", "child_exited"]) {
      const stopped = describeProcessing(unavailable, { state: "down", reason: "conversion_restart_required_" + cause })
      assert.strictEqual(stopped.label, "Conversion stopped")
      assert.include(stopped.title, cause)
      assert.include(stopped.title, "Resume service")
      assert.notInclude(stopped.title, "restart the app")
      assert.notInclude(stopped.title, "by itself")
      assert.include(describeProcessing(unavailable, { state: "down", reason: cause }).title, "by itself")
    }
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

// SPEC-111 AC-3: the labels and the exact tooltips of a row that was not read in full or whose key was refused.
describe("what was not read, and a refused key", () => {
  type Entry = { job: string; reason: string; units: number }
  const text = (units: number): Entry => ({ job: "read_pages", reason: "text_incomplete", units })
  const row = (state: "ready" | "ready_base", why: string | undefined, notRead?: ReadonlyArray<Entry>) =>
    describeProcessing({ ...base, state, final: true, note: true, ...(why === undefined ? {} : { why }), ...(notRead === undefined ? {} : { notRead }) })
  const lossOne = "Text is missing from the note in 1 place."

  it("reads Partly read for a ready note with text left out", () => {
    const got = row("ready", undefined, [text(1)])
    assert.strictEqual(got.label, "Partly read")
    assert.strictEqual(got.tone, "warn")
    assert.strictEqual(got.title, `Converted and enriched. ${lossOne}`)
  })

  it("puts the losses first and counts in the plural", () => {
    const got = row("ready", undefined, [{ job: "read_pages", reason: "model_not_configured", units: 3 }, text(2)])
    assert.strictEqual(got.label, "Partly read")
    assert.strictEqual(
      got.title,
      "Converted and enriched. Text is missing from the note in 2 places. 3 pictures or pages were not read (no page model was set up when the file was converted)."
    )
  })

  it("says a picture beside the page was not read", () => {
    const one = row("ready", undefined, [{ job: "read_pages", reason: "picture_beside", units: 1 }])
    assert.strictEqual(one.label, "Partly read")
    assert.strictEqual(one.title, "Converted and enriched. 1 picture was not read: it is a separate file beside the page.")
    const two = row("ready", undefined, [{ job: "read_pages", reason: "picture_beside", units: 2 }])
    assert.strictEqual(two.title, "Converted and enriched. 2 pictures were not read: they are separate files beside the page.")
  })

  // SPEC-118 part 6.7 (AC-9): the frames of a file that a limit left out are a loss, and say why.
  it("reads Partly read, in the warning tone, for each limit that left frames of a file out (SPEC-118 AC-9)", () => {
    const sentences: ReadonlyArray<readonly [string, string]> = [
      ["frame_limit", "the file has more than 16 pages"],
      ["picture_count_limit", "at most 16 pictures of a file are read"],
      ["frame_bytes_limit", "the file's pages are too large to read together"],
      ["frame_time_limit", "the time for reading the file ran out"],
      // A page model's key that was not there, or not safe, when the file was read is a loss too, not the owner's choice.
      ["key_missing", "the page model's key was not there or could not be used"],
      ["key_file_unsafe", "the file with the page model's key was not an ordinary file of your own that only you can read, so it was not used"],
      ["model_key_refused", "the provider did not accept the page model's key"],
      // The spending limit is said apart from the budget of one file, and names what to do.
      ["harness_budget", "the spending limit was reached: press Retry now on 'pages unread' in Operations when it has room again (under the owner profile, from the next day, UTC)"],
      ["harness_budget_config", "the server's setting for the spending limit is not a number above zero: correct it and start the server again"]
    ]
    for (const [reason, words] of sentences) {
      const got = row("ready", undefined, [{ job: "read_pages", reason, units: 4 }])
      assert.strictEqual(got.label, "Partly read", reason)
      assert.strictEqual(got.tone, "warn", reason)
      assert.strictEqual(got.title, `Converted and enriched. 4 pictures or pages were not read (${words}).`, reason)
      assert.strictEqual(got.notRead, `4 pictures or pages were not read (${words}).`, reason)
    }
    const one = row("ready", undefined, [{ job: "read_pages", reason: "frame_limit", units: 1 }])
    assert.strictEqual(one.title, "Converted and enriched. 1 picture or page was not read (the file has more than 16 pages).")
  })

  it("puts the frame limits' sentences after the other losses and before the rest, and counts model_budget as a loss since SPEC-327", () => {
    const got = row("ready", undefined, [
      { job: "read_pages", reason: "model_budget", units: 2 },
      { job: "read_pages", reason: "frame_time_limit", units: 3 },
      { job: "read_pages", reason: "frame_limit", units: 4 },
      { job: "read_pages", reason: "picture_beside", units: 1 },
      text(1)
    ])
    assert.strictEqual(got.label, "Partly read")
    assert.strictEqual(
      got.title,
      `Converted and enriched. ${lossOne} 1 picture was not read: it is a separate file beside the page. ` +
        "4 pictures or pages were not read (the file has more than 16 pages). " +
        "3 pictures or pages were not read (the time for reading the file ran out). " +
        "2 pictures or pages were not read (the page-reading budget was used up)."
    )
    const alone = row("ready", undefined, [{ job: "read_pages", reason: "model_budget", units: 2 }])
    assert.strictEqual(alone.label, "Partly read")
    assert.strictEqual(alone.tone, "warn")
  })

  // SPEC-327 B2 (test 8): every page reason is "Partly read", an unknown one included, except the owner's choices.
  it("reads Partly read for every page reason but the owner's choices, an unknown one included", () => {
    const kept = ["model_not_configured", "egress_not_allowed", "source_not_authorized", "page_not_authorized",
      "visual_unit_not_authorized", "native_text_repeated", "no_ocr"]
    for (const reason of kept) assert.strictEqual(row("ready", undefined, [{ job: "read_pages", reason, units: 1 }]).label, "Ready", reason)
    for (const reason of ["model_unreachable", "model_timeout", "model_unavailable", "model_refused", "model_budget",
      "model_output_limit", "invalid_page_answer", "model_answer_invalid", "a_reason_nobody_has_named_yet"]) {
      const got = row("ready", undefined, [{ job: "read_pages", reason, units: 2 }])
      assert.strictEqual(got.label, "Partly read", reason)
      assert.strictEqual(got.tone, "warn", reason)
      assert.include(got.title, "2 pictures or pages were not read", reason)
    }
    // another job's entries keep the old rule
    assert.strictEqual(row("ready", undefined, [{ job: "other", reason: "model_unreachable", units: 1 }]).label, "Ready")
  })

  // SPEC-339: the picture a setting kept from the page model is a loss from the day the settings would let the file go there.
  it("reads Partly read and names the button for a picture the settings of today would send to the page model", () => {
    const got = row("ready", undefined, [{ job: "read_pages", reason: "page_model_set_up_since", units: 1 }])
    assert.strictEqual(got.label, "Partly read")
    assert.strictEqual(got.notRead, "1 picture or page was not read (the settings did not let the page model read it when the file was converted; " +
      "now they do: press Retry now on 'pages unread' in Operations).")
    assert.include(row("ready", undefined, [{ job: "read_pages", reason: "page_model_set_up_since", units: 3 }]).notRead, "read them when")
  })

  it("says a picture whose image is not kept and that no model read is a loss", () => {
    const got = row("ready", undefined, [{ job: "read_pages", reason: "image_not_kept", units: 2 }])
    assert.strictEqual(got.label, "Partly read")
    assert.strictEqual(got.notRead, "2 pictures or pages were not read (their images are not kept in the note and no model read them).")
    const one = row("ready", undefined, [{ job: "read_pages", reason: "image_not_kept", units: 1 }])
    assert.strictEqual(one.notRead, "1 picture or page was not read (its image is not kept in the note and no model read it).")
  })

  it("says that no text was recognised for a picture with no text (SPEC-118 AC-5)", () => {
    const got = row("ready", undefined, [{ job: "read_pages", reason: "no_ocr", units: 1 }])
    assert.strictEqual(got.label, "Ready")
    assert.strictEqual(got.title, "Converted and enriched. 1 picture or page was not read (no text was recognised).")
  })

  it("names the picture refusals' own reasons in the row of a picture the route refused as a whole (SPEC-118 AC-10)", () => {
    const words: ReadonlyArray<readonly [string, string]> = [
      ["picture_malformed", "the picture file is damaged"],
      ["picture_limit", "the picture is too large to decode"],
      ["picture_unsupported", "the picture's format is not one Knowledge OS decodes"],
      ["empty_source", "the file is empty"],
      ["source_limit", "the file or the pictures in it are too large. Add a smaller copy, or split it into parts"],
      ["page_limit", "it has too many pages. Split it into parts of up to 600 pages and add them"],
      ["character_limit", "it has too much text for one note. Split it into parts and add them"]
    ]
    for (const [why, sentence] of words) {
      const got = describeProcessing({ ...base, state: "not_read", final: true, why })
      assert.strictEqual(got.label, "Not read", why)
      assert.strictEqual(got.title, `Not read: ${sentence}.`, why)
    }
  })

  it("keeps Ready for units not read that are not a loss, and says so in the tooltip", () => {
    const got = row("ready", undefined, [{ job: "read_pages", reason: "model_not_configured", units: 1 }])
    assert.strictEqual(got.label, "Ready")
    assert.strictEqual(got.tone, "done")
    assert.strictEqual(got.title, "Converted and enriched. 1 picture or page was not read (no page model was set up when the file was converted).")
  })

  it("keeps the capped sentence before the loss", () => {
    const got = row("ready", "described_capped", [text(1)])
    assert.strictEqual(got.label, "Partly read")
    assert.strictEqual(got.title, `Enriched; reviews cut short by the spend cap of USD 0.50. ${lossOne}`)
  })

  it("reads Partly read on a note that is not enriched, its tooltip starting with why", () => {
    const got = row("ready_base", "model_not_configured", [text(1)])
    assert.strictEqual(got.label, "Partly read")
    assert.strictEqual(got.title, `Enrichment is not set up on this server, so it isn't enriched. ${lossOne}`)
  })

  it("reads Key refused for a description the provider refused, with or without a loss", () => {
    const key =
      "Enrichment failed (the model provider did not accept the key). Check the key the models file names for the enrichment jobs. The note without enrichment is shown."
    const plain = row("ready_base", "model_key_refused")
    assert.deepStrictEqual([plain.label, plain.title, plain.tone], ["Key refused", key, "warn"])
    const both = row("ready_base", "model_key_refused", [text(1)])
    assert.deepStrictEqual([both.label, both.title], ["Key refused", `${key} ${lossOne}`])
  })

  it("shows an unknown page reason as the code, and another job's entry in its own form", () => {
    assert.strictEqual(
      row("ready", undefined, [{ job: "read_pages", reason: "x_y", units: 2 }]).title,
      "Converted and enriched. 2 pictures or pages were not read (x_y)."
    )
    assert.strictEqual(
      row("ready", undefined, [{ job: "j", reason: "r", units: 1 }]).title,
      "Converted and enriched. j: 1 not run (r)."
    )
  })

  it("treats a reason named like a built-in property as an unknown code", () => {
    assert.strictEqual(
      row("ready", undefined, [{ job: "read_pages", reason: "constructor", units: 1 }]).title,
      "Converted and enriched. 1 picture or page was not read (constructor)."
    )
  })

  it("changes nothing without notRead, or on another state", () => {
    assert.strictEqual(row("ready", undefined).label, "Ready")
    assert.strictEqual(row("ready", undefined, []).title, "Converted and enriched.")
    const waiting = describeProcessing({ ...base, state: "enriching", running: true, notRead: [text(1)] })
    assert.strictEqual(waiting.label, "Enriching")
  })

  it("drops an entry whose units are not a positive whole number, and reads as without it when none is left", () => {
    const entry = (units: number): Entry => ({ job: "read_pages", reason: "text_incomplete", units })
    for (const units of [0, -1, 1.5, Number.NaN, Number.POSITIVE_INFINITY]) {
      const got = row("ready", undefined, [entry(units)])
      assert.strictEqual(got.label, "Ready", String(units))
      assert.strictEqual(got.title, "Converted and enriched.", String(units))
      assert.isFalse("notRead" in got, String(units))
    }
    const mixed = row("ready", undefined, [entry(0), entry(2), { job: "read_pages", reason: "model_refused", units: 0.5 }])
    assert.strictEqual(mixed.label, "Partly read")
    assert.strictEqual(mixed.title, "Converted and enriched. Text is missing from the note in 2 places.")
  })
})

describe("a file whose last reading failed and whose note stands", () => {
  const row = (extra: object) => describeProcessing({ ...base, state: "ready", final: true, note: true, ...extra })
  const words = "The last reading of the file failed (the converter took too long). The text from before it is kept. Retry now in Operations tries again."
  it("says so in the label, the tooltip and the note's line, before what the note lacks", () => {
    const got = row({ rereadFailed: "docling_timeout" })
    assert.deepStrictEqual([got.label, got.title, got.notRead, got.tone], ["Reread failed", `Converted and enriched. ${words}`, words, "warn"])
    const partly = row({ rereadFailed: "docling_timeout", notRead: [{ job: "read_pages", reason: "model_refused", units: 1 }] })
    assert.strictEqual(partly.label, "Reread failed")
    assert.strictEqual(partly.notRead, `${words} 1 picture or page was not read (the model refused).`)
    assert.strictEqual(row({}).label, "Ready")
  })
  it("says of a new description that failed that it did, and not that the reading had", () => {
    const got = row({ newDescriptionFailed: "docling_timeout" })
    const said = "The file was read again, and its new description failed (the converter took too long). The text and the description from before are kept. Retry now in Operations tries again."
    assert.deepStrictEqual([got.label, got.title, got.notRead, got.tone], ["New description failed", `Converted and enriched. ${said}`, said, "warn"])
  })
  it("says of a renewal that brought no full note that the note from before is kept", () => {
    const got = row({ renewalFailed: "model_answer_invalid" })
    const said = "The last renewal of the file brought no full note (the model's answer was unusable). The note from before is kept. Renew these files in Operations tries again."
    assert.deepStrictEqual([got.label, got.title, got.notRead, got.tone], ["Not renewed", `Converted and enriched. ${said}`, said, "warn"])
    assert.include(row({ renewalFailed: "text_incomplete" }).title, "(some of the text would be missing)")
    assert.include(row({ renewalFailed: "model_unavailable" }).title, "(the model was busy or failing)")
  })
})

describe("pictures that will be read later (SPEC-327 B2.6)", () => {
  const lost = [{ job: "read_pages", reason: "model_unreachable", units: 5 }]
  const row = (extra: object) => describeProcessing({ ...base, state: "ready", final: true, note: true, notRead: lost, ...extra })
  const promise = "It will be read by itself when reading works again."
  it("says so in the tooltip and the note's line while a reading is due, and not otherwise", () => {
    assert.strictEqual(row({ readLater: true }).label, "Partly read")
    assert.isTrue(row({ readLater: true }).title.endsWith(` ${promise}`))
    assert.isTrue(row({ readLater: true }).notRead?.endsWith(` ${promise}`))
    assert.isFalse(row({}).title.includes(promise))
    assert.isFalse("notRead" in row({ readLater: true, notRead: [] }))
  })
  it("says of a file whose description waits for the pictures that its text is ready and what follows, not only that it waits", () => {
    const waiting = (extra: object) => row({ state: "enriching", final: false, readLater: true, ...extra })
    const got = waiting({})
    assert.strictEqual(got.label, "Partly read")
    assert.strictEqual(got.title, "The text is ready. 5 pictures or pages were not read (the model couldn't be reached). " +
      "Pictures will be read by themselves when reading works again. The description follows then, or after the longest wait, by default a day.")
    assert.strictEqual(got.notRead, got.title)
    assert.strictEqual(waiting({ notRead: undefined }).label, "Partly read")
    // Any other wait of a description, and its run, keep their words.
    assert.strictEqual(waiting({ readLater: undefined }).label, "Waiting to enrich")
    assert.strictEqual(waiting({ running: true }).label, "Enriching")
  })
})

describe("the answer's notRead", () => {
  it("decodes with a list of entries, and without one", () => {
    const decode = Schema.decodeUnknownSync(ProcessingAnswer)
    const answer = { contentId: "sha256:x", state: "ready", final: true, note: true }
    assert.deepStrictEqual(decode({ ...answer, notRead: [{ job: "j", reason: "r", units: 3 }] }).notRead, [{ job: "j", reason: "r", units: 3 }])
    assert.strictEqual(decode(answer).notRead, undefined)
  })
})

describe("Enrich again words (SPEC-114)", () => {
  it("explains a past skip without claiming that the model is still absent", () => {
    const shown = describeProcessing({ ...base, state: "ready_base", final: true, note: true, why: "model_not_configured", enrichAgain: true })
    assert.strictEqual(shown.label, "Not enriched")
    assert.include(shown.title, "Enrichment was skipped when this file was processed.")
    assert.include(shown.title, "Enrich again")
  })

  it("explains the missing sections and offers a local reread only when eligible", () => {
    const missing = { ...base, state: "ready_base", final: true, note: true, why: "section_map_unavailable" } as const
    const title = describeProcessing({ ...missing, enrichAgain: true }).title
    assert.include(title, "If the saved note is eligible")
    assert.include(title, "may reread the original locally")
    assert.include(title, "check the cause in Operations before retrying")
    assert.notInclude(describeProcessing(missing).title, "Enrich again")
    assert.notInclude(describeProcessing(missing).title, "section_map_unavailable")
  })

  it("has a tooltip that says what a repeat costs and that it may end the same way", () => {
    const title = enrichAgainTitle({ state: "ready_base", why: "model_timeout" })
    assert.include(title, "reread the original DOCX, PDF or CSV locally")
    assert.notInclude(title, "no new conversion")
    assert.include(title, "up to USD 0.50")
    assert.include(title, "end the same way")
    assert.notInclude(title, "partial description")
  })

  it("adds, for a capped description, that the partial one is replaced by the plain base meanwhile", () => {
    const title = enrichAgainTitle({ state: "ready", why: "described_capped" })
    assert.include(title, "The partial description is replaced by the plain base while the new one runs.")
    assert.include(title, "A repeat that fails leaves the plain base.")
  })

  it("does not promise a plain base for a recording's capped description, which keeps its note", () => {
    const title = enrichAgainTitle({ state: "ready", why: "described_capped", media: true })
    assert.notInclude(title, "plain base")
    assert.notInclude(title, "partial description")
    assert.include(title, "up to USD 0.50")
  })

  it("has words for a day's model budget that ran out, and reads the flag only as true", () => {
    assert.strictEqual(reasonWords("model_budget"), "the day's model budget or the description's time ran out")
    const decode = Schema.decodeUnknownSync(ProcessingAnswer)
    const answer = { contentId: "sha256:x", state: "ready_base", final: true, note: true, why: "model_budget", enrichAgain: true }
    assert.strictEqual(decode(answer).enrichAgain, true)
    const { enrichAgain: _dropped, ...without } = answer
    assert.isUndefined(decode(without).enrichAgain)
  })
})

describe("a version asked to be enriched again that has not started (SPEC-114)", () => {
  it("is queued, with a sentence that says it waits and that the note shown is the current one", () => {
    const shown = describeProcessing({ contentId: "sha256:x", state: "queued", why: "enrich_again_waiting", final: false, note: true }, undefined)
    assert.strictEqual(shown.label, "Queued")
    // The cell gets the short words; the longer sentence, which points at the note below, is the Note panel's alone.
    assert.strictEqual(shown.title, enrichAgainWaitingCell)
    assert.strictEqual(shown.title, "Waiting to be enriched again.")
    assert.notInclude(shown.title, "note below")
    assert.include(enrichAgainWaiting, "The note below is the current one")
  })
})
