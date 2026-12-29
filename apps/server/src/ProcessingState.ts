// What a person is told about a file's processing, computed from what the pipeline view says of a
// version (SPEC-050, "The closed list of states and the mapping"). A pure function: the route reads
// the clock and keeps the one fact it needs between calls (when it first answered `not_handed_yet`).
//
// The words a person reads for each state (labels, tooltips) belong to the web app. Here a state is
// one of a closed list, with the reason code that explains it.
import { isKnownKind } from "./PipelineResult.ts"
import { needsConversionRestart, type Availability, type JobNotRun, type NoteRead, type ServiceView, type VersionView } from "./PipelineView.ts"

export const states = [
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
export type State = typeof states[number]

export type Processing = {
  readonly contentId: string
  readonly state: State
  // The reason code that explains the state, when there is one.
  readonly why?: string
  // True only while the service's worker is on this version in the step the state names.
  readonly running?: true
  // A final state changes only when the file is processed again.
  readonly final: boolean
  // Whether the service holds a note for the version (the base note while it is being enriched).
  readonly note: boolean
  readonly noteSha256?: string
  // What the conversion did not read, by job and reason (SPEC-111 W2): only on `ready` and `ready_base`, and only
  // when the service's convert stage carried a well-formed list; and on `enriching` while the description waits for these pictures.
  readonly notRead?: ReadonlyArray<JobNotRun>
  // Present (true), normally with `notRead`, while the pictures will be read by themselves when the page model answers again (SPEC-327 B2.6).
  readonly readLater?: true
  // Only on `ready` and `ready_base`: the last whole start of the file failed for this reason, in its reading or in the new description of
  // what it had read, and the note that stood before it is back.
  readonly rereadFailed?: string
  readonly newDescriptionFailed?: string
  // The same of its last renewal, whichever step ended so.
  readonly renewalFailed?: string
  // An explicit request can describe this final version from the stored base, subject to current permissions.
  readonly enrichAgain?: true
  // Unreleased description starts in the observed service epoch, including a measured zero.
  readonly descriptionAttempts?: { readonly epoch: number; readonly count: number }
  // Present (true) with `enrichAgain` on a capped description of a recording: its capped note is kept, not replaced by the plain base.
  readonly media?: true
}

// The reasons of a failed description that a repeat can cure (SPEC-114, S1). Anything else, such as `section_map_invalid`
// or `source_changed`, remains ineligible. Missing sections on older documents are a skip, handled separately.
export const enrichAgainReasons: ReadonlySet<string> = new Set([
  "model_refused", "model_key_refused", "model_allowance", "description_cap", "model_answer_invalid", "model_answer_truncated",
  "model_timeout", "model_unreachable", "model_budget", "attempts_exhausted", "unexpected"
])

// How long a `given` version the service doesn't know yet counts as on its way to the pipeline.
export const handedWithin = 60_000

type Known = Extract<ServiceView, { readonly known: true }>

const of = (
  contentId: string,
  state: State,
  final: boolean,
  why?: string,
  service?: Known,
  running = false
): Processing => ({
  contentId,
  state,
  ...(why === undefined ? {} : { why }),
  ...(running ? { running: true as const } : {}),
  final,
  note: service?.note != null,
  ...(service?.note == null ? {} : { noteSha256: service.note.sha256 }),
  ...((state === "ready" || state === "ready_base") && service?.convert.jobsNotRun !== undefined
    ? { notRead: service.convert.jobsNotRun, ...(service.unreadPages === "due" ? { readLater: true as const } : {}) }
    : {}),
  ...((state === "ready" || state === "ready_base") && service?.convert.rereadFailed !== undefined ? { rereadFailed: service.convert.rereadFailed } : {}),
  ...((state === "ready" || state === "ready_base") && service?.describe.rereadFailed !== undefined
    ? { newDescriptionFailed: service.describe.rereadFailed }
    : {}),
  ...((state === "ready" || state === "ready_base") && (service?.convert.renewalFailed ?? service?.describe.renewalFailed) !== undefined
    ? { renewalFailed: (service?.convert.renewalFailed ?? service?.describe.renewalFailed)! }
    : {}),
  // The text is there and the description waits for the pictures (SPEC-327 B2.6): "Waiting to enrich" alone would hide it.
  ...(state === "enriching" && !running && service?.unreadPages === "first"
    ? { ...(service.convert.jobsNotRun === undefined ? {} : { notRead: service.convert.jobsNotRun }), readLater: true as const }
    : {})
})

const unavailableBecause = (availability: Exclude<Availability, { readonly state: "ready" }>) =>
  availability.state === "starting" ? "pipeline_starting" : availability.state === "down" ? "pipeline_down" : "pipeline_stopping"

/**
 * The state of one version. `firstUnhandedAt` is the time (milliseconds) of the route's first answer
 * `not_handed_yet` for this content, or undefined when there has been none; `now` is the time of
 * this answer. Lines are tried in the order of the specification's table; the first that matches wins.
 */
export const processingOf = (
  view: VersionView,
  availability: Availability,
  firstUnhandedAt: number | undefined,
  now: number
): Processing => {
  const id = view.contentId
  const { handOff } = view
  // 1-3: the host's own view, whatever the availability.
  if (handOff.kind === "not_handed_over") {
    // Only a kind of file the pipeline doesn't read is final. An unreadable blob can change on the next
    // ask, and so can a file's place: a folder can be watched again (SPEC-051, U2).
    if (handOff.reason === "blob_unreadable") return of(id, "unavailable", false, handOff.reason)
    if (handOff.reason === "not_watched") return of(id, "not_watched", false, handOff.reason)
    return of(id, "not_supported", true, handOff.reason)
  }
  // A pipeline switched off on this server never starts again by itself, so a version it dropped will not be
  // picked up at the next worker start: the person sees that, not a drop with no start to undo it (SPEC-051, U2).
  if (handOff.kind === "dropped" && availability.state === "down" &&
      (availability.reason === "disabled" || needsConversionRestart(availability))) {
    return of(id, "unavailable", false, unavailableBecause(availability))
  }
  // An unknown version whose read failed goes on to the failure lines: the pipeline's state, then the failure.
  if (handOff.kind === "unknown_version" && view.failure === undefined) return of(id, "unavailable", false, "server_behind")
  if (handOff.kind === "dropped") return of(id, "not_handed_over", false, handOff.reason)
  // 4
  if (availability.state !== "ready") return of(id, "unavailable", false, unavailableBecause(availability))
  // 5
  if (handOff.kind === "held" && handOff.where !== "submitting") return of(id, "queued", false, "host_queue")
  // A version the host is handing over right now: the service may still answer with what it had for these bytes
  // before this submission — a skipped item for the same digest, final — until it registers the new one, and an
  // answer taken for final would stop the page asking before the new note exists. Only a stage that is already
  // running is truer to show than the host's own step (SPEC-051, U2).
  const handingOver = view.awaitingHandoff === true || (handOff.kind === "held" && handOff.where === "submitting")
  // 6-7
  if (view.failure !== undefined) {
    if (handingOver && !view.failure.retryable) return of(id, "queued", false, "host_queue")
    return view.failure.retryable
      ? of(id, "unavailable", false, view.failure.reason)
      : of(id, "not_read", true, view.failure.reason)
  }
  const service = view.service
  if (service !== undefined && !service.known) {
    // 8-9
    return firstUnhandedAt === undefined || now - firstUnhandedAt < handedWithin
      ? of(id, "queued", false, "not_handed_yet")
      : of(id, "not_handed_over", false, "not_handed_yet")
  }
  if (service === undefined) return unexpected(id)
  const answer = fromService(id, service, view.askedAgain === "describe")
  if (handingOver && answer.final) return of(id, "queued", false, "host_queue")
  // When a request is queued behind other work the row still belongs to the earlier epoch.
  // Keep that identity intact. Never invent a zero from a placeholder, note read or missing row.
  if (service.itemId === null || !service.attempts || answer.state === "unavailable") return answer
  return { ...answer, descriptionAttempts: { epoch: service.epoch, count: service.attempts.describe } }
}

// A state the mapping doesn't know may be a step the service has added: it is asked again, not frozen.
const unexpected = (id: string) => of(id, "unavailable", false, "unexpected_state")

const fromService = (id: string, s: Known, askedAgain: boolean): Processing => {
  // 10
  if (s.itemId === null) return of(id, "queued", false, "pipeline_intake")
  const convert = s.convert
  // 11
  // A terminal stage is final only while the service says the item is: a repeat submission of the same bytes
  // (an upload of a watched file's bytes under a name that now has a hint) keeps the old answer while its new
  // epoch runs, and an answer taken for final would stop the page asking before the new note exists.
  if (
    (convert.state === "skipped" && convert.reason === "unsupported_source") ||
    (convert.state === "unsupported" && convert.reason === "unsupported_format")
  ) {
    return of(id, "not_supported", s.final, convert.reason)
  }
  // 12
  if (convert.state === "failed" || convert.state === "unsupported") {
    return of(id, "not_read", s.final, convert.reason ?? s.reason)
  }
  // 13-14
  if (convert.state === "waiting") {
    const answer = s.running === "convert"
      ? of(id, "converting", false, undefined, undefined, true)
      : of(id, "queued", false, "pipeline_queue")
    // A file that is read again keeps the text it had until the new one is there: `GET /notes` serves it.
    return s.previousNote ? { ...answer, note: true, noteSha256: s.previousNote.sha256 } : answer
  }
  if (convert.state !== "done") return unexpected(id)
  const describe = s.describe
  // SPEC-114: a describe-only epoch this host asked for and the service has not opened yet (its one worker is busy) leaves the last
  // stages in place with the item not final and nothing running. That is waiting, not ready: the old note stays the current one.
  // The same shape without the ask (a pending submission of the same bytes) keeps its old row.
  if (askedAgain && !s.final && s.running === null && (describe.state === "done" || describe.state === "failed" || describe.state === "skipped")) {
    return of(id, "queued", false, "enrich_again_waiting", s)
  }
  // 15-19
  // SPEC-095: a description whose later reviews the spend cap cut short is still ready; the page says so.
  if (describe.state === "done") {
    // SPEC-095 part I-3: a description that may not be in the file's language is ready too, and the page says so.
    const why = describe.reason === "described_capped" || describe.reason === "described_unreviewed" || describe.reason === "described_language_remark" ? describe.reason : undefined
    const ready = of(id, "ready", s.final, why, s)
    return s.final && s.note !== null && describe.reason === "described_capped" ? { ...ready, enrichAgain: true, ...(s.kind === "media" ? { media: true as const } : {}) } : ready
  }
  if (describe.state === "skipped" || describe.state === "failed") {
    const base = of(id, "ready_base", s.final, describe.reason, s)
    // A missing model at conversion is historical. Only these three readers can rebuild missing sections locally.
    // The pipeline checks current settings and egress on request.
    const missingSections = describe.reason === "section_map_unavailable" && (s.kind === "docx" || s.kind === "pdf" || s.kind === "csv")
    const eligible = describe.state === "failed"
      ? describe.reason !== undefined && enrichAgainReasons.has(describe.reason)
      : missingSections || (describe.reason === "model_not_configured" && s.kind !== null && isKnownKind(s.kind) && s.kind !== "media" && s.kind !== "image")
    return s.final && s.running === null && s.note !== null && eligible ? { ...base, enrichAgain: true } : base
  }
  if (describe.state === "waiting") {
    return s.final
      ? of(id, "ready_base", true, describe.reason, s)
      : of(id, "enriching", false, undefined, s, s.running === "describe")
  }
  // 20
  return unexpected(id)
}

/**
 * The state a note belongs to, from what the note read says: the version is taken as converted, its
 * enrichment is the note's `describe`, and `running` is not told here.
 */
export const processingOfNote = (
  contentId: string,
  read: Extract<NoteRead, { readonly found: true }>,
  bytes: number
): Processing =>
  processingOf(
    {
      contentId,
      handOff: { kind: "given" },
      service: {
        known: true,
        itemId: "note",
        epoch: read.epoch,
        kind: null,
        final: read.final,
        state: "done",
        stage: "describe",
        reason: "",
        convert: { state: "done" },
        describe: read.describe,
        note: { sha256: read.sha256, bytes },
        running: null
      }
    },
    { state: "ready" },
    undefined,
    0
  )
