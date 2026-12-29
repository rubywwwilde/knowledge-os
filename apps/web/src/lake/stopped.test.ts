// The text a stopped tab shows. It must not speak of changes made after the stop, as the page takes none, nor claim that all
// changes of the tab are kept.
import { assert, describe, it } from "@effect/vitest"
import type * as LakeStore from "@knowledge-os/lake/LakeStore"
import { anotherInstallation, confirmLoss, whyFailed, whyStopped, whyUnsent, whyWaiting } from "./stopped.ts"

// The store's stop reasons are tagged errors; the text reads only `_tag` and `message`.
const stopped = (fields: Record<string, unknown>) => fields as unknown as LakeStore.Stopped

// What the text says before anything else is asked of the person, when the page holds changes that this browser didn't save.
const ONE_NOT_SAVED = " The last change made on this page is not saved in this browser and is lost when you reload, so copy it first."
const THREE_NOT_SAVED = " The last 3 changes made on this page are not saved in this browser and are lost when you reload, so copy them first."

const REPLACED =
  "The server's history was replaced, so this browser stopped syncing. What it holds stays readable here but can't reach the server, and this page takes no more changes. Copy anything you need, then load the restored history. This replaces this installation's local copy after a restore."

describe("whyStopped", () => {
  it("says for a replaced history that what the tab holds can't reach the server and that it takes no more changes", () => {
    assert.strictEqual(whyStopped(stopped({ _tag: "BackendIdMismatch" }), 0), REPLACED)
    assert.strictEqual(whyStopped(stopped({ _tag: "UnexpectedError.BackendIdMismatch", message: "ids differ" }), 0), REPLACED)
  })

  // As they reached the page in Chrome: the sync server's refusal of a change the page sent (apps/server/src/SyncServer.ts,
  // `unreadable`), which has the tag of a replaced history and its own `received`, and a pull this browser couldn't save.
  const unreadablePull = stopped({ _tag: "UnknownError", message: "", cause: Object.assign(new Error("Missing key"), { name: "SchemaError" }) })
  it("says for a change of a newer version what happens to it, and nothing of a replaced history", () => {
    const newer =
      "This page stopped syncing: it met a change made in a newer version of the app, and this page's version can't read it. This page takes no more changes. Reload it when the newer version is running, and syncing goes on. Until then this browser keeps every change it holds."
    assert.strictEqual(whyStopped(stopped({ _tag: "BackendIdMismatchError", expected: "01a2", received: "event_unreadable", message: "" }), 0), newer)
    assert.strictEqual(whyStopped(unreadablePull, 0), newer)
    assert.strictEqual(whyStopped(stopped({ _tag: "BackendIdMismatchError", expected: "01a2", received: "01a1", message: "" }), 0), REPLACED)
  })

  it("says first how many changes of the page a reload loses, and doesn't say then that this browser keeps every change", () => {
    assert.strictEqual(
      whyStopped(unreadablePull, 3),
      `This page stopped syncing: it met a change made in a newer version of the app, and this page's version can't read it.${THREE_NOT_SAVED} This page takes no more changes. Reload it when the newer version is running, and syncing goes on. Until then this browser keeps every other change.`
    )
    for (const reason of [{ _tag: "BackendIdMismatch" }, { _tag: "UnknownError", cause: new Error("disk I/O error") }, { _tag: "Other" }]) {
      assert.include(whyStopped(stopped(reason), 1), ONE_NOT_SAVED)
      assert.notInclude(whyStopped(stopped(reason), 0), "not saved in this browser")
    }
  })

  // As it reached the page in Chrome when the browser gave the site no more room.
  it("says for a full disk to free space first, as a reload alone only stops again", () => {
    assert.strictEqual(
      whyStopped(stopped({ _tag: "UnknownError", message: "", cause: new Error("disk I/O error") }), 0),
      "This browser stopped saving the Knowledge Lake: the disk refused it, most likely because there is no room left (disk I/O error). This page takes no more changes. Free some space on this device, then reload it: until there is room, it stops again."
    )
    assert.include(whyStopped(stopped({ _tag: "UnknownError", message: "", cause: new Error("database or disk is full") }), 0), "Free some space on this device, then reload it")
  })

  // As it reaches the page: the error of a statement that SQLite failed in the leading tab (patches/@livestore__common@0.5.0.patch,
  // `maybeShutdownOnError`).
  it("knows a full disk inside the error that the leading tab sends", () => {
    const sent = { _tag: "MaterializeError", message: "", cause: { _tag: "SqliteError", message: "", code: 10, cause: new Error("disk I/O error") } }
    assert.include(whyStopped(stopped(sent), 0), "the disk refused it, most likely because there is no room left (disk I/O error)")
  })

  // As it reaches the page: LiveStore's refusal of a pull (patches/@livestore__common@0.5.0.patch, `makePullQueueSet`).
  it("says for a page that its browser can't bring up to date what a reload does, without the library's words", () => {
    const refused = stopped({ _tag: "UnknownError", message: "", cause: new Error("PULL_REFUSED reason=rebased cursor=e12 floor=e40 rebase=e31") })
    assert.strictEqual(
      whyStopped(refused, 3),
      `This page stopped syncing: this browser's copy went on without it, and the page can't catch up with it.${THREE_NOT_SAVED} This page takes no more changes. Reload it, and it shows everything this browser has.`
    )
    assert.notInclude(whyStopped(refused, 0), "not saved in this browser")
  })

  it("does not say that the changes are kept", () => {
    assert.notInclude(whyStopped(stopped({ _tag: "BackendIdMismatch" }), 0), "changes are kept")
  })

  it("says for any other stop that the page takes no more changes, with the message", () => {
    assert.strictEqual(
      whyStopped(stopped({ _tag: "Other", message: "lock lost" }), 0),
      "This browser stopped saving the Knowledge Lake (lock lost). This page takes no more changes. Reload it to go on."
    )
  })

  it("uses the first message down the chain of causes, then the tag, and no detail when there is neither", () => {
    assert.strictEqual(
      whyStopped(stopped({ _tag: "UnknownError", message: "", cause: new Error("lock lost") }), 0),
      "This browser stopped saving the Knowledge Lake (lock lost). This page takes no more changes. Reload it to go on."
    )
    assert.strictEqual(
      whyStopped(stopped({ _tag: "Other" }), 0),
      "This browser stopped saving the Knowledge Lake (Other). This page takes no more changes. Reload it to go on."
    )
    assert.strictEqual(
      whyStopped(stopped({}), 0),
      "This browser stopped saving the Knowledge Lake. This page takes no more changes. Reload it to go on."
    )
  })
})

