// What keeps the library from being written, while it lasts, and going on by itself after it (T-436). The disk with the originals, or the one
// with the data folder, can leave and come back, fill up, or become closed to the app. This looks at both every few seconds:
//
// - The page says what is wrong (`GET /configuration/storage`; its words are apps/web/src/storageTrouble.ts).
// - When it is over, the pipeline is asked to go on (`AfterOutage`), and a service that gave up meanwhile is started again.
// - The server's copy of the Lake ends with the first change it cannot write, and only a new process opens it again. The server asks its
//   launcher for one (Shutdown.ts, `beginAgain`) once the disk takes writes, never while a person's request is being answered or an
//   update, a store copy or a restore has closed the intake. The launcher bounds how often.
//
// The data folder's own disk leaving is the launcher's to see: every database this process holds open is dead from that moment.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Clock, Context, DateTime, Effect, Layer, Option, Schema } from "effect"
import { HttpRouter, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import { constants } from "node:fs"
import * as fs from "node:fs/promises"
import { join } from "node:path"
import { BlobStore } from "./BlobStore.ts"
import * as DataDir from "./DataDir.ts"
import { bind, freeBytes, reserveBytes } from "./Intake.ts"
import { storeErrorIn } from "./LakeStoreError.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { AfterOutage } from "./Pipeline.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { findService, type ServiceName } from "./ServiceControl.ts"
import { beginAgain, connections, mayBeginAgain } from "./Shutdown.ts"
import { attempt } from "./Unreadable.ts"
import { updatePaused } from "./UpdatePause.ts"
import { CurrentWorkspace } from "./Workspace.ts"

export type Role = "data" | "originals"
/** `missing`: nothing is at the path. `another`: a folder is there and is not the library's. `closed`: the app may not write there. */
export type Reason = "missing" | "another" | "closed" | "full" | "silent" | "unreadable"
export interface Trouble {
  readonly role: Role
  readonly reason: Reason
  /** The disk's name as the Finder shows it; null for a folder of the Mac's own disk. */
  readonly disk: string | null
  readonly freeBytes: number | null
  readonly since: string
}
type Found = { readonly reason: Reason; readonly freeBytes: number | null }

const diskOf = (path: string) => {
  const [, volumes, name] = path.split("/")
  return volumes === "Volumes" && name ? name : null
}

const reasonOf = (code: string | null): Reason => {
  switch (code) {
    case "ENOENT": case "ENOTDIR": return "missing"
    case "STORAGE_MISMATCH": return "another"
    case "EACCES": case "EPERM": case "EROFS": return "closed"
    case "ENOSPC": case "EDQUOT": return "full"
    default: return "unreadable"
  }
}

/** Too little room to go on: what is below it is kept free for the databases (Intake.ts, `reserveBytes`). */
const full = (path: string) => attempt(async (): Promise<Found | undefined> => {
  const free = await freeBytes(path)
  return free !== undefined && free < reserveBytes() ? { reason: "full", freeBytes: free } : undefined
})

const writable = (path: string, folder: boolean) => fs.access(path, constants.R_OK | constants.W_OK | (folder ? constants.X_OK : 0))

/** What is wrong with the data folder: the app must write in it, to its history and to its copy of the Lake. */
export const dataTrouble = (dataDir: string) => attempt(async () => {
  await writable(dataDir, true)
  await writable(join(dataDir, "lake"), true)
  await writable(join(dataDir, "sync.sqlite"), false)
}).pipe(
  Effect.andThen(full(dataDir)),
  Effect.catch((error) => Effect.succeed<Found | undefined>({ reason: reasonOf(error.code), freeBytes: null }))
)

// A result code of SQLite that a disk gives, not the data: no permission, read-only, input or output failed, full, cannot be opened.
const ofTheDisk = new Set([3, 8, 10, 13, 14])

// Whether the disk of a folder left since the last question, though it may be back: a handle on the folder dies with its disk. macOS opens one
// "for events only" (O_EVTONLY), which keeps no disk from being ejected; elsewhere only the looks at the path tell.
const eventsOnly = process.platform === "darwin" ? 0x8000 : undefined
const departures = (path: string) => {
  let handle: fs.FileHandle | undefined
  return {
    left: attempt(async () => {
      const left = handle !== undefined && await handle.stat().then(() => false, () => true)
      if (left) {
        await handle?.close().catch(() => undefined)
        handle = undefined
      }
      if (eventsOnly !== undefined) handle ??= await fs.open(path, eventsOnly).catch(() => undefined)
      return left
    }).pipe(Effect.orElseSucceed(() => false)),
    close: Effect.promise(async () => { await handle?.close().catch(() => undefined) })
  }
}

const Owed = Schema.fromJsonString(Schema.Struct({ since: Schema.Finite }))

export interface Options {
  readonly lookMs: number
  /** A look that has no answer by then: the disk is silent. No second look is begun beside it. */
  readonly silentMs: number
  /** Ends this server so that its launcher starts another. */
  readonly begin: () => void
}

const settings = (env: NodeJS.ProcessEnv): Options => {
  const seconds = Number(env["KWIZ_STORE_LOOK_S"])
  return { lookMs: Number.isFinite(seconds) && seconds > 0 ? seconds * 1000 : 10_000, silentMs: 10_000, begin: beginAgain }
}

export class StorageWatch extends Context.Service<StorageWatch, {
  /** What is wrong now, and whether the app must be started again: by itself, or by a person where no launcher does it. */
  readonly now: () => { readonly troubles: ReadonlyArray<Trouble>; readonly restart: "by_itself" | "needed" | null }
}>()("knowledge-os/server/StorageWatch") {
  static readonly layer = (given?: Partial<Options>) => Layer.effect(StorageWatch, Effect.gen(function*() {
    const blobs = yield* BlobStore
    const lake = yield* LakeStore
    const goOn = yield* AfterOutage
    const dataDir = yield* DataDir.ensured
    const workspace = yield* CurrentWorkspace
    const options = { ...settings(process.env), ...given }
    const operationId = randomUUID()
    const trace = (block: string, facts: Record<string, string | number | boolean | undefined>, importance = 9) =>
      pipelineTrace("StorageWatch", block, { operation_id: operationId, workspace: workspace.id, ...facts }, importance)

    const troubles = new Map<Role, Trouble>()
    // The last look that found nothing wrong began then: whatever ended after it can have ended for the disk's sake.
    const wellAt = new Map<Role, number>()
    let restart: "by_itself" | "needed" | null = null

    // From when on the pipeline is still to be asked. It outlives this process, which may be about to end: the pipeline cannot be asked
    // before its worker runs. A protected workspace holds no file its inventory does not name.
    const owedFile = workspace.checkInput ? undefined : join(dataDir, "operations", "storage-outage.json")
    let owed = owedFile === undefined ? undefined : yield* attempt(() => fs.readFile(owedFile, "utf8")).pipe(
      Effect.flatMap(Schema.decodeUnknownEffect(Owed)),
      Effect.map((read): number | undefined => read.since),
      Effect.orElseSucceed(() => undefined)
    )
    const keepOwed = Effect.suspend(() => owedFile === undefined ? Effect.void : attempt(async () => {
      if (owed === undefined) return await fs.rm(owedFile, { force: true })
      await fs.mkdir(join(dataDir, "operations"), { recursive: true })
      await fs.writeFile(owedFile, JSON.stringify({ since: owed }))
    }).pipe(Effect.ignore))
    const owe = (since: number) => {
      if (owed !== undefined && owed <= since) return Effect.void
      owed = since
      return keepOwed
    }

    const refusal = <E extends { readonly code: string | null }>(asked: Effect.Effect<unknown, E>) =>
      asked.pipe(Effect.as(undefined), Effect.catch((error) => Effect.succeed<string | null>(error.code)))
    // The folders themselves, whatever number their disk has now, and the number this process opened its databases under. A folder that is
    // the same one under another number came back: what is open in it stays dead, and only a new server reads it.
    const sameData = yield* bind([dataDir], false, true)
    const openData = yield* bind([dataDir], false)
    const sameOriginals = yield* bind([blobs.directory], false, true)
    let cameBack = false
    // The originals' disk left and was back before a look saw it: what ended meanwhile is owed all the same.
    let leftForAMoment = false
    const ofData = departures(dataDir)
    const ofOriginals = departures(blobs.directory)
    yield* Effect.addFinalizer(() => Effect.andThen(ofData.close, ofOriginals.close))

    const data = Effect.gen(function*() {
      if (yield* ofData.left) cameBack = true   // every handle on it is dead from now on, whatever number it comes back under
      const refused = yield* refusal(sameData)
      if (refused !== undefined) return { reason: reasonOf(refused), freeBytes: null }
      cameBack ||= (yield* refusal(openData)) !== undefined
      return yield* dataTrouble(dataDir)
    })

    const originals = Effect.gen(function*() {
      leftForAMoment = (yield* ofOriginals.left) || leftForAMoment
      const refused = yield* refusal(sameOriginals)
      if (refused !== undefined) return { reason: reasonOf(refused), freeBytes: null }
      // The guard asks for the data folder too, and that one has a look of its own.
      if (!cameBack && (troubles.get("data")?.reason ?? "full") === "full") {
        const denied = yield* refusal(blobs.guard)
        // A protected workspace holds the number of its originals' disk as well.
        if (denied === "STORAGE_MISMATCH" && workspace.checkInput) cameBack = true
        else if (denied !== undefined) return { reason: reasonOf(denied), freeBytes: null }
      }
      return yield* full(blobs.directory).pipe(Effect.orElseSucceed(() => undefined))
    })

    const look = Effect.fnUntraced(function*(role: Role, path: string, find: Effect.Effect<Found | undefined>) {
      const began = yield* Clock.currentTimeMillis
      const told = (found: Found | undefined) => Effect.sync(() => {
        const before = troubles.get(role)
        if (found === undefined) {
          wellAt.set(role, began)
          if (before === undefined) return
          troubles.delete(role)
          trace("STORAGE_RETURNED", { role, reason: before.reason, after_s: Math.round((began - Date.parse(before.since)) / 1000) })
          return
        }
        const since = before?.since ?? DateTime.formatIso(DateTime.makeUnsafe(began))
        troubles.set(role, { role, reason: found.reason, disk: diskOf(path), freeBytes: found.freeBytes, since })
        if (before?.reason !== found.reason) trace("STORAGE_TROUBLE", { role, reason: found.reason, free_bytes: found.freeBytes ?? undefined }, 10)
      })
      yield* Effect.raceFirst(
        find,
        Effect.sleep(options.silentMs).pipe(Effect.andThen(told({ reason: "silent", freeBytes: null })), Effect.andThen(Effect.never))
      ).pipe(Effect.flatMap(told))
    })

    const services: ReadonlyArray<ServiceName> = ["pipeline", "search", "graph"]
    // A service that failed to start again and again without its disk was stopped for a person to resume: it is started once now.
    const resume = (since: number) => Effect.sync(() => {
      for (const name of services) {
        const service = findService(workspace.id, name)
        const stopped = service?.stopped()
        if (stopped && Date.parse(stopped.at) >= since && service!.resume()) trace("SERVICE_RESUMED", { service: name, reason: "storage_returned" })
      }
    })

    let lakeStoppedSeen = false
    let forTheDisk = false
    const stoppedForTheDisk = Effect.fnUntraced(function*() {
      if (cameBack) return true
      if (!lake.isStopped()) return false
      if (!lakeStoppedSeen) {
        lakeStoppedSeen = true
        const why = yield* lake.stopped.pipe(Effect.timeoutOption(1000))
        const code = Option.isSome(why) ? storeErrorIn(why.value)?.code : undefined
        forTheDisk = typeof code === "number" && ofTheDisk.has(code & 0xff)
      }
      return forTheDisk ||= troubles.has("data")
    })

    const step = Effect.gen(function*() {
      const hadTrouble = troubles.size > 0
      const since = Math.min(...wellAt.values(), yield* Clock.currentTimeMillis)
      yield* look("data", dataDir, data)
      yield* look("originals", blobs.directory, originals)
      if (troubles.size > 0) {
        if (!hadTrouble) yield* owe(since)
      } else if (hadTrouble || leftForAMoment) {
        if (!hadTrouble) trace("STORAGE_RETURNED", { role: "originals", reason: "missing", after_s: 0 })
        owed = Math.min(owed ?? since, since)
        yield* keepOwed   // a full disk did not take it before
        yield* resume(owed)
      }
      leftForAMoment = false
      if (!(yield* stoppedForTheDisk())) return
      restart = mayBeginAgain() ? "by_itself" : "needed"
      yield* owe(since)
      if (restart === "needed" || [...troubles].some(([role, trouble]) => role === "data" || trouble.reason !== "full") || updatePaused() || connections().writes() > 0) return
      yield* keepOwed
      trace("RESTART_ASKED", { reason: cameBack ? "disk_came_back" : "lake_stopped" }, 10)
      options.begin()
      return yield* Effect.never
    })
    yield* step.pipe(Effect.andThen(Effect.sleep(options.lookMs)), Effect.forever, Effect.forkScoped)

    // Beside the looks: the pipeline may take long to answer for a large library. One that cannot be asked yet is asked less and less often.
    const soon = Math.min(options.lookMs, 2000)
    let pause = soon
    const pay = Effect.gen(function*() {
      const since = owed
      if (since === undefined || troubles.size > 0 || restart !== null || updatePaused()) return
      const asked = yield* goOn(since)
      pause = asked ? soon : Math.min(pause * 2, 60_000)
      if (!asked || owed !== since || troubles.size > 0) return
      owed = undefined
      yield* keepOwed
    })
    yield* pay.pipe(Effect.andThen(Effect.suspend(() => Effect.sleep(pause))), Effect.forever, Effect.forkScoped)

    return StorageWatch.of({ now: () => ({ troubles: [...troubles.values()], restart }) })
  }))
}

export const StorageRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const watch = yield* StorageWatch
  yield* router.add("GET", "/configuration/storage", Effect.sync(() =>
    HttpServerResponse.jsonUnsafe(watch.now(), { headers: { "cache-control": "no-store" } })))
})).pipe(Layer.provide(LocalOnly.layer))
