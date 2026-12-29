import { assert, describe, it } from "@effect/vitest"
import { readFileSync } from "node:fs"
import { operationsShapeOk, pressAnswer } from "./operationsWords.ts"
import { type RenewalFacts, renewalWords } from "./renewalWords.ts"

const say = (code: string | null) => code?.replaceAll("_", " ") ?? ""
const none: RenewalFacts = { running: false, files: 0, describedOnly: 0, recordings: 0, pages: 0, notNow: [], notRenewed: {}, waiting: null, ended: null }

describe("the group of files an older method made", () => {
  it("says how many, what a press does, what it costs and that the present text stays, before the press", () => {
    const { first, rest, button } = renewalWords({ ...none, files: 1240, describedOnly: 40, recordings: 12, pages: 300 }, say)
    assert.strictEqual(first, "1,240 files were made by an earlier version of the app, which has a better way now.")
    assert.strictEqual(button, "Renew these files")
    for (const part of ["1,200 are read and described again, and 40 only described again", "one at a time, after all other work, so new files do not wait",
      "It uses the models and takes time", "12 recordings are transcribed again", "up to 16 pictures or pages", "300 of these files",
      "A cloud model bills for pictures and descriptions; no figure is known before", "The present text of a file stays until the new one is ready, and for good if the new one fails or would have less."]) {
      assert.include(rest, part)
    }
  })

  it("says only what is true of these files", () => {
    const one = renewalWords({ ...none, files: 1 }, say)
    assert.strictEqual(one.first, "1 file was made by an earlier version of the app, which has a better way now.")
    assert.include(one.rest, "It is read and described again")
    assert.notInclude(one.rest, "recording")
    assert.notInclude(one.rest, "of these files")
    const described = renewalWords({ ...none, files: 7, describedOnly: 7 }, say).rest
    assert.include(described, "They are described again from the text that is there")
    assert.notInclude(described, "pictures or pages")
  })

  it("shows what is left while it runs, why it waits, and the files that keep their old text", () => {
    const running = renewalWords({ ...none, running: true, files: 12, notRenewed: { docling_failed: 2, key_missing: 1 }, waiting: "other_work" }, say)
    assert.strictEqual(running.first, "Renewing files made by an earlier version of the app: 12 left.")
    assert.include(running.rest, "Other work goes first.")
    assert.include(running.rest, "3 files could not be renewed and keep the text they had: docling failed (2), key missing (1).")
    assert.strictEqual(running.button, "Stop after this file")
    assert.include(renewalWords({ ...none, running: true, files: 12, waiting: "update" }, say).rest, "It waits for the update of the app to end.")
    assert.include(renewalWords({ ...none, running: true, files: 12, waiting: "pipeline" }, say).rest, "It waits for the pipeline.")
    assert.strictEqual(renewalWords({ ...none, running: true }, say).first, "Renewing files made by an earlier version of the app: the last one is being made.")
  })

  it("offers no press for files that a renewal would take something from now, and says why the last renewal ended early", () => {
    const notNow = [{ part: "pages", reason: "model_not_configured", count: 2 }, { part: "speech", reason: "weights_missing", count: 1 },
      { part: "description", reason: "key_missing", count: 1 }, { part: "original", reason: "source_changed", count: 1 }] as const
    const held = renewalWords({ ...none, notNow }, say)
    const why = "What stands in the way: text of pictures or pages, model not configured (2); transcript, weights missing (1); description, key missing (1); original file, source changed (1)."
    assert.strictEqual(held.button, undefined)
    assert.strictEqual(held.first, "5 files were made by an earlier version of the app and cannot be renewed now without a loss, so the present text stays.")
    assert.strictEqual(held.rest, why)
    assert.include(renewalWords({ ...none, files: 2, notNow }, say).rest, `5 more files cannot be renewed now without a loss, so the present text stays. ${why}`)
    assert.include(renewalWords({ ...none, files: 9, ended: "model_timeout", notRenewed: { model_timeout: 3 } }, say).rest,
      "The last renewal ended early, after three failures in a row: model timeout.")
  })

  it("is drawn by the page from its own group, with its own button, and followed while it runs", () => {
    const page = readFileSync(new URL("./workspaceHealth.tsx", import.meta.url), "utf8")
    assert.include(page, 'group.renewal !== undefined')
    assert.include(page, '"/operations/renewal/stop"')
    assert.isTrue(operationsShapeOk({ services: {}, unread: [], groups: [{ stage: "convert", state: "older", reason: "older_method", class: "not_a_failure", count: 2, renewal: { ...none, files: 2 } }] }))
    assert.strictEqual(pressAnswer(true, { outcome: "stopped" }, say), "Stopped. What was renewed stays renewed, and the other files stay offered.")
  })
})
