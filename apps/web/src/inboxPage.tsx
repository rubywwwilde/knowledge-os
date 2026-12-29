// The Inbox page, `/inbox` (SPEC-101, section 6): the types and link types the graph proposed, as cards the person decides one by one, and at
// the bottom Apply, which shows the price of reading notes again before anything is spent.
//
// The sections, top to bottom: a line about a graph run in hand (decisions wait for it), To decide, Ready to apply, Later, Apply. After each
// answer the page reads the inbox again. Every decision is one request; the server sets who decided.
import { Dialog } from "@kobalte/core/dialog"
import { X } from "lucide-solid"
import { createEffect, createMemo, createSignal, For, type JSX, Match, on, onCleanup, onMount, Show, Switch } from "solid-js"
import { createStore, reconcile } from "solid-js/store"
import { graphRunStore, useGraphRun } from "./graphRun.ts"
import { countLines, type LastRun, lastLine, type RunningRun, runningLine } from "./graphRunWords.ts"
import {
  applyButtonWords,
  chooseWayHint,
  backfillLines,
  backfillTitle,
  countsLine,
  endpointsLine,
  type Entry,
  fillLine,
  capTooSmall,
  graphBusyReadWords,
  graphDidNotAnswer,
  graphRunningLine,
  groupEntries,
  type InboxAnswer,
  isBusy,
  kindWords,
  mergeOptions,
  mergeQuestion,
  noBackfillLines,
  noBackfillTitle,
  originWords,
  type PreviewAnswer,
  refreshBusyWords,
  refreshFailedWords,
  refusalWords,
  rejectDisabledWords,
  rejectedNotice,
  releaseLines,
  seenLine,
  staleWords,
  builtinAdvice,
  settledWords,
  showsBuiltinAdvice,
  earlierQuotesLine,
  quotesEarlier,
  undoFailedWords,
  unavailableLine
} from "./inboxWords.ts"
import {
  type Decision,
  fetchEntry,
  fetchInbox,
  fetchPreview,
  inboxDeps,
  inboxSummary,
  postApply,
  postDecision,
  busyRetryWait,
  readBusy,
  type Way
} from "./inbox.ts"
import { typedMark } from "./screen/typed.ts"
import { Button } from "./ui/button.tsx"
import { inputClass } from "./ui/input.ts"

// The answer itself lives in a store keyed by entry ID (see `InboxPage`), so `Shown` only says which of the page's states it is in.
type Shown =
  | { readonly kind: "waiting" }
  | { readonly kind: "answer" }
  | { readonly kind: "unavailable"; readonly reason: string }
  | { readonly kind: "busy" }
  | { readonly kind: "failed" }

// What a card is told after a decision: nothing to show, or the words the card shows.
type Result = { readonly ok: true } | { readonly ok: false; readonly reason: string; readonly words: string }

const noticeFor = 10_000
// How long the buttons stay off after the graph said it was busy and no run of ours explains it (a command typed in a shell holds the store).
const busyFor = 8_000

// A reject's Undo: one per rejected entry, each with its own time; `problem` is why the last Undo did not go through.
interface Notice {
  readonly entry: string
  readonly name: string
  readonly problem?: string
}

