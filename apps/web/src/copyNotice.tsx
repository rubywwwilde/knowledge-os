// The notice above every page that the last copy of the library is too old, with the cause (SPEC-357, AC-3; its words and its timing are
// src/copyAge.ts). Layout.tsx puts it between the breadcrumb bar and the page's scrolling part, so it covers nothing and stays through
// navigation. It has no control and takes no focus. The live region is there before its text, so that a screen reader says the text
// when it comes, and not again until it changes.
import { A } from "@solidjs/router"
import { createSignal, For, onCleanup, onMount, Show } from "solid-js"
import { copyPlace, createCopyWatch } from "./copyAge.ts"
import { fetchModels, type Health, readHealth } from "./models.ts"
import { MODELS_PATH } from "./paths.ts"

const [lines, setLines] = createSignal<ReadonlyArray<string>>([])

const inField = () => document.activeElement?.matches("input, textarea, select, [contenteditable]") === true
// Whether something was typed since the field took the focus. A field that only has it, as the search page's on opening, holds nothing back.
let typed = false

const listen = (target: EventTarget, name: string, callback: () => void) => {
  target.addEventListener(name, callback, true)
  return () => target.removeEventListener(name, callback, true)
}

const watch = createCopyWatch({
  read: async () => {
    const outcome = await fetchModels(new AbortController().signal)
    return outcome.kind === "answer" ? readHealth(outcome.answer)?.backup : undefined
  },
  setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
  clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
  hidden: () => document.hidden,
  onVisible: (callback) => listen(document, "visibilitychange", () => { if (!document.hidden) callback() }),
  typing: () => typed && inField(),
  onTyped: (callback) => {
    let later: ReturnType<typeof setTimeout> | undefined
    const stops = [
      listen(document, "keydown", () => { typed = inField() }),
      listen(document, "input", () => { typed = inField() }),
      // A press on something else takes the focus first and is a click only when the button is up again: the page must not move between.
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
}, setLines)

/** The Models page reads the same answer: the notice then says what that page shows. */
export const copyHealthSeen = (health: Health) => watch.seen(health.backup)

export function CopyNotice() {
  onMount(() => onCleanup(watch.open()))
  return (
    <div role="status" class="flex-none">
      <Show when={lines().length > 0}>
        {/* In a small window the text is smaller, and the page keeps half of the height: a longer notice scrolls. */}
        <div class="kos-alert mx-4 mb-2 max-h-[50dvh] overflow-y-auto max-[760px]:text-sm">
          <div class="flex flex-col gap-1"><For each={lines()}>{(line) => <p>{line}</p>}</For>
            {/* The words name the page that holds the buttons; the link goes there. */}
            <Show when={lines().some((line) => line.includes(copyPlace))}><p><A href={MODELS_PATH} class="underline">Open Models</A></p></Show></div>
        </div>
      </Show>
    </div>
  )
}
