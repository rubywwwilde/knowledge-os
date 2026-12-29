import { execFile, execFileSync, spawn, type ChildProcess } from "node:child_process"
import { constants as osConstants } from "node:os"
import { randomBytes, randomUUID } from "node:crypto"
import { existsSync } from "node:fs"
import { mkdir, realpath, stat } from "node:fs/promises"
import { dirname, join } from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"
import { promisify } from "node:util"
import { Schema } from "effect"
import { checkOutputLimit, type ConfigRefusal, decodeModelConfigCheck, decodeRefusals, type ExtractGraphJob, type ModelsCheck } from "./ModelConfigCheck.ts"
import { stepEnvironment, type Step, type StepExtras } from "./PipelineEnvironment.ts"
import { conversionRestartPrefix } from "./PipelineView.ts"
import type { Conversion } from "./KwizConversion.ts"
import { runningWorkspaceId } from "./Workspace.ts"

const ps = promisify(execFile)
const contract = "memory-os-door/2"
const readyLineFor = (expected: string) => Schema.decodeUnknownSync(Schema.Struct({
  ready: Schema.Literal(true),
  url: Schema.String,
  pid: Schema.Int,
  contract: Schema.Literal(expected)
}))
const ModelRoles = Schema.Struct({ text: Schema.Boolean, page: Schema.Boolean, flag: Schema.Literal(false) })
const statusBody = Schema.decodeUnknownSync(Schema.Struct({
  contract: Schema.Literal(contract),
  workers: Schema.Tuple([Schema.Struct({ state: Schema.Literals(["idle", "working"]) })]),
  // When this worker started, on the service's clock.
  started_at: Schema.optionalKey(Schema.String),
  models: ModelRoles
}))

export type TraceFields = Record<string, string | number | boolean | null | undefined>

export function pipelineTrace(fn: string, block: string, fields: TraceFields, importance = 8) {
  // The record's own keys come after the facts: no fact can replace the event's name, time or importance. Every line says
  // which workspace it belongs to (SPEC-102): the caller's when it names one, else the running fiber's, else `-` (the
  // server's own lines, and a line written outside any fiber by code that was not told its workspace).
  process.stderr.write(JSON.stringify({
    ...fields, workspace: fields.workspace ?? runningWorkspaceId() ?? "-",
    timestamp: new Date().toISOString(), importance, function: fn, block
  }) + "\n")
}

/**
 * `pipelineTrace` for the code of one workspace that also runs outside any fiber (a child's relay, a timer, a promise's
 * callback): every line it writes names `workspace`. Without one, the plain `pipelineTrace`, which reads the fiber.
 */
export const traceFor = (workspace: string | undefined): typeof pipelineTrace =>
  workspace === undefined
    ? pipelineTrace
    : (fn, block, fields, importance) => pipelineTrace(fn, block, { ...fields, workspace }, importance)

// Python and uv share stderr. Accept only the service's trace envelope and known
// fields, and reconstruct the event instead of writing subprocess output verbatim.
const reservedKeys = new Set(["timestamp", "importance", "function", "block", "source", "child_timestamp"])
const childEvent = /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) \[IMP:(\d{1,2})\]\[([a-z_]{1,32})\]\[([A-Z_]{1,32}|DOCLING_COMPARISON_TEXT_NORMALIZED)\] (.+?) *$/
// The start of a trace line, up to its first field: what can be read of a line too long to relay.
const childEnvelope = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} \[IMP:\d{1,2}\]\[([a-z_]{1,32})\]\[([A-Z_]{1,32}|DOCLING_COMPARISON_TEXT_NORMALIZED)\] /
const operation = /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/
const identifiers = new Set(["operation", "operation_id", "worker_operation", "queued_operation", "reader_operation", "item_id", "unit", "submission_id", "conversion_unit"])
const digests = new Set(["config_sha256", "request_sha256", "sha256", "verified", "note_sha256", "base_note_sha256", "body_sha256", "unmarked_body_sha256", "model_sha256", "metadata_sha256", "markdown_sha256", "pixel_sha256", "transport_sha256",
  // The Harness describe route (SPEC-081): the candidate, the conversion and the class contract, by digest.
  "candidate_sha256", "class_contract_sha256", "conversion_sha256", "new_candidate_sha256", "old_candidate_sha256", "source_sha256",
  // The long-source input and the attempt's archive (SPEC-081, part A).
  "view_sha256", "overlay_sha256", "progress_sha256"])
