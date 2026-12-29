// The Inbox page's calls to the server (SPEC-101, section 3) and the sidebar's count of pending entries.
//
// Every call is one request with a limit; a failed one (no answer, not JSON, a status the contract doesn't name) is `failed`, which the page
// says as "The graph didn't answer. Try again." A refusal (`409`, `400`) is the server's `reason`, shown in words (src/inboxWords.ts).
// Nothing here sends `by`: the server sets who decides.
//
// The count in the sidebar: a request when the app opens, every 60 s while the document is visible, once when it becomes visible, and at once
// after a decision or an apply made on the page. When the answer says `available: false`, or fails, there is no badge.
//
// `createInboxSummary` takes its `fetch`, timers and the document's visibility, so tests run on fake timers with no network.
import { browserFetch } from "./replica.ts"
import { Option, Schema } from "effect"
import { type Accessor, createSignal } from "solid-js"
import { StartedAnswer } from "./graphRunWords.ts"
import { api } from "./workspace.ts"
import {
  DecisionDone,
  EntryAnswer,
  type Entry,
  InboxAnswer,
  PreviewAnswer,
  Refusal,
  SummaryAnswer
} from "./inboxWords.ts"

export interface InboxDeps {
  readonly fetch: (input: string, init: RequestInit) => Promise<Response>
  readonly setTimeout: (callback: () => void, ms: number) => unknown
  readonly clearTimeout: (handle: unknown) => void
}

export const summaryEvery = 60_000
// The graph's child may take up to 20 s on the server (SPEC-101, section 2): the page waits a little longer.
export const requestLimit = 25_000

/** What a request came to: the decoded body of an expected status, the server's refusal, or nothing usable. */
export type Outcome<A> =
  | { readonly kind: "answer"; readonly answer: A }
  | { readonly kind: "refused"; readonly refusal: Refusal; readonly status: number }
  | { readonly kind: "failed" }

const decodeRefusal = Schema.decodeUnknownOption(Refusal)

// One request with a limit. `accept` are the statuses whose body is the answer; any other status with a refusal body is a refusal.
const call = async <A>(
  deps: InboxDeps,
  method: "GET" | "POST",
  path: string,
  body: unknown,
  accept: ReadonlyArray<number>,
  decode: (value: unknown) => Option.Option<A>
): Promise<Outcome<A>> => {
  const controller = new AbortController()
  let limit: unknown
  const timedOut = new Promise<Outcome<A>>((resolve) => {
    limit = deps.setTimeout(() => {
      controller.abort()
      resolve({ kind: "failed" })
    }, requestLimit)
  })
  const answered = (async (): Promise<Outcome<A>> => {
    try {
      const response = await deps.fetch(path, {
        method,
        signal: controller.signal,
        headers: method === "POST"
          ? { "content-type": "application/json", accept: "application/json" }
          : { accept: "application/json" },
        ...(method === "POST" ? { body: JSON.stringify(body ?? {}) } : {})
      })
      const text: unknown = await response.json().catch(() => undefined)
      if (accept.includes(response.status)) {
        const decoded = decode(text)
        return Option.isSome(decoded) ? { kind: "answer", answer: decoded.value } : { kind: "failed" }
      }
      // A `502` is the graph not answering; the rest with a reason are the server's refusals.
      if (response.status === 502) return { kind: "failed" }
      const refusal = decodeRefusal(text)
      if (Option.isNone(refusal) || (refusal.value.reason === undefined && refusal.value.field === undefined)) return { kind: "failed" }
      return {
        kind: "refused",
        refusal: { ...refusal.value, reason: refusal.value.reason ?? "bad_request" },
        status: response.status
      }
    } catch {
      return { kind: "failed" }
    }
  })()
  const result = await Promise.race([answered, timedOut])
  deps.clearTimeout(limit)
  return result
}

/** A read the server refused because the graph's one slot was busy for the whole wait (`409 graph_busy`): not the graph failing to answer. */
export const readBusy = <A>(outcome: Outcome<A>): boolean => outcome.kind === "refused" && outcome.refusal.reason === "graph_busy"

// A reload the graph refused as busy tries again by itself, twice, after these waits (ms): the slot is free again in a moment. Past them the
// person's own Try again, or the next decision, reads the list.
const busyRetryAfter: ReadonlyArray<number> = [1_500, 3_000]

/** How long to wait before the next automatic reload, or `undefined` for none: only a busy refusal is retried, and only twice. */
export const busyRetryWait = (busy: boolean, retried: number): number | undefined => busy ? busyRetryAfter[retried] : undefined

const decodeInbox = Schema.decodeUnknownOption(InboxAnswer)
const decodeSummary = Schema.decodeUnknownOption(SummaryAnswer)
const decodeEntry = Schema.decodeUnknownOption(EntryAnswer)
const decodeDecision = Schema.decodeUnknownOption(DecisionDone)
const decodePreview = Schema.decodeUnknownOption(PreviewAnswer)
const decodeStarted = Schema.decodeUnknownOption(StartedAnswer)

