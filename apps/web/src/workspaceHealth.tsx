import { browserFetch } from "./replica.ts"
import { createEffect, createMemo, createSignal, For, onCleanup, onMount, Show } from "solid-js"
import { AppUpdateSection } from "./appUpdate.tsx"
import { lostSentence } from "./copyAge.ts"
import { CopyDisk } from "./copyDisk.tsx"
import { copyHealthSeen } from "./copyNotice.tsx"
import { lakeReplaced } from "./lake/runtime.ts"
import type { Health } from "./models.ts"
import { RestoreCopy } from "./restoreCopy.tsx"
import { api } from "./workspace.ts"
import { beforePress, noPressHelps, pressAnswer, readOperationsAnswer, toChange, unreadLines, updateWords, vectorWords } from "./operationsWords.ts"
import { type RenewalFacts, renewalWords } from "./renewalWords.ts"
import { Button } from "./ui/button.tsx"
import "./workspaceHealth.css"

const words = (code: string | null) => code?.replaceAll("_", " ") ?? ""
// SPEC-329, B2: why there is no copy to show, in the words of the person who runs `store backup`.
const copyWords: Record<string, string> = {
  not_set_up: "store commands are not set up yet (run setup)",
  no_copy: "no copy has been made yet (run store backup)",
  copy_missing: "the last copy is not in the backup folder",
  copy_record_unreadable: "the record of the last copy can't be read"
}
const duration = (ms: number | null) => {
  if (ms === null) return "—"
  if (ms < 1000) return ms + " ms"
  const seconds = Math.floor(ms / 1000)
  if (seconds < 60) return seconds + " s"
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return minutes + " min " + seconds % 60 + " s"
  const hours = Math.floor(minutes / 60)
  return hours < 24 ? hours + " h " + minutes % 60 + " min" : Math.floor(hours / 24) + " d " + hours % 24 + " h"
}
const when = (iso: string) => new Date(iso).toLocaleString()
const stages: Record<string, string> = {
  dispatch: "Host dispatch", submission: "Intake", restart: "Reprocessing", convert: "Conversion",
  describe: "Description", index: "Indexing"
}
const serviceNames = ["pipeline", "search", "graph"] as const

