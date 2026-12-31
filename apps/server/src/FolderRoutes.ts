// What the web app asks the server about its folders (docs/model.md, "Folder watch"):
//
// - `POST /folders` with `{ "path": … }`: watch the folder at that path on the server's disk
//   (FolderWatches.ts). The answer is `{ "folderId": … }`, the folder's object in the Lake. While a
//   watched folder isn't at its place, a new one gets status 409, the message and `away`, the folders
//   it may be: `[{ "folderId", "path", "known", "found" }]`, with how many of the known files are at
//   the new place. The same request with `"sameAs"`, the ID of one of them or null for none, answers it.
//   For a folder that is watched already it brings a look at it now, whatever the watch waits for.
// - `GET /folders`: `{ "folders": [ … ] }`, how each folder is doing (FolderWatches.ts, `FolderReport`):
//   its state, why it isn't read, and what of it couldn't be read. It asks no disk.
// - `GET /folders/browse?path=…`: the folders inside the one at that path, so a person can pick
//   a folder in the app without typing its path. Without `path` it starts at the home directory
//   of the user the server runs as.
//
// A request the server refuses gets status 400 and `{ "message": … }`, in words for the person; a folder asked for while the
// app is being updated (UpdatePause.ts) gets 503.
//
// Only the owner's devices reach these, as with the pages, sync and MCP (LocalOnly.ts). Whoever
// reaches them can see the names of the folders on the server's disk, and can have the server
// take in any folder it is allowed to read, whose files then come down from `/content`. That is
// more than the Lake holds, so the name in ALLOWED_HOST has to be one only the owner's devices
// reach, as LocalOnly.ts says.
import { Effect, Layer, Path, Predicate, Schema } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import * as fs from "node:fs/promises"
import { homedir } from "node:os"
import { FolderAccess, notOpened, opens } from "./FolderWatchAccess.ts"
import { CantWatch, FolderWatches } from "./FolderWatches.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { attempt, type Unreadable } from "./Unreadable.ts"
import { updatePaused, updatingMessage } from "./UpdatePause.ts"

// The folders inside the folder at `path`.
export const Browsed = Schema.Struct({
  // The folder's real path.
  path: Schema.String,
  // The folder that holds it; null for the root of the disk.
  parent: Schema.NullOr(Schema.String),
  folders: Schema.Array(Schema.Struct({ name: Schema.String, path: Schema.String }))
})

const byName = new Intl.Collator(undefined, { sensitivity: "base", numeric: true })

// The folders in `directory`, by name. Names that start with a dot are left out, as the folder
// watch leaves them out of a folder (FolderListing.ts), and so are links.
export const browse = Effect.fnUntraced(function*(
  directory: string | undefined
): Effect.fn.Return<typeof Browsed.Type, CantWatch, Path.Path> {
  const path = yield* Path.Path
  const asked = directory === undefined || directory === "" ? homedir() : directory
  if (!path.isAbsolute(asked)) {
    return yield* new CantWatch({ message: "Give the folder's whole path on the server's disk, from its root." })
  }
  if (!(yield* opens(asked, 1))) return yield* new CantWatch({ message: `The server can't open ${asked} yet. ${notOpened}` })
  const cant = (error: Unreadable) => new CantWatch({ message: `The server can't open ${asked}. ${error.reason}` })
  const real = yield* attempt(() => fs.realpath(asked)).pipe(Effect.mapError(cant))
  const entries = yield* attempt(() => fs.readdir(real, { withFileTypes: true })).pipe(Effect.mapError(cant))
  const parent = path.dirname(real)
  return {
    path: real,
    parent: parent === real ? null : parent,
    folders: entries
      .filter((entry) => entry.isDirectory() && !entry.name.startsWith("."))
      .map((entry) => ({ name: entry.name, path: path.join(real, entry.name) }))
      .sort((a, b) => byName.compare(a.name, b.name))
  }
})

const refused = (message: string, status = 400) => HttpServerResponse.jsonUnsafe({ message }, { status })

// What the server answers when it can't do what was asked: the reason, for the person. A list
// of watched folders that can't be read or written is the server's own trouble, not the asker's.
const orRefusal = <R>(effect: Effect.Effect<HttpServerResponse.HttpServerResponse, CantWatch | Unreadable, R>) =>
  effect.pipe(
    Effect.catchTags({
      CantWatch: (error) => Effect.succeed(error.body === undefined
        ? refused(error.message)
        : HttpServerResponse.jsonUnsafe({ message: error.message, ...error.body }, { status: 409 })),
      Unreadable: (error) => Effect.as(
        error.store === "list" ? Effect.logWarning(`Folder watch: ${error.logged ?? error.reason}`) : Effect.void, refused(error.reason, 500)
      )
    })
  )

// The body of a request, or undefined when it isn't JSON of this shape.
const body = <A>(schema: Schema.ConstraintDecoder<A, never>) =>
  HttpServerRequest.schemaBodyJson(schema).pipe(Effect.orElseSucceed(() => undefined))

const malformed = refused("The request isn't what the server takes here.")

// The routes without the watches, so tests and main.ts can provide them.
export const FolderRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const watches = yield* FolderWatches
  const path = yield* Path.Path
  const access = yield* FolderAccess
  // Each answer is plain JSON as it is: strings, whole numbers and null.
  const browsed = (found: typeof Browsed.Type) => HttpServerResponse.jsonUnsafe(found)

  yield* router.add(
    "POST",
    "/folders",
    Effect.gen(function*() {
      if (updatePaused()) return refused(updatingMessage, 503)
      const asked = yield* body(Schema.Struct({ path: Schema.String, sameAs: Schema.optionalKey(Schema.NullOr(Schema.String)) }))
      if (asked === undefined) return malformed
      const run = randomUUID()
      return yield* watches.add(asked.path, run, asked.sameAs).pipe(
        Effect.map((added) => HttpServerResponse.jsonUnsafe({ folderId: added.folderId })),
        orRefusal,
        Effect.map(HttpServerResponse.setHeader("x-operation-id", run))
      )
    })
  )
  yield* router.add(
    "GET",
    "/folders",
    Effect.map(watches.states, (folders) => HttpServerResponse.jsonUnsafe({ folders }))
  )
  yield* router.add(
    "GET",
    "/folders/browse",
    Effect.gen(function*() {
      const asked = (yield* HttpServerRequest.ParsedSearchParams)["path"]
      return yield* browse(Predicate.isString(asked) ? asked : undefined).pipe(
        Effect.provideService(Path.Path, path),
        Effect.provideService(FolderAccess, access),
        Effect.map(browsed),
        orRefusal
      )
    })
  )
})).pipe(Layer.provide(LocalOnly.layer))
