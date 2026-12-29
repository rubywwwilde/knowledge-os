import { assert, describe, it, vi } from "@effect/vitest"
import { descriptionStatus, enrichAgainOffer, askEnrichAgain, createEnrichAgainButton, enrichAgainLimit, enrichAgainSilent, createNoteController, cutNote, fetchNote, noteLimit, noteRemark, noteRetry, noteShown, type NoteDeps, noteViewOf, wantsNote } from "./noteSource.ts"
import { type Processing, processingStates, type Seen } from "./processingWords.ts"

const contentId = `sha256:${"ab".repeat(32)}`
const reply = (body: unknown, status = 200) => async () => Response.json(body, { status })

describe("a note from the server", () => {
  it("is the asked version's, with its digest", async () => {
    const result = await fetchNote(contentId, "d1", reply({ contentId, sha256: "d1", markdown: "# A" }))
    assert.deepStrictEqual(result, { kind: "note", markdown: "# A", sha256: "d1" })
  })

  it("is never shown when the answer names another content", async () => {
    const result = await fetchNote(contentId, undefined, reply({ contentId: "sha256:other", sha256: "d1", markdown: "x" }))
    assert.strictEqual(result.kind, "error")
  })

  it("is never shown when its digest isn't the one the state named", async () => {
    const result = await fetchNote(contentId, "d1", reply({ contentId, sha256: "d2", markdown: "x" }))
    assert.strictEqual(result.kind, "error")
  })

  it("is absent on a 404 and an error on a failure or an unreachable server", async () => {
    assert.strictEqual((await fetchNote(contentId, undefined, reply({ message: "no" }, 404))).kind, "absent")
    assert.strictEqual((await fetchNote(contentId, undefined, reply({ message: "no" }, 503))).kind, "error")
    const down = await fetchNote(contentId, undefined, async () => {
      throw new Error("down")
    })
    assert.strictEqual(down.kind, "error")
  })

  it("is asked when the state names a note other than the shown one, and once for a not supported version", () => {
    assert.strictEqual(wantsNote({ state: "ready", note: true, noteSha256: "d1" }, undefined, false), true)
    assert.strictEqual(wantsNote({ state: "ready", note: true, noteSha256: "d1" }, "d1", false), false)
    assert.strictEqual(wantsNote({ state: "enriching", note: true, noteSha256: "d2" }, "d1", false), true)
    assert.strictEqual(wantsNote({ state: "not_watched", why: "not_watched", note: false }, undefined, false), true)
    assert.strictEqual(wantsNote({ state: "not_watched", why: "not_watched", note: false }, undefined, true), false)
    // A kind of file the app doesn't read has no note, so nothing is asked.
    assert.strictEqual(wantsNote({ state: "not_supported", why: "not_a_candidate", note: false }, undefined, false), false)
    assert.strictEqual(wantsNote({ state: "not_supported", why: "blob_unreadable", note: false }, undefined, false), false)
    assert.strictEqual(wantsNote({ state: "queued", note: false }, undefined, false), false)
  })
})

describe("a note that the server never sends", () => {
  it("ends as an error after the limit", async () => {
    vi.useFakeTimers()
    try {
      const pending = fetchNote(contentId, undefined, () => new Promise<Response>(() => {}))
      await vi.advanceTimersByTimeAsync(noteLimit)
      assert.strictEqual((await pending).kind, "error")
    } finally {
      vi.useRealTimers()
    }
  })
})

describe("the part of a note shown", () => {
  it("is the whole of a short note and the first 2,000,000 characters of a longer one", () => {
    assert.deepStrictEqual(cutNote("abc"), { text: "abc", more: undefined })
    const cut = cutNote("x".repeat(noteShown + 5))
    assert.strictEqual(cut.text.length, noteShown)
    assert.strictEqual(cut.more, "The first 2,000,000 characters of 2,000,005.")
  })
})

