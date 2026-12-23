// SPEC-330: the words beside a date value on an object's page and in a type's table (`ValueItem`, src/fields.tsx).
import { assert, describe, it } from "@effect/vitest"
import type { DateAssertion } from "@knowledge-os/lake/DateBasis"
import { dateNote } from "./dateNote.ts"

const made: DateAssertion = {
  assertionId: "a1", propertyId: "p1", day: "2027-02-15", status: "current", timeKind: "holds at", validFrom: "2026-05-14", validTo: "2026-05-14",
  written: "до 15 февраля", referenceDate: "2026-05-14", rule: "modified time (weak)", quote: "Invented quote."
}
const WORDS = "до 15 февраля · year 2027 inferred from the file's last-change date, which is a weak guide"

describe("the words beside a date value", () => {
  it("are the assertion's words on an object's page, and the whole text stands in the title", () => {
    assert.deepStrictEqual(dateNote([made], "p1", "2027-02-15", "sheet"), { text: WORDS, title: WORDS, clipped: false })
  })

  it("are cut by the width in a table cell, with the whole text in the title", () => {
    assert.deepStrictEqual(dateNote([made], "p1", "2027-02-15", "cell"), { text: WORDS, title: WORDS, clipped: true })
  })

  it("show each different reading once", () => {
    const note = dateNote([made, { ...made, assertionId: "a2" }, { ...made, assertionId: "a3", written: "15 февраля 2027" }], "p1", "2027-02-15", "sheet")
    assert.strictEqual(note?.text, `${WORDS} · 15 февраля 2027`)
  })

  it("are absent for a day that no assertion made, such as one a person typed or changed", () => {
    assert.isUndefined(dateNote([made], "p1", "2028-01-01", "sheet"))
    assert.isUndefined(dateNote([], "p1", "2027-02-15", "cell"))
    assert.isUndefined(dateNote([made], "p2", "2027-02-15", "sheet"))
  })
})
