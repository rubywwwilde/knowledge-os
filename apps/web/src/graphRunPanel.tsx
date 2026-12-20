// The "Graph" panel on the Library page (SPEC-069, amendment 32): the button "Update graph", one line of state and, after a run, its
// counts. It sits between the page's lede and its tabs, so it shows on both tabs. The button is disabled while no run can start, with
// the reason in words beside it; it isn't hidden, so the person sees why.
import { createMemo, For, type JSX, onCleanup, onMount, Show } from "solid-js"
import { graphRunStore, useGraphRun } from "./graphRun.ts"
import { countLines, lastLine, routeLine, runningLine, triggerLine, unavailableWords } from "./graphRunWords.ts"
import { Button } from "./ui/button.tsx"

export function GraphRunPanel(): JSX.Element {
  const view = useGraphRun()
  onMount(() => onCleanup(graphRunStore().open()))
  const answer = () => view().answer
  // The one line of state: the run in hand, else why the button isn't offered, else the last run.
  const state = createMemo(() => {
    const current = view()
    if (current.failed) return "Can't tell now"
    const body = current.answer
    if (body === undefined) return "Checking…"
    if (body.running !== undefined) return runningLine(body.running)
    if (current.pressing) return "Starting…"
    if (current.refused !== undefined) return unavailableWords(current.refused)
    if (!body.available) return unavailableWords(body.reason ?? "unknown")
    return body.last === undefined ? "No run since the server started." : lastLine(body.last)
  })
  const route = createMemo(() => {
    const body = answer()
    return body === undefined ? undefined : routeLine(body)
  })
  const lines = createMemo(() => {
    const last = answer()?.last
    return last === undefined || answer()?.running !== undefined ? [] : countLines(last)
  })
  return (
    <section class="kos-graph" aria-labelledby="kos-graph-title">
      <div class="kos-graph-head">
        <h2 id="kos-graph-title" class="kos-graph-title">Graph</h2>
        <Button
          type="button"
          size="sm"
          disabled={!view().canPress}
          onClick={() => void graphRunStore().press()}
        >
          Update graph
        </Button>
      </div>
      <Show when={route() !== undefined}>
        <p class="kos-hint kos-graph-route">{route()}</p>
      </Show>
      <Show when={triggerLine(answer()?.running ?? answer()?.last)}>
        {(source) => <p class="kos-hint">{source()}</p>}
      </Show>
      <p role="status" class="kos-hint kos-graph-state">{state()}</p>
      <Show when={lines().length > 0}>
        <ul class="kos-graph-counts">
          <For each={lines()}>{(line) => <li>{line}</li>}</For>
        </ul>
      </Show>
    </section>
  )
}