// What it adds when this browser's copy holds changes the server never took: "Load restored history" deletes that copy.
describe("the changes a restored history would delete", () => {
  it("says how many there are at least, and that loading deletes them", () => {
    assert.strictEqual(
      whyUnsent({ unsent: 3, doubtful: false }),
      "At least 3 changes made in this browser never reached the server. Loading the restored history deletes them, so copy what you need first."
    )
    assert.strictEqual(
      whyUnsent({ unsent: 1, doubtful: false }),
      "At least 1 change made in this browser never reached the server. Loading the restored history deletes it, so copy what you need first."
    )
    assert.strictEqual(confirmLoss({ unsent: 3, doubtful: false }), "At least 3 changes that never reached the server will be deleted from this browser. This can't be undone.")
  })

  it("says so when it can't tell", () => {
    assert.include(whyUnsent({ unsent: 0, doubtful: true }), "can't tell whether every change made in this browser reached the server")
    assert.include(confirmLoss({ unsent: 0, doubtful: true }), "may be deleted from this browser")
  })

  // The restored history can still lack what the former server had taken, or what this copy doesn't show as unsent.
  it("claims no loss when nothing is unsent, and still says that this copy may be the only one", () => {
    assert.isUndefined(whyUnsent({ unsent: 0, doubtful: false }))
    assert.strictEqual(
      confirmLoss({ unsent: 0, doubtful: false }),
      "This deletes this browser's copy and loads the server's restored history. If that history lacks a change, this copy may be the only one that has it, so copy what you need first. This can't be undone."
    )
  })
})

describe("the page of an installation that the server no longer serves", () => {
  it("says that a reload opens the other one, and that this copy stays", () => {
    assert.include(anotherInstallation(3), THREE_NOT_SAVED)
    assert.strictEqual(
      anotherInstallation(0),
      "The app now serves another installation, so this page stopped syncing. This page takes no more changes. Reload to open the other one: this copy stays in this browser."
    )
  })
})

