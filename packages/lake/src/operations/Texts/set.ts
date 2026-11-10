// Replaces a text's text. The text stays the same object, so every object it is a value of shows
// the new text; the earlier text stays in the history.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { require } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { decodeText, requireText } from "../internal/texts.ts"

export interface SetInput {
  readonly id: string
  readonly text: string
}

export const set = operation("Texts.set", Effect.fnUntraced(function*(lake: LakeService, input: SetInput) {
  const read = lake.read
  const object = yield* requireText(read, input.id, "get another text")
  const text = yield* decodeText(input.text)
  // Texts compare exactly: the same text in another Unicode form would be a change.
  if (text === object.text) return object
  yield* lake.commit(draft("v1.TextSet", { id: object.id, text }))
  return yield* require(read, object.id).pipe(Effect.orDie)
}))
