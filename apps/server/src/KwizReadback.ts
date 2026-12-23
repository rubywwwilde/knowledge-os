import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Context, Effect, Layer, Schema } from "effect"
import { McpServer, Tool, Toolkit } from "effect/ai"
import { randomUUID } from "node:crypto"
import { BlobStore } from "./BlobStore.ts"
import { contentInTrash } from "./FileTrash.ts"
import { FileHistory, makeCatalog, Occurrence } from "./KwizHistory.ts"
import { buildWords, receipt } from "./KwizWords.ts"
import { beginRead } from "./OriginalRead.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { PipelineView } from "./PipelineView.ts"
import { CurrentWorkspace } from "./Workspace.ts"

export const VersionInput = Schema.Struct({
  fileId: Schema.String.check(Schema.isMinLength(1), Schema.isMaxLength(200), Schema.isPattern(/^\S+$/u)),
  version: Schema.optionalKey(Schema.Int.check(Schema.isGreaterThan(0)))
})
const Stage = Schema.Struct({ state: Schema.String, reason: Schema.optionalKey(Schema.String), at: Schema.optionalKey(Schema.String) })
const VersionAnswer = Schema.Struct({
  operationId: Schema.String, ...FileHistory.fields,
  selected: Schema.Struct({
    ...Occurrence.fields, saved: Schema.Literal(true), original: Stage, conversion: Stage, description: Stage,
    index: Stage, graph: Stage, epoch: Schema.NullOr(Schema.Int), noteContentId: Schema.NullOr(Schema.String)
  })
})
// The ordinary install: per version the app does not know whether the words or the graph took it, so it says nothing.
const { index: _index, graph: _graph, ...ordinaryFields } = VersionAnswer.fields.selected.fields
const OrdinaryAnswer = Schema.Struct({
  operationId: Schema.String, ...FileHistory.fields, selected: Schema.Struct(ordinaryFields)
})
export class MissingVersion extends Schema.TaggedError<MissingVersion>()("MissingVersion", {
  message: Schema.String, operationId: Schema.String
}) {}

const stage = (s: typeof Stage.Type) => ({ state: s.state,
  ...(s.reason ? { reason: s.reason } : {}), ...(s.at ? { at: s.at } : {}) })

export const refusedVersion = (operationId: string, channel: string, reason: string) => {
  pipelineTrace("Kwiz", "KWIZ_FILE_VERSIONS", { operation_id: operationId, channel, outcome: "refused", reason })
  return new MissingVersion({ operationId,
    message: reason === "stale" ? "History is changing. Try again." : "This file version is unavailable." })
}

