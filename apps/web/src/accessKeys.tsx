// The access keys, at the end of the Models page (SPEC-362). Off: what every program on this Mac can do, what keys do not stop, and the switch.
// On: the agents' keys, each for one workspace, and a new owner's key. Each change is asked about first. A key is shown once, when the server has
// made it, and the owner's own is in this browser by then (src/accessKey.ts). The server answers these addresses to this Mac alone, so on another
// device nothing is shown here. `/access` is the server's own, as `/workspaces` is, so it is not prefixed (src/workspace.ts, `api`).
import { Dialog } from "@kobalte/core/dialog"
import { Option, Schema } from "effect"
import { createSignal, For, type JSX, onCleanup, onMount, Show } from "solid-js"
import { closeOthers, forgetKey, keepKey, otherPages } from "./accessKey.ts"
import { browserFetch } from "./replica.ts"
import { typedMark } from "./screen/typed.ts"
import { Button } from "./ui/button.tsx"
import { inputClass } from "./ui/input.ts"
import { fetchWorkspaces, type WorkspaceEntry } from "./workspaces.ts"
import "./workspaceHealth.css"

const AgentKey = Schema.Struct({ id: Schema.String, name: Schema.String, workspace: Schema.String, made: Schema.String })
type AgentKey = typeof AgentKey.Type
const Access = Schema.Struct({
  state: Schema.Literals(["off", "on"]),
  ready: Schema.Boolean,
  made: Schema.optionalKey(Schema.NullOr(Schema.String)),
  keys: Schema.Array(AgentKey)
})
export type Access = typeof Access.Type

const when = (iso: string) => new Date(iso).toLocaleString()

/** What the person has pressed and is asked about. */
export type Question =
  | { readonly kind: "on" }
  | { readonly kind: "owner" }
  | { readonly kind: "off" }
  | { readonly kind: "remove"; readonly key: AgentKey }
const asked = (question: Question): { readonly text: string; readonly yes: string } => {
  switch (question.kind) {
    case "on": return { yes: "Turn on", text: "Agents that are connected now stop until you give each a key. In your other browsers and devices, reload the pages that are open: they ask for your key." }
    case "owner": return { yes: "Make a new key", text: "Your old key stops at once in every browser. Agents' keys stay. Do this when a program may have seen your key." }
    case "off": return { yes: "Turn off", text: "Every program on this Mac can read and change the library again. Your key and all agents' keys stop for good." }
    case "remove": return { yes: "Take away", text: `${question.key.name} stops at once. What it has read, it keeps.` }
  }
}

/** The address an agent uses, always by its number: another program could answer for the name `localhost`. The default workspace's name has no ID. */
export const agentLines = (key: string, workspace: Pick<WorkspaceEntry, "id" | "default" | "mcp">, port: string) => {
  const address = `http://127.0.0.1${port === "" ? "" : `:${port}`}${workspace.mcp}`
  const header = `Authorization: Bearer ${key}`
  return { address, header, command: `claude mcp add --transport http knowledge-os${workspace.default ? "" : `-${workspace.id}`} ${address} --header "${header}"` }
}

export interface AccessKeysViewProps {
  readonly access: Access
  readonly workspaces: ReadonlyArray<WorkspaceEntry> | undefined
  readonly question: Question | undefined
  /** How many other pages are in the way of the change that was asked about. */
  readonly others: number
  readonly note: string
  readonly busy: boolean
  readonly onAsk: (question: Question) => void
  readonly onYes: (question: Question) => void
  readonly onCancel: () => void
  readonly onNew: () => void
  readonly boxRef?: (element: HTMLDivElement) => void
  readonly cancelRef?: (element: HTMLButtonElement) => void
}

