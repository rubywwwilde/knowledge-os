// The disk for the daily copies, on Models → Storage and backup (SPEC-359). The person sees the disks that can hold copies, chooses one and can ask
// for a copy now. The page sends the UUID of a disk and never a path; the server's program writes the wish down and the agent of this Mac does the
// rest. The copy closes Knowledge OS, so the page keeps asking while it is away and shows the end when it is back. The answer to a press says only
// whether a copy was made. Its date and why there is none come from the page's one reading of the health, in the words of copyAge.ts.
import { Schema } from "effect"
import { createEffect, createSignal, For, type JSX, on, onCleanup, onMount, Show } from "solid-js"
import { causeByButton, notTakenAfterMs, notTakenSentence, refusalSentence } from "./copyAge.ts"
import type { Health } from "./models.ts"
import { browserFetch } from "./replica.ts"
import { Button } from "./ui/button.tsx"
import { api, base } from "./workspace.ts"

type Backup = Health["backup"]

const RequestId = Schema.String.check(Schema.isPattern(/^[0-9A-Za-z-]{1,64}$/))
const Copies = Schema.Struct({
  available: Schema.Boolean,
  chosen: Schema.NullOr(Schema.Struct({ name: Schema.String, ready: Schema.Boolean })),
  pending: Schema.NullOr(Schema.Struct({ id: RequestId, at: Schema.String, taken: Schema.Boolean })),
  answer: Schema.NullOr(Schema.Struct({ id: RequestId, copied: Schema.Boolean, interrupted: Schema.Boolean }))
})
export type Copies = typeof Copies.Type
const Disks = Schema.Struct({
  disks: Schema.Array(Schema.Struct({ uuid: Schema.String, name: Schema.String, free: Schema.Finite, encrypted: Schema.Boolean })).check(Schema.isMaxLength(64))
})
export type Disk = (typeof Disks.Type)["disks"][number]
export const decodeCopies = (value: unknown) => Schema.decodeUnknownOption(Copies)(value)
export const decodeDisks = (value: unknown) => Schema.decodeUnknownOption(Disks)(value)

export const askEvery = 3000

/** The request this page waits for, and since when. */
export interface Followed { readonly id: string; readonly at: number }

export type Status =
  | { readonly kind: "idle" }
  | { readonly kind: "waiting" | "working" | "closed" | "stuck" }
  | { readonly kind: "ended"; readonly copied: boolean; readonly at: number }

/** Where the request stands, from what the server says now: nothing while it is closed for the copy. Another page or the window may have asked
 * since. That wish took the place of this request or came after it, so what became of it holds for both. */
export const statusOf = (copies: Copies | undefined, followed: Followed | undefined, now: number): Status => {
  if (followed === undefined) return { kind: "idle" }
  if (copies === undefined) return { kind: "closed" }
  if (copies.pending !== null) return { kind: copies.pending.taken ? "working" : now - followed.at > notTakenAfterMs ? "stuck" : "waiting" }
  // Neither waiting nor taken: a look has answered. Without an answer nothing is left of the request.
  return copies.answer === null ? { kind: "idle" } : { kind: "ended", copied: copies.answer.copied, at: followed.at }
}
const goesOn = (status: Status) => status.kind !== "idle" && status.kind !== "ended"

/** What this part knows beside the health: the server's last answer, the request it follows and where that stands. */
export interface Known { readonly copies: Copies | undefined; readonly followed: Followed | undefined; readonly status: Status }

/** The next reading. A request has ended only when the health was read again after it (`changed`), so that its answer never stands beside an
 * older date or cause. Until that is had the server counts as closed, and is asked again. */
export const nextKnown = async (last: Known, read: () => Promise<Copies | undefined>, changed: () => Promise<boolean>): Promise<Known> => {
  const copies = await read()
  // Also a wish made elsewhere, such as in the window «Копия на диск», or before a reload.
  const followed = copies?.pending ? { id: copies.pending.id, at: Date.parse(copies.pending.at) || Date.now() } : last.followed
  const status = statusOf(copies, followed, Date.now())
  const unread = status.kind === "ended" && last.status.kind !== "ended" && !(await changed())
  return { copies: copies ?? last.copies, followed: status.kind === "idle" ? undefined : followed, status: unread ? { kind: "closed" } : status }
}

