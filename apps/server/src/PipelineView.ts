// What other server code may read of the pipeline (SPEC-030, DEC-030): whether it is available, where up to 200
// versions stand, and one version's note. This file holds the service's contract only: its schemas, its errors and
// its tag. `Pipeline.layer` provides the service beside `PipelineHandoff`, from the same queue and supervisor, and
// the service has no default: a composition without `Pipeline.layer` does not compile.
//
// Names are camel case, the view's own; the service's snake-case fields are mapped once, inside the layer.
import { Context, Effect, Schema } from "effect"
import { Snapshot } from "./PipelineResult.ts"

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
  at: Schema.optionalKey(Schema.String)
})

// The conversion stage carries the page counts of a PDF when the service sends them.
const ConvertView = Schema.Struct({
  ...StageView.fields,
  pages: Snapshot.fields.stages.fields.convert.fields.pages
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
    running: Schema.NullOr(Schema.Literals(["convert", "describe"]))
  })
])
export type ServiceView = typeof ServiceView.Type

export const ReadFailure = Schema.Struct({ reason: Schema.String, retryable: Schema.Boolean })
export type ReadFailure = typeof ReadFailure.Type

export const VersionView = Schema.Struct({
  contentId: Schema.String,
  handOff: HandOff,
  service: Schema.optionalKey(ServiceView),
  failure: Schema.optionalKey(ReadFailure)
})
export type VersionView = typeof VersionView.Type

export const StatesAnswer = Schema.Struct({ availability: Availability, versions: Schema.Array(VersionView) })
export type StatesAnswer = typeof StatesAnswer.Type

export const NoteRead = Schema.Union([
  Schema.Struct({ found: Schema.Literal(false) }),
  Schema.Struct({
    found: Schema.Literal(true),
    epoch: Schema.Int,
    final: Schema.Boolean,
    sha256: Schema.String,
    markdown: Schema.String,
    describe: StageView
  })
])
export type NoteRead = typeof NoteRead.Type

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
  readonly note: (contentId: string) => Effect.Effect<NoteRead, NoteUnavailable>
}>()("knowledge-os/server/PipelineView") {}