export function AccessKeysView(props: AccessKeysViewProps): JSX.Element {
  const Press = (press: { readonly name: string; readonly label?: string; readonly class?: string; readonly onPress: () => void }) =>
    <Button type="button" variant="outline" size="sm" class={press.class} aria-disabled={props.busy} aria-label={press.label} onClick={() => { if (!props.busy) press.onPress() }}>{press.name}</Button>
  const Asked = (at: { readonly question: Question }) => <>
    <p>{props.others > 0 ? closeOthers(props.others) : asked(at.question).text}</p>
    <p>
      <Press name={props.others > 0 ? "Look again" : asked(at.question).yes} onPress={() => props.onYes(at.question)} />
      <Button type="button" variant="outline" size="sm" class="ml-2" ref={props.cancelRef} onClick={() => props.onCancel()}>Cancel</Button>
    </p>
  </>
  const place = (key: AgentKey) => props.workspaces?.find((entry) => entry.id === key.workspace)?.name
    ?? (props.workspaces === undefined ? key.workspace : `${key.workspace}: this workspace is not in the library now`)
  return <section class="kos-health" aria-labelledby="access-title">
    <h2 id="access-title" class="kos-search-name">Access keys</h2>
    <div class="kos-copy-disk outline-none" tabIndex={-1} ref={props.boxRef}>
      <Show when={props.access.state === "on"} fallback={<>
        <p>Every program on this Mac can read and change this library through its address. With access keys on, only browsers where you signed in and agents you gave a key can.</p>
        <Show when={props.access.ready} fallback={<p>Access keys need an installation where <code>setup</code> was run.</p>}>
          <Show when={props.question} fallback={<p><Press name="Turn on access keys…" onPress={() => props.onAsk({ kind: "on" })} /></p>}>{(question) => <Asked question={question()} />}</Show>
        </Show>
        <p class="kos-hint"><strong>What keys do not stop.</strong> A program that runs under your Mac account can still open the library's files on the disk, its copies and this browser's data, and can remove the keys or add its own.
          A program that takes this address while Knowledge OS is closed can receive a key that is sent there. Keys close the address, not the disk.</p>
      </>}>
        <p>Access keys are on{props.access.made ? ` since ${when(props.access.made)}` : ""}.</p>
        <Show when={props.question} fallback={<>
          <h3>Agents' keys</h3>
          <Show when={props.access.keys.length > 0} fallback={<p>No agent has a key yet.</p>}>
            <ul class="kos-copy-disks">
              <For each={props.access.keys}>{(key) => <li>
                <span class="mr-2"><span class="kos-copy-disk-name">{key.name}</span><span class="kos-hint"> · {place(key)} · {when(key.made)}</span></span>
                <Press name="Take away" label={`Take away: ${key.name}`} onPress={() => props.onAsk({ kind: "remove", key })} />
              </li>}</For>
            </ul>
          </Show>
          <p><Press name="New key…" onPress={() => props.onNew()} /></p>
          <p>
            <Press name="New owner's key…" onPress={() => props.onAsk({ kind: "owner" })} />
            <Press name="Turn off access keys…" class="ml-2" onPress={() => props.onAsk({ kind: "off" })} />
          </p>
        </>}>{(question) => <Asked question={question()} />}</Show>
      </Show>
      <div role="status"><Show when={props.note}><p>{props.note}</p></Show></div>
    </div>
  </section>
}

/** A line to take along: the text, and a button that copies it. */
function Line(props: { readonly name?: string; readonly text: string }) {
  const [copied, setCopied] = createSignal(false)
  const copy = () => void navigator.clipboard.writeText(props.text).then(() => {
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }, () => undefined)
  return <div class="mt-3">
    <Show when={props.name}><p class="kos-hint">{props.name}</p></Show>
    <div class="mt-1 flex items-start gap-2">
      <code class="min-w-0 flex-1 select-all break-all rounded-control bg-hover px-2 py-1 text-[length:var(--text-s)]">{props.text}</code>
      <Button type="button" variant="outline" size="sm" aria-label={props.name === undefined ? undefined : `Copy: ${props.name}`} onClick={copy}>{copied() ? "Copied" : "Copy"}</Button>
      <span class="sr-only" role="status">{copied() ? "Copied" : ""}</span>
    </div>
  </div>
}

/** What is shown once. */
type Made = { readonly key: string; readonly agent?: { readonly name: string; readonly workspace: WorkspaceEntry } }

