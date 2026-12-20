import { afterEach, assert, beforeEach, describe, it, vi } from "@effect/vitest"
import { createProcessingStore, type ProcessingDeps, ruleNameOf } from "./processing.ts"

const sha = (n: number): string => `sha256:${String(n).padStart(64, "0")}`
const version = (n: number, name = `file-${n}.txt`) => ({ fileId: `file-${n}`, contentId: sha(n), name })

interface Answer {
  readonly state: string
  readonly why?: string
  readonly note?: boolean
  readonly noteSha256?: string
  readonly final?: boolean
}

// A fake server: what each content answers, and whether the pipeline is up or the request fails.
const setup = (answers: Map<string, Answer>, options: { hidden?: boolean } = {}) => {
  const control = { pipeline: { state: "ready" } as { state: string; reason?: string }, fail: false, hidden: options.hidden ?? false }
  const asked: Array<ReadonlyArray<string>> = []
  let onVisible: () => void = () => {}
  const deps: ProcessingDeps = {
    fetch: async (_input, init) => {
      const body = JSON.parse(init.body as string) as { versions: Array<{ contentId: string }> }
      asked.push(body.versions.map((each) => each.contentId))
      if (control.fail) throw new Error("down")
      return Response.json({
        pipeline: control.pipeline,
        versions: body.versions.map((each) => {
          const answer = answers.get(each.contentId) ?? { state: "queued" }
          return {
            contentId: each.contentId,
            state: answer.state,
            final: answer.final ?? ["ready", "ready_base", "not_read", "not_supported"].includes(answer.state),
            note: answer.note ?? false,
            ...(answer.noteSha256 === undefined ? {} : { noteSha256: answer.noteSha256 }),
            ...(answer.why === undefined ? {} : { why: answer.why })
          }
        })
      })
    },
    setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
    clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
    hidden: () => control.hidden,
    onVisible: (callback) => {
      onVisible = callback
      return () => {}
    }
  }
  return { deps, control, asked, show: () => { control.hidden = false; onVisible() } }
}

// After the last request of a test the store is silent until the next sweep, 30 s after the start of the last request that carried or
// answered a terminal version, and then asks exactly once (the sweep after it is another 30 s on).
// The next sweep comes within 30 s of the clock's start and carries one request; the following 28 s are silent.
const sweepAfter = async (world: { readonly asked: ReadonlyArray<ReadonlyArray<string>> }, count: number) => {
  let waited = 0
  while (world.asked.length === count && waited <= 31_000) {
    await vi.advanceTimersByTimeAsync(1000)
    waited += 1000
  }
  assert.strictEqual(world.asked.length, count + 1)
  assert.isAtMost(waited, 30_000)
  await vi.advanceTimersByTimeAsync(28_000)
  assert.strictEqual(world.asked.length, count + 1)
}

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
})

