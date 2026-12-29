// The Knowledge Lake's events and the tables LiveStore builds from them
// (docs/events.md). The events are the truth; the tables can be rebuilt from
// them at any time.
//
// Exported only for what runs LiveStore itself: the web app's leader worker
// (apps/web/src/lake/worker.ts), the sync server, which refuses an event it
// can't read (apps/server/src/SyncServer.ts), and the schema the web app adds
// its client documents to. Code that reads or changes the Lake uses the queries and the
// operations instead.
//
// An event's shape never changes under its name. A new shape is a new version,
// and the old one keeps its materializer, so old histories still replay.
// Adding a member to a union is not a new shape: every old event still decodes.
// Nor is adding an optional field: older code ignores it, and newer code reads
// an older event without it (checked on Effect 4.0.4 and LiveStore 0.5.0).
//
// Payloads check only their shape, never product rules such as the naming
// rules (Name.ts). LiveStore decodes every event it applies, and a failed
// decode shuts the store down. A rule inside an event schema could then never
// change under `v1`: a device with a looser rule would crash a device with a
// stricter one when it pulls the event. The rules run in the operations.
import { Events, makeSchema, State } from "@livestore/livestore"
import { Schema } from "effect"
import { key, Timestamp } from "./Hlc.ts"
export { key as clockKey } from "./Hlc.ts"
import { isStoredKey } from "./Order.ts"
import { SystemTypeId } from "./SystemObjects.ts"

// Every value an event can change keeps the timestamp of its last change, as a
// key from Hlc.ts, in the column next to it ending in `At`. A change applies
// only when its timestamp is later (docs/events.md, "The clock").

// One row per object. `supertypeId` is set for types only. `createdAt` is the
// timestamp of the object's earliest creation event, so lists keep creation
// order, the same on every device. An object's types are in `objectTypes`, not
// here. A relation's name is empty; a number's or date's name is its value.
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
    createdAt: State.SQLite.text()
  },
  indexes: [{ name: "objects_by_supertype", columns: ["supertypeId"] }]
})
export type ObjectRow = State.SQLite.FromTable.RowDecoded<typeof objects>

// An object's types, as an ordered list: one row per object and type. `order`
// is a fractional index key among the object's types, as for the order of
// values. A removed type keeps its row, marked `removed`, so an older add that
// arrives later doesn't bring it back. `at` is the last add or removal. An
// object has one row per type, which the unique index enforces.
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
    { name: "object_types_by_object_and_type", columns: ["objectId", "typeId"], isUnique: true },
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
//
// Three columns are derived from the events for one read: the last key among the values of a
// relation class on an object, which every new link needs (operations/internal/links.ts). They
// let it be one indexed lookup, so a link costs the same however many links the object has
// (SPEC-100 F2). `otherObjectId` is the object in the other place, whose values this end orders,
// and `relationClassId` the relation's class: neither ever changes, since the relation's ID is
// made from them. `orderValid` says whether `order` is a key the Lake reads as one
// (Order.ts, `isStoredKey`); it always describes the `order` the row holds.
export const relationEnds = State.SQLite.table({
  name: "relation_ends",
  columns: {
    id: State.SQLite.text({ primaryKey: true }),
    relationId: State.SQLite.text(),
    place: State.SQLite.integer(),
    objectId: State.SQLite.text(),
    order: State.SQLite.text(),
    orderAt: State.SQLite.text(),
    otherObjectId: State.SQLite.text(),
    relationClassId: State.SQLite.text(),
    orderValid: State.SQLite.boolean()
  },
  indexes: [
    { name: "relation_ends_by_relation", columns: ["relationId"] },
    { name: "relation_ends_by_object", columns: ["objectId", "place"] },
    {
      name: "relation_ends_by_value_order",
      columns: ["otherObjectId", "place", "relationClassId", "orderValid", "order"]
    }
  ]
})

// Relation IDs are UUIDs and never contain "/", so a joined pair can't collide.
export const relationEndId = (relationId: string, place: number): string => `${relationId}/${place}`

// A text's text now (docs/model.md, "Text"), exactly as given. Earlier texts are in the history.
export const texts = State.SQLite.table({
  name: "texts",
  columns: {
    id: State.SQLite.text({ primaryKey: true }),
    text: State.SQLite.text(),
    textAt: State.SQLite.text()
  }
})

