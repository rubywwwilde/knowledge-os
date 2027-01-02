// The library restored from a copy, on Models → Storage and backup under the disk of the copies (SPEC-361). The person looks for the copies, picks one
// and is asked first; afterwards the same place leads back to the library of before. The page sends the ID of a copy and never a path: the server's
// program writes the request down and the agent of this Mac runs it. That closes Knowledge OS, so the page keeps asking while it is away, also after a
// reload, and shows the end when it is back. This browser's own copy is not touched here: that stays with "Load restored history" (Layout.tsx) and its
// question.
import { Schema } from "effect"
import { createEffect, createMemo, createSignal, For, type JSX, on, onCleanup, onMount, Show } from "solid-js"
import { notTakenAfterMs } from "./copyAge.ts"
import { answersAgain, askEvery } from "./copyDisk.tsx"
import { MODELS_PATH } from "./paths.ts"
import { browserFetch } from "./replica.ts"
import { backName, backQuestion, backYes, copyFacts, formerSentence, pressWords, purpose, restoreQuestion, statusLines, when } from "./restoreCopyWords.ts"
import { Button } from "./ui/button.tsx"
import { api, base, workspace } from "./workspace.ts"
import { fetchWorkspaces, verdictOn } from "./workspaces.ts"

const RequestId = Schema.String.check(Schema.isPattern(/^[0-9A-Za-z-]{1,64}$/))
const Kind = Schema.Literals(["list", "restore", "back"])
type Kind = typeof Kind.Type
const Copy = Schema.Struct({
  id: Schema.String, date: Schema.String, bytes: Schema.NullOr(Schema.Finite), missing: Schema.NullOr(Schema.Finite), complete: Schema.Boolean, problem: Schema.NullOr(Schema.String)
})
export type Copy = typeof Copy.Type
const Former = Schema.Struct({ kind: Schema.Literals(["restore", "back"]), copyDate: Schema.NullOr(Schema.String), at: Schema.String })
export type Former = typeof Former.Type
const State = Schema.Struct({
  available: Schema.Boolean,
  copies: Schema.NullOr(Schema.Struct({ at: Schema.String, total: Schema.Finite, items: Schema.Array(Copy).check(Schema.isMaxLength(200)) })),
  pending: Schema.NullOr(Schema.Struct({ id: RequestId, kind: Kind, at: Schema.String, taken: Schema.Boolean })),
  answer: Schema.NullOr(Schema.Struct({ id: RequestId, kind: Kind, at: Schema.String, holds: Schema.Boolean, copyDate: Schema.NullOr(Schema.String),
    outcome: Schema.Literals(["done", "refused", "returned", "stuck", "cut"]), reason: Schema.NullOr(Schema.String) })),
  former: Schema.NullOr(Former)
})
export type State = typeof State.Type
export const decodeState = (value: unknown) => Schema.decodeUnknownOption(State)(value)
/** What one reading gives: nothing while the server is closed, and `gone` when it answers and has no such workspace. */
export type Reading = State | "gone" | undefined

/** The request this page waits for, and since when. A press that got no answer has no ID: `before` is the last answered request at that moment, by which
 * the page sees whether the press was taken after all. `waited`: how long nothing has answered. */
const Followed = Schema.Struct({ id: Schema.NullOr(RequestId), kind: Kind, at: Schema.Finite, before: Schema.NullOr(Schema.String), waited: Schema.Finite })
export type Followed = typeof Followed.Type
const decodeFollowed = Schema.decodeUnknownOption(Followed)
/** Closed for longer than this, the page also says where to look, as it does for an update. */
const longAfterMs = 30 * 60_000
/** The most that one reading adds to `waited`: a Mac that slept did not wait. */
const turnMs = 60_000

