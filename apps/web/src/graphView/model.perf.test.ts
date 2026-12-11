// The model of a world of 10,000 individuals, built in memory with no Lake and no server (SPEC-098 AC-14).
import { assert, describe, it } from "@effect/vitest"
import { inventedWorld } from "./inventedWorld.ts"
import { buildGraphModel } from "./model.ts"
import type { GraphModel, GraphNode } from "./model.ts"
import { computeDrawn, defaultFilters } from "./selection.ts"
import { syntheticInput } from "./syntheticInput.testing.ts"

describe("graph model at 10,000 nodes", () => {
  it("the synthetic input gives the counts the world was built to have", () => {
    const world = inventedWorld({ nodes: 300, seed: 1 })
    const model = buildGraphModel(syntheticInput(world))
    for (const [type, count] of Object.entries(world.expected.candidatesByType)) {
      assert.strictEqual(model.types.find((entry) => entry.name === type)?.count, count, type)
    }
    assert.strictEqual(model.relationEdges, Object.values(world.expected.relationEdgesByLink).reduce((a, b) => a + b, 0))
    assert.strictEqual(model.assertionEdges.contradicted, world.expected.assertionOnlyEdges.contradicted)
  })

  it("builds in 1.5 s", () => {
    const world = inventedWorld({ nodes: 10_000, seed: 1 })
    const input = syntheticInput(world)
    const started = performance.now()
    const model = buildGraphModel(input)
    const ms = performance.now() - started
    console.log(`PERF model10k ${ms.toFixed(0)} ms, nodes ${model.nodes.size}, edges ${model.edges.length}`)
    assert.isAtLeast(model.nodes.size, 10_000)
    assert.isBelow(ms, 1500)
  })

  it("AC-5: \"All\" draws 10,000 of 10,000, and 10,000 of 10,050", () => {
    const model = (count: number): GraphModel => {
      const nodes = new Map<string, GraphNode>()
      for (let i = 0; i < count; i++) {
        const id = `n${String(i).padStart(6, "0")}`
        nodes.set(id, { id, label: id, typeKey: "t", system: false, dates: [], inDispute: false })
      }
      return {
        nodes, edges: [], linkTypes: [], types: [{ key: "t", name: "T", system: false, count }], history: new Map(),
        hasAssertions: false, relationEdges: 0, assertionEdges: { contradicted: 0, ended: 0 }
      }
    }
    const all = { focus: undefined, limit: 10_000, expansions: new Map(), jumped: new Set<string>(), selected: undefined }
    const exact = computeDrawn(model(10_000), defaultFilters, all)
    assert.strictEqual(exact.nodes.length, 10_000)
    assert.strictEqual(exact.passing, 10_000)
    const over = computeDrawn(model(10_050), defaultFilters, all)
    assert.strictEqual(over.nodes.length, 10_000)
    assert.strictEqual(over.passing, 10_050)
  })
})
