// Where the "Note" panel (src/notePanel.tsx) gets a version's note. The panel reads only `noteOf`;
// `serverNotes` is the one implementation, which asks the server (apps/server, `GET /notes/<content
// ID>`) and takes the state from the processing store. Where the note lives for good is the owner's
// open choice: another implementation replaces `serverNotes` here and the panel doesn't change.
import { browserFetch } from "./replica.ts"
import { Option, Schema } from "effect"
import { type Accessor, createEffect, createMemo, createSignal, onCleanup } from "solid-js"
import { pageClock, processingStore, useSeen } from "./processing.ts"
import { type Described, enrichAgainTitle, type Processing, type ProcessingState, type Seen, shownOf } from "./processingWords.ts"
import { api } from "./workspace.ts"

// What the state says, in the words of the column, for the panel to put in a sentence.
export interface ProcessingText extends Described {
  readonly state: ProcessingState
  readonly why: string | undefined
  // The state says a note exists.
  readonly note: boolean
  // The description failed or hit its spend cap and can be run again from the stored base (SPEC-114): the panel shows its button.
  readonly enrichAgain?: true
  readonly descriptionAttempts?: Processing["descriptionAttempts"]
  // A recording's capped description (SPEC-114): it is kept, so the button's words do not promise a plain base.
  readonly media?: true
}

export type NoteView =
  | { readonly status: "waiting"; readonly processing: ProcessingText | undefined }
  | {
    readonly status: "shown"
    readonly processing: ProcessingText | undefined
    readonly markdown: string
    readonly sha256: string
    // A line about the note: the newer one couldn't be read yet.
    readonly remark?: string
  }
  | { readonly status: "none"; readonly processing: ProcessingText }
  | { readonly status: "error"; readonly message: string; readonly processing?: ProcessingText }

export type NoteSource = (fileId: () => string, contentId: () => string, name: () => string) => Accessor<NoteView>

export const noteOf: NoteSource = (fileId, contentId, name) => serverNotes(fileId, contentId, name)

export type NoteFetched =
  | { readonly kind: "note"; readonly markdown: string; readonly sha256: string }
  | { readonly kind: "absent" }
  | { readonly kind: "error" }

// How much of a note is shown, in characters.
export const noteShown = 2_000_000

const whole = new Intl.NumberFormat("en")

// The part of the note shown, and the line that says it is only a part.
export const cutNote = (markdown: string): { readonly text: string; readonly more: string | undefined } =>
  markdown.length <= noteShown
    ? { text: markdown, more: undefined }
    : {
      text: markdown.slice(0, noteShown),
      more: `The first ${whole.format(noteShown)} characters of ${whole.format(markdown.length)}.`
    }

const noteAddress = (contentId: string): string => `/notes/${encodeURIComponent(contentId)}`

// The server's answer to `GET /notes/<content ID>`.
const NoteAnswer = Schema.Struct({ contentId: Schema.String, sha256: Schema.String, markdown: Schema.String })
const decodeNote = Schema.decodeUnknownOption(NoteAnswer)

// How long the server has to answer for a note, and how long the panel waits after a failure
// before it asks again.
export const noteLimit = 10_000
export const noteRetry = 10_000

export interface NoteTimers {
  readonly setTimeout: (callback: () => void, ms: number) => unknown
  readonly clearTimeout: (handle: unknown) => void
}

const globalTimers: NoteTimers = {
  setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
  clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>)
}

const read = async (
  contentId: string,
  expectedSha256: string | undefined,
  fetcher: (input: string, signal: AbortSignal) => Promise<Response>,
  signal: AbortSignal
): Promise<NoteFetched> => {
  try {
    const response = await fetcher(noteAddress(contentId), signal)
    if (response.status === 404) return { kind: "absent" }
    if (!response.ok) return { kind: "error" }
    const decoded = decodeNote(await response.json())
    if (Option.isNone(decoded)) return { kind: "error" }
    const { contentId: answered, sha256, markdown } = decoded.value
    if (answered !== contentId) return { kind: "error" }
    if (expectedSha256 !== undefined && sha256 !== expectedSha256) return { kind: "error" }
    return { kind: "note", markdown, sha256 }
  } catch {
    return { kind: "error" }
  }
}

