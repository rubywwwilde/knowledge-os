// The words the web app uses for a version's processing: the label in the "Processing" column,
// the tooltip, and the sentence the "Note" panel starts with. They are fixed here (SPEC-050,
// "The closed list of states and the mapping"); the server sends only codes, and a code this table
// doesn't know is shown as the code itself.

import { Schema } from "effect"

export const processingStates = [
  "queued",
  "converting",
  "enriching",
  "ready",
  "ready_base",
  "not_read",
  "not_supported",
  "not_handed_over",
  "not_watched",
  "unavailable"
] as const

export type ProcessingState = typeof processingStates[number]

// What the server answers about one version (POST /processing), decoded from its JSON.
export const ProcessingAnswer = Schema.Struct({
  contentId: Schema.String,
  state: Schema.Literals(processingStates),
  why: Schema.optionalKey(Schema.String),
  running: Schema.optionalKey(Schema.Boolean),
  final: Schema.Boolean,
  note: Schema.Boolean,
  noteSha256: Schema.optionalKey(Schema.String),
  descriptionAttempts: Schema.optionalKey(Schema.Struct({ epoch: Schema.Int, count: Schema.Int })),
  // What the conversion did not read, by job and reason (SPEC-111 W2): no stricter than the server's output.
  notRead: Schema.optionalKey(Schema.Array(Schema.Struct({ job: Schema.String, reason: Schema.String, units: Schema.Number }))),
  // Present (true) while the pictures left out will be read by themselves when reading works again: the page model on this computer and Docling both up (SPEC-327 B2.6).
  readLater: Schema.optionalKey(Schema.Boolean),
  // Present when the last whole start of the file failed, with its reason: its reading, or the new description of what it had read. The text
  // is the one that stood before.
  rereadFailed: Schema.optionalKey(Schema.String),
  newDescriptionFailed: Schema.optionalKey(Schema.String),
  // The same of its last renewal, which the Operations page offers.
  renewalFailed: Schema.optionalKey(Schema.String),
  // Present (true) when the server offers an explicit request from the stored base.
  enrichAgain: Schema.optionalKey(Schema.Boolean),
  // With `enrichAgain` on a capped description of a recording (SPEC-114): the tooltip does not promise a plain base.
  media: Schema.optionalKey(Schema.Boolean)
})

export type Processing = typeof ProcessingAnswer["Type"]

export const AvailabilityAnswer = Schema.Union([
  Schema.Struct({ state: Schema.Literals(["starting", "ready", "stopping"]) }),
  Schema.Struct({ state: Schema.Literal("down"), reason: Schema.optionalKey(Schema.String) })
])

export type Availability = typeof AvailabilityAnswer["Type"]

// A version is terminal by its answer's `final`, not by its state. The store can recheck it
// when a rename or a note for the same bytes makes that answer stale.
export const isFinal = (processing: Processing): boolean => processing.final

// The states of work going on, which the store polls every 2 seconds while the pipeline is ready.
export const isProgress = (state: ProcessingState): boolean =>
  state === "queued" || state === "converting" || state === "enriching"

