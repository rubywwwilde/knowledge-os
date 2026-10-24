// The operations on the Knowledge Lake. Each one checks the rules against this
// device's tables, then commits events. A materializer can't refuse an event,
// so a refused operation must commit nothing (docs/events.md).
//
// The operations are few and general: linking, reordering and trashing edit
// values, a type's fields and a property's expected types alike, because all
// of them are relations.
import { EventSequenceNumber, type LiveStoreEvent } from "@livestore/livestore"
import { Clock, Context, Crypto, Duration, Effect, Layer, Ref, Schedule, Schema, Semaphore } from "effect"
import { Caller } from "./Caller.ts"
import { ChangeRefused, InvalidName, InvalidValue, ObjectNotFound } from "./Errors.ts"
import { later, tick, type Timestamp, zero } from "./Hlc.ts"
import { LakeStore } from "./LakeStore.ts"
import { ObjectName, RequiredName, TypeName } from "./Name.ts"
import { isValidKey, keyAfter, keyBetween, keysAfter, lastValidKey } from "./Order.ts"
import { type LakeObject, makeRead, type ObjectValues } from "./Read.ts"
import { relationId } from "./RelationId.ts"
import { type Meta, type schema } from "./Schema.ts"
import { isSystemObject, SystemRelationClassId, SystemTypeId } from "./SystemObjects.ts"
import { dateId, normalizeDate, normalizeNumber, numberId } from "./Value.ts"

export type { ExtraField, LakeObject, ObjectValues, PropertyValues, Value } from "./Read.ts"

export interface CreateObjectInput {
  readonly name?: string | undefined
  // Defaults to `#thing`. `#thing` or any type under it.
  readonly typeId?: string | undefined
}

export interface CreateTypeInput {
  readonly name: string
  // Defaults to `#thing`, which is the top level for the types people create.
  readonly supertypeId?: string | undefined
}

export interface PlaceInput {
  // The name of the property that names this place.
  readonly name: string
  readonly expectedTypeIds?: ReadonlyArray<string> | undefined
}

export interface CreateRelationClassInput {
  readonly name: string
  readonly places: readonly [PlaceInput, PlaceInput]
}

export interface RelationClassCreated {
  readonly relationClass: LakeObject
  // The properties of place 0 and place 1.
  readonly properties: readonly [LakeObject, LakeObject]
}

export interface LinkInput {
  readonly relationClassId: string
  // The objects in place 0 and place 1.
  readonly objectIds: readonly [string, string]
}

export interface AddValueInput {
  // The object that shows the field.
  readonly id: string
  readonly propertyId: string
  // The object that becomes a value of the field.
  readonly valueId: string
}

export interface MoveRelationInput {
  // The relation whose end in `place` moves among the values on the object in
  // the other place.
  readonly id: string
  readonly place: 0 | 1
  // The relation to put it right after, or null to put it first.
  readonly after: string | null
}

export interface TypeInput {
  readonly id: string
  readonly typeId: string
}

export interface MoveExtraFieldInput {
  // The individual object whose extra field moves.
  readonly id: string
  readonly propertyId: string
  // The extra field to put it right after, or null to put it first.
  readonly after: string | null
}

type Refusal = ObjectNotFound | ChangeRefused
type EventInput = LiveStoreEvent.Input.ForSchema<typeof schema>

// An event before `commit` stamps it with its timestamp, channel, client and
// person.
// The operations build drafts, so no event can leave without them.
type Unstamped<A> = A extends unknown ? Omit<A, keyof Meta> : never
type Draft = EventInput extends infer E ? E extends { readonly name: infer N; readonly args: infer A }
  ? { readonly name: N; readonly args: Unstamped<A> }
  : never : never

const draft = <N extends Draft["name"]>(name: N, args: Extract<Draft, { readonly name: N }>["args"]): Draft =>
  ({ name, args }) as Draft

// A position in an ordered list: an item and its order key, null when the item
// has none yet or its key counts as missing (Order.ts).
interface Slot {
  readonly id: string
  readonly key: string | null
}

const validOrNull = (key: string | undefined): string | null => key !== undefined && isValidKey(key) ? key : null

// Fresh keys after `floor` for the slots without a key. Those slots sort last,
// so the fresh keys keep the order they show in. `floor` is the last valid key
// on that side, trash included, so no fresh key equals one given out before.
const withFreshKeys = (slots: ReadonlyArray<Slot>, floor: string | null) => {
  const fresh = keysAfter(floor, slots.filter((slot) => slot.key === null).length)
  let next = 0
  return slots.map((slot) =>
    slot.key === null ? { id: slot.id, key: fresh[next++]!, fresh: true } : { id: slot.id, key: slot.key, fresh: false }
  )
}