const processing = (patch: Partial<Processing> = {}): Processing => ({
  contentId,
  state: "ready",
  final: true,
  note: true,
  noteSha256: "d1",
  ...patch
})

// A fake server for notes: what each request gets, in order, and the requests made.
const controllerWorld = (replies: Array<() => Promise<Response>>) => {
  const control = { hidden: false }
  let show: () => void = () => {}
  const asked: Array<string> = []
  const deps: NoteDeps = {
    fetch: (input) => {
      asked.push(input)
      const next = replies.length > 1 ? replies.shift()! : replies[0]!
      return next()
    },
    setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
    clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
    hidden: () => control.hidden,
    onVisible: (callback) => {
      show = callback
      return () => {}
    }
  }
  let changes = 0
  const controller = createNoteController(contentId, deps, () => changes++)
  return { controller, asked, control, show: () => show(), changes: () => changes }
}

const noteReply = (sha256: string, markdown = "# A", id = contentId) => async () => Response.json({ contentId: id, sha256, markdown })
const failing = (status = 502) => async () => Response.json({ message: "no" }, { status })

describe("the fetching of a note", () => {
  it("shows the note after a failure and a retry 10 s later, for a version that is ready already", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([failing(503), noteReply("d1")])
      world.controller.update(processing())
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.controller.failure(), "error")
      assert.isUndefined(world.controller.note())
      // New answers of the store in between don't bring it sooner.
      world.controller.update(processing())
      await vi.advanceTimersByTimeAsync(noteRetry - 1)
      assert.strictEqual(world.asked.length, 1)
      await vi.advanceTimersByTimeAsync(1)
      assert.strictEqual(world.asked.length, 2)
      assert.strictEqual(world.controller.note()?.sha256, "d1")
      assert.isUndefined(world.controller.failure())
    } finally {
      vi.useRealTimers()
    }
  })

  it("fetches at most once per 10 s while a version is enriching and the server keeps failing", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([failing(502)])
      for (let second = 0; second < 30; second++) {
        world.controller.update(processing({ state: "enriching", final: false, noteSha256: "d1" }))
        await vi.advanceTimersByTimeAsync(1000)
      }
      // At 0 s, 10 s, 20 s and 30 s: one in each 10 s, not one in each 2 s poll.
      assert.strictEqual(world.asked.length, 4)
    } finally {
      vi.useRealTimers()
    }
  })

  it("doesn't fetch a digest it shows, and fetches the next one when the state names it", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([noteReply("d1"), noteReply("d2", "# B")])
      world.controller.update(processing({ state: "enriching", final: false }))
      await vi.advanceTimersByTimeAsync(0)
      world.controller.update(processing({ state: "enriching", final: false }))
      world.controller.update(processing({ state: "enriching", final: false }))
      await vi.advanceTimersByTimeAsync(5000)
      assert.strictEqual(world.asked.length, 1)
      world.controller.update(processing({ noteSha256: "d2" }))
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.asked.length, 2)
      assert.strictEqual(world.controller.note()?.markdown, "# B")
    } finally {
      vi.useRealTimers()
    }
  })

  it("shows the new note when a version goes ready, then enriching on the base, then ready on a new digest (SPEC-050, 2026-12-15)", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([noteReply("d1", "# Old"), noteReply("d2", "# New")])
      world.controller.update(processing({ state: "ready", final: true, noteSha256: "d1" }))
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.controller.note()?.markdown, "# Old")
      // Described again elsewhere: the state is enriching on the same base note, which is not fetched twice.
      world.controller.update(processing({ state: "enriching", final: false, noteSha256: "d1" }))
      await vi.advanceTimersByTimeAsync(5000)
      assert.strictEqual(world.asked.length, 1)
      assert.strictEqual(world.controller.note()?.markdown, "# Old")
      // Ready again on the note the description made: it is fetched, and the panel ends on it.
      world.controller.update(processing({ state: "ready", final: true, noteSha256: "d2" }))
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.asked.length, 2)
      assert.strictEqual(world.controller.note()?.sha256, "d2")
      assert.strictEqual(world.controller.note()?.markdown, "# New")
    } finally {
      vi.useRealTimers()
    }
  })

  it("keeps the note shown when the newer one can't be read, and says so through its failure", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([noteReply("d1"), failing(502)])
      world.controller.update(processing({ state: "enriching", final: false }))
      await vi.advanceTimersByTimeAsync(0)
      world.controller.update(processing({ noteSha256: "d2" }))
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.controller.note()?.sha256, "d1")
      assert.strictEqual(world.controller.failure(), "error")
    } finally {
      vi.useRealTimers()
    }
  })

  it("refuses an answer for another content or another digest, and tries again later", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([noteReply("d1", "x", "sha256:other"), noteReply("d9"), noteReply("d1")])
      world.controller.update(processing())
      await vi.advanceTimersByTimeAsync(0)
      assert.isUndefined(world.controller.note())
      await vi.advanceTimersByTimeAsync(noteRetry)
      assert.isUndefined(world.controller.note())
      await vi.advanceTimersByTimeAsync(noteRetry)
      assert.strictEqual(world.controller.note()?.sha256, "d1")
    } finally {
      vi.useRealTimers()
    }
  })

  it("retries a 404 while the state says a note exists, but not one for a version that isn't watched", async () => {
    vi.useFakeTimers()
    try {
      const exists = controllerWorld([failing(404), noteReply("d1")])
      exists.controller.update(processing())
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(exists.controller.failure(), "absent")
      await vi.advanceTimersByTimeAsync(noteRetry)
      assert.strictEqual(exists.controller.note()?.sha256, "d1")

      const gone = controllerWorld([failing(404)])
      const unwatched = processing({ state: "not_watched", why: "not_watched", final: false, note: false })
      gone.controller.update({ contentId, state: unwatched.state, why: "not_watched", final: false, note: false })
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(60_000)
      assert.strictEqual(gone.asked.length, 1)
    } finally {
      vi.useRealTimers()
    }
  })

  it("retries a failed fetch for a version that isn't watched, and asks nothing for a file it doesn't read", async () => {
    vi.useFakeTimers()
    try {
      const gone = controllerWorld([failing(502), noteReply("d1")])
      gone.controller.update({ contentId, state: "not_watched", why: "not_watched", final: false, note: false })
      await vi.advanceTimersByTimeAsync(noteRetry + 10)
      assert.strictEqual(gone.asked.length, 2)
      const unread = controllerWorld([noteReply("d1")])
      unread.controller.update({ contentId, state: "not_supported", why: "not_a_candidate", final: true, note: false })
      await vi.advanceTimersByTimeAsync(30_000)
      assert.strictEqual(unread.asked.length, 0)
    } finally {
      vi.useRealTimers()
    }
  })

  it("waits for the tab to be visible before a retry", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([failing(502), noteReply("d1")])
      world.controller.update(processing())
      await vi.advanceTimersByTimeAsync(0)
      world.control.hidden = true
      await vi.advanceTimersByTimeAsync(noteRetry + 5000)
      assert.strictEqual(world.asked.length, 1)
      world.control.hidden = false
      world.show()
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.asked.length, 2)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe("an in-flight fetch of a panel that goes", () => {
  it("is aborted when the panel goes, and its late answer is ignored", async () => {
    vi.useFakeTimers()
    try {
      let release: () => void = () => {}
      const world = controllerWorld([() => new Promise<Response>((resolve) => {
        release = () => resolve(Response.json({ contentId, sha256: "d1", markdown: "# A" }))
      })])
      world.controller.update(processing())
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.asked.length, 1)
      const before = world.changes()
      world.controller.dispose()
      release()
      await vi.advanceTimersByTimeAsync(noteRetry * 2)
      assert.isUndefined(world.controller.note())
      assert.strictEqual(world.changes(), before)
      assert.strictEqual(world.asked.length, 1)
    } finally {
      vi.useRealTimers()
    }
  })

  it("aborts the request's signal when it is cancelled", async () => {
    let seen: AbortSignal | undefined
    const cancel = new AbortController()
    const pending = fetchNote(contentId, undefined, (_input, signal) => {
      seen = signal
      return new Promise<Response>(() => {})
    }, noteLimit, undefined, cancel.signal)
    cancel.abort()
    assert.strictEqual((await pending).kind, "error")
    assert.strictEqual(seen?.aborted, true)
  })
})

