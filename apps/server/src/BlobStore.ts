// The blob store: a directory of plain files, each holding the bytes of one content and named by
// the SHA-256 of those bytes in lowercase hex, so anyone can read them without Knowledge OS
// (docs/architecture.md, "Blob store"). Nothing is deleted from it: the bytes of every version
// of every file stay.
//
// A file's bytes are copied in first, and the copy is what is hashed, so a blob's name matches
// its bytes even when the file changes meanwhile.
//
// The copy is a clone where the file system can make one, as APFS can within one volume: the
// clone shares the file's blocks, so it takes no time and no room, and when the file is written
// to later the blob keeps the bytes it had. Everywhere else the copy is a full one, which takes
// the file's size in room and the time to write it: on another volume than the file, and on a
// file system that can't clone, such as ext4, HFS+ and exFAT. The log says so at the first such
// file, once for each reason. Either way the copy is read through once, to hash it.
//
// @reflink/reflink makes the clone, because it fails where it can't make one. Node's own
// `copyFile` with `COPYFILE_FICLONE` clones only on Linux, and elsewhere makes a full copy without
// saying so, which no test can tell from a clone. Where the library can't be loaded, every copy
// is a full one.
//
// A clone on a Mac brings more than the bytes: the file's permission bits, as a full copy does,
// and also its extended attributes, such as Finder tags, and its flags. They stay on the blob.
// None of them is part of the bytes or of the blob's name. A locked file is the exception: its
// clone would be locked too, and a locked copy can be neither renamed nor removed, so it is
// copied in full.
//
// Known gap (MAR-202): one of those attributes is the mark that keeps a file out of Time Machine
// (`com.apple.metadata:com_apple_backup_excludeItem`). The blob of a file that has it is left out
// of a Time Machine backup of the blob store, and nothing says so. A full copy doesn't carry the
// mark. The blob store is to take it off its own copy; until it does, `xattr -d` on a blob does.
//
// A copy made while a program was writing the file can hold bytes the file never had together.
// So the file is looked at again once it is copied (Look.ts), and the copy is kept only when the
// file still looks as it did when the folder watch listed it: nothing wrote to it in between.
// That holds for a clone as for a full copy: a clone is made in a moment, but that moment can be
// in the middle of a write.
//
// BLOB_DIR sets where it is; it defaults to `blobs/` in the data directory (DataDir.ts).
//
// It calls Node's file system itself: Effect's FileSystem has no cloning copy.
import { contentHash, contentId } from "@knowledge-os/lake/File"
import { Config, Context, Effect, Layer, Option, Path, Predicate, Result, Schema, Semaphore } from "effect"
import { createHash, randomUUID } from "node:crypto"
import { constants, createReadStream } from "node:fs"
import * as fs from "node:fs/promises"
import { constants as system } from "node:os"
import { pipeline } from "node:stream/promises"
import * as DataDir from "./DataDir.ts"
import * as Look from "./Look.ts"
import { attempt, Unreadable } from "./Unreadable.ts"

export const blobDir = Config.option(Config.String("BLOB_DIR"))

// As much of @reflink/reflink as the blob store uses. `reflinkFile` makes `copy` a clone of the
// file at `source`, another file that shares its blocks, and rejects where it can't.
export interface CloneLibrary {
  readonly reflinkFile: (source: string, copy: string) => Promise<unknown>
}

// Why the library made no clone, as the system says it: "Operation not supported (os error 45)"
// on a file system that can't clone, "Cross-device link (os error 18)" for a file on another
// volume. The library's message is those words and then the two paths, and its `code` is empty
// for both. Undefined when the message isn't of that form. The first such words are the system's:
// a path can hold the same ones.
const refusal = (cause: unknown): { readonly words: string; readonly number: number } | undefined => {
  const said = Predicate.hasProperty(cause, "message") && Predicate.isString(cause.message)
    ? /^(.*?\(os error (\d+)\))/.exec(cause.message)
    : null
  return said === null || said[1] === undefined ? undefined : { words: said[1], number: Number(said[2]) }
}

