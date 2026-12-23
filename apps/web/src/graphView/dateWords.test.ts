// SPEC-330, point 1: the graph's page says where the year of a day comes from, for a day under a node's name and for the value and the range
// of each History row. A small Lake with invented tasks and the assertions the graph module would write for them.
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Objects, Properties, Types, Values } from "@knowledge-os/lake/operations"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { inMemory } from "@knowledge-os/lake/testing"
import { Effect } from "effect"
import { buildGraphModel, readModelInput, type Reader } from "./model.ts"

const TEN = ["Subject", "Relation", "Object", "Number", "Date", "Text", "Valid from", "Valid to", "Time kind", "Assertion status"]
const FOUR = ["Date as written", "Reference date", "Reference rule", "Quote"]
const KINDS: Record<string, string | undefined> = {
  Number: SystemTypeId.number, Date: SystemTypeId.date, Text: SystemTypeId.text, "Valid from": SystemTypeId.date, "Valid to": SystemTypeId.date,
  "Date as written": SystemTypeId.text, "Reference date": SystemTypeId.date, Quote: SystemTypeId.text
}
const plain = SystemTypeId.plaintext

interface Row {
  readonly task: string
  readonly day: string
  readonly written: string
  readonly kind: string
  readonly from?: string
  readonly to?: string
  readonly status?: string
  readonly rule?: string
}

// The graph of two tasks and the assertions behind some of their days; `withFour` is false for a store of an older run.
const lake = (rows: ReadonlyArray<Row>, extraDays: ReadonlyArray<[string, string]>, withFour: boolean) =>
  Effect.gen(function*() {
    const store = yield* LakeStore.LakeStore
    const tasks = yield* Types.create({ name: "Task" })
    const { property: due } = yield* Properties.create({ id: tasks.id, name: "Due date", expectedTypeIds: [SystemTypeId.date] })
    const assertionType = yield* Types.create({ name: "Assertion" })
    const fields = new Map<string, string>()
    for (const name of withFour ? [...TEN, ...FOUR] : TEN) {
      const made = yield* Properties.create({ id: assertionType.id, name, expectedTypeIds: KINDS[name] === undefined ? [] : [KINDS[name]!] })
      fields.set(name, made.property.id)
    }
    const members = new Map<string, string>()
    const member = (name: string) =>
      Effect.gen(function*() {
        if (!members.has(name)) members.set(name, (yield* Objects.create({ name, typeId: SystemTypeId.thing })).id)
        return members.get(name)!
      })
    const created = new Map<string, string>()
    const task = (name: string) =>
      Effect.gen(function*() {
        if (!created.has(name)) created.set(name, (yield* Objects.create({ name, typeId: tasks.id })).id)
        return created.get(name)!
      })
    for (const [name, day] of extraDays) yield* Values.add({ id: yield* task(name), propertyId: due.id, value: { date: day } })
    let n = 0
    for (const row of rows) {
      const id = yield* task(row.task)
      yield* Values.add({ id, propertyId: due.id, value: { date: row.day } })
      const a = (yield* Objects.create({ name: `assertion ${++n}`, typeId: assertionType.id })).id
      const put = (name: string, value: Parameters<typeof Values.add>[0]["value"]) =>
        fields.has(name) ? Values.add({ id: a, propertyId: fields.get(name)!, value }) : Effect.void
      yield* put("Subject", { objectId: id })
      yield* put("Relation", { objectId: due.id })
      yield* put("Date", { date: row.day })
      if (row.from !== undefined) yield* put("Valid from", { date: row.from })
      if (row.to !== undefined) yield* put("Valid to", { date: row.to })
      yield* put("Time kind", { objectId: yield* member(row.kind) })
      yield* put("Assertion status", { objectId: yield* member(row.status ?? "current") })
      yield* put("Date as written", { text: row.written, formatId: plain })
      yield* put("Reference date", { date: "2026-05-14" })
      yield* put("Reference rule", { objectId: yield* member(row.rule ?? "modified time (weak)") })
      yield* put("Quote", { text: `Invented quote ${n}.`, formatId: plain })
    }
    const read = store.run as Reader
    const model = buildGraphModel(readModelInput(read, { isOn: () => true, snapshot: read(Queries.elementsOf, SystemTypeId.thing), focus: undefined }))
    return { model, id: (name: string) => created.get(name)! }
  })

