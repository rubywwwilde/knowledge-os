// The MCP tools, served at /mcp. They work on the server's own copy of the Lake
// (ServerLake.ts) through the same operations as the web app (packages/lake),
// so an agent's change reaches the browsers through sync, and theirs reach it.
// The rules are the operations'; a tool only shapes inputs and results for an
// agent. docs/mcp-schema.md describes the tools.
//
// The inputs are written here rather than in packages/lake: they are shaped
// for agents (descriptions, a value given as an object, a number or a date),
// and each handler passes them to an operation, so the compiler checks them
// against the operation's own input.
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { ChangeRefused, InvalidName, InvalidValue, ObjectNotFound } from "@knowledge-os/lake/Errors"
import { Lake, type LakeObject, type PropertyValues } from "@knowledge-os/lake/Lake"
import { SystemPropertyId, SystemRelationClassId, SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Context, Effect, Layer, Schema } from "effect"
import { McpProtocol, McpSchema, McpServer, Tool, Toolkit } from "effect/ai"
import * as LocalOnly from "./LocalOnly.ts"

const Id = (description: string) => Schema.String.annotate({ description })

// An object as an agent sees it. A type has a direct supertype; every other
// object has null.
const ObjectView = Schema.Struct({
  id: Schema.String,
  name: Schema.String.annotate({ description: "Empty for an object that has no name yet. A number's or a date's name is its value." }),
  typeIds: Schema.Array(Schema.String).annotate({ description: "The object's types, in order." }),
  supertypeId: Schema.NullOr(Schema.String).annotate({ description: "A type's direct supertype; null for other objects." }),
  trashed: Schema.Boolean
})

// The words follow docs/model.md: a property shows on an object, and its values
// are the objects linked to it there.
const Property = Schema.Struct({
  propertyId: Schema.String,
  name: Schema.String,
  expectedTypeIds: Schema.Array(Schema.String).annotate({
    description: `The types the property's values are expected to have. ${SystemTypeId.number} means numbers, ${SystemTypeId.date} dates, none any object.`
  })
})

const PropertyWithValues = Schema.Struct({
  ...Property.fields,
  values: Schema.Array(Schema.Struct({
    relationId: Schema.String.annotate({ description: "The relation that links the value. Pass it to remove_value." }),
    object: ObjectView
  }))
})

const ObjectDetails = Schema.Struct({
  object: ObjectView,
  properties: Schema.Array(PropertyWithValues).annotate({
    description: "The properties the object's types record, in order, even when empty."
  }),
  extraProperties: Schema.Array(PropertyWithValues).annotate({
    description: "The properties the object shows that none of its types records."
  })
})

// Everything an operation can refuse with. Each error's message names what was
// wrong, and the agent sees it as the tool's error text.
const Refusal = Schema.Union([ObjectNotFound, ChangeRefused, InvalidName, InvalidValue])

// The write tools read the MCP request context, because every event records the
// client's name. The read tools don't need it.
const dependencies = [McpSchema.McpRequestContext]

// MCP hints. Effect's defaults are "destructive" and "open world". Every tool
// works only on the Lake, so none is open world. Strict tools refuse unknown
// input fields, so an agent can't believe it set something a tool ignores.
const closed = Context.make(Tool.Strict, true).pipe(Context.add(Tool.OpenWorld, false))
// Only reads.
const reads = closed.pipe(Context.add(Tool.Readonly, true), Context.add(Tool.Destructive, false), Context.add(Tool.Idempotent, true))
// Adds without overwriting anything.
const adds = closed.pipe(Context.add(Tool.Destructive, false))
// Overwrites or removes, but repeating it changes nothing more.
const changes = closed.pipe(Context.add(Tool.Idempotent, true))

const GetObject = Tool.make("get_object", {
  description: "Read one object: its name, its types, and every property it shows, with the property's values.",
  parameters: Schema.Struct({ id: Id("The object's ID.") }),
  success: ObjectDetails,
  failure: Refusal
}).annotateMerge(reads)

const ListObjects = Tool.make("list_objects", {
  description: "List the objects of a type and of its subtypes, in creation order, leaving out the trash. " +
    `Without a type, lists every individual object (${SystemTypeId.thing}).`,
  parameters: Schema.Struct({ typeId: Schema.optionalKey(Id(`The type's ID. Defaults to ${SystemTypeId.thing}.`)) }),
  success: Schema.Struct({ objects: Schema.Array(ObjectView) }),
  failure: Refusal
}).annotateMerge(reads)

