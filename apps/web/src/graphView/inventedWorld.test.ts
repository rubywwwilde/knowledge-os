// The invented world and the pure selection rules (SPEC-098, AC-15 and what AC-5, AC-7 and AC-10 rest on).
import { assert, describe, it } from "@effect/vitest"
import { inventedWorld, worldCounts } from "./inventedWorld.ts"
import type { GraphModel, GraphNode } from "./model.ts"
import { colourMap, computeDrawn, dateSpan, defaultFilters, OTHER_COLOUR, PALETTE, searchNodes, sizeOf } from "./selection.ts"

describe("inventedWorld", () => {
  it("the same nodes and seed give byte-identical JSON, another seed does not", () => {
    const a = JSON.stringify(inventedWorld({ nodes: 120, seed: 1 }), (_k, v) => (v instanceof Map ? [...v] : v))
    const b = JSON.stringify(inventedWorld({ nodes: 120, seed: 1 }), (_k, v) => (v instanceof Map ? [...v] : v))
    const c = JSON.stringify(inventedWorld({ nodes: 120, seed: 2 }), (_k, v) => (v instanceof Map ? [...v] : v))
    assert.strictEqual(a, b)
    assert.notStrictEqual(a, c)
  })

  it("holds the persona, the planted cases and its own counts, and nothing real", () => {
    for (const nodes of [60, 300, 1000]) {
      const world = inventedWorld({ nodes, seed: 1 })
      assert.strictEqual(world.names.get("o:person0"), "Dauren Alzhanov")
      assert.strictEqual(world.names.get("o:person1"), "Даурен Альжанов")
      const visible = Object.values(world.expected.candidatesByType).reduce((a, b) => a + b, 0)
      assert.isAtLeast(visible, nodes - 2)
      assert.isAtMost(visible, nodes + 12)
      assert.strictEqual(worldCounts(world).assertions, world.expected.assertions)
      assert.strictEqual(world.expected.assertionOnlyEdges.contradicted, 1)
      // The forbidden strings are searched for outside the repository (the verifier's step, AC-15).
      // Every other name is built from the syllable lists: Latin or Cyrillic letters and digits.
      for (const name of world.names.values()) assert.match(name, /^[\p{L}\p{N} :.-]+$/u)
    }
  })

  it("has an Assertion for every link and value, with 4 to 6 text values each", () => {
    const world = inventedWorld({ nodes: 120, seed: 1 })
    const texts = new Map<string, number>()
    for (const stage of world.stages) {
      for (const op of stage) {
        if (op.op === "value" && op.holder.startsWith("o:assertion") && "text" in op.value) texts.set(op.holder, (texts.get(op.holder) ?? 0) + 1)
      }
    }
    assert.strictEqual(texts.size, world.assertions.length)
    for (const count of texts.values()) assert.isAtLeast(count, 4)
    for (const count of texts.values()) assert.isAtMost(count, 6)
  })
})

const node = (id: string, typeKey: string, label = id, dates: ReadonlyArray<string> = [], system = false): GraphNode => ({
  id, label, typeKey, system, dates, inDispute: false
})

const small = (): GraphModel => {
  const nodes = new Map([
    node("a", "t1", "Алия Каримова"), node("b", "t1", "Bek"), node("c", "t2", "Cat", ["2026-03-01"]), node("d", "t2", "Dan", ["2026-09-01"]),
    node("s", "tsys", "assertion", ["2030-01-01"], true)
  ].map((n) => [n.id, n]))
  return {
    nodes,
    edges: [
      { id: "e1", source: "a", target: "b", linkType: "L", state: "current", relationBacked: true, interval: null },
      { id: "e2", source: "a", target: "c", linkType: "L", state: "current", relationBacked: true, interval: { from: "2026-02-01", to: "2026-04-01" } },
      { id: "e3", source: "c", target: "d", linkType: "M", state: "contradicted", relationBacked: false, interval: null }
    ],
    linkTypes: [{ key: "L", name: "L", count: 2 }, { key: "M", name: "M", count: 1 }],
    types: [
      { key: "t1", name: "One", system: false, count: 2 }, { key: "t2", name: "Two", system: false, count: 2 },
      { key: "tsys", name: "Sys", system: true, count: 1 }
    ],
    history: new Map(), hasAssertions: true, relationEdges: 2, assertionEdges: { contradicted: 1, ended: 0 }
  }
}

describe("selection", () => {
  it("starts from the top nodes by degree, then ID, and says how many pass", () => {
    const drawn = computeDrawn(small(), defaultFilters, { focus: undefined, limit: 2, expansions: new Map(), jumped: new Set(), selected: undefined })
    assert.deepStrictEqual(drawn.nodes, ["a", "c"])
    assert.strictEqual(drawn.passing, 4)
  })

  it("expands a clicked node by its neighbours, and a focus is always drawn", () => {
    const view = { focus: undefined, limit: 1, expansions: new Map([["a", 1]]), jumped: new Set<string>(), selected: undefined }
    const grown = computeDrawn(small(), defaultFilters, view).nodes
    assert.include(grown, "a")
    assert.strictEqual(grown.length, 2)
    const focus = computeDrawn(small(), defaultFilters, { ...view, focus: "s", expansions: new Map() })
    assert.include(focus.nodes, "s")
  })

  it("the date range keeps what overlaps, and keeps undated on request", () => {
    const filters = { ...defaultFilters, range: { from: "2026-01-01", to: "2026-05-01" }, keepUndated: false }
    const drawn = computeDrawn(small(), filters, { focus: undefined, limit: 10, expansions: new Map(), jumped: new Set(), selected: undefined })
    assert.deepStrictEqual([...drawn.nodes].sort(), ["c"])
    const kept = computeDrawn(small(), { ...filters, keepUndated: true }, { focus: undefined, limit: 10, expansions: new Map(), jumped: new Set(), selected: undefined })
    assert.deepStrictEqual([...kept.nodes].sort(), ["a", "b", "c"])
    assert.strictEqual(kept.edges.length, 2)
  })

  it("the span is taken over the nodes of the types that are on, and a world without dates has none", () => {
    assert.deepStrictEqual(dateSpan(small(), defaultFilters), { from: "2026-02-01", to: "2026-09-01" })
    const none = { ...small(), nodes: new Map([node("a", "t1")].map((n) => [n.id, n])), edges: [] }
    assert.isNull(dateSpan(none, defaultFilters))
  })

  it("searches every name, Cyrillic included, outside the System group first", () => {
    assert.deepStrictEqual(searchNodes(small(), "КАРИМ").map((hit) => hit.id), ["a"])
    assert.deepStrictEqual(searchNodes(small(), "a").map((hit) => hit.id), ["c", "d", "s"])
    assert.deepStrictEqual(searchNodes(small(), "zzz"), [])
  })

  it("colours the 12 biggest types, the rest share one, and sizes by the log of the degree from 3 to 15", () => {
    const types = Array.from({ length: 14 }, (_, i) => ({ key: `t${i}`, name: `T${i}`, system: false, count: 100 - i }))
    const model = { ...small(), types }
    const colours = colourMap(model)
    assert.strictEqual(new Set(PALETTE).size, 12)
    assert.strictEqual(colours.get("t11"), PALETTE[11])
    assert.strictEqual(colours.get("t12"), OTHER_COLOUR)
    assert.strictEqual(sizeOf(0, 10), 3)
    assert.closeTo(sizeOf(10, 10), 15, 1e-9)
  })
})