const WEAK = "from the file's last-change date, which is a weak guide"
const rows: ReadonlyArray<Row> = [
  { task: "Report", day: "2027-02-15", written: "до 15 февраля", kind: "holds at", from: "2026-05-14", to: "2026-05-14" },
  { task: "Budget", day: "2027-03-01", written: "1 марта 2027", kind: "holds at", from: "2026-05-14", to: "2026-05-14" },
  { task: "Plan", day: "2027-04-01", written: "до 1 апреля", kind: "ends", to: "2027-04-01" },
  { task: "Old", day: "2027-05-01", written: "до 1 мая", kind: "ends", to: "2027-05-01", status: "withdrawn" }
]

describe("a day from the graph, on the graph's page", () => {
  it.live("says what is written and that the year is inferred, and from what, when the year is not written", () =>
    inMemory(Effect.gen(function*() {
      const { model, id } = yield* lake(rows, [], true)
      assert.deepStrictEqual(model.nodes.get(id("Report"))!.dateWords, { "2027-02-15": [`до 15 февраля · year 2027 inferred ${WEAK}`] })
      assert.deepStrictEqual(model.nodes.get(id("Report"))!.dates, ["2027-02-15"])
    })))

  it.live("says no word of a computed year when the year is written", () =>
    inMemory(Effect.gen(function*() {
      const { model, id } = yield* lake(rows, [], true)
      assert.deepStrictEqual(model.nodes.get(id("Budget"))!.dateWords, { "2027-03-01": ["1 марта 2027"] })
    })))

  it.live("leaves a day that no assertion made, or that only a withdrawn one made, as it is", () =>
    inMemory(Effect.gen(function*() {
      const { model, id } = yield* lake(rows, [["Typed", "2028-01-01"]], true)
      assert.deepStrictEqual(model.nodes.get(id("Typed"))!.dateWords, {})
      assert.deepStrictEqual(model.nodes.get(id("Typed"))!.dates, ["2028-01-01"])
      assert.deepStrictEqual(model.nodes.get(id("Old"))!.dateWords, {})
    })))

  it.live("gives a History row without time in the sentence the writing on its value and only the origin on its range", () =>
    inMemory(Effect.gen(function*() {
      const { model, id } = yield* lake(rows, [], true)
      const row = model.history.get(id("Report"))![0]!
      assert.strictEqual(row.value, "2027-02-15")
      assert.strictEqual(row.valueWords, `до 15 февраля · year 2027 inferred ${WEAK}`)
      assert.strictEqual(row.rangeWords, WEAK)
    })))

  it.live("gives the writing to the range of any other row, and to its date value the quote and a year that may be inferred", () =>
    inMemory(Effect.gen(function*() {
      const { model, id } = yield* lake(rows, [], true)
      const row = model.history.get(id("Plan"))![0]!
      assert.strictEqual(row.rangeWords, `до 1 апреля · year 2027 inferred ${WEAK}`)
      assert.strictEqual(row.valueWords, "“Invented quote 3.” · year 2027 may be inferred")
    })))

  it.live("keeps today's look for a store whose assertions have none of the four fields", () =>
    inMemory(Effect.gen(function*() {
      const { model, id } = yield* lake(rows, [], false)
      assert.deepStrictEqual(model.nodes.get(id("Report"))!.dateWords, {})
      const row = model.history.get(id("Report"))![0]!
      assert.isUndefined(row.valueWords)
      assert.isUndefined(row.rangeWords)
      assert.strictEqual(row.value, "2027-02-15")
    })))
})