export function InboxPage(): JSX.Element {
  const [shown, setShown] = createSignal<Shown>({ kind: "waiting" })
  const [busyNow, setBusyNow] = createSignal(false)
  const [notices, setNotices] = createSignal<ReadonlyArray<Notice>>([])
  const [applying, setApplying] = createSignal(false)
  const [refreshFailed, setRefreshFailed] = createSignal(false)
  const [refreshBusy, setRefreshBusy] = createSignal(false)
  // The inbox is merged into this store by entry ID, so a card keeps its own state (typed words, open fields, quotes) across a reload.
  const [inbox, setInbox] = createStore<{ answer: InboxAnswer | undefined }>({ answer: undefined })
  // The quotes of cards past the first 30, kept by entry ID for as long as the page lives.
  const details = new Map<string, Entry>()
  const run = useGraphRun()
  const noticeTimers = new Map<string, ReturnType<typeof setTimeout>>()
  let busyTimer: ReturnType<typeof setTimeout> | undefined
  let loading = 0
  let retryTimer: ReturnType<typeof setTimeout> | undefined

  const load = async (retried = 0): Promise<void> => {
    const mine = ++loading
    if (retryTimer !== undefined) clearTimeout(retryTimer)
    retryTimer = undefined
    const outcome = await fetchInbox(inboxDeps)
    if (mine !== loading) return
    if (outcome.kind !== "answer") {
      // Keep the cards the person was looking at when a later read fails or the graph is busy, and say the list may be out of date.
      const busyRead = readBusy(outcome)
      if (shown().kind === "answer") {
        if (busyRead) setRefreshBusy(true)
        else setRefreshFailed(true)
      } else setShown({ kind: busyRead ? "busy" : "failed" })
      const wait = busyRetryWait(busyRead, retried)
      if (wait !== undefined) retryTimer = setTimeout(() => void load(retried + 1), wait)
      return
    }
    setRefreshFailed(false)
    setRefreshBusy(false)
    const answer = outcome.answer
    if (!answer.available) setShown({ kind: "unavailable", reason: answer.reason ?? "unknown" })
    else {
      setInbox("answer", reconcile(answer, { key: "entry", merge: false }))
      setShown({ kind: "answer" })
      if ((answer.running === null || answer.running === undefined) && busyTimer === undefined) setBusyNow(false)
    }
  }

  onMount(() => {
    onCleanup(graphRunStore().open())
    void load()
  })
  onCleanup(() => {
    for (const timer of noticeTimers.values()) clearTimeout(timer)
    if (busyTimer !== undefined) clearTimeout(busyTimer)
    if (retryTimer !== undefined) clearTimeout(retryTimer)
    loading += 1
  })

  // A graph run in hand: decisions wait. When it ends, the page and the count read what it proposed.
  const runInHand = () => run().answer?.running !== undefined
  createEffect(on(runInHand, (now, before) => {
    if (before === true && !now) {
      void load()
      void inboxSummary().refresh()
    }
  }, { defer: true }))
  const answerRunning = () => {
    const running = inbox.answer?.running
    return shown().kind === "answer" && running !== null && running !== undefined
  }
  const busy = () => runInHand() || answerRunning() || busyNow()

  const changed = async (): Promise<void> => {
    await load()
    void inboxSummary().refresh()
  }

  // The graph said it is busy: the run line shows and the buttons wait, for as long as a run in hand or, with no run of ours, a short while.
  const noteBusy = () => {
    setBusyNow(true)
    if (busyTimer !== undefined) clearTimeout(busyTimer)
    busyTimer = setTimeout(() => {
      busyTimer = undefined
      setBusyNow(false)
      void load()
    }, busyFor)
  }

  // One decision. A busy graph shows the run line; a failed write reads the inbox again, since the decision may have been written; a refusal
  // is the card's to say, and the card stays through the reload.
  const decide = async (entry: Entry, decision: Decision, basis: string): Promise<Result> => {
    const outcome = await postDecision(inboxDeps, entry.entry, decision, basis)
    if (outcome.kind === "failed") {
      void changed()
      return { ok: false, reason: "graph_failed", words: graphDidNotAnswer }
    }
    if (outcome.kind === "refused") {
      const reason = outcome.refusal.reason ?? "bad_request"
      if (isBusy(reason)) noteBusy()
      if (reason === "entry_not_open" || reason === "entry_unknown" || isBusy(reason)) void load()
      return { ok: false, reason, words: refusalWords(reason) }
    }
    if (decision.action === "reject") addNotice(entry)
    // The decision is written; when the server could not count the open release after it, `summaryStale` says so, and this read is the answer.
    await changed()
    return { ok: true }
  }

  const dropNotice = (entry: string) => {
    const timer = noticeTimers.get(entry)
    if (timer !== undefined) clearTimeout(timer)
    noticeTimers.delete(entry)
    setNotices((now) => now.filter((n) => n.entry !== entry))
  }
  const holdNotice = (entry: string) => {
    const timer = noticeTimers.get(entry)
    if (timer !== undefined) clearTimeout(timer)
    noticeTimers.set(entry, setTimeout(() => dropNotice(entry), noticeFor))
  }
  const addNotice = (entry: Entry) => {
    setNotices((now) => [...now.filter((n) => n.entry !== entry.entry), { entry: entry.entry, name: entry.name }])
    holdNotice(entry.entry)
  }

  const undoReject = async (entry: string): Promise<void> => {
    const current = notices().find((n) => n.entry === entry)
    if (current === undefined) return
    // The notice stays while the request runs, so a failure has somewhere to speak.
    const timer = noticeTimers.get(entry)
    if (timer !== undefined) clearTimeout(timer)
    const outcome = await postDecision(inboxDeps, entry, { action: "reopen" }, "")
    if (outcome.kind === "answer") {
      dropNotice(entry)
      await changed()
      return
    }
    const words = outcome.kind === "failed" ? graphDidNotAnswer : refusalWords(outcome.refusal.reason ?? "bad_request")
    if (outcome.kind === "refused" && isBusy(outcome.refusal.reason ?? "")) noteBusy()
    setNotices((now) => now.map((n) => (n.entry === entry ? { ...n, problem: undoFailedWords(words) } : n)))
    holdNotice(entry)
    // A write that failed or timed out may have gone through.
    if (outcome.kind === "failed") void changed()
  }

  return (
    <>
      <h1 class="kos-title">Inbox</h1>
      <p class="kos-lede">
        Types and link types the graph found in your notes and proposes to add. Decide each one; when you are done, apply them.
      </p>
      <Show when={busy()}>
        <p role="status" class="kos-inbox-run">
          {graphRunningLine}
          <Show when={run().answer?.running}>{(running) => <> {runningLine(running())}.</>}</Show>
        </p>
      </Show>
      <Show when={refreshFailed() && shown().kind === "answer"}>
        <p role="status" class="kos-hint">{refreshFailedWords}</p>
      </Show>
      <Show when={refreshBusy() && !refreshFailed() && shown().kind === "answer"}>
        <p role="status" class="kos-hint">{refreshBusyWords}</p>
      </Show>
      <Switch>
        <Match when={shown().kind === "waiting"}><p role="status" class="kos-hint">Loading…</p></Match>
        <Match when={shown().kind === "busy"}>
          <div class="kos-search-problem">
            <p role="status" class="kos-hint">{graphBusyReadWords}</p>
            <button type="button" class="kos-ask-button" onClick={() => void load()}>Try again</button>
          </div>
        </Match>
        <Match when={shown().kind === "failed"}>
          <div class="kos-search-problem">
            <p role="alert" class="kos-error">{graphDidNotAnswer}</p>
            <button type="button" class="kos-ask-button" onClick={() => void load()}>Try again</button>
          </div>
        </Match>
        <Match when={shown().kind === "unavailable" && (shown() as Extract<Shown, { kind: "unavailable" }>)}>
          {(now) => <p role="status" class="kos-hint">{unavailableLine(now().reason)}</p>}
        </Match>
        <Match when={shown().kind === "answer" && inbox.answer}>
          {(answer) => (
            <Loaded
              answer={answer()}
              busy={busy()}
              decide={decide}
              details={details}
              notices={notices()}
              undo={(entry) => void undoReject(entry)}
              applying={applying()}
              openApply={() => setApplying(true)}
            />
          )}
        </Match>
      </Switch>
      <ApplyDialog
        open={applying()}
        close={() => setApplying(false)}
        busy={busy()}
        done={() => void changed()}
      />
    </>
  )
}

