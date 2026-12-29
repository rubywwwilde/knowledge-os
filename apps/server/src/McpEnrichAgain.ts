// The MCP tool `enrich_again` (SPEC-114, S3; docs/mcp-schema.md): it starts one description of a file's current version from its stored base.
// It is the one pipeline tool that acts, and it is off unless the workspace's own models file turns it on (`mcp_enrich_again`). It holds
// no logic of its own: `EnrichAgain.ts` makes S2's checks, keeps the daily limit's ledger and asks the pipeline view, as the web app's
// route does.
//
// Registered on the MCP server directly, as `read_note` is, so a refusal is an error result (`isError: true`) whose text names the
// operation ID, the `reason` and the message. An input with a field beyond `fileId` and `contentId` is `-32602` and never reaches here.
//
// The service is looked up when the endpoint is built, not required by the layer's type: an endpoint built without it (the tests of the
// other tools) simply has no `enrich_again`, and `Workspaces.ts` builds every workspace's with it (WorkspacesWiring.test.ts checks).
import { Cause, Context, Effect, Layer, Option, Schema } from "effect"
import { McpSchema, McpServer } from "effect/ai"
import { randomUUID } from "node:crypto"
import { EnrichAgain, loggedFileId } from "./EnrichAgain.ts"
import { pipelineTrace } from "./PipelineProcess.ts"

const Parameters = Schema.Struct({
  fileId: Schema.String.check(Schema.isMaxLength(64)).annotate({
    description: "The file's ID, from list_objects. The call acts on the file's current version."
  }),
  contentId: Schema.String.check(Schema.isPattern(/^sha256:[0-9a-f]{64}$/u)).annotate({
    description: "The current version's content ID, as processing shows it: sha256: and 64 lowercase hexadecimal digits."
  })
})

export const description = "Start one description of the file's current version from its stored base. " +
  "If section data is missing, the pipeline may first reread the original DOCX, PDF or CSV locally. " +
  "It may spend up to USD 0.50, counted against the workspace's daily limit for agents. " +
  "It is off unless the workspace's models file turns it on; an instance's owner does that. " +
  "It is accepted only when processing shows enrichAgain: true for that version. Current model and egress settings still apply. " +
  "The answer says the new epoch (null while the service has the request queued) and whether the service acknowledged it; " +
  "read the outcome with processing. A refusal says why and starts nothing."

const failed = (text: string) =>
  new McpSchema.CallToolResult({ isError: true, content: [{ type: "text", text }] })

export const EnrichAgainTool = Layer.effectDiscard(Effect.gen(function*() {
  const server = yield* McpServer.McpServer
  const found = yield* Effect.serviceOption(EnrichAgain)
  if (Option.isNone(found)) return
  const again = found.value

  const call = (input: typeof Parameters.Type) =>
    again.ask("mcp", input.fileId, input.contentId).pipe(
      Effect.map((accepted) =>
        new McpSchema.CallToolResult({
          isError: false,
          content: [{
            type: "text" as const,
            text: JSON.stringify({
              operationId: accepted.operationId, fileId: input.fileId, contentId: accepted.contentId,
              epoch: accepted.epoch, acknowledged: accepted.acknowledged
            })
          }]
        })),
      Effect.catchTag("EnrichAgainRefused", (error) =>
        Effect.succeed(failed(
          `${error.message} Reason: ${error.reason}.` +
            (error.details === undefined ? "" : ` ${Object.entries(error.details).map(([key, value]) => `${key}: ${value}`).join(", ")}.`) +
            ` Operation ${error.operationId}.`
        ))),
      Effect.catchCauseIf(Cause.hasDies, (cause) => {
        const operationId = randomUUID()
        const squashed = Cause.squash(cause)
        return Effect.sync(() => pipelineTrace("EnrichAgain", "ENRICH_AGAIN_REFUSED", {
          operation_id: operationId, origin: "mcp", file_id: loggedFileId(input.fileId), digest: input.contentId.slice("sha256:".length),
          reason: "internal_error", status: 500, error_class: squashed instanceof Error ? squashed.constructor.name : typeof squashed
        }, 10)).pipe(Effect.as(failed(`An error inside the server stopped the call. Reason: internal_error. Operation ${operationId}.`)))
      })
    )

  yield* server.addTool({
    tool: new McpSchema.Tool({
      name: "enrich_again",
      description,
      inputSchema: Schema.toJsonSchemaDocument(Parameters, { onExcessProperty: "error" }).schema as McpSchema.ToolJson,
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true }
    }),
    annotations: Context.empty(),
    // Strict as the other tools are: an unknown field is a malformed call, not a setting ignored.
    handle: (payload) =>
      Schema.decodeUnknownEffect(Parameters)(payload ?? {}, { onExcessProperty: "error", errors: "all" }).pipe(
        Effect.mapError((error) => new McpSchema.InvalidParams({ message: error.message })),
        Effect.flatMap(call)
      )
  })
})).pipe(Layer.provide(McpServer.McpServer.layer))
