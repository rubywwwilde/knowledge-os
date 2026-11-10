// Gives a text another format in place of the one it has: a change of its types, which the history
// keeps like any other. The text itself stays as it is.
import { Effect } from "effect"
import type { LakeService } from "../../Lake.ts"
import { require } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { formatChanged, requireFormat, requireText } from "../internal/texts.ts"

export interface SetFormatInput {
  readonly id: string
  readonly formatId: string
}

export const setFormat = operation("Texts.setFormat", Effect.fnUntraced(function*(lake: LakeService, input: SetFormatInput) {
  const read = lake.read
  const object = yield* requireText(read, input.id, "get another format")
  yield* requireFormat(read, input.formatId, object.id)
  const events = formatChanged(read, object, input.formatId)
  if (events.length === 0) return object
  yield* lake.commit(...events)
  return yield* require(read, object.id).pipe(Effect.orDie)
}))
