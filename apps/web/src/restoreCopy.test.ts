import { assert, describe, it } from "@effect/vitest"
import { createComponent } from "solid-js"
import { renderToString } from "solid-js/web"
import { type Copy, decodeState, type Followed, type Former, type Known, nextKnown, RestoreCopyView, type RestoreCopyViewProps, type State, type Status, statusOf } from "./restoreCopy.tsx"
import { causeSentence, pressWords, statusLines, when } from "./restoreCopyWords.ts"

const at = "2026-12-30T10:00:00.000Z"
const t0 = Date.parse(at)
const made = "2026-12-29T05:17:00.000Z"
const copy = (over: Partial<Copy> = {}): Copy => ({ id: "20261229T051700-abc123", date: made, bytes: 3_200_000_000, missing: 0, complete: true, problem: null, ...over })
const listOf = (...items: ReadonlyArray<Copy>) => ({ at, total: items.length, items })
const many = (count: number) => Array.from({ length: count }, (_, day) => copy({ id: `c${day}`, date: new Date(t0 - day * 86_400_000).toISOString() }))
const state = (over: Partial<State> = {}): State => ({ available: true, copies: null, pending: null, answer: null, former: null, ...over })
type Answer = NonNullable<State["answer"]>
const answer = (over: Partial<Answer> = {}): Answer => ({ id: "r1", kind: "restore", at, holds: true, copyDate: made, outcome: "done", reason: null, ...over })
const followed: Followed = { id: "r1", kind: "restore", at: t0, before: null, waited: 0 }
const minute = 60_000
const former = (over: Partial<Former> = {}): Former => ({ kind: "restore", copyDate: made, at, ...over })