// Asks for one version's note and checks the answer is that version's: its `contentId` is the
// asked one and, when the state named a digest, its `sha256` is that. Anything else, and an answer
// that doesn't come within the limit, is an error.
export const fetchNote = async (
  contentId: string,
  expectedSha256: string | undefined,
  fetcher: (input: string, signal: AbortSignal) => Promise<Response> = (input, signal) => browserFetch(api(input), { signal }),
  limit: number = noteLimit,
  timers: NoteTimers = globalTimers,
  // Aborting it ends the request at once, as an error nobody is waiting for.
  cancel?: AbortSignal
): Promise<NoteFetched> => {
  const controller = new AbortController()
  let timer: unknown
  const timedOut = new Promise<NoteFetched>((resolve) => {
    timer = timers.setTimeout(() => {
      controller.abort()
      resolve({ kind: "error" })
    }, limit)
    cancel?.addEventListener("abort", () => {
      controller.abort()
      resolve({ kind: "error" })
    }, { once: true })
  })
  try {
    return await Promise.race([read(contentId, expectedSha256, fetcher, controller.signal), timedOut])
  } finally {
    timers.clearTimeout(timer)
  }
}

// Whether the server is to be asked for the note now: the state says a note exists that isn't
// the one shown, or the version is not supported because its file isn't watched now (a gone file
// may still have a note), once; a kind of file the app doesn't read has none, and nothing is
// asked. `settled` says the `not_watched` question has been answered.
export const wantsNote = (
  state: {
    readonly state: string
    readonly why?: string | undefined
    readonly note: boolean
    readonly noteSha256?: string | undefined
  },
  shownSha256: string | undefined,
  settled: boolean
): boolean => {
  if (state.note) return state.noteSha256 === undefined ? shownSha256 === undefined : state.noteSha256 !== shownSha256
  return state.state === "not_watched" && !settled
}

// Which of the states keep a note that is already shown on the page.
const keepsNote = (state: string, why?: string): boolean =>
  (state === "queued" && why === "enrich_again_waiting") || state === "enriching" || state === "ready" || state === "ready_base" || state === "not_watched" ||
  state === "unavailable"

export interface NoteDeps extends NoteTimers {
  readonly fetch: (input: string, signal: AbortSignal) => Promise<Response>
  readonly hidden: () => boolean
  readonly onVisible: (callback: () => void) => () => void
}

export interface NoteController {
  // The state the store knows now about this version; asks for the note when the rule says so.
  // `pipelineReady`: the last answer says the pipeline is ready. The last note of a version that
  // isn't watched is an extra: it isn't asked for while the pipeline isn't ready.
  readonly update: (processing: Processing | undefined, pipelineReady?: boolean) => void
  readonly note: () => { readonly markdown: string; readonly sha256: string } | undefined
  // The last fetch failed ("error"), or found no note while the state says one exists ("absent").
  readonly failure: () => "error" | "absent" | undefined
  readonly dispose: () => void
}

// The fetching of one version's note, apart from Solid so that it runs on fake timers. A digest
// shown is never fetched again. After a failure, or a 404 while the state says a note exists, it
// asks again 10 s later while the tab is visible, and never sooner whatever the state's answers
// bring in between; a 404 for a version that isn't watched is not retried.
export const createNoteController = (contentId: string, deps: NoteDeps, onChange: () => void): NoteController => {
  let processing: Processing | undefined
  let pipelineReady = true
  let shown: { readonly markdown: string; readonly sha256: string } | undefined
  let failure: "error" | "absent" | undefined
  let settled = false
  let inFlight = false
  let disposed = false
  let retry: unknown
  let waitingForVisible = false
  // Ended with the controller: a fetch still in flight is aborted and its answer ignored.
  const leaving = new AbortController()

  const consider = () => {
    if (disposed || inFlight || retry !== undefined || processing === undefined) return
    if (!wantsNote(processing, shown?.sha256, settled)) return
    if (!processing.note && !pipelineReady) return
    void ask(processing)
  }

  const retryLater = () => {
    retry = deps.setTimeout(() => {
      retry = undefined
      if (deps.hidden()) waitingForVisible = true
      else consider()
    }, noteRetry)
  }

  const ask = async (asked: Processing): Promise<void> => {
    inFlight = true
    const result = await fetchNote(contentId, asked.noteSha256, deps.fetch, noteLimit, deps, leaving.signal)
    inFlight = false
    if (disposed) return
    if (result.kind === "note") {
      shown = { markdown: result.markdown, sha256: result.sha256 }
      failure = undefined
      if (!asked.note) settled = true
    } else if (result.kind === "absent") {
      if (asked.note) {
        failure = "absent"
        retryLater()
      } else {
        settled = true
      }
    } else {
      failure = "error"
      retryLater()
    }
    onChange()
    // The state may already name a newer digest than the one just read.
    consider()
  }

  const stopVisible = deps.onVisible(() => {
    if (!waitingForVisible) return
    waitingForVisible = false
    consider()
  })

  return {
    update: (next, ready = true) => {
      processing = next
      pipelineReady = ready
      consider()
    },
    note: () => shown,
    failure: () => failure,
    dispose: () => {
      disposed = true
      leaving.abort()
      if (retry !== undefined) deps.clearTimeout(retry)
      stopVisible()
    }
  }
}

