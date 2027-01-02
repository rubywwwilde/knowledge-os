// The notice above every page that the library cannot be written now, with what to do (src/storageTrouble.ts). It is there within seconds
// and goes by itself. The live region is there before its text, so that a screen reader says the text when it comes. The same question tells
// when this browser was signed out meanwhile (SPEC-362): the key was replaced, or keys were turned on in another browser.
import { createSignal, For, onCleanup, onMount, Show } from "solid-js"
import { browserFetch } from "./replica.ts"
import { readStorage, storageLines } from "./storageTrouble.ts"
import { api } from "./workspace.ts"

const everyMs = 10_000

export function StorageNotice() {
  const [lines, setLines] = createSignal<ReadonlyArray<string>>([], { equals: (a, b) => a.join("\n") === b.join("\n") })
  const [signedOut, setSignedOut] = createSignal(false)
  onMount(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    let stopped = false
    const look = async () => {
      clearTimeout(timer)
      try {
        // Whatever the status: the launcher answers 503 while no server runs. No answer at all leaves what the page says as it is.
        const response = await browserFetch(api("/configuration/storage"), { cache: "no-store", signal: AbortSignal.timeout(everyMs) })
        const answer: unknown = await response.json().catch(() => undefined)
        if (!stopped) {
          setLines(storageLines(readStorage(answer)))
          setSignedOut(response.status === 401)
        }
      } catch { /* the app is starting, or closed */ }
      if (!stopped && !document.hidden) timer = setTimeout(look, everyMs)
    }
    const seen = () => { if (!document.hidden) void look() }
    document.addEventListener("visibilitychange", seen)
    onCleanup(() => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener("visibilitychange", seen)
    })
    void look()
  })
  return (
    <div role="status" class="flex-none">
      <Show when={lines().length > 0}>
        <div class="kos-alert mx-4 mt-2 max-h-[50dvh] overflow-y-auto max-[760px]:text-sm">
          <div class="flex flex-col gap-1"><For each={lines()}>{(text) => <p>{text}</p>}</For></div>
        </div>
      </Show>
      <Show when={signedOut()}>
        <div class="kos-alert mx-4 mt-2 max-[760px]:text-sm">
          <p>This browser is signed out. What you changed here stays in this browser and is sent after you sign in.</p>
          {/* The page does not load itself: something may be typed in it. */}
          <button type="button" onClick={() => location.reload()}>Sign in</button>
        </div>
      </Show>
    </div>
  )
}
