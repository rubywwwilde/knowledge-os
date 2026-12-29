// The two MCP tools that read the pipeline (SPEC-061, DEC-061; docs/mcp-schema.md):
//
// - `processing` says where the pipeline stands with files or contents: a toolkit tool, whose answer is JSON.
// - `read_note` gives the note the pipeline made of a version, in pages of UTF-8 bytes. Its answer is a JSON
//   item and then the page as text, with no `structuredContent` (Claude Code would then give its model only
//   that), so it is registered on the MCP server directly, as `read_file` is (ReadFile.ts).
//
// Neither holds pipeline logic of its own. A version's state is `processingOf`'s and a note's `processingOfNote`'s
// (ProcessingState.ts), the same the web app's column shows; they read the pipeline only through `PipelineView` and
// the files only through the server's copy of the Lake, and write nothing. They name only file IDs, content IDs,
// note content IDs and epochs, never the pipeline's item IDs or feed positions, so the note's storage can move
// without changing what an agent sends or reads.
//
// Each call is one operation (a new UUID) in the server's log, function `McpPipeline`. A call the schema refuses
// (`-32602`) never reaches the tools and writes nothing. A log line holds identifiers, counts, states, reason codes,
// digests and sizes, never a path, a file name, note text or an error's message.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { describesRecording } from "@knowledge-os/lake/Speakers"
import { Cause, Clock, Context, Effect, Layer, Schema, Semaphore } from "effect"
import { McpSchema, McpServer, Tool, Toolkit } from "effect/ai"
import { randomUUID } from "node:crypto"
import { contentInTrash, fileInTrash, fileTrashed, holdersByContent } from "./FileTrash.ts"
import { pipelineTrace, type TraceFields } from "./PipelineProcess.ts"
import { Availability, PipelineView, type VersionRef, type VersionView } from "./PipelineView.ts"
import { memory, staleAfter } from "./ProcessingRoutes.ts"
import { type Processing, processingOf, processingOfNote, states } from "./ProcessingState.ts"

// `processing` answers at most this many versions, the most `PipelineView.states` takes.
const maxVersions = 200
// A page of `read_note`, in bytes: the default is sized for a model to read through a client such as Claude Code
// (about 25,000 tokens at most, not measured); larger pages are for programs. A page of the largest size stays under
// the note's 16 MiB as JSON whatever its characters.
export const defaultPage = 32_000
export const smallestPage = 1_024
export const largestPage = 1_000_000
// How many notes are held at once. Each page reads the whole note (up to 16 MiB) into memory, so a burst of calls
// waits here, as read_file's reads do.
const atOnce = 2

const trace = (block: string, fields: TraceFields, importance: number) =>
  Effect.sync(() => pipelineTrace("McpPipeline", block, fields, importance))

const digestOf = (contentId: string) => contentId.slice("sha256:".length)

// The class name of what went wrong, for the log: never its message, which may hold a path or text.
const errorClassOf = (cause: Cause.Cause<unknown>) => {
  const error = Cause.squash(cause)
  return error instanceof Error ? error.constructor.name : typeof error
}

// MCP hints: only reads, and nothing outside the Lake and the pipeline's view of it. Strict, so an unknown field is
// a malformed call, not a setting ignored.
const reads = Context.make(Tool.Strict, true).pipe(
  Context.add(Tool.OpenWorld, false),
  Context.add(Tool.Readonly, true),
  Context.add(Tool.Destructive, false),
  Context.add(Tool.Idempotent, true)
)

// ---- What a file ID or a content ID asks for ---------------------------------------------------------------------

type Refusal = "unknown_file" | "not_a_file" | "no_version"