describe("the processing store", () => {
  it("asks once for everything registered within its delay, and counts a version drawn twice", async () => {
    const world = setup(new Map())
    const store = createProcessingStore(world.deps)
    const leave = [store.register(version(1)), store.register(version(1)), store.register(version(2))]
    await vi.advanceTimersByTimeAsync(99)
    assert.strictEqual(world.asked.length, 0)
    await vi.advanceTimersByTimeAsync(2)
    assert.deepStrictEqual(world.asked, [[sha(1), sha(2)]])
    // Left by one of its two places, the version is still registered.
    leave[0]!()
    assert.strictEqual(store.registeredCount(), 2)
    leave[1]!()
    assert.strictEqual(store.registeredCount(), 1)
  })

  it("asks every 2 s while a version is in progress and the pipeline is ready", async () => {
    const world = setup(new Map())
    const store = createProcessingStore(world.deps)
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    await vi.advanceTimersByTimeAsync(2000)
    await vi.advanceTimersByTimeAsync(2000)
    assert.strictEqual(world.asked.length, 3)
  })

  it("asks terminal versions only on the 30 s sweep, and nothing in between", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "ready", note: true }], [sha(2), { state: "queued" }]])
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    store.register(version(1))
    store.register(version(2))
    await vi.advanceTimersByTimeAsync(100)
    await vi.advanceTimersByTimeAsync(2000)
    assert.deepStrictEqual(world.asked, [[sha(1), sha(2)], [sha(2)]])
    answers.set(sha(2), { state: "ready" })
    await vi.advanceTimersByTimeAsync(2000)
    const count = world.asked.length
    await sweepAfter(world, count)
    assert.deepStrictEqual(world.asked.at(-1), [sha(1), sha(2)])
  })

  it.each([true, false])("rechecks an unsupported sibling after a new note (old row drawn: %s)", async (drawn) => {
    const old = version(1, "scan.bin")
    const uploaded = { ...version(2, ""), contentId: old.contentId }
    const answers = new Map<string, Answer>([[old.contentId, { state: "not_supported", why: "unsupported_source" }]])
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    const leave = store.register(old)
    await vi.advanceTimersByTimeAsync(100)
    assert.strictEqual(store.seen(old).processing?.state, "not_supported")
    if (!drawn) leave()

    answers.set(old.contentId, { state: "ready_base", note: true })
    store.register(uploaded)
    await vi.advanceTimersByTimeAsync(1000)
    assert.strictEqual(store.seen(uploaded).processing?.state, "ready_base")
    assert.strictEqual(store.seen(old).processing?.state, "not_supported")
    if (!drawn) store.register(old)
    await vi.advanceTimersByTimeAsync(1000)
    assert.strictEqual(store.seen(old).processing?.state, "ready_base")
    assert.isTrue(store.seen(old).processing?.note)
    assert.strictEqual(world.asked.length, 3)
    await sweepAfter(world, 3)
  })

  it("resumes a sibling recheck that became due after the tab is shown", async () => {
    const old = version(1, "scan.bin")
    const uploaded = { ...version(2, ""), contentId: old.contentId }
    const unsupported = { state: "not_supported", why: "unsupported_source" }
    const ready = { state: "ready_base", note: true }
    const answers = new Map<string, Answer>([[old.contentId, unsupported]])
    const world = setup(answers)
    const store = createProcessingStore({
      ...world.deps,
      fetch: async (input, init) => {
        if (world.asked.length === 2) await new Promise((resolve) => globalThis.setTimeout(resolve, 200))
        return world.deps.fetch(input, init)
      }
    })
    store.register(old)
    await vi.advanceTimersByTimeAsync(100)
    answers.set(old.contentId, ready)
    store.register(uploaded)
    await vi.advanceTimersByTimeAsync(2000)
    // The recheck is in flight. Its still-unsupported reply arrives while the tab is hidden.
    world.control.hidden = true
    answers.set(old.contentId, unsupported)
    await vi.advanceTimersByTimeAsync(1200)
    world.show()
    assert.strictEqual(store.seen(old).processing?.state, "not_supported")
    answers.set(old.contentId, ready)
    await vi.advanceTimersByTimeAsync(1000)
    assert.strictEqual(store.seen(old).processing?.state, "ready_base")
    // Shown again, the sweep is due at once: the request that resumes the recheck carries the terminal sibling too, and the
    // recheck that answered still-unsupported is asked once more.
    assert.deepStrictEqual(world.asked.map((each) => each.length), [1, 1, 1, 2])
  })

  it("keeps a terminal answer through an unavailable pipeline and a failed request", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "ready" }], [sha(2), { state: "queued" }]])
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    store.register(version(1))
    store.register(version(2))
    await vi.advanceTimersByTimeAsync(100)
    world.control.fail = true
    await vi.advanceTimersByTimeAsync(2000)
    assert.strictEqual(store.seen(version(1)).processing?.state, "ready")
    assert.strictEqual(store.seen(version(2)).failed, true)
    // The ready one isn't asked again; the other is retried after 10 s.
    const count = world.asked.length
    await vi.advanceTimersByTimeAsync(9000)
    assert.strictEqual(world.asked.length, count)
    await vi.advanceTimersByTimeAsync(1000)
    assert.strictEqual(world.asked.length, count + 1)
    assert.deepStrictEqual(world.asked.at(-1), [sha(2)])
    // The ready one rides on the request at its sweep, 30 s after the first, and keeps "Ready" while the other still fails.
    await vi.advanceTimersByTimeAsync(21_000)
    assert.deepStrictEqual(world.asked.at(-1), [sha(2), sha(1)])
    assert.strictEqual(store.seen(version(1)).processing?.state, "ready")
  })

  it("slows to 10 s while the pipeline is down, and resumes at once on a new registration", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "unavailable", why: "pipeline_down" }]])
    const world = setup(answers)
    world.control.pipeline = { state: "down", reason: "startup_timeout" }
    const store = createProcessingStore(world.deps)
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    assert.strictEqual(world.asked.length, 1)
    await vi.advanceTimersByTimeAsync(9999)
    assert.strictEqual(world.asked.length, 1)
    await vi.advanceTimersByTimeAsync(1)
    assert.strictEqual(world.asked.length, 2)
    store.register(version(2))
    // Not before a second after the last start, and not at the 10 s poll.
    await vi.advanceTimersByTimeAsync(1000)
    assert.strictEqual(world.asked.length, 3)
  })

  it("asks nothing while the document is hidden, and once as it becomes visible", async () => {
    const world = setup(new Map(), { hidden: true })
    const store = createProcessingStore(world.deps)
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(30_000)
    assert.strictEqual(world.asked.length, 0)
    world.show()
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(world.asked.length, 1)
  })

  it("splits a set above 200 versions into requests of at most 200", async () => {
    const world = setup(new Map())
    const store = createProcessingStore(world.deps)
    for (let n = 0; n < 450; n++) store.register(version(n))
    await vi.advanceTimersByTimeAsync(3000)
    assert.isTrue(world.asked.every((each) => each.length <= 200))
    // Every version is named within the first three requests, none left behind the others.
    assert.strictEqual(new Set(world.asked.slice(0, 3).flat()).size, 450)
  })

  it("treats an answer for another content than asked as a failed request", async () => {
    const world = setup(new Map())
    const original = world.deps.fetch
    const store = createProcessingStore({
      ...world.deps,
      fetch: async (input, init) => {
        const response = await original(input, init)
        const body = await response.json() as { versions: Array<{ contentId: string }> }
        body.versions[0]!.contentId = sha(99)
        return Response.json(body)
      }
    })
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    assert.strictEqual(store.seen(version(1)).processing, undefined)
    assert.strictEqual(store.seen(version(1)).failed, true)
  })

  it("takes a request that never answers as failed after 10 s, asks again 10 s later, and ignores its late answer", async () => {
    const world = setup(new Map([[sha(1), { state: "ready" }]]))
    const answering = world.deps.fetch
    const late: Array<() => void> = []
    let hang = true
    const store = createProcessingStore({
      ...world.deps,
      fetch: async (input, init) => {
        if (!hang) return answering(input, init)
        // Never answers by itself; its answer comes only when the test lets it.
        await new Promise<void>((resolve) => late.push(resolve))
        return answering(input, init)
      }
    })
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    assert.strictEqual(store.seen(version(1)).processing, undefined)
    assert.strictEqual(store.seen(version(1)).failed, false)
    await vi.advanceTimersByTimeAsync(10_000)
    assert.strictEqual(store.seen(version(1)).failed, true)
    // The abandoned request answers late: nothing changes.
    late[0]!()
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(store.seen(version(1)).processing, undefined)
    // The late answer reached the fake server once; a new request is not sent before 10 s.
    const before = world.asked.length
    hang = false
    await vi.advanceTimersByTimeAsync(9_999)
    assert.strictEqual(world.asked.length, before)
    await vi.advanceTimersByTimeAsync(1)
    assert.strictEqual(world.asked.length, before + 1)
    assert.strictEqual(store.seen(version(1)).processing?.state, "ready")
    assert.strictEqual(store.seen(version(1)).failed, false)
  })

  it("asks every 2 s while the pipeline is starting, and every 10 s while it is stopping", async () => {
    const world = setup(new Map([[sha(1), { state: "unavailable", why: "pipeline_starting" }]]))
    world.control.pipeline = { state: "starting" }
    const store = createProcessingStore(world.deps)
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    await vi.advanceTimersByTimeAsync(2000)
    await vi.advanceTimersByTimeAsync(2000)
    assert.strictEqual(world.asked.length, 3)
    world.control.pipeline = { state: "stopping" }
    await vi.advanceTimersByTimeAsync(2000)
    const count = world.asked.length
    await vi.advanceTimersByTimeAsync(9999)
    assert.strictEqual(world.asked.length, count)
    await vi.advanceTimersByTimeAsync(1)
    assert.strictEqual(world.asked.length, count + 1)
  })

  it("has one request in flight at a time, even for a set that is split", async () => {
    const world = setup(new Map())
    let open = 0
    let most = 0
    const original = world.deps.fetch
    const store = createProcessingStore({
      ...world.deps,
      fetch: async (input, init) => {
        open++
        most = Math.max(most, open)
        await new Promise((resolve) => globalThis.setTimeout(resolve, 50))
        open--
        return original(input, init)
      }
    })
    for (let n = 0; n < 450; n++) store.register(version(n))
    await vi.advanceTimersByTimeAsync(3000)
    assert.strictEqual(world.asked.length, 3)
    assert.strictEqual(most, 1)
  })

  it("starts two requests at least 1 s apart under a stream of registrations", async () => {
    const world = setup(new Map())
    const starts: Array<number> = []
    const original = world.deps.fetch
    const store = createProcessingStore({
      ...world.deps,
      fetch: (input, init) => {
        starts.push(Date.now())
        return original(input, init)
      }
    })
    for (let n = 0; n < 100; n++) {
      store.register(version(n))
      await vi.advanceTimersByTimeAsync(60)
    }
    await vi.advanceTimersByTimeAsync(1100)
    assert.isAbove(starts.length, 3)
    for (let i = 1; i < starts.length; i++) assert.isAtLeast(starts[i]! - starts[i - 1]!, 1000)
  })

  it("asks a registration that arrives during a request right after it ends, not at the next slow poll", async () => {
    const world = setup(new Map([[sha(1), { state: "unavailable", why: "pipeline_down" }]]))
    world.control.pipeline = { state: "down" }
    const original = world.deps.fetch
    const store = createProcessingStore({
      ...world.deps,
      fetch: async (input, init) => {
        await new Promise((resolve) => globalThis.setTimeout(resolve, 500))
        return original(input, init)
      }
    })
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(200)
    // The first request is in flight; a second version is drawn now.
    store.register(version(2))
    // Sent a floor after the first start (at 100 ms), answered 500 ms later; not at 10 s.
    await vi.advanceTimersByTimeAsync(1500)
    assert.deepStrictEqual(world.asked.map((each) => each.length), [1, 2])
    assert.isDefined(store.seen(version(2)).processing)
  })

  it("names only the versions still registered when the request is sent", async () => {
    const world = setup(new Map())
    const store = createProcessingStore(world.deps)
    const leave = store.register(version(1))
    store.register(version(2))
    leave()
    await vi.advanceTimersByTimeAsync(100)
    assert.deepStrictEqual(world.asked, [[sha(2)]])
  })

  it("asks a version again at 10 s unless its answer is final, whatever its state", async () => {
    const answers = new Map<string, Answer>([
      [sha(1), { state: "not_watched", why: "not_watched", final: false }],
      [sha(2), { state: "unavailable", why: "blob_unreadable", final: false }],
      [sha(3), { state: "not_supported", why: "not_a_candidate", final: true }]
    ])
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    for (const n of [1, 2, 3]) store.register(version(n))
    await vi.advanceTimersByTimeAsync(100)
    assert.deepStrictEqual(world.asked, [[sha(1), sha(2), sha(3)]])
    await vi.advanceTimersByTimeAsync(10_000)
    assert.deepStrictEqual(world.asked.at(-1), [sha(1), sha(2)])
    // The state turns final: nothing is asked any more.
    answers.set(sha(1), { state: "ready", final: true })
    answers.set(sha(2), { state: "not_read", final: true })
    await vi.advanceTimersByTimeAsync(10_000)
    const count = world.asked.length
    await sweepAfter(world, count)
  })

  it("takes an answer that doesn't decode as a failed request", async () => {
    const world = setup(new Map())
    const store = createProcessingStore({
      ...world.deps,
      fetch: async () => Response.json({ pipeline: { state: "ready" }, versions: [{ contentId: sha(1), state: "mystery", final: false, note: false }] })
    })
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    assert.strictEqual(store.seen(version(1)).processing, undefined)
    assert.strictEqual(store.seen(version(1)).failed, true)
  })

  describe("a rename", () => {
    const unsupported: Answer = { state: "not_supported", why: "not_a_candidate", final: true }

    it("takes the path of a placed file and no name for an upload", () => {
      assert.strictEqual(ruleNameOf("folder", "notes/a.txt"), "notes/a.txt")
      assert.strictEqual(ruleNameOf(null, null), "")
      assert.strictEqual(ruleNameOf(null, "ignored.txt"), "")
    })

    it("sweeps an upload that is renamed, because it registers the same name again after the cell left", async () => {
      const world = setup(new Map([[sha(1), unsupported]]))
      const store = createProcessingStore(world.deps)
      const leave = store.register(version(1, ruleNameOf(null, null)))
      await vi.advanceTimersByTimeAsync(100)
      leave()
      // Nothing is registered and nothing armed; the same terminal key comes back and is swept within 30 s.
      store.register(version(1, ruleNameOf(null, null)))
      await vi.advanceTimersByTimeAsync(5000)
      assert.strictEqual(world.asked.length, 1)
      await sweepAfter(world, 1)
    })

    it("causes exactly one request for a version with a final answer, and none while the name stays", async () => {
      const world = setup(new Map([[sha(1), { state: "ready" }]]))
      const store = createProcessingStore(world.deps)
      const leave = store.register(version(1, "a.txt"))
      await vi.advanceTimersByTimeAsync(100)
      await vi.advanceTimersByTimeAsync(14_000)
      assert.strictEqual(world.asked.length, 1)
      // The same name again, as a cell drawn twice or redrawn: nothing is asked before the sweep.
      store.register(version(1, "a.txt"))
      await vi.advanceTimersByTimeAsync(14_000)
      assert.strictEqual(world.asked.length, 1)
      leave()
      // A new name: the old key leaves, the new one is asked once, and the old label stays meanwhile.
      const renamed = version(1, "b.txt")
      store.register(renamed)
      assert.strictEqual(store.seen(renamed).processing?.state, "ready")
      await vi.advanceTimersByTimeAsync(1100)
      assert.strictEqual(world.asked.length, 2)
      await sweepAfter(world, 2)
    })

    it("asks a final \"Not supported\" twice more, 2 s and 10 s after it, and then no more", async () => {
      const world = setup(new Map([[sha(1), unsupported]]))
      const store = createProcessingStore(world.deps)
      store.register(version(1, "a.bin"))
      await vi.advanceTimersByTimeAsync(100)
      const first = world.asked.length
      store.register(version(1, "a.txt"))
      await vi.advanceTimersByTimeAsync(1100)
      assert.strictEqual(world.asked.length, first + 1)
      // The first answer came at 1,100 ms; the checks are due 2 s after it, and 10 s after that.
      await vi.advanceTimersByTimeAsync(1800)
      assert.strictEqual(world.asked.length, first + 1)
      await vi.advanceTimersByTimeAsync(200)
      assert.strictEqual(world.asked.length, first + 2)
      await vi.advanceTimersByTimeAsync(9700)
      assert.strictEqual(world.asked.length, first + 2)
      await vi.advanceTimersByTimeAsync(300)
      assert.strictEqual(world.asked.length, first + 3)
      // No more checks: the sweep is the only request left, and the answer stays "Not supported".
      await sweepAfter(world, first + 3)
      assert.strictEqual(store.seen(version(1, "a.txt")).processing?.state, "not_supported")
    })

    it("replaces the answer when a check brings a different one, and then follows the normal cadence", async () => {
      const answers = new Map<string, Answer>([[sha(1), unsupported]])
      const world = setup(answers)
      const store = createProcessingStore(world.deps)
      store.register(version(1, "a.bin"))
      await vi.advanceTimersByTimeAsync(100)
      store.register(version(1, "a.txt"))
      await vi.advanceTimersByTimeAsync(1100)
      // Sync has brought the new name to the server: the check finds a stage.
      answers.set(sha(1), { state: "queued", why: "pipeline_queue", final: false })
      await vi.advanceTimersByTimeAsync(2000)
      assert.strictEqual(store.seen(version(1, "a.txt")).processing?.state, "queued")
      // A progress state is asked every 2 s, not at the 10 s check.
      const count = world.asked.length
      await vi.advanceTimersByTimeAsync(2000)
      assert.strictEqual(world.asked.length, count + 1)
      answers.set(sha(1), { state: "ready", final: true })
      await vi.advanceTimersByTimeAsync(2000)
      assert.strictEqual(store.seen(version(1, "a.txt")).processing?.state, "ready")
      const done = world.asked.length
      await sweepAfter(world, done)
    })

    it("keeps a first answer that isn't a final \"Not supported\" without checks", async () => {
      const world = setup(new Map([[sha(1), { state: "ready" }]]))
      const store = createProcessingStore(world.deps)
      store.register(version(1, "a.txt"))
      await vi.advanceTimersByTimeAsync(100)
      store.register(version(1, "b.txt"))
      await vi.advanceTimersByTimeAsync(5000)
      assert.strictEqual(world.asked.length, 2)
      await sweepAfter(world, 2)
    })
  })
})

