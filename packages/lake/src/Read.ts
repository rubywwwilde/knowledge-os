// Synchronous reads of this device's tables, and the rules for reading what a merge left behind
// (`liveTypes`, `lineage`). The operations use them for their checks before commit, and the
// queries (queries/) for what the web app and MCP show, so the rules are in one place.
import type { LiveStoreSchema, Store as LiveStore } from "@livestore/livestore"
import { Schema, Struct } from "effect"
import { fromKey, type Timestamp } from "./Hlc.ts"
import * as MediaType from "./MediaType.ts"
import { byKey, byOrder, compare } from "./Order.ts"
import {
  clock,
  type FileRow,
  files,
  objects,
  objectTypes,
  type ObjectRow,
  type ObjectTypeRow,
  places,
  relationEndId,
  relationEnds,
  texts
} from "./Schema.ts"
import { formatTypeIds, isSystemObject, recordedTypeIds, systemObjectIds, SystemPropertyId, SystemTypeId } from "./SystemObjects.ts"

type Store = Pick<LiveStore<LiveStoreSchema>, "query">

// An object with its types, in their order, and a text's text: null for any other object, and
// for a text whose text hasn't arrived yet.
export type LakeObject = ObjectRow & { readonly typeIds: ReadonlyArray<string>; readonly text: string | null }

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

// What the Lake has about a file now: its current version and its current placement in a
// watched folder (docs/model.md, "File").
export interface FileFacts {
  readonly id: string
  // Null until the file's first version arrives, which only a merge can leave so.
  readonly version: {
    readonly contentId: string
    readonly size: number
    // The file's modification time when the version was first seen, in UTC to the second.
    readonly modifiedAt: string
  } | null
  // The folder the file is in, or was last seen in (docs/model.md, "Folder"). Null, as `path`
  // then is, for a file that was never in a folder, such as an upload.
  readonly folderId: string | null
  // Relative to that folder.
  readonly path: string | null
  // Gone from the folder: `path` is then the path it was last seen at.
  readonly gone: boolean
  // What the last name in the path says of the bytes, such as `application/pdf`
  // (MediaType.ts). Not recorded: it follows the path, and a file that is gone keeps the one its
  // last path gave it. A file without a path has no name the Lake can read it from.
  readonly mediaType: string
}

// How a file stands that has a content as its current version: here, gone from its folder, or, whether gone or not, with its
// object in the trash.
export type HolderState = "here" | "gone" | "inTrash"

// A file that has a content as its current version.
export interface ContentHolder {
  readonly id: string
  readonly state: HolderState
}

// How many files have a content as their current version, by how they stand.
export type HolderCounts = { readonly [State in HolderState]: number }

const fileFacts = (row: FileRow): FileFacts => ({
  id: row.id,
  version: row.versionAt === ""
    ? null
    : { contentId: row.contentId, size: row.size, modifiedAt: row.modifiedAt },
  folderId: row.folderId,
  path: row.path,
  gone: row.gone,
  mediaType: row.path === null ? MediaType.unknown : MediaType.of(row.path)
})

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

// The objects in place 0 linked to `objectId` in place 1 by relations of `relationClassId` that
// show (Read, `shownRelations`): neither the relation nor its class is in the trash. One query
// for a read the web app makes for every row on a page, such as a property's expected types.
const linkedInPlace0Query = `SELECT e0."objectId" AS "objectId", e0."order" AS "order", e0."relationId" AS "relationId"
  FROM relation_ends e1
  JOIN relation_ends e0 ON e0."relationId" = e1."relationId" AND e0.place = 0
  JOIN objects r ON r.id = e1."relationId" AND r.trashed = 0
  JOIN object_types t ON t."objectId" = e1."relationId" AND t."typeId" = $relationClassId AND t.removed = 0
  JOIN objects c ON c.id = $relationClassId AND c.trashed = 0
  WHERE e1."objectId" = $objectId AND e1.place = 1`
const LinkedRows = Schema.Array(Schema.Struct({ objectId: Schema.String, order: Schema.String, relationId: Schema.String }))

