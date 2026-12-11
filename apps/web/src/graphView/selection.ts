// What the graph view draws (SPEC-098, "The page"): the model, narrowed by the filters, started
// from the top nodes or a focus, and grown by expansions. Pure: the page keeps the state.
import { type EdgeState, type GraphEdge, type GraphModel, type GraphNode } from "./model.ts"

export interface Filters {
  // Overrides of the default for a type: on for a type outside "System", off for one inside it.
  readonly typeOverride: ReadonlyMap<string, boolean>
  readonly linkOff: ReadonlySet<string>
  readonly showEnded: boolean
  readonly showContradicted: boolean
  // The range of days, both inclusive, or null when the range is not set.
  readonly range: { readonly from: string; readonly to: string } | null
  readonly keepUndated: boolean
}

export const defaultFilters: Filters = {
  typeOverride: new Map(),
  linkOff: new Set(),
  showEnded: false,
  showContradicted: true,
  range: null,
  keepUndated: true
}

export const START_LIMITS = [100, 300, 1000, 10000] as const
export const ALL_CAP = 10_000
export const EXPAND_CAP = 200

export interface View {
  readonly focus: string | undefined
  readonly limit: number
  // How many neighbours of a node were added by clicking it.
  readonly expansions: ReadonlyMap<string, number>
  // Nodes added by a search jump.
  readonly jumped: ReadonlySet<string>
  // The selected node, always kept.
  readonly selected: string | undefined
}

export interface Drawn {
  // Node IDs in draw order: the start set, then what was added.
  readonly nodes: ReadonlyArray<string>
  readonly edges: ReadonlyArray<GraphEdge>
  // The degree of every node that passes the filters, over the edges that pass them.
  readonly degree: ReadonlyMap<string, number>
  // How many candidates pass the type and date filters.
  readonly passing: number
  // The neighbours of a node that are not drawn, by node, for "Show N more".
  readonly hidden: ReadonlyMap<string, number>
}

export const typeOn = (model: GraphModel, filters: Filters, key: string): boolean => {
  const override = filters.typeOverride.get(key)
  if (override !== undefined) return override
  return !(model.types.find((type) => type.key === key)?.system ?? false)
}

const dayIn = (day: string, range: { from: string; to: string }) => day >= range.from && day <= range.to

const nodePasses = (node: GraphNode, filters: Filters): boolean => {
  const range = filters.range
  if (range === null) return true
  if (node.dates.length === 0) return filters.keepUndated
  return node.dates.some((day) => dayIn(day, range))
}

const edgeStateOk = (state: EdgeState, relationBacked: boolean, filters: Filters): boolean =>
  state === "ended" ? filters.showEnded : state === "contradicted" && !relationBacked ? filters.showContradicted : true

export const edgePasses = (edge: GraphEdge, filters: Filters): boolean => {
  if (filters.linkOff.has(edge.linkType)) return false
  if (!edgeStateOk(edge.state, edge.relationBacked, filters)) return false
  const range = filters.range
  if (range === null) return true
  if (edge.interval === null) return filters.keepUndated
  const from = edge.interval.from
  const to = edge.interval.to
  return (from === null || from <= range.to) && (to === null || to >= range.from)
}

const byDegree = (degree: ReadonlyMap<string, number>) => (a: string, b: string) =>
  (degree.get(b) ?? 0) - (degree.get(a) ?? 0) || (a < b ? -1 : a > b ? 1 : 0)

export const computeDrawn = (model: GraphModel, filters: Filters, view: View): Drawn => {
  const typeEnabled = new Map<string, boolean>()
  const enabled = (key: string) => {
    let on = typeEnabled.get(key)
    if (on === undefined) typeEnabled.set(key, (on = typeOn(model, filters, key)))
    return on
  }
  const forced = new Set<string>(view.jumped)
  if (view.focus !== undefined) forced.add(view.focus)
  if (view.selected !== undefined) forced.add(view.selected)
  const passes = new Set<string>()
  const natural: Array<string> = []
  let passing = 0
  for (const node of model.nodes.values()) {
    if (!enabled(node.typeKey) || !nodePasses(node, filters)) continue
    passes.add(node.id)
    natural.push(node.id)
    passing++
  }
  // A focus always passes, and so does what a search jumped to or the selection.
  for (const id of forced) if (model.nodes.has(id)) passes.add(id)
  const degree = new Map<string, number>()
  const adjacency = new Map<string, Array<string>>()
  const kept: Array<GraphEdge> = []
  for (const edge of model.edges) {
    if (!passes.has(edge.source) || !passes.has(edge.target) || edge.source === edge.target) continue
    if (!edgePasses(edge, filters)) continue
    kept.push(edge)
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1)
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1)
    for (const [from, to] of [[edge.source, edge.target], [edge.target, edge.source]] as const) {
      const list = adjacency.get(from)
      if (list === undefined) adjacency.set(from, [to])
      else list.push(to)
    }
  }
  const order = byDegree(degree)
  const neighboursOf = (id: string): Array<string> => {
    const list = adjacency.get(id)
    return list === undefined ? [] : [...new Set(list)].sort(order)
  }
  const drawn = new Set<string>()
  const list: Array<string> = []
  const add = (id: string) => {
    if (drawn.has(id) || !model.nodes.has(id)) return
    drawn.add(id)
    list.push(id)
  }
  if (view.focus !== undefined && model.nodes.has(view.focus)) {
    add(view.focus)
    for (const id of neighboursOf(view.focus).slice(0, EXPAND_CAP)) add(id)
  } else {
    natural.sort(order)
    for (const id of natural.slice(0, Math.min(view.limit, ALL_CAP))) add(id)
  }
  for (const id of view.jumped) add(id)
  if (view.selected !== undefined) add(view.selected)
  // Expansions: each clicked node brings its neighbours; one brought may have been clicked too.
  for (let changed = true, rounds = 0; changed && rounds < 8; rounds++) {
    changed = false
    for (const [id, count] of view.expansions) {
      if (!drawn.has(id)) continue
      for (const neighbour of neighboursOf(id).slice(0, count)) {
        if (!drawn.has(neighbour)) {
          add(neighbour)
          changed = true
        }
      }
    }
  }
  const edges = kept.filter((edge) => drawn.has(edge.source) && drawn.has(edge.target))
  const hidden = new Map<string, number>()
  for (const id of drawn) {
    const missing = neighboursOf(id).filter((neighbour) => !drawn.has(neighbour)).length
    if (missing > 0) hidden.set(id, missing)
  }
  return { nodes: list, edges, degree, passing, hidden }
}

