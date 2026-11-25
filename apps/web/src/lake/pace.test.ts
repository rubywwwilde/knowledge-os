// How often the page reads the Lake again while changes arrive by sync (pace.ts): on a page that
// only records what happens, and on a Lake in memory whose live query takes time, with a clock
// and a timer the test moves. A commit outside a render stands for a change that came by sync:
// LiveStore passes both on the same way, from outside any render.
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { Objects, Types } from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import { asInBrowser, names } from "@knowledge-os/lake/testing"
import { Effect } from "effect"
import { LONGEST_REST, makePace, REST } from "./pace.ts"
import { schema } from "./schema.ts"

// A page with a clock that moves only when the test moves it, and a timer the test fires.
const page = () => {
  const clock = { now: 0 }
  const timers: Array<{ readonly go: () => void; readonly at: number }> = []
  let depth = 0
  const afterwards: Array<() => void> = []
  const render = (draw: () => void) => {
    depth++
    try {
      draw()
    } finally {
      depth--
      if (depth === 0) for (const go of afterwards.splice(0)) go()
    }
  }
  const refreshes = { count: 0, with: (): void => undefined }
  const pace = makePace({
    now: () => clock.now,
    later: (go, ms) => void timers.push({ go, at: clock.now + ms }),
    render,
    rendering: () => depth > 0,
    refresh: () => {
      refreshes.count++
      refreshes.with()
    }
  })
  // Moves the clock to the next timer and fires it.
  const fire = () => {
    const timer = timers.shift()
    assert.isDefined(timer)
    clock.now = Math.max(clock.now, timer.at)
    timer.go()
  }
  // Runs `effect` as a command runs an operation: inside a render.
  const inRender = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
    Effect.suspend(() => {
      depth++
      return effect
    }).pipe(Effect.ensuring(Effect.sync(() => depth--)))
  return { pace, clock, timers, render, inRender, afterwards, refreshes, fire }
}

// An update that takes `ms` to draw, and records whether the live queries kept their results.
const update = (on: ReturnType<typeof page>, ms: number, seen: Array<boolean>) => () => {
  seen.push(on.pace.keeping())
  on.clock.now += ms
}

describe("the page's pace", () => {
  it("reads the Lake at once for a change that comes while it isn't resting", () => {
    const on = page()
    const seen: Array<boolean> = []
    on.pace.update(update(on, 0, seen))
    on.clock.now += 1000
    on.pace.update(update(on, 0, seen))
    assert.deepStrictEqual(seen, [false, false])
    assert.lengthOf(on.timers, 0)
  })

  it("rests after a read for REST times as long as it took, keeping results, and then reads once", () => {
    const on = page()
    const seen: Array<boolean> = []
    on.pace.update(update(on, 10, seen))
    // Twenty changes during the rest: each is passed on, none makes the live queries run.
    for (let change = 0; change < 20; change++) {
      on.clock.now += 1
      on.pace.update(update(on, 0, seen))
    }
    assert.deepStrictEqual(seen, [false, ...Array.from({ length: 20 }, () => true)])
    assert.isFalse(on.pace.keeping())
    // One read is due, at the end of the rest.
    assert.deepStrictEqual(on.timers.map((timer) => timer.at), [10 + REST * 10])
    assert.strictEqual(on.refreshes.count, 0)
    on.fire()
    assert.strictEqual(on.refreshes.count, 1)
    assert.lengthOf(on.timers, 0)
  })

  it("rests again after the read at the end of a rest, for as long as that one took", () => {
    const on = page()
    const seen: Array<boolean> = []
    on.pace.update(update(on, 10, seen))
    on.pace.update(update(on, 0, seen))
    on.refreshes.with = () => {
      on.clock.now += 100
    }
    on.fire()
    const after = on.clock.now
    on.pace.update(update(on, 0, seen))
    assert.deepStrictEqual(seen, [false, true, true])
    assert.deepStrictEqual(on.timers.map((timer) => timer.at), [after + REST * 100])
    // Once that rest is over with nothing due, a change is read at once again.
    on.fire()
    on.clock.now += REST * 100
    on.pace.update(update(on, 0, seen))
    assert.deepStrictEqual(seen, [false, true, true, false])
  })

  it("never rests longer than the longest rest, however long a read took", () => {
    const on = page()
    const seen: Array<boolean> = []
    on.pace.update(update(on, 60_000, seen))
    on.pace.update(update(on, 0, seen))
    assert.deepStrictEqual(on.timers.map((timer) => timer.at), [60_000 + LONGEST_REST])
  })

  it("keeps results until the read that is due, also when its timer is late", () => {
    const on = page()
    const seen: Array<boolean> = []
    on.pace.update(update(on, 10, seen))
    on.pace.update(update(on, 0, seen))
    on.clock.now += 1000
    on.pace.update(update(on, 0, seen))
    assert.deepStrictEqual(seen, [false, true, true])
    assert.lengthOf(on.timers, 1)
  })

  it("never has the tab's own change wait: inside a render the live queries run, also during a rest", () => {
    const on = page()
    const seen: Array<boolean> = []
    on.pace.update(update(on, 10, seen))
    on.pace.update(update(on, 0, seen))
    on.render(() => on.pace.update(update(on, 0, seen)))
    assert.deepStrictEqual(seen, [false, true, false])
  })

  it("has stopped keeping results by the time the render of a kept change ends", () => {
    const on = page()
    const seen: Array<boolean> = []
    on.pace.update(update(on, 10, seen))
    // What a render puts off until it ends, such as a command dispatched while it drew
    // (src/screen/bus.ts), runs after it: the command's commit must find the queries running.
    on.pace.update(() => {
      on.afterwards.push(() => on.render(() => on.pace.update(update(on, 0, seen))))
    })
    assert.deepStrictEqual(seen, [false, false])
  })
})

