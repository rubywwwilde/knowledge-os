// What other server code may read of the pipeline (SPEC-030, DEC-030): whether it is available, where up to 200
// versions stand, and one version's note. This file holds the service's contract only: its schemas, its errors and
// its tag. `Pipeline.layer` provides the service beside `PipelineHandoff`, from the same queue and supervisor, and
// the service has no default: a composition without `Pipeline.layer` does not compile.
//
// Names are camel case, the view's own; the service's snake-case fields are mapped once, inside the layer.
import { Context, Effect, Schema } from "effect"
import { Feed, FragmentMetadata, FragmentMetadataDigest, SearchFeed, Sequence, Snapshot, Uuid } from "./PipelineResult.ts"

export const ContentId = Schema.String.check(Schema.isPattern(/^sha256:[0-9a-f]{64}$/))

/** A version the caller asks about: the file and the content it holds now. */
export const VersionRef = Schema.Struct({ fileId: Schema.String, contentId: Schema.String })
export type VersionRef = typeof VersionRef.Type

export const Availability = Schema.Union([
  Schema.Struct({ state: Schema.Literal("starting") }),
  Schema.Struct({ state: Schema.Literal("ready") }),
  Schema.Struct({ state: Schema.Literal("down"), reason: Schema.String }),
  Schema.Struct({ state: Schema.Literal("stopping") })
])
export type Availability = typeof Availability.Type

// Keep the existing down/reason contract. Only a protected profile whose binding or policy was refused (a stop with no
// automatic retry, SPEC-324 Amendment 1, C4) marks the underlying reason this way. Every other stop of a repeating
// failure, a protected profile's included, is `repeating_failure` and is resumed by "Resume service".
export const conversionRestartPrefix = "conversion_restart_required_"
export const needsConversionRestart = (availability: Availability) =>
  availability.state === "down" && availability.reason.startsWith(conversionRestartPrefix)

/** Where the host's hand-off of a version stands. */
export const HandOff = Schema.Union([
  Schema.Struct({
    kind: Schema.Literal("not_handed_over"),
    reason: Schema.Literals(["not_a_candidate", "blob_unreadable", "not_watched"])
  }),
  Schema.Struct({
    kind: Schema.Literal("held"),
    where: Schema.Literals(["intake", "retry_wait", "submitting"]),
    refusal: Schema.optionalKey(Schema.String)
  }),
  Schema.Struct({ kind: Schema.Literal("given") }),
  Schema.Struct({
    kind: Schema.Literal("dropped"),
    reason: Schema.Literals(["dispatch_failed", "lookup_failed", "overflow", "not_offered"])
  }),
  Schema.Struct({ kind: Schema.Literal("unknown_version") })
])
export type HandOff = typeof HandOff.Type

const StageView = Schema.Struct({
  state: Schema.Literals(["waiting", "done", "failed", "unsupported", "skipped"]),
  reason: Schema.optionalKey(Schema.String),
  model: Schema.optionalKey(Schema.String),
  at: Schema.optionalKey(Schema.String),
  // The reason this step of the last whole start of the file failed for, while the note it was to replace stands.
  rereadFailed: Schema.optionalKey(Schema.String),
  // The same of its last renewal.
  renewalFailed: Schema.optionalKey(Schema.String)
})

// The conversion stage carries the page counts of a PDF when the service sends them.
export const JobNotRun = Schema.Struct({ job: Schema.String, reason: Schema.String, units: Schema.Int })
export type JobNotRun = typeof JobNotRun.Type

// It also carries, when the service sent any well-formed ones, what the conversion did not read, by job and reason
// (SPEC-111 W1): at most 16 entries, in the service's order.
const ConvertView = Schema.Struct({
  ...StageView.fields,
  pages: Snapshot.fields.stages.fields.convert.fields.pages,
  jobsNotRun: Schema.optionalKey(Schema.Array(JobNotRun))
})