// The reads of the rows whose column is in a list (SPEC-100 F1). Each binds the list as one JSON
// text and has one SQL text, whatever the list's length:
//
//   SELECT … FROM <table> WHERE "<column>" IN (SELECT value FROM json_each($ids))
//
// A list written into the statement, one `?` for each item as LiveStore's query builder writes
// `where(column, "IN", list)`, made a new SQL text for every length of list. Each new text is a new
// prepare and a new entry in LiveStore's cache of 200 statements, and the SQLite build LiveStore
// runs on leaks every prepare's SQL text in its heap, which is capped at 2 GiB. So a Lake whose
// object gathered some ten thousand links ran out of memory, and every write after that failed.
// With one text for each shape below, the few shapes stay prepared in that cache and are reused,
// so the memory no longer grows with the lists. One JSON text is also one bound value, so a list
// of any length is read in one statement: SQLite's limit of 32,766 bound values doesn't apply.
// A value named twice is asked for once, and the rows come in no order. Every list read follows
// this rule; a new one adds its shape here. The values are IDs, which json_each gives as texts.
const inList = (table: string, column: string, columns = "*") =>
  `SELECT ${columns} FROM ${table} WHERE "${column}" IN (SELECT value FROM json_each($ids))`

const ObjectRows = Schema.Array(objects.rowSchema)
const ObjectTypeRows = Schema.Array(objectTypes.rowSchema)
const TextRows = Schema.Array(texts.rowSchema)
const RelationEndRows = Schema.Array(relationEnds.rowSchema)
const TypeRows = Schema.Array(objects.rowSchema.mapFields(Struct.pick(["id", "name", "supertypeId", "trashed", "createdAt"])))
const NamedRows = Schema.Array(objects.rowSchema.mapFields(Struct.pick(["id", "name", "trashed", "createdAt"])))

// The shapes: each table and column a list is read by, and the columns it selects.
export const listShapes = {
  objectsById: { query: inList("objects", "id"), schema: ObjectRows },
  objectTypesByObject: { query: inList("object_types", "objectId"), schema: ObjectTypeRows },
  objectTypesByType: { query: inList("object_types", "typeId"), schema: ObjectTypeRows },
  textsById: { query: inList("texts", "id"), schema: TextRows },
  relationEndsByRelation: { query: inList("relation_ends", "relationId"), schema: RelationEndRows },
  typesById: { query: inList("objects", "id", `id, name, "supertypeId", trashed, "createdAt"`), schema: TypeRows },
  namesById: { query: inList("objects", "id", `id, name, trashed, "createdAt"`), schema: NamedRows }
} as const

// The last key, and the keys that count as missing, among the values of a relation class on one
// object: the ends in `place` of the relations of the class whose object in the other place is
// `otherObjectId`, trash included, as `siblings` gives them. Each is one lookup in the index
// `relation_ends_by_value_order` (Schema.ts), so a new link reads them in the same time however
// many values the object has (SPEC-100 F2). The keys compared are those `isStoredKey` accepts,
// which are ASCII, so SQLite's `max` gives the key `lastValidKey` would.
const sideOf = `"otherObjectId" = $otherObjectId AND place = $place AND "relationClassId" = $relationClassId`
export const lastStoredKeyQuery = `SELECT max("order") AS "order" FROM relation_ends WHERE ${sideOf} AND "orderValid" = 1`
export const missingKeysQuery = `SELECT "relationId" FROM relation_ends WHERE ${sideOf} AND "orderValid" = 0`
const LastKeyRows = Schema.Array(Schema.Struct({ order: Schema.NullOr(Schema.String) }))
const RelationIdRows = Schema.Array(Schema.Struct({ relationId: Schema.String }))