// What a file ID is worth: the file's current version, or why it names none. A file in the trash is tested after the two
// refusals that say the ID is no file, and before `no_version`: it names no version to serve, so `trashed` says so
// (SPEC-094), with the file's current content when it has one.
const versionOfFile = (store: LakeStore["Service"], id: string) => {
  if (store.run(Queries.object, id) === undefined) return { refused: "unknown_file" as const }
  const facts = store.run(Queries.file, id)
  if (facts === undefined) return { refused: "not_a_file" as const }
  if (fileInTrash(store, id)) return { trashed: true as const, contentId: facts.version?.contentId ?? null }
  if (facts.version === null) return { refused: "no_version" as const }
  return { contentId: facts.version.contentId }
}

const refusalText = (reason: Refusal, id: string) =>
  reason === "unknown_file"
    ? `No object has the ID ${id}.`
    : reason === "not_a_file"
    ? `${id} is an object but not a file, so the pipeline has nothing for it.`
    : `The file ${id} has no version yet, so there is nothing to ask the pipeline about.`

// ---- processing --------------------------------------------------------------------------------------------------

const Stage = Schema.Struct({
  state: Schema.Literals(["waiting", "done", "failed", "unsupported", "skipped"]),
  reason: Schema.optionalKey(Schema.String),
  model: Schema.optionalKey(Schema.String),
  at: Schema.optionalKey(Schema.String.annotate({ description: "When the stage ended, on the pipeline's clock." }))
})
type Stage = typeof Stage.Type

const NoteRef = Schema.Struct({
  contentId: Schema.String.annotate({
    description: "The note's own content ID: sha256: and the SHA-256 of the note's UTF-8 bytes."
  }),
  bytes: Schema.Int.annotate({ description: "The note's size in bytes." }),
  epoch: Schema.Int.annotate({ description: "The pipeline's run on the content that wrote this note." })
})

const VersionAnswer = Schema.Struct({
  fileId: Schema.String,
  contentId: Schema.String.annotate({ description: "The version's content ID: it names the bytes the note is made from." }),
  state: Schema.Literals(states).annotate({
    description: "Where the version stands, one of the ten states the web app's Processing column shows."
  }),
  why: Schema.optionalKey(Schema.String.annotate({ description: "The reason code that explains the state, when there is one." })),
  final: Schema.Boolean.annotate({ description: "True: the state changes only when the content is processed again." }),
  running: Schema.Boolean.annotate({ description: "True while the worker is on this version in the step the state names." }),
  note: Schema.NullOr(NoteRef).annotate({
    description: "The note the pipeline holds for the version now (the base note while it is being enriched); read_note gives it."
  }),
  notRead: Schema.optionalKey(Schema.Array(Schema.Struct({
    job: Schema.String, reason: Schema.String, units: Schema.Int
  })).annotate({
    description: "Pictures or pages the conversion did not read, by job and reason; present on ready and ready_base, and on enriching while the description waits for them."
  })),
  readLater: Schema.optionalKey(Schema.Boolean.annotate({
    description: "Present, and true, only while the pictures in notRead will be read by themselves when the page model answers again. " +
      "On enriching the description waits for them, at most a day by default; the text is there now."
  })),
  rereadFailed: Schema.optionalKey(Schema.String.annotate({
    description: "Present on ready and ready_base when the file was read again and that reading failed: the reason code. " +
      "The text is the one that stood before; its description may be newer."
  })),
  newDescriptionFailed: Schema.optionalKey(Schema.String.annotate({
    description: "Present on ready and ready_base when the file was read again and the new description of that text failed: the reason code. " +
      "The text and its description are the ones that stood before."
  })),
  renewalFailed: Schema.optionalKey(Schema.String.annotate({
    description: "Present on ready and ready_base when the last renewal of the file (the operations group `older_method`) brought no full note: the reason code. " +
      "The text and its description are the ones that stood before."
  })),
  descriptionAttempts: Schema.optionalKey(Schema.Struct({ epoch: Schema.Int, count: Schema.Int }).annotate({
    description: "Counted description starts in the reported service epoch, excluding conversion and released starts. " +
      "While a restart waits, this is the previous epoch. Absent means unknown. One start may make several model calls."
  })),
  enrichAgain: Schema.optionalKey(Schema.Boolean.annotate({
    description: "Present only when an explicit enrich_again request is available from the stored base, subject to current permissions."
  })),
  stages: Schema.NullOr(Schema.Struct({ epoch: Schema.Int, convert: Stage, describe: Stage })).annotate({
    description: "The pipeline's own answer for the content: null when the pipeline has none yet. " +
      "It can show the previous run's stages while the state says queued."
  })
})