const seenOf = (patch: Partial<Processing> | undefined, failed = false): Seen => ({
  processing: patch === undefined ? undefined : { contentId, state: "ready", final: true, note: false, ...patch },
  pipeline: undefined,
  failed
})
const aNote = { markdown: "# A", sha256: "d1" }

describe("what the panel shows", () => {
  it("is waiting before the store's first answer, and an error when requests fail with none", () => {
    assert.strictEqual(noteViewOf(seenOf(undefined), undefined, undefined).status, "waiting")
    assert.strictEqual(noteViewOf(seenOf(undefined, true), undefined, undefined).status, "error")
  })

  it("keeps a note shown in the states that keep it, and drops it in the others", () => {
    const keeping = ["enriching", "ready", "ready_base", "not_watched", "unavailable"]
    for (const state of processingStates) {
      const view = noteViewOf(seenOf({ state, note: false }), aNote, undefined)
      assert.strictEqual(view.status === "shown", keeping.includes(state), state)
    }
  })

  it("keeps the note from before while the file is read again, and says so", () => {
    for (const state of ["queued", "converting"] as const) {
      const view = noteViewOf(seenOf({ state, note: true, noteSha256: "d1" }), aNote, undefined)
      assert.strictEqual(view.status, "shown", state)
      assert.strictEqual(view.status === "shown" && noteRemark(view), "This file is read again. Until the new text is ready, this is the one from before.")
    }
  })

  it("shows the state's sentence and no note in every state when no note is shown", () => {
    for (const state of processingStates) {
      const view = noteViewOf(seenOf({ state, note: false, final: state === "ready" }), undefined, undefined)
      assert.strictEqual(view.status, "none", state)
    }
  })

  it("waits for a note the state says exists, and says it isn't there after a 404", () => {
    const state = seenOf({ state: "ready", note: true, noteSha256: "d1" })
    assert.strictEqual(noteViewOf(state, undefined, undefined).status, "waiting")
    assert.strictEqual(noteViewOf(state, undefined, "absent").status, "none")
  })

  it("shows the read error with no note shown, and the remark when a newer note can't be read", () => {
    const state = seenOf({ state: "ready", note: true, noteSha256: "d2" })
    const error = noteViewOf(state, undefined, "error")
    assert.strictEqual(error.status, "error")
    assert.strictEqual(error.status === "error" && error.message, "The note couldn't be read from the server. Asked again shortly.")
    const newer = noteViewOf(state, aNote, "error")
    assert.strictEqual(newer.status === "shown" && newer.remark, "The newer note couldn't be read yet; asked again shortly.")
    // The same digest as shown: nothing newer to be sorry about.
    const same = noteViewOf(seenOf({ state: "ready", note: true, noteSha256: "d1" }), aNote, "error")
    assert.strictEqual(same.status === "shown" && same.remark, undefined)
  })

  it("treats a version that isn't watched, with and without a note", () => {
    const gone = seenOf({ state: "not_watched", why: "not_watched", final: false })
    assert.strictEqual(noteViewOf(gone, aNote, undefined).status, "shown")
    assert.strictEqual(noteViewOf(gone, undefined, undefined).status, "none")
    // The last note is an extra: a failed read keeps the state's own sentence.
    assert.strictEqual(noteViewOf(gone, undefined, "error").status, "none")
  })

  it("says \"Can't tell now\" for a version that isn't final while requests fail", () => {
    const view = noteViewOf(seenOf({ state: "queued", final: false }, true), undefined, undefined)
    assert.deepStrictEqual(view, { status: "error", message: "The server didn't answer. Asked again shortly." })
  })
})