/** `changed`: the page reads this health again, all of it, and says whether it could. */
export function HealthPanel(props: { readonly health: Health; readonly changed: () => Promise<boolean> }) {
  const h = () => props.health
  const backup = () => h().backup
  // Opens when the notice becomes due, and not again at every read: the person may have closed it.
  const due = createMemo(() => backup().noticeDue === true)
  createEffect(() => copyHealthSeen(h()))
  return <section class="kos-health" aria-labelledby="health-title">
    <h2 id="health-title" class="kos-search-name">Workspace health</h2>
    <p class="kos-hint">{h().workspace} · {when(h().observedAt)} · {h().completeness} observation</p>
    <div class="kos-health-services">
      <For each={serviceNames}>{(name) => {
        const service = () => h().services[name]
        return <div>
          <span>{name}</span>
          <strong classList={{ "kos-health-alert": ["down", "stalled", "restarting", "stopped"].includes(service().state) }}>{words(service().state)}</strong>
          <Show when={service().phase !== service().state && service().phase}>{(phase) => <small>{words(phase())}</small>}</Show>
          <Show when={service().reason}>{(reason) => <small>{words(reason())}</small>}</Show>
          <Show when={service().latestError}>{(error) => <small>Last error · {words(error().reason)} · {when(error().at)}</small>}</Show>
        </div>
      }}</For>
    </div>
    <Show when={h().latestError} fallback={<p class="kos-hint">No errors observed in the available records.</p>}>
      {(error) => <p class="kos-hint">Latest error · {words(error().reason)} · {when(error().at)}</p>}
    </Show>
    <p class="kos-search-facts">Model check · {h().models.freshness} {words(h().models.reason)}</p>
    <Show when={h().models.roles.some((role) => role.configured)}>
      <details>
        <summary>Configured models and versions</summary>
        <table><thead><tr><th>Role</th><th>Checked model</th><th>Version</th></tr></thead><tbody>
          <For each={h().models.roles.filter((role) => role.configured)}>{(role) =>
            <tr><th scope="row">{words(role.role)}</th><td classList={{ "kos-health-label": role.model !== null }}>{role.model ?? words(role.reason)}</td>
              <td>{role.version ?? words(role.versionReason)}</td></tr>
          }</For>
        </tbody></table>
      </details>
    </Show>
    <details open={h().queues.some((queue) => queue.groups.length > 0)}>
      <summary>Processing queues</summary>
      <table>
        <thead><tr><th>Stage</th><th>Waiting</th><th>Oldest wait</th></tr></thead>
        <tbody>
          <For each={h().queues}>{(queue) => <>
            <tr><th scope="row">{stages[queue.stage]}</th><td>{queue.count ?? "Unknown"}</td>
              <td>{queue.reason ? words(queue.reason) : duration(queue.oldestWaitMs)}</td></tr>
            <For each={queue.groups}>{(group) => <tr><td colSpan={3} class="kos-health-detail">
              {group.count} {words(group.state)} · {words(group.reason)} · attempts {group.attempts}
              <Show when={["convert", "describe"].includes(group.stage) && h().attemptLimit}>{(limit) => <> of {limit()}</>}</Show>
              <Show when={group.retryInMs !== null}> · next retry in {duration(group.retryInMs)}</Show>
            </td></tr>}</For>
          </>}</For>
        </tbody>
      </table>
      <Show when={h().services.search.vectors}>{(vectors) => <p>Vector index · {words(vectors().state)} · {vectors().pending} pending
        <Show when={vectors().reason}>{(reason) => <> · {vectorWords[reason()] ?? words(reason())}</>}</Show>
        <Show when={vectors().retryInMs !== null}> · retry in {duration(vectors().retryInMs)}</Show></p>}</Show>
    </details>
    <details open={due()}>
      <summary>Storage and backup</summary>
      <table><thead><tr><th>Storage</th><th>Free bytes</th></tr></thead><tbody>
        <For each={h().storage}>{(item) => <tr><th scope="row">{words(item.role)}</th>
          <td>{item.freeBytes?.toLocaleString() ?? words(item.reason)}</td></tr>}</For>
      </tbody></table>
      <Show when={backup().verifiedAt} fallback={<p>Last verified backup unknown · {copyWords[backup().reason ?? ""] ?? words(backup().reason)}</p>}>
        {(at) => <p>Last verified backup · {when(at())} · snapshot age {duration(backup().ageMs)}</p>}
      </Show>
      {/* Where this install has the programs for it, the disk is chosen here; where it has not, the window in the home folder stays the way. */}
      <CopyDisk backup={backup()} changed={props.changed} fallback={<Show when={backup().cause === "no_schedule"}><p>Knowledge OS doesn't make daily copies by itself yet: no disk has been chosen for them.
        Connect an external disk and open «Копия на диск» in the folder “Knowledge OS” in your home folder. A second installation on this Mac has its port
        after that name.</p></Show>} />
      <RestoreCopy read={h().operationId} changed={props.changed} replaced={lakeReplaced()} />
      <Show when={lostSentence(backup())}>{(sentence) => <p>{sentence()}</p>}</Show>
      <p class="kos-hint">Source · {words(backup().source)}. Freshness {words(backup().freshness)} · {words(backup().freshnessReason)}.
        Restorability {words(backup().restorability)} · {words(backup().restoreReason)}.</p>
    </details>
    <AppUpdateSection />
    <small>Read ID · {h().operationId}</small>
  </section>
}