export const ServiceView = Schema.Union([
  Schema.Struct({ known: Schema.Literal(false) }),
  Schema.Struct({
    known: Schema.Literal(true),
    itemId: Schema.NullOr(Schema.String),
    epoch: Schema.Int,
    // The host's registered kinds (SPEC-013), shared with `Snapshot`: today pdf, text, media, unknown, or null.
    kind: Snapshot.fields.kind,
    final: Schema.Boolean,
    state: Schema.Literals(["waiting", "done", "failed"]),
    stage: Schema.Literals(["convert", "describe"]),
    reason: Schema.String,
    convert: ConvertView,
    describe: StageView,
    note: Schema.NullOr(Schema.Struct({ sha256: Schema.String, bytes: Schema.Int })),
    running: Schema.NullOr(Schema.Literals(["convert", "describe"])),
    // From the service's body-less reads (SPEC-031); a consumer that does not know them ignores them.
    activity: Schema.optionalKey(Schema.Literals(["queued", "taking_in", "waiting", "running", "idle"])),
    position: Schema.optionalKey(Schema.NullOr(Schema.Int)),
    attempts: Schema.optionalKey(Schema.Struct({ convert: Schema.Int, describe: Schema.Int })),
    lost: Schema.optionalKey(Schema.Int),
    previousNote: Schema.optionalKey(Schema.NullOr(Schema.Struct({ epoch: Schema.Int, sha256: Schema.String }))),
    // Pictures nobody has read (SPEC-327 B2.6): the description waits for them (`first`), `due` is read by itself when the page model answers, `person` waits for a person's start.
    unreadPages: Schema.optionalKey(Schema.Literals(["first", "due", "person"]))
  })
])
export type ServiceView = typeof ServiceView.Type

export const ReadFailure = Schema.Struct({ reason: Schema.String, retryable: Schema.Boolean })
export type ReadFailure = typeof ReadFailure.Type

export const VersionView = Schema.Struct({
  contentId: Schema.String,
  handOff: HandOff,
  // The worker replied for an older submission while the host was catching up with this version.
  awaitingHandoff: Schema.optionalKey(Schema.Literal(true)),
  // SPEC-114: this host admitted a describe-only restart of the version and the service has not opened its epoch yet.
  askedAgain: Schema.optionalKey(Schema.Literal("describe")),
  service: Schema.optionalKey(ServiceView),
  failure: Schema.optionalKey(ReadFailure)
})
export type VersionView = typeof VersionView.Type

export const StatesAnswer = Schema.Struct({ availability: Availability, versions: Schema.Array(VersionView) })
export type StatesAnswer = typeof StatesAnswer.Type

export const NoteRead = Schema.Union([
  // No note now. `previous`: the file is read again, and this is the note it had, which comes back if the new reading fails.
  Schema.Struct({
    found: Schema.Literal(false),
    previous: Schema.optionalKey(Schema.Struct({ epoch: Schema.Int, sha256: Schema.String, markdown: Schema.String }))
  }),
  Schema.Struct({
    found: Schema.Literal(true),
    epoch: Schema.Int,
    final: Schema.Boolean,
    sha256: Schema.String,
    markdown: Schema.String,
    publisherId: Schema.optionalKey(Uuid),
    publicationSeq: Schema.optionalKey(Sequence),
    fragmentMetadata: Schema.optionalKey(FragmentMetadata),
    describe: StageView
  })
])
export type NoteRead = typeof NoteRead.Type

// ---- What a status screen reads (SPEC-031) ------------------------------------------------------------------------

