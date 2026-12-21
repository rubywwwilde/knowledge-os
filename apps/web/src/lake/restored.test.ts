import { assert, describe, it } from "@effect/vitest"
import { isReplacedHistory, removeStoreCopy } from "./restored.ts"

const folder = (names: Array<string>) => ({
  removed: [] as Array<string>,
  async *entries(): AsyncIterable<[string, unknown]> { for (const name of [...names]) yield [name, {}] },
  async removeEntry(name: string) { this.removed.push(name) }
})

describe("loading restored history", () => {
  it("recognises the stop that a restore causes, and no other", () => {
    assert.isTrue(isReplacedHistory({ _tag: "UnexpectedError.BackendIdMismatch" }))
    assert.isFalse(isReplacedHistory({ _tag: "Other" }))
    assert.isFalse(isReplacedHistory(undefined))
  })

  it("removes only the entries of this workspace's store", async () => {
    const root = folder(["livestore-store-a@7", "livestore-store-b@7", "unrelated"])
    const names = await removeStoreCopy(root, "store-a")
    assert.deepStrictEqual(names, ["livestore-store-a@7"])
    assert.deepStrictEqual(root.removed, ["livestore-store-a@7"])
  })
})
