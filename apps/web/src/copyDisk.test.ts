import { assert, describe, it } from "@effect/vitest"
import { createComponent } from "solid-js"
import { renderToString } from "solid-js/web"
import { notTakenSentence } from "./copyAge.ts"
import { type Copies, CopyDiskView, type CopyDiskViewProps, decodeCopies, decodeDisks, type Disk, type Known, nextKnown, pressWords, statusOf } from "./copyDisk.tsx"
import type { Health } from "./models.ts"

const chosen = { name: "Backup", ready: true }
const copies = (over: Partial<Copies> = {}): Copies => ({ available: true, chosen, pending: null, answer: null, ...over })
const at = "2026-12-29T10:00:00.000Z"
const t0 = Date.parse(at)
const followed = { id: "r1", at: t0 }
const answer = (over: Partial<NonNullable<Copies["answer"]>> = {}) => ({ id: "r1", copied: false, interrupted: false, ...over })
const backup = (over: Partial<Health["backup"]> = {}): Health["backup"] => ({
  source: "whole_store_copy", verifiedAt: "2026-12-28T03:30:00.000Z", capturedAt: "2026-12-28T03:30:00.000Z", ageMs: 1000, freshness: "current", freshnessReason: null,
  restorability: "checksums_verified", restoreReason: "verified_at_capture", reason: null, cause: null, causeSince: null, ...over
})
const none = { verifiedAt: null, capturedAt: null, ageMs: null, reason: "no_copy" }

describe("where a request for a copy stands", () => {
  it("is idle when nothing is followed", () => assert.deepStrictEqual(statusOf(copies(), undefined, t0), { kind: "idle" }))

  it("tells a wish that nothing has taken, one that is taken, and a wish that has lain for two minutes", () => {
    const wish = (taken: boolean) => copies({ pending: { id: "r1", at, taken } })
    assert.strictEqual(statusOf(wish(false), followed, t0 + 30_000).kind, "waiting")
    assert.strictEqual(statusOf(wish(true), followed, t0 + 30_000).kind, "working")
    assert.strictEqual(statusOf(wish(false), followed, t0 + 121_000).kind, "stuck")
    assert.strictEqual(statusOf(wish(true), followed, t0 + 600_000).kind, "working")
    // a former answer is not this wish's, and a wish of another page or the window that came after this one is the one to wait for
    assert.strictEqual(statusOf({ ...wish(true), answer: answer({ id: "r0" }) }, followed, t0).kind, "working")
    assert.strictEqual(statusOf({ ...wish(true), answer: answer() }, { id: "r0", at: t0 }, t0).kind, "working")
  })

  it("says that Knowledge OS is closed while the server does not answer", () => assert.strictEqual(statusOf(undefined, followed, t0).kind, "closed"))

  it("ends with whether a copy was made, also by the answer to a later wish of another page or the window, and lets go of a request of which nothing is left", () => {
    for (const id of ["r1", "later"]) for (const copied of [true, false]) {
      assert.deepStrictEqual(statusOf(copies({ answer: answer({ id, copied }) }), followed, t0 + 5000), { kind: "ended", copied, at: t0 })
    }
    assert.deepStrictEqual(statusOf(copies(), followed, t0), { kind: "idle" })
  })
})

describe("the next reading of a request", () => {
  const waiting: Known = { copies: copies(), followed, status: { kind: "waiting" } }
  const next = async (last: Known, now: Copies | undefined, health = true) => {
    const read: Array<string> = []
    const known = await nextKnown(last, async () => { read.push("copies"); return now }, async () => { read.push("health"); return health })
    return { known, read }
  }

  it("reads the whole health again before it says that a request has ended, and once", async () => {
    const ended = await next(waiting, copies({ answer: answer({ copied: true }) }))
    assert.deepStrictEqual(ended.read, ["copies", "health"])
    assert.deepStrictEqual(ended.known.status, { kind: "ended", copied: true, at: t0 })
    assert.deepStrictEqual((await next(ended.known, copies({ answer: answer({ copied: true }) }))).read, ["copies"])
    assert.deepStrictEqual((await next(waiting, copies({ pending: { id: "r1", at, taken: true } }))).read, ["copies"])
  })

  it("does not say the end beside the former health: until that could be read again it goes on asking", async () => {
    const { known } = await next(waiting, copies({ answer: answer({ copied: true }) }), false)
    assert.deepStrictEqual(known.status, { kind: "closed" })
    assert.deepStrictEqual((await next(known, copies({ answer: answer({ copied: true }) }))).known.status.kind, "ended")
  })

  it("keeps what it knows while the server is away, takes up a wish made elsewhere, and forgets a request of which nothing is left", async () => {
    assert.deepStrictEqual((await next(waiting, undefined)).known, { copies: copies(), followed, status: { kind: "closed" } })
    const idle: Known = { copies: copies(), followed: undefined, status: { kind: "idle" } }
    assert.deepStrictEqual((await next(idle, copies({ pending: { id: "w", at, taken: true } }))).known.followed, { id: "w", at: t0 })
    assert.deepStrictEqual((await next(waiting, copies())).known, idle)
    assert.deepStrictEqual((await next(idle, copies({ answer: answer() }))).known.status, { kind: "idle" })       // an earlier request's answer after a reload
  })
})

