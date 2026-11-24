// The page's one store of processing answers (SPEC-050, "Web: the column \"Processing\""). A cell
// of the "Processing" column or the "Note" panel registers its version, `{ fileId, contentId }`,
// while it is drawn; the store asks the server about every registered version that isn't terminal
// yet in one `POST /processing`, as `files.ts` fetches, from the page's own origin. It lives until
// the page reloads, because no page gives a place for a provider.
//
// Cadence: a request 100 ms after the registered set gains a version; then (never closer than 1 s after the last request started) every 2 s while a
// version is in a progress state and the pipeline is ready, every 10 s while one is not handed
// over or unavailable or the pipeline isn't ready, and not at all when every registered version
// is terminal or the document is hidden. A terminal answer is that version's fact: it is kept and
// never asked again. A failed request keeps the answers, shows the versions that aren't terminal
// as "Can't tell now" and is retried after 10 s. A request that hasn't answered in 10 s is a failed one.
//
// `createProcessingStore` takes its `fetch`, timers and the document's visibility, so tests run on
// fake timers with no network. `processingStore` is the page's instance and `useSeen` its Solid
// reading.
import { Option, Schema } from "effect"
import { type Accessor, createSignal } from "solid-js"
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
}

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

const keyOf = (version: VersionKey): string => `${version.fileId} ${version.contentId}`

// The body of the server's answer; an answer that doesn't decode is a failed request.
const Answer = Schema.Struct({
  pipeline: AvailabilityAnswer,
  versions: Schema.Array(ProcessingAnswer)
})
const decodeAnswer = Schema.decodeUnknownOption(Answer)

export const createProcessingStore = (deps: ProcessingDeps, onChange: () => void = () => {}) => {
  const registered = new Map<string, { readonly version: VersionKey; count: number }>()
  const answers = new Map<string, Processing>()
  let pipeline: Availability | undefined
  let failed = false
  let inFlight = false
  // A version was registered (or the document shown) and hasn't been asked about since.
  let wanted = false
  let lastStart = Number.NEGATIVE_INFINITY
  // When each version was last named in a request, so a set above the limit is asked in turns.
  const askedAt = new Map<string, number>()
  let sent = 0
  const now = deps.now ?? (() => Date.now())
  let timer: unknown
  let started = false

  const pending = (): ReadonlyArray<VersionKey> => {
    const found: Array<VersionKey> = []
    for (const [key, entry] of registered) {
      const answer = answers.get(key)
      if (answer === undefined || !isFinal(answer)) found.push(entry.version)
    }
    return found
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
  const nextDelay = (): number | undefined => {
    const open = pending()
    if (open.length === 0) return undefined
    if (failed) return slowEvery
    if (pipeline?.state === "starting") return progressEvery
    const seen = open.map((version) => answers.get(keyOf(version)))
    const ready = pipeline?.state === "ready"
    return ready && seen.some((answer) => answer !== undefined && isProgress(answer.state)) ? progressEvery : slowEvery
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
    else if (!deps.hidden()) kick(delay)
  }

  // One request, with a limit: a request that doesn't answer in `requestLimit` is a failed one,
  // and what it brings later is ignored.
  const askOnce = async (versions: ReadonlyArray<VersionKey>): Promise<boolean> => {
    let abandoned = false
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
        versions.forEach((version, index) => {
          answers.set(keyOf(version), parsed[index]!)
        })
        return true
      } catch {
        return false
      }
    })()
    const ok = await Promise.race([answered, timedOut])
    deps.clearTimeout(limit)
    return ok
  }

  const run = async (): Promise<void> => {
    if (deps.hidden()) return
    if (inFlight) {
      wanted = true
      return
    }
    // Only what is registered and not terminal now; a row that has left is not named.
    const open = pending()
    wanted = false
    if (open.length === 0) {
      settle()
      return
    }
    // The rest of a set above the limit is asked by the next request, a floor later.
    const chunk = [...open]
      .sort((a, b) => (askedAt.get(keyOf(a)) ?? -1) - (askedAt.get(keyOf(b)) ?? -1))
      .slice(0, maxVersionsPerRequest)
    sent++
    for (const version of chunk) askedAt.set(keyOf(version), sent)
    if (open.length > chunk.length) wanted = true
    inFlight = true
    lastStart = now()
    const ok = await askOnce(chunk)
    inFlight = false
    failed = !ok
    onChange()
    settle()
  }

  const start = () => {
    if (started) return
    started = true
    deps.onVisible(() => {
      if (pending().length > 0) askSoon(0)
    })
  }

  // A drawn cell or panel takes its version while it is there; the answer says how to leave. The
  // same version taken twice is asked once, and stays asked until both have left.
  const register = (version: VersionKey): () => void => {
    start()
    const key = keyOf(version)
    const entry = registered.get(key)
    if (entry === undefined) registered.set(key, { version, count: 1 })
    else entry.count++
    const answered = answers.get(key)
    if (answered === undefined || !isFinal(answered)) {
      // Joins an ask already armed; a stream of registrations doesn't push it back.
      if (!wanted || timer === undefined) askSoon(batchDelay)
    }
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

  const seen = (version: VersionKey): Seen => ({
    processing: answers.get(keyOf(version)),
    pipeline,
    failed
  })

  return { register, seen, registeredCount: () => registered.size }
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
    fetch: (input, init) => fetch(input, init),
    ...pageClock
  }, () => setTick((n) => n + 1))
  return page
}

// What the store knows about a version, as a reading a component tracks.
export const useSeen = (version: () => VersionKey): Accessor<Seen> => () => {
  tick()
  return processingStore().seen(version())
}
