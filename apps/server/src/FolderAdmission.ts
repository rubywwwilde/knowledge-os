// An explicit request gets an immediate answer. A saved watch uses the
// same storage policy, with its own retry cycle and separate operation IDs.
import { Effect, Exit, Option, Path, Schema } from "effect"
import * as fs from "node:fs/promises"
import { CurrentWorkspace } from "./Workspace.ts"
import { storageConflict } from "./FolderWatchStorage.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { attempt, type Unreadable } from "./Unreadable.ts"

export class CantWatch extends Schema.TaggedError<CantWatch, { readonly brand: unique symbol }>()("CantWatch", {
  message: Schema.String,
  reason: Schema.optionalKey(Schema.String),
  step: Schema.optionalKey(Schema.String),
  errorClass: Schema.optionalKey(Schema.String),
  // What a person has to answer or do first, beside the message, for the window that adds a folder: nothing was changed.
  body: Schema.optionalKey(Schema.Record(Schema.String, Schema.Unknown))
}) {}

const conflictMessages = {
  profile_conflict: "This folder is outside the approved inventory.",
  profile_lookup_failed: "The server could not verify the inventory.",
  data_overlap: "This folder holds the server's data directory.",
  blob_overlap: "This folder overlaps the server's blob store.",
  graph_overlap: "This folder overlaps the server's graph store.",
  workspace_overlap: "This folder overlaps the data of another workspace.",
  backup_overlap: "This folder overlaps the copies of the store, the updater's state or a store kept apart."
}

const failed = (step: string, error: Unreadable | { readonly _tag: "ConfigError" }, message: string) => {
  const code = error._tag === "Unreadable" ? error.code : null
  const denied = code === "EACCES" || code === "EPERM"
  const missing = code === "ENOENT" && step !== "storage"
  return new CantWatch({
    step, message,
    reason: denied ? "access_denied" : missing ? "missing_root" : "check_failed",
    errorClass: denied || missing || code === "ENOTDIR" || code === "ELOOP" ? code : error._tag
  })
}

export const admitRoot = Effect.fnUntraced(function*(directory: string) {
  if (!(yield* Path.Path).isAbsolute(directory)) {
    return yield* new CantWatch({
      message: "Give the folder's whole path on the server's disk, from its root.",
      reason: "relative_path", step: "path"
    })
  }
  const blocked = (yield* CurrentWorkspace).checkInput?.(directory)
  if (blocked) {
    return yield* new CantWatch({ message: conflictMessages[blocked], reason: blocked, step: "inventory" })
  }
  const cant = (step: string) => (error: Unreadable) =>
    failed(step, error, `The server can't watch ${directory}. ${error.reason}`)
  const root = yield* attempt(() => fs.realpath(directory)).pipe(Effect.mapError(cant("resolve")))
  // A shallow listing checks that this is a readable folder.
  yield* attempt(() => fs.readdir(root)).pipe(Effect.mapError(cant("list")))
  const conflict = yield* storageConflict(root, "admission").pipe(
    Effect.mapError((error) => failed("storage", error,
      "The server couldn't check this folder against its storage. Restore access and try again."))
  )
  if (conflict) {
    return yield* new CantWatch({
      message: conflictMessages[conflict] + " Choose a separate folder.", reason: conflict, step: "storage"
    })
  }
  return root
})

export interface Admission {
  readonly state: { readonly folderId: string }
  readonly decision: "new" | "restarted" | "already_running"
}

// Log exactly one terminal event. In particular, never pass the error
// message (which may include a directory) or the request to the tracer.
export const recordAdmission = (run: string, exit: Exit.Exit<Admission, CantWatch | Unreadable>) => Effect.sync(() => {
  const trace = (fields: Record<string, string | undefined>) =>
    pipelineTrace("FolderWatches", "FOLDER_ADMISSION", { operation_id: run, ...fields })
  if (Exit.isSuccess(exit)) {
    trace({ outcome: "accepted", reason: exit.value.decision, folder_id: exit.value.state.folderId })
    return
  }
  const error = Option.getOrUndefined(Exit.findErrorOption(exit))
  if (error?._tag === "CantWatch") {
    trace({ outcome: "refused", reason: error.reason, step: error.step, error_class: error.errorClass })
  } else {
    trace({ outcome: "failed", reason: "registration_failed", step: "registration", error_class: error?._tag ?? "unknown" })
  }
})