describe("what the page reads and says", () => {
  it("takes the server's answer and no odd one", () => {
    assert.strictEqual(decodeCopies({ available: true, reason: null, chosen: null, pending: null, answer: null })._tag, "Some")
    assert.strictEqual(decodeCopies({ available: true, reason: null, chosen, pending: null, answer: { id: "r1", copied: false, interrupted: true } })._tag, "Some")
    assert.strictEqual(decodeCopies({ available: true, chosen: { name: 5, ready: true }, pending: null, answer: null })._tag, "None")
    assert.strictEqual(decodeCopies({ available: true, chosen: null, pending: { id: "bad id!", at, taken: false }, answer: null })._tag, "None")
    assert.strictEqual(decodeDisks({ disks: [{ uuid: "U", name: "A", free: 5, encrypted: true }] })._tag, "Some")
    assert.strictEqual(decodeDisks({ disks: [{ uuid: "U", name: "A", free: "5", encrypted: true }] })._tag, "None")
  })

  it("names the refusal by its cause, and the other failures plainly", () => {
    assert.include(pressWords(422, "disk_not_found"), "isn't connected any more")
    assert.include(pressWords(422, "disk_not_chosen"), "Models, Storage and backup")
    assert.include(pressWords(409, "busy"), "Another request")
    assert.include(pressWords(409, undefined), "Reload the page")       // the page is from before the installation was set up
    assert.include(pressWords(503, undefined), "did not answer")
    assert.include(pressWords(undefined, undefined), "doesn't answer")
    assert.include(pressWords(422, "weird_code"), "weird_code")
  })
})