const reasonTable: Readonly<Record<string, string>> = {
  docling_held: "the converter held the file back at one of its limits or checks",
  docling_failed: "the converter could not read the file",
  docling_timeout: "the converter took too long",
  docling_unavailable: "the converter is not available on this server",
  model_not_configured: "enrichment is not set up on this server",
  not_described: "enrichment is not set up on this server",
  no_eligible_text: "no text to enrich",
  speech_text_not_authorized: "the recording isn't approved for enrichment",
  key_missing: "the model's key is not there or cannot be used now; Models says which",
  key_file_unsafe: "the file with the model's key is not an ordinary file of your own that only you can read, so it is not used",
  model_refused: "the model refused",
  model_key_refused: "the model provider did not accept the key",
  model_allowance: "the subscription's allowance for this period is used up; it resets later",
  description_cap: "the description would pass its spend cap of USD 0.50",
  model_answer_invalid: "the model's answer was unusable",
  model_answer_truncated: "the model's answer was unusable",
  model_timeout: "it took too long",
  media_timeout: "it took too long",
  model_unreachable: "the model couldn't be reached",
  model_budget: "the day's model budget or the description's time ran out",
  empty_source: "the file is empty",
  invalid_text_encoding: "the text's encoding couldn't be read",
  csv_encoding_unsupported: "the table's encoding couldn't be read",
  text_setting_invalid: "the server's setting for old text encodings is invalid",
  csv_setting_invalid: "the server's setting for old text encodings is invalid",
  pandoc_not_configured: "the server has no Pandoc setting for HTML and EPUB",
  pandoc_unavailable: "the configured Pandoc executable could not start",
  pandoc_timeout: "Pandoc took too long",
  pandoc_failed: "Pandoc could not read the document",
  html_malformed: "the HTML document could not be decoded",
  epub_malformed: "the EPUB package could not be read",
  epub_unsafe_archive: "the EPUB package contains an unsafe member or XML declaration",
  epub_archive_limit: "the EPUB package exceeds the archive limits",
  local_document_limit: "the document exceeds the conversion limits",
  local_document_note_invalid: "the saved conversion does not match the original",
  source_not_authorized: "the source is not approved for the model",
  not_docx: "the file is not a Word document",
  docx_encrypted: "the Word document is password-protected",
  docx_legacy_binary: "the document is in the old Word format",
  docx_variant_unsupported: "macro-enabled, template and Strict Word files are not read",
  docx_malformed: "the Word document is damaged",
  docx_archive_limit: "the Word document's package is too large",
  docx_xml_limit: "the Word document's content is larger or deeper than the limits",
  visual_unread: "the document holds only pictures, and none of them could be read",
  pptx_not_presentation: "the file is not a PowerPoint presentation",
  pptx_encrypted: "the presentation is password-protected",
  pptx_legacy_binary: "the presentation is in the old PowerPoint format",
  pptx_strict_unsupported: "presentations saved as Strict Open XML are not read",
  pptx_malformed: "the presentation is damaged",
  pptx_limit: "the presentation is larger than the limits",
  xlsx_not_workbook: "the file is not an Excel workbook",
  xlsx_encrypted: "the workbook is password-protected",
  xlsx_legacy_binary: "the workbook is in the old Excel format",
  xlsx_binary_unsupported: "binary workbooks (.xlsb) are not read",
  xlsx_strict_unsupported: "workbooks saved as Strict Open XML are not read",
  xlsx_malformed: "the workbook is damaged",
  xlsx_limit: "the workbook is larger than the limits",
  csv_not_text: "the file is not text",
  csv_malformed: "the table file is damaged",
  csv_limit: "the table is larger than the limits",
  picture_unsupported: "the picture's format is not one Knowledge OS decodes",
  picture_limit: "the picture is too large to decode",
  picture_malformed: "the picture file is damaged",
  markdown_limit: "the converted note would be larger than the limit",
  unexpected_error: "the converter stopped on an error it does not recognise",
  source_unreadable: "the file could not be read from disk",
  malformed_pdf: "the PDF is damaged",
  encrypted_pdf: "the PDF is encrypted",
  source_limit: "the file or the pictures in it are too large. Add a smaller copy, or split it into parts",
  page_limit: "it has too many pages. Split it into parts of up to 600 pages and add them",
  character_limit: "it has too much text for one note. Split it into parts and add them",
  media_limit: "the file is too large",
  no_audio_stream: "no sound track",
  no_speech: "no speech found",
  source_changed: "the file changed while it was read",
  source_missing: "the original file could not be found",
  section_map_unavailable: "the section data needed for enrichment was unavailable",
  attempts_exhausted: "it failed three times",
  unexpected: "an error in the pipeline",
  dispatch_failed: "the hand-off failed",
  unreadable_blob: "the server couldn't read the file",
  overflow: "too many files were waiting",
  lookup_failed: "the pipeline couldn't be asked",
  upload_names_unread: "the server is still reading its list of uploads",
  not_offered: "the server never offered it, for example after a rename"
}

// A code in words; a code the table doesn't know is the code itself.
export const reasonWords = (code: string | undefined): string =>
  code === undefined ? "no reason given" : (reasonTable[code] ?? code)

export type Tone = "progress" | "done" | "muted" | "warn"

export interface Described {
  readonly label: string
  readonly title: string
  readonly tone: Tone
  // The sentences about what was not read (SPEC-111 W3) and about a last reading that failed, when there are some: the Note panel's line for a ready note.
  readonly notRead?: string
}

