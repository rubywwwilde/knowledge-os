// The MCP tools, served at /mcp. They work on the server's own copy of the Lake
// (ServerLake.ts) through the same operations as the web app (packages/lake),
// so an agent's change reaches the browsers through sync, and theirs reach it.
// Each write tool calls one operation, which commits once. The rules are the
// operations'; a tool only shapes inputs and results for an agent.
// Two tools read beside the Lake: `processing` and `read_note` say where the file pipeline
// stands and give its Markdown notes, which are outside the Lake (McpPipeline.ts). They only read,
// through PipelineView. A third, `search`, finds those notes by words and meaning through the search
// module (McpSearch.ts).
// docs/mcp-schema.md describes the tools.
//
// The inputs are written here rather than in packages/lake: they are shaped
// for agents (descriptions, a value given as an object, a number, a date or a text),
// and each handler passes them to an operation, so the compiler checks them
// against the operation's own input.
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { type DateAssertion, dayBasis } from "@knowledge-os/lake/DateBasis"
import { atHistoryPosition, LakeStore } from "@knowledge-os/lake/LakeStore"
import {
  ChangeRefused,
  InvalidName,
  InvalidValue,
  type Lake,
  Objects,
  ObjectNotFound,
  Properties,
  Texts,
  Types,
  Values
} from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Context, Effect, Layer, Option, Schema } from "effect"
import { McpProtocol, McpSchema, McpServer, Tool, Toolkit } from "effect/ai"
import { callerName } from "./Access.ts"
import { EnrichAgainTool } from "./McpEnrichAgain.ts"
import { FolderToolHandlers, FolderTools } from "./McpFolders.ts"
import { InboxToolHandlers, InboxTools } from "./McpInbox.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { PipelineToolHandlers, PipelineTools, ReadNoteTool } from "./McpPipeline.ts"
import { AnswerToolHandlers, AnswerTools } from "./McpAnswer.ts"
import { ReadCitationTool } from "./McpCitation.ts"
import { makeModelsReader } from "./ModelsRoutes.ts"
import { OperationsToolHandlers, OperationsTools } from "./McpOperations.ts"
import { VersionTool } from "./KwizReadback.ts"
import { SearchToolHandlers, SearchTools } from "./McpSearch.ts"
import { reportingStoreErrors } from "./LakeStoreError.ts"
import { ReadFileTool } from "./ReadFile.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { updatePaused } from "./UpdatePause.ts"
import { CurrentWorkspace } from "./Workspace.ts"

const Id = (description: string) => Schema.String.annotate({ description })

// How many of the files with the same bytes get_object names.
const filesNamed = 5

// What the Lake has about a file now (docs/model.md, "File"): where it is, and its current
// version. Its bytes are read with read_file (ReadFile.ts).
const FileView = Schema.Struct({
  path: Schema.NullOr(Schema.String).annotate({
    description: "Where the file is in its folder, such as books/Dune.pdf, or where it was last seen when it is gone. " +
      "Null for a file that was never in a folder."
  }),
  folderId: Schema.NullOr(Schema.String).annotate({ description: "The folder the path is in, an object of its own." }),
  gone: Schema.Boolean.annotate({
    description: "Gone from the folder. Its bytes are still kept, and read_file still reads them."
  }),
  mediaType: Schema.String.annotate({
    description: "What the last name in the path says of the bytes, such as application/pdf."
  }),
  version: Schema.NullOr(Schema.Struct({
    contentId: Schema.String.annotate({
      description: "The hash of the bytes, such as sha256:9f86…: it names exactly these bytes."
    }),
    size: Schema.Int.annotate({ description: "In bytes." }),
    modifiedAt: Schema.String.annotate({
      description: "The file's modification time when this version was first seen, in UTC."
    })
  })).annotate({ description: "The current version: the bytes the folder has now, or had last." }),
  sameContent: Schema.optionalKey(Schema.Struct({
    here: Schema.Int.annotate({ description: "How many of them are here." }),
    gone: Schema.Int.annotate({ description: "How many are gone from their folder." }),
    inTrash: Schema.Int.annotate({ description: "How many are in the trash." }),
    files: Schema.optionalKey(Schema.Array(Schema.Struct({
      id: Schema.String,
      state: Schema.Literals(["here", "gone", "inTrash"])
    })).annotate({ description: `Only in get_object: at most ${filesNamed} of them, those that are here first.` }))
  })).annotate({
    description: "The other files whose current version has the same bytes. Each is a file of its own, with its own history. " +
      "They hold the same bytes, so they don't confirm each other. Absent when there is no other file, and for an empty file."
  })
})