const disk = (over: Partial<Disk> = {}): Disk => ({ uuid: "5D2B1E7A-0C4F-4C57-9F3A-6B1C2D3E4F50", name: "Backup", free: 500e9, encrypted: true, ...over })
const noop = () => {}
const view = (over: Partial<CopyDiskViewProps> = {}) => renderToString(() => createComponent(CopyDiskView, {
  copies: copies({ chosen: null }), disks: [disk()], confirming: undefined, choosing: false, status: { kind: "idle" }, note: "", busy: false,
  backup: backup(none), onPick: noop, onConfirm: noop, onCancel: noop, onLook: noop, onChoose: noop, onNow: noop, ...over
}))
const text = (html: string) => html.replace(/<!--[^>]*-->/g, "").replace(/<[^>]*>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ")

describe("the part of Storage and backup that holds the disk", () => {
  it("offers each disk by name and free room with its button when none is chosen, and says what macOS asks", () => {
    const html = view({ disks: [disk(), disk({ uuid: "11111111-0C4F-4C57-9F3A-6B1C2D3E4F50", name: "Other", free: 2e12, encrypted: false })] })
    const words = text(html)
    assert.include(words, "No disk is chosen for the daily copies")
    assert.include(words, "Backup · 500 GB free")
    assert.include(words, "Other · 2.0 TB free · not encrypted")
    assert.strictEqual(html.match(/Copy to this disk<\/button>|Copy to this disk(?=\s*<\/)/g)?.length, 2)
    assert.include(words, "macOS may ask once whether Knowledge OS may use the disk. Answer Allow on this Mac.")
    assert.include(html, 'role="status"')
    assert.include(html, 'aria-label="Copy to this disk: Backup"')
  })

  it("says which disks fit and offers to look again when there is none", () => {
    const words = text(view({ disks: [] }))
    assert.include(words, "No disk that can hold the copies is connected")
    assert.include(words, "APFS or Mac OS Extended, is connected by cable and has enough free space")
    assert.include(words, "such as exFAT, has to be erased in Disk Utility first, and that deletes everything on it.")
    assert.include(words, "Look again")
    assert.include(text(view({ disks: "unavailable" })), "The disks could not be listed")
    assert.include(text(view({ disks: "loading" })), "Looking for disks")
  })

  it("asks first about a disk that is not encrypted, with the two buttons and no disk list", () => {
    const words = text(view({ confirming: disk({ name: "Other", encrypted: false }) }))
    assert.include(words, "Other is not encrypted. Anyone who has the disk can read the library on it.")
    assert.include(words, "Use it anyway")
    assert.include(words, "Cancel")
    assert.notInclude(words, "Copy to this disk")
  })

  it("shows the chosen disk with the date of the last copy, and the two buttons", () => {
    const html = view({ copies: copies(), backup: backup() })
    const words = text(html)
    assert.include(words, "Copies go to Backup · last copy ")
    assert.include(words, "Make a copy now")
    assert.include(words, "Choose another disk")
    assert.notInclude(words, "macOS may ask")
    assert.include(text(view({ copies: copies() })), "no copy has been made yet")
  })

  it("says before the first press what macOS asks also when there is a copy that lies elsewhere, such as an update's", () => {
    const asks = "macOS may ask once whether Knowledge OS may use the disk. Answer Allow on this Mac. Knowledge OS closes for the copy and opens again by itself."
    assert.include(text(view({ backup: backup() })), asks)
    assert.include(text(view({ copies: copies({ chosen: { name: "Backup", ready: false } }), backup: backup() })), asks)
  })

  it("gives a chosen disk without a copy no date of another copy", () => {
    const waits = copies({ chosen: { name: "Backup", ready: false } })
    const date = new Date("2026-12-28T03:30:00.000Z").toLocaleString()
    const words = text(view({ copies: waits, backup: backup() }))
    assert.include(words, "Copies go to Backup · no copy has been made there since it was chosen.")
    assert.include(words, `The last copy of this library, ${date}, was made before that or lies elsewhere.`)
    assert.notInclude(words, "· last copy")
    assert.notInclude(text(view({ copies: waits })), "The last copy")
  })

  it("keeps the chosen disk with a button while another is being chosen, and shuts the buttons while a request is followed", () => {
    assert.include(text(view({ copies: copies(), choosing: true })), "Keep Backup")
    const html = view({ copies: copies(), status: { kind: "working" } })
    // the page is open and macOS may be waiting for the person: that the app is closed is said only when it does not answer
    assert.include(text(html), "If macOS asks whether Knowledge OS may use it, answer Allow on this Mac.")
    assert.notInclude(text(html), "is closed")
    assert.strictEqual((html.match(/disabled/g) ?? []).length >= 2, true)
    assert.include(text(view({ copies: copies(), status: { kind: "closed" } })), "Knowledge OS is closed for the copy")
    assert.include(text(view({ copies: copies(), status: { kind: "stuck" } })), notTakenSentence)
    assert.include(text(view({ copies: copies(), status: { kind: "ended", copied: true, at: t0 } })), "The copy is made.")
  })

  it("shows what a refused press says over what became of the request before it", () => {
    for (const status of [{ kind: "idle" }, { kind: "stuck" }, { kind: "ended", copied: true, at: t0 }] as const) {
      const words = text(view({ copies: copies(), status, note: "Another request is being taken. Try again in a moment." }))
      assert.include(words, "Another request")
      assert.notInclude(words, "The copy is made.")
    }
  })

  const failed = { kind: "ended", copied: false, at: t0 } as const
  const said = (over: Partial<CopyDiskViewProps>) => text(view({ copies: copies({ answer: answer() }), status: failed, ...over }))
  const away = "the backup disk wasn't connected when it was last looked for."

  it("says why a request has no copy by the health as it is now, not as it was when the request ended", () => {
    assert.include(said({ backup: backup({ cause: "disk_away" }) }), `The copy is not made: ${away}`)
    const back = said({ backup: backup({ cause: "tab_open" }) })          // the disk is there again, and a later look has found another cause
    assert.include(back, "The copy is not made: Knowledge OS is open in a browser.")
    assert.notInclude(back, away)
    assert.include(said({}), "The copy is not made.")
    const since = said({ backup: backup({ verifiedAt: "2026-12-29T12:00:00.000Z" }) })       // the schedule has made one meanwhile
    assert.notInclude(since, "not made")
  })

  it("promises the next copy within a day, not an hour, after a failed one that had closed the app", () => {
    assert.include(said({ backup: backup({ cause: "disk_away" }) }), "usually within an hour;")
    const words = said({ backup: backup({ cause: "disk_away", nextWaits: true }) })
    assert.include(words, "usually within a day;")
    assert.notInclude(words, "within an hour")
  })

  it("shows the present cause also without a request, so that a reload needs no memory of one, and none while a request goes on", () => {
    const held = { copies: copies({ answer: answer() }), backup: backup({ cause: "no_room" }) }
    assert.include(text(view(held)), "The next copy waits: the backup disk hasn't enough free space")
    assert.include(text(view({ ...held, status: { kind: "ended", copied: true, at: t0 } })), "The copy is made. The next copy waits: ")
    for (const kind of ["waiting", "working", "closed", "stuck"] as const) assert.notInclude(text(view({ ...held, status: { kind } })), "free space", kind)
    for (const over of [backup(), backup({ ...none, cause: "no_schedule" })]) assert.notInclude(text(view({ backup: over })), "waits")
    assert.include(text(view({ backup: backup({ ...none, cause: "no_schedule" }) })), "No disk is chosen for the daily copies.")
  })

  it("says of a look that was killed what the health does not know yet, and what to do when no other one comes", () => {
    const killed = { copies: copies({ answer: answer({ interrupted: true }) }), backup: backup({ cause: "disk_away" }) }
    const words = "the last attempt was interrupted. It is tried again by itself; “Make a copy now” makes one at once. " +
      "If no copy comes, check that Knowledge OS is switched on in System Settings → General → Login Items, then press again."
    assert.include(said(killed), `The copy is not made: ${words}`)
    assert.include(text(view(killed)), `The next copy waits: ${words}`)
    assert.notInclude(said(killed), away)
  })
})