describe("where a request of the restore stands", () => {
  const wish = (taken: boolean) => state({ pending: { id: "r1", kind: "restore", at, taken } })

  it("tells an unfollowed restore or way back only when it was interrupted, came to nothing and is still true", () => {
    const idle = { kind: "idle" } as const
    const over = { outcome: "returned", reason: "interrupted" } as const
    assert.deepStrictEqual(statusOf(undefined, undefined, t0), idle)
    // Every other cause is of its moment: "the graph is running" may be read months later. So is an end after which another library came into use.
    for (const other of [{}, { ...over, reason: "graph_running" }, { ...over, outcome: "stuck" }, { ...over, kind: "list" }, { ...over, holds: false }] as const) {
      assert.deepStrictEqual(statusOf(state({ answer: answer(other) }), undefined, t0), idle)
    }
    for (const outcome of ["refused", "returned"] as const) {
      const last = { kind: "last", at, what: "restore", outcome, reason: "interrupted", copyDate: made } as const
      const known = nextKnown({ state: undefined, followed: undefined, status: idle }, state({ answer: answer({ ...over, outcome }) }), t0, 0)
      assert.deepStrictEqual([known.status, known.followed], [last, undefined])
      // It stays while the server does not answer, and the page that has looked for the copies meanwhile hears of it too.
      assert.deepStrictEqual(nextKnown(known, undefined, t0, 0).status, last)
      assert.deepStrictEqual(statusOf(state({ answer: answer({ ...over, outcome }) }), { ...followed, id: "r0", kind: "list" }, t0), last)
    }
  })
  it("follows a request that was cut to its true end, also one that this page has not asked for", () => {
    const start = { state: undefined, followed: undefined, status: { kind: "idle" } } as const
    const cut = nextKnown(start, state({ answer: answer({ outcome: "cut" }) }), t0, 0)
    assert.deepInclude(cut.status, { kind: "ended", outcome: "cut" })
    const away = nextKnown(cut, undefined, t0, 3000)
    assert.deepStrictEqual(away.status, { kind: "closed", what: "restore", long: false })
    assert.deepInclude(nextKnown(away, state({ answer: answer({}) }), t0, 3000).status, { kind: "ended", outcome: "done" })
    assert.deepStrictEqual(nextKnown(start, state({ answer: answer({ kind: "list", outcome: "cut" }) }), t0, 0).status, { kind: "idle" })
    // A page that has listed the copies before, and one whose press got no answer: that press was not taken, and the page says so.
    const listed = { ...start, followed: { ...followed, id: "r0", kind: "list" } } as const
    assert.deepInclude(nextKnown(listed, state({ answer: answer({ outcome: "cut" }) }), t0, 0).status, { kind: "ended", outcome: "cut" })
    const unheard = { ...start, followed: { ...followed, id: null, before: "r1" } } as const
    assert.deepStrictEqual(nextKnown(unheard, state({ answer: answer({ outcome: "cut" }) }), t0, 0).status, { kind: "untold" })
  })
  it("tells a request that nothing has taken, one that is taken, and one that has lain for two minutes", () => {
    assert.deepStrictEqual(statusOf(wish(false), followed, t0 + 30_000), { kind: "waiting", what: "restore" })
    assert.strictEqual(statusOf(wish(false), followed, t0 + 121_000).kind, "untaken")
    assert.strictEqual(statusOf(wish(true), followed, t0 + 600_000).kind, "working")
    assert.strictEqual(statusOf({ ...wish(true), answer: answer({ id: "r0" }) }, followed, t0).kind, "working")       // a former answer is not this one's
  })

  it("says that Knowledge OS is closed while the server does not answer, and after half an hour of that where to look", () => {
    assert.deepStrictEqual(statusOf(undefined, followed, t0), { kind: "closed", what: "restore", long: false })
    let known: Known = { state: state(), followed, status: { kind: "working", what: "restore" } }
    for (let passed = 0; passed < 30; passed++) known = nextKnown(known, undefined, t0, minute)
    assert.deepStrictEqual(known.status, { kind: "closed", what: "restore", long: false })
    // A Mac that slept did not wait, and a clock that was set back takes nothing away.
    assert.strictEqual(nextKnown(known, undefined, t0, -minute).followed?.waited, 30 * minute)
    assert.strictEqual(nextKnown(known, undefined, t0, 600 * minute).followed?.waited, 31 * minute)
    known = nextKnown(known, undefined, t0, 1)
    assert.deepStrictEqual(known.status, { kind: "closed", what: "restore", long: true })
    known = nextKnown(known, wish(true), t0, minute)
    assert.strictEqual(known.followed?.waited, 0)         // it has answered
    assert.deepStrictEqual(nextKnown(known, undefined, t0, 3000).status, { kind: "closed", what: "restore", long: false })
  })

  it("tells a server that does not know this workspace from one that is closed, and goes on when it knows it again", () => {
    const last: Known = { state: state(), followed, status: { kind: "closed", what: "restore", long: true } }
    const gone = nextKnown(last, "gone", t0, 0)
    assert.deepStrictEqual(gone, { state: last.state, followed, status: { kind: "gone", restored: true } })
    assert.deepStrictEqual(statusOf("gone", { ...followed, kind: "back" }, t0), { kind: "gone", restored: false })
    assert.deepStrictEqual(statusOf("gone", undefined, t0), { kind: "gone", restored: false })
    assert.strictEqual(nextKnown(gone, state({ answer: answer({ id: "r2", kind: "back" }) }), t0, 0).status.kind, "idle")
  })

  it("ends as the agent has written it, and lets go of a request of which nothing is left", () => {
    for (const outcome of ["done", "refused", "returned", "stuck", "cut"] as const) {
      assert.deepStrictEqual(statusOf(state({ answer: answer({ outcome, reason: "io_error" }) }), followed, t0), { kind: "ended", what: "restore", outcome, reason: "io_error", copyDate: made })
    }
    assert.strictEqual(statusOf(state(), followed, t0).kind, "idle")
    // Another page has looked for the copies since: that is no end of a restore.
    assert.strictEqual(statusOf(state({ answer: answer({ id: "r2", kind: "list" }) }), followed, t0).kind, "idle")
    assert.strictEqual(statusOf(state({ answer: answer({ id: "r2", outcome: "refused" }) }), followed, t0).kind, "ended")
  })

  it("does not take a list that can't be read for a library without copies", () => {
    const list = { ...followed, kind: "list" } as const
    const done = answer({ kind: "list", copyDate: null })
    assert.include(statusOf(state({ answer: done }), list, t0), { outcome: "refused", reason: null })
    assert.include(statusOf(state({ answer: done, copies: listOf() }), list, t0), { outcome: "done" })
  })

  it("learns after a press without an answer whether it was taken", () => {
    const pressed: Followed = { id: null, kind: "restore", at: t0, before: "r0", waited: 0 }
    assert.strictEqual(statusOf(undefined, pressed, t0).kind, "silent")
    assert.strictEqual(statusOf(state({ answer: answer({ id: "r0" }) }), pressed, t0).kind, "untold")
    assert.strictEqual(statusOf(state(), pressed, t0).kind, "untold")
    assert.strictEqual(statusOf(wish(true), pressed, t0).kind, "working")
    assert.strictEqual(statusOf(state({ answer: answer() }), pressed, t0).kind, "ended")
  })

  it("keeps what it knows while the server is away, and takes up a request of another page or from before a reload", () => {
    const last: Known = { state: state({ copies: listOf(copy()) }), followed, status: { kind: "working", what: "restore" } }
    assert.deepStrictEqual(nextKnown(last, undefined, t0, 0), { state: last.state, followed, status: { kind: "closed", what: "restore", long: false } })
    const idle: Known = { state: state(), followed: undefined, status: { kind: "idle" } }
    const next = nextKnown(idle, wish(true), t0 + 5000, 5000)
    assert.deepStrictEqual(next.followed, followed)
    assert.strictEqual(next.status.kind, "working")
    assert.deepStrictEqual(nextKnown(last, state(), t0, 0), idle)
  })
})