function Loaded(props: {
  readonly answer: InboxAnswer
  readonly busy: boolean
  readonly decide: (entry: Entry, decision: Decision, basis: string) => Promise<Result>
  readonly details: Map<string, Entry>
  readonly notices: ReadonlyArray<Notice>
  readonly undo: (entry: string) => void
  readonly applying: boolean
  readonly openApply: () => void
}): JSX.Element {
  const entries = () => props.answer.entries ?? []
  const groups = createMemo(() => groupEntries(entries()))
  const nameOfType = (key: string | null | undefined): string | undefined => {
    if (key === null || key === undefined) return undefined
    return props.answer.registry?.objectTypes.find((t) => t.key === key)?.name ??
      props.answer.registry?.linkClasses.find((t) => t.key === key)?.name ??
      entries().find((e) => e.entry === key)?.name
  }
  const empty = () => groups().decide.length === 0 && groups().ready.length === 0 && groups().later.length === 0
  return (
    <>
      <Show when={props.answer.counts}>{(counts) => <p class="kos-hint">{countsLine(counts())}</p>}</Show>
      <For each={props.notices}>
        {(notice) => (
          <div role="status" class="kos-inbox-notice">
            <span>{rejectedNotice(notice.name)}</span>
            <Show when={notice.problem}>{(words) => <span class="kos-error">{words()}</span>}</Show>
            <button type="button" class="kos-inbox-link" onClick={() => props.undo(notice.entry)}>
              {notice.problem === undefined ? "Undo" : "Try again"}
            </button>
          </div>
        )}
      </For>
      <Show when={empty()}>
        <p class="kos-empty kos-inbox-empty">Nothing waits for a decision. New proposals appear here after the graph is updated.</p>
      </Show>
      <Show when={groups().decide.length > 0}>
        <section class="kos-section" aria-labelledby="kos-inbox-decide">
          <h2 id="kos-inbox-decide" class="kos-h2">To decide</h2>
          <ul class="kos-inbox-list">
            <For each={groups().decide}>
              {(entry) => (
                <li>
                  <Card
                    entry={entry}
                    answer={props.answer}
                    entries={entries()}
                    parentName={nameOfType(entry.parent)}
                    busy={props.busy}
                    decide={props.decide}
                    details={props.details}
                  />
                </li>
              )}
            </For>
          </ul>
        </section>
      </Show>
      <Show when={groups().ready.length > 0}>
        <section class="kos-section" aria-labelledby="kos-inbox-ready">
          <h2 id="kos-inbox-ready" class="kos-h2">Ready to apply</h2>
          <ul class="kos-inbox-list">
            <For each={groups().ready}>
              {(entry) => (
                <li>
                  <Settled entry={entry} label="Undo" busy={props.busy} decide={props.decide} target={nameOfType(entry.mergedInto)} />
                </li>
              )}
            </For>
          </ul>
        </section>
      </Show>
      <Show when={groups().later.length > 0}>
        <details class="kos-section kos-inbox-later">
          <summary class="kos-h2">Later ({groups().later.length})</summary>
          <ul class="kos-inbox-list">
            <For each={groups().later}>
              {(entry) => (
                <li>
                  <Settled entry={entry} label="Back to the inbox" busy={props.busy} decide={props.decide} target={undefined} />
                </li>
              )}
            </For>
          </ul>
        </details>
      </Show>
      <section class="kos-section kos-inbox-apply" aria-labelledby="kos-inbox-apply">
        <h2 id="kos-inbox-apply" class="kos-h2">Apply</h2>
        <p class="kos-hint">
          Adds the types you accepted to your library of types and fills them from what was already read. The price of
          reading notes again is shown first; nothing is spent until you confirm.
        </p>
        <Button type="button" disabled={props.busy || props.applying} onClick={props.openApply}>Apply…</Button>
      </section>
    </>
  )
}

