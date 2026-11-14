// The blob store: a directory of plain files, each holding the bytes of one content and named by
// the SHA-256 of those bytes in lowercase hex, so anyone can read them without Knowledge OS
// (docs/architecture.md, "Blob store"). Nothing is deleted from it: the bytes of every version
// of every file stay.
//
// A file's bytes are copied in first, and the copy is what is hashed, so a blob's name matches
// its bytes even when the file changes meanwhile. Where the file system can clone, as APFS can
// within one disk, the copy takes no time and no room.
//
// A copy made while a program was writing the file can hold bytes the file never had together.
// So the file is looked at again once it is copied (Look.ts), and the copy is kept only when the
// file still looks as it did when the folder watch listed it: nothing wrote to it in between.
//
// BLOB_DIR sets where it is; it defaults to `blobs/` in the data directory (DataDir.ts).
//
// It calls Node's file system itself: Effect's FileSystem has no cloning copy.
import { contentHash, contentId } from "@knowledge-os/lake/File"
import { Config, Context, Effect, Layer, Option, Path, Schema } from "effect"
import { createHash, randomUUID } from "node:crypto"
import { constants, createReadStream } from "node:fs"
import * as fs from "node:fs/promises"
import { pipeline } from "node:stream/promises"
import * as DataDir from "./DataDir.ts"
import * as Look from "./Look.ts"
import { attempt, type Unreadable } from "./Unreadable.ts"

export const blobDir = Config.option(Config.String("BLOB_DIR"))

const sha256 = async (path: string): Promise<string> => {
  const hash = createHash("sha256")
  await pipeline(createReadStream(path), hash)
  return hash.digest("hex")
}

// The file no longer looked as it did when it was listed, once its bytes were copied: a program
// wrote to it meanwhile, or put another file in its place. Nothing of it was stored. `now` is how
// it looks.
export class Changed extends Schema.TaggedError<Changed>()("Changed", {
  now: Look.Look
}) {}

export class BlobStore extends Context.Service<BlobStore, {
  readonly directory: string
  // Stores the bytes of the file at `source`, which looked as `listed` says, and says which
  // content they are. Bytes the store already has are stored once.
  readonly put: (
    source: string,
    listed: Look.Look
  ) => Effect.Effect<{ readonly contentId: string; readonly size: number }, Unreadable | Changed>
  // Whether the store has the bytes of this content.
  readonly has: (contentId: string) => Effect.Effect<boolean>
  // The plain file with the bytes of this content; undefined when the ID isn't a content ID.
  readonly pathOf: (contentId: string) => string | undefined
}>()("knowledge-os/server/BlobStore") {
  static readonly layer = (directory: string) =>
    Layer.effect(
      BlobStore,
      Effect.gen(function*() {
        const path = yield* Path.Path
        const root = path.resolve(directory)
        // Copies on their way in. One left by a server that stopped midway is of no use.
        const incoming = path.join(root, "incoming")
        yield* attempt(async () => {
          await fs.rm(incoming, { recursive: true, force: true })
          await fs.mkdir(incoming, { recursive: true })
        }).pipe(Effect.tapError(() => Effect.logError(`The blob store at ${root} can't be opened.`)))

        const pathOf = (id: string) => {
          const hash = contentHash(id)
          return hash === undefined ? undefined : path.join(root, hash)
        }

        const put = Effect.fnUntraced(function*(source: string, listed: Look.Look) {
          const copy = path.join(incoming, randomUUID())
          yield* Effect.addFinalizer(() => Effect.promise(() => fs.rm(copy, { force: true })))
          yield* attempt(() => fs.copyFile(source, copy, constants.COPYFILE_FICLONE))
          // After the copy and before the copy gets its name: a copy that is dropped here was
          // never a blob. `lstat`, as the listing asks, so a link put in the file's place isn't
          // taken for the file.
          const now = Look.of(yield* attempt(() => fs.lstat(source, { bigint: true })))
          if (!Look.same(listed, now)) return yield* new Changed({ now })
          return yield* attempt(async () => {
            const hash = await sha256(copy)
            const { size } = await fs.stat(copy)
            await fs.rename(copy, path.join(root, hash))
            return { contentId: contentId(hash), size }
          })
        }, Effect.scoped)

        const has = (id: string) => {
          const blob = pathOf(id)
          return blob === undefined
            ? Effect.succeed(false)
            : attempt(() => fs.stat(blob)).pipe(Effect.as(true), Effect.orElseSucceed(() => false))
        }

        return BlobStore.of({ directory: root, put, has, pathOf })
      })
    )

  // The store in BLOB_DIR, or in `blobs/` in the data directory.
  static readonly layerConfig = Layer.unwrap(Effect.gen(function*() {
    const path = yield* Path.Path
    const set = yield* blobDir
    return BlobStore.layer(Option.isSome(set) ? set.value : path.join(yield* DataDir.ensured, "blobs"))
  }))
}
