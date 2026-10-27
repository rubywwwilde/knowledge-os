// The date with this value, a calendar day such as 1965-08-01, created if this device doesn't have
// it. Values.add creates one too, in the same commit as the value's relation.
import { ensureLiteral } from "../internal/literals.ts"
import { operation } from "../internal/operation.ts"

export const date = operation("Values.date", ensureLiteral("date"))