function MadeKey(props: { readonly made: Made; readonly close: () => void }) {
  return <Show when={props.made.agent} fallback={<>
    <Dialog.Title class="kos-h2">Your key</Dialog.Title>
    <Dialog.Description class="kos-dialog-lede">
      This is your key. Save it now, for example in a password manager. It opens everything and is not shown again.
    </Dialog.Description>
    <Line text={props.made.key} />
    <footer class="kos-dialog-foot"><Button type="button" onClick={() => props.close()}>I have saved it</Button></footer>
  </>}>{(agent) => {
    const lines = () => agentLines(props.made.key, agent().workspace, location.port)
    return <>
      <Dialog.Title class="kos-h2">The key of {agent().name}</Dialog.Title>
      <Dialog.Description class="kos-dialog-lede">It opens the workspace {agent().workspace.name} and is not shown again.</Dialog.Description>
      <Line name="Address" text={lines().address} />
      <Line name="Header" text={lines().header} />
      <Line name="For Claude Code" text={lines().command} />
      <p class="kos-hint">If the agent was connected before, remove that connection first. The agent keeps this key in its own settings; do not put it into a file that you share.</p>
      <footer class="kos-dialog-foot"><Button type="button" onClick={() => props.close()}>Done</Button></footer>
    </>
  }}</Show>
}

function NewKey(props: { readonly workspaces: ReadonlyArray<WorkspaceEntry>; readonly make: (name: string, workspace: WorkspaceEntry) => Promise<void>; readonly close: () => void }) {
  const [name, setName] = createSignal("")
  // Nothing is chosen beforehand: a quick press must not give the personal workspace away.
  const [id, setId] = createSignal("")
  const [refusal, setRefusal] = createSignal("")
  const [busy, setBusy] = createSignal(false)
  const make = async () => {
    const workspace = props.workspaces.find((entry) => entry.id === id())
    if (busy() || workspace === undefined) return
    setBusy(true)
    setRefusal("")
    await props.make(name().trim(), workspace).catch((error: unknown) => setRefusal(said(error)))
    setBusy(false)
  }
  return <form onSubmit={(event) => { event.preventDefault(); void make() }}>
    <Dialog.Title class="kos-h2">New key</Dialog.Title>
    <label class="kos-ws-field">
      <span>Name</span>
      <input class={`${inputClass} kos-ws-input`} autocomplete="off" required data-typed={busy() ? undefined : typedMark(name())} value={name()} onInput={(event) => setName(event.currentTarget.value)} />
    </label>
    <label class="kos-ws-field">
      <span>Workspace</span>
      <select class={`${inputClass} kos-ws-input`} required value={id()} onChange={(event) => setId(event.currentTarget.value)}>
        <option value="" disabled>Choose a workspace</option>
        <For each={props.workspaces}>{(entry) => <option value={entry.id}>{entry.name}</option>}</For>
      </select>
    </label>
    <Show when={refusal()}>{(text) => <p role="alert" class="kos-error kos-dialog-error">{text()}</p>}</Show>
    <footer class="kos-dialog-foot">
      <Button type="button" variant="outline" onClick={() => props.close()}>Cancel</Button>
      <Button type="submit" aria-disabled={busy()}>Make the key</Button>
    </footer>
  </form>
}

const unreached = "The server can't be reached."
const said = (error: unknown) => error instanceof Error ? error.message : unreached
/** Asks for a change. Answers with what the server gave, or throws an error with its reason in words for the person. */
const change = async (path: string, body: object): Promise<string | undefined> => {
  const response = await browserFetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }).catch(() => {
    throw new Error(unreached)
  })
  const answer = await response.json().catch(() => undefined) as { key?: unknown; message?: unknown } | undefined
  if (response.ok) return typeof answer?.key === "string" ? answer.key : undefined
  throw new Error(typeof answer?.message === "string" ? answer.message : unreached)
}

