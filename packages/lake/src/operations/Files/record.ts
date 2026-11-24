// Records a file the Lake doesn't have yet, with its first version: a file found in a watched
// folder, with its placement there, or an uploaded one, which has none. Its name is the last name
// in its path unless one is given.
//
// Recording a file at a path where the folder already has one with the same content commits
// nothing and returns that file, so a repeated pass of the folder watch duplicates nothing. With
// other content it is refused: new content at the same path is a new version of that file
// (Files.newVersion).
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { ObjectName } from "../../Name.ts"
import { SystemTypeId } from "../../SystemObjects.ts"
import { decodeName, label, require } from "../internal/checks.ts"
import { decodePlacement, decodeVersion, fileName, type PlacementInput, type VersionInput } from "../internal/files.ts"
import { operation } from "../internal/operation.ts"

export interface RecordInput {
  // Where the file is. Left out for a file that isn't in a folder, such as an upload.
  readonly placement?: PlacementInput | undefined
  // Defaults to the last name in the path, or to no name.
  readonly name?: string | undefined
  readonly version: VersionInput
}

export const recordWithOutcome = operation("Files.record", Effect.fnUntraced(function*(lake: LakeService, input: RecordInput) {
  const read = lake.read
  const version = yield* decodeVersion(input.version)
  const placement = input.placement === undefined ? undefined : yield* decodePlacement(read, input.placement)
  const name = yield* decodeName(input.name ?? (placement === undefined ? "" : fileName(placement.path)), ObjectName)
  const existing = placement === undefined ? undefined : read.filesAt(placement.folderId, placement.path)[0]
  if (existing !== undefined) {
    const object = yield* require(read, existing.id).pipe(Effect.orDie)
    if (existing.version?.contentId === version.contentId) return { object, versionStarted: false }
    return yield* new ChangeRefused({
      id: existing.id,
      message: `The folder already has a file at this path with other content, ${label(read, object)}. Give it a new version instead.`
    })
  }
  const id = yield* lake.newId
  yield* lake.commit(
    draft("v1.ObjectCreated", { id, typeId: SystemTypeId.file, name }),
    draft("v1.FileVersionStarted", { id, ...version }),
    ...(placement === undefined ? [] : [draft("v1.FilePlacementStarted", { id, ...placement })])
  )
  return { object: yield* require(read, id).pipe(Effect.orDie), versionStarted: true }
}))

export const record = (input: RecordInput) =>
  recordWithOutcome(input).pipe(Effect.map((result) => result.object))
