// An occurrence is a sync sequence number. The current occurrence, however,
// is chosen by the Lake clock, even when events arrived out of order.
import { appliedHead, LakeStore } from "@knowledge-os/lake/LakeStore"
import { clockKey, Meta } from "@knowledge-os/lake/Schema"
import * as Queries from "@knowledge-os/lake/queries"
import { Clock, Effect, Schema } from "effect"
import { contentInTrash } from "./FileTrash.ts"
import { ContentId } from "./PipelineView.ts"
import { SyncHistory, type Received } from "./SyncHistory.ts"
import { CurrentWorkspace } from "./Workspace.ts"

const placement = { folderId: Schema.NullOr(Schema.String), path: Schema.NullOr(Schema.String) }
const payload = {
  contentId: ContentId, modifiedAt: Schema.String, size: Schema.Int.check(Schema.isGreaterThanOrEqualTo(0))
}
export const Occurrence = Schema.Struct({
  ...payload, ...placement, version: Schema.Int, name: Schema.String,
  source: Schema.Literals(["watch", "upload"]), recordedAt: Schema.String
})
export const FileHistory = Schema.Struct({
  fileId: Schema.String, current: Schema.Struct({
    version: Schema.Int, name: Schema.String, ...placement, gone: Schema.Boolean
  }), history: Schema.Array(Occurrence)
})
type Version = typeof Occurrence.Type
type File = typeof FileHistory.Type
const Base = { id: Schema.String, ...Meta.fields }
const Name = Schema.Struct({ ...Base, name: Schema.String })
const Location = Schema.Struct({ ...Base, folderId: Schema.String, path: Schema.String })
const VersionStarted = Schema.Struct({ ...Base, ...payload })
const Id = Schema.Struct({ id: Schema.String })

export function occurrences(events: ReadonlyArray<Received>) {
  const names = new Map<string, typeof Name.Type>()
  const locations = new Map<string, typeof Location.Type>()
  const versions: Version[] = []
  let current: Version | undefined
  let latest = ""
  for (const { event } of events) {
    if (event.name === "v1.FilePlacementStarted" && Schema.is(Location)(event.args)) {
      const location = event.args
      locations.set(clockKey(location.at), location)
    }
  }
  // Initial placement follows the version within the same operation.
  const byOperation = new Map([...locations.values()].filter(x => x.operation).map(x => [x.operation, x]))
  let name = "", place = "", uploadName = ""
  for (const { event, receivedAt } of events) {
    const a = event.args
    if (event.name === "v1.ObjectCreated" || event.name === "v1.ObjectRenamed") {
      if (!Schema.is(Name)(a)) return
      const stamp = clockKey(a.at)
      if (event.name === "v1.ObjectCreated") uploadName = a.name
      names.set(stamp, a)
      if (stamp > name) name = stamp
    } else if (event.name === "v1.FilePlacementStarted") {
      if (!Schema.is(Location)(a)) return
      const stamp = clockKey(a.at)
      if (stamp > place) place = stamp
    } else if (event.name === "v1.FileVersionStarted") {
      if (!Schema.is(VersionStarted)(a) || !name || event.seqNum < 1) return
      const stamp = clockKey(a.at)
      const p = (a.operation && byOperation.get(a.operation)) || locations.get(place)
      if (a.channel === "folder" && !p) return
      const version: Version = {
        version: event.seqNum, recordedAt: receivedAt, size: a.size, modifiedAt: a.modifiedAt,
        contentId: a.contentId, source: p ? "watch" : "upload",
        name: p ? p.path.split("/").at(-1)! : uploadName,
        folderId: p?.folderId ?? null, path: p?.path ?? null
      }
      versions.push(version)
      if (stamp > latest) {
        current = version
        latest = stamp
      }
    }
  }
  if (!current) return
  return { current, versions, name: names.get(name)!.name, placement: locations.get(place) }
}

export class Stale extends Schema.TaggedError<Stale>()("Kwiz/Stale", {}) {}