// The enrichment ended without a model's answer for these reasons, so "failed", not "skipped".
const enrichmentFailed: ReadonlySet<string> = new Set([
  "model_refused",
  "model_key_refused",
  "model_allowance",
  "description_cap",
  "model_answer_invalid",
  "model_answer_truncated",
  "model_timeout",
  "model_unreachable",
  "model_budget",
  "local_document_note_invalid",
  "attempts_exhausted",
  "unexpected"
])

// One sentence for every version not read because of its kind: the host cannot tell a kind the
// pipeline doesn't read from a kind the name doesn't tell (SPEC-051, U2).
export const unsupportedTitle =
  "Knowledge OS doesn't read this kind of file, or can't tell its kind: it goes by the extension of the file's name, and by the content for a PDF. If it is a kind Knowledge OS reads, give the file a name with its extension (an uploaded file: upload it again under that name)."

const notEnrichedTitle = (why: string | undefined): string => {
  if (why === "not_described" || why === "model_not_configured") return "Enrichment is not set up on this server, so it isn't enriched."
  // The note is complete as converted; enrichment of these kinds is a later step (SPEC-022's phrase).
  if (why === "description_not_built") return "Enrichment of this file type is not built yet; the converted note is complete."
  if (why !== undefined && enrichmentFailed.has(why)) {
    return `Enrichment failed (${reasonWords(why)}). The note without enrichment is shown.`
  }
  return `Not enriched: ${reasonWords(why)}.`
}

// Why a picture or page was not read: a table of its own, not the enrichment's reason words (SPEC-111 W3).
const pageWords: Readonly<Record<string, string>> = {
  model_not_configured: "no page model was set up when the file was converted",
  egress_not_allowed: "the models file does not allow sending it",
  page_not_authorized: "the source is not approved for the page model",
  native_text_repeated: "the model only repeated the page's own text",
  model_budget: "the page-reading budget was used up",
  model_output_limit: "the model's text passed its limit",
  invalid_page_answer: "the model's answer was unusable",
  model_answer_invalid: "the model's answer was unusable",
  model_refused: "the model refused",
  model_timeout: "it took too long",
  model_unreachable: "the model couldn't be reached",
  model_unavailable: "the model was busy or failing",
  key_missing: "the page model's key was not there or could not be used",
  key_file_unsafe: "the file with the page model's key was not an ordinary file of your own that only you can read, so it was not used",
  model_key_refused: "the provider did not accept the page model's key",
  // The person's spending limit, which descriptions share; `model_budget` above is the budget of one file.
  harness_budget: "the spending limit was reached: press Retry now on 'pages unread' in Operations when it has room again (under the owner profile, from the next day, UTC)",
  harness_budget_config: "the server's setting for the spending limit is not a number above zero: correct it and start the server again",
  no_ocr: "no text was recognised",
  image_not_kept: "its image is not kept in the note and no model read it",
  // The pictures of a Word, PowerPoint or Excel file past the number that is read: each has a line of its own in the note.
  picture_count_limit: "at most 16 pictures of a file are read",
  frame_limit: "the file has more than 16 pages",
  frame_bytes_limit: "the file's pages are too large to read together",
  frame_time_limit: "the time for reading the file ran out",
  region_geometry_unsupported: "its place on the page could not be read",
  // SPEC-339: a setting kept it from the page model at the conversion, and the settings of today would not.
  page_model_set_up_since:
    "the settings did not let the page model read it when the file was converted; now they do: press Retry now on 'pages unread' in Operations"
}

// The words of a reason that read in the singular ("its image is") say it in the plural for more than one.
const pageWordsMany: Readonly<Record<string, string>> = {
  image_not_kept: "their images are not kept in the note and no model read them",
  page_model_set_up_since:
    "the settings did not let the page model read them when the file was converted; now they do: press Retry now on 'pages unread' in Operations"
}

type NotRead = NonNullable<Processing["notRead"]>[number]

