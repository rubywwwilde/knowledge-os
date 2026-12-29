// The page's one store of the graph run (SPEC-069, amendment 32): what `GET /graph/run` says (whether the button is offered, the run in
// hand, the last finished run) and the press of the button, `POST /graph/run`. The Library page opens it while it is shown.
//
// Cadence: a request when the page opens; then every 2 s while a run is in hand (or a press has not been answered by an end yet), every
// 30 s otherwise, and none while the document is hidden (one when it is shown again). A failed request shows "Can't tell now" and is
// asked again after 10 s. A request that hasn't answered in 10 s is a failed one.
//
// The button is disabled from the press until an answer says no run is in hand, and while `available` is false (the answer's reason is
// shown in words). A `409 already_running` shows the run in hand, not an error.
//
// `createGraphRunStore` takes its `fetch`, timers and the document's visibility, so tests run on fake timers with no network.
// `graphRunStore` is the page's instance and `useGraphRun` its Solid reading.
import { browserFetch } from "./replica.ts"
import { Option, Schema } from "effect"
import { type Accessor, createSignal } from "solid-js"
import { GraphRunAnswer, RefusedAnswer, StartedAnswer } from "./graphRunWords.ts"
import { api } from "./workspace.ts"

export interface GraphRunDeps {
  readonly fetch: (input: string, init: RequestInit) => Promise<Response>
  readonly setTimeout: (callback: () => void, ms: number) => unknown
  readonly clearTimeout: (handle: unknown) => void
  readonly hidden: () => boolean
  // Calls back when the document becomes visible; answers how to stop.
  readonly onVisible: (callback: () => void) => () => void
}

export const progressEvery = 2000
export const idleEvery = 30_000
export const retryAfter = 10_000
// A request that hasn't answered by then has failed.
export const requestLimit = 10_000

export interface GraphRunView {
  /** The server's last answer; undefined until the first one comes. */
  readonly answer: GraphRunAnswer | undefined
  /** The last request failed: the panel says "Can't tell now". */
  readonly failed: boolean
  /** A press has been sent and no answer has yet said that its run is over. */
  readonly pressing: boolean
  /** The reason of a press the server refused, other than a run in hand. */
  readonly refused: string | undefined
  /** Whether the button can be pressed now. */
  readonly canPress: boolean
}

const decodeAnswer = Schema.decodeUnknownOption(GraphRunAnswer)
const decodeStarted = Schema.decodeUnknownOption(StartedAnswer)
const decodeRefused = Schema.decodeUnknownOption(RefusedAnswer)

