// Complete the private graph and the default Lake before constructing
// Workspaces. No HTTP, queue, public tools or staging cleanup in this scope.
import { NodeServices } from "@effect/platform-node"
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { appliedHead, firstSpaceId } from "@knowledge-os/lake/LakeStore"
import { Objects, Types } from "@knowledge-os/lake/operations"
import { Reads } from "@knowledge-os/lake/queries"
import { movedSystemTypes, systemRelationClasses, systemRelations, systemTypes, SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { DateTime, Effect, Exit, Layer, Schema } from "effect"
import { randomUUID } from "node:crypto"
import * as fs from "node:fs"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { isDeepStrictEqual } from "node:util"
import {
  checkStoragePaths, digest, identity, present, type Profile, publish, readProfile, recordName, recovering, requireMatch,
  stampName
} from "./KwizProfile.ts"
import { conversion } from "./KwizConversion.ts"
import { pipelineTrace, runSetupGraph, runStoreLock, type TraceFields } from "./PipelineProcess.ts"
import * as ServerLake from "./ServerLake.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { Watched } from "./WatchedFolders.ts"

const uuid = Schema.String.check(Schema.isUUID())
const stages = ["prepare", "owner", "history", "type", "object", "commit", "export", "ready"] as const
const State = Schema.Struct({
  version: Schema.Literal(1), id: uuid, stage: Schema.Literals(stages),
  binding: Schema.Struct({
    path: Schema.String, hash: Schema.String,
    roots: Schema.Array(Schema.Struct({ path: Schema.String, id: Schema.String }))
  }),
  marker: uuid, client: Schema.String,
  store: Schema.optionalKey(uuid), person: Schema.optionalKey(uuid), graphFile: Schema.optionalKey(Schema.String),
  backend: Schema.optionalKey(uuid), historyFile: Schema.optionalKey(Schema.String),
  type: Schema.optionalKey(uuid), object: Schema.optionalKey(uuid), time: Schema.optionalKey(Schema.String)
})
type State = typeof State.Type
type Step = (step: string, decision: string, fields?: TraceFields) => void

const graphReply = Schema.decodeSync(Schema.fromJsonString(Schema.Struct({
  store: Schema.optionalKey(uuid), person: Schema.optionalKey(uuid),
  missing: Schema.optionalKey(Schema.Boolean), bound: Schema.optionalKey(Schema.Boolean),
  registry: Schema.optionalKey(Schema.Record(Schema.String, Schema.Unknown))
})))

function graphStep(profile: Profile, step: "validate" | "prepare" | "inspect" | "owner" | "commit" | "export", state?: State) {
  return graphReply(runSetupGraph(JSON.stringify({ owner: profile.owner, graph: profile.graph, step, state })))
}

function claim({ profile, binding }: ReturnType<typeof readProfile>, step: Step, convert: boolean) {
  const { data, blob, graph } = profile
  const record = join(data, recordName)
  const roots = [data, blob, graph]
  const fresh = !present(record)
  let state: State
  if (fresh) {
    requireMatch(!convert)
    for (const root of roots) {
      requireMatch(fs.readdirSync(root).every((name) => root === data && name === "models.toml"))
    }
    const id = randomUUID()
    state = { id, binding, version: 1, stage: "prepare", client: "kwiz-" + id, marker: randomUUID() }
  } else {
    requireMatch(fs.lstatSync(record).isFile())
    state = Schema.decodeSync(Schema.fromJsonString(State))(fs.readFileSync(record, "utf8"))
  }
  step("inventory", fresh ? "claim" : "resume", { setup_id: state.id })
  requireMatch(isDeepStrictEqual(state.binding, binding) && state.client === "kwiz-" + state.id)
  requireMatch(!convert || state.stage === "ready")
  if (state.stage !== "ready") {
    requireMatch(!present(join(data, "mdfy-pipeline")) && !present(join(data, ".kwiz-conversion.json")))
  }
  const stamp = { id: state.id, hash: digest(JSON.stringify([binding, state.marker])) }
  checkStoragePaths(profile, state.backend)
  const saved = join(data, "watched-folders.json")
  if (present(saved)) {
    const list = Schema.decodeSync(Schema.fromJsonString(Schema.Struct({ folders: Schema.Array(Watched) })))(fs.readFileSync(saved, "utf8"))
    for (const entry of list.folders) requireMatch(profile.inputs.includes(entry.path))
  }
  if (fresh) publish(record, state)
  for (const root of roots) {
    const file = join(root, stampName)
    if (fresh) publish(file, stamp)
    requireMatch(isDeepStrictEqual(JSON.parse(fs.readFileSync(file, "utf8")), stamp))
  }
  const current = stages.indexOf(state.stage)
  for (const [stage, values] of [
    ["owner", [state.store, state.person, state.graphFile]],
    ["type", [state.backend, state.historyFile]],
    ["object", [state.type]],
    ["commit", [state.object, state.time]]
  ] as const) {
    for (const value of values) requireMatch((current >= stages.indexOf(stage)) === (value !== undefined))
  }
  if (state.time !== undefined) requireMatch(new Date(state.time).toISOString() === state.time)
  const save = (stage: State["stage"], fields: Partial<State> = {}) => {
    requireMatch(stages.indexOf(stage) === stages.indexOf(state.stage) + 1)
    state = Schema.decodeSync(State)({ ...state, ...fields, stage })
    publish(record, state)
    step(stage, "intent")
    return state
  }
  return { state, save }
}

// SyncHistory normally rotates a copied history. Never reach that write in
// profile mode. Inspect the actual file and backend before opening a writer.
function checkHistory(path: string, state: State) {
  if (!state.historyFile) {
    for (const suffix of ["", "-wal", "-shm", "-journal"]) requireMatch(!present(path + suffix))
    return
  }
  requireMatch(identity(path) === state.historyFile)
  const db = new DatabaseSync(path, { readOnly: true })
  try {
    const stores = db.prepare("SELECT store_id, backend_id FROM stores").all()
    requireMatch(stores.length === 1 && stores[0]!.store_id === firstSpaceId && stores[0]!.backend_id === state.backend)
    const row = db.prepare("SELECT inode FROM history_file WHERE id=1").get()
    requireMatch(row?.inode === fs.statSync(path).ino)
    requireMatch(!db.prepare("SELECT 1 FROM events WHERE store_id <> ? LIMIT 1").get(firstSpaceId))
    // A second marker remains ambiguous even when a later event trashes it.
    if (state.stage === "ready") {
      requireMatch(!db.prepare(`
        SELECT 1 FROM events WHERE seq_num > ? AND name='v1.ObjectCreated' AND (
          json_extract(args, '$.typeId') = ? OR
          (json_extract(args, '$.typeId') = ? AND json_extract(args, '$.name') = ?)
        ) LIMIT 1
      `).get(builtIns.length + 2, state.type!, SystemTypeId.type, title))
    }
  } finally {
    db.close()
  }
}

const builtIns = [
  ...systemTypes.map((type) => ({ ...type, typeId: SystemTypeId.type })),
  ...systemRelationClasses.map((type) => ({ ...type, typeId: SystemTypeId.relationClass })),
  ...systemRelations,
  ...movedSystemTypes.map(({ id, supertypeId }) => ({ id, supertypeId }))
]
const title = "kos-graph test lake"
const created = Schema.Struct({
  id: uuid, typeId: Schema.String, name: Schema.String, client: Schema.String, operation: uuid,
  supertypeId: Schema.optionalKey(Schema.String)
})

// A completed setup permits normal later events. A pending operation may have
// reached history before the caller received its ID. Only the tagged event at
// exactly the intended position can supply it on retry.
const prove = Effect.fnUntraced(function*(state: State, minimum: number, maximum: number) {
  const history = yield* SyncHistory
  const count = builtIns.length
  for (let attempts = 0; (yield* history.head(firstSpaceId)) < count + minimum; attempts++) {
    requireMatch(attempts < 250)
    yield* Effect.sleep("20 millis")
  }
  const { events, remaining } = yield* history.read(firstSpaceId, 0, count + 2)
  requireMatch(events.length >= count + minimum && events.length <= count + maximum && (!remaining || state.stage === "ready"))
  requireMatch((yield* appliedHead) === (yield* history.head(firstSpaceId)))
  const ids: Array<string> = []
  for (const [index, { event }] of events.entries()) {
    requireMatch(event.seqNum === index + 1 && event.parentSeqNum === index)
    if (index < count) {
      const move = index >= count - movedSystemTypes.length
      requireMatch(event.name === (move ? "v1.TypeSupertypeChanged" : "v1.ObjectCreated"))
      requireMatch(isDeepStrictEqual(event.args, {
        ...builtIns[index], channel: "system", person: null, client: null,
        at: { time: 0, counter: move ? 1 : 0, device: "" }
      }))
      continue
    }
    const row = yield* Schema.decodeUnknownEffect(created)(event.args)
    requireMatch(event.name === "v1.ObjectCreated" && event.clientId === state.client && row.client === state.client)
    if (index === count) {
      requireMatch(row.name === title && row.typeId === SystemTypeId.type && row.supertypeId === SystemTypeId.thing)
      requireMatch(!state.type || row.id === state.type)
    } else {
      requireMatch(row.name === "test-lake:" + state.marker && row.typeId === ids[0])
      requireMatch(!state.object || row.id === state.object)
    }
    ids.push(row.id)
  }
  const types = (yield* Reads.elementsOf(SystemTypeId.type)).filter((type) => type.name === title)
  requireMatch(types.length === Math.min(ids.length, 1))
  if (ids.length) {
    const type = types[0]!
    requireMatch(type.id === ids[0] && type.supertypeId === SystemTypeId.thing && !type.trashed)
    const objects = yield* Reads.elementsOf(type.id)
    requireMatch(objects.length === ids.length - 1)
    if (objects.length) {
      const object = objects[0]!
      requireMatch(object.id === ids[1] && object.name === "test-lake:" + state.marker && !object.trashed &&
        object.typeIds.length === 1 && object.typeIds[0] === type.id)
    }
  }
  return ids
})

const bind = Effect.fnUntraced(function*(profile: Profile, progress: ReturnType<typeof claim>, step: Step) {
  let { state } = progress
  const { save } = progress
  const path = join(profile.data, "sync.sqlite")
  const history = yield* SyncHistory
  const backend = yield* history.backendId(firstSpaceId)
  requireMatch(!state.backend || state.backend === backend)
  const lake = ServerLake.layer(join(profile.data, "lake", backend), firstSpaceId, {
    setupClient: state.client, receiveOnly: state.stage !== "history"
  })
  const mark = Effect.gen(function*() {
    if (state.stage === "history") {
      yield* prove(state, 0, 0)
      state = save("type", { historyFile: identity(path), backend })
    }
    if (state.stage === "type") {
      let [type] = yield* prove(state, 0, 1)
      const skipped = !!type
      if (!type) {
        const result = yield* Types.create({ name: title, supertypeId: SystemTypeId.thing })
        type = (yield* prove(state, 1, 1))[0]
        requireMatch(result.id === type)
      }
      requireMatch(type)
      step("type", skipped ? "verified" : "created", { type_id: type, client: state.client })
      state = save("object", { type })
    }
    if (state.stage === "object") {
      let [, object] = yield* prove(state, 1, 2)
      const skipped = !!object
      if (!object) {
        const result = yield* Objects.create({ name: "test-lake:" + state.marker, typeId: state.type })
        object = (yield* prove(state, 2, 2))[1]
        requireMatch(result.id === object)
      }
      requireMatch(object)
      step("object", skipped ? "verified" : "created", { object_id: object, client: state.client })
      state = save("commit", { object, time: DateTime.formatIso(yield* DateTime.now) })
    }
    yield* prove(state, 2, 2)
    step("pair", "verified", { type_id: state.type, object_id: state.object, client: state.client })
    if (state.stage === "commit") {
      if (!graphStep(profile, "inspect", state).bound) graphStep(profile, "commit", state)
      requireMatch(graphStep(profile, "inspect", state).bound)
      step("commit", "verified")
      state = save("export")
    }
    yield* prove(state, 2, 2)
  })
  yield* mark.pipe(
    Effect.provideService(Caller, { channel: "mcp", client: state.client, person: owner, run: null }),
    Effect.provide(lake)
  )
  return state
})

function exportRegistry(profile: Profile, state: State, step: Step) {
  const path = join(profile.graph, "mention-types.json")
  const { registry } = graphStep(profile, "export", state)
  requireMatch(registry)
  if (!present(path)) {
    publish(path, registry)
    step("export", "published")
  }
  const actual = Schema.decodeSync(Schema.fromJsonString(Schema.Record(Schema.String, Schema.Unknown)))(fs.readFileSync(path, "utf8"))
  const { run_id: _actual, ...payload } = actual
  const { run_id: _expected, ...expected } = registry
  requireMatch(isDeepStrictEqual(payload, expected))
  step("export", "verified")
}

// A kernel lock on the open directories creates no files and survives
// until the server closes its descriptors, even across a helper exit.
// The CLI takes the same locks before inspecting a snapshot or restoring.
export function lockStores(profile: Profile) {
  const files: Array<number> = []
  const close = () => { for (const fd of files.splice(0)) fs.closeSync(fd) }
  try {
    for (const dir of [profile.data, profile.blob, profile.graph]) {
      files.push(fs.openSync(dir, fs.constants.O_RDONLY | fs.constants.O_DIRECTORY | fs.constants.O_NOFOLLOW))
    }
    runStoreLock(files)
    return close
  } catch {
    close()
    throw new Error("exclusive use unavailable")
  }
}

// The conversion precondition forces an existing ready record. Never
// open any source database here, even read-only SQLite can write side files.
export function inspectReady(plan: ReturnType<typeof readProfile>) {
  const { profile } = plan
  const { state } = claim(plan, () => {}, true)
  requireMatch(identity(join(profile.data, "sync.sqlite")) === state.historyFile)
  requireMatch(identity(join(profile.graph, "graph.sqlite")) === state.graphFile)
  conversion(profile, state.id, false, () => {})
  return state
}

// Only on a disposable private replay copy. Check both tagged events and
// the resulting live pair using the same checks as protected startup.
export const replayReady = Effect.fnUntraced(function*(profile: Profile, saved: unknown) {
  const state = yield* Schema.decodeUnknownEffect(State, { onExcessProperty: "error" })(saved)
  requireMatch(state.stage === "ready" && state.client === "kwiz-" + state.id)
  requireMatch(state.type && state.object && state.backend && state.store && state.person && state.time)
  requireMatch(DateTime.formatIso(DateTime.makeUnsafe(state.time)) === state.time)
  const path = join(profile.data, "sync.sqlite")
  checkHistory(path, { ...state, historyFile: identity(path) })
  requireMatch(graphStep(profile, "inspect", state).bound)
  requireMatch(present(join(profile.graph, "mention-types.json")))
  exportRegistry(profile, state, () => {})
  yield* bind(profile, { state, save: () => { throw new Error("read only") } }, () => {}).pipe(
    Effect.provide(SyncHistory.layerChecked(path).pipe(Layer.provide(NodeServices.layer)))
  )
})

const provision = Effect.fnUntraced(function*(env: NodeJS.ProcessEnv, step: Step) {
  // Workspaces validates the complete set of ordinary stores, including
  // those selected by the registry, before building any workspace.
  requireMatch(env.KWIZ_READBACK === undefined || (env.KWIZ_READBACK === "words" && env.KWIZ_CONVERSION === "text"))
  requireMatch(env.KWIZ_CONVERSION === undefined || env.KWIZ_PROFILE !== undefined)
  if (env.KWIZ_PROFILE === undefined) return undefined
  step("profile", "validate")
  const plan = readProfile(env)
  const { profile } = plan
  step("exclusive", "validate")
  yield* Effect.acquireRelease(Effect.sync(() => lockStores(profile)), (close) => Effect.sync(close))
  requireMatch(!present(join(profile.data, recovering)))
  step("owner_forms", "validate")
  graphStep(profile, "validate")
  step("inventory", "validate")
  const enabled = env.KWIZ_CONVERSION === "text"
  const progress = claim(plan, step, enabled)
  let { state } = progress
  // Reject orphaned or substituted worker state before any write to the
  // existing workspace. Provision only after all the setup checks below.
  if (state.stage === "ready") {
    step("conversion", "preflight")
    conversion(profile, state.id, false, () => {})
  }
  const graph = join(profile.graph, "graph.sqlite")
  const path = join(profile.data, "sync.sqlite")
  step("history_identity", "validate")
  checkHistory(path, state)
  step("graph_identity", "validate")
  if (state.stage === "prepare") {
    requireMatch(fs.readdirSync(profile.graph).every((entry) => entry === stampName))
    const { person, store } = graphStep(profile, "prepare", state)
    requireMatch(person && store)
    state = progress.save("owner", { store, person, graphFile: identity(graph) })
  }
  requireMatch(identity(graph) === state.graphFile)
  step("owner", "validate")
  if (graphStep(profile, "inspect", state).missing) {
    graphStep(profile, "owner", state)
    step("owner", "created")
    requireMatch(!graphStep(profile, "inspect", state).missing)
  }
  step("owner", "verified")
  if (state.stage === "owner") state = progress.save("history")
  step("history", "open")
  state = yield* bind(profile, { ...progress, state }, step).pipe(
    Effect.provide(SyncHistory.layerChecked(path).pipe(Layer.provide(NodeServices.layer)))
  )
  step("export", "validate")
  exportRegistry(profile, state, step)
  if (state.stage !== "ready") progress.save("ready")
  step("conversion", "validate")
  const worker = conversion(profile, state.id, enabled, () => requireMatch(plan.check(profile.inputs[0]) === undefined))
  const backupRoots = profile.backups.map((path) => ({ path, identity: plan.binding.roots.find((entry) => entry.path === path)!.id, profileHash: plan.binding.hash }))
  return Object.assign(plan.check, { worker, setupId: state.id, backupRoots })
})

// Only enumerated decisions and validated IDs reach stderr. Collapse failed
// child processes, SQL errors and schema errors at this private boundary.
export const setup = Effect.fnUntraced(function*(env: NodeJS.ProcessEnv) {
  const operation_id = randomUUID()
  let setup_id: string | undefined
  let current = "profile_required"
  const step: Step = (step, decision, fields = {}) => {
    current = step
    if (typeof fields.setup_id === "string") setup_id = fields.setup_id
    pipelineTrace("Kwiz", "KWIZ_SETUP_STEP", { operation_id, setup_id, step, decision, ...fields })
  }
  const result = yield* Effect.exit(provision(env, step))
  if (current === "conversion" || env.KWIZ_CONVERSION !== undefined) {
    pipelineTrace("Kwiz", "KWIZ_CONVERSION", {
      operation_id, setup_id, step: current, outcome: Exit.isFailure(result) ? "refused" : result.value?.worker ? "enabled" : "disabled",
      reason: Exit.isFailure(result) ? "provisioning_check_failed" : "verified",
      recovery: Exit.isFailure(result) ? "Restore the matching setup and intact worker store, then restart." : "none"
    })
  }
  if (Exit.isFailure(result)) {
    pipelineTrace("Kwiz", "KWIZ_SETUP", {
      operation_id, setup_id, step: current, outcome: "refused", reason: current + "_check_failed",
      recovery: "Restore the matching profile, paths and intact stores. Keep uncertain pairs closed for reconciliation."
    }, 10)
    return yield* Effect.fail("Profile setup refused")
  }
  if (result.value) pipelineTrace("Kwiz", "KWIZ_SETUP", {
    operation_id, setup_id, step: "ready", outcome: "ready", reason: "binding_verified", recovery: "none"
  })
  return result.value
})
