// One explicit, private inventory for startup and every intake decision.
// The operator owns the roots exclusively. A path cannot move mid-operation.
import type { Conversion } from "./KwizConversion.ts"
import { Schema } from "effect"
import { createHash, randomUUID } from "node:crypto"
import * as fs from "node:fs"
import { dirname, isAbsolute, join, resolve, sep } from "node:path"

const stores = { data: Schema.String, graph: Schema.String, blob: Schema.String }
export const Profile = Schema.Struct({
  version: Schema.Literal(1), ...stores,
  owner: Schema.Struct({ name: Schema.String, aliases: Schema.Array(Schema.String) }),
  pilot: Schema.Struct(stores),
  backups: Schema.NonEmptyArray(Schema.String),
  outputs: Schema.NonEmptyArray(Schema.String),
  inputs: Schema.NonEmptyArray(Schema.String)
})
export type Profile = typeof Profile.Type
export type BackupRoot = { readonly path: string; readonly identity: string; readonly profileHash: string }
export type WatchPolicy = ((path: string) => "profile_conflict" | "profile_lookup_failed" | undefined) & { readonly setupId?: string; readonly backupRoots?: ReadonlyArray<BackupRoot>; readonly worker?: Conversion | undefined }
export const recovering = ".kwiz-restoring"
export const stampName = ".kwiz-stamp"
export const recordName = ".kwiz-setup.json"

export function requireMatch(ok: unknown): asserts ok {
  if (!ok) throw new Error("setup check failed")
}

export const digest = (value: string | Buffer) => createHash("sha256").update(value).digest("hex")
export const identity = (path: string) => {
  const info = fs.lstatSync(path, { bigint: true })
  return `${info.dev}:${info.ino}:${info.birthtimeNs}`
}
export const present = (path: string) => fs.lstatSync(path, { throwIfNoEntry: false }) !== undefined
export const publish = (path: string, value: unknown) => {
  const tmp = path + "." + randomUUID() + ".tmp"
  fs.writeFileSync(tmp, JSON.stringify(value) + "\n", { flag: "wx", mode: 0o600, flush: true })
  fs.renameSync(tmp, path)
}

export function assertKwizOffline(env: NodeJS.ProcessEnv) {
  const convert = env.KWIZ_CONVERSION !== undefined
  if (convert) {
    requireMatch(env.KWIZ_CONVERSION === "text" && env.KWIZ_PROFILE)
    for (const key of Object.keys(env)) {
      if (key === "MEMORY_OS_MENTION_TYPES_FILE" || key === "SEARCH_DISABLED") continue
      if (key === "MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS" && !env[key]) continue
      requireMatch(!/^(MEMORY_OS_|KOS_MODELS_|SEARCH_|PIPELINE_MODEL|OPENAI_|OPENROUTER_|ANTHROPIC_)/.test(key))
    }
  }
  requireMatch(env.PIPELINE_DISABLED === (convert ? "false" : "true") && env.SEARCH_DISABLED === "true" &&
    !env.ALLOWED_HOST && !env.MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS)
}

// Check every component before following it. Compare ancestor identities too,
// including on volumes where a second spelling can name the same directory.
function inspect(path: string, file = false, writable = false) {
  requireMatch(isAbsolute(path) && resolve(path) === path)
  const parents = []
  for (let base = dirname(path); ; base = dirname(base)) {
    parents.unshift(base)
    if (base === dirname(base)) break
  }
  for (const parent of parents) requireMatch(fs.lstatSync(parent).isDirectory())
  const stat = fs.lstatSync(path)
  requireMatch(file ? stat.isFile() : stat.isDirectory())
  fs.accessSync(path, fs.constants.R_OK | (file ? 0 : fs.constants.X_OK) | (writable ? fs.constants.W_OK : 0))
  return { path, id: identity(path), parents: parents.map(identity) }
}