// An entry already decided: its name, what it was decided to be, and the one button that takes it back.
function Settled(props: {
  readonly entry: Entry
  readonly label: string
  readonly busy: boolean
  readonly decide: (entry: Entry, decision: Decision, basis: string) => Promise<Result>
  readonly target: string | undefined
}): JSX.Element {
  const [working, setWorking] = createSignal(false)
  const [problem, setProblem] = createSignal<string | undefined>(undefined)
  const words = () => settledWords(props.entry, props.target ?? props.entry.mergedInto ?? "a type")
  const go = async () => {
    setWorking(true)
    setProblem(undefined)
    const result = await props.decide(props.entry, { action: "reopen" }, "")
    setWorking(false)
    if (!result.ok) setProblem(result.words)
  }
  return (
    <div class="kos-inbox-settled">
      <div class="kos-inbox-settled-text">
        <span class="kos-inbox-name">{props.entry.name}</span>
        <span class="kos-hint kos-inbox-meta">{words().line}</span>
        <Show when={words().after}>{(after) => <span class="kos-hint kos-inbox-after">{after()}</span>}</Show>
        <Show when={problem()}>{(problemWords) => <span role="alert" class="kos-error">{problemWords()}</span>}</Show>
      </div>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={props.busy || working()}
        aria-label={`${props.label}: ${props.entry.name}`}
        onClick={() => void go()}
      >
        {props.label}
      </Button>
    </div>
  )
}