// A file's current version and its current placement in a watched folder (docs/model.md,
// "File"): two values that change independently, each with its own timestamp. Earlier versions
// and placements are in the history.
//
// The version: `contentId` is `sha256:` and the hash of its bytes, `size` the number of bytes,
// `modifiedAt` the file's modification time as the file system reported it when the version was
// first seen, in UTC to the second. `versionAt` is empty while no version has arrived.
//
// The placement: `folderId` is the folder's object (docs/model.md, "Folder") and `path` is
// relative to that folder. Both are null for a file that was never in a folder, such as an
// upload. `gone` says the file is no longer at `path`, which stays as the path it was last seen
// at. `placementAt` is the time of the latest placement's start and `goneAt` of the
// latest going, each empty while there is none: the file is gone when it went after its latest
// placement started. Two timestamps, because the path comes from the latest placement whether or
// not a going followed.
export const files = State.SQLite.table({
  name: "files",
  columns: {
    id: State.SQLite.text({ primaryKey: true }),
    contentId: State.SQLite.text(),
    size: State.SQLite.integer(),
    modifiedAt: State.SQLite.text(),
    versionAt: State.SQLite.text(),
    folderId: State.SQLite.text({ nullable: true }),
    path: State.SQLite.text({ nullable: true }),
    gone: State.SQLite.boolean({ default: false }),
    placementAt: State.SQLite.text(),
    goneAt: State.SQLite.text()
  },
  // Recording a file looks for the file already at its path in its folder, and the folder watch
  // reads every file of one folder.
  indexes: [{ name: "files_by_folder_and_path", columns: ["folderId", "path"] }]
})
export type FileRow = State.SQLite.FromTable.RowDecoded<typeof files>

// The latest timestamp of any event this device has applied, its own or another device's, as a
// key from Hlc.ts: one row, with `id` 0, and no row before the first event. The clock reads it
// before every commit (Lake.ts), so that read is of one row however many rows the Lake holds;
// reading the latest of every `At` column instead took longer with every file recorded. Every
// materializer raises it (`withClock`), so it is right after a restart, after events arrive from
// another device, and after the tables are rebuilt from the history.
//
// The table has no primary key, on purpose: a unique index keeps it to one row instead. A change
// made here while a batch of pulled events is being applied can turn out to belong after that
// batch. LiveStore then undoes the change's events and applies them again, and it undoes by
// putting back what every row they changed held before, also where a later event has written
// since. Every event writes this one row, so such an undo would take it back behind events the
// device has applied and keeps. LiveStore undoes with SQLite's session extension, which leaves
// out a table without a primary key, so no undo touches the row: it only ever rises.
export const clock = State.SQLite.table({
  name: "clock",
  columns: {
    id: State.SQLite.integer(),
    latest: State.SQLite.text()
  },
  indexes: [{ name: "clock_by_id", columns: ["id"], isUnique: true }]
})

// The order key of the type an object is created with. The first key a
// fractional index gives out, so later types can go before or after it.
const firstOrder = "a0"

// What every event carries besides its facts: when it was made, through which
// channel and MCP client, and the person it was made by or for. `channel` is a
// plain string here, not the operations' "ui", "mcp" or "folder", so a channel
// added later, such as quarries, still decodes on a device that doesn't know
// it. `person` is null only for the system objects, which no person makes.
//
// `operation` is shared by every event one operation committed, and `run` by
// every event of one run of the folder watch (Caller.ts). Both are absent when
// empty, never null: events made before they existed lack them, and so do the
// system objects' events, which every device stamps alike.
export const Meta = Schema.Struct({
  at: Timestamp,
  channel: Schema.String,
  client: Schema.NullOr(Schema.String),
  person: Schema.NullOr(Schema.String),
  operation: Schema.optionalKey(Schema.String),
  run: Schema.optionalKey(Schema.String)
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

// A number or a date. Its value is also its name. A text is created as an
// ordinary object of `#text`, and `v1.TextSet` gives it its text.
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
  }),
  // Sets a text's text. The rules for a text (Text.ts) run in the operations, not here.
  textSet: Events.synced({ name: "v1.TextSet", schema: withMeta({ id: Schema.String, text: Schema.String }) }),
  // A version of a file starts: its bytes changed, or the file was first seen. Nothing but a
  // change of bytes starts one. The rules for a version (File.ts) run in the operations, not here.
  fileVersionStarted: Events.synced({
    name: "v1.FileVersionStarted",
    schema: withMeta({
      id: Schema.String,
      contentId: Schema.String,
      size: Schema.Int,
      modifiedAt: Schema.String
    })
  }),
  // A placement of a file starts: the file is at `path` in the folder `folderId` from now on. It
  // was first seen there, moved there, or came back after it was gone. The folder is in the event
  // because a path alone names no file: two folders can each have a `notes/a.md`.
  filePlacementStarted: Events.synced({
    name: "v1.FilePlacementStarted",
    schema: withMeta({ id: Schema.String, folderId: Schema.String, path: Schema.String })
  }),
  // The file is gone from its folder, which ends its placement. Its object, its last folder and
  // path, and its versions stay.
  fileGone: Events.synced({ name: "v1.FileGone", schema: withMeta({ id: Schema.String }) })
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
//
// A materializer returns the same statements for the same event, whatever the
// tables hold and wherever the event landed in the history. When a device that
// changed things offline syncs, LiveStore rolls its events back and applies
// them again after the ones it pulled. Outside production it checks that the
// statements came out the same, and shuts the store down when they didn't. So
// each statement compares the timestamps itself, rather than the materializer
// reading the stored one first, and no statement uses the event's position in
// the history. SQLite compares the timestamp keys byte by byte, which orders
// them as Hlc.ts does for ASCII device IDs, such as LiveStore's.
//
// Every value bound below appears in its statement as `$name`: LiveStore binds
// a value whenever its name occurs anywhere in the statement.