/** How a request has ended. */
export interface End { readonly what: Kind; readonly outcome: NonNullable<State["answer"]>["outcome"]; readonly reason: string | null; readonly copyDate: string | null }
export type Status =
  | { readonly kind: "idle" | "untold" }
  | { readonly kind: "silent"; readonly long: boolean }
  | { readonly kind: "waiting" | "working" | "untaken"; readonly what: Kind }
  | { readonly kind: "closed"; readonly what: Kind; readonly long: boolean }
  | { readonly kind: "gone"; readonly restored: boolean }
  | { readonly kind: "ended" } & End
  /** The end of the last request, which was interrupted and which this page has not followed. */
  | { readonly kind: "last"; readonly at: string } & End

/** An interrupted restore or way back that came to nothing is told also by a page that has not followed it: when the Mac went off meanwhile, no page has.
 * Every other cause is of that moment and may be untrue by now, and so is the end itself once another library is in use (`holds`). One that was made
 * needs no word here, for the library in use is named with the way back. */
const lastOf = ({ answer }: State): Status => answer === null || answer.kind === "list" || answer.reason !== "interrupted" || !answer.holds
    || answer.outcome !== "refused" && answer.outcome !== "returned" ? { kind: "idle" }
  : { kind: "last", at: answer.at, what: answer.kind, outcome: answer.outcome, reason: answer.reason, copyDate: answer.copyDate }

/** Where the request stands, from what the server says now. */
export const statusOf = (state: Reading, followed: Followed | undefined, now: number): Status => {
  if (state === "gone") return { kind: "gone", restored: followed?.kind === "restore" }
  if (followed === undefined) return state === undefined ? { kind: "idle" } : lastOf(state)
  if (state === undefined) {
    const long = followed.waited > longAfterMs
    return followed.id === null ? { kind: "silent", long } : { kind: "closed", what: followed.kind, long }
  }
  const { answer, copies, pending } = state
  if (pending !== null) return { kind: pending.taken ? "working" : now - followed.at > notTakenAfterMs ? "untaken" : "waiting", what: pending.kind }
  if (followed.id === null && (answer === null || answer.id === followed.before)) return { kind: "untold" }
  // Another page may have asked since. The end of the same kind of request holds for this one too; another kind says nothing of it.
  if (answer === null || answer.id !== followed.id && answer.kind !== followed.kind) return lastOf(state)
  const listless = answer.kind === "list" && answer.outcome === "done" && copies === null
  return { kind: "ended", what: answer.kind, outcome: listless ? "refused" : answer.outcome, reason: answer.reason, copyDate: answer.copyDate }
}
/** Whether the presses are off. */
const goesOn = (status: Status) => !["idle", "untold", "ended", "last"].includes(status.kind)
/** Whether it is known how the request has ended. The true end of one that was cut comes with the next look of the agent. */
const isOver = (status: Status) => status.kind === "ended" && status.outcome !== "cut"
const isCut = (status: Status) => status.kind === "ended" && status.outcome === "cut"
/** Whether the page has to look again soon. */
const asksOn = (status: Status) => goesOn(status) || isCut(status)

/** What this part knows: the server's last answer, the request it follows and where that stands. */
export interface Known { readonly state: State | undefined; readonly followed: Followed | undefined; readonly status: Status }

/** `elapsed`: since the reading before this one. */
export const nextKnown = (last: Known, reading: Reading, now: number, elapsed: number): Known => {
  const state = reading === "gone" ? undefined : reading
  // Also a request of another page, or of this one before a reload. One that was cut has its true end still to come, so it is followed too, unless it is
  // the one that was there before a press without an answer.
  const answer = state?.answer
  const cut = answer?.outcome === "cut" && answer.kind !== "list" && last.followed?.id !== null && last.followed?.id !== answer.id ? answer : undefined
  const theirs = state?.pending ?? cut
  const waited = reading === undefined ? (last.followed?.waited ?? 0) + Math.min(Math.max(0, elapsed), turnMs) : 0
  const followed = theirs ? { id: theirs.id, kind: theirs.kind, at: Date.parse(theirs.at) || now, before: null, waited } : last.followed && { ...last.followed, waited }
  const status = reading === undefined && last.status.kind === "last" && followed === undefined ? last.status : statusOf(reading, followed, now)
  return { state: state ?? last.state, followed: ["idle", "untold", "last"].includes(status.kind) ? undefined : followed, status }
}

