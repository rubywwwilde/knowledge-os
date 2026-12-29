import { createHash } from "node:crypto"
import { Schema } from "effect"
import { parseDocument } from "yaml"
import { SpeechHeaderFields, validateSpeechBody } from "./PipelineSpeech.ts"

export const Digest = Schema.String.check(Schema.isPattern(/^[0-9a-f]{64}$/))
export const FragmentMetadataDigest = Schema.String.check(Schema.isPattern(/^sha256:[0-9a-f]{64}$/))
export const Uuid = Schema.String.check(Schema.isPattern(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/))
export const Operation = Schema.String.check(Schema.isPattern(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/))
const Counter = Schema.Int.check(Schema.isGreaterThanOrEqualTo(0), Schema.isLessThanOrEqualTo(Number.MAX_SAFE_INTEGER))
export const Sequence = Schema.Int.check(Schema.isGreaterThanOrEqualTo(1), Schema.isLessThanOrEqualTo(Number.MAX_SAFE_INTEGER))
const IsDigest = Schema.is(Digest)
/** A kind the service registered: the format converters add kinds (image, docx, ...), so it is a name, not a closed set. */
export const KindName = Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,31}$/))
// The kinds of an item the host knows: the three routes and the formats the filename rules register.
const formatKinds = ["image", "docx", "pptx", "xlsx", "csv", "html", "epub"] as const
const knownKinds = ["pdf", "text", "media", ...formatKinds] as const
const KnownKind = Schema.Literals(knownKinds)
export type ItemKind = typeof KnownKind.Type
/** Whether the host can check a note of this kind: an item of any other name has no reader here to verify it. */
export const isKnownKind = (kind: string): kind is ItemKind => (knownKinds as ReadonlyArray<string>).includes(kind)
/** The kinds whose description is not built yet (`description_not_built`); a picture's has no eligible text. */
const undescribedKinds = new Set<string>(["docx", "pptx", "xlsx", "csv"])

export const Receipt = Schema.Struct({item_id: Uuid, epoch: Counter, kind: Schema.Literals([...knownKinds, "unknown"]), event: Sequence})
export type Receipt = typeof Receipt.Type

const modelName = Schema.String.check(Schema.isPattern(/^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$/))
const pages = Schema.Struct({
  text: Counter, mixed: Counter, scan: Counter, blank: Counter, unread: Counter, model_read: Counter, visual_unread: Counter
})
const stage = {
  state: Schema.Literals(["waiting", "done", "failed", "unsupported", "skipped"]),
  // When the stage ended, on the service's clock: reconciliation compares it with the worker's `started_at`.
  at: Schema.optionalKey(Schema.String),
  reason: Schema.optionalKey(Schema.String),
  model: Schema.optionalKey(modelName),
  // The note stands, and this step of the last whole start of the file, which was to replace it, ended for this reason.
  reread_failed: Schema.optionalKey(Schema.String),
  renewal_failed: Schema.optionalKey(Schema.String)      // the same of a renewal, which no person asked of this file
}

export const FragmentMetadata = Schema.Struct({ version: Schema.Int, sha256: FragmentMetadataDigest, json: Schema.String })
export type FragmentMetadata = typeof FragmentMetadata.Type

export const PublisherStatus = Schema.Struct({
  publisher_id: Schema.optionalKey(Uuid),
  capabilities: Schema.optionalKey(Schema.Struct({
    ordered_publication: Schema.optionalKey(Schema.Boolean),
    fragment_metadata_versions: Schema.optionalKey(Schema.Array(Schema.Int))
  }))
})

const note = Schema.Struct({
  markdown: Schema.String,
  sha256: Digest,
  fragment_metadata: Schema.optionalKey(FragmentMetadata)
})

