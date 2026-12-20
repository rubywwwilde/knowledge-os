// Starts a new version of a file: its bytes changed. The file stays the same object, and its
// earlier versions stay in the history.
//
// Only other bytes start a version (docs/model.md, "File"). The bytes it already has commit
// nothing, whatever their modification time is now: a version keeps the time it started.
//
// A file in the trash still gets its versions: the trash is the app's mark on the object, and the
// file goes on changing in the folder. A file that is gone has no bytes there to change: give it
// its new placement first (Files.newPlacement).
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { label, require } from "../internal/checks.ts"
import { decodeVersion, requireFile, type VersionInput } from "../internal/files.ts"
import { operation } from "../internal/operation.ts"

export interface NewVersionInput {
  readonly id: string
  readonly version: VersionInput
  readonly manualUpload?: boolean
}

export const newVersionWithOutcome = operation(
  "Files.newVersion",
  Effect.fnUntraced(function*(lake: LakeService, input: NewVersionInput) {
    const read = lake.read
    const { file, object } = yield* requireFile(read, input.id)
    if (input.manualUpload && (object.trashed || file.folderId !== null)) {
      return yield* new ChangeRefused({ id: file.id, message: "Choose a live uploaded file." })
    }
    if (file.gone) {
      return yield* new ChangeRefused({
        id: file.id,
        message: `${label(read, object)} is gone from the folder, so it can't get a new version. Give it its new placement first.`
      })
    }
    const version = yield* decodeVersion(input.version)
    if (file.version?.contentId === version.contentId) return { object, versionStarted: false }
    yield* lake.commit(draft("v1.FileVersionStarted", { id: file.id, ...version }))
    return { object: yield* require(read, file.id).pipe(Effect.orDie), versionStarted: true }
  })
)

export const newVersion = (input: NewVersionInput) =>
  newVersionWithOutcome(input).pipe(Effect.map((result) => result.object))