const notRead = "The note couldn't be read from the server. Asked again shortly."
const newerNotRead = "The newer note couldn't be read yet; asked again shortly."

export const serverNotes: NoteSource = (fileId, contentId, name) => {
  createEffect(() => {
    onCleanup(processingStore().register({ fileId: fileId(), contentId: contentId(), name: name() }))
  })
  const seen = useSeen(() => ({ fileId: fileId(), contentId: contentId(), name: name() }))
  const answer = createMemo(() => seen().processing)
  const [changed, setChanged] = createSignal(0)
  // One controller for the content the panel shows; a new content gets a new one.
  const controller = createMemo(() => {
    const made = createNoteController(contentId(), {
      fetch: (input, signal) => browserFetch(api(input), { signal }),
      ...pageClock
    }, () => setChanged((n) => n + 1))
    onCleanup(made.dispose)
    return made
  })
  createEffect(() => {
    controller().update(answer(), seen().pipeline?.state === "ready")
  })

  return () => {
    changed()
    return noteViewOf(seen(), controller().note(), controller().failure())
  }
}

// What the panel shows, decided from what the store knows about the version (`seen`), the note
// fetched for it, if any, and how the last fetch ended. Pure, so each case can be tested.
export const noteViewOf = (
  current: Seen,
  mine: { readonly markdown: string; readonly sha256: string } | undefined,
  failure: "error" | "absent" | undefined
): NoteView => {
  const shown = shownOf(current)
  const processing = current.processing
  const text: ProcessingText | undefined = processing === undefined || shown === undefined
    ? undefined
    : {
      ...shown, state: processing.state, why: processing.why, note: processing.note,
      ...(processing.descriptionAttempts === undefined ? {} : { descriptionAttempts: processing.descriptionAttempts }),
      ...(processing.enrichAgain === true ? { enrichAgain: true as const } : {}),
      ...(processing.enrichAgain === true && processing.media === true ? { media: true as const } : {})
    }
  // `processing.note`: also a file that is read again has a note to show, the one from before.
  if (mine !== undefined && (processing === undefined || processing.note || keepsNote(processing.state, processing.why))) {
    const newer = failure !== undefined && processing?.note === true && processing.noteSha256 !== mine.sha256
    return {
      status: "shown",
      processing: text,
      markdown: mine.markdown,
      sha256: mine.sha256,
      ...(newer ? { remark: newerNotRead } : {})
    }
  }
  if (processing === undefined) {
    return current.failed ? { status: "error", message: "The server didn't answer. Asked again shortly." } : {
      status: "waiting",
      processing: undefined
    }
  }
  if (current.failed && text !== undefined && text.label === "Can't tell now") {
    return { status: "error", message: "The server didn't answer. Asked again shortly." }
  }
  if (text === undefined) return { status: "waiting", processing: undefined }
  // The last note of a version that isn't watched is an extra: its failure keeps the state's sentence.
  if (failure === "error" && processing.note) {
    return { status: "error", message: notRead, processing: text }
  }
  if (processing.note) {
    return failure === "absent" ? { status: "none", processing: text } : { status: "waiting", processing: text }
  }
  return { status: "none", processing: text }
}

// Keep the reason near the action even while the body is loading or a long note is open.
export const descriptionStatus = (view: NoteView): string | undefined => {
  const row = view.processing
  if (row === undefined) return undefined
  const observed = row.descriptionAttempts
  const pending = row.why === "enrich_again_waiting"
  const explain = row.state === "ready_base" || row.why === "described_capped" || row.why === "described_unreviewed" || row.state === "enriching"
  if (!explain && !pending && observed === undefined) return undefined
  const reason = explain ? row.title + " " : ""
  if (observed === undefined) return reason + "Description attempts unknown."
  const scope = pending ? "previous epoch" : "epoch"
  return reason + `Description attempts in ${scope} ${observed.epoch} — ${observed.count} of 3.`
}

// The line under a shown note, when the state has something to say about it.
export const noteRemark = (view: Extract<NoteView, { status: "shown" }>): string | undefined => {
  const processing = view.processing
  if (view.remark !== undefined) return view.remark
  if (processing === undefined) return undefined
  if (processing.state === "converting" || (processing.state === "queued" && processing.why !== "enrich_again_waiting")) {
    return "This file is read again. Until the new text is ready, this is the one from before."
  }
  if (processing.state === "enriching") return processing.notRead ?? "Enriching; this is the note before enrichment."
  if (processing.state === "ready_base") return processing.title
  // A ready note that was not read in full says so, in the sentences alone (SPEC-111 W4).
  if (processing.state === "ready" && processing.notRead !== undefined) return processing.notRead
  if (processing.state === "not_watched") return "This file isn't in a watched folder now; this is its last note."
  if (processing.state === "unavailable") return processing.title
  return undefined
}

