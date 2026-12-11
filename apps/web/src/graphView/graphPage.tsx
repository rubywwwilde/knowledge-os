// The Graph page, `/links` (SPEC-098): the Lake's objects as nodes and their links as edges, on
// Sigma. It only reads: the model is a computation over `live()` reads of exported queries, and
// nothing here writes the Lake, the server or the browser's storage. Filters live in memory, and the
// focus in the address.
import { useLocation } from "@solidjs/router"
import { createEffect, createMemo, createSignal, For, onCleanup, onMount, Show, untrack } from "solid-js"
import "../styles/graphView.css"
import * as Queries from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { live } from "../lake/live.ts"
import { type Colours, GraphCanvas } from "./canvas.ts"
import { buildGraphModel, hiddenRule, readAssertionSnapshot, readFocus, readModelInput } from "./model.ts"
import { DetailsPanel, FilterPanel } from "./panels.tsx"
import {
  colourMap,
  computeDrawn,
  dateSpan,
  defaultFilters,
  emptyNotice,
  EXPAND_CAP,
  type Filters,
  searchNodes,
  START_LIMITS,
  type View
} from "./selection.ts"

const mark = (name: string, detail: Record<string, number | string>) => {
  performance.mark(name, { detail })
}

const readColours = (): Colours => {
  const style = getComputedStyle(document.documentElement)
  const get = (name: string, fallback: string) => style.getPropertyValue(name).trim() || fallback
  return {
    edge: get("--muted", "#8b93a1"),
    contradicted: get("--danger", "#b42318"),
    ended: get("--line-strong", "#c7cbd1"),
    label: get("--ink", "#1e2024")
  }
}

const hasWebGL = (): boolean => {
  try {
    return document.createElement("canvas").getContext("webgl2") !== null
  } catch {
    return false
  }
}

declare global {
  interface Window {
    __kosGraphView?: {
      counts: () => { nodes: number; edges: number }
      nodeIds: () => ReadonlyArray<string>
      selected: () => string | undefined
      viewportPosition: (id: string) => { x: number; y: number } | undefined
      graphPosition: (id: string) => { x: number; y: number } | undefined
      layoutState: () => "running" | "stopped"
      camera: () => { x: number; y: number; ratio: number }
      readTimes: (assertionsLive?: boolean) => Array<{ read: string; ms: number }>
    }
  }
}

