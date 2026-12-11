// The Sigma wrapper of the graph view (SPEC-098): a graphology graph drawn by Sigma, changed by
// differences so positions and the camera stay, and laid out by ForceAtlas2 in its worker
// supervisor. No framework in here: the Solid page (graphPage.tsx) owns one canvas and talks to it.
import forceAtlas2 from "graphology-layout-forceatlas2"
import FA2Layout from "graphology-layout-forceatlas2/worker"
import { MultiDirectedGraph } from "graphology"
import Sigma from "sigma"
import { extremityArrow } from "sigma/rendering"
import { mulberry32 } from "./prng.ts"
import type { GraphEdge, GraphModel } from "./model.ts"
import { type Drawn, OTHER_COLOUR, sizeOf } from "./selection.ts"

export interface NodeAttrs {
  label: string
  x: number
  y: number
  size: number
  color: string
  big: boolean
  [key: string]: unknown
}

export interface EdgeAttrs {
  size: number
  color: string
  state: string
  linkType: string
  [key: string]: unknown
}

export interface Colours {
  readonly edge: string
  readonly contradicted: string
  readonly ended: string
  readonly label: string
}

export interface Diff {
  readonly added: number
  readonly removed: number
  readonly changed: number
}

export type LayoutReason = "settled" | "time" | "user"

export interface CanvasHooks {
  readonly clickNode: (id: string) => void
  readonly clickStage: () => void
  readonly hover: (id: string | null) => void
  readonly layoutStopped: (reason: LayoutReason, ms: number) => void
  // Whether the layout runs: told at its start and at every end, a silent one included, so a button
  // follows `data-layout`.
  readonly layoutRunning: (running: boolean) => void
}

const SAMPLE_MS = 500

export class GraphCanvas {
  readonly graph = new MultiDirectedGraph<NodeAttrs, EdgeAttrs>()
  readonly sigma: Sigma<NodeAttrs, EdgeAttrs>
  private supervisor: FA2Layout | undefined
  private sampler: ReturnType<typeof setInterval> | undefined
  private stopper: ReturnType<typeof setTimeout> | undefined
  private lastSample: Map<string, [number, number]> | undefined
  private calm = 0
  private startedAt = 0
  private random = mulberry32(1)
  private running = false
  private focusSet: ReadonlySet<string> | undefined
  private selectedId: string | undefined
  private colours: Colours = { edge: "#8b93a1", contradicted: "#b42318", ended: "#c7cbd1", label: "#1e2024" }
  private placed = 0
  private killed = false

  private readonly hooks: CanvasHooks

  constructor(container: HTMLElement, hooks: CanvasHooks) {
    this.hooks = hooks
    this.sigma = new Sigma<NodeAttrs, EdgeAttrs>(this.graph, container, {
      primitives: { edges: { extremities: [extremityArrow()], defaultHead: "arrow" } },
      settings: {
        // Sizes in pixels whatever the extent of the layout (the default scales them with the extent).
        itemSizesReference: "screen",
        labelRenderedSizeThreshold: 8,
        labelDensity: 0.7,
        hideEdgesOnMove: false
      },
      nodeReducer: (key, data, attrs) => {
        const out: Record<string, unknown> = {}
        const set = this.focusSet
        if (set !== undefined && !set.has(key)) {
          out["color"] = "#c9ccd2"
          out["opacity"] = 0.35
          out["labelVisibility"] = "hidden"
        } else if (set !== undefined || attrs.big || key === this.selectedId) {
          out["labelVisibility"] = "visible"
        }
        if (key === this.selectedId) {
          out["size"] = data.size + 3
          out["zIndex"] = 10
          out["highlighted"] = true
        }
        out["labelColor"] = this.colours.label
        return out
      },
      edgeReducer: (_key, data, attrs) => {
        const out: Record<string, unknown> = { head: "arrow", color: attrs.color }
        const set = this.focusSet
        if (set !== undefined) {
          const touches = set.has(this.graph.source(_key)) && set.has(this.graph.target(_key))
          if (!touches) out["opacity"] = 0.08
        }
        void data
        return out
      }
    })
    this.sigma.on("clickNode", ({ node }) => hooks.clickNode(node))
    this.sigma.on("clickStage", () => hooks.clickStage())
    this.sigma.on("enterNode", ({ node }) => hooks.hover(node))
    this.sigma.on("leaveNode", () => hooks.hover(null))
  }

