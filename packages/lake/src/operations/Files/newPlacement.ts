// Starts a new placement of a file: it moved to another path in the watched folder, was renamed
// there, or came back after it was gone, to the path it had or to another. The file stays the
// same object. The path it already has commits nothing.
//
// The object's name follows the last name in the path while it still is the name the path gave
// it. A name a person gave the object in the app stays.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { require } from "../internal/checks.ts"
import { decodePath, fileName, requireFile, requireFreePath } from "../internal/files.ts"
import { operation } from "../internal/operation.ts"

export interface NewPlacementInput {
  readonly id: string
  // Relative to the watched folder, such as `books/Дюна.epub`.
  readonly path: string
}

export const newPlacement = operation(
  "Files.newPlacement",
  Effect.fnUntraced(function*(lake: LakeService, input: NewPlacementInput) {
    const read = lake.read
    const { file, object } = yield* requireFile(read, input.id)
    const path = yield* decodePath(input.path)
    if (file.path === path && !file.gone) return object
    yield* requireFreePath(read, path, file.id)
    const name = fileName(path)
    const follows = file.path !== null && object.name === fileName(file.path) && name !== object.name
    yield* lake.commit(
      draft("v1.FilePlacementStarted", { id: file.id, path }),
      ...(follows ? [draft("v1.ObjectRenamed", { id: file.id, name })] : [])
    )
    return yield* require(read, file.id).pipe(Effect.orDie)
  })
)