describe("what the page reads of the restore", () => {
  it("takes the server's answer and no odd one", () => {
    const whole = { reason: null, ...state({ copies: listOf(copy(), copy({ bytes: null, missing: null, complete: false, problem: "copy_damaged" })), former: former(), answer: answer() }) }
    assert.strictEqual(decodeState(whole)._tag, "Some")
    assert.strictEqual(decodeState({ ...whole, pending: { id: "bad id!", kind: "list", at, taken: false } })._tag, "None")
    assert.strictEqual(decodeState({ ...whole, answer: { ...answer(), outcome: "perhaps" } })._tag, "None")
    assert.strictEqual(decodeState({})._tag, "None")
  })
})

const codes = ["not_set_up", "pointer_unreadable", "launch_label_unknown", "app_failed", "busy", "copy_not_found", "graph_running", "update_incomplete", "no_former_store",
  "no_former_store_after_failed_update", "not_taken", "interrupted", "disk_away", "disk_refused", "disk_silent", "disk_rights", "no_room", "copies_away", "copy_damaged",
  "copy_unreadable", "copy_not_read", "copy_of_another_form", "copy_newer_than_app", "copy_version_unknown", "former_store_newer", "former_store_version_unknown", "store_missing",
  "place_missing", "insufficient_space", "app_not_running", "restore_check_failed", "app_not_started", "store_in_use", "port_in_use", "stop_not_proved", "io_error", "unexpected"]