export const Snapshot = Schema.Struct({
  sha256: Digest,
  item_id: Schema.NullOr(Uuid),
  epoch: Counter,
  publisher_id: Schema.optionalKey(Uuid),
  publication_seq: Schema.optionalKey(Sequence),
  kind: Schema.NullOr(KindName),
  source: Schema.optionalKey(Schema.NullOr(Schema.String)),
  final: Schema.Boolean,
  state: Schema.Literals(["waiting", "done", "failed"]),
  stage: Schema.Literals(["convert", "describe"]),
  reason: Schema.String,
  // The service's worker: `step` and `item` name the unit that runs, when one does.
  workers: Schema.optionalKey(Schema.Array(Schema.Struct({
    state: Schema.String,
    item: Schema.optionalKey(Schema.String),
    unit: Schema.optionalKey(Schema.String),
    step: Schema.optionalKey(Schema.Literals(["convert", "describe"]))
  }))),
  stages: Schema.Struct({
    // `jobs_not_run` (SPEC-111 W1) is any JSON value here: the view keeps its well-formed entries, so a malformed or
    // oversized value never makes a row, a hand-off read or a submit fail.
    convert: Schema.Struct({...stage, pages: Schema.optionalKey(pages), jobs_not_run: Schema.optionalKey(Schema.Unknown)}),
    describe: Schema.Struct(stage)
  }),
  note: Schema.NullOr(note),
  // The note a start of the whole file is to replace: the worker keeps it until there is another.
  previous_note: Schema.optionalKey(Schema.Struct({epoch: Counter, note: Schema.Struct({markdown: Schema.String, sha256: Digest})})),
  // `note` is the new text of a renewal that waits for its description: until it has one, `previous_note` is the file's note.
  renewing: Schema.optionalKey(Schema.Boolean),
  submission: Schema.optionalKey(Schema.Struct({
    sha256: Digest,
    outcome: Schema.Literals(["queued", "accepted", "seen_again"]),
    id: Schema.optionalKey(Uuid),
    receipt: Schema.optionalKey(Receipt)
  })),
  again: Schema.optionalKey(Schema.Struct({
    from: Counter,
    outcome: Schema.Literals(["queued", "restarted"]),
    event: Schema.optionalKey(Sequence),
    step: Schema.optionalKey(Schema.Literals(["full", "describe"]))
  }))
})
export type Snapshot = typeof Snapshot.Type

const event = Schema.Struct({
  seq: Sequence,
  item_id: Uuid,
  change: Schema.Literals([
    "received", "submitted_again", "started_again", "step_started", "converted",
    "note_written", "failed", "unsupported", "skipped", "step_finished", "described", "description_skipped", "description_failed"
  ]),
  epoch: Schema.optionalKey(Counter),
  unit: Schema.optionalKey(Uuid),
  step: Schema.optionalKey(Schema.Literals(["convert", "describe"])),
  outcome: Schema.optionalKey(Schema.Literals(["done", "failed", "unsupported", "skipped"])),
  reason: Schema.optionalKey(Schema.String),
  note_sha256: Schema.optionalKey(Digest)
})
type DoorEvent = typeof event.Type

export const Feed = Schema.Struct({
  items: Schema.Array(event),
  next_event: Counter,
  more_items: Schema.Boolean
})
type Feed = typeof Feed.Type

export const SearchFeed = Schema.Struct({
  ...Feed.fields,
  items: Schema.Array(Schema.Union([event, Schema.Struct({
    seq: Sequence, item_id: Uuid, change: Schema.Literal("fragment_metadata_written"),
    epoch: Counter, note_sha256: Digest, fragment_metadata_sha256: FragmentMetadataDigest
  })]))
})

const header = Schema.Union([
  Schema.Struct({kind: Schema.Literal("pdf"), sha256: Digest}),
  ...formatKinds.map((kind) => Schema.Struct({kind: Schema.Literal(kind), sha256: Digest})),
  Schema.Struct({
    kind: Schema.Literal("media"), sha256: Digest, enriched_by: Schema.optionalKey(modelName),
    doc_type: Schema.optionalKey(Schema.String), topic: Schema.optionalKey(Schema.String), summary: Schema.optionalKey(Schema.String),
    tags: Schema.optionalKey(Schema.Array(Schema.String)), people: Schema.optionalKey(Schema.Array(Schema.String)),
    organizations: Schema.optionalKey(Schema.Array(Schema.String)), places: Schema.optionalKey(Schema.Array(Schema.String)),
    ...SpeechHeaderFields
  }),
  Schema.Struct({
    kind: Schema.Literal("text"), media_type: Schema.Literal("text/plain"), sha256: Digest,
    size_bytes: Counter, converter: Schema.Literal("utf8"), enriched_by: Schema.optionalKey(modelName)
  })
])

/** Errors at this boundary carry known codes only. Never forward an HTTP message to logs. */
export class PipelineFailure extends Schema.TaggedError<PipelineFailure, { readonly brand: unique symbol }>()("PipelineFailure", {
  reason: Schema.String,
  status: Schema.UndefinedOr(Schema.Int)
}) {
  static withReason(reason: string, status?: number) {
    return new PipelineFailure({reason, status})
  }
}

