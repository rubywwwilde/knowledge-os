import { afterEach, assert, beforeEach, describe, it, vi } from "@effect/vitest"
import { readFileSync } from "node:fs"
import { askEvery, causeByButton, copyPlace, copySentence, type CopyWatchDeps, createCopyWatch, lostSentence, noticeLines, notTakenAfterMs, notTakenSentence, refusalSentence } from "./copyAge.ts"
import type { Health } from "./models.ts"

type Backup = Health["backup"]
const day = 86_400_000
const backup = (over: Partial<Backup> = {}): Backup => ({
  source: "whole_store_copy", verifiedAt: "2026-12-25T03:30:00.000Z", capturedAt: "2026-12-25T03:30:00.000Z", ageMs: 3 * day + 1000, freshness: "old",
  freshnessReason: "disk_away", restorability: "checksums_verified", restoreReason: "verified_at_capture", reason: null,
  cause: "disk_away", causeSince: "2026-12-26T14:00:00.000Z", noticeDue: true, originalsMissing: 0, originalsDamaged: 0, ...over
})
const say = (over: Partial<Backup>) => copySentence(backup(over), (iso) => `<${iso.slice(0, 16)}>`)
const head = "The last copy of this library is 3 days old: "

describe("the words of the notice about copies", () => {
  it("says the age and each cause in its own sentence", () => {
    const sentences = {
      disk_away: "the backup disk wasn't connected when it was last looked for. Connect it, and the next copy is made by itself, usually within an hour. " +
        "If you have erased or replaced it, choose the disk again in Models, Storage and backup.",
      disk_refused: "macOS doesn't let Knowledge OS use the backup disk. Allow it in System Settings → Privacy & Security → Files & Folders → " +
        "Knowledge OS → Removable Volumes. macOS asks for this Mac's password there.",
      disk_silent: "the backup disk doesn't answer. macOS may be waiting for your answer on the screen of this Mac. If there is no question, unplug the disk and connect it again.",
      no_room: "the backup disk hasn't enough free space for another copy. Free some space on it, or choose another disk in Models, Storage and backup.",
      disk_rights: "this user of the Mac may not write to the backup disk. Choose another disk in Models, Storage and backup.",
      disk_readonly: "the backup disk is read-only. Choose another disk in Models, Storage and backup.",
      graph_running: "the graph has been running since <2026-12-26T14:00>. When it ends, the next copy is made by itself, usually within an hour.",
      tab_open: "Knowledge OS is open in a browser. Close all its pages, and the next copy is made by itself, usually within an hour.",
      app_not_running: "Knowledge OS didn't answer when it was time for a copy. Now that it runs, the next copy is made by itself, usually within an hour.",
      copy_failed: "the last attempt failed. Check that the backup disk is connected, then make a copy now in Models, Storage and backup. " +
        "If it fails again, tell whoever helps you.",
      schedule_silent: "the schedule for copies hasn't run since <2026-12-26T14:00>. If this Mac was asleep or off, it runs again within an hour. " +
        "Otherwise check that this Mac's own disk isn't full and that Knowledge OS is switched on in System Settings → General → Login Items.",
      cause_unknown: "the reason isn't known. Open «Состояние»."
    }
    for (const [cause, sentence] of Object.entries(sentences)) assert.strictEqual(say({ cause }), head + sentence)
    assert.strictEqual(new Set(Object.values(sentences)).size, Object.keys(sentences).length)
    // "Connect the disk" is said only when the disk is away.
    assert.deepEqual(Object.keys(sentences).filter((cause) => /Connect it/u.test(say({ cause }))), ["disk_away"])
    assert.strictEqual(say({ cause: "graph_running", causeSince: null }), head + "the graph has been running. When it ends, the next copy is made by itself, usually within an hour.")
  })

  it("says why a copy failed, and that it is tried again only where another try can go well by itself", () => {
    const sentences = {
      update_incomplete: "an update or restore of Knowledge OS hasn't ended, and no copy is made until it has. Open «Состояние» to see what it waits for.",
      busy: "an update, a restore or another copy was at work when it was time for this one. When it has ended, the next copy is made by itself, usually within an hour.",
      disk_not_chosen: "no disk is chosen for the copies. Connect an external disk and choose it in Models, Storage and backup.",
      not_set_up: "this installation isn't set up for copies and updates. Run setup, as the installation guide says.",
      pointer_unreadable: "the record of where the library is can't be read, and without it Knowledge OS won't start again. " +
        'The command "store restore" with the number of the last copy brings it back.',
      backup_folder_missing: "the folder with the copies isn't on the backup disk. Put it back, or choose the disk again in Models, Storage and backup.",
      backup_folder_unsuitable: "the folder on the backup disk isn't suitable for the copies of this library. Choose another disk in Models, Storage and backup.",
      io_error: "at the last attempt a file or a disk couldn't be read or written. Check that the backup disk is connected: then it is tried again by itself.",
      store_in_use: "at the last attempt the library's data was still open in a program. It is tried again by itself.",
      port_in_use: "at the last attempt another program was using the address of Knowledge OS. It is tried again by itself.",
      interrupted: "the last attempt was interrupted. It is tried again by itself.",
      launch_label_unknown: "the file macOS starts Knowledge OS with can't be read. Give the code launch_label_unknown to whoever helps you.",
      ...Object.fromEntries(["copy_mismatch", "constructor"].map((code) => [code, `the last attempt failed with the code ${code}. Check that the backup disk ` +
        "is connected, then make a copy now in Models, Storage and backup. If it fails again, give this code to whoever helps you."]))
    }
    for (const [causeReason, sentence] of Object.entries(sentences)) assert.strictEqual(say({ cause: "copy_failed", causeReason }), head + sentence)
    // A disk that is plugged in has another step than one that isn't.
    assert.strictEqual(say({ cause: "disk_away", causeReason: "disk_not_mounted" }), head + "the backup disk is connected but not open. " +
      "Enter its password if macOS asks for it, or unplug the disk and connect it again. Then the next copy is made by itself, usually within an hour.")
    // Another cause has its own step, whatever failed before it.
    assert.strictEqual(say({ cause: "disk_away", causeReason: "io_error" }), say({ cause: "disk_away" }))
  })

  it("has words for every reason of the updater, and says that it is tried again exactly where the updater does", () => {
    const care = readFileSync(new URL("../../updater/care.py", import.meta.url), "utf8")
    const reasons = (/^REASONS = \{([\s\S]*?)^\}/mu.exec(care)?.[1] ?? "").split(/^ +(?="[a-z_]+":)/mu).slice(1)
    assert.isNotEmpty(reasons)
    for (const updaters of reasons) {
      const causeReason = updaters.split("\"")[1]!
      const sentence = say({ cause: "copy_failed", causeReason })
      assert.notInclude(sentence, "with the code", causeReason)
      assert.strictEqual(sentence.includes("by itself"), updaters.includes("повторится сама"), causeReason)
    }
  })

  it("promises no copy within an hour after a failed one that had closed the app", () => {
    for (const cause of ["disk_away", "graph_running", "tab_open", "app_not_running"]) {
      assert.include(say({ cause }), " the next copy is made by itself, usually within an hour.", cause)
      assert.include(say({ cause, nextWaits: true }), " the next copy is made by itself, usually within a day.", cause)
    }
    for (const causeReason of ["io_error", "store_in_use", "port_in_use", "interrupted", "copy_mismatch", undefined]) {
      assert.notInclude(say({ cause: "copy_failed", nextWaits: true, ...(causeReason === undefined ? {} : { causeReason }) }), "within an hour", causeReason)
    }
  })

  it("has a sentence for every cause the server can give", () => {
    const server = readFileSync(new URL("../../server/src/StorageHealth.ts", import.meta.url), "utf8")
    const listed = /cause: Schema\.NullOr\(Schema\.Literals\(\[([\s\S]*?)\]\)\)/u.exec(server)?.[1] ?? ""
    const own = [...server.matchAll(/cause: "([a-z_]+)"/gu)].map((match) => match[1]!).filter((code) => code !== "no_schedule")
    const codes = [...[...listed.matchAll(/"([a-z_]+)"/gu)].map((match) => match[1]!), ...own]
    assert.isAtLeast(codes.length, 12)
    for (const cause of codes) assert.include(say({ cause }), head, cause)
  })

  it("names no cause when nothing holds the next copy, or for a code it doesn't know", () => {
    assert.strictEqual(say({ cause: null, causeSince: null }), "The last copy of this library is 3 days old. The next one is made by itself.")
    assert.strictEqual(say({ cause: "moon_phase" }), "The last copy of this library is 3 days old.")
  })

  it("says that there is no copy yet, and never an age it doesn't know", () => {
    const none = { verifiedAt: null, capturedAt: null, ageMs: null, cause: "graph_running", causeSince: null }
    assert.strictEqual(say({ ...none, reason: "no_copy" }), "This library has no copy yet: the graph has been running. When it ends, the next copy is made by itself, usually within an hour.")
    assert.strictEqual(say({ ...none, reason: "copy_record_unreadable" }),
      "The record of the last copy of this library can't be read, so its age isn't known. The next one waits: the graph has been running. When it ends, the next copy is made by itself, usually within an hour.")
    assert.strictEqual(say({ ageMs: null, freshnessReason: "date_in_future", cause: "cause_unknown" }),
      "The last copy of this library is dated <2026-12-25T03:30>, later than this Mac's clock, so its age isn't known. Open «Состояние».")
    assert.strictEqual(say({ ...none, reason: "copy_record_unreadable", cause: null }),
      "The record of the last copy of this library can't be read, so its age isn't known. The next one is made by itself.")
    assert.include(say({ ageMs: day }), " is 1 day old")
    assert.include(say({ ageMs: day - 1 }), " is less than a day old")
  })

  it("names lost originals in a line of their own, and shows nothing until the notice is due", () => {
    assert.isUndefined(lostSentence(backup()))
    assert.strictEqual(lostSentence(backup({ originalsMissing: 2 })), "The last copy lacks 2 original files: the library had already lost them.")
    assert.strictEqual(lostSentence(backup({ originalsMissing: 1, originalsDamaged: 1 })),
      "The last copy lacks 1 original file: the library had already lost it. In the last copy 1 original file is damaged, as in the library.")
    assert.lengthOf(noticeLines(backup({ originalsMissing: 2 })), 2)
    assert.deepEqual(noticeLines(backup({ originalsMissing: 2, noticeDue: false })), [])
    const { noticeDue: _, ...older } = backup()
    assert.deepEqual(noticeLines(older), [])
  })

  it("promises nothing about another Mac", () => {
    const words = readFileSync(new URL("./copyAge.ts", import.meta.url), "utf8").split("\n").filter((line) => !line.startsWith("//")).join("\n")
    assert.notMatch(words, /another Mac|other Mac/iu)
  })
})

