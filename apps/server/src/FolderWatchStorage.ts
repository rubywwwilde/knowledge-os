// A saved folder can point somewhere else after a restart, or between two passes.
// Check the whole root before opening a watch and again before listing. Only a
// confirmed conflict at startup skips a watch until the next restart.
import { Config, Crypto, Effect, Path } from "effect"
import { readFileSync } from "node:fs"
import * as fs from "node:fs/promises"
import { BlobStore } from "./BlobStore.ts"
import * as DataDir from "./DataDir.ts"
import { isInside, overlaps } from "./Inside.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { type Fault, fault, faultOf, folderFault } from "./FolderFaults.ts"
import { ofStorage } from "./Intake.ts"
import { attempt, Unreadable } from "./Unreadable.ts"
import { CurrentWorkspace } from "./Workspace.ts"

// SPEC-329: the folders of the updater's own store handling are never watched: the folder of the copies, its state folder and the
// stores it keeps: every one that `stores.json` names, not only the one before, except the one in use. Read by name, never created.
const updaterFolders = (state: string): ReadonlyArray<string> => {
  if (!state) return []
  const read = (name: string): Record<string, unknown> | undefined => {
    try { return JSON.parse(readFileSync(state + "/" + name, "utf8")) as Record<string, unknown> } catch { return undefined }
  }
  const setup = read("setup.json")
  const pointer = read("generation.json") as { roots?: Record<string, unknown>; previous?: { roots?: Record<string, unknown> } | null } | undefined
  const strings = (value: Record<string, unknown> | undefined) => Object.values(value ?? {}).filter((item): item is string => typeof item === "string")
  const known = (read("stores.json") as { stores?: ReadonlyArray<{ roots?: Record<string, unknown> }> } | undefined)?.stores
  const inUse = new Set(strings(pointer?.roots))
  const kept = (Array.isArray(known) ? known : []).flatMap((store) => strings(store?.roots)).filter((root) => !inUse.has(root))
  return [state, ...(typeof setup?.backups === "string" ? [setup.backups] : []), ...strings(pointer?.previous?.roots ?? undefined), ...new Set(kept)]
}

// Fails when the folder itself isn't there, isn't a folder or may not be read.
const readable = Effect.fnUntraced(function*(root: string) {
  const directory = yield* attempt(() => fs.stat(root))
  if (!directory.isDirectory()) return yield* new Unreadable({ code: "ENOTDIR", reason: "It isn't a folder." })
  yield* attempt(() => fs.access(root, fs.constants.R_OK | fs.constants.X_OK))
})

// One policy for admission, resumption, native watch setup and each scan.
export const storageConflict = Effect.fnUntraced(function*(root: string, mode: "admission" | "automatic") {
  const blocked = (yield* CurrentWorkspace).checkInput?.(root)
  if (blocked) return blocked
  yield* readable(root)
  const path = yield* Path.Path
  const data = yield* DataDir.dataDir
  // Explain a whole data directory first to a person. Keep the established
  // order of checks on saved watches, including in case of lookup failure.
  const holdsData = isInside(data, root)
  if (mode === "admission" && (yield* holdsData)) return "data_overlap" as const
  const graph = yield* Config.String("GRAPH_DATA_DIR").pipe(Config.withDefault(""))
  const graphStore = graph === "" ? data + path.sep + "graph" : graph
  if (yield* overlaps(root, (yield* BlobStore).directory)) return "blob_overlap" as const
  // As in GraphRun, a relative setting cannot designate a graph store.
  if ((graph === "" || path.isAbsolute(graph)) && (yield* overlaps(root, graphStore))) return "graph_overlap" as const
  if (mode === "automatic" && (yield* holdsData)) return "data_overlap" as const
  for (const other of updaterFolders(yield* Config.String("KWIZ_UPDATER_STATE").pipe(Config.withDefault("")))) {
    if (yield* overlaps(root, other)) return "backup_overlap" as const
  }
  for (const other of (yield* CurrentWorkspace).apart) {
    if (yield* overlaps(root, other)) return "workspace_overlap" as const
  }
  return undefined
})

// What a check came to, as its line in the log says it.
export interface Said {
  readonly outcome: string
  readonly reason: string
}

// `said` is what the log said of the check before this one: when this one comes to the same, it writes no line. `problem` is
// what is wrong, in words for the log, and `fault` the same for the web app and MCP; both null when nothing is.
export const checkStorage = Effect.fnUntraced(function*(
  root: string, folderId: string, step: "resume" | "watch" | "scan", said?: Said
) {
  const run = yield* (yield* Crypto.Crypto).randomUUIDv7().pipe(Effect.orDie)
  const phase = step === "resume" ? "resume" : "pass"
  const decision = yield* storageConflict(root, "automatic").pipe(Effect.matchEffect({
    onSuccess: (overlap) => Effect.succeed({
      outcome: overlap ? "blocked" : "clear",
      reason: overlap ?? "clear",
      state: overlap ? (phase === "resume" ? "skipped" : "pending") : "resumed",
      problem: overlap === "profile_lookup_failed" ? "The server could not verify the inventory." : overlap ? "The folder overlaps protected storage." : null,
      fault: overlap === undefined ? null : fault(overlap === "profile_conflict" || overlap === "profile_lookup_failed" ? "not_approved" : "overlaps"),
      error_class: undefined
    }),
    onFailure: Effect.fnUntraced(function*(error) {
      const code = error._tag === "Unreadable" ? error.code : null
      const missing = code === "ENOENT"
      const denied = code === "EACCES" || code === "EPERM"
      // What is wrong with the folder itself, or, when nothing is, that its storage couldn't be looked at.
      const wrong = yield* readable(root).pipe(Effect.match({
        onFailure: (failed): { problem: string; fault: Fault } => ({ problem: failed.reason, fault: folderFault(failed.code) }),
        onSuccess: () => ({
          problem: "The server can't check this folder against its storage.",
          fault: error._tag === "Unreadable" ? faultOf(ofStorage(error)) : fault("app_error")
        })
      }))
      return {
        outcome: "failed", state: "pending",
        reason: missing ? "missing_root" : denied ? "access_denied" : "check_failed",
        ...wrong,
        error_class: missing || denied ? code : error._tag
      }
    })
  }))
  const { outcome, reason } = decision
  if (said?.outcome !== outcome || said.reason !== reason) {
    pipelineTrace("FolderWatch", "WATCH_STORAGE_CHECK", {
      operation_id: run, folder_id: folderId, phase, step,
      outcome, reason, state: decision.state, error_class: decision.error_class
    })
  }
  return { run, state: decision.state, problem: decision.problem, fault: decision.fault, said: { outcome, reason } }
})
