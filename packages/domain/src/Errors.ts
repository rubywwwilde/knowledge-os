// Errors that operations return. Every error has a `message` that says what exists,
// because MCP clients see only the message (see "Errors list what exists" in MAR-102).
import { Schema } from "effect"
import { Property, PropertyId, SelectOption } from "./Property.ts"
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

export class PropertyNotFound extends Schema.TaggedError<PropertyNotFound>()("PropertyNotFound", {
  message: Schema.String,
  id: Schema.String,
  existing: Schema.Array(Property)
}, { httpApiStatus: 404 }) {}

export class OptionNotFound extends Schema.TaggedError<OptionNotFound>()("OptionNotFound", {
  message: Schema.String,
  id: Schema.String,
  existing: Schema.Array(SelectOption)
}, { httpApiStatus: 404 }) {}

export class OptionNameTaken extends Schema.TaggedError<OptionNameTaken>()("OptionNameTaken", {
  message: Schema.String,
  name: Schema.String,
  existing: SelectOption
}, { httpApiStatus: 409 }) {}

export class InvalidPropertySetting extends Schema.TaggedError<InvalidPropertySetting>()("InvalidPropertySetting", {
  message: Schema.String
}, { httpApiStatus: 400 }) {}

export class InvalidPropertyOrder extends Schema.TaggedError<InvalidPropertyOrder>()("InvalidPropertyOrder", {
  message: Schema.String,
  existing: Schema.Array(PropertyId)
}, { httpApiStatus: 400 }) {}
