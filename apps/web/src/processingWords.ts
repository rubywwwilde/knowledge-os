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
  noteSha256: Schema.optionalKey(Schema.String)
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
  model_refused: "the model refused",
  model_key_refused: "the model provider did not accept the key",
  model_allowance: "the subscription's allowance for this period is used up; it resets later",
  description_cap: "the description would pass its spend cap of USD 0.50",
  model_answer_invalid: "the model's answer was unusable",
  model_answer_truncated: "the model's answer was unusable",
  model_timeout: "it took too long",
  media_timeout: "it took too long",
  model_unreachable: "the model couldn't be reached",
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
  source_limit: "the file is too large",
  page_limit: "the file is too large",
  character_limit: "the file is too large",
  media_limit: "the file is too large",
  no_audio_stream: "no sound track",
  no_speech: "no speech found",
  source_changed: "the file changed while it was read",
  source_missing: "the file changed while it was read",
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

export const describeProcessing = (processing: Processing, pipeline?: Availability): Described => {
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
        title: why === "pipeline_intake" || why === "pipeline_queue"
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
        : why === "described_language_remark"
          ? { label: "Ready", title: "Enriched; the description may not be in the file's language.", tone: "done" }
          : { label: "Ready", title: "Converted and enriched.", tone: "done" }
    case "ready_base":
      return { label: "Not enriched", title: notEnrichedTitle(why), tone: "muted" }
    case "not_read":
      return {
        label: "Not read",
        title: `Not read: ${reasonWords(why)}.`,
        tone: "warn"
      }
  }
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
