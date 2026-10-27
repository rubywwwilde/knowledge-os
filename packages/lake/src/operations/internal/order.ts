// Planning order keys in an ordered list: values on an object, its extra fields.
import { isValidKey, keyBetween, keysAfter } from "../../Order.ts"

// A position in an ordered list: an item and its order key, null when the item
// has none yet or its key counts as missing (Order.ts).
export interface Slot {
  readonly id: string
  readonly key: string | null
}

export const validOrNull = (key: string | undefined): string | null => key !== undefined && isValidKey(key) ? key : null

// Fresh keys after `floor` for the slots without a key. Those slots sort last,
// so the fresh keys keep the order they show in. `floor` is the last valid key
// on that side, trash included, so no fresh key equals one given out before.
export const withFreshKeys = (slots: ReadonlyArray<Slot>, floor: string | null) => {
  const fresh = keysAfter(floor, slots.filter((slot) => slot.key === null).length)
  let next = 0
  return slots.map((slot) =>
    slot.key === null ? { id: slot.id, key: fresh[next++]!, fresh: true } : { id: slot.id, key: slot.key, fresh: false }
  )
}

// The keys that change when `movingId` goes right after `afterId`, or first
// when it is null. Slots without a key get fresh ones first. Undefined when
// the item is already there, so nothing is committed.
export const planMove = (
  slots: ReadonlyArray<Slot>,
  floor: string | null,
  movingId: string,
  afterId: string | null
): Map<string, string> | undefined => {
  const others = slots.filter((slot) => slot.id !== movingId)
  const index = afterId === null ? 0 : others.findIndex((slot) => slot.id === afterId) + 1
  if (slots.findIndex((slot) => slot.id === movingId) === index) return undefined
  const keyed = withFreshKeys(slots, floor)
  const changes = new Map(keyed.filter((slot) => slot.fresh).map((slot) => [slot.id, slot.key]))
  const rest = keyed.filter((slot) => slot.id !== movingId)
  const lower = rest[index - 1]?.key ?? null
  const upper = rest[index]?.key ?? null
  if (lower === null || upper === null || lower < upper) {
    changes.set(movingId, keyBetween(lower, upper))
    return changes
  }
  // The two neighbours share a key, which happens when two devices added
  // values offline. No key fits between them, so every item gets a fresh key
  // in the new order.
  const original = new Map(slots.map((slot) => [slot.id, slot.key]))
  const ordered = [...rest.slice(0, index).map((slot) => slot.id), movingId, ...rest.slice(index).map((slot) => slot.id)]
  const keys = keysAfter(null, ordered.length)
  ordered.forEach((id, i) => {
    const key = keys[i]!
    if (key === original.get(id)) changes.delete(id)
    else changes.set(id, key)
  })
  return changes
}
