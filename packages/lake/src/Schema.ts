// The Knowledge Lake's events and the tables LiveStore builds from them
// (docs/events.md). The events are the truth; the tables can be rebuilt from
// them at any time.
//
// An event's shape never changes under its name. A new shape is a new version,
// and the old one keeps its materializer, so old histories still replay.
// Adding a member to a union is not a new shape: every old event still decodes.
//
// Payloads check only their shape, never product rules such as the naming
// rules (Name.ts). LiveStore decodes every event it applies, and a failed
// decode shuts the store down. A rule inside an event schema could then never
// change under `v1`: a device with a looser rule would crash a device with a
// stricter one when it pulls the event. The rules run in the operations.
import { Events, makeSchema, type MaterializerContextQuery, State } from "@livestore/livestore"
import { Schema } from "effect"
import { isLater, key, Timestamp } from "./Hlc.ts"
import { SystemTypeId } from "./SystemObjects.ts"

// Every value an event can change keeps the timestamp of its last change, as a
// key from Hlc.ts, in the column next to it ending in `At`. A change applies
// only when its timestamp is later (docs/events.md, "The clock").

// One row per object. `supertypeId` is set for types only. `seq` is the position
// of the creating event in the history, so lists can keep creation order. An
// object's types are in `objectTypes`, not here. A relation's name is empty;
// a number's or date's name is its value.
export const objects = State.SQLite.table({
  name: "objects",
  columns: {
    id: State.SQLite.text({ primaryKey: true }),
    name: State.SQLite.text(),
    nameAt: State.SQLite.text(),
    supertypeId: State.SQLite.text({ nullable: true }),
    supertypeAt: State.SQLite.text(),
    trashed: State.SQLite.boolean({ default: false }),
    trashedAt: State.SQLite.text(),
    seq: State.SQLite.integer()
  },
  indexes: [{ name: "objects_by_supertype", columns: ["supertypeId"] }]
})
export type ObjectRow = State.SQLite.FromTable.RowDecoded<typeof objects>

// An object's types, as an ordered list: one row per object and type. `order`
// is a fractional index key among the object's types, as for the order of
// values. A removed type keeps its row, marked `removed`, so an older add that
// arrives later doesn't bring it back. `at` is the last add or removal.
export const objectTypes = State.SQLite.table({
  name: "object_types",
  columns: {
    objectId: State.SQLite.text(),
    typeId: State.SQLite.text(),
    order: State.SQLite.text(),
    removed: State.SQLite.boolean({ default: false }),
    at: State.SQLite.text()
  },
  indexes: [
    { name: "object_types_by_object", columns: ["objectId", "order"] },
    { name: "object_types_by_type", columns: ["typeId"] }
  ]
})
export type ObjectTypeRow = State.SQLite.FromTable.RowDecoded<typeof objectTypes>

// Which relation class and place each property names. Set when the relation
// class is created, and never changed.
export const places = State.SQLite.table({
  name: "places",
  columns: {
    propertyId: State.SQLite.text({ primaryKey: true }),
    relationClassId: State.SQLite.text(),
    place: State.SQLite.integer()
  },
  indexes: [{ name: "places_by_relation_class", columns: ["relationClassId", "place"] }]
})

// One row per place of a relation, so relation classes with more places can be
// added without changing how relations are stored. `order` is where the object
// in this place stands among the values on the object in the other place. The
// pair of relation and place identifies the row; joined, it is the key.
export const relationEnds = State.SQLite.table({
  name: "relation_ends",
  columns: {
    id: State.SQLite.text({ primaryKey: true }),
    relationId: State.SQLite.text(),
    place: State.SQLite.integer(),
    objectId: State.SQLite.text(),
    order: State.SQLite.text(),
    orderAt: State.SQLite.text()
  },
  indexes: [
    { name: "relation_ends_by_relation", columns: ["relationId"] },
    { name: "relation_ends_by_object", columns: ["objectId", "place"] }
  ]
})

// Relation IDs are UUIDs and never contain "/", so a joined pair can't collide.
export const relationEndId = (relationId: string, place: number): string => `${relationId}/${place}`

// The order key of the type an object is created with. The first key a
// fractional index gives out, so later types can go before or after it.
const firstOrder = "a0"

// What every event carries besides its facts: when it was made, and through
// which channel and MCP client. `channel` is a plain string here, not the
// operations' "ui" or "mcp", so a channel added later, such as quarries, still
// decodes on a device that doesn't know it.
export const Meta = Schema.Struct({
  at: Timestamp,
  channel: Schema.String,
  client: Schema.NullOr(Schema.String)
})
export type Meta = typeof Meta.Type

const withMeta = <F extends Schema.Struct.Fields>(fields: F) => Schema.Struct({ ...fields, ...Meta.fields })

// The five shapes of `v1.ObjectCreated`. They are told apart by their keys, so
// a payload matches exactly one of them.

// A type. Only a type has a direct supertype; `#object` alone has none.
export const TypeCreated = withMeta({
  id: Schema.String,
  typeId: Schema.Literal(SystemTypeId.type),
  name: Schema.String,
  supertypeId: Schema.NullOr(Schema.String)
})