describe("the processing store's recheck (SPEC-114)", () => {
  it("asks about a final version at once, and settles with the answer that began after the call", async () => {
    const world = setup(new Map([[sha(1), { state: "ready_base", why: "model_timeout", note: true }]]))
    const store = createProcessingStore(world.deps)
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    assert.strictEqual(world.asked.length, 1)
    // A final version is not asked again by itself before its sweep.
    await vi.advanceTimersByTimeAsync(20_000)
    assert.strictEqual(world.asked.length, 1)
    let settled = false
    const done = store.recheck(version(1)).then(() => { settled = true })
    assert.isFalse(settled)
    await vi.advanceTimersByTimeAsync(1)
    await done
    assert.strictEqual(world.asked.length, 2)
  })

  it("settles at once for a version that is not registered", async () => {
    const world = setup(new Map())
    const store = createProcessingStore(world.deps)
    await store.recheck(version(9))
    assert.strictEqual(world.asked.length, 0)
  })
})

describe("the sweep of terminal versions (SPEC-050, amendment of 2026-12-15)", () => {
  const start = async (answers: Map<string, Answer>, ...numbers: Array<number>) => {
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    for (const n of numbers) store.register(version(n))
    await vi.advanceTimersByTimeAsync(100)
    return { world, store }
  }

  it("asks a final version again 30 s after its request while visible, never while hidden, and at once when shown", async () => {
    const { world, store } = await start(new Map([[sha(1), { state: "ready", note: true }]]), 1)
    assert.strictEqual(world.asked.length, 1)
    await vi.advanceTimersByTimeAsync(29_999)
    assert.strictEqual(world.asked.length, 1)
    await vi.advanceTimersByTimeAsync(1)
    assert.strictEqual(world.asked.length, 2)
    assert.deepStrictEqual(world.asked.at(-1), [sha(1)])
    // Hidden: no sweep, however long.
    world.control.hidden = true
    await vi.advanceTimersByTimeAsync(120_000)
    assert.strictEqual(world.asked.length, 2)
    // Shown: the sweep is due at once.
    world.show()
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(world.asked.length, 3)
    assert.strictEqual(store.seen(version(1)).processing?.state, "ready")
  })

  it.each([
    [{ state: "enriching" }],
    [{ state: "queued", why: "enrich_again_waiting", final: false }],
    [{ state: "converting" }]
  ] as Array<[Answer]>)("shows %o from a sweep, returns the version to the 2 s cadence, and ends terminal again on another note", async (progress) => {
    const answers = new Map<string, Answer>([[sha(1), { state: "ready", note: true, noteSha256: "old" }]])
    const { world, store } = await start(answers, 1)
    answers.set(sha(1), progress)
    await vi.advanceTimersByTimeAsync(30_000)
    assert.strictEqual(world.asked.length, 2)
    assert.strictEqual(store.seen(version(1)).processing?.state, progress.state)
    await vi.advanceTimersByTimeAsync(2000)
    assert.strictEqual(world.asked.length, 3)
    answers.set(sha(1), { state: "ready", note: true, noteSha256: "new" })
    await vi.advanceTimersByTimeAsync(2000)
    assert.strictEqual(store.seen(version(1)).processing?.state, "ready")
    assert.strictEqual(store.seen(version(1)).processing?.noteSha256, "new")
    const count = world.asked.length
    // Terminal again: no 2 s polling, the next request is the next sweep.
    await sweepAfter(world, count)
  })

  it("keeps Ready through a sweep answered unavailable, or one that failed, with no polling and the next request at the next sweep", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "ready", note: true }]])
    const { world, store } = await start(answers, 1)
    answers.set(sha(1), { state: "unavailable", why: "pipeline_starting" })
    world.control.pipeline = { state: "starting" }
    await vi.advanceTimersByTimeAsync(30_000)
    assert.strictEqual(world.asked.length, 2)
    assert.strictEqual(store.seen(version(1)).processing?.state, "ready")
    assert.strictEqual(store.seen(version(1)).pipeline?.state, "starting")
    await vi.advanceTimersByTimeAsync(29_999)
    assert.strictEqual(world.asked.length, 2)
    world.control.fail = true
    await vi.advanceTimersByTimeAsync(1)
    assert.strictEqual(world.asked.length, 3)
    // The failed sweep marks no cell and is retried at the next sweep, not after 10 s.
    assert.strictEqual(store.seen(version(1)).failed, false)
    assert.strictEqual(store.seen(version(1)).processing?.state, "ready")
    await vi.advanceTimersByTimeAsync(29_999)
    assert.strictEqual(world.asked.length, 3)
    await vi.advanceTimersByTimeAsync(1)
    assert.strictEqual(world.asked.length, 4)
  })

  it("takes only the answers that may replace a terminal one: not_watched does, a queue by the host or a starting pipeline does not", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "ready" }], [sha(2), { state: "ready" }], [sha(3), { state: "ready" }]])
    const { world, store } = await start(answers, 1, 2, 3)
    answers.set(sha(1), { state: "not_watched", why: "not_watched", final: false })
    answers.set(sha(2), { state: "queued", why: "host_queue" })
    answers.set(sha(3), { state: "not_handed_over", why: "not_handed_yet" })
    await vi.advanceTimersByTimeAsync(30_000)
    assert.strictEqual(store.seen(version(1)).processing?.state, "not_watched")
    assert.strictEqual(store.seen(version(2)).processing?.state, "ready")
    assert.strictEqual(store.seen(version(3)).processing?.state, "ready")
    // The version that left its folder is now open at the 10 s cadence; the others stay on the sweep.
    await vi.advanceTimersByTimeAsync(10_000)
    assert.deepStrictEqual(world.asked.at(-1), [sha(1)])
  })

  it("sends a mixed set at most one request per 10 s, the terminal row riding on one of them every 30 s", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "not_handed_over", why: "overflow" }], [sha(2), { state: "ready" }]])
    const { world } = await start(answers, 1, 2)
    await vi.advanceTimersByTimeAsync(60_000)
    const sweeps = world.asked.filter((each) => each.includes(sha(2)))
    assert.deepStrictEqual(world.asked.map((each) => each.length), [2, 1, 1, 2, 1, 1, 2])
    assert.strictEqual(sweeps.length, 3)
  })

  it("sweeps a terminal key registered while nothing is armed, as soon as the sweep is due", async () => {
    const world = setup(new Map([[sha(1), { state: "ready" }]]))
    const store = createProcessingStore(world.deps)
    const first = store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    first()
    await vi.advanceTimersByTimeAsync(40_000)
    assert.strictEqual(world.asked.length, 1)
    // Every cell has left and nothing is armed; the same terminal key is registered again once the sweep is due.
    store.register(version(1))
    await vi.advanceTimersByTimeAsync(100)
    assert.strictEqual(world.asked.length, 2)
  })

  it("applies the may-replace rule to a sweep's answers only: a recheck brings queued by the host, it shows and is polled", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "not_supported", why: "not_a_candidate", final: true }]])
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    store.register(version(1, "a.bin"))
    await vi.advanceTimersByTimeAsync(100)
    store.register(version(1, "a.txt"))
    await vi.advanceTimersByTimeAsync(1100)
    answers.set(sha(1), { state: "queued", why: "host_queue", final: false })
    await vi.advanceTimersByTimeAsync(2000)
    assert.strictEqual(store.seen(version(1, "a.txt")).processing?.state, "queued")
    assert.strictEqual(store.seen(version(1, "a.txt")).processing?.why, "host_queue")
    const count = world.asked.length
    await vi.advanceTimersByTimeAsync(2000)
    assert.strictEqual(world.asked.length, count + 1)
  })

  it("keeps the sweep clock through a busy stream of versions turning final: the old row is swept every 30 s", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "ready" }]])
    const { world, store } = await start(answers, 1)
    const sweeps: Array<number> = []
    for (let second = 1; second <= 65; second++) {
      if (second % 3 === 0) {
        answers.set(sha(100 + second), { state: "ready" })
        store.register(version(100 + second))
      }
      const before = world.asked.length
      await vi.advanceTimersByTimeAsync(1000)
      if (world.asked.slice(before).some((each) => each.includes(sha(1)))) sweeps.push(second)
    }
    assert.isTrue(sweeps.some((second) => second >= 29 && second <= 31), `sweeps at ${sweeps.join(",")}`)
    assert.isTrue(sweeps.some((second) => second >= 59 && second <= 62), `sweeps at ${sweeps.join(",")}`)
  })

  it("ends the failed state with a sweep-only request that succeeds", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "ready" }], [sha(2), { state: "queued" }]])
    const { world, store } = await start(answers, 1)
    const leave = store.register(version(2))
    world.control.fail = true
    await vi.advanceTimersByTimeAsync(1100)
    assert.strictEqual(store.seen(version(2)).failed, true)
    leave()
    world.control.fail = false
    await vi.advanceTimersByTimeAsync(30_000)
    assert.strictEqual(store.seen(version(1)).failed, false)
  })

  it("disarms the recheck of a version when a sweep answer replaces its Not supported", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "not_supported", why: "unsupported_source" }]])
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    store.register(version(1, "a.bin"))
    await vi.advanceTimersByTimeAsync(27_000)
    store.register(version(1, "a.txt"))
    await vi.advanceTimersByTimeAsync(1100)
    // The renamed key's check is due about 2 s after its answer; the tab is shown before that and the sweep brings a note.
    answers.set(sha(1), { state: "ready_base", note: true })
    world.show()
    await vi.advanceTimersByTimeAsync(100)
    assert.strictEqual(store.seen(version(1, "a.txt")).processing?.state, "ready_base")
    const count = world.asked.length
    await vi.advanceTimersByTimeAsync(10_000)
    assert.strictEqual(world.asked.length, count)
  })

  it("keeps the rechecks of a Not supported version when a sweep answers Not supported again", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "not_supported", why: "unsupported_source" }]])
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    store.register(version(1, "a.bin"))
    await vi.advanceTimersByTimeAsync(27_000)
    store.register(version(1, "a.txt"))
    await vi.advanceTimersByTimeAsync(1100)
    // The sweep comes before the 2 s check, and the answer is still Not supported.
    world.show()
    await vi.advanceTimersByTimeAsync(100)
    const count = world.asked.length
    assert.strictEqual(store.seen(version(1, "a.txt")).processing?.state, "not_supported")
    // The 2 s check still goes out, and so does the 10 s one, which brings the later answer.
    await vi.advanceTimersByTimeAsync(2500)
    assert.strictEqual(world.asked.length, count + 1)
    answers.set(sha(1), { state: "ready_base", note: true })
    await vi.advanceTimersByTimeAsync(10_000)
    // The 10 s check, and the sibling asked again because it found a note.
    assert.strictEqual(world.asked.length, count + 3)
    assert.strictEqual(store.seen(version(1, "a.txt")).processing?.state, "ready_base")
  })

  it("owes no second sweep after the tab is shown and a request that carried no sweep", async () => {
    const answers = new Map<string, Answer>([[sha(1), { state: "queued" }]])
    const world = setup(answers, { hidden: true })
    const store = createProcessingStore(world.deps)
    store.register(version(1))
    world.show()
    await vi.advanceTimersByTimeAsync(100)
    // The open row turns final on this request; its sweep is 30 s later, not owed at once.
    answers.set(sha(1), { state: "ready" })
    await vi.advanceTimersByTimeAsync(2000)
    const count = world.asked.length
    await vi.advanceTimersByTimeAsync(20_000)
    assert.strictEqual(world.asked.length, count)
  })

  it("carries the open versions first and then the terminal ones asked longest ago, at most 200 a request", async () => {
    const answers = new Map<string, Answer>()
    for (let n = 1; n <= 205; n++) answers.set(sha(n), { state: "ready" })
    answers.set(sha(300), { state: "queued", why: "host_queue" })
    const world = setup(answers)
    const store = createProcessingStore(world.deps)
    for (let n = 1; n <= 205; n++) store.register(version(n))
    // 205 never-answered versions: the first request takes 200, the next the other 5.
    await vi.advanceTimersByTimeAsync(1200)
    assert.deepStrictEqual(world.asked.map((each) => each.length), [200, 5])
    // One open version joins; the sweep, 30 s after the last request that answered terminal ones, carries it first.
    store.register(version(300))
    await vi.advanceTimersByTimeAsync(40_000)
    const sweep = world.asked.find((each) => each.length === 200 && each[0] === sha(300))
    assert.isDefined(sweep)
    // The terminal ones not carried ride on the next request, a floor (1 s) later, and the clock restarts once all were carried.
    const at = world.asked.indexOf(sweep!)
    assert.strictEqual(world.asked[at]!.length, 200)
    const carriedSoFar = new Set(sweep!.filter((each) => each !== sha(300)))
    const rest = world.asked[at + 1]!
    for (const each of rest) if (each !== sha(300)) carriedSoFar.add(each)
    assert.strictEqual(carriedSoFar.size, 205)
    // Nothing else is owed: the next sweep is 30 s after the request that carried the last of them.
    const count = world.asked.length
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(world.asked.length, count)
  })
})