const ListTypes = Tool.make("list_types", {
  description: "List every type, built-in ones included, with its direct supertype, leaving out the trash. " +
    `Individual objects such as books and people have ${SystemTypeId.thing} or a type under it. ` +
    "IDs starting with system: are built in and can't be changed.",
  parameters: Tool.EmptyParams,
  success: Schema.Struct({ types: Schema.Array(ObjectView) }),
  failure: Refusal
}).annotateMerge(reads)

const GetProperties = Tool.make("get_properties", {
  description: "List the properties a type gives its objects, in order: those its supertypes record first, then its own.",
  parameters: Schema.Struct({ typeId: Id("The type's ID.") }),
  success: Schema.Struct({ properties: Schema.Array(Property) }),
  failure: Refusal
}).annotateMerge(reads)

const CreateObject = Tool.make("create_object", {
  description: "Create an individual object, such as a book or a person. Names may repeat, so check with " +
    "list_objects before creating again after an unclear result.",
  parameters: Schema.Struct({
    name: Schema.optionalKey(Schema.String.annotate({ description: "Omit it to leave the object unnamed." })),
    typeId: Schema.optionalKey(Id(`The object's type: ${SystemTypeId.thing} or a type under it. Defaults to ${SystemTypeId.thing}.`))
  }),
  success: ObjectView,
  failure: Refusal,
  dependencies
}).annotateMerge(adds)

const CreateType = Tool.make("create_type", {
  description: "Create a type, such as books, under another type. Type names may repeat.",
  parameters: Schema.Struct({
    name: Schema.String,
    supertypeId: Schema.optionalKey(Id(`The direct supertype: ${SystemTypeId.thing} or a type under it. Defaults to ${SystemTypeId.thing}.`))
  }),
  success: ObjectView,
  failure: Refusal,
  dependencies
}).annotateMerge(adds)

const CreateProperty = Tool.make("create_property", {
  description: "Create a property and record it on a type, so every object of the type shows it, or on one object. " +
    "It comes with a partner named \"<name> of\", which shows on its values: a book's Author lists people, and a " +
    "person's \"Author of\" lists their books. To record an existing property on another type, use add_property.",
  parameters: Schema.Struct({
    id: Id("The type, or the single object, that shows the property."),
    name: Schema.String,
    valueKind: Schema.Literals(["objects", "numbers", "dates"]),
    expectedTypeId: Schema.optionalKey(Id("For a property of objects only: the type its values are expected to have."))
  }),
  success: Schema.Struct({
    property: Property,
    partnerPropertyId: Schema.String.annotate({ description: "The partner, which shows on the values." })
  }),
  failure: Refusal,
  dependencies
}).annotateMerge(adds)

const AddProperty = Tool.make("add_property", {
  description: "Record an existing property on a type, so every object of the type shows it, even empty, or on one " +
    "object. Recording it again changes nothing.",
  parameters: Schema.Struct({
    id: Id("The type, or the single object, that shows the property."),
    propertyId: Id("The property's ID.")
  }),
  success: Property,
  failure: Refusal,
  dependencies
}).annotateMerge(adds).annotate(Tool.Idempotent, true)

const Rename = Tool.make("rename", {
  description: "Rename an object, a type or a property. Its ID stays the same, so every link to it stays.",
  parameters: Schema.Struct({ id: Id("The ID of what to rename."), name: Schema.String }),
  success: ObjectView,
  failure: Refusal,
  dependencies
}).annotateMerge(changes)

const SetType = Tool.make("set_type", {
  description: "Give an individual object this type in place of the types it has. Its values stay.",
  parameters: Schema.Struct({
    id: Id("The object's ID."),
    typeId: Id(`${SystemTypeId.thing} or a type under it.`)
  }),
  success: ObjectView,
  failure: Refusal,
  dependencies
}).annotateMerge(changes)