// Files with one content (docs/model.md, "File"). Worked out from the current versions and stored nowhere, so it is right at
// once after an upgrade, a restore or a new folder. An empty file is no copy of another: its size, 0, leaves it out, as it
// does a file whose first version hasn't arrived. SQLite finds the few files that share a content, so a table of tens of
// thousands of files doesn't decode them all to show who has a copy. Neither read has an index of its own: each looks through
// the files once.
const holderState = `CASE WHEN o.trashed THEN 'inTrash' WHEN f.gone THEN 'gone' ELSE 'here' END`
const holdersQuery = `SELECT f.id AS id, ${holderState} AS state
  FROM files f JOIN objects o ON o.id = f.id
  WHERE f."contentId" = $contentId AND f.size > 0`
const repeatedContentsQuery = `SELECT f."contentId" AS "contentId", ${holderState} AS state, count(*) AS files
  FROM files f JOIN objects o ON o.id = f.id
  WHERE f."contentId" IN (SELECT "contentId" FROM files WHERE size > 0 GROUP BY "contentId" HAVING count(*) > 1)
  GROUP BY 1, 2`
const HolderStates = Schema.Literals(["here", "gone", "inTrash"])
const HolderRows = Schema.Array(Schema.Struct({ id: Schema.String, state: HolderStates }))
const RepeatedRows = Schema.Array(Schema.Struct({ contentId: Schema.String, state: HolderStates, files: Schema.Int }))
const holderOrder: Record<HolderState, number> = { here: 0, gone: 1, inTrash: 2 }

// The first objects that aren't the built-in ones, by when they were made. Built-in links have UUIDs, so their IDs say it and
// not a prefix.
const firstOwnObjectsQuery = `SELECT * FROM objects WHERE id NOT IN (SELECT value FROM json_each($ids)) ORDER BY "createdAt", id LIMIT 3`

// An object with a name, as a list of names shows it.
export interface Named {
  readonly id: string
  readonly name: string
}

// A type, as the type tree shows it.
export interface TypeRow extends Named {
  readonly supertypeId: string | null
}