  setColours(colours: Colours) {
    this.colours = colours
    this.graph.forEachEdge((key, attrs) => {
      this.graph.setEdgeAttribute(key, "color", this.edgeColour(attrs.state))
    })
    this.sigma.refresh()
  }

  private edgeColour(state: string): string {
    return state === "contradicted" ? this.colours.contradicted : state === "ended" ? this.colours.ended : this.colours.edge
  }

  // Draws exactly `drawn`, by difference. New nodes start beside their first drawn neighbour, else
  // on a disc, from the seeded generator; the others keep their position.
  apply(drawn: Drawn, model: GraphModel, colours: ReadonlyMap<string, string>): Diff {
    const graph = this.graph
    const wanted = new Set(drawn.nodes)
    let added = 0
    let removed = 0
    let changed = 0
    // A supervisor respawns its worker on every added or dropped node or edge, so a running layout is
    // ended before the first of them, and only then.
    let prepared = false
    const prepare = () => {
      if (prepared) return
      prepared = true
      this.prepareChange()
    }
    // Edges first: a dropped node takes its edges along, and a changed edge is dropped and added.
    const wantedEdges = new Map<string, GraphEdge>()
    for (const edge of drawn.edges) wantedEdges.set(edge.id, edge)
    for (const key of graph.edges()) {
      const edge = wantedEdges.get(key)
      if (edge === undefined) {
        prepare()
        graph.dropEdge(key)
        continue
      }
      const attrs = graph.getEdgeAttributes(key)
      if (attrs.state !== edge.state || attrs.linkType !== edge.linkType || graph.source(key) !== edge.source || graph.target(key) !== edge.target) {
        prepare()
        graph.dropEdge(key)
      }
    }
    for (const key of graph.nodes()) {
      if (!wanted.has(key)) {
        prepare()
        graph.dropNode(key)
        removed++
      }
    }
    // Order of placement: the draw order, which is degree then ID for a fresh start.
    const order = graph.order === 0
      ? [...drawn.nodes].sort((a, b) => (drawn.degree.get(b) ?? 0) - (drawn.degree.get(a) ?? 0) || (a < b ? -1 : a > b ? 1 : 0))
      : [...drawn.nodes]
    if (graph.order === 0) {
      this.random = mulberry32(1)
      this.placed = 0
    }
    const neighbours = new Map<string, Array<string>>()
    for (const edge of drawn.edges) {
      for (const [a, b] of [[edge.source, edge.target], [edge.target, edge.source]] as const) {
        const list = neighbours.get(a)
        if (list === undefined) neighbours.set(a, [b])
        else list.push(b)
      }
    }
    let maxDegree = 0
    for (const id of drawn.nodes) maxDegree = Math.max(maxDegree, drawn.degree.get(id) ?? 0)
    const radius = 4 * Math.sqrt(Math.max(order.length, 1))
    for (const id of order) {
      const node = model.nodes.get(id)
      if (node === undefined) continue
      const size = sizeOf(drawn.degree.get(id) ?? 0, maxDegree)
      const color = colours.get(node.typeKey) ?? OTHER_COLOUR
      if (graph.hasNode(id)) {
        const attrs = graph.getNodeAttributes(id)
        if (attrs.label !== node.label || attrs.color !== color || Math.abs(attrs.size - size) > 0.01) {
          graph.mergeNodeAttributes(id, { label: node.label, color, size })
          changed++
        }
        continue
      }
      let x: number
      let y: number
      const anchor = (neighbours.get(id) ?? []).find((other) => graph.hasNode(other))
      if (anchor !== undefined) {
        const at = graph.getNodeAttributes(anchor)
        const angle = this.random() * Math.PI * 2
        const distance = 1 + this.random() * 2
        x = at.x + Math.cos(angle) * distance
        y = at.y + Math.sin(angle) * distance
      } else {
        const angle = this.random() * Math.PI * 2
        const distance = radius * Math.sqrt(this.random())
        x = Math.cos(angle) * distance
        y = Math.sin(angle) * distance
      }
      prepare()
      graph.addNode(id, { label: node.label, x, y, size, color, big: false })
      this.placed++
      added++
    }
    for (const edge of drawn.edges) {
      if (graph.hasEdge(edge.id)) continue
      prepare()
      graph.addDirectedEdgeWithKey(edge.id, edge.source, edge.target, {
        size: 1.2,
        color: this.edgeColour(edge.state),
        state: edge.state,
        linkType: edge.linkType
      })
    }
    // The 50 largest nodes keep their labels.
    const bySize = graph.nodes().sort((a, b) => graph.getNodeAttribute(b, "size") - graph.getNodeAttribute(a, "size") || (a < b ? -1 : 1))
    const big = new Set(bySize.slice(0, 50))
    graph.forEachNode((key, attrs) => {
      const isBig = big.has(key)
      if (attrs.big !== isBig) graph.setNodeAttribute(key, "big", isBig)
    })
    this.sigma.setSetting("hideEdgesOnMove", graph.size > 5000)
    this.sigma.refresh()
    return { added, removed, changed }
  }