describe("the last note of a version that isn't watched", () => {
  const unwatched: Processing = { contentId, state: "not_watched", why: "not_watched", final: false, note: false }

  it("isn't asked for while the pipeline isn't ready, and once when it is", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([noteReply("d1")])
      world.controller.update(unwatched, false)
      await vi.advanceTimersByTimeAsync(30_000)
      assert.strictEqual(world.asked.length, 0)
      world.controller.update(unwatched, true)
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.asked.length, 1)
      assert.strictEqual(world.controller.note()?.sha256, "d1")
    } finally {
      vi.useRealTimers()
    }
  })

  it("keeps the state's sentence when the read fails, and shows no error", async () => {
    vi.useFakeTimers()
    try {
      const world = controllerWorld([failing(503)])
      world.controller.update(unwatched, true)
      await vi.advanceTimersByTimeAsync(0)
      assert.strictEqual(world.controller.failure(), "error")
      const view = noteViewOf(
        { processing: unwatched, pipeline: { state: "ready" }, failed: false },
        world.controller.note(),
        world.controller.failure()
      )
      assert.strictEqual(view.status, "none")
      assert.strictEqual(view.status === "none" && view.processing.label, "Not watched")
    } finally {
      vi.useRealTimers()
    }
  })
})

describe("the line under a shown note (SPEC-111 W4)", () => {
  const shownWith = (processing: Processing) => {
    const view = noteViewOf(
      { processing, pipeline: { state: "ready" }, failed: false },
      { markdown: "# A", sha256: "d1" },
      undefined
    )
    assert.strictEqual(view.status, "shown")
    return view as Extract<typeof view, { status: "shown" }>
  }
  const lost = [{ job: "read_pages", reason: "text_incomplete", units: 1 }]
  const ready: Processing = { contentId, state: "ready", final: true, note: true, noteSha256: "d1" }

  it("is the loss sentence alone for a ready note that was not read in full", () => {
    assert.strictEqual(
      noteRemark(shownWith({ ...ready, notRead: lost })),
      "Text is missing from the note in 1 place."
    )
  })

  it("says what the description waits for while it waits for the pictures (SPEC-327 B2.6), and else that it is being enriched", () => {
    const waiting: Processing = { ...ready, state: "enriching", final: false, notRead: lost, readLater: true }
    assert.include(noteRemark(shownWith(waiting)), "The text is ready.")
    assert.include(noteRemark(shownWith(waiting)), "The description follows then, or after the longest wait, by default a day.")
    assert.strictEqual(noteRemark(shownWith({ ...ready, state: "enriching", final: false })), "Enriching; this is the note before enrichment.")
  })

  it("is no line for a ready note with nothing left out", () => {
    assert.strictEqual(noteRemark(shownWith(ready)), undefined)
  })

  it("is the row's tooltip for a note that is not enriched, now with the sentences", () => {
    const line = noteRemark(shownWith({ ...ready, state: "ready_base", why: "model_not_configured", notRead: lost }))
    assert.strictEqual(
      line,
      "Enrichment is not set up on this server, so it isn't enriched. Text is missing from the note in 1 place."
    )
  })
})


