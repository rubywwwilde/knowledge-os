// The screen service: the only code that writes the client documents (src/screen/tables.ts). A
// screen command (src/commands/) reads and changes the tab's state through it; `inScreen` runs
// the command on a copy of the tab's document and writes what changed in one commit at the end,
// so a command makes at most one screen write besides its one Lake commit. A command that fails
// with a defect writes nothing.
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { queryDb } from "@livestore/livestore"
import { Context, Crypto, Effect, Ref } from "effect"
import { emptyTab, expandedTypes, tabs, type TabState } from "./tables.ts"

export class Screen extends Context.Service<Screen, {
  // The tab's state as this command has left it so far.
  readonly tab: Effect.Effect<TabState>
  readonly update: (change: (tab: TabState) => TabState) => Effect.Effect<void>
  // Remembers whether a type is expanded in the Library, for the whole browser.
  readonly expand: (typeId: string, expanded: boolean) => Effect.Effect<void>
  readonly newId: Effect.Effect<string>
}>()("knowledge-os/web/screen/Screen") {}

// The tab's document. A query with a fallback rather than `tabs.get`, which would commit the
// default document the first time it runs, behind the screen service's back.
export const tabQuery = (sessionId: string) =>
  queryDb(tabs.select("value").where("id", "=", sessionId).first({ behaviour: "fallback", fallback: () => emptyTab }))

// Every type whose expansion the person chose, as rows of ID and choice.
export const expandedQuery = queryDb(expandedTypes.select())

// Deep equality of the plain values a document holds.
const same = (a: unknown, b: unknown): boolean => {
  if (Object.is(a, b)) return true
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false
  if (Array.isArray(a) !== Array.isArray(b)) return false
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length &&
    keys.every((key) => same((a as Record<string, unknown>)[key], (b as Record<string, unknown>)[key]))
}

export const inScreen = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const store = yield* LakeStore.LakeStore
    const crypto = yield* Crypto.Crypto
    const before = store.read(tabQuery(store.sessionId))
    const tab = yield* Ref.make(before)
    const expanded = new Map<string, boolean>()
    const result = yield* effect.pipe(Effect.provideService(Screen, Screen.of({
      tab: Ref.get(tab),
      update: (change) => Ref.update(tab, change),
      expand: (typeId, value) => Effect.sync(() => void expanded.set(typeId, value)),
      newId: crypto.randomUUIDv7().pipe(Effect.orDie)
    })))
    const after = yield* Ref.get(tab)
    const changed = Object.fromEntries(
      (Object.keys(after) as Array<keyof TabState>).filter((key) => !same(before[key], after[key])).map((key) => [key, after[key]])
    )
    store.setDocument(
      ...(Object.keys(changed).length > 0 ? [tabs.set(changed, store.sessionId)] : []),
      ...[...expanded].map(([typeId, value]) => expandedTypes.set({ expanded: value }, typeId))
    )
    return result
  })