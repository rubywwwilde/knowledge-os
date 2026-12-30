// The states of an update on the page (SPEC-360), each with its words, the readings that lead from one to the next, and when the page asks.
import { assert, describe, it } from "@effect/vitest"
import { readFileSync } from "node:fs"
import { createComponent } from "solid-js"
import { renderToString } from "solid-js/web"
import { UpdateStep } from "./appUpdate.tsx"
import {
  afterPress, type Answer, createUpdateWatch, decodeAnswer, type Followed, goesOn, heard, type Known, nothingKnown, noticed, type PressAnswer, putOff, type Reading, said,
  sectionLines, seldomMs, soonMs, stepOf
} from "./appUpdateWords.ts"

const a = "a".repeat(40)
const b = "b".repeat(40)
const ready = { version: "1.0.3", commit: b, notes: "https://github.com/example/app/releases/tag/v1.0.3", minutes: 5, byHand: false }
const idle: Answer = { available: true, installed: { commit: a, version: "1.0.2" }, checkedAt: "2026-12-29T09:00:00.000Z", failed: null, looking: false, ready, pending: null, answer: null }
const updated: Answer = { ...idle, installed: { commit: b, version: "1.0.3" }, ready: null }
const pending = (taken: boolean) => ({ id: "r1", commit: b, taken })
const ended = (outcome: "done" | "returned" | "refused" | "stuck", reason: string | null = null) => ({ id: "r1", commit: b, outcome, reason })
const pressed: Followed = { id: "r1", commit: b, version: "1.0.3", pressed: true, refused: null, waited: 0, away: false, former: null, over: null }
const minute = 60_000

/** What is known after these readings, one every three seconds. */
const after = (readings: ReadonlyArray<Reading>, begin: Partial<Known> = {}, elapsed = 3000) => readings.reduce((known, reading) => heard(known, reading, elapsed), { ...nothingKnown, ...begin })
const step = (readings: ReadonlyArray<Reading>, followed?: Followed, elapsed?: number) => stepOf(after(readings, { opened: a, followed }, elapsed))
const lines = (readings: ReadonlyArray<Reading>, followed?: Followed) => said(step(readings, followed)).lines.join(" ")