// The keys that change when `movingId` goes right after `afterId`, or first
// when it is null. Slots without a key get fresh ones first. Undefined when
// the item is already there, so nothing is committed.
const planMove = (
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

export class Lake extends Context.Service<Lake, {
  createObject(input: CreateObjectInput): Effect.Effect<LakeObject, Refusal, Caller>
  createType(input: CreateTypeInput): Effect.Effect<LakeObject, Refusal | InvalidName, Caller>
  // Creates a relation class with both its properties, and links each place's
  // expected types.
  createRelationClass(input: CreateRelationClassInput): Effect.Effect<RelationClassCreated, Refusal | InvalidName, Caller>
  // The number or date with this value, created if this device doesn't have it.
  number(input: { readonly value: string }): Effect.Effect<LakeObject, InvalidValue, Caller>
  date(input: { readonly value: string }): Effect.Effect<LakeObject, InvalidValue, Caller>
  rename(input: { readonly id: string; readonly name: string }): Effect.Effect<LakeObject, Refusal | InvalidName, Caller>
  // An individual object's types: `#thing` or any type under it. An object
  // keeps at least one.
  addType(input: TypeInput): Effect.Effect<LakeObject, Refusal, Caller>
  removeType(input: TypeInput): Effect.Effect<LakeObject, Refusal, Caller>
  // Adds the type, then removes every other one, in one commit.
  replaceType(input: TypeInput): Effect.Effect<LakeObject, Refusal, Caller>
  moveType(input: { readonly id: string; readonly supertypeId: string }): Effect.Effect<LakeObject, Refusal, Caller>
  // Restores the relation if it's in the trash, creates it if it doesn't
  // exist, and changes nothing if it exists. Returns the relation.
  link(input: LinkInput): Effect.Effect<LakeObject, Refusal, Caller>
  // Links a value into an object's field: the value goes in the property's
  // place of its relation class, the object in the other. Otherwise as `link`.
  addValue(input: AddValueInput): Effect.Effect<LakeObject, Refusal, Caller>
  moveRelation(input: MoveRelationInput): Effect.Effect<void, Refusal, Caller>
  // Moves an extra field of an individual object. Every extra field without a
  // record first gets one at its current position.
  moveExtraField(input: MoveExtraFieldInput): Effect.Effect<void, Refusal, Caller>
  // Removes a value from an object's field by trashing its relation. If it was
  // the last value of an extra field without a record, the field is recorded
  // first, so it stays on the object, empty.
  removeValue(input: { readonly id: string; readonly relationId: string }): Effect.Effect<void, Refusal, Caller>
  // Trashing a relation removes a value. Trashing a property or a relation
  // class trashes the relation class with both its properties.
  trash(input: { readonly id: string }): Effect.Effect<LakeObject, Refusal, Caller>
  restore(input: { readonly id: string }): Effect.Effect<LakeObject, Refusal, Caller>
  get(id: string): Effect.Effect<LakeObject, ObjectNotFound>
  // The objects of a type and of its subtypes, trash left out, in creation
  // order. Relations only when asked for `#relation` or a type under it.
  elementsOf(typeId: string): Effect.Effect<ReadonlyArray<LakeObject>, Refusal>
  // The fields the elements of a type show, in order.
  fieldsOf(typeId: string): Effect.Effect<ReadonlyArray<LakeObject>, Refusal>
  valuesOf(id: string): Effect.Effect<ObjectValues, ObjectNotFound>
}>()("knowledge-os/lake/Lake") {
  static readonly layer = Layer.effect(
    Lake,
    Effect.gen(function*() {
      const { store } = yield* LakeStore
      const crypto = yield* Crypto.Crypto
      const read = makeRead(store)
      // One write at a time on this device, so no other operation can commit
      // between an operation's checks and its own commit.
      const writes = yield* Semaphore.make(1)

      // The hybrid logical clock (docs/events.md, "The clock"). The device ID
      // is LiveStore's client ID with the session ID, because the browser tabs
      // of one client share a client ID and each runs its own clock.
      const device = `${store.clientId}/${store.sessionId}`
      const lastMade = yield* Ref.make<Timestamp>(zero)
      // A timestamp after every one this device has made or seen, so a change
      // made here wins over every stored value, even one from a device whose
      // clock runs ahead.
      const nextAt = Effect.gen(function*() {
        const now = yield* Clock.currentTimeMillis
        const seen = read.latestStamp() ?? zero
        return yield* Ref.modify(lastMade, (made) => {
          const at = tick(later(made, seen), now, device)
          return [at, at]
        })
      })

      const tag = (object: LakeObject) => `#${object.name} (${object.id})`
      const label = (object: LakeObject) =>
        read.isType(object)
          ? tag(object)
          : read.isRelation(object)
          ? `the relation ${object.id}`
          : `${JSON.stringify(object.name || "Untitled")} (${object.id})`

      const require = Effect.fnUntraced(function*(id: string) {
        const object = read.find(id)
        if (object === undefined) {
          return yield* new ObjectNotFound({ id, message: `No object has the ID ${id}.` })
        }
        return object
      })

      // An existing type, not in the trash, that is `#thing` or under it.
      // `role` says what the caller wants it for, for the refusal.
      const requireThingType = Effect.fnUntraced(function*(typeId: string, role: string, id: string) {
        const type = yield* require(typeId)
        if (!read.isType(type)) {
          return yield* new ChangeRefused({ id, message: `${label(type)} isn't a type, so it can't be ${role}.` })
        }
        if (type.trashed) {
          return yield* new ChangeRefused({ id, message: `${tag(type)} is in the trash, so it can't be ${role}. Restore it first.` })
        }
        if (!read.isThingType(typeId)) {
          return yield* new ChangeRefused({ id, message: `${tag(type)} isn't #thing or a type under it, so it can't be ${role}.` })
        }
        return type
      })

      const requireNotTrashed = Effect.fnUntraced(function*(object: LakeObject, action: string) {
        if (object.trashed) {
          return yield* new ChangeRefused({ id: object.id,
            message: `${label(object)} is in the trash, so it can't be ${action}. Restore it first.` })
        }
      })

      const requireThing = Effect.fnUntraced(function*(object: LakeObject) {
        if (!read.isThing(object)) {
          return yield* new ChangeRefused({ id: object.id,
            message: `${label(object)} isn't an element of #thing, so its types never change.` })
        }
      })

      const requireNotSystem = Effect.fnUntraced(function*(object: LakeObject, action: string) {
        if (isSystemObject(object.id)) {
          return yield* new ChangeRefused({ id: object.id, message: `${label(object)} is built in and can't be ${action}.` })
        }
      })

      const decodeName = Effect.fnUntraced(function*(name: string, rule: typeof ObjectName | typeof RequiredName | typeof TypeName) {
        return yield* Schema.decodeEffect(rule)(name.trim()).pipe(
          Effect.mapError((error) => new InvalidName({ name, message: error.message }))
        )
      })

      // Commits the events and returns once the leader has them on disk, so a
      // process that stops right after an operation keeps what it committed.
      // A commit whose materializer fails returns normally and shuts the store
      // down; the local head then hasn't moved, and that is caught here.
      //
      // LiveStore's types promise only that `upstreamHead` is what the leader
      // has confirmed. That this means "on disk" rests on 0.5.0's leader, which
      // writes the event log before it confirms. The status is polled rather
      // than read from `syncStatusStream`, because that stream reads one shared
      // queue and concurrent subscribers split its updates (found in teloi).
      //
      // Each event gets its own timestamp from the clock, in commit order, and
      // the caller's channel, client and person.
      const commit = Effect.fnUntraced(function*(...drafts: Array<Draft>) {
        const caller = yield* Caller
        const inputs: Array<EventInput> = []
        for (const { args, name } of drafts) {
          const at = yield* nextAt
          // Adding the four fields a draft leaves out gives the event's args.
          inputs.push(
            {
              name,
              args: { ...args, at, channel: caller.channel, client: caller.client, person: caller.person }
            } as EventInput
          )
        }
        const committed = yield* Effect.sync(() => {
          const before = globalSeq(store.syncStatus().localHead)
          store.commit(...inputs)
          const after = globalSeq(store.syncStatus().localHead)
          if (after <= before) throw new Error("The commit did not advance the local head.")
          return after
        })
        yield* Effect.sync(() => globalSeq(store.syncStatus().upstreamHead) >= committed).pipe(
          Effect.repeat({ until: (persisted) => persisted, schedule: Schedule.spaced(Duration.millis(1)) }),
          Effect.timeout(Duration.seconds(10)),
          Effect.orDie
        )
      })

      const newId = crypto.randomUUIDv7().pipe(Effect.orDie)
      const reread = (id: string) => require(id).pipe(Effect.orDie)

      // The events that link two objects (docs/events.md, "Link"). A new value
      // goes at the end on both sides: after the last key either side has given
      // out, trash included, so a restored value never shares a key with a new
      // one. Keys on that side that count as missing get fresh ones first, in
      // the order they show in. `pending` carries the keys given out earlier in
      // the same commit. `at`, when given, is the key in place 0, for a record
      // that must land at a field's current position.
      const linkEvents = (
        relationClassId: string,
        objectIds: readonly [string, string],
        pending: Map<string, string>,
        at?: string
      ): { readonly id: string; readonly events: Array<Draft> } => {
        const id = relationId(relationClassId, objectIds[0], objectIds[1])
        const existing = read.find(id)
        if (existing !== undefined) {
          const out: Array<Draft> = existing.trashed ? [draft("v1.ObjectRestored", { id })] : []
          const current = read.endsOf([id]).find((end) => end.place === 0)?.order
          if (at !== undefined && at !== current) out.push(draft("v1.RelationMoved", { id, place: 0, order: at }))
          return { id, events: out }
        }
        const out: Array<Draft> = []
        const key = (place: 0 | 1) => {
          if (place === 0 && at !== undefined) return at
          const other = place === 0 ? objectIds[1] : objectIds[0]
          const slot = JSON.stringify([relationClassId, place, other])
          const last = pending.get(slot)
          if (last !== undefined) {
            const next = keyAfter(last)
            pending.set(slot, next)
            return next
          }
          const siblings = read.siblings(relationClassId, place, other)
          const missing = siblings.filter((sibling) => !isValidKey(sibling.order))
          const fresh = keysAfter(lastValidKey(siblings.map((sibling) => sibling.order)), missing.length + 1)
          missing.forEach((sibling, i) => out.push(draft("v1.RelationMoved", { id: sibling.relationId, place, order: fresh[i]! })))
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
      const recordKeys = (objectId: string) => read.siblings(SystemRelationClassId.fields, 0, objectId)

      // The record events that give `slots` (extra fields, in the order they
      // show) the keys in `keys`: a link at that key for a field without a
      // record, a move for a record whose key changes.
      const recordEvents = (
        objectId: string,
        extras: ReadonlyArray<{ readonly property: LakeObject; readonly recordId: string | null }>,
        keys: ReadonlyMap<string, string>
      ): Array<Draft> => {
        const pending = new Map<string, string>()
        const created: Array<Draft> = []
        const moved: Array<Draft> = []
        for (const extra of extras) {
          const key = keys.get(extra.property.id)
          if (key === undefined) continue
          if (extra.recordId === null) {
            created.push(...linkEvents(SystemRelationClassId.fields, [extra.property.id, objectId], pending, key).events)
          } else {
            moved.push(draft("v1.RelationMoved", { id: extra.recordId, place: 0, order: key }))
          }
        }
        return [...created, ...moved]
      }

      const createObject = Effect.fn("Lake.createObject")(
        function*(input: CreateObjectInput) {
          const typeId = input.typeId ?? SystemTypeId.thing
          yield* requireThingType(typeId, "the type of a new object", typeId)
          const name = (input.name ?? "").trim()
          const id = yield* newId
          yield* commit(draft("v1.ObjectCreated", { id, typeId, name }))
          return yield* reread(id)
        },
        writes.withPermit
      )

      const createType = Effect.fn("Lake.createType")(
        function*(input: CreateTypeInput) {
          const supertypeId = input.supertypeId ?? SystemTypeId.thing
          yield* requireThingType(supertypeId, "the direct supertype of a new type", supertypeId)
          const name = yield* decodeName(input.name, TypeName)
          const id = yield* newId
          yield* commit(draft("v1.ObjectCreated", { id, typeId: SystemTypeId.type, name, supertypeId }))
          return yield* reread(id)
        },
        writes.withPermit
      )

      const createRelationClass = Effect.fn("Lake.createRelationClass")(
        function*(input: CreateRelationClassInput) {
          // A relation class is a type, so its name follows the type rules.
          const name = yield* decodeName(input.name, TypeName)
          const names = [yield* decodeName(input.places[0].name, RequiredName), yield* decodeName(input.places[1].name, RequiredName)]
          const expected = input.places.map((place) => [...new Set(place.expectedTypeIds ?? [])])
          for (const typeId of expected.flat()) {
            const type = yield* require(typeId)
            if (!read.isType(type)) {
              return yield* new ChangeRefused({ id: typeId, message: `Only a type can be an expected type: ${label(type)} isn't one.` })
            }
            yield* requireNotTrashed(type, "linked")
          }
          const id = yield* newId
          const propertyIds = [yield* newId, yield* newId] as const
          const pending = new Map<string, string>()
          // ⟨type, property⟩ in *expected types*, for each place's property.
          const links = expected.flatMap((typeIds, place) =>
            typeIds.flatMap((typeId) =>
              linkEvents(SystemRelationClassId.expectedTypes, [typeId, propertyIds[place === 0 ? 0 : 1]], pending).events
            )
          )
          yield* commit(
            draft("v1.ObjectCreated", {
              id,
              typeId: SystemTypeId.relationClass,
              name,
              places: [{ propertyId: propertyIds[0], name: names[0]! }, { propertyId: propertyIds[1], name: names[1]! }]
            }),
            ...links
          )
          return {
            relationClass: yield* reread(id),
            properties: [yield* reread(propertyIds[0]), yield* reread(propertyIds[1])] as const
          }
        },
        writes.withPermit
      )

      // Numbers and dates have IDs computed from their value, so asking for one
      // this device has commits nothing.
      const ensureValue = Effect.fnUntraced(function*(id: string, typeId: typeof SystemTypeId.number | typeof SystemTypeId.date, value: string) {
        if (read.find(id) === undefined) yield* commit(draft("v1.ObjectCreated", { id, typeId, value }))
        return yield* reread(id)
      })

      const number = Effect.fn("Lake.number")(
        function*(input: { readonly value: string }) {
          const value = normalizeNumber(input.value)
          if (value === undefined) {
            return yield* new InvalidValue({ value: input.value,
              message: `${JSON.stringify(input.value)} isn't a number. Write it in digits, with an optional \"-\" and a decimal point, such as -3 or 0.1.` })
          }
          return yield* ensureValue(numberId(value), SystemTypeId.number, value)
        },
        writes.withPermit
      )

      const date = Effect.fn("Lake.date")(
        function*(input: { readonly value: string }) {
          const value = normalizeDate(input.value)
          if (value === undefined) {
            return yield* new InvalidValue({ value: input.value,
              message: `${JSON.stringify(input.value)} isn't a calendar day. Write it as YYYY-MM-DD, such as 1965-08-01.` })
          }
          return yield* ensureValue(dateId(value), SystemTypeId.date, value)
        },
        writes.withPermit
      )

      const rename = Effect.fn("Lake.rename")(
        function*(input: { readonly id: string; readonly name: string }) {
          const object = yield* require(input.id)
          yield* requireNotSystem(object, "renamed")
          if (read.isRelation(object)) {
            return yield* new ChangeRefused({ id: object.id, message: `${label(object)} has no name to change.` })
          }
          if (read.isNumberOrDate(object)) {
            return yield* new ChangeRefused({ id: object.id,
              message: `${object.name} is a value, and its name is its value. Link another value instead.` })
          }
          // A relation class is a type and follows the type rules.
          const rule = read.isProperty(object) ? RequiredName : read.isType(object) ? TypeName : ObjectName
          const name = yield* decodeName(input.name, rule)
          // The same name changes nothing, so there is nothing to commit.
          if (name === object.name) return object
          yield* commit(draft("v1.ObjectRenamed", { id: object.id, name }))
          return yield* reread(object.id)
        },
        writes.withPermit
      )

      // The event that adds a type at the end of the object's types.
      const typeAdded = (object: LakeObject, typeId: string) =>
        draft("v1.ObjectTypeAdded", { id: object.id, typeId, order: keyAfter(lastValidKey(read.typeOrders(object.id))) })

      // An individual object's types are `#thing` or any type under it, in any
      // direction. Adding or removing one writes and removes no values.
      const addType = Effect.fn("Lake.addType")(
        function*(input: TypeInput) {
          const object = yield* require(input.id)
          yield* requireThing(object)
          const type = yield* requireThingType(input.typeId, "a type of an object", object.id)
          if (object.typeIds.includes(type.id)) return object
          // An object left showing only the type removed last, after two merged
          // removals, keeps that type when another is added: it is added back
          // in the same commit, at its old position.
          const kept = object.typeIds[0]
          const keep = kept !== undefined && read.keepsOnlyRemovedType(object.id)
            ? [draft("v1.ObjectTypeAdded", { id: object.id, typeId: kept, order: read.typeOrder(object.id, kept) })]
            : []
          yield* commit(...keep, typeAdded(object, type.id))
          return yield* reread(object.id)
        },
        writes.withPermit
      )

      // A type in the trash can still be removed from an object.
      const removeType = Effect.fn("Lake.removeType")(
        function*(input: TypeInput) {
          const object = yield* require(input.id)
          yield* requireThing(object)
          const type = yield* require(input.typeId)
          if (!object.typeIds.includes(type.id)) return object
          if (object.typeIds.length === 1) {
            return yield* new ChangeRefused({ id: object.id,
              message: `${tag(type)} is the only type of ${label(object)}, and an object keeps at least one type. Replace it instead.` })
          }
          yield* commit(draft("v1.ObjectTypeRemoved", { id: object.id, typeId: type.id }))
          return yield* reread(object.id)
        },
        writes.withPermit
      )

      const replaceType = Effect.fn("Lake.replaceType")(
        function*(input: TypeInput) {
          const object = yield* require(input.id)
          yield* requireThing(object)
          const type = yield* requireThingType(input.typeId, "an object's type", object.id)
          if (object.typeIds.length === 1 && object.typeIds[0] === type.id) return object
          // Adding first means the object never passes through having no type.
          yield* commit(
            ...(object.typeIds.includes(type.id) ? [] : [typeAdded(object, type.id)]),
            ...object.typeIds.filter((typeId) => typeId !== type.id)
              .map((typeId) => draft("v1.ObjectTypeRemoved", { id: object.id, typeId }))
          )
          return yield* reread(object.id)
        },
        writes.withPermit
      )

      const moveType = Effect.fn("Lake.moveType")(
        function*(input: { readonly id: string; readonly supertypeId: string }) {
          const type = yield* require(input.id)
          if (!read.isType(type)) {
            return yield* new ChangeRefused({ id: type.id, message: `${label(type)} isn't a type, so it has no supertype to change.` })
          }
          yield* requireNotSystem(type, "moved")
          if (!read.isThingType(type.id)) {
            return yield* new ChangeRefused({ id: type.id, message: `${tag(type)} isn't under #thing and can't be moved.` })
          }
          const supertype = yield* requireThingType(input.supertypeId, "a direct supertype", type.id)
          if (supertype.id === type.supertypeId) return type
          if (read.lineage(supertype.id).includes(type.id)) {
            return yield* new ChangeRefused({ id: type.id,
              message: `${tag(type)} can't go under ${supertype.id === type.id ? "itself" : `its own subtype ${tag(supertype)}`}.` })
          }
          yield* commit(draft("v1.TypeSupertypeChanged", { id: type.id, supertypeId: supertype.id }))
          return yield* reread(type.id)
        },
        writes.withPermit
      )

      const link = Effect.fn("Lake.link")(
        function*(input: LinkInput) {
          const relationClass = yield* require(input.relationClassId)
          if (!read.isRelationClass(relationClass)) {
            return yield* new ChangeRefused({ id: relationClass.id,
              message: `${label(relationClass)} isn't a relation class, so it can't link objects.` })
          }
          if (relationClass.trashed) {
            return yield* new ChangeRefused({ id: relationClass.id,
              message: `${tag(relationClass)} is in the trash, so it can't link objects. Restore it first.` })
          }
          const first = yield* require(input.objectIds[0])
          const second = yield* require(input.objectIds[1])
          // A link made on another device before it saw the trashing still
          // applies; reads show that value marked as in the trash.
          yield* requireNotTrashed(first, "linked")
          yield* requireNotTrashed(second, "linked")
          // The two hard rules. Expected types refuse nothing.
          if (relationClass.id === SystemRelationClassId.fields && !read.isProperty(first)) {
            return yield* new ChangeRefused({ id: first.id, message: `Only a property can be a field: ${label(first)} isn't one.` })
          }
          if (relationClass.id === SystemRelationClassId.expectedTypes && !read.isType(first)) {
            return yield* new ChangeRefused({ id: first.id, message: `Only a type can be an expected type: ${label(first)} isn't one.` })
          }
          const linked = linkEvents(relationClass.id, [first.id, second.id], new Map())
          if (linked.events.length > 0) yield* commit(...linked.events)
          return yield* reread(linked.id)
        },
        writes.withPermit
      )

      // Takes no permit itself: which place a property names never changes, and
      // `link` takes the permit for its checks and its commit.
      const addValue = Effect.fn("Lake.addValue")(function*(input: AddValueInput) {
        const property = yield* require(input.propertyId)
        const place = read.isProperty(property) ? read.placeOf(property.id) : undefined
        if (place === undefined) {
          return yield* new ChangeRefused({ id: input.id, message: `${label(property)} isn't a property, so it isn't a field to add a value to.` })
        }
        return yield* link({
          relationClassId: place.relationClassId,
          objectIds: place.place === 0 ? [input.valueId, input.id] : [input.id, input.valueId]
        })
      })

      const moveRelation = Effect.fn("Lake.moveRelation")(
        function*(input: MoveRelationInput) {
          const relation = yield* require(input.id)
          if (!read.isRelation(relation)) {
            return yield* new ChangeRefused({ id: relation.id, message: `${label(relation)} isn't a relation, so it isn't a value to move.` })
          }
          if (relation.trashed) {
            return yield* new ChangeRefused({ id: relation.id, message: `${label(relation)} is in the trash. Restore it before moving it.` })
          }
          const relationClassId = relation.typeIds[0] ?? ""
          const other = read.endsOf([relation.id]).find((end) => end.place !== input.place)
          if (other === undefined) {
            return yield* new ChangeRefused({ id: relation.id, message: `${label(relation)} has no object in place ${1 - input.place}.` })
          }
          const all = read.siblings(relationClassId, input.place, other.objectId)
          const live = all.filter((sibling) => !sibling.trashed)
          if (input.after !== null && (input.after === relation.id || !live.some((sibling) => sibling.relationId === input.after))) {
            return yield* new ChangeRefused({ id: relation.id,
              message: `${input.after} isn't another value next to ${label(relation)}, so it can't go after it.` })
          }
          const changes = planMove(
            live.map((sibling) => ({ id: sibling.relationId, key: validOrNull(sibling.order) })),
            lastValidKey(all.map((sibling) => sibling.order)),
            relation.id,
            input.after
          )
          if (changes === undefined || changes.size === 0) return
          yield* commit(...[...changes].map(([id, order]) => draft("v1.RelationMoved", { id, place: input.place, order })))
        },
        writes.withPermit
      )

      // A record ⟨P, object⟩ in *fields* on the object itself is stored only
      // when an extra field needs it (docs/model.md, "Extra field").
      const moveExtraField = Effect.fn("Lake.moveExtraField")(
        function*(input: MoveExtraFieldInput) {
          const object = yield* require(input.id)
          if (!read.isThing(object)) {
            return yield* new ChangeRefused({ id: object.id,
              message: `${label(object)} isn't an individual object, so its extra fields can't be moved.` })
          }
          const extras = read.valuesOf(object).extra
          const isExtra = (propertyId: string) => extras.some((extra) => extra.property.id === propertyId)
          if (!isExtra(input.propertyId)) {
            return yield* new ChangeRefused({ id: object.id,
              message: `${input.propertyId} isn't an extra field of ${label(object)}. A type's fields are moved on the type.` })
          }
          if (input.after !== null && (input.after === input.propertyId || !isExtra(input.after))) {
            return yield* new ChangeRefused({ id: object.id,
              message: `${input.after} isn't another extra field of ${label(object)}, so the field can't go after it.` })
          }
          const records = recordKeys(object.id)
          const keyOf = new Map(records.map((record) => [record.relationId, record.order]))
          const changes = planMove(
            extras.map((extra) => ({
              id: extra.property.id,
              key: extra.recordId === null ? null : validOrNull(keyOf.get(extra.recordId))
            })),
            lastValidKey(records.map((record) => record.order)),
            input.propertyId,
            input.after
          )
          if (changes === undefined || changes.size === 0) return
          yield* commit(...recordEvents(object.id, extras, changes))
        },
        writes.withPermit
      )

      const removeValue = Effect.fn("Lake.removeValue")(
        function*(input: { readonly id: string; readonly relationId: string }) {
          const object = yield* require(input.id)
          const relation = yield* require(input.relationId)
          if (!read.isRelation(relation)) {
            return yield* new ChangeRefused({ id: relation.id, message: `${label(relation)} isn't a relation, so it isn't a value.` })
          }
          yield* requireNotSystem(relation, "removed")
          const own = read.endsOf([relation.id]).find((end) => end.objectId === object.id)
          if (own === undefined) {
            return yield* new ChangeRefused({ id: relation.id, message: `${label(relation)} isn't a value on ${label(object)}.` })
          }
          if (relation.trashed) return
          const recorded: Array<Draft> = []
          // Only an individual object keeps an empty extra field. On the other
          // object of the relation, the field goes when its last value does.
          if (read.isThing(object)) {
            const propertyId = read.placesOf(relation.typeIds[0] ?? "")[1 - own.place]
            const extras = read.valuesOf(object).extra
            const index = extras.findIndex((extra) => extra.property.id === propertyId)
            const field = extras[index]
            if (field !== undefined && field.recordId === null && field.values.length === 1 &&
              field.values[0]?.relationId === relation.id) {
              // Record the field at its current position. The extra fields
              // without a record before it are recorded too, so none of them
              // moves.
              const before = extras.slice(0, index + 1)
              const records = recordKeys(object.id)
              const keyOf = new Map(records.map((record) => [record.relationId, record.order]))
              const keyed = withFreshKeys(
                before.map((extra) => ({ id: extra.property.id, key: extra.recordId === null ? null : validOrNull(keyOf.get(extra.recordId)) })),
                lastValidKey(records.map((record) => record.order))
              )
              const keys = new Map(keyed.filter((slot) => slot.fresh).map((slot) => [slot.id, slot.key]))
              recorded.push(...recordEvents(object.id, before, keys))
            }
          }
          yield* commit(...recorded, draft("v1.ObjectTrashed", { id: relation.id }))
        },
        writes.withPermit
      )

      // What goes to the trash and comes back together: a relation class with
      // both its properties, whichever of the three is asked for.
      const trashGroup = (object: LakeObject): Array<string> => {
        if (read.isRelationClass(object)) return [object.id, ...read.placesOf(object.id)]
        const place = read.isProperty(object) ? read.placeOf(object.id) : undefined
        return place === undefined ? [object.id] : [place.relationClassId, ...read.placesOf(place.relationClassId)]
      }

      // Trashing something already in the trash, or restoring something that
      // isn't, commits nothing.
      const trash = Effect.fn("Lake.trash")(
        function*(input: { readonly id: string }) {
          const object = yield* require(input.id)
          yield* requireNotSystem(object, "moved to the trash")
          if (read.isNumberOrDate(object)) {
            return yield* new ChangeRefused({ id: object.id,
              message: `${object.name} is a value that never changes and can't be moved to the trash. Remove its relation instead.` })
          }
          const members = read.findAll(trashGroup(object))
          const ids = [...members.values()].filter((member) => !member.trashed).map((member) => member.id)
          if (ids.length > 0) yield* commit(...ids.map((id) => draft("v1.ObjectTrashed", { id })))
          return yield* reread(object.id)
        },
        writes.withPermit
      )

      const restore = Effect.fn("Lake.restore")(
        function*(input: { readonly id: string }) {
          const object = yield* require(input.id)
          const members = read.findAll(trashGroup(object))
          const ids = [...members.values()].filter((member) => member.trashed).map((member) => member.id)
          if (ids.length > 0) yield* commit(...ids.map((id) => draft("v1.ObjectRestored", { id })))
          return yield* reread(object.id)
        },
        writes.withPermit
      )

      const get = Effect.fn("Lake.get")(function*(id: string) {
        return yield* require(id)
      })

      const requireType = Effect.fnUntraced(function*(typeId: string, what: string) {
        const type = yield* require(typeId)
        if (!read.isType(type)) {
          return yield* new ChangeRefused({ id: typeId, message: `${label(type)} isn't a type, so it has no ${what}.` })
        }
        return type
      })

      const elementsOf = Effect.fn("Lake.elementsOf")(function*(typeId: string) {
        yield* requireType(typeId, "elements")
        return read.elementsOf(typeId)
      })

      const fieldsOf = Effect.fn("Lake.fieldsOf")(function*(typeId: string) {
        yield* requireType(typeId, "fields")
        return read.fieldsOf([typeId])
      })

      const valuesOf = Effect.fn("Lake.valuesOf")(function*(id: string) {
        return read.valuesOf(yield* require(id))
      })

      return Lake.of({
        createObject,
        createType,
        createRelationClass,
        number,
        date,
        rename,
        addType,
        removeType,
        replaceType,
        moveType,
        link,
        addValue,
        moveRelation,
        moveExtraField,
        removeValue,
        trash,
        restore,
        get,
        elementsOf,
        fieldsOf,
        valuesOf
      })
    })
  )
}

// Sync status heads are strings in LiveStore's notation. Only the global part
// orders events across the leader boundary.
const globalSeq = (head: string): number => EventSequenceNumber.Client.fromString(head).global