describe("Enrich again (SPEC-114, AC-9)", () => {
  const sent: Array<{ input: string; init: RequestInit }> = []
  const recorded = (answer: () => Promise<Response>) => async (input: string, init: RequestInit) => {
    sent.push({ input, init })
    return answer()
  }
  const refusal = { reason: "digest_busy", message: "The file is being processed." }

  it("sends one JSON POST with the file and the content, and takes 202 as accepted", async () => {
    sent.length = 0
    const outcome = await askEnrichAgain("file-1", contentId, recorded(async () => Response.json({ contentId, epoch: 4, acknowledged: true }, { status: 202 })))
    assert.deepStrictEqual(outcome, { kind: "accepted" })
    assert.strictEqual(sent.length, 1)
    assert.strictEqual(sent[0]!.input, "/processing/enrich-again")
    assert.strictEqual(sent[0]!.init.method, "POST")
    assert.deepStrictEqual(JSON.parse(sent[0]!.init.body as string), { fileId: "file-1", contentId })
  })

  it("shows the server's words for a refusal, and a plain line when the answer has none", async () => {
    assert.deepStrictEqual(await askEnrichAgain("f", contentId, reply(refusal, 409)), { kind: "refused", message: refusal.message })
    const bare = await askEnrichAgain("f", contentId, async () => new Response("<html>", { status: 502 }))
    assert.strictEqual(bare.kind, "refused")
  })

  it("is silent when the network fails or nothing answers within 25 s, and aborts the request", async () => {
    assert.strictEqual(enrichAgainLimit, 25_000)
    assert.deepStrictEqual(await askEnrichAgain("f", contentId, async () => { throw new Error("down") }), { kind: "silent" })
    vi.useFakeTimers()
    try {
      let signal: AbortSignal | null | undefined
      const pending = askEnrichAgain("f", contentId, (_input, init) => {
        signal = init.signal
        return new Promise<Response>(() => {})
      })
      await vi.advanceTimersByTimeAsync(24_999)
      assert.isFalse(signal?.aborted)
      await vi.advanceTimersByTimeAsync(2)
      assert.deepStrictEqual(await pending, { kind: "silent" })
      assert.isTrue(signal?.aborted)
    } finally {
      vi.useRealTimers()
    }
  })

  it("holds the button busy until the request and the recheck are done, and ignores a second click meanwhile", async () => {
    const calls: Array<string> = []
    let release: () => void = () => {}
    const button = createEnrichAgainButton("f", contentId, {
      fetch: recorded(async () => { calls.push("post"); return Response.json({ acknowledged: true }, { status: 202 }) }),
      recheck: () => new Promise<void>((resolve) => { calls.push("recheck"); release = resolve })
    }, () => {})
    const first = button.click()
    assert.isTrue(button.busy())
    await button.click()
    await Promise.resolve()
    await new Promise((resolve) => setTimeout(resolve, 0))
    assert.deepStrictEqual(calls, ["post", "recheck"])
    assert.isTrue(button.busy())
    release()
    await first
    assert.isFalse(button.busy())
    assert.isUndefined(button.line())
  })

  it("shows the refusal or the silence as a line, asks for no recheck, and clears the line on the next click", async () => {
    let recheck = 0
    let answer: () => Promise<Response> = reply(refusal, 409)
    const button = createEnrichAgainButton("f", contentId, { fetch: recorded(() => answer()), recheck: async () => { recheck++ } }, () => {})
    await button.click()
    assert.strictEqual(button.line(), refusal.message)
    answer = async () => { throw new Error("down") }
    const second = button.click()
    assert.isUndefined(button.line())
    await second
    assert.strictEqual(button.line(), enrichAgainSilent)
    assert.strictEqual(recheck, 0)
    answer = reply({}, 202)
    await button.click()
    assert.isUndefined(button.line())
    assert.strictEqual(recheck, 1)
  })

  it("carries the flag into the note's processing text only when the server set it", () => {
    const flagged = noteViewOf(seenOf({ state: "ready_base", why: "model_timeout", note: true, noteSha256: "d1", enrichAgain: true } as any), aNote, undefined) as any
    assert.strictEqual(flagged.processing.enrichAgain, true)
    const plain = noteViewOf(seenOf({ state: "ready_base", why: "model_timeout", note: true, noteSha256: "d1" }), aNote, undefined) as any
    assert.notProperty(plain.processing, "enrichAgain")
  })

  it("offers the button, with its tooltip, whenever the flag is on, and not otherwise (the panel reads only this)", () => {
    const flagged = { state: "ready_base", why: "model_timeout", note: true, noteSha256: "d1", enrichAgain: true } as const
    // Flag on, note shown.
    const shown = enrichAgainOffer(noteViewOf(seenOf(flagged), aNote, undefined))
    assert.include(shown?.title ?? "", "from its stored base")
    // Flag off.
    assert.isUndefined(enrichAgainOffer(noteViewOf(seenOf({ ...flagged, enrichAgain: undefined } as any), aNote, undefined)))
    assert.isUndefined(enrichAgainOffer(noteViewOf(seenOf({ state: "ready", note: true, noteSha256: "d1" }), aNote, undefined)))
    // The note could not be read and the flag is on: the button is still offered.
    const unread = noteViewOf(seenOf(flagged), undefined, "error")
    assert.strictEqual(unread.status, "error")
    assert.isDefined(enrichAgainOffer(unread))
    // No answer from the server at all: nothing to offer.
    assert.isUndefined(enrichAgainOffer(noteViewOf(seenOf(undefined, true), undefined, undefined)))
  })

  it("keeps the partial-description sentences for a capped description that is not a recording", () => {
    const capped = { state: "ready", why: "described_capped", note: true, noteSha256: "d1", enrichAgain: true } as const
    assert.include(enrichAgainOffer(noteViewOf(seenOf(capped), aNote, undefined))!.title, "partial description is replaced")
    const recording = enrichAgainOffer(noteViewOf(seenOf({ ...capped, media: true }), aNote, undefined))!.title
    assert.notInclude(recording, "plain base")
    assert.include(recording, "from its stored base")
  })

  it("keeps the note shown, with the waiting sentence in its processing text, while an enrichment asked again has not started", () => {
    const waiting = noteViewOf(seenOf({ state: "queued", why: "enrich_again_waiting", final: false, note: true, noteSha256: "d1" }), aNote, undefined)
    assert.strictEqual(waiting.status, "shown")
    assert.strictEqual(waiting.processing?.title, "Waiting to be enriched again.")
    // A version that is queued for the first time has no note, and hides the one that was shown before it.
    assert.notStrictEqual(noteViewOf(seenOf({ state: "queued", why: "pipeline_queue", final: false, note: false }), aNote, undefined).status, "shown")
  })
})

