import { Context, Effect, Layer, Option, Schema } from "effect"
import { McpSchema, McpServer } from "effect/ai"
import { randomUUID } from "node:crypto"
import { CitationInput, makeCitation } from "./CitationPreview.ts"
import { citationTrace } from "./CitationTrace.ts"

const decode = Schema.decodeUnknownOption(CitationInput)
export const ReadCitationTool = Layer.effectDiscard(Effect.gen(function*() {
  const server = yield* McpServer.McpServer
  const read = yield* makeCitation
  yield* server.addTool({
    tool: new McpSchema.Tool({
      name: "read_citation",
      description: "Open one original fragment from answer.statements[].destinations[].reference within 15 minutes. " +
        "Use answer.passages[].sourceReference to inspect retrieved material after rejection, without a claim. " +
        "Use preview.contextReference for up to one second of surrounding audio on each side of the same segment. " +
        "transcriptStartMs and transcriptEndMs describe the transcript, startMs and endMs the playback. Speech may extend beyond it. " +
        "A JSON text item gives the location or fallback. preview.precision says how exactly the place is marked: line (the cited line), " +
        "passage (the lines of the passage together, because the statement did not single one out) or page (the page opens, nothing is marked). " +
        "An image frame, PDF crop or speech clip follows as image or audio. " +
        "Only when choices are offered, repeat with the one-based choice. A refusal carries a reason and a sentence that says what happened: " +
        "ask the question again only for reference_unavailable and changed; for the others the sentence says what to do.",
      inputSchema: Schema.toJsonSchemaDocument(CitationInput, { onExcessProperty: "error" }).schema as McpSchema.ToolJson,
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false }
    }),
    annotations: Context.empty(),
    handle: Effect.fnUntraced(function*(payload) {
      const operationId = randomUUID()
      citationTrace("CITATION_REQUESTED", { operation_id: operationId, channel: "mcp", attempt: 1 })
      const input = decode(payload, { onExcessProperty: "error" })
      if (Option.isNone(input)) {
        citationTrace("CITATION_REJECTED", {
          operation_id: operationId, channel: "mcp", attempt: 1, reason: "invalid_request", fallback: true
        })
        return yield* new McpSchema.InvalidParams({ message: "Invalid citation request. Operation " + operationId })
      }
      const result = yield* read(operationId, input.value, "mcp")
      if (!("preview" in result)) return new McpSchema.CallToolResult({
        isError: true, content: [{ type: "text", text: JSON.stringify(result) }]
      })
      const preview = result.preview
      const content: Array<McpSchema.CallToolResult["content"][number]> = [
        { type: "text", text: JSON.stringify({ ...result, preview: { ...preview, data: undefined } }) }
      ]
      if (preview.kind === "time") content.push({ type: "audio", mimeType: "audio/wav", data: Buffer.from(preview.data, "base64") })
      if (preview.kind === "page" || preview.kind === "frame") content.push({ type: "image", mimeType: "image/png", data: Buffer.from(preview.data, "base64") })
      return new McpSchema.CallToolResult({ content })
    })
  })
})).pipe(Layer.provide(McpServer.McpServer.layer))
