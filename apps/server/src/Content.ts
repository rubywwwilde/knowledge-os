// The bytes of a content, for a file's page (docs/model.md, "Content"): `GET /content/<content
// ID>`, such as `/content/sha256:9f86…`, answers with the blob the store keeps for it
// (BlobStore.ts).
//
// The address names the content, not the file. A file's page links to the content of the version
// it shows, so what comes down is what the page says, also when the file has changed since, and
// the server reads nothing from the Lake to answer. The bytes of a content never change, so a
// browser may keep them for good.
//
// Without more, the bytes go out as a download: `Content-Disposition: attachment` and the type
// `application/octet-stream`, whatever the file is. A file from the watched folder can be an HTML
// page, and shown in the browser at this address its scripts would run as the web app's own, able
// to read and change the Lake. The page that links here gives the download its name.
//
// A page that shows the file asks with `?type=<media type>`, and gets the bytes under that type
// to show in place. Only the types a browser shows without running anything the file brings are
// answered so: pictures, PDF, sound and video (packages/lake, MediaType.ts, `shown`). Any other
// type is refused. The address doesn't say which file the bytes belong to, so the type is the
// asker's word; asking for the bytes of an HTML page as a picture shows a broken picture.
//
// `Range: bytes=…` gets a part of the bytes: a video is sought through, and the start of a long
// text is read without the rest.
//
// Only the owner's devices reach it, as with the pages, sync and MCP (LocalOnly.ts).
import { shown } from "@knowledge-os/lake/MediaType"
import { Effect, FileSystem, Layer, Predicate } from "effect"
import { HttpPlatform, HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { BlobStore } from "./BlobStore.ts"
import * as LocalOnly from "./LocalOnly.ts"

const always = {
  "x-content-type-options": "nosniff",
  "cache-control": "private, max-age=31536000, immutable",
  "accept-ranges": "bytes"
}

// Also the answer to an address that isn't a content ID: it names no content.
const missing = HttpServerResponse.text("The server has no bytes for this content.", { status: 404 })

const notShown = HttpServerResponse.text(
  "Knowledge OS gives bytes under their own type only for pictures, PDF, sound and video. Leave ?type out to download them.",
  { status: 400 }
)

// The part of `size` bytes that a `Range` header asks for, as the first byte and how many.
// "whole" when there is no header, or one this server doesn't follow, such as several ranges:
// the whole is then a right answer. "none" when the range lies outside the bytes.
export const partOf = (
  range: string | undefined,
  size: number
): "whole" | "none" | { readonly start: number; readonly length: number } => {
  const asked = range === undefined ? null : /^bytes=(\d*)-(\d*)$/.exec(range.trim())
  if (asked === null) return "whole"
  const [, first = "", last = ""] = asked
  if (first === "" && last === "") return "whole"
  // `-500`: the last 500 bytes.
  const start = first === "" ? Math.max(0, size - Number(last)) : Number(first)
  const end = first === "" || last === "" ? size - 1 : Math.min(Number(last), size - 1)
  return start > end || !Number.isSafeInteger(start) ? "none" : { start, length: end - start + 1 }
}

// The route without the blob store, so tests and main.ts can provide it.
export const ContentRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const blobs = yield* BlobStore
  const platform = yield* HttpPlatform.HttpPlatform
  const fs = yield* FileSystem.FileSystem
  yield* router.add(
    "GET",
    "/content/:contentId",
    Effect.gen(function*() {
      const { contentId } = yield* HttpRouter.params
      const blob = contentId === undefined ? undefined : blobs.pathOf(contentId)
      if (blob === undefined) return missing

      const type = (yield* HttpServerRequest.ParsedSearchParams)["type"]
      const inPlace = Predicate.isString(type) && shown(type) !== undefined && shown(type) !== "text"
      if (type !== undefined && !inPlace) return notShown
      const headers = { ...always, "content-disposition": inPlace ? "inline" : "attachment" }
      const contentType = inPlace ? type : "application/octet-stream"

      const request = yield* HttpServerRequest.HttpServerRequest
      return yield* Effect.gen(function*() {
        const size = Number((yield* fs.stat(blob)).size)
        const part = partOf(request.headers["range"], size)
        if (part === "none") {
          return HttpServerResponse.empty({ status: 416, headers: { ...always, "content-range": `bytes */${size}` } })
        }
        if (part === "whole") return yield* platform.fileResponse(blob, { contentType, headers })
        return yield* platform.fileResponse(blob, {
          status: 206,
          contentType,
          headers: { ...headers, "content-range": `bytes ${part.start}-${part.start + part.length - 1}/${size}` },
          offset: part.start,
          bytesToRead: part.length
        })
      }).pipe(
        Effect.catchReason("PlatformError", "NotFound", () => Effect.succeed(missing)),
        // Anything else, such as a blob the server isn't allowed to read, is the server's fault.
        Effect.orDie
      )
    })
  )
})).pipe(Layer.provide(LocalOnly.layer))