// A relation class with its two properties, so a relation class never exists
// with only one. Its direct supertype is always `#relation`.
const PlaceCreated = Schema.Struct({ propertyId: Schema.String, name: Schema.String })
export const RelationClassCreated = withMeta({
  id: Schema.String,
  typeId: Schema.Literal(SystemTypeId.relationClass),
  name: Schema.String,
  places: Schema.Tuple([PlaceCreated, PlaceCreated])
})

// A relation. Its type is its relation class, and it has no name.
// order[i] is the order key of objects[i] among the values on objects[1 - i].
export const RelationCreated = withMeta({
  id: Schema.String,
  typeId: Schema.String,
  objects: Schema.Tuple([Schema.String, Schema.String]),
  order: Schema.Tuple([Schema.String, Schema.String])
})

// A number or a date. Its value is also its name. Text objects come later, with
// bodies.
export const ValueCreated = withMeta({
  id: Schema.String,
  typeId: Schema.Literals([SystemTypeId.number, SystemTypeId.date]),
  value: Schema.String
})

// Any other object. Its type can't be `#type` or `#relation-class`, so a type
// never arrives without a direct supertype, nor a relation class without its
// properties.
const OrdinaryObjectCreated = withMeta({
  id: Schema.String,
  typeId: Schema.String.check(Schema.makeFilter((typeId) =>
    typeId !== SystemTypeId.type && typeId !== SystemTypeId.relationClass
  )),
  name: Schema.String,
  supertypeId: Schema.optionalKey(Schema.Never),
  places: Schema.optionalKey(Schema.Never),
  objects: Schema.optionalKey(Schema.Never),
  order: Schema.optionalKey(Schema.Never),
  value: Schema.optionalKey(Schema.Never)
})

export const ObjectCreated = Schema.Union([
  TypeCreated,
  RelationClassCreated,
  RelationCreated,
  ValueCreated,
  OrdinaryObjectCreated
])
export type ObjectCreated = typeof ObjectCreated.Type

export const events = {
  // One event creates the object with its type and name, so no replay of the
  // history passes through an object without them.
  objectCreated: Events.synced({ name: "v1.ObjectCreated", schema: ObjectCreated }),
  objectRenamed: Events.synced({
    name: "v1.ObjectRenamed",
    schema: withMeta({ id: Schema.String, name: Schema.String })
  }),
  // Adds a type to an object. `order` is its fractional index key among the
  // object's types.
  objectTypeAdded: Events.synced({
    name: "v1.ObjectTypeAdded",
    schema: withMeta({ id: Schema.String, typeId: Schema.String, order: Schema.String })
  }),
  objectTypeRemoved: Events.synced({
    name: "v1.ObjectTypeRemoved",
    schema: withMeta({ id: Schema.String, typeId: Schema.String })
  }),
  typeSupertypeChanged: Events.synced({
    name: "v1.TypeSupertypeChanged",
    schema: withMeta({ id: Schema.String, supertypeId: Schema.String })
  }),
  objectTrashed: Events.synced({ name: "v1.ObjectTrashed", schema: withMeta({ id: Schema.String }) }),
  objectRestored: Events.synced({ name: "v1.ObjectRestored", schema: withMeta({ id: Schema.String }) }),
  // Gives the object in `place` a new order key among the values on the object
  // in the other place.
  relationMoved: Events.synced({
    name: "v1.RelationMoved",
    schema: withMeta({ id: Schema.String, place: Schema.Literals([0, 1]), order: Schema.String })
  })
}

const isTypeCreated = Schema.is(TypeCreated)
const isRelationClassCreated = Schema.is(RelationClassCreated)
const isRelationCreated = Schema.is(RelationCreated)
const isValueCreated = Schema.is(ValueCreated)

// A materializer can't refuse an event: a failing one shuts the store down.
// The rules run in the operations before commit (Lake.ts). An event from
// another device can still break them, and these materializers apply it anyway
// (docs/events.md, "What a merge can break"). An event about an ID that isn't
// there changes nothing.
//
// Each change is applied only when its timestamp is later than the stored one,
// so devices that receive the same events in different orders build the same
// tables. LiveStore's global order keeps an event after the events it depends
// on, so only events made independently arrive in different orders.

const findObject = (query: MaterializerContextQuery, id: string) => query(objects.where({ id }).first())

// Creates the object, or, when it exists, applies each value the event carries
// that is later than the stored one. A second creation of the same object is
// two devices stating the same thing; treating its values like any other
// change keeps the result independent of which creation arrived first.
const createObject = (
  query: MaterializerContextQuery,
  row: { readonly id: string; readonly name: string; readonly supertypeId: string | null },
  at: string,
  seq: number
) => {
  const existing = findObject(query, row.id)
  if (existing === undefined) {
    return [objects.insert({ ...row, nameAt: at, supertypeAt: at, trashed: false, trashedAt: at, seq })]
  }
  const changes = {
    ...(isLater(at, existing.nameAt) ? { name: row.name, nameAt: at } : {}),
    ...(isLater(at, existing.supertypeAt) ? { supertypeId: row.supertypeId, supertypeAt: at } : {}),
    ...(isLater(at, existing.trashedAt) ? { trashed: false, trashedAt: at } : {})
  }
  return Object.keys(changes).length > 0 ? [objects.update(changes).where({ id: row.id })] : []
}