// A loss is text or a picture that was left out of the note.
// The frames of a file that a limit left out are a loss too (SPEC-118 part 6).
const losses: ReadonlyArray<string> = [
  "text_incomplete",
  "picture_beside",
  "picture_count_limit",
  "frame_limit",
  "frame_bytes_limit",
  "frame_time_limit"
]
// SPEC-327 B2: the reasons that are the owner's choice, or lose nothing, so a note with only these is "Ready". Every other reason of the
// page-reading job is a loss, an unknown one included: the list of what is a loss was closed before, and an unknown reason looked "Ready".
const ownerChoice: ReadonlyArray<string> = [
  "model_not_configured",
  "egress_not_allowed",
  "source_not_authorized",
  "page_not_authorized",
  "visual_unit_not_authorized",
  "native_text_repeated",
  "no_ocr"
]
const isLoss = (entry: NotRead): boolean =>
  losses.includes(entry.reason) || (entry.job === "read_pages" && !ownerChoice.includes(entry.reason))

const sentenceOf = (entry: NotRead): string => {
  const n = entry.units
  if (entry.reason === "text_incomplete") {
    return n === 1
      ? "Text is missing from the note in 1 place."
      : `Text is missing from the note in ${n} places.`
  }
  if (entry.reason === "picture_beside") {
    return n === 1
      ? "1 picture was not read: it is a separate file beside the page."
      : `${n} pictures were not read: they are separate files beside the page.`
  }
  if (entry.job === "read_pages") {
    const table = n !== 1 && Object.hasOwn(pageWordsMany, entry.reason) ? pageWordsMany : pageWords
    const words = Object.hasOwn(table, entry.reason) ? table[entry.reason] : Object.hasOwn(pageWords, entry.reason) ? pageWords[entry.reason] : entry.reason
    return n === 1 ? `1 picture or page was not read (${words}).` : `${n} pictures or pages were not read (${words}).`
  }
  return `${entry.job}: ${n} not run (${entry.reason}).`
}

// One sentence per entry: the losses first (text_incomplete, picture_beside, then the frame limits), then the others in
// the service's order.
const firstLosses: ReadonlyArray<string> = ["text_incomplete", "picture_beside", "frame_limit", "frame_bytes_limit", "frame_time_limit"]
const notReadSentences = (list: Processing["notRead"]): string | undefined => {
  if (list === undefined || list.length === 0) return undefined
  const ordered = [
    ...list.filter((entry) => entry.reason === "text_incomplete"),
    ...list.filter((entry) => entry.reason === "picture_beside"),
    ...list.filter((entry) => entry.reason === "frame_limit"),
    ...list.filter((entry) => entry.reason === "frame_bytes_limit"),
    ...list.filter((entry) => entry.reason === "frame_time_limit"),
    ...list.filter((entry) => !firstLosses.includes(entry.reason))
  ]
  return ordered.map(sentenceOf).join(" ")
}

const readLaterWords = "It will be read by itself when reading works again."

// A renewal reads and describes the file again, so its reason may be of either: what only one of the two tables has, and what each says of
// a file that has no text yet and not of one that would lose it.
const renewalTable: Readonly<Record<string, string>> = {
  model_not_configured: "no model was set up for it",
  model_abstained: "the model found no text where there was one",
  text_incomplete: "some of the text would be missing"
}
const renewalReasonWords = (code: string): string => renewalTable[code] ?? reasonTable[code] ?? pageWords[code] ?? code

// The note stands though the last whole start of the file failed: without this the row would read as if that start had succeeded. After a
// failed reading only the text is sure to be the earlier one: its description may have been made again since.
const lastStartWords = ({ rereadFailed, newDescriptionFailed, renewalFailed }: Processing): readonly [label: string, sentences: string] | undefined =>
  rereadFailed !== undefined
    ? ["Reread failed", `The last reading of the file failed (${reasonWords(rereadFailed)}). The text from before it is kept. Retry now in Operations tries again.`]
    : newDescriptionFailed !== undefined
    ? ["New description failed", `The file was read again, and its new description failed (${reasonWords(newDescriptionFailed)}). ` +
      "The text and the description from before are kept. Retry now in Operations tries again."]
    : renewalFailed !== undefined
    ? ["Not renewed", `The last renewal of the file brought no full note (${renewalReasonWords(renewalFailed)}). The note from before is kept. Renew these files in Operations tries again.`]
    : undefined