const calendarOutcomes = new Set(["rendered", "no_events", "omitted_limit", "malformed"])
const calendarFields = new Set(["operation_id", "sha256", "reader", "events", "outcome"])
const counters = new Set([
  // How many sentences of a recording's description gave way to the recording's own lines.
  "own_lines",
  // SPEC-324: scheduled retries and held units.
  "used", "delay_s", "recheck_s", "in_seconds", "held", "roles", "reported",
  // SPEC-337: the numbers a Word file's copy wrote, the ones not shown, and the paragraphs missing from the note.
  "numbers", "unknown", "missing",
  // SPEC-327 B2: a later reading of pictures, by its number, and how many were unread before it.
  "reading", "unread_before", "gained", "lost",
  "local_lines", "scan_lines", "paired", "paired_local", "paired_scan", "retained", "alignment_limited",
  "events",
  "call", "window", "candidates", "sections", "total_sections", "source_characters", "stream_start", "stream_end", "assets", "chunks",
  "claims", "credits", "dropped_claims", "dropped_credits", "grounded_credits", "grounded_claims",
  "split_after", "limit", "fragments", "total_fragments", "chapters", "overview", "outcomes", "signals", "mentions", "concepts",
  "time_cues", "passages", "available_evidence", "cited_evidence", "omitted_evidence", "omitted_concepts",
  "omitted_outcomes", "omitted_optional_fields", "agreement", "proposal", "goal", "action", "open_question",
  "body_bytes", "eligible_bytes", "local_bytes", "eligible_characters", "first_page", "last_page", "spans",
  "level", "first", "last", "records", "record", "final_round", "editorial", "source_review", "agreement_check", "attempt", "catalog_changed", "windows", "reviewed_bytes",
  "chapters_candidates", "overview_candidates", "outcomes_candidates", "reviewed_outcomes_candidates", "concept_support_candidates",
  "anchors", "unique_spans", "field_references", "index_lines", "markdown_bytes", "markdown_lines", "guide_heading_line",
  // SPEC-114: the epoch of the conversion whose base a describe-only epoch reuses, and whether a capped description kept its base.
  "base_epoch", "base_kept",
  "after_event", "baseline", "bytes", "bytes_read", "characters", "count", "due", "duration_ms", "epoch", "raw_bytes", "frontmatter_unclosed", "total",
  "event", "extracted_characters", "head", "layer_characters", "ms", "next_event", "not_final", "page",
  "core", "cores", "context_start_ms", "context_end_ms", "elapsed_ms", "end_ms", "end_us", "gap_ms", "pcm_buffer_bytes", "max_asr_input_bytes",
  "recognition_calls", "seam_rereads", "seam_cuts", "cut_split", "cut_kept_whole", "rows", "samples", "segments", "silent_cores", "start_ms", "start_us", "stream", "streams",
  "suppressed", "tail_ms", "transcript_bytes", "vad_suppressed",
  "reached_segments", "shown", "max_shown_row", "longest_shown_ms", "typed_brief", "brief_kind_unmatched",
  "duplicate_rows_dropped", "guide_version", "from_epoch", "facts", "omitted_facts", "facts_offered", "facts_discovered", "facts_chosen", "facts_dropped", "facts_trimmed",
  "facts_cap", "facts_event", "facts_quantity", "facts_requirement", "facts_target", "facts_identity",
  "offered_requirement", "offered_quantity", "offered_event", "offered_target",
  "chosen_requirement", "chosen_quantity", "chosen_event", "chosen_target", "identity_rows", "identity_conflict",
  "identity_dropped", "lines", "line_cuts", "line_candidates", "cap", "longest_line", "part", "passage", "start_byte", "end_byte", "unreviewed_passages", "unreviewed_bytes", "withheld_chapters",
  "withheld_overview", "withheld_outcomes", "withheld_fields", "clipped_ends", "dropped_after_end", "alignments_dropped",
  // SPEC-109: the Harness leftovers swept at start.
  "containers", "volumes", "failed",
  // SPEC-010 amendments 2 and 3: the reply rule's counts, the cut's lost and repeated figures, the view ordering's counts.
  "degenerate_dropped", "dropped_before_start", "clipped_starts", "dropped_chars", "suppressed_ms", "repeated_ms",
  "self_overlap_trimmed", "self_overlap_ms", "subms_dropped", "subms_chars",
  // SPEC-010 amendment 4: the floor step's counts.
  "floor_trimmed", "floor_ms", "floor_handed", "floor_dropped", "floor_chars",
  "pages", "port", "visible_characters", "hidden_characters", "raster_count", "vector_count",
  "raster_ppm", "vector_ppm", "width", "height", "bytes_count", "input_length", "text", "mixed", "scan", "blank", "unread", "model_read", "visual_unread", "queued", "schema_version", "from_version", "to_version", "items", "version", "size_bytes", "status", "wait_seconds",
  // The counters of the five formats (SPEC-022).
  "alt_chunks_omitted", "blocks", "budget", "callouts", "capture_invalid", "captured", "cells", "charts",
  "charts_omitted", "columns", "comments_omitted", "controls_removed", "date_system", "declared_bytes",
  "decoder_stderr_bytes", "decoder_warnings", "diagrams_omitted", "dropped_callouts", "dropped_edges",
  "dropped_labels", "dropped_nodes", "dropped_values", "edges", "embedded_objects_omitted", "entries",
  "equations_omitted", "exif_tags_dropped", "external_relationships", "fields", "first_picture", "formulas",
  "frames_ignored", "groups", "header_footer_parts_omitted", "hidden", "hidden_runs", "hyperlinks", "kept_blocks",
  "kept_candidates", "kept_units", "legend_lines_merged", "legend_rows_unmerged", "long_cells", "max_depth",
  "members", "merge_dropped_claims", "merge_dropped_credits", "merges", "native_bytes", "nodes", "notes",
  "number_lines_merged", "numbered_paragraphs", "omitted_units", "parts", "picture", "pictures", "pictures_missing",
  "pictures_read", "pictures_remote", "pictures_unread", "placements", "quote_irregular", "ragged_rows",
  "reading_ranges", "readings", "records_sampled", "relations", "reused", "score", "sep_line", "sheet", "sheets",
  "slide", "slides", "smartart", "steps", "streamed_parts", "strings", "tables", "text_boxes", "titled",
  "tracked_deletions", "tracked_insertions", "uncompressed_bytes", "units", "values", "warnings", "xml_bytes",
  "cues", "raster_bytes", "slots", "staged_bytes", "worker_starts", "workers_at_once",
  // The weighing of two older text encodings (SPEC-023); a reading that does not decode has `-`.
  "words_1251", "odd_1251", "words_1252", "odd_1252",
  // The models file's start lines (SPEC-064).
  "config_version", "jobs", "cloud_jobs", "env_overrides", "request_params", "line",
  // The note header that holds everything Enrich knows (SPEC-073): counts of its items and bytes.
  "summary_points", "topics", "dates", "header_bytes", "header_lines", "quoted", "summary_line",
  // Part evidence spans dropped as outside their part (SPEC-076).
  "part_spans_dropped",
  // The decision of the document type (SPEC-071): counts of the pieces of evidence of the meeting claim, never their words,
  // and the rows of the type request that were not sent.
  "meeting_refs", "meeting_refs_dropped", "rows_cut", "evidence_gathering", "evidence_people", "evidence_date",
  // The Harness note format 2 (SPEC-097 part 11): counts only.
  "note_format", "types", "gists", "ranges", "mentions_typed", "note_bytes", "incomplete",
  // The Harness describe route (SPEC-081): counts only, never a value or a quote.
  "claim_fields", "conflict", "findings", "harness_attempt", "reading_windows", "silent", "source_bytes", "support",
  "refs_e", "refs_l", "refs_r", "refs_quote", "refs_other", "generation_attempts", "value_chars", "value_bytes",
  "proposal_bytes",
  // Long sources and the attempt's measurements (SPEC-081, part A): counts only.
  "request", "max_tokens", "input_tokens", "output_tokens", "cached_tokens", "total_input_tokens", "request_bytes",
  "largest_request_bytes", "requests_lead", "requests_child", "requests_compaction", "requests_refused_permanent",
  "requests_refused_transient", "read_result_bytes", "read_result_largest", "reads_capped", "results_spilled",
  "tool_errors", "fanout_subagent", "fanout_subagent_fork", "fanout_workflow_agents", "workflow_result_bytes",
  "compactions_done", "compactions_failed", "prunes", "retries", "failed_attempts",
  // Every block the Harness route writes reaches the host (SPEC-081 amendment 3, part 6): the progress counters, the
  // attempt's turn and step, the structured windows' bytes, the proposal's shape and the reviewer's refs.
  "ordinal", "progress_events", "observed_calls", "observed_results", "pairs_completed",
  "pairs_failed", "pairs_cancelled", "pairs_unknown", "gap_missing_id", "gap_conflict",
  "gap_overflow", "gap_unverified", "gap_duplicate", "gap_missing_result", "gap_orphan",
  "mirror_gaps", "lineage_gaps",
  "tool_calls", "tool_results", "delegations", "turn", "step", "view_bytes", "keys", "refs_outside_anchors",
  "window_start", "window_end", "window_bytes",
  // The repairs of amendment 4 (SPEC-081): what a repair kept of the previous proposal, who decided each refusal, how a
  // review was decided and the located quotes. Counts only.
  "accepted", "silenced", "refused_window", "refused_no_support", "refused_final", "refused_review", "excerpts", "previous_accepted",
  "kept", "item_refused", "class_changed", "unexplained", "refused_changed", "refused_deleted", "refused_unchanged",
  "quote_chars",
  // The reviewer's re-asks, the fragments of a long text source and the summary check of amendment 5 (SPEC-081): counts only;
  // `proposed` is also a document type's code (SPEC-071), so a line may carry either form of it.
  "try", "tries", "added", "required_starts", "heading_starts", "headings_skipped", "sent", "proposed",
  // The drops, batches and re-checks of amendment 6 (SPEC-081): counts only.
  "cited", "batches", "overturned", "confirmed", "rechecked", "windows_emptied", "earlier_dropped", "repair_deleted",
  // The section map placed before the Harness describes (SPEC-093): counts only, never a title.
  "hint_headings", "hint_kept", "hint_dropped", "hint_added", "titled_model", "titles_copied", "section", "titled_line",
  "titled_lead", "median_chars", "largest_chars", "section_starts", "table_cell_items", "starts_dropped",
  // The passes route of the Harness (SPEC-095): counts only, never a value or a quote.
  "dropped", "quotes", "quotes_found", "quotes_normalized", "quotes_across", "quotes_repeated", "evidence_not_quote", "doc_type_defaulted",
  "seconds_left", "passes", "uncertain",
  // The file's names beside its text (SPEC-113): how many were handed and how many quotes of the summary a name held; counts only.
  "names", "name_quotes",
  // The description's spend cap (SPEC-095 amendment of 2026-12-09): whether a permanent budget refusal ended the pass.
  "budget_permanent", "map_refused",
  // The setting that forbids every cloud recipient (SPEC-327 B1): 1 when it was in force; the count only.
  "local_only",
  // The guard on a large body, the process's peak memory and the language remark (SPEC-095 part I): counts only.
  "parse_skipped", "peak_rss_mib", "language_remark",
  // The Granite reading of scans and pictures (SPEC-115): counts only, never a word of a page.
  "kept_ocr", "budget_ms", "tokens", "disagreed", "scaled", "peak_mib", "local", "unaligned", "swept",
  // A PDF page read at a reduced size (SPEC-117): how far the largest side of the scaled pages reached, in points.
  "largest_side_pt",
  // A picture's frame read at a lower OCR scale (SPEC-118): how far the largest side of those frames reached, in pixels.
  "largest_side_px"
])
const codes = new Set(["last_reason", "old_check", "dependency", "harness_phase", "changed", "address", "error_class", "kind", "outcome", "reader", "reason", "route", "stage", "step", "worker", "phase", "check", "field", "rule", "child_end", "transport_error", "language", "cause", "block_type", "mode", "role", "recipient", "hint", "map",
  // The guard's reason and the two languages of the check (SPEC-095 part I): codes only.
  "parse_skip", "source_language", "description_language",
  // Where the summary's found quotes are (SPEC-113): text, name or none.
  "summary_from",
  // The Granite reading (SPEC-115): the reason a call ended with, and the worker's failure class: codes only.
  "class",
  // The format switch's reason (SPEC-097 part 1): a code.
  "format_reason",
  // The codes of the five formats (SPEC-022).
  "decision", "delimiter", "description", "fallback", "form", "format", "limit_kind", "main_type", "memory_guard",
  "transcription", "type",
  // The text encodings' basis and the veto on the Windows-1251 reading (SPEC-023).
  "basis", "veto_1251",
  // The models file's start lines (SPEC-064): which job, which provider, where it runs, where its key comes from.
  "job", "provider", "locality", "key_source", "egress", "layer", "same_as",
  // The family of a note header (SPEC-073): compact, speech or pdf.
  "family",
  // The document type as proposed by the model and as decided by code (SPEC-071): both are `doc_type` values.
  "proposed", "decided",
  // The Harness describe route (SPEC-081): classes and enum words.
  "new_class", "old_class", "proposed_class", "verdict", "rejected_value", "review_call", "side", "found", "final_status",
  // Who decided a refusal (SPEC-081 amendment 4): format, review, window, no_support, final or runtime.
  "decided_by",
  // How a reviewer's quote was matched in the final call (SPEC-081 amendment 5): equal, contained or -.
  "matched",
  // What a re-check made of a refusal (SPEC-081 amendment 6): none, confirmed, overturned or failed.
  "recheck"
])
const flags = new Set(["permanent", "long_source", "output_capped", "lead_output_capped", "final", "more", "recovering", "page_configured", "text_configured", "describe_due", "text_hint", "promoted", "recovered", "voiced", "key_sent", "released", "counted"])
// Keys of the five formats whose values have a form of their own (SPEC-022): each is matched in full.
const keyForms: Readonly<Record<string, RegExp>> = {
  // The dependencies of the worker's register (SPEC-324, Amendment 1, C1): a closed form, because a model endpoint's name carries its job's
  // name and is longer than the limit of a code. Another name is still relayed by the rule of a code.
  dependency: /^(?:container_runtime|docling_runtime|speech_weights|model_endpoint_(?:harness_generate|harness_review|extract_graph|read_pages))$/,
  declared_matches: /^(?:0|1|none)$/,
  encoding: /^(?:utf-8|utf-8-bom|utf-16-le|utf-16-be|windows-1251|windows-1252)$/,
  media_type: /^(?:[a-z0-9][a-z0-9.+-]{0,60}\/[a-z0-9][a-z0-9.+-]{0,60}|other)$/,
  pixel_mode: /^[A-Za-z0-9;]{1,8}$/,
  state: /^(?:visible|hidden|veryHidden|other)$/,
  // The models file's refusals (SPEC-064): where in the file, and which environment variable.
  config_path: /^[a-z?][a-z0-9_.?[\]]{0,99}$/,
  variable: /^[A-Za-z_][A-Za-z0-9_]{0,63}$/,
  // The Harness describe route (SPEC-081): a claim field ID, a reason code, the classes a reviewer listed, the
  // namespace of a note, and byte ranges (counts and positions, never text).
  field: /^(?:[A-Za-z0-9_.-]{1,40}|-)$/,
  harness_reason: /^[a-z0-9_.-]{1,72}$/,
  // The Docling default route (SPEC-090): the code Docling's own attempt ended with, which can be longer than a `code`.
  docling_reason: /^[a-z0-9_.-]{1,72}$/,
  granite_reason: /^[a-z0-9_.-]{1,72}$/,
  // A PDF page read at a reduced size (SPEC-117): the smallest scale, three decimals below 1, and why a hold's reading
  // copy was not admitted.
  smallest_factor: /^0\.\d{1,3}$/,
  copy: /^(?:unbuilt|over_limit|over_input)$/,
  // A picture's frame read at a lower OCR scale (SPEC-118): the smallest scale, three decimals, from 1 up to below 3.
  smallest_scale: /^[12]\.\d{3}$/,
  first_reason: /^[a-z0-9_.-]{1,72}$/,
  second_reason: /^[a-z0-9_.-]{1,72}$/,
  third_reason: /^[a-z0-9_.-]{1,72}$/,
  // Which of a digit, a month name or a person a long summary names (SPEC-081 amendment 5).
  kinds: /^(?:(?:digit|month|person)(?:,(?:digit|month|person)){0,2}|-)$/,
  listed_classes: /^(?:[a-z_]{1,30}(?:,[a-z_]{1,30}){0,6})?$/,
  namespace: /^mdfy-v3-\d{1,6}-$/,
  refs: /^(?:f\d{1,5}:\d{1,12}-\d{1,12}(?:,f\d{1,5}:\d{1,12}-\d{1,12}){0,63})?$/,
  first_range: /^(?:\d{1,12}-\d{1,12}|-)$/,
  // Long sources and the attempt's measurements (SPEC-081, part A): money as a decimal, tallies of `name:count`, the
  // bytes of each block file, and the attempt's session.
  settled_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  ceiling_left_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  cap_left_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  inflight_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  reserved_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  cached_share: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  cost_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  // The USD an answer drew from a provider's subscription allowance (SPEC-099, amendment of 2026-12-12, E5); `-` when none is declared or given.
  allowance_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  charged_upper_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  files: /^(?:[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}(?:,[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}){0,63}|\d{1,12}|-)$/,
  // Window numbers, field IDs and the steps of a quote's normalisation (SPEC-081 amendment 4).
  conflict_windows: /^(?:\d{1,9}(?:,\d{1,9}){0,255}|-)$/,
  silenced_windows: /^(?:\d{1,9}(?:,\d{1,9}){0,255}|-)$/,
  unexplained_fields: /^(?:[A-Za-z0-9_.-]{1,40}(?:,[A-Za-z0-9_.-]{1,40}){0,127}|-)$/,
  // The unit a drop removed (SPEC-081 amendment 6) and the money an attempt may spend.
  item: /^(?:[A-Za-z0-9_.-]{1,40}|-)$/,
  attempt_limit_usd: /^(?:\d{1,3}\.\d{1,9}|-)$/,
  normalized_by: /^(?:(?:entities|quotes|dashes|ellipsis|emphasis|space)(?:,(?:entities|quotes|dashes|ellipsis|emphasis|space)){0,5}|-)$/,
  tool_calls_lead: /^(?:[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}(?:,[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}){0,63}|-)$/,
  tool_calls_child: /^(?:[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}(?:,[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}){0,63}|-)$/,
  read_calls: /^(?:[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}(?:,[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}){0,63}|-)$/,
  block_bytes: /^\d{1,9}(?:,\d{1,9}){0,255}$/,
  session_id: /^(?:(?:main-)?(?:session-)?[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|-)$/,
  // The progress lines of the Harness route (SPEC-081 amendment 3, part 6): a child, its parent, a tool call, a
  // structured window's block, the starts of its edges, the keys a proposal carried and how a spill was detected.
  child_id: /^(?:(?:main-)?(?:session-)?[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|-)$/,
  parent_session_id: /^(?:(?:main-)?(?:session-)?[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|-)$/,
  tool_name: /^(?:read|bash|grep|glob|write|workflow|subagent|subagent_fork|other)$/,
  identity_gap: /^(?:missing_id|conflict|overflow|unverified|-)$/,
  call_id: /^(?:pair_[a-f0-9]{32}|None|-)$/,
  block_id: /^(?:[A-Za-z0-9_.-]{1,40}|-)$/,
  window_edges: /^\d{1,9}(?:,\d{1,9}){0,255}$/,
  levels: /^\d{1,9}(?:,\d{1,9}){0,255}$/,
  recognized: /^(?:[a-z_]{1,30}(?:,[a-z_]{1,30}){0,15})?$/,
  spill_detected_by: /^(?:[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}(?:,[A-Za-z0-9_.\/+-]{1,64}:\d{1,12}){0,63}|-)$/,
  // A status is a count (an HTTP status, a number of statuses) or the word of a session's or a tool's outcome.
  status: /^(?:completed|failed|cancelled|error|interrupted|unknown|malformed)$/
}
const nullableCounters = new Set(["turn", "step", "status", "max_tokens", "input_tokens", "output_tokens", "cached_tokens", "total_input_tokens", "request_bytes", "duration_ms", "proposal_bytes", "previous_epoch", "words_1251", "odd_1251", "words_1252", "odd_1252"])
const versions = new Set(["binding", "docling", "ffprobe_version", "ffmpeg_version"])
const mediaFacts: Readonly<Record<string, ReadonlySet<string>>> = {
  container: new Set(["ogg", "wav", "mp3", "mov", "aac", "flac", "matroska"]),
  media_kind: new Set(["audio", "video"]),
  origin: new Set(["format", "stream", "sample_clock", "opus_packet_clock", "file", "env", "built_in"])
}

type Decoded =
  | { readonly event: { readonly fn: string; readonly block: string; readonly fields: TraceFields; readonly importance: number } }
  | { readonly dropped: string }

/** What a classifier answers for a field it does not accept: the whole line is then dropped. */
export const rejected = Symbol("rejected")

/** Decides, for one `key=value` of a relayed line, the value to keep, or `rejected`. */
export type FieldClassifier = (key: string, value: string, block?: string) => TraceFields[string] | typeof rejected

// The worker can only describe an Enrich pass or a Vision reading. Keep this
// vocabulary separate from legacy codes, and from the search and graph relays.
const providerId = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const providerReasons = new Set([
  "preflight", "budget", "requests", "timeout", "transport", "http_status", "stream_invalid", "stream_cut",
  "provider_refused", "rate_limited", "provider_allowance", "key_refused", "context_length_exceeded", "unknown",
  "model_refused", "model_not_configured", "model_budget", "source_not_authorized", "page_not_authorized",
  "visual_unit_not_authorized", "model_request_invalid", "model_timeout", "model_answer_truncated",
  "egress_not_allowed", "model_abstained", "native_text_repeated", "model_output_limit", "invalid_page_answer",
  "model_answer_invalid", "model_unreachable", "model_unavailable", "model_response_limit", "receipt_missing", "receipt_invalid",
  // A page reading that ended without a request, because of the key.
  "key_missing", "key_file_unsafe", "model_key_refused"
])
const providerFields: Readonly<Record<string, RegExp>> = {
  request_id: providerId,
  provider_stage: /^(?:enrich|vision)$/,
  role: /^generation$/,
  pass_role: /^(?:draft|review)$/,
  job: /^read_pages$/,
  vision_unit: /^(?:picture|page)$/,
  vision_mode: /^(?:scan|mixed|describe|invalid)$/,
  attempt_id: providerId,
  parent_attempt_id: providerId,
  attempt_kind: /^(?:initial|retry)$/,
  provider_outcome: /^(?:ok|refused|failed|timeout|cut|unknown)$/,
  winner_id: providerId,
  pending_attempt_id: providerId
}
const providerBlocks: Readonly<Record<string, ReadonlySet<string>>> = {
  PROVIDER_REQUESTED: new Set(),
  PROVIDER_DISPATCHED: new Set(["attempt_id", "attempt_kind", "parent_attempt_id"]),
  PROVIDER_FINISHED: new Set(["attempt_id", "provider_outcome", "provider_reason", "http_status"]),
  PROVIDER_CLOSED: new Set(["dispatch_count", "provider_outcome", "provider_reason", "winner_id", "pending_attempt_id"])
}
const providerCounts = new Set(["harness_attempt", "ordinal", "vision_call", "page", "picture", "sheet", "slide", "occurrence"])
const providerScope = new Set([
  "request_id", "provider_stage", "role", "pass_role", "job", "vision_unit", "vision_mode",
  ...providerCounts, "diagram_retry"
])
const budgetBlocks = new Set(["HARNESS_MODEL_REQUEST", "HARNESS_MODEL_OUTCOME", "HARNESS_MODEL_REFUSED", "HARNESS_RESERVATION_SHORT"])

function providerField(block: string, key: string, value: string) {
  if (key === "operation" || key === "operation_id" || key === "item_id" || key === "unit") return operation.test(value) ? value : rejected
  if (key === "sha256") return /^[0-9a-f]{64}$/.test(value) ? value : rejected
  if (key === "epoch") return /^\d{1,15}$/.test(value) ? Number(value) : rejected
  if (!providerScope.has(key) && !providerBlocks[block]!.has(key)) return rejected
  if (key === "provider_reason") return providerReasons.has(value) ? value : rejected
  if (key === "diagram_retry") return value === "True" ? true : value === "False" ? false : rejected
  if (key === "http_status") return /^[1-5]\d{2}$/.test(value) ? Number(value) : rejected
  if (key === "dispatch_count") return /^[012]$/.test(value) ? Number(value) : rejected
  if (providerCounts.has(key)) return /^\d{1,9}$/.test(value) ? Number(value) : rejected
  return Object.hasOwn(providerFields, key) && providerFields[key]!.test(value) ? value : rejected
}

/** The pipeline's own fields (the sets above); `configuredModels` are the model names a line may carry. */
function pipelineFields(configuredModels: ReadonlySet<string>): FieldClassifier {
  return (key, value, block) => {
    if (block && Object.hasOwn(providerBlocks, block)) return providerField(block, key, value)
    if (key === "request_id" && block && budgetBlocks.has(block)) return providerId.test(value) ? value : rejected
    if (identifiers.has(key) && (operation.test(value) || (key === "item_id" || key === "submission_id") && value === "-")) {
      return value
    } else if (digests.has(key) && /^(?:[a-f0-9]{64}|-)$/.test(value)) {
      return value
    } else if ((counters.has(key) || key === "previous_epoch") && /^\d{1,15}$/.test(value)) {
      return Number(value)
    } else if (nullableCounters.has(key) && (value === "-" || value === "None")) {
      return null
    } else if (versions.has(key) && /^[A-Za-z0-9._+-]{1,80}$/.test(value)) {
      return value
    } else if (Object.hasOwn(mediaFacts, key) && mediaFacts[key]!.has(value)) {
      return value
    } else if (key === "stage" && /^speech_description_(?:authorization|base|discovery|synthesis|packaging|final_identity)$/.test(value)) {
      return value
    } else if (key === "call_id" && /^call(?:_[A-Za-z0-9]{1,64}|-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/.test(value)) {
      // An older child can still report progress. Never forward its original tool identifier.
      return "-"
    } else if (Object.hasOwn(keyForms, key) && keyForms[key]!.test(value)) {
      return value
    } else if (key === "route" && value === "docling-comparison") {
      return value
    } else if (codes.has(key) && /^(?:[A-Za-z][A-Za-z0-9_]{0,29}|-)$/.test(value)) {
      return value
    } else if (key === "model" && /^(?:[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}|-)$/.test(value) &&
        (value === "-" || configuredModels.has(value))) {
      return value
    } else if (flags.has(key) && (value === "True" || value === "False")) {
      return value === "True"
    }
    return rejected
  }
}

/**
 * A line in the trace format is relayed whole or dropped whole. A line that is not in the format at
 * all (uv's own output, a Python warning) gives undefined and is ignored, not counted. A line longer than
 * `maxRelayedLine` never reaches here: it is reported as RELAY_LINE_TOO_LONG (`readOverlong`).
 */
function decodePipelineTrace(line: string, token: string, classify: FieldClassifier): Decoded | undefined {
  const match = childEvent.exec(line)
  if (match === null) return undefined
  const [, timestamp, importance, fn, block, details] = match
  if (timestamp === undefined || importance === undefined || fn === undefined || block === undefined || details === undefined) {
    return undefined
  }
  const dropped = { dropped: block }
  if (line.includes(token)) return dropped
  const fields: TraceFields = { source: "python", child_timestamp: timestamp }
  for (const fact of details.split(" ")) {
    const [key, value, extra] = fact.split("=")
    if (key === undefined || value === undefined || extra !== undefined || reservedKeys.has(key) || Object.hasOwn(fields, key)) {
      return dropped
    }
    if (block === "CALENDAR_READING" && (!calendarFields.has(key) ||
      (key === "reader" && value !== "utf8") || (key === "outcome" && !calendarOutcomes.has(value)))) return dropped
    const accepted = classify(key, value, block)
    if (accepted === rejected) return dropped
    fields[key] = accepted
  }
  if (!fields.operation && !fields.operation_id) return dropped
  if (block === "CALENDAR_READING" && (fields.events === undefined || fields.outcome === undefined)) return dropped
  return { event: { fn, block, fields, importance: Number(importance) } }
}

/**
 * What is read of a line longer than `maxRelayedLine`: its function and block, and its operation when a whole
 * `operation=` or `operation_id=` field of the right form stands before the cut. No other field and no text: the cut
 * may fall inside any value. A line that is not in the trace format is ignored at any length, as a short one is.
 */
function readOverlong(head: string, token: string): { readonly fn: string; readonly block: string; readonly operation?: string } | undefined {
  const match = childEnvelope.exec(head)
  if (match === null) return undefined
  const [envelope, fn, block] = match
  if (fn === undefined || block === undefined) return undefined
  if (head.includes(token)) return { fn, block }
  const details = head.slice(envelope.length)
  // The last field is cut by the limit, or is followed by text that was not kept: it is not read.
  for (const fact of details.slice(0, Math.max(0, details.lastIndexOf(" "))).split(" ")) {
    const [key, value, extra] = fact.split("=")
    if ((key === "operation" || key === "operation_id") && value !== undefined && extra === undefined && operation.test(value)) {
      return { fn, block, operation: value }
    }
  }
  return { fn, block }
}

/** The longest line of a child's stderr that is decoded; a longer one is reported as RELAY_LINE_TOO_LONG. */
export const maxRelayedLine = 4096

/** When dropped lines are reported: the first at once, later ones at most once in `everyMs`. */
export interface RelayOptions {
  readonly operationId?: string
  /** The fields a line may carry; the pipeline's own when absent. */
  readonly classify?: FieldClassifier
  readonly everyMs?: number
  readonly now?: () => number
  readonly later?: (run: () => void, ms: number) => void
}

export function pipelineStderr(token: string, write: typeof pipelineTrace = pipelineTrace,
  configuredModels: ReadonlySet<string> = new Set(), relay: RelayOptions = {}) {
  const classify = relay.classify ?? pipelineFields(configuredModels)
  const everyMs = relay.everyMs ?? 60_000
  const now = relay.now ?? (() => Date.now())
  const later = relay.later ?? ((run: () => void, ms: number) => { setTimeout(run, ms).unref() })
  const host = relay.operationId === undefined ? {} : { operation_id: relay.operationId }
  let partial = ""
  let length = 0

  // A count of lines reported as one record: the first at once, the rest at most once in `everyMs`.
  const counted = (flush: () => void) => {
    let held = 0
    let lastReport: number | undefined
    let scheduled = false
    const report = () => {
      if (held === 0) return
      flush()
      held = 0
      lastReport = now()
    }
    return {
      held: () => held,
      add: () => {
        held += 1
        if (lastReport === undefined || now() - lastReport >= everyMs) return report()
        if (!scheduled) {
          scheduled = true
          later(() => {
            scheduled = false
            report()
          }, Math.max(0, everyMs - (now() - lastReport)))
        }
      }
    }
  }

  // The count of lines dropped since the last report, and the block of the last one: no key and no value.
  let lastBlock = ""
  const drops = counted(() => write("PipelineProcess", "RELAY_DROPPED", {
    ...host,
    // `block` would give way to the record's own block name (RELAY_DROPPED), so the dropped block keeps its own key.
    dropped_lines: drops.held(), dropped_block: lastBlock
  }, 9))
  const dropOne = (block: string) => {
    lastBlock = block
    drops.add()
  }

  // The count of lines too long to decode since the last report, the length of the longest, and what was read of the
  // last one (`readOverlong`): never a field's text.
  let longest = 0
  let lastLong: ReturnType<typeof readOverlong>
  const longs = counted(() => {
    write("PipelineProcess", "RELAY_LINE_TOO_LONG", {
      ...host,
      long_lines: longs.held(), length: longest, limit: maxRelayedLine,
      long_function: lastLong!.fn, long_block: lastLong!.block,
      ...(lastLong!.operation === undefined ? {} : { long_operation: lastLong!.operation })
    }, 9)
    longest = 0
  })
  const tooLong = (head: string, total: number) => {
    const read = readOverlong(head, token)
    if (read === undefined) return
    lastLong = read
    longest = Math.max(longest, total)
    longs.add()
  }

  return (chunk: Buffer) => {
    // Invalid Unicode is discarded by the event decoder's ASCII envelope and field checks.
    const lines = chunk.toString("utf8").split("\n")
    for (const [index, part] of lines.entries()) {
      // A line longer than the limit keeps only its head, and its whole length is counted.
      length += part.length
      if (partial.length < maxRelayedLine) partial += part.slice(0, maxRelayedLine - partial.length)
      if (index === lines.length - 1) break
      if (length > maxRelayedLine) {
        tooLong(partial, length)
      } else {
        const decoded = decodePipelineTrace(partial, token, classify)
        if (decoded !== undefined && "event" in decoded) {
          write(decoded.event.fn, decoded.event.block, decoded.event.fields, decoded.event.importance)
        } else if (decoded !== undefined) {
          dropOne(decoded.dropped)
        }
      }
      partial = ""
      length = 0
    }
  }
}

/** One thing the supervisor did, for a status screen: the last 50 are kept in memory. */
export interface SupervisorEvent {
  readonly at: string
  readonly event: "start_began" | "ready" | "start_failed" | "exited" | "stopping"
  readonly reason?: string
  readonly exitCode?: number | null
  readonly signal?: string | null
  /** Where `signal` came from: Node's report for the process started, or the wrapper's exit status 128 + a signal. */
  readonly signalFrom?: "process" | "exit_code" | null
}

/**
 * Which signal ended a process (SPEC-031), on POSIX only: the worker runs under `uv run`, so a signal that kills it
 * reaches the host as the wrapper's exit status 128 + the signal's number and Node reports no signal. `exitCode` stays
 * the status as received. Node's own report wins; otherwise a status from 129 to 128 + the highest signal number the
 * platform defines names the signal; otherwise none. The service's own statuses are all below 128 (a module test
 * keeps them so), which makes the reading exact. Windows has no such statuses and is not covered.
 */
export function exitReading(code: number | null, signal: NodeJS.Signals | string | null): Pick<SupervisorEvent, "exitCode" | "signal" | "signalFrom"> {
  if (signal !== null) return { exitCode: code, signal, signalFrom: "process" }
  if (code !== null && code > 128) {
    const numbers = Object.values(osConstants.signals)
    if (code <= 128 + Math.max(...numbers)) {
      const name = Object.entries(osConstants.signals).find(([, number]) => number === code - 128)?.[0]
      if (name !== undefined) return { exitCode: code, signal: name, signalFrom: "exit_code" }
    }
  }
  return { exitCode: code, signal: null, signalFrom: null }
}

type ExitKeys = Pick<SupervisorEvent, "exitCode" | "signal" | "signalFrom">

/** The three keys of a process that has not exited, or never spawned. */
const noExit: ExitKeys = { exitCode: null, signal: null, signalFrom: null }

/** How long a failed start waits for the process it started to be seen exiting (not counted in the backoff). */
const EXIT_WAIT_MS = 1_000

/** Whether the pipeline can be asked: what the supervisor is doing now, kept in memory (SPEC-030, N1). */
export type Phase =
  | { readonly state: "starting" }
  | { readonly state: "ready" }
  | { readonly state: "down"; readonly reason: string }
  | { readonly state: "stopping" }

export interface ReadyPipeline {
  readonly origin: string
  readonly token: string
  readonly pid: number
  readonly launcherPid: number
  readonly models: typeof ModelRoles.Type
  readonly startedAt?: string | undefined
  readonly capabilities?: unknown
}

const moduleDir = fileURLToPath(new URL("../../mdfy-pipeline/", import.meta.url))

// Compare real directory identities along the ancestor chain, including on case-insensitive volumes.
async function contains(parent: string, child: string) {
  const target = await stat(parent, { bigint: true })
  for (let current = child; ; current = dirname(current)) {
    const here = await stat(current, { bigint: true })
    if (here.dev === target.dev && here.ino === target.ino) return true
    if (current === dirname(current)) return false
  }
}

async function ownsProcess(pid: number, group: number, signal: AbortSignal) {
  if (pid <= 0 || pid === process.pid) return false
  const { stdout } = await ps("/bin/ps", ["-o", "pgid=", "-p", String(pid)], { signal, timeout: 2000 })
  return Number(stdout.trim()) === group
}

/** Every process group any supervisor of this server runs now: the shutdown backstop ends them before it exits. */
const everyLiveGroup = new Set<number>()
export function killEveryChild() {
  for (const group of everyLiveGroup) {
    try { process.kill(-group, "SIGKILL") } catch { /* already gone */ }
  }
  everyLiveGroup.clear()
}

function signalGroup(group: number, signal: NodeJS.Signals | 0) {
  try {
    process.kill(-group, signal)
    return true
  } catch (error) {
    // A group whose last process has exited but is not yet reaped refuses the signal with EPERM on macOS.
    const code = (error as NodeJS.ErrnoException).code
    if (code === "ESRCH" || code === "EPERM") return false
    throw error
  }
}

/**
 * The last line of what a failed `uv sync` said, for the log: no path, no long token, no control character, at
 * most 160 characters.
 */
export function syncReason(output: string) {
  const line = output.split("\n").map((part) => part.trim()).filter((part) => part !== "").at(-1)
  if (line === undefined) return undefined
  return line
    .replace(/[^\x20-\x7e]/g, "?")
    .replace(/(?:~|\.{0,2})?\/[^\s:'"]*/g, "<path>")
    .replace(/[A-Za-z0-9_\-+=]{32,}/g, "<redacted>")
    .slice(0, 160)
}

/** The commands that start the worker, and how long each step may take. The tests replace them with stubs. */
export interface BaseLaunch {
  readonly cwd: string
  /** The environment sync, before every start (uv: `uv sync --locked`). */
  readonly sync: readonly [string, ...Array<string>]
  /** The service itself (uv: `uv run --locked --no-sync --no-env-file memory-os serve --instance …`). */
  readonly serve: (instance: string) => readonly [string, ...Array<string>]
  /** The store's migration, between the sync and the service (uv: `uv run --locked --no-sync --no-env-file memory-os migrate --instance …`). */
  readonly migrate: (instance: string) => readonly [string, ...Array<string>]
  /** Optional read-only child handshake before preparing its derived state. */
  readonly capabilities?: readonly [string, ...Array<string>]
  readonly syncLimitMs: number
  /** The migration's own limit; it reads every stored note once, so it must not count against `startupMs`. */
  readonly migrateLimitMs: number
  /** The window of `serve` alone, from its spawn to a valid status. */
  readonly startupMs: number
  /** How long a failed step waits to see the process it started exit; a test shortens or lengthens it. */
  readonly exitWaitMs?: number
}

/**
 * The pipeline's launch: the base and the models file's check, which the pipeline's start cannot go without (uv: `uv run
 * --locked --no-sync --no-env-file memory-os config check --json --defer-env-keys`) and its own limit. The type keeps both required.
 */
export interface Launch extends BaseLaunch {
  readonly check: readonly [string, ...Array<string>]
  readonly checkLimitMs: number
}

/**
 * A child without the models file's check (the search module) is a base launch and nothing more: it reads the file itself
 * through `model_config.py` (SPEC-067), and the pipeline's own check shows its jobs beside the pipeline's.
 */
export type ChildLaunch = BaseLaunch & { readonly check?: undefined; readonly checkLimitMs?: undefined }

export const defaultLaunch: Launch = {
  cwd: moduleDir,
  // The sync first, then the store's migration, each with a limit of its own, so that neither is cut by the service's
  // 30-second window; then the service without a second sync. No `uv run` reads an env file (`--no-env-file`), and the
  // run steps get no `UV_*` (DEC-082): the child gets what `stepEnvironment` gives it, plus what uv itself adds
  // (`UV`, `VIRTUAL_ENV`, `UV_RUN_RECURSION_DEPTH`); uv still reads its own config files.
  sync: ["uv", "sync", "--locked"],
  serve: (instance) => ["uv", "run", "--locked", "--no-sync", "--no-env-file", "memory-os", "serve", "--instance", instance],
  migrate: (instance) => ["uv", "run", "--locked", "--no-sync", "--no-env-file", "memory-os", "migrate", "--instance", instance],
  check: ["uv", "run", "--locked", "--no-sync", "--no-env-file", "memory-os", "config", "check", "--json", "--defer-env-keys"],
  syncLimitMs: 10 * 60_000,
  checkLimitMs: 60_000,
  migrateLimitMs: 10 * 60_000,
  startupMs: 30_000
}

/** The wait before a restart: it doubles after each failed start or exit, and returns to the first after a stable run. */
export interface Backoff {
  readonly firstMs: number
  readonly maxMs: number
  readonly stableMs: number
}

export const defaultBackoff: Backoff = { firstMs: 1_000, maxMs: 60_000, stableMs: 10 * 60_000 }

/**
 * What differs between the children this supervisor can run (the pipeline's worker, the search module): where its
 * instance lives under the data directory, its contract and the variable that carries its token, how its status
 * answer is read, which fields of its log lines are relayed, and the environment it is given. The pipeline's values
 * are the defaults; a second child gives its own through `child`.
 */
export interface ChildKind {
  /** Added to the supervisor's own events as `child`, to tell two supervisors apart in one log. */
  readonly label?: string
  /** The instance's directory under the data directory. */
  readonly directory: string
  readonly contract: string
  readonly tokenVariable: string
  /**
   * The variable that tells `serve` to end when its stdin closes (set to "1"). The host keeps a pipe on that stdin and
   * never writes to it, so the child ends with the host, however the host died.
   */
  readonly exitWithHostVariable?: string
  /** Reads the child's status answer; throws when it is not the contract's. `trace` is what the log says of it. */
  readonly status: (body: unknown) => {
    readonly startedAt?: string | undefined
    readonly models: typeof ModelRoles.Type
    readonly trace: TraceFields
    readonly capabilities?: unknown
  }
  /** The fields a relayed line may carry; the pipeline's own when absent. */
  readonly classify?: FieldClassifier
  /**
   * The steps of one start, in order: `sync`, `config_check` (only a child that reads the models file has it), `migrate`
   * (the child's preparation of its store) and `serve`. A child without `config_check` goes from the sync to its
   * preparation and relays through its own classifier alone.
   */
  readonly steps: ReadonlyArray<Step>
  /**
   * The environment of one step, from the host's: a pure function that returns the names it holds with it. The door
   * token reaches `serve` alone, as `extras.doorToken`; the child's kind puts it in its own variable.
   */
  readonly environment: (
    step: Step, source: NodeJS.ProcessEnv, extras?: StepExtras
  ) => { readonly env: Record<string, string>; readonly names: ReadonlyArray<string> }
  /** Called once for each spawn of the service, just before it, with the host's environment and the supervisor's log; the pipeline's has none. */
  readonly onSpawn?: (source: NodeJS.ProcessEnv, trace: typeof pipelineTrace) => void
}

export const pipelineChild: ChildKind = {
  directory: "mdfy-pipeline",
  contract,
  tokenVariable: "MEMORY_OS_DOOR_TOKEN",
  exitWithHostVariable: "MEMORY_OS_EXIT_WITH_HOST",
  status: (body) => {
    const status = statusBody(body)
    return {
      startedAt: status.started_at,
      models: status.models,
      trace: {
        models: Number(status.models.page) + Number(status.models.text),
        page_model: status.models.page, text_model: status.models.text, worker_state: status.workers[0].state
      }
    }
  },
  steps: ["sync", "config_check", "migrate", "serve"],
  // The allow-list of PipelineEnvironment.ts holds no `SEARCH_*` name for any step.
  environment: stepEnvironment
}

/** What the host holds of the worker's supervisor: its phase, and a close that ends it. */
export interface PipelineProcess {
  /** The supervisor's phase, from memory. */
  readonly phase: () => Phase
  /** This server process's start, the current worker's, how many workers it started and the last 50 events. */
  readonly health: () => {
    readonly serverStartedAt: string
    readonly workerStartedAt: string | null
    readonly starts: number
    readonly events: ReadonlyArray<SupervisorEvent>
  }
  readonly close: () => Promise<void>
  /** The service stopped for a repeating failure (SPEC-324, B3): the last code and counts; null while it is not stopped. */
  readonly stopped?: () => StoppedService | null
  /** Clears `stopped` and allows one new start; false when the service was not stopped. */
  readonly resume?: () => boolean
}

export interface StoppedService {
  readonly code: string
  readonly failedStarts: number
  readonly at: string
}

/** The failed-start bound of a supervisor: this many failed starts with one reason inside the window stop it. */
export interface StopBound {
  readonly failedStarts: number
  readonly windowMs: number
}
export const defaultStopBound: StopBound = { failedStarts: 5, windowMs: 30 * 60_000 }

/**
 * Decides when a run of failed starts is a repeating failure: `bound.failedStarts` consecutive failed starts with the
 * same reason, the first no older than the window. A success or another reason starts the count again.
 */
export function failureCounter(bound: StopBound) {
  let run: Array<{ readonly reason: string; readonly at: number }> = []
  return {
    /** Records a failed start; true when the bound is reached. */
    failed(reason: string, at: number): boolean {
      if (run.length > 0 && run[run.length - 1]!.reason !== reason) run = []
      run.push({ reason, at })
      run = run.filter((entry) => at - entry.at <= bound.windowMs)
      return run.length >= bound.failedStarts
    },
    reset() { run = [] },
    count: () => run.length
  }
}

/**
 * The supervisor of a pipeline the host was told not to run (`PIPELINE_DISABLED`): it starts no service, syncs no environment and never
 * starts anything again. Its phase is `down` with the reason `disabled` for as long as the host runs, and it says so in the log once.
 *
 * The workspace's store, when there is one, is still brought to this release's schema, once: the check after an update reads the shape of
 * every store, and no service will open this one. The installed interpreter does it; a failure is logged, and the host goes on.
 */
export function disabledPipelineProcess(workspace?: string, store?: {
  readonly dataDir: string
  readonly env?: NodeJS.ProcessEnv | undefined
  readonly launch?: Pick<Launch, "cwd" | "migrate" | "migrateLimitMs">
}): PipelineProcess {
  const operationId = randomUUID()
  const log = traceFor(workspace)
  const trace = (block: string, fields: TraceFields = {}, importance = 8) =>
    log("PipelineProcess", block, { operation_id: operationId, ...fields }, importance)
  trace("PIPELINE_DISABLED", { reason: "disabled" })
  let phase: Phase = { state: "down", reason: "disabled" }
  const serverStartedAt = new Date().toISOString()
  const stop = new AbortController()

  const migrate = (instance: string, launch: Pick<Launch, "cwd" | "migrate" | "migrateLimitMs">) => new Promise<void>((resolve) => {
    const started = performance.now()
    const [command, ...args] = launch.migrate(instance)
    const { env, names } = stepEnvironment("migrate", store?.env ?? process.env)
    trace("STEP_ENVIRONMENT", { step: "migrate", names: `[${names.join(",")}]` })
    const limit = AbortSignal.timeout(launch.migrateLimitMs)
    // One process and no launcher around it. SQLite undoes a migration that was cut, so it needs no grace either.
    const child = spawn(command, args, {
      cwd: launch.cwd, env, stdio: ["ignore", "ignore", "pipe"], signal: AbortSignal.any([stop.signal, limit]), killSignal: "SIGKILL"
    })
    child.stderr.on("data", pipelineStderr(randomBytes(32).toString("hex"), log, new Set(), { operationId }))
    trace("MIGRATE_STARTED", { launcher_pid: child.pid })
    child.once("error", () => undefined)   // `close` follows it, for an interpreter that is not there too
    child.once("close", (code, signal) => {
      if (code === 0) trace("MIGRATED", { launcher_pid: child.pid, elapsed_ms: Math.round(performance.now() - started) })
      else {
        const reason = stop.signal.aborted ? "stopped" : limit.aborted ? "migration_timeout" : code === 3 ? "instance_in_use" : "migration_failed"
        trace("MIGRATE_EXIT", { launcher_pid: child.pid, exit_code: code, signal, reason }, 10)
      }
      resolve()
    })
  })
  const instance = store === undefined ? undefined : join(store.dataDir, pipelineChild.directory)
  const migrated = instance !== undefined && existsSync(join(instance, "door.sqlite3")) ? migrate(instance, store?.launch ?? localLaunch()) : undefined

  return {
    phase: () => phase,
    health: () => ({ serverStartedAt, workerStartedAt: null, starts: 0, events: [] }),
    close: async () => {
      phase = { state: "stopping" }
      stop.abort()
      await migrated
    }
  }
}

/**
 * The pipeline's worker (no `child`) is started with the pipeline's `Launch`, whose check is required by the type. A
 * child given brings its own kind and a launch that may have no check; the start refuses one whose steps need it.
 */
export type StartLaunch =
  | { readonly child?: undefined; readonly launch?: Launch }
  | { readonly child: ChildKind; readonly launch: Launch | ChildLaunch }

const installedPython = join(moduleDir, ".venv/bin/python")
const isolated = ["-I", "-B"] as const

// Lock the three open directories in place. The server retains the
// descriptors, and the lock, after the isolated helper exits.
export function runStoreLock(files: ReadonlyArray<number>): void {
  execFileSync(installedPython, ["-IB", "-c", "import fcntl; [fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB) for fd in (3,4,5)]"], {
    env: {}, stdio: ["ignore", "ignore", "pipe", ...files], timeout: 30000
  })
}

// Run the installed graph setup helper before building the workspace.
// No shell, ambient environment, caller-supplied command or Python switches.
// The caller validates the private JSON response and suppresses raw failures.
export function runSetupGraph(input: string): string {
  const script = fileURLToPath(new URL("KwizGraph.py", import.meta.url))
  return execFileSync(installedPython, [...isolated, script], {
    input, env: {}, encoding: "utf8", stdio: "pipe", timeout: 30000, maxBuffer: 16 * 1024 * 1024
  })
}

// Isolated rendering for an already validated citation (SPEC-328, B1). The request alone is on the worker's standard input; the
// original is the verified descriptor, given as number 3 and read-only, so what was hashed is what is read. A clip needs more time
// than a page, a picture or a paragraph. The caller's cancellation signal ends the worker with SIGTERM, and the worker ends ffmpeg.
export const citationSeconds = { media: 25, other: 8 } as const
export function runCitationPreview<R extends { readonly kind: string }>(request: R, original: number | undefined, path: string | undefined, signal: AbortSignal) {
  const script = join(moduleDir, "src/memory_os/citation.py")
  const stdio: Array<"pipe" | "ignore" | number> = ["pipe", "pipe", "ignore"]
  if (original !== undefined) stdio.push(original)
  return new Promise<string | undefined>((resolve) => {
    const seconds = request.kind === "media" ? citationSeconds.media : citationSeconds.other
    let output = ""
    let over = false
    const worker = spawn(installedPython, [...isolated, script], { signal, timeout: seconds * 1000, env: { PATH: path }, stdio })
    worker.stdout!.setEncoding("utf8")
    worker.stdout!.on("data", (chunk: string) => {
      output += chunk
      if (output.length > 6_000_000 && !over) {
        over = true
        worker.kill("SIGTERM")
      }
    })
    worker.on("error", () => resolve(undefined))
    worker.on("close", (code) => resolve(code === 0 && !over ? output : undefined))
    worker.stdin!.on("error", () => resolve(undefined))
    worker.stdin!.end(JSON.stringify(request) + "\n")
  })
}

function localLaunch(): Launch {
  const cli = (...args: string[]): readonly [string, ...Array<string>] =>
    [installedPython, ...isolated, "-m", "memory_os.cli", ...args]
  return {
    ...defaultLaunch,
    check: cli("config", "check", "--json", "--defer-env-keys"),
    migrate: (instance) => cli("migrate", "--instance", instance),
    serve: (instance) => cli("serve", "--instance", instance)
  }
}

export function startPipelineProcess(options: StartLaunch & {
  readonly conversion?: Conversion | undefined
  readonly dataDir: string
  readonly blobDir: string
  /** The models file's check has been read at a start: whether a page or text job is configured (the queue's document limit). */
  readonly configured?: (
    modelsConfigured: boolean,
    /** The `extract_graph` row of the same check, and the model names it listed (SPEC-069 amendment 32): what the graph button rests on. */
    graph?: {
      readonly row: ExtractGraphJob | undefined
      readonly models: ReadonlySet<string>
      /** The whole check decoded for the Models page, and the time it was read (SPEC-092). */
      readonly page: ModelsCheck
      readonly at: Date
    }
  ) => void
  /** The check failed, or a start was refused after it (a key variable missing): the Models page says `check_failed` (SPEC-092). */
  readonly checkFailed?: (reason: "invalid_model_config" | "model_config_check_failed", at: Date, refusals?: ReadonlyArray<ConfigRefusal>) => void
  /** `capabilities`: what the program said of itself; `undefined` when it was not asked, `null` when the question failed or timed out (not known). */
  readonly migration?: (instance: string, capabilities: string | undefined | null) => Promise<readonly [string, ...Array<string>]>
  readonly ready: (ready: ReadyPipeline) => void
  /** The worker is gone: it exited after it was ready, or it failed to start. A restart follows. */
  readonly exited: (reason: string) => void
  readonly backoff?: Backoff
  /** Failed starts that stop the supervisor (SPEC-324, B3); the default is 5 within 30 minutes. */
  readonly stopBound?: StopBound
  /** The service stopped for a repeating failure; the host records the diagnostic. */
  readonly stoppedRepeating?: (stopped: StoppedService) => void
  readonly sleep?: (ms: number, signal: AbortSignal) => Promise<void>
  readonly env?: NodeJS.ProcessEnv
  /** The clock that measures how long a worker stayed ready, in milliseconds; a test gives its own. */
  readonly now?: () => number
  /** The workspace this child serves: every line of the supervisor and of the child's relay names it (SPEC-102). */
  readonly workspace?: string
}): PipelineProcess {
  const now = options.now ?? (() => performance.now())
  const conversion = options.conversion
  const launch: Launch | ChildLaunch = conversion ? localLaunch() : options.launch ?? defaultLaunch
  const kind = options.child ?? pipelineChild
  if (kind.steps.includes("config_check") && launch.check === undefined) throw new Error("a child with a config_check step needs a launch with the check")
  const readyLine = readyLineFor(kind.contract)
  const backoff = options.backoff ?? defaultBackoff
  const sleep = options.sleep ?? ((ms: number, signal: AbortSignal) => delay(ms, undefined, { signal }).then(() => undefined))
  const operationId = randomUUID()
  const stop = new AbortController()
  const log = traceFor(options.workspace)
  const trace = (block: string, fields: TraceFields = {}, importance = 8) =>
    log("PipelineProcess", block, {
      operation_id: operationId, ...(kind.label === undefined ? {} : { child: kind.label }), ...fields
    }, importance)
  let policyRefused = false
  const counter = failureCounter(options.stopBound ?? defaultStopBound)
  let stoppedAt: StoppedService | null = null
  let resumeWake: (() => void) | undefined
  // After a resume exactly one start is allowed: if it fails, the service stops again at once.
  let resumed = false
  const verify = (step: Parameters<Conversion["verify"]>[0]) => {
    try {
      conversion?.verify(step)
    } catch {
      policyRefused = true
      throw new Error("worker_binding")
    }
  }
  const groups = new Map<number, Promise<void>>()
  // The process groups that run now: shutdown stops them.
  const live = new Set<number>()
  let stopping = false
  let starts = 0
  // `starting` until the first start ends and again from a ready worker's exit; `down` with the latest failed
  // start's reason through the waits and retries until a start reaches `ready`.
  let phase: Phase = { state: "starting" }
  const serverStartedAt = new Date().toISOString()
  const history: Array<SupervisorEvent> = []
  let workerStartedAt: string | null = null
  const note = (event: SupervisorEvent["event"], more: Omit<SupervisorEvent, "at" | "event"> = {}) => {
    history.push({ at: new Date().toISOString(), event, ...more })
    if (history.length > 50) history.shift()
  }
  let syncDetail: string | undefined

  // Stop one process group the way the host always has: SIGTERM, ten seconds of grace, then SIGKILL.
  const terminate = (group: number, workerPid?: number) => {
    const known = groups.get(group)
    if (known !== undefined) return known
    const done = (async () => {
      const started = performance.now()
      if (signalGroup(group, "SIGTERM")) {
        trace("TERMINATE", { launcher_pid: group, worker_pid: workerPid, signal: "SIGTERM" })
      }
      while (signalGroup(group, 0) && performance.now() - started < 10_000) await delay(25)
      if (signalGroup(group, "SIGKILL")) {
        trace("FORCED_CLEANUP", { launcher_pid: group, worker_pid: workerPid, signal: "SIGKILL" }, 10)
        while (signalGroup(group, 0) && performance.now() - started < 12_000) await delay(25)
      }
      const surviving = signalGroup(group, 0)
      trace(surviving ? "CLEANUP_FAILED" : "TEARDOWN", {
        launcher_pid: group, worker_pid: workerPid,
        elapsed_ms: Math.round(performance.now() - started),
        reason: surviving ? "group_survived" : undefined
      }, surviving ? 10 : 8)
    })().catch(() => trace("CLEANUP_FAILED", { launcher_pid: group, worker_pid: workerPid, reason: "signal_failed" }, 10))
    groups.set(group, done)
    void done.finally(() => groups.delete(group))
    return done
  }

  // One named environment per step, from the child's kind; the names it holds, never a value, go to the log.
  const environment = (step: Step, extras: StepExtras = {}) => {
    if (conversion) {
      const env: Record<string, string> = {
        MEMORY_OS_KWIZ_OFFLINE: "1", MEMORY_OS_KWIZ_TEXT_SHA256: conversion.hash, KOS_MODELS_CONFIG: conversion.config
      }
      if (step === "serve") {
        env.MEMORY_OS_DOOR_TOKEN = extras.doorToken!
        env.MEMORY_OS_EXIT_WITH_HOST = "1"
      }
      trace("STEP_ENVIRONMENT", { step, names: `[${Object.keys(env).sort().join(",")}]` })
      return env
    }
    const given = kind.environment(step, options.env ?? process.env, extras)
    const env = step === "serve" && kind.exitWithHostVariable !== undefined ? { ...given.env, [kind.exitWithHostVariable]: "1" } : given.env
    trace("STEP_ENVIRONMENT", { step, names: `[${Object.keys(env).sort().join(",")}]` })
    return env
  }

  // Wait up to `EXIT_WAIT_MS` for `seen` (the exit of the process a failed step started), unless the host is stopping.
  const awaitExit = async (seen: Promise<unknown>) => {
    if (stopping || stop.signal.aborted) return
    const cancel = new AbortController()
    await Promise.race([
      seen,
      delay(launch.exitWaitMs ?? EXIT_WAIT_MS, undefined, { signal: AbortSignal.any([stop.signal, cancel.signal]) }).catch(() => undefined)
    ])
    cancel.abort()
  }

  // A start step that must end before the next begins (`uv sync --locked`, then the migration), in a process group of
  // its own, with a limit of its own. Resolves to the reason it failed, or undefined, with the exit of that process (all
  // null when it has not exited by the time of the report or never spawned).
  const runStep = async (step: {
    readonly command: readonly [string, ...Array<string>]
    readonly limitMs: number
    readonly name: "ENVIRONMENT_SYNC" | "CONFIG_CHECK" | "CAPABILITIES" | "MIGRATE"
    /** The event of a step that ended cleanly. */
    readonly done: "ENVIRONMENT_SYNCED" | "CONFIG_CHECKED" | "CAPABILITIES_READ" | "MIGRATED"
    readonly env: Record<string, string>
    /** Read the step's stdout (at most `checkOutputLimit` bytes; more fails the step) and return it. */
    readonly capture?: boolean
    readonly failed: string
    readonly timedOut: string
    /** A reason for a particular exit status, where it is not the general one (the migration's 3: instance in use). */
    readonly byStatus?: Readonly<Record<number, string>>
    /** Relay the step's own trace lines (the migration's `MIGRATION_*` events) into the server log, as for `serve`. */
    readonly relay?: boolean
  }): Promise<{ readonly failed: string | undefined; readonly exit: ExitKeys; readonly stdout: string }> => {
    const started = performance.now()
    syncDetail = undefined
    const [command, ...args] = step.command
    const child = spawn(command, args, {
      cwd: launch.cwd, detached: true, env: step.env, stdio: ["ignore", step.capture === true ? "pipe" : "ignore", "pipe"]
    })
    // The last of the tool's own words says why a step failed (a lock that is out of date, no network); only a
    // bounded, cleaned tail is ever logged.
    let tail = ""
    child.stderr?.on("data", (chunk: Buffer) => { tail = (tail + chunk.toString("utf8")).slice(-2_000) })
    // The migration has no token to keep out of the log; the relay's check needs one, so it gets a fresh unused one.
    if (step.relay === true) {
      child.stderr?.on("data", pipelineStderr(randomBytes(32).toString("hex"), log, new Set(), {
        operationId, ...(kind.classify === undefined ? {} : { classify: kind.classify })
      }))
    }
    const group = child.pid
    if (group !== undefined) { live.add(group); everyLiveGroup.add(group) }
    trace(`${step.name}_STARTED`, { launcher_pid: group })
    const limit = AbortSignal.any([stop.signal, AbortSignal.timeout(step.limitMs)])
    let exit: ExitKeys | undefined
    let seenExit: () => void = () => undefined
    const exitSeen = new Promise<void>((resolve) => { seenExit = resolve })
    let output = Buffer.alloc(0)
    let overflowed = false
    // The exit can be seen before the last of the output is read: a clean exit waits for the stream to end.
    const drained = new Promise<void>((resolve) => {
      if (child.stdout === null) return resolve()
      child.stdout.once("close", () => resolve())
    })
    const outcome = await new Promise<string | undefined>((resolve) => {
      const onOutput = (chunk: Buffer) => {
        output = Buffer.concat([output, chunk])
        if (output.length <= checkOutputLimit) return
        // Once: stop reading, say so, and end the step at once; its process is stopped with the group below, without the
        // wait a failed step gives to be seen exiting.
        output = Buffer.alloc(0)
        overflowed = true
        child.stdout?.off("data", onOutput)
        child.stdout?.destroy()
        trace(`${step.name}_OUTPUT_TOO_LONG`, { launcher_pid: group, limit: checkOutputLimit }, 10)
        resolve(step.failed)
      }
      child.stdout?.on("data", onOutput)
      child.once("error", () => resolve(step.failed))
      child.once("exit", (code, signal) => {
        exit = exitReading(code, signal)
        seenExit()
        if (code === 0) return void drained.then(() => resolve(undefined))
        // The models file's check says why in its own relayed lines; the tail of its stderr is not logged.
        syncDetail = conversion || step.name === "CONFIG_CHECK" ? undefined : syncReason(tail)
        trace(`${step.name}_EXIT`, { launcher_pid: group, exit_code: code, signal, detail: syncDetail }, 10)
        resolve(code !== null ? step.byStatus?.[code] ?? step.failed : step.failed)
      })
      const cancel = () => resolve(stop.signal.aborted ? "stopped" : step.timedOut)
      if (limit.aborted) cancel()
      else limit.addEventListener("abort", cancel, { once: true })
    })
    // A step that failed without its exit seen yet (a limit reached, a process still running) gets a moment to be
    // seen exiting, before the host's own termination of it, which is part of the stop and is not recorded.
    if (outcome !== undefined && exit === undefined && group !== undefined && !overflowed) await awaitExit(exitSeen)
    // What the report says is fixed here, before the host ends the process itself.
    const reported: ExitKeys = exit ?? noExit
    if (group !== undefined) {
      // A step that ended cleanly has nothing left to stop.
      if (outcome !== undefined) await terminate(group)
      { live.delete(group); everyLiveGroup.delete(group) }
    }
    if (outcome === undefined) {
      trace(step.done, { launcher_pid: group, elapsed_ms: Math.round(performance.now() - started) })
    }
    return { failed: outcome, exit: reported, stdout: output.toString("utf8") }
  }

  const syncEnvironment = () => runStep({
    command: launch.sync, limitMs: launch.syncLimitMs, name: "ENVIRONMENT_SYNC", done: "ENVIRONMENT_SYNCED", env: environment("sync"),
    failed: "environment_sync_failed", timedOut: "environment_sync_failed"
  })

  // One start of the service. Resolves to how long it was ready (undefined when it never was).
  const startService = async (): Promise<number | undefined> => {
    // The window of `serve` alone: it opens after the migration, which has its own limit.
    let startup: AbortSignal = stop.signal
    const token = randomBytes(32).toString("hex")
    let group: number | undefined
    let workerPid: number | undefined
    let ready = false
    let readyAt: number | undefined
    let reason = "instance_setup_failed"
    let exitedWith: ExitKeys | undefined
    let exitedSeen: Promise<unknown> | undefined
    // The model names the relay may show: what the check of this start said, none before it.
    let models: ReadonlySet<string> = new Set()
    try {
      verify("check")
      const instancePath = join(await realpath(options.dataDir), kind.directory)
      const blobDir = await realpath(options.blobDir)
      // Resolve before creation to catch a blob store that owns the proposed instance path.
      const parent = dirname(instancePath)
      if (await contains(blobDir, parent)) {
        reason = "overlapping_storage"
        throw new Error(reason)
      }
      if (!conversion) await mkdir(instancePath, { recursive: true })
      const instance = await realpath(instancePath)
      if (await contains(blobDir, instance) || await contains(instance, blobDir)) {
        reason = "overlapping_storage"
        throw new Error(reason)
      }
      startup.throwIfAborted()
      // What the models file says, read by the pipeline itself (SPEC-064): exit 2 is a refusal of the file, which the
      // step's relayed stderr has already named; any other failure, or an answer that is not the one JSON object, is
      // `model_config_check_failed`. The host never parses the file and never resolves a key.
      const configPath = conversion?.config ?? join(await realpath(options.dataDir), "models.toml")
      // A child without the step (the search module reads the file itself, through `model_config.py`) goes straight to its
      // preparation; both children get the same `configPath`.
      let envNames: ReadonlyArray<string> = []
      if (kind.steps.includes("config_check")) {
        const checking = await runStep({
          command: launch.check as NonNullable<typeof launch.check>, limitMs: launch.checkLimitMs ?? 0, name: "CONFIG_CHECK", done: "CONFIG_CHECKED",
          env: environment("config_check", { configPath }), capture: true,
          failed: "model_config_check_failed", timedOut: "model_config_check_failed", byStatus: { 2: "invalid_model_config" }, relay: true
        })
        if (checking.failed !== undefined) {
          reason = checking.failed
          exitedWith = checking.exit
          if (reason === "invalid_model_config") options.checkFailed?.(reason, new Date(), decodeRefusals(checking.stdout))
          else options.checkFailed?.("model_config_check_failed", new Date())
          throw new Error(reason)
        }
        const checked = decodeModelConfigCheck(checking.stdout)
        if (checked === undefined) {
          reason = "model_config_check_failed"
          options.checkFailed?.(reason === "invalid_model_config" ? "invalid_model_config" : "model_config_check_failed", new Date())
          trace("CONFIG_CHECK_INVALID", { reason }, 10)
          throw new Error(reason)
        }
        if (conversion && (checked.page.sha256 !== conversion.hash || checked.envNames.length > 0 ||
            checked.page.layer !== "owner" || !checked.page.nothingLeaves)) {
          reason = "invalid_model_config"
          options.checkFailed?.("invalid_model_config", new Date())
          throw new Error(reason)
        }
        models = checked.models
        options.configured?.(checked.modelsConfigured, {
          row: checked.extractGraph, models: checked.models, page: checked.page, at: new Date()
        })
        envNames = checked.envNames
        // A variable that the models file names for a key and that is not set stops only the jobs of its provider: the worker says so
        // (`MODEL_KEY_WAITING`) and goes on. Without a file the settings of the one model are variables themselves, the key's among them,
        // and an incomplete set refuses the start here (names only).
        const hostEnvironment = options.env ?? process.env
        const missing = checked.page.origin === "file" ? undefined : checked.envNames.find((name) => (hostEnvironment[name] ?? "") === "")
        if (missing !== undefined) {
          reason = "invalid_model_config"
          options.checkFailed?.("invalid_model_config", new Date(), [{ reason: "key_missing", provider: null }])
          trace("MODEL_CONFIG_REFUSED", { reason: "key_missing", variable: missing }, 10)
          throw new Error(reason)
        }
      }
      // The store's migration, outside the service's window. A failure or timeout is this start's failure, with the
      // exit of the migrate process.
      let capabilities: string | undefined | null
      if (options.migration !== undefined && launch.capabilities !== undefined) {
        const probe = await runStep({
          command: launch.capabilities, limitMs: 10_000, name: "CAPABILITIES", done: "CAPABILITIES_READ",
          env: environment("migrate"), capture: true, failed: "capabilities_unavailable", timedOut: "capabilities_unavailable"
        })
        capabilities = probe.failed === undefined ? probe.stdout : null
      }
      stop.signal.throwIfAborted()
      verify("migrate")
      const migration = await runStep({
        command: options.migration === undefined ? launch.migrate(instance) : await options.migration(instance, capabilities),
        limitMs: launch.migrateLimitMs, name: "MIGRATE", done: "MIGRATED", env: environment("migrate"),
        failed: "migration_failed", timedOut: "migration_timeout", byStatus: { 3: "instance_in_use" }, relay: true
      })
      if (migration.failed !== undefined) {
        reason = conversion && migration.exit.exitCode === 6 ? "invalid_model_config" : migration.failed
        exitedWith = migration.exit
        throw new Error(reason)
      }
      verify("migrated")
      startup = AbortSignal.any([stop.signal, AbortSignal.timeout(launch.startupMs)])
      reason = "spawn_failed"
      // A separate POSIX process group lets us stop both uv and its Python descendants.
      verify("serve")
      const [command, ...args] = launch.serve(instance)
      const child: ChildProcess = spawn(command, args, {
        cwd: launch.cwd,
        detached: true,
        // The pipe on stdin is never written to and never closed while this process lives: its end is the child's cue to stop.
        env: environment("serve", { configPath, doorToken: token, envNames }),
        stdio: ["pipe", "pipe", "pipe"]
      })
      group = child.pid
      if (group !== undefined) { live.add(group); everyLiveGroup.add(group) }
      kind.onSpawn?.(options.env ?? process.env, log)
      trace("SPAWN", { launcher_pid: group })
      const exited = new Promise<string>((resolve) => {
        child.once("error", () => resolve("spawn_failed"))
        child.once("exit", (code, signal) => {
          trace("CHILD_EXIT", { launcher_pid: group, worker_pid: workerPid, exit_code: code, signal })
          exitedWith = exitReading(code, signal)
          if (ready && !stopping) {
            note("exited", { reason: code === 4 ? "worker_aborted" : "child_exited", ...exitedWith })
            workerStartedAt = null
          }
          resolve(code === 3 && !ready ? "instance_in_use" : code === 6 && !ready ? "invalid_model_config" : code === 4 ? "worker_aborted" : "child_exited")
        })
      })
      exitedSeen = exited
      child.stderr!.on("data", pipelineStderr(token, log, models, {
        operationId, ...(kind.classify === undefined ? {} : { classify: kind.classify })
      }))

      reason = "invalid_readiness"
      const line = new Promise<string>((resolve, reject) => {
        let buffer = ""
        const output = (chunk: Buffer) => {
          buffer += chunk.toString("utf8")
          if (buffer.length > 4096) {
            child.stdout!.off("data", output)
            reject(new Error("ready_line_too_long"))
          } else if (buffer.includes("\n")) {
            child.stdout!.off("data", output)
            resolve(buffer.slice(0, buffer.indexOf("\n")))
          }
        }
        child.stdout!.on("data", output)
      })
      const readReady = async () => {
        const record = readyLine(JSON.parse(await line))
        const port = /^http:\/\/127\.0\.0\.1:([1-9][0-9]{0,4})$/.exec(record.url)?.[1]
        if (port === undefined || Number(port) > 65535 || group === undefined ||
          // The direct interpreter is itself the process-group leader.
          (conversion ? record.pid !== child.pid : !await ownsProcess(record.pid, group, startup))) throw new Error("invalid_ready")
        startup.throwIfAborted()
        workerPid = record.pid
        trace("READY_VALIDATED", { launcher_pid: group, worker_pid: workerPid, port: Number(port) })
        reason = "status_failed"
        const response = await fetch(new URL("/v1/status", record.url), {
          headers: { Authorization: `Bearer ${token}` }, redirect: "error",
          signal: AbortSignal.any([startup, AbortSignal.timeout(10_000)])
        })
        if (!response.ok) throw new Error("status_unavailable")
        const status = kind.status(await response.json())
        trace("WORKER_STATUS", { launcher_pid: group, worker_pid: workerPid, status: response.status, ...status.trace })
        return { origin: record.url, token, pid: record.pid, launcherPid: group, models: status.models,
          startedAt: status.startedAt, capabilities: status.capabilities }
      }
      const bounded = new Promise<string>((resolve) => {
        const cancel = () => resolve(stop.signal.aborted ? "stopped" : "startup_timeout")
        if (startup.aborted) cancel()
        else startup.addEventListener("abort", cancel, { once: true })
      })
      const origin = await Promise.race([readReady(), bounded, exited])
      if (typeof origin === "string") {
        reason = origin
        throw new Error(reason)
      }
      ready = true
      readyAt = now()
      if (!stopping) {
        phase = { state: "ready" }
        workerStartedAt = origin.startedAt ?? null
        note("ready")
      }
      options.ready(origin)
      reason = await exited
      if (!stopping) {
        phase = { state: "starting" }
        options.exited(reason)
      }
    } catch {
      if (policyRefused) reason = "worker_binding"
      if (startup.aborted && !stop.signal.aborted) reason = "startup_timeout"
      if (!stopping) {
        phase = { state: "down", reason }
        // The worker may have died just before the failure was seen (a status read that failed, a start that timed
        // out): give its exit up to a second to be seen, so the event carries it. All three keys are null for a worker
        // that is still running or never spawned. The wait is not part of the backoff delay.
        if (exitedWith === undefined && group !== undefined && exitedSeen !== undefined) await awaitExit(exitedSeen)
      }
      if (!stopping) {
        if (conversion && (reason === "invalid_model_config" || reason === "instance_in_use" ||
            exitedWith?.exitCode === 6)) policyRefused = true
        note("start_failed", { reason, ...(exitedWith ?? noExit) })
        trace("STARTUP_FAILED", { reason, launcher_pid: group, worker_pid: workerPid }, 10)
        options.exited(reason)
      }
    } finally {
      if (group !== undefined) {
        await terminate(group, workerPid)
        { live.delete(group); everyLiveGroup.delete(group) }
      }
    }
    return readyAt === undefined ? undefined : now() - readyAt
  }

  // Start, and start again after every failed start or exit, with a wait that doubles up to a limit.
  const supervise = async () => {
    let wait = backoff.firstMs
    while (!stopping) {
      starts += 1
      trace("START_BEGUN", { start: starts })
      note("start_began")
      const { failed, exit } = conversion ? { failed: undefined, exit: noExit } : await syncEnvironment()
      let readyFor: number | undefined
      if (failed === undefined) readyFor = await startService()
      else if (!stopping) {
        phase = { state: "down", reason: failed }
        note("start_failed", { reason: failed, ...exit })
        trace("STARTUP_FAILED", { reason: failed, detail: syncDetail }, 10)
        options.exited(failed)
      }
      if (stopping) return
      if (readyFor !== undefined && readyFor >= backoff.stableMs) {
        wait = backoff.firstMs
        counter.reset()
        resumed = false
      }
      if (readyFor !== undefined) resumed = false
      if (!(readyFor !== undefined && readyFor >= backoff.stableMs)) {
        const code = phase.state === "down" ? phase.reason : "child_exited"
        // SPEC-324, Amendment 1, C4: a protected profile stops and resumes like any install. A refusal of the binding or
        // policy stops at once, whatever the count (a resume verifies again); any other failed start is counted.
        const refused = conversion !== undefined && policyRefused
        if (counter.failed(code, now()) || resumed || refused) {
          stoppedAt = { code, failedStarts: refused ? 1 : Math.max(counter.count(), 1), at: new Date().toISOString() }
          if (refused) {
            phase = { state: "down", reason: conversionRestartPrefix + code }
            trace("CONVERSION_STOPPED", {
              reason: code, recovery: "Restore the installed worker and matching store, then press Resume service. A policy file or store put back as a new file fails its identity check: use the documented restore."
            }, 10)
          } else {
            phase = { state: "down", reason: "repeating_failure" }
            trace("SERVICE_STOPPED_REPEATING", { code, failed_starts: stoppedAt.failedStarts }, 10)
          }
          note("start_failed", { reason: refused ? conversionRestartPrefix + code : "repeating_failure" })
          options.stoppedRepeating?.(stoppedAt)
          await new Promise<void>((resolve) => {
            resumeWake = resolve
            stop.signal.addEventListener("abort", () => resolve(), { once: true })
          })
          resumeWake = undefined
          if (stopping) return
          stoppedAt = null
          counter.reset()
          resumed = true
          policyRefused = false   // the one start after a resume verifies again
          wait = backoff.firstMs
          phase = { state: "starting" }
          trace("SERVICE_RESUMED", { start: starts + 1 }, 9)
          continue
        }
      }
      trace("CHILD_RESTART_SCHEDULED", { delay_ms: wait, start: starts })
      try {
        await sleep(wait, stop.signal)
      } catch {
        return
      }
      wait = Math.min(wait * 2, backoff.maxMs)
    }
  }
  const running = supervise().catch(() => trace("SUPERVISOR_FAILED", { reason: "unexpected" }, 10))

  return {
    phase: (): Phase => phase,
    stopped: () => stoppedAt,
    resume: () => {
      if (stoppedAt === null || resumeWake === undefined) return false
      resumeWake()
      return true
    },
    /** This server process's start, the current worker's, how many workers it started and the last 50 events. */
    health: () => ({ serverStartedAt, workerStartedAt, starts, events: history.map((event) => ({ ...event })) }),
    async close() {
      stopping = true
      phase = { state: "stopping" }
      note("stopping")
      stop.abort()
      await Promise.all([...live].map((group) => terminate(group)))
      await running
      await Promise.all([...groups.values()])
    }
  }
}
