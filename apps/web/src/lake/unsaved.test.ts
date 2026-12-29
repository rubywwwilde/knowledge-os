// When the page says that a change made on it still isn't saved in this browser (unsaved.ts).
import { assert, describe, it } from "@effect/vitest"
import { EVERY, LONG, makeWatch } from "./unsaved.ts"

const turns = LONG / EVERY

describe("makeWatch", () => {
  it("says nothing before a change has waited long, then how many are not saved, and nothing once they are", () => {
    const { look } = makeWatch()
    for (let i = 0; i < turns; i++) assert.strictEqual(look(new Set(["a"])), 0)
    assert.strictEqual(look(new Set(["a", "b", "c"])), 3)
    assert.strictEqual(look(new Set(["a", "b"])), 2)
    assert.strictEqual(look(new Set()), 0)
    // The same change made again, or one that comes later, begins its own wait.
    assert.strictEqual(look(new Set(["a"])), 0)
  })

  it("says nothing of a person who types without pause while each change is saved in time", () => {
    const { look } = makeWatch()
    for (let i = 0; i < turns * 5; i++) assert.strictEqual(look(new Set([`${i}`, `${i + 1}`, `${i + 2}`])), 0)
  })

  it("goes on saying so while a later change has waited long too", () => {
    const { look } = makeWatch()
    for (let i = 0; i < turns; i++) look(new Set(i === 0 ? ["a"] : ["a", "b"]))
    assert.strictEqual(look(new Set(["a", "b"])), 2)
    // "a" is saved in the turn in which "b" has waited long.
    assert.strictEqual(look(new Set(["b"])), 1)
    assert.strictEqual(look(new Set()), 0)
  })
})
