// The sign-in (SPEC-362), in place of any workspace when access keys are on and this browser has no right key: src/index.tsx shows it before the
// library opens. To sign in is to ask the server for its workspaces with the key; there is no other address for it. The key is then kept in this
// browser (src/accessKey.ts) and the page loads itself again.
import { createSignal, onCleanup, onMount, Show } from "solid-js"
import { closeOthers, fetchWithKey, keepKey, keyedFetch, keyWasLost, otherPages, readKey } from "./accessKey.ts"
import { Button } from "./ui/button.tsx"
import { inputClass } from "./ui/input.ts"
import { askWorkspaces, type Refusal } from "./workspaces.ts"

const wrong = "This key does not open Knowledge OS. Check that you copied all of it."
export const refusalWords: Readonly<Record<Refusal, string>> = {
  key_needed: wrong,
  key_unknown: wrong,
  other_key: "This is an agent's key. It opens only its workspace's MCP address. Sign in with your own key.",
  keys_unreadable: "The keys' file cannot be read, so nobody is let in. See below."
}

/** The folder of a second installation is named after the port on its Mac, which a page on another device does not know. */
const port = () => ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) ? location.port : "port"

const fresh: RequestInit = { cache: "no-store", redirect: "error" }

/** `refusal`: what the server said when this page opened. Nobody has typed a key by then, so only this is told at once: a file that cannot be read,
 * and a key that the window did not keep over the reload. */
export function SignIn(props: { readonly refusal: Refusal }) {
  const [said, setSaid] = createSignal(
    props.refusal === "keys_unreadable" ? refusalWords.keys_unreadable
    : props.refusal === "key_needed" && keyWasLost() ? "This window does not keep the key. Open Knowledge OS in an ordinary window." : ""
  )
  const [others, setOthers] = createSignal(0)
  const [busy, setBusy] = createSignal(false)
  let field: HTMLInputElement | undefined
  const signIn = async () => {
    // Read from the field itself: a password manager need not tell the page that it has filled it.
    const key = field?.value.trim() ?? ""
    if (busy() || key === "") return
    setBusy(true)
    setSaid("")
    setOthers(0)
    try {
      // A header takes no other characters, and no key has any.
      const answer = /^[!-~]+$/.test(key) ? await askWorkspaces((url) => fetchWithKey(key, url, fresh)) : "key_unknown"
      if (typeof answer === "string") setSaid(refusalWords[answer])
      else if (answer === undefined) setSaid("The server can't be reached.")
      else {
        const open = await otherPages()
        if (open === 0) {
          await keepKey(key)
          location.reload()
          return
        }
        setOthers(open)
      }
    } catch {
      setSaid("This browser can't keep the key at this address.")
    }
    setBusy(false)
    if (others() === 0) field?.focus()
  }
  // Another page of this browser may have signed in meanwhile, or the keys were turned off.
  const look = async () => {
    if (document.hidden || busy()) return
    await readKey()
    if (Array.isArray(await askWorkspaces((url) => keyedFetch(url, fresh))) && !busy()) location.reload()
  }
  const seen = () => void look()
  onMount(() => {
    document.addEventListener("visibilitychange", seen)
    window.addEventListener("focus", seen)
    field?.focus()
  })
  onCleanup(() => {
    document.removeEventListener("visibilitychange", seen)
    window.removeEventListener("focus", seen)
  })
  return (
    <main class="kos-page">
      <h1 class="kos-title">Knowledge OS</h1>
      <p class="mt-4">This Knowledge OS is closed with an access key.</p>
      <form class="max-w-md" onSubmit={(event) => { event.preventDefault(); void signIn() }}>
        {/* For password managers, which keep a key under a name; the address tells two installations apart. */}
        <input class="sr-only" type="text" autocomplete="username" value={location.host} readOnly tabIndex={-1} aria-hidden="true" />
        <label class="kos-ws-field">
          <span>Your key</span>
          <input ref={field} class={`${inputClass} kos-ws-input`} type="password" autocomplete="current-password" spellcheck={false} required />
        </label>
        <div role="alert">
          <Show when={said()}>{(text) => <p class="kos-error">{text()}</p>}</Show>
          <Show when={others()}>{(open) => <p class="kos-error">{closeOthers(open())}</p>}</Show>
        </div>
        <p class="mt-4 flex gap-2">
          <Button type="submit" aria-disabled={busy()}>{others() > 0 ? "Look again" : "Sign in"}</Button>
          <Show when={others() > 0}><Button type="button" variant="outline" onClick={() => setOthers(0)}>Cancel</Button></Show>
        </p>
      </form>
      <p class="kos-hint">Changes made in this browser and not sent yet are kept. Do not clear this site's data.</p>
      <details class="mt-6" open={props.refusal === "keys_unreadable"}>
        <summary class="cursor-pointer font-medium">I have lost my key</summary>
        <p class="kos-hint">
          Nothing of the library is lost. On the Mac where Knowledge OS runs, open the file “Состояние” in the folder “Knowledge OS” of your home
          folder, or in “Knowledge OS ({port()})” if there are two. It names this address and one file to delete. Then open this page
          again and turn the keys on anew.
        </p>
      </details>
    </main>
  )
}
