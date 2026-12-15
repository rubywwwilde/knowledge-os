import { afterEach, assert, beforeEach, describe, it, vi } from "@effect/vitest"
import { createProcessingStore, type ProcessingDeps, ruleNameOf } from "./processing.ts"

const sha = (n: number): string => `sha256:${String(n).padStart(64, "0")}`
const version = (n: number, name = `file-${n}.txt`) => ({ fileId: `file-${n}`, contentId: sha(n), name })

interface Answer {
  readonly state: string
  readonly why?: string
  readonly note?: boolean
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

  it("stops when every registered version is terminal, and asks nothing about a terminal one again", async () => {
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
    await vi.advanceTimersByTimeAsync(60_000)
    assert.strictEqual(world.asked.length, count)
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
    await vi.advanceTimersByTimeAsync(60_000)
    assert.strictEqual(world.asked.length, 3)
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
    assert.strictEqual(world.asked.length, 4)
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
    await vi.advanceTimersByTimeAsync(60_000)
    assert.strictEqual(world.asked.length, count)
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

    it("asks nothing when an upload is renamed, because it registers the same name", async () => {
      const world = setup(new Map([[sha(1), unsupported]]))
      const store = createProcessingStore(world.deps)
      const leave = store.register(version(1, ruleNameOf(null, null)))
      await vi.advanceTimersByTimeAsync(100)
      leave()
      store.register(version(1, ruleNameOf(null, null)))
      await vi.advanceTimersByTimeAsync(60_000)
      assert.strictEqual(world.asked.length, 1)
    })

    it("causes exactly one request for a version with a final answer, and none while the name stays", async () => {
      const world = setup(new Map([[sha(1), { state: "ready" }]]))
      const store = createProcessingStore(world.deps)
      const leave = store.register(version(1, "a.txt"))
      await vi.advanceTimersByTimeAsync(100)
      await vi.advanceTimersByTimeAsync(60_000)
      assert.strictEqual(world.asked.length, 1)
      // The same name again, as a cell drawn twice or redrawn: nothing is asked.
      store.register(version(1, "a.txt"))
      await vi.advanceTimersByTimeAsync(5000)
      assert.strictEqual(world.asked.length, 1)
      leave()
      // A new name: the old key leaves, the new one is asked once, and the old label stays meanwhile.
      const renamed = version(1, "b.txt")
      store.register(renamed)
      assert.strictEqual(store.seen(renamed).processing?.state, "ready")
      await vi.advanceTimersByTimeAsync(1100)
      assert.strictEqual(world.asked.length, 2)
      await vi.advanceTimersByTimeAsync(60_000)
      assert.strictEqual(world.asked.length, 2)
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
      await vi.advanceTimersByTimeAsync(120_000)
      assert.strictEqual(world.asked.length, first + 3)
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
      await vi.advanceTimersByTimeAsync(60_000)
      assert.strictEqual(world.asked.length, done)
    })

    it("keeps a first answer that isn't a final \"Not supported\" without checks", async () => {
      const world = setup(new Map([[sha(1), { state: "ready" }]]))
      const store = createProcessingStore(world.deps)
      store.register(version(1, "a.txt"))
      await vi.advanceTimersByTimeAsync(100)
      store.register(version(1, "b.txt"))
      await vi.advanceTimersByTimeAsync(60_000)
      assert.strictEqual(world.asked.length, 2)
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
    // A final version is not asked again by itself.
    await vi.advanceTimersByTimeAsync(30_000)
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
