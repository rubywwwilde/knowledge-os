// SPEC-330, point 1: where the year of a day comes from. The rules are pure and decided once here; the query reads what an Assertion
// stored of its date. Every text is invented.
import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import { basisWords, type DateAssertion, dayBasis, dayWords, fieldText, noTimeInSentence, rangeWords, ruleCode, valueWords, yearWords } from "./DateBasis.ts"
import { LakeStore } from "./LakeStore.ts"
import { Objects, Properties, Types, Values } from "./operations/index.ts"
import * as Queries from "./queries/index.ts"
import { SystemTypeId } from "./SystemObjects.ts"
import { inMemory } from "./testing.ts"

const WEAK_WORDS = "from the file's last-change date, which is a weak guide"
const base: DateAssertion = {
  assertionId: "a1", propertyId: "p1", day: "2027-02-15", status: "current", timeKind: "holds at", validFrom: "2026-05-14", validTo: "2026-05-14",
  written: "до 15 февраля", referenceDate: "2026-05-14", rule: "modified time (weak)", quote: "Сдать отчёт до 15 февраля.", 
}

describe("DateBasis", () => {
  it("turns the stored name of a rule into its code, and keeps the words of the code", () => {
    assert.strictEqual(ruleCode("modified time (weak)"), "modified_time_weak")
    assert.strictEqual(ruleCode("document date"), "document_date")
    assert.strictEqual(basisWords("modified_time_weak"), "from the file's last-change date, which is a weak guide")
    assert.strictEqual(yearWords({ written: "до 15 февраля", year: 2027, basis: "modified_time_weak" }),
      "до 15 февраля · year 2027 inferred from the file's last-change date, which is a weak guide")
  })

  it("says nothing of a computed year when the year is a digit run of the date as written", () => {
    assert.strictEqual(valueWords({ ...base, written: "15 февраля 2027" }), "15 февраля 2027")
    assert.strictEqual(valueWords({ ...base, written: "15.02.2027" }), "15.02.2027")
  })

  it("says that the year is inferred, and from what, when no digit run of the writing is the year", () => {
    assert.strictEqual(valueWords(base), "до 15 февраля · year 2027 inferred from the file's last-change date, which is a weak guide")
    assert.strictEqual(valueWords({ ...base, written: "15.02.27" }),
      "15.02.27 · year 2027 inferred from the file's last-change date, which is a weak guide")
  })

  it("reads a sentence that gives no time as: holds at, and Valid from equal to Reference date", () => {
    assert.isTrue(noTimeInSentence(base))
    assert.isFalse(noTimeInSentence({ ...base, timeKind: "ends" }))
    assert.isFalse(noTimeInSentence({ ...base, validFrom: "2026-05-15" }))
    assert.isFalse(noTimeInSentence({ ...base, referenceDate: undefined }))
  })

  it("gives the range of a sentence without time only where it comes from; the writing stays with the value", () => {
    assert.strictEqual(rangeWords(base), "from the file's last-change date, which is a weak guide")
    assert.notInclude(rangeWords(base)!, "до 15")
  })

  it("gives the writing to the range in every other row, and to the value only the quote and a year that may be inferred", () => {
    const ends = { ...base, timeKind: "ends", validFrom: undefined, validTo: "2027-02-15" }
    assert.strictEqual(rangeWords(ends), "до 15 февраля · year 2027 inferred from the file's last-change date, which is a weak guide")
    assert.strictEqual(valueWords(ends), "“Сдать отчёт до 15 февраля.” · year 2027 may be inferred")
    assert.strictEqual(rangeWords({ ...ends, written: "до 15 февраля 2027" }), "до 15 февраля 2027")
  })


  it("tests the year of each day of a range and names each one that no digit run states (D1)", () => {
    const span = { ...base, timeKind: "starts and ends", validFrom: "2026-12-10", validTo: "2027-02-15", referenceDate: "2026-12-01" }
    assert.strictEqual(rangeWords({ ...span, written: "с 10 декабря 2026 до 15 февраля" }), `с 10 декабря 2026 до 15 февраля · year 2027 inferred ${WEAK_WORDS}`)
    assert.strictEqual(rangeWords({ ...span, written: "с 10 декабря до 15 февраля" }), `с 10 декабря до 15 февраля · years 2026 and 2027 inferred ${WEAK_WORDS}`)
    assert.strictEqual(rangeWords({ ...span, written: "10 декабря 2026, 15 февраля 2027" }), "10 декабря 2026, 15 февраля 2027")
  })

  it("leaves the writing out of get_object when it belongs to the range (D2)", () => {
    const ends = { ...base, timeKind: "ends", validFrom: undefined }
    assert.deepStrictEqual(dayBasis([ends], "p1", "2027-02-15"), [{ rule: "modified_time_weak", yearComputed: "unknown" }])
  })

  it("says only that the year is computed when the rule is none or absent, never inferred from none (D3)", () => {
    for (const rule of ["none", undefined]) {
      assert.strictEqual(valueWords({ ...base, rule }), "до 15 февраля · year 2027 computed")
      assert.isUndefined(rangeWords({ ...base, rule }))
    }
  })

  it("reads a stored text as its words, else its name, in one place (D4)", () => {
    assert.strictEqual(fieldText({ name: "", text: "words" }), "words")
    assert.strictEqual(fieldText({ name: "named", text: null }), "named")
    assert.isUndefined(fieldText({ name: "", text: null }))
    assert.isUndefined(fieldText(undefined))
  })

  it("has nothing to say of an assertion that stored none of the four fields", () => {
    const old = { ...base, written: undefined, referenceDate: undefined, rule: undefined, quote: undefined }
    assert.isUndefined(valueWords(old))
    assert.isUndefined(rangeWords(old))
    assert.deepStrictEqual(dayWords([old], "p1", "2027-02-15"), [])
  })

  it("takes the words of the assertions of this property and this day that are not withdrawn, each once", () => {
    const other = { ...base, assertionId: "a2", written: "15 февраля 2027" }
    const all = [base, { ...base, assertionId: "a3" }, other, { ...base, assertionId: "a4", status: "withdrawn", written: "до 1 марта" },
      { ...base, assertionId: "a5", propertyId: "p2", written: "до 2 марта" }, { ...base, assertionId: "a6", day: "2027-03-01", written: "до 3 марта" }]
    assert.deepStrictEqual(dayWords(all, "p1", "2027-02-15"), [
      "до 15 февраля · year 2027 inferred from the file's last-change date, which is a weak guide", "15 февраля 2027"
    ])
    assert.deepStrictEqual(dayWords(all, "p1", "2028-01-01"), [])
  })

  it("gives get_object the writing, the rule and whether the year is computed, and nothing where no assertion supports the day", () => {
    assert.deepStrictEqual(dayBasis([base], "p1", "2027-02-15"), [{ written: "до 15 февраля", rule: "modified_time_weak", yearComputed: "yes" }])
    assert.deepStrictEqual(dayBasis([{ ...base, written: "15 февраля 2027" }], "p1", "2027-02-15"),
      [{ written: "15 февраля 2027", rule: "modified_time_weak", yearComputed: "no" }])
    assert.deepStrictEqual(dayBasis([{ ...base, timeKind: "ends", validFrom: undefined }], "p1", "2027-02-15"),
      [{ rule: "modified_time_weak", yearComputed: "unknown" }])
    assert.deepStrictEqual(dayBasis([base], "p1", "2030-01-01"), [])
    assert.deepStrictEqual(dayBasis([], "p1", "2027-02-15"), [])
  })

  it.live("assertionsAbout reads what an Assertion stored of its date, and is empty without the type or the fields", () =>
    inMemory(Effect.gen(function*() {
      const run = <A>(query: Queries.Query<[string], A>, id: string) => LakeStore.use((store) => Effect.sync(() => store.run(query, id)))
      const tasks = yield* Types.create({ name: "tasks" })
      const task = yield* Objects.create({ name: "Report", typeId: tasks.id })
      const { property: due } = yield* Properties.create({ id: tasks.id, name: "Due date", expectedTypeIds: [SystemTypeId.date] })
      assert.deepStrictEqual(yield* run(Queries.assertionsAbout, task.id), [])
      const assertions = yield* Types.create({ name: "Assertion" })
      const field = (name: string, kind?: string) =>
        Properties.create({ id: assertions.id, name, expectedTypeIds: kind === undefined ? [] : [kind] }).pipe(Effect.map((made) => made.property))
      const subject = yield* field("Subject")
      const relation = yield* field("Relation")
      const date = yield* field("Date", SystemTypeId.date)
      assert.deepStrictEqual(yield* run(Queries.assertionsAbout, task.id), [])
      const written = yield* field("Date as written", SystemTypeId.text)
      const refDate = yield* field("Reference date", SystemTypeId.date)
      const status = yield* field("Assertion status")
      const one = yield* Objects.create({ name: "assertion one", typeId: assertions.id })
      yield* Values.add({ id: one.id, propertyId: subject.id, value: { objectId: task.id } })
      yield* Values.add({ id: one.id, propertyId: relation.id, value: { objectId: due.id } })
      yield* Values.add({ id: one.id, propertyId: date.id, value: { date: "2027-02-15" } })
      yield* Values.add({ id: one.id, propertyId: written.id, value: { text: "до 15 февраля", formatId: SystemTypeId.plaintext } })
      yield* Values.add({ id: one.id, propertyId: refDate.id, value: { date: "2026-05-14" } })
      const withdrawn = yield* Objects.create({ name: "withdrawn" , typeId: SystemTypeId.thing })
      yield* Values.add({ id: one.id, propertyId: status.id, value: { objectId: withdrawn.id } })
      const found = yield* run(Queries.assertionsAbout, task.id)
      assert.lengthOf(found, 1)
      assert.include(found[0]!, { assertionId: one.id, propertyId: due.id, day: "2027-02-15", written: "до 15 февраля", referenceDate: "2026-05-14", status: "withdrawn" })
      assert.isUndefined(found[0]!.rule)
      assert.deepStrictEqual(yield* run(Queries.assertionsAbout, withdrawn.id), [])
      // What the object's page and the type's table say of a day: the words where an assertion made it, nothing for a day typed by hand.
      // This one was withdrawn above, so it says nothing; with its status taken away it is current and says what a lone writing can.
      assert.deepStrictEqual(dayWords(found, due.id, "2027-02-15"), [])
      const current = found.map((a) => ({ ...a, status: "current" }))
      assert.deepStrictEqual(dayWords(current, due.id, "2027-02-15"), ["year 2027 may be inferred"])
      assert.deepStrictEqual(dayWords(current, due.id, "2030-01-01"), [])
    })))
})