// SPEC-324, B1: the operations beside the health. The answer of `GET /operations/status` is read once on mount and after each
// action; a press is the person's confirmation. Only codes, counts and times are shown.
interface Operations {
  readonly services: Record<string, { readonly stopped: boolean; readonly code?: string; readonly failures?: number }>
  readonly groups: ReadonlyArray<{
    readonly stage: string; readonly state: string; readonly reason: string; readonly check?: string | null; readonly class: string; readonly count: number | null
    readonly retryInMs: number | null; readonly startsUsed: number | null; readonly startsLimit: number | null
    readonly renewal?: RenewalFacts
  }>
  readonly release: { readonly commit: string | null }
  readonly update: { readonly known: boolean; readonly incomplete: boolean; readonly state: string | null; readonly reason: string | null; readonly journalUnreadable?: boolean }
  readonly unread: ReadonlyArray<{ readonly part: string; readonly reason: string }>
  readonly cleanup: { readonly at: string; readonly removed: number; readonly kept: number; readonly failed: number } | null
  readonly clients: number
  readonly dependencies?: ReadonlyArray<{ readonly dependency: string; readonly state: string; readonly reason: string | null; readonly observedAt: string | null }>
  readonly search?: { readonly state: string; readonly pending: number | null }
}

// A group the person can press: every stage that has a retry, in every state that ends a unit or leaves it for the person (a held
// group waits for its dependency on its own and has no button). The index and the graph have their own groups (Amendment 1, C3).
// A group of `noPressHelps` is listed with its words and without the button.
const retryable = (group: Operations["groups"][number]) =>
  ["convert", "describe", "graph", "index"].includes(group.stage) && ["failed", "exhausted", "skipped"].includes(group.state) && group.class !== "not_a_failure"
  || group.stage === "index" && group.state === "held"

// What to change for a failure that is the owner's, or why nothing can be: one table of words, by the check when the group has one, else by
// the reason.
// For any other group, what a press does and costs, when there is something to say.
const changeWords = (group: Operations["groups"][number]) =>
  group.class === "owner" || group.state === "skipped" || noPressHelps.has(group.check ?? "") ? toChange[group.check ?? ""] ?? toChange[group.reason] ?? null : beforePress[group.reason] ?? null