describe("the words of the restore", () => {
  it("has a sentence of its own for every code, without the code", () => {
    for (const code of codes) {
      const words = causeSentence(code)
      assert.notInclude(words, "in brackets", code)
      assert.notMatch(words, /[a-z]_[a-z]/, code)
      assert.match(words, /^[A-Zm].*\.$/, code)
    }
    assert.include(causeSentence("weird_code"), "whoever helps you (weird_code).")
    assert.notInclude(causeSentence("toString"), "native")
    assert.include(causeSentence(null), "not recorded")
    // The library is written on this Mac; the disk of the copies has another sentence for being full.
    assert.include(causeSentence("insufficient_space"), "This Mac hasn't enough free space")
    assert.include(causeSentence("no_room"), "The disk with the copies is full")
  })

  it("names a refused press by its cause, and the other failures plainly", () => {
    assert.include(pressWords(422, "graph_running", false), "Nothing was started. The graph is running")
    assert.include(pressWords(409, "busy", false), "Nothing was started. An update, a copy or another request is at work.")
    assert.include(pressWords(409, undefined, true), "Reload the page")
    // The press that a request which was cut asks for, and a disk too full for one small file: neither is about the room for a library.
    assert.include(pressWords(409, "busy", true), "is being looked at now")
    assert.strictEqual(pressWords(422, "insufficient_space", false), "Nothing was started: this Mac's own disk is full. Free some space on it, then press again.")
    assert.include(pressWords(503, "unavailable", false), "did not answer")
    assert.strictEqual(pressWords(400, "invalid_input", false), "The request was not accepted.")
  })

  const ended = (over: Partial<Extract<Status, { kind: "ended" }>> = {}, replaced = false) =>
    statusLines({ kind: "ended", what: "restore", outcome: "done", reason: null, copyDate: made, ...over }, replaced).join(" ")

  it("says after a restore what stands at the top of the page, and after a way back to reload first", () => {
    assert.strictEqual(ended({}, true), `The library is as it was on ${when(made)}. This browser still holds the former one: press “Load restored history” at the top of the page.`)
    assert.include(ended({}, false), "If “Load restored history” appears at the top of the page, press it")
    // The page has stopped since the restore, and its copy may be of the library that is back: the press would delete it for nothing.
    for (const replaced of [true, false]) assert.include(ended({ what: "back", copyDate: null }, replaced), "The library that was in use before is in use again. Reload this page.")
  })

  it("names the request before an end that this page has not followed", () => {
    const last = (over: object) => statusLines({ kind: "last", at, what: "restore", outcome: "returned", reason: "interrupted", copyDate: made, ...over }, false).join(" ")
    assert.strictEqual(last({}), `The last restore, from the copy of ${when(made)}, was asked for on ${when(at)}. The copy was not restored: the library you had is in use again. `
      + "It was interrupted, for example because this Mac went off. Try again.")
    assert.isTrue(last({ outcome: "refused", copyDate: null }).startsWith(`The last restore was asked for on ${when(at)}. Nothing was changed.`))
    assert.isTrue(last({ what: "back", copyDate: null }).startsWith(`The change to the other library was last asked for on ${when(at)}. The library was not changed`))
  })

  it("adds «Состояние» when Knowledge OS stays closed for long, and says of a workspace that is gone where its data is", () => {
    for (const what of ["list", "restore", "back"] as const) {
      const [short, long] = [false, true].map((long) => statusLines({ kind: "closed", what, long }, false))
      assert.strictEqual(short!.length, 1)
      assert.strictEqual(long![0], short![0])
      assert.include(long![1], "Open «Состояние» in the folder “Knowledge OS” in your home folder")
      assert.strictEqual(long![1]!.includes("A large library can take longer."), what !== "list")
    }
    assert.include(statusLines({ kind: "closed", what: "restore", long: true }, false)[1], "it says whether the restore still goes on.")
    assert.strictEqual(statusLines({ kind: "silent", long: false }, false).length, 1)
    assert.include(statusLines({ kind: "silent", long: true }, false)[1], "«Состояние»")
    assert.strictEqual(statusLines({ kind: "gone", restored: true }, false).join(" "), "Knowledge OS is open again. This workspace is not in the copy: it was made later. "
      + "Its data is kept on this Mac, in the library of before. If you need it, open the main page and go back to that library there.")
    assert.notInclude(statusLines({ kind: "gone", restored: false }, false).join(" "), "the copy")
  })

  it("says of every other end what is in use now and why", () => {
    assert.strictEqual(ended({ outcome: "refused", reason: "disk_away" }).startsWith("Nothing was changed. The disk with the copies isn't connected."), true)
    assert.include(ended({ outcome: "returned", reason: "restore_check_failed" }), "the library you had is in use again. Knowledge OS did not pass its check")
    // Read while the restore is open, and also when «Состояние» has put it right and says nothing of it any more.
    assert.include(ended({ outcome: "stuck", reason: "io_error" }), "in your home folder. If it speaks of a restore, do what it says. If not, that has been put right since: reload this page")
    assert.include(ended({ outcome: "cut" }), "was interrupted, for example because this Mac went off. Nothing is lost. Press “Restore from a copy” to have it looked at now, or wait")
    assert.include(ended({ what: "list", outcome: "refused", reason: "disk_away" }), "The copies could not be listed. The disk")
    assert.strictEqual(ended({ what: "list" }), "")
  })
})