  // The nodes and edges to draw at full strength: a hovered node and its neighbours, or none.
  setFocus(ids: ReadonlySet<string> | undefined, selected: string | undefined) {
    this.focusSet = ids
    this.selectedId = selected
    this.sigma.refresh({ skipIndexation: true })
  }

  // ---- layout ----------------------------------------------------------------------------

  layoutState(): "running" | "stopped" {
    return this.running ? "running" : "stopped"
  }

  // Starts ForceAtlas2 in its worker supervisor for at most `maxMs`; stops by itself when it settles.
  startLayout(maxMs: number) {
    if (this.killed) return
    this.endLayout("user", false)
    if (this.graph.order < 2) {
      this.hooks.layoutStopped("settled", 0)
      return
    }
    const settings = forceAtlas2.inferSettings(this.graph)
    this.supervisor = new FA2Layout(this.graph, {
      settings: { ...settings, barnesHutOptimize: this.graph.order > 2000 }
    })
    this.supervisor.start()
    this.running = true
    this.startedAt = performance.now()
    this.calm = 0
    this.lastSample = this.snapshot()
    this.sampler = setInterval(() => this.sample(), SAMPLE_MS)
    this.stopper = setTimeout(() => this.endLayout("time", true), maxMs)
    this.sigma.getContainer().dataset["layout"] = "running"
    this.hooks.layoutRunning(true)
  }

  // The user's stop: "Pause".
  pauseLayout() {
    this.endLayout("user", true)
  }

  private snapshot(): Map<string, [number, number]> {
    const copy = new Map<string, [number, number]>()
    this.graph.forEachNode((key, attrs) => copy.set(key, [attrs.x, attrs.y]))
    return copy
  }

  private sample() {
    const before = this.lastSample
    const now = this.snapshot()
    this.lastSample = now
    if (before === undefined || now.size === 0) return
    let moved = 0
    let counted = 0
    let minX = Infinity
    let maxX = -Infinity
    let minY = Infinity
    let maxY = -Infinity
    for (const [key, [x, y]] of now) {
      minX = Math.min(minX, x)
      maxX = Math.max(maxX, x)
      minY = Math.min(minY, y)
      maxY = Math.max(maxY, y)
      const was = before.get(key)
      if (was === undefined) continue
      moved += Math.hypot(x - was[0], y - was[1])
      counted++
    }
    const diagonal = Math.hypot(maxX - minX, maxY - minY)
    const mean = counted === 0 ? 0 : moved / counted
    this.calm = diagonal > 0 && mean < diagonal * 0.001 ? this.calm + 1 : 0
    if (this.calm >= 2) this.endLayout("settled", true)
  }

  // Stops the layout and kills its supervisor, so its worker ends.
  private endLayout(reason: LayoutReason, report: boolean) {
    if (this.sampler !== undefined) clearInterval(this.sampler)
    if (this.stopper !== undefined) clearTimeout(this.stopper)
    this.sampler = undefined
    this.stopper = undefined
    const supervisor = this.supervisor
    this.supervisor = undefined
    if (supervisor !== undefined) {
      supervisor.stop()
      supervisor.kill()
    }
    const wasRunning = this.running
    this.running = false
    if (!this.killed) this.sigma.getContainer().dataset["layout"] = "stopped"
    if (wasRunning) this.hooks.layoutRunning(false)
    if (wasRunning && report) this.hooks.layoutStopped(reason, Math.round(performance.now() - this.startedAt))
  }

  // Before the graph changes: a supervisor respawns its worker on every change, so it is ended first.
  prepareChange() {
    if (this.running) this.endLayout("user", false)
  }

  kill() {
    if (this.killed) return
    this.endLayout("user", false)
    this.killed = true
    this.sigma.kill()
    this.graph.clear()
  }
}
