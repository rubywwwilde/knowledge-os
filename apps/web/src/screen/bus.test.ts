// The command bus's rules (bus.ts), with a page that only records what happens: commands don't
// nest, one dispatched during a render from elsewhere waits for it, a bug alerts and reports the
// command as not done, and a focus meant for no element is dropped.
import { assert, describe, it } from "@effect/vitest"
import { Cause, Exit } from "effect"
import type { Command } from "../commands/index.ts"
import { ClosePicker, DismissAlert, ReleaseFocus } from "../commands/screen/index.ts"
import { type BusParts, makeBus, SOMETHING_WENT_WRONG } from "./bus.ts"

const page = (overrides: Partial<BusParts> & { readonly handle?: (command: Command) => void } = {}) => {
  const ran: Array<string> = []
  const alerts: Array<string> = []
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
  const dispatch = makeBus({
    run: (command) => {
      ran.push(command._tag)
      overrides.handle?.(command)
      return Exit.void
    },
    alert: (message) => void alerts.push(message),
    render,
    rendering: () => depth > 0,
    afterRender: (go) => void afterwards.push(go),
    focusTarget: () => null,
    isRegistered: () => true,
    log: () => undefined,
    ...overrides
  })
  return { dispatch, ran, alerts, render }
}

const close = new ClosePicker({ key: "values/sheet/a/b", refocus: false })

describe("the command bus", () => {
  it("runs a command and says it ran", () => {
    const { dispatch, ran } = page()
    assert.isTrue(dispatch(new DismissAlert()))
    assert.deepStrictEqual(ran, ["screen:dismissAlert"])
  })

  it("drops a command dispatched while another runs", () => {
    let nested: boolean | undefined
    const bus = page({
      handle: (command) => {
        if (command._tag === "screen:dismissAlert") nested = bus.dispatch(close)
      }
    })
    assert.isTrue(bus.dispatch(new DismissAlert()))
    assert.isFalse(nested)
    assert.deepStrictEqual(bus.ran, ["screen:dismissAlert"])
  })

  it("runs a command dispatched during a render from elsewhere once the render ends", () => {
    const { dispatch, ran, render } = page()
    let during: boolean | undefined
    render(() => {
      during = dispatch(close)
      assert.deepStrictEqual(ran, [])
    })
    assert.isFalse(during)
    assert.deepStrictEqual(ran, ["screen:closePicker"])
  })

  it("shows the alert when a command fails with a bug, and says it didn't run", () => {
    const logged: Array<string> = []
    const { dispatch, alerts } = page({
      run: () => Exit.failCause(Cause.die(new Error("boom"))),
      log: (message) => void logged.push(message)
    })
    assert.isFalse(dispatch(close))
    assert.deepStrictEqual(alerts, [SOMETHING_WENT_WRONG])
    assert.deepStrictEqual(logged, ["The command screen:closePicker failed"])
  })

  it("drops a focus meant for an element the page doesn't have", () => {
    let target: string | null = "addValue/card/a/b"
    const released: Array<string> = []
    const { dispatch } = page({
      focusTarget: () => target,
      isRegistered: (key) => key !== "addValue/card/a/b",
      handle: (command) => {
        if (command instanceof ReleaseFocus) {
          released.push(command.key)
          target = null
        }
      }
    })
    dispatch(close)
    assert.deepStrictEqual(released, ["addValue/card/a/b"])
  })
})
