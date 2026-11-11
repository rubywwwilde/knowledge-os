// Says where a file is in the watched folder: it moved to another path, or it came back after it
// was gone. The file stays the same object. The path it already has commits nothing.
//
// The object's name follows the last name in the path while it still is the name the path gave
// it. A name a person gave the object in the app stays.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { require } from "../internal/checks.ts"
import { decodePath, fileName, requireFile, requireFreePath } from "../internal/files.ts"
import { operation } from "../internal/operation.ts"

export interface PlaceInput {
  readonly id: string
  // Relative to the watched folder, such as `books/Дюна.epub`.
  readonly path: string
}

export const place = operation("Files.place", Effect.fnUntraced(function*(lake: LakeService, input: PlaceInput) {
  const read = lake.read
  const { file, object } = yield* requireFile(read, input.id)
  const path = yield* decodePath(input.path)
  if (file.path === path && !file.gone) return object
  yield* requireFreePath(read, path, file.id)
  const name = fileName(path)
  const follows = file.path !== null && object.name === fileName(file.path) && name !== object.name
  yield* lake.commit(
    draft("v1.FilePlaced", { id: file.id, path }),
    ...(follows ? [draft("v1.ObjectRenamed", { id: file.id, name })] : [])
  )
  return yield* require(read, file.id).pipe(Effect.orDie)
}))