it("shows the measured count and reason separately from the retry offer", () => {
  const failed = { state: "ready_base", why: "model_timeout", note: true, enrichAgain: true } as const
  const view = (row: Partial<Processing>) => noteViewOf(seenOf(row), aNote, undefined)
  const zero = { epoch: 0, count: 0 }
  const missing = descriptionStatus(view(failed))!
  assert.include(missing, "Description attempts unknown.")
  const observed = view({ ...failed, descriptionAttempts: zero })
  assert.include(descriptionStatus(observed)!, "Enrichment failed")
  assert.include(descriptionStatus(observed)!, "epoch 0 — 0 of 3")
  assert.isDefined(enrichAgainOffer(observed))
  const pending = view({ state: "queued", why: "enrich_again_waiting", descriptionAttempts: { epoch: 3, count: 2 } })
  assert.include(descriptionStatus(pending)!, "previous epoch 3 — 2 of 3")
  assert.isUndefined(enrichAgainOffer(pending))
  const capped = view({ state: "ready", why: "described_capped", descriptionAttempts: zero })
  assert.include(descriptionStatus(capped)!, "spend cap")
  assert.isUndefined(enrichAgainOffer(capped))
  const unreviewed = view({ state: "ready", why: "described_unreviewed", descriptionAttempts: zero })
  assert.include(descriptionStatus(unreviewed)!, "the time ran out before the description was reviewed")
  assert.isUndefined(enrichAgainOffer(unreviewed))
})