const ProcessingAnswer = Schema.Struct({
  operationId: Schema.String.annotate({ description: "This call's operation, in the server's log." }),
  pipeline: Availability,
  versions: Schema.Array(VersionAnswer),
  notHeld: Schema.Array(Schema.String).annotate({
    description: "The content IDs asked for that no file's current version has. Their notes can still be read with read_note."
  }),
  inTrash: Schema.Array(Schema.String).annotate({
    description: "The IDs asked for that are left out because of the trash: a file ID of a file in the trash, or a content ID " +
      "whose every holding file is in the trash. Nothing is said of them; restore the file to see them."
  })
})

export class ProcessingRefused extends Schema.TaggedError<ProcessingRefused>()("ProcessingRefused", {
  message: Schema.String
}) {}

// The content ID as an input. Effect puts a pattern into the JSON Schema only when its regular expression has the
// `u` flag, which the view's own `ContentId` lacks, so the inputs carry this one: `tools/list` then shows the form.
const ContentIdParameter = Schema.String.check(Schema.isPattern(/^sha256:[0-9a-f]{64}$/u)).annotate({
  description: "sha256: and 64 lowercase hexadecimal digits."
})

const ProcessingTool = Tool.make("processing", {
  description: "Say where the pipeline stands with files or contents: whether each version's Markdown note is " +
    "being made, is ready or can't be made, and why. Pass fileIds (the files' current versions) and/or contentIds " +
    "(every file whose current version has that content, those outside the trash), at least one and at most 200 IDs in all, and at most " +
    "200 versions once the content IDs are resolved. " +
    "A file in the trash is left out, and so is a content whose every holding file is in the trash: the IDs of both " +
    "are listed in inTrash, and restore brings them back. " +
    "A file ID that names no file, or a file with no version yet, refuses the whole call. " +
    "Each version says its state, whether it is final (changes only when the content is processed again), the note's " +
    "content ID, size and epoch when the pipeline holds a note, and the pipeline's stages. A pipeline that is not " +
    "running is an answer: pipeline says so, and each version reads what the mapping gives it: unavailable with the " +
    "pipeline's state as why, or its hand-off state (a file gone from its watched folder stays not_watched). " +
    "enrichAgain: true allows an explicit request after a retryable failure, a capped description, a text description skipped with model_not_configured " +
    "or a DOCX, PDF or CSV skipped with section_map_unavailable. The pipeline may first reread the original locally. " +
    "Calling enrich_again may cost up to USD 0.50 against the daily limit for agents. " +
    "Reading processing changes nothing.",
  parameters: Schema.Struct({
    fileIds: Schema.optionalKey(
      Schema.Array(Schema.String).check(Schema.isMaxLength(maxVersions)).annotate({
        description: "File IDs, from list_objects: each asks for the file's current version."
      })
    ),
    contentIds: Schema.optionalKey(
      Schema.Array(ContentIdParameter).check(Schema.isMaxLength(maxVersions)).annotate({
        description: "Content IDs: each asks for every file whose current version has that content, " +
          "ordered by file ID, the files outside the trash."
      })
    )
  }).check(Schema.makeFilter((input) => {
    const asked = (input.fileIds?.length ?? 0) + (input.contentIds?.length ?? 0)
    return asked >= 1 && asked <= maxVersions || `Ask about 1 to ${maxVersions} IDs in all; this call has ${asked}.`
  })),
  success: ProcessingAnswer,
  failure: ProcessingRefused
}).annotateMerge(reads)

