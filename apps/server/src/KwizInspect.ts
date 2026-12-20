// Private subprocess of KwizBackup.py. Its output includes the private
// inventory. The caller captures it, discarding child diagnostics.
import { firstSpaceId } from "@knowledge-os/lake/LakeStore"
import { Effect, Schema } from "effect"
import * as fs from "node:fs"
import { join } from "node:path"
import { policy } from "./KwizConversion.ts"
import { digest, identity, Profile, readProfile, requireMatch } from "./KwizProfile.ts"
import { inspectReady, replayReady } from "./KwizSetup.ts"

const command = process.argv[2]
const plan = readProfile(process.env)
const { profile, binding } = plan
const dir = join(profile.data, "mdfy-pipeline")
const stamp = (id: string, marker: string) => ({ id, hash: digest(JSON.stringify([binding, marker])) })
const inspect = async () => {
  if (command === "inventory") return { profile, binding, workspace: firstSpaceId, policy: policy(dir) }
  if (command === "ready") return inspectReady(plan)
  const request = Schema.decodeSync(Schema.fromJsonString(Schema.Struct({
    state: Schema.Record(Schema.String, Schema.Unknown),
    scratch: Schema.optionalKey(Schema.String),
    profile: Schema.optionalKey(Profile),
    worker: Schema.Boolean
  })))(fs.readFileSync(0, "utf8"))
  const { state, scratch, profile: old } = request
  if (command === "replay") {
    requireMatch(scratch && old)
    await Effect.runPromise(replayReady({ ...old, graph: scratch, data: scratch }, state))
    return digest(policy(join(old.data, "mdfy-pipeline")))
  }
  const { id, marker } = Schema.decodeUnknownSync(Schema.Struct({ id: Schema.String, marker: Schema.String }))(state)
  const proof = stamp(id, marker)
  if (command === "stamp") return proof
  requireMatch(command === "bind")
  return {
    setup: { ...state, binding, historyFile: identity(join(profile.data, "sync.sqlite")), graphFile: identity(join(profile.graph, "graph.sqlite")) },
    conversion: request.worker ? {
      version: 1, setup: id, stage: "ready", policy: digest(policy(dir)),
      directory: identity(dir), file: identity(join(dir, "models.toml")), db: identity(join(dir, "door.sqlite3"))
    } : null
  }
}

process.stdout.write(JSON.stringify(await inspect()))
