// Numbers and dates: objects whose ID is computed from their value, so asking for one this
// device has commits nothing, and two devices that create the same one make one object.
import { Effect } from "effect"
import { InvalidValue } from "../../Errors.ts"
import { draft, type Draft, type LakeService } from "../../Lake.ts"
import type { Read } from "../../Read.ts"
import { SystemTypeId } from "../../SystemObjects.ts"
import { dateId, normalizeDate, normalizeNumber, numberId } from "../../Value.ts"
import { require } from "./checks.ts"

export type LiteralKind = "number" | "date"

// The literal's ID, and the event that creates it when this device doesn't have it.
export const literalEvents = Effect.fnUntraced(function*(read: Read, kind: LiteralKind, text: string) {
  const value = kind === "number" ? normalizeNumber(text) : normalizeDate(text)
  if (value === undefined) {
    return yield* new InvalidValue({
      value: text,
      message: kind === "number"
        ? `${JSON.stringify(text)} isn't a number. Write it in digits, with an optional "-" and a decimal point, such as -3 or 0.1.`
        : `${JSON.stringify(text)} isn't a calendar day. Write it as YYYY-MM-DD, such as 1965-08-01.`
    })
  }
  const id = kind === "number" ? numberId(value) : dateId(value)
  const typeId = kind === "number" ? SystemTypeId.number : SystemTypeId.date
  const events: Array<Draft> = read.find(id) === undefined ? [draft("v1.ObjectCreated", { id, typeId, value })] : []
  return { id, events }
})

// The operation's body for Values.number and Values.date.
export const ensureLiteral = (kind: LiteralKind) =>
  Effect.fnUntraced(function*(lake: LakeService, input: { readonly value: string }) {
    const made = yield* literalEvents(lake.read, kind, input.value)
    yield* lake.commit(...made.events)
    return yield* require(lake.read, made.id).pipe(Effect.orDie)
  })