const makeReadback = Effect.gen(function*() {
  const workspace = yield* CurrentWorkspace
  const ordinary = !workspace.checkInput
  const store = yield* LakeStore
  const catalog = yield* makeCatalog
  const view = yield* PipelineView
  const blobs = yield* BlobStore
  const words = !!workspace.checkInput?.worker && workspace.env.KWIZ_READBACK === "words"
  const versions = Effect.fnUntraced(function*(
    input: typeof VersionInput.Type, operationId: string, channel: "http" | "mcp"
  ): Effect.fn.Return<typeof VersionAnswer.Type | typeof OrdinaryAnswer.Type, MissingVersion> {
    const stale = () => refusedVersion(operationId, channel, "stale")
    const snapshot = yield* catalog(input.fileId).pipe(Effect.mapError(stale))
    const file = snapshot.files.get(input.fileId)
    const v = file?.history.find(row => row.version === (input.version ?? file.current.version))
    if (!file || !v) return yield* refusedVersion(operationId, channel, "unavailable")
    const digest = v.contentId.slice(7)
    const original = yield* Effect.scoped(Effect.gen(function*() {
      const op = yield* beginRead(channel, digest)
      const blob = yield* blobs.open(v.contentId, op, undefined).pipe(Effect.result)
      if (blob._tag === "Success" && blob.success.size === v.size) return { state: "verified", op: op.id }
      op.state.result = "error"
      return { state: "error", reason: blob._tag === "Failure" ? blob.failure.code ?? "unreadable" : "size_mismatch", op: op.id }
    }))
    const row = yield* receipt(view, v.contentId)
    const unavailable = { state: "unavailable", reason: "receipt_unavailable" }
    const conversion = row ? stage(row.convert) : unavailable
    const description = row ? stage(row.describe) : unavailable
    const graph = { state: "off", reason: "extraction_disabled" }
    let index: typeof Stage.Type = { state: "off", reason: "words_disabled" }
    if (ordinary) {
      yield* snapshot.check.pipe(Effect.mapError(stale))
      pipelineTrace("Kwiz", "KWIZ_FILE_VERSIONS", {
        operation_id: operationId, channel, file_id: /^[a-f0-9-]{36}$/.test(file.fileId) ? file.fileId : undefined,
        version: v.version, digest, original_operation_id: original.op, original: original.state,
        conversion: conversion.state, description: description.state,
        epoch: row?.epoch, note_digest: row?.note?.sha256, outcome: "read", reason: original.reason ?? "verified"
      })
      return { operationId, ...file, selected: { ...v, saved: true, original: stage(original),
        conversion, description, epoch: row?.epoch ?? null, noteContentId: row?.note ? "sha256:" + row.note.sha256 : null } }
    }
    if (words) {
      const build = yield* buildWords(catalog, view, operationId, channel)
      const member = build.entries.find(e => e.contentId === v.contentId && e.epoch === row?.epoch && e.sha256 === row.note?.sha256)
      index = member ? { state: "indexed", reason: "words" }
        : build.excluded.has(v.contentId) ? { state: "excluded", reason: "not_text" }
        : { state: build.diagnostics.reason === "conversion_pending" ? "pending" : "unavailable",
            reason: build.diagnostics.complete ? "receipt_changed" : build.diagnostics.reason }
    }
    yield* snapshot.check.pipe(Effect.mapError(stale))
    pipelineTrace("Kwiz", "KWIZ_FILE_VERSIONS", {
      operation_id: operationId, channel, file_id: /^[a-f0-9-]{36}$/.test(file.fileId) ? file.fileId : undefined,
      version: v.version, digest, original_operation_id: original.op, original: original.state,
      conversion: conversion.state, description: description.state, index: index.state, graph: graph.state,
      epoch: row?.epoch, note_digest: row?.note?.sha256, outcome: "read", reason: original.reason ?? "verified"
    })
    return { operationId, ...file, selected: { ...v, saved: true, original: stage(original),
      conversion, description, index, graph, epoch: row?.epoch ?? null,
      noteContentId: row?.note ? "sha256:" + row.note.sha256 : null } }
  })
  // Only the protected profile refuses the bytes of a content in the trash; the ordinary install serves them as before.
  return { ordinary, versions, words, catalog, view, trashed: (id: string) => !ordinary && contentInTrash(store, id) }
})

export const Readback = Context.Reference<Effect.Success<typeof makeReadback> | undefined>("knowledge-os/server/Readback", { defaultValue: () => undefined })
export const ReadbackLive = Layer.effect(Readback, makeReadback)

const annotations = Context.make(Tool.Strict, true).pipe(
  Context.add(Tool.OpenWorld, false), Context.add(Tool.Readonly, true),
  Context.add(Tool.Destructive, false), Context.add(Tool.Idempotent, true)
)
const tools = Toolkit.make(Tool.make("file_versions", {
  description: "Read the saved versions of a file, in sync order. Select by version number (default current). Verify the original and inspect its processing stages.",
  parameters: VersionInput, success: VersionAnswer, failure: MissingVersion
}).annotateMerge(annotations))
const ordinaryTools = Toolkit.make(Tool.make("file_versions", {
  description: "Read the saved versions of a file, in the order they were recorded. Select by version number (default current). " +
    "Verify the original and inspect its conversion and description. An earlier original is read with read_file and its version number.",
  parameters: VersionInput, success: OrdinaryAnswer, failure: MissingVersion
}).annotateMerge(annotations))

export const VersionTool = Layer.unwrap(Effect.gen(function*() {
  const readback = yield* Readback
  if (!readback) return Layer.empty
  const via = (input: typeof VersionInput.Type) => readback.versions(input, randomUUID(), "mcp")
  if (readback.ordinary) {
    return McpServer.toolkit(ordinaryTools).pipe(Layer.provide(ordinaryTools.toLayer(Effect.succeed(ordinaryTools.of({
      file_versions: input => via(input) as Effect.Effect<typeof OrdinaryAnswer.Type, MissingVersion>
    })))))
  }
  return McpServer.toolkit(tools).pipe(Layer.provide(tools.toLayer(Effect.succeed(tools.of({
    file_versions: input => via(input) as Effect.Effect<typeof VersionAnswer.Type, MissingVersion>
  })))))
}))