// An object as an agent sees it. A type has a direct supertype; every other
// object has null. A text has its text, and a file what the Lake has about it;
// every other object has null for each.
const ObjectView = Schema.Struct({
  id: Schema.String,
  name: Schema.String.annotate({
    description: "Empty for an object that has no name yet; a text without a name shows its words instead. A number's or a date's name is its value."
  }),
  typeIds: Schema.Array(Schema.String).annotate({
    description: `The object's types, in order. A text has ${SystemTypeId.text} and its format.`
  }),
  supertypeId: Schema.NullOr(Schema.String).annotate({ description: "A type's direct supertype; null for other objects." }),
  text: Schema.NullOr(Schema.String).annotate({ description: "A text's text, exactly as written; null for other objects." }),
  file: Schema.NullOr(FileView).annotate({
    description: "A file's path and current version; null for other objects. read_file gives its bytes."
  }),
  trashed: Schema.Boolean
})

// The words follow docs/model.md: a property shows on an object, and its values
// are the objects linked to it there.
const Property = Schema.Struct({
  propertyId: Schema.String,
  name: Schema.String,
  expectedTypeIds: Schema.Array(Schema.String).annotate({
    description: `The types the property's values are expected to have. ${SystemTypeId.number} means numbers, ${SystemTypeId.date} dates, ${SystemTypeId.text} texts, none any object.`
  })
})