const serviceReasons = new Set([
  "host_not_allowed", "origin_not_allowed", "unauthorized", "door_busy", "queue_full",
  "unknown_endpoint", "method_not_allowed", "unsupported_media_type", "request_too_large",
  "usage", "path_too_long", "invalid_ref", "invalid_wait", "invalid_cursor", "invalid_limit",
  "path_not_absolute", "not_found", "unreadable", "not_a_file", "symlink", "inside_instance",
  "changed_during_read", "changed_since_submitted", "item_not_found", "submission_not_found", "stopping", "unexpected",
  "source_changed", "source_missing", "source_unreadable", "source_limit", "unsupported_format",
  "comparison_result_invalid",
  "empty_source", "invalid_text_encoding", "markdown_limit", "source_frontmatter_unclosed", "page_limit", "character_limit", "no_text", "malformed_pdf", "encrypted_pdf",
  "unexpected_error", "visual_unread", "model_unreachable", "model_timeout", "model_refused", "model_key_refused",
  "model_answer_invalid", "model_answer_truncated", "model_response_limit", "model_budget", "model_allowance", "description_cap", "model_not_configured",
  "page_not_authorized", "source_not_authorized", "no_eligible_text", "section_map_invalid", "section_map_limit", "section_map_unavailable",
  "media_not_configured", "media_dependency_unavailable", "media_probe_failed", "unsupported_media", "media_timeline_invalid",
  "media_decode_failed", "media_recognition_failed", "media_timeout", "media_limit", "no_audio_stream", "no_speech",
  "speech_text_not_authorized", "speech_authorization_invalid", "speech_recipient_mismatch", "speech_redirect_refused",
  // The classes under which a file Docling does not take ends without a note (SPEC-081 amendment 10, part 7).
  "docling_held", "docling_failed", "docling_timeout", "docling_unavailable",
  // Returned by the module, and named here so that they keep their names in the host's outcome (SPEC-021).
  "invalid_model_config", "invalid_language", "step_not_supported", "epoch_not_final", "base_unavailable",
  "attempts_exhausted", "model_request_invalid",
  // The reasons of the five formats and of an item no converter reads (SPEC-022; the module's `host_vocabulary.json`).
  "unsupported_source", "description_not_built",
  "picture_unsupported", "picture_limit", "picture_malformed",
  "not_docx", "docx_encrypted", "docx_legacy_binary", "docx_variant_unsupported", "docx_malformed",
  "docx_archive_limit", "docx_xml_limit",
  "pptx_not_presentation", "pptx_encrypted", "pptx_legacy_binary", "pptx_strict_unsupported", "pptx_malformed",
  "pptx_limit",
  "xlsx_not_workbook", "xlsx_encrypted", "xlsx_legacy_binary", "xlsx_binary_unsupported", "xlsx_strict_unsupported",
  "xlsx_malformed", "xlsx_limit",
  "csv_not_text", "csv_encoding_unsupported", "csv_malformed", "csv_limit", "csv_setting_invalid",
  "image_reading_invalid", "picture_decorative", "docx_note_invalid", "pptx_note_invalid", "xlsx_note_invalid",
  "csv_note_invalid", "text_setting_invalid",
  "pandoc_not_configured", "pandoc_unavailable", "pandoc_timeout", "pandoc_failed",
  "html_malformed", "epub_malformed", "epub_unsafe_archive", "epub_archive_limit",
  "local_document_limit", "local_document_note_invalid",
  // The reasons of the models file and of a job that did not run (SPEC-064; the module's `host_vocabulary.json`).
  "config_file_unsafe", "config_unreadable", "config_unparsable", "unknown_key", "field_missing",
  "field_type_invalid", "config_version_unsupported", "layer_invalid", "provider_name_invalid",
  "protocol_unsupported", "locality_invalid", "field_not_for_protocol", "endpoint_invalid", "key_literal_refused",
  "key_reference_invalid", "job_unknown", "job_not_built", "use_entry_invalid", "language_invalid",
  "request_param_reserved", "request_param_unknown", "request_param_invalid", "egress_rule_invalid",
  "local_provider_not_loopback", "proxy_without_forwards_to", "forwards_to_invalid", "key_on_local_provider",
  "customer_layer_cloud", "job_provider_unknown", "job_protocol_mismatch", "job_must_be_local",
  "fallback_crosses_locality", "fallback_not_built", "same_as_invalid",
  "job_without_egress", "legacy_variable_with_file", "override_invalid", "override_provider_unknown", "key_missing",
  "key_file_unsafe", "egress_not_allowed", "off",
  "config_file_too_large", "config_file_missing", "job_layer_not_allowed", "search_rule_invalid", "override_provider_mismatch",
  "answer_cap_invalid", "job_retired", "cloud_forbidden", "model_unavailable"
])