/** The sentences for a file whose description waits for its pictures (SPEC-327 B2.6), or undefined for any other. */
const waitingForPictures = (processing: Processing): string | undefined =>
  processing.state !== "enriching" || processing.running === true || processing.readLater !== true ? undefined : [
    "The text is ready.", ...[notReadSentences(countable(processing.notRead))].filter((words) => words !== undefined),
    "Pictures will be read by themselves when reading works again. The description follows then, or after the longest wait, by default a day."
  ].join(" ")

// The answer decodes loosely; a sentence is built only from an entry that counts a whole, positive number of units.
const countable = (list: Processing["notRead"]) => list?.filter((entry) => Number.isInteger(entry.units) && entry.units > 0)

const keyRefusedTitle =
  "Enrichment failed (the model provider did not accept the key). Check the key the models file names for the enrichment jobs. The note without enrichment is shown."

export const describeProcessing = (processing: Processing, pipeline?: Availability): Described => {
  const described = describeState(processing, pipeline)
  const { state, why } = processing
  const waiting = waitingForPictures(processing)
  if (waiting !== undefined) return { label: "Partly read", title: waiting, tone: "warn", notRead: waiting }
  if (state !== "ready" && state !== "ready_base") return described
  const notRead = countable(processing.notRead)
  const listed = notReadSentences(notRead)
  const missing = listed !== undefined && processing.readLater === true ? `${listed} ${readLaterWords}` : listed
  const last = lastStartWords(processing)
  const sentences = last === undefined ? missing : missing === undefined ? last[1] : `${last[1]} ${missing}`
  const partly = notRead?.some(isLoss) === true
  const keyRefused = state === "ready_base" && why === "model_key_refused"
  const title = keyRefused ? keyRefusedTitle : described.title
  return {
    label: keyRefused ? "Key refused" : last !== undefined ? last[0] : partly ? "Partly read" : described.label,
    title: sentences === undefined ? title : `${title} ${sentences}`,
    tone: keyRefused || partly || last !== undefined ? "warn" : described.tone,
    ...(sentences === undefined ? {} : { notRead: sentences })
  }
}