/** What stands in the section beside the words of a request. `looking`: the list opens when the look for the copies has ended. `all`: the whole list,
 * also when the person comes back to it from the question. */
export type Place =
  | { readonly kind: "closed" | "looking" }
  | { readonly kind: "list"; readonly all: boolean }
  | { readonly kind: "restore"; readonly copy: Copy; readonly all: boolean }
  | { readonly kind: "back"; readonly former: Former }

/** So many copies are shown at first. */
const newest = 10

export interface RestoreCopyViewProps {
  readonly state: State
  readonly place: Place
  readonly status: Status
  /** What a refused press says. It is newer than the status. */
  readonly note: string
  readonly busy: boolean
  /** This page has stopped, because the server has another history than this browser: "Load restored history" stands above. */
  readonly replaced: boolean
  readonly onLook: () => void
  readonly onAll: () => void
  /** Closes the list. */
  readonly onClose: () => void
  /** Leaves a question. */
  readonly onCancel: () => void
  readonly onPick: (copy: Copy) => void
  readonly onRestore: (copy: Copy) => void
  readonly onAskBack: (former: Former) => void
  readonly onBack: () => void
  readonly boxRef?: (element: HTMLDivElement) => void
  readonly cancelRef?: (element: HTMLButtonElement) => void
}

export function RestoreCopyView(props: RestoreCopyViewProps): JSX.Element {
  const off = () => props.busy || goesOn(props.status)
  // Read again with every answer of the server. The rows, one of which may have the focus, are made anew only when the list is another one.
  const copies = createMemo(() => props.state.copies, undefined, { equals: (a, b) => JSON.stringify(a) === JSON.stringify(b) })
  const items = () => copies()?.items ?? []
  const total = () => copies()?.total ?? 0
  const list = () => props.place.kind === "list" ? props.place : undefined
  const picked = () => props.place.kind === "restore" ? props.place.copy : undefined
  const back = () => props.place.kind === "back" ? props.place.former : undefined
  const lines = () => props.note ? [props.note] : statusLines(props.status, props.replaced)
  /** A button that keeps the focus while it is off. */
  const Press = (press: { readonly name: string; readonly label?: string; readonly onPress: () => void }) =>
    <Button type="button" variant="outline" size="sm" aria-disabled={off()} aria-label={press.label} onClick={() => { if (!off()) press.onPress() }}>{press.name}</Button>
  const Question = (asked: { readonly lines: ReadonlyArray<string>; readonly yes: string; readonly onYes: () => void }) => <>
    <For each={asked.lines}>{(line) => <p>{line}</p>}</For>
    <p>
      <Press name={asked.yes} onPress={asked.onYes} />
      <Button type="button" variant="outline" size="sm" class="ml-2" ref={props.cancelRef} onClick={() => props.onCancel()}>Cancel</Button>
    </p>
  </>
  return <div class="kos-copy-disk outline-none" tabIndex={-1} ref={props.boxRef}>
    <h3>Restore</h3>
    <Show when={picked()} fallback={<>
      <p>{purpose}</p>
      <Show when={list()} fallback={<p><Press name="Restore from a copy" onPress={() => props.onLook()} /></p>}>{(open) => <>
        <Show when={items().length > 0} fallback={<p>There are no copies yet.</p>}>
          <ul class="kos-copy-disks">
            <For each={open().all ? items() : items().slice(0, newest)}>{(copy) => <li>
              <span class="mr-2"><span class="kos-copy-disk-name">{when(copy.date)}</span><span class="kos-hint"> · {copyFacts(copy)}</span></span>
              <Show when={copy.problem === null}>
                <Press name="Restore this copy" label={`Restore this copy: ${when(copy.date)}`} onPress={() => props.onPick(copy)} />
              </Show>
            </li>}</For>
          </ul>
          <Show when={open().all && total() > items().length}><p class="kos-hint">These are the newest {items().length} of {total()} copies.</p></Show>
        </Show>
        <p class="flex flex-wrap gap-2">
          <Show when={!open().all && items().length > newest}>
            <Button type="button" variant="outline" size="sm" onClick={() => props.onAll()}>Show all {items().length} copies</Button>
          </Show>
          <Press name="Look again" onPress={() => props.onLook()} />
          <Button type="button" variant="ghost" size="sm" onClick={() => props.onClose()}>Close</Button>
        </p>
      </>}</Show>
    </>}>{(copy) => <Question lines={restoreQuestion(copy(), props.state.former)} yes="Restore" onYes={() => props.onRestore(copy())} />}</Show>
    <div role="status"><For each={lines()}>{(line) => <p>{line}</p>}</For></div>
    {/* The main page is of the default workspace, which every library has. Another workspace is another page: the router keeps off the link. */}
    <Show when={props.status.kind === "gone"}><p><a href={MODELS_PATH} rel="external" class="underline">Open the main page</a></p></Show>
    <Show when={back()} fallback={
      <Show when={props.state.former}>{(former) => <p>{formerSentence(former())}
        {" "}<Press name={backName(former())} onPress={() => props.onAskBack(former())} /></p>}</Show>
    }>{(former) => <Question lines={backQuestion(former())} yes={backYes(former())} onYes={() => props.onBack()} />}</Show>
  </div>
}