export const PipelineTools = Toolkit.make(ProcessingTool)

const stageOf = (stage: { readonly state: Stage["state"]; readonly reason?: string; readonly model?: string; readonly at?: string }): Stage => ({
  state: stage.state,
  ...(stage.reason === undefined ? {} : { reason: stage.reason }),
  ...(stage.model === undefined ? {} : { model: stage.model }),
  ...(stage.at === undefined ? {} : { at: stage.at })
})

// The service's answer for the version, when it has taken the content in: the item's stages.
const knownService = (view: VersionView) =>
  view.service?.known === true && view.service.itemId !== null ? view.service : undefined

const versionAnswer = (fileId: string, view: VersionView, result: Processing): typeof VersionAnswer.Type => {
  const service = knownService(view)
  return {
    fileId,
    contentId: view.contentId,
    state: result.state,
    ...(result.why === undefined ? {} : { why: result.why }),
    final: result.final,
    running: result.running === true,
    ...(result.notRead === undefined ? {} : { notRead: result.notRead }),
    ...(result.readLater === true ? { readLater: true } : {}),
    ...(result.rereadFailed === undefined ? {} : { rereadFailed: result.rereadFailed }),
    ...(result.newDescriptionFailed === undefined ? {} : { newDescriptionFailed: result.newDescriptionFailed }),
    ...(result.renewalFailed === undefined ? {} : { renewalFailed: result.renewalFailed }),
    ...(result.descriptionAttempts === undefined ? {} : { descriptionAttempts: result.descriptionAttempts }),
    ...(result.enrichAgain === true ? { enrichAgain: true } : {}),
    // `note` is given exactly when the column says the pipeline holds one, with the column's digest.
    note: result.note && result.noteSha256 !== undefined && service?.note != null
      ? { contentId: `sha256:${result.noteSha256}`, bytes: service.note.bytes, epoch: service.epoch }
      : null,
    stages: service === undefined
      ? null
      : { epoch: service.epoch, convert: stageOf(service.convert), describe: stageOf(service.describe) }
  }
}