const describeState = (processing: Processing, pipeline?: Availability): Described => {
  const { state, why } = processing
  switch (state) {
    case "not_supported":
      return { label: "Not supported", title: unsupportedTitle, tone: "muted" }
    case "not_watched":
      return {
        label: "Not watched",
        title: "This file isn't in a watched folder now, so it isn't processed.",
        tone: "muted"
      }
    case "unavailable": {
      if (why === "server_behind") {
        return { label: "Waiting for the server", title: "The server hasn't got this version yet.", tone: "warn" }
      }
      if (why === "pipeline_starting") {
        return { label: "Pipeline starting", title: "The pipeline is starting.", tone: "warn" }
      }
      if (why === "pipeline_stopping") {
        return { label: "Pipeline not running", title: "The pipeline is stopping.", tone: "warn" }
      }
      if (why === "pipeline_down") {
        const reason = pipeline?.state === "down" ? pipeline.reason : undefined
        const stopped = "conversion_restart_required_"
        if (reason?.startsWith(stopped)) {
          return {
            label: "Conversion stopped",
            title: `Conversion stopped (${reason.slice(stopped.length)}). Restore the installed worker, matching policy and store, then press Resume service in Operations: it allows one start that checks them again.`,
            tone: "warn"
          }
        }
        if (reason === "disabled") {
          return { label: "Pipeline not running", title: "The pipeline is switched off on this server.", tone: "warn" }
        }
        return {
          label: "Pipeline not running",
          title: `The pipeline isn't running (${reason ?? "no reason given"}). The server starts it again by itself.`,
          tone: "warn"
        }
      }
      if (why === "blob_unreadable") {
        return {
          label: "Can't tell now",
          title: "The server can't read this file's bytes now. Asked again shortly.",
          tone: "warn"
        }
      }
      if (why === "unexpected_state") {
        return {
          label: "Can't tell now",
          title: "The pipeline gave a state Knowledge OS doesn't know. Asked again shortly.",
          tone: "warn"
        }
      }
      return {
        label: "Can't tell now",
        title: `The pipeline didn't answer (${reasonWords(why)}). Asked again shortly.`,
        tone: "warn"
      }
    }
    case "not_handed_over":
      return {
        label: "Not handed over",
        title: why === "not_handed_yet" || why === undefined
          ? "The server hasn't handed this file to the pipeline yet. It tries again when the pipeline next starts."
          : `Not handed to the pipeline (${reasonWords(why)}). The server tries again when the pipeline next starts.`,
        tone: "warn"
      }
    case "queued":
      return {
        label: "Queued",
        title: why === "enrich_again_waiting"
          ? enrichAgainWaitingCell
          : why === "pipeline_intake" || why === "pipeline_queue"
          ? "In the pipeline's queue."
          : "Waiting to be handed to the pipeline.",
        tone: "progress"
      }
    case "converting":
      return { label: "Converting", title: "Converting now.", tone: "progress" }
    case "enriching":
      return processing.running === true
        ? { label: "Enriching", title: "Converted; enriching now.", tone: "progress" }
        : { label: "Waiting to enrich", title: "Converted; waiting to be enriched.", tone: "progress" }
    case "ready":
      return why === "described_capped"
        ? { label: "Ready", title: "Enriched; reviews cut short by the spend cap of USD 0.50.", tone: "done" }
        : why === "described_unreviewed"
          ? { label: "Ready", title: "Enriched; the time ran out before the description was reviewed, so it may be incomplete.", tone: "done" }
        : why === "described_language_remark"
          ? { label: "Ready", title: "Enriched; the description may not be in the file's language.", tone: "done" }
          : { label: "Ready", title: "Converted and enriched.", tone: "done" }
    case "ready_base":
      if (why === "section_map_unavailable" && processing.enrichAgain === true) {
        return { label: "Not enriched", title: "Section data was unavailable. If the saved note is eligible, Enrich again in the Note panel may reread the original locally. If this happens again, check the cause in Operations before retrying.", tone: "muted" }
      }
      if (why === "model_not_configured" && processing.enrichAgain === true) {
        return { label: "Not enriched", title: "Enrichment was skipped when this file was processed. Check the model settings and Operations before using Enrich again in the Note panel.", tone: "muted" }
      }
      return { label: "Not enriched", title: notEnrichedTitle(why), tone: "muted" }
    case "not_read":
      return {
        label: "Not read",
        title: `Not read: ${reasonWords(why)}.`,
        tone: "warn"
      }
  }
}

/** The Note panel's sentence for a version asked to be enriched again that the service has not started on yet (SPEC-114). */
export const enrichAgainWaiting = "Waiting to be enriched again. The note below is the current one until the description starts."

/** The words of the Processing column's cell for the same state: short, as a cell needs. */
export const enrichAgainWaitingCell = "Waiting to be enriched again."

// The tooltip of the "Enrich again" button (SPEC-114, S4). A repeat can cost up to USD 0.50 and end the way it ended. For a capped
// version the partial description is replaced by the plain base while the new one runs, and a repeat that fails leaves the plain base.
export const enrichAgainTitle = (
  processing: { readonly state: string; readonly why?: string | undefined; readonly media?: boolean | undefined }
): string => {
  const reread = processing.state === "ready_base"
    ? " If section data is missing, Knowledge OS may first reread the original DOCX, PDF or CSV locally."
    : ""
  const base = `Describe this file again from its stored base.${reread} A repeat may cost up to USD 0.50 and may end the same way.`
  return processing.state === "ready" && processing.why === "described_capped" && processing.media !== true
    ? `${base} The partial description is replaced by the plain base while the new one runs. A repeat that fails leaves the plain base.`
    : base
}

export const cantTell: Described = {
  label: "Can't tell now",
  title: "The server didn't answer. Asked again shortly.",
  tone: "warn"
}

// What the store knows about one version, as the cell and the panel read it.
export interface Seen {
  readonly processing: Processing | undefined
  readonly pipeline: Availability | undefined
  // The last request failed.
  readonly failed: boolean
}

// What to show: nothing before the first answer, "Can't tell now" for a version that isn't
// terminal while requests fail (a terminal answer is a fact and stays), else the answer's words.
export const shownOf = (seen: Seen): Described | undefined => {
  if (seen.processing === undefined) return seen.failed ? cantTell : undefined
  if (seen.failed && !isFinal(seen.processing)) return cantTell
  return describeProcessing(seen.processing, seen.pipeline)
}
