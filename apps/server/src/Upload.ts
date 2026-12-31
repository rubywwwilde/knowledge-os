// Raw upload to POST /files. An ordinary workspace compares the upload with its files before anything is
// recorded: the same bytes as a file's current or earlier version, or the name a file was first uploaded
// with, answer 409 `choice_required` and wait for a choice (keep, a new version, a separate copy). An
// upload that matches nothing is recorded as a new file. Look and record are one step per workspace.
// In a protected workspace, UploadHistory resolves retries and requires
// explicit confirmation of a same-name copy or a new version. The event
// sequence is returned only after the server copy and sync history agree.
//
// The bytes are written to a file of their own as they arrive (`Uploads`), so the server never
// holds a whole file in memory, and the blob store takes that file in as it takes one from a
// watched folder. The files on their way in are in `uploads/` in the data directory (DataDir.ts):
// on the server's own disk, not in the system's temporary directory, which on some systems is
// kept in memory. With the blob store on the same disk, taking a file in can be a clone. One left
// by a server that stopped midway is of no use, and is deleted at the next start.
//
// Only the owner's devices reach it, as with the pages, sync and MCP (LocalOnly.ts). Whoever
// reaches it can fill the server's disk: there is no limit on a file's size.
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { modifiedAt } from "@knowledge-os/lake/File"
import { LakeStore, localHead } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Files, type Lake } from "@knowledge-os/lake/operations"
import { Cause, Clock, Context, DateTime, Effect, Layer, Option, Path, Predicate, Schema, Semaphore, type Scope, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { createHash, randomUUID } from "node:crypto"
import type { BigIntStats } from "node:fs"
import { bind, cleanup, failure, hashFile, Intake, reason, retry, room, sameEntry } from "./Intake.ts"
import { fields as protectedFields, isSetup, reader, receiptTag } from "./UploadHistory.ts"
import { CurrentWorkspace } from "./Workspace.ts"
import * as fs from "node:fs/promises"
import { BlobStore } from "./BlobStore.ts"
import * as DataDir from "./DataDir.ts"
import { updatePaused, updatingMessage } from "./UpdatePause.ts"
import * as LocalOnly from "./LocalOnly.ts"
import * as Look from "./Look.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { attempt, type Unreadable } from "./Unreadable.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { UploadedAs, UploadHandoff } from "./UploadNames.ts"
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
    bytes: Stream.Stream<Uint8Array, E>, op: Intake
  ) => Effect.Effect<{ readonly file: string; readonly look: Look.Look; readonly received: number }, Unreadable | E, Scope.Scope>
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
        }).pipe(Effect.tapError(() => Effect.logError("The directory for uploads, in DATA_DIR, can't be used.")))

        const guard = yield* bind([path.dirname(root), root], !!(yield* CurrentWorkspace).checkInput)
        const write = Effect.fnUntraced(function*<E>(bytes: Stream.Stream<Uint8Array, E>, op: Intake) {
          op.additional = guard
          yield* guard
          const file = path.join(root, randomUUID())
          let owned: BigIntStats | undefined
          let received = 0
          const hash = createHash("sha256")
          yield* Effect.addFinalizer(() => cleanup(guard, file, () => owned))
          const start = yield* Effect.scoped(Effect.gen(function*() {
            const handle = yield* Effect.acquireRelease(
              attempt(() => fs.open(file, "wx")),
              (handle) => Effect.promise(() => handle.close())
            )
            const entry = yield* attempt(() => handle.stat({ bigint: true }))
            owned = entry
            let looked = 0
            yield* room(root, 0)
            yield* Stream.runForEach(bytes, (part) => {
              received += part.byteLength
              hash.update(part)
              const write = attempt(() => handle.writeFile(part))
              if (received - looked < 8 * 1024 * 1024) return write
              looked = received
              return Effect.andThen(room(root, 0), write)
            })
            return entry
          }))
          op.digest = hash.digest("hex")
          yield* guard
          const entry = yield* attempt(() => fs.lstat(file, { bigint: true }))
          if (!entry.isFile() || !sameEntry(start, entry) || entry.size !== BigInt(received)) {
            return yield* failure("STAGING_MISMATCH")
          }
          return { file, look: Look.of(entry), received }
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

// An ordinary workspace names the version a person was shown by its content (`baseContentId`); the protected profile
// does not take the field.
const fields = Schema.Struct({ ...protectedFields.fields, baseContentId: protectedFields.fields.expectedContentId })

// How many files a question names.
const named = 5

class Attempt extends Intake {
  code = "INVALID_REQUEST"
  version: number | undefined
  matches: number | undefined
  outcome = "saved"
  conflict(code: string, message: string, data: object = {}) {
    this.code = code
    return HttpServerResponse.jsonUnsafe({ code, message, ...data }, { status: 409 })
  }
  uncertain() {
    this.code = "HISTORY_UNCONFIRMED"
    return refused("The server could not confirm the upload. Retry the same request or check the file list.", 500)
  }
}

const retryHint = "If the file still shows that its original could not be found, or that it changed while it was read, press Retry now in Operations."

const restoredChoice = `Choose what to do with this upload. The stored original of these bytes was lost; this upload put it back.`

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
  const workspace = yield* CurrentWorkspace
  const setup = workspace.checkInput?.setupId
  const history = yield* reader(workspace.storeId, Context.get(lake, LakeStore))
  const serial = yield* Semaphore.make(1)
  const store = Context.get(lake, LakeStore)
  const sync = yield* Effect.serviceOption(SyncHistory)
  const lakeHead = yield* localHead
  const uploadedAs = yield* UploadedAs
  // The name a file was first uploaded with: the kept one, else the object's name.
  const keptName = (id: string) => uploadedAs(id) || store.run(Queries.object, id)?.name || ""

  // The files of this workspace that an upload may repeat, with the same bytes first: bytes held now or in an earlier
  // version, then uploads first named so. Files in the trash are named only for the same bytes, and only when no
  // file outside the trash matches. The bytes of an empty file count only together with the name.
  // `behind` says the history did not reach the Lake's position in time: nothing can be said of earlier versions.
  const repeats = Effect.fnUntraced(function*(incoming: string, name: string, size: number) {
    // One pass over the files, as the one query: no query stays subscribed after the upload.
    const all = store.run(Queries.allFiles)
    const sameName = name === "" ? [] : all
      .filter((f) => f.folderId === null && f.version !== null && keptName(f.id).trim() === name).map((f) => f.id)
    const now = all.filter((f) => f.version?.contentId === incoming).map((f) => f.id)
      .filter((id) => size > 0 || sameName.includes(id))
    let before: ReadonlyArray<string> = []
    if (size > 0 && Option.isSome(sync)) {
      // The history may be a moment behind the server's copy of the Lake. With no current holder found, it is given up
      // to a second to hold what the Lake held when the look began; if it does not, nothing is said and nothing recorded.
      if (!now.length) {
        const target = yield* lakeHead
        const give = (yield* Clock.currentTimeMillis) + 1000
        while (target !== undefined && (yield* sync.value.head(workspace.storeId)) < target) {
          if ((yield* Clock.currentTimeMillis) >= give) return "behind" as const
          yield* Effect.sleep("25 millis")
        }
      }
      before = yield* sync.value.holding(workspace.storeId, incoming)
    }
    const found = [...new Set([...now, ...before, ...sameName])].flatMap((id) => {
      const object = store.run(Queries.object, id)
      const file = store.run(Queries.file, id)
      if (!object || !file?.version) return []
      const { contentId, modifiedAt, size } = file.version
      return [{
        id, name: object.name, path: file.path, gone: file.gone, trashed: object.trashed, contentId, size, modifiedAt,
        sameContent: contentId === incoming, earlierMatch: contentId !== incoming && before.includes(id)
      }]
    })
    const rank = (f: { sameContent: boolean; earlierMatch: boolean }) => f.sameContent ? 0 : f.earlierMatch ? 1 : 2
    const open = found.filter((f) => !f.trashed).sort((a, b) => rank(a) - rank(b))
    // `holds`: some file, the trash included, holds or held these bytes, whatever the list names.
    return {
      holds: found.some((f) => f.sameContent || f.earlierMatch),
      list: open.length ? open : found.filter((f) => f.sameContent || f.earlierMatch).sort((a, b) => rank(a) - rank(b))
    }
  })

  // Tells the pipeline layer of the recorded version. Nothing here fails the upload.
  const handOver = (operationId: string, fileId: string, contentId: string, name: string | undefined, revision = false) => {
    const digest = contentId.slice("sha256:".length)
    return Effect.suspend(() => handoff({ fileId, contentId, name, ...(setup ? { revision, operationId } : revision ? { revision } : {}) })).pipe(
      Effect.tap((result) => result === false ? Effect.void :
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

  const save = (op: Attempt) => Effect.gen(function*() {
    const request = yield* HttpServerRequest.HttpServerRequest
    const key = request.headers["idempotency-key"]
    const binding = request.headers["x-kwiz-setup"]
    if (binding !== undefined) {
      if (!setup || !isSetup(binding)) return malformed
      if (binding !== setup) return op.conflict("setup_mismatch", "Reopen the intended workspace before uploading.")
    }
    if (workspace.checkInput && !setup) return op.uncertain()
    if (key !== undefined && (!binding || !/^[^,\s]+$/.test(key))) return malformed
    const asked = yield* HttpServerRequest.schemaSearchParams(fields).pipe(Effect.option)
    if (Option.isNone(asked)) return malformed
    const { modified, name, action, fileId, baseVersion, baseContentId, expectedContentId } = asked.value
    if (setup) {
      const params = new URLSearchParams(request.url.split("?").slice(1).join("?"))
      for (const field of params.keys()) {
        if (!Object.hasOwn(protectedFields.fields, field) || params.getAll(field).length !== 1) return malformed
      }
      if (modified !== undefined && (!Number.isSafeInteger(modified) || !/^-?\d+$/.test(params.get("modified")!))) return malformed
    }
    if (action && ((setup && !key) || !expectedContentId)) return malformed
    if (!action && expectedContentId !== undefined) return malformed
    if (action === "version") {
      if (!fileId) return malformed
      if (setup ? !baseVersion || !Number.isSafeInteger(Number(baseVersion)) : !baseContentId || baseVersion !== undefined) return malformed
    } else if (fileId !== undefined || baseVersion !== undefined || baseContentId !== undefined) return malformed
    const time = modified === undefined ? Option.some(yield* DateTime.now) : DateTime.make(modified)
    if (Option.isNone(time)) return malformed
    op.stage = "staging"
    yield* blobs.guard
    const { file, look, received } = yield* uploads.write(request.stream, op)
    const said = request.headers["content-length"]
    if (said !== undefined && Number(said) !== received) return cutOff

    const publish = Effect.gen(function*() {
      const content = yield* blobs.put(file, look, op)
      yield* blobs.confirm(op, content.contentId)
      op.log()
      return content
    })
    const incoming = "sha256:" + op.digest
    // Whether the store lacks these bytes, or holds other bytes under their name, as the check of the originals counts a lost
    // and a damaged original. Asked just before the bytes are put in again, inside the workspace's serial step, so two uploads
    // of one file cannot both find it lost. An original that can't be read for another reason is not called lost.
    const lost = Effect.promise(async () => {
      const blob = blobs.pathOf(incoming)
      if (blob === undefined) return false
      try {
        return (await hashFile(blob)).hash !== op.digest
      } catch (error) {
        return Predicate.hasProperty(error, "code") && error.code === "ENOENT"
      }
    })
    // The same bytes put in the store again, so an original lost from it comes back; says whether it was lost.
    const restore = Effect.gen(function*() {
      const was = yield* lost
      yield* publish
      return was ? { originalRestored: true } : {}
    })
    const run = setup && key ? receiptTag(setup, workspace.id, key, asked.value, received, incoming) : undefined
    const decide = Effect.gen(function*() {
      op.stage = "history"
      const prior = setup ? yield* history() : undefined
      if (setup && !prior) return op.uncertain()
      if (prior) {
        const saved = run && prior.keys.get(run.split(":")[2]!)
        if (saved) {
          if (saved.run !== run) return op.conflict("key_conflict", "This key was used for another upload. Select the file again.")
          if (prior.current.get(saved.id)?.trashed) return op.conflict("trashed", "Check Trash before uploading again.")
          if (incoming !== saved.contentId || received !== saved.size) return op.uncertain()
          yield* publish
          op.stage = "replay"
          op.outcome = "replayed"
          op.fileId = saved.id
          op.version = saved.version
          return HttpServerResponse.jsonUnsafe({ id: saved.id, version: saved.version, contentId: incoming, replayed: true })
        }

        const matches = [...prior.files].filter(([, f]) => f.original === (name ?? "").trim())
        if (!action && matches.length) {
          const candidates = matches.flatMap(([id, file]) => {
            const current = prior.current.get(id)!
            if (current.trashed) return []
            const { name, contentId, size, modifiedAt, version } = current
            return [{ id, name, contentId, size, modifiedAt, version, sameContent: contentId === incoming,
              earlierMatch: file.versions.slice(0, -1).some((v) => v.contentId === incoming) }]
          })
          // Verify the entire saved entry before describing bytes as equal.
          // Only a confirmed write or replay may publish a staged blob.
          if (candidates.some((item) => item.sameContent)) {
            yield* blobs.confirm(op, incoming)
            op.log()
          }
          op.stage = "choice"
          return op.conflict("choice_required", candidates.length
            ? "Choose what to do with this upload." : "Check Trash, or create a separate copy.",
            { expectedContentId: incoming, candidates })
        }
        if (action && incoming !== expectedContentId) return op.conflict("changed_content", "The bytes changed. Select the file again.")
        if (action && !matches.length) return op.conflict("no_match", "There is no matching upload. Select the file again.")
        if (fileId) {
          const target = prior.current.get(fileId)
          if (!target || !matches.some(([id]) => id === fileId)) return op.conflict("invalid_target", "Choose a matching upload. Select the file again.")
          if (target.trashed) return op.conflict("trashed", "Check Trash and select the file again.")
          if (target.version !== Number(baseVersion)) return op.conflict("stale_base", "This file changed. Select the file again.")
          if (target.contentId === incoming) {
            yield* blobs.confirm(op, incoming)
            op.log()
            return op.conflict("unchanged", "The version has identical content. Select the file again.")
          }
        }
      }

      if (!setup) {
        if (action && incoming !== expectedContentId) return op.conflict("changed_content", "The bytes changed. Select the file again.")
        const looked = action ? { holds: false, list: [] } : yield* repeats(incoming, (name ?? "").trim(), received)
        if (looked === "behind") {
          op.stage = "history"
          op.code = "history_behind"
          return refused("The server is still catching up with its history. Try again in a moment.", 503)
        }
        const found = looked.list
        if (!action && found.length) {
          // The same bytes are put in the blob store again, so an original lost from it comes back.
          const back = looked.holds ? yield* restore : {}
          op.stage = "choice"
          op.matches = found.length
          return op.conflict("choice_required", !("originalRestored" in back) ? "Choose what to do with this upload."
              // A retry reads the current original again, so it helps only when that one came back.
              : found[0]?.sameContent ? `${restoredChoice} ${retryHint}` : restoredChoice,
            { expectedContentId: incoming, candidates: found.slice(0, named), more: Math.max(0, found.length - named), ...back })
        }
        if (fileId) {
          // Only an uploaded file outside the trash takes a version; a file in a watched folder gets them from its folder.
          const object = store.run(Queries.object, fileId)
          const target = store.run(Queries.file, fileId)
          if (!object || !target?.version || object.trashed || target.folderId !== null) {
            return op.conflict("invalid_target", "Choose a matching upload. Select the file again.")
          }
          if (target.version.contentId !== baseContentId) return op.conflict("stale_base", "This file changed. Select the file again.")
          if (target.version.contentId === incoming) {
            const back = yield* restore
            return op.conflict("unchanged", "originalRestored" in back
              ? `The version has identical content, and the lost original of the file is back. Select the file again. ${retryHint}`
              : "The version has identical content. Select the file again.", back)
          }
        }
      }

      const content = yield* publish
      op.stage = "record"
      return yield* Effect.uninterruptible(Effect.gen(function*() {
        const version = { ...content, modifiedAt: modifiedAt(time.value) }
        const write = fileId ? Files.newVersionWithOutcome({ id: fileId, version, manualUpload: true }) :
          Files.recordWithOutcome({ name, version })
        const { object, versionStarted } = yield* write.pipe(
          reporting,
          Effect.provideService(Caller, { channel: "ui", client: null, person: owner, run: run ?? null }),
          Effect.provideContext(lake)
        )
        if (!versionStarted) return op.uncertain()
        op.fileId = object.id
        // A new version keeps the name the file was first uploaded with, so its kind does not change.
        let origin = fileId && !setup ? keptName(fileId) : name
        if (prior) {
          op.stage = "confirmation"
          const confirmed = yield* history(prior.head)
          const saved = confirmed?.current.get(object.id)
          if (!saved || saved.version <= prior.head || saved.run !== run || saved.contentId !== incoming ||
              saved.size !== received || saved.modifiedAt !== version.modifiedAt) return op.uncertain()
          origin = confirmed?.files.get(object.id)?.original
          if (origin === undefined) return op.uncertain()
          op.version = saved.version
        }
        yield* handOver(op.id, object.id, content.contentId, origin, !!fileId)
        if (action) op.outcome = action
        return HttpServerResponse.jsonUnsafe(key
          ? { id: object.id, version: op.version, contentId: content.contentId, replayed: false }
          : { id: object.id })
      }))
    })
    return yield* serial.withPermit(decide)
  })
  yield* router.add("POST", "/files", Effect.suspend(() => {
    if (updatePaused()) return Effect.succeed(refused(updatingMessage, 503))
    const op = new Attempt()
    const storageFailure = (why: string) => {
      op.code = why
      op.log(why)
      return Effect.succeed(refused(setup ? "Storage verification failed. Restore the original storage and retry the same request." : retry, 500))
    }
    return save(op).pipe(
      Effect.scoped,
      Effect.catchTags({
        HttpServerError: () => Effect.succeed(cutOff),
        Unreadable: (error) => storageFailure(reason(error.code)),
        Changed: () => storageFailure("STAGING_MISMATCH"),
        ObjectNotFound: (error) => Effect.succeed(refused(error.message)),
        ChangeRefused: (error) => Effect.succeed(setup
          ? op.conflict("invalid_target", "Check Trash and select a live upload again.") : refused(error.message)),
        InvalidName: (error) => Effect.succeed(refused(error.message)),
        InvalidValue: (error) => Effect.succeed(refused(error.message))
      }),
      Effect.catchDefect(() => {
        if (setup) return Effect.succeed(op.uncertain())
        op.code = "INTERNAL_ERROR"
        return Effect.succeed(refused("The server could not confirm the upload. Check the file list.", 500))
      }),
      Effect.map((response) => {
        const { status } = response
        pipelineTrace("Upload", "UPLOAD_RESULT", {
          operation_id: op.id, status, stage: op.stage, digest: op.digest, file_id: op.fileId,
          setup_id: setup, version: op.version, matches: op.matches, outcome: status === 200 ? op.outcome : "refused", reason: status === 200 ? "ok" : op.code
        }, status === 200 ? 8 : 9)
        return HttpServerResponse.setHeader(response, "x-operation-id", op.id)
      })
    )
  }))
})).pipe(Layer.provide(LocalOnly.layer))