describe("the Note panel's description attempts", () => {
  for (const changed of [false, true]) {
    it(`ignores a late answer after a newer ${changed ? "version" : "epoch"}`, async () => {
      const { deps } = setup(new Map())
      const first = version(1)
      const next = { ...first, contentId: changed ? sha(2) : first.contentId }
      let finish!: (value: Response) => void
      const late = new Promise<Response>((resolve) => { finish = resolve })
      const reply = (contentId: string, epoch: number, count: number) => Response.json({
        pipeline: { state: "ready" },
        versions: [{ contentId, state: "ready_base", final: true, note: true, why: "model_timeout",
          descriptionAttempts: { epoch, count } }]
      })
      let calls = 0
      const store = createProcessingStore({ ...deps, fetch: async () => ++calls === 1 ? late : reply(next.contentId, 9, 0) })
      const leave = store.register(first)
      await vi.advanceTimersByTimeAsync(200)
      if (changed) {
        leave()
        store.register(next)
      }
      await vi.advanceTimersByTimeAsync(21_000)
      const newest = () => store.seen(next).processing?.descriptionAttempts
      assert.deepStrictEqual(newest(), { epoch: 9, count: 0 })
      finish(reply(first.contentId, 0, 3))
      await vi.advanceTimersByTimeAsync(1)
      assert.deepStrictEqual(newest(), { epoch: 9, count: 0 })
    })
  }
})

it("retains a terminal note through an unavailable sweep without its old attempt count", async () => {
  const world = setup(new Map())
  const key = version(1)
  let calls = 0
  const store = createProcessingStore({ ...world.deps, fetch: async () => {
    const current = ++calls === 1
    return Response.json({
      pipeline: { state: current ? "ready" : "starting" },
      versions: [{ contentId: key.contentId, state: current ? "ready_base" : "unavailable", final: current, note: current,
        ...(current ? { descriptionAttempts: { epoch: 3, count: 2 } } : {}) }]
    })
  } })
  store.register(key)
  await vi.advanceTimersByTimeAsync(200)
  assert.deepStrictEqual(store.seen(key).processing?.descriptionAttempts, { epoch: 3, count: 2 })
  await vi.advanceTimersByTimeAsync(30_000)
  assert.strictEqual(store.seen(key).processing?.note, true)
  assert.isUndefined(store.seen(key).processing?.descriptionAttempts)
})