const statusText = (status: Status): string | undefined => status.kind === "waiting" ? "The request is made. Waiting for macOS to start the program that makes copies."
  : status.kind === "working" ? "The disk is being checked. If macOS asks whether Knowledge OS may use it, answer Allow on this Mac. Knowledge OS closes for the copy and opens again by itself."
  : status.kind === "closed" ? "Knowledge OS is closed for the copy and opens again by itself. This page keeps looking."
  : status.kind === "stuck" ? notTakenSentence
  : status.kind === "ended" && status.copied ? "The copy is made."
  : undefined

/** What a refused or failed press says. 503 and a request that did not reach the server are told apart from a refusal with a cause. */
export const pressWords = (status: number | undefined, reason: unknown): string =>
  status === undefined ? "Knowledge OS doesn't answer. It may be closed for a copy. This page keeps looking."
  : status === 409 && reason === "busy" ? "Another request is being taken. Try again in a moment."
  : status === 409 ? "Nothing was started: Knowledge OS was set up anew after this page was opened. Reload the page, then press again."
  : status === 422 && reason === "insufficient_space" ? "Nothing was started: this Mac's own disk is full. Free some space on it, then press again."
  : status === 422 && reason === "io_error" ? "Nothing was started: a file on this Mac could not be read or written. Press again; if it stays so, ask whoever helps you."
  : status === 422 && typeof reason === "string" ? `Nothing was started: ${refusalSentence(reason)}`
  : status === 503 ? "The program that makes copies did not answer. Try again; if it stays so, update Knowledge OS."
  : "The request was not accepted."

/** After a press without an answer, once Knowledge OS answers again and the page has read what is true now. */
export const answersAgain = "Knowledge OS answers again. It may not have taken your request: press again if you still need it."

const gigabytes = (bytes: number) => bytes >= 1e12 ? `${(bytes / 1e12).toFixed(1)} TB` : `${Math.round(bytes / 1e9)} GB`
const when = (iso: string) => new Date(iso).toLocaleString()

const beforeFirst = "macOS may ask once whether Knowledge OS may use the disk. Answer Allow on this Mac. Knowledge OS closes for the copy and opens again by itself."

export interface CopyDiskViewProps {
  readonly copies: Copies
  /** The disks to choose from while there is a choice: undefined until they are asked for. */
  readonly disks: ReadonlyArray<Disk> | "loading" | "unavailable" | undefined
  /** An unencrypted disk that waits for the person's word. */
  readonly confirming: Disk | undefined
  /** The person has pressed «Choose another disk». */
  readonly choosing: boolean
  readonly status: Status
  /** What a refused or failed press says. It is newer than the status. */
  readonly note: string
  readonly busy: boolean
  /** The page's one reading of the health: the date of the last copy, and what keeps the next one from being made. */
  readonly backup: Backup
  readonly onPick: (disk: Disk) => void
  readonly onConfirm: () => void
  readonly onCancel: () => void
  readonly onLook: () => void
  readonly onChoose: () => void
  readonly onNow: () => void
  readonly cancelRef?: (element: HTMLButtonElement) => void
}