export function AccessKeys() {
  const [access, setAccess] = createSignal<Access | undefined>(undefined, { equals: (a, b) => JSON.stringify(a) === JSON.stringify(b) })
  const [workspaces, setWorkspaces] = createSignal<ReadonlyArray<WorkspaceEntry>>()
  const [question, setQuestion] = createSignal<Question>()
  const [others, setOthers] = createSignal(0)
  const [note, setNote] = createSignal("")
  const [busy, setBusy] = createSignal(false)
  const [making, setMaking] = createSignal(false)
  const [made, setMade] = createSignal<Made>()
  let box: HTMLDivElement | undefined
  let cancel: HTMLButtonElement | undefined
  let sheet: HTMLDivElement | undefined
  /** When the button that had the focus goes, whoever uses the keyboard goes on from here. */
  const ask = (next: Question | undefined) => {
    setNote("")
    setOthers(0)
    setQuestion(next)
    if (next !== undefined) cancel?.focus()
    else if (document.activeElement === document.body) box?.focus({ preventScroll: true })
  }
  const load = async () => {
    try {
      const response = await browserFetch("/access", { cache: "no-store" })
      // Not for this page: another device, or a browser that is signed out. While the server is closed, what is shown stays.
      if (!response.ok) return response.status < 500 ? void setAccess(undefined) : undefined
      const now = Option.getOrUndefined(Schema.decodeUnknownOption(Access)(await response.json()))
      if (now?.state === "on") setWorkspaces(await fetchWorkspaces())
      // Changed by another hand: what was asked here is not true any more.
      if (now?.state !== access()?.state) setQuestion(undefined)
      setAccess(now)
    } catch { /* no answer */ }
  }
  const yes = async (asked: Question) => {
    if (busy()) return
    setBusy(true)
    setNote("")
    try {
      if (asked.kind === "remove" || asked.kind === "off") {
        if (asked.kind === "remove") await change("/access/keys/remove", { id: asked.key.id })
        else {
          await change("/access/off", {})
          await forgetKey().catch(() => undefined)
        }
        ask(undefined)
      } else if (setOthers(await otherPages()) === 0) {
        const key = await change(`/access/${asked.kind}`, {})
        if (key === undefined) throw new Error(unreached)
        // Kept before it is shown, so closing the page too early loses nothing. Where it can't be kept, the page asks for it after the reload.
        await keepKey(key).catch(() => undefined)
        ask(undefined)
        setMade({ key })
      }
    } catch (error) {
      setNote(said(error))
    }
    setBusy(false)
    if (others() === 0) await load()
  }
  const make = async (name: string, workspace: WorkspaceEntry) => {
    const key = await change("/access/keys", { name, workspace: workspace.id })
    if (key === undefined) throw new Error(unreached)
    setMade({ key, agent: { name, workspace } })
    setMaking(false)
    sheet?.focus()
    void load()
  }
  const isOwners = () => made() !== undefined && made()?.agent === undefined
  // The list shows a key that was added or taken away by another hand.
  const seen = () => { if (!document.hidden) void load() }
  onMount(() => {
    document.addEventListener("visibilitychange", seen)
    void load()
  })
  onCleanup(() => {
    document.removeEventListener("visibilitychange", seen)
    // Left by the browser's Back with the new key on the screen: the sync worker has none yet, or the old one, until the page loads itself again.
    if (isOwners()) location.reload()
  })
  return <>
    <Show when={access()}>{(now) =>
      <AccessKeysView access={now()} workspaces={workspaces()} question={question()} others={others()} note={note()} busy={busy()}
        boxRef={(element) => { box = element }} cancelRef={(element) => { cancel = element }}
        onAsk={ask} onYes={(asked) => void yes(asked)} onCancel={() => ask(undefined)} onNew={() => { ask(undefined); setMaking(true) }} />
    }</Show>
    {/* A key that is shown has one way out, the button under it. */}
    <Dialog open={making() || made() !== undefined} onOpenChange={(open) => { if (!open && made() === undefined) setMaking(false) }}>
      <Dialog.Portal>
        <Dialog.Overlay class="kos-dialog-veil" />
        <div class="kos-dialog-place">
          {/* In a low window it scrolls: the button under an agent's key is its one way out. */}
          <Dialog.Content class="kos-dialog overflow-y-auto" ref={sheet} onCloseAutoFocus={() => box?.focus({ preventScroll: true })}>
            <Show when={made()} fallback={<NewKey workspaces={workspaces() ?? []} make={make} close={() => setMaking(false)} />}>
              {(shown) => <MadeKey made={shown()} close={() => isOwners() ? location.reload() : setMade(undefined)} />}
            </Show>
          </Dialog.Content>
        </div>
      </Dialog.Portal>
    </Dialog>
  </>
}
