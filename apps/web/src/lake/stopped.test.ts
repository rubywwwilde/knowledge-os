// The text a stopped tab shows. A replaced history must not claim that the tab's changes are kept:
// edits made after the stop show on the page and are gone after a reload.
import { assert, describe, it } from "@effect/vitest"
import type * as LakeStore from "@knowledge-os/lake/LakeStore"
import { whyFailed, whyStopped } from "./stopped.ts"

// The store's stop reasons are tagged errors; the text reads only `_tag` and `message`.
const stopped = (fields: Record<string, unknown>) => fields as unknown as LakeStore.Stopped

const REPLACED =
  "The server's history was replaced, so this browser stopped syncing. What it holds stays readable here but can't reach the server, and changes made from now on are lost when you reload. Copy anything you need, then clear the site's data to sync again."

describe("whyStopped", () => {
  it("says for a replaced history that what the tab holds can't reach the server and later changes are lost", () => {
    assert.strictEqual(whyStopped(stopped({ _tag: "BackendIdMismatch" })), REPLACED)
    assert.strictEqual(whyStopped(stopped({ _tag: "UnexpectedError.BackendIdMismatch", message: "ids differ" })), REPLACED)
  })

  it("does not say that the changes are kept", () => {
    assert.notInclude(whyStopped(stopped({ _tag: "BackendIdMismatch" })), "changes are kept")
  })

  it("says for any other stop that changes from now on aren't saved, with the message", () => {
    assert.strictEqual(
      whyStopped(stopped({ _tag: "Other", message: "disk full" })),
      "This browser stopped saving the Knowledge Lake (disk full). Changes made from now on aren't saved; reload the page."
    )
  })

  it("falls back to the tag when there is no message, and to no detail when there is neither", () => {
    assert.strictEqual(
      whyStopped(stopped({ _tag: "Other" })),
      "This browser stopped saving the Knowledge Lake (Other). Changes made from now on aren't saved; reload the page."
    )
    assert.strictEqual(
      whyStopped(stopped({})),
      "This browser stopped saving the Knowledge Lake. Changes made from now on aren't saved; reload the page."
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

  it("is never empty", () => {
    const loop: { cause?: unknown } = {}
    loop.cause = loop
    for (const error of [new Error(""), "", undefined, null, {}, 0, loop]) {
      assert.isTrue(whyFailed(error).startsWith("Can't open the Knowledge Lake in this browser"))
    }
  })
})
