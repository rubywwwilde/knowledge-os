// The blob store: a directory of plain files, each holding the bytes of one content and named by
// the SHA-256 of those bytes in lowercase hex, so anyone can read them without Knowledge OS
// (docs/architecture.md, "Blob store"). Nothing is deleted from it: the bytes of every version
// of every file stay.
//
// A source, its staged copy and the final file are independently verified.
// A file is recorded only while the verified entry remains in the bound store.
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
import { randomUUID } from "node:crypto"
import { constants, type BigIntStats } from "node:fs"
import * as fs from "node:fs/promises"
import { constants as system } from "node:os"
import { bind, cleanup, failure, type Guard, hashFile, Intake, ofStorage, onDisk, room, unchanged } from "./Intake.ts"
import { CurrentWorkspace } from "./Workspace.ts"
import { makeReader } from "./BlobReader.ts"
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

// The file no longer looked as it did when it was listed, once its bytes were copied: a program
// wrote to it meanwhile, or put another file in its place. Nothing of it was stored. `now` is how
// it looks.
export class Changed extends Schema.TaggedError<Changed>()("Changed", {
  now: Look.Look
}) {}

export class BlobStore extends Context.Service<BlobStore, {
  readonly directory: string
  readonly open: Effect.Success<ReturnType<typeof makeReader>>
  // Stores the bytes of the file at `source`, which looked as `listed` says, and says which
  // content they are. Bytes the store already has are stored once.
  readonly put: (
    source: string,
    listed: Look.Look,
    op?: Intake
  ) => Effect.Effect<{ readonly contentId: string; readonly size: number }, Unreadable | Changed>
  readonly guard: Guard
  readonly confirm: (op: Intake, id: string) => Guard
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
    readDigest: (file: string, between?: () => Promise<void>) => Promise<string> =
      async (file, between) => (await hashFile(file, between)).hash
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
        }).pipe(Effect.tapError(() => Effect.logError("The blob store (BLOB_DIR) can't be opened.")))
        if (Result.isFailure(emptied)) {
          yield* Effect.logWarning(
            `Blob store: the copies left in its folder "incoming" can't be removed (${emptied.failure.code}). They stay there.`
          )
        }

        const workspace = yield* CurrentWorkspace
        const direct = !!workspace.checkInput
        const place = yield* bind([root, incoming], direct, true)
        const data = workspace.dataDir ? yield* bind([workspace.dataDir], direct) : Effect.void
        // When the store last changed, of the changes that are on the disk for certain (`put`). A store in this place that changed last
        // before that is an older copy of it, with the same folders: what the library has recorded since is not in it.
        let changed = 0n
        // The entry that change made. The folder's time alone proves nothing: a disk that is pulled out can lose it, and a copy put back sets it.
        let last: string | undefined
        const older = (now: bigint) => now >= changed || last === undefined ? Effect.succeed(false)
          : attempt(() => fs.lstat(last!)).pipe(Effect.as(false), Effect.catchIf((error) => error.code === "ENOENT", () => Effect.succeed(true)))
        const changedNow = attempt(async () => (await fs.stat(root, { bigint: true })).mtimeNs)
        const guard = place.pipe(
          Effect.andThen(changedNow),
          Effect.flatMap(older),
          Effect.flatMap((is) => is ? failure("STORAGE_MISMATCH") : Effect.void),
          Effect.andThen(data),
          Effect.mapError(ofStorage)
        )
        const check = (op: Intake) => Effect.andThen(guard, op.additional)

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
        const copyIn = Effect.fnUntraced(function*(source: string, copy: string, op: Intake) {
          const whyNot = yield* cloned(source, copy)
          if (whyNot === undefined) return
          yield* check(op)
          yield* room(incoming, (yield* attempt(() => fs.stat(source))).size)
          yield* attempt(() => fs.copyFile(source, copy, constants.COPYFILE_EXCL))
          if (said.has(whyNot) || workspace.checkInput) return
          said.add(whyNot)
          yield* Effect.logInfo(
            `Blob store: a file was copied in full, not cloned: ${whyNot}. A full copy takes the ` +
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

        const inspect = (file: string) => attempt(() => fs.lstat(file, { bigint: true }))
        const confirm = Effect.fnUntraced(function*(op: Intake, id: string) {
          op.stage = "commit"
          yield* check(op)
          const target = pathOf(id)
          if (!target) return yield* failure("FINAL_MISMATCH")
          // A wrapper may not have retained the entry. In that case only a
          // fresh verification can authorize this version.
          if (!op.proof) {
            const current = yield* attempt(() => hashFile(target))
            if (contentId(current.hash) !== id) return yield* failure("FINAL_MISMATCH")
            op.proof = current.before
            op.digest = current.hash
          }
          const entry = yield* inspect(target)
          if (op.digest !== contentHash(id) || !unchanged(op.proof, entry)) return yield* failure("FINAL_MISMATCH")
          yield* check(op)
        }, Effect.mapError(ofStorage))

        const put = Effect.fnUntraced(function*(source: string, listed: Look.Look, op = new Intake()) {
          const copy = path.join(incoming, randomUUID())
          let owned: BigIntStats | undefined
          op.stage = "before_copy"
          yield* check(op)
          op.stage = "source"
          const original = yield* attempt(() => hashFile(source, op.between)).pipe(
            // It was emptied or cut short while it was read.
            Effect.tapError((error) => error.code !== "COPY_MISMATCH" ? Effect.void : Effect.flatMap(inspect(source), (entry) => {
              const now = Look.of(entry)
              return Look.same(listed, now) ? Effect.void : new Changed({ now })
            }))
          )
          const currentSource = yield* inspect(source)
          const now = Look.of(currentSource)
          if (!Look.same(listed, now) || !unchanged(original.before, currentSource)) return yield* new Changed({ now })
          const { hash } = original
          if (op.digest !== undefined && hash !== op.digest) return yield* failure("STAGING_MISMATCH")
          op.digest = hash
          const size = Number(listed.size)
          const blob = path.join(root, hash)
          op.stage = "copy"
          yield* check(op)
          yield* Effect.addFinalizer(() => cleanup(guard, copy, () => owned))
          yield* copyIn(source, copy, op)
          yield* check(op)
          let staged = yield* inspect(copy)
          owned = staged
          // An access list can let the server read a file whose permission bits forbid it. The copy has the bits and not the list.
          if ((staged.mode & 0o400n) === 0n) {
            const mode = Number(staged.mode & 0o777n) | 0o600
            yield* attempt(() => fs.chmod(copy, mode))
            staged = yield* inspect(copy)
            owned = staged
          }
          const after = yield* inspect(source)
          if (!unchanged(original.before, after)) return yield* new Changed({ now: Look.of(after) })
          if (!staged.isFile() || staged.size !== listed.size) return yield* failure("COPY_MISMATCH")
          const copied = yield* attempt(() => readDigest(copy, op.between))
          if (copied !== hash || !unchanged(staged, yield* inspect(copy))) return yield* failure("COPY_MISMATCH")
          op.log()

          op.stage = "publication"
          let settled = false
          let moved = 0n
          while (!settled) {
            yield* check(op)
            const before = yield* lookAt(blob)
            let existingDigest: string | void
            if (before?.size === listed.size) {
              existingDigest = yield* attempt(() => readDigest(blob, op.between)).pipe(
                Effect.catchIf((error) => error.code === "ENOENT", () => Effect.void)
              )
              if (existingDigest === undefined) continue
            }
            // Keep the long reads outside the permit. If a concurrent
            // arrival won the race, verify its publication before reuse.
            settled = yield* publishing.withPermits(1)(Effect.uninterruptible(Effect.gen(function*() {
              yield* check(op)
              const current = yield* lookAt(blob)
              if (current !== undefined && (before === undefined || !Look.same(before, current))) return false
              if (!unchanged(staged, yield* inspect(copy))) return yield* failure("COPY_MISMATCH")
              if (current === undefined || existingDigest !== hash) {
                yield* attempt(() => publish(copy, blob))
                moved = yield* changedNow
                if (moved < changed) changed = moved, last = blob   // this Mac's clock was set back
              }
              return true
            })))
          }
          op.stage = "final"
          yield* check(op)
          const final = yield* attempt(() => hashFile(blob, op.between))
          if (final.hash !== hash || final.before.size !== listed.size || !unchanged(final.before, yield* inspect(blob))) {
            return yield* failure("FINAL_MISMATCH")
          }
          // On the disk before anything says so: a disk that is pulled out loses what it had not written yet.
          yield* attempt(() => onDisk(blob))
          if (moved > 0n && moved >= changed) {
            changed = moved
            last = blob
          }
          yield* check(op)
          op.proof = final.before
          op.log()
          return { contentId: contentId(hash), size }
        }, Effect.scoped)

        const has = (id: string) => {
          const blob = pathOf(id)
          return blob === undefined
            ? Effect.succeed(false)
            : attempt(() => fs.stat(blob)).pipe(Effect.as(true), Effect.orElseSucceed(() => false))
        }

        const open = yield* makeReader(root, pathOf)
        return BlobStore.of({ directory: root, guard, confirm, put, has, pathOf, open })
      })
    )

  // The store in BLOB_DIR, or in `blobs/` in the data directory.
  static readonly layerConfig = Layer.unwrap(Effect.gen(function*() {
    const path = yield* Path.Path
    const set = yield* blobDir
    return BlobStore.layer(Option.isSome(set) ? set.value : path.join(yield* DataDir.ensured, "blobs"))
  }))
}