// Why the library couldn't be loaded: the first line of what Node says, such as "Cannot find
// module '@reflink/reflink-linux-arm-gnueabihf'".
const notLoaded = (cause: unknown): string =>
  (Predicate.hasProperty(cause, "message") && Predicate.isString(cause.message) ? cause.message : String(cause))
    .split("\n")[0] ?? ""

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
  // `library` loads the library that clones. The tests give another, to see what the store does
  // where a clone fails and where the library can't be loaded. `publish` puts a ready copy under its
  // digest. The tests hold `publish` and observe `readDigest` to control concurrent arrivals.
  static readonly layer = (
    directory: string,
    library: () => Promise<CloneLibrary> = () => import("@reflink/reflink"),
    publish: (copy: string, blob: string) => Promise<void> = fs.rename,
    readDigest: (file: string) => Promise<string> = sha256
  ) =>
    Layer.effect(
      BlobStore,
      Effect.gen(function*() {
        const path = yield* Path.Path
        const root = path.resolve(directory)
        // The library comes with a build for each platform, and has none for some. Where it can't
        // be loaded the server still starts, and the blob store makes full copies.
        const loaded = yield* Effect.result(Effect.tryPromise({ try: library, catch: notLoaded }))
        // Copies on their way in. One left by a server that stopped midway is of no use. One that
        // can't be removed, as a locked one can't, is left there: it is in nobody's way. A store
        // that can't be written to is another matter: no file could be taken in. A copy is made
        // in `incoming` and renamed into the store's directory, so both are asked.
        const incoming = path.join(root, "incoming")
        const emptied = yield* Effect.result(attempt(() => fs.rm(incoming, { recursive: true, force: true })))
        yield* attempt(async () => {
          await fs.mkdir(incoming, { recursive: true })
          await fs.access(incoming, constants.W_OK)
          await fs.access(root, constants.W_OK)
        }).pipe(Effect.tapError(() => Effect.logError(`The blob store at ${root} can't be opened.`)))
        if (Result.isFailure(emptied)) {
          yield* Effect.logWarning(
            `Blob store: the copies left in ${incoming} can't be removed (${emptied.failure.code}). They stay there.`
          )
        }

        // Makes `copy` a clone of the file at `source`, or says why it didn't, in words for the
        // log that are the same for every such file.
        const cloned = Effect.fnUntraced(function*(source: string, copy: string) {
          if (Result.isFailure(loaded)) return `the library that clones files couldn't be loaded (${loaded.failure})`
          // A locked file, in Finder's word: one with the flag `uchg` or `uappnd`. The file system
          // refuses to open it for writing with EPERM, whatever its permission bits. Its clone
          // would have the flag too.
          const locked = yield* attempt(() => fs.access(source, constants.W_OK)).pipe(
            Effect.as(false),
            Effect.catch((error) => Effect.succeed(error.code === "EPERM"))
          )
          if (locked) return "the file is locked, and its clone would be locked too"
          return yield* Effect.tryPromise({ try: () => loaded.success.reflinkFile(source, copy), catch: refusal }).pipe(
            Effect.as(undefined),
            Effect.catch((refused) =>
              Effect.succeed(
                refused === undefined
                  ? "the file system didn't clone it"
                  : refused.number === system.errno.EXDEV
                  ? "the file is on another volume than the blob store"
                  : `the file system didn't clone it: ${refused.words}`
              )
            )
          )
        })

        // The reasons for a full copy that the log has given.
        const said = new Set<string>()
        // Copies the file's bytes to `copy`: a clone, or a full copy where there is no clone. When
        // the full copy fails too, as for a file that is gone or can't be read, that failure is
        // the answer.
        const copyIn = Effect.fnUntraced(function*(source: string, copy: string) {
          const whyNot = yield* cloned(source, copy)
          if (whyNot === undefined) return
          yield* attempt(() => fs.copyFile(source, copy))
          if (said.has(whyNot)) return
          said.add(whyNot)
          yield* Effect.logInfo(
            `Blob store: ${JSON.stringify(source)} was copied in full, not cloned: ${whyNot}. A full copy takes the ` +
              `file's size in room and the time to write it. The log gives this reason once, not for every file.`
          )
        })

        const pathOf = (id: string) => {
          const hash = contentHash(id)
          return hash === undefined ? undefined : path.join(root, hash)
        }

        // One publication at a time: the check and the rename must not interleave, or two arrivals of one
        // digest would each publish, and the second would take the file a reader has open.
        const publishing = yield* Semaphore.make(1)
        // An unreadable blob path is an error. Only ENOENT means the file is absent.
        const lookAt = (blob: string) => attempt(() => fs.lstat(blob, { bigint: true })).pipe(
          Effect.flatMap((entry) => entry.isFile()
            ? Effect.succeed(Look.of(entry))
            : new Unreadable({
              code: entry.isDirectory() ? "EISDIR" : "EINVAL",
              reason: "The blob path must hold a regular file."
            })),
          Effect.catchIf((error) => error.code === "ENOENT", () => Effect.void)
        )

        const put = Effect.fnUntraced(function*(source: string, listed: Look.Look) {
          const copy = path.join(incoming, randomUUID())
          // `recursive`, because a clone of a directory is a directory: one can be put in the
          // file's place after the file was listed.
          yield* Effect.addFinalizer(() =>
            attempt(() => fs.rm(copy, { recursive: true, force: true })).pipe(
              Effect.catch((error) =>
                Effect.logWarning(`Blob store: ${copy}, a copy that wasn't kept, can't be removed (${error.code}). It stays there.`)
              )
            )
          )
          yield* copyIn(source, copy)
          // After the copy and before the copy gets its name: a copy that is dropped here was
          // never a blob. `lstat`, as the listing asks, so a link put in the file's place isn't
          // taken for the file.
          const now = Look.of(yield* attempt(() => fs.lstat(source, { bigint: true })))
          if (!Look.same(listed, now)) return yield* new Changed({ now })
          const { blob, hash, size } = yield* attempt(async () => {
            const hash = await readDigest(copy)
            const { size } = await fs.stat(copy)
            return { blob: path.join(root, hash), hash, size }
          })
          let settled = false
          while (!settled) {
            const before = yield* lookAt(blob)
            let existingDigest: string | void
            if (before?.size === BigInt(size)) {
              existingDigest = yield* attempt(() => readDigest(blob)).pipe(
                Effect.catchIf((error) => error.code === "ENOENT", () => Effect.void)
              )
              if (existingDigest === undefined) continue
            }
            // Hashing a blob can take time, so only the identity check and publication hold the permit.
            // If another arrival repaired it in the meantime, check its new bytes outside the permit.
            // Reusing an intact blob keeps the file a running conversion may still be reading (SPEC-021).
            settled = yield* publishing.withPermits(1)(Effect.uninterruptible(Effect.gen(function*() {
              const current = yield* lookAt(blob)
              if (current !== undefined && (before === undefined || !Look.same(before, current))) return false
              if (current === undefined || existingDigest !== hash) yield* attempt(() => publish(copy, blob))
              return true
            })))
          }
          return { contentId: contentId(hash), size }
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
