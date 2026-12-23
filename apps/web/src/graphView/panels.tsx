// The side panels of the graph view (SPEC-098, "The page"): filters with the legend, and the
// selected node's details with its History. They only draw what graphPage.tsx hands them.
import { A } from "@solidjs/router"
import { createSignal, For, type JSX, Show } from "solid-js"
import { objectPath } from "../paths.ts"
import type { GraphModel, HistoryRow, Interval } from "./model.ts"
import { type Filters, typeOn } from "./selection.ts"

export const dayRange = (interval: Interval | null): string =>
  interval === null ? "" : `${interval.from ?? "…"} – ${interval.to ?? "…"}`

export function FilterPanel(props: {
  readonly model: GraphModel
  readonly colours: ReadonlyMap<string, string>
  readonly filters: Filters
  readonly setFilters: (change: (before: Filters) => Filters) => void
  readonly span: { from: string; to: string } | null
  readonly range: { from: string; to: string } | null
  readonly setRange: (range: { from: string; to: string } | null) => void
}): JSX.Element {
  const colours = () => props.colours
  const normal = () => props.model.types.filter((type) => !type.system)
  const system = () => props.model.types.filter((type) => type.system)
  const toggleType = (key: string) =>
    props.setFilters((before) => {
      const next = new Map(before.typeOverride)
      next.set(key, !typeOn(props.model, before, key))
      return { ...before, typeOverride: next }
    })
  const toggleLink = (key: string) =>
    props.setFilters((before) => {
      const off = new Set(before.linkOff)
      if (off.has(key)) off.delete(key)
      else off.add(key)
      return { ...before, linkOff: off }
    })
  const typeRow = (type: GraphModel["types"][number]) => (
    <li>
      <label class="gv-row">
        <input type="checkbox" checked={typeOn(props.model, props.filters, type.key)} onChange={() => toggleType(type.key)} />
        <span class="gv-swatch" data-type={type.name} style={{ background: colours().get(type.key) }} aria-hidden="true" />
        <span class="gv-name">{type.name}</span>
        <span class="gv-count">{type.count}</span>
      </label>
    </li>
  )
  return (
    <div class="gv-filters">
      <h2 class="gv-h">Types</h2>
      <ul class="gv-list" aria-label="Types">
        <For each={normal()}>{typeRow}</For>
      </ul>
      <Show when={system().length > 0}>
        <details class="gv-system">
          <summary>System</summary>
          <ul class="gv-list" aria-label="System types">
            <For each={system()}>{typeRow}</For>
          </ul>
        </details>
      </Show>
      <h2 class="gv-h">Links</h2>
      <ul class="gv-list" aria-label="Link types">
        <For each={props.model.linkTypes}>
          {(link) => (
            <li>
              <label class="gv-row">
                <input type="checkbox" checked={!props.filters.linkOff.has(link.key)} onChange={() => toggleLink(link.key)} />
                <span class="gv-name">{link.name}</span>
                <span class="gv-count">{link.count}</span>
              </label>
            </li>
          )}
        </For>
      </ul>
      <label class="gv-row">
        <input
          type="checkbox"
          checked={props.filters.showEnded}
          onChange={(event) => props.setFilters((before) => ({ ...before, showEnded: event.currentTarget.checked }))}
        />
        <span class="gv-name">Show ended links</span>
      </label>
      <label class="gv-row">
        <input
          type="checkbox"
          checked={props.filters.showContradicted}
          onChange={(event) => props.setFilters((before) => ({ ...before, showContradicted: event.currentTarget.checked }))}
        />
        <span class="gv-name">Show contradicted links</span>
      </label>
      <Show when={props.span}>
        {(span) => (
          <fieldset class="gv-dates">
            <legend class="gv-h">Dates</legend>
            <label class="gv-row">
              <span class="gv-name">From</span>
              <input
                type="date"
                aria-label="From day"
                value={(props.range ?? span()).from}
                onChange={(event) => props.setRange({ from: event.currentTarget.value || span().from, to: (props.range ?? span()).to })}
              />
            </label>
            <label class="gv-row">
              <span class="gv-name">To</span>
              <input
                type="date"
                aria-label="To day"
                value={(props.range ?? span()).to}
                onChange={(event) => props.setRange({ from: (props.range ?? span()).from, to: event.currentTarget.value || span().to })}
              />
            </label>
            <label class="gv-row">
              <input
                type="checkbox"
                checked={props.filters.keepUndated}
                onChange={(event) => props.setFilters((before) => ({ ...before, keepUndated: event.currentTarget.checked }))}
              />
              <span class="gv-name">Keep undated</span>
            </label>
            <Show when={props.range !== null}>
              <button type="button" class="gv-button" onClick={() => props.setRange(null)}>Clear range</button>
            </Show>
          </fieldset>
        )}
      </Show>
    </div>
  )
}