describe("the steps of an update and their words", () => {
  it("offers a ready version, and one that needs a step by hand without a button", () => {
    assert.deepStrictEqual(said(step([idle])), {
      lines: ["Knowledge OS 1.0.3 is ready. It closes for about 5 minutes, makes a copy of the library and opens again by itself. Keep this page open."],
      presses: ["update", "later"], link: { to: ready.notes, text: "What's new" }, trouble: false })
    const byHand = said(step([{ ...idle, ready: { ...ready, byHand: true } }]))
    assert.deepStrictEqual([byHand.presses, byHand.link?.text], [["later"], "Open the release"])
    assert.strictEqual(step([{ ...idle, ready: null }]).kind, "nothing")
    assert.strictEqual(step(["closed"]).kind, "nothing")
    assert.strictEqual(step(["waits"]).kind, "nothing")
  })

  it("follows a press from the start to the end, on the page that pressed and on another one", () => {
    const readings = [{ ...idle, pending: pending(false) }, { ...idle, pending: pending(true) }, "closed", { ...updated, pending: pending(true) }, { ...updated, answer: ended("done") }] as const
    const kinds = (followed?: Followed) => readings.map((_, index) => step(readings.slice(0, index + 1), followed).kind)
    assert.deepStrictEqual(kinds(pressed), ["starting", "starting", "closed", "checking", "done"])
    assert.deepStrictEqual(kinds(), ["starting", "starting", "closed", "checking", "other"])
    assert.strictEqual(lines(readings.slice(0, 1), pressed), "Starting the update…")
    assert.strictEqual(lines(readings.slice(0, 3), pressed), "Knowledge OS is closed for the update… It opens again by itself. Keep this page open.")
    assert.strictEqual(lines(readings.slice(0, 4), pressed), "Checking the new version…")
    assert.strictEqual(lines(readings, pressed), "Knowledge OS is updated to 1.0.3. This page did not reload by itself, so that nothing you typed here is lost. Save or copy it, then reload.")
    assert.strictEqual(lines(readings), "Knowledge OS is now version 1.0.3. Reload this page to use it.")
  })

  it("tells the end after the reload, and only on the page that pressed", () => {
    const again = (followed: Followed) => stepOf(after([{ ...updated, answer: ended("done") }], { followed }))
    assert.deepStrictEqual(again(pressed), { kind: "updated", version: "1.0.3" })
    assert.deepStrictEqual(again({ ...pressed, pressed: false }), { kind: "nothing" })
    assert.deepStrictEqual(said(again(pressed)), { lines: ["Knowledge OS is updated to 1.0.3."], presses: ["close"], trouble: false })
    // The journal cannot be read any more: the installed commit says it.
    assert.strictEqual(stepOf(after([updated], { followed: pressed })).kind, "updated")
    // Loaded again in the middle, while the new version is checked.
    assert.strictEqual(stepOf(after([{ ...updated, pending: pending(true) }], { followed: pressed })).kind, "checking")
  })

  it("does not call the app closed when the former version answers again, and says when the launcher waits for a person", () => {
    assert.strictEqual(step(["closed", { ...idle, pending: pending(true) }], pressed).kind, "under_way")
    assert.strictEqual(step(["closed", "waits"], pressed).kind, "waits")
    assert.strictEqual(step(["waits", { ...idle, answer: ended("returned", "interrupted") }], pressed).kind, "failed")
  })

  it("tells of a request that nothing takes after two minutes, and of an update that has no end after thirty", () => {
    const waiting = { ...idle, pending: pending(false) }
    assert.strictEqual(step([waiting, waiting], pressed, minute).kind, "starting")
    assert.strictEqual(step([waiting, waiting, waiting], pressed, minute).kind, "untaken")
    assert.strictEqual(step(Array(3).fill({ ...idle, pending: pending(true) }), pressed, minute).kind, "starting")
    assert.deepStrictEqual(said({ kind: "untaken" }).presses, ["again"])
    assert.strictEqual(step(Array(30).fill("closed"), pressed, minute).kind, "closed")
    assert.strictEqual(step(Array(31).fill("closed"), pressed, minute).kind, "long")
    assert.include(said({ kind: "long" }).lines[0], "Open «Состояние» in the folder “Knowledge OS” in your home folder")
  })

  it("says what is true now and what to do for each end that is not the new version", () => {
    assert.deepStrictEqual(said(step([{ ...idle, answer: ended("returned", "check_failed") }], pressed)), {
      lines: ["The update to 1.0.3 was taken back. Knowledge OS 1.0.2 is in use again, and the library is as it was.",
        "The new version did not pass its check on this Mac. Keep using the installed one. Give the code check_failed to whoever helps you."],
      presses: ["close"], models: false, trouble: true })
    assert.deepStrictEqual(said(step([{ ...idle, answer: ended("refused", "graph_running") }], pressed)), {
      lines: ["The update to 1.0.3 was not made, and nothing was changed. Knowledge OS 1.0.2 is in use.", "The graph is running, and the update would cut it. Wait until it has finished, then try again."],
      presses: ["again", "close"], models: false, trouble: true })
    assert.deepStrictEqual(said(step([{ ...idle, answer: ended("stuck", "restore_failed") }], pressed)).presses, ["close"])
    assert.include(lines([{ ...idle, answer: ended("refused", null) }], pressed), "The reason was not recorded.")
    assert.include(lines([{ ...idle, answer: ended("refused", "something_new") }], pressed), "The updater gave the code something_new.")
    assert.include(lines([{ ...idle, answer: ended("refused", "constructor") }], pressed), "The updater gave the code constructor.")
  })

  it("tells every page that the ready version was taken back here, in place of its offer", () => {
    const failed = { ...idle, answer: ended("returned", "check_failed") }
    assert.deepStrictEqual(said(step([failed])), said(step([failed], pressed)))
    const cut = said(step([{ ...idle, answer: ended("returned", "interrupted") }]))
    assert.deepStrictEqual([cut.lines[0], cut.presses], ["The update to 1.0.3 was taken back. Knowledge OS 1.0.2 is in use again, and the library is as it was.", ["again", "close"]])
    // The power went while the copy before it was made: the app was closed for it, though nothing was changed.
    assert.include(lines([{ ...idle, answer: ended("refused", "interrupted_before_install") }]), "The update to 1.0.3 was not made, and nothing was changed. Knowledge OS 1.0.2 is in use. It was cut")
    // Any other refusal is an offer again: nothing was closed, and what stood in the way may be over. So is a version that no button can install.
    assert.strictEqual(step([{ ...idle, answer: ended("refused", "graph_running") }]).kind, "ready")
    assert.strictEqual(step([{ ...failed, ready: { ...ready, byHand: true } }]).kind, "ready")
    assert.strictEqual(step([{ ...failed, ready: null }]).kind, "nothing")
  })

  it("offers a newer version on every page, whatever became of the former one", () => {
    const next = { ...ready, version: "1.0.4", commit: "c".repeat(40) }
    const failed = { ...idle, answer: ended("returned", "check_failed") }
    for (const followed of [undefined, pressed, { ...pressed, pressed: false }, { ...pressed, id: null, refused: "graph_running" }]) {
      assert.deepStrictEqual(step([failed, { ...failed, ready: next }], followed), { kind: "ready", ready: next })
    }
    assert.strictEqual(step([{ ...idle, ready: next, pending: pending(true) }], pressed).kind, "starting")      // not while it goes on
    // Also after an update that ended well, on pages that stay open: the one that pressed, and one that has only seen it.
    const done = { ...updated, answer: ended("done") }
    for (const mine of [true, false]) {
      const page = after([done], { followed: { ...pressed, pressed: mine } })
      assert.strictEqual(stepOf(page).kind, mine ? "updated" : "nothing")
      assert.deepStrictEqual(stepOf(heard(page, { ...done, ready: next }, minute)), { kind: "ready", ready: next })
    }
  })

  it("tells the end of a request only as long as nothing has changed since", () => {
    const refused: Followed = { ...pressed, id: null, refused: "graph_running" }
    const later = { ...ended("done"), id: "r2" }
    assert.strictEqual(step([idle, idle], refused).kind, "failed")
    // Another page has pressed later, or the version was installed from files.
    assert.deepStrictEqual(step([idle, { ...updated, answer: later }], refused), { kind: "other", version: "1.0.3" })
    assert.include(lines([idle, { ...idle, answer: { ...ended("returned", "check_failed"), id: "r2" } }], refused), "did not pass its check")
    // The app is closed for a copy: that is not the update.
    assert.strictEqual(step([{ ...idle, answer: ended("returned", "check_failed") }, "closed"], pressed).kind, "failed")
    assert.strictEqual(step([idle, "closed"], refused).kind, "failed")
    // Opened while the new version was checked, which then was taken back.
    assert.strictEqual(said(stepOf(after([{ ...idle, answer: ended("returned", "check_failed") }], { opened: b }))).lines[0], "Knowledge OS is now version 1.0.2. Reload this page to use it.")
  })

  // The table of docs/operations.md, "Updating", and what the press itself is refused with (SPEC-360): each has words of its own.
  it("has words for each code that the manual lists", () => {
    const manual = readFileSync(new URL("../../../docs/operations.md", import.meta.url), "utf8")
    const rows = manual.slice(manual.indexOf("\n## Updating\n"), manual.indexOf("\n### What an update makes again\n")).split("\n").filter((line) => line.startsWith("| "))
    // The last row names its codes beside what to do. One that ends with "_" is the beginning of a family.
    const listed = rows.flatMap((row) => [...(row.startsWith("| Another code") ? row : row.split("|")[1]!).matchAll(/`([a-z_]+)`/g)].map((code) => code[1]!.replace(/_$/, "_x")))
    assert.includeMembers(listed, ["already_installed", "download_x", "launch_change_declined", "check_failed"])
    const codes = [...listed, "manifest_commit", "install_timeout",
      "busy", "not_set_up", "launch_label_unknown", "app_failed", "package_empty", "interrupted", "unexpected", "unavailable", "no_answer", "old_page"]
    for (const reason of codes) {
      const words = lines([{ ...idle, answer: ended("refused", reason) }], pressed)
      assert.notInclude(words, "The updater gave the code", reason)
      if (words.includes(reason)) assert.include(words, `Give the code ${reason} to whoever helps you.`)
    }
    assert.isTrue(said(step([{ ...idle, answer: ended("refused", "not_ready") }], pressed)).models)
  })
})