export const PipelineToolHandlers = PipelineTools.toLayer(Effect.gen(function*() {
  const store = yield* LakeStore
  const view = yield* PipelineView
  // The clock the handlers are built with, so a test can set the time the 60-second rule sees.
  const clock = yield* Clock.Clock
  // The last state answered per version (the file and the digest), as the route keeps its own: separate from it,
  // so each reader counts its own 60 seconds.
  const answered = memory()

  const refuse = (operationId: string, reason: "unknown_file" | "not_a_file" | "no_version", id: string, index: number) =>
    trace("MCP_PROCESSING_REFUSED", { operation_id: operationId, reason, list: "fileIds", index }, 9).pipe(
      Effect.andThen(Effect.fail(new ProcessingRefused({
        message: `${refusalText(reason, id)} It is fileIds[${index}]. Nothing was answered. Operation ${operationId}.`
      })))
    )

  const processing = Effect.fnUntraced(function*(
    operationId: string,
    input: { readonly fileIds?: ReadonlyArray<string> | undefined; readonly contentIds?: ReadonlyArray<string> | undefined }
  ): Effect.fn.Return<typeof ProcessingAnswer.Type, ProcessingRefused> {
    const started = yield* clock.currentTimeMillis
    const fileIds = input.fileIds ?? []
    const contentIds = input.contentIds ?? []
    const asked: Array<VersionRef> = []
    const notHeld: Array<string> = []
    // The IDs left out because of the trash: file IDs first, then content IDs, each as asked.
    const trashedFiles: Array<string> = []
    const trashedContents: Array<string> = []
    for (const [index, id] of fileIds.entries()) {
      const found = versionOfFile(store, id)
      if ("refused" in found) return yield* refuse(operationId, found.refused, id, index)
      if ("trashed" in found) trashedFiles.push(id)
      else asked.push({ fileId: id, contentId: found.contentId })
    }
    if (contentIds.length > 0) {
      // The files' current contents, grouped once for all the content IDs asked (FileTrash.ts keeps the map per change of the Lake).
      const heldBy = holdersByContent(store)
      for (const contentId of contentIds) {
        const holders = heldBy.get(contentId)
        const open = holders?.open ?? []
        if (open.length === 0) {
          if (holders !== undefined && holders.trashed.length > 0) trashedContents.push(contentId)
          else notHeld.push(contentId)
        }
        for (const file of open) asked.push({ fileId: file.id, contentId })
      }
    }
    const inTrash = [...trashedFiles, ...trashedContents]
    if (asked.length > maxVersions) {
      yield* trace("MCP_PROCESSING_REFUSED", { operation_id: operationId, reason: "too_many_versions", versions: asked.length }, 9)
      return yield* new ProcessingRefused({
        message: `These IDs name ${asked.length} versions, and processing answers at most ${maxVersions} at a time. ` +
          `Ask in several calls. Nothing was answered. Operation ${operationId}.`
      })
    }

    const { availability, versions } = asked.length === 0
      ? { availability: yield* view.availability, versions: [] as ReadonlyArray<VersionView> }
      : yield* view.states(asked).pipe(
        Effect.catchTag("PipelineView/InvalidRequest", (error) =>
          trace("MCP_PROCESSING_FAILED", { operation_id: operationId, reason: "view_refused", view_reason: error.reason }, 10).pipe(
            Effect.andThen(Effect.fail(
              new ProcessingRefused({ message: `The pipeline view can't take this list of versions. Operation ${operationId}.` })
            ))
          ))
      )
    if (versions.length !== asked.length || versions.some((row, i) => row.contentId !== asked[i]!.contentId)) {
      yield* trace("MCP_PROCESSING_FAILED", { operation_id: operationId, reason: "view_mismatch" }, 10)
      return yield* new ProcessingRefused({
        message: `The server couldn't tell where these versions stand. Operation ${operationId}.`
      })
    }

    const now = yield* clock.currentTimeMillis
    const counts: Record<string, number> = Object.fromEntries(states.map((state) => [state, 0]))
    const answers: Array<typeof VersionAnswer.Type> = []
    for (const [index, version] of versions.entries()) {
      const fileId = asked[index]!.fileId
      const digest = digestOf(version.contentId)
      const key = `${fileId}|${digest}`
      const before = answered.get(key)
      // Not asked for a while: its mark says nothing about now.
      const mark = before !== undefined && now - before.at <= staleAfter ? before.firstUnhandedAt : undefined
      const result = processingOf(version, availability, mark, now)
      answered.set(key, {
        state: result.state,
        at: now,
        firstUnhandedAt: result.why === "not_handed_yet" ? (mark ?? now) : undefined
      })
      counts[result.state] = (counts[result.state] ?? 0) + 1
      const answer = versionAnswer(fileId, version, result)
      answers.push(answer)
      if (before?.state !== result.state) {
        yield* trace("MCP_PROCESSING_CHANGED", {
          operation_id: operationId,
          digest,
          file_id: fileId,
          from: before?.state ?? "none",
          to: result.state,
          description_epoch: result.descriptionAttempts?.epoch,
          description_attempts: result.descriptionAttempts?.count,
          why: result.why,
          final: result.final,
          epoch: answer.note?.epoch,
          note_sha256: result.noteSha256
        }, 8)
        // The last line of the mapping, reported once per change of the version's state.
        if (result.why === "unexpected_state" && version.failure === undefined) {
          const service = version.service?.known === true ? version.service : undefined
          yield* trace("MCP_STATE_UNEXPECTED", {
            operation_id: operationId,
            digest,
            hand_off: version.handOff.kind,
            convert_state: service?.convert.state,
            describe_state: service?.describe.state
          }, 10)
        }
      }
    }
    const finished = yield* clock.currentTimeMillis
    yield* trace("MCP_PROCESSING_READ", {
      operation_id: operationId,
      file_ids: fileIds.length,
      content_ids: contentIds.length,
      versions: answers.length,
      not_held: notHeld.length,
      in_trash: inTrash.length,
      pipeline: availability.state,
      ...counts,
      elapsed_ms: finished - started
    }, 9)
    return { operationId, pipeline: availability, versions: answers, notHeld, inTrash }
  })

  return PipelineTools.of({
    processing: (input) => {
      const operationId = randomUUID()
      return processing(operationId, input).pipe(
        // A defect, or a read of the Lake or the view that throws: the agent is told, with the operation,
        // rather than given Effect's generic internal-error text, which has none.
        Effect.catchCauseIf(Cause.hasDies, (cause) =>
          trace("MCP_PROCESSING_FAILED", {
            operation_id: operationId, reason: "unexpected", error_class: errorClassOf(cause)
          }, 10).pipe(Effect.andThen(Effect.fail(new ProcessingRefused({
            message: `An error inside the server stopped the call. Operation ${operationId}.`
          })))))
      )
    }
  })
}))

