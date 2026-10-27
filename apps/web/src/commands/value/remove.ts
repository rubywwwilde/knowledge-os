// A value's remove button: takes the value off the object's property (Values.remove). No field
// asked, so a refusal shows in the shell's alert.
import { Values } from "@knowledge-os/lake/operations"
import { Data, Effect } from "effect"
import { alert } from "../../screen/editors.ts"

const tag = "value:remove"

export class Remove extends Data.TaggedClass(tag)<{ readonly objectId: string; readonly relationId: string }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: Remove) {
    yield* Values.remove({ id: command.objectId, relationId: command.relationId }).pipe(
      Effect.matchEffect({ onFailure: (refusal) => alert(refusal.message), onSuccess: () => Effect.void })
    )
  })
}