export const createGraphRunStore = (deps: GraphRunDeps, onChange: () => void = () => {}) => {
  let answer: GraphRunAnswer | undefined
  let failed = false
  let pressing = false
  let refused: string | undefined
  // The run this page started, until an answer shows it over.
  let pressedId: string | undefined
  // Answers after the press that show no run in hand and not the pressed one as the last: after two of them the press is released.
  let strays = 0
  let inFlight = false
  let opened = 0
  let timer: unknown
  let offVisible: (() => void) | undefined

  const view = (): GraphRunView => ({
    answer,
    failed,
    pressing,
    refused,
    canPress: !pressing && answer !== undefined && answer.available && answer.running === undefined && !failed
  })

  const stopTimer = () => {
    if (timer !== undefined) deps.clearTimeout(timer)
    timer = undefined
  }

  const schedule = () => {
    stopTimer()
    if (opened === 0 || deps.hidden()) return
    const delay = failed ? retryAfter : answer?.running !== undefined || pressing ? progressEvery : idleEvery
    timer = deps.setTimeout(() => {
      timer = undefined
      void ask()
    }, delay)
  }

  // One request, with a limit; resolves to the decoded answer, or undefined for a failed one.
  const limited = async <A>(path: string, init: RequestInit, read: (response: Response) => Promise<A | undefined>): Promise<A | undefined> => {
    const controller = new AbortController()
    let limit: unknown
    const timedOut = new Promise<undefined>((resolve) => {
      limit = deps.setTimeout(() => {
        controller.abort()
        resolve(undefined)
      }, requestLimit)
    })
    const answered = (async () => {
      try {
        return await read(await deps.fetch(path, { ...init, signal: controller.signal }))
      } catch {
        return undefined
      }
    })()
    const result = await Promise.race([answered, timedOut])
    deps.clearTimeout(limit)
    return result
  }

  const ask = async (): Promise<void> => {
    if (opened === 0 || deps.hidden()) return
    if (inFlight) return
    inFlight = true
    const decoded = await limited("/graph/run", { method: "GET", headers: { accept: "application/json" } }, async (response) => {
      if (!response.ok) return undefined
      const body = decodeAnswer(await response.json())
      return Option.isNone(body) ? undefined : body.value
    })
    inFlight = false
    if (opened === 0) return
    if (decoded === undefined) failed = true
    else {
      failed = false
      answer = decoded
      if (pressedId !== undefined && decoded.running === undefined) {
        if (decoded.last?.operationId === pressedId) {
          pressing = false
          pressedId = undefined
          strays = 0
        } else if (++strays >= 2) {
          pressing = false
          pressedId = undefined
          strays = 0
        }
      }
    }
    onChange()
    schedule()
  }

  // The press: one `POST`, never while a run is in hand or the button is not offered.
  const press = async (): Promise<void> => {
    if (!view().canPress) return
    pressing = true
    refused = undefined
    stopTimer()
    onChange()
    const sent = await limited("/graph/run", {
      method: "POST", headers: { "content-type": "application/json", accept: "application/json" }, body: "{}"
    }, async (response) => {
      const text = await response.json().catch(() => undefined)
      if (response.status === 202) {
        const started = decodeStarted(text)
        return Option.isSome(started) ? { started: started.value.operationId } : undefined
      }
      if (response.status === 409) {
        const body = decodeRefused(text)
        return Option.isSome(body) ? { refused: body.value.reason } : undefined
      }
      return undefined
    })
    if (opened === 0) return
    if (sent === undefined) {
      // Can't tell whether it started: look at the server's own account of it.
      pressing = false
      failed = true
    } else if ("started" in sent) {
      pressedId = sent.started
      strays = 0
    } else {
      // A run in hand is shown as the run, not as a refusal; any other reason is shown in words by the next answer.
      pressing = false
      if (sent.refused !== "already_running") refused = sent.refused
    }
    onChange()
    // Ask at once: the answer shows the run, or the reason, or that the server can't be reached.
    await ask()
  }

  // The Library page takes the store while it is there; the answer says how to leave.
  const open = (): (() => void) => {
    opened += 1
    if (offVisible === undefined) {
      offVisible = deps.onVisible(() => {
        if (opened > 0) void ask()
      })
    }
    void ask()
    let left = false
    return () => {
      if (left) return
      left = true
      opened -= 1
      if (opened === 0) stopTimer()
    }
  }

  return { open, press, view }
}

export type GraphRunStore = ReturnType<typeof createGraphRunStore>

const [tick, setTick] = createSignal(0)

let page: GraphRunStore | undefined

// The page's own store, made when first used.
export const graphRunStore = (): GraphRunStore => {
  page ??= createGraphRunStore({
    fetch: (input, init) => browserFetch(api(input), init),
    setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
    clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
    hidden: () => document.hidden,
    onVisible: (callback) => {
      const listener = () => {
        if (!document.hidden) callback()
      }
      document.addEventListener("visibilitychange", listener)
      return () => document.removeEventListener("visibilitychange", listener)
    }
  }, () => setTick((n) => n + 1))
  return page
}

// What the store knows, as a reading a component tracks.
export const useGraphRun = (): Accessor<GraphRunView> => () => {
  tick()
  return graphRunStore().view()
}