// ---- read_note ---------------------------------------------------------------------------------------------------

const ReadNoteParameters = Schema.Struct({
  fileId: Schema.optionalKey(Schema.String.annotate({
    description: "The file's ID, from list_objects: the note of its current version. Give this or contentId, not both."
  })),
  contentId: Schema.optionalKey(ContentIdParameter.annotate({
    description: "The note of this content, whatever file holds it, an earlier version's included. " +
      "Give this or fileId, not both."
  })),
  offset: Schema.optionalKey(Schema.Int.check(Schema.isGreaterThanOrEqualTo(0)).annotate({
    description: "Where the page starts, in bytes of the note's UTF-8 text. Default 0. Use the previous page's next."
  })),
  maxBytes: Schema.optionalKey(Schema.Int.check(Schema.isBetween({ minimum: smallestPage, maximum: largestPage })).annotate({
    description: `The most bytes in the page, ${smallestPage} to ${largestPage}. Default ${defaultPage}.`
  })),
  noteContentId: Schema.optionalKey(ContentIdParameter.annotate({
    description: "The note content ID the first page gave. Pass it with every later page: the call is refused if the note changed."
  }))
}).check(Schema.makeFilter((input) =>
  (input.fileId === undefined) !== (input.contentId === undefined) || "Give exactly one of fileId and contentId."
))

const readNoteDescription = "Read the Markdown note the pipeline made of a file's current version (fileId), or of a " +
  "content (contentId), in pages. A file in the trash gives no note, and neither does a content whose every holding file is " +
  "in the trash: the JSON says found false, reason file_trashed, until the file is restored. The note is outside the Lake. The answer is a JSON item, then the page as text. " +
  "The JSON says found, the note's content ID, size and epoch, its state (ready is enriched, ready_base is final " +
  "without enrichment, enriching is the base note with enrichment to come), final, the enrichment stage, and the page: " +
  "its offset, its size and next, the offset of the next page or null at the end. Pages are counted in bytes of " +
  `the note's UTF-8 text and never split a character; the default page is ${defaultPage} bytes. Read on from next ` +
  "until it is null, passing the first page's note content ID as noteContentId: if the note changed meanwhile " +
  "(the content was processed again, or the file has a new version) the call is refused, and you start again from " +
  "offset 0. A note with final false may still change. Without a note the JSON says found false and why " +
  "(processing tells where the pipeline stands). In a note whose header says enrich_format_version 2, an item's at lists " +
  "the byte ranges of its quotes in the source, and its anchors name the fragments that hold them. It changes nothing. " +
  "speakers \"not_marked\", on every page of the note of a described recording, says its transcript does not show who is speaking: " +
  "a name given to a speaker may be inferred, so do not report it as established."