// ---- "Enrich again" (SPEC-114, S4) -------------------------------------------------------------------------------------------------

/** How long the panel waits for the server's answer to the request: above the host's own 20 s. */
export const enrichAgainLimit = 25_000

export type EnrichAgainOutcome =
  | { readonly kind: "accepted" }
  // The server refused, with a message in words for the person.
  | { readonly kind: "refused"; readonly message: string }
  // No answer within the limit, or the network failed: whether it started is for the processing state to show.
  | { readonly kind: "silent" }

const RefusalAnswer = Schema.Struct({ message: Schema.String })
const decodeRefusal = Schema.decodeUnknownOption(RefusalAnswer)

export const enrichAgainSilent =
  "The server did not answer. The processing state will show whether the enrichment started."
const refusedWithoutWords = "The server refused the request."

/**
 * One `POST /processing/enrich-again` of the workspace for the version's file and content, once. `202` is accepted, whether the
 * service acknowledged yet or not; any other answer is the server's refusal with its message; no answer in `limit`, or a failed
 * network, is silent.
 */
export const askEnrichAgain = async (
  fileId: string,
  contentId: string,
  fetcher: (input: string, init: RequestInit) => Promise<Response> = (input, init) => browserFetch(api(input), init),
  limit: number = enrichAgainLimit,
  timers: NoteTimers = globalTimers
): Promise<EnrichAgainOutcome> => {
  const controller = new AbortController()
  let timer: unknown
  const timedOut = new Promise<EnrichAgainOutcome>((resolve) => {
    timer = timers.setTimeout(() => {
      controller.abort()
      resolve({ kind: "silent" })
    }, limit)
  })
  const answered = (async (): Promise<EnrichAgainOutcome> => {
    try {
      const response = await fetcher("/processing/enrich-again", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ fileId, contentId }),
        signal: controller.signal
      })
      if (response.status === 202) return { kind: "accepted" }
      const refusal = await response.json().then((body: unknown) => decodeRefusal(body), () => Option.none())
      return { kind: "refused", message: Option.isSome(refusal) ? refusal.value.message : refusedWithoutWords }
    } catch {
      return { kind: "silent" }
    }
  })()
  try {
    return await Promise.race([answered, timedOut])
  } finally {
    timers.clearTimeout(timer)
  }
}

/**
 * Whether the Note panel shows its "Enrich again" button for `view`, and the words of its tooltip: when the server's flag is on for
 * the version, whether the note is shown or not (SPEC-114, S4). The panel reads only this, so the rule is tested without a DOM.
 */
export const enrichAgainOffer = (view: NoteView): { readonly title: string } | undefined => {
  const processing = view.processing
  return processing?.enrichAgain === true ? { title: enrichAgainTitle(processing) } : undefined
}

export interface EnrichAgainDeps {
  readonly fetch?: (input: string, init: RequestInit) => Promise<Response>
  readonly timers?: NoteTimers
  readonly limit?: number
  /** Asks the processing store about the version at once; settles when the version's next answer has arrived. */
  readonly recheck: () => Promise<void>
}

export interface EnrichAgainButton {
  /** The request runs, or the version's next answer after it is still awaited: the button does nothing. */
  readonly busy: () => boolean
  /** A line under the panel's head: the server's refusal, or that it did not answer; undefined when there is none. */
  readonly line: () => string | undefined
  readonly click: () => Promise<void>
}

/**
 * The button's behaviour apart from Solid, so it runs on fake timers. One click sends one request; no second one is sent until the
 * answer has come and, once accepted, until the version's next answer has arrived.
 */
export const createEnrichAgainButton = (fileId: string, contentId: string, deps: EnrichAgainDeps, onChange: () => void): EnrichAgainButton => {
  let busy = false
  let line: string | undefined
  return {
    busy: () => busy,
    line: () => line,
    click: async () => {
      if (busy) return
      busy = true
      line = undefined
      onChange()
      try {
        const outcome = await askEnrichAgain(fileId, contentId, deps.fetch, deps.limit, deps.timers)
        if (outcome.kind === "refused") line = outcome.message
        else if (outcome.kind === "silent") line = enrichAgainSilent
        else await deps.recheck()
      } finally {
        busy = false
        onChange()
      }
    }
  }
}