describe("when the page asks for the age of the last copy", () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  const setup = (answer: Backup | undefined) => {
    const world = { answer, asked: 0, hidden: false, typing: false, shown: [] as Array<ReadonlyArray<string>>, visible: () => {}, typed: () => {} }
    const deps: CopyWatchDeps = {
      read: () => { world.asked += 1; return Promise.resolve(world.answer) },
      setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
      clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
      hidden: () => world.hidden,
      onVisible: (callback) => { world.visible = callback; return () => { world.visible = () => {} } },
      typing: () => world.typing,
      onTyped: (callback) => { world.typed = callback; return () => { world.typed = () => {} } }
    }
    return { world, watch: createCopyWatch(deps, (lines) => world.shown.push(lines)) }
  }
  const answered = () => vi.advanceTimersByTimeAsync(0)

  it("shows the notice once, however often it asks, and takes it away after a copy", async () => {
    const { world, watch } = setup(backup())
    const close = watch.open()
    await answered()
    await vi.advanceTimersByTimeAsync(3 * askEvery)
    assert.strictEqual(world.asked, 4)
    assert.lengthOf(world.shown, 1)
    world.answer = undefined                                  // no answer while the copy is made: the last one stands
    await vi.advanceTimersByTimeAsync(askEvery)
    assert.lengthOf(world.shown, 1)
    world.answer = backup({ ageMs: 60_000, noticeDue: false })
    await vi.advanceTimersByTimeAsync(askEvery)
    assert.deepEqual(world.shown.at(-1), [])
    close()
    await vi.advanceTimersByTimeAsync(3 * askEvery)
    assert.strictEqual(world.asked, 6)
  })

  it("asks nothing while the page is hidden, and at once when it is seen again", async () => {
    const { world, watch } = setup(backup())
    watch.open()
    await answered()
    world.hidden = true
    await vi.advanceTimersByTimeAsync(3 * askEvery)
    assert.strictEqual(world.asked, 2)                        // the one that was already set
    world.hidden = false
    world.visible()
    await answered()
    assert.strictEqual(world.asked, 3)
  })

  it("moves nothing while the person types, and shows the latest lines when they have left the field", async () => {
    const { world, watch } = setup(undefined)
    watch.open()
    await answered()
    world.typing = true
    world.answer = backup()
    await vi.advanceTimersByTimeAsync(askEvery)
    world.answer = backup({ cause: "disk_silent" })
    await vi.advanceTimersByTimeAsync(askEvery)
    assert.deepEqual(world.shown, [])
    world.typing = false
    world.typed()
    assert.deepEqual(world.shown, [noticeLines(backup({ cause: "disk_silent" }))])
  })

  it("takes the Models page's own reading, and an older answer that comes after it changes nothing", async () => {
    const { world, watch } = setup(backup())
    let late: (value: Backup) => void = () => {}
    const slow = createCopyWatch({ ...{ setTimeout: () => 0, clearTimeout: () => {}, hidden: () => false, onVisible: () => () => {}, typing: () => false, onTyped: () => () => {} },
      read: () => new Promise<Backup>((resolve) => { late = resolve }) }, (lines) => world.shown.push(lines))
    slow.open()
    slow.seen(backup({ noticeDue: false }))
    late(backup())
    await answered()
    assert.deepEqual(world.shown, [])
    watch.open()
    await answered()
    watch.seen(backup({ noticeDue: false }))
    assert.deepEqual(world.shown.at(-1), [])
    await vi.advanceTimersByTimeAsync(askEvery - 1)
    assert.strictEqual(world.asked, 1)                        // counted from the page's reading, so no second poll beside it
  })
})

