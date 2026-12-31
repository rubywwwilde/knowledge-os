// What the page says of a watched folder, state by state (docs/model.md, "Folder watch").
import { assert, describe, it } from "@effect/vitest"
import { modifiedTime } from "./files.ts"
import { type FolderReport, folderWords, isTroubled, readFolders } from "./folderStateWords.ts"

const at = "2026-12-28T11:02:00.000Z"
const folder = (more: Partial<FolderReport>): FolderReport => ({
  folderId: "f", path: "/invented/Notes", state: "watching", code: null, reason: null, slow: null, file: null, looking: false,
  lastPass: { at, files: 25 }, waitingCount: 0, notRead: [], notReadCount: 0, leftOutCount: 0, ...more
})
const said = (more: Partial<FolderReport>) => folderWords(folder(more), "Notes")

describe("What the page says of a watched folder", () => {
  it("reads the server's answer, and nothing else", () => {
    assert.deepStrictEqual(readFolders({ folders: [folder({})] }), [folder({})])
    assert.isUndefined(readFolders("<!doctype html>"))
    assert.isUndefined(readFolders({ folders: [{ folderId: "f" }] }))
  })

  it("names what could not be read and what is left out, and says when it is tried again", () => {
    assert.deepStrictEqual(said({
      state: "partly", notReadCount: 15, leftOutCount: 1,
      notRead: [
        { path: "private", kind: "folder", reason: "The server isn't allowed to read it." },
        { path: "a.md", kind: "refused", reason: "The library doesn't take its name." },
        { path: "link.md", kind: "left_out", reason: "The app doesn't follow links." }
      ]
    }), {
      before: "15 files or folders in “Notes” could not be read. What the library has of them stays as it was.",
      entries: [
        { path: "private", words: " (folder, with everything in it): The server isn't allowed to read it." },
        { path: "a.md", words: ": The library doesn't take its name. Rename it in its folder." },
        { path: "link.md", words: ": Left out: the app doesn't follow links." }
      ],
      more: "… and 13 more.",
      after: "The app tries again by itself, within about 10 minutes.",
      canLook: true
    })
  })

  it("tells a fault of the app's own storage with the file and the last good reading, when they are known", () => {
    const full = { state: "failing", code: "no_room", reason: "There is no room left." } as const
    assert.strictEqual(
      said({ ...full, file: { path: "scans/contract.pdf", size: 3_100_000_000 } }).before,
      "New and changed files from “Notes” may be missing here. There is no room left. The app was copying scans/contract.pdf (3.1 GB) then. " +
        `It tries again every minute. Last read in full ${modifiedTime(at)}.`
    )
    assert.strictEqual(
      said({ ...full, lastPass: null }).before,
      "New and changed files from “Notes” may be missing here. There is no room left. It tries again every minute."
    )
    // The reading before it wasn't in full.
    for (const left of [{ notReadCount: 1 }, { waitingCount: 1 }]) assert.include(said({ ...full, ...left }).before, `Last read ${modifiedTime(at)}.`)
    // Nothing but a new start helps: no button, and no word of another try.
    for (const code of ["storage_changed", "library_stopped"]) {
      const words = said({ ...full, code })
      assert.isFalse(words.canLook)
      assert.notInclude(words.before, "tries again")
    }
  })

  it("counts apart the files that a later reading takes in", () => {
    const read = `Last read ${modifiedTime(at)} · 3 files`
    const three = { lastPass: { at, files: 3 } }
    assert.strictEqual(said({ ...three, waitingCount: 2 }).before, `${read}. 2 more are taken in once nothing has written to them for a few seconds.`)
    assert.strictEqual(said({ ...three, waitingCount: 1 }).before, `${read}. 1 more is taken in once nothing has written to it for a few seconds.`)
    assert.strictEqual(
      said({ ...three, waitingCount: 1, state: "partly", notReadCount: 1 }).after,
      "1 more is taken in once nothing has written to it for a few seconds. The app tries again by itself, within about 10 minutes."
    )
  })

  it("says that a reading is under way after a fault, and what makes it take long", () => {
    const slow = "Reading it takes long."
    const during = { looking: true, slow }
    assert.strictEqual(
      said({ ...during, state: "away", code: "not_there" }).before,
      "“Notes” isn't at its place. Connect its disk. If you moved the folder, add its new place and, if the app asks, choose Same folder. " +
        "Its files here stay as they are. The app is looking for it again now. Reading it takes long."
    )
    assert.strictEqual(
      said({ ...during, state: "failing", code: "no_room", reason: "There is no room left.", lastPass: null }).before,
      "New and changed files from “Notes” may be missing here. There is no room left. It is being read again now. Reading it takes long."
    )
    assert.strictEqual(said({ ...during, state: "partly", notReadCount: 1 }).after, "It is being read again now. Reading it takes long.")
    // Once the reading has got past the fault. The first reading since the start of the app has none before it.
    assert.strictEqual(said({ ...during, state: "reading" }).before, "“Notes” is being read again. Reading it takes long.")
    assert.isFalse(isTroubled(folder({ ...during, state: "reading" })))
  })

  it("offers a look only where one can help, and raises no alarm for a folder that is read", () => {
    assert.deepStrictEqual(
      (["stopped", "waiting", "away", "failing", "partly", "reading", "watching"] as const).map((state) =>
        [state, said({ state }).canLook, isTroubled(folder({ state }))]),
      [["stopped", true, true], ["waiting", false, true], ["away", true, true], ["failing", true, true], ["partly", true, true],
        ["reading", false, false], ["watching", false, false]]
    )
    // Without the server's list there is no path to ask for.
    assert.isFalse(said({ state: "stopped", path: null }).canLook)
    assert.strictEqual(said({ slow: "Reading it takes long." }).before, `Last read ${modifiedTime(at)} · 25 files · Reading it takes long.`)
    assert.strictEqual(
      said({ state: "reading", lastPass: null, slow: "Reading it takes long." }).before,
      "“Notes” is being read for the first time since the app started. Reading it takes long."
    )
  })
})
