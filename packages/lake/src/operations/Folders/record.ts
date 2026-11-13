// Records a folder the server watches, which the Lake doesn't have yet (docs/model.md, "Folder").
// The files found in the folder are then placed in it (Files.record, Files.newPlacement).
//
// The folder's place on the server's disk isn't recorded: it is true on one machine only, and the
// history goes to every device and stays. So the Lake can't tell whether it already has this
// folder, and every call makes a new one: the caller remembers which object stands for which
// folder on its disk.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { ObjectName } from "../../Name.ts"
import { SystemTypeId } from "../../SystemObjects.ts"
import { decodeName, require } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"

export interface RecordInput {
  // What the folder is called on the disk, such as `Archive`. People can rename the object.
  readonly name: string
}

export const record = operation("Folders.record", Effect.fnUntraced(function*(lake: LakeService, input: RecordInput) {
  const name = yield* decodeName(input.name, ObjectName)
  const id = yield* lake.newId
  yield* lake.commit(draft("v1.ObjectCreated", { id, typeId: SystemTypeId.folder, name }))
  return yield* require(lake.read, id).pipe(Effect.orDie)
}))