// States that the object has the type, at `order` among its types.
const addType = (query: MaterializerContextQuery, objectId: string, typeId: string, order: string, at: string) => {
  const existing = query(objectTypes.where({ objectId, typeId }).first())
  if (existing === undefined) return [objectTypes.insert({ objectId, typeId, order, removed: false, at })]
  return isLater(at, existing.at)
    ? [objectTypes.update({ order, removed: false, at }).where({ objectId, typeId })]
    : []
}

// The end of a relation in `place`. Its object never changes; its order key is
// a value like any other.
const setEnd = (
  query: MaterializerContextQuery,
  relationId: string,
  place: 0 | 1,
  objectId: string,
  order: string,
  at: string
) => {
  const id = relationEndId(relationId, place)
  const existing = query(relationEnds.where({ id }).first())
  if (existing === undefined) return [relationEnds.insert({ id, relationId, place, objectId, order, orderAt: at })]
  return isLater(at, existing.orderAt) ? [relationEnds.update({ order, orderAt: at }).where({ id })] : []
}

// Applies `changes` to an existing object if `at` is later than `stampedAt`.
const updateObject = <K extends "nameAt" | "supertypeAt" | "trashedAt">(
  query: MaterializerContextQuery,
  id: string,
  stamp: K,
  at: string,
  changes: Partial<ObjectRow>
) => {
  const existing = findObject(query, id)
  return existing !== undefined && isLater(at, existing[stamp])
    ? [objects.update({ ...changes, [stamp]: at }).where({ id })]
    : []
}

const materializers = State.SQLite.materializers(events, {
  "v1.ObjectCreated": (created, { event, query }) => {
    const at = key(created.at)
    const seq = event.seqNum.global
    const object = (id: string, name: string, supertypeId: string | null) =>
      createObject(query, { id, name, supertypeId }, at, seq)
    const typed = (objectId: string, typeId: string) => addType(query, objectId, typeId, firstOrder, at)
    if (isRelationClassCreated(created)) {
      return [
        ...object(created.id, created.name, SystemTypeId.relation),
        ...typed(created.id, SystemTypeId.relationClass),
        ...created.places.flatMap(({ name, propertyId }, place) => [
          ...object(propertyId, name, null),
          ...typed(propertyId, SystemTypeId.property),
          ...(query(places.where({ propertyId }).first()) === undefined
            ? [places.insert({ propertyId, relationClassId: created.id, place })]
            : [])
        ])
      ]
    }
    if (isRelationCreated(created)) {
      return [
        ...object(created.id, "", null),
        ...typed(created.id, created.typeId),
        ...setEnd(query, created.id, 0, created.objects[0], created.order[0], at),
        ...setEnd(query, created.id, 1, created.objects[1], created.order[1], at)
      ]
    }
    if (isValueCreated(created)) {
      return [...object(created.id, created.value, null), ...typed(created.id, created.typeId)]
    }
    if (isTypeCreated(created)) {
      return [...object(created.id, created.name, created.supertypeId), ...typed(created.id, created.typeId)]
    }
    return [...object(created.id, created.name, null), ...typed(created.id, created.typeId)]
  },
  "v1.ObjectRenamed": ({ at, id, name }, { query }) => updateObject(query, id, "nameAt", key(at), { name }),
  "v1.ObjectTypeAdded": ({ at, id, order, typeId }, { query }) =>
    findObject(query, id) === undefined ? [] : addType(query, id, typeId, order, key(at)),
  // The row stays, marked removed. A removal that would leave the object with
  // no type is still stored; reads then keep the type removed last, so the
  // result doesn't depend on which removal arrived first (Read.ts).
  "v1.ObjectTypeRemoved": ({ at, id, typeId }, { query }) => {
    const existing = query(objectTypes.where({ objectId: id, typeId }).first())
    return existing !== undefined && isLater(key(at), existing.at)
      ? [objectTypes.update({ removed: true, at: key(at) }).where({ objectId: id, typeId })]
      : []
  },
  "v1.TypeSupertypeChanged": ({ at, id, supertypeId }, { query }) =>
    updateObject(query, id, "supertypeAt", key(at), { supertypeId }),
  "v1.ObjectTrashed": ({ at, id }, { query }) => updateObject(query, id, "trashedAt", key(at), { trashed: true }),
  "v1.ObjectRestored": ({ at, id }, { query }) => updateObject(query, id, "trashedAt", key(at), { trashed: false }),
  "v1.RelationMoved": ({ at, id, order, place }, { query }) => {
    const end = query(relationEnds.where({ id: relationEndId(id, place) }).first())
    return end === undefined ? [] : setEnd(query, id, place, end.objectId, order, key(at))
  }
})

export const tables = { objects, objectTypes, places, relationEnds }

export const schema = makeSchema({
  events,
  state: State.SQLite.makeState({ tables, materializers })
})
