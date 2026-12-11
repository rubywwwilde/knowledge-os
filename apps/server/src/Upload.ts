// A file uploaded in the web app (docs/model.md, "File"): `POST /files?name=…&modified=…` with
// the file's bytes as the request's body. The server puts the bytes into the blob store
// (BlobStore.ts) and records a file with no folder and no path through `Files.record`, calling
// with the channel `ui`, as the person in the web app. It answers `{ "id": … }`, the new file's
// object.
//
// - `name` is the file's name on the device it comes from, such as `Дюна.pdf`, and becomes the
//   object's name. Left out, the file has no name.
// - `modified` is the file's modification time there, in milliseconds since 1970, as a browser
//   gives it. Left out, it is the time of the upload.
//
// Once the file is recorded, and before the answer, the pipeline layer is told of the new version
// (`UploadHandoff`, UploadNames.ts), in memory: the answer never waits for the pipeline. A hand-off that
// fails is logged and the answer is still `{ id }`: the file is recorded, and the next reconciliation
// finds the version. The route does nothing else with the name. The record and the hand-off are one
// uninterruptible step.
//
// The bytes are written to a file of their own as they arrive (`Uploads`), so the server never
// holds a whole file in memory, and the blob store takes that file in as it takes one from a
// watched folder. The files on their way in are in `uploads/` in the data directory (DataDir.ts):
// on the server's own disk, not in the system's temporary directory, which on some systems is
// kept in memory. With the blob store on the same disk, taking a file in can be a clone. One left
// by a server that stopped midway is of no use, and is deleted at the next start.
//
// Every upload is a new file: the same bytes sent twice are two files with the same content,
// stored once (docs/model.md, "Content"). Nothing is recorded unless every byte arrived.
//
// A request the server refuses gets `{ "message": … }`, in words for the person: status 400
// when the request is at fault, 500 when the server couldn't keep the file.
//
// Only the owner's devices reach it, as with the pages, sync and MCP (LocalOnly.ts). Whoever
// reaches it can fill the server's disk: there is no limit on a file's size.
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { modifiedAt } from "@knowledge-os/lake/File"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Files, type Lake } from "@knowledge-os/lake/operations"
import { Cause, Context, DateTime, Effect, Layer, Option, Path, Schema, type Scope, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import * as fs from "node:fs/promises"
import { BlobStore } from "./BlobStore.ts"
import * as DataDir from "./DataDir.ts"
import * as LocalOnly from "./LocalOnly.ts"
import * as Look from "./Look.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { attempt, type Unreadable } from "./Unreadable.ts"
import { UploadHandoff } from "./UploadNames.ts"
import { reportingStoreErrors } from "./LakeStoreError.ts"

// The files on their way in. A service of its own, so that main.ts has its directory ready
// before the server listens: a route that waited for the disk while it was attached would leave
// the requests that came meanwhile unanswered.
//
// It calls Node's file system itself, as the blob store does, so a failure has its reason in
// words (Unreadable.ts).
export class Uploads extends Context.Service<Uploads, {
  // Writes the bytes to a file of their own, one part at a time as they come, and says where the
  // file is and how it looks once the last part is written (Look.ts). The file is deleted when
  // the scope closes.
  readonly write: <E>(
    bytes: Stream.Stream<Uint8Array, E>
  ) => Effect.Effect<{ readonly file: string; readonly look: Look.Look }, Unreadable | E, Scope.Scope>
}>()("knowledge-os/server/Uploads") {
  static readonly layer = (directory: string) =>
    Layer.effect(
      Uploads,
      Effect.gen(function*() {
        const path = yield* Path.Path
        const root = path.resolve(directory)
        yield* attempt(async () => {
          await fs.rm(root, { recursive: true, force: true })
          await fs.mkdir(root, { recursive: true })
        }).pipe(Effect.tapError(() => Effect.logError(`The directory for uploads at ${root} can't be used.`)))

        const write = Effect.fnUntraced(function*<E>(bytes: Stream.Stream<Uint8Array, E>) {
          const file = path.join(root, randomUUID())
          yield* Effect.addFinalizer(() => Effect.promise(() => fs.rm(file, { force: true })))
          // The next part is asked for once this one is written.
          yield* Effect.scoped(Effect.gen(function*() {
            const handle = yield* Effect.acquireRelease(
              attempt(() => fs.open(file, "wx")),
              (handle) => Effect.promise(() => handle.close())
            )
            yield* Stream.runForEach(bytes, (part) => attempt(() => handle.writeFile(part)))
          }))
          return { file, look: Look.of(yield* attempt(() => fs.lstat(file, { bigint: true }))) }
        })

        return Uploads.of({ write })
      })
    )

  // The files on their way in in `uploads/` in the data directory.
  static readonly layerConfig = Layer.unwrap(Effect.gen(function*() {
    const path = yield* Path.Path
    return Uploads.layer(path.join(yield* DataDir.ensured, "uploads"))
  }))
}

const Asked = Schema.Struct({
  name: Schema.optional(Schema.String),
  modified: Schema.optional(Schema.FiniteFromString)
})

const refused = (message: string, status = 400) => HttpServerResponse.jsonUnsafe({ message }, { status })

const malformed = refused("The request isn't what the server takes here.")

const cutOff = refused("The upload stopped before the whole file arrived. Upload it again.")

// The route without the files on their way in, the blob store and the Lake, so tests and main.ts
// can provide them.
export const UploadRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const uploads = yield* Uploads
  const blobs = yield* BlobStore
  const lake = yield* Effect.context<Lake | LakeStore>()
  const reporting = reportingStoreErrors(Context.get(lake, LakeStore), { via: "route", tool: "POST /files", operation: "Files.record" })
  const handoff = yield* UploadHandoff

  // Tells the pipeline layer of the recorded version. Nothing here fails the upload.
  const handOver = (fileId: string, contentId: string, name: string | undefined) => {
    const operationId = randomUUID()
    const digest = contentId.slice("sha256:".length)
    return Effect.suspend(() => handoff({ fileId, contentId, name })).pipe(
      Effect.tap(() =>
        Effect.sync(() =>
          pipelineTrace("Upload", "UPLOAD_HANDED_OVER", {
            operation_id: operationId, file_id: fileId, digest, named: name !== undefined && name !== ""
          }, 8)
        )
      ),
      Effect.catchCause((cause) =>
        Effect.sync(() => {
          const error = Cause.squash(cause)
          const named = error instanceof Error ? error.constructor.name : "Unknown"
          pipelineTrace("Upload", "UPLOAD_HANDOFF_FAILED", {
            operation_id: operationId,
            file_id: fileId,
            digest,
            error_class: /^[A-Za-z0-9_]{1,40}$/.test(named) ? named : "Error"
          }, 10)
        })
      )
    )
  }

  yield* router.add(
    "POST",
    "/files",
    Effect.gen(function*() {
      const asked = yield* HttpServerRequest.schemaSearchParams(Asked).pipe(Effect.option)
      if (Option.isNone(asked)) return malformed
      const { modified, name } = asked.value
      const time = modified === undefined ? Option.some(yield* DateTime.now) : DateTime.make(modified)
      if (Option.isNone(time)) return malformed

      const request = yield* HttpServerRequest.HttpServerRequest
      const { file, look } = yield* uploads.write(request.stream)
      // A connection that broke can look like the end of the bytes. When the request said how
      // many there are, fewer is a file cut short.
      const said = request.headers["content-length"]
      if (said !== undefined && Number(said) !== Number(look.size)) return cutOff

      const content = yield* blobs.put(file, look)
      // The record and the hand-off are one step that nothing interrupts: a request that is cut off after the
      // file is recorded (the client going away, a shutdown) cannot leave a recorded version the pipeline
      // layer was never told of. The bytes' arrival and the blob store's part above stay interruptible.
      const recorded = yield* Effect.uninterruptible(
        Files.record({ name, version: { ...content, modifiedAt: modifiedAt(time.value) } }).pipe(
          reporting,
          Effect.provideService(Caller, { channel: "ui", client: null, person: owner, run: null }),
          Effect.provideContext(lake),
          Effect.tap((file) => handOver(file.id, content.contentId, name))
        )
      )
      return HttpServerResponse.jsonUnsafe({ id: recorded.id })
    }).pipe(
      Effect.scoped,
      Effect.catchTags({
        // The bytes stopped coming.
        HttpServerError: () => Effect.succeed(cutOff),
        Unreadable: (error) =>
          Effect.logWarning(`Upload: the server couldn't keep a file. ${error.reason}`).pipe(
            Effect.as(refused(`The server couldn't keep the file. ${error.reason}`, 500))
          ),
        // Nothing else writes to a file on its way in.
        Changed: (error) => Effect.die(error),
        // An operation refused, for example a modification time it doesn't take.
        ObjectNotFound: (error) => Effect.succeed(refused(error.message)),
        ChangeRefused: (error) => Effect.succeed(refused(error.message)),
        InvalidName: (error) => Effect.succeed(refused(error.message)),
        InvalidValue: (error) => Effect.succeed(refused(error.message))
      })
    )
  )
})).pipe(Layer.provide(LocalOnly.layer))