export const makeCatalog = Effect.gen(function*() {
  const store = yield* LakeStore
  const sync = yield* SyncHistory
  const { storeId, checkInput } = yield* CurrentWorkspace
  const context = yield* Effect.context<Effect.Services<typeof appliedHead>>()
  const checkedHead = Effect.gen(function*() {
    const head = yield* sync.head(storeId)
    if (head !== (yield* appliedHead.pipe(Effect.provideContext(context)))) return yield* new Stale()
    return head
  })
  // One file, from its own events and nothing else, so that work on other files does not disturb the answer. The
  // protected profile keeps the walk of the whole history below.
  const one = Effect.fnUntraced(function*(id: string) {
    const files = new Map<string, File>()
    const events = yield* sync.about(storeId, id)
    const f = store.run(Queries.file, id)
    const object = store.run(Queries.object, id)
    if (!f?.version || !object || object.trashed) return { files, check: Effect.void }
    const result = occurrences(events)
    if (!result || result.name !== object.name ||
      (result.placement?.path ?? null) !== f.path || (result.placement?.folderId ?? null) !== f.folderId ||
      result.current.contentId !== f.version.contentId || result.current.size !== f.version.size ||
      result.current.modifiedAt !== f.version.modifiedAt) return yield* new Stale()
    files.set(id, {
      fileId: id, current: { version: result.current.version, name: object.name, path: f.path, folderId: f.folderId, gone: f.gone },
      history: result.versions
    })
    const last = events.at(-1)?.event.seqNum
    const check = Effect.gen(function*() {
      if ((yield* sync.about(storeId, id)).at(-1)?.event.seqNum !== last) return yield* new Stale()
    })
    return { files, check }
  })
  // The server's copy of the Lake may be a moment ahead of the history it pushes to: the file is read again for up to
  // a second before it is called changing.
  const oneSettled = Effect.fnUntraced(function*(id: string) {
    const give = (yield* Clock.currentTimeMillis) + 1000
    while (true) {
      const read = yield* one(id).pipe(Effect.result)
      if (read._tag === "Success") return read.success
      if ((yield* Clock.currentTimeMillis) >= give) return yield* new Stale()
      yield* Effect.sleep("50 millis")
    }
  })
  const whole = Effect.fnUntraced(function*(only?: string, maxEvents?: number) {
    const head = yield* checkedHead
    if (maxEvents !== undefined && head > maxEvents) return yield* new Stale()
    const files = new Map<string, File>()
    const histories = new Map<string, Received[]>()
    const facts = only === undefined ? store.run(Queries.allFiles) : [store.run(Queries.file, only)]
    for (const f of facts) if (f?.version && store.run(Queries.object, f.id)?.trashed === false) histories.set(f.id, [])
    let cursor = 0
    while (cursor < head && histories.size) {
      const page = yield* sync.read(storeId, cursor, 512)
      if (!page.events.length) return yield* new Stale()
      for (const row of page.events) {
        if (row.event.parentSeqNum !== cursor || row.event.seqNum <= cursor) return yield* new Stale()
        cursor = row.event.seqNum
        if (Schema.is(Id)(row.event.args)) histories.get(row.event.args.id)?.push(row)
      }
    }
    for (const [id, events] of histories) {
      const result = occurrences(events)
      const f = store.run(Queries.file, id)
      const object = store.run(Queries.object, id)
      if (!result || !f?.version || !object || object.trashed || result.name !== object.name ||
        (result.placement?.path ?? null) !== f.path || (result.placement?.folderId ?? null) !== f.folderId ||
        result.current.contentId !== f.version.contentId || result.current.size !== f.version.size ||
        result.current.modifiedAt !== f.version.modifiedAt) return yield* new Stale()
      files.set(id, {
        fileId: id, current: { version: result.current.version, name: object.name, path: f.path, folderId: f.folderId, gone: f.gone },
        history: result.versions.filter(v => !contentInTrash(store, v.contentId))
      })
    }
    const check = Effect.gen(function*() {
      if ((yield* checkedHead) !== head) return yield* new Stale()
    })
    yield* check
    return { files, check }
  })
  return (only?: string, maxEvents?: number): Effect.Effect<
    { readonly files: Map<string, File>; readonly check: Effect.Effect<void, Stale> }, Stale
  > => only !== undefined && !checkInput ? oneSettled(only) : whole(only, maxEvents)
})
export type Catalog = Effect.Success<typeof makeCatalog>