export function serviceReason(reason: string | undefined): string {
  if (!reason || !serviceReasons.has(reason)) {
    throw PipelineFailure.withReason("invalid_response")
  }
  return reason
}

function descriptionSkipped(reason: string | undefined) {
  return reason === "no_eligible_text" || reason === "description_not_built" || reason === "model_not_configured" || reason === "section_map_unavailable" ||
    reason === "speech_text_not_authorized" || reason === "egress_not_allowed"
}

export function checkedSnapshot(snapshot: Snapshot, digest: string, itemId?: string): Snapshot {
  if (snapshot.sha256 !== digest) {
    throw PipelineFailure.withReason("source_digest_mismatch")
  }
  if (itemId && snapshot.item_id !== itemId) {
    throw PipelineFailure.withReason("item_identity_mismatch")
  }
  const {convert, describe} = snapshot.stages
  if (snapshot.item_id === null) {
    if (snapshot.kind !== null || snapshot.epoch !== 0 || snapshot.final || convert.state !== "waiting") {
      throw PipelineFailure.withReason("invalid_response")
    }
  } else if (!snapshot.kind) {
    throw PipelineFailure.withReason("invalid_response")
  }
  if (convert.pages) {
    const {text, mixed, scan, blank, unread, model_read, visual_unread} = convert.pages
    if (snapshot.kind !== "pdf" || convert.state === "waiting" || text + mixed + scan + blank + unread > 2_000 ||
        model_read + visual_unread !== mixed + scan) {
      throw PipelineFailure.withReason("invalid_response")
    }
  }
  if (snapshot.kind === "text" && (convert.model !== undefined ||
      (describe.state !== "done" && describe.model !== undefined))) {
    throw PipelineFailure.withReason("invalid_response")
  }
  // A failed or skipped media description may name a model: the earlier enriched note kept by a describe-only epoch.
  // `verifyNote` accepts that only for such an epoch, once the feed has been read.
  if (snapshot.kind === "media" && (convert.model !== undefined ||
      (snapshot.final && convert.state === "done" && describe.state === "waiting"))) {
    throw PipelineFailure.withReason("invalid_response")
  }
  if (convert.state === "done") {
    if ((snapshot.kind === null || snapshot.kind === "unknown") || !snapshot.note || snapshot.stage !== "describe" || snapshot.reason !== describe.reason) {
      throw PipelineFailure.withReason("invalid_response")
    }
    switch (describe.state) {
      case "waiting":
        if (snapshot.state === "waiting" && describe.reason === "not_described" && describe.model === undefined) return snapshot
        break
      case "done":
        if (snapshot.state === "done" && (describe.reason === "described" || describe.reason === "described_capped" || describe.reason === "described_unreviewed" || describe.reason === "described_language_remark") && describe.model !== undefined) return snapshot
        break
      case "skipped":
        if (snapshot.state === "done" && descriptionSkipped(describe.reason) &&
            (snapshot.kind === "media" ? describe.reason === "model_not_configured" || describe.reason === "speech_text_not_authorized"
              : describe.reason === "description_not_built" ? undescribedKinds.has(snapshot.kind)
              : describe.reason !== "speech_text_not_authorized")) {
          return snapshot
        }
        break
      case "failed":
        if (snapshot.state === "failed" && !descriptionSkipped(describe.reason)) {
          serviceReason(describe.reason)
          return snapshot
        }
        break
    }
    throw PipelineFailure.withReason("invalid_response")
  }
  if (convert.state === "skipped") {
    // A file no converter reads: an item that is final and not failed (the service's `Door._note`).
    if (convert.reason !== "unsupported_source" || snapshot.kind !== "unknown" || snapshot.state !== "done" ||
        snapshot.stage !== "convert" || snapshot.reason !== "unsupported_source" || snapshot.note !== null ||
        convert.model !== undefined || describe.state !== "skipped" || describe.reason !== "not_converted" ||
        describe.model !== undefined) {
      throw PipelineFailure.withReason("invalid_response")
    }
    return snapshot
  }
  const waiting = convert.state === "waiting"
  const expectedReason = snapshot.item_id ? "intake_unfinished" : "queued"
  if (snapshot.note !== null || snapshot.stage !== "convert" ||
      snapshot.state !== (waiting ? "waiting" : "failed") || snapshot.reason !== convert.reason ||
      describe.state !== "skipped" || describe.reason !== "not_converted" || describe.model !== undefined ||
      (waiting && (snapshot.final || convert.reason !== expectedReason)) ||
      (!waiting && convert.state !== "failed" && convert.state !== "unsupported")) {
    throw PipelineFailure.withReason("invalid_response")
  }
  return snapshot
}