export function CopyDiskView(props: CopyDiskViewProps): JSX.Element {
  const waiting = () => ["waiting", "working", "closed"].includes(props.status.kind)
  const off = () => props.busy || waiting()
  const text = () => props.note || statusText(props.status)
  const lastCopy = () => props.backup.verifiedAt
  /** What keeps the next copy from being made, with a request and without. While one goes on the health is older than it and is not told. */
  const waits = () => {
    const status = props.status
    if (goesOn(status)) return undefined
    const cause = causeByButton(props.backup, props.copies.answer?.interrupted === true)
    // The request has no copy, unless one was made since.
    const failed = status.kind === "ended" && !status.copied && !(Date.parse(lastCopy() ?? "") >= status.at)
    const head = failed ? "The copy is not made" : "The next copy waits"
    return cause !== undefined ? `${head}: ${cause}` : failed ? `${head}.` : undefined
  }
  /** Until a copy lies on the chosen disk macOS may still have to ask. A copy that lies elsewhere, such as an update's, says nothing of that. */
  const ready = () => props.copies.chosen?.ready === true
  const picking = () => props.copies.chosen === null || props.choosing
  return <div class="kos-copy-disk">
    <h3>Daily copies</h3>
    <Show when={props.confirming} fallback={<>
      <Show when={picking()} fallback={<>
        <p>Copies go to {props.copies.chosen?.name || "the chosen disk"} · {!ready() ? "no copy has been made there since it was chosen"
          : lastCopy() === null ? "no copy has been made yet" : `last copy ${when(lastCopy()!)}`}.
          {!ready() && lastCopy() !== null ? ` The last copy of this library, ${when(lastCopy()!)}, was made before that or lies elsewhere.` : ""}</p>
        <Show when={!ready()}><p class="kos-hint">{beforeFirst}</p></Show>
        <p>
          <Button type="button" variant="outline" size="sm" disabled={off()} onClick={() => props.onNow()}>Make a copy now</Button>
          <Button type="button" variant="outline" size="sm" class="ml-2" disabled={off()} onClick={() => props.onChoose()}>Choose another disk</Button>
        </p>
      </>}>
        <p>{props.copies.chosen === null ? "No disk is chosen for the daily copies. Connect an external disk and choose it here."
          : "Choose the disk for the daily copies."}</p>
        <Show when={!ready()}><p class="kos-hint">{beforeFirst}</p></Show>
        <Show when={props.disks !== "loading"} fallback={<p class="kos-hint">Looking for disks…</p>}>
          <Show when={props.disks !== "unavailable"} fallback={<p>The disks could not be listed. <Button type="button" variant="outline" size="sm" onClick={() => props.onLook()}>Look again</Button></p>}>
            <Show when={Array.isArray(props.disks) && props.disks.length > 0} fallback={<p>No disk that can hold the copies is connected. A disk fits when it is in the format APFS or Mac OS Extended, is
              connected by cable and has enough free space. A disk in another format, such as exFAT, has to be erased in Disk Utility first, and that deletes everything on it.
              {" "}<Button type="button" variant="outline" size="sm" disabled={off()} onClick={() => props.onLook()}>Look again</Button></p>}>
              <ul class="kos-copy-disks">
                <For each={Array.isArray(props.disks) ? props.disks : []}>{(disk) => <li>
                  <span class="kos-copy-disk-name">{disk.name}</span>
                  <span class="kos-hint"> · {gigabytes(disk.free)} free{disk.encrypted ? "" : " · not encrypted"}</span>
                  <Button type="button" variant="outline" size="sm" class="ml-2" disabled={off()} aria-label={`Copy to this disk: ${disk.name}`} onClick={() => props.onPick(disk)}>Copy to this disk</Button>
                </li>}</For>
              </ul>
            </Show>
          </Show>
        </Show>
        <Show when={props.copies.chosen !== null}>
          <p><Button type="button" variant="ghost" size="sm" disabled={off()} onClick={() => props.onCancel()}>Keep {props.copies.chosen?.name || "the chosen disk"}</Button></p>
        </Show>
      </Show>
    </>}>
      {(disk) => <>
        <p>{disk().name} is not encrypted. Anyone who has the disk can read the library on it.</p>
        <p>
          <Button type="button" variant="outline" size="sm" disabled={off()} onClick={() => props.onConfirm()}>Use it anyway</Button>
          <Button type="button" variant="outline" size="sm" class="ml-2" ref={props.cancelRef} onClick={() => props.onCancel()}>Cancel</Button>
        </p>
      </>}
    </Show>
    <div role="status">
      <Show when={text()}>{(line) => <p class="kos-hint">{line()}</p>}</Show>
      <Show when={waits()}>{(line) => <p>{line()}</p>}</Show>
    </div>
  </div>
}

/** The disk of the copies in "Storage and backup". `fallback` is shown where this install has no programs for it (the present words stay).
 * `changed` has the page read its whole health again and says whether it could. */
