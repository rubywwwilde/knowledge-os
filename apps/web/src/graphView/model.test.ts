// The graph view's model, on the invented world written into an in-memory Lake and read as the page
// reads it, with `store.run` in place of `live` (SPEC-098, AC-3 and AC-4).
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Objects } from "@knowledge-os/lake/operations"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { inMemory } from "@knowledge-os/lake/testing"
import type { TypeRow } from "@knowledge-os/lake/queries"
import { Effect } from "effect"
import { inventedWorld, type World } from "./inventedWorld.ts"
import { buildGraphModel, type GraphEdge, type GraphModel, ASSERTION_FIELDS, hiddenByDefault, type ModelInput, planReads, readAssertionSnapshot, readFocus, readModelInput, type Reader } from "./model.ts"
import { computeDrawn, defaultFilters, type Filters, type View } from "./selection.ts"
import { writeWorld } from "./worldWriter.testing.ts"

const build = (store: LakeStore.LakeStore["Service"]) => {
  const input = readModelInput(store.run as Reader, {
    isOn: () => true,
    snapshot: (store.run as Reader)(Queries.elementsOf, SystemTypeId.thing),
    focus: undefined
  })
  return { input, model: buildGraphModel(input) }
}

const written = (world: World) =>
  Effect.gen(function*() {
    const ids = yield* writeWorld(world)
    const store = yield* LakeStore.LakeStore
    return { ids, store, ...build(store) }
  })

const view = (limit = 10_000, extra: Partial<View> = {}): View => ({
  focus: undefined,
  limit,
  expansions: new Map(),
  jumped: new Set(),
  selected: undefined,
  ...extra
})

const typeName = (model: GraphModel, id: string) => model.types.find((type) => type.key === model.nodes.get(id)!.typeKey)!.name
const linkName = (model: GraphModel, edge: GraphEdge) => model.linkTypes.find((link) => link.key === edge.linkType)!.name
const between = (model: GraphModel, a: string, b: string) =>
  model.edges.filter((edge) => (edge.source === a && edge.target === b) || (edge.source === b && edge.target === a))

describe("AC-3 relation-backed nodes and edges", () => {
  it.live("counts, directions, hidden types, trash and the property reads", () =>
    inMemory(Effect.gen(function*() {
      const world = inventedWorld({ nodes: 300, seed: 1 })
      const { ids, input, model } = yield* written(world)
      // Candidates by type equal the world's counts.
      const byType: Record<string, number> = {}
      for (const type of model.types) if (!type.system) byType[type.name] = type.count
      assert.deepStrictEqual(byType, world.expected.candidatesByType)
      // Relation-backed edges by link type equal the world's, and their IDs are distinct.
      const backed = model.edges.filter((edge) => edge.relationBacked)
      const byLink: Record<string, number> = {}
      for (const edge of backed) byLink[linkName(model, edge)] = (byLink[linkName(model, edge)] ?? 0) + 1
      assert.deepStrictEqual(byLink, world.expected.relationEdgesByLink)
      assert.strictEqual(new Set(backed.map((edge) => edge.id)).size, backed.length)
      assert.strictEqual(model.relationEdges, backed.length)
      // Direction: Member of Person -> Organization, Assigned to Task -> Person.
      for (const edge of backed) {
        const name = linkName(model, edge)
        if (name === "Member of") assert.deepStrictEqual([typeName(model, edge.source), typeName(model, edge.target)], ["Person", "Organization"])
        if (name === "Assigned to") assert.deepStrictEqual([typeName(model, edge.source), typeName(model, edge.target)], ["Task", "Person"])
      }
      // The relation reads exclude the Assertion's fields and their "F of" partners.
      const read = input.relationProperties.map((id) => input.properties.find((property) => property.id === id)!.name)
      for (const name of ["Subject", "Relation", "Object", "Assertion status", "Time kind", "Subject of", "Relation of", "Object of", "Text of", "Assertion status of"]) {
        assert.notInclude(read, name)
      }
      assert.includeMembers(read, ["Member of", "Member of of", "Assigned to", "State"])
      // With the default filters, no node of a hidden-by-default type is drawn.
      const drawn = computeDrawn(model, defaultFilters, view())
      assert.isAbove(drawn.nodes.length, 0)
      for (const id of drawn.nodes) assert.isFalse(model.nodes.get(id)!.system)
      // A focus on a text draws it.
      const text = [...model.nodes.values()].find((node) => node.typeKey === SystemTypeId.text)!
      assert.include(computeDrawn(model, defaultFilters, view(10, { focus: text.id })).nodes, text.id)
      // The built-in type shows as "Text".
      assert.strictEqual(typeName(model, text.id), "Text")
      // A trashed object and its edges are gone.
      const victim = ids.get(world.planted.dauren)!
      yield* Objects.trash({ id: victim })
      const after = build(yield* LakeStore.LakeStore).model
      assert.isFalse(after.nodes.has(victim))
      assert.isFalse(after.edges.some((edge) => edge.source === victim || edge.target === victim))
    })), 400_000)

  it.live("a pair renamed so that the ' of' rule fails is still oriented by its expected type", () =>
    inMemory(Effect.gen(function*() {
      const world = inventedWorld({ nodes: 30, seed: 1 })
      const { ids, model: before } = yield* written({ ...world, stages: world.stages.map((ops) => ops.filter((op) => op.op !== "value" || !("holder" in op) || !op.holder.startsWith("o:assertion"))).map((ops) => ops.filter((op) => op.op !== "object" || !op.key.startsWith("o:assertion"))) })
      const count = before.edges.filter((edge) => linkName(before, edge) === "Member of").length
      assert.isAbove(count, 0)
      yield* Objects.rename({ id: ids.get("p:member")!, name: "Belongs" })
      yield* Objects.rename({ id: ids.get("p:member~")!, name: "Holds" })
      const store = yield* LakeStore.LakeStore
      const after = build(store).model
      const edges = after.edges.filter((edge) => linkName(after, edge) === "Belongs")
      assert.strictEqual(edges.length, count)
      for (const edge of edges) assert.deepStrictEqual([typeName(after, edge.source), typeName(after, edge.target)], ["Person", "Organization"])
    })), 200_000)
})