export const ServiceRow = Schema.Struct({
  itemId: Schema.NullOr(Schema.String),
  sha256: Schema.String,
  contentId: Schema.String,
  kind: Snapshot.fields.kind,
  epoch: Schema.Int,
  receivedAt: Schema.NullOr(Schema.String),
  final: Schema.Boolean,
  state: Schema.Literals(["waiting", "done", "failed"]),
  stage: Schema.Literals(["convert", "describe"]),
  reason: Schema.String,
  convert: ConvertView,
  describe: StageView,
  activity: Schema.Literals(["queued", "taking_in", "waiting", "running", "idle"]),
  running: Schema.NullOr(Schema.Literals(["convert", "describe"])),
  position: Schema.NullOr(Schema.Int),
  attempts: Schema.Struct({ convert: Schema.Int, describe: Schema.Int }),
  lost: Schema.Int,
  note: Schema.NullOr(Schema.Struct({ sha256: Schema.String, bytes: Schema.Int })),
  publicationSeq: Schema.optionalKey(Sequence),
  fragmentMetadataSha256: Schema.optionalKey(FragmentMetadataDigest),
  previousNote: Schema.NullOr(Schema.Struct({ epoch: Schema.Int, sha256: Schema.String })),
  // The digest's last take-in refusal, when no later take-in received it (SPEC-031).
  refusal: Schema.NullOr(Schema.Struct({ reason: Schema.String, hint: Schema.optionalKey(Schema.String) })),
  unreadPages: Schema.optionalKey(Schema.Literals(["first", "due", "person"]))
})
export type ServiceRow = typeof ServiceRow.Type

export const ItemsPage = Schema.Struct({
  availability: Availability,
  publisherId: Schema.optionalKey(Uuid),
  rows: Schema.Array(ServiceRow),
  queued: Schema.Array(ServiceRow),
  // Rows of the page that did not fit the contract: reported, never failing the page.
  unreadable: Schema.Array(Schema.Struct({
    sha256: Schema.optionalKey(Schema.String), itemId: Schema.optionalKey(Schema.String), reason: Schema.Literal("invalid_row")
  })),
  // The first page only: digests with no item whose last take-in was refused, newest first.
  refused: Schema.Array(Schema.Struct({ sha256: Schema.String, refused: Schema.String, hint: Schema.optionalKey(Schema.String) })),
  refusedMore: Schema.Boolean,
  next: Schema.Int,
  more: Schema.Boolean,
  head: Schema.Int,
  counts: Schema.Struct({
    items: Schema.Int, queued: Schema.Int, waiting: Schema.Int, running: Schema.Int,
    idle: Schema.Int, failed: Schema.Int, final: Schema.Int, refused: Schema.Int
  })
})
export type ItemsPage = typeof ItemsPage.Type

export const QueueEntry = Schema.Union([
  Schema.Struct({
    where: Schema.Literal("host"),
    contentId: Schema.String,
    phase: Schema.Literals(["intake", "retry_wait", "submitting", "dropped"]),
    reason: Schema.optionalKey(Schema.String)
  }),
  Schema.Struct({
    where: Schema.Literal("service"),
    position: Schema.Int,
    contentId: Schema.String,
    kind: Schema.Literals(["submission", "restart", "due"]),
    itemId: Schema.optionalKey(Schema.String),
    step: Schema.optionalKey(Schema.Literals(["convert", "describe", "full"]))
  })
])
export type QueueEntry = typeof QueueEntry.Type

export const QueueView = Schema.Struct({
  availability: Availability,
  running: Schema.NullOr(Schema.Struct({
    contentId: Schema.String, itemId: Schema.String, step: Schema.Literals(["convert", "describe"]), epoch: Schema.Int
  })),
  takingIn: Schema.NullOr(Schema.Struct({ contentId: Schema.String, hint: Schema.optionalKey(Schema.String), itemId: Schema.optionalKey(Schema.String) })),
  entries: Schema.Array(QueueEntry),
  // The limit applies to `entries` as a whole (the host's holdings, its drops, then the service's order); the totals count all of them.
  hostTotal: Schema.Int,
  serviceTotal: Schema.Int,
  total: Schema.Int
})
export type QueueView = typeof QueueView.Type

export const UnitView = Schema.Struct({
  unit: Schema.String,
  epoch: Schema.Int,
  step: Schema.Literals(["convert", "describe"]),
  startedAt: Schema.String,
  ended: Schema.Literals(["finished", "stopped", "lost", "running", "unknown"]),
  outcome: Schema.optionalKey(Schema.String),
  reason: Schema.optionalKey(Schema.String),
  ms: Schema.optionalKey(Schema.Int)
})

