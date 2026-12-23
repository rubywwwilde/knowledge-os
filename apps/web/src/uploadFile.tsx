// A selection, its binding, any outstanding decision and an uncertain send
// live only in this tab. Navigation inside the Lake keeps the tab. A workspace
// switch loads a new page and cannot inherit the File or the request key.
import { A } from "@solidjs/router"
import { Schema } from "effect"
import { Upload } from "lucide-solid"
import { createSignal, For, type JSX, onMount, Show } from "solid-js"
import { exactSize, modifiedTime, type Repeat, uploadFile } from "./files.ts"
import { objectPath } from "./paths.ts"
import { Button } from "./ui/button.tsx"
import { api, workspace } from "./workspace.ts"

const uuid = Schema.String.check(Schema.isUUID())
const contentId = Schema.String.check(Schema.isPattern(/^sha256:[0-9a-f]{64}$/))
const workspaces = Schema.Struct({ workspaces: Schema.Array(Schema.Struct({ id: Schema.String })) })
const version = { id: uuid, version: Schema.Int, contentId }
const Receipt = Schema.Struct({ ...version, replayed: Schema.Boolean })
const Problem = Schema.Struct({ message: Schema.String, code: Schema.optionalKey(Schema.String) })
const Choice = Schema.Struct({
  code: Schema.Literal("choice_required"), message: Schema.String, expectedContentId: contentId,
  candidates: Schema.Array(Schema.Struct({
    ...version, name: Schema.String, size: Schema.Int, modifiedAt: Schema.String,
    sameContent: Schema.Boolean, earlierMatch: Schema.Boolean
  }))
})

interface Binding { readonly id: string; readonly setup: string | null }
interface Selection {
  readonly file: File
  readonly pin: Binding
  readonly key: string
  readonly confirmed?: Record<string, string>
}

const [pin, setPin] = createSignal<Binding>()
const [sending, setSending] = createSignal<string>()
const [refusal, setRefusal] = createSignal<string>()
const [receipt, setReceipt] = createSignal<typeof Receipt.Type>()
const [pending, setPending] = createSignal<Selection>()
const [choice, setChoice] = createSignal<typeof Choice.Type>()
// An ordinary workspace asks about a repeat by content; the protected profile asks by version.
const [repeat, setRepeat] = createSignal<Repeat>()
// The file that got a new version: no new row appears for it, so the page says so.
const [versioned, setVersioned] = createSignal<string>()
const [blocked, setBlocked] = createSignal(false)

const cancel = () => {
  setPending(undefined)
  setChoice(undefined)
  setRepeat(undefined)
  setVersioned(undefined)
  setRefusal(undefined)
  setReceipt(undefined)
}
const stop = () => {
  cancel()
  setBlocked(true)
  setRefusal("The workspace changed. Reopen the intended workspace before uploading.")
}
const check = async (expected?: Binding) => {
  try {
    const response = await fetch("/workspaces", { cache: "no-store", redirect: "error" })
    if (!response.ok) throw new Error()
    const listed = Schema.decodeUnknownSync(workspaces)(await response.json())
    const flag = response.headers.get("x-kwiz-upload")
    const setup = response.headers.get("x-kwiz-setup")
    const id = workspace.id
    if (!listed.workspaces.some((w) => w.id === id) ||
      (flag === null ? setup !== null : flag !== "1" || !Schema.is(uuid)(setup)) ||
      (expected && (expected.id !== id || expected.setup !== setup))) {
      stop()
      return false
    }
    if (!expected) setPin({ id, setup })
    return true
  } catch {
    setRefusal("Could not verify the workspace. Nothing was sent on this attempt. Retry or reopen the workspace.")
    return false
  }
}

const uncertain = "The upload may have been saved. Retry to check the original request."
const send = async (request: Selection) => {
  if (sending() !== undefined || blocked()) return
  const { file, pin, key, confirmed } = request
  cancel()
  setSending(file.name)
  try {
    if (!await check(pin)) {
      if (!blocked()) setPending(request)
      return
    }
    if (pin.setup === null) {
      const answer = await uploadFile(file, confirmed)
      if ("repeat" in answer) {
        setRepeat(answer.repeat)
        setPending(request)
      } else if (confirmed?.["action"] === "version") setVersioned(answer.id)
      return
    }
    const query = new URLSearchParams({ name: file.name, modified: String(file.lastModified), ...confirmed })
    const response = await fetch(api(`/files?${query}`), {
      method: "POST", body: file, redirect: "error",
      headers: { "Idempotency-Key": key, "X-Kwiz-Setup": pin.setup }
    })
    const answer: unknown = await response.json()
    if (response.ok) {
      setReceipt(Schema.decodeUnknownSync(Receipt)(answer))
    } else if (response.status === 409 && Schema.is(Choice)(answer)) {
      setChoice(answer)
      setPending(request)
    } else {
      const problem = Schema.decodeUnknownSync(Problem)(answer)
      if (problem.code === "setup_mismatch") return stop()
      if (response.status >= 500) setPending(request)
      setRefusal(problem.message)
    }
  } catch (error) {
    if (pin.setup !== null) {
      setPending(request)
      setRefusal(uncertain)
    } else {
      // A refusal of the choice, such as a file that changed meanwhile, is read with the question gone. A server that is
      // only behind (5xx) is asked again by the person: the file stays selected.
      if (error instanceof Error && "status" in error && Number(error.status) >= 500) setPending(request)
      setRefusal(error instanceof Error ? error.message : "Something went wrong.")
    }
  } finally {
    setSending(undefined)
  }
}

function confirm(confirmed: Record<string, string>) {
  const original = pending()
  const prompt = choice() ?? repeat()
  if (original && prompt) void send({
    ...original, key: crypto.randomUUID(),
    confirmed: { expectedContentId: prompt.expectedContentId, ...confirmed }
  })
}