const PropertyWithValues = Schema.Struct({
  ...Property.fields,
  values: Schema.Array(Schema.Struct({
    relationId: Schema.String.annotate({ description: "The relation that links the value. Pass it to remove_value." }),
    object: ObjectView,
    dateBasis: Schema.optionalKey(Schema.Array(Schema.Struct({
      written: Schema.optionalKey(Schema.String.annotate({ description: "The date as the note wrote it." })),
      rule: Schema.optionalKey(Schema.String.annotate({
        description: "Where the reference date came from: document_date, meeting_date, modified_time_weak (the file's last-change date, a weak guide) or none."
      })),
      yearComputed: Schema.Literals(["yes", "no", "unknown"]).annotate({
        description: "Whether the year of this day was computed from the reference date and not written in the note."
      })
    })).annotate({
      description: "Only on a day that an assertion of the graph made: where its year comes from, one entry for each different reading. Absent for a day nobody's assertion made, such as one typed by a person."
    }))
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
// works only on the Lake and the pipeline's view of its files, so none is open world. Strict tools refuse unknown
// input fields, so an agent can't believe it set something a tool ignores.
const closed = Context.make(Tool.Strict, true).pipe(Context.add(Tool.OpenWorld, false))
// Only reads.
const reads = closed.pipe(Context.add(Tool.Readonly, true), Context.add(Tool.Destructive, false), Context.add(Tool.Idempotent, true))
// Adds without overwriting anything.
const adds = closed.pipe(Context.add(Tool.Destructive, false))
// Overwrites or removes, but repeating it changes nothing more.
const changes = closed.pipe(Context.add(Tool.Idempotent, true))

const GetObject = Tool.make("get_object", {
  description: "Read one object: its name, its types, and every property it shows, with the property's values. " +
    "A day that the graph made from a note carries dateBasis: the date as written, where its reference date came from, and whether the year was computed and not written, so do not give such a year as the author's.",
  parameters: Schema.Struct({ id: Id("The object's ID.") }),
  success: ObjectDetails,
  failure: Refusal
}).annotateMerge(reads)

const ListObjects = Tool.make("list_objects", {
  description: "List the objects of a type and of its subtypes, in creation order, leaving out the trash. " +
    `Without a type, lists every individual object (${SystemTypeId.thing}). ` +
    "To look for the record of a thing before creating one, list the type the record would have and compare " +
    "names, then read a candidate's values with get_object.",
  parameters: Schema.Struct({ typeId: Schema.optionalKey(Id(`The type's ID. Defaults to ${SystemTypeId.thing}.`)) }),
  success: Schema.Struct({ objects: Schema.Array(ObjectView) }),
  failure: Refusal
}).annotateMerge(reads)

const ListTypes = Tool.make("list_types", {
  description: "List every type, built-in ones included, with its direct supertype, leaving out the trash. " +
    `The records of individual things such as books and people have ${SystemTypeId.thing} or a type under it. ` +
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

// A text's format, which whoever writes the text names: there is no default.
const formats = `${SystemTypeId.plaintext} for plain text, ${SystemTypeId.markdown} for Markdown, ` +
  `${SystemTypeId.commonmark} for Markdown that follows CommonMark.`
const Format = Schema.Literals([SystemTypeId.plaintext, SystemTypeId.markdown, SystemTypeId.commonmark]).annotate({
  description: `The text's format: ${formats}`
})

const expectedHistoryHead = Schema.optionalKey(Schema.Int.annotate({
  description: "Only create if the shared history and local Lake are still at this event number."
}))

const CreateObject = Tool.make("create_object", {
  description: "Create an individual object: the record of one thing, such as a book or a person. Each thing has " +
    "at most one record, so look for it with list_objects first, and create one only when there is none. A record " +
    "with the same name may stand for another thing, so the name alone doesn't decide. Nothing checks this: names " +
    "may repeat, a second record of the same thing is not refused, and no tool merges two records. " +
    `With ${SystemTypeId.text} or a type under it, such as notes, the object is a text, a document whose words the ` +
    "Lake keeps, such as a note: it needs a formatId, its words start empty, and set_text writes them. An object is " +
    "a text only from its creation. To give an object a title or a description, add a text as a value with " +
    "add_value instead.",
  parameters: Schema.Struct({
    expectedHistoryHead,
    name: Schema.optionalKey(Schema.String.annotate({
      description: "Omit it to leave the object unnamed. A text without a name shows its words."
    })),
    typeId: Schema.optionalKey(Id(
      `The object's type: ${SystemTypeId.thing}, ${SystemTypeId.text} or a type under either. ` +
        `Defaults to ${SystemTypeId.thing}.`
    )),
    formatId: Schema.optionalKey(Format.annotate({
      description: `Only for a text, which needs it: ${formats}`
    }))
  }),
  success: ObjectView,
  failure: Refusal,
  dependencies
}).annotateMerge(adds)

const CreateType = Tool.make("create_type", {
  description: "Create a type, such as books, under another type. Type names may repeat. " +
    `A type under ${SystemTypeId.text}, such as notes, is only for texts.`,
  parameters: Schema.Struct({
    expectedHistoryHead,
    name: Schema.String,
    supertypeId: Schema.optionalKey(Id(
      `The direct supertype: ${SystemTypeId.thing}, ${SystemTypeId.text} or a type under either. ` +
        `Defaults to ${SystemTypeId.thing}.`
    ))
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
    valueKind: Schema.Literals(["objects", "numbers", "dates", "texts"]),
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
  description: "Give an individual object this type in place of the types it has. Its values stay. " +
    `A text keeps ${SystemTypeId.text} and its format, and gets the type in place of its other types. ` +
    "To give a text another format, set the format as its type: it replaces only the format it has, and the words " +
    `stay as they are. A type under ${SystemTypeId.text} goes only to a text.`,
  parameters: Schema.Struct({
    id: Id("The object's ID."),
    typeId: Id(`${SystemTypeId.thing}, ${SystemTypeId.text} or a type under either; for a text, also a format: ${formats}`)
  }),
  success: ObjectView,
  failure: Refusal,
  dependencies
}).annotateMerge(changes)

// A value as an agent gives it: an object that exists, a number, a date or a new text.
const ValueParameter = Schema.Union([
  Schema.Struct({ objectId: Id("An object's ID.") }),
  Schema.Struct({
    number: Schema.String.annotate({ description: "Digits with an optional \"-\" and a decimal point, such as -3 or 0.1." })
  }),
  Schema.Struct({ date: Schema.String.annotate({ description: "A calendar day as YYYY-MM-DD, such as 1965-08-01." }) }),
  Schema.Struct({
    text: Schema.String.annotate({
      description: "A new text, kept exactly as written: up to 4096 characters, no NUL. " +
        "Each call makes a new text, even when another text has the same words."
    }),
    formatId: Format
  })
])

const LinkedValue = Schema.Struct({
  relationId: Schema.String.annotate({ description: "The relation that links the value. Pass it to remove_value." }),
  value: ObjectView
})

const AddValue = Tool.make("add_value", {
  description: "Add a value to a property of an object: another object, a number, a date or a new text. " +
    "It goes at the end of the property's values, or where `after` says. " +
    "Adding a value the property already has changes nothing, unless `after` says where it goes: then it moves there. " +
    "To add a new object as a value, create it first.",
  parameters: Schema.Struct({
    id: Id("The object whose property gets the value."),
    propertyId: Id("The property's ID."),
    value: ValueParameter,
    after: Schema.optionalKey(Schema.NullOr(Schema.String).annotate({
      description: "The relation of the value to put the new one right after, from get_object, or null to put it first. " +
        "Omit it to add at the end."
    }))
  }),
  success: LinkedValue,
  failure: Refusal,
  dependencies
  // Not marked as safe to repeat: a text is a new text on every call.
}).annotateMerge(adds)

// Not marked as safe to repeat: the old relation is in the trash after the first call, so a
// second one is refused, though it changes nothing.
const ReplaceValue = Tool.make("replace_value", {
  description: "Replace one value of a property of an object with another object, a number, a date or a new text, " +
    "keeping its place among the property's values. The old value's relation goes to the trash; its object stays. " +
    "To change a number or a date, replace it: a number or a date itself never changes. To change the words of a " +
    "text, use set_text instead, which keeps the same text.",
  parameters: Schema.Struct({
    id: Id("The object whose property has the value."),
    relationId: Id("The relation of the value to replace, from get_object."),
    value: ValueParameter
  }),
  success: LinkedValue,
  failure: Refusal,
  dependencies
}).annotateMerge(closed)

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

const SetText = Tool.make("set_text", {
  description: "Change the words of a text. It stays the same text, so every object it is a value of shows the new " +
    "words, and the history keeps the old ones. Setting the words it has changes nothing.",
  parameters: Schema.Struct({
    id: Id("The text's ID."),
    text: Schema.String.annotate({ description: "The new words, kept exactly as written: up to 4096 characters, no NUL." })
  }),
  success: ObjectView,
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
  CreateObject, CreateType, CreateProperty, AddProperty, Rename, SetType, AddValue, ReplaceValue, RemoveValue, SetText,
  Trash, Restore
)

// Runs an operation as the MCP client that sent the request, on behalf of the
// owner (Caller.ts): under the name of its access key, or its own where it has none.
const asMcpClient = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const request = yield* McpSchema.McpRequestContext
    const client = (yield* callerName(request.clientInfo?.name)) ?? null
    return yield* effect.pipe(Effect.provideService(Caller, { channel: "mcp", client, person: owner, run: null }))
  })

export const LakeToolHandlers = LakeTools.toLayer(Effect.gen(function*() {
  const store = yield* LakeStore
  const { storeId } = yield* CurrentWorkspace
  const history = yield* Effect.serviceOption(SyncHistory)
  const withHead = Option.getOrUndefined(history)?.withHead
  const guarded = Effect.fnUntraced(function*<A, E, R>(expected: number | undefined, change: Effect.Effect<A, E, R>) {
    if (expected === undefined) return yield* change
    if (withHead) {
      const result = yield* withHead(storeId, expected, atHistoryPosition(storeId, expected, change))
      if (Option.isSome(result)) return result.value
    }
    return yield* new ChangeRefused({ id: storeId, message: "The expected history head changed or could not be verified." })
  })
  const lake = yield* Effect.context<Lake | LakeStore>()
  // Each tool names itself and the Lake operation it runs, for the log of a store error
  // (LakeStoreError.ts), which goes to stderr while the client gets the framework's generic text.
  const reporting = (tool: string, operation: string) => reportingStoreErrors(store, { via: "mcp", tool, operation })
  // A read, on this Lake.
  const asRead = <A, E>(tool: string, operation: string, effect: Effect.Effect<A, E, LakeStore>) =>
    effect.pipe(Effect.provideContext(lake), reporting(tool, operation))
  // A change, on this Lake, as the MCP client that sent the request. None is made while an update can still be undone
  // (UpdatePause.ts): the agent would be told of a change that the return of the copy takes back.
  const asChange = <A, E>(tool: string, operation: string, effect: Effect.Effect<A, E, Lake | LakeStore | Caller>) =>
    Effect.gen(function*() {
      if (updatePaused()) {
        return yield* new ChangeRefused({
          id: storeId, message: "The app is being updated, so nothing was changed. Repeat the call in a few minutes."
        })
      }
      return yield* asMcpClient(effect.pipe(Effect.provideContext(lake)))
    }).pipe(reporting(tool, operation))

  // `sameContent` counts the files that have the file's content, the file itself among them, in the state it has.
  const fileView = (
    facts: Queries.FileFacts, trashed: boolean, sameContent: Queries.HolderCounts | undefined
  ): typeof FileView.Type => {
    const own = trashed ? "inTrash" : facts.gone ? "gone" : "here"
    return {
      path: facts.path,
      folderId: facts.folderId,
      gone: facts.gone,
      mediaType: facts.mediaType,
      version: facts.version,
      ...(sameContent === undefined ? {} : { sameContent: { ...sameContent, [own]: sameContent[own] - 1 } })
    }
  }

  // The view of one answer's objects. The contents that several files have are read once for all of them, and only when one
  // of them is a file.
  const views = () => {
    let repeated: Readonly<Record<string, Queries.HolderCounts>> | undefined
    return (object: Queries.LakeObject): typeof ObjectView.Type => {
      const file = store.run(Queries.file, object.id)
      const contentId = file?.version?.contentId
      return {
        id: object.id,
        name: object.name,
        typeIds: object.typeIds,
        supertypeId: object.supertypeId,
        text: object.text,
        file: file === undefined ? null : fileView(file, object.trashed,
          contentId === undefined ? undefined : (repeated ??= store.run(Queries.repeatedContents))[contentId]),
        trashed: object.trashed
      }
    }
  }
  const view = (object: Queries.LakeObject) => views()(object)

  // The object an agent reads by itself also names the files that have its bytes.
  const naming = (object: typeof ObjectView.Type): typeof ObjectView.Type => {
    const file = object.file
    if (!file?.version || file.sameContent === undefined) return object
    const files = store.run(Queries.filesWithContent, file.version.contentId).filter(({ id }) => id !== object.id).slice(0, filesNamed)
    return { ...object, file: { ...file, sameContent: { ...file.sameContent, files } } }
  }

  // A property's expected types are the values of its built-in property
  // *Expected types*.
  const describe = (property: Queries.LakeObject) => ({
    propertyId: property.id,
    name: property.name,
    expectedTypeIds: store.run(Queries.expectedTypesOf, property.id)
  })

  // A day that an assertion of the graph made says where its year comes from (SPEC-330); the assertions are read once for the object.
  const withValues = (assertions: ReadonlyArray<DateAssertion>, view: ReturnType<typeof views>) => (entry: Queries.PropertyValues) => ({
    ...describe(entry.property),
    values: entry.values.map((value) => {
      const basis = value.object.typeIds.includes(SystemTypeId.date) ? dayBasis(assertions, entry.property.id, value.object.name) : []
      return {
        relationId: value.relationId,
        object: view(value.object),
        ...(basis.length === 0 ? {} : { dateBasis: basis })
      }
    })
  })

  const details = Effect.fnUntraced(function*(id: string) {
    const object = yield* Queries.Reads.get(id)
    const values = yield* Queries.Reads.valuesOf(id)
    const dated = [...values.fields, ...values.extra].some((entry) => entry.values.some((value) => value.object.typeIds.includes(SystemTypeId.date)))
    const assertions = dated ? store.run(Queries.assertionsAbout, id) : []
    const view = views()
    return {
      object: naming(view(object)),
      properties: values.fields.map(withValues(assertions, view)),
      extraProperties: values.extra.map(withValues(assertions, view))
    }
  })

  // The value kind is how an agent says what a property holds; the operation
  // takes the expected types it stands for.
  const createProperty = Effect.fnUntraced(function*(input: typeof CreateProperty.parametersSchema.Type) {
    const kindType = { numbers: SystemTypeId.number, dates: SystemTypeId.date, texts: SystemTypeId.text, objects: undefined }[
      input.valueKind
    ]
    if (kindType !== undefined && input.expectedTypeId !== undefined) {
      return yield* new ChangeRefused({
        id: input.id,
        message: `A property of ${input.valueKind} expects #${kindType.replace(/^system:/, "")}; expectedTypeId is only for a property of objects.`
      })
    }
    const expectedTypeIds = kindType !== undefined
      ? [kindType]
      : input.expectedTypeId === undefined
      ? []
      : [input.expectedTypeId]
    const made = yield* Properties.create({ id: input.id, name: input.name, expectedTypeIds })
    return { property: describe(made.property), partnerPropertyId: made.partner.id }
  })

  const valueOf = (value: typeof ValueParameter.Type): Values.ValueInput =>
    "objectId" in value
      ? { objectId: value.objectId }
      : "number" in value
      ? { number: value.number }
      : "date" in value
      ? { date: value.date }
      : { text: value.text, formatId: value.formatId }

  return LakeTools.of({
    get_object: ({ id }) => asRead("get_object", "Reads.valuesOf", details(id)),
    list_objects: ({ typeId }) =>
      asRead("list_objects", "Reads.elementsOf", Queries.Reads.elementsOf(typeId ?? SystemTypeId.thing).pipe(Effect.map((objects) => ({ objects: objects.map(views()) })))),
    // Relation classes are types too, but an agent meets them as properties.
    list_types: () =>
      asRead("list_types", "Reads.elementsOf", Queries.Reads.elementsOf(SystemTypeId.type).pipe(Effect.map((types) => ({
        types: types.filter((type) => !type.typeIds.includes(SystemTypeId.relationClass)).map(view)
      })))),
    get_properties: ({ typeId }) =>
      asRead("get_properties", "Reads.fieldsOf", Queries.Reads.fieldsOf(typeId).pipe(Effect.map((properties) => ({ properties: properties.map(describe) })))),
    create_object: ({ expectedHistoryHead, ...input }) =>
      asChange("create_object", "Objects.create", guarded(expectedHistoryHead, Objects.create(input)).pipe(Effect.map(view))),
    create_type: ({ expectedHistoryHead, ...input }) =>
      asChange("create_type", "Types.create", guarded(expectedHistoryHead, Types.create(input)).pipe(Effect.map(view))),
    create_property: (input) => asChange("create_property", "Properties.create", createProperty(input)),
    add_property: ({ id, propertyId }) =>
      asChange("add_property", "Properties.record", Effect.gen(function*() {
        yield* Properties.record({ id, propertyId })
        return describe(yield* Queries.Reads.get(propertyId))
      })),
    rename: (input) => asChange("rename", "Objects.rename", Objects.rename(input).pipe(Effect.map(view))),
    set_type: (input) => asChange("set_type", "Objects.setType", Objects.setType(input).pipe(Effect.map(view))),
    add_value: ({ after, id, propertyId, value }) =>
      asChange("add_value", "Values.add", Effect.gen(function*() {
        const added = yield* Values.add({ id, propertyId, value: valueOf(value), after })
        return { relationId: added.relation.id, value: view(added.value) }
      })),
    replace_value: ({ id, relationId, value }) =>
      asChange("replace_value", "Values.replace", Effect.gen(function*() {
        const replaced = yield* Values.replace({ id, relationId, value: valueOf(value) })
        return { relationId: replaced.relation.id, value: view(replaced.value) }
      })),
    remove_value: (input) =>
      asChange("remove_value", "Values.remove", Effect.gen(function*() {
        yield* Values.remove(input)
        return yield* details(input.id)
      })),
    set_text: (input) => asChange("set_text", "Texts.set", Texts.set(input).pipe(Effect.map(view))),
    trash: (input) => asChange("trash", "Objects.trash", Objects.trash(input).pipe(Effect.map(view))),
    restore: (input) => asChange("restore", "Objects.restore", Objects.restore(input).pipe(Effect.map(view)))
  })
}))

// What an agent gets on connecting, before any tool: how the tools fit together. Claude Code
// puts it in the model's context. Each tool's own rules stay in its description, so this
// says only what no single description can: where to start, how to find an existing
// record, or an existing property across types, and which calls create on every call. An agent that has only the
// address is pointed here by the front page and apps/web/public/llms.txt.
export const instructions = [
  "Knowledge OS is a personal knowledge base. Most of these tools read and change its Knowledge Lake: records of " +
  "individual things such as books and people, the types that class them, and properties, whose values are other " +
  "objects such as people, numbers, dates and texts. The books and people themselves are in the world, not in the " +
  "Lake. The owner's web app changes the same Lake through the same operations, so the owner sees every change " +
  "you make. Five tools, processing, read_note, read_citation, search and answer, only read what the file pipeline makes of the owner's files.",
  "",
  "- Tools find everything by ID, never by name, and names can repeat. Read the IDs you need before you change " +
  "anything: start with list_types, then list_objects and get_properties for the types you work with.",
  "- Each thing in the world has at most one record in the Lake. Before create_object, look for a record of the " +
  "same thing: list_objects with the type the record would have. A record with the same name may stand for " +
  "another thing, so the name alone doesn't decide: read its values with get_object. Use the record that exists " +
  "rather than make a second. Nothing checks this: a second record is not refused, and no tool merges two records.",
  "- A property recorded on a type shows on every object of the type, and one property can be recorded on " +
  "several types. Before create_property, look for a property with the name you need: get_properties for the " +
  `type, list_objects with typeId ${SystemTypeId.property} for every property. Record one that exists with ` +
  "add_property rather than make a second.",
  "- A title or a description is a text: add it with add_value as {text, formatId}. A note on its own is a text " +
  `too: create it with create_object, with typeId ${SystemTypeId.text} or a type under it and a formatId, then ` +
  "write its words with set_text, which also changes a text's words later.",
  `- The owner's files, from the folders the server watches, are objects of ${SystemTypeId.file}: list_objects ` +
  `with typeId ${SystemTypeId.file} lists them, each with its path and current version under file, and read_file ` +
  "gives a file's bytes. Only the server records files and their bytes: no tool creates a file or changes its " +
  "bytes, though rename, set_type and trash work on a file as on any object. Files with the same bytes stay files of " +
  "their own: file.sameContent counts the others, and get_object names some of them. They hold the same bytes, so they " +
  "don't confirm each other.",
  "- watched_folders says how each of those folders is doing. In the states stopped, waiting, away, failing and partly, files of the " +
  "folder may be missing here or be older than on its disk, so say so when an answer depends on them. look_in_folder has the server look " +
  "into one now, after the person has put right what stood in the way. Only the person connects a folder, in the app.",
  "- The pipeline makes a Markdown note from a file's current version. The note is not a text of the Lake: it is " +
  "kept outside it for now. processing says where the pipeline stands with files, by file ID, or with contents, by " +
  "content ID: each version's state, whether it is final and the note's content ID. read_note gives the note in " +
  "pages: its answer says where the next page starts (next), so call again with that as the offset, and pass the " +
  "first page's note content ID as noteContentId with every later page. If the note changed meanwhile, the call is " +
  "refused: start again from offset 0. A note that is not final may still change. A file in the trash gives no bytes, " +
  "note, passage or processing state (read_note says the file is in the trash, processing lists it under inTrash) until restore " +
  "brings it back; get_object still shows it, marked trashed.",
  "- search finds notes by words and by meaning in those notes, and returns the best passages grouped by note, each " +
  "with its place in the note: read_note from that passage's range.offset (with the note's content ID as " +
  "noteContentId) gives it in full. By default only the current versions of files are searched. Results may be " +
  "incomplete while index.complete is false. A passage's rank is its place in the answer across notes, so sorting " +
  "by rank gives one list from best to worst. When a reranker is configured it orders the best passages, and " +
  "engines.reranker says whether it did. When meaning search or the reranker is unavailable, engines says so and " +
  "words still answer.",
  "- read_citation takes a reference from a statement's destinations and opens that original fragment. " +
  "Use choice only to pick a numbered alternative when the location is ambiguous.",
  "- answer runs that search and has a model write a short answer, in the question's language, from the best passages: " +
  "every statement cites numbered passages, each with its place in its note, which read_note reads in full. It says so when " +
  "the passages do not answer, and says nothing beyond them. A model writes it, so check the cited passages. It spends money, " +
  "and an instance may have no model for it: then the call is refused, and search still works. For the passages " +
  "themselves, or many of them, use search.",
  "- inbox_list and the tools beside it are the owner's inbox of proposed types: the types and link types the graph's reading " +
  "of the notes found that the registry lacks. inbox_show reads an entry with quotes, and inbox_accept, inbox_merge, inbox_defer, " +
  "inbox_reject and inbox_reopen decide it with a basis in your words, recorded as the owner's agent. Nothing reaches the registry " +
  "until types_apply. Before types_apply, call types_preview and show the person its spend (the price of each way); types_apply " +
  "itself asks the person, with the price, and starts only on a yes (a client that cannot be asked is refused, and nothing starts). " +
  "Only the way backfill costs money. Decisions wait while a graph run is in hand; graph_run_status shows it.",
  "- create_object, create_type and create_property make something new on every call, and so does add_value with " +
  "a text. So look before you create, and after an unclear result, read before creating again.",
  "- operations_status, diagnostics_export and update_status read the workspace's operations with no probe or repair. retry_group and service_resume act, " +
  "and each asks the person through elicitation first (a client that cannot be asked gets a refusal and nothing changes). There is no update or rollback tool.",
  "- A refused call changes nothing, and its message names what was wrong."
].join("\n")

// The MCP endpoint without the Lake, the blob store, the pipeline view and the search (Search.ts; without it search says it is down), so tests and main.ts can provide them. Only the
// owner's devices reach it (see LocalOnly.ts). On top of that, `allowedOrigins: []`
// rejects every request that carries an Origin header, so no web page can call the
// tools, not even one on this machine; CLI clients such as Claude Code send none.
// `allowSessionTermination` lets a client end its own session with `DELETE /mcp` (204), so a program that asks once and
// leaves, such as the search console (SearchCommand.ts), does not keep an entry in memory until the server restarts.
const HealthTools = Toolkit.make(Tool.make("workspace_health", {
  description: "Read this workspace's services, queues, model checks, free space and verified backup history. No probe, retry or repair.",
  parameters: Tool.EmptyParams, success: Schema.Record(Schema.String, Schema.Unknown)
}).annotateMerge(Context.make(Tool.Strict, true).pipe(
  Context.add(Tool.OpenWorld, false), Context.add(Tool.Readonly, true),
  Context.add(Tool.Destructive, false), Context.add(Tool.Idempotent, true)
)))
const HealthHandlers = HealthTools.toLayer(Effect.gen(function*() {
  const read = yield* makeModelsReader
  return HealthTools.of({ workspace_health: () => read("mcp").pipe(Effect.map(({ health }) => health)) })
}))

export const McpRoutes = Layer.mergeAll(
  McpServer.toolkit(HealthTools),
  McpServer.toolkit(OperationsTools),
  McpServer.toolkit(LakeTools),
  McpServer.toolkit(FolderTools),
  McpServer.toolkit(PipelineTools),
  McpServer.toolkit(SearchTools),
  VersionTool,
  McpServer.toolkit(AnswerTools),
  McpServer.toolkit(InboxTools),
  ReadFileTool,
  ReadCitationTool,
  ReadNoteTool,
  EnrichAgainTool,
  McpServer.layerHttp({
    name: "knowledge-os",
    version: "0.0.0",
    instructions,
    path: "/mcp",
    protocols: [McpProtocol.v2025_11_25, McpProtocol.v2025_06_18, McpProtocol.v2025_03_26],
    allowedOrigins: [],
    allowSessionTermination: true
  })
).pipe(Layer.provide([HealthHandlers, OperationsToolHandlers, LakeToolHandlers, FolderToolHandlers, PipelineToolHandlers, SearchToolHandlers, AnswerToolHandlers, InboxToolHandlers, LocalOnly.layer]))
