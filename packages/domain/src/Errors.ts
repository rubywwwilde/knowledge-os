// Errors that operations return. Every error has a `message` that says what exists,
// because MCP clients see only the message (see "Errors list what exists" in MAR-102).
import { Schema } from "effect"
import { Type } from "./Type.ts"

export class TypeNameTaken extends Schema.TaggedError<TypeNameTaken>()("TypeNameTaken", {
  message: Schema.String,
  name: Schema.String,
  existing: Type
}, { httpApiStatus: 409 }) {}

export class TypeNotFound extends Schema.TaggedError<TypeNotFound>()("TypeNotFound", {
  message: Schema.String,
  id: Schema.String,
  existing: Schema.Array(Type)
}, { httpApiStatus: 404 }) {}
