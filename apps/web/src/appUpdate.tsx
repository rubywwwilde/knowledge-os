// The updates of Knowledge OS on the page (SPEC-360): the notice between the bar and every page, and the section "Updates" on the Models page. Both
// show the one step of appUpdateWords.ts, which says when the page asks and what it reads. Only a page on this Mac asks: the server answers no
// other device, and its page is told nothing.
import { A } from "@solidjs/router"
import { createEffect, createMemo, createSignal, For, type JSX, onCleanup, onMount, Show } from "solid-js"
import {
  createUpdateWatch, decodeAnswer, decodeFollowed, type Followed, goesOn, type Known, type Later, nothingKnown, noticed, type Press, pressNames, putOff, type Reading, type Said, said,
  sectionLines, type Step, stepOf
} from "./appUpdateWords.ts"
import { MODELS_PATH } from "./paths.ts"
import { browserFetch } from "./replica.ts"
import { Button } from "./ui/button.tsx"
import { api } from "./workspace.ts"
import "./workspaceHealth.css"

const followedKey = "kos-update-followed"
const laterKey = "kos-update-later"
/** Written after each press on **Update now**, for the other pages of this browser: they ask seldom, and would offer the same version meanwhile. */
const pressedKey = "kos-update-pressed"
/** The names under which apps/server/src/AppUpdate.ts answers. */
const onThisMac = () => ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname)

const stored = (area: () => Storage, key: string): unknown => {
  try { return JSON.parse(area().getItem(key) ?? "null") } catch { return null }
}
const store = (area: () => Storage, key: string, value: unknown) => {
  try { if (value === undefined) area().removeItem(key); else area().setItem(key, JSON.stringify(value)) } catch { /* the browser keeps nothing: it is forgotten with the page */ }
}
const storedLater = (): Later | undefined => {
  const value = stored(() => localStorage, laterKey) as Partial<Later> | null
  return typeof value?.commit === "string" && typeof value.until === "number" ? { commit: value.commit, until: value.until } : undefined
}

// ---- Typing (as in copyNotice.tsx) -----------------------------------------------------------------------------------------------------------

const inField = () => document.activeElement?.matches("input, textarea, select, [contenteditable]") === true
// Whether something was typed since the field took the focus. A field that only has it, as the search page's on opening, holds nothing back.
let typed = false
let typedAt = 0
const typedHere = () => typed && inField()
/** Whoever has typed nothing for a minute may have left the cursor there and gone: the next reading then tells what there is. */
const typing = () => typedHere() && Date.now() - typedAt < 60_000
const inputSeen = () => { typed = inField(); typedAt = Date.now() }

const listen = (target: EventTarget, name: string, callback: () => void) => {
  target.addEventListener(name, callback, true)
  return () => target.removeEventListener(name, callback, true)
}

/** Calls back when the person has left the field. A press on something else takes the focus first and is a click only when the button is up
 * again: the page must not move between. */
const onTyped = (callback: () => void) => {
  let later: ReturnType<typeof setTimeout> | undefined
  const stops = [
    listen(document, "keydown", inputSeen),
    listen(document, "input", inputSeen),
    listen(document, "focusout", () => {
      typed = false
      clearTimeout(later)
      later = setTimeout(callback, 1000)
    })
  ]
  return () => {
    clearTimeout(later)
    stops.forEach((stop) => stop())
  }
}

/** Whether this browser keeps nothing of the Lake, as in a private window (lake/runtime.ts, which the tests in Node cannot load: Layout.tsx gives it). */
let inMemory = () => false
/** Whether a reload would lose something that was typed: what the browser itself would ask about (lake/runtime.ts, `openLake`), everything in a
 * private window, and a question in a search field that was not asked yet. */
const wouldLose = () => typedHere() || inMemory() || !window.dispatchEvent(new Event("beforeunload", { cancelable: true }))
  || [...document.querySelectorAll<HTMLInputElement>("input[type=search]")].some((field) => !["", new URLSearchParams(location.search).get("q") ?? ""].includes(field.value.trim()))

// ---- One state -------------------------------------------------------------------------------------------------------------------------------

const [known, setKnown] = createSignal<Known>(nothingKnown)
const step = () => stepOf(known())
const [later, setLater] = createSignal<Later | undefined>()
/** What the notice shows. It is behind the state only while the person types: a notice that comes, goes or grows would push the field away. */
const [shown, setShown] = createSignal<Step>({ kind: "nothing" }, { equals: (a, b) => JSON.stringify(a) === JSON.stringify(b) })
const settle = () => { if (!typing()) setShown(noticed(step(), later(), Date.now())) }

const read = async (): Promise<Reading> => {
  try {
    const response = await browserFetch(api("/operations/update"), { cache: "no-store", signal: AbortSignal.timeout(10_000) })
    if (response.status === 503) return "waits"
    const answer = response.status === 200 ? decodeAnswer(await response.json()) : undefined
    return answer?._tag === "Some" ? answer.value : "closed"
  } catch { return "closed" }
}

