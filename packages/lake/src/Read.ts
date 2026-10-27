// Synchronous reads of this device's tables, and the rules for reading what a merge left behind
// (`liveTypes`, `lineage`). The operations use them for their checks before commit, and the
// queries (queries/) for what the web app and MCP show, so the rules are in one place.
import type { LiveStoreSchema, Store as LiveStore } from "@livestore/livestore"
import { Schema } from "effect"
import { fromKey, type Timestamp } from "./Hlc.ts"
import { byKey, byOrder, compare } from "./Order.ts"
import { objects, objectTypes, type ObjectRow, type ObjectTypeRow, places, relationEndId, relationEnds } from "./Schema.ts"
import { isSystemObject, SystemPropertyId, SystemTypeId } from "./SystemObjects.ts"

type Store = Pick<LiveStore<LiveStoreSchema>, "query">

// An object with its types, in their order.
export type LakeObject = ObjectRow & { readonly typeIds: ReadonlyArray<string> }

// One value of a field on an object: the object the relation links to it.
export interface Value {
  readonly relationId: string
  // Marked `trashed` when the linked object is in the trash; the value stays.
  readonly object: LakeObject
}

export interface PropertyValues {
  readonly property: LakeObject
  readonly values: ReadonlyArray<Value>
}

// An extra field, with its record on the object when it has one.
export interface ExtraField extends PropertyValues {
  // The relation ⟨property, object⟩ in *fields*, or null when the values alone
  // keep the field on the object.
  readonly recordId: string | null
}

// The fields the object's types record, each with its values, even when empty,
// then its extra fields (docs/model.md, "Field" and "Extra field").
export interface ObjectValues {
  readonly fields: ReadonlyArray<PropertyValues>
  readonly extra: ReadonlyArray<ExtraField>
}

export interface Sibling {
  readonly relationId: string
  readonly order: string
  readonly trashed: boolean
}

// An object's types, in order, from all its rows in `object_types`. A removed
// type keeps its row. When every row is removed, which only a merge of two
// offline removals can do (docs/events.md, "What a merge can break"), the
// object keeps the type removed last: the removal that took the last type has
// no effect. This is decided here rather than in the materializer, because a
// materializer skipping that removal would keep whichever type the second
// removal to arrive named, and devices would disagree.
const liveTypes = (rows: ReadonlyArray<ObjectTypeRow>): Array<string> => {
  const live = rows.filter((row) => !row.removed)
  const kept = live.length > 0
    ? live
    : rows.reduce<Array<ObjectTypeRow>>((last, row) => (last[0] === undefined || row.at > last[0].at ? [row] : last), [])
  return [...kept].sort((a, b) => byKey({ order: a.order, id: a.typeId }, { order: b.order, id: b.typeId }))
    .map((row) => row.typeId)
}

// The timestamp columns, as Schema.ts names them.
const stampColumns = [
  ["objects", "nameAt"],
  ["objects", "supertypeAt"],
  ["objects", "trashedAt"],
  ["object_types", "at"],
  ["relation_ends", "orderAt"]
] as const
const latestStampQuery = `SELECT max(at) AS at FROM (${
  stampColumns.map(([table, column]) => `SELECT max("${column}") AS at FROM "${table}"`).join(" UNION ALL ")
})`
const LatestStamp = Schema.Array(Schema.Struct({ at: Schema.NullOr(Schema.String) }))