export function DetailsPanel(props: {
  readonly model: GraphModel
  readonly id: string
  readonly choose: (id: string) => void
}): JSX.Element {
  const node = () => props.model.nodes.get(props.id)
  const typeName = () => props.model.types.find((type) => type.key === node()?.typeKey)?.name ?? ""
  const groups = () => {
    const byLink = new Map<string, Array<{ id: string; label: string }>>()
    for (const edge of props.model.edges) {
      if (edge.source !== props.id && edge.target !== props.id) continue
      const other = edge.source === props.id ? edge.target : edge.source
      const label = props.model.nodes.get(other)?.label
      if (label === undefined) continue
      const name = props.model.linkTypes.find((link) => link.key === edge.linkType)?.name ?? "Link"
      const list = byLink.get(name)
      const entry = { id: other, label }
      if (list === undefined) byLink.set(name, [entry])
      else if (!list.some((known) => known.id === other)) list.push(entry)
    }
    return [...byLink].sort((a, b) => (a[0] < b[0] ? -1 : 1))
  }
  const history = (): ReadonlyArray<HistoryRow> => props.model.history.get(props.id) ?? []
  const [showAll, setShowAll] = createSignal<ReadonlySet<string>>(new Set())
  const [folded, setFolded] = createSignal(true)
  return (
    <aside class="gv-details" aria-label="Details">
      <Show
        when={node()}
        fallback={<p class="gv-removed" role="status">This object was removed</p>}
      >
        {(current) => (
          <>
            <h2 class="gv-title">{current().label}</h2>
            <p class="gv-type">{typeName()}</p>
            <A class="gv-open" href={objectPath(props.id)}>Open page</A>
            <Show when={current().dates.length > 0}>
              <p class="gv-dates-line">
                <For each={current().dates}>
                  {(day, index) => (
                    <>
                      {index() > 0 ? ", " : ""}
                      {day}
                      <Show when={(current().dateWords?.[day] ?? []).length > 0}>
                        <span class="gv-date-words"> · {(current().dateWords?.[day] ?? []).join(" · ")}</span>
                      </Show>
                    </>
                  )}
                </For>
                <Show when={current().inDispute}>
                  <span class="gv-dispute"> in dispute</span>
                </Show>
              </p>
            </Show>
            <For each={groups()}>
              {([name, list]) => (
                <section class="gv-group">
                  <h3 class="gv-h">{name} <span class="gv-count">{list.length}</span></h3>
                  <ul class="gv-list">
                    <For each={showAll().has(name) ? list : list.slice(0, 50)}>
                      {(entry) => (
                        <li>
                          <button type="button" class="gv-link" onClick={() => props.choose(entry.id)}>{entry.label}</button>
                        </li>
                      )}
                    </For>
                  </ul>
                  <Show when={list.length > 50 && !showAll().has(name)}>
                    <button type="button" class="gv-more" onClick={() => setShowAll(new Set([...showAll(), name]))}>Show all</button>
                  </Show>
                </section>
              )}
            </For>
            <Show when={history().length > 0}>
              <section class="gv-history" aria-label="History">
                <h3 class="gv-h">History</h3>
                <ul class="gv-list">
                  <For each={history().filter((row) => !row.withdrawn)}>{(row) => <HistoryLine row={row} />}</For>
                </ul>
                <Show when={history().some((row) => row.withdrawn)}>
                  <button type="button" class="gv-more" aria-expanded={!folded()} onClick={() => setFolded(!folded())}>
                    Withdrawn ({history().filter((row) => row.withdrawn).length})
                  </button>
                  <Show when={!folded()}>
                    <ul class="gv-list">
                      <For each={history().filter((row) => row.withdrawn)}>{(row) => <HistoryLine row={row} />}</For>
                    </ul>
                  </Show>
                </Show>
              </section>
            </Show>
          </>
        )}
      </Show>
    </aside>
  )
}

function HistoryLine(props: { readonly row: HistoryRow }): JSX.Element {
  return (
    <li class="gv-hist" data-status={props.row.status}>
      <span class="gv-hist-what">{props.row.what}</span>
      <span class="gv-hist-value">
        {props.row.value}
        <Show when={props.row.valueWords}>
          <span class="gv-date-words"> · {props.row.valueWords}</span>
        </Show>
      </span>
      <span class="gv-hist-range">
        {dayRange(props.row.interval)}
        <Show when={props.row.rangeWords}>
          <span class="gv-date-words"> · {props.row.rangeWords}</span>
        </Show>
      </span>
      <span class="gv-hist-status">{props.row.status}</span>
    </li>
  )
}