describe("the request a page follows", () => {
  it("takes up one that was asked for in another tab, and lets go of one of which nothing is left", () => {
    assert.deepInclude(after([{ ...idle, pending: pending(false) }], { opened: a }).followed, { id: "r1", version: "1.0.3", pressed: false })
    assert.strictEqual(after([idle], { followed: pressed }).followed, undefined)
    assert.strictEqual(step([idle], pressed).kind, "ready")
    // Refused here because another tab was first: this page follows that one, and it loads itself again as it was asked to.
    const refused = afterPress({ ...pressed, id: null }, { status: 409, reason: "busy" })
    assert.include(lines([idle], refused), "Another update, a copy or a restore is at work.")
    assert.deepInclude(after([{ ...idle, pending: pending(true) }], { followed: refused }).followed, { id: "r1", pressed: true, refused: null })
  })

  it("finds out what became of a press whose answer never came", () => {
    const unsure = afterPress({ ...pressed, id: null }, { status: undefined })
    assert.strictEqual(step(["closed"], unsure).kind, "closed")
    assert.deepInclude(after(["closed", { ...idle, pending: pending(true) }], { followed: unsure }).followed, { id: "r1", pressed: true })
    assert.include(lines(["closed", idle], unsure), "Knowledge OS did not answer when you pressed.")
    // It was taken and has ended before the page heard of it. What the server says of an earlier request is no answer to it.
    const returned = { ...idle, answer: ended("returned", "check_failed") }
    assert.include(lines(["closed", returned], unsure), "The update to 1.0.3 was taken back.")
    assert.include(lines(["closed", returned], { ...unsure, former: "r1" }), "Knowledge OS did not answer when you pressed.")
    assert.strictEqual(stepOf(after(["closed", updated], { opened: a, followed: unsure })).kind, "done")
  })

  it("is told apart by the answer to the press", () => {
    const reasons = ([[202, "r1", undefined], [422, undefined, "by_hand"], [409, undefined, "busy"], [409, undefined, undefined], [503, undefined, "unavailable"], [400, undefined, "invalid_input"]] as const)
      .map(([status, id, reason]) => { const now = afterPress({ ...pressed, id: null }, { status, id, reason }); return [now.id, now.refused] })
    assert.deepStrictEqual(reasons, [["r1", null], [null, "by_hand"], [null, "busy"], [null, "old_page"], [null, "unavailable"], [null, "unavailable"]])
  })

  it("does not fail over an answer that is not the server's", () => {
    assert.strictEqual(decodeAnswer(idle)._tag, "Some")
    for (const strange of [null, {}, { ...idle, ready: { ...ready, notes: "javascript:alert(1)" } }, { ...idle, answer: ended("won" as "done") }]) assert.strictEqual(decodeAnswer(strange)._tag, "None")
    assert.strictEqual(step([{ ...idle, available: false, ready: null }], pressed).kind, "starting")       // the state folder could not be read for a moment
  })
})