export function UploadFile(): JSX.Element {
  let input: HTMLInputElement | undefined
  onMount(() => { if (!pin() && !blocked()) void check() })
  const disabled = () => !pin() || blocked() || !!pending() || sending() !== undefined
  return (
    <>
      <button
        type="button"
        class="kos-new kos-new-object"
        aria-disabled={disabled()}
        onClick={() => { if (!disabled()) input?.click() }}
      >
        <Upload size={16} aria-hidden="true" />
        <span class="kos-truncate">{sending() === undefined ? "Upload file" : `Uploading ${sending()}…`}</span>
      </button>
      <input
        ref={input}
        type="file"
        hidden
        disabled={disabled()}
        onChange={(event) => {
          const file = event.currentTarget.files?.[0]
          event.currentTarget.value = ""
          const binding = pin()
          if (file && binding && !disabled()) void send({ file, pin: binding, key: binding.setup ? crypto.randomUUID() : "" })
        }}
      />
      <Show when={refusal()}>{(message) => <p role="alert" class="kos-error kos-upload-refusal">{message()}</p>}</Show>
      <Show when={receipt()}>{(saved) =>
        <p role="status" class="kos-upload-refusal">
          {saved().replayed ? "Previously saved" : "Saved"} version {saved().version}.{" "}
          <A class="underline" href={objectPath(saved().id)}>Open current version</A>
          {saved().replayed && " The current version may have changed."}
        </p>
      }</Show>
      <Show when={versioned()}>{(id) =>
        <p role="status" class="kos-upload-refusal">
          Saved as a new version of an existing file.{" "}
          <A class="underline" href={objectPath(id())}>Open the file</A>
        </p>
      }</Show>
      <Show when={pending()}>{(request) =>
        <section aria-label="Pending upload" class="kos-upload-refusal space-y-2 break-words">
          <strong>{request().file.name}</strong>
          <Show when={repeat()}>{(question) => <Question question={question()} />}</Show>
          <Show when={choice()}>{(prompt) => <>
            <p>{prompt().message}</p>
            <For each={prompt().candidates}>{(match) =>
              <div class="space-y-1">
                <A class="underline" href={objectPath(match.id)}>Open {match.name || "Untitled"}</A>{" · "}{match.id}
                <p>Version {match.version} · {exactSize(match.size)} · {modifiedTime(match.modifiedAt)}</p>
                <p>{match.sameContent ? "Matches the current version." : "Different from the current version."}
                  {match.earlierMatch && " Matches an earlier version."}</p>
                <div class="flex flex-wrap gap-2">
                  <Button type="button" variant="outline" size="sm" onClick={cancel}>Keep existing</Button>
                  <Show when={!match.sameContent}>
                    <Button type="button" variant="outline" size="sm" onClick={() => confirm({
                      action: "version", fileId: match.id, baseVersion: String(match.version)
                    })}>Save as new version</Button>
                  </Show>
                </div>
              </div>
            }</For>
            <Button type="button" variant="outline" size="sm" onClick={() => confirm({ action: "copy" })}>Create separate copy</Button>
          </>}</Show>
          <Show when={!choice() && !repeat()}>
            <Button type="button" variant="outline" size="sm" onClick={() => void send(request())}>Retry</Button>
          </Show>
          <Button type="button" variant="outline" size="sm" class="ml-2" onClick={cancel}>Cancel</Button>
        </section>
      }</Show>
    </>
  )
}

// The question about an upload that repeats files of an ordinary workspace: which case it is, each file named, and the
// choices. Nothing was recorded when it was asked.
function Question(props: { readonly question: Repeat }): JSX.Element {
  const first = () => props.question.candidates[0]
  const lead = () => first()?.sameContent ? "The same content is already here."
    : first()?.earlierMatch ? "This content was here in an earlier version."
    : "A file of this name has other content."
  return <>
    <div tabindex="-1" aria-label="What to do with this upload" ref={(el) => queueMicrotask(() => el.focus())}>
      <p role="status">{lead()}</p>
    </div>
    <For each={props.question.candidates}>{(match) =>
      <div class="space-y-1">
        <Show when={!match.trashed} fallback={<span>{match.name || "Untitled"} · In the trash</span>}>
          <A class="underline" href={objectPath(match.id)}>Open {match.name || "Untitled"}</A>
        </Show>
        <Show when={match.path}>{(path) => <span> · {path()}</span>}</Show>
        <Show when={match.gone}><span> · Gone from its folder</span></Show>
        <p>{exactSize(match.size)} · {modifiedTime(match.modifiedAt)}</p>
        <p>{match.sameContent ? "The same content as its current version."
          : match.earlierMatch ? "The same content as an earlier version." : "This file has other content."}</p>
        <div class="flex flex-wrap gap-2">
          <Show when={!match.trashed}>
            <Button type="button" variant="outline" size="sm" aria-label={`Keep existing ${match.name || "Untitled"}`} onClick={cancel}>Keep existing</Button>
          </Show>
          <Show when={!match.trashed && match.path === null && !match.sameContent}>
            <Button type="button" variant="outline" size="sm" aria-label={`Save as new version of ${match.name || "Untitled"}`} onClick={() => confirm({
              action: "version", fileId: match.id, baseContentId: match.contentId
            })}>Save as new version</Button>
          </Show>
        </div>
      </div>
    }</For>
    <Show when={props.question.more > 0}><p>{props.question.more === 1 ? "1 more file matches." : `${props.question.more} more files match.`}</p></Show>
    <Button type="button" variant="outline" size="sm" onClick={() => confirm({ action: "copy" })}>Create separate copy</Button>
  </>
}
