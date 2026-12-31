// The operations tools of the MCP endpoint (SPEC-324, DEC-433). Three read-only tools show every status an agent needs
// (`operations_status`, `diagnostics_export`, `update_status`); two act, and each asks the person through MCP elicitation
// before it does anything (`retry_group`, `service_resume`). There is no update or rollback tool: an input flag is never a
// confirmation, and the updater runs from its command file only.
//
// Errors are closed codes: `person_not_asked`, `person_declined`, `busy`, `not_available`, `not_stopped`, `invalid_input`.
import { Cause, Context, Effect, Exit, Option, Schema } from "effect"
import { McpSchema, McpServer, Tool, Toolkit } from "effect/ai"
import { randomUUID } from "node:crypto"
import { pipelineTrace } from "./PipelineProcess.ts"
import { makeOperations, OperationsRefused } from "./Operations.ts"
import { olderMethod, renewalQuestion } from "./Renewal.ts"

const Answer = Schema.Record(Schema.String, Schema.Unknown)
const closed = Context.make(Tool.Strict, true).pipe(Context.add(Tool.OpenWorld, false))
const reads = closed.pipe(Context.add(Tool.Readonly, true), Context.add(Tool.Destructive, false), Context.add(Tool.Idempotent, true))
const acts = closed.pipe(Context.add(Tool.Readonly, false), Context.add(Tool.Destructive, false), Context.add(Tool.Idempotent, false))
const dependencies = [McpSchema.McpRequestContext]

const OperationsStatus = Tool.make("operations_status", {
  description: "Read this workspace's operations: the release, each service's state (and whether it stopped for a repeating failure), each " +
    "queue group with its failure class, retry time and starts used, the models' versions, free space, the last verified backup, the last cleanup and the " +
    "update state. A read starts no probe, retry or repair. A value nobody could read is never shown as an empty or a good one: `unread` lists each part " +
    "that could not be read as {part, reason} (search, pipeline_groups, update, files; empty when all was read), and the value itself is then `null` or `unknown`. " +
    "A group's `count` is `null` when it is not known (a graph run that failed, was refused or was stopped by the server): that is not 0. `startsUsed` is `null` for the " +
    "vectors' group and the graph's, a real count for an index delivery group, and `startsLimit` is a number only for convert and describe. " +
    "The group `older_method` is no failure: its `count` files have a finished text that an earlier version of the app made and that would be made better now, and `renewal` says what " +
    "renewing them does; while it runs its state is `renewing` and `count` is what is left.",
  parameters: Tool.EmptyParams, success: Answer
}).annotateMerge(reads)

const DiagnosticsExport = Tool.make("diagnostics_export", {
  description: "The retained diagnostics of repeating failures and the current operations status as one JSON text with no names, paths, contents, item identifiers, keys or URLs. " +
    "`unread` lists the parts that could not be read; a `null` count or `unknown` state beside it means not known, not none.",
  parameters: Tool.EmptyParams, success: Answer
}).annotateMerge(reads)

const UpdateStatusTool = Tool.make("update_status", {
  description: "The state of the last update and whether one was interrupted. `state` is `null` with `journalUnreadable: true` (and `unread` naming `update`) when the updater's journal could not be read: not known. " +
    "`state` `null` with `journalUnreadable: false` is no update yet, even when `unread` names `update` because only `status.json` was damaged. " +
    "This server has no tool that starts an update or a rollback.",
  parameters: Tool.EmptyParams, success: Answer
}).annotateMerge(reads)

const Stage = Schema.Literals(["convert", "describe", "index", "graph"])
const RetryGroup = Tool.make("retry_group", {
  description: "Retry one group of failed work in this workspace. stage is convert, describe, index or graph; reason is a failure code exactly as one group of " +
    "operations_status shows it. convert and describe open a new epoch for each unit (at most 500 per call); graph starts one run through the same checks as the button. " +
    "stage convert with the reason older_method renews every file an earlier version of the app made, one at a time after all other work, for as long as that takes; its outcome is started, and busy while it runs. " +
    "The answer's outcome is queued, started, nothing_to_retry or not_read: not_read means the list of files could not be read to its end and nothing was started (units is null; `unread` names files), " +
    "and nothing_to_retry is said only after every page was read. " +
    "The server asks the PERSON through elicitation and acts only on a yes; a client that cannot be asked gets person_not_asked and nothing changes.",
  parameters: Schema.Struct({
    stage: Stage,
    reason: Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,63}$/u))
  }),
  success: Answer, failure: OperationsRefused, dependencies
}).annotateMerge(acts)

const ServiceResume = Tool.make("service_resume", {
  description: "Clear a stop for a repeating failure and allow one new start of pipeline, search or graph. The server asks the PERSON through elicitation first.",
  parameters: Schema.Struct({ service: Schema.Literals(["pipeline", "search", "graph"]) }),
  success: Answer, failure: OperationsRefused, dependencies
}).annotateMerge(acts)

