// The text a stopped tab shows. A replaced history must not claim that the tab's changes are kept:
// edits made after the stop show on the page and are gone after a reload.
import { assert, describe, it } from "@effect/vitest"
import type * as LakeStore from "@knowledge-os/lake/LakeStore"
import { whyStopped } from "./stopped.ts"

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