function inventory(profile: Profile, path: string, web?: string) {
  const working = [profile.data, profile.blob, profile.graph].map((root) => inspect(root, false, true))
  const protectedRoots = [...Object.values(profile.pilot), ...profile.backups, ...profile.outputs].map((root) => inspect(root))
  const inputs = profile.inputs.map((root) => inspect(root))
  const single = [inspect(path, true), ...working, ...inputs, ...(web === undefined ? [] : [inspect(web)])]
  for (const [i, a] of single.entries()) {
    for (const b of [...single.slice(i + 1), ...protectedRoots]) {
      requireMatch(a.id !== b.id && !a.parents.includes(b.id) && !b.parents.includes(a.id))
    }
  }
  // The saved watch records real paths, so accept only the spelling it will save.
  for (const input of inputs) requireMatch(fs.realpathSync.native(input.path) === input.path)
  return [...single, ...protectedRoots]
}

export function readProfile(env: NodeJS.ProcessEnv) {
  assertKwizOffline(env)
  const path = env.KWIZ_PROFILE!
  inspect(path, true)
  // Private either by file permissions or by an operator-only parent.
  requireMatch((fs.statSync(path).mode & 0o077) === 0 || (fs.statSync(dirname(path)).mode & 0o077) === 0)
  const bytes = fs.readFileSync(path)
  const profile = Schema.decodeSync(Schema.fromJsonString(Profile), { onExcessProperty: "error" })(
    new TextDecoder("utf-8", { fatal: true }).decode(bytes)
  )
  const { data, blob, graph } = profile
  requireMatch(env.DATA_DIR === data && env.BLOB_DIR === blob && env.GRAPH_DATA_DIR === graph)
  // The graph's read-only SQLite URI embeds the file name.
  requireMatch(!/[?#%]/.test(graph))
  requireMatch(!env.MEMORY_OS_MENTION_TYPES_FILE || env.MEMORY_OS_MENTION_TYPES_FILE === join(graph, "mention-types.json"))
  const web = env.WEB_DIR
  const roots = inventory(profile, path, web)
  const hash = digest(bytes)
  const config = join(data, "models.toml")
  if (present(config)) {
    requireMatch(fs.lstatSync(config).isFile())
    requireMatch(/^version = 1\n\[instance\]\nlayer = "synthetic"\n?$/.test(fs.readFileSync(config, "utf8")))
  }
  requireMatch(!present(join(data, "workspaces.json")) && !present(join(data, "workspaces")))
  const check: WatchPolicy = (input) => {
    if (!profile.inputs.includes(input)) return "profile_conflict"
    try {
      const current = inventory(profile, path, web)
      if (roots.some((root, i) => current[i]?.id !== root.id) || hash !== digest(fs.readFileSync(path))) {
        return "profile_conflict"
      }
    } catch (error) {
      return error instanceof Error && "code" in error ? "profile_lookup_failed" : "profile_conflict"
    }
    return undefined
  }
  return { profile, check, binding: { path, hash, roots: roots.map(({ path, id }) => ({ path, id })) } }
}

export function checkStoragePaths(profile: Profile, backend?: string) {
  // SQLite side files, cleanup directories, watched registry and blob objects
  // must be direct entries. Never let cache cleanup remove another backend.
  const directories = [join(profile.data, "uploads"), join(profile.data, "lake"), join(profile.blob, "incoming"), join(profile.data, "mdfy-pipeline")]
  for (const root of [profile.data, profile.blob, profile.graph]) {
    for (const entry of fs.readdirSync(root)) {
      const path = join(root, entry)
      const stat = fs.lstatSync(path)
      requireMatch(directories.includes(path) ? stat.isDirectory() : stat.isFile())
    }
  }
  const lake = directories[1]!
  if (present(lake)) {
    for (const directory of fs.readdirSync(lake)) requireMatch(directory === backend)
  }
  for (const dir of directories) {
    if (!present(dir)) continue
    for (const entry of fs.readdirSync(dir, { recursive: true, withFileTypes: true })) {
      requireMatch(entry.isDirectory() || entry.isFile())
    }
  }
}

export function unmarked(data: string, env: NodeJS.ProcessEnv) {
  const dirs = [data, env.BLOB_DIR ?? join(data, "blobs"), env.GRAPH_DATA_DIR || join(data, "graph")]
  // Some consumers join a file name first, others open the setting as
  // written. A parent step following a link can select two different roots.
  for (const root of new Set(dirs.flatMap((dir) => [dir || ".", resolve(dir)]))) {
    for (const name of [recovering, stampName, recordName, ".kwiz-conversion.json"]) requireMatch(!present(root + sep + name))
  }
}
