// Structural sharing for query results (live.ts): a new result with every part that didn't
// change replaced by the same part of the result before. So a result that didn't change is the
// value it was, and a Solid signal holding it notifies nobody; and in a result that did, the rows
// that didn't keep their identity, so only the components that read the changed ones run again.
// A plain object, as query results are made of. Anything else, such as a Date, is compared by
// identity, never as the record of its own keys, which a Date doesn't have.
const isRecord = (value: unknown): value is Record<string, unknown> => {
  if (typeof value !== "object" || value === null) return false
  const prototype: unknown = Object.getPrototypeOf(value)
  return prototype === Object.prototype || prototype === null
}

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