describe("AC-4 assertions give dates, states and History", () => {
  it.live("intervals, contradicted and ended edges, History, and a world without the Assertion type", () =>
    inMemory(Effect.gen(function*() {
      const world = inventedWorld({ nodes: 60, seed: 1 })
      const { ids, model } = yield* written(world)
      const id = (key: string) => ids.get(key)!
      const p = world.planted
      // The edge with one open and one closed Valid to is open at `to`, from the earliest Valid from.
      const [openClosed] = between(model, id(p.openClosedPerson), id(p.openClosedOrg))
      assert.isDefined(openClosed)
      assert.deepStrictEqual(openClosed!.interval, { from: "2026-02-02", to: null })
      // Every other relation-backed edge with its single assertion has that assertion's interval.
      const withPlant = new Set([p.openClosedPerson])
      for (const meta of world.assertions) {
        if (meta.status !== "current" || meta.what === "" || withPlant.has(meta.subject)) continue
        const edge = model.edges.find((e) => e.relationBacked && (e.source === id(meta.subject) || e.target === id(meta.subject)) && meta.value === model.nodes.get(e.source === id(meta.subject) ? e.target : e.source)!.label && linkName(model, e) === meta.what)
        if (edge === undefined) continue
        assert.isNotNull(edge.interval)
      }
      // A contradicted State: a relation-backed and an assertion-only contradicted edge.
      const task = id(p.contradictedStateTask)
      const stateEdges = model.edges.filter((edge) => linkName(model, edge) === "State" && edge.source === task)
      assert.sameMembers(stateEdges.map((edge) => `${edge.relationBacked}:${edge.state}`), ["true:contradicted", "false:contradicted"])
      const stateType = model.types.find((type) => type.name === "State")!
      const on: Filters = { ...defaultFilters, typeOverride: new Map([[stateType.key, true]]) }
      const shown = computeDrawn(model, on, view(), ).edges.filter((edge) => edge.source === task && linkName(model, edge) === "State")
      assert.strictEqual(shown.length, 2)
      // With "Show contradicted links" off the assertion-only one goes and the relation-backed one stays.
      const hushed = computeDrawn(model, { ...on, showContradicted: false }, view()).edges.filter((edge) => edge.source === task && linkName(model, edge) === "State")
      assert.deepStrictEqual(hushed.map((edge) => [edge.relationBacked, edge.state]), [[true, "contradicted"]])
      // The ended Member of is drawn only with "Show ended links".
      const ended = model.edges.filter((edge) => edge.state === "ended")
      assert.strictEqual(ended.length, 1)
      assert.isFalse(computeDrawn(model, defaultFilters, view()).edges.some((edge) => edge.id === ended[0]!.id))
      assert.isTrue(computeDrawn(model, { ...defaultFilters, showEnded: true }, view()).edges.some((edge) => edge.id === ended[0]!.id))
      // The future assertion, the membership and the withdrawn one draw nothing, and are in History.
      for (const key of [p.futurePerson, p.membershipPerson, p.withdrawnPerson]) {
        const rows = model.history.get(id(key))!
        assert.isAbove(rows.length, 0)
        assert.isFalse(model.edges.some((edge) => edge.state !== "current" && (edge.source === id(key) || edge.target === id(key))))
      }
      assert.isTrue(model.history.get(id(p.membershipPerson))!.some((row) => row.what === "type: Person"))
      assert.isTrue(model.history.get(id(p.withdrawnPerson))!.some((row) => row.withdrawn && row.status === "withdrawn"))
      const future = model.history.get(id(p.futurePerson))!.find((row) => row.validFrom === "2027-01-01")
      assert.isDefined(future)
      assert.isFalse(model.edges.some((edge) => edge.source === id(p.futurePerson) && edge.interval?.from === "2027-01-01"))
      // The contradicted Due date and Date show the projected value, in dispute, with both claims in History.
      for (const [key, what] of [[p.contradictedDueTask, "Due date"], [p.contradictedMeeting, "Date"]] as const) {
        const node = model.nodes.get(id(key))!
        assert.isTrue(node.inDispute)
        assert.strictEqual(node.dates.length, 1)
        const claims = model.history.get(id(key))!.filter((row) => row.what === what)
        assert.strictEqual(claims.length, 2)
        assert.deepStrictEqual(claims.map((row) => row.status), ["contradicted", "contradicted"])
      }
      // Dauren's History matches the world: values, intervals, statuses, newest first.
      const rows = model.history.get(id(p.dauren))!
      const expected = world.assertions.filter((meta) => meta.subject === p.dauren)
      assert.strictEqual(rows.length, expected.length)
      assert.sameMembers(
        rows.map((row) => `${row.what}|${row.value}|${row.interval?.from ?? "…"}|${row.interval?.to ?? "…"}|${row.status}`),
        expected.map((meta) => `${meta.what}|${meta.value}|${meta.validFrom ?? "…"}|${meta.validTo ?? "…"}|${meta.status}`)
      )
      assert.isTrue(rows.some((row) => row.what === "Level" && row.value === "7"))
      assert.isTrue(rows.some((row) => row.what === "Joined"))
      assert.isTrue(rows.some((row) => row.what === "Role"))
      const froms = rows.map((row) => row.validFrom ?? "")
      assert.deepStrictEqual(froms, [...froms].sort().reverse())
    })), 200_000)

  it.live("Amendment 1: the hidden types are not read live, and the edges, dates and History are the same", () =>
    inMemory(Effect.gen(function*() {
      const world = inventedWorld({ nodes: 30, seed: 1 })
      const { ids, store, model: all } = yield* written(world)
      const read = store.run as Reader
      const hidden = new Set(["Assertion", "State", "Assertion status", "Time kind", "Date precision", "Reference rule", "System work", "kos-graph test lake"]
        .map((name) => ids.get(`t:${name === "System work" ? "systemwork" : name === "kos-graph test lake" ? "marker" : name === "Assertion" ? "assertion" : name}`)!))
      const reads: Array<string> = []
      const fieldReads: Array<string> = []
      const spy = ((query: { name?: string }, ...args: Array<unknown>) => {
        if (query === Queries.elementsOf) reads.push(String(args[0]))
        if (query === Queries.valuesOfPropertyOnAll) fieldReads.push(String(args[0]))
        return (read as (...all: Array<unknown>) => unknown)(query, ...args)
      }) as Reader
      const assertionReads = readAssertionSnapshot(read)
      const input = readModelInput(spy, {
        isOn: (key) => !hidden.has(key) && key !== SystemTypeId.text && key !== SystemTypeId.file && key !== SystemTypeId.folder,
        snapshot: read(Queries.elementsOf, SystemTypeId.thing),
        assertionReads,
        focus: undefined
      })
      // Step B: with the snapshot's reads given, none of the Assertion's field reads is live.
      const fieldIds = [...ids].filter(([key]) => key.startsWith("p:a.")).map(([, id]) => id)
      assert.isAbove(assertionReads.size, 0)
      assert.isAbove(fieldIds.length, 0)
      assert.isFalse(fieldReads.some((id) => fieldIds.includes(id)))
      assert.notInclude(reads, SystemTypeId.thing)
      assert.notInclude(reads, ids.get("t:assertion")!)
      assert.notInclude(reads, SystemTypeId.text)
      // Subtypes are not read twice: Project, Task and Meeting sit under Work, which is read.
      assert.strictEqual(new Set(reads).size, reads.length)
      assert.notInclude(reads, ids.get("t:task")!)
      const model = buildGraphModel(input)
      assert.strictEqual(model.nodes.size, all.nodes.size)
      assert.strictEqual(model.edges.length, all.edges.length)
      assert.deepStrictEqual(model.edges.map((edge) => [edge.id, edge.state, edge.interval]), all.edges.map((edge) => [edge.id, edge.state, edge.interval]))
      assert.deepStrictEqual([...model.history.keys()].sort(), [...all.history.keys()].sort())
      for (const node of all.nodes.values()) assert.deepStrictEqual(model.nodes.get(node.id)!.dates, node.dates)
    })), 200_000)

  it.live("a world without the Assertion type gives the same relation-backed edges, without dates", () =>
    inMemory(Effect.gen(function*() {
      const world = inventedWorld({ nodes: 30, seed: 1 })
      const without: World = {
        ...world,
        stages: world.stages.map((ops) =>
          ops.filter((op) =>
            op.op === "type" ? op.key !== "t:assertion"
              : op.op === "property" ? !op.key.startsWith("p:a.")
              : op.op === "object" ? !op.key.startsWith("o:assertion")
              : !op.holder.startsWith("o:assertion")
          )
        )
      }
      const { model } = yield* written(without)
      assert.isFalse(model.hasAssertions)
      assert.strictEqual(model.edges.length, model.relationEdges)
      for (const edge of model.edges) assert.isNull(edge.interval)
      assert.strictEqual(model.history.size, 0)
      const byLink: Record<string, number> = {}
      for (const edge of model.edges) byLink[linkName(model, edge)] = (byLink[linkName(model, edge)] ?? 0) + 1
      assert.deepStrictEqual(byLink, world.expected.relationEdgesByLink)
    })), 200_000)
})

