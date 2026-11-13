// Records a file the Lake doesn't have yet, with its first version: a file found in the watched
// folder, with its path, or an uploaded one, which has no path. Its name is the last name in its
// path unless one is given.
//
// Recording a file at a path where the Lake already has one with the same content commits
// nothing and returns that file, so a repeated pass of the folder watch duplicates nothing. With
// other content it is refused: new content at the same path is a new version of that file
// (Files.newVersion).
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { ObjectName } from "../../Name.ts"
import { SystemTypeId } from "../../SystemObjects.ts"
import { decodeName, label, require } from "../internal/checks.ts"
import { decodePath, decodeVersion, fileName, type VersionInput } from "../internal/files.ts"
import { operation } from "../internal/operation.ts"

export interface RecordInput {
  // Relative to the watched folder, such as `books/Дюна.epub`. Left out for a file that isn't in
  // the folder, such as an upload.
  readonly path?: string | undefined
  // Defaults to the last name in the path, or to no name.
  readonly name?: string | undefined
  readonly version: VersionInput
}

export const record = operation("Files.record", Effect.fnUntraced(function*(lake: LakeService, input: RecordInput) {
  const read = lake.read
  const version = yield* decodeVersion(input.version)
  const path = input.path === undefined ? undefined : yield* decodePath(input.path)
  const name = yield* decodeName(input.name ?? (path === undefined ? "" : fileName(path)), ObjectName)
  const existing = path === undefined ? undefined : read.filesAt(path)[0]
  if (existing !== undefined) {
    const object = yield* require(read, existing.id).pipe(Effect.orDie)
    if (existing.version?.contentId === version.contentId) return object
    return yield* new ChangeRefused({
      id: existing.id,
      message: `The Lake already has a file at this path with other content, ${label(read, object)}. Give it a new version instead.`
    })
  }
  const id = yield* lake.newId
  yield* lake.commit(
    draft("v1.ObjectCreated", { id, typeId: SystemTypeId.file, name }),
    draft("v1.FileVersionStarted", { id, ...version }),
    ...(path === undefined ? [] : [draft("v1.FilePlacementStarted", { id, path })])
  )
  return yield* require(read, id).pipe(Effect.orDie)
}))