// The span of the days that the candidates passing the type filter and their edges hold, or null
// when they hold none.
export const dateSpan = (model: GraphModel, filters: Filters): { from: string; to: string } | null => {
  let from: string | null = null
  let to: string | null = null
  const note = (day: string | null) => {
    if (day === null) return
    if (from === null || day < from) from = day
    if (to === null || day > to) to = day
  }
  const ok = (key: string) => typeOn(model, filters, key)
  const okByNode = new Map<string, boolean>()
  const nodeOk = (id: string) => {
    let value = okByNode.get(id)
    if (value === undefined) {
      const node = model.nodes.get(id)
      okByNode.set(id, (value = node !== undefined && ok(node.typeKey)))
    }
    return value
  }
  for (const node of model.nodes.values()) {
    if (node.dates.length > 0 && nodeOk(node.id)) for (const day of node.dates) note(day)
  }
  for (const edge of model.edges) {
    if (edge.interval === null || !nodeOk(edge.source) || !nodeOk(edge.target)) continue
    note(edge.interval.from)
    note(edge.interval.to)
  }
  return from === null || to === null ? null : { from, to }
}

// Colours: a fixed palette of 12, readable in the light and dark themes. The first 12 types outside
// "System" get one each; the rest share the grey.
export const PALETTE: ReadonlyArray<string> = [
  "#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#b07aa1", "#76b7b2",
  "#edc948", "#9c755f", "#ff9da7", "#2f9e8f", "#8a6fdf", "#d4672e"
]
export const OTHER_COLOUR = "#9a9a9a"

// What to say when nothing is drawn, so the blank canvas is never unexplained; undefined when something is.
export const emptyNotice = (model: GraphModel, filters: Filters, drawnCount: number): string | undefined => {
  if (drawnCount > 0) return undefined
  if (model.nodes.size === 0) return "There are no objects to draw yet."
  const hidden = model.types.filter((type) => !typeOn(model, filters, type.key) && type.count > 0)
  if (hidden.length > 0) {
    const list = hidden.slice(0, 4).map((type) => `${type.count.toLocaleString("en-US")} ${type.name}`).join(", ")
    return `Nothing is drawn: the type filter hides ${list}${hidden.length > 4 ? " and more" : ""}. Tick a type under Types, or under System, to show it.`
  }
  return "Nothing is drawn: the filters and the date range leave no object. Clear the range or reset the filters."
}

// A type keeps the colour it first got while the page is open: `assigned` is what the page gave before. Types
// without a colour take the free palette entries in the model's order (by count, then name), at each draw.
// The result holds every earlier entry and the new ones; the argument is not changed.
export const colourMap = (model: GraphModel, assigned: ReadonlyMap<string, string> = new Map()): Map<string, string> => {
  const map = new Map(assigned)
  const used = new Set(assigned.values())
  for (const type of model.types) {
    if (map.has(type.key)) continue
    if (type.system) {
      map.set(type.key, OTHER_COLOUR)
      continue
    }
    const colour = PALETTE.find((entry) => !used.has(entry)) ?? OTHER_COLOUR
    used.add(colour)
    map.set(type.key, colour)
  }
  return map
}

export const fold = (text: string) => text.normalize("NFC").toLowerCase().replace(/ё/g, "е")

export interface SearchHit {
  readonly id: string
  readonly label: string
  readonly typeKey: string
}

// A substring, case-insensitive after NFC, over every candidate's name: those outside "System"
// first. Up to `limit` hits.
export const searchNodes = (model: GraphModel, query: string, limit = 20): ReadonlyArray<SearchHit> => {
  const needle = fold(query.trim())
  if (needle === "") return []
  const hits: Array<SearchHit> = []
  const later: Array<SearchHit> = []
  for (const node of model.nodes.values()) {
    if (hits.length >= limit) break
    if (!fold(node.label).includes(needle)) continue
    const hit = { id: node.id, label: node.label, typeKey: node.typeKey }
    if (node.system) {
      if (later.length < limit) later.push(hit)
    } else hits.push(hit)
  }
  return [...hits, ...later].slice(0, limit)
}

// The node size from its degree: the logarithm, from 3 to 15 px.
export const sizeOf = (degree: number, maxDegree: number): number =>
  maxDegree <= 0 ? 3 : 3 + 12 * (Math.log(1 + degree) / Math.log(1 + maxDegree))
