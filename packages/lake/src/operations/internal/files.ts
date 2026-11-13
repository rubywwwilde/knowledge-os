// What the file operations share: the rules for a placement and a version, checked before commit
// (docs/model.md, "File").
import { Effect, Schema } from "effect"
import { ChangeRefused, InvalidValue } from "../../Errors.ts"
import { lastName, Path, Version } from "../../File.ts"
import * as MediaType from "../../MediaType.ts"
import type { FileFacts, Read } from "../../Read.ts"
import { label, require } from "./checks.ts"

// One version of a file, as the folder watch or an upload reads it (File.ts, `Version`).
export type VersionInput = Version

export const decodeVersion = Effect.fnUntraced(function*(version: VersionInput) {
  return yield* Schema.decodeEffect(Version)(version).pipe(
    Effect.mapError((error) => new InvalidValue({ value: JSON.stringify(version), message: error.message }))
  )
})

const decodePath = Effect.fnUntraced(function*(path: string) {
  return yield* Schema.decodeEffect(Path)(path).pipe(
    Effect.mapError((error) => new InvalidValue({ value: path, message: error.message }))
  )
})

// Where a placement of a file is: a folder the server watches (docs/model.md, "Folder"), and
// the file's path in it, such as `books/Дюна.epub` (File.ts, `Path`).
export interface PlacementInput {
  readonly folderId: string
  readonly path: string
}

// A file is placed only in a folder the Lake has. A folder in the trash still takes files: the
// trash is the app's mark on the object, and the server goes on watching the folder.
export const decodePlacement = Effect.fnUntraced(function*(read: Read, placement: PlacementInput) {
  const folder = yield* require(read, placement.folderId)
  if (!read.isFolder(folder)) {
    return yield* new ChangeRefused({
      id: folder.id,
      message: `${label(read, folder)} isn't a folder, so no file is in it.`
    })
  }
  return { folderId: folder.id, path: yield* decodePath(placement.path) }
})

// The name a file's object gets from its path: the last name in it, without surrounding
// whitespace, as every name (docs/model.md, "Name"). The path keeps the name exactly.
export const fileName = (path: string): string => lastName(path).trim()

// The file with this ID, with its current version and placement. A file that no file event has
// reached yet, which only a merge can leave, has neither.
export const requireFile = Effect.fnUntraced(function*(read: Read, id: string) {
  const object = yield* require(read, id)
  if (!read.isFile(object)) {
    return yield* new ChangeRefused({ id, message: `${label(read, object)} isn't a file.` })
  }
  const file: FileFacts = read.fileOf(id) ??
    { id, version: null, folderId: null, path: null, gone: false, mediaType: MediaType.unknown }
  return { object, file }
})

// Refuses a path where the folder already has another file: two files are never at one path in
// one folder.
export const requireFreePath = Effect.fnUntraced(function*(read: Read, placement: PlacementInput, id: string) {
  const other = read.filesAt(placement.folderId, placement.path).find((file) => file.id !== id)
  if (other !== undefined) {
    return yield* new ChangeRefused({
      id,
      message: `The folder already has another file at ${JSON.stringify(placement.path)}, ${
        label(read, yield* require(read, other.id))
      }. Give that file a new version, or mark it as gone first.`
    })
  }
})