describe("Later", () => {
  it("hides this version for a day, and neither a newer one nor anything else", () => {
    const offer = step([idle])
    const later = putOff(b, 0)
    assert.deepStrictEqual([0, 23, 24].map((hours) => noticed(offer, later, hours * 60 * minute).kind), ["nothing", "nothing", "ready"])
    assert.strictEqual(noticed(step([{ ...idle, ready: { ...ready, commit: "c".repeat(40) } }]), later, 0).kind, "ready")
    assert.strictEqual(noticed(step([{ ...idle, pending: pending(true) }]), later, 0).kind, "starting")
    assert.strictEqual(noticed(offer, later, -48 * 60 * minute).kind, "ready")                                // the clock was set back
    // The same for what is told in place of the offer, but not for the end of a request that this page follows.
    const failed = { ...idle, answer: ended("returned", "check_failed") }
    assert.deepStrictEqual([noticed(step([failed]), later, 0).kind, noticed(step([failed], pressed), later, 0).kind], ["nothing", "failed"])
  })
})

describe("the section on the Models page", () => {
  const section = (known: Partial<Known>) => { const { checked, installed, looking, status } = sectionLines({ ...nothingKnown, ...known }, (iso) => `<${iso.slice(0, 16)}>`); return [installed, checked, status, looking] }
  it("names the installed version, the last look and why it did not succeed", () => {
    const last = "Last checked for a newer version · <2026-12-29T09:00>"
    assert.deepStrictEqual(section({ answer: { ...idle, ready: null } }), ["Knowledge OS 1.0.2 is installed.", last, "There is no newer version.", false])
    assert.deepStrictEqual(section({ answer: idle }), ["Knowledge OS 1.0.2 is installed.", last, "", false])
    assert.deepStrictEqual(section({ answer: { ...idle, installed: { commit: a, version: null }, checkedAt: null, ready: null } }),
      [`The installed version is ${a.slice(0, 12)}.`, "Not checked for a newer version yet.", "", false])
    assert.include(String(section({ answer: { ...idle, failed: "offline" } })[2]), "could not be reached")
    assert.include(String(section({ answer: { ...idle, failed: "odd" } })[2]), "The updater gave the code odd.")
    assert.isTrue(section({ answer: { ...idle, looking: true, failed: "offline" } })[3])
  })
  it("keeps the refusal of a look until there is something newer", () => {
    const busy: Known = { ...nothingKnown, answer: idle, look: "busy" }
    assert.include(String(section(busy)[2]), "Nothing was checked")
    assert.strictEqual(heard(busy, idle, 0).look, "busy")
    assert.strictEqual(heard(busy, { ...idle, looking: true }, 0).look, undefined)
    assert.strictEqual(heard({ ...busy, look: "asked" }, idle, 0).look, undefined)
  })
})

