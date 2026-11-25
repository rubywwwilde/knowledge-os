// The tab's blank document stays as it was made: every part of it is frozen, so no code in the
// page can change it and leave the page and LiveStore's worker with two different defaults.
import { assert, describe, it } from "@effect/vitest"
import { emptyTab, tabs } from "./tables.ts"

const unfrozenParts = (value: unknown, path: string): Array<string> => {
  if (typeof value !== "object" || value === null) return []
  return [
    ...(Object.isFrozen(value) ? [] : [path]),
    ...Object.entries(value).flatMap(([key, part]) => unfrozenParts(part, `${path}.${key}`))
  ]
}

describe("emptyTab", () => {
  it("is frozen in every part", () => {
    assert.deepStrictEqual(unfrozenParts(emptyTab, "emptyTab"), [])
  })

  it("is the default LiveStore writes into the tab's document", () => {
    assert.strictEqual(tabs.default.value, emptyTab)
  })
})
