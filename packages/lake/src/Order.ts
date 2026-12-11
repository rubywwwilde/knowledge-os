// Order keys (docs/model.md, "Value order"). Keys are fractional index strings,
// so a value moves without renumbering the others. Values and an object's types
// are ordered the same way.
import { generateKeyBetween, generateNKeysBetween } from "fractional-indexing"

// Whether fractional indexing accepts the key. A key from another device that
// it doesn't accept counts as missing: it sorts last, and the next link or move
// on its side gives the values there fresh keys. It is never refused, because a
// materializer can't refuse an event.
export const isValidKey = (key: string): boolean => {
  try {
    generateKeyBetween(key, null)
    return true
  } catch {
    return false
  }
}

// Whether the Lake keeps the key as a valid one in its tables (Schema.ts, `relation_ends`'s
// `orderValid`), so that SQLite can find the last one: a key fractional indexing accepts, all of
// whose characters are ASCII. Fractional indexing accepts some keys with other characters, such
// as `a0é`, which another device could send. SQLite compares texts by their UTF-8 bytes and this
// file by UTF-16 code units, and the two orders differ beyond ASCII, so such a key counts as
// missing when a new link reads the last key, and gets a fresh one then, as an invalid key does.
export const isStoredKey = (key: string): boolean => /^[\x00-\x7f]*$/.test(key) && isValidKey(key)

// Keys compare by code unit, which is what fractional indexing expects, never by
// locale.
export const compare = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0)

// Valid keys first, by key, then the ones that count as missing. Equal keys,
// which two devices can give out offline, sort by `id`, so every device shows
// the same order.
export const byKey = (
  a: { readonly order: string; readonly id: string },
  b: { readonly order: string; readonly id: string }
): number => {
  const validA = isValidKey(a.order)
  const validB = isValidKey(b.order)
  if (validA !== validB) return validA ? -1 : 1
  return (validA ? compare(a.order, b.order) : 0) || compare(a.id, b.id)
}

export interface Keyed {
  readonly relationId: string
  readonly order: string
}

export const byOrder = (a: Keyed, b: Keyed): number =>
  byKey({ order: a.order, id: a.relationId }, { order: b.order, id: b.relationId })

// The largest key fractional indexing accepts, or null when there is none.
export const lastValidKey = (keys: Iterable<string>): string | null => {
  let last: string | null = null
  for (const key of keys) {
    if (isValidKey(key) && (last === null || key > last)) last = key
  }
  return last
}

// `n` keys in order, all after `last`.
export const keysAfter = (last: string | null, n: number): Array<string> => generateNKeysBetween(last, null, n)

export const keyAfter = (last: string | null): string => generateKeyBetween(last, null)

export const keyBetween = (lower: string | null, upper: string | null): string => generateKeyBetween(lower, upper)
