// The page's one store of processing answers (SPEC-050, "Web: the column \"Processing\""). A cell
// of the "Processing" column or the "Note" panel registers its version, `{ fileId, contentId }`,
// while it is drawn; the store asks the server about every registered version that isn't terminal
// yet in one `POST /processing`, as `files.ts` fetches, from the page's own origin. It lives until
// the page reloads, because no page gives a place for a provider.
//
// Cadence: a request 100 ms after the registered set gains a version; then (never closer than 1 s after the last request started) every 2 s while a
// version is in a progress state and the pipeline is ready, and every 10 s while one is not handed
// over or unavailable or the pipeline isn't ready. Terminal versions (a final answer) never set that
// cadence. They are asked again on one page-wide sweep (SPEC-050, amendment of 2026-12-15): due 30 s after the
// start of the last request that carried the sweep (or after the first terminal answer), and when the document becomes visible; the
// next request then carries every registered terminal version as well, or a request is sent for the sweep alone when none other
// is due. So a version described again elsewhere (another tab, an agent) reaches this page within about 30 s. Nothing is sent
// while the document is hidden. An answer a sweep brings replaces a terminal one only when it is final itself, is the service's own progress
// (converting, enriching, queued by the pipeline or waiting to be enriched again), or says the file is not watched; a recheck, a new
// registration and an ask after "Enrich again" are not held to that. Any
// other (the pipeline starting, not handed over, queued by the host) leaves it on screen and on the sweep. A failed request
// shows the versions that aren't terminal as "Can't tell now" and is retried after 10 s; one that carried only terminal
// versions marks no cell and is retried at the next sweep. A request that hasn't answered in 10 s is a failed one.
//
// `createProcessingStore` takes its `fetch`, timers and the document's visibility, so tests run on
// fake timers with no network. `processingStore` is the page's instance and `useSeen` its Solid
// reading.
import { browserFetch } from "./replica.ts"
import { Option, Schema } from "effect"
import { type Accessor, createSignal } from "solid-js"
import { api } from "./workspace.ts"
import {
  type Availability,
  AvailabilityAnswer,
  isFinal,
  isProgress,
  type Processing,
  ProcessingAnswer,
  type Seen
} from "./processingWords.ts"

export interface VersionKey {
  readonly fileId: string
  readonly contentId: string
  // The name the hand-off rule goes by: a placed file's path, an upload's object name ("" for
  // none). The kind of a version rests on it, so a changed name is a new key (SPEC-051, U2a).
  readonly name: string
}

// The name the rule goes by: the path of a placed file. An upload (a file with no folder) goes by
// the name recorded at upload on the server, which the browser never sends, so it registers ""
// and a rename of it asks nothing (SPEC-051, U2a).
export const ruleNameOf = (folderId: string | null, path: string | null): string =>
  folderId === null ? "" : path ?? ""

export interface ProcessingDeps {
  readonly fetch: (input: string, init: RequestInit) => Promise<Response>
  readonly setTimeout: (callback: () => void, ms: number) => unknown
  readonly clearTimeout: (handle: unknown) => void
  // The time in milliseconds, for the floor between two starts; the clock by default.
  readonly now?: () => number
  readonly hidden: () => boolean
  // Calls back when the document becomes visible; answers how to stop.
  readonly onVisible: (callback: () => void) => () => void
}

// The server's limit for one request; a larger set is split.
export const maxVersionsPerRequest = 200
export const batchDelay = 100
// The starts of two requests of a tab are at least this far apart.
export const startFloor = 1000
export const progressEvery = 2000
export const slowEvery = 10_000
// A request that hasn't answered by then has failed.
export const requestLimit = 10_000
// A sweep of the terminal versions is due this long after the start of the last request that carried or answered one.
export const sweepEvery = 30_000
// How many answers a version asked to be enriched again is asked about while its answer stays final.
export const forcedAsks = 5

const keyOf = (version: VersionKey): string => JSON.stringify([version.fileId, version.contentId, version.name])
// The version apart from its name, to show the old answer until the new key's first one comes.
const versionOf = (version: VersionKey): string => JSON.stringify([version.fileId, version.contentId])

// After a rename or a note for the same bytes, recheck a final "Not supported" at most twice more.
export const recheckAfter = [2000, 10_000] as const

