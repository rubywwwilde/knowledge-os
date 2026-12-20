// The request scope outlives the HTTP handler. Finish after the body and the
// descriptor, including an interrupted hash or a client that stopped reading.
import { randomUUID } from "node:crypto"
import { Cause, Effect, Exit } from "effect"
import { traceFor, type TraceFields } from "./PipelineProcess.ts"
import { CurrentWorkspace } from "./Workspace.ts"

export const beginRead = Effect.fnUntraced(function*(channel: "http" | "mcp", digest?: string,
  preview?: { answer_operation_id: string; preview_operation_id: string; citation_id: string }) {
  const id = randomUUID()
  const write = traceFor((yield* CurrentWorkspace).id)
  const handler = channel === "http" ? "Content" : "ReadFile"
  const fields: TraceFields = { ...preview, operation_id: id, channel, digest }
  const state: TraceFields = {}
  let stage = "request"
  let failed = false
  const log = (block: string, facts: TraceFields = {}, importance = 9) =>
    write(block.startsWith("BLOB_") ? "BlobStore" : handler, block, { ...fields, stage, ...facts }, importance)
  const failure = (code: string, errorClass: string, block = "ORIGINAL_FAILED", openOrdinal?: number) => {
    failed = true
    log(block, { reason: code, code, error_class: errorClass, open_ordinal: openOrdinal }, 10)
  }
  let cancelled = false
  const observe = (exit: Exit.Exit<unknown, unknown>) => Effect.sync(() => {
    if (Exit.isFailure(exit)) {
      if (Cause.hasInterrupts(exit.cause)) cancelled = true
      else if (!failed) failure("READ_FAILED", "UnexpectedError")
    }
  })
  yield* Effect.addFinalizer((exit) => observe(exit).pipe(Effect.map(() => {
    const refused = state.result === "error" || Number(state.status) >= 400
    const outcome = cancelled ? "cancelled" : failed ? "failed" : refused ? "refused" : "completed"
    log("ORIGINAL_FINISHED", { ...state, outcome }, 9)
  })))
  log("ORIGINAL_STARTED", {}, 8)
  return {
    id, fields, state, log, failure, observe,
    step: (name: string) => { stage = name }
  }
})

export type OriginalRead = Effect.Success<ReturnType<typeof beginRead>>

// Preview reads keep both descriptors open until scope exit. Capture the
// ordinal in the descriptor's own callbacks, including reverse-order closes.
export const previewOpen = (read: OriginalRead, ordinal: 1 | 2): OriginalRead => ({
  ...read,
  log: (block, facts, importance) => read.log(block, { ...facts, open_ordinal: ordinal }, importance),
  failure: (code, errorClass, block) => read.failure(code, errorClass, block, ordinal)
})