describe("the page's pace, on a Lake", () => {
  // A Lake whose updates the pace passes on, with a live query of a type's elements that takes
  // 10 ms on the test's clock each time it runs.
  const lake = () => {
    const on = page()
    let store: LakeStore.LakeStore["Service"] | undefined
    on.refreshes.with = () => store?.refresh()
    const layer = asInBrowser(schema, { batchUpdates: on.pace.update, keepResults: on.pace.keeping })
    const counted = { runs: 0 }
    const setup = Effect.gen(function*() {
      const opened = yield* LakeStore.LakeStore
      store = opened
      const books = yield* Types.create({ name: "books" })
      // The rest after creating the type is over.
      on.clock.now += 1000
      const shown = { names: [] as ReadonlyArray<string> }
      const stop = opened.subscribe(
        opened.live(
          {
            ...Queries.elementsOf,
            key: "elements, slow",
            run: (read, typeId: string) => {
              counted.runs++
              on.clock.now += 10
              return Queries.elementsOf.run(read, typeId)
            }
          },
          books.id
        ),
        (result) => {
          shown.names = names(result)
        }
      )
      const add = (name: string) => Objects.create({ name, typeId: books.id })
      return { add, shown, stop }
    })
    return { on, layer, counted, setup }
  }

  it.live("runs a live query once for the changes that come during a rest, however many", () => {
    const { counted, layer, on, setup } = lake()
    return Effect.gen(function*() {
      const { add, shown, stop } = yield* setup
      yield* add("Dune")
      assert.strictEqual(counted.runs, 2)
      assert.deepStrictEqual(shown.names, ["Dune"])
      for (let file = 0; file < 20; file++) yield* add(`Emma ${file}`)
      assert.strictEqual(counted.runs, 2)
      assert.deepStrictEqual(shown.names, ["Dune"])
      on.fire()
      assert.strictEqual(counted.runs, 3)
      assert.lengthOf(shown.names, 21)
      stop()
    }).pipe(Effect.provide(layer))
  })

  it.live("shows the tab's own change at once during a rest, with all that came before it, and reads no more at the rest's end", () => {
    const { counted, layer, on, setup } = lake()
    return Effect.gen(function*() {
      const { add, shown, stop } = yield* setup
      yield* add("Dune")
      yield* add("Emma")
      assert.deepStrictEqual(shown.names, ["Dune"])
      yield* on.inRender(add("Ubik"))
      assert.strictEqual(counted.runs, 3)
      assert.deepStrictEqual(shown.names, ["Dune", "Emma", "Ubik"])
      // The read that was due finds every result current.
      on.fire()
      assert.strictEqual(on.refreshes.count, 1)
      assert.strictEqual(counted.runs, 3)
      stop()
    }).pipe(Effect.provide(layer))
  })
})