// Whether an answer may replace a version's terminal one (SPEC-050, amendment of 2026-12-15): it is final itself, the service's own
// progress, or the host's stable knowledge that the file left its watched folder. Any other leaves the terminal answer.
const mayReplaceTerminal = (answer: Processing): boolean =>
  answer.final || answer.state === "converting" || answer.state === "enriching" || answer.state === "not_watched" ||
  (answer.state === "queued" &&
    (answer.why === "pipeline_intake" || answer.why === "pipeline_queue" || answer.why === "enrich_again_waiting"))

// A terminal note can stay on screen across an outage. Its count is no longer a fresh observation.
const withoutAttempts = ({ descriptionAttempts: _, ...rest }: Processing): Processing => rest

// The body of the server's answer; an answer that doesn't decode is a failed request.
const Answer = Schema.Struct({
  pipeline: AvailabilityAnswer,
  versions: Schema.Array(ProcessingAnswer)
})
const decodeAnswer = Schema.decodeUnknownOption(Answer)

export const createProcessingStore = (deps: ProcessingDeps, onChange: () => void = () => {}) => {
  const registered = new Map<string, { readonly version: VersionKey; count: number }>()
  const answers = new Map<string, Processing>()
  // The latest answer of a version under any name: shown while a renamed key has none.
  const lastOfVersion = new Map<string, Processing>()
  const contentWithNote = new Set<string>()
  const checkedAgainstNote = new Set<string>()
  // Keys whose "Not supported" might be stale, and when to ask for them again.
  const suspect = new Map<string, { checks: number; due: number }>()
  // Versions asked to be enriched again (SPEC-114): asked about at once and at the progress cadence, though their answer is final, until an
  // answer says they are not or `forcedAsks` answers came; and who waits for the next answer of each.
  const forced = new Map<string, number>()
  const waiting = new Map<string, Array<() => void>>()
  let pipeline: Availability | undefined
  let failed = false
  let inFlight = false
  // A version was registered (or the document shown) and hasn't been asked about since.
  let wanted = false
  let lastStart = Number.NEGATIVE_INFINITY
  // The sweep of terminal versions: the start of the last request that carried it (or of the first terminal answer), and whether it is
  // owed at once: the document became visible, or the last request could not carry every terminal version.
  let sweepStart: number | undefined
  let sweepOwed = false
  // The terminal versions of the running sweep that no request has carried yet (a sweep above the limit takes several requests).
  let sweepRest: Set<string> | undefined
  // When each version was last named in a request, so a set above the limit is asked in turns.
  const askedAt = new Map<string, number>()
  let sent = 0
  const now = deps.now ?? (() => Date.now())
  let timer: unknown
  let started = false

  const checkAgainstNote = (version: VersionKey): void => {
    const key = keyOf(version)
    const answer = answers.get(key)
    if (answer?.state !== "not_supported" || answer.why !== "unsupported_source" || !answer.final ||
        !contentWithNote.has(version.contentId) || checkedAgainstNote.has(key)) {
      return
    }
    checkedAgainstNote.add(key)
    suspect.set(key, { checks: 0, due: now() })
  }

  const pending = (): ReadonlyArray<VersionKey> => {
    const found: Array<VersionKey> = []
    for (const [key, entry] of registered) {
      const answer = answers.get(key)
      const check = suspect.get(key)
      if (answer === undefined || !isFinal(answer) || forced.has(key) || (check !== undefined && check.due <= now())) {
        found.push(entry.version)
      }
    }
    return found
  }

  // The registered versions whose answer is terminal and that no other rule asks about: what the sweep carries.
  const terminals = (): ReadonlyArray<VersionKey> => {
    const found: Array<VersionKey> = []
    for (const [key, entry] of registered) {
      const answer = answers.get(key)
      if (answer !== undefined && isFinal(answer) && !forced.has(key) && !(suspect.get(key)?.due !== undefined && suspect.get(key)!.due <= now())) {
        found.push(entry.version)
      }
    }
    return found
  }

  const sweepDue = (): boolean => sweepOwed || sweepStart === undefined || now() >= sweepStart + sweepEvery

  // How long until the sweep alone is due, or undefined when no terminal version is registered.
  const sweepDelay = (): number | undefined =>
    terminals().length === 0 ? undefined : sweepOwed || sweepStart === undefined ? 0 : Math.max(0, sweepStart + sweepEvery - now())

  // How long until the next re-check of a renamed key is due, or undefined when none waits.
  const suspectDelay = (): number | undefined => {
    let soonest: number | undefined
    for (const [key, check] of suspect) {
      if (!registered.has(key) || !Number.isFinite(check.due)) continue
      const delay = Math.max(0, check.due - now())
      if (soonest === undefined || delay < soonest) soonest = delay
    }
    return soonest
  }

  const stopTimer = () => {
    if (timer !== undefined) deps.clearTimeout(timer)
    timer = undefined
  }

  const kick = (delay: number) => {
    stopTimer()
    timer = deps.setTimeout(() => {
      timer = undefined
      void run()
    }, delay)
  }

  // How long until the next request, or undefined when none is due. 2 s while the pipeline is
  // starting (the server answers from memory) or while a version is in progress on a ready
  // pipeline; 10 s while it is down or stopping, after a failed request, and otherwise.
  const cadence = (): number | undefined => {
    const open = pending()
    if (open.length === 0) return undefined
    if (failed) return slowEvery
    if (pipeline?.state === "starting") return progressEvery
    if (open.some((version) => forced.has(keyOf(version)))) return progressEvery
    const seen = open.map((version) => answers.get(keyOf(version)))
    const ready = pipeline?.state === "ready"
    return ready && seen.some((answer) => answer !== undefined && isProgress(answer.state)) ? progressEvery : slowEvery
  }

  const nextDelay = (): number | undefined => {
    const slow = cadence()
    const check = suspectDelay()
    // The sweep alone is due only when no other request is: otherwise it rides on that one.
    if (failed && check !== undefined) return slowEvery
    if (slow === undefined) {
      // A pending recheck never delays a sweep that is due.
      const sweep = sweepDelay()
      return check === undefined ? sweep : sweep === undefined ? check : Math.min(check, sweep)
    }
    return check === undefined ? slow : Math.min(slow, check)
  }

  // An ask for newer registrations: 100 ms after they arrive, and not before the floor since the
  // last start; after a request in flight ends it is asked as soon as the floor allows.
  const askSoon = (delay: number) => {
    wanted = true
    if (inFlight || deps.hidden()) return
    kick(Math.max(delay, lastStart + startFloor - now(), 0))
  }

  const settle = () => {
    if (wanted) {
      askSoon(0)
      return
    }
    const delay = nextDelay()
    if (delay === undefined) stopTimer()
    else if (!deps.hidden()) kick(Math.max(delay, lastStart + startFloor - now()))
  }

  // One request, with a limit: a request that doesn't answer in `requestLimit` is a failed one,
  // and what it brings later is ignored.
  const askOnce = async (
    versions: ReadonlyArray<VersionKey>,
    started: number,
    countable: ReadonlySet<string>,
    swept: ReadonlySet<string>
  ): Promise<boolean> => {
    let abandoned = false
    // Only those who were waiting when this request started get its answer: a recheck made while it was in flight gets the next one.
    const waitersAtStart = new Map(versions.map((version) => [keyOf(version), [...(waiting.get(keyOf(version)) ?? [])]] as const))
    const controller = new AbortController()
    let limit: unknown
    const timedOut = new Promise<false>((resolve) => {
      limit = deps.setTimeout(() => {
        abandoned = true
        controller.abort()
        resolve(false)
      }, requestLimit)
    })
    const answered = (async (): Promise<boolean> => {
      try {
        const response = await deps.fetch("/processing", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ versions: versions.map(({ fileId, contentId }) => ({ fileId, contentId })) }),
          signal: controller.signal
        })
        if (!response.ok) return false
        const decoded = decodeAnswer(await response.json())
        if (Option.isNone(decoded)) return false
        const { pipeline: availability, versions: parsed } = decoded.value
        if (parsed.length !== versions.length || parsed.some((each, index) => each.contentId !== versions[index]!.contentId)) {
          return false
        }
        if (abandoned) return false
        pipeline = availability
        const noted = new Set<string>()
        versions.forEach((version, index) => {
          const key = keyOf(version)
          const previous = answers.get(key)
          // An answer a sweep brings keeps the terminal one unless it may replace it; the pipeline's availability is taken either way.
          // A recheck, a new registration and an ask after "Enrich again" are not held to that.
          const answer = previous !== undefined && isFinal(previous) && swept.has(key) && !mayReplaceTerminal(parsed[index]!)
            ? withoutAttempts(previous)
            : parsed[index]!
          // The first terminal answer of the store starts the sweep clock; later ones do not move it.
          if (sweepStart === undefined && isFinal(answer)) sweepStart = started
          // A sweep's answer that is no longer a final "Not supported" leaves no recheck armed for it.
          if (swept.has(key) && !(answer.final && answer.state === "not_supported")) suspect.delete(key)
          answers.set(key, answer)
          lastOfVersion.set(versionOf(version), answer)
          const asks = forced.get(key)
          if (asks !== undefined) {
            if (!answer.final || asks + 1 >= forcedAsks) forced.delete(key)
            else forced.set(key, asks + 1)
          }
          if (answer.note && !contentWithNote.has(version.contentId)) {
            contentWithNote.add(version.contentId)
            noted.add(version.contentId)
          }
          // A final "Not supported" may belong to the old name or to the old item kind.
          // A recheck counts only when it was due when the request started, not for a sweep that happened to carry the key.
          const check = countable.has(key) ? suspect.get(key) : undefined
          if (check !== undefined) {
            if (answer.final && answer.state === "not_supported" && check.checks < recheckAfter.length) {
              suspect.set(key, { checks: check.checks + 1, due: now() + recheckAfter[check.checks]! })
            } else {
              suspect.delete(key)
            }
          }
        })
        // The successful sibling only tells us the old answer may be stale. Ask about each file
        // again so the host still decides whether this version was handed over.
        for (const version of versions) checkAgainstNote(version)
        if (noted.size > 0) {
          for (const { version } of registered.values()) {
            if (noted.has(version.contentId)) checkAgainstNote(version)
          }
        }
        return true
      } catch {
        return false
      }
    })()
    const ok = await Promise.race([answered, timedOut])
    deps.clearTimeout(limit)
    if (!ok) {
      for (const version of versions) {
        const key = keyOf(version)
        const previous = answers.get(key)
        if (previous?.descriptionAttempts !== undefined) answers.set(key, withoutAttempts(previous))
        const latest = lastOfVersion.get(versionOf(version))
        if (latest?.descriptionAttempts !== undefined) lastOfVersion.set(versionOf(version), withoutAttempts(latest))
      }
    }
    // Whoever waits for the next answer of these versions has it, or knows the request failed.
    for (const [key, done] of waitersAtStart) {
      const rest = (waiting.get(key) ?? []).filter((each) => !done.includes(each))
      if (rest.length === 0) waiting.delete(key)
      else waiting.set(key, rest)
      for (const each of done) each()
    }
    return ok
  }

  const run = async (): Promise<void> => {
    if (deps.hidden()) return
    if (inFlight) {
      wanted = true
      return
    }
    // Ask registered open versions or those due for a recheck, and the terminal ones when the sweep is due.
    const open = pending()
    wanted = false
    const terminalList = terminals()
    const sweeping = terminalList.length > 0 && sweepDue()
    if (!sweeping) {
      sweepRest = undefined
      sweepOwed = false
    } else if (sweepRest === undefined) sweepRest = new Set(terminalList.map(keyOf))
    const toSweep = sweeping ? terminalList.filter((version) => sweepRest!.has(keyOf(version))) : []
    if (sweeping && toSweep.length === 0) {
      // Everything the sweep still owed has left: it is done.
      sweepRest = undefined
      sweepOwed = false
      sweepStart = now()
    }
    if (open.length === 0 && toSweep.length === 0) {
      settle()
      return
    }
    // The rest of a set above the limit is asked by the next request, a floor later: the open versions go first, then the
    // terminal ones asked longest ago.
    const byAge = (list: ReadonlyArray<VersionKey>) => [...list].sort((a, b) => (askedAt.get(keyOf(a)) ?? -1) - (askedAt.get(keyOf(b)) ?? -1))
    const carried = [...byAge(open), ...byAge(toSweep)]
    const chunk = carried.slice(0, maxVersionsPerRequest)
    const countable = new Set(chunk.filter((version) => {
      const key = keyOf(version)
      const check = suspect.get(key)
      return answers.get(key) === undefined || (check !== undefined && check.due <= now())
    }).map(keyOf))
    const openKeys = new Set(open.map(keyOf))
    const swept = new Set(chunk.filter((version) => !openKeys.has(keyOf(version))).map(keyOf))
    const carriedOpen = chunk.some((version) => openKeys.has(keyOf(version)))
    sent++
    for (const version of chunk) askedAt.set(keyOf(version), sent)
    if (carried.length > chunk.length) wanted = true
    inFlight = true
    lastStart = now()
    // The sweep clock restarts once every terminal version was carried; until then the rest is owed to the next request.
    if (toSweep.length > 0) {
      for (const key of swept) sweepRest!.delete(key)
      const carriedAll = toSweep.every((version) => !sweepRest!.has(keyOf(version)))
      sweepOwed = !carriedAll
      if (carriedAll) {
        sweepRest = undefined
        sweepStart = lastStart
      }
    }
    const ok = await askOnce(chunk, lastStart, countable, swept)
    inFlight = false
    // A request that carried only terminal versions marks no cell when it fails: that waits for the next sweep. One that
    // succeeds ends the failed state whatever it carried.
    if (carriedOpen || ok) failed = !ok
    onChange()
    settle()
  }

  const start = () => {
    if (started) return
    started = true
    deps.onVisible(() => {
      // Shown again: the sweep is due at once.
      sweepOwed = true
      if (pending().length > 0 || terminals().length > 0) askSoon(0)
      else settle()
    })
  }

  // A drawn cell or panel takes its version while it is there; the answer says how to leave. The
  // same version taken twice is asked once, and stays asked until both have left.
  const register = (version: VersionKey): () => void => {
    start()
    const key = keyOf(version)
    const entry = registered.get(key)
    if (entry === undefined) {
      registered.set(key, { version, count: 1 })
      // The same version under another name has an answer: this key is a rename's.
      if (!answers.has(key) && lastOfVersion.has(versionOf(version))) {
        suspect.set(key, { checks: 0, due: Number.POSITIVE_INFINITY })
      }
    } else entry.count++
    const answered = answers.get(key)
    checkAgainstNote(version)
    if (answered === undefined || !isFinal(answered) || suspect.has(key)) {
      // Joins an ask already armed; a stream of registrations doesn't push it back.
      if (!wanted || timer === undefined) askSoon(batchDelay)
    }
    // A terminal version registered while nothing is armed (after the last cell left, or a re-run effect) still joins the sweep.
    if (timer === undefined && !inFlight && !deps.hidden()) settle()
    let left = false
    return () => {
      if (left) return
      left = true
      const current = registered.get(key)
      if (current === undefined) return
      current.count--
      if (current.count <= 0) registered.delete(key)
      if (nextDelay() === undefined && !wanted) stopTimer()
    }
  }

  // The person asked for the version to be enriched again and the server took the request: ask about it at once, and then as for any version in
  // progress. Settles when the next answer for it has arrived, or the request for it failed.
  const recheck = (version: VersionKey): Promise<void> => {
    start()
    const key = keyOf(version)
    forced.set(key, 0)
    const next = new Promise<void>((resolve) => {
      const list = waiting.get(key) ?? []
      list.push(resolve)
      waiting.set(key, list)
    })
    // Not before the floor since the last start, as every ask.
    if (registered.has(key)) askSoon(0)
    else {
      // Nobody draws it now: nothing will ask, so nothing is awaited.
      forced.delete(key)
      waiting.delete(key)
      return Promise.resolve()
    }
    return next
  }

  const seen = (version: VersionKey): Seen => ({
    processing: answers.get(keyOf(version)) ?? lastOfVersion.get(versionOf(version)),
    pipeline,
    failed
  })

  return { register, seen, recheck, registeredCount: () => registered.size }
}

export type ProcessingStore = ReturnType<typeof createProcessingStore>

const [tick, setTick] = createSignal(0)

// The page's own clock and visibility, which the note source (src/noteSource.ts) shares.
export const pageClock = {
  setTimeout: (callback: () => void, ms: number): unknown => globalThis.setTimeout(callback, ms),
  clearTimeout: (handle: unknown): void => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
  hidden: (): boolean => document.hidden,
  onVisible: (callback: () => void): () => void => {
    const listener = () => {
      if (!document.hidden) callback()
    }
    document.addEventListener("visibilitychange", listener)
    return () => document.removeEventListener("visibilitychange", listener)
  }
}

let page: ProcessingStore | undefined

// The page's own store, made when first used.
export const processingStore = (): ProcessingStore => {
  page ??= createProcessingStore({
    fetch: (input, init) => browserFetch(api(input), init),
    ...pageClock
  }, () => setTick((n) => n + 1))
  return page
}

// What the store knows about a version, as a reading a component tracks.
export const useSeen = (version: () => VersionKey): Accessor<Seen> => () => {
  tick()
  return processingStore().seen(version())
}
