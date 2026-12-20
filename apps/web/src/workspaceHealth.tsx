import { For, Show } from "solid-js"
import type { Health } from "./models.ts"
import "./workspaceHealth.css"

const words = (code: string | null) => code?.replaceAll("_", " ") ?? ""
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

export function HealthPanel(props: { readonly health: Health }) {
  const h = () => props.health
  const backup = () => h().backup
  return <section class="kos-health" aria-labelledby="health-title">
    <h2 id="health-title" class="kos-search-name">Workspace health</h2>
    <p class="kos-hint">{h().workspace} · {when(h().observedAt)} · {h().completeness} observation</p>
    <div class="kos-health-services">
      <For each={serviceNames}>{(name) => {
        const service = () => h().services[name]
        return <div>
          <span>{name}</span>
          <strong classList={{ "kos-health-alert": ["down", "stalled", "restarting"].includes(service().state) }}>{words(service().state)}</strong>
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
        <Show when={vectors().retryInMs !== null}> · retry in {duration(vectors().retryInMs)}</Show></p>}</Show>
    </details>
    <details>
      <summary>Storage and backup</summary>
      <table><thead><tr><th>Storage</th><th>Free bytes</th></tr></thead><tbody>
        <For each={h().storage}>{(item) => <tr><th scope="row">{words(item.role)}</th>
          <td>{item.freeBytes?.toLocaleString() ?? words(item.reason)}</td></tr>}</For>
      </tbody></table>
      <Show when={backup().verifiedAt} fallback={<p>Last verified backup unknown · {words(backup().reason)}</p>}>
        {(at) => <p>Last verified backup · {when(at())} · snapshot age {duration(backup().ageMs)}</p>}
      </Show>
      <p class="kos-hint">Source · {words(backup().source)}. Freshness {words(backup().freshness)} · {words(backup().freshnessReason)}.
        Restorability {words(backup().restorability)} · {words(backup().restoreReason)}.</p>
    </details>
    <small>Read ID · {h().operationId}</small>
  </section>
}