/** `changed` is called after each press has been answered, so that the page's health card is read again and does not stay as it was. */
export function OperationsPanel(props: { readonly changed?: () => Promise<unknown> } = {}) {
  const [ops, setOps] = createSignal<Operations | undefined>()
  const [problem, setProblem] = createSignal("")        // what the read of the status could not give
  const [note, setNote] = createSignal("")              // the answer to the last press: kept until the next press
  let following: ReturnType<typeof setTimeout> | undefined
  let closed = false
  onCleanup(() => { closed = true; clearTimeout(following) })
  const load = async () => {
    let status: number | undefined
    let body: unknown
    try {
      const response = await browserFetch(api("/operations/status"))
      status = response.status
      body = status === 200 ? await response.json() : undefined
    } catch {
      status = undefined
    }
    const read = readOperationsAnswer(status, body)
    setOps(read.ops as Operations | undefined)
    setProblem(read.problem ?? "")
    // A renewal goes on for hours: while the page is open, what is left is followed.
    clearTimeout(following)
    if (!closed && ops()?.groups.some((group) => group.renewal?.running)) following = setTimeout(() => void load(), 10_000)
  }
  const post = async (path: string, body: object) => {
    setNote("")
    try {
      const response = await browserFetch(api(path), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
      setNote(pressAnswer(response.ok, await response.json() as Parameters<typeof pressAnswer>[1], words))
    } catch {
      setNote("The request did not reach the server.")
    }
    await load()
    try { await props.changed?.() } catch { /* the card keeps what it shows; Refresh reads it again */ }
  }
  // Fetched by the page and not by a link, which could not carry this browser's access key.
  const save = async () => {
    setNote("")
    try {
      const response = await browserFetch(api("/operations/diagnostics"), { cache: "no-store" })
      if (!response.ok) throw new Error()
      const link = document.createElement("a")
      link.href = URL.createObjectURL(await response.blob())
      link.download = "diagnostics.json"
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
    } catch {
      setNote("The diagnostics could not be saved.")
    }
  }
  onMount(() => { void load() })
  return <><Show when={problem()}><p class="kos-hint" role="status">{problem()}</p></Show>
    <Show when={ops()}>{(data) => <section class="kos-health kos-operations" aria-labelledby="operations-title">
    <h2 id="operations-title" class="kos-search-name">Operations</h2>
    <p class="kos-hint">Release {data().release.commit?.slice(0, 12) ?? "not reported"} · update {updateWords(data().update, words)}<Show when={data().update.reason}> · {words(data().update.reason)}</Show>
      <Show when={data().update.incomplete}> · an update was interrupted: open Status</Show>
      <Show when={data().cleanup}>{(cleanup) => <> · last cleanup removed {cleanup().removed}, kept {cleanup().kept}, failed {cleanup().failed}</>}</Show>
      · {data().clients} open tab(s)
      <Show when={data().search?.state === "rebuilding"}> · search is rebuilding, {data().search?.pending ?? "?"} note(s) left</Show></p>
    <For each={unreadLines(data().unread)}>{(sentence) => <p class="kos-hint" role="status">{sentence}</p>}</For>
    <Show when={data().dependencies?.length}>
      <details>
        <summary>Dependencies (last observation by the worker)</summary>
        <table><thead><tr><th>Dependency</th><th>State</th><th>Observed</th></tr></thead><tbody>
          <For each={data().dependencies}>{(row) => <tr><th scope="row">{words(row.dependency)}</th>
            <td>{words(row.state)}{row.reason ? " · " + words(row.reason) : ""}</td><td>{row.observedAt ? when(row.observedAt) : "—"}</td></tr>}</For>
        </tbody></table>
      </details>
    </Show>
    <For each={Object.entries(data().services).filter(([, service]) => service.stopped)}>{([name, service]) =>
      <p role="alert">{name} stopped {(service.failures ?? 2) > 1 ? "after repeating failures" : "at its first failure"} ({words(service.code ?? null)}).
        {" "}<Button type="button" variant="outline" size="sm" class="ml-2" onClick={() => void post("/operations/resume", { service: name })}>Resume service</Button></p>
    }</For>
    <For each={data().groups.filter(retryable)}>{(group) =>
      <p>{group.count === null ? "The number of notes left is not known" : group.count === 0 ? "No note counted as waiting" : group.count} · {group.stage} · {words(group.reason)}{group.check ? " · " + words(group.check) : ""} · {words(group.class)} <Show when={group.startsUsed !== null}> · starts {group.startsUsed}<Show when={group.startsLimit}>{(limit) => <> of {limit()}</>}</Show></Show>
        {" "}<Show when={!noPressHelps.has(group.check ?? "")}><Button type="button" variant="outline" size="sm" class="ml-2" onClick={() => void post("/operations/retry", { stage: group.stage, reason: group.reason })}>Retry now</Button></Show>
        <Show when={changeWords(group)}>{(text) => <span class="kos-hint"> · {text()}</span>}</Show></p>
    }</For>
    <For each={data().groups.flatMap((group) => group.renewal !== undefined ? [{ group, words: renewalWords(group.renewal, words) }] : [])}>{({ group, words }) =>
      <p>{words.first}
        <Show when={words.button}>{(button) => <>{" "}<Button type="button" variant="outline" size="sm" class="ml-2" onClick={() =>
          void (group.renewal!.running ? post("/operations/renewal/stop", {}) : post("/operations/retry", { stage: group.stage, reason: group.reason }))}>{button()}</Button></>}</Show>
        <Show when={words.rest}><span class="kos-hint"> · {words.rest}</span></Show></p>
    }</For>
    <p><Button type="button" variant="outline" size="sm" onClick={() => void save()}>Save diagnostics</Button></p>
  </section>}</Show>
    <Show when={note()}><p class="kos-hint" role="status">{note()}</p></Show></>
}