export const makeRead = (store: Store) => {
  // The rows of one shape whose column is in `values`. An empty list asks nothing.
  const rowsIn = <A>(shape: { readonly query: string; readonly schema: Schema.Codec<ReadonlyArray<A>, unknown> }, values: Iterable<string>): ReadonlyArray<A> => {
    const distinct = [...new Set(values)]
    if (distinct.length === 0) return []
    return store.query({ query: shape.query, bindValues: { ids: JSON.stringify(distinct) }, schema: shape.schema })
  }

  const withTypes = (rows: ReadonlyArray<ObjectRow>): Array<LakeObject> => {
    if (rows.length === 0) return []
    const typeRows = new Map<string, Array<ObjectTypeRow>>()
    const ids = rows.map((object) => object.id)
    for (const row of rowsIn(listShapes.objectTypesByObject, ids)) {
      typeRows.set(row.objectId, [...(typeRows.get(row.objectId) ?? []), row])
    }
    const textOf = new Map(
      rowsIn(listShapes.textsById, ids).map((row) => [row.id, row.text])
    )
    return rows.map((row) => ({ ...row, typeIds: liveTypes(typeRows.get(row.id) ?? []), text: textOf.get(row.id) ?? null }))
  }

  // The latest timestamp of any event this device has applied, its own or another device's, or
  // undefined before the first. The clock never gives out a timestamp before it, so a change made
  // here always wins over what this device has already seen. It is one row (Schema.ts, `clock`),
  // so the read takes the same time however many rows the Lake holds.
  const latestStamp = (): Timestamp | undefined => {
    const row = store.query(clock.where({ id: 0 }).first())
    return row === undefined ? undefined : fromKey(row.latest)
  }

  const find = (id: string): LakeObject | undefined => {
    const row = store.query(objects.where({ id }).first())
    return row === undefined ? undefined : withTypes([row])[0]
  }

  const findAll = (ids: Iterable<string>): Map<string, LakeObject> =>
    new Map(
      withTypes(rowsIn(listShapes.objectsById, ids)).map((object) => [object.id, object])
    )

  // The IDs of the objects in place 0 linked to `objectId` (see `linkedInPlace0Query`), in order.
  const linkedInPlace0 = (relationClassId: string, objectId: string): Array<string> =>
    [...store.query({ query: linkedInPlace0Query, bindValues: { relationClassId, objectId }, schema: LinkedRows })]
      .sort(byOrder)
      .map((row) => row.objectId)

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
  // Nearly every rule asks for it, so a Read reads it once: each query run and
  // each operation gets its own Read, and an operation forgets it once it has
  // committed (`forget`), so it is never older than the tables.
  //
  // The rows with a direct supertype are asked for as `supertypeId >= ''`, which every ID
  // satisfies and no missing one does. SQLite finds those through the index
  // `objects_by_supertype`; for `supertypeId IS NOT NULL` it reads every object, so every
  // operation took longer with every file recorded.
  let supertypes: Map<string, string | null> | undefined
  const directSupertypes = () =>
    supertypes ??= new Map(
      store.query(objects.select("id", "supertypeId").where("supertypeId", ">=", "")).map((row) => [row.id, row.supertypeId])
    )
  const forget = () => {
    supertypes = undefined
  }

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
  const isText = (object: LakeObject) => object.typeIds.includes(SystemTypeId.text)
  const isFile = (object: LakeObject) => object.typeIds.includes(SystemTypeId.file)
  const isFolder = (object: LakeObject) => object.typeIds.includes(SystemTypeId.folder)
  // The type that makes the object a file or a folder (SystemObjects.ts, `recordedTypeIds`);
  // undefined for any other object.
  const recordedTypeOf = (object: LakeObject): string | undefined =>
    object.typeIds.find((typeId) => recordedTypeIds.has(typeId))
  // A text's format: the one of its types that is a format (SystemObjects.ts, `formatTypeIds`).
  const formatOf = (object: LakeObject): string | undefined => object.typeIds.find((typeId) => formatTypeIds.has(typeId))

  // `#thing` or a type under it that people can give an object: the types of
  // individual objects such as books and people. A type counts unless it is a
  // system type or sits under one other than `#thing` and `#object`. That way a
  // type left in a loop by two merged offline moves, and so under neither, still
  // counts and can be moved out of the loop. `#document` and the types under it
  // are under `#thing` but don't count: any object can have a type this counts,
  // and only a document can have those.
  const isThingType = (typeId: string) => {
    if (typeId === SystemTypeId.thing) return true
    if (isSystemObject(typeId)) return false
    return !lineage(typeId).some((id) => isSystemObject(id) && id !== SystemTypeId.thing && id !== SystemTypeId.object)
  }

  // `#text` or a type people made under it, such as `#notes`: the types only a
  // text can have (docs/model.md, "Text"). The nearest system type above such a
  // type is `#text`. People's types can't go under `#document` itself or under
  // a format, for now.
  const isTextType = (typeId: string) => lineage(typeId).find(isSystemObject) === SystemTypeId.text

  // An individual object whose types people choose freely: one with a type that
  // `isThingType` counts. A text takes people's types too, beside `#text` and
  // its format, which it keeps, a file beside `#file`, and a folder beside `#folder`
  // (operations/internal/types.ts).
  const isThing = (object: LakeObject) => object.typeIds.some(isThingType)

  // An individual object: an element of `#thing`, a document included. Its
  // properties work alike: it keeps an empty extra property, and its extra
  // properties are placed by records on it.
  const isIndividual = (object: LakeObject) => hasTypeUnder(object, SystemTypeId.thing)

  // Return the winning version event for this holder and content together.
  // File facts intentionally omit the clock used for occurrence-sensitive reads.
  const fileVersionAt = (id: string, contentId: string): string | undefined => {
    const row = store.query(files.where({ id }).first())
    return row?.contentId === contentId && row.versionAt !== "" ? row.versionAt : undefined
  }

  // A file's current version and placement; undefined when the object isn't a file, or is one
  // that no file event has reached yet.
  const fileOf = (id: string): FileFacts | undefined => {
    const row = store.query(files.where({ id }).first())
    return row === undefined ? undefined : fileFacts(row)
  }

  // Every file that is in the folder or was last seen in it, in no order, trash included: the
  // folder watch keeps following a file whose object is in the trash.
  const filesIn = (folderId: string): Array<FileFacts> => store.query(files.where({ folderId })).map(fileFacts)

  // Every file, in no order, trash included.
  const allFiles = (): Array<FileFacts> => store.query(files.where({})).map(fileFacts)

  // The files that have the content as their current version: those that are here, then the gone ones, then those in the
  // trash, each by ID. None for the content of an empty file.
  const filesWithContent = (contentId: string): Array<ContentHolder> =>
    [...store.query({ query: holdersQuery, bindValues: { contentId }, schema: HolderRows })]
      .sort((a, b) => holderOrder[a.state] - holderOrder[b.state] || compare(a.id, b.id))

  // Every content that more than one file has as its current version, with how those files stand. A plain object, so the web
  // app shares what didn't change (apps/web/src/lake/share.ts).
  const repeatedContents = (): Readonly<Record<string, HolderCounts>> => {
    const found: Record<string, HolderCounts> = {}
    for (const { contentId, state, files } of store.query({ query: repeatedContentsQuery, bindValues: {}, schema: RepeatedRows })) {
      found[contentId] = { ...(found[contentId] ?? { here: 0, gone: 0, inTrash: 0 }), [state]: files }
    }
    return found
  }

  // At most three of the objects this Lake holds beside the built-in ones, the trash included, in creation order.
  const firstOwnObjects = (): Array<LakeObject> =>
    withTypes(store.query({ query: firstOwnObjectsQuery, bindValues: { ids: JSON.stringify([...systemObjectIds]) }, schema: ObjectRows }))

  // Every folder, in the trash or not, in no order.
  const folders = (): Array<LakeObject> =>
    withTypes(
      rowsIn(
        listShapes.objectsById,
        store.query(objectTypes.select("objectId").where({ typeId: SystemTypeId.folder, removed: false }))
      )
    )

  // The files now at exactly this path in the folder, the path compared as a string.
  const filesAt = (folderId: string, path: string): Array<FileFacts> =>
    store.query(files.where({ folderId, path, gone: false })).map(fileFacts)

  // A relation class's two properties, by place.
  const placesOf = (relationClassId: string): Array<string> =>
    store.query(places.where({ relationClassId }).orderBy("place", "asc")).map((row) => row.propertyId)

  const placeOf = (propertyId: string) => store.query(places.where({ propertyId }).first())

  const endsOf = (relationIds: ReadonlyArray<string>) =>
    rowsIn(listShapes.relationEndsByRelation, relationIds)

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

  // The values of one property on every object that has some, by the object, each object's in
  // order: what `valuesOfProperty` gives for each of them, in one read. The property names the
  // place of its values, so the object that has them is in the other place. The relations are
  // those of the property's relation class that show, by the rule `valuesByProperty` follows
  // (`shownRelations`), so the two can't differ, even for a relation whose types a merge removed.
  const valuesOfPropertyOnAll = (propertyId: string): Map<string, Array<Value>> => {
    const place = placeOf(propertyId)
    if (place === undefined) return new Map()
    const candidates = store.query(objectTypes.select("objectId").where({ typeId: place.relationClassId }))
    const shown = [...shownRelations(candidates)]
      .flatMap(([relationId, relationClassId]) => relationClassId === place.relationClassId ? [relationId] : [])
    const ends = new Map(endsOf(shown).map((end) => [end.id, end]))
    const entries = shown.flatMap((relationId) => {
      const holder = ends.get(relationEndId(relationId, 1 - place.place))
      const value = ends.get(relationEndId(relationId, place.place))
      return holder === undefined || value === undefined
        ? []
        : [{ holderId: holder.objectId, objectId: value.objectId, order: value.order, relationId }]
    })
    const linked = findAll(entries.map((entry) => entry.objectId))
    const values = new Map<string, Array<Value>>()
    for (const entry of entries.sort(byOrder)) {
      const object = linked.get(entry.objectId)
      if (object === undefined) continue
      const held = values.get(entry.holderId)
      if (held === undefined) values.set(entry.holderId, [{ relationId: entry.relationId, object }])
      else held.push({ relationId: entry.relationId, object })
    }
    return values
  }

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
    if (isIndividual(object)) {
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

  // The last valid key on that side of a new link, or null when there is none (see
  // `lastStoredKeyQuery`).
  const lastStoredKey = (relationClassId: string, place: 0 | 1, otherObjectId: string): string | null =>
    store.query({ query: lastStoredKeyQuery, bindValues: { relationClassId, place, otherObjectId }, schema: LastKeyRows })[0]
      ?.order ?? null

  // The relations on that side whose key counts as missing, in the order they show in: by
  // relation ID, as `byOrder` puts them (see `missingKeysQuery`). Usually none.
  const missingKeys = (relationClassId: string, place: 0 | 1, otherObjectId: string): Array<string> =>
    store.query({ query: missingKeysQuery, bindValues: { relationClassId, place, otherObjectId }, schema: RelationIdRows })
      .map((row) => row.relationId)
      .sort(compare)

  // The types people made: every type under `#thing` that isn't built in (see `isThingType` and
  // `isTextType`), trash left out, in creation order. Only types have a direct supertype, so they
  // are the objects in that map.
  const thingTypes = (): Array<TypeRow> => {
    const ids = [...directSupertypes().keys()]
      .filter((id) => !isSystemObject(id) && (isThingType(id) || isTextType(id)))
    return rowsIn(listShapes.typesById, ids)
      .filter((type) => !type.trashed)
      .sort((a, b) => compare(a.createdAt, b.createdAt) || compare(a.id, b.id))
      .map((type) => ({ id: type.id, name: type.name, supertypeId: type.supertypeId }))
  }

  // The properties people made, trash left out, in creation order. A property's type is always
  // `#property` itself (Schema.ts, a relation class's places), so its rows in `object_types` find
  // them all.
  const propertyNames = (): Array<Named> => {
    const ids = store.query(objectTypes.select("objectId").where({ typeId: SystemTypeId.property, removed: false }))
    return rowsIn(listShapes.namesById, ids)
      .filter((property) => !property.trashed && !isSystemObject(property.id))
      .sort((a, b) => compare(a.createdAt, b.createdAt) || compare(a.id, b.id))
      .map((property) => ({ id: property.id, name: property.name }))
  }

  // The objects of a type and of its subtypes, in no order, trash included.
  // Relations are left out unless the type is `#relation` or under it.
  const allElementsOf = (typeId: string): Array<LakeObject> => {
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
    const ids = rowsIn(listShapes.objectTypesByType, below).map((row) => row.objectId)
    return withTypes(rowsIn(listShapes.objectsById, ids))
      .filter((object) => object.typeIds.some((id) => below.has(id)))
  }

  // The objects of a type and of its subtypes, trash left out, in creation order.
  const elementsOf = (typeId: string): Array<LakeObject> =>
    allElementsOf(typeId)
      .filter((object) => !object.trashed)
      .sort((a, b) => compare(a.createdAt, b.createdAt) || compare(a.id, b.id))

  // An object of the type or of its subtypes that isn't a text, in the trash or not, if there is
  // one: with it, the type can't go under `#text`.
  const elementThatIsNoText = (typeId: string): LakeObject | undefined =>
    allElementsOf(typeId).find((object) => !isText(object))

  return {
    forget,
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
    isText,
    isFile,
    isFolder,
    recordedTypeOf,
    folders,
    allFiles,
    filesWithContent,
    repeatedContents,
    firstOwnObjects,
    fileVersionAt,
    fileOf,
    filesIn,
    filesAt,
    formatOf,
    isThingType,
    isTextType,
    isThing,
    isIndividual,
    placesOf,
    placeOf,
    endsOf,
    fieldsOf,
    valuesOf,
    valuesOfProperty,
    valuesOfPropertyOnAll,
    linkedInPlace0,
    thingTypes,
    propertyNames,
    siblings,
    lastStoredKey,
    missingKeys,
    elementsOf,
    elementThatIsNoText
  }
}

export type Read = ReturnType<typeof makeRead>
