// The operations on the Knowledge Lake (see "Operation" in docs/glossary.md).
//
// Each operation is defined once here: its name, description, input, output and
// errors. The HTTP API (Api.ts) and the MCP tools (apps/server/src/Mcp.ts) are both
// built from these definitions, and apps/server/src/Operations.test.ts checks that each
// of them offers exactly the operations listed in `operations`.
//
// `errors` is a list rather than one union schema: HttpApi takes each error's HTTP
// status from its own class, and a union would hide it (every error became a 500).
import { Schema } from "effect"
import { TypeNameTaken, TypeNotFound } from "./Errors.ts"
import { Type, TypeId, TypeName } from "./Type.ts"

export const CreateType = {
  name: "create_type",
  description: "Create a type, optionally as a subtype of an existing type. " +
    "Type names are unique ignoring case. A type's parent is set here and never changes.",
  input: Schema.Struct({
    name: TypeName,
    parentId: Schema.optionalKey(TypeId.annotate({
      description: "The ID of the parent type. Omit it for a top-level type."
    }))
  }),
  success: Type,
  errors: [TypeNameTaken, TypeNotFound]
} as const
export type CreateTypeInput = typeof CreateType.input.Type

export const RenameType = {
  name: "rename_type",
  description: "Rename a type. Its ID, parent and subtypes stay the same.",
  input: Schema.Struct({
    id: TypeId,
    name: TypeName
  }),
  success: Type,
  errors: [TypeNameTaken, TypeNotFound]
} as const
export type RenameTypeInput = typeof RenameType.input.Type

export const GetSchema = {
  name: "get_schema",
  description: "Get the schema: every type with its ID, name and parent ID.",
  // No input. The MCP tool then gets Effect's empty parameter object, which MCP
  // accepts; an empty Schema.Struct does not encode to an object JSON Schema.
  success: Schema.Struct({
    types: Schema.Array(Type)
  }),
  errors: []
} as const
export type SchemaSnapshot = typeof GetSchema.success.Type

export const operations = [CreateType, RenameType, GetSchema] as const