export type VerifiedNote = {
  readonly markdown: string
  readonly markdownSha256: string
  readonly bodySha256: string
}

/** Hash the rendered Markdown and its exact body, and parse the YAML in that Markdown. */
export function verifyNote(
  result: NonNullable<Snapshot["note"]>,
  digest: string,
  kind: ItemKind,
  description: Snapshot["stages"]["describe"],
  describeOnly = false
): VerifiedNote {
  const {markdown, sha256} = result
  if (!markdown.isWellFormed() || createHash("sha256").update(markdown).digest("hex") !== sha256) {
    throw PipelineFailure.withReason("markdown_digest_mismatch")
  }
  const frontMatter = /^---\n([\s\S]*?)\n---\n\n/.exec(markdown)
  if (!frontMatter) {
    throw PipelineFailure.withReason("invalid_note_header")
  }
  let parsed: typeof header.Type
  try {
    const doc = parseDocument(frontMatter[1]!, {strict: true, uniqueKeys: true, version: "1.2"})
    if (doc.errors.length || doc.warnings.length) {
      throw new Error()
    }
    const fields: unknown = doc.toJS({maxAliasCount: 0})
    if (fields !== null && typeof fields === "object" && "enrich_format_version" in fields && (fields.enrich_format_version === 1 || fields.enrich_format_version === 2)) {
      if (!("kind" in fields) || fields.kind !== kind || !("sha256" in fields) || typeof fields.sha256 !== "string" ||
          !(description.state === "done" || describeOnly && (description.state === "failed" || description.state === "skipped"))) {
        throw PipelineFailure.withReason("invalid_note_header")
      }
      if (fields.sha256 !== digest && fields.sha256 !== `sha256:${digest}`) {
        throw PipelineFailure.withReason("source_digest_mismatch")
      }
      const body = markdown.slice(frontMatter[0].length)
      return {markdown, markdownSha256: sha256, bodySha256: createHash("sha256").update(body).digest("hex")}
    }
    parsed = Schema.decodeUnknownSync(header)(fields)
  } catch (error) {
    if (error instanceof PipelineFailure) throw error
    throw PipelineFailure.withReason("invalid_note_header")
  }
  if (parsed.kind !== kind || (parsed.kind === "text" && parsed.enriched_by !== description.model)) {
    throw PipelineFailure.withReason("invalid_note_header")
  }
  if (parsed.sha256 !== digest) {
    throw PipelineFailure.withReason("source_digest_mismatch")
  }
  const body = markdown.slice(frontMatter[0].length)
  if (parsed.kind === "media") {
    // Only an epoch opened describe-only (`started_again` with `step: "describe"`) keeps its earlier note when the
    // description fails or is skipped, so only there may an enriched note carry such a description.
    const kept = describeOnly && description.state !== "done" && parsed.speech_guide_version !== undefined
    const enriched = description.state === "done" || kept
    // A failed or skipped media stage names a model only for the kept earlier note of a describe-only epoch.
    if (!kept && description.state !== "done" && description.model !== undefined) {
      throw PipelineFailure.withReason("invalid_response")
    }
    const catalog = [parsed.doc_type, parsed.topic, parsed.summary, parsed.tags, parsed.people, parsed.organizations, parsed.places,
      parsed.summary_points, parsed.topics, parsed.facts, parsed.outcomes, parsed.dates]
    if ((parsed.speech_guide_version !== undefined) !== enriched ||
        parsed.enriched_by !== (enriched ? description.model : undefined) || (kept && description.model === undefined) ||

        (!enriched && catalog.some((field) => field !== undefined)) || markdown.includes("\r")) {
      throw PipelineFailure.withReason("invalid_note_header")
    }
    try {
      validateSpeechBody(body, parsed, Buffer.byteLength(markdown))
    } catch {
      throw PipelineFailure.withReason("invalid_speech_timeline")
    }
  }
  return {markdown, markdownSha256: sha256, bodySha256: createHash("sha256").update(body).digest("hex")}
}