type Value = string | number | null

const statement = (table: string, sql: string, bindValues: Record<string, Value>) => ({
  sql,
  bindValues,
  writeTables: new Set([table])
})
type Statement = ReturnType<typeof statement>

// Raises the clock's row to the event's timestamp when that is later (see `clock`). The event's
// own timestamp is all it uses, so it is the same statement wherever the event lands, and an
// event applied a second time changes nothing.
const raiseClock = (at: string) =>
  statement(
    "clock",
    `INSERT INTO clock (id, latest) VALUES (0, $at)
    ON CONFLICT (id) DO UPDATE SET latest = excluded.latest WHERE excluded.latest > latest`,
    { at }
  )

// A materializer: the statements `change` returns for the event, then the one that raises the
// clock. It counts every event the device applies, also one that changes nothing else, such as a
// change to an object that isn't there.
const withClock = <E extends { readonly at: Timestamp }>(change: (event: E) => Statement | ReadonlyArray<Statement>) =>
  (event: E): Array<Statement> => [...[change(event)].flat(), raiseClock(key(event.at))]

// Creates the object, or, when it exists, applies each value the event carries
// that is later than the stored one. A second creation of the same object is
// two devices stating the same thing; treating its values like any other
// change keeps the result independent of which creation arrived first. The
// earlier creation gives the creation time.
const createObject = (id: string, name: string, supertypeId: string | null, at: string) =>
  statement(
    "objects",
    `INSERT INTO objects (id, name, nameAt, supertypeId, supertypeAt, trashed, trashedAt, createdAt)
    VALUES ($id, $name, $at, $supertypeId, $at, 0, $at, $at)
    ON CONFLICT (id) DO UPDATE SET
      name = iif(excluded.nameAt > nameAt, excluded.name, name),
      nameAt = max(nameAt, excluded.nameAt),
      supertypeId = iif(excluded.supertypeAt > supertypeAt, excluded.supertypeId, supertypeId),
      supertypeAt = max(supertypeAt, excluded.supertypeAt),
      trashed = iif(excluded.trashedAt > trashedAt, 0, trashed),
      trashedAt = max(trashedAt, excluded.trashedAt),
      createdAt = min(createdAt, excluded.createdAt)`,
    { id, name, supertypeId, at }
  )

// States that the object, if it exists, has the type, at `order` among its
// types.
const addType = (objectId: string, typeId: string, order: string, at: string) =>
  statement(
    "object_types",
    `INSERT INTO object_types (objectId, typeId, "order", removed, at)
    SELECT $objectId, $typeId, $order, 0, $at WHERE EXISTS (SELECT 1 FROM objects WHERE id = $objectId)
    ON CONFLICT (objectId, typeId) DO UPDATE SET
      "order" = iif(excluded.at > at, excluded."order", "order"),
      removed = iif(excluded.at > at, 0, removed),
      at = max(at, excluded.at)`,
    { objectId, typeId, order, at }
  )