export const fetchInbox = (deps: InboxDeps) => call(deps, "GET", "/graph/inbox", undefined, [200], decodeInbox)
export const fetchSummary = (deps: InboxDeps) => call(deps, "GET", "/graph/inbox/summary", undefined, [200], decodeSummary)
export const fetchEntry = async (deps: InboxDeps, entry: string): Promise<Outcome<Entry>> => {
  const outcome = await call(deps, "GET", `/graph/inbox/entries/${encodeURIComponent(entry)}`, undefined, [200], decodeEntry)
  if (outcome.kind !== "answer") return outcome
  return outcome.answer.entry === undefined ? { kind: "failed" } : { kind: "answer", answer: outcome.answer.entry }
}
export const fetchPreview = (deps: InboxDeps) => call(deps, "GET", "/graph/types/preview", undefined, [200], decodePreview)

export type Decision =
  | { readonly action: "accept"; readonly name?: string; readonly definition?: string }
  | { readonly action: "merge"; readonly into: string }
  | { readonly action: "defer" | "reject" | "reopen" }

/** The body of `POST /graph/inbox/decision`: the entry, the action and its fields, and the person's words when given. Never `by`. */
export const decisionBody = (entry: string, decision: Decision, basis: string): Record<string, string> => {
  const body: Record<string, string> = { entry, action: decision.action }
  if (decision.action === "accept") {
    if (decision.name !== undefined) body["name"] = decision.name
    if (decision.definition !== undefined) body["definition"] = decision.definition
  }
  if (decision.action === "merge") body["into"] = decision.into
  const words = basis.trim()
  if (words !== "") body["basis"] = words
  return body
}

export const postDecision = (deps: InboxDeps, entry: string, decision: Decision, basis: string) =>
  call(deps, "POST", "/graph/inbox/decision", decisionBody(entry, decision, basis), [200], decodeDecision)

export type Way = "no_backfill" | "backfill"

/** The body of `POST /graph/types/apply`: the digest the page showed, the way, and for a re-read the number of notes it showed. */
export const applyBody = (preview: string, way: Way, maxCalls: number | undefined, basis: string): Record<string, unknown> => {
  const body: Record<string, unknown> = { preview, way }
  if (way === "backfill" && maxCalls !== undefined) body["maxCalls"] = maxCalls
  const words = basis.trim()
  if (words !== "") body["basis"] = words
  return body
}

export const postApply = (deps: InboxDeps, preview: string, way: Way, maxCalls: number | undefined, basis: string) =>
  call(deps, "POST", "/graph/types/apply", applyBody(preview, way, maxCalls, basis), [202], decodeStarted)

// ---- The sidebar's count ------------------------------------------------------------------------------------------------------------

export interface InboxSummaryDeps extends InboxDeps {
  readonly hidden: () => boolean
  // Calls back when the document becomes visible; answers how to stop.
  readonly onVisible: (callback: () => void) => () => void
}

export const createInboxSummary = (deps: InboxSummaryDeps, onChange: () => void = () => {}) => {
  // undefined: unknown or unavailable, so no badge.
  let pending: number | undefined
  let opened = 0
  let timer: unknown
  let inFlight = false
  let again = false
  let offVisible: (() => void) | undefined

  const stopTimer = () => {
    if (timer !== undefined) deps.clearTimeout(timer)
    timer = undefined
  }
  const schedule = () => {
    stopTimer()
    if (opened === 0 || deps.hidden()) return
    timer = deps.setTimeout(() => {
      timer = undefined
      void refresh()
    }, summaryEvery)
  }

  // Asks now. A request made while one is out is asked once more when it ends, so a decision's answer is never lost.
  const refresh = async (): Promise<void> => {
    if (opened === 0) return
    if (inFlight) {
      again = true
      return
    }
    inFlight = true
    const outcome = await fetchSummary(deps)
    inFlight = false
    if (opened === 0) return
    // A busy graph (a refusal) or a request that failed keeps the last count: only an answer changes it, and an unavailable inbox clears it.
    if (outcome.kind === "answer") pending = outcome.answer.available ? outcome.answer.pending : undefined
    onChange()
    if (again) {
      again = false
      void refresh()
      return
    }
    schedule()
  }

  const open = (): (() => void) => {
    opened += 1
    if (offVisible === undefined) {
      offVisible = deps.onVisible(() => {
        if (opened > 0) void refresh()
      })
    }
    void refresh()
    let left = false
    return () => {
      if (left) return
      left = true
      opened -= 1
      if (opened === 0) stopTimer()
    }
  }

  return { open, refresh, pending: (): number | undefined => pending }
}

export type InboxSummary = ReturnType<typeof createInboxSummary>

export const inboxDeps: InboxDeps = {
  fetch: (input, init) => browserFetch(api(input), init),
  setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
  clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>)
}

const [tick, setTick] = createSignal(0)

let sidebar: InboxSummary | undefined

/** The app's own count, made when first used. */
export const inboxSummary = (): InboxSummary => {
  sidebar ??= createInboxSummary({
    ...inboxDeps,
    hidden: () => document.hidden,
    onVisible: (callback) => {
      const listener = () => {
        if (!document.hidden) callback()
      }
      document.addEventListener("visibilitychange", listener)
      return () => document.removeEventListener("visibilitychange", listener)
    }
  }, () => setTick((n) => n + 1))
  return sidebar
}

/** The count of pending entries as a reading a component tracks; undefined while unknown or unavailable. */
export const usePendingCount = (): Accessor<number | undefined> => () => {
  tick()
  return inboxSummary().pending()
}