type Unit = {
  readonly id: string
  readonly epoch: number
  readonly step: "convert" | "describe"
  transition?: "converted" | "failed" | "unsupported" | "skipped" | "described" | "description_skipped" | "description_failed"
  outcome?: "done" | "skipped" | "failed" | "unsupported"
  noteDigest?: string
  reason?: string | undefined
  finished?: boolean
}

/** Fold one item's durable history, keeping the latest started unit and completed unit. */
export class ItemHistory {
  cursor = 0
  epoch = 0
  firstRestart?: number
  /** Whether the current epoch was opened by a `started_again` carrying `step: "describe"`. */
  describeOnly = false
  #convert: Unit | undefined
  #describe: Unit | undefined
  readonly #units = new Set<string>()
  #current: Unit | undefined
  #received = false
  readonly #baseline: number | undefined
  readonly #receipt: Receipt | undefined
  #receiptMatched = false
  readonly #started = new Set<number>()
  readonly itemId: string

  constructor(itemId: string, baseline?: number, receipt?: Receipt) {
    this.itemId = itemId
    this.#baseline = baseline
    this.#receipt = receipt
  }

  append(page: Feed) {
    let previous = this.cursor
    for (const entry of page.items) {
      if (entry.item_id !== this.itemId || entry.seq <= previous || entry.seq > page.next_event) {
        throw PipelineFailure.withReason("invalid_feed")
      }
      this.#event(entry)
      previous = entry.seq
    }
    if (page.next_event < previous ||
        (page.more_items && (page.items.length === 0 || page.next_event === this.cursor))) {
      throw PipelineFailure.withReason("invalid_feed")
    }
    this.cursor = page.next_event
  }