const AddValue = Tool.make("add_value", {
  description: "Add a value to a property of an object: another object, a number or a date. " +
    "Adding a value the property already has changes nothing. To add a new object as a value, create it first.",
  parameters: Schema.Struct({
    id: Id("The object whose property gets the value."),
    propertyId: Id("The property's ID."),
    value: Schema.Union([
      Schema.Struct({ objectId: Id("An object's ID.") }),
      Schema.Struct({
        number: Schema.String.annotate({ description: "Digits with an optional \"-\" and a decimal point, such as -3 or 0.1." })
      }),
      Schema.Struct({ date: Schema.String.annotate({ description: "A calendar day as YYYY-MM-DD, such as 1965-08-01." }) })
    ])
  }),
  success: Schema.Struct({
    relationId: Schema.String.annotate({ description: "The relation that links the value. Pass it to remove_value." }),
    value: ObjectView
  }),
  failure: Refusal,
  dependencies
}).annotateMerge(adds).annotate(Tool.Idempotent, true)

const RemoveValue = Tool.make("remove_value", {
  description: "Remove a value from a property of an object. The value's object stays; only the relation that " +
    "links it goes to the trash, so the value also leaves the partner on the other object.",
  parameters: Schema.Struct({
    id: Id("The object whose property has the value."),
    relationId: Id("The value's relation ID, from get_object.")
  }),
  success: ObjectDetails,
  failure: Refusal,
  dependencies
}).annotateMerge(changes)

const Trash = Tool.make("trash", {
  description: "Move an object, a type or a property to the trash. restore brings it back. " +
    "A property goes to the trash together with its partner.",
  parameters: Schema.Struct({ id: Id("The ID of what to trash.") }),
  success: ObjectView,
  failure: Refusal,
  dependencies
}).annotateMerge(changes)

const Restore = Tool.make("restore", {
  description: "Bring an object, a type or a property back from the trash.",
  parameters: Schema.Struct({ id: Id("The ID of what to restore.") }),
  success: ObjectView,
  failure: Refusal,
  dependencies
}).annotateMerge(adds).annotate(Tool.Idempotent, true)

export const LakeTools = Toolkit.make(
  GetObject, ListObjects, ListTypes, GetProperties,
  CreateObject, CreateType, CreateProperty, AddProperty, Rename, SetType, AddValue, RemoveValue, Trash, Restore
)

const view = (object: LakeObject): typeof ObjectView.Type => ({
  id: object.id,
  name: object.name,
  typeIds: object.typeIds,
  supertypeId: object.supertypeId,
  trashed: object.trashed
})

// Runs an operation as the MCP client that sent the request, on behalf of the
// owner (Caller.ts).
const asMcpClient = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const request = yield* McpSchema.McpRequestContext
    return yield* effect.pipe(
      Effect.provideService(Caller, { channel: "mcp", client: request.clientInfo?.name ?? null, person: owner })
    )
  })

