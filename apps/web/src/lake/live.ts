// Reading the Lake from a component: `live(Queries.valuesOf, id)` returns the query's result and
// subscribes the calling computation to it. Each query with its arguments is one LiveStore live
// query (packages/lake, LakeStore.ts, `live`), shared by every computation that reads it and
// ended once none does. Outside a computation, as in an event handler, it reads once.
//
// Results are immutable, and a new result shares every part that didn't change with the one
// before (share.ts): an unchanged result is the same value, so it notifies nobody, and an object
// that is still there keeps its identity, so rows keyed by it stay in the page and keep their
// drafts and focus.
import type { Argument, Query } from "@knowledge-os/lake/queries"
import { type Accessor, createSignal, getListener, getOwner, onCleanup } from "solid-js"
import { lake } from "./runtime.ts"
import { share } from "./share.ts"

interface Subscription {
  readonly value: Accessor<unknown>
  readonly stop: () => void
  readers: number
}

const subscriptions = new Map<string, Subscription>()

const subscribe = <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, args: Args): Subscription => {
  const store = lake()
  const [value, setValue] = createSignal<unknown>(store.run(query, ...args))
  // LiveStore calls back after every change to the Lake, whether or not the result changed;
  // sharing makes an unchanged result the same value, which the signal ignores. While the page
  // rests from synced changes (pace.ts) the query doesn't run, and LiveStore calls back with the
  // very result it gave last time: there is nothing to compare then, and comparing a long list
  // with itself after every change would cost what the rest is there to save.
  let given: unknown
  const stop = store.subscribe(store.live(query, ...args), (next) => {
    if (next === given) return
    given = next
    setValue((before) => share(before, next))
  })
  return { value, stop, readers: 0 }
}

export const live = <Args extends ReadonlyArray<Argument>, A>(query: Query<Args, A>, ...args: Args): A => {
  if (getListener() === null || getOwner() === null) return lake().run(query, ...args)
  const key = JSON.stringify([query.key, ...args])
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