export function GraphPage() {
  const location = useLocation()
  const opened = performance.now()
  const focusParam = createMemo(() => new URLSearchParams(location.search).get("focus") ?? undefined)

  // The Lake's reads. `changedAt` stamps the main-thread time at which new results arrived.
  let changedAt: number | undefined
  // The same for a change the person makes on the page (the start size), which is drawn and marked alike.
  let askedAt: number | undefined
  // `elementsOf(#thing)` is read once, at the opening and at "Refresh", outside any computation: it
  // gives the switched-off types and the objects of no type, and it is never subscribed (Amendment 1).
  // The ten Assertion reads go with it (step B): dates and history are as of the same moment.
  const readSnapshot = () =>
    untrack(() => ({
      objects: live(Queries.elementsOf, SystemTypeId.thing),
      assertionReads: readAssertionSnapshot(live),
      at: new Date()
    }))
  const [snapshot, setSnapshot] = createSignal(readSnapshot())
  const refresh = () => setSnapshot(readSnapshot())

  // The type filter decides which types are read live, so what it overrides is a value of its own.
  const [filters, setFilters] = createSignal<Filters>(defaultFilters)
  const overrides = createMemo(() => filters().typeOverride)
  const madeTypes = createMemo(() => live(Queries.thingTypes))
  const isOn = createMemo(() => {
    const override = overrides()
    const types = madeTypes()
    const hidden = hiddenRule(types)
    return (key: string): boolean => override.get(key) ?? !hidden(key)
  })
  const input = createMemo(() => {
    changedAt = performance.now()
    const focusId = focusParam()
    const focus = focusId === undefined ? undefined : readFocus(live, focusId)
    return readModelInput(live, {
      isOn: isOn(),
      snapshot: snapshot().objects,
      assertionReads: snapshot().assertionReads,
      focus
    })
  })
  let warned = false
  const model = createMemo(() => {
    const started = performance.now()
    const built = buildGraphModel(input())
    mark("kos-graph:model", {
      candidates: built.nodes.size,
      edges: built.edges.length,
      ms: Math.round(performance.now() - started)
    })
    if (!built.hasAssertions && !warned && built.nodes.size > 0) {
      warned = true
      console.error("The graph view can't show link dates: the Lake has no Assertion type with its fields.")
    }
    return built
  })

  const [range, setRangeSignal] = createSignal<{ from: string; to: string } | null>(null)
  const [limit, setLimit] = createSignal<number>(300)
  const [expansions, setExpansions] = createSignal<ReadonlyMap<string, number>>(new Map())
  const [jumped, setJumped] = createSignal<ReadonlySet<string>>(new Set())
  const [selected, setSelected] = createSignal<string | undefined>(undefined)
  const [hover, setHover] = createSignal<string | null>(null)
  const [query, setQuery] = createSignal("")
  const [waited, setWaited] = createSignal(false)
  const [noWebgl, setNoWebgl] = createSignal(false)
  const [layoutRunning, setLayoutRunning] = createSignal(false)

  const effectiveFilters = createMemo((): Filters => ({ ...filters(), range: range() }))
  const focusExists = createMemo(() => focusParam() !== undefined && model().nodes.has(focusParam()!))
  const view = createMemo((): View => ({
    focus: focusExists() ? focusParam() : undefined,
    limit: limit(),
    expansions: expansions(),
    jumped: jumped(),
    selected: selected()
  }))
  const drawn = createMemo(() => computeDrawn(model(), effectiveFilters(), view()))
  const span = createMemo(() => dateSpan(model(), { ...filters(), range: null }))
  // A type keeps the colour it first got while the page is open.
  let assignedColours: ReadonlyMap<string, string> = new Map()
  const colours = createMemo(() => (assignedColours = colourMap(model(), assignedColours)))
  const notice = createMemo(() => emptyNotice(model(), effectiveFilters(), drawn().nodes.length))
  const results = createMemo(() => searchNodes(model(), query()))

  // The focus is selected when it is there; "not in the Lake" shows only after 5 s.
  let focused: string | undefined
  createEffect(() => {
    const id = focusParam()
    if (id === undefined) {
      focused = undefined
      return
    }
    if (focusExists() && focused !== id) {
      focused = id
      setSelected(id)
    }
  })
  const timer = setTimeout(() => setWaited(true), 5000)
  onCleanup(() => clearTimeout(timer))
  // A date range with no dates to range over is dropped, so no hidden control keeps filtering.
  createEffect(() => {
    if (span() === null && untrack(range) !== null) setRangeSignal(null)
  })

  const missing = () => focusParam() !== undefined && !focusExists() && waited()

  let container: HTMLDivElement | undefined
  let canvas: GraphCanvas | undefined
  let drawnOnce = false
  let firstDrawMarked = false
  let centreOn: string | undefined
  let deferLayout = false
  let pendingLayout: number | undefined
  let frame: number | undefined

  const centre = (id: string) => {
    if (canvas === undefined || !canvas.graph.hasNode(id)) return
    const at = canvas.sigma.getNodeDisplayData(id)
    if (at === undefined) return
    void canvas.sigma.getCamera().animate({ x: at.x, y: at.y, ratio: Math.min(canvas.sigma.getCamera().ratio, 0.5) }, { duration: 200 })
  }

  const markFirstDraw = (nodes: number, edges: number) => {
    if (firstDrawMarked) return
    firstDrawMarked = true
    mark("kos-graph:first-draw", { nodes, edges, ms: Math.round(performance.now() - opened) })
  }

  const makeCanvas = (): GraphCanvas | undefined => {
    if (canvas !== undefined) return canvas
    if (container === undefined) return undefined
    if (!hasWebGL()) {
      console.error("The graph view can't draw: WebGL is off in this browser.")
      setNoWebgl(true)
      return undefined
    }
    canvas = new GraphCanvas(container, {
      clickNode: (id) => {
        setSelected(id)
        setExpansions((before) => (before.has(id) ? before : new Map(before).set(id, EXPAND_CAP)))
      },
      clickStage: () => setSelected(undefined),
      layoutRunning: setLayoutRunning,
      hover: setHover,
      layoutStopped: (reason, ms) => {
        setLayoutRunning(false)
        mark("kos-graph:layout-stopped", { reason, ms })
        if (centreOn !== undefined) {
          const id = centreOn
          centreOn = undefined
          centre(id)
        }
      }
    })
    canvas.setColours(readColours())
    return canvas
  }

  // Draws `drawn` by difference, then lays out what is new.
  createEffect(() => {
    const current = drawn()
    const modelNow = model()
    const palette = colours()
    untrack(() => {
      const target = makeCanvas()
      if (target === undefined || container === undefined) return
      const started = changedAt ?? askedAt
      changedAt = undefined
      askedAt = undefined
      const wasEmpty = target.graph.order === 0
      const layoutWas = target.layoutState() === "running"
      const diff = target.apply(current, modelNow, palette)
      container.dataset["nodes"] = String(target.graph.order)
      container.dataset["edges"] = String(target.graph.size)
      if (current.nodes.length > 0 && !drawnOnce) {
        drawnOnce = true
        // Marked after the frame that draws it; the layout starts after the mark, so the first positions are the seeded ones.
        deferLayout = true
        frame = requestAnimationFrame(() => {
          frame = undefined
          markFirstDraw(target.graph.order, target.graph.size)
          deferLayout = false
          if (pendingLayout !== undefined) {
            const ms = pendingLayout
            pendingLayout = undefined
            target.startLayout(ms)
          }
        })
      } else if (drawnOnce && started !== undefined && (diff.added > 0 || diff.removed > 0 || diff.changed > 0)) {
        mark("kos-graph:update", { added: diff.added, removed: diff.removed, changed: diff.changed, ms: Math.round(performance.now() - started) })
      }
      if (diff.added > 0 || wasEmpty && current.nodes.length > 0) {
        setLayoutRunning(true)
        const ms = wasEmpty ? (current.nodes.length > 1000 ? 20_000 : 10_000) : 3000
        if (deferLayout) {
          pendingLayout = ms
          container.dataset["layout"] = "running"
        }
        else target.startLayout(ms)
      } else if (layoutWas && target.layoutState() === "stopped" && !deferLayout) {
        // A removal ended the running layout (`prepareChange`); the rest of the graph is laid out again.
        setLayoutRunning(true)
        target.startLayout(3000)
      }
    })
  })

  // Hovered node and its neighbours at full strength; the selection is always marked.
  createEffect(() => {
    const id = hover()
    const current = drawn()
    const chosen = selected()
    untrack(() => {
      if (canvas === undefined) return
      if (id === null) {
        canvas.setFocus(undefined, chosen)
        return
      }
      const near = new Set<string>([id])
      for (const edge of current.edges) {
        if (edge.source === id) near.add(edge.target)
        else if (edge.target === id) near.add(edge.source)
      }
      canvas.setFocus(near, chosen)
    })
  })
  const hoverLinks = createMemo(() => {
    const id = hover()
    if (id === null) return []
    const counts = new Map<string, number>()
    const names = new Map(model().linkTypes.map((link) => [link.key, link.name]))
    for (const edge of drawn().edges) {
      if (edge.source !== id && edge.target !== id) continue
      const name = names.get(edge.linkType) ?? "Link"
      counts.set(name, (counts.get(name) ?? 0) + 1)
    }
    return [...counts].map(([name, count]) => `${name} ×${count}`)
  })

  // The theme changes the colours Sigma is given.
  onMount(() => {
    const observer = new MutationObserver(() => canvas?.setColours(readColours()))
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] })
    onCleanup(() => observer.disconnect())
    window.__kosGraphView = {
      counts: () => ({ nodes: canvas?.graph.order ?? 0, edges: canvas?.graph.size ?? 0 }),
      nodeIds: () => canvas?.graph.nodes() ?? [],
      selected,
      viewportPosition: (id) => {
        if (canvas === undefined || !canvas.graph.hasNode(id)) return undefined
        const { x, y } = canvas.graph.getNodeAttributes(id)
        return canvas.sigma.graphToViewport({ x, y })
      },
      graphPosition: (id) => {
        if (canvas === undefined || !canvas.graph.hasNode(id)) return undefined
        const { x, y } = canvas.graph.getNodeAttributes(id)
        return { x, y }
      },
      layoutState: () => canvas?.layoutState() ?? "stopped",
      readTimes: (assertionsLive = false) => {
        const times: Array<{ read: string; ms: number }> = []
        readModelInput(live, {
          isOn: isOn(),
          snapshot: snapshot().objects,
          assertionReads: assertionsLive ? undefined : snapshot().assertionReads,
          focus: undefined,
          timed: (read, ms) => times.push({ read, ms })
        })
        return times
      },
      camera: () => canvas?.sigma.getCamera().getState() ?? { x: 0, y: 0, ratio: 1 }
    }
  })
  // Leaving the page kills the layout supervisor, so no layout worker outlives the route.
  onCleanup(() => {
    if (frame !== undefined) cancelAnimationFrame(frame)
    canvas?.kill()
    canvas = undefined
    delete window.__kosGraphView
  })

  const choose = (id: string) => {
    setSelected(id)
    setExpansions((before) => (before.has(id) ? before : new Map(before).set(id, EXPAND_CAP)))
    setJumped((before) => (before.has(id) ? before : new Set<string>(before).add(id)))
    centreOn = id
    queueMicrotask(() => {
      if (canvas !== undefined && !canvas.sigma.getCamera().isAnimating()) centre(id)
    })
  }
  const showMore = (id: string) => setExpansions((before) => new Map(before).set(id, Number.POSITIVE_INFINITY))
  // Back to the start view: no expansions, no search jumps, no date range. The focus in the address stays,
  // and the focused object is selected again, as at the opening.
  const reset = () => {
    setExpansions(new Map<string, number>())
    setJumped(new Set<string>())
    setRangeSignal(null)
    setFilters((before) => ({ ...before, keepUndated: true }))
    setSelected(focusExists() ? focusParam() : undefined)
  }
  const setRange = (next: { from: string; to: string } | null) => setRangeSignal(next)

  const typed = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      setQuery("")
      return
    }
    // Enter that ends an IME composition picks a candidate of the IME, not a hit.
    if (event.key === "Enter" && !event.isComposing && event.keyCode !== 229) {
      const first = results()[0]
      if (first !== undefined) {
        choose(first.id)
        setQuery("")
      }
    }
  }

  return (
    <div class="gv-root">
      <div class="gv-bar">
        <h1 class="gv-heading">Graph</h1>
        <div class="gv-search">
          <input
            type="search"
            class="gv-input"
            aria-label="Search nodes"
            placeholder="Search nodes"
            value={query()}
            onInput={(event) => setQuery(event.currentTarget.value)}
            onKeyDown={typed}
          />
          <Show when={results().length > 0}>
            <ul class="gv-results" aria-label="Search results">
              <For each={results()}>
                {(hit) => (
                  <li>
                    <button
                      type="button"
                      class="gv-result"
                      onClick={() => {
                        choose(hit.id)
                        setQuery("")
                      }}
                    >
                      <span>{hit.label}</span>
                      <span class="gv-count">{model().types.find((type) => type.key === hit.typeKey)?.name}</span>
                    </button>
                  </li>
                )}
              </For>
            </ul>
          </Show>
        </div>
        <label class="gv-start">
          <span>Start with</span>
          <select aria-label="Start with" value={String(limit())} onChange={(event) => {
            askedAt = performance.now()
            setLimit(Number(event.currentTarget.value))
          }}>
            <For each={START_LIMITS}>
              {(count) => <option value={String(count)} selected={count === limit()}>{count === 10000 ? "All" : `Top ${count.toLocaleString("en-US")}`}</option>}
            </For>
          </select>
        </label>
        <button type="button" class="gv-button" onClick={reset}>Reset</button>
        <button
          type="button"
          class="gv-button"
          title="Read the objects of the switched-off types and of no type again"
          onClick={refresh}
        >
          Refresh
        </button>
        <span class="gv-asof">
          Dates and history as of {snapshot().at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })} · Refresh to update
        </span>
        <button type="button" class="gv-button" onClick={() => { setLayoutRunning(true); canvas?.startLayout(10_000) }}>Re-layout</button>
        <button type="button" class="gv-button" disabled={!layoutRunning()} onClick={() => canvas?.pauseLayout()}>Pause</button>
        <Show when={focusParam() === undefined && drawn().nodes.length < drawn().passing}>
          <span class="gv-shown" role="status">{drawn().nodes.length.toLocaleString("en-US")} of {drawn().passing.toLocaleString("en-US")} shown</span>
        </Show>
        <Show when={missing()}>
          <span class="gv-missing" role="status">This object is not in the Lake</span>
        </Show>
      </div>
      <div class="gv-body">
        <FilterPanel
          model={model()}
          colours={colours()}
          filters={filters()}
          setFilters={(change) => setFilters(change)}
          span={span()}
          range={range()}
          setRange={setRange}
        />
        <div class="gv-stage">
          <Show when={noWebgl()}>
            <p class="gv-nowebgl" role="alert">This browser can't draw the graph: WebGL is off</p>
          </Show>
          <div
            class="gv-canvas"
            ref={(element) => (container = element)}
            data-graph-view=""
            data-nodes="0"
            data-edges="0"
            data-layout="stopped"
          />
          <Show when={!noWebgl() && notice()}>
            {(text) => <p class="gv-empty" role="status">{text()}</p>}
          </Show>
          <Show when={hover() !== null && hoverLinks().length > 0}>
            <p class="gv-hover" role="status">{hoverLinks().join(", ")}</p>
          </Show>
        </div>
        <Show when={selected()} keyed>
          {(id) => (
            <div class="gv-side">
              <DetailsPanel model={model()} id={id} choose={choose} />
              <Show when={(drawn().hidden.get(id) ?? 0) > 0}>
                <button type="button" class="gv-button" onClick={() => showMore(id)}>Show {drawn().hidden.get(id)} more</button>
              </Show>
            </div>
          )}
        </Show>
      </div>
    </div>
  )
}
