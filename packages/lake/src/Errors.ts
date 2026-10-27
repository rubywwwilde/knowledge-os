// Errors that Lake operations return. Each has a `message` written for people,
// naming the objects involved, because MCP clients see only the message.
import { Schema } from "effect"

export class ObjectNotFound extends Schema.TaggedError<ObjectNotFound>()("ObjectNotFound", {
  message: Schema.String,
  id: Schema.String
}) {
  static of(id: string): ObjectNotFound {
    return new ObjectNotFound({ id, message: `No object has the ID ${id}.` })
  }
}

export class InvalidName extends Schema.TaggedError<InvalidName>()("InvalidName", {
  message: Schema.String,
  name: Schema.String
}) {}

// A number or a date that isn't written in the accepted form.
export class InvalidValue extends Schema.TaggedError<InvalidValue>()("InvalidValue", {
  message: Schema.String,
  value: Schema.String
}) {}

// A rule refused the change, and nothing was committed. `id` is the object the
// operation was asked to change.
export class ChangeRefused extends Schema.TaggedError<ChangeRefused>()("ChangeRefused", {
  message: Schema.String,
  id: Schema.String
}) {}