const refused = (message: string) => new McpSchema.CallToolResult({ isError: true, content: [{ type: "text", text: message }] })

const textOf = (value: unknown) => ({ type: "text" as const, text: JSON.stringify(value) })

export const ReadNoteTool = Layer.effectDiscard(Effect.gen(function*() {
  const server = yield* McpServer.McpServer
  const store = yield* LakeStore
  const view = yield* PipelineView
  const reading = Semaphore.makeUnsafe(atOnce)

  // `known` is filled once the version is resolved, so that a defect later is logged with what it was about.
  const read = Effect.fnUntraced(function*(
    operationId: string,
    input: typeof ReadNoteParameters.Type,
    known: { digest?: string; file_id?: string }
  ) {
    const offset = input.offset ?? 0
    const maxBytes = input.maxBytes ?? defaultPage

    // The version asked for: a file's current one, or the content as given.
    let fileId: string | null = null
    let contentId: string | null
    let inTrash = false
    if (input.fileId !== undefined) {
      const found = versionOfFile(store, input.fileId)
      if ("refused" in found) {
        yield* trace("MCP_NOTE_REFUSED", { operation_id: operationId, reason: found.refused }, 9)
        return refused(`${refusalText(found.refused, input.fileId)} Operation ${operationId}.`)
      }
      fileId = input.fileId
      contentId = found.contentId
      inTrash = "trashed" in found
    } else if (input.contentId !== undefined) {
      contentId = input.contentId
      inTrash = contentInTrash(store, contentId)
    } else {
      // The schema refuses a call with neither.
      return yield* Effect.die("read_note was called with neither fileId nor contentId")
    }
    const digest = contentId === null ? undefined : digestOf(contentId)
    if (digest !== undefined) known.digest = digest
    if (fileId !== null) known.file_id = fileId
    const who = { operation_id: operationId, digest, file_id: fileId ?? undefined }
    if (inTrash || contentId === null) {
      // A file in the trash gives no note, and none is read from the pipeline for it; only its availability is asked.
      const pipeline = yield* view.availability
      yield* trace("MCP_NOTE_ABSENT", { ...who, reason: fileTrashed, pipeline: pipeline.state }, 9)
      return new McpSchema.CallToolResult({
        isError: false,
        content: [textOf({ operationId, pipeline, fileId, contentId, found: false, reason: fileTrashed })]
      })
    }

    // The pipeline's note is held while the page is cut: up to 16 MiB, kept for nothing longer.
    return yield* reading.withPermit(Effect.gen(function*() {
      const outcome = yield* view.note(contentId).pipe(Effect.result)
      const answerWithout = (reason: string, pipeline: Availability) =>
        trace("MCP_NOTE_ABSENT", { ...who, reason, pipeline: pipeline.state }, 9).pipe(
          Effect.as(new McpSchema.CallToolResult({
            isError: false,
            content: [textOf({ operationId, pipeline, fileId, contentId, found: false, reason })]
          }))
        )
      if (outcome._tag === "Failure") {
        const error = outcome.failure
        // A failure that passes by itself is an answer; one that doesn't is the server's.
        if (error.reason === "note_digest_mismatch" || (!error.retryable && error.reason !== "pipeline_unavailable")) {
          yield* trace("MCP_NOTE_FAILED", { ...who, reason: error.reason, retryable: error.retryable }, 10)
          return refused(`The server couldn't read this note: ${error.reason}. Operation ${operationId}.`)
        }
        return yield* answerWithout(error.reason, error.availability ?? (yield* view.availability))
      }
      const note = outcome.success
      if (!note.found) return yield* answerWithout("no_note", yield* view.availability)

      const bytes = Buffer.from(note.markdown, "utf8")
      const size = bytes.length
      const noteContentId = `sha256:${note.sha256}`
      const result = processingOfNote(contentId, note, size)
      if (input.noteContentId !== undefined && input.noteContentId !== noteContentId) {
        yield* trace("MCP_NOTE_CHANGED", {
          ...who, expected_note_sha256: digestOf(input.noteContentId), note_sha256: note.sha256, epoch: note.epoch
        }, 9)
        return refused(
          `The note changed since the page you started from: it is now ${noteContentId}, epoch ${note.epoch}, ` +
            `made from ${contentId}. Start again from offset 0 and read it again. Operation ${operationId}.`
        )
      }
      if (offset !== 0 && offset >= size) {
        yield* trace("MCP_NOTE_REFUSED", {
          operation_id: operationId, reason: "offset_out_of_range", digest, note_bytes: size, offset
        }, 9)
        return refused(`Offset ${offset} is at or past the end of the note, which is ${size} bytes long. Operation ${operationId}.`)
      }
      // A UTF-8 continuation byte starts no character.
      const continuation = (at: number) => (bytes[at]! & 0xc0) === 0x80
      if (offset < size && continuation(offset)) {
        yield* trace("MCP_NOTE_REFUSED", {
          operation_id: operationId, reason: "offset_inside_character", digest, note_bytes: size, offset
        }, 9)
        return refused(
          `Offset ${offset} is inside a character of the note, which is ${size} bytes long. ` +
            `Use the next of the previous page. Operation ${operationId}.`
        )
      }
      // The page ends at the last character boundary that fits.
      let end = Math.min(offset + maxBytes, size)
      while (end < size && continuation(end)) end--
      const next = end < size ? end : null
      const pipeline = yield* view.availability
      yield* trace("MCP_NOTE_READ", {
        ...who,
        epoch: note.epoch,
        note_sha256: note.sha256,
        note_bytes: size,
        offset,
        page_bytes: end - offset,
        next,
        state: result.state,
        final: result.final
      }, 9)
      return new McpSchema.CallToolResult({
        isError: false,
        content: [
          textOf({
            operationId,
            pipeline,
            fileId,
            contentId,
            found: true,
            note: { contentId: noteContentId, bytes: size, epoch: note.epoch },
            state: result.state,
            ...(result.why === undefined ? {} : { why: result.why }),
            final: result.final,
            describe: stageOf(note.describe),
            ...(describesRecording(note.markdown) ? { speakers: "not_marked" } : {}),
            page: { offset, bytes: end - offset, next }
          }),
          { type: "text" as const, text: bytes.subarray(offset, end).toString("utf8") }
        ]
      })
    }))
  })

  yield* server.addTool({
    tool: new McpSchema.Tool({
      name: "read_note",
      description: readNoteDescription,
      inputSchema: Schema.toJsonSchemaDocument(ReadNoteParameters, { onExcessProperty: "error" }).schema as McpSchema.ToolJson,
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false }
    }),
    annotations: Context.empty(),
    // Strict as the other tools are: an unknown field is a malformed call, not a setting ignored.
    handle: (payload) =>
      Schema.decodeUnknownEffect(ReadNoteParameters)(payload ?? {}, { onExcessProperty: "error", errors: "all" }).pipe(
        Effect.mapError((error) => new McpSchema.InvalidParams({ message: error.message })),
        Effect.flatMap((input) => {
          const operationId = randomUUID()
          const known: { digest?: string; file_id?: string } = {}
          return read(operationId, input, known).pipe(
            Effect.catchCauseIf(Cause.hasDies, (cause) =>
              trace("MCP_NOTE_FAILED", {
                operation_id: operationId, ...known, reason: "unexpected", error_class: errorClassOf(cause)
              }, 10).pipe(
                Effect.as(refused(`An error inside the server stopped the call. Operation ${operationId}.`))
              ))
          )
        })
      )
  })
})).pipe(Layer.provide(McpServer.McpServer.layer))