export const LakeToolHandlers = LakeTools.toLayer(Effect.gen(function*() {
  const lake = yield* Lake

  // A property's expected types are the values of its built-in property
  // *Expected types*.
  const describe = Effect.fnUntraced(function*(property: LakeObject) {
    const values = yield* lake.valuesOf(property.id)
    const expected = values.fields.find((entry) => entry.property.id === SystemPropertyId.expectedTypes)
    return {
      propertyId: property.id,
      name: property.name,
      expectedTypeIds: expected?.values.map((value) => value.object.id) ?? []
    }
  })

  const withValues = Effect.fnUntraced(function*(entry: PropertyValues) {
    return {
      ...(yield* describe(entry.property)),
      values: entry.values.map((value) => ({ relationId: value.relationId, object: view(value.object) }))
    }
  })

  const details = Effect.fnUntraced(function*(id: string) {
    const object = yield* lake.get(id)
    const values = yield* lake.valuesOf(id)
    return {
      object: view(object),
      properties: yield* Effect.forEach(values.fields, withValues),
      extraProperties: yield* Effect.forEach(values.extra, withValues)
    }
  })

  // As the web app makes a property (apps/web/src/objects.ts): a relation
  // class whose place 0 property is the new one and expects the values' type,
  // and whose place 1 property is its partner, then the property record on the
  // type or object. These are two commits, so the target is checked first: a
  // refused record would leave a property behind that nothing shows.
  const createProperty = Effect.fnUntraced(function*(input: typeof CreateProperty.parametersSchema.Type) {
    const target = yield* lake.get(input.id)
    if (target.trashed) {
      return yield* new ChangeRefused({ id: target.id,
        message: `${target.id} is in the trash, so no property can be recorded on it. Restore it first.` })
    }
    if (input.valueKind !== "objects" && input.expectedTypeId !== undefined) {
      return yield* new ChangeRefused({ id: target.id,
        message: `A property of ${input.valueKind} expects #${input.valueKind === "numbers" ? "number" : "date"}; expectedTypeId is only for a property of objects.` })
    }
    const expectedTypeIds = input.valueKind === "numbers"
      ? [SystemTypeId.number]
      : input.valueKind === "dates"
      ? [SystemTypeId.date]
      : input.expectedTypeId === undefined
      ? []
      : [input.expectedTypeId]
    const made = yield* lake.createRelationClass({
      name: input.name,
      places: [{ name: input.name, expectedTypeIds }, { name: `${input.name.trim()} of` }]
    })
    const [property, partner] = made.properties
    yield* lake.link({ relationClassId: SystemRelationClassId.fields, objectIds: [property.id, target.id] })
    return { property: yield* describe(property), partnerPropertyId: partner.id }
  })

  const valueOf = (value: typeof AddValue.parametersSchema.Type["value"]) =>
    "objectId" in value
      ? lake.get(value.objectId)
      : "number" in value
      ? lake.number({ value: value.number })
      : lake.date({ value: value.date })

  return LakeTools.of({
    get_object: ({ id }) => details(id),
    list_objects: ({ typeId }) =>
      lake.elementsOf(typeId ?? SystemTypeId.thing).pipe(Effect.map((objects) => ({ objects: objects.map(view) }))),
    // Relation classes are types too, but an agent meets them as properties.
    list_types: () =>
      lake.elementsOf(SystemTypeId.type).pipe(Effect.map((types) => ({
        types: types.filter((type) => !type.typeIds.includes(SystemTypeId.relationClass)).map(view)
      }))),
    get_properties: ({ typeId }) =>
      lake.fieldsOf(typeId).pipe(
        Effect.flatMap((properties) => Effect.forEach(properties, describe)),
        Effect.map((properties) => ({ properties }))
      ),
    create_object: (input) => asMcpClient(lake.createObject(input).pipe(Effect.map(view))),
    create_type: (input) => asMcpClient(lake.createType(input).pipe(Effect.map(view))),
    create_property: (input) => asMcpClient(createProperty(input)),
    add_property: ({ id, propertyId }) =>
      asMcpClient(Effect.gen(function*() {
        yield* lake.link({ relationClassId: SystemRelationClassId.fields, objectIds: [propertyId, id] })
        return yield* describe(yield* lake.get(propertyId))
      })),
    rename: (input) => asMcpClient(lake.rename(input).pipe(Effect.map(view))),
    set_type: (input) => asMcpClient(lake.replaceType(input).pipe(Effect.map(view))),
    add_value: ({ id, propertyId, value }) =>
      asMcpClient(Effect.gen(function*() {
        const object = yield* valueOf(value)
        const relation = yield* lake.addValue({ id, propertyId, valueId: object.id })
        return { relationId: relation.id, value: view(object) }
      })),
    remove_value: (input) =>
      asMcpClient(Effect.gen(function*() {
        yield* lake.removeValue(input)
        return yield* details(input.id)
      })),
    trash: (input) => asMcpClient(lake.trash(input).pipe(Effect.map(view))),
    restore: (input) => asMcpClient(lake.restore(input).pipe(Effect.map(view)))
  })
}))

// The MCP endpoint without the Lake, so tests and main.ts can provide it. Only requests
// from this machine reach it (see LocalOnly.ts). On top of that, `allowedOrigins: []`
// rejects every request that carries an Origin header, so no web page can call the
// tools, not even one on this machine; CLI clients such as Claude Code send none.
export const McpRoutes = Layer.mergeAll(
  McpServer.toolkit(LakeTools),
  McpServer.layerHttp({
    name: "knowledge-os",
    version: "0.0.0",
    path: "/mcp",
    protocols: [McpProtocol.v2025_11_25, McpProtocol.v2025_06_18, McpProtocol.v2025_03_26],
    allowedOrigins: []
  })
).pipe(Layer.provide([LakeToolHandlers, LocalOnly.layer]))
