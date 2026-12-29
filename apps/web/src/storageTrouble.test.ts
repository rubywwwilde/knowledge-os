import { assert, describe, it } from "@effect/vitest"
import { readStorage, storageLines } from "./storageTrouble.ts"

const said = (...troubles: ReadonlyArray<object>) =>
  storageLines(readStorage({ restart: null, troubles: troubles.map((trouble) => ({ disk: "Invented", freeBytes: null, ...trouble })) }))

describe("What the page says while the library cannot be written", () => {
  it("names the disk, what is on it and what to do", () => {
    assert.deepStrictEqual(said({ role: "originals", reason: "missing" }), [
      "The disk “Invented” with your original files is not connected. Connect it, and the app goes on by itself.",
      "New files wait until then."
    ])
    assert.deepStrictEqual(said({ role: "data", reason: "full", freeBytes: 12_345_678, disk: null }), [
      "The disk with the app's data is full: 12 MB free. Make room on it, and the app goes on by itself.",
      "New files wait until then."
    ])
    assert.include(said({ role: "originals", reason: "another" })[0], "The app writes nothing there.")
    assert.include(said({ role: "data", reason: "older" })[0], "An older copy of the library is in the place of the disk “Invented” with the app's data.")
    assert.include(said({ role: "data", reason: "closed", disk: null })[0], "not allowed to write to the folder with the app's data")
  })
  it("says it once for one disk with both", () => {
    const lines = said({ role: "data", reason: "missing" }, { role: "originals", reason: "missing" })
    assert.strictEqual(lines.length, 2)
    assert.include(lines[0], "with the app's data and your original files is not connected")
    assert.strictEqual(said({ role: "data", reason: "missing", disk: null }, { role: "originals", reason: "missing", disk: null }).length, 3)
  })
  it("says nothing when all is well, and nothing of an answer that is another's", () => {
    assert.deepStrictEqual(said(), [])
    assert.deepStrictEqual(storageLines(readStorage({ message: "The app is being updated." })), [])
    assert.deepStrictEqual(storageLines(readStorage(undefined)), [])
  })
  it("says that the app starts again, or that a person must start it", () => {
    assert.include(storageLines({ troubles: [], restart: "by_itself" })[0], "starting again by itself")
    assert.include(storageLines({ troubles: [], restart: "needed" })[0], "Start the app again")
  })
})