describe("the words of a press on the page (SPEC-359)", () => {
  it("names the cause of a refused press, and a code it does not know gives the plain failure", () => {
    assert.strictEqual(refusalSentence("disk_not_found"), "that disk isn't connected any more. Connect it and look for the disks again, or choose another one.")
    assert.include(refusalSentence("app_failed"), "app_failed")
    assert.include(refusalSentence("not_set_up"), "Run setup")
    assert.include(refusalSentence("surprise_code"), "with the code surprise_code")
  })

  it("names the press beside its button wherever a copy comes by itself, and nowhere above the pages", () => {
    const press = "; “Make a copy now” makes one at once."
    const beside = (over: Partial<Backup>) => causeByButton(backup({ causeSince: null, ...over }), false)
    for (const cause of ["disk_away", "graph_running", "tab_open", "app_not_running"]) {
      assert.strictEqual(beside({ cause }), say({ cause, causeSince: null }).slice(head.length).replace("within an hour.", `within an hour${press}`), cause)
    }
    for (const causeReason of ["io_error", "store_in_use", "port_in_use", "interrupted"]) {
      assert.include(beside({ cause: "copy_failed", causeReason }), `by itself${press}`, causeReason)
    }
    for (const cause of ["disk_refused", "no_room", "schedule_silent", "cause_unknown"]) assert.strictEqual(beside({ cause }), say({ cause, causeSince: null }).slice(head.length), cause)
    for (const cause of [null, "no_schedule", "moon_phase"]) assert.isUndefined(beside({ cause }))
    assert.notInclude(noticeLines(backup({ cause: "tab_open" })).join(" "), "makes one at once")
  })

  it("sends the person to the page, in the words the notice and the page share", () => {
    assert.strictEqual(copyPlace, "Models, Storage and backup")
    assert.include(notTakenSentence, "Login Items")
    assert.strictEqual(notTakenAfterMs, 120_000)
  })
})