export const ItemLog = Schema.Struct({
  contentId: Schema.String,
  itemId: Schema.NullOr(Schema.String),
  // For a digest that is queued or being taken in and has no item yet: its row; units and events are empty.
  row: Schema.Union([ServiceRow, Schema.Struct({ refused: Schema.String })]),
  events: Feed.fields.items,
  units: Schema.Array(UnitView),
  next: Schema.Int,
  more: Schema.Boolean
})
export type ItemLog = typeof ItemLog.Type

export const Health = Schema.Struct({
  availability: Availability,
  serverStartedAt: Schema.String,
  workerStartedAt: Schema.NullOr(Schema.String),
  starts: Schema.Int,
  events: Schema.Array(Schema.Struct({
    at: Schema.String,
    event: Schema.Literals(["start_began", "ready", "start_failed", "exited", "stopping"]),
    reason: Schema.optionalKey(Schema.String),
    exitCode: Schema.optionalKey(Schema.NullOr(Schema.Int)),
    signal: Schema.optionalKey(Schema.NullOr(Schema.String)),
    signalFrom: Schema.optionalKey(Schema.NullOr(Schema.Literals(["process", "exit_code"])))
  }))
})
export type Health = typeof Health.Type

export const ReprocessAccepted = Schema.Struct({
  contentId: Schema.String,
  step: Schema.Literals(["full", "describe"]),
  baseline: Schema.Int,
  epoch: Schema.NullOr(Schema.Int)
})
export type ReprocessAccepted = typeof ReprocessAccepted.Type

export class PipelineReadError extends Schema.TaggedError<PipelineReadError>()("PipelineView/ReadError", {
  reason: Schema.String,
  retryable: Schema.Boolean,
  availability: Schema.optionalKey(Availability)
}) {}

export class ReprocessRefused extends Schema.TaggedError<ReprocessRefused>()("PipelineView/ReprocessRefused", {
  reason: Schema.String,
  retryable: Schema.Boolean
}) {}

export class InvalidRequest extends Schema.TaggedError<InvalidRequest>()("PipelineView/InvalidRequest", {
  reason: Schema.Literals(["empty", "too_many", "invalid_content_id"]),
  index: Schema.optionalKey(Schema.Int)
}) {}

export class NoteUnavailable extends Schema.TaggedError<NoteUnavailable>()("PipelineView/NoteUnavailable", {
  reason: Schema.String,
  retryable: Schema.Boolean,
  availability: Schema.optionalKey(Availability)
}) {}

export class PipelineView extends Context.Service<PipelineView, {
  readonly availability: Effect.Effect<Availability>
  readonly states: (versions: ReadonlyArray<VersionRef>) => Effect.Effect<StatesAnswer, InvalidRequest>
  readonly note: (contentId: string, includeFragmentMetadata?: boolean) => Effect.Effect<NoteRead, NoteUnavailable>
  // SPEC-031: what a status screen reads, and the two things it may ask the pipeline to do.
  readonly health: Effect.Effect<Health>
  readonly items: (page: { readonly after?: number; readonly limit?: number; readonly includeFragmentMetadata?: boolean }) => Effect.Effect<ItemsPage, PipelineReadError | InvalidRequest>
  readonly queue: (limit?: number) => Effect.Effect<QueueView, PipelineReadError | InvalidRequest>
  readonly log: (contentId: string, page?: { readonly after?: number; readonly limit?: number }) => Effect.Effect<ItemLog, PipelineReadError | InvalidRequest>
  readonly changes: (after: number, limit?: number) => Effect.Effect<typeof Feed.Type, PipelineReadError | InvalidRequest>
  readonly searchChanges?: (after: number, limit: number) => Effect.Effect<typeof SearchFeed.Type, PipelineReadError | InvalidRequest>
  readonly searchPublisher?: Effect.Effect<string | null, PipelineReadError>
  /** `renewal`: the start is the renewal's and not a person's choice of this file, so it may take nothing from the note (Renewal.ts). */
  readonly reprocess: (contentId: string, step: "full" | "describe", renewal?: boolean) => Effect.Effect<ReprocessAccepted, ReprocessRefused | InvalidRequest>
  readonly recover: (fileId: string) => Effect.Effect<{ readonly handOff: HandOff }, InvalidRequest>
}>()("knowledge-os/server/PipelineView") {}