export const OperationsTools = Toolkit.make(OperationsStatus, DiagnosticsExport, UpdateStatusTool, RetryGroup, ServiceResume)

const Confirm = Schema.Struct({ confirm: Schema.Boolean.annotate({ description: "Yes: do it." }) })

/** Asks the person by elicitation; anything but a clear yes from a client that was asked is a refusal. */
const ask = (request: McpSchema.McpRequestContext["Service"], message: string) => Effect.gen(function*() {
  const capability = request.clientCapabilities.elicitation
  if (capability === undefined || (capability.form === undefined && capability.url !== undefined)) return "not_asked" as const
  const client = yield* Effect.serviceOption(McpSchema.McpServerClient)
  if (Option.isNone(client)) return "not_asked" as const
  const exit = yield* Effect.exit(McpServer.elicit({ message, schema: Confirm }).pipe(
    Effect.provideService(McpSchema.McpServerClient, client.value)))
  if (Exit.isSuccess(exit)) return exit.value.confirm ? "accepted" as const : "declined" as const
  if (Cause.hasInterruptsOnly(exit.cause)) return "declined" as const
  const error = Cause.findErrorOption(exit.cause)
  return Option.isSome(error) && error.value.cause === undefined ? "declined" as const : "not_asked" as const
})

export const OperationsToolHandlers = OperationsTools.toLayer(Effect.gen(function*() {
  const operations = yield* makeOperations

  return OperationsTools.of({
    operations_status: () => operations.status(randomUUID()),
    diagnostics_export: () => operations.diagnostics(randomUUID()).pipe(Effect.map(({ operationId, export: exported }) => ({ operationId, export: exported }))),
    update_status: () => operations.updateStatus(),
    service_resume: (input) => Effect.gen(function*() {
      const request = yield* McpSchema.McpRequestContext
      const operationId = randomUUID()
      yield* operations.checkResume(input.service, operationId)
      const answer = yield* ask(request, `An agent asks to resume the ${input.service} service of this workspace, which stopped after repeating failures. It will start once more. Resume it?`)
      if (answer !== "accepted") {
        yield* Effect.sync(() => pipelineTrace("McpOperations", "OPERATIONS_ACTION", {
          workspace: operations.workspace, operation_id: operationId, channel: "mcp", action: "service_resume", confirmation: answer
        }, 9))
        return yield* operations.refused(answer === "not_asked" ? "person_not_asked" : "person_declined", operationId)
      }
      return yield* operations.resume(input.service, operationId, "mcp", answer)
    }),
    retry_group: (input) => Effect.gen(function*() {
      const request = yield* McpSchema.McpRequestContext
      const operationId = randomUUID()
      yield* operations.checkRetry(input.stage, input.reason, operationId)
      const older = input.stage === "convert" && input.reason === olderMethod ? yield* operations.olderFiles(operationId) : undefined
      if (older?.running) return yield* operations.refused("busy", operationId)
      if (older?.files === 0) return { operationId, outcome: "nothing_to_retry", units: 0, refused: 0, unread: [] }
      // What this press does and costs is said before it, as beside the button of the page (SPEC-339, AC-3).
      const unread = input.stage === "convert" && input.reason === "pages_unread"
      const files = unread ? (yield* operations.status(operationId)).groups.find((group) => group.stage === "convert" && group.reason === input.reason)?.count : null
      const answer = yield* ask(request, older !== undefined ? renewalQuestion(older) : unread
        ? `An agent asks to read the pictures that were left unread in ${files ?? "an unknown number of"} file(s) of this workspace. One retry takes at most 500 files, reads up to 16 pictures of each ` +
          "and describes the file again. A cloud model bills for both; no figure is known before. A PDF, web page or e-book with more pictures, or any file with one the model could not read, stays here, " +
          "and every retry reads and bills its first 16 again. What a cloud model reads or describes counts toward the spending limit, when one is set; " +
          "a picture of a cloud model whose cost nobody names counts as USD 0.02. A model on this computer costs nothing. Retry it?"
        : `An agent asks to retry the ${input.stage} work of this workspace that failed with ${input.reason}. Retry it?`)
      if (answer !== "accepted") {
        yield* Effect.sync(() => pipelineTrace("McpOperations", "OPERATIONS_ACTION", {
          workspace: operations.workspace, operation_id: operationId, channel: "mcp", action: "retry_group", confirmation: answer
        }, 9))
        return yield* operations.refused(answer === "not_asked" ? "person_not_asked" : "person_declined", operationId)
      }
      return yield* operations.retry(input.stage, input.reason, operationId, "mcp", answer)
    })
  })
}))
