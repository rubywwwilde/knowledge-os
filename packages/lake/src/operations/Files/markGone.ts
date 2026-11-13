// Marks a file as gone from its folder: deleted there, or moved out of it, which look the same.
// Its object, its last folder and path, and its versions stay, and its bytes stay in the blob
// store. A file already gone commits nothing.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { label } from "../internal/checks.ts"
import { requireFile } from "../internal/files.ts"
import { operation } from "../internal/operation.ts"

export interface MarkGoneInput {
  readonly id: string
}

export const markGone = operation("Files.markGone", Effect.fnUntraced(function*(lake: LakeService, input: MarkGoneInput) {
  const read = lake.read
  const { file, object } = yield* requireFile(read, input.id)
  if (file.path === null) {
    return yield* new ChangeRefused({
      id: file.id,
      message: `${label(read, object)} was never in a folder, so it can't be gone from one.`
    })
  }
  if (!file.gone) yield* lake.commit(draft("v1.FileGone", { id: file.id }))
  return object
}))
