// Rebuild receipts from the same immutable history that orders versions.
// No backend identity enters a receipt: a verified relocation rotates it.
import { owner } from "@knowledge-os/lake/Caller"
import { historyPosition, type LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Effect, Option, Schema } from "effect"
import { createHash } from "node:crypto"
import { SyncHistory, type Received } from "./SyncHistory.ts"

const uuid = Schema.String.check(Schema.isUUID())
const digest = Schema.String.check(Schema.isPattern(/^sha256:[0-9a-f]{64}$/))
export const isSetup = Schema.is(uuid)
const Choice = {
  action: Schema.optionalKey(Schema.Literals(["copy", "version"])),
  expectedContentId: Schema.optionalKey(digest),
  fileId: Schema.optionalKey(uuid),
  baseVersion: Schema.optionalKey(Schema.String.check(Schema.isPattern(/^[1-9][0-9]*$/)))
}
const hash = (value: unknown) => createHash("sha256").update(JSON.stringify(value)).digest("hex")
export const receiptTag = (
  setup: string, workspace: string, key: string,
  input: typeof fields.Type, size: number, contentId: string
) => {
  const { name, modified, action, fileId, baseVersion, expectedContentId } = input
  const fingerprint = hash([name, modified, action, fileId, baseVersion, expectedContentId, size, contentId])
  return "kwiz-upload:1:" + hash([setup, workspace, key]) + ":" + fingerprint
}

export const fields = Schema.Struct({
  name: Schema.optional(Schema.String),
  modified: Schema.optional(Schema.FiniteFromString),
  ...Choice
})

const isFile = Schema.is(Schema.Struct({ typeId: Schema.Literal(SystemTypeId.file) }))
const Created = Schema.Struct({ id: Schema.String, typeId: Schema.String, name: Schema.String })
const Version = Schema.Struct({
  id: uuid, contentId: digest, modifiedAt: Schema.String, size: Schema.Int,
  run: Schema.optionalKey(Schema.String)
})
const manual = Schema.is(Schema.Struct({
  channel: Schema.Literal("ui"), client: Schema.Null, person: Schema.Literal(owner)
}))
interface Saved {
  readonly id: string
  readonly version: number
  readonly contentId: string
  readonly size: number
  readonly modifiedAt: string
  readonly run?: string
}
interface Upload {
  readonly original: string
  readonly versions: Array<Saved>
}

function append(
  events: ReadonlyArray<Received>, head: number, files: Map<string, Upload>, keys: Map<string, Saved>
) {
  for (const { event } of events) {
    if (event.parentSeqNum !== head || event.seqNum !== head + 1) return
    head++
    if (event.name !== "v1.ObjectCreated" && event.name !== "v1.FileVersionStarted") continue
    if (event.name === "v1.ObjectCreated") {
      if (!isFile(event.args)) continue
      const created = Schema.decodeUnknownSync(Created)(event.args)
      if (event.clientId !== "server" || !manual(event.args)) continue
      if (files.has(created.id)) return
      files.set(created.id, { original: created.name, versions: [] })
      continue
    }
    const version = Schema.decodeUnknownSync(Version)(event.args)
    const upload = files.get(version.id)
    if (!upload) continue
    if (event.clientId !== "server" || !manual(event.args)) return
    const saved = { ...version, version: head }
    upload.versions.push(saved)
    if (saved.run !== undefined) {
      if (!/^kwiz-upload:1:[a-f0-9]{64}:[a-f0-9]{64}$/.test(saved.run)) return
      const key = saved.run.split(":")[2]!
      if (keys.has(key)) return
      keys.set(key, saved)
    }
  }

  return head
}

function index(head: number, files: Map<string, Upload>, keys: Map<string, Saved>, store: LakeStore["Service"]) {
  // The server copy can be ahead of sync even after a disk commit. Neither
  // a missing key nor a stale base is conclusive while they disagree.
  const current = new Map<string, Saved & { name: string; trashed: boolean }>()
  for (const file of store.run(Queries.allFiles)) {
    if (file.folderId !== null) continue
    const row = files.get(file.id)?.versions.at(-1)
    const object = store.run(Queries.object, file.id)
    if (!row || !object || file.gone || file.path !== null || row.contentId !== file.version?.contentId ||
        row.size !== file.version.size || row.modifiedAt !== file.version.modifiedAt) return
    current.set(file.id, { ...row, name: object.name, trashed: object.trashed })
  }
  if (current.size !== files.size) return
  return { files, current, keys, head }
}

// Capture the workspace services when assembling the router. Ordinary test
// routers may run without a sync backend.
export const reader = Effect.fnUntraced(function*(storeId: string, store: LakeStore["Service"]) {
  const history = yield* Effect.serviceOption(SyncHistory)
  const position = yield* historyPosition
  return Effect.fnUntraced(function*(after = -1) {
    if (Option.isNone(history)) return
    const sync = history.value
    for (let attempt = 0; attempt < 120; attempt++) {
      if (attempt > 0) yield* Effect.sleep("25 millis")
      const head = yield* sync.head(storeId)
      if (head <= after || head !== (yield* position)) continue
      const files = new Map<string, Upload>()
      const keys = new Map<string, Saved>()
      let cursor = 0
      while (cursor < head) {
        const page = yield* sync.read(storeId, cursor, Math.min(head - cursor, 500))
        const next = append(page.events, cursor, files, keys)
        if (next === undefined || next === cursor) return
        cursor = next
      }
      if (head !== (yield* sync.head(storeId)) || head !== (yield* position)) continue
      return index(head, files, keys, store)
    }
  })
})