  #event(entry: DoorEvent) {
    if (entry.seq === this.#receipt?.event) {
      if ((entry.change !== "received" && entry.change !== "submitted_again") || this.epoch !== this.#receipt.epoch) {
        throw PipelineFailure.withReason("invalid_feed")
      }
      this.#receiptMatched = true
    }
    switch (entry.change) {
      case "received":
        if (this.#received) throw PipelineFailure.withReason("invalid_feed")
        this.#received = true
        return
      case "submitted_again":
        if (!this.#received) throw PipelineFailure.withReason("invalid_feed")
        return
      case "started_again":
        if (!this.#received || (this.#current?.transition && !this.#current.finished)) {
          throw PipelineFailure.withReason("invalid_feed")
        }
        // A published later reading (SPEC-327 B2.3) carries the number it was converted and written under: older than its own event, and
        // newer than the epoch before it. A person's start carries none, and its own number is the epoch.
        if (entry.epoch !== undefined && (entry.epoch >= entry.seq || entry.epoch <= this.epoch || entry.step !== undefined)) {
          throw PipelineFailure.withReason("invalid_feed")
        }
        this.epoch = entry.epoch ?? entry.seq
        this.describeOnly = entry.step === "describe"
        if (this.#baseline !== undefined && this.epoch > this.#baseline) {
          this.firstRestart ??= this.epoch
        }
        this.#current = undefined
        this.#convert = undefined
        this.#describe = undefined
        return
    }
    if (!this.#received || entry.epoch !== this.epoch) {
      throw PipelineFailure.withReason("invalid_feed")
    }
    if (entry.change === "step_started") {
      if (!entry.step || !entry.unit || this.#units.has(entry.unit) ||
          (this.#current?.transition && !this.#current.finished) ||
          (entry.step === "convert" ? this.#convert !== undefined : this.#convert?.outcome !== "done" || this.#describe !== undefined)) {
        throw PipelineFailure.withReason("invalid_feed")
      }
      // A crash may leave an unfinished start. A fresh start always takes a new unit.
      this.#units.add(entry.unit)
      // A describe-only epoch opens with a reused convert unit that does no work: only its describe start counts.
      if (!this.describeOnly || entry.step === "describe") this.#started.add(this.epoch)
      this.#current = {id: entry.unit, epoch: this.epoch, step: entry.step}
      return
    }
    const current = this.#current
    if (!current || current.finished || (entry.step ?? "convert") !== current.step ||
        (entry.unit !== undefined && entry.unit !== current.id)) {
      throw PipelineFailure.withReason("invalid_feed")
    }

    switch (entry.change) {
      case "converted":
      case "failed":
      case "unsupported":
      case "skipped":
        if (current.transition || current.step !== "convert") throw PipelineFailure.withReason("invalid_feed")
        current.transition = entry.change
        if (entry.change !== "converted") current.reason = serviceReason(entry.reason)
        break
      case "described":
      case "description_skipped":
      case "description_failed":
        if (current.transition || current.step !== "describe" ||
            (entry.change === "described" ? entry.reason !== "described" && entry.reason !== "described_capped" && entry.reason !== "described_unreviewed" && entry.reason !== "described_language_remark"
              : entry.change === "description_skipped" ? !descriptionSkipped(entry.reason)
              : descriptionSkipped(entry.reason))) {
          throw PipelineFailure.withReason("invalid_feed")
        }
        current.transition = entry.change
        current.reason = entry.change === "described" ? entry.reason : serviceReason(entry.reason)
        break
      case "note_written":
        if ((current.transition !== "converted" && current.transition !== "described") ||
            current.noteDigest || !IsDigest(entry.note_sha256)) {
          throw PipelineFailure.withReason("invalid_feed")
        }
        current.noteDigest = entry.note_sha256
        break
      case "step_finished": {
        const transition = current.transition
        const expected = transition === "converted" || transition === "described" ? "done"
          : transition === "description_skipped" ? "skipped"
          : transition === "description_failed" ? "failed" : transition
        if (entry.step !== current.step || entry.unit !== current.id || expected === undefined ||
            entry.outcome !== expected || entry.reason !== current.reason ||
            (expected === "done" && !current.noteDigest)) {
          throw PipelineFailure.withReason("invalid_feed")
        }
        current.outcome = expected
        current.finished = true
        if (current.step === "convert") this.#convert = current
        else this.#describe = current
        break
      }
    }
  }

  verify(snapshot: Snapshot, expectedEpoch: number): {unit: string; describeUnit?: string} {
    if (this.epoch > expectedEpoch) throw PipelineFailure.withReason("superseded")
    const convert = this.#convert
    const describe = this.#describe
    const stage = snapshot.stages.describe
    const terminal = describe ?? convert
    const noteDigest = describe?.outcome === "done" ? describe.noteDigest : convert?.noteDigest
    if ((this.#receipt && !this.#receiptMatched) || this.epoch !== expectedEpoch || !convert || convert.epoch !== expectedEpoch ||
        convert.outcome !== "done" || this.#current !== terminal || noteDigest !== snapshot.note?.sha256 ||
        (describe ? describe.outcome !== stage.state || describe.reason !== stage.reason : stage.state !== "waiting")) {
      throw PipelineFailure.withReason("event_result_mismatch")
    }
    return {unit: convert.id, ...(describe ? {describeUnit: describe.id} : {})}
  }

  /** Whether a unit of the epoch has started (the feed holds its `step_started`). */
  hasStarted(epoch: number) {
    return this.#started.has(epoch)
  }

  verifyWaiting(epoch: number) {
    this.verifyReceipt()
    if (!this.#received || this.epoch !== epoch || this.hasStarted(epoch) || this.#current !== undefined) {
      throw PipelineFailure.withReason("event_result_mismatch")
    }
  }

  verifyReceipt() {
    if (this.#receipt && !this.#receiptMatched) throw PipelineFailure.withReason("event_result_mismatch")
  }
}

// ---- The body-less reads of a status screen (SPEC-031): what the service sends, before the view names it in camel case.
const Activity = Schema.Literals(["queued", "taking_in", "waiting", "running", "idle"])
const Step = Schema.Literals(["convert", "describe"])

export const ItemRow = Schema.Struct({
  item_id: Schema.NullOr(Uuid),
  sha256: Digest,
  kind: Schema.NullOr(KindName),
  epoch: Counter,
  publication_seq: Schema.optionalKey(Sequence),
  fragment_metadata_sha256: Schema.optionalKey(FragmentMetadataDigest),
  received_at: Schema.NullOr(Schema.String),
  final: Schema.Boolean,
  state: Schema.Literals(["waiting", "done", "failed"]),
  stage: Step,
  reason: Schema.String,
  stages: Snapshot.fields.stages,
  activity: Activity,
  running: Schema.NullOr(Step),
  position: Schema.NullOr(Counter),
  attempts: Schema.Struct({convert: Counter, describe: Counter}),
  lost: Counter,
  note: Schema.NullOr(Schema.Struct({sha256: Digest, bytes: Counter})),
  previous_note: Schema.NullOr(Schema.Struct({epoch: Counter, sha256: Digest})),
  refusal: Schema.NullOr(Schema.Struct({reason: Schema.String, hint: Schema.optionalKey(Schema.String), submission_id: Schema.optionalKey(Uuid)})),
  // SPEC-327 B2.6: pictures nobody has read, and what happens to them: `first`, the description waits for them; `due`, read by itself when the page model answers; `person`, only a person's start.
  unread_pages: Schema.optionalKey(Schema.Literals(["first", "due", "person"])),
  renewing: Schema.optionalKey(Schema.Boolean)      // as in `Snapshot`
})
export type ItemRow = typeof ItemRow.Type

export const ItemsReply = Schema.Struct({
  publisher_id: Schema.optionalKey(Uuid),
  // Each row is decoded on its own by the view, so one unexpected row does not fail the page.
  rows: Schema.Array(Schema.Unknown),
  queued: Schema.Array(Schema.Unknown),
  refused: Schema.optionalKey(Schema.Array(Schema.Struct({sha256: Digest, refused: Schema.String, hint: Schema.optionalKey(Schema.String)}))),
  refused_more: Schema.optionalKey(Schema.Boolean),
  next: Counter,
  more: Schema.Boolean,
  head: Counter,
  worker: Schema.Struct({state: Schema.String, item: Schema.optionalKey(Schema.String), unit: Schema.optionalKey(Schema.String),
    step: Schema.optionalKey(Step)}),
  counts: Schema.Struct({items: Counter, queued: Counter, waiting: Counter, running: Counter, idle: Counter, failed: Counter, final: Counter, refused: Counter})
})

export const LookupReply = Schema.Struct({
  rows: Schema.Array(Schema.Unknown)
})

const LookupRefusal = Schema.Struct({ refused: Schema.String, sha256: Schema.optionalKey(Schema.Never), submission_id: Schema.optionalKey(Uuid) })
export type LookupRefusal = typeof LookupRefusal.Type
export const isLookupRefusal = Schema.is(LookupRefusal)

export const QueueReply = Schema.Struct({
  running: Schema.NullOr(Schema.Struct({item_id: Schema.String, sha256: Digest, step: Step, unit: Schema.String, epoch: Counter})),
  taking_in: Schema.NullOr(Schema.Struct({sha256: Digest, hint: Schema.optionalKey(Schema.String), submission_id: Schema.optionalKey(Schema.String),
    item_id: Schema.optionalKey(Schema.String), step: Schema.optionalKey(Schema.String)})),
  entries: Schema.Array(Schema.Struct({
    position: Counter, kind: Schema.Literals(["submission", "restart", "due"]), sha256: Schema.NullOr(Digest),
    item_id: Schema.optionalKey(Schema.String), step: Schema.optionalKey(Schema.Literals(["convert", "describe", "full"])),
    hint: Schema.optionalKey(Schema.String)
  })),
  total: Counter
})

/** The files whose finished note an older method made (memory_os/older_methods.py). */
export const OlderReply = Schema.Struct({
  files: Schema.Array(Schema.Struct({
    sha256: Digest, epoch: Counter, older: Step, step: Schema.Literals(["full", "describe"]),
    recording: Schema.optionalKey(Schema.Boolean), pages: Schema.optionalKey(Schema.Boolean),
    failed: Schema.optionalKey(Schema.String),      // why its last whole start brought no new note
    refused: Schema.optionalKey(Schema.String),     // why it cannot be started now: a renewal would take this part of its note, or its original has other bytes
    refused_part: Schema.optionalKey(Schema.Literals(["pages", "speech", "description", "original"]))
  })),
  head: Counter,
  idle: Schema.Boolean
})
export type OlderReply = typeof OlderReply.Type

export const LogReply = Schema.Struct({
  item_id: Schema.NullOr(Uuid),
  // Present for a digest that is pending and has no item yet: its row, with no units and no events.
  row: Schema.Union([ItemRow, Schema.Struct({ refused: Schema.String })]),
  sha256: Digest,
  events: Feed.fields.items,
  units: Schema.Array(Schema.Struct({
    unit: Schema.String, epoch: Counter, step: Step, started_at: Schema.String,
    ended: Schema.Literals(["finished", "stopped", "lost", "running", "unknown"]),
    outcome: Schema.optionalKey(Schema.String), reason: Schema.optionalKey(Schema.String), ms: Schema.optionalKey(Counter)
  })),
  next: Counter,
  more: Schema.Boolean
})