describe("the fix round: trashed Assertions, types under #text, snapshot reads", () => {
  it.live("a trashed Assertion leaves History, the edge's support and the assertion-only edges, with the snapshot's reads or live", () =>
    inMemory(Effect.gen(function*() {
      const world = inventedWorld({ nodes: 60, seed: 1 })
      const { ids, store } = yield* written(world)
      const p = world.planted
      const claimsOf = (subject: string, what: string) => world.assertions.filter((meta) => meta.subject === subject && meta.what === what)
      const due = claimsOf(p.contradictedDueTask, "Due date")
      assert.strictEqual(due.length, 2)
      yield* Objects.trash({ id: ids.get(due[1]!.key)! })
      const states = claimsOf(p.contradictedStateTask, "State")
      assert.isAbove(states.length, 0)
      for (const meta of states) yield* Objects.trash({ id: ids.get(meta.key)! })
      const read = store.run as Reader
      const snapshot = read(Queries.elementsOf, SystemTypeId.thing)
      for (const reads of [readAssertionSnapshot(read), undefined]) {
        const model = buildGraphModel(readModelInput(read, { isOn: () => true, snapshot, assertionReads: reads, focus: undefined }))
        const rows = model.history.get(ids.get(p.contradictedDueTask)!)!.filter((row) => row.what === "Due date")
        assert.strictEqual(rows.length, 1)
        const task = ids.get(p.contradictedStateTask)!
        const assertionOnly = model.edges.filter((edge) => !edge.relationBacked && edge.source === task && model.linkTypes.find((link) => link.key === edge.linkType)!.name === "State")
        assert.strictEqual(assertionOnly.length, 0)
      }
    })), 200_000)

  it("a type under #text is hidden by default, as are its subtypes, the built-ins and the system names", () => {
    const types = [
      { id: "t:note", name: "Note", supertypeId: SystemTypeId.text },
      { id: "t:memo", name: "Memo", supertypeId: "t:note" },
      { id: "t:person", name: "Person", supertypeId: null },
      { id: "t:work", name: "Work", supertypeId: null },
      { id: "t:task", name: "Task", supertypeId: "t:work" },
      { id: "t:marker", name: "kos-graph separate test lake", supertypeId: SystemTypeId.thing },
      { id: "t:assertion", name: "Assertion", supertypeId: null }
    ] as unknown as ReadonlyArray<TypeRow>
    for (const id of ["t:note", "t:memo", "t:assertion", "t:marker", SystemTypeId.text, SystemTypeId.file, SystemTypeId.folder]) assert.isTrue(hiddenByDefault(id, types), id)
    for (const id of ["t:person", "t:work", "t:task"]) assert.isFalse(hiddenByDefault(id, types), id)
    // The model marks the nodes of those types as system, so they are one group in the filter.
    const object = (id: string, typeId: string) => ({ id, name: id, typeIds: [typeId], text: null, trashed: false }) as never
    const input: ModelInput = {
      individuals: [object("a", "t:memo"), object("b", "t:person")], thingTypes: types, properties: [], expected: new Map(),
      relationReads: new Map(), dateReads: new Map(), assertion: undefined, relationProperties: [], alive: new Set(["a", "b"])
    }
    const model = buildGraphModel(input)
    assert.isTrue(model.nodes.get("a")!.system)
    assert.isFalse(model.nodes.get("b")!.system)
  })

  it("a person's own field on every thing does not stand in for the Assertion's field of the same name", () => {
    const own = ASSERTION_FIELDS.map((name) => ({ id: `own:${name}`, name }))
    // The fields of the types above come first, as `Queries.fieldsOf` gives them.
    const fields = [{ id: "person:Subject", name: "Subject" }, { id: "person:Date", name: "Date" }, ...own]
    const expected = new Map([["person:Date", [SystemTypeId.date]], ["own:Date", [SystemTypeId.date]]])
    const plan = planReads([], fields, expected, own.map((field) => field.id), fields, "t:assertion")
    assert.strictEqual(plan.assertionType, "t:assertion")
    assert.strictEqual(plan.assertionFields.get("Subject"), "own:Subject")
    assert.isTrue([...plan.assertionFields.values()].every((id) => id.startsWith("own:")))
    // The person's two fields are shown as any other link and date of theirs.
    assert.deepStrictEqual(plan.relationProperties, ["person:Subject"])
    assert.deepStrictEqual(plan.dateProperties, ["person:Date"])
  })

  it("on an older store with ten own fields and no own date fields, a person's own date and link of those names stay theirs", () => {
    const own = ASSERTION_FIELDS.map((name) => ({ id: `own:${name}`, name }))
    const person = [{ id: "person:Reference date", name: "Reference date" }, { id: "person:Reference rule", name: "Reference rule" }]
    const fields = [...person, ...own]
    const expected = new Map([["person:Reference date", [SystemTypeId.date]], ["person:Reference rule", [SystemTypeId.thing]]])
    const plan = planReads([], fields, expected, own.map((field) => field.id), fields, "t:assertion")
    assert.isFalse(plan.assertionFields.has("Reference date"))
    assert.isFalse(plan.assertionFields.has("Reference rule"))
    assert.strictEqual(plan.assertionFields.size, ASSERTION_FIELDS.length)
    assert.deepStrictEqual(plan.dateProperties, ["person:Reference date"])
    assert.deepStrictEqual(plan.relationProperties, ["person:Reference rule"])
  })

  it("given snapshot reads, a missing field read is empty and never read live (and with none given, all ten are live)", () => {
    const fields = ASSERTION_FIELDS.map((name) => ({ id: `f:${name}`, name }))
    const run = (assertionReads: Parameters<typeof readModelInput>[1]["assertionReads"]) => {
      const reads: Array<string> = []
      const read = ((query: unknown, ...args: Array<unknown>) => {
        if (query === Queries.thingTypes) return [{ id: "t:assertion", name: "Assertion", supertypeId: null }]
        if (query === Queries.fieldsOf) return fields
        if (query === Queries.valuesOfPropertyOnAll) reads.push(String(args[0]))
        return []
      }) as unknown as Reader
      readModelInput(read, { isOn: () => false, snapshot: [], assertionReads, focus: undefined })
      return reads.filter((id) => id.startsWith("f:"))
    }
    assert.strictEqual(run(undefined).length, ASSERTION_FIELDS.length)
    assert.strictEqual(run(new Map()).length, 0)
  })

  it.live("the focus is read with Queries.individual: a typed object is found, a trashed one is not", () =>
    inMemory(Effect.gen(function*() {
      const world = inventedWorld({ nodes: 30, seed: 1 })
      const { ids, store } = yield* written(world)
      const read = store.run as Reader
      const person = ids.get(world.planted.dauren)!
      const found = readFocus(read, person)
      assert.isDefined(found)
      assert.isFalse(found!.typeIds.includes(SystemTypeId.thing))
      yield* Objects.trash({ id: person })
      assert.isUndefined(readFocus(read, person))
    })), 100_000)
})