/** The restore in "Storage and backup": nothing where this install has no programs for it, or on another device. `read` is another one after each
 * reading of the page's health, and `changed` has the page read it again. */
export function RestoreCopy(props: { readonly read: string; readonly changed: () => Promise<boolean>; readonly replaced: boolean }) {
  const key = "kos-restore-asked" + base
  const [known, setKnown] = createSignal<Known>({ state: undefined, followed: undefined, status: { kind: "idle" } })
  const [place, setPlace] = createSignal<Place>({ kind: "closed" })
  const [note, setNote] = createSignal("")
  const [busy, setBusy] = createSignal(false)
  let timer: ReturnType<typeof setTimeout> | undefined
  let closed = false
  let box: HTMLDivElement | undefined
  let cancel: HTMLButtonElement | undefined
  let asking = 0
  let heardAt = Date.now()
  onCleanup(() => { closed = true; clearTimeout(timer) })

  // Only a request that goes on is kept for a reload.
  const keep = (value: Followed | undefined) => {
    try { if (value === undefined) sessionStorage.removeItem(key); else sessionStorage.setItem(key, JSON.stringify(value)) } catch { /* the page then forgets it on a reload */ }
  }
  const kept = (): Followed | undefined => {
    try {
      const value = decodeFollowed(JSON.parse(sessionStorage.getItem(key) ?? "null"))
      return value._tag === "Some" ? value.value : undefined
    } catch { return undefined }
  }
  /** Shows a change. When the button that had the focus goes with it, whoever uses the keyboard goes on from here and not from the top of the page. No
   * other focus is touched. */
  const show = (change: () => void) => {
    const here = box?.contains(document.activeElement) === true
    change()
    if (here && document.activeElement === document.body) box?.focus({ preventScroll: true })
  }
  const readState = async (): Promise<Reading> => {
    try {
      const response = await browserFetch(api("/operations/restore"), { cache: "no-store" })
      // A server from before these routes has no such page either: the list of the workspaces tells the two apart.
      if (response.status === 404 && !workspace.isDefault && verdictOn(await fetchWorkspaces(), workspace.id) === "missing") return "gone"
      const decoded = response.status === 200 ? decodeState(await response.json()) : undefined
      return decoded?._tag === "Some" ? decoded.value : undefined
    } catch { return undefined }
  }
  const load = async () => {
    clearTimeout(timer)
    const mine = ++asking
    const reading = await readState()
    if (closed || mine !== asking) return       // a later reading is under way, and this one may be from before a press
    const now = Date.now()
    const state = reading === "gone" ? undefined : reading
    const last = known()
    const next = nextKnown(last, reading, now, now - heardAt)
    const { status } = next
    heardAt = now
    const ended = status.kind === "ended" && isOver(status) && !isOver(last.status) ? status : undefined
    show(() => {
      // The request went on, and that is newer than a press that was refused before. So is the true end of one that was cut, but not a `last` one.
      if (status.kind !== "last" && JSON.stringify(status) !== JSON.stringify(last.status)) setNote(status.kind === "untold" ? answersAgain : "")
      setKnown(status.kind === "untold" ? { ...next, status: { kind: "idle" } } : next)
      if (ended?.what === "list") {
        setPlace((now) => now.kind !== "looking" && now.kind !== "list" ? now : ended.outcome !== "done" ? { kind: "closed" } : now.kind === "list" ? now : { kind: "list", all: false })
      }
      if (status.kind === "untold" && place().kind === "looking") setPlace({ kind: "closed" })
      // Another page has changed the library meanwhile: what was asked here is not true any more.
      if (state !== undefined && last.state !== undefined && state.former?.at !== last.state.former?.at) {
        setPlace((now) => now.kind === "restore" || now.kind === "back" ? { kind: "closed" } : now)
      }
    })
    keep(asksOn(status) ? next.followed : undefined)
    // Another library: the page's health is of the one before.
    if (ended !== undefined && ended.what !== "list") void props.changed()
    if (asksOn(status)) timer = setTimeout(() => void load(), askEvery)
  }
  const send = async (kind: Kind, path: string, body: object) => {
    clearTimeout(timer)
    asking += 1
    setNote("")
    setBusy(true)
    const before = known().state?.answer?.id ?? null
    const follow = (id: string | null, status: Status) => show(() => {
      setPlace((now) => kind !== "list" ? { kind: "closed" } : now.kind === "list" ? now : { kind: "looking" })
      setKnown({ state: known().state, followed: { id, kind, at: Date.now(), before, waited: 0 }, status })
      keep(known().followed)
    })
    try {
      const response = await browserFetch(api(path), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
      const answer = await response.json().catch(() => ({})) as { id?: unknown; reason?: unknown }
      if (response.status === 202 && typeof answer.id === "string") follow(answer.id, { kind: "waiting", what: kind })
      else {
        // The copy is gone from the list: the list, with "Look again", is what helps.
        if (answer.reason === "copy_not_found") show(() => setPlace({ kind: "list", all: false }))
        setNote(pressWords(response.status, answer.reason, isCut(known().status)))
      }
    } catch {
      follow(null, { kind: "silent", long: false })
    }
    setBusy(false)
    await load()        // also after a refusal: another page's request may be the one in the way
  }
  const wholeList = () => { const now = place(); return now.kind === "list" && now.all }
  const ask = (question: Place) => {
    setNote("")
    setPlace(question)
    cancel?.focus()
  }

  // The page has read its health again, also without a request of this part: another page may have asked, or the installation was set up meanwhile.
  createEffect(on(() => props.read, () => void load(), { defer: true }))
  onMount(() => {
    const followed = kept()
    if (followed !== undefined) setKnown({ ...known(), followed })
    if (followed?.kind === "list") setPlace({ kind: "looking" })
    void load()
  })

  return <Show when={known().state?.available === true ? known().state : undefined}>{(state) =>
    <RestoreCopyView state={state()} place={place()} status={known().status} note={note()} busy={busy()} replaced={props.replaced}
      boxRef={(element) => { box = element }} cancelRef={(element) => { cancel = element }}
      onLook={() => void send("list", "/operations/restore/look", {})}
      onAll={() => show(() => setPlace({ kind: "list", all: true }))}
      onClose={() => show(() => setPlace({ kind: "closed" }))}
      onCancel={() => show(() => setPlace((now) => now.kind === "restore" ? { kind: "list", all: now.all } : { kind: "closed" }))}
      onPick={(copy) => ask({ kind: "restore", copy, all: wholeList() })}
      onRestore={(copy) => void send("restore", "/operations/restore/start", { copy: copy.id })}
      onAskBack={(former) => ask({ kind: "back", former })}
      onBack={() => void send("back", "/operations/restore/back", {})} />
  }</Show>
}
