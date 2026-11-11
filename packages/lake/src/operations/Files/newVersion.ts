// Starts a new version of a file: its bytes changed, or what the folder says of them did (the
// modification time, or the media type its name gives it), so the Lake shows what the folder
// shows. The file stays the same object, and its earlier versions stay in the history. The
// version it already has commits nothing.
//
// A file in the trash still gets its versions: the trash is the app's mark on the object, and the
// file goes on changing in the folder. A file that is gone has no bytes there to change: place it
// first (Files.place).
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { label, require } from "../internal/checks.ts"
import { decodeVersion, requireFile, type VersionInput } from "../internal/files.ts"
import { operation } from "../internal/operation.ts"

export interface NewVersionInput {
  readonly id: string
  readonly version: VersionInput
}

export const newVersion = operation(
  "Files.newVersion",
  Effect.fnUntraced(function*(lake: LakeService, input: NewVersionInput) {
    const read = lake.read
    const { file, object } = yield* requireFile(read, input.id)
    if (file.gone) {
      return yield* new ChangeRefused({
        id: file.id,
        message: `${label(read, object)} is gone from the folder, so it can't get a new version. Place it first.`
      })
    }
    const version = yield* decodeVersion(input.version)
    const current = file.version
    if (
      current?.contentId === version.contentId && current.mediaType === version.mediaType &&
      current.modifiedAt === version.modifiedAt
    ) return object
    yield* lake.commit(draft("v1.FileVersionStarted", { id: file.id, ...version }))
    return yield* require(read, file.id).pipe(Effect.orDie)
  })
)
