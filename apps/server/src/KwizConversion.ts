// Private second launch of an already bound workspace. The worker store
// is owned by this setup even while conversion is disabled.
import { Schema } from "effect"
import * as fs from "node:fs"
import { join } from "node:path"
import { isDeepStrictEqual } from "node:util"
import { digest, identity, present, publish, recordName, requireMatch, stampName, type Profile } from "./KwizProfile.ts"

const binding = Schema.Struct({
  version: Schema.Literal(1), setup: Schema.String, policy: Schema.String,
  stage: Schema.Literals(["creating", "migrate", "ready"]),
  directory: Schema.optionalKey(Schema.String), file: Schema.optionalKey(Schema.String), db: Schema.optionalKey(Schema.String)
})
const readBinding = Schema.decodeSync(Schema.fromJsonString(binding), { onExcessProperty: "error" })
const record = ".kwiz-conversion.json"

export function policy(dir: string) {
  return `version = 1
[instance]
layer = "owner"
[providers.asr]
protocol = "whisper-cpp"
locality = "local"
weights = ${JSON.stringify(join(dir, "whisper.bin"))}
[jobs.recognize_speech]
use = ["asr"]
`
}

export interface Conversion {
  readonly config: string
  readonly hash: string
  readonly verify: (step: "check" | "migrate" | "migrated" | "serve") => void
}

// Do not follow links in staging, the policy, SQLite side files or any
// descendant. Only the sole generated policy may precede first migration.
function inspect(dir: string, file: string, db: string, state: typeof binding.Type, migrated = false) {
  requireMatch(fs.lstatSync(dir).isDirectory() && state.directory === identity(dir))
  for (const entry of fs.readdirSync(dir, { recursive: true, withFileTypes: true })) {
    requireMatch(entry.isDirectory() || entry.isFile())
  }
  requireMatch(fs.lstatSync(file).isFile() && state.file === identity(file) && digest(fs.readFileSync(file)) === state.policy)
  if (state.stage === "ready" || migrated) {
    requireMatch(fs.lstatSync(db).isFile() && (migrated || state.db === identity(db)))
    for (const suffix of ["-wal", "-shm", "-journal"]) {
      if (present(db + suffix)) requireMatch(fs.lstatSync(db + suffix).isFile())
    }
  } else {
    requireMatch(state.db === undefined && fs.readdirSync(dir).length === 1)
  }
}

export function conversion(profile: Profile, setup: string, enabled: boolean, validateInventory: () => void): Conversion | undefined {
  const dir = join(profile.data, "mdfy-pipeline")
  const path = join(profile.data, record)
  const config = join(dir, "models.toml")
  const db = join(dir, "door.sqlite3")
  const bytes = policy(dir)
  const hash = digest(bytes)
  const read = () => {
    requireMatch(fs.lstatSync(path).isFile())
    const state = readBinding(fs.readFileSync(path, "utf8"))
    requireMatch(state.setup === setup && state.policy === hash)
    return state
  }
  if (!present(path)) {
    requireMatch(!present(dir))
    if (!enabled) return undefined
    publish(path, { version: 1, setup, policy: hash, stage: "creating" })
  }
  let state = read()
  if (state.stage === "creating") {
    requireMatch(!present(dir) && !state.directory && !state.file && !state.db)
    if (!enabled) return undefined
    fs.mkdirSync(dir, { mode: 0o700 })
    fs.writeFileSync(config, bytes, { mode: 0o600, flag: "wx", flush: true })
    publish(path, { ...state, directory: identity(dir), file: identity(config), stage: "migrate" })
    state = read()
  }
  inspect(dir, config, db, state)
  if (!enabled) return undefined
  const proofs = [join(profile.data, recordName), ...[profile.data, profile.blob, profile.graph].map((root) => join(root, stampName))]
    .map((path) => ({ path, hash: digest(fs.readFileSync(path)) }))
  return {
    config, hash,
    verify(step) {
      validateInventory()
      for (const proof of proofs) {
        requireMatch(fs.lstatSync(proof.path).isFile() && proof.hash === digest(fs.readFileSync(proof.path)))
      }
      requireMatch(isDeepStrictEqual(read(), state))
      if (step === "migrated" && state.stage === "migrate") {
        inspect(dir, config, db, state, true)
        publish(path, { ...state, stage: "ready", db: identity(db) })
        state = read()
      }
      inspect(dir, config, db, state)
      requireMatch(step !== "serve" || state.stage === "ready")
    }
  }
}