function Card(props: {
  readonly entry: Entry
  readonly answer: InboxAnswer
  readonly entries: ReadonlyArray<Entry>
  readonly parentName: string | undefined
  readonly busy: boolean
  readonly decide: (entry: Entry, decision: Decision, basis: string) => Promise<Result>
  readonly details: Map<string, Entry>
}): JSX.Element {
  const [why, setWhy] = createSignal("")
  const [working, setWorking] = createSignal(false)
  const [problem, setProblem] = createSignal<string | undefined>(undefined)
  const [editing, setEditing] = createSignal(false)
  const [name, setName] = createSignal(props.entry.name)
  const [definition, setDefinition] = createSignal(props.entry.definition ?? "")
  const [picking, setPicking] = createSignal(false)
  const [filter, setFilter] = createSignal("")
  const [chosen, setChosen] = createSignal<{ readonly target: string; readonly name: string } | undefined>(undefined)
  // The quotes and similar types of a card past the first 30: asked of the server when the card scrolls into view, or on "Show quotes".
  const [detail, setDetail] = createSignal<Entry | undefined>(props.details.get(props.entry.entry))
  const [detailNote, setDetailNote] = createSignal<string | undefined>(undefined)
  let root: HTMLElement | undefined

  const quotes = () => detail()?.quotes ?? props.entry.quotes
  const similar = () => detail()?.similar ?? props.entry.similar
  const lazy = () => (props.entry.quotes === null || props.entry.quotes === undefined) && detail() === undefined

  const loadDetail = async () => {
    setDetailNote(undefined)
    const outcome = await fetchEntry(inboxDeps, props.entry.entry)
    if (outcome.kind === "answer") {
      props.details.set(props.entry.entry, outcome.answer)
      setDetail(outcome.answer)
    } else setDetailNote(readBusy(outcome) ? graphBusyReadWords : graphDidNotAnswer)
  }
  onMount(() => {
    if (!lazy() || root === undefined || typeof IntersectionObserver === "undefined") return
    const watcher = new IntersectionObserver((seen) => {
      if (seen.some((s) => s.isIntersecting)) {
        watcher.disconnect()
        void loadDetail()
      }
    })
    watcher.observe(root)
    onCleanup(() => watcher.disconnect())
  })

  const disabled = () => props.busy || working()
  const send = async (decision: Decision): Promise<boolean> => {
    setWorking(true)
    setProblem(undefined)
    const result = await props.decide(props.entry, decision, why())
    setWorking(false)
    if (!result.ok) {
      setProblem(result.words)
      // A refusal the fields can answer opens them.
      if (decision.action === "accept" && ["name_taken", "key_taken", "definition_missing", "definition_too_long"].includes(result.reason)) {
        setEditing(true)
      }
      return false
    }
    return true
  }

  const options = createMemo(() =>
    picking() ? mergeOptions({ ...props.entry, similar: similar() }, props.answer.registry, props.entries, filter()) : []
  )
  const origin = () => originWords(props.entry.origin)
  const codeEntry = () => props.entry.origin === "code"
  const label = (action: string) => `${action}: ${props.entry.name}`

  return (
    <article class="kos-inbox-card" ref={(element) => (root = element)} aria-label={props.entry.name}>
      <header class="kos-inbox-head">
        <h3 class="kos-inbox-name">{props.entry.name}</h3>
        <span class="kos-hint kos-inbox-meta">
          {kindWords(props.entry, props.parentName)}
          <Show when={origin()}>{(from) => <> · {from()}</>}</Show>
        </span>
      </header>
      <Show when={props.entry.definition}>{(text) => <p class="kos-inbox-definition">{text()}</p>}</Show>
      <p class="kos-hint kos-inbox-seen">{seenLine(props.entry)}</p>
      <Show when={quotesEarlier(quotes())}>
        <p class="kos-hint kos-inbox-earlier">{earlierQuotesLine}</p>
      </Show>
      <Show when={(quotes()?.length ?? 0) > 0}>
        <ul class="kos-inbox-quotes" aria-label="Quotes from the notes">
          <For each={quotes() ?? []}>
            {(quote) => (
              <li>
                <Show when={endpointsLine(quote)}>{(line) => <span class="kos-hint kos-inbox-ends">{line()}</span>}</Show>
                <q class="kos-inbox-quote">{quote.text}</q>
              </li>
            )}
          </For>
        </ul>
      </Show>
      <Show when={lazy()}>
        <p class="kos-hint">
          <button type="button" class="kos-inbox-link" onClick={() => void loadDetail()}>Show quotes</button>
          <Show when={detailNote()}>{(note) => <> {note()}</>}</Show>
        </p>
      </Show>
      <Show when={editing()}>
        <div class="kos-inbox-edit">
          <label class="kos-inbox-label">
            Name
            <input
              class={inputClass}
              type="text"
              maxLength={200}
              data-typed={typedMark(name(), props.entry.name)}
              value={name()}
              onInput={(event) => setName(event.currentTarget.value)}
            />
          </label>
          <label class="kos-inbox-label">
            Definition
            <input
              class={inputClass}
              type="text"
              maxLength={400}
              data-typed={typedMark(definition(), props.entry.definition ?? "")}
              value={definition()}
              onInput={(event) => setDefinition(event.currentTarget.value)}
            />
          </label>
        </div>
      </Show>
      <Show when={picking()}>
        <div class="kos-inbox-picker">
          <Show
            when={chosen()}
            fallback={
              <>
                <input
                  class={inputClass}
                  type="text"
                  placeholder="Find a type"
                  aria-label="Find a type"
                  value={filter()}
                  onInput={(event) => setFilter(event.currentTarget.value)}
                />
                <ul class="kos-inbox-options">
                  <For each={options()} fallback={<li class="kos-hint">Nothing matches.</li>}>
                    {(option) => (
                      <li>
                        <button
                          type="button"
                          class="kos-inbox-option"
                          onClick={() => setChosen({ target: option.target, name: option.name })}
                        >
                          <span>{option.name}</span>
                          <Show when={option.note}>{(note) => <span class="kos-hint">{note()}</span>}</Show>
                        </button>
                      </li>
                    )}
                  </For>
                </ul>
              </>
            }
          >
            {(target) => (
              <div class="kos-inbox-confirm">
                <p>{mergeQuestion(props.entry.name, target().name)}</p>
                <div class="kos-inbox-buttons">
                  <Button
                    type="button"
                    size="sm"
                    disabled={disabled()}
                    onClick={() => void send({ action: "merge", into: target().target })}
                  >
                    Merge
                  </Button>
                  <Button type="button" size="sm" variant="ghost" onClick={() => setChosen(undefined)}>Back</Button>
                </div>
              </div>
            )}
          </Show>
        </div>
      </Show>
      <Show when={showsBuiltinAdvice(props.entry) ? props.entry.builtin : undefined}>
        {(built) => <p class="kos-hint kos-inbox-builtin">{builtinAdvice(built())}</p>}
      </Show>
      <div class="kos-inbox-buttons">
        <Button
          type="button"
          size="sm"
          disabled={disabled()}
          aria-label={label("Accept")}
          onClick={() => {
            if (!editing()) void send({ action: "accept" })
            else {
              const typed = name().trim()
              const words = definition().trim()
              void send({
                action: "accept",
                ...(typed !== "" ? { name: typed } : {}),
                ...(words !== "" ? { definition: words } : {})
              })
            }
          }}
        >
          Accept
        </Button>
        <Show when={!editing()}>
          <Button type="button" size="sm" variant="ghost" disabled={disabled()} aria-label={label("Edit")} onClick={() => setEditing(true)}>
            Edit
          </Button>
        </Show>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={disabled()}
          aria-expanded={picking()}
          aria-label={label("This is the same as…")}
          onClick={() => {
            const opening = !picking()
            setPicking(opening)
            setChosen(undefined)
            if (opening && lazy()) void loadDetail()
          }}
        >
          This is the same as…
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={disabled() || codeEntry()}
          title={codeEntry() ? rejectDisabledWords : undefined}
          aria-label={label("Reject")}
          onClick={() => void send({ action: "reject" })}
        >
          Reject
        </Button>
        <Button type="button" size="sm" variant="outline" disabled={disabled()} aria-label={label("Later")} onClick={() => void send({ action: "defer" })}>
          Later
        </Button>
      </div>
      <Show when={codeEntry()}><p class="kos-hint">{rejectDisabledWords}.</p></Show>
      <label class="kos-inbox-why">
        <span class="kos-hint">Why (optional)</span>
        <input
          class={inputClass}
          type="text"
          maxLength={200}
          data-typed={typedMark(why())}
          value={why()}
          onInput={(event) => setWhy(event.currentTarget.value)}
        />
      </label>
      <Show when={problem()}>{(words) => <p role="alert" class="kos-error">{words()}</p>}</Show>
    </article>
  )
}

