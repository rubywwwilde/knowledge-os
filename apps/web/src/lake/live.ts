// Reading the Lake from a component: `live(Queries.valuesOf, id)` returns the query's result and
// subscribes the calling computation to it. Each query with its arguments is one LiveStore live
// query (packages/lake, LakeStore.ts, `live`), shared by every computation that reads it and
// ended once none does. Outside a computation, as in an event handler, it reads once.
//
// Results are immutable, and a new result shares every part that didn't change with the one
// before (`share`): an unchanged result is the same value, so it notifies nobody, and an object
// that is still there keeps its identity, so rows keyed by it stay in the page and keep their
// drafts and focus.
import type { Argument, Query } from "@knowledge-os/lake/queries"
import { type Accessor, createSignal, getListener, getOwner, onCleanup } from "solid-js"
import { lake } from "./runtime.ts"

interface Subscription {
  readonly value: Accessor<unknown>
  readonly stop: () => void
  readers: number
}

const subscriptions = new Map<string, Subscription>()

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value)

const idOf = (value: unknown): unknown => isRecord(value) ? value["id"] : undefined

// `next`, with every part equal to the matching part of `before` replaced by that part, so
// unchanged parts keep their identity; `before` itself when nothing changed. Items of a list are
// matched by their `id` when they have one, otherwise by position.
export const share = (before: unknown, next: unknown): unknown => {
  if (Object.is(before, next)) return before
  if (Array.isArray(before) && Array.isArray(next)) {
    const byId = new Map(before.filter((item) => idOf(item) !== undefined).map((item) => [idOf(item), item]))
    let same = before.length === next.length
    const shared = next.map((item, index) => {
      const id = idOf(item)
      const kept = share(id !== undefined && byId.has(id) ? byId.get(id) : before[index], item)
      if (kept !== before[index]) same = false
      return kept
    })
    return same ? before : shared
  }
  if (isRecord(before) && isRecord(next)) {
    const keys = Object.keys(next)
    let same = keys.length === Object.keys(before).length
    const shared: Record<string, unknown> = {}
    for (const key of keys) {
      shared[key] = share(before[key], next[key])
      if (shared[key] !== before[key]) same = false
    }
    return same ? before : shared
  }
  return next
}

const subscribe = <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, args: Args): Subscription => {
  const store = lake()
  const [value, setValue] = createSignal<unknown>(store.run(query, ...args))
  // LiveStore calls back after every change to the Lake, whether or not the result changed;
  // sharing makes an unchanged result the same value, which the signal ignores.
  const stop = store.subscribe(store.live(query, ...args), (next) => setValue((before) => share(before, next)))
  return { value, stop, readers: 0 }
}

export const live = <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args): A => {
  if (getListener() === null || getOwner() === null) return lake().run(query, ...args)
  const key = JSON.stringify([query.name, ...args])
  let subscription = subscriptions.get(key)
  if (subscription === undefined) {
    subscription = subscribe(query, args)
    subscriptions.set(key, subscription)
  }
  const held = subscription
  held.readers++
  // A computation releases what it read before it runs again, and takes it again as it reads;
  // the subscription ends only if nothing took it again by the end of the task's microtasks.
  onCleanup(() => {
    held.readers--
    if (held.readers > 0) return
    queueMicrotask(() => {
      if (held.readers > 0 || subscriptions.get(key) !== held) return
      subscriptions.delete(key)
      held.stop()
    })
  })
  return held.value() as A
}
