// Starts a new placement of a file: it moved to another path in its folder, was renamed there,
// or came back after it was gone, to the path it had or to another. A placement in another
// folder is the same file moved there. The file stays the same object. The placement it already
// has commits nothing.
//
// The object's name follows the last name in the path while it still is the name the path gave
// it. A name a person gave the object in the app stays.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { require } from "../internal/checks.ts"
import { decodePlacement, fileName, type PlacementInput, requireFile, requireFreePath } from "../internal/files.ts"
import { operation } from "../internal/operation.ts"

export interface NewPlacementInput {
  readonly id: string
  readonly placement: PlacementInput
}

export const newPlacement = operation(
  "Files.newPlacement",
  Effect.fnUntraced(function*(lake: LakeService, input: NewPlacementInput) {
    const read = lake.read
    const { file, object } = yield* requireFile(read, input.id)
    const placement = yield* decodePlacement(read, input.placement)
    if (file.folderId === placement.folderId && file.path === placement.path && !file.gone) return object
    yield* requireFreePath(read, placement, file.id)
    const name = fileName(placement.path)
    const follows = file.path !== null && object.name === fileName(file.path) && name !== object.name
    yield* lake.commit(
      draft("v1.FilePlacementStarted", { id: file.id, ...placement }),
      ...(follows ? [draft("v1.ObjectRenamed", { id: file.id, name })] : [])
    )
    return yield* require(read, file.id).pipe(Effect.orDie)
  })
)