// The text a tab shows when the Lake didn't open. It is never empty: an empty one left the page
// blank (T-164).
describe("whyFailed", () => {
  // As LiveStore 0.5.0 gave it in Chrome: an UnknownError with no message, caused by a DOMException.
  const unreadable = Object.assign(new Error(""), {
    name: "~@livestore/common/UnknownError",
    _tag: "UnknownError",
    cause: new DOMException("The requested file could not be read.", "NotReadableError")
  })

  const READ_REFUSED =
    "Can't open the Knowledge Lake in this browser: it couldn't read the Lake's saved copy, which another tab of this site was probably writing at that moment. Wait until that tab has finished, then reload this page, or keep working in that tab."

  it("says that the saved copy couldn't be read while another tab wrote it, and to wait for that tab", () => {
    assert.strictEqual(whyFailed(unreadable), READ_REFUSED)
  })

  it("finds the refused read deeper in the chain of causes", () => {
    assert.strictEqual(whyFailed(Object.assign(new Error(""), { cause: unreadable })), READ_REFUSED)
  })

  it("uses the first message down the chain of causes, then LiveStore's note, then the tag, and says to reload", () => {
    assert.strictEqual(
      whyFailed(new Error("OPFS is not available")),
      "Can't open the Knowledge Lake in this browser (OPFS is not available). Reload the page to try again."
    )
    assert.strictEqual(
      whyFailed(Object.assign(new Error(""), { cause: new Error("lock lost") })),
      "Can't open the Knowledge Lake in this browser (lock lost). Reload the page to try again."
    )
    assert.strictEqual(
      whyFailed(Object.assign(new Error(""), { cause: Object.assign(new Error(""), { cause: new Error("quota") }) })),
      "Can't open the Knowledge Lake in this browser (quota). Reload the page to try again."
    )
    assert.strictEqual(
      whyFailed(Object.assign(new Error(""), { _tag: "UnknownError", note: "the store's schema changed" })),
      "Can't open the Knowledge Lake in this browser (the store's schema changed). Reload the page to try again."
    )
    assert.strictEqual(
      whyFailed(Object.assign(new Error(" "), { _tag: "UnknownError" })),
      "Can't open the Knowledge Lake in this browser (UnknownError). Reload the page to try again."
    )
  })

  // As LiveStore 0.5.0 gave them in Chrome when it rebuilt the tables from the browser's history: its note is lost on the way
  // from the worker, and each error below the first is a plain one with a name and a message.
  const plain = (name: string, message: string, cause?: unknown) => Object.assign(new Error(message), { name, cause })
  const rebuilt = (cause: unknown) =>
    Object.assign(new Error(""), { name: "~@livestore/common/UnknownError", _tag: "UnknownError", cause: plain("~@livestore/common/UnknownError", "", cause) })

  const CHANGE_UNREADABLE =
    "Can't open the Knowledge Lake in this browser: its copy holds a change that this version of the app can't read. If a newer version made that change, the copy opens again once the app is updated. Until then use another browser. Do not clear this site's data: the change may be nowhere else."

  it("says that the copy holds a change this version can't read, in words that are true of a damaged one too", () => {
    assert.strictEqual(whyFailed(rebuilt(plain("SchemaError", "Missing key\n  at [\"supertypeId\"]"))), CHANGE_UNREADABLE)
    assert.strictEqual(whyFailed(rebuilt(plain("SchemaError", "Expected a valid JSON string"))), CHANGE_UNREADABLE)
  })

  it("does not say so of a copy whose file is damaged", () => {
    assert.strictEqual(
      whyFailed(rebuilt(plain("Error", "database disk image is malformed"))),
      "Can't open the Knowledge Lake in this browser (database disk image is malformed). Reload the page to try again."
    )
    assert.strictEqual(
      whyFailed(rebuilt(plain("~@livestore/common/SqliteError", "", new Error("file is not a database")))),
      "Can't open the Knowledge Lake in this browser (file is not a database). Reload the page to try again."
    )
  })

  it("is never empty", () => {
    const loop: { cause?: unknown } = {}
    loop.cause = loop
    for (const error of [new Error(""), "", undefined, null, {}, 0, loop]) {
      assert.isTrue(whyFailed(error).startsWith("Can't open the Knowledge Lake in this browser"))
    }
  })
})

describe("whyWaiting", () => {
  it("says how many changes wait, to keep the tab open, and to copy them when the message stays", () => {
    assert.strictEqual(
      whyWaiting(1),
      "The last change made on this page is not saved in this browser yet. Keep this tab open: this message goes away once it is saved. If it stays, copy it before you reload or close the tab, or it is lost."
    )
    assert.strictEqual(
      whyWaiting(3),
      "The last 3 changes made on this page are not saved in this browser yet. Keep this tab open: this message goes away once they are saved. If it stays, copy them before you reload or close the tab, or they are lost."
    )
  })
})