// The end of a relation in `place`, with the relation's class and the object in the other place.
// Its object never changes; its order key is a value like any other. A second creation of the
// relation, as two devices make it, takes the conflict branch, where `orderValid` follows
// `order` under the same condition.
const setEnd = (
  end: { readonly relationId: string; readonly place: 0 | 1; readonly relationClassId: string },
  objectIds: readonly [string, string],
  order: string,
  at: string
) =>
  statement(
    "relation_ends",
    `INSERT INTO relation_ends (id, relationId, place, objectId, "order", orderAt, otherObjectId, relationClassId, orderValid)
    VALUES ($id, $relationId, $place, $objectId, $order, $at, $otherObjectId, $relationClassId, $orderValid)
    ON CONFLICT (id) DO UPDATE SET
      "order" = iif(excluded.orderAt > orderAt, excluded."order", "order"),
      orderValid = iif(excluded.orderAt > orderAt, excluded.orderValid, orderValid),
      orderAt = max(orderAt, excluded.orderAt)`,
    {
      id: relationEndId(end.relationId, end.place),
      relationId: end.relationId,
      place: end.place,
      objectId: objectIds[end.place],
      otherObjectId: objectIds[1 - end.place]!,
      relationClassId: end.relationClassId,
      order,
      orderValid: isStoredKey(order) ? 1 : 0,
      at
    }
  )

// Which relation class and place the property names, set by its first creation.
const setPlace = (propertyId: string, relationClassId: string, place: number) =>
  statement(
    "places",
    `INSERT INTO places (propertyId, relationClassId, place) VALUES ($propertyId, $relationClassId, $place)
    ON CONFLICT (propertyId) DO NOTHING`,
    { propertyId, relationClassId, place }
  )

// Sets the text of a text that exists, when the change is later than the stored one.
const setText = (id: string, text: string, at: string) =>
  statement(
    "texts",
    `INSERT INTO texts (id, text, textAt) SELECT $id, $text, $at WHERE EXISTS (SELECT 1 FROM objects WHERE id = $id)
    ON CONFLICT (id) DO UPDATE SET
      text = iif(excluded.textAt > textAt, excluded.text, text),
      textAt = max(textAt, excluded.textAt)`,
    { id, text, at }
  )

// The columns of `files`, and the row a file gets from the first event about it. A later event
// about the other value fills its own columns.
const fileColumns = "id, contentId, size, modifiedAt, versionAt, folderId, path, gone, placementAt, goneAt"
const fileExists = "WHERE EXISTS (SELECT 1 FROM objects WHERE id = $id)"

// Starts a version of a file that exists, when it is later than the stored one.
const startVersion = (
  version: { id: string; contentId: string; size: number; modifiedAt: string },
  at: string
) =>
  statement(
    "files",
    `INSERT INTO files (${fileColumns})
    SELECT $id, $contentId, $size, $modifiedAt, $at, NULL, NULL, 0, '', '' ${fileExists}
    ON CONFLICT (id) DO UPDATE SET
      contentId = iif(excluded.versionAt > versionAt, excluded.contentId, contentId),
      size = iif(excluded.versionAt > versionAt, excluded.size, size),
      modifiedAt = iif(excluded.versionAt > versionAt, excluded.modifiedAt, modifiedAt),
      versionAt = max(versionAt, excluded.versionAt)`,
    { ...version, at }
  )

// Starts a placement of a file that exists, at `path` in the folder, when it is later than the
// stored one. The file is in the folder again unless it went after this.
const startPlacement = (placement: { id: string; folderId: string; path: string }, at: string) =>
  statement(
    "files",
    `INSERT INTO files (${fileColumns})
    SELECT $id, '', 0, '', '', $folderId, $path, 0, $at, '' ${fileExists}
    ON CONFLICT (id) DO UPDATE SET
      folderId = iif(excluded.placementAt > placementAt, excluded.folderId, folderId),
      path = iif(excluded.placementAt > placementAt, excluded.path, path),
      gone = goneAt > max(placementAt, excluded.placementAt),
      placementAt = max(placementAt, excluded.placementAt)`,
    { ...placement, at }
  )

// Marks a file that exists as gone from its folder and path, which stay, unless a placement of it
// started after this.
const markFileGone = (id: string, at: string) =>
  statement(
    "files",
    `INSERT INTO files (${fileColumns})
    SELECT $id, '', 0, '', '', NULL, NULL, 1, '', $at ${fileExists}
    ON CONFLICT (id) DO UPDATE SET
      gone = max(goneAt, excluded.goneAt) > placementAt,
      goneAt = max(goneAt, excluded.goneAt)`,
    { id, at }
  )

// Moves the object to the trash, or out of it.
const setTrashed = (id: string, trashed: boolean, at: string) =>
  statement("objects", `UPDATE objects SET trashed = $trashed, trashedAt = $at WHERE id = $id AND $at > trashedAt`, {
    id,
    trashed: trashed ? 1 : 0,
    at
  })

