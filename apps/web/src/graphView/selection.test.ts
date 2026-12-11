// Pure rules of the graph view's selection: the neighbour cap, the empty notice, colours and search (SPEC-098).
import { assert, describe, it } from "@effect/vitest"
import type { GraphEdge, GraphModel, GraphNode } from "./model.ts"
import { colourMap, computeDrawn, defaultFilters, emptyNotice, EXPAND_CAP, fold, OTHER_COLOUR, PALETTE, searchNodes, type View } from "./selection.ts"

const node = (id: string, typeKey = "t", label = id): GraphNode => ({ id, label, typeKey, system: false, dates: [], inDispute: false })
const modelOf = (nodes: ReadonlyArray<GraphNode>, edges: ReadonlyArray<GraphEdge>, types: GraphModel["types"] = [{ key: "t", name: "Thing", system: false, count: nodes.length }]): GraphModel => ({
  nodes: new Map(nodes.map((entry) => [entry.id, entry])), edges, linkTypes: [{ key: "l", name: "Knows", count: edges.length }], types,
  history: new Map(), hasAssertions: false, relationEdges: edges.length, assertionEdges: { contradicted: 0, ended: 0 }
})
const view = (extra: Partial<View> = {}): View => ({ focus: undefined, limit: 10_000, expansions: new Map(), jumped: new Set(), selected: undefined, ...extra })

// A hub with 250 neighbours: the spokes have degrees 1 and 2 (the first 40 also link to the next one).
const star = () => {
  const spokes = Array.from({ length: 250 }, (_, index) => `s${String(index).padStart(3, "0")}`)
  const edges: Array<GraphEdge> = spokes.map((id, index) => ({ id: `e${index}`, source: "hub", target: id, linkType: "l", state: "current", relationBacked: true, interval: null }))
  for (let index = 0; index < 40; index++) edges.push({ id: `x${index}`, source: spokes[index]!, target: spokes[index + 1]!, linkType: "l", state: "current", relationBacked: true, interval: null })
  return { model: modelOf([node("hub"), ...spokes.map((id) => node(id))], edges), spokes }
}

describe("AC-6 the neighbour cap", () => {
  it("a click draws 200 neighbours by degree then ID, 'Show 50 more' draws the rest, a focus draws 200 and itself", () => {
    const { model, spokes } = star()
    // Only the hub is drawn at first (limit 1); clicking it adds its first 200 neighbours.
    const clicked = computeDrawn(model, defaultFilters, view({ limit: 1, selected: "hub", expansions: new Map([["hub", EXPAND_CAP]]) }))
    assert.strictEqual(clicked.nodes.length, 201)
    assert.strictEqual(clicked.hidden.get("hub"), 50)
    // By degree (the linked spokes first), then ID.
    const expectedFirst = [...spokes].sort((a, b) => (clicked.degree.get(b) ?? 0) - (clicked.degree.get(a) ?? 0) || (a < b ? -1 : 1)).slice(0, EXPAND_CAP)
    assert.sameMembers(clicked.nodes.filter((id) => id !== "hub"), expectedFirst)
    const more = computeDrawn(model, defaultFilters, view({ limit: 1, selected: "hub", expansions: new Map([["hub", Number.POSITIVE_INFINITY]]) }))
    assert.strictEqual(more.nodes.length, 251)
    assert.isUndefined(more.hidden.get("hub"))
    const focused = computeDrawn(model, defaultFilters, view({ focus: "hub" }))
    assert.strictEqual(focused.nodes.length, 201)
    assert.include(focused.nodes, "hub")
  })
})

describe("what is said when nothing is drawn", () => {
  const files = modelOf([node("f1", "#file"), node("f2", "#file")], [], [{ key: "#file", name: "file", system: true, count: 2 }])
  it("a Lake of only files names what is hidden and how to show it", () => {
    const text = emptyNotice(files, defaultFilters, 0)!
    assert.include(text, "2 file")
    assert.include(text, "System")
    assert.isUndefined(emptyNotice(files, { ...defaultFilters, typeOverride: new Map([["#file", true]]) }, 2))
  })
  it("an empty Lake says so", () => {
    assert.include(emptyNotice(modelOf([], [], []), defaultFilters, 0)!, "no objects")
  })
})

describe("the legend keeps colours, and search folds ё and е", () => {
  const types = (names: ReadonlyArray<string>): GraphModel["types"] => names.map((key) => ({ key, name: key, system: false, count: 1 }))
  it("a type keeps its colour when others arrive with higher counts, and the argument is not changed", () => {
    const first = colourMap(modelOf([], [], types(["a", "b"])), new Map())
    const before = [...first]
    const later = colourMap(modelOf([], [], [{ key: "z", name: "z", system: false, count: 99 }, ...types(["a", "b"])]), first)
    assert.deepStrictEqual([...first], before)
    assert.strictEqual(later.get("a"), first.get("a"))
    assert.strictEqual(later.get("b"), first.get("b"))
    assert.notInclude([first.get("a"), first.get("b")], later.get("z"))
    assert.include(PALETTE, first.get("a")!)
    const many = colourMap(modelOf([], [], types(Array.from({ length: 14 }, (_, index) => `k${index}`))), new Map())
    assert.strictEqual([...many.values()].filter((colour) => colour === OTHER_COLOUR).length, 2)
  })
  it("ё matches е in a search", () => {
    const model = modelOf([node("a", "t", "Фёдор"), node("b", "t", "Other")], [])
    assert.deepStrictEqual(searchNodes(model, "федор").map((hit) => hit.id), ["a"])
    assert.deepStrictEqual(searchNodes(model, "ФЁДОР").map((hit) => hit.id), ["a"])
    assert.strictEqual(fold("Ёж"), "еж")
  })
})