const noop = () => {}
const view = (over: Partial<RestoreCopyViewProps> = {}) => renderToString(() => createComponent(RestoreCopyView, {
  state: state(), place: { kind: "closed" }, status: { kind: "idle" }, note: "", busy: false, replaced: false,
  onLook: noop, onAll: noop, onClose: noop, onCancel: noop, onPick: noop, onRestore: noop, onAskBack: noop, onBack: noop, ...over
}))
const text = (html: string) => html.replace(/<!--[^>]*-->/g, "").replace(/<[^>]*>/g, " ").replace(/&#x27;/g, "'").replace(/&nbsp;/g, " ").replace(/\s+/g, " ")
const buttons = (html: string) => [...html.matchAll(/<button.*?<\/button>/gs)].map(([button]) => ({ name: text(button).trim(), off: button.includes('aria-disabled="true"') }))
const names = (html: string) => buttons(html).map(({ name }) => name)

describe("the restore in Storage and backup", () => {
  it("offers to look for the copies and says what a restore is", () => {
    const html = view()
    assert.include(text(html), "Bring the whole library back to how it was when a copy was made.")
    assert.deepStrictEqual(names(html), ["Restore from a copy"])
    assert.include(html, 'role="status"')
  })

  it("lists each copy with its size and what it lacks, and the reason in place of the button where it can't be restored", () => {
    const items = [copy({ missing: 2, complete: false }), copy({ id: "c2", bytes: 40_000_000, complete: false }), copy({ id: "c3", bytes: null, missing: null, complete: false, problem: "copy_damaged" })]
    const html = view({ state: state({ copies: listOf(...items) }), place: { kind: "list", all: false } })
    const words = text(html)
    assert.include(words, `${when(made)} · 3.2 GB · lacks 2 original files`)
    assert.include(words, "· 40 MB · may lack some original files")
    assert.include(words, "· This copy is damaged and can't be restored.")
    assert.include(html, `aria-label="Restore this copy: ${when(made)}"`)
    assert.deepStrictEqual(names(html), ["Restore this copy", "Restore this copy", "Look again", "Close"])
  })

  it("shows the newest ten at first, and says when there are more than the list holds", () => {
    const copies = { ...listOf(...many(12)), total: 250 }
    const few = view({ state: state({ copies }), place: { kind: "list", all: false } })
    assert.strictEqual(names(few).filter((name) => name === "Restore this copy").length, 10)
    assert.include(names(few), "Show all 12 copies")
    const all = view({ state: state({ copies }), place: { kind: "list", all: true } })
    assert.strictEqual(names(all).filter((name) => name === "Restore this copy").length, 12)
    assert.notInclude(names(all).join(), "Show all")
    assert.include(text(all), "These are the newest 12 of 250 copies.")
  })

  it("says that there are no copies yet", () => {
    const html = view({ state: state({ copies: listOf() }), place: { kind: "list", all: false } })
    assert.include(text(html), "There are no copies yet.")
    assert.deepStrictEqual(names(html), ["Look again", "Close"])
  })

  it("asks in the place of the list before a restore, with all that follows from it", () => {
    const html = view({ state: state({ copies: listOf(copy()) }), place: { kind: "restore", copy: copy({ missing: 1 }), all: false } })
    const words = text(html)
    for (const part of [`The whole library, in all workspaces, goes back to how it was on ${when(made)}. What was added or changed since then is not in it.`,
      "Workspaces made since then leave the list. What is in them stays in the library of now.",
      "Files deleted since then are there again, and so are consents withdrawn since then", "This copy lacks 1 original file.", "Knowledge OS closes and opens again by itself.",
      "The library of now stays on this Mac, and this place then offers the way back to it.", "Changes typed in another browser or on another device that were not sent yet can be lost."]) {
      assert.include(words, part)
    }
    assert.notInclude(words, "no longer be opened")
    assert.deepStrictEqual(names(html), ["Restore", "Cancel"])
  })

  it("says before another restore which library can then not be opened from here, and how to keep the way to it", () => {
    const place = { kind: "restore", copy: copy(), all: false } as const
    const words = (kind: Former["kind"]) => text(view({ state: state({ copies: listOf(copy()), former: former({ kind }) }), place }))
    assert.include(words("restore"), `The library from before ${when(at)} can then no longer be opened from this page. To keep the way to it, cancel and go back to it first.`)
    // After a way back that is the restored library, which hardly anybody misses.
    assert.include(words("back"), `The other library, which was in use until ${when(at)}, can then no longer be opened from this page. If you still need it, cancel and open it first.`)
  })

  it("leads from a workspace that is gone to the main page, past the router", () => {
    const html = view({ status: { kind: "gone", restored: true } })
    assert.match(html, /<a[^>]*href="\/models"[^>]*rel="external"[^>]*>Open the main page<\/a>/)
    assert.notInclude(view({ status: { kind: "closed", what: "restore", long: true } }), "main page")
  })

  it("offers the way back after a restore and asks first there too", () => {
    const html = view({ state: state({ former: former() }) })
    assert.include(text(html), `This library was restored on ${when(at)} from the copy of ${when(made)}.`)
    assert.deepStrictEqual(names(html), ["Restore from a copy", "Go back to the library before that"])
    const asked = view({ state: state({ former: former() }), place: { kind: "back", former: former() } })
    assert.include(text(asked), `What was added or changed since ${when(at)} is not in the library before that. It stays on this Mac, and this place then leads back to it.`)
    assert.deepStrictEqual(names(asked), ["Restore from a copy", "Go back", "Cancel"])
    const other = former({ kind: "back", copyDate: null })
    const after = view({ state: state({ former: other }) })
    assert.include(text(after), `You went back to this library on ${when(at)}.`)
    assert.deepStrictEqual(names(after), ["Restore from a copy", "Open the other library again"])
    const again = view({ state: state({ former: other }), place: { kind: "back", former: other } })
    assert.include(text(again), `This opens the library that was in use until ${when(at)}. What was added or changed since then is not in it.`)
    assert.deepStrictEqual(names(again), ["Restore from a copy", "Open it", "Cancel"])
  })

  it("has every press off while a request goes on, and on again when it has ended", () => {
    const places: ReadonlyArray<RestoreCopyViewProps["place"]> = [{ kind: "closed" }, { kind: "list", all: false }, { kind: "restore", copy: copy(), all: false }, { kind: "back", former: former() }]
    const free = ["Cancel", "Close"]
    const off = (over: Partial<RestoreCopyViewProps>) => places.flatMap((place) => buttons(view({ state: state({ copies: listOf(copy()), former: former() }), place, ...over })))
      .filter(({ name }) => !free.includes(name)).map((button) => button.off)
    const running: ReadonlyArray<Status> = [{ kind: "silent", long: false }, { kind: "closed", what: "restore", long: true }, { kind: "gone", restored: true },
      ...(["waiting", "working", "untaken"] as const).map((kind) => ({ kind, what: "restore" as const }))]
    for (const status of running) assert.notInclude(off({ status }), false, status.kind)
    assert.notInclude(off({ busy: true }), false)
    const end = { what: "restore", outcome: "refused", reason: "disk_away", copyDate: made } as const
    for (const status of [{ kind: "ended", ...end }, { kind: "last", at, ...end }] as const) assert.notInclude(off({ status }), true)
  })

  it("shows what a refused press says over what became of the request before it", () => {
    const words = text(view({ status: { kind: "ended", what: "restore", outcome: "done", reason: null, copyDate: made }, note: pressWords(422, "graph_running", false) }))
    assert.include(words, "The graph is running")
    assert.notInclude(words, "The library is as it was")
  })
})
