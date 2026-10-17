// Prints the demo export of the database in DATA_DIR (see docs/development.md).
// It reads the SQLite file directly, so the server may be running or stopped.
import { NodeRuntime, NodeServices } from "@effect/platform-node"
import { Console, Effect, FileSystem, Schema } from "effect"
import * as Database from "./Database.ts"
import { exportLake } from "./Export.ts"

class DatabaseNotFound extends Schema.TaggedError<DatabaseNotFound>()("DatabaseNotFound", {
  message: Schema.String
}) {}

const program = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const file = yield* Database.databaseFile
  // Opening a missing file would create an empty database and export nothing.
  if (!(yield* fs.exists(file))) {
    return yield* new DatabaseNotFound({ message: `There is no database at ${file}. Check DATA_DIR.` })
  }
  const text = yield* exportLake.pipe(Effect.provide(Database.layer(file)))
  yield* Console.log(text.trimEnd())
})

program.pipe(Effect.provide(NodeServices.layer), NodeRuntime.runMain)