export const makeRead = (store: Store) => {
  const withTypes = (rows: ReadonlyArray<ObjectRow>): Array<LakeObject> => {
    if (rows.length === 0) return []
    const typeRows = new Map<string, Array<ObjectTypeRow>>()
    for (const row of store.query(objectTypes.where("objectId", "IN", rows.map((object) => object.id)))) {
      typeRows.set(row.objectId, [...(typeRows.get(row.objectId) ?? []), row])
    }
    return rows.map((row) => ({ ...row, typeIds: liveTypes(typeRows.get(row.id) ?? []) }))
  }

  // The latest timestamp any stored value carries, from this device or another.
  // The clock never gives out a timestamp before it, so a change made here
  // always wins over what this device has already seen.
  const latestStamp = (): Timestamp | undefined => {
    const at = store.query({ query: latestStampQuery, bindValues: {}, schema: LatestStamp })[0]?.at
    return at === null || at === undefined ? undefined : fromKey(at)
  }

  const find = (id: string): LakeObject | undefined => {
    const row = store.query(objects.where({ id }).first())
    return row === undefined ? undefined : withTypes([row])[0]
  }

  const findAll = (ids: Iterable<string>): Map<string, LakeObject> =>
    new Map(withTypes(store.query(objects.where("id", "IN", [...new Set(ids)]))).map((object) => [object.id, object]))

  // Whether every one of the object's types is removed, so it shows only the
  // type removed last (see `liveTypes`).
  const keepsOnlyRemovedType = (objectId: string): boolean => {
    const rows = store.query(objectTypes.where({ objectId }))
    return rows.length > 0 && rows.every((row) => row.removed)
  }

  // The order key of one of the object's types.
  const typeOrder = (objectId: string, typeId: string): string =>
    store.query(objectTypes.where({ objectId, typeId }).first())?.order ?? ""

  // The order keys of an object's types, valid or not, removed ones included.
  const typeOrders = (objectId: string): Array<string> =>
    store.query(objectTypes.where({ objectId })).map((row) => row.order)

  // Every type's direct supertype. `#object` has none and isn't in the map.
  const directSupertypes = () =>
    new Map(store.query(objects.where("supertypeId", "!=", null)).map((row) => [row.id, row.supertypeId]))

  // A type and its supertypes, nearest first. A merge of two offline moves can
  // make a loop (docs/events.md, "What a merge can break"), so the walk stops at
  // the first type it has already seen.
  const lineage = (typeId: string, supertypeOf = directSupertypes()): Array<string> => {
    const chain: Array<string> = []
    let next: string | null = typeId
    while (next !== null && !chain.includes(next)) {
      chain.push(next)
      next = supertypeOf.get(next) ?? null
    }
    return chain
  }

  // Whether one of the object's types is `ancestor` or under it.
  const hasTypeUnder = (object: LakeObject, ancestor: string) => {
    const supertypeOf = directSupertypes()
    return object.typeIds.some((typeId) => lineage(typeId, supertypeOf).includes(ancestor))
  }

  // What sort of thing an object is follows from its types alone.
  const isType = (object: LakeObject) => hasTypeUnder(object, SystemTypeId.type)
  const isRelationClass = (object: LakeObject) => hasTypeUnder(object, SystemTypeId.relationClass)
  const isRelation = (object: LakeObject) => hasTypeUnder(object, SystemTypeId.relation)
  const isProperty = (object: LakeObject) => hasTypeUnder(object, SystemTypeId.property)
  const isNumberOrDate = (object: LakeObject) =>
    object.typeIds.some((typeId) => typeId === SystemTypeId.number || typeId === SystemTypeId.date)

  // `#thing` or a type under it: the types that hold individual objects, such
  // as books and people. A type counts unless it is a system type or sits under
  // one other than `#thing` and `#object`. That way a type left in a loop by two
  // merged offline moves, and so under neither, still counts and can be moved
  // out of the loop.
  const isThingType = (typeId: string) => {
    if (typeId === SystemTypeId.thing) return true
    if (isSystemObject(typeId)) return false
    return !lineage(typeId).some((id) => isSystemObject(id) && id !== SystemTypeId.thing && id !== SystemTypeId.object)
  }

  // An individual object: one with a type that is `#thing` or under it.
  const isThing = (object: LakeObject) => object.typeIds.some(isThingType)

  // A relation class's two properties, by place.
  const placesOf = (relationClassId: string): Array<string> =>
    store.query(places.where({ relationClassId }).orderBy("place", "asc")).map((row) => row.propertyId)

  const placeOf = (propertyId: string) => store.query(places.where({ propertyId }).first())

  const endsOf = (relationIds: ReadonlyArray<string>) =>
    store.query(relationEnds.where("relationId", "IN", [...relationIds]))

  // The relations among `relationIds` that show as values, each with its
  // relation class. A relation in the trash, or of a relation class in the
  // trash, doesn't.
  const shownRelations = (relationIds: ReadonlyArray<string>): Map<string, string> => {
    const relations = findAll(relationIds)
    const classes = findAll([...relations.values()].flatMap((relation) => relation.typeIds))
    const shown = new Map<string, string>()
    for (const relation of relations.values()) {
      const relationClass = classes.get(relation.typeIds[0] ?? "")
      if (!relation.trashed && relationClass !== undefined && !relationClass.trashed) {
        shown.set(relation.id, relationClass.id)
      }
    }
    return shown
  }

  // Every value shown on an object, grouped by property, each group in order.
  // A property P names place p of its relation class; on an object in the
  // other place, it lists the objects in place p.
  const valuesByProperty = (objectId: string): Map<string, Array<Value>> => {
    const own = store.query(relationEnds.where({ objectId }))
    const shown = shownRelations(own.map((end) => end.relationId))
    const ends = new Map(endsOf([...shown.keys()]).map((end) => [end.id, end]))
    const propertiesOf = new Map<string, Array<string>>()
    const entries: Array<{ propertyId: string; relationId: string; objectId: string; order: string }> = []
    for (const end of own) {
      const relationClassId = shown.get(end.relationId)
      if (relationClassId === undefined) continue
      const properties = propertiesOf.get(relationClassId) ?? placesOf(relationClassId)
      propertiesOf.set(relationClassId, properties)
      const otherPlace = 1 - end.place
      const propertyId = properties[otherPlace]
      const other = ends.get(relationEndId(end.relationId, otherPlace))
      if (propertyId === undefined || other === undefined) continue
      entries.push({ propertyId, relationId: end.relationId, objectId: other.objectId, order: other.order })
    }
    const linked = findAll(entries.map((entry) => entry.objectId))
    const values = new Map<string, Array<Value>>()
    for (const entry of [...entries].sort(byOrder)) {
      const object = linked.get(entry.objectId)
      if (object === undefined) continue
      values.set(entry.propertyId, [...(values.get(entry.propertyId) ?? []), { relationId: entry.relationId, object }])
    }
    return values
  }

  // The values of one property shown on an object, in order.
  const valuesOfProperty = (objectId: string, propertyId: string): Array<Value> =>
    valuesByProperty(objectId).get(propertyId) ?? []

  // For each property, when the earliest relation that has the object in the
  // place opposite the property was created, trash included.
  const firstRelationTimes = (objectId: string): Map<string, string> => {
    const own = store.query(relationEnds.where({ objectId }))
    const relations = findAll(own.map((end) => end.relationId))
    const propertiesOf = new Map<string, Array<string>>()
    const first = new Map<string, string>()
    for (const end of own) {
      const relation = relations.get(end.relationId)
      const relationClassId = relation?.typeIds[0]
      if (relation === undefined || relationClassId === undefined) continue
      const properties = propertiesOf.get(relationClassId) ?? placesOf(relationClassId)
      propertiesOf.set(relationClassId, properties)
      const propertyId = properties[1 - end.place]
      if (propertyId === undefined) continue
      const earliest = first.get(propertyId)
      if (earliest === undefined || relation.createdAt < earliest) first.set(propertyId, relation.createdAt)
    }
    return first
  }

  // The fields that these types record for their elements: for each type in
  // order, its supertypes' records from `#object` down, then its own. A property
  // shows once, where it first appears.
  const fieldsOf = (typeIds: ReadonlyArray<string>): Array<LakeObject> => {
    const supertypeOf = directSupertypes()
    const seen = new Set<string>()
    const fields: Array<LakeObject> = []
    for (const typeId of typeIds) {
      for (const type of lineage(typeId, supertypeOf).reverse()) {
        for (const { object } of valuesByProperty(type).get(SystemPropertyId.fields) ?? []) {
          if (seen.has(object.id) || object.trashed || !isProperty(object)) continue
          seen.add(object.id)
          fields.push(object)
        }
      }
    }
    return fields
  }

  // The fields its types record, then its extra fields. On an individual
  // object, records ⟨P, object⟩ in *fields* place its own extra fields. They
  // aren't also shown as the object's own field *Fields*: they are layout, not
  // values. On a type, such records are for its elements, which `fieldsOf`
  // reads.
  const valuesOf = (object: LakeObject): ObjectValues => {
    const typeFields = fieldsOf(object.typeIds)
    const values = valuesByProperty(object.id)
    const placed = new Set(typeFields.map((field) => field.id))
    const recorded: Array<ExtraField> = []
    if (isThing(object)) {
      for (const { object: property, relationId } of values.get(SystemPropertyId.fields) ?? []) {
        if (placed.has(property.id) || property.trashed || !isProperty(property)) continue
        placed.add(property.id)
        recorded.push({ property, values: values.get(property.id) ?? [], recordId: relationId })
      }
      if (!placed.has(SystemPropertyId.fields)) values.delete(SystemPropertyId.fields)
    }
    const firstTime = firstRelationTimes(object.id)
    // A property without a relation here sorts last.
    const byFirstRelation = (a: LakeObject, b: LakeObject) => {
      const [timeA, timeB] = [firstTime.get(a.id), firstTime.get(b.id)]
      if (timeA === timeB) return compare(a.id, b.id)
      return timeA === undefined ? 1 : timeB === undefined ? -1 : compare(timeA, timeB) || compare(a.id, b.id)
    }
    const unrecorded = [...findAll([...values.keys()].filter((id) => !placed.has(id))).values()]
      .sort(byFirstRelation)
      .map((property): ExtraField => ({ property, values: values.get(property.id) ?? [], recordId: null }))
    return {
      fields: typeFields.map((property) => ({ property, values: values.get(property.id) ?? [] })),
      extra: [...recorded, ...unrecorded]
    }
  }

  // The relations of a relation class whose object in the other place is
  // `otherObjectId`, each with the order key of its end in `place`, trash
  // included, in order.
  const siblings = (relationClassId: string, place: 0 | 1, otherObjectId: string): Array<Sibling> => {
    const candidates = store.query(relationEnds.where({ objectId: otherObjectId, place: 1 - place }))
    const relations = [...findAll(candidates.map((end) => end.relationId)).values()]
      .filter((relation) => relation.typeIds[0] === relationClassId)
    const ends = new Map(endsOf(relations.map((relation) => relation.id)).map((end) => [end.id, end]))
    return relations.flatMap((relation) => {
      const end = ends.get(relationEndId(relation.id, place))
      return end === undefined ? [] : [{ relationId: relation.id, order: end.order, trashed: relation.trashed }]
    }).sort(byOrder)
  }

  // The objects of a type and of its subtypes, trash left out, in creation
  // order. Relations are left out unless the type is `#relation` or under it.
  const elementsOf = (typeId: string): Array<LakeObject> => {
    const supertypeOf = directSupertypes()
    const subtypes = new Map<string, Array<string>>()
    for (const [id, supertypeId] of supertypeOf) {
      if (supertypeId !== null) subtypes.set(supertypeId, [...(subtypes.get(supertypeId) ?? []), id])
    }
    const withRelations = lineage(typeId, supertypeOf).includes(SystemTypeId.relation)
    // The visited set also stops a loop left by two merged offline moves.
    const below = new Set<string>()
    const pending = [typeId]
    for (let next = pending.pop(); next !== undefined; next = pending.pop()) {
      if (below.has(next) || (next === SystemTypeId.relation && !withRelations)) continue
      below.add(next)
      pending.push(...(subtypes.get(next) ?? []))
    }
    const ids = store.query(objectTypes.where("typeId", "IN", [...below])).map((row) => row.objectId)
    return withTypes(store.query(objects.where("id", "IN", [...new Set(ids)])))
      .filter((object) => !object.trashed && object.typeIds.some((id) => below.has(id)))
      .sort((a, b) => compare(a.createdAt, b.createdAt) || compare(a.id, b.id))
  }

  return {
    find,
    findAll,
    latestStamp,
    keepsOnlyRemovedType,
    typeOrder,
    typeOrders,
    lineage,
    isType,
    isRelationClass,
    isRelation,
    isProperty,
    isNumberOrDate,
    isThingType,
    isThing,
    placesOf,
    placeOf,
    endsOf,
    fieldsOf,
    valuesOf,
    valuesOfProperty,
    siblings,
    elementsOf
  }
}

export type Read = ReturnType<typeof makeRead>