// Every materializer is made with `withClock`; Clock.test.ts checks that none is left out.
const materializers = State.SQLite.materializers(events, {
  "v1.ObjectCreated": withClock((created) => {
    const at = key(created.at)
    const typed = (objectId: string, typeId: string) => addType(objectId, typeId, firstOrder, at)
    if (isRelationClassCreated(created)) {
      return [
        createObject(created.id, created.name, SystemTypeId.relation, at),
        typed(created.id, SystemTypeId.relationClass),
        ...created.places.flatMap(({ name, propertyId }, place) => [
          createObject(propertyId, name, null, at),
          typed(propertyId, SystemTypeId.property),
          setPlace(propertyId, created.id, place)
        ])
      ]
    }
    if (isRelationCreated(created)) {
      return [
        createObject(created.id, "", null, at),
        typed(created.id, created.typeId),
        setEnd({ relationId: created.id, place: 0, relationClassId: created.typeId }, created.objects, created.order[0], at),
        setEnd({ relationId: created.id, place: 1, relationClassId: created.typeId }, created.objects, created.order[1], at)
      ]
    }
    if (isValueCreated(created)) {
      return [createObject(created.id, created.value, null, at), typed(created.id, created.typeId)]
    }
    if (isTypeCreated(created)) {
      return [createObject(created.id, created.name, created.supertypeId, at), typed(created.id, created.typeId)]
    }
    return [createObject(created.id, created.name, null, at), typed(created.id, created.typeId)]
  }),
  "v1.ObjectRenamed": withClock(({ at, id, name }) =>
    statement("objects", `UPDATE objects SET name = $name, nameAt = $at WHERE id = $id AND $at > nameAt`, {
      id,
      name,
      at: key(at)
    })
  ),
  "v1.ObjectTypeAdded": withClock(({ at, id, order, typeId }) => addType(id, typeId, order, key(at))),
  // The row stays, marked removed. A removal that would leave the object with
  // no type is still stored; reads then keep the type removed last, so the
  // result doesn't depend on which removal arrived first (Read.ts).
  "v1.ObjectTypeRemoved": withClock(({ at, id, typeId }) =>
    statement(
      "object_types",
      `UPDATE object_types SET removed = 1, at = $at WHERE objectId = $objectId AND typeId = $typeId AND $at > at`,
      { objectId: id, typeId, at: key(at) }
    )
  ),
  "v1.TypeSupertypeChanged": withClock(({ at, id, supertypeId }) =>
    statement(
      "objects",
      `UPDATE objects SET supertypeId = $supertypeId, supertypeAt = $at WHERE id = $id AND $at > supertypeAt`,
      { id, supertypeId, at: key(at) }
    )
  ),
  "v1.ObjectTrashed": withClock(({ at, id }) => setTrashed(id, true, key(at))),
  "v1.ObjectRestored": withClock(({ at, id }) => setTrashed(id, false, key(at))),
  "v1.RelationMoved": withClock(({ at, id, order, place }) =>
    statement(
      "relation_ends",
      `UPDATE relation_ends SET "order" = $order, orderValid = $orderValid, orderAt = $at WHERE id = $id AND $at > orderAt`,
      { id: relationEndId(id, place), order, orderValid: isStoredKey(order) ? 1 : 0, at: key(at) }
    )
  ),
  "v1.TextSet": withClock(({ at, id, text }) => setText(id, text, key(at))),
  "v1.FileVersionStarted": withClock(({ at, contentId, id, modifiedAt, size }) =>
    startVersion({ id, contentId, size, modifiedAt }, key(at))
  ),
  "v1.FilePlacementStarted": withClock(({ at, folderId, id, path }) => startPlacement({ id, folderId, path }, key(at))),
  "v1.FileGone": withClock(({ at, id }) => markFileGone(id, key(at)))
})

export const tables = { objects, objectTypes, places, relationEnds, texts, files, clock }

// The Lake's schema with more tables beside its own: the web app adds the client documents that
// hold what its screen shows (apps/web/src/screen/tables.ts). They are client-only, so the
// synced history is the same on every device; only the browser's leader worker and its tabs need
// the wider schema. A table can't take the name of one of the Lake's.
export const makeLakeSchema = <Extra extends Record<string, State.SQLite.TableDefBase>>(extra: Extra) => {
  const lakeNames = new Set<string>(Object.values(tables).map((table) => table.sqliteDef.name))
  for (const [key, table] of Object.entries(extra)) {
    if (key in tables || lakeNames.has(table.sqliteDef.name)) {
      throw new Error(`The table ${table.sqliteDef.name} would replace one of the Lake's own.`)
    }
  }
  return makeSchema({
    events,
    state: State.SQLite.makeState({ tables: { ...tables, ...extra }, materializers })
  })
}

export const schema = makeLakeSchema({})
