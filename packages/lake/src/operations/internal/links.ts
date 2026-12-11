// The events that link two objects, and those that place an object's extra fields. Pure: they
// read the tables and return drafts, so a compound operation gathers several of them into its
// one commit.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type Draft } from "../../Lake.ts"
import { keyAfter, keysAfter } from "../../Order.ts"
import type { LakeObject, Read } from "../../Read.ts"
import { relationId } from "../../RelationId.ts"
import { SystemRelationClassId } from "../../SystemObjects.ts"
import { label, require, requireNotTrashed, tag } from "./checks.ts"

// The checks before linking two objects: the relation class can link, neither object is in the
// trash, and the two hard rules hold. Expected types refuse nothing. `fresh` holds the objects the
// same commit creates, which aren't in the tables yet: a new object or a number or date, never a
// property or a type.
export const checkLink = Effect.fnUntraced(function*(
  read: Read,
  relationClassId: string,
  objectIds: readonly [string, string],
  fresh: ReadonlySet<string> = new Set()
) {
  const relationClass = yield* require(read, relationClassId)
  if (!read.isRelationClass(relationClass)) {
    return yield* new ChangeRefused({
      id: relationClass.id,
      message: `${label(read, relationClass)} isn't a relation class, so it can't link objects.`
    })
  }
  if (relationClass.trashed) {
    return yield* new ChangeRefused({
      id: relationClass.id,
      message: `${tag(relationClass)} is in the trash, so it can't link objects. Restore it first.`
    })
  }
  // A link made on another device before it saw the trashing still
  // applies; reads show that value marked as in the trash.
  for (const id of objectIds) {
    if (!fresh.has(id)) yield* requireNotTrashed(read, yield* require(read, id), "linked")
  }
  const first = fresh.has(objectIds[0]) ? undefined : read.find(objectIds[0])
  const named = first === undefined ? "A new object" : label(read, first)
  if (relationClass.id === SystemRelationClassId.fields && (first === undefined || !read.isProperty(first))) {
    return yield* new ChangeRefused({ id: objectIds[0], message: `Only a property can be a field: ${named} isn't one.` })
  }
  if (relationClass.id === SystemRelationClassId.expectedTypes && (first === undefined || !read.isType(first))) {
    return yield* new ChangeRefused({ id: objectIds[0], message: `Only a type can be an expected type: ${named} isn't one.` })
  }
  return relationClass
})

// The order keys given out earlier in the same commit, by side (relation class, place, object in
// the other place), so two links in one commit to the same side get keys in order.
export type Pending = Map<string, string>

// The events that link two objects (docs/events.md, "Link"). A new value
// goes at the end on both sides: after the last key either side has given
// out, trash included, so a restored value never shares a key with a new
// one. Keys on that side that count as missing get fresh ones first, in
// the order they show in. A new link reads the relation, then two indexed rows on each side,
// never the list of values on either side, so it costs the same however many links an object
// has gathered (SPEC-100 F2). `at`, when given, is the key on one side instead: for a record that
// must land at a field's current position, or a value that takes a replaced value's place. The
// relation gets it whether it is new, restored or already linked.
export const linkEvents = (
  read: Read,
  relationClassId: string,
  objectIds: readonly [string, string],
  pending: Pending,
  at?: { readonly place: 0 | 1; readonly key: string }
): { readonly id: string; readonly events: Array<Draft> } => {
  const id = relationId(relationClassId, objectIds[0], objectIds[1])
  const existing = read.find(id)
  if (existing !== undefined) {
    const out: Array<Draft> = existing.trashed ? [draft("v1.ObjectRestored", { id })] : []
    if (at !== undefined) {
      const current = read.endsOf([id]).find((end) => end.place === at.place)?.order
      if (at.key !== current) out.push(draft("v1.RelationMoved", { id, place: at.place, order: at.key }))
    }
    return { id, events: out }
  }
  const out: Array<Draft> = []
  const key = (place: 0 | 1) => {
    if (at !== undefined && place === at.place) return at.key
    const other = place === 0 ? objectIds[1] : objectIds[0]
    const slot = JSON.stringify([relationClassId, place, other])
    const last = pending.get(slot)
    if (last !== undefined) {
      const next = keyAfter(last)
      pending.set(slot, next)
      return next
    }
    // Two indexed reads, whatever the number of values on that side (Read.ts, `lastStoredKey`).
    const missing = read.missingKeys(relationClassId, place, other)
    const fresh = keysAfter(read.lastStoredKey(relationClassId, place, other), missing.length + 1)
    missing.forEach((relation, i) => out.push(draft("v1.RelationMoved", { id: relation, place, order: fresh[i]! })))
    const next = fresh[missing.length]!
    pending.set(slot, next)
    return next
  }
  const order = [key(0), key(1)] as const
  out.push(draft("v1.ObjectCreated", { id, typeId: relationClassId, objects: objectIds, order }))
  return { id, events: out }
}

// The keys of the records ⟨P, object⟩ in *fields* on an individual object,
// trash included, by record ID.
export const recordKeys = (read: Read, objectId: string) => read.siblings(SystemRelationClassId.fields, 0, objectId)

// The record events that give `extras` (extra fields, in the order they
// show) the keys in `keys`: a link at that key for a field without a
// record, a move for a record whose key changes.
export const recordEvents = (
  read: Read,
  objectId: string,
  extras: ReadonlyArray<{ readonly property: LakeObject; readonly recordId: string | null }>,
  keys: ReadonlyMap<string, string>
): Array<Draft> => {
  const pending: Pending = new Map()
  const created: Array<Draft> = []
  const moved: Array<Draft> = []
  for (const extra of extras) {
    const key = keys.get(extra.property.id)
    if (key === undefined) continue
    if (extra.recordId === null) {
      created.push(...linkEvents(read, SystemRelationClassId.fields, [extra.property.id, objectId], pending, { place: 0, key }).events)
    } else {
      moved.push(draft("v1.RelationMoved", { id: extra.recordId, place: 0, order: key }))
    }
  }
  return [...created, ...moved]
}