export function CopyDisk(props: { readonly backup: Backup; readonly changed: () => Promise<boolean>; readonly fallback?: JSX.Element }) {
  const key = "kos-copy-asked" + base
  const [known, setKnown] = createSignal<Known | undefined>()       // undefined until the first answer is in, whatever it was
  const [disks, setDisks] = createSignal<ReadonlyArray<Disk> | "loading" | "unavailable" | undefined>()
  const [confirming, setConfirming] = createSignal<Disk | undefined>()
  const [choosing, setChoosing] = createSignal(false)
  const [note, setNote] = createSignal("")
  const [busy, setBusy] = createSignal(false)
  let timer: ReturnType<typeof setTimeout> | undefined
  let closed = false
  let cancel: HTMLButtonElement | undefined
  let asking = 0
  let ending = false
  onCleanup(() => { closed = true; clearTimeout(timer) })

  // Only a request that goes on is kept for a reload. What became of one that has ended is in the health.
  const keep = (value: Followed | undefined) => {
    try { if (value === undefined) sessionStorage.removeItem(key); else sessionStorage.setItem(key, JSON.stringify(value)) } catch { /* the page then forgets it on a reload */ }
  }
  const kept = (): Followed | undefined => {
    try {
      const value = JSON.parse(sessionStorage.getItem(key) ?? "null") as { id?: unknown; at?: unknown } | null
      return typeof value?.id === "string" && typeof value.at === "number" ? { id: value.id, at: value.at } : undefined
    } catch { return undefined }
  }
  const readCopies = async (): Promise<Copies | undefined> => {
    try {
      const response = await browserFetch(api("/operations/copies"), { cache: "no-store" })
      const decoded = response.status === 200 ? decodeCopies(await response.json()) : undefined
      return decoded?._tag === "Some" ? decoded.value : undefined
    } catch { return undefined }
  }
  const changed = async () => {
    ending = true
    try { return await props.changed() } finally { ending = false }
  }
  const load = async () => {
    clearTimeout(timer)
    const mine = ++asking
    const last = known() ?? { copies: undefined, followed: kept(), status: { kind: "idle" } }
    const next = await nextKnown(last, readCopies, changed)
    if (closed || mine !== asking) return       // a later reading is under way, and this one may be from before a press
    if (next.status.kind !== last.status.kind) setNote("")      // the request went on, and that is newer than a press that was refused before
    setKnown(next)
    keep(goesOn(next.status) ? next.followed : undefined)
    // There is a choice to make, from the first reading or since the installation was set up: the disks are looked for once by themselves.
    if (next.copies?.available === true && next.copies.chosen === null && disks() === undefined) void look()
    if (goesOn(next.status)) timer = setTimeout(() => void load(), askEvery)
  }
  const look = async () => {
    setDisks("loading")
    try {
      const response = await browserFetch(api("/operations/copies/disks"), { cache: "no-store" })
      const decoded = response.status === 200 ? decodeDisks(await response.json()) : undefined
      setDisks(decoded?._tag === "Some" ? decoded.value.disks : "unavailable")
    } catch { setDisks("unavailable") }
  }
  const send = async (path: string, body: object) => {
    setNote("")
    setBusy(true)
    try {
      const response = await browserFetch(api(path), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
      const answer = await response.json().catch(() => ({})) as { id?: unknown; reason?: unknown }
      if (response.status === 202 && typeof answer.id === "string") {
        setConfirming(undefined)
        setChoosing(false)
        setKnown({ copies: known()?.copies, followed: { id: answer.id, at: Date.now() }, status: { kind: "waiting" } })
        await load()
      } else {
        setNote(pressWords(response.status, answer.reason))
        if (answer.reason === "disk_not_found") void look()     // the list on the page still has it
      }
    } catch {
      // The schedule or the window may have closed it for a copy of theirs. Its date is read as soon as there is an answer.
      setNote(pressWords(undefined, undefined))
      while (!closed && !(await props.changed())) await new Promise((resolve) => setTimeout(resolve, askEvery))
      setNote(answersAgain)
    } finally { setBusy(false) }
  }
  const choose = (disk: Disk, unencrypted: boolean) => send("/operations/copies/disk", { uuid: disk.uuid, unencrypted })

  // The page has read its health again, also without a request of this part: the disk and its first copy may have changed too.
  createEffect(on(() => props.backup, () => { if (!ending) void load() }, { defer: true }))
  onMount(() => void load())

  return <Show when={known()}>{(now) =>
    <Show when={now().copies?.available === true ? now().copies : undefined} fallback={props.fallback}>{(copies) =>
      <CopyDiskView copies={copies()} disks={disks()} confirming={confirming()} choosing={choosing()} status={now().status} note={note()} busy={busy()} backup={props.backup}
        cancelRef={(element) => { cancel = element; queueMicrotask(() => cancel?.focus()) }}
        onPick={(disk) => { if (disk.encrypted) void choose(disk, false); else { setNote(""); setConfirming(disk) } }}
        onConfirm={() => { const disk = confirming(); if (disk !== undefined) void choose(disk, true) }}
        onCancel={() => { setConfirming(undefined); setChoosing(false) }}
        onLook={() => void look()}
        onChoose={() => { setChoosing(true); setNote(""); void look() }}
        onNow={() => void send("/operations/copies/now", {})} />
    }</Show>
  }</Show>
}