// ---- Apply ---------------------------------------------------------------------------------------------------------------------------

type Price =
  | { readonly kind: "waiting" }
  | { readonly kind: "answer"; readonly answer: PreviewAnswer }
  | { readonly kind: "unavailable"; readonly reason: string }
  | { readonly kind: "busy" }
  | { readonly kind: "failed" }

// The dialog opens on the prices, asks nothing of the model and spends nothing; its last button is the confirmation.
function ApplyDialog(props: {
  readonly open: boolean
  readonly close: () => void
  readonly busy: boolean
  readonly done: () => void
}): JSX.Element {
  return (
    <Dialog open={props.open} onOpenChange={(open) => { if (!open) props.close() }}>
      <Dialog.Portal>
        <Dialog.Overlay class="kos-dialog-veil" />
        <div class="kos-dialog-place">
          <Dialog.Content class="kos-dialog kos-inbox-dialog">
            <ApplyContent close={props.close} done={props.done} busy={props.busy} />
          </Dialog.Content>
        </div>
      </Dialog.Portal>
    </Dialog>
  )
}

function ApplyContent(props: { readonly close: () => void; readonly done: () => void; readonly busy: boolean }): JSX.Element {
  const [price, setPrice] = createSignal<Price>({ kind: "waiting" })
  const [way, setWay] = createSignal<Way | undefined>(undefined)
  const [why, setWhy] = createSignal("")
  const [sending, setSending] = createSignal(false)
  const [problem, setProblem] = createSignal<string | undefined>(undefined)
  const [stale, setStale] = createSignal(false)
  // The run this dialog started; its end is read from `GET /graph/run`.
  const [started, setStarted] = createSignal<string | undefined>(undefined)
  const run = useGraphRun()

  const loadPrice = async () => {
    setPrice({ kind: "waiting" })
    setStale(false)
    setWay(undefined)
    const outcome = await fetchPreview(inboxDeps)
    if (outcome.kind !== "answer") setPrice({ kind: readBusy(outcome) ? "busy" : "failed" })
    else if (!outcome.answer.available) setPrice({ kind: "unavailable", reason: outcome.answer.reason ?? "unknown" })
    else setPrice({ kind: "answer", answer: outcome.answer })
  }
  onMount(() => void loadPrice())

  const answer = (): PreviewAnswer | undefined => {
    const now = price()
    return now.kind === "answer" ? now.answer : undefined
  }
  const finished = () => {
    const id = started()
    const last = run().answer?.last
    return id !== undefined && run().answer?.running === undefined && last?.operationId === id ? last : undefined
  }
  const inRun = () => {
    const running = run().answer?.running
    return started() !== undefined && running !== undefined && running.operationId === started() ? running : undefined
  }
  // Once the run is over the page reads the inbox and the count again.
  createEffect(on(() => finished()?.operationId, (id) => {
    if (id !== undefined) {
      props.done()
      if (finished()?.outcome === "refused" && finished()?.reason === "preview_stale") setStale(true)
    }
  }, { defer: true }))

  const confirm = async () => {
    const now = answer()
    const chosen = way()
    if (now === undefined || chosen === undefined || now.digest === undefined) return
    setSending(true)
    setProblem(undefined)
    const calls = chosen === "backfill" ? now.backfill?.calls ?? now.backfill?.notes : undefined
    const outcome = await postApply(inboxDeps, now.digest, chosen, calls, why())
    setSending(false)
    if (outcome.kind === "failed") setProblem(graphDidNotAnswer)
    else if (outcome.kind === "refused") {
      const reason = outcome.refusal.reason ?? "bad_request"
      if (reason === "preview_stale" || reason === "backfill_over_limit") setStale(true)
      else setProblem(refusalWords(reason))
    } else {
      setStarted(outcome.answer.operationId)
      // Ask the run's state at once: the page holds the run store open, so one open that is let go again is only the question.
      graphRunStore().open()()
    }
  }

  const noThing = () => answer()?.nothingToApply === true
  const whyField = (
    <label class="kos-inbox-why">
      <span class="kos-hint">Why (optional)</span>
      <input class={inputClass} type="text" maxLength={200} data-typed={typedMark(why())} value={why()} onInput={(event) => setWhy(event.currentTarget.value)} />
    </label>
  )

  return (
    <>
      <header class="kos-dialog-head">
        <Dialog.Title class="kos-h2">Apply</Dialog.Title>
        <Dialog.CloseButton class="kos-control kos-dialog-close" aria-label="Close">
          <X size={16} aria-hidden="true" />
        </Dialog.CloseButton>
      </header>
      <Switch>
        <Match when={price().kind === "waiting"}><p role="status" class="kos-hint">Working out the prices…</p></Match>
        <Match when={price().kind === "busy"}>
          <p role="status" class="kos-hint">{graphBusyReadWords}</p>
          <div class="kos-dialog-foot"><Button type="button" onClick={() => void loadPrice()}>Try again</Button></div>
        </Match>
        <Match when={price().kind === "failed"}>
          <p role="alert" class="kos-error">{graphDidNotAnswer}</p>
          <div class="kos-dialog-foot"><Button type="button" onClick={() => void loadPrice()}>Try again</Button></div>
        </Match>
        <Match when={price().kind === "unavailable" && (price() as Extract<Price, { kind: "unavailable" }>)}>
          {(now) => <p role="status" class="kos-hint">{unavailableLine(now().reason)}</p>}
        </Match>
        <Match when={answer()}>
          {(preview) => (
            <Show
              when={started() === undefined}
              fallback={
                <Following
                  running={inRun()}
                  last={finished()}
                  stale={stale()}
                  showNew={() => { setStarted(undefined); void loadPrice() }}
                  way={way()}
                  preview={preview()}
                  close={props.close}
                />
              }
            >
              <Show
                when={!noThing()}
                fallback={<p role="status" class="kos-dialog-lede">Nothing to apply</p>}
              >
                <section class="kos-inbox-release" aria-label="What this adds">
                  <Show when={preview().release} fallback={<p class="kos-hint">No new types or link types to add.</p>}>
                    {(release) => (
                      <ul>
                        <For each={releaseLines(release())}>{(line) => <li>{line}</li>}</For>
                      </ul>
                    )}
                  </Show>
                  <Show when={preview().fill}>{(fill) => <p class="kos-hint">{fillLine(fill())}</p>}</Show>
                </section>
                <fieldset class="kos-inbox-ways">
                  <legend class="kos-hint">Choose how to apply</legend>
                  <label class="kos-inbox-way" classList={{ "kos-inbox-way-on": way() === "no_backfill" }}>
                    <input
                      type="radio"
                      name="kos-inbox-way"
                      checked={way() === "no_backfill"}
                      onChange={() => setWay("no_backfill")}
                    />
                    <span>
                      <strong>{noBackfillTitle}</strong>
                      <For each={noBackfillLines(preview())}>{(line) => <span class="kos-hint kos-inbox-line">{line}</span>}</For>
                    </span>
                  </label>
                  <Show when={(preview().backfill?.notes ?? 0) > 0}>
                    <label class="kos-inbox-way" classList={{ "kos-inbox-way-on": way() === "backfill" }}>
                      <input
                        type="radio"
                        name="kos-inbox-way"
                        disabled={capTooSmall(preview())}
                        checked={way() === "backfill"}
                        onChange={() => setWay("backfill")}
                      />
                      <span>
                        <strong>{backfillTitle(preview().backfill?.notes ?? 0)}</strong>
                        <For each={backfillLines(preview())}>{(line) => <span class="kos-hint kos-inbox-line">{line}</span>}</For>
                      </span>
                    </label>
                  </Show>
                </fieldset>
                {whyField}
                <Show when={stale()}>
                  <p role="alert" class="kos-error">{staleWords}</p>
                  <Button type="button" variant="outline" size="sm" onClick={() => void loadPrice()}>Show the new prices</Button>
                </Show>
                <Show when={problem()}>{(words) => <p role="alert" class="kos-error">{words()}</p>}</Show>
                <div class="kos-dialog-foot">
                  <Button type="button" variant="ghost" onClick={props.close}>Cancel</Button>
                  <Show when={way() === undefined}>
                    <span id="kos-inbox-choose-way" class="kos-hint">{chooseWayHint}</span>
                  </Show>
                  <Button
                    type="button"
                    disabled={way() === undefined || sending() || stale() || props.busy}
                    aria-describedby={way() === undefined ? "kos-inbox-choose-way" : undefined}
                    onClick={() => void confirm()}
                  >
                    {applyButtonWords(way(), preview())}
                  </Button>
                </div>
              </Show>
            </Show>
          )}
        </Match>
      </Switch>
    </>
  )
}

