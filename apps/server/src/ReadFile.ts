// read_file, the MCP tool that gives an agent the bytes of a file's current version
// (docs/mcp-schema.md). The other tools are a toolkit in Mcp.ts, whose results are JSON only;
// this one answers with the bytes themselves, so it is registered on the MCP server directly:
//
// - a text, such as Markdown, CSV or JSON, as text, when its bytes are UTF-8;
// - a PNG, JPEG, GIF or WebP picture small enough for a model to take as an image (`pictureAtMost`)
//   as an image, which a model can look at;
// - anything else, such as a PDF, a DOCX or an MP4, as an embedded resource with the bytes and
//   their media type. Claude Code saves those to a file with the right extension and tells the
//   model where; the model then opens the file with its own tools, as it would one on the disk.
//   Another client may put the base64 in the model's context instead, where it is of little use.
//
// Before the bytes comes the file as JSON, in a text item: its path, whether it is gone, and the
// version read, whose contentId names exactly the bytes given, so the agent can write down which
// bytes it read. The result has no `structuredContent`: Claude Code gives the model only that when
// a result has it, and drops the text items, so a text file's words would never reach the model.
// A file that is gone from the folder still has its bytes, and reads as any other.
//
// The tool reads only; nothing the file brings is run. Only the owner's devices reach it, as with
// every MCP tool (LocalOnly.ts).
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { shown } from "@knowledge-os/lake/MediaType"
import { Reads } from "@knowledge-os/lake/queries"
import { Context, Effect, FileSystem, Layer, Schema, Semaphore } from "effect"
import { McpSchema, McpServer } from "effect/ai"
import { BlobStore } from "./BlobStore.ts"
import { fileInTrash, fileTrashed } from "./FileTrash.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { randomUUID } from "node:crypto"

// The most read_file gives in one answer, in bytes. The bytes travel as base64 in JSON, a third
// larger, and the server holds a call's bytes, base64 and JSON in memory at once. At this size
// the answer stays under the 16 MiB a client such as Claude Code is said to read, and within what
// a model's request carries. A larger file is downloaded from its page.
export const largest = 10_000_000

// The pictures a model looks at, up to a size whose base64 stays within the 5 MB a model takes
// for one picture. A larger picture, or any other kind, such as a BMP or a HEIC, goes as a resource.
const pictures = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"])
export const pictureAtMost = 3_750_000

// How many files are read from the blob store at once. Each read takes the whole file into memory,
// so a burst of calls waits here rather than reading every file together. Only the reading waits:
// an answer already read is encoded and sent while the next file is read.
const atOnce = 2

const Parameters = Schema.Struct({
  id: Schema.String.annotate({ description: "The file's ID, from list_objects or get_object." })
})

const description = "Read the bytes of a file's current version: a text as text, a PNG, JPEG, GIF or WebP " +
  "picture as an image, and anything else, such as a PDF, a DOCX or a video, as an embedded resource with its " +
  "media type. First comes the file as JSON, with the contentId that names exactly the bytes given. A file gone " +
  `from its folder still has its bytes. A file in the trash is refused until it is restored. A file over ${largest / 1_000_000} MB is refused; the owner can ` +
  "download it from the file's page in the web app."

const refused = (message: string) => new McpSchema.CallToolResult({ isError: true, content: [{ type: "text", text: message }] })

const megabytes = (size: number) => `${(size / 1_000_000).toFixed(1)} MB`

// The bytes' text when they are UTF-8; undefined when they aren't, and they go as a resource.
const utf8 = (bytes: Uint8Array): string | undefined => {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes)
  } catch {
    return undefined
  }
}

export const ReadFileTool = Layer.effectDiscard(Effect.gen(function*() {
  const server = yield* McpServer.McpServer
  const blobs = yield* BlobStore
  const fs = yield* FileSystem.FileSystem
  const lake = yield* Effect.context<LakeStore>()
  const store = yield* LakeStore
  const reading = Semaphore.makeUnsafe(atOnce)

  const read = Effect.fnUntraced(function*(id: string) {
    const { facts, object, version } = yield* Reads.file(id).pipe(Effect.provideContext(lake))
    const name = object.name === "" ? id : object.name
    // What was made of a file's bytes is not served while the file is in the trash (SPEC-094).
    if (fileInTrash(store, id)) {
      const operationId = randomUUID()
      pipelineTrace("ReadFile", "MCP_FILE_REFUSED", { operation_id: operationId, file_id: id, reason: fileTrashed }, 9)
      return refused(`${name} is in the trash, so its bytes are not given. Use restore to bring it back. Operation ${operationId}.`)
    }
    if (version.size > largest) {
      return refused(
        `${name} is ${megabytes(version.size)}; read_file gives at most ${megabytes(largest)}. ` +
          "The owner can download it from the file's page in the web app."
      )
    }
    const blob = blobs.pathOf(version.contentId)
    const bytes = blob === undefined ? undefined : yield* reading.withPermit(fs.readFile(blob)).pipe(
      Effect.catchReason("PlatformError", "NotFound", () => Effect.void),
      // Anything else, such as a blob the server isn't allowed to read, is the server's fault.
      Effect.orDie
    )
    if (bytes === undefined) return refused(`The server has no bytes for ${name}'s current version, ${version.contentId}.`)

    const file = {
      id,
      name: object.name,
      path: facts.path,
      gone: facts.gone,
      mediaType: facts.mediaType,
      version
    }
    const text = shown(facts.mediaType) === "text" ? utf8(bytes) : undefined
    const content: McpSchema.CallToolResult["content"][number] = text !== undefined
      ? { type: "text", text }
      : pictures.has(facts.mediaType) && bytes.length <= pictureAtMost
      ? { type: "image", data: bytes, mimeType: facts.mediaType }
      : {
        type: "resource",
        resource: { uri: `knowledge-os://content/${version.contentId}`, mimeType: facts.mediaType, blob: bytes }
      }
    return new McpSchema.CallToolResult({ content: [{ type: "text", text: JSON.stringify(file) }, content] })
  })

  yield* server.addTool({
    tool: new McpSchema.Tool({
      name: "read_file",
      description,
      inputSchema: Schema.toJsonSchemaDocument(Parameters, { onExcessProperty: "error" }).schema as McpSchema.ToolJson,
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false }
    }),
    annotations: Context.empty(),
    // Strict as the other tools are: an unknown field is a malformed call, not a setting ignored.
    handle: (payload) =>
      Schema.decodeUnknownEffect(Parameters)(payload ?? {}, { onExcessProperty: "error", errors: "all" }).pipe(
        Effect.mapError((error) => new McpSchema.InvalidParams({ message: error.message })),
        Effect.flatMap(({ id }) => read(id)),
        Effect.catchTags({
          ObjectNotFound: (error) => Effect.succeed(refused(error.message)),
          ChangeRefused: (error) => Effect.succeed(refused(error.message))
        })
      )
  })
})).pipe(Layer.provide(McpServer.McpServer.layer))