const watch = createUpdateWatch({
  read,
  post: async (path, body) => {
    try {
      const response = await browserFetch(api(path), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
      return { ...await response.json().catch(() => ({})) as { id?: unknown; reason?: unknown }, status: response.status }
    } catch { return { status: undefined } }
  },
  now: () => Date.now(),
  setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
  clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
  hidden: () => document.hidden,
  onVisible: (callback) => listen(document, "visibilitychange", () => { if (!document.hidden) callback() }),
  kept: (): Followed | undefined => {
    const followed = decodeFollowed(stored(() => sessionStorage, followedKey))
    return followed._tag === "Some" ? followed.value : undefined
  },
  keep: (followed) => store(() => sessionStorage, followedKey, followed),
  reload: () => {
    if (wouldLose()) return false
    location.reload()
    return true
  }
}, (next) => {
  setKnown(next)
  settle()
})

const press = (what: Press) => {
  const now = step()
  // After a failure the same version is still ready. Whoever closes that has seen the offer: it is put off too.
  const offered = known().answer?.ready?.commit
  if (offered !== undefined && (what === "later" || what === "close" && now.kind === "failed")) {
    setLater(putOff(offered, Date.now()))
    store(() => localStorage, laterKey, later())
  }
  if (what === "update" || what === "again") {
    // Whoever asks for it does not put it off any more: how it ends is for every page.
    setLater(undefined)
    void watch.update().then(() => {
      store(() => localStorage, laterKey, undefined)
      store(() => localStorage, pressedKey, Date.now())
    })
  }
  else if (what === "reload") location.reload()
  else if (what === "close") watch.close()
  settle()
}

// ---- The two views ---------------------------------------------------------------------------------------------------------------------------

/** The words of a step and what can be pressed there. `live`: a screen reader says them when they change; one of the two views does. */
export function UpdateStep(props: { readonly said: Said; readonly live: boolean; readonly class?: string; readonly onPress: (press: Press) => void }): JSX.Element {
  let box: HTMLDivElement | undefined
  const pressed = (what: Press) => {
    props.onPress(what)
    // The button may be gone with the press: whoever uses the keyboard goes on from here and not from the top of the page.
    if (document.activeElement === null || document.activeElement === document.body) box?.focus({ preventScroll: true })
  }
  return <div ref={box} tabIndex={-1} class={`outline-none ${props.class ?? ""}`}>
    {/* There before its text, so that a screen reader says the text when it comes. */}
    <div role={props.live ? "status" : undefined} class="flex flex-col gap-1"><For each={props.said.lines}>{(line) => <p>{line}</p>}</For></div>
    <Show when={props.said.presses.length > 0 || props.said.link !== undefined || props.said.models === true}>
      <div class="flex flex-wrap items-center gap-2 text-[length:var(--text-s)]">
        <For each={props.said.presses.filter((what) => what !== "later" && what !== "close")}>{(what) =>
          <Button type="button" size="sm" variant={what === "update" ? "default" : "outline"} onClick={() => pressed(what)}>{pressNames[what]}</Button>}</For>
        <Show when={props.said.link}>{(link) => <a href={link().to} target="_blank" rel="noreferrer" class="underline">{link().text}</a>}</Show>
        <Show when={props.said.models}><A href={MODELS_PATH} class="underline">Open Models</A></Show>
        <For each={props.said.presses.filter((what) => what === "later" || what === "close")}>{(what) =>
          <Button type="button" size="sm" variant="ghost" onClick={() => pressed(what)}>{pressNames[what]}</Button>}</For>
      </div>
    </Show>
  </div>
}

/** Between the bar and the page, on every page (Layout.tsx). */
export function AppUpdateNotice(props: { readonly inMemory: boolean }): JSX.Element {
  const words = createMemo(() => said(shown()))
  onMount(() => {
    if (!onThisMac()) return
    inMemory = () => props.inMemory
    setLater(storedLater())
    const stops = [watch.open(), onTyped(settle), listen(window, "storage", () => { setLater(storedLater()); settle(); watch.ask() })]
    onCleanup(() => stops.forEach((stop) => stop()))
  })
  const box = "mx-4 mb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 max-[760px]:text-sm"
  return <div class="flex-none"><UpdateStep said={words()} live onPress={press}
    class={words().lines.length === 0 ? "" : words().trouble ? `kos-alert ${box}` : `${box} rounded-lg bg-hover px-3 py-2.5 text-ink shadow-[inset_0_0_0_1px_var(--line)]`} /></div>
}

/** The section "Updates" of the Models page (workspaceHealth.tsx): nothing where this installation cannot update itself from the page. */
export function AppUpdateSection(): JSX.Element {
  const lines = createMemo(() => sectionLines(known()))
  const words = createMemo(() => {
    const now = said(step())
    // What the section tells of the version that is ready stays there: neither can be put off or closed.
    const at = step()
    return { ...now, presses: now.presses.filter((what) => what !== "later" && !(what === "close" && at.kind === "failed" && at.offered !== undefined)), models: false }
  })
  // No look while one is at work or an update is: it would be refused. The button keeps the focus.
  const off = () => goesOn(known()) || lines().looking
  // Opens when there is something to say, and not again at every reading: the person may have closed it. It is never closed by itself: the answer to
  // «Check now» would go with it.
  let box: HTMLDetailsElement | undefined
  const due = createMemo(() => known().answer?.available === true && step().kind !== "nothing")
  createEffect(() => { if (due() && box !== undefined) box.open = true })
  return <Show when={known().answer?.available === true}>
    <details ref={box}>
      <summary>Updates</summary>
      <div class="kos-updates">
        <p>{lines().installed}</p>
        <p class="kos-hint">{lines().checked}</p>
        <UpdateStep said={words()} live={false} class="kos-updates-step" onPress={press} />
        <div role="status"><Show when={lines().status}>{(status) => <p>{status()}</p>}</Show></div>
        <p><Button type="button" variant="outline" size="sm" aria-disabled={off()} onClick={() => { if (!off()) void watch.look() }}>Check now</Button></p>
      </div>
    </details>
  </Show>
}
