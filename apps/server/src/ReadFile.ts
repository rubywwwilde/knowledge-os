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
import { contentHash } from "@knowledge-os/lake/File"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as MediaType from "@knowledge-os/lake/MediaType"
import { shown } from "@knowledge-os/lake/MediaType"
import { Reads } from "@knowledge-os/lake/queries"
import { Context, Effect, Layer, Result, Schema, Semaphore } from "effect"
import { McpSchema, McpServer } from "effect/ai"
import { BlobStore } from "./BlobStore.ts"
import { fileInTrash, fileTrashed } from "./FileTrash.ts"
import { Readback } from "./KwizReadback.ts"
import { beginRead } from "./OriginalRead.ts"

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

// On the ordinary install an earlier version is read by its number in file_versions.
const WithVersion = Schema.Struct({
  ...Parameters.fields,
  version: Schema.optionalKey(Schema.Int.check(Schema.isGreaterThan(0)).annotate({
    description: "An earlier version's number, from file_versions. Left out: the current version."
  }))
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
  const lake = yield* Effect.context<LakeStore>()
  const store = yield* LakeStore
  const reading = Semaphore.makeUnsafe(atOnce)
  const readback = yield* Readback
  const parameters = readback?.ordinary ? WithVersion : Parameters

  const read = Effect.fnUntraced(function*(id: string, asked?: number) {
    const op = yield* beginRead("mcp")
    const refuse = (reason: string, message: string) => {
      op.state.result = "error"
      op.log("MCP_FILE_REFUSED", { reason })
      return refused(`${message} Operation ${op.id}.`)
    }
    op.step("lookup")
    const found = yield* Reads.file(id).pipe(Effect.provideContext(lake), Effect.result)
    if (Result.isFailure(found)) return refuse(found.failure._tag, found.failure.message)
    const { object } = found.success
    let { facts, version } = found.success
    op.fields.file_id = object.id
    op.fields.digest = contentHash(version.contentId)
    const name = object.name === "" ? id : object.name
    if (fileInTrash(store, id)) {
      return refuse(fileTrashed, `${name} is in the trash, so its bytes are not given. Use restore to bring it back.`)
    }
    if (asked !== undefined && readback) {
      const snapshot = yield* readback.catalog(id).pipe(Effect.result)
      if (Result.isFailure(snapshot)) return refuse("HISTORY_CHANGING", "History is changing. Try again.")
      const row = snapshot.success.files.get(id)?.history.find((v) => v.version === asked)
      if (!row) return refuse("NO_SUCH_VERSION", `${name} has no version ${asked}. file_versions lists the numbers.`)
      version = { contentId: row.contentId, size: row.size, modifiedAt: row.modifiedAt }
      facts = { ...facts, path: row.path, mediaType: row.path === null ? MediaType.unknown : MediaType.of(row.path) }
      op.fields.digest = contentHash(version.contentId)
    }
    if (version.size > largest) {
      return refuse(
        "TOO_LARGE",
        `${name} is ${megabytes(version.size)}; read_file gives at most ${megabytes(largest)}. ` +
          "The owner can download it from the file's page in the web app."
      )
    }
    const result = yield* reading.withPermit(Effect.scoped(blobs.open(version.contentId, op, largest))).pipe(Effect.result)
    if (Result.isFailure(result) || !result.success.bytes) {
      return refuse(Result.isFailure(result) ? result.failure.code ?? "UNAVAILABLE" : "UNAVAILABLE",
        `The server has no bytes for ${asked === undefined ? `${name}'s current version` : `this version of ${name}`}, ${version.contentId}.`)
    }
    const bytes = result.success.bytes
    op.step("delivery")
    const file = {
      operationId: op.id,
      id,
      name: object.name,
      path: facts.path,
      gone: facts.gone,
      mediaType: facts.mediaType,
      version,
      ...(asked === undefined ? {} : { versionNumber: asked })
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
    op.state.result = "success"
    op.log("MCP_FILE_VERIFIED", asked === undefined ? { size: bytes.length } : { size: bytes.length, version: asked })
    return new McpSchema.CallToolResult({ content: [{ type: "text", text: JSON.stringify(file) }, content] })
  }, Effect.scoped)

  yield* server.addTool({
    tool: new McpSchema.Tool({
      name: "read_file",
      description: readback?.ordinary
        ? description + " Give `version`, a number from file_versions, to read an earlier version of the file instead."
        : description,
      inputSchema: Schema.toJsonSchemaDocument(parameters, { onExcessProperty: "error" }).schema as McpSchema.ToolJson,
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false }
    }),
    annotations: Context.empty(),
    // Strict as the other tools are: an unknown field is a malformed call, not a setting ignored.
    handle: (payload) =>
      Schema.decodeUnknownEffect(parameters)(payload ?? {}, { onExcessProperty: "error", errors: "all" }).pipe(
        Effect.mapError((error) => new McpSchema.InvalidParams({ message: error.message })),
        Effect.flatMap((input) => read(input.id, (input as { readonly version?: number }).version))
      )
  })
})).pipe(Layer.provide(McpServer.McpServer.layer))