// After the confirming request: the run's phase, then its result, as `GET /graph/run` reports them.
function Following(props: {
  readonly running: RunningRun | undefined
  readonly last: LastRun | undefined
  readonly stale: boolean
  readonly showNew: () => void
  readonly way: Way | undefined
  readonly preview: PreviewAnswer
  readonly close: () => void
}): JSX.Element {
  const press = () => (props.way === "no_backfill" ? props.preview.press : undefined)
  const pressable = () => (press()?.notes ?? 0) > 0
  const view = useGraphRun()
  return (
    <Switch>
      <Match when={props.last}>
        {(last) => (
          <>
            <p role="status" class="kos-dialog-lede">{lastLine(last())}</p>
            <ul class="kos-graph-counts">
              <For each={countLines(last())}>{(line) => <li>{line}</li>}</For>
            </ul>
            <Show when={props.stale}>
              <p role="alert" class="kos-error">{staleWords}</p>
              <Button type="button" variant="outline" size="sm" onClick={props.showNew}>Show the new prices</Button>
            </Show>
            <div class="kos-dialog-foot">
              <Show when={pressable() && last().outcome !== "refused" && last().outcome !== "failed"}>
                <Button
                  type="button"
                  variant="outline"
                  disabled={!view().canPress}
                  onClick={() => void graphRunStore().press()}
                >
                  {press()?.costUsd === null || press()?.costUsd === undefined
                    ? "Update graph now"
                    : `Update graph now (about $${(press()?.costUsd ?? 0).toFixed(2)})`}
                </Button>
              </Show>
              <Button type="button" onClick={props.close}>Close</Button>
            </div>
          </>
        )}
      </Match>
      <Match when={true}>
        <p role="status" class="kos-dialog-lede">
          <Show when={props.running} fallback="Starting">{(running) => runningLine(running())}</Show>…
        </p>
      </Match>
    </Switch>
  )
}