describe("when the page asks", () => {
  /** The watch on a clock and a server of the test's own. */
  const world = (first: Reading = idle, kept?: Followed) => {
    const now = { reading: first, press: { status: 202, id: "r1" } as PressAnswer, hidden: false, mayReload: true }
    const seen = { reads: 0, posts: [] as Array<[string, object]>, reloads: 0, kept, known: nothingKnown }
    let time = 0
    let timer: { readonly at: number; readonly run: () => void } | undefined
    let visible = () => {}
    const watch = createUpdateWatch({
      read: () => { seen.reads++; return Promise.resolve(now.reading) },
      post: (path, body) => { seen.posts.push([path, body]); return Promise.resolve(now.press) },
      now: () => time,
      setTimeout: (run, ms) => { timer = { at: time + ms, run }; return timer },
      clearTimeout: (handle) => { if (timer === handle) timer = undefined },
      hidden: () => now.hidden, onVisible: (callback) => { visible = callback; return () => { visible = () => {} } },
      kept: () => seen.kept, keep: (followed) => { seen.kept = followed },
      reload: () => { if (now.mayReload) seen.reloads++; return now.mayReload }
    }, (known) => { seen.known = known })
    const settled = async () => { for (let turn = 0; turn < 10; turn++) await Promise.resolve() }
    /** Lets the next timer ring, `late` milliseconds late. */
    const next = async (late = 0) => { const due = timer; assert.isDefined(due); timer = undefined; time = due!.at + late; due!.run(); await settled() }
    return { now, seen, watch, settled, next, kind: () => stepOf(seen.known).kind, wait: () => timer === undefined ? undefined : timer.at - time, look: async () => { visible(); await settled() } }
  }

  it("asks seldom, not while the page is hidden, and soon while an update goes on", async () => {
    const { kind, look, next, now, seen, settled, wait, watch } = world()
    const stop = watch.open()
    await settled()
    assert.deepStrictEqual([kind(), wait()], ["ready", seldomMs])
    now.hidden = true
    await next()
    assert.strictEqual(wait(), undefined)
    now.hidden = false
    await look()
    assert.deepStrictEqual([seen.reads, wait()], [3, seldomMs])
    now.reading = { ...idle, pending: pending(false) }
    await watch.update()
    assert.deepStrictEqual(seen.posts, [["/operations/update/install", { commit: b }]])
    assert.deepStrictEqual([kind(), wait(), seen.kept?.id], ["starting", soonMs, "r1"])
    now.hidden = true
    await next()
    assert.strictEqual(wait(), soonMs)
    await watch.update()                                                          // one is under way
    assert.strictEqual(seen.posts.length, 1)
    stop()
    assert.strictEqual(wait(), undefined)
  })

  it("loads the page that pressed again at the end, once, and keeps the request until the words after it are read", async () => {
    const { kind, next, now, seen, settled, watch } = world()
    watch.open()
    await settled()
    now.reading = { ...updated, pending: pending(true) }
    await watch.update()
    now.reading = { ...updated, answer: ended("done") }
    await next()
    assert.deepStrictEqual([seen.reloads, kind(), seen.kept?.id], [1, "checking", "r1"])      // the page goes: nothing new is shown
    const loaded = world({ ...updated, answer: ended("done") }, seen.kept)
    loaded.watch.open()
    await loaded.settled()
    assert.deepStrictEqual([loaded.kind(), loaded.seen.kept, loaded.seen.reloads], ["updated", undefined, 0])
    loaded.watch.close()
    assert.strictEqual(loaded.kind(), "nothing")
  })

  it("stays and says so when something typed would be lost, and never loads another page again by itself", async () => {
    const typing = world()
    typing.watch.open()
    await typing.settled()
    typing.now.mayReload = false
    typing.now.reading = { ...updated, answer: ended("done") }
    await typing.watch.update()
    assert.strictEqual(typing.kind(), "done")
    typing.now.mayReload = true
    await typing.next()
    assert.deepStrictEqual([typing.kind(), typing.seen.reloads], ["done", 0])
    const second = world()
    second.watch.open()
    await second.settled()
    second.now.reading = { ...updated, answer: ended("done") }
    await second.next()
    assert.deepStrictEqual([second.kind(), second.seen.reloads], ["other", 0])
  })

  it("does not count the sleep of the computer, and lets a failed request be tried again", async () => {
    const { kind, next, now, seen, settled, watch } = world()
    watch.open()
    await settled()
    now.reading = { ...idle, pending: pending(false) }
    await watch.update()
    await next(8 * 60 * minute)
    assert.strictEqual(kind(), "starting")
    now.reading = { ...idle, answer: ended("refused", "graph_running") }
    await next()
    assert.isFalse(goesOn(seen.known))
    assert.strictEqual(kind(), "failed")
    now.press = { status: 422, reason: "busy" }
    await watch.update()
    assert.deepStrictEqual([seen.posts.length, seen.known.followed?.refused], [2, "busy"])
    watch.close()
    assert.deepStrictEqual([kind(), seen.kept], ["ready", undefined])
  })

  it("drops a reading that was begun before the press", async () => {
    const answers: Array<(reading: Reading) => void> = []
    let known = nothingKnown
    const watch = createUpdateWatch({
      read: () => new Promise((resolve) => { answers.push(resolve) }), post: () => Promise.resolve({ status: 202, id: "r1" }), now: () => 0, setTimeout: () => 0, clearTimeout: () => {},
      hidden: () => false, onVisible: () => () => {}, kept: () => undefined, keep: () => {}, reload: () => true
    }, (next) => { known = next })
    const turn = async () => { for (let count = 0; count < 10; count++) await Promise.resolve() }
    const stop = watch.open()
    answers.shift()!(idle)
    await turn()
    stop()
    watch.open()                                  // a reading is on its way
    void watch.update()
    await turn()
    answers.shift()!(idle)                        // it knows nothing of the request yet
    await turn()
    assert.strictEqual(known.followed?.id, "r1")
  })

  it("asks for a look, and says when none could begin", async () => {
    const { now, seen, settled, watch } = world({ ...idle, ready: null })
    watch.open()
    await settled()
    now.press = { status: 202 }
    now.reading = { ...idle, ready: null, looking: true }
    await watch.look()
    assert.deepStrictEqual(seen.posts, [["/operations/update/look", {}]])
    assert.isTrue(goesOn(seen.known))
    now.press = { status: 503, reason: "unavailable" }
    now.reading = { ...idle, ready: null }
    await watch.look()
    assert.strictEqual(seen.known.look, "unavailable")
  })
})

describe("the view of a step", () => {
  const html = (live: boolean, words = said(step([idle]))) => renderToString(() => createComponent(UpdateStep, { said: words, live, onPress: () => {} }))
  it("has the live region before its text, and its buttons and the link outside of it", () => {
    assert.match(html(true, said({ kind: "nothing" })), /role="status"[^>]*>\s*(<!--[^>]*-->)*\s*<\/div>/)
    const text = html(true)
    const region = /role="status"[^>]*>(.*?)<\/div>/s.exec(text)![1]!
    assert.include(region, "Knowledge OS 1.0.3 is ready.")
    assert.notInclude(region, "button")
    for (const words of ["Update now", "Later", "What&#39;s new", `href="${ready.notes}"`, "rel=\"noreferrer\""]) assert.isTrue(text.includes(words) || text.includes(words.replace("&#39;", "'")), words)
    assert.notInclude(html(false), "role=\"status\"")
  })
})
